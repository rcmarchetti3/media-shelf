#!/usr/bin/env python3
"""MediaShelf fix runner: runs Claude Code for the Fix button, on the host, as Rich.

MediaShelf (in Docker) POSTs /run with a one-off token. This runs `claude -p` with
no built-in tools, none of Rich's settings, plugins or MCP servers, and only
MediaShelf's two fix tools (reached over MCP with that token). It returns Claude's
final note. It never sees Sonarr/Radarr keys; MediaShelf never sees the Claude login.

Config (environment, e.g. from ~/.config/mediashelf-fix-runner/env):
  FIX_RUNNER_SECRET   shared with MediaShelf's FIX_RUNNER_SECRET (required)
  FIX_MCP_URL         MediaShelf's MCP endpoint as seen from the host,
                      e.g. http://127.0.0.1:8084/api/v1/fix-mcp/mcp (required)
  CLAUDE_BIN          absolute path to the claude executable (required under systemd)
  FIX_RUNNER_PORT     default 8795
Stdlib only (the server has no python venv).
"""

import hmac
import ipaddress
import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ALLOWED_TOOLS = "mcp__mediashelf__arr_get,mcp__mediashelf__propose_step"
TOKEN_RE = re.compile(r"^[A-Za-z0-9_-]{32,128}$")
# Docker networks and the host itself; the LAN and the internet are refused
ALLOWED_NETS = [ipaddress.ip_network("172.16.0.0/12"), ipaddress.ip_network("127.0.0.0/8")]
MAX_BODY = 512 * 1024


@dataclass
class Config:
    secret: str
    mcp_url: str
    claude_bin: str
    port: int = 8795
    max_timeout: int = 300


def allowed_client(address: str) -> bool:
    try:
        ip = ipaddress.ip_address(address)
    except ValueError:
        return False
    return any(ip in net for net in ALLOWED_NETS)


def classify(text: str) -> str:
    lowered = text.lower()
    if "login" in lowered or "log in" in lowered or "not logged in" in lowered or "authenticat" in lowered:
        return "not_logged_in"
    if "usage limit" in lowered or "limit reached" in lowered or "rate limit" in lowered:
        return "usage_limit"
    return "failed"


def run_claude(config: Config, token: str, system: str, prompt: str, timeout: int) -> dict:
    workdir = tempfile.mkdtemp(prefix="mediashelf-fix-")
    try:
        mcp_path = os.path.join(workdir, "mcp.json")
        fd = os.open(mcp_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w") as f:
            json.dump({"mcpServers": {"mediashelf": {
                "type": "http", "url": config.mcp_url,
                "headers": {"Authorization": f"Bearer {token}"},
            }}}, f)
        command = [
            # The prompt goes on stdin: as an argument, text starting with "-" would be read as an option
            config.claude_bin, "-p",
            "--system-prompt", system,
            "--tools", "",
            "--strict-mcp-config", "--mcp-config", mcp_path,
            "--allowedTools", ALLOWED_TOOLS,
            "--permission-mode", "dontAsk",
            "--setting-sources", "",
            "--no-session-persistence",
            "--output-format", "json",
        ]
        # Use the subscription login, never an API key that happens to be in the environment;
        # keep our own secret out, and the owner's claude.ai connectors (Gmail, Slack…) off
        hidden = ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "FIX_RUNNER_SECRET")
        env = {k: v for k, v in os.environ.items() if k not in hidden}
        env["ENABLE_CLAUDEAI_MCP_SERVERS"] = "false"
        try:
            proc = subprocess.run(
                command, cwd=workdir, env=env, capture_output=True, text=True,
                timeout=timeout, input=prompt,
            )
        except subprocess.TimeoutExpired:
            return {"ok": False, "error": "timeout"}
        except OSError as exc:
            return {"ok": False, "error": "failed", "detail": f"couldn't start claude: {exc}"}
        try:
            data = json.loads(proc.stdout.strip().splitlines()[-1]) if proc.stdout.strip() else {}
        except (ValueError, IndexError):
            data = {}
        if proc.returncode != 0 or data.get("is_error") or "result" not in data:
            text = f"{data.get('result', '')}\n{proc.stdout[-2000:]}\n{proc.stderr[-2000:]}"
            return {"ok": False, "error": classify(text), "detail": text.strip()[-500:]}
        return {"ok": True, "result": data.get("result", ""), "num_turns": data.get("num_turns")}
    finally:
        shutil.rmtree(workdir, ignore_errors=True)


def make_server(config: Config, host: str = "0.0.0.0") -> ThreadingHTTPServer:
    busy = threading.Lock()

    class Handler(BaseHTTPRequestHandler):
        def _reply(self, status: int, body: dict) -> None:
            raw = json.dumps(body).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def log_message(self, fmt, *args):  # journald gets one line per request
            print(f"{self.client_address[0]} {fmt % args}", flush=True)

        def do_GET(self):
            if self.path == "/health" and allowed_client(self.client_address[0]):
                self._reply(200, {"ok": True})
            else:
                self._reply(404, {})

        def do_POST(self):
            if not allowed_client(self.client_address[0]):
                self._reply(403, {"ok": False, "error": "forbidden"})
                return
            if self.path != "/run":
                self._reply(404, {})
                return
            if not hmac.compare_digest(self.headers.get("X-Runner-Secret", ""), config.secret):
                self._reply(401, {"ok": False, "error": "forbidden"})
                return
            length = int(self.headers.get("Content-Length") or 0)
            if length <= 0 or length > MAX_BODY:
                self._reply(400, {"ok": False, "error": "bad_request"})
                return
            try:
                body = json.loads(self.rfile.read(length))
                token, system, prompt = body["token"], body["system"], body["prompt"]
                timeout = min(int(body.get("timeout_seconds", config.max_timeout)), config.max_timeout)
            except (ValueError, KeyError, TypeError):
                self._reply(400, {"ok": False, "error": "bad_request"})
                return
            if not (isinstance(token, str) and TOKEN_RE.match(token)) or not isinstance(system, str) or not isinstance(prompt, str):
                self._reply(400, {"ok": False, "error": "bad_request"})
                return
            if not busy.acquire(blocking=False):
                self._reply(200, {"ok": False, "error": "busy"})
                return
            try:
                result = run_claude(config, token, system, prompt, timeout)
            finally:
                busy.release()
            print(f"run finished: ok={result['ok']} error={result.get('error')}", flush=True)
            self._reply(200, result)

    return ThreadingHTTPServer((host, config.port), Handler)


def main() -> None:
    config = Config(
        secret=os.environ["FIX_RUNNER_SECRET"],
        mcp_url=os.environ["FIX_MCP_URL"],
        claude_bin=os.environ.get("CLAUDE_BIN") or shutil.which("claude") or "claude",
        port=int(os.environ.get("FIX_RUNNER_PORT", "8795")),
    )
    if len(config.secret) < 16:
        raise SystemExit("FIX_RUNNER_SECRET must be at least 16 characters")
    server = make_server(config)
    print(f"fix runner listening on :{config.port}, MCP at {config.mcp_url}", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
