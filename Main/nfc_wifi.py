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
# @status:        Experimental, open profile only
# @summary:       Validate OradioAP and encode open-network WSC credentials
#
# NetworkManager is the source of the AP settings. The current OradioAP
# profile is open. The encoder has no password input and never queries
# secrets. E02 verifies an active AP, E03 verifies a saved AP, and E04
# permits a missing profile because WifiService can create the open
# default on first use.
# The Galaxy A54 (Android 14) used this record to join. The iPhone XR
# read it and can trigger AP startup, but did not join by this route.
# The proposed iPhone Wi-Fi QR fallback is independent of this encoder.

"""Open OradioAP profile validation and the WSC message used by Touch & Connect."""
import os
import subprocess

from constants import ACCESS_POINT_SSID as AP_PROFILE

# Android's WSC parser recognises this MIME type. See the Android 14
# NfcWifiProtectedSetup reference in EXPERIMENT.md for the open
# credential form. This payload is independent of the QR format
# used by the iPhone fallback. Neither format requires an external URL.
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
    # A WSC Credential TLV contains the network attributes. The NDEF
    # header 0xD2 means one short MIME record. The two bytes before that
    # record are the Type 4 NLEN, not a WSC attribute.
    payload = tlv(0x100E, credential)
    message = bytes([0xD2, len(WSC_MIME), len(payload)]) + WSC_MIME + payload
    return len(message).to_bytes(2, 'big') + message


def query(*args):
    result = subprocess.run(args, capture_output=True, check=True, text=True, timeout=5,
                            env={**os.environ, 'LC_ALL': 'C'})
    return result.stdout.removesuffix('\n')


def oradio_ap_profile(*, active_only, allow_missing=False):
    # Separate discovery of a profile from inspecting its properties.
    # Resolve a unique connection UUID so an ambiguous name cannot offer
    # a credential for the wrong profile. No command in this module
    # raises or changes the AP. WifiService remains its owner.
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
    # key-mgmt 'none' is not treated as an open profile here because it
    # can denote WEP. The hardware trial is limited to the known open AP.
    # For production, recheck or invalidate the snapshot if an external
    # configuration tool can change the profile while the child runs.
    # Add another security mode only with tests for both the AP and client.
    if mode != 'ap' or ssid != AP_PROFILE or security not in ('', '--'):
        raise ValueError('The experiment requires the standard open OradioAP profile')
    return ssid


def active_ap():
    return oradio_ap_profile(active_only=True)

