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
@summary:       Settings of the tests on a real Oradio. Shared, the same for every tester and part of
    the release (DEFAULT_CONFIG): the technical defaults of the framework (FRAMEWORK_DEFAULTS) and
    the test settings, the limits and behaviour of the checks (tests/test_settings.yaml). The
    tester's own (PERSONAL, in tester.json in the home folder): test wifi, address, user, report
    folder. A config given with --config deviates from the shared settings on purpose; the
    report names what differs.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

import yaml

REPO = Path(__file__).resolve().parents[2]

# The settings that differ per tester or place: in tester.json, outside the repo. Every other
# setting is shared: here or in tests/test_settings.yaml, so every tester tests the same and a
# release tag fixes it.
PERSONAL = ("test_wifi_ssid", "host", "ssh_user", "report_folder")
# Where tester.json is; ORADIOTEST_TESTER_CONFIG points elsewhere (the self tests use it).
TESTER_CONFIG = Path.home() / ".config" / "oradiotest" / "tester.json"

# The test settings, the same for every tester and part of the release: limits and behaviour of
# the checks. TST-12 guards that they do not repeat a setting of the framework.
TEST_SETTINGS = REPO / "tests" / "test_settings.yaml"

# The technical defaults of the framework, and the defaults of the tester's own settings.
FRAMEWORK_DEFAULTS: dict[str, Any] = {
    "host": "oradio.local",         # address of the Oradio under test
    "ssh_user": "pi",
    "test_wifi_ssid": "",           # name of the NM profile of the test network
    "report_folder": "reports",
    "i2c_bus": 1,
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
}


def load_test_settings(path: Path = TEST_SETTINGS) -> dict[str, Any]:
    """The test settings (tests/test_settings.yaml): a mapping that repeats no setting of the
    framework (ValueError)."""
    data = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    if not isinstance(data, dict):
        raise ValueError(f"{path}: verwacht instellingen als naam: waarde")
    twice = sorted(set(data) & set(FRAMEWORK_DEFAULTS))
    if twice:
        raise ValueError(f"{path}: {', '.join(twice)} is een instelling van het framework (oradiotest/real_oradio/config.py)")
    return data


# Every shared setting with its value: the framework's and the test settings.
# 'python -m oradiotest defaults' shows them as JSON.
DEFAULT_CONFIG: dict[str, Any] = {**FRAMEWORK_DEFAULTS, **load_test_settings()}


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
