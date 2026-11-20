"""Checking an uploaded workbook from the browser (spec 22 C): a job whose report lands in the exercise's
files; the workbook itself is never changed."""

import hashlib
import io
import os

W = {"X-TenderSure": "1"}


def _exercise(client):
    return client.post("/api/exercises", json={"name": "Check 2026", "client": "AAA", "prefix": "AAA-ET-2026-"},
                       headers=W).json["id"]


def _upload(client, eid, name, data):
    r = client.post(f"/api/exercises/{eid}/files", data={"file": (io.BytesIO(data), name)},
                    content_type="multipart/form-data", headers=W)
    assert r.status_code == 201, r.json
    return r.json["path"]


def test_a_workbook_is_checked_as_a_job_and_its_report_is_in_the_files(client, corpus):
    eid = _exercise(client)
    data = open(os.path.join(corpus, "AAA.xlsx"), "rb").read()
    f = _upload(client, eid, "AAA edited.xlsx", data)
    r = client.post(f"/api/exercises/{eid}/check", json={"file": f}, headers=W)
    assert r.status_code == 202, r.json
    job = client.application.config["JOBS"].wait(r.json["id"])
    assert job.status == "done", job.error
    res = job.result
    assert res["errors"] > 0 and res["report"] == "checks/AAA edited_check.xlsx" and res["error_rules"]
    files = [x["path"] for x in client.get(f"/api/exercises/{eid}").json["files"]]
    assert "checks/AAA edited_check.xlsx" in files
    folder = client.application.config["WORKSPACES"].folder(eid)
    assert hashlib.sha1(open(os.path.join(folder, f), "rb").read()).digest() == hashlib.sha1(data).digest()


def test_wrong_requests_say_what_to_do(client):
    eid = _exercise(client)
    assert client.post(f"/api/exercises/{eid}/check", json={"file": "uploads/none.xlsx"}, headers=W).status_code == 404
    f = _upload(client, eid, "list.csv", b"a,b\n1,2\n")
    r = client.post(f"/api/exercises/{eid}/check", json={"file": f}, headers=W)
    assert r.status_code == 400 and ".xlsx" in r.json["detail"]
    assert client.post("/api/exercises/nope/check", json={"file": f}, headers=W).status_code == 404
    assert client.post(f"/api/exercises/{eid}/check", json={"file": f}).status_code == 403       # no header
