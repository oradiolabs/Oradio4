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
@summary:       Self tests of how the checks judge the USB stick (STK-03 to STK-05), with recorded
    output of dd, lsblk and journalctl in place of an Oradio.
"""


import pytest
from fake_check import fake, make_check

from oradiotest.report import INCOMPLETE, PASSED, REJECTED, SKIPPED

BLOCK = 256 * 1024 * 1024  # read_block_mb = 256


def dd_block(i: int, seconds: float, intermediate: bool = True, rc: int = 0, read_ok: int = BLOCK) -> str:
    """Output of one block as the script gets it (LC_ALL=C, status=progress)."""
    lines = [f"BLOCK={i}"]
    if intermediate:  # intermediate lines of status=progress: whole seconds, the same format
        lines.append(f"{read_ok // 2} bytes ({read_ok // 2_000_000} MB, {read_ok // 2 // 1048576} MiB)"
                     f" copied, {int(seconds / 2)} s, 30.0 MB/s")
    lines += ["64+0 records in", "64+0 records out",
              (f"{read_ok} bytes ({read_ok // 1_000_000} MB, {read_ok // 1048576} MiB) copied,"
               f" {seconds} s, {read_ok / seconds / 1e6:.1f} MB/s"),
              f"RC={rc}"]
    return "\n".join(lines)


def read_test(*blocks: str, finished: bool = True) -> str:
    return "\n".join(blocks) + ("\nKLAAR" if finished else "")


# ---------- USB read test (STK-04) ----------

READ_TESTS = [
    ("vijf snelle blokken", read_test(*(dd_block(i, 9.5) for i in range(5))), 0, PASSED),
    ("zonder tussenstanden", read_test(*(dd_block(i, 9.5, intermediate=False) for i in range(5))), 0, PASSED),
    ("te traag (10 MB/s)", read_test(*(dd_block(i, 26.8) for i in range(5))), 0, REJECTED),
    ("leesfout", read_test(dd_block(0, 9.5),
                           "BLOCK=1\ndd: error reading '/dev/sda': Input/output error\nRC=1",
                           *(dd_block(i, 9.5) for i in range(2, 5))), 0, REJECTED),
    ("time-out", read_test(dd_block(0, 9.5), dd_block(1, 9.5), finished=False) + "\ntime-out na 255s", 124,
     REJECTED),
    ("blok te kort", read_test(*(dd_block(i, 9.5) for i in range(4)), dd_block(4, 9.5, read_ok=BLOCK // 2)), 0,
     REJECTED),
    ("stick te klein", "FOUT=stick kleiner dan 1280 MB", 0, INCOMPLETE),
]


@pytest.mark.check("TST-04")
@pytest.mark.parametrize("name, output, code, expected", READ_TESTS, ids=[t[0] for t in READ_TESTS])
def test_usb_read_test(name, output, code, expected):  # pylint: disable=unused-argument
    check = make_check(output, code)
    check.check_objects["stick"].usb_read_test("/dev/sda")
    step = check.ctx.outcomes["USB leestest"]
    assert step["status"] == expected, step.get("reden")
    if expected == PASSED:
        # The final line per block counts, not the intermediate line of status=progress
        assert [m["bytes"] for m in step["meetpunten"]] == [BLOCK] * 5
        assert step["gemiddelde_MB_s"] == round(5 * BLOCK / (5 * 9.5) / 1e6, 1)
        assert [m["positie_pct"] for m in step["meetpunten"]] == [0, 25, 50, 75, 100]


@pytest.mark.check("TST-05")
def test_usb_read_test_off():
    check = make_check(usb={"read_test": False})
    check.check_objects["stick"].usb_read_test("/dev/sda")
    assert check.ctx.outcomes["USB leestest"]["status"] == SKIPPED
    assert not fake(check).scripts


# ---------- USB hardware (STK-03) ----------

LSBLK_GOOD = {"PARTITION": "/dev/sda1", "FSTYPE": "vfat", "DEVICE": "/dev/sda", "TRAN": "usb",
              "MODEL": "Cruzer Blade", "SERIAL": "4C530001234567", "SIZE": "16008609792",
              "USAGE": "41%", "MPD_SONGS": "812", "SPEED": "480"}


def lsblk(**overrides) -> str:
    return "\n".join(f"{k}={v}" for k, v in {**LSBLK_GOOD, **overrides}.items())


@pytest.mark.check("TST-06")
@pytest.mark.parametrize("output, expected, in_reason", [
    (lsblk(), PASSED, ""),
    (lsblk(FSTYPE="exfat"), REJECTED, "bestandssysteem exfat"),
    (lsblk(SPEED="12"), REJECTED, "USB-snelheid 12"),
    (lsblk(SERIAL=""), REJECTED, "geen serienummer"),
    (lsblk(TRAN="sata"), REJECTED, "geen USB-apparaat"),
    ("PARTITION=\nFSTYPE=", INCOMPLETE, "niet als apparaat"),
], ids=["goed", "exfat", "usb1-snelheid", "geen-serienummer", "geen-usb", "geen-apparaat"])
def test_usb_hardware(output, expected, in_reason):
    check = make_check(output)
    usb_device = check.check_objects["stick"].usb_hardware()
    step = check.ctx.outcomes["USB hardware"]
    assert step["status"] == expected
    assert in_reason in step.get("reden", "")
    # Only a device that was found goes on to the read test
    assert usb_device == ("/dev/sda" if "DEVICE" in output else None)


# ---------- USB communication (STK-05) ----------

@pytest.mark.check("TST-07")
@pytest.mark.parametrize("output, expected", [
    ("usb 1-1: new high-speed USB device number 2 using dwc_otg\nsd 0:0:0:0: [sda] Attached SCSI removable disk",
     PASSED),
    ("usb 1-1: reset high-speed USB device number 2 using dwc_otg", REJECTED),
    ("usb 1-1: USB disconnect, device number 2", REJECTED),
    ("FAT-fs (sda1): Volume was not properly unmounted. Some data may be corrupt.", REJECTED),
    ("usb 1-1: RESET HIGH-SPEED USB device number 2", REJECTED),  # case does not matter
], ids=["schoon", "reset", "ontkoppeld", "fat-waarschuwing", "hoofdletters"])
def test_usb_communication(output, expected):
    check = make_check(output)
    check.ctx.findings.start_epoch = 1764800000
    check.check_objects["stick"].usb_communication()
    assert check.ctx.outcomes["USB communicatie"]["status"] == expected
    # Only level warning and lower: the log check judges err and higher (one verdict per line)
    assert "-p warning..debug" in fake(check).scripts[0]
    assert "--since @1764800000" in fake(check).scripts[0]
