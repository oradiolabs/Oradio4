"""
Unit test of MPDControl's library readiness for known and new sticks (issue #582).

A fake MPD answers 'update', 'status' and 'listfiles', so no Pi, MPD or stick is
needed. Checks that preset folders are scanned first, that a new stick waits only
for its preset folders, that a known stick never waits, and that the stick is
remembered once the whole-stick scan is done.

Run: python3 module_test/mpd_library_ready_test.py   (Python 3.11 or later)
"""
import os
import sys
import tempfile
import types
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'Main'))
_mpd = types.ModuleType("mpd")  # python-mpd2 is not needed: MPDControl's _execute is faked
class _E(Exception):
    pass
class _Client:
    pass
_mpd.MPDClient = _Client
_mpd.CommandError = _E
_mpd.ProtocolError = _E
_mpd.ConnectionError = _E
sys.modules.setdefault("mpd", _mpd)
import mpd_control as M  # noqa: E402


class FakeMPD:
    """Answers the commands initialise_library() and _library_usable() send."""
    def __init__(self):
        self.next_id = 10
        self.running = None
        self.calls = []

    def __call__(self, cmd, *args, **kw):
        self.calls.append((cmd,) + args)
        if cmd == "update":
            self.next_id += 1
            if self.running is None:
                self.running = self.next_id
            return str(self.next_id)
        if cmd == "status":
            return {"updating_db": str(self.running)} if self.running is not None else {"state": "stop"}
        if cmd == "listfiles":
            return [{"directory": "Nld60er"}, {"directory": "Pop"}]
        return []


class R3(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        M.USB_VOLUME_FILE = os.path.join(self.tmp, "usb_volume")
        M.LIBRARY_STICK_FILE = os.path.join(self.tmp, "library_stick")
        M.load_presets = lambda: {"preset1": "Nld60er", "preset2": "Pop", "preset3": "Speellijst"}
        M.sync_usb = lambda reason: None
        self.c = M.MPDControl()            # a singleton: reset the state each test relies on
        self.c._library_ready = M.Event()
        self.c._stick_id = None
        self.c._stick_known = False
        self.c._jobs_pending = False
        self.c._stage1_job = self.c._full_job = None
        self.mpd = FakeMPD()
        self.c._execute = self.mpd
        self.c._close_circuit_if_answering = lambda: True
        self.c._sanitize_playlists = lambda: None
        self.c.validate_presets = lambda: None
        with open(M.USB_VOLUME_FILE, "w", encoding="utf-8") as f:
            f.write("932A-DBA6\n")

    def test_new_stick_waits_for_stage1_only_then_remembers(self):
        self.c.initialise_library()
        updates = [c for c in self.mpd.calls if c[0] == "update"]
        self.assertEqual(updates, [("update", "Nld60er"), ("update", "Pop"), ("update",)])  # preset folders first
        self.assertEqual((self.c._stage1_job, self.c._full_job), (12, 13))
        self.mpd.running = 11                       # stage 1 still running
        self.assertFalse(self.c.wait_for_library(0))
        self.mpd.running = 13                       # stage 1 done, whole-stick scan running
        self.assertTrue(self.c.wait_for_library(0))
        self.assertFalse(os.path.exists(M.LIBRARY_STICK_FILE))
        self.mpd.running = None                     # whole-stick scan done: remembered
        self.assertTrue(self.c.wait_for_library(0))
        with open(M.LIBRARY_STICK_FILE, encoding="utf-8") as f:
            self.assertEqual(f.read().strip(), "932A-DBA6")

    def test_known_stick_never_waits(self):
        with open(M.LIBRARY_STICK_FILE, "w", encoding="utf-8") as f:
            f.write("932A-DBA6\n")
        self.c.initialise_library()
        self.mpd.running = 11                       # mid stage 1, on a scan that may never end
        self.assertTrue(self.c.wait_for_library(0))

    def test_other_stick_is_new(self):
        with open(M.LIBRARY_STICK_FILE, "w", encoding="utf-8") as f:
            f.write("1111-2222\n")
        self.c.initialise_library()
        self.mpd.running = 12
        self.assertFalse(self.c.wait_for_library(0))

    def test_no_volume_file_is_new_and_not_remembered(self):
        os.remove(M.USB_VOLUME_FILE)
        self.c.initialise_library()
        self.mpd.running = None
        self.assertTrue(self.c.wait_for_library(0))
        self.assertFalse(os.path.exists(M.LIBRARY_STICK_FILE))

    def test_mpd_not_answering_counts_as_usable(self):
        self.c.initialise_library()
        self.c._execute = lambda *a, **k: None
        self.assertTrue(self.c.wait_for_library(0))
        self.assertFalse(os.path.exists(M.LIBRARY_STICK_FILE))

    def test_timeout_while_stage1_runs(self):
        self.c.initialise_library()
        self.mpd.running = 12
        self.assertFalse(self.c.wait_for_library(0.6))


if __name__ == "__main__":
    unittest.main(verbosity=2)
