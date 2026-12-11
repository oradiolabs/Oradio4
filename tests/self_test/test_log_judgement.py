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
@summary:       Self tests of how the log checks judge (LOG-01, LOG-02): rejecting, known and unknown
    messages, and the file of log messages.
"""


import pytest
from fake_check import fake, make_check

from oradiotest import catalogue
from oradiotest.report import PASSED, REJECTED


@pytest.mark.check("TST-08")
def test_log_judgement(monkeypatch):
    # A FAT error (level err) in the system log rejects, also in other case (afkeuren in
    # tests/log_messages.yaml)
    check = make_check()
    check.check_objects["logs"].classify_logs("Logs bij opstart", ["fat-fs (sda1): error, invalid access to FAT"], [])
    assert check.ctx.outcomes["Logs bij opstart"]["status"] == REJECTED

    # Every Oradio ERROR rejects, unless allowed
    check = make_check()
    check.check_objects["logs"].classify_logs("Logs tijdens test", [], ["ERROR - mpd_control: verbinding verbroken"])
    assert check.ctx.outcomes["Logs tijdens test"]["status"] == REJECTED

    # Known noise of Raspberry Pi OS (tests/log_messages.yaml) is ignored: passed without a
    # question, and the report counts per pattern how many lines it ignored
    noise = [m["patroon"] for m in catalogue.log_messages()["systeem"]]
    check = make_check()
    monkeypatch.setattr(check.ctx.tester, "judge", lambda ask: pytest.fail(f"onverwachte vraag: {ask}"))
    check.check_objects["logs"].classify_logs("Logs bij opstart", [f"brcmfmac: {noise[-1]} 13", f"brcmfmac: {noise[-1]} 14",
                                                                   f"x {noise[0]}"], [])
    outcome = check.ctx.outcomes["Logs bij opstart"]
    assert outcome["status"] == PASSED
    assert outcome["bekende_meldingen"] == {noise[-1]: 2, noise[0]: 1}

    # A known Oradio message does not reject; it is counted the same way
    check = make_check()
    check.ctx.log_messages = {"afkeuren": [], "systeem": [],
                              "oradio": [{"patroon": "mpd_control: herstart", "reden": "test"}]}
    check.check_objects["logs"].classify_logs("Logs bij opstart", [], ["ERROR - mpd_control: herstart na update"])
    outcome = check.ctx.outcomes["Logs bij opstart"]
    assert outcome["status"] == PASSED and outcome["bekende_meldingen"] == {"mpd_control: herstart": 1}

    # An unknown message goes to the tester; their 'no' rejects
    check = make_check()
    monkeypatch.setattr(check.ctx.tester, "judge", lambda ask: False)
    check.check_objects["logs"].classify_logs("Logs bij opstart", ["iets onbekends"], [])
    assert check.ctx.outcomes["Logs bij opstart"]["status"] == REJECTED


@pytest.mark.check("TST-08")
@pytest.mark.parametrize("start, since, remark", [
    (1764800000, "--since @1764800000", None),
    (0, "-b", "begin van de knoppentest (BTN-01) niet vastgelegd"),
], ids=["vanaf-knoppentest", "zonder-knoppentest"])
def test_logs_during_test_from(start, since, remark):
    # LOG-02 reads from the start of the buttons test; without it the report says what was read
    check = make_check()
    check.ctx.findings.buttons_start_epoch = start
    check.check_objects["logs"].check_logs_during_test()
    assert f"journalctl -p err {since} " in fake(check).scripts[0]
    outcome = check.ctx.outcomes["Logs tijdens test"]
    assert outcome["status"] == PASSED
    assert (remark in outcome["opmerking"]) if remark else "opmerking" not in outcome


@pytest.mark.check("TST-35")
def test_log_messages_valid():
    """Every log message has a pattern and a reason, and every pattern is in the file once."""
    messages = catalogue.log_messages()
    assert messages["afkeuren"], "geen afkeurpatronen"
    assert messages["systeem"], "geen bekende systeemmeldingen"


@pytest.mark.check("TST-35")
@pytest.mark.parametrize("text, error", [
    ("systeem: []\noradio: []\n", "precies de blokken"),
    ("afkeuren: []\nsysteem:\n  - patroon: x\noradio: []\n", "precies patroon en reden"),
    ("afkeuren: []\nsysteem:\n  - {patroon: x, reden: ' '}\noradio: []\n", "niet leeg"),
    ("afkeuren: []\nsysteem:\n  - {patroon: x, reden: a, waarom: b}\noradio: []\n", "precies patroon en reden"),
    ("afkeuren: []\nsysteem:\n  - {patroon: Abc, reden: a}\noradio:\n  - {patroon: abc, reden: b}\n", "staat er al"),
    ("afkeuren:\n  - {patroon: FAT-fs, reden: a}\nsysteem:\n  - {patroon: fat-fs, reden: b}\noradio: []\n", "staat er al"),
], ids=["blok-ontbreekt", "geen-reden", "lege-reden", "onbekend-veld", "dubbel", "afkeuren-en-bekend"])
def test_log_messages_invalid(tmp_path, text, error):
    path = tmp_path / "messages.yaml"
    path.write_text(text, encoding="utf-8")
    with pytest.raises(catalogue.InvalidCheck, match=error):
        catalogue.log_messages(path)
