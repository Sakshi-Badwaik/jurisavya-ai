"""Semantic index status and controlled re-indexing. Writes are local-only."""

import uuid

from fastapi import APIRouter, Depends

from routes.deps import get_ctx
from routes.documents import require_writes
from services import observability
from services.chat_service import clean_id
from services.embeddings import ensure_index, index_status, profile, rebuild_index
from services.errors import DocumentError, DocumentNotFound, GatewayError

router = APIRouter(prefix="/api", tags=["index"])


@router.get("/index")
def list_index(ctx=Depends(get_ctx)):
    documents = []
    for document in ctx.repo.list_documents():
        chunks = ctx.repo.get_chunks(document["id"])
        status = index_status(ctx.repo, ctx.settings, document["id"], chunks)
        status["filename"] = document["filename"]
        documents.append(status)
    return {
        "ai_enabled": ctx.settings.ai_enabled and bool(ctx.settings.gemini_api_key),
        "profile": profile(ctx.settings),
        "documents": documents,
        "note": "Indexing sends each chunk to the embedding model once. Vectors are cached in SQLite.",
    }


@router.get("/documents/{document_id}/index")
def get_index(document_id: str, ctx=Depends(get_ctx)):
    document_id, chunks = _load(ctx, document_id)
    return index_status(ctx.repo, ctx.settings, document_id, chunks)


@router.post("/documents/{document_id}/index")
def build_index(document_id: str, force: bool = False, ctx=Depends(get_ctx)):
    require_writes(ctx)
    if not (ctx.settings.ai_enabled and ctx.settings.gemini_api_key):
        raise DocumentError("Gemini embeddings are not configured, so there is nothing to index.", status_code=409)
    document_id, chunks = _load(ctx, document_id)
    current = profile(ctx.settings)
    with observability.collect() as events:
        try:
            if force:
                created = rebuild_index(ctx.repo, ctx.gateway, ctx.settings, chunks, document_id)
                removed = 0
            else:
                _vectors, created = ensure_index(ctx.repo, ctx.gateway, ctx.settings, chunks, document_id)
                removed = ctx.repo.delete_stale_embeddings(
                    document_id, current["model"], current["dimensions"], current["input_format"]
                )
            error = None
        except GatewayError as exc:
            created, removed, error = 0, 0, str(exc)
    ctx.repo.add_ai_events(events, source="index", request_id=str(uuid.uuid4()), document_id=document_id)
    status = index_status(ctx.repo, ctx.settings, document_id, chunks)
    status.update(
        {
            "embedded_now": created,
            "stale_removed": removed,
            "forced": force,
            "error": error,
            "ai_usage": observability.summarize(events),
        }
    )
    return status


def _load(ctx, document_id: str):
    document_id = clean_id(document_id)
    if ctx.repo.get_document(document_id) is None:
        raise DocumentNotFound()
    return document_id, ctx.repo.get_chunks(document_id)
