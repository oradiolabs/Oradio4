"""
Nep-RPi.GPIO voor de gesimuleerde Oradio.

Gedraagt zich als de echte module voor wat GPIOService gebruikt, en houdt bij
welke pin welk niveau heeft. Een test drukt een knop met druk(pin) en laat hem
los met los(pin); de geregistreerde edge-callback wordt dan aangeroepen, net
als op de Pi. De callback loopt hier in de thread van de test, niet in een
aparte interrupt-thread.
"""

from threading import Lock

# Constanten zoals RPi.GPIO ze kent
BCM = 11
BOARD = 10
OUT = 0
IN = 1
HIGH = 1
LOW = 0
PUD_UP = 22
PUD_DOWN = 21
PUD_OFF = 20
RISING = 31
FALLING = 32
BOTH = 33

_lock = Lock()
_mode = None
_niveaus: dict[int, int] = {}       # pin -> HIGH/LOW
_richting: dict[int, int] = {}      # pin -> IN/OUT
_callbacks: dict[int, object] = {}  # pin -> callback(channel)


##### Wat de Oradio-code aanroept #########################

def setwarnings(_flag) -> None:
    """Niets te doen."""


def setmode(mode) -> None:
    """Onthoud de nummering (BCM of BOARD)."""
    global _mode  # pylint: disable=global-statement
    _mode = mode


def getmode():
    """Geef de ingestelde nummering terug."""
    return _mode


def setup(pin, direction, initial=None, pull_up_down=PUD_OFF) -> None:
    """Zet een pin als in- of uitgang; een ingang met pull-up staat HIGH."""
    with _lock:
        _richting[pin] = direction
        if direction == OUT:
            _niveaus[pin] = HIGH if initial is None else initial
        else:
            _niveaus[pin] = HIGH if pull_up_down == PUD_UP else LOW


def output(pin, value) -> None:
    """Schrijf een uitgang."""
    with _lock:
        if _richting.get(pin) != OUT:
            raise RuntimeError(f"Pin {pin} is geen uitgang")
        _niveaus[pin] = HIGH if value else LOW


def input(pin) -> int:  # pylint: disable=redefined-builtin
    """Lees een pin."""
    with _lock:
        if pin not in _niveaus:
            raise RuntimeError(f"Pin {pin} is niet ingesteld")
        return _niveaus[pin]


def add_event_detect(pin, _edge, callback=None, bouncetime=None) -> None:  # pylint: disable=unused-argument
    """Registreer de callback voor flanken op deze pin."""
    with _lock:
        if callback is not None:
            _callbacks[pin] = callback


def add_event_callback(pin, callback) -> None:
    """Registreer een extra callback."""
    with _lock:
        _callbacks[pin] = callback


def remove_event_detect(pin) -> None:
    """Haal de callback weg."""
    with _lock:
        _callbacks.pop(pin, None)


def cleanup(*_args) -> None:
    """Zet alles terug naar de begintoestand."""
    reset()


##### Wat een test gebruikt ###############################

def reset() -> None:
    """Begin schoon: geen pinnen, geen callbacks."""
    global _mode  # pylint: disable=global-statement
    with _lock:
        _mode = None
        _niveaus.clear()
        _richting.clear()
        _callbacks.clear()


def niveau(pin) -> int | None:
    """Huidig niveau van een pin, of None als hij niet is ingesteld."""
    with _lock:
        return _niveaus.get(pin)


def _flank(pin, waarde) -> None:
    with _lock:
        if _richting.get(pin) != IN:
            raise RuntimeError(f"Pin {pin} is geen ingang")
        _niveaus[pin] = waarde
        callback = _callbacks.get(pin)
    if callback is not None:
        callback(pin)


def druk(pin) -> None:
    """Knop indrukken: de ingang gaat LOW (actief laag, pull-up)."""
    _flank(pin, LOW)


def los(pin) -> None:
    """Knop loslaten: de ingang gaat terug naar HIGH."""
    _flank(pin, HIGH)
