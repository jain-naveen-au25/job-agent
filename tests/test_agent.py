import json
import os
import stat
import textwrap
from email import message_from_bytes, policy
from pathlib import Path

import pytest
from docx import Document

from agent import contacts, llm, matcher, sources
from agent.config import load_settings
from agent.pipeline import Agent
from agent.sources import adzuna, ats, jsearch, linkedin, remotive
from agent.store import Job, Store

RESUME = """Asha Rao
asha@example.com | +91 90000 00000 | github.com/asha
Software Engineer with 3 years building backend services in Python and Go.
Experience
Software Engineer, Acme Payments, Bangalore, 2022-Present
- Built a Go payment-routing service handling 2M requests/day with p99 under 80ms
- Migrated monolith reports to Python + Kafka pipelines, cutting batch time by 60%
Projects
RateLimiter: Redis-backed distributed rate limiter in Go
Education
B.Tech Computer Science, NIT Trichy, 2018-2022
"""

DESC = "We are hiring a backend Software Engineer. Python, Go, Kafka, AWS. 2-4 years. " * 5


def fake_reply(prompt: str) -> str:
    if "summarise the candidate" in prompt:
        return json.dumps({"name": "Asha Rao", "email": "asha@example.com", "years_experience": 3,
                           "core_skills": ["Python", "Go"], "notable_achievements": ["2M req/day service"]})
    if "screen job postings" in prompt:
        ids = [line.split("id: ")[1] for line in prompt.splitlines() if line.startswith("--- id: ")]
        return "```json\n" + json.dumps([{"id": i, "score": 85 if "good" in i else 40, "reason": "r"} for i in ids]) + "\n```"
    if "tailoring a software engineer" in prompt:
        return json.dumps({
            "name": "Asha Rao", "contact": ["asha@example.com", "+91 90000 00000"],
            "summary": "Backend engineer & Go/Python <specialist>.",
            "skills": [{"category": "Languages", "items": ["Go", "Python"]}],
            "experience": [{"title": "Software Engineer", "company": "Acme Payments", "location": "Bangalore",
                            "dates": "2022-Present", "bullets": ["Built a Go payment-routing service"]}],
            "projects": [{"name": "RateLimiter", "tech": "Go, Redis", "bullets": ["Distributed limiter"]}],
            "education": [{"degree": "B.Tech CS", "school": "NIT Trichy", "dates": "2018-2022", "details": ""}],
            "extras": [], "matched_keywords": ["Go", "Kafka"], "missing_keywords": ["AWS"],
        })
    if "cold email" in prompt:
        return 'Sure:\n{"subject": "Backend SWE role", "body": "Hi,\\nI am applying. Resume attached.\\nAsha"}'
    raise AssertionError("unexpected prompt")


@pytest.fixture
def fake_claude(tmp_path, monkeypatch):
    """A stand-in `claude` executable on PATH, so llm.ask's subprocess path is exercised."""
    bindir = tmp_path / "bin"
    bindir.mkdir()
    script = bindir / "claude"
    script.write_text(textwrap.dedent(f"""\
        #!/usr/bin/env python3
        import json, sys
        sys.path[:0] = [{str(Path(__file__).parent)!r}, {str(Path(__file__).parent.parent)!r}]
        from test_agent import fake_reply
        print(json.dumps({{"type": "result", "is_error": False, "result": fake_reply(sys.stdin.read())}}))
    """))
    script.chmod(script.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setenv("PATH", f"{bindir}{os.pathsep}{os.environ['PATH']}")


@pytest.fixture
def project(tmp_path, monkeypatch):
    root = tmp_path / "proj"
    root.mkdir()
    (root / "resume.txt").write_text(RESUME)
    (root / "config.yaml").write_text("resume: resume.txt\nsearch: {min_score: 70}\nsources: {}\n")
    for k in ("GMAIL_ADDRESS", "GMAIL_APP_PASSWORD", "HUNTER_API_KEY"):
        monkeypatch.delenv(k, raising=False)
    return root


def make_job(sid, title="Software Engineer", desc=DESC, company="Acme"):
    return Job(source="t", source_id=sid, title=title, company=company, location="Bangalore",
               url="https://x/apply", description=desc)


def test_extract_json_variants():
    assert llm.extract_json('```json\n{"a": 1}\n```') == {"a": 1}
    assert llm.extract_json('text before [1, 2] after') == [1, 2]
    with pytest.raises(llm.LLMError):
        llm.extract_json("no json here")


def test_store_dedupes_by_key_and_company_title(tmp_path):
    s = Store(tmp_path / "db.sqlite")
    assert s.add(make_job("1"))
    assert not s.add(make_job("1"))
    assert not s.add(make_job("2"))            # same company + title, other source id
    assert s.add(make_job("3", title="Backend Engineer"))


def test_prefilter(project):
    st = load_settings(project)
    prof = {"years_experience": 3}
    assert matcher.prefilter(make_job("1"), st, prof) is None
    assert matcher.prefilter(make_job("2", title="Principal Engineer"), st, prof) == "too senior for profile"
    assert matcher.prefilter(make_job("3", desc="short"), st, prof) == "no usable description"
    st.exclude_keywords = ["intern"]
    assert matcher.prefilter(make_job("4", company="Fluence International"), st, prof) is None
    assert matcher.prefilter(make_job("5", title="Internal Tools Engineer"), st, prof) is None
    assert matcher.prefilter(make_job("6", title="Backend Intern"), st, prof) == "excluded keyword 'intern'"


def test_contacts():
    assert contacts.from_description("Mail careers@acme.io or noreply@acme.io.") == "careers@acme.io"
    assert contacts.from_description("noreply@acme.io only") == ""
    picked = contacts.pick_hunter_contact([
        {"value": "ceo@a.com", "confidence": 99, "position": "CEO", "department": "executive"},
        {"value": "priya@a.com", "confidence": 90, "position": "Talent Acquisition Lead", "first_name": "Priya"},
        {"value": "low@a.com", "confidence": 40, "position": "Recruiter"},
    ])
    assert picked == ("priya@a.com", "Priya")


def test_score_survives_failed_batch(monkeypatch):
    from agent import llm

    def fake_ask_json(prompt, **kw):
        if "id: t:1" in prompt:
            raise llm.LLMError("timed out")
        return [{"id": "t:6", "score": 70, "reason": "ok"}]

    monkeypatch.setattr(llm, "ask_json", fake_ask_json)
    jobs = [make_job(str(i), title=f"Engineer {i}") for i in range(1, 7)]
    failed = set()
    out = matcher.score(jobs, {}, batch=5, failed=failed, log=lambda *_: None)
    assert failed == {f"t:{i}" for i in range(1, 6)}
    assert out == {"t:6": (70, "ok")}


def test_jsearch_falls_back_on_404(monkeypatch):
    import requests

    calls = []

    def fake_get_json(url, **kw):
        calls.append(url)
        if url.endswith("/search-v2"):
            resp = requests.Response()
            resp.status_code = 404
            raise requests.HTTPError("404", response=resp)
        return {"data": []}

    monkeypatch.setattr(jsearch, "get_json", fake_get_json)
    assert jsearch._get({}, {}) == {"data": []}
    assert [u.rsplit("/", 1)[1] for u in calls] == ["search-v2", "search"]


def test_source_parsers():
    a = adzuna.parse({"results": [{"id": 7, "title": "SWE", "company": {"display_name": "X"},
                                   "location": {"display_name": "Pune"}, "redirect_url": "u",
                                   "description": "<b>Go</b> &amp; Python"}]})
    assert a[0].key == "adzuna:7" and a[0].description == "Go & Python"
    j = jsearch.parse({"data": [{"job_id": "q", "job_title": "SDE", "employer_name": "Y",
                                 "employer_website": "https://www.y.com/about", "job_city": "Pune",
                                 "job_country": "IN", "job_is_remote": True, "job_description": "d"}]})
    assert j[0].company_domain == "y.com" and "(remote)" in j[0].location
    v2 = jsearch.parse({"data": {"jobs": [{"job_id": "w", "job_title": "SDE", "employer_name": "Y"}], "cursor": "c"}})
    assert v2[0].key == "jsearch:w"
    r = remotive.parse({"jobs": [{"id": 1, "title": "SWE", "company_name": "Z", "url": "u", "description": "<p>hi</p>"}]})
    assert r[0].description == "hi"
    g = ats.parse_greenhouse("acme", {"jobs": [{"id": 5, "title": "Software Engineer II", "absolute_url": "u",
                                               "location": {"name": "Remote"}, "content": "&lt;p&gt;Go&lt;/p&gt;"}]})
    assert g[0].description == "Go"
    lv = ats.parse_lever("acme", [{"id": "z", "text": "Backend Engineer", "hostedUrl": "u",
                                   "categories": {"location": "Pune"}, "descriptionPlain": "About",
                                   "lists": [{"text": "You have", "content": "<li>Go</li>"}]}])
    assert "- Go" in lv[0].description
    assert ats._role_match("Senior Software Engineer", ["Software Engineer"])
    assert not ats._role_match("Account Executive", ["Software Engineer"])


def test_linkedin_parsers():
    card = ('<li><div data-entity-urn="urn:li:jobPosting:123"><a class="base-card__full-link" '
            'href="https://in.linkedin.com/jobs/view/swe-123?trk=x"></a><h3 class="base-search-card__title">SWE</h3>'
            '<h4 class="base-search-card__subtitle">Acme</h4><span class="job-search-card__location">Pune</span>'
            '<time datetime="2026-12-01"></time></div></li>')
    c = linkedin.parse_cards(card)[0]
    assert c["id"] == "123" and c["company"] == "Acme" and c["url"].endswith("swe-123") and c["posted"] == "2026-12-01"
    assert linkedin.parse_detail('<div class="show-more-less-html__markup"><p>Go</p></div>') == "Go"


def test_end_to_end(project, fake_claude, monkeypatch):
    jobs = [
        make_job("good1", company="Acme", desc=DESC + " Send resumes to hiring@acme.io"),
        make_job("good2", company="Beta"),
        make_job("bad", company="Gamma"),
        make_job("senior", title="Staff Engineer", company="Delta"),
    ]
    monkeypatch.setattr(sources, "collect", lambda s, log: jobs)
    drafts = []
    monkeypatch.setattr("agent.emailer.save_gmail_draft", lambda *a: drafts.append(a))
    monkeypatch.setenv("GMAIL_ADDRESS", "asha@gmail.com")
    monkeypatch.setenv("GMAIL_APP_PASSWORD", "x")

    agent = Agent(load_settings(project), log=lambda *a: None)
    assert agent.search() == 4
    assert agent.search() == 0                     # second run adds nothing
    agent.score()
    status = {j.source_id: j.status for j in agent.store.all()}
    assert status == {"good1": "scored", "good2": "scored", "bad": "skipped", "senior": "skipped"}

    agent.prepare()
    status = {j.source_id: (j.status, j.contact_email) for j in agent.store.all()}
    assert status["good1"] == ("drafted", "hiring@acme.io")
    assert status["good2"] == ("prepared", "")    # no contact: files made, no Gmail draft
    assert len(drafts) == 1

    folder = project / "output" / "Acme__Software_Engineer"
    pdf = folder / "Asha_Rao_Resume.pdf"
    assert pdf.read_bytes()[:4] == b"%PDF"
    assert "Acme Payments" in "\n".join(p.text for p in Document(str(folder / "Asha_Rao_Resume.docx")).paragraphs)
    msg = message_from_bytes((folder / "email_draft.eml").read_bytes(), policy=policy.default)
    assert msg["To"] == "hiring@acme.io" and msg["Subject"] == "Backend SWE role"
    assert [p.get_filename() for p in msg.iter_attachments()] == ["Asha_Rao_Resume.pdf"]
    assert "Gaps (not added, you lack these): AWS" in (folder / "job.md").read_text()
    assert (project / "output" / "report.csv").exists()
    assert (project / "data" / "profile.json").exists()
