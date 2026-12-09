"""
Knoppen (BTN-01).
"""

from __future__ import annotations

from oradiotest.op_oradio.config import PASSED, REJECTED


class Knoppen:
    """Checks: Knoppen (BTN-01)."""

    def s06_buttons(self):
        """All five buttons in one go: press Play, 1, 2, 3, Stop briefly one after another.
        The log must show the button press and the matching state for each button; then one question
        for the LEDs and the sound."""
        self.mark = self.remote_now()
        buttons = [("Play", "ButtonPlay", "StatePlay"),
                   ("1", "ButtonPreset1", "StatePreset1"),
                   ("2", "ButtonPreset2", "StatePreset2"),
                   ("3", "ButtonPreset3", "StatePreset3"),
                   ("Stop", "ButtonStop", "StateStop")]
        self.ask("Druk KORT na elkaar op Play, 1, 2, 3 en Stop (wacht bij elke knop tot je muziek hoort), "
                 "en druk daarna op Enter")
        patterns = [p for _, button, state in buttons for p in (f"Short press:{button}", f"→ {state}")]
        ok, lines = self.wait_for_log(patterns, self.mark, 8)
        per_button, missing = {}, []
        for label, button, state in buttons:
            pressed = any(f"Short press:{button}" in r for r in lines)
            state_seen = any(f"→ {state}" in r for r in lines)
            per_button[label] = {"knopdruk": pressed, "toestand": state_seen}
            if not (pressed and state_seen):
                missing.append(label)
        mpc = self.mpc_status()
        silent = "[playing]" not in mpc
        led = self.judge("Brandde bij elke knop de juiste LED, en hoorde je bij Play, 1, 2 en 3 muziek?")
        evidence = dict(knoppen=per_button, mpc_na_stop=mpc.splitlines()[:2], leds_bevestigd=led)
        if missing:
            self.record_step("06 Knoppen", REJECTED,
                             reden=f"geen knopdruk of toestand in de log voor: {', '.join(missing)}", **evidence)
        elif not silent:
            self.record_step("06 Knoppen", REJECTED, reden="muziek speelt nog na Stop", **evidence)
        elif not led:
            self.record_step("06 Knoppen", REJECTED, reden="LED of geluid niet in orde", **evidence)
        else:
            self.record_step("06 Knoppen", PASSED, **evidence)
