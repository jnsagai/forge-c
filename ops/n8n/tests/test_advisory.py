"""Offline advisory adapter contract, including an isolated stand-in CLI."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx

from ops.n8n import advisory

FACTS = {
    "status": "DEGRADED", "reason": "stage_stall", "counts": {"DEGRADED": 1, "HEALTHY": 2},
    "active_count": 1, "faults": ["stage_stall"],
}
ANSWER = {"category": "stalled_progress", "next_check": "stage_events"}
LOCAL = "http://127.0.0.1:8080/v1/chat/completions"


class AdvisoryTests(unittest.TestCase):
    def test_codex_contract(self):
        with tempfile.TemporaryDirectory() as folder:
            cli = Path(folder) / "codex"
            cli.write_text(f"""#!{sys.executable}
import json, os, sys
from pathlib import Path
assert not list(Path.cwd().iterdir())
assert "FORGE_SUPERVISOR_TOKEN" not in os.environ and "OPENAI_API_KEY" not in os.environ
args = sys.argv[1:]
assert args[:5] == ["exec", "--model", "test-model", "--sandbox", "read-only"]
assert "--ephemeral" in args and "--ignore-user-config" in args
assert args[args.index("--disable") + 1] == "shell_tool" and args[-1] == "-"
schema = json.loads(Path(args[args.index("--output-schema") + 1]).read_text())
assert not schema["additionalProperties"]
prompt = sys.stdin.read()
assert "stage_stall" in prompt and "forge-ops-advisory" in prompt
print(json.dumps({ANSWER!r}))
""")
            cli.chmod(0o700)
            with patch.dict(os.environ, {"PATH": folder, "OPENAI_API_KEY": "unused", "FORGE_SUPERVISOR_TOKEN": "unused"}):
                self.assertEqual(advisory.diagnose("codex", "test-model", FACTS), ANSWER)

    def test_failures_never_fall_back_or_print_payload(self):
        with patch.object(advisory, "_http") as http, patch.object(
            advisory.subprocess, "run", side_effect=subprocess.TimeoutExpired("private", 75)
        ) as run:
            with self.assertRaisesRegex(RuntimeError, "^advisory unavailable$"):
                advisory.diagnose("codex", "test-model", FACTS)
            self.assertEqual(run.call_args.kwargs["timeout"], 75)
            http.assert_not_called()

    def test_bad_fact_or_route_cannot_reach_provider(self):
        with patch.object(advisory, "_codex") as cli, patch.object(advisory, "_http") as http:
            for changes in [
                {"status": "HEALTHY"}, {"prompt": "private"}, {"faults": ["other"]}, {"reason": "private"},
                {"active_count": True}, {"counts": {"id": 0}}, {"counts": {"UNKNOWN": -1}},
            ]:
                with self.assertRaises(RuntimeError):
                    advisory.diagnose("codex", "test", {**FACTS, **changes})
            for backend, model in [("other", "x"), ("codex", "--help"), ("local", "x\ny")]:
                with self.assertRaises(RuntimeError):
                    advisory.diagnose(backend, model, FACTS)
            cli.assert_not_called()
            http.assert_not_called()

    def test_reject_unconstrained_output(self):
        for raw in [
            "free text", "null", json.dumps({**ANSWER, "notes": "private"}), json.dumps({"category": "unknown"}),
            json.dumps({**ANSWER, "next_check": "do anything"}),
            '{"category":"private","category":"unknown","next_check":"operator_review"}',
        ]:
            with patch.object(advisory, "_codex", return_value=raw), self.assertRaises(RuntimeError):
                advisory.diagnose("codex", "test", FACTS)

    def call_http(self, backend, response):
        calls = []

        def respond(request):
            calls.append(request)
            return response

        client = httpx.AsyncClient(transport=httpx.MockTransport(respond))
        with patch.object(advisory.httpx, "AsyncClient", return_value=client) as factory, patch.dict(
            os.environ, {"OPENAI_API_KEY": "unused", "FORGE_ADVISORY_LOCAL_URL": LOCAL}
        ):
            self.assertEqual(advisory.diagnose(backend, "test-model", FACTS), ANSWER)
            self.assertFalse(factory.call_args.kwargs["trust_env"])
        [request] = calls
        self.assertEqual(json.loads(request.content)["model"], "test-model")
        return request

    def test_local_loopback_and_no_credentials(self):
        response = {"choices": [{"finish_reason": "stop", "message": {"content": json.dumps(ANSWER)}}]}
        request = self.call_http("local", httpx.Response(200, json=response))
        self.assertEqual(str(request.url), LOCAL)
        self.assertNotIn("authorization", request.headers)
        for url in ["http://example.test:80/v1/chat/completions", LOCAL + "?q=1", LOCAL.replace("127.", "127.0.0.1@10.")]:
            with patch.dict(os.environ, {"FORGE_ADVISORY_LOCAL_URL": url}), patch.object(advisory.httpx, "AsyncClient") as client:
                with self.assertRaises(RuntimeError):
                    advisory.diagnose("local", "qwen", FACTS)
                client.assert_not_called()

    def test_openai_responses(self):
        message = {"type": "message", "content": [{"type": "output_text", "text": json.dumps(ANSWER)}]}
        response = {"status": "completed", "output": [{"type": "reasoning"}, message]}
        req = self.call_http("openai", httpx.Response(200, json=response))
        self.assertEqual(str(req.url), "https://api.openai.com/v1/responses")
        body = json.loads(req.content)
        self.assertEqual(body["tools"], [])
        self.assertTrue(body["text"]["format"]["strict"])
        self.assertFalse(body["store"])
        self.assertEqual(body["max_output_tokens"], 512)

    def test_malformed_overlarge_or_failed_response(self):
        for response in [
            httpx.Response(400, text="private"), httpx.Response(200, content=b"x" * 65537),
            httpx.Response(200, json={"status": "incomplete"}), httpx.Response(200, json={"status": "completed", "output": []}),
        ]:
            with self.assertRaisesRegex(RuntimeError, "^advisory unavailable$"):
                self.call_http("openai", response)
