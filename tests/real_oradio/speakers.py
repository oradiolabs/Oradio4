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
@summary:       Speakers and phase (SPK-01, SPK-02).
"""

from __future__ import annotations

import io
import math
import shlex
import struct
import subprocess
import time
import wave
from typing import Any

from oradiotest.real_oradio.config import PASSED, REJECTED, SKIPPED
from oradiotest.real_oradio.base import Base


def phase_wav(frequency: float, duration: float, polarity: int, rate: int = 48000) -> bytes:
    """Stereo WAV with a tone on both channels; polarity -1 puts the right channel in antiphase.
    Soft start and end (50 ms) to prevent clicks."""
    n = int(duration * rate)
    edge = int(0.05 * rate)
    data = bytearray()
    for i in range(n):
        fade = min(1.0, i / edge, (n - 1 - i) / edge)
        s = int(4000 * fade * math.sin(2 * math.pi * frequency * i / rate))
        data.extend(struct.pack("<hh", s, polarity * s))
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setparams((2, 2, rate, 0, "NONE", "not compressed"))  # pylint: disable=no-member  # Wave_write; pylint infers Wave_read
        w.writeframes(bytes(data))  # pylint: disable=no-member
    return buf.getvalue()


class Speakers(Base):
    """Checks: Speakers and phase (SPK-01, SPK-02)."""

    def play_until_answer(self, command: str, question: str, choices: tuple[str, ...]) -> str:
        """Play a sound on the Oradio over and over until the tester answers.
        The sound runs as a background loop on the Oradio and is stopped after the answer."""
        marker = "oradio_ec_geluid"
        loop = f"while true; do {command} >/dev/null 2>&1; sleep 0.7; done"
        # pylint: disable-next=consider-using-with  # plays while the tester listens; stopped below
        process = subprocess.Popen(self.o.ssh_command() + ["bash -c " + shlex.quote(f"bash -c {shlex.quote(loop)} {marker}")],
                                   stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                   stderr=subprocess.DEVNULL, env=self.o.env)
        try:
            while True:
                choice = self.ask(question).lower()
                if choice in choices:
                    return choice
        finally:
            self.r(f"pkill -f '[{marker[0]}]{marker[1:]}'; pkill -x speaker-test; pkill -x aplay; true", 5)
            try:
                process.wait(timeout=3)
            except subprocess.TimeoutExpired:
                process.kill()

    def s08_speakers(self):
        """Per channel the voice 'Front Left' or 'Front Right' (speaker-test -t wav), repeated
        until the tester answers. Both speakers sit in one cabinet and sound
        along; the speaker that receives the channel is clearly the loudest. Which side that is per
        channel is set in channel_to_speaker."""
        evidence: dict[str, Any] = {}
        if self.cfg["channel_test"]:
            print("Druk op Stop (muziek uit) en ga VOOR de Oradio staan.")
            self.ask("Druk op Enter om te beginnen. Luister vlakbij elke luidspreker")
            answers = []
            mapping = self.cfg.get("channel_to_speaker", {"1": "l", "2": "r"})
            for channel, text in ((1, "'Front Left'"), (2, "'Front Right'")):
                command = f"speaker-test -D default -c 2 -s {channel} -t wav -l 1"
                expected = mapping[str(channel)]
                name = "links" if expected == "l" else "rechts"
                choice = self.play_until_answer(
                    command, f"Welke luidspreker speelt {text} het HARDST (vanaf de voorkant)?"
                    " [l=links / r=rechts / g=geen geluid / q=stoppen]", ("l", "r", "g"))
                # Expected side loudest = passed; no sound or the wrong side = rejection
                # (speaker defective or wired differently).
                a = choice == expected
                if not a:
                    self.follow_up()
                evidence[f"kanaal_{channel}"] = {"verwacht": name,
                                                 "gehoord": {"l": "links", "r": "rechts", "g": "geen"}[choice]}
                answers.append(a)
            all_answers = answers
        else:
            left = self.judge("Luister dicht bij de LINKER luidspreker. Hoorbaar en zonder vervorming?")
            right = self.judge("Luister dicht bij de RECHTER luidspreker. Hoorbaar en zonder vervorming?")
            evidence = {"links": left, "rechts": right}
            all_answers = [left, right]
        if all(all_answers):
            self.record_step("08 Luidsprekers", PASSED, **evidence)
        else:
            self.record_step("08 Luidsprekers", REJECTED, reason="luidspreker niet (correct) hoorbaar", **evidence)

    def s08_phase(self):
        """SPK-02. Antiphase: the same tone on both channels, first in phase, then in antiphase.
        With correctly wired speakers 'in phase' sounds fuller and stronger. If one speaker
        has reversed polarity, it is the other way round. The tone is generated on the test computer and
        played directly via SSH with aplay: no file ends up on the Oradio."""
        if not self.cfg.get("phase_test", True):
            self.record_step("08 Fase luidsprekers", SKIPPED, reason="phase_test staat uit in de config")
            return
        f = self.cfg.get("phase_test_frequency_hz", 200)
        duration = self.cfg.get("phase_test_duration_s", 3)
        results = {}
        while True:
            for name, polarity in (("in fase", 1), ("tegenfase", -1)):
                print(f"Speelt nu: {name}")
                code, _ = self.play_wav(phase_wav(f, duration, polarity), duration + 8)
                results[name] = code
                time.sleep(0.5)
            choice = self.ask("Klonk de EERSTE toon (in fase) voller en sterker dan de tweede (tegenfase)?"
                              " [j/n/h=herhaal/q=stoppen]").lower()
            if choice in ("j", "ja", "n", "nee"):
                break
        a = choice.startswith("j")
        if not a:
            self.follow_up()
        evidence = {"frequentie_hz": f, "aplay_code": results, "eerste_voller": a}
        if a:
            self.record_step("08 Fase luidsprekers", PASSED, **evidence)
        else:
            self.record_step("08 Fase luidsprekers", REJECTED, reason="luidsprekers mogelijk in tegenfase aangesloten",
                             **evidence)

    def play_wav(self, data: bytes, timeout: float) -> tuple[int, str]:
        """Play a WAV file from the test computer on the Oradio, via aplay's stdin."""
        try:
            p = subprocess.run(self.o.ssh_command() + ["aplay -q -D default -"], input=data,
                               capture_output=True, timeout=timeout, env=self.o.env, check=False)
            return p.returncode, (p.stdout + p.stderr).decode(errors="replace").strip()
        except subprocess.TimeoutExpired:
            return 124, "time-out"
