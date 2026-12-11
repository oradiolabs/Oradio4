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
from pathlib import Path

import pytest

from oradiotest import catalogue
from oradiotest.report import MASK, PASSED, Report, mask

REPO = Path(__file__).resolve().parents[2]


@pytest.mark.check("TST-01")
def test_catalogue_valid():
    # load() validates every file: fields, suites, uitvoering, volgorde, stappen
    checks = catalogue.load()
    assert catalogue.for_suite(checks, "functioneel"), "Geen checks voor de functionele test"
    assert catalogue.for_suite(checks, "eindcontrole"), "Geen checks voor de eindcontrole"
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


@pytest.mark.check("TST-03")
def test_catalogue_and_code():  # pylint: disable=too-many-locals,too-many-branches,too-many-statements
    from oradiotest import real_oradio as ro  # pylint: disable=import-outside-toplevel
    checks = catalogue.per_id(catalogue.load())
    markers = _markers()
    assert markers, "Geen @pytest.mark.check gevonden in tests/simulated_oradio/ of tests/self_test/"
    self_test_titles = catalogue.self_test_titles()
    errors = [f"{m['test']}: de titel staat in tests/self_test/titles.yaml, niet in de marker"
              for m in markers if m["titel"]]
    errors += [f"tests/self_test/titles.yaml: {i} wordt door geen test gebruikt"
               for i in sorted(set(self_test_titles) - {m["id"] for m in markers})]

    # 1. A test in tests/self_test/ is a TST check without YAML (with a title); a test in
    #    tests/simulated_oradio/ is a check from the catalogue that names this test under 'uitvoering'.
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

    # 2. Every pytest test in the catalogue exists and has the marker with the same ID
    per_test = {m["test"]: m["id"] for m in markers}
    for c in checks.values():
        for test in catalogue.pytest_tests(c):
            if per_test.get(test) != c["id"]:
                errors.append(f"{c['id']}.yaml: {test} bestaat niet of heeft geen @pytest.mark.check(\"{c['id']}\")")

    # 3. Every code on the Oradio in the catalogue is in the named file, as a method of its check
    #    class (tests/real_oradio/) or of the run (oradiotest/real_oradio/)
    classes: dict[str, type] = {}
    for name, module in ro.modules().items():
        found = [k for k in vars(module).values()
                 if isinstance(k, type) and k.__module__ == module.__name__ and issubclass(k, ro.Check)]
        if len(found) == 1:
            classes[name] = found[0]
        else:   # 6. Every check file has exactly one check class, and it inherits from Check
            errors.append(f"tests/real_oradio/{name}.py: {len(found)} klassen die van Check erven, verwacht 1")
    for c in checks.values():
        for file, method in catalogue.code_paths(c):
            path = REPO / file
            if not path.is_file():
                errors.append(f"{c['id']}.yaml: {file} bestaat niet")
                continue
            defined = {k.name: {f.name for f in k.body if isinstance(f, ast.FunctionDef)}
                       for k in ast.parse(path.read_text(encoding="utf-8")).body if isinstance(k, ast.ClassDef)}
            methods = set().union(*defined.values())
            if file.startswith("tests/real_oradio/"):
                owner = classes.get(path.stem)
            else:   # the framework (oradiotest/real_oradio/): the class in that file that has the method
                module = importlib.import_module(file.removesuffix(".py").replace("/", "."))
                owner = next((getattr(module, k) for k, m in defined.items() if method in m), None)
            if method not in methods:
                errors.append(f"{c['id']}.yaml: {file} heeft geen methode {method}")
            elif owner is None or not callable(getattr(owner, method, None)):
                errors.append(f"{c['id']}.yaml: {method} is geen methode van de checkklasse van {file}")

    # 4. Every outcome name the code records belongs to a check; and every 'uitslag' in the
    #    catalogue occurs in the code (otherwise nobody records that outcome)
    source = "".join(p.read_text(encoding="utf-8") for m in catalogue.CODE_FOLDERS for p in sorted((REPO / m).glob("*.py")))
    recorded = set(re.findall(r'^OUTCOME_\w+ = "([^"]+)"', source, re.MULTILINE))
    literal = set(re.findall(r'(?:record_outcome|classify_logs)\(\s*"([^"]+)"', source))
    errors += [f"uitslag '{n}' als tekst vastgelegd: gebruik een OUTCOME_-constante" for n in sorted(literal)]
    recorded |= literal
    outcomes = {c["uitslag"] for c in checks.values() if c.get("uitslag")}
    where = " en ".join(f"{m}/" for m in catalogue.CODE_FOLDERS)
    errors += [f"{where} leggen '{n}' vast, maar geen check heeft die uitslag" for n in sorted(recorded - outcomes)]
    errors += [f"uitslag '{n}' komt niet voor in {where}" for n in sorted(outcomes) if f'"{n}"' not in source]

    # 5. Every starting point check_<subject> occurs in one check file: the catalogue names it
    #    by its method name. Helper methods may have the same name in two files.
    owners: dict[str, list[str]] = {}
    for name, klass in classes.items():
        for method in dir(klass):
            if method.startswith("check_") and callable(getattr(klass, method)):
                owners.setdefault(method, []).append(f"tests/real_oradio/{name}.py")
    errors += [f"startpunt {n} staat in meer checkbestanden: {', '.join(k)}"
               for n, k in sorted(owners.items()) if len(k) > 1]

    # 7. The order is set by volgorde alone. A starting point from the catalogue (code on a real
    #    Oradio in tests/real_oradio/) is named check_<subject>; helper methods are not.
    by_id = catalogue.per_id(catalogue.load())
    starts = {m for c in by_id.values() for file, m in catalogue.code_paths(c) if file.startswith("tests/real_oradio/")}
    errors += [f"{m} in de catalogus hoort te beginnen met check_, zoals elk startpunt in tests/real_oradio/"
               for m in sorted(starts) if not m.startswith("check_")]
    errors += [f"methode {n} begint met check_, maar geen uitvoering wijst ernaar; check_ is voor startpunten"
               for n in sorted(owners) if n.startswith("check_") and n not in starts]

    assert not errors, "\n".join(errors)


@pytest.mark.check("TST-32")
def test_checks_use_helpers_and_findings():
    # A check reaches the run only through the helpers of Check and self.findings; self.ctx directly
    # would be a second way to the same thing, and hides where one check depends on another
    errors = [f"{path.relative_to(REPO)}:{number}: {line.strip()}"
              for path in sorted((REPO / "tests" / "real_oradio").glob("*.py"))
              for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1)
              if "self.ctx." in line and not line.lstrip().startswith("#")]
    assert not errors, "gebruik de helpers van Check of self.findings in plaats van self.ctx:\n" + "\n".join(errors)
