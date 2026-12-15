"""The agent's steps: search -> score -> prepare (tailor, find contact, draft email)."""
from __future__ import annotations

import csv
import json
from dataclasses import replace

from . import contacts, emailer, matcher, sources, tailor
from .config import Settings
from .resume import read_resume
from .store import Store


class Agent:
    def __init__(self, settings: Settings, log=print):
        self.s = settings
        self.log = log
        self.store = Store(settings.data_dir / "jobs.db")
        self._resume = None
        self._profile = None

    @property
    def resume(self) -> str:
        if self._resume is None:
            self._resume = read_resume(self.s.resume_path)
        return self._resume

    @property
    def profile(self) -> dict:
        """Profile extracted from the resume, cached until the resume file changes."""
        if self._profile is None:
            cache = self.s.data_dir / "profile.json"
            mtime = self.s.resume_path.stat().st_mtime
            if cache.exists():
                cached = json.loads(cache.read_text())
                if cached.get("_resume_mtime") == mtime:
                    self._profile = cached
                    return cached
            self.log("Reading your resume to build a profile...")
            prof = matcher.build_profile(self.resume, self.s.claude_model)
            prof["_resume_mtime"] = mtime
            cache.write_text(json.dumps(prof, indent=2))
            self._profile = prof
        return self._profile

    # ---- step 1
    def search(self) -> int:
        self.log("Searching job sources...")
        new = sum(self.store.add(j) for j in sources.collect(self.s, self.log))
        self.log(f"{new} new jobs saved.")
        return new

    # ---- step 2
    def score(self) -> None:
        pending = self.store.by_status("new")
        if not pending:
            self.log("No new jobs to score.")
            return
        keep = []
        for j in pending:
            reason = matcher.prefilter(j, self.s, self.profile)
            if reason:
                self.store.update(j, status="skipped", note=reason)
            else:
                keep.append(j)
        self.log(f"Scoring {len(keep)} jobs with Claude ({len(pending) - len(keep)} filtered out)...")
        failed: set[str] = set()
        scores = matcher.score(keep, self.profile, self.s.claude_model, failed=failed, log=self.log)
        for j in keep:
            if j.key in failed:
                continue  # stays "new" and is retried next run
            if j.key in scores:
                sc, why = scores[j.key]
                self.store.update(j, score=sc, score_reason=why,
                                  status="scored" if sc >= self.s.min_score else "skipped",
                                  note="" if sc >= self.s.min_score else "below min_score")
            else:
                # Claude left it out of its reply; without this it stays "new" and is
                # re-sent on every run forever.
                self.store.update(j, status="skipped", note="no score returned")
        good = self.store.by_status("scored")
        self.log(f"{len(good)} jobs at or above score {self.s.min_score}.")

    # ---- step 3
    def prepare(self, limit: int | None = None) -> None:
        limit = limit or self.s.max_per_run
        queue = self.store.by_status("scored", order_by_score=True)[:limit]
        if not queue:
            self.log("Nothing to prepare. Run `search` and `score` first.")
            return
        for j in queue:
            self._prepare_job(j)
        self.report()

    def prepare_one(self, key: str) -> str:
        """Prepare one job you picked, whatever its score or status. Returns the new status."""
        j = self.store.get(key)
        if j is None:
            raise KeyError(key)
        self._prepare_job(j)
        self.report()
        return j.status

    def _prepare_job(self, j) -> None:
        can_draft = bool(self.s.gmail_address and self.s.gmail_app_password)
        self.log(f"\n[{j.score}] {j.title} @ {j.company}")
        try:
            tailored = tailor.tailor(self.resume, j, self.s.claude_model)
            pdf, _ = tailor.write_outputs(tailored, j, self.s.output_dir)
            folder = pdf.parent
            email, name, how = contacts.find_contact(j, self.s.hunter_api_key)
            self.log(f"  resume: {folder.name}/  |  contact: {email or 'none'} ({how})")

            mail = emailer.compose(j, self.profile, tailored, name, self.s.claude_model)
            sender = self.s.sender_email or self.s.gmail_address or self.profile.get("email", "")
            msg = emailer.build_message(self.s.sender_name or self.profile.get("name", ""), sender,
                                        email or "", mail["subject"], mail["body"], pdf)
            emailer.save_eml(msg, folder)
            (folder / "job.md").write_text(
                f"# {j.title} at {j.company}\n\n- Score: {j.score} ({j.score_reason})\n- Location: {j.location}\n"
                f"- Apply: {j.url}\n- Contact: {email or 'none found'} {('(' + name + ')') if name else ''} via {how}\n"
                f"- Keywords covered: {', '.join(tailored.get('matched_keywords', []))}\n"
                f"- Gaps (not added, you lack these): {', '.join(tailored.get('missing_keywords', []))}\n\n"
                f"## Email\n\nSubject: {mail['subject']}\n\n{mail['body']}\n\n## Job description\n\n{j.description}\n"
            )
            status = "prepared"
            if email and can_draft:
                emailer.save_gmail_draft(msg, self.s.gmail_address, self.s.gmail_app_password)
                status = "drafted"
                self.log("  Gmail draft saved, ready for you to review and send.")
            self.store.update(j, status=status, contact_email=email, contact_name=name,
                              resume_path=str(pdf), note=how)
        except Exception as e:
            self.log(f"  failed: {e}")
            self.store.update(j, status="error", note=str(e)[:300])

    # ---- dashboard: search with your own keywords instead of config.yaml's
    LIVE_SOURCES = ("adzuna", "jsearch", "remotive", "greenhouse", "lever", "linkedin")

    def search_live(self, roles: list[str], locations: list[str], source_names: list[str]) -> dict:
        """Run the chosen sources with these roles/locations. Saves new jobs and returns
        {"found", "new", "keys"}; keys covers every result, including ones already stored."""
        cfg = {n: {**self.s.sources.get(n, {}), "enabled": n in source_names} for n in self.LIVE_SOURCES}
        s = replace(self.s, roles=roles or self.s.roles, locations=locations or self.s.locations, sources=cfg)
        self.log(f"Searching {', '.join(source_names) or 'no sources'} for {s.roles} in {s.locations}...")
        found = sources.collect(s, self.log)
        new, keys = 0, []
        for j in found:
            if self.store.add(j):
                new += 1
                keys.append(j.key)
            else:
                k = self.store.existing_key(j)
                if k:
                    keys.append(k)
        self.log(f"{len(found)} results, {new} new jobs saved.")
        return {"found": len(found), "new": new, "keys": list(dict.fromkeys(keys))}

    def report(self) -> None:
        path = self.s.output_dir / "report.csv"
        with path.open("w", newline="") as f:
            w = csv.writer(f)
            w.writerow(["status", "score", "title", "company", "location", "contact", "url", "resume", "note"])
            for j in self.store.all():
                w.writerow([j.status, j.score, j.title, j.company, j.location, j.contact_email, j.url, j.resume_path, j.note])
        self.log(f"\nReport: {path}")
