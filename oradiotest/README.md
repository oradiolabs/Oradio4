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
| `oradiotest/eindcontrole.py` | Eindcontrole en functionele test op een echte Oradio4 via SSH; overgezet uit de Oradio3-eindcontrole (script 7.0), elke stap met een vaste check-ID |
| `oradiotest/eindcontrole_config.json` | Alleen de instellingen die afwijken van de standaard: goedgekeurde versies, testwifi, bekende systeemmeldingen |
| `oradiotest/eindcontrole_config.json.template` | Alle instellingen met hun standaardwaarde, om er een uit te kopiëren |
| `oradiotest/apparaat.py` | Wat uit de Oradio4-code wordt afgeleid: de led-pinnen |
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

Beide draaien dezelfde stappen als de Oradio3-eindcontrole (script 7.0):

1. **Oradio kiezen.** Bij een gewone .local-naam (standaard `oradio.local`) zoekt het script alle
   Oradio's op het netwerk af (`oradio.local`, `oradio-2.local` t/m `oradio-10.local`) en houdt
   de Oradio4's over; andere Oradio's worden genoemd en overgeslagen. Bij `--host` met een
   IP-adres is dat het enige apparaat. Elke gevonden Oradio4 knippert met alle leds, ook als er
   maar één is; antwoord **j** bij de Oradio die je wilt testen (ID-02).
2. **De test:** identiteit en Python-versie (SYS-02), verse start, voeding, diensten, opslag, de
   stick (inhoud, hardware, leestest van ongeveer 40 s, kernelmeldingen), logs, knoppen,
   volume, luidsprekers en fase, lichtsensor, webinterface, RMS, systeem en logs na de test.
3. **Alleen de eindcontrole**, en alleen als alles geslaagd is: de oplevering (klantwifi,
   RMS-instellingen, muziekoverzicht, testwifi).

De functionele test slaat de USB-leestest en de oplevering over, en loopt daarna de
YAML-testcases uit `tests/functioneel/` door.

Elke vraag begint met `>>`. Stoppen kan altijd met Ctrl-C, of met **q** als antwoord op een
vraag; het script vraagt dan of de verzamelde testgegevens opgeruimd moeten worden.

Alle bestanden van een run beginnen met dezelfde naam, bijvoorbeeld:

```
rapporten/eindcontrole_47b1a5c3_20261206-141155.json / .txt / .xlsx
rapporten/eindcontrole_47b1a5c3_20261206-141155_logs_voor_test.tar.gz   (alleen als de test niet geslaagd is)
rapporten/eindcontrole_47b1a5c3_20261206-141155_Muziek_overzicht.pdf
```

Voorwaarden:

- Linux, macOS of Windows met WSL (niet een gewone Windows-opdrachtprompt), Python 3.11 of
  nieuwer, ssh en `pip install openpyxl pyyaml`. Voor het muziekoverzicht installeert het
  script bij de eerste keer zelf reportlab (met apt, of anders met pip zonder sudo).
- De Oradio is bereikbaar via SSH. In WSL wordt een .local-naam via Windows opgezocht; werkt
  zoeken niet, geef dan het IP-adres mee met `--host`.
- Op de Oradio: `pinctrl`, `speaker-test`, `mpc` en de Oradio-venv met smbus2 (standaard aanwezig).

Instellingen: `eindcontrole_config.json` bevat alleen wat afwijkt van de standaard. Zet bij
`approved_versions` de goedgekeurde softwareversie(s); zonder lijst is SW-01 in de eindcontrole
onvolledig. De functionele test eist geen goedkeuring: hij verifieert ook een verse build van
main. Beide leggen de versie en de commit van de software op de Oradio vast (uit
`/var/log/oradio_sw_version.log`), met een opmerking als de tests van een andere commit komen. Moet
een andere instelling anders, kopieer die dan uit `eindcontrole_config.json.template` (van een
blok zoals `log_lines` alleen de onderdelen die je verandert). Regressietest TST-12 bewaakt
dat de template gelijk blijft aan de standaardwaarden in `eindcontrole.py`.

De beslislogica van de eindcontrole (leestest, USB, logbeoordeling, volumeknop, keuze van de
Oradio) heeft eigen regressietests in `tests/regressie/test_eindcontrole_logica.py` (TST-04 t/m
TST-15). Een fout daarin zou elk apparaat ten onrechte goed- of afkeuren.
