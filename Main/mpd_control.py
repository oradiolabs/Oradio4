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
@version:       4
@email:         oradioinfo@stichtingoradio.nl
@status:        Development
@references:
    https://www.musicpd.org/
    https://python-mpd2.readthedocs.io/

@summary:
    Oradio MPD control module
    - Automatic reconnect if MPD is down or connection drops
    - Retries commands logging error on failure
    Terminology:
    - directory/directories: read-only collection(s) of music files
    - playlist/playlists: collection(s) which can be created, saved, edited and deleted
    - mpdlist/mpdlists: the combination of directories and playlists
    - current: the directory/playlist in the playback queue
"""
from threading import Event, RLock
from time import monotonic, sleep
from functools import wraps
from os import path
from random import shuffle
from unicodedata import normalize, category

##### Oradio modules ######################################
from singleton import singleton
from log_service import oradio_log
from utilities import load_presets, sync_usb, ThreadTemplate
from mpd_service import MPDService
from music_card_config import usb_mount_id
##### GLOBAL constants ####################################
from constants import USB_MUSIC

##### LOCAL constants #####################################
MPD_CROSSFADE  = 5          # seconds
DEFAULT_PRESET = "Preset1"  # Used when Play is pressed and the queue is empty

# Sentinel URI used solely to satisfy MPD's requirement that a playlist must
# contain at least one entry before it can be saved. Immediately removed after
# the playlist is created. Also used by _sanitize_playlists() to clean up any
# entries left behind by an interrupted create sequence.
_PLAYLIST_DUMMY_URI = "https://dummy.mp3"

# Poll interval for _SongFinishMonitor.
_MONITOR_POLL_INTERVAL = 0.5  # seconds

# Poll interval for wait_for_library() while MPD's database scan is running.
_SCAN_POLL_INTERVAL = 0.5     # seconds

def _sequence(method):
    """
    Run an MPDControl method as one uninterrupted sequence of MPD commands.

    MPDService's lock covers one command at a time. Most methods here are a
    sequence -- read the queue, then act on what it said -- and MPDControl is
    shared by the state machine's workers, the web interface, the library scan
    and the song-finish monitor. Without this, a web play_song() could add its
    song, a state worker could 'clear' the queue, and play_song() would then
    look for its song id in a queue that no longer has it, or move and play
    the wrong index.

    Uses MPDControl._seq_lock, an RLock, because sequences call each other
    (add() creates a playlist, the song monitor's teardown() calls play()).
    Lock order: _library_lock, then _seq_lock, then MPDService's own lock.
    """
    @wraps(method)
    def wrapper(self, *args, **kwargs):
        with self._seq_lock:     # pylint: disable=protected-access
            return method(self, *args, **kwargs)
    return wrapper

class _SongFinishMonitor(ThreadTemplate):
    """
    Background worker (built on ThreadTemplate) that watches a single
    play_song() song and removes it from the MPD queue once it is done with
    it -- either because it finished playing naturally, or because it was
    explicitly preempted by a new play_song() call.

    do_work() polls MPD status every _MONITOR_POLL_INTERVAL seconds; once the
    monitored song is within 0.5s of its end, it signals its own stop_event
    so run() exits the loop -- a *natural* finish. teardown() then removes
    the song from the queue; this runs exactly once, whether the loop ended
    naturally or via preempt(), mirroring the cleanup guarantee ThreadTemplate
    provides for any worker. On a natural finish (not a preemption), teardown()
    also resumes queue playback if the queue still has other songs in it --
    unless an explicit playback action (stop, pause, clear, play of a preset)
    happened since the song was started; see MPDControl._playback_intent.

    A single persistent instance is reused across songs via monitor():
    ThreadTemplate supports repeated safe_start()/safe_stop() cycles on the
    same instance. See MPDControl.play_song() for how overlapping calls use
    preempt() to stop-and-remove the previous song before starting the next.
    """

    def __init__(self, control: "MPDControl", name: str = "SongFinishMonitor") -> None:
        """
        Args:
            control: The MPDControl instance to issue MPD commands through.
            name: Thread name.
        """
        super().__init__(interval=_MONITOR_POLL_INTERVAL, name=name)
        self._control = control
        self._song_id: int | None = None
        # True while teardown() should skip resuming queue playback, because the
        # stop was forced by preempt() (a new song is about to start right away)
        # rather than the song finishing naturally.
        self._suppress_resume = False
        # MPDControl._playback_intent as it was when this song was started.
        # teardown() resumes the queue only if it is still the same.
        self._intent: int = 0

    def monitor(self, song_id: int, intent: int) -> None:
        """
        Start (or restart) monitoring the given song id.

        Only safe to call when this instance isn't currently running --
        callers must check is_alive() first, or call preempt() to stop any
        previous run cleanly (see play_song()).

        Args:
            song_id: MPD song ID (queue entry) to monitor and remove.
            intent:  MPDControl._playback_intent when the song was started.
        """
        self._song_id = song_id
        self._intent = intent
        self._suppress_resume = False
        self.safe_start()

    def preempt(self) -> bool:
        """
        Forcibly stop monitoring the current song and remove it from the
        queue right now, without resuming queue playback afterward -- used
        when a new play_song() call is about to start a different song
        immediately, so there is nothing to resume yet.

        Blocks (like safe_stop()) until the current run has fully exited,
        including teardown()'s removal, so the caller can safely insert and
        play the next song right after this returns.

        Returns:
            True if the run exited (and was cleaned up) within the default
            safe_stop() timeout.
        """
        self._suppress_resume = True
        stopped = self.safe_stop()
        if not stopped:
            oradio_log.warning(
                "%s did not stop in time while preempting song id %s",
                self.name, self._song_id,
            )
        return stopped

    def do_work(self) -> None:
        """
        Check whether the monitored song is still playing. If it has been
        superseded (skipped, replaced, already removed) or is about to end,
        signal the run() loop to stop so teardown() can remove it.
        """
        status = self._control._execute("status") or {}   # pylint: disable=protected-access

        try:
            current_song_id = int(status.get("songid", -1))
        except (TypeError, ValueError):
            current_song_id = -1

        if current_song_id != self._song_id:
            self._stop_event.set()
            return

        time_str = status.get("time")
        if time_str:
            try:
                elapsed_str, duration_str = time_str.strip().split(":")
                elapsed  = float(elapsed_str)
                duration = float(duration_str)
                if elapsed >= duration - 0.5:
                    self._stop_event.set()
            except (ValueError, AttributeError) as ex_err:
                # Transient parse failure; will retry on next poll cycle.
                oradio_log.debug(
                    "Transient time parse failure for song id %s: '%s' (%s)",
                    self._song_id, time_str, ex_err,
                )

    def teardown(self) -> None:
        """
        Remove the monitored song from the queue, if it is still present.
        On a natural finish (i.e. not stopped via preempt()), also resume
        queue playback if the queue still has other songs -- but only when no
        explicit playback action (stop, pause, clear, play of a preset) came
        in since the song was started: the user pressing Stop while the song
        played its last half second must not have the queue start again.
        """
        # One sequence: find the song, delete it, maybe resume. play_song()
        # calls preempt() before taking this lock, so waiting for it here
        # cannot hold up the preempt that is waiting for this teardown.
        with self._control._seq_lock:    # pylint: disable=protected-access
            playlist = self._control._execute("playlistinfo") or []   # pylint: disable=protected-access
            for song in playlist:
                if isinstance(song, dict) and int(song.get("id", -1)) == self._song_id:
                    self._control._execute("deleteid", self._song_id)  # pylint: disable=protected-access
                    oradio_log.trace("Removed song id %s from playlist", self._song_id)
                    break
            else:
                oradio_log.trace("Song id %s already removed", self._song_id)

            # Checked under _seq_lock, which stop()/pause()/clear()/play()
            # also hold while bumping the counter, so a Stop either lands
            # before this check (and is seen) or after the resume (and stops it).
            # The resume's own play() has no preset and does not bump.
            if self._suppress_resume:
                pass
            elif self._control._playback_intent != self._intent:   # pylint: disable=protected-access
                oradio_log.debug("Playback changed since song id %s started; not resuming queue", self._song_id)
            else:
                self._control._resume_queue_if_not_empty()   # pylint: disable=protected-access

@singleton
class MPDControl(MPDService):
    """
    Wrapper for an MPD (Music Player Daemon) client.
    Ensures that all MPD commands are executed safely.
    Automatically reconnects if the connection to the MPD server is lost.
    """
    def __init__(self) -> None:
        """
        Initialise the MPDControl client.

        Creates objects and nothing else: no connection is opened and no MPD
        command is sent. Preparing the music library is initialise_library(),
        which the caller runs when MPD and the USB drive are both there.
        """
        # Initialise the parent MPDService with crossfade.
        super().__init__(crossfade=MPD_CROSSFADE)

        # NOTE: nothing that talks to MPD happens here. Playlist clean-up,
        # preset validation and the database scan all live in
        # initialise_library(), which the caller runs once MPD is answering and
        # the USB drive is mounted -- see the deferred library scan in
        # oradio_control. Doing any of it here would put the connect burst on
        # the path to the start-up tune, and would validate presets against a
        # stick that is not there yet, reporting every one of them as broken
        # and never retracting it.

        # Serialises everything that reads or rewrites the library state:
        # initialise_library() against itself, and validate_presets() against
        # both -- the web interface calls that one directly while a USB
        # insertion may be running the scan.
        #
        # Reentrant, because initialise_library() holds it and then calls
        # validate_presets(), which takes it again.
        self._library_lock = RLock()

        # Makes multi-command sequences atomic with respect to each other; see
        # _sequence(). Taken after _library_lock, never before it.
        self._seq_lock = RLock()

        # Playback-intent generation, bumped (under _seq_lock) by every explicit
        # playback action: stop(), pause(), clear() and play() with a preset.
        # play_song() hands the value to its _SongFinishMonitor, whose
        # teardown() resumes the queue only if it is unchanged -- so a song
        # finishing just after the user pressed Stop does not restart music.
        # play() without a preset does not bump: the monitor's own resume uses
        # it, as do resumes that do not override a user's choice.
        self._playback_intent = 0
        self._loaded_typed_preset = None

        # Set the first time initialise_library() completes, and never cleared.
        # A preset pressed before that has nothing to play from, so this is what
        # such a press waits on. See wait_for_library().
        self._library_ready = Event()

        # One monitor object reused across play_song() calls; each start still
        # runs on a fresh Thread (see ThreadTemplate.safe_start()). See play_song().
        self._song_monitor = _SongFinishMonitor(self)

    def wait_for_library(self, timeout: float | None = None) -> bool:
        """
        Block until the music library has been prepared at least once, and MPD
        is not in the middle of a database scan.

        Args:
            timeout: Seconds to wait, or None to wait indefinitely.

        Returns:
            True if the library is ready and no scan is running, False if the
            wait timed out.

        For the press that arrives too early. A preset pressed while the library
        is still being scanned finds MPD with nothing in it, and play() cannot
        tell the user's preset is fine -- it only sees a name that resolves to
        nothing. Waiting for this and trying again is the difference between
        music that starts a few seconds late and music that never starts.

        The ready flag stays set once set: the library is rebuilt on every USB
        insertion, but a rebuild replaces a library that already works, so a
        press during one usually has something to play. The exception is a
        preset directory that is new on the stick and not scanned yet: play()
        reports it as not ready (None), and the press that got that answer
        waits here until the scan has finished.
        """
        deadline = None if timeout is None else monotonic() + timeout
        if not self._library_ready.wait(timeout):
            return False
        while self._is_scanning():
            if deadline is not None and monotonic() >= deadline:
                return False
            sleep(_SCAN_POLL_INTERVAL)
        return True

    def _is_scanning(self) -> bool:
        """
        Whether MPD is running (or has queued) a database update.

        A status that cannot be read counts as not scanning: MPD is not
        answering, and waiting for it gains nothing.
        """
        return "updating_db" in (self._execute("status") or {})

    def update_database(self) -> None:
        """
        Update the MPD music database in two stages.

        Stage 1: Update each preset-linked directory first for faster preset
        access. Stage 2: Update the full MPD library. This ensures presets
        remain quickly accessible before the broader refresh completes.
        """
        presets     = load_presets()
        # Directories on the stick, including ones the database does not know
        # yet: stage 1 gets new preset directories scanned first.
        directories = self._disk_directories()

        # Stage 1: Update MPD database for each preset's directory (if it exists).
        for preset, selection in presets.items():
            if isinstance(selection, dict):
                refs = [source["ref"] for source in selection["sources"]
                        if source["type"] == "directory"
                        and path.isdir(path.join(USB_MUSIC, source["ref"]))]
            else:
                refs = [selection] if selection in directories else []
            for ref in refs:
                self._execute("update", ref)
                oradio_log.debug("Updating MPD database for preset '%s' (directory: '%s')", preset, ref)

        # Stage 2: Update the rest of the MPD database.
        _ = self._execute("update")
        oradio_log.debug("Updating MPD database for all remaining music files")

##### Helpers #############################################

    @_sequence
    def _create_empty_playlist(self, playlist: str) -> None:
        """
        Create an empty MPD playlist.

        MPD requires at least one entry before a playlist can be saved, so a
        dummy URI is added and immediately removed. The playlist contents are
        verified afterwards; any surviving dummy entries are removed and logged
        as warnings to guard against a failed delete step.

        Args:
            playlist: Name of the playlist to create.
        """
        self._execute("playlistadd", playlist, _PLAYLIST_DUMMY_URI)
        self._execute("playlistdelete", playlist, 0)

        # Verify the playlist is clean; remove any surviving dummy entries.
        # Iterate in reverse so index-based deletion stays valid.
        contents = self._execute("listplaylist", playlist) or []
        for i, entry in reversed(list(enumerate(contents))):
            uri = entry.get("file") if isinstance(entry, dict) else entry
            if uri == _PLAYLIST_DUMMY_URI:
                self._execute("playlistdelete", playlist, i)
                oradio_log.warning(
                    "Removed stale dummy entry at index %d from playlist '%s'", i, playlist,
                )

    def initialise_library(self) -> None:
        """
        Bring the music library up, once MPD and the USB drive are both there.

        One entry point rather than three calls at the caller, because the
        order and the contents of this are MPD's business: the caller knows
        WHEN the library can be prepared, not WHAT preparing it involves.

        Deliberately not done in __init__. Every step here issues MPD commands,
        so on a cold boot they pay the connect burst against an mpd.service that
        is still coming up, and they need the USB drive mounted as well --
        neither of which is true at the moment oradio_control constructs this,
        and none of which the start-up tune or a button press waits for.

        Serialised against itself: the deferred library scan runs this on its
        own thread at start-up, and inserting a drive runs it again on a
        dedicated 'usb-library-init' thread. MPDService's lock serialises the
        individual commands but not the sequence, so without this the two
        interleave -- one clearing playlists while the other validates presets
        against them, which reports presets as broken that are not.
        """
        # The breaker may still be open from a connect burst that gave up while
        # MPD was starting: a preset pressed during the start-up blink, before
        # mpd.service opened its port, is refused on every attempt.
        # This runs because mpd_is_ready() said yes, but with the breaker open
        # every command below failed fast: no playlists, no directories, no
        # database update. _library_ready was set anyway, and the preset that
        # was waiting for it then heard "this button has no playlist" for a
        # playlist that is there.
        if not self._close_circuit_if_answering():
            oradio_log.warning("MPD not answering; the library scan will find nothing")

        with self._library_lock:
            self._sanitize_playlists()
            self.validate_presets()
            self.update_database()

        # _sanitize_playlists() may have rewritten a playlist on the stick
        sync_usb("library initialised")

        # Only after the scan, and only on the way out: a preset waiting on this
        # wants a library it can play from, not one that is being rebuilt.
        self._library_ready.set()

    @_sequence
    def _sanitize_playlists(self) -> None:
        """
        Remove any dummy entries left in playlists by a previous interrupted run.

        Called from initialise_library() to ensure no playlist permanently contains
        the sentinel URI from a prior failed create sequence.
        """
        for entry in self._execute("listplaylists") or []:
            name = entry.get("playlist") if isinstance(entry, dict) else None
            if not name:
                continue
            contents = self._execute("listplaylist", name) or []
            for i, item in reversed(list(enumerate(contents))):
                uri = item.get("file") if isinstance(item, dict) else item
                if uri == _PLAYLIST_DUMMY_URI:
                    self._execute("playlistdelete", name, i)
                    oradio_log.warning(
                        "Startup cleanup: removed stale dummy entry from playlist '%s'", name,
                    )

    def validate_presets(self) -> list[str]:
        """
        Report which configured presets do not resolve to a playlist or directory.

        Returns:
            The preset keys that point at nothing, in configured order. Empty
            when every preset is usable.

        Catches a preset pointing at a playlist that was since deleted, and a
        presets.json that failed to load -- see utilities.load_presets(), which
        degrades to empty listnames on missing or corrupt files rather than
        raising, so a broken preset would otherwise be silent until someone
        pressed that button.

        Returns the answer rather than publishing an incident, so the two places
        that have to tell the user -- the button press and the web interface --
        both ask the same question of the same code. An incident would only have
        told whoever reads RMS, and there is nothing for them to do: the owner
        of the Oradio fixes this by picking another playlist.

        Public and caller-driven: run it when the library is actually there,
        which is at first mount and on every USB insertion after that, not at
        construction time.

        Takes _library_lock, so an answer is never given while the library is
        being rewritten underneath it. Without that, the web interface asking
        this during a USB scan can catch _sanitize_playlists() mid-way and
        report presets as broken that are not -- the very interleaving
        initialise_library() takes the lock to prevent.
        """
        with self._library_lock:
            presets = load_presets()
            playlists = self._execute("listplaylists") or []
            playlist_names = {
                p.get("playlist") for p in playlists
                if isinstance(p, dict) and p.get("playlist")
            }
            # Directories on the stick: a preset is valid when its directory
            # exists. Whether that directory holds music is checked by play(),
            # from the queue after 'add'.
            directories = set(self._disk_directories())

            invalid = []
            for preset, listname in presets.items():
                if isinstance(listname, dict):
                    if not any(
                            source["ref"] in playlist_names if source["type"] == "playlist"
                            else path.isdir(path.join(USB_MUSIC, source["ref"]))
                            for source in listname["sources"]):
                        oradio_log.warning("Preset '%s' has no available local sources", preset)
                        invalid.append(preset)
                elif not listname:
                    oradio_log.warning("Preset '%s' has no listname configured", preset)
                    invalid.append(preset)
                elif listname not in playlist_names and listname not in directories:
                    oradio_log.warning("Preset '%s' points to missing playlist/directory '%s'", preset, listname)
                    invalid.append(preset)

            return invalid

    def _current_uri(self) -> str | None:
        """Return the URI of the currently playing song."""
        current_song = self._execute("currentsong") or {}
        file_uri = current_song.get("file")

        if isinstance(file_uri, str):
            return file_uri

        oradio_log.debug("Current song missing or invalid file: %r", file_uri)
        return None

    def _playlist_first_uri(self, mpdlist: str, valid_names: set[str] | None = None) -> str | None:
        """
        Return the URI of the first entry in an MPD playlist.

        Args:
            mpdlist: Name of the playlist to check.
            valid_names: Optional pre-fetched set of existing playlist names.
                Pass this when the caller already has a fresh `listplaylists`
                result (e.g. get_playlists() iterating many playlists) to
                avoid re-issuing that MPD command for every entry. If None,
                fetched fresh via `listplaylists`.
        """
        if valid_names is None:
            playlists = self._execute("listplaylists") or []
            valid_names = {
                p["playlist"]
                for p in playlists
                if isinstance(p, dict) and p.get("playlist")
            }

        if mpdlist not in valid_names:
            oradio_log.debug("mpdlist '%s' not found in playlists", mpdlist)
            return None

        songs = self._execute("listplaylist", mpdlist) or []
        if not songs:
            oradio_log.debug("Playlist '%s' is empty", mpdlist)
            return None

        first_song = songs[0]
        file_uri = (
            first_song.get("file")
            if isinstance(first_song, dict)
            else first_song
        )

        if isinstance(file_uri, str):
            return file_uri

        oradio_log.debug(
            "Unexpected song entry type in '%s': %r",
            mpdlist,
            file_uri,
        )
        return None

##### Playback functions ##################################

    # Ten returns, against a maximum of 6, and more branches than the 12 allowed. Each is a
    # distinct outcome of "should this call have started music", and the caller
    # needs that answer -- collapsing them behind a status variable would
    # hide which case a reader is in, in a method whose whole job is telling
    # those cases apart. The statement count is one over for the same reason,
    # plus the _playback_intent bump at the top.
    @_sequence
    def play_playlist(self, playlist: str) -> bool:
        """Play a stored playlist or music directory without changing presets.

        The historical name is retained for the card adapter. As in play(),
        a stored playlist takes precedence over a directory of the same name;
        directories are added recursively and shuffled, playlists keep order.
        Resolve before clearing so missing/empty sources leave playback alone.
        MPD transport failures use the existing incident mechanism; this is
        not a rollback transaction.
        """
        if not isinstance(playlist, str) or not playlist.strip():
            return False
        if not self._library_ready.is_set():
            return False
        names = self._execute("listplaylists") or []
        is_playlist = any(isinstance(item, dict) and item.get("playlist") == playlist
                          for item in names)
        files = []
        if is_playlist:
            songs = self._execute("listplaylistinfo", playlist) or []
            files = [song.get("file") for song in songs if isinstance(song, dict)]
            if not files or any(not isinstance(uri, str) or not uri for uri in files):
                return False
        else:
            if playlist not in self._disk_directories():
                return False
            # Same database count used by get_directories(): includes songs
            # below subdirectories, unlike lsinfo of only the top level.
            count = self._execute("count", "base", playlist) or {}
            try:
                if int(count.get("songs", 0)) <= 0:
                    return False
            except (TypeError, ValueError, AttributeError):
                return False
        self._playback_intent += 1
        self._execute("clear")
        if is_playlist:
            # Use the validated playlist snapshot in its saved order.
            for uri in files:
                self._execute("add", uri)
        else:
            self._execute("add", playlist)
            self._execute("shuffle")
        self._execute("random", 0)
        self._execute("repeat", 1)
        self._execute("play", 0)
        status = self._execute("status") or {}
        return status.get("state") == "play"

    def _card_source_tracks(self, source, indexed):
        """Resolve local MPD paths for a typed source, in source order."""
        kind, ref = source["type"], source["ref"]
        if kind == "playlist":
            entries = self._execute("listplaylistinfo", ref)
        else:
            entries = self._execute("find", "base", ref)
        if entries is None:
            return None
        return [
            uri for entry in entries
            if (uri := entry.get("file"))
            and (kind == "directory" or uri in indexed)
            and not any(ord(char) < 32 or ord(char) == 127 for char in uri)
            and path.isfile(path.join(USB_MUSIC, uri))
        ]

    @_sequence
    def music_card_sources(self, card):
        """List available sources and resolve status for the selected card."""
        if not self.wait_for_library(0) or self._execute("status") is None:
            return {"ready": False, "options": [], "sources": []}

        entries = self._execute("listall")
        stored = self._execute("listplaylists")
        if entries is None or stored is None:
            return {"ready": False, "options": [], "sources": []}
        indexed = {entry["file"] for entry in entries if "file" in entry}
        directories = {entry["directory"] for entry in entries if "directory" in entry}
        playlists = {entry["playlist"] for entry in stored if "playlist" in entry}
        local_playlists = {
            item["playlist"] for item in self.get_playlists() if not item["webradio"]
        }
        options = [
            {"type": kind, "ref": ref}
            for kind, refs in (("directory", directories), ("playlist", local_playlists))
            for ref in sorted(refs, key=lambda value: (value.casefold(), value))
        ]

        sources = card.get("sources", [])
        if "playlist" in card:
            ref = card["playlist"]
            sources = [{"type": "playlist" if ref in playlists else "directory", "ref": ref}]

        statuses = []
        for source in sources:
            kind, ref = source["type"], source["ref"]
            if kind == "directory":
                exists = (not path.isabs(ref) and ".." not in ref.split("/")
                          and path.isdir(path.join(USB_MUSIC, ref)))
            else:
                exists = ref in playlists
            if exists:
                tracks = self._card_source_tracks(source, indexed)
                status = "unknown" if tracks is None else ("available" if tracks else "empty")
            else:
                status = "missing"
            statuses.append({**source, "status": status})
        return {"ready": True, "options": options, "sources": statuses}

    @_sequence
    # The NFC worker has already resolved identity. Oradio supplies the
    # configured sources and a mount-validity callback. Reuse this playback
    # path after a Touch & Connect session instead of replaying card events
    # captured on a different stick or in a different RF link.
    def play_card_sources(self, sources: list[dict], still_current) -> bool:
        """Resolve typed sources before replacing the queue."""
        if not sources or not self.wait_for_library(0):
            return False

        indexed = None
        if any(source["type"] == "playlist" for source in sources):
            entries = self._execute("listall")
            if entries is None:
                return False
            indexed = {entry["file"] for entry in entries if "file" in entry}

        files = []
        for source in sources:
            tracks = self._card_source_tracks(source, indexed)
            if tracks:
                files.extend(tracks)
            else:
                oradio_log.info("Music card source unavailable or empty: %s %s",
                                source["type"], source["ref"])

        if len(sources) > 1:
            files = list(dict.fromkeys(files))
        if len(sources) > 1 or sources[0]["type"] == "directory":
            shuffle(files)
        if not files or not still_current():
            return False

        self._playback_intent += 1
        commands = [("clear",)]
        commands.extend(("add", uri) for uri in files)
        commands.extend((("random", 0), ("repeat", 1), ("play", 0), ("status",)))
        results = self._execute("_command_list", commands)
        return (results is not None and len(results) == len(commands)
                and results[-1].get("state") == "play")

    def typed_preset_needs_reload(self, preset: str) -> bool:
        """A repeat press can skip only after the current typed selection loaded."""
        key = preset.lower()
        selection = load_presets().get(key)
        loaded = self._loaded_typed_preset
        if isinstance(selection, dict):
            return loaded != (key, usb_mount_id(), selection["sources"])
        return loaded is not None and loaded[0] == key

    @_sequence
    def play(self, preset: str | None = None) -> bool | None:  # pylint: disable=too-many-return-statements,too-many-branches,too-many-statements
        """
        Start or resume playback.

        Behaviour when no preset is given and the queue is filled:
            - Already playing → do nothing.
            - Paused → resume playback.
            - Stopped, queue is a playlist → play from the first song.
            - Stopped, queue is a directory → shuffle and play a random song.

        Behaviour when the queue is empty (preset used as fallback):
            - If preset is None, DEFAULT_PRESET is used.
            - Preset resolves to nothing → the queue is cleared, nothing plays.
            - Preset resolves to a playlist → load and play from the first song.
            - Preset resolves to a directory → add all songs, shuffle, and play.

        Returns:
            True when music is playing as a result of this call. Also True,
            without playing anything, for an invalid preset argument (not a
            string, or whitespace only): that is logged as an error instead.

            False when the preset pointed at nothing, or at a playlist or
            directory without songs, which the caller has to
            tell the user about: without it the Oradio confirms the preset and
            then falls silent, which reads as "it worked" when it did not.

            None when the library is not ready yet, which looks identical from
            in here -- an empty MPD resolves every name to nothing -- but is not
            the user's problem and will pass. Telling them their preset is empty
            would be wrong, so the caller waits and asks again instead. See
            wait_for_library().

        Args:
            preset: Optional preset name to load and play.
        """
        # An explicit preset is a user choice: a pending song-finish resume
        # must not override it. See _playback_intent.
        if preset is not None:
            self._playback_intent += 1

        songs_in_queue = self._execute("playlistinfo") or []

        # No preset and queue filled: resume current playlist.
        if preset is None and songs_in_queue:
            status = self._execute("status") or {}
            state  = status.get("state", "").lower()

            if state == "play":
                oradio_log.info("Playing current playlist")
                return True

            if state == "pause":
                oradio_log.info("Resuming current playlist")
                _ = self._execute("play")
                return True

            playlist = status.get("lastloadedplaylist")

            if state == "stop" and playlist:
                oradio_log.info("Play first song of playlist '%s'", playlist)
                _ = self._execute("play", 0)
            else:
                # songs_in_queue is not empty, so safe to read the first entry.
                parent_dir = path.dirname(songs_in_queue[0].get("file"))
                directory  = path.basename(parent_dir)
                oradio_log.info("Play random song of directory '%s'", directory)
                _ = self._execute("shuffle")
                _ = self._execute("play")

            return True

        # Validate and use preset if provided.
        if preset:
            if not isinstance(preset, str) or not preset.strip():
                oradio_log.error("Invalid preset provided: %r", preset)
                return True
            preset = preset.strip()
        else:
            preset = DEFAULT_PRESET
            oradio_log.info("No current playlist, using default preset '%s'", preset)

        mount = usb_mount_id()
        key = preset.lower()
        listname = load_presets().get(key)
        self._loaded_typed_preset = None
        if isinstance(listname, dict):
            if mount is None or not self.wait_for_library(0):
                return None
            sources = listname["sources"]
            played = self.play_card_sources(
                sources, still_current=lambda: usb_mount_id() == mount,
            )
            if played:
                self._loaded_typed_preset = (key, mount, sources)
            return played

        _ = self._execute("clear")
        if not listname:
            oradio_log.warning("Preset '%s' does not resolve to a playlist", preset)
            return False

        playlists = self._execute("listplaylists") or []
        playlist_names = [
            name.get("playlist") for name in playlists
            if isinstance(name, dict) and name.get("playlist")
        ]

        # Directories on the stick; whether one holds music is checked below,
        # from the queue after 'add'.
        directories = self._disk_directories()

        if listname in playlist_names:
            _ = self._execute("load", listname)
            oradio_log.debug("Loaded playlist '%s'", listname)
        elif listname in directories:
            _ = self._execute("add", listname)
            _ = self._execute("shuffle")
            oradio_log.debug("Added directory '%s' and shuffled", listname)
        else:
            # Told apart here and not above, because the two are the same
            # symptom: an MPD that has not been given a library yet answers
            # every question with nothing, exactly like a preset that points at
            # a deleted folder.
            if not self._library_ready.is_set():
                oradio_log.info("Library not ready yet; '%s' cannot be resolved", preset)
                return None

            oradio_log.warning("Playlist or directory '%s' not found for preset '%s'", listname, preset)
            return False

        # A resolved name can still leave the queue empty: an empty playlist, a
        # directory without music, or a directory MPD has not scanned yet. An
        # empty queue is reported, so the Oradio never confirms a preset and
        # then stays silent. While a scan is running the queue may yet fill, so
        # that case is "not ready" (None) and the caller waits and retries.
        if not self._execute("playlistinfo"):
            if not self._library_ready.is_set() or self._is_scanning():
                oradio_log.info("Nothing to play yet for '%s'; library still being scanned", preset)
                return None
            oradio_log.warning("Playlist or directory '%s' for preset '%s' has no songs", listname, preset)
            return False

        # Disable MPD's own random mode; shuffle was applied at load time for directories.
        _ = self._execute("random", 0)

        # Never stop playing music.
        _ = self._execute("repeat", 1)

        _ = self._execute("play")
        oradio_log.info("Playback started for: %s", listname)
        return True

    def play_song(self, song: str) -> None:
        """
        Play a single song immediately, interrupting whatever is currently
        playing (a regular queue song or a previous play_song() song), and
        without clearing the rest of the queue.

        If a previous play_song() song is still active, it is stopped and
        removed from the queue immediately (see _SongFinishMonitor.preempt())
        before this song is inserted and started -- so only one play_song()
        song is ever in flight at a time. Otherwise, this song is simply
        inserted right after whatever is currently playing and played
        immediately, which interrupts it the same way.

        A _SongFinishMonitor is (re)started to remove this song from the
        queue once it finishes; if it finishes naturally (not because it was
        itself preempted by a later play_song() call), and the queue still
        has other songs left, playback resumes automatically.

        Args:
            song: The URI or file path of the song to play.
        """
        if not song or not isinstance(song, str):
            oradio_log.error("Invalid song: %s", song)
            return

        oradio_log.info("Attempting to play song: %s", song)

        # If a previous play_song() song is still playing, stop it and
        # remove it from the queue before inserting this one. Must happen
        # before reading "status"/"song" below, so current_index reflects
        # the queue as it is after that removal.
        #
        # Outside _seq_lock: preempt() waits for the monitor's teardown(),
        # which takes _seq_lock itself.
        #
        # A preempt that timed out leaves the old monitor alive, still holding
        # the old song id; carrying on would overwrite that id under it, so its
        # teardown deletes the NEW song, and monitor() could not start anyway.
        # Refused instead: the user presses play again.
        if self._song_monitor.is_alive():
            oradio_log.debug("Preempting previous play_song song for new song: %s", song)
            if not self._song_monitor.preempt():
                oradio_log.error("Previous song still being removed; not playing %s", song)
                return

        with self._seq_lock:
            self._play_song_locked(song)

    def _play_song_locked(self, song: str) -> None:
        """play_song() after the preempt: insert, position and play. Called with _seq_lock held."""
        status = self._execute("status") or {}
        try:
            current_index = int(status.get("song", -1))
        except (ValueError, TypeError):
            current_index = -1

        inserted_song_id = self._execute("addid", song)
        if inserted_song_id is None:
            oradio_log.error("Failed to add song: %s", song)
            return

        # Find the queue index of the newly inserted song by matching its MPD song ID.
        playlist = self._execute("playlistinfo") or []
        new_index = None
        for idx, sng in enumerate(playlist):
            if int(sng.get("id", -1)) == int(inserted_song_id):
                new_index = idx
                break

        if new_index is None:
            oradio_log.error("Inserted song id %s not found in playlist", inserted_song_id)
            return

        target_index = current_index + 1 if current_index >= 0 else 0

        if new_index != target_index:
            _ = self._execute("move", new_index, target_index)

        _ = self._execute("play", target_index)
        oradio_log.debug("Started playback at index %d for song id %s", target_index, inserted_song_id)

        self._song_monitor.monitor(int(inserted_song_id), self._playback_intent)
        oradio_log.trace("Monitor removal for song id: %s", inserted_song_id)

    @_sequence
    def _resume_queue_if_not_empty(self) -> None:
        """
        Resume queue playback after a play_song() song has finished
        naturally and been removed from the queue. Called from
        _SongFinishMonitor.teardown(); no-op if the queue is now empty.
        """
        if self._execute("playlistinfo"):
            oradio_log.debug("Queue not empty after play_song song finished; resuming queue playback")
            self.play()
        else:
            oradio_log.debug("Queue empty after play_song song finished; nothing to resume")

    @_sequence
    def pause(self) -> None:
        """
        Pause playback if a song is currently playing.
        Does nothing if playback is not active.

        Always counts as an explicit playback action (see _playback_intent),
        even when ignored, so a play_song() song finishing right after it
        does not resume the queue.
        """
        self._playback_intent += 1
        status = self._execute("status") or {}
        state  = status.get("state", "").lower()

        if state != "play":
            oradio_log.info("Ignore pause: not currently playing (state=%s)", state)
            return

        _ = self._execute("pause")
        oradio_log.info("Playback paused")

    @_sequence
    def next(self) -> None:
        """
        Skip to the next song in the current playlist or directory.

        Does nothing if playback is not active or a web radio is playing.
        Relies on _execute() to handle expected MPD logical errors.
        """
        status = self._execute("status") or {}
        state  = status.get("state", "").lower()

        if state != "play":
            oradio_log.info("Ignore next: not currently playing (state=%s)", state)
            return

        if self.is_webradio():
            oradio_log.info("Ignore next: current item is a web radio")
            return

        _ = self._execute("next")
        oradio_log.info("Skipped to next song")

    @_sequence
    def stop(self) -> None:
        """
        Stop playback if a song is currently playing.
        Does nothing if playback is not active.

        Always counts as an explicit playback action (see _playback_intent),
        even when ignored, so a play_song() song finishing right after it
        does not resume the queue.
        """
        self._playback_intent += 1
        status = self._execute("status") or {}
        state  = status.get("state", "").lower()

        if state != "play":
            oradio_log.info("Ignore stop: not currently playing (state=%s)", state)
            return

        _ = self._execute("stop")
        oradio_log.info("Playback stopped")

    def clear(self) -> None:
        """
        Clear the current MPD playlist or playback queue.
        Removes all songs from the current playlist/queue.
        Counts as an explicit playback action (see _playback_intent).
        """
        with self._seq_lock:
            self._playback_intent += 1
        _ = self._execute("clear")
        oradio_log.debug("Current playback queue cleared")

    @_sequence
    def add(self, playlist: str, song: str | None) -> None:
        """
        Create a playlist if it does not exist, and optionally add a song to it.

        Rejects empty, non-string, or whitespace-only playlist names.
        Creates a new playlist if it does not already exist.
        Adds the specified song if provided and the file exists in USB_MUSIC.

        Args:
            playlist: Name of the playlist to create or modify.
            song: Song filename to add. If None, only the playlist is created.
        """
        if not isinstance(playlist, str) or not playlist.strip():
            oradio_log.error("Playlist name cannot be empty or invalid: %s", playlist)
            return

        playlist = playlist.strip()

        playlists = self._execute("listplaylists") or []
        playlist_names = [
            entry.get("playlist")
            for entry in playlists
            if isinstance(entry, dict) and entry.get("playlist")
        ]

        if playlist not in playlist_names:
            oradio_log.debug("Creating playlist '%s'", playlist)
            self._create_empty_playlist(playlist)
            oradio_log.debug("Playlist '%s' created", playlist)
        else:
            oradio_log.debug("Playlist '%s' already exists", playlist)

        if song:
            if not isinstance(song, str) or not song.strip():
                oradio_log.error("Invalid song name: %r", song)
                return

            song      = song.strip()
            song_path = path.join(USB_MUSIC, song)

            if not path.isfile(song_path):
                oradio_log.error("Song file does not exist: %s", song_path)
                return

            _ = self._execute("playlistadd", playlist, song)

            # Force MPD to sync its in-memory and on-disk playlist state.
            # NOTE: MPD's own playlist commands read-modify-write the .m3u file
            # to disk synchronously on each call, so this extra round-trip
            # shouldn't be necessary per MPD's documented behavior. It's kept
            # here because removing it was observed to cause stale
            # reads -- possibly USB/filesystem write-cache timing rather than
            # an MPD-side cache. Left in place until that's confirmed; see if
            # it can be dropped after testing direct-from-disk reads
            # immediately after playlistadd/playlistdelete.
            _ = self._execute("listplaylistinfo", playlist)

            oradio_log.debug("Song '%s' added to playlist '%s'", song, playlist)

    @_sequence
    def remove(self, playlist: str, song: str | None) -> None:
        """
        Remove a song from a playlist or delete the entire playlist.

        If song is None, removes the entire playlist.
        If song is provided, removes it from the playlist if found.
        Logs appropriate messages if the playlist or song does not exist.

        Args:
            playlist: Name of the playlist to modify.
            song: Song to remove. If None, deletes the entire playlist.
        """
        if not isinstance(playlist, str) or not playlist.strip():
            oradio_log.error("Playlist name cannot be empty or invalid: %s", playlist)
            return

        playlist = playlist.strip()

        if not song:
            oradio_log.debug("Attempting to remove playlist '%s'", playlist)
            playlists = self._execute("listplaylists") or []
            playlist_names = [
                entry.get("playlist")
                for entry in playlists
                if isinstance(entry, dict) and entry.get("playlist")
            ]

            if playlist in playlist_names:
                _ = self._execute("rm", playlist)
                oradio_log.debug("Playlist '%s' removed", playlist)
            else:
                oradio_log.warning("Playlist '%s' does not exist", playlist)
            return

        if not isinstance(song, str) or not song.strip():
            oradio_log.error("Invalid song name: %r", song)
            return

        oradio_log.debug("Attempting to remove song '%s' from playlist '%s'", song, playlist)

        song  = song.strip()
        items = self._execute("listplaylist", playlist) or []

        index = next(
            (
                i for i, entry in enumerate(items)
                if (isinstance(entry, dict) and entry.get("file") == song)
                or (isinstance(entry, str) and entry == song)
            ),
            None
        )

        if index is None:
            oradio_log.warning("Song '%s' not found in playlist '%s'", song, playlist)
            return

        _ = self._execute("playlistdelete", playlist, index)

        # Force MPD to sync its in-memory and on-disk playlist state.
        # NOTE: see the matching comment in add() -- kept defensively pending
        # confirmation of whether this is still needed.
        _ = self._execute("listplaylistinfo", playlist)

        oradio_log.debug("Song '%s' removed from playlist '%s'", song, playlist)

##### Informative functions ###############################

    @_sequence
    def has_queue(self) -> bool:
        """
        Whether the MPD queue holds anything to play.

        Returns:
            True when the queue has at least one song or stream.

        False after play() was asked for a preset that turned out empty (or
        not ready yet): play() clears the queue before loading, so nothing is
        left to skip through. The state machine asks this before treating a
        second press of the same preset as "next song".
        """
        return bool(self._execute("playlistinfo"))

    def is_webradio(
        self,
        preset: str | None = None,
        mpdlist: str | None = None,
        known_playlist_names: set[str] | None = None,
    ) -> bool:
        """
        Determine if the current song, a preset, or a playlist is a web radio stream.

        Exactly one of the following cases applies:
          - Neither preset nor mpdlist: check the currently playing song.
          - preset: resolve it to a playlist and check that playlist.
          - mpdlist: check that playlist directly.

        Args:
            preset: Name of the preset to check.
            mpdlist: Name of the playlist to check.
            known_playlist_names: Optional pre-fetched set of existing
                playlist names, forwarded to _playlist_first_uri() to avoid
                an extra `listplaylists` round-trip when the caller (e.g.
                get_playlists()) already has a fresh one. Ignored when
                neither preset nor mpdlist is given.

        Returns:
            True if the URI starts with "http://" or "https://".
        """
        if preset and mpdlist:
            oradio_log.error(
                "Invalid parameters: both 'preset' and 'mpdlist' provided"
            )
            return False

        if preset:
            presets_map = load_presets()
            mpdlist = presets_map.get(preset.lower())
            if isinstance(mpdlist, dict):
                return False
            if not mpdlist:
                oradio_log.warning("No playlist found for preset: %s", preset)
                return False

        file_uri = (
            self._current_uri()
            if mpdlist is None
            else self._playlist_first_uri(mpdlist, valid_names=known_playlist_names)
        )

        return (
            isinstance(file_uri, str)
            and file_uri.lower().startswith(("http://", "https://"))
        )

    def get_directories(self) -> list[str]:
        """
        Retrieve the directories MPD can play from, for choosing a preset.

        A directory counts when the MPD database holds at least one song in it
        or below it -- the same songs 'add' would queue for it in play(). That
        leaves out what is on the stick but not playable: loose files in the
        root such as .mpdignore, directories excluded by .mpdignore, directories
        without music, and directories not scanned yet.

        Whether a preset's directory exists is checked with _disk_directories().

        Returns:
            list[str]: Case-insensitive alphabetically sorted list of directory names.
        """
        result = []
        for entry in self._execute("lsinfo") or []:
            # lsinfo also lists songs and stored playlists; only directories matter here
            if not isinstance(entry, dict) or "directory" not in entry:
                continue

            name = entry.get("directory")
            if not isinstance(name, str) or not name.strip():
                oradio_log.trace("Skipping empty or invalid directory name: %s", entry)
                continue

            count = self._execute("count", "base", name) or {}
            try:
                songs = int(count.get("songs", 0))
            except (TypeError, ValueError):
                songs = 0
            if songs == 0:
                oradio_log.trace("Skipping directory without songs: '%s'", name)
                continue

            result.append(name.strip())

        return sorted(result, key=str.casefold)

    def _disk_directories(self) -> list[str]:
        """
        Retrieve the directories on the stick, whether MPD has scanned them or not.

        Read from the filesystem with 'listfiles': it includes directories not
        scanned yet, directories .mpdignore excludes and directories without
        music. Used where the question is whether a directory exists:
        update_database(), validate_presets(), play() and get_songs(). The
        directories offered for choosing a preset come from get_directories().
        """
        return [
            entry["directory"].strip()
            for entry in self._execute("listfiles") or []
            if isinstance(entry, dict)
            and isinstance(entry.get("directory"), str)
            and entry["directory"].strip()
        ]

    def get_playlists(self) -> list[dict]:
        """
        Retrieve available playlists from MPD.

        Returns:
            list[dict]: Case-insensitive sorted list of dicts with keys:
                        'playlist' (str) and 'webradio' (bool).
        """
        playlists = self._execute("listplaylists") or []

        # Built once from the listing we already have, so is_webradio() ->
        # _playlist_first_uri() doesn't re-issue `listplaylists` per entry.
        # Explicit isinstance(name, str) check (rather than dict.get(...)
        # truthiness alone) so mypy narrows the element type to plain str,
        # not "str | None" from dict.get()'s return type.
        known_playlist_names: set[str] = set()
        for entry in playlists:
            if isinstance(entry, dict):
                name = entry.get("playlist")
                if isinstance(name, str) and name:
                    known_playlist_names.add(name)

        result = []
        for playlist in playlists:
            if not isinstance(playlist, dict):
                oradio_log.trace("Skipping invalid playlist entry: %s", playlist)
                continue

            name = playlist.get("playlist")
            if not name or not name.strip():
                oradio_log.trace("Skipping empty playlist entry: %s", playlist)
                continue

            result.append({
                "playlist": name,
                "webradio": self.is_webradio(mpdlist=name, known_playlist_names=known_playlist_names)
            })

        return sorted(result, key=lambda x: x["playlist"].casefold())

    def get_songs(self, mpdlist: str) -> list[dict[str, str]]:
        """
        Retrieve songs from a playlist or directory in MPD.

        Args:
            mpdlist (str): Name of the playlist or directory.

        Returns:
            list[dict[str, str]]: List of song dicts, each with keys:
                'file' (str), 'artist' (str), 'title' (str).
                Playlist songs preserve their stored order; directory songs
                are sorted by artist name (case-insensitive).
        """
        def _safe(value: object, fallback: str) -> str:
            """Return value if it is a non-empty string, otherwise return fallback."""
            return value.strip() if isinstance(value, str) and value.strip() else fallback

        if not mpdlist or not str(mpdlist).strip():
            oradio_log.warning("Cannot get songs for invalid mpdlist '%s'", mpdlist)
            return []

        playlists     = self._execute("listplaylists") or []
        playlist_names = {
            p.get("playlist") for p in playlists
            if isinstance(p, dict) and p.get("playlist")
        }

        if mpdlist in playlist_names:
            details       = self._execute("listplaylistinfo", mpdlist) or []
            sort_by_artist = False  # playlists have a user-defined order; preserve it
            source_type    = "playlist"
        else:
            # Only fetch directories when mpdlist isn't already a known
            # playlist, so the common case (mpdlist is a playlist) skips
            # this extra MPD round-trip entirely.
            if mpdlist in self._disk_directories():
                details        = self._execute("lsinfo", mpdlist) or []
                sort_by_artist = True   # directory songs have no inherent order; sort by artist
                source_type    = "directory"
            else:
                oradio_log.debug("mpdlist '%s' not found as playlist or directory", mpdlist)
                return []

        if not details:
            oradio_log.debug("No songs found for %s '%s'", source_type, mpdlist)
            return []

        songs: list[dict[str, str]] = [
            {
                "file":   _safe(d.get("file"),   ""),
                "artist": _safe(d.get("artist"), "Unknown artist"),
                "title":  _safe(d.get("title"),  "Unknown title"),
            }
            for d in details
            if isinstance(d, dict)
        ]

        if sort_by_artist:
            songs.sort(key=lambda x: x["artist"].casefold())

        return songs

    def search(self, pattern: str) -> list[dict[str, str]]:
        """
        Search for songs by artist or title, removing duplicates.

        Args:
            pattern (str): Search string to match against artist or title.

        Returns:
            list[dict[str, str]]: Unique songs sorted by normalised artist then title.
                Each dict has keys: 'file', 'artist', 'title',
                'normalized_artist', 'normalized_title'.
        """
        def _normalize(text: str) -> str:
            """Normalise a string for comparison by removing case and diacritics."""
            if not isinstance(text, str):
                return ""
            text = text.strip().lower()
            text = normalize('NFD', text)
            return ''.join(c for c in text if category(c) != 'Mn')

        if not pattern or not isinstance(pattern, str) or not pattern.strip():
            oradio_log.debug("Empty or invalid search pattern: %s", pattern)
            return []

        pattern = pattern.strip()

        results = [
            result
            for field in ('artist', 'title')
            for result in (self._execute("search", field, pattern) or [])
            if isinstance(result, dict) and isinstance(result.get('file'), str)
        ]

        songs = [
            {
                'file':               result['file'],
                'artist':             result.get('artist', "Unknown artist"),
                'normalized_artist':  _normalize(result.get('artist', "Unknown artist")),
                'title':              result.get('title', "Unknown title"),
                'normalized_title':   _normalize(result.get('title', "Unknown title")),
            }
            for result in results
        ]

        # Deduplicate by normalised artist + title using an explicit loop so
        # set.add() is not used as a side-effect inside a comprehension condition.
        seen         = set()
        unique_songs = []
        for song in songs:
            key = (song['normalized_artist'], song['normalized_title'])
            if key not in seen:
                seen.add(key)
                unique_songs.append(song)

        return sorted(unique_songs, key=lambda x: (x['normalized_artist'], x['normalized_title']))

##### Stand-alone entry point #############################

if __name__ == '__main__':

    # Imports only relevant when stand-alone
    from utilities import input_prompt              # pylint: disable=ungrouped-imports
    from constants import GREEN, YELLOW, NC         # pylint: disable=ungrouped-imports

    # Most stand-alone entry points share this pattern across modules
    # pylint: disable=duplicate-code

    # Pylint PEP8 ignoring limit of max 12 branches and 50 statements is ok for test menu
    def interactive_menu():     # pylint: disable=too-many-branches,too-many-statements
        """
        Run an interactive self-test menu for MPDControl.
        Blocks until the user enters 0 to quit.
        """
        input_selection = (
            "\nSelect a function, input the number:\n"
            " 0-Quit\n"
            " 1-Play\n"
            " 2-Pause\n"
            " 3-Next\n"
            " 4-Stop\n"
            " 5-Clear\n"
            " 6-Play Preset 1\n"
            " 7-Play Preset 2\n"
            " 8-Play Preset 3\n"
            " 9-List directories\n"
            "10-List playlists\n"
            "11-List playlist songs\n"
            "12-Add (song to) a playlist\n"
            "13-Remove (song from) a playlist\n"
            "14-Search song(s)\n"
            "15-Check if preset is web radio\n"
            "16-Check if current song is web radio\n"
            "17-Update Database\n"
            "Select: "
        )

        mpd_client = MPDControl()

        while True:
            test_choice = input_prompt(input_selection, int, -1)
            match test_choice:
                case 0:
                    break
                case 1:
                    print("\nExecuting: Play.\n")
                    mpd_client.play()
                case 2:
                    print("\nExecuting: Pause.\n")
                    mpd_client.pause()
                case 3:
                    print("\nExecuting: Next.\n")
                    mpd_client.next()
                case 4:
                    print("\nExecuting: Stop.\n")
                    mpd_client.stop()
                case 5:
                    print("\nExecuting: Clear.\n")
                    mpd_client.clear()
                case 6:
                    print("\nExecuting: Play Preset 1\n")
                    mpd_client.play(preset="Preset1")
                case 7:
                    print("\nExecuting: Play Preset 2\n")
                    mpd_client.play(preset="Preset2")
                case 8:
                    print("\nExecuting: Play Preset 3\n")
                    mpd_client.play(preset="Preset3")
                case 9:
                    print("\nListing directories:")
                    results = mpd_client.get_directories()
                    if not results:
                        print(f"{YELLOW}No directories found{NC}")
                    else:
                        for idx, result in enumerate(results, start=1):
                            print(f"{GREEN}{idx:>2}. {result}{NC}")
                case 10:
                    print("\nListing playlists:")
                    results = mpd_client.get_playlists()
                    if not results:
                        print(f"{YELLOW}No playlists found{NC}")
                    else:
                        for idx, result in enumerate(results, start=1):
                            webradio_tag = "(webradio)" if result.get("webradio") else ""
                            print(f"{GREEN}{idx:>2}. {result.get('playlist')} {webradio_tag}{NC}")
                case 11:
                    print("\nListing songs")
                    selection = input("Enter playlist or directory: ")
                    results   = mpd_client.get_songs(selection)
                    if not results:
                        print(f"No songs found for list {selection}")
                    else:
                        for idx, result in enumerate(results, start=1):
                            print(f"{GREEN}{idx:>3}. {result}{NC}")
                case 12:
                    print("\nAdd (song to) a playlist")
                    name = input("Enter playlist name: ")
                    song = input("Enter playlist song (playlist/songfile): ")
                    mpd_client.add(name, song)
                case 13:
                    print("\nRemove (song from) a playlist")
                    name = input("Enter playlist name: ")
                    song = input("Enter playlist song (playlist/songfile): ")
                    mpd_client.remove(name, song)
                case 14:
                    print("\nSearch song(s)")
                    pattern = input("Enter search pattern: ")
                    results = mpd_client.search(pattern)
                    if results:
                        for idx, result in enumerate(results, start=1):
                            print(f"{GREEN}{idx:>4}. {result.get('artist')} - {result.get('title')}{NC}")
                    else:
                        print(f"\n{YELLOW}Search for pattern '{pattern}' did not return any songs{NC}")
                case 15:
                    selection = input("\nEnter preset number 1, 2 or 3 to check: ")
                    if selection.isdigit() and int(selection) in range(1, 4):
                        if mpd_client.is_webradio(preset=f"Preset{selection}"):
                            print(f"\n{GREEN}Preset{selection} playlist is a web radio{NC}\n")
                        else:
                            print(f"\n{GREEN}Preset{selection} playlist is NOT a web radio{NC}\n")
                    else:
                        print(f"\n{YELLOW}Invalid preset. Please enter a valid number{NC}\n")
                case 16:
                    if mpd_client.is_webradio():
                        print(f"\n{GREEN}Current playlist is a web radio{NC}\n")
                    else:
                        print(f"\n{GREEN}Current playlist is NOT a web radio{NC}\n")
                case 17:
                    print("\nExecuting: Update MPD Database\n")
                    mpd_client.update_database()
                case _:
                    print(f"\n{YELLOW}Please input a valid number{NC}\n")

    print("\nStarting test program...\n")

    interactive_menu()

    print("\nExiting test program...\n")

    # Restore temporarily disabled pylint duplicate code check
    # pylint: enable=duplicate-code
