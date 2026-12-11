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
@summary:       What runs: the checks from the catalogue (tests/catalogue/) with their ID, title, suites and
    order, and the plan per suite.
"""

from __future__ import annotations

import re
from functools import cache
from typing import Any

from oradiotest import catalogue

# Everything here comes from the catalogue (tests/catalogue/<id>.yaml): per check the ID, title,
# suites, the order on the Oradio, and the outcome name (uitslag) under which the code records the result.
# The catalogue is loaded and validated on first use, not on import, so an invalid file stops the
# run with a clear message (InvalidCheck) instead of stopping every import of this package.


@cache
def checks() -> list[dict]:
    """The catalogue: every check, loaded and validated once."""
    return catalogue.load()


@cache
def outcome_ids() -> dict[str, tuple[str, str]]:
    """Outcome name (uitslag) -> (check ID, title)."""
    return {c["uitslag"]: (c["id"], c["titel"]) for c in checks() if c.get("uitslag")}


@cache
def titles() -> dict[str, str]:
    """Check ID -> title."""
    return {c["id"]: c["titel"] for c in checks()}


@cache
def not_in_loop() -> frozenset[str]:
    """Code of the framework itself (oradiotest/real_oradio/) is not a step of its own: choosing
    the Oradio happens before the test, run() is the test."""
    return frozenset(m for c in checks() for file, m in catalogue.code_paths(c)
                     if file.startswith("oradiotest/real_oradio/"))


@cache
def after_passed_test() -> frozenset[str]:
    """Code that runs only after a test that passed completely (field na_geslaagde_test: the
    handover)."""
    return frozenset(m for c in checks() if c.get("na_geslaagde_test") for m in catalogue.code_on_oradio(c))


def plan(suite: str, only: list[str] | None = None) -> list[tuple[int, str, Any]]:
    """What runs on the Oradio in this suite, in order: (volgorde, "code", method name) once per
    method of the code on a real Oradio, and (volgorde, "stappen", check) per check with steps. With
    only, only those checks with steps run (the code on a real Oradio always runs)."""
    code: dict[str, int] = {}
    steps: list[tuple[int, str, Any]] = []
    for c in catalogue.for_suite(checks(), suite):
        for method in catalogue.code_on_oradio(c):
            if method not in not_in_loop():
                code[method] = min(code.get(method, 10**6), catalogue.order(c))
        if c.get("stappen") and not catalogue.code_on_oradio(c) and (not only or c["id"] in only):
            steps.append((catalogue.order(c), "stappen", c))
    items: list[tuple[int, str, Any]] = [(v, "code", m) for m, v in code.items()]
    items += steps
    return sorted(items, key=lambda i: (i[0], 0 if i[1] == "code" else 1, str(i[2] if i[1] == "code" else i[2]["id"])))


def expected_checks(suite: str, only: list[str] | None = None) -> list[dict]:
    """Every check that this run must report on: the checks of the code in the plan, the checks the
    framework records itself (choosing the Oradio, the run), and the checks with steps in the plan.
    make_report() gives each one without a result a status of its own, so none disappears."""
    items = plan(suite, only)
    code = {m for _, kind, m in items if kind == "code"} | not_in_loop()
    steps = {c["id"] for _, kind, c in items if kind == "stappen"}
    return [c for c in catalogue.for_suite(checks(), suite)
            if c["id"] in steps or set(catalogue.code_on_oradio(c)) & code]


def checks_of(method: str, suite: str) -> list[dict]:
    """The checks that one method of the code on a real Oradio records in this suite."""
    return [c for c in catalogue.for_suite(checks(), suite) if method in catalogue.code_on_oradio(c)]


def has_handover(suite: str) -> bool:
    """Whether this suite ends with a handover: it holds code that runs only after a test that
    passed completely (na_geslaagde_test), such as customer wifi and the RMS settings."""
    return any(checks_of(m, suite) for m in after_passed_test())


def in_suite(cid: str, suite: str) -> bool:
    """Whether the check with this ID is in this suite."""
    return any(c["id"] == cid and suite in c["suites"] for c in checks())


def check_id(name: str) -> tuple[str, str]:
    """Check ID and title for an outcome name; unknown names get UITSLAG-<name>."""
    if name in outcome_ids():
        return outcome_ids()[name]
    return "UITSLAG-" + re.sub(r"[^A-Za-z0-9]+", "-", name).strip("-").upper(), name
