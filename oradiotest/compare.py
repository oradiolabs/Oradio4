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
@summary:       Comparison table: a row per check, a column per run.

        python -m oradiotest compare reports/*.json
        python -m oradiotest compare reports/*.json --format xlsx --out comparison.xlsx
"""

from pathlib import Path

from oradiotest.report import INCOMPLETE, PASSED, REJECTED, SKIPPED, read

SYMBOLS = {PASSED: "✅", REJECTED: "❌", INCOMPLETE: "⚠️", SKIPPED: "–"}
COLORS = {PASSED: "E5F4E4", REJECTED: "FBEBEB", INCOMPLETE: "F9EEDA", SKIPPED: "F0EFEC"}


def _header(r: dict) -> str:
    return f"{r['suite']} {r['apparaat'].get('serienummer', '')} {r['datum_tijd'][:16]}"


def table(paths: list[Path]) -> tuple[list[str], list[list[str]]]:
    """Headers and rows: one row per check ID, one column per report, oldest first."""
    reports = sorted((read(p) for p in paths), key=lambda r: r["datum_tijd"])
    ids = sorted({i for r in reports for i in r["checks"]})
    headers = ["Check"] + [_header(r) for r in reports]
    rows = []
    for check_id in ids:
        row = [check_id]
        for r in reports:
            c = r["checks"].get(check_id)
            row.append(c["status"] if c else "")
        rows.append(row)
    rows.append(["Eindstatus"] + [r["eindstatus"] for r in reports])
    return headers, rows


def as_markdown(headers, rows) -> str:
    """The table as Markdown, with a symbol per status."""
    lines = ["| " + " | ".join(headers) + " |", "|" + "---|" * len(headers)]
    for row in rows:
        cells = [row[0]] + [f"{SYMBOLS.get(s, '')} {s}".strip() for s in row[1:]]
        lines.append("| " + " | ".join(cells) + " |")
    return "\n".join(lines) + "\n"


def as_excel(headers, rows, path: Path) -> None:
    """The table as an Excel file, with a colour per status."""
    from openpyxl import Workbook  # pylint: disable=import-outside-toplevel
    from openpyxl.styles import Font, PatternFill, Alignment  # pylint: disable=import-outside-toplevel

    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Vergelijking"
    sheet.append(headers)
    for cell in sheet[1]:
        cell.font = Font(bold=True)
        cell.alignment = Alignment(wrap_text=True)
    for row in rows:
        sheet.append(row)
        for cell in sheet[sheet.max_row][1:]:
            if cell.value in COLORS:
                cell.fill = PatternFill("solid", fgColor=COLORS[cell.value])
    sheet.column_dimensions["A"].width = 16
    for i in range(2, len(headers) + 1):
        sheet.column_dimensions[sheet.cell(1, i).column_letter].width = 24
    workbook.save(path)
