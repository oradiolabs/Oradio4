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
@summary:       How the test looks for a text in a log line: anywhere in the line, without telling
    capitals from lower case. One rule for every pattern: the log messages of steps in the
    catalogue (log), the code on a real Oradio, the lists in the config (log_lines,
    usb.kernel_patterns) and the known messages (tests/known_log_messages.yaml).
"""


def matches(line: str, patterns: list[str]) -> bool:
    """Whether the line contains one of the patterns."""
    low = line.lower()
    return any(p.lower() in low for p in patterns)


def missing(patterns: list[str], lines: list[str]) -> list[str]:
    """The patterns that are in none of the lines."""
    return [p for p in patterns if not any(matches(line, [p]) for line in lines)]
