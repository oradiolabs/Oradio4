"""Open OradioAP profile validation and the WSC message used by Touch & Connect."""
import os
import subprocess

from constants import ACCESS_POINT_SSID as AP_PROFILE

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


def oradio_ap_profile(*, active_only, allow_missing=False):
    command = ['nmcli', '-t', '-f', 'NAME,UUID', 'connection', 'show']
    if active_only:
        command.append('--active')
    profiles = query(*command)
    active_profiles = (line.rsplit(':', 1) for line in profiles.splitlines())
    ids = [entry[1] for entry in active_profiles if len(entry) == 2 and entry[0] == AP_PROFILE]
    if not ids and not active_only and allow_missing:
        # WifiService creates the standard open profile on the first AP start.
        return AP_PROFILE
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

