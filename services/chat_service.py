"""Chat orchestration: retrieve, persist when local, and record latency."""

from __future__ import annotations

import re
import time
import uuid

from services import observability
from services.errors import DocumentError, DocumentNotFound
from services.retrieval import answer_question

_ID = re.compile(r"^[A-Za-z0-9_-]{1,80}$")


def clean_id(value: str) -> str:
    if not _ID.fullmatch(value or ""):
        raise DocumentError("The document id is not valid.")
    return value


def ask(ctx, question: str, document_id: str, conversation_id: str | None = None, route=None, history=None) -> dict:
    question = (question or "").replace("\x00", "").strip()
    if not question:
        raise DocumentError("Enter a question.")
    if len(question) > 4000:
        raise DocumentError("The question is too long.")
    document_id = clean_id(document_id)
    document = ctx.repo.get_document(document_id)
    if document is None:
        raise DocumentNotFound()
    chunks = ctx.repo.get_chunks(document_id)
    if conversation_id:
        conversation_id = clean_id(conversation_id)
        conversation = ctx.repo.get_conversation(conversation_id)
        if conversation is None:
            raise DocumentNotFound("That conversation is no longer available.")
        if conversation["document_id"] != document_id:
            raise DocumentError("That conversation belongs to a different document.")
    started = time.perf_counter()
    with observability.collect() as events:
        result = answer_question(
            question=question,
            chunks=chunks,
            settings=ctx.settings,
            gateway=ctx.gateway,
            repo=ctx.repo,
            document_id=document_id,
            route=route,
            history=history,
        )
    result["ai_route"] = route.public() if route is not None else None
    result["latency_ms"] = int((time.perf_counter() - started) * 1000)
    result["document_id"] = document_id
    result["filename"] = document["filename"]
    _attach_usage(result, events)
    request_id = str(uuid.uuid4())
    result["request_id"] = request_id
    local_store = ctx.settings.mode == "local" and ctx.repo.writes_enabled
    if local_store:
        ctx.repo.add_ai_events(events, source="chat", request_id=request_id, document_id=document_id)
        if not conversation_id:
            conversation_id = ctx.repo.create_conversation(document_id)["id"]
        ctx.repo.add_message({"conversation_id": conversation_id, "role": "user", "content": question})
        saved = ctx.repo.add_message(
            {
                "conversation_id": conversation_id,
                "role": "assistant",
                "content": result["answer"],
                "retrieval": result["retrieval"],
                "citations": result["citations"],
                "abstained": result["abstained"],
                "mode_label": result["mode_label"],
            }
        )
        ctx.repo.add_query_event(
            {
                "id": request_id,
                "answer_mode": result["mode_label"],
                "document_id": document_id,
                "question": question,
                "outcome": "insufficient" if result["abstained"] else "answered",
                "retrieval_mode": result["retrieval"],
                "latency_ms": result["latency_ms"],
                "retrieval_hit": 0 if result["abstained"] else 1,
                "cloud_used": result["cloud_used"],
                "input_tokens": result["input_tokens"],
                "output_tokens": result["output_tokens"],
                "estimated_cost_usd": result["estimated_cost_usd"],
            }
        )
        result["message_id"] = saved["id"]
        result["conversation_id"] = conversation_id
        result["persisted"] = True
        result["messages"] = ctx.repo.list_messages(conversation_id)
    else:
        message_id = str(uuid.uuid4())
        result["message_id"] = message_id
        result["conversation_id"] = None
        result["persisted"] = False
        result["messages"] = [
            {"role": "user", "content": question},
            {
                "id": message_id,
                "role": "assistant",
                "content": result["answer"],
                "citations": result["citations"],
                "abstained": result["abstained"],
                "retrieval": result["retrieval"],
                "mode_label": result["mode_label"],
            },
        ]
    return result


def _attach_usage(result: dict, events: list[dict]) -> None:
    usage = observability.summarize(events)
    result["ai_usage"] = usage
    result["ai_calls"] = observability.public_events(events)
    result["input_tokens"] = usage["input_tokens"]
    result["output_tokens"] = usage["output_tokens"]
    result["estimated_cost_usd"] = usage["estimated_cost_usd"]
    result["billed_cost_usd"] = None
    if usage["cloud_calls"] == 0:
        result["estimated_cost_note"] = "No cloud AI call was made for this answer."
    elif usage["estimated_cost_usd"] is None:
        result["estimated_cost_note"] = "A price or a token count was not available, so cost is unknown."
    elif any(event.get("provider") == "openrouter" for event in events):
        result["estimated_cost_note"] = (
            "Sum of OpenRouter's reported charge and any Gemini embedding estimate. "
            "Free OpenRouter models report $0. Gemini billing is not reported by its API."
        )
    else:
        result["estimated_cost_note"] = (
            "Paid-tier list-price equivalent, including embedding calls. "
            "Actual billed cost is not reported by the API and is $0 only if the key is on the free tier."
        )


SUGGESTED_QUESTIONS = [
    "Who are the contracting parties?",
    "What is the effective date?",
    "What is the governing law?",
    "What are the payment terms?",
    "What are the confidentiality obligations?",
    "What are the termination conditions?",
    "What are the renewal conditions?",
]
