#!/usr/bin/env python3
"""
  ####   #####     ##    #####      #     ####
 #    #  #    #   #  #   #    #     #    #    #
 #    #  #    #  #    #  #    #     #    #    #
 #    #  #####   ######  #    #     #    #    #
 #    #  #   #   #    #  #    #     #    #    #
  ####   #    #  #    #  #####      #     ####

Created on December 1, 2026
@author:        Henk Stevens & Olaf Mastenbroek & Onno Janssen
@copyright:     Copyright 2026, Oradio Stichting
@license:       GNU General Public License (GPL)
@organization:  Oradio Stichting
@version:       1
@email:         oradioinfo@stichtingoradio.nl
@status:        Development
@summary:       Report: one format for all three suites. The report itself is in Dutch (keys and texts).

    Every run writes three files with the same name in reports/:
      .json  the source, for comparing and keeping
      .txt   readable overview
      .xlsx  the columns of the current test sheets

    Secrets (passwords, tokens, keys, wifi names of customers) are masked here, in one place,
    before anything is written.
"""

import json
import os
import re
import subprocess
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

# The statuses, here only. REJECTED: a deviation was found (something does not match).
# INCOMPLETE: no verdict was possible (missing prerequisite, failed measurement, wrong test setup,
# not run); never for a found deviation. SKIPPED: off in the config on purpose, does not count for
# the final status. See "Every check of the run is in the report" in oradiotest/README.md.
PASSED = "geslaagd"
REJECTED = "afgekeurd"
INCOMPLETE = "onvolledig"
SKIPPED = "overgeslagen"
STATUSES = (PASSED, REJECTED, INCOMPLETE, SKIPPED)

MASK = "***"
# A key is secret when one of its words (separated by _, - or .) is in here:
# 'password', 'rms_key' and 'X-Api-Key' are, 'ssh_hostkey' and 'keuze' are not.
_SECRET_WORDS = {"pass", "passwd", "password", "wachtwoord", "psk", "secret", "token",
                 "key", "apikey", "sleutel", "ssid"}
# Keys with such a word that are public anyway: an outcome (yes/no) or the name of the test network
_PUBLIC_KEYS = {"wachtwoord_gelijk", "test_wifi_ssid"}
# In text: <name>=<value> or <name>: <value>, also with quotes as in JSON ("psk": "secret").
# No letter may come before the name: 'api_key=' matches, 'HOSTKEY=' does not.
_SECRET_TEXT = re.compile(
    r"""((?<![A-Za-z])["']?(?:password|passwd|wachtwoord|psk|secret|token|api[_-]?key|key)["']?\s*[=:]\s*)"""
    r"""("[^"]*"|'[^']*'|[^\s,;}]+)""", re.IGNORECASE)


def _secret_key(key: Any) -> bool:
    text = str(key).lower()
    if text in _PUBLIC_KEYS:
        return False
    return any(word in _SECRET_WORDS for word in re.split(r"[_\-.\s]+", text))


def _mask_value(m: re.Match) -> str:
    value = m.group(2)
    quote_char = value[0] if value[:1] in ("'", '"') else ""
    return m.group(1) + quote_char + MASK + quote_char


EXCEL_COLUMNS = ["Step", "Description", "Expected", "Actual", "Conclusion",
                 "GitHub Issue", "Tested by", "Date", "Release", "SWID"]


def mask(value: Any) -> Any:
    """Copy of value with secrets replaced by ***."""
    if isinstance(value, dict):
        return {k: (MASK if _secret_key(k) else mask(v)) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [mask(v) for v in value]
    if isinstance(value, str):
        return _SECRET_TEXT.sub(_mask_value, value)
    return value


def git_info(repo: Path) -> dict:
    """
    Branch and short commit of the code that was tested.

    For a pull request, GitHub Actions tests a temporary merge commit of the branch with
    main, without a branch name ('HEAD'). Then branch and commit come from the pull request
    itself; the merge commit is added as 'getest_als'.
    """
    event = os.environ.get("GITHUB_EVENT_PATH")
    if os.environ.get("GITHUB_HEAD_REF") and event and Path(event).is_file():
        pr = json.loads(Path(event).read_text(encoding="utf-8")).get("pull_request", {})
        return {"versie": os.environ["GITHUB_HEAD_REF"],
                "commit": pr.get("head", {}).get("sha", "onbekend")[:7],
                "pull_request": pr.get("number"),
                "getest_als": os.environ.get("GITHUB_SHA", "")[:7]}

    def git(*args):
        try:
            return subprocess.run(["git", *args], cwd=repo, capture_output=True, text=True,
                                  timeout=10, check=False).stdout.strip()
        except (OSError, subprocess.SubprocessError):
            return ""
    branch = os.environ.get("GITHUB_REF_NAME") or git("rev-parse", "--abbrev-ref", "HEAD")
    return {"versie": branch or "onbekend", "commit": git("rev-parse", "--short", "HEAD") or "onbekend"}


@dataclass
class Report:
    """One run of one suite on one device."""

    suite: str
    software: dict
    device: dict
    interaction: str
    tested_by: str = ""
    checks: dict = field(default_factory=dict)
    extra: dict = field(default_factory=dict)  # what a suite records besides (address, handover, ...)
    header: dict = field(default_factory=dict)  # extra lines at the top of the text version: {label: value}
    start: datetime = field(default_factory=lambda: datetime.now().astimezone())

    # Every argument after status is keyword-only and optional: one field of the report each
    def check(self, check_id: str, title: str, status: str, *,  # pylint: disable=too-many-arguments
              duration_s: float | None = None,
              evidence: Any = None, remark: str = "", issue: str = "",
              steps: list | None = None) -> None:
        """Record the outcome of one check. The same ID a second time replaces the first."""
        if status not in STATUSES:
            raise ValueError(f"Onbekende status '{status}'")
        self.checks[check_id] = {
            "titel": title, "status": status, "duur_s": duration_s,
            "bewijs": mask(evidence), "opmerking": mask(remark),
            "issue": issue, "stappen": mask(steps or []),
        }

    @property
    def final_status(self) -> str:
        """Rejected if one check is rejected, incomplete if one is incomplete."""
        statuses = {c["status"] for c in self.checks.values()}
        if REJECTED in statuses:
            return REJECTED
        if INCOMPLETE in statuses or not self.checks:
            return INCOMPLETE
        return PASSED

    def as_dict(self) -> dict:
        """The report as the JSON file holds it."""
        return {
            "suite": self.suite,
            "run_id": f"{self.suite}-{self.start:%Y%m%d-%H%M%S}",
            "datum_tijd": self.start.isoformat(timespec="seconds"),
            "software": self.software,
            "apparaat": mask(self.device),
            "bediening": self.interaction,
            "getest_door": self.tested_by,
            "checks": self.checks,
            "eindstatus": self.final_status,
            **({"extra": mask(self.extra)} if self.extra else {}),
            **({"kop": mask(self.header)} if self.header else {}),
        }

    def write(self, folder: Path) -> Path:
        """Write .json, .txt and .xlsx; return the path of the JSON."""
        folder.mkdir(parents=True, exist_ok=True)
        serial_number = str(self.device.get("serienummer", "onbekend")).replace("/", "-")
        base = folder / f"{self.suite}_{serial_number}_{self.start:%Y%m%d-%H%M%S}"
        data = self.as_dict()
        base.with_suffix(".json").write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
        base.with_suffix(".txt").write_text(_as_text(data), encoding="utf-8")
        _as_excel(data, base.with_suffix(".xlsx"))
        return base.with_suffix(".json")


def read(path: Path) -> dict:
    """Read a report JSON."""
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _as_text(data: dict) -> str:
    lines = [
        f"Suite:        {data['suite']}",
        f"Datum:        {data['datum_tijd']}",
        f"Software:     {data['software'].get('versie')}"
        + (f" ({data['software']['commit']})" if data['software'].get('commit') else "")
        + (f", pull request #{data['software']['pull_request']}" if data['software'].get('pull_request') else ""),
        f"Apparaat:     {data['apparaat'].get('serienummer')} - {data['apparaat'].get('hardware', '')}",
        f"Bediening:    {data['bediening']}",
        f"Getest door:  {data['getest_door']}",
        f"Eindstatus:   {data['eindstatus'].upper()}",
    ]
    for label, value in (data.get("kop") or {}).items():
        lines.append(f"{label + ':':<14}{value}")
    lines.append("")
    width = max((len(i) for i in data["checks"]), default=8) + 2
    for check_id, c in data["checks"].items():
        line = f"{c['status']:<13} {check_id:<{width}} {c['titel']}"
        if c.get("issue"):
            line += f"  [{c['issue']}]"
        lines.append(line)
        for remark in (c.get("opmerking") or "").splitlines():
            lines.append(" " * (15 + width) + f"- {remark}")
    return "\n".join(lines) + "\n"


def _expected_and_actual(c: dict) -> tuple[str, str]:
    """For a check without steps: what was expected and what happened, for the Excel version."""
    evidence = c.get("bewijs") or {}
    if isinstance(evidence, dict) and "tests" in evidence:
        # Regression test: a check is a group of pytest tests
        expected = f"{evidence['tests']} test(s) geslaagd"
        actual = (f"{evidence['geslaagd']} geslaagd, {evidence['afgekeurd']} afgekeurd, "
                  f"{evidence['overgeslagen']} overgeslagen")
    elif isinstance(evidence, dict):
        expected = ""
        actual = "\n".join(f"{k}: {json.dumps(v, ensure_ascii=False) if isinstance(v, (dict, list)) else v}"
                           for k, v in evidence.items())
    else:
        expected, actual = "", str(evidence) if evidence else ""
    if c.get("opmerking"):
        actual = f"{actual}\n{c['opmerking']}".strip()
    return expected, actual


def _excel_rows(data: dict):
    """The rows of the Excel version: one per check, or one per step of a check with steps."""
    tail = [data["getest_door"], data["datum_tijd"][:10], data["software"].get("versie", ""),
            data["software"].get("commit", "")]
    for check_id, c in data["checks"].items():
        steps = c.get("stappen") or []
        if not steps:
            expected, actual = _expected_and_actual(c)
            yield [check_id, c["titel"], expected, actual, c["status"], c.get("issue", ""), *tail]
        for nr, step in enumerate(steps, start=1):
            yield [f"{check_id}.{nr}", step.get("doe", ""), step.get("verwacht", ""),
                   step.get("opmerking", ""), step.get("status", ""), step.get("issue", ""), *tail]


def _as_excel(data: dict, path: Path) -> None:
    from openpyxl import Workbook  # pylint: disable=import-outside-toplevel
    from openpyxl.styles import Alignment, Font  # pylint: disable=import-outside-toplevel

    workbook = Workbook()
    sheet = workbook.active
    sheet.title = data["suite"][:31]
    sheet.append(EXCEL_COLUMNS)
    for cell in sheet[1]:
        cell.font = Font(bold=True)
    for row in _excel_rows(data):
        sheet.append(row)
    # Several lines in a cell (e.g. one line per failed test): wrap text
    for row in sheet.iter_rows(min_row=2):
        for cell in row:
            cell.alignment = Alignment(wrap_text=True, vertical="top")
    for column, width in zip("ABCDEFGHIJ", (24, 50, 40, 70, 13, 12, 14, 11, 22, 10), strict=True):
        sheet.column_dimensions[column].width = width
    sheet.freeze_panes = "B2"
    workbook.save(path)
