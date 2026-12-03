"""
Bouwblok Rapport: één formaat voor alle drie de suites.

Elke run schrijft in rapporten/ drie bestanden met dezelfde naam:
  .json  de bron, voor vergelijken en bewaren
  .txt   leesbaar overzicht
  .xlsx  de kolommen van de huidige testbestanden

Geheimen (wachtwoorden, tokens, sleutels, wifinamen van klanten) worden hier
centraal gemaskeerd, vóórdat er iets wordt weggeschreven.
"""

import json
import os
import re
import subprocess
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

GESLAAGD = "geslaagd"
AFGEKEURD = "afgekeurd"
ONVOLLEDIG = "onvolledig"
OVERGESLAGEN = "overgeslagen"
STATUSSEN = (GESLAAGD, AFGEKEURD, ONVOLLEDIG, OVERGESLAGEN)

MASKER = "***"
_GEHEIME_SLEUTELS = re.compile(r"(pass|wachtwoord|psk|secret|token|key|sleutel|ssid)", re.IGNORECASE)
_GEHEIME_TEKST = re.compile(r"((?:password|passwd|psk|token|key)\s*[=:]\s*)(\S+)", re.IGNORECASE)

EXCEL_KOLOMMEN = ["Step", "Description", "Expected", "Actual", "Conclusion",
                  "GitHub Issue", "Tested by", "Date", "Release", "SWID"]


def maskeer(waarde: Any) -> Any:
    """Kopie van waarde met geheimen vervangen door ***."""
    if isinstance(waarde, dict):
        return {k: (MASKER if _GEHEIME_SLEUTELS.search(str(k)) else maskeer(v)) for k, v in waarde.items()}
    if isinstance(waarde, (list, tuple)):
        return [maskeer(v) for v in waarde]
    if isinstance(waarde, str):
        return _GEHEIME_TEKST.sub(lambda m: m.group(1) + MASKER, waarde)
    return waarde


def git_info(repo: Path) -> dict:
    """
    Branch en korte commit van de code die getest is.

    Bij een pull request test GitHub Actions een tijdelijke merge-commit van de
    branch met main, zonder branchnaam ('HEAD'). Dan komen branch en commit uit
    de pull request zelf; de merge-commit staat erbij als 'getest_als'.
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
class Rapport:
    """Eén run van één suite op één apparaat."""

    suite: str
    software: dict
    apparaat: dict
    bediening: str
    getest_door: str = ""
    checks: dict = field(default_factory=dict)
    extra: dict = field(default_factory=dict)   # wat een suite verder vastlegt (adres, oplevering, ...)
    kop: dict = field(default_factory=dict)     # extra regels bovenaan de tekstversie: {label: waarde}
    start: datetime = field(default_factory=lambda: datetime.now().astimezone())

    def check(self, check_id: str, titel: str, status: str, *, duur_s: float | None = None,
              bewijs: Any = None, opmerking: str = "", issue: str = "",
              stappen: list | None = None) -> None:
        """Leg de uitkomst van één check vast. Een tweede keer hetzelfde ID vervangt de eerste."""
        if status not in STATUSSEN:
            raise ValueError(f"Onbekende status '{status}'")
        self.checks[check_id] = {
            "titel": titel, "status": status, "duur_s": duur_s,
            "bewijs": maskeer(bewijs), "opmerking": maskeer(opmerking),
            "issue": issue, "stappen": maskeer(stappen or []),
        }

    @property
    def eindstatus(self) -> str:
        """Afgekeurd als er één check is afgekeurd, onvolledig als er één onvolledig is."""
        statussen = {c["status"] for c in self.checks.values()}
        if AFGEKEURD in statussen:
            return AFGEKEURD
        if ONVOLLEDIG in statussen or not self.checks:
            return ONVOLLEDIG
        return GESLAAGD

    def als_dict(self) -> dict:
        return {
            "suite": self.suite,
            "run_id": f"{self.suite}-{self.start:%Y%m%d-%H%M%S}",
            "datum_tijd": self.start.isoformat(timespec="seconds"),
            "software": self.software,
            "apparaat": maskeer(self.apparaat),
            "bediening": self.bediening,
            "getest_door": self.getest_door,
            "checks": self.checks,
            "eindstatus": self.eindstatus,
            **({"extra": maskeer(self.extra)} if self.extra else {}),
            **({"kop": maskeer(self.kop)} if self.kop else {}),
        }

    def schrijf(self, map_: Path) -> Path:
        """Schrijf .json, .txt en .xlsx; geef het pad van de JSON terug."""
        map_.mkdir(parents=True, exist_ok=True)
        serienummer = str(self.apparaat.get("serienummer", "onbekend")).replace("/", "-")
        basis = map_ / f"{self.suite}_{serienummer}_{self.start:%Y%m%d-%H%M%S}"
        data = self.als_dict()
        basis.with_suffix(".json").write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
        basis.with_suffix(".txt").write_text(_als_tekst(data), encoding="utf-8")
        _als_excel(data, basis.with_suffix(".xlsx"))
        return basis.with_suffix(".json")


def lees(pad: Path) -> dict:
    """Lees een rapport-JSON."""
    return json.loads(Path(pad).read_text(encoding="utf-8"))


def _als_tekst(data: dict) -> str:
    regels = [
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
    for label, waarde in (data.get("kop") or {}).items():
        regels.append(f"{label + ':':<14}{waarde}")
    regels.append("")
    breedte = max((len(i) for i in data["checks"]), default=8) + 2
    for check_id, c in data["checks"].items():
        regel = f"{c['status']:<13} {check_id:<{breedte}} {c['titel']}"
        if c.get("issue"):
            regel += f"  [{c['issue']}]"
        regels.append(regel)
        for opmerking in (c.get("opmerking") or "").splitlines():
            regels.append(" " * (15 + breedte) + f"- {opmerking}")
    return "\n".join(regels) + "\n"


def _als_excel(data: dict, pad: Path) -> None:
    from openpyxl import Workbook  # pylint: disable=import-outside-toplevel
    from openpyxl.styles import Alignment, Font  # pylint: disable=import-outside-toplevel

    boek = Workbook()
    blad = boek.active
    blad.title = data["suite"][:31]
    blad.append(EXCEL_KOLOMMEN)
    for cel in blad[1]:
        cel.font = Font(bold=True)

    datum = data["datum_tijd"][:10]
    release = data["software"].get("versie", "")
    swid = data["software"].get("commit", "")
    for check_id, c in data["checks"].items():
        stappen = c.get("stappen") or []
        if not stappen:
            bewijs = c.get("bewijs") or {}
            if isinstance(bewijs, dict) and "tests" in bewijs:
                # Regressie: een check is een groep pytest-tests
                expected = f"{bewijs['tests']} test(s) geslaagd"
                actual = (f"{bewijs['geslaagd']} geslaagd, {bewijs['afgekeurd']} afgekeurd, "
                          f"{bewijs['overgeslagen']} overgeslagen")
            else:
                expected = ""
                if isinstance(bewijs, dict):
                    actual = "\n".join(f"{k}: {json.dumps(v, ensure_ascii=False) if isinstance(v, (dict, list)) else v}"
                                        for k, v in bewijs.items())
                else:
                    actual = str(bewijs) if bewijs else ""
            if c.get("opmerking"):
                actual = f"{actual}\n{c['opmerking']}".strip()
            blad.append([check_id, c["titel"], expected, actual, c["status"], c.get("issue", ""),
                         data["getest_door"], datum, release, swid])
            continue
        for nr, stap in enumerate(stappen, start=1):
            blad.append([f"{check_id}.{nr}", stap.get("doe", ""), stap.get("verwacht", ""),
                         stap.get("opmerking", ""), stap.get("status", ""), stap.get("issue", ""),
                         data["getest_door"], datum, release, swid])

    # Meerdere regels in een cel (bijv. één regel per mislukte test): tekstterugloop aan
    for rij in blad.iter_rows(min_row=2):
        for cel in rij:
            cel.alignment = Alignment(wrap_text=True, vertical="top")
    for kolom, breedte in zip("ABCDEFGHIJ", (24, 50, 40, 70, 13, 12, 14, 11, 22, 10)):
        blad.column_dimensions[kolom].width = breedte
    blad.freeze_panes = "B2"
    boek.save(pad)
