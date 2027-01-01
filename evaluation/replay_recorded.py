"""Replay recorded live model outputs through the current verifier. Offline: no model or network call.

This checks how verifier changes treat answers a model already gave. It is not a new model
measurement: a real model may answer differently after a prompt change.

Usage:
    python -m evaluation.replay_recorded [--report evaluation/results/live_latest.json] [--save]
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import replace
from pathlib import Path

from config import load_settings
from database.memory_repository import MemoryRepository
from evaluation.live_evaluation import DATASET_PATH, LATEST_PATH, RESULTS_DIR, grade_question, load_library
from services.ai_session import AIRoute
from services.errors import GatewayError
from services.llm_gateway import Generation
from services.retrieval import grounded_answer
from services.textutil import utcnow


class RecordedGenerator:
    provider = "recorded"

    def __init__(self, payload: dict) -> None:
        self.payload = payload

    def generate(self, prompt, json_mode=False, schema=None, operation="generate_answer"):
        return Generation(json.dumps(self.payload), model_version="recorded-output")


def replay(report: dict) -> list[dict]:
    dataset = json.loads(DATASET_PATH.read_text(encoding="utf-8"))
    settings = replace(load_settings(), ai_enabled=False)
    library = load_library(MemoryRepository(), settings, dataset)
    cases = {case["id"]: case for case in dataset["cases"]}
    rows = []
    for entry in report.get("cases") or []:
        live = entry.get("live") or {}
        case = cases.get(entry["id"])
        if case is None or case["expect"] != "answer" or live.get("mode") != "cloud_ai" or live.get("abstained"):
            continue
        document = library[case["document"]]
        by_id = {chunk["id"]: chunk for chunk in document["chunks"]}
        retrieved = [item for item in live.get("retrieved_chunks") or [] if item["chunk_id"] in by_id]
        evidence = [by_id[item["chunk_id"]] for item in retrieved]
        payload = {"abstain": False, "answer": live["answer"], "citations": live["citations"]}
        route = AIRoute(enabled=True, provider="recorded", generator=RecordedGenerator(payload), retrieval="semantic")
        try:
            result = grounded_answer(
                question=case["question"], evidence=evidence, retrieved=retrieved, route=route, retrieval="semantic", embedded_now=0
            )
            outcome, reason = "kept", None
        except GatewayError as exc:
            result = {"answer": live["answer"], "abstained": False, "citations": [], "retrieved_chunks": retrieved}
            outcome, reason = "rejected", str(exc)
        grade = grade_question(case, result, document["chunks"]) if outcome == "kept" else None
        rows.append(
            {
                "id": case["id"],
                "recorded_passed": live["grade"]["passed"],
                "outcome": outcome,
                "reason": reason,
                "verifier_added": [c["excerpt"] for c in result.get("citations") or [] if c.get("added_by") == "verifier"],
                "replay_passed": bool(grade and grade["passed"]),
            }
        )
    return rows


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report", default=str(LATEST_PATH))
    parser.add_argument("--save", action="store_true", help="Write results/replay_latest.json for the benchmarking screen.")
    args = parser.parse_args(argv)
    path = Path(args.report)
    if not path.exists():
        print(f"No recorded report at {path}.")
        return 1
    report = json.loads(path.read_text(encoding="utf-8"))
    rows = replay(report)
    for row in rows:
        added = f" added={row['verifier_added']}" if row["verifier_added"] else ""
        reason = f" reason={row['reason']}" if row["reason"] else ""
        print(f"{row['id']}: recorded_passed={row['recorded_passed']} {row['outcome']} replay_passed={row['replay_passed']}{added}{reason}")
    print(
        f"\nrecorded passed {sum(r['recorded_passed'] for r in rows)}/{len(rows)}; "
        f"replay passed {sum(r['replay_passed'] for r in rows)}/{len(rows)}; "
        f"rejected by the current verifier {sum(r['outcome'] == 'rejected' for r in rows)}"
    )
    if args.save:
        record = {
            "finished_at": utcnow(),
            "source_report": path.name,
            "recorded_model": (report.get("models") or {}).get("generation"),
            "cases": len(rows),
            "recorded_passed": sum(r["recorded_passed"] for r in rows),
            "replay_passed": sum(r["replay_passed"] for r in rows),
            "rejected": sum(r["outcome"] == "rejected" for r in rows),
            "rows": rows,
        }
        RESULTS_DIR.mkdir(exist_ok=True)
        (RESULTS_DIR / "replay_latest.json").write_text(json.dumps(record, indent=2), encoding="utf-8")
        print("Saved replay_latest.json")
    return 0


if __name__ == "__main__":
    sys.exit(main())
