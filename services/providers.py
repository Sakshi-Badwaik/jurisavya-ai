"""Fixed provider endpoints. Callers cannot supply a base URL.

OpenRouter free-only mode stays the default. Every other provider can charge the key's account.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

GEMINI_MODEL_ID = re.compile(r"^gemini[a-z0-9.-]{1,80}$")
MODEL_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/-]{0,160}$")

CHARGE_NOTICE = (
    "OpenRouter free-only mode is on by default and allows only openrouter/free and verified :free models. "
    "Every other provider can charge the account that owns the API key. Jurisavya AI does not pay those charges."
)


@dataclass(frozen=True)
class ProviderSpec:
    id: str
    label: str
    style: str
    base_url: str
    host: str
    chat_path: str
    models_path: str
    default_model: str
    note: str
    capabilities: tuple[str, ...] = ("generation",)
    model_prefix: str = ""
    require_slash: bool = False
    structured: str = "json_object"
    billable: bool = True

    @property
    def chat_url(self) -> str:
        return self.base_url.rstrip("/") + self.chat_path

    @property
    def models_url(self) -> str:
        return self.base_url.rstrip("/") + self.models_path


def _spec(**kwargs) -> ProviderSpec:
    return ProviderSpec(**kwargs)


PROVIDERS: tuple[ProviderSpec, ...] = (
    _spec(
        id="gemini",
        label="Google Gemini",
        style="gemini",
        base_url="https://generativelanguage.googleapis.com/v1beta",
        host="generativelanguage.googleapis.com",
        chat_path="/models",
        models_path="/models",
        default_model="gemini-3.5-flash-lite",
        capabilities=("generation", "embeddings"),
        model_prefix="gemini",
        structured="gemini",
        note="Generation and embeddings. Google does not report free-tier status. Requests can charge the Google account that owns this key.",
    ),
    _spec(
        id="openrouter",
        label="OpenRouter",
        style="openrouter",
        base_url="https://openrouter.ai/api/v1",
        host="openrouter.ai",
        chat_path="/chat/completions",
        models_path="/models",
        default_model="openrouter/free",
        structured="json_schema",
        billable=False,
        note="Generation only. Free-only mode allows openrouter/free and verified :free models.",
    ),
    _spec(
        id="openai",
        label="OpenAI",
        style="openai",
        base_url="https://api.openai.com/v1",
        host="api.openai.com",
        chat_path="/chat/completions",
        models_path="/models",
        default_model="gpt-4.1-mini",
        note="Chat completions at api.openai.com. Requests can charge the OpenAI account that owns this key. List models before relying on the suggested model.",
    ),
    _spec(
        id="anthropic",
        label="Anthropic Claude",
        style="anthropic",
        base_url="https://api.anthropic.com/v1",
        host="api.anthropic.com",
        chat_path="/messages",
        models_path="/models",
        default_model="claude-haiku-4-5",
        model_prefix="claude",
        structured="prompt",
        note="Messages API at api.anthropic.com. Requests can charge the Anthropic account that owns this key.",
    ),
    _spec(
        id="groq",
        label="Groq",
        style="openai",
        base_url="https://api.groq.com/openai/v1",
        host="api.groq.com",
        chat_path="/chat/completions",
        models_path="/models",
        default_model="llama-3.3-70b-versatile",
        note="OpenAI-compatible chat at api.groq.com. Requests can charge or draw down the Groq account that owns this key.",
    ),
    _spec(
        id="deepseek",
        label="DeepSeek",
        style="openai",
        base_url="https://api.deepseek.com",
        host="api.deepseek.com",
        chat_path="/chat/completions",
        models_path="/models",
        default_model="deepseek-chat",
        model_prefix="deepseek",
        note="OpenAI-compatible chat at api.deepseek.com. Requests can charge the DeepSeek account that owns this key.",
    ),
    _spec(
        id="mistral",
        label="Mistral AI",
        style="openai",
        base_url="https://api.mistral.ai/v1",
        host="api.mistral.ai",
        chat_path="/chat/completions",
        models_path="/models",
        default_model="mistral-small-latest",
        note="OpenAI-compatible chat at api.mistral.ai. Requests can charge the Mistral account that owns this key.",
    ),
    _spec(
        id="together",
        label="Together AI",
        style="openai",
        base_url="https://api.together.xyz/v1",
        host="api.together.xyz",
        chat_path="/chat/completions",
        models_path="/models",
        default_model="meta-llama/Llama-3.3-70B-Instruct-Turbo",
        note="OpenAI-compatible chat at api.together.xyz. Requests can charge the Together account that owns this key.",
    ),
    _spec(
        id="xai",
        label="xAI Grok",
        style="openai",
        base_url="https://api.x.ai/v1",
        host="api.x.ai",
        chat_path="/chat/completions",
        models_path="/models",
        default_model="grok-3",
        model_prefix="grok",
        note="OpenAI-compatible chat at api.x.ai. Requests can charge the xAI account that owns this key.",
    ),
    _spec(
        id="cerebras",
        label="Cerebras",
        style="openai",
        base_url="https://api.cerebras.ai/v1",
        host="api.cerebras.ai",
        chat_path="/chat/completions",
        models_path="/models",
        default_model="llama-3.3-70b",
        structured="prompt",
        note="OpenAI-compatible chat at api.cerebras.ai. Requests can charge the Cerebras account that owns this key.",
    ),
    _spec(
        id="huggingface",
        label="Hugging Face",
        style="openai",
        base_url="https://router.huggingface.co/v1",
        host="router.huggingface.co",
        chat_path="/chat/completions",
        models_path="/models",
        default_model="meta-llama/Llama-3.1-8B-Instruct",
        require_slash=True,
        structured="prompt",
        note="OpenAI-compatible router at router.huggingface.co. Requests can charge or use included credits on the Hugging Face account that owns this key.",
    ),
)

BY_ID = {spec.id: spec for spec in PROVIDERS}
PROVIDER_IDS = tuple(spec.id for spec in PROVIDERS)

_SKIP = ("embed", "whisper", "tts", "dall-e", "moderation", "image", "audio", "realtime", "transcri", "speech")


def get_provider(provider_id: str) -> ProviderSpec | None:
    return BY_ID.get(provider_id)


def validate_model(spec: ProviderSpec, model: str) -> str | None:
    """Return why a model id is rejected, or None. No network call."""
    if spec.id == "gemini":
        if not model or not GEMINI_MODEL_ID.fullmatch(model):
            return "Choose a Gemini model id, for example gemini-3.5-flash-lite."
        return None
    if not model or not MODEL_ID.fullmatch(model) or ".." in model or "//" in model or model.startswith(("/", ".")):
        return f"The {spec.label} model id is not valid."
    if spec.model_prefix and not model.startswith(spec.model_prefix):
        return f"Choose a {spec.label} model id starting with {spec.model_prefix}."
    if spec.require_slash and model.count("/") != 1:
        return f"Choose a {spec.label} model id in organization/name form."
    return None


def looks_like_chat_model(model_id: str) -> bool:
    lowered = model_id.lower()
    return bool(model_id) and not any(token in lowered for token in _SKIP)
