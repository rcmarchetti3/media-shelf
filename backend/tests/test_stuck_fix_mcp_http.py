"""One real MCP round trip through the mounted app (initialize → tools/list → tools/call)."""

import asyncio

import httpx

from app.services.stuck_fix import sessions
from app.services.stuck_fix.agent import ToolSession

HEADERS = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json"}


class FakeArr:
    async def get_json(self, path, query=None):
        return {"records": [], "apiKey": "SECRET"}


def _rpc(id_, method, params=None):
    return {"jsonrpc": "2.0", "id": id_, "method": method, "params": params or {}}


def test_mounted_endpoint():
    """One session-manager run (it can only start once per process) covering both sides."""
    from app.main import app, fix_mcp

    init_params = {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "test", "version": "1"}}
    call = {"name": "arr_get", "arguments": {"service": "radarr", "path": "/api/v3/queue", "query": ""}}

    async def go():
        token = sessions.register(ToolSession(arrs={"radarr": FakeArr()}, steps=[], scope=None))
        auth = {**HEADERS, "Authorization": f"Bearer {token}"}
        url = "/api/v1/fix-mcp/mcp"
        async with fix_mcp.session_manager.run():
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
                # Without a live token nothing gets through: not initialize, not tools/list, not a GET stream
                refused = [
                    (await client.post(url, headers=HEADERS, json=_rpc(1, "initialize", init_params))).status_code,
                    (await client.post(url, headers={**HEADERS, "Authorization": "Bearer nope"},
                                       json=_rpc(2, "tools/list"))).status_code,
                    (await client.get(url, headers=HEADERS)).status_code,
                    (await client.post(url, headers=HEADERS, json=_rpc(3, "tools/call", call))).status_code,
                ]
                init = await client.post(url, headers=auth, json=_rpc(1, "initialize", init_params))
                listed = await client.post(url, headers=auth, json=_rpc(2, "tools/list"))
                called = await client.post(url, headers=auth, json=_rpc(3, "tools/call", call))
        return refused, init.status_code, listed.json(), called.json()["result"]

    refused, init_status, listed, called = asyncio.run(go())
    assert refused == [401, 401, 401, 401]
    assert init_status == 200
    assert sorted(t["name"] for t in listed["result"]["tools"]) == ["arr_get", "propose_step"]
    assert called.get("isError") is not True and "SECRET" not in str(called)
