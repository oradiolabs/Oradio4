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
| `tests/catalogus/` | **De catalogus: alle checks over de Oradio**, één YAML-bestand per check met ID, titel, suites, volgorde, en hoe de check getoetst wordt (zie hieronder) |
| `oradiotest/catalogus.py` | Leest en controleert de catalogus |
| `oradiotest/op_oradio/` | Het raamwerk voor eindcontrole en functionele test op een echte Oradio4 via SSH (overgezet uit de Oradio3-eindcontrole, script 7.0): verbinding en het kiezen van de Oradio (`verbinding.py`, `kiezen.py`), uitslag vastleggen, vragen en logs (`basis.py`), het plan uit de catalogus (`plan.py`), de run en het rapport (`run.py`), standaardinstellingen (`config.py`). De checks zelf staan in `tests/op_oradio/` |
| `oradiotest/testcases.py` | Voert de `stappen` van een check uit op een echte Oradio |
| `oradiotest/eindcontrole_config.json` | Alleen de instellingen die afwijken van de standaard: goedgekeurde versies, testwifi, bekende systeemmeldingen |
| `oradiotest/eindcontrole_config.json.template` | Alle instellingen met hun standaardwaarde, om er een uit te kopiëren |
| `oradiotest/apparaat.py` | Wat uit de Oradio4-code wordt afgeleid, op de Oradio zelf gelezen: de led-pinnen, het volumebereik (VOL-01) en de grenzen van lichtsensor en achtergrondlicht (LGT-01) |
| `oradiotest/bediening.py` | Bediening: vragen in de terminal, voor alle checks hetzelfde |
| `oradiotest/rapport.py` | Rapport: JSON, txt en Excel; geheimen gemaskeerd |
| `oradiotest/pytest_plugin.py` | Fixtures voor regressietests (`gpio`, `i2c`, `commandos`, `sonde`) en het verzamelen van uitkomsten |
| `oradiotest/vergelijk.py` | Vergelijkingstabel |
| `tests/simulatie/` | Checks uit de catalogus getoetst tegen de gesimuleerde Oradio (pytest), met `@pytest.mark.check("ID")` |
| `tests/op_oradio/` | Checks uit de catalogus als code op een echte Oradio, één bestand per onderwerp (`volume.py`, `stick.py`, ...) |
| `tests/gereedschap/` | `TST-`-checks over oradiotest zelf (pytest) |
| `tests/README.md` | De scope van elke map onder `tests/` en welke suite wat draait |
| `tests/unit/` | Unittests per module (voorheen in `module_test/`); de regressie draait elk bestand in een eigen proces en rapporteert ze als UNIT-<module> |
| `.python-version` | De Python-versie van de Oradio; gebruikt door de workflow en door check SYS-02 |

## De catalogus: één YAML-bestand per check

Elke check over de Oradio heeft een bestand `tests/catalogus/<ID>.yaml`. Daar staat wat de Oradio
moet doen (de afspraak), in welke suites dat getoetst wordt en hoe:

```yaml
id: VOL-01
titel: Volumeknop regelt het volume
suites: [regressie, eindcontrole, functioneel]
volgorde: 70
stap: 07 Volume
uitvoering:
  - tests/simulatie/test_volume.py::test_knop_regelt_volume   # regressie: deze test tegen de simulatie
  - tests/op_oradio/volume.py::s07_volume                  # op de Oradio: deze code
verwacht: >-
  Draaien aan de knop verandert het mastervolume binnen het bereik, beide kanten op.
```

```yaml
id: USB-03
titel: USB-stick zonder ORADIO-label
suites: [functioneel]
volgorde: 900
voorwaarde: "Testschijf USB #2, schoongemaakt volgens PREP-03"
stappen:                       # op de Oradio: deze stappen (oradiotest/testcases.py)
  - doe: Haal de voeding los, vervang de stick en sluit de voeding weer aan.
    verwacht: Aankondiging dat de stick ontbreekt; de Stop-led knippert.
    log: "→ StateUSBAbsent"
    vraag: Hoorde je dat de stick ontbreekt, en knippert de Stop-led?
```

| Veld | Betekenis |
|---|---|
| `id`, `titel`, `suites` | Verplicht. Het bestand heet `<id>.yaml`; suites: `regressie`, `functioneel`, `eindcontrole` |
| `uitvoering` | Een pytest-test (`tests/simulatie/…py::functie`), code op een echte Oradio (`tests/op_oradio/…py::methode`), of een lijst daarvan. CON-01, ID-02, CON-02 en RUN-01 legt het raamwerk zelf vast; die wijzen naar `oradiotest/op_oradio/` |
| `stappen` | Stappen op een echte Oradio, voor wat zonder eigen code kan (zie hieronder) |
| `volgorde` | Volgorde op de Oradio; verplicht bij code op de Oradio, standaard 200. Checks die dezelfde code delen (STK-01, STK-02 en STK-03 in `s04_usb`) laten die code één keer draaien |
| `stap` | De naam waaronder de code de uitslag vastlegt (`record_step`) |
| `verwacht` | Wat er moet gebeuren; verplicht als er geen stappen zijn |
| `voorwaarde`, `testdata` | Bij stappen: wat er klaar moet staan |

De regels, bewaakt door regressietest TST-03:

- **Een check over de Oradio heeft een YAML-bestand.** De regressietest gebruikt alleen de ID:
  `@pytest.mark.check("VOL-01")`; de titel komt uit de YAML.
- **Een check over het testgereedschap zelf** heeft een ID die met `TST-` begint, géén YAML,
  staat in `tests/gereedschap/`, en heeft een titel in de marker: `@pytest.mark.check("TST-04", "Eindcontrole: de leestest oordeelt juist")`.
- `regressie` in suites hoort bij een pytest-test in `uitvoering`, en die test heeft de marker
  met dezelfde ID. Wie een YAML vergeet of een ID verkeerd typt, krijgt een rode regressie.
- `functioneel` of `eindcontrole` in suites vraagt `stappen` of code op de Oradio.
- Elke `uitvoering` in `tests/op_oradio/` of `oradiotest/op_oradio/` bestaat: het bestand,
  met de methode in een klasse.
- Elke stap die de code in die twee mappen vastlegt, hoort bij een check, en andersom.

Unittests in `tests/unit/` vallen hierbuiten; ze komen per bestand in het rapport als
UNIT-<module>.

## Code op een echte Oradio: `tests/op_oradio/`

Een check die code nodig heeft, staat als methode in een bestand per onderwerp:

| Bestand | Checks |
|---|---|
| `identiteit.py` | ID-01, ID-03, SW-01, SYS-02, NET-01 |
| `verse_start.py` | FRS-01 |
| `systeem.py` | PWR-01, SVC-01, STO-01 |
| `stick.py` | STK-01 t/m STK-05 |
| `logs.py` | LOG-01, LOG-02, LOG-03, SYS-01 |
| `knoppen.py` | BTN-01 |
| `volume.py` | VOL-01 |
| `luidsprekers.py` | SPK-01, SPK-02 |
| `licht.py` | LGT-01 |
| `web.py` | WEB-01 |
| `rms.py` | RMS-01 |
| `oplevering.py` | HND-01 t/m HND-05 (alleen eindcontrole, na een volledig geslaagde test) |

Elk bestand heeft één klasse met de methodes van dat onderwerp. Het raamwerk laadt alle
bestanden in deze map en voegt de klassen samen tot `FinalCheck`; een check gebruikt het
raamwerk via `self` (`self.r(...)` voor een commando op de Oradio, `self.judge(...)` voor een
vraag, `self.record_step(...)` voor de uitslag) en kan ook methodes uit een ander bestand
aanroepen. Een nieuw onderwerp is dus een nieuw bestand met een klasse; meer is niet nodig.

```python
class Volume:
    def s07_volume(self):
        ...
        self.record_step("07 Volume", PASSED if goed else REJECTED, reden=reden)
```

Methodenamen moeten over alle bestanden uniek zijn, omdat ze samen één klasse vormen.

## Een nieuwe check: YAML-stappen of code?

Elke check heeft één ID en één bestand; `suites` zegt waar hij draait. De keuze is alleen nog
hoe hij getoetst wordt:

| Wat vraagt de check? | Hoe | Voorbeeld |
|---|---|---|
| Doen, verwachten, een logmelding, een commando op de Oradio, een vraag aan de tester | `stappen` in de YAML | USB-03, WEB-12 |
| Rekenwerk, herhalen, wachten op een toestand, een externe dienst | Code in `tests/op_oradio/<onderwerp>.py`, aangewezen met `uitvoering` | STK-04 leestest, VOL-01 |
| Gedrag dat zonder hardware te toetsen is | Een pytest-test in `tests/simulatie/`, aangewezen met `uitvoering`; `regressie` erbij in suites | WEB-10, BTN-02 |

Kijk eerst of er al een check is die het (bijna) doet, en breid die uit. Groeit een check met
stappen uit zijn vorm, verhuis de stappen dan naar code; de ID en het bestand blijven.

Eén check is één afspraak, ook als hij meerdere dingen bekijkt: BTN-01 toetst vijf knoppen met
één oordeel, en wat er misging staat in de reden. Maak een aparte check als een deel los kan
falen én een andere opvolging vraagt, of in een andere suite of op een ander moment moet
draaien (zoals de USB-leestest STK-04, alleen in de eindcontrole). Geef zo'n check bij
code op de Oradio ook een eigen methode: dan raakt een fout in die code alleen die check.

### Een regressietest

```python
import pytest
from volume_control import VolumeControl

@pytest.mark.check("VOL-01")
def test_knop_regelt_volume(i2c, sonde, commandos):
    i2c.zet_registers(0x4D, 0x00, [0x0F, 0xFC])    # nep-chip: knop helemaal rechts
    ...
    assert sonde.command("Volume changed")          # wacht op een bericht op de bus
    assert commandos("amixer")                      # welke systeemcommando's zijn aangeroepen
```

### Stappen

- Elke stap heeft `doe` en `verwacht`.
- De test kan zelf controleren:
  - `log`: logmelding(en) die binnen `binnen` seconden (standaard 20) in oradio.log moeten
    verschijnen, bijvoorbeeld `"→ StateUSBAbsent"`;
  - `actie`: een shellcommando op de Oradio dat met code 0 moet eindigen, met eventueel
    `uitvoer`: tekst die in de uitvoer moet staan.
- Een stap met `log` of `actie` en zonder `vraag` beoordeelt de test zelf. Zonder controle, of
  met `vraag` erbij, vraagt de test de tester: "Klopt dit?" of de eigen `vraag`.
- In de teksten worden `{serienummer}`, `{softwareversie}` en `{testwifi}` ingevuld.
- Onbekende velden worden geweigerd (een typfout valt zo meteen op).

Let op: een `#` na een spatie begint in YAML commentaar. Zet een tekst met `#` tussen
aanhalingstekens.

## Vragen en antwoorden

Alle checks op de Oradio vragen en tonen op dezelfde manier
(`oradiotest/bediening.py`):

```
>> Brandde bij elke knop de juiste led? [j/n/q] n
   Wat zag je? led 3 bleef uit
   GitHub-issue (bijv. #123, Enter = geen): #57
AFGEKEURD  BTN-01  06 Knoppen — led of muziek niet in orde
                   led 3 bleef uit
```

- **j** = ja, **n** = nee, **q** = stoppen (net als Ctrl-C).
- Bij een oordeel over de Oradio vraagt **n** door naar wat je zag en een GitHub-issue; beide
  komen in het rapport (Excel-kolommen Actual en GitHub Issue).
- Een n.v.t.-antwoord is er niet: een controle die niet past, hoort niet in de run.

## Eindcontrole en functionele test

Beide draaien de checks uit `tests/catalogus/` met hun suite, in de volgorde van het veld
`volgorde`. De stappen komen uit de Oradio3-eindcontrole (script 7.0):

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

De USB-leestest (STK-04) en de oplevering (HND-01 t/m 05) hebben alleen `eindcontrole` als
suite. De functionele test draait daarna de checks met stappen: USB-01 en USB-06 t/m 08
(stick eruit en erin), WEB-02, WEB-10 en WEB-12 met een telefoon via OradioAP, en tot slot de
checks die de Oradio herstarten met een andere stick (USB-03, USB-02, USB-04, USB-05; volgorde
900 t/m 903; USB-05 eindigt met de originele stick). Met `--alleen USB-07` draait van de checks
met stappen alleen USB-07.

Stoppen kan altijd met Ctrl-C, of met **q** als antwoord op een vraag; het script vraagt dan of
de verzamelde testgegevens opgeruimd moeten worden.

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

Grenzen die de Oradio zelf gebruikt, staan niet in de config maar komen uit `Main/` op de
Oradio (via SSH uit `~/Oradio4`), zodat de test de versie gebruikt die er echt op staat: de
led-pinnen (ID-02), `VOL_MIN`/`VOL_MAX`/`ADC_MIN`/`ADC_MAX` (VOL-01) en `ALS_MIN`/`BACKLIGHT_*`
(LGT-01). Ze staan in het rapport bij de check (`grenzen_uit_main`). Zijn ze niet te lezen,
dan is de check onvolledig. TST-21 bewaakt dat de namen in `Main/` blijven bestaan.

Instellingen: `eindcontrole_config.json` bevat alleen wat afwijkt van de standaard. Zet bij
`approved_versions` de goedgekeurde softwareversie(s); zonder lijst is SW-01 in de eindcontrole
onvolledig. De functionele test eist geen goedkeuring: hij verifieert ook een verse build van
main. Beide leggen de versie en de commit van de software op de Oradio vast (uit
`/var/log/oradio_sw_version.log`), met een opmerking als de tests van een andere commit komen. Moet
een andere instelling anders, kopieer die dan uit `eindcontrole_config.json.template` (van een
blok zoals `log_lines` alleen de onderdelen die je verandert). Regressietest TST-12 bewaakt
dat de template gelijk blijft aan de standaardwaarden in `oradiotest/op_oradio/config.py`.

De beslislogica van de eindcontrole (leestest, USB, logbeoordeling, volumeknop, keuze van de
Oradio) heeft eigen regressietests in `tests/gereedschap/test_eindcontrole_logica.py` (TST-04 t/m
TST-15), het uitvoeren van stappen en de catalogus in `tests/gereedschap/test_testcases_uitvoeren.py`
(TST-17 t/m TST-19). Een fout daarin zou elk apparaat ten onrechte goed- of afkeuren.

TST-23 (`tests/gereedschap/test_volledige_run.py`) draait de functionele test en de eindcontrole
helemaal door tegen een nep-Oradio (`tests/gereedschap/nep_oradio/`: een nep-ssh die de commando's
lokaal uitvoert, met nep-versies van `amixer`, `lsblk`, `dd`, `systemctl`, ...), met vaste
antwoorden van de tester. De oplevering draait daarbij ook. Hij faalt als een check onvolledig wordt
door een fout in het script, of als code uit het plan niet gedraaid heeft. Of de Oradio goed is,
toetst hij niet.

TST-24 (`tests/gereedschap/test_logmeldingen.py`) bewaakt dat de logmelding waarop de
USB-stappen wachten (`blocked (USB absent)`) ook echt uit de toestandsmachine in
`Main/oradio_control.py` komt. Hij draait die met het harnas van `tests/unit/test_state_machine_race.py`.

TST-25 (zelfde bestand) bewaakt dat een stap met `herstart` alleen de log van de nieuwe opstart
leest: alles na de laatste `STARTUP imports done`, los van de klok van de Oradio.
