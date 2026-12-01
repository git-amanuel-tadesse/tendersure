"""The agent (spec 22 D): a conversation about one job's draft. A scripted model stands in for the AI, so
these run without a network; it answers step by step as a model would (a tool and its arguments, then a
reply). Synthetic clients only: AAA's and BBB's past sheets, a new client CCC."""

import json

import openpyxl
import pytest

from tendersure import flows
from tendersure.brain.comments import Comment, CommentStore
from tendersure.store import Source


class Script:
    """Answers in order; keeps every prompt it was sent."""

    def __init__(self, *answers):
        self.answers, self.prompts = list(answers), []

    def complete_json(self, system, prompt, schema, name, client=None):
        self.prompts.append(prompt)
        a = self.answers.pop(0)
        if isinstance(a, Exception):
            raise a
        return a


def step(tool, **args):
    return {"tool": tool, "args": json.dumps(args), "reply": ""}


def reply(text):
    return {"tool": "", "args": "{}", "reply": text}


@pytest.fixture
def job(corpus, tmp_path):
    bank = str(tmp_path / "bank.sqlite")
    flows.ingest(str(corpus), bank, str(tmp_path / "reports"), Source("approved"))
    wb = openpyxl.Workbook()
    wb.active.append(["#", "Category Description"])
    wb.active.append(["GENERAL", None])
    wb.active.append([1, "Supply of Office Stationery and Toners"])
    wb.active.append([2, "Provision of Security and Guarding Services"])
    wb.active.append(["HOSPITALITY", None])
    wb.active.append([3, "Provision of Catering Services"])
    wb.save(tmp_path / "list.xlsx")
    flows.add_list(str(tmp_path / "list.xlsx"), Source("approved", "2027", client="CCC"), bank=bank)
    folder = str(tmp_path / "exercise")
    flows.agent_start(folder, "CCC", "CCC-ET-2027-", "ccc-2027", round="2027", bank=bank)
    return folder, bank


def _questions(folder, bank, code):
    return [r["criteria"] for r in flows.agent_sheet(folder, code, bank)["rows"] if r["kind"] == "question"]


def test_the_draft_starts_as_a_copy_of_the_closest_past_sheets(job):
    folder, bank = job
    st = flows.agent_state(folder, bank)
    assert st["started"] and st["version"] == 1 and [s["code"] for s in st["sheets"]] == \
        ["CCC-ET-2027-001", "CCC-ET-2027-002", "CCC-ET-2027-003"]
    assert st["sheets"][2]["source"].startswith("BBB-ET-001 (BBB, approved")
    assert all(s["total"] == 100 for s in st["sheets"])
    assert st["messages"][0]["role"] == "system" and "3 sheets" in st["messages"][0]["text"]
    assert "Is your company a current supplier of CCC?" in _questions(folder, bank, "CCC-ET-2027-001")


def test_a_message_is_worked_through_with_the_tools_and_answered(job):
    folder, bank = job
    model = Script(
        step("find", text="current supplier"),
        step("edit", action="remove", categories="all", questions=["Is your company a current supplier of CCC?"],
             why="the team does not ask it"),
        step("find", text="years business"),
        step("edit", action="set", categories="all", questions=["Years in business"],
             fields={"marks": 30, "option_scores": "0,30"}, why="the team gives experience more weight"),
        reply("Removed the current-supplier question from all 3 sheets; Years in business is now worth 30."))
    out = flows.agent_message(folder, "Drop the current-supplier question and give years in business 30 marks",
                              author="sara", bank=bank, llm=model)
    assert out["version"] == 2 and out["sheets"] == 3 and out["reply"].startswith("Removed")
    assert '"Is your company a current supplier of CCC?" [experience] in all 3' in model.prompts[1]   # find's answer
    for code in ("CCC-ET-2027-001", "CCC-ET-2027-002", "CCC-ET-2027-003"):
        sheet = flows.agent_sheet(folder, code, bank)
        assert "Is your company a current supplier of CCC?" not in [r.get("criteria") for r in sheet["rows"]]
        years = next(r for r in sheet["rows"] if r.get("criteria") == "Years in business")
        assert years["marks"] == 30 and years["changed"] and sheet["total"] == 100
    msgs = flows.agent_state(folder, bank)["messages"]
    assert [m["role"] for m in msgs] == ["system", "team", "agent"]
    assert msgs[1]["author"] == "sara" and len(msgs[2]["steps"]) == 4
    assert {c["why"] for c in msgs[2]["changes"] if c["what"] == "removed"} == {"the team does not ask it"}
    kept = [c for c in CommentStore(bank).all() if c.job == "ccc-2027"]
    assert [(c.text[:4], c.said_by, c.client, c.kind) for c in kept] == [("Drop", "sara", "CCC", "specific")]


def test_undo_steps_back_one_version(job):
    folder, bank = job
    flows.agent_message(folder, "Drop the current-supplier question", bank=bank, llm=Script(
        step("edit", action="remove", categories=[1], questions=["Is your company a current supplier of CCC?"]),
        reply("Removed it from category 1.")))
    assert "Is your company a current supplier of CCC?" not in _questions(folder, bank, "CCC-ET-2027-001")
    st = flows.agent_undo(folder, bank)
    assert st["version"] == 1 and st["messages"][-1]["text"] == "Undone: back to version 1."
    assert "Is your company a current supplier of CCC?" in _questions(folder, bank, "CCC-ET-2027-001")
    with pytest.raises(flows.FlowError, match="nothing to undo"):
        flows.agent_undo(folder, bank)
    out = flows.agent_message(folder, "Only category 2 then", bank=bank, llm=Script(
        step("edit", action="remove", categories=[2], questions=["Is your company a current supplier of CCC?"]),
        reply("Removed it from category 2.")))
    assert out["version"] == 3
    assert "Is your company a current supplier of CCC?" in _questions(folder, bank, "CCC-ET-2027-001")
    model = Script(reply("ok"))
    flows.agent_message(folder, "Thanks", bank=bank, llm=model)
    assert "Undone: back to version 1." in model.prompts[0] and "Only category 2 then" in model.prompts[0]


def test_a_mistake_in_a_step_goes_back_to_the_model(job):
    folder, bank = job
    model = Script(step("fly"), {"tool": "find", "args": "not json", "reply": ""},
                   step("edit", action="remove", questions=["A question nobody has"]),
                   reply("I could not find that question; which one do you mean?"))
    out = flows.agent_message(folder, "Remove the odd one", bank=bank, llm=model)
    assert out["version"] == 1 and out["changes"] == 0                    # nothing changed: no new version
    assert "error: no tool 'fly'" in model.prompts[1]
    assert "not JSON" in model.prompts[2]
    assert "not in the draft" in model.prompts[3]


def test_a_model_that_fails_leaves_the_draft_as_it_was(job):
    folder, bank = job
    with pytest.raises(RuntimeError):
        flows.agent_message(folder, "Anything", bank=bank, llm=Script(RuntimeError("out of credit")))
    st = flows.agent_state(folder, bank)
    assert st["version"] == 1 and st["messages"][-1]["error"] and "out of credit" in st["messages"][-1]["text"]


def test_looking_tools_and_copying_a_section(job):
    folder, bank = job
    model = Script(
        step("overview"), step("read", category=1), step("past", text="food safety"),
        step("sources", category=1, clients=["BBB"]),
        step("copy", categories=[1], clients=["BBB"], section="technical", why="the team wants BBB's technical"),
        step("check"), reply("Category 1's technical section now comes from BBB's catering sheet."))
    out = flows.agent_message(folder, "Use BBB's technical questions for stationery", bank=bank, llm=model)
    assert out["version"] == 2
    results = flows.agent_state(folder, bank)["messages"][-1]["steps"]
    assert results[0]["result"].startswith("1 | Supply of Office Stationery and Toners | GENERAL | from AAA-ET-2026-001")
    assert results[1]["result"].startswith("CCC-ET-2027-001: Supply of Office Stationery and Toners")
    assert "used by BBB approved (1 sheets)" in results[2]["result"]
    assert results[3]["result"].startswith("BBB-ET-001: BBB-ET-001 (BBB, approved")
    assert "source 1" in results[4]["result"]
    tech = [r["criteria"] for r in flows.agent_sheet(folder, "CCC-ET-2027-001", bank)["rows"]
            if r.get("section_key") == "technical"]
    assert tech == ["Please attach your food safety and hygiene procedures",
                    "Do you use temperature regulated food containers Yes/No"]


def test_the_current_version_is_written_and_checked(job, tmp_path):
    folder, bank = job
    out = flows.agent_export(folder, str(tmp_path / "CCC.xlsx"), bank)
    assert out["version"] == 1 and out["errors"] >= 0
    assert openpyxl.load_workbook(out["workbook"]).sheetnames == ["CCC-ET-2027-001", "CCC-ET-2027-002",
                                                                  "CCC-ET-2027-003"]


def test_a_message_needs_a_started_draft_and_words(tmp_path):
    with pytest.raises(flows.FlowError, match="start the draft"):
        flows.agent_message(str(tmp_path), "hello", llm=Script())
    assert flows.agent_state(str(tmp_path))["started"] is False


def test_what_was_kept_before_is_offered_not_applied(job):
    folder, bank = job
    store = CommentStore(bank)
    store.add(Comment("Marks appear in two columns", origin="template rules"))
    store.add(Comment("Use PO, not LPO", client="CCC", origin="round 1"))
    store.add(Comment("For DDD only", client="DDD"))
    flows.agent_start(folder, "CCC", "CCC-ET-2027-", "ccc-2027", round="2027", bank=bank)       # start again
    st = flows.agent_state(folder, bank)
    assert st["version"] == 2 and "Kept from earlier work: 1 for every client and 1 for CCC" in st["messages"][-1]["text"]
    model = Script(step("remembered"), reply("Two are kept: the template's marks rule, and PO for CCC. Apply them?"))
    out = flows.agent_message(folder, "What did we keep for this client?", bank=bank, llm=model)
    assert out["changes"] == 0
    seen = flows.agent_state(folder, bank)["messages"][-1]["steps"][0]["result"]
    assert "(every client; template rules) Marks appear in two columns" in seen and "(CCC; round 1) Use PO" in seen
    assert "DDD" not in seen and "What did we keep" not in seen          # another client's; this job's own message


# --- the team's meeting draft, and its prompt -------------------------------------------------------------

def _meeting_draft(folder):
    """A meeting draft as teams write it: one tab per group, no sheet codes."""
    import os
    from tendersure.testing import GENERIC, TAIL, tech, write_sheet
    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    for tab, rows in (("CCC General", GENERIC + tech("goods") + TAIL),
                      ("CCC Hotel", GENERIC + [("Technical Specifications-TECH", "N/A", "Attach your kitchen hygiene "
                                                "certificate", 20, None, 20, "Hygiene", "HYG", 5, None, None, True,
                                                None, None), ("SUB",)] + TAIL)):
        ws = wb.create_sheet(tab)
        write_sheet(ws, "X", "x", rows, "CCC")
        ws.cell(2, 2).value = None                        # a meeting draft carries no code
    os.makedirs(os.path.join(folder, "uploads"), exist_ok=True)
    wb.save(os.path.join(folder, "uploads", "meeting draft.xlsx"))
    return "uploads/meeting draft.xlsx"


def test_the_first_version_is_the_meeting_draft_and_the_prompt_is_worked_at_once(job):
    folder, bank = job
    rel = _meeting_draft(folder)
    proposal = flows.agent_draft_tabs(folder, "CCC", rel, round="2027", bank=bank)
    assert proposal["tabs"] == ["CCC General", "CCC Hotel"]
    by = {g["group"]: g for g in proposal["groups"]}
    assert by["GENERAL"]["tab"] == "CCC General" and by["GENERAL"]["sure"] and "name matches" in by["GENERAL"]["why"]
    assert by["HOSPITALITY"]["categories"] == [3]
    model = Script(step("find", text="kitchen"),
                   step("edit", action="set", categories=[3], questions=["Attach your kitchen hygiene certificate"],
                        fields={"mandatory": True}, why="the team wants it required"),
                   reply("Made the kitchen hygiene certificate mandatory on category 3."))
    st = flows.agent_start(folder, "CCC", "CCC-ET-2027-", "ccc-2027", round="2027", bank=bank, draft=rel,
                           tabs={"HOSPITALITY": "CCC Hotel"}, message="Make the hygiene certificate required",
                           author="sara", llm=model)
    assert st["draft"] == rel and st["version"] == 3                     # 1: the bank copy (fixture), 2: the draft
    assert any(m["text"].startswith("Draft started from the meeting draft meeting draft.xlsx: 3 sheets "
                                    "(CCC General for 2; CCC Hotel for 1).") for m in st["messages"])
    assert [m["role"] for m in st["messages"]][-2:] == ["team", "agent"]
    assert st["sheets"][2]["source"] == "CCC Hotel (the meeting draft): the tab for HOSPITALITY"
    hotel = flows.agent_sheet(folder, "CCC-ET-2027-003", bank)["rows"]
    assert next(r for r in hotel if r.get("criteria") == "Attach your kitchen hygiene certificate")["mandatory"]
    assert "Is your company a current supplier of CCC?" in _questions(folder, bank, "CCC-ET-2027-001")
    # the draft's tabs are tools of the conversation: a category switches tab on request
    out = flows.agent_message(folder, "Category 2 uses the hotel tab", bank=bank, llm=Script(
        step("copy", categories=[2], draft_tab="CCC Hotel", why="the team says so"), reply("Done.")))
    assert out["version"] == 4
    assert "Attach your kitchen hygiene certificate" in _questions(folder, bank, "CCC-ET-2027-002")
    bad = flows.agent_message(folder, "Use the ICT tab for 1", bank=bank, llm=Script(
        step("copy", categories=[1], draft_tab="CCC ICT"), reply("The draft has no ICT tab.")))
    assert bad["version"] == 4
    assert "no tab 'CCC ICT'" in flows.agent_state(folder, bank)["messages"][-1]["steps"][0]["result"]
    # written with the draft's own styling
    import os
    w = flows.agent_export(folder, os.path.join(folder, "out.xlsx"), bank)
    assert openpyxl.load_workbook(w["workbook"]).sheetnames == ["CCC-ET-2027-001", "CCC-ET-2027-002", "CCC-ET-2027-003"]


def test_a_wrong_meeting_draft_says_why(job):
    folder, bank = job
    with pytest.raises(flows.FlowError, match="upload the meeting draft first"):
        flows.agent_draft_tabs(folder, "CCC", "uploads/none.xlsx", round="2027", bank=bank)
    rel = _meeting_draft(folder)
    with pytest.raises(flows.FlowError, match="no tab 'Nope'"):
        flows.agent_start(folder, "CCC", "CCC-ET-2027-", "ccc-2027", round="2027", bank=bank, draft=rel,
                          tabs={"GENERAL": "Nope"})


def test_the_web_is_searched_when_past_work_has_no_answer(job):
    folder, bank = job
    asked = []

    def web(question):
        asked.append(question)
        return "Contractors need a valid grade licence from the construction authority.", \
               [{"title": "Construction authority", "uri": "https://example.org/licences"}]
    from tendersure.brain import agent as ag
    s = ag.Session(folder)
    store_sheets = BankStoreSheets(bank)
    model = Script(step("past", text="grade licence"), step("web", question="Which licence do building contractors need?"),
                   reply("Past work has no such question; the web says a grade licence (Construction authority)."))
    out = ag.turn(s, store_sheets, model, "What licence should contractors show?", web=web)
    assert asked == ["Which licence do building contractors need?"] and out["changes"] == 0
    seen = s.messages()[-1]["steps"][1]["result"]
    assert seen.startswith("Contractors need a valid grade licence") and "https://example.org/licences" in seen
    # a model that cannot search says so instead of guessing
    out = ag.turn(s, store_sheets, Script(step("web", question="x"), reply("No web here.")), "Look it up", web=None)
    assert "not available" in s.messages()[-1]["steps"][0]["result"]


def BankStoreSheets(bank):
    from tendersure.store import BankStore
    return BankStore(bank).load_sheets()


def test_a_category_list_offered_as_the_meeting_draft_is_named_for_what_it_is(job):
    import os
    folder, bank = job
    _meeting_draft(folder)
    wb = openpyxl.Workbook()
    wb.active.append(["#", "Category Description"])
    wb.active.append([1, "Supply of Office Stationery and Toners"])
    wb.save(os.path.join(folder, "uploads", "categories.xlsx"))
    with pytest.raises(flows.FlowError) as e:
        flows.agent_draft_tabs(folder, "CCC", "uploads/categories.xlsx", round="2027", bank=bank)
    assert "categories.xlsx is a category list (1 categories), not criteria" in str(e.value)
    assert "The criteria drafts in this exercise: meeting draft.xlsx" in str(e.value)


def test_a_step_the_model_does_not_answer_in_time_is_asked_once_more(job):
    folder, bank = job

    class Slow(Script):
        timeout = None

        def complete_json(self, system, prompt, schema, name, client=None):
            if not getattr(self, "failed", False):
                self.failed = True
                raise RuntimeError("network: timed out")
            return super().complete_json(system, prompt, schema, name, client)
    model = Slow(reply("Here."))
    out = flows.agent_message(folder, "Anything?", bank=bank, llm=model)
    assert out["reply"] == "Here." and model.timeout == 120          # a conversation step waits 2 minutes at most
