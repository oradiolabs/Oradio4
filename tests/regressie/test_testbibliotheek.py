"""
Regressie op de testbibliotheek zelf: geldige testcases en geen geheimen in rapporten.
"""

import json
from pathlib import Path

import pytest

from oradiotest import testcases
from oradiotest.rapport import Rapport, GESLAAGD, MASKER

REPO = Path(__file__).resolve().parents[2]


@pytest.mark.check("TST-01", "Alle YAML-testcases zijn geldig en hebben unieke ID's", technisch=True)
def test_testcases_geldig():
    # laad() controleert elk bestand, ook die niet bij deze suite horen
    assert testcases.laad(REPO / "tests" / "functioneel", "functioneel"), "Geen testcases voor de functionele test"


@pytest.mark.check("TST-02", "Eindcontrole: elke stap heeft een unieke check-ID", technisch=True)
def test_stap_ids_uniek():
    from oradiotest.eindcontrole import STAP_IDS  # pylint: disable=import-outside-toplevel
    ids = [cid for cid, _ in STAP_IDS.values()]
    assert len(ids) == len(set(ids)), "Dubbele check-ID in STAP_IDS"


@pytest.mark.check("RPT-01", "Het rapport maskeert wachtwoorden, tokens en wifinamen", technisch=True)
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


def _regressie_checks() -> list[tuple[str, str, bool]]:
    """(bestand, check-ID, technisch) voor elke @pytest.mark.check in tests/regressie/."""
    import ast  # pylint: disable=import-outside-toplevel
    gevonden = []
    for pad in sorted((REPO / "tests" / "regressie").glob("test_*.py")):
        for knoop in ast.walk(ast.parse(pad.read_text(encoding="utf-8"))):
            # alleen pytest.mark.check(...), niet bijvoorbeeld rapport.check(...)
            if (isinstance(knoop, ast.Call) and isinstance(knoop.func, ast.Attribute)
                    and knoop.func.attr == "check" and isinstance(knoop.func.value, ast.Attribute)
                    and knoop.func.value.attr == "mark" and knoop.args
                    and isinstance(knoop.args[0], ast.Constant)):
                technisch = any(k.arg == "technisch" and isinstance(k.value, ast.Constant) and k.value.value
                                for k in knoop.keywords)
                gevonden.append((pad.name, knoop.args[0].value, technisch))
    return gevonden


@pytest.mark.check("TST-03", "ID-regel: elke regressietest hoort bij een functionele testcase of is technisch",
                   technisch=True)
def test_id_regel():
    from oradiotest.eindcontrole import STAP_IDS  # pylint: disable=import-outside-toplevel
    functioneel = {c["id"] for c in testcases.laad(REPO / "tests" / "functioneel", "functioneel")}
    functioneel |= {cid for cid, _ in STAP_IDS.values() if not cid.startswith("HND-")}
    checks = _regressie_checks()
    assert checks, "Geen @pytest.mark.check gevonden in tests/regressie/"
    zonder = [f"{cid} ({bestand})" for bestand, cid, technisch in checks
              if not technisch and cid not in functioneel]
    assert not zonder, ("Geen functionele testcase voor: " + ", ".join(zonder)
                        + ". Voeg een YAML-testcase met dit ID toe aan tests/functioneel/,"
                        " of markeer de test met technisch=True.")
