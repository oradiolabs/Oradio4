"""
Wat er draait: de checks uit de catalogus (tests/catalogus/) met hun ID, titel, suites en
volgorde, en het plan per suite.
"""

from __future__ import annotations

import re

from oradiotest import catalogus

# The checks come from the catalogue (tests/catalogus/<id>.yaml): per check the ID, title, suites,
# the order on the Oradio, and the step name under which this script records the result.
CATALOGUS = catalogus.laad()

STAP_IDS = {c["stap"]: (c["id"], c["titel"]) for c in CATALOGUS if c.get("stap")}

TITELS = {c["id"]: c["titel"] for c in CATALOGUS}

# Code that is not a step of its own: choosing the Oradio happens before the test, run() is the test
NIET_IN_DE_LUS = {"choose_oradio", "run"}

NA_GESLAAGDE_TEST = {"s13_handover"}  # the handover only after a complete pass

def plan(suite: str, alleen: list[str] | None = None) -> list[tuple[int, str, object]]:
    """What runs on the Oradio in this suite, in order: (volgorde, "code", method name) once per
    method of the final check, and (volgorde, "stappen", check) per check with steps. With
    alleen, only those checks with steps run (the steps of the final check always run)."""
    code: dict[str, int] = {}
    stappen = []
    for c in catalogus.voor_suite(CATALOGUS, suite):
        for methode in catalogus.code_op_oradio(c):
            if methode not in NIET_IN_DE_LUS:
                code[methode] = min(code.get(methode, 10**6), catalogus.volgorde(c))
        if c.get("stappen") and not catalogus.code_op_oradio(c) and (not alleen or c["id"] in alleen):
            stappen.append((catalogus.volgorde(c), "stappen", c))
    items = [(v, "code", m) for m, v in code.items()] + stappen
    return sorted(items, key=lambda i: (i[0], 0 if i[1] == "code" else 1, str(i[2] if i[1] == "code" else i[2]["id"])))

def checks_van(methode: str, suite: str) -> list[dict]:
    """The checks that one method of the final check records in this suite."""
    return [c for c in catalogus.voor_suite(CATALOGUS, suite) if methode in catalogus.code_op_oradio(c)]

def in_suite(check_id: str, suite: str) -> bool:
    return any(c["id"] == check_id and suite in c["suites"] for c in CATALOGUS)

def check_id(naam: str) -> tuple[str, str]:
    """Check-ID en titel voor een stapnaam; onbekende namen krijgen STAP-<naam>."""
    if naam in STAP_IDS:
        return STAP_IDS[naam]
    return "STAP-" + re.sub(r"[^A-Za-z0-9]+", "-", naam).strip("-").upper(), naam
