# Afwegingen voor de Oradio4 updatemethode

Stand: 31 december 2026. Prijzen, ondersteunde borden en functies van andere producten kunnen daarna veranderd zijn.

Gezocht is een betrouwbare manier om het hele image bij te werken op een Raspberry Pi 3A+ en Zero 2 W met Raspberry Pi OS Lite 64-bit (trixie), gratis en zonder server.

## Uitgangspunten

- Werkt op de Raspberry Pi 3A+ en de Zero 2 W.
- Raspberry Pi OS Lite 64-bit (trixie) blijft het besturingssysteem.
- Een update vervangt het volledige image.
- Automatische terugval als een update wordt onderbroken, ongeldig is of niet goed werkt.
- Alleen updates met een geldige eigen handtekening worden geïnstalleerd.
- Gratis, en zonder server of cloudaccount.
- Bewezen techniek, met zo weinig mogelijk eigen bouwwerk en onderhoud.

## Oplossingsrichting: A/B-updates

Twee uitgangspunten bepalen de richting: een update vervangt het volledige image, en de Pi valt automatisch terug als dat misgaat. Dat kan alleen als het werkende systeem tijdens de update onaangeroerd blijft. De gebruikelijke oplossing daarvoor is een A/B-update.

De kaart krijgt twee complete systemen en een aparte datapartitie. Een update gaat naar het inactieve systeem, dat daarna één keer op proef start. Lukt dat niet, dan start de Pi weer met het oude systeem.

Op deze twee borden is dat lastiger dan op een Pi 4 of 5. Die hebben hun bootloader in een EEPROM; de 3A+ en Zero 2 W laden `bootcode.bin` van de eerste partitie op de kaart. De officiële A/B-updates van Raspberry Pi werken daarom alleen vanaf de Pi 4.

Voor de 3A+ en Zero 2 W blijven er twee manieren over om tussen de systemen te wisselen: `tryboot`, een functie van de Pi-firmware zelf, of U-Boot, een extra bootloader. De tabel hieronder vergelijkt de opties die daarop gebaseerd zijn, met ter vergelijking enkele opties zonder A/B of voor andere borden.

## Voor- en nadelen

| Optie | Gratis, zonder server | Ondertekende updates | Voordelen | Nadelen |
| --- | --- | --- | --- | --- |
| tryboot met SWUpdate | Ja | Ja | Volledige A/B-update met terugval; geen U-Boot; SWUpdate zit in Debian; Raspberry Pi OS blijft | De eerste opstartpartitie is enkelvoudig; het script voor wisselen en goedkeuren zelf maken en onderhouden |
| Rugix | Ja | Ja | Volledige A/B-update met terugval; Raspberry Pi OS blijft; bouwtool en updater in één | Op deze borden alleen met U-Boot, en die route is experimenteel; Trixie en 3A+ zelf testen |
| RAUC met U-Boot | Ja | Ja | Volwassen en veelgebruikt; volledige controle | Partities, U-Boot-script en image zelf maken; steile leercurve |
| Mender, zonder server | Ja, alleen de open-sourceversie | Ja, zelf in te schakelen | Volledige A/B-update; zet een bestaande image om; later uit te breiden met een eigen server (gratis) of gehost (betaald) | Geen kant-en-klare configuratie voor de Zero 2 W; Pi 3 alleen voor Bookworm |
| `apt` met een back-upimage | Ja | Wel voor pakketten, niet voor het image | Direct te gebruiken; heel simpel; kleine downloads | Geen automatische terugval; stroomuitval tijdens een update kan het systeem beschadigen; herstel met de hand |
| Raspberry Pi Connect met script | Gratis voor persoonlijk gebruik, maar een clouddienst met account | Niet gevonden; wel een controlesom | Officieel; werkt op beide borden; op afstand te bedienen | Geen automatisch herstel; vervangt niet het hele image |
| Raspberry Pi Connect met A/B-image | Gratis voor persoonlijk gebruik, maar een clouddienst met account | Niet gevonden; wel een controlesom | Officiële route; volledige update met terugval | Werkt alleen vanaf de Pi 4, dus niet op de 3A+ en Zero 2 W |
| balenaOS | Nee, standaard via de cloud | Niet vastgesteld voor deze borden | Updates, terugval en beheer zijn geregeld | Geen Raspberry Pi OS; de toepassing moet in containers; extra belasting voor 512 MB geheugen |

RAUC, Mender zonder server en balenaOS zijn deels op algemene kennis beoordeeld en niet op deze borden getest.

## Werkt `tryboot` op deze borden?

**Bewijs voor**

- Nerves gebruikt deze methode in zijn systemen voor de 3A+ en de Zero 2 W: `autoboot.txt` met `tryboot_a_b=1` en een herstart met `0 tryboot`. Een versie die niet is goedgekeurd, valt terug.
- De documentatie van Raspberry Pi noemt `tryboot` ondersteund op alle modellen.
- Een engineer van Raspberry Pi meldde in 2021 dat `bootcode.bin` voor de Pi 3 en ouder de eenmalige bootvlag ondersteunt.
- Eigen tests op een 3A+ en een Zero 2 W zijn geslaagd: bijwerken, goedkeuren, en terugvallen bij een ontbrekende kernel, een vastloper en een crash van de toepassing. Ook na stroomuitval startte de Pi steeds zonder hulp in het juiste systeem: tijdens een update 4 keer op de 3A+ en 5 keer op de Zero 2 W, en tijdens het herhaald vastleggen van het actieve systeem 5 keer per bord. Zie [SWUpdate voor Oradio4](<SWUpdate voor Oradio4.md>), onder *Wat is bewezen*.

**Bewijs tegen**

- In een test van derden op een Zero 2 W werd de vlag wel opgeslagen, maar `tryboot.txt` nooit gelezen. Dat lijkt de variant zonder `autoboot.txt` te zijn; dat is niet zeker.
- Dezelfde engineer schreef later dat echte A/B op de Pi 3 niet kan, omdat `bootcode.bin` op de eerste partitie moet staan. In de praktijk blijft alleen die kleine partitie enkelvoudig; de kernel en het rootsysteem zijn dubbel uitgevoerd.

## Conclusie

**De keuze is `tryboot` met `autoboot.txt`, en SWUpdate als installatieprogramma.** Van de opties die gratis zijn en geen server nodig hebben, geeft deze een volledige, ondertekende update met automatische terugval op beide borden, zonder de experimentele U-Boot-route van Rugix en zonder het extra werk van RAUC met U-Boot.

**Taakverdeling:** SWUpdate controleert de handtekening en schrijft daarna het image naar het inactieve systeem. `tryboot` start dat systeem één keer op proef. Een eigen script keurt het goed of laat de Pi terugvallen. RAUC zou de rol van SWUpdate ook kunnen vervullen; een doorslaggevend verschil is niet gevonden.

**Twee nadelen accepteren we:**

- De firmware op de eerste partitie is enkelvoudig en wordt nooit door een update vervangen. Die ligt dus vast na de eerste uitlevering.
- Het script voor wisselen en goedkeuren (`ab-update`) onderhouden we zelf.

**Verder:**

- **Terugvaloptie:** Rugix, en daarna RAUC met U-Boot.
- **Alleen als de Pi makkelijk bereikbaar is:** `apt` met een back-upimage en een reservekaart.
- **Bij een overstap op een Pi 4 of nieuwer:** de officiële route met Raspberry Pi Connect opnieuw bekijken.

## Bronnen

- [Raspberry Pi: tryboot](https://www.raspberrypi.com/documentation/computers/raspberry-pi.html) en [config.txt en autoboot.txt](https://www.raspberrypi.com/documentation/computers/config_txt.html)
- [Raspberry Pi Connect: updates op afstand](https://www.raspberrypi.com/documentation/services/connect.html)
- Raspberry Pi-forum: [de eenmalige bootvlag (2021)](https://forums.raspberrypi.com/viewtopic.php?t=297354) en [autoboot.txt op de Pi 3 en Zero 2 W](https://forums.raspberrypi.com/viewtopic.php?p=2385234)
- Nerves met tryboot, in de code: [3A+](https://github.com/nerves-project/nerves_system_rpi3a/blob/main/fwup.conf.eex) en [Zero 2 W](https://github.com/nerves-project/nerves_system_rpi0_2/blob/main/fwup.conf.eex)
- [Mislukte test met tryboot.txt op een Zero 2 W](https://github.com/symmatree/coordinator/issues/372)
- [SWUpdate: functies en opties](https://sbabic.github.io/swupdate/swupdate.html)
- Rugix: [ondersteuning van de Raspberry Pi](https://rugix.org/docs/bakery/devices/raspberry-pi/) en [beveiligingsmodel](https://github.com/rugix/rugix/blob/main/SECURITY-MODEL.md)
- RAUC: [bootloaders](https://rauc.readthedocs.io/en/latest/integration.html) en [ondertekening](https://rauc.readthedocs.io/en/latest/advanced.html)
- Mender: [mender-convert](https://github.com/mendersoftware/mender-convert), [ondertekening](https://docs.mender.io/artifact-creation/sign-and-verify) en [prijzen](https://mender.io/pricing/plans)
