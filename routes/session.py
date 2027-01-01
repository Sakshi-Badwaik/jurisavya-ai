"""Session documents: parsed on upload, held in the browser, and sent back with each request.

Nothing here writes to disk or to shared server memory, so it works on stateless serverless
instances. Hosted uploads are rate limited and are not stored on the server.
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
import re
import uuid

from fastapi import APIRouter, Depends, File, Request, UploadFile
from pydantic import BaseModel, Field, field_validator, model_validator

from database.session_repository import SessionRepository
from routes.contracts import analysis_payload, risk_payload
from routes.chat import Turn
from routes.deps import client_host, get_ctx, get_route
from routes.documents import _public, _public_chunk
from services import rate_limit
from services.chat_service import ask
from services.knowledge import MAX_HISTORY_TURNS
from services.document_parser import validate_filename
from services.errors import DocumentError
from services.ingest import prepare_document
from services.textutil import utcnow

router = APIRouter(prefix="/api/session", tags=["session-documents"])

SESSION_ID = re.compile(r"^session-[0-9a-f-]{36}$")
MAX_CHUNKS = 1500
MAX_CHUNK_CHARS = 20000
MAX_TOTAL_CHARS = 1_500_000


class Locator(BaseModel):
    text: str = Field(max_length=MAX_CHUNK_CHARS)
    page: int | None = Field(default=None, ge=1, le=100000)
    paragraph: int | None = Field(default=None, ge=1, le=1000000)
    section: str | None = Field(default=None, max_length=300)


class SessionChunk(BaseModel):
    chunk_index: int = Field(ge=0, lt=MAX_CHUNKS)
    text: str = Field(min_length=1, max_length=MAX_CHUNK_CHARS)
    page: int | None = Field(default=None, ge=1, le=100000)
    paragraph: int | None = Field(default=None, ge=1, le=1000000)
    section: str | None = Field(default=None, max_length=300)
    locators: list[Locator] = Field(default_factory=list, max_length=400)


class SessionDocument(BaseModel):
    id: str
    filename: str = Field(min_length=1, max_length=255)
    chunks: list[SessionChunk] = Field(min_length=1, max_length=MAX_CHUNKS)

    @field_validator("id")
    @classmethod
    def _id(cls, value: str) -> str:
        if not SESSION_ID.fullmatch(value):
            raise ValueError("The session document id is not valid.")
        return value

    @field_validator("filename")
    @classmethod
    def _filename(cls, value: str) -> str:
        try:
            validate_filename(value)
        except DocumentError as exc:
            raise ValueError(str(exc)) from exc
        return value

    @model_validator(mode="after")
    def _bounds(self):
        if sum(len(chunk.text) for chunk in self.chunks) > MAX_TOTAL_CHARS:
            raise ValueError("The document text is too large.")
        if len({chunk.chunk_index for chunk in self.chunks}) != len(self.chunks):
            raise ValueError("Chunk indexes must be unique.")
        return self


class SessionChat(BaseModel):
    question: str = Field(min_length=1, max_length=4000)
    document: SessionDocument
    history: list[Turn] = Field(default_factory=list, max_length=MAX_HISTORY_TURNS)


class SessionAnalyze(BaseModel):
    document: SessionDocument


def _limit_upload(request: Request, ctx) -> None:
    """Per-instance cap on public parse requests. It does not replace a platform firewall."""
    if not ctx.settings.hosted:
        return
    rate_limit.check(
        "upload:" + rate_limit.client_id(request.headers, client_host(request)),
        ctx.settings.hosted_ai_requests_per_minute,
        message="Too many document uploads from this connection. Try again shortly.",
    )


@router.post("/documents/parse")
async def parse_document(request: Request, ctx=Depends(get_ctx), file: UploadFile = File(...)):
    """Validate and parse one file. The result is returned to the browser and not kept."""
    _limit_upload(request, ctx)
    limit = ctx.settings.max_upload_bytes
    data = await file.read(limit + 1)
    if len(data) > limit:
        raise DocumentError(f"The file exceeds the {limit // (1024 * 1024)} MB upload limit.", status_code=413)
    filename = file.filename or "upload.txt"
    document, chunks = prepare_document(
        data,
        filename,
        max_bytes=limit,
        chunk_words=ctx.settings.chunk_words,
        chunk_overlap=ctx.settings.chunk_overlap,
        document_id=f"session-{uuid.uuid4()}",
        source="session",
    )
    if not chunks:
        raise DocumentError("No readable text was found in this file.")
    public_chunks = [{**_public_chunk(chunk), "locators": chunk.get("locators") or []} for chunk in chunks]
    return {"document": _public(document, include_text=True), "chunks": public_chunks, "stored": False}


@router.post("/chat")
def session_chat(body: SessionChat, request: Request, ctx=Depends(get_ctx), route=Depends(get_route)):
    del request
    scoped = _scoped(ctx, body.document)
    return ask(scoped, body.question, body.document.id, None, route=route, history=[turn.model_dump() for turn in body.history])


@router.post("/analyze")
def session_analyze(body: SessionAnalyze, request: Request, ctx=Depends(get_ctx), route=Depends(get_route)):
    del request
    document, chunks = _rebuild(body.document)
    return analysis_payload(_scoped(ctx, body.document, (document, chunks)), document, chunks, route)


@router.post("/risks")
def session_risks(body: SessionAnalyze, request: Request, ctx=Depends(get_ctx)):
    del request
    document, chunks = _rebuild(body.document)
    return risk_payload(ctx, document, chunks)


def _scoped(ctx, payload: SessionDocument, rebuilt=None):
    document, chunks = rebuilt or _rebuild(payload)
    return dataclasses.replace(ctx, repo=SessionRepository(ctx.repo, document, chunks))


def _rebuild(payload: SessionDocument) -> tuple[dict, list[dict]]:
    """Recreate server-side chunk records. Hashes and counts are recomputed, never taken from the client."""
    now = utcnow()
    chunks = []
    for item in sorted(payload.chunks, key=lambda chunk: chunk.chunk_index):
        text = item.text.replace("\x00", "")
        locators = [locator.model_dump() for locator in item.locators] or [
            {"text": text, "page": item.page, "paragraph": item.paragraph, "section": item.section}
        ]
        chunks.append(
            {
                "id": f"{payload.id}_c{item.chunk_index}",
                "document_id": payload.id,
                "filename": payload.filename,
                "page_number": item.page,
                "paragraph_number": item.paragraph,
                "section_label": item.section,
                "chunk_index": item.chunk_index,
                "text": text,
                "content_hash": hashlib.sha256(text.encode("utf-8")).hexdigest(),
                "word_count": len(text.split()),
                "locators": locators,
                "locator_json": json.dumps(locators),
                "created_at": now,
            }
        )
    full_text = "\n\n".join(chunk["text"] for chunk in chunks)
    document = {
        "id": payload.id,
        "filename": payload.filename,
        "file_ext": validate_filename(payload.filename),
        "content_hash": hashlib.sha256(full_text.encode("utf-8")).hexdigest(),
        "byte_size": len(full_text.encode("utf-8")),
        "status": "processed",
        "preview": full_text[:1000],
        "full_text": full_text,
        "page_count": None,
        "synthetic": False,
        "source": "session",
        "created_at": now,
        "updated_at": now,
    }
    return document, chunks
