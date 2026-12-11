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
@summary:       On a real Oradio: the framework for the acceptance test and the functional test of the Oradio4.

    Started with:
        python -m oradiotest run --suite eindcontrole [--host oradio.local]
        python -m oradiotest run --suite functioneel  [--host oradio.local]

    It checks an Oradio4 over SSH with only what is already on the Oradio; nothing is installed and
    no Oradio code is changed. What runs, in which order and why is in the catalogue
    (tests/catalogue/); how the framework is built (the context of a run, the checks, the scripts on
    the Oradio, the report) is in oradiotest/README.md. This package exports what the run and the
    self tests use.
"""

from oradiotest import device  # noqa: F401  (the self tests use ro.device)
from oradiotest.real_oradio.check import Check  # noqa: F401
from oradiotest.real_oradio.check_files import (  # noqa: F401
    CHECKS,
    check_class,
    check_classes,
    check_objects,
    entry_points,
    module,
    modules,
)
from oradiotest.real_oradio.config import DEFAULT_CONFIG, REPO  # noqa: F401
from oradiotest.real_oradio.connection import (  # noqa: F401
    PROBE_SH,
    Aborted,
    NotChosen,
    Oradio,
    blink_script,
    resolve_address,
    resolve_all,
    sort_probes,
)
from oradiotest.real_oradio.context import RunContext  # noqa: F401
from oradiotest.real_oradio.plan import (  # noqa: F401
    check_id,
    checks,
    checks_of,
    expected_checks,
    in_suite,
    outcome_ids,
    plan,
    titles,
)
from oradiotest.real_oradio.run import Run, start  # noqa: F401
from oradiotest.report import INCOMPLETE, PASSED, REJECTED, SKIPPED  # noqa: F401
