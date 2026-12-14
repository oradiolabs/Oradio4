#!/usr/bin/env python3
"""
  ####   #####     ##    #####      #     ####
 #    #  #    #   #  #   #    #     #    #    #
 #    #  #    #  #    #  #    #     #    #    #
 #    #  #####   ######  #    #     #    #    #
 #    #  #   #   #    #  #    #     #    #    #
  ####   #    #  #    #  #####      #     ####

Created on December 3, 2026
@author:        Henk Stevens & Olaf Mastenbroek & Onno Janssen
@copyright:     Copyright 2026, Oradio Stichting
@license:       GNU General Public License (GPL)
@organization:  Oradio Stichting
@version:       1
@email:         oradioinfo@stichtingoradio.nl
@status:        Development
@summary:       The simulated Oradio: the real Oradio4 code with fake hardware.

    activate() must run before any Oradio module is imported. It sets up three things:

    1. Fake modules at the front of sys.path: RPi.GPIO (buttons and leds), smbus2 (the four
       I2C chips), dbus and gi (NetworkManager, for importing only).
    2. Fake commands at the front of PATH: amixer, aplay, nmcli, systemctl, vcgencmd,
       iptables, sudo. Every call goes into a log file.
    3. The folder Main/ on sys.path, so the Oradio modules can be imported.

    Not one line of Oradio code is changed. One thing is replaced after importing:
    i2c_service.find_i2c_buses() looks in /dev for i2c devices, and those do not exist on a
    test runner.
"""

import json
import os
import shutil
import stat
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
MODULES = HERE / "modules"
BIN = HERE / "bin"
REPO = HERE.parent.parent
MAIN = REPO / "Main"

# The state of the simulation: active, the command log, the folder with the fake commands, and
# what activate() changed (PATH, the environment variables and sys.path as they were before)
_STATE: dict = {"active": False, "log": None, "bin": None, "saved": None}


def activate() -> None:
    """Set up fake modules, fake commands and Main/. May be called more than once; deactivate()
    undoes it. The pytest plugin calls it in pytest_configure, before the test files are imported."""
    if _STATE["active"]:
        return
    _STATE["saved"] = {"sys.path": list(sys.path),
                       "env": {k: os.environ.get(k) for k in ("PATH", "ORADIOTEST_PYTHON", "ORADIOTEST_LOG")}}

    for path in (str(MAIN), str(MODULES)):
        if path not in sys.path:
            sys.path.insert(0, path)

    # The fake commands run from a copy in a temporary folder, made executable there. In the repo
    # they are not executable (a checkout on Windows has no x bit), and changing their mode in the
    # repo would show up in git as a local change on macOS and Linux (and make SW-01 incomplete).
    bin_copy = Path(tempfile.mkdtemp(prefix="oradiotest-bin-"))
    for script in BIN.iterdir():
        if script.is_file():
            target = bin_copy / script.name
            shutil.copyfile(script, target)
            if script.name != "_fake.py":
                target.chmod(stat.S_IRWXU | stat.S_IRGRP | stat.S_IXGRP | stat.S_IROTH | stat.S_IXOTH)
    _STATE["bin"] = bin_copy

    os.environ["PATH"] = str(bin_copy) + os.pathsep + os.environ.get("PATH", "")
    os.environ["ORADIOTEST_PYTHON"] = sys.executable
    fd, name = tempfile.mkstemp(prefix="oradiotest-commands-", suffix=".jsonl")
    os.close(fd)
    _STATE["log"] = Path(name)
    os.environ["ORADIOTEST_LOG"] = name
    _STATE["active"] = True


def deactivate() -> None:
    """Undo activate(): remove the command log and the copy of the fake commands, and restore PATH,
    the environment variables and sys.path. Modules imported in between stay imported. The pytest
    plugin calls it in pytest_unconfigure."""
    if not _STATE["active"]:
        return
    if _STATE["log"] is not None:
        _STATE["log"].unlink(missing_ok=True)
    if _STATE["bin"] is not None:
        shutil.rmtree(_STATE["bin"], ignore_errors=True)
    saved = _STATE["saved"]
    if saved is not None:
        sys.path[:] = saved["sys.path"]
        for key, value in saved["env"].items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
    _STATE.update(active=False, log=None, bin=None, saved=None)


def after_import_i2c() -> None:
    """Let I2CService find bus 1, also without /dev/i2c-1."""
    import i2c_service  # pylint: disable=import-outside-toplevel
    i2c_service.find_i2c_buses = lambda: [1]


def commands(name: str | None = None) -> list[dict]:
    """All calls of fake commands since the start (or since clear_commands)."""
    log = _STATE["log"]
    if log is None or not log.exists():
        return []
    lines = [json.loads(r) for r in log.read_text(encoding="utf-8").splitlines() if r.strip()]
    return [r for r in lines if name is None or r["command"] == name]


def clear_commands() -> None:
    """Start a new recording of command calls."""
    if _STATE["log"] is not None:
        _STATE["log"].write_text("", encoding="utf-8")
