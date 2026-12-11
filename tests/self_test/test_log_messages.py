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
@summary:       Regression test of the log contract (oradiotest/log_contract.py) against Main/: every
    message of the contract is written by its file in Main/ at its level; every log text of the
    catalogue and of the checks is in the contract; the log as a whole (place, old files, the form of
    a line) is as the contract says. And by running the state machine, that the messages for a
    missing stick and for the end of start-up really appear in those situations.

    A missing stick: the state machine (Main/oradio_control.py) then writes at INFO level
    "Transition to <state> blocked (USB absent)". The transition to StateUSBAbsent itself is only at
    DEBUG, so a line "→ StateUSBAbsent" never appears; a step would wait for it in vain (up to 180 s)
    and reject.

    Starting with a stick: normally the stick is reported before the start-up timer (5 s) runs out,
    and then the Oradio4 only writes "State changed: StateStartUp → StateIdle". The line "USB state
    known: finishing start-up" is added only when the stick is reported later than the timer.

    The state machine runs with the harness of tests/unit/test_state_machine_race.py: the real class
    from Main/, with fake leds, fake MPD and a log that records everything.
"""

import ast
import importlib.util
import re
import time
from pathlib import Path

import pytest

from oradiotest import catalogue, device, log_contract
from oradiotest.log_contract import ABSENT, PRESENT, REJECTING_LEVELS

REPO = Path(__file__).resolve().parents[2]
STICK_GONE = log_contract.USB_ABSENT.text
STARTED_UP = log_contract.STARTUP_COMPLETE.text


def _harness():
    path = REPO / "tests" / "unit" / "test_state_machine_race.py"
    spec = importlib.util.spec_from_file_location("oradiotest_harnas_toestandsmachine", path)
    assert spec is not None and spec.loader is not None, path
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _info(recorder) -> list[str]:
    return [text for level, text in recorder.log if level == "info"]


@pytest.mark.check("TST-24")
def test_stick_gone_in_the_log():
    harness = _harness()
    recorder = harness._Recorder()  # pylint: disable=protected-access
    state_machine, ns = harness._load(recorder)  # pylint: disable=protected-access

    # Stick out during music, stop, idle and web radio (USB-06, USB-07, USB-08)
    for begin in ("StatePlay", "StateStop", "StateIdle", "StatePreset3"):
        recorder.clear()
        ns["usb_present"].set()
        machine = state_machine()
        machine.state = begin
        ns["usb_present"].clear()
        machine.transition("StateUSBAbsent")
        time.sleep(0.1)
        assert machine.state == "StateUSBAbsent", begin
        assert any(STICK_GONE in r for r in _info(recorder)), f"{begin}: {_info(recorder)}"

    # Starting without a (usable) stick (USB-02, USB-03, USB-05)
    recorder.clear()
    machine = state_machine()
    machine.state = "StateStartUp"
    ns["usb_present"].clear()
    ns["startup_idle_held"].set()
    machine.release_startup()
    time.sleep(0.1)
    assert machine.state == "StateUSBAbsent"
    assert any(STICK_GONE in r for r in _info(recorder)), f"opstarten: {_info(recorder)}"

    # Starting with a stick (USB-04): the stick is reported before the timer runs out, or after
    for late in (False, True):
        recorder.clear()
        ns["usb_present"].set()
        ns["startup_idle_held"].clear()
        if late:
            ns["usb_known"].clear()
        else:
            ns["usb_known"].set()
        machine = state_machine()
        machine.state = "StateStartUp"
        machine.transition("StateIdle")          # the start-up timer runs out
        if late:
            ns["usb_known"].set()
            machine.release_startup()            # only now the stick is reported
        time.sleep(0.1)
        assert machine.state == "StateIdle", late
        assert any(STARTED_UP in r for r in _info(recorder)), f"stick {'laat' if late else 'op tijd'}: {_info(recorder)}"

    # Every step in the catalogue that waits for a missing stick or for the end of the start-up
    # uses that message
    error = []
    for c in catalogue.load():
        for nr, step in enumerate(c.get("stappen") or [], start=1):
            log = step.get("log", [])
            for message in log if isinstance(log, list) else [log]:
                if ("USBAbsent" in message or "USB absent" in message) and message != STICK_GONE:
                    error.append(f"{c['id']} stap {nr}: '{message}' in plaats van '{STICK_GONE}'")
                if ("start-up" in message or "StateStartUp" in message) and message != STARTED_UP:
                    error.append(f"{c['id']} stap {nr}: '{message}' in plaats van '{STARTED_UP}'")
    assert not error, "\n".join(error)


@pytest.mark.check("TST-25")
def test_log_of_this_boot(tmp_path):
    import os  # pylint: disable=import-outside-toplevel
    import subprocess  # pylint: disable=import-outside-toplevel
    import sys  # pylint: disable=import-outside-toplevel

    from oradiotest.real_oradio import shell  # pylint: disable=import-outside-toplevel

    # The marker on which the log is cut per boot is written by the Oradio4 at every start
    source = (REPO / "Main" / "oradio_control.py").read_text(encoding="utf-8")
    assert 'log_startup_step("imports done")' in source and 'oradio_log.info("STARTUP %' in source

    # A previous boot (in oradio.log.1 and oradio.log), then a new one with a clock an hour behind
    log = tmp_path / "Oradio4" / "logging"
    log.mkdir(parents=True)
    (log / "oradio.log.1").write_text(
        "2026-12-09 10:00:00 - MainThread - oradio_control.py:224 - INFO - STARTUP imports done at 3.10s\n"
        "2026-12-09 10:00:09 - Thread - oradio_control.py:711 - INFO - Transition to StateIdle blocked (USB absent)\n",
        encoding="utf-8")
    (log / "oradio.log").write_text(
        "2026-12-09 10:20:00 - Thread - oradio_control.py:709 - INFO - State changed: StateIdle → StatePlay\n"
        "\x1b[32m2026-12-09 09:25:00 - MainThread - oradio_control.py:224 - INFO - STARTUP imports done at 3.05s\x1b[0m\n"
        "2026-12-09 09:25:08 - Thread - oradio_control.py:709 - INFO - State changed: StateStartUp → StateIdle\n",
        encoding="utf-8")

    def read(since: str) -> list[str]:
        out = subprocess.run([sys.executable, "-c", shell.LOG_PY, since, shell.LOG_SETTINGS], capture_output=True, text=True,
                             env={**os.environ, "HOME": str(tmp_path)}, check=True).stdout
        return [r for r in out.splitlines() if r]

    lines = read("boot")
    assert len(lines) == 2 and "STARTUP imports done" in lines[0] and "StateStartUp → StateIdle" in lines[1]
    assert not any("blocked (USB absent)" in r for r in lines)   # not from the previous boot
    # With a point in time, the lines of the new boot drop out
    after_power = str(int(time.mktime(time.strptime("2026-12-09 10:30:00", "%Y-%m-%d %H:%M:%S"))))
    assert read(after_power) == []


# ---------- Every log message the checks wait for exists in Main/ (INFO and higher) ----------

_LEVELS = {"info", "warning", "error", "critical", "exception"}   # oradio.log keeps INFO and higher
_PLACEHOLDER = re.compile(r"%[-+ 0#]*\d*(?:\.\d+)?[sdifrxXc]|\{[^{}]*\}")
_WILDCARD = "\x00"   # a {value} in a catalogue text: filled in by the test, anything goes


def _templates_and_tokens() -> tuple[list[tuple[list[str], str, str]], set[str]]:
    """The message templates of every log call at INFO and higher in Main/, as (their literal parts
    between placeholders, the level, the file), and every string constant and name in Main/ (the
    values that can fill a placeholder)."""
    templates: list[tuple[list[str], str, str]] = []
    tokens: set[str] = set()
    for path in sorted((REPO / "Main").glob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        # A log message itself is not a value: a DEBUG line must not count as written
        messages = {id(n.args[0]) for n in ast.walk(tree) if isinstance(n, ast.Call)
                    and isinstance(n.func, ast.Attribute) and n.func.attr in _LEVELS | {"debug"} and n.args}
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in messages:
                tokens.add(node.value)
            elif isinstance(node, (ast.Name, ast.ClassDef, ast.FunctionDef)):
                tokens.add(node.id if isinstance(node, ast.Name) else node.name)
            if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                    and node.func.attr in _LEVELS and node.args):
                continue
            message = node.args[0]
            level = "ERROR" if node.func.attr == "exception" else node.func.attr.upper()
            if isinstance(message, ast.Constant) and isinstance(message.value, str):
                templates.append((_PLACEHOLDER.split(message.value), level, path.name))
            elif isinstance(message, ast.JoinedStr):
                parts, current = [], ""
                for value in message.values:
                    if isinstance(value, ast.Constant):
                        current += str(value.value)
                    else:
                        parts.append(current)
                        current = ""
                parts.append(current)
                templates.append((parts, level, path.name))
    return templates, {t for t in tokens if t and len(t) >= 2}


def _known(value: str, tokens: set[str]) -> bool:
    """value is made of strings and names from Main/ (like 'Short press:' + 'ButtonPlay')."""
    value = value.strip()
    if not value or _WILDCARD in value:
        return True
    ok = [True] + [False] * len(value)
    for i in range(len(value)):
        if ok[i]:
            for t in tokens:
                if value.startswith(t, i):
                    ok[i + len(t)] = True
    return ok[-1]


def _written_by_main(fragment: str, templates, tokens) -> bool:
    """Can a log line at INFO or higher contain fragment? Its fixed text must come from a template,
    and what fills a placeholder must be made of strings and names from Main/. A fragment that lies
    wholly in a placeholder (a message passed on, like 'Short press:ButtonPlay' in
    'Send TouchButton message: %s') only has to be made of strings and names from Main/.
    What fills a placeholder at run time cannot be seen here: that a transition to one state is
    logged at INFO is checked by running the state machine (test_stick_gone_in_the_log)."""
    fixed = re.compile(".*".join(re.escape(p) for p in fragment.split(_WILDCARD)))
    if _WILDCARD not in fragment and _known(fragment, tokens) and any(len(p) > 1 for p in templates):
        return True
    for parts in templates:  # pylint: disable=too-many-nested-blocks
        # Within one fixed part of the template
        if len(fragment.replace(_WILDCARD, "").strip()) >= 3 and any(fixed.search(p) for p in parts):
            return True
        # Across placeholders: the end of part i, the parts in between, the start of part j
        for i in range(len(parts) - 1):
            heads = [parts[i][s:] for s in range(len(parts[i]) + 1) if fragment.startswith(parts[i][s:])]
            for j in range(i + 1, len(parts)):
                tails = [parts[j][:e] for e in range(len(parts[j]) + 1) if fragment.endswith(parts[j][:e])]
                for head in heads:
                    for tail in tails:
                        regex = (re.escape(head) + "".join(f"(.*?){re.escape(p)}" for p in parts[i + 1:j])
                                 + f"(.*?){re.escape(tail)}")
                        m = re.fullmatch(regex, fragment, re.S)
                        if m and all(_known(v, tokens) for v in m.groups()):
                            return True
    return False


def _fragment(text: str) -> str:
    """A text of the contract or the catalogue, with every {value} as a wildcard."""
    return re.sub(r"\{[^{}]*\}", _WILDCARD, text)


def _instance_of(text: str, message: log_contract.LogMessage) -> bool:
    """Whether a text of the catalogue is this message of the contract, filled in or not:
    '→ StatePlay' is '→ {state}', "Connected with '{testwifi}'" is "Connected with '{network}'"."""
    regex = ".+".join(re.escape(p) for p in re.split(r"\{[^{}]*\}", message.text))
    return re.fullmatch(regex, re.sub(r"\{[^{}]*\}", "x", text)) is not None


@pytest.mark.check("TST-24")
def test_main_writes_the_log_contract():
    """Every message of the contract is written by its file in Main/, at its level; a message a test
    waits for is at INFO or higher and does not reject the run."""
    templates, tokens = _templates_and_tokens()
    assert len(log_contract.MESSAGES) > 10, log_contract.MESSAGES   # the contract itself must load
    errors = []
    for m in log_contract.MESSAGES:
        if m.level not in log_contract.LEVELS or m.expect not in (PRESENT, ABSENT):
            errors.append(f"{m.name}: niveau {m.level} of verwachting {m.expect} onbekend")
        if m.expect == PRESENT and (m.level == "DEBUG" or m.level in REJECTING_LEVELS):
            errors.append(f"{m.name}: een melding waarop een test wacht hoort op INFO of WARNING, niet {m.level}")
        own = [(parts, level, file) for parts, level, file in templates if file == m.source and level == m.level]
        if not _written_by_main(_fragment(m.text), [parts for parts, _, _ in own], tokens):
            errors.append(f"{m.name}: '{m.text}' niet in een logmelding op {m.level} in Main/{m.source}")
    assert not errors, "\n".join(errors)


@pytest.mark.check("TST-24")
def test_tests_use_the_log_contract():
    """Every log text in the catalogue is a message of the contract, and every message of the
    contract is used by a step or by code of a suite."""
    errors, used = [], set()
    for c in catalogue.load():
        for nr, step in enumerate(c.get("stappen") or [], start=1):
            log = step.get("log")
            for text in log if isinstance(log, list) else [log] if log else []:
                found = [m.name for m in log_contract.MESSAGES if _instance_of(text, m)]
                used.update(found)
                if not found:
                    errors.append(f"{c['id']} stap {nr}: '{text}' staat niet in oradiotest/log_contract.py")
    code = "".join(path.read_text(encoding="utf-8")
                   for folder in ("oradiotest", "tests/real_oradio")
                   for path in sorted((REPO / folder).rglob("*.py")) if path.name != "log_contract.py")
    used |= {m.name for m in log_contract.MESSAGES if re.search(rf"\b{m.name.upper()}\b", code)}
    errors += [f"{m.name} in het logcontract wordt door geen stap of check gebruikt"
               for m in log_contract.MESSAGES if m.name not in used]
    assert not errors, "\n".join(errors)


@pytest.mark.check("TST-24")
def test_the_log_as_a_whole():
    """Where the log is, how many old files there are and how a line looks, as in the contract."""
    env = {}
    for line in (REPO / "constants.env").read_text(encoding="utf-8").splitlines():
        if "=" in line and not line.lstrip().startswith("#"):
            key, value = line.split("=", 1)
            env[key.strip()] = value.strip().strip('"')
    assert log_contract.LOG_DIR == f"~/Oradio4/{env['LOG_DIR']}", "LOG_DIR in constants.env"
    assert log_contract.LOG_FILES == (f"{env['LOG_ORADIO']}.1", env["LOG_ORADIO"]), "LOG_ORADIO in constants.env"
    rotate = re.search(r"^\s*rotate (\d+)", (REPO / "install_resources" / "logrotate.conf.template")
                       .read_text(encoding="utf-8"), re.M)
    assert rotate and rotate.group(1) == "1", "logrotate bewaart meer of minder dan één oud bestand"
    source = (REPO / "Main" / "log_service.py").read_text(encoding="utf-8")
    body = device.constants(source, {"LOG_BODY"})["LOG_BODY"]
    assert re.search(r'^LOG_FORMAT\s*=\s*"%\(asctime\)s - " \+ LOG_BODY', source, re.M), "regel begint met de tijd"
    assert " - %(levelname)s - " in body, "niveau tussen ' - ' in de regel"
    assert "datefmt" not in source, "eigen tijdformat: TIMESTAMP in het logcontract klopt dan niet meer"
    line = "2026-12-10 14:33:34,815 - MainThread - oradio_control.py:224 - ERROR - x"
    assert re.match(log_contract.TIMESTAMP, line) and re.search(log_contract.REJECTING_LINE, line)
