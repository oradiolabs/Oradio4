# Oradio4: overdracht naar een nieuwe chat

Stand van 29 december 2026. Plak of voeg dit bestand toe aan het begin van een nieuwe chat.

## Afspraken voor de samenwerking

- Antwoorden in het Nederlands. Issue-, PR- en committeksten in het Engels.
- Repository: `oradiolabs/Oradio4`, lokaal op `D:\Github\Oradio4`. Het Oradio3-experiment staat op `D:\Github\Oradio3 - AB-update` (branch `swupdate-a`).
- Commits, pushes en branches doet alleen de gebruiker. Ook issues en PR's maakt de gebruiker zelf aan, want schrijven naar GitHub geeft 403. Claude levert titel en body aan.
- Overschrijf geen bestanden op het apparaat zonder eerst na te gaan dat ze gelijk zijn aan HEAD. Verwijderen doet de gebruiker.
- Lees de live versie van een document voordat je het bewerkt, want de gebruiker bewerkt tegelijk.
- Fixes voor macOS mogen de tests op de target (de Oradio) niet verzwakken.
- Werkwijze: zie "How we work" in de README.
  - Templates: Change, Bug report, Feature request en Experiment.
  - Issuetypes: Feature, Bug en Task.
  - De ruleset "Protect main" vraagt 1 approval en trekt verouderde reviews in.

## Documenten

| Document | Link | Inhoud |
| --- | --- | --- |
| Review Oradio4 (opschoning) | https://claude.ai/artifact/3y3AtL4MvgWmB9NJZhk2na | Codereview van commit 2bd13b7. Bevindingen R1–R3, C1–C4, A1–A4, S1–S4, O1–O5 en I1–I3, de volgorde en de issueteksten 1–11. |
| SWUpdate voor Oradio4 | https://claude.ai/artifact/HspFRjT1iwq27p4t7KSx2t | Keuzes met waarom en status (beslist, voorstel of open), 15 migratiestappen, controles, open vragen met hoe je ze beantwoordt, en wat daarna terugkomt uit de review. |

## Belangrijkste besluiten

- **Eerst SWUpdate (A/B-updates).** Pas daarna komen de punten uit de review terug, aangepast aan de nieuwe installatie.
- **Geen erfenis.** Er staat geen Oradio4 in het veld en er is nog geen release. Met Oradio3 hoeft nergens rekening gehouden te worden. De kaartindeling en het updatepad zijn dus nog vrij te kiezen, maar moeten vóór de eerste release vastliggen.
- **Hardware:** Raspberry Pi 3A+ en Pi Zero 2 W.
- **Een release is één ondertekend image.** Een update vervangt de reservekopie in zijn geheel. Het mechanisme komt uit het Oradio3-experiment:
  - wisselen tussen de kopieën met firmware-tryboot (partitie 2 = A, partitie 3 = B, via PARTUUID);
  - `panic=10` en een hardware-watchdog van 15 s;
  - gezond = na 5 minuten draait `oradio.service` en is hooguit 3 keer herstart;
  - `failed_version` voorkomt dat een mislukte versie opnieuw wordt geïnstalleerd.
- **Installatiescripts worden bouwscripts.** `tools/install`, de upgradepaden en `cleanup_old_versions.sh` verdwijnen met A/B.
- **Image-inhoud:** alleen Main/, webapp/, system_sounds/, constants.env en LICENSE. Ontwikkeltools blijven eruit:
  - USB_sync.sh, de TTS-scripts, press_during_restart.sh, check_usb_autosuspend.sh en de lint-check;
  - module_test/ en Documents/.
- **Twee kleine verhuizingen en correcties:**
  - `tools/RMS_Commands.md` verhuist naar Documents/.
  - USB_Muziek2pdf.sh hoort bij de acceptatietest en draait op de testcomputer, niet op de Oradio.
- **Levering via internet (voorstel, de gebruiker neigt hiernaar).** De Oradio leest een manifest op een vaste URL:
  - per kanaal, met versie, url, grootte, sha256, hardware en tijdvenster;
  - downloaden met hervatten (`curl -C -`, server moet Range ondersteunen) naar de datapartitie;
  - installeren in het tijdvenster en als er niets speelt;
  - alleen nieuwere versies;
  - de status gaat mee in de heartbeat.

  USB volgt daarna hetzelfde pad. De RMS-server mag hiervoor aangepast worden.
- **Logging (A4, na de migratie, samen met O2).** Voorstel: een persistent journal op de datapartitie als enige logopslag.
  - Een schuivend venster via `SystemMaxUse`, `SystemMaxFileSize` en `SystemKeepFree`. `SystemKeepFree` houdt ruimte vrij voor de `.swu`.
  - Te kiezen: één gedeeld budget, of `LogNamespace=oradio` met een eigen venster.
  - `JournalHandler` met het huidige `LOG_BODY` in het bericht. TRACE wordt een extra veld.
  - Een hulpscript `oradio-log`, en gebruiker `pi` in de groep `systemd-journal`.
  - RMS krijgt tekstexports met de huidige bestandsnamen.
  - Bij A/B moet `/etc/machine-id` in beide kopieën gelijk zijn.
  - Meet eerst het schrijfvolume.

## Nog open

**Keuzes**
- Kernel en firmware in A/B: `autoboot.txt` met een bootpartitie per kopie, of tryboot met `os_prefix`. Nu delen de kopieën de bootpartitie.
- Gereedschap voor de image-build: rpi-image-gen of een chroot.

**Vragen** (hoe je ze beantwoordt staat in het SWUpdate-document)
1. Werkt `autoboot.txt` op de 3A+ en de 2W? De bronnen spreken elkaar tegen, dus dit vraagt een proef.
2. Werkt één image voor beide borden?
3. Hoe groot worden de partities, en wat is de kleinste kaart?
4. Ondersteunt de RMS-server HTTP Range?
5. Welk tijdvenster en welke uiterste termijn?
6. Waar staat de ondertekeningssleutel, en wie mag ondertekenen?
7. Hoe komt een nieuwe kernel op de Oradio? Dit volgt uit vraag 1.

**Nog op te halen uit het Oradio3-experiment**
De gebruiker zou `build-swu.sh`, `swu-slot.sh` en `ab-expand.service` aanleveren. Die staan niet in de Oradio3-repository.

## Stand in GitHub en de repository

- **Gemerged:** #24, #26, #32, #33, #36.
- **Aangemaakt:** #42 (DeferredStarter "started"), #43 (bestandskop), #44 (Oradio3-upgradepaden weg), #45 (web-POST twee keer na een time-out).
- **Bijgewerkt:** #5 is gesloten; #1 en #2 zijn bijgewerkt.
- **Nog niet aangemaakt:**
  - de issueteksten 1–11 uit de review, met #NN-verwijzingen die nog ingevuld moeten worden;
  - het implementatie-issue SWUpdate (zie de bijlage).
- **In #44 nog aan te passen:** daar staat nog dat `cleanup_old_versions.sh` blijft. Dat besluit is gewijzigd: het script vervalt met A/B.
- **Lokale repository:** branch `exp/a-b-update` met twee nieuwe commits van de gebruiker. Claude heeft die in deze chat niet bekeken:
  - `248b47f`: Set oradio.service priority in the unit, not in a skipped drop-in;
  - `a51c946`: Add A/B image and SWUpdate build tools (experiment), in `tools/ab-test/`, met daarin een kopie van het SWUpdate-document.

## Mogelijke volgende stappen

1. De tools in `tools/ab-test/` bekijken naast het SWUpdate-document.
2. De proef voor vraag 1 (`autoboot.txt` of `os_prefix`) op een 3A+ en een 2W.
3. Het implementatie-issue aanmaken, eventueel opgesplitst per stap uit het SWUpdate-document.

## Bijlage: issuetekst SWUpdate-implementatie (laatste versie)

**Title:** `Release Oradio4 as an image with A/B updates (SWUpdate)` (type Feature, template Change)

```markdown
**Problem**
An Oradio4 is made by running the install scripts on a fresh Raspberry Pi OS, and an update runs them again on the Oradio: versions drift, the base OS stays as the card started, a power cut during an update leaves a half-updated Oradio, and development files end up on the Oradio.

**Not in this change**
No change to what Main/ does; no delta updates; no fixing of package versions yet (that follows from the code review).

**Origin**
A/B updates proven in the experiment on Oradio3 (branch swupdate-a). There is no Oradio4 in the field and no release yet, so the card layout can still be chosen freely; after the first release a new layout means reflashing every Oradio.

**Decision**
A release is one signed image; an update replaces the standby root partition as a whole with SWUpdate, and the Oradio keeps the new copy only when it runs healthy. Port the mechanism of the Oradio3 experiment.

**Notes**
- Port from Oradio3 swupdate-a: ab-boot-switch.sh, ab-boot-trial.sh, ab-boot-check.service, ab-boot-timeout.service/.timer, install-swu.sh, the update service/path/script, trigger-update.sh, the watchdog drop-in, Update_melding.wav. Rename oradio3-* to oradio4-*; never swupdate.* (the Debian package owns those names; swupdate.service and .socket stay masked).
- Also bring in what is not in that repository: build-swu.sh, swu-slot.sh, ab-expand.service, and the reference-Pi steps, so the image can be built from this repository.
- A/B switching: firmware tryboot. config.txt points at the committed slot, tryboot.txt and tryboot-cmdline.txt at the slot on trial; slot A is partition 2, slot B partition 3, by PARTUUID; panic=10 in the trial cmdline.
- Healthy, as in the experiment: at ab-boot-timeout (5 min) oradio.service is active and has restarted at most 3 times; a hang is caught by the hardware watchdog (RuntimeWatchdogSec=15). Any reset during a trial returns to the committed slot. A version that failed a trial (failed_version on the boot partition) is not installed again.
- The kernel and firmware live on the shared boot partition, which A/B does not protect: install-swu.sh refuses a package whose modules do not match the kernel. A kernel or firmware update is a separate, careful step; decide how before the first release.
- Card layout: boot, system A, system B, data. New compared with the experiment (which carried logs with KEEP_LOGS): settings, logs (~/Oradio4/logging), NetworkManager connections (/etc/NetworkManager/system-connections) and anything else written at runtime live on data. Slot B (and data) are made on first boot (ab-expand.service); rc.local.template no longer grows the system partition.
- Hardware: Oradio4 on a Pi 3A+ and a Pi Zero 2 W. /etc/hwrevision per board (Oradio3 wrote "Oradio3 1.0"); one image for both if possible, with both revisions in the package's hardware-compatibility list.
- Image build, reproducible: a fixed Raspberry Pi OS image (SHA256). The image takes only Main/, webapp/, system_sounds/, constants.env and LICENSE from the repository; no development tools, documents, tests or .git.
- The install scripts become build scripts: oradio_install.sh and optimize_boot_time.sh run while building the image, not on an Oradio. tools/install, the update paths in oradio_install.sh and cleanup_old_versions.sh go.
- Updates: a USB drive with a .swu (the udev mount handler starts the update service), or RMS downloads it and writes /run/swu_present (the downloader is new; the experiment has only the marker). The Oradio announces the update; the package is signed, the certificate is on the Oradio, the signing key outside the repository.
- SYS-03 checks that an Oradio runs exactly its release (version file and image).

**Done when**
- [ ] One command builds the release image from a tag.
- [ ] A flashed release image passes the regression, functional and acceptance suites on a real Oradio4 3A+ and 2W.
- [ ] An update from release A to B and back works via USB and via RMS; settings, WiFi and logs survive.
- [ ] Power pulled at several moments during an update: the Oradio always starts, on the old or the new copy.
- [ ] A deliberately broken image (does not boot, hangs, or oradio.service keeps crashing) is rolled back to the old copy without help, and is not installed again.
- [ ] An unsigned or wrongly signed package, or one for other hardware or another kernel, is refused.
- [ ] No development tools, documents, test files or .git on the image.
- [ ] Nothing installs packages on the Oradio at runtime.
```

Sinds deze tekst is in het SWUpdate-document een aantal voorstellen bijgekomen. Neem die mee als het issue definitief wordt:
- een kaartindeling die volledig in het image zit, zodat bij de eerste boot alleen de datapartitie groeit;
- vastleggen door een nieuw bestand te schrijven, `sync` en dan hernoemen;
- de release-tag als versie;
- `hwrevision` uitlezen uit de device tree;
- een extra MPD-controle bij "gezond";
- levering via een manifest.
