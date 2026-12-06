"""Writes the outreach email and saves it to Gmail Drafts. It never sends.
You review each draft in Gmail and press Send yourself."""
from __future__ import annotations

import imaplib
import json
import time
from email.message import EmailMessage
from email.utils import formataddr, make_msgid
from pathlib import Path

from . import llm
from .store import Job

EMAIL_PROMPT = """Write a short cold email from a job candidate to a recruiter.

Candidate (use only these facts): {profile}
Tailored resume highlights: {summary}
Job: {title} at {company}
Job link: {url}
Recruiter name: {recruiter}

Rules: 90-140 words. A specific, honest subject line. Open with the role, give 2 concrete,
relevant achievements from the candidate facts, then ask for a short call or a referral to the
right person. Mention the resume is attached. Plain text, no flattery, no buzzwords, no placeholders
like [Company]. If the recruiter name is unknown, greet with "Hi," only.

Return JSON: {{"subject": "", "body": ""}}"""


def compose(job: Job, profile: dict, tailored: dict, recruiter: str, model: str | None = None) -> dict:
    return llm.ask_json(EMAIL_PROMPT.format(
        profile=json.dumps({k: profile.get(k) for k in ("name", "headline", "years_experience", "core_skills",
                                                         "notable_achievements", "links")}),
        summary=tailored.get("summary", ""), title=job.title, company=job.company,
        url=job.url, recruiter=recruiter or "unknown",
    ), model=model)


def build_message(sender_name: str, sender: str, to: str, subject: str, body: str, attachment: Path) -> EmailMessage:
    msg = EmailMessage()
    msg["From"] = formataddr((sender_name, sender))
    msg["To"] = to
    msg["Subject"] = subject
    msg["Message-ID"] = make_msgid()
    msg.set_content(body)
    msg.add_attachment(attachment.read_bytes(), maintype="application", subtype="pdf", filename=attachment.name)
    return msg


def save_gmail_draft(msg: EmailMessage, address: str, app_password: str) -> None:
    with imaplib.IMAP4_SSL("imap.gmail.com") as imap:
        imap.login(address, app_password)
        folder = '"[Gmail]/Drafts"'
        typ, _ = imap.select(folder)
        if typ != "OK":  # non-English Gmail names the folder differently; look it up by its \Drafts flag
            _, boxes = imap.list()
            for b in boxes or []:
                line = b.decode()
                if "\\Drafts" in line:
                    folder = line.split(' "/" ')[-1]
                    break
        imap.append(folder, "\\Draft", imaplib.Time2Internaldate(time.time()), msg.as_bytes())


def save_eml(msg: EmailMessage, folder: Path) -> Path:
    path = folder / "email_draft.eml"
    path.write_bytes(msg.as_bytes())
    return path
