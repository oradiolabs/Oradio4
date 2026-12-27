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
# @summary:       Open WSC payload and AP profile validation tests
#
# Check the encoded NDEF/TLV bytes through the shared Type 4 handler.
# Simulated nmcli output also preserves the hardware finding that an
# unset security setting may produce no line. Client Wi-Fi behavior
# is tested separately on Android and iPhone.

"""Hardware-free tests for the E02 open-network credential and guards."""
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
import e02
import nfc_wifi
from nfc_type4 import Type4


class WifiRecordTests(unittest.TestCase):
    def test_open_credential(self):
        message = e02.open_wifi_file('OradioAP')
        self.assertEqual(int.from_bytes(message[:2], 'big'), len(message) - 2)
        self.assertEqual(message[2:4], b'\xd2\x17')
        self.assertEqual(message[4], len(message) - 28)
        self.assertEqual(message[5:28], b'application/vnd.wfa.wsc')
        self.assertEqual(message[28:], bytes.fromhex(
            '100E002B 1026000101 10450008') + b'OradioAP' + bytes.fromhex(
            '100300020001 100F00020001 10270000 10200006FFFFFFFFFFFF'))

    def test_wsc_file_can_be_read_over_type4(self):
        message = e02.open_wifi_file('OradioAP')
        tag = Type4(message)
        tag.exchange(bytes.fromhex('00A4040007D2760000850101'))
        tag.exchange(bytes.fromhex('00A4000C02E104'))
        response, event = tag.exchange(bytes([0, 0xB0, 0, 0, len(message)]))
        self.assertEqual(response, message + b'\x90\x00')
        self.assertEqual(event, 'ndef_read_completed')

    def test_ssid_byte_length(self):
        self.assertTrue(e02.open_wifi_file('é' * 16))
        for ssid in ('', 'é' * 17):
            with self.assertRaises(ValueError):
                e02.open_wifi_file(ssid)


class ProfileTests(unittest.TestCase):
    def test_open_active_profile(self):
        for security in ('', '--'):
            with patch.object(nfc_wifi, 'query', side_effect=[
                'Home:other\nOradioAP:expected',
                'ap', 'OradioAP', security,
            ]) as query:
                self.assertEqual(e02.active_ap(), 'OradioAP')
                self.assertEqual(query.call_args.args[-2:], ('uuid', 'expected'))

    def test_saved_open_profile_without_active_ap(self):
        with patch.object(nfc_wifi, 'query', side_effect=[
            'Home:other\nOradioAP:expected', 'ap', 'OradioAP', '',
        ]) as query:
            self.assertEqual(nfc_wifi.oradio_ap_profile(active_only=False), 'OradioAP')
            self.assertEqual(query.call_args_list[0].args[-1], 'show')

    def test_missing_profile_only_allowed_for_the_default_first_start(self):
        with patch.object(nfc_wifi, 'query', return_value='Home:other') as query:
            self.assertEqual(nfc_wifi.oradio_ap_profile(active_only=False, allow_missing=True),
                             'OradioAP')
            query.assert_called_once()

    def test_reject_inactive_or_ambiguous_profile(self):
        for profiles in ('Home:other', 'OradioAP:one\nOradioAP:two'):
            with patch.object(nfc_wifi, 'query', return_value=profiles) as query:
                with self.assertRaises(ValueError):
                    e02.active_ap()
                query.assert_called_once()

    def test_reject_secure_malformed_or_client_profile(self):
        for fields in (('ap', 'OradioAP', 'wpa-psk'), ('ap', 'OradioAP', 'none'),
                       ('infrastructure', 'OradioAP', '--'), ('ap', 'Wrong', '--'),
                       ('ap', '', ''), ('ap', 'OradioAP', 'ap:OradioAP')):
            with patch.object(nfc_wifi, 'query', side_effect=['OradioAP:id', *fields]):
                with self.assertRaises(ValueError):
                    e02.active_ap()

    @patch.object(e02, 'query', return_value='123')
    def test_running_nfc_is_rejected(self, query):
        with patch.object(e02.Path, 'read_bytes', return_value=b'ORADIO_NFC_ENABLED=1\0'):
            with self.assertRaisesRegex(ValueError, 'production NFC'):
                e02.check_oradio()
        with patch.object(e02.Path, 'read_bytes', return_value=b'ORADIO_NFC_ENABLED=0\0'):
            e02.check_oradio()
