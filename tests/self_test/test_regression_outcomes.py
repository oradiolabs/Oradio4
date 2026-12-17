#!/usr/bin/env python3
"""
  ####   #####     ##    #####      #     ####
 #    #  #    #   #  #   #    #     #    #    #
 #    #  #    #  #    #  #    #     #    #    #
 #    #  #####   ######  #    #     #    #    #
 #    #  #   #   #    #  #    #     #    #    #
  ####   #    #  #    #  #####      #     ####

Created on December 10, 2026
@author:        Henk Stevens & Olaf Mastenbroek & Onno Janssen
@copyright:     Copyright 2026, Oradio Stichting
@license:       GNU General Public License (GPL)
@organization:  Oradio Stichting
@version:       1
@email:         oradioinfo@stichtingoradio.nl
@status:        Development
@summary:       How the regression test counts a test: a failing fixture of the test environment (an installed
    plugin, such as pytest-playwright's browser) is incomplete, not a rejection of the Oradio.
"""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from oradiotest.__main__ import _regression_report
from oradiotest.pytest_plugin import from_environment
from oradiotest.report import INCOMPLETE, PASSED, REJECTED

REPO = Path(__file__).resolve().parents[2]


def _fixture_of_this_repository():
    """Stands for a fixture in tests/ or oradiotest/: it can run the Oradio's code."""


@pytest.mark.check("TST-31")
def test_fixture_from_environment():
    assert not from_environment(_fixture_of_this_repository)
    assert from_environment(pytest.approx)            # installed package: the test environment
    assert not from_environment(len)                  # no source file: not counted as environment


@pytest.mark.check("TST-31")
def test_environment_fault_counts_incomplete(tmp_path):
    # Outside the repository, as a fixture of an installed plugin is; for the whole session, as
    # pytest-playwright's browser: it fails once, and pytest repeats that error for every test
    (tmp_path / "conftest.py").write_text(
        "import pytest\n\n\n@pytest.fixture(scope='session')\n"
        "def tool():\n    raise RuntimeError('Executable doesn\\'t exist')\n", encoding="utf-8")
    (tmp_path / "test_sample.py").write_text(
        "def test_needs_tool(tool):\n    pass\n\n\ndef test_needs_tool_too(tool):\n    pass\n\n\n"
        "def test_wrong():\n    assert 1 == 2\n\n\ndef test_right():\n    pass\n", encoding="utf-8")
    part = tmp_path / "part.json"
    env = {**os.environ, "PYTHONPATH": os.pathsep.join([str(REPO), os.environ.get("PYTHONPATH", "")])}
    subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-p", "oradiotest.pytest_plugin",
                    f"--oradiotest-part={part}", "--rootdir", str(tmp_path), str(tmp_path)],
                   cwd=tmp_path, env=env, capture_output=True, text=True, timeout=120, check=False)
    counted = json.loads(part.read_text(encoding="utf-8"))["UNIT-sample"]
    assert (counted["tests"], counted["geslaagd"], counted["afgekeurd"], counted["onvolledig"]) == (4, 1, 1, 2)
    assert any("testomgeving niet in orde (fixture tool)" in line for line in counted["kort"])


@pytest.mark.check("TST-31")
@pytest.mark.parametrize("counts, status", [
    ({"geslaagd": 1, "afgekeurd": 0, "onvolledig": 1}, INCOMPLETE),
    ({"geslaagd": 0, "afgekeurd": 1, "onvolledig": 1}, REJECTED),     # a rejection weighs more
    ({"geslaagd": 2, "afgekeurd": 0}, PASSED),                        # a part without the new key
], ids=["onvolledig", "afgekeurd-weegt-zwaarder", "oud-deel"])
def test_report_status_from_counts(tmp_path, counts, status):
    part = {"WEB-10": {"titel": "Informatiescherm", "tests": sum(counts.values()), "overgeslagen": 0,
                       "duur_s": 0.1, "fouten": [], "kort": [], **counts}}
    (tmp_path / "deel.json").write_text(json.dumps(part), encoding="utf-8")
    assert _regression_report(tmp_path, "regression").checks["WEB-10"]["status"] == status
