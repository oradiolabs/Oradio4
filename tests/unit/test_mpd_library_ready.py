"""
Unit test of MPDControl's library readiness for known and new sticks (issue #582).

A fake MPD answers 'update', 'status' and 'listfiles', so no Pi, MPD or stick is
needed. Checks that preset folders are scanned first, that a new stick waits only
for its preset folders, that a known stick never waits, and that the stick is
remembered once the whole-stick scan is done.

Runs in the regression test (python -m oradiotest run --suite regression), in a process
of its own. Alone, from the root of the repo:
    python -m pytest -p oradiotest.pytest_plugin tests/unit/test_mpd_library_ready.py
"""
import os
import sys
import tempfile
import types
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "Main"))


class _StubError(Exception):
    """Stands in for python-mpd2's exceptions where python-mpd2 is not installed."""


class _StubClient:  # pylint: disable=too-few-public-methods
    """Stands in for python-mpd2's MPDClient; MPDControl's _execute is faked anyway."""


if "mpd" not in sys.modules:
    try:
        import mpd  # noqa: F401  pylint: disable=unused-import
    except ImportError:
        _MPD_STUB = types.ModuleType("mpd")
        for _name, _value in (("MPDClient", _StubClient), ("CommandError", _StubError),
                              ("ProtocolError", _StubError), ("ConnectionError", _StubError)):
            setattr(_MPD_STUB, _name, _value)
        sys.modules["mpd"] = _MPD_STUB

# After the path set-up and the stub above, which this import needs.
import mpd_control as M  # noqa: E402  pylint: disable=wrong-import-position

# pylint: disable=protected-access; the readiness state lives in MPDControl's internals


class FakeMPD:
    """Answers the commands initialise_library() and _library_usable() send."""

    def __init__(self) -> None:
        self.next_id = 10
        self.running: int | None = None
        self.stats = {"songs": "120", "db_update": "1798700000"}
        self.calls: list[tuple] = []

    def __call__(self, cmd: str, *args, **_kwargs):
        """Answer one MPD command; update jobs get increasing ids, the first one runs."""
        self.calls.append((cmd,) + args)
        if cmd == "update":
            self.next_id += 1
            if self.running is None:
                self.running = self.next_id
            return str(self.next_id)
        if cmd == "status":
            return {"updating_db": str(self.running)} if self.running is not None else {"state": "stop"}
        if cmd == "stats":
            return self.stats
        if cmd == "listfiles":
            return [{"directory": "Nld60er"}, {"directory": "Pop"}]
        return []


class LibraryReadyTest(unittest.TestCase):
    """MPDControl.wait_for_library() for known and new sticks."""

    def setUp(self) -> None:
        """Point MPDControl at temporary stick files and a fake MPD."""
        self.tmp = tempfile.mkdtemp()
        M.USB_VOLUME_FILE = os.path.join(self.tmp, "usb_volume")
        M.LIBRARY_STICK_FILE = os.path.join(self.tmp, "state", "library_stick")
        M.load_presets = lambda: {"preset1": "Nld60er", "preset2": "Pop", "preset3": "Speellijst"}
        M.sync_usb = lambda reason: None
        self.ctrl = M.MPDControl()            # a singleton: reset the state each test relies on
        self.ctrl._library_ready = M.Event()
        self.ctrl._stick_id = None
        self.ctrl._stick_known = False
        self.ctrl._jobs_pending = False
        self.ctrl._stage1_job = self.ctrl._full_job = None
        self.mpd = FakeMPD()
        # setattr: the test replaces these methods on purpose, with fakes.
        setattr(self.ctrl, "_execute", self.mpd)
        setattr(self.ctrl, "_close_circuit_if_answering", lambda: True)
        setattr(self.ctrl, "_sanitize_playlists", lambda: None)
        setattr(self.ctrl, "validate_presets", lambda: None)
        self._write(M.USB_VOLUME_FILE, "932A-DBA6")

    @staticmethod
    def _write(file_name: str, text: str) -> None:
        """Write one line to a small state file."""
        os.makedirs(os.path.dirname(file_name), exist_ok=True)
        with open(file_name, "w", encoding="utf-8") as file:
            file.write(text + "\n")

    def test_new_stick_waits_for_stage1_only_then_remembers(self) -> None:
        """A new stick is playable after its preset folders and remembered after the whole scan."""
        self.ctrl.initialise_library()
        updates = [c for c in self.mpd.calls if c[0] == "update"]
        self.assertEqual(updates, [("update", "Nld60er"), ("update", "Pop"), ("update",)])
        self.assertEqual((self.ctrl._stage1_job, self.ctrl._full_job), (12, 13))
        self.mpd.running = 11                       # stage 1 still running
        self.assertFalse(self.ctrl.wait_for_library(0))
        self.mpd.running = 13                       # stage 1 done, whole-stick scan running
        self.assertTrue(self.ctrl.wait_for_library(0))
        self.assertFalse(os.path.exists(M.LIBRARY_STICK_FILE))
        self.mpd.running = None                     # whole-stick scan done: remembered
        self.assertTrue(self.ctrl.wait_for_library(0))
        with open(M.LIBRARY_STICK_FILE, encoding="utf-8") as file:
            self.assertEqual(file.read().strip(), "932A-DBA6")

    def test_known_stick_never_waits(self) -> None:
        """A known stick is playable at once, even mid stage 1 of a scan that never ends."""
        self._write(M.LIBRARY_STICK_FILE, "932A-DBA6")
        self.ctrl.initialise_library()
        self.mpd.running = 11
        self.assertTrue(self.ctrl.wait_for_library(0))

    def test_known_stick_with_discarded_database_is_new(self) -> None:
        """MPD discarded the database (no db_update): wait for the preset folders, forget the stick."""
        self._write(M.LIBRARY_STICK_FILE, "932A-DBA6")
        self.mpd.stats = {"songs": "35"}            # MPD is scanning by itself
        self.ctrl.initialise_library()
        self.mpd.running = 11
        self.assertFalse(self.ctrl.wait_for_library(0))
        self.assertFalse(os.path.exists(M.LIBRARY_STICK_FILE))
        self.mpd.running = None                     # whole-stick scan done: remembered again
        self.assertTrue(self.ctrl.wait_for_library(0))
        self.assertTrue(os.path.exists(M.LIBRARY_STICK_FILE))

    def test_known_stick_without_statistics_stays_known(self) -> None:
        """Statistics that cannot be read do not make a known stick new."""
        self._write(M.LIBRARY_STICK_FILE, "932A-DBA6")
        self.mpd.stats = {}
        self.ctrl.initialise_library()
        self.mpd.running = 11
        self.assertTrue(self.ctrl.wait_for_library(0))

    def test_other_stick_is_new(self) -> None:
        """A stick other than the remembered one waits for its preset folders."""
        self._write(M.LIBRARY_STICK_FILE, "1111-2222")
        self.ctrl.initialise_library()
        self.mpd.running = 12
        self.assertFalse(self.ctrl.wait_for_library(0))

    def test_no_volume_file_is_new_and_not_remembered(self) -> None:
        """Without a stick serial the stick counts as new and nothing is remembered."""
        os.remove(M.USB_VOLUME_FILE)
        self.ctrl.initialise_library()
        self.mpd.running = None
        self.assertTrue(self.ctrl.wait_for_library(0))
        self.assertFalse(os.path.exists(M.LIBRARY_STICK_FILE))

    def test_mpd_not_answering_counts_as_usable(self) -> None:
        """An MPD that does not answer is not waited for, and no stick is remembered."""
        self.ctrl.initialise_library()
        setattr(self.ctrl, "_execute", lambda *args, **kwargs: None)
        self.assertTrue(self.ctrl.wait_for_library(0))
        self.assertFalse(os.path.exists(M.LIBRARY_STICK_FILE))

    def test_timeout_while_stage1_runs(self) -> None:
        """wait_for_library() returns False when its timeout passes during stage 1."""
        self.ctrl.initialise_library()
        self.mpd.running = 12
        self.assertFalse(self.ctrl.wait_for_library(0.6))


if __name__ == "__main__":
    unittest.main(verbosity=2)
