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
                   Python code on a real Oradio          tests/real_oradio/volume.py::check_volume
                   (one, or a list; the framework checks CON-01, ID-01, ID-02, CON-02 and RUN-01 point
                   to oradiotest/real_oradio/)
      stappen      steps on a real Oradio, carried out by oradiotest.testcases

    The fields of a check and of a step, and the rules that link the catalogue and the code
    (guarded by regression test TST-03), are in tests/catalogue/README.md; FIELDS and STEP_FIELDS
    below are the ones accepted.
"""

import re
from pathlib import Path

import yaml

from oradiotest.suites import ON_ORADIO, ON_SIMULATION, SUITES

FOLDER = Path(__file__).resolve().parent.parent / "tests" / "catalogue"
SIMULATED_ORADIO = "tests/simulated_oradio"  # pytest tests of checks from the catalogue
CODE_FOLDERS = ("tests/real_oradio", "oradiotest/real_oradio")  # code on a real Oradio
SELF_TEST_FOLDER = "tests/self_test"  # pytest tests of TST checks
SELF_TEST_TITLES = FOLDER.parent / "self_test" / "titles.yaml"  # TST ID -> title
LOG_MESSAGES = FOLDER.parent / "log_messages.yaml"  # how the log checks judge a line, and why
LOG_MESSAGE_KINDS = ("afkeuren", "systeem", "oradio")  # rejecting, known system, known Oradio
LOG_MESSAGE_FIELDS = {"patroon", "reden"}
SELF_TEST = "TST-"          # checks of the test library itself: no YAML
DEFAULT_ORDER = 200      # volgorde of a check that does not run on a real Oradio (regression only)
# The fields of a check, in the order every file has them: what (the agreement), where and when
# (suites, order), how (code, or steps for a tester). A blank line separates the blocks.
FIELD_BLOCKS = (("id", "titel", "herkomst", "verwacht"),
                ("suites", "volgorde"),
                ("uitvoering", "uitslag", "na_geslaagde_test", "voorwaarde", "testdata", "stappen"))
FIELDS = {f for block in FIELD_BLOCKS for f in block}
STEP_FIELDS = {"doe", "verwacht", "vraag", "log", "binnen", "herstart", "actie", "uitvoer"}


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
    """The code on a real Oradio: (file, method), for example ('tests/real_oradio/volume.py', 'check_volume')."""
    return [(u.partition("::")[0], u.partition("::")[2]) for u in executions(check) if _on_oradio(u)]


def code_on_oradio(check: dict) -> list[str]:
    """The methods on a real Oradio that carry out this check (check_<subject>, or of the run)."""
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
    simulation, on_oradio = sorted(set(c["suites"]) & set(ON_SIMULATION)), sorted(set(c["suites"]) & set(ON_ORADIO))
    if bool(simulation) != bool(pytest_tests(c)):
        raise InvalidCheck(f"{name}: {'/'.join(ON_SIMULATION)} in suites hoort bij een pytest-test in uitvoering, en andersom")
    if on_oradio and not (c.get("stappen") or code_on_oradio(c)):
        raise InvalidCheck(f"{name}: {'/'.join(on_oradio)} vraagt stappen of code op de Oradio in uitvoering")
    if on_oradio and "volgorde" not in c:
        raise InvalidCheck(f"{name}: {'/'.join(on_oradio)} vraagt een volgorde")
    if "na_geslaagde_test" in c and (c["na_geslaagde_test"] is not True or not code_on_oradio(c)):
        raise InvalidCheck(f"{name}: na_geslaagde_test is alleen 'true', bij code op de Oradio")


def _validate_steps(name: str, c: dict) -> None:
    """verwacht (always), and the fields of every step."""
    if not c.get("verwacht"):
        raise InvalidCheck(f"{name}: 'verwacht' is verplicht: wat er moet gebeuren, in een of twee zinnen")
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
    outcomes = [c["uitslag"] for c in checks if c.get("uitslag")]
    duplicates = {s for s in outcomes if outcomes.count(s) > 1}
    if duplicates:
        raise InvalidCheck(f"Dezelfde uitslag bij meer checks: {', '.join(sorted(duplicates))}")
    after_pass = {m for c in checks if c.get("na_geslaagde_test") for m in code_on_oradio(c)}
    mixed = sorted(c["id"] for c in checks if set(code_on_oradio(c)) & after_pass and not c.get("na_geslaagde_test"))
    if mixed:
        raise InvalidCheck(f"{', '.join(mixed)}: deelt code met een check met na_geslaagde_test, maar heeft die zelf niet")
    return sorted(checks, key=lambda c: (order(c), c["id"]))


def layout_errors(path: Path) -> list[str]:
    """How a catalogue file breaks the fixed layout: the fields in the order of FIELD_BLOCKS, a
    blank line between two blocks and none within a block. Not checked by load(), so a run on a
    real Oradio does not stop on layout; regression test TST-01 checks it."""
    block_of = {f: nr for nr, block in enumerate(FIELD_BLOCKS) for f in block}
    lines = Path(path).read_text(encoding="utf-8").splitlines()
    fields = [(m.group(1), i > 0 and not lines[i - 1].strip())
              for i, line in enumerate(lines) if (m := re.match(r"^([a-z_]+):", line))]
    errors = []
    present = [f for f, _ in fields if f in block_of]
    if present != sorted(present, key=lambda f: (block_of[f], FIELD_BLOCKS[block_of[f]].index(f))):
        expected = ", ".join(sorted(present, key=lambda f: (block_of[f], FIELD_BLOCKS[block_of[f]].index(f))))
        errors.append(f"{Path(path).name}: velden in de volgorde {expected}")
    for (before, _), (field, blank) in zip(fields, fields[1:], strict=False):
        if before in block_of and field in block_of and blank != (block_of[field] != block_of[before]):
            errors.append(f"{Path(path).name}: " + (f"lege regel voor '{field}' ontbreekt (nieuw blok)" if not blank
                                                    else f"geen lege regel voor '{field}' (zelfde blok als '{before}')"))
    return errors


def for_suite(checks: list[dict], suite: str) -> list[dict]:
    """The checks of one suite."""
    return [c for c in checks if suite in c["suites"]]


def log_messages(path: Path = LOG_MESSAGES) -> dict[str, list[dict]]:
    """How the log checks judge a line (tests/log_messages.yaml), validated: per kind (afkeuren,
    systeem, oradio) a list of {patroon, reden}, both filled in, every pattern once in the file."""
    name = Path(path).name
    data = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    if not isinstance(data, dict) or set(data) != set(LOG_MESSAGE_KINDS):
        raise InvalidCheck(f"{name}: verwacht precies de blokken {', '.join(LOG_MESSAGE_KINDS)}")
    seen: set[str] = set()
    for kind in LOG_MESSAGE_KINDS:
        if not isinstance(data[kind] or [], list):
            raise InvalidCheck(f"{name}: {kind} is geen lijst")
        data[kind] = data[kind] or []
        for i, entry in enumerate(data[kind], 1):
            where = f"{name}: {kind} regel {i}"
            if not isinstance(entry, dict) or set(entry) != LOG_MESSAGE_FIELDS:
                raise InvalidCheck(f"{where}: verwacht precies {' en '.join(sorted(LOG_MESSAGE_FIELDS))}")
            if not all(isinstance(entry[f], str) and entry[f].strip() for f in LOG_MESSAGE_FIELDS):
                raise InvalidCheck(f"{where}: patroon en reden mogen niet leeg zijn")
            if entry["patroon"].lower() in seen:
                raise InvalidCheck(f"{where}: patroon '{entry['patroon']}' staat er al")
            seen.add(entry["patroon"].lower())
    return data


def self_test_titles(path: Path = SELF_TEST_TITLES) -> dict[str, str]:
    """The titles of the TST checks (the test library itself), from tests/self_test/titles.yaml."""
    data = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    if not isinstance(data, dict):
        raise InvalidCheck(f"{Path(path).name}: geen lijst van ID: titel")
    return {str(k): str(v) for k, v in data.items()}


def per_id(checks: list[dict]) -> dict[str, dict]:
    """The checks by ID."""
    return {c["id"]: c for c in checks}
