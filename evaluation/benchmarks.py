"""Model Benchmarking catalog and live-run preview, built only from saved files and configuration.

Nothing here calls a model, starts an evaluation, or writes a file. Results from different datasets
are kept in separate groups because their scores are not directly comparable.
"""

from __future__ import annotations

import hashlib
import json
import statistics
from pathlib import Path

from config import ROOT
from evaluation.provider_comparison import failure_split, row_failure_class
from services.failures import NETWORK_KINDS, kind_of

RESULTS_DIR = ROOT / "evaluation" / "results"
DATASETS = {
    "live_dataset.json": {"label": "Original live dataset", "path": ROOT / "evaluation" / "live_dataset.json"},
    "phase5_dataset.json": {"label": "Phase 5 dataset", "path": ROOT / "evaluation" / "phase5_dataset.json"},
    "golden_set": {"label": "Golden set (bundled samples)", "path": ROOT / "evaluation" / "golden_dataset.json"},
}
TYPE_LABELS = {
    "live": "Historical live evaluation",
    "offline_extractive": "Offline extractive evaluation",
    "mocked": "Mocked provider tests",
    "replay": "Recorded-response replay",
    "human": "Human-reviewed evaluation",
}
METRIC_KEYS = ("answer_correctness", "citation_correctness", "faithfulness", "abstention", "risk_precision", "risk_recall")
# Average tokens per generation call in the saved Phase 4 Gemini run, used only to size a cost estimate.
HISTORICAL_TOKENS_PER_CALL = {"input": 653, "output": 99}


def _load(path: Path) -> dict | None:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def dataset_version(name: str | None) -> str | None:
    spec = DATASETS.get(name or "")
    if not spec or not spec["path"].exists():
        return None
    return hashlib.sha256(spec["path"].read_bytes()).hexdigest()[:12]


def _rate(metric) -> dict | None:
    if not isinstance(metric, dict):
        return None
    if "rate" in metric:
        return metric if metric.get("total") else None
    total = metric.get("total") or 0
    return {"rate": metric["passed"] / total, "passed": metric["passed"], "total": total} if total else None


def _base(**values) -> dict:
    row = {
        "type": None, "provider": None, "requested_model": None, "actual_model": None, "date": None,
        "dataset": None, "dataset_label": None, "dataset_version": None, "version_recorded": False,
        "split": None, "dataset_size": None, "mode": None, "cases_passed": None,
        **{key: None for key in METRIC_KEYS},
        "median_latency_ms": None, "input_tokens": None, "output_tokens": None,
        "estimated_cost_usd": None, "reported_cost_usd": None, "billed_cost_usd": None,
        "fallbacks": None, "connection_failures": None, "quality_failures": None,
        "quality_status": "measured", "quality_label": None, "source_file": None, "notes": [],
    }
    row.update(values)
    row["type_label"] = TYPE_LABELS[row["type"]]
    name = row["dataset"]
    row["dataset_label"] = row["dataset_label"] or (DATASETS.get(name) or {}).get("label") or name
    if not row["version_recorded"]:
        row["dataset_version"] = dataset_version(name)
    return row


def _arm_row(report: dict, arm: str, path: Path, kind: str) -> dict:
    metrics = report["arms"][arm]
    name = report.get("dataset") or "live_dataset.json"
    recorded = report.get("dataset_sha256")
    live = arm == "live"
    models = report.get("models") or {}
    return _base(
        id=f"{path.stem}:{arm}", type=kind, date=report.get("finished_at"),
        provider="gemini" if live else "extractive",
        requested_model=models.get("generation") if live else None,
        actual_model=models.get("generation") if live else "No model (extractive quotes and rules)",
        dataset=name, dataset_version=recorded[:12] if recorded else None, version_recorded=bool(recorded),
        split=report.get("split") or "all", dataset_size=metrics.get("cases"),
        mode=f"{report.get('subset', 'full')} subset · {'semantic retrieval + Gemini generation' if live else 'lexical extractive'}",
        cases_passed={"passed": metrics.get("passed"), "total": metrics.get("cases")},
        **{key: _rate(metrics.get(key)) for key in METRIC_KEYS},
        median_latency_ms=metrics.get("median_latency_ms") if live else None,
        input_tokens=metrics.get("input_tokens"), output_tokens=metrics.get("output_tokens"),
        estimated_cost_usd=metrics.get("estimated_cost_usd"),
        fallbacks=metrics.get("fallbacks", 0),
        connection_failures=metrics.get("connection_failures", 0 if live else None),
        quality_failures=(metrics.get("cases", 0) - metrics.get("passed", 0)) if live else None,
        source_file=path.name,
        notes=["Estimated cost is a paid-tier list-price equivalent; the free tier was used and no bill was reported."] if live else [],
    )


def _comparison_rows(report: dict, path: Path) -> list[dict]:
    rows = []
    name = report.get("dataset") or "live_dataset.json"
    recorded = report.get("dataset_sha256")
    for provider in report.get("arms", {}):
        cases = [row for row in report["cases"] if row["provider"] == provider]
        split = failure_split(cases)
        own = [row for row in cases if row["mode"] == "cloud_ai"]
        kinds = {row.get("failure_kind") or kind_of(row.get("fallback_reason")) for row in cases if row["mode"] == "extractive_fallback"}
        measured = split["quality_status"] != "not_measured_connection"
        reached = [row for row in cases if row_failure_class(row) != "connection"]
        answerable = [row for row in reached if row["expect"] == "answer"]
        abstain = [row for row in reached if row["expect"] == "abstain"]

        def count(items, key):
            return _rate({"passed": sum(bool(item.get(key)) for item in items), "total": len(items)}) if measured else None

        reported = [row.get("reported_cost_usd") for row in own]
        estimated = [row.get("estimated_cost_usd") for row in own]
        label = None
        if not measured:
            label = "Not measured — network restricted" if kinds <= NETWORK_KINDS else "Not measured — connection failed"
        rows.append(
            _base(
                id=f"{path.stem}:{provider}", type="live", provider=provider, date=report.get("finished_at"),
                requested_model=(report.get("requested_models") or {}).get(provider) or (cases[0]["requested_model"] if cases else None),
                actual_model=", ".join(sorted({row["returned_model"] for row in own if row.get("returned_model")})) or None,
                dataset=name, dataset_version=recorded[:12] if recorded else None, version_recorded=bool(recorded),
                split=report.get("split") or "core", dataset_size=len(cases),
                mode=f"provider comparison · {report.get('retrieval')} retrieval shared by every provider",
                cases_passed=split["quality_passed"] if measured else None,
                answer_correctness=count(answerable, "answer_correct"),
                citation_correctness=count(answerable, "citation_correct"),
                abstention=count(abstain, "abstain_ok"),
                median_latency_ms=int(statistics.median([row["latency_ms"] for row in own])) if own else None,
                input_tokens=sum(row.get("input_tokens") or 0 for row in own) if own else None,
                output_tokens=sum(row.get("output_tokens") or 0 for row in own) if own else None,
                estimated_cost_usd=None if not estimated or any(v is None for v in estimated) else sum(estimated),
                reported_cost_usd=None if not reported or any(v is None for v in reported) else sum(reported),
                fallbacks=sum(row["mode"] == "extractive_fallback" for row in cases),
                connection_failures=split["connection_failures"], quality_failures=split["quality_failures"],
                quality_status=split["quality_status"], quality_label=label, source_file=path.name,
                notes=["Five core cases: a smoke comparison, not a ranking."]
                + (["No model response was received, so no quality score exists. This is not 0% accuracy."] if not measured else []),
            )
        )
    return rows


def _offline_rows() -> list[dict]:
    rows = []
    stems = sorted({path.name.rsplit("_", 1)[0] for path in RESULTS_DIR.glob("offline_*_20*.json")})
    for stem in stems:
        history = sorted(RESULTS_DIR.glob(f"{stem}_20*.json"))
        picks = [history[0]] + ([history[-1]] if len(history) > 1 else [])
        first = True
        for path in picks:
            report = _load(path)
            if not report:
                continue
            row = _arm_row(report, "extractive", path, "offline_extractive")
            if len(picks) > 1:
                row["notes"].append("Earliest saved run for this dataset split." if first else "Latest saved run for this dataset split.")
            if report.get("split") == "heldout":
                row["notes"].append("Held-out split: measured once, not tuned against. Written by the same author as the rules.")
            if report.get("split") == "dev":
                row["notes"].append("Development split: rules were tuned against it.")
            rows.append(row)
            first = False
    return rows


def _golden_and_mocked() -> list[dict]:
    record = _load(RESULTS_DIR / "release_checks_latest.json")
    if not record:
        return []
    golden = record["golden_set"]
    mocked = record["tests"]["categories"].get("mocked_provider") or {}
    return [
        _base(
            id="release_checks:golden", type="offline_extractive", provider="extractive",
            actual_model="No model (extractive quotes and rules)", date=record["finished_at"], dataset="golden_set",
            split="all", dataset_size=golden["cases_run"], mode="deterministic, bundled samples",
            cases_passed={"passed": golden["cases_passed"], "total": golden["cases_run"]},
            source_file="release_checks_latest.json",
            notes=["Written with the sample wording in view; treat 100% as an upper bound."],
        ),
        _base(
            id="release_checks:mocked", type="mocked", provider="gemini, openrouter", actual_model="Fixed mocked responses",
            date=record["finished_at"], dataset="pytest", dataset_label="Mocked provider tests", split=None,
            dataset_size=mocked.get("passed", 0) + mocked.get("failed", 0), mode="HTTP replaced with fixed responses",
            cases_passed={"passed": mocked.get("passed", 0), "total": mocked.get("passed", 0) + mocked.get("failed", 0)},
            quality_status="not_applicable", quality_label="Checks error handling and safeguards, not model quality",
            source_file="release_checks_latest.json",
        ),
    ]


def _replay_row() -> list[dict]:
    record = _load(RESULTS_DIR / "replay_latest.json")
    if not record:
        return []
    return [
        _base(
            id="replay:latest", type="replay", provider="gemini (recorded)", actual_model=record.get("recorded_model"),
            date=record["finished_at"], dataset="live_dataset.json", split="answerable cloud cases",
            dataset_size=record["cases"], mode=f"recorded outputs of {record['source_report']} re-checked by the current verifier",
            cases_passed={"passed": record["replay_passed"], "total": record["cases"]},
            source_file="replay_latest.json",
            notes=[f"As recorded: {record['recorded_passed']}/{record['cases']}. A replay shows verifier behavior, not a new model answer."],
        )
    ]


def build_benchmarks() -> dict:
    rows = []
    seen = set()
    for path in sorted(RESULTS_DIR.glob("live_*.json")):
        report = _load(path)
        if not report or report.get("run_id") in seen or not report.get("live"):
            continue
        seen.add(report.get("run_id"))
        if "live" in report["arms"]:
            rows.append(_arm_row(report, "live", path, "live"))
        rows.append(_arm_row(report, "extractive", path, "offline_extractive"))
        rows[-1]["notes"].append("Extractive baseline recorded in the same run as the live evaluation.")
    for path in sorted(RESULTS_DIR.glob("provider_comparison_20*.json")):
        report = _load(path)
        if report:
            rows.extend(_comparison_rows(report, path))
    rows.extend(_offline_rows())
    rows.extend(_replay_row())
    rows.extend(_golden_and_mocked())
    rows.sort(key=lambda row: row["date"] or "", reverse=True)
    return {
        "rows": rows,
        "types": TYPE_LABELS,
        "human_reviewed": [],
        "human_review_note": "No human-reviewed evaluation has been recorded. Automated checks do not replace legal review.",
        "note": (
            "Read from saved result files. Opening this screen never calls a model. "
            "Scores are comparable only within the same dataset, split, and case selection."
        ),
    }


def _dataset_cases(name: str, split: str, subset: str) -> tuple[list[dict], dict]:
    dataset = json.loads(DATASETS[name]["path"].read_text(encoding="utf-8"))
    in_split = {
        key for key, spec in dataset["documents"].items()
        if split == "all" or (spec.get("split") or "original") == split
    }
    cases = [case for case in dataset["cases"] if case["document"] in in_split and (subset == "full" or case.get("core"))]
    return cases, dataset


def preview(settings, *, dataset: str, split: str, subset: str, providers: list[str], retrieval: str) -> dict:
    """What a live comparison would do. It reads configuration and saved files only."""
    if dataset not in ("live_dataset.json", "phase5_dataset.json"):
        raise ValueError("Unknown dataset.")
    providers = [p for p in providers if p in ("gemini", "openrouter")]
    if not providers:
        raise ValueError("Choose at least one provider.")
    cases, data = _dataset_cases(dataset, split, subset)
    has_heldout = any(spec.get("split") == "heldout" for spec in data["documents"].values())
    generation_calls = len(cases) * len(providers)
    query_embeddings = len({case["question"] for case in cases}) if retrieval == "semantic" else 0
    prices = settings.input_usd_per_million is not None and settings.output_usd_per_million is not None
    gemini_calls = len(cases) if "gemini" in providers else 0
    if gemini_calls and prices:
        estimate = gemini_calls * (
            HISTORICAL_TOKENS_PER_CALL["input"] * settings.input_usd_per_million
            + HISTORICAL_TOKENS_PER_CALL["output"] * settings.output_usd_per_million
        ) / 1_000_000
        cost = {"estimated_usd": round(estimate, 6), "note": "Gemini paid-tier list-price equivalent, sized from the Phase 4 average tokens per call. Not a bill."}
    elif gemini_calls:
        cost = {"estimated_usd": None, "note": "Unknown: no Gemini prices are configured in .env."}
    else:
        cost = {"estimated_usd": None, "note": "OpenRouter free-only mode allows only models listed at $0; any reported charge discards the answer."}
    limitations = [
        "Live runs need explicit approval and are started from the command line only. This screen cannot start one.",
        "A small case count is a smoke comparison, not a statistically meaningful ranking.",
        "openrouter/free may route each request to a different model; the actual model is recorded per answer.",
    ]
    comparison = _load(RESULTS_DIR / "provider_comparison_latest.json") or {}
    blocked = [row for row in _comparison_rows(comparison, RESULTS_DIR / "provider_comparison_latest.json") if row["provider"] == "openrouter" and row["quality_status"] == "not_measured_connection"] if comparison else []
    if "openrouter" in providers and blocked:
        limitations.insert(0, "The last OpenRouter run from this network had only connection failures (network restricted). Do not rerun until the network allows openrouter.ai. Certificate checks stay on.")
    if has_heldout and split != "dev":
        limitations.insert(0, "This includes a frozen held-out split. Measure it once per release and do not tune against it.")
    command = [f"--providers {','.join(providers)}", f"--retrieval {retrieval}"]
    if dataset != "live_dataset.json":
        command += [f"--dataset evaluation/{dataset}", f"--split {split}", f"--subset {subset}"]
        if has_heldout and split != "dev":
            command.append("--confirm-heldout")
    elif subset == "full":
        command.append("--subset full")
    return {
        "dataset": dataset,
        "dataset_label": DATASETS[dataset]["label"],
        "dataset_version": dataset_version(dataset),
        "split": split,
        "subset": subset,
        "cases": len(cases),
        "providers": providers,
        "retrieval": retrieval,
        "requests": {
            "generation": generation_calls,
            "query_embeddings": query_embeddings,
            "document_embeddings": "Only chunks missing from the local evaluation cache; the command-line dry run reports the exact count." if retrieval == "semantic" else 0,
        },
        "cost": cost,
        "limitations": limitations,
        "dry_run_command": " ".join(["python -m evaluation.provider_comparison", *command]),
        "live_command": " ".join(["python -m evaluation.provider_comparison --live", *command]),
        "approval_required": True,
    }
