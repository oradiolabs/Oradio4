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
@summary:       The scripts that run on the Oradio under test, one file each: shell scripts (.sh) and
    Python scripts (.py). They are sent to the Oradio as text (bash -c, python3 -c), so nothing is
    installed there. Values go in as arguments (Python) or as variables at the top (shell,
    with_values()), never by changing the text of a script. What a script prints as NAME=value
    lines is read back with values().
"""

import shlex
from functools import cache
from pathlib import Path

FOLDER = Path(__file__).resolve().parent


@cache
def script(name: str) -> str:
    """The text of a script in this folder, such as "probe.sh" or "log_since.py"."""
    return (FOLDER / name).read_text(encoding="utf-8")


def with_values(name: str, **variables: object) -> str:
    """A shell script with its values as variables at the top, one NAME=value per line, each value
    quoted with shlex: a value can never change the script."""
    return "".join(f"{key}={shlex.quote(str(value))}\n" for key, value in variables.items()) + script(name)


def values(output: str) -> dict[str, str]:
    """The NAME=value lines a script prints, as a dict; other lines are skipped. The value is all
    after the first =, as printed."""
    return dict(line.split("=", 1) for line in output.splitlines() if "=" in line)
