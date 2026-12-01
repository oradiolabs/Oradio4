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
    """Branch en korte commit van de repo waaruit getest wordt."""
    def git(*args):
        try:
            return subprocess.run(["git", *args], cwd=repo, capture_output=True, text=True,
                                  timeout=10, check=False).stdout.strip()
        except (OSError, subprocess.SubprocessError):
            return ""
    return {"versie": git("rev-parse", "--abbrev-ref", "HEAD") or "onbekend",
            "commit": git("rev-parse", "--short", "HEAD") or "onbekend"}


@dataclass
class Rapport:
    """Eén run van één suite op één apparaat."""

    suite: str
    software: dict
    apparaat: dict
    bediening: str
    getest_door: str = ""
    checks: dict = field(default_factory=dict)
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
        f"Software:     {data['software'].get('versie')} ({data['software'].get('commit')})",
        f"Apparaat:     {data['apparaat'].get('serienummer')} - {data['apparaat'].get('hardware', '')}",
        f"Bediening:    {data['bediening']}",
        f"Getest door:  {data['getest_door']}",
        f"Eindstatus:   {data['eindstatus'].upper()}",
        "",
    ]
    for check_id, c in data["checks"].items():
        regel = f"{c['status']:<13} {check_id:<12} {c['titel']}"
        if c.get("opmerking"):
            regel += f"  -- {c['opmerking']}"
        if c.get("issue"):
            regel += f"  [{c['issue']}]"
        regels.append(regel)
    return "\n".join(regels) + "\n"


def _als_excel(data: dict, pad: Path) -> None:
    from openpyxl import Workbook  # pylint: disable=import-outside-toplevel
    from openpyxl.styles import Font  # pylint: disable=import-outside-toplevel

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
            actual = c.get("opmerking") or (json.dumps(c["bewijs"], ensure_ascii=False) if c.get("bewijs") else "")
            blad.append([check_id, c["titel"], "", actual, c["status"], c.get("issue", ""),
                         data["getest_door"], datum, release, swid])
            continue
        for nr, stap in enumerate(stappen, start=1):
            blad.append([f"{check_id}.{nr}", stap.get("doe", ""), stap.get("verwacht", ""),
                         stap.get("opmerking", ""), stap.get("status", ""), stap.get("issue", ""),
                         data["getest_door"], datum, release, swid])

    for kolom, breedte in zip("ABCDEFGHIJ", (12, 50, 50, 40, 13, 12, 14, 11, 14, 10)):
        blad.column_dimensions[kolom].width = breedte
    boek.save(pad)
