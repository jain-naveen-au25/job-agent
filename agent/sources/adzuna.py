"""Adzuna API, free key at https://developer.adzuna.com (India: country 'in')."""
from __future__ import annotations

from ..store import Job
from . import get_json, html_to_text


def parse(data: dict) -> list[Job]:
    jobs = []
    for r in data.get("results", []):
        jobs.append(Job(
            source="adzuna",
            source_id=str(r.get("id")),
            title=r.get("title", "").strip(),
            company=(r.get("company") or {}).get("display_name", "").strip(),
            location=(r.get("location") or {}).get("display_name", ""),
            url=r.get("redirect_url", ""),
            description=html_to_text(r.get("description", "")),
            posted_at=r.get("created", ""),
        ))
    return jobs


def search(s) -> list[Job]:
    if not (s.adzuna_app_id and s.adzuna_app_key):
        raise RuntimeError("ADZUNA_APP_ID / ADZUNA_APP_KEY not set")
    pages = int(s.sources.get("adzuna", {}).get("pages", 1))
    jobs = []
    for role in s.roles:
        for loc in s.locations:
            for page in range(1, pages + 1):
                data = get_json(
                    f"https://api.adzuna.com/v1/api/jobs/{s.country}/search/{page}",
                    params={
                        "app_id": s.adzuna_app_id, "app_key": s.adzuna_app_key,
                        "what": role, "where": loc, "results_per_page": 50,
                        "max_days_old": s.max_job_age_days, "content-type": "application/json",
                    },
                )
                jobs += parse(data)
    return jobs
