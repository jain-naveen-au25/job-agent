"""Local dashboard: search saved jobs, run live searches, score, prepare, skip and shortlist.

  python main.py dashboard          # http://127.0.0.1:5000

It binds to 127.0.0.1 only and has no login, so it is for your own machine. Slow steps
(live search, Claude scoring, preparing an application) run one at a time in a background
thread; the page polls /api/task for progress.
"""
from __future__ import annotations

import threading
import traceback
from dataclasses import asdict
from pathlib import Path

from flask import Flask, abort, jsonify, request, send_from_directory

from .config import Settings
from .pipeline import Agent

STATIC = Path(__file__).parent / "static"
STATUSES = ["new", "scored", "skipped", "prepared", "drafted", "error"]
ALLOWED_HOSTS = {"127.0.0.1", "localhost", "[::1]"}
OUTPUT_FILES = {".pdf", ".docx", ".eml", ".md"}


class TaskRunner:
    """Runs one slow agent step at a time and keeps its log for the page to poll."""

    def __init__(self):
        self.lock = threading.Lock()
        self.state = {"running": False, "name": "", "log": [], "result": None, "error": ""}

    def start(self, name: str, settings: Settings, fn) -> bool:
        with self.lock:
            if self.state["running"]:
                return False
            self.state = {"running": True, "name": name, "log": [], "result": None, "error": ""}

        def log(*parts):
            with self.lock:
                self.state["log"].append(" ".join(str(p) for p in parts))
                del self.state["log"][:-500]  # keep the tail only

        def work():
            result, error = None, ""
            try:
                # A fresh Agent per thread: sqlite connections can't cross threads.
                result = fn(Agent(settings, log=log))
            except Exception as e:  # report to the page instead of killing the thread silently
                error = f"{type(e).__name__}: {e}"
                log(traceback.format_exc(limit=3))
            with self.lock:
                self.state.update(running=False, result=result, error=error)

        threading.Thread(target=work, daemon=True).start()
        return True

    def snapshot(self) -> dict:
        with self.lock:
            return {**self.state, "log": list(self.state["log"])}


def job_json(j, full: bool = True) -> dict:
    d = asdict(j)
    d.pop("extra", None)
    if not full:
        d["description"] = " ".join(j.description.split())[:240]
    d["key"] = j.key
    d["starred"] = bool(j.starred)
    d["url"] = j.url if j.url.startswith(("http://", "https://")) else ""
    d["files"] = sorted(p.name for p in _output_files(j))
    return d


def _output_files(j) -> list[Path]:
    if not j.resume_path:
        return []
    folder = Path(j.resume_path).parent
    if not folder.is_dir():
        return []
    return [p for p in folder.iterdir() if p.is_file() and p.suffix.lower() in OUTPUT_FILES]


def _split(value) -> list[str]:
    if isinstance(value, list):
        items = value
    else:
        items = str(value or "").split(",")
    return [s.strip()[:100] for s in items if str(s).strip()][:10]


def create_app(settings: Settings) -> Flask:
    app = Flask(__name__, static_folder=None)
    tasks = TaskRunner()
    app.config["TASKS"] = tasks
    last_search: dict = {"keys": []}  # results of the latest live search, for the "Last search" filter

    def agent() -> Agent:
        return Agent(settings, log=lambda *a: None)

    @app.before_request
    def guard():
        # Block DNS rebinding: only answer requests addressed to localhost.
        host = request.host or ""
        host = host.split("]")[0] + "]" if host.startswith("[") else host.split(":")[0]
        if host not in ALLOWED_HOSTS:
            abort(403)
        # Block cross-site form posts: a JSON body forces a CORS preflight, which we never grant.
        if request.method == "POST" and not request.is_json:
            abort(415)

    @app.after_request
    def headers(resp):
        resp.headers["X-Content-Type-Options"] = "nosniff"
        resp.headers["X-Frame-Options"] = "DENY"
        resp.headers["Content-Security-Policy"] = (
            "default-src 'self'; img-src 'self' data:; style-src 'self'; script-src 'self'; frame-ancestors 'none'"
        )
        return resp

    # ---- pages
    @app.get("/")
    def index():
        return send_from_directory(STATIC, "dashboard.html")

    @app.get("/static/<path:name>")
    def static_file(name):
        return send_from_directory(STATIC, name)

    # ---- read
    @app.get("/api/stats")
    def stats():
        st = agent().store.stats()
        st["min_score"] = settings.min_score
        st["statuses"] = STATUSES
        st["config"] = {"roles": settings.roles, "locations": settings.locations}
        st["live_sources"] = {
            n: bool(settings.sources.get(n, {}).get("enabled", False)) for n in Agent.LIVE_SOURCES
        }
        st["can_draft"] = bool(settings.gmail_address and settings.gmail_app_password)
        st["last_search_count"] = len(last_search["keys"])
        return jsonify(st)

    @app.get("/api/jobs")
    def jobs():
        a = request.args
        try:
            min_score = int(a["min_score"]) if a.get("min_score") else None
            limit = max(1, min(int(a.get("limit", 50)), 200))
            offset = max(0, int(a.get("offset", 0)))
        except ValueError:
            abort(400)
        keys = list(last_search["keys"]) if a.get("last_search") == "1" else None
        found, total = agent().store.search(
            q=a.get("q", "")[:200], status=a.get("status", ""), source=a.get("source", ""),
            min_score=min_score, starred=a.get("starred") == "1", keys=keys,
            sort=a.get("sort", "score"), limit=limit, offset=offset,
        )
        return jsonify({"total": total, "jobs": [job_json(j, full=False) for j in found]})

    # Job keys (e.g. JSearch ids) can contain "/", so they travel as ?key= or in the JSON body.
    def _job(a: Agent, key: str | None):
        j = a.store.get(key or "")
        if j is None:
            abort(404)
        return j

    @app.get("/api/job/file")
    def job_file():
        j = _job(agent(), request.args.get("key"))
        name = request.args.get("name", "")
        out = settings.output_dir.resolve()
        for p in _output_files(j):
            p = p.resolve()
            if p.name == name and out in p.parents:
                return send_from_directory(p.parent, p.name, as_attachment=p.suffix != ".pdf")
        abort(404)

    @app.get("/api/job")
    def job_detail():
        return jsonify(job_json(_job(agent(), request.args.get("key"))))

    # ---- quick edits
    @app.post("/api/job/star")
    def star():
        a, body = agent(), request.get_json()
        j = _job(a, body.get("key"))
        a.store.update(j, starred=1 if body.get("starred") else 0)
        return jsonify(job_json(j))

    @app.post("/api/job/skip")
    def skip():
        a, body = agent(), request.get_json()
        j = _job(a, body.get("key"))
        if body.get("skip", True):
            a.store.update(j, status="skipped", note="skipped by you")
        else:  # restore
            back = "new" if j.score is None else ("scored" if j.score >= settings.min_score else "skipped")
            a.store.update(j, status=back, note="" if back != "skipped" else "below min_score")
        return jsonify(job_json(j))

    # ---- slow steps (background)
    def _start(name, fn):
        if not tasks.start(name, settings, fn):
            return jsonify({"error": "Another task is still running."}), 409
        return jsonify({"started": name}), 202

    @app.post("/api/search")
    def live_search():
        body = request.get_json()
        roles, locations = _split(body.get("roles")), _split(body.get("locations"))
        names = [n for n in _split(body.get("sources")) if n in Agent.LIVE_SOURCES]
        if not roles:
            return jsonify({"error": "Enter at least one job title or keyword."}), 400
        if not names:
            return jsonify({"error": "Pick at least one source."}), 400

        def run(ag):
            res = ag.search_live(roles, locations, names)
            last_search["keys"] = res.pop("keys")
            return res

        return _start("search", run)

    @app.post("/api/score")
    def score():
        return _start("score", lambda ag: (ag.score(), ag.store.stats())[1])

    @app.post("/api/job/prepare")
    def prepare():
        key = _job(agent(), request.get_json().get("key")).key
        return _start("prepare", lambda ag: {"key": key, "status": ag.prepare_one(key)})

    @app.get("/api/task")
    def task():
        return jsonify(tasks.snapshot())

    return app


def serve(settings: Settings, port: int = 5000) -> None:
    print(f"Dashboard: http://127.0.0.1:{port}  (Ctrl+C to stop)")
    create_app(settings).run(host="127.0.0.1", port=port, debug=False, threaded=True)
