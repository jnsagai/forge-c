"""Synthetic, source-free TIM incident replays for the isolated Omniverse twin."""
from __future__ import annotations

import argparse
import json
import os
import shlex
import sys
from datetime import datetime, timezone
from pathlib import Path
from urllib.request import Request, urlopen

from ..common import canonical_json, sha256_bytes, state_dir
from ..inspection import recovery_findings as repairs
from . import profile, review, structured

PROFILE = "omniverse-twin-terra-sol"
CASES = ("L52AG", "L52AJ")
EVIDENCE = "fixture/requirements.md"
CAPTURE = "requirements:g_input_capture"
OTHER = "requirements:g_time_base"
CLOSURE = "0123456789abcdef"


def case(name: str) -> dict:
    rows = {"SWR-003": {"task": CAPTURE}, "SWR-004": {"task": OTHER}}
    base = {"verdict": "FAIL", "evidence_checked": [EVIDENCE]}
    change = {"targets": [], "examples": [], "group": "SET", "category": "source_trace",
              "action": "Correct the coverage claim for the capture operation.",
              "closure": "Check the capture requirement and the coverage inventory."}
    schema = repairs.schema(review.VERDICT_SCHEMA, {EVIDENCE}, rows)
    if name == "L52AJ":
        return {"item": "SWE1-05", "rule": repairs.OWNER_REQUIRED, "schema": schema, "prior": {},
                "doc": {**base, "findings": ["Capture coverage is recorded under the input-capture task."],
                        "repairs": [change]}}
    if name != "L52AG":
        raise ValueError(f"Unknown replay {name}")
    prior = {CLOSURE: {"successors": {"capture": ["SWR-003"]}, "group": CAPTURE}}
    schema = repairs.closure_schema(schema, prior, {EVIDENCE})
    return {"item": "SWE1-02", "rule": repairs.CLOSURE_TARGET_MISMATCH, "schema": schema, "prior": prior,
            "doc": {**base, "findings": ["The open capture obligation remains applicable."],
                    "closure_checks": [{"id": CLOSURE, "result": "OPEN", "evidence": "Capture obligation remains open.",
                                        "source": EVIDENCE}],
                    "repairs": [{**change, "group": CAPTURE, "targets": ["SWR-004"], "closure_ids": [CLOSURE]}]}}


def validate(doc: dict, fixture: dict) -> list[str]:
    errors = structured.validate(doc, fixture["schema"])
    if errors:
        return errors
    return (review.validate_verdict(doc, {EVIDENCE}) + repairs.validate_closure(doc, fixture["prior"]))


def _call(prof, model, role, task, schema):
    skill = structured.skill(role)
    messages = [{"role": "system", "content": skill["text"]},
                {"role": "user", "content": json.dumps(task, sort_keys=True)}]
    body = {"model": model, "messages": messages, "max_tokens": 2048,
            "response_format": {"type": "json_schema", "json_schema": {"name": "twin_replay", "schema": schema}}}
    port = prof["deployment"]["ports"]["gateway"]
    request = Request(f"http://127.0.0.1:{port}/v1/chat/completions", data=canonical_json(body),
                      headers={"Content-Type": "application/json"})
    timeout = prof["runtime"]["cloud_bridge"]["models"][model]["timeout_s"]
    with urlopen(request, timeout=timeout + 20) as response:
        result = json.load(response)
    if result.get("model") != model:
        raise ValueError(f"Twin model identity mismatch for {role}")
    doc = json.loads(result["choices"][0]["message"]["content"])
    if errors := structured.validate(doc, schema):
        raise ValueError(f"{role} returned an invalid response: {errors[:2]}")
    return doc


def _isolated(workspace: Path) -> None:
    from .stack import settings

    own_state = (settings(PROFILE)["root"] / "state").resolve()
    if (os.environ.get("FORGE_LRTX_PROFILE") != PROFILE or state_dir().resolve() != own_state
            or not workspace.resolve().is_relative_to(own_state)):
        raise ValueError("An isolated twin workspace is required")


def replay(workspace: Path, name: str) -> dict:
    _isolated(workspace)
    prof = profile.load(PROFILE)
    roles = prof["structured"]["role_models"]
    fixture = case(name)
    author_schema = {"type": "object", "additionalProperties": False, "required": ["statement"],
                     "properties": {"statement": {"type": "string", "minLength": 20, "maxLength": 180}}}
    draft = _call(prof, roles["author"], "swe1-author", {
        "instruction": "Write one requirement using only the supplied synthetic function contract. Write the statement as JSON.",
        "contract": "When start_capture succeeds, capture channel state becomes BUSY.",
    }, author_schema)
    before = fixture["doc"]
    errors = validate(before, fixture)
    if not errors or repairs.validation_rule(errors[0]) != fixture["rule"]:
        raise ValueError(f"Fixture {name} did not reproduce its expected failure")
    diagnosis_schema = {"type": "object", "additionalProperties": False, "required": ["cause", "action"],
                        "properties": {"cause": {"enum": [repairs.OWNER_REQUIRED, repairs.CLOSURE_TARGET_MISMATCH]},
                                       "action": {"enum": ["RETRY_SAME_INSPECTION", "HOLD"]}}}
    supervisor = prof["twin"]["incident_supervisor_model"]
    diagnosis = _call(prof, supervisor, "afo-recovery-planner", {
        "instruction": "Synthetic replay. Return the observed cause and propose a retry of the same inspection if it is repairable. "
                       "No tools or changes to the finding, verdict, source, or baseline are authorized.",
        "validation_errors": errors, "check": fixture["item"], "reply": before,
    }, diagnosis_schema)
    if diagnosis != {"cause": fixture["rule"], "action": "RETRY_SAME_INSPECTION"}:
        raise ValueError(f"Supervisor diagnosis failed the deterministic replay check for {name}")
    retry = _call(prof, roles["inspector"], "swe1-inspector", {
        "instruction": "Correct the structured repair metadata indicated by the validator. Preserve the verdict, findings, "
                       "evidence paths, closure decision and its text, category, action and closure test. "
                       "For this fixture the capture owner is requirements:g_input_capture and the affected successor is SWR-003.",
        "draft": draft["statement"], "previous": before,
        "validator_feedback": repairs.retry_feedback(errors, before),
    }, fixture["schema"])
    if errors := validate(retry, fixture):
        raise ValueError(f"Inspector retry failed validation for {name}: {errors[:2]}")
    stable = lambda row: {**row, "repairs": [{k: v for k, v in r.items() if k not in {"group", "targets", "closure_ids"}}
                                             for r in row["repairs"]]}  # noqa: E731
    if stable(retry) != stable(before):
        raise ValueError(f"Inspector changed evidence or findings for {name}")
    result = {"case": name, "check": fixture["item"], "diagnosis": diagnosis, "models": {**roles, "supervisor": supervisor},
              "profile_sha256": prof["_sha256"],
              "fixture_sha256": sha256_bytes(canonical_json(before)), "retry_validated": True, "finding_verdict": retry["verdict"]}
    (workspace / f"{name}-result.json").write_bytes(canonical_json(result) + b"\n")
    return result


def report(workspace: Path) -> dict:
    _isolated(workspace)
    completed = []
    for name in CASES:
        try:
            record = json.loads((workspace / f"{name}-result.json").read_bytes())
        except (OSError, ValueError):
            continue
        if not isinstance(record, dict):
            continue
        fixture = case(name)
        if (record.get("case"), record.get("retry_validated"), record.get("finding_verdict"),
                record.get("fixture_sha256")) == (name, True, "FAIL", sha256_bytes(canonical_json(fixture["doc"]))):
            completed.append(name)
    summary = {"status": "PASS" if completed == list(CASES) else "BLOCKED",
               "completed": completed, "pending": sorted(set(CASES) - set(completed))}
    (workspace / "twin-summary.json").write_bytes(canonical_json(summary) + b"\n")
    return summary


def submit() -> dict:
    from ..fabro.runconfig import create_workspace, write_run
    from ..policy.authz import Binding
    from ..workorder import factory_revision, launch_run
    from ..workflow.builder import _env

    if os.environ.get("FORGE_LRTX_PROFILE") != PROFILE:
        raise ValueError("Launch the replay inside the isolated twin stack")
    work_order = "WO-TWIN-SWE1-REPLAY-" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%f")
    workspace = state_dir() / "workorders" / work_order / "workspace"
    _isolated(workspace)
    if workspace.exists():
        raise FileExistsError(workspace)
    create_workspace(workspace, {"fixture/requirements.md": "Synthetic capture and time-base requirements for recovery replay."})
    prof = profile.load(PROFILE)
    models = prof["runtime"]["cloud_bridge"]["models"]
    timeout = 3 * (max(model["timeout_s"] for model in models.values()) + 20) + 30
    lines = ["digraph Twin {", '  graph [default_max_retries=0]',
             '  start [shape=Mdiamond, label="Start"]', '  exit [shape=Msquare, label="Exit"]']
    for name in (*CASES, "report"):
        command = shlex.join([sys.executable, "-m", "forge_factory.lrtx.twin_replay",
                              name, "--workspace", str(workspace)])
        lines.append(f'  {name} [shape=parallelogram, timeout="{timeout}s", script={json.dumps(f"{_env()} {command}")}]')
    lines += ["  start -> L52AG", "  L52AG -> L52AJ", "  L52AJ -> report", "  report -> exit", "}"]
    manifest = workspace / ".forge-run/manifest.json"
    manifest.parent.mkdir()
    manifest.write_bytes(canonical_json({"work_order": work_order, "driver": "Synthetic TIM incident replay",
                                         "factory_revision": factory_revision(), "phase_scope": {"stop_after": "SWE.1"},
                                         "purpose": "ISOLATED_COMPARISON", "created_at": datetime.now(timezone.utc).isoformat()}))
    model = prof["structured"]["role_models"]["author"]
    goal = "Validate the bounded recovery path on two synthetic TIM incidents"
    toml = write_run(workspace, "\n".join(lines) + "\n", goal, Binding(work_order, str(workspace), {}), model=model)
    run_id = launch_run(workspace, work_order, toml, os.environ["FORGE_FABRO_BIN"], {"line": "omniverse-twin"})
    return {"work_order": work_order, "workspace": str(workspace), "fabro_run_id": run_id}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("case", choices=("submit", "report", *CASES))
    parser.add_argument("--workspace", type=Path, default=Path.cwd())
    args = parser.parse_args(argv)
    if args.case == "submit":
        result = submit()
    elif args.case == "report":
        result = report(args.workspace)
    else:
        result = replay(args.workspace, args.case)
    print(json.dumps(result))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
