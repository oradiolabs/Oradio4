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
@summary:       Regression test of the test library itself: the catalogue matches the code, and no secrets in reports.
"""

import ast
import importlib
import json
import re
import subprocess
from pathlib import Path

import pytest

from oradiotest import catalogue
from oradiotest.report import MASK, PASSED, Report, mask

REPO = Path(__file__).resolve().parents[2]


@pytest.mark.check("TST-01")
def test_catalogue_valid():
    # load() validates every file: fields, suites, uitvoering, volgorde, stappen
    checks = catalogue.load()
    assert catalogue.for_suite(checks, "functional"), "Geen checks voor de functionele test"
    assert catalogue.for_suite(checks, "acceptance"), "Geen checks voor de eindcontrole"
    # Every file has the same layout: the fields in a fixed order, in blocks
    errors = [e for path in sorted(catalogue.FOLDER.glob("*.yaml")) for e in catalogue.layout_errors(path)]
    assert not errors, "\n".join(errors)


@pytest.mark.check("TST-20")
def test_no_secrets(tmp_path):
    report = Report(suite="test", software={"versie": "x", "commit": "y"},
                    device={"serienummer": "123"}, interaction="mocks")
    report.check("HND-01", "Klantwifi ingesteld", PASSED,
                 evidence={"ssid": "Familie Jansen", "password": "geheim123", "signaal": 70},
                 remark="nmcli con add ... psk=geheim123")
    path = report.write(tmp_path)

    text = "".join(p.read_text(encoding="utf-8") for p in tmp_path.glob("*.json")) + \
        "".join(p.read_text(encoding="utf-8") for p in tmp_path.glob("*.txt"))
    assert "geheim123" not in text
    assert "Familie Jansen" not in text
    evidence = json.loads(path.read_text(encoding="utf-8"))["checks"]["HND-01"]["bewijs"]
    assert evidence == {"ssid": MASK, "password": MASK, "signaal": 70}


@pytest.mark.parametrize("value, expected", [
    # Keys: on whole words, not on part of a word
    ({"rms_key": "abc", "X-Api-Key": "abc", "ssid_opgeslagen": "Familie Jansen"},
     {"rms_key": MASK, "X-Api-Key": MASK, "ssid_opgeslagen": MASK}),
    ({"ssh_hostkey": "SHA256:abc", "keuze": 1, "monkey": 2},
     {"ssh_hostkey": "SHA256:abc", "keuze": 1, "monkey": 2}),
    ({"wachtwoord_gelijk": "ja", "test_wifi_ssid": "Oradio"}, {"wachtwoord_gelijk": "ja", "test_wifi_ssid": "Oradio"}),
    # Text: also with quotes (JSON) and spaces in the value
    ('{"psk": "geheim met spatie", "n": 1}', f'{{"psk": "{MASK}", "n": 1}}'),
    ("api_key=abc; X-Api-Key: def", f"api_key={MASK}; X-Api-Key: {MASK}"),
    ("HOSTKEY=SHA256:abc Monkey: banaan", "HOSTKEY=SHA256:abc Monkey: banaan"),
])
@pytest.mark.check("TST-20")
def test_masking_precise(value, expected):
    assert mask(value) == expected


@pytest.mark.check("TST-20")
def test_hostkey_in_report(tmp_path):
    # The fingerprint of the SSH host key is public and belongs in the report, readable
    report = Report(suite="test", software={}, device={"serienummer": "123", "ssh_hostkey": "SHA256:abc"},
                    interaction="mocks")
    report.check("ID-03", "Serienummer", PASSED)
    data = json.loads(report.write(tmp_path).read_text(encoding="utf-8"))
    assert data["apparaat"]["ssh_hostkey"] == "SHA256:abc"


def _markers() -> list[dict]:
    """Every @pytest.mark.check in tests/simulated_oradio/ and tests/self_test/: test, check ID, title yes/no."""
    found = []
    for path in sorted([*(REPO / catalogue.SIMULATED_ORADIO).glob("test_*.py"), *(REPO / catalogue.SELF_TEST_FOLDER).glob("test_*.py")]):
        for function in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if not isinstance(function, ast.FunctionDef):
                continue
            for d in function.decorator_list:
                # only pytest.mark.check(...), not for example report.check(...)
                if (isinstance(d, ast.Call) and isinstance(d.func, ast.Attribute) and d.func.attr == "check"  # pylint: disable=too-many-boolean-expressions
                        and isinstance(d.func.value, ast.Attribute) and d.func.value.attr == "mark"
                        and d.args and isinstance(d.args[0], ast.Constant)):
                    found.append({"test": f"{path.parent.relative_to(REPO).as_posix()}/{path.name}::{function.name}",
                                  "id": d.args[0].value, "titel": len(d.args) > 1})
    return found


def _checks() -> dict[str, dict]:
    return catalogue.per_id(catalogue.load())


def _check_classes() -> dict[str, list[type]]:
    """Per check file in tests/real_oradio/: the classes in it that inherit from Check."""
    from oradiotest.real_oradio.check import Check  # pylint: disable=import-outside-toplevel
    from oradiotest.real_oradio.check_files import modules  # pylint: disable=import-outside-toplevel
    return {name: [k for k in vars(module).values()
                   if isinstance(k, type) and k.__module__ == module.__name__ and issubclass(k, Check)]
            for name, module in modules().items()}


def _check_class(name: str) -> type | None:
    found = _check_classes().get(name, [])
    return found[0] if len(found) == 1 else None


def _starting_points() -> set[str]:
    """The methods in tests/real_oradio/ the catalogue points to."""
    return {m for c in _checks().values() for file, m in catalogue.code_paths(c) if file.startswith("tests/real_oradio/")}


@pytest.mark.check("TST-03")
def test_markers_belong_to_a_check():
    """A test in tests/self_test/ is a TST check without YAML, with its title in titles.yaml; a test
    in tests/simulated_oradio/ is a check from the catalogue that names this test under 'uitvoering'."""
    checks = _checks()
    markers = _markers()
    assert markers, "Geen @pytest.mark.check gevonden in tests/simulated_oradio/ of tests/self_test/"
    self_test_titles = catalogue.self_test_titles()
    errors = [f"{m['test']}: de titel staat in tests/self_test/titles.yaml, niet in de marker"
              for m in markers if m["titel"]]
    errors += [f"tests/self_test/titles.yaml: {i} wordt door geen test gebruikt"
               for i in sorted(set(self_test_titles) - {m["id"] for m in markers})]
    for m in markers:
        in_self_test = m["test"].startswith(catalogue.SELF_TEST_FOLDER + "/")
        if in_self_test != m["id"].startswith(catalogue.SELF_TEST):
            errors.append(f"{m['test']}: {m['id']} hoort in "
                          f"{catalogue.SELF_TEST_FOLDER if m['id'].startswith(catalogue.SELF_TEST) else catalogue.SIMULATED_ORADIO}/")
        elif m["id"].startswith(catalogue.SELF_TEST):
            if m["id"] not in self_test_titles:
                errors.append(f"{m['test']}: {m['id']} heeft geen titel in tests/self_test/titles.yaml")
        elif m["id"] not in checks:
            errors.append(f"{m['test']}: {m['id']} heeft geen tests/catalogue/{m['id']}.yaml"
                          f" (of begint met {catalogue.SELF_TEST} als het om het gereedschap gaat)")
        elif m["test"] not in catalogue.pytest_tests(checks[m["id"]]):
            errors.append(f"{m['test']}: staat niet bij 'uitvoering' in tests/catalogue/{m['id']}.yaml")
    assert not errors, "\n".join(errors)


@pytest.mark.check("TST-03")
def test_pytest_tests_in_catalogue_exist():
    """Every pytest test in the catalogue exists and has the marker with the same ID."""
    per_test = {m["test"]: m["id"] for m in _markers()}
    errors = [f"{c['id']}.yaml: {test} bestaat niet of heeft geen @pytest.mark.check(\"{c['id']}\")"
              for c in _checks().values() for test in catalogue.pytest_tests(c) if per_test.get(test) != c["id"]]
    assert not errors, "\n".join(errors)


@pytest.mark.check("TST-03")
def test_one_check_class_per_file():
    """Every check file has exactly one class, and it inherits from Check."""
    errors = [f"tests/real_oradio/{name}.py: {len(found)} klassen die van Check erven, verwacht 1"
              for name, found in _check_classes().items() if len(found) != 1]
    assert not errors, "\n".join(errors)


@pytest.mark.check("TST-03")
def test_code_on_oradio_exists():
    """Every code on the Oradio in the catalogue is in the named file, as a method of its check
    class (tests/real_oradio/) or of the run (oradiotest/real_oradio/)."""
    errors = []
    for c in _checks().values():
        for file, method in catalogue.code_paths(c):
            path = REPO / file
            if not path.is_file():
                errors.append(f"{c['id']}.yaml: {file} bestaat niet")
                continue
            defined = {k.name: {f.name for f in k.body if isinstance(f, ast.FunctionDef)}
                       for k in ast.parse(path.read_text(encoding="utf-8")).body if isinstance(k, ast.ClassDef)}
            if file.startswith("tests/real_oradio/"):
                owner = _check_class(path.stem)
            else:   # the framework (oradiotest/real_oradio/): the class in that file that has the method
                module = importlib.import_module(file.removesuffix(".py").replace("/", "."))
                owner = next((getattr(module, k) for k, m in defined.items() if method in m), None)
            if method not in set().union(*defined.values()):
                errors.append(f"{c['id']}.yaml: {file} heeft geen methode {method}")
            elif owner is None or not callable(getattr(owner, method, None)):
                errors.append(f"{c['id']}.yaml: {method} is geen methode van de checkklasse van {file}")
    assert not errors, "\n".join(errors)


@pytest.mark.check("TST-03")
def test_outcomes_match_catalogue():
    """Every outcome name the code records belongs to a check, through an OUTCOME_ constant; and
    every 'uitslag' in the catalogue occurs in the code (otherwise nobody records that outcome)."""
    source = "".join(p.read_text(encoding="utf-8") for m in catalogue.CODE_FOLDERS for p in sorted((REPO / m).glob("*.py")))
    recorded = set(re.findall(r'^OUTCOME_\w+ = "([^"]+)"', source, re.MULTILINE))
    literal = set(re.findall(r'(?:record_outcome|classify_logs)\(\s*"([^"]+)"', source))
    errors = [f"uitslag '{n}' als tekst vastgelegd: gebruik een OUTCOME_-constante" for n in sorted(literal)]
    recorded |= literal
    outcomes = {c["uitslag"] for c in _checks().values() if c.get("uitslag")}
    where = " en ".join(f"{m}/" for m in catalogue.CODE_FOLDERS)
    errors += [f"{where} leggen '{n}' vast, maar geen check heeft die uitslag" for n in sorted(recorded - outcomes)]
    errors += [f"uitslag '{n}' komt niet voor in {where}" for n in sorted(outcomes) if f'"{n}"' not in source]
    assert not errors, "\n".join(errors)


@pytest.mark.check("TST-03")
def test_starting_points():
    """A starting point (a method in tests/real_oradio/ the catalogue points to) is named
    check_<subject>, and occurs in one check file; a method named check_ is a starting point.
    Helper methods may have the same name in two files. The order is set by volgorde alone."""
    owners: dict[str, list[str]] = {}
    for name in _check_classes():
        klass = _check_class(name)
        for method in dir(klass) if klass else []:
            if method.startswith("check_") and callable(getattr(klass, method)):
                owners.setdefault(method, []).append(f"tests/real_oradio/{name}.py")
    starts = _starting_points()
    errors = [f"startpunt {n} staat in meer checkbestanden: {', '.join(k)}"
              for n, k in sorted(owners.items()) if len(k) > 1]
    errors += [f"{m} in de catalogus hoort te beginnen met check_, zoals elk startpunt in tests/real_oradio/"
               for m in sorted(starts) if not m.startswith("check_")]
    errors += [f"methode {n} begint met check_, maar geen uitvoering wijst ernaar; check_ is voor startpunten"
               for n in sorted(owners) if n.startswith("check_") and n not in starts]
    assert not errors, "\n".join(errors)


# The READMEs a person reads to add a test: their links, paths and IDs must exist.
READMES = (REPO / "tests" / "README.md", REPO / "tests" / "catalogue" / "README.md", REPO / "oradiotest" / "README.md")
CHECK_ID = re.compile(r"\b(?:[A-Z]{2,4}|TST)-\d{2}\b")


def _prose(path: Path) -> str:
    """The text of a README without its code blocks (examples and templates)."""
    return re.sub(r"```.*?```", "", path.read_text(encoding="utf-8"), flags=re.DOTALL)


def _anchors(path: Path) -> set[str]:
    """The anchors of the headings of a Markdown file, as GitHub makes them."""
    return {re.sub(r"[^\w\- ]", "", m.group(1).strip().lower()).replace(" ", "-")
            for m in re.finditer(r"^#+\s+(.*)$", _prose(path), re.MULTILINE)}


def _folders(root: Path) -> set[str]:
    """The folders directly in root that hold a file git knows, committed or staged. A folder left
    behind by an old checkout, with only ignored files such as __pycache__/ in it, is not in the
    repository. Without git, or outside a checkout: every folder on disk."""
    try:
        listed = subprocess.run(["git", "ls-files", "-z", "--", "."], cwd=root,
                                capture_output=True, check=True).stdout.decode("utf-8")
    except (OSError, subprocess.CalledProcessError):
        return {p.name for p in root.iterdir() if p.is_dir() and not p.name.startswith((".", "__"))}
    names = {f.split("/")[0] for f in listed.split("\0") if "/" in f}
    return {n for n in names if not n.startswith((".", "__"))}


def _ignored() -> set[str]:
    """The folders in .gitignore: made by a run, so a README may name them."""
    lines = (REPO / ".gitignore").read_text(encoding="utf-8").splitlines()
    return {line.strip().rstrip("/") for line in lines if line.strip() and not line.startswith("#")}


@pytest.mark.check("TST-36")
def test_readme_links_and_paths():
    """Every relative link in the READMEs leads to a file and, with #, to a heading in it; every
    path between backquotes exists, from the folder of the README or from the repo."""
    errors, ignored = [], _ignored()
    for readme in READMES:
        name, text = readme.relative_to(REPO).as_posix(), _prose(readme)
        for target in re.findall(r"\]\(([^)\s]+)\)", text):
            if re.match(r"https?:", target):
                continue
            file, _, anchor = target.partition("#")
            path = (readme.parent / file).resolve() if file else readme
            if not path.exists():
                errors.append(f"{name}: link {target}: {file} bestaat niet")
            elif anchor and path.suffix == ".md" and anchor not in _anchors(path):
                errors.append(f"{name}: link {target}: geen kop #{anchor} in {path.relative_to(REPO).as_posix()}")
        for token in re.findall(r"`([^`\s]+)`", text):
            if "/" not in token or any(c in token for c in "<*:~") or token.startswith("/"):
                continue   # not a path, a placeholder, a pattern, a test ID or a path on the Oradio
            if token.split("/")[0] not in ignored and not any((base / token).exists() for base in (readme.parent, REPO)):
                errors.append(f"{name}: pad `{token}` bestaat niet")
    assert not errors, "\n".join(errors)


@pytest.mark.check("TST-36")
def test_readme_check_ids():
    """Every check ID the READMEs name outside an example exists: a YAML in the catalogue or a TST title."""
    known = set(_checks()) | set(catalogue.self_test_titles())
    errors = [f"{readme.relative_to(REPO).as_posix()}: {i} bestaat niet"
              for readme in READMES for i in sorted(set(CHECK_ID.findall(_prose(readme))) - known)]
    assert not errors, "\n".join(errors)


@pytest.mark.check("TST-36")
def test_tests_readme_tables():
    """The folder table of tests/README.md names every folder in tests/, and the suite table every
    suite of oradiotest/suites.py: a new folder or suite is explained where a test is added."""
    from oradiotest.suites import SUITES  # pylint: disable=import-outside-toplevel
    text = _prose(REPO / "tests" / "README.md")
    folders = _folders(REPO / "tests")
    in_table = set(re.findall(r"^\| `([^`/]+)/` \|", text, re.MULTILINE))
    suites = set(re.findall(r"--suite (\w+)", text))
    errors = [f"tests/{f}/ staat niet in de mappentabel van tests/README.md" for f in sorted(folders - in_table)]
    errors += [f"tests/README.md noemt map {f}/, maar die bestaat niet" for f in sorted(in_table - folders)]
    errors += [f"suite {s} staat niet in de suitetabel van tests/README.md" for s in sorted(set(SUITES) - suites)]
    errors += [f"tests/README.md noemt suite {s}, maar die staat niet in oradiotest/suites.py" for s in sorted(suites - set(SUITES))]
    assert not errors, "\n".join(errors)


@pytest.mark.check("TST-36")
def test_folders_git_knows(tmp_path):
    """Only a folder with a file git knows counts; one with only __pycache__/ in it does not.
    Outside a checkout every folder counts."""
    def git(*args):
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *args], cwd=tmp_path,
                       check=True, capture_output=True)
    for file in ("committed/a.py", "staged/b.py", "left/__pycache__/c.pyc"):
        (tmp_path / file).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / file).write_text("x", encoding="utf-8")
    assert _folders(tmp_path) == {"committed", "staged", "left"}   # not a checkout: what is on disk
    git("init", "-q")
    git("add", "committed")
    git("commit", "-q", "-m", "x")
    git("add", "staged")
    assert _folders(tmp_path) == {"committed", "staged"}


@pytest.mark.check("TST-32")
def test_checks_use_helpers_and_findings():
    # A check reaches the run only through the helpers of Check and self.findings; self.ctx directly
    # would be a second way to the same thing, and hides where one check depends on another
    errors = [f"{path.relative_to(REPO)}:{number}: {line.strip()}"
              for path in sorted((REPO / "tests" / "real_oradio").glob("*.py"))
              for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1)
              if "self.ctx." in line and not line.lstrip().startswith("#")]
    assert not errors, "gebruik de helpers van Check of self.findings in plaats van self.ctx:\n" + "\n".join(errors)


@pytest.mark.check("TST-34")
def test_suite_table():
    """Every suite in oradiotest/suites.py has a runner and checks in the catalogue, and every suite
    in the catalogue is in the table. There is one suite on the simulation: its runner runs every
    pytest test, so a second one would run the same tests."""
    from oradiotest import suites  # pylint: disable=import-outside-toplevel
    from oradiotest.real_oradio.plan import has_handover  # pylint: disable=import-outside-toplevel
    used = {s for c in _checks().values() for s in c["suites"]}
    errors = [f"{name}: waar '{s.where}' is geen {suites.SIMULATION} of {suites.REAL_ORADIO}"
              for name, s in suites.SUITES.items() if s.where not in (suites.SIMULATION, suites.REAL_ORADIO)]
    errors += [f"{name}: geen check in de catalogus heeft deze suite" for name in sorted(set(suites.SUITES) - used)]
    errors += [f"{name}: staat in de catalogus, niet in oradiotest/suites.py" for name in sorted(used - set(suites.SUITES))]
    if len(suites.ON_SIMULATION) != 1:
        errors.append(f"{len(suites.ON_SIMULATION)} suites op de simulatie, verwacht 1: {suites.ON_SIMULATION}")
    assert not errors, "\n".join(errors)
    # The handover (customer wifi, RMS, music overview) follows from the catalogue: today only
    # the acceptance test has one
    assert has_handover("acceptance") and not has_handover("functional")
