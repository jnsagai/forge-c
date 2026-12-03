"""Opt-in, read-only alternative diagnosis inside an existing maintenance window."""
from __future__ import annotations

import fcntl
import json
import re
from pathlib import Path

import httpx
import yaml

from ..afo.bundle import redact
from ..afo.durable import digest, immutable_json, strict_json
from ..common import REPO_ROOT, sha256_bytes, sha256_file, utc_now
from ..inspection.engine import Store
from ..reliability.observe import attempt_context, from_workspace
from .window_plans import AUTHOR as ORNITH
from .window_plans import STATE, TIER, _keys

SKILL = REPO_ROOT / "factory/skills/afo/maintenance-alternate-diagnosis/SKILL.md"
HYPOTHESES = frozenset(("ALLOCATION_SCOPE", "REQUIREMENT_TEXT", "CHECKER_INTERPRETATION", "INPUT_CONFLICT"))
SOURCE = "inputs/upstream-inputs.yaml"
MAX_SECONDS = 60


def cycle(rows):
    """The current finding can repeat the preceding one, or return after a different one."""
    if len(rows) < 2:
        return None
    current_scope = rows[-1].get("assessment_scope")
    tail = rows[-3:]
    while tail and tail[0].get("assessment_scope") != current_scope:
        tail = tail[1:]
    if len(tail) < 2 or any(row.get("assessment_scope") != current_scope for row in tail):
        return None
    ids = [row["finding_id"] for row in tail]
    if ids[-1] == ids[-2]:
        return "REPEATED"
    if len(ids) == 3 and ids[-1] == ids[0]:
        return "ALTERNATING"
    return None


def engineering_packet(workspace: Path, phase: str) -> dict | None:
    """Select actual failed independent inspections covering the current frozen scope."""
    context = attempt_context(workspace)
    if not context or not context["input_sha256"] or not context["baseline"]:
        return None
    source = next((i for i in context["inputs"] if i["path"] == SOURCE and i.get("role") == "approved_upstream_inputs"), None)
    path = workspace / SOURCE
    if not source or path.resolve() != path or not path.is_file() or path.stat().st_size > 256 * 1024:
        return None
    raw = path.read_bytes()
    if sha256_bytes(raw) != source["sha256"]:
        return None
    allocation = (yaml.safe_load(raw) or {}).get("budgets")
    if not isinstance(allocation, dict) or not allocation:
        return None
    excerpt = redact(json.dumps(allocation, sort_keys=True))
    if len(excerpt) > 4000:
        return None
    observed = [o["gate_cause"] for o in from_workspace(workspace) if o.get("gate_cause")
                and o["gate_cause"]["phase"] == phase and o["gate_cause"]["revision"]]
    if not observed or observed[-1]["reason_code"] not in ("STUCK", "REWORK_BUDGET_EXHAUSTED"):
        return None
    store = Store(workspace)
    baselines = {b["baseline_id"]: b["baseline_hash"] for b in store.baselines(phase)}
    rows = []
    for recorded in store.inspections(phase)[-12:]:
        if (recorded.get("verdict") != "FAIL" or recorded.get("stale_reason")
                or recorded.get("recorded_at", "") < context["created_at"]
                or recorded.get("inspector_role") != f"swe{phase[-1]}-inspector"
                or baselines.get(recorded.get("baseline_id")) != recorded.get("baseline_hash")
                or not re.fullmatch(r"[0-9a-f]{64}", recorded.get("baseline_hash") or "")):
            continue
        facts = []
        for item, status in (recorded.get("items") or {}).items():
            if (status.get("verdict") != "FAIL" or status.get("not_examined") or not status.get("evidence_refs")
                    or not status.get("findings")):
                continue
            description = " ".join(map(str, status["findings"]))
            facts.append({"item": item, "description": redact(" ".join(description.split())[:350])})
        if facts:
            facts.sort(key=lambda fact: fact["item"])
            rows.append({"finding_id": digest(facts), "baseline_sha256": recorded["baseline_hash"],
                         "inspection_id": recorded["inspection_id"],
                         "assessment_scope": digest(recorded.get("item_binding") or recorded.get("checklist_sha256")),
                         "findings": facts[:4]})
    if not rows or rows[-1]["baseline_sha256"] != store.current_hash(phase):
        return None
    return {"scope": {k: observed[-1][k] for k in ("attempt_id", "order_id", "input_sha256", "phase", "target", "baseline",
                                                 "revision")},
            "source": {"ref": SOURCE, "sha256": source["sha256"], "excerpt": excerpt},
            "history": rows[-3:], "previous_hypothesis_kind": "CHECKER_INTERPRETATION"}


def request_ornith(skill: str, packet: dict, timeout: float) -> dict:
    key = _keys(STATE / "secrets/model-service.secrets")["forge-qual"]
    with httpx.Client(timeout=timeout, trust_env=False) as client:
        response = client.post(TIER + "/v1/chat/completions", headers={"Authorization": f"Bearer {key}"},
                               json={"model": ORNITH, "max_tokens": 512, "temperature": 0,
                                     "response_format": {"type": "json_object"},
                                     "messages": [{"role": "system", "content": skill},
                                                  {"role": "user", "content": json.dumps(packet)}]})
        response.raise_for_status()
        message = response.json()["choices"][0]["message"]
        return strict_json(message["content"].encode(), 4096)


def diagnose(root: Path, packet: dict | None, *, enabled: bool, technical_outcome: str | None,
             remaining_s: float, request=request_ornith) -> dict:
    if not enabled or technical_outcome:
        return {"status": "NOT_REQUESTED"}
    if not packet or not packet.get("source"):
        return {"status": "SOURCE_UNAVAILABLE"}
    if not (pattern := cycle(packet["history"])):
        return {"status": "DISTINCT_OR_NEW_FINDING"}
    if remaining_s <= 0:
        return {"status": "BUDGET_EXHAUSTED"}
    scope = packet["scope"]
    key = digest({"order_id": scope["order_id"], "attempt_id": scope["attempt_id"]})
    directory = root / key
    directory.mkdir(parents=True, exist_ok=True)
    with (directory / "request.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        result, intent = directory / "result.json", directory / "intent.json"
        if intent.exists():
            return strict_json(result.read_bytes(), 4096) if result.is_file() else {"status": "CALL_ALREADY_RESERVED"}
        binding = {"scope_sha256": digest(scope), "packet_sha256": digest(packet), "cycle": pattern, "model": ORNITH,
                   "checkpoint": packet["history"][-1]["baseline_sha256"], "at": utc_now()}
        skill = SKILL.read_text()
        timeout = min(remaining_s, MAX_SECONDS)
        immutable_json(intent, {**binding, "timeout_seconds": timeout, "skill_sha256": sha256_file(SKILL)})
        try:
            reply = request(skill, packet, timeout)
            if (set(reply) != {"hypothesis_kind", "hypothesis", "source_ref", "check"} or
                    reply["hypothesis_kind"] not in HYPOTHESES - {packet["previous_hypothesis_kind"]}
                    or reply["source_ref"] != packet["source"]["ref"]
                    or any(not isinstance(reply[k], str) or not 12 <= len(reply[k]) <= 350 for k in ("hypothesis", "check"))):
                outcome = {"status": "INVALID_HYPOTHESIS"}
            else:
                outcome = {"status": "PROPOSED", "hypothesis": {k: redact(reply[k]) for k in reply}}
        except (httpx.HTTPError, OSError, IndexError, KeyError, TypeError, ValueError, RuntimeError):
            outcome = {"status": "MODEL_UNAVAILABLE"}
        record = {**binding, **outcome}
        immutable_json(result, record)
        return record


def allocation_check(source: dict, statement: dict) -> str:
    """Synthetic comparison oracle. Unknown scope requires an engineering decision."""
    scope = source.get("scope")
    if scope not in ("shared", "per_driver") or type(source.get("ram_bytes")) is not int or source["ram_bytes"] <= 0:
        return "OPEN_ENGINEERING_DECISION"
    return "SYMPTOM_ABSENT" if statement == source else "SYMPTOM_PRESENT"


def compare_allocations(cases: list[dict], budget_s: int) -> dict:
    """Replay paired synthetic author outputs with the same inputs, limits and independent check."""
    if type(budget_s) is not int or not 0 < budget_s <= 3600 or not 1 <= len(cases) <= 32:
        raise ValueError("INVALID_COMPARISON_BUDGET_OR_CASE_COUNT")
    results = []
    for case in cases:
        comparisons = {}
        for arm in ("qwen", "qwen_ornith"):
            proposal = case["arms"][arm]
            spent = proposal["elapsed_seconds"]
            if type(spent) is not int or spent < 0:
                raise ValueError("INVALID_ELAPSED_SECONDS")
            verdict = (allocation_check(case["source"], proposal["statement"]) if spent <= budget_s
                       else "BUDGET_EXHAUSTED")
            comparisons[arm] = {"elapsed_seconds": spent, "scope_verdict": verdict,
                                "unrelated_holds": case["unrelated_holds"], "full_product_gate": "NOT_RUN"}
        results.append({"case_id": case["case_id"], "source_sha256": digest(case["source"]), "arms": comparisons})
    return {"evidence_scope": "synthetic_offline", "budget_seconds_per_arm": budget_s, "results": results}
