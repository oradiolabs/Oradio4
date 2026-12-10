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
@summary:       The context of a run on a real Oradio: the settings, the connection, the outcomes, the
    questions to the tester, commands and logs on the Oradio, I2C, the values from Main/, and what
    the checks share. Every check gets it (oradiotest.real_oradio.check.Check); the run is one.
"""

from __future__ import annotations

import json
import re
import shlex
import time
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any

from oradiotest import device
from oradiotest.interaction import ConsoleInteraction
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
from oradiotest.real_oradio.plan import check_id
from oradiotest.real_oradio.terminal import read_line
from oradiotest.report import INCOMPLETE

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

# The outcome names of the connection checks (the uitslag of CON-01 and CON-02 in the catalogue):
# found and logged in before the test, and still reachable before every piece of code during it
OUTCOME_CONNECTION = "Verbinding"
OUTCOME_STILL_REACHABLE = "Verbinding tijdens test"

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


# RunContext holds the state of the run and what checks share, declared here in one place; the
# usual limit on attributes does not apply.
class RunContext:  # pylint: disable=too-many-instance-attributes
    """The run as the checks see it: settings, connection, outcomes, questions, logs, and the
    findings that one check writes and another reads. A check reaches it as self.ctx."""
    def __init__(self, args, cfg, suite="eindcontrole"):
        self.args, self.cfg, self.suite = args, cfg, suite

        # Shared between checks: written by one, read by another (or by the report). A check
        # reads them as self.ctx.<name>; the default means "not (yet) found".
        self.python_on_device: str | None = None  # identity -> SYS-02, report
        self.software_commit = ""  # identity: commit of the software on the Oradio -> report
        self.main: dict | None = None  # identity, read_main_values(): limits from Main/ -> volume, light
        self.main_error = "niet gelezen"
        self.start_epoch = 0  # fresh start: remote epoch (0 = start of the current boot) -> logs, system, stick, rms
        self.buttons_start_epoch = 0  # buttons: remote epoch at the start of BTN-01 (0 = not recorded) -> logs during the test
        self.rms_url = ""  # identity (RmsAccess.rms_setup): OradioRMS API base URL; empty = by hand -> rms, handover
        self.rms_key = ""  # idem: X-Api-Key for RMS
        self.handover_started = False  # handover: set when it starts, before its parts -> report
        self.created_files: list[Path] = []  # fresh start: the log archive -> removed when the tester cleans up

        # The run itself
        self.step_results: list[dict] = []  # checks with steps (oradiotest.testcases)
        self.ui = ConsoleInteraction(user_input=read_line)
        self.tester_notes: list[dict] = []     # from judge(), for the next record_outcome
        self.start = time.monotonic()
        self.stamp = datetime.now()  # start of the test; the same for every file of this run
        self.outcomes: dict[str, dict] = {}
        self.run_data = {
            "test_id": str(uuid.uuid4()),
            "datum_tijd": datetime.now().astimezone().isoformat(timespec="seconds"),
            "host": cfg["host"],
        }
        # The Oradio under test: set by choose_oradio(), before any check runs
        self.o: Oradio = None  # type: ignore[assignment]
        self.final_status = INCOMPLETE  # of the whole run, set when the report is written
        self.interrupted = False  # stopped with Ctrl-C or q

    def file_name(self, suffix: str) -> Path:
        """A file in the report folder. Every file of one run starts with the same name as the
        report (oradiotest: <suite>_<serial>_<start time>, see Report.write), so the report, log
        archive and music overview of a run sort together."""
        folder = Path(self.cfg["report_folder"])
        folder.mkdir(parents=True, exist_ok=True)
        serial = str(self.run_data.get("serienummer") or "onbekend").replace("/", "-")
        return folder / f"{self.suite}_{serial}_{self.stamp:%Y%m%d-%H%M%S}_{suffix}"

    def record_outcome(self, name: str, status: str, *, reason: str | None = None, remark: str | None = None,
                    **evidence: Any) -> None:
        """Record an outcome under its name (uitslag in the catalogue). reason and remark go into the report as 'reden' and
        'opmerking'; every other keyword is evidence and goes into the report under its own name."""
        evidence = {**({"reden": reason} if reason is not None else {}),
                    **({"opmerking": remark} if remark is not None else {}), **evidence}
        # What the tester saw (judge() with n) goes with the outcome recorded next
        if self.tester_notes:
            notes = "\n".join(n["opmerking"] for n in self.tester_notes if n["opmerking"])
            issues = ", ".join(n["issue"] for n in self.tester_notes if n["issue"])
            if notes:
                evidence["opmerking"] = "\n".join(x for x in (evidence.get("opmerking"), notes) if x)
            if issues:
                evidence["issue"] = issues
            self.tester_notes = []
        self.outcomes[name] = {"status": status, "t_s": round(time.monotonic() - self.start, 1), **evidence}
        cid, _ = check_id(name)
        self.ui.status(status, cid, name, evidence.get("reden", ""), evidence.get("opmerking", ""))

    # All questions go through oradiotest.interaction, the same as in the checks with steps:
    # ">> question", answers j / n / q (q stops the test, exactly as Ctrl-C does).
    def ask(self, text: str) -> str:
        """A question or instruction to the tester; q stops the run."""
        return self.ui.ask(text)

    def yes_no(self, text: str) -> bool:
        """A choice (another Oradio, clean up, try again): j or n."""
        return self.ui.yes_no(text)

    def judge(self, text: str) -> bool:
        """A verdict about the Oradio. With n the tester says what he saw and gives a GitHub issue;
        both go with the outcome that is recorded next (record_outcome)."""
        answer = self.ui.judge(text)
        if not answer.yes:
            self.tester_notes.append({"opmerking": answer.remark, "issue": answer.issue})
        return answer.yes

    def follow_up(self) -> None:
        """After an answer that rejects in a question with other choices than j/n: ask what the
        tester saw and for an issue, as judge() does with n."""
        answer = self.ui.follow_up()
        self.tester_notes.append({"opmerking": answer.remark, "issue": answer.issue})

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

    def read_main_values(self):
        """Read the limits the Oradio itself uses from ~/Oradio4 on the Oradio (VOL-01, LGT-01)."""
        _, out = self.r(device.read_sources_sh(), 15)
        try:
            self.main = device.values_from_main(device.split_sources(out))
            self.main_error = ""
        except (ValueError, SyntaxError) as e:
            self.main, self.main_error = None, str(e)
        self.run_data["waarden_uit_main"] = self.main or {"fout": self.main_error}
