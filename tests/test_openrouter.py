"""Mocked OpenRouter and AI Model Studio tests. No test here touches the network.

A fake HTTP client stands in for OpenRouter and Gemini and records every request, so the tests can
prove which provider was called, with which key, and that nothing was called at all when it must not be.
"""

import json
from dataclasses import replace

import httpx
import pytest

from prompts.qa import QA_SCHEMA
from services import observability, openrouter_gateway
from services.errors import GatewayError
from services.llm_gateway import CONNECTION_TEST_PROMPT
from services.openrouter_gateway import OpenRouterGateway, extract_json_text, model_problem
from test_cloud_ai import LAW_TEXT, FakeGateway, _chunk_with, _cloud, _upload

USER_KEY = "sk-or-v1-user-key-abcdef0123456789"
OTHER_KEY = "sk-or-v1-other-key-9876543210fedcba"
ADMIN_KEY = "sk-or-v1-admin-key-0000111122223333"
GEMINI_USER_KEY = "fake-gemini-user-key-0123456789abcdef"
FREE_MODEL = "meta-llama/llama-3.3-8b-instruct:free"
GOVERNING = "The governing law is the State of Texas."


def or_payload(content, model=FREE_MODEL, cost=0.0, finish="stop"):
    text = content if isinstance(content, str) else json.dumps(content)
    return {
        "id": "gen-test",
        "model": model,
        "choices": [{"index": 0, "finish_reason": finish, "message": {"role": "assistant", "content": text}}],
        "usage": {"prompt_tokens": 120, "completion_tokens": 30, "total_tokens": 150, "cost": cost},
    }


def gemini_payload(content):
    return {
        "candidates": [{"content": {"parts": [{"text": json.dumps(content)}]}, "finishReason": "STOP"}],
        "usageMetadata": {"promptTokenCount": 10, "candidatesTokenCount": 5},
        "modelVersion": "gemini-3.5-flash-lite",
    }


class FakeHTTP:
    """Routes by host. Each reply is (status, json) or an exception or raw bytes."""

    def __init__(self, chat=None, models=None, gemini=None):
        self.chat = list(chat or [])
        self.models = models
        self.gemini = list(gemini or [])
        self.calls: list[dict] = []

    def _reply(self, queue, url):
        item = queue.pop(0) if len(queue) > 1 else queue[0]
        if isinstance(item, Exception):
            raise item
        if isinstance(item, httpx.Response):
            return item
        status, body = item
        request = httpx.Request("POST", url)
        if isinstance(body, bytes):
            return httpx.Response(status, content=body, request=request)
        return httpx.Response(status, json=body, request=request)

    def post(self, url, headers=None, json=None):
        self.calls.append({"method": "POST", "url": url, "headers": dict(headers or {}), "json": json})
        if "openrouter.ai" in url:
            return self._reply(self.chat, url)
        return self._reply(self.gemini, url)

    def get(self, url, headers=None, params=None):
        self.calls.append({"method": "GET", "url": url, "headers": dict(headers or {}), "json": None})
        return httpx.Response(200, json=self.models, request=httpx.Request("GET", url))

    def hosts(self):
        return [call["url"].split("/")[2] for call in self.calls]


def studio(provider="openrouter", key=USER_KEY, model=None, retrieval="lexical", consent=True, lexical=False):
    headers = {"X-AI-Provider": provider, "X-AI-Retrieval": retrieval}
    if consent:
        headers["X-AI-Consent"] = "granted"
    if key:
        headers["X-AI-Key"] = key
    if model:
        headers["X-AI-Model"] = model
    if lexical:
        headers["X-AI-Lexical-Fallback"] = "allowed"
    return headers


def _setup(client, http, settings=None, gateway=None):
    ctx = client.app.state.ctx
    if settings is not None:
        ctx.settings = settings
    if gateway is not None:
        gateway.settings = ctx.settings
        ctx.gateway = gateway
    ctx.http = http
    ctx.retry_delay = 0
    return ctx


def _answer(client, document_id, excerpt=GOVERNING, answer="Texas law governs the agreement."):
    law = _chunk_with(client, document_id, excerpt)
    return {"abstain": False, "answer": answer, "citations": [{"chunk_id": law["id"], "excerpt": excerpt}]}


def _ask(client, document_id, headers, question="What is the governing law?"):
    return client.post("/api/chat", json={"document_id": document_id, "question": question}, headers=headers)


@pytest.fixture(autouse=True)
def clear_catalog():
    openrouter_gateway._catalog.clear()
    yield
    openrouter_gateway._catalog.clear()


# Authentication and request format


def test_request_uses_bearer_auth_free_router_and_no_paid_options(local_settings):
    http = FakeHTTP(chat=[(200, or_payload({"abstain": True, "answer": "", "citations": []}))])
    gateway = OpenRouterGateway(local_settings, api_key=USER_KEY, key_source="user", client=http, retry_delay=0)
    with observability.collect() as events:
        generation = gateway.generate("Question and evidence.", schema=QA_SCHEMA)
    call = http.calls[0]
    assert call["url"] == "https://openrouter.ai/api/v1/chat/completions"
    assert call["headers"]["Authorization"] == f"Bearer {USER_KEY}"
    body = call["json"]
    assert body["model"] == "openrouter/free"
    assert body["response_format"]["type"] == "json_schema"
    assert body["response_format"]["json_schema"]["schema"] == QA_SCHEMA
    for paid_option in ("models", "plugins", "web_search_options", "route"):
        assert paid_option not in body
    assert USER_KEY not in json.dumps(body)
    assert generation.model_version == FREE_MODEL
    assert generation.requested_model == "openrouter/free"
    assert generation.provider == "openrouter"
    assert generation.provider_cost_usd == 0.0
    event = events[0]
    assert event["provider"] == "openrouter" and event["key_source"] == "user"
    assert event["requested_model"] == "openrouter/free" and event["model"] == FREE_MODEL
    assert event["input_tokens"] == 120 and event["output_tokens"] == 30
    assert event["estimated_cost_usd"] == 0.0
    assert USER_KEY not in json.dumps(events)


def test_rejected_key_error_is_fixed_text_and_never_echoes_the_key(local_settings):
    http = FakeHTTP(chat=[(401, {"error": {"message": f"Invalid key {USER_KEY}", "code": 401}})])
    gateway = OpenRouterGateway(local_settings, api_key=USER_KEY, client=http, retry_delay=0)
    with observability.collect() as events, pytest.raises(GatewayError) as caught:
        gateway.generate("x", schema=QA_SCHEMA)
    assert "rejected the API key" in str(caught.value)
    assert USER_KEY not in str(caught.value)
    assert USER_KEY not in json.dumps(events)
    assert len(http.calls) == 1


# Model discovery


def test_discovery_lists_only_verified_free_models_and_remembers_prices(client):
    _upload(client)
    http = FakeHTTP(
        models={
            "data": [
                {"id": "openrouter/free", "name": "Free router", "pricing": {"prompt": "-1", "completion": "-1"}},
                {
                    "id": FREE_MODEL,
                    "name": "Llama free",
                    "context_length": 131072,
                    "pricing": {"prompt": "0", "completion": "0", "request": "0", "image": "0"},
                    "supported_parameters": ["response_format", "temperature"],
                },
                {"id": "openai/gpt-4o", "pricing": {"prompt": "0.0000025", "completion": "0.00001"}},
                {"id": "trick/priced-model:free", "pricing": {"prompt": "0.000001", "completion": "0"}},
            ]
        }
    )
    _setup(client, http)
    response = client.post("/api/ai/models", headers=studio())
    assert response.status_code == 200
    payload = response.json()
    assert [item["id"] for item in payload["models"]] == ["openrouter/free", FREE_MODEL]
    assert payload["models"][1]["structured_output"] is True
    assert http.calls[0]["url"] == "https://openrouter.ai/api/v1/models"
    assert USER_KEY not in response.text
    # A :free id that lists a price is rejected before any chat call.
    rejected = _ask(client, client.app.state.ctx.repo.list_documents()[0]["id"], studio(model="trick/priced-model:free"))
    assert rejected.status_code == 400
    assert "lists a price" in rejected.json()["detail"]
    assert all(call["method"] == "GET" for call in http.calls)


def test_discovery_test_and_chat_require_consent(client):
    document_id = _upload(client)
    http = FakeHTTP(chat=[(200, or_payload("OK"))], models={"data": []})
    _setup(client, http)
    for response in (
        client.post("/api/ai/models", headers=studio(consent=False)),
        client.post("/api/ai/test", headers=studio(consent=False)),
        _ask(client, document_id, studio(consent=False)),
    ):
        assert response.status_code == 428
        assert "consent" in response.json()["detail"]
    assert http.calls == []


def test_connection_test_sends_only_synthetic_text(client):
    http = FakeHTTP(chat=[(200, or_payload("OK"))])
    _setup(client, http)
    response = client.post("/api/ai/test", headers=studio())
    result = response.json()
    assert result["ok"] is True
    assert result["requested_model"] == "openrouter/free"
    assert result["returned_model"] == FREE_MODEL
    assert result["provider_cost_usd"] == 0.0
    body = http.calls[0]["json"]
    assert body["max_tokens"] == 16
    assert body["messages"] == [{"role": "user", "content": CONNECTION_TEST_PROMPT}]
    events = client.app.state.ctx.repo.list_ai_events()
    assert events[0]["operation"] == "test_connection" and events[0]["source"] == "studio"
    assert events[0]["provider"] == "openrouter" and events[0]["key_source"] == "user"
    assert USER_KEY not in response.text and USER_KEY not in json.dumps(events)


# Grounded generation and structured output


def test_openrouter_answer_with_lexical_retrieval_is_labeled_and_cited(client):
    document_id = _upload(client)
    http = FakeHTTP()
    _setup(client, http)
    http.chat = [(200, or_payload(_answer(client, document_id)))]
    payload = _ask(client, document_id, studio()).json()
    assert payload["mode_label"] == "cloud_ai"
    assert payload["generation_provider"] == "openrouter"
    assert payload["requested_model"] == "openrouter/free"
    assert payload["generation_model"] == FREE_MODEL
    assert payload["retrieval"] == "lexical" and payload["embedding_model"] is None
    assert payload["key_source"] == "user"
    assert payload["citations"][0]["excerpt"] == GOVERNING
    assert payload["ai_route"]["provider"] == "openrouter"
    assert http.hosts() == ["openrouter.ai"]
    prompt = http.calls[0]["json"]["messages"][0]["content"]
    assert "<question>" in prompt and "untrusted document text" in prompt and GOVERNING in prompt
    assert USER_KEY not in json.dumps(payload)


def test_openrouter_generation_with_gemini_semantic_retrieval(client, local_settings):
    document_id = _upload(client)
    gemini = FakeGateway()
    http = FakeHTTP()
    _setup(client, http, settings=_cloud(local_settings), gateway=gemini)
    http.chat = [(200, or_payload(_answer(client, document_id)))]
    payload = _ask(client, document_id, studio(retrieval="semantic")).json()
    assert payload["mode_label"] == "cloud_ai"
    assert payload["retrieval"] == "semantic"
    assert payload["embedding_model"] == "gemini-embedding-2"
    assert payload["generation_provider"] == "openrouter"
    assert gemini.query_calls == 1 and gemini.generate_calls == 0
    assert http.hosts() == ["openrouter.ai"]


@pytest.mark.parametrize(
    "wrap",
    [
        lambda body: f"```json\n{body}\n```",
        lambda body: f"Here is the JSON you asked for:\n{body}\nThanks.",
    ],
)
def test_fenced_or_wrapped_json_is_accepted_after_validation(client, wrap):
    document_id = _upload(client)
    http = FakeHTTP()
    _setup(client, http)
    http.chat = [(200, or_payload(wrap(json.dumps(_answer(client, document_id)))))]
    assert _ask(client, document_id, studio()).json()["mode_label"] == "cloud_ai"


@pytest.mark.parametrize(
    "content, reason",
    [
        ("I think the answer is Texas.", "did not match the expected answer format"),
        ({"abstain": "perhaps", "answer": "Texas", "citations": []}, "did not match the expected answer format"),
        ({"abstain": False, "answer": "Texas law governs.", "citations": []}, "without a citation"),
        ("BAD_EXCERPT", "not in the cited chunk"),
        ("VERDICT", "legal verdict"),
    ],
)
def test_unverified_openrouter_output_falls_back_with_a_label(client, content, reason):
    document_id = _upload(client)
    http = FakeHTTP()
    _setup(client, http)
    if content == "BAD_EXCERPT":
        content = _answer(client, document_id)
        content["citations"][0]["excerpt"] = "The governing law is the State of Nevada."
    elif content == "VERDICT":
        content = _answer(client, document_id, answer="Texas law governs, so the contract is enforceable.")
    http.chat = [(200, or_payload(content))]
    payload = _ask(client, document_id, studio()).json()
    assert payload["mode_label"] == "extractive_fallback"
    assert payload["generation_provider"] == "openrouter"
    assert reason in payload["fallback_reason"]
    assert payload["cloud_used"] is False


def test_extract_json_text_keeps_invalid_text_for_validation():
    assert extract_json_text('```json\n{"a": 1}\n```') == '{"a": 1}'
    assert extract_json_text('prefix {"a": 1} suffix') == '{"a": 1}'
    assert extract_json_text("no json here") == "no json here"


# Free-only restrictions


@pytest.mark.parametrize(
    "model, expected",
    [
        ("openrouter/free", None),
        (FREE_MODEL, None),
        ("openai/gpt-4o", "Free-only mode allows"),
        ("openrouter/auto", "Free-only mode allows"),
        ("meta-llama/llama-3.3-8b-instruct:online", "add-ons"),
        ("meta-llama/llama-3.3-8b-instruct:free:online", "add-ons"),
        ("bad model id", "not valid"),
    ],
)
def test_model_rules_in_free_only_mode(model, expected):
    problem = model_problem(model, free_only=True)
    if expected is None:
        assert problem is None
    else:
        assert expected in problem


def test_paid_model_request_is_rejected_before_any_call(client):
    document_id = _upload(client)
    http = FakeHTTP(chat=[(200, or_payload("unused"))])
    _setup(client, http)
    for model in ("openai/gpt-4o", "anthropic/claude-sonnet:online"):
        response = _ask(client, document_id, studio(model=model))
        assert response.status_code == 400
        assert USER_KEY not in response.text
    assert client.post("/api/ai/test", headers=studio(model="openai/gpt-4o")).status_code == 400
    assert http.calls == []


@pytest.mark.parametrize(
    "returned_model, cost, reason",
    [
        ("openai/gpt-4o", None, "not verified as free"),
        (FREE_MODEL, 0.0021, "reported a charge"),
        ("", None, "could not verify the answer"),
    ],
)
def test_paid_route_in_the_response_is_discarded(client, returned_model, cost, reason):
    document_id = _upload(client)
    http = FakeHTTP()
    _setup(client, http)
    http.chat = [(200, or_payload(_answer(client, document_id), model=returned_model, cost=cost))]
    payload = _ask(client, document_id, studio()).json()
    assert payload["mode_label"] == "extractive_fallback"
    assert reason in payload["fallback_reason"]


def test_free_only_defaults_on(monkeypatch):
    from config import load_settings

    monkeypatch.setenv("VERCEL", "")
    monkeypatch.setenv("APP_MODE", "local")
    for raw, expected in (("", True), ("true", True), ("maybe", True), ("false", False)):
        monkeypatch.setenv("OPENROUTER_FREE_ONLY", raw)
        assert load_settings().openrouter_free_only is expected
    monkeypatch.setenv("OPENROUTER_MODEL", "")
    assert load_settings().openrouter_model == "openrouter/free"


# Provider failures: labeled extractive fallback, and never a switch to another provider


@pytest.mark.parametrize(
    "reply, reason",
    [
        ((402, {"error": {"code": 402, "message": "Insufficient credits"}}), "insufficient credits"),
        ((429, {"error": {"code": 429}}), "rate limit"),
        ((503, {"error": {"code": 503}}), "No OpenRouter provider"),
        ((404, {"error": {"code": 404}}), "model is unavailable"),
        ((400, {"error": {"code": 400}}), "rejected the request"),
        (httpx.ReadTimeout("slow"), "timed out"),
        ((200, b"<html>not json</html>"), "malformed JSON"),
        ((200, {"choices": []}), "malformed response"),
        ((200, {"error": {"code": 502, "message": "upstream"}}), "returned an error"),
        ((200, or_payload("", finish="stop")), "empty response"),
        ((200, or_payload('{"abstain": false', finish="length")), "stopped early"),
    ],
)
def test_provider_failures_fall_back_without_switching_provider(client, local_settings, reply, reason):
    document_id = _upload(client)
    gemini = FakeGateway({"abstain": True, "answer": "", "citations": []})
    http = FakeHTTP(chat=[reply])
    _setup(client, http, settings=_cloud(local_settings), gateway=gemini)
    payload = _ask(client, document_id, studio()).json()
    assert payload["mode_label"] == "extractive_fallback"
    assert reason in payload["fallback_reason"]
    assert payload["generation_provider"] == "openrouter"
    assert gemini.generate_calls == 0
    assert set(http.hosts()) == {"openrouter.ai"}
    assert USER_KEY not in json.dumps(payload)


def test_rate_limit_is_retried_before_failing(local_settings):
    http = FakeHTTP(chat=[(429, {}), (503, {}), (200, or_payload({"abstain": True, "answer": "", "citations": []}))])
    gateway = OpenRouterGateway(local_settings, api_key=USER_KEY, client=http, retry_delay=0)
    with observability.collect() as events:
        gateway.generate("x", schema=QA_SCHEMA)
    assert len(http.calls) == 3
    assert events[0]["attempts"] == 3 and events[0]["status"] == "ok"


class DownEmbeddings(FakeGateway):
    def embed_query(self, question):
        raise GatewayError("The cloud AI quota or rate limit was reached (status 429).")


def test_embedding_failure_uses_lexical_only_when_authorized(client, local_settings):
    document_id = _upload(client)
    http = FakeHTTP()
    _setup(client, http, settings=_cloud(local_settings), gateway=DownEmbeddings())
    http.chat = [(200, or_payload(_answer(client, document_id)))]

    refused = _ask(client, document_id, studio(retrieval="semantic")).json()
    assert refused["mode_label"] == "extractive_fallback"
    assert "Semantic retrieval failed" in refused["fallback_reason"]
    assert http.calls == []

    allowed = _ask(client, document_id, studio(retrieval="semantic", lexical=True)).json()
    assert allowed["mode_label"] == "cloud_ai"
    assert allowed["retrieval"] == "lexical"
    assert "Lexical retrieval was used instead, as authorized" in allowed["retrieval_fallback_reason"]
    assert len(http.calls) == 1


# Credential redaction and isolation


def test_keys_are_request_scoped_and_never_stored(client):
    document_id = _upload(client)
    http = FakeHTTP()
    ctx = _setup(client, http)
    http.chat = [(200, or_payload(_answer(client, document_id)))]

    first = _ask(client, document_id, studio(key=USER_KEY))
    second = _ask(client, document_id, studio(key=OTHER_KEY))
    # Without Studio headers the administrator default applies. Cloud AI is off here, so nothing is sent.
    third = _ask(client, document_id, {})
    assert [call["headers"]["Authorization"] for call in http.calls] == [f"Bearer {USER_KEY}", f"Bearer {OTHER_KEY}"]
    assert third.json()["mode_label"] == "extractive" and third.json()["cloud_used"] is False

    analytics = client.get("/api/analytics").text + client.get("/api/ai-events").text
    for key in (USER_KEY, OTHER_KEY):
        for response in (first, second, third):
            assert key not in response.text
        assert key not in analytics
        assert key not in json.dumps(ctx.repo.list_ai_events())
        assert key.encode() not in ctx.settings.database_path.read_bytes()
    assert {event["key_source"] for event in ctx.repo.list_ai_events() if event["operation"] == "generate_answer"} == {"user"}


def test_malformed_key_is_rejected_without_echo(client):
    document_id = _upload(client)
    http = FakeHTTP()
    _setup(client, http)
    bad = "short"
    response = _ask(client, document_id, studio(key=bad))
    assert response.status_code == 400
    assert bad not in response.json()["detail"]
    assert http.calls == []


def test_gemini_user_key_is_sent_only_to_gemini(client, local_settings):
    document_id = _upload(client)
    http = FakeHTTP()
    _setup(client, http, settings=replace(local_settings, gemini_model="gemini-3.5-flash-lite"))
    http.gemini = [(200, gemini_payload(_answer(client, document_id)))]
    payload = _ask(client, document_id, studio(provider="gemini", key=GEMINI_USER_KEY)).json()
    assert payload["mode_label"] == "cloud_ai"
    assert payload["generation_provider"] == "gemini" and payload["key_source"] == "user"
    call = http.calls[0]
    assert call["url"].startswith("https://generativelanguage.googleapis.com/")
    assert call["headers"] == {"x-goog-api-key": GEMINI_USER_KEY}
    assert GEMINI_USER_KEY not in json.dumps(payload)


# Gemini regression and administrator configuration


def test_default_gemini_path_is_unchanged_without_studio_headers(client, local_settings):
    document_id = _upload(client)
    gemini = FakeGateway()
    http = FakeHTTP()
    _setup(client, http, settings=_cloud(local_settings), gateway=gemini)
    gemini.answer = _answer(client, document_id)
    payload = _ask(client, document_id, {}).json()
    assert payload["mode_label"] == "cloud_ai"
    assert payload["retrieval"] == "semantic"
    assert payload["generation_provider"] == "gemini"
    assert payload["key_source"] == "admin"
    assert gemini.generate_calls == 1 and gemini.query_calls == 1
    assert http.calls == []


def test_admin_openrouter_default_uses_env_key(client, local_settings):
    document_id = _upload(client)
    http = FakeHTTP()
    settings = replace(local_settings, ai_enabled=True, ai_provider="openrouter", openrouter_api_key=ADMIN_KEY)
    _setup(client, http, settings=settings)
    http.chat = [(200, or_payload(_answer(client, document_id)))]
    payload = _ask(client, document_id, {}).json()
    assert payload["mode_label"] == "cloud_ai"
    assert payload["generation_provider"] == "openrouter" and payload["key_source"] == "admin"
    assert payload["retrieval"] == "lexical"
    assert http.calls[0]["headers"]["Authorization"] == f"Bearer {ADMIN_KEY}"
    providers = client.get("/api/ai/providers")
    assert providers.json()["providers"][1]["admin_key_configured"] is True
    assert ADMIN_KEY not in providers.text and ADMIN_KEY not in client.get("/api/config").text


def test_contract_review_through_openrouter_is_verified(client):
    document_id = _upload(client)
    http = FakeHTTP()
    _setup(client, http)
    law = _chunk_with(client, document_id, GOVERNING)
    review = {
        "summary": [
            {"point": "Texas law governs.", "citations": [{"chunk_id": law["id"], "excerpt": GOVERNING}]},
            {"point": "Payment is due in 45 days.", "citations": [{"chunk_id": law["id"], "excerpt": GOVERNING}]},
        ],
        "fields": [],
        "risks": [],
    }
    http.chat = [(200, or_payload(review))]
    analysis = client.post(f"/api/documents/{document_id}/analyze", headers=studio()).json()["analysis"]
    assert analysis["mode"] == "cloud_ai"
    assert analysis["generation_provider"] == "openrouter"
    assert analysis["generation_model"] == FREE_MODEL
    assert [item["point"] for item in analysis["summary"]] == ["Texas law governs."]
    assert analysis["rejected_count"] == 1


# Hosted mode


def test_hosted_mode_accepts_a_user_key_and_ignores_the_operator_key(hosted_client, monkeypatch):
    client, database_path = hosted_client
    http = FakeHTTP(chat=[(200, or_payload("OK"))], models={"data": []})
    client.app.state.ctx.http = http
    assert client.get("/api/config").json()["studio_enabled"] is True
    providers = client.get("/api/ai/providers")
    assert providers.status_code == 200
    assert all(item["admin_key_configured"] is False for item in providers.json()["providers"])
    assert client.post("/api/ai/test", headers=studio(key=None)).status_code == 400
    tested = client.post("/api/ai/test", headers=studio())
    assert tested.status_code == 200, tested.text
    assert http.calls[0]["headers"]["Authorization"] == f"Bearer {USER_KEY}"
    assert ADMIN_KEY not in tested.text
    assert database_path.exists() is False

    from config import load_settings

    monkeypatch.setenv("VERCEL", "1")
    monkeypatch.setenv("AI_ENABLED", "true")
    monkeypatch.setenv("AI_PROVIDER", "openrouter")
    monkeypatch.setenv("OPENROUTER_API_KEY", ADMIN_KEY)
    monkeypatch.setenv("HOSTED_ADMIN_AI_ENABLED", "true")
    monkeypatch.setenv("WORKSPACE_ACCESS_TOKEN", "test-workspace-access-code-0123456789")
    settings = load_settings()
    assert settings.hosted and settings.ai_enabled is False and settings.openrouter_api_key == ""
    assert settings.hosted_admin_ai is False and settings.workspace_protected is False
