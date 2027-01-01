"""Opt-in comparison of generation providers on identical questions and identical retrieval.

Nothing is sent anywhere unless a person types `--live`. Without it the script prints the plan
and checks the local evaluation embedding cache (which loads the synthetic contracts into it),
and writes no result file.

Each case is retrieved once. Both providers answer from the same ranked chunks, through the same
product pipeline and the same checks, and are graded by the original live evaluation grader.
A provider failure is recorded as the labeled extractive fallback the product would show. There
is no switch to another provider.

Usage:
    python -m evaluation.provider_comparison                          # dry run, no network
    python -m evaluation.provider_comparison --live                   # Gemini and OpenRouter, semantic retrieval
    python -m evaluation.provider_comparison --live --retrieval lexical --providers openrouter
    python -m evaluation.provider_comparison --dataset evaluation/phase5_dataset.json --split dev --subset full

Other datasets use the same grader and checks. A dataset with a frozen held-out split needs
`--split dev`, or `--confirm-heldout` for the one release measurement.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import statistics
import sys
import time
import uuid
from dataclasses import replace
from pathlib import Path

from config import ROOT, load_settings
from database.sqlite_repository import SqliteRepository
from evaluation.live_evaluation import DATASET_PATH, RESULTS_DIR, ThrottledGateway, grade_question, load_library
from services import observability
from services.ai_session import AIRoute
from services.embeddings import index_status
from services.failures import failure_class
from services.llm_gateway import LLMGateway
from services.openrouter_gateway import OpenRouterGateway, model_problem
from services.retrieval import answer_question
from services.textutil import utcnow

LATEST_PATH = RESULTS_DIR / "provider_comparison_latest.json"
DEFAULT_GEMINI_MODEL = "gemini-3.5-flash-lite"
DEFAULT_EMBEDDING_MODEL = "gemini-embedding-2"


class SharedQueryEmbedder:
    """Embeds each question once, so every provider ranks against the same query vector."""

    def __init__(self, inner) -> None:
        self.inner = inner
        self.queries: dict[str, list[float]] = {}

    def embed_document(self, text, title=None):
        return self.inner.embed_document(text, title=title)

    def embed_query(self, question):
        if question not in self.queries:
            self.queries[question] = self.inner.embed_query(question)
        return self.queries[question]


def select_cases(dataset: dict, ids: list[str] | None, split: str = "all", subset: str = "core") -> list[dict]:
    if ids:
        by_id = {case["id"]: case for case in dataset["cases"]}
        missing = [case_id for case_id in ids if case_id not in by_id]
        if missing:
            raise SystemExit(f"Unknown case ids: {', '.join(missing)}")
        return [by_id[case_id] for case_id in ids]
    in_split = {
        key for key, spec in dataset["documents"].items()
        if split == "all" or (spec.get("split") or "original") == split
    }
    return [case for case in dataset["cases"] if case["document"] in in_split and (subset == "full" or case.get("core"))]


def run_case(case: dict, document: dict, settings, route: AIRoute, repo) -> dict:
    generator = route.generator
    waited_before = getattr(generator, "waited", 0.0)
    started = time.perf_counter()
    with observability.collect() as events:
        result = answer_question(
            question=case["question"], chunks=document["chunks"], settings=settings,
            repo=repo, document_id=document["id"], route=route,
        )
    latency = int((time.perf_counter() - started - (getattr(generator, "waited", 0.0) - waited_before)) * 1000)
    generations = [event for event in events if event.get("operation") == "generate_answer"]
    reported = [event.get("provider_cost_usd") for event in generations]
    estimated = [event.get("estimated_cost_usd") for event in generations]
    grade = grade_question(case, result, document["chunks"])
    # A fallback answer is the product's, not the provider's, so it earns the provider nothing.
    own = result["mode_label"] != "extractive_fallback"
    return {
        "provider": route.provider,
        "requested_model": route.requested_model,
        "returned_model": result.get("generation_model"),
        "mode": result["mode_label"],
        "fallback_reason": result.get("fallback_reason"),
        "failure_kind": (result.get("failure") or {}).get("kind"),
        "failure_class": (result.get("failure") or {}).get("class"),
        "retrieval": result.get("retrieval"),
        "retrieved_chunk_ids": [item["chunk_id"] for item in result.get("retrieved_chunks") or []],
        "abstained": result["abstained"],
        "answer": result["answer"][:600],
        "citations": [{"chunk_id": c["chunk_id"], "excerpt": c["excerpt"][:300], "added_by": c.get("added_by")} for c in result["citations"]],
        "answer_correct": own and grade.get("answer_correct"),
        "citation_correct": own and grade.get("citation_correct"),
        "abstain_ok": own and grade.get("abstain_ok"),
        "passed": own and grade["passed"],
        "product_passed": grade["passed"],
        "latency_ms": latency,
        "input_tokens": sum(event.get("input_tokens") or 0 for event in generations) or None,
        "output_tokens": sum(event.get("output_tokens") or 0 for event in generations) or None,
        "reported_cost_usd": None if not reported or any(value is None for value in reported) else sum(reported),
        "estimated_cost_usd": None if not estimated or any(value is None for value in estimated) else sum(estimated),
        "attempts": sum(event.get("attempts") or 1 for event in generations),
    }


def summarize(rows: list[dict]) -> dict:
    answerable = [row for row in rows if row["expect"] == "answer"]
    abstain = [row for row in rows if row["expect"] == "abstain"]
    latencies = [row["latency_ms"] for row in rows if row["mode"] == "cloud_ai"]
    costs = [row["reported_cost_usd"] for row in rows]

    def count(items, key):
        return {"passed": sum(bool(item[key]) for item in items), "total": len(items)}

    return {
        "cases": len(rows),
        "passed": count(rows, "passed"),
        "product_passed_with_fallbacks": count(rows, "product_passed"),
        "answer_correct": count(answerable, "answer_correct"),
        "citation_correct": count(answerable, "citation_correct"),
        "abstention_correct": count(abstain, "abstain_ok"),
        "modes": {mode: sum(row["mode"] == mode for row in rows) for mode in sorted({row["mode"] for row in rows})},
        "returned_models": sorted({row["returned_model"] for row in rows if row["returned_model"] and row["mode"] == "cloud_ai"}),
        "median_latency_ms": int(statistics.median(latencies)) if latencies else None,
        "input_tokens": sum(row["input_tokens"] or 0 for row in rows),
        "output_tokens": sum(row["output_tokens"] or 0 for row in rows),
        "reported_cost_usd": None if any(value is None for value in costs) else sum(costs),
        **failure_split(rows),
    }


def row_failure_class(row: dict) -> str | None:
    if row.get("failure_class"):
        return row["failure_class"]
    return failure_class(row.get("fallback_reason")) if row.get("mode") == "extractive_fallback" else None


def failure_split(rows: list[dict]) -> dict:
    """Connection failures say nothing about model quality, so they are left out of the quality measurement."""
    classes = [row_failure_class(row) for row in rows]
    measured = [row for row, kind in zip(rows, classes) if kind != "connection"]
    quality_failures = sum(1 for row, kind in zip(rows, classes) if kind == "quality" or (kind is None and not row["passed"]))
    if not measured:
        status = "not_measured_connection"
    elif len(measured) < len(rows):
        status = "partially_measured"
    else:
        status = "measured"
    return {
        "connection_failures": classes.count("connection"),
        "policy_blocks": classes.count("policy"),
        "quality_failures": quality_failures,
        "quality_measured_cases": len(measured),
        "quality_passed": {"passed": sum(bool(row["passed"]) for row in measured), "total": len(measured)},
        "quality_status": status,
    }


def _arms(args, settings, http_settings) -> dict[str, AIRoute]:
    arms = {}
    if "gemini" in args.providers:
        inner = LLMGateway(http_settings, retry_delay=2.0, model=args.gemini_model)
        arms["gemini"] = AIRoute(
            enabled=True, provider="gemini", key_source="admin", requested_model=args.gemini_model,
            retrieval=args.retrieval, generator=ThrottledGateway(inner, args.interval, 0.0),
        )
    if "openrouter" in args.providers:
        inner = OpenRouterGateway(http_settings, api_key=settings.openrouter_api_key, model=args.openrouter_model, retry_delay=2.0)
        arms["openrouter"] = AIRoute(
            enabled=True, provider="openrouter", key_source="admin", requested_model=args.openrouter_model,
            retrieval=args.retrieval, generator=ThrottledGateway(inner, args.interval, 0.0),
        )
    return arms


def preflight(args, settings) -> list[str]:
    problems = []
    if settings.mode != "local":
        problems.append("The comparison runs only in local mode.")
    if "openrouter" in args.providers:
        if not settings.openrouter_api_key:
            problems.append("OPENROUTER_API_KEY is not set.")
        if not settings.openrouter_free_only:
            problems.append("OPENROUTER_FREE_ONLY must stay on for this comparison.")
        problem = model_problem(args.openrouter_model, True)
        if problem:
            problems.append(problem)
    if ("gemini" in args.providers or args.retrieval == "semantic") and not settings.gemini_api_key:
        problems.append("GEMINI_API_KEY is not set, and Gemini generation or semantic retrieval was requested.")
    return problems


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--live", action="store_true", help="Call the providers. Without this flag nothing is sent.")
    parser.add_argument("--providers", default="gemini,openrouter", type=lambda text: [p.strip() for p in text.split(",") if p.strip()])
    parser.add_argument("--retrieval", choices=["semantic", "lexical"], default="semantic")
    parser.add_argument("--cases", type=lambda text: [c.strip() for c in text.split(",") if c.strip()], default=None)
    parser.add_argument("--gemini-model", default=None)
    parser.add_argument("--openrouter-model", default=None)
    parser.add_argument("--interval", type=float, default=4.5, help="Seconds between generation calls per provider.")
    parser.add_argument("--embed-interval", type=float, default=0.7, help="Seconds between embedding calls.")
    parser.add_argument("--database", default=str(ROOT / "data" / "live_eval.db"), help="Embedding cache shared with the live evaluation.")
    parser.add_argument("--dataset", default=str(DATASET_PATH), help="Dataset JSON. The default is the original live dataset.")
    parser.add_argument("--split", choices=["dev", "heldout", "all"], default="all")
    parser.add_argument("--subset", choices=["core", "full"], default="core", help="core = cases marked core; full = every case in the split.")
    parser.add_argument("--confirm-heldout", action="store_true", help="Required to include a frozen held-out split.")
    args = parser.parse_args(argv)
    unknown = [p for p in args.providers if p not in ("gemini", "openrouter")]
    if unknown or not args.providers:
        parser.error("--providers accepts gemini, openrouter, or both.")

    settings = load_settings()
    args.gemini_model = args.gemini_model or settings.gemini_model or DEFAULT_GEMINI_MODEL
    args.openrouter_model = args.openrouter_model or settings.openrouter_model or "openrouter/free"
    run_settings = replace(
        settings,
        ai_enabled=True,
        gemini_model=args.gemini_model,
        gemini_embedding_model=settings.gemini_embedding_model or DEFAULT_EMBEDDING_MODEL,
        embedding_dimensions=settings.embedding_dimensions or 768,
    )
    dataset_path = Path(args.dataset)
    dataset_bytes = dataset_path.read_bytes()
    dataset = json.loads(dataset_bytes)
    has_heldout = any(spec.get("split") == "heldout" for spec in dataset["documents"].values())
    if has_heldout and args.split != "dev" and not args.confirm_heldout:
        print("This dataset has a frozen held-out split. Use --split dev, or add --confirm-heldout for the release measurement.")
        return 2
    cases = select_cases(dataset, args.cases, args.split, args.subset)
    if not cases:
        print("No cases match this dataset, split, and subset.")
        return 2
    database = Path(args.database)
    original = dataset_path.resolve() == DATASET_PATH.resolve()
    print(f"Dataset: {dataset_path.name} (sha256 {hashlib.sha256(dataset_bytes).hexdigest()[:12]}), split {args.split}, subset {args.subset}")

    print(f"Cases ({len(cases)}): {', '.join(case['id'] for case in cases)}")
    print(f"Providers: {', '.join(args.providers)}; retrieval: {args.retrieval} (shared by every provider)")
    print(f"Models: gemini={args.gemini_model} openrouter={args.openrouter_model} embedding={run_settings.gemini_embedding_model}/{run_settings.embedding_dimensions}")
    print(f"Keys configured: gemini={bool(settings.gemini_api_key)} openrouter={bool(settings.openrouter_api_key)}")
    problems = preflight(args, settings)
    for problem in problems:
        print(f"Blocked: {problem}")

    if not args.live:
        if database.exists():
            repo = SqliteRepository(database)
            repo.init()
            library = load_library(repo, run_settings, dataset)
            for key in sorted({case["document"] for case in cases}):
                doc = library[key]
                status = index_status(repo, replace(run_settings, gemini_api_key="x"), doc["id"], doc["chunks"])
                print(f"Embedding cache {key}: {status['indexed_chunks']}/{status['chunks']} chunks cached")
        else:
            print(f"No embedding cache at {database}; a semantic run would embed every chunk first.")
        calls = len(cases) * len(args.providers)
        embeds = len({case["question"] for case in cases}) if args.retrieval == "semantic" else 0
        print(f"A live run would make up to {calls} generation calls and {embeds} query embedding calls, plus retries.")
        print("Dry run: nothing was sent and no result file was written.")
        return 0
    if problems:
        print("Nothing was called.")
        return 2

    repo = SqliteRepository(database)
    repo.init()
    library = load_library(repo, run_settings, dataset)
    arms = _arms(args, settings, run_settings)
    if args.retrieval == "semantic":
        embedder = SharedQueryEmbedder(ThrottledGateway(LLMGateway(run_settings, retry_delay=2.0), 0.0, args.embed_interval))
        for route in arms.values():
            route.embedder = embedder
            route.embedding_model = run_settings.gemini_embedding_model

    started_at = utcnow()
    rows = []
    for case in cases:
        document = library[case["document"]]
        for name, route in arms.items():
            row = {"id": case["id"], "expect": case["expect"], "question": case["question"], **run_case(case, document, run_settings, route, repo)}
            rows.append(row)
            print(f"  {case['id']} [{name}]: {row['mode']} passed={row['passed']} model={row['returned_model']} latency={row['latency_ms']}ms"
                  + (f" fallback: {row['fallback_reason']}" if row["fallback_reason"] else ""))

    report = {
        "run_id": str(uuid.uuid4()),
        "started_at": started_at,
        "finished_at": utcnow(),
        "dataset": dataset_path.name,
        "dataset_sha256": hashlib.sha256(dataset_bytes).hexdigest(),
        "split": args.split,
        "subset": args.subset,
        "retrieval": args.retrieval,
        "embedding": {"model": run_settings.gemini_embedding_model, "dimensions": run_settings.embedding_dimensions},
        "top_k": run_settings.top_k,
        "requested_models": {name: route.requested_model for name, route in arms.items()},
        "arms": {name: summarize([row for row in rows if row["provider"] == name]) for name in arms},
        "cases": rows,
        "notes": [
            "Each question was retrieved with the same settings and the same query vector for every provider.",
            "Grades come from the original live evaluation grader. Expectations were not changed.",
            "A provider is credited only for its own answers. An extractive fallback after a provider failure scores zero for that provider; product_passed_with_fallbacks shows what the user would have seen.",
            "Reported cost is what the provider returned. OpenRouter reports cost; Gemini does not, so its cost is an estimate from .env prices or unknown.",
            "Five cases are a smoke comparison, not a statistically meaningful ranking of providers.",
        ],
    }
    text = json.dumps(report, indent=2)
    for secret in (settings.gemini_api_key, settings.openrouter_api_key):
        if secret and secret in text:
            raise RuntimeError("Refusing to save a report that contains an API key.")
    RESULTS_DIR.mkdir(exist_ok=True)
    stamp = report["finished_at"].replace(":", "").replace("+0000", "Z")
    prefix = "provider_comparison" if original else f"provider_comparison_{dataset_path.stem}_{args.split}"
    (RESULTS_DIR / f"{prefix}_{stamp}.json").write_text(text, encoding="utf-8")
    latest = LATEST_PATH if original else RESULTS_DIR / f"{prefix}_latest.json"
    latest.write_text(text, encoding="utf-8")
    for name, summary in report["arms"].items():
        print(f"\n[{name}] {json.dumps(summary)}")
    print(f"Saved {latest}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
