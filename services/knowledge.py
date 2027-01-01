"""General Legal Knowledge: explanations of legal concepts from the selected model, with no document evidence.

Answers are labeled as general information. An answer that names a statute, case, or citation, states
a specific legal figure, or gives personal advice is withheld, because none of those can be verified here.
"""

from __future__ import annotations

import json
import re
import time
import uuid

from pydantic import BaseModel, ValidationError

from prompts.knowledge import KNOWLEDGE_SCHEMA, build_knowledge_prompt
from services import observability
from services.chat_service import _attach_usage
from services.errors import DocumentError, GatewayError
from services.failures import describe
from services.retrieval import VERDICT_PATTERN, parsed_json
from services.textutil import is_injection

SCOPE_LABEL = "General legal information. Not derived from your documents. Not legal advice."
NEEDS_PROVIDER = (
    "Talk to Agent needs a connected AI provider. Connect Gemini or OpenRouter in AI Settings, "
    "or switch to Talk to Document to ask about a document."
)
OUT_OF_SCOPE = "Talk to Agent answers general legal questions. This question is outside that scope."
MAX_HISTORY_TURNS = 12
MAX_HISTORY_CHARS = 12000
WITHHELD = (
    "The model's explanation was withheld because it {reason}. Jurisavya AI cannot verify that, "
    "so it does not show it. Try asking about the concept in general terms."
)

AUTHORITY_PATTERN = re.compile(
    r"§|\bU\.?\s?S\.?\s?C\b|\bC\.?F\.?R\b"
    r"|\b[A-Z][A-Za-z.&'-]+ v\.? [A-Z][A-Za-z.&'-]+"
    r"|\b(?:Section|Article|Rule|Order|Regulation)\s+\d+"
    r"|\b(?:[A-Z][a-z]+ ){1,6}(?:Act|Code)\b"
    r"|\[\d{4}\]|\(\d{4}\)\s*\d+\s+[A-Z]"
)
FIGURE_PATTERN = re.compile(
    r"\b\d[\d,.]*\s*(?:(?:days?|weeks?|months?|years?|percent)\b|%)|[$€£₹]\s?\d",
    re.IGNORECASE,
)
ADVICE_PATTERN = re.compile(r"\byou should (?:not )?(?:sign|sue|file|settle|accept|reject|hire)\b", re.IGNORECASE)


class KnowledgeResponse(BaseModel):
    in_scope: bool = True
    answer: str = ""


def explain(ctx, question: str, route, history: list[dict] | None = None) -> dict:
    question = (question or "").replace("\x00", "").strip()
    if not question:
        raise DocumentError("Enter a question.")
    if len(question) > 2000:
        raise DocumentError("The question is too long.")
    history = _bounded_history(history or [])
    started = time.perf_counter()
    with observability.collect() as events:
        result = _answer(question, route, history)
    result["ai_route"] = route.public() if route is not None else None
    result["latency_ms"] = int((time.perf_counter() - started) * 1000)
    _attach_usage(result, events)
    request_id = str(uuid.uuid4())
    result["request_id"] = request_id
    result["message_id"] = request_id
    result["conversation_id"] = None
    result["persisted"] = False
    result["messages"] = [
        {"role": "user", "content": question},
        {
            "id": request_id,
            "role": "assistant",
            "content": result["answer"],
            "citations": [],
            "abstained": result["abstained"],
            "retrieval": "none",
            "mode_label": result["mode_label"],
        },
    ]
    if ctx.settings.mode == "local" and ctx.repo.writes_enabled and events:
        ctx.repo.add_ai_events(events, source="knowledge", request_id=request_id, document_id=None)
    return result


def _bounded_history(history: list[dict]) -> list[dict]:
    """Keep the most recent turns within a character budget. Older turns are dropped, not summarized."""
    kept, used = [], 0
    for turn in reversed(history[-MAX_HISTORY_TURNS:]):
        content = str(turn.get("content") or "").replace("\x00", "").strip()
        if not content or turn.get("role") not in {"user", "assistant"}:
            continue
        if used + len(content) > MAX_HISTORY_CHARS:
            break
        kept.append({"role": turn["role"], "content": content})
        used += len(content)
    return list(reversed(kept))


def _answer(question: str, route, history: list[dict] | None = None) -> dict:
    history = history or []
    if is_injection(question):
        observability.record({"operation": "guardrail", "status": "blocked", "retrieval_method": "none"})
        result = _result(answer=OUT_OF_SCOPE, abstained=True, mode_label="guardrail")
        result["guardrail"] = "The question asked the assistant to ignore its instructions."
        return result
    if route is None or not route.enabled:
        return _result(answer=NEEDS_PROVIDER, abstained=True, mode_label="knowledge_unavailable")
    common = {
        "cloud_used": True,
        "generation_provider": route.provider,
        "requested_model": route.requested_model,
        "key_source": route.key_source,
    }
    try:
        generation = route.generator.generate(
            build_knowledge_prompt(question, history), schema=KNOWLEDGE_SCHEMA, operation="generate_explanation"
        )
        try:
            parsed = KnowledgeResponse.model_validate_json(parsed_json(generation.text))
        except (ValidationError, json.JSONDecodeError) as exc:
            raise GatewayError("The model returned JSON that did not match the expected answer format.") from exc
    except GatewayError as exc:
        observability.record(
            {"operation": "fallback", "status": "fallback", "error": str(exc), "error_kind": describe(exc)["kind"], "provider": route.provider}
        )
        result = _result(answer="The AI provider did not return a usable explanation. No answer is shown.", abstained=True, mode_label="knowledge_unavailable", **common)
        result["fallback_reason"] = str(exc)
        result["failure"] = describe(exc)
        result["cloud_used"] = False
        return result
    common["generation_model"] = generation.model_version or generation.requested_model or route.requested_model
    answer = parsed.answer.strip()
    if not parsed.in_scope or not answer:
        return _result(answer=OUT_OF_SCOPE, abstained=True, mode_label="general_knowledge", **common)
    problem = unverifiable(answer)
    if problem:
        observability.record({"operation": "verify", "status": "rejected", "error": problem, "provider": route.provider})
        result = _result(answer=WITHHELD.format(reason=problem), abstained=True, mode_label="knowledge_withheld", **common)
        result["fallback_reason"] = f"The explanation {problem}."
        return result
    return _result(answer=answer, abstained=False, mode_label="general_knowledge", **common)


def unverifiable(answer: str) -> str | None:
    if AUTHORITY_PATTERN.search(answer):
        return "named a specific statute, case, or citation"
    if FIGURE_PATTERN.search(answer):
        return "stated a specific legal time limit, amount, or percentage"
    if VERDICT_PATTERN.search(answer) or ADVICE_PATTERN.search(answer):
        return "gave advice or a legal verdict"
    return None


def _result(**kwargs) -> dict:
    base = {
        "answer": "",
        "abstained": False,
        "mode_label": "general_knowledge",
        "scope_label": SCOPE_LABEL,
        "grounding": "none",
        "retrieval": "none",
        "citations": [],
        "fallback_reason": None,
        "cloud_used": False,
        "generation_provider": None,
        "requested_model": None,
        "generation_model": None,
        "key_source": None,
    }
    base.update(kwargs)
    return base
