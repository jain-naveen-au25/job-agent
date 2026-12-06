"""LinkedIn public (logged-out) job listings.

Off by default. This reads the same listing pages LinkedIn shows logged-out
visitors. It never logs in or uses your account, so your profile can't be
banned. Automated access is still against LinkedIn's User Agreement, though,
and they may rate-limit or block your IP. Keep `pages` small; the requests
are deliberately slow. JSearch already covers many LinkedIn and Naukri
postings through a legitimate API, so try that first.

Naukri is not included: its listings sit behind bot protection, and JSearch
covers most of them anyway.
"""
from __future__ import annotations

import random
import re
import time

import requests
from bs4 import BeautifulSoup

from ..store import Job
from . import HEADERS

BASE = "https://www.linkedin.com/jobs-guest/jobs/api"


def parse_cards(html: str) -> list[dict]:
    soup = BeautifulSoup(html, "html.parser")
    cards = []
    for li in soup.select("li"):
        card = li.select_one("[data-entity-urn]")
        if not card:
            continue
        m = re.search(r"(\d+)$", card["data-entity-urn"])
        if not m:
            continue
        get = lambda sel: (li.select_one(sel).get_text(strip=True) if li.select_one(sel) else "")
        link = li.select_one("a.base-card__full-link")
        cards.append({
            "id": m.group(1),
            "title": get(".base-search-card__title"),
            "company": get(".base-search-card__subtitle"),
            "location": get(".job-search-card__location"),
            "url": link["href"].split("?")[0] if link else f"https://www.linkedin.com/jobs/view/{m.group(1)}",
            "posted": li.select_one("time").get("datetime", "") if li.select_one("time") else "",
        })
    return cards


def parse_detail(html: str) -> str:
    soup = BeautifulSoup(html, "html.parser")
    div = soup.select_one(".show-more-less-html__markup") or soup.select_one(".description__text")
    return div.get_text("\n", strip=True) if div else ""


def search(s) -> list[Job]:
    cfg = s.sources.get("linkedin", {})
    pages = min(int(cfg.get("pages", 1)), 3)
    seconds = 60 * 60 * 24 * s.max_job_age_days
    session = requests.Session()
    session.headers.update(HEADERS)
    jobs = []
    for role in s.roles:
        for loc in s.locations:
            for page in range(pages):
                r = session.get(f"{BASE}/seeMoreJobPostings/search", timeout=30, params={
                    "keywords": role, "location": loc, "f_TPR": f"r{seconds}", "start": page * 25})
                if r.status_code != 200:
                    raise RuntimeError(f"LinkedIn returned {r.status_code}, probably rate-limited; try later")
                for c in parse_cards(r.text):
                    time.sleep(random.uniform(2, 5))
                    d = session.get(f"{BASE}/jobPosting/{c['id']}", timeout=30)
                    jobs.append(Job(
                        source="linkedin", source_id=c["id"], title=c["title"], company=c["company"],
                        location=c["location"], url=c["url"], posted_at=c["posted"],
                        description=parse_detail(d.text) if d.status_code == 200 else "",
                    ))
                time.sleep(random.uniform(5, 10))
    return jobs
