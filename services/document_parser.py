"""Extract text from PDF, DOCX, and TXT uploads without OCR."""

from __future__ import annotations

from dataclasses import dataclass, field
from io import BytesIO
from pathlib import Path

from docx import Document
from pypdf import PdfReader
from pypdf.errors import PdfReadError

from services.errors import DocumentError

ALLOWED_EXTENSIONS = {".pdf", ".docx", ".txt"}


@dataclass
class ParsedBlock:
    text: str
    page: int | None = None
    paragraph: int | None = None
    section: str | None = None


@dataclass
class ParsedDocument:
    text: str
    blocks: list[ParsedBlock] = field(default_factory=list)
    page_count: int | None = None
    extension: str = ""


def extension_of(filename: str) -> str:
    return Path(filename or "").suffix.lower()


def validate_filename(filename: str) -> str:
    name = Path(filename or "").name
    if not name or name in {".", ".."} or "/" in (filename or "") or "\\" in (filename or ""):
        raise DocumentError("The file name is not valid.")
    ext = extension_of(name)
    if ext not in ALLOWED_EXTENSIONS:
        raise DocumentError("Upload a PDF, DOCX, or TXT file. Other formats are unsupported.")
    return ext


def parse_bytes(data: bytes, filename: str, *, max_bytes: int | None = None) -> ParsedDocument:
    if max_bytes is not None and len(data) > max_bytes:
        raise DocumentError(f"The file exceeds the {max_bytes / (1024 * 1024):g} MB upload limit.", status_code=413)
    if not data:
        raise DocumentError("The file is empty.")
    ext = validate_filename(filename)
    if ext == ".pdf":
        parsed = _parse_pdf(data)
    elif ext == ".docx":
        parsed = _parse_docx(data)
    else:
        parsed = _parse_txt(data)
    parsed.extension = ext
    if not parsed.text.strip():
        raise DocumentError(
            "No extractable text was found. The file may be scanned, empty, or image-only. OCR is not available."
        )
    return parsed


def _parse_pdf(data: bytes) -> ParsedDocument:
    if not data.startswith(b"%PDF"):
        raise DocumentError("This PDF is malformed or is not a PDF file.")
    try:
        reader = PdfReader(BytesIO(data))
        if reader.is_encrypted:
            raise DocumentError("This PDF is encrypted. Jurisavya AI does not bypass document encryption.")
        blocks: list[ParsedBlock] = []
        page_count = len(reader.pages)
        for page_number, page in enumerate(reader.pages, start=1):
            raw = page.extract_text() or ""
            paragraph = 0
            for line in _pdf_lines(raw):
                paragraph += 1
                blocks.append(ParsedBlock(text=line, page=page_number, paragraph=paragraph))
    except DocumentError:
        raise
    except PdfReadError as exc:
        raise DocumentError("This PDF is malformed and could not be read.") from exc
    except Exception as exc:
        raise DocumentError("This PDF is malformed and could not be read.") from exc
    return ParsedDocument(text="\n".join(block.text for block in blocks), blocks=blocks, page_count=page_count)


def _pdf_lines(raw: str) -> list[str]:
    text = raw.replace("\r", "\n")
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    if len(lines) >= 3:
        return lines
    # Some extractors flatten a page into one string. Split before section headings
    # so later pages still keep clause boundaries.
    import re

    parts = re.split(r"(?=Section\s+\d+)", re.sub(r"\s+", " ", text).strip())
    return [part.strip() for part in parts if part.strip()]


def _parse_docx(data: bytes) -> ParsedDocument:
    if not data.startswith(b"PK"):
        raise DocumentError("This DOCX file is malformed or is not a Word document.")
    try:
        document = Document(BytesIO(data))
    except Exception as exc:
        raise DocumentError("This DOCX file is malformed and could not be read.") from exc
    blocks: list[ParsedBlock] = []
    paragraph_number = 0
    for paragraph in document.paragraphs:
        text = paragraph.text.strip()
        if not text:
            continue
        paragraph_number += 1
        blocks.append(ParsedBlock(text=text, paragraph=paragraph_number))
    for table in document.tables:
        for row in table.rows:
            for cell in row.cells:
                text = cell.text.strip()
                if not text:
                    continue
                paragraph_number += 1
                blocks.append(ParsedBlock(text=text, paragraph=paragraph_number))
    return ParsedDocument(text="\n".join(block.text for block in blocks), blocks=blocks, page_count=None)


def _parse_txt(data: bytes) -> ParsedDocument:
    try:
        raw = data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise DocumentError("This TXT file is not valid UTF-8 text.") from exc
    if "\x00" in raw:
        raise DocumentError("This TXT file looks binary or malformed.")
    blocks: list[ParsedBlock] = []
    paragraph_number = 0
    for line in raw.splitlines():
        text = line.strip()
        if not text:
            continue
        paragraph_number += 1
        blocks.append(ParsedBlock(text=text, paragraph=paragraph_number))
    return ParsedDocument(text="\n".join(block.text for block in blocks), blocks=blocks, page_count=None)
