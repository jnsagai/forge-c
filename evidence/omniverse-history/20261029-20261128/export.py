#!/usr/bin/env python3
"""Export the public operational projection on the Omniverse host."""
import argparse
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
import gzip
import hashlib
import json
import math
from pathlib import Path
import re
import sqlite3
import subprocess


LABEL = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_.:+-]{0,119}")
MODEL = re.compile(r"(?:hf\.co/ornith-ai/Ornith-[a-zA-Z0-9_.:-]+|(?:qwen|ornith|gpt|claude|llama|ollama|local)[a-zA-Z0-9_.:/+-]{0,119})", re.I)
WORK_ORDER = re.compile(r"WO-[a-zA-Z0-9_-]{1,155}")
ATTEMPT_KEY = re.compile(r"defect:CAPA-[0-9]+(?:#[a-zA-Z0-9-]{1,55})?")
ANCHOR = re.compile(r"\b(?:L?CAPA-[0-9]+|RPR-[0-9]+|SWE[1-6]-[0-9]+|SWR-[0-9]+|SQ-[0-9]+|OP-[a-f0-9]{12,24})\b")
UTC = timezone.utc


def timestamp(value):
    try:
        if isinstance(value, datetime):
            dt = value
        elif isinstance(value, (int, float)) and not isinstance(value, bool):
            dt = datetime.fromtimestamp(value, UTC)
        elif isinstance(value, str) and re.fullmatch(r"20\d{10}", value):
            dt = datetime.strptime(value, "%Y%m%d%H%M").replace(tzinfo=UTC)
        elif isinstance(value, str):
            dt = datetime.fromisoformat(value.removesuffix("Z") + ("+00:00" if value.endswith("Z") else ""))
        else:
            return None
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=UTC)
        return dt.astimezone(UTC)
    except (ValueError, TypeError, OverflowError, OSError):
        return None


def iso(dt):
    return dt.isoformat(timespec="microseconds").replace("+00:00", "Z")


def label(value):
    if not isinstance(value, str):
        return None
    if re.search(r"(?i)(?:^sk-|^gh[pousr]_|^github_pat_|^AKIA[0-9A-Z]{16}$|^eyJ|bearer|password|credential|private.key)", value):
        return None
    return value if LABEL.fullmatch(value) else None


def model(value):
    return value if isinstance(value, str) and MODEL.fullmatch(value) and label(value.replace("/", "-")) else None


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def reason(value):
    if not isinstance(value, str) or not value:
        return {}
    result = {"reason_sha256": digest(value)}
    code = re.match(r"^([A-Z][A-Z0-9_]{2,80})(?=[: .(]|$)", value)
    if code:
        result["reason_code"] = label(code[1])
    elif value.lower().startswith("rework budget exhausted"):
        result["reason_code"] = "REWORK_BUDGET_EXHAUSTED"
    anchors = sorted(set(ANCHOR.findall(value)))
    if anchors:
        result["reason_refs"] = anchors
    return result


def reference_hash(value):
    return digest(value) if isinstance(value, str) and value else None


def fields(obj, names):
    if not isinstance(obj, dict):
        return {}
    out = {}
    for k in names.split():
        v = obj.get(k)
        if isinstance(v, bool) or isinstance(v, int) or isinstance(v, float) and math.isfinite(v):
            out[k] = v
        elif (v := (model(v) if k in ("model", "from_model", "to_model", "model_profile") else label(v))) is not None:
            out[k] = v
    return out


def seq(value):
    return value if isinstance(value, list) else []


def sub(obj, key):
    value = obj.get(key)
    return value if isinstance(value, dict) else {}


def decoded(raw):
    try:
        obj = json.loads(raw)
        return obj if isinstance(obj, dict) else {}
    except (ValueError, TypeError, UnicodeError):
        return {}


def label_list(value):
    return [item for v in seq(value) if (item := label(v)) is not None]


class Export:
    def __init__(self, root, output, until):
        self.root = root
        self.output = output
        self.until = until
        self.since = until - timedelta(days=30)
        self.data = defaultdict(list)
        self.coverage = defaultdict(Counter)
        self.sources = {}
        self.missing = []
        self.malformed = Counter()

    def includes(self, when):
        dt = timestamp(when)
        return dt is not None and self.since <= dt < self.until

    def add(self, name, when, row, *, time_basis="source"):
        stats = self.coverage[name]
        dt = timestamp(when)
        stats["seen"] += 1
        if dt is None:
            stats["undated"] += 1
        elif dt < self.since:
            stats["before_window"] += 1
        elif dt >= self.until:
            stats["at_or_after_cutoff"] += 1
        else:
            if time_basis != "source":
                stats[time_basis] += 1
            self.data[name].append({**row, "at": iso(dt), "time_basis": time_basis})

    def jsonl(self, path):
        if not path.is_file() or path.is_symlink():
            self.missing.append(str(path.relative_to(self.root)))
            return
        with path.open("rb") as handle:
            for line in handle:
                row = decoded(line)
                if row:
                    yield row
                elif line.strip():
                    self.malformed[str(path.relative_to(self.root))] += 1

    def database(self, path, specs, prefix=""):
        rel = str(path.relative_to(self.root))
        if not path.is_file():
            self.missing.append(rel)
            return
        with sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=12) as db:
            db.row_factory = sqlite3.Row
            db.execute("BEGIN")
            existing = {r[0] for r in db.execute("SELECT name FROM sqlite_schema WHERE type='table'")}
            order_dates = {}
            experience_dates = {}
            job_dates = {}
            if "afo_work_orders" in existing:
                order_dates = dict(db.execute("SELECT order_id,created_utc FROM afo_work_orders"))
                for t in ("afo_local_agent_jobs", "afo_product_jobs"):
                    if t in existing:
                        for job, raw in db.execute(f"SELECT job_id,record FROM {t}"):
                            d = decoded(raw)
                            job_dates[job] = d.get("created_epoch") or order_dates.get(d.get("order_id"))
            if "job_experience" in existing:
                experience_dates = dict(db.execute("SELECT experience_id,created_at FROM job_experience"))
            for table, spec in specs.items():
                name = prefix + table
                self.sources[name] = f"{rel}#{table}"
                if table not in existing:
                    self.missing.append(self.sources[name])
                    continue
                dates, keep, derived = spec
                for source in db.execute(f'SELECT * FROM "{table}" ORDER BY rowid'):
                    row = dict(source)
                    rec = decoded(row.get("record") or row.get("envelope"))
                    d = {**rec, **row}
                    when = next((d.get(k) for k in dates.split() if timestamp(d.get(k))), None)
                    basis = "source"
                    if when is None and d.get("order_id") in order_dates:
                        when = order_dates[d["order_id"]]
                        basis = "linked_order_creation"
                    if when is None and job_dates.get(d.get("job_id")):
                        when = job_dates[d["job_id"]]
                        basis = "linked_job_creation"
                    experience = d.get("experience_id") or d.get("experience_ref")
                    if when is None and experience in experience_dates:
                        when = experience_dates[experience]
                        basis = "linked_experience_creation"
                    if when is None and table in {"afo_independent_decisions", "afo_execution_evidence", "afo_mission_counters",
                                                   "afo_mission_orders", "afo_semantic_proposals", "cre_breakers"}:
                        when = self.until - timedelta(microseconds=1)
                        basis = "undated_snapshot"
                    p = fields(d, keep)
                    if "reason" in d:
                        p.update(reason(d["reason"]))
                    if derived:
                        p.update(derived(d, rec))
                    self.add(name, when, p, time_basis=basis)

    def write(self):
        self.output.mkdir(parents=True, exist_ok=True)
        catalog = {}
        for name, counts in sorted(self.coverage.items()):
            rows = sorted(self.data[name], key=lambda x: x["at"])
            filename = f"{name}.jsonl" + (".gz" if len(rows) >= 3000 else "")
            path = self.output / filename
            with path.open("wb") as target:
                handle = gzip.GzipFile(filename="", mode="wb", fileobj=target, mtime=0) if path.suffix == ".gz" else target
                with handle:
                    for row in rows:
                        handle.write((json.dumps(row, sort_keys=True, ensure_ascii=True, allow_nan=False) + "\n").encode())
            catalog[name] = {"file": filename, "rows": len(rows), "coverage": dict(counts),
                             "first": rows[0]["at"] if rows else None, "last": rows[-1]["at"] if rows else None,
                             "source": self.sources.get(name), "bytes": path.stat().st_size,
                             "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}
        self.output.joinpath("catalog.json").write_text(json.dumps({
            "schema": "forge-c/omniverse-history/1", "window_start_inclusive": iso(self.since),
            "window_end_exclusive": iso(self.until), "zone": "UTC on Omniverse",
            "datasets": catalog, "unavailable_sources": sorted(set(self.missing)), "malformed_rows": dict(self.malformed),
        }, indent=2, sort_keys=True) + "\n")


def rev(d):
    revision = d.get("factory_revision")
    if isinstance(revision, str) and re.fullmatch(r"[0-9a-f]{40}", revision):
        return {"commit": revision}
    return fields(sub(d, "factory_revision"), "commit dirty basis")


def linked(d, rec):
    return {"factory_revision": rev(rec), **reason(rec.get("error") or rec.get("exit_status")),
            "checkpoint_count": len(seq(rec.get("checkpoint_refs")))}


def event(d, rec):
    payload = sub(rec, "payload")
    return {"payload": {**fields(payload, "from state status outcome action decision recovery_plan_id attempt_id "
                                "code error_code phase verdict factory_revision candidate baseline capa_id"), **reason(payload.get("reason"))}}


def capa_ref(d, rec):
    ref = d.get("ref")
    kind = d.get("kind")
    if not isinstance(ref, str):
        return {}
    if kind in {"WORK_ORDER", "FIX_REVISION", "FINGERPRINT", "PROMOTION_DECISION", "INCIDENT", "LESSON"}:
        return fields(d, "ref")
    if kind == "FAILURE_KEY" and all(label(part) for part in ref.split("|")):
        return {"ref": ref}
    match = re.search(r"#sha256=([0-9a-f]{64})$", ref)
    return {"ref_sha256": digest(ref), **({"evidence_sha256": match[1]} if match else {})}


def promotion(d, rec):
    return {"hard_gates": [{**fields(g, "name result reason_code"),
                            "reproducer_run_ids": [part[15:] for part in seq(g.get("evidence_refs"))
                                                   if isinstance(part, str) and part.startswith("reproducer-run:")
                                                   and label(part[15:])]}
                           for g in seq(rec.get("hard_gates")) if isinstance(g, dict)],
            "reason_codes": label_list(rec.get("reasons")),
            **fields(rec, "evaluator_kind allowed_auto_deployment benchmark_sha256 policy_sha256")}


def agent(d, rec):
    execution = sub(rec, "execution")
    return {**linked(d, rec), "execution": fields(execution, "execution_id execution_liveness identity_state "
            "admission_state cancellation_state cancel_attempts last_reconciled_at"), "native_runs": label_list(execution.get("native_run_ids"))}


def quality(d, rec):
    return {"facts": fields(sub(rec, "facts"), "gate_decision gate_record_sha256 record_kind scope"),
            "cohort": fields(sub(rec, "cohort"), "driver evaluation_holdout model_profile revision")}


QUEUE = {
    "afo_work_orders": ("created_utc", "order_id tenant_scope request_id state version admitted_utc defer_count "
                        "manifest_sha256 git_revision model_profile driver_class priority", lambda d, r: reason(d.get("terminal_reason"))),
    "afo_attempts": ("created_utc", "attempt_id order_id seq state created_utc finished_utc factory_revision "
                     "fabro_run_id terminal_package_status recovery_plan_id", linked),
    "afo_lifecycle_events": ("occurred_utc", "seq event_id type order_id attempt_id forwarded producer_id severity payload_sha256", event),
    "afo_operator_actions": ("utc", "seq action", lambda d, r: {"actor_role": actor_role(d.get("actor"))}),
    "afo_commands_outbox": ("created_utc", "command_id kind order_id attempt_id state attempts", None),
    "afo_checkpoints": ("recorded_utc frozen_utc", "checkpoint_id order_id attempt_id phase baseline_hash frozen_utc", None),
    "afo_maintainer_proposals": ("recorded_utc", "proposal_id order_id status record_sha256 baseline_commit candidate_commit "
                                 "capa_id cre_promotion_id outcome protected_changes_count reproducer_id auto_deployment_allowed",
                                 lambda d, r: {"changed_path_count": len(seq(r.get("changed_paths")))}),
    "afo_dead_letters": ("recorded_utc", "case_id order_id attempt_id reason_code record_sha256 state", None),
    "afo_notifications": ("first_utc", "notification_id delivery_state channel severity last_utc count attempts delivered_utc", None),
    "afo_recovery_plans": ("decided_utc", "plan_id order_id attempt_id failure_fingerprint strategy plan_fingerprint source "
                           "status affected_phase rationale_code", lambda d, r: {"budget": fields(sub(r, "budget_estimate"),
                           "turns_max tokens_max wall_seconds_max")}),
    "afo_local_agent_jobs": ("created_epoch", "job_id order_id attempt_id role state model profile_sha256 precision "
                             "reserved_tokens reported_tokens run_id execution_scope qualification_only acceptance mission_id work_class model_digest", agent),
    "afo_product_jobs": ("created_at created_epoch", "job_id order_id attempt_id model model_digest precision "
                         "execution_scope qualification_only acceptance mission_id work_class reserved_tokens profile_sha256", agent),
    "afo_recovery_incidents": ("created_at created_utc observed_at", "incident_id order_id code outcome stage inference_release", None),
    "afo_dependency_waits": ("last_probe", "wait_id scope failures healthy due next_probe", None),
    "afo_independent_decisions": ("created_at at recorded_at ts_utc issued_at", "decision_id kind status record_sha256 sha256 "
                                  "acceptance model_calls placed_jobs qualification_only decision", None),
    "afo_completion_receipts": ("created_at", "receipt_id revision order_id attempt_id job_id mission_id sha256 "
                                 "decision execution_state submission_state admissibility_state proposal_sha256 case_sha256",
                                 lambda d, r: {"reason_codes": label_list(r.get("reason_codes"))}),
    "afo_missions": ("created_at", "mission_id lineage", lambda d, r: {"limits": fields(sub(r, "limits"),
                       "deadline max_attempts max_corrections max_jobs max_requests max_tokens max_tools")}),
    "afo_mission_orders": ("", "mission_id order_id", None),
    "afo_mission_executions": ("created_at", "identity mission_id kind charge imported reported_tokens reserved_tokens", None),
    "afo_mission_counters": ("", "event_id mission_id job_id kind", None),
    "afo_execution_liveness": ("last_reconciled_at", "execution_id job_id mission_id revision execution_liveness identity_state "
                              "admission_state authorization_state cancellation_state task_outcome cancel_attempts",
                              lambda d, r: {**reason(d.get("terminal_reason")), "native_runs": label_list(d.get("native_run_ids"))}),
    "afo_request_ledger": ("created_at sent_at", "request_id mission_id job_id state accounting cached_tokens charge "
                           "input_tokens input_tokens_reserved output_cap output_tokens reported_tokens reserved_tokens sent_at", None),
    "afo_execution_evidence": ("created_at at ts_utc", "job_id kind sha256 request_id body_sha256 model role output_cap "
                               "reasoning_effort schema_mode", lambda d, r: {"native_runs": label_list(r.get("native_run_ids"))}),
    "afo_semantic_proposals": ("created_at at", "proposal_sha256 job_id", lambda d, r: fields(sub(r, "proposal"), "decision")),
}

CRE = {
    "cre_events": ("ts_utc", "seq event_id type capa_id source_type data_status evidence_sha256 factory_version", event),
    "cre_failure_observations": ("ts_utc", "obs_id fingerprint failure_class category component error_code operation "
                                 "order_id attempt_id run_id phase disposition outcome cohort factory_version evidence_sha256",
                                 lambda d, r: {"source_ref_sha256": reference_hash(d.get("source_ref"))}),
    "cre_failure_modes": ("last_seen first_seen", "fingerprint failure_class category component error_code operation first_seen "
                          "last_seen occurrences distinct_attempts distinct_orders recurring significant root_cause_status capa_id data_quality", None),
    "cre_capa": ("updated_at created_at", "capa_id state root_cause_status created_at reproducer_id prevention_test_id "
                 "candidate_patch_sha256 observation_window_end", lambda d, r: {
                     "evidence_count": len(seq(r.get("root_cause_evidence_refs"))),
                     "summary_refs": sorted(set(ANCHOR.findall(str(r.get("root_cause_summary", ""))))) }),
    "cre_capa_history": ("at", "seq capa_id from_state to_state", None),
    "cre_capa_links": ("at", "seq capa_id kind", capa_ref),
    "cre_reproducer_runs": ("at", "run_id reproducer_id revision role exit_code verdict log_sha256", None),
    "cre_prevention_tests": ("registered_at", "test_id capa_id reproducer_id registered_revision", None),
    "cre_benchmark_runs": ("at run_at", "run_id suite_id suite_sha256 revision n passed model_tokens",
                            lambda d, r: {"results": [fields(x, "case_id duration_s observed output_sha256 status")
                                                       for x in seq(r.get("results"))]}),
    "cre_promotion_decisions": ("at", "decision_id candidate baseline decision", promotion),
    "cre_retry_attempts": ("decided_at", "seq attempt not_before_epoch outcome", lambda d, r: reason(d.get("detail"))),
    "cre_breaker_history": ("at", "seq dependency from_state to_state", None),
    "cre_breakers": ("updated_at", "dependency state failures opened_at_epoch half_open_probes", None),
    "cre_recovery": ("updated_at opened_at", "fingerprint failure_class state attempts opened_at", lambda d, r: reason(d.get("terminal_reason"))),
    "cre_recovery_history": ("at", "seq from_state to_state",
                             lambda d, r: {"scope_sha256": reference_hash(d.get("scope"))}),
    "cre_side_effects": ("at", "seq op_class replay_class status", None),
    "cre_rollbacks": ("at", "seq from_ref to_ref retracted_lessons", None),
    "cre_observation_retractions": ("at", "obs_id classifier_version", None),
    "incidents": ("updated_at created_at", "incident_id fingerprint component fault_type state severity created_at "
                  "attempts run_id recoverable occurrences active", lambda d, r: reason(d.get("last_error"))),
    "incident_history": ("at", "seq incident_id from_state to_state", None),
    "repair_attempts": ("started_at", "attempt_id incident_id agent_role status", lambda d, r: {
        "token_usage": fields(sub(r, "token_usage"), "basis total"), "test_count": len(seq(r.get("tests"))),
        "protected_path_count": len(seq(r.get("protected_path_changes")))}),
    "easa_records": ("ts_utc reviewed_at", "seq record_id kind work_order_id sha256 supersedes false_negative_rate "
                     "false_positive_rate false_positives pilot_status reviewed_findings seeded_applied seeded_missed", None),
}

LEARNING = {
    "lessons": ("created_at", "lesson_id state content_hash phase version expires_at source_kind validated_at supersedes",
                lambda d, r: {"test_count": len(seq(r.get("validation_tests")))}),
    "lesson_history": ("at", "seq lesson_id from_state to_state", None),
    "lesson_usage": ("used_at", "lesson_id run_id", None),
    "job_experience": ("created_at observed_at", "experience_id execution_id phase outcome source_hash", quality),
    "learning_dispositions": ("at", "experience_id state inference_tokens", None),
    "learning_history": ("at", "seq experience_id state inference_tokens", None),
    "lesson_qualifications": ("at created_at", "qualification_id experience_ref sha256 manifest_sha256 lesson_hash source_hash passed", None),
    "lesson_transfers": ("at created_at", "transfer_id kind", None),
}


def actor_role(value):
    text = str(value or "").lower()
    if text in {"codex", "claude", "owner", "operator"}:
        return text
    if re.search(r"supervisor|guardian|deployer|observer|conductor|watchdog|reconciler", text):
        return "factory_service"
    return "unclassified"


def outcome(name, obj):
    if name == "owner_interventions":
        anchors = sorted(set(ANCHOR.findall(" ".join(str(obj.get(k, "")) for k in ("ref", "stalled", "what", "why_factory_could_not")))))
        return {**fields(obj, "kind"), "actor_role": actor_role(obj.get("by")), "case_refs": anchors,
                "intervention_sha256": digest(json.dumps(obj, sort_keys=True))}
    if name == "line_issues":
        return {**fields(obj, "event"), **fields(sub(obj, "issue"), "issue_id wo phase status class error_code "
                "fabro_run_id fingerprint lineage opened_at resolved_at updated_at")}
    if name in {"owner_events", "line_events"}:
        return {**fields(obj, "event_id channel level redacted"), **reason(obj.get("message"))}
    return {**fields(obj, "kind action outcome mode status type stage result event wo request_id order_id attempt_id "
            "phase revision lineage code decision command_id fabro_run_id error_code deduplicated closed "
            "tenant_id model from_model to_model status input_tokens prompt_tokens completion_tokens cached_tokens "
            "queue_ms load_ms unload_ms drain_ms total_ms swap_wait_ms identity_verified waiting_requests forge_reason "
            "candidate commit baseline capa_id guarded closed idle_s rc"), **reason(obj.get("reason") or obj.get("error"))}


def collect_logs(export, state, owner, tier):
    files = {
        "owner_interventions": owner / "state/interventions.jsonl",
        "owner_auto_actions": owner / "state/auto-actions.jsonl",
        "owner_deployer_log": owner / "deployer/log.jsonl",
        "line_placement": state / "supervisor/placement.jsonl",
        "line_issues": state / "supervisor/issues.jsonl",
        "line_escalations": state / "supervisor/escalations.jsonl",
        "line_acks": state / "supervisor/acks.jsonl",
        "line_events": state / "events/factory-events.jsonl",
        "owner_events": owner / "state/events/factory-events.jsonl",
        "model_service_outcomes": tier / "tier-state/outcomes.jsonl",
    }
    for name, path in files.items():
        export.sources[name] = str(path.relative_to(export.root))
        for row in export.jsonl(path):
            export.add(name, row.get("ts_utc") or row.get("ts") or row.get("at"), outcome(name, row))


def load(path):
    if not path.is_file() or path.is_symlink():
        return {}
    return decoded(path.read_bytes())


def collect_owner(export, owner, tier):
    source = owner / "deployer/state.json"
    state = load(source)
    export.sources["owner_deployer_state"] = str(source.relative_to(export.root))
    for kind in ("deploys", "recovered_history", "stack_repairs", "recovered", "imported", "failed_candidates"):
        values = state.get(kind) or []
        rows = values.items() if isinstance(values, dict) else enumerate(values)
        for key, obj in rows:
            d = obj if isinstance(obj, dict) else {"at_epoch": obj}
            record = {"kind": kind, **fields(d, "commit candidate decision adopted ok started guarded owner_capa target"),
                      **reason(d.get("error") or d.get("rejected"))}
            if isinstance(key, str) and label(key):
                record["record_key"] = key
            if kind == "imported":
                record["origin"] = "operator_named" if "-operator-" in str(key) else "uncorroborated"
            export.add("owner_deployer_state", d.get("at") or d.get("at_epoch"), record)
    export.add("owner_deployer_state", export.until - timedelta(microseconds=1),
               {"kind": "live_snapshot", **fields(sub(state, "live"), "commit")}, time_basis="as_of_cutoff")

    ledger = owner / "deployer/maintenance-attempts.json"
    export.sources["maintenance_attempts"] = str(ledger.relative_to(export.root))
    for key, d in load(ledger).items():
        if not isinstance(d, dict):
            continue
        result = sub(d, "result")
        r = fields(result, "outcome candidate proposal_id capa_id agent_exit agent_sessions agent_wall_s reproducer_id promotion line_capa")
        r.update(reason(result.get("refused") or result.get("error")))
        starts, ends = timestamp(d.get("started") or key), timestamp(d.get("ended"))
        if ends and ends >= export.until:
            r, ends = {}, None
        info = fields(d, "capa_id base work_order retry_after_runtime_fix")
        if starts and ends:
            info["duration_s"] = (ends - starts).total_seconds()
        export.add("maintenance_attempts", starts, {
            "attempt_key": key if ATTEMPT_KEY.fullmatch(key) else label(key),
            **info, "ended_at": iso(ends) if ends else None,
            "mode": "defect" if key.startswith("defect:") else "guardian_crash",
            "result": r, "window": fields(sub(result, "window"), "window_id outcome refusal") if ends else {},
        })
    windows = tier / "windows-state/windows"
    export.sources["model_windows"] = str(windows.relative_to(export.root)) + "/*.json"
    for p in sorted(windows.glob("*.json")):
        d = load(p)
        steps = []
        for step in seq(d.get("steps")):
            out = fields(step, "step at free_mib")
            if (at := timestamp(step.get("at"))) is not None and at >= export.until:
                continue
            result = sub(step, "result")
            if result:
                out["result"] = {**fields(result, "capa_id proposal_id outcome agent_exit candidate"),
                                 **reason(result.get("error") or result.get("refused"))}
            steps.append(out)
        target = d.get("planned_start") or (steps[0].get("at") if steps else None)
        flags = fields(d, "window_id dry_run outcome max_minutes hard_end_s")
        if seq(d.get("steps")) and len(steps) < len(d["steps"]):
            flags.pop("outcome", None)
        export.add("model_windows", target, {**flags, "steps": steps, **reason(d.get("refusal") or d.get("error"))})
    receipts = owner / "observer/receipts"
    export.sources["observer_ticks"] = str(receipts.relative_to(export.root)) + "/*.json"
    for p in sorted(receipts.glob("*.json")):
        d = load(p)
        if not d:
            continue
        p_rec = {**fields(d, "at evaluated exposures failure_modes manifest_issues mode not_evaluable workspaces"),
                 "ingest": fields(sub(d, "ingest"), "attempts new observations retracted"),
                 "changed_count": len(seq(d.get("changed"))), "recurrence_candidate_count": len(seq(d.get("recurrence_candidates")))}
        for key in ("auto_capa", "auto_verify", "auto_verified"):
            p_rec[key] = [fields(x, "capa_id state action reproducer gate_candidate baseline candidate regression final "
                                 "after_verify outcome order_id") for x in seq(d.get(key)) if isinstance(x, dict)]
        export.add("observer_ticks", d.get("at"), p_rec)


def collect_orders(export, state, root):
    order_root = state / "workorders"
    for name, subpath in {
        "workspaces": "{workspace}/.forge-run/{manifest,package}.json",
        "gate_events": "{workspace}/.forge-run/gates/gate-log.jsonl",
        "inspection_cycles": "{workspace}/inspection/*/INS-*.json",
        "swe1_attempt_evidence": "{workspace}/.forge-run/lrtx/SWE.1/{inspection-record,partial-review}.json",
    }.items():
        export.sources[name] = str(order_root.relative_to(root)) + "/" + subpath
    for p in sorted(order_root.iterdir()):
        if p.is_symlink() or not p.is_dir() or not WORK_ORDER.fullmatch(p.name):
            continue
        w = p / "workspace"
        if w.is_symlink() or not w.is_dir():
            continue
        meta = w / ".forge-run"
        m, package = load(meta / "manifest.json"), load(meta / "package.json")
        launch, terminal = m.get("created_at"), package.get("finalized_at")
        binding = {"work_order": p.name, "factory_revision": rev(m)}
        if m or package:
            export.add("workspaces", terminal or launch, {**binding,
                "launch": iso(timestamp(launch)) if timestamp(launch) else None,
                "terminal": iso(timestamp(terminal)) if timestamp(terminal) else None,
                "manifest": {**fields(m, "layer peripheral driver execution_scope qualification_only qualification_acceptance "
                                      "swe1_partial_inspection work_order input_baseline_commit"), "input_count": len(seq(m.get("inputs")))},
                "package": {**fields(package, "archive_sha256 package_status carried_items gap_count policy_sha256 "
                                     "quality_run_status run_id provided_code_changes provided_code_modified"),
                            "human_review_item_count": len(seq(package.get("human_review_required")))},
                "fresh_recovery_from": fields(sub(m, "fresh_recovery_from"), "work_order basis kind source_fabro_run_id"),
            })
        gates = meta / "gates/gate-log.jsonl"
        if gates.is_file():
            for d in export.jsonl(gates):
                g = sub(d, "gate")
                ev = sub(d, "swe1_loop_evidence")
                export.add("gate_events", d.get("ts"), {**binding,
                    **fields(d, "phase step result baseline_id loops_used loop_budget agent_ok agent_status"),
                    "gate": {**fields(g, "decision failed_inspections max_rework_cycles pass_rate threshold"),
                             **reason(g.get("reason")), "progress_extension": fields(sub(g, "progress_extension"),
                                                                                   "cycle of progress")},
                    "swe1_loop": fields(ev, "approved total passed failed checked coverage pass_rate threshold "
                                        "approved_requirements total_requirements rework_cycle failed_inspections"),
                    **reason(d.get("reason")),
                })
        for f in sorted(w.glob("inspection/*/INS-*.json")):
            report = load(f)
            items = Counter(str(x.get("verdict")) for x in sub(report, "items").values() if isinstance(x, dict))
            findings = [{**fields(x, "id severity"), "detail_sha256": digest(str(x.get("detail", ""))),
                         "refs": sorted(set(ANCHOR.findall(str(x.get("detail", "")))))}
                        for x in seq(report.get("findings")) if isinstance(x, dict)]
            export.add("inspection_cycles", report.get("recorded_at"), {**binding, **fields(report,
                "phase verdict inspection_id baseline_id baseline_hash checklist_sha256 author_role inspector_role"),
                "item_verdicts": {k: v for k, v in sorted(items.items()) if label(k)}, "findings": findings})
        for filename in ("inspection-record.json", "partial-review.json"):
            d = load(meta / "lrtx" / "SWE.1" / filename)
            if d:
                evidence = sub(d, "evidence")
                counts = {**fields(sub(d, "counts"), "passed failed total approved blocked"),
                          **fields(evidence, "passed total")}
                tally = Counter(str(x.get("verdict")) for x in sub(d, "set_quality").values() if isinstance(x, dict))
                export.add("swe1_attempt_evidence", d.get("at") or d.get("recorded_at") or terminal or launch,
                           {**binding, "kind": filename, **fields(d, "mode scope status verdict threshold pass_rate approved passed total "
                            "failed applied required outcome eligible baseline_hash baseline_id criteria_met required_checks_passed "
                            "percentage supported inspection_loops_completed evidence_sha256"),
                            "counts": counts, "holds_count": len(seq(evidence.get("holds"))),
                            "finding_count": len(seq(evidence.get("findings"))),
                            "settings": fields(sub(d, "settings"), "automatic enabled revision threshold"),
                            "set_quality_verdicts": {k: v for k, v in sorted(tally.items()) if label(k)},
                            "reason_codes": label_list(d.get("reason_codes")), **reason(d.get("route_reason"))},
                           time_basis="record_or_work_order")


def collect_early(export):
    root = export.root
    rel = "delivery-first-014-20261030-v1"
    for prefix in ("public-evidence-first-candidate-v1", "public-independent-first-candidate-v1",
                   "public-integrated-verification-58ef89b7", "public-native-terminal-20261030"):
        for p in sorted((root / rel / prefix).glob("*.json")):
            d = load(p)
            if not d or not d.get("at"):
                continue
            export.add("early_delivery_receipts", d["at"], {
                "source": str(p.relative_to(root)), **fields(d, "status native_status native_id original_native_id origin_native_id "
                "mode kind package_status gap_count production_qualification integrity source_revision "
                "verifier_revision archive_sha256 active_workspace_modified new_model_calls real_qwen_generation_calls "
                "native_write_started native_write_completed full_functional_milestone imported_vendor_implementation"),
                "package": fields(sub(d, "package"), "package_status status gap_count"),
            })


def collect_journal(export):
    """Project service messages to lifecycle categories. Store no message bodies."""
    units = ("forge-022-maint-defect.service", "forge-022-maint-crash.service", "forge-022-maint-follow.service",
             "forge-owner-autodeploy.service", "forge-cre-observer.service", "forge-model-tier-gateway.service")
    cmd = ["journalctl", "--user", "--output=json", "--no-pager", "--since", "@" + str(int(export.since.timestamp())),
           "--until", "@" + str(int(export.until.timestamp()))]
    for unit in units:
        cmd += ["-u", unit]
    export.sources["service_journal"] = "Omniverse user journal (selected unit lifecycle records)"
    proc = subprocess.run(cmd, capture_output=True, check=False)
    if proc.returncode:
        export.missing.append("Omniverse user journal")
    for line in proc.stdout.splitlines():
        d = decoded(line)
        unit = d.get("USER_UNIT") or d.get("_SYSTEMD_USER_UNIT") or d.get("UNIT")
        if unit not in units:
            continue
        message = str(d.get("MESSAGE", ""))
        category = re.match(r"^(Starting|Started|Stopping|Stopped|Finished|Failed|Deactivated|Consumed)\b", message)
        if not category:
            continue
        us = d.get("__REALTIME_TIMESTAMP")
        if isinstance(us, str) and us.isdigit():
            export.add("service_journal", int(us) / 1e6, {"unit": unit, "event": category[1]})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--until", help="exclusive UTC cutoff. Defaults to the Omniverse clock at export start")
    opt = parser.parse_args()
    until = timestamp(opt.until) if opt.until else datetime.now(UTC)
    if until is None:
        parser.error("invalid cutoff")
    root = opt.root.resolve()
    export = Export(root, opt.output, until)
    state = root / "swe1-fabro-20261031/lrtx/state"
    owner = root / "owner-autodeploy"
    tier = root / "model-service"
    export.database(state / "supervisor/line-queue.sqlite3", QUEUE)
    export.database(owner / "state/supervisor/incidents.sqlite3", CRE, "owner_")
    export.database(state / "supervisor/incidents.sqlite3", CRE, "line_")
    export.database(state / "knowledge/lessons.sqlite3", LEARNING)
    export.database(state / "supervisor/validated-items.sqlite3", {
        "validated_items": ("at", "phase item_key content_sha dep_sha source_order record_sha", None),
    })
    export.database(state / "supervisor/partial-inspection.sqlite3", {
        "actions": ("at", "wo revision", lambda d, r: fields(decoded(d.get("config")), "enabled threshold allow_open_findings")),
        "swe1_score_policies": ("at", "wo threshold revision", None),
        "reviews": ("reviewed_at", "wo", None),
    }, "inspection_")
    collect_logs(export, state, owner, tier)
    collect_owner(export, owner, tier)
    collect_orders(export, state, root)
    collect_early(export)
    collect_journal(export)
    export.write()


if __name__ == "__main__":
    main()
