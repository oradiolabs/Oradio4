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
# @summary:       Resolve a detected music card at playback time
#
# This is the CARD path after the controller validates the USB mount.
# Resolve the current mapping on each presentation so a WebApp edit
# takes effect even when the NFC worker recognised a cached UID.
# Touch & Connect has a separate event and does not call this module.

"""Resolve a presented NFC code against the current USB configuration."""

from music_card_config import CARD_CODE, MUSIC_CARDS_PATH, load_music_cards, usb_mount_id


def handle_card_event(event, play_selection, log, *, cards_path=MUSIC_CARDS_PATH):
    """Dispatch the resolved sources or legacy playlist for a current presentation, without caching it."""
    if not isinstance(event, dict) or event.get('event') != 'CARD':
        return False
    code = event.get('code')
    if not isinstance(code, str) or not CARD_CODE.fullmatch(code):
        return False
    mount_id = usb_mount_id()
    if mount_id is None or event.get('mount_id') != mount_id:
        return False
    try:
        card = load_music_cards(cards_path)['cards'].get(code, {})
    except (OSError, ValueError) as error:
        log.warning('Kaartconfiguratie niet gelezen: %s', error)
        return False
    # An event from a previously mounted stick is invalid even if the
    # directory path and card code match. Recheck after reading the file
    # and forward the mount ID to the typed-source playback action.
    if usb_mount_id() != mount_id:
        return False
    if sources := card.get('sources'):
        return play_selection(sources, mount_id=mount_id)
    if playlist := card.get('playlist'):
        return play_selection(playlist)
    log.info('Geen koppeling voor muziekkaart %s', code)
    return False
