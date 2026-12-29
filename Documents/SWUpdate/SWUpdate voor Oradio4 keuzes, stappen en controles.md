# SWUpdate voor Oradio4: keuzes, stappen en controles

Dec 27, 2026 · @Onno

> Bijgewerkt op 29 december 2026: de keuzes voor de kernel en de imagebouw zijn gemaakt en de open vragen zijn deels beantwoord. Wat er al werkt en wat nog moet, staat in [SWUpdate status en overdracht](<SWUpdate status en overdracht.md>).

## Samenvatting

Oradio4 gaat van installeren op het toestel naar een release als één ondertekend image, met A/B-updates via SWUpdate. Een update schrijft de reservekopie in zijn geheel; de Oradio start die één keer op proef en houdt hem alleen als hij gezond draait. Anders valt hij vanzelf terug op de oude kopie.

Dit lost drie problemen tegelijk op: versies lopen niet meer uiteen, een stroomuitval tijdens een update maakt de Oradio niet stuk, en ontwikkelbestanden komen niet meer op een uitgeleverde Oradio. Het mechanisme is bewezen in het experiment op Oradio3 (branch `swupdate-a`). Er staat nog geen Oradio4 in het veld en er is nog geen release, dus de indeling van de kaart en het updatepad zijn nu nog vrij te kiezen.

De SWUpdate-migratie gaat voor. De punten uit de codereview komen daarna weer aan bod, aangepast aan de nieuwe installatie.

## Uitgangspunten

- **Geen bestaande toestellen.** Er staat geen Oradio4 in het veld en er is nog geen release. Er hoeft niets gemigreerd te worden en Oradio3 speelt geen rol.
- **Hardware.** Oradio4 draait op een Raspberry Pi 3A+ en op een Pi Zero 2 W, op Raspberry Pi OS (Debian 13, trixie).
- **Het experiment op Oradio3 werkt.** Branch `swupdate-a` van de Oradio3-repository bevat het A/B-mechanisme: firmware-tryboot, `ab-boot-switch.sh`, `ab-boot-trial.sh`, `install-swu.sh`, de update-service met path-unit, de watchdog en de update-melding. Drie onderdelen staan niet in die repository: `build-swu.sh`, `swu-slot.sh` en `ab-expand.service`.
- **Hoe nu gebouwd en bijgewerkt wordt.** `tools/install` kloont de hele repository naar `~/Oradio4` en `oradio_install.sh` installeert alles op het toestel. Een update via RMS doet dat opnieuw, met de nieuwste pakketversies van die dag.
- **RMS is aan te passen.** De server kan een manifest en het update-bestand aanbieden, en de heartbeat kan de update-status ontvangen.

## Keuzes en waarom

Negen keuzes liggen vast en zeven zijn een voorstel.

| Onderwerp | Keuze | Waarom | Status |
| --- | --- | --- | --- |
| Release | Eén ondertekend image per release; een update vervangt de reservekopie in zijn geheel | Elke Oradio op een release is identiek, ook na jaren; stroomuitval is veilig; terugvallen kan | Beslist |
| Updater | SWUpdate uit Debian trixie, als losse aanroep (de daemon blijft uit) | Bewezen in het experiment; ondertekening en hardwarecontrole zitten erin | Beslist |
| Wisselen tussen A en B | Firmware-tryboot: een eenmalige vlag, elke reset valt terug op de vastgelegde kopie | Geen U-Boot nodig; bewezen op Oradio3 | Beslist |
| Kernel en firmware | `autoboot.txt` met een bootpartitie per kopie; alleen de firmware op partitie 1 is gedeeld | Een kernel-update kan zo net als de rest terugvallen; getest op een 3A+ en een Zero 2 W | Beslist |
| Kaartindeling | Boot, systeem A, systeem B, data; de hele indeling zit in het image, bij de eerste boot groeit alleen data | Een draaiende kaart opnieuw indelen (`ab-expand`) is het riskantste moment; data houdt instellingen, wifi en logs over updates heen | Voorstel |
| Gezond | Na 5 minuten draait `oradio.service`, is hooguit 3 keer herstart en MPD antwoordt; hardware-watchdog 15 s; `panic=10` | Eenvoudig en zonder aanpassing in Main/; de MPD-controle vangt “draait maar speelt niet” | Voorstel |
| Vastleggen | Nieuw bestand schrijven, `sync`, dan hernoemen | Overschrijven op FAT kan bij stroomuitval het opstarten breken | Voorstel |
| Levering via internet | De Oradio leest een manifest op een vaste URL per kanaal, downloadt met hervatten, en installeert in een tijdvenster als er niets speelt | Geen shellcommando’s van RMS; een gemiste heartbeat kost geen update; een afgebroken download gaat verder | Voorstel |
| Levering via USB | Een stick met een `.swu`; daarna hetzelfde pad als na een download | Eén route en één set controles | Beslist |
| Status naar RMS | De heartbeat meldt de versie en het laatste update-resultaat | RMS ziet of een update aankwam, terugviel of geweigerd werd | Voorstel |
| Versie | De release-tag in `sw-description` en op de Oradio; alleen nieuwere versies, tenzij een ondertekend manifest terugzetten toestaat | Leesbaar in logs en RMS; een oud ondertekend pakket blijft anders geldig | Voorstel |
| Hardware-identiteit | `/etc/hwrevision` bij de eerste boot uit `/proc/device-tree/model` | Geen handmatige stap; één image voor 3A+ en 2W | Voorstel |
| Ondertekening | Sleutel buiten de repository, certificaat in het image | Alleen eigen pakketten worden geïnstalleerd | Beslist |
| Image bouwen | Reproduceerbaar uit een tag, op een vast Raspberry Pi OS-image (SHA256): een chroot met `oradio_install.sh` als bouwstap, op GitHub Actions | Een referentie-Pi is niet reproduceerbaar; versies van apt- en pip-pakketten liggen nog niet vast | Beslist |
| Inhoud van het image | Uit de repository alleen Main/, webapp/, system\_sounds/, constants.env en LICENSE | Geen ontwikkeltools, tests, documenten of .git op een uitgeleverde Oradio | Beslist |
| Installatiescripts | Worden bouwscripts; `tools/install`, de upgradepaden en `cleanup_old_versions.sh` verdwijnen | Op het toestel wordt niets meer geïnstalleerd | Beslist |

## Stappen voor de migratie

Elke stap is een eigen pull request. Stap 1, 2, 4 en 5 zijn gedaan of vervallen, en stap 3, 6 en 12 grotendeels; de tekst is het oorspronkelijke plan, de stand staat erachter.

1. **Experiment compleet maken.** Haal `build-swu.sh`, `swu-slot.sh` en `ab-expand.service` naar de Oradio4-repository, zodat alles van het experiment op één plek staat. *Vervallen: het mechanisme is opnieuw geschreven in `tools/build-image/`.*
2. **Kernel in A/B beslissen.** Test op een 3A+ en een 2W of `autoboot.txt` met een bootpartitie per kopie werkt. Zo niet: tryboot met `os_prefix`. Leg de keuze vast. *Gedaan: `autoboot.txt` werkt op beide borden.*
3. **Kaartindeling vastleggen.** Partities, groottes en welke paden naar data gaan: `~/Oradio4/logging`, de instellingen van Main/, `/etc/NetworkManager/system-connections`, en wat verder tijdens gebruik geschreven wordt. Maak een lijst door op een draaiende Oradio te zoeken naar bestanden die na de installatie nog veranderen. *Grotendeels gedaan: slots van 5 GB, en de bewaarde paden staan in `/etc/oradio-ab/keep`. Alleen `.mpd_library_stick` ontbreekt nog.*
4. **Image-build in de repository.** Eén commando bouwt uit een tag een flashbaar image en een `.swu`: vast basis-image (SHA256), `oradio_install.sh` en `optimize_boot_time.sh` als bouwstap, alleen de in-lijst uit de repository, ondertekend. Kies hier tussen rpi-image-gen en een chroot. *Gedaan met een chroot, op de in-lijst en vaste pakketversies na.*
5. **Datapartitie.** Maak data aan in het image, laat hem bij de eerste boot groeien, en zet de paden uit stap 3 erop (mount of symlink). Haal de vergroting van de systeempartitie uit `rc.local.template`. *Gedaan: `ab-disk` maakt data bij de eerste start aan, en `rc.local` zit niet in het image.*
6. **A/B-mechanisme porten.** `ab-boot-switch.sh`, `ab-boot-trial.sh`, de check- en timeout-units, de watchdog-drop-in en `install-swu.sh`, aangepast aan de keuze uit stap 2. Hernoem `oradio3-*` naar `oradio4-*` (*niet nodig: vervangen door `ab-update` en `ab-check`*); laat `swupdate.service` en `.socket` gemaskeerd. Vastleggen via nieuw bestand, `sync`, hernoemen.
7. **Gezondheidscontrole.** De controle van het experiment plus één MPD-controle.
8. **Update-service en USB.** De update-service met path-unit en de udev-trigger voor een stick; release-tag als versie; `failed_version` blijft; de update-melding.
9. **Hardware-identiteit.** `/etc/hwrevision` bij de eerste boot uit `/proc/device-tree/model`; beide borden in de hardware-compatibility van het pakket.
10. **Manifest en downloader.** RMS biedt per kanaal een manifest aan (versie, URL, grootte, sha256, hardware, tijdvenster). De Oradio leest het bij het opstarten en periodiek met spreiding, downloadt met hervatten naar data, controleert, wacht op het venster en op stilte, en geeft het bestand aan de update-service. Alleen nieuwere versies.
11. **Status naar RMS.** De heartbeat meldt versie en update-status: gedownload, wacht, geïnstalleerd, teruggevallen of geweigerd.
12. **Ondertekening.** Sleutelpaar maken, sleutel buiten de repository bewaren, certificaat in het image, ondertekenen in de build. *Gedaan voor testversies; vóór de eerste klant komt er een nieuwe sleutel (vraag 6).*
13. **SYS-03.** Een check in de acceptatietest dat een Oradio precies zijn release draait (versie en image).
14. **Opruimen.** `tools/install`, de upgradepaden in `oradio_install.sh`, `cleanup_old_versions.sh` en de updatecommando’s in `RMS_Commands.md` (verhuist naar Documents/) weg of aangepast.
15. **Eerste release.** Bouwen uit de tag, alle controles hieronder groen, image en `.swu` bewaren bij de release.

## Controles

De eerste release gaat pas uit als elke controle hieronder op een echte 3A+ én een echte 2W is gedaan.

**Bouwen en inhoud**

- [ ] Eén commando bouwt uit een tag het image en de `.swu`.
- [ ] Een vers geflasht image doorstaat de regressie-, functionele en acceptatietest.
- [ ] In het image staan geen ontwikkeltools, documenten, tests of `.git`; `~/Oradio4` bevat precies de in-lijst.
- [ ] Tijdens gebruik installeert niets pakketten op de Oradio.
- [ ] De opstarttijd blijft binnen het budget van `optimize_boot_time.sh`.

**Updaten en terugvallen**

- [ ] Een update van release A naar B en terug werkt via USB en via internet.
- [ ] Instellingen, wifi en logs blijven na een update behouden.
- [ ] Stroom eruit op meerdere momenten (tijdens het downloaden, het schrijven, de proef-boot en het vastleggen): de Oradio start altijd, op de oude of de nieuwe kopie.
- [ ] Een image dat niet opstart, blijft hangen of waarin `oradio.service` steeds crasht, valt zonder hulp terug, en wordt daarna niet opnieuw geïnstalleerd.
- [ ] Een image waarin MPD niet antwoordt, valt terug.
- [ ] Een kernel- of firmware-update kan terugvallen (volgens de keuze uit stap 2).

**Weigeren**

- [ ] Een niet of verkeerd ondertekend pakket wordt geweigerd.
- [ ] Een pakket voor andere hardware wordt geweigerd.
- [ ] Een oudere versie wordt geweigerd, tenzij een ondertekend manifest het toestaat.

**Levering via internet**

- [ ] Een afgebroken download gaat verder waar hij was, ook na een herstart.
- [ ] Een download die niet klopt (grootte of sha256) wordt weggegooid en opnieuw gehaald.
- [ ] Een update start alleen binnen het tijdvenster en als er niets speelt; de uiterste termijn werkt voor een Oradio die altijd speelt.
- [ ] Te weinig vrije ruimte op data: de download begint niet en RMS hoort waarom.
- [ ] RMS ziet per Oradio de versie en het resultaat van de laatste update.

## Open vragen

Vraag 1, 3 en 7 zijn beantwoord, 2 en 6 deels. Vraag 4 (een proef) en 5 (een beslissing) staan nog open.

1. **Ondersteunen de 3A+ en de Zero 2 W `autoboot.txt`?** *Antwoord: ja, allebei, met `bootcode.bin` en `start*.elf` ook op partitie 1.* De bronnen spreken elkaar tegen: volgens het Raspberry Pi-forum hoort `autoboot.txt` bij de EEPROM-boot van de Pi 4 en later, maar Ubuntu gebruikt het op alle modellen, met `bootcode.bin` op de eerste partitie.
   - *Proef, een halve dag per bord:* een kaart met partitie 1 (FAT) met `autoboot.txt` en `bootcode.bin`, partities 2 en 3 (FAT) met elk een complete boot en een eigen `cmdline.txt` naar root A of root B, en daarna root A en root B. In `autoboot.txt`: `tryboot_a_b=1` en `boot_partition=2`, onder `[tryboot]` `boot_partition=3`.
   - Voer `sudo reboot "0 tryboot"` uit en controleer met `findmnt /` dat root B draait. Trek de stroom eruit: hij moet weer op A starten.
   - Werkt het niet: dezelfde proef met tryboot en `os_prefix` (een kernelmap per kopie).
2. **Werkt één image voor beide borden?** *Deels beantwoord: zonder Oradio wel; met Oradio alleen getest op de 3A+.*
   - *Proef:* flash hetzelfde image op een 3A+ en een 2W en draai op beide de functionele test. Instellingen die per model verschillen gaan in `config.txt` onder `[pi3]` of `[pi02]`.
3. **Hoe groot worden de partities, en wat is de kleinste kaart?** *Antwoord: 5 GB per systeemkopie (nu 18% gevuld) en de rest voor data. Standaard een kaart van 32 GB, minimaal 16 GB.*
   - *Meten:* `sudo du -sxh /` op een gebouwde Oradio. Per systeemkopie dat getal maal 1,5 tot 2. Data: logs plus één gedownloade `.swu` (ongeveer het gecomprimeerde image). De som is de kleinste kaart; spreek af welke kaart jullie inkopen.
4. **Kan de RMS-server een download laten hervatten?**
   - *Proef:* `curl -sI -H "Range: bytes=0-99" <url van een groot bestand>` moet `HTTP 206` en `Accept-Ranges: bytes` geven. Breek daarna een `curl -C - -O <url>` halverwege af en start hem opnieuw. Doe hetzelfde met een GitHub-release-URL als alternatief.
5. **Welk tijdvenster en welke uiterste termijn?**
   - *Beslissing van het team of de PO*, onderbouwd met de heartbeats van test-Oradio’s: wanneer staan ze aan zonder te spelen? Een Oradio die ’s nachts uit staat haalt een nachtvenster nooit; alternatieven zijn installeren bij het opstarten, voordat er muziek speelt, of na een aantal minuten stilte.
6. **Waar staat de ondertekeningssleutel, en wie mag ondertekenen?** *Voorlopig: een secret in GitHub Actions, dus iedereen met schrijfrechten. Dat volstaat niet voor klanten.*
   - *Beslissing:* een geheim in CI (een GitHub Actions-secret in een beschermde omgeving, ondertekenen alleen na goedkeuring), of een sleutel offline bij één of twee personen. In beide gevallen een reservekopie op een veilige plek. Twee certificaten in het image maken het later mogelijk de sleutel te vervangen zonder opnieuw te flashen.
7. **Hoe komt een nieuwe kernel op de Oradio?** *Antwoord: met een release mee, want elke kopie heeft een eigen kernel.*
   - *Volgt uit vraag 1:* zitten kernel en firmware per kopie in A/B, dan komt een nieuwe kernel mee met een release en valt hij net zo terug. Blijft de bootpartitie gedeeld, dan is een aparte, voorzichtige procedure nodig.

## Daarna: de punten uit de codereview

Na de migratie komen de punten uit de [Review Oradio4](https://claude.ai/artifact/3y3AtL4MvgWmB9NJZhk2na) terug, aangepast aan de nieuwe installatie:

- **Versies vastleggen (S1):** het lock-bestand voor pip en het versiebestand voor apt worden onderdeel van de image-build. SYS-03 controleert ze dan ook.
- **Image-manifest (issue 10):** de in-lijst uit stap 4 wordt een bestand met in- en uit-lijst en een CI-controle.
- **Watchdog met READY=1 (S2):** kan het gezondheidscriterium later scherper maken.
- **Logging naar het journal (A4):** het journal persistent op de datapartitie als enige logopslag, in plaats van eigen bestanden naast een vluchtig journal. Houd daarvoor `/etc/machine-id` in beide kopieën gelijk.
- **shellcheck (I1, R2):** op de scripts die na de migratie overblijven.
- **#4, #14 en #44:** opnieuw bekijken; veel ervan vervalt met de image-build.
- **Code in Main/** (NetworkManager, shellregels, testmenu’s, toestandsmachine, herstellagen): staat los van de migratie.

## Bronnen

- Oradio3-repository, branch `swupdate-a`: het A/B-experiment
- [Raspberry Pi: config.txt, autoboot.txt en A/B-boot](https://www.raspberrypi.com/documentation/computers/config_txt.html)
- [Raspberry Pi: software support en rpi-image-gen](https://www.raspberrypi.com/for-industry/software-support/)
- [SWUpdate-documentatie (Debian trixie)](https://manpages.debian.org/trixie/swupdate/swupdate.1.en.html)
- [SWUpdate best practice](https://sbabic.github.io/swupdate/swupdate-best-practise.html)
- [Ubuntu: A/B-boot op de Raspberry Pi met tryboot](https://ubuntu.com/hardware/docs/boards/explanations/piboot-ab/)
- [Raspberry Pi-forum: autoboot.txt en de Zero 2 W](https://forums.raspberrypi.com/viewtopic.php?p=2384887)
- [Review Oradio4: opschoning van code en scripts](https://claude.ai/artifact/3y3AtL4MvgWmB9NJZhk2na)
