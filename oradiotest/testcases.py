"""
Testcases als YAML: één bestand per testcase in testcases/.

Verplichte velden: id, titel, suites, stappen. Elke stap heeft 'doe' en
'verwacht'; optioneel 'actie' (iets dat de test op de Oradio uitvoert),
'vraag' (eigen vraag in plaats van "Klopt dit?") en 'auto' (alleen voor de
simulatie; op een echte Oradio genegeerd).
"""

from pathlib import Path

import yaml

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
