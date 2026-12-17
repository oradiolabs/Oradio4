"""
Unit test of the USB stick error monitor (issue #582, R4).

Checks which kernel log lines and MPD status errors count as stick errors, that
each kind is published once per boot while every occurrence is counted, that
usb.log is thinned out after many repeats, that the per-boot state survives a
restart, that journalctl's output is read without blocking, and that
mpd_monitor reports a repeated MPD error only once. No Pi, journal, MPD or
stick is needed.

Runs in the regression test (python -m oradiotest run --suite regression), in a process
of its own. Alone, from the root of the repo:
    python -m pytest -p oradiotest.pytest_plugin tests/unit/test_usb_monitor.py
"""
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "Main"))

# After the path set-up above, which this import needs.
import usb_monitor as M  # noqa: E402  pylint: disable=wrong-import-position

# pylint: disable=protected-access; the journal reader and MPD worker are internal

KERNEL_ERRORS = {
    "FAT-fs (sda1): error, fat_get_cluster: invalid cluster chain (i_pos 5124)": M.USB_STICK_FS_ERROR,
    "FAT-fs (sda1): Directory bread(block 32768) failed": M.USB_STICK_FS_ERROR,
    "FAT-fs (sda1): Filesystem has been set read-only": M.USB_STICK_READ_ONLY,
    "I/O error, dev sda, sector 2048 op 0x0:(READ) flags 0x80700 phys_seg 1 prio class 0":
        M.USB_STICK_IO_ERROR,
    "blk_update_request: I/O error, dev sdb, sector 63 op 0x1:(WRITE) flags 0x800": M.USB_STICK_IO_ERROR,
    "Buffer I/O error on dev sda1, logical block 0, async page read": M.USB_STICK_IO_ERROR,
    "critical medium error, dev sda, sector 4096 op 0x0:(READ)": M.USB_STICK_IO_ERROR,
    "usb 1-1: reset high-speed USB device number 2 using dwc_otg": M.USB_STICK_RESET,
    "usb 1-1.3: reset full-speed USB device number 4 using xhci_hcd": M.USB_STICK_RESET,
}

KERNEL_NOT_ERRORS = (
    "FAT-fs (sda1): Volume was not properly unmounted. Some data may be corrupt. Please run fsck.",
    "FAT-fs (sda1): utf8 is not a recommended IO charset for FAT filesystems, filesystem will be case sensitive!",
    "usb 1-1: USB disconnect, device number 2",
    "usb 1-1: new high-speed USB device number 3 using dwc_otg",
    "sd 0:0:0:0: [sda] 30031872 512-byte logical blocks: (15.4 GB/14.3 GiB)",
    "I/O error, dev mmcblk0, sector 2048 op 0x0:(READ)",
    "EXT4-fs (mmcblk0p2): mounted filesystem with ordered data mode",
)

MPD_ERRORS = (
    'Failed to decode "Pop/01 Song.mp3"',
    'Failed to open "Pop/02.mp3": Input/output error',
    "Pop/03.mp3: Invalid data found when processing input",
)

MPD_NOT_ERRORS = (
    "",
    'Failed to open "Oradio" (alsa); Failed to open ALSA device "default": Device or resource busy',
    "Failed to open audio output",
    'Failed to open "http://icecast.example/stream": timeout',
)


class ClassifyTest(unittest.TestCase):
    """classify_kernel_line() and classify_mpd_error()."""

    def test_kernel_errors(self) -> None:
        """Every stick error line maps to its kind."""
        for line, kind in KERNEL_ERRORS.items():
            with self.subTest(line=line):
                self.assertEqual(M.classify_kernel_line(line), kind)

    def test_kernel_not_errors(self) -> None:
        """Routine notices and other devices are not stick errors."""
        for line in KERNEL_NOT_ERRORS:
            with self.subTest(line=line):
                self.assertIsNone(M.classify_kernel_line(line))

    def test_mpd_errors(self) -> None:
        """Open and decode failures count; output, mixer and streams do not."""
        for error in MPD_ERRORS:
            with self.subTest(error=error):
                self.assertEqual(M.classify_mpd_error(error), M.USB_STICK_MPD_ERROR)
        for error in MPD_NOT_ERRORS:
            with self.subTest(error=error):
                self.assertIsNone(M.classify_mpd_error(error))


class TallyTest(unittest.TestCase):
    """ErrorTally: one incident per kind per boot, every occurrence counted."""

    def setUp(self) -> None:
        """Temporary state file and usb.log; capture published incidents."""
        self.tmp = tempfile.mkdtemp()
        self.state = os.path.join(self.tmp, "state.json")
        self.usb_log = os.path.join(self.tmp, "usb.log")
        self.published: list = []
        self._publish = M.Incidents.publish
        setattr(M.Incidents, "publish", staticmethod(self.published.append))

    def tearDown(self) -> None:
        """Restore Incidents.publish."""
        setattr(M.Incidents, "publish", self._publish)

    def _log_lines(self) -> list[str]:
        """Return the lines written to the temporary usb.log."""
        if not os.path.exists(self.usb_log):
            return []
        with open(self.usb_log, encoding="utf-8") as file:
            return file.read().splitlines()

    def test_once_per_kind(self) -> None:
        """Repeats are counted and logged but published only once per kind."""
        tally = M.ErrorTally(self.state, self.usb_log)
        for _ in range(3):
            tally.record(M.USB_STICK_IO_ERROR, "kernel", "I/O error, dev sda, sector 1")
        tally.record(M.USB_STICK_READ_ONLY, "kernel", "FAT-fs (sda1): Filesystem has been set read-only")
        self.assertEqual([m.message for m in self.published],
                         [M.USB_STICK_IO_ERROR, M.USB_STICK_READ_ONLY])
        self.assertEqual(self.published[0].source, M.USB_SOURCE)
        self.assertIn("[kernel] I/O error, dev sda", self.published[0].details)
        self.assertEqual(tally.counts[M.USB_STICK_IO_ERROR], 3)
        lines = self._log_lines()
        self.assertEqual(len(lines), 4)
        self.assertIn("(#3 this boot)", lines[2])

    def test_log_thinned(self) -> None:
        """After LOG_EACH_UP_TO occurrences only every LOG_EVERY_NTH-th is logged."""
        tally = M.ErrorTally(self.state, self.usb_log)
        for _ in range(250):
            tally.record(M.USB_STICK_IO_ERROR, "kernel", "I/O error, dev sda")
        self.assertEqual(len(self.published), 1)
        self.assertEqual(len(self._log_lines()), M.LOG_EACH_UP_TO + 2)   # plus #100 and #200

    def test_state_survives_restart(self) -> None:
        """A new tally in the same boot keeps the counts, the sent kinds and the cursor."""
        tally = M.ErrorTally(self.state, self.usb_log)
        tally.record(M.USB_STICK_FS_ERROR, "kernel", "FAT-fs (sda1): error")
        tally.set_cursor("s=abc;i=12")
        tally.save()

        again = M.ErrorTally(self.state, self.usb_log)
        again.record(M.USB_STICK_FS_ERROR, "kernel", "FAT-fs (sda1): error")
        self.assertEqual(len(self.published), 1)
        self.assertEqual(again.counts[M.USB_STICK_FS_ERROR], 2)
        self.assertEqual(again.cursor, "s=abc;i=12")

    def test_unreadable_state(self) -> None:
        """A damaged state file is ignored, as on a fresh boot."""
        with open(self.state, "w", encoding="utf-8") as file:
            file.write("{not json")
        tally = M.ErrorTally(self.state, self.usb_log)
        self.assertEqual(tally.counts, {})
        self.assertIsNone(tally.cursor)

    def test_save_failure_warned_once(self) -> None:
        """A state file that cannot be written is warned about once, not at every save."""
        tally = M.ErrorTally(os.path.join(self.tmp, "missing", "state.json"), self.usb_log)
        with mock.patch.object(M.oradio_log, "warning") as warning:
            for cursor in ("c1", "c2", "c3"):
                tally.set_cursor(cursor)
                tally.save()
        self.assertEqual(warning.call_count, 1)
        self.assertEqual(tally.cursor, "c3")


class _FakeMPDService:  # pylint: disable=too-few-public-methods
    """Answers the idle and status calls of mpd_monitor's worker."""

    def __init__(self, statuses: list[dict]) -> None:
        self.statuses = statuses

    def _execute(self, cmd: str, *_args):
        """One idle event per call; the next status from the list."""
        if cmd == "idle":
            return ["player"]
        if cmd == "status":
            return self.statuses.pop(0)
        return []


class MpdErrorTest(unittest.TestCase):
    """report_mpd_error() and mpd_monitor passing MPD's status error on."""

    def setUp(self) -> None:
        """A fresh shared tally on temporary files; capture incidents; no sleeping."""
        self.tmp = tempfile.mkdtemp()
        M._TALLY = M.ErrorTally(os.path.join(self.tmp, "state.json"),
                                os.path.join(self.tmp, "usb.log"))
        self.published: list = []
        self._publish = M.Incidents.publish
        setattr(M.Incidents, "publish", staticmethod(self.published.append))

    def tearDown(self) -> None:
        """Restore Incidents.publish and drop the test tally."""
        setattr(M.Incidents, "publish", self._publish)
        M._TALLY = None

    def test_report(self) -> None:
        """A file error is counted and published once; an output error is ignored."""
        M.report_mpd_error(MPD_ERRORS[0])
        M.report_mpd_error(MPD_ERRORS[1])
        M.report_mpd_error(MPD_NOT_ERRORS[1])
        self.assertEqual(M.shared_tally().counts, {M.USB_STICK_MPD_ERROR: 2})
        self.assertEqual([m.message for m in self.published], [M.USB_STICK_MPD_ERROR])
        self.assertTrue(os.path.exists(os.path.join(self.tmp, "state.json")))

    def test_monitor_reports_new_text_only(self) -> None:
        """The same error in later statuses is reported once; after it clears, again."""
        import mpd_monitor   # pylint: disable=import-outside-toplevel
        setattr(mpd_monitor, "sleep", lambda _seconds: None)
        same = {"state": "stop", "error": MPD_ERRORS[0]}
        service = _FakeMPDService([same, dict(same), {"state": "play"}, dict(same)])
        worker = mpd_monitor._MPDMonitorWorker(service)       # type: ignore[arg-type]
        for _ in range(4):
            worker.do_work()
        self.assertEqual(M.shared_tally().counts, {M.USB_STICK_MPD_ERROR: 2})
        self.assertEqual(len(self.published), 1)


class _FakeJournal:  # pylint: disable=too-few-public-methods
    """Stands in for the journalctl Popen: a pipe the test writes JSON lines to."""

    def __init__(self) -> None:
        read_fd, self.write_fd = os.pipe()
        self.stdout = os.fdopen(read_fd, "rb", buffering=0)
        os.set_blocking(read_fd, False)
        self.stderr = None

    def wait(self, _timeout: float | None = None) -> int:
        """Exit code of a journalctl that ended."""
        return 1


class JournalTest(unittest.TestCase):
    """The monitor reads journalctl's JSON output without blocking."""

    def setUp(self) -> None:
        """A monitor with a fake journal and a temporary tally."""
        self.tmp = tempfile.mkdtemp()
        self.published: list = []
        self._publish = M.Incidents.publish
        setattr(M.Incidents, "publish", staticmethod(self.published.append))
        self.monitor = M.USBMonitor()
        self.monitor._tally = M.ErrorTally(os.path.join(self.tmp, "state.json"),
                                           os.path.join(self.tmp, "usb.log"))
        self.journal = _FakeJournal()
        self.monitor._journal = self.journal      # type: ignore[assignment]
        self.monitor._journal_buffer = b""

    def tearDown(self) -> None:
        """Restore Incidents.publish."""
        setattr(M.Incidents, "publish", self._publish)
        self.journal.stdout.close()

    def test_entries_cursor_and_end(self) -> None:
        """Errors are recorded, the cursor kept, and journalctl ending is a crash."""
        os.write(self.journal.write_fd,
                 b'{"MESSAGE":"FAT-fs (sda1): Volume was not properly unmounted.","__CURSOR":"c1"}\n'
                 b'{"MESSAGE":"Buffer I/O error on dev sda1, logical block 7","__CURSOR":"c2"}\n'
                 b'{"MESSAGE":[70,65,84,45,102,115,32,40,115,100,97,49,41,58,32,101,114,114,111,114],'
                 b'"__CURSOR":"c3"}\n{"MESSAGE":"half')
        self.monitor._read_journal()                       # no data left: returns, no block
        tally = self.monitor._tally
        assert tally is not None
        self.assertEqual(tally.counts, {M.USB_STICK_IO_ERROR: 1, M.USB_STICK_FS_ERROR: 1})
        self.assertEqual(tally.cursor, "c3")
        self.assertEqual(self.monitor._journal_buffer, b'{"MESSAGE":"half')

        os.close(self.journal.write_fd)
        with self.assertRaises(RuntimeError):
            self.monitor._read_journal()
        self.assertIsNone(self.monitor._journal)


if __name__ == "__main__":
    unittest.main()
