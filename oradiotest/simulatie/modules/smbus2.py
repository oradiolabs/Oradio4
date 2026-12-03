"""
Nep-smbus2 voor de gesimuleerde Oradio.

Per I2C-adres een registerkaart. Een test zet de waarden die een chip
teruggeeft (zet_registers) en leest terug wat de Oradio naar een chip schreef
(geschreven). Een adres zonder kaart gedraagt zich als een ontbrekende chip:
OSError, net als op de Pi.

Standaard zijn de vier chips van de Oradio4 aanwezig:
0x4D MCP3021 (volumeknop), 0x29 TSL2591 (licht), 0x60 MCP4725
(achtergrondlicht), 0x08 HUSB238 (USB-PD).
"""

from threading import Lock

_lock = Lock()
_kaarten: dict[int, dict[int, int]] = {}         # adres -> {register: byte}
_schrijflog: list[tuple[int, int, list[int]]] = []  # (adres, register, bytes)
_falen: set[int] = set()                         # adressen die nu falen

STANDAARD_ADRESSEN = (0x4D, 0x29, 0x60, 0x08)


def reset() -> None:
    """Alle vier de chips aanwezig, alle registers 0, geen schrijflog."""
    with _lock:
        _kaarten.clear()
        _schrijflog.clear()
        _falen.clear()
        for adres in STANDAARD_ADRESSEN:
            _kaarten[adres] = {}


def zet_registers(adres: int, register: int, waarden: list[int]) -> None:
    """Zet opeenvolgende registers vanaf 'register' op de gegeven bytes."""
    with _lock:
        kaart = _kaarten.setdefault(adres, {})
        for i, waarde in enumerate(waarden):
            kaart[register + i] = waarde & 0xFF


def verwijder_chip(adres: int) -> None:
    """Haal een chip weg: elke toegang geeft daarna OSError."""
    with _lock:
        _kaarten.pop(adres, None)


def laat_falen(adres: int, falen: bool = True) -> None:
    """Foutinjectie: de chip is er wel, maar elke toegang mislukt."""
    with _lock:
        if falen:
            _falen.add(adres)
        else:
            _falen.discard(adres)


def geschreven(adres: int | None = None) -> list[tuple[int, int, list[int]]]:
    """Alles wat naar een adres (of naar alle adressen) is geschreven."""
    with _lock:
        return [w for w in _schrijflog if adres is None or w[0] == adres]


def _kaart(adres: int) -> dict[int, int]:
    if adres in _falen or adres not in _kaarten:
        raise OSError(121, "Remote I/O error")
    return _kaarten[adres]


class SMBus:
    """Zelfde methodes als smbus2.SMBus, voor wat de Oradio gebruikt."""

    def __init__(self, bus=None, force=False):  # pylint: disable=unused-argument
        self.bus = bus

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        self.close()

    def close(self) -> None:
        """Niets te sluiten."""

    def write_quick(self, adres: int) -> None:
        """Probe: OSError als er geen chip op dit adres zit."""
        with _lock:
            _kaart(adres)

    def read_byte_data(self, adres: int, register: int, force=None) -> int:  # pylint: disable=unused-argument
        with _lock:
            return _kaart(adres).get(register, 0)

    def write_byte_data(self, adres: int, register: int, waarde: int, force=None) -> None:  # pylint: disable=unused-argument
        with _lock:
            _kaart(adres)[register] = waarde & 0xFF
            _schrijflog.append((adres, register, [waarde & 0xFF]))

    def read_i2c_block_data(self, adres: int, register: int, lengte: int, force=None) -> list[int]:  # pylint: disable=unused-argument
        with _lock:
            kaart = _kaart(adres)
            return [kaart.get(register + i, 0) for i in range(lengte)]

    def write_i2c_block_data(self, adres: int, register: int, data: list[int], force=None) -> None:  # pylint: disable=unused-argument
        with _lock:
            kaart = _kaart(adres)
            for i, waarde in enumerate(data):
                kaart[register + i] = waarde & 0xFF
            _schrijflog.append((adres, register, [w & 0xFF for w in data]))


reset()
