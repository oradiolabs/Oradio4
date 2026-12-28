# Oradio4 · Touch & Connect

**26 december 2026 · E01 getest op de Pi. De NDEF-URL opent op Android en iPhone XR.** E00 PASS volgens de proef van Olaf met het officiële NXP-board en de ongewijzigde Multiple Playlists-software. E02 PASS voor één verbinding met Galaxy A54 5G via Android WSC en een reeds actief OradioAP. E03 PASS voor één Android Touch & Connect-proef op de Pi. E04 is opt-in. De eerste Android-ketentest en terugkeer naar kaartbediening zijn op de Pi geslaagd. De iPhone startte het AP met Wallet gesloten. De afzonderlijke iPhone-QR-proef en de volledige NFC-plus-QR-proef zijn geslaagd. De E05-acceptatie blijft OPEN.

Het doel is één aanraking en maximaal één bevestiging voor lokaal verbinden met OradioAP en de bestaande captive portal, zonder app, internet, vooraf ingestelde telefoon of ongewenste Wallet. Android mag eerst. Behoud muziek, long-press, AP-timeout en configuratiekaart met QR als terugval. E01 biedt alleen een test-URI aan. Geen wijziging aan productie, wifi, portal of kaartgegevens.

## Hardware en uitgangspunt

Pi 3A+, NXP PN7160 I²C Application Test Board SCH-47941 REV A2 / 700-47941 REV A. Bestaande bedrading volgens de proefopstelling, fysiek niet opnieuw gecontroleerd.

| Signaal | Kleur | Connector | Pi |
|---|---|---|---|
| DWL_REQ | rood | J3-5 | |
| SDA | zwart | J2-1 | GPIO12 |
| SCL | geel | J2-2 | GPIO13 |
| IRQ | groen | J3-3 | GPIO27 |
| VEN | blauw | J3-4 | GPIO17 |
| VDD | wit | J1-1 | |
| GND | oranje | J3-2 | |
| VBAT | paars | J1-2 | |

`install_resources/config.txt:14` configureert software-I²C 8 (delay 5 µs). `Main/pn7160_reader.py:339` bevestigt bus 8, adres 0x28, gpiochip0, VEN en IRQ. Bus 1 blijft buiten deze proef. De PMU-controle (365) vergelijkt met Elechouse 5 V en schrijft niets. Een afwijking op NXP vraagt beoordeling, geen automatische correctie.

## Codekaart op 799f8cc

| Bestand en regels | Verantwoordelijkheid |
|---|---|
| Main/pn7160_reader.py:12–19,125–238 | NCI 2.0-frames, _NCITransport, exclusieve gpiod-lijnen, smbus2, IRQ, pakketlengte, credits en responses |
| Main/pn7160_reader.py:239–288,350–383 | reset_init pulst VEN, CORE_RESET met behoud van configuratie, CORE_INIT en NXP proprietary activation. De driver controleert CORE_RESET_NTF zonder versiedecodering. discover start uitsluitend Poll A. |
| Main/pn7160_reader.py:50,289,385–488 | parse_activation accepteert Type 2 Frame, poll doet presence READ, _recover herstart discovery of VEN, read_ndef leest TLV. Een UID alleen bewijst geen NTAG213-model. |
| Main/nfc_service.py:65,184–229,321–344 | NFCService.run vergrendelt ~/.oradio_nfc_service.lock. _poll verwerkt presentatie en verwijdering (0,6 s). SIGTERM stopt de service. |
| Main/nfc_bridge.py:18–26,57–99,106–142 | NFCBridge start nfc_service.py --identify-only en stuurt CARD door. Herstart na 2/5/10 s, uitzondering bij eerste exit 3. Alleen het kind beëindigen geeft geen vrije testperiode. |
| Main/oradio_control.py:453,759,930,1015,1840–1846,1940–1947 | StateMachine, play_music_card, transition en run_state_method. USB-mount en MPD-bibliotheek bepalen of de bridge leest en CARD geldig is. Main/music_card_control.py:6 handle_card_event gebruikt de actuele bronconfiguratie (Main/music_card_config.py:67–102). |
| Main/oradio_control.py:543,1781–1787,1828 | _on_play_long_pressed roept start_webservice aan. |
| Main/constants.py:126, Main/web_service.py:766–833,937–991 | OradioAP, WebService.start/_start_locked, wifi_connect en teardown. Main/wifi_service.py:577,642,729 beheert NetworkManager en await_access_point. Main/web_server.py:655 beschrijft de portal-timeouts. |
| tools/install:85–87,679–701,815–865 | Clone van gekozen remote branch, vervanging van ~/Oradio4 en aanroep van oradio_install.sh. Lokale commits zijn vóór push onzichtbaar. |
| oradio_install.sh:915–922, install_resources/95-nfc-demo.conf:1–2, oradio.service.template:40–41,91,115–136 in dezelfde map | ~/.venv/bin/python3 met gpiod v2 en smbus2, ORADIO_NFC_ENABLED=1, servicegebruiker, twee starts per 900 s en Restart=on-failure. |
| module_test/test_pn7160_reader.py, test_pn7160_nfc_service.py, test_nfc_bridge.py, test_music_card*.py | unittest met pakketvoorbeelden, mocks en proces-/kaarttests. state_machine_race_test.py:20 e.v. gebruikt AST en fakes. Geen uitvoerbare volledige simulatiesuite aangetroffen onder tests/ of oradiotest/ in deze checkout. |

Historie op de beschikbare refs: `d748483:Documents/NFC_ontwikkellessen.md:7` beschrijft dat de eerdere demo iPhone-detectie en kaartemulatie wegliet ten gunste van kaarten. Dat was de PN532-lijn. `4bd0048` introduceerde de PN7160, `651d9e3` de PMU-waarschuwing, `d8d6560` meerdere bronnen en `799f8cc` doorwerken zonder NFC. De v0.4-referentie in Oradio4_NFC_Referentie/Main/pn7160_continu_test_v0_4.py:394,664 bevat Poll en vastgelegde Type 2-pakketten. Geen reproduceerbare Elechouse-iPhone-proef of meetreeks gevonden. Schermgevoeligheid, Wallet, polling en wisselende detectie komen uit Olafs eerdere waarnemingen.

## Technische keuzes en bronnen

- [NXP UM11495 rev. 1.8](https://www.nxp.com/docs/en/user-manual/UM11495.pdf), tabellen 34, 35, 81 en §8.1.2 beschrijven reset, hardware/ROM/flashversie en hostemulatie. [AOSP nci_defs.h](https://android.googlesource.com/platform/packages/modules/Nfc/+/13f5e018b6013226248c985c32c8396b826b812f/libnfc-nci/src/include/nci_defs.h) geeft de NCI-identifiers. Listen gebruikt ISO-DEP (04) op interface 02, LA_SEL_INFO=20 hex, RF_FIELD_INFO=01, protocolroute naar host 00 bij ingeschakelde voeding en precies één discovery-technologie (80 hex, passive Listen A). De Pi bewaart en controleert beide SET_CONFIG-waarden rond elke proef. De mapping en routering gelden voor Listen. Productie gebruikt alleen Poll A. Herstel op de Pi moet nog blijken.
- [UM11496](https://www.nxp.com/docs/en/user-manual/UM11496.pdf) behandelt beide evaluatievarianten. [NXP datasheet](https://docs.nxp.com/bundle/PN7160_PN7161_SDS/page/topics/introduction.html) onderscheidt Apple ECP op PN7161. E01 gebruikt geen ECP. [AN13287](https://www.nxp.com/docs/en/application-note/AN13287.pdf) beschrijft Linux met libnfc-nci. De bestaande transportlaag volstaat hier.
- [NXP-voorbeelden](https://github.com/NXPNFCLinux/linux_libnfc-nci_examples) bevatten card-emulation, [NDEF via de host](https://github.com/NXPNFCLinux/linux_libnfc-nci_examples/blob/master/ndef-emulation_example/main.c) en [autonome T4T op PN7160](https://github.com/NXPNFCLinux/linux_libnfc-nci_examples/tree/master/t4t-ndef-emulation_example). De host ziet de afzonderlijke APDU’s. We gebruiken geen interne NDEF-NFCEE-route uit tabel 30. De [NXP-discussie](https://community.nxp.com/t5/NFC/Card-emulation-on-PN7160/m-p/1458104) koppelt iPhone Wallet aan gelijktijdige actieve polling. Daarom blijft de telefoon bij Poll weg. Wallet-vrij gedrag is nog onbewezen.
- [Apple achtergrondlezen](https://developer.apple.com/documentation/CoreNFC/adding-support-for-background-tag-reading) beschrijft URI’s en schermvoorwaarden. Geen bewijs voor iOS-wificonfiguratie via WSC. [AOSP NfcWifiProtectedSetup.java](https://android.googlesource.com/platform/packages/modules/Nfc/+/refs/heads/main/NfcNci/src/com/android/nfc/NfcWifiProtectedSetup.java) bevat application/vnd.wfa.wsc, beleidscontroles en ConfirmConnectToWifiNetworkActivity. Beschikbaarheid op een specifiek toestel blijft open. Geen WSC-code of wifi-sleutels in E01.

## Nieuwe bestanden en lokale stappen

- `3f0cb95` voegt tools/e01_type4.py en module_test/test_e01_type4.py toe. Type4.exchange verwerkt SELECT D2760000850101, CC E103, NDEF E104 en READ BINARY met offset, NLEN en statuswoorden. Alleen korte APDU’s, één HTTP(S)-URI, max. 240 bytes inclusief NLEN, geen schrijven.
- `6920bf6` voegt tools/e01.py, tools/e01.sh en module_test/test_e01.py toe. Poll gebruikt PN7160Reader. Listen gebruikt direct hetzelfde transport om de automatische Poll van __enter__ te vermijden. Zonder NDEF antwoordt het met 6A82. Met NDEF verwerkt het fragmenten en credits per activatie. Bij deactivatie type 3 hervat de controller discovery, type 0 geeft een nieuw Listen-commando, slaap wacht op reactivatie. Na 3 s inactiviteit binnen een sessie of een communicatiefout volgen maximaal drie heropeningen per modus. Stilte zonder activatie is normaal.
- Dit bestand EXPERIMENT.md is het centrale verslag. Branch `Exp-NFC-PN7160-Smartphone-Connect-Olaf` vanaf `799f8cc` op `NFC-PN7160-Multiple-Playlists-Olaf`. Geen push of wijziging aan de basisbranch.

## Mac-resultaten

Uit de repository, Python 3.13 in de bestaande venv.

```bash
PYTHONPATH=Main ~/.venv/bin/python3 -m unittest discover -s module_test -p 'test_e01*.py'
PYTHONPATH=Main ~/.venv/bin/python3 -m unittest discover -s module_test -v
~/.venv/bin/python3 module_test/state_machine_race_test.py
bash -n tools/e01.sh
```

- E01 **20/20 PASS** met 4 URI/APDU-tests en 16 sessie-, log- en NCI-tests, inclusief echte SIGINT binnen een gesimuleerde sessie, busy lock, credits, deactivatie, timeout en herstel. Bash-syntax OK. Losse shellsimulatie met vervangende systeemcommando’s en hardwarechecks gaf stop/start bij succes en fout, en weigerde actief OradioAP.
- Volledige discovery vóór E01 233/236 geslaagd, erna 253/256. Beide keren 2 fouten en 1 skip. test_rms_service mist /usr/bin/bash bij test_command_output_lands_in_the_command_log en lsb_release bij test_messages_are_posted_in_submission_order. test_survives_the_bus wordt overgeslagen wegens een messaging-stub. Apart in een schoon proces met /bin/bash en gesimuleerde OS-versie slagen die drie. Ongewijzigde suite blijft dus rood op de Mac. State-machine-races **14/14 PASS**.
- De oude v0.4 --self-test komt door de NFC-asserties en stopt op Linux /proc/stat. Pi-zelftest OPEN. Geen nieuwe hardwaremeting op de Mac.

## Resultaat eerste Pi-sessie

Log op de Pi: `/home/pi/e01-20261226T074749Z.jsonl`. Firmware volgens de controller: hardware 0x71, ROM 0x12, flash 0x50.05, NCI 2.0. Poll zag drie Type 2-presentaties en registreerde drie READ-timeouts, telkens gevolgd door een herstart van discovery. De log legt het moment van fysiek wegnemen niet vast.

Passief Listen gaf 64 veldmeldingen en 14 ISO-DEP-activaties. In NDEF-URL registreerde de Pi vijf activaties en drie voltooide NDEF-reads. Olaf zag `https://example.org/oradio` openen op zowel Android als iPhone. Het log bevat geen toestelmarkeringen. Een activatie kan bij dezelfde aanbieding worden herhaald, dus deze tellingen geven geen slagingspercentage. De twee gewijzigde NFC-instellingen zijn hersteld en systemd meldde `active`. Olaf bood daarna een muziekkaart aan en bevestigde dat de muziek normaal startte.

**Vervolg per korte proef.** Eén handeling met één verwacht resultaat per ronde. Bij één vervolgproef in NDEF-URL toonde de ontgrendelde iPhone XR een URL-melding en bleef Wallet gesloten. In de volgende gecombineerde runs meldde Olaf dat Wallet bij de eerste Listen-aanbieding opende en bij de tweede gesloten bleef. Het log toont ISO-DEP-activaties met SELECT-status 6A82 in Listen. De website opende bij de derde aanbieding en het log bevestigt volledige NDEF-uitlezing in NDEF-URL. De Wallet-melding komt van de schermwaarneming. De oorzaak is nog onbekend. Bij een latere serie korte tests weigerde systemd het herstel omdat de startlimiet was bereikt. De wrapper is daarop aangepast en met gesimuleerde systemd-uitkomsten getest. In een afzonderlijke iPhone XR-proef direct in Listen bleef Wallet volgens Olaf gesloten. De log bevat 18 veld-aanmeldingen, 18 veld-uitmeldingen en vier ISO-DEP-activaties. Olaf zag wisselende activatie. De log bevat geen markeringen per fysieke aanbieding, waardoor geen slagingspercentage kan worden berekend. Olaf bevestigde na deze sessie dat Oradio weer active was met de aangepaste wrapper. Bij een afzonderlijke NDEF-URL-proef met de iPhone XR vergrendeld en het scherm aan verscheen de URL-melding op het vergrendelscherm. Wallet bleef gesloten. Bij één aanbieding met het iPhone-scherm uit zag Olaf `ndef_read_completed` in de log en ging het scherm vanzelf aan. Bij één aanbieding met het Android-scherm uit en NFC en betalen ingeschakeld zag Olaf geen `ndef_read_completed` en ging het scherm niet vanzelf aan. Bij één aanbieding met het Android-vergrendelscherm aan zag Olaf evenmin een volledige NDEF-uitlezing of URL-melding. Bij de controleaanbieding met dezelfde Android ontgrendeld zag Olaf `ndef_read_completed` en een URL-melding. Voor dit toestel gebruiken we ontgrendeld als uitgangspunt voor vervolgtests. E01 heeft NDEF-URL aangetoond op beide telefoons. Testtoestel voor de Android-proeven: Samsung Galaxy A54 5G met Android 14. Dit is het referentietoestel voor een afzonderlijke E02-ronde met een reeds actief OradioAP. Wallet-acceptatie en de fysieke afbreekproef blijven open. De aantallen voor latere acceptatietesten blijven gelden.

## Korte SSH-proef per modus

Werk eenmalig tools/e01.sh bij in dezelfde tijdelijke Pi-map. Gebruik daarna per ronde één modus.

```bash
cd ~/Documents/GitHub/Oradio4
test -n "$E01" && scp tools/e01.sh "$PI:$E01/tools/" &&
ssh -t "$PI" "bash '$E01/tools/e01.sh' listen"
```

Gebruik `poll` voor muziekkaarten, `listen` voor passief luisteren of `ndef-url --url https://example.org/oradio` voor een URI. Elke run toont de gekozen modus en schrijft een eigen JSONL-bestand met de modus in de naam. Na `discovery_started` voer je de ene afgesproken aanbieding uit. Met Ctrl-C beëindig je die run en probeert de wrapper Oradio te herstellen. Na een bewuste teststop mag de wrapper bij systemd-resultaat `start-limit-hit` de teller één keer wissen en opnieuw starten. Andere startfouten worden direct gemeld. Bij een inactieve service vóór de test meldt de wrapper dat eerst herstel nodig is.

De afzonderlijke Android-proef in `listen` registreerde veldmeldingen en acht ISO-DEP-activaties bij één aanbieding. De controller herstelde de instellingen bij afsluiting. Bij een afzonderlijke Android-proef in `ndef-url` opende de webpagina meteen bij de eerste fysieke aanbieding. Het log toont ISO-DEP-activatie op 18,155 s, deactivatie naar slaap op 18,170 s vóór de eerste APDU, heractivatie op 18,179 s en een voltooide NDEF-read op 18,254 s. Daarmee is heractivatie na slaap binnen één aanbieding waargenomen. Een afzonderlijk afgebroken fysieke aanbieding is niet waargenomen.

## Uitgevoerde SSH-sessie zonder push

Gebruik de werkende E00-installatie op 799f8cc met USB en normale LAN-verbinding. Stop muziek vooraf, laat de portal uit, verwijder kaarten en houd telefoons weg. Gedurende de proef staat **de hele oradio.service tijdelijk stil**, inclusief knoppen en kaartbediening. MPD en NetworkManager krijgen geen stopcommando. Voer dit op de Mac uit en vul bij de prompt de gebruikelijke SSH-login in, bijvoorbeeld pi@hostnaam.

```bash
cd /Users/olafmastenbroek/Documents/GitHub/Oradio4
printf 'SSH-login van de Pi: '
read -r PI
ssh "$PI" 'cd ~/Oradio4 && git rev-parse --short HEAD && systemctl is-active oradio.service'
```

Controleer 799f8cc en active. Kopieer de testbestanden naar een tijdelijke map naast de bestaande installatie. De symlink gebruikt de geïnstalleerde Main. Geen herinstallatie, netwerkactie op de Pi of wijziging van de checkout nodig.

```bash
E01=$(ssh "$PI" 'set -e; d=$(mktemp -d "$HOME/e01.XXXXXXXX"); ln -s "$HOME/Oradio4/Main" "$d/Main"; mkdir "$d/tools"; echo "$d"')
test -n "$E01" && scp tools/e01.py Main/nfc_type4.py Main/nfc_listen.py tools/e01.sh "$PI:$E01/tools/" &&
ssh -t "$PI" "bash '$E01/tools/e01.sh' session --url https://example.org/oradio"
```

De wrapper controleert gebruiker, I²C, GPIO, actieve service en AP-profiel. Hij stopt Oradio één keer, vergrendelt de proef en gebruikt ook het productieslot. Het JSONL-bestand staat in de thuismap. Wacht per modus op discovery_started. **Enter** gaat door naar de volgende modus. **Ctrl-C** beëindigt de hele sessie. Gebruik een openbare test-URL zonder geheimen. Het openen van de site is overbodig.

| Test | Commando of moment in bovenstaande sessie | Handeling en terugmelding | Status |
|---|---|---|---|
| E01-01 | start, poll | Antenne vrij. Meld initialized en discovery_started of de eerste fout. | PASS · initialized en discovery_started |
| E01-02 | zelfde start | Geef firmware met version_hex, hardware, rom, major en minor door. Meld firmware_unknown expliciet. | PASS · 71125005 |
| E01-03 | poll | Bied bekende NTAG213 aan, neem 3 s weg en herhaal. Verwacht type2_detected per aanbieding. Noteer uitval en hersteltijd. Verwijder kaart, druk Enter. | PASS · drie Type 2-detecties |
| E01-04 | listen | Houd bovenkant ontgrendelde iPhone XR 3 s bij antenne, haal 3 s weg. Sluit camera en Wallet. Noteer rf_field state 1/0 en listen_activated afzonderlijk. Geen URI verwacht. | PASS · veldmelding en ISO-DEP-activatie met iPhone XR |
| E01-05 | listen | Herhaal met ontgrendelde Android, NFC aan. Meld model, OS, antennepositie, veld en activatie. | PASS · veldmelding en ISO-DEP-activatie in afzonderlijke Android-proef |
| E01-06 | beide luistermodi | Observeer Wallet bij elke iPhone-aanbieding, geef aantal/totaal en schermstatus. Bij onverwachte Wallet telefoon weghalen en tijd noteren. Druk na Listen Enter. | OPEN · Wallet opende eenmaal in een gecombineerde sessie en bleef gesloten in de afzonderlijke Listen-proef |
| E01-07 | ndef-url | iPhone XR opnieuw aanbieden. Verwacht NDEF-selecties, ndef_read_completed en URI-melding. Meld wat echt op het scherm kwam. | PASS · URL geopend volgens Olaf |
| E01-08 | ndef-url | Android opnieuw aanbieden. Noteer selecties, leesresultaat en getoonde URL of browseractie. | PASS · URL geopend volgens Olaf |
| E01-09 | ndef-url | Probeer 5 keer per toestel met minimaal 3 s afstand tussen pogingen. Breek ook één aanbieding vroeg af. Noteer deactivatie, hervatting, aantal successen, vertraging en fouten. Verwijder telefoon en druk Enter. | PASS voor herhaalde reads en heractivatie na slaap · fysieke afbreekproef OPEN |
| E01-10 | na afsluiting, commando hieronder | Verwacht active en nieuwe READY met USB gereed. Bied dezelfde muziekkaart aan en controleer herkenning en afspelen. | PASS · service active en muziek startte normaal |

Een rf_field bewijst alleen een veld. listen_activated bewijst ISO-DEP. Selectie en ndef_read_completed zijn afgeleid uit APDU’s en succesvolle I²C-overdracht van alle berichtbytes binnen één selectie, ook bij deelreads. Dit bewijst geen ontvangst of schermactie. Vergelijk met de telefoon. JSONL bevat UTC, monotone seconden en bron nci, software of derived. Geen APDU-inhoud of wachtwoorden. Kaart-UID’s mogen vóór delen worden geanonimiseerd.

### Herstel en terugkoppeling

De wrapper probeert bij normaal einde, Ctrl-C, fout en HUP de actieve service terug te starten. Na een verbroken SSH-verbinding opnieuw inloggen en eerst controleren. Voer op de Mac uit met dezelfde PI-variabele.

```bash
ssh "$PI" 'systemctl is-active oradio.service; pgrep -af "[e]01[.]py session" || true; tail -n 8 ~/.local/state/oradio/nfc_bridge.log'
scp "$PI:e01-*.jsonl" /tmp/
```

Alleen als E01 beëindigd is en Oradio inactief blijft, herstel handmatig. Bij startlimiet na de bewuste teststop kun je eerst `sudo systemctl reset-failed oradio.service` uitvoeren. Bij andere startfouten bekijk je de status en het journal.

```bash
ssh -t "$PI" 'sudo systemctl start oradio.service && systemctl is-active oradio.service'
```

Na een harde onderbreking is herstel niet gegarandeerd. Bij twijfel ook `sudo systemctl status oradio.service` controleren. De installatie via `bash <(curl -fsSL https://oradiolabs.nl/Oradio4/install) Exp-NFC-PN7160-Smartphone-Connect-Olaf` is pas bruikbaar na toegestane push. Voor volledige herinstallatie van de referentie is het argument `NFC-PN7160-Multiple-Playlists-Olaf`. De installer vervangt de checkout en kan de SSH-sessie onderbreken. Voor deze proef volstaat de serviceprocedure.

Bij een vervolgproef volstaan de waarneming en, als er een fout optreedt, de relevante logregels. Open punten staan in de tabel.

Latere doelen, nog ongemeten: detectie binnen 2 s bij minstens 95% van geschikte pogingen, 0/50 ongewenste Wallet, 0/100 foutieve AP-starts met muziekkaarten, geen reactie op metaal, herstel bij onderbreking, behoud van kaartprestaties, muziek en standbyverbruik, regressies groen, 24 uur duurtest en twee weken grace testing vóór integratie.

## E02 · één wifi-aanbieding op Android

Hardwaretest **PASS voor één verbinding**. Referentie is de ontgrendelde Samsung Galaxy A54 5G met Android 14 en wifi en NFC aan. De telefoon mag bij de aanbieding nog niet verbonden zijn met OradioAP. De uitslag bestaat uit drie aparte waarnemingen: `ndef_read_completed` in de log, het al dan niet verschijnen van een wifi-aanbod op de Galaxy en de uiteindelijke wifi-verbinding. Olaf zag `ndef_read_completed`, bevestigde dat de Galaxy met OradioAP verbond en zag de webinterface openen. Olaf bevestigde dat hij niet op Verbinden hoefde te tikken en dat OradioAP daarna normaal afsloot via de webinterface. Of het wifi-profiel al eerder op de Galaxy was opgeslagen, is niet geverifieerd. Na verwijdering van de tijdelijke systemd-instelling was oradio.service weer active. Olaf bood één muziekkaart aan en bevestigde dat de muziek normaal startte. OradioAP stond daarbij uit.

`tools/e02.py` zoekt het unieke actieve profiel op via NetworkManager en leest de werkelijke modus, SSID en beveiliging. De eerste proef ondersteunt het standaard open OradioAP-profiel uit Main/wifi_service.py:926–939. Bij een afwijkend of beveiligd profiel stopt de proef. De test gebruikt dezelfde Type 4-emulatie en procesvergrendeling als E01 en eindigt na 60 seconden of Ctrl-C. Het NDEF MIME-record bevat een WSC Credential voor open authenticatie en geen encryptie of sleutel. [AOSP Android 14](https://android.googlesource.com/platform/packages/apps/Nfc/+/refs/tags/android-14.0.0_r73/src/com/android/nfc/NfcWifiProtectedSetup.java) bevat een parser voor deze variant en start voor een geldige configuratie een bevestigingsdialoog. Het gedrag van dit Samsung-toestel moet blijken uit de proef. Zie ook de [NetworkManager-handleiding voor nmcli](https://networkmanager.pages.freedesktop.org/NetworkManager/NetworkManager/nmcli.html).

De eerste Pi-check stopte bij het inlezen van de profielvelden. De aangepaste parser vraagt modus, SSID en beveiliging afzonderlijk op. Een lege beveiligingswaarde is mogelijk als het open profiel geen beveiligingsinstelling bevat. De aangepaste check gaf op de Pi `e02_ready` met `OradioAP` en `open`. De SSH-verbinding van deze Pi loopt via USB-Ethernet en blijft beschikbaar wanneer de wifi-interface naar OradioAP wisselt.

Voer de handelingen één voor één uit. Leg de kopie klaar terwijl de Pi op het normale netwerk bereikbaar is.

```bash
cd ~/Documents/GitHub/Oradio4
test -n "$PI" && test -n "$E01" &&
scp tools/e02.py Main/nfc_wifi.py "$PI:$E01/tools/" &&
ssh "$PI" "cd '$E01/tools' && ~/.venv/bin/python3 e02.py --help && systemctl is-active oradio.service"
```

Schakel daarna alleen de productie-NFC uit voordat je OradioAP opent. Gebruik een tijdelijke systemd-drop-in in /run. De opdracht gebruikt noclobber om een bestaande drop-in te beschermen. De [systemd-handleiding](https://www.freedesktop.org/software/systemd/man/latest/systemd.exec.html#UnsetEnvironment=) beschrijft UnsetEnvironment. De NFC-test controleert de effectieve omgeving van het draaiende Oradio-proces.

```bash
ssh -t "$PI" 'sudo install -d /run/systemd/system/oradio.service.d &&
  sudo bash -c "set -o noclobber; printf \"[Service]\\nUnsetEnvironment=ORADIO_NFC_ENABLED\\n\" > /run/systemd/system/oradio.service.d/99-e02-no-nfc.conf" &&
  sudo systemctl daemon-reload &&
  sudo systemctl restart oradio.service &&
  systemctl is-active oradio.service'
```

Activeer OradioAP via de gebruikelijke lange druk op Play. Gebruik voor de test de bestaande SSH-verbinding via USB-Ethernet. Controleer het AP, de service en de toegang tot de test vóór het starten.

```bash
ssh "$PI" "cd '$E01/tools' && ~/.venv/bin/python3 e02.py --check"
ssh -t "$PI" "cd '$E01/tools' && ~/.venv/bin/python3 -u e02.py"
```

Wacht op `discovery_started`, bied de ontgrendelde Galaxy eenmaal aan en accepteer zo nodig één wifi-bevestiging. Rapporteer de drie waarnemingen. Sluit af met Ctrl-C als de proef nog draait. Sluit de portal via de gebruikelijke bediening of wacht tot de bestaande portal-timeout verstreken is. Schakel terug naar het normale netwerk en herstel productie-NFC.

```bash
ssh -t "$PI" 'sudo rm -- /run/systemd/system/oradio.service.d/99-e02-no-nfc.conf &&
  sudo systemctl daemon-reload &&
  sudo systemctl restart oradio.service &&
  systemctl is-active oradio.service'
```

Als een serviceherstart na de geplande wijziging op `start-limit-hit` stuit, gebruik de eerdere E01-herstelprocedure. Als SSH over OradioAP ontbreekt, wacht tot de bestaande portal-timeout de normale wifi terugbrengt en voer de herstelstap uit op het normale netwerk. De runtime-drop-in verdwijnt ook bij een reboot.


### Vervolg na E02

Herstel de gewone NFC-kaartbediening en controleer die met één muziekkaart. E03 is daarna een afzonderlijke Android-proef waarbij de NFC-aanbieding zelf OradioAP start. Gebruik de bestaande AP-startprocedure en verifieer of de Galaxy verbinding maakt als het AP pas na de aanraking beschikbaar komt. E04 onderzoekt de combinatie met muziekkaartdetectie. E05 meet betrouwbaarheid, Wallet-gedrag, energieverbruik en regressies.

Een optionele iPhone XR-proef kan met hetzelfde open WSC-record en een reeds actief OradioAP. Controleer eerst of OradioAP op de iPhone als bekend netwerk is opgeslagen. Test met een iPhone zonder opgeslagen OradioAP-profiel, zodat Auto-Join de uitkomst niet vertroebelt. Registreer NDEF-uitlezing, wifi-aanbod en verbinding afzonderlijk. Apple documenteert [URI-records voor achtergrondlezen](https://developer.apple.com/documentation/CoreNFC/adding-support-for-background-tag-reading) en een [wifi-configuratie-API voor apps met gebruikerstoestemming](https://developer.apple.com/documentation/networkextension/nehotspotconfigurationmanager). In deze documentatie is geen systeemroute voor app-loos verbinden via een WSC MIME-record gevonden. In die proef was het bekende open OradioAP-profiel van de ontgrendelde iPhone XR verwijderd en was OradioAP actief. De controller registreerde ISO-DEP-activatie en stuurde het volledige WSC-record (`ndef_read_completed`). Olaf zag geen wifi-melding of webinterface op de iPhone. Direct verbinden via dit WSC-record is op deze iPhone dus niet bevestigd. De eerdere NDEF-URL-proef slaagde wel. Na afloop meldde Olaf dat OradioAP uit was en de gewone NFC-kaartbediening weer werkte. De precieze foutmelding bij herstel is niet vastgelegd.

## E03 · Android start OradioAP via NFC

Pi-test **PASS voor één Touch & Connect-aanbieding**. De Galaxy A54 5G is ontgrendeld, wifi en NFC staan aan en OradioAP staat aanvankelijk uit. Verwijder zo nodig eerst het bekende OradioAP-profiel van de Galaxy terwijl het AP uitstaat. Daarmee is een verbinding na de aanraking beter toe te schrijven aan het NFC-record.

- De tijdelijke testlauncher `tools/e03.py` importeert de geïnstalleerde Oradio-besturing met haar gewone diensten en biedt via dezelfde PN7160-transportlaag het bewezen open WSC-record aan. De naam en beveiliging worden gecontroleerd aan de hand van het opgeslagen NetworkManager-profiel. Een ontbrekend, ambigu of afwijkend profiel blokkeert de proef.
- `tools/e01.py` levert een callback pas na het versturen van alle NDEF-berichtbytes aan de controller. De launcher zet dan één bestaande Play-long-press-opdracht op de Oradio-opdrachtenwachtrij. Het normale AP-startpad, de portal en de USB-controle blijven in gebruik. Een veldmelding, ISO-DEP-activatie of onvolledige uitlezing levert geen AP-aanvraag op.
- Na de eerste aanvraag blijft de tag leesbaar tijdens de AP-start en zolang de portal open is. Latere volledige reads loggen `e03_repeat_read` en starten het AP niet opnieuw. NFC stopt bij het sluiten van de portal, bij USB-verlies of wanneer de AP-start 30 seconden na aanvraag nog niet is bevestigd. Zonder aanvraag verloopt de armperiode na twee minuten. Logregels geven aan wanneer de AP-aanvraag is gedaan en wanneer Oradio de portal actief meldt. Hiermee meten we of Android nog verbindt wanneer het AP na de NFC-uitlezing opkomt.
- Een volledige WSC-uitlezing onthult het besturingssysteem van de lezer niet. Een iPhone die hetzelfde record leest kan ook een AP-aanvraag uitlokken. Voor Android is de wifi-route aangetoond in E02, terwijl de iPhone XR bij dezelfde WSC-proef geen wifi-aanbod toonde. Houd andere telefoons en kaarten weg tijdens de E03-proef. De gecombineerde muziekkaartmodus volgt in E04.
- `tools/e03_service.sh` schakelt via één tijdelijke systemd-drop-in de productie-NFC uit en gebruikt de testlauncher als ExecStart. Automatisch opnieuw starten en de normale OnFailure-handler zijn tijdens de proef uitgeschakeld, zodat een mislukte experimentele start de proef niet opnieuw bewapent of de Pi onverwacht herstart. Verwijderen van de drop-in en herstarten herstelt het gewone startpad. Het script weigert te wisselen terwijl OradioAP actief is.

Lokaal zijn 35 E01–E03-tests en 15 bestaande PN7160-tests geslaagd. De shellsimulatie dekt actief AP, installeren, startlimiet, bestaande override en herstel. Bij de eerste E03-proef stond OradioAP uit en had Olaf het opgeslagen OradioAP-profiel van de Galaxy verwijderd. Olaf zag `ndef_read_completed`, `e03_ap_requested` en `e03_ap_active`. De Galaxy verbond met OradioAP en de webinterface opende. Olaf hoefde niet op Verbinden te tikken en meldde dat OradioAP daarna uit was. De AP-starttijd en het herstel van de gewone kaartbediening na E03 zijn nog niet gerapporteerd. Bij de herhaling zag Olaf twee Samsung-meldingen, eerst voor verbinden met het netwerk en daarna voor de captive portal. Hij tikte geen van beide aan. De oude E03-versie bood de tag maar één seconde na de eerste uitlezing aan, waardoor een tweede aanraking geen nieuw aanbod gaf. De aangepaste proef houdt de tag beschikbaar tot de portal sluit. Of de Galaxy bij een tweede uitlezing opnieuw een aanbod toont, staat OPEN. In de eerste hertest annuleerde Olaf het aanbod en zag hij geen reactie bij de tweede aanraking. De log toont `configuration_restored` vóór `e03_ap_active`, beide op 101,026 s. Deze volgorde past bij de eerdere launcher die na de eerste uitlezing de NFC-configuratie herstelde en daarna pas op de portal wachtte. Op de Pi bleek het oude bestand aanwezig. Na kopiëren en verifiëren van de bijgewerkte versie slaagde de hertest: Olaf annuleerde het eerste wifi-aanbod en kreeg bij de tweede aanraking opnieuw een aanbod. Het log toont één AP-aanvraag, een actieve portal na 0,725 s, vier herhaalde volledige reads tijdens dezelfde portal en herstel van de NFC-instellingen bij het afsluiten. De vier reads zijn controllergebeurtenissen en geen telling van fysieke aanrakingen. Er waren twee NFC-sessietime-outs, beide gevolgd door een geslaagde heropening en een volledige read.

### Pi-proef

1. Kopieer de scripts en voer de profielcheck uit op de gewone USB-Ethernet-verbinding. OradioAP blijft voor deze stap uit.

```bash
cd ~/Documents/GitHub/Oradio4
PI=pi@192.168.1.190
E03=$(ssh "$PI" 'set -e; d=$(mktemp -d "$HOME/e03.XXXXXXXX"); ln -s "$HOME/Oradio4/Main" "$d/Main"; mkdir "$d/tools"; echo "$d"')
test -n "$E03" &&
scp tools/e01.py Main/nfc_type4.py Main/nfc_listen.py Main/nfc_wifi.py tools/e02.py tools/e03.py tools/e03_service.sh "$PI:$E03/tools/" &&
ssh "$PI" "test ! -e /run/systemd/system/oradio.service.d/99-e02-no-nfc.conf &&
  cd '$E03/tools' && ~/.venv/bin/python3 e03.py --check &&
  systemctl is-active oradio.service"
```

2. Zet de Galaxy klaar zonder opgeslagen OradioAP-profiel. Schakel daarna de tijdelijke proefstart in met het AP uit.

```bash
ssh -t "$PI" "bash '$E03/tools/e03_service.sh' enable"
```

3. Volg de E03-regels. Wacht op `e03_armed` en `discovery_started`. Houd de Galaxy eenmaal drie seconden bij de antenne. Accepteer hoogstens één bevestiging als Android daarom vraagt. Meld `ndef_read_completed`, `e03_ap_requested`, `e03_ap_active`, wifi-verbinding en of de webinterface opende.

```bash
ssh -t "$PI" 'tail -n 40 -f ~/Oradio4/logging/traceback.log'
```

4. Stop het volgen met Ctrl-C. Sluit de portal als deze is gestart en controleer dat OradioAP uit is. Herstel dan Oradio en bied één muziekkaart aan.

```bash
ssh -t "$PI" "bash '$E03/tools/e03_service.sh' restore"
```

## E04 · één NFC-service voor muziekkaarten en Touch & Connect

**Eerste hardwareproef geslaagd, acceptatie OPEN.** E04 is opt-in. Zonder `ORADIO_TOUCH_CONNECT_ENABLED=1` blijft de PN7160-reader in het oorspronkelijke Poll A-pad. De bestaande `ORADIO_NFC_ENABLED=1` blijft de hoofdschakelaar voor NFC.

- De bestaande NFCBridge start één kindproces en het kind houdt hetzelfde NFC-slot vast. `Main/pn7160_combined.py` combineert NFC-A passief Poll voor Type 2 en NFC-A passief Listen voor ISO-DEP in één discoveryprofiel. De gewone kaartidentificatie, de cache, USB-mountcontrole en kaartpresentaties blijven via het bestaande pad lopen. De PN7160 heeft één actieve RF-verbinding. Neem daarom de muziekkaart weg voordat je de telefoon bovenop de Oradio4 bij de antenne houdt. [PN7160 UM11495 §10.2 en §8.1.2](https://www.nxp.com/docs/en/user-manual/UM11495.pdf)
- De tools voor E01–E03 en de gecombineerde reader delen nu `Main/nfc_listen.py`, `Main/nfc_type4.py` en `Main/nfc_wifi.py`. Alle NDEF-berichtbytes moeten aan de PN7160 zijn verstuurd voor het kindproces een `TOUCH_CONNECT`-event afgeeft. Een losse veldmelding, UID, onvolledige read of Poll-target van een telefoon kan geen AP-start aanvragen. Bij ontbrekende of ongeschikte configuratie voor gecombineerd ontdekken blijft een Poll A-terugval beschikbaar. Een opgeslagen OradioAP-profiel dat beveiligd is of afwijkt van het open standaardprofiel schakelt Touch & Connect uit en laat de kaartlezer draaien.
- Oradio verwerkt de NFC-aanvraag op dezelfde opdrachtenwachtrij als lang indrukken van Play. De handler weert verouderde en snel herhaalde aanvragen en controleert USB, opstart/foutstatus en de actuele portalstatus. De WSC-tag blijft leesbaar tijdens de portal. Er is geen wijziging aan de captive portal. Een bewuste portalstart gebruikt het bestaande gedrag dat bij het openen de muziek kan pauzeren. Een muziekkaart neemt het gewone afspeelpad en start geen AP.
- Een WSC-uitlezing bevat geen betrouwbare Android/iOS-identificatie. iPhone XR bood in E02 geen wifi-verbinding aan. Bij gecombineerd ontdekken kan de actieve Poll-fase bovendien Wallet beïnvloeden. Bij één E04-proef bleef Wallet gesloten. Een meting over meerdere aanbiedingen is nodig vóór een standaardinstelling of brede uitrol.
- Lokale E04-verificatie: 47 experimenttests, 15 bestaande PN7160-tests, 11 bridge-tests en 14 state-machine-racetests geslaagd. Volledige unittest-discovery: 281 geslaagd, twee bekende RMS-fouten op macOS en één skip, 284 totaal. De E04-code is inmiddels geïnstalleerd en op de Pi beproefd. Zie de tests op `7d149b1`, `f86c222` en `63b4e27` hieronder.

### Installeren en kort testen

Push na je review en eigen commit de experimentele branch en installeer die via het gebruikelijke branch-argument. De installer blijft dezelfde productie-NFC-configuratie gebruiken. Activeer E04 op de Pi met het meegeleverde extra drop-inbestand. Controleer vooraf dat OradioAP uit is en dat er geen oude E02- of E03-runtimeoverride actief is.

```bash
ssh -t "$PI" 'sudo install -D -m 0644 "$HOME/Oradio4/install_resources/96-nfc-touch-connect.conf" /etc/systemd/system/oradio.service.d/96-nfc-touch-connect.conf &&
  sudo systemctl daemon-reload &&
  sudo systemctl restart oradio.service &&
  systemctl is-active oradio.service'
```

Voer de handelingen één voor één uit. Begin met één gewone muziekkaart en controleer dat die afspeelt zonder AP te starten. Haal de kaart weg en bied vervolgens één keer de ontgrendelde Galaxy bovenop de Oradio4 bij de antenne aan terwijl OradioAP uit is. Controleer dat de telefoon met OradioAP kan verbinden en de portal opent. Sluit de portal en bied dezelfde kaart opnieuw aan. Voor de NFC-gebeurtenissen gebruik je `~/.local/state/oradio/nfc_bridge.log`. Controleer bij problemen of de `READY`-regel `"combined": true` meldt of aangeeft dat het kind terugviel op kaartpolling.

Terug naar de standaard kaartmodus:

```bash
ssh -t "$PI" 'sudo rm -- /etc/systemd/system/oradio.service.d/96-nfc-touch-connect.conf &&
  sudo systemctl daemon-reload &&
  sudo systemctl restart oradio.service &&
  systemctl is-active oradio.service'
```


### Eerste Pi-resultaat en handoff naar Listen

De eerste E04-test op commit `7d149b1` meldde `combined: true`. Een muziekkaart startte normaal en liet OradioAP uit. Bij het aanbieden van de Galaxy meldde de PN7160 herhaaldelijk `Unsupported NFC-A Poll activation`. Er waren geen ISO-DEP Listen-uitlezingen of `TOUCH_CONNECT`-aanvragen in de aangeleverde log. De herstart naar hetzelfde gecombineerde profiel maakte telkens opnieuw Poll mogelijk, waardoor de telefoon geen gelegenheid kreeg om de Oradio-tag uit te lezen. De PMU-afwijking is dezelfde soort waarschuwing als bij het eerdere NXP-board en er is geen PMU-instelling gewijzigd.

De correctie schakelt na een niet-ondersteunde passieve NFC-A Poll-activatie tijdelijk over naar uitsluitend Listen. Het venster duurt 2,5 s en onderbreekt een lopende ISO-DEP-uitwisseling niet. Na het venster keert gecombineerde discovery terug. Een echte Type 2-muziekkaart blijft onmiddellijk naar het kaartpad gaan. `LISTEN_WINDOW_STARTED` vermeldt bij een afgewezen activatie de NCI-interface en het protocol. De WSC-read blijft een voorwaarde voor `TOUCH_CONNECT`. De Galaxy-proef met deze correctie slaagde na twee of drie aanbiedingen.

Gebruik `grep -a` wanneer grep de NFC-log als binair aanmerkt. Daarmee worden de tekstregels toch getoond.


### Hertest van het afzonderlijke Listen-venster

Op `f86c222` bood de PN7160 het wifi-record uiteindelijk tweemaal volledig aan. Bij de geslaagde uitlezing om 14:05:18 begon het veld van de Galaxy 0,842 s na de start van het Listen-venster. De eerdere vensters in de log toonden geen veld of ISO-DEP-activatie. Bij het aflopen trad herhaaldelijk `Errno 6` op, ongeveer 2,57 s na de start. Het gewone herstel hervatte discovery ongeveer één seconde later. Er is geen bewijs dat de busfout het uitblijven van een telefoonveld vóór afloop veroorzaakte.

De volgende versie houdt het venster 4 s open en kan alleen bij het terugschakelen na een I²C-NACK het volledige RF_DEACTIVATE-commando maximaal twee keer herhalen, met 10 ms pauze. Andere fouten gaan naar het gewone herstelpad. [PN7160 UM11495 §4.2.3 en §10.6.2](https://www.nxp.com/docs/en/user-manual/UM11495.pdf) beschrijft het opnieuw verzenden van een volledig NCI-frame bij een NACK en standby als mogelijke aanleiding. Het resultaat `LISTEN_WINDOW_ENDED` logt het aantal herhalingen. Een actieve ISO-DEP-uitwisseling blijft beschermd tegen het aflopen van het venster. Een normale Type 2-kaart activeert dit venster niet. Een kaart die tijdens zo'n venster wordt aangeboden kan pas bij terugkeer naar Poll worden gezien.

Lokaal zijn 52 experimenttests en 15 PN7160-tests geslaagd, inclusief een herstelde NACK, een blijvende NACK en een ander type busfout. De Pi-proef op `63b4e27` slaagde bij één ononderbroken Galaxy-aanbieding van 5 s met OradioAP aanvankelijk uit. De telefoon opende de webinterface. Het RF-veld kwam 1,590 s na `LISTEN_WINDOW_STARTED`, de NDEF-uitlezing eindigde 0,134 s later en `TOUCH_CONNECT` volgde na 1,725 s vanaf het begin van het luistervenster. Dit meet niet de volledige tijd vanaf fysiek aanbieden tot de geopende pagina. De NCI-uitwisseling gaf successtatus 9000. Bij `LISTEN_WINDOW_ENDED` na 4,289 s meldde de driver één I²C-herhaling. Gecombineerde discovery was weer gestart zonder de eerdere fout- en herstelcyclus. De regel `Errno 6` in dezelfde tail is van de vorige sessie. Na het sluiten van deze portal startte dezelfde muziekkaart normaal en bleef OradioAP uit. Bij een iPhone XR-proef bleef Wallet gesloten. Het log toont een volledige WSC-uitlezing en `TOUCH_CONNECT`. Olaf bevestigde dat OradioAP startte en dat de iPhone niet automatisch verbond. AP-start bij een iPhone-aanbieding is gewenst. De beoogde iOS-route is aanraken om OradioAP te starten, daarna de wifi-QR-code bij de antenne scannen en het netwerk kiezen. De Android-route blijft via NFC. Test voor plaatsing eerst de bestaande wifi-QR-code met de iPhone en een actief OradioAP. De herhaalbaarheid en brede Wallet-acceptatie blijven open.

## Onderhoud en overdracht

De E04-proeven begonnen op `63b4e27`. Zie de afsluitende momentopname voor de later geteste kaartpatch. Dit onderhoudsblok en de Oradio-headers beschrijven het huidige gedrag en de keuzes voor productie. Een hardwarewaarneming op één toestel is geen garantie voor de andere toestellen of schermstanden.

De onderhoudswijziging raakt alleen commentaar en documentatie. De uitvoerbare regels in 34 Python-, shell- en servicebestanden zijn gelijk aan de Git-versie. Lokaal slagen 52 experimenttests, 15 PN7160-tests, 11 bridge-tests, 35 muziekkaarttests en 14 state-machine-racetests. De volledige suite telt 289 tests met 286 geslaagd, dezelfde twee bekende RMS-fouten op macOS en één skip.

| Onderdeel | Wat een volgende ontwikkelaar hier vindt |
|---|---|
| `Main/pn7160_reader.py` | Gedeelde I²C/GPIO/NCI-transportlaag, Type 2 Poll A, NTAG-aanwezigheidscontrole, basis voor RF-herstel en kaartfallback. |
| `Main/pn7160_combined.py` | E04-keuze tussen Poll en Listen, 4 s Listen-venster na een inkompatibel Poll-target, terugschakelen met begrensde NACK-herhaling. |
| `Main/nfc_listen.py` en `Main/nfc_type4.py` | ISO-DEP-link, NCI-credits en fragmenten, read-only NDEF-applicatie en APDU-antwoord. |
| `Main/nfc_wifi.py` | Open OradioAP-profiel uitlezen en WSC MIME-record samenstellen. |
| `Main/nfc_service.py`, `Main/nfc_bridge.py` en `Main/oradio_control.py` | Enige eigenaar van de PN7160, begrensd procesherstel, scheiding van kaart- en telefoon-events en het bestaande pad voor AP-start. |
| `Main/music_card_config.py`, `Main/music_card_control.py` en `Main/music_card_settings.py` | Vast kaart-ID, actuele USB-bronnen, validatie van de mount en bewerken via de WebApp. |
| `tools/e01.py`, `tools/e02.py`, `tools/e03.py` en bijbehorende shellscripts | Herhaalbare controles voor respectievelijk NFC/URI, WSC met actief AP en AP-start na een NFC-read. E04 gebruikt de normale service. |
| `module_test/test_e01*.py` t/m `test_e04.py` en de NFC-/kaarttests | Hardwarevrije regressies voor pakketvolgorde, uitsluiting van dubbel hardwaregebruik, configuratie, events en kaartgedrag. |

### Invarianten bij wijzigingen

- **Eén hardware-eigenaar.** De bridge bewaakt het kindproces en het kind houdt het NFC-slot. De tijdelijke E01–E03-proeven gebruiken hetzelfde slot en geven normaal de GPIO-lijnen en I²C-bus vrij. Controleer bij terugkeer uit een proef dat een oude systemd-override is verwijderd. De gewone kaartmodus kan zelfstandig draaien met E04 uit.
- **Kaartidentiteit en afspeelkeuze staan los van elkaar.** Een Type 2-tag geeft na validatie een vaste tekstcode. De UID-cache bewaart die identiteit per USB-opslag. Een kaart leest de actuele bronkoppeling uit het USB-bestand, ook bij een cachehit. Een RF-timeout is onzekerheid en herbewapent de kaart niet meteen. Verander de 0,6 s aaneengesloten afwezigheid alleen als herhaalde kaarten en kaartwissels zijn getest.
- **Volledige uitlezing gaat vóór AP-start.** Veld, activatie, APDU-selectie en volledige NDEF-overdracht zijn aparte gebeurtenissen. Pas na succesvolle overdracht van alle berichtbytes aan de PN7160 ontstaat `TOUCH_CONNECT`. Een volledige overdracht zegt nog niets over de wifi-verbinding van de telefoon. Oradio start de bestaande portal via de opdrachtenwachtrij. De actieve portal voorkomt een tweede AP-start, terwijl de tag bij een volgende aanbieding weer mag antwoorden.
- **Android en iPhone delen de aanraakplek.** De ontgrendelde Galaxy A54 met Android 14 heeft via WSC verbinding gemaakt. Op dit toestel lukte de URI-proef ontgrendeld, terwijl bij de twee vergrendelde proeven geen volledige uitlezing werd gezien. De iPhone XR las in E02 het WSC-record zonder zichtbaar wifi-aanbod en startte in E04 het AP. Bij de laatste proef bleef Wallet dicht. De bedoelde iPhone-route is aanraken, daarna de wifi-QR naast de antenne scannen. De afdruk moet bij de actieve SSID en beveiliging passen. Voor het huidige open profiel is het payloadformaat `WIFI:T:nopass;S:OradioAP;;`. Bij een afzonderlijke proef met OradioAP al actief en de iPhone XR nog niet verbonden, toonde de Camera-app na het scannen van de bestaande netwerk-QR een wifi-aanbod. Na één tik verbond de iPhone met OradioAP en opende de webinterface. Ook de volledige proef slaagde. Olaf had het bekende OradioAP-profiel van de iPhone XR verwijderd en begon met OradioAP uit. Eén NFC-aanbieding startte OradioAP terwijl Wallet gesloten bleef. Daarna scande Olaf de bestaande wifi-QR met de Camera-app. Na één tik op de wifi-melding verbond de iPhone en opende de webinterface vanzelf. Directe logcontrole via SSH op de Pi bevestigt voor deze proef op 27 december 2026: RF-veld om 18:27:45,257, volledige NDEF-uitlezing en `TOUCH_CONNECT` om 18:27:45,412, portal actief om 18:27:46,182, een client gezien om 18:28:08,004 en de eerste portal-keepalive om 18:28:16,171. De Stop-opdracht sloot het AP normaal af en de WebService ging om 18:28:46,137 terug naar idle. De NFC- en Oradio-log tonen in deze proef geen fout of timeout. De service meldde active/running en NRestarts=0 bij controle.

### Tijdelijke keuzes en verbeterpunten voor productie

| Keuze of beperking | Reden en wat nog moet worden gemeten of uitgewerkt |
|---|---|
| Eerst gecombineerd Poll/Listen, bij een afgewezen Poll-target tijdelijk Listen-only | Direct gecombineerd herstarten bleef de Galaxy als Poll-target zien. Bij 2,5 s waren meerdere aanrakingen nodig. Met 4 s slaagde één aanbieding van 5 s. Een kaart binnen het exclusieve venster kan moeten wachten. Meet de eerste-aanraaklatentie en kaartlatentie op meerdere toestellen en antenneposities voordat het venster wordt veranderd of de modus standaard aangaat. |
| Maximaal twee extra I²C-schrijfpogingen met 10 ms pauze bij terugschakelen | Bij het verlopen van het venster trad op de Pi een NACK op die past bij standby. De nieuwere proef herstelde met één herpoging. Dit is geen herhaling van de gehele RF-uitwisseling. Tel herpogingen en herstel op langere duur en onder foutcondities. Schrijf geen Elechouse-PMU-waarden naar het NXP-board en schakel standby niet op basis van deze ene afwijking uit. |
| Korte ISO-DEP-APDU's en een drie-secondenbegrenzing voor een stagnerende sessie | Voldoende voor de huidige URI en het open WSC-record. Telefoons kunnen tijdens één aanbieding slapen, heractiveren of dezelfde bytes opnieuw lezen. Houd kredietbeheer en volledige byte-dekking apart. Leg betere link-state-metingen naast de time-outs voordat de grenzen worden afgestemd of meer recordtypen worden ondersteund. |
| Open AP en profielcontrole bij het kiezen van de reader | De huidige WifiService maakt OradioAP open aan en de proef leest geen wachtwoord. Het profiel is een momentopname voor die reader. Voor een volgende beveiligingsvariant moeten de bronconfiguratie, Wi-Fi-QR en WSC-payload samen worden uitgewerkt en per telefoon worden getest. Herlees het profiel of invalideer de momentopname als instellingen tijdens de dienst kunnen wijzigen. |
| Portalstart behoudt het bestaande afspeelgedrag | Bij openen kan de bestaande portal de muziek pauzeren. Een muziekkaart neemt het gewone afspeelpad en mag OradioAP niet starten. Controleer dit bij herhaalde kaart- en telefoonaanbiedingen. Meet Wallet apart met de iPhone en noteer schermstatus en AP-uitkomst. Eén geslaagde proef met Wallet dicht sluit incidentele activatie niet uit. |
| Testlogs en systemd-herstarts | De NFC-log is append-only en kan oude runs bevatten. Gebruik de recente `READY`-tijd, en `grep -a` wanneer grep de log als binair aanmerkt. Overweeg logrotatie vóór een duurtest. systemd kan korte reeksen geplande herstarts begrenzen. Controleer de huidige status vóór nog een herstart, en wis de teller uitsluitend voor een bewuste, bevestigde startlimiet of geplande testherstart. Onderzoek een echte opstartfout via de status en het journal. |

### Waar de volgende hardwareproef begint

De losse QR-proef en de volledige iPhone-proef zijn geslaagd. Na afsluiten van de portal is de eerstvolgende praktische controle een tijdelijke afdruk naast de NFC-aanraakplek. Controleer of de iPhone-camera de wifi-QR op die plek makkelijk kan lezen voordat de definitieve sticker wordt gemaakt. Houd die plaatsingsproef gescheiden van de latere betrouwbaarheidsmeting. Gebruik voor E05 de al vastgelegde aantallen en acceptatiegrenzen, inclusief Wallet, muziekkaarten, duurtest en standby-verbruik. Meet de fysieke aanraking tot wifi-verbinding en portalopening afzonderlijk van de interne NFC- en AP-timestamps.

Bij de voorbereiding van de plaatsingsproef op 27 december opende Wallet onverwacht op de iPhone XR toen Olaf hem bij de antenne hield. De Pi draaide `63b4e27`. Om 18:37:28 registreerde de NFC-log één korte Listen-activatie zonder APDU-uitwisseling. Daarna volgden drie Listen-vensters na Poll-detectie, zonder volledige NDEF-uitlezing of `TOUCH_CONNECT`. Elk venster keerde na één I²C-herpoging terug naar gecombineerde discovery. De Oradio-log toont geen AP-startaanvraag in dat tijdvenster. De recente NFC-proef die om 18:27:45 wel een AP startte is een afzonderlijke aanbieding. NXP beschrijft actieve polling als mogelijke trigger voor Wallet. De Pi-log kan de exacte iOS-trigger niet vaststellen. Beoordeel dit als een open punt voor de iPhone-aanraakroute en test de fysieke QR-plaatsing apart met handmatige AP-start.

### iPhone XR · herhaalde aanbiedingen, Wallet en Camera

Op 27 december registreerde de Pi tussen 18:40:01 en 18:42:16 zeven succesvolle NFC-uitlezingen die ieder een AP-start opleverden. De tijd van eerste veldmelding tot volledige WSC-uitlezing was per geslaagde poging 92–124 ms. De portal meldde zich actief 0,58–0,79 s na de AP-aanvraag. De AP-sessies sloten in de log normaal. Bij controle stond het AP uit en was de dienst active/running met NRestarts=0. Er is geen AP-startfout of crash gezien in dit tijdvenster.

Olaf meldde twee Wallet-openingen bij de gemengde reeks met ontgrendelde en vergrendelde iPhone, gevolgd door succesvolle AP-starts. De NFC-log bevat geen markeringen voor de mislukte fysieke aanbiedingen, de schermstatus of de Camera-app. De zeven voltooide uitlezingen zijn dus geen noemer voor het slagingspercentage en zijn niet per schermstatus toe te wijzen. De eerder vastgelegde mislukte reeks om 18:37 kwam tot een korte Listen-activatie en afzonderlijke Poll-handoffs, zonder NDEF-read of AP-aanvraag. Beschouw het aanraakgedrag daarom als wisselend, met de zichtbare afwijking vóór de AP-start.

[NXP noemt actieve polling als mogelijke trigger voor Wallet](https://community.nxp.com/t5/NFC/Card-emulation-on-PN7160/m-p/1458104). [Apple documenteert dat NFC-achtergrondlezen niet beschikbaar kan zijn terwijl Camera of Apple Pay Wallet in gebruik is](https://developer.apple.com/documentation/corenfc/adding-support-for-background-tag-reading). Dit komt overeen met Olafs waarneming dat NFC geen AP start als Camera al open is. Het betekent voor de bediening dat de gebruiker eerst aanraakt met Camera gesloten, op de AP-bevestiging wacht en dan Camera opent voor de QR-code. Lange druk op Play en daarna QR is de bestaande terugval als NFC niet lukt of Camera al in gebruik is.

Voor gerichte diagnose eerst dezelfde iPhone XR, scherm aan, zelfde positie en vaste aanbiedingstijd. Vergelijk E04 gecombineerd Poll/Listen met de bestaande E03-proef die hetzelfde WSC-record in uitsluitend Listen aanbiedt. Log per aanbieding vooraf tijd en schermstatus en noteer Wallet en AP-start apart. Dit is nodig om te bepalen of de gecombineerde actieve Poll-fase het verschil maakt. Lukt het in Listen-only consistenter, onderzoek een schema dat Listen meer gelegenheid geeft en meet tegelijk kaartdetectie, eerste-aanraaklatentie en energieverbruik. De huidige 4 s handoff na een afgewezen Poll-target kan Wallet-activering die al in Poll plaatsvond niet voorkomen. Verleng dat venster niet op basis van deze log alleen.

De eerste gecontroleerde E03-vergelijkingsproef op 27 december slaagde in Listen-only. De Pi draaide de tijdelijke `tools/e03.py`-launcher met het open WSC-record. De iPhone XR was ontgrendeld, Camera en Wallet waren gesloten en Olaf bood hem één keer aan. Wallet bleef dicht en OradioAP startte. De log toont eerste veldmelding om 18:47:20,696 CET, volledige NDEF-uitlezing 122 ms later, één AP-aanvraag en portal actief 0,746 s na die aanvraag volgens E03. De APDU's eindigden met status 9000. Discovery hervatte normaal. In het gecontroleerde deel van de log waren geen NFC-time-outs, herstelpogingen of AP-startfouten. Bij controle stond het AP nog aan en draaide de tijdelijke service zonder herstart. Deze ene proef ondersteunt verdere vergelijking met gemengde Poll/Listen, maar bepaalt nog geen Wallet- of slagingspercentage. Na herstel om 18:48 liep de gewone `oradio_control.py` weer, zonder E03-override. De NFC-worker meldde om 18:48:56,029 CET `READY` met `combined: true`. OradioAP was uit.  Bij de kaartproef na herstel meldde de worker om 18:49:34,017 CET één `CARD` op de eerste poging (cachehit). Oradio startte de gekoppelde selectie `Pop60s` om 18:49:34,068. Een latere presence-READ time-out werd gevolgd door `RF_DISCOVERY` en `REMOVED`. Er volgde geen `TOUCH_CONNECT` en OradioAP bleef uit.

De controleaanbieding na terugkeer naar E04 om 18:50 op 27 december slaagde in de NFC- en AP-keten, maar Olaf zag Wallet opengaan. Het was dezelfde ontgrendelde iPhone XR met Camera en Wallet aanvankelijk dicht. Het NDEF-record was na 101 ms vanaf de eerste gelogde veldmelding volledig doorgegeven, tegenover 122 ms in E03 Listen-only. Gemeten tussen `Starting WebService` en `WebService active is acknowledged` in dezelfde Oradio-log registreerden we 0,662 s in E04 en 0,699 s in E03. De E03-worker meldde afzonderlijk 0,746 s via zijn eigen meting. In de E04-aanbieding was er directe Listen-activatie, zonder een gelogd afzonderlijk Listen-venster, en alle APDU's kregen status 9000. Dat sluit actieve Poll-cycli in het gecombineerde profiel vóór de gelogde activatie niet uit. De Pi-log kan niet tonen op welk moment Wallet opende. QR is niet gescand. Eén vergelijkingspaar laat zien dat een geslaagde WSC-uitlezing en AP-start met een Wallet-opening kunnen samengaan. Het ondersteunt het onderzoeken van de rol van Poll, zonder een exacte oorzaak of een betrouwbaarheidspercentage vast te stellen.

### NXP-advies over Wallet, opnieuw gecontroleerd

In de eerdere chat *Aanpak NFC smartphone verbinden* ging het om dezelfde [NXP-forumdiscussie](https://community.nxp.com/t5/NFC/Card-emulation-on-PN7160/m-p/1458104). NXP TechSupport gaf op 28 juni 2022 namens R&D aan dat bij Card Emulation de actieve polling helemaal uit moet. In de NXP Linux-stack is de instelling daarvoor `POLLING_TECH_MASK = 0x00`. NXP noemde het uitgezonden NFC-A-commando REQA als voorbeeld van een Wallet-trigger. De oorspronkelijke melder bevestigde dat de instelling het probleem op zijn iPhone X met iOS 15.5 verhielp.

Oradio gebruikt directe NCI-commando’s via I²C. Het functionele equivalent is `RF_DISCOVER_CMD` met uitsluitend NFC-A Passive Listen (0x80) en zonder NFC-A Passive Poll (0x00). E03 gebruikt dat profiel al. Het normale E04-profiel bevat beide rollen. De klaargezette Listen-first-variant verkort de blootstelling aan Poll, maar houdt korte Poll-perioden voor de passieve muziekkaarten. Daarmee is die variant geen toepassing van de volledige NXP-oplossing. Voor de volgende ontwerpkeuze is het onderscheid belangrijk: uitsluitend Listen biedt de door NXP aanbevolen configuratie, terwijl passieve Type 2-muziekkaarten een Poll-periode nodig houden. Een expliciete moduswissel kan beide functies scheiden. Een tijdschema met Poll blijft een experiment waarbij Wallet kan openen.

### iPhone-configuratiekaart

De afzonderlijke kaartroute gebruikt een NFC Forum Type 2-tag, zoals een NTAG213, met precies één **NDEF Text-record** in UTF-8. Schrijf als tekst:

```text
oradio:v1:card:function:start_oradioap
```

Deze vaste actie gaat na de bestaande USB-mount- en bibliotheekcontrole rechtstreeks naar de normale AP-start. Ze heeft geen afspeelbinding in `music_cards.json` nodig en werkt ook met Android Touch & Connect uit. Een actieve portal wordt niet opnieuw gestart. Normale kaarten behouden de bestaande afspeelroute. Android behoudt zijn eigen NFC-wifirecord en AP-aanvraag.

Gebruik de bestaande wifi-QR op dezelfde kaart voor open OradioAP. De tekst onder die QR is `WIFI:T:nopass;S:OradioAP;;`. Zet op de voorkant **1. Houd deze kaart bij Oradio. 2. Wacht op de bevestiging en scan de QR. 3. Tik op Verbinden.** Hiermee hoeft de iPhone niet bij de NFC-antenne te komen. Programmeer de tag als Text, niet als URL.

De fysieke NTAG213-configuratiekaart slaagde op 28 december met de tijdelijke kaartpatch. De Pi las de code bij de eerste aanbieding rechtstreeks van de tag en logde de kaart als AP-bron om 09:44:38,741 CET. De portal was 0,685 s later actief. Olaf bevestigde één tik op de QR-wifimelding, gevolgd door verbinding en automatische opening van de webinterface op de iPhone XR. De Pi zag een verbonden client om 09:45:23,544 en de eerste portal-keepalive om 09:45:28,248. Deze tijden meten geen QR-scanlatentie, omdat de fysieke scan niet is getimestamped.

De Pi bevestigde de terugkeer naar kaartbediening. De portal ging om 09:46:24,974 CET naar idle. De NFC-log registreerde daarna twee presentaties van dezelfde jaren-zestigkaart, gescheiden door REMOVED. Oradio startte in beide gevallen Pop60s. Er volgde geen nieuwe AP-start en OradioAP stond bij controle uit.


## E04-momentopname op 28 december 2026

De Pi draaide `63b4e27` met de tijdelijke kaartpatch in `Main/music_card_config.py` en `Main/oradio_control.py`. Bij de afsluitende controle was `oradio.service` actief met de NFC-drop-ins `95-nfc-demo.conf` en `96-nfc-touch-connect.conf`. Dit is de gecombineerde E04-modus met de 4 s Listen-handoff en de begrensde NACK-herhaling. Het werk in Git staat in `aab79ba`, inclusief de optionele Listen-first-variant. De bijbehorende `97-nfc-listen-first.conf` was op de Pi niet geladen. Laat die optie uit bij een herhaling van deze proeven.

| Route | Vastgelegd resultaat |
|---|---|
| Muziekkaart | Na het sluiten van de portal startte de kaart Pop60s. OradioAP bleef uit. |
| iPhone XR | De NTAG213-configuratiekaart startte OradioAP. Daarna verbond de iPhone na één tik op de wifi-QR-melding en opende de portal vanzelf. |
| Galaxy A54 5G | De NFC-log registreerde `TOUCH_CONNECT` om 18:21:07 CET. De Pi meldde OradioAP circa 2 s later actief. Na bevestiging van het NFC-aanbod toonde de Galaxy *Unable to connect to network*. Handmatig verbinden via het wifi-menu lukte. De Pi zag om 18:21:40 een client en om 18:21:49 portalverkeer. Bij de vervolgproef met actief AP moest de gebruiker opnieuw aangeven dat de webpagina moest openen. De telefoon was rond deze proef bezig met een update. |

### Open punten

- **Android na de update.** Noteer de Android- en One UI-versie. Vergeet OradioAP voor elke proef en bied de ontgrendelde Galaxy één keer 5 s aan. Test eerst met OradioAP al actief en daarna met OradioAP uit. Noteer afzonderlijk de NFC-melding, de bevestiging, de wifi-verbinding en of de portal vanzelf opent of een extra tik vraagt. Vergelijk met `TOUCH_CONNECT`, AP-activatie en clientassociatie. De huidige log bevat geen tijdstip van de tik of oorzaak van de Android-fout.
- **Herhaalbaarheid op hardware.** Meet bij latere Android-optimalisaties de eerste aanbieding en de reactietijd van muziekkaarten, ook direct na het sluiten van de portal. Test de optionele Listen-first-variant afzonderlijk voordat die aan gaat.
- **iPhone-kaart in dagelijks gebruik.** Controleer de scanbaarheid van de definitieve gedrukte QR-code. Wisselende Wallet-activering bij rechtstreeks aanbieden van de iPhone blijft een open onderzoekspunt buiten de kaartroute.
