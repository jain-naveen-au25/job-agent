"""Filters out obvious mismatches cheaply, then has Claude score fit in batches."""
from __future__ import annotations

import json
import re
from datetime import datetime, timedelta, timezone

from . import llm
from .store import Job

SENIOR_WORDS = ("principal", "staff ", "director", "head of", "vp ", "architect", "manager")


def prefilter(job: Job, settings, profile: dict) -> str | None:
    """Return a reason to skip, or None to keep."""
    title = job.title.lower()
    if not job.description or len(job.description) < 150:
        return "no usable description"
    for kw in settings.exclude_keywords:
        # whole words only, so "intern" doesn't drop "International" or "Internal Tools"
        pattern = rf"\b{re.escape(kw)}\b"
        if re.search(pattern, title) or re.search(pattern, job.company.lower()):
            return f"excluded keyword '{kw}'"
    if profile.get("years_experience", 99) < 6 and any(w in title + " " for w in SENIOR_WORDS):
        return "too senior for profile"
    if job.posted_at:
        try:
            posted = datetime.fromisoformat(job.posted_at.replace("Z", "+00:00"))
            if posted.tzinfo is None:
                posted = posted.replace(tzinfo=timezone.utc)
            if datetime.now(timezone.utc) - posted > timedelta(days=settings.max_job_age_days):
                return "too old"
        except ValueError:
            pass
    return None


SCORE_PROMPT = """You screen job postings for one candidate.

CANDIDATE PROFILE:
{profile}

Score each job 0-100 for how well the candidate fits AND how likely they are to get an interview.
Penalise heavily: required years well above the candidate's, a mismatched core stack, a location or
visa requirement the candidate cannot meet, non-engineering roles.

JOBS:
{jobs}

Return a JSON array, one item per job, in the same order:
[{{"id": "<id>", "score": <int>, "reason": "<one short sentence>"}}]"""


def score(jobs: list[Job], profile: dict, model: str | None = None, batch: int = 5,
          failed: set[str] | None = None, log=print) -> dict[str, tuple[int, str]]:
    """Score jobs in batches. A batch that errors or times out is logged and its job keys
    are added to `failed`, so the caller can leave them for the next run."""
    out: dict[str, tuple[int, str]] = {}
    for i in range(0, len(jobs), batch):
        chunk = jobs[i : i + batch]
        listing = "\n\n".join(
            f"--- id: {j.key}\nTitle: {j.title}\nCompany: {j.company}\nLocation: {j.location}\n"
            f"Description:\n{j.description[:2500]}"
            for j in chunk
        )
        try:
            result = llm.ask_json(SCORE_PROMPT.format(profile=json.dumps(profile, indent=1), jobs=listing),
                                  model=model, effort="low")
        except llm.LLMError as e:
            log(f"  batch {i // batch + 1} failed, will retry next run: {e}")
            if failed is not None:
                failed.update(j.key for j in chunk)
            continue
        log(f"  scored {min(i + batch, len(jobs))}/{len(jobs)}")
        for item in result if isinstance(result, list) else []:
            try:
                out[str(item["id"])] = (int(item["score"]), str(item.get("reason", "")))
            except (KeyError, ValueError, TypeError):
                continue
    return out


PROFILE_PROMPT = """Read this resume and summarise the candidate as JSON with these keys:
name, email, phone, links (list), headline, years_experience (number, professional only, 0 for students),
core_skills (list), languages (list), frameworks (list), domains (list), education (short string),
current_location, notable_achievements (list of up to 5 short strings).

RESUME:
{resume}"""


def build_profile(resume_text: str, model: str | None = None) -> dict:
    return llm.ask_json(PROFILE_PROMPT.format(resume=resume_text), model=model)
