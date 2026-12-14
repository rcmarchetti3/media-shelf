import asyncio
from datetime import timedelta

import pytest

from app.services.stuck_fix import sessions
from app.services.stuck_fix.agent import ToolSession
from app.services.stuck_fix.guard import scope_from_context
from app.services.stuck_fix.mcp_server import ToolDenied, bearer, tool_arr_get, tool_propose_step

OUT = "/downloads/complete/Goodfellas.1990/"
CTX = {"title": "GoodFellas", "service": "radarr",
       "queue": [{"id": 4, "title": "Goodfellas.1990", "movieId": 9, "outputPath": OUT}]}


class FakeArr:
    async def get_json(self, path, query=None):
        if path == "/api/v3/movie/9":
            return {"id": 9, "hasFile": False}
        return {"records": [{"title": "x", "apiKey": "SECRET"}]}


@pytest.fixture(autouse=True)
def clean():
    sessions._sessions.clear()
    yield
    sessions._sessions.clear()


def _session():
    return ToolSession(arrs={"radarr": FakeArr()}, steps=[], scope=scope_from_context(CTX))


def test_register_lookup_drop():
    s = _session()
    token = sessions.register(s)
    assert len(token) >= 32 and sessions.lookup(token) is s
    sessions.drop(token)
    assert sessions.lookup(token) is None


def test_unknown_and_expired_tokens():
    assert sessions.lookup("nope") is None
    assert sessions.lookup(None) is None
    token = sessions.register(_session())
    sessions._sessions[token] = (sessions._sessions[token][0], sessions._now() - timedelta(seconds=1))
    assert sessions.lookup(token) is None


def test_bearer_parsing():
    assert bearer({"authorization": "Bearer abc"}) == "abc"
    assert bearer({"authorization": "Basic abc"}) is None
    assert bearer({}) is None
    assert bearer(None) is None


def test_tools_refuse_without_a_valid_token():
    with pytest.raises(ToolDenied):
        asyncio.run(tool_arr_get("bad", "radarr", "/api/v3/queue", ""))
    with pytest.raises(ToolDenied):
        asyncio.run(tool_propose_step("bad", "radarr", "POST", "/api/v3/command", "", "{}", "x"))


def test_arr_get_reads_and_redacts():
    token = sessions.register(_session())
    out = asyncio.run(tool_arr_get(token, "radarr", "/api/v3/queue", ""))
    assert "SECRET" not in out and '"title": "x"' in out


def test_arr_get_refused_path_is_an_error():
    token = sessions.register(_session())
    with pytest.raises(ToolDenied):
        asyncio.run(tool_arr_get(token, "radarr", "/api/v3/config/host", ""))


def test_propose_step_records_on_the_session():
    s = _session()
    token = sessions.register(s)
    out = asyncio.run(tool_propose_step(token, "radarr", "POST", "/api/v3/command", "",
                                        '{"name": "MoviesSearch", "movieIds": [9]}', "Search again"))
    assert "Recorded as step 1" in out
    assert len(s.steps) == 1 and s.steps[0].description.startswith("Radarr:")


def test_propose_step_refused_is_an_error_and_not_recorded():
    s = _session()
    token = sessions.register(s)
    with pytest.raises(ToolDenied):
        asyncio.run(tool_propose_step(token, "radarr", "POST", "/api/v3/command", "",
                                      '{"name": "MoviesSearch", "movieIds": [10]}', "x"))
    assert s.steps == []
