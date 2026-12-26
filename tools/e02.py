#!/usr/bin/env python3
"""Read-only NFC Wi-Fi test with an already active, open OradioAP."""
import argparse
import fcntl
import os
from pathlib import Path
import signal
import subprocess
import sys
import time

from e01 import LOCK_NAME, log, run

AP_PROFILE = 'OradioAP'
UNIT = 'oradio.service'
WSC_MIME = b'application/vnd.wfa.wsc'


def tlv(field, value):
    return field.to_bytes(2, 'big') + len(value).to_bytes(2, 'big') + value


def open_wifi_file(ssid):
    ssid_bytes = ssid.encode('utf-8')
    if not 1 <= len(ssid_bytes) <= 32:
        raise ValueError('Invalid AP SSID length')
    credential = b''.join((
        tlv(0x1026, b'\x01'),           # Network Index
        tlv(0x1045, ssid_bytes),         # SSID
        tlv(0x1003, b'\x00\x01'),       # Open authentication
        tlv(0x100F, b'\x00\x01'),       # No encryption
        tlv(0x1027, b''),               # No network key
        tlv(0x1020, b'\xff' * 6),       # Unspecified enrollee
    ))
    payload = tlv(0x100E, credential)
    message = bytes([0xD2, len(WSC_MIME), len(payload)]) + WSC_MIME + payload
    return len(message).to_bytes(2, 'big') + message


def query(*args):
    result = subprocess.run(args, capture_output=True, check=True, text=True, timeout=5,
                            env={**os.environ, 'LC_ALL': 'C'})
    return result.stdout.removesuffix('\n')


def oradio_ap_profile(*, active_only):
    command = ['nmcli', '-t', '-f', 'NAME,UUID', 'connection', 'show']
    if active_only:
        command.append('--active')
    profiles = query(*command)
    active_profiles = (line.rsplit(':', 1) for line in profiles.splitlines())
    ids = [entry[1] for entry in active_profiles if len(entry) == 2 and entry[0] == AP_PROFILE]
    if len(ids) != 1 or not ids[0]:
        kind = 'active' if active_only else 'saved'
        raise ValueError(f'Expected one {kind} OradioAP profile')

    def profile_value(field):
        return query('nmcli', '-e', 'no', '-g', field, 'connection', 'show', 'uuid', ids[0])

    # A missing security setting can produce no output. Query each property
    # separately so its absence does not shift values from other settings.
    mode = profile_value('802-11-wireless.mode')
    ssid = profile_value('802-11-wireless.ssid')
    security = profile_value('802-11-wireless-security.key-mgmt')
    if mode != 'ap' or ssid != AP_PROFILE or security not in ('', '--'):
        raise ValueError('The experiment requires the standard open OradioAP profile')
    return ssid


def active_ap():
    return oradio_ap_profile(active_only=True)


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
