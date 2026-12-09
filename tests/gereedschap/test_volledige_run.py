"""
Regressie op het raamwerk in oradiotest/op_oradio/ en de checks in tests/op_oradio/: een volledige
run van de functionele test en de eindcontrole tegen een nep-Oradio, zonder hardware.

De nep-Oradio (nep_oradio/bin/) is een nep-ssh die elk commando lokaal uitvoert, met een thuismap
die op een Oradio lijkt (~/Oradio4/Main, constants.env, logging/oradio.log) en nep-versies van de
commando's die de checks gebruiken (amixer, lsblk, dd, systemctl, ...). Het versiebestand
(/var/log/oradio_sw_version.log, door de test geschreven) en de stick (/media/oradio, uit
nep_oradio/root/) staan in de nep-Oradio; zo hangt de
test niet af van wat er op de computer staat die hem draait. De tester wordt nagespeeld
met vaste antwoorden.

Wat deze test vangt: fouten in het script zelf (een verkeerd pad, een ontbrekende import, een
methode die na een verhuizing niet meer bestaat). Die vallen anders pas op een echte Oradio op.
Of de Oradio goed is, toetst hij niet: op de nep-Oradio wordt een deel van de checks afgekeurd of
onvolledig, en dat hoort zo.
"""

import argparse
import json
import os
import re
import shutil
import stat
import sys
import time
from pathlib import Path

import pytest

from oradiotest import op_oradio as ec
from oradiotest.op_oradio import run as run_module

REPO = Path(__file__).resolve().parents[2]
NEP = Path(__file__).with_name("nep_oradio")
BRONNEN = ("Main/gpio_service.py", "Main/volume_control.py", "Main/backlight_service.py")


def _nep_oradio(map_: Path) -> Path:
    """Bouw de nep-Oradio in map_: bin/ met de nep-commando's en home/ met ~/Oradio4."""
    bin_ = map_ / "bin"
    bin_.mkdir(parents=True)
    for bron in (NEP / "bin").iterdir():
        doel = bin_ / bron.name
        # Zonder \r (een checkout op Windows) en uitvoerbaar (git op Windows bewaart dat niet)
        doel.write_bytes(bron.read_bytes().replace(b"\r\n", b"\n"))
        doel.chmod(doel.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    # Bestanden buiten de thuismap: de stick en het versiebestand (de nep-ssh wijst ernaar).
    # Het versiebestand wordt hier geschreven: een map var/ valt onder de .gitignore van de repo.
    shutil.copytree(NEP / "root", map_ / "root")
    versie = map_ / "root" / "var" / "log" / "oradio_sw_version.log"
    versie.parent.mkdir(parents=True)
    versie.write_text('{"dtstamp":"2026-11-30-10-00","gitinfo":"Release v4.0.0"}', encoding="utf-8")
    oradio4 = map_ / "home" / "Oradio4"
    (oradio4 / "Main").mkdir(parents=True)
    (oradio4 / "logging").mkdir()
    (oradio4 / "logging" / "oradio.log").write_text("", encoding="utf-8")
    for bestand in (*BRONNEN, "constants.env"):
        shutil.copy(REPO / bestand, oradio4 / bestand)
    # De Python van de Oradio-venv, met de nep-smbus2 uit de simulatie
    venv = map_ / "home" / ".venv" / "bin"
    venv.mkdir(parents=True)
    (venv / "python3").write_text(
        f'#!/bin/bash\nPYTHONPATH="{REPO / "oradiotest" / "simulatie" / "modules"}" exec "{sys.executable}" "$@"\n',
        encoding="utf-8")
    (venv / "python3").chmod(0o755)
    (map_ / "log").write_text("", encoding="utf-8")
    return bin_


class NepTester:
    """Speelt de tester na: bij elke vraag een vast antwoord, en alle vragen bewaard."""
    ANTWOORDEN = [
        (r"'Front Left'", "l"),
        (r"'Front Right'", "r"),
        (r"Klonk de EERSTE toon", "j"),
        (r"Wifi-netwerk \(SSID\) van de klant", "Klantnet"),
        (r"Wachtwoord van 'Klantnet'", "geheim123"),
        (r"Oradio Identifier", "TEST-ORADIO"),
        (r"\[p=", "t"),        # RMS-omgeving: test
        (r"\[a=", "m"),        # bewaartermijn: afgelopen maand
        (r"Naam van de", "Testrobot"),
        (r"\[j/n/q\]", "j"),
    ]
    MAX_VRAGEN = 200   # een vraag die steeds terugkomt, laat de test falen in plaats van hangen

    def __init__(self):
        self.vragen: list[str] = []

    def __call__(self, prompt: str, secret: bool = False) -> str:
        self.vragen.append(prompt)
        if len(self.vragen) > self.MAX_VRAGEN:
            raise EOFError(f"meer dan {self.MAX_VRAGEN} vragen; de laatste: {prompt!r}")
        for patroon, antwoord in self.ANTWOORDEN:
            if re.search(patroon, prompt):
                return antwoord
        return ""   # Enter


def _run(tmp_path, monkeypatch, suite: str) -> tuple[dict, NepTester]:
    bin_ = _nep_oradio(tmp_path / "oradio")
    monkeypatch.setenv("NEP_ORADIO", str(tmp_path / "oradio"))
    monkeypatch.setenv("NEP_PYTHON", sys.executable)
    monkeypatch.setenv("NEP_PY_VERSION", (REPO / ".python-version").read_text(encoding="utf-8").strip())
    monkeypatch.setenv("PATH", f"{bin_}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("ORADIO_SSH_PW", "x")
    config = tmp_path / "config.json"
    config.write_text(json.dumps({
        "rms": {"automatic": False}, "volume": {"timeout_s": 1}, "fresh_start_timeout_s": 10,
        "test_wifi_return_timeout_s": 3, "approved_versions": ["v4.0.0"],
        "music_overview": {"enabled": False}}), encoding="utf-8")

    tester = NepTester()
    # Elke plek die de tester iets vraagt, leest via read_line
    for module in (ec.basis, run_module, ec.module("oplevering")):
        monkeypatch.setattr(module, "read_line", tester)
    # Op de nep-Oradio verschijnen de meeste logmeldingen nooit: niet de volle tijd wachten
    origineel = ec.basis.Basis.wait_for_log
    monkeypatch.setattr(ec.basis.Basis, "wait_for_log",
                        lambda self, patronen, sinds, timeout: origineel(self, patronen, sinds, min(timeout, 0.3)))
    # De nep-Oradio start niet opnieuw op: niet de volle tijd op een herstart wachten
    herstart = run_module.TestcaseOradio.wacht_op_herstart
    monkeypatch.setattr(run_module.TestcaseOradio, "wacht_op_herstart",
                        lambda self, voor, binnen: herstart(self, voor, min(binnen, 0.3)))
    # Wachten op de tester of de sensor hoeft hier niet: elke pauze kort
    slaap = time.sleep
    monkeypatch.setattr(time, "sleep", lambda s: slaap(min(s, 0.05)))
    # De oplevering ook draaien als niet alles geslaagd is (op de nep-Oradio is dat nooit zo)
    monkeypatch.setattr(run_module, "NA_GESLAAGDE_TEST", set())

    # Bijhouden welke code van het plan echt gedraaid heeft
    tester.gedraaid = []
    for _, soort, methode in ec.plan(suite, None):
        if soort == "code":
            def spion(self, *a, _m=methode, _f=getattr(ec.FinalCheck, methode), **k):
                tester.gedraaid.append(_m)
                return _f(self, *a, **k)
            monkeypatch.setattr(ec.FinalCheck, methode, spion)

    rapporten = tmp_path / "rapporten"
    args = argparse.Namespace(host="127.0.0.1", config=str(config), gebruiker=None,
                              rapporten=str(rapporten), alleen=None)
    run_module.start(args, suite)
    [pad] = rapporten.glob(f"{suite}_*.json")
    return json.loads(pad.read_text(encoding="utf-8")), tester


@pytest.mark.parametrize("suite", ["functioneel", "eindcontrole"])
@pytest.mark.check("TST-23", "Op de Oradio: een volledige run tegen een nep-Oradio, zonder fout in het script")
def test_volledige_run(tmp_path, monkeypatch, suite):
    rapport, tester = _run(tmp_path, monkeypatch, suite)
    checks = rapport["checks"]

    # De run is niet afgebroken, alle code uit het plan heeft gedraaid (de keuze van de Oradio en
    # de run zelf vallen erbuiten), en elke check met stappen heeft een uitslag
    assert "afgebroken" not in rapport["extra"], rapport["extra"]["afgebroken"]
    plan = ec.plan(suite, None)
    code = [m for _, soort, m in plan if soort == "code"]
    assert tester.gedraaid == code, f"niet gedraaid: {[m for m in code if m not in tester.gedraaid]}"
    stappen = {c["id"] for _, soort, c in plan if soort == "stappen"}
    assert stappen - set(checks) == set(), f"geen uitslag voor: {sorted(stappen - set(checks))}"

    # Geen enkele check onvolledig door een fout in het script
    fouten = {cid: c["opmerking"] for cid, c in checks.items() if "fout in het script" in json.dumps(c)}
    assert not fouten, "\n".join(f"{cid}: {opmerking}" for cid, opmerking in fouten.items())

    # De onderdelen die altijd moeten werken, doen dat ook op de nep-Oradio
    for cid in ("ID-01", "ID-02", "ID-03", "SW-01", "SYS-02"):
        assert checks[cid]["status"] == "geslaagd", f"{cid}: {checks[cid]}"
    if suite == "eindcontrole":
        assert any("Oradio Identifier" in v for v in tester.vragen), "de oplevering is niet gedraaid"
        assert "geheim123" not in json.dumps(rapport), "wachtwoord van de klantwifi in het rapport"
