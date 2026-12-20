"""Opt-in n8n CLI smoke test. Temporary database, loopback HTTP/SMTP, no model credentials."""

import email
import email.policy
import json
import os
import secrets
import shutil
import socket
import socketserver
import subprocess
import threading
import time
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock

import uvicorn

from ops.n8n.gateway import create_app
from ops.n8n.router import Policy, Router

ROOT = Path(__file__).resolve().parents[1]
LOCAL = "127.0.0.1"


class Sink(socketserver.StreamRequestHandler):
    """Minimal local SMTP recipient. Captured messages never leave this process."""

    def handle(self):
        self.wfile.write(b"220 localhost ESMTP\r\n")
        while line := self.rfile.readline():
            if line.startswith(b"QUIT"):
                self.wfile.write(b"221 Bye\r\n")
                break
            if line.startswith(b"DATA"):
                self.wfile.write(b"354 Send\r\n")
                raw = bytearray()
                while (line := self.rfile.readline()) and line != b".\r\n":
                    raw.extend(line)
                self.server.messages.append(email.message_from_bytes(bytes(raw), policy=email.policy.default).get_content())
            self.wfile.write(b"250 localhost\r\n")


def run_flows(home, token, http_port, smtp_port):
    cli = shutil.which("n8n")
    if not cli:
        raise RuntimeError("The optional smoke test needs n8n on PATH")
    env = {
        "HOME": str(home), "PATH": os.environ["PATH"], "N8N_USER_FOLDER": str(home / "user"),
        "N8N_DIAGNOSTICS_ENABLED": "false", "N8N_VERSION_NOTIFICATIONS_ENABLED": "false",
        "N8N_TEMPLATES_ENABLED": "false", "N8N_PERSONALIZATION_ENABLED": "false",
        "N8N_COMMUNITY_PACKAGES_ENABLED": "false", "N8N_BLOCK_ENV_ACCESS_IN_NODE": "true",
    }

    def invoke(*args):
        subprocess.run([cli, *args], cwd=home, env=env, check=True, timeout=120, stdout=subprocess.DEVNULL)

    credentials = [
        {"id": "testGatewayAuth", "name": "loopback", "type": "httpHeaderAuth",
         "data": {"name": "Authorization", "value": "Bearer " + token}},
        {"id": "testMailSink", "name": "capture", "type": "smtp",
         "data": {"host": LOCAL, "port": smtp_port, "secure": False, "disableStartTls": True, "user": "", "password": ""}},
    ]
    (home / "credentials.json").write_text(json.dumps(credentials))
    flows = home / "flows"
    flows.mkdir()
    for path in (ROOT / "workflows").glob("*.json"):
        doc = json.loads(path.read_text())
        doc["id"] = {"forge-c-supervision": "testOperatorFlow", "forge-c-digest": "testDailySummary"}[path.stem]
        for node in doc["nodes"]:
            if node["type"].endswith(".httpRequest"):
                url = node["parameters"]["url"]
                assert url.startswith("http://forge-supervisor:8787/v1/")
                node["parameters"]["url"] = url.replace("forge-supervisor:8787", f"{LOCAL}:{http_port}")
                cred = credentials[0]
            elif node["type"].endswith(".emailSend"):
                cred = credentials[1]
            else:
                continue
            node["credentials"] = {cred["type"]: {"id": cred["id"], "name": cred["name"]}}
        (flows / path.name).write_text(json.dumps(doc))
    invoke("import:credentials", "--input=./credentials.json")
    invoke("import:workflow", "--separate", "--input=./flows/")
    invoke("execute", "--id=testOperatorFlow")
    invoke("execute", "--id=testDailySummary")


def smoke():
    with TemporaryDirectory() as tmp, socket.socket() as listener, socketserver.TCPServer((LOCAL, 0), Sink) as smtp:
        home = Path(tmp)
        token = secrets.token_hex(32)
        health = home / "health.json"
        health.write_text(json.dumps({
            "status": "DEGRADED", "last_poll": datetime.now(UTC).isoformat(), "active_incidents": [],
            "components": [{"id": "fabro-queue:queued_run_age", "status": "DEGRADED", "fault_type": "QUEUE_STALL"}],
        }))
        provider = Mock(return_value={"category": "stalled_progress", "next_check": "queue_age"})
        router = Router(health, home / "cache.db", Policy.load(ROOT / "policy.codex.example.json"), provider=provider)
        listener.bind((LOCAL, 0))
        server = uvicorn.Server(uvicorn.Config(create_app(router, token), log_level="warning"))
        worker = threading.Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True)
        worker.start()
        smtp.messages = []
        threading.Thread(target=smtp.serve_forever, daemon=True).start()
        try:
            deadline = time.monotonic() + 10
            while not server.started:
                if time.monotonic() >= deadline:
                    raise RuntimeError("test gateway did not start")
                time.sleep(0.05)
            run_flows(home, token, listener.getsockname()[1], smtp.server_address[1])
            provider.assert_called_once()
            assert provider.call_args.args[:2] == ("codex", "gpt-6.1-terra")
            assert len(smtp.messages) == 2 and "queue_age" in smtp.messages[0]
            assert "Assessments: 1" in smtp.messages[1] and "Advisories: 1" in smtp.messages[1]
            print("PASS: one synthetic advisory, one incident email and one digest captured on loopback")
        finally:
            server.should_exit = True
            smtp.shutdown()
            worker.join(timeout=5)


if __name__ == "__main__":
    smoke()
