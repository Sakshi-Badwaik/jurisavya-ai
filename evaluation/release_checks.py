"""Run the offline test suite and the golden set, and save a categorized record for the dashboard.

No test here calls a provider. Provider tests use mocked HTTP transports.

    python -m evaluation.release_checks
"""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path

from config import ROOT
from evaluation.evaluation_runner import run_evaluation
from services.textutil import utcnow

RESULTS_DIR = ROOT / "evaluation" / "results"
LATEST_PATH = RESULTS_DIR / "release_checks_latest.json"
MOCKED_PROVIDER_FILES = {
    "test_cloud_ai",
    "test_openrouter",
    "test_provider_comparison",
    "test_provider_failures",
    "test_hosted_byok",
}


def category(classname: str) -> str:
    module = classname.split(".")[-1] if classname.startswith("tests.") else classname.split(".")[0]
    return "mocked_provider" if module in MOCKED_PROVIDER_FILES else "offline_deterministic"


def run_tests() -> dict:
    with tempfile.TemporaryDirectory() as tmp:
        report = Path(tmp) / "junit.xml"
        completed = subprocess.run(
            [sys.executable, "-m", "pytest", "-q", f"--junitxml={report}"],
            cwd=ROOT, capture_output=True, text=True,
        )
        root = ET.parse(report).getroot()
    counts = {
        name: {"passed": 0, "failed": 0, "skipped": 0, "files": set()}
        for name in ("offline_deterministic", "mocked_provider")
    }
    failed = []
    for case in root.iter("testcase"):
        classname = case.get("classname", "")
        bucket = counts[category(classname)]
        bucket["files"].add(classname.split(".")[-1])
        if case.find("failure") is not None or case.find("error") is not None:
            bucket["failed"] += 1
            failed.append(f"{classname}::{case.get('name')}")
        elif case.find("skipped") is not None:
            bucket["skipped"] += 1
        else:
            bucket["passed"] += 1
    for bucket in counts.values():
        bucket["files"] = sorted(bucket["files"])
    return {"exit_code": completed.returncode, "categories": counts, "failed": failed}


def main() -> int:
    tests = run_tests()
    golden = run_evaluation()
    record = {
        "finished_at": utcnow(),
        "tests": tests,
        "golden_set": {
            "cases_passed": golden["cases_passed"],
            "cases_run": golden["cases_run"],
            "failed": [item["id"] for item in golden.get("failed") or []],
        },
        "notes": [
            "Offline deterministic tests use the fictional documents and no network.",
            "Mocked provider tests replace HTTP with fixed responses. They check handling, not model quality.",
        ],
    }
    RESULTS_DIR.mkdir(exist_ok=True)
    LATEST_PATH.write_text(json.dumps(record, indent=2), encoding="utf-8")
    for name, bucket in tests["categories"].items():
        print(f"{name}: {bucket['passed']} passed, {bucket['failed']} failed, {bucket['skipped']} skipped")
    print(f"golden set: {golden['cases_passed']}/{golden['cases_run']}")
    for item in tests["failed"]:
        print(f"FAILED {item}")
    return 0 if tests["exit_code"] == 0 and golden["cases_passed"] == golden["cases_run"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
