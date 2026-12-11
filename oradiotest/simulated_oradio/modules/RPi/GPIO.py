#!/usr/bin/env python3
"""
  ####   #####     ##    #####      #     ####
 #    #  #    #   #  #   #    #     #    #    #
 #    #  #    #  #    #  #    #     #    #    #
 #    #  #####   ######  #    #     #    #    #
 #    #  #   #   #    #  #    #     #    #    #
  ####   #    #  #    #  #####      #     ####

Created on December 1, 2026
@author:        Henk Stevens & Olaf Mastenbroek & Onno Janssen
@copyright:     Copyright 2026, Oradio Stichting
@license:       GNU General Public License (GPL)
@organization:  Oradio Stichting
@version:       1
@email:         oradioinfo@stichtingoradio.nl
@status:        Development
@summary:       Fake RPi.GPIO for the simulated Oradio.

    Behaves like the real module for what GPIOService uses, and keeps track of which pin has
    which level. A test presses a button with press(pin) and releases it with release(pin); the
    registered edge callback is then called, as on the Pi. The callback runs in the thread of the
    test here, not in a separate interrupt thread.
"""

from collections.abc import Callable
from threading import Lock

# Constants as RPi.GPIO knows them
BCM = 11
BOARD = 10
OUT = 0
IN = 1
HIGH = 1
LOW = 0
PUD_UP = 22
PUD_DOWN = 21
PUD_OFF = 20
RISING = 31
FALLING = 32
BOTH = 33

_lock = Lock()
_mode = None
_levels: dict[int, int] = {}        # pin -> HIGH/LOW
_direction: dict[int, int] = {}      # pin -> IN/OUT
_callbacks: dict[int, Callable[[int], object]] = {}  # pin -> callback(channel)


##### What the Oradio code calls ##########################

def setwarnings(_flag) -> None:
    """Nothing to do."""


def setmode(mode) -> None:
    """Remember the numbering (BCM or BOARD)."""
    global _mode  # pylint: disable=global-statement
    _mode = mode


def getmode():
    """Return the numbering that was set."""
    return _mode


def setup(pin, direction, initial=None, pull_up_down=PUD_OFF) -> None:
    """Set a pin as input or output; an input with pull-up is HIGH."""
    with _lock:
        _direction[pin] = direction
        if direction == OUT:
            _levels[pin] = HIGH if initial is None else initial
        else:
            _levels[pin] = HIGH if pull_up_down == PUD_UP else LOW


def output(pin, value) -> None:
    """Write an output."""
    with _lock:
        if _direction.get(pin) != OUT:
            raise RuntimeError(f"Pin {pin} is geen uitgang")
        _levels[pin] = HIGH if value else LOW


def input(pin) -> int:  # pylint: disable=redefined-builtin
    """Read a pin."""
    with _lock:
        if pin not in _levels:
            raise RuntimeError(f"Pin {pin} is niet ingesteld")
        return _levels[pin]


def add_event_detect(pin, _edge, callback=None, bouncetime=None) -> None:  # pylint: disable=unused-argument
    """Register the callback for edges on this pin."""
    with _lock:
        if callback is not None:
            _callbacks[pin] = callback


def add_event_callback(pin, callback) -> None:
    """Register an extra callback."""
    with _lock:
        _callbacks[pin] = callback


def remove_event_detect(pin) -> None:
    """Remove the callback."""
    with _lock:
        _callbacks.pop(pin, None)


def cleanup(*_args) -> None:
    """Put everything back to the initial state."""
    reset()


##### What a test uses ####################################

def reset() -> None:
    """Start clean: no pins, no callbacks."""
    global _mode  # pylint: disable=global-statement
    with _lock:
        _mode = None
        _levels.clear()
        _direction.clear()
        _callbacks.clear()


def level(pin) -> int | None:
    """Current level of a pin, or None if it has not been set up."""
    with _lock:
        return _levels.get(pin)


def _edge_of(pin, value) -> None:
    with _lock:
        if _direction.get(pin) != IN:
            raise RuntimeError(f"Pin {pin} is geen ingang")
        _levels[pin] = value
        callback = _callbacks.get(pin)
    if callback is not None:
        callback(pin)


def press(pin) -> None:
    """Press a button: the input goes LOW (active low, pull-up)."""
    _edge_of(pin, LOW)


def release(pin) -> None:
    """Release a button: the input goes back to HIGH."""
    _edge_of(pin, HIGH)
