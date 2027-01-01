"""AI Model Studio: provider status, free-model discovery, and an explicit connection test.

Keys arrive in request headers from browser memory, are used for this request only, and are
never stored or returned. Discovery and the connection test run only with the consent header.
"""

import time
import uuid

from fastapi import APIRouter, Depends, Request

from routes.deps import get_ctx
from services import observability
from services.ai_session import HEADER_MODEL, HEADER_PROVIDER, default_route, studio_route
from services.errors import DocumentError, GatewayError
from services.failures import describe

router = APIRouter(prefix="/api/ai", tags=["ai-model-studio"])

CONSENT_TEXT = (
    "When you activate a provider, the question and the retrieved excerpts of the selected synthetic document "
    "are sent to that provider. With Gemini semantic retrieval, the question and any unindexed chunks are also "
    "sent to Google for embedding. Free tiers may use submitted text to improve their services. "
    "Use synthetic documents only."
)
KEY_POLICY = (
    "Your key stays in this browser tab's memory and is sent with each AI request in a header. "
    "The server uses it for that request only. It is not written to the database, logs, browser storage, or URLs. "
    "Reloading the page forgets it."
)


def _require_studio(ctx) -> None:
    if not ctx.settings.studio_enabled:
        raise DocumentError("AI Model Studio is disabled in the hosted demo.", status_code=403)


@router.get("/providers")
def providers(ctx=Depends(get_ctx)):
    _require_studio(ctx)
    settings = ctx.settings
    return {
        "studio_enabled": True,
        "default_route": default_route(ctx).public(),
        "semantic_retrieval_available": bool(
            settings.ai_enabled and settings.gemini_api_key and settings.gemini_embedding_model
        ),
        "embedding_model": settings.gemini_embedding_model or None,
        "providers": [
            {
                "id": "gemini",
                "label": "Google Gemini",
                "admin_key_configured": settings.gemini_ready,
                "default_model": settings.gemini_model or None,
                "capabilities": ["generation", "embeddings"],
                "free_only": None,
                "note": "Google does not report per-model free-tier status or billing through the API.",
            },
            {
                "id": "openrouter",
                "label": "OpenRouter",
                "admin_key_configured": settings.openrouter_ready,
                "default_model": settings.openrouter_model,
                "capabilities": ["generation"],
                "free_only": settings.openrouter_free_only,
                "note": "Generation only. Retrieval uses Gemini embeddings or local lexical ranking.",
            },
        ],
        "consent_text": CONSENT_TEXT,
        "key_policy": KEY_POLICY,
    }


@router.post("/models")
def discover_models(request: Request, ctx=Depends(get_ctx)):
    _require_studio(ctx)
    route = _route(ctx, request, with_model=False)
    with observability.collect() as events:
        try:
            models = route.generator.list_models()
            error = None
        except GatewayError as exc:
            models, error, failure = [], str(exc), describe(exc)
        else:
            failure = None
    _store(ctx, events)
    return {
        "provider": route.provider,
        "key_source": route.key_source,
        "free_only": ctx.settings.openrouter_free_only if route.provider == "openrouter" else None,
        "models": models,
        "error": error,
        "failure": failure,
        "note": (
            "Only models with zero listed prices and a :free id, plus the free router, are shown."
            if route.provider == "openrouter" and ctx.settings.openrouter_free_only
            else "Models that support generateContent for this key. Free-tier status is not reported by Google."
        ),
    }


@router.post("/test")
def test_connection(request: Request, ctx=Depends(get_ctx)):
    _require_studio(ctx)
    route = _route(ctx, request, with_model=True)
    started = time.perf_counter()
    with observability.collect() as events:
        try:
            result = route.generator.test_connection()
            ok, error = True, None
        except GatewayError as exc:
            result, ok, error, failure = {}, False, str(exc), describe(exc)
        else:
            failure = None
    _store(ctx, events)
    return {
        "ok": ok,
        "error": error,
        "failure": failure,
        "provider": route.provider,
        "key_source": route.key_source,
        "requested_model": route.requested_model,
        "returned_model": result.get("returned_model"),
        "input_tokens": result.get("input_tokens"),
        "output_tokens": result.get("output_tokens"),
        "provider_cost_usd": result.get("provider_cost_usd"),
        "latency_ms": int((time.perf_counter() - started) * 1000),
        "ai_calls": observability.public_events(events),
        "note": "One synthetic prompt was sent. No document text was included.",
    }


def _route(ctx, request: Request, *, with_model: bool):
    headers = {key.lower(): value for key, value in request.headers.items()}
    provider = (headers.get(HEADER_PROVIDER) or "").strip().lower()
    if not with_model:
        headers.pop(HEADER_MODEL, None)
        if provider == "gemini" and not ctx.settings.gemini_model:
            headers[HEADER_MODEL] = "gemini-3.5-flash-lite"
    # Discovery and tests only need the generator. Lexical retrieval avoids building an embedder.
    headers["x-ai-retrieval"] = "lexical"
    return studio_route(ctx, headers, provider)


def _store(ctx, events: list[dict]) -> None:
    if ctx.settings.mode == "local" and ctx.repo.writes_enabled and events:
        ctx.repo.add_ai_events(events, source="studio", request_id=str(uuid.uuid4()), document_id=None)
