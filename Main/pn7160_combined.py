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

from nfc_listen import COMBINED_DISCOVERY, LISTEN, Listen, command, read_config, restore_config
from pn7160_reader import CARD_POLL_INTERVAL, NFCError, Observation, PN7160Reader, ReaderOffline

# These two intervals measure different things. SELECT_TIMEOUT bounds a
# host-driven Type 2 selection. LISTEN_WINDOW_SECONDS lets a peer that
# just responded as a Poll target switch to its own reader behavior.
# 2.5 s needed several Galaxy presentations. A 4 s window succeeded
# during one 5 s presentation on 63b4e27. This is a hardware-tuned
# workaround, not a proven minimum or a first-touch reliability claim.
SELECT_TIMEOUT = 0.75
LISTEN_WINDOW_SECONDS = 4.0

# E04 comparison values. They are host-side discovery intervals, not a
# measured RF duty cycle or a promise of card detection latency.
PREFERRED_LISTEN_SECONDS = 0.8
CARD_DISCOVERY_SECONDS = 0.30
TYPE2_POLL_A = b'\x02\x00'          # protocol, technology and mode
TYPE2_ACTIVATION = b'\x01\x02\x00'  # interface, protocol, technology and mode
LISTEN_ACTIVATION = b'\x02\x04\x80'


class CombinedPN7160Reader(PN7160Reader):
    """Reuse the card reader and dispatch the controller's single RF connection."""

    def __init__(self, content, *, on_read, on_event, listen_first=False, **kwargs):
        super().__init__(**kwargs)
        self.combined = True
        self.listen_first = listen_first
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
        self._preferred_until = None
        self._preferred_switches = self._preferred_retries = 0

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
        if self.listen_first:
            self._listen.discovery = LISTEN
        if not after_reset:
            # Let the normal recovery try a VEN reset before falling back.
            self._listen.discover()
            if self.listen_first:
                self._preferred_until = time.monotonic() + PREFERRED_LISTEN_SECONDS
            return
        try:
            if self._saved_config is None:
                self._saved_config = read_config(bus)
            self._listen.start()
            if self.listen_first:
                self._preferred_until = time.monotonic() + PREFERRED_LISTEN_SECONDS
                self._on_event('listen_first_started', listen_seconds=PREFERRED_LISTEN_SECONDS,
                               card_scan_seconds=CARD_DISCOVERY_SECONDS)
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
        self.combined = self._listening = self.listen_first = False
        self._listen = self._listen_until = self._preferred_until = None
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
            if self.listen_first or self._preferred_switches:
                self._on_event('listen_first_summary', switches=self._preferred_switches,
                               i2c_retries=self._preferred_retries)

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

    def _switch_preferred_phase(self):
        listen_next = self._listen.discovery != LISTEN
        # Both idle profiles can enter standby. Reuse the already tested
        # bounded NACK handling, but never switch during a selected RF link.
        retries = self._transport.deact_to_idle(retry_nack=True)
        self._listen.discovery = LISTEN if listen_next else COMBINED_DISCOVERY
        self._listen.discover(report_command=False)
        self._preferred_switches += 1
        self._preferred_retries += retries
        duration = PREFERRED_LISTEN_SECONDS if listen_next else CARD_DISCOVERY_SECONDS
        self._preferred_until = time.monotonic() + duration
        return retries

    def _poll_listen_first(self, now):
        deadline = self._listen_until if self._listen_until is not None else self._preferred_until
        if (deadline is None or now < deadline or self._transport.state != 'DISCOVERY'
                or self._listening or self._select_deadline is not None):
            return None
        # Process a queued activation first. Deactivation may discard it
        # otherwise, and an active card should keep its usual presence loop.
        if self._transport.irq_high():
            return None
        ended_window = self._listen_until is not None
        self._listen_until = None
        retries = self._switch_preferred_phase()
        if ended_window:
            self._on_event('listen_window_ended', i2c_retries=retries)
        return Observation('not_polled')

    def _poll_rf(self):
        now = time.monotonic()
        if self.listen_first:
            switched = self._poll_listen_first(now)
            if switched is not None:
                return switched
        # Expiration applies to discovery, not to an ISO-DEP exchange that
        # started before the deadline. After that exchange, resume combined
        # discovery and log whether waking the controller required a retry.
        # A card arriving during the Listen-only window can have to wait.
        if (not self.listen_first and self._listen_until is not None
                and not self._listening and now >= self._listen_until):
            self._listen_until = None
            retries = self._transport.deact_to_idle(retry_nack=True)
            self._start_discovery()
            self._on_event('listen_window_ended', i2c_retries=retries)
            return Observation('uncertain')
        if self.combined and self._select_deadline is not None and now >= self._select_deadline:
            raise NFCError('NFC-A Poll selection timed out')
        if not self._listening:
            observation = super()._poll_rf()
            if observation.state == 'absent':
                if self._select_deadline is not None:
                    return Observation('uncertain')
                if self.listen_first and self._listen.discovery == LISTEN:
                    # No Type 2 Poll ran. Keep the prior observation but
                    # do not announce card removal during this interval.
                    return Observation('not_polled')
            return observation
        self._listen.step()
        if self._transport.state == 'DISCOVERY':
            self._listening = False
            if self.listen_first:
                finished = time.monotonic()
                # Give the handset time to leave the RF volume before Poll.
                # If it activated during a card scan, yield to Listen next.
                passive = self._listen.discovery == LISTEN
                self._preferred_until = finished + (PREFERRED_LISTEN_SECONDS if passive else 0)
                if self._listen_until is not None:
                    self._listen_until = max(self._listen_until, self._preferred_until)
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
                if self.listen_first:
                    phase = 'passive' if self._listen.discovery == LISTEN else 'card_scan'
                    self._on_event('listen_first_activation', phase=phase)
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
