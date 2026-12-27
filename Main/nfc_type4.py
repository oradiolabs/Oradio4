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
# @summary:       Read-only NFC Forum Type 4 NDEF files and APDUs
#
# An emulated Type 4 tag contains an NDEF application, a Capability
# Container and a read-only NDEF file. NFC-A Type 2 music cards use the
# separate reader path and never enter this APDU handler. E01 uses a URI
# to verify tag reading. E02–E04 use a WSC MIME record for OradioAP.

"""Read-only NFC Forum Type 4 Tag with short APDUs."""
from urllib.parse import urlsplit

# NDEF Tag Application AID and the two file identifiers. The advertised
# MLe and maximum file size must stay in sync with what READ BINARY
# serves. This implementation deliberately supports short, read-only
# APDUs. A write request is rejected and neither the phone nor the
# controller can update the stored record through this class.
AID = bytes.fromhex('D2760000850101')
CC_ID = bytes.fromhex('E103')
NDEF_ID = bytes.fromhex('E104')
# Mapping 2.0, MLe 240, MLc 52, 240-byte file, public read, no write.
CC = bytes.fromhex('000F 20 00F0 0034 0406 E104 00F0 00 FF')
OK = bytes.fromhex('9000')
LENGTH = bytes.fromhex('6700')
MISSING = bytes.fromhex('6A82')


def uri_file(url):
    parts = urlsplit(url)
    if (not url.startswith(('https://', 'http://')) or not parts.hostname
            or parts.username is not None or any(c.isspace() for c in url)):
        raise ValueError('Use a public HTTP(S) URL without credentials')
    # URI Identifier Codes 0x04 and 0x03 compress https:// and http://.
    # The E01 URI checks phone-side NDEF reading before any network
    # credential is introduced. It cannot provision the Wi-Fi network.
    prefix = 4 if parts.scheme == 'https' else 3
    payload = bytes([prefix]) + url.split('://', 1)[1].encode('utf-8')
    if len(payload) > 234:
        raise ValueError('URI too long for E01')
    message = bytes([0xD1, 1, len(payload)]) + b'U' + payload
    return len(message).to_bytes(2, 'big') + message


class Type4:
    def __init__(self, content):
        self.content = content
        self.application = False
        self.selected = None
        # Coverage of NDEF message bytes, excluding its two-byte NLEN. Phones
        # can read length, ranges and repeat offsets in different orders.
        # Duplicate bytes or a read of the CC must not satisfy this gate.
        self.served = set()

    def exchange(self, command):
        """Return response and optional event to publish after transmission."""
        if len(command) < 4:
            return LENGTH, None
        cla, ins, p1, p2 = command[:4]
        if cla:
            return bytes.fromhex('6E00'), None
        if ins == 0xA4:
            if len(command) < 5:
                return LENGTH, None
            end = 5 + command[4]
            if len(command) != end and not (len(command) == end + 1 and command[-1] == 0):
                return LENGTH, None
            name = command[5:end]
            self.selected = None
            # The files belong to the selected NDEF application. Selecting another
            # AID clears the previous application/file context. Accept the tested
            # SELECT variants, including a trailing short Le of 0 when present.
            if p1 == 4 and p2 in (0, 12):
                self.application = name == AID
                self.served.clear()
                return (OK, 'ndef_application_selected') if self.application else (MISSING, None)
            if p1 or p2 not in (0, 12):
                return bytes.fromhex('6A86'), None
            if not self.application or name not in (CC_ID, NDEF_ID):
                return MISSING, None
            self.selected = name
            return OK, 'cc_selected' if name == CC_ID else 'ndef_file_selected'
        if ins == 0xD6:
            return bytes.fromhex('6982'), None
        if ins != 0xB0:
            return bytes.fromhex('6D00'), None
        if len(command) != 5:
            return LENGTH, None
        if not self.selected:
            return bytes.fromhex('6986'), None
        data = CC if self.selected == CC_ID else self.content
        offset = (p1 << 8) | p2
        if offset >= len(data):
            return bytes.fromhex('6B00'), None
        size = command[4] or 256
        if size > 240:
            return bytes.fromhex('6CF0'), None
        chunk = data[offset:offset + size]
        event = None
        # Emit a candidate event only when the last previously uncovered
        # message byte is included. Listen publishes it after transmission
        # of the response, which prevents an incomplete write triggering AP.
        if self.selected == NDEF_ID and len(self.served) < len(data) - 2:
            self.served.update(range(max(offset, 2), offset + len(chunk)))
            if len(self.served) == len(data) - 2:
                event = 'ndef_read_completed'
        return chunk + (OK if len(chunk) == size else bytes.fromhex('6282')), event
