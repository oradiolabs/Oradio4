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
@summary:       Self tests of the checks that judge with limits from Main/ on the Oradio: the volume knob
    (VOL-01), reading the limits (VOL-01, LGT-01, ID-02) and the light sensor (LGT-01).
"""


import pytest
from fake_check import REPO

from oradiotest import device
from oradiotest.real_oradio import check_files
from oradiotest.real_oradio.config import (
    DEFAULT_CONFIG,
)
from oradiotest.report import INCOMPLETE, PASSED, REJECTED

# ---------- Volume knob (VOL-01) ----------


@pytest.mark.check("TST-09")
@pytest.mark.parametrize("points, ok", [
    ([(1000 - 100 * i, 207 - 10 * i) for i in range(10)] + [(100 * i, 117 + 10 * i) for i in range(10)], True),
    ([(500 + i, 150) for i in range(20)], False),                     # knob hardly turned
    ([(1000 - 100 * i, 150) for i in range(10)], False),              # volume stays the same
    ([(1000 - 100 * i, 117 + 10 * i) for i in range(10)], False),     # volume goes the other way
    ([(-1, -1)] * 20, False),                                         # no valid measurements
], ids=["goed", "nauwelijks-gedraaid", "volume-gelijk", "omgekeerd", "geen-metingen"])
def test_volume_follows_knob(points, ok):
    passed, reasons, _ = check_files.check_classes()["volume"].volume_follows(points, volume_limits())
    assert passed == ok, reasons


def volume_limits() -> dict:
    """The limits as the acceptance test makes them: config + Main/ of this checkout + amixer max 207."""
    v = DEFAULT_CONFIG["volume"]
    return {**v, **check_files.check_classes()["volume"].limits_from_main(device.from_checkout()["volume"], 207, v)}


@pytest.mark.check("TST-09")
def test_volume_range_from_main():
    g = volume_limits()
    # Main/: 50 %..100 % of 207 = 104..207; 300 ADC steps = 30 mixer steps
    assert (g["mixer_min"], g["mixer_max"], g["min_range_mixer"]) == (104, 207, 30)
    # A volume below VOL_MIN rejects, also when it otherwise follows nicely
    points = [(1000 - 100 * i, 207 - 12 * i) for i in range(10)] + [(100 * i, 99 + 12 * i) for i in range(10)]
    passed, reasons, _ = check_files.check_classes()["volume"].volume_follows(points, g)
    assert not passed and any("buiten het bereik uit Main/ (104–207)" in r for r in reasons)

# ---------- Values from Main/ (VOL-01, LGT-01, ID-02) ----------


@pytest.mark.check("TST-21")
def test_values_from_main():
    # Fails when someone renames a constant in Main/ that the acceptance test uses
    w = device.from_checkout()
    assert len(w["led_pins"]) == 5
    assert set(w["volume"]) == set(device.VOLUME) and set(w["licht"]) == set(device.LIGHT)
    assert 0 < w["volume"]["VOL_MIN"] < w["volume"]["VOL_MAX"] <= 100
    assert w["licht"]["BACKLIGHT_MAX"] < w["licht"]["BACKLIGHT_MIN"] < w["licht"]["BACKLIGHT_OFF"]
    # As they come from the Oradio: files one after another in one output
    output = "".join(f"{device.SEPARATOR}{b}\n{(REPO / b).read_text(encoding='utf-8')}\n" for b in device.SOURCES)
    assert device.values_from_main(device.split_sources(output)) == w
    # A missing file or a renamed constant: a clear error, no silent default
    without = {**device.split_sources(output), "Main/volume_control.py": ""}
    with pytest.raises(ValueError, match="niet gevonden: Main/volume_control.py"):
        device.values_from_main(without)
    renamed = output.replace("VOL_MAX   =", "VOLUME_MAX =")
    with pytest.raises(ValueError, match="VOL_MAX"):
        device.values_from_main(device.split_sources(renamed))


LIGHT = {"ALS_MIN": 52.5, "BACKLIGHT_MIN": 3800, "BACKLIGHT_MAX": 3000, "BACKLIGHT_OFF": 4095}


@pytest.mark.check("TST-22")
@pytest.mark.parametrize("open_, closed, dac_open, dac_closed, seen, expected, in_reason", [
    (400, 10, 3300, 3600, True, PASSED, ""),
    (40, 5, 4095, 4095, True, INCOMPLETE, "onder ALS_MIN"),          # too dark in the room
    (400, 60, 3300, 3600, True, REJECTED, "de Oradio ziet geen donker"),
    (400, 10, 3300, 3300, True, REJECTED, "niet zwakker"),           # DAC did not move
    (400, 10, 2500, 3600, True, REJECTED, "buiten het bereik"),
    (400, 10, None, 3600, True, INCOMPLETE, "niet uitleesbaar"),
    (400, 10, 3300, 3600, False, REJECTED, "niet zichtbaar"),        # tester did not see it
    (None, 10, 3300, 3600, True, REJECTED, "sensor niet uitleesbaar"),
], ids=["goed", "te-donker", "ziet-geen-donker", "dac-gelijk", "dac-buiten-bereik", "dac-onleesbaar",
        "tester-nee", "sensor-onleesbaar"])
def test_light_sensor(open_, closed, dac_open, dac_closed, seen, expected, in_reason):
    light = check_files.module("light")
    status, reason = light.light_verdict(light.LightReadings(open_, closed, dac_open, dac_closed, seen), LIGHT)
    assert status == expected and in_reason in reason
