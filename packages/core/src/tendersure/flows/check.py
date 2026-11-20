"""The check (spec 03): a workbook after hand edits -> every problem, by sheet
and row. It never writes to the workbook it checks."""

import os
from collections import Counter, defaultdict
from dataclasses import dataclass
from typing import Dict, List, Optional

from .. import categories as cat
from ..paths import current
from .common import log


@dataclass
class CheckResult:
    findings: list                      # validate.Finding
    out: str                            # the report workbook

    @property
    def errors(self) -> int:
        return sum(f.severity == "error" for f in self.findings)

    @property
    def warnings(self) -> int:
        return sum(f.severity == "warning" for f in self.findings)

    @property
    def per_sheet(self) -> Dict[str, Counter]:
        per = defaultdict(Counter)
        for f in self.findings:
            per[f.sheet][f.severity] += 1
        return dict(per)


def check(workbook: str, client: Optional[str] = None, categories: Optional[str] = None,
          against: Optional[str] = None, out: Optional[str] = None) -> CheckResult:
    """Every platform and template rule the body knows, on a workbook; with `categories`, also that each
    category has its sheet; with `against`, what changed since generation."""
    from .. import check as ck
    cats = cat.load(categories) if categories else None
    findings = ck.check_workbook(workbook, client, cats, against)
    out = out or os.path.join(current().reports, os.path.splitext(os.path.basename(workbook))[0] + "_check.xlsx")
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    write_report(findings, out)
    r = CheckResult(findings, out)
    for sheet, c in sorted(r.per_sheet.items()):
        if c["error"]:
            log.info(f"  {sheet}: {c['error']} errors, {c['warning']} warnings")
    log.info(f"check: {r.errors} errors, {r.warnings} warnings in {len(r.per_sheet)} sheets "
             f"({', '.join(f'{rule} {n}' for rule, n in Counter(f.rule for f in findings if f.severity == 'error').most_common(8))})"
             f" -> {out}")
    return r


def write_report(findings: List, path: str):
    import openpyxl
    from openpyxl.styles import Font, PatternFill
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Findings"
    head = ["Sheet", "Row", "Rule", "Severity", "Class", "Problem", "Suggested fix"]
    ws.append(head)
    for f in findings:
        ws.append([f.sheet, f.excel_row, f.rule, f.severity, f.kind, f.message, f.suggestion])
    red = PatternFill("solid", fgColor="FFF4CCCC")
    for row in ws.iter_rows(min_row=2):
        if row[3].value == "error":
            row[3].fill = red
    for c, w in zip(ws[1], [20, 6, 20, 9, 9, 80, 60]):
        c.font = Font(bold=True)
        ws.column_dimensions[c.column_letter].width = w
    ws.freeze_panes = "A2"
    ws = wb.create_sheet("Summary")
    ws.append(["Sheet", "Errors", "Warnings"])
    per = defaultdict(Counter)
    for f in findings:
        per[f.sheet][f.severity] += 1
    for sheet, c in sorted(per.items()):
        ws.append([sheet, c["error"], c["warning"]])
    wb.save(path)


def preview_sheet(workbook: str, code: str):
    """(every sheet name, the sheet asked for - or the first when code is '' or 'first' - parsed), or
    None when there is no such sheet (spec 16 F)."""
    import openpyxl
    from ..parser import parse_sheet
    wb = openpyxl.load_workbook(workbook, data_only=True)
    names = wb.sheetnames
    name = code if code in names else (names[0] if code in ("", "first") and names else None)
    if name is None:
        return None
    return names, name, parse_sheet(wb[name], os.path.basename(workbook))
