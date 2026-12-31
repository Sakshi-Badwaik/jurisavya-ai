"""Turn validated files into stored documents and chunks."""

from __future__ import annotations

import hashlib
import uuid

from services.chunking import build_chunks
from services.document_parser import parse_bytes
from services.textutil import utcnow


def prepare_document(
    data: bytes,
    filename: str,
    *,
    max_bytes: int | None,
    chunk_words: int,
    chunk_overlap: int,
    document_id: str | None = None,
    synthetic: bool = False,
    source: str = "upload",
    created_at: str | None = None,
) -> tuple[dict, list[dict]]:
    parsed = parse_bytes(data, filename, max_bytes=max_bytes)
    now = created_at or utcnow()
    doc_id = document_id or str(uuid.uuid4())
    chunks = build_chunks(
        parsed.blocks,
        document_id=doc_id,
        filename=filename,
        chunk_words=chunk_words,
        overlap=chunk_overlap,
    )
    document = {
        "id": doc_id,
        "filename": filename,
        "file_ext": parsed.extension,
        "content_hash": hashlib.sha256(data).hexdigest(),
        "byte_size": len(data),
        "status": "processed",
        "preview": parsed.text[:1000],
        "full_text": parsed.text,
        "page_count": parsed.page_count,
        "synthetic": synthetic,
        "source": source,
        "created_at": now,
        "updated_at": now,
    }
    return document, chunks


def ingest_bytes(
    repo,
    settings,
    *,
    data: bytes,
    filename: str,
    document_id: str | None = None,
    synthetic: bool = False,
    source: str = "upload",
    created_at: str | None = None,
) -> tuple[dict, bool]:
    content_hash = hashlib.sha256(data).hexdigest()
    existing = repo.find_by_hash(content_hash)
    if existing:
        return existing, True
    document, chunks = prepare_document(
        data,
        filename,
        max_bytes=settings.max_upload_bytes,
        chunk_words=settings.chunk_words,
        chunk_overlap=settings.chunk_overlap,
        document_id=document_id,
        synthetic=synthetic,
        source=source,
        created_at=created_at,
    )
    repo.save_document(document, chunks)
    stored = repo.get_document(document["id"]) or document
    return stored, False
