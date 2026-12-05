"""Identify uploaded resume files by content and extract their text."""

import io
import re
import zipfile
from enum import StrEnum

from docx import Document
from pypdf import PdfReader
from pypdf.errors import PdfReadError

MAX_PAGES = 10
MAX_TEXT_CHARS = 60_000
MIN_TEXT_CHARS = 200


class ResumeFormat(StrEnum):
    PDF = "application/pdf"
    DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


class UnsupportedFileError(ValueError):
    """The file is not a readable PDF/DOCX resume. The message is safe to show the user."""


def sniff_format(data: bytes) -> ResumeFormat:
    """Decide the format from the bytes, never from the filename or the client's MIME type."""
    if data.startswith(b"%PDF-"):
        return ResumeFormat.PDF
    if data.startswith(b"PK\x03\x04"):
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as zf:
                names = set(zf.namelist())
                total = sum(i.file_size for i in zf.infolist())
        except zipfile.BadZipFile as exc:
            raise UnsupportedFileError("The file is a damaged ZIP/DOCX archive.") from exc
        if total > 50 * 1024 * 1024:
            raise UnsupportedFileError("The DOCX file expands to an unreasonable size.")
        if "word/document.xml" in names:
            return ResumeFormat.DOCX
    raise UnsupportedFileError("Only PDF and DOCX resumes are supported.")


def _clean(text: str) -> str:
    text = text.replace("\x00", "")
    text = re.sub(r"[ \t ]+", " ", text)
    text = re.sub(r"\n\s*\n\s*\n+", "\n\n", text)
    return text.strip()


def _pdf_text(data: bytes) -> str:
    try:
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted:
            raise UnsupportedFileError("The PDF is password-protected. Upload an unlocked copy.")
        if len(reader.pages) > MAX_PAGES:
            raise UnsupportedFileError(f"The PDF has more than {MAX_PAGES} pages.")
        return "\n".join(page.extract_text() or "" for page in reader.pages)
    except PdfReadError as exc:
        raise UnsupportedFileError("The PDF could not be read; it may be damaged.") from exc


def _docx_text(data: bytes) -> str:
    try:
        doc = Document(io.BytesIO(data))
    except Exception as exc:  # python-docx raises several unrelated types on bad input
        raise UnsupportedFileError("The DOCX file could not be read; it may be damaged.") from exc
    lines = [p.text for p in doc.paragraphs]
    for table in doc.tables:
        for row in table.rows:
            lines.append(" | ".join(cell.text for cell in row.cells))
    return "\n".join(lines)


def extract_text(data: bytes) -> tuple[ResumeFormat, str]:
    fmt = sniff_format(data)
    text = _clean(_pdf_text(data) if fmt is ResumeFormat.PDF else _docx_text(data))
    if len(text) < MIN_TEXT_CHARS:
        raise UnsupportedFileError(
            "Almost no text could be read from this file. Scanned (image-only) resumes are not "
            "supported yet; upload a PDF exported from a word processor, or a DOCX."
        )
    if len(text) > MAX_TEXT_CHARS:
        raise UnsupportedFileError("The resume text is too long (over 60,000 characters).")
    return fmt, text
