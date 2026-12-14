"""JSearch on RapidAPI. It aggregates Google for Jobs (LinkedIn, Naukri, Indeed and
company sites) through a legitimate API. Free tier: https://rapidapi.com/letscrape-6bRBa3QguO5/api/jsearch"""
from __future__ import annotations

import requests

from ..store import Job
from . import domain_of, get_json


def _age_param(days: int) -> str:
    return "today" if days <= 1 else "3days" if days <= 3 else "week" if days <= 7 else "month"


def _rows(data: dict) -> list[dict]:
    """/search returns {"data": [...]}; /search-v2 returns {"data": {"jobs": [...], <cursor>}}."""
    d = data.get("data") or []
    if isinstance(d, dict):
        d = d.get("jobs") or []
    return d


def parse(data: dict) -> list[Job]:
    jobs = []
    for r in _rows(data):
        loc = ", ".join(x for x in [r.get("job_city"), r.get("job_state"), r.get("job_country")] if x)
        if r.get("job_is_remote"):
            loc = (loc + " (remote)").strip()
        jobs.append(Job(
            source="jsearch",
            source_id=str(r.get("job_id")),
            title=(r.get("job_title") or "").strip(),
            company=(r.get("employer_name") or "").strip(),
            location=loc,
            url=r.get("job_apply_link") or r.get("job_google_link") or "",
            description=r.get("job_description") or "",
            posted_at=r.get("job_posted_at_datetime_utc") or "",
            company_domain=domain_of(r.get("employer_website") or ""),
        ))
    return jobs


def search(s) -> list[Job]:
    if not s.rapidapi_key:
        raise RuntimeError("RAPIDAPI_KEY not set")
    pages = int(s.sources.get("jsearch", {}).get("pages", 1))
    headers = {"X-RapidAPI-Key": s.rapidapi_key, "X-RapidAPI-Host": "jsearch.p.rapidapi.com"}
    jobs = []
    for role in s.roles:
        for loc in s.locations:
            params = {"query": f"{role} in {loc}", "page": 1, "num_pages": pages,
                      "country": s.country, "date_posted": _age_param(s.max_job_age_days)}
            jobs += parse(_get(headers, params))
    return jobs


# JSearch retired /search in late 2026 (it now 404s); /search-v2 replaced it. Try the
# new path first and fall back to the old one for accounts still on the legacy version.
ENDPOINTS = ["https://jsearch.p.rapidapi.com/search-v2", "https://jsearch.p.rapidapi.com/search"]


def _get(headers: dict, params: dict) -> dict:
    last = None
    for url in ENDPOINTS:
        try:
            return get_json(url, headers=headers, params=params)
        except requests.HTTPError as e:
            if e.response is None or e.response.status_code != 404:
                raise
            last = e
    raise last
