"""Bounded conversation history sent to a model. Older turns are dropped, not summarized."""

from __future__ import annotations

MAX_HISTORY_TURNS = 12
MAX_HISTORY_CHARS = 12000


def bound_turns(history: list[dict] | None) -> list[dict]:
    kept: list[dict] = []
    used = 0
    for turn in reversed((history or [])[-MAX_HISTORY_TURNS:]):
        content = str(turn.get("content") or "").replace("\x00", "").strip()
        role = turn.get("role")
        if role not in {"user", "assistant"} or not content:
            continue
        if used and used + len(content) > MAX_HISTORY_CHARS:
            break
        if not used and len(content) > MAX_HISTORY_CHARS:
            content = content[-MAX_HISTORY_CHARS:]
        kept.append({"role": role, "content": content})
        used += len(content)
    return list(reversed(kept))
