#!/usr/bin/env python3
"""
  ####   #####     ##    #####      #     ####
 #    #  #    #   #  #   #    #     #    #    #
 #    #  #    #  #    #  #    #     #    #    #
 #    #  #####   ######  #    #     #    #    #
 #    #  #   #   #    #  #    #     #    #    #
  ####   #    #  #    #  #####      #     ####

Created on December 10, 2026
@author:        Henk Stevens & Olaf Mastenbroek & Onno Janssen
@copyright:     Copyright 2026, Oradio Stichting
@license:       GNU General Public License (GPL)
@organization:  Oradio Stichting
@version:       1
@email:         oradioinfo@stichtingoradio.nl
@status:        Development
@summary:       The log contract: what the tests rely on in the log of the Oradio, agreed between the
    Oradio code (Main/) and the test suites. One place for every suite: the steps in the catalogue,
    the checks on a real Oradio and the self tests use these, and regression test TST-24 checks
    them against Main/.

    Two parts:
      - the log as a whole: where it is, how a line looks, what a level means, how a start shows;
      - every message a test looks for: its name, the text, the level and the file in Main/ that
        writes it, whether a test waits for it or rejects on it, and when the Oradio writes it.

    The names are stable: they are meant to become the marker of the log line in Main/ later
    (# logcontract: <name>), so the tests can read the text from Main/ itself; the remaining steps
    are in https://github.com/oradiolabs/Oradio4/issues/12. In a text, {x} is a
    part that varies (a state, a button, a network); a test fills it in or accepts anything there.
    How a text is found in a line is in oradiotest/patterns.py.
"""

from dataclasses import dataclass

# ---------- The log as a whole ----------

# Where: LOG_DIR and LOG_ORADIO in constants.env, below ~/Oradio4. logrotate keeps one older file
# (rotate 1, copytruncate), so a test that reads since some moment reads both, oldest first.
LOG_DIR = "~/Oradio4/logging"
LOG_FILES = ("oradio.log.1", "oradio.log")

# How a line looks: LOG_FORMAT in Main/log_service.py, "%(asctime)s - %(threadName)s -
# %(filename)s:%(lineno)d - %(levelname)s - %(message)s", in ANSI colours per level. A line starts
# with the time; a line without it (a traceback) belongs to the line above.
TIMESTAMP = r"^(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d)"
TIMESTAMP_FORMAT = "%Y-%m-%d %H:%M:%S"
ANSI = r"\x1b\[[0-9;]*m"

# What a level means for the tests. A message a test waits for is written at INFO or higher (the
# Oradio is meant to run at INFO), and not at ERROR or CRITICAL: every line at those levels rejects
# the run (LOG-01, LOG-02), unless it is a known message (tests/log_messages.yaml).
LEVELS = ("DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL")
REJECTING_LEVELS = ("ERROR", "CRITICAL")
REJECTING_LINE = r" - (" + "|".join(REJECTING_LEVELS) + r") - "

# A message is waited for (PRESENT) or must not be there (ABSENT: finding it rejects)
PRESENT = "aanwezig"
ABSENT = "afwezig"


@dataclass(frozen=True)
class LogMessage:
    """One message of the contract."""
    name: str      # stable name; later the marker in Main/
    text: str      # what a test looks for in the line; {x} is a part that varies
    level: str     # the level Main/ writes it at
    source: str    # the file in Main/ that writes it
    expect: str    # PRESENT or ABSENT
    meaning: str   # when the Oradio writes it

    def filled(self, **values: object) -> str:
        """The text with its varying parts filled in, for example state="StatePlay"."""
        return self.text.format(**values)


# ---------- Every message a test looks for ----------

STARTUP_IMPORTS_DONE = LogMessage(
    "startup_imports_done", "STARTUP imports done", "INFO", "oradio_control.py", PRESENT,
    "The Oradio software starts: the first line of every start. After a restart the tests read only "
    "the log after the last one, whatever the clock of the Oradio said.")
STARTUP_WEB_SERVICE = LogMessage(
    "startup_web_service", "STARTUP web service", "INFO", "oradio_control.py", PRESENT,
    "Start-up has reached the web service: the fresh start is complete (FRS-01).")
STARTUP_COMPLETE = LogMessage(
    "startup_complete", "StateStartUp → StateIdle", "INFO", "oradio_control.py", PRESENT,
    "Start-up finished with a stick: the state machine goes from start-up to idle.")
STATE_CHANGED = LogMessage(
    "state_changed", "→ {state}", "INFO", "oradio_control.py", PRESENT,
    "The state machine went to another state (State changed: <old> → <new>).")
STATE_ERROR = LogMessage(
    "state_error", "→ StateError", "INFO", "oradio_control.py", ABSENT,
    "The state machine went to its error state (SVC-01 rejects).")
USB_ABSENT = LogMessage(
    "usb_absent", "blocked (USB absent)", "INFO", "oradio_control.py", PRESENT,
    "A transition was blocked because there is no stick (Transition to <state> blocked (USB absent)). "
    "The same text is in a WARNING when the web service cannot start without a stick.")
USB_PRESENT = LogMessage(
    "usb_present", "USB present acknowledged", "INFO", "oradio_control.py", PRESENT,
    "The Oradio saw that the stick is back.")
LIBRARY_PREPARED = LogMessage(
    "library_prepared", "Preparing library for {kind} stick", "INFO", "mpd_control.py", PRESENT,
    "The Oradio prepares the music of the stick; kind is known (MPD has its music, so it can play at "
    "once) or new (a preset waits until its folder is scanned).")
VOLUME_CHANGED = LogMessage(
    "volume_changed", "Volume changed acknowledged", "INFO", "oradio_control.py", PRESENT,
    "The Oradio handled a turn of the volume knob (spelled as in Main/).")
BUTTON_SHORT_PRESS = LogMessage(
    "button_short_press", "Short press:{button}", "INFO", "touch_buttons.py", PRESENT,
    "A button was pressed briefly (Send TouchButton message: Short press:<button>).")
WIFI_CONNECTED = LogMessage(
    "wifi_connected", "Connected with '{network}'", "INFO", "wifi_service.py", PRESENT,
    "The Oradio is connected with a wifi network, or runs its own access point.")
POWER_SUPPLY = LogMessage(
    "power_supply", "Power supply: {volt}V", "INFO", "oradio_control.py", PRESENT,
    "The PD contract at start-up (Power supply: <V>V @ <A>A); PWR-01 compares it with supply_voltage.")
POWER_PROFILE_ERROR = LogMessage(
    "power_profile_error", "operating profiles", "ERROR", "power_service.py", ABSENT,
    "The PD contract does not meet the operating profiles of the Oradio (PWR-01 rejects).")
RMS_SYSTEM_INFO_SENT = LogMessage(
    "rms_system_info_sent", "system info sent", "INFO", "rms_service.py", PRESENT,
    "SYS_INFO was sent to RMS after the clock was synchronised. A DEBUG line with the same text "
    "comes after a wifi connection; only the INFO line counts.")
RMS_POST_FAILED = LogMessage(
    "rms_post_failed", "Failed to POST", "ERROR", "rms_service.py", ABSENT,
    "A message to RMS could not be delivered (RMS-01 rejects).")
WEB_ACTIVE = LogMessage(
    "web_active", "WebService active is acknowledged", "INFO", "oradio_control.py", PRESENT,
    "The web interface (OradioAP) has started.")
WEB_PAGE_SERVED = LogMessage(
    "web_page_served", "Serving Oradio4 page", "INFO", "web_server.py", PRESENT,
    "A phone opened the page of the Oradio.")
WEB_COMMAND = LogMessage(
    "web_command", "Executing '{command}'", "INFO", "web_server.py", PRESENT,
    "The web interface carries out a command, such as play.")
WEB_IDLE = LogMessage(
    "web_idle", "WebService idle is acknowledged", "INFO", "oradio_control.py", PRESENT,
    "The web interface has stopped.")

MESSAGES: tuple[LogMessage, ...] = tuple(v for v in list(globals().values()) if isinstance(v, LogMessage))
BY_NAME: dict[str, LogMessage] = {m.name: m for m in MESSAGES}
