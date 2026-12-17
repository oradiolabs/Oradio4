#!/usr/bin/env python3
"""
  ####   #####     ##    #####      #     ####
 #    #  #    #   #  #   #    #     #    #    #
 #    #  #    #  #    #  #    #     #    #    #
 #    #  #####   ######  #    #     #    #    #
 #    #  #   #   #    #  #    #     #    #    #
  ####   #    #  #    #  #####      #     ####

Created on January 10, 2025
@author:        Henk Stevens & Olaf Mastenbroek & Onno Janssen
@copyright:     Copyright 2024, Oradio Stichting
@license:       GNU General Public License (GPL)
@organization:  Oradio Stichting
@version:       2
@email:         oradioinfo@stichtingoradio.nl
@status:        Development
@references:
    https://python-mpd2.readthedocs.io/en/latest/topics/commands.html
@summary:
    Oradio MPD event monitor module
    - Automatic reconnect if MPD is down or connection drops
    - Composes an MPDService connection and a background _MPDMonitorWorker
      (built on ThreadTemplate, utilities.py), so the monitor can be
      cleanly started, stopped and restarted, and reports crashes instead
      of dying silently.
"""
from os import path
from time import sleep
from collections import defaultdict
from mpd import MPDClient

##### Oradio modules ######################################
from log_service import oradio_log
from singleton import singleton
from mpd_service import MPDService, MPD_HOST, MPD_PORT
from utilities import ThreadTemplate
from usb_monitor import report_mpd_error
from messaging import (
    Incidents,
    IncidentMessage,
    MPD_SOURCE,
    MPD_MONITOR_FAILED,
)

##### LOCAL constants #####################################
# Mapping of MPD idle events to typical client actions
MPD_EVENT_ACTIONS = {
    "database":        "Database changed",                         # Consider updating your local song cache, e.g., client.listall() or client.list()
    "update":          "Database update in progress or finished",  # May want to refresh local state if needed
    "stored_playlist": "Stored playlist changed",                  # Refresh playlist info, e.g., client.listplaylists()
    "playlist":        "Current playlist changed",                 # Query client.playlistinfo() or client.playlistid()
    "player":          "Playback state changed",                   # Query client.status() and client.currentsong()
    "mixer":           "Volume/crossfade changed",                 # Query client.status() for volume or crossfade
    "output":          "Output devices changed",                   # Query client.outputs()
    "options":         "Global options changed",                   # Query client.status() (repeat, random, single, consume)
    "sticker":         "Song sticker changed",                     # Query client.sticker_list() if you use stickers
    "subscription":    "Subscription state changed",               # Typically used with mpd-subscribe
    "message":         "Message sent via MPD",                     # Rarely used; may need client.readmessages() if implemented
}

# Channel the wake-up client in MPDMonitor.stop() subscribes to. Its name is
# irrelevant to MPD; it only has to be one nobody else uses.
WAKE_CHANNEL = "oradio_monitor_wake"

# Connect/read timeout for that short-lived wake-up client. It talks to a
# local MPD; anything slower means MPD is not answering, and then the blocked
# idle() is not going to return on an event either.
WAKE_TIMEOUT = 2    # seconds

class _MPDMonitorWorker(ThreadTemplate):
    """
    Background worker that listens for MPD idle events and logs state
    changes on behalf of the owning MPDMonitor.

    One instance is created per MPDMonitor (see MPDMonitor.__init__) and
    reused across repeated start()/stop() cycles: ThreadTemplate itself is
    restartable, so a single _MPDMonitorWorker instance can be
    safe_start()ed and safe_stop()ped any number of times.

    Note:
        _execute() is a protected member of MPDService. Reaching into it
        from here (rather than from MPDService itself) is intentional:
        this worker and MPDMonitor together form the "MPD monitoring"
        feature, and MPDService deliberately doesn't grow a public
        arbitrary-command method just to serve this one caller.
    """

    # Restart itself if it crashes; see ThreadTemplate.restart_on_crash.
    # setup() rebuilds the snapshot from scratch. It costs seconds, which the backoff already allows for.
    restart_on_crash = True
    def __init__(self, mpd_service: MPDService) -> None:
        """
        Args:
            mpd_service: The MPDService connection to issue idle/status/
                listall commands against. Owned by the
                enclosing MPDMonitor, passed in rather than constructed
                here, so MPDMonitor controls the connection's lifetime.
        """
        super().__init__(interval=0.0, name="MPDMonitorWorker")
        self._mpd_service = mpd_service

        # Snapshot of MPD database: directory -> set of file paths.
        # Rebuilt from scratch in setup() at the start of every run.
        self._snapshot: dict[str, set] = defaultdict(set)

        # Last 'error' from MPD's status that was passed to report_mpd_error().
        # MPD keeps an error in its status until it is cleared, so every later
        # event batch sees the same one again; only a new text is reported.
        self._last_error = ""

##### Helpers #############################################

    def _build_initial_snapshot(self) -> None:
        """Build the initial snapshot of the MPD database (directory -> files)."""
        for song in self._mpd_service._execute("listall") or []:    # pylint: disable=protected-access
            if "file" in song:
                directory = path.dirname(song["file"])
                self._snapshot[directory].add(song["file"])

    def _handle_database_update(self) -> tuple[dict, dict]:
        """
        Compare the current MPD database against the stored snapshot.

        Detects files added or removed per directory and updates the snapshot
        to reflect the current state.

        Returns:
            tuple[dict, dict]: A pair of (added_per_dir, removed_per_dir), each
                mapping a directory path to a set of affected file paths.
        """
        added_per_dir   = defaultdict(set)
        removed_per_dir = defaultdict(set)

        # Build current snapshot; guard against _execute returning None on failure.
        current_snapshot = defaultdict(set)
        for song in self._mpd_service._execute("listall") or []:    # pylint: disable=protected-access
            if "file" in song:
                directory = path.dirname(song["file"])
                current_snapshot[directory].add(song["file"])

        # Compare old and new snapshots across the union of all known directories.
        all_dirs = set(self._snapshot.keys()) | set(current_snapshot.keys())
        for directory in all_dirs:
            old_songs = self._snapshot.get(directory, set())
            new_songs = current_snapshot.get(directory, set())
            added   = new_songs - old_songs
            removed = old_songs - new_songs
            if added:
                added_per_dir[directory] = added
            if removed:
                removed_per_dir[directory] = removed

        # Replace the stored snapshot with the current state.
        self._snapshot = current_snapshot
        return added_per_dir, removed_per_dir

##### ThreadTemplate overrides ############################

    def setup(self) -> None:
        """
        Build the initial MPD database snapshot for this run.

        Runs once at the start of every safe_start(), before do_work() is
        called for the first time. The snapshot is (re)created from scratch
        here so a restart (safe_stop() then safe_start()) doesn't carry
        over a stale snapshot from a previous run.
        """
        self._snapshot = defaultdict(set)
        self._build_initial_snapshot()
        self._last_error = ""

    def do_work(self) -> None:
        """
        Process a single batch of MPD idle events.

        Called repeatedly by the ThreadTemplate run loop. Since
        self._interval is 0, there's effectively no delay imposed between
        calls by the loop itself -- the blocking "idle" MPD command below
        is what naturally paces this under normal conditions. The
        sleep(1) calls on the error paths exist specifically to throttle
        retries when the idle call fails outright (e.g. MPD is down) or
        status reports an 'error' field, since otherwise there'd be no
        pacing at all in that case. A failed status call itself just gives
        an empty status, which is processed without a sleep.

        For each batch of events returned by a single idle call:
            - Fetches MPD status once for the whole batch.
            - Logs each event with its description.
            - Skips further processing if MPD reports an error.
            - Logs current song info for playlist/player events.
            - Diffs the database snapshot for database events.

        MPDMonitor.stop() ends a blocking idle() by making MPD emit a
        "subscription" event (see MPDMonitor.stop()). stop() sets the stop
        flag first, so self.stopping is already true when idle() returns,
        and the batch is dropped instead of processed -- it is the wake-up,
        not news. A falsy idle() result otherwise means a genuine failure
        (connection drop, lock timeout, retries exhausted -- _execute()
        already logs and publishes an incident for those).
        """
        # pylint: disable=protected-access

        # Block until one or more MPD events occur (or stop() wakes it, see above).
        events = self._mpd_service._execute("idle")

        if self.stopping:
            return  # Woken by stop(), or stopping anyway: not a failure, not news.

        if not events:
            oradio_log.error("MPD idle command returned no events or failed")
            sleep(1)
            return

        event_set  = set(events)
        detail_map = {event: MPD_EVENT_ACTIONS.get(event, "Unknown event") for event in events}

        # Fetch status once for the entire event batch.
        status = self._mpd_service._execute("status") or {}

        # Log each event with its human-readable description.
        for event, detail in detail_map.items():
            oradio_log.info("MPD event: %s → %s", event, detail)

        # Skip further processing if MPD has reported an error.
        error = status.get("error", "")
        if error:
            oradio_log.error(
                "MPD reported an error during events %s: %s",
                ", ".join(events), error,
            )
            # A file MPD could not open or decode is a USB stick error (issue
            # #582, R4): counted in usb.log, reported to RMS once per boot.
            # Only a new text: the same error stays in the status until cleared.
            if error != self._last_error:
                self._last_error = error
                report_mpd_error(error)
            sleep(1)
            return
        self._last_error = ""

        oradio_log.debug(
            "MPD state for events %s: %s",
            ", ".join(events), status.get("state", ""),
        )

        # Log current song info for playlist or player events.
        if event_set & {"playlist", "player"}:
            current_song: dict = self._mpd_service._execute("currentsong") or {}
            oradio_log.debug(
                "Current song: %s - %s",
                current_song.get("artist", ""), current_song.get("title", ""),
            )

        # Diff the database snapshot for database events.
        if "database" in event_set:
            added, removed = self._handle_database_update()
            for directory, files in added.items():
                oradio_log.info("[%s] Added: %d files", directory, len(files))
            for directory, files in removed.items():
                oradio_log.info("[%s] Removed: %d files", directory, len(files))

    def teardown(self) -> None:
        """Called when a run of the monitoring loop ends, cleanly or via crash (also between restart attempts)."""
        oradio_log.debug("%s stopping", self.name)

@singleton
class MPDMonitor:
    """
    Singleton class that monitors MPD (Music Player Daemon) events.

    Composes an MPDService connection and a background _MPDMonitorWorker
    (built on ThreadTemplate, see _MPDMonitorWorker above). Construction
    only sets up state; the background polling thread is not started
    until start() is called explicitly, mirroring ThreadTemplate's own
    separation between construction and safe_start().

    Features:
        - Maintains a snapshot of the MPD database (directory -> files),
          rebuilt from scratch at the start of every run (see
          _MPDMonitorWorker.setup()).
        - Listens for idle events in a background thread (see
          _MPDMonitorWorker.do_work()).
        - Logs database updates and playlist/player info.
        - A crashed worker (setup() or do_work() raising) is caught by
          ThreadTemplate, logged and restarted (restart_on_crash); a crash
          during start-up is published as an incident by start(), rather
          than silently killing the thread.

    Note:
        The MPD idle command blocks the MPDService connection shared
        between the worker and MPDMonitor's own direct calls, for the
        duration of each wait. Any other _execute() call made on that
        same connection while idle is blocking will queue behind the
        lock and wait up to LOCK_TIMEOUT seconds. If concurrent command
        traffic is required, a dedicated second MPD client connection
        should be used for idle.
    """
    def __init__(self) -> None:
        """
        Initialise the MPD monitor.

        Creates its own MPDService (which connects on its first command)
        and creates (but does not start) the background worker. Callers
        must call start() explicitly to begin monitoring, and may
        stop()/start() again later since the worker is restartable.
        """
        # Own connection to MPD, used both directly (e.g. the stand-alone
        # test harness below) and by the background worker.
        self._mpd_service = MPDService()

        # Created once; safe_start()/safe_stop() can be called on it
        # repeatedly since ThreadTemplate itself supports restarting.
        self._worker = _MPDMonitorWorker(self._mpd_service)

##### Public API ##########################################

    def start(self) -> None:
        """
        Start the background polling thread.

        Blocks until the worker signals readiness (the initial database
        snapshot has been built, see _MPDMonitorWorker.setup()), or until
        it crashes or times out. Idempotent: calling start() when the
        thread is already alive is a no-op.
        """
        if self._worker.is_alive():
            oradio_log.debug("MPD monitor thread already running")
            return

        if not self._worker.safe_start():
            oradio_log.error("MPD monitor thread failed to start")
            Incidents.publish(IncidentMessage(MPD_SOURCE, MPD_MONITOR_FAILED))
            return

        if self._worker.crashed:
            oradio_log.error(
                "MPD monitor thread crashed during startup: %s", self._worker.exception,
            )
            Incidents.publish(IncidentMessage(MPD_SOURCE, MPD_MONITOR_FAILED))
            return

        oradio_log.info("MPD monitor thread started")

    def stop(self) -> None:
        """
        Signal the background polling thread to stop and wait for it to exit.

        do_work() spends most of its time blocked inside a single MPD
        "idle" call, which only returns on an MPD event -- setting the stop
        flag alone would have to wait for one, possibly for hours.

        Sending "noidle" on the worker's own connection is NOT an option:
        python-mpd2's synchronous MPDClient does not implement noidle() (it
        raises NotImplementedError; only the asyncio client has it), and
        writing to a socket another thread is reading from is unsafe anyway.

        Instead a separate, short-lived client subscribes to WAKE_CHANNEL
        and disconnects. MPD emits the "subscription" idle event to every
        client in the partition on subscribe and again on unsubscribe, so
        the worker's idle() returns. Nothing in MPD's state changes. The
        worker's connection and MPDService's lock are not touched.

        The stop flag is set before the wake-up (rather than left to
        safe_stop() below) so the worker sees the stop request as soon as
        idle() returns, instead of racing to loop back into another
        blocking idle() first.

        If the wake-up fails (MPD down), the worker is not blocked in a
        successful idle() either: _execute() fails fast or times out, and
        safe_stop() below waits for that within its join timeout.
        """
        self._worker._stop_event.set()  # pylint: disable=protected-access
        self._wake_worker()
        self._worker.safe_stop()

    @staticmethod
    def _wake_worker() -> None:
        """
        Make MPD end the worker's blocking idle() call.

        Uses its own MPDClient so it never touches the connection the worker
        is blocked on. Failures are logged at debug level only: the stop
        still completes, at worst after safe_stop()'s join timeout.
        """
        client = MPDClient()
        client.timeout = WAKE_TIMEOUT
        try:
            client.connect(MPD_HOST, MPD_PORT)
            client.subscribe(WAKE_CHANNEL)      # pylint: disable=no-member
        except Exception as ex_err:     # pylint: disable=broad-exception-caught
            oradio_log.debug("Could not wake MPD monitor: %s", ex_err)
        finally:
            try:
                # Closing the connection unsubscribes, which emits the event again.
                client.disconnect()
            except Exception:           # pylint: disable=broad-exception-caught
                pass                    # Never connected, or already gone

##### Stand-alone entry point #############################

if __name__ == "__main__":

    # Imports only relevant when stand-alone
    from constants import YELLOW, NC
    from utilities import input_prompt              # pylint: disable=ungrouped-imports
    from messaging import DebugMessageHandler       # pylint: disable=ungrouped-imports

    # Most modules use similar code in stand-alone
    # pylint: disable=duplicate-code

    def interactive_menu(monitor: MPDMonitor) -> None:   # pylint: disable=too-many-branches,duplicate-code
        """
        Run an interactive self-test menu for MPDMonitor.

        Blocks until the user enters 0 to quit. Since the monitor no
        longer self-starts, start/stop are exposed as explicit menu
        options rather than assumed to already be running.

        Args:
            monitor: The MPDMonitor instance used to trigger test actions.
        """
        input_selection = (
            "\nSelect a function, input the number.\n"
            " 0-Quit\n"
            " 1-Start MPD monitor\n"
            " 2-Stop MPD monitor\n"
            " 3-Trigger database update event\n"
            " 4-Show monitor thread status\n"
            "Select: "
        )

        while True:
            test_choice = input_prompt(input_selection, int, -1)
            match test_choice:
                case 0:
                    monitor.stop()  # Ensure nothing is left running on exit
                    break
                case 1:
                    print("\nStarting monitor...\n")
                    monitor.start()
                case 2:
                    print("\nStopping monitor...\n")
                    monitor.stop()
                case 3:
                    print("\nTriggering MPD database update event...")
                    monitor._mpd_service._execute("update")  # pylint: disable=protected-access
                case 4:
                    worker = monitor._worker  # pylint: disable=protected-access
                    print(
                        f"\nis_alive={worker.is_alive()}, "
                        f"crashed={worker.crashed}, "
                        f"exception={worker.exception}"
                    )
                case _:
                    print(f"\n{YELLOW}Please input a valid number{NC}\n")

    print("\nStarting test program...\n")

    # Subscribe to incident topic so published messages are printed to console.
    incident_handler = DebugMessageHandler(Incidents.subscribe())

    # Construct the MPD monitor (does not connect to MPD or start monitoring yet).
    mpd_monitor = MPDMonitor()

    # Launch the interactive test menu; blocks until the user quits.
    interactive_menu(mpd_monitor)

    # Stop receiving incident messages.
    Incidents.unsubscribe(incident_handler.get_queue())

    # Signal the handler thread to exit and confirm it has exited.
    incident_handler.stop()

    print("\nExiting test program...\n")

    # Restore temporarily disabled pylint duplicate code check
    # pylint: enable=duplicate-code
