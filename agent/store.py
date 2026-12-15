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
    starred: int = 0  # 1 = shortlisted by you in the dashboard
    extra: dict = field(default_factory=dict)

    @property
    def key(self) -> str:
        return f"{self.source}:{self.source_id}"


COLUMNS = [
    "key", "source", "source_id", "title", "company", "location", "url", "description",
    "posted_at", "company_domain", "score", "score_reason", "status", "contact_email",
    "contact_name", "resume_path", "note", "created_at", "starred",
]

# Columns added after the first release; older databases get them via ALTER TABLE.
_MIGRATIONS = {"starred": "INTEGER DEFAULT 0"}

# Whitelisted sort orders for search(); never interpolate user input into SQL.
SORTS = {
    "score": "score IS NULL, score DESC, created_at DESC",
    "newest": "created_at DESC",
    "posted": "posted_at DESC",
    "company": "lower(company), lower(title)",
}


class Store:
    def __init__(self, path: Path):
        # timeout: the dashboard writes from a background thread while requests read.
        self.db = sqlite3.connect(str(path), timeout=30)
        self.db.row_factory = sqlite3.Row
        self.db.execute(
            f"CREATE TABLE IF NOT EXISTS jobs ({', '.join(c + (' PRIMARY KEY' if c == 'key' else '') for c in COLUMNS)})"
        )
        have = {r[1] for r in self.db.execute("PRAGMA table_info(jobs)")}
        for col, decl in _MIGRATIONS.items():
            if col not in have:
                try:
                    self.db.execute(f"ALTER TABLE jobs ADD COLUMN {col} {decl}")
                except sqlite3.OperationalError as e:
                    # Another connection (parallel dashboard request) added it first.
                    if "duplicate column" not in str(e):
                        raise
        self.db.commit()

    def existing_key(self, job: Job) -> str | None:
        """Key of the stored row this job duplicates (same source id, or same company+title)."""
        row = self.db.execute(
            "SELECT key FROM jobs WHERE key=? OR (lower(company)=lower(?) AND lower(title)=lower(?))",
            (job.key, job.company, job.title),
        ).fetchone()
        return row[0] if row else None

    def add(self, job: Job) -> bool:
        """Insert a job. Returns False when it is already known (same source id, or same company+title)."""
        if self.existing_key(job):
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

    def get(self, key: str) -> Job | None:
        row = self.db.execute("SELECT * FROM jobs WHERE key=?", (key,)).fetchone()
        return self._row_to_job(row) if row else None

    def search(self, q: str = "", status: str = "", source: str = "", min_score: int | None = None,
               starred: bool = False, keys: list[str] | None = None, sort: str = "score",
               limit: int = 50, offset: int = 0) -> tuple[list[Job], int]:
        """Filter stored jobs. Returns (page of jobs, total matching)."""
        where, args = [], []
        for word in q.split():
            like = f"%{word.lower()}%"
            where.append("(lower(title) LIKE ? OR lower(company) LIKE ? OR lower(location) LIKE ? "
                         "OR lower(description) LIKE ?)")
            args += [like] * 4
        if status:
            where.append("status=?")
            args.append(status)
        if source:
            where.append("source=?")
            args.append(source)
        if min_score is not None:
            where.append("score>=?")
            args.append(min_score)
        if starred:
            where.append("starred=1")
        if keys is not None:
            if not keys:
                return [], 0
            where.append(f"key IN ({','.join('?' * len(keys))})")
            args += keys
        clause = f" WHERE {' AND '.join(where)}" if where else ""
        total = self.db.execute(f"SELECT COUNT(*) FROM jobs{clause}", args).fetchone()[0]
        rows = self.db.execute(
            f"SELECT * FROM jobs{clause} ORDER BY {SORTS.get(sort, SORTS['score'])} LIMIT ? OFFSET ?",
            [*args, limit, offset],
        ).fetchall()
        return [self._row_to_job(r) for r in rows], total

    def stats(self) -> dict:
        counts = {r[0]: r[1] for r in self.db.execute("SELECT status, COUNT(*) FROM jobs GROUP BY status")}
        sources = [r[0] for r in self.db.execute("SELECT DISTINCT source FROM jobs ORDER BY source")]
        starred = self.db.execute("SELECT COUNT(*) FROM jobs WHERE starred=1").fetchone()[0]
        return {"total": sum(counts.values()), "by_status": counts, "starred": starred, "sources": sources}

    @staticmethod
    def _row_to_job(r: sqlite3.Row) -> Job:
        d = dict(r)
        d.pop("key")
        d.pop("created_at")
        d["starred"] = d.get("starred") or 0
        return Job(**d)
