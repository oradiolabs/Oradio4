#!/usr/bin/env python3
"""
  ####   #####     ##    #####      #     ####
 #    #  #    #   #  #   #    #     #    #    #
 #    #  #    #  #    #  #    #     #    #    #
 #    #  #####   ######  #    #     #    #    #
 #    #  #   #   #    #  #    #     #    #    #
  ####   #    #  #    #  #####      #     ####

Created on December 1, 2026
@author:        Henk Stevens & Olaf Mastenbroek & Onno Janssen
@copyright:     Copyright 2026, Oradio Stichting
@license:       GNU General Public License (GPL)
@organization:  Oradio Stichting
@version:       1
@email:         oradioinfo@stichtingoradio.nl
@status:        Development
@summary:       One fake program for all system commands of the simulated Oradio and the fake Oradio.

    Every script in this folder (amixer, aplay, nmcli, ...) calls it with its own name as the
    first argument. The regression test puts this folder on PATH; the full run against a fake
    Oradio (TST-23, tests/self_test/test_full_run.py) makes the same kind of script for every command
    in COMMANDS, so both use the same answers. Every call goes as one JSON line into the file from
    ORADIOTEST_LOG, so a test can check which command was called with which arguments (for example
    which sound aplay played).
"""

import json
import os
import sys
import time

# What the fake commands print: (command, argument that selects the answer) -> output.
# The argument is matched as a substring of all arguments; "" is the default for that command.
SERIAL = "5a3c9e01"
ANSWERS = {
    # vcgencmd: serial number (OTP row 28), temperature and undervoltage
    ("vcgencmd", "otp_dump"): f"28:{SERIAL}\n",
    ("vcgencmd", "measure_temp"): "temp=45.0'C\n",
    ("vcgencmd", "get_throttled"): "throttled=0x0\n",
    ("amixer", "cget"): ("numid=1,iface=MIXER,name=Digital Playback Volume\n"
                         "  ; type=INTEGER,access=rw---R--,values=2,min=0,max=207,step=0\n"
                         "  : values=150,150\n"),
    ("amixer", ""): "  : values=150\n",
    ("blockdev", ""): "16008609792\n",
    ("findmnt", "FSTYPE"): "vfat\n",
    ("findmnt", "SOURCE"): "/dev/sda1\n",
    ("findmnt", ""): "/ /dev/mmcblk0p2 ext4 rw\n",
    ("lsblk", "PKNAME"): "sda\n",
    ("lsblk", "TRAN"): "usb\n",
    ("lsblk", "MODEL"): "Cruzer Blade   \n",
    ("lsblk", "SERIAL"): "4C530001234567\n",
    ("lsblk", "SIZE"): "16008609792\n",
    ("mpc", "status"): "volume:100%\n",
    ("mpc", "lsplaylists"): "Favorieten\n",
    ("mpc", "-f"): "Jazz/a.mp3\n",
    ("nmcli", "TYPE"): "Oradio:wlan0\nOradio:802-11-wireless\n",
    ("nmcli", ""): "Oradio:wlan0\n",
    ("systemctl", "is-active"): "active\n",
    ("systemctl", "show"): "0\n",
}
# The commands the fake Oradio gets as scripts (ssh and python3 are its own, in fake_oradio/bin/)
COMMANDS = ("amixer", "aplay", "blockdev", "dd", "findmnt", "iptables", "iptables-save", "journalctl",
            "lsblk", "mpc", "nmcli", "pinctrl", "speaker-test", "sudo", "systemctl", "vcgencmd")
# The line the Oradio writes when its web service has started (FRS-01 waits for it)
WEB_STARTED = "STARTUP web service                at   5.00s"


def _answer(name: str, args: list[str]) -> str:
    joined = " ".join(args)
    for (command, key), output in ANSWERS.items():
        if command == name and key and key in joined:
            return output
    return ANSWERS.get((name, ""), "")


def main() -> int:  # pylint: disable=too-many-return-statements
    name = sys.argv[1]
    args = sys.argv[2:]

    # sudo: run the rest as a normal command (also as a fake command)
    if name == "sudo":
        while args and args[0].startswith("-"):
            args = args[1:]
        if not args:
            return 0
        os.execvp(args[0], args)

    log = os.environ.get("ORADIOTEST_LOG")
    if log:
        with open(log, "a", encoding="utf-8") as file:
            file.write(json.dumps({"time": time.time(), "command": name, "args": args}) + "\n")

    if name == "aplay" and args[-1:] == ["-"]:
        sys.stdin.buffer.read()        # a sound sent over stdin (the phase test)
    elif name == "dd":
        # an intermediate line with \r, then the final total as GNU dd prints it in the C locale
        sys.stderr.write("134217728 bytes (134 MB, 128 MiB) copied, 1 s, 134 MB/s\r")
        sys.stderr.flush()
        time.sleep(0.3)
        sys.stderr.write("\n64+0 records in\n64+0 records out\n"
                         "268435456 bytes (268 MB, 256 MiB) copied, 9.1 s, 29.5 MB/s\n")
        return 0
    elif name == "pinctrl" and args[:1] == ["get"] and len(args) > 1:
        sys.stdout.write(f"{args[1]}: op -- pn | hi\n")
        return 0
    elif name == "systemctl" and args[:2] == ["is-active", "--quiet"]:
        return 0
    elif name == "systemctl" and args[:2] == ["start", "oradio"] and os.environ.get("FAKE_ORADIO"):
        oradio_log = os.path.join(os.environ["FAKE_ORADIO"], "home", "Oradio4", "logging", "oradio.log")
        with open(oradio_log, "a", encoding="utf-8") as file:
            file.write(time.strftime("%Y-%m-%d %H:%M:%S")
                       + f" - MainThread - oradio_control.py:224 - INFO - {WEB_STARTED}\n")
        return 0

    sys.stdout.write(_answer(name, args))
    return 0


if __name__ == "__main__":
    sys.exit(main())
