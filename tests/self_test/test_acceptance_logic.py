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
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import cast

import pytest

from oradiotest import catalogue, device
from oradiotest.interaction import ConsoleInteraction
from oradiotest.real_oradio import check_files
from oradiotest.real_oradio import plan as plan_module
from oradiotest.real_oradio import run as run_module
from oradiotest.real_oradio.config import (
    DEFAULT_CONFIG,
    load_tester_config,
    merge_config,
)
from oradiotest.real_oradio.connection import (
    PROBE_SH,
    Aborted,
    Oradio,
    blink_script,
    sort_probes,
)
from oradiotest.real_oradio.plan import after_passed_test
from oradiotest.real_oradio.run import Run
from oradiotest.report import INCOMPLETE, PASSED, REJECTED, SKIPPED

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


def make_check(output: str = "", code: int = 0, **cfg_override) -> Run:
    cfg, unknown = merge_config(DEFAULT_CONFIG, cfg_override)
    assert not unknown, f"onbekende instelling in de test: {unknown}"
    check = Run(SimpleNamespace(), cfg)
    check.ctx.o = cast(Oradio, FakeOradio(output, code))
    return check


def fake(check: Run) -> FakeOradio:
    """The FakeOradio that make_check put in place of the SSH connection."""
    return cast(FakeOradio, check.ctx.o)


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
    ("vijf snelle blokken", read_test(*(dd_block(i, 9.5) for i in range(5))), 0, PASSED),
    ("zonder tussenstanden", read_test(*(dd_block(i, 9.5, intermediate=False) for i in range(5))), 0, PASSED),
    ("te traag (10 MB/s)", read_test(*(dd_block(i, 26.8) for i in range(5))), 0, REJECTED),
    ("leesfout", read_test(dd_block(0, 9.5),
                           "BLOCK=1\ndd: error reading '/dev/sda': Input/output error\nRC=1",
                           *(dd_block(i, 9.5) for i in range(2, 5))), 0, REJECTED),
    ("time-out", read_test(dd_block(0, 9.5), dd_block(1, 9.5), finished=False) + "\ntime-out na 255s", 124,
     REJECTED),
    ("blok te kort", read_test(*(dd_block(i, 9.5) for i in range(4)), dd_block(4, 9.5, read_ok=BLOCK // 2)), 0,
     REJECTED),
    ("stick te klein", "FOUT=stick kleiner dan 1280 MB", 0, INCOMPLETE),
]


@pytest.mark.check("TST-04")
@pytest.mark.parametrize("name, output, code, expected", READ_TESTS, ids=[t[0] for t in READ_TESTS])
def test_usb_read_test(name, output, code, expected):  # pylint: disable=unused-argument
    check = make_check(output, code)
    check.check_objects["stick"].usb_read_test("/dev/sda")
    step = check.ctx.outcomes["USB leestest"]
    assert step["status"] == expected, step.get("reden")
    if expected == PASSED:
        # The final line per block counts, not the intermediate line of status=progress
        assert [m["bytes"] for m in step["meetpunten"]] == [BLOCK] * 5
        assert step["gemiddelde_MB_s"] == round(5 * BLOCK / (5 * 9.5) / 1e6, 1)
        assert [m["positie_pct"] for m in step["meetpunten"]] == [0, 25, 50, 75, 100]


@pytest.mark.check("TST-05")
def test_usb_read_test_off():
    check = make_check(usb={"read_test": False})
    check.check_objects["stick"].usb_read_test("/dev/sda")
    assert check.ctx.outcomes["USB leestest"]["status"] == SKIPPED
    assert not fake(check).scripts


# ---------- USB hardware (STK-03) ----------

LSBLK_GOOD = {"PARTITION": "/dev/sda1", "FSTYPE": "vfat", "DEVICE": "/dev/sda", "TRAN": "usb",
              "MODEL": "Cruzer Blade", "SERIAL": "4C530001234567", "SIZE": "16008609792",
              "USAGE": "41%", "MPD_SONGS": "812", "SPEED": "480"}


def lsblk(**overrides) -> str:
    return "\n".join(f"{k}={v}" for k, v in {**LSBLK_GOOD, **overrides}.items())


@pytest.mark.check("TST-06")
@pytest.mark.parametrize("output, expected, in_reason", [
    (lsblk(), PASSED, ""),
    (lsblk(FSTYPE="exfat"), REJECTED, "bestandssysteem exfat"),
    (lsblk(SPEED="12"), REJECTED, "USB-snelheid 12"),
    (lsblk(SERIAL=""), REJECTED, "geen serienummer"),
    (lsblk(TRAN="sata"), REJECTED, "geen USB-apparaat"),
    ("PARTITION=\nFSTYPE=", INCOMPLETE, "niet als apparaat"),
], ids=["goed", "exfat", "usb1-snelheid", "geen-serienummer", "geen-usb", "geen-apparaat"])
def test_usb_hardware(output, expected, in_reason):
    check = make_check(output)
    usb_device = check.check_objects["stick"].usb_hardware()
    step = check.ctx.outcomes["USB hardware"]
    assert step["status"] == expected
    assert in_reason in step.get("reden", "")
    # Only a device that was found goes on to the read test
    assert usb_device == ("/dev/sda" if "DEVICE" in output else None)


# ---------- Judging logs: USB communication (STK-05) and logs (LOG-01/02) ----------

@pytest.mark.check("TST-07")
@pytest.mark.parametrize("output, expected", [
    ("usb 1-1: new high-speed USB device number 2 using dwc_otg\nsd 0:0:0:0: [sda] Attached SCSI removable disk",
     PASSED),
    ("usb 1-1: reset high-speed USB device number 2 using dwc_otg", REJECTED),
    ("usb 1-1: USB disconnect, device number 2", REJECTED),
    ("FAT-fs (sda1): Volume was not properly unmounted. Some data may be corrupt.", REJECTED),
    ("usb 1-1: RESET HIGH-SPEED USB device number 2", REJECTED),  # case does not matter
], ids=["schoon", "reset", "ontkoppeld", "fat-waarschuwing", "hoofdletters"])
def test_usb_communication(output, expected):
    check = make_check(output)
    check.ctx.findings.start_epoch = 1764800000
    check.check_objects["stick"].usb_communication()
    assert check.ctx.outcomes["USB communicatie"]["status"] == expected
    # Only level warning and lower: the log check judges err and higher (one verdict per line)
    assert "-p warning..debug" in fake(check).scripts[0]
    assert "--since @1764800000" in fake(check).scripts[0]


@pytest.mark.check("TST-08")
def test_log_judgement(monkeypatch):
    # A FAT error (level err) in the system log rejects, also in other case
    check = make_check()
    check.check_objects["logs"].classify_logs("Logs bij opstart", ["fat-fs (sda1): error, invalid access to FAT"], [])
    assert check.ctx.outcomes["Logs bij opstart"]["status"] == REJECTED

    # Every Oradio ERROR rejects, unless allowed
    check = make_check()
    check.check_objects["logs"].classify_logs("Logs tijdens test", [], ["ERROR - mpd_control: verbinding verbroken"])
    assert check.ctx.outcomes["Logs tijdens test"]["status"] == REJECTED

    # Known noise of Raspberry Pi OS (tests/known_log_messages.yaml) is ignored: passed without a
    # question, and the report counts per pattern how many lines it ignored
    noise = [m["patroon"] for m in catalogue.known_log_messages()["systeem"]]
    check = make_check()
    monkeypatch.setattr(check.ctx.tester, "judge", lambda ask: pytest.fail(f"onverwachte vraag: {ask}"))
    check.check_objects["logs"].classify_logs("Logs bij opstart", [f"brcmfmac: {noise[-1]} 13", f"brcmfmac: {noise[-1]} 14",
                                                                   f"x {noise[0]}"], [])
    outcome = check.ctx.outcomes["Logs bij opstart"]
    assert outcome["status"] == PASSED
    assert outcome["bekende_meldingen"] == {noise[-1]: 2, noise[0]: 1}

    # A known Oradio message does not reject; it is counted the same way
    check = make_check()
    check.ctx.known_messages = {"systeem": [], "oradio": [{"patroon": "mpd_control: herstart", "reden": "test"}]}
    check.check_objects["logs"].classify_logs("Logs bij opstart", [], ["ERROR - mpd_control: herstart na update"])
    outcome = check.ctx.outcomes["Logs bij opstart"]
    assert outcome["status"] == PASSED and outcome["bekende_meldingen"] == {"mpd_control: herstart": 1}

    # An unknown message goes to the tester; their 'no' rejects
    check = make_check()
    monkeypatch.setattr(check.ctx.tester, "judge", lambda ask: False)
    check.check_objects["logs"].classify_logs("Logs bij opstart", ["iets onbekends"], [])
    assert check.ctx.outcomes["Logs bij opstart"]["status"] == REJECTED


@pytest.mark.check("TST-08")
@pytest.mark.parametrize("start, since, remark", [
    (1764800000, "--since @1764800000", None),
    (0, "-b", "begin van de knoppentest (BTN-01) niet vastgelegd"),
], ids=["vanaf-knoppentest", "zonder-knoppentest"])
def test_logs_during_test_from(start, since, remark):
    # LOG-02 reads from the start of the buttons test; without it the report says what was read
    check = make_check()
    check.ctx.findings.buttons_start_epoch = start
    check.check_objects["logs"].check_logs_during_test()
    assert f"journalctl -p err {since} " in fake(check).scripts[0]
    outcome = check.ctx.outcomes["Logs tijdens test"]
    assert outcome["status"] == PASSED
    assert (remark in outcome["opmerking"]) if remark else "opmerking" not in outcome


# ---------- Volume knob (VOL-01) ----------

@pytest.mark.check("TST-09")
@pytest.mark.parametrize("points, ok", [
    ([(1000 - 100 * i, 207 - 10 * i) for i in range(10)] + [(100 * i, 117 + 10 * i) for i in range(10)], True),
    ([(500 + i, 150) for i in range(20)], False),                     # knob hardly turned
    ([(1000 - 100 * i, 150) for i in range(10)], False),              # volume stays the same
    ([(1000 - 100 * i, 117 + 10 * i) for i in range(10)], False),     # volume goes the other way
    ([(-1, -1)] * 20, False),                                         # no valid measurements
], ids=["goed", "nauwelijks-gedraaid", "volume-gelijk", "omgekeerd", "geen-metingen"])
def test_volume_follows_knob(points, ok):
    passed, reasons, _ = check_files.check_classes()["volume"].volume_follows(points, volume_limits())
    assert passed == ok, reasons


def volume_limits() -> dict:
    """The limits as the acceptance test makes them: config + Main/ of this checkout + amixer max 207."""
    v = DEFAULT_CONFIG["volume"]
    return {**v, **check_files.check_classes()["volume"].limits_from_main(device.from_checkout()["volume"], 207, v)}


@pytest.mark.check("TST-09")
def test_volume_range_from_main():
    g = volume_limits()
    # Main/: 50 %..100 % of 207 = 104..207; 300 ADC steps = 30 mixer steps
    assert (g["mixer_min"], g["mixer_max"], g["min_range_mixer"]) == (104, 207, 30)
    # A volume below VOL_MIN rejects, also when it otherwise follows nicely
    points = [(1000 - 100 * i, 207 - 12 * i) for i in range(10)] + [(100 * i, 99 + 12 * i) for i in range(10)]
    passed, reasons, _ = check_files.check_classes()["volume"].volume_follows(points, g)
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


@pytest.mark.check("TST-10")
def test_choose_oradio():
    oradio4s, others, failed = sort_probes([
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
    assert oradio4s[1]["led_pins"] == device.led_pins() and oradio4s[1]["led_pins_bron"].startswith("checkout")
    assert [a["resultaat"] for a in others] == ["geen Oradio4 (Oradio3)", "zelfde Oradio4 als oradio.local (192.168.1.20)"]
    assert failed[0]["resultaat"].startswith("SSH mislukt: Permission denied")


@pytest.mark.check("TST-10")
def test_record_choice():
    # ID-01 is recorded when choosing: only an Oradio4 can be chosen, so identity does not check it again
    [chosen], _, _ = sort_probes([("oradio.local", "192.168.1.20", "via Windows", 0, probe())])
    check = make_check()
    check.ctx.run_data["zoeken"] = {}
    check.choosing.record_choice(chosen)
    assert check.ctx.outcomes["Verbinding"]["status"] == PASSED
    assert check.ctx.outcomes["Oradio4"]["status"] == PASSED and check.ctx.outcomes["Oradio4"]["hostnaam"] == "oradio"


@pytest.mark.check("TST-11")
def test_blink_right_pins():
    pins = device.led_pins()
    assert len(pins) == 5
    blink = blink_script("/tmp/oradiotest_blink_stop_1234abcd", pins)
    assert f"\nP={','.join(map(str, pins))}\n" in blink
    assert "cat ~/Oradio4/Main/gpio_service.py" in PROBE_SH
    # A stop file of its own per blink, and the script does not remove it before blinking
    assert blink.startswith("F=/tmp/oradiotest_blink_stop_1234abcd\n")
    assert blink.index('rm -f "$F"') > blink.index("done")


# ---------- Config and step IDs ----------

@pytest.mark.check("TST-12")
def test_tester_config_only_personal(tmp_path):
    """tester.json holds only the tester's own settings: another one would make this tester test
    something else than the others."""
    path = tmp_path / "tester.json"
    assert load_tester_config(path) is None
    path.write_text(json.dumps({"_uitleg": "", "test_wifi_ssid": "Thuis", "host": "oradio-2.local"}), encoding="utf-8")
    assert load_tester_config(path) == {"_uitleg": "", "test_wifi_ssid": "Thuis", "host": "oradio-2.local"}
    path.write_text(json.dumps({"test_wifi_ssid": "Thuis", "usb": {"read_test": False}}), encoding="utf-8")
    with pytest.raises(ValueError, match="niet usb"):
        load_tester_config(path)


@pytest.mark.check("TST-12")
def test_load_config(tmp_path, monkeypatch):
    """Shared settings, the tester's own over them, --config over those, and --host and --user over
    everything; only the shared settings --config changes count as a deviation."""
    personal = tmp_path / "tester.json"
    personal.write_text(json.dumps({"test_wifi_ssid": "Thuis", "host": "oradio-2.local", "report_folder": "mijn"}),
                        encoding="utf-8")
    deviating = tmp_path / "anders.json"
    deviating.write_text(json.dumps({"test_wifi_ssid": "Lab", "usb": {"read_test": False, "read_blocks": 5},
                                     "volume": {"timeout_s": 20}}), encoding="utf-8")
    monkeypatch.setenv("ORADIOTEST_TESTER_CONFIG", str(personal))
    args = SimpleNamespace(config=None, host=None, user=None, reports=None)
    cfg, changed = run_module.load_config(args)
    assert (cfg["test_wifi_ssid"], cfg["host"], cfg["report_folder"], changed) == ("Thuis", "oradio-2.local", "mijn", [])
    args = SimpleNamespace(config=str(deviating), host="192.0.2.7", user="test", reports="elders")
    cfg, changed = run_module.load_config(args)
    assert (cfg["test_wifi_ssid"], cfg["host"], cfg["ssh_user"], cfg["report_folder"]) == ("Lab", "192.0.2.7", "test", "elders")
    assert cfg["usb"]["read_test"] is False and changed == ["usb.read_test"]   # read_blocks and timeout_s: the default


@pytest.mark.check("TST-12")
def test_first_run_asks_test_wifi(tmp_path, monkeypatch):
    """No tester.json: the test wifi is asked, and kept only when the tester says so."""
    path = tmp_path / "sub" / "tester.json"
    monkeypatch.setenv("ORADIOTEST_TESTER_CONFIG", str(path))
    args = SimpleNamespace(config=None, host=None, user=None, reports=None)
    answers = iter(["Werkplaats", "n"])
    monkeypatch.setattr(run_module, "read_line", lambda prompt: next(answers))
    assert run_module.load_config(args)[0]["test_wifi_ssid"] == "Werkplaats" and not path.exists()
    answers = iter(["Werkplaats", "j"])
    assert run_module.load_config(args)[0]["test_wifi_ssid"] == "Werkplaats"
    assert json.loads(path.read_text(encoding="utf-8")) == {"test_wifi_ssid": "Werkplaats"}
    monkeypatch.setattr(run_module, "read_line", lambda prompt: pytest.fail(f"onverwachte vraag: {prompt}"))
    assert run_module.load_config(args)[0]["test_wifi_ssid"] == "Werkplaats"   # kept: not asked again


@pytest.mark.check("TST-35")
def test_known_log_messages_valid():
    """Every known message has a pattern and a reason, and every pattern is there once."""
    known = catalogue.known_log_messages()
    assert known["systeem"], "geen bekende systeemmeldingen"


@pytest.mark.check("TST-35")
@pytest.mark.parametrize("text, error", [
    ("systeem: []\n", "precies de blokken"),
    ("systeem:\n  - patroon: x\noradio: []\n", "precies patroon en reden"),
    ("systeem:\n  - {patroon: x, reden: ' '}\noradio: []\n", "niet leeg"),
    ("systeem:\n  - {patroon: x, reden: a, waarom: b}\noradio: []\n", "precies patroon en reden"),
    ("systeem:\n  - {patroon: Abc, reden: a}\noradio:\n  - {patroon: abc, reden: b}\n", "staat er al"),
], ids=["blok-ontbreekt", "geen-reden", "lege-reden", "onbekend-veld", "dubbel"])
def test_known_log_messages_invalid(tmp_path, text, error):
    path = tmp_path / "known.yaml"
    path.write_text(text, encoding="utf-8")
    with pytest.raises(catalogue.InvalidCheck, match=error):
        catalogue.known_log_messages(path)


@pytest.mark.check("TST-12")
def test_defaults_command():
    """'python -m oradiotest defaults' shows exactly the default values, to copy a setting from."""
    out = subprocess.run([sys.executable, "-m", "oradiotest", "defaults"], cwd=REPO, capture_output=True,
                         text=True, timeout=60, check=True).stdout
    assert json.loads(out) == DEFAULT_CONFIG


@pytest.mark.check("TST-12")
def test_config_merge():
    """A block is merged setting by setting; an unknown setting is named and not taken over."""
    cfg, unknown = merge_config(DEFAULT_CONFIG, {"_uitleg": "", "usb": {"read_test": False, "typo": 1},
                                                 "channel_to_speaker": {"1": "r"}, "onbekend": 2})
    assert unknown == ["usb.typo", "onbekend"]
    assert cfg["usb"]["read_test"] is False and cfg["usb"]["read_blocks"] == DEFAULT_CONFIG["usb"]["read_blocks"]
    assert "typo" not in cfg["usb"] and "onbekend" not in cfg
    assert cfg["channel_to_speaker"] == {"1": "r", "2": "r"}
    assert DEFAULT_CONFIG["usb"]["read_test"] is True, "de standaardwaarden blijven ongewijzigd"


# ---------- Software version and commit (SW-01) ----------

@pytest.mark.check("TST-14")
@pytest.mark.parametrize("gitinfo, commit", [
    ("Branch 'main' @ 540c006", "540c006"),
    ("Release 'v4.0.0-3-g540c006'", "540c006"),
    ("Release 'v9.9.9-bestaat-niet'", ""),
    ("", ""),
], ids=["branch", "na-tag", "onbekende-tag", "leeg"])
def test_software_commit(gitinfo, commit):
    assert check_files.module("identity").software_commit(gitinfo) == commit


@pytest.mark.check("TST-15")
@pytest.mark.parametrize("suite, gitinfo, checkout, expected", [
    ("eindcontrole", "Release 'v4.0.0'", ("v4.0.0", True), PASSED),
    ("eindcontrole", "Branch 'main' @ 540c006", ("v4.0.0", True), REJECTED),
    ("eindcontrole", "Release 'v4.0.0-3-g540c006'", ("v4.0.0", True), REJECTED),
    ("eindcontrole", "Release 'v4.0.0'", ("", True), INCOMPLETE),
    ("eindcontrole", "Release 'v4.0.0'", ("v4.1.0", True), INCOMPLETE),
    ("eindcontrole", "Release 'v4.0.0'", ("v4.0.0", False), INCOMPLETE),
    ("functioneel", "Branch 'main' @ 540c006", ("", True), PASSED),
], ids=["release", "branch", "na-tag", "tests-zonder-tag", "tests-andere-tag", "tests-gewijzigd",
        "functioneel-main"])
def test_software_version(monkeypatch, suite, gitinfo, checkout, expected):
    identity = check_files.module("identity")
    monkeypatch.setattr(identity, "git_info", lambda repo: {"versie": "main", "commit": "1234abc"})
    monkeypatch.setattr(identity, "checkout_tag", lambda repo: checkout)
    check = make_check()
    check.ctx.suite = suite
    check.ctx.run_data["softwareversie"] = f"2026-12-06 ({gitinfo})"
    check.check_objects["identity"].software_gitinfo = gitinfo
    check.ctx.findings.software_commit = "540c006"
    check.check_objects["identity"].check_software_version()
    step = check.ctx.outcomes["Softwareversie"]
    assert step["status"] == expected, step.get("reden")
    assert step["commit"] == "540c006"
    if suite == "functioneel":
        # Tests of another commit than the software: in the report, does not reject
        assert "tests van commit 1234abc" in step["opmerking"]


@pytest.mark.check("TST-15")
@pytest.mark.parametrize("suite, expected", [("eindcontrole", INCOMPLETE), ("functioneel", PASSED)])
def test_software_version_deviating_settings(monkeypatch, suite, expected):
    """Settings changed with --config: a suite that requires a release is incomplete, another
    suite names them in the report."""
    identity = check_files.module("identity")
    monkeypatch.setattr(identity, "git_info", lambda repo: {"versie": "main", "commit": "540c006"})
    monkeypatch.setattr(identity, "checkout_tag", lambda repo: ("v4.0.0", True))
    check = make_check()
    check.ctx.suite = suite
    check.ctx.run_data["softwareversie"] = "2026-12-06 (Release 'v4.0.0')"
    check.ctx.run_data["afwijkende_instellingen"] = ["usb.read_test"]
    check.check_objects["identity"].software_gitinfo = "Release 'v4.0.0'"
    check.ctx.findings.software_commit = "540c006"
    check.check_objects["identity"].check_software_version()
    step = check.ctx.outcomes["Softwareversie"]
    assert step["status"] == expected, step.get("reden")
    assert step["afwijkende_instellingen"] == ["usb.read_test"]
    assert "usb.read_test" in str(step.get("reden") if suite == "eindcontrole" else step["opmerking"])


@pytest.mark.check("TST-15")
def test_software_version_unreadable():
    check = make_check()
    check.ctx.suite = "functioneel"
    check.ctx.run_data["softwareversie"] = "ongeldig"
    check.check_objects["identity"].check_software_version()
    assert check.ctx.outcomes["Softwareversie"]["status"] == INCOMPLETE


@pytest.mark.check("TST-15")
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
    checkout_tag = check_files.module("identity").checkout_tag
    assert checkout_tag(tmp_path) == ("v4.0.0", True)
    (tmp_path / "a.txt").write_text("2", encoding="utf-8")
    assert checkout_tag(tmp_path) == ("v4.0.0", False)    # local change
    git("commit", "-q", "-am", "2")
    assert checkout_tag(tmp_path) == ("", True)           # a commit after the tag


@pytest.mark.check("TST-29")
@pytest.mark.parametrize("on_oradio, expected", [
    (None, INCOMPLETE),
    ("{same}", PASSED),
    ("{minor}.99", PASSED),
    ("3.99.0", REJECTED),
    ("", REJECTED),
], ids=["niet-gelezen", "gelijk", "andere-patch", "andere-minor", "onleesbaar"])
def test_python_version(on_oradio, expected):
    same = (REPO / ".python-version").read_text(encoding="utf-8").strip()
    minor = check_files.module("identity").minor_version(same)
    check = make_check()
    check.ctx.findings.python_on_device = None if on_oradio is None else on_oradio.format(same=same, minor=minor)
    check.check_objects["identity"].check_python()
    step = check.ctx.outcomes["Python"]
    assert step["status"] == expected, step.get("reden")


@pytest.mark.check("TST-30")
@pytest.mark.parametrize("ssid, remove, active, expected", [
    ("Oradio", False, "Oradio", PASSED),
    ("Oradio", False, "Buren", REJECTED),
    ("Oradio", False, "", REJECTED),
    ("", False, "Oradio", SKIPPED),
    ("", True, "Oradio", INCOMPLETE),
], ids=["testwifi", "ander-netwerk", "geen-netwerk", "niet-ingesteld", "verwijderen-zonder-ssid"])
def test_test_wifi(ssid, remove, active, expected):
    check = make_check(test_wifi_ssid=ssid, remove_test_wifi=remove)
    check.check_objects["identity"].test_wifi_check(active)
    assert check.ctx.outcomes["Testwifi"]["status"] == expected


# ---------- Values from Main/ (VOL-01, LGT-01, ID-02) ----------

@pytest.mark.check("TST-21")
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


@pytest.mark.check("TST-22")
@pytest.mark.parametrize("open_, closed, dac_open, dac_closed, seen, expected, in_reason", [
    (400, 10, 3300, 3600, True, PASSED, ""),
    (40, 5, 4095, 4095, True, INCOMPLETE, "onder ALS_MIN"),          # too dark in the room
    (400, 60, 3300, 3600, True, REJECTED, "de Oradio ziet geen donker"),
    (400, 10, 3300, 3300, True, REJECTED, "niet zwakker"),           # DAC did not move
    (400, 10, 2500, 3600, True, REJECTED, "buiten het bereik"),
    (400, 10, None, 3600, True, INCOMPLETE, "niet uitleesbaar"),
    (400, 10, 3300, 3600, False, REJECTED, "niet zichtbaar"),        # tester did not see it
    (None, 10, 3300, 3600, True, REJECTED, "sensor niet uitleesbaar"),
], ids=["goed", "te-donker", "ziet-geen-donker", "dac-gelijk", "dac-buiten-bereik", "dac-onleesbaar",
        "tester-nee", "sensor-onleesbaar"])
def test_light_sensor(open_, closed, dac_open, dac_closed, seen, expected, in_reason):
    light = check_files.module("light")
    status, reason = light.light_verdict(light.LightReadings(open_, closed, dac_open, dac_closed, seen), LIGHT)
    assert status == expected and in_reason in reason


@pytest.mark.check("TST-26")
@pytest.mark.parametrize("suite", ["functioneel", "eindcontrole"])
def test_logs_after_all_checks(suite):
    names = [w if kind == "code" else w["id"] for _, kind, w in plan_module.plan(suite)]
    at_end = {"check_logs_during_test", "check_no_crash", "check_system_after_test"}   # LOG-02, LOG-03, SYS-01
    logs = min(names.index(m) for m in at_end)
    after = [n for n in names[logs + 1:] if n not in after_passed_test() and n not in at_end]
    assert not after, f"na de logs en het systeem na de test: {after}"
    if suite == "eindcontrole":
        assert names[-1] == "check_handover", "de oplevering hoort als allerlaatste"


@pytest.mark.check("TST-27")
@pytest.mark.parametrize("situation, expected", [
    ("gestopt", {"STK-01": INCOMPLETE, "HND-01": INCOMPLETE, "RUN-01": INCOMPLETE}),
    ("niet-geslaagd", {"STK-01": INCOMPLETE, "HND-01": SKIPPED, "RUN-01": PASSED}),
])
def test_report_complete(situation, expected):
    check = make_check()
    check.ctx.args = SimpleNamespace(only=None)
    check.ctx.record_outcome("Oradio4", REJECTED, reason="test")
    if situation == "gestopt":
        check.ctx.run_data["afgebroken"] = "door testpersoon (Ctrl-C of q)"
    else:
        check.ctx.run_data["alle_stappen_uitgevoerd"] = True   # the handover did not run
    checks = check.make_report("Testrobot").checks
    assert {c["id"] for c in plan_module.expected_checks("eindcontrole")} <= set(checks)
    assert checks["ID-01"]["status"] == REJECTED   # what was recorded stays
    for cid, status in expected.items():
        assert checks[cid]["status"] == status, f"{cid}: {checks[cid]}"
        assert cid == "RUN-01" or checks[cid]["opmerking"], f"{cid} zonder reden"
    if situation == "niet-geslaagd":
        assert "geen uitslag vastgelegd" in checks["STK-01"]["opmerking"]


@pytest.mark.check("TST-27")
def test_identity_connection_lost():
    # Choosing just logged in (CON-01); losing the Oradio after that is CON-02 and stops the run
    check = make_check("ssh: connect to host 192.168.1.20 port 22: Connection refused", code=255)
    with pytest.raises(Aborted):
        check.check_objects["identity"].check_connection_identity()
    assert check.ctx.outcomes["Verbinding tijdens test"]["status"] == REJECTED
    assert "Verbinding" not in check.ctx.outcomes and "Oradio4" not in check.ctx.outcomes


@pytest.mark.check("TST-27")
def test_report_aborted_before_handover(monkeypatch):
    # Everything passed, then the Oradio is gone just before the handover: the run is not complete
    check = make_check(code=255)
    check.ctx.args = SimpleNamespace(only=None)
    monkeypatch.setattr(check, "run_code", lambda name: None)
    with pytest.raises(Aborted) as aborted:
        check.run_plan([(0, "code", "check_identity"), (990, "code", "check_handover")])
    check.ctx.run_data["afgebroken"] = str(aborted.value)   # as run() does
    checks = check.make_report("Testrobot").checks
    assert checks["CON-02"]["status"] == REJECTED
    assert checks["RUN-01"]["status"] == INCOMPLETE, checks["RUN-01"]
    for cid in ("HND-01", "HND-05"):
        assert checks[cid]["status"] == INCOMPLETE, f"{cid}: {checks[cid]}"
        assert "niet meer bereikbaar" in checks[cid]["opmerking"]


@pytest.mark.check("TST-28")
def test_speakers_follow_up(monkeypatch):
    answers = iter(["Links bleef stil", "#61", "Klonk gelijk", "#62"])
    check = make_check()
    check.ctx.tester.ui = ConsoleInteraction(user_input=lambda _: next(answers), output=lambda *_: None)
    # Channel 1 belongs left, the tester hears it right; channel 2 right as expected
    heard = iter(["r", "r"])
    monkeypatch.setattr(check.check_objects["speakers"], "play_until_answer", lambda *a: next(heard))
    monkeypatch.setattr(check.ctx.tester, "ask", lambda text: "")
    check.check_objects["speakers"].check_speakers()
    step = check.ctx.outcomes["Luidsprekers"]
    assert step["status"] == REJECTED and step["opmerking"] == "Links bleef stil" and step["issue"] == "#61"
    # Phase: n gives the same follow-up
    monkeypatch.setattr(check.check_objects["speakers"], "play_wav", lambda data, timeout: (0, ""))
    monkeypatch.setattr(check.ctx.tester, "ask", lambda text: "n")
    monkeypatch.setattr(check_files.module("speakers").time, "sleep", lambda s: None)
    check.check_objects["speakers"].check_phase()
    step = check.ctx.outcomes["Fase luidsprekers"]
    assert step["status"] == REJECTED and step["opmerking"] == "Klonk gelijk" and step["issue"] == "#62"
    # Off in the config: skipped, without a question
    check = make_check(phase_test=False)
    check.check_objects["speakers"].check_phase()
    assert check.ctx.outcomes["Fase luidsprekers"]["status"] == SKIPPED


@pytest.mark.check("TST-33")
@pytest.mark.parametrize("host, via_windows", [
    ("oradio.local", True),
    ("oradio-2.local", True),
    ("oradio.example.com", False),         # not .local: the own resolver suffices
    ("x'); Start-Process calc; ('.local", False),
    ("-n.local", False),                   # would be an option of ping.exe
    ("oradio .local", False),
    ("oradio..local", False),
])
def test_only_plain_names_via_windows(monkeypatch, host, via_windows):
    """A name goes into the PowerShell command and to ping.exe only when it is a plain host name;
    any other name is looked up by the own resolver, which runs no command."""
    from oradiotest.real_oradio import connection  # pylint: disable=import-outside-toplevel
    monkeypatch.setattr(connection, "_on_wsl", lambda: True)
    lookup = connection._Lookup(host)  # pylint: disable=protected-access
    methods = [func.__name__ for func, _ in lookup.methods()]
    assert ("via_windows" in methods) == via_windows
    assert ("via_windows_ping" in methods) == via_windows
    assert methods[-1] == "via_system"
