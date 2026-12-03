"""
Vergelijkingstabel: een rij per check, een kolom per run.

    python -m oradiotest compare rapporten/*.json
    python -m oradiotest compare rapporten/*.json --format xlsx --uit vergelijking.xlsx
"""

from pathlib import Path

from oradiotest.rapport import lees

TEKENS = {"geslaagd": "✅", "afgekeurd": "❌", "onvolledig": "⚠️", "overgeslagen": "–"}
KLEUREN = {"geslaagd": "E5F4E4", "afgekeurd": "FBEBEB", "onvolledig": "F9EEDA", "overgeslagen": "F0EFEC"}


def _kop(r: dict) -> str:
    return f"{r['suite']} {r['apparaat'].get('serienummer', '')} {r['datum_tijd'][:16]}"


def tabel(paden: list[Path]) -> tuple[list[str], list[list[str]]]:
    rapporten = sorted((lees(p) for p in paden), key=lambda r: r["datum_tijd"])
    ids = sorted({i for r in rapporten for i in r["checks"]})
    koppen = ["Check"] + [_kop(r) for r in rapporten]
    rijen = []
    for check_id in ids:
        rij = [check_id]
        for r in rapporten:
            c = r["checks"].get(check_id)
            rij.append(c["status"] if c else "")
        rijen.append(rij)
    rijen.append(["Eindstatus"] + [r["eindstatus"] for r in rapporten])
    return koppen, rijen


def als_markdown(koppen, rijen) -> str:
    regels = ["| " + " | ".join(koppen) + " |", "|" + "---|" * len(koppen)]
    for rij in rijen:
        cellen = [rij[0]] + [f"{TEKENS.get(s, '')} {s}".strip() for s in rij[1:]]
        regels.append("| " + " | ".join(cellen) + " |")
    return "\n".join(regels) + "\n"


def als_excel(koppen, rijen, pad: Path) -> None:
    from openpyxl import Workbook  # pylint: disable=import-outside-toplevel
    from openpyxl.styles import Font, PatternFill, Alignment  # pylint: disable=import-outside-toplevel

    boek = Workbook()
    blad = boek.active
    blad.title = "Vergelijking"
    blad.append(koppen)
    for cel in blad[1]:
        cel.font = Font(bold=True)
        cel.alignment = Alignment(wrap_text=True)
    for rij in rijen:
        blad.append(rij)
        for cel in blad[blad.max_row][1:]:
            if cel.value in KLEUREN:
                cel.fill = PatternFill("solid", fgColor=KLEUREN[cel.value])
    blad.column_dimensions["A"].width = 16
    for i in range(2, len(koppen) + 1):
        blad.column_dimensions[blad.cell(1, i).column_letter].width = 24
    boek.save(pad)
