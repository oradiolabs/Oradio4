"""
Regressie op de logmeldingen in de catalogus: de stappen wachten op een regel in oradio.log, dus
die regel moet de Oradio4-code ook echt schrijven.

Een ontbrekende stick: de toestandsmachine (Main/oradio_control.py) schrijft dan op INFO-niveau
"Transition to <toestand> blocked (USB absent)". De overgang naar StateUSBAbsent zelf staat alleen op
DEBUG, dus een regel "→ StateUSBAbsent" verschijnt nooit; daar wachtte een stap anders tevergeefs op
(tot 180 s) en keurde hij af.

Opstarten met een stick: normaal is de stick gemeld voordat de opstarttimer (5 s) afloopt, en dan
schrijft de Oradio4 alleen "State changed: StateStartUp → StateIdle". De regel "USB state known:
finishing start-up" komt er alleen bij als de melding van de stick later komt dan de timer.

De toestandsmachine wordt gedraaid met het harnas van tests/unit/test_state_machine_race.py:
de echte klasse uit Main/, met nep-leds, nep-MPD en een log die alles opschrijft.
"""

import importlib.util
import time
from pathlib import Path

import pytest

from oradiotest import catalogus

REPO = Path(__file__).resolve().parents[2]
STICK_WEG = "blocked (USB absent)"
OPGESTART = "StateStartUp → StateIdle"


def _harnas():
    pad = REPO / "tests" / "unit" / "test_state_machine_race.py"
    spec = importlib.util.spec_from_file_location("oradiotest_harnas_toestandsmachine", pad)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _info(recorder) -> list[str]:
    return [tekst for niveau, tekst in recorder.log if niveau == "info"]


@pytest.mark.check("TST-24", "Stappen: de logmeldingen voor stick weg en opgestart schrijft de Oradio4 echt")
def test_stick_weg_in_de_log():
    harnas = _harnas()
    recorder = harnas._Recorder()  # pylint: disable=protected-access
    toestandsmachine, ns = harnas._load(recorder)  # pylint: disable=protected-access

    # Stick eruit tijdens muziek, stop, rust en webradio (USB-06, USB-07, USB-08)
    for begin in ("StatePlay", "StateStop", "StateIdle", "StatePreset3"):
        recorder.clear()
        ns["usb_present"].set()
        machine = toestandsmachine()
        machine.state = begin
        ns["usb_present"].clear()
        machine.transition("StateUSBAbsent")
        time.sleep(0.1)
        assert machine.state == "StateUSBAbsent", begin
        assert any(STICK_WEG in r for r in _info(recorder)), f"{begin}: {_info(recorder)}"

    # Opstarten zonder (bruikbare) stick (USB-02, USB-03, USB-05)
    recorder.clear()
    machine = toestandsmachine()
    machine.state = "StateStartUp"
    ns["usb_present"].clear()
    ns["startup_idle_held"].set()
    machine.release_startup()
    time.sleep(0.1)
    assert machine.state == "StateUSBAbsent"
    assert any(STICK_WEG in r for r in _info(recorder)), f"opstarten: {_info(recorder)}"

    # Opstarten met een stick (USB-04): de stick is gemeld voor de timer afloopt, of erna
    for laat in (False, True):
        recorder.clear()
        ns["usb_present"].set()
        ns["startup_idle_held"].clear()
        if laat:
            ns["usb_known"].clear()
        else:
            ns["usb_known"].set()
        machine = toestandsmachine()
        machine.state = "StateStartUp"
        machine.transition("StateIdle")          # de opstarttimer loopt af
        if laat:
            ns["usb_known"].set()
            machine.release_startup()            # de melding van de stick komt nu pas
        time.sleep(0.1)
        assert machine.state == "StateIdle", laat
        assert any(OPGESTART in r for r in _info(recorder)), f"stick {'laat' if laat else 'op tijd'}: {_info(recorder)}"

    # Elke stap in de catalogus die op een ontbrekende stick of op het einde van het opstarten
    # wacht, gebruikt die melding
    fout = []
    for c in catalogus.laad():
        for nr, stap in enumerate(c.get("stappen") or [], start=1):
            log = stap.get("log", [])
            for melding in log if isinstance(log, list) else [log]:
                if ("USBAbsent" in melding or "USB absent" in melding) and melding != STICK_WEG:
                    fout.append(f"{c['id']} stap {nr}: '{melding}' in plaats van '{STICK_WEG}'")
                if ("start-up" in melding or "StateStartUp" in melding) and melding != OPGESTART:
                    fout.append(f"{c['id']} stap {nr}: '{melding}' in plaats van '{OPGESTART}'")
    assert not fout, "\n".join(fout)


@pytest.mark.check("TST-25", "Stappen: na een herstart telt alleen de log van die opstart, ook met een achterlopende klok")
def test_log_van_deze_opstart(tmp_path):
    import os  # pylint: disable=import-outside-toplevel
    import subprocess  # pylint: disable=import-outside-toplevel
    import sys  # pylint: disable=import-outside-toplevel

    from oradiotest.op_oradio import basis  # pylint: disable=import-outside-toplevel

    # De markering waarop de log per opstart wordt gesneden, schrijft de Oradio4 bij elke start
    bron = (REPO / "Main" / "oradio_control.py").read_text(encoding="utf-8")
    assert 'log_startup_step("imports done")' in bron and 'oradio_log.info("STARTUP %' in bron

    # Een vorige opstart (in oradio.log.1 en oradio.log), dan een nieuwe met een klok die een uur achterloopt
    log = tmp_path / "Oradio4" / "logging"
    log.mkdir(parents=True)
    (log / "oradio.log.1").write_text(
        "2026-12-09 10:00:00 - MainThread - oradio_control.py:224 - INFO - STARTUP imports done at 3.10s\n"
        "2026-12-09 10:00:09 - Thread - oradio_control.py:711 - INFO - Transition to StateIdle blocked (USB absent)\n",
        encoding="utf-8")
    (log / "oradio.log").write_text(
        "2026-12-09 10:20:00 - Thread - oradio_control.py:709 - INFO - State changed: StateIdle → StatePlay\n"
        "\x1b[32m2026-12-09 09:25:00 - MainThread - oradio_control.py:224 - INFO - STARTUP imports done at 3.05s\x1b[0m\n"
        "2026-12-09 09:25:08 - Thread - oradio_control.py:709 - INFO - State changed: StateStartUp → StateIdle\n",
        encoding="utf-8")

    def lees(sinds: str) -> list[str]:
        uit = subprocess.run([sys.executable, "-c", basis.LOG_PY, sinds], capture_output=True, text=True,
                             env={**os.environ, "HOME": str(tmp_path)}, check=True).stdout
        return [r for r in uit.splitlines() if r]

    regels = lees("opstart")
    assert len(regels) == 2 and "STARTUP imports done" in regels[0] and "StateStartUp → StateIdle" in regels[1]
    assert not any("blocked (USB absent)" in r for r in regels)   # niet uit de vorige opstart
    # Met een tijdstip (zoals vóór deze wijziging) vallen de regels van de nieuwe opstart weg
    na_stroom = str(int(time.mktime(time.strptime("2026-12-09 10:30:00", "%Y-%m-%d %H:%M:%S"))))
    assert lees(na_stroom) == []
