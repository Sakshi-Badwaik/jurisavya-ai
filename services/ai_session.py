"""Request-scoped AI routing: which provider generates, which key is used, and how evidence is retrieved.

AI Model Studio keeps a user's key in browser memory and sends it with each AI request in headers.
The route built here lives for one request. Keys are never stored in SQLite, logs, or settings.
Without Studio headers the administrator's `.env` configuration applies, as before.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from services.access import is_authorized
from services.chat_gateway import ChatGateway
from services.errors import DocumentError
from services.llm_gateway import LLMGateway
from services.openrouter_gateway import OpenRouterGateway, model_problem
from services.providers import PROVIDER_IDS, get_provider, validate_model

HEADER_PROVIDER = "x-ai-provider"
HEADER_KEY = "x-ai-key"
HEADER_MODEL = "x-ai-model"
HEADER_CONSENT = "x-ai-consent"
HEADER_RETRIEVAL = "x-ai-retrieval"
HEADER_LEXICAL = "x-ai-lexical-fallback"
HEADER_MODE = "x-ai-mode"

PROVIDERS = PROVIDER_IDS
KEY_FORMAT = re.compile(r"^[\x21-\x7e]{8,512}$")


@dataclass
class AIRoute:
    enabled: bool
    provider: str | None = None
    key_source: str | None = None
    requested_model: str | None = None
    retrieval: str = "semantic"
    allow_lexical_fallback: bool = False
    generator: object | None = None
    embedder: object | None = None
    embedding_model: str | None = None
    origin: str = "admin"

    def public(self) -> dict:
        return {
            "enabled": self.enabled,
            "provider": self.provider,
            "key_source": self.key_source,
            "requested_model": self.requested_model,
            "retrieval": self.retrieval,
            "allow_lexical_fallback": self.allow_lexical_fallback,
            "embedding_model": self.embedding_model,
            "origin": self.origin,
        }


def legacy_route(settings, gateway) -> AIRoute:
    """The Gemini path used before AI Model Studio: one gateway embeds and generates."""
    if settings is None or gateway is None or not settings.ai_enabled:
        return AIRoute(enabled=False)
    return AIRoute(
        enabled=True,
        provider=getattr(gateway, "provider", "gemini"),
        key_source="admin",
        requested_model=settings.gemini_model or None,
        retrieval="semantic",
        allow_lexical_fallback=settings.ai_lexical_fallback,
        generator=gateway,
        embedder=gateway,
        embedding_model=settings.gemini_embedding_model or None,
    )


def default_route(ctx) -> AIRoute:
    settings = ctx.settings
    if not settings.ai_enabled:
        return AIRoute(enabled=False)
    if settings.ai_provider != "openrouter":
        return legacy_route(settings, ctx.gateway)
    embedder = _admin_embedder(ctx)
    generator = OpenRouterGateway(
        settings, api_key=settings.openrouter_api_key, key_source="admin", client=ctx.http, retry_delay=_delay(ctx)
    )
    return AIRoute(
        enabled=True,
        provider="openrouter",
        key_source="admin",
        requested_model=generator.model,
        retrieval="semantic" if embedder else "lexical",
        allow_lexical_fallback=settings.ai_lexical_fallback,
        generator=generator,
        embedder=embedder,
        embedding_model=settings.gemini_embedding_model if embedder else None,
    )


def resolve_route(ctx, headers) -> AIRoute:
    """Build the route for one request.

    Hosted mode has no operator default. A hosted AI call needs the visitor's own key, consent,
    and a supported provider. Local mode still uses the administrator `.env` route when no
    provider header is present.
    """
    settings = ctx.settings
    provider = (headers.get(HEADER_PROVIDER) or "").strip().lower()
    if not settings.studio_enabled:
        return AIRoute(enabled=False)
    if (headers.get(HEADER_MODE) or "").strip().lower() == "extractive":
        # The user chose extractive mode for this tab. No provider is called, including the administrator default.
        return AIRoute(enabled=False, origin="user_extractive")
    if not provider:
        return AIRoute(enabled=False) if settings.hosted else default_route(ctx)
    return studio_route(ctx, headers, provider)


def studio_route(ctx, headers, provider: str) -> AIRoute:
    settings = ctx.settings
    if not settings.studio_enabled:
        raise DocumentError("AI Settings are disabled in this deployment.", status_code=403)
    spec = get_provider(provider)
    if spec is None:
        raise DocumentError("Choose a supported provider.")
    if (headers.get(HEADER_CONSENT) or "").strip().lower() != "granted":
        raise DocumentError("External AI requests need your consent in AI Settings.", status_code=428)
    key = (headers.get(HEADER_KEY) or "").strip()
    if key and not KEY_FORMAT.fullmatch(key):
        # The key is never echoed, even when it is malformed.
        raise DocumentError("The API key format is not valid.")
    model = (headers.get(HEADER_MODEL) or "").strip()
    retrieval = (headers.get(HEADER_RETRIEVAL) or ("lexical" if settings.hosted else "semantic")).strip().lower()
    if retrieval not in {"semantic", "lexical"}:
        raise DocumentError("Retrieval must be semantic or lexical.")
    allow_lexical = (headers.get(HEADER_LEXICAL) or "").strip().lower() == "allowed"
    authorized = is_authorized(settings, headers)
    admin_key = settings.admin_key_for(provider) if authorized and not settings.hosted else ""
    if settings.hosted:
        if not key:
            raise DocumentError("Enter your own API key. This workspace has no shared key for this provider.")
        if retrieval != "lexical":
            # Hosted mode has no vector index to write to, and re-embedding every chunk per question is not viable.
            raise DocumentError("The hosted workspace uses lexical retrieval. Semantic retrieval is available when the project runs locally.")
        admin_key = ""

    if provider == "openrouter":
        if key:
            key_source = "user"
        elif admin_key:
            key, key_source = admin_key, "admin"
        else:
            raise DocumentError("Enter an OpenRouter API key, or set OPENROUTER_API_KEY with AI_ENABLED=true in .env.")
        model = model or settings.openrouter_model
        problem = model_problem(model, settings.openrouter_free_only)
        if problem:
            raise DocumentError(problem)
        generator = OpenRouterGateway(
            settings, api_key=key, model=model, key_source=key_source, client=ctx.http, retry_delay=_delay(ctx)
        )
        embedder = _admin_embedder(ctx) if retrieval == "semantic" else None
    elif provider == "gemini":
        model = model or settings.gemini_model or spec.default_model
        problem = validate_model(spec, model)
        if problem:
            raise DocumentError(problem)
        if key:
            key_source = "user"
            generator = LLMGateway(
                settings, client=ctx.http, retry_delay=_delay(ctx), api_key=key, model=model, key_source="user"
            )
            embedder = generator if retrieval == "semantic" and settings.gemini_embedding_model else None
        elif admin_key:
            key_source = "admin"
            generator = (
                ctx.gateway
                if model == settings.gemini_model
                else LLMGateway(settings, client=ctx.http, retry_delay=_delay(ctx), model=model)
            )
            embedder = _admin_embedder(ctx) if retrieval == "semantic" else None
        else:
            raise DocumentError("Enter a Gemini API key, or set GEMINI_API_KEY with AI_ENABLED=true in .env.")
    else:
        model = model or spec.default_model
        problem = validate_model(spec, model)
        if problem:
            raise DocumentError(problem)
        if not key:
            raise DocumentError(f"Enter your own {spec.label} API key.")
        key_source = "user"
        generator = ChatGateway(
            settings, spec, api_key=key, model=model, key_source=key_source, client=ctx.http, retry_delay=_delay(ctx)
        )
        embedder = _admin_embedder(ctx) if retrieval == "semantic" else None
    return AIRoute(
        enabled=True,
        provider=provider,
        key_source=key_source,
        requested_model=model,
        retrieval=retrieval,
        allow_lexical_fallback=allow_lexical,
        generator=generator,
        embedder=embedder,
        embedding_model=settings.gemini_embedding_model if embedder else None,
        origin="studio",
    )


def _delay(ctx) -> float:
    return getattr(ctx, "retry_delay", 1.0)


def _admin_embedder(ctx):
    settings = ctx.settings
    if settings.ai_enabled and settings.gemini_api_key and settings.gemini_embedding_model:
        return ctx.gateway
    return None
