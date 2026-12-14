import asyncio

import httpx
import pytest

from app.services.stuck_fix import sessions
from app.services.stuck_fix.agent import FixFailed
from app.services.stuck_fix.claude_code import investigate_with_claude_code

OUT = "/downloads/complete/Goodfellas.1990/"
CTX = {"title": "GoodFellas", "service": "radarr",
       "queue": [{"id": 4, "title": "Goodfellas.1990", "movieId": 9, "outputPath": OUT}]}


class FakeArr:
    async def get_json(self, path, query=None):
        return {"id": 9, "hasFile": False}


def _run(post):
    return asyncio.run(investigate_with_claude_code(CTX, {"radarr": FakeArr()}, post=post))


def test_runner_gets_prompt_and_a_live_token_and_steps_come_back():
    seen = {}

    async def post(payload):
        seen.update(payload)
        session = sessions.lookup(payload["token"])
        assert session is not None
        from app.services.stuck_fix.agent import run_propose_step
        await run_propose_step(session, "radarr", "POST", "/api/v3/command", "",
                               '{"name": "MoviesSearch", "movieIds": [9]}', "Search again")
        return {"ok": True, "result": "It needs a fresh copy.", "num_turns": 3}

    result = _run(post)
    assert "GoodFellas" in seen["prompt"] and seen["system"]
    assert result.explanation == "It needs a fresh copy."
    assert [s.summary for s in result.steps] == ["Search again"]
    assert sessions.lookup(seen["token"]) is None  # token dropped afterwards


@pytest.mark.parametrize("error,needle", [
    ("not_logged_in", "Sign in to Claude Code"),
    ("usage_limit", "usage limit"),
    ("timeout", "too long"),
    ("busy", "another fix"),
    ("failed", "couldn't finish"),
])
def test_runner_errors_become_plain_messages(error, needle):
    async def post(payload):
        return {"ok": False, "error": error, "detail": "x"}

    with pytest.raises(FixFailed, match=needle):
        _run(post)


def test_runner_unreachable():
    async def post(payload):
        raise httpx.ConnectError("refused")

    with pytest.raises(FixFailed, match="helper isn't running"):
        _run(post)


def test_token_dropped_even_on_failure():
    tokens = []

    async def post(payload):
        tokens.append(payload["token"])
        raise httpx.ConnectError("refused")

    with pytest.raises(FixFailed):
        _run(post)
    assert sessions.lookup(tokens[0]) is None


def test_empty_result_gets_a_fallback_note():
    async def post(payload):
        from app.services.stuck_fix.agent import run_arr_get
        await run_arr_get(sessions.lookup(payload["token"]), "radarr", "/api/v3/queue", "")
        return {"ok": True, "result": "   "}

    assert _run(post).explanation == "Claude didn't leave a note."


def test_run_that_never_used_the_tools_is_a_failure():
    async def post(payload):
        return {"ok": True, "result": "Looks like the import is blocked; try a manual import."}

    with pytest.raises(FixFailed, match="couldn't reach MediaShelf"):
        _run(post)
