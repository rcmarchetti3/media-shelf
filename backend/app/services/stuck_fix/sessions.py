"""Short-lived tokens that let one Claude Code run use MediaShelf's fix tools.

The token travels in the MCP config the host helper hands to `claude -p`; it unlocks
only that investigation's ToolSession and expires on its own.
"""

import secrets
from datetime import UTC, datetime, timedelta

from app.services.stuck_fix.agent import ToolSession

SESSION_TTL = timedelta(minutes=10)
_sessions: dict[str, tuple[ToolSession, datetime]] = {}


def _now() -> datetime:
    return datetime.now(UTC)


def register(session: ToolSession, ttl: timedelta = SESSION_TTL) -> str:
    for token in [t for t, (_, expires) in _sessions.items() if expires <= _now()]:
        del _sessions[token]
    token = secrets.token_urlsafe(32)
    _sessions[token] = (session, _now() + ttl)
    return token


def lookup(token: str | None) -> ToolSession | None:
    entry = _sessions.get(token or "")
    if entry is None or entry[1] <= _now():
        return None
    return entry[0]


def drop(token: str) -> None:
    _sessions.pop(token, None)
