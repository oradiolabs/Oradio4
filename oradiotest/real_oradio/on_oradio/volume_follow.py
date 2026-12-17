"""Measure the volume knob (MCP3021 at 0x4D) and the mixer value together on the Oradio, about 5
times per second, with the smbus2 of its venv. argv[1]: the I2C bus, argv[2]: how long (s).
Per line: "<adc> <mixer>" (-1 if a measurement fails). Read only."""

import re
import subprocess
import sys
import time

from smbus2 import SMBus

b = SMBus(int(sys.argv[1]))
end = time.monotonic() + float(sys.argv[2])
while time.monotonic() < end:
    try:
        d = b.read_i2c_block_data(0x4D, 0x00, 2)
        adc = ((d[0] & 0x3F) << 6) | (d[1] >> 2)
    except Exception:  # pylint: disable=broad-exception-caught  # a failed measurement is -1
        adc = -1  # pylint: disable=invalid-name  # a script: the loop is at module level
    o = subprocess.run(["amixer", "-c", "0", "cget", "name=Digital Playback Volume"],   # as MIXER_CGET
                       capture_output=True, text=True, check=False).stdout
    m = re.search(r": values=(\d+)", o)
    print(adc, int(m.group(1)) if m else -1, flush=True)
    time.sleep(0.2)
