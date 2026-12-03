"""
Testcases als YAML: één bestand per testcase in tests/functioneel/.

Verplichte velden: id, titel, suites, stappen. Elke stap heeft 'doe' en
'verwacht'; optioneel 'actie' (iets dat de test op de Oradio uitvoert),
'vraag' (eigen vraag in plaats van "Klopt dit?") en 'auto' (alleen voor de
simulatie; op een echte Oradio genegeerd).
"""

from pathlib import Path

import yaml

from oradiotest.bediening import Stoppen
from oradiotest.rapport import GESLAAGD, AFGEKEURD, ONVOLLEDIG, OVERGESLAGEN

VERPLICHT = ("id", "titel", "suites", "stappen")


class FouteTestcase(ValueError):
    """Een YAML-bestand mist iets of is ongeldig."""


def laad(map_: Path, suite: str, alleen: list[str] | None = None) -> list[dict]:
    """Alle testcases voor deze suite, gesorteerd op ID."""
    gevonden = []
    for pad in sorted(Path(map_).glob("*.yaml")):
        data = yaml.safe_load(pad.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise FouteTestcase(f"{pad.name}: geen YAML-blok")
        ontbreekt = [v for v in VERPLICHT if v not in data]
        if ontbreekt:
            raise FouteTestcase(f"{pad.name}: mist {', '.join(ontbreekt)}")
        for nr, stap in enumerate(data["stappen"], start=1):
            if not isinstance(stap, dict) or "doe" not in stap or "verwacht" not in stap:
                raise FouteTestcase(f"{pad.name}: stap {nr} mist 'doe' of 'verwacht'")
        if suite in data["suites"] and (not alleen or data["id"] in alleen):
            gevonden.append(data)
    ids = [t["id"] for t in gevonden]
    dubbel = {i for i in ids if ids.count(i) > 1}
    if dubbel:
        raise FouteTestcase(f"Dubbele ID's: {', '.join(sorted(dubbel))}")
    return sorted(gevonden, key=lambda t: t["id"])


def voer_uit(cases: list[dict], bediening) -> list[dict]:
    """
    Loop de testcases stap voor stap door met de tester. Per testcase:
    {id, titel, status, stappen, opmerking, issue}. Met q stopt de run; de rest wordt onvolledig.
    """
    resultaten = []
    gestopt = False
    for case in cases:
        if gestopt:
            resultaten.append({"id": case["id"], "titel": case["titel"], "status": ONVOLLEDIG,
                               "stappen": [], "opmerking": "Run afgebroken", "issue": ""})
            continue
        bediening.zeg(f"\n--- {case['id']}: {case['titel']} ---")
        if case.get("voorwaarde"):
            bediening.zeg(f"Voorwaarde: {case['voorwaarde']}")
        stappen = []
        try:
            for nr, stap in enumerate(case["stappen"], start=1):
                bediening.zeg(f"\nStap {nr}: {stap['doe']}")
                bediening.zeg(f"Verwacht: {str(stap['verwacht']).strip()}")
                a = bediening.beoordeel(stap.get("vraag", "Klopt dit?"))
                stappen.append({"doe": stap["doe"], "verwacht": str(stap["verwacht"]).strip(),
                                "status": a.status, "opmerking": a.opmerking, "issue": a.issue})
        except Stoppen:
            gestopt = True
        statussen = [s["status"] for s in stappen]
        if AFGEKEURD in statussen:
            status = AFGEKEURD
        elif gestopt:
            status = ONVOLLEDIG
        elif statussen and all(s == OVERGESLAGEN for s in statussen):
            status = OVERGESLAGEN
        else:
            status = GESLAAGD
        resultaten.append({
            "id": case["id"], "titel": case["titel"], "status": status, "stappen": stappen,
            "opmerking": "; ".join(s["opmerking"] for s in stappen if s["opmerking"]),
            "issue": ", ".join(s["issue"] for s in stappen if s["issue"])})
    return resultaten
