"""Phase 6 regressions: benchmarking from saved results, runner safeguards, the redesigned UI shell,
analytics latency, and offline retrieval quality. No test here makes a network call."""

import json
import re
from pathlib import Path

import httpx
import pytest

ROOT = Path(__file__).resolve().parents[1]
APP_JS = (ROOT / "static" / "js" / "app.js").read_text(encoding="utf-8")
TEMPLATE = (ROOT / "templates" / "index.html").read_text(encoding="utf-8")


@pytest.fixture
def no_network(monkeypatch):
    def refuse(*_args, **_kwargs):
        raise AssertionError("This code path must not make a network request.")

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", refuse)
    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", refuse)


# Benchmarking from saved results


def test_benchmarks_label_every_row_and_never_score_a_blocked_provider(client, no_network):
    payload = client.get("/api/evaluation/benchmarks").json()
    rows = payload["rows"]
    assert rows, "saved results should produce benchmark rows"
    assert payload["human_reviewed"] == []
    for row in rows:
        assert row["type"] in payload["types"]
        assert row["dataset_label"] and row["type_label"]
    blocked = [row for row in rows if row["provider"] == "openrouter" and row["quality_status"] == "not_measured_connection"]
    for row in blocked:
        assert row["quality_label"] == "Not measured — network restricted"
        assert all(row[key] is None for key in ("answer_correctness", "citation_correctness", "faithfulness", "abstention"))
        assert any("not 0% accuracy" in note for note in row["notes"])


def test_benchmark_rows_keep_datasets_apart(client):
    rows = client.get("/api/evaluation/benchmarks").json()["rows"]
    for row in rows:
        if row["dataset"] == "phase5_dataset.json":
            assert row["split"] in ("dev", "heldout")
        assert row["dataset_size"] is None or row["dataset_size"] > 0


def test_preview_is_a_plan_only(client, no_network):
    plan = client.get("/api/evaluation/benchmark-preview", params={
        "dataset": "phase5_dataset.json", "split": "dev", "subset": "full", "providers": "gemini,openrouter", "retrieval": "semantic",
    }).json()
    assert plan["approval_required"] is True
    assert plan["cases"] == 13
    assert plan["requests"]["generation"] == 26
    assert plan["cost"]["estimated_usd"] is None and "Unknown" in plan["cost"]["note"]
    assert "--live" not in plan["dry_run_command"] and "--live" in plan["live_command"]
    assert "--confirm-heldout" not in plan["live_command"]
    assert any("command line only" in item for item in plan["limitations"])


def test_preview_warns_before_touching_the_heldout_split(client, no_network):
    plan = client.get("/api/evaluation/benchmark-preview", params={
        "dataset": "phase5_dataset.json", "split": "heldout", "subset": "full", "providers": "gemini",
    }).json()
    assert plan["limitations"][0].startswith("This includes a frozen held-out split")
    assert "--confirm-heldout" in plan["live_command"]


@pytest.mark.parametrize("params", [
    {"dataset": "../../etc/passwd"},
    {"split": "everything"},
    {"retrieval": "vector-db"},
    {"providers": "ollama"},
])
def test_preview_rejects_unknown_inputs(client, params):
    assert client.get("/api/evaluation/benchmark-preview", params=params).status_code == 422


def test_runner_refuses_heldout_without_confirmation(no_network, capsys):
    from evaluation.provider_comparison import main

    code = main(["--dataset", str(ROOT / "evaluation" / "phase5_dataset.json"), "--split", "heldout"])
    assert code == 2
    assert "held-out" in capsys.readouterr().out


def test_runner_selects_cases_by_split_and_subset():
    from evaluation.provider_comparison import select_cases

    dataset = json.loads((ROOT / "evaluation" / "phase5_dataset.json").read_text(encoding="utf-8"))
    dev = select_cases(dataset, None, "dev", "full")
    assert dev and all(dataset["documents"][case["document"]]["split"] == "dev" for case in dev)
    core = select_cases(dataset, None, "dev", "core")
    assert len(core) <= len(dev) and all(case.get("core") for case in core)


def test_replay_save_writes_a_summary(tmp_path, monkeypatch, no_network):
    from evaluation import replay_recorded

    monkeypatch.setattr(replay_recorded, "RESULTS_DIR", tmp_path)
    assert replay_recorded.main(["--save"]) == 0
    saved = json.loads((tmp_path / "replay_latest.json").read_text(encoding="utf-8"))
    assert saved["cases"] == len(saved["rows"]) and saved["replay_passed"] <= saved["cases"]


# Analytics


def test_latency_distribution_uses_nearest_rank(tmp_path):
    from database.sqlite_repository import SqliteRepository

    repo = SqliteRepository(tmp_path / "metrics.db")
    repo.init()
    events = [
        {"operation": "generate_answer", "provider": "gemini", "model": "m", "status": "ok", "latency_ms": ms}
        for ms in (100, 200, 300, 400, 500, 600, 700, 800, 900, 1000)
    ] + [{"operation": "embed_query", "provider": "gemini", "model": "e", "status": "ok", "latency_ms": 450}]
    repo.add_ai_events(events, source="chat", request_id="r1", document_id=None)
    rows = {(row["provider"], row["kind"]): row for row in repo.ai_metrics()["latency_distribution"]}
    generation = rows[("gemini", "generation")]
    assert (generation["calls"], generation["min_ms"], generation["p50_ms"], generation["p90_ms"], generation["max_ms"]) == (10, 100, 500, 900, 1000)
    assert rows[("gemini", "embedding")]["p50_ms"] == 450


# UI shell and browser safety


def test_navigation_groups_and_screens_exist(client):
    html = client.get("/").text
    assert "Workspace" in html
    for screen in ("overview", "copilot", "library", "contract", "risk", "studio", "responsible"):
        assert f'data-screen="{screen}"' in html
        assert f'id="{screen}"' in html
    assert 'id="confirm-dialog"' in html
    nav = [label for label in ("Overview", "Legal Copilot", "Document Library", "Contract Intelligence", "Risk Intelligence", "AI Settings", "Responsible AI")]
    positions = [html.index(f">{label}</button>") for label in nav]
    assert positions == sorted(positions)


def test_v11_ui_removals(client):
    html = client.get("/").text
    for removed in (
        'data-screen="analytics"', 'data-screen="benchmarks"', "AI Analytics", "Model Benchmarking",
        "portfolio-banner", 'class="disclaimer"', "sidebar-note", "Suggested questions", 'id="suggestions"',
        'id="readiness"', 'id="report-links"', "Evaluation reports", "Reset demo", "Hosted demo", "AI Model Studio",
    ):
        assert removed not in html, removed
    assert "Clear Workspace" not in html and "access-code" not in html and "overview-mode" not in html
    assert "Talk to Agent" in html and "Talk to Document" in html and "composer-provider" in html
    assert "not a substitute for advice" in html  # concise disclosure kept in Responsible AI


def test_hosted_config_hides_studio_and_uploads(hosted_client):
    test_client, _db = hosted_client
    config = test_client.get("/api/config").json()
    assert config["mode"] == "hosted"
    assert config["studio_enabled"] is True and config["uploads_enabled"] is False and config["ai_enabled"] is False
    assert config["session_documents"] is True and config["hosted_byok"] is True and config["hosted_admin_ai"] is False


def test_pages_use_no_inline_script_or_style():
    assert not re.search(r"<script(?![^>]*\bsrc=)", TEMPLATE)
    assert " style=" not in TEMPLATE and "<style" not in TEMPLATE
    assert not re.search(r"\bon[a-z]+=\"", TEMPLATE)


def test_frontend_never_renders_html_strings_or_stores_keys():
    for sink in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval(", "new Function"):
        assert sink not in APP_JS
    writes = re.findall(r"(localStorage|sessionStorage)\.setItem\(([^,]+),", APP_JS)
    assert {key.strip() for _store, key in writes} <= {"ONBOARDING_KEY", '"jurisavya.session.v1"'}
    assert "document.cookie" not in APP_JS
    assert not re.search(r"[?&](key|api_key|token)=", APP_JS)
    assert "indexedDB.open" in APP_JS
    saved = APP_JS[APP_JS.index("function persistableWorkspace"):APP_JS.index("async function persistWorkspace")]
    assert "X-AI-Key" not in saved and "apiKey" not in saved and "key:" not in saved


def test_no_tls_verification_is_disabled_anywhere():
    offenders = []
    for path in [*ROOT.glob("services/**/*.py"), *ROOT.glob("routes/**/*.py"), *ROOT.glob("evaluation/**/*.py"), ROOT / "app.py"]:
        text = path.read_text(encoding="utf-8")
        if re.search(r"verify\s*=\s*False|CERT_NONE|check_hostname\s*=\s*False", text):
            offenders.append(path.name)
    assert offenders == []


# Offline retrieval quality


def _chunks(text: str) -> list[dict]:
    return [{"id": "doc_c0", "document_id": "doc", "text": text, "section_label": None, "page": None, "paragraph": None}]


LEASE = (
    "Equipment Lease\n"
    "2. Rent\n"
    "The Lessee pays rent of $900 per month on the first business day of each month.\n"
    "5. Renewal\n"
    "The lease renews for further one-year terms unless a party objects in writing at least sixty (60) days before expiry.\n"
    "6. Applicable law\n"
    "This lease is subject to the laws of Quebec.\n"
)


@pytest.fixture
def lease_chunks(monkeypatch):
    from services import retrieval

    monkeypatch.setattr(retrieval, "build_citation", lambda chunk, sentence: {"chunk_id": chunk["id"], "excerpt": sentence})
    monkeypatch.setattr(retrieval, "validate_citations", lambda citations, chunks: citations)
    return _chunks(LEASE)


def test_paraphrase_is_answered_through_contract_synonyms(lease_chunks):
    from services.retrieval import lexical_answer

    result = lexical_answer("How much warning stops the lease from rolling over?", lease_chunks, 5)
    assert not result["abstained"]
    assert "sixty (60) days" in result["answer"]


def test_headings_are_never_quoted(lease_chunks):
    from services.retrieval import lexical_answer

    result = lexical_answer("What rent does the Lessee pay?", lease_chunks, 5)
    excerpts = [citation["excerpt"] for citation in result["citations"]]
    assert "2. Rent" not in excerpts and "Rent" not in excerpts
    assert any("$900" in excerpt for excerpt in excerpts)


def test_weaker_sentences_are_not_appended(lease_chunks):
    from services.retrieval import lexical_answer

    result = lexical_answer("Which laws apply to this lease?", lease_chunks, 5)
    assert [citation["excerpt"] for citation in result["citations"]] == ["This lease is subject to the laws of Quebec."]


def test_specific_unknown_terms_still_abstain(lease_chunks):
    from services.retrieval import lexical_answer

    for question in ("Which arbitrator hears disputes?", "What is the security deposit?", "Where are the servers located?"):
        assert lexical_answer(question, lease_chunks, 5)["abstained"], question


def test_synonyms_alone_do_not_make_a_match():
    from services.retrieval import _overlap

    assert _overlap(["cost"], "The Lessee pays rent monthly.") == 0.0
    assert _overlap(["cost", "lessee"], "The Lessee pays rent monthly.") == pytest.approx(0.9)


@pytest.mark.parametrize("line, heading", [
    ("Part C: Campaign materials", True),
    ("3. Title and care", True),
    ("Section 4: Fees", True),
    ("Rent", True),
    ("Contract title: Employment Agreement", False),
    ("Fees: $5,000 per month", False),
    ("The Customer pays within 30 days.", False),
])
def test_heading_detection_keeps_field_lines_quotable(line, heading):
    from services.textutil import looks_like_heading

    assert looks_like_heading(line) is heading
