"""
De catalogus: alle checks over de Oradio, één YAML-bestand per check in tests/catalogus/.

Een check beschrijft wat de Oradio moet doen (de afspraak) en in welke suites dat getoetst wordt.
Hoe hij getoetst wordt, staat erbij:

  uitvoering   pytest-test tegen de simulatie     tests/simulatie/test_volume.py::test_knop_kapot
               Python-code op een echte Oradio    tests/op_oradio/volume.py::s07_volume
               (één of een lijst; de raamwerk-checks CON-01, ID-02, CON-02 en RUN-01 wijzen
               naar oradiotest/op_oradio/)
  stappen      stappen op een echte Oradio, uitgevoerd door oradiotest.testcases

Velden:
  id, titel, suites      verplicht; het bestand heet <id>.yaml
  suites                 een of meer van: regressie, functioneel, eindcontrole
  volgorde               volgorde op de Oradio (0 = bij het kiezen van de Oradio; standaard 200)
  stap                   naam waaronder de code op de Oradio de uitslag vastlegt (record_step)
  verwacht               wat er moet gebeuren (verplicht als er geen stappen zijn)
  voorwaarde, testdata   alleen bij stappen

Regels (bewaakt door regressietest TST-03):
  - regressie in suites  <=> een pytest-test in uitvoering, met @pytest.mark.check("<id>")
  - functioneel of eindcontrole in suites  =>  stappen of code op de Oradio in uitvoering
  - checks over het testgereedschap zelf hebben een ID die met TST- begint, géén YAML-bestand,
    en staan in tests/gereedschap/; tests tegen de simulatie staan in tests/simulatie/
"""

from pathlib import Path

import yaml

MAP = Path(__file__).resolve().parent.parent / "tests" / "catalogus"
SIMULATIE = "tests/simulatie"  # pytest-tests van checks uit de catalogus
CODE_MAPPEN = ("tests/op_oradio", "oradiotest/op_oradio")  # code op een echte Oradio
GEREEDSCHAP_MAP = "tests/gereedschap"  # pytest-tests van TST-checks
SUITES = ("regressie", "functioneel", "eindcontrole")
OP_ORADIO = ("functioneel", "eindcontrole")
GEREEDSCHAP = "TST-"          # checks over de testbibliotheek zelf: geen YAML
STANDAARD_VOLGORDE = 200      # stappen-checks zonder volgorde: na de stappen van de eindcontrole
VELDEN = {"id", "titel", "suites", "volgorde", "stap", "uitvoering", "verwacht", "voorwaarde", "testdata", "stappen"}
STAP_VELDEN = {"doe", "verwacht", "vraag", "log", "binnen", "herstart", "actie", "uitvoer", "auto"}


class FouteCheck(ValueError):
    """Een YAML-bestand in de catalogus mist iets of is ongeldig."""


def uitvoeringen(check: dict) -> list[str]:
    u = check.get("uitvoering") or []
    return [u] if isinstance(u, str) else list(u)


def _op_oradio(u: str) -> bool:
    return u.startswith(tuple(f"{m}/" for m in CODE_MAPPEN))


def pytest_tests(check: dict) -> list[str]:
    """De pytest-tests van deze check, als 'tests/simulatie/<bestand>.py::<functie>'."""
    return [u for u in uitvoeringen(check) if "::" in u and not _op_oradio(u)]


def code_paden(check: dict) -> list[tuple[str, str]]:
    """De code op een echte Oradio: (bestand, methode), bijvoorbeeld ('tests/op_oradio/volume.py', 's07_volume')."""
    return [tuple(u.split("::", 1)) for u in uitvoeringen(check) if _op_oradio(u)]


def code_op_oradio(check: dict) -> list[str]:
    """De methodes van FinalCheck (oradiotest.op_oradio) die deze check uitvoeren."""
    return [methode for _, methode in code_paden(check)]


def volgorde(check: dict) -> int:
    return int(check.get("volgorde", STANDAARD_VOLGORDE))


def _controleer(pad: Path, c: dict) -> None:
    naam = pad.name
    ontbreekt = [v for v in ("id", "titel", "suites") if v not in c]
    if ontbreekt:
        raise FouteCheck(f"{naam}: mist {', '.join(ontbreekt)}")
    if c["id"] != pad.stem:
        raise FouteCheck(f"{naam}: id {c['id']} hoort te heten als het bestand ({pad.stem})")
    if c["id"].startswith(GEREEDSCHAP):
        raise FouteCheck(f"{naam}: {GEREEDSCHAP}-checks gaan over het testgereedschap en hebben geen YAML")
    onbekend = set(c) - VELDEN
    if onbekend:
        raise FouteCheck(f"{naam}: onbekend veld {', '.join(sorted(onbekend))}")
    if not c["suites"] or set(c["suites"]) - set(SUITES):
        raise FouteCheck(f"{naam}: suites moet een of meer zijn van {', '.join(SUITES)}")
    for u in uitvoeringen(c):
        if "::" not in u or not u.split("::", 1)[0].endswith(".py"):
            raise FouteCheck(f"{naam}: uitvoering '{u}' is niet van de vorm <bestand>.py::<functie of methode>")
        if not (u.startswith(f"{SIMULATIE}/") or _op_oradio(u)):
            raise FouteCheck(f"{naam}: uitvoering '{u}' hoort in {SIMULATIE}/, {' of '.join(m + '/' for m in CODE_MAPPEN)}")
    if ("regressie" in c["suites"]) != bool(pytest_tests(c)):
        raise FouteCheck(f"{naam}: regressie in suites hoort bij een pytest-test in uitvoering, en andersom")
    if set(c["suites"]) & set(OP_ORADIO) and not (c.get("stappen") or code_op_oradio(c)):
        raise FouteCheck(f"{naam}: functioneel/eindcontrole vraagt stappen of code op de Oradio in uitvoering")
    if code_op_oradio(c) and "volgorde" not in c:
        raise FouteCheck(f"{naam}: code op de Oradio vraagt een volgorde")
    if not c.get("stappen") and not c.get("verwacht"):
        raise FouteCheck(f"{naam}: zonder stappen is 'verwacht' verplicht")
    for nr, stap in enumerate(c.get("stappen") or [], start=1):
        if not isinstance(stap, dict) or "doe" not in stap or "verwacht" not in stap:
            raise FouteCheck(f"{naam}: stap {nr} mist 'doe' of 'verwacht'")
        onbekend = set(stap) - STAP_VELDEN
        if onbekend:
            raise FouteCheck(f"{naam}: stap {nr} heeft onbekend veld {', '.join(sorted(onbekend))}")
        if stap.get("herstart") and "actie" in stap:
            raise FouteCheck(f"{naam}: stap {nr} heeft 'herstart' en 'actie'; tijdens een herstart kan de test niets uitvoeren")
        if "uitvoer" in stap and "actie" not in stap:
            raise FouteCheck(f"{naam}: stap {nr} heeft 'uitvoer' zonder 'actie'")


def laad(map_: Path = MAP) -> list[dict]:
    """Alle checks, gecontroleerd, in volgorde (volgorde, dan ID)."""
    checks = []
    for pad in sorted(Path(map_).glob("*.yaml")):
        data = yaml.safe_load(pad.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise FouteCheck(f"{pad.name}: geen YAML-blok")
        _controleer(pad, data)
        checks.append(data)
    stappen = [c["stap"] for c in checks if c.get("stap")]
    dubbel = {s for s in stappen if stappen.count(s) > 1}
    if dubbel:
        raise FouteCheck(f"Dezelfde stap bij meer checks: {', '.join(sorted(dubbel))}")
    return sorted(checks, key=lambda c: (volgorde(c), c["id"]))


def voor_suite(checks: list[dict], suite: str) -> list[dict]:
    return [c for c in checks if suite in c["suites"]]


def per_id(checks: list[dict]) -> dict[str, dict]:
    return {c["id"]: c for c in checks}
