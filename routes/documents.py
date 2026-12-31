"""Document library routes. Uploads and deletes are rejected in hosted mode."""

from fastapi import APIRouter, Depends, File, UploadFile

from routes.deps import get_ctx
from services.chat_service import SUGGESTED_QUESTIONS, clean_id
from services.errors import DocumentNotFound, WriteNotAllowed
from services.ingest import ingest_bytes

router = APIRouter(prefix="/api/documents", tags=["documents"])


def require_writes(ctx) -> None:
    if ctx.settings.hosted or not ctx.repo.writes_enabled:
        raise WriteNotAllowed()


@router.get("")
def list_documents(ctx=Depends(get_ctx)):
    return {"documents": [_public(document) for document in ctx.repo.list_documents()], "uploads_enabled": ctx.settings.uploads_enabled}


@router.post("/upload")
async def upload_document(ctx=Depends(get_ctx), file: UploadFile = File(...)):
    require_writes(ctx)
    filename = file.filename or "upload.txt"
    data = await file.read()
    document, duplicate = ingest_bytes(ctx.repo, ctx.settings, data=data, filename=filename)
    return {"document": _public(document), "duplicate": duplicate}


@router.get("/{document_id}")
def get_document(document_id: str, ctx=Depends(get_ctx)):
    document_id = clean_id(document_id)
    document = ctx.repo.get_document(document_id)
    if document is None:
        raise DocumentNotFound()
    chunks = ctx.repo.get_chunks(document_id)
    return {
        "document": _public(document, include_text=True),
        "chunks": [_public_chunk(chunk) for chunk in chunks],
        "suggested_questions": SUGGESTED_QUESTIONS,
    }


@router.delete("/{document_id}")
def delete_document(document_id: str, ctx=Depends(get_ctx)):
    require_writes(ctx)
    document_id = clean_id(document_id)
    if not ctx.repo.delete_document(document_id):
        raise DocumentNotFound()
    return {"deleted": True, "id": document_id}


def _public(document: dict, *, include_text: bool = False) -> dict:
    payload = {
        "id": document["id"],
        "filename": document["filename"],
        "file_ext": document["file_ext"],
        "content_hash": document["content_hash"],
        "byte_size": document["byte_size"],
        "status": document["status"],
        "preview": document.get("preview"),
        "page_count": document.get("page_count"),
        "synthetic": bool(document.get("synthetic")),
        "source": document.get("source"),
        "created_at": document.get("created_at"),
        "updated_at": document.get("updated_at"),
    }
    if include_text:
        payload["text"] = document.get("full_text")
    return payload


def _public_chunk(chunk: dict) -> dict:
    return {
        "id": chunk["id"],
        "chunk_index": chunk["chunk_index"],
        "page": chunk.get("page_number"),
        "paragraph": chunk.get("paragraph_number"),
        "section": chunk.get("section_label"),
        "word_count": chunk["word_count"],
        "text": chunk["text"],
    }
