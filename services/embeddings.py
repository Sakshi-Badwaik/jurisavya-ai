"""Cloud embedding index cached in SQLite, and exact cosine ranking. Lexical search does not use this module.

Each chunk gets its own embedding request. A cached vector is reused only when the
model, dimensions, input format, and chunk text hash all still match.
"""

from __future__ import annotations

import math

import numpy as np

from services.errors import GatewayError, WriteNotAllowed
from services.llm_gateway import embedding_input_format


def check_dimensions(vector: list[float], expected: int) -> None:
    if len(vector) != expected:
        raise GatewayError(
            f"Embedding dimensions are incompatible. Expected {expected} and received {len(vector)}."
        )


def check_vector(vector: list[float], expected: int) -> None:
    check_dimensions(vector, expected)
    if not all(isinstance(value, (int, float)) and math.isfinite(value) for value in vector):
        raise GatewayError("The embedding contained a non-numeric value.")
    if not any(vector):
        raise GatewayError("The embedding was an all-zero vector.")


def cosine_similarity(left: list[float], right: list[float]) -> float:
    if len(left) != len(right):
        raise GatewayError("Embedding dimensions are incompatible between the document and the question.")
    array_left = np.asarray(left, dtype=float)
    array_right = np.asarray(right, dtype=float)
    denominator = float(np.linalg.norm(array_left) * np.linalg.norm(array_right))
    if denominator == 0:
        return -1.0
    return float(np.dot(array_left, array_right) / denominator)


def profile(settings) -> dict:
    model = settings.gemini_embedding_model
    return {
        "model": model,
        "dimensions": settings.embedding_dimensions,
        "input_format": embedding_input_format(model) if model else None,
    }


def chunk_title(chunk: dict) -> str | None:
    section = chunk.get("section_label")
    if not section:
        return None
    return section.split(":", 1)[1].strip() if ":" in section else section


def _row(chunk: dict, vector: list[float], current: dict) -> dict:
    return {
        "chunk_id": chunk["id"],
        "document_id": chunk["document_id"],
        "model": current["model"],
        "dimensions": current["dimensions"],
        "input_format": current["input_format"],
        "content_hash": chunk["content_hash"],
        "vector": vector,
    }


def _cached(repo, settings, document_id: str) -> dict[str, list[float]]:
    current = profile(settings)
    if not current["model"]:
        raise GatewayError("GEMINI_EMBEDDING_MODEL is not configured.")
    cached = repo.get_embeddings(document_id, current["model"], current["dimensions"], current["input_format"]) if repo else {}
    return {chunk_id: vector for chunk_id, vector in cached.items() if len(vector) == current["dimensions"]}


def ensure_index(repo, gateway, settings, chunks: list[dict], document_id: str) -> tuple[dict[str, list[float]], int]:
    """Embed only the chunks that are missing or stale. Returns vectors and the number of new embeddings.

    Each validated vector is saved as soon as it arrives, so a mid-run failure keeps the
    finished chunks and never touches the document or its chunks.
    """
    current = profile(settings)
    vectors = _cached(repo, settings, document_id)
    created = 0
    for chunk in chunks:
        if chunk["document_id"] != document_id:
            raise GatewayError("A chunk from another document was passed to the index.")
        if chunk["id"] in vectors:
            continue
        vector = gateway.embed_document(chunk["text"], title=chunk_title(chunk))
        check_vector(vector, current["dimensions"])
        if repo is not None and repo.writes_enabled:
            repo.save_embeddings([_row(chunk, vector, current)])
        vectors[chunk["id"]] = vector
        created += 1
    return vectors, created


def rebuild_index(repo, gateway, settings, chunks: list[dict], document_id: str) -> int:
    """Re-embed every chunk, then swap the whole index in one transaction."""
    if repo is None or not repo.writes_enabled:
        raise WriteNotAllowed("Re-indexing is disabled in the hosted portfolio demo.")
    current = profile(settings)
    if not current["model"]:
        raise GatewayError("GEMINI_EMBEDDING_MODEL is not configured.")
    rows = []
    for chunk in chunks:
        vector = gateway.embed_document(chunk["text"], title=chunk_title(chunk))
        check_vector(vector, current["dimensions"])
        rows.append(_row(chunk, vector, current))
    repo.replace_embeddings(document_id, rows)
    return len(rows)


def index_status(repo, settings, document_id: str, chunks: list[dict]) -> dict:
    current = profile(settings)
    total = len(chunks)
    stored = repo.count_embeddings(document_id) if repo is not None else 0
    fresh = len(_cached(repo, settings, document_id)) if current["model"] else 0
    if not (settings.ai_enabled and settings.gemini_api_key):
        status = "disabled"
    elif total and fresh >= total:
        status = "indexed"
    elif fresh:
        status = "partial"
    else:
        status = "not_indexed"
    return {
        "document_id": document_id,
        "status": status,
        "chunks": total,
        "indexed_chunks": min(fresh, total),
        "stale_vectors": max(0, stored - fresh),
        **current,
    }


def rank_chunks(chunks: list[dict], vectors: dict[str, list[float]], query_vector: list[float], top_k: int) -> list[tuple[float, dict]]:
    scored: list[tuple[float, dict]] = []
    for chunk in chunks:
        vector = vectors.get(chunk["id"])
        if vector is None:
            continue
        scored.append((cosine_similarity(query_vector, vector), chunk))
    scored.sort(key=lambda item: item[0], reverse=True)
    return scored[:top_k]


def estimate_generation_cost(settings, input_tokens: int | None, output_tokens: int | None) -> float | None:
    if settings.input_usd_per_million is None or settings.output_usd_per_million is None:
        return None
    if input_tokens is None or output_tokens is None:
        return None
    return (
        input_tokens / 1_000_000 * settings.input_usd_per_million
        + output_tokens / 1_000_000 * settings.output_usd_per_million
    )
