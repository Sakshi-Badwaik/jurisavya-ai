"""Usage metrics, feedback, and the deterministic evaluation endpoint."""

from pydantic import BaseModel, Field
from fastapi import APIRouter, Depends, HTTPException

from routes.deps import get_ctx
from services.analytics import build_dashboard
from services.errors import DocumentError, WriteNotAllowed

router = APIRouter(prefix="/api", tags=["analytics"])


class FeedbackRequest(BaseModel):
    rating: str = Field(pattern="^(positive|negative)$")
    message_id: str | None = None
    document_id: str | None = None
    comment: str | None = Field(default=None, max_length=1000)


@router.get("/dashboard")
def dashboard(ctx=Depends(get_ctx)):
    return build_dashboard(ctx.settings, ctx.repo)


@router.get("/analytics")
def analytics(ctx=Depends(get_ctx)):
    payload = build_dashboard(ctx.settings, ctx.repo)
    payload["ai_observability"] = ctx.repo.ai_metrics() if payload["usage"] is not None else None
    payload["measurement_limitations"] = (
        "Extractive mode does not measure LLM faithfulness. "
        "Latency is server time for the request. "
        "Cost is a paid-tier list-price estimate shown only when prices are configured and token usage is reported. "
        "Actual billed cost is not available from the API."
    )
    return payload


@router.get("/ai-events")
def ai_events(limit: int = 50, ctx=Depends(get_ctx)):
    limit = max(1, min(limit, 200))
    return {
        "events": ctx.repo.list_ai_events(limit),
        "note": "Metadata only. Prompts, questions, document text, and credentials are not logged here.",
    }


@router.get("/evaluation/live")
def live_evaluation_report():
    """Return the last saved live run. This endpoint never calls a model."""
    from evaluation.live_evaluation import latest_report

    report = latest_report()
    if report is None:
        return {
            "available": False,
            "note": "No live evaluation has been run. Run `python -m evaluation.live_evaluation --live` locally.",
        }
    return {"available": True, **report}


@router.get("/evaluation/summary")
def evaluation_summary():
    """Saved offline, mocked, and live results, kept apart. This endpoint never calls a model."""
    from evaluation.dashboard import build_summary

    return build_summary()


@router.get("/evaluation/benchmarks")
def evaluation_benchmarks():
    """Saved benchmark results by type and dataset. This endpoint never calls a model."""
    from evaluation.benchmarks import build_benchmarks

    return build_benchmarks()


@router.get("/evaluation/benchmark-preview")
def benchmark_preview(
    dataset: str = "live_dataset.json",
    split: str = "all",
    subset: str = "core",
    providers: str = "gemini",
    retrieval: str = "semantic",
    ctx=Depends(get_ctx),
):
    """Plan for a live comparison. It cannot start one: live runs are command-line only, with approval."""
    from evaluation.benchmarks import preview

    if split not in ("all", "dev", "heldout") or subset not in ("core", "full") or retrieval not in ("semantic", "lexical"):
        raise HTTPException(status_code=422, detail="Unsupported split, subset, or retrieval.")
    try:
        return preview(
            ctx.settings, dataset=dataset, split=split, subset=subset,
            providers=[item.strip() for item in providers.split(",")], retrieval=retrieval,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.post("/feedback")
def feedback(body: FeedbackRequest, ctx=Depends(get_ctx)):
    if ctx.settings.hosted or not ctx.repo.writes_enabled:
        return {
            "persistence": "session",
            "rating": body.rating,
            "note": "Hosted feedback stays in this browser session and is not stored on the server.",
        }
    try:
        saved = ctx.repo.add_feedback(body.model_dump())
    except WriteNotAllowed:
        return {"persistence": "session", "rating": body.rating}
    return {"persistence": "database", **saved}


@router.get("/evaluation")
def evaluation(ctx=Depends(get_ctx)):
    from evaluation.evaluation_runner import run_evaluation

    report = run_evaluation()
    report["note"] = (
        "Computed on this request from the bundled fictional documents and golden questions. "
        "Cloud failure is simulated and does not call a provider. Scores are not hardcoded."
    )
    if ctx.settings.mode == "local" and ctx.repo.writes_enabled:
        try:
            ctx.repo.save_evaluation(report)
        except DocumentError:
            pass
    return report
