"""
Lichtsensor en achtergrondlicht (LGT-01), met de grenzen uit Main/backlight_service.py.
"""

from __future__ import annotations

import time

from oradiotest.op_oradio.config import INCOMPLETE, PASSED, REJECTED


class Licht:
    """Checks: Lichtsensor en achtergrondlicht (LGT-01), met de grenzen uit Main/backlight_service.py."""

    def s09_light_sensor(self):
        """The light sensor sees dark when covered, and the backlight dims (limits from
        Main/backlight_service.py on the Oradio)."""
        if not self.main:
            self.record_step("09 Lichtsensor", INCOMPLETE, reden=f"waarden uit Main/ niet te lezen ({self.main_fout})")
            return

        def measure(n=3):
            values = []
            for _ in range(n):
                x = self.i2c()
                if isinstance(x.get("licht"), int):
                    values.append(x["licht"])
                time.sleep(0.35)  # sensor integration time is 300 ms
            return sorted(values)[len(values) // 2] if values else None, x.get("dac")

        self.ask("Laat de lichtsensor VRIJ (normaal omgevingslicht) en druk op Enter")
        uncovered, dac_uncovered = measure()
        self.ask("Dek de lichtsensor VOLLEDIG af, houd afgedekt, en druk op Enter")
        time.sleep(0.7)
        covered, _ = measure()
        time.sleep(3)
        _, dac_covered = measure(1)
        seen = self.judge("Houd nog even afgedekt: werd het achtergrondlicht zwakker?")
        self.ask("Maak de lichtsensor weer vrij en druk op Enter")
        limits = self.main["licht"]
        status, reason = self.light_verdict(uncovered, covered, dac_uncovered, dac_covered, seen, limits)
        evidence = dict(licht_open=uncovered, licht_afgedekt=covered, dac_open=dac_uncovered, dac_afgedekt=dac_covered,
                        achtergrondlicht_gezien=seen, grenzen_uit_main=limits)
        self.record_step("09 Lichtsensor", status, **({"reden": reason} if reason else {}), **evidence)

    @staticmethod
    def light_verdict(uncovered, covered, dac_open, dac_covered, seen: bool, g: dict) -> tuple[str, str]:
        """Judge the light sensor with the limits from Main/backlight_service.py:
        below ALS_MIN the Oradio sees dark and turns the backlight down towards BACKLIGHT_OFF
        (a higher DAC value is a weaker light; BACKLIGHT_MAX is the brightest)."""
        als_min = g["ALS_MIN"]
        if uncovered is None or covered is None:
            return REJECTED, "sensor niet uitleesbaar"
        if uncovered < als_min:
            return INCOMPLETE, (f"te weinig omgevingslicht ({uncovered}, onder ALS_MIN {als_min}): "
                                "het achtergrondlicht staat dan al uit")
        if covered >= als_min:
            return REJECTED, f"afgedekt nog {covered}, niet onder ALS_MIN {als_min}: de Oradio ziet geen donker"
        if not isinstance(dac_open, int) or not isinstance(dac_covered, int):
            return INCOMPLETE, "achtergrondlicht (DAC) niet uitleesbaar"
        outside = [d for d in (dac_open, dac_covered) if not g["BACKLIGHT_MAX"] <= d <= g["BACKLIGHT_OFF"]]
        if outside:
            return REJECTED, (f"DAC {outside[0]} buiten het bereik uit Main/ "
                              f"({g['BACKLIGHT_MAX']}–{g['BACKLIGHT_OFF']})")
        if dac_covered <= dac_open:
            return REJECTED, f"achtergrondlicht werd niet zwakker (DAC open {dac_open}, afgedekt {dac_covered})"
        if not seen:
            return REJECTED, "achtergrondlicht werd niet zichtbaar zwakker"
        return PASSED, ""
