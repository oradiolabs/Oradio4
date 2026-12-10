#!/usr/bin/env python3
"""
  ####   #####     ##    #####      #     ####
 #    #  #    #   #  #   #    #     #    #    #
 #    #  #    #  #    #  #    #     #    #    #
 #    #  #####   ######  #    #     #    #    #
 #    #  #   #   #    #  #    #     #    #    #
  ####   #    #  #    #  #####      #     ####

Created on December 9, 2026
@author:        Henk Stevens & Olaf Mastenbroek & Onno Janssen
@copyright:     Copyright 2026, Oradio Stichting
@license:       GNU General Public License (GPL)
@organization:  Oradio Stichting
@version:       1
@email:         oradioinfo@stichtingoradio.nl
@status:        Development
@summary:       Regression test of the decision logic of the acceptance test, without an Oradio.

    The acceptance test judges output of commands on the Oradio (dd, lsblk, journalctl, ...). A bug
    there wrongly passes or rejects every device, and nobody notices. Here that logic gets recorded
    output and must reach the right verdict.
"""

import json
from pathlib import Path
from types import SimpleNamespace

import subprocess

import pytest

from oradiotest import device
from oradiotest.interaction import ConsoleInteraction
from oradiotest import real_oradio as ec
from oradiotest.real_oradio.plan import after_passed_test

REPO = Path(__file__).resolve().parents[2]

BLOCK = 256 * 1024 * 1024  # read_block_mb = 256


class FakeOradio:
    """Plays back recorded output instead of SSH to an Oradio."""

    def __init__(self, output: str = "", code: int = 0):
        self.output, self.code = output, code
        self.scripts: list[str] = []

    def run(self, script, timeout=10, stdin=None):  # pylint: disable=unused-argument
        self.scripts.append(script)
        return self.code, self.output

    def run_stream(self, script, timeout, on_line):  # pylint: disable=unused-argument
        self.scripts.append(script)
        for line in self.output.splitlines():
            on_line(line)
        return self.code, self.output


def make_check(output: str = "", code: int = 0, **cfg_override) -> ec.Acceptance:
    cfg = json.loads(json.dumps(ec.DEFAULT_CONFIG))
    for key, value in cfg_override.items():
        if isinstance(value, dict):
            cfg[key].update(value)
        else:
            cfg[key] = value
    check = ec.Acceptance(SimpleNamespace(), cfg)
    check.o = FakeOradio(output, code)
    return check


def dd_block(i: int, seconds: float, intermediate: bool = True, rc: int = 0, read_ok: int = BLOCK) -> str:
    """Output of one block as the script gets it (LC_ALL=C, status=progress)."""
    lines = [f"BLOCK={i}"]
    if intermediate:  # intermediate lines of status=progress: whole seconds, the same format
        lines.append(f"{read_ok // 2} bytes ({read_ok // 2_000_000} MB, {read_ok // 2 // 1048576} MiB)"
                     f" copied, {int(seconds / 2)} s, 30.0 MB/s")
    lines += ["64+0 records in", "64+0 records out",
              (f"{read_ok} bytes ({read_ok // 1_000_000} MB, {read_ok // 1048576} MiB) copied,"
               f" {seconds} s, {read_ok / seconds / 1e6:.1f} MB/s"),
              f"RC={rc}"]
    return "\n".join(lines)


def read_test(*blocks: str, finished: bool = True) -> str:
    return "\n".join(blocks) + ("\nKLAAR" if finished else "")


# ---------- USB read test (STK-04) ----------

READ_TESTS = [
    ("vijf snelle blokken", read_test(*(dd_block(i, 9.5) for i in range(5))), 0, ec.PASSED),
    ("zonder tussenstanden", read_test(*(dd_block(i, 9.5, intermediate=False) for i in range(5))), 0, ec.PASSED),
    ("te traag (10 MB/s)", read_test(*(dd_block(i, 26.8) for i in range(5))), 0, ec.REJECTED),
    ("leesfout", read_test(dd_block(0, 9.5),
                           "BLOCK=1\ndd: error reading '/dev/sda': Input/output error\nRC=1",
                           *(dd_block(i, 9.5) for i in range(2, 5))), 0, ec.REJECTED),
    ("time-out", read_test(dd_block(0, 9.5), dd_block(1, 9.5), finished=False) + "\ntime-out na 255s", 124,
     ec.REJECTED),
    ("blok te kort", read_test(*(dd_block(i, 9.5) for i in range(4)), dd_block(4, 9.5, read_ok=BLOCK // 2)), 0,
     ec.REJECTED),
    ("stick te klein", "FOUT=stick kleiner dan 1280 MB", 0, ec.INCOMPLETE),
]


@pytest.mark.check("TST-04", "Eindcontrole: de USB-leestest leest dd-uitvoer juist en oordeelt juist")
@pytest.mark.parametrize("name, output, code, expected", READ_TESTS, ids=[t[0] for t in READ_TESTS])
def test_usb_read_test(name, output, code, expected):  # pylint: disable=unused-argument
    check = make_check(output, code)
    check.usb_read_test("/dev/sda")
    step = check.steps["04 USB leestest"]
    assert step["status"] == expected, step.get("reden")
    if expected == ec.PASSED:
        # The final line per block counts, not the intermediate line of status=progress
        assert [m["bytes"] for m in step["meetpunten"]] == [BLOCK] * 5
        assert step["gemiddelde_MB_s"] == round(5 * BLOCK / (5 * 9.5) / 1e6, 1)
        assert [m["positie_pct"] for m in step["meetpunten"]] == [0, 25, 50, 75, 100]


@pytest.mark.check("TST-05", "Eindcontrole: leestest staat uit = overgeslagen, zonder commando")
def test_usb_read_test_off():
    check = make_check(usb={"read_test": False})
    check.usb_read_test("/dev/sda")
    assert check.steps["04 USB leestest"]["status"] == ec.SKIPPED
    assert not check.o.scripts


# ---------- USB hardware (STK-03) ----------

LSBLK_GOOD = {"PARTITION": "/dev/sda1", "FSTYPE": "vfat", "DEVICE": "/dev/sda", "TRAN": "usb",
              "MODEL": "Cruzer Blade", "SERIAL": "4C530001234567", "SIZE": "16008609792",
              "USAGE": "41%", "MPD_SONGS": "812", "SPEED": "480"}


def lsblk(**overrides) -> str:
    return "\n".join(f"{k}={v}" for k, v in {**LSBLK_GOOD, **overrides}.items())


@pytest.mark.check("TST-06", "Eindcontrole: USB hardware keurt bestandssysteem, snelheid en serienummer")
@pytest.mark.parametrize("output, expected, in_reason", [
    (lsblk(), ec.PASSED, ""),
    (lsblk(FSTYPE="exfat"), ec.REJECTED, "bestandssysteem exfat"),
    (lsblk(SPEED="12"), ec.REJECTED, "USB-snelheid 12"),
    (lsblk(SERIAL=""), ec.REJECTED, "geen serienummer"),
    (lsblk(TRAN="sata"), ec.REJECTED, "geen USB-apparaat"),
    ("PARTITION=\nFSTYPE=", ec.INCOMPLETE, "niet als apparaat"),
], ids=["goed", "exfat", "usb1-snelheid", "geen-serienummer", "geen-usb", "geen-apparaat"])
def test_usb_hardware(output, expected, in_reason):
    check = make_check(output)
    device = check.usb_hardware()
    step = check.steps["04 USB hardware"]
    assert step["status"] == expected
    assert in_reason in step.get("reden", "")
    # Only a device that was found goes on to the read test
    assert device == ("/dev/sda" if "DEVICE" in output else None)


# ---------- Judging logs: USB communication (STK-05) and logs (LOG-01/02) ----------

@pytest.mark.check("TST-07", "Eindcontrole: USB communicatie leest alleen kernelmeldingen onder niveau err")
@pytest.mark.parametrize("output, expected", [
    ("usb 1-1: new high-speed USB device number 2 using dwc_otg\nsd 0:0:0:0: [sda] Attached SCSI removable disk",
     ec.PASSED),
    ("usb 1-1: reset high-speed USB device number 2 using dwc_otg", ec.REJECTED),
    ("usb 1-1: USB disconnect, device number 2", ec.REJECTED),
    ("FAT-fs (sda1): Volume was not properly unmounted. Some data may be corrupt.", ec.REJECTED),
    ("usb 1-1: RESET HIGH-SPEED USB device number 2", ec.REJECTED),  # case does not matter
], ids=["schoon", "reset", "ontkoppeld", "fat-waarschuwing", "hoofdletters"])
def test_usb_communication(output, expected):
    check = make_check(output)
    check.start_epoch = 1764800000
    check.usb_communication()
    assert check.steps["04 USB communicatie"]["status"] == expected
    # Only level warning and lower: the log check judges err and higher (one verdict per line)
    assert "-p warning..debug" in check.o.scripts[0]
    assert "--since @1764800000" in check.o.scripts[0]


@pytest.mark.check("TST-08", "Eindcontrole: logregels krijgen het juiste oordeel (afkeur, ruis, tester)")
def test_log_judgement(monkeypatch):
    # A FAT error (level err) in the system log rejects, also in other case
    check = make_check()
    check.classify_logs("05 Logs bij opstart", ["fat-fs (sda1): error, invalid access to FAT"], [])
    assert check.steps["05 Logs bij opstart"]["status"] == ec.REJECTED

    # Every Oradio ERROR rejects, unless allowed
    check = make_check()
    check.classify_logs("12 Logs tijdens test", [], ["ERROR - mpd_control: verbinding verbroken"])
    assert check.steps["12 Logs tijdens test"]["status"] == ec.REJECTED

    # Known noise of Raspberry Pi OS (from the config) is ignored: passed without a question
    config = json.loads((REPO / "oradiotest" / "acceptance_config.json").read_text(encoding="utf-8"))
    noise = config["log_lines"]["system_allowed"]
    check = make_check(log_lines={"system_allowed": noise})
    monkeypatch.setattr(check, "judge", lambda ask: pytest.fail(f"onverwachte vraag: {ask}"))
    check.classify_logs("05 Logs bij opstart", [f"brcmfmac: {noise[-1]} 13"], [])
    assert check.steps["05 Logs bij opstart"]["status"] == ec.PASSED

    # An unknown message goes to the tester; their 'no' rejects
    check = make_check()
    monkeypatch.setattr(check, "judge", lambda ask: False)
    check.classify_logs("05 Logs bij opstart", ["iets onbekends"], [])
    assert check.steps["05 Logs bij opstart"]["status"] == ec.REJECTED


# ---------- Volume knob (VOL-01) ----------

@pytest.mark.check("TST-09", "Eindcontrole: volumeknop wordt beoordeeld op bereik en meebewegen")
@pytest.mark.parametrize("points, ok", [
    ([(1000 - 100 * i, 207 - 10 * i) for i in range(10)] + [(100 * i, 117 + 10 * i) for i in range(10)], True),
    ([(500 + i, 150) for i in range(20)], False),                     # knob hardly turned
    ([(1000 - 100 * i, 150) for i in range(10)], False),              # volume stays the same
    ([(1000 - 100 * i, 117 + 10 * i) for i in range(10)], False),     # volume goes the other way
    ([(-1, -1)] * 20, False),                                         # no valid measurements
], ids=["goed", "nauwelijks-gedraaid", "volume-gelijk", "omgekeerd", "geen-metingen"])
def test_volume_follows_knob(points, ok):
    passed, reasons, _ = ec.Acceptance.volume_follows(points, volume_limits())
    assert passed == ok, reasons


def volume_limits() -> dict:
    """The limits as the acceptance test makes them: config + Main/ of this checkout + amixer max 207."""
    v = ec.DEFAULT_CONFIG["volume"]
    return {**v, **ec.Acceptance.limits_from_main(device.from_checkout()["volume"], 207, v)}


@pytest.mark.check("TST-09", "Eindcontrole: volumeknop wordt beoordeeld op bereik en meebewegen")
def test_volume_range_from_main():
    g = volume_limits()
    # Main/: 50 %..100 % of 207 = 104..207; 300 ADC steps = 30 mixer steps
    assert (g["mixer_min"], g["mixer_max"], g["min_range_mixer"]) == (104, 207, 30)
    # A volume below VOL_MIN rejects, also when it otherwise follows nicely
    points = [(1000 - 100 * i, 207 - 12 * i) for i in range(10)] + [(100 * i, 99 + 12 * i) for i in range(10)]
    passed, reasons, _ = ec.Acceptance.volume_follows(points, g)
    assert not passed and any("buiten het bereik uit Main/ (104–207)" in r for r in reasons)


# ---------- Choosing the Oradio (ID-01, ID-02) ----------

def probe(oradio="Oradio4", series="47b1a5c3", pinctrl="ja", sources: dict | None = None) -> str:
    """Output of PROBE_SH: key=value, then the source files of the Oradio."""
    header = (f"ORADIO4={'ja' if oradio == 'Oradio4' else 'nee'}\nORADIO_DIRS={oradio}\nSERIAL={series}\n"
              f"HOSTNAME=oradio\nPINCTRL={pinctrl}\n")
    return header + "".join(f"{device.SEPARATOR}{name}\n{text}\n" for name, text in (sources or {}).items())


def checkout_sources(**replace) -> dict:
    sources = {b: (REPO / b).read_text(encoding="utf-8") for b in ("Main/gpio_service.py", "constants.env")}
    return {**sources, **replace}


@pytest.mark.check("TST-10", "Eindcontrole: alleen Oradio4's komen in aanmerking, elk apparaat één keer")
def test_choose_oradio():
    oradio4s, others, failed = ec.sort_probes([
        ("oradio.local", "192.168.1.20", "via Windows", 0, probe(sources=checkout_sources(
            **{"constants.env": "LED_STOP_PIN=8\n"}))),  # another Stop pin on this Oradio
        ("oradio-2.local", "192.168.1.21", "via Windows", 0, probe("Oradio3", "1234abcd")),
        ("oradio-3.local", "192.168.1.22", "via Windows", 0, probe(series="47b1a5c3")),  # same device
        ("oradio-4.local", "192.168.1.23", "via Windows", 255, "Permission denied (publickey,password)."),
        ("oradio-5.local", "192.168.1.24", "via Windows", 0, probe(series="99887766", pinctrl="nee")),
    ])
    assert [(o["ip"], o["knipperen"]) for o in oradio4s] == [("192.168.1.20", True), ("192.168.1.24", False)]
    # Every Oradio blinks with the pins of its own software; unreadable = those of the checkout
    assert 8 in oradio4s[0]["led_pins"] and oradio4s[0]["led_pins_bron"] == "Oradio"
    assert oradio4s[1]["led_pins"] == ec.device.led_pins() and oradio4s[1]["led_pins_bron"].startswith("checkout")
    assert [a["resultaat"] for a in others] == ["geen Oradio4 (Oradio3)", "zelfde Oradio4 als oradio.local (192.168.1.20)"]
    assert failed[0]["resultaat"].startswith("SSH mislukt: Permission denied")


@pytest.mark.check("TST-11", "Eindcontrole: knipperen gebruikt de leds uit de code op de Oradio en een eigen stopbestand")
def test_blink_right_pins():
    pins = device.led_pins()
    assert len(pins) == 5
    blink = ec.blink_script("/tmp/oradio_ec_blink_stop_1234abcd", pins)
    assert f"\nP={','.join(map(str, pins))}\n" in blink
    assert "cat ~/Oradio4/Main/gpio_service.py" in ec.PROBE_SH
    # A stop file of its own per blink, and the script does not remove it before blinking
    assert blink.startswith("\nF=/tmp/oradio_ec_blink_stop_1234abcd\n")
    assert blink.index('rm -f "$F"') > blink.index("done")


# ---------- Config and step IDs ----------

@pytest.mark.check("TST-12", "Eindcontrole: template = standaardwaarden; config bevat alleen bekende instellingen")
def test_config():
    folder = REPO / "oradiotest"
    template = json.loads((folder / "acceptance_config.json.template").read_text(encoding="utf-8"))
    assert template == ec.DEFAULT_CONFIG, "Template wijkt af van DEFAULT_CONFIG in oradiotest/real_oradio/config.py"
    config = json.loads((folder / "acceptance_config.json").read_text(encoding="utf-8"))
    for key, value in config.items():
        if key.startswith("_"):
            continue
        assert key in ec.DEFAULT_CONFIG, f"Onbekende instelling {key}"
        if isinstance(value, dict):
            assert set(value) <= set(ec.DEFAULT_CONFIG[key]), f"Onbekende instelling in {key}"


# ---------- Software version and commit (SW-01) ----------

@pytest.mark.check("TST-14", "Eindcontrole: de commit van de software komt uit het versiebestand van de Oradio")
@pytest.mark.parametrize("gitinfo, commit", [
    ("Branch 'main' @ 540c006", "540c006"),
    ("Release 'v4.0.0-3-g540c006'", "540c006"),
    ("Release 'v9.9.9-bestaat-niet'", ""),
    ("", ""),
], ids=["branch", "na-tag", "onbekende-tag", "leeg"])
def test_software_commit(gitinfo, commit):
    assert ec.module("identity").software_commit(gitinfo) == commit


@pytest.mark.check("TST-15", "Eindcontrole: SW-01 eist een release-tag, met de tests van dezelfde tag")
@pytest.mark.parametrize("suite, gitinfo, checkout, expected", [
    ("eindcontrole", "Release 'v4.0.0'", ("v4.0.0", True), ec.PASSED),
    ("eindcontrole", "Branch 'main' @ 540c006", ("v4.0.0", True), ec.REJECTED),
    ("eindcontrole", "Release 'v4.0.0-3-g540c006'", ("v4.0.0", True), ec.REJECTED),
    ("eindcontrole", "Release 'v4.0.0'", ("", True), ec.INCOMPLETE),
    ("eindcontrole", "Release 'v4.0.0'", ("v4.1.0", True), ec.INCOMPLETE),
    ("eindcontrole", "Release 'v4.0.0'", ("v4.0.0", False), ec.INCOMPLETE),
    ("functioneel", "Branch 'main' @ 540c006", ("", True), ec.PASSED),
], ids=["release", "branch", "na-tag", "tests-zonder-tag", "tests-andere-tag", "tests-gewijzigd",
        "functioneel-main"])
def test_software_version(monkeypatch, suite, gitinfo, checkout, expected):
    identity = ec.module("identity")
    monkeypatch.setattr(identity, "git_info", lambda repo: {"versie": "main", "commit": "1234abc"})
    monkeypatch.setattr(identity, "checkout_tag", lambda repo: checkout)
    check = make_check()
    check.suite = suite
    check.report["softwareversie"] = f"2026-12-06 ({gitinfo})"
    check.software_gitinfo = gitinfo
    check.software_commit = "540c006"
    check.s01_software_version()
    step = check.steps["01 Softwareversie"]
    assert step["status"] == expected, step.get("reden")
    assert step["commit"] == "540c006"
    if suite == "functioneel":
        # Tests of another commit than the software: in the report, does not reject
        assert "tests van commit 1234abc" in step["opmerking"]


@pytest.mark.check("TST-15", "Eindcontrole: SW-01 eist een release-tag, met de tests van dezelfde tag")
def test_software_version_unreadable():
    check = make_check()
    check.suite = "functioneel"
    check.report["softwareversie"] = "ongeldig"
    check.s01_software_version()
    assert check.steps["01 Softwareversie"]["status"] == ec.INCOMPLETE


@pytest.mark.check("TST-15", "Eindcontrole: SW-01 eist een release-tag, met de tests van dezelfde tag")
def test_checkout_tag(tmp_path):
    def git(*args):
        subprocess.run(["git", "-C", str(tmp_path), *args], check=True, capture_output=True)
    git("init", "-q")
    git("config", "user.email", "test@oradio")
    git("config", "user.name", "test")
    (tmp_path / "a.txt").write_text("1", encoding="utf-8")
    git("add", "a.txt")
    git("commit", "-q", "-m", "1")
    git("tag", "v4.0.0")
    checkout_tag = ec.module("identity").checkout_tag
    assert checkout_tag(tmp_path) == ("v4.0.0", True)
    (tmp_path / "a.txt").write_text("2", encoding="utf-8")
    assert checkout_tag(tmp_path) == ("v4.0.0", False)    # local change
    git("commit", "-q", "-am", "2")
    assert checkout_tag(tmp_path) == ("", True)           # a commit after the tag


@pytest.mark.check("TST-29", "Eindcontrole: SYS-02 vergelijkt alleen major.minor van de Python-versie")
@pytest.mark.parametrize("on_oradio, expected", [
    (None, ec.INCOMPLETE),
    ("{same}", ec.PASSED),
    ("{minor}.99", ec.PASSED),
    ("3.99.0", ec.REJECTED),
    ("", ec.REJECTED),
], ids=["niet-gelezen", "gelijk", "andere-patch", "andere-minor", "onleesbaar"])
def test_python_version(on_oradio, expected):
    same = (REPO / ".python-version").read_text(encoding="utf-8").strip()
    minor = ec.module("identity").minor_version(same)
    check = make_check()
    check.python_on_device = None if on_oradio is None else on_oradio.format(same=same, minor=minor)
    check.s01_python()
    step = check.steps["01 Python"]
    assert step["status"] == expected, step.get("reden")


@pytest.mark.check("TST-30", "Eindcontrole: NET-01 keurt een ander netwerk af; zonder instelling onvolledig")
@pytest.mark.parametrize("ssid, remove, active, expected", [
    ("Oradio", False, "Oradio", ec.PASSED),
    ("Oradio", False, "Buren", ec.REJECTED),
    ("Oradio", False, "", ec.REJECTED),
    ("", False, "Oradio", ec.SKIPPED),
    ("", True, "Oradio", ec.INCOMPLETE),
], ids=["testwifi", "ander-netwerk", "geen-netwerk", "niet-ingesteld", "verwijderen-zonder-ssid"])
def test_test_wifi(ssid, remove, active, expected):
    check = make_check(test_wifi_ssid=ssid, remove_test_wifi=remove)
    check.test_wifi_check(active)
    assert check.steps["01 Testwifi"]["status"] == expected


# ---------- Values from Main/ (VOL-01, LGT-01, ID-02) ----------

@pytest.mark.check("TST-21", "Eindcontrole: de grenzen uit Main/ bestaan en worden juist gelezen")
def test_values_from_main():
    # Fails when someone renames a constant in Main/ that the acceptance test uses
    w = device.from_checkout()
    assert len(w["led_pins"]) == 5
    assert set(w["volume"]) == set(device.VOLUME) and set(w["licht"]) == set(device.LIGHT)
    assert 0 < w["volume"]["VOL_MIN"] < w["volume"]["VOL_MAX"] <= 100
    assert w["licht"]["BACKLIGHT_MAX"] < w["licht"]["BACKLIGHT_MIN"] < w["licht"]["BACKLIGHT_OFF"]
    # As they come from the Oradio: files one after another in one output
    output = "".join(f"{device.SEPARATOR}{b}\n{(REPO / b).read_text(encoding='utf-8')}\n" for b in device.SOURCES)
    assert device.values_from_main(device.split_sources(output)) == w
    # A missing file or a renamed constant: a clear error, no silent default
    without = {**device.split_sources(output), "Main/volume_control.py": ""}
    with pytest.raises(ValueError, match="niet gevonden: Main/volume_control.py"):
        device.values_from_main(without)
    renamed = output.replace("VOL_MAX   =", "VOLUME_MAX =")
    with pytest.raises(ValueError, match="VOL_MAX"):
        device.values_from_main(device.split_sources(renamed))


LIGHT = {"ALS_MIN": 52.5, "BACKLIGHT_MIN": 3800, "BACKLIGHT_MAX": 3000, "BACKLIGHT_OFF": 4095}


@pytest.mark.check("TST-22", "Eindcontrole: de lichtsensor wordt beoordeeld met de grenzen uit Main/")
@pytest.mark.parametrize("open_, closed, dac_open, dac_closed, seen, expected, in_reason", [
    (400, 10, 3300, 3600, True, ec.PASSED, ""),
    (40, 5, 4095, 4095, True, ec.INCOMPLETE, "onder ALS_MIN"),          # too dark in the room
    (400, 60, 3300, 3600, True, ec.REJECTED, "de Oradio ziet geen donker"),
    (400, 10, 3300, 3300, True, ec.REJECTED, "niet zwakker"),           # DAC did not move
    (400, 10, 2500, 3600, True, ec.REJECTED, "buiten het bereik"),
    (400, 10, None, 3600, True, ec.INCOMPLETE, "niet uitleesbaar"),
    (400, 10, 3300, 3600, False, ec.REJECTED, "niet zichtbaar"),        # tester did not see it
    (None, 10, 3300, 3600, True, ec.REJECTED, "sensor niet uitleesbaar"),
], ids=["goed", "te-donker", "ziet-geen-donker", "dac-gelijk", "dac-buiten-bereik", "dac-onleesbaar",
        "tester-nee", "sensor-onleesbaar"])
def test_light_sensor(open_, closed, dac_open, dac_closed, seen, expected, in_reason):
    light = ec.module("light")
    status, reason = light.light_verdict(light.LightReadings(open_, closed, dac_open, dac_closed, seen), LIGHT)
    assert status == expected and in_reason in reason


@pytest.mark.check("TST-26", "Op de Oradio: logs en systeem na de test, en de oplevering, komen na alle andere checks")
@pytest.mark.parametrize("suite", ["functioneel", "eindcontrole"])
def test_logs_after_all_checks(suite):
    names = [w if kind == "code" else w["id"] for _, kind, w in ec.plan(suite)]
    at_end = {"s12_logs_during_test", "s12_no_crash", "s12_system_after_test"}   # LOG-02, LOG-03, SYS-01
    logs = min(names.index(m) for m in at_end)
    after = [n for n in names[logs + 1:] if n not in after_passed_test() and n not in at_end]
    assert not after, f"na de logs en het systeem na de test: {after}"
    if suite == "eindcontrole":
        assert names[-1] == "s13_handover", "de oplevering hoort als allerlaatste"


@pytest.mark.check("TST-27", "Op de Oradio: elke check van de run staat in het rapport, met een reden als hij niet draaide")
@pytest.mark.parametrize("situation, expected", [
    ("gestopt", {"STK-01": ec.INCOMPLETE, "HND-01": ec.INCOMPLETE, "RUN-01": ec.INCOMPLETE}),
    ("niet-geslaagd", {"STK-01": ec.INCOMPLETE, "HND-01": ec.SKIPPED, "RUN-01": ec.PASSED}),
])
def test_report_complete(situation, expected):
    check = make_check()
    check.args = SimpleNamespace(only=None)
    check.record_step("01 Oradio4", ec.REJECTED, reason="test")
    if situation == "gestopt":
        check.report["afgebroken"] = "door testpersoon (Ctrl-C of q)"
    else:
        check.report["alle_stappen_uitgevoerd"] = True   # the handover did not run
    checks = check.make_report("Testrobot").checks
    assert {c["id"] for c in ec.expected_checks("eindcontrole")} <= set(checks)
    assert checks["ID-01"]["status"] == ec.REJECTED   # what was recorded stays
    for cid, status in expected.items():
        assert checks[cid]["status"] == status, f"{cid}: {checks[cid]}"
        assert cid == "RUN-01" or checks[cid]["opmerking"], f"{cid} zonder reden"
    if situation == "niet-geslaagd":
        assert "geen uitslag vastgelegd" in checks["STK-01"]["opmerking"]


@pytest.mark.check("TST-28", "Op de Oradio: een fout antwoord bij luidsprekers en fase vraagt door, zoals bij n")
def test_speakers_follow_up(monkeypatch):
    answers = iter(["Links bleef stil", "#61", "Klonk gelijk", "#62"])
    check = make_check()
    check.ui = ConsoleInteraction(user_input=lambda _: next(answers), output=lambda *_: None)
    # Channel 1 belongs left, the tester hears it right; channel 2 right as expected
    heard = iter(["r", "r"])
    monkeypatch.setattr(check, "play_until_answer", lambda *a: next(heard))
    monkeypatch.setattr(check, "ask", lambda text: "")
    check.s08_speakers()
    step = check.steps["08 Luidsprekers"]
    assert step["status"] == ec.REJECTED and step["opmerking"] == "Links bleef stil" and step["issue"] == "#61"
    # Phase: n gives the same follow-up
    monkeypatch.setattr(check, "play_wav", lambda data, timeout: (0, ""))
    monkeypatch.setattr(check, "ask", lambda text: "n")
    monkeypatch.setattr(ec.module("speakers").time, "sleep", lambda s: None)
    check.s08_phase()
    step = check.steps["08 Fase luidsprekers"]
    assert step["status"] == ec.REJECTED and step["opmerking"] == "Klonk gelijk" and step["issue"] == "#62"
    # Off in the config: skipped, without a question
    check = make_check(phase_test=False)
    check.s08_phase()
    assert check.steps["08 Fase luidsprekers"]["status"] == ec.SKIPPED
