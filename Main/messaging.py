#!/usr/bin/env python3
"""

  ####   #####     ##    #####      #     ####
 #    #  #    #   #  #   #    #     #    #    #
 #    #  #    #  #    #  #    #     #    #    #
 #    #  #####   ######  #    #     #    #    #
 #    #  #   #   #    #  #    #     #    #    #
  ####   #    #  #    #  #####      #     ####

Created on May 28, 2026
@author:        Henk Stevens & Olaf Mastenbroek & Onno Janssen
@copyright:     Copyright, Oradio Stichting
@license:       GNU General Public License (GPL)
@organization:  Oradio Stichting
@version:       1
@email:         oradioinfo@stichtingoradio.nl
@status:        Development
@summary:
    Provides publish-subscribe messaging for inter-module communication.

    Messages are validated before publication and invalid messages are
    treated as fatal errors. The implementation supports communication
    between threads and, on Linux systems using the fork start method,
    between processes.
"""
import sys
import time
import uuid
import traceback
from enum import StrEnum
from queue import Full
from threading import Thread
from typing import Any
from datetime import datetime, UTC
from dataclasses import dataclass, field
from multiprocessing import Lock, Queue

##### Oradio modules ######################################
from singleton import singleton
from log_service import oradio_log
from utilities import ThreadTemplate, fatal_exit

##### GLOBAL constants ####################################
from constants import (
    BUTTON_SHORT_PRESS,
    BUTTON_LONG_PRESS,
    BUTTON_PLAY,
    BUTTON_STOP,
    BUTTON_PRESET1,
    BUTTON_PRESET2,
    BUTTON_PRESET3,
)

##### LOCAL constants #####################################
# Bound queue size to detect runaway producers early.
#
# What a full queue means depends on the topic (see PubSubManager.publish()):
# a full COMMAND queue is fatal -- the command handler serves every button,
# and one that stopped draining is a dead Oradio, which a restart repairs. A
# full INCIDENT queue is not: the incident handler blocks for seconds at a time
# by design (restarting services, waiting for MPD), and a burst of incidents
# arriving meanwhile is a reporting problem, not a reason to stop the music.
_MAX_QUEUE_SIZE = 1000

# A dropped incident is logged on the first drop for a queue and then once
# every this many, so a sustained overflow does not flood the log in turn.
_DROP_LOG_EVERY = 100

# Frames to drop when auto-capturing a call stack. Three of them sit between
# the caller and the capture: _capture_details() itself, the __post_init__ that
# calls it, and the dataclass-generated __init__ that calls that. Everything
# above those belongs to the code that actually created the incident message.
#
# This number counts frames, so any change to the call depth between
# IncidentMessage(...) and _capture_details() has to be counted here too. One
# too few and every stack ends in a bare 'File "<string>", in __init__' with no
# source line; one too many and the call site itself is cut off. Neither shows
# up until a traceback is actually needed.
_CAPTURE_FRAMES_TO_SKIP = 3

##### Messaging constants #################################

# Commands the incident service publishes on the COMMAND topic, for
# oradio_control. INCIDENT_RECOVERED tells it that a repair has happened and
# that whatever it believed before is now stale; INCIDENT_POWER_ERROR tells it
# to stop for good because the power supply cannot keep up.
INCIDENT_SOURCE    = "Incident message"
INCIDENT_RECOVERED = "Incident recovered, start again from a known state"
INCIDENT_POWER_ERROR = "Power supply cannot keep up, stop and stay stopped"

# Backlighting
BACKLIGHTING_SOURCE       = "Backlighting message"
BACKLIGHTING_START_FAILED = "Backlighting failed to start"
BACKLIGHTING_STOPPED      = "Backlighting stopped"

# Buttons
BUTTON_SOURCE              = "Button message"
BUTTON_SHORT_PRESS_PLAY    = BUTTON_SHORT_PRESS + BUTTON_PLAY
BUTTON_SHORT_PRESS_STOP    = BUTTON_SHORT_PRESS + BUTTON_STOP
BUTTON_SHORT_PRESS_PRESET1 = BUTTON_SHORT_PRESS + BUTTON_PRESET1
BUTTON_SHORT_PRESS_PRESET2 = BUTTON_SHORT_PRESS + BUTTON_PRESET2
BUTTON_SHORT_PRESS_PRESET3 = BUTTON_SHORT_PRESS + BUTTON_PRESET3
BUTTON_LONG_PRESS_PLAY     = BUTTON_LONG_PRESS + BUTTON_PLAY

# GPIO
GPIO_SOURCE         = "GPIO message"
GPIO_PINS_FAILED    = "GPIO failed to initialise and configure all GPIO pins"
GPIO_BUTTONS_FAILED = "GPIO failed to enable GPIO edge detection on all button pins"

# I2C
I2C_SOURCE       = "I2C message"
I2C_BUS_FAILED   = "I2C bus error"
I2C_READ_FAILED  = "I2C read failed"
I2C_WRITE_FAILED = "I2C write failed"

# LED
LED_SOURCE             = "LED message"
LED_BLINK_START_FAILED = "LED blinking failed to start"
LED_BLINK_STOP_FAILED  = "LED blinking failed to stop"

# Logging
LOG_SOURCE          = "Logging message"
LOG_START_FAILED    = "Log health monitor failed to start"
LOG_QUEUE_OVERFLOW  = "Log queue full; records dropped"
LOG_QUEUE_RECOVERED = "Log queue drained; accepting records again"
LOG_LISTENER_DEAD   = "Log queue listener thread not running; log queue will not drain"
LOG_STOPPED         = "Log health monitor stopped"

# MPD
MPD_SOURCE         = "MPD message"
MPD_CONNECT_FAILED = "MPD failed to connect"
MPD_EXECUTE_FAILED = "MPD failed to execute"
MPD_MONITOR_FAILED = "MPD monitor incident"

# Remote Monitoring
RMS_SOURCE       = "RMS message"
RMS_START_FAILED = "RMS failed to start"
RMS_POST_FAILED  = "RMS failed to post message"

# Power supply
POWER_SOURCE = "Power Supply message"
POWER_ERROR  = "Unsupported power supply"

# System sounds
SOUND_SOURCE          = "System sound message"
SOUND_MISSING_DIR     = "System sounds directory missing"
SOUND_PLAYBACK_FAILED = "System sound playback incident"
SOUND_MISSING_FILE    = "System sound file missing"

# Throttling
THROTTLING_SOURCE       = "RPi throttling message"
THROTTLING_START_FAILED = "RPi throttling monitor failed to start"
THROTTLING_THROTTLED    = "RPi throttled"
POWER_UNDERVOLTAGE      = "Supply voltage sustained below the minimum"
THROTTLING_STOPPED      = "RPi throttling monitor stopped"

# USB
USB_SOURCE               = "USB message"
USB_ABSENT               = "USB drive absent"
USB_PRESENT              = "USB drive present"
USB_FILE_FAILED          = "USB file import failed"
USB_WIFI_DEFERRED_FAILED = "USB wifi credentials not applied: NetworkManager never came up"
USB_START_FAILED         = "USB service failed to start"
USB_STOPPED              = "USB service stopped"
USB_EVENT_FAILED         = "USB insert or remove event could not be handled"
# Errors on the stick itself, raised by usb_monitor.py (issue #582, R4):
# one incident per kind per boot, repeats only counted in usb.log
USB_STICK_FS_ERROR       = "USB stick filesystem error"
USB_STICK_IO_ERROR       = "USB stick read or write error"
USB_STICK_READ_ONLY      = "USB stick switched to read-only by the kernel"
USB_STICK_RESET          = "USB device reset"
USB_STICK_MPD_ERROR      = "USB stick file could not be played: MPD could not open or decode it"
USB_MONITOR_START_FAILED = "USB monitor failed to start"
USB_MONITOR_STOPPED      = "USB monitor stopped"

# Volume
VOLUME_SOURCE       = "Volume message"
VOLUME_CHANGED      = "Volume changed"
VOLUME_START_FAILED = "Volume control failed to start"
VOLUME_SET_FAILED   = "Volume change failed"
VOLUME_STOPPED      = "Volume control stopped"

# Web interface
WEB_SOURCE        = "Web message"
WEB_IDLE          = "Web service is idle"
WEB_ACTIVE        = "Web service is running"
WEB_PL1_PLAYLIST  = "PL1 changed to playlist"
WEB_PL2_PLAYLIST  = "PL2 changed to playlist"
WEB_PL3_PLAYLIST  = "PL3 changed to playlist"
WEB_PL1_WEBRADIO  = "PL1 changed to webradio"
WEB_PL2_WEBRADIO  = "PL2 changed to webradio"
WEB_PL3_WEBRADIO  = "PL3 changed to webradio"
WEB_PLAYING_SONG  = "Web server plays a song"
WEB_SERVER_FAILED = "Web service failed to start"
WEB_START_FAILED  = "Web server failed to start"
WEB_STOP_FAILED   = "Web server failed to stop"

# wifi
WIFI_SOURCE            = "Wifi message"
WIFI_CONNECTED         = "Wifi connected"
WIFI_DISCONNECTED      = "Wifi disconnected"
WIFI_ACCESS_POINT      = "Wifi configured as access point"
WIFI_DBUS_FAILED       = "D-Bus event handler failed"
WIFI_NMCLI_FAILED      = "NetworkManager wrapper failed"
WIFI_CONNECT_FAILED    = "Wifi failed to connect"
WIFI_DISCONNECT_FAILED = "Wifi failed to disconnect"
WIFI_AP_FAILED         = "Wifi access point did not come up"

##### Incident detail capture #############################
# Incidents whose details are suppressed: (source, message) pairs for which a
# stack says nothing the message does not already say.
#
# Decided here rather than at the call sites. IncidentMessage takes an explicit
# details="" and always will, but a convention every new caller has to know is
# a convention that gets forgotten -- and the cost of forgetting is a stack
# posted to the remote monitoring service for a routine event, on every
# occurrence.
#
# The bar is: would a maintainer reading this incident ever ask "where did that
# come from?". For a queue that overflowed and recovered, or a board that got
# hot, the answer is no -- the message is the whole story, and the location is
# always the same monitor anyway. For anything reporting that an operation
# failed, the answer is yes: keep the stack.
#
# RMS_POST_FAILED is here for a second reason as well. It is raised from one
# place in the sender and never posted to RMS at all, so its stack is both
# constant and unreadable by anyone but a developer with the source at hand.
DETAILS_NOT_CAPTURED = frozenset({
    (LOG_SOURCE,        LOG_QUEUE_OVERFLOW),
    (LOG_SOURCE,        LOG_QUEUE_RECOVERED),
    (THROTTLING_SOURCE, THROTTLING_THROTTLED),
    (RMS_SOURCE,        RMS_POST_FAILED),
})

##### Helpers #############################################

def _capture_details() -> str:
    """
    Return diagnostic context describing where an incident was raised.

    If an exception is currently being handled, the formatted exception
    traceback is returned, since that is the most informative context.
    Otherwise the call stack leading to the message creation is returned,
    with the capture machinery's own frames removed.

    The result is always a plain string. Traceback and frame objects cannot
    be pickled, so the context must be formatted at creation time for the
    message to survive the multiprocessing queue.

    Returns:
        Formatted traceback or call stack, without a trailing newline.
    """
    # exc_info()[0] is only set while an exception is being handled, which
    # in Python 3 means inside an except/finally block. Outside one it is
    # None, so this reliably picks the right kind of context.
    if sys.exc_info()[0] is not None:
        return traceback.format_exc().rstrip()

    stack = traceback.extract_stack()[:-_CAPTURE_FRAMES_TO_SKIP]
    return "".join(traceback.format_list(stack)).rstrip()

class Topic(StrEnum):
    """
    Enumeration of supported pub-sub topics.

    A StrEnum, so members behave like ordinary strings, making them convenient
    for logging, JSON serialization, and dictionary keys.
    """
    COMMAND  = "COMMAND"
    INCIDENT = "INCIDENT"

@dataclass(frozen=True) # Immutable after creation
class CommandMessage:
    """
    Message sent through the command queue.

    Attributes:
        source:  Name of the process, service, or component sending the message.
        message: Command payload or instruction string.
        data:    Optional arbitrary payload attached to the command.
    """
    source: str
    message: str
    data: Any = None

    def is_valid(self) -> bool:
        """
        Return whether the message contains valid source and message strings.

        Optional payload data is not validated.
        """
        return (
            isinstance(self.source, str)
            and isinstance(self.message, str)
            and bool(self.source.strip())
            and bool(self.message.strip())
        )

@dataclass(frozen=True) # Immutable after creation
class IncidentMessage:
    """
    Message sent through the incident queue.

    The moment and the details are captured automatically at construction,
    which is the moment the incident is reported, so
    IncidentMessage(SOURCE, MESSAGE) creates a complete message.

    Attributes:
        source:    Name of the process, service, or component sending the message.
        message:   Incident description or diagnostic information.
        details:   Formatted exception traceback when the message is created
                   inside an except block, otherwise the call stack leading
                   to its creation. Pass an explicit string to supply your own
                   context, or "" to suppress it for this one message.
                   Suppressed for good by listing the (source, message) pair
                   in DETAILS_NOT_CAPTURED above.
        monotonic: time.monotonic() at which the message was created. Defaults
                   to the current time. The wall-clock time is derived from it,
                   see the timestamp property.
    """
    source: str
    message: str

    # None means "decide in __post_init__". A caller can still pass a string
    # to supply its own context, or "" to suppress the capture outright.
    #
    # compare=False on this and monotonic: two incidents are the same incident
    # when their source and message match. The moment and the stack describe
    # an occurrence, not an identity. Were they part of __eq__ and __hash__, no
    # two incidents could ever be equal, and anything that deduplicates or
    # counts repeats would treat every recurrence as a new fault.
    details: str | None = field(default=None, compare=False)

    # When the incident happened, on the monotonic clock. The Pi has no RTC:
    # until NTP sets it, the wall clock shows the time the Oradio was last on,
    # and NTP then steps it by however long it was off. The monotonic clock
    # does not jump, so an incident stores only this and derives its
    # wall-clock time when asked (see timestamp), which is right as soon as
    # the clock is, also for an incident raised before the step. It is
    # system-wide on Linux, so this holds for an incident raised in a forked
    # child process and read in another. Declared last: it is filled in by its
    # default, not passed by position.
    monotonic: float = field(default_factory=time.monotonic, compare=False)

    def __post_init__(self) -> None:
        """
        Fill in details when the caller left them to us.

        Capturing here rather than from a field(default_factory=...) is what
        makes the DETAILS_NOT_CAPTURED lookup possible at all: a default
        factory is called with no arguments and cannot see the source and
        message of the message being built.

        object.__setattr__ because the dataclass is frozen; this is the
        documented way to assign in __post_init__ on a frozen dataclass.

        NOTE: this method is one of the frames _CAPTURE_FRAMES_TO_SKIP
        counts. Check that constant before changing the call depth between
        here and _capture_details().
        """
        if self.details is not None:
            return

        suppressed = (self.source, self.message) in DETAILS_NOT_CAPTURED
        object.__setattr__(self, "details", "" if suppressed else _capture_details())

    @property
    def timestamp(self) -> float:
        """
        Return when the incident happened, in Unix epoch seconds (UTC).

        Derived from monotonic and the wall clock as it is now: how long ago
        it happened, subtracted from the current time. So it is as right as
        the clock is at the moment it is read. Read before NTP has set the
        clock it is off by as much as the clock is -- the same as the time a
        log line written then carries -- and read after, it is right, even
        for an incident raised before. Reading it on both sides of a clock
        step therefore gives two different values.
        """
        return time.time() - (time.monotonic() - self.monotonic)

    @property
    def occurred(self) -> str:
        """
        Return the creation time as an ISO 8601 UTC string, to the second.

        Use datetime.fromtimestamp(msg.timestamp).astimezone() instead if a
        local-time rendering is needed.
        """
        return datetime.fromtimestamp(self.timestamp, tz=UTC).isoformat(timespec="seconds")

    def report(self) -> str:
        """
        Return the full multi-line incident report, details included.

        Use this where the diagnostic context matters, such as a log entry
        for a failure or a payload posted to remote monitoring.
        """
        return f"{self}\n{self.details}" if self.details else str(self)

    def __str__(self) -> str:
        """
        Return a compact single-line summary.

        The details field is deliberately excluded so that log lines and
        queue diagnostics stay readable; call report() for the full text.
        A dataclass only generates __repr__, so defining __str__ here does
        not conflict with the generated code, and repr() still shows every
        field for fatal-error logging. That includes monotonic, not
        timestamp, which is a property; the log line it is written in
        carries the wall-clock time.
        """
        return f"[{self.occurred}] {self.source}: {self.message}"

    def is_valid(self) -> bool:
        """
        Return whether the message contains valid source and message strings,
        a plausible monotonic time, and details as a string.
        """
        return (
            isinstance(self.source, str)
            and isinstance(self.message, str)
            and bool(self.source.strip())
            and bool(self.message.strip())
            # bool is a subclass of int, so exclude it explicitly:
            # True would otherwise pass as 1 second after boot.
            and isinstance(self.monotonic, (int, float))
            and not isinstance(self.monotonic, bool)
            # Nothing can have happened before boot
            and self.monotonic > 0
            and isinstance(self.details, str)
        )

##### Pub-Sub Infrastructure ##############################

@singleton
class PubSubManager:
    """
    Singleton responsible for managing subscriptions and message
    delivery for all pub-sub topics.

    Maintains subscriber queues and provides thread-safe subscribe,
    unsubscribe, and publish operations. The implementation uses
    multiprocessing primitives to support communication between
    threads and Linux forked child processes.
    """
    def __init__(self) -> None:
        """
        Initialise subscriber registries and message caches.
        """
        # Each subscriber entry is a (queue, source_filter) pair.
        # source_filter is a frozenset of allowed source names, or None to
        # receive messages from all sources.
        # Built from the Topic enum so adding a new topic member
        # automatically gets registries here too.
        self._subscribers: dict[Topic, list[tuple[Queue, frozenset[str] | None]]] = {
            topic: [] for topic in Topic
        }

        # Cache of the most recent message per source, per topic.
        # New subscribers receive all cached messages on subscribe so they
        # immediately have a consistent view of the last known state.
        self._last_messages: dict[Topic, dict[str, CommandMessage | IncidentMessage]] = {
            topic: {} for topic in Topic
        }

        # multiprocessing.Lock (not threading.Lock) is required here: this
        # lock must also be held safely across forked child processes, not
        # just across threads within one process.
        self._lock = Lock()

        # Incidents dropped per subscriber queue (keyed by id(queue)) because
        # that queue was full. Guarded by _lock; see _put_incident().
        self._dropped: dict[int, int] = {}

    def subscribe(self, topic: Topic, sources: tuple[str, ...] | None = None) -> Queue:
        """
        Register a new subscriber for a topic, optionally filtering messages by source.

        New subscribers receive the most recent cached message from each
        source so they immediately observe the current state.

        Args:
            topic: Topic to subscribe to.
            sources: Optional source filter.

        Returns:
            Subscriber queue.
        """
        if topic not in self._subscribers:
            fatal_exit(f"Unknown topic: {topic!r}")

        if sources is not None:
            if not isinstance(sources, tuple) or not all(isinstance(s, str) for s in sources):
                fatal_exit(f"sources must be a tuple of strings or None, got: {sources!r}")
            if not sources:
                fatal_exit("sources must not be empty; pass None to receive all messages")

        # Convert to frozenset once for O(1) membership tests at publish time.
        source_filter: frozenset[str] | None = frozenset(sources) if sources is not None else None

        with self._lock:
            queue: Queue = Queue(_MAX_QUEUE_SIZE)
            self._subscribers[topic].append((queue, source_filter))

            # Replay happens inside the lock so a concurrent publish cannot
            # slip between the cache replay and the queue registration,
            # which would cause the new subscriber to miss a message.
            # Apply the source filter here too so the queue is not pre-filled
            # with messages that would be filtered out at publish time anyway.
            for cached_message in self._last_messages[topic].values():
                if source_filter is not None and cached_message.source not in source_filter:
                    continue
                # safe_put calls fatal_exit on queue failure with the lock
                # still held. Its exit hooks run first (up to
                # FATAL_EXIT_HOOK_BUDGET), so a publish meanwhile -- the RMS
                # sender's RMS_POST_FAILED among them -- stalls until os._exit.
                safe_put(queue, cached_message)

        return queue

    def unsubscribe(self, topic: Topic, queue: Queue) -> None:
        """
        Remove a subscriber queue from a topic.

        If queue is not registered for topic, a warning is logged and the
        call is a no-op, making repeated unsubscribe calls safe.

        Args:
            topic: The topic the subscriber was registered on.
            queue: The Queue returned by the matching subscribe() call.
        """
        if topic not in self._subscribers:
            fatal_exit(f"Unknown topic: {topic!r}")

        with self._lock:
            # Identity comparison (is), not equality: we want the exact Queue
            # object returned by subscribe(), not one that merely compares
            # equal to it. Do not change this to '=='.
            entry = next((e for e in self._subscribers[topic] if e[0] is queue), None)
            if entry is None:
                oradio_log.warning("unsubscribe called for a queue not registered on topic %r — ignored", topic)
                return

            self._subscribers[topic].remove(entry)
            self._dropped.pop(id(queue), None)

        oradio_log.debug("Unsubscribed from topic %r", topic)

    def publish(self, topic: Topic, message: CommandMessage | IncidentMessage) -> None:
        """
        Publish a validated message to all subscribers.

        The latest message per source is cached so new subscribers
        receive current state immediately after subscribing.

        Args:
            topic: Destination topic.
            message: Message to publish.
        """
        if topic not in self._subscribers:
            fatal_exit(f"Unknown topic: {topic!r}")

        with self._lock:
            # Update the cache inside the lock so it stays consistent with
            # what has been delivered to subscribers.
            self._last_messages[topic][message.source] = message

            for queue, source_filter in self._subscribers[topic]:
                # Apply the source filter before touching the queue so
                # filtered-out messages never consume queue space.
                if source_filter is not None and message.source not in source_filter:
                    continue
                if topic is Topic.INCIDENT and isinstance(message, IncidentMessage):
                    self._put_incident(queue, message)
                else:
                    # safe_put calls fatal_exit on queue failure with the lock
                    # still held. Its exit hooks run first (up to
                    # FATAL_EXIT_HOOK_BUDGET), so a publish meanwhile -- the RMS
                    # sender's RMS_POST_FAILED among them -- stalls until os._exit.
                    safe_put(queue, message)

    def _put_incident(self, queue: Queue, message: IncidentMessage) -> None:
        """
        Deliver an incident, dropping it if this subscriber's queue is full.

        Must be called with _lock held.

        The newest incident is the one dropped: what is already queued is
        older and will still be handled, and the cache in _last_messages keeps
        the latest one per source regardless. Every other queue failure is as
        fatal as for commands -- a broken queue is not a slow consumer.

        Logging here is safe under _lock: log_service never publishes on the
        bus, so it cannot re-enter publish().
        """
        try:
            queue.put_nowait(message)
        except Full:
            count = self._dropped.get(id(queue), 0) + 1
            self._dropped[id(queue)] = count
            if count == 1 or count % _DROP_LOG_EVERY == 0:
                oradio_log.error(
                    "Incident queue full: dropped %d incident(s) so far, latest: %s",
                    count, message,
                )
            return
        except (OSError, EOFError, ValueError, AssertionError):
            # Not a slow consumer: hand it to safe_put, which reports it and exits.
            safe_put(queue, message)
            return

        dropped = self._dropped.pop(id(queue), 0)
        if dropped:
            oradio_log.warning("Incident queue draining again after %d dropped incident(s)", dropped)

# Global PubSub manager (singleton — only one instance per process).
_pubsub = PubSubManager()

##### Public API ##########################################

class Commands:
    """
    Static namespace for COMMAND topic operations.
    """

    @staticmethod
    def subscribe(sources: tuple[str, ...] | None = None) -> Queue:
        """
        Subscribe to command messages.

        Args:
            sources: Optional source filter.

        Returns:
            Subscriber queue.
        """
        return _pubsub.subscribe(Topic.COMMAND, sources)

    @staticmethod
    def unsubscribe(queue: Queue) -> None:
        """
        Remove a queue from the COMMAND topic.

        Safe to call more than once for the same queue; repeated calls are
        logged as warnings and ignored.

        Args:
            queue: The Queue returned by the matching Commands.subscribe() call.
        """
        _pubsub.unsubscribe(Topic.COMMAND, queue)

    @staticmethod
    def publish(message: CommandMessage) -> None:
        """
        Validate and publish a command message.

        Invalid messages are treated as fatal errors.

        Args:
            message: Message to publish.
        """
        if not isinstance(message, CommandMessage):
            fatal_exit(f"Wrong message type for Commands.publish: {message!r}", stacklevel=5)

        if not message.is_valid():
            fatal_exit(f"Invalid CommandMessage rejected: {message!r}", stacklevel=5)

        _pubsub.publish(Topic.COMMAND, message)

class Incidents:
    """
    Static namespace for INCIDENT topic operations.
    """

    @staticmethod
    def subscribe(sources: tuple[str, ...] | None = None) -> Queue:
        """
        Subscribe to incident messages.

        Args:
            sources: Optional source filter.

        Returns:
            Subscriber queue.
        """
        return _pubsub.subscribe(Topic.INCIDENT, sources)

    @staticmethod
    def unsubscribe(queue: Queue) -> None:
        """
        Remove a queue from the INCIDENT topic.

        Safe to call more than once for the same queue; repeated calls are
        logged as warnings and ignored.

        Args:
            queue: The Queue returned by the matching Incidents.subscribe() call.
        """
        _pubsub.unsubscribe(Topic.INCIDENT, queue)

    @staticmethod
    def publish(message: IncidentMessage) -> None:
        """
        Validate and publish an incident message.

        Invalid messages are treated as fatal errors.

        Args:
            message: Message to publish.
        """
        if not isinstance(message, IncidentMessage):
            fatal_exit(f"Wrong message type for Incidents.publish: {message!r}", stacklevel=5)

        if not message.is_valid():
            fatal_exit(f"Invalid IncidentMessage rejected: {message!r}", stacklevel=5)

        _pubsub.publish(Topic.INCIDENT, message)

def safe_get(queue: Queue) -> Any:
    """
    Return the next message from a queue.

    The concrete type of the returned object depends on the queue's producer:
    messaging bus queues deliver CommandMessage or IncidentMessage instances;
    other queues (e.g. the WebService request queue) may deliver plain dicts
    or stop-sentinel strings.

    Terminates the process if the queue becomes unusable.

    Args:
        queue: Queue to read from.

    Returns:
        The next object retrieved from the queue.
    """
    if not hasattr(queue, "get"):
        fatal_exit(f"Object has no get() method: {type(queue).__name__!r}")

    try:
        return queue.get()

    except (OSError, EOFError, BrokenPipeError) as ex_err:
        # Queue is closed, corrupted, or the underlying pipe is gone.
        fatal_exit("Queue is closed/broken — failed to get message", exc=ex_err)

    except AssertionError as ex_err:
        # Rare internal multiprocessing queue failure.
        fatal_exit("Queue internal error on get", exc=ex_err)

def safe_put(queue: Queue, message: object) -> None:
    """
    Safely put a message into a queue.

    Terminates the process if the queue cannot be written to.

    Args:
        queue:   The queue to put the message into.
        message: The object to put.
    """
    try:
        queue.put_nowait(message)

    except Full:
        # A full queue indicates a runaway producer or stalled consumer —
        # treat it as a critical infrastructure failure.
        fatal_exit(f"Queue overflow while publishing message: {message}")

    except (OSError, EOFError, ValueError) as ex_err:
        # Queue is closed, corrupted, or the underlying pipe is gone.
        fatal_exit(f"Queue is closed/broken - failed to put message: {message}", exc=ex_err)

    except AssertionError as ex_err:
        # Rare internal multiprocessing queue failure.
        fatal_exit(f"Queue internal error on put message: {message}", exc=ex_err)

##### Template ############################################

class MessageHandlerTemplate(ThreadTemplate):
    """
    Base class for background message handlers.

    Provides a framework for processing queue messages in a background thread.
    Subclasses must implement the _handle_message method to define how individual
    messages are processed.

    Built on ThreadTemplate with interval=0: do_work() performs one blocking
    get + dispatch per call, and ThreadTemplate's stop_event.wait(0) between
    calls returns immediately, so there's no added latency between finishing
    one message and calling safe_get() for the next.
    Because safe_get() blocks indefinitely, stop() must set the stop event itself
    (rather than relying on safe_stop() to do it after the fact) so that once the
    sentinel unblocks the pending get(), the worker's loop condition is already
    false and it exits on the next check instead of blocking on get() again.
    """

    # Restart itself if it crashes; see ThreadTemplate.restart_on_crash.
    # A dead handler means the Oradio stops reacting to anything at all. Holds nothing per run.
    restart_on_crash = True
    def __init__(self, queue: Queue) -> None:
        """
        Initialize the message handler and start the worker thread.

        Terminates the process if the thread fails to start (or crashes
        during setup, though the default setup() here never does).

        Args:
            queue: The queue to handle messages from.
        """
        self._queue = queue
        # Guards stop()'s check-and-set of _stop_event; the sentinel put and
        # safe_stop() run after it is released
        self._lock = Lock()
        self._stop_sentinel = f"STOP_{uuid.uuid4().hex}"    # Unique per instance

        # interval=0: do_work() itself blocks on safe_get(), so there's no
        # extra polling delay to add between iterations.
        super().__init__(interval=0, name=self.__class__.__name__)

        if not self.safe_start():
            fatal_exit("Failed to start message handler thread")
        if self.crashed:
            fatal_exit("Message handler thread crashed during startup", exc=self.exception)
        oradio_log.debug("Message handler thread started")

    def stop(self) -> None:
        """
        Stop the message handler gracefully.

        Sends the instance's unique stop sentinel via safe_put to unblock the
        worker thread, then waits for the thread to terminate using
        ThreadTemplate's default safe_stop() timeout. If the thread does not
        stop within that time, an error is logged (by safe_stop() itself).

        Note:
            This method is idempotent. Calling it multiple times has no additional effect.
            The stop sentinel is unique per instance, so multiple handlers on the same
            queue will not interfere with each other.
        """
        with self._lock:
            if self.stopping:
                return
            # Set the stop flag before waking the worker, so that once the
            # sentinel unblocks its pending safe_get(), the loop condition
            # is already false and it exits immediately rather than calling
            # do_work() (and blocking on get()) again.
            self._stop_event.set()

        # Wake the worker thread out of its blocking safe_get().
        safe_put(self._queue, self._stop_sentinel)

        # Uses safe_stop()'s own default timeout; it already logs an
        # error on timeout, so no extra logging is needed here.
        self.safe_stop()

    def do_work(self) -> None:
        """
        Retrieve and dispatch a single message.

        Exits early without dispatching if the message is this instance's
        stop sentinel. The equality check below (rather than identity) is
        intentional: messages arriving from other processes are reconstructed
        objects, not the original instances, so only value equality can match
        the sentinel string across process boundaries. Dataclass and other
        non-string messages safely compare unequal to the sentinel string
        rather than raising.

        Exceptions raised by _handle_message are caught and logged, but do
        not stop the handler.
        """
        message = safe_get(self._queue)

        if message == self._stop_sentinel:
            return

        try:
            self._handle_message(message)
        # We don't know what code is executed, thus not what exceptions are possible
        except Exception as ex_err:     # pylint: disable=broad-exception-caught
            oradio_log.error(
                "Error handling message in %s: %r (%s)",
                self.__class__.__name__, message, ex_err,
                exc_info=True,
            )

    def _handle_message(self, message) -> None:
        """
        Handle a single message from the queue.

        Must be implemented by subclasses to define custom message processing logic.

        Args:
            message: The message received from the queue.
        """
        raise NotImplementedError(f"{self.__class__.__name__} must implement _handle_message()")

##### Debug ###############################################

class DebugMessageHandler(MessageHandlerTemplate):
    """
    Message handler used for debugging and testing that logs every received message.

    This implementation is intended for debugging purposes and optionally
    includes an index to distinguish multiple handlers subscribed to the
    same topic.
    """
    def __init__(self, queue: Queue, index: int | None = None) -> None:
        """
        Initialize the debug message handler.

        Args:
            queue: The subscription queue.
            index: Optional identifier to distinguish multiple
                   handlers subscribed to the same topic.
        """
        # Optional identifier for distinguishing multiple handlers
        self._index = index

        # Initialize base class (starts worker thread; the caller has already subscribed)
        super().__init__(queue)

    def _handle_message(self, message) -> None:
        """
        Handle an incoming message from the queue by logging it.

        Args:
            message: The received message from the queue.
        """
        tag = "" if self._index is None else f"[{self._index}]"
        # Incident messages carry a timestamp and diagnostic context; show the
        # full report here so the captured stack is visible while debugging.
        # Everything else keeps its default single-line rendering.
        body = message.report() if isinstance(message, IncidentMessage) else message
        oradio_log.debug("DebugMessageHandler%s received: %s", tag, body)

    def get_queue(self) -> Queue:
        """
        Return the underlying subscription queue.

        Returns:
            The Queue associated with this handler.
        """
        return self._queue

##### Stand-alone entry point #############################

if __name__ == '__main__':

    # Imports only relevant when stand-alone
    from constants import RED, YELLOW, GREEN, NC    # pylint: disable=ungrouped-imports
    from utilities import input_prompt              # pylint: disable=ungrouped-imports
    from multiprocessing import Process             # pylint: disable=ungrouped-imports

    # Most modules use similar code in stand-alone
    # pylint: disable=duplicate-code

    # Pylint PEP8 ignoring limit of max 12 branches is ok for test menu
    def interactive_menu() -> None:     # pylint: disable=too-many-branches,too-many-statements
        """
        Run an interactive self-test menu for the messaging module.

        Allows subscribing and unsubscribing multiple handlers, publishing
        command and incident messages from both threads and the main process, and
        deliberately triggering the invalid-message fatal-exit path.

        DebugMessageHandler objects are stored in command_handlers / incident_handlers,
        keyed by handler index, so individual handlers can be targeted by the
        unsubscribe options (12 and 13).

        Note: options 8 and 9 publish from a forked child process. On Linux
        (fork start method) these messages are received by the parent's
        subscribers. On Windows and macOS (spawn start method) they are not.
        """

        input_selection = (
            "Select a function, input the number:\n"
            " 0-Quit\n"
            " 1-Subscribe n COMMAND message handlers\n"
            " 2-Subscribe n INCIDENT message handlers\n"
            " 3-Publish COMMAND message\n"
            " 4-Publish INCIDENT message\n"
            " 5-Publish COMMAND message with extra data\n"
            " 6-Publish COMMAND message from THREAD\n"
            " 7-Publish INCIDENT message from THREAD\n"
            " 8-Publish COMMAND message from PROCESS\n"
            " 9-Publish INCIDENT message from PROCESS\n"
            "10-Publish invalid COMMAND message (exits python application)\n"
            "11-Publish invalid INCIDENT message (exits python application)\n"
            "12-Unsubscribe a COMMAND handler by index\n"
            "13-Unsubscribe an INCIDENT handler by index\n"
            "select: "
        )

        cmd_index = 1   # Next index to assign to a new COMMAND handler
        err_index = 1   # Next index to assign to a new INCIDENT handler

        # Handlers indexed by index so specific subscriptions
        # can be targeted by unsubscribe options (12 and 13).
        command_handlers: dict[int, DebugMessageHandler] = {}
        incident_handlers: dict[int, DebugMessageHandler] = {}

        while True:
            test_choice = input_prompt(input_selection, int, -1)
            match test_choice:
                case 0:
                    break
                case 1:
                    n = int(input("Enter number of COMMAND handlers to subscribe [1]: ").strip() or "1")
                    for _ in range(n):
                        print(f"Subscribe COMMAND handler {cmd_index}...")
                        command_handlers[cmd_index] = DebugMessageHandler(Commands.subscribe(), cmd_index)
                        cmd_index += 1
                case 2:
                    n = int(input("Enter number of INCIDENT handlers to subscribe [1]: ").strip() or "1")
                    for _ in range(n):
                        print(f"Subscribe INCIDENT handler {err_index}...")
                        incident_handlers[err_index] = DebugMessageHandler(Incidents.subscribe(), err_index)
                        err_index += 1
                case 3:
                    if not command_handlers:
                        print(f"{YELLOW}No subscribed COMMAND handlers{NC}")
                    print("Publishing COMMAND message...")
                    Commands.publish(CommandMessage("worker", "command message"))
                    print(f"{GREEN}Success publishing COMMAND message{NC}\n")
                case 4:
                    if not incident_handlers:
                        print(f"{YELLOW}No subscribed INCIDENT handlers{NC}")
                    print("Publishing INCIDENT message...")
                    Incidents.publish(IncidentMessage("worker", "incident message"))
                    print(f"{GREEN}Success publishing INCIDENT message{NC}\n")
                case 5:
                    if not command_handlers:
                        print(f"{YELLOW}No subscribed COMMAND handlers{NC}")
                    print("Publishing COMMAND message with extra data...")
                    Commands.publish(CommandMessage("worker", "command message", "extra data"))
                    print(f"{GREEN}Success publishing COMMAND message with extra data{NC}\n")
                case 6:
                    if not command_handlers:
                        print(f"{YELLOW}No subscribed COMMAND handlers{NC}")
                    print("\nPublish COMMAND messages from THREAD...")
                    Thread(
                        target=Commands.publish,
                        args=(CommandMessage("worker", "command message from thread"),),
                        name="test-publish-command",
                        daemon=True,
                    ).start()
                    print(f"{GREEN}Success publishing COMMAND message from THREAD{NC}\n")
                case 7:
                    if not incident_handlers:
                        print(f"{YELLOW}No subscribed INCIDENT handlers{NC}")
                    print("\nPublish INCIDENT messages from THREAD...")
                    Thread(
                        target=Incidents.publish,
                        args=(IncidentMessage("worker", "incident message from thread"),),
                        name="test-publish-incident",
                        daemon=True,
                    ).start()
                    print(f"{GREEN}Success publishing INCIDENT message from THREAD{NC}\n")
                case 8:
                    # On Linux (fork start method) the child inherits the parent's
                    # open pipe file descriptors, so this publish is received by
                    # the parent's subscribers. On Windows/macOS (spawn start method)
                    # no file descriptors are inherited and no handler will fire.
                    if not command_handlers:
                        print(f"{YELLOW}No subscribed COMMAND handlers{NC}")
                    print("\nPublish COMMAND messages from PROCESS...")
                    Process(
                        target=Commands.publish,
                        args=(CommandMessage("worker", "command message from process"),),
                        daemon=True,
                    ).start()
                    print(f"{GREEN}Success publishing COMMAND message from PROCESS{NC}\n")
                case 9:
                    # On Linux (fork start method) the child inherits the parent's
                    # open pipe file descriptors, so this publish is received by
                    # the parent's subscribers. On Windows/macOS (spawn start method)
                    # no file descriptors are inherited and no handler will fire.
                    if not incident_handlers:
                        print(f"{YELLOW}No subscribed INCIDENT handlers{NC}")
                    print("\nPublish INCIDENT messages from PROCESS...")
                    Process(
                        target=Incidents.publish,
                        args=(IncidentMessage("worker", "incident message from process"),),
                        daemon=True,
                    ).start()
                    print(f"{GREEN}Success publishing INCIDENT message from PROCESS{NC}\n")
                case 10:
                    # Deliberately pass an IncidentMessage to Commands.publish
                    # to exercise the type-check fatal-exit path.
                    print("Publishing invalid COMMAND message...")
                    # Deliberately passing the wrong message type, so ignore mypy check
                    Commands.publish(IncidentMessage("worker", "incident message"))       # type: ignore[arg-type]
                    print(f"{RED}Failed catching error sending incident message to command queue{NC}\n")
                case 11:
                    # Deliberately pass a CommandMessage to Incidents.publish
                    # to exercise the type-check fatal-exit path.
                    print("Publishing invalid INCIDENT message...")
                    # Deliberately passing the wrong message type, so ignore mypy check
                    Incidents.publish(CommandMessage("worker", "command message"))     # type: ignore[arg-type]
                    print(f"{RED}Failed catching error sending command message to incident queue{NC}\n")
                case 12:
                    if not command_handlers:
                        print(f"{YELLOW}No subscribed COMMAND handlers to unsubscribe{NC}\n")
                    else:
                        active = ", ".join(str(i) for i in sorted(command_handlers))
                        raw = input(f"Active COMMAND handler indices [{active}] — enter index to unsubscribe: ")
                        try:
                            idx = int(raw)
                        except ValueError:
                            print(f"{YELLOW}Invalid index{NC}\n")
                            continue
                        if idx not in command_handlers:
                            print(f"{YELLOW}Handler {idx} is not subscribed{NC}\n")
                        else:
                            print(f"Unsubscribing COMMAND handler {idx}...")
                            handler = command_handlers.pop(idx)
                            # Stop receiving messages
                            Commands.unsubscribe(handler.get_queue())
                            # Signal the thread to exit and confirms it has exited.
                            handler.stop()
                            print(f"{GREEN}COMMAND handler {idx} unsubscribed{NC}\n")
                case 13:
                    if not incident_handlers:
                        print(f"{YELLOW}No subscribed INCIDENT handlers to unsubscribe{NC}\n")
                    else:
                        active = ", ".join(str(i) for i in sorted(incident_handlers))
                        raw = input(f"Active INCIDENT handler indices [{active}] — enter index to unsubscribe: ")
                        try:
                            idx = int(raw)
                        except ValueError:
                            print(f"{YELLOW}Invalid index{NC}\n")
                            continue
                        if idx not in incident_handlers:
                            print(f"{YELLOW}Handler {idx} is not subscribed{NC}\n")
                        else:
                            print(f"Unsubscribing INCIDENT handler {idx}...")
                            handler = incident_handlers.pop(idx)
                            # Stop receiving messages
                            Incidents.unsubscribe(handler.get_queue())
                            # Signal the thread to exit and confirms it has exited.
                            handler.stop()
                            print(f"{GREEN}INCIDENT handler {idx} unsubscribed{NC}\n")
                case _:
                    print(f"\n{YELLOW}Please input a valid number{NC}\n")

    print("\nStarting test program...\n")

    # Present menu with tests
    interactive_menu()

    print("\nExiting test program...\n")

    # Restore temporarily disabled pylint duplicate code check
    # pylint: enable=duplicate-code
