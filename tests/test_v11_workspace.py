"""v1.1 protected hosted workspace: session documents, Talk to Agent, and operator-key gating.

Offline. A fake HTTP client records every provider call; no test touches the network.
Only the fictional contracts in sample_documents/ and inline synthetic text are used.
"""

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from services import rate_limit
from test_openrouter import FREE_MODEL, USER_KEY, FakeHTTP, gemini_payload, or_payload, studio

ROOT = Path(__file__).resolve().parents[1]
TOKEN = "test-workspace-access-code-0123456789"
ADMIN_OR_KEY = "sk-or-v1-operator-key-protected-by-code"
ADMIN_GEMINI_KEY = "operator-gemini-key-protected-by-code"
SYNTHETIC = (
    "SYNTHETIC TEST DOCUMENT. FICTIONAL PARTIES ONLY.\n"
    "Contract title: Courier Services Agreement\n"
    "Contracting parties: Lark Couriers LLC and Maple Bakery Co.\n"
    "Payment terms: The Customer shall pay each invoice within thirty (30) days of receipt.\n"
    "Governing law: This Agreement is governed by the laws of the State of Vermont.\n"
    "Termination: Either party may terminate this Agreement on sixty (60) days written notice.\n"
).encode()
AUTH = {"X-Workspace-Token": TOKEN}


def _app(monkeypatch, tmp_path, *, token=TOKEN, admin="false", byok="false"):
    monkeypatch.setenv("VERCEL", "1")
    monkeypatch.setenv("APP_MODE", "local")
    monkeypatch.setenv("WORKSPACE_ACCESS_TOKEN", token)
    monkeypatch.setenv("HOSTED_ADMIN_AI_ENABLED", admin)
    monkeypatch.setenv("HOSTED_BYOK_ENABLED", byok)
    monkeypatch.setenv("HOSTED_AI_REQUESTS_PER_MINUTE", "100")
    monkeypatch.setenv("AI_ENABLED", "true")
    monkeypatch.setenv("GEMINI_API_KEY", ADMIN_GEMINI_KEY)
    monkeypatch.setenv("GEMINI_MODEL", "gemini-3.5-flash-lite")
    monkeypatch.setenv("OPENROUTER_API_KEY", ADMIN_OR_KEY)
    monkeypatch.setenv("DATABASE_PATH", str(tmp_path / "must-not-exist.db"))
    from app import create_app
    from config import load_settings

    settings = load_settings()
    client = TestClient(create_app(settings))
    http = FakeHTTP()
    client.app.state.ctx.http = http
    client.app.state.ctx.retry_delay = 0
    return client, settings, http


@pytest.fixture(autouse=True)
def fresh_limits():
    rate_limit.reset()
    yield
    rate_limit.reset()


@pytest.fixture
def ws(tmp_path, monkeypatch):
    client, settings, http = _app(monkeypatch, tmp_path)
    with client:
        yield client, http, tmp_path / "must-not-exist.db"


@pytest.fixture
def ws_admin(tmp_path, monkeypatch):
    client, settings, http = _app(monkeypatch, tmp_path, admin="true")
    with client:
        yield client, http


def _upload(client, data=SYNTHETIC, name="courier-agreement.txt", headers=AUTH):
    return client.post("/api/session/documents/parse", files={"file": (name, data, "application/octet-stream")}, headers=headers)


def _held(client):
    parsed = _upload(client).json()
    return {
        "id": parsed["document"]["id"],
        "filename": parsed["document"]["filename"],
        "chunks": [
            {k: chunk.get(k) for k in ("chunk_index", "text", "page", "paragraph", "section", "locators")}
            for chunk in parsed["chunks"]
        ],
    }


# Configuration and access control


def test_short_or_missing_token_does_not_lock_the_public_workspace(tmp_path, monkeypatch):
    client, settings, http = _app(monkeypatch, tmp_path, token="too-short", admin="true")
    with client:
        config = client.get("/api/config").json()
        assert settings.workspace_protected is False and settings.hosted_admin_ai is False
        assert settings.gemini_api_key == "" and settings.openrouter_api_key == ""
        assert config["studio_enabled"] is True and config["session_documents"] is True
        assert config["uploads_enabled"] is False and config["ai_enabled"] is False
        assert _upload(client, headers={}).status_code == 200
        assert client.post("/api/workspace/access", headers=AUTH).status_code == 404
        assert http.calls == []


def test_operator_keys_never_load_for_hosted_visitors(tmp_path, monkeypatch):
    _client, settings, _http = _app(monkeypatch, tmp_path, admin="true")
    assert settings.hosted_admin_ai is False and settings.workspace_protected is False
    assert settings.gemini_api_key == "" and settings.openrouter_api_key == ""
    assert settings.ai_enabled is False


def test_public_config_never_exposes_secrets(ws):
    client, _http, _db = ws
    body = client.get("/api/config").text + client.get("/api/health").text + client.get("/").text
    assert TOKEN not in body and ADMIN_OR_KEY not in body and ADMIN_GEMINI_KEY not in body
    config = json.loads(client.get("/api/config").text)
    assert config["workspace_protected"] is False and config["session_documents"] and config["studio_enabled"]
    assert config["hosted_admin_ai"] is False
    assert config["uploads_enabled"] is False  # server-side storage stays off


def test_access_code_endpoint_is_gone(ws):
    client, _http, _db = ws
    assert client.post("/api/workspace/access").status_code == 404
    assert client.post("/api/workspace/access", headers=AUTH).status_code == 404
    assert client.post("/api/workspace/access", headers={"X-Workspace-Token": "wrong-code"}).status_code == 404


# Session documents


def test_upload_does_not_require_an_access_code(ws):
    client, _http, db = ws
    response = _upload(client, headers={})
    assert response.status_code == 200, response.text
    assert response.json()["stored"] is False
    assert not db.exists()


@pytest.mark.parametrize("name", ["mutual-nda.pdf", "vendor-services-agreement.docx", "employment-agreement.txt"])
def test_parses_pdf_docx_txt_without_storing(ws, name):
    client, _http, db = ws
    response = _upload(client, data=(ROOT / "sample_documents" / name).read_bytes(), name=name)
    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["stored"] is False and payload["document"]["id"].startswith("session-")
    assert payload["document"]["source"] == "session" and payload["chunks"] and payload["document"]["text"]
    listed = [item["id"] for item in client.get("/api/documents").json()["documents"]]
    assert payload["document"]["id"] not in listed and len(listed) == 3
    assert not db.exists()


def test_upload_validation(ws):
    client, _http, _db = ws
    assert _upload(client, data=b"x" * (4 * 1024 * 1024 + 10)).status_code == 413
    assert _upload(client, data=b"\x00\x01\x02binary" * 50).status_code == 400
    assert _upload(client, name="contract.exe").status_code == 400
    assert _upload(client, data=b"%PDF-not really", name="fake.pdf").status_code == 400
    assert _upload(client, data=b"").status_code == 400


def test_talk_to_document_on_session_document_extractive(ws):
    client, http, _db = ws
    document = _held(client)
    response = client.post("/api/session/chat", json={"question": "What are the payment terms?", "document": document}, headers=AUTH)
    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["abstained"] is False and payload["document_id"] == document["id"]
    assert any("thirty (30) days" in citation["excerpt"] for citation in payload["citations"])
    assert http.calls == []
    abstain = client.post("/api/session/chat", json={"question": "What is the liquidated damages cap for late delivery of aircraft parts?", "document": document}, headers=AUTH).json()
    assert abstain["abstained"] is True


def test_contract_and_risk_analysis_on_session_document(ws):
    client, _http, _db = ws
    document = _held(client)
    analysis = client.post("/api/session/analyze", json={"document": document}, headers=AUTH)
    assert analysis.status_code == 200, analysis.text
    body = analysis.json()
    assert body["stored"] is False and body["analysis"]["mode"] == "rule_based"
    fields = {field["key"]: field for field in body["analysis"]["fields"]}
    assert "Vermont" in (fields["governing_law"].get("value") or "")
    risks = client.post("/api/session/risks", json={"document": document}, headers=AUTH)
    assert risks.status_code == 200 and "findings" in risks.json()


def test_session_requests_need_code_and_reject_tampering(ws):
    client, _http, _db = ws
    document = _held(client)
    open_chat = client.post("/api/session/chat", json={"question": "What are the payment terms?", "document": document})
    assert open_chat.status_code == 200 and open_chat.json()["abstained"] is False
    bad_id = {**document, "id": "../../etc/passwd"}
    assert client.post("/api/session/risks", json={"document": bad_id}, headers=AUTH).status_code == 422
    huge = {**document, "chunks": [{"chunk_index": i, "text": "a" * 20000} for i in range(80)]}
    assert client.post("/api/session/risks", json={"document": huge}, headers=AUTH).status_code == 422
    bad_name = {**document, "filename": "x.exe"}
    assert client.post("/api/session/risks", json={"document": bad_name}, headers=AUTH).status_code == 422


def test_documents_are_isolated_between_requests(ws):
    client, _http, _db = ws
    first = _held(client)
    assert client.get(f"/api/documents/{first['id']}").status_code == 404
    other = {**first, "chunks": [{"chunk_index": 0, "text": "Governing law: the laws of Ontario apply."}]}
    answer = client.post("/api/session/chat", json={"question": "What is the governing law?", "document": other}, headers=AUTH).json()
    assert "Ontario" in answer["answer"] and "Vermont" not in answer["answer"]


# AI routing in the protected workspace


def test_byok_works_without_an_access_code(ws):
    client, http, _db = ws
    http.chat = [(200, or_payload({"in_scope": True, "answer": "Indemnification is a promise by one party to cover certain kinds of loss caused by the other. The scope depends on the contract and differs between jurisdictions."}))]
    response = client.post("/api/knowledge", json={"question": "What is indemnification?"}, headers=studio("openrouter", key=USER_KEY, model=FREE_MODEL))
    assert response.status_code == 200, response.text
    assert http.calls[0]["headers"]["Authorization"] == f"Bearer {USER_KEY}"
    assert ADMIN_OR_KEY not in response.text


def test_talk_to_agent_sends_history_but_no_document(ws):
    client, http, _db = ws
    document = _held(client)
    http.chat = [(200, or_payload({"in_scope": True, "answer": "The other party usually gives a matching promise to cover losses it causes. Terms vary by contract and jurisdiction."}))]
    history = [
        {"role": "user", "content": "What is indemnification?"},
        {"role": "assistant", "content": "A promise by one party to cover certain losses of the other."},
    ]
    response = client.post(
        "/api/knowledge",
        json={"question": "What about the other party?", "history": history},
        headers={**AUTH, **studio("openrouter", key=USER_KEY, model=FREE_MODEL)},
    )
    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["mode_label"] == "general_knowledge" and payload["citations"] == [] and payload["abstained"] is False
    sent = json.dumps(http.calls[0]["json"])
    assert "A promise by one party to cover certain losses" in sent and "What about the other party?" in sent
    assert "Lark Couriers" not in sent and document["chunks"][0]["text"][:40] not in sent
    assert http.calls[0]["headers"]["Authorization"] == f"Bearer {USER_KEY}"
    assert USER_KEY not in response.text and TOKEN not in response.text


def test_talk_to_agent_rejects_documents_and_bad_history(ws):
    client, _http, _db = ws
    headers = {**AUTH, **studio("openrouter", key=USER_KEY, model=FREE_MODEL)}
    assert client.post("/api/knowledge", json={"question": "Q?", "document_id": "sample-mutual-nda"}, headers=headers).status_code == 422
    assert client.post("/api/knowledge", json={"question": "Q?", "history": [{"role": "system", "content": "x"}]}, headers=headers).status_code == 422
    too_long = [{"role": "user", "content": "x"}] * 13
    assert client.post("/api/knowledge", json={"question": "Q?", "history": too_long}, headers=headers).status_code == 422


def test_agent_answer_naming_authorities_is_withheld(ws):
    client, http, _db = ws
    http.chat = [(200, or_payload({"in_scope": True, "answer": "Under Section 73 of the Contract Act, damages are recoverable."}))]
    payload = client.post("/api/knowledge", json={"question": "What are damages?"}, headers={**AUTH, **studio("openrouter", key=USER_KEY, model=FREE_MODEL)}).json()
    assert payload["mode_label"] == "knowledge_withheld" and "Section 73" not in payload["answer"]


def test_workspace_key_needs_admin_flag(ws):
    client, http, _db = ws
    response = client.post("/api/knowledge", json={"question": "What is an NDA?"}, headers={**AUTH, **studio("openrouter", key=None, model=FREE_MODEL)})
    assert response.status_code == 400 and "own API key" in response.json()["detail"] and http.calls == []


def test_operator_key_is_never_used_even_when_admin_flags_are_set(ws_admin):
    client, http = ws_admin
    providers = client.get("/api/ai/providers", headers=AUTH).json()
    assert all(item["admin_key_configured"] is False for item in providers["providers"])
    refused = client.post("/api/knowledge", json={"question": "What is an NDA?"}, headers={**AUTH, **studio("openrouter", key=None, model=FREE_MODEL)})
    assert refused.status_code == 400 and http.calls == []
    assert ADMIN_OR_KEY not in refused.text and ADMIN_GEMINI_KEY not in refused.text


def test_hosted_gemini_answers_use_the_visitor_key(ws_admin):
    client, http = ws_admin
    document = _held(client)
    quote = "The Customer shall pay each invoice within thirty (30) days of receipt."
    http.gemini = [(200, gemini_payload({"abstain": False, "answer": "Each invoice is due within thirty (30) days of receipt.", "citations": [{"chunk_id": f"{document['id']}_c0", "excerpt": quote}]}))]
    response = client.post(
        "/api/session/chat",
        json={"question": "What are the payment terms?", "document": document, "history": [{"role": "user", "content": "We were discussing invoices."}, {"role": "assistant", "content": "The document mentions invoices."}]},
        headers=studio("gemini", key="visitor-gemini-key-0123456789", model="gemini-3.5-flash-lite"),
    )
    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["mode_label"] == "cloud_ai" and payload["key_source"] == "user" and payload["citations"]
    assert http.calls[0]["headers"]["x-goog-api-key"] == "visitor-gemini-key-0123456789"
    sent = json.dumps(http.calls[0]["json"])
    assert "We were discussing invoices." in sent and "visitor-gemini-key" not in response.text
    assert ADMIN_GEMINI_KEY not in response.text and ADMIN_GEMINI_KEY not in sent


def test_provider_failure_falls_back_to_quotes(ws):
    client, http, _db = ws
    document = _held(client)
    http.chat = [(503, {"error": {"message": "upstream unavailable"}})]
    payload = client.post(
        "/api/session/chat",
        json={"question": "What are the payment terms?", "document": document},
        headers={**AUTH, **studio("openrouter", key=USER_KEY, model=FREE_MODEL)},
    ).json()
    assert payload["mode_label"] == "extractive_fallback" and payload["failure"] and payload["citations"]
    assert any("thirty (30) days" in citation["excerpt"] for citation in payload["citations"])


def test_local_mode_keeps_sqlite_uploads(client):
    response = client.post("/api/documents/upload", files={"file": ("courier.txt", SYNTHETIC, "text/plain")})
    assert response.status_code == 200 and response.json()["document"]["source"] == "upload"
    assert client.get("/api/config").json()["uploads_enabled"] is True
