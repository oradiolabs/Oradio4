#!/usr/bin/env python3
"""
  ####   #####     ##    #####      #     ####
 #    #  #    #   #  #   #    #     #    #    #
 #    #  #    #  #    #  #    #     #    #    #
 #    #  #####   ######  #    #     #    #    #
 #    #  #   #   #    #  #    #     #    #    #
  ####   #    #  #    #  #####      #     ####

Created on December 9, 2026
@author:        Henk Stevens & Olaf Mastenbroek & Onno Janssen
@copyright:     Copyright 2026, Oradio Stichting
@license:       GNU General Public License (GPL)
@organization:  Oradio Stichting
@version:       1
@email:         oradioinfo@stichtingoradio.nl
@status:        Development
@summary:       Settings of the tests on a real Oradio: the shared settings (DEFAULT_CONFIG), the same
    for every tester and part of the release, and the tester's own (PERSONAL, in tester.json in
    the home folder: test wifi, address, user, report folder). A config given with --config
    deviates from the shared settings on purpose; the report names what differs.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[2]

# The settings that differ per tester or place: in tester.json, outside the repo. Every other
# setting is shared: it is here, so every tester tests the same and a release tag fixes it.
PERSONAL = ("test_wifi_ssid", "host", "ssh_user", "report_folder")
# Where tester.json is; ORADIOTEST_TESTER_CONFIG points elsewhere (the self tests use it).
TESTER_CONFIG = Path.home() / ".config" / "oradiotest" / "tester.json"

# Every shared setting with its value; 'python -m oradiotest defaults' shows them as JSON.
DEFAULT_CONFIG: dict[str, Any] = {
    "host": "oradio.local",         # address of the Oradio under test
    "ssh_user": "pi",
    "test_wifi_ssid": "",           # name of the NM profile of the test network
    "remove_test_wifi": False,      # after a passed test: remove the test wifi profile
    "i2c_bus": 1,
    "supply_voltage": 12,
    "max_temperature_c": 80,        # SoC temperature at the end of the test (the Pi throttles from 80 to 85 C)
    "min_free_disk_mb": 500,        # free space on the root file system
    # USB stick. timeout_s: maximum waiting time (s) for the content checks (presets, invalid files).
    # The Oradio4, like the Oradio3, is a Raspberry Pi 3A+: it has USB 2 and mounts the stick as
    # vfat; filesystem and speed_mbps are what the stick must show. Read test: read_blocks blocks of read_block_mb MB,
    # spread evenly over the whole stick (start to end), read directly from the device, nothing
    # written; the average must be at least min_read_mb_s. read_test false = skip it (it takes
    # about 40 s). kernel_patterns: kernel messages since the fresh start, below priority err, that
    # point to a stick or USB problem (a reset, a disconnect, a FAT warning); each one found makes
    # "USB communicatie" incomplete. Messages of priority err and higher (I/O and FAT errors) are
    # judged by the log checks (LOG-01, LOG-02) only (log_lines), so one line never gets two verdicts.
    "usb": {
        "timeout_s": 10,
        "filesystem": "vfat",
        "speed_mbps": 480,
        "read_test": True,
        "read_blocks": 5,
        "read_block_mb": 256,
        "min_read_mb_s": 20,
        "kernel_patterns": ["reset high-speed USB", "reset full-speed USB", "USB disconnect", "FAT-fs"],
    },
    # Volume test: the knob is turned down and up once; the volume must follow it.
    # timeout_s: maximum time to wait for the knob to be turned down and up (normally a few seconds).
    # Test criteria only: how long and how far the tester turns the knob. The volume range itself
    # (VOL_MIN, VOL_MAX, ADC_MIN, ADC_MAX) comes from Main/volume_control.py on the Oradio, and the
    # light sensor limits (ALS_MIN, BACKLIGHT_*) from Main/backlight_service.py.
    "volume": {"timeout_s": 20, "min_range_adc": 300, "min_correlation": 0.8},
    "channel_test": True,
    # Which speaker (seen from the front) belongs to each ALSA channel: l or r.
    # Correct wiring: channel 1 -> left, channel 2 -> right.
    "channel_to_speaker": {"1": "l", "2": "r"},
    # Phase test: tone in phase and in antiphase; in phase must sound fuller.
    "phase_test": True,
    "phase_test_frequency_hz": 200,
    "phase_test_duration_s": 3,
    # Fresh start: logs to the test computer, stop Oradio and MPD, empty the logs, start them again.
    "fresh_start": True,
    "fresh_start_timeout_s": 30,     # maximum waiting time until the Oradio has booted after the restart
    "test_wifi_return_timeout_s": 30,  # maximum waiting time until the Oradio is back after the web interface
    "log_lines": {
        # Oradio (oradio.log): every ERROR or CRITICAL line is a rejection, unless it is a known
        # message. System and kernel (journald, priority err and higher): a pattern in
        # 'system_reject' -> rejection; a known message -> ignored; otherwise the tester assesses it.
        # The known messages, each with its reason, are in tests/known_log_messages.yaml.
        # Like all log patterns (also usb.kernel_patterns) they match anywhere in a line, case-insensitively.
        "system_reject": ["Undervoltage detected", "FAT-fs", "I/O error", "Out of memory",
                          "EXT4-fs error", "Remounting filesystem read-only", "mmc0: Timeout",
                          "rejecting I/O", "device descriptor read"],
    },
    # RMS: checked automatically via GET <url>/serials/<serial>/status; Oradio Identifier, environment
    # and retention are read from and stored in RMS. url and key empty = taken from the Oradio itself
    # (RMS_SERVER_URL and RMS_SERVER_KEY in ~/Oradio4/constants.env), so normally nothing needs to be
    # set here. automatic false = the tester checks RMS by hand. timeout_s: maximum wait for a fresh SYS_INFO.
    "rms": {"automatic": True, "url": "", "key": "", "timeout_s": 30},
    # Music overview: after a passed test, Muziek_overzicht.pdf is made with tools/USB_Muziek2pdf.sh
    # from this repo and put on the stick. The PDF is built on the test computer from the
    # folder and file names on the stick, so nothing is installed on the Oradio; the test computer
    # needs reportlab (and fonts-dejavu-core for accented characters). When missing they are installed
    # at the start: with tools/pkg-helper.sh from the same place where there is apt (Debian, WSL),
    # elsewhere reportlab with pip into a folder of its own (macOS, Linux without apt).
    # "script" is a URL or a local path to USB_Muziek2pdf.sh; pkg-helper.sh is taken from beside it.
    "music_overview": {
        "enabled": True,
        "script": "tools/USB_Muziek2pdf.sh",  # relative = in this repo
        "timeout_s": 120,
    },
    "report_folder": "reports",
}


def tester_config_path() -> Path:
    """Where the tester's own settings are."""
    return Path(os.environ.get("ORADIOTEST_TESTER_CONFIG") or TESTER_CONFIG)


def load_tester_config(path: Path) -> dict | None:
    """The tester's own settings, or None when there is no tester.json yet. Only the settings in
    PERSONAL are allowed: a shared setting there would make this tester test something else than
    the others (ValueError)."""
    if not path.exists():
        return None
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"{path}: verwacht een JSON-object")
    other = sorted(k for k in data if not k.startswith("_") and k not in PERSONAL)
    if other:
        raise ValueError(f"{path} mag alleen {', '.join(PERSONAL)} bevatten, niet {', '.join(other)}. De andere "
                         "instellingen zijn voor iedere tester gelijk en staan in de repo "
                         "(python -m oradiotest defaults).")
    return data


def save_tester_config(path: Path, settings: dict) -> None:
    """Write the tester's own settings to tester.json."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(settings, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def deviations(user: dict, defaults: dict | None = None, prefix: str = "") -> list[str]:
    """The shared settings that a config given with --config changes: their names, as in the
    config (usb.read_test). Personal settings and comments (_...) are not a deviation."""
    defaults = DEFAULT_CONFIG if defaults is None else defaults
    found: list[str] = []
    for key, value in user.items():
        if key.startswith("_") or (not prefix and key in PERSONAL) or key not in defaults:
            continue
        if isinstance(value, dict) and isinstance(defaults[key], dict):
            found += deviations(value, defaults[key], f"{prefix}{key}.")
        elif value != defaults[key]:
            found.append(prefix + key)
    return found


def merge_config(defaults: dict, user: dict, prefix: str = "") -> tuple[dict, list[str]]:
    """A copy of defaults with the settings of user over it, and the names of the settings in user
    that defaults does not have (those are not taken over). A block (dict) is merged setting by
    setting, at any depth, so a config holds only what differs from the default. Keys starting
    with _ are comments."""
    merged = json.loads(json.dumps(defaults))
    unknown: list[str] = []
    for key, value in user.items():
        if key.startswith("_"):
            continue
        name = prefix + key
        if key not in merged:
            unknown.append(name)
        elif isinstance(value, dict) and isinstance(merged[key], dict):
            merged[key], more = merge_config(merged[key], value, name + ".")
            unknown += more
        else:
            merged[key] = value
    return merged, unknown
