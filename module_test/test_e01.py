#  ####   #####     ##    #####      #     ####
# #    #  #    #   #  #   #    #     #    #    #
# #    #  #    #  #    #  #    #     #    #    #
# #    #  #####   ######  #    #     #    #    #
# #    #  #   #   #    #  #    #     #    #    #
#  ####   #    #  #    #  #####      #     ####
#
# @author:        Oradio4 contributors
# @copyright:     Oradio Stichting
# @license:       GNU General Public License (GPL)
# @organization:  Oradio Stichting
# @version:       See Git history
# @email:         oradioinfo@stichtingoradio.nl
# @status:        Automated NFC experiment test
# @summary:       NCI Listen, recovery and exclusive-access simulations
#
# These tests simulate the controller's IRQ packet stream and credits.
# The completion callback must wait for the final successful I²C
# write, and a quiet or sleeping connection cannot fake a NDEF read.
# Phone-side and RF timing results belong in EXPERIMENT.md.

"""Simulated PN7160 events, no Raspberry Pi dependencies."""
import io
import json
from pathlib import Path
import sys
import signal
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch, Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
import e01
import nfc_listen
from pn7160_reader import _NCITransport, NFCError, CMD_DISCOVER_A

ACTIVATE = '61 05 0B 01 02 04 80 FF 01 00 80 00 00 00'
SELECT = '00 00 0C 00 A4 04 00 07 D2 76 00 00 85 01 01'
CREDIT = '60 06 03 01 00 01'


class ListenTests(unittest.TestCase):
    def setUp(self):
        self.log = self.enterContext(patch.object(e01, 'log'))
        self.bus = _NCITransport(8, 40, '', 17, 27, e01.trace)
        self.bus.write = Mock()
        self.session = e01.Listen(self.bus, e01.uri_file('https://x'), report=e01.log)

    def feed(self, *frames):
        for frame in frames:
            packet = bytes.fromhex(frame)
            self.assertEqual(len(packet), packet[2] + 3)
            self.bus.read_packet = Mock(return_value=packet)
            e01.trace('RX', packet)
            self.session.step()

    def test_listen_only(self):
        self.bus.read_packet = Mock(side_effect=map(bytes.fromhex,
            ['41000100', '4002020000', '41010100', '41030100']))
        self.session.start()
        sent = [call.args[0] for call in self.bus.write.call_args_list]
        self.assertNotIn(CMD_DISCOVER_A, sent)
        self.assertEqual(sent[-1], bytes.fromhex('210303018001'))
        for frame in sent:
            self.assertEqual(len(frame), frame[2] + 3)

    def test_config_error(self):
        self.bus.read_packet = Mock(return_value=bytes.fromhex('41000103'))
        with self.assertRaises(NFCError):
            self.session.start()
        self.bus.write.assert_called_once_with(nfc_listen.MAP)

    def test_listen_without_ndef(self):
        self.session.content = None
        self.feed('61070101')
        self.assertIsNone(self.session.tag)
        self.feed(ACTIVATE, SELECT)
        self.bus.write.assert_called_once_with(bytes.fromhex('0000026A82'))

    def test_read_and_reactivate(self):
        self.feed(ACTIVATE, SELECT, CREDIT, '00000700A4000C02E104', '00000500B0000206')
        self.assertEqual(self.bus.write.call_count, 2)
        self.assertNotIn('ndef_read_completed', [c.args[0] for c in self.log.call_args_list])
        self.feed(CREDIT)
        self.log.assert_called_with('ndef_read_completed', 'derived')
        self.feed('6106020302', ACTIVATE, '00000500B0000206')
        self.bus.write.assert_called_with(bytes.fromhex('0000026986'))

    def test_read_hook_waits_until_response_is_sent(self):
        on_read = Mock()
        self.session.on_read = on_read
        self.feed(ACTIVATE, SELECT, CREDIT, '00000700A4000C02E104', '00000500B0000206')
        on_read.assert_not_called()
        self.feed(CREDIT)
        on_read.assert_called_once()
        self.feed('00000500B0000206')
        on_read.assert_called_once()

    def test_fragments_and_credit(self):
        self.feed(ACTIVATE.replace('FF', '01'), '10000400A40400', '00000807D2760000850101')
        self.bus.write.assert_called_once_with(bytes.fromhex('10000190'))
        self.feed(CREDIT)
        self.bus.write.assert_called_with(bytes.fromhex('00000100'))

    def test_sleep_and_timeout(self):
        self.feed(ACTIVATE, '6106020102')
        self.assertIsNone(self.session.tag)
        self.session.deadline = -1
        with self.assertRaises(TimeoutError):
            self.session.step()

    def test_idle_restart(self):
        self.bus.read_packet = Mock(side_effect=[bytes.fromhex('6106020000'), bytes.fromhex('41030100')])
        self.session.step()
        self.bus.write.assert_called_once_with(nfc_listen.LISTEN)

    def test_wrong_interface(self):
        with self.assertRaises(NFCError):
            self.feed(ACTIVATE.replace('02 04 80', '01 02 00'))

    def test_firmware_log(self):
        e01.trace('RX', bytes.fromhex('600009020020040401020304'))
        self.assertEqual(self.log.call_args.kwargs['version_hex'], '01020304')

    def test_retry_limit(self):
        with patch.object(e01, 'PN7160Reader') as reader, patch.object(e01.time, 'sleep'):
            bus = reader.return_value._transport
            bus.__enter__.return_value.reset_init.side_effect = OSError('I2C')
            self.assertEqual(e01.run('listen', None, lambda: False), 1)
            self.assertEqual(bus.__exit__.call_count, 4)

    def test_restore_parameters(self):
        bus = Mock()
        bus.wait_for.side_effect = [
            bytes.fromhex('4003080002320120800101'), bytes.fromhex('4002020000'),
            bytes.fromhex('4003080002800100320100')]
        e01.restore_config(bus, {0x32: 0, 0x80: 0})
        self.assertEqual(bus.write.call_args_list[1].args[0], bytes.fromhex('20020702320100800100'))

    @patch.object(nfc_listen, 'read_config', return_value={0x32: 0, 0x80: 0})
    def test_stop_releases_transport(self, config):
        with (patch.object(e01, 'PN7160Reader') as reader, patch.object(e01.Listen, 'start'),
              patch.object(e01, 'read_config', return_value={0x32: 0, 0x80: 0})):
            self.assertEqual(e01.run('listen', None, lambda: True), 0)
            config.assert_called_once()
            reader.return_value._transport.__exit__.assert_called_once()
            reader.return_value.__enter__.assert_not_called()


class SessionTests(unittest.TestCase):
    def setUp(self):
        folder = self.enterContext(TemporaryDirectory())
        self.home = Path(folder)
        self.enterContext(patch.object(e01.Path, 'home', return_value=self.home))
        self.enterContext(patch.object(e01, 'log'))
        self.enterContext(patch.object(sys, 'argv', ['e01.py', 'session']))
        self.enterContext(patch.object(sys, 'stderr', io.StringIO()))
        for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
            self.addCleanup(signal.signal, sig, signal.getsignal(sig))

    def test_ctrl_c(self):
        def interrupt(mode, content, stopping):
            signal.raise_signal(signal.SIGINT)
            self.assertTrue(stopping())
            return 0
        with patch.object(e01, 'run', side_effect=interrupt) as run:
            self.assertEqual(e01.main(), 0)
            run.assert_called_once()
        with open(self.home / e01.LOCK_NAME, 'a') as lock:
            e01.fcntl.flock(lock, e01.fcntl.LOCK_EX | e01.fcntl.LOCK_NB)

    def test_busy(self):
        with open(self.home / e01.LOCK_NAME, 'a') as lock, patch.object(e01, 'run') as run:
            e01.fcntl.flock(lock, e01.fcntl.LOCK_EX | e01.fcntl.LOCK_NB)
            self.assertEqual(e01.main(), 1)
            run.assert_not_called()

    def test_session(self):
        with patch.object(sys, 'stdin', io.StringIO('\n' * 3)), patch.object(e01, 'run', return_value=0) as run:
            self.assertEqual(e01.main(), 0)
            self.assertEqual([c.args[:2] for c in run.call_args_list],
                             [('poll', None), ('listen', None),
                              ('ndef-url', e01.uri_file('https://example.org/oradio'))])


class LogTests(unittest.TestCase):
    def test_json(self):
        with patch('sys.stdout', new_callable=io.StringIO) as stream:
            e01.trace('RX', bytes.fromhex('61070101'))
        record = json.loads(stream.getvalue())
        self.assertEqual(record['source'], 'nci')
        self.assertEqual(record['state'], 1)
        self.assertIn('time', record)
        self.assertGreaterEqual(record['seconds'], 0)
