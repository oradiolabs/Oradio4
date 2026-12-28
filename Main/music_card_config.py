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
# @summary:       Music-card catalogue, USB identity and source schema
#
# A card carries a stable text code. Its source assignment lives on
# the current USB stick and can change without rewriting the tag.
# The catalogue groups labels for the WebApp. Its display grouping is
# independent of the historical category encoded in each card code.

"""Catalogus en alleen-lezen parser voor Oradio-muziekkaarten."""

import json
import re
from pathlib import Path

# Reserved firmware action, separate from editable playlist assignments.
WIFI_SETUP_CARD_CODE = 'oradio:v1:card:function:start_oradioap'

CARD_CODE = re.compile(
    r'oradio:v1:card:(moment|theme|mood|artist|function):[a-z0-9]+(?:_[a-z0-9]+)*\Z'
)
MAX_SOURCES = 5

# De groep voor de WebApp staat los van het historische voorvoegsel op de tag.
CARD_CATALOG = {
    'Muzieksoorten': (
        ('oradio:v1:card:theme:jaren_vijftig', 'Jaren 50'),
        ('oradio:v1:card:theme:jaren_zestig', 'Jaren 60'),
        ('oradio:v1:card:theme:jaren_zeventig', 'Jaren 70'),
        ('oradio:v1:card:theme:jaren_tachtig', 'Jaren 80'),
        ('oradio:v1:card:theme:levenslied', 'Levenslied'),
        ('oradio:v1:card:theme:lichte_klassiek', 'Lichte klassiek'),
        ('oradio:v1:card:theme:kerk', 'Kerk'),
        ('oradio:v1:card:theme:nederpop', 'Nederpop'),
        ('oradio:v1:card:theme:klassieke_piano', 'Klassieke piano'),
        ('oradio:v1:card:theme:franse_chansons', 'Franse chansons'),
    ),
    'Thema’s': (
        ('oradio:v1:card:moment:ochtend', 'Ochtend'),
        ('oradio:v1:card:moment:middag', 'Middag'),
        ('oradio:v1:card:moment:avond', 'Avond'),
        ('oradio:v1:card:moment:voor_het_slapengaan', 'Voor het slapengaan'),
        ('oradio:v1:card:mood:ontspannen', 'Ontspannen'),
        ('oradio:v1:card:mood:vrolijk', 'Vrolijk'),
        ('oradio:v1:card:mood:meezingen', 'Meezingen'),
        ('oradio:v1:card:theme:bewegen', 'Bewegen'),
        ('oradio:v1:card:theme:herinneringen_ophalen', 'Herinneringen ophalen'),
        ('oradio:v1:card:theme:samen_luisteren', 'Samen luisteren'),
    ),
}


def validate_sources(sources):
    """Validate typed local source references shared by cards and presets."""
    if not isinstance(sources, list) or len(sources) > MAX_SOURCES:
        raise ValueError('sources moet een lijst met nul tot vijf bronnen zijn')
    seen = set()
    for source in sources:
        if not isinstance(source, dict):
            raise ValueError('Bron moet een object zijn')
        kind, ref = source.get('type'), source.get('ref')
        if kind not in ('directory', 'playlist'):
            raise ValueError('Onbekend brontype')
        # Mapreferenties zijn relatief aan de MPD-root Muziek/. Lijstreferenties
        # zijn exacte namen. Beschikbaarheid wordt later door MPD vastgesteld.
        if (not isinstance(ref, str) or not ref.strip()
                or any(ord(char) < 32 or ord(char) == 127 for char in ref)
                or re.match(r'^[a-zA-Z][a-zA-Z0-9+.-]*:', ref)
                or '\\' in ref
                or any(part in ('', '.', '..') for part in ref.split('/'))
                or (kind == 'playlist' and '/' in ref)):
            raise ValueError('Ongeldige bronverwijzing')
        key = (kind, ref)
        if key in seen:
            raise ValueError('Dubbele bronverwijzing')
        seen.add(key)


def parse_music_cards(config):
    """Valideer schema 1 of 2 en behoud de oorspronkelijke records en metadata."""
    if not isinstance(config, dict):
        raise ValueError('music_cards.json moet een object zijn')
    # Schema 1 maps a code to one legacy playlist. Schema 2 may store
    # ordered, typed sources and can still contain legacy entries.
    # Validation returns the existing structure so unknown metadata and
    # other cards survive a targeted edit.
    version = config.get('schema_version')
    if type(version) is not int or version not in (1, 2):
        raise ValueError(f'Onbekende kaartconfiguratieversie: {version!r}')
    cards = config.get('cards')
    if not isinstance(cards, dict):
        raise ValueError('cards moet een object zijn')
    for code, card in cards.items():
        if not isinstance(code, str) or not CARD_CODE.fullmatch(code) or not isinstance(card, dict):
            raise ValueError('Ongeldige kaart in configuratie')
        if 'sources' in card:
            if version != 2 or 'playlist' in card:
                raise ValueError(f'Ongeldige combinatie van bronvelden voor {code}')
            validate_sources(card['sources'])
        elif not isinstance(card.get('playlist'), str) or not card['playlist'].strip():
            raise ValueError(f'Playlist ontbreekt voor {code}')
    return config


def load_music_cards(path):
    """Lees een kaartbestand zonder het aan te maken of te wijzigen."""
    try:
        with Path(path).open(encoding='utf-8') as source:
            return parse_music_cards(json.load(source))
    except FileNotFoundError:
        return {'schema_version': 2, 'cards': {}}


USB_MOUNT = Path('/media/oradio')
MUSIC_CARDS_PATH = USB_MOUNT / 'Systeem/music_cards.json'


def usb_mount_id():
    """Return the Linux mount ID of the current Oradio stick, if mounted."""
    try:
        # The fixed mount path is reused when the user swaps sticks. The Linux
        # mount ID identifies this attachment and protects both queued playback
        # requests and WebApp edits across a remount.
        with open('/proc/self/mountinfo', encoding='utf-8') as mountinfo:
            for line in mountinfo:
                fields = line.split()
                if fields[4] == str(USB_MOUNT):
                    return int(fields[0])
    except OSError:
        return None
    return None
