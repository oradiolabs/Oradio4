"""Resolve a presented NFC code against the current USB configuration."""

from music_card_config import CARD_CODE, MUSIC_CARDS_PATH, load_music_cards, usb_mount_id


def handle_card_event(event, play_playlist, log, *, cards_path=MUSIC_CARDS_PATH):
    """Dispatch a legacy playlist for a current presentation, without caching it."""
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
    if usb_mount_id() != mount_id:
        return False
    playlist = card.get('playlist')
    if playlist is None:
        if card.get('sources'):
            log.info('Getypeerde bronnen nog niet beschikbaar voor %s', code)
        else:
            log.info('Geen koppeling voor muziekkaart %s', code)
        return False
    return play_playlist(playlist)
