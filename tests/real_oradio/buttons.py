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
@summary:       Buttons (BTN-01).
"""

from __future__ import annotations

from typing import Any

from oradiotest.real_oradio.config import PASSED, REJECTED
from oradiotest.real_oradio.base import Base

# (label for the tester, message on the bus, state that follows)
BUTTONS = [("Play", "ButtonPlay", "StatePlay"),
           ("1", "ButtonPreset1", "StatePreset1"),
           ("2", "ButtonPreset2", "StatePreset2"),
           ("3", "ButtonPreset3", "StatePreset3"),
           ("Stop", "ButtonStop", "StateStop")]
# The log messages this check waits for; TST-24 checks that Main/ writes them
LOG_MESSAGES = tuple(m for _, button, state in BUTTONS for m in (f"Short press:{button}", f"→ {state}"))


class Buttons(Base):
    """Checks: Buttons (BTN-01)."""

    def s06_buttons(self):
        """All five buttons in one go: press Play, 1, 2, 3, Stop briefly one after another.
        The log must show the button press and the matching state for each button; then one question
        for the LEDs and the sound."""
        self.mark = self.remote_now()
        self.ask("Druk KORT na elkaar op Play, 1, 2, 3 en Stop (wacht bij elke knop tot je muziek hoort), "
                 "en druk daarna op Enter")
        _, lines = self.wait_for_log(list(LOG_MESSAGES), self.mark, 8)
        per_button, missing = {}, []
        for label, button, state in BUTTONS:
            pressed = any(f"Short press:{button}" in r for r in lines)
            state_seen = any(f"→ {state}" in r for r in lines)
            per_button[label] = {"knopdruk": pressed, "toestand": state_seen}
            if not (pressed and state_seen):
                missing.append(label)
        mpc = self.mpc_status()
        silent = "[playing]" not in mpc
        led = self.judge("Brandde bij elke knop de juiste LED, en hoorde je bij Play, 1, 2 en 3 muziek?")
        evidence: dict[str, Any] = {"knoppen": per_button, "mpc_na_stop": mpc.splitlines()[:2], "leds_bevestigd": led}
        if missing:
            self.record_step("06 Knoppen", REJECTED,
                             reason=f"geen knopdruk of toestand in de log voor: {', '.join(missing)}", **evidence)
        elif not silent:
            self.record_step("06 Knoppen", REJECTED, reason="muziek speelt nog na Stop", **evidence)
        elif not led:
            self.record_step("06 Knoppen", REJECTED, reason="LED of geluid niet in orde", **evidence)
        else:
            self.record_step("06 Knoppen", PASSED, **evidence)
