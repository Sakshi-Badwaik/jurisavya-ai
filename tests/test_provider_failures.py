"""Mocked provider failures: classification, recovery actions, no provider switching, and reporting.

No test here touches the network. Fake HTTP replies stand in for TLS interception, filter block pages,
bad keys, rate limits, exhausted quotas, and outages.
"""

import json
from dataclasses import replace

import httpx
import pytest

from evaluation import dashboard
from evaluation.provider_comparison import failure_split
from prompts.qa import QA_SCHEMA
from services.errors import GatewayError
from services.failures import describe, failure_class, kind_of, transport_kind
from services.llm_gateway import LLMGateway
from services.openrouter_gateway import OpenRouterGateway
from test_openrouter import ADMIN_KEY, USER_KEY, FakeHTTP, _answer, _ask, _setup, _upload, or_payload, studio

GEMINI_KEY = "fake-gemini-admin-key-0123456789abcdef"
TLS_ERROR = "[SSL: CERTIFICATE_VERIFY_FAILED] certificate verify failed: unable to get local issuer certificate"
ALL_ACTIONS = {"change_provider", "test_connection", "continue_extractive"}


def block_page(status=403):
    return httpx.Response(
        status,
        headers={"content-type": "text/html; charset=utf-8"},
        content=b"<html><title>Access Denied</title>Blocked by policy. Ticket 12345</html>",
        request=httpx.Request("POST", "https://example.invalid"),
    )


def openrouter(settings, http):
    return OpenRouterGateway(settings, api_key=USER_KEY, key_source="user", client=http, retry_delay=0)


def gemini(settings, http):
    settings = replace(settings, ai_enabled=True, gemini_api_key=GEMINI_KEY, gemini_model="gemini-3.5-flash-lite")
    return LLMGateway(settings, client=http, retry_delay=0)


def raised(gateway) -> GatewayError:
    with pytest.raises(GatewayError) as info:
        gateway.generate("Question and evidence.", schema=QA_SCHEMA)
    return info.value


# Classification


def test_tls_failure_is_named_and_not_retried(local_settings):
    http = FakeHTTP(chat=[httpx.ConnectError(TLS_ERROR)])
    error = raised(openrouter(local_settings, http))
    assert error.kind == "tls_interception"
    assert len(http.calls) == 1
    assert "certificate" in str(error).lower() and USER_KEY not in str(error)
    info = describe(error)
    assert info["class"] == "connection" and {item["id"] for item in info["recovery"]} == ALL_ACTIONS
    assert "verification stays on" in info["detail"].lower()


def test_tls_failure_is_found_through_the_exception_chain():
    try:
        try:
            raise OSError(TLS_ERROR)
        except OSError as inner:
            raise httpx.ConnectError("connection failed") from inner
    except httpx.ConnectError as outer:
        assert transport_kind(outer) == "tls_interception"
    assert transport_kind(httpx.ConnectError("Name or service not known")) == "network_unreachable"


@pytest.mark.parametrize("build", [openrouter, gemini])
def test_html_block_page_is_network_restriction_and_page_text_is_not_echoed(local_settings, build):
    http = FakeHTTP(chat=[block_page()], gemini=[block_page()])
    error = raised(build(local_settings, http))
    assert error.kind == "network_restricted"
    assert "web page instead of JSON" in str(error)
    assert "Access Denied" not in str(error) and "12345" not in str(error)


@pytest.mark.parametrize(
    ("status", "kind"),
    [(401, "auth"), (402, "quota"), (429, "rate_limit"), (503, "outage"), (404, "model_unavailable")],
)
def test_openrouter_status_kinds(local_settings, status, kind):
    http = FakeHTTP(chat=[(status, {"error": {"code": status, "message": f"provider text {USER_KEY}"}})])
    error = raised(openrouter(local_settings, http))
    assert error.kind == kind
    assert USER_KEY not in str(error) and "provider text" not in str(error)


@pytest.mark.parametrize(
    ("status", "kind"),
    [(401, "auth"), (403, "auth"), (429, "rate_limit"), (500, "outage"), (404, "model_unavailable")],
)
def test_gemini_status_kinds(local_settings, status, kind):
    http = FakeHTTP(gemini=[(status, {"error": {"status": "X", "message": f"provider text {GEMINI_KEY}"}})])
    error = raised(gemini(local_settings, http))
    assert error.kind == kind
    assert GEMINI_KEY not in str(error) and "provider text" not in str(error)


def test_legacy_messages_and_quality_failures_are_classified():
    assert kind_of("OpenRouter could not be reached.") == "network_unreachable"
    assert failure_class("OpenRouter could not be reached.") == "connection"
    assert failure_class("The model output could not be verified against the document.") == "quality"
    assert failure_class("Free-only mode is on and this model is not verified as free.") == "policy"
    assert failure_class(None) is None


# End to end: labeled fallback, recovery actions, and no provider switch


def test_chat_fallback_carries_failure_and_never_switches_provider(client):
    document_id = _upload(client)
    http = FakeHTTP(chat=[httpx.ConnectError(TLS_ERROR)])
    _setup(client, http)
    response = _ask(client, document_id, studio())
    payload = response.json()
    assert payload["mode_label"] == "extractive_fallback"
    assert payload["failure"]["kind"] == "tls_interception"
    assert payload["failure"]["class"] == "connection"
    assert {item["id"] for item in payload["failure"]["recovery"]} == ALL_ACTIONS
    assert set(http.hosts()) == {"openrouter.ai"}
    assert USER_KEY not in response.text


def test_contract_review_fallback_carries_failure(client):
    document_id = _upload(client)
    http = FakeHTTP(chat=[block_page()])
    _setup(client, http)
    analysis = client.post(f"/api/documents/{document_id}/analyze", headers=studio()).json()["analysis"]
    assert analysis["mode"] == "rule_based_fallback"
    assert analysis["failure"]["kind"] == "network_restricted"
    assert set(http.hosts()) == {"openrouter.ai"}


def test_studio_test_reports_failure_with_recovery(client):
    http = FakeHTTP(chat=[(401, {"error": {"code": 401, "message": "bad key"}})])
    _setup(client, http)
    response = client.post("/api/ai/test", headers=studio())
    result = response.json()
    assert result["ok"] is False
    assert result["failure"]["kind"] == "auth" and result["failure"]["class"] == "connection"
    assert USER_KEY not in response.text


def test_continue_in_extractive_mode_blocks_the_admin_default(client, local_settings):
    document_id = _upload(client)
    http = FakeHTTP()
    settings = replace(local_settings, ai_enabled=True, ai_provider="openrouter", openrouter_api_key=ADMIN_KEY)
    _setup(client, http, settings=settings)
    http.chat = [(200, or_payload(_answer(client, document_id)))]
    payload = _ask(client, document_id, {"X-AI-Mode": "extractive"}).json()
    assert payload["mode_label"] == "extractive"
    assert http.calls == []
    assert _ask(client, document_id, {}).json()["mode_label"] == "cloud_ai"


def test_fallback_events_store_error_kind_and_split_by_class(client):
    document_id = _upload(client)
    http = FakeHTTP(chat=[httpx.ConnectError(TLS_ERROR)])
    _setup(client, http)
    _ask(client, document_id, studio())
    repo = client.app.state.ctx.repo
    fallback = [event for event in repo.list_ai_events() if event["operation"] == "fallback"]
    assert fallback and fallback[0]["error_kind"] == "tls_interception"
    assert repo.ai_metrics()["fallbacks_by_class"] == {"connection": 1, "quality": 0, "policy": 0}


# Evaluation reporting


def _row(mode, passed, reason=None, kind=None):
    return {"mode": mode, "passed": passed, "fallback_reason": reason, "failure_class": kind, "expect": "answer"}


def test_connection_failures_are_not_scored_as_model_quality():
    rows = [_row("extractive_fallback", False, "OpenRouter could not be reached.") for _ in range(5)]
    split = failure_split(rows)
    assert split["quality_status"] == "not_measured_connection"
    assert split["connection_failures"] == 5 and split["quality_failures"] == 0
    assert split["quality_passed"] == {"passed": 0, "total": 0}

    mixed = [_row("cloud_ai", True), _row("cloud_ai", False), _row("extractive_fallback", False, kind="connection")]
    split = failure_split(mixed)
    assert split["quality_status"] == "partially_measured"
    assert split["quality_passed"] == {"passed": 1, "total": 2}
    assert split["quality_failures"] == 1


def test_dashboard_shows_openrouter_as_not_measured(tmp_path, monkeypatch, client):
    rows = [
        {"provider": "gemini", "requested_model": "gemini-3.5-flash-lite", "returned_model": "gemini-3.5-flash-lite",
         "mode": "cloud_ai", "passed": True, "fallback_reason": None, "latency_ms": 3000, "input_tokens": 600,
         "output_tokens": 90, "reported_cost_usd": None, "expect": "answer"},
        {"provider": "openrouter", "requested_model": "openrouter/free", "returned_model": None,
         "mode": "extractive_fallback", "passed": False, "fallback_reason": "OpenRouter could not be reached.",
         "latency_ms": 20, "input_tokens": None, "output_tokens": None, "reported_cost_usd": None, "expect": "answer"},
    ]
    report = {"finished_at": "2027-01-01T00:00:00+0000", "retrieval": "semantic", "cases": rows,
              "arms": {"gemini": {}, "openrouter": {}}}
    (tmp_path / "provider_comparison_latest.json").write_text(json.dumps(report))
    monkeypatch.setattr(dashboard, "RESULTS_DIR", tmp_path)
    providers = {item["provider"]: item for item in dashboard.provider_comparison()["providers"]}
    assert providers["openrouter"]["quality"] == "Not measured — network restricted"
    assert providers["openrouter"]["median_latency_ms"] is None
    assert providers["gemini"]["quality"] == "1/1 passed"
    assert providers["gemini"]["returned_models"] == ["gemini-3.5-flash-lite"]

    http = FakeHTTP()
    _setup(client, http)
    summary = client.get("/api/evaluation/summary").json()
    assert summary["human_review"]["available"] is False
    assert http.calls == []
