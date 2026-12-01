"""The draft's machinery (spec 22 D), through the agent's tools: the copy, and each edit applied in full
across the job, reported where it landed, every change carrying the message it answers and why; marks
kept at 100. No model: the tools are called as the agent would. Synthetic clients only (AAA and BBB's
sheets, a new client CCC)."""

from tendersure.brain.agent import Tools
from tendersure.brain.build import Category, Job, draft, name_the_client, settle_marks
from tendersure.brain.comments import Comment
from tendersure.flows import load_corpus
from tendersure.parser import section_key


def _sheets(corpus):
    sheets = load_corpus(str(corpus))
    for s in sheets:
        s.grade, s.standing, s.country = "clean", "approved", "ET"
    return sheets


JOB = Job("CCC", "CCC-ET-2027-", [
    Category(1, "Supply of Office Stationery and Toners", "GENERAL"),
    Category(2, "Provision of Security and Guarding Services", "GENERAL"),
    Category(3, "Provision of Catering Services", "HOSPITALITY", [], True),
], round="2027")
SUPPLIER = "Is your company a current supplier of CCC?"


def _tools(corpus, job=JOB):
    sheets = _sheets(corpus)
    plans, sources, matcher = draft(job, sheets)
    name_the_client(plans, job)
    return Tools(job, plans, sources, sheets, matcher, Comment("the team's message", id="m1"), [])


def _texts(plan, section=None):
    return [q.row.criteria for q in plan.questions if not section or section_key(q.row.section) == section]


def test_every_category_is_copied_from_its_closest_sheet_with_a_reason(corpus):
    t = _tools(corpus)
    assert [p.target.code for p in t.plans] == ["CCC-ET-2027-001", "CCC-ET-2027-002", "CCC-ET-2027-003"]
    assert [p.skeleton.sheet.code for p in t.plans] == ["AAA-ET-2026-001", "AAA-ET-2026-003", "BBB-ET-001"]
    assert t.sources["CCC-ET-2027-003"].startswith("BBB-ET-001 (BBB, approved, ET): wording ")
    assert all("AAA" not in x and "BBB" not in x for p in t.plans for x in _texts(p))   # this client's name
    assert SUPPLIER in _texts(t.plans[0]) and all(abs(p.total() - 100) < 1e-9 for p in t.plans)
    over = t.tool_overview().splitlines()
    assert over[0].startswith("1 | Supply of Office Stationery and Toners | GENERAL | from AAA-ET-2026-001")
    assert over[2].endswith("individual consultants may apply")


def test_each_edit_reaches_every_sheet_it_names_and_says_where(corpus):
    t = _tools(corpus)
    assert t.tool_edit("remove", "all", [SUPPLIER], why="not asked") == "3 changes (removed 3) in 3 sheets: 1-3"
    assert t.tool_edit("reword", "all", ["Attach evidence e.g. PO or award letter"],
                       text="Attach a procurement order or award letter").startswith("3 changes (reworded 3)")
    out = t.tool_edit("add", "all", section="registration", fields={
        "criteria": "Please attach VAT Certificate", "answer_type": 5, "marks": 0, "compliance_attach": True,
        "archive_short_name": "VAT Certificate"}, **{"except": [3]})
    assert out == "2 changes (added 2) in 2 sheets: 1-2"
    assert t.tool_edit("set", "all", ["Years in business"], fields={"marks": 30, "option_scores": "0,30"}) \
        .startswith("3 changes (set 3)")
    assert t.tool_edit("move", "all", ["Insert TIN number"], section="company").startswith("3 changes (moved 3)")
    assert t.tool_edit("fix", "all", fix="acronyms") == "9 changes (fixed 9) in 3 sheets: 1-3"   # every short name lacking one
    settle_marks(t.plans, t.changes)
    for p in t.plans:
        rows = {q.row.criteria: q.row for q in p.questions}
        assert SUPPLIER not in rows and "Attach a procurement order or award letter" in rows
        assert rows["Years in business"].marks == 30 and rows["Years in business"].option_scores == "0,30"
        assert section_key(rows["Insert TIN number"].section) == "company"
        assert abs(p.total() - 100) < 1e-9 and "experience" in p.fixed_sections
        assert all(not r.archive_short_name or r.acronym for r in rows.values())
    assert [p.target.code for p in t.plans if "Please attach VAT Certificate" in _texts(p)] == \
        ["CCC-ET-2027-001", "CCC-ET-2027-002"]
    assert {c.because for c in t.changes} == {"m1", "body"} and \
        {c.why for c in t.changes if c.what == "removed"} == {"not asked"}


def test_a_limit_keeps_the_questions_named_first(corpus):
    t = _tools(corpus)
    t.tool_edit("limit", "all", ["Do you offer extended warranty on goods sold Yes/No"], section="technical", n=1)
    assert _texts(t.plans[0], "technical") == ["Do you offer extended warranty on goods sold Yes/No"]   # named
    assert _texts(t.plans[1], "technical") == ["Do you hold a valid service licence? Yes/No"]           # the first
    assert len(_texts(t.plans[2], "technical")) == 1


def test_a_sheet_or_one_section_is_copied_from_another_source(corpus):
    t = _tools(corpus)
    assert t.tool_copy([1], clients=["BBB"], section="technical").startswith("1 changes (source 1)")
    rows = [q.row for q in t.plans[0].questions if section_key(q.row.section) == "technical"]
    assert [r.criteria for r in rows] == ["Please attach your food safety and hygiene procedures",
                                         "Do you use temperature regulated food containers Yes/No"]
    assert [r.marks for r in rows] == [10, 10] and "technical" in t.plans[0].fixed_sections
    assert t.plans[0].skeleton.sheet.client == "AAA"                    # the rest of the sheet stays
    assert t.tool_copy([2], clients=["BBB"]).startswith("1 changes (source 1)")
    assert t.plans[1].skeleton.sheet.client == "BBB" and t.sources["CCC-ET-2027-002"].startswith("BBB-ET-001")
    assert t.tool_copy([3], clients=["BBB"]).startswith("nothing copied")


def test_what_cannot_be_done_is_said(corpus):
    t = _tools(corpus)
    assert "not in the draft" in t.tool_edit("remove", "all", ["A question nobody has"])
    assert "a limit without a section or a number" in t.tool_edit("limit", "all", section="technical")
    assert t.tool_edit("fix", "all", fix="paint").startswith("error: no fixer")
    assert t.run("fly", {}).startswith("error: no tool")
    assert t.run("edit", {"colour": "red"}).startswith("error: wrong arguments")
    assert t.changes == []


def test_the_looking_tools(corpus):
    t = _tools(corpus)
    assert t.tool_find("current supplier") == \
        f'"{SUPPLIER}" [experience] in all 3 | marks 0 | system 0 | answer_type 4 | mandatory'
    assert t.tool_find("nothing like this anywhere") == "nothing in the draft matches"
    assert t.tool_read(3).splitlines()[0].startswith("CCC-ET-2027-003: Provision of Catering Services (group HOSPITALITY")
    assert "used by AAA approved (3 sheets), BBB approved (1 sheets)" in t.tool_past("years in business")
    assert t.tool_sources(1, clients=["BBB"]).startswith("BBB-ET-001: BBB-ET-001 (BBB, approved")
    assert t.tool_check() == "no findings" or "x " in t.tool_check()
