"""Reads the master resume (PDF, DOCX, TXT/MD or LaTeX) as plain text."""
from __future__ import annotations

import re
from pathlib import Path


def read_resume(path: Path) -> str:
    if not path.exists():
        raise SystemExit(f"Resume not found at {path}. Set `resume:` in config.yaml.")
    suffix = path.suffix.lower()
    if suffix == ".pdf":
        from pypdf import PdfReader

        text = "\n".join(page.extract_text() or "" for page in PdfReader(str(path)).pages)
    elif suffix == ".docx":
        import docx

        d = docx.Document(str(path))
        text = "\n".join(p.text for p in d.paragraphs)
        for table in d.tables:
            for row in table.rows:
                text += "\n" + " | ".join(c.text for c in row.cells)
    elif suffix == ".tex":
        text = _strip_latex(path.read_text(errors="ignore"))
    else:
        text = path.read_text(errors="ignore")
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    if len(text) < 200:
        raise SystemExit("Could not read much text from the resume. If it is a scanned PDF, export it as DOCX or text.")
    return text


def _strip_latex(src: str) -> str:
    src = re.sub(r"(?<!\\)%.*", "", src)
    src = re.sub(r"\\(begin|end)\{[^}]*\}", "", src)
    src = re.sub(r"\\[a-zA-Z]+\*?(\[[^\]]*\])?", " ", src)
    return re.sub(r"[{}]", "", src)
