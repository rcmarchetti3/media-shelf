import asyncio
from types import SimpleNamespace as NS

import pytest

from app.services.external.arr import ArrError
from app.services.stuck_fix.agent import FixFailed, investigate


def text(t):
    return NS(type="text", text=t)


def tool(name, inp, id_="t1"):
    return NS(type="tool_use", name=name, input=inp, id=id_)


def reply(*blocks, stop="tool_use"):
    return NS(content=list(blocks), stop_reason=stop, usage=NS(input_tokens=100, output_tokens=20), stop_details=None)


class FakeClaude:
    """Plays back scripted replies and records what MediaShelf sent."""

    def __init__(self, replies):
        self.replies = list(replies)
        self.calls = []
        self.beta = NS(messages=NS(create=self._create))

    async def _create(self, **kwargs):
        self.calls.append(kwargs)
        if not self.replies:
            raise AssertionError("no more scripted replies")
        return self.replies.pop(0)


class FakeArr:
    def __init__(self, data=None, error=None):
        self.data, self.error, self.gets, self.sends = data, error, [], []

    async def get_json(self, path, query=None):
        if path == "/api/v3/movie/9":  # the guard's "does it already have a file?" check
            return {"id": 9, "hasFile": False}
        self.gets.append((path, query))
        if self.error:
            raise self.error
        return self.data

    async def send(self, *args):  # must never be called during an investigation
        self.sends.append(args)
        raise AssertionError("investigation must not write")


OUT = "/downloads/complete/Goodfellas.1990/"
CONTEXT = {"title": "GoodFellas", "media_type": "movie", "service": "radarr",
           "queue": [{"id": 4, "title": "Goodfellas.1990", "movieId": 9, "outputPath": OUT}]}


def _last_tool_results(claude):
    return claude.calls[-1]["messages"][-1]["content"]


def test_reads_then_proposes_then_explains():
    arr = FakeArr(data=[{"path": "/downloads/x.mkv", "movie": {"id": 9}}])
    claude = FakeClaude([
        reply(tool("arr_get", {"service": "radarr", "path": "/api/v3/manualimport", "query": "downloadId=abc"})),
        reply(tool("propose_step", {
            "service": "radarr", "method": "POST", "path": "/api/v3/command", "query": "",
            "body_json": '{"name": "ManualImport", "importMode": "auto", "files": [{"path": "/downloads/complete/Goodfellas.1990/g.mkv", "movieId": 9}]}',
            "summary": "Import the downloaded file as GoodFellas (1990)",
        }, id_="t2")),
        reply(text("Radarr needs a manual import. The file matches GoodFellas."), stop="end_turn"),
    ])
    result = asyncio.run(investigate(CONTEXT, {"radarr": arr}, client=claude))
    assert arr.gets == [("/api/v3/manualimport", {"downloadId": "abc"})]
    assert arr.sends == []
    assert result.explanation == "Radarr needs a manual import. The file matches GoodFellas."
    assert len(result.steps) == 1
    step = result.steps[0]
    assert (step.service, step.method, step.path) == ("radarr", "POST", "/api/v3/command")
    assert step.body["name"] == "ManualImport"
    assert step.summary == "Import the downloaded file as GoodFellas (1990)"
    assert "g.mkv" in step.description and step.description.startswith("Radarr:")
    assert result.stats["prompt_tokens"] == 300


def test_rejected_step_goes_back_as_error_and_is_not_kept():
    claude = FakeClaude([
        reply(tool("propose_step", {
            "service": "radarr", "method": "DELETE", "path": "/api/v3/movie/9", "query": "deleteFiles=true",
            "body_json": "", "summary": "Delete the movie",
        })),
        reply(text("I can't fix this safely; remove it yourself in Radarr."), stop="end_turn"),
    ])
    result = asyncio.run(investigate(CONTEXT, {"radarr": FakeArr()}, client=claude))
    assert result.steps == []
    result_block = _last_tool_results(claude)[0]
    assert result_block["is_error"] is True


def test_bad_read_path_is_an_error_not_a_call():
    arr = FakeArr(data={})
    claude = FakeClaude([
        reply(tool("arr_get", {"service": "radarr", "path": "/api/v3/../config/host", "query": ""})),
        reply(text("done"), stop="end_turn"),
    ])
    asyncio.run(investigate(CONTEXT, {"radarr": arr}, client=claude))
    assert arr.gets == []
    assert _last_tool_results(claude)[0]["is_error"] is True


def test_arr_read_failure_is_reported_to_claude():
    claude = FakeClaude([
        reply(tool("arr_get", {"service": "radarr", "path": "/api/v3/queue", "query": ""})),
        reply(text("Radarr is unreachable."), stop="end_turn"),
    ])
    asyncio.run(investigate(CONTEXT, {"radarr": FakeArr(error=ArrError("down"))}, client=claude))
    assert _last_tool_results(claude)[0]["is_error"] is True


def test_large_read_is_truncated():
    arr = FakeArr(data={"blob": "x" * 50_000})
    claude = FakeClaude([
        reply(tool("arr_get", {"service": "radarr", "path": "/api/v3/queue", "query": ""})),
        reply(text("ok"), stop="end_turn"),
    ])
    asyncio.run(investigate(CONTEXT, {"radarr": arr}, client=claude))
    content = _last_tool_results(claude)[0]["content"]
    assert len(content) < 21_000 and "truncated" in content


def test_unconfigured_service_is_an_error():
    claude = FakeClaude([
        reply(tool("arr_get", {"service": "sonarr", "path": "/api/v3/queue", "query": ""})),
        reply(text("ok"), stop="end_turn"),
    ])
    asyncio.run(investigate(CONTEXT, {"radarr": FakeArr()}, client=claude))
    assert _last_tool_results(claude)[0]["is_error"] is True


def test_turn_cap():
    loop = [reply(tool("arr_get", {"service": "radarr", "path": "/api/v3/queue", "query": ""}, id_=f"t{i}")) for i in range(30)]
    with pytest.raises(FixFailed):
        asyncio.run(investigate(CONTEXT, {"radarr": FakeArr(data={})}, client=FakeClaude(loop)))


def test_refusal():
    with pytest.raises(FixFailed):
        asyncio.run(investigate(CONTEXT, {"radarr": FakeArr()}, client=FakeClaude([reply(stop="refusal")])))


def test_step_limit():
    propose = {
        "service": "radarr", "method": "POST", "path": "/api/v3/command", "query": "",
        "body_json": '{"name": "RefreshMovie", "movieIds": [9]}', "summary": "Refresh",
    }
    claude = FakeClaude([reply(*[tool("propose_step", propose, id_=f"p{i}") for i in range(11)]),
                         reply(text("ok"), stop="end_turn")])
    result = asyncio.run(investigate(CONTEXT, {"radarr": FakeArr()}, client=claude))
    assert len(result.steps) == 10
    assert _last_tool_results(claude)[-1]["is_error"] is True


def test_all_tool_results_go_back_in_one_message():
    claude = FakeClaude([
        reply(tool("arr_get", {"service": "radarr", "path": "/api/v3/queue", "query": ""}, id_="a"),
              tool("arr_get", {"service": "radarr", "path": "/api/v3/history", "query": ""}, id_="b")),
        reply(text("ok"), stop="end_turn"),
    ])
    asyncio.run(investigate(CONTEXT, {"radarr": FakeArr(data={})}, client=claude))
    assert [b["tool_use_id"] for b in _last_tool_results(claude)] == ["a", "b"]


def test_request_uses_strict_tools_and_fallbacks():
    claude = FakeClaude([reply(text("nothing to do"), stop="end_turn")])
    asyncio.run(investigate(CONTEXT, {"radarr": FakeArr()}, client=claude))
    call = claude.calls[0]
    assert all(t["strict"] is True for t in call["tools"])
    assert call["fallbacks"] == "default"
    assert "GoodFellas" in call["messages"][0]["content"]


def test_array_body_with_delete_files_is_rejected():
    claude = FakeClaude([
        reply(tool("propose_step", {
            "service": "radarr", "method": "POST", "path": "/api/v3/release", "query": "",
            "body_json": '[{"guid": "abc", "deleteFiles": true}]', "summary": "x",
        })),
        reply(text("ok"), stop="end_turn"),
    ])
    result = asyncio.run(investigate(CONTEXT, {"radarr": FakeArr()}, client=claude))
    assert result.steps == []


def test_reads_are_redacted_before_claude_sees_them():
    arr = FakeArr(data={"title": "x", "apiKey": "SECRET123"})
    claude = FakeClaude([
        reply(tool("arr_get", {"service": "radarr", "path": "/api/v3/queue", "query": ""})),
        reply(text("ok"), stop="end_turn"),
    ])
    asyncio.run(investigate(CONTEXT, {"radarr": arr}, client=claude))
    assert "SECRET123" not in _last_tool_results(claude)[0]["content"]


def test_secret_paths_are_refused():
    arr = FakeArr(data={})
    claude = FakeClaude([
        reply(tool("arr_get", {"service": "radarr", "path": "/api/v3/config/host", "query": ""})),
        reply(text("ok"), stop="end_turn"),
    ])
    asyncio.run(investigate(CONTEXT, {"radarr": arr}, client=claude))
    assert arr.gets == [] and _last_tool_results(claude)[0]["is_error"] is True


def test_step_for_another_movie_is_refused():
    claude = FakeClaude([
        reply(tool("propose_step", {
            "service": "radarr", "method": "POST", "path": "/api/v3/command", "query": "",
            "body_json": '{"name": "MoviesSearch", "movieIds": [10]}', "summary": "Search",
        })),
        reply(text("ok"), stop="end_turn"),
    ])
    result = asyncio.run(investigate(CONTEXT, {"radarr": FakeArr()}, client=claude))
    assert result.steps == [] and _last_tool_results(claude)[0]["is_error"] is True


def test_duplicate_name_key_is_refused():
    claude = FakeClaude([
        reply(tool("propose_step", {
            "service": "radarr", "method": "POST", "path": "/api/v3/command", "query": "",
            "body_json": '{"name": "RefreshMovie", "Name": "ResetApiKey", "movieIds": [9]}', "summary": "x",
        })),
        reply(text("ok"), stop="end_turn"),
    ])
    assert asyncio.run(investigate(CONTEXT, {"radarr": FakeArr()}, client=claude)).steps == []
