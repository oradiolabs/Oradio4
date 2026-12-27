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
# @status:        Automated regression test
# @summary:       Music-card schema and catalogue compatibility tests
#
# Use temporary data to preserve schema 1 and schema 2 compatibility
# and the link from printed card codes to WebApp catalogue entries.
# Reader changes should not alter the user's USB mapping format.

"""Regressieproeven voor de kaartcatalogus en het USB-bestandsformaat."""

import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'Main'))
from music_card_config import CARD_CATALOG, CARD_CODE, load_music_cards, parse_music_cards

DEMO = ROOT / 'install_resources' / 'music_cards.json'
OLD = 'oradio:v1:card:theme:jaren_zestig'
NEW = 'oradio:v1:card:mood:ontspannen'


class MusicCardConfigTests(unittest.TestCase):
    def test_catalog_and_demo_codes(self):
        self.assertEqual([len(group) for group in CARD_CATALOG.values()], [10, 10])
        entries = [entry for group in CARD_CATALOG.values() for entry in group]
        catalog = dict(entries)
        self.assertEqual(len(catalog), 20)
        self.assertTrue(all(CARD_CODE.fullmatch(code) for code in catalog))
        demo_cards = load_music_cards(DEMO)['cards']
        self.assertEqual(len(demo_cards), 9)
        overlap = demo_cards.keys() & catalog.keys()
        self.assertEqual(len(overlap), 6)
        for code in overlap:
            self.assertEqual(catalog[code], demo_cards[code]['name_nl'])

    def test_legacy_read_preserves_bytes_and_missing_stays_missing(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / DEMO.name
            self.assertEqual(load_music_cards(path)['cards'], {})
            self.assertFalse(path.exists())
            data = DEMO.read_bytes()
            path.write_bytes(data)
            self.assertEqual(load_music_cards(path)['schema_version'], 1)
            self.assertEqual(path.read_bytes(), data)

    def test_mixed_records_and_same_named_sources(self):
        sources = [{'type': 'directory', 'ref': 'Rustig'},
                   {'type': 'playlist', 'ref': 'Rustig'}]
        config = {'schema_version': 2, 'cards': {
            OLD: {'playlist': 'Pop60s', 'name_nl': 'Jaren 60'},
            NEW: {'sources': sources},
            'oradio:v1:card:moment:avond': {'sources': []},
        }, 'description_nl': 'Behouden'}
        self.assertEqual(parse_music_cards(config), config)
        sources.extend({'type': 'directory', 'ref': f'Rustig/Map {i}'} for i in range(3))
        parse_music_cards(config)
        sources.append({'type': 'playlist', 'ref': 'Zesde'})
        with self.assertRaises(ValueError):
            parse_music_cards(config)

    def test_invalid_sources_and_versions(self):
        source = {'type': 'directory', 'ref': 'Rustig'}
        cases = [
            (1, {'sources': []}),
            (2, {'sources': [], 'playlist': 'Oud'}),
            (2, {'sources': [source, source]}),
            (2, {'sources': [{'type': 'radio', 'ref': 'Rustig'}]}),
            (2, {'playlist': '  '}),
            (3, {'sources': []}),
            (True, {'playlist': 'Oud'}),
        ]
        cases.extend((2, {'sources': [{'type': 'directory', 'ref': ref}]})
                     for ref in ('/mp3', '../mp3', 'map/../mp3', 'https://a', 'regel\nbreuk'))
        for version, card in cases:
            with self.subTest(version=version, card=card), self.assertRaises(ValueError):
                parse_music_cards({'schema_version': version, 'cards': {NEW: card}})

    def test_invalid_json_is_preserved(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / DEMO.name
            path.write_bytes(b'{')
            with self.assertRaises(ValueError):
                load_music_cards(path)
            self.assertEqual(path.read_bytes(), b'{')
