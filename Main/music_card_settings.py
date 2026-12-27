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
# @summary:       Read and update music-card mappings from the WebApp
#
# The WebApp edits source mappings on the USB stick. It does not write
# NFC tags. Mount identity and a revision of the file protect edits
# against a replaced stick or an outdated page. The NFC UID cache stores
# identity only and does not need invalidation after editing a source.

"""USB-backed music-card settings for the existing Oradio management portal."""
import json
import os
from hashlib import sha256
from uuid import uuid4

from music_card_config import (
    CARD_CATALOG, CARD_CODE, MAX_SOURCES, MUSIC_CARDS_PATH,
    parse_music_cards, usb_mount_id,
)


class CardSettingsConflict(Exception):
    """The USB stick or its configuration changed since it was opened."""


class CardSettingsUnavailable(Exception):
    """The USB stick or source catalogue cannot currently be used."""


def _read(expected_mount=None):
    mount = usb_mount_id()
    if mount is None:
        raise CardSettingsUnavailable('Plaats de Oradio-USB-stick.')
    if expected_mount is not None and expected_mount != mount:
        raise CardSettingsConflict('De USB-stick is gewisseld. Laad de kaarten opnieuw.')

    try:
        raw = MUSIC_CARDS_PATH.read_bytes()
    except FileNotFoundError:
        raw = None
    if raw is None:
        config = {'schema_version': 2, 'cards': {}}
    else:
        try:
            config = parse_music_cards(json.loads(raw))
        except ValueError as error:
            raise ValueError(f'music_cards.json is onleesbaar: {error}') from error
    if usb_mount_id() != mount:
        raise CardSettingsConflict('De USB-stick is gewisseld. Laad de kaarten opnieuw.')

    # Revision describes the exact file from which the UI was populated.
    # The UI pairs it with the mount ID. This is an optimistic concurrency
    # check for stale edits, not cryptographic authentication.
    revision = sha256(raw).hexdigest() if raw is not None else 'missing'
    return mount, revision, config


def _response(mount, revision, config):
    cards = config['cards']
    groups = []
    standard = set()
    for label, entries in CARD_CATALOG.items():
        groups.append({'label': label, 'cards': [
            {'code': code, 'name': name, 'configured': _configured(cards.get(code, {}))}
            for code, name in entries
        ]})
        standard.update(code for code, _ in entries)
    extras = [
        {'code': code, 'name': card.get('name_nl') or code, 'configured': _configured(card)}
        for code, card in cards.items() if code not in standard
    ]
    if extras:
        groups.append({'label': 'Bestaande kaarten', 'cards': extras})
    return {'mount': mount, 'revision': revision, 'groups': groups, 'max_sources': MAX_SOURCES}


def _configured(card):
    return bool(card.get('sources') or card.get('playlist'))


def _select(config, code):
    if not isinstance(code, str) or not CARD_CODE.fullmatch(code):
        raise ValueError('Kies een geldige muziekkaart.')
    if code not in config['cards'] and not any(
            code == entry[0] for entries in CARD_CATALOG.values() for entry in entries):
        raise ValueError('Deze kaart staat niet in de catalogus.')
    return config['cards'].get(code, {})


def get_music_cards(_args):
    return _response(*_read())


def get_music_card_sources(args, mpd):
    args = args or {}
    mount, revision, config = _read(args.get('mount'))
    if args.get('revision') != revision:
        raise CardSettingsConflict('De koppelingen zijn gewijzigd. Laad de kaarten opnieuw.')
    card = _select(config, args.get('code'))
    view = mpd.music_card_sources(card)
    if usb_mount_id() != mount:
        raise CardSettingsConflict('De USB-stick is gewisseld. Laad de kaarten opnieuw.')
    view['legacy'] = card.get('playlist')
    return view


def save_music_card(args, mpd):
    args = args or {}
    if type(args.get('mount')) is not int or not isinstance(args.get('revision'), str):
        raise ValueError('Laad de kaart opnieuw voordat je opslaat.')
    mount, revision, config = _read(args['mount'])
    code, sources = args.get('code'), args.get('sources')
    original = _select(config, code)
    # Convert an edited legacy playlist to schema 2 typed sources while
    # keeping other metadata. Unedited legacy cards remain usable on the
    # same stick, so a migration does not require rewriting NFC cards.
    card = dict(original)
    card.pop('playlist', None)
    card['sources'] = sources
    config['schema_version'] = 2
    config['cards'][code] = card
    parse_music_cards(config)
    # A retry whose response was lost can return the already stored result.
    if original == card:
        return _response(mount, revision, config)
    if args['revision'] != revision:
        raise CardSettingsConflict('De koppelingen zijn gewijzigd. Laad de kaarten opnieuw.')

    # A previously stored source may temporarily disappear from MPD.
    # Permit the user to keep that binding while requiring newly added
    # references to come from the current library.
    old_sources = {(source['type'], source['ref']) for source in original.get('sources', [])}
    proposed = {(source['type'], source['ref']) for source in sources}
    if proposed - old_sources:
        view = mpd.music_card_sources(original)
        if not view['ready']:
            raise CardSettingsUnavailable('De muziekbibliotheek is tijdelijk niet beschikbaar.')
        choices = {(source['type'], source['ref']) for source in view['options']}
        if not proposed <= choices | old_sources:
            raise ValueError('Een nieuwe bron staat niet in de huidige muziekbibliotheek.')

    raw = (json.dumps(config, ensure_ascii=False, indent=2) + '\n').encode('utf-8')
    _replace(raw, mount, revision)
    return _response(mount, sha256(raw).hexdigest(), config)


def _replace(raw, mount, revision):
    # Hold the Systeem directory open so an unplug/remount cannot redirect
    # the temporary file or the replacement to a different USB stick.
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    parent = MUSIC_CARDS_PATH.parent
    root = os.open(parent.parent, flags)
    try:
        if usb_mount_id() != mount:
            raise CardSettingsConflict('De USB-stick is gewisseld. Laad de kaarten opnieuw.')
        try:
            directory = os.open(parent.name, flags, dir_fd=root)
        except FileNotFoundError:
            os.mkdir(parent.name, dir_fd=root)
            directory = os.open(parent.name, flags, dir_fd=root)
            try:
                os.fsync(root)
            except OSError:
                os.close(directory)
                raise
    finally:
        os.close(root)
    temporary = f'.music_cards.{uuid4().hex}.tmp'
    try:
        if _read(mount)[1] != revision:
            raise CardSettingsConflict('De koppelingen zijn gewijzigd. Laad de kaarten opnieuw.')
        fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o666, dir_fd=directory)
        with os.fdopen(fd, 'wb') as target:
            target.write(raw)
            target.flush()
            os.fsync(target.fileno())
        if _read(mount)[1] != revision:
            raise CardSettingsConflict('De koppelingen zijn gewijzigd. Laad de kaarten opnieuw.')
        os.replace(temporary, MUSIC_CARDS_PATH.name, src_dir_fd=directory, dst_dir_fd=directory)
        os.fsync(directory)
        if usb_mount_id() != mount:
            raise CardSettingsConflict('De USB-stick is gewisseld. Laad de kaarten opnieuw.')
    finally:
        try:
            os.unlink(temporary, dir_fd=directory)
        except OSError:
            pass
        finally:
            os.close(directory)
