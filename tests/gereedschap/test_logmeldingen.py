"""
Regressie op de logmeldingen in de catalogus: de stappen wachten op een regel in oradio.log, dus
die regel moet de Oradio4-code ook echt schrijven.

Een ontbrekende stick: de toestandsmachine (Main/oradio_control.py) schrijft dan op INFO-niveau
"Transition to <toestand> blocked (USB absent)". De overgang naar StateUSBAbsent zelf staat alleen op
DEBUG, dus een regel "→ StateUSBAbsent" verschijnt nooit; daar wachtte een stap anders tevergeefs op
(tot 180 s) en keurde hij af.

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


def _harnas():
    pad = REPO / "tests" / "unit" / "test_state_machine_race.py"
    spec = importlib.util.spec_from_file_location("oradiotest_harnas_toestandsmachine", pad)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _info(recorder) -> list[str]:
    return [tekst for niveau, tekst in recorder.log if niveau == "info"]


@pytest.mark.check("TST-24", "Stappen: de logmelding voor een ontbrekende stick schrijft de Oradio4 echt")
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

    # Elke stap in de catalogus die op een ontbrekende stick wacht, gebruikt die melding
    fout = []
    for c in catalogus.laad():
        for nr, stap in enumerate(c.get("stappen") or [], start=1):
            log = stap.get("log", [])
            for melding in log if isinstance(log, list) else [log]:
                if ("USBAbsent" in melding or "USB absent" in melding) and melding != STICK_WEG:
                    fout.append(f"{c['id']} stap {nr}: '{melding}' in plaats van '{STICK_WEG}'")
    assert not fout, "\n".join(fout)
