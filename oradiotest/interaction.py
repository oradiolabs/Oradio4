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
@summary:       Interaction: everything a test asks a person or shows them goes through this layer.

    All checks on a real Oradio (code on the Oradio, and steps from the catalogue) use the same
    questions and the same status lines. The texts are in Dutch, for the testers:

        >> Druk KORT na elkaar op Play, 1, 2, 3 en Stop ... en druk op Enter
        >> Brandde bij elke knop de juiste led? [j/n/h/q] n
           Wat zag je? Led 3 bleef uit
           GitHub-issue (bijv. #123, Enter = geen): #57
        AFGEKEURD  BTN-01  06 Knoppen — led of muziek niet in orde
                   Led 3 bleef uit

    Answers: j = yes, n = no, q = stop (like Ctrl-C). In a verdict, 'n' goes on to ask what the
    tester saw and for a GitHub issue; both go into the report. A question about something the
    tester does or notices at one moment also takes h = herhaal: that part is done again. That
    goes for every step from the catalogue (oradiotest/testcases.py) and for the checks in code
    that ask with Check.judge_or_repeat().
    In the regression test the tests ask no questions: the mocks do the work there.
"""

from dataclasses import dataclass

from oradiotest.report import PASSED, REJECTED

STOP_ANSWERS = ("q", "quit")
REPEAT_ANSWERS = ("h", "herhaal")
REPEAT = "herhaal"   # Answer.status for h: not a verdict, the step is done again
INDENT = " " * 19   # below the status line: status (11) + check ID (8)


class StopRequested(KeyboardInterrupt):
    """The tester answered q: the same as Ctrl-C. The rest of the run becomes incomplete.
    results: what was recorded up to the stop (see testcases.execute(raise_on_stop=True))."""

    def __init__(self, results: list | None = None):
        super().__init__()
        self.results = results or []


@dataclass
class Answer:
    """The answer to a judgement question: status, and the remark and issue of the tester."""
    status: str
    remark: str = ""
    issue: str = ""

    @property
    def yes(self) -> bool:
        """Whether the answer was yes (passed)."""
        return self.status == PASSED

    @property
    def repeat(self) -> bool:
        """Whether the tester asked to do the step again (h)."""
        return self.status == REPEAT


class ConsoleInteraction:
    """Questions in the terminal, one answer plus Enter per question."""

    def __init__(self, user_input=input, output=print):
        self._in = user_input
        self._out = output

    def say(self, text: str = "") -> None:
        """Show a line to the tester."""
        self._out(text)

    def ask(self, text: str) -> str:
        """A question or instruction to the tester. q stops the run."""
        answer = self._in(f">> {text} ").strip()
        if answer.lower() in STOP_ANSWERS:
            raise StopRequested()
        return answer

    def yes_no(self, text: str) -> bool:
        """A choice (not a verdict on the Oradio): j or n; q stops."""
        while True:
            answer = self.ask(f"{text} [j/n/q]").lower()
            if answer in ("j", "ja", "y"):
                return True
            if answer in ("n", "nee"):
                return False
            self._out("   Antwoord met j, n of q.")

    def judge(self, text: str = "Klopt dit?", repeat: bool = False) -> Answer:
        """A verdict on the Oradio: j = passed, n = rejected, with what the tester saw and an issue.
        With repeat also h: the tester wants to do the step again. Without it there is nothing to
        do again (what the question is about stays there to look at), and h says so."""
        while True:
            answer = self.ask(f"{text} [{'j/n/h/q' if repeat else 'j/n/q'}]").lower()
            if answer in ("j", "ja", "y"):
                return Answer(PASSED)
            if answer in ("n", "nee"):
                return self.follow_up()
            if answer in REPEAT_ANSWERS and repeat:
                return Answer(REPEAT)
            if answer in REPEAT_ANSWERS:
                self._out("   Herhalen is hier niet nodig: kijk of luister gerust nog een keer en antwoord dan met j, n of q.")
            elif repeat:
                self._out("   Antwoord met j, n, h (herhaal de stap) of q.")
            else:
                self._out("   Antwoord met j, n of q.")

    def follow_up(self) -> Answer:
        """After a verdict that rejects (n, or a wrong choice): what the tester saw and an issue."""
        remark = self._in("   Wat zag je? ").strip()
        issue = self._in("   GitHub-issue (bijv. #123, Enter = geen): ").strip()
        return Answer(REJECTED, remark, issue)

    def status(self, status: str, check_id: str, title: str, reason: str = "", remark: str = "") -> None:
        """One line per check, with the remarks below it (when it did not pass)."""
        color = {PASSED: "\033[32m", REJECTED: "\033[31m"}.get(status, "\033[33m")
        self._out(f"{color}{status.upper():10}\033[0m {check_id:<7} {title}" + (f" — {reason}" if reason else ""))
        if status != PASSED:
            for line in str(remark or "").splitlines():
                self._out(INDENT + line)
