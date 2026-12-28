#!/usr/bin/env python3
# pylint: disable=missing-function-docstring
# there are a large amount of functions which have clear name, no need for docstring
"""

  ####   #####     ##    #####      #     ####
 #    #  #    #   #  #   #    #     #    #    #
 #    #  #    #  #    #  #    #     #    #    #
 #    #  #####   ######  #    #     #    #    #
 #    #  #   #   #    #  #    #     #    #    #
  ####   #    #  #    #  #####      #     ####

Created on Januari 31, 2025
@author:        Henk Stevens & Olaf Mastenbroek & Onno Janssen
@copyright:     Copyright 2024, Oradio Stichting
@license:       GNU General Public License (GPL)
@organization:  Oradio Stichting
@version:       1
@email:         oradioinfo@stichtingoradio.nl
@status:        Development
@summary: Oradio control and statemachine

"""
import threading
import os
import signal
from os.path import ismount
from time import monotonic, sleep

from log_service import oradio_log
from backlight_service import Backlighting
from volume_control import VolumeControl
from mpd_control import MPDControl
from mpd_service import mpd_is_ready
from mpd_monitor import MPDMonitor     # Optional: MPD events monitoring in the background
from led_control import LEDControl
from touch_buttons import TouchButtons
from rms_service import RMService, INCIDENT
from usb_service import USBService
from web_service import WebService
from wifi_service import WifiService
from utilities import has_internet, DeferredStarter
# from system_sounds import play_sound    # For better readability. pylint: disable=wrong-import-order
from system_sounds import play_sound
from incident_service import IncidentHandler
from log_monitor import LogHealthMonitor
from rpi_monitor import RPiThrottlingMonitor
from power_service import get_power_status
from music_card_config import WIFI_SETUP_CARD_CODE, usb_mount_id
from music_card_control import handle_card_event
from nfc_bridge import NFCBridge, TOUCH_CONNECT_EVENT

# Message identifiers
from messaging import (
    INCIDENT_SOURCE,
    INCIDENT_RECOVERED,
    INCIDENT_POWER_ERROR,
    Commands,
    CommandMessage,
    IncidentMessage,
    MessageHandlerTemplate,
    USB_SOURCE,
    USB_ABSENT,
    USB_PRESENT,
    POWER_SOURCE,
    POWER_ERROR,
    WIFI_SOURCE,
    WIFI_CONNECTED,
    WIFI_DISCONNECTED,
    WIFI_ACCESS_POINT,
    WIFI_CONNECT_FAILED,
    WEB_SOURCE,
    WEB_IDLE,
    WEB_ACTIVE,
    WEB_PL1_PLAYLIST,
    WEB_PL2_PLAYLIST,
    WEB_PL3_PLAYLIST,
    WEB_PL1_WEBRADIO,
    WEB_PL2_WEBRADIO,
    WEB_PL3_WEBRADIO,
    WEB_PLAYING_SONG,
    VOLUME_SOURCE,
    VOLUME_CHANGED,
    BUTTON_SOURCE,
    BUTTON_SHORT_PRESS_PLAY,
    BUTTON_SHORT_PRESS_STOP,
    BUTTON_SHORT_PRESS_PRESET1,
    BUTTON_SHORT_PRESS_PRESET2,
    BUTTON_SHORT_PRESS_PRESET3,
    BUTTON_LONG_PRESS_PLAY,
)

##### GLOBAL constants ####################################
from constants import (
    ERROR_BLINK_CYCLE,
    USB_MOUNT_POINT,
    SOUND_START,
    SOUND_STOP,
    SOUND_PLAY,
    SOUND_NEXT,
    SOUND_PRESET1,
    SOUND_PRESET2,
    SOUND_PRESET3,
    SOUND_PRESET_EMPTY,
    SOUND_USB_PRESENT,
    SOUND_USB_ABSENT,
    SOUND_AP_START,
    SOUND_AP_STOP,
    SOUND_WIFI,
    SOUND_NO_WIFI,
    SOUND_NO_INTERNET,
    SOUND_NEW_PRESET,
    SOUND_NEW_WEBRADIO,
    SOUND_POWER_ERROR,
    LED_PLAY,
    LED_STOP,
    LED_PRESET1,
    LED_PRESET2,
    LED_PRESET3,
)

########## LOCAL constants ################################

# States in which the Oradio is playing music. on_webservice_active() relies
# on this set to stop it when the web service opens.
PLAY_STATES = {"StatePlay",
               "StatePreset1", "StatePreset2", "StatePreset3",
               "StatePlaySongWebIF"}

# States whose handler lights LED_PLAY; the presets light their own LED.
LED_PLAY_STATES = {"StatePlay", "StatePlaySongWebIF"}

# Blink cycle for "the Oradio is busy and will be ready shortly".
#
# Slower than ERROR_BLINK_CYCLE on purpose: the rate is what tells the two
# apart, so the user learns one meaning per speed rather than having to work out
# which state the Oradio is in.
#
# Local, unlike ERROR_BLINK_CYCLE: nothing outside this module blinks "busy".
# The crash handler cannot -- by the time it runs, the Oradio is not going to be
# ready shortly -- so there is no second reader and nothing to share.
STARTUP_BLINK_CYCLE = 1.0

# What belongs to each preset button: its LED and its announcement.
#
# One table because all three follow from the preset name, and passing them
# alongside it made every caller repeat what this already knows -- and made two
# functions that need the same thing look like they needed different things.
PRESETS = {
    "Preset1": (LED_PRESET1, SOUND_PRESET1),
    "Preset2": (LED_PRESET2, SOUND_PRESET2),
    "Preset3": (LED_PRESET3, SOUND_PRESET3),
}

# The subset of PLAY_STATES that has a preset behind it, so a question about
# "this button" can be asked of the preset rather than of whatever is playing.
PRESETS_BY_STATE = {f"State{preset}" for preset in PRESETS}

# How long the STOP LED blinks on reaching Idle after the incident service
# repaired something. Long enough to catch an eye in the room, short enough that
# it is over before anyone walks up to press a button.
INCIDENT_BLINK_SECONDS = 3.0

# Blink cycle for "the web interface is open". The slowest of the three, because
# it is the only one that is not about something being wrong: the Oradio plays
# or idles as usual while someone configures it from a phone.
WEBSERVICE_BLINK_CYCLE = 2.0

# How often a preset retry waiting for the library checks whether it has been
# overtaken. Short enough that a stale retry thread goes away quickly; the
# library becoming ready still wakes the current one at once.
PRESET_RETRY_POLL = 1.0

def run_later(delay: float, function, *args) -> None:
    """
    Run function(*args) after delay seconds, without waiting for it.

    Args:
        delay:    Seconds to wait before calling.
        function: What to call.
        *args:    Positional arguments for it.

    One construct for every "do this in a moment" in this module, so a reader
    does not have to work out whether slightly different Timer spellings mean
    different things.

    Fire and forget: nothing is kept, so nothing can be cancelled. A delay that
    has to be called off is a different thing and has its own machinery --
    see _arm_delayed_transition(), which stores its Timer for exactly that.

    Daemon by convention rather than by need: the Oradio is killed, not asked to
    exit, so the interpreter never waits on threads anyway. It costs nothing and
    keeps this the same as every other helper thread here.
    """
    timer = threading.Timer(delay, function, args=args)
    timer.name = f"run-later-{getattr(function, '__name__', 'call')}"
    timer.daemon = True
    timer.start()


################## Start-up sequence ######################

def log_startup_step(step: str) -> None:
    """
    Log seconds since power-on at a named point in the start-up sequence.

    Everything below this line runs at module level, one statement after the
    other, and most of it logs nothing at all -- so a slow step shows up in the
    log as a silence rather than as a duration. These markers turn that silence
    into data: 'grep STARTUP oradio.log' prints the whole sequence with the
    cost of each step as the difference between two lines.

    Measured against /proc/uptime rather than a monotonic clock started here,
    so the numbers can be compared with systemd's own: subtract the service
    start time from 'journalctl -b -u oradio' and what remains is Python.
    Comparing the first marker with that time gives the cost of the imports,
    which happen before any of this runs.

    Args:
        step: Short label for what has just finished.
    """
    try:
        with open("/proc/uptime", encoding="utf-8") as file:
            uptime = float(file.readline().split()[0])
    except (FileNotFoundError, ValueError, IndexError) as ex_err:
        oradio_log.warning("Could not read uptime: %s", ex_err)
        return

    oradio_log.info("STARTUP %-26s at %6.2fs", step, uptime)

# First marker, before anything else runs: everything up to here is interpreter
# start-up and module imports.
log_startup_step("imports done")

# Start Remote Service first, so it already follows the WiFi state when the
# power supply check below has to report through it. Other incidents reach RMS
# only through IncidentHandler, which subscribes further down: of the incidents
# published before that, only the most recent one per source is replayed to it.
remote_monitor = RMService()
remote_monitor.start()
log_startup_step("remote monitor")

""" Resource-owning modules have an explicit start/stop allowing it to possibly be restarted when failing. """  # pylint: disable=pointless-string-statement

# Any incident starting backlight is reported to and handled by IncidentHandler
Backlighting().start()
log_startup_step("backlighting")

# Instantiate led control
leds = LEDControl()
log_startup_step("led control")

# Any incident starting volume control is reported to and handled by IncidentHandler
VolumeControl().start()
log_startup_step("volume control")

# Instantiate and start the wifi service for monitoring wifi state
oradio_wifi_service = WifiService()
oradio_wifi_service.start()
log_startup_step("wifi service")

# Seconds between checks while waiting for WiFi to carry the power supply
# incident. Long on purpose: nothing else is happening, and a tight loop would
# only spin a core on a device that has already stopped being useful.
POWER_INCIDENT_WIFI_POLL = 10

# Get power supply info
power_status = get_power_status()
log_startup_step("power status")

# Verify the power contract.
#
# Only an actual verdict stops the Oradio. get_power_status() returns False
# when the HUSB238 answered and the contract is one Oradio cannot run on, and
# None when the register could not be read at all. The second is not a verdict:
# the supply may be fine, and refusing to run on an unanswered I2C transaction
# would cost a working device to guard against a fault that was never
# established.
#
# The runtime counterpart is on_incident_power_error(), for a supply that turns
# out not to keep up once the Oradio is running. Same fault, same remedy, and
# the same thing for the user to see and hear -- but a different mechanism,
# because StateMachine does not exist yet at this point in start-up and building
# it here would mean starting the whole Oradio on a supply that cannot run it.
if power_status is False:
    # Blink STOP/OFF led to indicate Oradio has an error
    leds.control_blinking_led(LED_STOP, ERROR_BLINK_CYCLE)

    # Inform the user to use the original power supply
    play_sound(SOUND_POWER_ERROR)

    # Report to RMS, but not before WiFi can carry it.
    #
    # send_message() holds an incident while WiFi is down or the clock is not
    # ready, and sends it once both are, so this wait is not what keeps the
    # report from being lost. It makes the order explicit: at this point in
    # start-up WifiService has usually only just handed its own start to a
    # background thread, and RMS has not seen a WIFI_CONNECTED message yet.
    #
    # Waiting has no cost. The Oradio is not going to serve this user again
    # either way, so the only thing left to accomplish is telling RMS why. An
    # Oradio that never reaches an access point never reports it, which is the
    # right outcome: there is no route by which it could.
    oradio_log.info("Waiting for WiFi to report the power supply incident")

    while not remote_monitor.wifi_connected:
        sleep(POWER_INCIDENT_WIFI_POLL)

    remote_monitor.send_message(INCIDENT, IncidentMessage(POWER_SOURCE, POWER_ERROR))

    # Stop execution: Oradio cannot function on this supply, and there is
    # nothing to recover from. Replacing the power supply means unplugging it,
    # which power-cycles the device, so the check runs again from the top on
    # its own. No re-check here, and no way out of this loop by design.
    while True:
        sleep(3600)

if power_status is None:
    # No verdict, so carry on and let the Oradio be useful. I2CService has
    # already published I2C_READ_FAILED, so the failed read is reported by the
    # layer that owns it and does not need a second incident here.
    oradio_log.warning("Power supply status unknown: continuing without a verified contract")
else:
    # Power contract is ok: log and continue
    oradio_log.info("Power supply: %sV @ %sA", power_status["voltage_v"], power_status["current_a"])

# Whether the captive portal is up, as last published by WebService.
#
# An Event and not a bool because it is written on the command handler thread
# and read on the state workers. Nothing ever waits on it -- there is no
# .wait() anywhere -- so the type is doing the smaller half of its job, but it
# says "shared across threads" at a glance, which a bool does not.
#
# Kept here rather than asking WebService.state on every read, for two reasons.
# It is what was last announced, so the LEDs and the announcements agree with
# each other even if the service moved on in between. And on_webservice_active()
# and on_webservice_idle() use it to drop a repeat of a message they already
# acted on, which needs their own record of what they did.
web_service_active = threading.Event() # Track status web_service
web_service_active.clear() # Start-up state is no Web service

# Any incident starting throttling monitor is reported to and handled by IncidentHandler
RPiThrottlingMonitor().start()
log_startup_step("throttling monitor")

# Any incident starting log monitor is reported to and handled by IncidentHandler
LogHealthMonitor().start()
log_startup_step("log health monitor")

# Initialise MPD client.
# Returns promptly even when mpd.service is not up yet: MPDService does not
# connect in its constructor, and every command fails fast while the circuit
# breaker is open.
#
# The monitor and the library scan below decide when to start on
# mpd_is_ready(), which asks the server directly instead of going through this
# object: two poll loops connecting on one shared MPDClient corrupt it. It waits
# for MPD's greeting, not just for the socket, so the work it releases does not
# then sit on MPDService's lock waiting for a server that is not answering.
mpd_control = MPDControl()
log_startup_step("mpd control")

# Start the MPD event monitor once MPD is actually there.
#
# MPDMonitor.start() blocks until its worker reports ready, and ready means the
# full database snapshot has been built. Against an mpd.service that is still
# coming up that measured 6.4 seconds, all of it in front of the start-up tune
# -- and the tune needs neither the monitor nor MPD.
#
# Nothing between here and the tune needs it either: the monitor exists to
# notice what MPD does later, so starting it a few seconds late costs nothing
# beyond a few early events nobody was listening for yet.
mpd_monitor = MPDMonitor()
log_startup_step("mpd monitor")

# inline=False because MPDMonitor.start() blocks until its worker has built the
# database snapshot.
mpd_monitor_starter = DeferredStarter(
    "MPD event monitor",
    mpd_is_ready,
    mpd_monitor.start,
    inline=False,
)
mpd_monitor_starter.start()

# Marks the hand-off, not the monitor being up: the start is deferred, so this
# is the point at which start-up stopped waiting for it.
log_startup_step("mpd monitor deferred")

# Preset validation and the first database scan both need MPD reachable AND the
# USB stick mounted. oradio.service is ordered After=basic.target only, and
# usb-drive-boot.service has nothing ordered after it, so at this point neither
# is guaranteed. Running them anyway reports every preset as broken and scans an
# empty library, and neither is ever retracted.
#
# Deferring costs nothing on the path that matters: the start-up tune, the
# buttons and the volume knob do not wait for the library to be scanned.

def _mpd_library_ready() -> bool:
    """True once MPD answers and the music directory is actually mounted."""
    return mpd_is_ready() and ismount(USB_MOUNT_POINT)

# CARD events use Linux mount identity and the MPD library for that
# mount. A queued event from an ejected stick must not select audio
# on the next stick, even when both were mounted at the same path.
_nfc_library_mount = None


def _initialise_library_for_mount():
    """Record which stick the completed initialization belongs to."""
    global _nfc_library_mount
    mount_id = usb_mount_id()
    mpd_control.initialise_library()
    if mount_id is not None and usb_mount_id() == mount_id:
        _nfc_library_mount = mount_id


mpd_library = DeferredStarter(
    "MPD library scan",
    _mpd_library_ready,
    _initialise_library_for_mount,
    inline=False,
)
mpd_library.start()
log_startup_step("mpd library scan")

# Whether a usable USB drive is in, as last published by USBService.
#
# Same shape as web_service_active above, and deliberately not USBService's own
# get_state(): that reads the mount point at the moment of asking, and having
# both meant two answers to one question with nothing deciding which won when
# they differed. This one is what the rest of the module has been told.
#
# Starts set so the start-up sequence runs, and so a button pressed during the
# start-up blink is accepted while the stick may still be on its way. The USB
# service's first message replaces it: within a second when the stick is
# already mounted or plainly absent, or once the boot-time mount has finished
# (an fsck of a dirty stick can take a while). Until then usb_known is clear.
usb_present = threading.Event()
usb_present.set() # USB present to go over start-up sequence (will be updated after first message of USB service

# Whether the USB service has said anything yet. Clear means "unknown": the
# start-up blink keeps going (StateStartUp is not left for StateIdle on its
# own), and a pressed button keeps blinking until the library is there. See
# StateMachine.release_startup().
usb_known = threading.Event()

# Set when the start-up blink has run its five seconds but the USB state is not
# known yet, so the move to StateIdle is held back until it is. Set and cleared
# under StateMachine._lock. Module-level rather than on the StateMachine, like
# usb_known, which it belongs with. See StateMachine.release_startup().
startup_idle_held = threading.Event()

# ----------------------State Machine------------------

class StateMachine:
    """Core Oradio application state machine: manages transitions between
    playback, presets, USB presence, web service, and networking states.
    """

    def __init__(self) -> None:
        self.state = "StateStartUp"
        self.prev_state: str | None = None

        # Two locks, always taken in this order: task_lock, then _lock.
        #
        # task_lock serialises the state handlers (and everything else that
        # sets LEDs or talks to MPD on behalf of a state): only one runs at a
        # time. Held for seconds at a time.
        #
        # _lock guards the bookkeeping: state, prev_state, _generation,
        # _handler_generation and _delayed_timers. transition() holds it from
        # first check to spawned worker, so a button press, a delayed
        # transition firing and a worker arming a timer can no longer
        # interleave. Never held while waiting for task_lock -- that would
        # invert the order. RLock because a delayed transition firing calls
        # transition() while already holding it.
        self.task_lock = threading.Lock()
        self._lock = threading.RLock()

        # Incremented for every state worker transition() spawns. A worker,
        # timer or retry carries the value it was created under, and does
        # nothing once a newer one exists. This is what keeps a handler that
        # was overtaken while it waited for task_lock -- threading.Lock is not
        # FIFO -- from running after the one that overtook it.
        self._generation = 0

        # The generation of the handler that currently holds task_lock (or
        # last held it). Lets code running inside a handler -- arming a
        # timer, scheduling an LED off, starting a retry -- tag what it
        # starts without every handler passing it around.
        self._handler_generation = -1

        # Set by play_web_preset_change(): which preset the web interface just
        # put a new playlist on, and the generation of the state worker that
        # will play it. _play_preset() uses it to choose ONE follow-up
        # announcement -- "new playlist" or "no music" -- once it knows what
        # play() found. Guarded by _lock.
        self._web_preset_change: tuple[str, int] | None = None

        self._websvc = None  # injected WebService

        # Dispatch table for run_state_method
        self._handlers = {
            "StatePlay": self._state_play,
            "StatePreset1": self._state_preset1,
            "StatePreset2": self._state_preset2,
            "StatePreset3": self._state_preset3,
            "StateStop": self._state_stop,
            "StatePlaySongWebIF": self._state_play_song_webif,
            "StateUSBAbsent": self._state_usb_absent,
            "StateStartUp": self._state_startup,
            "StateIdle": self._state_idle,
            "StateError": self._state_error,
        }
        self._delayed_timers: dict[str, threading.Timer] = {}   # key -> Timer

    def release_startup(self) -> None:
        """
        Finish the start-up blink now the USB state is known, if it was held.

        Called by on_usb_absent() on every message, and by on_usb_present()
        except when a returning stick takes a state other than StateStartUp
        to StateIdle. Does nothing unless the start-up timer already fired and
        found the state unknown, and the Oradio is still in StateStartUp -- a
        button pressed in the meantime took it elsewhere, and that is what the
        user asked for.

        Goes to StateIdle like the timer would have. With the stick absent,
        _commit_or_usb_absent() turns that into StateUSBAbsent: the STOP LED
        blinks on and the Oradio says the USB stick is missing.
        """
        with self._lock:
            if not startup_idle_held.is_set():
                return
            startup_idle_held.clear()
            if self.state != "StateStartUp":
                return
            oradio_log.info("USB state known: finishing start-up")
            self._transition_locked("StateIdle", reenter=False, recovered=False)

    def set_services(self, web_service):
        """Inject the (already-constructed) WebService instance."""
        self._websvc = web_service

    def start_webservice(self):
        """Start the injected WebService (if any) when USB is present."""
        web_service = self._websvc
        if web_service is None:
            return  # not yet injected

        if not usb_present.is_set():
            oradio_log.warning("WebService start blocked (USB absent)")
            return

        if web_service_active.is_set():
            oradio_log.debug("WebService is already active")
            play_sound(SOUND_AP_START)
            return

        oradio_log.info("Starting WebService: %r", web_service)

        # Blink first, because the start below takes seconds: the radio has to
        # switch to access-point mode and the server has to come up. Without it
        # the user holds the button, hears the click and sees nothing happen.
        leds.control_blinking_led(LED_PLAY, WEBSERVICE_BLINK_CYCLE)

        if web_service.start():
            return

        # The portal did not come up, and WebService.start() has already fallen
        # back to normal operation -- and asked for a restart if this was the
        # second failure in a row. Nothing is left to repair here.
        #
        # What is left is the LED. It was set blinking above to say "coming up",
        # and web_service_active is never set on a failed start, so nothing else
        # would ever turn it off: the Oradio would sit there promising a portal
        # that is not there. Restored the same way on_webservice_idle() does it,
        # since this is the same end state reached by a different route.
        oradio_log.warning("WebService did not start; restoring the play LED")
        if self.state == "StatePlay":
            leds.turn_on_led(LED_PLAY)
        else:
            leds.turn_off_led(LED_PLAY)

    # --- transition() helpers ---

    def _same_state_pressed_again(self, requested_state: str) -> bool:
        """
        Act on the state the Oradio is already in being asked for again.

        Args:
            requested_state: The state just requested.

        Returns:
            True when the press was handled here, so no state handler is needed.
            False lets the transition run, which re-enters the state and plays
            the preset from the start.

        Asked of the preset where there is one, and not of the current song. A web
        radio has no next song, and the question is whether this button holds one
        -- which is still true when nothing is playing, as after a stream that was
        refused for want of internet. Reading the current song instead answered
        "not a web radio" exactly then, and the Oradio skipped to a next song that
        does not exist.

        StatePlay has no preset behind it, so there the current song is the only
        thing there is to ask about: a web radio there gets no "next song"
        either.

        An empty queue means there is no next song for any of these states --
        an empty preset, or Play falling back to an empty DEFAULT_PRESET -- so
        then the state is entered again instead and its handler says why.
        """
        if self.state != requested_state or requested_state not in PLAY_STATES:
            return False

        preset = requested_state[len("State"):] if requested_state in PRESETS_BY_STATE else None

        if preset and mpd_control.typed_preset_needs_reload(preset):
            return False

        if preset and mpd_control.is_webradio(preset=preset):
            # Handled here rather than by letting the transition re-enter the
            # state, so that pressing the same button twice sounds the same
            # whatever is behind it. A playlist answers "next song" and a web
            # radio has no next song, but neither should announce the button
            # number again -- the user already heard it when they first pressed.
            if self._webradio_without_internet(preset):
                oradio_log.info("Web radio preset pressed again, still no internet")
                play_sound(SOUND_NO_INTERNET)
            else:
                oradio_log.debug("Same web radio preset pressed again: starting it over")
                mpd_control.play(preset=preset)
            return True

        if not mpd_control.has_queue():
            # Nothing loaded: the first press found an empty playlist or
            # directory, so there is no next song to go to. Announcing "next
            # song" would claim music that is not there. Re-entering the state
            # plays again and lets the handler say what is true now: still no
            # music, or the music that has been added since. Holds for Play
            # too, which falls back to DEFAULT_PRESET when the queue is empty.
            oradio_log.info("%s pressed again with nothing loaded: trying it again", requested_state)
            return False

        if not preset and mpd_control.is_webradio():
            # Play with a web radio in the queue: there is no next song, so no
            # "next song" either -- the same as a web radio preset pressed
            # again. play() resumes the stream if it was not playing and does
            # nothing when it is.
            if not self._internet_reachable():
                oradio_log.info("Play pressed again on a web radio, still no internet")
                play_sound(SOUND_NO_INTERNET)
            else:
                oradio_log.debug("Play pressed again on a web radio: keep playing")
                mpd_control.play()
            return True

        mpd_control.next()
        play_sound(SOUND_NEXT)
        oradio_log.debug("Next song")
        return True

    def _stop_webservice_if_needed(self, requested_state: str) -> bool:
        """Stop AP webservice if transitioning to Stop; return True if handled."""
        if requested_state == "StateStop" and web_service_active.is_set():
            oradio_web_service.stop()
            return True
        return False

    def _webradio_without_internet(self, preset: str) -> bool:
        """
        Whether this preset is a web radio the Oradio currently cannot reach.

        Args:
            preset: Preset key, e.g. "Preset1".

        Returns:
            True when it is a web radio and there is no usable internet.

        Asked by _play_preset() rather than used to refuse the transition. The
        press is a real request: the button the user pressed becomes the
        active one, its LED comes on, the previous one goes out and whatever
        was playing stops. Only the music cannot follow, and the Oradio says
        so. Refusing the transition would leave the old preset's LED on next to
        the new one and the old music playing under the announcement.

        Asks NetworkManager rather than resolving a name. NM keeps a
        connectivity assessment it refreshes by probing, so this is one D-Bus
        read with no network traffic, and it is the same signal that decides
        whether WIFI_CONNECTED is published -- so this answer and the WiFi
        state can never contradict each other.

        It is also the better answer. A captive portal resolves every name it
        is asked, so a successful DNS lookup behind one proves nothing, and a
        stream started there plays a login page instead of audio. NM reports
        that as PORTAL and this blocks it.

        has_internet() is the fallback for one case: NM could not be
        asked at all, because the event listener is not running. Refusing to
        play on "we could not tell" would take music away over a fault that
        has nothing to do with the connection, so the DNS probe gets the last
        word there.
        """
        # Preset check first: a preset that is not a webradio needs
        # no connectivity answer at all.
        if not mpd_control.is_webradio(preset=preset):
            return False

        return not self._internet_reachable()

    @staticmethod
    def _internet_reachable() -> bool:
        """
        Whether the Oradio can reach the internet right now.

        NetworkManager's connectivity assessment, with a DNS probe as fallback
        when NM could not be asked; see _webradio_without_internet() for why.
        """
        connected = oradio_wifi_service.has_connectivity()
        if connected is None:
            oradio_log.debug("NetworkManager could not be asked; falling back to a DNS probe")
            connected = has_internet()
        return bool(connected)

    def _commit_or_usb_absent(self, requested_state: str) -> None:
        """Commit the target state if USB present; else force USBAbsent."""
        if usb_present.is_set():
            self.prev_state = self.state
            self.state = requested_state
            oradio_log.info("State changed: %s → %s", self.prev_state, self.state)
        else:
            oradio_log.info("Transition to %s blocked (USB absent)", requested_state)
            if self.state != "StateUSBAbsent":
                self.prev_state = self.state
                self.state = "StateUSBAbsent"
                oradio_log.debug("State set to StateUSBAbsent")

    def _spawn_state_worker(self, *, recovered: bool = False) -> None:
        """
        Run the state handler in a separate daemon thread.

        Args:
            recovered: Passed on to the handler; see transition().

        Must be called with _lock held. Starts a new generation, so every
        worker, timer and retry from before this point is now stale.
        """
        self._generation += 1
        threading.Thread(
            target=self.run_state_method, args=(self.state, self._generation),
            kwargs={"recovered": recovered}, daemon=True,
            name=f"state-worker-{self.state}",
        ).start()

    def is_current(self, generation: int) -> bool:
        """Whether no transition has spawned a newer state worker since `generation`."""
        with self._lock:
            return generation == self._generation

    def play_music_card(self, selection: str | list[dict], *, mount_id=None) -> bool:
        """Explicit playlist selection, including when already in StatePlay.

        The command consumer calls this; never call from a state worker.
        Serialise with state workers and hold bookkeeping through playback so
        Stop/Error cannot be overtaken by this action. No NFC access here.
        """
        with self.task_lock:
            with self._lock:
                if self.state == "StateError" or not usb_present.is_set():
                    return False
                if isinstance(selection, str):
                    started = mpd_control.play_playlist(selection)
                else:
                    started = mpd_control.play_card_sources(
                        selection, lambda: mount_id is not None and usb_mount_id() == mount_id,
                    )
                if not started:
                    oradio_log.warning("Music card selection unavailable: %s", selection)
                    return False
                self._cancel_all_delayed()
                self._generation += 1
                self._handler_generation = self._generation
                self._web_preset_change = None
                self.prev_state = self.state
                self.state = "StatePlay"
                leds.turn_off_all_leds()
                if web_service_active.is_set():
                    leds.control_blinking_led(LED_PLAY, WEBSERVICE_BLINK_CYCLE)
                else:
                    leds.turn_on_led(LED_PLAY)
                # Every accepted card is an explicit new start, including
                # StatePlay -> StatePlay. The NFC reader suppresses repeated
                # events while the same card remains present.
                play_sound(SOUND_PLAY)
                oradio_log.info("Music card state: %s -> StatePlay", self.prev_state)
                oradio_log.info("Music card started selection: %s", selection)
                return True

    def play_web_preset_change(self, preset: str) -> None:
        """
        Re-enter a preset because the web interface put a new playlist on it.

        Args:
            preset: The preset that changed, e.g. "Preset1".

        Remembers the change together with the generation of the worker the
        transition spawns, all under _lock, so that worker -- and only that
        worker, or the retry it starts -- picks it up. A press that overtakes
        it makes the generation stale, so a later press of the same button is
        not announced as a new playlist.
        """
        with self._lock:
            self._web_preset_change = None
            if self._transition_locked(f"State{preset}", reenter=True, recovered=False):
                self._web_preset_change = (preset, self._generation)

    def _take_web_preset_change(self, preset: str) -> bool:
        """
        Whether this play of `preset` is the one the web interface asked for.

        Clears the record either way: it answers for exactly one outcome.
        Must be called from a state handler (or its retry), with task_lock held.
        """
        with self._lock:
            change = self._web_preset_change
            self._web_preset_change = None
            return change == (preset, self._handler_generation)

    def _led_off_later(self, delay: float, led: str) -> None:
        """
        Turn an LED off after `delay` seconds, unless the state moved on.

        Args:
            delay: Seconds to wait.
            led:   The LED to turn off.

        Called from a state handler, so it is tagged with that handler's
        generation. A plain run_later(turn_off_led) could not be called off,
        and switched off whatever a newer state had put on that LED in the
        meantime -- the error blink of a USB stick pulled within seconds of
        Stop, or of a StateError entered right after a recovery.
        """
        generation = self._handler_generation

        def _off() -> None:
            # task_lock first, in the documented order: holding it means no
            # handler is setting LEDs while this decides and acts.
            with self.task_lock:
                if not self.is_current(generation):
                    oradio_log.debug("Not turning off %s: state moved on", led)
                    return
                leds.turn_off_led(led)

        run_later(delay, _off)

    # ---- delayed-transition helpers ----
    def _cancel_all_delayed(self):
        """
        Cancel and clear all pending delayed transitions. Must be called with _lock held.

        cancel() cannot stop a timer whose callback has already started; that
        callback finds itself gone from _delayed_timers and does nothing (see
        _arm_delayed_transition()).
        """
        for timer in self._delayed_timers.values():
            try:
                timer.cancel()
            except (RuntimeError, ValueError):
                pass
        self._delayed_timers.clear()

    def _arm_delayed_transition(self, key: str, delay_s: float, target_state: str,
                                from_state: str | None = None):
        """
        Schedule an interruptible delayed transition; replaces any existing with same key.

        Args:
            key:          Identifies the timer, so re-arming replaces it.
            delay_s:      Seconds before the transition fires.
            target_state: Where to go when it fires.
            from_state:   Arm only while the machine is still in this state.

        Called from a state handler, which runs on a worker thread started by
        transition() after it cancelled the previous timers. A button pressed
        in between is committed by transition() on its own thread -- and arming
        anyway would throw away, a few seconds later, what the user just asked
        for. Pressing a preset while the start-up LED blinked started the music
        and then stopped it again when the blinking ended.

        Closed by checking, under _lock, that the calling handler's generation
        is still the current one: any transition committed since then has
        bumped it. from_state is checked as well, as a second guard.

        The fire side is closed the same way: a timer whose callback already
        started cannot be cancelled, so the callback checks under _lock that
        it is still the armed timer for its key. Every transition clears
        _delayed_timers, so a timer overtaken by a button press does nothing.
        """
        with self._lock:
            if self._handler_generation != self._generation:
                oradio_log.info("Not arming %s: a newer transition is pending", key)
                return

            if from_state is not None and self.state != from_state:
                oradio_log.info(
                    "Not arming %s: state moved from %s to %s", key, from_state, self.state
                )
                return

            old = self._delayed_timers.pop(key, None)
            if old is not None:
                try:
                    old.cancel()
                except (RuntimeError, ValueError) as err:
                    oradio_log.debug("Failed to cancel previous timer: %s", err)

            def _fire() -> None:
                with self._lock:
                    if self._delayed_timers.get(key) is not timer:
                        oradio_log.debug("Delayed %s overtaken; not firing", key)
                        return
                    del self._delayed_timers[key]
                    self.transition(target_state)

            timer = threading.Timer(delay_s, _fire)
            timer.name = f"delayed-{target_state}"
            timer.daemon = True
            self._delayed_timers[key] = timer
            timer.start()

    def transition(self, requested_state: str, *, reenter: bool = False,
                   recovered: bool = False) -> bool:
        """
        Ask for a state, and say whether a handler will run for it.

        Args:
            requested_state: State to move to.
            reenter:         Run the handler again even when the Oradio is
                             already in that state. Asking for the state you are
                             in normally means "next song"; the web interface
                             changing that preset's playlist means "load what I
                             just chose", and only the caller knows which.
            recovered:        Say that something was wrong, once the new state
                             is settled. Passed rather than left in a module
                             flag: it belongs to this one transition, and a flag
                             would have to be found somewhere else to know that
                             a transition announces anything.

        Returns:
            True when a state worker was spawned, so the handler for the
            requested state will set the LEDs and announce what happened. False
            when a guard above answered instead -- next song, stopping the web
            service, StateError -- and nothing further will touch them.

            play_web_preset_change() depends on it: it records the web change
            for the spawned worker only when this is True, and that record is
            what makes _play_preset() announce a new playlist. Change what True
            means and that announcement breaks. The touch buttons ignore it; a
            preset press that hits a guard ("next song", or StateError) leaves
            the state and the LEDs as they were.

        Request a transition; applies guards and spawns the handler.

        Thread-safe: called from the command handler and from delayed-transition
        timers, and holds _lock throughout so the check, the commit, the timer
        cancel and the spawn are one step. Never takes task_lock, which keeps
        the lock order (task_lock before _lock) intact. Note that the guards
        below can talk to MPD ("next song") or stop the web service while
        holding _lock; a timer firing then waits, which is what it should do.
        """
        with self._lock:
            return self._transition_locked(requested_state, reenter=reenter, recovered=recovered)

    def _transition_locked(self, requested_state: str, *, reenter: bool,
                           recovered: bool) -> bool:
        """transition() itself; see there. Must be called with _lock held."""
        if self.state == "StateError":
            oradio_log.warning("Ignoring transition to %s because StateError is active", requested_state)
            return False

        if requested_state == "StateError":
            # A fault stop: no guard below may redirect or swallow it.
            self._cancel_all_delayed()
            self.prev_state = self.state
            self.state = "StateError"
            oradio_log.info("State changed: %s → StateError", self.prev_state)
            self._spawn_state_worker()
            return True

        if (self.state == "StateStartUp" and requested_state == "StateIdle"
                and not recovered and not usb_known.is_set()):
            # The start-up timer fired before the USB service said whether the
            # stick is in (its boot-time mount is still running). Going to Idle
            # now would stop the blink and then, if the stick turns out to be
            # absent, start a different one. Hold here instead; the first USB
            # message finishes the start-up through release_startup().
            oradio_log.info("Start-up done, USB state not known yet: keep blinking")
            startup_idle_held.set()
            return False

        oradio_log.info("Request Transitioning from %s to %s", self.state, requested_state)

        self._cancel_all_delayed()

        if not reenter and self._same_state_pressed_again(requested_state):
            return False

        if self._stop_webservice_if_needed(requested_state):
            return False

        self._commit_or_usb_absent(requested_state)

        self._spawn_state_worker(recovered=recovered)
        return True

    def run_state_method(self, state_to_handle: str, generation: int, *,
                         recovered: bool = False) -> None:
        """
        Dispatch state handling to the right handler.

        Args:
            state_to_handle: The state whose handler to run.
            generation:      The generation transition() spawned this worker
                             under; see _generation.
            recovered:       Blink the STOP LED once the handler is done, to say
                             the incident service repaired something.

        Skipped when a newer transition has been committed while this worker
        waited for task_lock. Workers queue on that lock in no particular
        order, so without this Preset1 then Preset2 pressed quickly could end
        with state StatePreset2 and Preset1 playing -- or, worse, an older
        _state_play() starting the music again after StateError stopped it.
        The newest worker always runs, so the last request is what the user
        gets.

        The blink goes here and not in the handler because turn_off_all_leds()
        above would switch it off again: it runs immediately before every
        handler, so anything the handler starts on its own behalf survives, and
        anything started before it does not.
        """
        with self.task_lock:
            with self._lock:
                if generation != self._generation:
                    oradio_log.info(
                        "Skipping handler for %s: overtaken by a newer transition (now %s)",
                        state_to_handle, self.state,
                    )
                    return
                self._handler_generation = generation

            leds.turn_off_all_leds()
            handler = self._handlers.get(state_to_handle, self._state_unknown)
            handler()

            if recovered:
                # ERROR_BLINK_CYCLE, the rate the user already knows as trouble,
                # rather than a fourth rate for "there was trouble but it is
                # over": the LED stopping after a few seconds is what says the
                # fault is behind us, and a vocabulary of four speeds is one
                # nobody learns.
                #
                # A timer and not a sleep: task_lock is held here, so waiting
                # would be three seconds in which no button could change
                # anything. Tagged with this generation, so it leaves alone an
                # error blink a newer state started on the same LED.
                leds.control_blinking_led(LED_STOP, ERROR_BLINK_CYCLE)
                self._led_off_later(INCIDENT_BLINK_SECONDS, LED_STOP)

    # --- State handlers ---

    def _state_play(self):
        self._play_current()

    def _play_current(self, *, retry_if_not_ready: bool = True) -> None:
        """
        Resume or start playback for the Play button, waiting for the library if needed.

        Args:
            retry_if_not_ready: Hand a press that came before the library was
                                ready to _retry_when_library_ready(). False when
                                called from there.

        Must be called with task_lock held.

        Same shape as _play_preset(): the LED blinks first, so a press during
        the start-up blink is visibly accepted, and keeps blinking until the
        music actually starts. Before the library is ready there is nothing to
        play from -- on a cold boot the stick may still be in fsck -- and
        play() would load an empty preset or a queue whose files are not there.
        """
        leds.control_blinking_led(LED_PLAY, STARTUP_BLINK_CYCLE)

        if retry_if_not_ready and not mpd_control.wait_for_library(0):
            oradio_log.info("Play pressed before the library was ready")
            self._start_library_retry(
                "Play", lambda: self._play_current(retry_if_not_ready=False),
            )
            return

        result = mpd_control.play()
        if web_service_active.is_set():
            leds.control_blinking_led(LED_PLAY, WEBSERVICE_BLINK_CYCLE)
        else:
            leds.turn_on_led(LED_PLAY)
        play_sound(SOUND_PLAY)

        # With an empty queue play() falls back to DEFAULT_PRESET. When that
        # preset has no music, say so, as a preset button does: otherwise the
        # Oradio says "aan" and then stays silent, which reads as "it worked".
        if result is False:
            oradio_log.info("Play pressed, but the default preset has no music")
            run_later(2, play_sound, SOUND_PRESET_EMPTY)

    def _play_preset(self, preset: str, *, retry_if_not_ready: bool = True) -> None:
        """
        Play a preset and say what happened, waiting for the library if needed.

        Args:
            preset:             Preset key to play, e.g. "Preset1".
            retry_if_not_ready: Hand a "not ready yet" to _retry_when_library_ready(). False
                                when called from _retry_when_library_ready() itself, so a
                                play() that keeps failing after the library is
                                ready cannot loop.

        Must be called with task_lock held (from a state handler or from
        _retry_when_library_ready()).

        The LED blinks first, at the rate this module already uses for "busy".
        play() can take seconds -- it waits on MPDControl's sequence lock,
        which the library scan holds while it sanitises the playlists -- and a
        button that does nothing visible for that long reads as a button that
        did not work.

        Four outcomes. Three of them announce the button first -- "een", "twee",
        "drie" -- because the user pressed it and deserves to know it was heard,
        and only then say what came of it:

          playing        LED solid, nothing further to say.
          empty preset   Two seconds later, the announcement that this button
                         has no music. The user can fix that in the web
                         interface.
          no internet    Two seconds later, the announcement that there is no
                         internet. The button holds a web radio and the Oradio
                         cannot reach it -- which is always the case while the
                         captive portal is up, since hosting it means being off
                         the household network.
          not ready yet  The one that says nothing at all. The press arrived
                         while the library was still being scanned, and both
                         "no music" and "no internet" would be wrong -- the
                         preset is fine, there is just nothing to play from yet.
                         Handed to a thread that waits for the scan and asks
                         again.
        """
        led, sound = PRESETS[preset]

        # Blink first, before anything here talks to MPD. Not only play() can
        # take seconds: the web radio check below asks MPD for the preset's
        # playlist too, and on a cold boot that waits for mpd.service to come
        # up -- seconds with every LED dark, because the state machine has just
        # turned them all off. The blink is the answer to
        # "was my press heard" and must not wait for any of that.
        #
        # Every path below ends in turn_on_led(), which stops this worker
        # first, so when MPD answers at once the blink is replaced by a solid
        # LED before a cycle has passed and nobody sees it.
        leds.control_blinking_led(led, STARTUP_BLINK_CYCLE)

        # Before the library is ready there is nothing to ask: presets.json
        # lives on the stick, which on a cold boot may still be in fsck, and
        # every question below would come back as "empty preset". Wait for it
        # with the LED blinking, rather than announce something untrue.
        if retry_if_not_ready and not mpd_control.wait_for_library(0):
            oradio_log.info("Preset '%s' pressed before the library was ready", preset)
            self._start_library_retry(
                preset, lambda: self._play_preset(preset, retry_if_not_ready=False),
            )
            return

        # Asked before playing, because the answer is "not now" rather than
        # "not ever": starting a stream with no route out leaves MPD retrying a
        # URL it cannot reach, and it would begin playing by itself the moment
        # the portal closes and WiFi comes back -- music nobody asked for.
        if self._webradio_without_internet(preset):
            oradio_log.info("Preset '%s' is a webradio and there is no internet", preset)
            self._take_web_preset_change(preset)
            mpd_control.stop()
            leds.turn_on_led(led)
            play_sound(sound)
            run_later(2, play_sound, SOUND_NO_INTERNET)
            return

        result = mpd_control.play(preset=preset)

        # Exactly one follow-up announcement. When the web interface just put a
        # playlist on this button, "new playlist" used to be scheduled by
        # _webservice_playlist_changed() at the same two seconds as "no music"
        # here, and the two played over each other for an empty playlist. Only
        # this point knows which of them is true, so it alone decides.
        if result:
            leds.turn_on_led(led)
            play_sound(sound)
            if self._take_web_preset_change(preset):
                run_later(2, play_sound, SOUND_NEW_PRESET)
            return

        if result is False:
            # An empty playlist: "no music" is what the user needs to hear,
            # whether it was pressed or just set from the web interface.
            self._take_web_preset_change(preset)
            leds.turn_on_led(led)
            play_sound(sound)
            run_later(2, play_sound, SOUND_PRESET_EMPTY)
            return

        if not retry_if_not_ready:
            self._take_web_preset_change(preset)
            # The library is ready and play() still has nothing. Not "empty
            # preset" (play() says False for that) and not worth another
            # round: say which button it was and stop blinking.
            oradio_log.error("Preset '%s' still not playable after the library became ready", preset)
            leds.turn_on_led(led)
            play_sound(sound)
            return

        oradio_log.info("Preset '%s' pressed before the library was ready", preset)
        self._start_library_retry(
            preset, lambda: self._play_preset(preset, retry_if_not_ready=False),
        )

    def _start_library_retry(self, label: str, replay) -> None:
        """
        Start a thread that runs `replay` once the library is ready.

        Args:
            label:  What was pressed, for the log and the thread name.
            replay: Called under task_lock once the library is ready, unless
                    the press was overtaken first.

        Must be called from a state handler: the retry is tagged with that
        handler's generation.
        """
        threading.Thread(
            target=self._retry_when_library_ready,
            args=(label, replay, self._handler_generation),
            daemon=True, name=f"library-retry-{label}",
        ).start()

    def _retry_when_library_ready(self, label: str, replay, generation: int) -> None:
        """
        Carry out a press (a preset or Play) that came before the library was ready.

        Args:
            label:      What was pressed, for the log.
            replay:     What to run once the library is ready.
            generation: The generation of the handler that started this retry.

        Runs on its own thread so the command handler is free while it waits.
        The LED keeps blinking throughout, which is the whole point: the user
        pressed a button and can see it is still being worked on.

        Cancelled by the user rather than by a timer: any transition after the
        press makes this generation stale, and the retry is dropped -- so a
        press that has been overtaken cannot start music nobody asked for. That
        also means at most one retry ever plays: Preset1, Preset2, Preset1
        pressed before the library is ready leaves three waiting threads, and
        only the last one is current. The wait is in slices so the stale ones
        notice and exit instead of waiting for the library for ever.

        Plays under task_lock, like a state handler, and not under the state
        machine lock: play() can take seconds, and holding the state machine
        lock for that long would freeze every button. It also keeps it from
        running at the same time as a handler's turn_off_all_leds().
        """
        while not mpd_control.wait_for_library(PRESET_RETRY_POLL):
            if not self.is_current(generation):
                oradio_log.info("Dropping retry of '%s': overtaken while waiting", label)
                return

        with self.task_lock:
            with self._lock:
                if generation != self._generation:
                    oradio_log.info("Dropping retry of '%s': state is now %s", label, self.state)
                    return
                self._handler_generation = generation
            oradio_log.info("Library ready: carrying out '%s'", label)
            replay()

    def _state_preset1(self):
        self._play_preset("Preset1")
        if web_service_active.is_set():
            leds.control_blinking_led(LED_PLAY, WEBSERVICE_BLINK_CYCLE)

    def _state_preset2(self):
        self._play_preset("Preset2")
        if web_service_active.is_set():
            leds.control_blinking_led(LED_PLAY, WEBSERVICE_BLINK_CYCLE)

    def _state_preset3(self):
        self._play_preset("Preset3")
        if web_service_active.is_set():
            leds.control_blinking_led(LED_PLAY, WEBSERVICE_BLINK_CYCLE)

    def _state_stop(self):
        # Not leds.oneshot_on_led(): _led_off_later() ties the turn-off to this
        # handler's generation, so once the state has moved on it leaves
        # LED_STOP to whatever the newer state put on it within the four
        # seconds (the error blink of a USB stick pulled right after Stop).
        leds.turn_on_led(LED_STOP)
        self._led_off_later(4, LED_STOP)
        if mpd_control.is_webradio():
            mpd_control.stop()
        else:
            mpd_control.pause()
        play_sound(SOUND_STOP)
        # Schedule interruptible transition to Idle after 4 seconds (non-blocking)
        oradio_log.info("Stop: scheduling transition to Idle in 4 s (interruptible)")
        self._arm_delayed_transition("StopToIdle", 4.0, "StateIdle", from_state="StateStop")
        # handler returns immediately; task_lock released, UI remains responsive

    def _state_play_song_webif(self):
        """
        Show that a song the web interface started is playing.

        Entered from on_webservice_playing_song() only, after the web
        interface had MPD play the song. No SOUND_PLAY: the tune confirms a
        Play press on the Oradio, and here the user started the song in the
        web interface and hears the song itself. play() leaves a song that is
        already playing alone.
        """
        if web_service_active.is_set():
            leds.control_blinking_led(LED_PLAY, WEBSERVICE_BLINK_CYCLE)
        else:
            leds.turn_on_led(LED_PLAY)
        mpd_control.play()

    def _state_usb_absent(self):
        leds.control_blinking_led(LED_STOP, ERROR_BLINK_CYCLE)
        mpd_control.stop()

        # Unguarded for the same reason as on_usb_present(): pulling the stick
        # is a user action, so it is answered even when the Oradio is off.
        play_sound(SOUND_STOP)
        play_sound(SOUND_USB_ABSENT)
        if web_service_active.is_set():
            oradio_web_service.stop()

    def _state_startup(self):
        # The tune goes FIRST, before anything else in this handler.
        #
        # It is what tells the user the Oradio is alive, and the window between
        # it and the first touch is the budget the rest of the system starts up
        # in. Every call placed ahead of it spends that budget instead of using
        # it: leds.control_blinking_led() below drives GPIO, and anything
        # else added here would come before the user hears anything.
        #
        # play_sound() is fire-and-forget -- it launches aplay detached and
        # returns -- so this costs the rest of the handler nothing.
        play_sound(SOUND_START)

        # FOR ANALYSIS: Get time since power-on. Read straight after the launch
        # above, so it measures when the tune actually started.
        try:
            with open("/proc/uptime", encoding="utf-8") as file:
                uptime = float(file.readline().split()[0])
            oradio_log.debug("Playing SOUND_START %.2f seconds after power-on", uptime)
        except (FileNotFoundError, ValueError, IndexError) as ex_err:
            oradio_log.warning("Could not read uptime: %s", ex_err)

        leds.control_blinking_led(LED_STOP, STARTUP_BLINK_CYCLE)
        oradio_log.debug("Starting-up")

        # No MPD command here. There is nothing to silence: this process has
        # just started and has not told MPD to play anything.
        #
        # Keeping MPD out of this handler also keeps the connect out of it. The
        # first MPD command of the run pays the connect, and on a cold boot MPD
        # is not up yet at this point, so a command here would hold up the
        # timer below -- the LED would blink for the connect plus five seconds,
        # and the Oradio would reach Idle that much later. Anything MPD needs
        # at start-up belongs in initialise_library() on the background thread,
        # where it holds nothing up.

        oradio_log.info("Startup: scheduling transition to Idle in 5 s")
        self._arm_delayed_transition("StartupToIdle", 5.0, "StateIdle", from_state="StateStartUp")

    def _state_idle(self):
        if web_service_active.is_set():
            leds.control_blinking_led(LED_PLAY, WEBSERVICE_BLINK_CYCLE)

        if mpd_control.is_webradio():
            mpd_control.stop()
        else:
            mpd_control.pause()
        oradio_log.debug("In Idle state, wait for next step")

    def _state_error(self):
        """
        This state is a fault the Oradio cannot run through.
        Stop the music and blink the STOP LED indicating the error.
        """
        mpd_control.stop()
        leds.control_blinking_led(LED_STOP, ERROR_BLINK_CYCLE)

    def _state_unknown(self):
        oradio_log.error("Unknown state requested: %s", self.state)

# -------------Messages handler: -----------------

# 1) Functions which define the actions for the messages

# -------------------VOLUME------------------------

def on_volume_changed() -> None:
    oradio_log.info("Volume changed acknowlegded")
    if state_machine.state in {"StateIdle"}:
        state_machine.transition("StatePlay")

# -------------------USB---------------------------

def on_usb_absent():
    oradio_log.info("USB absent acknowlegded")
    usb_known.set()
    if usb_present.is_set():
        usb_present.clear()
        if state_machine.state != "StateStartUp":
            state_machine.transition("StateUSBAbsent")

    # After usb_present is cleared, so a held start-up ends in StateUSBAbsent.
    state_machine.release_startup()

def on_usb_present():
    oradio_log.info("USB present acknowledged")
    usb_known.set()
    if usb_present.is_set():
        # The first message at start-up: usb_present starts set, so there is
        # nothing to announce, and the boot-time library scan is already
        # waiting for the mount. Only the start-up blink may need finishing.
        state_machine.release_startup()
        return
    usb_present.set()

    # Played whatever state the Oradio is in: pushing a stick in is a user
    # action, and the confirmation that it was accepted is wanted whether the
    # Oradio is playing or off.
    play_sound(SOUND_USB_PRESENT)

    # The stick may have arrived after the boot-time set-up gave up, and it may
    # carry a different presets.json than the last one, so the library is
    # prepared again. If MPD is still not up it only logs a warning: the MPD
    # commands fail fast, and the library is marked ready all the same.
    #
    # On its own thread, like the boot-time scan. This handler runs on the one
    # command-handler thread that also serves every button press, and preparing
    # the library is a string of MPD commands - several of them writing playlist
    # files to the stick that was just inserted.
    # Run inline, anything that slows those down makes the buttons wait, and
    # anything that stops them makes the Oradio unresponsive until power is pulled.
    # initialise_library() serialises itself, so overlapping inserts are safe.
    threading.Thread(
        target=_initialise_library_for_mount,
        daemon=True, name="usb-library-init",
    ).start()
    # Transition to Idle after USB is inserted
    if state_machine.state != "StateStartUp":
        state_machine.transition("StateIdle")
    else:
        state_machine.release_startup()

# -------------------WIFI--------------------------

# Messages when after the closure of the Oradio AP Webservice the Wifi connection is/not made

def on_wifi_connected():
    """
    Note that WiFi is up, and say so if the user is waiting to hear it.

    Announced only after the user picked a network in the web interface. The
    Oradio reconnects on its own after the portal closes, after a router reboot
    and after coming back into range, and announcing each of those is the Oradio
    talking about itself to someone who did not ask.

    The announcement is delayed so it follows "OradioAP stopped". Submitting a
    network starts the connect and the portal tear-down at the same time, on
    separate threads, and the outcome can arrive before the portal reports
    WEB_IDLE. The user should hear what happened in the order it happened:
    first the access point going away, then whether the new network works.

    Taken here rather than when the timer fires: this is the moment the outcome
    arrived, and four seconds later another attempt could have replaced it.
    """
    oradio_log.info("Wifi is connected acknowledged")

    if not oradio_wifi_service.take_user_connect():
        oradio_log.debug("WiFi connected on its own: nothing to announce")
        return

    # The user picked this network and is waiting for the answer, so this plays
    # whatever state the Oradio is in. By the time the timer fires the portal is
    # closed and the Oradio sits in StateIdle, so a check on "playing or portal
    # open" would always say no and the user would hear nothing.
    #
    # Only a stop press in the meantime silences it: four seconds is long enough
    # for that, and the Oradio would then announce itself after going quiet.
    # StateStop lasts four seconds before moving on to StateIdle, so a press
    # inside this window is still visible when the timer fires.
    def _announce() -> None:
        if state_machine.state == "StateStop":
            oradio_log.debug("Stop pressed meanwhile: not announcing WiFi connected")
            return
        play_sound(SOUND_WIFI)

    run_later(4, _announce)


def on_wifi_fail_connect():
    """
    Note that connecting failed, and say so if the user is waiting to hear it.

    Same rule as on_wifi_connected() above, for the same reason: this is only
    news to someone who just picked a network and is standing there waiting to
    find out whether it worked. A radio that drops off the household network by
    itself is not their doing and not theirs to fix from here.

    Delayed like on_wifi_connected(), and here it matters even more. A wrong
    password makes NetworkManager fail fast, so WIFI_CONNECT_FAILED typically
    arrives before the portal tear-down publishes WEB_IDLE. Played at once,
    "WiFi not connected" would come first and overlap "OradioAP stopped",
    since play_sound() does not wait for a sound to finish. The failure is also
    the message the user has to act on, so it should be the last thing they hear.

    Taken here rather than when the timer fires: this is the moment the outcome
    arrived, and four seconds later another attempt could have replaced it.
    """
    oradio_log.info("Wifi fail connect acknowledged")

    if not oradio_wifi_service.take_user_connect():
        oradio_log.debug("WiFi failure without a user request: nothing to announce")
        return

    # Four seconds covers the portal tear-down: WEB_IDLE follows the WiFi state
    # change within about a second (stop() polls it once per second), and
    # "OradioAP stopped" itself lasts about two. A fixed delay is an assumption
    # about that timing; if the tear-down ever gets much slower, play this from
    # on_webservice_idle() instead.
    #
    # Played whatever state the Oradio is in, and silenced only by a stop press
    # in the meantime, for the same reasons as in on_wifi_connected().
    def _announce() -> None:
        if state_machine.state == "StateStop":
            oradio_log.debug("Stop pressed meanwhile: not announcing WiFi connect failure")
            return
        play_sound(SOUND_NO_WIFI)

    run_later(4, _announce)

def on_wifi_access_point():
    """
    Note that the Oradio is hosting its own access point.

    Logged and nothing else: the user is holding a phone looking for the
    network, and on_webservice_active() is what tells them it is there -- once
    the portal behind it can actually be reached. Saying it here as well would
    announce a network that is not serving anything yet.
    """
    oradio_log.info("Configured as access point acknowledged")

def on_wifi_not_connected():
    """
    Note that WiFi is down.

    Logged and nothing else, deliberately. A radio that loses the household
    network did not do anything the user asked for, and there is nothing they
    can do about it from here -- the same reason on_wifi_fail_connect() stays
    quiet unless they just picked a network themselves.

    Handled at all so handle_message() does not log an unhandled state on every
    WiFi change.
    """
    oradio_log.info("Wifi is NOT connected acknowledged")

# -------------------WEB---------------------------

def on_webservice_active():
    oradio_log.info("WebService active is acknowledged")
    if web_service_active.is_set(): # check already taken the actions
        return
    web_service_active.set()
    leds.control_blinking_led(LED_PLAY, WEBSERVICE_BLINK_CYCLE)
    play_sound(SOUND_AP_START)
    # Stop playback on web service entry: a webradio has no stream without
    # internet, and music from USB would play on while the user configures.
    # StateIdle stops a webradio and pauses USB music, so Play resumes it.
    if state_machine.state in PLAY_STATES or mpd_control.is_webradio():
        state_machine.transition("StateIdle")
        oradio_log.info("Stopped playback on Webservice entry")

def on_incident_power_error():
    """
    Stop for good after the supply stayed below the minimum.

    Nothing the Oradio can do raises the voltage, and every second it keeps
    drawing current is a second the SD card is at risk. Replacing the supply
    cuts the power anyway, so playing on until the user acts buys nothing.

    StateError rather than a dead-end loop: transition() refuses every request
    once that state is active, and _state_error() blinks the STOP LED at
    ERROR_BLINK_CYCLE. The process stays alive, so the LED keeps blinking and
    incidents keep reaching RMS.

    The start-up counterpart is the power_status check near the top of this
    module, which blinks the same LED at the same rate and plays the same sound
    but then sleeps rather than using StateError -- the state machine does not
    exist that early. Two mechanisms, one outcome; change one and check the
    other.
    """
    oradio_log.error("Supply voltage too low: stopping")
    play_sound(SOUND_POWER_ERROR)
    state_machine.transition("StateError")

def on_incident_recovered():
    """
    Start again from Idle after the incident service repaired something.

    The single handler for everything the incident service repairs. One and not
    one per subsystem, because they all leave the same problem behind -- the
    Oradio believing something that was true before the repair -- and because
    this is where an announcement like "the Oradio fixed a problem" would go if
    one is ever wanted.

    The case it was built for is mpd: restarting it takes the playback queue
    with it, so a state machine sitting in StatePresetN is describing music that
    is no longer playing -- the LED is on, the state says a preset, and mpd has
    nothing queued. Pressing that same preset again would replay it --
    _same_state_pressed_again() re-enters a state whose queue is empty, and
    starts a web radio preset over -- but nothing tells the user to do so.

    Idle and not StateStartUp, which is a claim about the Oradio's age rather
    than a set of LEDs: on_usb_absent() and on_usb_present() both skip their
    transition while the state is StateStartUp, so entering it mid-life would
    make them ignore events that are real.
    """
    oradio_log.info("Incident recovered: starting again from Idle")
    state_machine.transition("StateIdle", recovered=True)

def on_webservice_idle():
    oradio_log.info("WebService idle is acknowledged")
    if not web_service_active.is_set(): # check already taken the actions
        return
    web_service_active.clear()
    # The web interface blinked LED_PLAY; leave it lit only where the state's
    # own handler would have lit it, including a song started from the web.
    if state_machine.state in LED_PLAY_STATES:
        leds.turn_on_led(LED_PLAY)
    else:
        leds.turn_off_led(LED_PLAY)
    play_sound(SOUND_AP_STOP)

def on_webservice_playing_song():
    """
    Bring the state in line with a song the web interface started.

    web_server.play_song() has MPD play the song before this message arrives,
    so the music is already on. From StateStop and from StateIdle the state
    still says "not playing" -- and StateIdle is the usual one, because opening
    the web service sends a playing Oradio there. Moving to StatePlaySongWebIF
    makes the state, and with it LED_PLAY and the stop on the next web service
    entry, match what is heard. play() in its handler leaves a song that is
    already playing alone.

    In a play state the music was already on and the state already says so;
    other states (start-up, no USB, error) are left as they are.
    """
    if state_machine.state in ("StateStop", "StateIdle"):
        state_machine.transition("StatePlaySongWebIF")
    oradio_log.debug("WebService playing song acknowledged")

def _webservice_playlist_changed(preset: str) -> None:
    """
    Play the playlist the web interface just put on a preset, and say so.

    Args:
        preset: The preset that changed, e.g. "Preset1".

    reenter=True rather than a trip through StateIdle. Asking for the state the
    Oradio is already in means "next song", which is not what the user did --
    they picked something new for this button and want to hear it. Idle was the
    old way around that guard, and it made StateIdle mean two things: a state
    the Oradio rests in, and a way to force a re-entry.

    The preset's own handler announces which button this is -- "een", "twee",
    "drie" -- and this adds what changed about it two seconds later, once that
    has been heard. That is why this does not announce the preset itself and
    _webservice_webradio_changed() does: the two end up in different states, and
    only one of them has a handler that says which button it belongs to.

    The "new playlist" announcement is no longer scheduled here: _play_preset()
    makes it once play() has answered. Scheduling it here as well put it on top
    of "no music" for an empty playlist, both two seconds after the button
    number, and the two were heard at the same time.
    """
    state_machine.play_web_preset_change(preset)
    oradio_log.debug("WebService changed the playlist on %s", preset)


def _webservice_webradio_changed(preset: str) -> None:
    """
    Say which preset the web interface just put a web radio on.

    Args:
        preset: The preset that changed, e.g. "Preset1".

    Announced and then silent, where a changed playlist above starts playing.
    Not a stylistic difference: the web interface is only reachable while the
    Oradio hosts the access point, and hosting it means there is no route to the
    internet. The web radio that was just chosen cannot be played, so there is
    nothing to start -- and whatever was playing belongs to how this button used
    to be set, so leaving it running would answer a question nobody asked.

    StateIdle rather than stopping MPD from here: it is the state that means
    "nothing playing, waiting for the next thing", and _state_idle() already
    knows to stop a web radio and pause a playlist.

    Announced here rather than by a state handler, unlike a changed playlist:
    this ends in StateIdle, which belongs to no particular button. Going to
    StatePresetN instead would not work -- _play_preset() finds a web radio with
    no internet, which is exactly the situation, and the user would hear "no
    internet" after the button number instead of what they just set.

    The preset announcement was missing entirely, so a user setting web radios
    on several buttons heard the same "new web radio" three times with nothing
    saying which was which.
    """
    state_machine.transition("StateIdle")
    play_sound(PRESETS[preset][1])
    run_later(2, play_sound, SOUND_NEW_WEBRADIO)
    oradio_log.debug("WebService changed the web radio on %s", preset)


def on_webservice_pl1_changed():
    _webservice_playlist_changed("Preset1")

def on_webservice_pl2_changed():
    _webservice_playlist_changed("Preset2")

def on_webservice_pl3_changed():
    _webservice_playlist_changed("Preset3")

def on_web_pl1_webradio_changed():
    _webservice_webradio_changed("Preset1")

def on_web_pl2_webradio_changed():
    _webservice_webradio_changed("Preset2")

def on_web_pl3_webradio_changed():
    _webservice_webradio_changed("Preset3")

# ----------------- Touch buttons -----------------

# No lock here: transition() takes the state machine's own lock, which also
# covers the delayed-transition timers and preset retries. The module-level
# sm_lock that used to wrap these covered the buttons only.

def _go(state: str) -> bool:
    return state_machine.transition(state)

# --- Touch button policy wiring ---
def _on_play_pressed() -> None:
    _go("StatePlay")

def _on_stop_pressed() -> None:
    _go("StateStop")

def _on_preset1_pressed() -> None:
    _go("StatePreset1")

def _on_preset2_pressed() -> None:
    _go("StatePreset2")

def _on_preset3_pressed() -> None:
    _go("StatePreset3")

def _on_play_long_pressed() -> None:
    # Long-press Play starts the web service. Deliberately not under the state
    # machine lock: start() takes seconds, and holding the lock that long
    # would stall delayed transitions and state workers arming timers. It runs
    # on the command handler thread, so it is serialised with every other
    # button and message anyway.
    state_machine.start_webservice()

# --- end wiring ---

# 2)-----The Handler map, defining message content and the handler funtion---

HANDLERS = {
    VOLUME_SOURCE: {
        VOLUME_CHANGED: on_volume_changed,
    },
    USB_SOURCE: {
        USB_ABSENT: on_usb_absent,
        USB_PRESENT: on_usb_present,
    },
    WIFI_SOURCE: {
        WIFI_DISCONNECTED: on_wifi_not_connected,
        WIFI_CONNECTED: on_wifi_connected,
        WIFI_ACCESS_POINT: on_wifi_access_point,
        WIFI_CONNECT_FAILED: on_wifi_fail_connect,
    },
    INCIDENT_SOURCE: {
        INCIDENT_RECOVERED: on_incident_recovered,
        INCIDENT_POWER_ERROR: on_incident_power_error,
    },
    WEB_SOURCE: {
        WEB_IDLE: on_webservice_idle,
        WEB_ACTIVE: on_webservice_active,
        WEB_PLAYING_SONG: on_webservice_playing_song,
        WEB_PL1_PLAYLIST: on_webservice_pl1_changed,
        WEB_PL2_PLAYLIST: on_webservice_pl2_changed,
        WEB_PL3_PLAYLIST: on_webservice_pl3_changed,
        WEB_PL1_WEBRADIO: on_web_pl1_webradio_changed,
        WEB_PL2_WEBRADIO: on_web_pl2_webradio_changed,
        WEB_PL3_WEBRADIO: on_web_pl3_webradio_changed,
    },
    BUTTON_SOURCE: {
        BUTTON_SHORT_PRESS_PLAY: _on_play_pressed,
        BUTTON_SHORT_PRESS_STOP: _on_stop_pressed,
        BUTTON_SHORT_PRESS_PRESET1: _on_preset1_pressed,
        BUTTON_SHORT_PRESS_PRESET2: _on_preset2_pressed,
        BUTTON_SHORT_PRESS_PRESET3: _on_preset3_pressed,
        BUTTON_LONG_PRESS_PLAY: _on_play_long_pressed
    },

}

# Bound stale and repeated requests independently of the physical button path.
# E04 keeps both reads and retries on one existing service. The bridge
# queues a fresh completed NDEF read on the same command thread as the
# physical Play button. These bounds suppress stale requests and
# bursts while keeping a later deliberate presentation possible.
TOUCH_CONNECT_MAX_AGE = 5.0
TOUCH_CONNECT_RETRY_DELAY = 3.0
_last_touch_connect_start = -float('inf')


def _on_touch_connect(event):
    global _last_touch_connect_start
    # The NFC child has no portal state and may complete another read while
    # the portal is active. The live WebService state closes the gap before
    # its WEB_ACTIVE message is consumed. Skip duplicates without replaying
    # the long-press sound or restarting the AP.
    if (os.environ.get("ORADIO_TOUCH_CONNECT_ENABLED") != "1"
            or not usb_present.is_set()
            or state_machine.state in ("StateStartUp", "StateError")
            or web_service_active.is_set() or oradio_web_service.state == WEB_ACTIVE):
        return
    received = event.get('monotonic') if isinstance(event, dict) else None
    now = monotonic()
    if (not isinstance(received, (int, float))
            or not 0 <= now - received <= TOUCH_CONNECT_MAX_AGE
            or now - _last_touch_connect_start < TOUCH_CONNECT_RETRY_DELAY):
        return
    _last_touch_connect_start = now
    # WSC does not identify the reader's OS. Starting OradioAP after an
    # iPhone read is intentional for the scan-to-join QR flow. The observed
    # iPhone XR did not auto-join. Android can offer native WSC Wi-Fi setup.
    # The existing portal lifecycle, USB check and playback pause behavior
    # apply to both flows. Music-card events never enter this handler.
    oradio_log.info("Touch & Connect: starting OradioAP after an NFC Wi-Fi record read")
    state_machine.start_webservice()


def _on_wifi_setup_card():
    """Request the normal portal on behalf of a physical configuration card."""
    if (state_machine.state in ("StateStartUp", "StateError")
            or web_service_active.is_set() or oradio_web_service.state == WEB_ACTIVE):
        return
    oradio_log.info("Wi-Fi configuration card: starting OradioAP")
    state_machine.start_webservice()


def handle_message(message: CommandMessage) -> None:
    """
    Handle a received command message.

    Args:
        message: The CommandMessage to be processed.
    """
    if message.source == "NFC" and message.message == TOUCH_CONNECT_EVENT:
        _on_touch_connect(message.data)
        return
    if message.source == "NFC" and message.message == "CARD":
        if (usb_present.is_set() and _nfc_library_mount is not None
                and message.data.get("mount_id") == _nfc_library_mount
                and mpd_control.wait_for_library(0)):
            # Resolve the explicit action before consulting editable music mappings.
            # The configuration card also works with Android Touch & Connect off.
            if message.data.get("code") == WIFI_SETUP_CARD_CODE:
                _on_wifi_setup_card()
            else:
                handle_card_event(message.data, state_machine.play_music_card, oradio_log)
        return

    command_source = message.source
    state          = message.message

    handlers = HANDLERS.get(command_source)
    if handlers is None:
        oradio_log.warning("Unhandled message source: %s", message)
        return

    if handler := handlers.get(state):
        handler()
    else:
        oradio_log.warning(
            "Unhandled state '%s' for message source '%s'.", state, command_source
        )

# 3)----------- Process the messages---------

class OradioCommandHandler(MessageHandlerTemplate):
    """Dispatches every published CommandMessage straight to handle_message()."""

    def _handle_message(self, message: CommandMessage) -> None:
        handle_message(message)

# ------------------Start-up - instantiate and define other modules ---------------

# Everything below is down here because it has to be: state_machine needs the
# StateMachine class, oradio_command_handler needs OradioCommandHandler, and
# both are defined above.
#The subsystems that could sit with the others near the top -- the USB service,
# the incident handler -- stay with them instead, so the start-up order reads
# in one place rather than two.

# Instantiate and start the USB service monitoring USB present/absent
oradio_usb_service = USBService()
oradio_usb_service.start()
log_startup_step("usb service")

# No explicit sync of usb_present here: Commands.subscribe() below replays the
# last message from every source, so the USB service's own USB_PRESENT or
# USB_ABSENT reaches the handler as soon as it subscribes, and sets the event
# through the same path every later change takes.
#
# Reading the service directly as well gave two answers to one question --
# get_state() reporting the mount right now, the replay reporting what was last
# published -- with nothing deciding which wins when they differ.

# Subscribe to incidents bus so incidents published are mitigated
incident_handler = IncidentHandler()
log_startup_step("incident handler")

# Instantiate and start handling buttons
touch_buttons = TouchButtons()
log_startup_step("touch buttons")

# Instantiate the web service for managing the access point (starts only its
# message listener; the portal itself starts on a long press of Play)
oradio_web_service = WebService()
log_startup_step("web service")

# Instantiate the state machine
state_machine = StateMachine()

# inject the services into the Statemachine
state_machine.set_services(oradio_web_service)

# start the state_machine transition
state_machine.transition("StateStartUp")

# Warm the web stack now the Oradio is up and the tune is playing.
#
# WebService.start() runs on the command handler thread, and its first call
# imports uvicorn and FastAPI -- about six
# seconds cold. A long press would freeze every other button, knob and event
# for that long, at the worst possible moment: a user configuring wifi on a new
# device presses it within seconds of switching on.
#
# A plain thread, not a DeferredStarter: there is no dependency to wait for.
# Daemon, so it never holds up a shutdown, and started without delay because
# the window it protects is exactly the first half-minute.
threading.Thread(
    target=oradio_web_service.preload, daemon=True, name="web-stack-warmup"
).start()

# Subscribe to and dispatch all command messages (starts its own worker thread)
oradio_command_handler = OradioCommandHandler(Commands.subscribe())

def main() -> None:
    """
    Main loop for oradio_control.
    """
    oradio_log.debug("Oradio control main loop running")
    # Opt-in during the demo rollout. Only this child owns the PN7160.
    bridge = None
    # The installer uses the primary NFC switch on supported systems. The
    # separate 96 drop-in only opts that same child into combined discovery.
    # Starting E01/E02/E03 alongside it would contend for the one controller.
    if os.environ.get("ORADIO_NFC_ENABLED") == "1":
        bridge = NFCBridge(
            lambda event: Commands.publish(CommandMessage("NFC", event["event"], event)),
            oradio_log,
            ready=lambda: usb_present.is_set() and mpd_control.wait_for_library(0),
            touch_connect=os.environ.get("ORADIO_TOUCH_CONNECT_ENABLED") == "1",
            listen_first=os.environ.get("ORADIO_NFC_LISTEN_FIRST") == "1",
        )
        bridge.start()

    def terminate(_signum, _frame):
        raise SystemExit(0)

    signal.signal(signal.SIGTERM, terminate)
    try:
        while True:
            sleep(1)
    except KeyboardInterrupt:
        pass
    finally:
        if bridge is not None:
            bridge.stop()

if __name__ == "__main__":

    main()
