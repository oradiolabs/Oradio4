"""E01 read-only NFC Forum Type 4 Tag, short APDUs only."""
from urllib.parse import urlsplit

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
        if self.selected == NDEF_ID and len(self.served) < len(data) - 2:
            self.served.update(range(max(offset, 2), offset + len(chunk)))
            if len(self.served) == len(data) - 2:
                event = 'ndef_read_completed'
        return chunk + (OK if len(chunk) == size else bytes.fromhex('6282')), event
