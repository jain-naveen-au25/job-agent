"""SQLite store, so a job is never processed or emailed twice."""
from __future__ import annotations

import sqlite3
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path


@dataclass
class Job:
    source: str
    source_id: str
    title: str
    company: str
    location: str
    url: str
    description: str
    posted_at: str = ""
    company_domain: str = ""
    # filled in by later stages
    score: int | None = None
    score_reason: str = ""
    status: str = "new"  # new, scored, skipped, prepared, drafted, error
    contact_email: str = ""
    contact_name: str = ""
    resume_path: str = ""
    note: str = ""
    extra: dict = field(default_factory=dict)

    @property
    def key(self) -> str:
        return f"{self.source}:{self.source_id}"


COLUMNS = [
    "key", "source", "source_id", "title", "company", "location", "url", "description",
    "posted_at", "company_domain", "score", "score_reason", "status", "contact_email",
    "contact_name", "resume_path", "note", "created_at",
]


class Store:
    def __init__(self, path: Path):
        self.db = sqlite3.connect(str(path))
        self.db.row_factory = sqlite3.Row
        self.db.execute(
            f"CREATE TABLE IF NOT EXISTS jobs ({', '.join(c + (' PRIMARY KEY' if c == 'key' else '') for c in COLUMNS)})"
        )
        self.db.commit()

    def add(self, job: Job) -> bool:
        """Insert a job. Returns False when it is already known (same source id, or same company+title)."""
        dup = self.db.execute(
            "SELECT 1 FROM jobs WHERE key=? OR (lower(company)=lower(?) AND lower(title)=lower(?))",
            (job.key, job.company, job.title),
        ).fetchone()
        if dup:
            return False
        row = asdict(job)
        row.pop("extra")
        row["key"] = job.key
        row["created_at"] = datetime.now(timezone.utc).isoformat()
        self.db.execute(
            f"INSERT INTO jobs ({', '.join(COLUMNS)}) VALUES ({', '.join('?' * len(COLUMNS))})",
            [row[c] for c in COLUMNS],
        )
        self.db.commit()
        return True

    def update(self, job: Job, **fields) -> None:
        for k, v in fields.items():
            setattr(job, k, v)
        sets = ", ".join(f"{k}=?" for k in fields)
        self.db.execute(f"UPDATE jobs SET {sets} WHERE key=?", [*fields.values(), job.key])
        self.db.commit()

    def by_status(self, status: str, order_by_score: bool = False) -> list[Job]:
        order = " ORDER BY score DESC" if order_by_score else " ORDER BY created_at"
        rows = self.db.execute(f"SELECT * FROM jobs WHERE status=?{order}", (status,)).fetchall()
        return [self._row_to_job(r) for r in rows]

    def all(self) -> list[Job]:
        rows = self.db.execute("SELECT * FROM jobs ORDER BY score DESC, created_at DESC").fetchall()
        return [self._row_to_job(r) for r in rows]

    @staticmethod
    def _row_to_job(r: sqlite3.Row) -> Job:
        d = dict(r)
        d.pop("key")
        d.pop("created_at")
        return Job(**d)
