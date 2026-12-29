# SWUpdate voor Oradio4: status en overdracht

Stand: 29 december 2026. Bedoeld om een nieuwe chat (of collega) direct verder te laten werken.
Lees ook `Documents/SWUpdate/SWUpdate voor Oradio4 keuzes, stappen en controles.md`: dat bevat de keuzes van het team en gaat voor als dit document ervan afwijkt.

## In het kort

- Er is een werkend A/B-updatesysteem voor Oradio4 op Raspberry Pi OS (trixie, 64-bit), zonder U-Boot, met SWUpdate en `tryboot` van de Pi-firmware.
- Op een echte Oradio4 (3A+ met DigiAMP+) werken: image bouwen op de pc, bijwerken terwijl muziek speelt, goedkeuren, en vanzelf terugvallen bij een crash of vastloper.
- De bouw van image en `.swu` in GitHub Actions is geschreven, maar heeft nog niet gedraaid. De eerste keer is bij de pull request van branch `build-image`.
- Daarna: de vijf verschillen met het teamdocument wegwerken, dan automatisch bijwerken via usb.
- Er staan geen Oradio4's in het veld; er hoeft niets gemigreerd te worden.

## Waar staat wat

| Wat | Waar |
|---|---|
| Repository | `D:\Github\Oradio4` (in WSL2: `/mnt/d/Github/Oradio4`), branch `build-image` (eerder `exp/a-b-update`) |
| Bouwscripts | `tools/build-image/` (eerder `tools/ab-test/`, met Nederlandse namen) |
| Automatische bouw | `.github/workflows/build-image.yml`, uitleg in de README onder *Images* |
| Fix voorrang Oradio | commit `248b47f` |
| Werkmap voor lokale bouw | `~/abtest` in WSL2 (niet onder `/mnt`: loop-mounts zijn daar niet betrouwbaar) |
| Sleutels | Lokaal `~/abtest/keys`: `swu-private.pem` (nooit in Git) en `swu-cert.pem`. In GitHub: zie *Automatisch bouwen* |
| Bronimage | Raspberry Pi OS Lite 64-bit van 24 december 2026; URL en SHA256 staan in `tools/build-image/fetch-base-image.sh` |

### Bestanden in `tools/build-image`

| Bestand | Doet |
|---|---|
| `make-oradio-image.sh` | Image met Oradio4 erin. `--ref REF`, `--version N`, `--source PAD of URL`, `--bare` |
| `make-image.sh` | De eigenlijke imagebouw; zonder Oradio ook los te gebruiken |
| `install-oradio.sh` | Draait het ongewijzigde `oradio_install.sh` in een arm64-chroot en vangt af wat een draaiende Pi nodig heeft |
| `slim-image.sh` | Verwijdert overbodige pakketten, met een lijst van onmisbare pakketten |
| `make-swu.sh` | Ondertekend updatepakket uit slot A van een image. `--fault app`, `boot` of `signature` maakt testpakketten |
| `check-swu.sh` | Controleert handtekening, versie en SHA256 van een `.swu` |
| `fetch-base-image.sh` | Haalt het vaste bronimage op en controleert de SHA256 |
| `get-version.sh` | Bepaalt versienummer en bestandsnaam voor de workflow |
| `common.sh` | Hulpfuncties |
| `pi/ab-update` | Op de Pi: `status`, `install BESTAND of URL`, `usb`, `commit`, `check` |
| `pi/ab-disk` | Eerste start: p6 en p7 maken, rootfs vergroten, SSH-sleutels; elke start: `/data` en de bewaarde mappen koppelen |
| `pi/ab-check.service` | Keurt een proefstart goed of af |
| `pi/ab-sound` | Maakt eenmalig de volumeregelaars aan als er een DigiAMP+ is |
| `pi/ab-demo`, `pi/ab-hostname` | Alleen voor borden zonder Oradio |
| `pi/usb-ethernet.nmconnection` | Netwerk via een usb-adapter, zodat SSH werkt voordat wifi is ingesteld |

## Automatisch bouwen

| Start | Versie op de Oradio | Bestanden |
|---|---|---|
| Release of pre-release met tag `vX.Y.Z` op `main` | `X.Y.Z` | Bij de release |
| Met de hand: *Actions → Build image → Run workflow*, met een branch, tag of commit | `0.0.<runnummer>` | 14 dagen bij de run |
| Pull request die de bouw zelf wijzigt | `0.0.<runnummer>` | 14 dagen bij de run |

- **Release:** maak eerst een pre-release. Doe de acceptatietest met die image en haal daarna het vinkje *pre-release* weg. Er wordt dan niet opnieuw gebouwd.
- **Met de hand** kan pas als de workflow op `main` staat.
- **Instellingen op GitHub:** secrets `PI_PASSWORD` en `SWU_SIGNING_KEY`, en variable `SWU_SIGNING_CERT`. `PI_PASSWORD` is de hash van het wachtwoord, gemaakt met `openssl passwd -6`, niet het wachtwoord zelf.
- **Ondertekenen gebeurt in een aparte stap.** De bouw voert code van de gekozen branch uit als root en krijgt daarom de sleutel niet.
- **`tools/install` blijft bestaan** voor gewone kaarten en branches. Op een A/B-image weigert het: `logging` is daar een aparte mount, waardoor de oude software verdwijnt en de nieuwe niet op zijn plek komt.
- **Vervang ook `install` op oradiolabs.nl.** Tot dan kan het updatecommando van RMS een Oradio met A/B-image kapotmaken.

## Ontwerp

### Partities (MBR)

| Partitie | Grootte | Inhoud |
|---|---|---|
| p1 | 64 MB | `autoboot.txt`, `bootcode.bin`, `start*.elf`, `fixup*.dat`, lege `config.txt`. Gedeeld, niet dubbel uitgevoerd |
| p2 / p3 | 256 MB | Boot A / B, met eigen kernel, `config.txt` en `cmdline.txt` |
| p4 | - | Omhulsel voor p5 t/m p7 |
| p5 / p6 | 4 GB | Rootfs A / B |
| p7 | rest | `/data` |

De image bevat alleen p1, p2 en p5. p3 is leeg, p6 en p7 ontstaan bij de eerste start. Slot B wordt gevuld door de eerste update.

### Verloop van een update

1. `ab-update` controleert het actieve slot en roept SWUpdate aan. Die controleert de handtekening (CMS) voordat er iets wordt geschreven.
2. SWUpdate schrijft boot en rootfs rechtstreeks naar het andere slot. Een script in het pakket vergroot de rootfs, past `cmdline.txt` en `fstab` aan en neemt SSH-sleutels, machine-id en netwerkprofielen mee.
3. `reboot "0 tryboot"` start het nieuwe slot eenmalig op proef.
4. De keuring wacht tot de service uit `/etc/oradio-ab/service` 30 s met dezelfde PID draait (maximaal 180 s). Daarna wordt `autoboot.txt` gewisseld: nieuw bestand, `sync`, hernoemen.
5. Lukt dat niet, dan valt elke gewone herstart terug op het oude slot.

### Vangnetten

| Wat gaat er mis | Wie vangt het op |
|---|---|
| Kernel ontbreekt | De firmware start zelf opnieuw |
| Rootfs ontbreekt | Snelle herstart, vermoedelijk door `panic=10` (oorzaak niet bewezen) |
| Systeem loopt vast tijdens het opstarten | `kernel_watchdog_timeout=60` in `config.txt` van elk slot |
| Oradio crasht | `oradio-crash.service` herstart de Pi; anders de keuring |

### Blijft behouden op `/data`

De lijst staat in `/etc/oradio-ab/keep`: `/etc/NetworkManager/system-connections`, `/var/lib/mpd`, `/var/lib/alsa`, `/home/pi/Oradio4/logging` en `/home/pi/.ssh` (SSH-sleutels). Ze staan in `/data/kept` en worden met bind-mounts gekoppeld. Het updatelog staat in `/data/ab/log.txt`.

## Wat is bewezen

Deze tests zijn gedaan met de eerdere, Nederlandstalige scripts. De Engelse versie is op de pc nagespeeld: `ab-update` gedraagt zich in 16 situaties hetzelfde, en `.swu`-pakketten worden goed gemaakt en gecontroleerd. Op een echte Pi is de Engelse versie nog niet getest.

"Kaal" is een image zonder Oradio, of met Oradio geïnstalleerd maar niet gestart (`--bare`).

| Test | 3A+ | Zero 2 W |
|---|---|---|
| `autoboot.txt` met `tryboot_a_b`, wisselen en vastleggen | Ja | Ja |
| Terugval bij ontbrekende kernel | Ja | Ja |
| Watchdog bij vastloper, met initramfs | Ja, 1:39 | Ja, 1:39 |
| Watchdog bij vastloper, zonder initramfs (zoals Oradio) | Ja, 1:22 (`--bare`) | Niet getest |
| Goede update, kaal | Ja | Ja |
| Pakket dat niet opstart (`boot.swu`) | Ja, kaal | Ja, kaal |
| Vreemde handtekening geweigerd | Ja, kaal | Niet getest |
| Update via usb (`ab-update usb`) | Ja, kaal | Niet getest |
| Image met Oradio die echt draait | Ja | Niet getest |
| Update met Oradio, goedgekeurd | Ja, 2:35, muziek speelt door | Niet getest |
| Update van B naar A | Ja (`--bare`) | Niet getest |
| Oradio crasht: terugval, melding naar RMS | Ja | Niet getest |
| Wifi en volume behouden na een update | Ja | Niet getest |
| Onderbroken installatie (Ctrl+C) | Ja, geen schade | Niet getest |

Maten van de huidige Oradio-image: 927 MB in gebruik op de rootfs, `.swu` 670 MB, opstarten ongeveer 19 s volgens `systemd-analyze`.

## Antwoorden op de open vragen uit het teamdocument

1. **Werkt `autoboot.txt` op beide borden?** Ja, met `bootcode.bin` en `start*.elf` ook op p1.
2. **Eén image voor beide borden?** De kale image wel. Met Oradio erin alleen op de 3A+ getest.
3. **Partitiegroottes?** Slots van 4 GB zijn ruim. De kleinste kaart is dan 16 GB.
7. **Kernel in A/B?** Ja, elk slot heeft een eigen kernel. Alleen de firmware op p1 is gedeeld.
- **Image bouwen:** een chroot met `oradio_install.sh` als bouwstap werkt. De bronimage ligt vast met een SHA256. Vastgezette versies van apt- en pip-pakketten zijn er nog niet.

Nog open: 4 (hervatten van downloads) en 5 (tijdvenster). Vraag 6 (sleutelbeheer) is voorlopig beantwoord: de huidige sleutel komt als secret in GitHub, zodat iedereen met schrijfrechten pakketten kan ondertekenen. Dat volstaat niet voor klanten.

## Volgende stappen

### 1. Automatische bouw afronden

1. Waarden instellen op GitHub en de pull request openen; die bouwt meteen een image.
2. De image testen op een 3A+ en een `.swu` van een andere bouw erop installeren.
3. Mergen, en `install` op oradiolabs.nl vervangen.

### 2. In lijn brengen met het teamdocument (nog niet begonnen)

| Punt | Nu | Volgens het document |
|---|---|---|
| Gezond | Service draait 30 s | Na 5 minuten: `oradio.service` draait, hooguit 3 herstarts, MPD antwoordt |
| Inhoud | Ook `tools`, `module_test`, `install_resources` en losse bestanden | Alleen `Main`, `webapp`, `system_sounds`, `constants.env` en `LICENSE` |
| Versies | Het nummer komt uit de release-tag, maar een oudere versie wordt geaccepteerd | Alleen nieuwere, op basis van de release-tag |
| Hardware | Vast `oradio-ab:1.0` | `/etc/hwrevision` uit `/proc/device-tree/model` |
| Afgekeurde versie | Wordt niet onthouden | Niet opnieuw installeren (`failed_version`) |

Let op bij de inhoud: `/etc/asound.conf`, services en dergelijke zijn al geïnstalleerd, maar controleer of niets tijdens gebruik nog uit `install_resources` of `tools` leest. RMS start in elk geval `tools/USB_sync.sh` op de Oradio.

Let op bij versies: een bouw van een branch heet `0.0.<runnummer>` en is dus altijd ouder dan een release. Voor testborden is straks een uitzondering nodig.

### 3. Daarna

1. Automatisch bijwerken via een usb-stick. Pas doen als oudere en afgekeurde versies worden geweigerd.
2. Levering via internet met manifest, en de update-status naar RMS. De huidige RMS-opdracht start `tools/install` en past niet bij deze image.
3. Vóór de eerste klant: een nieuwe ondertekensleutel met beperkte toegang, en een oplossing voor het wachtwoord van `pi`. Dat is nu op elke image gelijk, en de hash zit in een publiek bestand.
4. Pakketversies van apt en pip vastzetten, zodat dezelfde tag altijd dezelfde image geeft.
5. `.mpd_library_stick` bewaren op `/data`. Nu ziet Oradio de stick na een update waarschijnlijk als nieuw.

### 4. Nog te testen

- Stroom eraf tijdens downloaden, schrijven, proefstart en vastleggen. Dit is de belangrijkste.
- De eerste bouw in GitHub Actions, en die image op een echte Pi.
- De Oradio-image op de Zero 2 W.
- `boot.swu` en `signature.swu` met de echte Oradio-image.
- `ab-update usb` als Oradio de stick zelf al op `/media/oradio` heeft gekoppeld (alleen gesimuleerd).

## Lokaal bouwen en testen

Eenmalig, als je nog de oude sleutelmap hebt. Anders maakt het script nieuwe sleutels, en die passen niet bij die op GitHub:

```
cd ~/abtest
sudo mv sleutels keys
sudo mv keys/swu-prive.pem keys/swu-private.pem
sudo mv keys/swu-publiek.pem keys/swu-cert.pem
```

Bouwen:

```
cd ~/abtest
T=/mnt/d/Github/Oradio4/tools/build-image
bash $T/fetch-base-image.sh raspios-lite.img.xz
sudo bash $T/make-oradio-image.sh raspios-lite.img.xz oradio.img --ref build-image --version 1.0
sudo bash $T/make-swu.sh oradio.img 1.1 good.swu
sudo bash $T/make-swu.sh oradio.img 1.2 app.swu --fault app
python3 -m http.server 8000
```

Schrijf `oradio.img.xz` met Raspberry Pi Imager, zonder aanpassingen. Dan:

```
ssh -R 8123:localhost:8000 pi@192.168.2.17
sudo ab-update install http://localhost:8123/good.swu
sudo ab-update status
```

## Valkuilen die we tegenkwamen

- **Poort 8000 op de Oradio is van de webinterface.** Gebruik voor de SSH-tunnel een andere poort, zoals 8123. Anders start de webinterface niet en herstart Oradio zichzelf.
- **De Pi heeft geen klok.** Kort na het opstarten springt de tijd dagen vooruit. Meet wachttijden met `/proc/uptime`, niet met `$SECONDS` of `date`.
- **`mount` schrijft een fstab-hint naar standaarduitvoer.** Vang die af als je uitvoer inleest.
- **Alleen gecommitte code komt in de image.** De scripts in `tools/build-image` worden wel rechtstreeks uit de werkmap gebruikt.
- **Pakketten horen bij een image.** Maak `.swu`'s opnieuw na elke nieuwe image.
- **Kaarten van vóór de Engelse namen: opnieuw schrijven.** Bijwerken kan, maar logs, volume en de MPD-database beginnen dan leeg, omdat de map op `/data` anders heet.
- **`app.swu` met de echte Oradio-image stuurt een crashmelding naar RMS.** Gebruik `--bare` op losse testborden.
- **`rc.local` van Oradio is bewust verwijderd uit de image:** het zou slot A over de hele kaart kunnen laten groeien.
- **`optimize_boot_time.sh` schrijft de `/boot/firmware`-regel in `fstab` met tabs.** Het script in het pakket houdt daar rekening mee.
- **Nieuwe image, nieuwe SSH-sleutel.** Eerst `ssh-keygen -R 192.168.2.17`. Na een update blijft de sleutel gelijk.
- **Oradio zet de leds op de Pi zelf uit.** Daaraan zie je dus niet of hij aan staat.
