"""Evaluation summary for the analytics screen, built only from saved result files.

Nothing here calls a model or runs tests. Refreshing the dashboard never starts a live evaluation.
"""

from __future__ import annotations

import json
import statistics
from pathlib import Path

from config import ROOT
from evaluation.provider_comparison import failure_split
from services.failures import KINDS, NETWORK_KINDS, kind_of

RESULTS_DIR = ROOT / "evaluation" / "results"
METRICS = ("retrieval_hit_rate", "answer_correctness", "citation_correctness", "faithfulness", "abstention", "risk_precision", "risk_recall")


def _load(path: Path) -> dict | None:
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def _arm(arm: dict) -> dict:
    return {
        "cases": arm.get("cases"),
        "passed": arm.get("passed"),
        **{name: arm.get(name) for name in METRICS},
        "cloud_answers": arm.get("cloud_answers", 0),
        "fallbacks": arm.get("fallbacks", 0),
        "connection_failures": arm.get("connection_failures", 0),
        "median_latency_ms": arm.get("median_latency_ms"),
        "input_tokens": arm.get("input_tokens"),
        "output_tokens": arm.get("output_tokens"),
        "embedding_tokens": arm.get("embedding_tokens"),
        "estimated_cost_usd": arm.get("estimated_cost_usd"),
    }


def offline_tests() -> dict:
    record = _load(RESULTS_DIR / "release_checks_latest.json")
    if record is None:
        return {"available": False, "note": "No saved run. Run `python -m evaluation.release_checks`."}
    return {"available": True, **record}


def offline_datasets() -> list[dict]:
    runs = []
    specs = (
        ("offline_live_dataset_all", "Original live dataset (25 questions), extractive", None),
        ("offline_phase5_dataset_dev", "Phase 5 dev split (tuned against)", "dev"),
        ("offline_phase5_dataset_heldout", "Phase 5 held-out split (measured once, not tuned)", "heldout"),
    )
    for stem, label, split in specs:
        latest = _load(RESULTS_DIR / f"{stem}_latest.json")
        if latest is None:
            runs.append({"label": label, "available": False, "split": split})
            continue
        history = sorted(RESULTS_DIR.glob(f"{stem}_20*.json"))
        first = _load(history[0]) if len(history) > 1 else None
        runs.append(
            {
                "label": label,
                "available": True,
                "split": split,
                "finished_at": latest["finished_at"],
                "current": _arm(latest["arms"]["extractive"]),
                "first_saved": _arm(first["arms"]["extractive"]) if first else None,
                "first_saved_at": first["finished_at"] if first else None,
            }
        )
    return runs


def live_phase3() -> dict:
    report = _load(RESULTS_DIR / "live_latest.json")
    if report is None:
        return {"available": False}
    live = report["arms"].get("live") or {}
    reasons = [case["live"].get("fallback_reason") for case in report.get("cases", []) if case.get("live")]
    connection = sum(1 for reason in reasons if reason and KINDS[kind_of(reason)][0] == "connection")
    return {
        "available": True,
        "finished_at": report["finished_at"],
        "subset": report.get("subset"),
        "provider": "gemini",
        "models": report.get("models"),
        "live": {**_arm(live), "connection_failures": connection},
        "extractive": _arm(report["arms"]["extractive"]),
        "ai_risk_only": report["arms"].get("ai_risk_only"),
        "cost_note": "Paid-tier list-price equivalent from configured prices. The free tier was used; actual billed cost is not reported.",
    }


def provider_comparison() -> dict:
    report = _load(RESULTS_DIR / "provider_comparison_latest.json")
    if report is None:
        return {"available": False}
    providers = []
    for name in report.get("arms", {}):
        rows = [row for row in report["cases"] if row["provider"] == name]
        split = failure_split(rows)
        kinds = {row.get("failure_kind") or kind_of(row.get("fallback_reason")) for row in rows if row["mode"] == "extractive_fallback"}
        if split["quality_status"] == "not_measured_connection":
            quality = "Not measured — network restricted" if kinds <= NETWORK_KINDS else "Not measured — connection failed"
        else:
            passed = split["quality_passed"]
            quality = f"{passed['passed']}/{passed['total']} passed"
            if split["quality_status"] == "partially_measured":
                quality += f" ({split['connection_failures']} connection failures excluded)"
        own = [row for row in rows if row["mode"] == "cloud_ai"]
        latencies = [row["latency_ms"] for row in own]
        reported = [row.get("reported_cost_usd") for row in own]
        providers.append(
            {
                "provider": name,
                "requested_model": rows[0]["requested_model"] if rows else None,
                "returned_models": sorted({row["returned_model"] for row in own if row.get("returned_model")}),
                "cases": len(rows),
                "quality": quality,
                "quality_status": split["quality_status"],
                **split,
                "fallbacks": sum(row["mode"] == "extractive_fallback" for row in rows),
                "failure_kinds": sorted(kinds),
                "median_latency_ms": int(statistics.median(latencies)) if latencies else None,
                "input_tokens": sum(row.get("input_tokens") or 0 for row in own) if own else None,
                "output_tokens": sum(row.get("output_tokens") or 0 for row in own) if own else None,
                "reported_cost_usd": None if not reported or any(value is None for value in reported) else sum(reported),
                "product_passed_with_fallbacks": report["arms"][name].get("product_passed_with_fallbacks"),
            }
        )
    return {
        "available": True,
        "finished_at": report["finished_at"],
        "retrieval": report.get("retrieval"),
        "providers": providers,
        "note": "Connection failures are not counted as model errors. A provider that was never reached has no quality score.",
    }


def build_summary() -> dict:
    return {
        "offline_tests": offline_tests(),
        "offline_datasets": offline_datasets(),
        "live_phase3": live_phase3(),
        "provider_comparison": provider_comparison(),
        "faithfulness_note": (
            "Faithfulness is an automated check: verbatim citations, no uncited figures, no verdict language. "
            "It is not a human judgment."
        ),
        "human_review": {
            "available": False,
            "note": "No human-reviewed evaluation results are recorded. Automated checks do not replace legal review.",
        },
        "note": "Read from saved result files. This screen never calls a model or starts an evaluation.",
    }
