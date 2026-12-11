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
@summary:       Self tests of the run as a whole: the order of the last checks, a complete report also
    when stopped, and follow-up questions.
"""

from types import SimpleNamespace

import pytest
from fake_check import make_check

from oradiotest.interaction import ConsoleInteraction
from oradiotest.real_oradio import check_files
from oradiotest.real_oradio import plan as plan_module
from oradiotest.real_oradio.connection import (
    Aborted,
)
from oradiotest.real_oradio.plan import after_passed_test
from oradiotest.report import INCOMPLETE, PASSED, REJECTED, SKIPPED


@pytest.mark.check("TST-26")
@pytest.mark.parametrize("suite", ["functioneel", "eindcontrole"])
def test_logs_after_all_checks(suite):
    names = [w if kind == "code" else w["id"] for _, kind, w in plan_module.plan(suite)]
    at_end = {"check_logs_during_test", "check_no_crash", "check_system_after_test"}   # LOG-02, LOG-03, SYS-01
    logs = min(names.index(m) for m in at_end)
    after = [n for n in names[logs + 1:] if n not in after_passed_test() and n not in at_end]
    assert not after, f"na de logs en het systeem na de test: {after}"
    if suite == "eindcontrole":
        assert names[-1] == "check_handover", "de oplevering hoort als allerlaatste"


@pytest.mark.check("TST-27")
@pytest.mark.parametrize("situation, expected", [
    ("gestopt", {"STK-01": INCOMPLETE, "HND-01": INCOMPLETE, "RUN-01": INCOMPLETE}),
    ("niet-geslaagd", {"STK-01": INCOMPLETE, "HND-01": SKIPPED, "RUN-01": PASSED}),
])
def test_report_complete(situation, expected):
    check = make_check()
    check.ctx.args = SimpleNamespace(only=None)
    check.ctx.record_outcome("Oradio4", REJECTED, reason="test")
    if situation == "gestopt":
        check.ctx.run_data["afgebroken"] = "door testpersoon (Ctrl-C of q)"
    else:
        check.ctx.run_data["alle_stappen_uitgevoerd"] = True   # the handover did not run
    checks = check.make_report("Testrobot").checks
    assert {c["id"] for c in plan_module.expected_checks("eindcontrole")} <= set(checks)
    assert checks["ID-01"]["status"] == REJECTED   # what was recorded stays
    for cid, status in expected.items():
        assert checks[cid]["status"] == status, f"{cid}: {checks[cid]}"
        assert cid == "RUN-01" or checks[cid]["opmerking"], f"{cid} zonder reden"
    if situation == "niet-geslaagd":
        assert "geen uitslag vastgelegd" in checks["STK-01"]["opmerking"]


@pytest.mark.check("TST-27")
def test_identity_connection_lost():
    # Choosing just logged in (CON-01); losing the Oradio after that is CON-02 and stops the run
    check = make_check("ssh: connect to host 192.168.1.20 port 22: Connection refused", code=255)
    with pytest.raises(Aborted):
        check.check_objects["identity"].check_connection_identity()
    assert check.ctx.outcomes["Verbinding tijdens test"]["status"] == REJECTED
    assert "Verbinding" not in check.ctx.outcomes and "Oradio4" not in check.ctx.outcomes


@pytest.mark.check("TST-27")
def test_report_aborted_before_handover(monkeypatch):
    # Everything passed, then the Oradio is gone just before the handover: the run is not complete
    check = make_check(code=255)
    check.ctx.args = SimpleNamespace(only=None)
    monkeypatch.setattr(check, "run_code", lambda name: None)
    with pytest.raises(Aborted) as aborted:
        check.run_plan([(0, "code", "check_identity"), (990, "code", "check_handover")])
    check.ctx.run_data["afgebroken"] = str(aborted.value)   # as run() does
    checks = check.make_report("Testrobot").checks
    assert checks["CON-02"]["status"] == REJECTED
    assert checks["RUN-01"]["status"] == INCOMPLETE, checks["RUN-01"]
    for cid in ("HND-01", "HND-05"):
        assert checks[cid]["status"] == INCOMPLETE, f"{cid}: {checks[cid]}"
        assert "niet meer bereikbaar" in checks[cid]["opmerking"]


@pytest.mark.check("TST-28")
def test_speakers_follow_up(monkeypatch):
    answers = iter(["Links bleef stil", "#61", "Klonk gelijk", "#62"])
    check = make_check()
    check.ctx.tester.ui = ConsoleInteraction(user_input=lambda _: next(answers), output=lambda *_: None)
    # Channel 1 belongs left, the tester hears it right; channel 2 right as expected
    heard = iter(["r", "r"])
    monkeypatch.setattr(check.check_objects["speakers"], "play_until_answer", lambda *a: next(heard))
    monkeypatch.setattr(check.ctx.tester, "ask", lambda text: "")
    check.check_objects["speakers"].check_speakers()
    step = check.ctx.outcomes["Luidsprekers"]
    assert step["status"] == REJECTED and step["opmerking"] == "Links bleef stil" and step["issue"] == "#61"
    # Phase: n gives the same follow-up
    monkeypatch.setattr(check.check_objects["speakers"], "play_wav", lambda data, timeout: (0, ""))
    monkeypatch.setattr(check.ctx.tester, "ask", lambda text: "n")
    monkeypatch.setattr(check_files.module("speakers").time, "sleep", lambda s: None)
    check.check_objects["speakers"].check_phase()
    step = check.ctx.outcomes["Fase luidsprekers"]
    assert step["status"] == REJECTED and step["opmerking"] == "Klonk gelijk" and step["issue"] == "#62"
    # Off in the config: skipped, without a question
    check = make_check(phase_test=False)
    check.check_objects["speakers"].check_phase()
    assert check.ctx.outcomes["Fase luidsprekers"]["status"] == SKIPPED
