"""Contract summary and potential-risk routes."""

import uuid

from fastapi import APIRouter, Depends

from routes.deps import get_ctx, get_route
from services import observability
from services.chat_service import clean_id
from services.contract_analysis import analyze_contract
from services.errors import DocumentNotFound
from services.risk_engine import RUBRIC, assess_risks, editorial_notes, merge_ai_findings, provision_checks

router = APIRouter(prefix="/api/documents", tags=["contracts"])


@router.post("/{document_id}/analyze")
def analyze_document(document_id: str, ctx=Depends(get_ctx), route=Depends(get_route)):
    document, chunks = _load(ctx, document_id)
    return analysis_payload(ctx, document, chunks, route)


def analysis_payload(ctx, document: dict, chunks: list[dict], route) -> dict:
    with observability.collect() as events:
        analysis = analyze_contract(chunks, document["filename"], ctx.settings, ctx.gateway, route=route)
    ai_risks = analysis.pop("ai_risks", [])
    resolved = analysis.get("resolved_absences") or {}
    rule_findings = assess_risks(chunks, document["filename"])
    findings = merge_ai_findings(rule_findings, ai_risks, resolved)
    stored = False
    if ctx.settings.mode == "local" and ctx.repo.writes_enabled:
        ctx.repo.replace_analysis(document["id"], analysis, analysis["mode"])
        ctx.repo.replace_risks(document["id"], findings)
        ctx.repo.add_ai_events(events, source="analysis", request_id=str(uuid.uuid4()), document_id=document["id"])
        stored = True
    return {
        "document_id": document["id"],
        "stored": stored,
        "analysis": analysis,
        "risks": _risk_payload(document["id"], findings, stored, analysis, rule_findings, chunks),
        "ai_usage": observability.summarize(events),
        "ai_calls": observability.public_events(events),
    }


@router.get("/{document_id}/risks")
def get_risks(document_id: str, ctx=Depends(get_ctx)):
    document, chunks = _load(ctx, document_id)
    return risk_payload(ctx, document, chunks)


def risk_payload(ctx, document: dict, chunks: list[dict]) -> dict:
    rule_findings = assess_risks(chunks, document["filename"])
    if ctx.settings.mode == "local" and ctx.repo.writes_enabled:
        stored = ctx.repo.list_risks(document["id"])
        if stored:
            analysis = ctx.repo.get_analysis(document["id"])
            return _risk_payload(document["id"], stored, True, analysis, rule_findings, chunks)
    return _risk_payload(document["id"], rule_findings, False, None, rule_findings, chunks)


def _load(ctx, document_id: str):
    document_id = clean_id(document_id)
    document = ctx.repo.get_document(document_id)
    if document is None:
        raise DocumentNotFound()
    return document, ctx.repo.get_chunks(document_id)


def _risk_payload(
    document_id: str, findings: list[dict], stored: bool, analysis: dict | None, rule_findings: list[dict], chunks: list[dict]
) -> dict:
    cloud = bool(analysis) and analysis.get("mode") == "cloud_ai"
    resolved = (analysis or {}).get("resolved_absences") or {} if cloud else {}
    return {
        "document_id": document_id,
        "stored": stored,
        "mode": "rule_based+cloud_ai" if cloud else "rule_based",
        "rubric": RUBRIC,
        "findings": findings,
        "detected_risks": sum(1 for item in findings if item["evidence_type"] != "absence"),
        "missing_provisions": sum(1 for item in findings if item["evidence_type"] == "absence"),
        "resolved_absences": [
            {"category": item["category"], "title": item["title"], "citation": resolved[item["category"]]}
            for item in rule_findings
            if item["evidence_type"] == "absence" and item["category"] in resolved
        ],
        "provision_checks": provision_checks(chunks),
        "editorial_notes": editorial_notes(chunks),
        "limitations": (
            "Severity is a review priority, not a legal conclusion. "
            "A provision marked not detected is a review gap found by keyword search, not proof that it is absent. "
            "Jurisavya AI does not label a contract as legally safe or unsafe. Human legal review is required."
        ),
    }
