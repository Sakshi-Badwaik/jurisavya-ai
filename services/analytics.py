"""Dashboard figures computed from stored activity. Hosted mode does not invent usage."""

from __future__ import annotations

from config import DISCLAIMER


def build_dashboard(settings, repo) -> dict:
    if settings.hosted:
        return {
            "mode": "hosted",
            "metrics_scope": "session",
            "sample_documents": repo.count_documents(),
            "usage": None,
            "note": (
                "The hosted demo does not store usage. Metrics you see after asking questions "
                "live in this browser session only and are not customer analytics."
            ),
            "disclaimer": DISCLAIMER,
        }
    return {
        "mode": "local",
        "metrics_scope": "database",
        "sample_documents": None,
        "usage": repo.metrics(),
        "note": "These figures are counted from the local database for this workspace.",
        "disclaimer": DISCLAIMER,
    }
