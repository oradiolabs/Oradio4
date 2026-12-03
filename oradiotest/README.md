# oradiotest

Eén testbibliotheek voor de drie testen van de Oradio4:

| Suite | Waar | Commando |
|---|---|---|
| Regressie | GitHub Actions of je eigen Linux-machine, zonder Oradio | `python -m oradiotest run --suite regressie` |
| Functioneel | Laptop van de tester, met een Oradio op het netwerk | `python -m oradiotest run --suite functioneel --host oradio.local` |
| Eindcontrole | Productiewerkplek, met een Oradio op het netwerk | `python -m oradiotest run --suite eindcontrole --host oradio.local` |

Rapporten vergelijken:

```
python -m oradiotest compare rapporten/*.json
python -m oradiotest compare rapporten/*.json --format xlsx --uit vergelijking.xlsx
```

## Wat waar staat

| Pad | Bouwblok |
|---|---|
| `oradiotest/simulatie/` | Apparaat, gesimuleerd: nep-`RPi.GPIO`, nep-`smbus2`, nep-`dbus`/`gi`, nep-commando's (`amixer`, `aplay`, `nmcli`, ...) |
| `oradiotest/eindcontrole.py` | Eindcontrole en functionele test op een echte Oradio4 via SSH; overgezet uit de Oradio3-eindcontrole, elke stap met een vaste check-ID |
| `oradiotest/eindcontrole_config.json` | Instellingen daarvoor: drempels, testwifi, goedgekeurde versies, RMS |
| `oradiotest/apparaat.py` | Wat uit de Oradio4-code wordt afgeleid: de led-pinnen en het knipperscript |
| `oradiotest/bediening.py` | Bediening: vragen in de terminal |
| `oradiotest/rapport.py` | Rapport: JSON, txt en Excel; geheimen gemaskeerd |
| `oradiotest/pytest_plugin.py` | Fixtures voor regressietests (`gpio`, `i2c`, `commandos`, `sonde`) en het verzamelen van uitkomsten |
| `oradiotest/vergelijk.py` | Vergelijkingstabel |
| `tests/regressie/` | Regressietests in pytest, gekoppeld aan check-ID's met `@pytest.mark.check("ID", "titel")` |
| `tests/unit/` | Unittests per module (voorheen in `module_test/`); de regressie draait elk bestand in een eigen proces en rapporteert ze als UNIT-<module> |
| `tests/functioneel/` | Handmatige testcases als YAML; de functionele test loopt ze na de eindcontrole-stappen door |
| `.python-version` | De Python-versie van de Oradio; gebruikt door de workflow en door check SYS-02 |

## Een regressietest schrijven

```python
import pytest
from volume_control import VolumeControl

@pytest.mark.check("VOL-01", "Volumeknop regelt het mastervolume")
def test_iets(i2c, sonde, commandos):
    i2c.zet_registers(0x4D, 0x00, [0x0F, 0xFC])    # nep-chip: knop helemaal rechts
    ...
    assert sonde.command("Volume changed")          # wacht op een bericht op de bus
    assert commandos("amixer")                      # welke systeemcommando's zijn aangeroepen
```

## Een handmatige testcase schrijven

Eén YAML-bestand per testcase in `tests/functioneel/`; zie de voorbeelden daar.
Verplicht: `id`, `titel`, `suites`, `stappen` (elk met `doe` en `verwacht`).
Optioneel per stap: `actie` (iets dat de test op de Oradio doet, zoals
`speel_kanaal_toon`) en `vraag` (eigen vraag in plaats van "Klopt dit?").

## Eindcontrole en functionele test

Beide draaien dezelfde stappen als de Oradio3-eindcontrole: verbinding en identiteit, de leds
knipperen (ID-02) en de Python-versie (SYS-02), verse start, voeding, diensten, opslag, stick,
logs, knoppen, volume, luidsprekers en fase, lichtsensor, webinterface, RMS, systeem en logs na
de test. De eindcontrole sluit bij een volledig geslaagde test af met de oplevering
(klantwifi, RMS-instellingen, muziekoverzicht, testwifi). De functionele test slaat de
oplevering over en loopt daarna de YAML-testcases uit `tests/functioneel/` door.

Voorwaarden:

- Een Linux-shell (op Windows: WSL), Python 3.11 of nieuwer en `pip install openpyxl pyyaml`.
- De Oradio is bereikbaar via SSH (`--host`, standaard `oradio.local`; in WSL wordt een
  .local-naam via Windows opgezocht).
- Op de Oradio: `pinctrl`, `speaker-test`, `mpc` en de Oradio-venv met smbus2 (standaard aanwezig).
- Zet in `eindcontrole_config.json` bij `approved_versions` de goedgekeurde softwareversie(s);
  zonder lijst is SW-01 onvolledig.
