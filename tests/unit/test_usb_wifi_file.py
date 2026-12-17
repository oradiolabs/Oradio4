"""
Unit test of the USB Wi-Fi file import when the file cannot be removed (issue #582, R6).

A stick the kernel switched to read-only answers EROFS when the imported
Wifi_invoer.json is removed. That must be logged and reported as an incident,
not escape from the import thread. No Pi, NetworkManager or stick is needed.

Runs in the regression test (python -m oradiotest run --suite regression), in a process
of its own. Alone, from the root of the repo:
    python -m pytest -p oradiotest.pytest_plugin tests/unit/test_usb_wifi_file.py
"""
import errno
import json
import os
import sys
import tempfile
import types
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "Main"))

# usb_service imports wifi_service, which needs D-Bus and NetworkManager.
# Only the two names usb_service takes from it are needed here.
if "wifi_service" not in sys.modules:
    _STUB = types.ModuleType("wifi_service")
    setattr(_STUB, "networkmanager_add", lambda ssid, pswd: True)
    setattr(_STUB, "nm_available", lambda: True)
    sys.modules["wifi_service"] = _STUB

# After the path set-up and the stub above, which this import needs.
import usb_service as S  # noqa: E402  pylint: disable=wrong-import-position


class WifiFileTest(unittest.TestCase):
    """_import_usb_wifi_networks() removing the file it imported."""

    def setUp(self) -> None:
        """A Wi-Fi file on a temporary stick; capture incidents and syncs."""
        self.tmp = tempfile.mkdtemp()
        self.wifi_file = os.path.join(self.tmp, "Wifi_invoer.json")
        with open(self.wifi_file, "w", encoding="utf-8") as file:
            json.dump({"networks": [{"SSID": "Home", "PASSWORD": "secret12"}]}, file)
        self.saved = (S.USB_WIFI_FILE, S.Incidents.publish, S.sync_usb, S.networkmanager_add)
        S.USB_WIFI_FILE = self.wifi_file
        self.published: list = []
        self.added: list = []
        setattr(S.Incidents, "publish", staticmethod(self.published.append))
        setattr(S, "sync_usb", lambda reason: None)
        setattr(S, "networkmanager_add", self._add)

    def _add(self, ssid: str, _pswd: str) -> bool:
        """Record a network handed to NetworkManager; it accepts every one."""
        self.added.append(ssid)
        return True

    def tearDown(self) -> None:
        """Restore the module."""
        (S.USB_WIFI_FILE, publish, sync, add) = self.saved
        setattr(S.Incidents, "publish", publish)
        setattr(S, "sync_usb", sync)
        setattr(S, "networkmanager_add", add)

    def test_removed(self) -> None:
        """An imported file is removed and nothing is reported."""
        S.USBObserver._import_usb_wifi_networks()        # pylint: disable=protected-access
        self.assertEqual(self.added, ["Home"])
        self.assertFalse(os.path.exists(self.wifi_file))
        self.assertEqual(self.published, [])

    def test_read_only_stick(self) -> None:
        """EROFS on removal is reported with its reason; the file stays."""
        refused = OSError(errno.EROFS, os.strerror(errno.EROFS))
        with mock.patch.object(S, "remove", side_effect=refused):
            S.USBObserver._import_usb_wifi_networks()    # pylint: disable=protected-access
        self.assertEqual(self.added, ["Home"])
        self.assertTrue(os.path.exists(self.wifi_file))
        self.assertEqual([m.message for m in self.published], [S.USB_FILE_FAILED])
        self.assertIn("Read-only file system", self.published[0].details)


if __name__ == "__main__":
    unittest.main()
