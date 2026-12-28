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
# @status:        Development, shared by E01–E04
# @summary:       PN7160 ISO-DEP activation and APDU transport
#
# This layer selects the NCI RF interface, tracks the static connection,
# and fragments APDUs using the advertised packet size and credits. It
# can run Listen-only in E01–E03 or receive Listen traffic dispatched by
# the combined reader in E04. Type4 handles the application and files.
# This module does not interpret a handset's OS or own the AP lifecycle.

"""PN7160 ISO-DEP Listen and read-only Type 4 transport."""
import time

from nfc_type4 import MISSING, Type4
from pn7160_reader import NFCError

# UM11495 tables 35 and 81. Route ISO-DEP to the host in switched-on state.
# The Listen-only map routes ISO-DEP to the host. The combined map
# adds Type 2 Poll with the Frame interface. RF_DISCOVER controls
# which technologies are enabled on this run. Keep both mappings
# when changing only discovery roles during E04.
MAP = bytes.fromhex('21 00 04 01 04 02 02')
ROUTE = bytes.fromhex('21 01 07 00 01 01 03 00 01 04')
# Save LA_SEL_INFO (0x32) and RF_FIELD_INFO (0x80) before applying
# Listen configuration. We modify these standard settings, not the
# RF tuning, standby setting or board PMU.
GET_CONFIG = bytes.fromhex('20 03 03 02 32 80')
CONFIG = bytes.fromhex('20 02 07 02 32 01 20 80 01 01')
LISTEN = bytes.fromhex('21 03 03 01 80 01')
# UM11495 table 44 (Type 2 Frame), table 81 (Listen ISO-DEP), figure 51.
COMBINED_MAP = bytes.fromhex('21 00 07 02 02 01 01 04 02 02')
COMBINED_DISCOVERY = bytes.fromhex('21 03 05 02 00 01 80 01')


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
    # Return to IDLE and confirm the two saved values after any write.
    # This restores those parameters, not a complete controller image.
    # Discovery mapping and host routing are applied explicitly at start.
    bus.reset_init()
    if read_config(bus) != saved:
        command(bus, bytes([0x20, 2, 7, 2, 0x32, 1, saved[0x32], 0x80, 1, saved[0x80]]))
        if read_config(bus) != saved:
            raise NFCError('Listen configuration not restored')


class Listen:
    """Handle ISO-DEP Listen traffic on the transport’s static RF connection."""
    def __init__(self, bus, content, *, on_read=None, report=None, combined=False):
        self.bus = bus
        self.content = content
        self.on_read = on_read
        self.report = report or (lambda *args, **fields: None)
        self.discover_map = COMBINED_MAP if combined else MAP
        self.discovery = COMBINED_DISCOVERY if combined else LISTEN
        self.deadline = None
        self.tag = None
        self.pending = None
        self.buffer = bytearray()

    def start(self):
        for frame in (self.discover_map, CONFIG, ROUTE):
            self.report('command', opcode=frame[:2].hex())
            command(self.bus, frame)
        self.discover()

    def discover(self, *, report_command=True):
        if report_command:
            self.report('command', opcode=self.discovery[:2].hex())
        command(self.bus, self.discovery)
        self.bus.state = 'DISCOVERY'
        self.bus.credits = 0

    def check_deadline(self):
        if self.deadline is not None and time.monotonic() >= self.deadline:
            raise TimeoutError('RF session inactive or out of credits')

    def step(self):
        self.check_deadline()
        packet = self.bus.read_packet(0.1)
        if packet is not None:
            self.handle(packet)

    def handle(self, packet):
        bus = self.bus
        header = packet[:2]
        if header == b'\x61\x05':
            if len(packet) < 14 or packet[4:7] != b'\x02\x04\x80' or not packet[7]:
                raise NFCError('Unexpected Listen activation')
            # Each activation gets new application, file and coverage state.
            # The hardware logs sometimes show several activations in one physical
            # presentation. Do not equate this counter with handset taps.
            self.tag = Type4(self.content) if self.content else None
            self.buffer.clear()
            self.pending = None
            self.maximum = min(packet[7], 254)
            bus.credits = packet[8]
            bus.state = 'ACTIVE'
            self.deadline = time.monotonic() + 3
            self.report('listen_activated', 'nci', max_payload=packet[7], credits=bus.credits)
        elif header == b'\x61\x06' and len(packet) >= 5:
            bus.handle_aux(packet)
            self.pending = self.tag = self.deadline = None
            self.buffer.clear()
            if packet[3] == 0:
                self.discover()
            # Sleep deactivation can be followed by another activation, including
            # within a single Galaxy presentation. An immediate restart on sleep
            # would discard that exchange. The three-second deadline bounds a
            # sleeping, idle or stalled connection. E03 saw such timeouts recover.
            # Refine the timeout only with recorded link-state sequences.
            elif packet[3] in (1, 2):
                bus.state = 'SLEEP'
                self.deadline = time.monotonic() + 3
                return
            elif packet[3] != 3:
                raise NFCError('Unknown deactivation type')
            self.report('discovery_restarted', automatic=packet[3] == 3)
        elif header == b'\x60\x06':
            bus.handle_aux(packet)
        elif header in (b'\x00\x00', b'\x10\x00') and bus.state == 'ACTIVE':
            self.deadline = time.monotonic() + 3
            # Bit 0x10 in the first NCI header byte is PBF. Assemble all fragments
            # before passing a short APDU to Type4. Bound the buffer and never
            # accept a new request over an unsent response.
            self.buffer.extend(packet[3:])
            if self.pending or len(self.buffer) > 261:
                raise NFCError('Invalid APDU sequence')
            if packet[0] == 0x10:
                return
            request = bytes(self.buffer)
            self.buffer.clear()
            response, event = self.tag.exchange(request) if self.tag else (MISSING, None)
            self.report('apdu', ins=request[1:2].hex(), status=response[-2:].hex())
            self.pending = response, event
        elif header != b'\x61\x07':
            raise NFCError(f'Unexpected NCI header {header.hex()}')
        # Segment the response at the negotiated payload size. Credit 0xFF
        # means flow control is disabled for this activation. Only after the
        # last fragment was successfully written to I²C do we report a read
        # completion. This proves transfer to the controller, not an Android
        # Wi-Fi join, a user confirmation or a portal view.
        while self.pending and bus.credits:
            response, event = self.pending
            chunk, rest = response[:self.maximum], response[self.maximum:]
            bus.write(bytes([0x10 if rest else 0, 0, len(chunk)]) + chunk)
            if bus.credits != 255:
                bus.credits -= 1
            self.pending = (rest, event) if rest else None
            if event and not rest:
                self.report(event, 'derived')
                if event == 'ndef_read_completed' and self.on_read is not None:
                    self.on_read()

