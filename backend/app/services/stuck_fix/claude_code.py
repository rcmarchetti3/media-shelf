"""Run the investigation through Claude Code on the host (Rich's subscription).

MediaShelf registers a ToolSession under a one-off token and asks the host helper
(scripts/fix-runner) to run `claude -p`. Claude Code reaches the tools through
MediaShelf's MCP endpoint with that token; proposed steps land on the session.
"""

import time

import httpx

from app.config import settings
from app.services.stuck_fix import sessions
from app.services.stuck_fix.agent import SYSTEM, FixFailed, Investigation, first_message, session_for

RUNNER_TIMEOUT_SECONDS = 270

MESSAGES = {
    "not_logged_in": "Sign in to Claude Code on the server (run `claude` and log in), then try again.",
    "usage_limit": "Your Claude usage limit is reached for now. Try again later.",
    "timeout": "Claude took too long. Try again.",
    "busy": "Claude Code is already working on another fix. Try again in a minute.",
}


def runner_ready() -> bool:
    return bool(settings.FIX_RUNNER_URL and settings.FIX_RUNNER_SECRET)


async def _post_to_runner(payload: dict) -> dict:
    async with httpx.AsyncClient(timeout=RUNNER_TIMEOUT_SECONDS + 20) as client:
        response = await client.post(
            f"{settings.FIX_RUNNER_URL.rstrip('/')}/run",
            json=payload,
            headers={"X-Runner-Secret": settings.FIX_RUNNER_SECRET},
        )
        if response.status_code in (401, 403):
            return {"ok": False, "error": "forbidden", "detail": response.text[:200]}
        return response.json()


async def investigate_with_claude_code(context: dict, arrs: dict, post=None) -> Investigation:
    post = post or _post_to_runner
    session = session_for(context, arrs)
    token = sessions.register(session)
    started = time.monotonic()
    try:
        reply = await post({
            "token": token,
            "system": SYSTEM,
            "prompt": first_message(context),
            "timeout_seconds": RUNNER_TIMEOUT_SECONDS,
        })
    except (httpx.HTTPError, ValueError) as exc:
        raise FixFailed("The Claude Code helper isn't running on the server.") from exc
    finally:
        sessions.drop(token)

    if not reply.get("ok"):
        error = reply.get("error")
        if error == "forbidden":
            raise FixFailed("The Claude Code helper refused MediaShelf. Check FIX_RUNNER_SECRET.")
        raise FixFailed(MESSAGES.get(error, "Claude Code couldn't finish. Try again."))
    if session.calls == 0:
        # Claude Code answers even when its MCP server is unreachable; don't pass off a guess
        raise FixFailed(
            "Claude Code couldn't reach MediaShelf's tools, so it didn't look at anything. "
            "Check FIX_MCP_URL in the helper's settings."
        )
    return Investigation(
        explanation=(reply.get("result") or "").strip() or "Claude didn't leave a note.",
        steps=session.steps,
        stats={"seconds": round(time.monotonic() - started, 1), "turns": reply.get("num_turns")},
    )
