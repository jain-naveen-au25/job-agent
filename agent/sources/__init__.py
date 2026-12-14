"""Job sources. Each one returns a list of Job objects."""
from __future__ import annotations

import html
import re
from urllib.parse import urlparse

import requests

from ..store import Job

HEADERS = {"User-Agent": "Mozilla/5.0 (job-agent; personal use)"}


def get_json(url: str, **kw):
    r = requests.get(url, headers={**HEADERS, **kw.pop("headers", {})}, timeout=30, **kw)
    if not r.ok:
        detail = r.text.strip().replace("\n", " ")[:200]
        raise requests.HTTPError(f"{r.status_code} from {urlparse(r.url).netloc}: {detail or r.reason}", response=r)
    return r.json()


def html_to_text(s: str) -> str:
    s = html.unescape(s or "")
    s = re.sub(r"<(br|/p|/li|/h\d)[^>]*>", "\n", s, flags=re.I)
    s = re.sub(r"<li[^>]*>", "- ", s, flags=re.I)
    s = re.sub(r"<[^>]+>", "", s)
    s = html.unescape(s)
    return re.sub(r"\n\s*\n+", "\n\n", s).strip()


def domain_of(url: str) -> str:
    if not url:
        return ""
    host = urlparse(url if "://" in url else "https://" + url).netloc.lower()
    return host[4:] if host.startswith("www.") else host


def collect(settings, log=print) -> list[Job]:
    from . import adzuna, ats, jsearch, linkedin, remotive

    cfg = settings.sources
    jobs: list[Job] = []
    runners = [
        ("adzuna", lambda: adzuna.search(settings)),
        ("jsearch", lambda: jsearch.search(settings)),
        ("remotive", lambda: remotive.search(settings)),
        ("greenhouse", lambda: ats.greenhouse(cfg.get("greenhouse", {}).get("companies", []), settings)),
        ("lever", lambda: ats.lever(cfg.get("lever", {}).get("companies", []), settings)),
        ("linkedin", lambda: linkedin.search(settings)),
    ]
    for name, run in runners:
        if not cfg.get(name, {}).get("enabled", False):
            continue
        try:
            found = run()
            log(f"  {name}: {len(found)} jobs")
            jobs.extend(found)
        except Exception as e:  # one broken source must not stop the run
            log(f"  {name}: failed ({e})")
    return jobs
