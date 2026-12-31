# SWUpdate voor Oradio4

Stand: 31 december 2026. Dit document beschrijft hoe een Oradio4 als image wordt gebouwd en bijgewerkt, wat bewezen is, en welke werkpakketten nog open staan. Elk werkpakket heeft een eigen issue; de voortgang staat daar, niet hier.

## Stand van zaken

- Een Oradio4 krijgt één image met twee systeemkopieën (slot A en B). Een update is één ondertekend bestand (`.swu`) dat het andere slot in zijn geheel vervangt. De Oradio start het nieuwe slot eenmalig op proef en valt vanzelf terug als het niet goed draait.
- GitHub Actions bouwt image en `.swu` in 6 tot 8 minuten (#46, gemerged met #47). De nieuwste `main` staat altijd op een vaste pagina onder *Releases* (#68).
- Op een 3A+ en een Zero 2 W werken bijwerken, goedkeuren en terugvallen na een crash. Dezelfde image doorstaat op beide borden de functionele test (39 van 39 controles).
- Stroomuitval tijdens een update is op beide borden getest: de Oradio startte altijd weer zonder hulp (#48).
- Nog te bewijzen: het publiceren bij een release, en een kaart van 16 GB. Ook moet een tester `main` nog volledig functioneel testen, op beide borden en met webradio; dat moet vóór de eerste pre-release (zie #77).
- Er staan geen Oradio4's in het veld en er is nog geen release, dus er hoeft niets gemigreerd te worden. **Na de eerste uitlevering ligt de kaartindeling vast:** een update verandert de partities niet.

## Keuzes

Welke updatemethodes zijn vergeleken, en waarom het deze werd, staat in [Afwegingen voor de Oradio4 updatemethode](<Afwegingen voor de Oradio4 updatemethode.md>).

| Onderwerp                            | Keuze                                                                     | Waarom                                                                                                    | Status                               |
| ------------------------------------ | ------------------------------------------------------------------------- | --------------------------------------------------------------------------------------------------------- | ------------------------------------ |
| Release                              | Eén ondertekend image; een update vervangt het andere slot in zijn geheel | Elke Oradio op een release is gelijk, terugvallen kan, bestand tegen stroomuitval (getest, W2)            | Beslist                              |
| Hardware                             | Raspberry Pi 3A+ en Zero 2 W, ook op Oradio3-hardware                     | De 3A+ is de komende maanden out of stock. De Zero 2 W heeft vrijwel dezelfde chip en is wel beschikbaar. | Beslist                              |
| Updater                              | SWUpdate uit Debian, als losse aanroep; de daemon blijft uit              | Ondertekening en hardwarecontrole zitten erin                                                             | Beslist                              |
| Wisselen tussen slots                | Tryboot van de Pi-firmware, zonder U-Boot                                 | Eenvoudig. Een eenmalige vlag: elke reset valt terug op het vastgelegde slot                              | Beslist                              |
| Kernel                               | `autoboot.txt` met een bootpartitie per slot                              | Een nieuwe kernel komt met een release mee en kan net zo terugvallen. Alleen de firmware op p1 is gedeeld | Gebouwd en getest                    |
| Slotgrootte                          | 5 GB; het systeem gebruikt 927 MB, ongeveer 18%                           | Ruimte voor groei; de bouw waarschuwt bij 50% en stopt bij 75%                                            | Gebouwd en getest                    |
| Kaart                                | 32 GB, minimaal 16 GB                                                     | Laat ongeveer 19 GB over voor `/data`, of 4 GB bij 16 GB                                                  | Gebouwd; 32 GB getest                |
| Vastleggen                           | Nieuw bestand schrijven, `sync`, hernoemen                                | Overschrijven op FAT kan bij stroomuitval het opstarten breken                                            | Gebouwd en getest                    |
| Image bouwen                         | `oradio_install.sh` in een arm64-chroot, op een vaste bronimage           | Een referentie-Pi is niet reproduceerbaar; geen tweede installatie om te onderhouden                      | Gebouwd en getest                    |
| Inhoud van de image                  | Alleen wat op de Oradio draait                                            | Geen ontwikkeltools, tests of documenten bij de klant                                                     | Beslist, zie W5                      |
| Installatiescripts                   | Worden bouwscripts                                                        | Op de Oradio wordt niets meer geïnstalleerd                                                               | Beslist, zie W12                     |
| Ondertekening                        | Sleutel buiten de repository, certificaat in de image                     | Alleen eigen pakketten worden geïnstalleerd                                                               | Beslist, zie W7                      |
| Gezond, versies, hardware-identiteit | Zie W3 en W4                                                              | -                                                                                                         | Voorstel                             |
| Levering                             | Usb-stick en internet, daarna hetzelfde pad                               | Eén route en één set controles                                                                            | Usb beslist, internet voorstel (W10) |

## Werkpakketten

Van boven naar beneden in de voorgestelde volgorde. "Voor release" betekent: nodig voordat de eerste Oradio4 naar een klant gaat.

| Nr  | Werkpakket                                       | Issue | Voor release | Wacht op                    |
| --- | ------------------------------------------------ | ----- | ------------ | --------------------------- |
| W1  | Automatisch bouwen (klaar, op publiceren na)     | #46   | Ja           | -                           |
| W2  | Stroomuitval en Zero 2 W testen (afgerond)       | #48   | Ja           | W1                          |
| W3  | Alleen een gezonde versie goedkeuren             | #49   | Ja           | W1                          |
| W4  | Oude, afgekeurde en verkeerde pakketten weigeren | #50   | Ja           | W1                          |
| W5  | Alleen in de image wat op de Oradio draait       | #14   | Ja           | W1                          |
| W6  | Pakketversies vastzetten                         | #51   | Ja           | W1                          |
| W7  | Security                                         | #52   | Ja           | W1                          |
| W8  | De image controleren in `oradiotest`             | #53   | Ja           | W4                          |
| W9  | Bijwerken met een usb-stick                      | #3    | Ja           | W3, W4                      |
| W10 | Bijwerken via internet en status naar RMS        | #54   | Besluit team | W3, W4                      |
| W11 | Code snel op een testbord zetten                 | #55   | Nee          | W1                          |
| W12 | Oude bouwwijze verwijderen                       | #44   | Nee          | W1, W2, W9 of W10, W11, W16 |
| W13 | MPD-bibliotheek bewaren na een update (afgerond) | #56   | Nee          | W1                          |
| W14 | Logging naar het journal                         | #57   | Nee          | W1                          |
| W15 | Kaartindeling controleren                        | #58   | Ja           | W5, W6                      |
| W16 | Functionele test voor updaten en terugvallen     | #78   | Ja           | W3, W4                      |

### W1 · Automatisch bouwen afronden (#46)

- Getest op een 3A+ en een Zero 2 W; zie *Wat is bewezen*.
- Gemerged op 31 december 2026 (#47). Testbouwen heten nu naar hun runnummer, en `main` heeft een vaste pagina (#68).
- Nog te doen: bij de eerste pre-release controleren of de bestanden bij de release komen. Die stap (*publish*) heeft nog nooit gedraaid. De vergelijkbare stap voor de vaste pagina werkt.

### W2 · Stroomuitval en Zero 2 W testen (#48)

Afgerond op 30 december 2026. De Oradio startte na elke stroomuitval zonder hulp, in het juiste slot, en de Zero 2 W werkt even goed als de 3A+. De resultaten staan in *Wat is bewezen* en in #48.

Niet getest: stroomuitval tijdens het downloaden (hoort bij W10) en een kaart van 16 GB (hoort bij W15).

### W3 · Alleen een gezonde versie goedkeuren (#49)

- Nu: de service draait 30 s met dezelfde PID. Voorstel: na 5 minuten draait `oradio.service`, is hooguit 3 keer herstart, en antwoordt MPD.
- Voorstel: een hardware-watchdog van 15 s. Nu vangt alleen `kernel_watchdog_timeout=60` een vastloper tijdens het opstarten op.
- Later scherper te maken met `WatchdogSec` en `sd_notify` in `oradio.service` (#60).
- Twee kleine verbeteringen in het updatelog, gevonden bij W2: melden dat een installatie door stroomuitval is afgebroken, en `FALLBACK` niet twee keer melden als de stroom vlak na het terugvallen weer uitvalt.

### W4 · Oude, afgekeurde en verkeerde pakketten weigeren (#50)

- Nu wordt een oudere versie geaccepteerd en een afgekeurde versie niet onthouden, en staat de hardware vast op `oradio-ab:1.0`.
- Straks: alleen nieuwere versies, een afgekeurde versie niet opnieuw installeren (`failed_version`), en `/etc/hwrevision` uit `/proc/device-tree/model`.
- Elk pakket geldt voor de 3A+ én de Zero 2 W. Vergelijk het model zonder de revisie, anders weigert een latere serie van dezelfde Pi elke update.
- De controle kijkt alleen naar de Pi en laat dus ook Oradio3-hardware toe. Dat moet zo blijven. Krijgt Oradio4 een andere printplaat, dan moet de software die zelf herkennen.
- Een versie met punten is een release: alleen een nieuwere wordt geaccepteerd. Een versie zonder punten (het runnummer) is een testbouw: een gewone Oradio weigert die altijd, een testbord accepteert hem altijd. Vergelijk ze nooit als getal, want bouw `12` lijkt dan nieuwer dan release `1.2.3`.

### W5 · Alleen in de image wat op de Oradio draait (#14)

- Besloten: alleen `Main`, `webapp`, `system_sounds`, `constants.env` en `LICENSE`. Nu gaan ook `tools`, `module_test`, `install_resources` en losse bestanden mee.
- Controleer eerst of tijdens gebruik nog iets uit `tools` of `install_resources` wordt gelezen. RMS start in elk geval `tools/USB_sync.sh`.
- `USB_sync.sh` installeert zelf pakketten, zoals `rclone`. Die komen in de image, of het script verdwijnt van de Oradio. Hangt samen met #1 en #2.
- De imagebouw krijgt één lijst van wat blijft, met een CI-controle. Tijdens de bouw zijn de andere bestanden nog wel nodig.
- `USB_Muziek2pdf.sh` en `pkg-helper.sh` blijven in `tools/`: de acceptatietest gebruikt ze op de testcomputer (HND-05). In de image hoeven ze niet; `pkg-helper.sh` alleen als `USB_sync.sh` op de Oradio blijft.

### W6 · Pakketversies vastzetten (#51)

- De bronimage ligt vast met een SHA256, apt- en pip-pakketten nog niet. Twee bouwen van dezelfde tag kunnen dus verschillen.
- Neem mee uit de codereview (S1, S3, I2): `uv` vastzetten en twee ongebruikte pip-pakketten verwijderen. De controle in `install-oradio.sh` importeert die twee nu nog.

### W7 · Security (#52)

- Een nieuwe ondertekensleutel met beperkte toegang. Nu kan iedereen met schrijfrechten een pakket ondertekenen. Twee certificaten in de image maken het mogelijk een sleutel later te vervangen.
- Het wachtwoord van `pi`, dat nu op elke image gelijk is, toegang met SSH, `sudo` zonder wachtwoord, en de API-sleutels.

### W8 · De image controleren in `oradiotest` (#53)

- SYS-03: de Oradio draait precies zijn release, zowel de software als de image.
- Slots en `/data` aanwezig en gekoppeld, geen mislukte update, genoeg ruimte op `/data`.

### W9 · Bijwerken met een usb-stick (#3)

- `ab-update usb` werkt met de hand op een 3A+ met Oradio, ook als Oradio de stick al op `/media/oradio` heeft gekoppeld.
- `usb-drive.sh` start `oradio4-update.service` zodra er een `.swu` op de stick staat, maar die service bestaat nog niet.
- Ook nodig: een melding aan de luisteraar, en testen met de stick eruit halverwege.

### W10 · Bijwerken via internet en status naar RMS (#54)

- Voorstel: de Oradio leest per kanaal een manifest met versie, URL, grootte, SHA256, hardware en tijdvenster. Hij downloadt met hervatten naar `/data`, controleert, en installeert binnen het tijdvenster als er niets speelt.
- De heartbeat meldt de versie en het laatste resultaat. RMS mag hiervoor aangepast worden.
- **Open vraag:** ondersteunt de RMS-server hervatten? `curl -sI -H "Range: bytes=0-99" URL` moet `HTTP 206` geven. Alternatief: de bestanden bij een GitHub-release.
- **Open vraag:** welk tijdvenster en welke uiterste termijn? Een Oradio die 's nachts uit staat, haalt een nachtvenster nooit.
- **Open vraag:** welke filters om updates uit/in te sluiten, bijvoorbeeld white-/blacklisting op serienummers, groepen op basis van omgeving (development/testen/evaluatie/productie), ...

### W11 · Code snel op een testbord zetten (#55)

Op de image staat geen Git. Voor een kleine wijziging in `Main/` is bouwen en installeren (ongeveer 10 minuten) te traag.

- Met de hand kan het al: kopieer de bestanden via SFTP (WinSCP, FileZilla, Cyberduck of `scp`) en herstart `oradio.service`. Na een update zijn de wijzigingen weg.
- Het script voegt vooral toe dat zichtbaar is dat de Oradio niet meer precies zijn image draait. Het moet ook `module_test/` kunnen kopiëren, want dat gaat met W5 uit de image.

### W12 · Oude bouwwijze verwijderen (#44)

- Besloten; zie *Oude en nieuwe bouwwijze*.
- De installatieblokkade in `tools/install` verdwijnt mee; #4 is daarom gesloten.
- Een Oradio op een gewone kaart moet dan één keer opnieuw geschreven worden: een `.swu` werkt daar niet.
- `tools/RMS_Commands.md` verhuist naar `Documents/`: het is uitleg en geen gereedschap. De updateopdracht erin vervalt; de opdrachten voor `USB_sync.sh` blijven alleen als dat script blijft (W5).

### W13 · MPD-bibliotheek bewaren na een update (#56)

Afgerond op 31 december 2026 (#80). Na een update kent de Oradio de usb-stick nog, zodat muziek van de stick meteen begint.

- Welke stick bij de MPD-database hoort, staat nu in `~/Oradio4/state/mpd_library_stick`. De map `state` blijft bij een update behouden.
- Gooit MPD zijn database weg, bijvoorbeeld na een update met een andere MPD, dan geldt de stick als nieuw en wordt hij opnieuw ingelezen.
- Bij de eerste update naar deze versie wordt de stick nog één keer ingelezen. Daarna onthoudt de Oradio hem zodra er na het inlezen op Play of een preset is gedrukt.
- Getest op een 3A+; op een Zero 2 W nog niet (zie #77).

### W14 · Logging naar het journal (#57)

- Voorstel uit de codereview (A4, O2): een persistent journal op `/data` als enige logopslag, met een vaste maximale grootte (`SystemMaxUse`, `SystemKeepFree`). `SystemKeepFree` houdt ruimte vrij voor een `.swu`.
- Python schrijft via `JournalHandler` met de huidige opmaak van de regel. RMS krijgt tekstexports met de huidige bestandsnamen.
- Te kiezen: één gedeeld budget, of een eigen budget voor Oradio (`LogNamespace`).
- Raakt `oradiotest`, dat nu `oradio.log` leest. Meet eerst hoeveel er per dag geschreven wordt.
- Na stroomuitval kan nu het laatste stuk van `oradio.log` ontbreken.

### W15 · Kaartindeling controleren (#58)

- Een update verandert de partities niet, dus na de eerste uitlevering ligt de indeling vast. Ook de firmware op p1 wordt nooit bijgewerkt.
- Controleer met de image voor de release of elke partitie groot genoeg is, ook voor het journal (W14) en een updatebestand op `/data` (W10).
- Test op een echte kaart van 16 GB en op het type kaart dat meegeleverd wordt.

### W16 · Functionele test voor updaten en terugvallen (#78)

- Updaten en terugvallen zijn met de hand getest (W2). `oradiotest` heeft er nog geen test voor, terwijl elke wijziging volgens onze werkwijze een functionele test hoort te hebben.
- Te testen: een goede update wordt goedgekeurd en behoudt wifi, volume en SSH-sleutel; een vreemde handtekening wordt geweigerd; een versie die crasht valt terug.
- Nodig vóór W12, want daarna is er geen andere manier om bij te werken.

### Buiten dit document

De overige punten uit de [codereview](<../Review Oradio4 opschoning van code en scripts.md>) gaan over code in `Main/` en staan los van SWUpdate: NetworkManager (#61), shellregels (#62), testmenu's (#63), toestandsmachine (#64) en herstellagen (#65).

## Automatisch bouwen

| Start                                                                              | Versie op de Oradio | Bestanden                                                                   |
| ---------------------------------------------------------------------------------- | ------------------- | --------------------------------------------------------------------------- |
| Release of pre-release met tag `vX.Y.Z` op `main`                                  | `X.Y.Z`             | Bij de release                                                              |
| Elke merge naar `main`                                                             | `<runnummer>`       | Vaste pagina *Latest build of main* onder *Releases*, tot de volgende merge |
| Met de hand: *Actions → Build image → Run workflow*, met een branch, tag of commit | `<runnummer>`       | 14 dagen bij de run                                                         |
| Pull request die de bouw zelf wijzigt                                              | `<runnummer>`       | 14 dagen bij de run                                                         |

- **Release:** maak eerst een pre-release. Doe de acceptatietest met die image en haal daarna het vinkje *pre-release* weg. Er wordt dan niet opnieuw gebouwd. `tools/install` kijkt naar de hoogste tag en ziet een pre-release dus meteen als nieuwste.
- **Vaste pagina:** <https://github.com/oradiolabs/Oradio4/releases/tag/main-build>. Bijwerken kan rechtstreeks met `sudo ab-update install https://github.com/oradiolabs/Oradio4/releases/download/main-build/oradio4-main.swu`. Iedereen kan deze bestanden downloaden, ook zonder account (zie W7).
- **Versienaam:** alleen een tag `vX.Y.Z` is een release. De tag `main-build` telt niet mee (#72).
- **Instellingen op GitHub:** secrets `PI_PASSWORD` en `SWU_SIGNING_KEY`, en variable `SWU_SIGNING_CERT`. `PI_PASSWORD` is de hash van het wachtwoord, gemaakt met `openssl passwd -6`.
- **Ondertekenen gebeurt in een aparte stap.** De bouw voert code van de gekozen branch uit als root en krijgt daarom de sleutel niet.

### Bestanden in `tools/build-image`

| Bestand                        | Doet                                                                                                             |
| ------------------------------ | ---------------------------------------------------------------------------------------------------------------- |
| `make-oradio-image.sh`         | Image met Oradio4 erin. `--ref REF`, `--version N`, `--source PAD of URL`, `--bare` (Oradio start niet)          |
| `make-image.sh`                | De eigenlijke imagebouw; zonder Oradio ook los te gebruiken                                                      |
| `install-oradio.sh`            | Draait `oradio_install.sh` in de chroot en vangt af wat een draaiende Pi nodig heeft                             |
| `slim-image.sh`                | Verwijdert overbodige pakketten, met een lijst van onmisbare pakketten                                           |
| `make-swu.sh`                  | Ondertekend updatepakket uit een image. `--fault app`, `boot` of `signature` maakt testpakketten                 |
| `check-swu.sh`                 | Controleert handtekening, versie en SHA256 van een `.swu`                                                        |
| `fetch-base-image.sh`          | Haalt de vaste bronimage op en controleert de SHA256                                                             |
| `get-version.sh`               | Bepaalt versienummer en bestandsnaam voor de workflow                                                            |
| `common.sh`                    | Hulpfuncties                                                                                                     |
| `pi/ab-update`                 | Op de Pi: `status`, `install BESTAND of URL`, `usb`, `commit`, `check`                                           |
| `pi/ab-disk`                   | Eerste start: p6 en p7 maken, rootfs vergroten, SSH-sleutels. Elke start: `/data` en de bewaarde mappen koppelen |
| `pi/ab-check.service`          | Keurt een proefstart goed of af                                                                                  |
| `pi/ab-sound`                  | Maakt eenmalig de volumeregelaars aan als er een DigiAMP+ is                                                     |
| `pi/ab-demo`, `pi/ab-hostname` | Alleen voor borden zonder Oradio                                                                                 |

## Ontwerp

### Partities (MBR)

| Partitie | Grootte | Inhoud                                                                                                         |
| -------- | ------- | -------------------------------------------------------------------------------------------------------------- |
| p1       | 64 MB   | `autoboot.txt`, `bootcode.bin`, `start*.elf`, `fixup*.dat`, lege `config.txt`. Gedeeld, niet dubbel uitgevoerd |
| p2 / p3  | 256 MB  | Boot A / B, met eigen kernel, `config.txt` en `cmdline.txt`                                                    |
| p4       | -       | Omhulsel voor p5 t/m p7                                                                                        |
| p5 / p6  | 5 GB    | Rootfs A / B                                                                                                   |
| p7       | rest    | `/data`                                                                                                        |

De image bevat alleen p1, p2 en p5. p6 en p7 ontstaan bij de eerste start; de eerste update vult slot B (p3 en p6).

### Verloop van een update

1. `ab-update` controleert het actieve slot en roept SWUpdate aan. Die controleert de handtekening (CMS) voordat er iets wordt geschreven.
2. SWUpdate schrijft boot en rootfs rechtstreeks naar het andere slot. Een script in het pakket vergroot de rootfs, past `cmdline.txt` en `fstab` aan en neemt SSH-sleutels en machine-id mee.
3. `reboot "0 tryboot"` start het nieuwe slot eenmalig op proef.
4. De keuring wacht tot de service uit `/etc/oradio-ab/service` 30 s met dezelfde PID draait (maximaal 180 s) en legt het slot dan vast in `autoboot.txt`.
5. Lukt dat niet, dan valt elke gewone herstart terug op het oude slot.

### Vangnetten

| Wat gaat er mis                          | Wie vangt het op                                                     |
| ---------------------------------------- | -------------------------------------------------------------------- |
| Kernel ontbreekt                         | De firmware start zelf opnieuw                                       |
| Rootfs ontbreekt                         | Snelle herstart, vermoedelijk door `panic=10` (oorzaak niet bewezen) |
| Systeem loopt vast tijdens het opstarten | `kernel_watchdog_timeout=60` in `config.txt` van elk slot            |
| Oradio crasht                            | `oradio-crash.service` herstart de Pi; anders de keuring             |

### Blijft behouden op `/data`

De lijst staat in `/etc/oradio-ab/keep`: `/etc/NetworkManager/system-connections`, `/var/lib/mpd`, `/var/lib/alsa`, `/home/pi/Oradio4/logging`, `/home/pi/Oradio4/state` en `/home/pi/.ssh` (SSH-sleutels). Ze staan in `/data/kept` en worden met bind-mounts gekoppeld. Het updatelog staat in `/data/ab/log.txt`.

## Oude en nieuwe bouwwijze

De nieuwe bouwwijze is geen tweede installatie: ze draait hetzelfde `oradio_install.sh` als de oude, alleen op GitHub in plaats van op de Oradio. Er is daardoor bijna geen dubbele code, maar elke wijziging in `oradio_install.sh` moet nu wel op twee manieren werken.

|                                     | Oud                           | Nieuw                                            |
| ----------------------------------- | ----------------------------- | ------------------------------------------------ |
| Startpunt                           | `tools/install`, op de Oradio | `tools/build-image`, op GitHub                   |
| Pakketten, services en instellingen | `oradio_install.sh`           | Hetzelfde `oradio_install.sh`                    |
| Bijwerken                           | Alles opnieuw installeren     | `.swu` in het andere slot, met terugval          |
| Een branch testen                   | Tot een half uur installeren  | 6 tot 8 minuten bouwen en 3,5 minuut installeren |

- **`oradio_install.sh` stopt op iets anders dan Raspberry Pi OS Lite (64-bit)** (#72). De 32-bitversie en de versie met bureaublad lijken te werken, maar geven foutmeldingen in de functionele test.
- **Op een A/B-image weigert `tools/install`:** `logging` is daar een aparte mount, waardoor de oude software verdwijnt en de nieuwe niet op zijn plek komt.
- **`install` op oradiolabs.nl is een losse kopie,** en de updateopdracht van RMS gebruikt die. Verandert `tools/install`, plaats hem dan opnieuw op de site.

**Weg als de oude verdwijnt (W12), ongeveer 1.700 regels:** `tools/install` met de kopie op de site, `cleanup_old_versions.sh`, `rc.local`, en in `oradio_install.sh` het deel voor herstarten en doorgaan (`--continue`). De rest van `oradio_install.sh` en `optimize_boot_time.sh` blijft als bouwscript.

**Voorstel voor de voorwaarden:** er is een eerste pre-release goed gebouwd, stroomuitval en de Zero 2 W zijn getest (W2, gedaan), code komt snel op een testbord (W11), bijwerken kan via usb (W9) of internet (W10), en er is een functionele test voor updaten (W16). Tot die tijd in `tools/install` en `cleanup_old_versions.sh` alleen nog fouten herstellen.

## Wat is bewezen

"Kaal" is een image zonder Oradio, of met Oradio geïnstalleerd maar niet gestart (`--bare`).

- Zonder ster: gedaan met de scripts van vóór de vertaling naar het Engels.
- Met één ster: 29 december 2026, bouw van GitHub, 0.0.2 tot en met 0.0.5. Tot en met 0.0.4 met slots van 4 GB, daarna 5 GB.
- Met twee sterren: 30 december 2026, bouw 0.0.8 van GitHub (commit `858b46a`), slots van 5 GB, op een kaart van 32 GB.

| Test                                                                            | 3A+                                 | Zero 2 W                    |
| ------------------------------------------------------------------------------- | ----------------------------------- | --------------------------- |
| `autoboot.txt` met `tryboot_a_b`, wisselen en vastleggen                        | Ja                                  | Ja                          |
| Terugval bij ontbrekende kernel                                                 | Ja                                  | Ja                          |
| Watchdog bij vastloper, met initramfs                                           | Ja, 1:39                            | Ja, 1:39                    |
| Watchdog bij vastloper, zonder initramfs, kaal                                  | Ja, 1:22                            | Niet getest                 |
| Goede update, kaal                                                              | Ja                                  | Ja                          |
| Update via usb (`ab-update usb`)                                                | Ja, kaal; met Oradio op 30 december | Niet getest                 |
| Image met Oradio start en speelt                                                | Ja *                                | Ja **                       |
| Nieuwe kaart met slots van 5 GB: indeling, en inloggen via de kabel zonder wifi | Ja *                                | Ja **                       |
| Functionele test van `oradiotest`                                               | 39 van 39 **                        | 39 van 39 **                |
| Update van A naar B en terug                                                    | Ja, 3:37 en 3:34 *                  | Ja, 3:21 en 3:24 **         |
| Muziek speelt door tijdens het installeren                                      | Ja *                                | Niet vastgelegd             |
| Wifi en SSH-sleutel behouden                                                    | Ja *                                | Ja **                       |
| Volume behouden                                                                 | Ja *                                | Niet vastgelegd             |
| Geen wifi-wachtwoord achtergebleven in het nieuwe slot                          | Ja *                                | Niet getest                 |
| Vreemde handtekening geweigerd, met Oradio                                      | Ja **                               | Ja **                       |
| Pakket dat niet opstart (`boot.swu`): terugval, met Oradio                      | Ja **                               | Ja **                       |
| Oradio crasht (`app.swu`): terugval                                             | Ja *                                | Ja, na ongeveer 1 minuut ** |
| Nieuwe update na een terugval                                                   | Ja, 3:32 **                         | Ja, 3:24 **                 |
| Onderbroken installatie (Ctrl+C)                                                | Ja, geen schade                     | Ja, geen schade **          |

De tijden bij een update zijn van de start van de installatie tot `APPROVED` in het updatelog. Maten van bouw 0.0.5: `.swu` 335 MB, `.img.xz` 317 MB.

Eerdere functionele tests met een afkeuring, allebei geslaagd bij de herhaling:

- 3A+, bouw 0.0.5: 38 van 39. Bij WEB-02 (wifi instellen via de portal) stond de verbinding niet op tijd in het log.
- Zero 2 W, bouw 0.0.8: 36 van 39, met een usb-hub ertussen. De stick werd niet of te laat herkend (LOG-02, USB-04) en de lichtsensor was niet goed afgedekt (LGT-01). Zonder hub 39 van 39.

Op 31 december 2026 is een 3A+ van bouw 0.0.8 bijgewerkt naar bouw 14, rechtstreeks vanaf de vaste pagina.

Op dezelfde dag is een 3A+ twee keer achter elkaar bijgewerkt met bouw 17 (commit `da44a9c`, #80). Beide updates zijn goedgekeurd, en na de tweede was de usb-stick nog bekend. De functionele test gaf daarna 40 van 40, met de nieuwe controle USB-09. Op Preset 3 stond toen geen webradio, dus de webradiostappen van USB-01 en USB-08 zijn niet getest (#81).

### Stroomuitval tijdens een update

De stekker is er met de hand uitgetrokken. De Oradio startte elke keer zonder hulp, in het juiste slot.

| Moment                                                                | 3A+    | Zero 2 W | Daarna actief   |
| --------------------------------------------------------------------- | ------ | -------- | --------------- |
| Tijdens het schrijven                                                 | 1 keer | 2 keer   | Oude versie     |
| Bij de herstart naar het nieuwe slot                                  | 1 keer | 1 keer   | Oude versie     |
| Tijdens de proefstart                                                 | 1 keer | 1 keer   | Oude versie     |
| Direct na het vastleggen                                              | 1 keer | 1 keer   | Nieuwe versie   |
| Tijdens het steeds opnieuw vastleggen (`ab-update commit` in een lus) | 5 keer | 5 keer   | Dezelfde versie |

## Controles voor de eerste release

De eerste release gaat pas uit als elke controle op een echte 3A+ én een echte Zero 2 W is gedaan.

**Bouwen en inhoud**

- [ ] Een tag geeft vanzelf een image en een `.swu` bij de release (W1).
- [ ] Een vers beschreven kaart doorstaat de functionele test en de acceptatietest (W1, W2).
- [ ] In de image staan geen ontwikkeltools, documenten, tests of `.git` (W5).
- [ ] Tijdens gebruik installeert niets pakketten op de Oradio (W5).
- [ ] De opstarttijd blijft binnen het budget van `optimize_boot_time.sh`.
- [ ] De kaartindeling is gecontroleerd en definitief vastgesteld (W15).

**Bijwerken en terugvallen**

- [ ] Van release A naar B en terug werkt via usb (W9), en via internet als dat bij de release hoort (W10).
- [ ] Instellingen, wifi en logs blijven behouden.
- [ ] Stroom eruit tijdens schrijven, proefstart en vastleggen: de Oradio start altijd. Aangetoond met testbouw 0.0.8 (W2); herhalen met de image voor de release.
- [ ] Een image die niet opstart, vastloopt of waarin Oradio of MPD niet werkt, valt zonder hulp terug (W2, W3) en wordt niet opnieuw geïnstalleerd (W4).
- [ ] Een nieuwe kernel kan terugvallen.

**Weigeren**

- [ ] Een niet of verkeerd ondertekend pakket (W2).
- [ ] Een pakket voor andere hardware (W4).
- [ ] Een oudere versie, tenzij dat bewust is toegestaan (W4).

**Via internet, als dat bij de release hoort (W10)**

- [ ] Stroom eruit tijdens het downloaden: de Oradio start altijd.
- [ ] Een afgebroken download gaat verder, ook na een herstart; een beschadigde wordt weggegooid.
- [ ] Een update start alleen binnen het tijdvenster en als er niets speelt.
- [ ] Bij te weinig ruimte op `/data` begint de download niet en hoort RMS waarom.
- [ ] RMS ziet per Oradio de versie en het laatste resultaat.

## Lokaal bouwen en testen

Werk in WSL2 in een Linux-map, hier `~/abtest`, niet onder `/mnt`. In `~/abtest/keys` staan `swu-private.pem` (nooit in Git) en `swu-cert.pem`. Ontbreken ze, dan maakt het script nieuwe sleutels, en die passen niet bij die op GitHub.

- **Je eigen branch:** laat `--ref main` weg. Dan bouwt het script de laatste commit van de branch waar je op staat. Pushen hoeft niet.
- **macOS:** de bouw gebruikt onderdelen van Linux en werkt daar niet rechtstreeks. Bouw via GitHub; een kaart schrijven en een update installeren kan wel vanaf een Mac.

```
cd ~/abtest
T=/mnt/d/Github/Oradio4/tools/build-image
bash $T/fetch-base-image.sh raspios-lite.img.xz
sudo bash $T/make-oradio-image.sh raspios-lite.img.xz oradio.img --ref main --version 1.0
sudo bash $T/make-swu.sh oradio.img 1.1 good.swu
sudo bash $T/make-swu.sh oradio.img 1.2 app.swu --fault app
python3 -m http.server 8000
```

Schrijf `oradio.img.xz` met Raspberry Pi Imager, zonder aanpassingen. Dan, met het IP-adres van de Oradio:

```
ssh -R 8123:localhost:8000 pi@192.168.2.17
sudo ab-update install http://localhost:8123/good.swu
sudo ab-update status
```

## Valkuilen

**Bouwen**

- **Alleen gecommitte code komt in de image.** De scripts in `tools/build-image` worden wel rechtstreeks uit de werkmap gebruikt.
- **Pakketten horen bij een image.** Maak de `.swu` opnieuw na elke nieuwe image.
- **GitHub verbergt de tekst van een secret overal,** ook midden in een bestandsnaam, en geeft zo'n waarde niet door aan de volgende stap. Daarom staat in `PI_PASSWORD` een hash.
- **Het runnummer loopt door over alle branches.** Tot en met bouw 12 stond er `0.0.` voor. *Re-run* houdt hetzelfde nummer. Hernoem `build-image.yml` niet, want dan begint de teller opnieuw.
- **`rc.local` van Oradio is bewust verwijderd uit de image:** het zou slot A over de hele kaart kunnen laten groeien.
- **`optimize_boot_time.sh` schrijft de `/boot/firmware`-regel in `fstab` met tabs.** Het script in het pakket houdt daar rekening mee.

**Testen op de Oradio**

- **Nieuwe image, nieuwe SSH-sleutel.** Eerst `ssh-keygen -R` met het IP-adres. Na een update blijft de sleutel gelijk.
- **WSL2 vindt `oradio.local` niet.** Gebruik het IP-adres; `ping.exe -4 oradio.local` toont het.
- **Poort 8000 op de Oradio is van de webinterface.** Gebruik voor de SSH-tunnel een andere poort, zoals 8123. Anders start de webinterface niet en herstart Oradio zichzelf.
- **`app.swu` met de echte Oradio-image stuurt een crashmelding naar RMS.** Gebruik `--bare` op losse testborden.
- **`Interface: UNKNOWN` tijdens het installeren is normaal** bij een lokaal bestand. Bij een URL staat er `DOWNLOADER`.
- **Oradio zet de leds op de Pi zelf uit.** Daaraan zie je dus niet of hij aan staat.
- **De Pi heeft geen klok.** Kort na het opstarten springt de tijd dagen vooruit. Meet wachttijden met `/proc/uptime`, niet met `$SECONDS` of `date`.
- **Bij stroom eraf kan de laatste logregel verloren gaan.** In een logbestand staan dan nulbytes. Dat is geen crash.

## Bronnen

- [Raspberry Pi: config.txt, autoboot.txt en A/B-boot](https://www.raspberrypi.com/documentation/computers/config_txt.html)
- [SWUpdate-documentatie (Debian trixie)](https://manpages.debian.org/trixie/swupdate/swupdate.1.en.html)
- [SWUpdate best practice](https://sbabic.github.io/swupdate/swupdate-best-practise.html)
- [Ubuntu: A/B-boot op de Raspberry Pi met tryboot](https://ubuntu.com/hardware/docs/boards/explanations/piboot-ab/)
- [Codereview Oradio4](<../Review Oradio4 opschoning van code en scripts.md>)
