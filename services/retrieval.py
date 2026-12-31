"""Lexical retrieval by default, with an optional grounded Gemini answer."""

from __future__ import annotations

import json
import re

from pydantic import BaseModel, ValidationError

from config import ABSTAIN_MESSAGE
from prompts.qa import QA_SCHEMA, build_qa_prompt
from services import observability
from services.citations import build_citation, validate_citations
from services.embeddings import check_vector, ensure_index, rank_chunks
from services.errors import GatewayError, WriteNotAllowed
from services.textutil import content_tokens, is_injection, normalize_space, split_sentences

EXTRACTIVE_LABEL = (
    "Extractive retrieval only: the sentences above are quoted from the selected document "
    "and are not an LLM-generated answer."
)

# Verdict language the product must never produce about a contract.
VERDICT_PATTERN = re.compile(
    r"\b(legally (safe|unsafe|binding|valid|sound|compliant)|is (enforceable|unenforceable|compliant|non-compliant|illegal|unlawful)|"
    r"you should sign|safe to sign)\b",
    re.IGNORECASE,
)
NUMBER_PATTERN = re.compile(r"\d[\d,]*(?:\.\d+)?")


class AICitationModel(BaseModel):
    chunk_id: str
    excerpt: str


class QAResponse(BaseModel):
    abstain: bool = False
    answer: str = ""
    citations: list[AICitationModel] = []


def answer_question(*, question: str, chunks: list[dict], settings, gateway=None, repo=None, document_id: str | None = None) -> dict:
    if is_injection(question):
        # Instruction-override attempts are refused locally and never sent to a model.
        result = _abstain()
        result["mode_label"] = "guardrail"
        result["guardrail"] = "The question asked the assistant to ignore its instructions."
        observability.record({"operation": "guardrail", "status": "blocked", "retrieval_method": "none"})
        return result
    lexical = lexical_answer(question, chunks, settings.top_k)
    if not settings.ai_enabled or gateway is None:
        _record_lexical(lexical)
        return lexical
    try:
        return semantic_answer(
            question=question,
            chunks=chunks,
            settings=settings,
            gateway=gateway,
            repo=repo,
            document_id=document_id,
        )
    except (GatewayError, WriteNotAllowed) as exc:
        reason = str(exc)
        observability.record({"operation": "fallback", "status": "fallback", "error": reason})
        _record_lexical(lexical)
        lexical["fallback_reason"] = reason
        lexical["mode_label"] = "extractive_fallback"
        lexical["retrieval"] = "lexical"
        lexical["cloud_used"] = False
        return lexical


def _record_lexical(result: dict) -> None:
    observability.record(
        {
            "operation": "retrieve",
            "status": "ok",
            "retrieval_method": "lexical",
            "chunk_ids": [citation["chunk_id"] for citation in result["citations"]],
        }
    )


def lexical_answer(question: str, chunks: list[dict], top_k: int) -> dict:
    if is_injection(question):
        return _abstain()
    tokens = content_tokens(question)
    if not tokens:
        return _abstain()
    # A name or other long word that never appears in this document means the
    # question is about something else. Do not answer from generic overlap.
    document_tokens: set[str] = set()
    for chunk in chunks:
        document_tokens.update(content_tokens(chunk["text"]))
    if any(len(token) >= 6 and token not in document_tokens for token in tokens):
        return _abstain()
    best_by_chunk: dict[str, float] = {}
    hits: list[tuple[float, str, dict]] = []
    for chunk in chunks:
        for sentence in split_sentences(chunk["text"]):
            # Headings are not answers, and instructions aimed at an AI are never quoted as evidence.
            if sentence.lower().startswith("section ") or is_injection(sentence):
                continue
            score = _overlap(tokens, sentence)
            if score >= 0.5:
                hits.append((score, sentence, chunk))
                best_by_chunk[chunk["id"]] = max(best_by_chunk.get(chunk["id"], 0), score)
    if not hits:
        return _abstain()
    allowed = {
        chunk_id
        for chunk_id, _score in sorted(best_by_chunk.items(), key=lambda item: item[1], reverse=True)[:top_k]
    }
    hits = [hit for hit in hits if hit[2]["id"] in allowed]
    hits.sort(key=lambda item: item[0], reverse=True)
    chosen: list[tuple[str, dict]] = []
    seen: set[str] = set()
    for _score, sentence, chunk in hits:
        key = normalize_space(sentence)
        if key in seen:
            continue
        seen.add(key)
        chosen.append((sentence, chunk))
        if len(chosen) == 3:
            break
    citations = []
    for sentence, chunk in chosen:
        citation = build_citation(chunk, sentence)
        if citation:
            citations.append(citation)
    citations = validate_citations(citations, chunks)
    if not citations:
        return _abstain()
    quotes = " ".join(sentence for sentence, _chunk in chosen)
    return _result(
        answer=f"{quotes} {EXTRACTIVE_LABEL}",
        abstained=False,
        retrieval="lexical",
        mode_label="extractive",
        citations=citations,
    )


def semantic_answer(*, question: str, chunks: list[dict], settings, gateway, repo, document_id: str | None) -> dict:
    if not document_id:
        raise GatewayError("Semantic retrieval needs a document id.")
    if any(chunk["document_id"] != document_id for chunk in chunks):
        raise GatewayError("Retrieval was asked to search outside the selected document.")
    vectors, embedded_now = ensure_index(repo, gateway, settings, chunks, document_id)
    query_vector = gateway.embed_query(question)
    check_vector(query_vector, settings.embedding_dimensions)
    ranked = rank_chunks(chunks, vectors, query_vector, settings.top_k)
    if not ranked:
        raise GatewayError("Semantic retrieval returned no chunks.")
    retrieved = [
        {"chunk_id": chunk["id"], "score": round(score, 4), "section": chunk.get("section_label")}
        for score, chunk in ranked
    ]
    observability.record(
        {
            "operation": "retrieve",
            "status": "ok",
            "retrieval_method": "semantic_cosine",
            "model": settings.gemini_embedding_model,
            "chunk_ids": [item["chunk_id"] for item in retrieved],
        }
    )
    evidence = [chunk for _score, chunk in ranked]
    generation = gateway.generate(build_qa_prompt(question, evidence), schema=QA_SCHEMA, operation="generate_answer")
    try:
        parsed = QAResponse.model_validate_json(parsed_json(generation.text))
    except (ValidationError, json.JSONDecodeError) as exc:
        raise GatewayError("The model returned JSON that did not match the expected answer format.") from exc
    common = {
        "retrieval": "semantic",
        "mode_label": "cloud_ai",
        "cloud_used": True,
        "generation_model": generation.model_version or settings.gemini_model,
        "embedding_model": settings.gemini_embedding_model,
        "retrieved_chunks": retrieved,
        "new_chunk_embeddings": embedded_now,
    }
    if parsed.abstain:
        result = _abstain()
        result.update(common)
        return result
    answer = parsed.answer.strip()
    if not answer:
        raise GatewayError("The model returned an empty answer.")
    if normalize_space(answer) == normalize_space(ABSTAIN_MESSAGE):
        result = _abstain()
        result.update(common)
        return result
    raw = [item.model_dump() for item in parsed.citations]
    if not raw:
        raise GatewayError("The model answered without a citation.")
    # Citations must point at retrieved evidence. One bad citation rejects the whole answer.
    citations = validate_citations(raw, evidence)
    if len(citations) != len({(item["chunk_id"], normalize_space(item["excerpt"])) for item in raw}):
        raise GatewayError("Citation validation failed because a model excerpt was not in the cited chunk.")
    problem = unsupported_content(answer, citations)
    if problem:
        raise GatewayError(problem)
    return _result(answer=answer, abstained=False, citations=citations, **common)


def unsupported_content(answer: str, citations: list[dict]) -> str | None:
    """Reject verdict language and numbers that the cited excerpts do not contain."""
    if VERDICT_PATTERN.search(answer):
        return "The model answer contained a legal verdict, which the product does not give."
    excerpts = " ".join(f"{citation['excerpt']} {citation.get('location') or ''}" for citation in citations)
    have = {number.replace(",", "") for number in NUMBER_PATTERN.findall(excerpts)}
    for number in NUMBER_PATTERN.findall(answer):
        if number.replace(",", "") not in have:
            return f"The model answer included the figure {number}, which no cited excerpt supports."
    return None


def parsed_json(text: str) -> str:
    cleaned = text.strip()
    if cleaned.startswith("```"):
        cleaned = cleaned.strip("`")
        cleaned = cleaned.removeprefix("json").strip()
    json.loads(cleaned)
    return cleaned


def _overlap(query_tokens: list[str], sentence: str) -> float:
    have = set(content_tokens(sentence))
    matched = sum(1 for token in query_tokens if token in have)
    return matched / len(query_tokens)


def _abstain() -> dict:
    return _result(
        answer=ABSTAIN_MESSAGE,
        abstained=True,
        retrieval="lexical",
        mode_label="extractive",
        citations=[],
    )


def _result(**kwargs) -> dict:
    base = {
        "answer": "",
        "abstained": False,
        "retrieval": "lexical",
        "mode_label": "extractive",
        "citations": [],
        "fallback_reason": None,
        "cloud_used": False,
        "generation_model": None,
        "embedding_model": None,
        "retrieved_chunks": [],
    }
    base.update(kwargs)
    return base
