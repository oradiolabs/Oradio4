"""
De gesimuleerde Oradio: de echte Oradio4-code met nep-hardware.

activeer() moet draaien vóórdat er een Oradio-module wordt geïmporteerd. Het
zet drie dingen klaar:

1. Nep-modules vooraan op sys.path: RPi.GPIO (knoppen en leds), smbus2 (de
   vier I2C-chips), dbus en gi (NetworkManager, alleen voor het importeren).
2. Nep-commando's vooraan op PATH: amixer, aplay, nmcli, systemctl,
   vcgencmd, iptables, sudo. Elke aanroep komt in een logbestand.
3. De map Main/ op sys.path, zodat de Oradio-modules te importeren zijn.

Er wordt geen regel Oradio-code aangepast. Eén ding wordt na het importeren
vervangen: i2c_service.find_i2c_buses() kijkt in /dev naar i2c-apparaten, en
die bestaan niet op een testrunner. Dat is een voorbeeld van bouwblok 2: met
één vaste plek voor hardwaretoegang in de code is ook dit niet meer nodig.
"""

import json
import os
import stat
import sys
import tempfile
from pathlib import Path

HIER = Path(__file__).resolve().parent
MODULES = HIER / "modules"
BIN = HIER / "bin"
REPO = HIER.parent.parent
MAIN = REPO / "Main"

_actief = False
_log: Path | None = None


def activeer() -> None:
    """Zet nep-modules, nep-commando's en Main/ klaar. Mag vaker worden aangeroepen."""
    global _actief, _log  # pylint: disable=global-statement
    if _actief:
        return

    for pad in (str(MAIN), str(REPO / "module_test"), str(MODULES)):
        if pad not in sys.path:
            sys.path.insert(0, pad)

    # Uitvoerbaar maken: wie de bestanden op Windows kopieert, verliest de x-bit
    for script in BIN.iterdir():
        if script.name != "_nep.py":
            script.chmod(script.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)

    os.environ["PATH"] = str(BIN) + os.pathsep + os.environ.get("PATH", "")
    os.environ["ORADIOTEST_PYTHON"] = sys.executable
    _log = Path(tempfile.mkstemp(prefix="oradiotest-commandos-", suffix=".jsonl")[1])
    os.environ["ORADIOTEST_LOG"] = str(_log)
    _actief = True


def na_import_i2c() -> None:
    """Laat I2CService bus 1 vinden, ook zonder /dev/i2c-1."""
    import i2c_service  # pylint: disable=import-outside-toplevel
    i2c_service.find_i2c_buses = lambda: [1]


def commandos(naam: str | None = None) -> list[dict]:
    """Alle aanroepen van nep-commando's sinds de start (of sinds wis_commandos)."""
    if _log is None or not _log.exists():
        return []
    regels = [json.loads(r) for r in _log.read_text(encoding="utf-8").splitlines() if r.strip()]
    return [r for r in regels if naam is None or r["commando"] == naam]


def wis_commandos() -> None:
    """Begin een nieuwe opname van commando-aanroepen."""
    if _log is not None:
        _log.write_text("", encoding="utf-8")
