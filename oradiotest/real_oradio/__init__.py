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

    Runs on the test computer: Linux, macOS or Windows with WSL (Python 3.11+ and ssh); not in a
    plain Windows command prompt. Checks an Oradio4 over SSH with only what is already on the
    Oradio: oradio.log, journalctl, systemctl, vcgencmd, findmnt, lsblk, df, dd, amixer, mpc, nmcli,
    speaker-test, aplay, pinctrl and the smbus2 from the Oradio venv (read-only on I2C). Nothing is
    installed and no Oradio code is changed.

    The address comes from the config or --host (default oradio.local). With a plain .local name
    the script searches the network for all Oradios (oradio.local, oradio-2.local ...) and keeps
    the Oradio4s; other Oradios are named and skipped. With an IP address or another name, only
    that device is used. Either way the leds of every Oradio4 found blink, and the tester answers j
    for the Oradio to test (ID-02). Stopping is always possible with Ctrl-C, or with q as the
    answer to a question.

    Which checks run in which suite, and in which order, is in the catalogue
    (tests/catalogue/<id>.yaml), where the field herkomst says where each check comes from. Every
    outcome has a fixed check ID; the report is the common oradiotest format (JSON, txt, Excel).
    Report, log archive and music overview of a run start with the same name:
    <suite>_<serial number>_<start time>. The led pins are read on the Oradio itself
    (~/Oradio4/Main/gpio_service.py and constants.env), with this checkout as a fallback. The
    music overview uses tools/USB_Muziek2pdf.sh from this repo.

    Layout:
      oradiotest/real_oradio/   the framework: connection, choosing the Oradio, the context of the
                              run (context.py: outcomes, the tester, what checks share), commands
                              and logs on the Oradio (shell.py), the scripts that run on the Oradio
                              (on_oradio/), the base class of the checks (check.py), the plan from
                              the catalogue, the run, the report and start()
      tests/real_oradio/        the checks themselves, one file per subject; every file has one
                              class that inherits from Check, with methods check_<subject> the
                              catalogue points to with uitvoering: tests/real_oradio/<file>.py::<method>
    The run makes one object per check file, with the context of the run as self.ctx. A check does
    not call a method of another check file; what checks share is in self.findings.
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
