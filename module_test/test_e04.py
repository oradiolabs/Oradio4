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
# @summary:       Combined RF state, I²C retry and portal dispatch tests
#
# Replay the software-relevant packet sequences using the real shared
# transport helpers and fake I/O. Tests cover the role handoff, an
# APDU spanning the Listen window, returning to Type 2 Poll, standby
# NACK retry limits and the guard against duplicate AP starts. These
# simulations do not predict iPhone Wallet or field timing.

"""Simulated PN7160 traffic and Oradio dispatch for combined NFC-A discovery."""
import ast
import errno
from pathlib import Path
from types import SimpleNamespace
import sys
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'Main'))
from music_card_config import WIFI_SETUP_CARD_CODE
from nfc_bridge import TOUCH_CONNECT_EVENT
from nfc_listen import COMBINED_DISCOVERY, COMBINED_MAP, CONFIG, LISTEN, ROUTE
import nfc_service
from nfc_wifi import open_wifi_file
from pn7160_combined import CombinedPN7160Reader, LISTEN_WINDOW_SECONDS
from pn7160_reader import CMD_DEACT_IDLE, CMD_DISCOVER_A, Observation, _NCITransport

PHONE = bytes.fromhex('61 05 0B 01 02 04 80 FF FF 00 80 00 00 00')
CARD = bytes.fromhex(
    '61 05 18 01 01 02 00 FF 01 0D 44 00 07 04 59 78 D2 BC 21 90 '
    '01 00 00 00 00 00 00')
UID = '04:59:78:D2:BC:21:90'


class CombinedReaderTests(unittest.TestCase):
    def setUp(self):
        self.on_read = Mock()
        self.events = Mock()
        self.report = Mock()
        self.content = open_wifi_file('OradioAP')
        self.reader = CombinedPN7160Reader(self.content, on_read=self.on_read,
                                           on_event=self.events, report=self.report)
        self.bus = _NCITransport(8, 0x28, '', 17, 27, Mock())
        self.reader._transport = self.bus
        self.bus.state = 'IDLE'
        self.bus.write = Mock()
        self.bus.reset_init = Mock()
        self.bus.read_packet = Mock(side_effect=[
            bytes.fromhex(packet) for packet in ('4003080002320100800100',
                                                  '41000100', '4002020000',
                                                  '41010100', '41030100')
        ])
        self.reader._start_discovery(after_reset=True)

    def poll(self, *packets):
        self.bus.read_packet.side_effect = [bytes.fromhex(p) if isinstance(p, str) else p
                                            for p in packets]
        return self.reader.poll()

    def data(self, apdu):
        return self.poll(bytes([0, 0, len(apdu)]) + apdu)

    def test_combined_configuration_and_poll_card(self):
        writes = [call.args[0] for call in self.bus.write.call_args_list]
        self.assertEqual(writes[1:], [COMBINED_MAP, CONFIG, ROUTE, COMBINED_DISCOVERY])
        self.assertEqual(self.poll(CARD), Observation('present', UID))
        self.assertEqual(self.reader.poll_interval, 0.2)
        tag_memory = bytes(range(16))
        self.assertEqual(self.poll(b'\x00\x00\x11' + tag_memory + b'\x00'),
                         Observation('present', UID))
        self.bus.write.assert_called_with(bytes.fromhex('0000023004'))
        self.on_read.assert_not_called()

    def test_wifi_file_then_card_then_wifi_again(self):
        self.poll('61070101')
        self.assertEqual(self.poll(PHONE), Observation('uncertain'))
        self.assertEqual(self.reader.poll_interval, 0)
        self.data(bytes.fromhex('00A4040007D2760000850101'))
        self.data(bytes.fromhex('00A4000C02E104'))
        self.data(bytes.fromhex('00B0000002'))
        self.on_read.assert_not_called()
        self.data(bytes([0, 0xB0, 0, 2, len(self.content) - 2]))
        self.on_read.assert_called_once()
        self.bus.write.assert_called_with(bytes([0, 0, len(self.content)]) +
                                          self.content[2:] + b'\x90\x00')
        self.poll('6106020302')
        self.assertEqual(self.poll(CARD), Observation('present', UID))
        # Card removal deactivates the Poll connection; the existing recovery
        # path reopens discovery using the same combined configuration.
        self.assertEqual(self.poll('6106020302'), Observation('uncertain'))
        self.reader._recovery = (0, False)
        with patch.object(self.bus, 'deact_to_idle'):
            self.poll('41030100')
        self.assertEqual(self.poll(PHONE), Observation('uncertain'))
        self.data(bytes.fromhex('00A4040007D2760000850101'))
        self.data(bytes.fromhex('00A4000C02E104'))
        self.data(bytes([0, 0xB0, 0, 0, len(self.content)]))
        self.assertEqual(self.on_read.call_count, 2)

    def test_last_discovery_selects_type2_not_phone_card_emulation(self):
        self.poll('6103050402000002')
        self.bus.write.assert_called_with(COMBINED_DISCOVERY)
        self.assertEqual(self.poll('6103050504000000', '41040100'), Observation('uncertain'))
        self.bus.write.assert_called_with(bytes.fromhex('210403040201'))
        self.assertEqual(self.poll(CARD), Observation('present', UID))
        self.on_read.assert_not_called()

    def test_listen_idle_restart_keeps_combined_mode(self):
        self.poll(PHONE)
        self.poll('6106020002', '41030100')
        self.bus.write.assert_called_with(COMBINED_DISCOVERY)
        self.assertEqual(self.poll(CARD), Observation('present', UID))
        self.on_read.assert_not_called()

    def test_listen_sleep_can_reactivate_and_read(self):
        self.poll(PHONE)
        self.poll('6106020101')
        self.assertEqual(self.reader.poll_interval, 0)
        self.poll(PHONE)
        self.data(bytes.fromhex('00A4040007D2760000850101'))
        self.data(bytes.fromhex('00A4000C02E104'))
        self.data(bytes([0, 0xB0, 0, 0, len(self.content)]))
        self.on_read.assert_called_once()

    def test_combined_setup_failure_restores_and_uses_plain_poll(self):
        with patch('pn7160_combined.restore_config',
                   side_effect=lambda bus, saved: setattr(bus, 'state', 'IDLE')) as restore:
            self.bus.read_packet.side_effect = [bytes.fromhex('41000103'),
                                                bytes.fromhex('41030100')]
            self.reader._start_discovery(after_reset=True)
        restore.assert_called_once()
        self.assertFalse(self.reader.combined)
        self.bus.write.assert_called_with(CMD_DISCOVER_A)
        self.assertEqual(self.poll(CARD), Observation('present', UID))

    def test_discovery_retry_resets_before_falling_back(self):
        self.reader._schedule('test', delay=0)
        self.bus.deact_to_idle = Mock()
        self.bus.read_packet.side_effect = [
            bytes.fromhex(packet) for packet in ('41030103', '41000100',
                                                  '4002020000', '41010100', '41030100')
        ]
        self.assertEqual(self.reader.poll(), Observation('uncertain'))
        self.bus.reset_init.assert_called_once()
        self.assertTrue(self.reader.combined)
        self.assertIsNone(self.reader._recovery)

    def activate_non_type2_poll_target(self):
        unknown = bytearray(CARD)
        unknown[4:7] = b'\x02\x04\x00'
        return self.poll(unknown, '41060100', '6106020000', '41030100')

    def test_poll_target_switches_to_listen_and_only_completed_read_requests_ap(self):
        self.assertEqual(self.activate_non_type2_poll_target(), Observation('uncertain'))
        self.bus.write.assert_called_with(LISTEN)
        self.events.assert_any_call('listen_window_started', seconds=LISTEN_WINDOW_SECONDS,
                                    interface=2, protocol=4)
        self.on_read.assert_not_called()
        self.poll(PHONE)
        self.data(bytes.fromhex('00A4040007D2760000850101'))
        self.data(bytes.fromhex('00A4000C02E104'))
        self.on_read.assert_not_called()
        self.data(bytes([0, 0xB0, 0, 0, len(self.content)]))
        self.on_read.assert_called_once()

    def test_listen_window_completes_exchange_before_restoring_card_polling(self):
        self.activate_non_type2_poll_target()
        self.poll(PHONE)
        self.reader._listen_until = 0
        # The window has expired but the active RF exchange is still routed to Listen.
        self.data(bytes.fromhex('00A4040007D2760000850101'))
        self.data(bytes.fromhex('00A4000C02E104'))
        self.data(bytes([0, 0xB0, 0, 0, len(self.content)]))
        self.on_read.assert_called_once()
        self.poll('6106020302')
        self.poll('41060100', None, '41030100')
        self.bus.write.assert_called_with(COMBINED_DISCOVERY)
        self.events.assert_any_call('listen_window_ended', i2c_retries=0)
        self.assertEqual(self.poll(CARD), Observation('present', UID))

    def test_listen_expiry_resends_deactivation_after_address_nack(self):
        self.activate_non_type2_poll_target()
        self.reader._listen_until = 0
        self.bus.write.reset_mock()
        self.bus.write.side_effect = [OSError(errno.ENXIO, 'NACK'), None, None]
        self.poll('41060100', None, '41030100')
        self.assertEqual([call.args[0] for call in self.bus.write.call_args_list],
                         [CMD_DEACT_IDLE, CMD_DEACT_IDLE, COMBINED_DISCOVERY])
        self.assertIsNone(self.reader._recovery)
        self.events.assert_any_call('listen_window_ended', i2c_retries=1)
        self.assertEqual(self.poll(CARD), Observation('present', UID))

    def test_listen_expiry_bounds_nack_retries(self):
        self.activate_non_type2_poll_target()
        self.reader._listen_until = 0
        self.bus.write.reset_mock()
        self.bus.write.side_effect = OSError(errno.ENXIO, 'NACK')
        self.poll()
        self.assertEqual([call.args[0] for call in self.bus.write.call_args_list],
                         [CMD_DEACT_IDLE] * 3)
        self.assertIsNotNone(self.reader._recovery)
        self.on_read.assert_not_called()

    def test_listen_expiry_leaves_non_nack_errors_to_normal_recovery(self):
        self.activate_non_type2_poll_target()
        self.reader._listen_until = 0
        self.bus.write.reset_mock()
        self.bus.write.side_effect = OSError(errno.EIO, 'bus error')
        self.poll()
        self.bus.write.assert_called_once_with(CMD_DEACT_IDLE)
        self.assertIsNotNone(self.reader._recovery)

    def test_no_compatible_poll_target_opens_listen_without_selecting_it(self):
        self.poll('6103050404000000', '41060100', None, '41030100')
        self.bus.write.assert_called_with(LISTEN)
        self.on_read.assert_not_called()


class ListenFirstTests(unittest.TestCase):
    def setUp(self):
        self.now = 10.0
        self.enterContext(patch('pn7160_combined.time.monotonic', side_effect=lambda: self.now))
        self.on_read = Mock()
        self.events = Mock()
        self.content = open_wifi_file('OradioAP')
        self.reader = CombinedPN7160Reader(self.content, on_read=self.on_read,
                                           on_event=self.events, listen_first=True)
        self.bus = _NCITransport(8, 0x28, '', 17, 27, Mock())
        self.reader._transport = self.bus
        self.bus.state = 'IDLE'
        self.bus.write = Mock()
        self.bus.irq_high = Mock(return_value=False)
        self.bus.read_packet = Mock()
        self.bus.read_packet.side_effect = [
            bytes.fromhex(packet) for packet in ('4003080002320100800100',
                                                  '41000100', '4002020000',
                                                  '41010100', '41030100')
        ]
        self.reader._start_discovery(after_reset=True)

    def poll(self, *packets):
        self.bus.read_packet.side_effect = [bytes.fromhex(packet) if isinstance(packet, str)
                                            else packet for packet in packets]
        return self.reader.poll()

    def expire_slot(self):
        self.now += 1
        return self.poll('41060100', None, '41030100')

    def complete_wifi_read(self):
        for apdu in (bytes.fromhex('00A4040007D2760000850101'),
                     bytes.fromhex('00A4000C02E104'),
                     bytes([0, 0xB0, 0, 0, len(self.content)])):
            self.poll(bytes([0, 0, len(apdu)]) + apdu)

    def test_idle_uses_listen_first_then_bounded_card_scan(self):
        self.bus.write.assert_called_with(LISTEN)
        self.assertEqual(self.poll(None), Observation('not_polled'))
        self.assertEqual(self.expire_slot(), Observation('not_polled'))
        self.bus.write.assert_called_with(COMBINED_DISCOVERY)
        self.assertEqual(self.poll(None), Observation('absent'))
        self.assertEqual(self.expire_slot(), Observation('not_polled'))
        self.bus.write.assert_called_with(LISTEN)
        self.on_read.assert_not_called()

    def test_card_activation_at_deadline_is_processed_before_switch(self):
        self.expire_slot()
        self.now += 1
        self.bus.irq_high.return_value = True
        self.assertEqual(self.poll(CARD), Observation('present', UID))
        self.bus.write.assert_called_with(COMBINED_DISCOVERY)
        self.bus.irq_high.return_value = False
        self.assertEqual(self.poll(b'\x00\x00\x11' + bytes(17)), Observation('present', UID))
        self.bus.write.assert_called_with(bytes.fromhex('0000023004'))
        self.on_read.assert_not_called()

    def test_discovery_selection_completes_even_when_card_slot_expires(self):
        self.expire_slot()
        self.poll('6103050402000002')
        self.now += 0.4
        self.poll('6103050504000000', '41040100')
        self.bus.write.assert_called_with(bytes.fromhex('210403040201'))
        self.assertEqual(self.poll(CARD), Observation('present', UID))

    def test_passive_link_is_not_interrupted_and_gets_a_passive_tail(self):
        self.now += 1
        self.bus.irq_high.return_value = True
        self.poll(PHONE)
        self.bus.irq_high.return_value = False
        self.complete_wifi_read()
        self.on_read.assert_called_once()
        self.events.assert_any_call('listen_first_activation', phase='passive')
        self.poll('6106020302')
        self.assertEqual(self.poll(None), Observation('not_polled'))
        self.expire_slot()
        self.bus.write.assert_called_with(COMBINED_DISCOVERY)

    def test_quiet_discovery_switch_handles_address_nack(self):
        self.bus.write.reset_mock()
        self.bus.write.side_effect = [OSError(errno.ENXIO, 'NACK'), None, None]
        self.assertEqual(self.expire_slot(), Observation('not_polled'))
        self.assertEqual([call.args[0] for call in self.bus.write.call_args_list],
                         [CMD_DEACT_IDLE, CMD_DEACT_IDLE, COMBINED_DISCOVERY])
        self.assertIsNone(self.reader._recovery)
        self.assertEqual(self.reader._preferred_retries, 1)


class ServiceRoutingTests(unittest.TestCase):
    def test_complete_read_event_and_invalid_profile_fallback(self):
        events = []
        service = nfc_service.NFCService('unused', events.append,
                                         identify_only=True, touch_connect=True)
        with patch('nfc_wifi.oradio_ap_profile', return_value='OradioAP'):
            reader = service._reader()
        reader._on_read()
        self.assertEqual(events[0]['event'], TOUCH_CONNECT_EVENT)
        with patch('nfc_wifi.oradio_ap_profile', side_effect=ValueError('secured profile')):
            reader = service._reader()
        self.assertNotIsInstance(reader, CombinedPN7160Reader)
        self.assertIn('card polling only', events[-1]['message'])


class ControlDispatchTests(unittest.TestCase):
    def setUp(self):
        tree = ast.parse((ROOT / 'Main/oradio_control.py').read_text())
        names = {'TOUCH_CONNECT_MAX_AGE', 'TOUCH_CONNECT_RETRY_DELAY', '_last_touch_connect_start'}
        nodes = [node for node in tree.body
                 if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name)
                 and node.targets[0].id in names or isinstance(node, ast.FunctionDef)
                 and node.name in {'_on_touch_connect', '_on_wifi_setup_card', 'handle_message'}]
        self.state = Mock(state='StateIdle')
        self.active = Mock()
        self.active.is_set.return_value = False
        self.usb = Mock()
        self.usb.is_set.return_value = True
        self.web = Mock(state='idle')
        self.env = {'ORADIO_TOUCH_CONNECT_ENABLED': '1'}
        self.now = 10
        scope = dict(os=Mock(environ=self.env), monotonic=lambda: self.now, usb_present=self.usb,
                     web_service_active=self.active, oradio_web_service=self.web, WEB_ACTIVE='active',
                     oradio_log=Mock(), state_machine=self.state)
        self.music = Mock()
        scope.update(CommandMessage=SimpleNamespace, TOUCH_CONNECT_EVENT=TOUCH_CONNECT_EVENT,
                     WIFI_SETUP_CARD_CODE=WIFI_SETUP_CARD_CODE, _nfc_library_mount=37,
                     mpd_control=Mock(wait_for_library=Mock(return_value=True)),
                     handle_card_event=self.music)
        exec(compile(ast.Module(body=nodes, type_ignores=[]), '<E04 test>', 'exec'), scope)
        self.touch = scope['_on_touch_connect']
        self.dispatch = scope['handle_message']

    def card(self, code, mount_id=37):
        self.dispatch(SimpleNamespace(source='NFC', message='CARD',
                                      data={'code': code, 'mount_id': mount_id}))

    def test_setup_card_opens_portal_independently_of_android_switch(self):
        self.env.clear()
        self.card(WIFI_SETUP_CARD_CODE)
        self.state.start_webservice.assert_called_once_with()
        self.music.assert_not_called()

    def test_setup_card_skips_stale_mount_and_open_portal(self):
        self.card(WIFI_SETUP_CARD_CODE, mount_id=36)
        self.web.state = 'active'
        self.card(WIFI_SETUP_CARD_CODE)
        self.state.start_webservice.assert_not_called()
        self.music.assert_not_called()

    def test_music_card_still_uses_normal_dispatch(self):
        self.card('oradio:v1:card:theme:jaren_zestig')
        self.music.assert_called_once()
        self.state.start_webservice.assert_not_called()

    def test_recent_read_starts_portal_once_and_allows_later_request(self):
        self.touch({'monotonic': 9})
        self.touch({'monotonic': 10})
        self.state.start_webservice.assert_called_once_with()
        self.web.state = 'active'
        self.now = 15
        self.touch({'monotonic': 15})
        self.state.start_webservice.assert_called_once_with()
        self.web.state = 'idle'
        self.touch({'monotonic': 15})
        self.assertEqual(self.state.start_webservice.call_count, 2)

    def test_stale_disabled_or_unavailable_requests_do_not_start_portal(self):
        self.touch({'monotonic': 0})
        self.touch({'monotonic': float('nan')})
        self.touch({'monotonic': 100})
        self.state.state = 'StateError'
        self.touch({'monotonic': 10})
        self.state.state = 'StateIdle'
        self.usb.is_set.return_value = False
        self.touch({'monotonic': 10})
        self.usb.is_set.return_value = True
        self.env.clear()
        self.touch({'monotonic': 10})
        self.state.start_webservice.assert_not_called()
