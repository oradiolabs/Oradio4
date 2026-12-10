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
      oradiotest/real_oradio/   the framework: connection, choosing the Oradio, base (outcome,
                              questions, logs), the plan from the catalogue, the run, report and start()
      tests/real_oradio/        the checks themselves, one file per subject; every file has a class
                              with methods the catalogue points to with
                              uitvoering: tests/real_oradio/<file>.py::<method>
    OradioRun is the framework plus all classes from tests/real_oradio/ together. A check uses the
    framework through self; it does not call a method of another check file (what checks share is
    declared in Base, see oradiotest/README.md).
"""

import importlib.util
import sys
from functools import cache

from oradiotest import device  # noqa: F401  (the self tests use ro.device)
from oradiotest.real_oradio.base import Base
from oradiotest.real_oradio.config import DEFAULT_CONFIG, REPO  # noqa: F401
from oradiotest.report import INCOMPLETE, PASSED, REJECTED, SKIPPED  # noqa: F401
from oradiotest.real_oradio.plan import (  # noqa: F401
    check_id,
    checks,
    checks_of,
    expected_checks,
    in_suite,
    plan,
    outcome_ids,
    titles,
)
from oradiotest.real_oradio.run import Run, start  # noqa: F401
from oradiotest.real_oradio.connection import (  # noqa: F401
    BLINK_SH,
    PROBE_SH,
    Aborted,
    NotChosen,
    Oradio,
    blink_script,
    resolve_address,
    resolve_all,
    sort_probes,
)

CHECKS = REPO / "tests" / "real_oradio"


@cache
def modules() -> dict:
    """Every file in tests/real_oradio/ as a module (name: oradiotest_checks.<file>), loaded once,
    on first use: an error in one check file then stops the run, not every import of this package."""
    result = {}
    for path in sorted(CHECKS.glob("*.py")):
        if path.name.startswith("_"):
            continue
        name = f"oradiotest_checks.{path.stem}"
        spec = importlib.util.spec_from_file_location(name, path)
        assert spec is not None and spec.loader is not None, path
        module_ = importlib.util.module_from_spec(spec)
        sys.modules[name] = module_
        spec.loader.exec_module(module_)
        result[path.stem] = module_
    return result


def module(name: str):
    """A check file from tests/real_oradio/, for example module("volume")."""
    return modules()[name]


def _classes(m) -> list[type]:
    """The check classes of a check file: defined there and inheriting from Base (a file may also
    hold helper classes, such as KnobWatch in volume.py)."""
    return [k for k in vars(m).values()
            if isinstance(k, type) and k.__module__ == m.__name__ and issubclass(k, Base)]


@cache
def oradio_run_class() -> type:
    """The framework plus all classes from tests/real_oradio/, built once on first use."""
    # Run brings Choosing and Base along; every check class inherits from Base as well
    return type("OradioRun", (Run, *[k for m in modules().values() for k in _classes(m)]),
                {"__doc__": "The framework plus all checks from tests/real_oradio/."})


def __getattr__(name: str):
    """OradioRun and MODULES are built on first use (PEP 562), not on import."""
    if name == "OradioRun":
        return oradio_run_class()
    if name == "MODULES":
        return modules()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
