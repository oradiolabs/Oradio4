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
@summary:       Buttons.
"""

from __future__ import annotations

from typing import Any

from oradiotest.log_contract import BUTTON_SHORT_PRESS, STATE_CHANGED
from oradiotest.patterns import matches
from oradiotest.real_oradio.check import Check
from oradiotest.report import PASSED, REJECTED

# The outcomes this file records: the field uitslag of its checks in tests/catalogue/
OUTCOME_BUTTONS = "Knoppen"
# (label for the tester, message on the bus, state that follows)
BUTTONS = [("Play", "ButtonPlay", "StatePlay"),
           ("1", "ButtonPreset1", "StatePreset1"),
           ("2", "ButtonPreset2", "StatePreset2"),
           ("3", "ButtonPreset3", "StatePreset3"),
           ("Stop", "ButtonStop", "StateStop")]
# The log messages this check waits for, from the log contract: per button the press and the state
WAITED_FOR = tuple(m for _, button, state in BUTTONS
                   for m in (BUTTON_SHORT_PRESS.filled(button=button), STATE_CHANGED.filled(state=state)))


class Buttons(Check):
    """Checks: Buttons."""

    def check_buttons(self):
        """All five buttons in one go: press Play, 1, 2, 3, Stop briefly one after another.
        The log must show the button press and the matching state for each button; then one question
        for the LEDs and the sound. With h all five again: only the log of the last time counts."""
        # The log checks after the test read from the first press, also when it is done again
        self.findings.buttons_start_epoch = since = self.remote_now()
        while True:
            per_button, missing = self.press_all(since)
            if missing:
                print(f"  Niet in de log gezien: {', '.join(missing)}. Zo wordt deze test afgekeurd;"
                      " antwoord h om alle knoppen opnieuw te doen.")
            mpc = self.mpc_status()
            led = self.judge_or_repeat("Brandde bij elke knop de juiste LED, en hoorde je bij Play, 1, 2 en 3 muziek?")
            if led is not None:
                break
            since = self.remote_now()
        self.record_buttons(per_button, missing, mpc, led)

    def press_all(self, since: int) -> tuple[dict[str, dict[str, bool]], list[str]]:
        """The tester presses the five buttons: per button what the log showed since then, and the
        labels of the buttons that miss something."""
        self.ask("Druk KORT na elkaar op Play, 1, 2, 3 en Stop (wacht bij elke knop tot je muziek hoort), "
                 "en druk daarna op Enter")
        _, lines = self.wait_for_log(list(WAITED_FOR), since, 8)
        per_button, missing = {}, []
        for label, button, state in BUTTONS:
            pressed = any(matches(r, [BUTTON_SHORT_PRESS.filled(button=button)]) for r in lines)
            state_seen = any(matches(r, [STATE_CHANGED.filled(state=state)]) for r in lines)
            per_button[label] = {"knopdruk": pressed, "toestand": state_seen}
            if not (pressed and state_seen):
                missing.append(label)
        return per_button, missing

    def record_buttons(self, per_button: dict, missing: list[str], mpc: str, led: bool) -> None:
        """BTN-01, from the last time the buttons were pressed."""
        silent = "[playing]" not in mpc
        evidence: dict[str, Any] = {"knoppen": per_button, "mpc_na_stop": mpc.splitlines()[:2], "leds_bevestigd": led}
        if missing:
            self.record_outcome(OUTCOME_BUTTONS, REJECTED,
                                reason=f"geen knopdruk of toestand in de log voor: {', '.join(missing)}", **evidence)
        elif not silent:
            self.record_outcome(OUTCOME_BUTTONS, REJECTED, reason="muziek speelt nog na Stop", **evidence)
        elif not led:
            self.record_outcome(OUTCOME_BUTTONS, REJECTED, reason="LED of geluid niet in orde", **evidence)
        else:
            self.record_outcome(OUTCOME_BUTTONS, PASSED, **evidence)
