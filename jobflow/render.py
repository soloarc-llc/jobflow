"""
Render a tailored resume JSON to PDF.

Deliberately plain. ATS parsers are not browsers: multi-column layouts get read
in the wrong order, text inside tables gets dropped, icons and graphics become
nothing, and non-standard fonts can produce garbage on extraction. So this is
single-column, Helvetica, real text, no tables, no images, no header/footer
frames. It will look boring. It will also parse correctly, which is the job.
"""

import re
from pathlib import Path

from reportlab.lib.enums import TA_JUSTIFY
from reportlab.lib.pagesizes import LETTER
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.platypus import (HRFlowable, ListFlowable, ListItem, Paragraph,
                               SimpleDocTemplate, Spacer)

_SAFE = re.compile(r"[^\x20-\x7E\n]")


def _t(s) -> str:
    """Strip non-ASCII (smart quotes, em dashes, emoji) — ATS parsers mangle them."""
    if not s:
        return ""
    s = (str(s)
         .replace("\u2019", "'").replace("\u2018", "'")
         .replace("\u201c", '"').replace("\u201d", '"')
         .replace("\u2014", "-").replace("\u2013", "-")
         .replace("\u2022", "").replace("\u00a0", " "))
    s = _SAFE.sub("", s)
    return (s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")).strip()


def _styles():
    base = getSampleStyleSheet()
    return {
        "name": ParagraphStyle("name", parent=base["Normal"], fontName="Helvetica-Bold",
                               fontSize=16, leading=19, spaceAfter=2),
        "contact": ParagraphStyle("contact", parent=base["Normal"], fontName="Helvetica",
                                  fontSize=9.5, leading=12, spaceAfter=8),
        "section": ParagraphStyle("section", parent=base["Normal"], fontName="Helvetica-Bold",
                                  fontSize=11, leading=13, spaceBefore=10, spaceAfter=3),
        "role": ParagraphStyle("role", parent=base["Normal"], fontName="Helvetica-Bold",
                               fontSize=10, leading=12.5, spaceBefore=5),
        "meta": ParagraphStyle("meta", parent=base["Normal"], fontName="Helvetica-Oblique",
                               fontSize=9, leading=11.5, spaceAfter=2),
        "body": ParagraphStyle("body", parent=base["Normal"], fontName="Helvetica",
                               fontSize=9.5, leading=12.5, alignment=TA_JUSTIFY),
        "bullet": ParagraphStyle("bullet", parent=base["Normal"], fontName="Helvetica",
                                 fontSize=9.5, leading=12.5),
    }


def _bullets(items, st):
    return ListFlowable(
        [ListItem(Paragraph(_t(b), st["bullet"]), leftIndent=14)
         for b in items if b],
        bulletType="bullet", start="-", leftIndent=14,
        bulletFontName="Helvetica", bulletFontSize=9.5,
        spaceBefore=1, spaceAfter=0,
    )


def _rule():
    return HRFlowable(width="100%", thickness=0.6, color="#000000",
                      spaceBefore=1, spaceAfter=4)


def render_resume(data: dict, out_path: str) -> str:
    st = _styles()
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)

    doc = SimpleDocTemplate(
        str(out), pagesize=LETTER,
        leftMargin=0.7 * inch, rightMargin=0.7 * inch,
        topMargin=0.55 * inch, bottomMargin=0.55 * inch,
        title=_t(data.get("contact", {}).get("name", "Resume")), author="",
    )

    c = data.get("contact", {})
    story = [Paragraph(_t(c.get("name", "")), st["name"])]

    line = " | ".join(filter(None, [
        _t(c.get("location")), _t(c.get("phone")), _t(c.get("email")),
        _t(c.get("linkedin")), _t(c.get("github")), _t(c.get("website")),
    ]))
    if line:
        story.append(Paragraph(line, st["contact"]))

    if data.get("summary"):
        story += [Paragraph("SUMMARY", st["section"]), _rule(),
                  Paragraph(_t(data["summary"]), st["body"])]

    if data.get("skills"):
        story += [Paragraph("SKILLS", st["section"]), _rule(),
                  Paragraph(", ".join(_t(s) for s in data["skills"]), st["body"])]

    if data.get("experience"):
        story += [Paragraph("EXPERIENCE", st["section"]), _rule()]
        for e in data["experience"]:
            story.append(Paragraph(
                f"{_t(e.get('title'))}, {_t(e.get('company'))}", st["role"]))
            meta = " | ".join(filter(None, [
                _t(e.get("location")),
                f"{_t(e.get('start'))} - {_t(e.get('end') or 'Present')}",
            ]))
            if meta.strip(" |"):
                story.append(Paragraph(meta, st["meta"]))
            if e.get("bullets"):
                story.append(_bullets(e["bullets"], st))

    if data.get("projects"):
        story += [Paragraph("PROJECTS", st["section"]), _rule()]
        for p in data["projects"]:
            story.append(Paragraph(_t(p.get("name")), st["role"]))
            if p.get("bullets"):
                story.append(_bullets(p["bullets"], st))

    if data.get("education"):
        story += [Paragraph("EDUCATION", st["section"]), _rule()]
        for e in data["education"]:
            deg = ", ".join(filter(None, [_t(e.get("degree")), _t(e.get("field"))]))
            story.append(Paragraph(f"{deg} - {_t(e.get('institution'))}", st["role"]))
            meta = " | ".join(filter(None, [_t(e.get("year")), _t(e.get("detail"))]))
            if meta.strip(" |"):
                story.append(Paragraph(meta, st["meta"]))

    doc.build(story)
    return str(out)


def render_cover_letter(text: str, contact: dict, job: dict, out_path: str) -> str:
    st = _styles()
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    doc = SimpleDocTemplate(str(out), pagesize=LETTER,
                            leftMargin=0.9 * inch, rightMargin=0.9 * inch,
                            topMargin=0.8 * inch, bottomMargin=0.8 * inch)

    story = [Paragraph(_t(contact.get("name", "")), st["name"])]
    line = " | ".join(filter(None, [_t(contact.get("email")), _t(contact.get("phone")),
                                    _t(contact.get("linkedin"))]))
    if line:
        story.append(Paragraph(line, st["contact"]))
    story.append(Spacer(1, 10))
    story.append(Paragraph(f"{_t(job.get('company'))} - {_t(job.get('title'))}", st["role"]))
    story.append(Spacer(1, 8))
    for para in text.split("\n\n"):
        if para.strip():
            story.append(Paragraph(_t(para), st["body"]))
            story.append(Spacer(1, 7))
    doc.build(story)
    return str(out)
