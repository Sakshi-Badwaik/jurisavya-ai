"""Split extracted blocks into citation-friendly chunks.

Short demonstration contracts are packed by section and page so a citation points
at the clause that contains the quote. A section longer than `chunk_words` is
windowed with `overlap` words. Those defaults stay configurable.
"""

from __future__ import annotations

import hashlib
import json

from services.document_parser import ParsedBlock
from services.textutil import is_heading, utcnow


def build_chunks(
    blocks: list[ParsedBlock],
    *,
    document_id: str,
    filename: str,
    chunk_words: int = 400,
    overlap: int = 50,
) -> list[dict]:
    annotated = _annotate_sections(blocks)
    groups = _group_blocks(annotated, chunk_words)
    chunks: list[dict] = []
    for group in groups:
        words = " ".join(block.text for block in group).split()
        if len(words) <= chunk_words:
            pieces = [group]
        else:
            pieces = _window_group(group, chunk_words, overlap)
        for piece in pieces:
            chunks.append(_make_chunk(piece, document_id, filename, len(chunks)))
    return chunks


def _annotate_sections(blocks: list[ParsedBlock]) -> list[ParsedBlock]:
    current = None
    seen_heading = False
    annotated: list[ParsedBlock] = []
    for block in blocks:
        if is_heading(block.text):
            seen_heading = True
            current = block.text.strip()
        annotated.append(
            ParsedBlock(
                text=block.text,
                page=block.page,
                paragraph=block.paragraph,
                section=current if seen_heading else None,
            )
        )
    return annotated


def _group_blocks(blocks: list[ParsedBlock], chunk_words: int) -> list[list[ParsedBlock]]:
    groups: list[list[ParsedBlock]] = []
    current: list[ParsedBlock] = []
    current_words = 0
    for block in blocks:
        words = len(block.text.split())
        page_break = bool(current and block.page and current[-1].page and block.page != current[-1].page)
        if current and (is_heading(block.text) or page_break or current_words + words > chunk_words):
            groups.append(current)
            current = []
            current_words = 0
        current.append(block)
        current_words += words
    if current:
        groups.append(current)
    return groups


def _window_group(group: list[ParsedBlock], chunk_words: int, overlap: int) -> list[list[ParsedBlock]]:
    """Window a long section by words while keeping each word's source block."""
    units: list[ParsedBlock] = []
    for block in group:
        for word in block.text.split():
            units.append(ParsedBlock(text=word, page=block.page, paragraph=block.paragraph, section=block.section))
    if overlap >= chunk_words:
        overlap = max(0, chunk_words // 5)
    windows: list[list[ParsedBlock]] = []
    start = 0
    while start < len(units):
        end = min(len(units), start + chunk_words)
        word_blocks = units[start:end]
        # Rejoin words that share a locator into text blocks.
        merged: list[ParsedBlock] = []
        for word_block in word_blocks:
            if (
                merged
                and merged[-1].page == word_block.page
                and merged[-1].paragraph == word_block.paragraph
                and merged[-1].section == word_block.section
            ):
                merged[-1].text = f"{merged[-1].text} {word_block.text}"
            else:
                merged.append(
                    ParsedBlock(
                        text=word_block.text,
                        page=word_block.page,
                        paragraph=word_block.paragraph,
                        section=word_block.section,
                    )
                )
        windows.append(merged)
        if end >= len(units):
            break
        start = max(0, end - overlap)
        if start >= len(units):
            break
    return windows


def _make_chunk(blocks: list[ParsedBlock], document_id: str, filename: str, index: int) -> dict:
    text = "\n".join(block.text for block in blocks)
    locators = [
        {
            "text": block.text,
            "page": block.page,
            "paragraph": block.paragraph,
            "section": block.section,
        }
        for block in blocks
    ]
    first = locators[0]
    return {
        "id": f"{document_id}_c{index}",
        "document_id": document_id,
        "filename": filename,
        "page_number": first["page"],
        "paragraph_number": first["paragraph"],
        "section_label": first["section"],
        "chunk_index": index,
        "text": text,
        "content_hash": hashlib.sha256(text.encode("utf-8")).hexdigest(),
        "word_count": len(text.split()),
        "locators": locators,
        "locator_json": json.dumps(locators),
        "created_at": utcnow(),
    }
