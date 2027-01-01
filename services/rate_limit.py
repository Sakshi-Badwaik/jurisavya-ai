"""Best-effort limit on hosted AI requests per client, per serverless instance.

Counts live in this process only. Vercel runs several instances and recycles them, so this
slows a single noisy client on one instance. It is not a distributed rate limit and does not
stop a determined abuser. Use the Vercel firewall or an external limiter for that.
"""

from __future__ import annotations

import threading
import time
from collections import deque

from services.errors import DocumentError

WINDOW_SECONDS = 60.0
MAX_TRACKED_CLIENTS = 5000

_lock = threading.Lock()
_hits: dict[str, deque] = {}


def client_id(headers, fallback: str | None) -> str:
    """Vercel sets x-real-ip and x-forwarded-for at its edge. Locally the socket address is used."""
    real = (headers.get("x-real-ip") or "").strip()
    if real:
        return real[:64]
    forwarded = (headers.get("x-forwarded-for") or "").split(",")[0].strip()
    return (forwarded or fallback or "unknown")[:64]


def check(client: str, limit: int, *, now: float | None = None, message: str | None = None) -> None:
    now = time.monotonic() if now is None else now
    with _lock:
        if len(_hits) > MAX_TRACKED_CLIENTS:
            _prune(now)
        window = _hits.setdefault(client, deque())
        while window and now - window[0] >= WINDOW_SECONDS:
            window.popleft()
        if len(window) >= limit:
            raise DocumentError(
                message or f"Too many AI requests from this connection. This workspace allows {limit} per minute. Try again shortly.",
                status_code=429,
            )
        window.append(now)


def reset() -> None:
    with _lock:
        _hits.clear()


def _prune(now: float) -> None:
    for key in [key for key, window in _hits.items() if not window or now - window[-1] >= WINDOW_SECONDS]:
        del _hits[key]
