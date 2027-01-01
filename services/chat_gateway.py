"""Shared HTTPX gateway for OpenAI-compatible chat APIs and the Anthropic Messages API.

The host and path come from services.providers. A request cannot redirect the call to another host.
Provider free-text error bodies are never returned to the caller.
"""

from __future__ import annotations

import json
import time

import httpx

from services import observability
from services.errors import GatewayError
from services.failures import is_block_page, kind_of, transport_kind
from services.llm_gateway import CONNECTION_TEST_PROMPT, Generation
from services.openrouter_gateway import extract_json_text
from services.providers import ProviderSpec, looks_like_chat_model, validate_model

_ERROR_KINDS = {
    "invalid_api_key": "auth",
    "authentication_error": "auth",
    "permission_error": "auth",
    "insufficient_quota": "quota",
    "billing_error": "quota",
    "credit_balance_too_low": "quota",
    "rate_limit_error": "rate_limit",
    "rate_limit_exceeded": "rate_limit",
    "model_not_found": "model_unavailable",
    "not_found_error": "model_unavailable",
    "overloaded_error": "outage",
}
_MAX_MODELS = 80


class ChatGateway:
    """One provider, one request-scoped key. The key is not stored on the instance beyond this request's gateway."""

    def __init__(
        self,
        settings,
        spec: ProviderSpec,
        *,
        api_key: str,
        model: str | None = None,
        key_source: str = "user",
        client: httpx.Client | None = None,
        retry_delay: float = 1.0,
    ) -> None:
        self.settings = settings
        self.spec = spec
        self.provider = spec.id
        self._api_key = api_key
        self.model = model or spec.default_model
        self.key_source = key_source
        self.client = client or httpx.Client(timeout=60.0)
        self.retry_delay = retry_delay

    def _require(self) -> None:
        if not self.settings.studio_enabled:
            raise GatewayError("Cloud AI is disabled.")
        if not self._api_key:
            raise GatewayError(f"No {self.spec.label} API key is configured.")
        problem = validate_model(self.spec, self.model)
        if problem:
            raise GatewayError(problem, "model_unavailable")
        if self.spec.style not in {"openai", "anthropic"}:
            raise GatewayError("This provider does not use the shared chat adapter.")

    def generate(
        self,
        prompt: str,
        *,
        json_mode: bool = False,
        schema: dict | None = None,
        operation: str = "generate_answer",
    ) -> Generation:
        self._require()
        content = prompt
        if schema or json_mode:
            content += (
                "\n\nRespond with only one JSON object, with no prose or code fences, matching this JSON Schema:\n"
                + json.dumps(schema or {"type": "object"})
            )
        payload, event = self._chat(content, operation, max_tokens=4096, json_mode=bool(schema or json_mode))
        text = _content(payload, self.spec)
        if schema or json_mode:
            text = extract_json_text(text)
        usage = _usage(payload)
        return Generation(
            text=text,
            input_tokens=usage[0],
            output_tokens=usage[1],
            model_version=_returned_model(payload) or self.model,
            provider=self.provider,
            requested_model=self.model,
            provider_cost_usd=None,
        )

    def test_connection(self) -> dict:
        self._require()
        payload, _event = self._chat(CONNECTION_TEST_PROMPT, "test_connection", max_tokens=16, json_mode=False)
        text = _content(payload, self.spec, allow_short=True)
        if not text.strip():
            raise GatewayError(f"{self.spec.label} returned an empty response.")
        usage = _usage(payload)
        return {
            "provider": self.provider,
            "requested_model": self.model,
            "returned_model": _returned_model(payload) or self.model,
            "input_tokens": usage[0],
            "output_tokens": usage[1],
            "provider_cost_usd": None,
        }

    def list_models(self) -> list[dict]:
        if not self.settings.studio_enabled:
            raise GatewayError("Cloud AI is disabled.")
        if not self._api_key:
            raise GatewayError(f"No {self.spec.label} API key is configured.")
        started = time.perf_counter()
        event = {"operation": "list_models", "provider": self.provider, "key_source": self.key_source, "status": "error"}
        try:
            response = self.client.get(self._url(self.spec.models_path), headers=self._headers())
        except httpx.HTTPError as exc:
            kind = "timeout" if isinstance(exc, httpx.TimeoutException) else transport_kind(exc)
            event.update(error=_transport_message(self.spec, kind), error_kind=kind)
            observability.record(event)
            raise GatewayError(event["error"], kind) from exc
        event["http_status"] = response.status_code
        event["latency_ms"] = int((time.perf_counter() - started) * 1000)
        if response.status_code >= 400 or is_block_page(response):
            message, kind = _http_failure(self.spec, response)
            event.update(error=message, error_kind=kind)
            observability.record(event)
            raise GatewayError(message, kind)
        try:
            payload = response.json()
        except ValueError as exc:
            event["error"] = f"{self.spec.label} returned a malformed model list."
            observability.record(event)
            raise GatewayError(event["error"]) from exc
        event["status"] = "ok"
        observability.record(event)
        return _models(self.spec, payload)

    def _chat(self, content: str, operation: str, *, max_tokens: int, json_mode: bool) -> tuple[dict, dict]:
        started = time.perf_counter()
        event = {
            "operation": operation,
            "provider": self.provider,
            "key_source": self.key_source,
            "requested_model": self.model,
            "model": self.model,
            "status": "error",
            "attempts": 0,
        }
        body = _body(self.spec, self.model, content, max_tokens=max_tokens, json_mode=json_mode)
        try:
            payload = self._send(self._url(self.spec.chat_path), body, event)
        except GatewayError as exc:
            event["error"] = str(exc)
            event["error_kind"] = kind_of(exc)
            event["latency_ms"] = int((time.perf_counter() - started) * 1000)
            observability.record(event)
            raise
        usage = _usage(payload)
        returned = _returned_model(payload) or self.model
        event.update(
            status="ok",
            latency_ms=int((time.perf_counter() - started) * 1000),
            model=returned,
            input_tokens=usage[0],
            output_tokens=usage[1],
            provider_cost_usd=None,
        )
        event["estimated_cost_usd"] = observability.estimate_event_cost(self.settings, event)
        observability.record(event)
        return payload, event

    def _send(self, url: str, body: dict, event: dict) -> dict:
        retries = 2
        last_error, last_kind = f"{self.spec.label} request failed.", "network_unreachable"
        for attempt in range(retries + 1):
            event["attempts"] = attempt + 1
            try:
                response = self.client.post(url, headers=self._headers(), json=body)
            except httpx.TimeoutException as exc:
                last_error, last_kind = _transport_message(self.spec, "timeout"), "timeout"
                if attempt < retries:
                    time.sleep(self.retry_delay * (2**attempt))
                    continue
                raise GatewayError(last_error, last_kind) from exc
            except httpx.HTTPError as exc:
                kind = transport_kind(exc)
                if kind == "tls_interception":
                    raise GatewayError(_transport_message(self.spec, kind), kind) from exc
                last_error, last_kind = _transport_message(self.spec, "network_unreachable"), "network_unreachable"
                if attempt < retries:
                    time.sleep(self.retry_delay * (2**attempt))
                    continue
                raise GatewayError(last_error, last_kind) from exc
            status = response.status_code
            event["http_status"] = status
            if is_block_page(response):
                raise GatewayError(*_http_failure(self.spec, response))
            if status in {408, 429, 502, 503, 504} and attempt < retries:
                last_error, last_kind = _http_failure(self.spec, response)
                time.sleep(self.retry_delay * (2 ** (attempt + 1)))
                continue
            if status >= 400:
                raise GatewayError(*_http_failure(self.spec, response))
            try:
                payload = response.json()
            except ValueError as exc:
                raise GatewayError(f"{self.spec.label} returned malformed JSON.", "outage") from exc
            if not isinstance(payload, dict):
                raise GatewayError(f"{self.spec.label} returned a malformed response.")
            return payload
        raise GatewayError(last_error, last_kind)

    def _headers(self) -> dict:
        if self.spec.style == "anthropic":
            return {
                "x-api-key": self._api_key,
                "anthropic-version": "2023-06-01",
                "content-type": "application/json",
            }
        return {"Authorization": f"Bearer {self._api_key}", "content-type": "application/json"}

    def _url(self, path: str) -> str:
        url = self.spec.base_url.rstrip("/") + path
        host = url.split("/")[2]
        if host != self.spec.host or not url.startswith("https://"):
            raise GatewayError("The provider endpoint is not allowed.")
        return url


def _body(spec: ProviderSpec, model: str, content: str, *, max_tokens: int, json_mode: bool) -> dict:
    if spec.style == "anthropic":
        return {
            "model": model,
            "max_tokens": max_tokens,
            "temperature": 0 if max_tokens <= 32 else 0.1,
            "messages": [{"role": "user", "content": content}],
        }
    body: dict = {
        "model": model,
        "temperature": 0 if max_tokens <= 32 else 0.1,
        "max_tokens": max_tokens,
        "messages": [{"role": "user", "content": content}],
    }
    if json_mode and spec.structured == "json_object":
        body["response_format"] = {"type": "json_object"}
    return body


def _content(payload: dict, spec: ProviderSpec, allow_short: bool = False) -> str:
    if spec.style == "anthropic":
        blocks = payload.get("content")
        if not isinstance(blocks, list):
            raise GatewayError(f"{spec.label} returned a malformed response.")
        text = "".join(block.get("text", "") for block in blocks if isinstance(block, dict) and block.get("type", "text") == "text")
        stop = payload.get("stop_reason")
        if not allow_short and stop in {"max_tokens", "refusal"}:
            raise GatewayError(f"The {spec.label} model stopped early ({stop}).")
        if not text.strip():
            raise GatewayError(f"{spec.label} returned an empty response.")
        return text
    choices = payload.get("choices")
    if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
        raise GatewayError(f"{spec.label} returned a malformed response.")
    choice = choices[0]
    finish = choice.get("finish_reason")
    if not allow_short and finish in {"length", "content_filter", "error"}:
        raise GatewayError(f"The {spec.label} model stopped early ({finish}).")
    message = choice.get("message") or {}
    content = message.get("content")
    if isinstance(content, list):
        content = "".join(part.get("text", "") for part in content if isinstance(part, dict))
    if not isinstance(content, str) or not content.strip():
        raise GatewayError(f"{spec.label} returned an empty response.")
    return content


def _usage(payload: dict) -> tuple[int | None, int | None]:
    usage = payload.get("usage") or {}
    input_tokens = usage.get("prompt_tokens", usage.get("input_tokens"))
    output_tokens = usage.get("completion_tokens", usage.get("output_tokens"))
    return input_tokens, output_tokens


def _returned_model(payload: dict) -> str | None:
    model = payload.get("model")
    return model if isinstance(model, str) and model else None


def _models(spec: ProviderSpec, payload: dict) -> list[dict]:
    rows = payload.get("data") if isinstance(payload, dict) else None
    if rows is None and isinstance(payload, list):
        rows = payload
    if not isinstance(rows, list):
        raise GatewayError(f"{spec.label} returned a malformed model list.")
    models = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        model_id = str(row.get("id") or "")
        if not looks_like_chat_model(model_id) or validate_model(spec, model_id):
            continue
        models.append(
            {
                "id": model_id,
                "name": row.get("display_name") or row.get("name") or model_id,
                "context_length": row.get("context_length") or row.get("context_window"),
                "free": None,
                "structured_output": spec.structured != "prompt",
            }
        )
        if len(models) >= _MAX_MODELS:
            break
    models.sort(key=lambda item: (item["id"] != spec.default_model, item["id"]))
    return models


def _known_kind(response: httpx.Response) -> str | None:
    try:
        payload = response.json()
    except ValueError:
        return None
    if not isinstance(payload, dict):
        return None
    error = payload.get("error")
    if isinstance(error, dict):
        token = str(error.get("type") or error.get("code") or "").lower()
        return _ERROR_KINDS.get(token)
    return None


def _http_failure(spec: ProviderSpec, response: httpx.Response) -> tuple[str, str]:
    status = response.status_code
    if is_block_page(response):
        return (
            f"The {spec.label} API returned a web page instead of JSON (status {status}). "
            "A network filter or proxy is probably blocking access.",
            "network_restricted",
        )
    kind = _known_kind(response)
    if kind is None:
        if status in {401, 403}:
            kind = "auth"
        elif status == 402:
            kind = "quota"
        elif status == 404:
            kind = "model_unavailable"
        elif status in {408, 504}:
            kind = "timeout"
        elif status == 429:
            kind = "rate_limit"
        elif status == 400:
            kind = "request_rejected"
        elif status >= 500:
            kind = "outage"
        else:
            kind = "request_rejected"
    return _status_message(spec.label, status, kind), kind


def _status_message(label: str, status: int, kind: str) -> str:
    if kind == "auth":
        return f"{label} rejected the API key."
    if kind == "quota":
        return f"{label} reported that the key has no remaining quota or credits."
    if kind == "rate_limit":
        return f"{label} rate limit reached (status {status})."
    if kind == "timeout":
        return f"{label} timed out (status {status})."
    if kind == "model_unavailable":
        return f"The selected {label} model is unavailable (status {status})."
    if kind == "outage":
        return f"{label} is unavailable (status {status})."
    return f"{label} rejected the request (status {status}). The model may not support this request."


def _transport_message(spec: ProviderSpec, kind: str) -> str:
    if kind == "timeout":
        return f"{spec.label} timed out."
    if kind == "tls_interception":
        return (
            f"The TLS certificate presented for {spec.host} could not be verified. "
            "A network device may be inspecting HTTPS traffic. Certificate verification was not disabled."
        )
    return f"{spec.label} could not be reached."
