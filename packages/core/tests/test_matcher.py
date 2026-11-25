"""The matcher (spec 22 D3): the closest usable past sheets, approved before generated, a job's own round
left out, and one line on why. Synthetic clients only."""

from tendersure.brain.matcher import Matcher, Want
from tendersure.flows import load_corpus


def _sheets(corpus):
    sheets = load_corpus(str(corpus))
    for s in sheets:
        s.grade, s.standing, s.country = "clean", "approved", "ET"
    return sheets


def test_the_closest_sheet_comes_with_one_line_on_why(corpus):
    best = Matcher(_sheets(corpus)).best(Want("Supply of Office Stationery", None, "AAA"))
    assert best.sheet.code == "AAA-ET-2026-001"
    assert best.why.startswith("AAA-ET-2026-001 (AAA, approved, ET): wording ") and "same client" in best.why
    assert "\n" not in best.why


def test_unusable_sheets_and_the_jobs_own_round_are_never_offered(corpus):
    sheets = _sheets(corpus)
    by = {s.code: s for s in sheets}
    by["AAA-ET-2026-001"].grade = "quarantined"
    names = [c.sheet.code for c in Matcher(sheets).candidates(Want("Supply of Office Stationery"), 10)]
    assert "AAA-ET-2026-001" not in names
    for s in sheets:
        s.round = "2026"
    left = Matcher(sheets, leave_out=[("aaa", "2026")]).candidates(Want("Supply of Office Stationery"), 10)
    assert {c.sheet.client for c in left} == {"BBB"}
    assert {c.sheet.client for c in Matcher(sheets, leave_out=[("AAA", None)]).candidates(Want("x"), 10)} == {"BBB"}


def test_the_teams_approved_work_wins_over_our_generated_copy(corpus):
    sheets = _sheets(corpus)
    twin = next(s for s in sheets if s.code == "AAA-ET-2026-002")
    import copy
    ours = copy.deepcopy(twin)
    ours.name, ours.standing = "AAA-ET-2026-002 [ours]", "generated"
    twin.standing = "past"
    got = Matcher(sheets + [ours]).candidates(Want(twin.description), 2)
    assert [c.sheet.name for c in got] == ["AAA-ET-2026-002", "AAA-ET-2026-002 [ours]"]
