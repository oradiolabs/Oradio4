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
    mpc status. Also the scripts that run on the Oradio for that (LOG_PY, I2C_PY, MIXER_CGET).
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
from oradiotest.real_oradio.connection import Oradio

# Read-only I2C readout, run with the smbus2 from the Oradio venv.
# 0x08 HUSB238 (PD contract), 0x29 TSL2591 (light), 0x60 MCP4725 (backlight DAC),
# 0x4D MCP3021 (volume knob ADC). No write actions at all.
I2C_PY = r'''
import json, sys
from smbus2 import SMBus, i2c_msg
o = {}
b = SMBus(int(sys.argv[1]))
def t(k, f):
    try: o[k] = f()
    except Exception as e: o[k + "_fout"] = str(e)
t("pd_status0", lambda: b.read_byte_data(0x08, 0x00))
def als():
    d = b.read_i2c_block_data(0x29, 0xA0 | 0x14, 2); return d[0] | (d[1] << 8)
t("licht", als)
def dac():
    m = i2c_msg.read(0x60, 3); b.i2c_rdwr(m); r = list(m); return (r[1] << 4) | (r[2] >> 4)
t("dac", dac)
def adc():
    d = b.read_i2c_block_data(0x4D, 0x00, 2); return ((d[0] & 0x3F) << 6) | (d[1] >> 2)
t("adc", adc)
print(json.dumps(o))
'''

# The volume control of the Oradio, read with amixer (the mixer value and its maximum)
MIXER_CGET = "amixer -c 0 cget name='Digital Playback Volume'"

# The line the Oradio software writes at every start: after a restart, the log is read from the last one
STARTUP_MARK = STARTUP_IMPORTS_DONE.text

# Oradio log lines from a point in time (0 = start of the current boot), without ANSI codes.
# Where the log is and how a line looks come from the log contract (oradiotest/log_contract.py).
# Lines without a timestamp (tracebacks) belong to the line above them.
_LOG_PY_SOURCE = r'''
import os, re, sys, time
# argv[1]: a time (epoch; 0 = since this boot), or "boot": every line since the Oradio software
# last started (the last STARTUP_MARK), whatever the clock said. After a power cut the clock can
# be behind until it is synchronised, so the first lines of a new start would look too old.
STARTUP_MARK = @STARTUP_MARK@
since = 0.0 if sys.argv[1] == "boot" else float(sys.argv[1])
if since == 0 and sys.argv[1] != "boot":
    since = time.time() - float(open("/proc/uptime").read().split()[0])
d = os.path.expanduser(@LOG_DIR@)
ansi = re.compile(@ANSI@)
ts = re.compile(@TIMESTAMP@)
out = []
for f in @LOG_FILES@:
    try:
        data = open(os.path.join(d, f), encoding="utf-8", errors="replace").read()
    except OSError:
        continue
    keep = False
    for l in data.splitlines():
        l = ansi.sub("", l)
        m = ts.match(l)
        if sys.argv[1] == "boot":
            if STARTUP_MARK in l:
                out = []
            keep = True
        elif m:
            keep = time.mktime(time.strptime(m.group(1), @TIMESTAMP_FORMAT@)) >= since - 1
        if keep and l.strip():
            out.append(l)
print("\n".join(out))
'''


def _filled(source: str, **values: object) -> str:
    """source with every @NAME@ replaced by the Python literal of its value."""
    for key, value in values.items():
        source = source.replace(f"@{key}@", repr(value))
    return source


LOG_PY = _filled(_LOG_PY_SOURCE, STARTUP_MARK=STARTUP_MARK, LOG_DIR=LOG_DIR, ANSI=ANSI, TIMESTAMP=TIMESTAMP,
                 LOG_FILES=LOG_FILES, TIMESTAMP_FORMAT=TIMESTAMP_FORMAT)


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
        _, out = self.r(f"python3 -c {shlex.quote(LOG_PY)} {epoch}", 8)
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
