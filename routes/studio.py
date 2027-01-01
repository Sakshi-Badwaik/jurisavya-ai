"""AI Model Studio: provider status, free-model discovery, and an explicit connection test.

Keys arrive in request headers from browser memory, are used for this request only, and are
never stored or returned. Discovery and the connection test run only with the consent header.
"""

import time
import uuid

from fastapi import APIRouter, Depends, Request

from routes.deps import get_ctx, is_authorized, limit_hosted_ai
from services import observability
from services.ai_session import HEADER_MODEL, HEADER_PROVIDER, default_route, studio_route
from services.providers import CHARGE_NOTICE, PROVIDERS, get_provider
from services.errors import DocumentError, GatewayError
from services.failures import describe

router = APIRouter(prefix="/api/ai", tags=["ai-model-studio"])

CONSENT_TEXT = (
    "When you connect a provider, Talk to Document and contract review send your question and retrieved excerpts "
    "of the selected document to that provider. With Gemini semantic retrieval, unindexed chunks are also sent to "
    "Google for embedding. Talk to Agent sends only your messages in that conversation, never a document. "
    "Provider free tiers may use submitted text to improve their services. "
    "OpenRouter free-only mode is on unless the operator turns it off. Other providers can charge the account that owns the API key. "
    "Do not send confidential documents."
)
HOSTED_NOTE = (
    "This workspace is open. Retrieval is lexical, AI requests are rate limited per connection, and nothing you send is "
    "stored on the server. Use your own API key. Operator keys are not available. "
    "OpenRouter free-only mode is on. Other providers can charge the account that owns the key."
)
KEY_POLICY = (
    "Your key stays in this browser tab's memory and is sent with each AI request in a header. "
    "The server uses it for that request only. It is not written to the database, logs, IndexedDB, localStorage, sessionStorage, or URLs. "
    "Refreshing the page forgets the key. A saved provider and model preference can be restored, and you enter the key again."
)


def _require_studio(ctx) -> None:
    if not ctx.settings.studio_enabled:
        raise DocumentError("AI Settings are disabled in this public deployment.", status_code=403)


@router.get("/providers")
def providers(request: Request, ctx=Depends(get_ctx)):
    _require_studio(ctx)
    settings = ctx.settings
    authorized = is_authorized(request)
    return {
        "studio_enabled": True,
        "hosted": settings.hosted,
        "authorized": authorized,
        "byok_allowed": not settings.hosted or settings.hosted_byok or authorized,
        "hosted_note": HOSTED_NOTE if settings.hosted else None,
        "retrieval_options": ["lexical"] if settings.hosted else ["semantic", "lexical"],
        "default_route": default_route(ctx).public(),
        "preferred_provider": "gemini",
        "semantic_retrieval_available": bool(
            settings.ai_enabled and settings.gemini_api_key and settings.gemini_embedding_model
        ),
        "embedding_model": settings.gemini_embedding_model or None,
        "providers": [_public_provider(settings, spec, authorized) for spec in PROVIDERS],
        "consent_text": CONSENT_TEXT,
        "key_policy": KEY_POLICY,
        "charge_notice": CHARGE_NOTICE if settings.openrouter_free_only else (
            "OpenRouter free-only mode is off, so OpenRouter requests can charge that account. "
            "Every other provider can also charge the account that owns the API key."
        ),
    }


def _public_provider(settings, spec, authorized: bool) -> dict:
    default = spec.default_model
    note = spec.note
    free_only = None
    billable = spec.billable
    if spec.id == "gemini" and settings.gemini_model:
        default = settings.gemini_model
    if spec.id == "openrouter":
        default = settings.openrouter_model
        free_only = settings.openrouter_free_only
        billable = not settings.openrouter_free_only
        note = (
            "Free-only mode is on: only openrouter/free and verified :free models. A response is kept only when it is verified free."
            if settings.openrouter_free_only
            else "Free-only mode is off. Requests can charge the OpenRouter account that owns this key."
        )
    return {
        "id": spec.id,
        "label": spec.label,
        "admin_key_configured": bool(authorized and settings.admin_key_for(spec.id)),
        "default_model": default,
        "capabilities": list(spec.capabilities),
        "free_only": free_only,
        "billable": billable,
        "note": note,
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
        "note": _discovery_note(route.provider, ctx.settings),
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


def _discovery_note(provider: str, settings) -> str:
    if provider == "openrouter" and settings.openrouter_free_only:
        return "Only models with zero listed prices and a :free id, plus the free router, are shown."
    if provider == "gemini":
        return "Models that support generateContent for this key. Free-tier status is not reported by Google."
    label = get_provider(provider).label if get_provider(provider) else provider
    return f"Models reported by {label} for this key. Billing is not estimated. Requests can charge that account."


def _route(ctx, request: Request, *, with_model: bool):
    headers = {key.lower(): value for key, value in request.headers.items()}
    provider = (headers.get(HEADER_PROVIDER) or "").strip().lower()
    if not with_model:
        headers.pop(HEADER_MODEL, None)
        if provider == "gemini" and not ctx.settings.gemini_model:
            headers[HEADER_MODEL] = "gemini-3.5-flash-lite"
    # Discovery and tests only need the generator. Lexical retrieval avoids building an embedder.
    headers["x-ai-retrieval"] = "lexical"
    is_authorized(request)
    route = studio_route(ctx, headers, provider)
    limit_hosted_ai(request)
    return route


def _store(ctx, events: list[dict]) -> None:
    if ctx.settings.mode == "local" and ctx.repo.writes_enabled and events:
        ctx.repo.add_ai_events(events, source="studio", request_id=str(uuid.uuid4()), document_id=None)
