"""Mocked adapters for every supported provider. No test touches the network."""

import json

import httpx
import pytest
from fastapi.testclient import TestClient

from services.history import MAX_HISTORY_CHARS, bound_turns
from services.providers import PROVIDERS, ProviderSpec, get_provider
from test_openrouter import FakeHTTP, or_payload, studio

VISITOR_KEY = "visitor-provider-key-0123456789"


class RouterHTTP:
    def __init__(self, status=200, body=None, exc=None):
        self.calls = []
        self.status = status
        self.body = body if body is not None else {}
        self.exc = exc

    def post(self, url, headers=None, json=None):
        self.calls.append({"method": "POST", "url": url, "headers": dict(headers or {}), "json": json})
        if self.exc:
            raise self.exc
        return httpx.Response(self.status, json=self.body, request=httpx.Request("POST", url))

    def get(self, url, headers=None, params=None):
        self.calls.append({"method": "GET", "url": url, "headers": dict(headers or {}), "json": None})
        if self.exc:
            raise self.exc
        return httpx.Response(self.status, json=self.body, request=httpx.Request("GET", url))


def _openai(text="OK", model="gpt-4.1-mini"):
    return {
        "id": "chatcmpl-test",
        "model": model,
        "choices": [{"index": 0, "finish_reason": "stop", "message": {"role": "assistant", "content": text}}],
        "usage": {"prompt_tokens": 4, "completion_tokens": 1},
    }


def _anthropic(text="OK", model="claude-haiku-4-5"):
    return {
        "id": "msg-test",
        "model": model,
        "stop_reason": "end_turn",
        "content": [{"type": "text", "text": text}],
        "usage": {"input_tokens": 4, "output_tokens": 1},
    }


@pytest.fixture
def local(client):
    return client


def test_catalog_uses_fixed_https_endpoints():
    ids = [spec.id for spec in PROVIDERS]
    assert ids[:2] == ["gemini", "openrouter"]
    assert len(ids) == 11
    for spec in PROVIDERS:
        assert isinstance(spec, ProviderSpec)
        assert spec.base_url.startswith(f"https://{spec.host}")
        assert spec.chat_url.startswith(spec.base_url)
        assert " " not in spec.chat_url


@pytest.mark.parametrize("spec", [item for item in PROVIDERS if item.style in {"openai", "anthropic"}])
def test_connection_and_model_list_use_the_fixed_endpoint(local, spec):
    listed = "claude-haiku-4-5" if spec.style == "anthropic" else spec.default_model
    body = _anthropic(model=listed) if spec.style == "anthropic" else _openai(model=listed)
    http = RouterHTTP(body=body)
    local.app.state.ctx.http = http
    local.app.state.ctx.retry_delay = 0
    headers = studio(spec.id, key=VISITOR_KEY, model=spec.default_model, retrieval="lexical")
    tested = local.post("/api/ai/test", headers=headers)
    assert tested.status_code == 200, tested.text
    call = http.calls[0]
    assert call["url"] == spec.chat_url
    assert call["json"]["model"] == spec.default_model
    assert VISITOR_KEY not in tested.text
    if spec.style == "anthropic":
        assert call["headers"]["x-api-key"] == VISITOR_KEY
        assert call["headers"]["anthropic-version"] == "2023-06-01"
        assert "Authorization" not in call["headers"]
    else:
        assert call["headers"]["Authorization"] == f"Bearer {VISITOR_KEY}"
    result = tested.json()
    assert result["provider"] == spec.id and result["returned_model"] == listed and result["key_source"] == "user"
    http.body = {"data": [{"id": listed, "display_name": "Listed"}, {"id": "whisper-1"}, {"id": "text-embedding-3-small"}]}
    if spec.model_prefix and not listed.startswith(spec.model_prefix):
        http.body["data"].append({"id": listed})
    discovered = local.post("/api/ai/models", headers=headers)
    assert discovered.status_code == 200, discovered.text
    assert http.calls[-1]["url"] == spec.models_url
    found = [item["id"] for item in discovered.json()["models"]]
    assert listed in found and "whisper-1" not in found and "text-embedding-3-small" not in found


@pytest.mark.parametrize("status,kind", [(401, "auth"), (402, "quota"), (404, "model_unavailable"), (429, "rate_limit")])
def test_openai_errors_are_normalized_and_do_not_echo_the_key(local, status, kind):
    http = RouterHTTP(status=status, body={"error": {"message": f"leaked {VISITOR_KEY}", "type": "invalid_api_key" if status == 401 else "server_error"}})
    local.app.state.ctx.http = http
    local.app.state.ctx.retry_delay = 0
    response = local.post("/api/ai/test", headers=studio("openai", key=VISITOR_KEY, model="gpt-4.1-mini"))
    assert response.status_code == 200
    payload = response.json()
    assert payload["ok"] is False and payload["failure"]["kind"] == kind
    assert VISITOR_KEY not in response.text


def test_timeout_is_reported_without_a_provider_body(local):
    http = RouterHTTP(exc=httpx.TimeoutException("timed out talking to the provider"))
    local.app.state.ctx.http = http
    local.app.state.ctx.retry_delay = 0
    response = local.post("/api/ai/test", headers=studio("groq", key=VISITOR_KEY, model="llama-3.3-70b-versatile"))
    assert response.json()["failure"]["kind"] == "timeout"
    assert "timed out talking" not in response.text


def test_unknown_provider_is_rejected():
    assert get_provider("not-a-provider") is None


def test_unknown_provider_header_is_rejected(local):
    local.app.state.ctx.http = RouterHTTP()
    response = local.post("/api/ai/test", headers=studio("not-a-provider", key=VISITOR_KEY, model="gpt-4.1-mini"))
    assert response.status_code == 400
    assert local.app.state.ctx.http.calls == []


def test_document_history_is_bounded():
    history = [{"role": "user", "content": "OLD " * 4000}, {"role": "assistant", "content": "KEEP"}, {"role": "system", "content": "no"}]
    kept = bound_turns(history)
    assert [turn["content"] for turn in kept] == ["KEEP"]
    assert sum(len(turn["content"]) for turn in kept) <= MAX_HISTORY_CHARS


def test_document_history_reaches_the_prompt(local):
    uploaded = local.post("/api/documents/upload", files={"file": ("a.txt", b"The governing law is the State of Texas.\n", "text/plain")})
    document_id = uploaded.json()["document"]["id"]
    http = FakeHTTP(chat=[(200, or_payload({"abstain": True, "answer": "", "citations": []}))])
    local.app.state.ctx.http = http
    local.app.state.ctx.retry_delay = 0
    response = local.post(
        "/api/chat",
        json={
            "document_id": document_id,
            "question": "What is the governing law?",
            "history": [
                {"role": "user", "content": "Earlier question about the parties."},
                {"role": "assistant", "content": "The earlier answer named the parties."},
            ],
        },
        headers=studio(),
    )
    assert response.status_code == 200, response.text
    sent = json.dumps(http.calls[0]["json"])
    assert "Earlier question about the parties." in sent
    assert "The earlier answer named the parties." in sent
