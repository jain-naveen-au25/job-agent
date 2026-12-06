"""Loads config.yaml and .env into one settings object."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

import yaml


def _load_dotenv(path: Path) -> None:
    if not path.exists():
        return
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


@dataclass
class Settings:
    root: Path
    resume_path: Path
    roles: list[str]
    locations: list[str]
    country: str = "in"
    min_score: int = 70
    max_per_run: int = 10
    max_job_age_days: int = 14
    exclude_keywords: list[str] = field(default_factory=list)
    sources: dict = field(default_factory=dict)
    claude_model: str | None = None
    sender_name: str = ""
    sender_email: str = ""

    # secrets, read from the environment
    adzuna_app_id: str = ""
    adzuna_app_key: str = ""
    rapidapi_key: str = ""
    hunter_api_key: str = ""
    gmail_address: str = ""
    gmail_app_password: str = ""

    @property
    def data_dir(self) -> Path:
        d = self.root / "data"
        d.mkdir(exist_ok=True)
        return d

    @property
    def output_dir(self) -> Path:
        d = self.root / "output"
        d.mkdir(exist_ok=True)
        return d


def load_settings(root: Path | str = ".") -> Settings:
    root = Path(root).resolve()
    _load_dotenv(root / ".env")
    cfg_path = root / "config.yaml"
    if not cfg_path.exists():
        raise SystemExit("config.yaml not found. Copy config.example.yaml to config.yaml and edit it.")
    cfg = yaml.safe_load(cfg_path.read_text()) or {}

    search = cfg.get("search", {})
    return Settings(
        root=root,
        resume_path=(root / cfg.get("resume", "resume.pdf")).resolve(),
        roles=search.get("roles", ["Software Engineer"]),
        locations=search.get("locations", ["India"]),
        country=search.get("country", "in"),
        min_score=int(search.get("min_score", 70)),
        max_per_run=int(search.get("max_per_run", 10)),
        max_job_age_days=int(search.get("max_job_age_days", 14)),
        exclude_keywords=[k.lower() for k in search.get("exclude_keywords", [])],
        sources=cfg.get("sources", {}),
        claude_model=cfg.get("claude", {}).get("model"),
        sender_name=cfg.get("sender", {}).get("name", ""),
        sender_email=cfg.get("sender", {}).get("email", os.getenv("GMAIL_ADDRESS", "")),
        adzuna_app_id=os.getenv("ADZUNA_APP_ID", ""),
        adzuna_app_key=os.getenv("ADZUNA_APP_KEY", ""),
        rapidapi_key=os.getenv("RAPIDAPI_KEY", ""),
        hunter_api_key=os.getenv("HUNTER_API_KEY", ""),
        gmail_address=os.getenv("GMAIL_ADDRESS", ""),
        gmail_app_password=os.getenv("GMAIL_APP_PASSWORD", ""),
    )
