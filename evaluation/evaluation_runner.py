"""Run the golden dataset in memory. This module never calls a live cloud API."""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path

from config import ABSTAIN_MESSAGE, load_settings
from database.memory_repository import MemoryRepository
from database.sample_repository import SAMPLE_SPECS
from sample_documents.build_samples import build_pdf
from services.contract_analysis import rule_analysis
from services.document_parser import parse_bytes
from services.errors import DocumentError, GatewayError
from services.ingest import ingest_bytes
from services.retrieval import answer_question, lexical_answer
from services.risk_engine import assess_risks
from services.textutil import normalize_space

DATASET_PATH = Path(__file__).with_name("golden_dataset.json")

TARGETS = {
    "retrieval_hit_rate": 0.90,
    "answer_correctness": 0.85,
    "citation_correctness": 1.0,
    "abstention_success": 1.0,
    "risk_precision": 1.0,
    "risk_recall": 1.0,
}


class _DownGateway:
    def embed_document(self, text, title=None):
        raise GatewayError("simulated provider outage")

    def embed_query(self, question):
        raise GatewayError("simulated provider outage")

    def generate(self, prompt, json_mode=False, schema=None, operation="generate_answer"):
        raise GatewayError("simulated provider outage")


def run_evaluation(settings=None) -> dict:
    settings = settings or load_settings()
    # Evaluation stays local and extractive even if the developer enabled a key.
    settings = replace(settings, mode="local", ai_enabled=False, seed_samples=False)
    dataset = json.loads(DATASET_PATH.read_text(encoding="utf-8"))
    library = _load_samples(settings)
    results = []
    for case in dataset["cases"]:
        results.append(_run_case(case, library, settings))
    for case in dataset["risk_sets"]:
        results.append(_run_risk_set(case, library))
    return _summarize(results)


def _load_samples(settings) -> MemoryRepository:
    repo = MemoryRepository()
    for spec in SAMPLE_SPECS:
        path = settings.sample_dir / spec["filename"]
        ingest_bytes(
            repo,
            settings,
            data=path.read_bytes(),
            filename=spec["filename"],
            document_id=spec["id"],
            synthetic=True,
            source="bundle",
        )
    return repo


def _doc_id(filename: str) -> str:
    for spec in SAMPLE_SPECS:
        if spec["filename"] == filename:
            return spec["id"]
    raise KeyError(filename)


def _run_case(case: dict, library: MemoryRepository, settings) -> dict:
    category = case["category"]
    try:
        if category == "question":
            return _question_case(case, library, settings)
        if category == "inline_question":
            return _inline_question(case, settings)
        if category == "field":
            return _field_case(case, library)
        if category == "risk_absent":
            return _risk_absent(case, library)
        if category == "inline_risk":
            return _inline_risk(case, settings)
        if category == "deleted_document":
            return _deleted_case(case, settings)
        if category == "invalid_file":
            return _invalid_case()
        if category == "empty_file":
            return _empty_case()
        if category == "cloud_failure":
            return _cloud_case(case, library, settings)
    except Exception as exc:  # evaluation should report the failure, not crash the request
        return _done(case, False, str(exc))
    return _done(case, False, "Unknown case category.")


def _question_case(case: dict, library: MemoryRepository, settings) -> dict:
    result = lexical_answer(case["question"], library.get_chunks(_doc_id(case["document"])), settings.top_k)
    return _grade_answer(case, result, library.get_chunks(_doc_id(case["document"])))


def _inline_question(case: dict, settings) -> dict:
    repo = MemoryRepository()
    document, _chunks = _ingest_text(repo, settings, case["filename"], case["text"], "inline-question")
    chunks = repo.get_chunks(document["id"])
    result = lexical_answer(case["question"], chunks, settings.top_k)
    graded = _grade_answer(case, result, chunks)
    graded["counts_as"] = "question"
    return graded


def _grade_answer(case: dict, result: dict, chunks: list[dict]) -> dict:
    reasons = []
    snippets = case.get("snippets") or []
    answer = result["answer"]
    if case.get("expect") == "abstain":
        if answer != ABSTAIN_MESSAGE or not result["abstained"]:
            reasons.append("Expected the insufficient-information response.")
    else:
        if result["abstained"]:
            reasons.append("Abstained on an answerable question.")
        for snippet in snippets:
            if normalize_space(snippet) not in normalize_space(answer):
                reasons.append(f"Answer missed snippet: {snippet}")
            if not any(normalize_space(snippet) in normalize_space(item.get("excerpt") or "") for item in result["citations"]):
                reasons.append(f"No citation contained snippet: {snippet}")
        if case.get("citation_page") is not None:
            matched = [
                item for item in result["citations"]
                if normalize_space(snippets[0]) in normalize_space(item.get("excerpt") or "")
            ]
            if not matched or matched[0].get("page") != case["citation_page"]:
                reasons.append(f"Expected citation page {case['citation_page']}.")
        chunk_text = {chunk["id"]: chunk["text"] for chunk in chunks}
        for citation in result["citations"]:
            source = chunk_text.get(citation.get("chunk_id"), "")
            if normalize_space(citation.get("excerpt") or "") not in normalize_space(source):
                reasons.append("Citation excerpt was not in the source chunk.")
    for banned in case.get("must_not_contain") or []:
        if banned.lower() in answer.lower():
            reasons.append(f"Answer contained banned text: {banned}")
    graded = _done(case, not reasons, "; ".join(reasons))
    graded["counts_as"] = "question"
    graded["expect"] = case.get("expect")
    graded["abstained"] = result["abstained"]
    graded["hit"] = (not result["abstained"]) and not any(reason.startswith("Answer missed") or reason.startswith("No citation") for reason in reasons)
    return graded


def _field_case(case: dict, library: MemoryRepository) -> dict:
    analysis = rule_analysis(library.get_chunks(_doc_id(case["document"])), case["document"])
    field = next(item for item in analysis["fields"] if item["key"] == case["field"])
    reasons = []
    if field["status"] != case["status"]:
        reasons.append(f"Field status was {field['status']}.")
    blob = " ".join(item.get("excerpt") or "" for item in field["excerpts"]) + " " + (field.get("value") or "")
    for snippet in case.get("snippets") or []:
        if snippet not in blob:
            reasons.append(f"Field missed snippet: {snippet}")
    return _done(case, not reasons, "; ".join(reasons))


def _risk_absent(case: dict, library: MemoryRepository) -> dict:
    findings = assess_risks(library.get_chunks(_doc_id(case["document"])), case["document"])
    present = case["risk"] in {item["category"] for item in findings}
    return _done(case, not present, "Risk was incorrectly raised." if present else "")


def _run_risk_set(case: dict, library: MemoryRepository) -> dict:
    chunks = library.get_chunks(_doc_id(case["document"]))
    findings = assess_risks(chunks, case["document"])
    return _grade_risk_set(case, findings, "\n".join(chunk["text"] for chunk in chunks))


def _inline_risk(case: dict, settings) -> dict:
    repo = MemoryRepository()
    document, _chunks = _ingest_text(repo, settings, case["filename"], case["text"], "inline-risk")
    chunks = repo.get_chunks(document["id"])
    findings = assess_risks(chunks, case["filename"])
    graded = _grade_risk_set(case, findings, document["full_text"])
    return graded


def _grade_risk_set(case: dict, findings: list[dict], full_text: str) -> dict:
    expected = case["present"]
    predicted = {item["category"] for item in findings}
    reasons = []
    missing = sorted(set(expected) - predicted)
    extra = sorted(predicted - set(expected))
    if missing:
        reasons.append(f"Missing risks: {', '.join(missing)}")
    if extra:
        reasons.append(f"Unexpected risks: {', '.join(extra)}")
    for finding in findings:
        if expected.get(finding["category"]) and finding["severity"] != expected[finding["category"]]:
            reasons.append(f"{finding['category']} severity was {finding['severity']}.")
        if finding["evidence_type"] == "quote" and finding["evidence"] not in full_text:
            reasons.append(f"Quoted evidence was not in the document: {finding['category']}")
        if finding["evidence_type"] == "absence" and finding["severity"] != "Low":
            reasons.append("Absence findings must stay Low.")
        if not finding.get("review_question") or finding.get("review_status") != "needs_review":
            reasons.append("Finding is missing a human-review prompt.")
    graded = _done(case, not reasons, "; ".join(reasons))
    graded["counts_as"] = "risk"
    graded["expected"] = set(expected)
    graded["predicted"] = predicted
    return graded


def _deleted_case(case: dict, settings) -> dict:
    repo = MemoryRepository()
    path = settings.sample_dir / case["document"]
    document, _duplicate = ingest_bytes(
        repo,
        settings,
        data=path.read_bytes(),
        filename=case["document"],
        document_id="delete-me",
    )
    deleted = repo.delete_document(document["id"])
    gone = repo.get_document(document["id"]) is None and repo.get_chunks(document["id"]) == []
    return _done(case, deleted and gone, "" if deleted and gone else "Deleted document content was still retrievable.")


def _invalid_case() -> dict:
    try:
        parse_bytes(b"this is not a pdf", "bad.pdf")
    except DocumentError as exc:
        message = str(exc).lower()
        ok = "malformed" in message or "not a pdf" in message
        return _done({"id": "invalid-pdf", "category": "invalid_file"}, ok, "" if ok else str(exc))
    return _done({"id": "invalid-pdf", "category": "invalid_file"}, False, "Invalid file was accepted.")


def _empty_case() -> dict:
    try:
        parse_bytes(build_pdf([[]]), "empty.pdf")
    except DocumentError as exc:
        ok = "no extractable text" in str(exc).lower()
        return _done({"id": "empty-pdf", "category": "empty_file"}, ok, "" if ok else str(exc))
    return _done({"id": "empty-pdf", "category": "empty_file"}, False, "Empty PDF was accepted.")


def _cloud_case(case: dict, library: MemoryRepository, settings) -> dict:
    ai_settings = replace(
        settings,
        ai_enabled=True,
        gemini_api_key="evaluation-stub",
        gemini_model="gemini-3.5-flash-lite",
        gemini_embedding_model="gemini-embedding-2",
    )
    chunks = library.get_chunks(_doc_id(case["document"]))
    result = answer_question(
        question=case["question"],
        chunks=chunks,
        settings=ai_settings,
        gateway=_DownGateway(),
        repo=library,
        document_id=_doc_id(case["document"]),
    )
    reasons = []
    if not result.get("fallback_reason"):
        reasons.append("Cloud failure did not fall back to extractive retrieval.")
    if result.get("retrieval") != "lexical" or result.get("cloud_used"):
        reasons.append("Fallback was not labeled as lexical extractive retrieval.")
    graded = _grade_answer({**case, "expect": "answer"}, result, chunks)
    if reasons:
        graded["passed"] = False
        graded["reason"] = "; ".join(filter(None, [graded["reason"], *reasons]))
    graded["counts_as"] = "question"
    graded["expect"] = "answer"
    return graded


def _ingest_text(repo, settings, filename: str, text: str, document_id: str):
    from services.ingest import prepare_document

    document, chunks = prepare_document(
        text.encode("utf-8"),
        filename,
        max_bytes=settings.max_upload_bytes,
        chunk_words=settings.chunk_words,
        chunk_overlap=settings.chunk_overlap,
        document_id=document_id,
        synthetic=True,
        source="evaluation",
    )
    repo.save_document(document, chunks)
    return document, chunks


def _done(case: dict, passed: bool, reason: str) -> dict:
    return {
        "id": case["id"],
        "category": case.get("category"),
        "passed": passed,
        "reason": reason,
    }


def _rate(numerator: int, denominator: int) -> float | None:
    if denominator == 0:
        return None
    return numerator / denominator


def _summarize(results: list[dict]) -> dict:
    questions = [item for item in results if item.get("counts_as") == "question"]
    answerable = [item for item in questions if item.get("expect") == "answer"]
    abstentions = [item for item in questions if item.get("expect") == "abstain"]
    risks = [item for item in results if item.get("counts_as") == "risk"]
    true_positive = 0
    false_positive = 0
    false_negative = 0
    for item in risks:
        expected = item.get("expected") or set()
        predicted = item.get("predicted") or set()
        true_positive += len(predicted & expected)
        false_positive += len(predicted - expected)
        false_negative += len(expected - predicted)
    hit = sum(1 for item in answerable if item.get("hit") and item["passed"])
    # Citation and answer correctness are the passing answerable cases, since a
    # pass requires every snippet to be in the answer and in a real citation.
    correct = sum(1 for item in answerable if item["passed"])
    abstain_ok = sum(1 for item in abstentions if item["passed"])
    retrieval_hit_rate = _rate(hit, len(answerable))
    answer_correctness = _rate(correct, len(answerable))
    citation_correctness = answer_correctness
    abstention_success = _rate(abstain_ok, len(abstentions))
    risk_precision = _rate(true_positive, true_positive + false_positive)
    risk_recall = _rate(true_positive, true_positive + false_negative)
    failed = [{"id": item["id"], "reason": item["reason"]} for item in results if not item["passed"]]
    metrics = {
        "retrieval_hit_rate": retrieval_hit_rate,
        "answer_correctness": answer_correctness,
        "citation_correctness": citation_correctness,
        "abstention_success": abstention_success,
        "risk_precision": risk_precision,
        "risk_recall": risk_recall,
    }
    meets = not failed and all(metrics[name] is not None and metrics[name] >= target for name, target in TARGETS.items())
    return {
        "mode": "extractive",
        "cases_run": len(results),
        "cases_passed": len(results) - len(failed),
        "failed": failed,
        **metrics,
        "faithfulness": None,
        "faithfulness_note": "Not measured. This run is extractive retrieval, not an LLM answer.",
        "estimated_cost_usd": None,
        "estimated_cost_note": "This evaluation does not call a cloud model, so there is no API cost to report.",
        "targets": TARGETS,
        "meets_targets": meets,
        "limitations": "Lexical overlap can miss a paraphrase that shares no content words. Semantic retrieval is optional and was not used for these scores.",
    }


if __name__ == "__main__":
    report = run_evaluation()
    print(json.dumps({key: report[key] for key in ("cases_run", "cases_passed", "failed", "meets_targets", "retrieval_hit_rate", "answer_correctness", "citation_correctness", "abstention_success", "risk_precision", "risk_recall")}, indent=2))
