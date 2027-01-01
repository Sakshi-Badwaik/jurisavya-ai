"""Classify cloud AI failures so people see the right recovery step and reports do not confuse
"the provider could not be reached" with "the model answered badly".

Recovery actions never bypass network controls, never disable certificate checks, and never switch
provider on the user's behalf. They only point the user to choices they make themselves.
"""

from __future__ import annotations

import re

RECOVERY_LABELS = {
    "change_provider": "Change provider",
    "test_connection": "Test connection",
    "continue_extractive": "Continue in extractive mode",
}

# kind: (class, title, what it means, recovery actions)
KINDS = {
    "network_restricted": (
        "connection",
        "Network access restricted",
        "A network device such as a corporate web filter or proxy answered instead of the provider. "
        "The app does not bypass network controls. Use a network that allows the provider, or ask your network administrator.",
        ["change_provider", "continue_extractive", "test_connection"],
    ),
    "tls_interception": (
        "connection",
        "TLS certificate could not be verified",
        "The connection presented a certificate that is not publicly trusted, which usually means HTTPS traffic is being inspected. "
        "Certificate verification stays on. Use a network that allows the provider directly.",
        ["change_provider", "continue_extractive", "test_connection"],
    ),
    "network_unreachable": (
        "connection",
        "Provider unreachable",
        "No connection could be made to the provider. Check the network, or continue without cloud AI.",
        ["test_connection", "change_provider", "continue_extractive"],
    ),
    "timeout": (
        "connection",
        "Provider timed out",
        "The provider did not answer in time. Try again later or continue without cloud AI.",
        ["test_connection", "continue_extractive", "change_provider"],
    ),
    "outage": (
        "connection",
        "Provider outage",
        "The provider reported that it is unavailable or overloaded. This is not a problem with your key.",
        ["test_connection", "change_provider", "continue_extractive"],
    ),
    "auth": (
        "connection",
        "Invalid credentials",
        "The provider rejected the API key. Check the key in AI Model Studio, or the administrator key in .env.",
        ["test_connection", "change_provider", "continue_extractive"],
    ),
    "rate_limit": (
        "connection",
        "Rate limit or quota reached",
        "The provider limited requests from this key. Wait and try again; free tiers have per-minute and daily limits.",
        ["continue_extractive", "test_connection", "change_provider"],
    ),
    "quota": (
        "connection",
        "Quota or credits exhausted",
        "The provider reported no remaining quota or credits. The app never buys credits.",
        ["change_provider", "continue_extractive"],
    ),
    "model_unavailable": (
        "connection",
        "Model unavailable",
        "The selected model is not available from the provider. Choose another free model.",
        ["change_provider", "test_connection", "continue_extractive"],
    ),
    "request_rejected": (
        "connection",
        "Request rejected by the provider",
        "The provider refused the request. The model may not support structured output.",
        ["change_provider", "continue_extractive"],
    ),
    "free_only_blocked": (
        "policy",
        "Blocked by free-only mode",
        "The request or response could not be verified as free, so it was discarded. Free-only mode is not relaxed automatically.",
        ["change_provider", "continue_extractive"],
    ),
    "invalid_output": (
        "quality",
        "Model answer failed verification",
        "The model responded, but its answer failed the citation, grounding, or format checks, so a quoted extract is shown instead.",
        ["continue_extractive", "change_provider"],
    ),
}

# Messages saved before failure kinds existed, matched by their fixed wording.
LEGACY_PATTERNS = [
    ("tls_interception", re.compile(r"certificate", re.I)),
    ("network_restricted", re.compile(r"web page instead of|network filter|proxy", re.I)),
    ("network_unreachable", re.compile(r"could not be reached", re.I)),
    ("timeout", re.compile(r"timed out", re.I)),
    ("auth", re.compile(r"rejected the api key|status 401", re.I)),
    ("quota", re.compile(r"insufficient credits|status 402|quota was exhausted", re.I)),
    ("rate_limit", re.compile(r"rate limit|status 429|quota or rate", re.I)),
    ("model_unavailable", re.compile(r"model is unavailable|status 404|not_found", re.I)),
    ("outage", re.compile(r"no openrouter provider|status 5\d\d|unavailable|overloaded", re.I)),
    ("request_rejected", re.compile(r"rejected the request|refused the request|status 4\d\d", re.I)),
    ("free_only_blocked", re.compile(r"free-only|not verified as free|reported a charge", re.I)),
]

NETWORK_KINDS = {"network_restricted", "tls_interception", "network_unreachable"}


def transport_kind(exc: BaseException) -> str:
    """A connection error is a TLS failure when certificate verification rejected the peer."""
    seen, current = set(), exc
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        if "certificate verify failed" in str(current).lower() or type(current).__name__ == "SSLCertVerificationError":
            return "tls_interception"
        current = current.__cause__ or current.__context__
    return "network_unreachable"


def is_block_page(response) -> bool:
    """An API endpoint that answers with an HTML page is usually a filter or proxy, not the provider."""
    content_type = (response.headers.get("content-type") or "").lower()
    return "text/html" in content_type or response.status_code == 407


def kind_of(error) -> str:
    kind = getattr(error, "kind", None)
    if kind in KINDS:
        return kind
    text = str(error or "")
    for candidate, pattern in LEGACY_PATTERNS:
        if pattern.search(text):
            return candidate
    return "invalid_output"


def describe(error) -> dict:
    """A public description of a failure. It carries no provider text beyond the app's own fixed message."""
    kind = kind_of(error)
    failure_class, title, detail, actions = KINDS[kind]
    return {
        "kind": kind,
        "class": failure_class,
        "title": title,
        "detail": detail,
        "recovery": [{"id": action, "label": RECOVERY_LABELS[action]} for action in actions],
    }


def failure_class(reason: str | None) -> str | None:
    return KINDS[kind_of(reason)][0] if reason else None
