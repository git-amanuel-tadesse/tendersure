"""Comments stored as content, from the browser (spec 22 D2)."""

W = {"X-TenderSure": "1"}


def test_comments_are_added_listed_changed_and_removed(client, home):
    r = client.post("/api/comments", json={"text": "Marks appear in two columns"}, headers=W)
    assert r.status_code == 201 and r.json["client"] is None and r.json["kind"] == "pattern" and r.json["on"]
    every = r.json["id"]
    r = client.post("/api/comments", json={"text": "Drop the second shareholder", "said_by": "AAA", "client": "aaa",
                                           "kind": "specific", "job": "aaa-2026",
                                           "pin": {"sheet": "AAA-ET-2026-001", "question": "Shareholder 2"}},
                    headers=W)
    assert r.status_code == 201 and r.json["client"] == "AAA" and r.json["pin"]["sheet"] == "AAA-ET-2026-001"
    mine = r.json["id"]
    client.post("/api/comments", json={"text": "For BBB only", "client": "BBB"}, headers=W)
    got = client.get("/api/comments", query_string={"client": "AAA", "job": "aaa-2026"}).json["comments"]
    assert [c["id"] for c in got] == [every, mine]
    assert len(client.get("/api/comments").json["comments"]) == 3
    r = client.patch(f"/api/comments/{mine}", json={"on": False}, headers=W)
    assert r.status_code == 200 and r.json["on"] is False and r.json["text"] == "Drop the second shareholder"
    assert [c["id"] for c in client.get("/api/comments", query_string={"client": "AAA", "job": "aaa-2026"})
            .json["comments"]] == [every]
    assert client.delete(f"/api/comments/{every}", headers=W).status_code == 204
    assert client.patch(f"/api/comments/{every}", json={"on": True}, headers=W).status_code == 404


def test_wrong_comments_say_why(client, home):
    assert client.post("/api/comments", json={"text": " "}, headers=W).status_code == 422
    r = client.post("/api/comments", json={"text": "here only", "kind": "specific"}, headers=W)
    assert r.status_code == 422 and "one job" in r.json["detail"]
    assert client.post("/api/comments", json={"text": "x", "kind": "rule"}, headers=W).status_code == 422
    assert client.post("/api/comments", json={"text": "x"}).status_code == 403            # no header
