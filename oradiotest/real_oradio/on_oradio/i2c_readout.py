"""Read-only I2C readout on the Oradio, with the smbus2 of its venv: 0x08 HUSB238 (PD contract),
0x29 TSL2591 (light), 0x60 MCP4725 (backlight DAC), 0x4D MCP3021 (volume knob ADC). No write
actions at all. argv[1]: the I2C bus. Prints one JSON object."""

import json
import sys
from typing import Any

from smbus2 import SMBus, i2c_msg

readout: dict[str, Any] = {}
bus = SMBus(int(sys.argv[1]))


def read(key, measure):
    """readout[key] = measure(), or readout[key + "_fout"] with the error."""
    try:
        readout[key] = measure()
    except Exception as e:  # pylint: disable=broad-exception-caught  # every failure is reported
        readout[key + "_fout"] = str(e)


def light():
    """TSL2591 (0x29): channel 0."""
    d = bus.read_i2c_block_data(0x29, 0xA0 | 0x14, 2)
    return d[0] | (d[1] << 8)


def backlight_dac():
    """MCP4725 (0x60): the DAC value, read without writing."""
    m = i2c_msg.read(0x60, 3)
    bus.i2c_rdwr(m)
    r = list(m)  # type: ignore[call-overload]  # an i2c_msg iterates over its bytes
    return (r[1] << 4) | (r[2] >> 4)


def volume_adc():
    """MCP3021 (0x4D): the volume knob."""
    d = bus.read_i2c_block_data(0x4D, 0x00, 2)
    return ((d[0] & 0x3F) << 6) | (d[1] >> 2)


read("pd_status0", lambda: bus.read_byte_data(0x08, 0x00))
read("licht", light)
read("dac", backlight_dac)
read("adc", volume_adc)
print(json.dumps(readout))
