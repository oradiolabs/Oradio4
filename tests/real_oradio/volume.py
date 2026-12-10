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
@summary:       Volume knob (VOL-01), with the range from Main/volume_control.py on the Oradio.
"""

from __future__ import annotations

import re
import shlex
import subprocess
import time

from oradiotest import device
from oradiotest.real_oradio.config import INCOMPLETE, PASSED, REJECTED
from oradiotest.real_oradio.base import Base

# Measure the volume knob (MCP3021 at 0x4D) and the mixer value together, about 5 times per second.
# Per line: "<adc> <mixer>" (-1 if a measurement fails). Read only.
VOLUME_PY = r'''
import re, subprocess, sys, time
from smbus2 import SMBus
b = SMBus(int(sys.argv[1]))
end = time.monotonic() + float(sys.argv[2])
while time.monotonic() < end:
    try:
        d = b.read_i2c_block_data(0x4D, 0x00, 2); adc = ((d[0] & 0x3F) << 6) | (d[1] >> 2)
    except Exception:
        adc = -1
    o = subprocess.run(["amixer", "-c", "0", "cget", "name=Digital Playback Volume"],
                       capture_output=True, text=True).stdout
    m = re.search(r": values=(\d+)", o)
    print(adc, int(m.group(1)) if m else -1, flush=True)
    time.sleep(0.2)
'''

def rank_correlation(x: list[int], y: list[int]) -> float | None:
    """Spearman rank correlation: 1 = y always rises along with x, 0 = no relation."""
    def ranks(w):
        order = sorted(range(len(w)), key=lambda i: w[i])
        r = [0.0] * len(w)
        i = 0
        while i < len(w):
            j = i
            while j + 1 < len(w) and w[order[j + 1]] == w[order[i]]:
                j += 1
            for k in range(i, j + 1):
                r[order[k]] = (i + j) / 2
            i = j + 1
        return r
    rx, ry = ranks(x), ranks(y)
    n = len(rx)
    mx, my = sum(rx) / n, sum(ry) / n
    sx = sum((a - mx) ** 2 for a in rx) ** 0.5
    sy = sum((b - my) ** 2 for b in ry) ** 0.5
    if sx == 0 or sy == 0:
        return None
    return sum((a - mx) * (b - my) for a, b in zip(rx, ry, strict=True)) / (sx * sy)


class KnobWatch:
    """The measured lines of VOLUME_PY while the tester turns the knob: the (adc, mixer) points,
    and whether the volume went down and up. A direction counts once the volume moved at least
    step_min away from the highest (for down) or lowest (for up) value seen so far."""

    def __init__(self, step_min: int):
        self.step_min = step_min
        self.points: list[tuple[int, int]] = []
        self.raw: list[str] = []
        self.down = self.up = False
        self.top: int | None = None
        self.bottom: int | None = None

    def add(self, line: str) -> None:
        """One output line of VOLUME_PY: "<adc> <mixer>" (-1 when a measurement failed)."""
        self.raw.append(line)
        parts = line.split()
        if len(parts) != 2 or not all(d.lstrip("-").isdigit() for d in parts):
            return
        adc, mix = int(parts[0]), int(parts[1])
        self.points.append((adc, mix))
        if adc < 0 or mix < 0:
            return
        self.top = mix if self.top is None else max(self.top, mix)
        self.bottom = mix if self.bottom is None else min(self.bottom, mix)
        if not self.down and self.top - mix >= self.step_min:
            self.down = True
            print("  zachter: gezien")
        if not self.up and mix - self.bottom >= self.step_min:
            self.up = True
            print("  harder: gezien")

    def missing_directions(self) -> str | None:
        """The reason when the volume did not go both ways, else None."""
        if self.down and self.up:
            return None
        missing = ", ".join(r for r, seen in (("zachter", self.down), ("harder", self.up)) if not seen)
        return f"volume ging niet beide kanten op mee ({missing} niet gezien)"


class Volume(Base):
    """Checks: Volume knob (VOL-01), with the range from Main/volume_control.py on the Oradio."""

    def volume_limits(self) -> dict:
        """The volume range from Main/volume_control.py, with the mixer maximum that amixer reports.
        Raises ValueError when they cannot be read."""
        if not self.main:
            raise ValueError(f"waarden uit Main/ niet te lezen ({self.main_error})")
        _, out = self.r("amixer -c 0 cget name='Digital Playback Volume'", 10)
        m = re.search(r"max=(\d+)", out)
        if not m:
            raise ValueError("mixerbereik niet te lezen (amixer)")
        return self.limits_from_main(self.main["volume"], int(m.group(1)), self.cfg["volume"])

    @staticmethod
    def limits_from_main(volume: dict, mixer_max: int, v: dict) -> dict:
        """Mixer range for VOL_MIN..VOL_MAX, and the volume change that turning the knob
        min_range_adc should give along the line from Main/ (the old fixed 30)."""
        low, high = device.mixer_range(volume, mixer_max)
        per_adc = (high - low) / (volume["ADC_MAX"] - volume["ADC_MIN"])
        return {"mixer_min": low, "mixer_max": high, "adc_min": volume["ADC_MIN"], "adc_max": volume["ADC_MAX"],
                "min_range_mixer": int(v["min_range_adc"] * per_adc)}

    def s07_volume(self):
        """Does the volume follow the knob? The tester turns the knob down and up once; the
        script follows the knob (ADC) and the set volume (mixer) live and stops by itself as
        soon as the volume has followed the knob in both directions, within a maximum waiting time."""
        try:
            limits = self.volume_limits()
        except ValueError as e:
            self.record_step("07 Volume", INCOMPLETE, reason=str(e))
            return
        v = {**self.cfg["volume"], **limits}
        self.ask("Druk op Play en wacht tot je muziek hoort. Druk dan op Enter")
        print("Draai de volumeknop een keer flink zachter en weer harder (of andersom)")
        watch, followed = self.watch_knob(v)
        if followed:
            print("  volume volgt de knop, je kunt stoppen met draaien")
        else:
            print(f"  geen goede volumeverandering gezien binnen {int(float(v.get('timeout_s', 20)))} s")
        _, errors, measured = self.volume_follows(watch.points, v)
        missing = watch.missing_directions()
        if missing:
            errors.insert(0, missing)
        heard = self.judge("Volgde het hoorbare volume de knop, zonder vervorming?")
        evidence = {"metingen": len(watch.points), "zachter_gezien": watch.down, "harder_gezien": watch.up,
                    "gehoord": heard, "grenzen_uit_main": limits, **measured}
        if measured["metingen_geldig"] < 5:
            self.record_step("07 Volume", INCOMPLETE, reason="te weinig metingen",
                             uitvoer="".join(watch.raw)[-300:], **evidence)
        elif not errors and followed and heard:
            self.record_step("07 Volume", PASSED, **evidence)
        else:
            self.record_step("07 Volume", REJECTED,
                             reason="; ".join(errors) or "hoorbaar volume volgde de knop niet, of vervormd", **evidence)

    def watch_knob(self, v: dict) -> tuple[KnobWatch, bool]:
        """Run VOLUME_PY on the Oradio and follow its lines live, until the volume followed the knob
        in both directions or the time is up: (what was measured, followed)."""
        limit = float(v.get("timeout_s", 20))
        command = self.o.ssh_command() + ["bash -c " + shlex.quote(
            f"$HOME/.venv/bin/python3 -c {shlex.quote(VOLUME_PY)} {self.cfg['i2c_bus']} {limit}")]
        # pylint: disable-next=consider-using-with  # read live while the tester turns the knob
        process = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                   stderr=subprocess.STDOUT, text=True, env=self.o.env)
        watch = KnobWatch(v["min_range_mixer"])
        deadline = time.monotonic() + limit + 5
        try:
            for line in process.stdout or []:
                watch.add(line)
                if watch.down and watch.up and self.volume_follows(watch.points, v)[0]:
                    return watch, True
                if time.monotonic() > deadline:
                    break
        finally:
            process.kill()
            process.wait()
        return watch, False

    @staticmethod
    def volume_follows(points: list[tuple[int, int]], v: dict) -> tuple[bool, list[str], dict]:
        """Judge the measured (adc, mixer) points: enough knob movement, enough volume change,
        and the volume moving with the knob. Returns (ok, reasons, report values)."""
        pairs = [p for p in points if p[0] >= 0 and p[1] >= 0]
        adc = [p[0] for p in pairs]
        mix = [p[1] for p in pairs]
        corr = rank_correlation(adc, mix) if len(pairs) >= 5 else None
        measured = {"metingen_geldig": len(pairs),
                    "adc_bereik": [min(adc), max(adc)] if adc else None,
                    "mixer_bereik": [min(mix), max(mix)] if mix else None,
                    "correlatie": round(corr, 2) if corr is not None else None}
        errors = []
        if not adc or max(adc) - min(adc) < v.get("min_range_adc", 300):
            errors.append("knop te weinig gedraaid of ADC reageert niet")
        if not mix or max(mix) - min(mix) < v["min_range_mixer"]:
            errors.append("volume veranderde te weinig")
        outside = [m for m in mix if not v["mixer_min"] - 1 <= m <= v["mixer_max"] + 1]
        if outside:
            errors.append(f"volume buiten het bereik uit Main/ ({v['mixer_min']}–{v['mixer_max']}): "
                          f"{min(outside)}–{max(outside)}")
        if corr is None or corr < v.get("min_correlation", 0.8):
            errors.append("volume volgt de knop niet")
        return not errors, errors, measured
