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


def test_mounted_endpoint_lists_and_calls_tools():
    from app.main import app, fix_mcp

    async def go():
        token = sessions.register(ToolSession(arrs={"radarr": FakeArr()}, steps=[], scope=None))
        auth = {**HEADERS, "Authorization": f"Bearer {token}"}
        async with fix_mcp.session_manager.run():
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
                init = await client.post("/api/v1/fix-mcp/mcp", headers=auth, json=_rpc(1, "initialize", {
                    "protocolVersion": "2025-06-18", "capabilities": {},
                    "clientInfo": {"name": "test", "version": "1"}}))
                assert init.status_code == 200, init.text
                listed = await client.post("/api/v1/fix-mcp/mcp", headers=auth, json=_rpc(2, "tools/list"))
                names = sorted(t["name"] for t in listed.json()["result"]["tools"])
                called = await client.post("/api/v1/fix-mcp/mcp", headers=auth, json=_rpc(3, "tools/call", {
                    "name": "arr_get", "arguments": {"service": "radarr", "path": "/api/v3/queue", "query": ""}}))
                denied = await client.post("/api/v1/fix-mcp/mcp", headers=HEADERS, json=_rpc(4, "tools/call", {
                    "name": "arr_get", "arguments": {"service": "radarr", "path": "/api/v3/queue", "query": ""}}))
        return names, called.json()["result"], denied.json()["result"]

    names, called, denied = asyncio.run(go())
    assert names == ["arr_get", "propose_step"]
    assert called.get("isError") is not True and "SECRET" not in str(called)
    assert denied.get("isError") is True
