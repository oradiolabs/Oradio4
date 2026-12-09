"""
Regressie op de beslislogica van de eindcontrole, zonder Oradio.

De eindcontrole beoordeelt uitvoer van commando's op de Oradio (dd, lsblk, journalctl, ...).
Zit daar een fout in, dan keurt hij elk apparaat ten onrechte goed of af, en niemand merkt
het. Hier krijgt die logica opgenomen uitvoer en moet ze tot het juiste oordeel komen.
"""

import json
import re
from pathlib import Path
from types import SimpleNamespace

import pytest

from oradiotest import apparaat
from oradiotest import op_oradio as ec

REPO = Path(__file__).resolve().parents[2]

BLOK = 256 * 1024 * 1024  # read_block_mb = 256


class NepOradio:
    """Speelt opgenomen uitvoer af in plaats van SSH naar een Oradio."""

    def __init__(self, uitvoer: str = "", code: int = 0):
        self.uitvoer, self.code = uitvoer, code
        self.scripts: list[str] = []

    def run(self, script, timeout=10, stdin=None):  # pylint: disable=unused-argument
        self.scripts.append(script)
        return self.code, self.uitvoer

    def run_stream(self, script, timeout, on_line):  # pylint: disable=unused-argument
        self.scripts.append(script)
        for regel in self.uitvoer.splitlines():
            on_line(regel)
        return self.code, self.uitvoer


def controle(uitvoer: str = "", code: int = 0, **cfg_aanpassing) -> ec.FinalCheck:
    cfg = json.loads(json.dumps(ec.DEFAULT_CONFIG))
    for sleutel, waarde in cfg_aanpassing.items():
        if isinstance(waarde, dict):
            cfg[sleutel].update(waarde)
        else:
            cfg[sleutel] = waarde
    check = ec.FinalCheck(SimpleNamespace(), cfg)
    check.o = NepOradio(uitvoer, code)
    return check


def dd_blok(i: int, seconden: float, tussenstanden: bool = True, rc: int = 0, gelezen: int = BLOK) -> str:
    """Uitvoer van één blok zoals het script die krijgt (LC_ALL=C, status=progress)."""
    regels = [f"BLOCK={i}"]
    if tussenstanden:  # tussenstanden van status=progress: hele seconden, hetzelfde formaat
        regels.append(f"{gelezen // 2} bytes ({gelezen // 2_000_000} MB, {gelezen // 2 // 1048576} MiB)"
                      f" copied, {int(seconden / 2)} s, 30.0 MB/s")
    regels += ["64+0 records in", "64+0 records out",
               (f"{gelezen} bytes ({gelezen // 1_000_000} MB, {gelezen // 1048576} MiB) copied,"
                f" {seconden} s, {gelezen / seconden / 1e6:.1f} MB/s"),
               f"RC={rc}"]
    return "\n".join(regels)


def leestest(*blokken: str, slot: bool = True) -> str:
    return "\n".join(blokken) + ("\nKLAAR" if slot else "")


# ---------- USB-leestest (STK-04) ----------

LEESTESTEN = [
    ("vijf snelle blokken", leestest(*(dd_blok(i, 9.5) for i in range(5))), 0, ec.PASSED),
    ("zonder tussenstanden", leestest(*(dd_blok(i, 9.5, tussenstanden=False) for i in range(5))), 0, ec.PASSED),
    ("te traag (10 MB/s)", leestest(*(dd_blok(i, 26.8) for i in range(5))), 0, ec.INCOMPLETE),
    ("leesfout", leestest(dd_blok(0, 9.5),
                          "BLOCK=1\ndd: error reading '/dev/sda': Input/output error\nRC=1",
                          *(dd_blok(i, 9.5) for i in range(2, 5))), 0, ec.REJECTED),
    ("time-out", leestest(dd_blok(0, 9.5), dd_blok(1, 9.5), slot=False) + "\ntime-out na 255s", 124,
     ec.INCOMPLETE),
    ("blok te kort", leestest(*(dd_blok(i, 9.5) for i in range(4)), dd_blok(4, 9.5, gelezen=BLOK // 2)), 0,
     ec.INCOMPLETE),
    ("stick te klein", "FOUT=stick kleiner dan 1280 MB", 0, ec.INCOMPLETE),
]


@pytest.mark.check("TST-04", "Eindcontrole: de USB-leestest leest dd-uitvoer juist en oordeelt juist")
@pytest.mark.parametrize("naam, uitvoer, code, verwacht", LEESTESTEN, ids=[t[0] for t in LEESTESTEN])
def test_usb_leestest(naam, uitvoer, code, verwacht):  # pylint: disable=unused-argument
    check = controle(uitvoer, code)
    check.usb_read_test("/dev/sda")
    stap = check.steps["04 USB leestest"]
    assert stap["status"] == verwacht, stap.get("reden")
    if verwacht == ec.PASSED:
        # De eindstand per blok telt, niet de tussenstand van status=progress
        assert [m["bytes"] for m in stap["meetpunten"]] == [BLOK] * 5
        assert stap["gemiddelde_MB_s"] == round(5 * BLOK / (5 * 9.5) / 1e6, 1)
        assert [m["positie_pct"] for m in stap["meetpunten"]] == [0, 25, 50, 75, 100]


@pytest.mark.check("TST-05", "Eindcontrole: leestest staat uit = geen stap en geen commando")
def test_usb_leestest_uit():
    check = controle(usb={"read_test": False})
    check.usb_read_test("/dev/sda")
    assert "04 USB leestest" not in check.steps
    assert not check.o.scripts


# ---------- USB hardware (STK-03) ----------

LSBLK_GOED = {"PARTITION": "/dev/sda1", "FSTYPE": "vfat", "DEVICE": "/dev/sda", "TRAN": "usb",
              "MODEL": "Cruzer Blade", "SERIAL": "4C530001234567", "SIZE": "16008609792",
              "USAGE": "41%", "MPD_SONGS": "812", "SPEED": "480"}


def lsblk(**anders) -> str:
    return "\n".join(f"{k}={v}" for k, v in {**LSBLK_GOED, **anders}.items())


@pytest.mark.check("TST-06", "Eindcontrole: USB hardware keurt bestandssysteem, snelheid en serienummer")
@pytest.mark.parametrize("uitvoer, verwacht, in_reden", [
    (lsblk(), ec.PASSED, ""),
    (lsblk(FSTYPE="exfat"), ec.INCOMPLETE, "bestandssysteem exfat"),
    (lsblk(SPEED="12"), ec.INCOMPLETE, "USB-snelheid 12"),
    (lsblk(SERIAL=""), ec.INCOMPLETE, "geen serienummer"),
    (lsblk(TRAN="sata"), ec.INCOMPLETE, "geen USB-apparaat"),
    ("PARTITION=\nFSTYPE=", ec.INCOMPLETE, "niet als apparaat"),
], ids=["goed", "exfat", "usb1-snelheid", "geen-serienummer", "geen-usb", "geen-apparaat"])
def test_usb_hardware(uitvoer, verwacht, in_reden):
    check = controle(uitvoer)
    apparaat = check.usb_hardware()
    stap = check.steps["04 USB hardware"]
    assert stap["status"] == verwacht
    assert in_reden in stap.get("reden", "")
    # Alleen een gevonden apparaat gaat door naar de leestest
    assert apparaat == ("/dev/sda" if "DEVICE" in uitvoer else None)


# ---------- Logbeoordeling: USB communicatie (STK-05) en logs (LOG-01/02) ----------

@pytest.mark.check("TST-07", "Eindcontrole: USB communicatie leest alleen kernelmeldingen onder niveau err")
@pytest.mark.parametrize("uitvoer, verwacht", [
    ("usb 1-1: new high-speed USB device number 2 using dwc_otg\nsd 0:0:0:0: [sda] Attached SCSI removable disk",
     ec.PASSED),
    ("usb 1-1: reset high-speed USB device number 2 using dwc_otg", ec.INCOMPLETE),
    ("usb 1-1: USB disconnect, device number 2", ec.INCOMPLETE),
    ("FAT-fs (sda1): Volume was not properly unmounted. Some data may be corrupt.", ec.INCOMPLETE),
    ("usb 1-1: RESET HIGH-SPEED USB device number 2", ec.INCOMPLETE),  # hoofdletters tellen niet
], ids=["schoon", "reset", "ontkoppeld", "fat-waarschuwing", "hoofdletters"])
def test_usb_communicatie(uitvoer, verwacht):
    check = controle(uitvoer)
    check.start_epoch = 1764800000
    check.usb_communication()
    assert check.steps["04 USB communicatie"]["status"] == verwacht
    # Alleen niveau warning en lager: err en hoger beoordeelt de logcontrole (één oordeel per regel)
    assert "-p warning..debug" in check.o.scripts[0]
    assert "--since @1764800000" in check.o.scripts[0]


@pytest.mark.check("TST-08", "Eindcontrole: logregels krijgen het juiste oordeel (afkeur, ruis, tester)")
def test_logbeoordeling(monkeypatch):
    # Een FAT-fout (niveau err) in de systeemlog is afkeur, ook in andere hoofdletters
    check = controle()
    check.classify_logs("05 Logs bij opstart", ["fat-fs (sda1): error, invalid access to FAT"], [])
    assert check.steps["05 Logs bij opstart"]["status"] == ec.REJECTED

    # Elke Oradio-ERROR is afkeur, tenzij toegestaan
    check = controle()
    check.classify_logs("12 Logs tijdens test", [], ["ERROR - mpd_control: verbinding verbroken"])
    assert check.steps["12 Logs tijdens test"]["status"] == ec.REJECTED

    # Bekende ruis van Raspberry Pi OS (uit de config) wordt genegeerd: geslaagd zonder vraag
    config = json.loads((REPO / "oradiotest" / "eindcontrole_config.json").read_text(encoding="utf-8"))
    ruis = config["log_lines"]["system_allowed"]
    check = controle(log_lines={"system_allowed": ruis})
    monkeypatch.setattr(check, "judge", lambda vraag: pytest.fail(f"onverwachte vraag: {vraag}"))
    check.classify_logs("05 Logs bij opstart", [f"brcmfmac: {ruis[-1]} 13"], [])
    assert check.steps["05 Logs bij opstart"]["status"] == ec.PASSED

    # Een onbekende melding gaat naar de tester; zijn 'nee' is afkeur
    check = controle()
    monkeypatch.setattr(check, "judge", lambda vraag: False)
    check.classify_logs("05 Logs bij opstart", ["iets onbekends"], [])
    assert check.steps["05 Logs bij opstart"]["status"] == ec.REJECTED


# ---------- Volumeknop (VOL-01) ----------

@pytest.mark.check("TST-09", "Eindcontrole: volumeknop wordt beoordeeld op bereik en meebewegen")
@pytest.mark.parametrize("punten, ok", [
    ([(1000 - 100 * i, 207 - 10 * i) for i in range(10)] + [(100 * i, 117 + 10 * i) for i in range(10)], True),
    ([(500 + i, 150) for i in range(20)], False),                     # knop nauwelijks gedraaid
    ([(1000 - 100 * i, 150) for i in range(10)], False),              # volume blijft gelijk
    ([(1000 - 100 * i, 117 + 10 * i) for i in range(10)], False),     # volume gaat de andere kant op
    ([(-1, -1)] * 20, False),                                         # geen geldige metingen
], ids=["goed", "nauwelijks-gedraaid", "volume-gelijk", "omgekeerd", "geen-metingen"])
def test_volume_volgt_knop(punten, ok):
    geslaagd, redenen, _ = ec.FinalCheck.volume_follows(punten, volume_grenzen())
    assert geslaagd == ok, redenen


def volume_grenzen() -> dict:
    """De grenzen zoals de eindcontrole ze maakt: config + Main/ van deze checkout + amixer-max 207."""
    v = ec.DEFAULT_CONFIG["volume"]
    return {**v, **ec.FinalCheck.limits_from_main(apparaat.uit_checkout()["volume"], 207, v)}


@pytest.mark.check("TST-09", "Eindcontrole: volumeknop wordt beoordeeld op bereik en meebewegen")
def test_volume_bereik_uit_main():
    g = volume_grenzen()
    # Main/: 50 %..100 % van 207 = 104..207; 300 ADC-stappen = 30 mixerstappen (was het vaste getal)
    assert (g["mixer_min"], g["mixer_max"], g["min_range_mixer"]) == (104, 207, 30)
    # Een volume onder VOL_MIN keurt af, ook als het verder netjes meebeweegt
    punten = [(1000 - 100 * i, 207 - 12 * i) for i in range(10)] + [(100 * i, 99 + 12 * i) for i in range(10)]
    geslaagd, redenen, _ = ec.FinalCheck.volume_follows(punten, g)
    assert not geslaagd and any("buiten het bereik uit Main/ (104–207)" in r for r in redenen)


# ---------- Oradio kiezen (ID-01, ID-02) ----------

def probe(oradio="Oradio4", serie="47b1a5c3", pinctrl="ja", bronnen: dict | None = None) -> str:
    """Uitvoer van PROBE_SH: sleutel=waarde, daarna de bronbestanden van de Oradio."""
    kop = (f"ORADIO4={'ja' if oradio == 'Oradio4' else 'nee'}\nORADIO_DIRS={oradio}\nSERIAL={serie}\n"
           f"HOSTNAME=oradio\nPINCTRL={pinctrl}\n")
    return kop + "".join(f"{apparaat.SCHEIDING}{naam}\n{tekst}\n" for naam, tekst in (bronnen or {}).items())


def checkout_bronnen(**vervang) -> dict:
    bronnen = {b: (REPO / b).read_text(encoding="utf-8") for b in ("Main/gpio_service.py", "constants.env")}
    return {**bronnen, **vervang}


@pytest.mark.check("TST-10", "Eindcontrole: alleen Oradio4's komen in aanmerking, elk apparaat één keer")
def test_oradio_kiezen():
    oradio4s, anderen, mislukt = ec.sort_probes([
        ("oradio.local", "192.168.1.20", "via Windows", 0, probe(bronnen=checkout_bronnen(
            **{"constants.env": "LED_STOP_PIN=8\n"}))),  # andere Stop-pin op deze Oradio
        ("oradio-2.local", "192.168.1.21", "via Windows", 0, probe("Oradio3", "1234abcd")),
        ("oradio-3.local", "192.168.1.22", "via Windows", 0, probe(serie="47b1a5c3")),  # zelfde apparaat
        ("oradio-4.local", "192.168.1.23", "via Windows", 255, "Permission denied (publickey,password)."),
        ("oradio-5.local", "192.168.1.24", "via Windows", 0, probe(serie="99887766", pinctrl="nee")),
    ])
    assert [(o["ip"], o["knipperen"]) for o in oradio4s] == [("192.168.1.20", True), ("192.168.1.24", False)]
    # Elke Oradio knippert met de pinnen van zijn eigen software; niet te lezen = die van de checkout
    assert 8 in oradio4s[0]["led_pins"] and oradio4s[0]["led_pins_bron"] == "Oradio"
    assert oradio4s[1]["led_pins"] == ec.apparaat.led_pins() and oradio4s[1]["led_pins_bron"].startswith("checkout")
    assert [a["resultaat"] for a in anderen] == ["geen Oradio4 (Oradio3)", "zelfde Oradio4 als oradio.local (192.168.1.20)"]
    assert mislukt[0]["resultaat"].startswith("SSH mislukt: Permission denied")


@pytest.mark.check("TST-11", "Eindcontrole: knipperen gebruikt de leds uit de code op de Oradio en een eigen stopbestand")
def test_knipperen_juiste_pinnen():
    pinnen = apparaat.led_pins()
    assert len(pinnen) == 5
    knipper = ec.blink_script("/tmp/oradio_ec_blink_stop_1234abcd", pinnen)
    assert f"\nP={','.join(map(str, pinnen))}\n" in knipper
    assert "cat ~/Oradio4/Main/gpio_service.py" in ec.PROBE_SH
    # Eigen stopbestand per keer knipperen, en het script haalt het niet weg vóór het knipperen
    assert knipper.startswith("\nF=/tmp/oradio_ec_blink_stop_1234abcd\n")
    assert knipper.index('rm -f "$F"') > knipper.index("done")


# ---------- Config en stap-ID's ----------

@pytest.mark.check("TST-12", "Eindcontrole: template = standaardwaarden; config bevat alleen bekende instellingen")
def test_config():
    map_ = REPO / "oradiotest"
    template = json.loads((map_ / "eindcontrole_config.json.template").read_text(encoding="utf-8"))
    assert template == ec.DEFAULT_CONFIG, "Template wijkt af van DEFAULT_CONFIG in oradiotest/op_oradio/config.py"
    config = json.loads((map_ / "eindcontrole_config.json").read_text(encoding="utf-8"))
    for sleutel, waarde in config.items():
        if sleutel.startswith("_"):
            continue
        assert sleutel in ec.DEFAULT_CONFIG, f"Onbekende instelling {sleutel}"
        if isinstance(waarde, dict):
            assert set(waarde) <= set(ec.DEFAULT_CONFIG[sleutel]), f"Onbekende instelling in {sleutel}"


# ---------- Softwareversie en commit (SW-01) ----------

@pytest.mark.check("TST-14", "Eindcontrole: de commit van de software komt uit het versiebestand van de Oradio")
@pytest.mark.parametrize("gitinfo, commit", [
    ("Branch 'main' @ 540c006", "540c006"),
    ("Release 'v4.0.0-3-g540c006'", "540c006"),
    ("Release 'v9.9.9-bestaat-niet'", ""),
    ("", ""),
], ids=["branch", "na-tag", "onbekende-tag", "leeg"])
def test_software_commit(gitinfo, commit):
    assert ec.module("identiteit").software_commit(gitinfo) == commit


@pytest.mark.check("TST-15", "Eindcontrole: SW-01 eist goedkeuring alleen in de eindcontrole")
@pytest.mark.parametrize("suite, goedgekeurd, versie, verwacht", [
    ("eindcontrole", [], "2026-12-06 (Branch 'main' @ 540c006)", ec.INCOMPLETE),
    ("eindcontrole", ["v4.0.0"], "2026-12-06 (Branch 'main' @ 540c006)", ec.REJECTED),
    ("eindcontrole", ["v4.0.0"], "2026-12-06 (Release 'v4.0.0')", ec.PASSED),
    ("functioneel", [], "2026-12-06 (Branch 'main' @ 540c006)", ec.PASSED),
    ("functioneel", [], "ongeldig", ec.INCOMPLETE),
], ids=["ec-geen-lijst", "ec-niet-op-lijst", "ec-goedgekeurd", "functioneel-main", "functioneel-onleesbaar"])
def test_softwareversie(monkeypatch, suite, goedgekeurd, versie, verwacht):
    monkeypatch.setattr(ec.module("identiteit"), "git_info", lambda repo: {"versie": "main", "commit": "1234abc"})
    check = controle(approved_versions=goedgekeurd)
    check.suite = suite
    check.software_commit = ec.module("identiteit").software_commit(versie.split("(", 1)[-1].rstrip(")"))
    check.s01_software_version(versie)
    stap = check.steps["01 Softwareversie"]
    assert stap["status"] == verwacht, stap.get("reden")
    if check.software_commit:
        assert stap["commit"] == "540c006"
        # Tests van een andere commit dan de software: staat in het rapport, keurt niet af
        assert "tests van commit 1234abc" in stap["opmerking"]


# ---------- Waarden uit Main/ (VOL-01, LGT-01, ID-02) ----------

@pytest.mark.check("TST-21", "Eindcontrole: de grenzen uit Main/ bestaan en worden juist gelezen")
def test_waarden_uit_main():
    # Faalt als iemand in Main/ een constante hernoemt die de eindcontrole gebruikt
    w = apparaat.uit_checkout()
    assert len(w["led_pins"]) == 5
    assert set(w["volume"]) == set(apparaat.VOLUME) and set(w["licht"]) == set(apparaat.LICHT)
    assert 0 < w["volume"]["VOL_MIN"] < w["volume"]["VOL_MAX"] <= 100
    assert w["licht"]["BACKLIGHT_MAX"] < w["licht"]["BACKLIGHT_MIN"] < w["licht"]["BACKLIGHT_OFF"]
    # Zoals ze van de Oradio komen: bestanden achter elkaar in één uitvoer
    uitvoer = "".join(f"{apparaat.SCHEIDING}{b}\n{(REPO / b).read_text(encoding='utf-8')}\n" for b in apparaat.BRONNEN)
    assert apparaat.waarden_uit_main(apparaat.splits_bronnen(uitvoer)) == w
    # Een ontbrekend bestand of een hernoemde constante: duidelijke fout, geen stille standaardwaarde
    zonder = {**apparaat.splits_bronnen(uitvoer), "Main/volume_control.py": ""}
    with pytest.raises(ValueError, match="niet gevonden: Main/volume_control.py"):
        apparaat.waarden_uit_main(zonder)
    hernoemd = uitvoer.replace("VOL_MAX   =", "VOLUME_MAX =")
    with pytest.raises(ValueError, match="VOL_MAX"):
        apparaat.waarden_uit_main(apparaat.splits_bronnen(hernoemd))


LICHT = {"ALS_MIN": 52.5, "BACKLIGHT_MIN": 3800, "BACKLIGHT_MAX": 3000, "BACKLIGHT_OFF": 4095}


@pytest.mark.check("TST-22", "Eindcontrole: de lichtsensor wordt beoordeeld met de grenzen uit Main/")
@pytest.mark.parametrize("open_, dicht, dac_open, dac_dicht, gezien, verwacht, in_reden", [
    (400, 10, 3300, 3600, True, ec.PASSED, ""),
    (40, 5, 4095, 4095, True, ec.INCOMPLETE, "onder ALS_MIN"),          # te donker in de ruimte
    (400, 60, 3300, 3600, True, ec.REJECTED, "de Oradio ziet geen donker"),
    (400, 10, 3300, 3300, True, ec.REJECTED, "niet zwakker"),           # DAC bewoog niet
    (400, 10, 2500, 3600, True, ec.REJECTED, "buiten het bereik"),
    (400, 10, None, 3600, True, ec.INCOMPLETE, "niet uitleesbaar"),
    (400, 10, 3300, 3600, False, ec.REJECTED, "niet zichtbaar"),        # tester zag het niet
    (None, 10, 3300, 3600, True, ec.REJECTED, "sensor niet uitleesbaar"),
], ids=["goed", "te-donker", "ziet-geen-donker", "dac-gelijk", "dac-buiten-bereik", "dac-onleesbaar",
        "tester-nee", "sensor-onleesbaar"])
def test_lichtsensor(open_, dicht, dac_open, dac_dicht, gezien, verwacht, in_reden):
    status, reden = ec.FinalCheck.light_verdict(open_, dicht, dac_open, dac_dicht, gezien, LICHT)
    assert status == verwacht and in_reden in reden
