"""
Unit test of durable, reported saves (issue #582, R5).

Checks that sync_usb() flushes only the stick and reports why it could not,
that store_presets() refuses without a stick and returns a write or sync
error, that MPDControl.add() and remove() detect an edit MPD did not make by
reading the playlist back, and that the web server answers a failed save with
HTTP 500 and a message for the page instead of 200. No Pi, MPD or stick is
needed.

Runs in the regression test (python -m oradiotest run --suite regression), in a process
of its own. Alone, from the root of the repo:
    python -m pytest -p oradiotest.pytest_plugin tests/unit/test_save_reporting.py
"""
# The python-mpd2 stub is the one test_mpd_library_ready.py uses.
# pylint: disable=duplicate-code
import errno
import json
import os
import sys
import tempfile
import types
import unittest
from unittest import mock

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

# web_server imports the WiFi modules, which need D-Bus and NetworkManager.
# Only the names web_server takes from them are needed here.
for _module, _names in (("wifi_service", ("get_wifi_networks", "get_saved_network")),
                        ("wifi_listener", ("WIFI_INTERFACE",))):
    if _module not in sys.modules:
        _stub = types.ModuleType(_module)
        for _name in _names:
            setattr(_stub, _name, None)
        sys.modules[_module] = _stub

# After the path set-up and the stubs above, which these imports need.
import utilities as U       # noqa: E402  pylint: disable=wrong-import-position
import mpd_control as M     # noqa: E402  pylint: disable=wrong-import-position
import web_server as W      # noqa: E402  pylint: disable=wrong-import-position

# pylint: disable=protected-access; the fakes replace MPDControl internals


class SyncTest(unittest.TestCase):
    """sync_usb() and usb_read_only()."""

    def setUp(self) -> None:
        """A temporary folder stands in for the stick's mount point."""
        self.stick = tempfile.mkdtemp()
        self._mount_point = U.USB_MOUNT_POINT
        self._ismount = U.os.path.ismount
        U.USB_MOUNT_POINT = self.stick

    def tearDown(self) -> None:
        """Restore the module."""
        U.USB_MOUNT_POINT = self._mount_point
        setattr(U.os.path, "ismount", self._ismount)

    def test_not_mounted(self) -> None:
        """Without a stick there is nothing to sync, and that is reported."""
        setattr(U.os.path, "ismount", lambda _path: False)
        self.assertEqual(U.sync_usb("test"), "USB stick not mounted")

    def test_syncfs(self) -> None:
        """A mounted stick is synced with syncfs and reports success."""
        setattr(U.os.path, "ismount", lambda _path: True)
        with open(os.path.join(self.stick, "x"), "w", encoding="utf-8") as file:
            file.write("x")
        calls = []

        class FakeLibc:  # pylint: disable=too-few-public-methods
            """syncfs exists only on Linux; the test checks sync_usb, not the kernel."""
            def syncfs(self, fd: int) -> int:
                """Record the call and report success."""
                calls.append(fd)
                return 0

        with mock.patch.object(U, "_LIBC", FakeLibc()):
            self.assertIsNone(U.sync_usb("test"))
        self.assertEqual(len(calls), 1)

    def test_not_read_only(self) -> None:
        """A writable folder is not read-only; a missing one is not either."""
        self.assertFalse(U.usb_read_only())
        U.USB_MOUNT_POINT = os.path.join(self.stick, "missing")
        self.assertFalse(U.usb_read_only())


class StorePresetsTest(unittest.TestCase):
    """store_presets() returns why a save failed."""

    def setUp(self) -> None:
        """Point the presets at a temporary stick and record syncs."""
        self.stick = tempfile.mkdtemp()
        self.saved = (U.USB_MOUNT_POINT, U.USB_SYSTEM, U.PRESETS_FILE, U.sync_usb, U.os.path.ismount)
        U.USB_MOUNT_POINT = self.stick
        U.USB_SYSTEM = os.path.join(self.stick, "Systeem")
        U.PRESETS_FILE = os.path.join(U.USB_SYSTEM, "presets.json")
        self.syncs: list[str] = []
        self.sync_result: str | None = None
        setattr(U, "sync_usb", self._sync)
        setattr(U.os.path, "ismount", lambda _path: True)

    def tearDown(self) -> None:
        """Restore the module."""
        (U.USB_MOUNT_POINT, U.USB_SYSTEM, U.PRESETS_FILE, sync, ismount) = self.saved
        setattr(U, "sync_usb", sync)
        setattr(U.os.path, "ismount", ismount)

    def _sync(self, reason: str) -> str | None:
        """Record a sync and answer what the test set."""
        self.syncs.append(reason)
        return self.sync_result

    def test_saved_and_synced(self) -> None:
        """A good save writes the file, syncs the stick and returns None."""
        self.assertIsNone(U.store_presets({"preset1": "Pop", "preset2": " Jazz ", "preset3": ""}))
        with open(U.PRESETS_FILE, encoding="utf-8") as file:
            self.assertEqual(json.load(file), {"preset1": "Pop", "preset2": "Jazz", "preset3": ""})
        self.assertEqual(self.syncs, ["presets saved"])

    def test_no_stick(self) -> None:
        """Without a stick nothing is written to the SD card."""
        setattr(U.os.path, "ismount", lambda _path: False)
        self.assertEqual(U.store_presets({"preset1": "Pop"}), "USB stick not mounted")
        self.assertFalse(os.path.exists(U.USB_SYSTEM))

    def test_write_fails(self) -> None:
        """A write the stick refuses gives the error, and no sync."""
        refused = OSError(errno.EROFS, os.strerror(errno.EROFS))
        with mock.patch("builtins.open", side_effect=refused):
            self.assertEqual(U.store_presets({"preset1": "Pop"}), "Read-only file system")
        self.assertEqual(self.syncs, [])

    def test_sync_fails(self) -> None:
        """A sync that fails is the save failing."""
        self.sync_result = "Input/output error"
        self.assertEqual(U.store_presets({"preset1": "Pop"}), "Input/output error")


class FakePlaylists:
    """Answers MPD's stored-playlist commands; with writable False it ignores edits."""

    def __init__(self) -> None:
        self.lists: dict[str, list[str]] = {"Mix": ["Pop/a.mp3"]}
        self.writable = True

    def __call__(self, cmd: str, *args, **_kwargs):
        """Answer one MPD command."""
        if cmd == "listplaylists":
            return [{"playlist": name} for name in self.lists]
        if cmd == "listplaylist":
            return [{"file": f} for f in self.lists[args[0]]] if args[0] in self.lists else None
        if not self.writable:
            return None                     # MPD refused: _execute() logs and answers None
        if cmd == "playlistadd":
            self.lists.setdefault(args[0], []).append(args[1])
        elif cmd == "playlistdelete":
            del self.lists[args[0]][args[1]]
        elif cmd == "rm":
            del self.lists[args[0]]
        return None


class PlaylistTest(unittest.TestCase):
    """MPDControl.add() and remove() report an edit that did not happen."""

    def setUp(self) -> None:
        """A fake MPD and a song file on a temporary stick."""
        self.music = tempfile.mkdtemp()
        os.makedirs(os.path.join(self.music, "Pop"))
        for name in ("a.mp3", "b.mp3"):
            with open(os.path.join(self.music, "Pop", name), "w", encoding="utf-8") as file:
                file.write("x")
        self._music = M.USB_MUSIC
        M.USB_MUSIC = self.music
        self.ctrl = M.MPDControl()
        self.mpd = FakePlaylists()
        setattr(self.ctrl, "_execute", self.mpd)

    def tearDown(self) -> None:
        """Restore the module."""
        M.USB_MUSIC = self._music

    def test_writable(self) -> None:
        """Create, add, remove song and remove playlist all succeed and are checked."""
        self.assertIsNone(self.ctrl.add("New", None))
        self.assertIn("New", self.mpd.lists)
        self.assertIsNone(self.ctrl.add("Mix", "Pop/b.mp3"))
        self.assertEqual(self.mpd.lists["Mix"], ["Pop/a.mp3", "Pop/b.mp3"])
        self.assertIsNone(self.ctrl.remove("Mix", "Pop/a.mp3"))
        self.assertEqual(self.mpd.lists["Mix"], ["Pop/b.mp3"])
        self.assertIsNone(self.ctrl.remove("New", None))
        self.assertNotIn("New", self.mpd.lists)

    def test_read_only(self) -> None:
        """Every edit MPD refused is reported."""
        self.mpd.writable = False
        self.assertEqual(self.ctrl.add("New", None), "playlist could not be created")
        self.assertEqual(self.ctrl.add("Mix", "Pop/b.mp3"), "song could not be added")
        self.assertEqual(self.ctrl.remove("Mix", "Pop/a.mp3"), "song could not be removed")
        self.assertEqual(self.ctrl.remove("Mix", None), "playlist could not be removed")

    def test_nothing_to_remove_is_fine(self) -> None:
        """Removing what is not there is not an error; a missing song file is."""
        self.assertIsNone(self.ctrl.remove("Gone", None))
        self.assertIsNone(self.ctrl.remove("Mix", "Pop/zzz.mp3"))
        self.assertEqual(self.ctrl.add("Mix", "Pop/zzz.mp3"), "song not found on the USB stick")


class WebServerTest(unittest.TestCase):
    """The web server answers a failed command with its status and a message."""

    def setUp(self) -> None:
        """Fake the save paths web_server uses."""
        self.saved = (W.store_presets, W.load_presets, W.sync_usb, W.usb_read_only,
                      W.mpd_control, W.Commands.publish)
        self.published: list = []
        setattr(W, "load_presets", lambda: {"preset1": "", "preset2": "", "preset3": ""})
        setattr(W, "usb_read_only", lambda: False)
        setattr(W, "sync_usb", lambda reason: None)
        setattr(W.Commands, "publish", staticmethod(self.published.append))
        fake = types.SimpleNamespace(
            is_webradio=lambda mpdlist: False,
            add=lambda playlist, song: None,
            remove=lambda playlist, song: "song could not be removed",
            get_playlists=lambda: [{"playlist": "Mix", "webradio": False}],
        )
        setattr(W, "mpd_control", fake)

    def tearDown(self) -> None:
        """Restore the module."""
        (store, load, sync, read_only, control, publish) = self.saved
        for name, value in (("store_presets", store), ("load_presets", load), ("sync_usb", sync),
                            ("usb_read_only", read_only), ("mpd_control", control)):
            setattr(W, name, value)
        setattr(W.Commands, "publish", publish)

    def _execute(self, cmd: str, args: dict):
        """Call the /execute handler directly."""
        return W.execute(W.ExecuteRequest(cmd=cmd, args=args))

    def test_preset_saved(self) -> None:
        """A saved preset is published and answered normally."""
        setattr(W, "store_presets", lambda presets: None)
        self.assertIsNone(self._execute("preset", {"preset": "preset1", "playlist": "Mix"}))
        self.assertEqual(len(self.published), 1)

    def test_preset_failed(self) -> None:
        """A failed preset is answered with 500, the reason, and not published."""
        setattr(W, "store_presets", lambda presets: "Input/output error")
        response = self._execute("preset", {"preset": "preset1", "playlist": "Mix"})
        self.assertEqual(response.status_code, 500)
        self.assertIn(b"Input/output error", response.body)
        self.assertEqual(self.published, [])

    def test_read_only_message(self) -> None:
        """On a read-only stick the page is told so."""
        setattr(W, "store_presets", lambda presets: "Read-only file system")
        setattr(W, "usb_read_only", lambda: True)
        response = self._execute("preset", {"preset": "preset1", "playlist": "Mix"})
        self.assertIn("alleen-lezen", response.body.decode())

    def test_playlist(self) -> None:
        """A playlist change is synced; a refused one and a failed sync give 500."""
        self.assertEqual(self._execute("modify", {"action": "Add", "playlist": "Mix", "song": None}),
                         [{"playlist": "Mix", "webradio": False}])
        response = self._execute("modify", {"action": "Remove", "playlist": "Mix", "song": "a"})
        self.assertEqual(response.status_code, 500)
        setattr(W, "sync_usb", lambda reason: "USB stick not mounted")
        response = self._execute("modify", {"action": "Add", "playlist": "Mix", "song": None})
        self.assertIn("Er is geen USB-stick", response.body.decode())

    def test_networks_unavailable(self) -> None:
        """No WiFi network list is answered with 503 through the same path."""
        saved = W.get_wifi_networks
        setattr(W, "get_wifi_networks", lambda: None)
        try:
            response = self._execute("networks", {})
        finally:
            setattr(W, "get_wifi_networks", saved)
        self.assertEqual(response.status_code, 503)
        self.assertIn("Wifi-netwerken", response.body.decode())


if __name__ == "__main__":
    unittest.main()
