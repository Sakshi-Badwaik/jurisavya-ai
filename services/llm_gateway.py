"""Gemini REST gateway for generation and embeddings. No call is made unless the caller invokes it."""

from __future__ import annotations

import json
import time
from dataclasses import dataclass

import httpx

from services import observability
from services.errors import GatewayError
from services.failures import is_block_page, kind_of, transport_kind

API_BASE = "https://generativelanguage.googleapis.com/v1beta/models/"
CONNECTION_TEST_PROMPT = "This is a connection test with synthetic text. Reply with the single word OK."


@dataclass
class Generation:
    text: str
    input_tokens: int | None = None
    output_tokens: int | None = None
    thought_tokens: int | None = None
    model_version: str | None = None
    provider: str = "gemini"
    requested_model: str | None = None
    provider_cost_usd: float | None = None


def embedding_input_format(model: str) -> str:
    """Name of the text format used for an embedding model. Stored with each cached vector.

    gemini-embedding-2 ignores task_type and expects the task inside the text, as
    `task: question answering | query: ...` and `title: ... | text: ...`.
    gemini-embedding-001 takes plain text plus a task_type field.
    """
    if model.startswith("gemini-embedding-2"):
        return "e2-qa-v1"
    return "task-type-v1"


def format_document_text(model: str, text: str, title: str | None) -> str:
    if embedding_input_format(model) == "e2-qa-v1":
        return f"title: {title or 'none'} | text: {text}"
    return text


def format_query_text(model: str, question: str) -> str:
    if embedding_input_format(model) == "e2-qa-v1":
        return f"task: question answering | query: {question}"
    return question


class LLMGateway:
    """Gemini gateway. Administrator credentials come from settings; a user key is passed per request."""

    provider = "gemini"

    def __init__(
        self,
        settings,
        client: httpx.Client | None = None,
        retry_delay: float = 1.0,
        *,
        api_key: str | None = None,
        model: str | None = None,
        key_source: str = "admin",
    ) -> None:
        self.settings = settings
        self.client = client or httpx.Client(timeout=60.0)
        self.retry_delay = retry_delay
        self._user_key = api_key
        self._model = model
        self.key_source = key_source if api_key else "admin"

    @property
    def model(self) -> str:
        return self._model or self.settings.gemini_model

    @property
    def _api_key(self) -> str:
        return self._user_key or self.settings.gemini_api_key

    def generate(
        self,
        prompt: str,
        *,
        json_mode: bool = False,
        schema: dict | None = None,
        operation: str = "generate_answer",
    ) -> Generation:
        self._require_enabled()
        model = self.model
        if not model:
            raise GatewayError("GEMINI_MODEL is not configured.")
        body: dict = {
            "contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "generationConfig": {"temperature": 0.1},
        }
        if json_mode or schema:
            body["generationConfig"]["responseMimeType"] = "application/json"
        if schema:
            body["generationConfig"]["responseJsonSchema"] = schema
        payload = self._post(model, "generateContent", body, operation=operation)
        try:
            candidate = payload["candidates"][0]
            parts = candidate["content"]["parts"]
            text = "".join(part.get("text", "") for part in parts if not part.get("thought"))
        except (KeyError, IndexError, TypeError) as exc:
            raise GatewayError("The cloud model returned an unreadable response.") from exc
        if candidate.get("finishReason") not in (None, "STOP"):
            raise GatewayError(f"The cloud model stopped early ({candidate.get('finishReason')}).")
        usage = payload.get("usageMetadata") or {}
        return Generation(
            text=text,
            input_tokens=usage.get("promptTokenCount"),
            output_tokens=usage.get("candidatesTokenCount"),
            thought_tokens=usage.get("thoughtsTokenCount"),
            model_version=payload.get("modelVersion"),
            requested_model=model,
        )

    def test_connection(self) -> dict:
        """One tiny synthetic generation. Any finish reason counts as reachable."""
        self._require_enabled()
        model = self.model
        if not model:
            raise GatewayError("GEMINI_MODEL is not configured.")
        body = {
            "contents": [{"role": "user", "parts": [{"text": CONNECTION_TEST_PROMPT}]}],
            "generationConfig": {"temperature": 0, "maxOutputTokens": 16},
        }
        payload = self._post(model, "generateContent", body, operation="test_connection")
        usage = payload.get("usageMetadata") or {}
        return {
            "provider": self.provider,
            "requested_model": model,
            "returned_model": payload.get("modelVersion") or model,
            "input_tokens": usage.get("promptTokenCount"),
            "output_tokens": usage.get("candidatesTokenCount"),
            "provider_cost_usd": None,
        }

    def list_models(self) -> list[dict]:
        """Models this key can call for generateContent. Google does not report per-model free-tier status."""
        self._require_enabled()
        started = time.perf_counter()
        event = {"operation": "list_models", "provider": self.provider, "key_source": self.key_source, "status": "error"}
        try:
            response = self.client.get(API_BASE.rstrip("/"), headers={"x-goog-api-key": self._api_key}, params={"pageSize": 200})
        except httpx.HTTPError as exc:
            kind = "timeout" if isinstance(exc, httpx.TimeoutException) else transport_kind(exc)
            event.update(error=TRANSPORT_MESSAGES[kind], error_kind=kind)
            observability.record(event)
            raise GatewayError(event["error"], kind) from exc
        event["http_status"] = response.status_code
        event["latency_ms"] = int((time.perf_counter() - started) * 1000)
        if response.status_code >= 400 or is_block_page(response):
            message, kind = _http_failure(response)
            event.update(error=message, error_kind=kind)
            observability.record(event)
            raise GatewayError(message, kind)
        try:
            rows = response.json().get("models") or []
        except (ValueError, AttributeError) as exc:
            event["error"] = "The model list was malformed."
            observability.record(event)
            raise GatewayError(event["error"]) from exc
        event["status"] = "ok"
        observability.record(event)
        models = []
        for row in rows:
            name = str(row.get("name") or "").removeprefix("models/")
            if "generateContent" not in (row.get("supportedGenerationMethods") or []) or not name.startswith("gemini"):
                continue
            models.append(
                {
                    "id": name,
                    "name": row.get("displayName") or name,
                    "context_length": row.get("inputTokenLimit"),
                    "free": None,
                    "structured_output": True,
                }
            )
        return models

    def embed_document(self, text: str, *, title: str | None = None) -> list[float]:
        model = self._embedding_model()
        body = self._embed_body(format_document_text(model, text, title), "RETRIEVAL_DOCUMENT")
        return _extract_vector(self._post(model, "embedContent", body, operation="embed_document"))

    def embed_query(self, question: str) -> list[float]:
        model = self._embedding_model()
        body = self._embed_body(format_query_text(model, question), "RETRIEVAL_QUERY")
        return _extract_vector(self._post(model, "embedContent", body, operation="embed_query"))

    def _embedding_model(self) -> str:
        self._require_enabled()
        if not self.settings.gemini_embedding_model:
            raise GatewayError("GEMINI_EMBEDDING_MODEL is not configured.")
        return self.settings.gemini_embedding_model

    def _embed_body(self, text: str, task_type: str) -> dict:
        # One part per request. gemini-embedding-2 merges several parts into a single vector.
        body = {
            "content": {"parts": [{"text": text}]},
            "outputDimensionality": self.settings.embedding_dimensions,
        }
        if embedding_input_format(self.settings.gemini_embedding_model) == "task-type-v1":
            body["taskType"] = task_type
        return body

    def _require_enabled(self) -> None:
        if self._user_key:
            # A user key is supplied per request with consent. Studio is local, or hosted BYOK.
            if not self.settings.studio_enabled:
                raise GatewayError("Cloud AI is disabled in the hosted demo.")
            return
        if not self.settings.ai_enabled:
            raise GatewayError("Cloud AI is disabled.")
        if not self.settings.gemini_api_key:
            raise GatewayError("GEMINI_API_KEY is not configured.")

    def _post(self, model: str, method: str, body: dict, *, operation: str) -> dict:
        url = f"{API_BASE}{model}:{method}"
        retries = 2
        started = time.perf_counter()
        event = {
            "operation": operation,
            "provider": self.provider,
            "key_source": self.key_source,
            "requested_model": model,
            "model": model,
            "status": "error",
            "attempts": 0,
        }
        try:
            payload, status_code = self._send(url, body, retries, event)
        except GatewayError as exc:
            event["error"] = str(exc)
            event["error_kind"] = kind_of(exc)
            event["latency_ms"] = int((time.perf_counter() - started) * 1000)
            observability.record(event)
            raise
        usage = payload.get("usageMetadata") or {}
        event.update(
            status="ok",
            http_status=status_code,
            latency_ms=int((time.perf_counter() - started) * 1000),
            input_tokens=usage.get("promptTokenCount"),
        )
        if method == "generateContent":
            event["output_tokens"] = usage.get("candidatesTokenCount")
            event["thought_tokens"] = usage.get("thoughtsTokenCount")
            if payload.get("modelVersion"):
                event["model"] = payload["modelVersion"]
        event["estimated_cost_usd"] = observability.estimate_event_cost(self.settings, event)
        observability.record(event)
        return payload

    def _send(self, url: str, body: dict, retries: int, event: dict) -> tuple[dict, int]:
        last_error, last_kind = "Cloud AI request failed.", "network_unreachable"
        for attempt in range(retries + 1):
            event["attempts"] = attempt + 1
            try:
                response = self.client.post(
                    url,
                    headers={"x-goog-api-key": self._api_key},
                    json=body,
                )
            except httpx.TimeoutException as exc:
                last_error, last_kind = TRANSPORT_MESSAGES["timeout"], "timeout"
                if attempt < retries:
                    time.sleep(self.retry_delay * (2**attempt))
                    continue
                raise GatewayError(last_error, last_kind) from exc
            except httpx.HTTPError as exc:
                kind = transport_kind(exc)
                if kind == "tls_interception":
                    # Retrying cannot help, and certificate verification is never turned off.
                    raise GatewayError(TRANSPORT_MESSAGES[kind], kind) from exc
                last_error, last_kind = TRANSPORT_MESSAGES[kind], kind
                if attempt < retries:
                    time.sleep(self.retry_delay * (2**attempt))
                    continue
                raise GatewayError(last_error, last_kind) from exc
            event["http_status"] = response.status_code
            if is_block_page(response):
                raise GatewayError(*_http_failure(response))
            if response.status_code == 429:
                last_error, last_kind = "The cloud AI quota or rate limit was reached (status 429).", "rate_limit"
                if attempt < retries:
                    time.sleep(self.retry_delay * (2 ** (attempt + 1)))
                    continue
                raise GatewayError(last_error, last_kind)
            if response.status_code in {500, 502, 503, 504} and attempt < retries:
                last_error, last_kind = f"Cloud AI request failed with status {response.status_code}.", "outage"
                time.sleep(self.retry_delay * (2**attempt))
                continue
            if response.status_code >= 400:
                raise GatewayError(*_http_failure(response))
            try:
                return response.json(), response.status_code
            except (json.JSONDecodeError, ValueError) as exc:
                raise GatewayError("The cloud model returned malformed JSON.", "outage") from exc
        raise GatewayError(last_error, last_kind)


GeminiGateway = LLMGateway

TRANSPORT_MESSAGES = {
    "timeout": "The cloud model timed out.",
    "network_unreachable": "The cloud model could not be reached.",
    "tls_interception": (
        "The TLS certificate presented for the Gemini API could not be verified. A network device may be inspecting HTTPS traffic. "
        "Certificate verification was not disabled."
    ),
}


def _http_failure(response: httpx.Response) -> tuple[str, str]:
    """A fixed message and failure kind for an HTTP error. Provider free text is never echoed."""
    status = response.status_code
    if is_block_page(response):
        return (
            f"The Gemini API returned a web page instead of JSON (status {status}). A network filter or proxy is probably blocking access.",
            "network_restricted",
        )
    if status in {401, 403}:
        return "The cloud AI provider rejected the API key.", "auth"
    if status == 429:
        return "The cloud AI quota or rate limit was reached (status 429).", "rate_limit"
    kind = "model_unavailable" if status == 404 else "outage" if status >= 500 else "request_rejected"
    return f"Cloud AI request failed with status {status}{_provider_status(response)}.", kind


def _provider_status(response: httpx.Response) -> str:
    """Return only the provider's enum status such as NOT_FOUND. Free-text messages are not echoed."""
    try:
        status = (response.json().get("error") or {}).get("status")
    except (ValueError, AttributeError):
        return ""
    if isinstance(status, str) and status.replace("_", "").isalpha() and status.isupper():
        return f" ({status})"
    return ""


def _extract_vector(payload: dict) -> list[float]:
    embedding = payload.get("embedding")
    if isinstance(embedding, dict) and isinstance(embedding.get("values"), list):
        return embedding["values"]
    embeddings = payload.get("embeddings")
    if isinstance(embeddings, list) and len(embeddings) == 1 and isinstance(embeddings[0].get("values"), list):
        return embeddings[0]["values"]
    raise GatewayError("The embedding response did not include exactly one vector.")
