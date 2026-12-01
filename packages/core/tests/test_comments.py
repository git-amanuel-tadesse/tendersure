"""Comments stored as content (spec 22 D2): their words, who, context, pin, pattern or specific, on or off.
Synthetic clients only."""

import json

import pytest

from tendersure import flows
from tendersure.flows import Comment, Pin


def test_a_comment_keeps_its_words_and_context(tmp_path):
    bank = str(tmp_path / "bank.sqlite")
    c = flows.add_comment(Comment("Remove the conflict of interest question from all the categories",
                                  said_by="AAA", written_by="sara", said_at="2026-10-30", client="aaa",
                                  origin="first round"), bank)
    got = flows.list_comments(bank=bank)[0]
    assert (got.id, got.text, got.said_by, got.written_by, got.client, got.kind, got.on, got.origin) == \
           (c.id, c.text, "AAA", "sara", "AAA", "pattern", True, "first round")


def test_a_build_takes_the_comments_on_for_its_client_and_job(tmp_path):
    bank = str(tmp_path / "bank.sqlite")
    every = flows.add_comment(Comment("Marks appear in two columns", said_by="team"), bank)
    aaa = flows.add_comment(Comment("Use PO, not LPO", client="AAA"), bank)
    flows.add_comment(Comment("Use LPO", client="BBB"), bank)
    mine = flows.add_comment(Comment("Drop the second shareholder block", kind="specific", job="aaa-2026",
                                     client="AAA", pin=Pin("AAA-ET-2026-001", "Shareholder 2")), bank)
    flows.add_comment(Comment("Not this job", kind="specific", job="aaa-2025", client="AAA"), bank)
    off = flows.add_comment(Comment("An old wish", client="AAA", on=False), bank)
    assert [c.id for c in flows.comments_for_job("aaa", "aaa-2026", bank)] == [every.id, aaa.id, mine.id]
    assert flows.comments_for_job("AAA", "aaa-2026", bank)[2].pin == Pin("AAA-ET-2026-001", "Shareholder 2")
    flows.change_comment(off.id, bank, on=True)
    flows.change_comment(aaa.id, bank, on=False)
    assert [c.id for c in flows.comments_for_job("AAA", "aaa-2026", bank)] == [every.id, mine.id, off.id]
    assert [c.id for c in flows.list_comments("bbb", bank)] == [every.id, flows.list_comments(bank=bank)[2].id]


def test_wrong_comments_are_refused(tmp_path):
    bank = str(tmp_path / "bank.sqlite")
    with pytest.raises(flows.FlowError, match="words"):
        flows.add_comment(Comment("   "), bank)
    with pytest.raises(flows.FlowError, match="one job"):
        flows.add_comment(Comment("Only here", kind="specific"), bank)
    with pytest.raises(flows.FlowError, match="pattern or specific"):
        flows.add_comment(Comment("x", kind="rule"), bank)
    with pytest.raises(flows.FlowError, match="no comment"):
        flows.change_comment("nope", bank, on=False)
    c = flows.add_comment(Comment("x"), bank)
    with pytest.raises(flows.FlowError, match="no field"):
        flows.change_comment(c.id, bank, colour="red")
    flows.remove_comment(c.id, bank)
    assert flows.list_comments(bank=bank) == []


def test_a_clients_rounds_are_imported_from_one_line_each(tmp_path):
    bank = str(tmp_path / "bank.sqlite")
    f = tmp_path / "rounds.jsonl"
    f.write_text("\n".join([
        "# AAA's feedback, typed once",
        json.dumps({"text": "Use PO instead of LPO", "said_by": "AAA", "client": "AAA", "origin": "round 1"}),
        json.dumps({"text": "Ref 3 counts 10 marks", "said_by": "AAA", "client": "AAA", "origin": "round 2",
                    "pin": {"sheet": "AAA-ET-2026-002"}}),
    ]))
    assert flows.import_comments(str(f), bank) == 2
    assert [c.origin for c in flows.list_comments("AAA", bank)] == ["round 1", "round 2"]
    f.write_text(json.dumps({"text": "x", "colour": "red"}))
    with pytest.raises(flows.FlowError, match="line 1"):
        flows.import_comments(str(f), bank)


def test_a_build_takes_only_the_comments_about_its_deliverable(tmp_path):
    bank = str(tmp_path / "bank.sqlite")
    both = flows.add_comment(Comment("Use the client's own name", client="AAA"), bank)
    crit = flows.add_comment(Comment("Ref 3 is worth 10 marks", client="AAA", about="criteria"), bank)
    lst = flows.add_comment(Comment("Capitalise every word", client="AAA", about="list"), bank)
    assert [c.id for c in flows.comments_for_job("AAA", None, bank)] == [both.id, crit.id]
    assert [c.id for c in flows.comments_for_job("AAA", None, bank, about="list")] == [both.id, lst.id]
    with pytest.raises(flows.FlowError, match="about"):
        flows.add_comment(Comment("x", about="sheet"), bank)
