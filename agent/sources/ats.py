"""Company career boards on Greenhouse and Lever (public JSON, no key).
Find a company's board token in its careers URL:
  boards.greenhouse.io/<token>   or   jobs.lever.co/<token>"""
from __future__ import annotations

from ..store import Job
from . import get_json, html_to_text


def _role_match(title: str, roles: list[str]) -> bool:
    t = title.lower()
    words = {w for r in roles for w in r.lower().split() if len(w) > 2}
    return any(w in t for w in words) and any(k in t for k in ("engineer", "developer", "sde", "swe"))


def parse_greenhouse(token: str, data: dict) -> list[Job]:
    return [
        Job(
            source="greenhouse",
            source_id=f"{token}-{r.get('id')}",
            title=r.get("title", "").strip(),
            company=(r.get("company_name") or token).strip(),
            location=(r.get("location") or {}).get("name", ""),
            url=r.get("absolute_url", ""),
            description=html_to_text(r.get("content", "")),
            posted_at=r.get("updated_at", ""),
        )
        for r in data.get("jobs", [])
    ]


def parse_lever(token: str, data: list) -> list[Job]:
    jobs = []
    for r in data:
        parts = [r.get("descriptionPlain", "")]
        for block in r.get("lists", []):
            parts.append(block.get("text", "") + "\n" + html_to_text(block.get("content", "")))
        parts.append(r.get("additionalPlain", ""))
        jobs.append(Job(
            source="lever",
            source_id=r.get("id", ""),
            title=r.get("text", "").strip(),
            company=token,
            location=(r.get("categories") or {}).get("location", ""),
            url=r.get("hostedUrl", ""),
            description="\n\n".join(p for p in parts if p),
            posted_at=str(r.get("createdAt", "")),
        ))
    return jobs


def greenhouse(tokens: list[str], s) -> list[Job]:
    jobs = []
    for t in tokens:
        data = get_json(f"https://boards-api.greenhouse.io/v1/boards/{t}/jobs", params={"content": "true"})
        jobs += [j for j in parse_greenhouse(t, data) if _role_match(j.title, s.roles)]
    return jobs


def lever(tokens: list[str], s) -> list[Job]:
    jobs = []
    for t in tokens:
        data = get_json(f"https://api.lever.co/v0/postings/{t}", params={"mode": "json"})
        jobs += [j for j in parse_lever(t, data) if _role_match(j.title, s.roles)]
    return jobs
