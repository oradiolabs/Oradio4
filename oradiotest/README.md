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
| `oradiotest/apparaat.py` | Apparaat, echt: de Oradio4 via SSH, met de controle "is dit de juiste Oradio" |
| `oradiotest/bediening.py` | Bediening: vragen in de terminal |
| `oradiotest/rapport.py` | Rapport: JSON, txt en Excel; geheimen gemaskeerd |
| `oradiotest/pytest_plugin.py` | Fixtures voor regressietests (`gpio`, `i2c`, `commandos`, `sonde`) en het verzamelen van uitkomsten |
| `oradiotest/vergelijk.py` | Vergelijkingstabel |
| `tests/regressie/` | Regressietests in pytest, gekoppeld aan check-ID's met `@pytest.mark.check("ID", "titel")` |
| `testcases/` | Handmatige testcases als YAML, voor de functionele test en de eindcontrole |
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

Eén YAML-bestand per testcase in `testcases/`; zie de voorbeelden daar.
Verplicht: `id`, `titel`, `suites`, `stappen` (elk met `doe` en `verwacht`).
Optioneel per stap: `actie` (iets dat de test op de Oradio doet, zoals
`speel_kanaal_toon`) en `vraag` (eigen vraag in plaats van "Klopt dit?").

## Echte Oradio: voorwaarden

- `ssh pi@oradio.local` werkt vanaf de laptop (het liefst met een SSH-sleutel).
- Op de Oradio: `pinctrl` (voor het knipperen van de leds) en `speaker-test`
  (voor SPK-01). Beide zitten standaard in Raspberry Pi OS.
- Op de laptop: Python 3.11 of nieuwer en `pip install openpyxl pyyaml`.
