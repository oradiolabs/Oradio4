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
@summary:       Commands and logs on the Oradio under test (OradioShell): a shell script over SSH, the
    Oradio log since a moment, waiting for log messages, its clock, I2C, the mixer, failed units and
    mpc status, with the scripts for that from on_oradio/ (LOG_PY, I2C_PY) and MIXER_CGET.
"""

from __future__ import annotations

import json
import re
import shlex
import time

from oradiotest.log_contract import (
    ANSI,
    LOG_DIR,
    LOG_FILES,
    STARTUP_IMPORTS_DONE,
    TIMESTAMP,
    TIMESTAMP_FORMAT,
)
from oradiotest.patterns import matches, missing
from oradiotest.real_oradio import on_oradio
from oradiotest.real_oradio.connection import Oradio

# Read-only I2C readout, run with the smbus2 from the Oradio venv (on_oradio/i2c_readout.py)
I2C_PY = on_oradio.script("i2c_readout.py")
# The volume control of the Oradio, read with amixer (the mixer value and its maximum)
MIXER_CGET = "amixer -c 0 cget name='Digital Playback Volume'"

# The line the Oradio software writes at every start: after a restart, the log is read from the last one
STARTUP_MARK = STARTUP_IMPORTS_DONE.text

# Oradio log lines from a point in time (on_oradio/log_since.py). Where the log is and how a line
# looks come from the log contract (oradiotest/log_contract.py), as its second argument.
LOG_PY = on_oradio.script("log_since.py")
LOG_SETTINGS = json.dumps({"startup_mark": STARTUP_MARK, "log_dir": LOG_DIR, "ansi": ANSI, "timestamp": TIMESTAMP,
                           "log_files": list(LOG_FILES), "timestamp_format": TIMESTAMP_FORMAT})


class OradioShell:
    """Commands and logs on the Oradio under test, over SSH. o is the connection: set when the
    Oradio is chosen, before any check runs."""

    def __init__(self, cfg: dict):
        self.cfg = cfg
        self.o: Oradio = None  # type: ignore[assignment]

    def r(self, script, timeout=10, stdin=None):
        """Run a shell script on the Oradio: (exit code, output)."""
        return self.o.run(script, timeout=timeout, stdin=stdin)

    def log_lines_since(self, epoch) -> list[str]:
        """Log lines since a time (epoch), or with "boot" since the Oradio software last started."""
        # The Oradio log is ~/Oradio4/logging/oradio.log (with ANSI colours), not journald. It can
        # rotate during the test, so the previous file oradio.log.1 is read as well.
        _, out = self.r(f"python3 -c {shlex.quote(LOG_PY)} {epoch} {shlex.quote(LOG_SETTINGS)}", 8)
        return out.splitlines()

    def wait_for_log(self, patterns: list[str], epoch, timeout: float) -> tuple[bool, list[str]]:
        """Wait until all patterns appear in the Oradio log (since epoch), by the rule of
        oradiotest.patterns: (all found, the lines with one of them)."""
        end = time.monotonic() + timeout
        lines: list[str] = []
        while time.monotonic() < end:
            lines = self.log_lines_since(epoch)
            if not missing(patterns, lines):
                return True, [r for r in lines if matches(r, patterns)]
            time.sleep(0.4)
        return False, [r for r in lines if matches(r, patterns)]

    def remote_now(self) -> int:
        """The clock of the Oradio (epoch)."""
        _, out = self.r("date +%s", 5)
        return int(out.strip().splitlines()[-1])

    def i2c(self) -> dict:
        """The I2C readout of the Oradio (I2C_PY with the smbus2 of its venv), or {"fout": ...}."""
        _, out = self.r(f"$HOME/.venv/bin/python3 -c {shlex.quote(I2C_PY)} {self.cfg['i2c_bus']}", 8)
        try:
            return json.loads(out.splitlines()[-1])
        except (ValueError, IndexError):
            return {"fout": out[-300:]}

    def failed_units(self) -> list[str]:
        """The systemd units that failed on the Oradio."""
        _, out = self.r("systemctl --failed --no-legend --plain | awk '{print $1}'", 5)
        return [u for u in out.split() if u]

    def mpc_status(self) -> str:
        """The output of mpc status on the Oradio."""
        _, out = self.r("mpc status", 5)
        return out

    def mixer(self) -> int | None:
        """The mixer value of the Oradio (Digital Playback Volume); None when not readable."""
        _, out = self.r(MIXER_CGET, 5)
        m = re.search(r": values=(\d+)", out)
        return int(m.group(1)) if m else None
