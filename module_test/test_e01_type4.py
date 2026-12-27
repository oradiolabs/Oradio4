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
# @summary:       Short Type 4 APDU and NDEF byte-coverage tests
#
# Exercise the application/CC/NDEF sequence, malformed requests and
# overlapping partial reads. A reader can inspect metadata or just
# NLEN, so completion depends on coverage of the actual message bytes.

"""Hardware-free E01 Type 4 transcripts."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'Main'))
from nfc_type4 import Type4, uri_file

APP = '00A4040007D2760000850101'
FILE = '00A4000C02E104'


class Type4Tests(unittest.TestCase):
    def setUp(self):
        self.tag = Type4(uri_file('https://x.nl'))

    def check(self, command, expected, event=None):
        self.assertEqual(self.tag.exchange(bytes.fromhex(command)), (bytes.fromhex(expected), event))

    def test_phone(self):
        self.check(APP + '00', '9000', 'ndef_application_selected')
        self.check('00A4000C02E103', '9000', 'cc_selected')
        self.check('00B000000F', '000F2000F000340406E10400F000FF9000')
        self.check(FILE, '9000', 'ndef_file_selected')
        self.check('00B0000002', '00099000')
        self.check('00B0000209', 'D101055504782E6E6C9000', 'ndef_read_completed')

    def test_gap_and_overlap(self):
        self.check(APP, '9000', 'ndef_application_selected')
        self.check(FILE, '9000', 'ndef_file_selected')
        self.check('00B0000606', '04782E6E6C6282')
        self.check('00B0000203', 'D101059000')
        self.check('00B0000403', '0555049000', 'ndef_read_completed')
        self.check('00B0000403', '0555049000')

    def test_reject(self):
        for command, status in [(FILE, '6A82'), ('00B0000001', '6986'), ('00A4', '6700'),
                                (APP[:-2], '6700'), (APP[:-2] + '02', '6A82'),
                                ('00D600000100', '6982'), ('00FF0000', '6D00'),
                                ('80B0000001', '6E00')]:
            self.check(command, status)
        self.check(APP, '9000', 'ndef_application_selected')
        self.check(FILE, '9000', 'ndef_file_selected')
        self.check('00B0000000', '6CF0')
        self.check('00B0000B01', '6B00')

    def test_uri_bounds(self):
        self.assertEqual(uri_file('http://x')[6], 3)
        for url in ('file:///test', 'https://u:p@x', 'https://' + 'x' * 234):
            with self.assertRaises(ValueError):
                uri_file(url)
