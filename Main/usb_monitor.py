#!/usr/bin/env python3
"""

  ####   #####     ##    #####      #     ####
 #    #  #    #   #  #   #    #     #    #    #
 #    #  #    #  #    #  #    #     #    #    #
 #    #  #####   ######  #    #     #    #    #
 #    #  #   #   #    #  #    #     #    #    #
  ####   #    #  #    #  #####      #     ####

Created on December 15, 2026
@author:        Henk Stevens & Olaf Mastenbroek & Onno Janssen
@copyright:     Copyright 2026, Oradio Stichting
@license:       GNU General Public License (GPL)
@organization:  Oradio Stichting
@version:       1
@email:         oradioinfo@stichtingoradio.nl
@status:        Development
@summary: USB stick error monitor (issue #582, R4)
    Collects errors on the USB stick, writes every one to usb.log and raises
    one incident per kind of error per boot.

    Kinds of error, each its own incident:
      - the FAT driver reporting damage on the stick       USB_STICK_FS_ERROR
      - a read or write the block layer could not complete USB_STICK_IO_ERROR
      - the kernel switching the stick to read-only        USB_STICK_READ_ONLY
        (errors=remount-ro, R2)
      - the USB device being reset                          USB_STICK_RESET
      - MPD failing to open or decode a file                USB_STICK_MPD_ERROR

    Two sources:
      - The kernel log, followed by USBMonitor, a thread of this module.
        Read with 'sudo -n journalctl -k', as eindcontrole.py does: the journal
        is volatile on an Oradio, so this costs no SD card writes. From the
        start of the boot, so errors from the mount at boot, before this
        monitor ran, are counted too.
      - MPD's own 'error' status field, passed in by mpd_monitor through
        report_mpd_error(). Structured, so it does not depend on the format or
        level of mpd.log. It covers playback: a file that cannot be opened or
        decoded, including a readable file whose contents were damaged, which
        the kernel does not report. A folder MPD cannot read while scanning
        does not reach that field, but the read error behind it is in the
        kernel log.

    The first of a kind in a boot is published as an incident, which
    IncidentHandler sends to RMS. Repeats in the same boot are only counted:
    each is written to usb.log with its running count, so a stick that fails
    on every read does not flood RMS with thousands of identical incidents,
    while usb.log (which RMS can upload) still shows how often it happened.
    The incidents are for information: nothing is repaired or restarted
    because of them (decision 13).

    "Per boot" survives a restart of the Oradio service: what was already
    reported, the counts, and how far the kernel log was read are kept in
    /run/oradio, which is RAM and is emptied by a reboot.

    Every sd* device is taken to be the stick: on an Oradio the SD card is
    mmcblk0 and the stick is the only USB storage device.
"""
import atexit
import json
import re
from os import read, replace, set_blocking
from subprocess import DEVNULL, PIPE, Popen, TimeoutExpired
from threading import Lock
from time import strftime

##### Oradio modules ######################################
from singleton import singleton
from log_service import oradio_log
from utilities import ThreadTemplate
from constants import LOGGING_PATH, LOG_USB
from messaging import (
    Incidents,
    IncidentMessage,
    USB_SOURCE,
    USB_STICK_FS_ERROR,
    USB_STICK_IO_ERROR,
    USB_STICK_READ_ONLY,
    USB_STICK_RESET,
    USB_STICK_MPD_ERROR,
    USB_MONITOR_START_FAILED,
    USB_MONITOR_STOPPED,
)

##### LOCAL constants #####################################

# What was reported this boot, the counts, and the journal cursor. In
# /run/oradio, which oradio.service creates for the Oradio user
# (RuntimeDirectory=) and keeps across a restart of the service
# (RuntimeDirectoryPreserve=): RAM, empty after a reboot, so exactly the
# lifetime "per boot" needs, without writing to the SD card. Run outside the
# service the directory may be missing; then the state is only kept in memory
# and save() logs a warning.
STATE_FILE = "/run/oradio/usb_errors.json"

# usb.log is shared with usb-drive.sh and tools/USB_sync.sh; every writer
# appends, so the lines interleave cleanly.
USB_LOG_FILE = str(LOGGING_PATH / LOG_USB)

# Seconds between polls of the kernel log. Errors are not urgent to the second,
# and a slower poll costs nothing in what is caught: each poll reads it all.
POLL_INTERVAL = 1.0

# Every occurrence up to this count is written to usb.log, then only every
# LOG_EVERY_NTH-th. A dying stick can produce an I/O error per sector read, and
# usb.log is on the SD card.
LOG_EACH_UP_TO = 20
LOG_EVERY_NTH = 100

# Longest log line copied into usb.log or an incident.
MAX_LINE = 300

# Seconds journalctl may take to stop when the monitor stops.
JOURNAL_STOP_TIMEOUT = 2.0

# Kernel name of the stick or one of its partitions: sda, sda1, sdb1 ...
_DEV = r"(?P<dev>sd[a-z]+[0-9]*)"

# Kernel log patterns, first match wins. The read-only switch is itself a
# FAT-fs line, so it comes before the general FAT-fs error.
KERNEL_PATTERNS: tuple[tuple[str, re.Pattern], ...] = (
    (USB_STICK_READ_ONLY, re.compile(rf"FAT-fs \({_DEV}\): .*read-only")),
    # Two FAT-fs lines are not errors. The dirty-bit notice is routine: power
    # is cut to switch an Oradio off, and R1 deliberately mounts without fsck.
    # The charset notice is about the mount options.
    (USB_STICK_FS_ERROR, re.compile(
        rf"FAT-fs \({_DEV}\): (?!.*(?:not properly unmounted|IO charset))")),
    # "I/O error, dev sda, sector ...", "Buffer I/O error on dev sda1, ..."
    # and "critical medium error, dev sda, ...".
    (USB_STICK_IO_ERROR, re.compile(
        rf"(?:I/O error|critical \w+ error),? (?:on )?dev {_DEV}\b")),
    # "usb 1-1: reset high-speed USB device number 2 using dwc_otg". A removal
    # logs "USB disconnect" instead, so pulling the stick out is not a reset.
    (USB_STICK_RESET, re.compile(r"usb (?P<dev>\d+-[\d.]+): reset \S+ USB device")),
)

# MPD errors that are not about the stick: the audio output (ALSA) and mixer,
# and internet streams. Not plain "output": a read error on the stick is
# reported as "Input/output error".
MPD_EXCLUDE = re.compile(r"\balsa\b|audio output|\boutput:|mixer|https?://", re.IGNORECASE)


##### Classification ######################################

def classify_kernel_line(line: str) -> str | None:
    """
    Return the incident a kernel log line stands for, or None.

    Args:
        line: One kernel log message.

    Returns:
        One of the USB_STICK_* incidents, or None if the line is not a stick error.
    """
    for kind, pattern in KERNEL_PATTERNS:
        if pattern.search(line):
            return kind
    return None


def classify_mpd_error(error: str) -> str | None:
    """
    Return USB_STICK_MPD_ERROR if MPD's status error is about a file it plays.

    Args:
        error: The 'error' field of MPD's status.

    Returns:
        USB_STICK_MPD_ERROR, or None if it is empty or about something else.
    """
    if error.strip() and not MPD_EXCLUDE.search(error):
        return USB_STICK_MPD_ERROR
    return None


##### Per-boot tally ######################################

class ErrorTally:
    """
    Count stick errors per kind and decide what is written and published.

    Kept apart from the thread so it can be tested without journalctl or MPD.
    The state lives in STATE_FILE so that a restart of the Oradio service in
    the same boot neither reports a kind again nor rereads the kernel log.
    Called from the monitor thread and from mpd_monitor's thread, hence the lock.
    """

    def __init__(self, state_file: str = STATE_FILE, usb_log: str = USB_LOG_FILE) -> None:
        """
        Load the state of this boot, if any.

        Args:
            state_file: Where the per-boot state is kept.
            usb_log:    The log every occurrence is written to.
        """
        self._state_file = state_file
        self._usb_log = usb_log
        self._lock = Lock()
        self.counts: dict[str, int] = {}
        self.sent: set[str] = set()
        self.cursor: str | None = None
        self._dirty = False
        self._log_failed = False
        self._save_failed = False
        self._load()

    def _load(self) -> None:
        """Read STATE_FILE; a missing or unreadable one means a fresh boot."""
        try:
            with open(self._state_file, encoding="utf-8") as file:
                state = json.load(file)
            self.counts = {str(k): int(v) for k, v in state.get("counts", {}).items()}
            self.sent = {str(k) for k in state.get("sent", [])}
            cursor = state.get("cursor")
            self.cursor = str(cursor) if cursor else None
        except FileNotFoundError:
            pass
        except (OSError, ValueError, TypeError, AttributeError) as ex_err:
            oradio_log.warning("Ignoring unreadable '%s': %s", self._state_file, ex_err)

    def save(self) -> None:
        """Write the state if it changed, through a temporary file and a rename."""
        with self._lock:
            if not self._dirty:
                return
            tmp = self._state_file + ".tmp"
            try:
                with open(tmp, "w", encoding="utf-8") as file:
                    json.dump({"counts": self.counts, "sent": sorted(self.sent),
                               "cursor": self.cursor}, file)
                replace(tmp, self._state_file)
                self._dirty = False
                self._save_failed = False
            except OSError as ex_err:
                # Once per run of failures, not at every poll: outside
                # oradio.service /run/oradio may not exist, and then every
                # save fails. The state is still kept in memory.
                if not self._save_failed:
                    oradio_log.warning("Could not save '%s': %s", self._state_file, ex_err)
                    self._save_failed = True

    def set_cursor(self, cursor: str) -> None:
        """
        Remember how far the kernel log was read.

        Args:
            cursor: journalctl cursor of the last entry handled.
        """
        with self._lock:
            if cursor and cursor != self.cursor:
                self.cursor = cursor
                self._dirty = True

    def record(self, kind: str, source: str, line: str) -> None:
        """
        Count one occurrence, write it to usb.log, and publish the first of its kind.

        Args:
            kind:   The USB_STICK_* incident it stands for.
            source: "kernel" or "mpd", for the log line and the incident details.
            line:   The error as its source reported it.
        """
        line = line.strip()[:MAX_LINE]
        with self._lock:
            count = self.counts.get(kind, 0) + 1
            self.counts[kind] = count
            self._dirty = True
            first = kind not in self.sent
            # Marked sent before publishing: publish() queues and does not fail
            # in a way this could retry, and a second incident is what this avoids.
            self.sent.add(kind)

        if count <= LOG_EACH_UP_TO or count % LOG_EVERY_NTH == 0:
            self._write_usb_log(f"Stick error: {kind} (#{count} this boot) [{source}] {line}")

        if first:
            oradio_log.warning("USB stick error: %s [%s] %s", kind, source, line)
            Incidents.publish(IncidentMessage(USB_SOURCE, kind, details=f"[{source}] {line}"))

    def _write_usb_log(self, message: str) -> None:
        """
        Append one line to usb.log in usb-drive.sh's format.

        Args:
            message: The text after the timestamp.
        """
        try:
            with open(self._usb_log, "a", encoding="utf-8") as file:
                file.write(f"{strftime('%Y-%m-%d %H:%M:%S')} {message}\n")
            self._log_failed = False
        except OSError as ex_err:
            # Logged once per run of failures, not once per stick error.
            if not self._log_failed:
                oradio_log.error("Could not write '%s': %s", self._usb_log, ex_err)
                self._log_failed = True


# The one tally of this process, shared by the monitor thread and
# report_mpd_error(). Created on first use, so importing this module reads
# nothing.
_TALLY: ErrorTally | None = None
_TALLY_LOCK = Lock()


def shared_tally() -> ErrorTally:
    """
    Return this process's ErrorTally, loading this boot's state on first use.

    Returns:
        The shared ErrorTally.
    """
    global _TALLY   # pylint: disable=global-statement
    with _TALLY_LOCK:
        if _TALLY is None:
            _TALLY = ErrorTally()
        return _TALLY


def report_mpd_error(error: str) -> None:
    """
    Count an error MPD reported in its status, if it is about a file it plays.

    Called by mpd_monitor once per new error text. Never raises: reporting must
    not disturb the MPD monitor.

    Args:
        error: The 'error' field of MPD's status.
    """
    kind = classify_mpd_error(error)
    if kind is None:
        return
    try:
        tally = shared_tally()
        tally.record(kind, "mpd", error)
        tally.save()
    except Exception as ex_err:      # pylint: disable=broad-exception-caught
        oradio_log.error("Could not record MPD error '%s': %s", error, ex_err)


##### Monitor thread ######################################

@singleton
class USBMonitor(ThreadTemplate):
    """
    Background thread that feeds kernel log messages to the shared ErrorTally.

    Polls once a second, reading journalctl's output without blocking.
    """

    # A crash restarts the run; it continues from the cursor in the tally,
    # so nothing is counted twice.
    restart_on_crash = True

    def __init__(self) -> None:
        """Set up internal state; the thread starts with start()."""
        super().__init__(interval=POLL_INTERVAL, name="USBMonitor")
        self._tally: ErrorTally | None = None
        self._journal: Popen | None = None
        self._journal_buffer = b""
        self._control_lock = Lock()
        self._stop_requested = False

        # Stop journalctl when the process exits without stop(), as a module
        # test or a hand-started Oradio does. Under oradio.service systemd ends
        # it with the service anyway; elsewhere 'journalctl -f' would linger
        # until the next kernel message hits the closed pipe.
        atexit.register(self._stop_journal)

##### Kernel log ##########################################

    def _start_journal(self) -> None:
        """Start journalctl following the kernel log from where the last run stopped."""
        assert self._tally is not None
        command = ["sudo", "-n", "journalctl", "-k", "-f", "-n", "all",
                   "-o", "json", "--no-pager"]
        if self._tally.cursor:
            command += ["--after-cursor", self._tally.cursor]
        else:
            command += ["-b"]
        self._journal = Popen(command, stdin=DEVNULL, stdout=PIPE, stderr=PIPE)  # pylint: disable=consider-using-with
        assert self._journal.stdout is not None
        set_blocking(self._journal.stdout.fileno(), False)
        self._journal_buffer = b""

    def _read_journal(self) -> None:
        """
        Handle every complete kernel log entry journalctl has written so far.

        Raises:
            RuntimeError: journalctl ended, e.g. because sudo refused. That is
                a crash to ThreadTemplate, which restarts the run.
        """
        assert self._journal is not None and self._journal.stdout is not None
        ended = False
        while True:
            try:
                chunk = read(self._journal.stdout.fileno(), 65536)
            except BlockingIOError:
                break
            if not chunk:
                ended = True
                break
            self._journal_buffer += chunk

        *entries, self._journal_buffer = self._journal_buffer.split(b"\n")
        for raw in entries:
            self._handle_journal_entry(raw)

        if ended:
            code = self._journal.wait()
            error = self._journal.stderr.read().decode(errors="replace").strip() if self._journal.stderr else ""
            self._journal = None
            raise RuntimeError(f"journalctl ended with exit code {code}: {error[:MAX_LINE]}")

    def _handle_journal_entry(self, raw: bytes) -> None:
        """
        Classify one journalctl JSON entry and remember its cursor.

        Args:
            raw: One line of 'journalctl -o json' output.
        """
        assert self._tally is not None
        if not raw.strip():
            return
        try:
            entry = json.loads(raw)
        except ValueError:
            return
        message = entry.get("MESSAGE", "")
        # journalctl writes a message that is not valid UTF-8 as a list of bytes.
        if isinstance(message, list):
            message = bytes(message).decode(errors="replace")
        kind = classify_kernel_line(str(message))
        if kind:
            self._tally.record(kind, "kernel", str(message))
        self._tally.set_cursor(entry.get("__CURSOR", ""))

    def _stop_journal(self) -> None:
        """Stop journalctl, killing it if it does not stop in time."""
        if self._journal is None:
            return
        try:
            self._journal.terminate()
            self._journal.wait(JOURNAL_STOP_TIMEOUT)
        except TimeoutExpired:
            self._journal.kill()
            self._journal.wait()
        except OSError:
            pass
        self._journal = None

##### ThreadTemplate overrides ############################

    def setup(self) -> None:
        """Take the shared tally and start journalctl."""
        self._tally = shared_tally()
        self._start_journal()

    def do_work(self) -> None:
        """Read the kernel log and save the state if anything changed."""
        assert self._tally is not None
        try:
            self._read_journal()
        finally:
            self._tally.save()

    def teardown(self) -> None:
        """Stop journalctl and save the state."""
        self._stop_journal()
        if self._tally is not None:
            self._tally.save()

    def on_stopped(self) -> None:
        """Report the monitor ending, unless it was told to stop."""
        if self._stop_requested or self.exception is None:
            oradio_log.info("USB monitor stopped on request")
            return
        Incidents.publish(
            IncidentMessage(USB_SOURCE, USB_MONITOR_STOPPED, details=self.stop_reason())
        )

##### Public API ##########################################

    def start(self) -> None:
        """Start the monitor thread; a no-op if it is already running."""
        with self._control_lock:
            if self.is_alive():
                oradio_log.debug("USB monitor already running")
                return
            self._stop_requested = False
            if not self.safe_start() or self.crashed:
                oradio_log.error("USB monitor failed to start: %s", self.exception)
                Incidents.publish(IncidentMessage(USB_SOURCE, USB_MONITOR_START_FAILED))
                return
            oradio_log.info("USB monitor started")

    def stop(self) -> None:
        """Stop the monitor thread and wait for it to end."""
        with self._control_lock:
            self._stop_requested = True
            self.safe_stop()


##### Stand-alone entry point #############################

if __name__ == "__main__":

    import sys      # pylint: disable=ungrouped-imports

    def _classify_stdin() -> None:
        """
        Print each kernel log line from stdin that counts as a stick error, with its kind.

        For checking the patterns on a Pi:
          sudo journalctl -k -b -o cat | python3 usb_monitor.py
        """
        for line in sys.stdin:
            kind = classify_kernel_line(line)
            if kind:
                print(f"{kind}: {line.rstrip()}")

    _classify_stdin()
