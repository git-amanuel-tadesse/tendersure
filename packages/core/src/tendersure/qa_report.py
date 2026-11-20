"""The QA report of a generated workbook: the Decisions tab and its detail tabs (spec 10).
Part of the old brain (spec 22 B): it goes when the brain is rebuilt.
"""

import json
from collections import Counter
from typing import Dict, List, Optional

import openpyxl
from openpyxl.styles import Font

from .plan import ADAPTED, NEW, Plan
from .parser import section_key
from .reports import READ_FILL, _table


def _benchmark_tabs(wb, plans: List[Plan]):
    """Spec 08: each sheet against its group's tab in the client's sample
    criteria - marks per section, and the questions only one side asks."""
    from .benchmark import differences
    compared = [p for p in plans if p.benchmark]
    if not compared:
        return
    marks, questions = [], []
    for p in compared:
        ours = {k: v[0] for k, v in p.section_marks().items()}
        theirs = p.benchmark["split"]
        for k in dict.fromkeys([*ours, *theirs]):
            o, t = ours.get(k, 0), theirs.get(k, 0)
            if o or t:
                marks.append([p.target.code, p.target.description, p.benchmark["tab"], k, o, t, o - t])
        mine = [(section_key(q.row.section), q.row.criteria, q.row.marks or 0) for q in p.questions if q.row.criteria]
        missing, extra = differences(mine, p.benchmark["rows"])
        questions += [[p.target.code, p.benchmark["tab"], "only in the client's tab", k, text, m] for k, text, m in missing]
        questions += [[p.target.code, p.benchmark["tab"], "only in our sheet", k, text, m] for k, text, m in extra]
    _table(wb.create_sheet("Benchmark - marks"),
           ["Code", "Category", "Client's tab", "Section", "Ours", "Client's", "Difference"], marks,
           {"Code": 18, "Category": 50, "Client's tab": 22, "Section": 16})
    wb["Benchmark - marks"].append([])
    wb["Benchmark - marks"].append(["To take the client's split for a sheet, answer 'client' on its M-BENCH- line "
                                    "in the Decisions tab."])
    _table(wb.create_sheet("Benchmark - questions"),
           ["Code", "Client's tab", "Asked", "Section", "Question", "Marks"], questions,
           {"Code": 18, "Client's tab": 22, "Asked": 22, "Question": 70})


def write_qa_report(plans: List[Plan], path: str, items=None, brief_note: Optional[str] = None,
                    proposals: Optional[Dict[str, dict]] = None):
    """`items`: decisions with answers attached (from review.apply_answers);
    computed fresh from the plans when absent. `brief_note`: what became of
    the client's brief (spec 07 B5), shown first under the decisions.
    `proposals`: the model's proposals by sheet code, NOT WRITTEN sheets
    included, so applying the answers asks the model nothing again."""
    from .review import decision_items, number_of
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Decisions"
    items = items if items is not None else decision_items(plans)
    _table(ws, ["ID", "What to decide", "Categories", "Proposed", "Your answer", "Status", "Why / options"],
           [[i.id, i.decide, ", ".join(number_of(c) for c in i.codes), i.proposed,
             i.answer, i.status or ("open" if i.type != "check" else "fix by hand"), i.why] for i in items],
           {"ID": 22, "What to decide": 70, "Categories": 24, "Proposed": 34, "Your answer": 26,
            "Status": 22, "Why / options": 60})
    for r in range(2, len(items) + 2):
        ws.cell(r, 5).fill = READ_FILL
        if str(ws.cell(r, 6).value).startswith(("NOT", "PROBLEM")):
            ws.cell(r, 6).font = Font(bold=True, color="FFC00000")
    ws.append([])
    if brief_note:
        ws.append([brief_note])
        ws.cell(ws.max_row, 1).font = Font(bold=True)
    for line in (
        "This tab is the whole review. Leave 'Your answer' blank to accept the proposal (including model proposals).",
        "Q- rows: 'remove all', 'remove: 3, 7', 'keep: 1, 2', 'reword: 9' (use the proposed wording) or "
        "'reword 9: your own wording'; combine with ';'. Rewording keeps the answer type and marks.",
        "A- rows: 'add all', 'add: 1, 3' or 'skip'. Added questions arrive with 0 marks; give the section marks on its M- row.",
        "N- rows: no source in the corpus; questions need writing (--model drafts them).",
        "M- rows: only the sections to change, e.g. 'technical 10, trade_reference 35'. Each sheet must still total 100.",
        "T- rows: decided once for the whole batch.",
        "Then run: tendersure generate ... --review <this file>. Answers are applied and carried forward.",
        "The Detail tabs are optional background.",
    ):
        ws.append([line])

    # Model proposals, kept so applying the review replays exactly what was shown.
    hidden = wb.create_sheet("_proposals")
    hidden.append(["code", "proposal"])
    for code, proposal in (proposals if proposals is not None else {p.target.code: p.proposal for p in plans}).items():
        if proposal:
            hidden.append([code, json.dumps(proposal, ensure_ascii=False)])
    hidden.sheet_state = "hidden"

    ws = wb.create_sheet("Detail - overview")
    over = []
    for p in plans:
        qs = p.questions
        orig = Counter(q.origin for q in qs)
        errors = sum(1 for f in p.findings if f.severity == "error")
        over.append([
            p.target.code, p.target.description, p.target.group or "", p.skeleton.sheet.name,
            p.skeleton.sheet.description, f"{p.skeleton.score:.2f}", len(qs),
            sum(q.needs_reading for q in qs), orig[ADAPTED], orig[NEW], len(p.suggestions),
            errors, len(p.findings) - errors, p.total(), "; ".join(p.notes),
        ])
    _table(ws, ["Code", "Category", "Group", "Built from", "Built from (description)", "Match",
                "Questions", "To read", "Adapted", "New", "Suggestions", "Errors", "Warnings", "Total",
                "Notes"],
           over, {"Category": 50, "Built from (description)": 44, "Group": 24, "Code": 18, "Built from": 18,
                  "Notes": 50})
    ws.append([])
    ws.append(["To read = rows specific to the category the sheet was built from, plus inserted rows. "
               "They are grouped into the Q- rows of the Decisions tab."])

    rows = []
    for p in plans:
        for i, q in enumerate(p.questions, start=1):
            if not (q.needs_reading or q.origin != "reused unchanged"):
                continue
            rows.append([p.target.code, i, section_key(q.row.section), q.row.criteria, q.origin,
                         "yes" if q.needs_reading else "", q.row.marks, q.row.answer_type,
                         "; ".join(q.notes), q.source])
    ws = wb.create_sheet("Detail - rows")
    _table(ws, ["Code", "Q#", "Section", "Question", "Origin", "Read", "Marks", "Type", "Why", "Source"],
           rows, {"Question": 60, "Why": 60, "Code": 18, "Source": 22})
    for r in range(2, len(rows) + 2):
        if ws.cell(r, 6).value:
            for c in range(1, 11):
                ws.cell(r, c).fill = READ_FILL

    marks_rows = []
    for p in plans:
        sm = p.section_marks()
        for key, (m, sysm, comp) in sm.items():
            if not m and not p.marks_alternatives.get(key):
                continue
            alts = p.marks_alternatives.get(key, {})
            others = sorted({v for n, v in alts.items() if n != p.skeleton.sheet.name})
            marks_rows.append([p.target.code, key, m, sysm, comp, p.marks_source.get(key, ""),
                               ", ".join(f"{v:g}" for v in others)])
    _table(wb.create_sheet("Detail - marks"),
           ["Code", "Section", "Marks", "System", "Compliance", "Taken from", "Other close matches used"],
           marks_rows, {"Code": 18, "Taken from": 20, "Other close matches used": 26})
    wb["Detail - marks"].append([])
    wb["Detail - marks"].append(["Marks are the client's decision. Change them in the Decisions tab (M- rows)."])

    sug = []
    for p in plans:
        for s in p.suggestions:
            sug.append([p.target.code, s.section, s.row.criteria, s.row.marks, s.row.answer_type,
                        s.row.options or "", s.source, s.reason])
    _table(wb.create_sheet("Detail - suggestions"),
           ["Code", "Section", "Question", "Marks there", "Type", "Options", "Source", "Why suggested"],
           sug, {"Question": 60, "Why suggested": 50, "Code": 18, "Source": 20})

    _table(wb.create_sheet("Detail - findings"), ["Code", "Row", "Rule", "Class", "Severity", "Problem"],
           [[p.target.code, f.excel_row, f.rule, f.kind, f.severity, f.message]
            for p in plans for f in p.findings],
           {"Code": 18, "Rule": 22, "Problem": 70})
    _benchmark_tabs(wb, plans)
    wb.save(path)
    return path
