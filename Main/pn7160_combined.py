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
# @status:        Experimental, opt-in
# @summary:       E04 NFC-A Poll and ISO-DEP Listen arbitration
#
# One PN7160 can use both discovery roles but has only one active RF link.
# Poll treats Oradio as reader for Type 2 cards. Listen lets a phone read
# Oradio's emulated Type 4 Wi-Fi tag. The original card code, cache and
# presentation logic still belong to PN7160Reader and NFCService.
# See EXPERIMENT.md for the Galaxy A54 and iPhone XR trials and open
# reliability, Wallet and power-consumption questions.

"""Experimental NFC-A Type 2 Poll and ISO-DEP Listen on one PN7160."""
import time

from nfc_listen import LISTEN, Listen, command, read_config, restore_config
from pn7160_reader import CARD_POLL_INTERVAL, NFCError, Observation, PN7160Reader, ReaderOffline

# These two intervals measure different things. SELECT_TIMEOUT bounds a
# host-driven Type 2 selection. LISTEN_WINDOW_SECONDS lets a peer that
# just responded as a Poll target switch to its own reader behavior.
# 2.5 s needed several Galaxy presentations. A 4 s window succeeded
# during one 5 s presentation on 63b4e27. This is a hardware-tuned
# workaround, not a proven minimum or a first-touch reliability claim.
SELECT_TIMEOUT = 0.75
LISTEN_WINDOW_SECONDS = 4.0
TYPE2_POLL_A = b'\x02\x00'          # protocol, technology and mode
TYPE2_ACTIVATION = b'\x01\x02\x00'  # interface, protocol, technology and mode
LISTEN_ACTIVATION = b'\x02\x04\x80'


class CombinedPN7160Reader(PN7160Reader):
    """Reuse the card reader and dispatch the controller's single RF connection."""

    def __init__(self, content, *, on_read, on_event, **kwargs):
        super().__init__(**kwargs)
        self.combined = True
        self._content = content
        self._on_read = on_read
        self._on_event = on_event
        self._listen = None
        # ACTIVE on the shared transport does not say who owns RF direction.
        # This flag keeps the Poll presence READ away from an ISO-DEP link.
        # A transient Listen session is not evidence that a held card was
        # physically removed.
        self._listening = False
        self._saved_config = None
        self._candidate = None
        self._select_deadline = None
        self._listen_until = None

    @property
    def poll_interval(self):
        # Before activation and between APDUs, only the IRQ read may wait.
        # Keep the card cadence while a Type 2 link is active. The 200 ms
        # service delay is too large for ISO-DEP traffic, so during discovery
        # or Listen the IRQ read provides the wait. The short delay in recovery
        # prevents a busy loop while a scheduled reset is still in the future.
        if self._recovery is not None:
            return 0.05
        if not self.combined or (not self._listening and self._transport.state == 'ACTIVE'):
            return CARD_POLL_INTERVAL
        return 0

    def _start_discovery(self, *, after_reset=False):
        self._listening = False
        self._candidate = self._select_deadline = None
        if not self.combined:
            super()._start_discovery(after_reset=after_reset)
            return
        bus = self._transport
        self._listen = Listen(bus, self._content, on_read=self._on_read,
                              report=self._on_event, combined=True)
        # Keep the mapping for both roles even during the short Listen-only
        # window. Only the discover command changes. That lets us return to
        # combined discovery without rewriting the NCI settings or resetting VEN.
        if self._listen_until is not None:
            if time.monotonic() < self._listen_until:
                self._listen.discovery = LISTEN
            else:
                self._listen_until = None
        if not after_reset:
            # Let the normal recovery try a VEN reset before falling back.
            self._listen.discover()
            return
        try:
            if self._saved_config is None:
                self._saved_config = read_config(bus)
            self._listen.start()
        except (OSError, NFCError) as exc:
            self._fallback(exc)

    def _restore_configuration(self):
        if self._saved_config is not None:
            restore_config(self._transport, self._saved_config)
            self._saved_config = None

    # A failed combined setup or exhausted combined recovery should leave
    # this reader attempting ordinary card polling. The fallback stays in
    # effect for this reader instance. The bridge log records why. READY
    # describes startup, so a later fallback can appear after combined=true.
    def _fallback(self, error):
        self._report(f'Combined discovery unavailable; falling back to card polling: {error}')
        self.combined = self._listening = False
        self._listen = self._listen_until = None
        if self._saved_config is not None:
            self._restore_configuration()
        else:
            self._transport.reset_init()
        super()._start_discovery(after_reset=True)

    def _recover(self):
        try:
            super()._recover()
        except ReaderOffline as exc:
            if not self.combined:
                raise
            try:
                self._fallback(exc)
            except (OSError, NFCError) as fallback_error:
                raise ReaderOffline('Card polling fallback failed') from fallback_error
            self._recovery = None
            self._recovery_failures = 0

    def __exit__(self, *exc):
        try:
            self._restore_configuration()
        except (OSError, NFCError) as error:
            self._report(f'Could not restore pre-experiment NFC configuration: {error}')
        finally:
            super().__exit__(*exc)

    def _begin_listen_window(self, **fields):
        """Give a peer a chance to become reader after it was seen as a target."""
        self._uid = None
        # Hardware observation on 7d149b1: immediately restoring the same
        # combined profile repeatedly activated the Galaxy as a Poll target.
        # At that point Oradio is the reader and cannot serve its WSC record.
        # A deactivation followed by passive Listen gives the Galaxy a turn
        # as reader. The Poll target itself never requests OradioAP.
        self._transport.deact_to_idle()
        self._listen_until = time.monotonic() + LISTEN_WINDOW_SECONDS
        self._start_discovery()
        if self._listen_until is not None:
            self._on_event('listen_window_started', seconds=LISTEN_WINDOW_SECONDS, **fields)
        return Observation('uncertain')

    def _poll_rf(self):
        now = time.monotonic()
        # Expiration applies to discovery, not to an ISO-DEP exchange that
        # started before the deadline. After that exchange, resume combined
        # discovery and log whether waking the controller required a retry.
        # A card arriving during the Listen-only window can have to wait.
        if self._listen_until is not None and not self._listening and now >= self._listen_until:
            self._listen_until = None
            retries = self._transport.deact_to_idle(retry_nack=True)
            self._start_discovery()
            self._on_event('listen_window_ended', i2c_retries=retries)
            return Observation('uncertain')
        if self.combined and self._select_deadline is not None and now >= self._select_deadline:
            raise NFCError('NFC-A Poll selection timed out')
        if not self._listening:
            observation = super()._poll_rf()
            if self._select_deadline is not None and observation.state == 'absent':
                return Observation('uncertain')
            return observation
        self._listen.step()
        if self._transport.state == 'DISCOVERY':
            self._listening = False
        return Observation('uncertain')

    def _discovery_packet(self, packet):
        if not self.combined:
            return super()._discovery_packet(packet)
        header = packet[:2]
        # A field event tells us an RF field changed. It cannot identify a
        # device or show that an NDEF file was read. Use the interface,
        # protocol and technology in the activation to pick a data handler.
        if header == b'\x61\x07' and len(packet) == 4:
            self._on_event('rf_field', 'nci', state=packet[3])
            return Observation('uncertain')
        if header == b'\x61\x03':
            self._select_poll_target(packet)
            return Observation('uncertain')
        if header == b'\x61\x05':
            self._candidate = self._select_deadline = None
            activation = packet[4:7]
            if activation == LISTEN_ACTIVATION:
                self._uid = None
                self._listen.handle(packet)
                self._listening = True
                return Observation('uncertain')
            if activation != TYPE2_ACTIVATION:
                # A non-Type 2 poll target (for example phone card emulation)
                # cannot be a music card or trigger a Wi-Fi request.
                self._transport.state = 'ACTIVE'
                if len(activation) == 3 and activation[2] == 0:
                    return self._begin_listen_window(interface=activation[0],
                                                     protocol=activation[1])
                self._schedule(f'Unsupported activation {activation.hex()}', delay=0.20)
                return Observation('uncertain')
        return super()._discovery_packet(packet)

    def _select_poll_target(self, packet):
        """Collect RF_DISCOVER_NTFs and select the first compatible target."""
        if len(packet) < 8 or len(packet) != 8 + packet[6] or packet[-1] not in (0, 1, 2):
            raise NFCError('Invalid RF_DISCOVER_NTF')
        if packet[4:6] == TYPE2_POLL_A and self._candidate is None:
            self._candidate = packet[3]
        self._select_deadline = time.monotonic() + SELECT_TIMEOUT
        if packet[-1] == 2:  # More notifications to follow.
            return
        candidate, self._candidate = self._candidate, None
        if candidate is None:
            self._select_deadline = None
            self._begin_listen_window(reason='no_compatible_poll_target')
            return
        # Select only a compatible Type 2 target after the final notification.
        # If all presented targets are incompatible, give Listen a turn rather
        # than selecting phone card emulation as if it were a music card.
        command(self._transport, bytes((0x21, 0x04, 3, candidate, 2, 1)))
