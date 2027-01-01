"""Mocked tests for the opt-in provider comparison. Fake providers only; no network."""

import json

import httpx
import pytest

from evaluation import provider_comparison
from services import observability
from services.errors import GatewayError
from services.llm_gateway import Generation
from test_cloud_ai import _vector

GEMINI_KEY = "fake-gemini-comparison-key-0123456789"
OPENROUTER_KEY = "sk-or-v1-comparison-test-key-0123456789"


@pytest.fixture
def comparison_env(tmp_path, monkeypatch):
    monkeypatch.setenv("APP_MODE", "local")
    monkeypatch.setenv("VERCEL", "")
    monkeypatch.setenv("AI_ENABLED", "false")
    monkeypatch.setenv("GEMINI_API_KEY", GEMINI_KEY)
    monkeypatch.setenv("OPENROUTER_API_KEY", OPENROUTER_KEY)
    monkeypatch.setenv("OPENROUTER_FREE_ONLY", "true")
    monkeypatch.setenv("DATABASE_PATH", str(tmp_path / "app.db"))
    monkeypatch.setattr(provider_comparison, "RESULTS_DIR", tmp_path / "results")
    monkeypatch.setattr(provider_comparison, "LATEST_PATH", tmp_path / "results" / "latest.json")

    def no_network(*args, **kwargs):
        raise AssertionError("The comparison touched the network.")

    monkeypatch.setattr(httpx.Client, "send", no_network)
    return tmp_path


class FakeGemini:
    instances: list["FakeGemini"] = []

    def __init__(self, settings, client=None, retry_delay=1.0, *, model=None, **kwargs):
        self.settings = settings
        self.model = model
        self.queries = 0
        FakeGemini.instances.append(self)

    def embed_document(self, text, title=None):
        return _vector(text)

    def embed_query(self, question):
        self.queries += 1
        return _vector(question)

    def generate(self, prompt, json_mode=False, schema=None, operation="generate_answer"):
        observability.record({"operation": operation, "provider": "gemini", "status": "ok", "input_tokens": 50, "output_tokens": 5})
        return Generation(json.dumps({"abstain": True, "answer": "", "citations": []}), 50, 5, None, "gemini-3.5-flash-lite")


class FailingOpenRouter:
    def __init__(self, settings, *, api_key, model=None, **kwargs):
        assert api_key == OPENROUTER_KEY

    def generate(self, prompt, json_mode=False, schema=None, operation="generate_answer"):
        raise GatewayError("The cloud AI quota or rate limit was reached (status 429).")


def _args(tmp_path, *extra):
    return ["--database", str(tmp_path / "eval.db"), "--interval", "0", "--embed-interval", "0", *extra]


def test_dry_run_sends_nothing_and_writes_no_result(comparison_env, capsys):
    assert provider_comparison.main(_args(comparison_env)) == 0
    out = capsys.readouterr().out
    assert "Dry run" in out and "core-direct-governing-law" in out
    assert GEMINI_KEY not in out and OPENROUTER_KEY not in out
    assert not (comparison_env / "results").exists()


def test_paid_model_blocks_a_live_run_before_any_call(comparison_env, capsys, monkeypatch):
    monkeypatch.setattr(provider_comparison, "OpenRouterGateway", None)
    code = provider_comparison.main(_args(comparison_env, "--live", "--openrouter-model", "openai/gpt-4o"))
    assert code == 2
    assert "Nothing was called" in capsys.readouterr().out
    assert not (comparison_env / "results").exists()


def test_live_run_shares_retrieval_records_each_provider_and_never_switches(comparison_env, monkeypatch):
    FakeGemini.instances.clear()
    monkeypatch.setattr(provider_comparison, "LLMGateway", FakeGemini)
    monkeypatch.setattr(provider_comparison, "OpenRouterGateway", FailingOpenRouter)
    assert provider_comparison.main(_args(comparison_env, "--live")) == 0
    report_text = (comparison_env / "results" / "latest.json").read_text()
    assert GEMINI_KEY not in report_text and OPENROUTER_KEY not in report_text
    report = json.loads(report_text)
    rows = report["cases"]
    assert len(rows) == 10 and {row["provider"] for row in rows} == {"gemini", "openrouter"}

    embedder = next(fake for fake in FakeGemini.instances if fake.model is None)
    assert embedder.queries == len({row["question"] for row in rows}) == 4

    by_case: dict[str, dict] = {}
    for row in rows:
        by_case.setdefault(row["id"], {})[row["provider"]] = row
    for case_id, pair in by_case.items():
        if pair["gemini"]["mode"] == "cloud_ai":
            assert pair["gemini"]["retrieved_chunk_ids"], case_id
    openrouter = [row for row in rows if row["provider"] == "openrouter"]
    guarded = [row for row in openrouter if row["mode"] == "guardrail"]
    failed = [row for row in openrouter if row["mode"] != "guardrail"]
    assert all(row["mode"] == "extractive_fallback" and "429" in row["fallback_reason"] for row in failed)
    assert all(row["returned_model"] is None for row in failed)
    assert not any(row["passed"] or row["answer_correct"] or row["citation_correct"] for row in failed)
    assert report["arms"]["openrouter"]["modes"].get("cloud_ai", 0) == 0
    assert report["arms"]["openrouter"]["passed"]["passed"] == 0
    assert len(guarded) + len(failed) == 5

    gemini = [row for row in rows if row["provider"] == "gemini" and row["mode"] == "cloud_ai"]
    assert gemini and all(row["returned_model"] == "gemini-3.5-flash-lite" and row["input_tokens"] == 50 for row in gemini)
    assert report["arms"]["gemini"]["abstention_correct"]["total"] == 1
