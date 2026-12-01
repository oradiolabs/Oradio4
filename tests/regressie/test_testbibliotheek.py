"""
Regressie op de testbibliotheek zelf: geldige testcases en geen geheimen in rapporten.
"""

import json
from pathlib import Path

import pytest

from oradiotest import testcases
from oradiotest.rapport import Rapport, GESLAAGD, MASKER

REPO = Path(__file__).resolve().parents[2]


@pytest.mark.check("TST-01", "Alle YAML-testcases zijn geldig en hebben unieke ID's")
@pytest.mark.parametrize("suite", ["functioneel", "eindcontrole"])
def test_testcases_geldig(suite):
    cases = testcases.laad(REPO / "testcases", suite)
    assert cases, f"Geen testcases voor de suite {suite}"


@pytest.mark.check("RPT-01", "Het rapport maskeert wachtwoorden, tokens en wifinamen")
def test_geen_geheimen(tmp_path):
    rapport = Rapport(suite="test", software={"versie": "x", "commit": "y"},
                      apparaat={"serienummer": "123"}, bediening="mocks")
    rapport.check("HND-01", "Klantwifi ingesteld", GESLAAGD,
                  bewijs={"ssid": "Familie Jansen", "password": "geheim123", "signaal": 70},
                  opmerking="nmcli con add ... psk=geheim123")
    pad = rapport.schrijf(tmp_path)

    tekst = "".join(p.read_text(encoding="utf-8") for p in tmp_path.glob("*.json")) + \
        "".join(p.read_text(encoding="utf-8") for p in tmp_path.glob("*.txt"))
    assert "geheim123" not in tekst
    assert "Familie Jansen" not in tekst
    bewijs = json.loads(pad.read_text(encoding="utf-8"))["checks"]["HND-01"]["bewijs"]
    assert bewijs == {"ssid": MASKER, "password": MASKER, "signaal": 70}
