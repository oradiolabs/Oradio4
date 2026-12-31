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
@summary:       Carry out the steps of a check on a real Oradio (field 'stappen' in tests/catalogue/<id>.yaml;
    validated by oradiotest/catalogue.py).

    The fields of a step (doe, verwacht, vraag, log, binnen, herstart, actie, uitvoer) are
    described in tests/catalogue/README.md. With herstart, the test waits for a new boot ID (at
    most RESTART_WITHIN_S) and reads only the log of that boot.

    A step with 'log' or 'actie' and without 'vraag' is judged by the test itself; the tester only
    does what 'doe' says. With 'vraag' as well, both must be right. At the question the tester can
    answer h (herhaal): the whole step is done again, with its herstart, actie and log, and only the
    last try counts; the report shows the step once. No limit to the number of repeats. In all texts, {serienummer} and
    {softwareversie} (as the test read them from the Oradio) and {testwifi} (from the config) are
    filled in.
"""

from typing import Any, Protocol

from oradiotest.interaction import Answer, StopRequested
from oradiotest.patterns import missing
from oradiotest.report import INCOMPLETE, PASSED, REJECTED

LOG_WITHIN_S = 20
RESTART_WITHIN_S = 180


class StepInteraction(Protocol):
    """What a test case needs from the tester (oradiotest.interaction.ConsoleInteraction)."""

    def say(self, text: str = "") -> None:
        """Show a text (what to do, what to expect)."""

    def ask(self, text: str) -> str:
        """An instruction; the answer (Enter). q stops the run (StopRequested)."""

    def judge(self, text: str = "Klopt dit?", repeat: bool = False) -> Answer:
        """A verdict by the tester: j or n, with n what they saw and an issue; with repeat also h
        (Answer.repeat: do the step again)."""

    def status(self, status: str, check_id: str, title: str, reason: str = "", remark: str = "") -> None:
        """Show the outcome of a test case."""


class StepOradio(Protocol):
    """What a step with log, actie or herstart needs from the Oradio (on a real Oradio:
    oradiotest.real_oradio.run.TestcaseOradio). An Oradio may also have the attribute
    clock_fallback: True when now() could not read the clock of the Oradio."""

    def now(self) -> int:
        """The clock of the Oradio (epoch): the log of a step counts from here."""

    def action(self, script: str) -> tuple[int, str]:
        """Run the command (actie) of a step on the Oradio: (exit code, output)."""

    def wait_for_log(self, messages: list[str], since: Any, within: float) -> tuple[bool, list[str]]:
        """Wait until all messages are in the Oradio log since then: (all found, the lines with one of them)."""

    def boot_id(self) -> str:
        """The boot ID of the Oradio; empty when not readable."""

    def wait_for_restart(self, before: str, within: float) -> bool:
        """Wait until the Oradio is back with another boot ID than before."""


class _Values(dict):
    def __missing__(self, key):
        return "{" + key + "}"


def _fill_in(text, values: dict) -> str:
    return str(text).strip().format_map(_Values(values))


def _indented(header: str, text: str) -> str:
    """Text of several lines below each other, aligned after the header."""
    return header + text.replace("\n", "\n" + " " * len(header))


def _step(step: dict, interaction: StepInteraction, oradio: StepOradio | None, values: dict) -> dict:
    """One step: what the test checks itself (actie, log) and what the tester judges (vraag).
    With h at the question the whole step is done again; only the last try counts."""
    do, expected = _fill_in(step["doe"], values), _fill_in(step["verwacht"], values)
    automatic = "log" in step or "actie" in step or bool(step.get("herstart"))
    while True:
        outcome: dict[str, Any] = {"doe": do, "verwacht": expected, "status": PASSED, "opmerking": "",
                                   "issue": "", "bewijs": {}}
        interaction.say(_indented("   ", do))
        interaction.say(_indented("   Verwacht: ", expected))
        if automatic and oradio is None:
            outcome.update(status=INCOMPLETE, opmerking="geen Oradio: deze stap controleert de test zelf")
            return outcome
        reasons: list[str] = []
        if automatic and oradio is not None:   # not None: checked above
            reasons += _automatic_part(step, interaction, oradio, values, outcome["bewijs"])
        if "vraag" in step or not automatic:
            answer = interaction.judge(_fill_in(step.get("vraag", "Klopt dit?"), values), repeat=True)
            if answer.repeat:
                interaction.say("   De stap nog een keer:")
                continue
            if not answer.yes:
                reasons.append(answer.remark or "tester: nee")
                outcome["issue"] = answer.issue
        if reasons:
            outcome.update(status=REJECTED, opmerking="; ".join(reasons))
        return outcome


def _automatic_part(step: dict, interaction: StepInteraction, oradio: StepOradio, values: dict, evidence: dict) -> list[str]:
    """What the test checks itself: the restart, the action and the log. Returns the reasons for
    rejection; the evidence goes into evidence."""
    reasons: list[str] = []
    since: str | float = 0   # where the log is read from: "boot", or a time (epoch)
    if step.get("herstart"):
        if not _wait_for_restart(interaction, oradio):
            reasons.append(f"Oradio niet binnen {RESTART_WITHIN_S} s opnieuw opgestart"
                           " (voeding niet losgehaald, of hij start niet op)")
            step = {k: v for k, v in step.items() if k != "log"}   # no restart, no log to read
        since = "boot"   # the log of this boot, not from a point in time
    elif "log" in step:
        since = oradio.now()
        if getattr(oradio, "clock_fallback", False):
            evidence["klok"] = "tijd van de testcomputer: de Oradio gaf zijn klok niet"
    if "actie" in step:
        code, out = oradio.action(_fill_in(step["actie"], values))
        evidence["actie"] = {"code": code, "uitvoer": out[-500:]}
        if code != 0:
            reasons.append(f"actie eindigde met code {code}")
        elif "uitvoer" in step and _fill_in(step["uitvoer"], values) not in out:
            reasons.append(f"'{_fill_in(step['uitvoer'], values)}' niet in de uitvoer")
    elif "log" in step and not step.get("herstart"):
        interaction.ask("Druk op Enter als je dit gedaan hebt")
    if "log" in step:
        reasons += _check_log(step, oradio, values, since, evidence)
    return reasons


def _wait_for_restart(interaction: StepInteraction, oradio: StepOradio) -> bool:
    """Wait until the Oradio has started again (the tester pulls the power)."""
    before = oradio.boot_id()
    interaction.say(f"   De test wacht tot de Oradio opnieuw is opgestart (hoogstens {RESTART_WITHIN_S} s);"
                    " je hoeft niet op Enter te drukken.")
    return oradio.wait_for_restart(before, RESTART_WITHIN_S)


def _check_log(step: dict, oradio: StepOradio, values: dict, since, evidence: dict) -> list[str]:
    """Wait for the log messages of the step; returns the reason when one did not come."""
    messages = [_fill_in(m, values) for m in (step["log"] if isinstance(step["log"], list) else [step["log"]])]
    within = float(step.get("binnen", LOG_WITHIN_S))
    seen, lines = oradio.wait_for_log(messages, since, within)
    evidence["log"] = lines[-10:]
    if seen:
        return []
    not_found = missing(messages, lines)
    return [f"niet in de log binnen {within:g} s: {', '.join(not_found)}"]


def execute(cases: list[dict], interaction: StepInteraction, oradio: StepOradio | None = None, values: dict | None = None,
            raise_on_stop: bool = False) -> list[dict]:
    """
    Go through the test cases step by step. 'oradio' is needed for steps with log, actie or
    herstart (StepOradio; since is a point in time, or "boot" for the log of the current boot).
    Per test case (report keys):
    {id, titel, status, stappen, opmerking, issue}. q stops the run; the rest becomes incomplete.
    With raise_on_stop, q raises StopRequested after the stopped test case, with the results so
    far in StopRequested.results, so the caller stops as well.
    """
    values = values or {}
    results = []
    stopped = False
    for case in cases:
        if stopped:
            results.append({"id": case["id"], "titel": case["titel"], "status": INCOMPLETE,
                            "stappen": [], "opmerking": "run gestopt", "issue": ""})
            continue
        interaction.say(f"\n{case['id']}  {case['titel']}")
        if case.get("voorwaarde"):
            interaction.say(_indented("   Voorwaarde: ", _fill_in(case["voorwaarde"], values)))
        steps = []
        try:
            for step in case["stappen"]:
                steps.append(_step(step, interaction, oradio, values))
        except StopRequested:
            stopped = True
        statuses = [s["status"] for s in steps]
        if REJECTED in statuses:
            status = REJECTED
        elif stopped or INCOMPLETE in statuses:
            status = INCOMPLETE
        else:
            status = PASSED
        remark = "\n".join(f"stap {nr}: {s['opmerking']}" for nr, s in enumerate(steps, 1) if s["opmerking"])
        if stopped:
            remark = "\n".join(x for x in (remark, "run gestopt") if x)
        result = {"id": case["id"], "titel": case["titel"], "status": status, "stappen": steps,
                  "opmerking": remark, "issue": ", ".join(s["issue"] for s in steps if s["issue"])}
        results.append(result)
        interaction.status(status, case["id"], case["titel"], remark=remark)
        if stopped and raise_on_stop:
            raise StopRequested(results)
    return results
