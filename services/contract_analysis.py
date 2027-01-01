"""Rule-based contract fields, with an optional verified cloud review.

The cloud review returns a summary, clause fields, and potential risks in one structured
call. Each item is kept only when its excerpt is real text from the chunk it names.
"""

from __future__ import annotations

import json
import re
from typing import Callable, Literal

from pydantic import BaseModel, ValidationError

from prompts.contract_review import build_contract_review_prompt, contract_review_schema
from services import observability
from services.ai_session import legacy_route
from services.citations import build_citation
from services.errors import GatewayError
from services.failures import describe
from services.retrieval import operative_sentences, parsed_json, reports_conflict, unsupported_content
from services.risk_engine import ABSENCE_CATEGORIES, ABSENCE_FIELDS, ai_finding, provision_checks
from services.textutil import normalize_space

FieldMatcher = Callable[[str], bool]

PLACEHOLDER_VALUE = re.compile(r"^\s*(n/?a|none|unknown)\s*$|not (specified|stated|found|mentioned|provided|addressed)", re.IGNORECASE)


class AIField(BaseModel):
    key: str
    status: str
    value: str | None = None
    chunk_id: str | None = None
    excerpt: str | None = None


class AICited(BaseModel):
    chunk_id: str
    excerpt: str


class AISummaryPoint(BaseModel):
    point: str
    citations: list[AICited] = []


class AIRisk(BaseModel):
    category: str
    kind: Literal["detected_risk", "missing_provision"]
    severity: Literal["High", "Medium", "Low"]
    rationale: str = ""
    chunk_id: str | None = None
    excerpt: str | None = None


class AIContractReview(BaseModel):
    summary: list[AISummaryPoint] = []
    fields: list[AIField] = []
    risks: list[AIRisk] = []


FIELD_SPECS: list[tuple[str, str, FieldMatcher]] = [
    ("contract_title", "Contract title", lambda line: line.lower().startswith("contract title:")),
    ("contract_type", "Contract type", lambda line: line.lower().startswith("contract type:")),
    ("parties", "Contracting parties", lambda line: line.lower().startswith("contracting parties:")),
    ("effective_date", "Effective date", lambda line: line.lower().startswith("effective date:")),
    ("expiry_date", "Expiry date", lambda line: line.lower().startswith("expiry date:")),
    ("duration", "Contract duration", lambda line: line.lower().startswith("contract duration:")),
    (
        "payment_terms",
        "Payment terms",
        lambda line: "payment terms" in line.lower() or line.lower().startswith("all fees are due immediately"),
    ),
    ("notice_period", "Notice period", lambda line: line.lower().startswith("the notice period")),
    ("termination", "Termination conditions", lambda line: "terminat" in line.lower()),
    ("confidentiality", "Confidentiality obligations", lambda line: "confidentiality obligations" in line.lower()),
    ("liability", "Liability provisions", lambda line: "liability" in line.lower()),
    ("indemnification", "Indemnification", lambda line: "indemnif" in line.lower()),
    (
        "intellectual_property",
        "Intellectual property ownership",
        lambda line: any(word in line.lower() for word in ("intellectual property", "work product", "inventions")),
    ),
    ("governing_law", "Governing law", lambda line: "governing law" in line.lower()),
    ("dispute_resolution", "Dispute resolution", lambda line: "dispute resolution" in line.lower()),
    ("renewal", "Renewal conditions", lambda line: "renewal conditions" in line.lower() or "automatically renew" in line.lower()),
    (
        "obligations",
        "Key contractual obligations",
        lambda line: line.lower().startswith("key contractual obligations")
        or line.lower().startswith("the employee shall perform")
        or line.lower().startswith("the vendor shall provide"),
    ),
]


def analyze_contract(chunks: list[dict], filename: str, settings=None, gateway=None, route=None) -> dict:
    """Return the field analysis. A verified cloud run adds `summary` and `ai_risks`."""
    ruled = rule_analysis(chunks, filename)
    if route is None:
        route = legacy_route(settings, gateway)
    if settings is None or not route.enabled or route.generator is None:
        return ruled
    try:
        verified = verified_ai_review(chunks, filename, settings, route.generator)
    except GatewayError as exc:
        verified = None
        reason, failure = str(exc), describe(exc)
    else:
        reason = "The model output could not be verified against the document."
        failure = describe(GatewayError(reason, "invalid_output"))
    if verified is None:
        # Never switch to another provider. The rule result is labeled with the reason.
        observability.record(
            {"operation": "fallback", "status": "fallback", "error": reason, "error_kind": failure["kind"], "provider": route.provider}
        )
        ruled["mode"] = "rule_based_fallback"
        ruled["fallback_reason"] = reason
        ruled["failure"] = failure
        ruled["generation_provider"] = route.provider
        ruled["requested_model"] = route.requested_model
        return ruled
    verified["key_source"] = route.key_source
    return verified


def verified_ai_review(chunks: list[dict], filename: str, settings, gateway) -> dict | None:
    keys = [key for key, _label, _matcher in FIELD_SPECS]
    generation = gateway.generate(
        build_contract_review_prompt(chunks, keys),
        schema=contract_review_schema(keys),
        operation="generate_contract_review",
    )
    try:
        parsed = AIContractReview.model_validate_json(parsed_json(generation.text))
    except (ValidationError, json.JSONDecodeError):
        return None
    by_id = {chunk["id"]: chunk for chunk in chunks}
    rejected: list[dict] = []

    summary = []
    for item in parsed.summary:
        citations = [_cite(by_id, cited.chunk_id, cited.excerpt) for cited in item.citations]
        if not citations or any(citation is None for citation in citations):
            rejected.append({"part": "summary", "reason": "excerpt not found in the cited chunk"})
            continue
        problem = unsupported_content(item.point, citations)
        if problem:
            rejected.append({"part": "summary", "reason": problem})
            continue
        if reports_conflict(item.point) and len(operative_sentences(citations)) < 2:
            rejected.append({"part": "summary", "reason": "reports a conflict but quotes the clause for only one side"})
            continue
        summary.append({"point": item.point.strip(), "citations": citations})

    returned = {field.key: field for field in parsed.fields}
    fields = []
    for key, label, _matcher in FIELD_SPECS:
        incoming = returned.get(key)
        citation = None
        if incoming and incoming.status == "extracted" and incoming.value and not PLACEHOLDER_VALUE.search(incoming.value):
            citation = _cite(by_id, incoming.chunk_id, incoming.excerpt)
            problem = "excerpt not found in the cited chunk" if citation is None else unsupported_content(incoming.value, [citation])
            if problem:
                citation = None
                rejected.append({"part": f"field:{key}", "reason": problem})
        if citation:
            fields.append(
                {
                    "key": key,
                    "label": label,
                    "value": incoming.value.strip(),
                    "status": "extracted",
                    "review_required": True,
                    "excerpts": [citation],
                }
            )
        else:
            fields.append(_empty_field(key, label))

    missing = {check["category"] for check in provision_checks(chunks) if check["status"] == "not_detected"}
    extracted = {field["key"]: field for field in fields if field["status"] == "extracted"}
    # A verified quote of a provision contradicts any claim that the provision is missing.
    resolved = {
        category: extracted[key]["excerpts"][0]
        for category, key in ABSENCE_FIELDS.items()
        if key in extracted
    }
    ai_risks = []
    for item in parsed.risks:
        rationale = item.rationale.strip() or None
        if item.kind == "missing_provision":
            if item.category not in ABSENCE_CATEGORIES:
                rejected.append({"part": f"risk:{item.category}", "reason": "not a provision that can be missing"})
                continue
            if item.category in resolved:
                rejected.append({"part": f"risk:{item.category}", "reason": "claimed missing, but a verified quote of it was extracted"})
                continue
            if item.category not in missing:
                rejected.append({"part": f"risk:{item.category}", "reason": "claimed missing, but matching wording exists"})
                continue
            citation = {
                "chunk_id": None,
                "document_id": chunks[0]["document_id"] if chunks else None,
                "filename": filename,
                "excerpt": "",
                "page": None,
                "paragraph": None,
                "section": None,
                "location": "Whole document",
                "note": "The model and keyword search found no wording for this provision. That does not prove it is absent.",
            }
            ai_risks.append(ai_finding(item.category, "Low", "absence", citation, _clean_rationale(rationale, [])))
            continue
        citation = _cite(by_id, item.chunk_id, item.excerpt)
        if citation is None:
            rejected.append({"part": f"risk:{item.category}", "reason": "excerpt not found in the cited chunk"})
            continue
        ai_risks.append(
            ai_finding(item.category, item.severity, "quote", citation, _clean_rationale(rationale, [citation]))
        )

    if not summary and not any(field["status"] == "extracted" for field in fields):
        return None
    return {
        "document_filename": filename,
        "mode": "cloud_ai",
        "fallback_reason": None,
        "generation_provider": getattr(generation, "provider", None) or getattr(gateway, "provider", None),
        "requested_model": getattr(generation, "requested_model", None),
        "generation_model": generation.model_version or getattr(generation, "requested_model", None) or settings.gemini_model,
        "summary": summary,
        "fields": fields,
        "ai_risks": ai_risks,
        "resolved_absences": resolved,
        "rejected_items": rejected,
        "rejected_count": len(rejected),
        "limitations": (
            "Cloud output was kept only where each excerpt matched the cited chunk. "
            "Unverified fields are marked not found. Human legal review is required."
        ),
        "input_tokens": generation.input_tokens,
        "output_tokens": generation.output_tokens,
    }


def _cite(by_id: dict, chunk_id: str | None, excerpt: str | None) -> dict | None:
    if not chunk_id or not excerpt or chunk_id not in by_id:
        return None
    if normalize_space(excerpt) not in normalize_space(by_id[chunk_id]["text"]):
        return None
    return build_citation(by_id[chunk_id], excerpt)


def _clean_rationale(rationale: str | None, citations: list[dict]) -> str | None:
    if not rationale:
        return None
    if citations and unsupported_content(rationale, citations):
        return None
    if not citations and unsupported_content(rationale, [{"excerpt": "", "location": ""}]):
        return None
    return rationale


def rule_analysis(chunks: list[dict], filename: str) -> dict:
    lines = _lines(chunks)
    fields = []
    for key, label, matcher in FIELD_SPECS:
        hits = [
            (line, chunk)
            for line, chunk in lines
            if not line.lower().startswith("section ") and matcher(line)
        ]
        fields.append(_field_from_hits(key, label, hits, filename))
    return {
        "document_filename": filename,
        "mode": "rule_based",
        "fallback_reason": None,
        "fields": fields,
        "limitations": "Rule-based extraction quotes matching lines. It is not an LLM summary and it is not legal advice.",
    }


def _lines(chunks: list[dict]) -> list[tuple[str, dict]]:
    rows = []
    for chunk in chunks:
        for line in chunk["text"].splitlines():
            text = line.strip()
            if text:
                rows.append((text, chunk))
    return rows


def _field_from_hits(key: str, label: str, hits: list[tuple[str, dict]], filename: str) -> dict:
    if not hits:
        return _empty_field(key, label)
    excerpts = []
    values = []
    seen: set[str] = set()
    for line, chunk in hits:
        if normalize_space(line) in seen:
            continue
        seen.add(normalize_space(line))
        citation = build_citation(chunk, line)
        if citation is None:
            continue
        excerpts.append(citation)
        values.append(_value_from(line))
        if len(excerpts) == 4:
            break
    if not excerpts:
        return _empty_field(key, label)
    return {
        "key": key,
        "label": label,
        "value": " | ".join(values),
        "status": "extracted",
        "review_required": True,
        "excerpts": excerpts,
    }


def _empty_field(key: str, label: str) -> dict:
    return {
        "key": key,
        "label": label,
        "value": None,
        "status": "not_found",
        "review_required": True,
        "excerpts": [],
    }


def _value_from(line: str) -> str:
    if ":" in line:
        left, right = line.split(":", 1)
        if len(left.split()) <= 8 and right.strip():
            return right.strip().rstrip(".")
    return line.strip().rstrip(".")


def dumps_field(field: dict) -> str:
    return json.dumps(field)
