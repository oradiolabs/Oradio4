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
# @summary:       Music-card routing and playback integration tests
#
# Verify card-code resolution and playback behavior without a physical
# controller. Keep this route independent of portal commands so that
# a music-card presentation cannot request Wi-Fi setup.

"""Simulated CARD -> real state-machine/MPD method, fake hardware only.
Run: python3 -m unittest discover -s module_test -p test_music_cards.py -v
"""
import ast
import json
import tempfile
import sys
import threading
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'Main'))
from music_card_control import handle_card_event
from state_machine_race_test import _load, _Recorder

EVENT = {'event': 'CARD', 'mount_id': 5, 'code': 'oradio:v1:card:theme:jaren_zestig',
         'card': {'playlist': 'Pop60s', 'name_nl': 'Jaren 60'}}

class CardTests(unittest.TestCase):
    def setUp(self):
        self.recorder = _Recorder()
        machine, self.ns = _load(self.recorder)
        self.machine = machine()
        self.play = Mock(return_value=True)
        self.ns['mpd_control'].play_playlist = self.play
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.cards_path = Path(directory.name) / 'music_cards.json'
        self.log = Mock()
        mount = patch('music_card_control.usb_mount_id', return_value=5)
        self.mount_id = mount.start()
        self.addCleanup(mount.stop)
        self.write_cards({
            EVENT['code']: EVENT['card'],
            'oradio:v1:card:theme:jaren_zeventig': {'playlist': 'Pop70s'},
        })

    def write_cards(self, cards):
        self.cards_path.write_text(json.dumps({'schema_version': 1, 'cards': cards}))

    def handle(self, event, play):
        return handle_card_event(event, play, self.log, cards_path=self.cards_path)

    def test_card_from_preset_stop_and_play(self):
        for state in ('StatePreset1', 'StatePreset2', 'StatePreset3',
                      'StateStop', 'StatePlay', 'StateIdle'):
            with self.subTest(state=state):
                self.machine.state = state
                self.recorder.clear()
                self.assertTrue(self.handle(EVENT, self.machine.play_music_card))
                self.assertEqual(self.machine.state, 'StatePlay')
                self.play.assert_called_with('Pop60s')
                self.assertEqual(self.machine.prev_state, state)
                sounds = [c for c in self.recorder.calls if c[0] == 'sound']
                expected = [('sound', self.ns['SOUND_PLAY'])]
                self.assertEqual(sounds, expected)
                self.assertIn(('led', 'turn_off_all_leds'), self.recorder.calls)
                self.assertIn(('led', 'turn_on_led', self.ns['LED_PLAY']), self.recorder.calls)
                self.assertFalse(any(c[0] == 'play' for c in self.recorder.calls))

    def test_two_cards_each_confirm_new_start_in_play(self):
        self.machine.state = 'StatePlay'
        second = {'event': 'CARD', 'mount_id': 5, 'code': 'oradio:v1:card:theme:jaren_zeventig',
                  'card': {'playlist': 'Pop70s'}}
        for event in (EVENT, second):
            self.assertTrue(self.handle(event, self.machine.play_music_card))
        self.assertEqual([call.args for call in self.play.call_args_list],
                         [('Pop60s',), ('Pop70s',)])
        sounds = [c for c in self.recorder.calls if c[0] == 'sound']
        self.assertEqual(sounds, [('sound', self.ns['SOUND_PLAY'])] * 2)
        self.assertEqual(self.machine.state, 'StatePlay')
        self.handle({'event': 'REMOVED'}, self.machine.play_music_card)
        self.assertEqual([c for c in self.recorder.calls if c[0] == 'sound'], sounds)

    def test_missing_playlist_preserves_state_and_leds(self):
        self.machine.state = 'StatePreset2'
        self.play.return_value = False
        self.assertFalse(self.handle(EVENT, self.machine.play_music_card))
        self.assertEqual(self.machine.state, 'StatePreset2')
        self.assertEqual(self.recorder.calls, [])

    def test_error_and_missing_usb_block_play(self):
        self.machine.state = 'StateError'
        self.assertFalse(self.handle(EVENT, self.machine.play_music_card))
        self.machine.state = 'StateIdle'
        self.ns['usb_present'].clear()
        self.assertFalse(self.handle(EVENT, self.machine.play_music_card))
        self.play.assert_not_called()

    def test_removal_unknown_invalid_do_nothing(self):
        for event in ({'event':'REMOVED'}, {'event':'UNKNOWN'}, {}, None,
                      {**EVENT, 'code': 'onbekend'}):
            self.assertFalse(self.handle(event, self.play))
        self.play.assert_not_called()

    def test_old_worker_cannot_override_card(self):
        old_generation = self.machine._generation
        self.machine.state = 'StatePreset1'
        self.assertTrue(self.handle(EVENT, self.machine.play_music_card))
        self.machine.run_state_method('StatePreset1', old_generation)
        self.assertEqual(self.machine.state, 'StatePlay')
        self.assertFalse(any(c[0] == 'play' for c in self.recorder.calls))

    def test_next_presentation_reads_new_config(self):
        self.assertTrue(self.handle(EVENT, self.machine.play_music_card))
        self.write_cards({EVENT['code']: {'playlist': 'Gewijzigde lijst'}})
        self.assertTrue(self.handle(EVENT, self.machine.play_music_card))
        self.assertEqual([call.args for call in self.play.call_args_list],
                         [('Pop60s',), ('Gewijzigde lijst',)])

    def test_missing_or_invalid_config_does_not_play(self):
        self.cards_path.unlink()
        self.assertFalse(self.handle(EVENT, self.play))
        self.cards_path.write_text('{')
        self.assertFalse(self.handle(EVENT, self.play))
        self.log.warning.assert_called_once()
        self.play.assert_not_called()

    def test_swapped_mount_rejects_queued_event(self):
        self.mount_id.return_value = 6
        self.assertFalse(self.handle(EVENT, self.play))
        self.mount_id.side_effect = [5, 6]
        self.assertFalse(self.handle(EVENT, self.play))
        self.play.assert_not_called()

    def test_typed_selection_reaches_mpd_with_mount_guard(self):
        sources = [{'type': 'directory', 'ref': 'Pop60s'},
                   {'type': 'playlist', 'ref': 'Pop60s'}]
        self.cards_path.write_text(json.dumps({'schema_version': 2, 'cards': {
            EVENT['code']: {'sources': sources},
        }}))
        mpd = self.ns['mpd_control']
        mpd.play_card_sources = Mock(return_value=True)
        with patch.dict(self.ns, {'usb_mount_id': self.mount_id}):
            self.assertTrue(self.handle(EVENT, self.machine.play_music_card))
            selection, still_current = mpd.play_card_sources.call_args.args
            self.assertEqual(selection, sources)
            self.assertTrue(still_current())
            self.mount_id.return_value = 6
            self.assertFalse(still_current())
        self.play.assert_not_called()


class PlaylistTests(unittest.TestCase):
    def setUp(self):
        tree = ast.parse((ROOT/'Main/mpd_control.py').read_text())
        cls = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name=='MPDControl')
        method = next(n for n in cls.body if isinstance(n, ast.FunctionDef) and n.name=='play_playlist')
        method.decorator_list=[]
        namespace={}
        exec(compile(ast.Module(body=[method], type_ignores=[]), 'mpd_control.py', 'exec'), namespace)
        self.method=namespace['play_playlist']
        self.target=Mock()
        self.target._library_ready=threading.Event()
        self.target._library_ready.set()
        self.target._playback_intent=0
        self.target._disk_directories.return_value=[]
        self.responses={'listplaylists':[{'playlist':'Pop60s'}],
                        'listplaylistinfo':[{'file':'Music/a.mp3'},{'file':'Music/b.mp3'}],
                        'status':{'state':'play'}}
        self.target._execute.side_effect=lambda command,*args:self.responses.get(command)

    def test_load_order_repeat_and_first_track(self):
        self.assertTrue(self.method(self.target,'Pop60s'))
        self.assertEqual([c.args for c in self.target._execute.call_args_list], [
            ('listplaylists',), ('listplaylistinfo','Pop60s'), ('clear',),
            ('add','Music/a.mp3'), ('add','Music/b.mp3'), ('random',0),
            ('repeat',1), ('play',0), ('status',)])

    def test_directory_is_added_recursively_and_shuffled(self):
        self.responses['listplaylists'] = []
        self.target._disk_directories.return_value = ['Pop60s', 'Pop70s']
        self.responses['count'] = {'songs': '142'}
        for directory in ('Pop60s', 'Pop70s'):
            with self.subTest(directory=directory):
                self.target._execute.reset_mock()
                self.assertTrue(self.method(self.target, directory))
                self.assertEqual([c.args for c in self.target._execute.call_args_list], [
                    ('listplaylists',), ('count', 'base', directory),
                    ('clear',), ('add', directory), ('shuffle',),
                    ('random', 0), ('repeat', 1), ('play', 0), ('status',)])

    def test_empty_unscanned_or_bad_directory_count_preserves_queue(self):
        self.responses['listplaylists'] = []
        self.target._disk_directories.return_value = ['Pop60s']
        for count in ({'songs': '0'}, {}, None, {'songs': 'invalid'}):
            with self.subTest(count=count):
                self.responses['count'] = count
                self.target._execute.reset_mock()
                self.assertFalse(self.method(self.target, 'Pop60s'))
                self.assertNotIn('clear', [c.args[0] for c in self.target._execute.call_args_list])

    def test_playlist_precedes_same_named_directory(self):
        self.target._disk_directories.return_value = ['Pop60s']
        self.assertTrue(self.method(self.target, 'Pop60s'))
        self.target._disk_directories.assert_not_called()
        self.assertNotIn('shuffle', [c.args[0] for c in self.target._execute.call_args_list])

    def test_missing_empty_unready_preserve_queue(self):
        for case in ('missing','empty','unready'):
            with self.subTest(case=case):
                self.setUp()
                if case=='missing': self.responses['listplaylists']=[]
                if case=='empty': self.responses['listplaylistinfo']=[]
                if case=='unready': self.target._library_ready.clear()
                self.assertFalse(self.method(self.target,'Pop60s'))
                self.assertNotIn('clear',[c.args[0] for c in self.target._execute.call_args_list])

class TypedSourcesTests(unittest.TestCase):
    def setUp(self):
        tree = ast.parse((ROOT / 'Main/mpd_control.py').read_text())
        cls = next(node for node in tree.body
                   if isinstance(node, ast.ClassDef) and node.name == 'MPDControl')
        method = next(node for node in cls.body
                      if isinstance(node, ast.FunctionDef) and node.name == 'play_card_sources')
        method.decorator_list = []
        self.shuffle = Mock(side_effect=list.reverse)
        self.is_file = Mock(side_effect=lambda uri: not uri.endswith('removed.mp3'))
        namespace = {'path': Mock(join=lambda root, uri: uri, isfile=self.is_file, isabs=lambda _: False),
                     'USB_MUSIC': '/media/oradio/Muziek', 'shuffle': self.shuffle,
                     'oradio_log': Mock()}
        helpers = [node for node in cls.body if isinstance(node, ast.FunctionDef)
                   and node.name in ('_card_source_tracks', 'music_card_sources')]
        for helper in helpers:
            helper.decorator_list = []
        exec(compile(ast.Module(body=[*helpers, method], type_ignores=[]),
                     'mpd_control.py', 'exec'), namespace)
        self.method = namespace['play_card_sources']
        self.view = namespace['music_card_sources']
        self.target = Mock()
        self.target._card_source_tracks.side_effect = (
            lambda source, indexed: namespace['_card_source_tracks'](self.target, source, indexed))
        self.target.wait_for_library.return_value = True
        self.target._playback_intent = 0
        self.directory = {'type': 'directory', 'ref': 'Pop'}
        self.playlist = {'type': 'playlist', 'ref': 'Pop'}
        self.responses = {
            'listall': [{'file': uri} for uri in ('x.mp3', 'Pop/a.mp3', 'removed.mp3')],
            'listplaylistinfo': [{'file': uri} for uri in
                                 ('x.mp3', 'https://example.org/radio', 'Pop/a.mp3',
                                  'removed.mp3', 'x.mp3')],
            'find': [{'file': 'Pop/a.mp3'}, {'file': 'Pop/Sub/b.mp3'}],
        }
        self.commands = []
        self.fail_batch = False
        self.target._execute.side_effect = self.execute

    def execute(self, command, *args):
        if command == '_command_list':
            self.commands.extend(args[0])
            if not self.fail_batch:
                return [None] * (len(args[0]) - 1) + [{'state': 'play'}]
        return self.responses.get(command)

    def tracks(self):
        return [value[1] for value in self.commands if value[0] == 'add']

    def test_settings_options_and_status_keep_same_named_types_separate(self):
        self.responses['listall'].append({'directory': 'Pop'})
        self.responses['status'] = {'state': 'stop'}
        self.responses['listplaylists'] = [{'playlist': 'Pop'}, {'playlist': 'WebRadio'}]
        self.target.get_playlists.return_value = [
            {'playlist': 'Pop', 'webradio': False},
            {'playlist': 'WebRadio', 'webradio': True},
        ]
        self.assertEqual(self.view(self.target, {'sources': [self.directory, self.playlist]}), {
            'ready': True,
            'options': [self.directory, self.playlist],
            'sources': [{**self.directory, 'status': 'available'},
                        {**self.playlist, 'status': 'available'}],
        })
        self.responses['listplaylistinfo'] = []
        self.assertEqual(self.view(self.target, {'playlist': 'Pop'})['sources'],
                         [{**self.playlist, 'status': 'empty'}])
        self.responses['listplaylists'] = []
        self.assertEqual(self.view(self.target, {'sources': [self.playlist]})['sources'],
                         [{**self.playlist, 'status': 'missing'}])

    def test_one_list_keeps_saved_order_and_repeats(self):
        self.assertTrue(self.method(self.target, [self.playlist], lambda: True))
        self.assertEqual(self.tracks(), ['x.mp3', 'Pop/a.mp3', 'x.mp3'])
        self.shuffle.assert_not_called()
        self.assertEqual(self.commands[0], ('clear',))
        self.assertEqual(self.commands[-4:],
                         [('random', 0), ('repeat', 1), ('play', 0), ('status',)])

    def test_one_directory_uses_recursion_and_shuffle(self):
        self.assertTrue(self.method(self.target, [self.directory], lambda: True))
        self.target._execute.assert_any_call('find', 'base', 'Pop')
        self.assertEqual(self.tracks(), ['Pop/Sub/b.mp3', 'Pop/a.mp3'])

    def test_same_named_sources_are_combined_and_deduplicated(self):
        self.assertTrue(self.method(self.target, [self.directory, self.playlist], lambda: True))
        self.target._execute.assert_any_call('listplaylistinfo', 'Pop')
        self.assertEqual(self.tracks(), ['x.mp3', 'Pop/Sub/b.mp3', 'Pop/a.mp3'])
        self.shuffle.assert_called_once()

    def test_missing_source_falls_back_but_still_shuffles(self):
        self.responses['find'] = []
        self.assertTrue(self.method(self.target, [self.directory, self.playlist], lambda: True))
        self.assertEqual(self.tracks(), ['Pop/a.mp3', 'x.mp3'])
        self.shuffle.assert_called_once()

    def test_empty_or_switched_stick_preserves_queue(self):
        self.assertFalse(self.method(self.target, [self.directory], lambda: False))
        self.responses['find'] = []
        self.assertFalse(self.method(self.target, [self.directory], lambda: True))
        self.assertEqual(self.commands, [])
        self.assertEqual(self.target._playback_intent, 0)

    def test_failed_batch_does_not_confirm_playback(self):
        self.fail_batch = True
        self.assertFalse(self.method(self.target, [self.directory], lambda: True))


if __name__=='__main__':
    unittest.main()
