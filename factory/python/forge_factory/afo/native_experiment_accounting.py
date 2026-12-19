"""Read-only, original native experiment request accounting.

This module projects observed job usage. It grants no launch, model, release,
historical owner authority, work-product acceptance or experiment eligibility.
"""
from __future__ import annotations

from datetime import datetime
import hashlib
import json
import math
import os
from pathlib import Path
import re
import sqlite3
import stat
import time

import jsonschema
import yaml

from ..common import state_dir
from ..fabro.private_observation import RUN_ID
from ..lrtx import provider_process
from ..lrtx.request_measurement import MAX_REQUEST_BYTES, METHOD
from . import contracts, native_experiment_manifest as manifest, native_experiment_runtime as runtime
from . import native_experiment_visit as visit, native_request_provenance as provenance
from .durable import Refused, canonical, digest, strict_json, validate
from .execution_lifecycle import Executions, TERMINAL_NATIVE
from .private_prepared_launch import _Snapshot
from .product_job import _job_id
from .queue import ATTEMPT_EDGES, QueueError, ReadSnapshot, Store, order_id_for

INVALID = "NATIVE_EXPERIMENT_ACCOUNTING_INVALID"
INCOMPLETE = "NATIVE_EXPERIMENT_ACCOUNTING_INCOMPLETE"
BOUND = "NATIVE_EXPERIMENT_ACCOUNTING_BOUND"
LIMIT = 4 * 1024 * 1024
SCHEMA = "forge-c/native-experiment-job-usage/1"
METADATA = "REQUEST_METADATA:"
REFUSAL = "REQUEST_REFUSAL:"
PRE_REFUSAL = "NATIVE_EXPERIMENT_PRE_REGISTRATION_REFUSAL:"


def _require(condition, code=INVALID):
    if not condition:
        raise Refused(code)


def _hex(value):
    return provenance._matches(provenance.HASH, value)


def _integer(value, minimum=0):
    return type(value) is int and value >= minimum


def _timestamp(value):
    return type(value) is str and datetime.fromisoformat(value.replace("Z", "+00:00")).utcoffset() is not None


def _code(value):
    return type(value) is str and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,119}", value)


def _decode(raw, *, sealed=True):
    value = strict_json(raw, LIMIT)
    _require(type(value) is dict)
    encoded = canonical(value)  # Reject overflow, nonfinite values, invalid Unicode.
    if sealed:
        _require(encoded == (raw.encode("utf-8") if isinstance(raw, str) else raw))
    return value


def _sealed(snapshot, path, sha, *, check, limit=LIMIT, mode=0o400, ordinary_json=False):
    check()
    _require(_hex(sha))
    raw = snapshot.read(path, limit=limit, optional=True, mode=mode,
                        mode_mask=0 if ordinary_json else 0o077, code=INVALID)
    _require(raw is not None, INCOMPLETE)
    _require(hashlib.sha256(raw).hexdigest() == sha)
    value = _decode(raw, sealed=not ordinary_json)
    check()
    return value


def _row(connection, query, parameters, check):
    check()
    row = connection.execute(query, parameters).fetchone()
    _require(row is not None, INCOMPLETE)
    return row


def _queue_path(root):
    _require(isinstance(root, Path) and root.is_absolute() and root.resolve(strict=True) == root)
    return root / "state/supervisor/line-queue.sqlite3"


def database_identity(root: Path) -> tuple[int, int]:
    """Capture the exact owner-controlled queue pathname before opening ReadSnapshot."""
    try:
        path = _queue_path(root)
        custody = _Snapshot(root)
        with custody.directory(path.parent, code=INVALID) as parent:
            info = os.stat(path.name, dir_fd=parent, follow_symlinks=False)
            _require(stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid() and not info.st_mode & 0o022)
        custody.recheck()
        return info.st_dev, info.st_ino
    except FileNotFoundError:
        raise Refused(INCOMPLETE) from None
    except (OSError, ValueError, TypeError) as exc:
        if isinstance(exc, Refused) and exc.code in (INVALID, INCOMPLETE):
            raise
        raise Refused(INVALID) from None


def _remaining(reader):
    remaining = reader.deadline - time.monotonic()
    _require(remaining > 0, BOUND)
    return min(remaining, 120)


def _evidence(connection, job_id, kind, check):
    check()
    row = connection.execute("SELECT record,sha256 FROM afo_execution_evidence WHERE job_id=? AND kind=?",
                             (job_id, kind)).fetchone()
    if row is None:
        return None
    value = _decode(row["record"])
    _require(row["sha256"] == digest(value))
    return value


def _product_context(connection, snapshot, root, job_id, check, *, check_binding=True):
    job = _decode(_row(connection, "SELECT record FROM afo_product_jobs WHERE job_id=?", (job_id,), check)["record"])
    _require(job["job_id"] == job_id == _job_id(job["attempt_id"]) and job["profile"] == "cpu"
             and job["work_class"] == "PRODUCT" and bool(job["line_origin"])
             and type(job["operations_epoch"]) is int and job["operations_epoch"] >= 0
             and type(job["nonce"]) is str and 0 < len(job["nonce"]) <= 128
             and job["factory_revision"].get("dirty") is False
             and job.get("line_role_authority_ref") and job.get("grouped_source_ref"))
    ref = manifest.validate_ref(job["native_experiment_ref"])
    document = _sealed(snapshot, root / "state" / ref["path"], ref["sha256"], check=check)
    check()
    _require(manifest.load(ref, root) == document)
    matches = [(case, name, arm) for case in document["cases"] for name, arm in case["arms"].items()
               if order_id_for("line-local", arm["work_order"]) == job["order_id"]]
    _require(len(matches) == 1)
    case, name, arm = matches[0]
    _require(job["factory_revision"]["commit"] == arm["revision"]
             and job["grouped_source_ref"] == arm["grouped_source_ref"]
             and job["policy_sha256"] == arm["policy_sha256"]
             and job["profile_sha256"] == document["profile_sha256"]
             and job["mission_id"] == arm["mission"]["mission_id"]
             and job["product_role_trials"] == {document["roles"][role]["model"]: arm["role_trials"][role]
                                                  for role in manifest.ROLES})
    work_order = arm["work_order"]
    workspace = root / "state/workorders" / work_order / "workspace"
    binding = workspace / ".forge-run/durable-binding.json"
    _require(job["workspace"] == str(workspace) and job["binding"] == str(binding))
    if check_binding:
        check()
        raw = snapshot.read(binding, limit=16384, optional=True, mode=0o400, code=INVALID)
        _require(raw is not None, INCOMPLETE)
        _require(_decode(raw) == {key: job[key] for key in BINDING_FIELDS})
    source_path = workspace.parent / "grouped-source.json"
    _require(arm["grouped_source_ref"]["path"] == str(source_path))
    source = _sealed(snapshot, source_path, arm["grouped_source_ref"]["sha256"], check=check)
    check()
    _require(manifest._source_record(root, arm) == source and source["input_receipt"] == case["input_receipt"]
             and digest(source["quality"]) == document["acceptance_policy_sha256"]
             and _hex(source["order_sha256"]) and _hex(source["files"]["graph"]))
    order = _row(connection, "SELECT * FROM afo_work_orders WHERE order_id=?", (job["order_id"],), check)
    envelope = _decode(order["envelope"], sealed=False)
    contracts.require("work-order", envelope)
    # C2a.5a: the Line controller admits with the Line grant and Line policy SHA; C2a.5b binds that SHA.
    _require(order["launch_scope"] is None and (order["request_id"], order["tenant_scope"]) == (work_order, "line-local")
             and order["authorization_id"] == arm["line_policy_authorization_id"] and _hex(order["policy_sha256"])
             and (envelope["request_id"], envelope["tenant_scope"], envelope["model_profile"], envelope["driver_class"])
             == (work_order, "line-local", "cpu", source["driver_class"]))
    attempt = _row(connection, "SELECT * FROM afo_attempts WHERE attempt_id=?", (job["attempt_id"],), check)
    attempt_record = _decode(attempt["record"], sealed=False)
    contracts.require("attempt", attempt_record)
    _require((attempt_record["attempt_id"], attempt_record["order_id"], attempt_record["attempt_seq"],
              attempt_record["state"]) == (job["attempt_id"], job["order_id"], attempt["seq"], attempt["state"])
             and attempt["order_id"] == job["order_id"] and job["attempt_id"] == job["order_id"] + "-a" + str(attempt["seq"])
             and attempt_record["factory_revision"] in (arm["revision"], "pending", "unknown"))
    _require(attempt["state"] != "PREPARED", INCOMPLETE)
    _require(attempt_record["workspace_ref"] == "workorder:" + work_order)
    nonce_refs = [ref for ref in attempt_record.get("evidence_refs", []) if ref.startswith("nonce:")]
    _require(bool(nonce_refs), INCOMPLETE)
    _require(nonce_refs == ["nonce:" + job["nonce"]])
    outbox = _launch_command(connection, snapshot, root, job, arm, envelope, check)
    mission = _row(connection, "SELECT * FROM afo_missions WHERE mission_id=?", (job["mission_id"],), check)
    mission_record = _decode(mission["record"])
    link = _row(connection, "SELECT mission_id FROM afo_mission_orders WHERE order_id=?", (job["order_id"],), check)
    _require(link["mission_id"] == job["mission_id"] and mission["lineage"] == arm["mission"]["lineage"]
             and all(mission_record[key] == arm["mission"][key] for key in ("mission_id", "lineage", "limits"))
             and mission_record["authorization_ref"] == arm["line_control_authorization_id"])
    wrapper_row = _row(connection, "SELECT * FROM afo_mission_executions WHERE identity=?", (job_id,), check)
    wrapper = _decode(wrapper_row["record"])
    _require((wrapper_row["mission_id"], wrapper_row["kind"], wrapper["identity"], wrapper["kind"])
             == (job["mission_id"], "PRODUCT", job_id, "PRODUCT")
             and wrapper["imported"] is False and _integer(wrapper["reserved_tokens"])
             and wrapper["reserved_tokens"] == job["reserved_tokens"] and _integer(wrapper["charge"]))
    return job, document, case, name, arm, source, attempt_record, outbox, wrapper


def _launch_command(connection, snapshot, root, job, arm, envelope, check):
    from . import line_orders, line_recovery, line_recovery_coordination

    key = "launch:" + job["attempt_id"]
    check()
    commands = connection.execute("SELECT * FROM afo_commands_outbox WHERE kind='FABRO_LAUNCH' AND attempt_id=? LIMIT 2",
                                  (job["attempt_id"],)).fetchall()
    _require(bool(commands), INCOMPLETE)
    _require(len(commands) == 1)
    command = commands[0]
    _require(command["idempotency_key"] == key)
    _require((command["order_id"], command["attempt_id"], command["command_id"])
             == (job["order_id"], job["attempt_id"], Store._command_id("FABRO_LAUNCH", key))
             and _integer(command["fencing_epoch"], 1))
    payload = _decode(command["payload"], sealed=False)
    _require(payload.keys() == {"attempt_id", "operations_epoch", "line_worker"}
             and payload["attempt_id"] == job["attempt_id"] and type(payload["operations_epoch"]) is int
             and payload["operations_epoch"] == job["operations_epoch"])
    worker = payload["line_worker"]
    _require(type(worker) is dict and worker.keys() == {"schema", "mode", "order_id", "attempt_id",
                                                       "spec_ref", "control_ref", "line_origin"}
             and worker["schema"] == line_recovery_coordination.REQUEST_SCHEMA and worker["mode"] == "PRODUCT"
             and worker["order_id"] == job["order_id"] and worker["attempt_id"] == job["attempt_id"]
             and worker["control_ref"] == job["line_role_authority_ref"]
             and worker["line_origin"] == job["line_origin"] and type(worker["line_origin"]) is dict
             and worker["line_origin"].keys() <= line_recovery.ORIGIN_KEYS)
    spec_ref = worker["spec_ref"]
    path = root / "state/supervisor/line-orders" / (arm["work_order"] + ".json")
    _require(type(spec_ref) is dict and spec_ref.keys() == {"path", "sha256"} and spec_ref["path"] == str(path))
    spec = _sealed(snapshot, path, spec_ref["sha256"], check=check, mode=None, ordinary_json=True)
    _require(spec["schema"] == line_orders.ORDER_SCHEMA and spec["digest"] == line_orders._digest(spec)
             and spec["digest"] == envelope["payload_digest"] and spec["wo"] == arm["work_order"]
             and spec["profile"] == "cpu" and spec["revision"] == arm["revision"] and spec["phase"] == "SWE.3"
             and spec["durable_control"] == worker["control_ref"])
    return command


def _liveness(connection, job, check):
    job_id = job["job_id"]
    row = _row(connection, "SELECT * FROM afo_execution_liveness WHERE job_id=?", (job_id,), check)
    execution = _decode(row["record"])
    validate("execution-lifecycle", execution)
    expected_id = "execution-" + digest([job["mission_id"], job_id, job["nonce"]])[:24]
    _require((row["execution_id"], row["mission_id"], execution["execution_id"], execution["job_id"],
              execution["mission_id"], execution["launch_nonce"])
             == (expected_id, job["mission_id"], expected_id, job_id, job["mission_id"], job["nonce"]))
    return execution


def _execution(reader, connection, job, attempt, outbox, check):
    job_id = job["job_id"]
    execution = _liveness(connection, job, check)
    ids = execution["native_run_ids"]
    _require(len(set(ids)) == len(ids) and all(RUN_ID.fullmatch(rid) for rid in ids))
    run_id = ids[0] if execution["identity_state"] == "CONFIRMED" and len(ids) == 1 else None
    attempt_run = attempt.get("fabro_run_id")
    if attempt_run is not None:
        _require(attempt_run in ids)
    else:
        _require(attempt["state"] in ("DISPATCH_PENDING", "UNKNOWN", "CANCELLED"), INCOMPLETE)
    if run_id is not None and attempt_run is not None:
        _require(attempt_run == run_id)
    ack = outbox["ack_ref"]
    if outbox["state"] == "ACKED" or ack is not None:
        _require(attempt_run is not None and ack == "fabro_run:" + attempt_run)
    terminal = _evidence(connection, job_id, "NATIVE_TERMINAL", check)
    quiet = _evidence(connection, job_id, "QUIESCENCE", check)
    launch_not_started = _evidence(connection, job_id, "LAUNCH_NOT_STARTED", check)
    for proof in (terminal, quiet, launch_not_started):
        if proof is not None:
            _validate_terminal_proof(proof, execution)
    if terminal is not None and quiet is not None:
        _require(terminal == quiet)
    if launch_not_started is not None:
        _require(launch_not_started["kind"] == "LOCAL_LAUNCH_NOT_STARTED")
        _require(all(proof is None or proof == launch_not_started for proof in (terminal, quiet)))
    check()
    observed = Executions(reader).observed_terminal(job_id)
    if observed is not None:
        _require(observed == (execution, terminal))
    check()
    owner = connection.execute("SELECT holder FROM afo_resource_ownership WHERE resource='inference'").fetchone()
    closed = (observed is not None and run_id is not None and attempt_run == run_id and outbox["state"] == "ACKED"
              and quiet is not None and execution["execution_liveness"] == "QUIESCENT"
              and execution["resource_lease"] == "RELEASED"
              and execution["quiescence_evidence_ref"] == quiet["evidence_ref"]
              and (owner is None or owner["holder"] != job_id))
    return execution, run_id, terminal, quiet, closed



def _validate_terminal_proof(proof, execution):
    """Validate whichever original proof survives without requiring another file."""
    kind = proof.get("kind")
    ids = execution["native_run_ids"]
    if kind == "AUTHORITATIVE_NATIVE_TERMINAL":
        _require(proof.keys() == {"kind", "evidence_ref", "native_run_ids", "observations"})
        native_ids, statuses = proof["native_run_ids"], proof["observations"]
        _require(type(native_ids) is list and bool(native_ids) and len(set(native_ids)) == len(native_ids)
                 and set(native_ids) <= set(ids) and type(statuses) is dict and statuses.keys() == set(native_ids)
                 and all(value in TERMINAL_NATIVE for value in statuses.values())
                 and proof["evidence_ref"] == "native-terminals:" + digest(statuses))
    elif kind == "NOT_DISPATCHED":
        _require(proof.keys() == {"kind", "evidence_ref"} and not ids
                 and execution["admission_state"] == "RESERVED"
                 and proof["evidence_ref"] == "execution-intent:" + execution["execution_id"])
    elif kind == "LOCAL_LAUNCH_NOT_STARTED":
        Executions._check_not_dispatched(execution)
        _require(proof.keys() == {"kind", "job_id", "launch_nonce", "lease_epoch", "failure_type", "evidence_ref"}
                 and type(proof["failure_type"]) is str and bool(proof["failure_type"])
                 and type(proof["lease_epoch"]) is int
                 and all(proof[field] == execution[field] for field in ("job_id", "launch_nonce", "lease_epoch"))
                 and proof["evidence_ref"] == "local-launch-not-started:" + digest([
                     execution["job_id"], execution["launch_nonce"], execution["lease_epoch"], proof["failure_type"]]))
    else:
        raise Refused(INVALID)

def _ledger(connection, job, check):
    check()
    rows = {}
    for row in connection.execute("SELECT request_id,mission_id,job_id,state,record FROM afo_request_ledger WHERE job_id=?",
                                  (job["job_id"],)):
        check()
        record = _decode(row["record"])
        request = record["request_id"]
        _require(provenance._matches(provenance.ID_PATTERNS["request_id"], request)
                 and request not in rows and (row["request_id"], row["mission_id"], row["job_id"], row["state"])
                 == (request, job["mission_id"], job["job_id"], record["state"])
                 and (record["mission_id"], record["job_id"]) == (job["mission_id"], job["job_id"]))
        _validate_ledger(record)
        rows[request] = record
    return rows


def _validate_ledger(record):
    state = record["state"]
    _require(record["accounting"] == "settled-usage/1" and state in ("RESERVED", "SENT", "UNKNOWN", "QUIESCENT")
             and _hex(record["body_sha256"]) and _integer(record["input_tokens_reserved"], 1)
             and _integer(record["output_cap"], 1) and _integer(record["reserved_tokens"])
             and record["reserved_tokens"] == record["input_tokens_reserved"] + record["output_cap"]
             and _integer(record["charge"]) and _hex(record["provider_instance_sha256"])
             and type(record["provider_instance"]) is dict
             and record["provider_instance_sha256"] == digest(record["provider_instance"]))
    sent = record.get("sent_at")
    _require((sent is None or _timestamp(sent)) and (state != "SENT" or sent is not None)
             and (state != "RESERVED" or sent is None))
    quiet_ref = record.get("quiescence_ref")
    if state == "QUIESCENT":
        _require(quiet_ref is not None, INCOMPLETE)
        _require(type(quiet_ref) is str and 0 < len(quiet_ref) <= 200 and "\n" not in quiet_ref)
    else:
        _require(quiet_ref is None)
    actual = record["reported_tokens"]
    if actual is None:
        _require(all(record.get(key) is None for key in ("input_tokens", "output_tokens", "cached_tokens"))
                 and record["charge"] >= record["reserved_tokens"])
    else:
        _require(sent is not None and _integer(actual) and _integer(record["input_tokens"])
                 and _integer(record["output_tokens"]) and actual == record["input_tokens"] + record["output_tokens"]
                 and (record.get("cached_tokens") is None or
                      _integer(record["cached_tokens"]) and record["cached_tokens"] <= record["input_tokens"])
                 and record["charge"] >= actual and (state != "QUIESCENT" or record["charge"] == actual))


def _request_evidence(connection, job_id, check):
    check()
    evidence = {METADATA: {}, REFUSAL: {}, PRE_REFUSAL: {}}
    query = ("SELECT kind,record,sha256 FROM afo_execution_evidence WHERE job_id=? AND "
             "(kind LIKE 'REQUEST_METADATA:%' OR kind LIKE 'REQUEST_REFUSAL:%' OR "
             "kind LIKE 'NATIVE_EXPERIMENT_PRE_REGISTRATION_REFUSAL:%')")
    for row in connection.execute(query, (job_id,)):
        check()
        record = _decode(row["record"])
        request = record["request_id"]
        _require(provenance._matches(provenance.ID_PATTERNS["request_id"], request) and row["sha256"] == digest(record))
        prefix = next((prefix for prefix in evidence if row["kind"].startswith(prefix)), None)
        _require(prefix is not None and request not in evidence[prefix])
        suffix = ":" + record["body_sha256"] if prefix == REFUSAL else ""
        _require(row["kind"] == prefix + request + suffix)
        evidence[prefix][request] = record
    return evidence


def _check_visits(inventory, job, document, case, name, arm, source, execution, check):
    result = {}
    expected = {"manifest_sha256": job["native_experiment_ref"]["sha256"], "case_id": case["case_id"], "arm": name,
                "order_id": job["order_id"], "native_order_id": arm["work_order"], "order_sha256": source["order_sha256"],
                "attempt_id": job["attempt_id"], "job_id": job["job_id"], "source_revision": arm["revision"],
                "source_tree_sha256": arm["tree_sha256"], "export_sha256": arm["export_sha256"],
                "graph_sha256": source["files"]["graph"]}
    _require(inventory["job_id"] == job["job_id"] and inventory["manifest_sha256"] == expected["manifest_sha256"])
    for row in inventory["visits"]:
        check()
        scope = row["scope"]
        role = document["roles"][scope["role"].removeprefix("swe3-")]
        _require(all(scope[key] == value for key, value in expected.items())
                 and scope["native_run_id"] in execution["native_run_ids"]
                 and scope["model_id"] == role["model"] and scope["model_sha256"] == role["weight_sha256"]
                 and scope["skill_sha256"] == role["skill_sha256"] and scope["request_id"] not in result)
        result[scope["request_id"]] = row
    _require(len({row["scope"]["native_run_id"] for row in result.values()}) <= 1
             and len({row["scope"]["native_instance_sha256"] for row in result.values()}) <= 1)
    return result


def _check_measurement(value, scope, role, job, ledger, *, refusal):
    fields = {"request_id", "body_sha256", "measurement", "model", "role", "output_cap", "policy_sha256"}
    fields |= {"code", "detail", "upstream_called"} if refusal else {"schema_mode", "reasoning_effort"}
    _require(value.keys() == fields and value["request_id"] == scope["request_id"] and value["model"] == scope["model_id"]
             and value["role"] == scope["role"] and value["policy_sha256"] == job["policy_sha256"]
             and _integer(value["output_cap"], 1) and _hex(value["body_sha256"]))
    if refusal:
        _require(value["upstream_called"] is False and _code(value["code"]) and type(value["detail"]) is str)
    else:
        _require(value["schema_mode"] is None or type(value["schema_mode"]) is str)
        _require(type(value["reasoning_effort"]) is str)
    m = value["measurement"]
    _require(type(m) is dict and m.keys() == {"sha256", "serialized_bytes", "input_tokens", "method", "native_measured",
                                             "counts", "framing_reserve_tokens", "chat_template_sha256", "wall_ms",
                                             "provider_instance_sha256", "cpu_worker_receipt_sha256"}
             and m["sha256"] == value["body_sha256"] and _integer(m["serialized_bytes"], 1)
             and m["serialized_bytes"] <= MAX_REQUEST_BYTES and m["method"] == METHOD and m["native_measured"] is True
             and type(m["framing_reserve_tokens"]) is int and m["framing_reserve_tokens"] == 128
             and all(_hex(m[key]) for key in ("chat_template_sha256", "provider_instance_sha256", "cpu_worker_receipt_sha256"))
             and type(m["wall_ms"]) in (int, float) and 0 <= m["wall_ms"] < math.inf)
    counts = m["counts"]
    _require(type(counts) is dict and counts.keys() == {"serialized_request", "chat_template", "non_message_controls"}
             and all(_integer(v, 1) and v <= MAX_REQUEST_BYTES for v in counts.values())
             and _integer(m["input_tokens"], 1)
             and m["input_tokens"] == max(counts["serialized_request"],
                                          counts["chat_template"] + counts["non_message_controls"]) + 128
             and m["input_tokens"] + value["output_cap"] <= role["context_tokens"])
    if ledger is not None:
        _require((m["sha256"], m["input_tokens"], value["output_cap"], m["provider_instance_sha256"])
                 == (ledger["body_sha256"], ledger["input_tokens_reserved"], ledger["output_cap"],
                     ledger["provider_instance_sha256"]))
    return m


def _historical_provider(snapshot, root, job, arm, document, fabro, provider_sha, check):
    _require(_hex(provider_sha))
    provider = _sealed(snapshot, root / "run/provider-instances" / (provider_sha + ".json"), provider_sha, check=check, limit=16384)
    provider_process.validate(provider)
    _require(provider["root"] == str(root) and provider["profile"] == "cpu"
             and provider["profile_sha256"] == document["profile_sha256"] and provider["cpu_runtime_ref"] == arm["cpu_runtime_ref"]
             and provider["init"]["uid"] == fabro.uid and provider["init"]["boot_id"] == fabro.boot_id
             and provider["outer_holder"]["net_namespace"] == fabro.network_namespace)
    subject = hashlib.sha256(json.dumps({"url": fabro.base_url, "netns": fabro.network_namespace,
                                         "boot": fabro.boot_id}, sort_keys=True).encode()).hexdigest()
    native_sha = digest({"fabro_instance": job["native_fabro_instance_ref"]["sha256"],
                         "serving_instance": provider_sha, "observation_identity": subject})
    return provider, native_sha


def _check_worker(snapshot, root, arm, scope, role, m, workers, check):
    sha = m["cpu_worker_receipt_sha256"]
    if sha not in workers:
        workers[sha] = _sealed(snapshot, root / "run/provider-workers" / (sha + ".json"), sha, check=check, limit=16384)
    worker = workers[sha]
    _require(worker["schema"] == "forge-c/managed-cpu-worker/1" and worker["backend"] == "cpu"
             and worker["role"] == scope["role"].removeprefix("swe3-") and worker["alias"] == role["model"]
             and worker["instance_sha256"] == m["provider_instance_sha256"]
             and worker["runtime_sha256"] == arm["cpu_runtime_ref"]["sha256"]
             and worker["model"]["sha256"] == role["weight_sha256"])


def _project_row(request, registered, ledger, metadata, refusal, pre, measurement, provider_sha, closed):
    scope = registered["scope"] if registered is not None else pre
    reasons = set()
    if not closed:
        reasons.add("NATIVE_CLOSURE_UNPROVEN")
    if ledger is not None and ledger["state"] != "QUIESCENT":
        reasons.add("REQUEST_NOT_QUIESCENT")
    if ledger is not None and metadata is None:
        reasons.add("MISSING_REQUEST_METADATA")
    if registered is not None and provider_sha is None:
        reasons.add("NATIVE_INSTANCE_UNPROVEN")
    tokens = dict.fromkeys(("input_tokens", "output_tokens", "cached_tokens", "reported_tokens"))
    if ledger is not None and ledger.get("sent_at") is not None:
        effect = "SENT_MEASURED" if ledger["reported_tokens"] is not None else "SENT_UNKNOWN"
        if effect == "SENT_MEASURED":
            tokens = {field: ledger.get(field) for field in tokens}
        else:
            reasons.add("PROVIDER_USAGE_UNKNOWN")
    elif closed and (ledger is None or ledger["state"] == "QUIESCENT"):
        effect = "NOT_SENT"
        tokens.update(input_tokens=0, output_tokens=0, reported_tokens=0)
    else:
        effect = "EFFECT_UNPROVEN"
        reasons.add("PROVIDER_EFFECT_UNPROVEN")
    measured_refusal = pre or refusal
    registered = registered or {}
    return {"request_id": request, "role": scope["role"], "model": scope["model"] if pre and not registered else scope["model_id"],
            "task_key": scope["task_key"], "packet_sha256": scope["packet_sha256"], "visit": registered.get("scope", {}).get("visit"),
            "registration_sha256": registered.get("registration_sha256"),
            "sender_receipt_sha256": registered.get("sender_receipt_sha256"),
            "gateway_receipt_sha256": registered.get("gateway_receipt_sha256"), "raw_body_sha256": registered.get("body_sha256"),
            "ledger_sha256": digest(ledger) if ledger is not None else None, "metadata_sha256": digest(metadata) if metadata else None,
            "refusal_sha256": digest(measured_refusal) if measured_refusal else None,
            "measurement_sha256": digest(measurement) if measurement else None,
            "sanitized_body_sha256": measurement["sha256"] if measurement else ledger["body_sha256"] if ledger else None,
            "provider_instance_sha256": provider_sha if registered else None,
            "cpu_worker_receipt_sha256": measurement["cpu_worker_receipt_sha256"] if measurement else None,
            "refusal_code": measured_refusal["code"] if measured_refusal else None,
            "ledger_state": ledger["state"] if ledger else None, "effect": effect, **tokens,
            "reserved_tokens": ledger["reserved_tokens"] if ledger else 0 if closed else None,
            "charged_tokens": ledger["charge"] if ledger else 0 if closed else None, "reasons": sorted(reasons)}


def observe_job_requests(reader: ReadSnapshot, root: Path, job_id: str, *, database_id: tuple[int, int]) -> dict:
    """Project the original protected request roster and exact read-only ledger subset."""
    try:
        _require(isinstance(reader, ReadSnapshot) and reader.path == _queue_path(root)
                 and reader.remaining_rows <= 200000 and reader.remaining_bytes <= 256 * 1024 * 1024
                 and reader.timeout_s <= 120 and database_identity(root) == database_id
                 and type(job_id) is str and re.fullmatch(r"afo-product-[a-f0-9]{24}", job_id))
        def check():
            _remaining(reader)

        check()
        connection = reader.connect()
        snapshot = _Snapshot(root)
        job, document, case, name, arm, source, attempt, outbox, wrapper = _product_context(connection, snapshot, root, job_id, check)
        _remaining(reader)
        execution, native_id, terminal, quiet, closed = _execution(reader, connection, job, attempt, outbox, check)
        directory = root / "state/afo/qualification-manifests" / (job["native_experiment_ref"]["sha256"] + "-evidence") / job_id
        check()
        with snapshot.directory(directory, optional=True, code=INVALID) as fd:
            _require(fd is not None, INCOMPLETE)
        inventory = visit.observe(directory, timeout_s=_remaining(reader))
        registrations = _check_visits(inventory, job, document, case, name, arm, source, execution, check)
        ledgers = _ledger(connection, job, check)
        events = _request_evidence(connection, job_id, check)
        _require(ledgers.keys() <= registrations.keys() and events[METADATA].keys() <= ledgers.keys()
                 and events[REFUSAL].keys() <= registrations.keys() and not events[REFUSAL].keys() & ledgers.keys()
                 and not events[PRE_REFUSAL].keys() & (ledgers.keys() | events[REFUSAL].keys() | events[METADATA].keys()))
        check()
        holder = connection.execute("SELECT holder FROM afo_resource_ownership WHERE resource='generation'").fetchone()
        closed = bool(closed and (holder is None or holder["holder"] not in ledgers)
                      and all(row["state"] == "QUIESCENT" for row in ledgers.values()))
        if closed:
            _require(all(row["quiescence_ref"] == quiet["evidence_ref"] for row in ledgers.values()))
        fabro_ref = job.get("native_fabro_instance_ref")
        _require(fabro_ref is not None, INCOMPLETE)
        _require(type(fabro_ref) is dict and fabro_ref.keys() == {"path", "sha256"} and _hex(fabro_ref["sha256"]))
        fabro_path = root / "run/fabro-instances" / (fabro_ref["sha256"] + ".json")
        _require(fabro_ref["path"] == str(fabro_path))
        fabro = runtime._instance_record(_sealed(snapshot, fabro_path, fabro_ref["sha256"], check=check, limit=runtime.LIMIT))
        _require(fabro.storage == str(root / "fabro/storage") and fabro.uid == os.getuid())
        providers = {}
        workers = {}
        measurements = {}
        requests = sorted(registrations.keys() | events[PRE_REFUSAL].keys())
        for request in requests:
            _remaining(reader)
            global_row = connection.execute("SELECT job_id,mission_id,record FROM afo_request_ledger WHERE request_id=?",
                                            (request,)).fetchone()
            ledger = ledgers.get(request)
            _require((global_row is None) == (ledger is None))
            if global_row is not None:
                _require((global_row["job_id"], global_row["mission_id"], _decode(global_row["record"]))
                         == (job_id, job["mission_id"], ledger))
            registration = registrations.get(request)
            pre = events[PRE_REFUSAL].get(request)
            if pre is not None:
                _require(pre.keys() == {"request_id", "task_key", "packet_sha256", "role", "model",
                                         "code", "state", "provider_called"} and pre["state"] == "REFUSED_BEFORE_REGISTRATION"
                         and pre["provider_called"] is False and _hex(pre["task_key"]) and _hex(pre["packet_sha256"])
                         and _code(pre["code"]) and pre["role"] in ("swe3-author", "swe3-inspector")
                         and pre["model"] == document["roles"][pre["role"].removeprefix("swe3-")]["model"])
                if registration:
                    scope = registration["scope"]
                    _require(all(pre[key] == scope[key] for key in ("role", "task_key", "packet_sha256"))
                             and pre["model"] == scope["model_id"] and registration["sender_receipt_sha256"] is None
                             and registration["gateway_receipt_sha256"] is None)
                continue
            scope = registration["scope"]
            role = document["roles"][scope["role"].removeprefix("swe3-")]
            if ledger is not None:
                _require(ledger["input_tokens_reserved"] + ledger["output_cap"] <= role["context_tokens"])
            measured = events[METADATA].get(request) or events[REFUSAL].get(request)
            if ledger is not None or measured is not None:
                _require(all(registration[key] is not None for key in ("sender_receipt_sha256", "gateway_receipt_sha256", "body_sha256")))
            measurement = (_check_measurement(measured, scope, role, job, ledger, refusal=request in events[REFUSAL])
                           if measured is not None else None)
            if measurement is not None:
                _check_worker(snapshot, root, arm, scope, role, measurement, workers, check)
                measurements[request] = measurement
            sha = ledger["provider_instance_sha256"] if ledger else measurement["provider_instance_sha256"] if measurement else None
            if sha is not None:
                if sha not in providers:
                    providers[sha] = _historical_provider(snapshot, root, job, arm, document, fabro, sha, check)
                provider, native_sha = providers[sha]
                _require(scope["native_instance_sha256"] == native_sha
                         and (ledger is None or ledger["provider_instance"] == provider))
        _require(len(providers) <= 1)
        provider_sha = next(iter(providers), None)
        if provider_sha:
            _require(all(row["scope"]["native_instance_sha256"] == providers[provider_sha][1] for row in registrations.values()))
        projected = [_project_row(request, registrations.get(request), ledgers.get(request), events[METADATA].get(request),
                                  events[REFUSAL].get(request), events[PRE_REFUSAL].get(request),
                                  measurements.get(request), provider_sha, closed) for request in requests]
        _remaining(reader)
        snapshot.recheck()
        current_inventory = visit.observe(directory, timeout_s=_remaining(reader))
        _require(digest(current_inventory) == digest(inventory), INCOMPLETE)
        check()
        snapshot.recheck()
        check()
        _require(database_identity(root) == database_id)
        _remaining(reader)
        reader.connect()
        return {"schema": SCHEMA, "job_id": job_id, "mission_id": job["mission_id"], "order_id": job["order_id"],
                "attempt_id": job["attempt_id"], "manifest_sha256": job["native_experiment_ref"]["sha256"],
                "case_id": case["case_id"], "arm": name, "native_run_id": native_id, "job_sha256": digest(job),
                "inventory_sha256": digest(inventory), "execution_sha256": digest(execution),
                "mission_execution_sha256": digest(wrapper), "mission_reserved_tokens": wrapper["reserved_tokens"],
                "mission_charged_tokens": wrapper["charge"], "terminal_sha256": digest(terminal) if terminal else None,
                "quiescence_sha256": digest(quiet) if quiet else None, "closure": "CLOSED" if closed else "UNPROVEN",
                "accounting_complete": closed and all(not row["reasons"] and row["effect"] in ("NOT_SENT", "SENT_MEASURED")
                                                       for row in projected), "requests": projected}
    except QueueError as exc:
        if exc.code in ("OBSERVATION_SNAPSHOT_BOUND_EXCEEDED", "OBSERVATION_SNAPSHOT_NOT_CURRENT"):
            code = BOUND
        elif exc.code == "OBSERVATION_DATABASE_UNAVAILABLE":
            code = INCOMPLETE
        else:
            code = INVALID
        raise Refused(code) from None
    except sqlite3.Error as exc:
        error = getattr(exc, "sqlite_errorcode", None)
        if error in (sqlite3.SQLITE_INTERRUPT, sqlite3.SQLITE_TOOBIG) or time.monotonic() > reader.deadline:
            code = BOUND
        elif error in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED, sqlite3.SQLITE_CANTOPEN):
            code = INCOMPLETE
        else:
            code = INVALID
        raise Refused(code) from None
    except Refused as exc:
        if exc.code in (INVALID, INCOMPLETE, BOUND, provenance.OBSERVATION_BUSY, visit.OBSERVATION_BOUND):
            raise Refused(exc.code) from None
        raise Refused(INCOMPLETE if exc.code == visit.INCOMPLETE else INVALID) from None
    except FileNotFoundError:
        raise Refused(INCOMPLETE) from None
    except (OSError, ValueError, KeyError, TypeError, AttributeError, RecursionError, OverflowError):
        raise Refused(INVALID) from None


# C2a.4: read-only job task-note outcomes (native-experiment-accounting.md, contract revision 3).
NOTES_SCHEMA = "forge-c/native-experiment-job-notes/1"
NOTE_NAME = re.compile(r"([0-9a-f]{64})\.visit-([1-9][0-9]{0,9})\.json")
NOTE_RESULTS = ("VALID", "REVISE", "WAITING_FOR_GATEWAY")
EXPERIMENTAL_NOTE_FIELDS = ("request_id", "native_job_id", "protected_visit", "native_registration_sha256")
PRODUCT_JOB = re.compile(r"afo-product-[a-f0-9]{24}")
NOTE_ENTRY_LIMIT = 200000
NOTE_BYTE_LIMIT = 256 * 1024 * 1024

# C2a.6: read-only arm request accounting aggregation (native-experiment-accounting.md, contract revision 3).
ARM_SCHEMA = "forge-c/native-experiment-arm-requests/1"
BINDING_FIELDS = ("job_id", "nonce", "mission_id", "order_id", "attempt_id", "operations_epoch")  # dispatch.py:206-208
STRUCTURED_CODE = re.compile(r"[A-Za-z][A-Za-z0-9_:-]{0,95}")  # the literal at lrtx/structured.py:555 and :628
ROW_REASONS = ("MISSING_REQUEST_METADATA", "NATIVE_CLOSURE_UNPROVEN", "NATIVE_INSTANCE_UNPROVEN",
               "PROVIDER_EFFECT_UNPROVEN", "PROVIDER_USAGE_UNKNOWN", "REQUEST_NOT_QUIESCENT")  # C2a.2 refinement 6
ARM_INVALID_REASONS = ("BINDING_FOREIGN", "FOREIGN_MISSION_EXECUTION", "FOREIGN_REQUEST", "JOB_OBSERVATION_INVALID",
                       "NOTE_EFFECT_CONFLICT", "NOTE_REFUSAL_CONFLICT", "NOTES_INVALID", "OTHER_JOB_NOTE_CONFLICT")
ARM_INCOMPLETE_REASONS = ("ATTEMPT_NOT_TERMINAL", "AUTHORITY_UNVERIFIED", "JOB_LAUNCH_UNSETTLED", "JOB_NOT_DISPATCHED",
                          "JOB_UNOBSERVED", "NO_PRODUCT_JOB", "NON_PRODUCT_MISSION_EXECUTION", "NOTE_ABSENT",
                          "NOTES_UNOBSERVED", "ORDER_NOT_TERMINAL", "OTHER_JOB_NOTE_UNVERIFIED", "RECOVERY_ATTEMPT",
                          *ROW_REASONS)
ARM_LEVEL_REASONS = ("ATTEMPT_NOT_TERMINAL", "BINDING_FOREIGN", "FOREIGN_MISSION_EXECUTION", "FOREIGN_REQUEST",
                     "NO_PRODUCT_JOB", "NON_PRODUCT_MISSION_EXECUTION", "ORDER_NOT_TERMINAL", "RECOVERY_ATTEMPT")
MAPPED = (QueueError, sqlite3.Error, Refused, FileNotFoundError, OSError, ValueError, KeyError, TypeError, AttributeError,
          RecursionError, OverflowError, yaml.YAMLError, jsonschema.exceptions.ValidationError,
          jsonschema.exceptions.SchemaError)


def _read_note(path, task, match, before):
    """Read one note whose pre-read lstat passed; a change during the read is INCOMPLETE, a bad note INVALID."""
    from . import fault_observer
    from .private_prepared_launch import _revision

    try:
        raw = fault_observer.read_bytes(path, LIMIT)
    except (Refused, OSError):
        raise Refused(INCOMPLETE) from None
    _require(_revision(os.lstat(path)) == _revision(before), INCOMPLETE)
    value = strict_json(raw, LIMIT)
    key, attempt = match.group(1), int(match.group(2))
    _require(type(value) is dict and value.get("task") == task and value.get("key") == key
             and type(value.get("attempt")) is int and value["attempt"] == attempt)
    present = [field for field in EXPERIMENTAL_NOTE_FIELDS if field in value]
    _require(len(present) == len(EXPERIMENTAL_NOTE_FIELDS))
    _require(type(value["request_id"]) is str
             and provenance._matches(provenance.ID_PATTERNS["request_id"], value["request_id"])
             and type(value["native_job_id"]) is str and PRODUCT_JOB.fullmatch(value["native_job_id"])
             and type(value["protected_visit"]) is int and 1 <= value["protected_visit"] <= visit.MAX_VISIT
             and _hex(value["native_registration_sha256"]) and _hex(value.get("packet"))
             and type(value.get("role")) is str and type(value.get("model")) is str
             and value.get("result") in NOTE_RESULTS
             and ("receipt_sha256" in value) == (value["result"] == "VALID")
             and (value["result"] != "VALID" or _hex(value["receipt_sha256"])))
    return raw, value


def observe_job_notes(root: Path, work_order: str, projection: dict, *, max_entries: int = NOTE_ENTRY_LIMIT,
                      max_bytes: int = NOTE_BYTE_LIMIT, timeout_s: float = 120) -> dict:
    """Join a closed C2a.2 job projection to the experimental task notes of its prepared order (read-only)."""
    try:
        from . import native_experiment_adapter as adapter
        from .private_prepared_launch import _revision

        _require(isinstance(root, Path) and root.is_absolute() and os.path.realpath(root) == str(root))
        _require(type(projection) is dict and projection.get("schema") == SCHEMA
                 and type(projection.get("job_id")) is str and PRODUCT_JOB.fullmatch(projection["job_id"]))
        _require(type(work_order) is str and work_order not in ("", ".", "..") and work_order == Path(work_order).name
                 and order_id_for("line-local", work_order) == projection["order_id"])
        _require(type(max_entries) is int and 1 <= max_entries <= NOTE_ENTRY_LIMIT
                 and type(max_bytes) is int and 1 <= max_bytes <= NOTE_BYTE_LIMIT
                 and type(timeout_s) in (int, float) and math.isfinite(timeout_s) and 0 < timeout_s <= 120)
        _require(projection["closure"] == "CLOSED", INCOMPLETE)
        deadline = time.monotonic() + timeout_s

        def clock():
            _require(time.monotonic() <= deadline, BOUND)

        detail = root / "state/workorders" / work_order / "detailed-design"
        tasks_root = detail / "tasks"
        entries, note_bytes = 0, 0
        listings, directories, read = {}, {}, {}
        notes = {}
        present = os.path.lexists(tasks_root)
        if present:
            _require(os.path.realpath(detail) == str(detail))

            def listed(directory):
                nonlocal entries
                clock()
                directories[directory] = adapter._rework_dir(directory)
                names = []
                with os.scandir(directory) as scan:
                    for entry in scan:
                        entries += 1
                        _require(entries <= max_entries, BOUND)
                        names.append(entry.name)
                listings[directory] = tuple(sorted(names))
                return listings[directory]

            directories[detail] = adapter._rework_dir(detail)
            for task in listed(tasks_root):
                folder = tasks_root / task
                names = listed(folder)
                _require(not any(name.startswith(".publish-") for name in names), INCOMPLETE)
                for name in names:
                    match = NOTE_NAME.fullmatch(name)
                    if match is None:
                        continue
                    clock()
                    path = folder / name
                    before = os.lstat(path)
                    _require(stat.S_ISREG(before.st_mode) and before.st_uid == os.getuid() and before.st_nlink == 1
                             and before.st_mode & 0o022 == 0 and before.st_size <= LIMIT)
                    note_bytes += before.st_size
                    _require(note_bytes <= max_bytes, BOUND)
                    raw, value = _read_note(path, task, match, before)
                    read[path] = _revision(before)
                    _require(value["request_id"] not in notes)
                    notes[value["request_id"]] = (path, raw, value)
        rows = projection["requests"]
        _require(type(rows) is list)
        out, matched = [], set()
        complete = True
        for row in rows:
            request = row["request_id"]
            refused = row["visit"] is None or (row["refusal_code"] is not None and row["sender_receipt_sha256"] is None)
            found = notes.get(request)
            if refused:
                _require(found is None)
                outcome = None
            elif found is None:
                outcome = "ABSENT"
                complete = False
            else:
                _, _, value = found
                _require(value["native_job_id"] == projection["job_id"] and value["protected_visit"] == row["visit"]
                         and value["key"] == row["task_key"]
                         and value["native_registration_sha256"] == row["registration_sha256"]
                         and value["role"] == row["role"] and value["model"] == row["model"]
                         and value["packet"] == row["packet_sha256"])
                outcome = "NOTED"
            _require(request not in matched)
            matched.add(request)
            path, raw, value = found if found is not None else (None, None, {})
            out.append({"request_id": request, "note_outcome": outcome,
                        "note_path": str(path.relative_to(detail)) if path is not None else None,
                        "note_sha256": hashlib.sha256(raw).hexdigest() if raw is not None else None,
                        "result": value.get("result"), "receipt_sha256": value.get("receipt_sha256"),
                        "refusal_code": value.get("refusal_code"), "transport_failure": value.get("transport_failure")})
        others = {}
        for request, (_, _, value) in notes.items():
            if request in matched:
                continue
            _require(value["native_job_id"] != projection["job_id"])
            others.setdefault(value["native_job_id"], []).append(request)
        clock()
        if not present:
            _require(not os.path.lexists(tasks_root), INCOMPLETE)
        else:
            for directory, names in listings.items():
                clock()
                with os.scandir(directory) as scan:
                    _require(tuple(sorted(entry.name for entry in scan)) == names, INCOMPLETE)
            for directory, revision in directories.items():
                _require(_revision(os.lstat(directory)) == revision, INCOMPLETE)
            for path, revision in read.items():
                _require(_revision(os.lstat(path)) == revision, INCOMPLETE)
        return {"schema": NOTES_SCHEMA, "job_id": projection["job_id"], "order_id": projection["order_id"],
                "work_order": work_order, "projection_sha256": digest(projection), "entries": entries,
                "note_bytes": note_bytes, "notes": out,
                "other_job_notes": [{"native_job_id": job, "request_ids": sorted(requests)}
                                    for job, requests in sorted(others.items())],
                "notes_complete": complete}
    except Refused as exc:
        if exc.code in (INVALID, INCOMPLETE, BOUND):
            raise Refused(exc.code) from None
        raise Refused(INVALID) from None
    except FileNotFoundError:
        raise Refused(INCOMPLETE) from None
    except (OSError, ValueError, KeyError, TypeError, AttributeError, RecursionError, OverflowError):
        raise Refused(INVALID) from None


# C2a.6: read-only arm request accounting aggregation (native-experiment-accounting.md, contract revision 3).
def _refusal_code(exc, reader):
    """Map one exception exactly as the C2a.2 chain, plus the YAML and JSON Schema types C2a.5b catches."""
    if isinstance(exc, QueueError):
        if exc.code in ("OBSERVATION_SNAPSHOT_BOUND_EXCEEDED", "OBSERVATION_SNAPSHOT_NOT_CURRENT"):
            return BOUND
        return INCOMPLETE if exc.code == "OBSERVATION_DATABASE_UNAVAILABLE" else INVALID
    if isinstance(exc, sqlite3.Error):
        error = getattr(exc, "sqlite_errorcode", None)
        if error in (sqlite3.SQLITE_INTERRUPT, sqlite3.SQLITE_TOOBIG) or time.monotonic() > reader.deadline:
            return BOUND
        if error in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED, sqlite3.SQLITE_CANTOPEN):
            return INCOMPLETE
        return INVALID
    if isinstance(exc, Refused):
        if exc.code in (INVALID, INCOMPLETE, BOUND, provenance.OBSERVATION_BUSY, visit.OBSERVATION_BOUND):
            return exc.code
        return INCOMPLETE if exc.code == visit.INCOMPLETE else INVALID
    if isinstance(exc, FileNotFoundError):
        return INCOMPLETE
    if isinstance(exc, MAPPED):
        return INVALID
    raise exc  # Any other exception type is not caught.


def _not_started_job(reader, connection, snapshot, root, jid, *, is_owner, case_id, arm_name, check):
    """Prove a local launch that made no provider request (C2a.6 step 7, checks 1-9)."""
    from . import native_experiment_adapter as adapter

    # 1. Every C2a.2 identity check; the binding only for its owner.
    job, document, case, name, arm, source, attempt, outbox, wrapper = _product_context(
        connection, snapshot, root, jid, check, check_binding=is_owner)
    _require((case["case_id"], name) == (case_id, arm_name))
    # 2.
    execution = _liveness(connection, job, check)
    # 3.
    proof = _evidence(connection, jid, "LAUNCH_NOT_STARTED", check)
    _require(proof is not None and proof["kind"] == "LOCAL_LAUNCH_NOT_STARTED")
    _validate_terminal_proof(proof, execution)
    # 4.
    terminal = _evidence(connection, jid, "NATIVE_TERMINAL", check)
    quiet = _evidence(connection, jid, "QUIESCENCE", check)
    _require(all(value is None or value == proof for value in (terminal, quiet)))
    _require(quiet is not None, INCOMPLETE)
    # 5.
    _require(_evidence(connection, jid, "PRODUCT_NATIVE_SUBMIT_INTENT", check) is None)
    # 6.
    _require(execution["execution_liveness"] == "NOT_STARTED" and execution["resource_lease"] == "RELEASED", INCOMPLETE)
    check()
    holder = connection.execute("SELECT holder FROM afo_resource_ownership WHERE resource='inference'").fetchone()
    _require(holder is None or holder["holder"] != jid, INCOMPLETE)
    # 7.
    _require(attempt.get("fabro_run_id") is None and outbox["state"] != "ACKED" and outbox["ack_ref"] is None)
    _require(attempt["state"] not in ("DISPATCH_PENDING", "UNKNOWN"), INCOMPLETE)
    _require(attempt["state"] in ("FAILED", "CANCELLED"))
    # 8.
    _require(_ledger(connection, job, check) == {}
             and all(not values for values in _request_evidence(connection, jid, check).values()))
    # 9. An empty or absent evidence directory; step 11 rechecks both.
    directory = adapter.evidence_directory(root, job)
    check()
    absent_directory = None
    with snapshot.directory(directory, optional=True, code=INVALID) as fd:
        if fd is not None:
            names = tuple(sorted(os.listdir(fd)))
            _require(names == ())
            snapshot.directory_listings[directory] = names
        else:
            absent_directory = directory
    return {"failure_type": proof["failure_type"], "execution_sha256": digest(execution), "proof_sha256": digest(proof),
            "mission_reserved_tokens": wrapper["reserved_tokens"], "mission_charged_tokens": wrapper["charge"],
            "absent_directory": absent_directory}


def _cross_check(row, entry):
    """Rules X0-X5: a NOTED entry's typed refusal and transport outcome against its request row (pure)."""
    code, failure = entry["refusal_code"], entry["transport_failure"]
    # X0: the only writers' types and grammar; a failure stops here.
    if not ((code is None or (type(code) is str and STRUCTURED_CODE.fullmatch(code)))
            and (failure is None or (type(failure) is str and failure.isidentifier()))):
        return {"NOTE_REFUSAL_CONFLICT"}
    reasons = set()
    # X1
    if (code is not None and failure is not None) or (entry["result"] == "VALID" and (code is not None or failure is not None)):
        reasons.add("NOTE_REFUSAL_CONFLICT")
    # X2
    if code is None and failure is None and row["effect"] not in ("SENT_MEASURED", "SENT_UNKNOWN"):
        reasons.add("NOTE_EFFECT_CONFLICT")
    # X3
    if code is not None and code.startswith("admission_") and not (
            row["effect"] == "NOT_SENT" and row["ledger_sha256"] is None and row["gateway_receipt_sha256"] is None):
        reasons.add("NOTE_EFFECT_CONFLICT")
    # X4
    if entry["result"] == "WAITING_FOR_GATEWAY" and code != "admission_wait_timeout":
        reasons.add("NOTE_REFUSAL_CONFLICT")
    # X5
    if row["refusal_code"] is not None and row["sender_receipt_sha256"] is not None:
        status = 400 if row["refusal_code"] in ("CAPABILITY_LIMIT", "COMPUTE_CONTEXT_DOES_NOT_FIT") else 429
        allowed = {"HTTP_" + str(status), "HTTP_500"} | (
            {row["refusal_code"]} if STRUCTURED_CODE.fullmatch(row["refusal_code"]) else set())
        if not (entry["result"] == "REVISE" and (failure is not None or code in allowed)):
            reasons.add("NOTE_REFUSAL_CONFLICT")
    return reasons


def _native_job(reader, root, jid, *, order_id, ref, case, name, work_order, database_id):
    """Step 8 (and step 9 for a CLOSED projection) for the binding owner; returns the entry fields it sets."""
    from . import native_experiment_authority as authority

    out = {"job_class": None, "projection": None, "notes": None, "authority": None, "authority_state": None,
           "reasons": set()}
    _remaining(reader)
    try:
        result = authority.observe_job_authority(reader, root, jid, database_id=database_id)
    except Refused as exc:
        if exc.code == INVALID:
            return {**out, "authority_state": "INVALID", "job_class": "INVALID", "reasons": {"JOB_OBSERVATION_INVALID"}}
        if exc.code != INCOMPLETE:
            raise
        out["authority_state"] = "INCOMPLETE"
        _remaining(reader)
        try:
            projection = observe_job_requests(reader, root, jid, database_id=database_id)
        except Refused as inner:
            if inner.code == INVALID:
                return {**out, "job_class": "INVALID", "reasons": {"JOB_OBSERVATION_INVALID"}}
            if inner.code == INCOMPLETE:
                return {**out, "job_class": "UNOBSERVED", "reasons": {"JOB_UNOBSERVED"}}
            raise
        out["reasons"].add("AUTHORITY_UNVERIFIED")
    else:
        if result["outcome"] != "VERIFIED":  # C2a.5b returns only VERIFIED; anything else is INVALID evidence
            return {**out, "authority_state": "INVALID", "job_class": "INVALID", "reasons": {"JOB_OBSERVATION_INVALID"}}
        out.update(authority=result, authority_state="VERIFIED")
        projection = result["projection"]
    reasons = out["reasons"]
    if ((projection["job_id"], projection["order_id"], projection["manifest_sha256"], projection["case_id"],
         projection["arm"]) != (jid, order_id, ref["sha256"], case["case_id"], name)):
        reasons.add("JOB_OBSERVATION_INVALID")
        return {**out, "job_class": "INVALID"}
    if projection["closure"] != "CLOSED":
        reasons.add("NATIVE_CLOSURE_UNPROVEN")
    for row in projection["requests"]:
        reasons.update(row["reasons"])
    out.update(job_class="OBSERVED", projection=projection)
    if projection["closure"] != "CLOSED":
        return out
    # Step 9: notes, then the typed-refusal cross-check.
    try:
        notes = observe_job_notes(root, work_order, projection, max_entries=NOTE_ENTRY_LIMIT,
                                  max_bytes=NOTE_BYTE_LIMIT, timeout_s=_remaining(reader))
    except Refused as exc:
        if exc.code == INVALID:
            reasons.add("NOTES_INVALID")
        elif exc.code == INCOMPLETE:
            reasons.add("NOTES_UNOBSERVED")
        else:
            raise
        return out
    if [entry["request_id"] for entry in notes["notes"]] != [row["request_id"] for row in projection["requests"]]:
        reasons.add("NOTES_INVALID")
        return out
    for row, entry in zip(projection["requests"], notes["notes"]):
        if entry["note_outcome"] == "ABSENT":
            reasons.add("NOTE_ABSENT")
        elif entry["note_outcome"] == "NOTED":
            reasons.update(_cross_check(row, entry))
    out["notes"] = notes
    return out


def _role_totals(rows):
    def count(predicate):
        return sum(1 for row in rows if predicate(row))

    measured = [row for row in rows if row["effect"] == "SENT_MEASURED"]
    unknown = [row for row in rows if row["effect"] in ("SENT_UNKNOWN", "EFFECT_UNPROVEN")]
    codes = {}
    for row in rows:
        if row["refusal_code"] is not None:
            codes[row["refusal_code"]] = codes.get(row["refusal_code"], 0) + 1
    sent_unknown = count(lambda row: row["effect"] == "SENT_UNKNOWN")
    effect_unproven = count(lambda row: row["effect"] == "EFFECT_UNPROVEN")
    return {"requests": len(rows), "not_sent": count(lambda row: row["effect"] == "NOT_SENT"),
            "sent_measured": len(measured), "sent_unknown": sent_unknown, "effect_unproven": effect_unproven,
            "input_tokens": sum(row["input_tokens"] for row in measured),
            "output_tokens": sum(row["output_tokens"] for row in measured),
            "reported_tokens": sum(row["reported_tokens"] for row in measured),
            "cached_tokens": sum(row["cached_tokens"] for row in measured if row["cached_tokens"] is not None),
            "cached_unreported": sum(1 for row in measured if row["cached_tokens"] is None),
            "unknown_usage": sent_unknown + effect_unproven,
            "unknown_charged_tokens": sum(row["charged_tokens"] for row in unknown if row["charged_tokens"] is not None),
            "unknown_unbounded": count(lambda row: row["effect"] == "EFFECT_UNPROVEN" and row["charged_tokens"] is None),
            "reserved_tokens": sum(row["reserved_tokens"] for row in rows if row["reserved_tokens"] is not None),
            "charged_tokens": sum(row["charged_tokens"] for row in rows if row["charged_tokens"] is not None),
            "refusals": sum(codes.values()), "refusal_codes": dict(sorted(codes.items())),
            "pre_registration_refusals": count(lambda row: row["visit"] is None),
            "notes_absent": count(lambda row: row["note_outcome"] == "ABSENT"),
            "note_refusals": count(lambda row: row["note_refusal_code"] is not None),
            "note_transport_failures": count(lambda row: row["note_transport_failure"] is not None)}


def _combine(arm_reasons: set[str], entries: list[dict]) -> dict:
    """Steps 10 and 12: depends only on its arguments and never mutates them."""
    arm_reasons = set(arm_reasons)
    entries = [{**entry, "reasons": set(entry["reasons"])} for entry in entries]
    # 1. One projection.
    _require(sum(entry["projection"] is not None for entry in entries) <= 1)
    # 2. Other-job notes.
    classes = {entry["job_id"]: entry["job_class"] for entry in entries}
    for entry in entries:
        if entry["notes"] is None:
            continue
        for other in entry["notes"]["other_job_notes"]:
            entry["reasons"].add("OTHER_JOB_NOTE_UNVERIFIED" if classes.get(other["native_job_id"]) == "UNOBSERVED"
                                 else "OTHER_JOB_NOTE_CONFLICT")
    # 3. Per-request projections, totals and the digest.
    requests = []
    for entry in entries:
        projection, notes = entry["projection"], entry["notes"]
        if projection is None:
            continue
        for index, row in enumerate(projection["requests"]):
            note = notes["notes"][index] if notes is not None else None
            requests.append({**row, "job_id": entry["job_id"], "attempt_id": entry["attempt_id"],
                             "note_outcome": note["note_outcome"] if note is not None else "UNOBSERVED",
                             "note_sha256": note["note_sha256"] if note is not None else None,
                             "note_result": note["result"] if note is not None else None,
                             "note_refusal_code": note["refusal_code"] if note is not None else None,
                             "note_transport_failure": note["transport_failure"] if note is not None else None})
    requests.sort(key=lambda row: row["request_id"])
    roles = {role: _role_totals([row for row in requests if row["role"] == "swe3-" + role])
             for role in ("author", "inspector")}
    total = {key: roles["author"][key] + roles["inspector"][key] for key in roles["author"] if key != "refusal_codes"}
    codes = dict(roles["author"]["refusal_codes"])
    for code, number in roles["inspector"]["refusal_codes"].items():
        codes[code] = codes.get(code, 0) + number
    total["refusal_codes"] = dict(sorted(codes.items()))
    totals = {**roles, "all": {key: total[key] for key in roles["author"]}}
    # 4. jobs.
    jobs = []
    for entry in entries:
        projection, notes, authority, started = (entry["projection"], entry["notes"], entry["authority"],
                                                 entry["not_started"])
        jobs.append({
            "job_id": entry["job_id"], "attempt_id": entry["attempt_id"], "job_class": entry["job_class"],
            "binding_owner": entry["binding_owner"],
            "closure": projection["closure"] if projection is not None else None,
            "accounting_complete": projection["accounting_complete"] if projection is not None else None,
            "projection_sha256": digest(projection) if projection is not None else None,
            "notes_sha256": digest(notes) if notes is not None else None,
            "authority": entry["authority_state"],
            "authority_sha256": authority["authority_sha256"] if authority is not None else None,
            "publication": authority["publication"] if authority is not None else None,
            "revoked": authority["revoked"] if authority is not None else [],
            "launch_failure_type": started["failure_type"] if started is not None else None,
            "execution_sha256": (projection["execution_sha256"] if projection is not None
                                 else started["execution_sha256"] if started is not None else None),
            "not_started_proof_sha256": started["proof_sha256"] if started is not None else None,
            **{key: (projection[key] if projection is not None else started[key] if started is not None else None)
               for key in ("mission_reserved_tokens", "mission_charged_tokens")},
            "reasons": sorted(entry["reasons"])})
    revoked = sorted(set().union(*(job["revoked"] for job in jobs)))
    publication = ("REVOKED" if revoked else
                   "CURRENT" if any(entry["authority_state"] == "VERIFIED" for entry in entries) else None)
    # 5. Reasons and outcome.
    reasons = sorted(arm_reasons | set().union(*(entry["reasons"] for entry in entries)))
    outcome = ("INVALID" if set(reasons) & set(ARM_INVALID_REASONS) else "INCOMPLETE" if reasons else "ELIGIBLE")
    return {"jobs": jobs, "requests": requests, "requests_sha256": digest(requests), "totals": totals,
            "revoked": revoked, "publication": publication, "reasons": reasons, "outcome": outcome}


def observe_arm_requests(reader: ReadSnapshot, root: Path, manifest_ref: dict, work_order: str, *,
                         database_id: tuple[int, int]) -> dict:
    """Aggregate the request accounting of one native experiment arm (read-only; not qualification)."""
    try:
        return _observe_arm(reader, root, manifest_ref, work_order, database_id)
    except MAPPED as exc:
        raise Refused(_refusal_code(exc, reader)) from None


def _observe_arm(reader, root, manifest_ref, work_order, database_id):
    def check():
        _remaining(reader)

    # 0. Inputs.
    _require(isinstance(reader, ReadSnapshot) and reader.path == _queue_path(root)
             and reader.remaining_rows <= 200000 and reader.remaining_bytes <= 256 * 1024 * 1024
             and reader.timeout_s <= 120 and database_identity(root) == database_id)
    _require(state_dir().resolve() == (root / "state").resolve())
    _require(type(work_order) is str)
    ref = manifest.validate_ref(manifest_ref)
    # 1. Manifest and arm.
    document = manifest.load(ref, root)
    arms = [(case, name, arm) for case in document["cases"] for name, arm in case["arms"].items()
            if arm["work_order"] == work_order]
    _require(len(arms) == 1)
    case, name, arm = arms[0]
    order_id = order_id_for("line-local", work_order)
    mission_id = arm["mission"]["mission_id"]
    # 2. Order and mission link.
    connection = reader.connect()
    order = _row(connection, "SELECT * FROM afo_work_orders WHERE order_id=?", (order_id,), check)
    _require((order["request_id"], order["tenant_scope"], order["launch_scope"]) == (work_order, "line-local", None))
    link = _row(connection, "SELECT mission_id FROM afo_mission_orders WHERE order_id=?", (order_id,), check)
    _require(link["mission_id"] == mission_id)
    # 3. Attempts and jobs.
    arm_reasons = set()
    check()
    rows = connection.execute("SELECT attempt_id,seq,state,record FROM afo_attempts WHERE order_id=? ORDER BY seq",
                              (order_id,)).fetchall()
    attempts, jobs = [], []
    for row in rows:
        check()
        record = _decode(row["record"], sealed=False)
        contracts.require("attempt", record)
        _require(row["attempt_id"] == order_id + "-a" + str(row["seq"])
                 and (record["attempt_id"], record["order_id"], record["attempt_seq"], record["state"])
                 == (row["attempt_id"], order_id, row["seq"], row["state"]))
        recovery_plan_id = record.get("recovery_plan_id")
        recovery = recovery_plan_id is not None
        if recovery:
            arm_reasons.add("RECOVERY_ATTEMPT")
        jid = _job_id(row["attempt_id"])
        found = connection.execute("SELECT record FROM afo_product_jobs WHERE job_id=?", (jid,)).fetchone()
        if found is not None:
            job = _decode(found["record"])
            _require(job["job_id"] == jid and job["order_id"] == order_id and job["native_experiment_ref"] == ref)
            jobs.append((row, recovery, jid, job))
        attempts.append({"attempt_id": row["attempt_id"], "seq": row["seq"], "state": row["state"],
                         "recovery_plan_id": recovery_plan_id, "job_id": jid if found is not None else None,
                         "job_class": None})
    # 4. Mission executions and mission ledger.
    job_ids = {jid for _, _, jid, _ in jobs}
    check()
    executions = connection.execute("SELECT identity,kind FROM afo_mission_executions WHERE mission_id=?",
                                    (mission_id,)).fetchall()
    other = set()
    for execution in executions:
        if execution["kind"] == "PRODUCT":
            if execution["identity"] not in job_ids:
                arm_reasons.add("FOREIGN_MISSION_EXECUTION")
        else:
            arm_reasons.add("NON_PRODUCT_MISSION_EXECUTION")
            other.add(execution["identity"])
    check()
    ledger_jobs = connection.execute("SELECT request_id,job_id FROM afo_request_ledger WHERE mission_id=?",
                                     (mission_id,)).fetchall()
    if any(row["job_id"] not in job_ids and row["job_id"] not in other for row in ledger_jobs):
        arm_reasons.add("FOREIGN_REQUEST")
    # 5. Terminality.
    if order["state"] not in contracts.fsm()["order_terminal"]:
        arm_reasons.add("ORDER_NOT_TERMINAL")
    if any(row["state"] in ATTEMPT_EDGES for row in rows):
        arm_reasons.add("ATTEMPT_NOT_TERMINAL")
    if not jobs:
        arm_reasons.add("NO_PRODUCT_JOB")
    # 6. Binding owner.
    owner, snapshot = None, None
    if jobs:
        snapshot = _Snapshot(root)
        path = root / "state/workorders" / work_order / "workspace/.forge-run/durable-binding.json"
        check()
        raw = snapshot.read(path, limit=16384, optional=True, mode=0o400, code=INVALID)
        if raw is not None:
            binding = _decode(raw)
            matches = [jid for _, _, jid, job in jobs
                       if {key: job[key] for key in BINDING_FIELDS if key in job} == binding]
            if matches:
                owner = matches[0]
            else:
                arm_reasons.add("BINDING_FOREIGN")
    # 7-9. Per-job class, native observation and notes.
    entries = []
    for row, recovery, jid, job in jobs:
        check()
        entry = {"job_id": jid, "attempt_id": row["attempt_id"], "job_class": None, "binding_owner": jid == owner,
                 "projection": None, "notes": None, "authority": None, "authority_state": None, "not_started": None,
                 "reasons": set()}
        entries.append(entry)
        if recovery:  # (a)
            entry["job_class"] = "UNOBSERVED"
            continue
        try:
            if _evidence(connection, jid, "LAUNCH_NOT_STARTED", check) is not None:  # (b)
                entry["not_started"] = _not_started_job(reader, connection, snapshot, root, jid, is_owner=jid == owner,
                                                        case_id=case["case_id"], arm_name=name, check=check)
                entry["job_class"] = "NOT_STARTED"
            elif jid == owner:  # (c)
                entry.update(_native_job(reader, root, jid, order_id=order_id, ref=ref, case=case, name=name,
                                         work_order=work_order, database_id=database_id))
            else:
                terminal = _evidence(connection, jid, "NATIVE_TERMINAL", check)
                entry["job_class"] = "UNOBSERVED"
                if terminal is not None and terminal["kind"] == "NOT_DISPATCHED":  # (d)
                    entry["reasons"].add("JOB_NOT_DISPATCHED")
                else:  # (e)
                    entry["reasons"].add("JOB_LAUNCH_UNSETTLED")
        except MAPPED as exc:
            code = _refusal_code(exc, reader)
            if code == INVALID:
                entry.update(job_class="INVALID", reasons={"JOB_OBSERVATION_INVALID"})
            elif code == INCOMPLETE:
                entry.update(job_class="UNOBSERVED", reasons={"JOB_UNOBSERVED"})
            else:
                raise Refused(code) from None
    classes = {entry["job_id"]: entry["job_class"] for entry in entries}
    for attempt in attempts:
        attempt["job_class"] = classes.get(attempt["job_id"])
    # 10 and 12. Combination and outcome.
    result = _combine(arm_reasons, entries)
    # 11. Re-observation.
    if snapshot is not None:
        snapshot.recheck()
    for entry in entries:
        if entry["not_started"] is not None and entry["not_started"]["absent_directory"] is not None:
            _require(not os.path.lexists(entry["not_started"]["absent_directory"]), INCOMPLETE)
    _require(database_identity(root) == database_id)
    _remaining(reader)
    reader.connect()
    noted = next((entry["notes"] for entry in entries if entry["notes"] is not None), None)
    return {"schema": ARM_SCHEMA, "manifest_sha256": ref["sha256"], "case_id": case["case_id"], "repeat": case["repeat"],
            "arm": name, "work_order": work_order, "order_id": order_id, "mission_id": mission_id,
            "order_state": order["state"], "attempts": attempts, "binding_owner": owner,
            "arm_reasons": sorted(arm_reasons), "note_entries": noted["entries"] if noted is not None else 0,
            "note_bytes": noted["note_bytes"] if noted is not None else 0, **result}
