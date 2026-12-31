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
@summary:       Light sensor and backlight, with the limits from Main/backlight_service.py.
"""

from __future__ import annotations

import time
from dataclasses import dataclass

from oradiotest.real_oradio.check import Check
from oradiotest.report import INCOMPLETE, PASSED, REJECTED

# The outcomes this file records: the field uitslag of its checks in tests/catalogue/
OUTCOME_LIGHT_SENSOR = "Lichtsensor"
# Time the backlight takes to follow the sensor, before its DAC is read
BACKLIGHT_SETTLE_S = 3


@dataclass
class LightReadings:
    """What the light check measured: the sensor uncovered and covered, the backlight DAC
    uncovered and covered, and whether the tester saw the backlight dim."""

    uncovered: int | None
    covered: int | None
    dac_uncovered: int | None
    dac_covered: int | None
    seen: bool


def light_verdict(r: LightReadings, g: dict) -> tuple[str, str]:
    """Judge the light sensor with the limits from Main/backlight_service.py: below ALS_MIN the
    Oradio sees dark and turns the backlight down towards BACKLIGHT_OFF (a higher DAC value is a
    weaker light; BACKLIGHT_MAX is the brightest). Returns (status, reason)."""
    return _sensor_verdict(r, g) or _backlight_verdict(r, g) or (PASSED, "")


def _sensor_verdict(r: LightReadings, g: dict) -> tuple[str, str] | None:
    """The sensor itself: readable, enough ambient light, and dark when covered; None when good."""
    als_min = g["ALS_MIN"]
    if r.uncovered is None or r.covered is None:
        return REJECTED, "sensor niet uitleesbaar"
    if r.uncovered < als_min:
        return INCOMPLETE, (f"te weinig omgevingslicht ({r.uncovered}, onder ALS_MIN {als_min}): "
                            "het achtergrondlicht staat dan al uit")
    if r.covered >= als_min:
        return REJECTED, f"afgedekt nog {r.covered}, niet onder ALS_MIN {als_min}: de Oradio ziet geen donker"
    return None


def _backlight_verdict(r: LightReadings, g: dict) -> tuple[str, str] | None:
    """The backlight: readable, within the range from Main/, and weaker when covered, also to
    the eye of the tester; None when good."""
    if not isinstance(r.dac_uncovered, int) or not isinstance(r.dac_covered, int):
        return INCOMPLETE, "achtergrondlicht (DAC) niet uitleesbaar"
    outside = [d for d in (r.dac_uncovered, r.dac_covered) if not g["BACKLIGHT_MAX"] <= d <= g["BACKLIGHT_OFF"]]
    if outside:
        return REJECTED, f"DAC {outside[0]} buiten het bereik uit Main/ ({g['BACKLIGHT_MAX']}–{g['BACKLIGHT_OFF']})"
    if r.dac_covered <= r.dac_uncovered:
        return REJECTED, (f"achtergrondlicht werd niet zwakker (DAC open {r.dac_uncovered}, "
                          f"afgedekt {r.dac_covered})")
    if not r.seen:
        return REJECTED, "achtergrondlicht werd niet zichtbaar zwakker"
    return None


class Light(Check):
    """Checks: Light sensor and backlight, with the limits from Main/backlight_service.py."""

    def check_light_sensor(self):
        """The light sensor sees dark when covered, and the backlight dims (limits from
        Main/backlight_service.py on the Oradio). With h the tester uncovers and covers the sensor
        again: only the last measurements count."""
        if not self.findings.main:
            self.record_outcome(OUTCOME_LIGHT_SENSOR, INCOMPLETE, reason=f"waarden uit Main/ niet te lezen ({self.findings.main_error})")
            return

        readings = self.uncover_and_cover()
        while readings is None:
            readings = self.uncover_and_cover(again=True)
        self.ask("Maak de lichtsensor weer vrij en druk op Enter")
        limits = self.findings.main["licht"]
        status, reason = light_verdict(readings, limits)
        evidence = {"licht_open": readings.uncovered, "licht_afgedekt": readings.covered,
                    "dac_open": readings.dac_uncovered, "dac_afgedekt": readings.dac_covered,
                    "achtergrondlicht_gezien": readings.seen, "grenzen_uit_main": limits}
        self.record_outcome(OUTCOME_LIGHT_SENSOR, status, **({"reden": reason} if reason else {}), **evidence)

    def uncover_and_cover(self, again: bool = False) -> LightReadings | None:
        """Measure with the sensor uncovered and covered, and ask what the tester saw; None = h, do
        it again. The time before, the sensor was covered: then the backlight first has to come back."""
        self.ask("Laat de lichtsensor VRIJ (normaal omgevingslicht) en druk op Enter")
        if again:
            time.sleep(BACKLIGHT_SETTLE_S)
        uncovered, dac_uncovered = self.measure_light()
        self.ask("Dek de lichtsensor VOLLEDIG af, houd afgedekt, en druk op Enter")
        time.sleep(0.7)
        covered, _ = self.measure_light()
        time.sleep(BACKLIGHT_SETTLE_S)
        _, dac_covered = self.measure_light(1)
        seen = self.judge_or_repeat("Houd nog even afgedekt: werd het achtergrondlicht zwakker?")
        return None if seen is None else LightReadings(uncovered, covered, dac_uncovered, dac_covered, seen)

    def measure_light(self, n: int = 3) -> tuple[int | None, int | None]:
        """The sensor (the middle of n readings) and the backlight DAC; None = not readable."""
        values, dac = [], None
        for _ in range(n):
            x = self.i2c()
            dac = x.get("dac")
            if isinstance(x.get("licht"), int):
                values.append(x["licht"])
            time.sleep(0.35)  # sensor integration time is 300 ms
        return sorted(values)[len(values) // 2] if values else None, dac
