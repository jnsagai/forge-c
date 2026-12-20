"""One external, advisory-only classification. No factory tools or provider fallback."""

import asyncio
import json
import os
import re
import subprocess
import tempfile
from pathlib import Path

import httpx

FAULTS = frozenset({
    "readiness_failure", "stage_stall", "queue_stall", "mcp_handshake_failure", "disk_pressure",
    "store_not_writable", "db_not_writable", "ram_pressure", "gpu_pressure", "dashboard_down",
    "unknown", "multiple_faults", "maintenance_wait", "unchanged_progress",
})
OPTIONS = {
    "category": ["availability", "stalled_progress", "dependency", "storage", "resources", "maintenance", "unknown"],
    "next_check": [
        "fabro_readiness", "stage_events", "queue_age", "mcp_handshake", "incident_database", "storage_capacity",
        "store_permissions", "host_memory", "gpu_memory", "dashboard_health", "maintenance_receipt", "operator_review",
    ],
}
SCHEMA = {
    "type": "object",
    "properties": {k: {"type": "string", "enum": v} for k, v in OPTIONS.items()},
    "required": list(OPTIONS),
    "additionalProperties": False,
}
LIMIT_SECONDS = 75


def _validate(facts: dict) -> None:
    if not isinstance(facts, dict) or set(facts) != {"status", "reason", "counts", "active_count", "faults"}:
        raise ValueError("invalid fact fields")
    counts, faults = facts["counts"], facts["faults"]
    if (
        facts["status"] not in ("DEGRADED", "UNAVAILABLE")
        or facts["reason"] not in FAULTS
        or not isinstance(counts, dict)
        or not counts.keys() <= {"HEALTHY", "UNKNOWN", "DEGRADED", "DOWN"}
        or any(type(n) is not int or not 0 <= n <= 1_000_000 for n in [facts["active_count"], *counts.values()])
        or not isinstance(faults, list)
        or len(faults) > len(FAULTS)
        or any(f not in FAULTS for f in faults)
    ):
        raise ValueError("invalid fact values")


def _codex(model: str, prompt: str) -> str:
    allowed = ("HOME", "PATH", "CODEX_HOME", "CODEX_API_KEY")
    with tempfile.TemporaryDirectory() as work, tempfile.TemporaryDirectory() as metadata:
        schema = Path(metadata) / "schema.json"
        schema.write_text(json.dumps(SCHEMA), encoding="utf-8")
        result = subprocess.run(
            [
                "codex", "exec", "--model", model, "--sandbox", "read-only", "--skip-git-repo-check",
                "--ignore-user-config", "--ephemeral", "--disable", "shell_tool", "-c", "agents.enabled=false",
                "-c", 'web_search="disabled"', "-c", 'approval_policy="never"', "--output-schema", str(schema), "-",
            ],
            input=prompt, text=True, cwd=work, timeout=LIMIT_SECONDS, check=True,
            env={k: os.environ[k] for k in allowed if k in os.environ}, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
        )
        return result.stdout


async def _http(backend: str, model: str, prompt: str) -> str:
    headers: dict[str, str] = {}
    body: dict
    if backend == "local":
        url = os.environ["FORGE_ADVISORY_LOCAL_URL"]
        if not re.fullmatch(r"http://(?:127\.0\.0\.1|\[::1\]):[0-9]{1,5}/v1/chat/completions", url):
            raise ValueError("loopback endpoint required")
        body = {"model": model, "messages": [{"role": "user", "content": prompt}], "max_tokens": 512}
    else:
        url = "https://api.openai.com/v1/responses"
        headers["Authorization"] = "Bearer " + os.environ["OPENAI_API_KEY"]
        body = {
            "model": model, "input": prompt, "store": False, "tools": [], "max_output_tokens": 512,
            "text": {"format": {"type": "json_schema", "name": "ops_advisory", "schema": SCHEMA, "strict": True}},
        }
    async with asyncio.timeout(LIMIT_SECONDS), httpx.AsyncClient(trust_env=False, timeout=LIMIT_SECONDS) as client:
        async with client.stream("POST", url, headers=headers, json=body) as response:
            response.raise_for_status()
            raw = bytearray()
            async for chunk in response.aiter_bytes():
                if len(raw) + len(chunk) > 65536:
                    raise ValueError("oversized response")
                raw.extend(chunk)
    data = json.loads(raw)
    if backend == "local":
        [choice] = data["choices"]
        if choice["finish_reason"] != "stop" or choice["message"].get("tool_calls"):
            raise ValueError("incomplete response")
        return choice["message"]["content"]
    if data["status"] != "completed":
        raise ValueError("incomplete response")
    [message] = [item for item in data["output"] if item["type"] != "reasoning"]
    [part] = message["content"]
    if message["type"] != "message" or part["type"] != "output_text":
        raise ValueError("unexpected response")
    return part["text"]


def _unique(items: list[tuple]) -> dict:
    if len(dict(items)) != len(items):
        raise ValueError("duplicate key")
    return dict(items)


def diagnose(backend: str, model: str, facts: dict) -> dict[str, str]:
    """Accept aggregate facts only. Return two operator hints or a sanitized failure."""
    try:
        if backend not in ("codex", "openai", "local") or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._:/-]{0,127}", model):
            raise ValueError("invalid route")
        _validate(facts)
        skill = Path(__file__).with_name("SKILL.md").read_text(encoding="utf-8")
        prompt = f"{skill}\nAllowed values: {json.dumps(OPTIONS)}\nObservation: {json.dumps(facts, sort_keys=True)}"
        raw = _codex(model, prompt) if backend == "codex" else asyncio.run(_http(backend, model, prompt))
        result = json.loads(raw, object_pairs_hook=_unique)
        if not isinstance(result, dict) or result.keys() != OPTIONS.keys() or any(result[k] not in v for k, v in OPTIONS.items()):
            raise ValueError("invalid advisory")
        return result
    except (OSError, LookupError, ValueError, TypeError, AttributeError, RuntimeError,
            httpx.HTTPError, httpx.InvalidURL, subprocess.SubprocessError):
        raise RuntimeError("advisory unavailable") from None
