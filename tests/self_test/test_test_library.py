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
import json
import re
from pathlib import Path

import pytest

from oradiotest import catalogue
from oradiotest.report import PASSED, MASK, Report, mask

REPO = Path(__file__).resolve().parents[2]


@pytest.mark.check("TST-01")
def test_catalogue_valid():
    # load() validates every file: fields, suites, uitvoering, volgorde, stappen
    checks = catalogue.load()
    assert catalogue.for_suite(checks, "functioneel"), "Geen checks voor de functionele test"
    assert catalogue.for_suite(checks, "eindcontrole"), "Geen checks voor de eindcontrole"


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
                if (isinstance(d, ast.Call) and isinstance(d.func, ast.Attribute) and d.func.attr == "check"
                        and isinstance(d.func.value, ast.Attribute) and d.func.value.attr == "mark"
                        and d.args and isinstance(d.args[0], ast.Constant)):
                    found.append({"test": f"{path.parent.relative_to(REPO).as_posix()}/{path.name}::{function.name}",
                                  "id": d.args[0].value, "titel": len(d.args) > 1})
    return found


@pytest.mark.check("TST-03")
def test_catalogue_and_code():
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

    # 3. Every code on the Oradio in the catalogue is in the named file, as a method of a
    #    class, and is part of OradioRun
    for c in checks.values():
        for file, method in catalogue.code_paths(c):
            path = REPO / file
            if not path.is_file():
                errors.append(f"{c['id']}.yaml: {file} bestaat niet")
                continue
            methods = {f.name for k in ast.parse(path.read_text(encoding="utf-8")).body if isinstance(k, ast.ClassDef)
                       for f in k.body if isinstance(f, ast.FunctionDef)}
            if method not in methods:
                errors.append(f"{c['id']}.yaml: {file} heeft geen methode {method}")
            elif not callable(getattr(ro.OradioRun, method, None)):
                errors.append(f"{c['id']}.yaml: {method} zit niet in OradioRun")

    # 4. Every outcome name the code records belongs to a check; and every 'uitslag' in the
    #    catalogue occurs in the code (otherwise nobody records that outcome)
    source = "".join(p.read_text(encoding="utf-8") for m in catalogue.CODE_FOLDERS for p in sorted((REPO / m).glob("*.py")))
    recorded = set(re.findall(r'record_outcome\(\s*"([^"]+)"', source))
    recorded |= set(re.findall(r'classify_logs\(\s*"([^"]+)"', source))
    outcomes = {c["uitslag"] for c in checks.values() if c.get("uitslag")}
    where = " en ".join(f"{m}/" for m in catalogue.CODE_FOLDERS)
    errors += [f"{where} leggen '{n}' vast, maar geen check heeft die uitslag" for n in sorted(recorded - outcomes)]
    errors += [f"uitslag '{n}' komt niet voor in {where}" for n in sorted(outcomes) if f'"{n}"' not in source]

    # 5. Every method name occurs once in the classes that make OradioRun: with two, the order of
    #    the classes would silently decide which one runs
    owners: dict[str, list[str]] = {}
    for klass in ro.OradioRun.__mro__[1:-1]:
        for name, value in vars(klass).items():
            if callable(value) and not (name.startswith("__") and name.endswith("__")):
                owners.setdefault(name, []).append(f"{klass.__module__}.{klass.__name__}")
    errors += [f"methode {n} staat in meer klassen van OradioRun: {', '.join(k)}"
               for n, k in sorted(owners.items()) if len(k) > 1]

    # 6. Every check file has exactly one check class, and it inherits from Base, so pylint and
    #    mypy know what it may use. A class that forgot Base is not part of OradioRun; point 3
    #    then also reports its methods.
    for name, module in ro.MODULES.items():
        checks = [k for k in vars(module).values()
                  if isinstance(k, type) and k.__module__ == module.__name__ and issubclass(k, ro.Base)]
        if len(checks) != 1:
            errors.append(f"tests/real_oradio/{name}.py: {len(checks)} klassen die van Base erven, verwacht 1")

    # 7. The order is set by volgorde alone. A method name sNN_ marks a starting point from the
    #    catalogue: NN is the number at the start of its uitslag, and it never goes down in the
    #    order of volgorde. Helpers have no sNN_ prefix.
    entry = re.compile(r"s(\d\d)_")
    by_id = catalogue.per_id(catalogue.load())
    starts = {m for c in by_id.values() for m in catalogue.code_on_oradio(c)}
    errors += [f"methode {n} begint met sNN_, maar geen uitvoering wijst ernaar; sNN_ is voor startpunten"
               for n in sorted(owners) if entry.match(n) and n not in starts]
    numbers: list[tuple[int, str]] = []
    for c in sorted(by_id.values(), key=lambda c: (catalogue.order(c), c["id"])):
        for method in catalogue.code_on_oradio(c):
            found = entry.match(method)
            if not found:
                continue
            if c.get("uitslag") and not c["uitslag"].startswith(found.group(1) + " "):
                errors.append(f"{c['id']}.yaml: uitslag '{c['uitslag']}' hoort te beginnen met {found.group(1)},"
                              f" het nummer van {method}")
            numbers.append((int(found.group(1)), c["id"]))
    errors += [f"{later} (nummer {b:02d}) komt in volgorde na {earlier} (nummer {a:02d}); nummer en volgorde"
               " horen samen op te lopen"
               for (a, earlier), (b, later) in zip(numbers, numbers[1:], strict=False) if b < a]

    assert not errors, "\n".join(errors)
