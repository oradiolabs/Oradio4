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
@summary:       The base class of every check on a real Oradio (tests/real_oradio/<subject>.py).

    A check file has one class that inherits from Check. The run makes one object of it, with the
    context of the run (oradiotest.real_oradio.context.RunContext) as self.ctx. Check offers the
    part of the context a check works with, by the same names (self.r, self.record_outcome,
    self.judge, self.cfg, ...). What checks share is on the context and is read and written as
    self.ctx.<name>, so it shows in the code where a check depends on another; RunContext lists
    who writes and who reads each of them. What only one check file needs, is an attribute of its
    own object.

    The run calls the methods the catalogue points to (uitvoering: tests/real_oradio/<file>.py::check_<subject>).
    Those starting points are named check_<subject> and are unique over all check files; helper
    methods are not, and may have the same name in two files.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from oradiotest.real_oradio.connection import Oradio
from oradiotest.real_oradio.context import RunContext


class Check:
    """A subject of checks on a real Oradio, with the context of the run as self.ctx."""

    def __init__(self, ctx: RunContext):
        self.ctx = ctx

    # ---------- what the run gives a check ----------
    @property
    def cfg(self) -> dict:
        """The settings of the run (DEFAULT_CONFIG with test_config.json over it)."""
        return self.ctx.cfg

    @property
    def o(self) -> Oradio:
        """The connection with the Oradio under test."""
        return self.ctx.o

    @property
    def run_data(self) -> dict:
        """What the run collects for the report besides the outcomes (serial number, address, ...)."""
        return self.ctx.run_data

    @property
    def suite(self) -> str:
        """The suite of this run: eindcontrole or functioneel."""
        return self.ctx.suite

    def record_outcome(self, name: str, status: str, *, reason: str | None = None, remark: str | None = None,
                       **evidence: Any) -> None:
        """Record an outcome under its name (uitslag in the catalogue); see RunContext.record_outcome."""
        self.ctx.record_outcome(name, status, reason=reason, remark=remark, **evidence)

    def ask(self, text: str) -> str:
        """A question or instruction to the tester; q stops the run."""
        return self.ctx.ask(text)

    def yes_no(self, text: str) -> bool:
        """A choice (not a verdict on the Oradio): j or n."""
        return self.ctx.yes_no(text)

    def judge(self, text: str) -> bool:
        """A verdict about the Oradio by the tester; with n, what they saw goes with the next outcome."""
        return self.ctx.judge(text)

    def follow_up(self) -> None:
        """After an answer that rejects in a question with other choices than j/n: what the tester saw."""
        self.ctx.follow_up()

    def r(self, script: str, timeout: float = 10, stdin: str | None = None) -> tuple[int, str]:
        """Run a shell script on the Oradio: (exit code, output)."""
        return self.ctx.r(script, timeout, stdin)

    def log_lines_since(self, epoch) -> list[str]:
        """Oradio log lines since a time (epoch), or with "boot" since the software last started."""
        return self.ctx.log_lines_since(epoch)

    def wait_for_log(self, patterns: list[str], epoch, timeout: float) -> tuple[bool, list[str]]:
        """Wait until all patterns appear in the Oradio log (since epoch)."""
        return self.ctx.wait_for_log(patterns, epoch, timeout)

    def remote_now(self) -> int:
        """The clock of the Oradio (epoch)."""
        return self.ctx.remote_now()

    def i2c(self) -> dict:
        """The I2C readout of the Oradio."""
        return self.ctx.i2c()

    def failed_units(self) -> list[str]:
        """The systemd units that failed on the Oradio."""
        return self.ctx.failed_units()

    def mpc_status(self) -> str:
        """The output of mpc status on the Oradio."""
        return self.ctx.mpc_status()

    def file_name(self, suffix: str) -> Path:
        """A file in the report folder, with the name of the run."""
        return self.ctx.file_name(suffix)

    def read_main_values(self) -> None:
        """Read the limits the Oradio itself uses from Main/ on the Oradio into ctx.main."""
        self.ctx.read_main_values()
