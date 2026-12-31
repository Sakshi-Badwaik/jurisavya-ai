"""Security regressions: ignored secrets, hosted lockdown, no key in responses, opt-in live evaluation."""

import json
import shutil
import sqlite3
import subprocess
from pathlib import Path

import httpx
import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.skipif(shutil.which("git") is None or not (ROOT / ".git").exists(), reason="git repository not available")
@pytest.mark.parametrize("path", [".env", ".env.local", "data/jurisavya.db", "data/live_eval.db", "anything.sqlite3"])
def test_secrets_and_databases_are_gitignored(path):
    result = subprocess.run(["git", "check-ignore", "-q", path], cwd=ROOT, check=False)
    assert result.returncode == 0, f"{path} is not ignored"


def test_env_example_is_tracked_and_has_no_key():
    text = (ROOT / ".env.example").read_text(encoding="utf-8")
    assert "GEMINI_API_KEY=\n" in text
    assert "AI_ENABLED=false" in text


def test_no_endpoint_returns_the_key(client, local_settings, monkeypatch):
    from dataclasses import replace

    secret = "AQ.secret-for-test-0123456789"
    settings = replace(local_settings, ai_enabled=True, gemini_api_key=secret, gemini_model="gemini-3.5-flash-lite", gemini_embedding_model="gemini-embedding-2")

    class Offline:
        def post(self, url, headers=None, json=None):
            raise httpx.ConnectError(f"offline test for {headers['x-goog-api-key']}")

    client.app.state.ctx.settings = settings
    from services.llm_gateway import LLMGateway

    client.app.state.ctx.gateway = LLMGateway(settings, client=Offline(), retry_delay=0)
    upload = client.post("/api/documents/upload", files={"file": ("a.txt", b"The governing law is the State of Texas.\n", "text/plain")})
    document_id = upload.json()["document"]["id"]
    responses = [
        client.get("/api/config"),
        client.get("/api/health"),
        client.get("/api/index"),
        client.post("/api/chat", json={"document_id": document_id, "question": "What is the governing law?"}),
        client.post(f"/api/documents/{document_id}/analyze"),
        client.post(f"/api/documents/{document_id}/index"),
        client.get("/api/analytics"),
        client.get("/api/ai-events"),
        client.get("/api/evaluation/live"),
    ]
    for response in responses:
        assert secret not in response.text, response.url
    chat = responses[3].json()
    assert chat["mode_label"] == "extractive_fallback"
    assert "could not be reached" in chat["fallback_reason"]


def test_hosted_mode_forces_ai_off_and_blocks_writes(hosted_client):
    client, database_path = hosted_client
    config = client.get("/api/config").json()
    assert config["ai_enabled"] is False and config["ai_provider"] is None
    assert client.post("/api/documents/upload", files={"file": ("a.txt", b"x", "text/plain")}).status_code == 403
    assert client.delete("/api/documents/sample-mutual-nda").status_code == 403
    assert client.post("/api/documents/sample-mutual-nda/index").status_code == 403
    answer = client.post("/api/chat", json={"document_id": "sample-mutual-nda", "question": "What is the governing law?"}).json()
    assert answer["mode_label"] == "extractive" and answer["cloud_used"] is False
    assert client.get("/api/analytics").json()["ai_observability"] is None
    assert database_path.exists() is False


def test_app_mode_hosted_also_forces_ai_off(monkeypatch):
    monkeypatch.setenv("VERCEL", "")
    monkeypatch.setenv("APP_MODE", "hosted")
    monkeypatch.setenv("AI_ENABLED", "true")
    monkeypatch.setenv("GEMINI_API_KEY", "key")
    from config import load_settings

    settings = load_settings()
    assert settings.hosted and settings.ai_enabled is False and settings.uploads_enabled is False


def test_existing_database_is_migrated_in_place(tmp_path):
    from database.sqlite_repository import SqliteRepository

    path = tmp_path / "old.db"
    with sqlite3.connect(path) as conn:
        conn.executescript(
            """
            CREATE TABLE embeddings (id TEXT PRIMARY KEY, chunk_id TEXT, document_id TEXT, model TEXT,
              dimensions INTEGER, vector_json TEXT, created_at TEXT, UNIQUE (chunk_id, model, dimensions));
            CREATE TABLE messages (id TEXT PRIMARY KEY, conversation_id TEXT, role TEXT, content TEXT,
              retrieval TEXT, citations_json TEXT, abstained INTEGER, created_at TEXT);
            INSERT INTO messages VALUES ('m1', 'c1', 'user', 'kept', NULL, '[]', 0, 'now');
            """
        )
    SqliteRepository(path).init()
    with sqlite3.connect(path) as conn:
        columns = {row[1] for row in conn.execute("PRAGMA table_info(embeddings)")}
        assert {"input_format", "content_hash"} <= columns
        assert conn.execute("SELECT content FROM messages").fetchone()[0] == "kept"
        assert conn.execute("SELECT name FROM sqlite_master WHERE name = 'ai_events'").fetchone()


def test_live_evaluation_is_opt_in(monkeypatch, tmp_path, local_settings):
    from evaluation import live_evaluation

    def refuse(*_args, **_kwargs):
        raise AssertionError("no network without --live")

    monkeypatch.setattr("services.llm_gateway.LLMGateway._post", refuse)
    latest = tmp_path / "live_latest.json"
    monkeypatch.setattr(live_evaluation, "LATEST_PATH", latest)
    monkeypatch.setattr(live_evaluation, "RESULTS_DIR", tmp_path)
    assert live_evaluation.main(["--subset", "core", "--database", str(tmp_path / "eval.db")]) == 0
    assert latest.exists() is False
    assert live_evaluation.main(["--live", "--subset", "core", "--database", str(tmp_path / "eval.db")]) == 2


def test_dashboard_reads_saved_live_report_without_running(client, monkeypatch, tmp_path):
    from evaluation import live_evaluation

    def refuse(*_args, **_kwargs):
        raise AssertionError("dashboard must not run a live evaluation")

    monkeypatch.setattr(live_evaluation, "main", refuse)
    monkeypatch.setattr("services.llm_gateway.LLMGateway._post", refuse)
    monkeypatch.setattr(live_evaluation, "LATEST_PATH", tmp_path / "missing.json")
    assert client.get("/api/evaluation/live").json()["available"] is False
    saved = tmp_path / "saved.json"
    saved.write_text(json.dumps({"subset": "core", "arms": {}}), encoding="utf-8")
    monkeypatch.setattr(live_evaluation, "LATEST_PATH", saved)
    assert client.get("/api/evaluation/live").json()["available"] is True
