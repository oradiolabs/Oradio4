# Review Oradio4: opschoning van code en scripts

Dec 26, 2026 · bijgewerkt Dec 29, 2026 · @Onno

## Stand op 29 december 2026

De review is gedaan op commit `2bd13b7`. Sindsdien kan een Oradio4 als image worden gebouwd en met A/B-updates worden bijgewerkt (#46, pull request #47). Dat neemt een deel van de bevindingen over; de werkpakketten staan in `Documents/SWUpdate/SWUpdate voor Oradio4.md`. Aan `Main/`, `oradio_install.sh` en `requirements.txt` is niets veranderd, dus de bevindingen daarover gelden nog.

| Bevinding | Stand | Waar |
| --- | --- | --- |
| S1 · Pakketversies liggen niet vast | Deels: Oradio's met dezelfde image zijn gelijk, twee bouwen van dezelfde tag nog niet | #51 |
| S3, I2 · Ongebruikte pakketten, `uv` niet vastgezet | Open | #51 |
| Updates als heel image (issueteksten 9 en 11) | Gebouwd en getest op een 3A+; stroomuitval en Zero 2 W nog niet | #46, #48 t/m #50 |
| Alleen in het image wat op de Oradio draait (issuetekst 10) | Open | #14 |
| A4 · Logging naar het journal | Open; de datapartitie is er nu | #57 |
| S2, O2 · Watchdog | Open | issuetekst 3; hangt samen met #49 |
| I1, R2 · shellcheck op alle scripts | Open; na #44, want dan vervallen veel scripts | issuetekst 2 |
| I3 · Strenge modi | Vervalt grotendeels: `tools/install` en `cleanup_old_versions.sh` verdwijnen | #44 |
| A1, O4 · NetworkManager | Open | issuetekst 4 |
| A3, O3 · Externe commando’s | Open | issuetekst 5 |
| C2 · Testmenu’s | Open | issuetekst 6 |
| R1, S4 · Toestandsmachine | Open, ontwerp eerst | issuetekst 7 |
| C1, O5 · Herstellagen | Open, ontwerp eerst | issuetekst 8 |
| R3, A2 · Losse threads | Open, volgt uit R1 en C1 | nog geen issuetekst |
| C3, C4 · Commentaar, `utilities.py` | Doorlopend | bij elke wijziging |

## Samenvatting

De code is zorgvuldig: de meeste gelijktijdigheid is bewust afgeschermd, met locks, generatietellers en time-outs. Wat de stabiliteit het meest bedreigt, zit eromheen:

- **Pakketversies liggen niet vast.** Elke installatie en elke update via RMS haalt de nieuwste fastapi, uvicorn en python-mpd2 op. Een update werkt alleen de eigen pakketten bij: het basis-OS blijft dat van het image waarmee een Oradio begon. Met een A/B-image is dat opgelost per image, maar de bouw zelf haalt nog steeds de nieuwste versies op. Twee pakketten in `requirements.txt` worden zelfs nergens gebruikt.
- **Een vastgelopen proces wordt niet gezien.** systemd herstart Oradio alleen als het proces stopt, niet als het blijft hangen.
- **De scripts op de Oradio worden niet gelint.** CI draait shellcheck alleen op de scripts van de testbibliotheek. In de installatiescripts staan acht keer een echte race tussen `grep -q` en `pipefail`.
- **Met NetworkManager wordt op drie manieren gepraat:** via D-Bus, via het pip-pakket `nmcli` en via `sudo nmcli` in een shellregel.

De complexiteit zit vooral in de hoeveelheid: 54% van de regels in `Main/` is commentaar of docstring, en bijna 3.000 regels zijn testmenu’s in productiebestanden. Daarnaast zijn er vier lagen die zichzelf herstellen, elk met een eigen budget.

**Advies:** rond eerst de A/B-updates af: stroomuitval testen, goedkeuren en weigeren (#48 t/m #50), en de pakketversies vastzetten (#51). De watchdog (S2) kan daarnaast en maakt de goedkeuring van een update later scherper. Pak daarna NetworkManager aan. Bespreek de toestandsmachine en de herstellagen eerst als ontwerp, voordat iemand gaat bouwen.

## Omvang en aanpak

Bekeken is main op commit `2bd13b7`: alles wat op de Oradio draait. De testbibliotheek (`oradiotest/`, `tests/`) valt erbuiten.

| Deel | Bestanden | Regels |
| --- | --- | --- |
| `Main/` | 27 | 23.359 |
| `module_test/` | 8 | 2.172 |
| `webapp/` (JavaScript) | 1 | 1.320 |
| `oradio_install.sh` | 1 | 943 |
| `tools/` | 9 | 3.951 |
| `install_resources/` | 15 | 3.685 |

Zo’n 35.000 regels lees je niet in één keer regel voor regel. De review werkt daarom per thema: zoeken op patronen (threads, locks, timers, externe commando’s, polling, shell-regels, pakketten), de kernstukken lezen (de toestandsmachine, `ThreadTemplate`, `DeferredStarter`, de herstelketen, de webserver, de installatie), en meten:

- shellcheck op alle scripts;
- radon voor complexiteit;
- een telling van commentaar en code.

Versies van Debian-pakketten komen van de Debian security tracker. Een bevinding in dit document is bevestigd in de code. Wat nog op een echte Oradio gecontroleerd moet worden, staat er met zoveel woorden bij.

## Race-condities

In de Python-code vond ik geen onbewaakte gedeelde toestand: er zijn maar twee veranderlijke globals op moduleniveau, en beide zijn beschermd. De echte races zitten in de shellscripts.

De toestandsmachine werkt, maar blijft alleen goed zolang iedereen die eraan werkt een aantal regels kent die nergens worden afgedwongen. Een vergeten regel geeft een fout die alleen opduikt als de timing net zo uitvalt (R1).

### R1 · Toestandsmachine: een thread per overgang, twee locks en een generatieteller

Elke overgang start een nieuwe thread (`_spawn_state_worker`) die op `task_lock` wacht. Daarnaast is er `_lock`, een RLock voor de boekhouding. Wat daar kwetsbaar aan is:

| Wat | Waarom kwetsbaar |
| --- | --- |
| Afspraken in plaats van structuur | Drie regels moeten overal gevolgd worden: locks altijd in de volgorde `task_lock`, dan `_lock`; elke timer, retry en LED-actie krijgt de generatie mee en controleert `is_current()`; code in een handler gebruikt `_handler_generation`. Niets controleert dat. Een nieuwe timer zonder controle kan te laat toeslaan, bijvoorbeeld een retry van de bibliotheek die de muziek weer start na Stop |
| Een thread per overgang, op een lock die niet eerlijk is | `threading.Lock` geeft geen volgorde. De generatieteller laat daarom alle wachtende threads behalve de nieuwste niets doen. Bij snel drukken staat er een rij threads, en alleen de laatste doet iets |
| Wachten terwijl de lock vastzit | De controles in `transition()` vragen MPD om “volgend nummer” (tot 15 s per commando) of stoppen de webservice terwijl `_lock` vastzit. De command handler, de timers en USB-meldingen wachten al die tijd. Omdat een timer zelf `transition()` aanroept, moet `_lock` een RLock zijn |
| Een handler is niet te onderbreken | Een handler houdt `task_lock` seconden vast. Een Stop tijdens een trage Play wacht tot Play klaar is |
| Toestand op meerdere plekken | Naast `self.state`: de module-events `usb_present`, `usb_known`, `startup_idle_held` en `web_service_active`, plus `_web_preset_change` en `_delayed_timers` |
| Moeilijk te testen | Fouten hangen af van de timing tussen threads en timers |

**Beter:** één worker-thread is de enige eigenaar van de toestand. Knoppen, timers, USB, wifi en de webinterface leggen alleen een gebeurtenis in een wachtrij. Staan er meer verzoeken klaar, dan telt alleen het nieuwste. Wat dat oplevert:

- geen locks voor de toestand, dus geen lockvolgorde, RLock of `task_lock`;
- geen generatieteller: een verlopen timer herkent de worker aan een volgnummer dat hij zelf bijhoudt;
- knoppen en timers zijn meteen klaar; duurt een MPD-commando lang, dan wacht alleen de worker;
- testbaar: zet een reeks gebeurtenissen in de rij en controleer toestand, MPD en leds, zonder timing.

Let op twee dingen. `transition()` geeft nu terug of er een handler draait, en `play_web_preset_change()` gebruikt dat voor de aankondiging “nieuwe playlist”: die beslissing gaat naar de worker. En een lange handler moet tussendoor kunnen kijken of er iets nieuws in de rij staat.

Invoeren kan in stappen: eerst zet `transition()` alleen iets in de rij, met de handlers ongewijzigd in de worker; daarna verdwijnen de generatieteller en de locks. Zie issuetekst 7.

### R2 · `grep -q` met `pipefail` in de scripts

shellcheck meldt acht keer SC2337: `cmd | grep -q …` onder `set -o pipefail`. `grep -q` stopt bij de eerste treffer. Schrijft `cmd` daarna nog iets, dan krijgt het SIGPIPE en wordt de pipeline als geheel onwaar, ook als er wel een treffer was. Het gaat om:

- `install_resources/optimize_boot_time.sh` (met `errexit`), 7 keer, onder meer `systemctl list-unit-files … | grep -q .` en `dpkg-query … | grep -q '^install ok installed'`;
- `install_resources/oradio-crash.sh.template`, 1 keer (`find … | grep -q .`).

De kans is klein, want de uitvoer is meestal één regel. Maar gebeurt het, dan kiest het script stil de verkeerde tak. De oplossing is mechanisch: `grep -q … < <(cmd)` of `<<<"$(cmd)"`.

### R3 · Losse threads zonder eigenaar

Naast de 13 klassen op `ThreadTemplate` starten ongeveer 20 plekken een losse `Thread(...)`, en vijf plekken een `threading.Timer`. Voorbeelden: `library-retry-*` en `usb-library-init` in `oradio_control.py`, `wifi-connect` en `wifi-network-list` in `wifi_service.py`, en `RmsCommand` in `rms_service.py` (“no limit is placed on how many of these threads can exist”).

Elke plek is bewust gekozen en beschreven. Maar niemand houdt bij wat er loopt. Bij het stoppen of herstarten van een subsysteem lopen ze door, of ze worden halverwege afgebroken omdat ze daemon zijn. Zie ook A2.

## Overbodig complexe constructies

De grootste besparing zit niet in slimme code, maar in wat eromheen staat.

| Wat | Meting | Voorstel |
| --- | --- | --- |
| C1 · Vier herstellagen | `ThreadTemplate` herstart een worker (eigen budget); `incident_service` herstart subsystemen en `mpd`/NetworkManager (eigen budget); systemd herstart het proces (`Restart=on-failure`, 2 starts per 15 min); `oradio-crash.service` reboot daarna | Eén overzicht maken van wie wat herstelt. Dan kiezen: systemd voor crashes van processen en services, Python alleen voor wat systemd niet ziet (een subsysteem dat draait maar niet meer reageert) |
| C2 · Testmenu’s in productiebestanden | 2.921 regels onder `if __name__ == "__main__":` in `Main/`, ongeveer 12% van de bestanden. In `power_service.py` zijn dat er 876, met een complete klasse `PowerService` (PD-spanning onderhandelen) die alleen daar bestaat | Omzetten naar `module_test/`, zoals al gedaan bij vier modules. Code in `Main/` start de test als je het script los start. `Main/` bevat dan alleen wat de Oradio draait |
| C3 · Commentaar | 54% van de niet-lege regels in `Main/` is commentaar of docstring (10.688 tegen 9.164 regels code). 55 plekken vertellen geschiedenis (“used to”, “no longer”, “issue #582” uit Oradio3) | Het waarom houden, de geschiedenis weg. Een kortere tekst is sneller te reviewen |
| C4 · `utilities.py` als verzamelbak | 1.525 regels: `ThreadTemplate`, `DeferredStarter`, presets, USB-sync, serienummer, internetcheck, `input_prompt` | Splitsen per onderwerp, bijvoorbeeld `threads.py`, `presets.py` en `system.py` |

De functies met de hoogste complexiteit (radon) zijn de testmenu’s (`interactive_menu`, tot 35). Daarna volgen `MPDControl.play` (24) en `MPDService._execute` (21). C2 haalt dus meteen de grootste uitschieters weg.

## Onnodige architecturele verschillen

De basis is eenduidig: services zijn singletons, ze praten via pub/sub (`messaging.py`), en ze werken met `ThreadTemplate`. Op vier plekken doet de code hetzelfde op verschillende manieren.

### A1 · Drie manieren om met NetworkManager te praten

- **D-Bus** (`python3-dbus` met GLib) in `wifi_listener.py`: de events, de toestand, de netwerken.
- **Het pip-pakket `nmcli`** in `wifi_service.py` en `wifi_listener.py`: verbinden, profielen toevoegen, wijzigen en verwijderen, scannen. Dat pakket roept het commando `nmcli` aan en leest de tekst die het teruggeeft. Om de fouten te herkennen gebruikt `wifi_listener.py` zelfs de private module `nmcli._exception`. Het commentaar erbij waarschuwt al dat een nieuwe versie dat kan breken.
- **`sudo nmcli -s …` in een shellregel**, voor het wachtwoord (`get_wifi_password`, alleen in het testmenu).

**Voorstel:** alles via D-Bus, dat al in gebruik is: `AddConnection`, `ActivateConnection`, `RequestScan` en `GetSecrets`. Of via libnm (`gir1.2-nm-1.0`), naast het al geïnstalleerde `python3-gi`. Dan vervallen een pip-pakket, een private import en een sudo-regel, en is er één manier om fouten af te handelen.

### A2 · Threads op twee manieren

Dertien klassen gebruiken `ThreadTemplate`, met start, stop, crashdetectie en een herstartbudget. Ongeveer twintig plekken starten een losse `Thread`, en vijf een `threading.Timer` (zie R3).

**Voorstel:** één klein hulpmiddel voor losse klussen, een `ThreadPoolExecutor` of een eenvoudige wrapper die een naam geeft en de thread bijhoudt. Bij `stop()` weet een service dan wat er nog loopt.

### A3 · Externe commando’s als shellregel of als lijst

`run_shell_script()` voert een string uit met `shell=True` en logt elke regel op INFO. `subprocess.run([...])` doet het met een lijst. Beide worden door elkaar gebruikt: `amixer` en `iptables` als shellregel, `iw`, `systemctl` en `vcgencmd` als lijst.

In de productiecode staan nu alleen vaste waarden in de shellregels. Maar elke regel met een ingevulde naam is een plek waar een SSID of een lijstnaam met `"` of `$(…)` later fout gaat.

**Voorstel:** overal `subprocess.run([...])` met een time-out, en `run_shell_script` uitfaseren.

### A4 · Logging: eigen logbestanden naast een vluchtig journal

De Oradio heeft twee logsystemen naast elkaar. De Python-code schrijft via `SafeLogger` (een queue met listener-thread, een syslog-noodroute en `log_monitor` die de queue bewaakt) een gekleurd `oradio.log`. logrotate kapt de bestanden elk uur af bij 250 kB, met `copytruncate`. Daarnaast sturen 32 units hun uitvoer met `StandardOutput=append` naar eigen bestanden in `~/Oradio4/logging`, omdat het journal `Storage=volatile` is en bij elke herstart verdwijnt.

Het journal wordt intussen wel gebruikt: `usb_monitor` leest er de kernelmeldingen uit (`sudo journalctl -k -f`), en `rms_service` logt zelf hoe ver de klok verspringt als NTP hem zet, zodat regels van vóór NTP met `journalctl -o short-monotonic` te rijmen zijn.

|  | Eigen bestanden (nu) | Journal, persistent op de datapartitie |
| --- | --- | --- |
| Samenhang | Per bestand, elk met eigen tijden | Eén tijdlijn: Oradio, kernel, MPD, NetworkManager en alle units |
| Na een herstart of crash | De bestanden blijven; kernel- en systeemmeldingen zijn weg | Alles blijft (`journalctl -b -1`) |
| Tijd vóór NTP | Regels hebben een verkeerde tijd; `rms_service` logt de stap | Elke regel heeft ook een boot-ID en monotone tijd |
| Rotatie | logrotate elk uur; met `copytruncate` gaan regels tussen kopiëren en afkappen verloren | Ingebouwd met een vaste grootte, zonder verlies |
| Code | `SafeLogger` met bestands- en syslogroute, `ColorFormatter`, `log_monitor`, logrotate-config en -timer, 32 redirects | `JournalHandler` uit `python3-systemd` (O2); units loggen vanzelf |
| Lezen | `cat`, met ANSI-kleur in het bestand | `journalctl`, met kleur per prioriteit en filters op unit, tijd en prioriteit |
| Naar RMS | De bestanden meesturen | Bij verzenden een tekstexport: `journalctl --since … -o short-iso` |
| SD-slijtage | Elke regel een write; elk uur een kopie bij rotatie | Gebundeld (standaard elke 5 minuten, kritieke regels direct), maar meer metadata per regel |
| Testbibliotheek | Leest `oradio.log` over ssh (LOG-01 tot LOG-03, `log_contract.py`, `logs.py`) | Moet naar `journalctl`: de grootste kostenpost |

De keuze voor een vluchtig journal was een afweging tegen SD-slijtage. Of eigen bestanden daadwerkelijk minder schrijven is niet gemeten: elke regel wordt direct weggeschreven en logrotate kopieert elk uur.

**Voorstel:** het journal als enige opslag, persistent op de datapartitie (`/data`), met een vaste grootte (bijvoorbeeld `SystemMaxUse=20M`) en een ruimere rate limit voor `oradio.service`, zodat een DEBUG-golf niet wordt afgekapt. Python logt via `JournalHandler` met velden voor module en thread; de queue blijft, zodat een trage journald de code niet ophoudt. Weg kunnen de bestandsroute, de kleur in het bestand, de syslog-noodroute, logrotate en de 32 redirects. Bij A/B moet `/etc/machine-id` in beide kopieën gelijk zijn, anders schrijven ze naar verschillende journalmappen; een update neemt hem nu al mee.

**Opslag als schuivend venster.** Een persistent journal heeft een vaste maximale grootte op de kaart; journald verwijdert zelf de oudste bestanden. Een drop-in in `/etc/systemd/journald.conf.d/oradio.conf`:

```ini
[Journal]
Storage=persistent
SystemMaxUse=20M        # maximale totale grootte op de kaart
SystemMaxFileSize=2M    # grootte per journalbestand: de stapgrootte van het venster
SystemKeepFree=400M     # altijd vrij op de partitie, minstens één .swu plus marge
MaxRetentionSec=0       # geen tijdslimiet, alleen grootte (of bijv. 30day)
```

- Is het actieve bestand vol, dan begint journald een nieuw; gaat het totaal boven `SystemMaxUse` of de vrije ruimte onder `SystemKeepFree`, dan verdwijnen de oudste afgesloten bestanden. Het venster schuift zo in stappen van een bestand (hier ongeveer 10%).
- Zonder eigen waarden neemt journald tot 10% van de partitie; stel ze daarom altijd in.
- `SystemKeepFree` beschermt de ruimte voor de update-download op dezelfde datapartitie.
- Nu houdt logrotate per bestand de huidige versie plus één oude van 250 kB, samen ongeveer 4 à 5 MB over de negen logbestanden, elk met een eigen venster.
- **Te kiezen: gedeeld of apart budget.** Het journal heeft één budget voor alles, dus Oradio op DEBUG kan meldingen van MPD of de kernel eerder wegduwen. Apart: `LogNamespace=oradio` in `oradio.service`, met een eigen grens in `journald@oradio.conf`. Elke namespace heeft dan een eigen venster; lezen gaat met `journalctl --namespace=oradio`.
- Een regel in het journal kost meer ruimte dan in tekst. Meet een dag op DEBUG voordat de grens vastligt.

**Log levels.** Python blijft bepalen wat gelogd wordt (`set_level`), dus het schema in `log_service.py` blijft geldig. `JournalHandler` zet CRITICAL, ERROR, WARNING, INFO en DEBUG om naar de prioriteiten crit, err, warning, info en debug. TRACE heeft geen eigen prioriteit en wordt ook debug; een extra veld `ORADIO_LEVEL` houdt TRACE en DEBUG uit elkaar (`journalctl ORADIO_LEVEL=DEBUG`). Incidenten blijven via de incident-bus gaan.

**Lezen via ssh.**

- Het bericht houdt het huidige `LOG_BODY` (thread, bestand:regel, level, tekst): dezelfde regel als nu, zonder ANSI-codes. Bestand, regel en functie staan daarnaast als velden om op te filteren.
- `journalctl` kleurt per prioriteit (fouten rood, waarschuwingen geel, debug gedimd); alleen TRACE krijgt geen eigen kleur.
- Een klein script `oradio-log` op de Oradio roept `journalctl -u oradio --no-hostname -o short-iso-precise` aan, met tijden in milliseconden. Daarachter: `-f` (live), `-p warning`, `--since "10 min ago"`, `-b -1` (de vorige opstart).
- Met `-u oradio -u mpd -u NetworkManager -k` staan Oradio, MPD, wifi en kernel in één tijdlijn.
- Gebruiker `pi` komt in de groep `systemd-journal`, zodat lezen zonder `sudo` kan; ook `usb_monitor` heeft dan geen `sudo` meer nodig.

**Naar RMS.**

- Bij het versturen maakt de Oradio tekstexports met de huidige namen: `oradio.log` uit `-u oradio`, `mpd.log` uit `-u mpd`, `kernel.log` uit `-k`, elk sinds het vorige verzenden, zonder kleurcodes en gecomprimeerd. De RMS-server hoeft niet te veranderen.
- Nieuw: de vorige opstart gaat mee, dus na een crash met herstart is te zien wat er vlak ervoor gebeurde.
- Optioneel daarnaast `-o json`, zodat RMS kan zoeken op prioriteit, unit, bestand of boot-ID.
- Regels van vóór NTP houden in de export hun verkeerde kloktijd; met boot-ID en monotone tijd zijn ze wel te ordenen.

**Testbibliotheek.** Met het huidige `LOG_BODY` in het bericht en een export in `short-iso-precise` blijft het regelformaat vrijwel gelijk: `log_contract.py` leest dan vooral uit een andere bron.

Eerst meten: het schrijfvolume van beide modellen over een dag (`/sys/block/mmcblk0/stat`). Samen met O2 (#57).

**Let op bij A/B-images:**

- `/var/log/journal` moet op de lijst in `/etc/oradio-ab/keep`, anders verdwijnt het journal bij elke update.
- `optimize_boot_time.sh` maskeert `systemd-journal-flush.service`. Zonder die service blijft het journal in het geheugen, ook met `Storage=persistent`. Hij moet weer aan en pas starten nadat `ab-disk` de map heeft gekoppeld.
- Een `.swu` is nu ongeveer 335 MB. `SystemKeepFree=400M` past daar krap bij; `/data` heeft op de standaardkaart 19 GB, dus er is ruimte voor een hogere grens.

## Stabiliteit

De twee grootste risico’s zitten in wat er bij een update binnenkomt, en in een proces dat blijft hangen.

### S1 · Pakketversies liggen niet vast

**Stand:** met een A/B-image zijn alle Oradio’s op dat image gelijk, en de bronimage ligt vast met een SHA256. De bouw draait wel hetzelfde `oradio_install.sh`, dus wat hieronder staat geldt nu voor elke bouw in plaats van voor elke Oradio. Verder in #51.

`requirements.txt` noemt zes pakketten zonder versie, en `oradio_install.sh` draait `uv pip install --upgrade` op die lijst. Elke verse installatie en elke update via RMS haalt dus de nieuwste fastapi, uvicorn, python-mpd2 en nmcli op die er die dag zijn.

Twee Oradio’s met dezelfde release-tag kunnen zo verschillende code draaien. En de regressietest in CI bewijst niets over de versie die een Oradio later krijgt. Voor de apt-pakketten geldt hetzelfde: het commentaar in `oradio_install.sh` zegt dat “pkg-helper.sh upgrades mpd whenever a newer candidate exists”.

**Aanpak:** pip met een volledig lock-bestand. `uv pip compile` (of `uv lock`) legt de versie van elk pakket vast, ook die van de onderliggende pakketten zoals starlette, pydantic en anyio, met hashes. CI, de ontwikkel-pc’s en de Oradio installeren uit hetzelfde bestand, dus de regressietest test precies wat er op de Oradio komt. Een nieuwe versie komt alleen via een pull request binnen, en Dependabot of Renovate kan die pull requests zelf openen. Voor apt hetzelfde: een versiebestand per release, het verschil tussen een vast Raspberry Pi OS-image en de gebouwde Oradio. Een release is dan één image dat reproduceerbaar gebouwd wordt; met updates via SWUpdate krijgt elke Oradio dat hele image, ook na jaren updaten. De acceptatietest controleert de versies (SYS-03). Een OS-upgrade is een aparte release.

**Wat naar het lock-bestand gaat en wat bij apt blijft.** Drie apt-pakketten komen in CI nu uit pip (`requirements-test.txt`), zonder versie. Daar test CI dus ook andere versies dan de Oradio draait.

| Pakket | Nu op de Oradio | Nu in CI | Voorstel |
| --- | --- | --- | --- |
| fastapi, uvicorn, python-mpd2, nmcli | pip, nieuwste | pip, nieuwste | lock-bestand (nmcli vervalt met A1) |
| jinja2, requests, watchdog | apt (`python3-*`) | pip, nieuwste | lock-bestand: gewoon Python, dan dezelfde versie in CI en op de Oradio |
| `python3-socks` | apt | — | weg: nergens geïmporteerd, meegekomen uit Oradio3 |
| `python3-gi`, `python3-dbus`, `python3-rpi-lgpio` | apt | — | apt: gebonden aan systeembibliotheken (GLib, D-Bus) of aan de hardware |
| `python3-dev` | apt | — | apt: headers om te compileren, geen pakket dat de Oradio gebruikt |

De vuistregel: wat alleen Python is en door de Oradio gebruikt wordt, komt uit het lock-bestand. Wat aan het systeem of de hardware vastzit, komt uit apt.

### S2 · Een vastgelopen proces wordt niet gezien

`oradio.service` heeft `Type=simple` en `Restart=on-failure`, zonder `WatchdogSec`. systemd grijpt dus alleen in als het proces stopt. Een deadlock in de toestandsmachine, een command handler die blijft wachten, of een vastgelopen GLib-loop laat de Oradio stil en zonder knoppen achter, tot iemand de stekker eruit trekt. De interne monitors (`log_monitor`, de gezondheidscontrole van USB) zien zoiets niet.

**Voorstel:** `Type=notify` met `WatchdogSec=` in de unit. De command handler, of een heartbeat die door de toestandsmachine loopt, roept periodiek `sd_notify("WATCHDOG=1")` aan (`python3-systemd`, zie O2). Blijft dat uit, dan herstart systemd, en na twee keer neemt de bestaande crash handler het over.

### S3 · Ongebruikte pakketten

- `concurrent-log-handler` wordt nergens geïmporteerd, ook niet in de tests.
- `python-multipart` heeft FastAPI alleen nodig voor `Form(...)` en `UploadFile`, en geen van beide wordt gebruikt: alles gaat als JSON naar `/execute`.

Allebei uit `requirements.txt` halen. Dat zijn twee pakketten minder die bij elke bouw kunnen veranderen. `tools/build-image/install-oradio.sh` importeert ze in zijn controle, net als `socks`; pas die regel tegelijk aan. `python3-socks` staat ook op de lijst van onmisbare pakketten in `slim-image.sh`. Hoort bij #51.

### S4 · Wachten zonder grens onder een lock

De controles in `transition()` doen MPD-commando’s met een time-out van 15 s terwijl `_lock` vastzit (R1). Valt MPD weg, dan reageren de knoppen tot ongeveer 15 s per commando niet. Met één worker (R1) of een kortere time-out voor deze ene vraag is dat op te lossen.

## Wat Raspberry Pi OS kan doen

Op vier plekken (O2 tot en met O5) doet de Python-code zelf wat het besturingssysteem al levert. O1 vergelijkt de pip-pakketten met wat Debian levert.

### O1 · Python-pakketten uit Debian

| pip-pakket | Debian-pakket | Versie in trixie |
| --- | --- | --- |
| `fastapi` | `python3-fastapi` | [0.115.11](https://security-tracker.debian.org/tracker/source-package/fastapi) |
| `python-mpd2` | `python3-mpd` | [3.1.1](https://security-tracker.debian.org/tracker/source-package/python-mpd) |
| `uvicorn` | `python3-uvicorn` | niet kunnen controleren: de pagina van de tracker gaf een fout |
| `nmcli` | geen | vervalt met A1 |
| `concurrent-log-handler`, `python-multipart` | — | vervallen met S3 |

Debian houdt de versie per release vast en levert beveiligingsupdates. Voor de pakketten in `requirements.txt` past dat minder goed dan pip met een lock-bestand (S1):

- CI draait op Ubuntu en test met Debian-pakketten andere versies dan de Oradio draait, tenzij CI in een trixie-container gaat;
- de ontwikkel-pc’s (Windows, Mac) kunnen de Debian-versies niet gebruiken;
- een nieuwe versie of fix komt pas bij de volgende Debian-release, en bij die overstap springen alle versies tegelijk.

De beveiligingsupdates die Debian zou leveren, vangt Dependabot of Renovate op met een pull request op het lock-bestand.

### O2 · `python3-systemd` voor de journal en de watchdog

`usb_monitor.py` start `sudo -n journalctl -k -f -o json` als subproces en leest dat elke seconde uit. `python3-systemd` ([235 in trixie](https://security-tracker.debian.org/tracker/source-package/python-systemd)) heeft `systemd.journal.Reader` met een filter op kernelberichten en een `wait()`, zonder subproces en zonder sudo, als de gebruiker in de groep `systemd-journal` zit. Hetzelfde pakket levert `systemd.daemon.notify()` voor de watchdog van S2.

### O3 · Bestanden lezen in plaats van commando’s starten

| Nu | Kan ook |
| --- | --- |
| `subprocess.run(["cat", "/proc/cpuinfo"])` in `rms_service.py` | het bestand gewoon openen, of `/proc/device-tree/model` voor het model |
| `vcgencmd measure_temp` | `/sys/class/thermal/thermal_zone0/temp` (millidegrees) |
| `vcgencmd otp_dump` via een shellregel, voor het serienummer | `/proc/device-tree/serial-number` |
| `vcgencmd get_throttled`, periodiek | `/sys/devices/platform/soc/soc:firmware/get_throttled`; eerst op een Oradio controleren, er zijn meldingen dat dit bestand op sommige firmware 0 geeft |

Elk daarvan scheelt een proces per meting en een afhankelijkheid van `vcgencmd`.

### O4 · Internetcheck van NetworkManager

`has_internet()` zoekt een hostnaam op in een eigen thread, omdat `getaddrinfo` geen time-out kent. NetworkManager kan zelf de verbinding controleren, met de eigenschap `Connectivity` op D-Bus, of `nmcli networking connectivity`. Daarvoor moet de connectiviteitscontrole wel aanstaan in de configuratie van NetworkManager. Past bij A1.

### O5 · Services herstarten via systemd

`incident_service` herstart `mpd.service` en `NetworkManager.service` met een eigen budget. Voor een gecrashte service kan een drop-in met `Restart=on-failure` en `StartLimitBurst` dat doen. Python houdt dan alleen het geval dat systemd niet ziet: de service draait, maar antwoordt niet. Hoort bij C1.

## Installatie en scripts

De scripts zijn grondig en goed beschreven, maar CI kijkt er niet naar. Bij de installatie komt bovendien code binnen die niet vastligt.

### I1 · shellcheck draait niet op de scripts van de Oradio

De workflow `check-lint-and-deprecated.yml` draait shellcheck alleen op `oradiotest/real_oradio/on_oradio/*.sh`. `oradio_install.sh`, `tools/` en `install_resources/` worden niet gecontroleerd. Een run op alle scripts geeft:

| Script | Warnings | Wat |
| --- | --- | --- |
| `install_resources/optimize_boot_time.sh` | 7 | de race tussen `grep -q` en `pipefail` (R2) |
| `tools/check_lint_and_deprecated.sh` | 4 | onder meer ongebruikte variabelen |
| `oradio_install.sh` | 3 | twee keer `$BASH_SOURCE` zonder index (SC2128); `source` van een variabel pad |
| `tools/check_usb_autosuspend.sh` | 2 | `RED`, `YELLOW` ongebruikt |
| `install_resources/oradio-crash.sh.template` | 1 | race (R2) |
| `tools/tts_*.sh` | 1 per script | — |

**Voorstel:** de warnings oplossen of bewust onderdrukken met een `# shellcheck disable=` met reden, en daarna alle scripts opnemen in `lint-deprecated`. De templates kunnen mee: hun placeholders zijn gewone woorden.

**Sinds de review:** de nieuwe scripts in `tools/build-image/` geven geen warnings met shellcheck 0.9, maar CI controleert ze ook niet. Die versie kent SC2337 nog niet. Met de hand gezocht staat hetzelfde patroon (R2) op twee plekken: in `slim-image.sh`, bij de controle op onmisbare pakketten, en in `pi/ab-disk`, bij de vraag of partitie 7 al bestaat. In beide gevallen is de uitvoer zo klein dat het in de praktijk niet misgaat; neem ze mee in dezelfde wijziging.

### I2 · `uv` komt van een niet-vastgezet script

`oradio_install.sh` haalt `uv` binnen met `curl -LsSf https://astral.sh/uv/install.sh | sudo … sh`. Het commentaar erbij zegt het al: “this pipes a remote, unpinned script into `sh`”. Dat script draait als root op elke Oradio waar `uv` nog ontbreekt, en bij elke imagebouw. Hoort bij #51.

**Voorstel:** installeer een vaste versie van `uv` (de URL met versienummer, zoals het commentaar voorstelt) of gebruik `pip` uit de venv met `--require-hashes` op het lock-bestand van S1. Dan draait er geen ongepind script meer als root.

### I3 · Verschillende strenge modi

| Script | Modus |
| --- | --- |
| `oradio_install.sh` | `set -uo pipefail`, bewust zonder `-e` |
| `tools/install` | alleen `pipefail` |
| `install_resources/optimize_boot_time.sh` | `errexit nounset pipefail` |
| `install_resources/cleanup_old_versions.sh.template` | `nounset pipefail` |
| `tools/*.sh` | `-euo pipefail` |

Voor elk is een reden te geven. Maar `tools/install` draait als eerste op een verse kaart, en juist daar staat `-u` niet aan: een typfout in een variabelenaam valt dan niet op. Leg een vuistregel vast (`-uo pipefail` minimaal). `tools/install` en `cleanup_old_versions.sh` verdwijnen met #44; daar is aanpassen niet meer de moeite.

### Geen bevindingen

De udev-regel plus de template-unit `usb-drive@.service` is de gebruikelijke manier om een stick te mounten. De keuzes daarin, zoals geen fsck en alleen-lezen na een fout, zijn bewust gemaakt en beschreven.

## Prioriteit en volgorde

Er is nog geen Oradio4 in het veld en nog geen release. Na de eerste uitlevering ligt de indeling van de kaart vast, dus wat de image en het updatepad raakt gaat voor. Die volgorde staat in `Documents/SWUpdate/SWUpdate voor Oradio4.md`. De punten hieronder staan daar los van en kunnen ernaast.

| Volgorde | Bevinding | Inspanning | Raakt ook |
| --- | --- | --- | --- |
| 1 | S2 + O2 · systemd-watchdog met `python3-systemd` | middel | `oradio.service.template`; geeft #49 een beter signaal dat een nieuwe versie gezond draait |
| 2 | A1 + O4 · NetworkManager alleen via D-Bus | middel tot groot | `wifi_service.py`, `wifi_listener.py` |
| 2 | A3 + O3 · geen `shell=True` meer; sysfs in plaats van `vcgencmd` | klein per plek | verspreid over `Main/` |
| 2 | C2 · testmenu’s uit `Main/` | middel, mechanisch | vóór #14, dat `module_test/` uit het image haalt, en vóór #43 (kop van elk bestand) |
| 3 | R1 + S4 · toestandsmachine met één worker | groot, ontwerp eerst | `oradio_control.py` |
| 3 | C1 + O5 · één beeld van de herstellagen | ontwerp eerst | `incident_service.py`, units |
| 3 | A2 · losse threads onder één hulpmiddel | middel | volgt uit R1 en C1 |
| na #44 | I1 + R2 · shellcheck op alle scripts, warnings weg | klein | op de scripts die overblijven |
| — | C3, C4 · commentaar inkorten, `utilities.py` splitsen | doorlopend | bij elke wijziging aan zo’n bestand |

**Samen met de open issues:**

- \#4 is gesloten: de installatieblokkade verdwijnt met `tools/install` (#44).
- \#43 (kop van elk bestand) blijft als laatste, na #44 en C2: dan is er minder over om een kop op te zetten.
- \#45 (dubbel uitvoeren na een time-out) staat los hiervan en kan elk moment.
- \#12 (logcontract) en #57 (journal) raken allebei hoe `oradiotest` het log leest. Doe ze niet tegelijk.

## Issueteksten

Hieronder zeven issues die nog aangemaakt moeten worden: vijf met het sjabloon Change en twee (7 en 8) als ontwerpvraag. De nummers zijn die van de eerste versie van deze review. Vier teksten zijn vervallen, omdat er nu een issue voor is:

| Tekst | Nu |
| --- | --- |
| 1 · Versies vastleggen | #51; de uitwerking staat hieronder als aanvulling |
| 9 · Experiment SWUpdate | Gedaan; vervolg in #48 en #3 |
| 10 · Alleen wat op de Oradio draait | #14; de uitwerking staat hieronder als aanvulling |
| 11 · Release als image met A/B-updates | #46, #49, #50, #54 en #44 |

### 2 · shellcheck op alle scripts (I1, R2) — Task, na #44

**Title:** `Run shellcheck on every script that runs on the Oradio`

```markdown
**Problem**
lint-deprecated runs shellcheck only on oradiotest/real_oradio/on_oradio/*.sh, so oradio_install.sh, tools/ and install_resources/ are never checked; on 26 December 2026 they held 19 warnings, 8 of them a real race (SC2337: `cmd | grep -q` under pipefail can report false when there is a match).

**Not in this change**
No change to what the scripts do.

**Origin**
Code review of 26 December 2026 (I1, R2).

**Notes**
- SC2337: optimize_boot_time.sh (7x), oradio-crash.sh.template (1x); use `grep -q ... < <(cmd)` or `<<<"$(cmd)"`.
- SC2128 in oradio_install.sh: `$BASH_SOURCE` without index (2x).
- Unused variables in tools/check_usb_autosuspend.sh and tools/check_lint_and_deprecated.sh.
- The same pattern in tools/build-image/slim-image.sh and tools/build-image/pi/ab-disk; shellcheck 0.9 does not report it, so use a version that knows SC2337.
- Then add all .sh files, tools/ scripts (with tools/build-image/ and pi/) and install_resources/*.template to the shellcheck step; a warning kept on purpose gets `# shellcheck disable=SCxxxx` with a reason.
- After #44: tools/install, cleanup_old_versions.sh and rc.local go, so they need no fixes.
```

### 3 · systemd-watchdog (S2, O2) — Task, volgorde 1

**Title:** `Let systemd restart an Oradio process that hangs`

```markdown
**Problem**
oradio.service restarts only when the process exits; a deadlock or a stuck command handler leaves the Oradio silent with dead buttons until the power is pulled.

**Not in this change**
No change to the crash handler or to the in-process recovery (see the issue on recovery layers).

**Origin**
Code review of 26 December 2026 (S2, O2).

**Notes**
- `Type=notify`, `WatchdogSec=` (e.g. 30 s) in oradio.service.template; READY=1 once start-up is done.
- WATCHDOG=1 from a heartbeat that passes through the command handler and the state machine, so a hang there stops it; `systemd.daemon.notify()` from `python3-systemd` (235 in trixie).
- Same package: usb_monitor.py can read the kernel log with `systemd.journal.Reader` instead of `sudo journalctl -k -f` as a subprocess.
- python3-systemd has to go into LINUX_PACKAGES in oradio_install.sh and on the KEEP list in tools/build-image/slim-image.sh.
- With an A/B image, the same READY=1 and heartbeat can tell ab-update that the new version runs healthy (#49). A restart by the watchdog during a trial changes the PID, which the current check already counts as not stable.
- Not the same as the hardware watchdog in #49, which catches a system that hangs.

**Done when**
- [ ] A test that blocks the command handler on purpose makes systemd restart the service within WatchdogSec.
- [ ] The functional test passes, and an update on an A/B image is still approved.
```

### 4 · NetworkManager alleen via D-Bus (A1, O4) — Task, volgorde 2

**Title:** `Talk to NetworkManager in one way: D-Bus`

```markdown
**Problem**
The WiFi code uses three interfaces to NetworkManager: D-Bus (wifi_listener.py), the pip package nmcli (which runs the nmcli command and parses its text, and whose private module nmcli._exception we import), and `sudo nmcli` in a shell line; three error paths and one extra pip dependency.

**Not in this change**
No change to WiFi behaviour, the access point or the web interface.

**Origin**
Code review of 26 December 2026 (A1, O4).

**Notes**
- Replace nmcli.connection.up/down/add/modify/delete and device.wifi_rescan with D-Bus calls (AddConnection, ActivateConnection, Update, Delete, RequestScan), or libnm via gir1.2-nm-1.0.
- get_wifi_password: GetSecrets over D-Bus instead of `sudo nmcli -s`.
- has_internet(): consider NetworkManager's Connectivity property (needs the connectivity check configured).
- Then remove nmcli from requirements.txt.
```

### 5 · Geen shellregels, bestanden lezen in plaats van commando’s (A3, O3) — Task, volgorde 2

**Title:** `Run external commands as argument lists, and read sysfs instead of vcgencmd`

```markdown
**Problem**
run_shell_script() runs strings with shell=True next to subprocess.run([...]) elsewhere, and several readings start a process each time (cat /proc/cpuinfo, vcgencmd measure_temp, otp_dump, get_throttled) where a file can be read.

**Not in this change**
No change to what is measured or when.

**Origin**
Code review of 26 December 2026 (A3, O3).

**Notes**
- Every caller of run_shell_script() to subprocess.run([...], timeout=...); then remove run_shell_script.
- Model: /proc/device-tree/model; temperature: /sys/class/thermal/thermal_zone0/temp; serial: /proc/device-tree/serial-number.
- get_throttled: /sys/devices/platform/soc/soc:firmware/get_throttled, after checking on a real Oradio4 that it gives the same value as vcgencmd.
```

### 6 · Testmenu’s uit `Main/` (C2) — Task, volgorde 2

**Title:** `Move the stand-alone test menus out of Main/`

```markdown
**Problem**
2,921 lines in Main/ are stand-alone test menus under `if __name__ == "__main__":`, about 12% of the files, including a complete PowerService class (876 lines in power_service.py) that exists only there; four modules already moved theirs to module_test/, 22 have not.

**Not in this change**
No change to the modules themselves or to what the menus can do; `python3 <module>.py` keeps starting the test.

**Origin**
Code review of 26 December 2026 (C2).

**Decision**
The test code moves to module_test/<module>_test.py, on module_test_harness.py, like led_control, gpio_service, touch_buttons and oradio_control. Started stand-alone, the script in Main/ runs its module test.

**Notes**
- The stub in Main/, the same in every file:

      if __name__ == "__main__":
          # Stand-alone: start this module's test in module_test/ instead
          import os
          import sys
          from pathlib import Path
          test = Path(__file__).resolve().parents[1] / "module_test" / f"{Path(__file__).stem}_test.py"
          if not test.exists():
              sys.exit(f"{test.name} is not installed (module_test/ is not in the release image)")
          os.execv(sys.executable, [sys.executable, str(test), *sys.argv[1:]])

- os.execv, not an import: running led_control.py loads it as __main__, and a test that imports led_control would load a second copy (module-level code twice, two singletons).
- Update the stubs of the four modules already moved the same way (they now only print where the test is); oradio_control.py keeps its main().
- A menu that calls private names (_x) of its module: use the public interface, or add a small public function.
- Drop a menu the regression or functional suite already covers instead of moving it; keep hardware diagnostics (PD voltage, GPIO, LEDs).
- Needs Main/ on the import path: today PYTHONPATH in ~/.bashrc, later perhaps an oradio.pth file in the venv (see #51).
- module_test/ will not be in the image (#14); testing on such an Oradio needs the script of #55 to copy it.
- Before #14 and #43, so the new header is not added to code that moves anyway.

**Done when**
- [ ] No Main/*.py has test code under `if __name__ == "__main__":` other than the stub (oradio_control.py: main()).
- [ ] `python3 Main/<module>.py` starts module_test/<module>_test.py for every module that has one.
```

### 7 · Toestandsmachine met één worker (R1, S4) — ontwerpvraag, volgorde 3

**Title:** `Design: run the state machine on one worker thread`

```markdown
**Problem**
Every transition spawns a thread that waits for task_lock, which is not FIFO, so a generation counter has to skip overtaken handlers; with a second lock and a fixed lock order, and guards that call MPD (15 s timeout) while _lock is held, it works but is hard to change safely.

**Not in this change**
This issue is the design only; building follows in its own Change issue.

**Origin**
Code review of 26 December 2026 (R1, S4).

**Notes**
- Proposal: one worker thread with a queue where the newest request wins; timers and buttons only put requests.
- What it removes: _generation, _handler_generation, the lock order rule, waiting on MPD under _lock.
- To answer first: which guards must stay synchronous for the caller (transition() returns whether a handler runs), and how play_web_preset_change() keeps its announcement.
```

### 8 · Herstellagen (C1, O5) — ontwerpvraag, volgorde 3

**Title:** `Design: one picture of who recovers what`

```markdown
**Problem**
Four layers recover from faults, each with its own budget: ThreadTemplate restarts workers, incident_service restarts subsystems and mpd/NetworkManager, systemd restarts the process, oradio-crash.service reboots; nobody can say from one place what happens after a given fault.

**Not in this change**
This issue is the design only.

**Origin**
Code review of 26 December 2026 (C1, O5).

**Notes**
- A table: fault -> who notices -> who acts -> budget -> what the listener hears.
- Proposal: systemd for processes and services that crash (drop-ins with Restart=on-failure for mpd and NetworkManager); Python only for what systemd cannot see (running but not answering).
- Relates to the issue on the systemd watchdog (S2) and to #49: after a crash or a restart by one of these layers, an update that is not approved yet falls back to the old version.
```

### Aanvulling voor #51 (S1, S3, I2)

Uitwerking uit de eerste versie van deze review, bijgewerkt. Te plaatsen als reactie bij #51.

```markdown
Details from the code review (S1, S3, I2):

**pip**
- A full lock file with hashes, the dependencies of the dependencies too (`uv pip compile`, or `uv lock` with a `[project]` block). CI, development PCs and the image build install from the same file, without `--upgrade`.
- Pure-Python packages the Oradio uses come from the lock file, so jinja2, requests and watchdog move there from apt; CI already installs them with pip, without a version. What is bound to system libraries or hardware stays apt: python3-gi, python3-dbus, python3-rpi-lgpio.
- Also remove python3-socks: nothing imports it. It is in the import check in tools/build-image/install-oradio.sh and on the KEEP list in slim-image.sh.
- Dependabot or Renovate for the lock file, so new versions and security fixes arrive as pull requests that the regression test judges.
- uv: a fixed version (the installer URL with a version number) instead of the unpinned script that runs as root.

**apt**
- A versions file made by a script: `dpkg-query -W` on the base image and on the built image that passed the functional test. Everything added, changed or removed goes in, the dependencies too; pinning only the named packages lets apt pick newer dependencies.
- Debian keeps only current versions in its archive. A later build of the same tag takes them from snapshot.debian.org. Check whether archive.raspberrypi.com keeps old versions; else keep those .deb files with the release.

**To decide: one import path for Main/**
Today a PYTHONPATH line in ~/.bashrc, exports in CI and sys.path.insert in two unit tests. An `oradio.pth` file in the venv's site-packages, written by oradio_install.sh and by CI, replaces all three without a change in Main/. Do it here, because it touches the same files, or make a separate issue.

**Check**
The acceptance test compares the packages on the Oradio with the lock file and the versions file; see #53.
```

### Aanvulling voor #14

Uitwerking uit de eerste versie van deze review, bijgewerkt. Te plaatsen als reactie bij #14.

```markdown
Details from the code review:

- One file with two lists: what goes into the image, and what stays out. CI fails on a path that is on neither, so a new file or folder forces a choice and the list cannot fall behind.
- In: Main/, webapp/, system_sounds/, constants.env, LICENSE.
- Out: oradiotest/, tests/, module_test/, Documents/, .github/, reports/; everything in tools/; oradio_install.sh, install_resources/, requirements*.txt, the lint settings, .git.
- To decide: tools/USB_sync.sh. RMS starts it on the Oradio, and it installs rclone and other packages. Either it stays, with its packages in the image, or it becomes a tool for development Oradios only (#1, #2).
- The test library needs no files on the Oradio: its scripts are sent over SSH, and it reads only Main/, constants.env and logging/.
- The version file is written before .git is removed, so it needs no change.
- Move the test menus out of Main/ first (C2 of the review), or decide what `python3 <module>.py` does on an Oradio without module_test/.
```

## Bronnen

- [Debian security tracker: fastapi](https://security-tracker.debian.org/tracker/source-package/fastapi)
- [Debian security tracker: python-mpd](https://security-tracker.debian.org/tracker/source-package/python-mpd)
- [Debian security tracker: python-systemd](https://security-tracker.debian.org/tracker/source-package/python-systemd)
- [OSMC-forum over `get_throttled` in sysfs](https://discourse.osmc.tv/t/sys-devices-platform-soc-soc-firmware-get-throttled-not-working/86639)
- [Debian: tussenreleases van Debian 13 (13.8)](https://www.debian.org/News/2026/20261121)
- [snapshot.debian.org: oude versies van Debian-pakketten](https://snapshot.debian.org)
- `Documents/SWUpdate/SWUpdate voor Oradio4.md`: stand, keuzes en werkpakketten van de A/B-updates
