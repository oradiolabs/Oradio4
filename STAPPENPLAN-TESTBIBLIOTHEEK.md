# Proef: één testbibliotheek voor de Oradio4

Deze proef zet de bouwblokken uit "Oradio4: één testbibliotheek" neer, zonder één regel Oradio-code te veranderen. Het gaat om de regressie in GitHub Actions, de functionele test, de eindcontrole en het vergelijken van rapporten.

Inhoud van `oradio4-testbibliotheek-proef.zip`. Pak de zip uit in de hoofdmap van de repo; alle paden staan al goed.

| Pad | Wat |
|---|---|
| `.python-version` | 3.13.5, gelijk aan de Oradio |
| `requirements-test.txt` | pytest, pytest-cov, pytest-playwright, openpyxl, pyyaml, httpx |
| `.github/workflows/regressie.yml` | Regressie bij elke pull request en bij elke push naar `main`, op een ARM-runner |
| `oradiotest/` | De bibliotheek (zie `oradiotest/README.md`) |
| `tests/regressie/` | 18 regressietests: leds, knoppen, volumeknop, webinterface (Playwright), rapport en testcases |
| `testcases/` | 6 voorbeeld-testcases in YAML voor de functionele test en de eindcontrole |

De regressie draait daarnaast de vier bestaande niet-interactieve module-tests mee (180 tests). Lokaal getest: alles groen, in ongeveer 40 seconden, met een coverage van 34% over `Main/`.

---

## Stap 1 – Branch maken en bestanden toevoegen

De proef komt in een branch van `oradiolabs/Oradio4`. Het team merkt daar nauwelijks iets van:

- De workflow staat alleen op deze branch. De regressie draait dus alleen op jouw pull request, niet op die van anderen.
- De trigger op `main`, en het issue bij rood, worden pas actief na de merge.
- De bestaande lintcheck kijkt alleen naar `Main/` en `module_test/`.

De repo is openbaar, dus de ARM-runner is gratis.

1. GitHub Desktop: kies `oradiolabs/Oradio4`. Zorg dat `main` bijgewerkt is (**Fetch origin**, dan **Pull**).
2. **Branch → New branch** `proef/testbibliotheek`, gebaseerd op `main`.
3. Pak de zip uit in de hoofdmap van de repo (de map met `Main/`, `module_test/` en `oradio_install.sh`).
4. Voeg aan `.gitignore` onderaan toe:
   ```
   # Testrapporten (zie oradiotest/README.md)
   rapporten/
   ```
5. Controleer in GitHub Desktop of je 43 nieuwe bestanden ziet en één gewijzigd bestand (`.gitignore`), en verder niets.
6. Commit, met als titel bijvoorbeeld `Proef: testbibliotheek met regressie, functionele test en eindcontrole`, en kies **Publish branch**.

## Stap 2 – Draft pull request: de regressie draait

1. In GitHub Desktop staat na het publiceren een blauwe knop **Preview Pull Request**. Klik op het pijltje rechts daarvan en kies **Create Pull Request** (of via het menu **Branch → Create Pull Request**). GitHub Desktop opent dan de browser, op de pagina "Open a pull request" van GitHub. (Met **Preview Pull Request** zie je eerst in GitHub Desktop welke bestanden erin zitten; dat mag, maar hoeft niet.)
2. Vanaf hier gaat het verder in de browser. Controleer bovenaan de pagina: base `main`, compare `proef/testbibliotheek`.
3. Klik op het pijltje naast de groene knop **Create pull request**, kies **Create draft pull request** en klik op de knop. Een draft kan niet per ongeluk gemerged worden, en de checks draaien wel.
4. Op de pull-request-pagina verschijnt de check **Regressie / regressie**. De eerste run duurt een paar minuten, omdat de pakketten en de browser dan nog geïnstalleerd worden.
5. Klik op de check en dan op **Summary**. Daar zie je:
   - het rapport als tekst (een regel per check-ID);
   - onder **Artifacts**: `regressie-rapport`, met daarin de JSON, de txt, de Excel en `coverage.xml`.

Ook de bestaande check "Python Lint & Deprecated Check" draait. Die kijkt alleen naar `Main/` en `module_test/` en raakt de nieuwe bestanden niet.

## Stap 3 – Laten zien dat de regressie een fout vangt

1. Verander op de branch in `Main/gpio_service.py`, in `set_led_on`, `GPIO.LOW` in `GPIO.HIGH`.
2. Commit en push. De check op de draft pull request wordt rood. `LED-01` staat in het rapport als afgekeurd, met de reden erbij.
3. Draai de wijziging terug, commit en push. De check wordt weer groen.

## Stap 4 – Eindcontrole en functionele test op een echte Oradio

Dit doe je op je laptop, met de Oradio4 op hetzelfde netwerk. De test draait in een **Linux-shell**: op Windows in WSL (Windows Subsystem for Linux), op macOS of Linux in de gewone terminal.

1. **WSL (alleen op Windows).** Heb je nog geen WSL, open dan PowerShell als administrator en typ `wsl --install`. Herstart, en open daarna **Ubuntu** vanuit het Startmenu. Alle commando's hieronder typ je in dat Ubuntu-venster.
2. **De repo in de Linux-shell.** Clone de repo in WSL zelf, niet in je Windows-map. Dat is sneller en voorkomt problemen met regeleinden:
   ```
   git clone https://github.com/oradiolabs/Oradio4.git
   cd Oradio4
   git checkout proef/testbibliotheek
   ```
3. **SSH werkt:** `ssh pi@oradio.local` moet inloggen. Met een SSH-sleutel (`ssh-keygen`, daarna `ssh-copy-id pi@oradio.local`) hoef je daarna geen wachtwoord meer te typen. Zonder sleutel vraagt de test het wachtwoord één keer bij de start.

   Test SSH in WSL met het IP-adres van de Oradio: WSL zelf vindt `oradio.local` niet. De test zoekt `oradio.local` wel op via Windows, net als de Oradio3-eindcontrole. Lukt ook dat niet, gebruik dan `--host` met het IP-adres (`hostname -I` op de Oradio).
4. **Python** (3.11 of nieuwer, standaard aanwezig in Ubuntu). In de map van de repo:
   ```
   sudo apt install python3-venv          (eenmalig, als venv ontbreekt)
   python3 -m venv .venv
   source .venv/bin/activate
   pip install openpyxl pyyaml
   ```
5. **Config nalopen:** `oradiotest/eindcontrole_config.json`. Zet bij `approved_versions` de goedgekeurde Oradio4-versie (bijvoorbeeld `"v4.0.0"`); zonder lijst is SW-01 onvolledig. `test_wifi_ssid` is de naam van het testnetwerk.
6. **Eindcontrole:**
   ```
   python -m oradiotest run --suite eindcontrole --host oradio.local
   ```
   Dezelfde stappen als de Oradio3-eindcontrole, met een vaste check-ID per stap:
   - SSH-wachtwoord (leeg = SSH-sleutel), dan Enter als de Oradio klaarstaat.
   - Verbinding en identiteit: Oradio4? (`ID-01`), serienummer (`ID-03`), softwareversie (`SW-01`). Daarna knipperen de leds en antwoord je **j** als het de Oradio voor je is (`ID-02`); de Python-versie wordt vergeleken met `.python-version` (`SYS-02`).
   - Verse start (`FRS-01`), voeding, diensten, opslag, stick en logs (`PWR-01`, `SVC-01`, `STO-01`, `STK-01/02`, `LOG-01`).
   - Knoppen als één geheel: kort na elkaar Play, 1, 2, 3, Stop, en één vraag (`BTN-01`).
   - Volume, luidsprekers en fase, lichtsensor, webinterface, RMS (`VOL-01`, `SPK-01/02`, `LGT-01`, `WEB-01`, `RMS-03`).
   - Systeem en logs na de test (`SYS-01`, `LOG-02/03`).
   - Alleen als alles geslaagd is: de oplevering (klantwifi, RMS-instellingen, muziekoverzicht, testwifi; `HND-01` t/m `HND-05`).
   - Aan het eind je naam. Ctrl-C stopt altijd; daarna kies je of de verzamelde gegevens weg mogen.
7. **Functionele test:** `--suite functioneel`. Dezelfde stappen zonder oplevering, daarna de YAML-testcases uit `testcases/` stap voor stap (j = ja, n = nee met opmerking en issuenummer, s = n.v.t., q = stoppen).
8. De rapporten staan in `rapporten/`, als JSON, txt en Excel. Vanuit Windows open je die map met `explorer.exe rapporten` in het Ubuntu-venster.

**Nog te controleren op de echte Oradio4.** De stappen komen uit de Oradio3-eindcontrole en zijn nagelopen tegen de Oradio4-code, maar niet op een echte Oradio4 uitgeprobeerd:

- **Leds knipperen (`ID-02`)** met `pinctrl` op de led-pinnen uit `Main/gpio_service.py`; daarna worden ze teruggezet.
- **Logmeldingen** die de stappen zoeken: `STARTUP web service`, `Short press:ButtonPlay`, `State changed: … → StatePlay`, `Power supply: 12V`, `Serving Oradio4 page`, `WebService active/idle is acknowledged`. Ze staan zo in de Oradio4-code.
- **Stick (`STK-01`):** speellijsten staan net als bij de Oradio3 in `Speellijsten` op de stick (MPD `playlist_directory`); een lege speellijst heeft in de Oradio4 een dummy-regel, die wordt overgeslagen.
- **Verse start:** `oradio.service` heeft net als bij de Oradio3 een startlimiet van 2 per 15 minuten; de stap zet die teller eerst terug.
- **RMS automatisch** gebruikt het adres en de sleutel uit `~/Oradio4/constants.env` op de Oradio.

## Stap 5 – Rapporten vergelijken

Download het regressierapport (het artifact uit stap 2) naar `rapporten/`. Typ daarna:

```
python -m oradiotest compare "rapporten/*.json"
python -m oradiotest compare "rapporten/*.json" --format xlsx --uit vergelijking.xlsx
```

Je krijgt een rij per check en een kolom per run. Dezelfde ID's (`BTN-01`, `VOL-01`) staan in de regressie en in de eindcontrole naast elkaar.

## Stap 6 – Invoeren, als het team akkoord is

1. Haal de pull request uit draft (**Ready for review**) en merge hem. Vanaf dat moment draait de regressie bij elke pull request en bij elke push naar `main`; bij rood op `main` maakt de workflow een issue.
2. Maak de regressie verplicht: **Settings → Rules → Rulesets → New branch ruleset**:
   - Target: `main` (Include default branch)
   - **Require status checks to pass**: voeg `regressie` toe
   - **Require a pull request before merging**: aan

   Een pull request met rode regressie kan daarna niet meer gemerged worden. Deze ruleset geldt voor iedereen; zet hem pas aan als het team dat wil.

---

## Wat deze proef laat zien en wat nog niet

**Werkt:**
- De echte Oradio4-code draait met nep-hardware, zonder codewijziging:
  - GPIO-pinnen met knopdrukken;
  - I2C-registerkaarten, met foutinjectie;
  - een logboek van `aplay`, `amixer` en de andere commando's;
  - een testsonde op de berichtenbus;
  - de webinterface in een echte browser.
- Eén rapportformaat voor alle drie de suites (JSON, txt, Excel), met gemaskeerde geheimen.
- De controle "juiste Oradio" en SYS-02.
- Coverage per module.

**Nog niet:** dit zijn de ontbrekende bouwblokken uit het document.
- **Blok 1:** de hele Oradio als één geheel starten en stoppen. Daardoor kunnen tests als `STM-01` (stick weg tijdens een preset) en het `auto`-blok van `USB-03` nog niet. Die vragen een kleine wijziging in `oradio_control.py`.
- **Blok 2:** `i2c_service.find_i2c_buses()` wordt in de simulatie vervangen, omdat hij in `/dev` kijkt. Met één vaste plek voor hardwaretoegang is dat niet meer nodig.
- **Blok 6:** `BTN-02` (lang drukken) wacht 6 seconden echte tijd. Met bestuurbare tijd is dat direct klaar.
- **Singletons:** de services zijn singletons zonder reset. Daarom draait elk bestand in `module_test/` in een eigen proces, en delen de regressietests één set services.
