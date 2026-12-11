#!/usr/bin/env python3
"""
  ####   #####     ##    #####      #     ####
 #    #  #    #   #  #   #    #     #    #    #
 #    #  #    #  #    #  #    #     #    #    #
 #    #  #####   ######  #    #     #    #    #
 #    #  #   #   #    #  #    #     #    #    #
  ####   #    #  #    #  #####      #     ####

Created on December 8, 2026
@author:        Henk Stevens & Olaf Mastenbroek & Onno Janssen
@copyright:     Copyright 2026, Oradio Stichting
@license:       GNU General Public License (GPL)
@organization:  Oradio Stichting
@version:       1
@email:         oradioinfo@stichtingoradio.nl
@status:        Development
@summary:       Regression test: the volume knob through the fake I2C (MCP3021 at 0x4D) and the fake amixer.

    The real VolumeControl runs. setup() and do_work() are called directly instead of through the
    background thread, so the test does not have to wait for timers.
"""

import pytest

from messaging import I2C_READ_FAILED, VOLUME_CHANGED
from volume_control import (
    MCP3021_ADDRESS,
    POLLING_FAIL_INTERVAL,
    READ_DATA_REGISTER,
    VOL_MAX,
    VOL_MIN,
    VOLUME_CONTROL_MASTER,
    VolumeControl,
)


def set_knob(i2c, adc: int) -> None:
    """Set the MCP3021 to a 10-bit ADC value (0..1023)."""
    i2c.set_registers(MCP3021_ADDRESS, READ_DATA_REGISTER, [(adc >> 6) & 0x3F, (adc & 0x3F) << 2])


def master_volumes(commands) -> list[str]:
    """All values set on the master volume through amixer."""
    return [c["args"][-1] for c in commands("amixer") if VOLUME_CONTROL_MASTER in " ".join(c["args"])]


@pytest.fixture(scope="module")
def volume(i2c):
    set_knob(i2c, 0)
    return VolumeControl()


@pytest.mark.check("VOL-01")
def test_knob_sets_volume(i2c, volume, probe, commands):
    set_knob(i2c, 0)
    volume.setup()
    # The range comes from Main/volume_control.py, as on a real Oradio (VOL-01)
    assert master_volumes(commands)[-1] == VOL_MIN, f"Knop helemaal links hoort {VOL_MIN} te geven"

    set_knob(i2c, 1023)
    volume.do_work()
    assert master_volumes(commands)[-1] == VOL_MAX, f"Knop helemaal rechts hoort {VOL_MAX} te geven"
    assert probe.command(VOLUME_CHANGED), "Geen VOLUME_CHANGED op de bus na draaien"


@pytest.mark.check("VOL-02")
def test_knob_broken(i2c, volume, probe):
    i2c.make_fail(MCP3021_ADDRESS)
    try:
        volume.do_work()
        assert volume._interval == POLLING_FAIL_INTERVAL  # pylint: disable=protected-access
        assert probe.incident(I2C_READ_FAILED), "Geen incident bij een kapotte volumeknop"
    finally:
        i2c.make_fail(MCP3021_ADDRESS, False)
