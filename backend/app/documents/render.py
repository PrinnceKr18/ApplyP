"""Rendering approved documents to PDF and DOCX.

One ATS-friendly layout: a single column, standard section headings, plain bullets, no tables,
images or text boxes. The candidate's name and contact details are added here, from the
decrypted profile, and never stored with the document or sent to an LLM.
"""

import io
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape

from docx import Document as DocxDocument
from docx.shared import Pt
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import ListFlowable, ListItem, Paragraph, SimpleDocTemplate, Spacer

_FONT_CANDIDATES = (
    ("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"),  # noqa: E501
    ("C:/Windows/Fonts/arial.ttf", "C:/Windows/Fonts/arialbd.ttf"),
)  # fmt: skip


@dataclass(frozen=True)
class Header:
    name: str
    email: str = ""
    phone: str = ""
    location: str = ""
    links: tuple[str, ...] = ()

    def contact_line(self) -> str:
        return " | ".join(x for x in (self.location, self.phone, self.email, *self.links) if x)


def _fonts() -> tuple[str, str]:
    """A Unicode TrueType font if one is installed (Indian names, ₹, curly quotes), else
    Helvetica, whose text is reduced to Latin-1."""
    for regular, bold in _FONT_CANDIDATES:
        if Path(regular).exists() and Path(bold).exists():
            if "ApplyP" not in pdfmetrics.getRegisteredFontNames():
                pdfmetrics.registerFont(TTFont("ApplyP", regular))
                pdfmetrics.registerFont(TTFont("ApplyP-Bold", bold))
            return "ApplyP", "ApplyP-Bold"
    return "Helvetica", "Helvetica-Bold"


def _latin1(text: str) -> str:
    table = {
        "‘": "'",
        "’": "'",
        "“": '"',
        "”": '"',
        "–": "-",
        "—": "-",
        "•": "-",
        "₹": "Rs.",
        "…": "...",
    }
    for a, b in table.items():
        text = text.replace(a, b)
    return text.encode("latin-1", "replace").decode("latin-1")


def _dates(start: str, end: str) -> str:
    if not start and not end:
        return ""
    end = "Present" if end.strip().lower() == "present" else end
    return f"{start} – {end}".strip(" –") if start else end


# ---------- shared structure ----------


def _resume_blocks(content: dict[str, Any]) -> list[tuple[str, Any]]:
    """The resume as (kind, value) blocks: heading, para, entry (title, meta), bullets."""
    blocks: list[tuple[str, Any]] = []
    if content.get("summary"):
        blocks += [
            ("heading", "Summary"),
            ("para", " ".join(s["text"] for s in content["summary"])),
        ]
    if content.get("skills"):
        blocks += [("heading", "Skills"), ("para", ", ".join(content["skills"]))]
    if content.get("experience"):
        blocks.append(("heading", "Experience"))
        for e in content["experience"]:
            title = e["role"] + (f", {e['organization']}" if e.get("organization") else "")
            blocks.append(
                ("entry", (title, _dates(e.get("start_date", ""), e.get("end_date", ""))))
            )
            blocks.append(("bullets", [line["text"] for line in e["lines"]]))
    if content.get("projects"):
        blocks.append(("heading", "Projects"))
        for p in content["projects"]:
            tech = ", ".join(p.get("technologies") or [])
            blocks.append(("entry", (p["name"], tech)))
            links = " | ".join(x for x in (p.get("repository_url"), p.get("demo_url")) if x)
            lines = [line["text"] for line in p["lines"]] + ([links] if links else [])
            blocks.append(("bullets", lines))
    if content.get("education"):
        blocks.append(("heading", "Education"))
        for ed in content["education"]:
            title = ed["degree"] + (f" in {ed['branch']}" if ed.get("branch") else "")
            meta = " | ".join(
                x
                for x in (
                    ed.get("institution", ""),
                    str(ed["graduation_year"]) if ed.get("graduation_year") else "",
                    f"CGPA {ed['cgpa']:g}/10" if ed.get("cgpa") is not None else "",
                )
                if x
            )
            blocks.append(("entry", (title, meta)))
    if content.get("certifications"):
        blocks.append(("heading", "Certifications"))
        blocks.append(
            (
                "bullets",
                [
                    c["name"]
                    + (f", {c['issuer']}" if c.get("issuer") else "")
                    + (f" ({c['year']})" if c.get("year") else "")
                    for c in content["certifications"]
                ],
            )
        )
    if content.get("achievements"):
        blocks.append(("heading", "Achievements"))
        blocks.append(
            (
                "bullets",
                [
                    a["text"] + (f" ({a['year']})" if a.get("year") else "")
                    for a in content["achievements"]
                ],
            )
        )
    return blocks


def _letter_blocks(content: dict[str, Any], header: Header) -> list[tuple[str, Any]]:
    blocks: list[tuple[str, Any]] = [
        ("para", date.today().strftime("%d %B %Y")),
        ("para", content["greeting"]),
    ]
    for paragraph in content["paragraphs"]:
        blocks.append(("para", " ".join(s["text"] for s in paragraph)))
    blocks += [("para", content["closing"]), ("para", header.name)]
    return blocks


# ---------- PDF ----------


def _pdf(blocks: list[tuple[str, Any]], header: Header, title: str) -> bytes:
    regular, bold = _fonts()
    clean = (lambda s: s) if regular == "ApplyP" else _latin1

    def p(text: str, style: ParagraphStyle) -> Paragraph:
        return Paragraph(escape(clean(text)), style)

    base = ParagraphStyle("base", fontName=regular, fontSize=10, leading=13.5, spaceAfter=4)
    name = ParagraphStyle(
        "name", parent=base, fontName=bold, fontSize=17, leading=21, alignment=TA_CENTER
    )
    contact = ParagraphStyle("contact", parent=base, fontSize=9, alignment=TA_CENTER, spaceAfter=8)
    heading = ParagraphStyle(
        "heading", parent=base, fontName=bold, fontSize=11.5, spaceBefore=8, spaceAfter=3
    )
    entry = ParagraphStyle("entry", parent=base, fontName=bold, spaceAfter=1)
    meta = ParagraphStyle("meta", parent=base, fontSize=9, textColor="#444444", spaceAfter=2)

    story: list[Any] = [p(header.name, name)]
    if header.contact_line():
        story.append(p(header.contact_line(), contact))
    for kind, value in blocks:
        if kind == "heading":
            story.append(p(value.upper(), heading))
        elif kind == "para":
            story.append(p(value, base))
        elif kind == "entry":
            story.append(p(value[0], entry))
            if value[1]:
                story.append(p(value[1], meta))
        elif kind == "bullets":
            story.append(
                ListFlowable(
                    [ListItem(p(t, base), leftIndent=10) for t in value],
                    bulletType="bullet",
                    start="-",
                    leftIndent=10,
                    bulletFontName=regular,
                )
            )
            story.append(Spacer(1, 2))
    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf, pagesize=A4, leftMargin=18 * mm, rightMargin=18 * mm, topMargin=15 * mm,
        bottomMargin=15 * mm, title=clean(title), author=clean(header.name),
        # Byte-identical output for the same content (no timestamps or random ids): the
        # submit run re-renders the approved files and must match the approved hash.
        invariant=1,
    )  # fmt: skip
    doc.build(story)
    return buf.getvalue()


# ---------- DOCX ----------


def _docx(blocks: list[tuple[str, Any]], header: Header, title: str) -> bytes:
    doc = DocxDocument()
    doc.core_properties.title = title
    doc.core_properties.author = header.name
    style = doc.styles["Normal"]
    style.font.name = "Calibri"
    style.font.size = Pt(10.5)
    doc.add_heading(header.name, level=0)
    if header.contact_line():
        doc.add_paragraph(header.contact_line())
    for kind, value in blocks:
        if kind == "heading":
            doc.add_heading(value, level=1)
        elif kind == "para":
            doc.add_paragraph(value)
        elif kind == "entry":
            para = doc.add_paragraph()
            para.add_run(value[0]).bold = True
            if value[1]:
                para.add_run(f"\n{value[1]}")
        elif kind == "bullets":
            for t in value:
                doc.add_paragraph(t, style="List Bullet")
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def render(kind: str, content: dict[str, Any], header: Header, fmt: str, title: str) -> bytes:
    blocks = _resume_blocks(content) if kind == "resume" else _letter_blocks(content, header)
    if fmt == "pdf":
        return _pdf(blocks, header, title)
    if fmt == "docx":
        return _docx(blocks, header, title)
    raise ValueError(f"unknown format {fmt}")
