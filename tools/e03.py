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
# @status:        Experimental launcher, superseded by E04
# @summary:       Test whether a completed NFC read can start OradioAP
#
# E03 runs the ordinary Oradio application through a temporary ExecStart
# override. A completed WSC read queues the same start request as long
# pressing Play. E03 isolates AP timing and repeated taps without Poll A
# traffic. E04 is the integrated path for both phones and music cards.

"""Android touch-to-connect experiment for one OradioAP session."""
import argparse
import fcntl
import os
from pathlib import Path
import subprocess
from threading import Event, Thread
import time

from e01 import LOCK_NAME, log, run
from nfc_wifi import open_wifi_file, oradio_ap_profile

ARM_SECONDS = 120
AP_REPORT_SECONDS = 30


def start_oradio_ap(control):
    # The existing command queue serialises AP starts with physical buttons.
    control.Commands.publish(
        control.CommandMessage(control.BUTTON_SOURCE, control.BUTTON_LONG_PRESS_PLAY)
    )


def experiment(control, content, stop):
    """Keep the WSC record readable for the single AP session we request."""
    arm_end = time.monotonic() + ARM_SECONDS
    requested = None
    ap_seen = False

    def on_read():
        nonlocal requested
        if stop.is_set():
            return
        # The early E03 launcher released NFC after one read. After Cancel on
        # the Galaxy there was nothing to read on a new tap. Keep one AP request
        # per run and keep presenting WSC during the portal. The rerun showed
        # a new Android offer while the same AP remained active.
        if requested is not None:
            log('e03_repeat_read', portal_active=control.web_service_active.is_set())
            return
        if time.monotonic() >= arm_end:
            return
        if not control.usb_present.is_set() or control.web_service_active.is_set():
            log('e03_request_skipped', reason='usb_absent_or_portal_active')
            return
        requested = time.monotonic()
        log('e03_ap_requested')
        start_oradio_ap(control)

    def listening_done():
        nonlocal ap_seen
        if stop.is_set() or not control.usb_present.is_set():
            return True

        now = time.monotonic()
        portal_active = control.web_service_active.is_set()
        if requested is None:
            return now >= arm_end or portal_active

        if portal_active:
            if not ap_seen:
                ap_seen = True
                # This interval ends when Oradio reports the portal active. It neither
                # starts at physical contact nor includes Wi-Fi association or opening
                # the browser. The successful retry trial measured 0.725 s here.
                log('e03_ap_active', delay_seconds=round(now - requested, 3))
            return False
        if ap_seen:
            log('e03_portal_closed')
            return True
        if now >= requested + AP_REPORT_SECONDS:
            log('e03_ap_not_confirmed')
            return True
        return False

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
    # This is an experiment launched instead of the normal ExecStart. An
    # import already starts the real control components. Keep the import
    # after --check so a profile check cannot start Oradio a second time.
    # Use the E04 worker integration for a regular deployment.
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
