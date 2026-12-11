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
@summary:       The suites: what makes each one different. Which checks a suite holds is in the catalogue
    (tests/catalogue/, field suites); whether it ends with a handover follows from those checks
    (na_geslaagde_test). A new suite is one line in SUITES, plus the suite in the checks that belong
    to it. Without imports beyond the standard library, so the command line can read it before
    pyyaml is known to be installed.
"""

from dataclasses import dataclass

SIMULATION = "simulatie"     # runs as pytest against the simulated Oradio: every pytest test
REAL_ORADIO = "oradio"       # runs the checks from the catalogue on a real Oradio over SSH


@dataclass(frozen=True)
class Suite:
    """What makes a suite different."""
    title: str                # in the terminal
    where: str                # SIMULATION or REAL_ORADIO: which runner runs it
    role: str = "tester"      # who answers the questions; asked for the report
    requires_release: bool = False  # SW-01: the Oradio runs a release, and the tests come from that tag


# Every suite, by the name used in the catalogue, on the command line and in the report.
SUITES: dict[str, Suite] = {
    "regressie": Suite("Regressietest", SIMULATION),
    "functioneel": Suite("Functionele test", REAL_ORADIO),
    "eindcontrole": Suite("Eindcontrole", REAL_ORADIO, role="productiemedewerker", requires_release=True),
}
ON_ORADIO = tuple(name for name, s in SUITES.items() if s.where == REAL_ORADIO)
ON_SIMULATION = tuple(name for name, s in SUITES.items() if s.where == SIMULATION)
