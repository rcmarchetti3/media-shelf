"""MCP endpoint that serves the fix tools to a Claude Code run on the host.

Mounted at /api/v1/fix-mcp (endpoint /api/v1/fix-mcp/mcp). Each call must carry
`Authorization: Bearer <token>` for a live investigation (see sessions.py); the tools
run the same checked logic as the API path in agent.py.
"""

from collections.abc import Mapping

from mcp.server import MCPServer
from mcp.server.mcpserver import Context
from mcp.server.mcpserver.exceptions import ToolError
from mcp.server.transport_security import TransportSecuritySettings

from app.services.stuck_fix import sessions
from app.services.stuck_fix.agent import ToolRefused, run_arr_get, run_propose_step


class ToolDenied(Exception):
    """Refused tool call; becomes an MCP tool error."""


def bearer(headers: Mapping[str, str] | None) -> str | None:
    value = (headers or {}).get("authorization") or ""
    scheme, _, token = value.partition(" ")
    return token.strip() or None if scheme.lower() == "bearer" else None


def _session(token: str | None):
    session = sessions.lookup(token)
    if session is None:
        raise ToolDenied("This fix session has ended.")
    return session


async def tool_arr_get(token: str | None, service: str, path: str, query: str) -> str:
    try:
        return await run_arr_get(_session(token), service, path, query)
    except ToolRefused as exc:
        raise ToolDenied(str(exc)) from exc


async def tool_propose_step(
    token: str | None, service: str, method: str, path: str, query: str, body_json: str, summary: str
) -> str:
    try:
        return await run_propose_step(_session(token), service, method, path, query, body_json, summary)
    except ToolRefused as exc:
        raise ToolDenied(str(exc)) from exc


fix_mcp = MCPServer("mediashelf")


@fix_mcp.tool()
async def arr_get(service: str, path: str, query: str, ctx: Context) -> str:
    """Read from Sonarr or Radarr (GET only). service: "sonarr" or "radarr". path: under
    /api/v3/, e.g. /api/v3/manualimport. query: URL query without '?', e.g.
    downloadId=abc&pageSize=20 (empty for none). Returns JSON, truncated if very large."""
    try:
        return await tool_arr_get(bearer(ctx.headers), service, path, query)
    except ToolDenied as exc:
        raise ToolError(str(exc)) from exc


@fix_mcp.tool()
async def propose_step(
    service: str, method: str, path: str, query: str, body_json: str, summary: str, ctx: Context
) -> str:
    """Propose one change. It is NOT run now; the owner sees all steps and clicks Apply.
    service: "sonarr" or "radarr". method: "POST" or "DELETE". query: URL query without '?'
    (empty for none). body_json: JSON request body as a string (empty for none). summary:
    one plain-English line for the owner."""
    try:
        return await tool_propose_step(bearer(ctx.headers), service, method, path, query, body_json, summary)
    except ToolDenied as exc:
        raise ToolError(str(exc)) from exc


def _require_live_token(app):
    """Refuse every HTTP request (initialize, tools/list, GET streams…) without a live token,
    before the MCP layer sees it. The endpoint sits behind the public tunnel."""

    async def guarded(scope, receive, send):
        if scope["type"] == "http":
            headers = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope.get("headers", [])}
            if sessions.lookup(bearer(headers)) is None:
                await send({"type": "http.response.start", "status": 401,
                            "headers": [(b"content-type", b"application/json")]})
                await send({"type": "http.response.body", "body": b'{"error":"unauthorized"}'})
                return
        await app(scope, receive, send)

    return guarded


# Requests come through nginx or the Docker network; the bearer token is the check
fix_mcp_app = _require_live_token(fix_mcp.streamable_http_app(
    streamable_http_path="/mcp",
    json_response=True,
    stateless_http=True,
    transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False),
))
