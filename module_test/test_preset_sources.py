"""Preset file compatibility and dispatch to the shared MPD source player."""

import ast
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "Main"))
from music_card_config import validate_sources
SOURCES = [{"type": "directory", "ref": "Pop_Soft_70s"},
           {"type": "playlist", "ref": "ABBA"}]


def load_functions(file, names, namespace, class_name=None):
    """Load the target functions without starting GPIO or MPD services."""
    tree = ast.parse((ROOT / "Main" / file).read_text())
    body = tree.body
    if class_name:
        body = next(node.body for node in body
                    if isinstance(node, ast.ClassDef) and node.name == class_name)
    functions = [node for node in body if isinstance(node, ast.FunctionDef) and node.name in names]
    for function in functions:
        function.decorator_list = []
    exec(compile(ast.Module(body=functions, type_ignores=[]), file, "exec"), namespace)
    return namespace


class PresetFileTests(unittest.TestCase):
    def test_typed_preset_survives_legacy_save(self):
        with tempfile.TemporaryDirectory() as directory:
            file = Path(directory) / "presets.json"
            file.write_text(json.dumps({"preset1": {"sources": SOURCES},
                                       "preset2": "WebsiteRadio", "preset3": " Oud "}))
            functions = load_functions("utilities.py", {
                "_normalize_listname", "_normalize_preset", "load_presets", "store_presets",
            }, {"json": json, "os": os, "Path": Path, "USB_SYSTEM": directory,
                "PRESETS_FILE": str(file), "oradio_log": Mock(),
                "validate_sources": validate_sources})
            presets = functions["load_presets"]()
            self.assertEqual(presets["preset3"], "Oud")
            presets["preset3"] = "Nieuw"
            functions["store_presets"](presets)
            self.assertEqual(functions["load_presets"](), {
                "preset1": {"sources": SOURCES}, "preset2": "WebsiteRadio", "preset3": "Nieuw",
            })

    def test_invalid_sources_degrade_to_empty(self):
        functions = load_functions("utilities.py", {"_normalize_listname", "_normalize_preset"},
                                   {"oradio_log": Mock(), "validate_sources": validate_sources})
        self.assertEqual(functions["_normalize_preset"]({"sources": SOURCES * 3}), "")


class PresetDispatchTests(unittest.TestCase):
    def setUp(self):
        self.presets = {"preset1": {"sources": SOURCES}, "preset2": "Radio"}
        self.mount = Mock(return_value=8)
        self.functions = load_functions("mpd_control.py", {
            "play", "typed_preset_needs_reload", "is_webradio",
        }, {"load_presets": lambda: self.presets, "usb_mount_id": self.mount,
            "DEFAULT_PRESET": "Preset1", "oradio_log": Mock()}, class_name="MPDControl")
        self.player = Mock()
        self.player._playback_intent = 0
        self.player._loaded_typed_preset = None
        self.player._execute.return_value = []
        self.player.wait_for_library.return_value = True
        self.player.play_card_sources.return_value = True

    def test_explicit_button_and_empty_play_use_shared_sources(self):
        for selection in ("Preset1", None):
            with self.subTest(selection=selection):
                self.assertTrue(self.functions["play"](self.player, selection))
                positional, keywords = self.player.play_card_sources.call_args
                self.assertEqual(positional, (SOURCES,))
                self.assertTrue(keywords["still_current"]())
                self.player._execute.assert_called_with("playlistinfo")
        self.mount.return_value = 9
        self.assertFalse(keywords["still_current"]())

    def test_second_press_skips_only_after_success_and_until_edit(self):
        needs_reload = self.functions["typed_preset_needs_reload"]
        self.assertTrue(needs_reload(self.player, "Preset1"))
        self.player.play_card_sources.return_value = False
        self.assertFalse(self.functions["play"](self.player, "Preset1"))
        self.assertTrue(needs_reload(self.player, "Preset1"))
        self.player.play_card_sources.return_value = True
        self.assertTrue(self.functions["play"](self.player, "Preset1"))
        self.assertFalse(needs_reload(self.player, "Preset1"))
        self.presets["preset1"] = {"sources": SOURCES[:1]}
        self.assertTrue(needs_reload(self.player, "Preset1"))

    def test_legacy_radio_uses_existing_lookup(self):
        self.player._playlist_first_uri.return_value = "https://example.invalid/radio"
        self.assertFalse(self.functions["is_webradio"](self.player, preset="Preset1"))
        self.player._playlist_first_uri.assert_not_called()
        self.assertTrue(self.functions["is_webradio"](self.player, preset="Preset2"))
        self.player._playlist_first_uri.assert_called_once_with("Radio", valid_names=None)
