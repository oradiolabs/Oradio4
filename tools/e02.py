#!/usr/bin/env python3
#  ####   #####     ##    #####      #     ####
# #    #  #    #   #  #   #    #     #    #    #
# #    #  #    #  #    #  #    #     #    #    #
# #    #  #####   ######  #    #     #    #    #
# #    #  #   #   #    #  #    #     #    #    #
#  ####   #    #  #    #  #####      #     ####
#
# @author:        Oradio4 contributors
# @copyright:     Oradio Stichting
# @license:       GNU General Public License (GPL)
# @organization:  Oradio Stichting
# @version:       See Git history
# @email:         oradioinfo@stichtingoradio.nl
# @status:        Hardware diagnostic
# @summary:       Test Wi-Fi NFC against an already active OradioAP
#
# Starting the access point before the tap separates WSC processing on
# Android or iOS from AP startup latency. Oradio stays up to host the
# existing portal. A temporary service override removes its NFC child,
# and this tool uses the usual NFC lock. It does not start OradioAP.

"""Read-only NFC Wi-Fi test with an already active, open OradioAP."""
import argparse
import fcntl
from pathlib import Path
import signal
import subprocess
import sys
import time

from e01 import LOCK_NAME, log, run

from nfc_wifi import active_ap, open_wifi_file, query

UNIT = 'oradio.service'


def check_oradio():
    pid = int(query('systemctl', 'show', '-p', 'MainPID', '--value', UNIT))
    if pid <= 0:
        raise ValueError('Oradio must be running with its NFC child disabled for E02')
    # Inspect only whether the running service can spawn its NFC child.
    # Reading the drop-in on disk would not prove it was applied at restart.
    # Never print the rest of the environment. The lock still independently
    # verifies exclusive access before the test touches the controller.
    environment = Path(f'/proc/{pid}/environ').read_bytes().split(b'\0')
    if b'ORADIO_NFC_ENABLED=1' in environment:
        raise ValueError('Disable the production NFC child before running E02')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--check', action='store_true',
                        help='check the active AP and service without using NFC')
    args = parser.parse_args()
    stopped = False

    def stop(*_):
        nonlocal stopped
        stopped = True

    for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
        signal.signal(sig, stop)

    try:
        check_oradio()
        # A visible and active AP is the control condition for E02. If the
        # handset reads the NDEF but does not show a Wi-Fi offer, this test has
        # excluded AP startup delay. It has not proved what the mobile OS did
        # internally, so record the actual on-screen and network observations.
        ssid = active_ap()
        log('e02_ready', ssid=ssid, authentication='open')
        if args.check:
            return 0
        with open(Path.home() / LOCK_NAME, 'a') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            deadline = time.monotonic() + 60
            result = run('ndef-wifi', open_wifi_file(ssid),
                         lambda: stopped or time.monotonic() >= deadline)
            log('e02_stopped', reason='signal' if stopped else
                'timeout' if time.monotonic() >= deadline else 'exit')
            return result
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        # Subprocess diagnostics can include profile contents. Print failures without them.
        log('e02_error', reason=str(exc) if isinstance(exc, ValueError) else type(exc).__name__)
        return 1


if __name__ == '__main__':
    sys.exit(main())
