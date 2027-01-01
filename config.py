"""Runtime configuration for local extractive mode and the hosted demo."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent

# Do not override variables already set by the process or tests.
load_dotenv(ROOT / ".env", override=False)

DISCLAIMER = (
    "Jurisavya AI provides AI-assisted document analysis and legal information. "
    "It is not a substitute for advice from a qualified legal professional. "
    "All findings should be independently reviewed before use."
)

ABSTAIN_MESSAGE = (
    "I could not find sufficient information in the available document to answer this question reliably."
)

TAGLINE = "Legal Intelligence. Delivered with Clarity."

MIN_ACCESS_TOKEN_LENGTH = 24


def _truthy(value: str | None) -> bool:
    return (value or "").strip().lower() in {"1", "true", "yes", "on"}


def _optional_float(name: str) -> float | None:
    raw = (os.environ.get(name) or "").strip()
    if not raw:
        return None
    try:
        return float(raw)
    except ValueError:
        return None


@dataclass(frozen=True)
class Settings:
    app_name: str
    mode: str
    database_path: Path
    ai_enabled: bool
    ai_provider: str
    gemini_api_key: str
    gemini_model: str
    gemini_embedding_model: str
    embedding_dimensions: int
    top_k: int
    max_upload_bytes: int
    chunk_words: int
    chunk_overlap: int
    seed_samples: bool
    input_usd_per_million: float | None
    output_usd_per_million: float | None
    embed_usd_per_million: float | None
    root: Path
    sample_dir: Path
    openrouter_api_key: str = ""
    openrouter_model: str = "openrouter/free"
    openrouter_free_only: bool = True
    ai_lexical_fallback: bool = False
    hosted_byok_enabled: bool = False
    hosted_ai_requests_per_minute: int = 10
    workspace_access_token: str = ""
    hosted_admin_ai_enabled: bool = False

    @property
    def hosted(self) -> bool:
        return self.mode == "hosted"

    @property
    def hosted_byok(self) -> bool:
        """Any hosted visitor may bring their own key. Administrator keys are never used for public visitors."""
        return self.mode == "hosted" and self.hosted_byok_enabled

    @property
    def workspace_protected(self) -> bool:
        """Hosted deployment with a workspace access code. Unlocked tabs get uploads and AI Settings."""
        return self.mode == "hosted" and bool(self.workspace_access_token)

    @property
    def hosted_admin_ai(self) -> bool:
        """Operator keys may serve hosted requests, but only requests that carry the workspace access code."""
        return self.workspace_protected and self.hosted_admin_ai_enabled

    def admin_key_for(self, provider: str) -> str:
        key = self.openrouter_api_key if provider == "openrouter" else self.gemini_api_key
        if self.mode == "local":
            return key if self.ai_enabled else ""
        return key if self.hosted_admin_ai else ""

    @property
    def gemini_ready(self) -> bool:
        """Administrator Gemini credentials are configured and cloud AI is switched on."""
        return self.ai_enabled and bool(self.gemini_api_key)

    @property
    def openrouter_ready(self) -> bool:
        return self.ai_enabled and bool(self.openrouter_api_key)

    @property
    def studio_enabled(self) -> bool:
        """AI Settings exist locally, and when hosted only with HOSTED_BYOK_ENABLED or a workspace access code."""
        return self.mode == "local" or self.hosted_byok or self.workspace_protected

    @property
    def uploads_enabled(self) -> bool:
        return self.mode == "local"

    @property
    def disclaimer(self) -> str:
        return DISCLAIMER


def load_settings() -> Settings:
    """Load settings. Vercel, or APP_MODE=hosted, always forces the public demo."""
    vercel = bool((os.environ.get("VERCEL") or "").strip())
    requested = (os.environ.get("APP_MODE") or "local").strip().lower()
    mode = "hosted" if vercel or requested == "hosted" else "local"

    key = (os.environ.get("GEMINI_API_KEY") or "").strip()
    openrouter_key = (os.environ.get("OPENROUTER_API_KEY") or "").strip()
    provider = (os.environ.get("AI_PROVIDER") or "gemini").strip().lower() or "gemini"
    if provider not in {"gemini", "openrouter"}:
        provider = "gemini"
    provider_key = openrouter_key if provider == "openrouter" else key
    # A missing flag, a hosted deploy, or a missing key all keep cloud calls off.
    ai_enabled = mode == "local" and _truthy(os.environ.get("AI_ENABLED")) and bool(provider_key)
    free_only_raw = (os.environ.get("OPENROUTER_FREE_ONLY") or "true").strip()

    database = os.environ.get("DATABASE_PATH") or "data/jurisavya.db"
    database_path = Path(database)
    if not database_path.is_absolute():
        database_path = ROOT / database_path

    max_mb = float(os.environ.get("MAX_UPLOAD_MB") or "4")
    if mode == "hosted":
        # Vercel rejects request bodies above 4.5 MB before they reach the function.
        max_mb = min(max_mb, 4.0)
    token = (os.environ.get("WORKSPACE_ACCESS_TOKEN") or "").strip() if mode == "hosted" else ""
    if len(token) < MIN_ACCESS_TOKEN_LENGTH:
        token = ""
    hosted_admin = bool(token) and _truthy(os.environ.get("HOSTED_ADMIN_AI_ENABLED"))
    # Operator keys reach a hosted process only when they can be gated by the access code.
    keep_keys = mode == "local" or hosted_admin
    return Settings(
        app_name=(os.environ.get("APP_NAME") or "Jurisavya AI").strip() or "Jurisavya AI",
        mode=mode,
        database_path=database_path,
        ai_enabled=ai_enabled,
        ai_provider=provider,
        gemini_api_key=key if keep_keys else "",
        gemini_model=(os.environ.get("GEMINI_MODEL") or "").strip(),
        gemini_embedding_model=(os.environ.get("GEMINI_EMBEDDING_MODEL") or "").strip(),
        embedding_dimensions=int(os.environ.get("EMBEDDING_DIMENSIONS") or "768"),
        top_k=max(1, int(os.environ.get("TOP_K") or "5")),
        max_upload_bytes=int(max_mb * 1024 * 1024),
        chunk_words=int(os.environ.get("CHUNK_WORDS") or "400"),
        chunk_overlap=int(os.environ.get("CHUNK_OVERLAP") or "50"),
        seed_samples=mode == "local" and _truthy(os.environ.get("SEED_SAMPLES", "true")),
        input_usd_per_million=_optional_float("GEMINI_INPUT_USD_PER_MILLION"),
        output_usd_per_million=_optional_float("GEMINI_OUTPUT_USD_PER_MILLION"),
        embed_usd_per_million=_optional_float("GEMINI_EMBED_USD_PER_MILLION"),
        root=ROOT,
        sample_dir=ROOT / "sample_documents",
        openrouter_api_key=openrouter_key if keep_keys else "",
        openrouter_model=(os.environ.get("OPENROUTER_MODEL") or "openrouter/free").strip() or "openrouter/free",
        # Free-only is the default. Anything other than an explicit false keeps it on.
        openrouter_free_only=free_only_raw.lower() not in {"0", "false", "no", "off"},
        ai_lexical_fallback=_truthy(os.environ.get("AI_LEXICAL_FALLBACK")),
        hosted_byok_enabled=mode == "hosted" and _truthy(os.environ.get("HOSTED_BYOK_ENABLED")),
        hosted_ai_requests_per_minute=max(1, int(os.environ.get("HOSTED_AI_REQUESTS_PER_MINUTE") or "10")),
        workspace_access_token=token,
        hosted_admin_ai_enabled=hosted_admin,
    )


def public_config(settings: Settings) -> dict:
    """Configuration safe to show in the browser. Never includes secrets."""
    return {
        "app_name": settings.app_name,
        "tagline": TAGLINE,
        "mode": settings.mode,
        "ai_enabled": settings.ai_enabled,
        "ai_provider": settings.ai_provider if settings.ai_enabled else None,
        "model": (settings.openrouter_model if settings.ai_provider == "openrouter" else settings.gemini_model) or None,
        "studio_enabled": settings.studio_enabled,
        "hosted_byok": settings.hosted_byok,
        "workspace_protected": settings.workspace_protected,
        "hosted_admin_ai": settings.hosted_admin_ai,
        "session_documents": settings.workspace_protected,
        "copilot_modes": ["document", "knowledge", "extractive"] if settings.studio_enabled or settings.ai_enabled else ["extractive"],
        "semantic_retrieval_available": settings.ai_enabled
        and bool(settings.gemini_api_key)
        and bool(settings.gemini_embedding_model),
        "embedding_model": settings.gemini_embedding_model or None,
        "embedding_dimensions": settings.embedding_dimensions,
        "top_k": settings.top_k,
        "max_upload_mb": settings.max_upload_bytes / (1024 * 1024),
        "uploads_enabled": settings.uploads_enabled,
        "metrics_scope": "database" if settings.mode == "local" else "session",
        "disclaimer": DISCLAIMER,
        "answer_mode": "extractive" if not settings.ai_enabled else "cloud_ai",
        "prices_configured": {
            "generation": settings.input_usd_per_million is not None and settings.output_usd_per_million is not None,
            "embedding": settings.embed_usd_per_million is not None,
        },
    }
