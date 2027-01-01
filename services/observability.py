"""Per-request trace of AI and retrieval events.

Events hold metadata only: operation, model, timing, token counts, chunk ids, and a
short error label. They never hold API keys, prompts, questions, or document text.
"""

from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar

CLOUD_OPERATIONS = {
    "embed_document",
    "embed_query",
    "generate_answer",
    "generate_contract_review",
    "generate_explanation",
    "test_connection",
}

_trace: ContextVar[list[dict] | None] = ContextVar("jurisavya_trace", default=None)


@contextmanager
def collect():
    events: list[dict] = []
    token = _trace.set(events)
    try:
        yield events
    finally:
        _trace.reset(token)


def record(event: dict) -> None:
    events = _trace.get()
    if events is not None:
        events.append(dict(event))


def estimate_event_cost(settings, event: dict) -> float | None:
    """Paid-tier list-price equivalent for one call. None when a price or a token count is unknown."""
    operation = event.get("operation")
    if operation not in CLOUD_OPERATIONS or event.get("status") != "ok":
        return None
    if event.get("provider") == "openrouter":
        # OpenRouter reports the charge for each request. Configured Gemini prices do not apply.
        return event.get("provider_cost_usd")
    if event.get("provider") not in (None, "gemini"):
        # Other providers do not use the Gemini price card. Unknown cost stays unknown.
        return None
    if operation.startswith("embed"):
        if settings.embed_usd_per_million is None or event.get("input_tokens") is None:
            return None
        return event["input_tokens"] / 1_000_000 * settings.embed_usd_per_million
    if settings.input_usd_per_million is None or settings.output_usd_per_million is None:
        return None
    if event.get("input_tokens") is None or event.get("output_tokens") is None:
        return None
    # Thinking tokens are billed at the output rate.
    output = event["output_tokens"] + (event.get("thought_tokens") or 0)
    return (
        event["input_tokens"] / 1_000_000 * settings.input_usd_per_million
        + output / 1_000_000 * settings.output_usd_per_million
    )


def summarize(events: list[dict]) -> dict:
    """Roll up one request's cloud calls. Cost is None unless every cloud call was priced."""
    cloud = [event for event in events if event.get("operation") in CLOUD_OPERATIONS]
    ok = [event for event in cloud if event.get("status") == "ok"]

    def total(key: str, rows: list[dict]) -> int | None:
        values = [row.get(key) for row in rows]
        if not rows or any(value is None for value in values):
            return None
        return sum(values)

    generations = [event for event in ok if event["operation"].startswith(("generate", "test_connection"))]
    embeds = [event for event in ok if event["operation"].startswith("embed")]
    costs = [event.get("estimated_cost_usd") for event in ok]
    cost = sum(costs) if ok and all(value is not None for value in costs) else None
    return {
        "cloud_calls": len(cloud),
        "cloud_errors": len(cloud) - len(ok),
        "embedding_calls": len([event for event in cloud if event["operation"].startswith("embed")]),
        "generation_calls": len([event for event in cloud if event["operation"].startswith("generate")]),
        "input_tokens": total("input_tokens", generations),
        "output_tokens": total("output_tokens", generations),
        "thought_tokens": total("thought_tokens", generations) if generations else None,
        "embedding_tokens": total("input_tokens", embeds),
        "estimated_cost_usd": cost,
    }


def public_events(events: list[dict]) -> list[dict]:
    keep = (
        "operation", "provider", "key_source", "requested_model", "model", "status", "http_status", "latency_ms",
        "attempts", "input_tokens", "output_tokens", "thought_tokens", "estimated_cost_usd", "provider_cost_usd",
        "retrieval_method", "chunk_ids", "error", "error_kind",
    )
    return [{key: event.get(key) for key in keep if key in event} for event in events]
