"""EXP-001 contract section 8: a fake llama.cpp worker, a real HTTP server on 127.0.0.1 serving `/apply-template`,
`/tokenize`, `/v1/models` and `/v1/chat/completions`. The real `request_measurement.measure` and the real HTTP
clients of the gateway and of the replay sender talk to it; it records what it was asked, in order."""
from __future__ import annotations

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from forge_factory.afo.durable import digest


class FakeLlama:
    """`kind` shapes the completion: stop, length, none (no finish reason), 500, timeout (sleeps `delay`).
    `scale` is tokens per character for `/tokenize` (a large scale makes every request too big to fit)."""

    def __init__(self, calls: list, *, kind: str = "stop", scale: float = 0.25, delay: float = 5.0):
        self.calls, self.kind, self.scale, self.delay = calls, kind, scale, delay
        self.measured: list[str] = []
        self.completions: list[dict] = []
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def _reply(self, status, value):
                raw = json.dumps(value).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                try:
                    self.wfile.write(raw)
                except OSError:  # the client gave up (deadline)
                    pass

            def do_GET(self):
                if self.path == "/v1/models":
                    return self._reply(200, {"data": [{"id": "fixture"}]})
                return self._reply(404, {"error": "not found"})

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
                if self.path == "/apply-template":
                    fake.calls.append("measure")
                    fake.measured.append(digest(body))
                    text = "".join(m.get("content", "") for m in body.get("messages", []))
                    return self._reply(200, {"prompt": "<|template|>" + text})
                if self.path == "/tokenize":
                    count = max(1, int(len(body.get("content", "")) * fake.scale))
                    return self._reply(200, {"tokens": list(range(count))})
                if self.path == "/v1/chat/completions":
                    fake.calls.append("post")
                    fake.completions.append(body)
                    if fake.kind == "timeout":
                        time.sleep(fake.delay)
                    choice = {"message": {"content": "{}"}}
                    if fake.kind in ("stop", "length"):
                        choice["finish_reason"] = fake.kind
                    return self._reply(500 if fake.kind == "500" else 200, {
                        "choices": [choice], "usage": {"prompt_tokens": 9, "completion_tokens": 3}})
                return self._reply(404, {"error": "not found"})

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *exc):
        self.server.shutdown()
        self.server.server_close()
