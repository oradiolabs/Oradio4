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
# @summary:       Music-card WebApp editing and USB safety tests
#
# Exercise revision conflicts, replaced storage and failed writes
# with mocked USB/MPD. A failed operation must preserve the prior
# mapping. NFC hardware has no role in this update.

"""Exercise WebApp card settings with a temporary stand-in for the USB stick."""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'Main'))
import music_card_settings as settings

CARD = 'oradio:v1:card:theme:jaren_zestig'
OLD = 'oradio:v1:card:artist:andre_rieu'
SOURCES = [{'type': 'directory', 'ref': 'Pop'},
           {'type': 'playlist', 'ref': 'Pop'}]


class MusicCardSettingsTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.file = Path(directory.name) / 'Systeem/music_cards.json'
        self.file.parent.mkdir()
        self.old = {'name_nl': 'André Rieu', 'playlist': 'Rieu', 'extra': 'behouden'}
        self.config = {'schema_version': 1, 'description_nl': 'USB-demo', 'cards': {
            CARD: {'name_nl': 'Jaren 60', 'playlist': 'Pop', 'extra': 'behouden'},
            OLD: self.old,
        }}
        self.file.write_text(json.dumps(self.config), encoding='utf-8')
        self.addCleanup(patch.stopall)
        patch.object(settings, 'MUSIC_CARDS_PATH', self.file).start()
        self.mount = patch.object(settings, 'usb_mount_id', return_value=5).start()
        self.mpd = Mock()
        self.mpd.music_card_sources.return_value = {
            'ready': True, 'options': SOURCES, 'sources': [],
        }

    def payload(self, sources):
        snapshot = settings.get_music_cards(None)
        return {'code': CARD, 'mount': snapshot['mount'], 'revision': snapshot['revision'],
                'sources': sources}

    def test_legacy_and_current_catalogue(self):
        snapshot = settings.get_music_cards(None)
        self.assertEqual([len(group['cards']) for group in snapshot['groups']], [10, 10, 1])
        self.assertEqual(snapshot['groups'][-1]['cards'][0]['name'], 'André Rieu')
        view = settings.get_music_card_sources(self.payload([]), self.mpd)
        self.assertEqual(view['legacy'], 'Pop')
        self.assertEqual(self.file.read_text(encoding='utf-8'), json.dumps(self.config))

    def test_save_preserves_metadata_and_retry_does_not_write_again(self):
        payload = self.payload(SOURCES)
        saved = settings.save_music_card(payload, self.mpd)
        stored = json.loads(self.file.read_bytes())
        self.assertEqual(stored['schema_version'], 2)
        self.assertEqual(stored['description_nl'], 'USB-demo')
        self.assertEqual(stored['cards'][OLD], self.old)
        self.assertEqual(stored['cards'][CARD], {
            'name_nl': 'Jaren 60', 'extra': 'behouden', 'sources': SOURCES,
        })
        with patch.object(settings, '_replace') as replace:
            self.assertEqual(settings.save_music_card(payload, self.mpd), saved)
        replace.assert_not_called()

    def test_rejects_stale_revision_or_different_stick(self):
        payload = self.payload(SOURCES)
        self.file.write_text(json.dumps(self.config, indent=2), encoding='utf-8')
        with self.assertRaises(settings.CardSettingsConflict):
            settings.save_music_card(payload, self.mpd)
        self.mount.return_value = 6
        with self.assertRaises(settings.CardSettingsConflict):
            settings.save_music_card(payload, self.mpd)

    def test_five_sources_allowed_six_and_unknown_source_rejected(self):
        options = [{'type': 'directory', 'ref': str(number)} for number in range(6)]
        self.mpd.music_card_sources.return_value['options'] = options
        with self.assertRaises(ValueError):
            settings.save_music_card(self.payload(options), self.mpd)
        with self.assertRaises(ValueError):
            settings.save_music_card(self.payload(SOURCES), self.mpd)
        settings.save_music_card(self.payload(options[:5]), self.mpd)
        settings.save_music_card(self.payload([]), self.mpd)
        self.assertEqual(json.loads(self.file.read_bytes())['cards'][CARD]['sources'], [])

    def test_can_keep_previously_selected_missing_source(self):
        settings.save_music_card(self.payload(SOURCES), self.mpd)
        self.mpd.music_card_sources.return_value['options'] = []
        settings.save_music_card(self.payload(SOURCES[:1]), self.mpd)
        self.assertEqual(json.loads(self.file.read_bytes())['cards'][CARD]['sources'], SOURCES[:1])

    def test_failed_write_preserves_original_and_cleans_temporary_file(self):
        payload = self.payload(SOURCES)
        before = self.file.read_bytes()
        with patch.object(settings.os, 'replace', side_effect=OSError('read-only')):
            with self.assertRaises(OSError):
                settings.save_music_card(payload, self.mpd)
        self.assertEqual(self.file.read_bytes(), before)
        self.assertEqual(list(self.file.parent.iterdir()), [self.file])

    def test_unplug_before_replace_preserves_original(self):
        payload = self.payload(SOURCES)
        before = self.file.read_bytes()
        with patch.object(settings.os, 'fsync', side_effect=lambda _fd: setattr(
                self.mount, 'return_value', 6)):
            with self.assertRaises(settings.CardSettingsConflict):
                settings.save_music_card(payload, self.mpd)
        self.assertEqual(self.file.read_bytes(), before)
        self.assertEqual(list(self.file.parent.iterdir()), [self.file])

    def test_missing_file_and_invalid_file(self):
        self.file.unlink()
        self.file.parent.rmdir()
        settings.save_music_card(self.payload([]), self.mpd)
        self.file.write_bytes(b'{')
        with self.assertRaises(ValueError):
            settings.get_music_cards(None)
        self.assertEqual(self.file.read_bytes(), b'{')
