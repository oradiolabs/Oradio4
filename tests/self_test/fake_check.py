#!/usr/bin/env python3
"""
  ####   #####     ##    #####      #     ####
 #    #  #    #   #  #   #    #     #    #    #
 #    #  #    #  #    #  #    #     #    #    #
 #    #  #####   ######  #    #     #    #    #
 #    #  #   #   #    #  #    #     #    #    #
  ####   #    #  #    #  #####      #     ####


Created on December 11, 2026
@author:        Henk Stevens & Olaf Mastenbroek & Onno Janssen
@copyright:     Copyright 2026, Oradio Stichting
@license:       GNU General Public License (GPL)
@organization:  Oradio Stichting
@version:       1
@email:         oradioinfo@stichtingoradio.nl
@status:        Development
@summary:       A check against a fake Oradio for the self tests: make_check() makes a run with recorded
    output in place of SSH, fake() gives that fake back.
"""

from pathlib import Path
from types import SimpleNamespace
from typing import cast

from oradiotest.real_oradio.config import (
    DEFAULT_CONFIG,
    merge_config,
)
from oradiotest.real_oradio.connection import (
    Oradio,
)
from oradiotest.real_oradio.run import Run

REPO = Path(__file__).resolve().parents[2]


class FakeOradio:
    """Plays back recorded output instead of SSH to an Oradio."""

    def __init__(self, output: str = "", code: int = 0):
        self.output, self.code = output, code
        self.scripts: list[str] = []

    def run(self, script, timeout=10, stdin=None):  # pylint: disable=unused-argument
        self.scripts.append(script)
        return self.code, self.output

    def run_stream(self, script, timeout, on_line):  # pylint: disable=unused-argument
        self.scripts.append(script)
        for line in self.output.splitlines():
            on_line(line)
        return self.code, self.output


def make_check(output: str = "", code: int = 0, **cfg_override) -> Run:
    cfg, unknown = merge_config(DEFAULT_CONFIG, cfg_override)
    assert not unknown, f"onbekende instelling in de test: {unknown}"
    check = Run(SimpleNamespace(), cfg)
    check.ctx.o = cast(Oradio, FakeOradio(output, code))
    return check


def fake(check: Run) -> FakeOradio:
    """The FakeOradio that make_check put in place of the SSH connection."""
    return cast(FakeOradio, check.ctx.o)
