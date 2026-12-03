"""
Regressie: de volumeknop via de nep-I2C (MCP3021 op 0x4D) en nep-amixer.

De echte VolumeControl draait. setup() en do_work() worden direct
aangeroepen in plaats van via de achtergrondthread, zodat de test niet op
timers hoeft te wachten.
"""

import pytest

from messaging import VOLUME_CHANGED, I2C_READ_FAILED
from volume_control import (VolumeControl, MCP3021_ADDRESS, READ_DATA_REGISTER,
                            VOLUME_CONTROL_MASTER, POLLING_FAIL_INTERVAL)


def zet_knop(i2c, adc: int) -> None:
    """Zet de MCP3021 op een 10-bits ADC-waarde (0..1023)."""
    i2c.zet_registers(MCP3021_ADDRESS, READ_DATA_REGISTER, [(adc >> 6) & 0x3F, (adc & 0x3F) << 2])


def master_volumes(commandos) -> list[str]:
    """Alle waarden die via amixer op het mastervolume zijn gezet."""
    return [c["args"][-1] for c in commandos("amixer") if VOLUME_CONTROL_MASTER in " ".join(c["args"])]


@pytest.fixture(scope="module")
def volume(i2c):
    zet_knop(i2c, 0)
    return VolumeControl()


@pytest.mark.check("VOL-01", "Volumeknop regelt het mastervolume (50..100%)")
def test_knop_regelt_volume(i2c, volume, sonde, commandos):
    zet_knop(i2c, 0)
    volume.setup()
    assert master_volumes(commandos)[-1] == "50%", "Knop helemaal links hoort 50% te geven"

    zet_knop(i2c, 1023)
    volume.do_work()
    assert master_volumes(commandos)[-1] == "100%", "Knop helemaal rechts hoort 100% te geven"
    assert sonde.command(VOLUME_CHANGED), "Geen VOLUME_CHANGED op de bus na draaien"


@pytest.mark.check("VOL-02", "Kapotte volumeknop geeft een incident en de Oradio blijft draaien", technisch=True)
def test_knop_kapot(i2c, volume, sonde):
    i2c.laat_falen(MCP3021_ADDRESS)
    try:
        volume.do_work()
        assert volume._interval == POLLING_FAIL_INTERVAL  # pylint: disable=protected-access
        assert sonde.incident(I2C_READ_FAILED), "Geen incident bij een kapotte volumeknop"
    finally:
        i2c.laat_falen(MCP3021_ADDRESS, False)
