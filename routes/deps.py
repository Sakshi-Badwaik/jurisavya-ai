"""Shared access to the application context set in app.py."""

from fastapi import Request

from services.ai_session import resolve_route


def get_ctx(request: Request):
    return request.app.state.ctx


def get_route(request: Request):
    """AI route for this request only. Studio headers are read here and never stored."""
    return resolve_route(request.app.state.ctx, request.headers)
