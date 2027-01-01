"""Shared access to the application context set in app.py."""

from fastapi import Request

from services import access, rate_limit
from services.ai_session import resolve_route


def get_ctx(request: Request):
    return request.app.state.ctx


def client_host(request: Request) -> str | None:
    return request.client.host if request.client else None


def is_authorized(request: Request) -> bool:
    """True in local mode, where an operator key may be used. Hosted mode is never authorized for operator keys."""
    return access.check(request.app.state.ctx.settings, request.headers, client_host(request))


def get_route(request: Request):
    """AI route for this request only. Studio headers are read here and never stored."""
    ctx = request.app.state.ctx
    is_authorized(request)
    route = resolve_route(ctx, request.headers)
    if route.enabled:
        limit_hosted_ai(request)
    return route


def limit_hosted_ai(request: Request) -> None:
    """Per-instance limit on hosted AI calls. See services/rate_limit.py for what it does not cover."""
    settings = request.app.state.ctx.settings
    if settings.hosted:
        rate_limit.check(rate_limit.client_id(request.headers, client_host(request)), settings.hosted_ai_requests_per_minute)
