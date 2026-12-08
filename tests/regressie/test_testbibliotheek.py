"""
Regressie op de testbibliotheek zelf: de catalogus hoort bij de code, en geen geheimen in rapporten.
"""

import ast
import json
import re
from pathlib import Path

import pytest

from oradiotest import catalogus
from oradiotest.rapport import GESLAAGD, MASKER, Rapport

REPO = Path(__file__).resolve().parents[2]


@pytest.mark.check("TST-01", "De catalogus (tests/oradio/) is geldig")
def test_catalogus_geldig():
    # laad() controleert elk bestand: velden, suites, uitvoering, volgorde, stappen
    checks = catalogus.laad()
    assert catalogus.voor_suite(checks, "functioneel"), "Geen checks voor de functionele test"
    assert catalogus.voor_suite(checks, "eindcontrole"), "Geen checks voor de eindcontrole"


@pytest.mark.check("TST-20", "Het rapport maskeert wachtwoorden, tokens en wifinamen")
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


def _markers() -> list[dict]:
    """Elke @pytest.mark.check in tests/regressie/: bestand, functie, check-ID, titel ja/nee."""
    gevonden = []
    for pad in sorted((REPO / "tests" / "regressie").glob("test_*.py")):
        for functie in ast.walk(ast.parse(pad.read_text(encoding="utf-8"))):
            if not isinstance(functie, ast.FunctionDef):
                continue
            for d in functie.decorator_list:
                # alleen pytest.mark.check(...), niet bijvoorbeeld rapport.check(...)
                if (isinstance(d, ast.Call) and isinstance(d.func, ast.Attribute) and d.func.attr == "check"
                        and isinstance(d.func.value, ast.Attribute) and d.func.value.attr == "mark"
                        and d.args and isinstance(d.args[0], ast.Constant)):
                    gevonden.append({"test": f"tests/regressie/{pad.name}::{functie.name}",
                                     "id": d.args[0].value, "titel": len(d.args) > 1})
    return gevonden


@pytest.mark.check("TST-03", "Catalogus en code horen bij elkaar")
def test_catalogus_en_code():
    from oradiotest import eindcontrole as ec  # pylint: disable=import-outside-toplevel
    checks = catalogus.per_id(catalogus.laad())
    markers = _markers()
    assert markers, "Geen @pytest.mark.check gevonden in tests/regressie/"
    fouten = []

    # 1. Elke regressietest: een TST-check zonder YAML (met titel), of een check uit de catalogus
    #    die deze test bij 'uitvoering' noemt.
    for m in markers:
        if m["id"].startswith(catalogus.GEREEDSCHAP):
            if not m["titel"]:
                fouten.append(f"{m['test']}: {m['id']} gaat over het gereedschap en heeft een titel in de marker nodig")
        elif m["id"] not in checks:
            fouten.append(f"{m['test']}: {m['id']} heeft geen tests/oradio/{m['id']}.yaml"
                          f" (of begint met {catalogus.GEREEDSCHAP} als het om het gereedschap gaat)")
        elif m["test"] not in catalogus.pytest_tests(checks[m["id"]]):
            fouten.append(f"{m['test']}: staat niet bij 'uitvoering' in tests/oradio/{m['id']}.yaml")

    # 2. Elke pytest-test in de catalogus bestaat en heeft de marker met dezelfde ID
    per_test = {m["test"]: m["id"] for m in markers}
    for c in checks.values():
        for test in catalogus.pytest_tests(c):
            if per_test.get(test) != c["id"]:
                fouten.append(f"{c['id']}.yaml: {test} bestaat niet of heeft geen @pytest.mark.check(\"{c['id']}\")")

    # 3. Elke eindcontrole-code in de catalogus bestaat
    for c in checks.values():
        for methode in catalogus.eindcontrole_code(c):
            if not callable(getattr(ec.FinalCheck, methode, None)):
                fouten.append(f"{c['id']}.yaml: eindcontrole.{methode} bestaat niet")

    # 4. Elke stapnaam die de eindcontrole vastlegt, hoort bij een check; en elke 'stap' in de
    #    catalogus komt in de code voor (anders legt niemand die uitslag vast)
    bron = (REPO / "oradiotest" / "eindcontrole.py").read_text(encoding="utf-8")
    vastgelegd = set(re.findall(r'record_step\(\s*"([^"]+)"', bron))
    vastgelegd |= set(re.findall(r'classify_logs\(\s*"([^"]+)"', bron))
    stappen = {c["stap"] for c in checks.values() if c.get("stap")}
    fouten += [f"eindcontrole.py legt '{n}' vast, maar geen check heeft die stap" for n in sorted(vastgelegd - stappen)]
    fouten += [f"stap '{n}' komt niet voor in eindcontrole.py" for n in sorted(stappen) if f'"{n}"' not in bron]

    assert not fouten, "\n".join(fouten)
