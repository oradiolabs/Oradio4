# SWUpdate voor Oradio4: status en overdracht

Stand: 29 december 2026. Bedoeld om een nieuwe chat (of collega) direct verder te laten werken.
Lees ook `Documents/SWUpdate/SWUpdate voor Oradio4 keuzes, stappen en controles.md`: dat bevat de keuzes van het team en gaat voor als dit document ervan afwijkt.

## In het kort

- Er is een werkend A/B-updatesysteem voor Oradio4 op Raspberry Pi OS (trixie, 64-bit), zonder U-Boot, met SWUpdate en `tryboot` van de Pi-firmware.
- Op een echte Oradio4 (3A+ met DigiAMP+) werken: image bouwen op de pc, bijwerken terwijl muziek speelt, goedkeuren, en vanzelf terugvallen bij een crash of vastloper.
- Volgende stap: vijf verschillen met het teamdocument wegwerken, daarna automatisch bijwerken via usb.
- Er staan geen Oradio4's in het veld; er hoeft niets gemigreerd te worden.

## Waar staat wat

| Wat | Waar |
|---|---|
| Repository | `D:\Github\Oradio4` (in WSL2: `/mnt/d/Github/Oradio4`), branch `exp/a-b-update`, gepusht |
| Bouwscripts | `tools/ab-test/` (commit `a51c946`) |
| Fix voorrang Oradio | commit `248b47f` |
| Werkmap voor images | `~/abtest` in WSL2 (niet onder `/mnt`: loop-mounts zijn daar niet betrouwbaar) |
| Sleutels | `~/abtest/sleutels`. `swu-prive.pem` nooit in Git. Dit is een testsleutel |
| Bronimage | `tools/raspios-lite.img.xz` (staat in `.gitignore`), SHA256 `32c714792587ada27dc9fb56fce9fe6f5232705d2321635ee6866078427e8e34` |

### Bestanden in `tools/ab-test`

| Bestand | Doet |
|---|---|
| `maak-oradio-image.sh` | Image met Oradio4 erin. `--versie REF`, `--bron PAD of URL`, `--kaal` |
| `maak-testimage.sh` | De eigenlijke imagebouw; zonder Oradio ook los te gebruiken |
| `oradio-inbouwen.sh` | Draait het ongewijzigde `oradio_install.sh` in een arm64-chroot en vangt af wat een draaiende Pi nodig heeft |
| `afslanken.sh` | Verwijdert overbodige pakketten, met een lijst van onmisbare pakketten |
| `maak-swu.sh` | Ondertekend updatepakket uit slot A van een image. `--fout app`, `boot` of `handtekening` maakt testpakketten |
| `gedeeld.sh` | Hulpfuncties |
| `pi/ab-update` | Op de Pi: `status`, `installeer BESTAND of URL`, `usb`, `vastleggen`, `keur` |
| `pi/ab-schijf` | Eerste start: p6 en p7 maken, rootfs vergroten, SSH-sleutels; elke start: `/data` en de bewaarde mappen koppelen |
| `pi/ab-keur.service` | Keurt een proefstart goed of af |
| `pi/ab-geluid` | Maakt eenmalig de volumeregelaars aan als er een DigiAMP+ is |
| `pi/ab-demo`, `pi/ab-naam` | Alleen voor testborden zonder Oradio |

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

De lijst staat in `/etc/oradio-ab/bewaren`: `/etc/NetworkManager/system-connections`, `/var/lib/mpd`, `/var/lib/alsa` en `/home/pi/Oradio4/logging`. Ze worden met bind-mounts gekoppeld. Het updatelog staat in `/data/ab/log.txt`.

## Wat is bewezen

"Kaal" is een image zonder Oradio, of met Oradio geïnstalleerd maar niet gestart (`--kaal`).

| Test | 3A+ | Zero 2 W |
|---|---|---|
| `autoboot.txt` met `tryboot_a_b`, wisselen en vastleggen | Ja | Ja |
| Terugval bij ontbrekende kernel | Ja | Ja |
| Watchdog bij vastloper, met initramfs | Ja, 1:39 | Ja, 1:39 |
| Watchdog bij vastloper, zonder initramfs (zoals Oradio) | Ja, 1:22 (`--kaal`) | Niet getest |
| Goede update, kaal | Ja | Ja |
| Pakket dat niet opstart (`boot.swu`) | Ja, kaal | Ja, kaal |
| Vreemde handtekening geweigerd | Ja, kaal | Niet getest |
| Update via usb (`ab-update usb`) | Ja, kaal | Niet getest |
| Image met Oradio die echt draait | Ja | Niet getest |
| Update met Oradio, goedgekeurd | Ja, 2:35, muziek speelt door | Niet getest |
| Update van B naar A | Ja (`--kaal`) | Niet getest |
| Oradio crasht: terugval, melding naar RMS | Ja | Niet getest |
| Wifi en volume behouden na een update | Ja | Niet getest |
| Onderbroken installatie (Ctrl+C) | Ja, geen schade | Niet getest |

Maten van de huidige Oradio-image: 927 MB in gebruik op de rootfs, `.swu` 670 MB, opstarten ongeveer 19 s volgens `systemd-analyze`.

## Antwoorden op de open vragen uit het teamdocument

1. **Werkt `autoboot.txt` op beide borden?** Ja, met `bootcode.bin` en `start*.elf` ook op p1.
2. **Eén image voor beide borden?** De kale image wel. Met Oradio erin alleen op de 3A+ getest.
3. **Partitiegroottes?** Slots van 4 GB zijn ruim. De kleinste kaart is dan 16 GB.
7. **Kernel in A/B?** Ja, elk slot heeft een eigen kernel. Alleen de firmware op p1 is gedeeld.
- **Image bouwen:** een chroot met `oradio_install.sh` als bouwstap werkt. Vastgezette pakketversies en een vaste SHA256-controle van de bronimage zijn er nog niet.

Nog open: 4 (hervatten van downloads), 5 (tijdvenster) en 6 (sleutelbeheer).

## Volgende stappen

### 1. In lijn brengen met het teamdocument (voorgesteld, nog niet begonnen)

| Punt | Nu | Volgens het document |
|---|---|---|
| Gezond | Service draait 30 s | Na 5 minuten: `oradio.service` draait, hooguit 3 herstarts, MPD antwoordt |
| Inhoud | Ook `tools`, `module_test`, `install_resources` en losse bestanden | Alleen `Main`, `webapp`, `system_sounds`, `constants.env` en `LICENSE` |
| Versies | Oudere versie wordt geaccepteerd | Alleen nieuwere, op basis van de release-tag |
| Hardware | Vast `oradio-ab:1.0` | `/etc/hwrevision` uit `/proc/device-tree/model` |
| Afgekeurde versie | Wordt niet onthouden | Niet opnieuw installeren (`failed_version`) |

Let op bij de inhoud: `/etc/asound.conf`, services en dergelijke zijn al geïnstalleerd, maar controleer of niets tijdens gebruik nog uit `install_resources` of `tools` leest.

### 2. Daarna

1. Automatisch bijwerken via een usb-stick. Pas doen als oudere en afgekeurde versies worden geweigerd.
2. Levering via internet met manifest, en de update-status naar RMS. De huidige RMS-opdracht start `tools/install` en past niet bij deze image.
3. Definitieve ondertekensleutel en afspraken over beheer.
4. Reproduceerbaar bouwen uit een tag.

### 3. Nog te testen

- Stroom eraf tijdens downloaden, schrijven, proefstart en vastleggen. Dit is de belangrijkste.
- De Oradio-image op de Zero 2 W.
- `boot.swu` en `vreemd.swu` met de echte Oradio-image.
- `ab-update usb` als Oradio de stick zelf al op `/media/oradio` heeft gekoppeld (alleen gesimuleerd).

## Bouwen en testen

```
cd ~/abtest
T=/mnt/d/Github/Oradio4/tools
sudo bash $T/ab-test/maak-oradio-image.sh $T/raspios-lite.img.xz oradio.img --versie exp/a-b-update
sudo bash $T/ab-test/maak-swu.sh oradio.img 1.1 goed.swu
sudo bash $T/ab-test/maak-swu.sh oradio.img 1.2 app.swu --fout app
python3 -m http.server 8000
```

Schrijf `oradio.img.xz` met Raspberry Pi Imager, zonder aanpassingen. Dan:

```
ssh -R 8123:localhost:8000 pi@192.168.2.17
sudo ab-update installeer http://localhost:8123/goed.swu
sudo ab-update status
```

## Valkuilen die we tegenkwamen

- **Poort 8000 op de Oradio is van de webinterface.** Gebruik voor de SSH-tunnel een andere poort, zoals 8123. Anders start de webinterface niet en herstart Oradio zichzelf.
- **De Pi heeft geen klok.** Kort na het opstarten springt de tijd dagen vooruit. Meet wachttijden met `/proc/uptime`, niet met `$SECONDS` of `date`.
- **`mount` schrijft een fstab-hint naar standaarduitvoer.** Vang die af als je uitvoer inleest.
- **Alleen gecommitte code komt in de image.** De scripts in `tools/ab-test` worden wel rechtstreeks uit de werkmap gebruikt.
- **Pakketten horen bij een image.** Maak `.swu`'s opnieuw na elke nieuwe image.
- **`app.swu` met de echte Oradio-image stuurt een crashmelding naar RMS.** Gebruik `--kaal` op losse testborden.
- **`rc.local` van Oradio is bewust verwijderd uit de image:** het zou slot A over de hele kaart kunnen laten groeien.
- **`optimize_boot_time.sh` schrijft de `/boot/firmware`-regel in `fstab` met tabs.** Het script in het pakket houdt daar rekening mee.
- **Nieuwe image, nieuwe SSH-sleutel.** Eerst `ssh-keygen -R 192.168.2.17`. Na een update blijft de sleutel gelijk.
- **Oradio zet de leds op de Pi zelf uit.** Daaraan zie je dus niet of hij aan staat.
