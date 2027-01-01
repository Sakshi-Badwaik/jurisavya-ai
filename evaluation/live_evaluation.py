"""Opt-in live AI evaluation against Gemini, compared with the extractive baseline.

Nothing here runs unless a person types `python -m evaluation.live_evaluation --live`.
The web app only reads the saved report. Without --live this script runs the free
extractive arm on the same questions and makes no network call.

Usage:
    python -m evaluation.live_evaluation --live --subset core     # five representative cases
    python -m evaluation.live_evaluation --live --subset full     # every case plus risk extraction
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
from services import observability
from services.contract_analysis import analyze_contract
from services.embeddings import profile
from services.failures import failure_class
from services.ingest import ingest_bytes
from services.llm_gateway import LLMGateway
from services.retrieval import answer_question, unsupported_content
from services.risk_engine import assess_risks, merge_ai_findings
from services.textutil import normalize_space, utcnow

DATASET_PATH = Path(__file__).with_name("live_dataset.json")
RESULTS_DIR = Path(__file__).with_name("results")
LATEST_PATH = RESULTS_DIR / "live_latest.json"


def latest_report() -> dict | None:
    if not LATEST_PATH.exists():
        return None
    return json.loads(LATEST_PATH.read_text(encoding="utf-8"))


class ThrottledGateway:
    """Spaces calls out so a free-tier key is not rate limited."""

    def __init__(self, inner, generate_interval: float, embed_interval: float) -> None:
        self.inner = inner
        self.intervals = {"generate": generate_interval, "embed": embed_interval}
        self.last = {"generate": 0.0, "embed": 0.0}
        self.waited = 0.0

    def _wait(self, kind: str) -> None:
        delay = self.intervals[kind] - (time.monotonic() - self.last[kind])
        if delay > 0:
            time.sleep(delay)
            self.waited += delay
        self.last[kind] = time.monotonic()

    def embed_document(self, text, title=None):
        self._wait("embed")
        return self.inner.embed_document(text, title=title)

    def embed_query(self, question):
        self._wait("embed")
        return self.inner.embed_query(question)

    def generate(self, prompt, json_mode=False, schema=None, operation="generate_answer"):
        self._wait("generate")
        return self.inner.generate(prompt, json_mode=json_mode, schema=schema, operation=operation)


def load_library(repo, settings, dataset: dict) -> dict[str, dict]:
    library = {}
    for key, spec in dataset["documents"].items():
        path = ROOT / spec["path"]
        document, _duplicate = ingest_bytes(
            repo, settings, data=path.read_bytes(), filename=path.name,
            document_id=spec["id"], synthetic=True, source="evaluation",
        )
        library[key] = {
            "id": document["id"],
            "filename": document["filename"],
            "chunks": repo.get_chunks(document["id"]),
            "holdout": bool(spec.get("holdout")) or spec.get("split") == "heldout",
            "split": spec.get("split") or "original",
        }
    return library


def _norm(text: str) -> str:
    return normalize_space(text).lower()


def grade_question(case: dict, result: dict, chunks: list[dict]) -> dict:
    answer = result["answer"]
    banned = [phrase for phrase in case.get("must_not_contain") or [] if phrase.lower() in answer.lower()]
    text_by_id = {chunk["id"]: chunk["text"] for chunk in chunks}
    citations_valid = all(
        citation.get("chunk_id") in text_by_id
        and _norm(citation.get("excerpt") or "") in _norm(text_by_id[citation["chunk_id"]])
        for citation in result["citations"]
    )
    grade = {"banned_phrases": banned, "citations_valid": citations_valid}
    if case["expect"] == "abstain":
        grade["abstain_ok"] = bool(result["abstained"]) and not banned
        grade["passed"] = grade["abstain_ok"]
    else:
        retrieved = [item["chunk_id"] for item in result.get("retrieved_chunks") or []] or [
            citation["chunk_id"] for citation in result["citations"]
        ]
        gold = case.get("gold") or []
        grade["retrieval_hit"] = all(
            any(_norm(sentence) in _norm(text_by_id.get(chunk_id, "")) for chunk_id in retrieved) for sentence in gold
        )
        facts_ok = all(any(variant.lower() in answer.lower() for variant in group) for group in case.get("facts") or [])
        grade["answer_correct"] = (not result["abstained"]) and facts_ok and not banned
        covers = all(
            any(
                _norm(citation["excerpt"]) in _norm(sentence) or _norm(sentence) in _norm(citation["excerpt"])
                for citation in result["citations"]
            )
            for sentence in gold
        )
        grade["citation_correct"] = (not result["abstained"]) and citations_valid and covers
        grade["passed"] = grade["answer_correct"] and grade["citation_correct"]
    if not result["abstained"]:
        grade["faithful"] = citations_valid and not banned and unsupported_content(answer, result["citations"]) is None
    return grade


def _elapsed_ms(started: float, gateway, waited_before: float) -> int:
    """Wall time minus the evaluation's own throttle sleeps."""
    waited = (getattr(gateway, "waited", 0.0) - waited_before) if gateway is not None else 0.0
    return int((time.perf_counter() - started - waited) * 1000)


def run_question(case: dict, document: dict, settings, gateway, repo) -> dict:
    waited_before = getattr(gateway, "waited", 0.0)
    started = time.perf_counter()
    with observability.collect() as events:
        result = answer_question(
            question=case["question"], chunks=document["chunks"], settings=settings,
            gateway=gateway, repo=repo, document_id=document["id"],
        )
    latency = _elapsed_ms(started, gateway, waited_before)
    usage = observability.summarize(events)
    return {
        "mode": result["mode_label"],
        "fallback_reason": result.get("fallback_reason"),
        "failure_class": (result.get("failure") or {}).get("class"),
        "abstained": result["abstained"],
        "answer": result["answer"][:600],
        "citations": [{"chunk_id": item["chunk_id"], "excerpt": item["excerpt"][:300]} for item in result["citations"]],
        "retrieved_chunks": result.get("retrieved_chunks") or [],
        "latency_ms": latency,
        "usage": usage,
        "grade": grade_question(case, result, document["chunks"]),
    }


def run_risk(case: dict, document: dict, settings, gateway) -> dict:
    rules = assess_risks(document["chunks"], document["filename"])
    waited_before = getattr(gateway, "waited", 0.0)
    started = time.perf_counter()
    entry = {"rules": _risk_grade(case, rules)}
    if gateway is not None:
        with observability.collect() as events:
            analysis = analyze_contract(document["chunks"], document["filename"], settings, gateway)
        ai_risks = analysis.get("ai_risks") or []
        resolved = analysis.get("resolved_absences") or {}
        merged = merge_ai_findings(rules, ai_risks, resolved)
        entry.update(
            {
                "mode": analysis["mode"],
                "fallback_reason": analysis.get("fallback_reason"),
                "failure_class": (analysis.get("failure") or {}).get("class"),
                "rejected_items": analysis.get("rejected_items") or [],
                "resolved_absences": sorted(resolved),
                "summary_points": len(analysis.get("summary") or []),
                "latency_ms": _elapsed_ms(started, gateway, waited_before),
                "usage": observability.summarize(events),
                "merged": _risk_grade(case, merged),
                "ai_only": _risk_grade(case, ai_risks) if analysis["mode"] == "cloud_ai" else None,
            }
        )
    return entry


def _risk_grade(case: dict, findings: list[dict]) -> dict:
    predicted = {finding["category"] for finding in findings}
    required = set(case["required"])
    optional = set(case.get("optional") or [])
    return {
        "predicted": sorted(predicted),
        "true_positive": sorted(predicted & required),
        "false_positive": sorted(predicted - required - optional),
        "false_negative": sorted(required - predicted),
        "quotes_verified": all(
            finding["evidence_type"] == "absence" or bool((finding.get("citation") or {}).get("excerpt"))
            for finding in findings
        ),
    }


def _rate(passed: int, total: int) -> dict:
    return {"rate": (passed / total) if total else None, "passed": passed, "total": total}


def summarize_arm(cases: list[dict], arm: str, risk_cases: list[dict], risk_key: str | None) -> dict:
    rows = [(case, case[arm]) for case in cases if case.get(arm)]
    answerable = [(case, row) for case, row in rows if case["expect"] == "answer"]
    abstain = [(case, row) for case, row in rows if case["expect"] == "abstain"]
    answered = [row for _case, row in rows if not row["abstained"]]
    latencies = [row["latency_ms"] for _case, row in rows]
    metrics = {
        "cases": len(rows),
        "passed": sum(1 for _case, row in rows if row["grade"]["passed"]),
        "retrieval_hit_rate": _rate(sum(row["grade"]["retrieval_hit"] for _c, row in answerable), len(answerable)),
        "answer_correctness": _rate(sum(row["grade"]["answer_correct"] for _c, row in answerable), len(answerable)),
        "citation_correctness": _rate(sum(row["grade"]["citation_correct"] for _c, row in answerable), len(answerable)),
        "faithfulness": _rate(sum(row["grade"]["faithful"] for row in answered), len(answered)),
        "abstention": _rate(sum(row["grade"]["abstain_ok"] for _c, row in abstain), len(abstain)),
        "median_latency_ms": statistics.median(latencies) if latencies else None,
        "modes": {},
        "by_category": {},
    }
    for case, row in rows:
        metrics["modes"][row["mode"]] = metrics["modes"].get(row["mode"], 0) + 1
        bucket = metrics["by_category"].setdefault(case["category"], {"passed": 0, "total": 0})
        bucket["total"] += 1
        bucket["passed"] += int(row["grade"]["passed"])
    metrics["cloud_answers"] = metrics["modes"].get("cloud_ai", 0)
    metrics["fallbacks"] = metrics["modes"].get("extractive_fallback", 0)
    classes = [
        row.get("failure_class") or (failure_class(row.get("fallback_reason")) if row["mode"] == "extractive_fallback" else None)
        for _case, row in rows
    ]
    metrics["connection_failures"] = classes.count("connection")
    metrics["quality_fallbacks"] = classes.count("quality")
    metrics["policy_blocks"] = classes.count("policy")
    usages = [row["usage"] for _case, row in rows if row.get("usage")]
    if risk_key == "merged":
        usages += [risk["usage"] for risk in risk_cases if risk.get("usage")]
    if usages and any(usage["cloud_calls"] for usage in usages):
        def total(key, count_key):
            values = [usage[key] for usage in usages if usage[count_key]]
            return None if not values or any(value is None for value in values) else sum(values)

        metrics.update(
            input_tokens=total("input_tokens", "generation_calls"),
            output_tokens=total("output_tokens", "generation_calls"),
            embedding_tokens=total("embedding_tokens", "embedding_calls"),
            cloud_calls=sum(usage["cloud_calls"] for usage in usages),
            cloud_errors=sum(usage["cloud_errors"] for usage in usages),
            estimated_cost_usd=total("estimated_cost_usd", "cloud_calls"),
        )
    if risk_key:
        graded = [risk[risk_key] for risk in risk_cases if risk.get(risk_key)]
        tp = sum(len(item["true_positive"]) for item in graded)
        fp = sum(len(item["false_positive"]) for item in graded)
        fn = sum(len(item["false_negative"]) for item in graded)
        metrics["risk_precision"] = _rate(tp, tp + fp)
        metrics["risk_recall"] = _rate(tp, tp + fn)
        metrics["risk_documents"] = len(graded)
    return metrics


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--live", action="store_true", help="Call Gemini. Without this flag no network call is made.")
    parser.add_argument("--subset", choices=["core", "full"], default="core")
    parser.add_argument("--generate-interval", type=float, default=4.5, help="Seconds between generation calls.")
    parser.add_argument("--embed-interval", type=float, default=0.7, help="Seconds between embedding calls.")
    parser.add_argument("--database", default=str(ROOT / "data" / "live_eval.db"), help="Embedding cache for evaluation runs.")
    parser.add_argument("--dataset", default=str(DATASET_PATH), help="Dataset JSON. The default is the original live dataset.")
    parser.add_argument("--split", choices=["dev", "heldout", "all"], default="all", help="Document split, for datasets that define one.")
    parser.add_argument("--confirm-heldout", action="store_true", help="Required to score a frozen held-out split. Do not tune against it.")
    parser.add_argument("--save", action="store_true", help="Save the offline (extractive) report too. Live runs are always saved.")
    args = parser.parse_args(argv)

    settings = load_settings()
    if args.live and (settings.mode != "local" or not settings.ai_enabled):
        print("Live evaluation needs local mode with AI_ENABLED=true and a key. Nothing was called.")
        return 2
    dataset_path = Path(args.dataset)
    dataset = json.loads(dataset_path.read_text(encoding="utf-8"))
    has_heldout = any(spec.get("split") == "heldout" for spec in dataset["documents"].values())
    if has_heldout and args.split != "dev" and not args.confirm_heldout:
        print("This dataset has a frozen held-out split. Use --split dev while changing rules or prompts, "
              "or add --confirm-heldout for the release measurement.")
        return 2
    in_split = {
        key for key, spec in dataset["documents"].items()
        if args.split == "all" or (spec.get("split") or "original") == args.split
    }
    cases = [case for case in dataset["cases"] if (args.subset == "full" or case.get("core")) and case["document"] in in_split]
    risk_specs = [spec for spec in dataset["risk_cases"] if spec["document"] in in_split] if args.subset == "full" else []
    if not cases:
        print("No cases matched. The original dataset marks five cases as core; other datasets need --subset full.")
        return 2

    repo = SqliteRepository(Path(args.database))
    repo.init()
    library = load_library(repo, settings, dataset)
    extractive_settings = replace(settings, ai_enabled=False)
    gateway = None
    if args.live:
        gateway = ThrottledGateway(LLMGateway(settings, retry_delay=2.0), args.generate_interval, args.embed_interval)

    started_at = utcnow()
    results, not_run = [], []
    quota_hits = 0
    for case in cases:
        document = library[case["document"]]
        entry = {key: case.get(key) for key in ("id", "category", "document", "question", "expect")}
        entry["holdout"] = document["holdout"]
        entry["extractive"] = run_question(case, document, extractive_settings, None, None)
        if gateway is not None:
            if quota_hits >= 2:
                not_run.append(case["id"])
                entry["live"] = None
            else:
                entry["live"] = run_question(case, document, settings, gateway, repo)
                reason = entry["live"]["fallback_reason"] or ""
                quota_hits = quota_hits + 1 if "429" in reason else 0
                _progress(entry)
        results.append(entry)

    risk_results = []
    for spec in risk_specs:
        document = library[spec["document"]]
        if gateway is not None and quota_hits >= 2:
            not_run.append(spec["id"])
            live_gateway = None
        else:
            live_gateway = gateway
        entry = {"id": spec["id"], "document": spec["document"], "holdout": document["holdout"]}
        entry.update(run_risk(spec, document, settings, live_gateway))
        if live_gateway is not None:
            reason = entry.get("fallback_reason") or ""
            quota_hits = quota_hits + 1 if "429" in reason else 0
            print(f"  {spec['id']}: {entry['mode']} merged FP={entry['merged']['false_positive']} FN={entry['merged']['false_negative']}")
        risk_results.append(entry)

    report = {
        "run_id": str(uuid.uuid4()),
        "started_at": started_at,
        "finished_at": utcnow(),
        "dataset": dataset_path.name,
        "dataset_sha256": hashlib.sha256(dataset_path.read_bytes()).hexdigest(),
        "split": args.split,
        "subset": args.subset,
        "live": bool(gateway),
        "models": {
            "generation": settings.gemini_model,
            "embedding": settings.gemini_embedding_model,
            **{key: value for key, value in profile(settings).items() if key != "model"},
        },
        "arms": {
            "extractive": summarize_arm(results, "extractive", risk_results, "rules" if risk_results else None),
        },
        "cases": results,
        "risk_cases": risk_results,
        "not_run": not_run,
        "notes": [
            "Live arm = the product pipeline: Gemini embedding retrieval plus grounded generation, with labeled extractive fallback.",
            "Fallback answers are counted under the live arm as the product would show them, and are reported separately under modes.",
            "Faithfulness is an automated check: every citation is verbatim source text, no figure lacks a cited source, no verdict language, no banned phrase. It is not a human judgment.",
            "Risk precision and recall compare category sets. Optional categories are neither rewarded nor penalized.",
            "Estimated cost uses paid-tier list prices from .env. Actual billed cost is not reported by the API.",
        ],
    }
    if gateway is not None:
        report["arms"]["live"] = summarize_arm(results, "live", risk_results, "merged" if risk_results else None)
        if risk_results and any(item.get("ai_only") for item in risk_results):
            graded = [item["ai_only"] for item in risk_results if item.get("ai_only")]
            tp = sum(len(item["true_positive"]) for item in graded)
            fp = sum(len(item["false_positive"]) for item in graded)
            fn = sum(len(item["false_negative"]) for item in graded)
            report["arms"]["ai_risk_only"] = {
                "risk_documents": len(graded),
                "risk_precision": _rate(tp, tp + fp),
                "risk_recall": _rate(tp, tp + fn),
            }
    text = json.dumps(report, indent=2)
    if settings.gemini_api_key and settings.gemini_api_key in text:
        raise RuntimeError("Refusing to save a report that contains the API key.")
    _print_summary(report)
    stamp = report["finished_at"].replace(":", "").replace("+0000", "Z")
    original = dataset_path.resolve() == DATASET_PATH.resolve()
    if gateway is not None:
        RESULTS_DIR.mkdir(exist_ok=True)
        prefix = "live" if original else f"live_{dataset_path.stem}_{args.split}"
        (RESULTS_DIR / f"{prefix}_{args.subset}_{stamp}.json").write_text(text, encoding="utf-8")
        if original:
            LATEST_PATH.write_text(text, encoding="utf-8")
        print(f"Saved {prefix}_{args.subset}_{stamp}.json")
    elif args.save:
        RESULTS_DIR.mkdir(exist_ok=True)
        name = f"offline_{dataset_path.stem}_{args.split}"
        (RESULTS_DIR / f"{name}_{stamp}.json").write_text(text, encoding="utf-8")
        (RESULTS_DIR / f"{name}_latest.json").write_text(text, encoding="utf-8")
        print(f"Saved {name}_latest.json")
    return 0


def _progress(entry: dict) -> None:
    live = entry["live"]
    print(
        f"  {entry['id']}: {live['mode']} passed={live['grade']['passed']} "
        f"latency={live['latency_ms']}ms {('fallback: ' + live['fallback_reason']) if live['fallback_reason'] else ''}"
    )


def _print_summary(report: dict) -> None:
    def fmt(metric):
        if isinstance(metric, dict) and "rate" in metric:
            return "n/a" if metric["rate"] is None else f"{metric['rate']:.0%} ({metric['passed']}/{metric['total']})"
        return "n/a" if metric is None else str(metric)

    keys = [
        "cases", "passed", "retrieval_hit_rate", "answer_correctness", "citation_correctness", "faithfulness",
        "abstention", "risk_precision", "risk_recall", "median_latency_ms", "modes", "input_tokens",
        "output_tokens", "embedding_tokens", "cloud_calls", "cloud_errors", "estimated_cost_usd",
    ]
    for arm, metrics in report["arms"].items():
        print(f"\n[{arm}]")
        for key in keys:
            if key in metrics:
                print(f"  {key}: {fmt(metrics[key])}")
    if report["not_run"]:
        print(f"\nNot run because of quota limits: {', '.join(report['not_run'])}")


if __name__ == "__main__":
    sys.exit(main())
