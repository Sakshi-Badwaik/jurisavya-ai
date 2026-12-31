"""Citation checks. A citation is kept only when its excerpt is real source text."""

from __future__ import annotations

from services.textutil import normalize_space


def locate_excerpt(chunk: dict, excerpt: str) -> dict | None:
    """Return a locator when `excerpt` is contained in this chunk."""
    if not excerpt or normalize_space(excerpt) not in normalize_space(chunk.get("text") or ""):
        return None
    for locator in chunk.get("locators") or []:
        if normalize_space(excerpt) in normalize_space(locator.get("text") or ""):
            return locator
    return {
        "text": excerpt,
        "page": chunk.get("page_number"),
        "paragraph": chunk.get("paragraph_number"),
        "section": chunk.get("section_label"),
    }


def format_location(chunk: dict, locator: dict | None = None) -> str:
    locator = locator or {}
    parts: list[str] = []
    section = locator.get("section") or chunk.get("section_label")
    if section:
        parts.append(str(section))
    page = locator.get("page")
    if page is None:
        page = chunk.get("page_number")
    paragraph = locator.get("paragraph")
    if paragraph is None and not page:
        paragraph = chunk.get("paragraph_number")
    if page:
        parts.append(f"Page {page}")
    elif paragraph:
        parts.append(f"Paragraph {paragraph}")
    return ", ".join(parts) or "Document text"


def build_citation(chunk: dict, excerpt: str) -> dict | None:
    locator = locate_excerpt(chunk, excerpt)
    if locator is None:
        return None
    page = locator.get("page") if locator.get("page") is not None else chunk.get("page_number")
    paragraph = locator.get("paragraph") if locator.get("paragraph") is not None else chunk.get("paragraph_number")
    return {
        "chunk_id": chunk["id"],
        "document_id": chunk["document_id"],
        "filename": chunk.get("filename"),
        "excerpt": excerpt.strip(),
        "page": page,
        "paragraph": paragraph if not page else locator.get("paragraph"),
        "section": locator.get("section") or chunk.get("section_label"),
        "location": format_location(chunk, locator),
    }


def validate_citations(citations: list[dict], chunks: list[dict]) -> list[dict]:
    """Drop unknown chunk ids and excerpts that are not in the source chunk."""
    by_id = {chunk["id"]: chunk for chunk in chunks}
    valid: list[dict] = []
    seen: set[tuple[str, str]] = set()
    for citation in citations:
        chunk = by_id.get(citation.get("chunk_id"))
        excerpt = (citation.get("excerpt") or "").strip()
        if chunk is None or not excerpt:
            continue
        rebuilt = build_citation(chunk, excerpt)
        if rebuilt is None:
            continue
        key = (rebuilt["chunk_id"], normalize_space(rebuilt["excerpt"]))
        if key in seen:
            continue
        seen.add(key)
        valid.append(rebuilt)
    return valid
