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
# @status:        Development
# @summary:       PN7160 transport and Type 2 music-card reader
#
# The Pi 3A+ implementation uses NCI 2.0 over I²C. Readiness is indicated by
# IRQ and VEN resets the controller. NFCService holds the process lock
# while either this reader or CombinedPN7160Reader owns the transport.
# This module is the Poll A baseline and fallback for music cards. Keep
# ISO-DEP APDU handling and portal decisions out of this transport.
# For the verified NXP and Elechouse setups see EXPERIMENT.md.

"""Standalone PN7160 reader based on the Oradio v0.4 hardware reference."""

from __future__ import annotations

import argparse
import errno
import sys
import time
from dataclasses import dataclass
from typing import Callable, Optional

# UM11495 describes the NCI 2.0 reset/RSP/NTF/INIT sequence. The reset
# payload 0x00 keeps the configuration. Reinitialization alone is not
# an undo operation for Listen settings, which the combined reader
# snapshots separately. The proprietary activation follows the Oradio
# reference. The PMU command below reads a board-specific setting.
CMD_RESET = bytes.fromhex("20 00 01 00")
CMD_INIT = bytes.fromhex("20 01 02 00 00")
CMD_PROP_ACT = bytes.fromhex("2F 02 00")
CMD_GET_PMU_CFG = bytes.fromhex("20 03 03 01 A0 0E")
PMU_CFG_RESPONSE_PREFIX = bytes.fromhex("40 03 10 00 01 A0 0E 0B")
ELECHOUSE_5V_PMU_CFG = bytes.fromhex("11 01 C2 B2 00 B2 1E 1F 00 D0 0C")
CMD_DISCOVER_A = bytes.fromhex("21 03 03 01 00 01")
CMD_DEACT_IDLE = bytes.fromhex("21 06 01 00")
CARD_POLL_INTERVAL = 0.2
I2C_NACK_ERRNOS = {errno.ENXIO, getattr(errno, "EREMOTEIO", errno.ENXIO)}


class NFCError(Exception):
    """Recoverable PN7160, NCI or tag-read problem."""


class ReaderUnavailable(NFCError):
    """The optional I²C bus or reader did not respond at startup."""


class TagReadTimeout(NFCError):
    """No response to the tag READ within its response deadline."""


class NFCLinkLost(NFCError):
    """NCI reports a tag/interface deactivation while reading."""


@dataclass(frozen=True)
class TagInfo:
    uid: str
    credits: int
    protocol: int
    interface: int


def hexstr(data: bytes) -> str:
    return data.hex(" ").upper()


def parse_activation(packet: bytes) -> TagInfo:
    """NCI RF_INTF_ACTIVATED_NTF, NFC-A passive / Type 2 / Frame RF interface.

    Uses the format observed in Oradio4 testing:
      61 05 18 01 01 02 00 FF 01 0D 44 00 07 <7-byte UID> ...
    """
    if len(packet) < 13 or packet[:2] != b"\x61\x05":
        raise NFCError(f"Not an activation notification: {hexstr(packet)}")
    if len(packet) != 3 + packet[2]:
        raise NFCError("RF_INTF_ACTIVATED_NTF length mismatch")
    body = packet[3:]
    if len(body) < 10:
        raise NFCError("Activation body too short")
    interface, protocol, technology = body[1], body[2], body[3]
    if (interface, protocol, technology) != (1, 2, 0):
        raise NFCError(
            f"Unsupported card: interface={interface}, protocol={protocol}, "
            f"technology={technology}; only NFC-A Type 2 Frame supported"
        )
    credits = body[5]
    tech_len = body[6]
    tech_params = body[7:7 + tech_len]
    if len(tech_params) != tech_len or len(tech_params) < 4:
        raise NFCError("Incomplete NFC-A activation parameters")
    uid_len = tech_params[2]
    uid_bytes = tech_params[3:3 + uid_len]
    # The RF parser understands the NFC-A UID lengths. NFCService further
    # limits its music-card convention and persistent cache to seven bytes.
    # An activation or UID does not determine the card's assigned source.
    if uid_len not in (4, 7, 10) or len(uid_bytes) != uid_len:
        raise NFCError(f"Invalid NFC-A UID length {uid_len}")
    return TagInfo(uid=uid_bytes.hex(":").upper(), credits=credits,
                   protocol=protocol, interface=interface)


def parse_ntag_read(packet: bytes) -> bytes:
    """Return 16 NTAG memory bytes, checking NCI RF status byte."""
    if len(packet) < 4 or packet[:2] != b"\x00\x00" or len(packet) != packet[2] + 3:
        raise NFCError(f"Not a valid NCI data frame: {hexstr(packet)}")
    payload = packet[3:]
    if len(payload) != 17:
        raise NFCError(f"NTAG READ returned {len(payload)} bytes; expected 17")
    status = payload[-1]
    if status != 0:
        labels = {0xB0: "RF_TRANSMISSION_ERROR", 0xB1: "RF_PROTOCOL_ERROR",
                  0xB2: "RF_TIMEOUT_ERROR"}
        raise NFCError(f"Tag READ status 0x{status:02X} "
                       f"({labels.get(status, 'UNKNOWN')})")
    return payload[:-1]


def decode_type2_tlvs(memory: bytes) -> tuple[Optional[bytes], str]:
    """Parse TLVs in the Type 2 user area, skipping Lock/Memory Control TLVs."""
    pos = 0
    while pos < len(memory):
        tag = memory[pos]
        pos += 1
        if tag == 0x00:  # NULL
            continue
        if tag == 0xFE:  # Terminator
            return None, "No NDEF TLV before terminator"
        if pos >= len(memory):
            return None, "TLV length not yet read"
        size = memory[pos]
        pos += 1
        if size == 0xFF:
            if pos + 2 > len(memory):
                return None, "Extended TLV length not yet read"
            size = int.from_bytes(memory[pos:pos+2], "big")
            pos += 2
        if pos + size > len(memory):
            return None, f"TLV 0x{tag:02X} incomplete, needs {pos+size} bytes"
        if tag == 0x03:
            return memory[pos:pos+size], ""
        pos += size
    return None, "NDEF TLV not found in read data"


class _NCITransport:
    """Small NCI 2.0 transport for observed PN7160 / NTAG behavior."""

    def __init__(self, bus_id: int, address: int, chip: str, ven: int, irq: int,
                 trace: Callable[[str, bytes], None]):
        self.bus_id, self.address = bus_id, address
        self.chip, self.ven, self.irq = chip, ven, irq
        self.trace = trace
        self.gpio = None
        self.bus = None
        self.credits = 0
        self.state = "OFF"

    def __enter__(self):
        # Delayed imports permit --self-test on any computer without Pi packages.
        import gpiod
        from gpiod.line import Direction, Value
        from smbus2 import SMBus
        self._active = Value.ACTIVE
        self._inactive = Value.INACTIVE
        self.gpio = gpiod.request_lines(
            self.chip, consumer="oradio-pn7160",
            config={
                self.ven: gpiod.LineSettings(direction=Direction.OUTPUT,
                                             output_value=Value.INACTIVE),
                self.irq: gpiod.LineSettings(direction=Direction.INPUT),
            },
        )
        try:
            self.bus = SMBus(self.bus_id)
        except Exception as exc:
            self.gpio.release()
            self.gpio = None
            if isinstance(exc, FileNotFoundError):
                raise ReaderUnavailable(f"/dev/i2c-{self.bus_id} unavailable") from exc
            raise
        return self

    def __exit__(self, exc_type, exc, tb):
        try:
            if self.gpio is not None:
                self.gpio.set_value(self.ven, self._inactive)
        finally:
            try:
                if self.bus is not None:
                    self.bus.close()
            finally:
                if self.gpio is not None:
                    self.gpio.release()
        self.state = "OFF"

    def irq_high(self) -> bool:
        return self.gpio.get_value(self.irq) == self._active

    def write(self, data: bytes) -> None:
        from smbus2 import i2c_msg
        self.trace("TX", data)
        self.bus.i2c_rdwr(i2c_msg.write(self.address, data))

    def read_packet(self, timeout: float) -> Optional[bytes]:
        from smbus2 import i2c_msg
        deadline = time.monotonic() + max(0, timeout)
        while not self.irq_high():
            if time.monotonic() >= deadline:
                return None
            time.sleep(0.003)

        def read_n(n: int) -> bytes:
            msg = i2c_msg.read(self.address, n)
            self.bus.i2c_rdwr(msg)
            return bytes(msg)

        # The PN7160 exposes the three-byte NCI header followed by its payload.
        # There is no extra I²C framing, length byte or CRC to strip here.
        # The split read and IRQ timing were exercised on the Pi. Keep these
        # transport details here so Poll and Listen use one implementation.
        header = read_n(3)
        length = header[2]
        if length > 254:
            raise NFCError(f"Invalid NCI length {length}")
        payload = read_n(length) if length else b""
        frame = header + payload
        self.trace("RX", frame)
        return frame

    def handle_aux(self, pkt: bytes) -> Optional[str]:
        if pkt[:2] == b"\x60\x06":  # CORE_CONN_CREDITS_NTF
            b = pkt[3:]
            if len(b) >= 3 and b[0] >= 1:
                pos = 1
                for _ in range(b[0]):
                    if pos + 2 > len(b):
                        break
                    conn_id, delta = b[pos], b[pos + 1]
                    if conn_id == 0:
                        self.credits += delta
                    pos += 2
            return "credits"
        if pkt[:2] == b"\x61\x06":  # RF_DEACTIVATE_NTF
            self.state = "DISCOVERY" if len(pkt) >= 4 and pkt[3] == 3 else "IDLE"
            return "rf_deactivated"
        if pkt[:2] in (b"\x60\x07", b"\x60\x08"):
            return "nci_error"
        return None

    # While waiting for a control response, auxiliary notifications can
    # arrive first. Keep their credit and deactivation effects. This helper
    # is not an event queue. Discovery and APDU traffic should be read
    # by the current role's state machine after the command completes.
    def wait_for(self, header: bytes, timeout: float = 1.5) -> bytes:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            pkt = self.read_packet(deadline - time.monotonic())
            if pkt is None:
                break
            if pkt[:len(header)] == header:
                if len(pkt) < 4 or pkt[3] != 0:
                    raise NFCError(f"NCI response indicates error: {hexstr(pkt)}")
                return pkt
            self.handle_aux(pkt)
        raise NFCError(f"Timeout waiting for {hexstr(header)}")

    def reset_init(self) -> None:
        # The 150 ms low and high waits are conservative hardware timings from
        # the reference. Confirm timing on both boards before shortening them.
        # Absence at first reset is handled differently from a running reader
        # that loses contact. The optional module should not stop Oradio.
        self.gpio.set_value(self.ven, self._inactive)
        time.sleep(0.15)
        self.gpio.set_value(self.ven, self._active)
        time.sleep(0.15)
        self.state = "IDLE"
        self.credits = 0
        try:
            self.write(CMD_RESET)
        except OSError as exc:
            if exc.errno in I2C_NACK_ERRNOS:
                raise ReaderUnavailable(
                    f"No reset acknowledgement on I²C bus {self.bus_id} at 0x{self.address:02x}"
                ) from exc
            raise
        self.wait_for(b"\x40\x00")
        ntf = self.read_packet(1.5)
        if ntf is None or ntf[:2] != b"\x60\x00":
            raise NFCError(f"Missing CORE_RESET_NTF: {hexstr(ntf or b'')}")
        self.write(CMD_INIT)
        self.wait_for(b"\x40\x01")
        self.write(CMD_PROP_ACT)
        self.wait_for(b"\x4F\x02")
        self.state = "IDLE"

    def discover(self) -> None:
        if self.state != "IDLE":
            raise NFCError(f"RF_DISCOVER requested from {self.state} (expected IDLE)")
        self.write(CMD_DISCOVER_A)
        self.wait_for(b"\x41\x03")
        self.state = "DISCOVERY"

    def deact_to_idle(self, *, retry_nack=False) -> int:
        """Return the number of I²C retries needed to send RF_DEACTIVATE."""
        if self.state == "IDLE":
            return 0
        # The controller may be in standby after Listen-only discovery.
        # UM11495 §4.2.3 calls for resending the full frame on an I²C NACK.
        # E04 saw ENXIO just after returning from Listen-only discovery. On the
        # updated NXP setup one full-command retransmission was needed and
        # normal discovery resumed. The standby explanation is consistent
        # with UM11495 but was not measured electrically. Bound this retry to
        # the transition that requests it and to NACK-like write errors. A
        # reply timeout is different because the command may have arrived.
        # The 10 ms pause is a tested allowance, not a datasheet minimum.
        max_retries = 2 if retry_nack else 0
        for retries in range(max_retries + 1):
            try:
                self.write(CMD_DEACT_IDLE)
                break
            except OSError as exc:
                if exc.errno not in I2C_NACK_ERRNOS or retries == max_retries:
                    raise
                time.sleep(0.01)
        self.wait_for(b"\x41\x06")
        # In POLL_ACTIVE the controller may send a separate RF_DEACTIVATE_NTF.
        # Consume it before starting discovery; in DISCOVERY it may be omitted.
        deadline = time.monotonic() + 0.25
        while time.monotonic() < deadline:
            pkt = self.read_packet(max(0, deadline - time.monotonic()))
            if pkt is None:
                break
            self.handle_aux(pkt)
            if pkt[:2] == b"\x61\x06":
                break
        self.state = "IDLE"
        self.credits = 0
        return retries

    def read_four_pages(self, page: int, timeout: float = 0.85) -> bytes:
        if self.state != "ACTIVE":
            raise NFCError("READ while not ACTIVE")
        # NFC data connections are credit-based. If a credit arrives late,
        # consume it before transmitting another data packet.
        credit_deadline = time.monotonic() + timeout
        while self.credits <= 0 and time.monotonic() < credit_deadline:
            pkt = self.read_packet(credit_deadline - time.monotonic())
            if pkt is None:
                break
            kind = self.handle_aux(pkt)
            if kind == "rf_deactivated":
                raise NFCLinkLost("RF_DEACTIVATE_NTF before READ")
            if kind == "nci_error":
                raise NFCError(f"NCI interface error: {hexstr(pkt)}")
        if self.credits <= 0:
            raise NFCError("No NCI connection credit")

        # This is the Type 2 READ opcode followed by its starting page. The
        # four-page reply is used both for presence and for card memory. An
        # ISO-DEP APDU on the same connection number has a different format
        # and must never reach parse_ntag_read.
        self.write(bytes((0x00, 0x00, 0x02, 0x30, page)))
        self.credits -= 1
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            pkt = self.read_packet(deadline - time.monotonic())
            if pkt is None:
                break
            if pkt[:2] == b"\x00\x00":
                return parse_ntag_read(pkt)
            kind = self.handle_aux(pkt)
            if kind == "rf_deactivated":
                raise NFCLinkLost(f"RF_DEACTIVATE_NTF while reading: {hexstr(pkt)}")
            if kind == "nci_error":
                raise NFCError(f"NCI interface error: {hexstr(pkt)}")
        raise TagReadTimeout("Tag READ timeout")


@dataclass(frozen=True)
class Observation:
    """Presence observation: present, absent, uncertain or not_polled."""

    state: str
    uid: str | None = None


class ReaderOffline(RuntimeError):
    """Recovery budget exhausted. The process supervisor may restart the reader."""


class PN7160Reader:
    """Single-owner reader. Call poll and read_ndef from the same thread."""

    poll_interval = CARD_POLL_INTERVAL

    # Deployment wiring: software I²C bus 8 (GPIO12 SDA/GPIO13 SCL),
    # 0x28, GPIO17 VEN and GPIO27 IRQ. Bus 8 was more stable than bus 1
    # in the project reference tests. Keep installer and board pin
    # documentation in sync before changing these defaults.
    def __init__(self, bus=8, address=0x28, chip='/dev/gpiochip0', ven=17, irq=27,
                 trace=None, report=None):
        self._transport = _NCITransport(bus, address, chip, ven, irq, trace or (lambda *_: None))
        self._report = report or (lambda _: None)
        self._uid = None
        self._recovery = None
        self._recovery_failures = 0
        self._a1_start = None
        self._a1_count = 0
        self._a1_bursts = 0

    def __enter__(self):
        transport = self._transport
        transport.__enter__()
        try:
            transport.reset_init()
            self._check_pmu_config()
            self._start_discovery(after_reset=True)
        except BaseException:
            transport.__exit__(*sys.exc_info())
            raise
        return self

    def __exit__(self, *exc):
        return self._transport.__exit__(*exc)

    def _start_discovery(self, *, after_reset=False):
        self._transport.discover()

    # Compare against the Elechouse 5 V reference without writing it.
    # The official NXP test board reports a different value and completed
    # the music-card and Touch & Connect trials with that value. A mismatch
    # by itself is not a reason to reprogram a working board.
    def _check_pmu_config(self):
        transport = self._transport
        try:
            transport.write(CMD_GET_PMU_CFG)
            response = transport.wait_for(b"\x40\x03")
            prefix_length = len(PMU_CFG_RESPONSE_PREFIX)
            if (not response.startswith(PMU_CFG_RESPONSE_PREFIX)
                    or len(response) != prefix_length + len(ELECHOUSE_5V_PMU_CFG)):
                raise NFCError(f"Unexpected PMU_CFG response: {hexstr(response)}")
        except (NFCError, OSError) as exc:
            self._report(f"WARNING PN7160 PMU_CFG read failed: {exc}")
            return

        config = response[prefix_length:]
        if config != ELECHOUSE_5V_PMU_CFG:
            self._report(
                f"WARNING PN7160 PMU_CFG differs from Elechouse 5 V reference: "
                f"read {hexstr(config)}, expected {hexstr(ELECHOUSE_5V_PMU_CFG)}"
            )

    def _schedule(self, reason, delay=0.75, reset=False):
        self._uid = None
        self._recovery = (time.monotonic() + delay, reset)
        self._report(reason)

    # First try to restart RF discovery. A failed RF recovery can escalate
    # to a VEN reset, then bounded backoff and ReaderOffline. The combined
    # subclass reapplies its own discovery configuration after VEN. The
    # parent can reopen the child without restarting Oradio or the I²C bus.
    def _recover(self):
        due, reset = self._recovery
        if time.monotonic() < due:
            return
        transport = self._transport
        try:
            if not reset:
                try:
                    transport.deact_to_idle()
                    self._start_discovery()
                    self._report('RF_DISCOVERY')
                except (OSError, NFCError):
                    reset = True
            if reset:
                transport.reset_init()
                self._start_discovery(after_reset=True)
                self._report('VEN_RESET')
        except (OSError, NFCError) as exc:
            self._recovery_failures += 1
            if self._recovery_failures >= 3:
                raise ReaderOffline('PN7160 recovery failed three consecutive times') from exc
            delay = min(8.0, 0.75 * 2 ** self._recovery_failures)
            self._schedule(str(exc), delay, reset=True)
        else:
            self._recovery = None
            self._recovery_failures = 0

    # Isolated A1 notifications are tolerated. A burst is evidence that the
    # current discovery loop is stuck enough to justify a reset and
    # backoff. Successful Poll activation clears the streak.
    def _activation_failure(self):
        now = time.monotonic()
        if self._a1_start is None or now - self._a1_start > 3.0:
            self._a1_start = now
            self._a1_count = 0
        self._a1_count += 1
        if self._a1_count >= 8:
            self._a1_start = None
            self._a1_bursts += 1
            delay = min(8.0, 2.0 * 2 ** min(self._a1_bursts - 1, 5))
            self._schedule('Repeated A1 activation failures', delay, reset=True)

    def poll(self):
        """Read one discovery notification or perform one presence READ."""
        if self._recovery is not None:
            self._recover()
            return Observation('uncertain')
        try:
            return self._poll_rf()
        except TagReadTimeout as exc:
            self._schedule(str(exc), delay=0.20)
        except (OSError, NFCError) as exc:
            self._schedule(str(exc))
        return Observation('uncertain')

    def _poll_rf(self):
        transport = self._transport
        if transport.state == 'ACTIVE':
            transport.read_four_pages(4, timeout=0.25)
            return Observation('present', self._uid)
        if transport.state != 'DISCOVERY':
            raise NFCError(f'Unexpected PN7160 state: {transport.state}')
        packet = transport.read_packet(0.075)
        if packet is None:
            return Observation('absent')
        return self._discovery_packet(packet)

    def _discovery_packet(self, packet):
        transport = self._transport
        if packet[:2] == b'\x61\x05':
            tag = parse_activation(packet)
            transport.credits = tag.credits
            transport.state = 'ACTIVE'
            self._uid = tag.uid
            self._a1_start = None
            self._a1_count = self._a1_bursts = 0
            return Observation('present', self._uid)
        if packet == b'\x60\x07\x01\xa1':
            self._activation_failure()
        else:
            kind = transport.handle_aux(packet)
            if kind == 'rf_deactivated' and transport.state == 'DISCOVERY':
                self._uid = None
            elif kind != 'credits':
                raise NFCError(f'Unexpected discovery notification: {hexstr(packet)}')
        return Observation('uncertain')

    def read_ndef(self, expected_uid):
        """Return one raw Type 2 NDEF message from the current activation."""
        if expected_uid != self._uid or self._transport.state != 'ACTIVE':
            raise NFCLinkLost('NDEF requested for an inactive UID')
        try:
            # Page 3 describes the Type 2 data area. Read from page 4 and scan TLVs
            # until the full NDEF message arrives. Return NDEF bytes only. The
            # service validates Text record syntax and the Oradio card code before
            # delivery or caching, including when a read needed several attempts.
            cc = self._transport.read_four_pages(3)[:4]
            if cc[0] != 0xe1 or cc[1] >> 4 != 1 or not cc[2]:
                raise ValueError(f'Unsupported Type 2 capability container: {hexstr(cc)}')
            limit = min(cc[2] * 8, 1024)
            memory = bytearray()
            for page in range(4, 4 + ((limit + 15) // 16) * 4, 4):
                memory.extend(self._transport.read_four_pages(page))
                ndef, reason = decode_type2_tlvs(memory[:limit])
                if ndef is not None:
                    return ndef
                if reason == 'No NDEF TLV before terminator':
                    break
            raise ValueError('No complete NDEF message in Type 2 data area')
        except (OSError, NFCError) as exc:
            self._schedule(str(exc))
            raise


def main():
    parser = argparse.ArgumentParser(description='Standalone read-only PN7160 smoke test')
    parser.add_argument('--duration', type=float, default=60)
    args = parser.parse_args()
    if args.duration <= 0:
        parser.error('--duration must be positive')
    deadline = time.monotonic() + args.duration
    previous = Observation('uncertain')
    try:
        with PN7160Reader(report=lambda message: print(f'READER {message}', flush=True)) as reader:
            print('READY', flush=True)
            while time.monotonic() < deadline:
                observed = reader.poll()
                if observed != previous:
                    print(observed.state.upper(), observed.uid or '', flush=True)
                    if observed.uid is not None:
                        try:
                            print('NDEF', hexstr(reader.read_ndef(observed.uid)), flush=True)
                        except (ValueError, OSError, NFCError) as exc:
                            print('NDEF_ERROR', exc, flush=True)
                    previous = observed
                time.sleep(0.20 if observed.state == 'present' else 0.025)
    except KeyboardInterrupt:
        pass


if __name__ == '__main__':
    main()
