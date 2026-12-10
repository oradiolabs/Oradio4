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
@summary:       Regression test of the log messages in the catalogue: the steps wait for a line in oradio.log, so
    the Oradio4 code must really write that line.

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

from oradiotest import catalogue

REPO = Path(__file__).resolve().parents[2]
STICK_GONE = "blocked (USB absent)"
STARTED_UP = "StateStartUp → StateIdle"


def _harness():
    path = REPO / "tests" / "unit" / "test_state_machine_race.py"
    spec = importlib.util.spec_from_file_location("oradiotest_harnas_toestandsmachine", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _info(recorder) -> list[str]:
    return [text for level, text in recorder.log if level == "info"]


@pytest.mark.check("TST-24", "Stappen: de logmeldingen voor stick weg en opgestart schrijft de Oradio4 echt")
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


@pytest.mark.check("TST-25", "Stappen: na een herstart telt alleen de log van die opstart, ook met een achterlopende klok")
def test_log_of_this_boot(tmp_path):
    import os  # pylint: disable=import-outside-toplevel
    import subprocess  # pylint: disable=import-outside-toplevel
    import sys  # pylint: disable=import-outside-toplevel

    from oradiotest.real_oradio import base  # pylint: disable=import-outside-toplevel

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
        out = subprocess.run([sys.executable, "-c", base.LOG_PY, since], capture_output=True, text=True,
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


def _templates_and_tokens() -> tuple[list[list[str]], set[str]]:
    """The message templates of every log call at INFO and higher in Main/, as their literal parts
    between placeholders, and every string constant and name in Main/ (the values that can fill a
    placeholder)."""
    templates, tokens = [], set()
    for path in sorted((REPO / "Main").glob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        # A log message itself is not a value: a DEBUG line must not count as written
        messages = {id(n.args[0]) for n in ast.walk(tree) if isinstance(n, ast.Call)
                    and isinstance(n.func, ast.Attribute) and n.func.attr in _LEVELS | {"debug"} and n.args}
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in messages:
                tokens.add(node.value)
            elif isinstance(node, (ast.Name, ast.ClassDef, ast.FunctionDef)):
                tokens.add(getattr(node, "id", None) or node.name)
            if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                    and node.func.attr in _LEVELS and node.args):
                continue
            message = node.args[0]
            if isinstance(message, ast.Constant) and isinstance(message.value, str):
                templates.append(_PLACEHOLDER.split(message.value))
            elif isinstance(message, ast.JoinedStr):
                parts, current = [], ""
                for value in message.values:
                    if isinstance(value, ast.Constant):
                        current += str(value.value)
                    else:
                        parts.append(current)
                        current = ""
                parts.append(current)
                templates.append(parts)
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
    for parts in templates:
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


def _messages_waited_for() -> dict[str, str]:
    """{log message: where it is waited for}: the 'log' of every step in the catalogue, the
    LOG_MESSAGES of every check in tests/real_oradio/, and the boot marker of the framework."""
    from oradiotest import real_oradio as ec  # pylint: disable=import-outside-toplevel
    from oradiotest.real_oradio import base  # pylint: disable=import-outside-toplevel
    found = {base.STARTUP_MARK: "oradiotest/real_oradio/base.py (STARTUP_MARK)"}
    for c in catalogue.load():
        for nr, step in enumerate(c.get("stappen") or [], start=1):
            log = step.get("log")
            for message in (log if isinstance(log, list) else [log] if log else []):
                found[re.sub(r"\{[^{}]*\}", _WILDCARD, message)] = f"{c['id']} stap {nr}"
    for name, module in ec.MODULES.items():
        for message in getattr(module, "LOG_MESSAGES", ()):
            found[re.sub(r"\{[^{}]*\}", _WILDCARD, message)] = f"tests/real_oradio/{name}.py"
    return found


@pytest.mark.check("TST-24", "Stappen: de logmeldingen voor stick weg en opgestart schrijft de Oradio4 echt")
def test_every_log_message_is_written():
    templates, tokens = _templates_and_tokens()
    messages = _messages_waited_for()
    assert len(messages) > 20, messages      # the collection itself must keep working
    missing = [f"{where}: '{m.replace(_WILDCARD, '{...}')}'" for m, where in sorted(messages.items())
               if not _written_by_main(m, templates, tokens)]
    assert not missing, ("niet in een logmelding van Main/ op INFO of hoger: " + "; ".join(missing))
