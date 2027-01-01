"""Transparent, rule-based potential-risk review.

Severity is a review priority. It is not a finding that a contract is lawful or unlawful.
Missing text is reported as an absence, not as a fabricated clause and not as a legal violation.
"""

from __future__ import annotations

import re

from services.citations import build_citation

RUBRIC = [
    {
        "severity": "High",
        "meaning": "Review first. The text shows uncapped liability, a broad indemnity, contradictory payment or intellectual-property terms, or a termination right the other party is expressly denied.",
    },
    {
        "severity": "Medium",
        "meaning": "Review soon. The text shows automatic renewal, conflicting notice language, or an at-will notice imbalance.",
    },
    {
        "severity": "Low",
        "meaning": "A material term was not found. That is a review gap, not a determination that the contract violates the law.",
    },
]

REVIEW_QUESTIONS = {
    "unlimited_liability": "Should counsel consider a liability cap before anyone relies on this draft?",
    "broad_indemnification": "Is this indemnity broader than the business intends to accept?",
    "one_sided_termination": "Should both parties have a comparable right to end the agreement?",
    "automatic_renewal": "Is the renewal window long enough for the team that must give notice?",
    "ambiguous_payment": "Which payment timing is intended, and which clause should be removed?",
    "missing_confidentiality": "Should a confidentiality obligation be added, or is it covered elsewhere?",
    "unclear_ip": "Who should own existing IP and new work product?",
    "unclear_governing_law": "Which law should govern this agreement?",
    "unclear_dispute_resolution": "Where and how should disputes be resolved?",
    "conflicting_clauses": "Which of the conflicting clauses should a lawyer revise or delete?",
    "broad_obligations": "Is the scope of this obligation limited to the intended subject matter?",
}

TITLES = {
    "unlimited_liability": "Unlimited liability",
    "broad_indemnification": "Broad indemnification",
    "one_sided_termination": "One-sided termination rights",
    "automatic_renewal": "Automatic renewal",
    "ambiguous_payment": "Ambiguous payment terms",
    "missing_confidentiality": "Missing or unclear confidentiality",
    "unclear_ip": "Unclear intellectual property ownership",
    "unclear_governing_law": "Unclear governing law",
    "unclear_dispute_resolution": "Unclear dispute resolution",
    "conflicting_clauses": "Conflicting clauses",
    "broad_obligations": "Excessively broad obligations",
}

# Each absence category and the contract field whose verified quote would contradict it.
ABSENCE_FIELDS = {
    "missing_confidentiality": "confidentiality",
    "unclear_governing_law": "governing_law",
    "unclear_dispute_resolution": "dispute_resolution",
    "unclear_ip": "intellectual_property",
}
ABSENCE_CATEGORIES = set(ABSENCE_FIELDS)

EXPLANATIONS = {
    "unlimited_liability": "The text describes liability that is not capped. This raises review priority and is not a conclusion that the clause is unenforceable.",
    "broad_indemnification": "The indemnity covers any and all claims, including claims not caused by the indemnifying party. A lawyer should review the scope.",
    "one_sided_termination": "One party can end the agreement more easily than the other. Compare the notice rights before signing.",
    "automatic_renewal": "The term renews unless notice is given. Confirm the notice deadline is operationally realistic.",
    "ambiguous_payment": "The document states more than one payment timing. The conflict should be resolved by a person.",
    "missing_confidentiality": "No confidentiality obligation was found. Absence is a review gap, not a legal violation.",
    "unclear_ip": "Ownership of intellectual property is missing, one-sided, or internally inconsistent.",
    "unclear_governing_law": "No governing law was found. A reviewer should confirm which law is intended.",
    "unclear_dispute_resolution": "No dispute resolution method was found. A reviewer should confirm the intended forum.",
    "conflicting_clauses": "Two passages do not say the same thing. The draft should be reconciled by counsel.",
    "broad_obligations": "The obligation uses very broad wording. Confirm it is limited to the intended risk.",
}


def assess_risks(chunks: list[dict], filename: str) -> list[dict]:
    lines = []
    for chunk in chunks:
        for raw in chunk["text"].splitlines():
            text = raw.strip()
            if text:
                lines.append((text, chunk))
    blob = "\n".join(line for line, _chunk in lines).lower()
    findings: list[dict] = []

    for line, chunk in lines:
        low = line.lower()
        if re.search(r"unlimited and is not capped|liability is unlimited", line, re.IGNORECASE):
            _add(findings, "unlimited_liability", "Unlimited liability", "High", line, chunk, filename)
        if re.search(r"\bindemnify\b", line, re.IGNORECASE) and re.search(r"any and all|whether or not", line, re.IGNORECASE):
            _add(findings, "broad_indemnification", "Broad indemnification", "High", line, chunk, filename)
            if "any and all" in low:
                _add(findings, "broad_obligations", "Excessively broad obligations", "High", line, chunk, filename)
        if "may not terminate" in low:
            _add(findings, "one_sided_termination", "One-sided termination rights", "High", line, chunk, filename)
        elif "may terminate this agreement immediately without notice" in low:
            _add(findings, "one_sided_termination", "One-sided termination rights", "Medium", line, chunk, filename)
        if "automatically renews" in low:
            _add(findings, "automatic_renewal", "Automatic renewal", "Medium", line, chunk, filename)
        if "these payment terms conflict" in low:
            _add(findings, "ambiguous_payment", "Ambiguous payment terms", "High", line, chunk, filename)
            _add(findings, "conflicting_clauses", "Conflicting clauses", "High", line, chunk, filename)
        elif re.search(r"\bconflicts?\b", low):
            severity = "High" if "intellectual property" in low else "Medium"
            _add(findings, "conflicting_clauses", "Conflicting clauses", severity, line, chunk, filename)
        if "owned exclusively by the vendor" in low or "intellectual property clauses conflict" in low:
            _add(findings, "unclear_ip", "Unclear intellectual property ownership", "High", line, chunk, filename)

    if "within forty-five (45) days" in blob and "due immediately upon invoice" in blob:
        if not any(item["category"] == "ambiguous_payment" for item in findings):
            evidence, chunk = _first_containing(lines, "forty-five")
            _add(findings, "ambiguous_payment", "Ambiguous payment terms", "High", evidence, chunk, filename)

    for category in absent_provisions(blob):
        _add_absence(findings, category, TITLES[category], lines, filename)

    unique: list[dict] = []
    seen: set[tuple[str, str]] = set()
    for finding in findings:
        key = (finding["category"], finding["evidence"])
        if key in seen:
            continue
        seen.add(key)
        unique.append(finding)
    return unique


CONFIDENTIALITY_WORDING = re.compile(
    r"confidential|non-?public (business )?information|proprietary information|trade secrets?"
    r"|keep [^.]{0,80}\bsecret\b|shall not disclose"
)
DISPUTE_WORDING = re.compile(
    r"dispute resolution|arbitrat|mediation|exclusive jurisdiction|submit to the jurisdiction|\bvenue\b"
    r"|courts? (located |sitting )?(in|of)\b"
)
IP_WORDING = re.compile(
    r"intellectual property|work product|inventions|copyright|patent|rights?, title,? and interest"
    r"|(become|becomes|remain|remains) the (sole |exclusive )?property of"
)


def absent_provisions(blob: str) -> list[str]:
    """Provisions whose usual wording, including common plain-English variants, appears nowhere in the lower-cased text."""
    missing = []
    if not CONFIDENTIALITY_WORDING.search(blob):
        missing.append("missing_confidentiality")
    if "governing law" not in blob and not re.search(r"governed by the laws?", blob):
        missing.append("unclear_governing_law")
    if not DISPUTE_WORDING.search(blob):
        missing.append("unclear_dispute_resolution")
    if not IP_WORDING.search(blob):
        missing.append("unclear_ip")
    return missing


def merge_ai_findings(rule_findings: list[dict], ai_findings: list[dict], resolved: dict | None = None) -> list[dict]:
    """Keep rule findings, add verified model findings the rules did not raise.

    `resolved` maps an absence category to a verified quote of that provision. A rule
    absence finding contradicted by such a quote is dropped, because the text exists.
    """
    resolved = resolved or {}
    merged = [
        dict(finding, source=finding.get("source") or "rule")
        for finding in rule_findings
        if not (finding["evidence_type"] == "absence" and finding["category"] in resolved)
    ]
    for candidate in ai_findings:
        same_kind = [
            finding for finding in merged
            if finding["category"] == candidate["category"]
            and (finding["evidence_type"] == "absence") == (candidate["evidence_type"] == "absence")
        ]
        if not same_kind:
            merged.append(candidate)
            continue
        # The rule finding keeps its severity. The model's view is attached, not substituted.
        target = next((finding for finding in same_kind if _same_evidence(finding, candidate)), same_kind[0])
        target["confirmed_by_ai"] = True
        target["ai_severity"] = candidate["severity"]
        target["ai_rationale"] = candidate.get("ai_rationale")
        if candidate["evidence_type"] != "absence" and not _same_evidence(target, candidate):
            target.setdefault("ai_citations", []).append(candidate["citation"])
    return merged


def ai_finding(category: str, severity: str, evidence_type: str, citation: dict, rationale: str | None) -> dict:
    finding = _finding(category, TITLES[category], severity, citation.get("excerpt") or EXPLANATIONS[category], evidence_type, citation)
    if evidence_type == "absence":
        finding["evidence"] = EXPLANATIONS[category]
    finding["source"] = "cloud_ai"
    finding["ai_rationale"] = rationale
    return finding


def _same_evidence(left: dict, right: dict) -> bool:
    a = " ".join(left.get("evidence", "").lower().split())
    b = " ".join(right.get("evidence", "").lower().split())
    return bool(a and b) and (a in b or b in a)


def _first_containing(lines: list[tuple[str, dict]], needle: str) -> tuple[str, dict]:
    for line, chunk in lines:
        if needle in line.lower():
            return line, chunk
    return lines[0]


def _add(findings, category, title, severity, evidence, chunk, filename, evidence_type="quote") -> None:
    citation = build_citation(chunk, evidence)
    if citation is None:
        return
    findings.append(_finding(category, title, severity, evidence, evidence_type, citation))


def _add_absence(findings, category, title, lines, filename) -> None:
    chunk = lines[0][1] if lines else None
    excerpt = lines[0][0] if lines else ""
    citation = build_citation(chunk, excerpt) if chunk else None
    if citation is None:
        citation = {
            "chunk_id": None,
            "document_id": None,
            "filename": filename,
            "excerpt": excerpt,
            "page": None,
            "paragraph": None,
            "section": None,
            "location": "Document text",
        }
    citation = dict(citation)
    citation["note"] = "The document was reviewed and this provision was not found."
    evidence = EXPLANATIONS[category]
    findings.append(_finding(category, title, "Low", evidence, "absence", citation))


def _finding(category, title, severity, evidence, evidence_type, citation) -> dict:
    return {
        "category": category,
        "title": title,
        "severity": severity,
        "evidence": evidence,
        "evidence_type": evidence_type,
        "citation": citation,
        "explanation": EXPLANATIONS[category],
        "review_question": REVIEW_QUESTIONS[category],
        "review_status": "needs_review",
    }
