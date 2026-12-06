"""Remotive public API for remote jobs, no key needed."""
from __future__ import annotations

from ..store import Job
from . import get_json, html_to_text


def parse(data: dict) -> list[Job]:
    return [
        Job(
            source="remotive",
            source_id=str(r.get("id")),
            title=r.get("title", "").strip(),
            company=r.get("company_name", "").strip(),
            location=f"Remote ({r.get('candidate_required_location', 'anywhere')})",
            url=r.get("url", ""),
            description=html_to_text(r.get("description", "")),
            posted_at=r.get("publication_date", ""),
        )
        for r in data.get("jobs", [])
    ]


def search(s) -> list[Job]:
    jobs = []
    for role in s.roles:
        jobs += parse(get_json("https://remotive.com/api/remote-jobs", params={"search": role, "limit": 50}))
    return jobs
