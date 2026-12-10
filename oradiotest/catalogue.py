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
@summary:       The catalogue: every check of the Oradio, one YAML file per check in tests/catalogue/.
    The catalogue itself is in Dutch (field names and texts), like the test reports.

    A check describes what the Oradio must do (the agreement) and in which suites that is tested.
    How it is tested is part of it:

      uitvoering   pytest test against the simulation   tests/simulated_oradio/test_volume.py::test_knob_broken
                   Python code on a real Oradio          tests/real_oradio/volume.py::s07_volume
                   (one, or a list; the framework checks CON-01, ID-02, CON-02 and RUN-01 point
                   to oradiotest/real_oradio/)
      stappen      steps on a real Oradio, carried out by oradiotest.testcases

    Fields:
      id, titel, suites      required; the file is named <id>.yaml
      suites                 one or more of: regressie, functioneel, eindcontrole
      volgorde               order on the Oradio (0 = while choosing the Oradio; default 200)
      stap                   name under which the code on the Oradio records the outcome (record_step)
      verwacht               what must happen (required when there are no steps)
      voorwaarde, testdata   with steps only
      herkomst               where the check comes from (a test script or test plan), optional
      na_geslaagde_test      true: the code runs only after a test that passed completely (the
                             handover); every check of that code has it

    Rules (guarded by regression test TST-03):
      - regressie in suites  <=> a pytest test in uitvoering, with @pytest.mark.check("<id>")
      - functioneel or eindcontrole in suites  =>  steps, or code on the Oradio in uitvoering
      - checks of the test library itself (self test) have an ID starting with TST-, no YAML file,
        and live in tests/self_test/; tests against the simulation live in tests/simulated_oradio/
"""

from pathlib import Path

import yaml

FOLDER = Path(__file__).resolve().parent.parent / "tests" / "catalogue"
SIMULATED_ORADIO = "tests/simulated_oradio"  # pytest tests of checks from the catalogue
CODE_FOLDERS = ("tests/real_oradio", "oradiotest/real_oradio")  # code on a real Oradio
SELF_TEST_FOLDER = "tests/self_test"  # pytest tests of TST checks
SUITES = ("regressie", "functioneel", "eindcontrole")
ON_ORADIO = ("functioneel", "eindcontrole")
SELF_TEST = "TST-"          # checks of the test library itself: no YAML
DEFAULT_ORDER = 200      # checks with steps and no volgorde: after the acceptance test steps
FIELDS = {"id", "titel", "herkomst", "suites", "volgorde", "stap", "uitvoering", "verwacht", "voorwaarde", "testdata", "stappen",
          "na_geslaagde_test"}
STEP_FIELDS = {"doe", "verwacht", "vraag", "log", "binnen", "herstart", "actie", "uitvoer", "auto"}


class InvalidCheck(ValueError):
    """A YAML file in the catalogue misses something or is invalid."""


def executions(check: dict) -> list[str]:
    """The field uitvoering as a list (it may be one string)."""
    u = check.get("uitvoering") or []
    return [u] if isinstance(u, str) else list(u)


def _on_oradio(u: str) -> bool:
    return u.startswith(tuple(f"{m}/" for m in CODE_FOLDERS))


def pytest_tests(check: dict) -> list[str]:
    """The pytest tests of this check, as 'tests/simulated_oradio/<file>.py::<function>'."""
    return [u for u in executions(check) if "::" in u and not _on_oradio(u)]


def code_paths(check: dict) -> list[tuple[str, str]]:
    """The code on a real Oradio: (file, method), for example ('tests/real_oradio/volume.py', 's07_volume')."""
    return [(u.partition("::")[0], u.partition("::")[2]) for u in executions(check) if _on_oradio(u)]


def code_on_oradio(check: dict) -> list[str]:
    """The methods of Acceptance (oradiotest.real_oradio) that carry out this check."""
    return [method for _, method in code_paths(check)]


def order(check: dict) -> int:
    """The order (volgorde) of a check on the Oradio; DEFAULT_ORDER without one."""
    return int(check.get("volgorde", DEFAULT_ORDER))


def _validate(path: Path, c: dict) -> None:
    """Raise InvalidCheck when a catalogue file breaks a rule of tests/catalogue/README.md."""
    _validate_fields(path, c)
    _validate_executions(path.name, c)
    _validate_steps(path.name, c)


def _validate_fields(path: Path, c: dict) -> None:
    """The required and known fields, the ID and the suites."""
    name = path.name
    missing = [v for v in ("id", "titel", "suites") if v not in c]
    if missing:
        raise InvalidCheck(f"{name}: mist {', '.join(missing)}")
    if c["id"] != path.stem:
        raise InvalidCheck(f"{name}: id {c['id']} hoort te heten als het bestand ({path.stem})")
    if c["id"].startswith(SELF_TEST):
        raise InvalidCheck(f"{name}: {SELF_TEST}-checks gaan over het testgereedschap en hebben geen YAML")
    unknown = set(c) - FIELDS
    if unknown:
        raise InvalidCheck(f"{name}: onbekend veld {', '.join(sorted(unknown))}")
    if not c["suites"] or set(c["suites"]) - set(SUITES):
        raise InvalidCheck(f"{name}: suites moet een of meer zijn van {', '.join(SUITES)}")


def _validate_executions(name: str, c: dict) -> None:
    """uitvoering: its form and folder, and how it goes with the suites, volgorde and
    na_geslaagde_test."""
    for u in executions(c):
        if "::" not in u or not u.split("::", 1)[0].endswith(".py"):
            raise InvalidCheck(f"{name}: uitvoering '{u}' is niet van de vorm <bestand>.py::<functie of methode>")
        if not (u.startswith(f"{SIMULATED_ORADIO}/") or _on_oradio(u)):
            raise InvalidCheck(f"{name}: uitvoering '{u}' hoort in {SIMULATED_ORADIO}/, {' of '.join(m + '/' for m in CODE_FOLDERS)}")
    if ("regressie" in c["suites"]) != bool(pytest_tests(c)):
        raise InvalidCheck(f"{name}: regressie in suites hoort bij een pytest-test in uitvoering, en andersom")
    if set(c["suites"]) & set(ON_ORADIO) and not (c.get("stappen") or code_on_oradio(c)):
        raise InvalidCheck(f"{name}: functioneel/eindcontrole vraagt stappen of code op de Oradio in uitvoering")
    if code_on_oradio(c) and "volgorde" not in c:
        raise InvalidCheck(f"{name}: code op de Oradio vraagt een volgorde")
    if "na_geslaagde_test" in c and (c["na_geslaagde_test"] is not True or not code_on_oradio(c)):
        raise InvalidCheck(f"{name}: na_geslaagde_test is alleen 'true', bij code op de Oradio")


def _validate_steps(name: str, c: dict) -> None:
    """verwacht without steps, and the fields of every step."""
    if not c.get("stappen") and not c.get("verwacht"):
        raise InvalidCheck(f"{name}: zonder stappen is 'verwacht' verplicht")
    for nr, step in enumerate(c.get("stappen") or [], start=1):
        if not isinstance(step, dict) or "doe" not in step or "verwacht" not in step:
            raise InvalidCheck(f"{name}: stap {nr} mist 'doe' of 'verwacht'")
        unknown = set(step) - STEP_FIELDS
        if unknown:
            raise InvalidCheck(f"{name}: stap {nr} heeft onbekend veld {', '.join(sorted(unknown))}")
        if step.get("herstart") and "actie" in step:
            raise InvalidCheck(f"{name}: stap {nr} heeft 'herstart' en 'actie'; tijdens een herstart kan de test niets uitvoeren")
        if "uitvoer" in step and "actie" not in step:
            raise InvalidCheck(f"{name}: stap {nr} heeft 'uitvoer' zonder 'actie'")


def load(folder: Path = FOLDER) -> list[dict]:
    """All checks, validated, in order (volgorde, then ID)."""
    checks = []
    for path in sorted(Path(folder).glob("*.yaml")):
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise InvalidCheck(f"{path.name}: geen YAML-blok")
        _validate(path, data)
        checks.append(data)
    steps = [c["stap"] for c in checks if c.get("stap")]
    duplicates = {s for s in steps if steps.count(s) > 1}
    if duplicates:
        raise InvalidCheck(f"Dezelfde stap bij meer checks: {', '.join(sorted(duplicates))}")
    after_pass = {m for c in checks if c.get("na_geslaagde_test") for m in code_on_oradio(c)}
    mixed = sorted(c["id"] for c in checks if set(code_on_oradio(c)) & after_pass and not c.get("na_geslaagde_test"))
    if mixed:
        raise InvalidCheck(f"{', '.join(mixed)}: deelt code met een check met na_geslaagde_test, maar heeft die zelf niet")
    return sorted(checks, key=lambda c: (order(c), c["id"]))


def for_suite(checks: list[dict], suite: str) -> list[dict]:
    """The checks of one suite."""
    return [c for c in checks if suite in c["suites"]]


def per_id(checks: list[dict]) -> dict[str, dict]:
    """The checks by ID."""
    return {c["id"]: c for c in checks}
