#!/usr/bin/env python3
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
from e01_type4 import Type4, uri_file, MISSING

# UM11495 tables 35 and 81. Route ISO-DEP to the host in switched-on state.
MAP = bytes.fromhex('21 00 04 01 04 02 02')
ROUTE = bytes.fromhex('21 01 07 00 01 01 03 00 01 04')
GET_CONFIG = bytes.fromhex('20 03 03 02 32 80')
CONFIG = bytes.fromhex('20 02 07 02 32 01 20 80 01 01')
LISTEN = bytes.fromhex('21 03 03 01 80 01')
START = time.monotonic()


def log(event, source='software', **fields):
    print(json.dumps(dict(time=datetime.now(timezone.utc).isoformat(timespec='milliseconds'),
                          seconds=round(time.monotonic() - START, 3), event=event,
                          source=source, **fields)), flush=True)


def trace(direction, packet):
    if direction != 'RX':
        return
    header = packet[:2]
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


def command(bus, frame):
    bus.write(frame)
    return bus.wait_for(bytes([frame[0] + 0x20, frame[1]]))


def read_config(bus):
    # Save the two standard parameters only. Never write PMU or RF tuning.
    rsp = command(bus, GET_CONFIG)
    if (len(rsp) != 11 or rsp[4] != 2 or rsp[6] != 1 or rsp[9] != 1
            or {rsp[5], rsp[8]} != {0x32, 0x80}):
        raise NFCError('Unexpected Listen configuration response')
    return {rsp[5]: rsp[7], rsp[8]: rsp[10]}


def restore_config(bus, saved):
    bus.reset_init()
    if read_config(bus) != saved:
        command(bus, bytes([0x20, 2, 7, 2, 0x32, 1, saved[0x32], 0x80, 1, saved[0x80]]))
        if read_config(bus) != saved:
            raise NFCError('Listen configuration not restored')
    log('configuration_restored')


class Listen:
    """One static RF connection. No active poll technologies."""
    def __init__(self, bus, content, *, on_read=None):
        self.bus = bus
        self.content = content
        self.on_read = on_read
        self.deadline = None
        self.tag = None
        self.pending = None
        self.buffer = bytearray()

    def start(self):
        for frame in (MAP, CONFIG, ROUTE, LISTEN):
            log('command', opcode=frame[:2].hex())
            command(self.bus, frame)
        self.bus.state = 'DISCOVERY'

    def step(self):
        bus = self.bus
        if self.deadline and time.monotonic() >= self.deadline:
            raise TimeoutError('RF session inactive or out of credits')
        packet = bus.read_packet(0.1)
        if packet is None:
            return
        header = packet[:2]
        if header == b'\x61\x05':
            if len(packet) < 14 or packet[4:7] != b'\x02\x04\x80' or not packet[7]:
                raise NFCError('Unexpected Listen activation')
            self.tag = Type4(self.content) if self.content else None
            self.buffer.clear()
            self.pending = None
            self.maximum = min(packet[7], 254)
            bus.credits = packet[8]
            bus.state = 'ACTIVE'
            self.deadline = time.monotonic() + 3
            log('listen_activated', 'nci', max_payload=packet[7], credits=bus.credits)
        elif header == b'\x61\x06' and len(packet) >= 5:
            bus.handle_aux(packet)
            self.pending = self.tag = self.deadline = None
            self.buffer.clear()
            if packet[3] == 0:
                command(bus, LISTEN)
                bus.state = 'DISCOVERY'
            elif packet[3] in (1, 2):
                bus.state = 'SLEEP'
                self.deadline = time.monotonic() + 3
                return
            elif packet[3] != 3:
                raise NFCError('Unknown deactivation type')
            log('discovery_restarted', automatic=packet[3] == 3)
        elif header == b'\x60\x06':
            bus.handle_aux(packet)
        elif header in (b'\x00\x00', b'\x10\x00') and bus.state == 'ACTIVE':
            self.deadline = time.monotonic() + 3
            self.buffer.extend(packet[3:])
            if self.pending or len(self.buffer) > 261:
                raise NFCError('Invalid APDU sequence')
            if packet[0] == 0x10:
                return
            request = bytes(self.buffer)
            self.buffer.clear()
            response, event = self.tag.exchange(request) if self.tag else (MISSING, None)
            log('apdu', ins=request[1:2].hex(), status=response[-2:].hex())
            self.pending = response, event
        elif header != b'\x61\x07':
            raise NFCError(f'Unexpected NCI header {header.hex()}')
        while self.pending and bus.credits:
            response, event = self.pending
            chunk, rest = response[:self.maximum], response[self.maximum:]
            bus.write(bytes([0x10 if rest else 0, 0, len(chunk)]) + chunk)
            if bus.credits != 255:
                bus.credits -= 1
            self.pending = (rest, event) if rest else None
            if event and not rest:
                log(event, 'derived')
                if event == 'ndef_read_completed' and self.on_read is not None:
                    self.on_read()


def report(message):
    if message in ('RF_DISCOVERY', 'VEN_RESET'):
        log('discovery_restarted', method=message)
    elif message.startswith('WARNING'):
        log('pmu_warning')
    else:
        log('timeout' if 'timeout' in message.lower() else 'recovery', reason=message)


def run(mode, content, stopping, *, on_read=None):
    saved = None
    for attempt in range(4):
        reader = PN7160Reader(trace=trace, report=report)
        log('initializing', mode=mode, attempt=attempt + 1)
        try:
            if mode == 'poll':
                with reader:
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
                        session = Listen(bus, content, on_read=on_read)
                        session.start()
                        while not stopping():
                            session.step()
                    finally:
                        restore_config(bus, saved)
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
