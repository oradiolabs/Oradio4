#!/usr/bin/env python3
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
