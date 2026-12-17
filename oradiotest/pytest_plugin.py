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
@summary:       pytest plugin for the regression test: sets up the simulated Oradio, gives tests the
    building blocks as fixtures, and writes the outcomes for the report afterwards.

    Loaded by 'python -m oradiotest run --suite regression' (with -p). The runner runs every test
    file of tests/unit/ in a pytest process of its own, because those files replace modules in
    sys.modules with stubs; every process writes a part, and the runner makes one report of them.

    A test ties itself to a fixed check ID:
        @pytest.mark.check("VOL-01")
    A check of the Oradio has a YAML file in tests/catalogue/: it holds the title, the suites and
    this test under 'uitvoering'. A check of the test library itself has an ID starting with TST-,
    no YAML, and its title in tests/self_test/titles.yaml (in Dutch, like the report).
    TST-03 checks that link.
    Tests without a marker (the unit tests in tests/unit/) go into the report per file, as
    UNIT-<file name>.

    A fixture from an installed plugin (pytest-playwright's browser, ...) that fails in the setup
    means the test environment is wrong, not the Oradio: that test is incomplete ('onvolledig').
    A failing fixture of this repository can be the Oradio's code, so it stays rejected.
"""

import json
import queue
import time
from collections import defaultdict
from pathlib import Path

import pytest

from oradiotest import catalogue, simulated_oradio

# Per check ID; the keys end up in the report (bewijs), so they are Dutch
_outcomes: dict[str, dict] = defaultdict(lambda: {"titel": "", "tests": 0, "geslaagd": 0,
                                                  "afgekeurd": 0, "onvolledig": 0, "overgeslagen": 0,
                                                  "duur_s": 0.0, "fouten": [], "kort": []})


def pytest_addoption(parser):
    """Option --oradiotest-part: the JSON file for the outcomes per check."""
    group = parser.getgroup("oradiotest")
    group.addoption("--oradiotest-part", default=None,
                    help="Write the outcomes per check to this JSON file")


def pytest_configure(config):
    """Set up the simulation and register the marker check(id)."""
    # Before any Oradio import: pytest imports the test files after this hook. A conftest.py that
    # imports Oradio code calls activate() itself, because pytest may load it before this hook.
    simulated_oradio.activate()
    config.addinivalue_line("markers", "check(id): tie this test to a fixed check ID; the title comes"
                            " from tests/catalogue/<id>.yaml, or tests/self_test/titles.yaml for TST checks")


##### Fixtures: the building blocks #######################

@pytest.fixture(scope="session")
def gpio():
    """The fake RPi.GPIO: press(pin), release(pin), level(pin)."""
    from RPi import GPIO  # pylint: disable=import-outside-toplevel
    return GPIO


@pytest.fixture(scope="session")
def i2c():
    """The fake smbus2: set_registers(), written(), make_fail()."""
    import smbus2  # pylint: disable=import-outside-toplevel
    return smbus2


@pytest.fixture()
def commands():
    """Recording of fake commands during this test: commands('aplay')."""
    simulated_oradio.clear_commands()
    return simulated_oradio.commands


class Probe:
    """Test probe on the message bus: waits until a message comes by."""

    def __init__(self):
        from messaging import Commands, Incidents  # pylint: disable=import-outside-toplevel
        self._commands, self._incidents = Commands, Incidents
        self._cq = Commands.subscribe()
        self._iq = Incidents.subscribe()
        self.seen: list = []

    def _wait(self, q, condition, timeout):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            try:
                message = q.get(timeout=max(0.01, end - time.monotonic()))
            except queue.Empty:
                break
            self.seen.append(message)
            if condition(message):
                return message
        return None

    def command(self, text: str, timeout: float = 2.0):
        """Wait for a CommandMessage with this text; None after the timeout."""
        return self._wait(self._cq, lambda b: getattr(b, "message", None) == text, timeout)

    def incident(self, text: str, timeout: float = 2.0):
        """Wait for an IncidentMessage with this text; None after the timeout."""
        return self._wait(self._iq, lambda b: text in str(b), timeout)

    def close(self):
        """Stop listening to the message queues."""
        self._commands.unsubscribe(self._cq)
        self._incidents.unsubscribe(self._iq)


@pytest.fixture()
def probe():
    """A fresh test probe per test."""
    s = Probe()
    yield s
    s.close()


##### Collecting outcomes and writing the report ##########

_titles: dict[str, str] = {}


def _title(check_id: str, fallback: str) -> str:
    if not _titles:
        try:
            _titles.update({c["id"]: c["titel"] for c in catalogue.load()})
            _titles.update(catalogue.self_test_titles())
        except (catalogue.InvalidCheck, OSError):
            pass  # TST-01 and TST-03 report the error; the report falls back on the test name
    return _titles.get(check_id) or fallback


def _check_of(item) -> tuple[str, str]:
    marker = item.get_closest_marker("check")
    if marker and marker.args:
        return marker.args[0], _title(marker.args[0], item.name)
    stem = Path(str(item.fspath)).stem
    return f"UNIT-{_short_stem(stem)}", f"Unittest {stem}"


def _short_stem(stem: str) -> str:
    """test_rms_service -> rms_service."""
    return stem.removeprefix("test_")


def _tail(text: str, maximum: int = 1200) -> str:
    """The last part of a long text, starting at the start of a line."""
    if len(text) <= maximum:
        return text
    piece = text[-maximum:]
    return "…\n" + piece[piece.find("\n") + 1:] if "\n" in piece else piece


def pytest_collectreport(report):
    """A test file that does not even load counts as rejected."""
    if report.failed and str(report.fspath).endswith(".py"):
        stem = Path(str(report.fspath)).stem
        u = _outcomes[f"UNIT-{_short_stem(stem)}" if "unit" in Path(str(report.fspath)).parts else f"LAAD-{stem}"]
        u["titel"] = u["titel"] or f"Testbestand {stem} laden"
        u["tests"] += 1
        u["afgekeurd"] += 1
        u["fouten"].append(_tail(str(report.longrepr)))
        u["kort"].append(f"{stem}: laden mislukt ({str(report.longrepr).strip().splitlines()[-1][:150]})")


# Per test (node ID): the outcome key it was counted under, so a failed teardown can move it
_counted: dict[str, str] = {}

# The fixtures of the test environment that failed. Per name, because a fixture for the whole
# session (pytest-playwright's browser) fails once and pytest then repeats that error for every test.
_failed_environment_fixtures: set[str] = set()
REPO = Path(__file__).resolve().parent.parent


def from_environment(fixture_function) -> bool:
    """True for a fixture that is not this repository's own: it comes from an installed plugin."""
    code = getattr(fixture_function, "__code__", None)
    if code is None:
        return False
    path = Path(code.co_filename).resolve()
    return "site-packages" in path.parts or not path.is_relative_to(REPO)


@pytest.hookimpl(hookwrapper=True)
def pytest_fixture_setup(fixturedef, request):
    """Remember a fixture of the test environment that fails."""
    outcome = yield
    if outcome.excinfo is not None and from_environment(fixturedef.func):
        _failed_environment_fixtures.add(fixturedef.argname)
    del request


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item, call):
    """Count the outcome of each test under its check ID. A test counts once: by its call, or by
    its setup when that did not pass. A failed teardown makes the test rejected, as in pytest."""
    outcome = yield
    test_report = outcome.get_result()
    if test_report.when == "call" or (test_report.when == "setup" and not test_report.passed):
        _count(item, test_report)
    elif test_report.when == "teardown" and test_report.failed:
        _count_failed_teardown(item, test_report)
    del call


def _count(item, test_report) -> None:
    """One test under its check ID: passed, skipped, incomplete (test environment) or rejected."""
    check_id, title = _check_of(item)
    u = _outcomes[check_id]
    u["titel"] = title
    u["tests"] += 1
    u["duur_s"] += test_report.duration
    fixture = (next((f for f in item.fixturenames if f in _failed_environment_fixtures), None)
               if test_report.when == "setup" else None)
    if test_report.passed:
        key = "geslaagd"
    elif test_report.skipped:
        key = "overgeslagen"
    elif fixture:
        key = "onvolledig"
        u["fouten"].append(f"{item.name} (testomgeving, fixture {fixture}):\n{_tail(str(test_report.longrepr))}")
        u["kort"].append(f"{_name(item)}: testomgeving niet in orde (fixture {fixture}): {_short(test_report)}")
    else:
        key = "afgekeurd"
        u["fouten"].append(f"{item.name}:\n{_tail(str(test_report.longrepr))}")
        name, message = _name(item), _short(test_report)
        u["kort"].append(message if name in message else f"{name}: {message}")
    u[key] += 1
    _counted[item.nodeid] = key


def _count_failed_teardown(item, test_report) -> None:
    """The cleanup after a test failed: the test becomes rejected, without counting it twice."""
    check_id, title = _check_of(item)
    u = _outcomes[check_id]
    u["titel"] = title
    before = _counted.get(item.nodeid)
    if before is None:
        u["tests"] += 1
    elif before != "afgekeurd":
        u[before] -= 1
    if before != "afgekeurd":
        u["afgekeurd"] += 1
        _counted[item.nodeid] = "afgekeurd"
    u["duur_s"] += test_report.duration
    u["fouten"].append(f"{item.name} (opruimen):\n{_tail(str(test_report.longrepr))}")
    u["kort"].append(f"{_name(item)}: opruimen mislukt: {_short(test_report)}")


def _name(item) -> str:
    """Parameter of the test (LedPlay), or else the test name."""
    callspec = getattr(item, "callspec", None)
    return callspec.id if callspec else item.name


def _short(test_report) -> str:
    """One line: the error message from the assert, without 'AssertionError:' and traceback."""
    crash = getattr(test_report.longrepr, "reprcrash", None)
    text = crash.message if crash else str(test_report.longrepr)
    line = text.strip().splitlines()[0] if text.strip() else "onbekende fout"
    for prefix in ("AssertionError: ", "Failed: "):
        if line.startswith(prefix):
            line = line[len(prefix):]
    return line[:200]


def pytest_sessionfinish(session, exitstatus):
    """Write the outcomes per check; the runner merges the parts into one report."""
    part = session.config.getoption("--oradiotest-part")
    if part:
        Path(part).parent.mkdir(parents=True, exist_ok=True)
        Path(part).write_text(json.dumps(dict(_outcomes), ensure_ascii=False), encoding="utf-8")
    del exitstatus


def pytest_unconfigure(config):
    """Clean up after the run: the command log of the fake commands, PATH and sys.path."""
    del config
    simulated_oradio.deactivate()
