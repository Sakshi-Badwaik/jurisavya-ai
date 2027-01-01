"""Shared test app fixtures. Tests never read cloud settings from the developer's .env."""

from dataclasses import replace

import pytest
from fastapi.testclient import TestClient

ISOLATED = (
    "GEMINI_MODEL",
    "GEMINI_EMBEDDING_MODEL",
    "GEMINI_INPUT_USD_PER_MILLION",
    "GEMINI_OUTPUT_USD_PER_MILLION",
    "GEMINI_EMBED_USD_PER_MILLION",
    "OPENROUTER_API_KEY",
    "OPENROUTER_MODEL",
    "OPENROUTER_FREE_ONLY",
    "AI_PROVIDER",
    "AI_LEXICAL_FALLBACK",
    "HOSTED_BYOK_ENABLED",
    "HOSTED_AI_REQUESTS_PER_MINUTE",
    "WORKSPACE_ACCESS_TOKEN",
    "HOSTED_ADMIN_AI_ENABLED",
)


@pytest.fixture(autouse=True)
def isolate_cloud_settings(monkeypatch):
    for name in ISOLATED:
        monkeypatch.setenv(name, "")
    monkeypatch.setenv("EMBEDDING_DIMENSIONS", "768")


@pytest.fixture
def local_settings(tmp_path, monkeypatch):
    monkeypatch.setenv("APP_MODE", "local")
    monkeypatch.setenv("VERCEL", "")
    monkeypatch.setenv("AI_ENABLED", "false")
    monkeypatch.setenv("GEMINI_API_KEY", "")
    monkeypatch.setenv("DATABASE_PATH", str(tmp_path / "jurisavya.db"))
    monkeypatch.setenv("SEED_SAMPLES", "false")
    from config import load_settings

    return load_settings()


@pytest.fixture
def client(local_settings):
    from app import create_app

    with TestClient(create_app(local_settings)) as test_client:
        yield test_client


@pytest.fixture
def hosted_client(tmp_path, monkeypatch):
    monkeypatch.setenv("VERCEL", "1")
    monkeypatch.setenv("APP_MODE", "local")
    monkeypatch.setenv("AI_ENABLED", "true")
    monkeypatch.setenv("GEMINI_API_KEY", "secret-key")
    monkeypatch.setenv("DATABASE_PATH", str(tmp_path / "should-not-exist.db"))
    monkeypatch.setenv("SEED_SAMPLES", "true")
    from config import load_settings
    from app import create_app

    settings = load_settings()
    assert settings.mode == "hosted"
    assert settings.ai_enabled is False
    with TestClient(create_app(settings)) as test_client:
        yield test_client, tmp_path / "should-not-exist.db"
