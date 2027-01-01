"""Who may use an operator key.

Local mode may. Hosted mode never does, with or without a workspace access code.
Public bring-your-own-key requests are authorized separately and always use the caller's key.
"""

from __future__ import annotations

from services.errors import DocumentError


def is_authorized(settings, headers) -> bool:
    """True when this process may use operator keys. Headers are ignored."""
    del headers
    return settings.mode == "local"


def check(settings, headers, client_host: str | None) -> bool:
    """Operator-key authorization for one request. A supplied access code is not accepted."""
    del client_host
    return is_authorized(settings, headers)


def require(settings, headers, client_host: str | None, action: str) -> None:
    if check(settings, headers, client_host):
        return
    raise DocumentError(f"This deployment does not allow visitors to {action}.", status_code=403)
