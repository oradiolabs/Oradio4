# tests/catalogus/

Wat de Oradio moet doen: één YAML-bestand per check. Elk bestand is een afspraak over de
Oradio, met de suites waarin hij getoetst wordt en hoe. De eindcontrole en de functionele test
lezen deze map om te bepalen wat ze draaien en in welke volgorde; de regressie gebruikt hem voor
de titels en om de koppeling met de code te bewaken (TST-03).

Checks over het testgereedschap zelf (`TST-…`) staan hier niet; die staan alleen als test in
`tests/gereedschap/`.

## Een nieuwe check in vijf stappen

1. Kijk of er al een check is die het (bijna) doet. Zo ja: breid die uit.
2. Kies een ID: een bestaand voorvoegsel (zie hieronder) met het eerstvolgende vrije nummer.
   Komt de check uit de Excel-bestanden, gebruik dan de ID uit Excel.
3. Kopieer een van de sjablonen hieronder naar `<ID>.yaml` in deze map.
4. Vul in, en kies hoe de check getoetst wordt: stappen op een echte Oradio, code in de
   eindcontrole, een test tegen de simulatie, of een combinatie.
5. Draai de regressie (`python -m oradiotest run --suite regressie`). TST-01 en TST-03
   melden een fout veld, een ontbrekende test of een verkeerde koppeling.

## Sjabloon: stappen op een echte Oradio

Voor gedrag dat een tester met de Oradio (en eventueel een telefoon) doorloopt. De test
controleert zelf wat in de log te zien is; de tester beoordeelt wat hij hoort en ziet.

```yaml
# Herkomst: bijvoorbeeld VS Oradio.xlsm (TC USB Disk), of het issue dat hem vroeg.
id: USB-09
titel: Korte titel, zoals hij in het rapport komt
suites: [functioneel]                # functioneel en/of eindcontrole
volgorde: 200                        # optioneel; 200 = na de stappen van de eindcontrole,
                                     # 900+ = achteraan (herstart de Oradio of wisselt de stick)
voorwaarde: Wat er klaar moet staan voordat de eerste stap begint
testdata: usb/naam-van-testdata      # optioneel
stappen:
  - doe: Wat de tester doet.
    verwacht: Wat er dan moet gebeuren (wat de tester ziet en hoort).
    log: "→ StateUSBAbsent"          # optioneel: melding(en) die in oradio.log moet(en) verschijnen
    binnen: 20                       # optioneel: seconden voor 'log' (standaard 20)
    vraag: Klopt wat je ziet en hoort?   # optioneel: eigen vraag in plaats van "Klopt dit?"
  - doe: Een stap die de test zelf op de Oradio uitvoert.
    verwacht: Wat het commando moet laten zien.
    actie: cat /var/log/oradio_sw_version.log   # optioneel: shellcommando op de Oradio
    uitvoer: "{softwareversie}"                 # optioneel: tekst die in de uitvoer moet staan
```

## Sjabloon: code op een echte Oradio

Voor wat rekenwerk, herhalen of wachten op een toestand vraagt. De code staat als methode in
`tests/op_oradio/<onderwerp>.py` (in de klasse van dat bestand) en legt de uitslag vast met
`self.record_step("<stap>", …)`. Een nieuw onderwerp is een nieuw bestand met een klasse.

```python
# tests/op_oradio/systeem.py
class Systeem:
    def s03_naam(self):
        _, uit = self.r("vcgencmd get_throttled", 5)    # commando op de Oradio: (code, uitvoer)
        if uit.strip().endswith("0x0"):
            self.record_step("03 Naam van de stap", PASSED, throttled=uit.strip())
        else:
            self.record_step("03 Naam van de stap", REJECTED, reden=f"onderspanning: {uit.strip()}")
```

```yaml
id: PWR-02
titel: Korte titel, zoals hij in het rapport komt
suites: [eindcontrole, functioneel]
volgorde: 33                         # verplicht bij code op de Oradio
stap: 03 Naam van de stap            # precies de naam in record_step(...)
uitvoering: tests/op_oradio/systeem.py::s03_naam   # checks met dezelfde methode delen hem
verwacht: >-
  Wat er moet gebeuren, in één of twee zinnen. Noem waar de grens vandaan komt als die uit
  Main/ op de Oradio komt.
```

## Sjabloon: test tegen de simulatie

Voor gedrag dat zonder hardware te toetsen is. De test staat in `tests/simulatie/` en heeft
`@pytest.mark.check("<ID>")`, zonder titel.

```yaml
id: BTN-03
titel: Korte titel, zoals hij in het rapport komt
suites: [regressie]
uitvoering: tests/simulatie/test_knoppen_en_leds.py::test_naam
verwacht: >-
  Wat er moet gebeuren, in één of twee zinnen.
```

## Combinaties

Eén check, één afspraak, op meer manieren getoetst: zet alle suites erin en elke uitvoering.

```yaml
uitvoering:
  - tests/simulatie/test_volume.py::test_knop_regelt_volume   # regressie
  - tests/op_oradio/volume.py::s07_volume                  # op de Oradio
```

Of `uitvoering` voor de regressie met `stappen` voor een echte Oradio (zoals WEB-10 en WEB-12).

## Velden

| Veld | Verplicht | Betekenis |
|---|---|---|
| `id` | ja | Gelijk aan de bestandsnaam zonder `.yaml` |
| `titel` | ja | Kort; zo staat de check in het rapport en in de Excel-export |
| `suites` | ja | `regressie`, `functioneel`, `eindcontrole` (een of meer) |
| `uitvoering` | bij regressie of code op de Oradio | Een test `tests/simulatie/…py::functie`, een methode `tests/op_oradio/…py::methode`, of een lijst |
| `stappen` | of `uitvoering` met code op de Oradio, bij functioneel/eindcontrole | Zie hieronder |
| `volgorde` | bij code op de Oradio | Volgorde op de Oradio; standaard 200 |
| `stap` | bij code op de Oradio | De naam in `record_step(...)` |
| `verwacht` | zonder `stappen` | Wat er moet gebeuren |
| `voorwaarde`, `testdata` | nee | Bij stappen: wat er klaar moet staan |

Velden van een stap: `doe` en `verwacht` (verplicht), `vraag`, `log`, `binnen`, `herstart`,
`actie`, `uitvoer`, en `auto` (alleen voor de simulatie, later). Een stap met `log` of `actie` en
zonder `vraag` beoordeelt de test zelf; met `vraag` erbij moeten allebei kloppen.

Gaat in een stap de voeding eraf en weer aan, zet er dan `herstart: true` bij. De test vraagt dan
geen Enter, maar ziet zelf wanneer de Oradio opnieuw is opgestart (een nieuw boot-ID, hoogstens
180 s). `log` kijkt daarna alleen naar de log van die nieuwe opstart, ook als de klok van de
Oradio na de stroomonderbreking nog achterloopt. Zie USB-02 t/m USB-05.

```yaml
  - doe: |
      Haal de voeding los, vervang de stick en sluit de voeding weer aan.
      De test ziet zelf wanneer de Oradio weer is opgestart; Enter is niet nodig.
    verwacht: Aankondiging dat de USB-stick ontbreekt; de Stop-led knippert.
    herstart: true
    log: "blocked (USB absent)"
    binnen: 60                       # seconden voor 'log', na de herstart
``` In alle teksten
worden `{serienummer}`, `{softwareversie}` en `{testwifi}` ingevuld. Onbekende velden worden
geweigerd. Een `#` na een spatie begint in YAML commentaar: zet zo'n tekst tussen
aanhalingstekens.

## Voorvoegsels

| Voorvoegsel | Onderwerp |
|---|---|
| CON, ID, SW, SYS, NET, RUN | Verbinding, identiteit, software, systeem, netwerk, de run |
| FRS, PWR, SVC, STO, LOG | Verse start, voeding, diensten, opslag, logs |
| STK | De stick als hardware (eindcontrole) |
| USB | Gedrag met de stick (uit Excel) |
| BTN, LED, VOL, SPK, LGT | Knoppen, leds, volume, luidsprekers, lichtsensor |
| WEB, RMS | Webinterface, RMS |
| HND | Oplevering (alleen eindcontrole) |
| PS, POW, AFB, WiFi, REC | Nog om te zetten uit Excel: presets, aan/uit, geluid, wifi, crash |

## Volgorde

| Volgorde | Wat |
|---|---|
| 0 | Bij het kiezen van de Oradio en de run zelf (CON, ID-02, RUN) |
| 10–130 | De stappen van de eindcontrole (01 t/m 13), in tientallen |
| 200 | Checks met stappen zonder eigen volgorde |
| 900+ | Checks die de Oradio herstarten of de stick wisselen; de laatste zet de originele stick terug |
