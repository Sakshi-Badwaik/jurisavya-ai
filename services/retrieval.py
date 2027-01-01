"""Lexical retrieval by default, with an optional grounded cloud answer from Gemini or OpenRouter."""

from __future__ import annotations

import json
import re

from pydantic import BaseModel, ValidationError

from config import ABSTAIN_MESSAGE
from prompts.qa import QA_SCHEMA, build_qa_prompt
from services.history import bound_turns
from services import observability
from services.ai_session import AIRoute, legacy_route
from services.citations import build_citation, validate_citations
from services.embeddings import check_vector, ensure_index, rank_chunks
from services.errors import GatewayError, RetrievalUnavailable, WriteNotAllowed
from services.failures import describe
from services.textutil import (
    content_tokens,
    is_editorial,
    is_heading,
    is_injection,
    looks_like_heading,
    normalize_space,
    split_sentences,
    synonyms,
)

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
CONFLICT_PATTERN = re.compile(r"\bconflict(s|ing)?\b|\bcontradict", re.IGNORECASE)
NO_CONFLICT_PATTERN = re.compile(r"\b(no|not in|without) (conflict|contradiction)|do(es)? not (conflict|contradict)", re.IGNORECASE)
TERM_VERB = re.compile(
    r"\b(shall|must|may|will|is|are|be|pays?|owns?|retains?|keeps?|belongs?|receives?|grants?|agrees?|remits?"
    r"|renews?|continues?|ends?|terminates?|notif\w*|reports?|accrues?|applies|governs?)\b",
    re.IGNORECASE,
)


class AICitationModel(BaseModel):
    chunk_id: str
    excerpt: str


class QAResponse(BaseModel):
    abstain: bool = False
    answer: str = ""
    citations: list[AICitationModel] = []


def answer_question(
    *,
    question: str,
    chunks: list[dict],
    settings,
    gateway=None,
    repo=None,
    document_id: str | None = None,
    route: AIRoute | None = None,
    history: list[dict] | None = None,
) -> dict:
    if is_injection(question):
        # Instruction-override attempts are refused locally and never sent to a model.
        result = _abstain()
        result["mode_label"] = "guardrail"
        result["guardrail"] = "The question asked the assistant to ignore its instructions."
        observability.record({"operation": "guardrail", "status": "blocked", "retrieval_method": "none"})
        return result
    lexical = lexical_answer(question, chunks, settings.top_k)
    history = bound_turns(history)
    if route is None:
        route = legacy_route(settings, gateway)
    if not route.enabled:
        _record_lexical(lexical)
        return lexical
    try:
        if route.retrieval == "lexical":
            return lexical_generation(question=question, chunks=chunks, settings=settings, route=route, history=history)
        try:
            evidence, retrieved, embedded_now = semantic_retrieve(
                question=question, chunks=chunks, settings=settings, route=route, repo=repo, document_id=document_id
            )
        except RetrievalUnavailable as exc:
            if not route.allow_lexical_fallback:
                raise
            note = f"{exc} Lexical retrieval was used instead, as authorized."
            observability.record({"operation": "fallback", "status": "fallback", "error": note, "retrieval_method": "lexical"})
            result = lexical_generation(question=question, chunks=chunks, settings=settings, route=route, history=history)
            result["retrieval_fallback_reason"] = note
            return result
        return grounded_answer(
            question=question,
            evidence=evidence,
            retrieved=retrieved,
            route=route,
            retrieval="semantic",
            embedded_now=embedded_now,
            history=history,
        )
    except (GatewayError, WriteNotAllowed) as exc:
        # Never switch to another provider. The extractive quote is labeled with the reason.
        reason, failure = str(exc), describe(exc)
        observability.record(
            {"operation": "fallback", "status": "fallback", "error": reason, "error_kind": failure["kind"], "provider": route.provider}
        )
        _record_lexical(lexical)
        lexical["fallback_reason"] = reason
        lexical["failure"] = failure
        lexical["mode_label"] = "extractive_fallback"
        lexical["retrieval"] = "lexical"
        lexical["cloud_used"] = False
        lexical["generation_provider"] = route.provider
        lexical["requested_model"] = route.requested_model
        lexical["key_source"] = route.key_source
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
    if any(len(token) >= 6 and token not in document_tokens and not (synonyms(token) & document_tokens) for token in tokens):
        return _abstain()
    best_by_chunk: dict[str, float] = {}
    hits: list[tuple[float, str, dict]] = []
    for chunk in chunks:
        heading: set[str] = set(content_tokens(chunk.get("section_label") or ""))
        for sentence in split_sentences(chunk["text"]):
            # Headings are not answers, but their words give context to the sentences beneath them.
            if looks_like_heading(sentence):
                heading = set(content_tokens(sentence))
                continue
            # Drafting notes and instructions aimed at an AI are never quoted as evidence.
            if is_injection(sentence) or is_editorial(sentence):
                continue
            score = _overlap(tokens, sentence, heading)
            if score >= MIN_SENTENCE_SCORE:
                hits.append((score, sentence, chunk))
                best_by_chunk[chunk["id"]] = max(best_by_chunk.get(chunk["id"], 0), score)
    if not hits:
        return _abstain()
    allowed = {
        chunk_id
        for chunk_id, _score in sorted(best_by_chunk.items(), key=lambda item: item[1], reverse=True)[:top_k]
    }
    best = max(score for score, _sentence, _chunk in hits)
    # Quote only sentences that are nearly as relevant as the best one; weaker overlaps add noise.
    hits = [hit for hit in hits if hit[2]["id"] in allowed and hit[0] >= best * RELATIVE_CUTOFF]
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
    """Gemini embeds and generates. Kept for callers that predate request-scoped routes."""
    route = legacy_route(settings, gateway)
    evidence, retrieved, embedded_now = semantic_retrieve(
        question=question, chunks=chunks, settings=settings, route=route, repo=repo, document_id=document_id
    )
    return grounded_answer(
        question=question, evidence=evidence, retrieved=retrieved, route=route, retrieval="semantic", embedded_now=embedded_now
    )


def semantic_retrieve(*, question: str, chunks: list[dict], settings, route: AIRoute, repo, document_id: str | None):
    """Rank the selected document's chunks by Gemini embedding similarity."""
    if not document_id:
        raise GatewayError("Semantic retrieval needs a document id.")
    if any(chunk["document_id"] != document_id for chunk in chunks):
        raise GatewayError("Retrieval was asked to search outside the selected document.")
    if route.embedder is None:
        raise RetrievalUnavailable("Semantic retrieval needs Gemini embeddings, which are not configured for this session.")
    try:
        vectors, embedded_now = ensure_index(repo, route.embedder, settings, chunks, document_id)
        query_vector = route.embedder.embed_query(question)
        check_vector(query_vector, settings.embedding_dimensions)
    except RetrievalUnavailable:
        raise
    except (GatewayError, WriteNotAllowed) as exc:
        raise RetrievalUnavailable(f"Semantic retrieval failed: {exc}", getattr(exc, "kind", None)) from exc
    ranked = rank_chunks(chunks, vectors, query_vector, settings.top_k)
    if not ranked:
        raise RetrievalUnavailable("Semantic retrieval returned no chunks.")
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
    return [chunk for _score, chunk in ranked], retrieved, embedded_now


def lexical_rank(question: str, chunks: list[dict], top_k: int) -> list[tuple[float, dict]]:
    """Chunks ranked by the share of question content words they contain. No network call."""
    tokens = content_tokens(question)
    if not tokens:
        return []
    scored = []
    for chunk in chunks:
        have = set(content_tokens(chunk["text"]))
        matched = sum(1 for token in tokens if token in have)
        related = sum(1 for token in tokens if token not in have and synonyms(token) & have)
        if matched:
            scored.append(((matched + SYNONYM_CREDIT * related) / len(tokens), chunk))
    scored.sort(key=lambda item: item[0], reverse=True)
    return scored[:top_k]


def lexical_generation(*, question: str, chunks: list[dict], settings, route: AIRoute, history: list[dict] | None = None) -> dict:
    """Cloud generation over lexically ranked chunks. Nothing is embedded."""
    ranked = lexical_rank(question, chunks, settings.top_k)
    retrieved = [
        {"chunk_id": chunk["id"], "score": round(score, 4), "section": chunk.get("section_label")}
        for score, chunk in ranked
    ]
    observability.record(
        {
            "operation": "retrieve",
            "status": "ok",
            "retrieval_method": "lexical_rank",
            "chunk_ids": [item["chunk_id"] for item in retrieved],
        }
    )
    if not ranked:
        # No shared content words: abstain locally instead of sending unrelated text to a model.
        return _abstain()
    return grounded_answer(
        question=question,
        evidence=[chunk for _score, chunk in ranked],
        retrieved=retrieved,
        route=route,
        retrieval="lexical",
        embedded_now=0,
        history=history,
    )


def grounded_answer(
    *,
    question: str,
    evidence: list[dict],
    retrieved: list[dict],
    route: AIRoute,
    retrieval: str,
    embedded_now: int,
    history: list[dict] | None = None,
) -> dict:
    """Generate from retrieved evidence, then keep the answer only if every check passes."""
    generation = route.generator.generate(
        build_qa_prompt(question, evidence, history), schema=QA_SCHEMA, operation="generate_answer"
    )
    try:
        parsed = QAResponse.model_validate_json(parsed_json(generation.text))
    except (ValidationError, json.JSONDecodeError) as exc:
        raise GatewayError("The model returned JSON that did not match the expected answer format.") from exc
    requested = generation.requested_model or route.requested_model
    common = {
        "retrieval": retrieval,
        "mode_label": "cloud_ai",
        "cloud_used": True,
        "generation_provider": getattr(generation, "provider", None) or route.provider,
        "requested_model": requested,
        "generation_model": generation.model_version or requested,
        "embedding_model": route.embedding_model if retrieval == "semantic" else None,
        "key_source": route.key_source,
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
    citations, problem = complete_conflict_evidence(question, answer, citations, evidence)
    if problem:
        raise GatewayError(problem)
    return _result(answer=answer, abstained=False, citations=citations, **common)


def reports_conflict(text: str) -> bool:
    return bool(CONFLICT_PATTERN.search(text)) and not NO_CONFLICT_PATTERN.search(text)


def is_operative(text: str) -> bool:
    """A sentence that states a contract term. Headings, drafting notes, remarks that other clauses conflict,
    and instructions aimed at an AI are not contractual evidence."""
    return bool(
        text
        and TERM_VERB.search(text)
        and not is_heading(text)
        and not is_editorial(text)
        and not is_injection(text)
        and not CONFLICT_PATTERN.search(text)
    )


def operative_sentences(citations: list[dict]) -> set[str]:
    """Sentences inside the quotes that state a term."""
    found = set()
    for citation in citations:
        for sentence in split_sentences(citation["excerpt"]):
            for line in sentence.splitlines():
                text = line.strip()
                if is_operative(text):
                    found.add(normalize_space(text))
    return found


def complete_conflict_evidence(question: str, answer: str, citations: list[dict], evidence: list[dict]):
    """An answer that reports a conflict must quote the clause for each side.

    If only one side is quoted, the verifier may add the other side's clause from the retrieved
    evidence: an operative sentence that carries a figure named in the answer or in a cited remark
    and shares at least two content words with them. Added quotes are labeled. If no such sentence
    exists, the answer is rejected rather than shown with one-sided evidence.
    """
    if not reports_conflict(answer):
        return citations, None
    quoted = operative_sentences(citations)
    if len(quoted) >= 2:
        return citations, None
    remarks = " ".join(
        line for item in citations for line in split_sentences(item["excerpt"]) if CONFLICT_PATTERN.search(line)
    )
    anchors = {number.replace(",", "") for number in NUMBER_PATTERN.findall(f"{answer} {remarks}")}
    topic = set(content_tokens(f"{question} {answer} {remarks}"))
    best = None
    for chunk in evidence:
        for sentence in split_sentences(chunk["text"]):
            key = normalize_space(sentence)
            if key in quoted or not is_operative(sentence):
                continue
            numbers = {number.replace(",", "") for number in NUMBER_PATTERN.findall(sentence)}
            if not anchors & numbers:
                continue
            overlap = len(topic & set(content_tokens(sentence)))
            if overlap >= 2 and (best is None or overlap > best[0]):
                best = (overlap, sentence, chunk)
    if best is None:
        return citations, "The answer reports a conflict but quotes the clause for only one side."
    added = build_citation(best[2], best[1])
    if added is None:
        return citations, "The answer reports a conflict but quotes the clause for only one side."
    added["added_by"] = "verifier"
    added["note"] = "Added by the citation verifier from the retrieved evidence: the other side of the reported conflict."
    if len(quoted | {normalize_space(added["excerpt"])}) < 2:
        return citations, "The answer reports a conflict but quotes the clause for only one side."
    return citations + [added], None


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


MIN_SENTENCE_SCORE = 0.5
RELATIVE_CUTOFF = 0.8
SYNONYM_CREDIT = 0.8
HEADING_CREDIT = 0.5


def _overlap(query_tokens: list[str], sentence: str, heading: set[str] | frozenset = frozenset()) -> float:
    """Share of question words a sentence supports. Literal words count fully; contract synonyms and words
    from the heading above the sentence count partly. A sentence with no literal match scores zero."""
    have = set(content_tokens(sentence))
    literal = 0
    credit = 0.0
    for token in query_tokens:
        if token in have:
            literal += 1
            credit += 1.0
        elif synonyms(token) & have:
            credit += SYNONYM_CREDIT
        elif token in heading or synonyms(token) & heading:
            credit += HEADING_CREDIT
    if not literal:
        return 0.0
    return credit / len(query_tokens)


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
        "generation_provider": None,
        "requested_model": None,
        "key_source": None,
        "retrieval_fallback_reason": None,
    }
    base.update(kwargs)
    return base
