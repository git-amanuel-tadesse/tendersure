"""The body (spec 22 A): a source sheet copied into a plan, the marks maths on it, adding and dropping rows,
writing the workbook, and checking it. Synthetic workbooks only; no client data."""

import copy

import openpyxl
import pytest

from tendersure.check import check_workbook
from tendersure.flows import load_corpus
from tendersure.parser import Row, parse_sheet, section_key
from tendersure.plan import (ADAPTED, REUSED, MarksError, Target, check_total, drop_row, from_sheet, insert_rows,
                             rebalance_to_100, share_marks)
from tendersure.similarity import Match
from tendersure.validate import validate_sheet
from tendersure.writer import Writer


@pytest.fixture
def source(corpus):
    sheets = load_corpus(str(corpus))
    return next(s for s in sheets if s.code == "AAA-ET-2026-001")


def _plan(source):
    return from_sheet(Match(source, 1.0, 1.0), Target("AAA-ET-2026-001", source.description, "AAA"))


def test_a_plan_copies_its_source_unchanged(source):
    plan = _plan(source)
    assert [p.row.criteria for p in plan.questions] == [r.criteria for r in source.rows]
    assert all(p.origin == REUSED and p.source.startswith(f"{source.name}!r") for p in plan.questions)
    assert plan.total() == sum(r.marks or 0 for r in source.rows) == 100
    assert sum(p.kind == "total" for p in plan.rows) == 1
    labels = [p.section_label for p in plan.questions if p.section_label]
    assert labels == list(dict.fromkeys(r.section for r in source.rows))          # one label per section


def test_marks_must_total_100_and_come_back_in_whole_marks_keeping_the_weighting(source):
    plan = _plan(source)
    check_total(plan)
    before = {k: v[0] for k, v in plan.section_marks().items() if v[0]}
    i = next(i for i, p in enumerate(plan.rows) if p.kind == "question" and (p.row.marks or 0) > 0
             and section_key(p.row.section) == "experience")
    drop_row(plan, i, "a test removal")
    with pytest.raises(MarksError):
        check_total(plan)
    note = rebalance_to_100(plan, "a test removal")
    check_total(plan)
    after = {k: v[0] for k, v in plan.section_marks().items() if v[0]}
    assert note and all(float(m).is_integer() for m in after.values())
    big, small = max(before, key=before.get), min(before, key=before.get)
    assert after[big] >= after[small]                                           # the client's weighting is kept
    assert plan.dropped and plan.dropped[0][1] == "a test removal"


def test_share_marks_moves_the_marks_column_and_the_best_option_with_them(source):
    plan = _plan(source)
    scored = [p for p in plan.questions if (p.row.marks or 0) > 0 and p.row.answer_type == 2]
    assert share_marks(scored, 30, "a test split")
    assert sum(p.row.marks for p in scored) == 30
    for p in scored:
        assert max(float(s) for s in p.row.score_list()) == p.row.marks
        assert p.origin == ADAPTED and any("a test split" in n for n in p.notes)


def test_rows_added_to_a_new_section_get_its_own_sub_total_and_no_marks_until_split(source):
    plan = _plan(source)
    subtotals = sum(p.kind == "subtotal" for p in plan.rows)
    new = Row(source_file="", sheet="", excel_row=0, section="Quality", criteria="Attach your quality certificate", marks=5,
              answer_type=5)
    insert_rows(plan, "quality", [new], "newly drafted", "a test", "asked in a test", "Quality Assurance")
    added = next(p for p in plan.questions if p.row.criteria == "Attach your quality certificate")
    assert added.row.marks == 0 and added.weight_hint == 5 and added.needs_reading
    assert sum(p.kind == "subtotal" for p in plan.rows) == subtotals + 1
    assert plan.total() == 100


def test_a_written_plan_reads_back_the_same_and_passes_the_platform_rules(source, tmp_path):
    plan = _plan(source)
    out = Writer().write([plan], str(tmp_path / "out.xlsx"))
    ws = openpyxl.load_workbook(out)[plan.target.code]
    back = parse_sheet(ws, "out.xlsx")
    assert [r.criteria for r in back.rows] == [p.row.criteria for p in plan.questions]
    assert sum(r.marks or 0 for r in back.rows) == 100
    assert not [f for f in validate_sheet(back) if f.severity == "error"]
    found = check_workbook(out, "AAA")
    assert not [f for f in found if f.severity == "error" and f.rule.startswith(("LAYOUT", "SUM", "CODE"))]


def test_the_writer_refuses_a_plan_that_does_not_total_100(source, tmp_path):
    plan = _plan(source)
    p = next(p for p in plan.questions if (p.row.marks or 0) > 0)
    p.row = copy.deepcopy(p.row)
    p.row.marks += 1
    with pytest.raises(MarksError):
        Writer().write([plan], str(tmp_path / "out.xlsx"))
