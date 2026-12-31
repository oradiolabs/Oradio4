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
@summary:       Self tests of the identity checks: software version and release (SW-01), Python version
    (SYS-02) and test wifi (NET-01).
"""

import subprocess

import pytest
from fake_check import REPO, make_check

from oradiotest.real_oradio import check_files
from oradiotest.report import INCOMPLETE, PASSED, REJECTED, SKIPPED

# ---------- Software version and commit (SW-01) ----------


@pytest.mark.check("TST-14")
@pytest.mark.parametrize("gitinfo, commit", [
    ("Branch 'main' @ 540c006", "540c006"),
    ("Release 'v4.0.0-3-g540c006'", "540c006"),
    ("Release 'v9.9.9-bestaat-niet'", ""),
    ("", ""),
], ids=["branch", "na-tag", "onbekende-tag", "leeg"])
def test_software_commit(gitinfo, commit):
    assert check_files.module("identity").software_commit(gitinfo) == commit


@pytest.mark.check("TST-15")
@pytest.mark.parametrize("suite, gitinfo, checkout, expected", [
    ("acceptance", "Release 'v4.0.0'", ("v4.0.0", True), PASSED),
    ("acceptance", "Branch 'main' @ 540c006", ("v4.0.0", True), REJECTED),
    ("acceptance", "Release 'v4.0.0-3-g540c006'", ("v4.0.0", True), REJECTED),
    ("acceptance", "Release 'main-build'", ("main-build", True), REJECTED),
    ("acceptance", "Release 'v4.0.0'", ("", True), INCOMPLETE),
    ("acceptance", "Release 'v4.0.0'", ("v4.1.0", True), INCOMPLETE),
    ("acceptance", "Release 'v4.0.0'", ("v4.0.0", False), INCOMPLETE),
    ("functional", "Branch 'main' @ 540c006", ("", True), PASSED),
], ids=["release", "branch", "na-tag", "laatste-main", "tests-zonder-tag", "tests-andere-tag", "tests-gewijzigd",
        "functional-main"])
def test_software_version(monkeypatch, suite, gitinfo, checkout, expected):
    identity = check_files.module("identity")
    monkeypatch.setattr(identity, "git_info", lambda repo: {"versie": "main", "commit": "1234abc"})
    monkeypatch.setattr(identity, "checkout_tag", lambda repo: checkout)
    check = make_check()
    check.ctx.suite = suite
    check.ctx.run_data["softwareversie"] = f"2026-12-06 ({gitinfo})"
    check.check_objects["identity"].software_gitinfo = gitinfo
    check.ctx.findings.software_commit = "540c006"
    check.check_objects["identity"].check_software_version()
    step = check.ctx.outcomes["Softwareversie"]
    assert step["status"] == expected, step.get("reden")
    assert step["commit"] == "540c006"
    if suite == "functional":
        # Tests of another commit than the software: in the report, does not reject
        assert "tests van commit 1234abc" in step["opmerking"]


@pytest.mark.check("TST-15")
@pytest.mark.parametrize("suite, expected", [("acceptance", INCOMPLETE), ("functional", PASSED)])
def test_software_version_deviating_settings(monkeypatch, suite, expected):
    """Settings changed with --config: a suite that requires a release is incomplete, another
    suite names them in the report."""
    identity = check_files.module("identity")
    monkeypatch.setattr(identity, "git_info", lambda repo: {"versie": "main", "commit": "540c006"})
    monkeypatch.setattr(identity, "checkout_tag", lambda repo: ("v4.0.0", True))
    check = make_check()
    check.ctx.suite = suite
    check.ctx.run_data["softwareversie"] = "2026-12-06 (Release 'v4.0.0')"
    check.ctx.run_data["afwijkende_instellingen"] = ["usb.read_test"]
    check.check_objects["identity"].software_gitinfo = "Release 'v4.0.0'"
    check.ctx.findings.software_commit = "540c006"
    check.check_objects["identity"].check_software_version()
    step = check.ctx.outcomes["Softwareversie"]
    assert step["status"] == expected, step.get("reden")
    assert step["afwijkende_instellingen"] == ["usb.read_test"]
    assert "usb.read_test" in str(step.get("reden") if suite == "acceptance" else step["opmerking"])


@pytest.mark.check("TST-15")
def test_software_version_unreadable():
    check = make_check()
    check.ctx.suite = "functional"
    check.ctx.run_data["softwareversie"] = "ongeldig"
    check.check_objects["identity"].check_software_version()
    assert check.ctx.outcomes["Softwareversie"]["status"] == INCOMPLETE


@pytest.mark.check("TST-15")
def test_checkout_tag(tmp_path):
    def git(*args):
        subprocess.run(["git", "-C", str(tmp_path), *args], check=True, capture_output=True)
    git("init", "-q")
    git("config", "user.email", "test@oradio")
    git("config", "user.name", "test")
    (tmp_path / "a.txt").write_text("1", encoding="utf-8")
    git("add", "a.txt")
    git("commit", "-q", "-m", "1")
    git("tag", "v4.0.0")
    checkout_tag = check_files.module("identity").checkout_tag
    assert checkout_tag(tmp_path) == ("v4.0.0", True)
    (tmp_path / "a.txt").write_text("2", encoding="utf-8")
    assert checkout_tag(tmp_path) == ("v4.0.0", False)    # local change
    git("commit", "-q", "-am", "2")
    assert checkout_tag(tmp_path) == ("", True)           # a commit after the tag
    git("tag", "main-build")
    assert checkout_tag(tmp_path) == ("", True)           # not a version tag
    git("tag", "v4.0.1")
    assert checkout_tag(tmp_path) == ("v4.0.1", True)     # both tags on one commit


@pytest.mark.check("TST-29")
@pytest.mark.parametrize("on_oradio, expected", [
    (None, INCOMPLETE),
    ("{same}", PASSED),
    ("{minor}.99", PASSED),
    ("3.99.0", REJECTED),
    ("", REJECTED),
], ids=["niet-gelezen", "gelijk", "andere-patch", "andere-minor", "onleesbaar"])
def test_python_version(on_oradio, expected):
    same = (REPO / ".python-version").read_text(encoding="utf-8").strip()
    minor = check_files.module("identity").minor_version(same)
    check = make_check()
    check.ctx.findings.python_on_device = None if on_oradio is None else on_oradio.format(same=same, minor=minor)
    check.check_objects["identity"].check_python()
    step = check.ctx.outcomes["Python"]
    assert step["status"] == expected, step.get("reden")


@pytest.mark.check("TST-30")
@pytest.mark.parametrize("ssid, remove, active, expected", [
    ("Oradio", False, "Oradio", PASSED),
    ("Oradio", False, "Buren", REJECTED),
    ("Oradio", False, "", REJECTED),
    ("", False, "Oradio", SKIPPED),
    ("", True, "Oradio", INCOMPLETE),
], ids=["testwifi", "ander-netwerk", "geen-netwerk", "niet-ingesteld", "verwijderen-zonder-ssid"])
def test_test_wifi(ssid, remove, active, expected):
    check = make_check(test_wifi_ssid=ssid, remove_test_wifi=remove)
    check.check_objects["identity"].test_wifi_check(active)
    assert check.ctx.outcomes["Testwifi"]["status"] == expected
