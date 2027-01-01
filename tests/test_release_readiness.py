"""Release and Vercel readiness: the deploy manifest, the dependency split, and hosted-mode lockdown.
No test here makes a network call or needs a key."""

import ast
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]

# Files the hosted app reads at runtime. None of them may be excluded from the Vercel bundle.
RUNTIME_PATHS = [
    "app.py",
    "config.py",
    "database/schema.sql",
    "database/sample_repository.py",
    "templates/index.html",
    "static/css/app.css",
    "static/js/app.js",
    "prompts/qa.py",
    "prompts/contract_review.py",
    "prompts/knowledge.py",
    "sample_documents/mutual-nda.pdf",
    "sample_documents/vendor-services-agreement.docx",
    "sample_documents/employment-agreement.txt",
    "evaluation/benchmarks.py",
    "evaluation/dashboard.py",
    "evaluation/evaluation_runner.py",
    "evaluation/golden_dataset.json",
    "evaluation/live_dataset.json",
    "evaluation/phase5_dataset.json",
    "evaluation/results/release_checks_latest.json",
    "evaluation/results/provider_comparison_latest.json",
    "evaluation/results/live_latest.json",
    "evaluation/results/replay_latest.json",
]
RUNTIME_PACKAGES = {
    "fastapi", "uvicorn", "jinja2", "python-multipart", "pypdf", "python-docx", "httpx", "numpy", "python-dotenv", "pydantic",
}


def _excluded_patterns() -> list[str]:
    manifest = json.loads((ROOT / "vercel.json").read_text(encoding="utf-8"))
    spec = manifest["functions"]["app.py"]["excludeFiles"]
    assert spec.startswith("{") and spec.endswith("}")
    return spec[1:-1].split(",")


def _excluded(path: str, patterns: list[str]) -> bool:
    for pattern in patterns:
        if pattern.endswith("/**") and path.startswith(pattern[:-2]):
            return True
        if path == pattern:
            return True
    return False


def test_vercel_manifest_targets_the_fastapi_entrypoint():
    manifest = json.loads((ROOT / "vercel.json").read_text(encoding="utf-8"))
    assert set(manifest) <= {"$schema", "functions"}, "no builds, routes, or rewrites: native FastAPI detection"
    assert list(manifest["functions"]) == ["app.py"]


def test_bundle_excludes_never_remove_runtime_files():
    patterns = _excluded_patterns()
    for path in RUNTIME_PATHS:
        assert (ROOT / path).exists(), path
        assert not _excluded(path, patterns), path
    for path in ("tests/test_api.py", "docs/screenshots/overview-desktop.png", "scripts/browser_acceptance.py", "evaluation/heldout_v2/FROZEN.sha256"):
        assert _excluded(path, patterns), path


def test_entrypoint_exposes_a_top_level_app():
    tree = ast.parse((ROOT / "app.py").read_text(encoding="utf-8"))
    assigned = [node.targets[0].id for node in tree.body if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name)]
    assert "app" in assigned


def test_python_version_and_dependency_split():
    assert (ROOT / ".python-version").read_text(encoding="utf-8").strip() == "3.14"
    runtime = [line.strip() for line in (ROOT / "requirements.txt").read_text(encoding="utf-8").splitlines() if line.strip() and not line.startswith("#")]
    names = {line.split("==")[0].lower() for line in runtime}
    assert names == RUNTIME_PACKAGES
    assert all("==" in line for line in runtime), "runtime dependencies are pinned"
    dev = (ROOT / "requirements-dev.txt").read_text(encoding="utf-8")
    assert "-r requirements.txt" in dev and "pytest" in dev
    assert "pytest" not in names


def test_paths_come_from_the_project_root(local_settings):
    assert local_settings.root == ROOT
    assert local_settings.sample_dir.is_relative_to(ROOT)


# Hosted lockdown

OVERRIDE_HEADERS = {
    "X-AI-Provider": "openrouter",
    "X-AI-Key": "header-key-that-must-be-ignored",
    "X-AI-Model": "openrouter/free",
    "X-AI-Consent": "granted",
    "X-AI-Retrieval": "semantic",
}


@pytest.fixture
def hosted_openrouter(tmp_path, monkeypatch):
    monkeypatch.setenv("VERCEL", "1")
    monkeypatch.setenv("APP_MODE", "local")
    monkeypatch.setenv("AI_ENABLED", "true")
    monkeypatch.setenv("AI_PROVIDER", "openrouter")
    monkeypatch.setenv("OPENROUTER_API_KEY", "env-key-that-must-be-ignored")
    monkeypatch.setenv("DATABASE_PATH", str(tmp_path / "must-not-exist.db"))
    from fastapi.testclient import TestClient

    from app import create_app
    from config import load_settings

    settings = load_settings()
    with TestClient(create_app(settings)) as client:
        yield client, settings, tmp_path / "must-not-exist.db"


def test_hosted_ignores_environment_overrides(hosted_openrouter):
    client, settings, db = hosted_openrouter
    assert settings.mode == "hosted" and settings.ai_enabled is False
    config = client.get("/api/config").json()
    assert config["ai_enabled"] is False and config["studio_enabled"] is True and config["uploads_enabled"] is False
    assert config["session_documents"] is True and config["hosted_admin_ai"] is False
    assert config["metrics_scope"] == "session"
    assert "env-key" not in json.dumps(config)
    assert not db.exists()


def test_hosted_ignores_operator_keys_and_answers_extractively_without_a_user_key(hosted_openrouter):
    client, settings, db = hosted_openrouter
    assert settings.openrouter_api_key == "" and settings.gemini_api_key == ""
    payload = client.post("/api/chat", json={"document_id": "sample-mutual-nda", "question": "What is the governing law?"}).json()
    assert payload["mode_label"] == "extractive" and payload["citations"]
    assert payload["persisted"] is False
    refused = client.post("/api/chat", json={"document_id": "sample-mutual-nda", "question": "What is the governing law?"}, headers=OVERRIDE_HEADERS)
    assert refused.status_code == 400 and "lexical" in refused.json()["detail"]
    review = client.post("/api/documents/sample-vendor-services/analyze")
    assert review.status_code == 200 and review.json()["analysis"]["mode"] == "rule_based"
    assert review.json()["risks"]["findings"]
    assert not db.exists()


@pytest.mark.parametrize("method, path", [
    ("post", "/api/documents/sample-mutual-nda/index"),
    ("delete", "/api/documents/sample-mutual-nda"),
])
def test_hosted_refuses_disk_writes(hosted_openrouter, method, path):
    client, _settings, _db = hosted_openrouter
    response = getattr(client, method)(path, headers=OVERRIDE_HEADERS, **({"json": {}} if method == "post" else {}))
    assert response.status_code == 403


def test_hosted_studio_rejects_a_keyless_request_before_any_provider_call(hosted_openrouter):
    client, _settings, _db = hosted_openrouter
    response = client.post("/api/ai/test", headers={**OVERRIDE_HEADERS, "X-AI-Retrieval": "lexical", "X-AI-Key": ""})
    assert response.status_code == 400
    assert "env-key" not in response.text


def test_hosted_refuses_uploads(hosted_openrouter):
    client, _settings, db = hosted_openrouter
    response = client.post("/api/documents/upload", files={"file": ("demo.txt", b"SYNTHETIC test text only.", "text/plain")})
    assert response.status_code == 403
    assert not db.exists()


def test_hosted_serves_saved_evaluations_without_running_live(hosted_openrouter):
    client, _settings, _db = hosted_openrouter
    benchmarks = client.get("/api/evaluation/benchmarks").json()
    assert benchmarks["rows"]
    summary = client.get("/api/evaluation/summary")
    assert summary.status_code == 200
    golden = client.get("/api/evaluation").json()
    assert golden["cases_run"] == golden["cases_passed"] == 31


def test_hosted_page_discloses_temporary_documents(hosted_openrouter):
    client, _settings, _db = hosted_openrouter
    html = client.get("/").text
    assert 'id="portfolio-banner"' not in html
    assert "not stored on the server" in html and "not synced" in html and "API key" in html
