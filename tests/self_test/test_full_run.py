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
@summary:       Regression test of the framework in oradiotest/real_oradio/ and the checks in tests/real_oradio/: a
    full run of the functional test and the acceptance test against a fake Oradio, without hardware.

    The fake Oradio is a fake ssh (fake_oradio/bin/) that runs every command locally, with a home
    folder that looks like an Oradio (~/Oradio4/Main, constants.env, logging/oradio.log) and fake
    versions of the commands the checks use (amixer, lsblk, dd, systemctl, ...), the same fake
    program as the simulation (oradiotest/simulated_oradio/bin/_fake.py). The version file
    (/var/log/oradio_sw_version.log, written by the test) and the stick (/media/oradio, from
    fake_oradio/root/) are inside the fake Oradio, so the test does not depend on what is on the
    computer that runs it. The tester is played with fixed answers.

    What this test catches: bugs in the script itself (a wrong path, a missing import, a method that
    no longer exists after a move). Otherwise those only show on a real Oradio. Whether the Oradio is
    good is not tested: on the fake Oradio part of the checks is rejected or incomplete, as it should.
"""

import argparse
import importlib.util
import json
import os
import re
import shutil
import stat
import sys
import time
from pathlib import Path

import pytest

from oradiotest.real_oradio import check_files, context, shell
from oradiotest.real_oradio import plan as plan_module
from oradiotest.real_oradio import run as run_module
from oradiotest.real_oradio.config import DEFAULT_CONFIG, merge_config
from oradiotest.report import PASSED, SKIPPED

REPO = Path(__file__).resolve().parents[2]
FAKE = Path(__file__).with_name("fake_oradio")
SOURCES = ("Main/gpio_service.py", "Main/volume_control.py", "Main/backlight_service.py")


def _fake_commands() -> tuple[str, ...]:
    spec = importlib.util.spec_from_file_location(
        "oradiotest_fake", REPO / "oradiotest" / "simulated_oradio" / "bin" / "_fake.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.COMMANDS


def _fake_oradio(folder: Path) -> Path:
    """Build the fake Oradio in folder: bin/ with the fake commands and home/ with ~/Oradio4.
    The commands are the fake program of the simulation (oradiotest/simulated_oradio/bin/_fake.py), the
    same answers as in the regression test; only ssh and python3 are the fake Oradio's own."""
    bin_ = folder / "bin"
    bin_.mkdir(parents=True)
    fake = REPO / "oradiotest" / "simulated_oradio" / "bin" / "_fake.py"
    for command in _fake_commands():
        target = bin_ / command
        target.write_text(f'#!/bin/sh\nexec "${{ORADIOTEST_PYTHON:-python3}}" "{fake}" {command} "$@"\n',
                          encoding="utf-8")
        target.chmod(0o755)
    for source in (FAKE / "bin").iterdir():
        target = bin_ / source.name
        # Without \r (a checkout on Windows) and executable (git on Windows does not keep that)
        target.write_bytes(source.read_bytes().replace(b"\r\n", b"\n"))
        target.chmod(target.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    # Files outside the home folder: the stick and the version file (the fake ssh points to them).
    # The version file is written here: a folder var/ is in the .gitignore of the repo.
    shutil.copytree(FAKE / "root", folder / "root")
    version = folder / "root" / "var" / "log" / "oradio_sw_version.log"
    version.parent.mkdir(parents=True)
    version.write_text('{"dtstamp":"2026-11-30-10-00","gitinfo":"Release \'v4.0.0\'"}', encoding="utf-8")
    oradio4 = folder / "home" / "Oradio4"
    (oradio4 / "Main").mkdir(parents=True)
    (oradio4 / "logging").mkdir()
    (oradio4 / "logging" / "oradio.log").write_text("", encoding="utf-8")
    for file in (*SOURCES, "constants.env"):
        shutil.copy(REPO / file, oradio4 / file)
    # The Python of the Oradio venv, with the fake smbus2 from the simulation
    venv = folder / "home" / ".venv" / "bin"
    venv.mkdir(parents=True)
    (venv / "python3").write_text(
        f'#!/bin/bash\nPYTHONPATH="{REPO / "oradiotest" / "simulated_oradio" / "modules"}" exec "{sys.executable}" "$@"\n',
        encoding="utf-8")
    (venv / "python3").chmod(0o755)
    (folder / "log").write_text("", encoding="utf-8")
    return bin_


class FakeTester:
    """Plays the tester: a fixed answer to every question, and all questions kept."""
    ANSWERS = [
        (r"'Front Left'", "l"),
        (r"'Front Right'", "r"),
        (r"Klonk de EERSTE toon", "j"),
        (r"Wifi-netwerk \(SSID\) van de klant", "Klantnet"),
        (r"Wachtwoord van 'Klantnet'", "geheim123"),
        (r"Oradio Identifier", "TEST-ORADIO"),
        (r"\[p=", "t"),        # RMS environment: test
        (r"\[a=", "m"),        # retention: last month
        (r"Naam van de", "Testrobot"),
        (r"\[j/n(/h)?/q\]", "j"),   # the question of a step also takes h (herhaal)
    ]
    MAX_QUESTIONS = 200   # a question that keeps coming back fails the test instead of hanging it

    def __init__(self):
        self.questions: list[str] = []
        self.ran: list[str] = []   # the code of the plan that really ran (filled by _run)

    def __call__(self, prompt: str, secret: bool = False) -> str:
        self.questions.append(prompt)
        if len(self.questions) > self.MAX_QUESTIONS:
            raise EOFError(f"meer dan {self.MAX_QUESTIONS} vragen; de laatste: {prompt!r}")
        for pattern, answer in self.ANSWERS:
            if re.search(pattern, prompt):
                return answer
        return ""   # Enter


def _run(tmp_path, monkeypatch, suite: str) -> tuple[dict, FakeTester]:  # pylint: disable=too-many-locals
    bin_ = _fake_oradio(tmp_path / "oradio")
    monkeypatch.setenv("FAKE_ORADIO", str(tmp_path / "oradio"))
    monkeypatch.setenv("FAKE_PYTHON", sys.executable)
    monkeypatch.setenv("FAKE_PY_VERSION", (REPO / ".python-version").read_text(encoding="utf-8").strip())
    monkeypatch.setenv("PATH", f"{bin_}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("ORADIO_SSH_PW", "x")
    # The tester's own settings: none (test wifi empty). The shared settings faster, as part of the
    # test setup and not with --config: that would be a deviation, and SW-01 incomplete.
    tester_json = tmp_path / "tester.json"
    tester_json.write_text("{}", encoding="utf-8")
    monkeypatch.setenv("ORADIOTEST_TESTER_CONFIG", str(tester_json))
    faster, _ = merge_config(DEFAULT_CONFIG, {
        "rms": {"automatic": False}, "volume": {"timeout_s": 1}, "fresh_start_timeout_s": 10,
        "test_wifi_return_timeout_s": 3, "music_overview": {"enabled": False}})
    monkeypatch.setattr(run_module, "DEFAULT_CONFIG", faster)

    tester = FakeTester()
    # Every place that asks the tester something reads through read_line
    for module in (context, run_module, check_files.module("handover")):
        monkeypatch.setattr(module, "read_line", tester)
    # On the fake Oradio most log messages never appear: do not wait the full time
    original = shell.OradioShell.wait_for_log
    monkeypatch.setattr(shell.OradioShell, "wait_for_log",
                        lambda self, patterns, since, timeout: original(self, patterns, since, min(timeout, 0.3)))
    # The fake Oradio does not restart: do not wait the full time for a restart
    restart = run_module.TestcaseOradio.wait_for_restart
    monkeypatch.setattr(run_module.TestcaseOradio, "wait_for_restart",
                        lambda self, before, within: restart(self, before, min(within, 0.3)))
    # No need to wait for the tester or the sensor here: every pause short
    sleep = time.sleep
    monkeypatch.setattr(time, "sleep", lambda s: sleep(min(s, 0.05)))
    # The acceptance test runs from the tag of the release: here the checkout plays that tag
    monkeypatch.setattr(check_files.module("identity"), "checkout_tag", lambda repo: ("v4.0.0", True))
    # Run the handover also when not everything passed (on the fake Oradio it never does)
    monkeypatch.setattr(run_module, "after_passed_test", frozenset)

    # Keep track of which code of the plan really ran
    tester.ran = []
    for _, kind, method in plan_module.plan(suite, None):
        if kind == "code":
            # Bind the original method when the spy is made, not when it is called
            # The check class that defines it; the run makes its objects after this patch
            owner = next(k for k in check_files.check_classes().values() if callable(getattr(k, method, None)))

            def spy(self, *a, _m=method, _f=getattr(owner, method), **k):  # noqa: B008
                tester.ran.append(_m)
                return _f(self, *a, **k)
            monkeypatch.setattr(owner, method, spy)

    reports = tmp_path / "reports"
    args = argparse.Namespace(host="127.0.0.1", config=None, user=None,
                              reports=str(reports), only=None)
    run_module.start(args, suite)
    [path] = reports.glob(f"{suite}_*.json")
    return json.loads(path.read_text(encoding="utf-8")), tester


@pytest.mark.parametrize("suite", ["functional", "acceptance"])
@pytest.mark.check("TST-23")
def test_full_run(tmp_path, monkeypatch, suite):
    report, tester = _run(tmp_path, monkeypatch, suite)
    checks = report["checks"]

    # The run was not aborted, all code from the plan ran (choosing the Oradio and the run
    # itself are not part of it), and every check with steps has an outcome
    assert "afgebroken" not in report["extra"], report["extra"]["afgebroken"]
    plan = plan_module.plan(suite, None)
    code = [m for _, kind, m in plan if kind == "code"]
    assert tester.ran == code, f"niet gedraaid: {[m for m in code if m not in tester.ran]}"
    steps = {c["id"] for _, kind, c in plan if kind == "stappen"}
    assert steps - set(checks) == set(), f"geen uitslag voor: {sorted(steps - set(checks))}"

    # Every check of the run is in the report, also the checks of the framework itself
    expected = {c["id"] for c in plan_module.expected_checks(suite)}
    assert expected - set(checks) == set(), f"niet in het rapport: {sorted(expected - set(checks))}"
    for cid in ("CON-01", "CON-02", "RUN-01"):
        assert checks[cid]["status"] == PASSED, f"{cid}: {checks[cid]}"
    # Off in the config: skipped with a reason (test_wifi_ssid is empty here)
    assert checks["NET-01"]["status"] == SKIPPED and "test_wifi_ssid" in checks["NET-01"]["opmerking"]

    # No check incomplete because of a bug in the script, or without an outcome from the code
    errors = {cid: c["opmerking"] for cid, c in checks.items()
              if "fout in het script" in json.dumps(c) or "geen uitslag vastgelegd" in json.dumps(c)}
    assert not errors, "\n".join(f"{cid}: {remark}" for cid, remark in errors.items())

    # The parts that must always work also work on the fake Oradio
    for cid in ("ID-01", "ID-02", "ID-03", "SW-01", "SYS-02"):
        assert checks[cid]["status"] == PASSED, f"{cid}: {checks[cid]}"
    if suite == "acceptance":
        assert any("Oradio Identifier" in v for v in tester.questions), "de oplevering is niet gedraaid"
        assert "geheim123" not in json.dumps(report), "wachtwoord van de klantwifi in het rapport"
