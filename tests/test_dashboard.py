import time

import pytest

from agent import sources
from agent.config import load_settings
from agent.pipeline import Agent
from agent.store import Store
from agent.web import create_app

from test_agent import DESC, fake_claude, make_job, project  # noqa: F401 (pytest fixtures)


def wait(app, timeout=30):
    tasks = app.config["TASKS"]
    end = time.time() + timeout
    while tasks.snapshot()["running"]:
        assert time.time() < end, "task did not finish"
        time.sleep(0.05)
    return tasks.snapshot()


@pytest.fixture
def client(project):
    app = create_app(load_settings(project))
    app.testing = True
    return app, app.test_client()


def seed(project, *jobs):
    store = Agent(load_settings(project), log=lambda *a: None).store
    for j in jobs:
        store.add(j)
    return store


def test_store_search_filters_and_migration(tmp_path):
    # An old database without the `starred` column gets it added.
    import sqlite3
    old = sqlite3.connect(tmp_path / "db.sqlite")
    old.execute("CREATE TABLE jobs (key PRIMARY KEY, source, source_id, title, company, location, url, description,"
                " posted_at, company_domain, score, score_reason, status, contact_email, contact_name, resume_path,"
                " note, created_at)")
    old.commit()
    old.close()
    s = Store(tmp_path / "db.sqlite")
    s.add(make_job("1", title="Backend Engineer", company="Acme"))
    s.add(make_job("2", title="Frontend Engineer", company="Beta", desc="React TypeScript " * 20))
    s.update(s.get("t:1"), score=90, status="scored", starred=1)

    assert [j.key for j in s.search(q="backend")[0]] == ["t:1"]
    assert [j.key for j in s.search(q="react")[0]] == ["t:2"]          # matches description
    assert s.search(q="'; DROP TABLE jobs; --")[1] == 0                  # parameterized
    assert [j.key for j in s.search(min_score=80)[0]] == ["t:1"]
    assert [j.key for j in s.search(starred=True)[0]] == ["t:1"]
    assert [j.key for j in s.search(status="new")[0]] == ["t:2"]
    assert s.search(keys=[])[1] == 0
    assert s.search(sort="nonsense; DROP")[1] == 2                       # unknown sort falls back
    st = s.stats()
    assert st["total"] == 2 and st["starred"] == 1 and st["by_status"] == {"new": 1, "scored": 1}


def test_api_list_star_skip(client, project):
    app, c = client
    seed(project, make_job("a/b+c=", title="Backend Engineer"), make_job("2", title="Data Engineer", company="Z"))

    r = c.get("/api/jobs?q=acme").get_json()  # DESC mentions "backend", so match on company
    assert r["total"] == 1 and r["jobs"][0]["key"] == "t:a/b+c="
    key = r["jobs"][0]["key"]

    assert c.post("/api/job/star", json={"key": key, "starred": True}).get_json()["starred"] is True
    assert c.get("/api/jobs?starred=1").get_json()["total"] == 1

    assert c.post("/api/job/skip", json={"key": key}).get_json()["status"] == "skipped"
    assert c.post("/api/job/skip", json={"key": key, "skip": False}).get_json()["status"] == "new"

    assert c.get("/api/job", query_string={"key": key}).get_json()["description"] == DESC
    assert c.get("/api/job?key=missing").status_code == 404
    stats = c.get("/api/stats").get_json()
    assert stats["total"] == 2 and stats["starred"] == 1


def test_api_guards(client):
    app, c = client
    # Form posts (possible cross-site without CORS preflight) are refused.
    assert c.post("/api/score", data="x=1", content_type="application/x-www-form-urlencoded").status_code == 415
    # Requests addressed to a foreign host (DNS rebinding) are refused.
    assert c.get("/api/stats", headers={"Host": "evil.example:5000"}).status_code == 403
    assert c.get("/api/stats", headers={"Host": "127.0.0.1:5000"}).status_code == 200
    assert c.post("/api/search", json={"roles": "", "sources": ["remotive"]}).status_code == 400
    assert c.post("/api/search", json={"roles": "SWE", "sources": ["bogus"]}).status_code == 400
    assert "Content-Security-Policy" in c.get("/").headers


def test_one_task_at_a_time(client, project):
    import threading
    app, c = client
    gate = threading.Event()
    assert app.config["TASKS"].start("slow", load_settings(project), lambda ag: gate.wait(5))
    assert c.post("/api/score", json={}).status_code == 409
    gate.set()
    wait(app)


def test_api_live_search_score_prepare(client, project, fake_claude, monkeypatch):  # noqa: F811
    app, c = client
    seen = {}

    def fake_collect(s, log):
        seen.update(roles=s.roles, locations=s.locations,
                    enabled=sorted(n for n, v in s.sources.items() if v.get("enabled")))
        return [make_job("good1", company="Acme"), make_job("bad", company="Gamma")]

    monkeypatch.setattr(sources, "collect", fake_collect)
    r = c.post("/api/search", json={"roles": "Go Developer, SRE", "locations": "Pune", "sources": ["remotive"]})
    assert r.status_code == 202
    t = wait(app)
    assert t["error"] == "" and t["result"] == {"found": 2, "new": 2}
    assert seen == {"roles": ["Go Developer", "SRE"], "locations": ["Pune"], "enabled": ["remotive"]}
    assert c.get("/api/jobs?last_search=1").get_json()["total"] == 2

    c.post("/api/score", json={})
    assert wait(app)["error"] == ""
    by_key = {j["key"]: j for j in c.get("/api/jobs").get_json()["jobs"]}
    assert by_key["t:good1"]["status"] == "scored" and by_key["t:bad"]["status"] == "skipped"

    # Prepare a job you picked, even one Claude scored low.
    assert c.post("/api/job/prepare", json={"key": "t:bad"}).status_code == 202
    t = wait(app)
    assert t["error"] == "" and t["result"] == {"key": "t:bad", "status": "prepared"}
    job = c.get("/api/job?key=t:bad").get_json()
    assert "job.md" in job["files"] and any(f.endswith(".pdf") for f in job["files"])
    pdf = next(f for f in job["files"] if f.endswith(".pdf"))
    assert c.get("/api/job/file", query_string={"key": "t:bad", "name": pdf}).data[:4] == b"%PDF"
    assert c.get("/api/job/file", query_string={"key": "t:bad", "name": "../../config.yaml"}).status_code == 404
