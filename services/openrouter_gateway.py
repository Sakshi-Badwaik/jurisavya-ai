"""OpenRouter generation gateway (OpenAI-compatible chat completions). Generation only; no embeddings.

Free-only mode is enforced twice: the requested model must be `openrouter/free` or a `:free`
variant before any call, and the response must come from a free model with no reported charge.
The request never includes fallback model lists, plugins, or web search, which can add cost.
"""

from __future__ import annotations

import json
import re
import time

import httpx

from services import observability
from services.errors import GatewayError
from services.llm_gateway import CONNECTION_TEST_PROMPT, Generation

API_BASE = "https://openrouter.ai/api/v1"
FREE_ROUTER = "openrouter/free"
MODEL_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*/[A-Za-z0-9][A-Za-z0-9._:-]*$")
PAID_ADDON_SUFFIXES = (":online", ":nitro", ":floor", ":extended", ":thinking", ":beta")

# Model metadata from the last discovery in this process. Not secret, never persisted.
_catalog: dict[str, dict] = {}


def is_free_id(model: str) -> bool:
    if model == FREE_ROUTER:
        return True
    return model.endswith(":free") and model.count(":") == 1


def model_problem(model: str, free_only: bool) -> str | None:
    """Return why a requested model is not allowed, or None. No network call."""
    if not model or len(model) > 120 or not MODEL_ID.fullmatch(model):
        return "The OpenRouter model id is not valid."
    if any(model.endswith(suffix) or f"{suffix}:" in model for suffix in PAID_ADDON_SUFFIXES):
        return "Paid OpenRouter add-ons such as web search are not allowed."
    if not free_only:
        return None
    if not is_free_id(model):
        return "Free-only mode allows openrouter/free or a model id ending in :free."
    known = _catalog.get(model)
    if known is not None and not known["free"]:
        return "OpenRouter lists a price for this model, so free-only mode rejects it."
    return None


def _zero(value) -> bool:
    try:
        return float(value) == 0.0
    except (TypeError, ValueError):
        return False


def extract_json_text(content: str) -> str:
    """Free models often wrap JSON in prose or fences. Return the JSON object text when one is present."""
    cleaned = content.strip()
    if cleaned.startswith("```"):
        cleaned = cleaned.strip("`").strip()
        cleaned = cleaned.removeprefix("json").strip()
    try:
        json.loads(cleaned)
        return cleaned
    except json.JSONDecodeError:
        pass
    start, end = cleaned.find("{"), cleaned.rfind("}")
    if 0 <= start < end:
        candidate = cleaned[start : end + 1]
        try:
            json.loads(candidate)
            return candidate
        except json.JSONDecodeError:
            pass
    return cleaned


class OpenRouterGateway:
    provider = "openrouter"

    def __init__(
        self,
        settings,
        *,
        api_key: str,
        model: str | None = None,
        key_source: str = "admin",
        client: httpx.Client | None = None,
        retry_delay: float = 1.0,
    ) -> None:
        self.settings = settings
        self._api_key = api_key
        self.model = model or settings.openrouter_model or FREE_ROUTER
        self.key_source = key_source
        self.free_only = settings.openrouter_free_only
        self.client = client or httpx.Client(timeout=60.0)
        self.retry_delay = retry_delay

    def _require_allowed(self) -> None:
        if not self.settings.studio_enabled:
            raise GatewayError("Cloud AI is disabled in the hosted demo.")
        if not self._api_key:
            raise GatewayError("No OpenRouter API key is configured.")
        problem = model_problem(self.model, self.free_only)
        if problem:
            raise GatewayError(problem)

    def generate(
        self,
        prompt: str,
        *,
        json_mode: bool = False,
        schema: dict | None = None,
        operation: str = "generate_answer",
    ) -> Generation:
        self._require_allowed()
        content = prompt
        body: dict = {"model": self.model, "temperature": 0.1, "max_tokens": 4096, "usage": {"include": True}}
        if schema:
            content += (
                "\n\nRespond with only one JSON object, with no prose or code fences, matching this JSON Schema:\n"
                + json.dumps(schema)
            )
            body["response_format"] = {
                "type": "json_schema",
                "json_schema": {"name": "jurisavya_response", "strict": False, "schema": schema},
            }
        elif json_mode:
            body["response_format"] = {"type": "json_object"}
        body["messages"] = [{"role": "user", "content": content}]
        payload, event = self._chat(body, operation)
        text = self._content(payload, event)
        usage = payload.get("usage") or {}
        return Generation(
            text=extract_json_text(text) if (schema or json_mode) else text,
            input_tokens=usage.get("prompt_tokens"),
            output_tokens=usage.get("completion_tokens"),
            thought_tokens=None,
            model_version=payload.get("model"),
            provider=self.provider,
            requested_model=self.model,
            provider_cost_usd=event.get("provider_cost_usd"),
        )

    def test_connection(self) -> dict:
        """One tiny synthetic request. A 200 response with a choice counts as reachable."""
        self._require_allowed()
        body = {
            "model": self.model,
            "temperature": 0,
            "max_tokens": 16,
            "usage": {"include": True},
            "messages": [{"role": "user", "content": CONNECTION_TEST_PROMPT}],
        }
        payload, event = self._chat(body, "test_connection")
        choices = payload.get("choices")
        if not isinstance(choices, list) or not choices:
            raise GatewayError("OpenRouter returned a malformed response.")
        usage = payload.get("usage") or {}
        return {
            "provider": self.provider,
            "requested_model": self.model,
            "returned_model": payload.get("model"),
            "input_tokens": usage.get("prompt_tokens"),
            "output_tokens": usage.get("completion_tokens"),
            "provider_cost_usd": event.get("provider_cost_usd"),
        }

    def list_models(self) -> list[dict]:
        """Free models from OpenRouter's public catalog. Prices are checked, not assumed from the name."""
        if not self.settings.studio_enabled:
            raise GatewayError("Cloud AI is disabled in the hosted demo.")
        started = time.perf_counter()
        event = {"operation": "list_models", "provider": self.provider, "key_source": self.key_source, "status": "error"}
        headers = {"Authorization": f"Bearer {self._api_key}"} if self._api_key else {}
        try:
            response = self.client.get(f"{API_BASE}/models", headers=headers)
        except httpx.TimeoutException as exc:
            event["error"] = "OpenRouter timed out."
            observability.record(event)
            raise GatewayError(event["error"]) from exc
        except httpx.HTTPError as exc:
            event["error"] = "OpenRouter could not be reached."
            observability.record(event)
            raise GatewayError(event["error"]) from exc
        event["http_status"] = response.status_code
        event["latency_ms"] = int((time.perf_counter() - started) * 1000)
        if response.status_code >= 400:
            event["error"] = _status_message(response.status_code)
            observability.record(event)
            raise GatewayError(event["error"])
        try:
            rows = response.json().get("data")
            if not isinstance(rows, list):
                raise ValueError("no data list")
        except (ValueError, AttributeError) as exc:
            event["error"] = "OpenRouter returned a malformed model list."
            observability.record(event)
            raise GatewayError(event["error"]) from exc
        event["status"] = "ok"
        observability.record(event)
        models = []
        for row in rows:
            if not isinstance(row, dict) or not isinstance(row.get("id"), str):
                continue
            pricing = row.get("pricing") or {}
            zero_priced = bool(pricing) and all(_zero(value) for value in pricing.values())
            # The free router may list a variable placeholder price. Its responses are checked after each call.
            free = row["id"] == FREE_ROUTER or (zero_priced and is_free_id(row["id"]))
            entry = {
                "id": row["id"],
                "name": row.get("name") or row["id"],
                "context_length": row.get("context_length"),
                "free": free,
                "structured_output": any(
                    parameter in (row.get("supported_parameters") or [])
                    for parameter in ("structured_outputs", "response_format")
                ),
            }
            _catalog[row["id"]] = entry
            if entry["free"] or not self.free_only:
                models.append(entry)
        if not any(item["id"] == FREE_ROUTER for item in models):
            router = {
                "id": FREE_ROUTER,
                "name": "OpenRouter free router (picks an available free model)",
                "context_length": None,
                "free": True,
                "structured_output": None,
            }
            _catalog.setdefault(FREE_ROUTER, router)
            models.insert(0, router)
        models.sort(key=lambda item: (item["id"] != FREE_ROUTER, item["id"]))
        return models

    def _chat(self, body: dict, operation: str) -> tuple[dict, dict]:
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
        try:
            payload = self._send(body, event)
            self._check_payload(payload)
        except GatewayError as exc:
            event["error"] = str(exc)
            event["latency_ms"] = int((time.perf_counter() - started) * 1000)
            observability.record(event)
            raise
        usage = payload.get("usage") or {}
        cost = usage.get("cost")
        event.update(
            status="ok",
            latency_ms=int((time.perf_counter() - started) * 1000),
            model=payload.get("model") or self.model,
            input_tokens=usage.get("prompt_tokens"),
            output_tokens=usage.get("completion_tokens"),
            provider_cost_usd=float(cost) if isinstance(cost, (int, float)) else None,
        )
        problem = self._paid_route(payload, event["provider_cost_usd"])
        if problem:
            event.update(status="error", error=problem)
            observability.record(event)
            raise GatewayError(problem)
        event["estimated_cost_usd"] = observability.estimate_event_cost(self.settings, event)
        observability.record(event)
        return payload, event

    def _paid_route(self, payload: dict, cost: float | None) -> str | None:
        if not self.free_only:
            return None
        if cost is not None and cost > 0:
            return "OpenRouter reported a charge for this request, so free-only mode discarded the answer."
        returned = payload.get("model")
        if payload.get("choices") and not (isinstance(returned, str) and returned) and cost is None:
            return "OpenRouter returned neither the model used nor the cost, so free-only mode could not verify the answer."
        if isinstance(returned, str) and returned and not is_free_id(returned) and cost != 0:
            return "OpenRouter routed the request to a model that is not verified as free, so the answer was discarded."
        return None

    @staticmethod
    def _check_payload(payload: dict) -> None:
        if not isinstance(payload, dict):
            raise GatewayError("OpenRouter returned a malformed response.")
        if payload.get("error"):
            raise GatewayError(f"OpenRouter returned an error{_error_code(payload['error'])}.")

    @staticmethod
    def _content(payload: dict, event: dict) -> str:
        choices = payload.get("choices")
        if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
            raise GatewayError("OpenRouter returned a malformed response.")
        choice = choices[0]
        if choice.get("error"):
            raise GatewayError(f"The OpenRouter model failed{_error_code(choice['error'])}.")
        finish = choice.get("finish_reason")
        if finish in {"length", "content_filter", "error"}:
            raise GatewayError(f"The OpenRouter model stopped early ({finish}).")
        message = choice.get("message") or {}
        content = message.get("content")
        if isinstance(content, list):
            content = "".join(part.get("text", "") for part in content if isinstance(part, dict))
        if not isinstance(content, str) or not content.strip():
            raise GatewayError("OpenRouter returned an empty response.")
        return content

    def _send(self, body: dict, event: dict) -> dict:
        url = f"{API_BASE}/chat/completions"
        headers = {"Authorization": f"Bearer {self._api_key}", "X-Title": "Jurisavya AI"}
        retries = 2
        last_error = "OpenRouter request failed."
        for attempt in range(retries + 1):
            event["attempts"] = attempt + 1
            try:
                response = self.client.post(url, headers=headers, json=body)
            except httpx.TimeoutException as exc:
                last_error = "OpenRouter timed out."
                if attempt < retries:
                    time.sleep(self.retry_delay * (2**attempt))
                    continue
                raise GatewayError(last_error) from exc
            except httpx.HTTPError as exc:
                last_error = "OpenRouter could not be reached."
                if attempt < retries:
                    time.sleep(self.retry_delay * (2**attempt))
                    continue
                raise GatewayError(last_error) from exc
            status = response.status_code
            event["http_status"] = status
            if status in {408, 429, 502, 503} and attempt < retries:
                last_error = _status_message(status)
                time.sleep(self.retry_delay * (2 ** (attempt + 1)))
                continue
            if status >= 400:
                raise GatewayError(_status_message(status))
            try:
                return response.json()
            except (json.JSONDecodeError, ValueError) as exc:
                raise GatewayError("OpenRouter returned malformed JSON.") from exc
        raise GatewayError(last_error)


def _status_message(status: int) -> str:
    """Fixed messages only. Provider free text is never echoed, so it cannot carry a key back."""
    if status == 401:
        return "OpenRouter rejected the API key (status 401)."
    if status == 402:
        return "OpenRouter reported insufficient credits (status 402). Free-only mode never buys credits."
    if status == 403:
        return "OpenRouter refused the request (status 403)."
    if status == 404:
        return "The OpenRouter model is unavailable (status 404)."
    if status == 408:
        return "OpenRouter timed out (status 408)."
    if status == 429:
        return "OpenRouter rate limit reached (status 429). Free models have per-minute and daily limits."
    if status in {502, 503}:
        return f"No OpenRouter provider was available (status {status})."
    if status == 400:
        return "OpenRouter rejected the request (status 400). The model may not support structured output."
    return f"OpenRouter request failed with status {status}."


def _error_code(error) -> str:
    code = error.get("code") if isinstance(error, dict) else None
    return f" (code {code})" if isinstance(code, int) else ""
