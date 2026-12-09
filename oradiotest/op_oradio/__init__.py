"""
Op een echte Oradio: het raamwerk voor de eindcontrole en de functionele test van de Oradio4,
overgezet uit de Oradio3-eindcontrole (eindcontrole.py, script 7.0 van 4 december 2026).

Wordt gestart via:
    python -m oradiotest run --suite eindcontrole [--host oradio.local]
    python -m oradiotest run --suite functioneel  [--host oradio.local]

Draait op de testcomputer: Linux, macOS of Windows met WSL (Python 3.9+ en ssh); niet in een
gewone Windows-opdrachtprompt. Controleert een Oradio4 over SSH met alleen wat al op de Oradio
staat: oradio.log, journalctl, systemctl, vcgencmd, findmnt, lsblk, df, dd, amixer, mpc, nmcli,
speaker-test, aplay, pinctrl en de smbus2 uit de Oradio-venv (alleen lezen op I2C). Er wordt niets
geïnstalleerd en geen Oradio-code veranderd.

Het adres komt uit de config of --host (standaard oradio.local). Bij een gewone .local-naam
zoekt het script alle Oradio's op het netwerk af (oradio.local, oradio-2.local ...) en houdt de
Oradio4's over; andere Oradio's worden genoemd en overgeslagen. Bij een IP-adres of een andere
naam wordt alleen dat apparaat gebruikt. In beide gevallen knipperen de leds van elke gevonden
Oradio4 en antwoordt de tester j bij de Oradio die hij wil testen (ID-02). Stoppen kan altijd met
Ctrl-C of met q als antwoord op een vraag.

Wat veranderd is ten opzichte van de Oradio3-versie:
- ~/Oradio3 wordt ~/Oradio4; "Serving Oradio3 page" wordt "Serving Oradio4 page".
- De led-pinnen komen uit Main/gpio_service.py en constants.env van deze checkout.
- Ook bij een vast adres knippert de Oradio voordat de test begint.
- Een lege speellijst bevat in de Oradio4 een dummy-regel (https://dummy.mp3); die telt niet mee.
- De Python-versie op de Oradio moet gelijk zijn aan .python-version (SYS-02).
- Elke stap heeft een vaste check-ID; het rapport is het gemeenschappelijke oradiotest-formaat
  (JSON, txt, Excel). Rapport, logarchief en muziekoverzicht van een run beginnen met dezelfde
  naam: <suite>_<serienummer>_<starttijd>.
- Welke checks in welke suite draaien, en in welke volgorde, staat in de catalogus
  (tests/catalogus/<id>.yaml); de functionele test draait daarmee ook de checks met stappen.
- Het muziekoverzicht gebruikt tools/USB_Muziek2pdf.sh uit deze repo.

Status: de stappen, commando's en logmeldingen komen uit de Oradio3-eindcontrole en zijn
nagelopen tegen de Oradio4-code (commit 540c006). Ze moeten op een echte Oradio4 worden
uitgeprobeerd.

Indeling:
  oradiotest/op_oradio/   het raamwerk: verbinding, de Oradio kiezen, basis (uitslag, vragen,
                          logs), het plan uit de catalogus, de run, rapport en start()
  tests/op_oradio/        de checks zelf, één bestand per onderwerp; elk bestand heeft een
                          klasse met methodes die de catalogus aanwijst met
                          uitvoering: tests/op_oradio/<bestand>.py::<methode>
FinalCheck is het raamwerk plus alle klassen uit tests/op_oradio/ samen; checks roepen
elkaars methodes en die van het raamwerk aan via self.
"""

import importlib.util
import sys

from oradiotest import apparaat  # noqa: F401  (de regressie gebruikt ec.apparaat)
from oradiotest.op_oradio.basis import Basis
from oradiotest.op_oradio.config import DEFAULT_CONFIG, INCOMPLETE, PASSED, REJECTED, REPO  # noqa: F401
from oradiotest.op_oradio.kiezen import Kiezen
from oradiotest.op_oradio.plan import CATALOGUS, STAP_IDS, TITELS, check_id, checks_van, in_suite, plan  # noqa: F401
from oradiotest.op_oradio.run import Run, start  # noqa: F401
from oradiotest.op_oradio.verbinding import (  # noqa: F401
    BLINK_SH,
    PROBE_SH,
    Aborted,
    NotChosen,
    Oradio,
    blink_script,
    resolve_address,
    sort_probes,
)

CHECKS = REPO / "tests" / "op_oradio"


def _laad_checks() -> dict:
    """Elk bestand in tests/op_oradio/ als module (naam: oradiotest_checks.<bestand>)."""
    modules = {}
    for pad in sorted(CHECKS.glob("*.py")):
        if pad.name.startswith("_"):
            continue
        naam = f"oradiotest_checks.{pad.stem}"
        spec = importlib.util.spec_from_file_location(naam, pad)
        module = importlib.util.module_from_spec(spec)
        sys.modules[naam] = module
        spec.loader.exec_module(module)
        modules[pad.stem] = module
    return modules


MODULES = _laad_checks()


def module(naam: str):
    """Een checkbestand uit tests/op_oradio/, bijvoorbeeld module("volume")."""
    return MODULES[naam]


def _klassen(m) -> list[type]:
    return [k for k in vars(m).values() if isinstance(k, type) and k.__module__ == m.__name__]


FinalCheck = type("FinalCheck", (Run, Kiezen, *[k for m in MODULES.values() for k in _klassen(m)], Basis),
                  {"__doc__": "Het raamwerk plus alle checks uit tests/op_oradio/."})
