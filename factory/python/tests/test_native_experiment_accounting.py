"""Original SQLite request accounting fixtures, without model or owner authority."""
from copy import deepcopy
import hashlib
import json
import os
from pathlib import Path
from types import SimpleNamespace

import pytest

from forge_factory.afo import line_orders, line_recovery_coordination
from forge_factory.afo import native_experiment_accounting as accounting
from forge_factory.afo import native_experiment_visit as visit, native_request_provenance as provenance
from forge_factory.afo.durable import Refused, canonical, digest, immutable_json, validate
from forge_factory.afo.execution_lifecycle import Executions
from forge_factory.afo.product_job import _job_id
from forge_factory.afo.queue import ReadSnapshot, Store, order_id_for
from forge_factory.common import utc_now
from forge_factory.fabro.private_observation import PRIVATE_TERMINAL_DIALECT
from forge_factory.lrtx.request_measurement import METHOD
from test_native_experiment_manifest import fixture_document, private_dir, write_manifest

RUN = "01NATIVEFIXTURE"
NONCE = "e" * 32
BOOT = "12345678-1234-1234-1234-123456789abc"


@pytest.fixture
def job_fixture(tmp_path):
    return build_job(tmp_path)


def build_job(tmp_path, *, prepare=None):
    """C2a.5b: prepare(root, doc, case, arm) may change doc in place and return ordered overrides."""
    root = private_dir(tmp_path, "work")
    doc = fixture_document(root)
    case = doc["cases"][0]
    arm = case["arms"]["baseline"]
    wo = arm["work_order"]
    order_id = order_id_for("line-local", wo)
    attempt = order_id + "-a1"
    jid = _job_id(attempt)
    mission = arm["mission"]
    source_dir = private_dir(root, "state/workorders/" + wo)
    quality = {"allow_pass_with_findings": True}
    source = {"work_order": wo, "factory_revision": arm["revision"], "input_receipt": case["input_receipt"],
              "quality": quality, "order_sha256": digest("order"), "files": {"graph": digest("graph")},
              "driver_class": "generic"}
    source_path = source_dir / "grouped-source.json"
    arm["grouped_source_ref"] = {"path": str(source_path), "sha256": immutable_json(source_path, source)}
    doc["acceptance_policy_sha256"] = digest(quality)
    overrides = prepare(root, doc, case, arm) if prepare else {}
    ref = write_manifest(root, doc)
    workspace = private_dir(root, "state/workorders/" + wo + "/workspace")
    binding = private_dir(workspace, ".forge-run") / "durable-binding.json"
    origin = overrides.get("origin") or {"campaign_path": str(root / "campaign.json")}
    control_ref = overrides.get("control_ref") or {"path": str(root / "control.json"), "sha256": digest("control")}
    spec = {"schema": line_orders.ORDER_SCHEMA, "wo": wo, "profile": "cpu", "revision": arm["revision"],
            "phase": "SWE.3", "durable_control": control_ref}
    spec["digest"] = line_orders._digest(spec)
    spec_path = private_dir(root, "state/supervisor/line-orders") / (wo + ".json")
    spec_raw = json.dumps(spec, indent=2).encode()
    spec_path.write_bytes(spec_raw)
    spec_path.chmod(0o600)
    spec_ref = {"path": str(spec_path), "sha256": hashlib.sha256(spec_raw).hexdigest()}
    job = {"job_id": jid, "nonce": NONCE, "mission_id": mission["mission_id"], "order_id": order_id,
           "attempt_id": attempt, "operations_epoch": 1, "profile": "cpu", "work_class": "PRODUCT",
           "line_origin": origin, "factory_revision": {"commit": arm["revision"], "dirty": False},
           "line_role_authority_ref": control_ref, "grouped_source_ref": arm["grouped_source_ref"],
           "native_experiment_ref": ref, "policy_sha256": arm["policy_sha256"], "profile_sha256": doc["profile_sha256"],
           "product_role_trials": {doc["roles"][role]["model"]: arm["role_trials"][role] for role in doc["roles"]},
           "workspace": str(workspace), "binding": str(binding), "reserved_tokens": 40000}
    job.update(overrides.get("job") or {})
    immutable_json(binding, {key: job[key] for key in ("job_id", "nonce", "mission_id", "order_id", "attempt_id", "operations_epoch")})
    fabro = {"base_url": "http://127.0.0.1:38080", "version": PRIVATE_TERMINAL_DIALECT, "pid": 42,
             "boot_id": BOOT, "start_ticks": "1", "uid": os.getuid(), "network_namespace": "net:[123]",
             "executable": str(root / "fabro-bin"), "executable_sha256": digest("fabro-exe"),
             "executable_id": [1, 2], "storage": str(root / "fabro/storage"), "storage_id": [1, 3],
             "sqlite_id": [1, 4], "listener_inode": "99"}
    fabro_sha = digest(fabro)
    fabro_path = private_dir(root, "run/fabro-instances") / (fabro_sha + ".json")
    job["native_fabro_instance_ref"] = {"path": str(fabro_path), "sha256": immutable_json(fabro_path, fabro)}
    parent = {"uid": os.getuid(), "start_ticks": "2", "boot_id": BOOT, "pid_namespace": "pid:[2]", "namespace_pid": 2}
    init = {**parent, "pid_namespace": "pid:[3]", "namespace_pid": 1}
    provider = {"schema": "forge-c/managed-provider-instance/2", "init": init, "parent": parent,
                "init_pid": 43, "parent_pid": 44, "profile": "cpu", "profile_sha256": doc["profile_sha256"],
                "root": str(root), "observer_user_namespace": "user:[2]", "cpu_runtime_ref": arm["cpu_runtime_ref"],
                "outer_holder": {"pid": 45, "identity": parent, "net_namespace": fabro["network_namespace"],
                                 "owner_view": {"user_namespace": "user:[3]", "observer_user_namespace": "user:[2]",
                                                "observer_uid": os.getuid(), "uid_map": [[os.getuid(), os.getuid(), 1]]}}}
    provider_sha = digest(provider)
    immutable_json(private_dir(root, "run/provider-instances") / (provider_sha + ".json"), provider)
    subject = hashlib.sha256(json.dumps({"url": fabro["base_url"], "netns": fabro["network_namespace"],
                                         "boot": BOOT}, sort_keys=True).encode()).hexdigest()
    instance_sha = digest({"fabro_instance": fabro_sha, "serving_instance": provider_sha, "observation_identity": subject})
    workers = {}
    for role, pin in doc["roles"].items():
        value = {"schema": "forge-c/managed-cpu-worker/1", "backend": "cpu", "role": role, "alias": pin["model"],
                 "instance_sha256": provider_sha, "runtime_sha256": arm["cpu_runtime_ref"]["sha256"],
                 "model": {"sha256": pin["weight_sha256"]}}
        sha = digest(value)
        immutable_json(private_dir(root, "run/provider-workers") / (sha + ".json"), value)
        workers[role] = sha
    directory = private_dir(root, "state/afo/qualification-manifests/" + ref["sha256"] + "-evidence/" + jid)
    at = utc_now()
    store = Store(private_dir(root, "state/supervisor") / "line-queue.sqlite3")
    envelope = {"schema_version": "1.0", "request_id": wo, "tenant_scope": "line-local",
                "manifest_sha256": digest("fixture-manifest"), "input_manifest_ref": "fixture",
                "approved_by": "fixture", "authorization_ref": arm["line_policy_authorization_id"],
                "driver_class": "generic", "target": "fixture", "safety_scope": "fixture",
                "model_profile": "cpu", "submitted_utc": at, "payload_digest": spec["digest"]}
    envelope.update(overrides.get("envelope") or {})
    attempt_record = {"schema_version": "1.0", "order_id": order_id, "attempt_id": attempt, "attempt_seq": 1,
                      "state": "RUNNING", "workspace_ref": "workorder:" + wo, "factory_revision": arm["revision"],
                      "created_utc": at, "fabro_run_id": RUN, "evidence_refs": ["nonce:" + NONCE]}
    key = "launch:" + attempt
    command = Store._command_id("FABRO_LAUNCH", key)
    payload = {"attempt_id": attempt, "operations_epoch": 1,
               "line_worker": {"schema": line_recovery_coordination.REQUEST_SCHEMA, "mode": "PRODUCT",
                               "order_id": order_id, "attempt_id": attempt, "spec_ref": spec_ref,
                               "control_ref": control_ref, "line_origin": origin}}
    execution = Executions._reserved_record(jid, mission["mission_id"], NONCE, 1)
    proof = {"kind": "AUTHORITATIVE_NATIVE_TERMINAL", "native_run_ids": [RUN], "observations": {RUN: "SUCCEEDED"},
             "evidence_ref": "native-terminals:" + digest({RUN: "SUCCEEDED"})}
    execution.update(admission_state="NATIVE_ACCEPTED", identity_state="CONFIRMED", native_run_ids=[RUN],
                     execution_liveness="QUIESCENT", resource_lease="RELEASED", quiescence_evidence_ref=proof["evidence_ref"])
    validate("execution-lifecycle", execution)
    with store.tx() as c:
        c.execute("INSERT INTO afo_work_orders(order_id,tenant_scope,request_id,manifest_sha256,input_manifest_ref,envelope,"
                  "priority,state,created_utc,created_epoch,policy_sha256,authorization_id,fencing_epoch) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                  (order_id, "line-local", wo, envelope["manifest_sha256"], envelope["input_manifest_ref"], json.dumps(envelope),
                   "NORMAL", "RUNNING", at, 1, overrides.get("order_policy_sha256", arm["policy_sha256"]),
                   arm["line_policy_authorization_id"], 1))
        c.execute("INSERT INTO afo_attempts(attempt_id,order_id,seq,state,record,created_utc) VALUES (?,?,?,?,?,?)",
                  (attempt, order_id, 1, "RUNNING", json.dumps(attempt_record), at))
        c.execute("INSERT INTO afo_commands_outbox(command_id,kind,idempotency_key,order_id,attempt_id,fencing_epoch,"
                  "payload,state,created_utc,ack_ref) VALUES (?,?,?,?,?,?,?,?,?,?)",
                  (command, "FABRO_LAUNCH", key, order_id, attempt, 1, canonical(payload).decode(), "ACKED", at, "fabro_run:" + RUN))
        c.execute("INSERT INTO afo_missions VALUES (?,?,?)", (mission["mission_id"], mission["lineage"],
                  canonical({**mission, "authorization_ref": arm["line_control_authorization_id"], "created_at": at}).decode()))
        c.execute("INSERT INTO afo_mission_orders VALUES (?,?)", (order_id, mission["mission_id"]))
        wrapper = {"identity": jid, "kind": "PRODUCT", "reserved_tokens": job["reserved_tokens"], "reported_tokens": None,
                   "charge": job["reserved_tokens"], "imported": False, "evidence_refs": [], "created_at": at}
        c.execute("INSERT INTO afo_mission_executions VALUES (?,?,?,?)", (jid, mission["mission_id"], "PRODUCT", canonical(wrapper).decode()))
        c.execute("INSERT INTO afo_product_jobs VALUES (?,?)", (jid, canonical(job).decode()))
        c.execute("INSERT INTO afo_execution_liveness VALUES (?,?,?,?)",
                  (execution["execution_id"], jid, mission["mission_id"], canonical(execution).decode()))
        for kind in ("NATIVE_TERMINAL", "QUIESCENCE"):
            c.execute("INSERT INTO afo_execution_evidence VALUES (?,?,?,?)", (jid, kind, canonical(proof).decode(), digest(proof)))
    return SimpleNamespace(root=root, store=store, job=job, doc=doc, case=case, arm=arm, source=source, directory=directory,
                           provider=provider, provider_sha=provider_sha, instance_sha=instance_sha, workers=workers,
                           attempt_record=attempt_record, command=command, payload=payload, execution=execution)


def _observe(f):
    identity = accounting.database_identity(f.root)
    with ReadSnapshot(f.store.path, max_rows=200000, max_bytes=256 * 1024 * 1024) as reader:
        return accounting.observe_job_requests(reader, f.root, f.job["job_id"], database_id=identity)


def _replace_record(f, table, column, key, value, *, canonical_bytes=True):
    # Test fixture only; no runtime table name is supplied externally.
    raw = canonical(value).decode() if canonical_bytes else json.dumps(value, indent=2)
    with f.store.tx() as c:
        c.execute(f"UPDATE {table} SET record=? WHERE {column}=?", (raw, key))


def _event(f, kind, value):
    with f.store.tx() as c:
        c.execute("INSERT OR REPLACE INTO afo_execution_evidence VALUES (?,?,?,?)",
                  (f.job["job_id"], kind, canonical(value).decode(), digest(value)))


def _request(f, index, *, role="author", kind="measured", pair=True, sent_at=None):
    request = "structured-request-" + format(index, "032x")
    pin = f.doc["roles"][role]
    scope = {"manifest_sha256": f.job["native_experiment_ref"]["sha256"], "case_id": f.case["case_id"], "arm": "baseline",
             "order_id": f.job["order_id"], "native_order_id": f.arm["work_order"], "order_sha256": f.source["order_sha256"],
             "attempt_id": f.job["attempt_id"], "job_id": f.job["job_id"], "native_run_id": RUN,
             "native_instance_sha256": f.instance_sha, "source_revision": f.arm["revision"],
             "source_tree_sha256": f.arm["tree_sha256"], "export_sha256": f.arm["export_sha256"],
             "graph_sha256": f.source["files"]["graph"], "role": "swe3-" + role, "skill_sha256": pin["skill_sha256"],
             "model_id": pin["model"], "model_sha256": pin["weight_sha256"], "task_key": digest("task" + str(index)),
             "packet_sha256": digest("packet" + str(index)), "request_id": request}
    if kind == "pre":
        _event(f, accounting.PRE_REFUSAL + request,
               {"request_id": request, "task_key": scope["task_key"], "packet_sha256": scope["packet_sha256"],
                "role": scope["role"], "model": scope["model_id"], "code": "FIXTURE_REFUSAL",
                "state": "REFUSED_BEFORE_REGISTRATION", "provider_called": False})
        return request, None, None
    scope = visit.register(f.directory, scope)
    body = {"model": scope["model_id"], "messages": [{"role": "user", "content": "fixture"}],
            "forge_execution": {**{key: scope[key] for key in ("job_id", "request_id", "role")}, "nonce": NONCE}}
    raw = json.dumps(body).encode()
    visit.capture(f.directory, scope, provenance.SENDER, raw, nonce=NONCE)
    if pair:
        visit.capture(f.directory, scope, provenance.GATEWAY, raw, nonce=NONCE)
    if kind == "unmeasured":
        return request, None, None
    m = {"sha256": digest({"sanitized": request}), "serialized_bytes": 100, "input_tokens": 153,
         "method": METHOD, "native_measured": True, "counts": {"serialized_request": 10, "chat_template": 20,
                                                               "non_message_controls": 5}, "framing_reserve_tokens": 128,
         "chat_template_sha256": digest("fixture-template"), "wall_ms": 1.0, "provider_instance_sha256": f.provider_sha,
         "cpu_worker_receipt_sha256": f.workers[role]}
    evidence = {"request_id": request, "body_sha256": m["sha256"], "measurement": m, "model": scope["model_id"],
                "role": scope["role"], "output_cap": 128, "policy_sha256": f.job["policy_sha256"]}
    if kind == "refused":
        evidence.update(code="CAPABILITY_LIMIT", detail="fixture", upstream_called=False)
        _event(f, accounting.REFUSAL + request + ":" + m["sha256"], evidence)
        return request, None, evidence
    evidence.update(schema_mode="json_schema", reasoning_effort="none")
    _event(f, accounting.METADATA + request, evidence)
    ledger = {"request_id": request, "accounting": "settled-usage/1", "mission_id": f.job["mission_id"],
              "job_id": f.job["job_id"], "body_sha256": m["sha256"], "input_tokens_reserved": m["input_tokens"],
              "output_cap": 128, "reserved_tokens": 281, "reported_tokens": None, "charge": 281, "state": "QUIESCENT",
              "created_at": utc_now(), "quiescence_ref": f.execution["quiescence_evidence_ref"],
              "provider_instance": f.provider, "provider_instance_sha256": f.provider_sha}
    if kind != "reserved":
        ledger["sent_at"] = sent_at or utc_now()
    if kind == "measured":
        ledger.update(input_tokens=12, output_tokens=4, cached_tokens=3, reported_tokens=16, charge=16)
    with f.store.tx() as c:
        c.execute("INSERT INTO afo_request_ledger VALUES (?,?,?,?,?)",
                  (request, f.job["mission_id"], f.job["job_id"], ledger["state"], canonical(ledger).decode()))
    return request, ledger, evidence


def test_observe_original_requests_and_unknown_usage(job_fixture):
    f = job_fixture
    a, _, _ = _request(f, 1)
    b, _, _ = _request(f, 2, role="inspector", kind="unknown")
    c, _, _ = _request(f, 3, role="inspector", kind="refused")
    d, _, _ = _request(f, 4, kind="reserved")
    e, _, _ = _request(f, 5, kind="pre")
    g, _, _ = _request(f, 6, kind="unmeasured", pair=False)
    before = f.store.path.read_bytes()
    report = _observe(f)
    assert f.store.path.read_bytes() == before
    assert report["closure"] == "CLOSED" and report["accounting_complete"] is False
    rows = {r["request_id"]: r for r in report["requests"]}
    assert list(rows) == [a, b, c, d, e, g]
    assert (rows[a]["effect"], rows[a]["input_tokens"], rows[a]["output_tokens"], rows[a]["cached_tokens"]) == (
        "SENT_MEASURED", 12, 4, 3)
    assert rows[a]["raw_body_sha256"] != rows[a]["sanitized_body_sha256"]
    assert rows[a]["reasons"] == [] and rows[a]["reported_tokens"] == 16
    assert rows[b]["effect"] == "SENT_UNKNOWN" and rows[b]["reasons"] == ["PROVIDER_USAGE_UNKNOWN"]
    assert rows[b]["reported_tokens"] is None and rows[b]["charged_tokens"] == 281
    for request in (c, d, e, g):
        assert rows[request]["effect"] == "NOT_SENT" and rows[request]["reported_tokens"] == 0
        assert rows[request]["reasons"] == []
    assert rows[c]["refusal_code"] == "CAPABILITY_LIMIT" and rows[e]["visit"] is None
    assert rows[d]["reserved_tokens"] == rows[d]["charged_tokens"] == 281


def test_observe_empty_and_measured_complete(job_fixture):
    f = job_fixture
    assert _observe(f)["accounting_complete"] is True
    _request(f, 1)
    _request(f, 2, role="inspector")
    assert _observe(f)["accounting_complete"] is True


def test_delayed_ack_preserves_known_usage_without_zero(job_fixture):
    f = job_fixture
    _request(f, 1)
    _request(f, 2, kind="reserved")
    record = {**f.attempt_record, "state": "DISPATCH_PENDING", "factory_revision": "pending", "fabro_run_id": None}
    with f.store.tx() as c:
        c.execute("UPDATE afo_attempts SET state=?, record=? WHERE attempt_id=?", ("DISPATCH_PENDING", json.dumps(record), f.job["attempt_id"]))
        c.execute("UPDATE afo_commands_outbox SET state='IN_FLIGHT',ack_ref=NULL WHERE command_id=?", (f.command,))
    projected = _observe(f)
    assert projected["closure"] == "UNPROVEN" and not projected["accounting_complete"]
    first, second = projected["requests"]
    assert first["effect"] == "SENT_MEASURED" and first["reported_tokens"] == 16
    assert second["effect"] == "EFFECT_UNPROVEN" and second["reported_tokens"] is None
    assert second["reasons"] == ["NATIVE_CLOSURE_UNPROVEN", "PROVIDER_EFFECT_UNPROVEN"]


def test_foreign_global_ledger_identity_is_invalid(job_fixture):
    f = job_fixture
    request, ledger, _ = _request(f, 1)
    with f.store.tx() as c:
        c.execute("UPDATE afo_request_ledger SET job_id=?, record=? WHERE request_id=?",
                  ("foreign-job", canonical({**ledger, "job_id": "foreign-job"}).decode(), request))
        c.execute("DELETE FROM afo_execution_evidence WHERE kind=?", (accounting.METADATA + request,))
    with pytest.raises(Refused, match=accounting.INVALID):
        _observe(f)


def test_missing_metadata_for_never_sent_reservation_is_incomplete(job_fixture):
    f = job_fixture
    request, _, _ = _request(f, 1, kind="reserved")
    with f.store.tx() as c:
        c.execute("DELETE FROM afo_execution_evidence WHERE kind=?", (accounting.METADATA + request,))
    report = _observe(f)
    assert report["requests"][0]["effect"] == "NOT_SENT"
    assert report["requests"][0]["reasons"] == ["MISSING_REQUEST_METADATA"]
    assert not report["accounting_complete"]


@pytest.mark.parametrize("change", ["method", "counts", "input_tokens", "native_measured", "cpu_worker_receipt_sha256",
                                     "provider_instance_sha256", "wall_ms"])
def test_changed_native_measurement_refused(job_fixture, change):
    f = job_fixture
    request, _, metadata = _request(f, 1)
    metadata["measurement"][change] = {"method": "estimate", "counts": {"serialized_request": 5}, "input_tokens": 154,
                                       "native_measured": False, "cpu_worker_receipt_sha256": "0"*64,
                                       "provider_instance_sha256": "0"*64, "wall_ms": True}[change]
    _event(f, accounting.METADATA + request, metadata)
    expected = accounting.INCOMPLETE if change == "cpu_worker_receipt_sha256" else accounting.INVALID
    with pytest.raises(Refused, match=expected):
        _observe(f)


@pytest.mark.parametrize("kind", ["measured", "refused"])
def test_measured_evidence_requires_original_pair(job_fixture, kind):
    _request(job_fixture, 1, kind=kind, pair=False)
    with pytest.raises(Refused, match=accounting.INVALID):
        _observe(job_fixture)


def test_noncanonical_ledger_refused(job_fixture):
    f = job_fixture
    request, ledger, _ = _request(f, 1)
    _replace_record(f, "afo_request_ledger", "request_id", request, ledger, canonical_bytes=False)
    with pytest.raises(Refused, match=accounting.INVALID):
        _observe(f)


def test_later_ambiguous_native_run_retains_measured_usage(job_fixture):
    f = job_fixture
    _request(f, 1)
    record = {**f.execution, "identity_state": "AMBIGUOUS", "native_run_ids": [RUN, "01OTHERFIXTURE"]}
    _replace_record(f, "afo_execution_liveness", "job_id", f.job["job_id"], record)
    report = _observe(f)
    assert report["native_run_id"] is None and report["closure"] == "UNPROVEN"
    assert report["requests"][0]["reported_tokens"] == 16 and not report["accounting_complete"]


def test_wrong_original_line_worker_control(job_fixture):
    f = job_fixture
    payload = deepcopy(f.payload)
    payload["line_worker"]["control_ref"]["sha256"] = digest("foreign")
    with f.store.tx() as c:
        c.execute("UPDATE afo_commands_outbox SET payload=? WHERE command_id=?", (canonical(payload).decode(), f.command))
    with pytest.raises(Refused, match=accounting.INVALID):
        _observe(f)


def test_original_db_identity_and_expired_shared_deadline(job_fixture):
    f = job_fixture
    ident = accounting.database_identity(f.root)
    with ReadSnapshot(f.store.path, max_rows=200000, max_bytes=256 * 1024 * 1024) as reader:
        with pytest.raises(Refused, match=accounting.INVALID):
            accounting.observe_job_requests(reader, f.root, f.job["job_id"], database_id=(ident[0], ident[1]+1))
        reader.deadline = 0
        with pytest.raises(Refused, match=accounting.BOUND):
            accounting.observe_job_requests(reader, f.root, f.job["job_id"], database_id=ident)


def test_final_inventory_is_reobserved(job_fixture, monkeypatch):
    f = job_fixture
    _request(f, 1)
    original = visit.observe
    calls = []

    def mutated(*args, **kwargs):
        result = original(*args, **kwargs)
        calls.append(True)
        if len(calls) == 1:
            _request(f, 2, kind="unmeasured", pair=False)
        return result

    monkeypatch.setattr(visit, "observe", mutated)
    with pytest.raises(Refused, match=accounting.INCOMPLETE):
        _observe(f)
    assert len(calls) == 2


def _set_attempt(f, record):
    with f.store.tx() as c:
        c.execute("UPDATE afo_attempts SET state=?, record=? WHERE attempt_id=?",
                  (record["state"], json.dumps(record), f.job["attempt_id"]))


def _set_command(f, *, state=None, ack=None, payload=None):
    with f.store.tx() as c:
        if state is not None:
            c.execute("UPDATE afo_commands_outbox SET state=?,ack_ref=? WHERE command_id=?",
                      (state, ack, f.command))
        if payload is not None:
            c.execute("UPDATE afo_commands_outbox SET payload=? WHERE command_id=?",
                      (canonical(payload).decode(), f.command))


def _set_execution(f, record):
    _replace_record(f, "afo_execution_liveness", "job_id", f.job["job_id"], record)


def _clear_proof(f):
    with f.store.tx() as c:
        c.execute("DELETE FROM afo_execution_evidence WHERE job_id=? AND kind IN ('NATIVE_TERMINAL','QUIESCENCE')",
                  (f.job["job_id"],))


@pytest.mark.parametrize("change,code", [
    ("missing-nonce", accounting.INCOMPLETE), ("foreign-nonce", accounting.INVALID),
    ("competing-nonce", accounting.INVALID), ("duplicate-nonce", accounting.INVALID),
    ("wrong-ack", accounting.INVALID), ("wrong-epoch", accounting.INVALID),
    ("duplicate-command", accounting.INVALID)])
def test_original_dispatch_identity(job_fixture, change, code):
    f = job_fixture
    if change.endswith("nonce"):
        refs = {"missing-nonce": [], "foreign-nonce": ["nonce:" + "f"*32],
                "competing-nonce": ["nonce:" + "f"*32, "nonce:" + NONCE],
                "duplicate-nonce": ["nonce:" + NONCE, "nonce:" + NONCE]}[change]
        _set_attempt(f, {**f.attempt_record, "evidence_refs": refs})
    elif change == "wrong-ack":
        _set_command(f, state="ACKED", ack="fabro_run:01OTHERFIXTURE")
    elif change == "wrong-epoch":
        _set_command(f, payload={**f.payload, "operations_epoch": 2})
    else:
        with f.store.tx() as c:
            c.execute("INSERT INTO afo_commands_outbox(command_id,kind,idempotency_key,order_id,attempt_id,fencing_epoch,"
                      "payload,state,created_utc,ack_ref) VALUES (?,?,?,?,?,?,?,?,?,?)",
                      (Store._command_id("FABRO_LAUNCH", "other-launch"), "FABRO_LAUNCH", "other-launch",
                       f.job["order_id"], f.job["attempt_id"], 1, canonical(f.payload).decode(),
                       "ACKED", utc_now(), "fabro_run:" + RUN))
    with pytest.raises(Refused, match=code):
        _observe(f)


@pytest.mark.parametrize("field,code", [("missing", accounting.INCOMPLETE), ("contradictory", accounting.INVALID)])
def test_original_request_quiescence(job_fixture, field, code):
    f = job_fixture
    request, ledger, _ = _request(f, 1)
    if field == "missing":
        ledger.pop("quiescence_ref")
    else:
        ledger["quiescence_ref"] = "native-terminals:" + digest("foreign terminal")
    _replace_record(f, "afo_request_ledger", "request_id", request, ledger)
    with pytest.raises(Refused, match=code):
        _observe(f)


def test_native_terminal_missing_keeps_usage_but_not_closure(job_fixture):
    f = job_fixture
    _request(f, 1)
    _clear_proof(f)
    report = _observe(f)
    assert report["closure"] == "UNPROVEN" and not report["accounting_complete"]
    row = report["requests"][0]
    assert row["effect"] == "SENT_MEASURED" and row["reported_tokens"] == 16
    assert row["reasons"] == ["NATIVE_CLOSURE_UNPROVEN"]


def test_active_job_with_no_requests_has_no_complete_account(job_fixture):
    f = job_fixture
    _clear_proof(f)
    record = {**f.execution, "execution_liveness": "LIVE", "resource_lease": "HELD",
              "quiescence_evidence_ref": None}
    _set_execution(f, record)
    report = _observe(f)
    assert report["closure"] == "UNPROVEN" and report["requests"] == []
    assert not report["accounting_complete"]


def test_active_unknown_request_retains_usage(job_fixture):
    f = job_fixture
    request, ledger, _ = _request(f, 1)
    _clear_proof(f)
    _set_execution(f, {**f.execution, "execution_liveness": "LIVE", "resource_lease": "HELD",
                       "quiescence_evidence_ref": None})
    ledger.update(state="UNKNOWN", quiescence_ref=None, charge=281)
    with f.store.tx() as c:
        c.execute("UPDATE afo_request_ledger SET state=?,record=? WHERE request_id=?",
                  (ledger["state"], canonical(ledger).decode(), request))
    report = _observe(f)
    row = report["requests"][0]
    assert row["effect"] == "SENT_MEASURED" and row["reported_tokens"] == 16 and row["charged_tokens"] == 281
    assert row["reasons"] == ["NATIVE_CLOSURE_UNPROVEN", "REQUEST_NOT_QUIESCENT"]
    assert not report["accounting_complete"]


def test_not_dispatched_native_job_never_grants_accounting_closure(job_fixture):
    f = job_fixture
    _set_attempt(f, {**f.attempt_record, "state": "CANCELLED", "factory_revision": "pending", "fabro_run_id": None})
    _set_command(f, state="QUARANTINED", ack=None)
    record = {**f.execution, "admission_state": "RESERVED", "identity_state": "NONE",
              "native_run_ids": [], "execution_liveness": "NOT_STARTED", "quiescence_evidence_ref": None}
    _set_execution(f, record)
    proof = {"kind": "NOT_DISPATCHED", "evidence_ref": "execution-intent:" + record["execution_id"]}
    for kind in ("NATIVE_TERMINAL", "QUIESCENCE"):
        _event(f, kind, proof)
    report = _observe(f)
    assert report["native_run_id"] is None and report["closure"] == "UNPROVEN"
    assert report["requests"] == [] and not report["accounting_complete"]


def test_missing_original_fabro_ref_is_incomplete(job_fixture):
    f = job_fixture
    job = dict(f.job)
    job.pop("native_fabro_instance_ref")
    _replace_record(f, "afo_product_jobs", "job_id", f.job["job_id"], job)
    with pytest.raises(Refused, match=accounting.INCOMPLETE):
        _observe(f)


def test_missing_measurement_does_not_bypass_context_bound(job_fixture):
    f = job_fixture
    request, ledger, _ = _request(f, 1, kind="reserved")
    ledger["input_tokens_reserved"] = f.doc["roles"]["author"]["context_tokens"]
    ledger["reserved_tokens"] = ledger["input_tokens_reserved"] + ledger["output_cap"]
    ledger["charge"] = ledger["reserved_tokens"]
    _replace_record(f, "afo_request_ledger", "request_id", request, ledger)
    with f.store.tx() as c:
        c.execute("DELETE FROM afo_execution_evidence WHERE kind=?", (accounting.METADATA + request,))
    with pytest.raises(Refused, match=accounting.INVALID):
        _observe(f)


@pytest.mark.parametrize("field", ["model", "role", "runtime_sha256"])
def test_worker_historical_record_mismatch(job_fixture, field):
    f = job_fixture
    request, _, metadata = _request(f, 1)
    previous = metadata["measurement"]["cpu_worker_receipt_sha256"]
    directory = f.root / "run/provider-workers"
    worker = json.loads((directory / (previous + ".json")).read_bytes())
    worker[field] = {"model": {"sha256": digest("foreign weight")}, "role": "inspector",
                     "runtime_sha256": digest("other runtime")}[field]
    sha = digest(worker)
    immutable_json(directory / (sha + ".json"), worker)
    metadata["measurement"]["cpu_worker_receipt_sha256"] = sha
    _event(f, accounting.METADATA + request, metadata)
    with pytest.raises(Refused, match=accounting.INVALID):
        _observe(f)


def test_corrupt_nested_product_job_receives_fixed_refusal(job_fixture):
    f = job_fixture
    _replace_record(f, "afo_product_jobs", "job_id", f.job["job_id"], {**f.job, "factory_revision": []})
    with pytest.raises(Refused, match=accounting.INVALID) as exc:
        _observe(f)
    assert exc.value.detail == ""


def test_corrupt_execution_receives_fixed_refusal(job_fixture):
    f = job_fixture
    _set_execution(f, {**f.execution, "resource_lease": "UNEXPECTED"})
    with pytest.raises(Refused, match=accounting.INVALID):
        _observe(f)


def test_replace_visit_directory_during_observation(job_fixture, monkeypatch):
    import shutil

    f = job_fixture
    _request(f, 1)
    original = visit.observe
    calls = []

    def replace(*args, **kwargs):
        result = original(*args, **kwargs)
        calls.append(True)
        if len(calls) == 1:
            moved = f.directory.with_name(f.directory.name + "-old")
            f.directory.rename(moved)
            shutil.copytree(moved, f.directory)
            f.directory.chmod(0o700)
        return result

    monkeypatch.setattr(visit, "observe", replace)
    with pytest.raises(Refused, match=accounting.INVALID):
        _observe(f)


def test_replace_sealed_provider_during_observation(job_fixture, monkeypatch):
    f = job_fixture
    _request(f, 1)
    original = accounting._historical_provider

    def replace(*args, **kwargs):
        result = original(*args, **kwargs)
        path = f.root / "run/provider-instances" / (f.provider_sha + ".json")
        # Same bytes and mode but distinct original inode.
        old = path.with_suffix(".old")
        path.rename(old)
        immutable_json(path, f.provider)
        return result

    monkeypatch.setattr(accounting, "_historical_provider", replace)
    with pytest.raises(Refused, match=accounting.INVALID):
        _observe(f)


@pytest.mark.parametrize("failure", ["interrupted", "length"])
def test_actual_sqlite_observation_bound(job_fixture, failure):
    import sqlite3

    f = job_fixture
    _request(f, 1)
    ident = accounting.database_identity(f.root)
    with ReadSnapshot(f.store.path, max_rows=200000, max_bytes=256 * 1024 * 1024) as reader:
        if failure == "interrupted":
            reader.reader.set_progress_handler(lambda: 1, 1)
        else:
            reader.reader.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, 128)
        with pytest.raises(Refused, match=accounting.BOUND):
            accounting.observe_job_requests(reader, f.root, f.job["job_id"], database_id=ident)


def test_unmeasured_registered_request_has_no_historical_provider_pin(job_fixture):
    f = job_fixture
    _request(f, 1, kind="unmeasured", pair=False)
    report = _observe(f)
    row = report["requests"][0]
    assert row["effect"] == "NOT_SENT" and row["reported_tokens"] == 0
    assert row["reasons"] == ["NATIVE_INSTANCE_UNPROVEN"] and not report["accounting_complete"]


@pytest.mark.parametrize("missing", ["NATIVE_TERMINAL", "QUIESCENCE"])
def test_one_missing_terminal_proof_preserves_known_observation(job_fixture, missing):
    f = job_fixture
    _request(f, 1)
    with f.store.tx() as c:
        c.execute("DELETE FROM afo_execution_evidence WHERE job_id=? AND kind=?", (f.job["job_id"], missing))
    report = _observe(f)
    assert report["closure"] == "UNPROVEN" and not report["accounting_complete"]
    assert report["requests"][0]["effect"] == "SENT_MEASURED"
    assert report["requests"][0]["reported_tokens"] == 16
    assert report["requests"][0]["reasons"] == ["NATIVE_CLOSURE_UNPROVEN"]
    assert (report["terminal_sha256"] is None) == (missing == "NATIVE_TERMINAL")
    assert (report["quiescence_sha256"] is None) == (missing == "QUIESCENCE")


def test_surviving_malformed_quiescence_proof_invalid(job_fixture):
    f = job_fixture
    _request(f, 1)
    with f.store.tx() as c:
        c.execute("DELETE FROM afo_execution_evidence WHERE job_id=? AND kind='NATIVE_TERMINAL'",
                  (f.job["job_id"],))
    malformed = {"kind": "AUTHORITATIVE_NATIVE_TERMINAL", "native_run_ids": ["01OTHERFIXTURE"],
                 "observations": {"01OTHERFIXTURE": "SUCCEEDED"},
                 "evidence_ref": "native-terminals:" + digest({"01OTHERFIXTURE": "SUCCEEDED"})}
    _event(f, "QUIESCENCE", malformed)
    with pytest.raises(Refused, match=accounting.INVALID):
        _observe(f)


@pytest.mark.parametrize("change", [None, "job_id", "launch_nonce", "lease_epoch", "failure_type", "evidence_ref", "missing"])
def test_original_local_launch_not_started_proof(job_fixture, change):
    f = job_fixture
    _set_attempt(f, {**f.attempt_record, "state": "CANCELLED", "factory_revision": "pending", "fabro_run_id": None})
    _set_command(f, state="QUARANTINED", ack=None)
    record = {**f.execution, "admission_state": "DISPATCH_INTENT_RECORDED", "identity_state": "NONE",
              "native_run_ids": [], "execution_liveness": "NOT_STARTED", "quiescence_evidence_ref": None}
    proof = {"kind": "LOCAL_LAUNCH_NOT_STARTED", "job_id": record["job_id"], "launch_nonce": record["launch_nonce"],
             "lease_epoch": record["lease_epoch"], "failure_type": "FIXTURE_LOCAL_FAILURE"}
    if change in ("job_id", "launch_nonce", "lease_epoch", "failure_type"):
        proof[change] = {"job_id": "foreign-job", "launch_nonce": "a"*32, "lease_epoch": 999,
                         "failure_type": None}[change]
    proof["evidence_ref"] = "local-launch-not-started:" + digest([
        proof["job_id"], proof["launch_nonce"], proof["lease_epoch"], proof["failure_type"]])
    if change == "evidence_ref":
        proof["evidence_ref"] = "local-launch-not-started:" + digest("foreign reference")
    elif change == "missing":
        proof.pop("job_id")
    validate("execution-lifecycle", record)
    _set_execution(f, record)
    for kind in ("LAUNCH_NOT_STARTED", "NATIVE_TERMINAL", "QUIESCENCE"):
        _event(f, kind, proof)
    if change is not None:
        with pytest.raises(Refused, match=accounting.INVALID):
            _observe(f)
    else:
        report = _observe(f)
        assert not report["accounting_complete"] and report["closure"] == "UNPROVEN"
        assert report["requests"] == [] and report["native_run_id"] is None


def test_local_source_proof_must_match_native_terminal_copy(job_fixture):
    f = job_fixture
    _set_attempt(f, {**f.attempt_record, "state": "CANCELLED", "factory_revision": "pending", "fabro_run_id": None})
    _set_command(f, state="QUARANTINED", ack=None)
    record = {**f.execution, "admission_state": "DISPATCH_INTENT_RECORDED", "identity_state": "NONE",
              "native_run_ids": [], "execution_liveness": "NOT_STARTED", "quiescence_evidence_ref": None}
    validate("execution-lifecycle", record)
    _set_execution(f, record)
    def proof(reason):
        return {"kind": "LOCAL_LAUNCH_NOT_STARTED", "job_id": record["job_id"], "launch_nonce": record["launch_nonce"],
                "lease_epoch": record["lease_epoch"], "failure_type": reason,
                "evidence_ref": "local-launch-not-started:" + digest([
                    record["job_id"], record["launch_nonce"], record["lease_epoch"], reason])}
    _event(f, "LAUNCH_NOT_STARTED", proof("ORIGINAL"))
    for kind in ("NATIVE_TERMINAL", "QUIESCENCE"):
        _event(f, kind, proof("DIFFERENT"))
    with pytest.raises(Refused, match=accounting.INVALID):
        _observe(f)



# C2a.4: read-only job task-note outcomes.
from forge_factory.afo import fault_observer  # noqa: E402
from forge_factory.lrtx import swe3_tasks  # noqa: E402


def _tasks_dir(f, task):
    return private_dir(f.root, f"state/workorders/{f.arm['work_order']}/detailed-design/tasks/{task}")


def _note(f, request, *, task="fixture-task", attempt=1, name_attempt=None, drop=(), **changes):
    scope = visit.lookup(f.directory, request)
    note = {"task": task, "role": scope["role"], "model": scope["model_id"], "attempt": attempt, "at": utc_now(),
            "key": scope["task_key"], "packet": scope["packet_sha256"], "result": "VALID", "request_id": request,
            "native_job_id": scope["job_id"], "protected_visit": scope["visit"],
            "native_registration_sha256": digest({"schema": visit.VISIT, "scope": scope}),
            "receipt_sha256": digest("receipt")}
    note.update(changes)
    for field in drop:
        note.pop(field)
    path = _tasks_dir(f, task) / f"{note['key']}.visit-{name_attempt or attempt}.json"
    swe3_tasks.save_note(path, note, True)
    return path


def _notes(f, projection=None, **kw):
    return accounting.observe_job_notes(f.root, f.arm["work_order"], projection or _observe(f), **kw)


def _refused(code, call):
    with pytest.raises(Refused) as exc:
        call()
    assert exc.value.code == code


def _scope(f, index, role="author"):
    pin = f.doc["roles"][role]
    return {"manifest_sha256": f.job["native_experiment_ref"]["sha256"], "case_id": f.case["case_id"],
            "arm": "baseline", "order_id": f.job["order_id"], "native_order_id": f.arm["work_order"],
            "order_sha256": f.source["order_sha256"], "attempt_id": f.job["attempt_id"], "job_id": f.job["job_id"],
            "native_run_id": RUN, "native_instance_sha256": f.instance_sha, "source_revision": f.arm["revision"],
            "source_tree_sha256": f.arm["tree_sha256"], "export_sha256": f.arm["export_sha256"],
            "graph_sha256": f.source["files"]["graph"], "role": "swe3-" + role, "skill_sha256": pin["skill_sha256"],
            "model_id": pin["model"], "model_sha256": pin["weight_sha256"], "task_key": digest("task" + str(index)),
            "packet_sha256": digest("packet" + str(index)),
            "request_id": "structured-request-" + format(index, "032x")}


def _registered(f, index, *, pre):
    """A registration without capture: a registered pre-refusal (pre=True) or a capture refusal (pre=False)."""
    scope = visit.register(f.directory, _scope(f, index))
    if pre:
        _event(f, accounting.PRE_REFUSAL + scope["request_id"],
               {"request_id": scope["request_id"], "task_key": scope["task_key"],
                "packet_sha256": scope["packet_sha256"], "role": scope["role"], "model": scope["model_id"],
                "code": "FIXTURE_REFUSAL", "state": "REFUSED_BEFORE_REGISTRATION", "provider_called": False})
    return scope["request_id"]


def test_job_note_outcomes(job_fixture):
    f = job_fixture
    assert _observe(f)["closure"] == "CLOSED"
    empty = _notes(f)
    assert empty["notes"] == [] and empty["notes_complete"] is True and empty["other_job_notes"] == []
    a, _, _ = _request(f, 1)
    b, _, _ = _request(f, 2, kind="unmeasured")
    c, _, _ = _request(f, 3, role="inspector", kind="unknown")
    d, _, _ = _request(f, 4)
    e, _, _ = _request(f, 5, kind="pre")
    _note(f, a)
    _note(f, b, task="revise-task", result="REVISE", drop=("receipt_sha256",))
    _note(f, c, task="waiting-task", result="WAITING_FOR_GATEWAY", drop=("receipt_sha256",))
    report = _notes(f)
    rows = {row["request_id"]: row for row in report["notes"]}
    assert [rows[r]["note_outcome"] for r in (a, b, c, d, e)] == ["NOTED", "NOTED", "NOTED", "ABSENT", None]
    assert rows[a]["result"] == "VALID" and rows[a]["receipt_sha256"] == digest("receipt")
    assert rows[b]["receipt_sha256"] is None and rows[d]["note_path"] is None
    assert rows[a]["note_path"] == f"tasks/fixture-task/{visit.lookup(f.directory, a)['task_key']}.visit-1.json"
    assert report["notes_complete"] is False
    _note(f, d, task="late-task")
    assert _notes(f)["notes_complete"] is True
    g = _registered(f, 6, pre=True)
    h, _, _ = _request(f, 7, kind="refused")
    k = _registered(f, 8, pre=False)
    rows = {row["request_id"]: row for row in _notes(f)["notes"]}
    assert [rows[r]["note_outcome"] for r in (g, h, k)] == [None, "ABSENT", "ABSENT"]
    _note(f, h, task="refused-task", result="REVISE", drop=("receipt_sha256",), refusal_code="CAPABILITY_LIMIT")
    _note(f, k, task="capture-task", result="REVISE", drop=("receipt_sha256",), refusal_code="FIXTURE_CAPTURE",
          transport_failure="FIXTURE_TRANSPORT")
    report = _notes(f)
    rows = {row["request_id"]: row for row in report["notes"]}
    assert [rows[r]["note_outcome"] for r in (g, h, k)] == [None, "NOTED", "NOTED"]
    assert rows[k]["refusal_code"] == "FIXTURE_CAPTURE" and rows[k]["transport_failure"] == "FIXTURE_TRANSPORT"
    assert rows[h]["transport_failure"] is None and report["notes_complete"] is True


def test_job_notes_ignore_non_note_files_and_list_other_jobs(job_fixture, monkeypatch):
    f = job_fixture
    a, _, _ = _request(f, 1)
    path = _note(f, a)
    folder = path.parent
    for name in ("f" * 64 + ".json", "f" * 64 + ".partition.json", "tmpX"):
        (folder / name).write_text("{}")
        (folder / name).chmod(0o600)
    read = []
    original = fault_observer.read_bytes
    monkeypatch.setattr(fault_observer, "read_bytes", lambda p, limit: read.append(p.name) or original(p, limit))
    other = "afo-product-" + "1" * 24
    foreign = "structured-request-" + "f" * 32
    other_path = _note(f, a, task="other-task", request_id=foreign, native_job_id=other)
    report = _notes(f)
    assert report["entries"] == 2 + 4 + 1 and sorted(read) == sorted([path.name, other_path.name])
    assert report["other_job_notes"] == [{"native_job_id": other, "request_ids": [foreign]}]
    assert report["notes_complete"] is True


@pytest.mark.parametrize("case", ["duplicate", "foreign_job", "protected_visit", "key", "native_registration_sha256",
                                  "role", "model", "packet", "pre_refused", "unregistered", "drop_request_id",
                                  "drop_native_job_id", "drop_protected_visit", "drop_native_registration_sha256",
                                  "ordinary", "valid_without_receipt", "revise_with_receipt", "attempt_name",
                                  "file_under_tasks", "group_writable", "symlink", "registered_pre_refused",
                                  "extra_link"])
def test_job_notes_invalid(job_fixture, case):
    f = job_fixture
    a, _, _ = _request(f, 1)
    b, _, _ = _request(f, 9)
    _note(f, b, task="baseline-task")
    baseline = {row["request_id"]: row["note_outcome"] for row in _notes(f)["notes"]}
    assert baseline == {a: "ABSENT", b: "NOTED"}
    if case.startswith("drop_"):
        _note(f, a, drop=(case[5:],))
    elif case == "duplicate":
        _note(f, a)
        _note(f, a, task="copy-task")
    elif case == "foreign_job":
        _note(f, a, native_job_id="afo-product-" + "2" * 24)
    elif case in ("protected_visit", "key", "native_registration_sha256", "packet"):
        _note(f, a, **{case: 2 if case == "protected_visit" else "d" * 64})
    elif case in ("role", "model"):
        _note(f, a, **{case: "other"})
    elif case == "pre_refused":
        e, _, _ = _request(f, 2, kind="pre")
        _note(f, a)
        assert _notes(f)["notes"][1]["note_outcome"] is None
        _note(f, a, task="pre-task", request_id=e)
    elif case == "registered_pre_refused":
        e = _registered(f, 2, pre=True)
        _note(f, a)
        assert _notes(f)["notes"][1]["note_outcome"] is None
        _note(f, e, task="pre-task")
    elif case == "extra_link":
        os.link(_note(f, a), f.root / "extra-link")
    elif case == "unregistered":
        _note(f, a)
        _note(f, a, task="ghost-task", request_id="structured-request-" + "9" * 32)
    elif case == "ordinary":
        _note(f, a, drop=EXPERIMENTAL_FIELDS)
    elif case == "valid_without_receipt":
        _note(f, a, drop=("receipt_sha256",))
    elif case == "revise_with_receipt":
        _note(f, a, result="REVISE")
    elif case == "attempt_name":
        _note(f, a, name_attempt=2)
    elif case == "file_under_tasks":
        _note(f, a)
        stray = _tasks_dir(f, "fixture-task").parent / "stray.json"
        stray.write_text("{}")
        stray.chmod(0o600)
    elif case == "group_writable":
        _note(f, a).parent.chmod(0o770)
    elif case == "symlink":
        path = _note(f, a)
        copy = f.root / "copy.bin"
        copy.write_bytes(path.read_bytes())
        copy.chmod(0o600)
        path.unlink()
        path.symlink_to(copy)
    _refused(accounting.INVALID, lambda: _notes(f))


EXPERIMENTAL_FIELDS = ("request_id", "native_job_id", "protected_visit", "native_registration_sha256")


def test_job_notes_bounds(job_fixture, monkeypatch):
    f = job_fixture
    a, _, _ = _request(f, 1)
    path = _note(f, a)
    report = _notes(f)
    assert _notes(f, max_entries=report["entries"], max_bytes=report["note_bytes"])["notes_complete"] is True
    assert report["note_bytes"] == path.stat().st_size
    _refused(accounting.BOUND, lambda: _notes(f, max_entries=report["entries"] - 1))
    _refused(accounting.BOUND, lambda: _notes(f, max_bytes=path.stat().st_size - 1))
    projection = _observe(f)
    start = accounting.time.monotonic()
    ticks = iter([start] + [start + 121] * 1000)
    monkeypatch.setattr(accounting.time, "monotonic", lambda: next(ticks))
    _refused(accounting.BOUND, lambda: _notes(f, projection))


@pytest.mark.parametrize("case", ["publish", "publish_link", "appears", "open_projection"])
def test_job_notes_incomplete(job_fixture, monkeypatch, case):
    f = job_fixture
    a, _, _ = _request(f, 1)
    path = _note(f, a)
    projection = _observe(f)
    if case == "publish":
        (path.parent / ".publish-X").write_text("{}")
    elif case == "publish_link":
        os.link(path, path.parent / ".publish-X")
    elif case == "appears":
        original = fault_observer.read_bytes

        def read(p, limit):
            raw = original(p, limit)
            extra = path.parent / ("0" * 64 + ".json")
            if not extra.exists():
                extra.write_text("{}")
                extra.chmod(0o600)
            return raw

        monkeypatch.setattr(fault_observer, "read_bytes", read)
    else:
        projection = {**projection, "closure": "UNPROVEN"}
    _refused(accounting.INCOMPLETE, lambda: _notes(f, projection))


def test_job_notes_inputs(job_fixture):
    f = job_fixture
    projection = _observe(f)
    _refused(accounting.INVALID, lambda: accounting.observe_job_notes(f.root, "WO-OTHER", projection))
    _refused(accounting.INVALID, lambda: _notes(f, {**projection, "schema": "other"}))
    _refused(accounting.INVALID, lambda: _notes(f, projection, max_entries=True))
    _refused(accounting.INVALID, lambda: accounting.observe_job_notes(Path("relative"), f.arm["work_order"],
                                                                       projection))


def test_order_admitted_under_line_policy_joins_by_line_grant(job_fixture):
    # C2a.5a: the Line controller admits with the Line policy SHA and the Line grant id, not the AFO policy SHA.
    f = job_fixture
    with f.store.tx() as c:
        c.execute("UPDATE afo_work_orders SET policy_sha256=? WHERE order_id=?", ("c" * 64, f.job["order_id"]))
    assert _observe(f)["job_id"] == f.job["job_id"]
    with f.store.tx() as c:
        c.execute("UPDATE afo_work_orders SET authorization_id=? WHERE order_id=?", ("AUTH-OTHER", f.job["order_id"]))
    with pytest.raises(Refused) as exc:
        _observe(f)
    assert exc.value.code == accounting.INVALID
