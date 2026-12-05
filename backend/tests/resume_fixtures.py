"""Synthetic resume files and a matching extraction, shared by unit and integration tests.

The candidate is fictional.
"""

import io

from docx import Document

from app.schemas.resume import (
    ResumeExtraction,
    XEducation,
    XExperience,
    XPersonal,
    XProject,
    XSkill,
)

RESUME_LINES = [
    "Riya Sharma",
    "riya.sharma@example.com | +91 90000 12345 | Pune, India",
    "github.com/riya-example",
    "SUMMARY",
    "Final-year computer science student building retrieval-augmented generation systems.",
    "EDUCATION",
    "B.Tech in Computer Science, Example Institute of Technology, 2022 - 2026, CGPA 8.6",
    "EXPERIENCE",
    "Machine Learning Intern, Acme Analytics, May 2025 - July 2025",
    "- Built a RAG chatbot over 2,000 support documents using LangChain and FAISS",
    "- Reduced average answer latency by 30% with response caching",
    "PROJECTS",
    "PDF Assistant: question answering over uploaded PDFs with FastAPI and Groq.",
    "SKILLS",
    "Python, SQL, PyTorch, LangChain, FastAPI, Docker, Git",
]
RESUME_TEXT = "\n".join(RESUME_LINES)


def docx_bytes(lines: list[str] = RESUME_LINES) -> bytes:
    doc = Document()
    for line in lines:
        doc.add_paragraph(line)
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def pdf_bytes(lines: list[str] = RESUME_LINES) -> bytes:
    """A minimal valid single-page PDF with one text line per entry (Helvetica)."""

    def esc(s: str) -> str:
        return s.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")

    ops = ["BT", "/F1 10 Tf", "12 TL", "40 800 Td"]
    for line in lines:
        ops += [f"({esc(line)}) Tj", "T*"]
    ops.append("ET")
    stream = "\n".join(ops).encode("latin-1")
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] "
        b"/Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"\nendstream",
    ]
    out = io.BytesIO()
    out.write(b"%PDF-1.4\n")
    offsets = []
    for i, body in enumerate(objects, start=1):
        offsets.append(out.tell())
        out.write(f"{i} 0 obj\n".encode() + body + b"\nendobj\n")
    xref = out.tell()
    out.write(f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode())
    for off in offsets:
        out.write(f"{off:010d} 00000 n \n".encode())
    out.write(
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    )
    return out.getvalue()


INVENTED_BULLET = "Increased model accuracy by 45% using Kubernetes"


def extraction(*, with_invention: bool = True) -> ResumeExtraction:
    bullets = [
        "Built a RAG chatbot over 2,000 support documents using LangChain and FAISS",
        "Reduced average answer latency by 30% with response caching",
    ]
    if with_invention:
        bullets.append(INVENTED_BULLET)
    return ResumeExtraction(
        personal=XPersonal(
            full_name="Riya Sharma",
            email="riya.sharma@example.com",
            phone="+91 90000 12345",
            location="Pune, India",
            linkedin_url=None,
            github_url="github.com/riya-example",
            portfolio_url=None,
        ),
        summary=(
            "Final-year computer science student building retrieval-augmented generation systems."
        ),
        education=[
            XEducation(
                degree="B.Tech",
                branch="Computer Science",
                institution="Example Institute of Technology",
                start_year=2022,
                graduation_year=2026,
                grade=8.6,
                grade_scale=10,
            )
        ],
        experience=[
            XExperience(
                role="Machine Learning Intern",
                organization="Acme Analytics",
                employment_type=None,  # the resume never states it; guessing would be flagged
                start_date="May 2025",
                end_date="July 2025",
                bullets=bullets,
            )
        ],
        projects=[
            XProject(
                name="PDF Assistant",
                description="question answering over uploaded PDFs with FastAPI and Groq.",
                technologies=["FastAPI", "Groq"],
                repository_url=None,
                demo_url=None,
                outcomes=[],
            )
        ],
        skills=[
            XSkill(name=n, category=c)  # type: ignore[arg-type]
            for n, c in [
                ("Python", "programming_languages"),
                ("SQL", "programming_languages"),
                ("PyTorch", "ai_ml"),
                ("LangChain", "genai_agentic_ai"),
                ("FastAPI", "web_backend"),
                ("Docker", "tools"),
                ("Git", "tools"),
            ]
        ],
        certifications=[],
        achievements=[],
    )
