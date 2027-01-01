"""Transparent, rule-based potential-risk review.

Severity is a review priority. It is not a finding that a contract is lawful or unlawful.
Missing text is reported as an absence, not as a fabricated clause and not as a legal violation.
"""

from __future__ import annotations

import re

from services.citations import build_citation
from services.textutil import content_tokens, is_editorial, is_heading, is_injection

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
        "meaning": "Keyword search did not detect a standard provision. That is a review gap, not proof the provision is absent and not a determination that the contract violates the law.",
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
    "missing_confidentiality": "Confidentiality not detected",
    "unclear_ip": "Unclear intellectual property ownership",
    "unclear_governing_law": "Governing law not detected",
    "unclear_dispute_resolution": "Dispute resolution not detected",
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
    "missing_confidentiality": "Keyword search did not detect a confidentiality obligation. That is a review gap, not proof it is absent and not a legal violation.",
    "unclear_ip": "Ownership of intellectual property was not detected, is one-sided, or is stated inconsistently.",
    "unclear_governing_law": "Keyword search did not detect a governing-law clause. That is not proof it is absent. A reviewer should confirm which law is intended.",
    "unclear_dispute_resolution": "Keyword search did not detect a dispute resolution method. That is not proof it is absent. A reviewer should confirm the intended forum.",
    "conflicting_clauses": "Two operative clauses state different terms for the same matter. Both are quoted. The draft should be reconciled by counsel.",
    "broad_obligations": "The obligation uses very broad wording. Confirm it is limited to the intended risk.",
}


def _lines(chunks: list[dict]) -> list[tuple[str, dict]]:
    lines = []
    for chunk in chunks:
        for raw in chunk["text"].splitlines():
            text = raw.strip()
            if text:
                lines.append((text, chunk))
    return lines


def _operative(lines: list[tuple[str, dict]]) -> list[tuple[str, dict]]:
    """Lines that can state a contract term: not headings, drafting notes, remarks about other clauses, or instructions to an AI."""
    return [(line, chunk) for line, chunk in lines if not (is_heading(line) or is_editorial(line) or is_injection(line))]


def editorial_notes(chunks: list[dict]) -> list[str]:
    return [line for line, _chunk in _lines(chunks) if is_editorial(line) and not is_heading(line)]


def assess_risks(chunks: list[dict], filename: str) -> list[dict]:
    lines = _lines(chunks)
    operative = _operative(lines)
    findings: list[dict] = []

    for line, chunk in operative:
        low = line.lower()
        if UNLIMITED.search(low) and LIABILITY_SUBJECT.search(low):
            _add(findings, "unlimited_liability", "Unlimited liability", "High", line, chunk, filename)
        if re.search(r"\bindemnify\b", low) and re.search(r"any and all|whether or not", low):
            _add(findings, "broad_indemnification", "Broad indemnification", "High", line, chunk, filename)
            if "any and all" in low:
                _add(findings, "broad_obligations", "Excessively broad obligations", "High", line, chunk, filename)
        if DENIED_EXIT.search(low):
            _add(findings, "one_sided_termination", "One-sided termination rights", "High", line, chunk, filename)
        elif "may terminate this agreement immediately without notice" in low or LIMITED_EXIT.search(low):
            _add(findings, "one_sided_termination", "One-sided termination rights", "Medium", line, chunk, filename)
        if RENEWAL.search(low) and not NO_RENEWAL.search(low):
            _add(findings, "automatic_renewal", "Automatic renewal", "Medium", line, chunk, filename)
        if "owned exclusively by the vendor" in low:
            _add(findings, "unclear_ip", "Unclear intellectual property ownership", "High", line, chunk, filename)

    for kind, first, second in conflicts(operative):
        category, severity = CONFLICT_KINDS[kind]
        if category:
            _add(findings, category, TITLES[category], severity, first[0], first[1], filename, related=second)
        _add(findings, "conflicting_clauses", "Conflicting clauses", severity, first[0], first[1], filename, related=second)

    for check in provision_checks(chunks):
        if check["status"] == "not_detected":
            _add_absence(findings, check["category"], TITLES[check["category"]], lines, filename)

    unique: list[dict] = []
    seen: set[tuple[str, str]] = set()
    for finding in findings:
        key = (finding["category"], finding["evidence"])
        if key in seen:
            continue
        seen.add(key)
        unique.append(finding)
    return unique


UNLIMITED = re.compile(
    r"unlimited and is not capped|liability is unlimited|is without limit|without any limit|with no (cap|limit)"
    r"|no limit on|(is|are|shall) not (be )?(capped|limited)"
)
LIABILITY_SUBJECT = re.compile(r"liab|responsib|damage|loss|claim")
DENIED_EXIT = re.compile(r"may not terminate|has no right to (end|terminate|cancel)|(cannot|may not) (end|cancel)")
LIMITED_EXIT = re.compile(r"\b(may|can) (end|terminate|cancel)\b[^.]{0,60}\bonly (if|when|upon|at|after|for)\b")
RENEWAL = re.compile(
    r"automatically renews|renews? automatically|renews? for (further|successive|additional|another)"
    r"|rolls? over|continues? for successive|auto-?renew"
)
NO_RENEWAL = re.compile(r"(does|will|shall) not (automatically )?renew")

# A conflict kind, and the extra category it raises besides `conflicting_clauses`.
CONFLICT_KINDS = {
    "payment": ("ambiguous_payment", "High"),
    "ownership": ("unclear_ip", "High"),
    "termination": (None, "Medium"),
    "deadline": (None, "Medium"),
}

PAYMENT_LINE = re.compile(r"\b(pay|pays|paid|payable|payment|payments|remit|invoices?|due)\b")
WORK = r"(inventions?|work product|deliverables?|materials|results|reports?|memos?|designs?|logos?|creations|intellectual property|copyright)"
OWNER_FIRST = re.compile(r"\bthe ([a-z]+) (?:retains|keeps|owns|shall own|will own)\b([^.]*)")
OWNED_BY = re.compile(
    r"([^.]*)\b(?:owned (?:exclusively |solely )?by|belongs? to|becomes? the (?:sole )?property of|remains? with|transfers? to|vests? in) the ([a-z]+)"
)
DEADLINE = re.compile(r"within [a-z-]+ \((\d+)\) (business days|days|hours|weeks|months)")
ACTOR = re.compile(r"^the ([a-z]+) (?:will|shall|must)\b")


def _payment_timing(low: str) -> frozenset:
    timing = {f"{days}{'b' if business else ''}d" for days, business in re.findall(r"(\d+)\)?\s*(business )?days", low)}
    if re.search(r"\bimmediately\b", low):
        timing.add("immediate")
    if re.search(
        r"\bin advance\b|\b(due|paid|payable|pay|pays)\b(\s+\w+){0,3}\s+(before|prior to|upon signing|on signing|at signing|upon execution)\b"
        r"|\bupfront\b",
        low,
    ):
        timing.add("advance")
    return frozenset(timing)


def _owner(low: str) -> str | None:
    if "no ownership" in low:
        return None
    match = OWNER_FIRST.search(low)
    if match and re.search(WORK, match.group(2)):
        return match.group(1)
    match = OWNED_BY.search(low)
    if match and re.search(WORK, match.group(1)):
        return match.group(2)
    return None


def conflicts(operative: list[tuple[str, dict]]) -> list[tuple[str, tuple[str, dict], tuple[str, dict]]]:
    """Pairs of operative clauses that state incompatible terms. Each side is a quoted contract line."""
    found = []
    payments = [(item, _payment_timing(item[0].lower())) for item in operative
                if PAYMENT_LINE.search(item[0].lower()) and not re.search(r"\bnotice\b|liab|indemn|interest", item[0].lower())]
    payments = [(item, timing) for item, timing in payments if timing]
    for index, (first, timing) in enumerate(payments):
        other = next((item for item, other_timing in payments[index + 1:] if other_timing != timing), None)
        if other:
            found.append(("payment", first, other))
            break

    owners = [(item, _owner(item[0].lower())) for item in operative]
    owners = [(item, owner) for item, owner in owners if owner]
    for index, (first, owner) in enumerate(owners):
        other = next((item for item, other_owner in owners[index + 1:] if other_owner != owner), None)
        if other:
            found.append(("ownership", first, other))
            break

    either = [item for item in operative if re.search(r"\b(either|each) party\b[^.]*\b(terminate|end|cancel)\b", item[0].lower())
              and "notice" in item[0].lower() and not re.search(r"breach|cause|cure", item[0].lower())]
    at_will = [item for item in operative if re.search(
        r"\bmay (terminate|end|cancel)\b[^.]*\b(immediately|at any time)\b[^.]*\b(for convenience|without notice|without cause)", item[0].lower())]
    if either and at_will:
        found.append(("termination", at_will[0], either[0]))

    deadlines = []
    for item in operative:
        low = item[0].lower()
        actor, due = ACTOR.search(low), DEADLINE.search(low)
        if actor and due and not PAYMENT_LINE.search(low):
            words = {token for token in content_tokens(low) if not token.isdigit()} - {"business", "day", "hour", "week", "month"}
            deadlines.append((item, actor.group(1), due.groups(), words))
    for index, (first, actor, due, words) in enumerate(deadlines):
        other = next(
            (entry[0] for entry in deadlines[index + 1:] if entry[1] == actor and entry[2] != due and len(words & entry[3]) >= 3),
            None,
        )
        if other:
            found.append(("deadline", first, other))
            break
    return found


# Strong wording detects a provision. Related wording alone makes the check uncertain, never "not detected".
PROVISIONS = {
    "missing_confidentiality": (
        "Confidentiality",
        re.compile(
            r"confidential|non-?public (business )?information|proprietary information|trade secrets?|keep [^.]{0,80}\bsecret\b"
            r"|commercially sensitive|duty of (secrecy|confidence)|in confidence|(will|shall|must) not (share|reveal|disclose|divulge)"
        ),
        re.compile(r"secre|private|privacy|disclos|sensitive|\bshare\b|reveal|proprietary"),
    ),
    "unclear_governing_law": (
        "Governing law",
        re.compile(
            r"governing law|governed by the laws?|subject to the laws? of|laws? of [^.]{1,60}\b(apply|applies|govern|governs)\b"
            r"|\b[a-z]+ law (applies|governs)"
        ),
        re.compile(r"\blaws?\b|jurisdiction"),
    ),
    "unclear_dispute_resolution": (
        "Dispute resolution",
        re.compile(
            r"dispute resolution|arbitrat|mediation|exclusive jurisdiction|submit to the jurisdiction|\bvenue\b"
            r"|courts? (located |sitting )?(in|of|for)\b|small claims|tribunal|claims? (must|shall|may) be brought"
        ),
        re.compile(r"dispute|disagree|\bclaims?\b|court|negotiat|escalat|expert determination"),
    ),
    "unclear_ip": (
        "Intellectual property ownership",
        re.compile(
            r"intellectual property|work product|inventions|copyright|patent|rights?, title,? and interest"
            r"|(become|becomes|remain|remains) the (sole |exclusive )?property of"
            r"|\bowns?\b[^.]{0,60}\b(results|materials|deliverables|designs?|logo|content)\b"
            r"|\b(results|materials|deliverables|designs?|logo|content)\b[^.]{0,60}\b(owned by|belongs? to)\b"
        ),
        re.compile(r"\bown(s|ed|ership)?\b|\btitle\b|rights? in\b|licen[cs]e|belong"),
    ),
}

CHECK_LABELS = {
    "detected": "Provision detected",
    "not_detected": "Provision not detected",
    "uncertain": "Uncertain — requires review",
}


def provision_checks(chunks: list[dict]) -> list[dict]:
    """Keyword coverage of standard provisions, with a conservative three-way label.

    "Not detected" means no related wording was found at all. It is a review gap, not proof of absence.
    """
    operative = _operative(_lines(chunks))
    checks = []
    for category, (name, strong, related) in PROVISIONS.items():
        hit = next(((line, chunk) for line, chunk in operative if strong.search(line.lower())), None)
        status = "detected"
        if hit is None:
            hit = next(((line, chunk) for line, chunk in operative if related.search(line.lower())), None)
            status = "uncertain" if hit else "not_detected"
        citation = build_citation(hit[1], hit[0]) if hit else None
        checks.append(
            {
                "category": category,
                "provision": name,
                "status": status,
                "label": CHECK_LABELS[status],
                "evidence": hit[0] if hit else None,
                "citation": citation,
                "note": {
                    "detected": "Keyword wording for this provision was found. A person should still read it.",
                    "uncertain": "Related wording was found, but not the usual wording for this provision. A person should decide.",
                    "not_detected": "Keyword search found no wording for this provision. That does not prove it is absent.",
                }[status],
            }
        )
    return checks


def absent_provisions(blob: str) -> list[str]:
    """Categories whose provision was not detected in this text. Kept for callers that pass plain text."""
    chunk = {"id": "text", "document_id": "text", "text": blob, "page_number": None, "paragraph_number": None, "section_label": None}
    return [check["category"] for check in provision_checks([chunk]) if check["status"] == "not_detected"]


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


def _add(findings, category, title, severity, evidence, chunk, filename, evidence_type="quote", related=None) -> None:
    citation = build_citation(chunk, evidence)
    if citation is None:
        return
    finding = _finding(category, title, severity, evidence, evidence_type, citation)
    if related is not None:
        other = build_citation(related[1], related[0])
        if other is not None:
            finding["related_citations"] = [other]
    findings.append(finding)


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
    citation["note"] = "Keyword search found no wording for this provision. That does not prove it is absent."
    evidence = EXPLANATIONS[category]
    finding = _finding(category, title, "Low", evidence, "absence", citation)
    finding["detection_label"] = CHECK_LABELS["not_detected"]
    findings.append(finding)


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
