"""The job's conversation with the agent, from the browser (spec 22 D). A scripted model stands in for
the AI; tests never reach a network."""

import json

import openpyxl
import pytest

from tendersure import flows

W = {"X-TenderSure": "1"}


class Script:
    def __init__(self, *answers):
        self.answers = list(answers)

    def complete_json(self, system, prompt, schema, name, client=None):
        return self.answers.pop(0)


@pytest.fixture
def exercise(client, home, corpus, tmp_path, monkeypatch):
    for k in ("GEMINI_API_KEY", "OPENROUTER_API_KEY", "TENDERSURE_PROVIDER", "GEMINI_PAID_TIER"):
        monkeypatch.delenv(k, raising=False)
    p = flows.current()
    flows.ingest(str(corpus), p.bank, p.reports, flows.Source("approved"))
    wb = openpyxl.Workbook()
    wb.active.append(["#", "Category Description"])
    wb.active.append([1, "Supply of Office Stationery and Toners"])
    wb.active.append([2, "Provision of Catering Services"])
    wb.save(tmp_path / "list.xlsx")
    flows.add_list(str(tmp_path / "list.xlsx"), flows.Source("approved", "2027", client="CCC"))
    return client.post("/api/exercises", json={"name": "CCC 2027", "client": "CCC", "prefix": "CCC-ET-2027-"},
                       headers=W).json["id"]


def _wait(client, r):
    assert r.status_code == 202, r.json
    return client.application.config["JOBS"].wait(r.json["id"])


def test_the_draft_is_started_read_answered_undone_and_written(client, exercise, monkeypatch):
    eid = exercise
    assert client.get(f"/api/exercises/{eid}/agent").json["started"] is False
    assert _wait(client, client.post(f"/api/exercises/{eid}/agent/start", json={}, headers=W)).status == "done"
    st = client.get(f"/api/exercises/{eid}/agent").json
    assert st["version"] == 1 and [s["code"] for s in st["sheets"]] == ["CCC-ET-2027-001", "CCC-ET-2027-002"]
    sheet = client.get(f"/api/exercises/{eid}/agent/sheets/CCC-ET-2027-001").json
    assert sheet["total"] == 100 and any(r.get("criteria") == "Years in business" for r in sheet["rows"])
    assert client.get(f"/api/exercises/{eid}/agent/sheets/NOPE").status_code == 404

    # no model configured: the message fails and says why; nothing changes
    job = _wait(client, client.post(f"/api/exercises/{eid}/agent/message", json={"text": "hi"}, headers=W))
    assert job.status == "failed" and "AI is not available" in job.error

    import tendersure.llm as llm
    monkeypatch.setenv("TENDERSURE_PROVIDER", "openrouter")
    monkeypatch.setenv("OPENROUTER_API_KEY", "test")
    monkeypatch.setattr(llm, "make_llm", lambda *a, **k: Script(
        {"tool": "edit", "args": json.dumps({"action": "remove", "categories": "all",
                                             "questions": ["Is your company a current supplier of CCC?"]}),
         "reply": ""},
        {"tool": "", "args": "{}", "reply": "Removed it from both sheets."}))
    job = _wait(client, client.post(f"/api/exercises/{eid}/agent/message",
                                    json={"text": "Drop the current-supplier question", "author": "sara"}, headers=W))
    assert job.status == "done", job.error
    assert job.result["reply"] == "Removed it from both sheets." and job.result["version"] == 2
    st = client.get(f"/api/exercises/{eid}/agent").json
    assert [m["role"] for m in st["messages"]] == ["system", "team", "system", "team", "agent"]
    assert st["messages"][2]["error"] and "send the message again" in st["messages"][2]["text"].lower()
    assert st["messages"][4]["changes"][0]["what"] == "removed" and st["messages"][3]["author"] == "sara"

    r = client.post(f"/api/exercises/{eid}/agent/undo", headers=W)
    assert r.status_code == 200 and r.json["version"] == 1
    assert client.post(f"/api/exercises/{eid}/agent/undo", headers=W).status_code == 422     # nothing left to undo

    job = _wait(client, client.post(f"/api/exercises/{eid}/agent/export", headers=W))
    assert job.status == "done" and job.result["workbook"].startswith("builds/CCC_") and job.result["version"] == 1
    files = [f["path"] for f in client.get(f"/api/exercises/{eid}").json["files"]]
    assert job.result["workbook"] in files


def test_wrong_requests_are_refused(client, exercise):
    assert client.post(f"/api/exercises/{exercise}/agent/message", json={"text": "  "}, headers=W).status_code == 400
    assert client.get("/api/exercises/nope/agent").status_code == 404
    assert client.post(f"/api/exercises/{exercise}/agent/start", json={}).status_code == 403          # no header


def test_the_draft_starts_from_the_meeting_draft_with_its_prompt(client, exercise):
    import io
    import os
    from tendersure.testing import GENERIC, TAIL, tech, write_sheet
    eid = exercise
    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    for tab in ("CCC General", "CCC Catering"):
        write_sheet(wb.create_sheet(tab), "X", "x", GENERIC + tech("goods") + TAIL, "CCC")
    data = io.BytesIO()
    wb.save(data)
    r = client.post(f"/api/exercises/{eid}/files", data={"file": (io.BytesIO(data.getvalue()), "meeting draft.xlsx")},
                    content_type="multipart/form-data", headers=W)
    rel = r.json["path"]
    p = client.post(f"/api/exercises/{eid}/agent/draft-tabs", json={"draft": rel}, headers=W)
    assert p.status_code == 200 and p.json["tabs"] == ["CCC General", "CCC Catering"]
    assert {g["group"] for g in p.json["groups"]} == {""}                       # the test list has no groups
    assert client.post(f"/api/exercises/{eid}/agent/draft-tabs", json={"draft": "uploads/none.xlsx"},
                       headers=W).status_code == 404
    job = _wait(client, client.post(f"/api/exercises/{eid}/agent/start", headers=W, json={
        "draft": rel, "tabs": {"": "CCC Catering"}, "message": "Keep it short", "author": "sara"}))
    assert job.status == "done", job.error                                      # no AI here: the draft still starts
    st = client.get(f"/api/exercises/{eid}/agent").json
    assert st["draft"] == rel and st["sheets"][0]["source"].startswith("CCC Catering (the meeting draft)")
    assert [m["role"] for m in st["messages"]] == ["system", "team", "system"]
    assert st["messages"][1]["text"] == "Keep it short" and st["messages"][2]["error"]
