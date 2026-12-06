"""Tailors the resume to one job description and renders it as PDF and DOCX."""
from __future__ import annotations

import re
from pathlib import Path

from . import llm
from .store import Job

TAILOR_PROMPT = """You are tailoring a software engineer's resume to a specific job.

HARD RULES (breaking any of these is a failure):
- Use ONLY facts in the original resume. Never invent employers, titles, dates, degrees, metrics,
  technologies or projects. If the job wants a skill the candidate lacks, leave it out.
- You may reorder sections and bullets, rephrase bullets to use the job's vocabulary where it is
  truthful, cut weakly relevant items, and rewrite the summary.
- Keep it to one page: at most 4 bullets per role, 3 projects, each bullet under 30 words.
- Keep every metric exactly as written in the original.

ORIGINAL RESUME:
{resume}

JOB:
Title: {title}
Company: {company}
Description:
{description}

Return JSON:
{{
 "name": "", "contact": ["email", "phone", "links..."],
 "summary": "2-3 lines aimed at this job",
 "skills": [{{"category": "", "items": ["", ""]}}],
 "experience": [{{"title": "", "company": "", "location": "", "dates": "", "bullets": [""]}}],
 "projects": [{{"name": "", "tech": "", "bullets": [""]}}],
 "education": [{{"degree": "", "school": "", "dates": "", "details": ""}}],
 "extras": [{{"heading": "", "items": [""]}}],
 "matched_keywords": ["job keywords the resume now covers truthfully"],
 "missing_keywords": ["important job keywords the candidate does not have"]
}}"""


def tailor(resume_text: str, job: Job, model: str | None = None) -> dict:
    return llm.ask_json(TAILOR_PROMPT.format(
        resume=resume_text, title=job.title, company=job.company, description=job.description[:6000]
    ), model=model)


def slug(s: str) -> str:
    return re.sub(r"[^A-Za-z0-9]+", "_", s).strip("_")[:50]


# ---------- rendering ----------

def render_pdf(r: dict, path: Path) -> None:
    from reportlab.lib.enums import TA_CENTER
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.platypus import HRFlowable, ListFlowable, ListItem, Paragraph, SimpleDocTemplate, Spacer
    from xml.sax.saxutils import escape as e

    name = ParagraphStyle("n", fontName="Helvetica-Bold", fontSize=17, alignment=TA_CENTER, leading=21)
    center = ParagraphStyle("c", fontName="Helvetica", fontSize=9, alignment=TA_CENTER, leading=12)
    head = ParagraphStyle("h", fontName="Helvetica-Bold", fontSize=11, spaceBefore=7, spaceAfter=1, leading=14)
    body = ParagraphStyle("b", fontName="Helvetica", fontSize=9.5, leading=12.5)
    sub = ParagraphStyle("s", parent=body, fontName="Helvetica-Bold", spaceBefore=3)

    def section(title):
        return [Paragraph(e(title.upper()), head), HRFlowable(width="100%", thickness=0.6, spaceAfter=3)]

    def bullets(items):
        return ListFlowable([ListItem(Paragraph(e(b), body), leftIndent=10) for b in items if b],
                            bulletType="bullet", start="•", leftIndent=10, bulletFontSize=8)

    flow = [Paragraph(e(r.get("name", "")), name),
            Paragraph(e("  |  ".join(r.get("contact", []))), center), Spacer(1, 4)]
    if r.get("summary"):
        flow += section("Summary") + [Paragraph(e(r["summary"]), body)]
    if r.get("skills"):
        flow += section("Skills")
        for s in r["skills"]:
            flow.append(Paragraph(f"<b>{e(s.get('category', ''))}:</b> {e(', '.join(s.get('items', [])))}", body))
    if r.get("experience"):
        flow += section("Experience")
        for x in r["experience"]:
            line = f"{e(x.get('title', ''))}, {e(x.get('company', ''))}"
            meta = " · ".join(v for v in [x.get("location"), x.get("dates")] if v)
            flow.append(Paragraph(f"{line}<font name='Helvetica' size='9'>  —  {e(meta)}</font>", sub))
            flow.append(bullets(x.get("bullets", [])))
    if r.get("projects"):
        flow += section("Projects")
        for p in r["projects"]:
            tech = f"<font name='Helvetica-Oblique' size='9'>  ({e(p['tech'])})</font>" if p.get("tech") else ""
            flow.append(Paragraph(e(p.get("name", "")) + tech, sub))
            flow.append(bullets(p.get("bullets", [])))
    if r.get("education"):
        flow += section("Education")
        for ed in r["education"]:
            flow.append(Paragraph(f"{e(ed.get('degree', ''))}, {e(ed.get('school', ''))}"
                                  f"<font name='Helvetica' size='9'>  —  {e(ed.get('dates', ''))}</font>", sub))
            if ed.get("details"):
                flow.append(Paragraph(e(ed["details"]), body))
    for x in r.get("extras", []) or []:
        if x.get("items"):
            flow += section(x.get("heading", "")) + [bullets(x["items"])]

    SimpleDocTemplate(str(path), pagesize=A4, leftMargin=14 * mm, rightMargin=14 * mm,
                      topMargin=12 * mm, bottomMargin=12 * mm, title=f"{r.get('name', '')} Resume").build(flow)


def render_docx(r: dict, path: Path) -> None:
    import docx
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.shared import Pt

    d = docx.Document()
    d.styles["Normal"].font.name = "Calibri"
    d.styles["Normal"].font.size = Pt(10.5)
    p = d.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = p.add_run(r.get("name", ""))
    run.bold, run.font.size = True, Pt(18)
    d.add_paragraph("  |  ".join(r.get("contact", []))).alignment = WD_ALIGN_PARAGRAPH.CENTER

    def h(t):
        d.add_heading(t, level=2)

    if r.get("summary"):
        h("Summary"); d.add_paragraph(r["summary"])
    if r.get("skills"):
        h("Skills")
        for s in r["skills"]:
            p = d.add_paragraph(); p.add_run(s.get("category", "") + ": ").bold = True
            p.add_run(", ".join(s.get("items", [])))
    if r.get("experience"):
        h("Experience")
        for x in r["experience"]:
            p = d.add_paragraph(); p.add_run(f"{x.get('title', '')}, {x.get('company', '')}").bold = True
            p.add_run("  —  " + " · ".join(v for v in [x.get("location"), x.get("dates")] if v))
            for b in x.get("bullets", []):
                d.add_paragraph(b, style="List Bullet")
    if r.get("projects"):
        h("Projects")
        for pr in r["projects"]:
            p = d.add_paragraph(); p.add_run(pr.get("name", "")).bold = True
            if pr.get("tech"):
                p.add_run(f"  ({pr['tech']})").italic = True
            for b in pr.get("bullets", []):
                d.add_paragraph(b, style="List Bullet")
    if r.get("education"):
        h("Education")
        for ed in r["education"]:
            p = d.add_paragraph(); p.add_run(f"{ed.get('degree', '')}, {ed.get('school', '')}").bold = True
            p.add_run(f"  —  {ed.get('dates', '')}")
            if ed.get("details"):
                d.add_paragraph(ed["details"])
    for x in r.get("extras", []) or []:
        if x.get("items"):
            h(x.get("heading", ""))
            for b in x["items"]:
                d.add_paragraph(b, style="List Bullet")
    d.save(str(path))


def write_outputs(r: dict, job: Job, out_dir: Path) -> tuple[Path, Path]:
    folder = out_dir / f"{slug(job.company)}__{slug(job.title)}"
    folder.mkdir(parents=True, exist_ok=True)
    base = f"{slug(r.get('name') or 'Resume')}_Resume"
    pdf, docx_path = folder / f"{base}.pdf", folder / f"{base}.docx"
    render_pdf(r, pdf)
    render_docx(r, docx_path)
    return pdf, docx_path
