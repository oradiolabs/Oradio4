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
@summary:       oradiotest: one test library for the regression test, the functional test and the acceptance test.

        python -m oradiotest run --suite regression
        python -m oradiotest run --suite functional  --host oradio.local
        python -m oradiotest run --suite acceptance --host oradio.local
        python -m oradiotest compare reports/*.json [--format xlsx --out comparison.xlsx]
"""

import argparse
import glob
import importlib.util
import json
import os
import platform
import subprocess
import sys
import tempfile
from pathlib import Path

from oradiotest import suites

REPO = Path(__file__).resolve().parent.parent

# The unit tests run as part of the regression test, each in a process of its own
UNIT_TESTS = sorted(f"tests/unit/{p.name}" for p in (REPO / "tests" / "unit").glob("test_*.py"))


def run_regression(args) -> int:
    """
    Run tests/simulated_oradio and tests/self_test in one pytest process, and every file in tests/unit/ in
    a process of its own (those files put stubs in sys.modules). Every process writes a part;
    the parts make one report.
    """
    from oradiotest.report import PASSED  # pylint: disable=import-outside-toplevel

    reports = Path(args.reports or "reports")
    reports.mkdir(parents=True, exist_ok=True)
    coverage = importlib.util.find_spec("pytest_cov") is not None
    if not coverage:
        print("pytest-cov niet geïnstalleerd: geen coverage-rapport")

    # The parts go in a temporary folder that is removed afterwards, also when the run stops halfway
    with tempfile.TemporaryDirectory(prefix="oradiotest-parts-") as temporary:
        exitcodes = _run_groups(Path(temporary), args.verbose, coverage)
        if coverage:
            _coverage_reports(reports)
        report = _regression_report(Path(temporary), args.suite)
    path = report.write(reports)
    print(f"\nRapport: {path}\nEindstatus: {report.final_status.upper()}")
    # pytest exit code 5 = no tests collected; any other failure counts
    return 0 if all(c in (0, 5) for c in exitcodes) and report.final_status == PASSED else 1


def _run_groups(parts_folder: Path, verbose: bool, coverage: bool) -> list[int]:
    """Run each group of tests in a pytest process of its own; each writes its part. Returns the exit codes."""
    groups = [["tests/simulated_oradio", "tests/self_test"]] + [[u] for u in UNIT_TESTS]
    exitcodes = []
    for nr, group in enumerate(groups):
        # -Xfrozen_modules=off: a debugger (Eclipse/PyDev, VS Code) can then set breakpoints in
        # the standard library too, and does not warn about frozen modules.
        command = [sys.executable, "-Xfrozen_modules=off", "-m", "pytest", "-p", "oradiotest.pytest_plugin", *group,
                   "--oradiotest-part", str(parts_folder / f"{nr}.json"),
                   "-q", "-rA" if verbose else "-rfE", "-p", "no:cacheprovider"]
        if coverage:
            command += ["--cov=Main", "--cov-report="] + (["--cov-append"] if nr else [])
        print(f"\n=== {' '.join(group)} ===", flush=True)
        exitcodes.append(subprocess.run(command, cwd=REPO, check=False).returncode)
    return exitcodes


def _coverage_reports(reports: Path) -> None:
    """Coverage of Main/: on screen, as XML and as Markdown (for the summary in GitHub Actions)."""
    subprocess.run([sys.executable, "-m", "coverage", "report", "--skip-covered", "--sort=cover"],
                   cwd=REPO, check=False)
    subprocess.run([sys.executable, "-m", "coverage", "xml", "-o", str(reports / "coverage.xml")],
                   cwd=REPO, check=False, capture_output=True)
    markdown = subprocess.run([sys.executable, "-m", "coverage", "report", "--format=markdown",
                               "--sort=cover"], cwd=REPO, check=False, capture_output=True, text=True)
    (reports / "coverage.md").write_text(markdown.stdout, encoding="utf-8")


def _regression_report(parts_folder: Path, suite: str):
    """One report from the parts the pytest processes wrote: per check ID the counted tests."""
    # pylint: disable-next=import-outside-toplevel
    from oradiotest.report import (
        INCOMPLETE,
        PASSED,
        REJECTED,
        SKIPPED,
        Report,
        git_info,
    )

    report = Report(
        suite=suite, software=git_info(REPO),
        device={"serienummer": "simulatie", "hardware": "Oradio4 (mocks)",
                "python": platform.python_version()},
        interaction="mocks",
        tested_by="GitHub Actions" if os.environ.get("GITHUB_ACTIONS") == "true" else platform.node())
    for part in sorted(parts_folder.glob("*.json")):
        for check_id, u in sorted(json.loads(part.read_text(encoding="utf-8")).items()):
            status = (REJECTED if u["afgekeurd"] else INCOMPLETE if u.get("onvolledig")
                      else PASSED if u["geslaagd"] else SKIPPED)
            evidence = {k: u.get(k, 0) for k in ("tests", "geslaagd", "afgekeurd", "onvolledig", "overgeslagen")}
            if u["fouten"]:
                evidence["details"] = u["fouten"]          # full pytest output, in the JSON only
            report.check(check_id, u["titel"], status, duration_s=round(u["duur_s"], 2),
                         evidence=evidence, remark="\n".join(u.get("kort", [])))
    return report


def run_on_oradio(args) -> int:
    """A suite on a real Oradio4 (see oradiotest/real_oradio/ and tests/real_oradio/)."""
    # pylint: disable=import-outside-toplevel
    try:
        from oradiotest.catalogue import InvalidCheck
        from oradiotest.real_oradio.plan import checks
        from oradiotest.real_oradio.run import start
        checks()   # loads and validates the catalogue, before the tester is asked anything
    except ModuleNotFoundError as e:
        package = {"yaml": "pyyaml"}.get(e.name or "", e.name)
        print(f"Python-pakket {package} ontbreekt. Installeer eerst: pip install openpyxl pyyaml")
        return 1
    except InvalidCheck as e:
        print(f"De catalogus (tests/catalogue/) klopt niet: {e}")
        return 1
    return start(args, args.suite)


def compare(args) -> int:
    """python -m oradiotest compare: a table of several reports, as Markdown or Excel."""
    from oradiotest.compare import as_excel, as_markdown, table  # pylint: disable=import-outside-toplevel
    paths = [Path(p) for pattern in args.reports for p in glob.glob(pattern)]
    if not paths:
        print("Geen rapporten gevonden")
        return 1
    headers, rows = table(paths)
    if args.format == "xlsx":
        out = Path(args.out or "comparison.xlsx")
        as_excel(headers, rows, out)
        print(f"Vergelijking: {out}")
    else:
        text = as_markdown(headers, rows)
        if args.out:
            Path(args.out).write_text(text, encoding="utf-8")
        print(text)
    return 0


def main() -> int:
    """The command line: run, compare or defaults."""
    # Windows console: no crash on characters the code page does not know
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
    parser = argparse.ArgumentParser(prog="python -m oradiotest")
    sub = parser.add_subparsers(dest="command", required=True)

    run = sub.add_parser("run", help="Run a suite")
    run.add_argument("--suite", required=True, choices=list(suites.SUITES),
                     help=f"{', '.join(suites.ON_SIMULATION)} runs on the simulation, "
                          f"{' and '.join(suites.ON_ORADIO)} on a real Oradio")
    run.add_argument("--host", help="Address of the Oradio (default: host from tester.json, else oradio.local)")
    run.add_argument("--user", help="SSH user (default: ssh_user from tester.json, else pi)")
    run.add_argument("--config", help="On a real Oradio: settings that deviate on purpose from the shared"
                                      " ones; the report names them, and a suite that requires a release"
                                      " is then incomplete")
    run.add_argument("--reports", help="Folder for the reports (default: report_folder from tester.json,"
                                       " else reports)")
    run.add_argument("--only", nargs="*", help="On a real Oradio: of the checks with steps, only these IDs")
    run.add_argument("--verbose", action="store_true", help="On the simulation: show every test")

    cmp_ = sub.add_parser("compare", help="Compare reports")
    cmp_.add_argument("reports", nargs="+", help="JSON reports (wildcards allowed)")
    cmp_.add_argument("--format", choices=["md", "xlsx"], default="md")
    cmp_.add_argument("--out", help="Write to this file")

    sub.add_parser("defaults", help="Show every shared setting with its value")

    args = parser.parse_args()
    if args.command == "compare":
        return compare(args)
    if args.command == "defaults":
        from oradiotest.real_oradio.config import DEFAULT_CONFIG  # pylint: disable=import-outside-toplevel
        print(json.dumps(DEFAULT_CONFIG, indent=2, ensure_ascii=False))
        return 0

    on_simulation = suites.SUITES[args.suite].where == suites.SIMULATION
    return run_regression(args) if on_simulation else run_on_oradio(args)


if __name__ == "__main__":
    sys.exit(main())
