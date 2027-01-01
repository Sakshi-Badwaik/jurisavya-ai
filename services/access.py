"""Workspace access code for the hosted deployment.

The code arrives in a request header from browser memory and is compared in constant time.
Local mode is always authorized. A hosted deployment without WORKSPACE_ACCESS_TOKEN has no
authorized visitors, so uploads and operator keys stay off for everyone.
"""

from __future__ import annotations

import hashlib
import hmac

from services import rate_limit
from services.errors import DocumentError

HEADER_TOKEN = "x-workspace-token"
FAILED_ATTEMPTS_PER_MINUTE = 10


def _digest(value: str) -> bytes:
    return hashlib.sha256(value.encode("utf-8")).digest()


def is_authorized(settings, headers) -> bool:
    if settings.mode == "local":
        return True
    expected = settings.workspace_access_token
    supplied = (headers.get(HEADER_TOKEN) or "").strip()
    if not expected or not supplied:
        return False
    return hmac.compare_digest(_digest(supplied), _digest(expected))


def check(settings, headers, client_host: str | None) -> bool:
    """Authorize one request. A wrong code counts toward a per-client lockout; a missing code does not."""
    if is_authorized(settings, headers):
        return True
    if settings.workspace_protected and (headers.get(HEADER_TOKEN) or "").strip():
        client = "access:" + rate_limit.client_id(headers, client_host)
        rate_limit.check(client, FAILED_ATTEMPTS_PER_MINUTE, message="Too many incorrect access codes. Wait a minute and try again.")
        raise DocumentError("The workspace access code is not correct.", status_code=401)
    return False


def require(settings, headers, client_host: str | None, action: str) -> None:
    if check(settings, headers, client_host):
        return
    if settings.workspace_protected:
        raise DocumentError(f"Unlock the workspace in AI Settings to {action}.", status_code=401)
    raise DocumentError(f"This public deployment does not allow visitors to {action}.", status_code=403)
