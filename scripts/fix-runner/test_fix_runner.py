"""Run with: python3 -m unittest scripts/fix-runner/test_fix_runner.py (stdlib only)."""

import json
import os
import stat
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request

sys.path.insert(0, os.path.dirname(__file__))
import fix_runner  # noqa: E402

FAKE = """#!/bin/sh
# Fake claude: record argv and env, then act per $FAKE_MODE
printf '%s\\n' "$@" > "$FAKE_ARGS"
cat > "$FAKE_STDIN"
env > "$FAKE_ENV"
cp "$(printf '%s\\n' "$@" | grep -A1 -- '--mcp-config' | tail -1)" "$FAKE_MCP" 2>/dev/null
case "$FAKE_MODE" in
  ok) echo '{"type":"result","subtype":"success","is_error":false,"result":"Looks fixed.","num_turns":4}' ;;
  login) echo '{"type":"result","is_error":true,"result":"Not logged in · Please run /login"}'; exit 1 ;;
  limit) echo '{"type":"result","is_error":true,"result":"Claude usage limit reached. Your limit will reset at 5pm"}'; exit 1 ;;
  slow) sleep 5; echo '{}' ;;
  garbage) echo 'not json'; exit 2 ;;
esac
"""


class RunnerTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.mkdtemp()
        cls.claude = os.path.join(cls.dir, "claude")
        with open(cls.claude, "w") as f:
            f.write(FAKE)
        os.chmod(cls.claude, stat.S_IRWXU)
        cls.files = {k: os.path.join(cls.dir, k) for k in ("args", "env", "mcp", "stdin")}
        os.environ.update(FAKE_ARGS=cls.files["args"], FAKE_ENV=cls.files["env"], FAKE_MCP=cls.files["mcp"],
                          FAKE_STDIN=cls.files["stdin"], FIX_RUNNER_SECRET="s3cret")
        os.environ["ANTHROPIC_API_KEY"] = "sk-should-not-leak"
        cls.config = fix_runner.Config(
            secret="s3cret", mcp_url="http://127.0.0.1:8084/api/v1/fix-mcp/mcp",
            claude_bin=cls.claude, port=0, max_timeout=3,
        )
        cls.server = fix_runner.make_server(cls.config, host="127.0.0.1")
        cls.port = cls.server.server_address[1]
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()

    def post(self, body, secret="s3cret", mode="ok"):
        os.environ["FAKE_MODE"] = mode
        req = urllib.request.Request(
            f"http://127.0.0.1:{self.port}/run", data=json.dumps(body).encode(),
            headers={"Content-Type": "application/json", "X-Runner-Secret": secret}, method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read() or b"{}")

    BODY = {"token": "t" * 43, "system": "SYS", "prompt": "fix GoodFellas", "timeout_seconds": 60}

    def test_ok_run_and_command_line(self):
        status, reply = self.post(self.BODY)
        self.assertEqual(status, 200)
        self.assertEqual(reply, {"ok": True, "result": "Looks fixed.", "num_turns": 4})
        args = open(self.files["args"]).read().split("\n")
        for flag in ("-p", "--strict-mcp-config", "--no-session-persistence", "--permission-mode", "dontAsk"):
            self.assertIn(flag, args)
        self.assertEqual(args[args.index("--tools") + 1], "")
        self.assertEqual(args[args.index("--setting-sources") + 1], "")
        self.assertEqual(args[args.index("--allowedTools") + 1], "mcp__mediashelf__arr_get,mcp__mediashelf__propose_step")
        self.assertEqual(args[args.index("--system-prompt") + 1], "SYS")
        mcp = json.load(open(self.files["mcp"]))["mcpServers"]["mediashelf"]
        self.assertEqual(mcp["url"], self.config.mcp_url)
        self.assertEqual(mcp["headers"]["Authorization"], "Bearer " + "t" * 43)

    def test_prompt_goes_on_stdin_not_argv(self):
        self.post({**self.BODY, "prompt": "--tools=default"})
        args = open(self.files["args"]).read().split("\n")
        self.assertNotIn("--tools=default", args)
        self.assertEqual(open(self.files["stdin"]).read(), "--tools=default")

    def test_secret_and_connectors_kept_from_claude(self):
        self.post(self.BODY)
        env = open(self.files["env"]).read()
        self.assertNotIn("s3cret", env)
        self.assertIn("ENABLE_CLAUDEAI_MCP_SERVERS=false", env)

    def test_api_key_is_not_passed_to_claude(self):
        self.post(self.BODY)
        self.assertNotIn("sk-should-not-leak", open(self.files["env"]).read())

    def test_bad_secret(self):
        self.assertEqual(self.post(self.BODY, secret="nope")[0], 401)

    def test_bad_token(self):
        self.assertEqual(self.post({**self.BODY, "token": "short"})[0], 400)
        self.assertEqual(self.post({**self.BODY, "token": "t" * 40 + '"}x'})[0], 400)

    def test_not_logged_in(self):
        self.assertEqual(self.post(self.BODY, mode="login")[1]["error"], "not_logged_in")

    def test_usage_limit(self):
        self.assertEqual(self.post(self.BODY, mode="limit")[1]["error"], "usage_limit")

    def test_timeout(self):
        self.assertEqual(self.post(self.BODY, mode="slow")[1]["error"], "timeout")

    def test_garbage_output(self):
        self.assertEqual(self.post(self.BODY, mode="garbage")[1]["error"], "failed")

    def test_busy_when_a_run_is_going(self):
        results = []
        t = threading.Thread(target=lambda: results.append(self.post(self.BODY, mode="slow")))
        t.start()
        time.sleep(0.5)
        self.assertEqual(self.post(self.BODY)[1]["error"], "busy")
        t.join()

    def test_client_address_check(self):
        self.assertTrue(fix_runner.allowed_client("172.24.0.5"))
        self.assertTrue(fix_runner.allowed_client("127.0.0.1"))
        self.assertFalse(fix_runner.allowed_client("192.168.5.20"))
        self.assertFalse(fix_runner.allowed_client("8.8.8.8"))


if __name__ == "__main__":
    unittest.main()
