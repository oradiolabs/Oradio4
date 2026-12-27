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
# @summary:       Isolate PN7160 Poll, Listen and Type 4 URI tests
#
# E01 established field detection, ISO-DEP activation and complete NDEF
# reads separately, before any Wi-Fi test. Use one mode per run for short
# feedback. Session mode exists for the original combined procedure.
# e01.sh stops Oradio for exclusive NFC access and restores it afterwards.

"""Isolated PN7160 diagnostics. Run via tools/e01.sh on the Pi."""
import argparse
from datetime import datetime, timezone
import fcntl
import json
from pathlib import Path
import select
import signal
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'Main'))
from nfc_service import LOCK_NAME
from pn7160_reader import NFCError, PN7160Reader, ReaderOffline
from nfc_type4 import uri_file
from nfc_listen import Listen, read_config, restore_config


START = time.monotonic()


# Keep wall time for cross-process correlation and seconds for elapsed
# timing. The source distinguishes observed controller events from
# tag logic and decisions. A field, an activation, a complete read
# and a phone notification are distinct observations.
def log(event, source='software', **fields):
    print(json.dumps(dict(time=datetime.now(timezone.utc).isoformat(timespec='milliseconds'),
                          seconds=round(time.monotonic() - START, 3), event=event,
                          source=source, **fields)), flush=True)


def trace(direction, packet):
    if direction != 'RX':
        return
    header = packet[:2]
    # UM11495 Table 35 defines the four manufacturer bytes in CORE_RESET_NTF.
    # Decode only the expected layout and retain the hex value for board
    # comparisons. The NXP board used in E01–E04 reported 71125005.
    if header == b'\x60\x00':
        if len(packet) == 12 and packet[7] == 4:
            hw, rom, major, minor = packet[8:]
            log('firmware', 'nci', hardware=hw, rom=rom, major=major, minor=minor,
                version_hex=packet[8:].hex(), nci=packet[5])
        else:
            log('firmware_unknown', 'nci', length=len(packet))
    elif header == b'\x61\x07' and len(packet) == 4:
        log('rf_field', 'nci', state=packet[3])
    elif header == b'\x61\x06' and len(packet) >= 5:
        log('rf_deactivated', 'nci', type=packet[3], reason=packet[4])
    elif header in (b'\x60\x07', b'\x60\x08'):
        log('error', 'nci', status=packet[3:].hex())
    elif header == b'\x41\x03' and packet[3:] == b'\0':
        log('discovery_started', 'nci')
    elif header == b'\x4f\x02' and packet[3:4] == b'\0':
        log('initialized', 'nci')


def report(message):
    if message in ('RF_DISCOVERY', 'VEN_RESET'):
        log('discovery_restarted', method=message)
    elif message.startswith('WARNING'):
        log('pmu_warning')
    else:
        log('timeout' if 'timeout' in message.lower() else 'recovery', reason=message)


def run(mode, content, stopping, *, on_read=None):
    saved = None
    # Bound the recovery loop and retain the initial two-parameter snapshot
    # across reopen attempts. E01 and E02 are short diagnostics, not service
    # supervisors. Oradio's normal service uses NFCBridge for that purpose.
    for attempt in range(4):
        reader = PN7160Reader(trace=trace, report=report)
        log('initializing', mode=mode, attempt=attempt + 1)
        try:
            if mode == 'poll':
                with reader:
                    # The Poll reference records changes in observed card presence. Do not
                    # turn a transient uncertain read into a removal or a second tap.
                    last = None
                    while not stopping():
                        observation = reader.poll()
                        if observation.state == 'present' and observation.uid != last:
                            log('type2_detected', 'derived', uid=observation.uid)
                        if observation.state != 'uncertain':
                            last = observation.uid
                        time.sleep(0.12)
            else:
                # PN7160Reader.__enter__ starts Poll, so use its transport directly.
                with reader._transport as bus:
                    bus.reset_init()
                    if saved is None:
                        saved = read_config(bus)
                    try:
                        session = Listen(bus, content, on_read=on_read, report=log)
                        session.start()
                        while not stopping():
                            session.step()
                    finally:
                        restore_config(bus, saved)
                        log('configuration_restored')
            return 0
        except (OSError, NFCError, ReaderOffline) as exc:
            log('timeout' if isinstance(exc, TimeoutError) or 'timeout' in str(exc).lower()
                else 'error', reason=str(exc))
            if stopping() or attempt == 3:
                return 1
            log('recovery', method='reopen_and_reset')
            time.sleep(0.5 * (attempt + 1))
    return 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode', choices=('poll', 'listen', 'ndef-url', 'session'))
    parser.add_argument('--url', default='https://example.org/oradio')
    args = parser.parse_args()
    try:
        content = uri_file(args.url) if args.mode in ('session', 'ndef-url') else None
    except ValueError as exc:
        parser.error(str(exc))
    stopped = False

    def stop(*_):
        nonlocal stopped
        stopped = True

    for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
        signal.signal(sig, stop)
    with open(Path.home() / LOCK_NAME, 'a') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            log('error', reason='NFC service lock busy')
            return 1
        try:
            if args.mode != 'session':
                return run(args.mode, content, lambda: stopped)

            def next_mode():
                return stopped or bool(select.select([sys.stdin], [], [], 0)[0])

            for mode in ('poll', 'listen', 'ndef-url'):
                print(f'{mode}: press Enter to finish this mode, Ctrl-C to stop',
                      file=sys.stderr)
                result = run(mode, content if mode == 'ndef-url' else None, next_mode)
                if result or stopped or not sys.stdin.readline():
                    return result
            return 0
        finally:
            log('stopped')


if __name__ == '__main__':
    sys.exit(main())
