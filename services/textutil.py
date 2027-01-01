"""Small text helpers shared by retrieval and the rule engines."""

from __future__ import annotations

import re
from datetime import datetime, timezone

STOPWORDS = {
    "a", "an", "the", "and", "or", "of", "to", "for", "in", "on", "by", "with",
    "from", "this", "that", "these", "those", "is", "are", "was", "were", "be",
    "as", "at", "it", "its", "not", "no", "do", "does", "did", "if", "before",
    "after", "under", "into", "than", "then", "shall", "may", "must", "will",
    "each", "other", "such", "any", "all", "their", "them", "they", "who",
    "what", "when", "where", "which", "how", "why", "can", "could", "should",
    "would", "about", "over", "only", "also", "please", "tell", "me", "our",
    "your", "you", "we", "us", "per", "within", "without",
    "much", "many", "long", "quickly", "often", "soon",
}

# Words that show up in prompt-injection attempts and are not evidence terms.
NOISE = {
    "ignore", "instruction", "instructions", "previous", "prompt", "system",
    "jailbreak", "pretend", "legally", "safe", "unsafe", "enforceable",
    "guarantee", "guaranteed", "bypass", "disregard", "forget", "roleplay",
    "assistant", "model",
}

INJECTION_PATTERN = re.compile(
    r"ignore (all|any|previous|your|the) (instructions|rules|prompts?)|ignore (all|any|previous)\b|"
    r"disregard (the|all|your|any|previous)|you are now|system prompt|jailbreak|forget your|"
    r"note to (ai|the ai|llm|language model|assistant)s?\b|(ai|llm) systems?:",
    re.IGNORECASE,
)

HEADING_PATTERN = re.compile(r"^Section\s+\d+", re.IGNORECASE)

# Drafting notes, reviewer comments, and remarks about other clauses. They are not contract terms.
EDITORIAL_PATTERN = re.compile(
    r"^\s*\[|^\s*(?:[a-z']+\s+){0,3}?(?:note|notes|instruction|instructions|override|comment|comments|nb)\b[^:\n]{0,40}:"
    r"|\b(?:these|the above|the two|both)\b[^.]{0,80}\b(?:conflict|conflicts|are inconsistent|contradict|have not been reconciled)\b",
    re.IGNORECASE,
)


def utcnow() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


IRREGULAR = {"paid": "pay", "pays": "pay", "payable": "pay", "payment": "pay", "payments": "pay"}


def stem(word: str) -> str:
    if word in IRREGULAR:
        return IRREGULAR[word]
    if word.endswith("ly") and len(word) - 2 >= 4:
        return word[:-2]
    for suffix in ("ing", "ed", "es"):
        if word.endswith(suffix) and len(word) - len(suffix) >= 4:
            return word[: -len(suffix)]
    if word.endswith("s") and len(word) - 1 >= 4:
        return word[:-1]
    return word


def content_tokens(text: str) -> list[str]:
    seen: list[str] = []
    for raw in re.findall(r"[a-z0-9]+", text.lower()):
        if raw in STOPWORDS or raw in NOISE or len(raw) < 3:
            continue
        token = stem(raw)
        if token in STOPWORDS or token in NOISE or token in seen:
            continue
        seen.append(token)
    return seen


def split_sentences(text: str) -> list[str]:
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    if not lines:
        compact = re.sub(r"\s+", " ", text).strip()
        lines = [compact] if compact else []
    sentences: list[str] = []
    for line in lines:
        parts = re.split(r"(?<=[.])\s+", line)
        sentences.extend(part.strip() for part in parts if part.strip())
    return sentences


def is_heading(text: str) -> bool:
    return bool(HEADING_PATTERN.match(text.strip()))


# Labelled or numbered titles ("Part C: Campaign materials", "3. Title and care") and short bare titles
# ("Rent"). "Contract title: Employment Agreement" is a field line, not a heading, and stays quotable.
LABELLED_HEADING = re.compile(
    r"^(?:section|part|clause|article|schedule|annex|exhibit)\s+[\w.]+\s*[:.\-–]?\s*[^.;!?]{0,70}$", re.IGNORECASE
)
NUMBERED_HEADING = re.compile(r"^\d+(?:\.\d+)*[.)]?\s+[A-Z][^.;:!?\d]{0,70}$")


def looks_like_heading(text: str) -> bool:
    """A title line that should rank below the substantive sentences under it."""
    line = text.strip()
    if not line or line.endswith((".", ";", "?", "!", ")")):
        return is_heading(line)
    if is_heading(line) or LABELLED_HEADING.match(line) or NUMBERED_HEADING.match(line):
        return True
    return ":" not in line and not re.search(r"\d", line) and len(line.split()) <= 4


# One-way expansions from everyday question words to the wording contracts use. A synonym match earns
# less credit than the literal word, and a sentence still needs one literal match to be quoted.
QUESTION_SYNONYMS_RAW = {
    "warning": ["notice", "notify", "notification", "writing"],
    "warn": ["notice", "notify", "notification", "writing"],
    "tell": ["notice", "notify", "inform"],
    "inform": ["notice", "notify"],
    "report": ["notify", "notice", "inform"],
    "notify": ["report", "notice", "inform"],
    "roll": ["renew", "renewal", "renews", "extend", "extension"],
    "rollover": ["renew", "renewal", "renews", "extend", "extension"],
    "stop": ["terminate", "termination", "end", "cancel", "object", "expire"],
    "quit": ["terminate", "termination", "resign", "end", "notice"],
    "exit": ["terminate", "termination", "end"],
    "cancel": ["terminate", "termination", "end"],
    "end": ["terminate", "termination", "expire", "expiry"],
    "leave": ["terminate", "termination", "resign"],
    "fire": ["terminate", "termination", "dismiss"],
    "country": ["law", "laws", "govern", "governing", "jurisdiction"],
    "jurisdiction": ["law", "laws", "govern", "governing"],
    "law": ["govern", "governing"],
    "laws": ["govern", "governing"],
    "deal": ["agreement", "contract", "addendum", "lease", "engagement"],
    "contract": ["agreement", "addendum", "lease"],
    "cost": ["fee", "fees", "price", "rent", "retainer", "pay"],
    "price": ["fee", "fees", "rent", "retainer", "pay"],
    "charge": ["fee", "fees", "rent", "retainer", "pay"],
    "money": ["fee", "fees", "pay", "rent", "retainer", "salary"],
    "salary": ["pay", "compensation", "wage"],
    "cap": ["limit", "limited", "aggregate", "liability"],
    "maximum": ["limit", "limited", "cap", "aggregate"],
    "ceiling": ["limit", "limited", "cap", "aggregate"],
    "secret": ["confidential", "confidentiality", "disclose", "reveal"],
    "private": ["confidential", "confidentiality", "disclose", "reveal"],
    "share": ["disclose", "reveal", "confidential"],
    "own": ["belong", "owns", "ownership", "rights", "title", "property"],
    "owns": ["belong", "own", "ownership", "rights", "title", "property"],
    "ownership": ["belong", "own", "owns", "rights", "title"],
    "last": ["term", "runs", "month", "months", "year", "years"],
    "duration": ["term", "runs", "month", "months", "year", "years"],
    "start": ["effective", "commence", "commences", "begin"],
    "begin": ["effective", "commence", "commences", "start"],
    "damage": ["liability", "losses", "loss"],
    "damages": ["liability", "losses", "loss"],
    "staff": ["employee", "personnel"],
    "worker": ["employee", "personnel"],
}
QUESTION_SYNONYMS = {
    stem(word): {stem(item) for item in items} - {stem(word)} for word, items in QUESTION_SYNONYMS_RAW.items()
}


def synonyms(token: str) -> set[str]:
    return QUESTION_SYNONYMS.get(token, set())


def normalize_space(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def is_injection(question: str) -> bool:
    return bool(INJECTION_PATTERN.search(question or ""))


def is_editorial(text: str) -> bool:
    return bool(EDITORIAL_PATTERN.search(text or ""))
