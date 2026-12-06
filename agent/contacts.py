"""Finds a recruiter email for a job.

Order: an address printed in the job post, then Hunter.io (emails it has found
published on the web, filtered to HR and recruiting people). The agent never
guesses addresses from patterns: unverified guesses bounce and hurt your
sender reputation. Jobs with no contact are still prepared, so you can apply
through the link.
"""
from __future__ import annotations

import re

import requests

from .store import Job

EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
BAD_PREFIXES = ("noreply", "no-reply", "donotreply", "privacy", "legal", "abuse", "support", "security", "accommodation")
RECRUITING_WORDS = ("recruit", "talent", "hiring", "people", "hr", "human resources", "acquisition")


def from_description(text: str) -> str:
    for email in EMAIL_RE.findall(text or ""):
        local = email.split("@")[0].lower()
        if not local.startswith(BAD_PREFIXES) and not email.lower().endswith((".png", ".jpg")):
            return email.rstrip(".")
    return ""


def pick_hunter_contact(emails: list[dict], min_confidence: int = 80) -> tuple[str, str]:
    def rank(e):
        pos = (e.get("position") or "").lower() + " " + (e.get("department") or "").lower()
        return (any(w in pos for w in RECRUITING_WORDS), e.get("confidence") or 0)

    good = [e for e in emails if (e.get("confidence") or 0) >= min_confidence and e.get("value")]
    good = [e for e in good if rank(e)[0] or (e.get("department") or "") == "hr"]
    if not good:
        return "", ""
    best = max(good, key=rank)
    name = " ".join(x for x in [best.get("first_name"), best.get("last_name")] if x)
    return best["value"], name


def from_hunter(job: Job, api_key: str) -> tuple[str, str]:
    if not api_key:
        return "", ""
    params = {"api_key": api_key, "limit": 10, "department": "hr"}
    if job.company_domain:
        params["domain"] = job.company_domain
    else:
        params["company"] = job.company
    r = requests.get("https://api.hunter.io/v2/domain-search", params=params, timeout=30)
    if r.status_code != 200:
        return "", ""
    return pick_hunter_contact(r.json().get("data", {}).get("emails", []))


def find_contact(job: Job, hunter_key: str) -> tuple[str, str, str]:
    """Returns (email, name, how_found)."""
    email = from_description(job.description)
    if email:
        return email, "", "listed in job post"
    email, name = from_hunter(job, hunter_key)
    if email:
        return email, name, "Hunter.io"
    return "", "", "none found"
