#!/usr/bin/env python3
"""
  ####   #####     ##    #####      #     ####
 #    #  #    #   #  #   #    #     #    #    #
 #    #  #    #  #    #  #    #     #    #    #
 #    #  #####   ######  #    #     #    #    #
 #    #  #   #   #    #  #    #     #    #    #
  ####   #    #  #    #  #####      #     ####


Created on December 31, 2026
@author:        Henk Stevens & Olaf Mastenbroek & Onno Janssen
@copyright:     Copyright 2026, Oradio Stichting
@license:       GNU General Public License (GPL)
@organization:  Oradio Stichting
@version:       1
@email:         oradioinfo@stichtingoradio.nl
@status:        Development
@summary:       Self tests of h (herhaal) in the checks in code: the buttons (BTN-01), the volume knob
    (VOL-01), the light sensor (LGT-01), the phase of the speakers (SPK-02) and the web interface
    (WEB-01), with a scripted tester.
"""

import pytest
from fake_check import make_check

from oradiotest import device
from oradiotest.interaction import ConsoleInteraction
from oradiotest.real_oradio import check_files
from oradiotest.report import PASSED, REJECTED


class ScriptedTester:
    """The tester at the terminal: gives the answers in order and keeps the questions."""

    def __init__(self, run, *answers: str):
        self.answers = list(answers)
        self.questions: list[str] = []
        run.ctx.tester.ui = ConsoleInteraction(user_input=self.answer, output=lambda text="": None)

    def answer(self, question: str) -> str:
        self.questions.append(question)
        return self.answers.pop(0)

    def asked(self, part: str) -> int:
        """How many questions have this text."""
        return sum(part in q for q in self.questions)


def button_lines(*missing: str) -> list[str]:
    """The log of the five buttons, without the ones in missing."""
    buttons = check_files.module("buttons")
    return [line for label, button, state in buttons.BUTTONS if label not in missing
            for line in (buttons.BUTTON_SHORT_PRESS.filled(button=button), buttons.STATE_CHANGED.filled(state=state))]


@pytest.mark.check("TST-37")
@pytest.mark.parametrize("answers, tries, expected, epochs", [
    (["", "h", "", "j"], [button_lines("1"), button_lines()], PASSED, [100, 200]),
    (["", "h", "", "j"], [button_lines(), button_lines("1")], REJECTED, [100, 200]),
    (["", "j"], [button_lines("1")], REJECTED, [100]),
    (["", "h", "", "n", "led 3 bleef uit", ""], [button_lines(), button_lines()], REJECTED, [100, 200]),
], ids=["eerst-gemist", "laatste-telt", "zonder-h", "daarna-n"])
def test_buttons(monkeypatch, capsys, answers, tries, expected, epochs):
    run = make_check()
    check = run.check_objects["buttons"]
    tester = ScriptedTester(run, *answers)
    clock, log, read_from = iter([100, 200, 300]), iter(tries), []

    def wait_for_log(patterns, epoch, timeout):  # pylint: disable=unused-argument
        read_from.append(epoch)
        return True, next(log)
    monkeypatch.setattr(check, "remote_now", lambda: next(clock))
    monkeypatch.setattr(check, "wait_for_log", wait_for_log)
    monkeypatch.setattr(check, "mpc_status", lambda: "volume: 80%")
    check.check_buttons()
    step = run.ctx.outcomes["Knoppen"]
    assert step["status"] == expected, step.get("reden")
    assert read_from == epochs                            # the log from the new start
    assert run.ctx.findings.buttons_start_epoch == 100    # the log checks after it: from the first
    assert tester.asked("[j/n/h/q]") == len(tries) and not tester.answers
    # A missing press: the tester reads which one before the question
    assert ("Niet in de log gezien: 1." in capsys.readouterr().out) == any(len(t) < 10 for t in tries)


@pytest.mark.check("TST-37")
def test_volume(monkeypatch):
    """The knob is measured again; the first measurement (knob not turned) does not count."""
    run = make_check()
    check, volume = run.check_objects["volume"], check_files.module("volume")
    limits = check.limits_from_main(device.from_checkout()["volume"], 207, run.ctx.cfg["volume"])
    good = [(1000 - 100 * i, 207 - 10 * i) for i in range(10)] + [(100 * i, 117 + 10 * i) for i in range(10)]
    turns = iter([[(500, 150)] * 20, good])

    def watch_knob(v):
        watch = volume.KnobWatch(v["min_range_mixer"])
        for adc, mix in next(turns):
            watch.add(f"{adc} {mix}")
        return watch, watch.down and watch.up
    monkeypatch.setattr(check, "volume_limits", lambda: limits)
    monkeypatch.setattr(check, "watch_knob", watch_knob)
    tester = ScriptedTester(run, "", "h", "j")
    check.check_volume()
    step = run.ctx.outcomes["Volume"]
    assert step["status"] == PASSED, step.get("reden")
    assert tester.asked("[j/n/h/q]") == 2 and tester.asked("Druk op Play") == 1


@pytest.mark.check("TST-37")
def test_light_sensor(monkeypatch):
    """Uncovered and covered are measured again; the first time (not covered) does not count."""
    run = make_check()
    check, light = run.check_objects["light"], check_files.module("light")
    monkeypatch.setattr(light.time, "sleep", lambda s: None)
    limits = device.from_checkout()["licht"]
    run.ctx.findings.main = {"licht": limits}
    bright, dark = (limits["ALS_MIN"] + 50, limits["BACKLIGHT_MAX"]), (0, limits["BACKLIGHT_OFF"])
    readings = iter([bright, bright, bright, bright, dark, dark])
    monkeypatch.setattr(check, "measure_light", lambda n=3: next(readings))
    tester = ScriptedTester(run, "", "", "h", "", "", "j", "")
    check.check_light_sensor()
    step = run.ctx.outcomes["Lichtsensor"]
    assert step["status"] == PASSED, step.get("reden")
    assert (step["licht_open"], step["licht_afgedekt"]) == (bright[0], dark[0])
    assert tester.asked("[j/n/h/q]") == 2 and tester.asked("weer vrij") == 1


@pytest.mark.check("TST-37")
@pytest.mark.parametrize("answers, played, expected", [
    (["h", "j"], 4, PASSED),
    (["x", "j"], 2, PASSED),
    (["h", "n", "tweede klonk voller", ""], 4, REJECTED),
], ids=["herhaal", "typefout", "daarna-n"])
def test_phase(monkeypatch, answers, played, expected):
    """h plays both tones again; an answer that does not exist only asks again."""
    run = make_check()
    check = run.check_objects["speakers"]
    monkeypatch.setattr(check_files.module("speakers").time, "sleep", lambda s: None)
    tones: list[bytes] = []

    def play_wav(data, timeout):  # pylint: disable=unused-argument
        tones.append(data)
        return 0, ""
    monkeypatch.setattr(check, "play_wav", play_wav)
    tester = ScriptedTester(run, *answers)
    check.check_phase()
    step = run.ctx.outcomes["Fase luidsprekers"]
    assert (step["status"], step["eerste_voller"]) == (expected, expected == PASSED)
    assert len(tones) == played and not tester.answers


@pytest.mark.check("TST-37")
def test_web_interface(monkeypatch):
    """Only the part on the phone again: the Oradio goes to OradioAP once and back once."""
    run = make_check()
    check = run.check_objects["web"]
    monkeypatch.setattr(check, "remote_now", lambda: 100)
    monkeypatch.setattr(check, "wait_for_log", lambda patterns, epoch, timeout: (True, []))
    tester = ScriptedTester(run, "", "", "h", "", "j", "")
    check.check_web_interface()
    step = run.ctx.outcomes["Webinterface"]
    assert step["status"] == PASSED, step.get("reden")
    assert (tester.asked("Play LANG"), tester.asked("testtelefoon"), tester.asked("KORT op Stop")) == (1, 2, 1)
