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
@summary:       Regression test of carrying out steps (questions, checks on the Oradio, outcome) and of the catalogue.

    A fake tester gives preset answers; a fake Oradio gives log lines and output.
"""

import pytest

from oradiotest import catalogue, testcases
from oradiotest.interaction import ConsoleInteraction, StopRequested
from oradiotest.report import INCOMPLETE, PASSED, REJECTED

# [r] = testcases.execute(...) checks that there is exactly one result; pylint sees only the
# empty list that execute() starts from and reports an unbalanced unpacking.
# pylint: disable=unbalanced-tuple-unpacking


class FakeTester(ConsoleInteraction):
    """The same interaction as in the terminal, with answers from a list; all text is kept."""

    def __init__(self, *answers: str):
        self.answers = list(answers)
        self.screen: list[str] = []
        super().__init__(user_input=self._answer, output=self.screen.append)

    def _answer(self, prompt: str) -> str:
        self.screen.append(prompt)
        return self.answers.pop(0)


class FakeOradio:
    """The Oradio for testcases.execute(): a fixed log and action result, and what was asked."""

    def __init__(self, log: list[str] | None = None, code: int = 0, output: str = ""):
        self.log, self.code, self.output = log or [], code, output
        self.actions: list[str] = []
        self.since: str | float | None = None   # from wait_for_log
        self.restart_waited: tuple | None = None   # (before, within) from wait_for_restart
        self.log_reads = self.restart_waits = 0   # how often the log was read, a restart awaited

    def now(self) -> int:
        return 1000

    def action(self, script: str) -> tuple[int, str]:
        self.actions.append(script)
        return self.code, self.output

    def wait_for_log(self, messages, since, within):  # pylint: disable=unused-argument
        self.since = since
        self.log_reads += 1
        lines = [r for r in self.log if any(m in r for m in messages)]
        return all(any(m in r for r in lines) for m in messages), lines

    restart = True   # does the Oradio come back with a new boot ID?

    def boot_id(self) -> str:
        return "boot-1"

    def wait_for_restart(self, before, within):  # pylint: disable=unused-argument
        self.restart_waited = (before, within)
        self.restart_waits += 1
        return self.restart


def case(*steps: dict, **fields) -> dict:
    return {"id": "TC-01", "titel": "Testcase", "suites": ["functional"], "stappen": list(steps), **fields}


VALUES = {"serienummer": "47b1a5c3", "softwareversie": "v4.0.0", "testwifi": "Oradio"}


@pytest.mark.check("TST-17")
def test_questions_and_answers():
    step = {"doe": "Open het scherm.", "verwacht": "Serienummer {serienummer}."}
    # j = passed
    tester = FakeTester("j")
    [r] = testcases.execute([case(step)], tester, values=VALUES)
    assert r["status"] == PASSED
    assert "   Verwacht: Serienummer 47b1a5c3." in tester.screen  # filled in with what the test read
    assert ">> Klopt dit? [j/n/h/q] " in tester.screen
    assert any(line.startswith("\033[32mGESLAAGD") and "TC-01" in line for line in tester.screen)
    # n = rejected, with what the tester saw and an issue
    [r] = testcases.execute([case(step)], FakeTester("n", "ander nummer", "#57"), values=VALUES)
    assert (r["status"], r["opmerking"], r["issue"]) == (REJECTED, "stap 1: ander nummer", "#57")
    # s does not exist: the question comes back
    [r] = testcases.execute([case(step)], FakeTester("s", "j"))
    assert r["status"] == PASSED
    # q = stop: this and the next test case incomplete
    results = testcases.execute([case(step), case(step, id="TC-02")], FakeTester("q"))
    assert [r["status"] for r in results] == [INCOMPLETE, INCOMPLETE]
    # q with raise_on_stop: the caller stops too, with what was recorded so far
    with pytest.raises(StopRequested) as stop:
        testcases.execute([case(step), case(step, id="TC-02")], FakeTester("q"), raise_on_stop=True)
    assert [r["id"] for r in stop.value.results] == ["TC-01"] and stop.value.results[0]["status"] == INCOMPLETE


@pytest.mark.check("TST-17")
def test_repeat_a_step():
    step = {"doe": "Druk op Play.", "verwacht": "Muziek."}
    # h shows the step again and asks again; only the last answer counts, the step is there once
    tester = FakeTester("h", "h", "j")
    [r] = testcases.execute([case(step)], tester)
    assert r["status"] == PASSED and len(r["stappen"]) == 1
    assert tester.screen.count("   Druk op Play.") == 3
    [r] = testcases.execute([case(step)], FakeTester("h", "n", "geen muziek", ""))
    assert (r["status"], r["opmerking"]) == (REJECTED, "stap 1: geen muziek")
    [r] = testcases.execute([case(step)], FakeTester("n", "x", ""))   # no h after an answer: n stands
    assert r["status"] == REJECTED
    # With log: the log is read again from the repeat, and only that log counts
    log_step = {**step, "log": "→ StatePlay", "vraag": "Speelt er muziek?"}
    oradio = FakeOradio(["→ StatePlay"])
    [r] = testcases.execute([case(log_step)], FakeTester("", "h", "", "j"), oradio)
    assert r["status"] == PASSED and oradio.log_reads == 2
    # With herstart: the test waits for a restart again
    restart = {**step, "herstart": True, "log": "→ StatePlay", "vraag": "Speelt er muziek?"}
    oradio = FakeOradio(["→ StatePlay"])
    [r] = testcases.execute([case(restart)], FakeTester("h", "j"), oradio)
    assert r["status"] == PASSED and oradio.restart_waits == 2 and oradio.log_reads == 2
    # A question without repeat: h is no answer there, and the tester reads why
    tester = FakeTester("h", "x", "j")
    assert tester.judge("Klopt dit?").yes
    assert tester.screen.count(">> Klopt dit? [j/n/q] ") == 3 and "   Antwoord met j, n of q." in tester.screen
    assert any(line.startswith("   Herhalen is hier niet nodig") for line in tester.screen)


@pytest.mark.check("TST-18")
def test_checks_on_the_oradio():
    log_step = {"doe": "Sluit de voeding aan.", "verwacht": "Stick ontbreekt.", "log": "→ StateUSBAbsent"}
    # Log only: the tester presses Enter, the log decides
    [r] = testcases.execute([case(log_step)], FakeTester(""), FakeOradio(["State changed: StateIdle → StateUSBAbsent"]))
    assert r["status"] == PASSED
    assert r["stappen"][0]["bewijs"]["log"] == ["State changed: StateIdle → StateUSBAbsent"]
    [r] = testcases.execute([case(log_step)], FakeTester(""), FakeOradio([]))
    assert r["status"] == REJECTED and "→ StateUSBAbsent" in r["opmerking"]
    # Log and question: both must be right
    [r] = testcases.execute([case({**log_step, "vraag": "Knippert Stop?"})],
                            FakeTester("", "n", "led uit", ""), FakeOradio(["→ StateUSBAbsent"]))
    assert r["status"] == REJECTED and "led uit" in r["opmerking"]
    # Action: code 0 and the expected output, with filled-in values
    action = {"doe": "-", "verwacht": "-", "actie": "cat /tmp/x", "uitvoer": "{serienummer}"}
    oradio = FakeOradio(output="serie 47b1a5c3")
    [r] = testcases.execute([case(action)], FakeTester(), oradio, VALUES)
    assert r["status"] == PASSED and oradio.actions == ["cat /tmp/x"]
    [r] = testcases.execute([case(action)], FakeTester(), FakeOradio(code=1), VALUES)
    assert r["status"] == REJECTED
    # Restart: no Enter; the test waits for a new boot ID and reads the log of that boot
    restart = {"doe": "Haal de voeding los en sluit hem weer aan.", "verwacht": "Stick ontbreekt.",
               "herstart": True, "log": "blocked (USB absent)", "binnen": 60}
    tester, oradio = FakeTester(), FakeOradio(["Transition to StateIdle blocked (USB absent)"])
    [r] = testcases.execute([case(restart)], tester, oradio)
    assert r["status"] == PASSED
    assert not any(line.startswith(">>") for line in tester.screen)   # nothing is asked
    assert oradio.restart_waited == ("boot-1", testcases.RESTART_WITHIN_S) and oradio.since == "boot"
    oradio = FakeOradio(["Transition to StateIdle blocked (USB absent)"])
    oradio.restart = False   # the Oradio does not come back: rejected, and the log is not read
    [r] = testcases.execute([case(restart)], FakeTester(), oradio)
    assert r["status"] == REJECTED and "niet binnen" in r["opmerking"] and oradio.since is None
    # Without an Oradio (simulation) such a step is impossible: incomplete, not passed
    [r] = testcases.execute([case(log_step)], FakeTester())
    assert r["status"] == INCOMPLETE


@pytest.mark.check("TST-19")
def test_load(tmp_path):
    def write(cid, text):
        (tmp_path / f"{cid}.yaml").write_text(f"id: {cid}\ntitel: t\n" + text, encoding="utf-8")
    steps = "verwacht: v\nstappen:\n  - {doe: x, verwacht: y}\n"
    write("A-01", "suites: [functional]\nvolgorde: 900\n" + steps)
    write("B-01", "suites: [functional]\nvolgorde: 200\n" + steps)
    write("C-01", "suites: [acceptance]\nvolgorde: 10\nuitslag: 01 C\nuitvoering: tests/real_oradio/x.py::s01\nverwacht: z\n")
    assert [c["id"] for c in catalogue.load(tmp_path)] == ["C-01", "B-01", "A-01"]
    for cid, text, error in [
        ("D-01", "suites: [functional]\nvolgorde: 200\nverwacht: v\nstappen:\n  - {doe: x, verwacht: y, lgo: z}\n",
         "onbekend veld lgo"),
        ("D-01", "suites: [functional]\nvolgorde: 200\nstappen:\n  - {doe: x, verwacht: y}\n", "'verwacht' is verplicht"),
        ("D-01", "suites: [functional]\nverwacht: v\nstappen:\n  - {doe: x, verwacht: y}\n", "vraagt een volgorde"),
        ("D-01", "suites: [regression]\nverwacht: z\n", "regression in suites"),
        ("D-01", "suites: [acceptance]\nuitvoering: tests/real_oradio/x.py::s01\nverwacht: z\n", "vraagt een volgorde"),
        ("D-01", "suites: [acceptance]\nvolgorde: 10\nuitvoering: eindcontrole.s01\nverwacht: z\n", "niet van de vorm"),
        ("D-01", "suites: [acceptance]\nvolgorde: 10\nuitvoering: elders/x.py::s01\nverwacht: z\n", "hoort in"),
        ("D-01", "suites: [functional]\nvolgorde: 200\nverwacht: v\nstappen:\n  - {doe: x, verwacht: y, herstart: true, actie: z}\n",
         "'herstart' en 'actie'"),
        ("TST-99", "suites: [regression]\nuitvoering: tests/simulated_oradio/x.py::y\nverwacht: z\n", "geen YAML"),
    ]:
        write(cid, text)
        with pytest.raises(catalogue.InvalidCheck, match=error):
            catalogue.load(tmp_path)
        (tmp_path / f"{cid}.yaml").unlink()
    (tmp_path / "E-01.yaml").write_text("id: E-02\ntitel: t\nsuites: [functional]\nvolgorde: 200\n" + steps, encoding="utf-8")
    with pytest.raises(catalogue.InvalidCheck, match="hoort te heten als het bestand"):
        catalogue.load(tmp_path)
