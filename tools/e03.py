#!/usr/bin/env python3
"""One-shot Android touch-to-connect experiment for the Oradio service."""
import argparse
import fcntl
import os
from pathlib import Path
import subprocess
from threading import Event, Thread
import time

from e01 import LOCK_NAME, log, run
from e02 import open_wifi_file, oradio_ap_profile

ARM_SECONDS = 120
RF_DRAIN_SECONDS = 1
AP_REPORT_SECONDS = 30


def start_oradio_ap(control):
    # The existing command queue serialises AP starts with physical buttons.
    control.Commands.publish(
        control.CommandMessage(control.BUTTON_SOURCE, control.BUTTON_LONG_PRESS_PLAY)
    )


def experiment(control, content, stop):
    """Offer one WSC record and ask the existing AP service to start once."""
    arm_end = time.monotonic() + ARM_SECONDS
    requested = None

    def on_read():
        nonlocal requested
        if requested is not None or stop.is_set() or time.monotonic() >= arm_end:
            return
        if not control.usb_present.is_set() or control.web_service_active.is_set():
            log('e03_request_skipped', reason='usb_absent_or_portal_active')
            return
        requested = time.monotonic()
        log('e03_ap_requested')
        start_oradio_ap(control)

    def listening_done():
        now = time.monotonic()
        if requested is not None:
            # Leave the RF link available for the final response and a brief re-read.
            return stop.is_set() or now >= requested + RF_DRAIN_SECONDS
        return (stop.is_set() or now >= arm_end or not control.usb_present.is_set()
                or control.web_service_active.is_set())

    try:
        # Keep the same lock as production NFC and E01/E02.
        with open(Path.home() / LOCK_NAME, 'a') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            while not control.usb_present.is_set():
                if time.monotonic() >= arm_end or stop.wait(0.1):
                    log('e03_disarmed', reason='waiting_for_usb')
                    return
            if listening_done():
                log('e03_disarmed', reason='not_ready')
                return
            log('e03_armed', seconds_available=round(arm_end - time.monotonic(), 1))
            result = run('touch-connect', content, listening_done, on_read=on_read)
    except OSError as exc:
        log('e03_disarmed', reason=type(exc).__name__)
        return

    if result:
        log('e03_nfc_failed')
    if requested is None:
        log('e03_disarmed', reason='no_ap_request')
        return
    while not stop.is_set():
        if control.web_service_active.is_set():
            log('e03_ap_active', delay_seconds=round(time.monotonic() - requested, 3))
            return
        if time.monotonic() >= requested + AP_REPORT_SECONDS:
            log('e03_ap_not_confirmed')
            return
        stop.wait(0.1)


def load_content():
    return open_wifi_file(oradio_ap_profile(active_only=False))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--check', action='store_true',
                        help='check the saved profile and exit without starting Oradio')
    args = parser.parse_args()
    content = None
    try:
        if not args.check and os.environ.get('ORADIO_NFC_ENABLED') == '1':
            raise ValueError('E03 requires the production NFC child to be disabled')
        content = load_content()
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        log('e03_unavailable', reason=str(exc) if isinstance(exc, ValueError) else type(exc).__name__)
    if args.check:
        if content is None:
            return 1
        log('e03_profile_ready')
        return 0

    # Importing Oradio starts its normal services, so do this only in ExecStart.
    import oradio_control as control

    if content is None:
        control.main()
        return 0
    stop = Event()
    worker = Thread(target=experiment, args=(control, content, stop),
                    name='e03-touch-connect', daemon=True)
    worker.start()
    try:
        control.main()
    finally:
        stop.set()
        worker.join(timeout=8)
        if worker.is_alive():
            log('e03_shutdown_timeout')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
