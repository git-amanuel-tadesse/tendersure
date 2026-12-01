"""Step 1 from the browser (spec 22 D): the client's draft read on the page, the list conversation started
from it, a message worked (a scripted model stands in), undo, approval into the bank."""

import io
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
def exercise(client, home, monkeypatch):
    for k in ("GEMINI_API_KEY", "OPENROUTER_API_KEY", "TENDERSURE_PROVIDER", "GEMINI_PAID_TIER"):
        monkeypatch.delenv(k, raising=False)
    eid = client.post("/api/exercises", json={"name": "CCC 2027", "client": "CCC", "prefix": "CCC-ET-2027-"},
                      headers=W).json["id"]
    wb = openpyxl.Workbook()
    for row in (["#", "Category Description"], ["GENERAL", None], [1, "supply of stationery"], [2, "Supply of Furniture"]):
        wb.active.append(row)
    data = io.BytesIO()
    wb.save(data)
    rel = client.post(f"/api/exercises/{eid}/files", data={"file": (io.BytesIO(data.getvalue()), "draft.xlsx")},
                      content_type="multipart/form-data", headers=W).json["path"]
    return eid, rel


def _wait(client, r):
    assert r.status_code == 202, r.json
    return client.application.config["JOBS"].wait(r.json["id"])


def test_the_list_is_started_answered_undone_and_approved(client, exercise, monkeypatch):
    eid, rel = exercise
    assert client.post(f"/api/exercises/{eid}/list/start", json={}, headers=W).status_code == 400   # not read yet
    client.post(f"/api/exercises/{eid}/refine/draft", json={"file": rel}, headers=W)
    client.put(f"/api/exercises/{eid}/brief", json={"text": "Local suppliers only"}, headers=W)
    job = _wait(client, client.post(f"/api/exercises/{eid}/list/start", json={"message": "Tidy it"}, headers=W))
    assert job.status == "done", job.error                              # no AI here: the list still starts
    st = client.get(f"/api/exercises/{eid}/list").json
    assert st["started"] and [i["description"] for i in st["items"]] == ["supply of stationery", "Supply of Furniture"]
    assert [m["role"] for m in st["messages"]] == ["system", "team", "system"] and st["messages"][2]["error"]

    import tendersure.llm as llm
    seen = []

    class Seeing(Script):
        def complete_json(self, system, prompt, schema, name, client=None):
            seen.append(prompt)
            return super().complete_json(system, prompt, schema, name, client)
    monkeypatch.setenv("TENDERSURE_PROVIDER", "openrouter")
    monkeypatch.setenv("OPENROUTER_API_KEY", "test")
    monkeypatch.setattr(llm, "make_llm", lambda *a, **k: Seeing(
        {"tool": "edit", "args": json.dumps({"action": "title_case", "categories": "all"}), "reply": ""},
        {"tool": "", "args": "{}", "reply": "Capitalised both."}))
    job = _wait(client, client.post(f"/api/exercises/{eid}/list/message", json={"text": "Capitalise", "author": "sara"},
                                    headers=W))
    assert job.status == "done", job.error and job.result["version"] == 2
    assert "THE CLIENT'S BRIEF (read it first):\nLocal suppliers only" in seen[0]
    st = client.get(f"/api/exercises/{eid}/list").json
    assert st["items"][0]["description"] == "Supply of Stationery" and st["items"][0]["changed"]

    v2 = client.get(f"/api/exercises/{eid}/list/versions/2").json
    assert v2["items"][0]["description"] == "Supply of Stationery" and v2["items"][0]["changed"]
    assert client.get(f"/api/exercises/{eid}/list/versions/1").json["items"][0]["description"] == "supply of stationery"
    assert client.get(f"/api/exercises/{eid}/list/versions/7").status_code == 404
    assert client.post(f"/api/exercises/{eid}/list/undo", headers=W).json["version"] == 1
    r = client.post(f"/api/exercises/{eid}/list/approve", json={"round": "2027"}, headers=W)
    assert r.status_code == 200 and r.json["categories"] == 2 and r.json["workbook"].startswith("builds/CCC_categories_")
    st = client.get(f"/api/exercises/{eid}/list").json
    assert st["approved"]["version"] == 1 and st["approved"]["round"] == "2027"
    assert st["approved"]["file"] == r.json["workbook"]
    lists = [l for c in client.get("/api/bank/contents").json["clients"] if c["code"] == "CCC" for l in c["lists"]]
    assert [(l["standing"], l["round"]) for l in lists] == [("approved", "2027")]
    assert client.post(f"/api/exercises/{eid}/list/approve", json={"round": " "}, headers=W).status_code == 422
