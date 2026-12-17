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
@summary:       The stick.
"""

from __future__ import annotations

import json
import re
import shlex
import time
from typing import Any

from oradiotest.patterns import matches
from oradiotest.real_oradio import on_oradio
from oradiotest.real_oradio.check import Check
from oradiotest.real_oradio.context import RunContext
from oradiotest.real_oradio.terminal import Ticker, progress_bar
from oradiotest.report import INCOMPLETE, PASSED, REJECTED, SKIPPED

# The outcomes this file records: the field uitslag of its checks in tests/catalogue/
OUTCOME_USB_PRESETS = "USB presets"
OUTCOME_USB_INVALID_FILES = "USB ongeldige bestanden"
OUTCOME_USB_HARDWARE = "USB hardware"
OUTCOME_USB_READ_TEST = "USB leestest"
OUTCOME_USB_COMMUNICATION = "USB communicatie"
# Check the USB content on the Oradio: presets and files that .mpdignore excludes (on_oradio/usb_content.py)
USB_CONTENT_PY = on_oradio.script("usb_content.py")


def read_test_script(device: str, blocks: int, block_mb: int, per_block: int) -> str:
    """The read test on the Oradio: blocks spread evenly over the stick, each read with dd
    (O_DIRECT, 4 MiB at a time) within per_block seconds. Prints BLOCK=, dd's progress, RC= per
    block and KLAAR at the end; FOUT= when it cannot start."""
    count = block_mb // 4  # dd blocks of 4 MiB
    return on_oradio.with_values("usb_read_test.sh", DEV=device, BLOCKS=blocks, COUNT=count,
                                 BLOCK_MB=block_mb, PER_BLOCK=per_block)


def parse_read_test(out: str, blocks: int) -> tuple[list[dict], list[dict]]:
    """The blocks read and the blocks that failed, from the output of read_test_script()."""
    results, failed = [], []
    for idx, section in re.findall(r"BLOCK=(\d+)\n(.*?)(?=BLOCK=|KLAAR|$)", out, re.S):
        # With status=progress dd prints interim lines in the same format; the last is the total.
        copied = re.findall(r"(\d+) bytes .*? copied,\s*([\d.]+) s", section)
        m = copied[-1] if copied else None
        rc = re.search(r"RC=(\d+)", section)
        position = round(int(idx) * 100 / max(blocks - 1, 1))
        if m and float(m[1]) > 0 and rc and rc.group(1) == "0":
            nbytes, secs = int(m[0]), float(m[1])
            results.append({"positie_pct": position, "bytes": nbytes, "duur_s": secs,
                            "MB_s": round(nbytes / secs / 1e6, 1)})
        else:
            failed.append({"positie_pct": position, "uitvoer": section.strip()[-200:]})
    return results, failed


def read_test_verdict(out: str, code: int, evidence: dict, u: dict) -> tuple[str, str | None]:
    """Judge the read test: an I/O error, blocks not read, reading not finished in time and a
    stick that is too slow are rejections; only a test that could not start (no size, stick too
    small: nothing measured) is incomplete. Returns (status, reason)."""
    results, average = evidence["meetpunten"], evidence["gemiddelde_MB_s"]
    error = re.search(r"FOUT=(.*)", out)
    expected = u["read_block_mb"] * 1024 * 1024
    complete = (len(results) == u["read_blocks"] and all(r["bytes"] == expected for r in results)
                and "KLAAR" in out)
    if re.search(r"Input/output error|I/O error", out, re.I):
        return REJECTED, "leesfout (I/O error) op de stick"
    if error:
        return INCOMPLETE, f"leestest niet uitgevoerd: {error.group(1)}"
    if not complete:
        if code == 124:
            return REJECTED, f"lezen niet klaar binnen {evidence['testduur_s']} s"
        return REJECTED, f"{len(evidence['mislukt'])} van de {u['read_blocks']} blokken niet gelezen"
    if average is None or average < u["min_read_mb_s"]:
        return REJECTED, f"leessnelheid {average} MB/s, minder dan {u['min_read_mb_s']} MB/s"
    return PASSED, None


class ReadProgress:
    """Progress of the read test on screen: dd reports the bytes read so far about once a second
    (status=progress); after each block its speed is shown right away."""

    def __init__(self, blocks: int, block_mb: int):
        self.blocks, self.block_mb = blocks, block_mb
        self.total_mb = blocks * block_mb
        self.block, self.bytes, self.secs = 0, 0, 0.0
        self.done_mb = 0.0
        self.ticker: Ticker | None = None

    def text(self) -> str:
        """The ticker line: progress bar, block and megabytes."""
        return (f"USB-leestest {progress_bar(self.done_mb / self.total_mb)}"
                f"  blok {min(self.block + 1, self.blocks)}/{self.blocks}  {int(self.done_mb)}/{self.total_mb} MB")

    def show(self, line: str):
        """One output line of the read test."""
        m = re.match(r"BLOCK=(\d+)", line)
        if m:
            self.block, self.bytes = int(m.group(1)), 0
        m = re.match(r"(\d+) bytes .*? copied,\s*([\d.]+) s", line)
        if m:
            self.bytes, self.secs = int(m.group(1)), float(m.group(2))
        if self.ticker is not None:
            if line.startswith("RC=") and line != "RC=0":
                self.ticker.say(f"     | blok {self.block + 1}: niet goed gelezen")
            elif line == "RC=0" and self.secs:
                position = round(self.block * 100 / max(self.blocks - 1, 1))
                self.ticker.say(f"     | {position:3}%: {self.bytes / self.secs / 1e6:.1f} MB/s")
        self.done_mb = self.total_mb if line == "KLAAR" else self.block * self.block_mb + self.bytes / 1048576
        if self.ticker is not None:
            self.ticker.text = self.text()


class Stick(Check):
    """Checks: The stick."""

    def __init__(self, ctx: RunContext):
        super().__init__(ctx)
        self.usb_device: str | None = None  # from check_usb_hardware, for check_usb_read_test

    def check_usb_content(self):
        """STK-01 and STK-02 (presets, invalid files): one script on the stick."""
        self.usb_content()

    def check_usb_hardware(self):
        """STK-03 (the stick itself); sets usb_device for check_usb_read_test."""
        self.usb_device = self.usb_hardware()

    def check_usb_read_test(self):
        """STK-04, after check_usb_hardware (needs the device) and before check_usb_communication (which then also
        sees USB resets caused by reading)."""
        if self.usb_device:
            self.usb_read_test(self.usb_device)
        elif self.cfg["usb"]["read_test"]:
            self.record_outcome(OUTCOME_USB_READ_TEST, INCOMPLETE, reason="niet uitgevoerd: geen stick gevonden (zie STK-03)")
        else:
            self.record_outcome(OUTCOME_USB_READ_TEST, SKIPPED, reason="usb.read_test staat uit in de config")

    def check_usb_communication(self):
        """STK-05: kernel messages about the stick since the fresh start."""
        self.usb_communication()

    def usb_content(self):
        """Two checks on the content of the stick, without a reference:
        1. presets: each button points to an existing folder or playlist with something playable;
           this shows the stick is readable and correctly configured;
        2. invalid files: nothing in Muziek that Muziek/.mpdignore excludes."""
        t0 = time.monotonic()
        with Ticker("USB-inhoud controleren (presets, ongeldige bestanden)", self.cfg["usb"]["timeout_s"]):
            code, out = self.r(f"python3 -c {shlex.quote(USB_CONTENT_PY)}", self.cfg["usb"]["timeout_s"])
        self.run_data["usb_controle_duur_s"] = round(time.monotonic() - t0, 1)
        try:
            o = json.loads(out.strip().splitlines()[-1])
        except (ValueError, IndexError):
            reason = (f"geen antwoord binnen {self.cfg['usb']['timeout_s']} s" if code == 124
                      else "controle niet uitgevoerd")
            self.record_outcome(OUTCOME_USB_PRESETS, INCOMPLETE, reason=reason, uitvoer=out[-300:])
            self.record_outcome(OUTCOME_USB_INVALID_FILES, INCOMPLETE, reason="controle niet uitgevoerd")
            return
        # 1. Presets
        p = o.get("presets", {})
        errors = [f"{k} '{v.get('naam')}': {v['fout']}" for k, v in p.items() if v.get("fout")]
        if o.get("presets_fout"):
            errors.insert(0, f"presets.json niet leesbaar: {o['presets_fout']}")
        if errors:
            self.record_outcome(OUTCOME_USB_PRESETS, REJECTED, reason="; ".join(errors), presets=p)
        else:
            self.record_outcome(OUTCOME_USB_PRESETS, PASSED, presets=p)
        # 2. Invalid files
        evidence = {"aantal": o.get("ongeldig_aantal"), "voorbeelden": o.get("ongeldig", [])[:20],
                    "extra_mpdignore": o.get("extra_mpdignore", [])}
        if not o.get("mpdignore"):
            self.record_outcome(OUTCOME_USB_INVALID_FILES, REJECTED,
                                reason=f"Muziek/.mpdignore niet leesbaar: {o.get('mpdignore_fout')}", **evidence)
        elif o.get("ongeldig_aantal"):
            self.record_outcome(OUTCOME_USB_INVALID_FILES, REJECTED,
                                reason=f"{o['ongeldig_aantal']} ongeldig(e) bestand(en), bv. {', '.join(o['ongeldig'][:5])}",
                                **evidence)
        else:
            self.record_outcome(OUTCOME_USB_INVALID_FILES, PASSED, **evidence)

    def usb_hardware(self) -> str | None:
        """The device mounted on /media/oradio: a USB device, with the filesystem and USB speed the
        Oradio4 (also a Raspberry Pi 3A+) expects and a serial number of its own. Returns the device (/dev/sdX) for the read
        test, or None when it cannot be determined."""
        u = self.cfg["usb"]
        script = on_oradio.script("usb_hardware.sh")
        with Ticker("USB-stick zelf controleren", 10):
            _, out = self.r(script, 10)
        info = on_oradio.values(out)
        self.run_data["usb_hardware"] = info
        device = info.get("DEVICE", "")
        if not device:
            self.record_outcome(OUTCOME_USB_HARDWARE, INCOMPLETE, reason="USB-stick niet als apparaat te vinden",
                                uitvoer=out[-300:], **info)
            return None
        problems = []
        if info.get("TRAN") != "usb":
            problems.append(f"geen USB-apparaat ({info.get('TRAN') or '?'})")
        if info.get("FSTYPE") != u["filesystem"]:
            problems.append(f"bestandssysteem {info.get('FSTYPE') or '?'} in plaats van {u['filesystem']}")
        if info.get("SPEED") != str(u["speed_mbps"]):
            problems.append(f"USB-snelheid {info.get('SPEED') or '?'} Mbps in plaats van {u['speed_mbps']}")
        if not info.get("SERIAL"):
            problems.append("stick heeft geen serienummer")
        if problems:
            self.record_outcome(OUTCOME_USB_HARDWARE, REJECTED, reason="; ".join(problems), **info)
        else:
            self.record_outcome(OUTCOME_USB_HARDWARE, PASSED, **info)
        return device

    def usb_read_test(self, device: str):
        """Read test of the stick itself: blocks spread evenly from start to end, read straight from
        the device (O_DIRECT, so not from the cache), nothing written. An I/O error, blocks that
        cannot be read, reading that does not finish in time and a stick that is too slow are
        rejections; only a test that cannot start (size unknown, stick too small) is incomplete."""
        u = self.cfg["usb"]
        if not u["read_test"]:
            # Off in the config; in which suites it runs is in tests/catalogue/STK-04.yaml
            self.record_outcome(OUTCOME_USB_READ_TEST, SKIPPED, reason="usb.read_test staat uit in de config")
            return
        blocks, block_mb = u["read_blocks"], u["read_block_mb"]
        # Per block: twice the time it takes at the minimum speed, at least 15 s
        per_block = max(15, int(2 * block_mb / u["min_read_mb_s"]))
        print(f"USB-leestest: {blocks} x {block_mb} MB lezen (hoogstens {blocks * per_block} s)...")
        progress = ReadProgress(blocks, block_mb)
        t0 = time.monotonic()
        with Ticker(progress.text(), blocks * per_block) as ticker:
            progress.ticker = ticker
            code, out = self.o.run_stream(read_test_script(device, blocks, block_mb, per_block),
                                          blocks * per_block + 30, progress.show)
        self.judge_read_test(out, code, round(time.monotonic() - t0, 1))

    def judge_read_test(self, out: str, code: int, duration: float):
        """STK-04 from the output of read_test_script()."""
        u = self.cfg["usb"]
        results, failed = parse_read_test(out, u["read_blocks"])
        total_bytes = sum(r["bytes"] for r in results)
        total_time = sum(r["duur_s"] for r in results)
        evidence: dict[str, Any]
        evidence = {"meetpunten": results, "mislukt": failed,
                    "gemiddelde_MB_s": round(total_bytes / total_time / 1e6, 1) if total_time else None,
                    "gelezen_MB": round(total_bytes / 1e6), "testduur_s": duration}
        self.run_data["usb_leestest"] = evidence
        status, reason = read_test_verdict(out, code, evidence, u)
        self.record_outcome(OUTCOME_USB_READ_TEST, status, reason=reason, **evidence)

    def usb_communication(self):
        """Kernel messages since the fresh start (or boot) that point to a problem with the stick or
        the USB connection, such as a reset or disconnect. Only messages below priority err: those
        of err and higher (I/O and FAT errors) belong to the log checks (LOG-01, LOG-02), so a
        line is judged by one step only."""
        since = f"--since @{self.findings.start_epoch}" if self.findings.start_epoch else "-b"
        code, out = self.r(f"sudo -n journalctl -k -p warning..debug {since} -o cat --no-pager", 10)
        if code != 0:
            self.record_outcome(OUTCOME_USB_COMMUNICATION, INCOMPLETE, reason="kernelmeldingen niet leesbaar",
                                uitvoer=out[-300:])
            return
        patterns = self.cfg["usb"]["kernel_patterns"]
        found = list(dict.fromkeys(line for line in out.splitlines() if matches(line, patterns)))
        if found:
            self.record_outcome(OUTCOME_USB_COMMUNICATION, REJECTED, reason=f"{len(found)} verdachte kernelmelding(en)",
                                meldingen=found[:20])
        else:
            self.record_outcome(OUTCOME_USB_COMMUNICATION, PASSED, vanaf="verse start" if self.findings.start_epoch else "boot")
