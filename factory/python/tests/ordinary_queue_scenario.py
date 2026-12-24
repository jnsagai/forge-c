"""One deterministic ordinary-queue lifecycle, split into three process lifetimes.

test_afo_queue_store_separation.py runs each part with either main's forge_factory or this tree's, on one database,
and compares the return values, refusal codes and every stored row. Usage: scenario.py <database> <repo> <part 1|2|3>.
Clock, nonce and factory revision are fixed, so any difference comes from the code."""
import hashlib
import json
import secrets
import sqlite3
import sys
import time
from pathlib import Path
from types import SimpleNamespace

from forge_factory import common

EPOCH = 1_798_000_000.0
common.utc_now = lambda: "2026-12-23T04:26:40.000000Z"
time.time = lambda: EPOCH
secrets.token_hex = lambda size=16: "ab" * size

from forge_factory import workorder  # noqa: E402
from forge_factory.afo import dispatch, local_agent, policy, product_job, request_admission, runtime  # noqa: E402
from forge_factory.afo.durable import Refused  # noqa: E402
from forge_factory.afo.execution_lifecycle import Executions  # noqa: E402
from forge_factory.afo.mission_ledger import MissionLedger  # noqa: E402
from forge_factory.afo.queue import QueueError, ReadSnapshot, Store, order_id_for  # noqa: E402
from forge_factory.lrtx import role_capability  # noqa: E402

DATABASE, REPO, PART = Path(sys.argv[1]), Path(sys.argv[2]), int(sys.argv[3])
SEEN = []
EFFECTIVE = SimpleNamespace(mode="PILOT", sha256="p" * 64, get=lambda key, default=None: {
    "budgets.max_model_tokens_per_order": 32000, "budgets.max_order_wall_seconds": 3600}.get(key, default))
policy.load = lambda *args, **kwargs: EFFECTIVE
workorder.factory_revision = lambda **kwargs: {"commit": "a" * 40, "dirty": False}
local_agent.authorized = lambda *args: True
role_capability.admit_job = lambda *args, **kwargs: {"qualified": True}
dispatch.REPO_ROOT = runtime.REPO_ROOT = REPO
ALLOW = lambda request: SimpleNamespace(allow=True, code="ALLOWED")  # noqa: E731


def see(name, action):
    """Record the result, or the refusal code, of one public call."""
    try:
        SEEN.append([name, action()])
    except (Refused, QueueError) as exc:
        SEEN.append([name, "REFUSED:" + exc.code])


def envelope(name, priority="NORMAL", text="first"):
    path = REPO / "afo-manifests" / f"{name}.json"
    path.write_text(json.dumps({"example": "examples/none", "note": text, "model": "fixture-model"}))
    return {"schema_version": "1.0", "request_id": name, "tenant_scope": "local",
            "manifest_sha256": hashlib.sha256(path.read_bytes()).hexdigest(), "input_manifest_ref": f"afo-manifests/{name}.json",
            "approved_by": "fixture", "authorization_ref": "AUTH-1", "driver_class": "FIXTURE", "target": "fixture",
            "safety_scope": "fixture", "model_profile": "fixture-model", "submitted_utc": "2026-12-23T00:00:00Z",
            "priority": priority}


A, B, C = (order_id_for("local", name) for name in ("WO-A", "WO-B", "WO-C"))
BODY = {"model": "fixture-model", "messages": [{"role": "user", "content": "fixture"}], "max_tokens": 64}


def binding(request, job_id, nonce="ab" * 16):
    return {"job_id": job_id, "nonce": nonce, "request_id": request, "role": "fixture"}


def intake(store):
    for name, priority in (("WO-A", "NORMAL"), ("WO-B", "HIGH"), ("WO-C", "LOW")):
        see("submit", lambda name=name, priority=priority: store.submit(envelope(name, priority), repo=REPO, max_queued=3))
    see("replay", lambda: store.submit(envelope("WO-A"), repo=REPO, max_queued=3))
    see("conflict", lambda: store.submit(envelope("WO-A", text="second"), repo=REPO, max_queued=3))
    see("backlog", lambda: store.submit(envelope("WO-D"), repo=REPO, max_queued=3))
    see("next", lambda: store.next_candidate(3600, now=EPOCH + 10))
    see("defer", lambda: store.defer(C, "fixture", now=EPOCH))
    see("control", lambda: store.set_controls({"paused": "0"}, "fixture", "fixture", context={"source": "fixture"}))
    see("denied", lambda: store.transition(A, "READY_FOR_OFFLINE_REVIEW", "skip"))
    ledger = MissionLedger(store)
    limits = dict(max_attempts=3, max_jobs=4, max_requests=8, max_tokens=96000, max_tools=32, max_corrections=1,
                  deadline=EPOCH + 600)
    see("register", lambda: ledger.register("mission", "lineage", limits, "fixture", authorize=lambda *_: True))
    see("rebind", lambda: ledger.register("mission", "lineage", {**limits, "max_jobs": 5}, "fixture", authorize=lambda *_: True))
    for order in (A, B):
        see("link", lambda order=order: ledger.link("mission", order))
    see("no mission", lambda: ledger.for_order(C))


def launched(*args, **kwargs):
    workspace = common.state_dir() / "workorders" / args[1] / "workspace"
    (workspace / ".forge-run").mkdir(parents=True)
    product_job.install(workspace, kwargs["durable_binding"])
    kwargs["before_native_launch"]()
    return {"fabro_run_id": "RUN1"}


def work(store):
    see("lease", lambda: store.acquire_lease("scheduler", "one", 60, now=EPOCH))
    see("busy lease", lambda: store.acquire_lease("scheduler", "two", 60, now=EPOCH + 1))
    admit = dict(scope="scheduler", policy_sha256="p" * 64, authorization_id="AUTH-1", max_concurrent=1)
    see("stale epoch", lambda: store.admit(B, epoch=9, **admit))
    see("admit", lambda: store.admit(B, epoch=1, **admit))
    see("capacity", lambda: store.admit(A, epoch=1, **admit))
    workorder.run = launched
    see("dispatch", lambda: dispatch.dispatch_pending(store, runtime.launcher, decide=ALLOW))
    see("dispatch again", lambda: dispatch.dispatch_pending(store, runtime.launcher, decide=ALLOW))
    job_id = "afo-product-" + hashlib.sha256(json.dumps(B + "-a1").encode()).hexdigest()[:24]
    see("native identity", lambda: product_job.from_native(store, "RUN1"))
    reserve = lambda request, **over: request_admission.reserve(  # noqa: E731
        store, {**binding(request, job_id), **over}, BODY, eff=EFFECTIVE)
    see("wrong nonce", lambda: reserve("r0", nonce="0" * 32))
    see("bad binding", lambda: request_admission.reserve(store, {"job_id": job_id}, BODY, eff=EFFECTIVE))
    see("unknown job", lambda: reserve("r0", job_id="afo-product-" + "0" * 24))
    see("reserve", lambda: reserve("r1"))
    see("replayed request", lambda: reserve("r1"))
    see("second request", lambda: reserve("r2"))
    record = {"request_id": "r1", "job_id": job_id, "body_sha256": SEEN[-3][1]["body_sha256"]}
    see("start", lambda: request_admission.start(store, record, BODY))
    see("start again", lambda: request_admission.start(store, record, BODY))
    see("start unknown", lambda: request_admission.start(store, {**record, "request_id": "r9"}, BODY))
    see("early release", lambda: MissionLedger(store).release_inference(job_id, proof={"evidence_ref": "none"}))
    see("usage", lambda: request_admission.reconcile(store, "r1", {"prompt_tokens": 5, "completion_tokens": 7}, completed=True))
    see("reserve next", lambda: reserve("r3"))


def settle(store):
    job_id = store_job(store)
    running = [{"id": "RUN1", "labels": {}, "lifecycle": {"status": {"kind": "running"}}}]
    see("still running", lambda: dispatch.reconcile_running(store, lambda: running))
    client = SimpleNamespace(get_run=lambda run: {"lifecycle": {"status": {"kind": "SUCCEEDED"}}}, usage=lambda run: {})
    see("reconcile", lambda: product_job.reconcile(store, EFFECTIVE, client))
    see("terminal", lambda: Executions(store).observed_terminal(job_id))
    ended = [{"id": "RUN1", "labels": {}, "lifecycle": {"status": {"kind": "succeeded"}}}]
    see("validating", lambda: dispatch.reconcile_running(store, lambda: ended))
    see("no package", lambda: dispatch.validate(store, runtime.workspace_of, now=EPOCH + 7 * 3600))

    def local_failure(*args, **kwargs):
        raise ValueError("preflight")

    workorder.run = local_failure
    see("admit next", lambda: store.admit(A, epoch=1, scope="scheduler", policy_sha256="p" * 64, authorization_id="AUTH-1",
                                          max_concurrent=1))
    see("local refusal", lambda: dispatch.dispatch_pending(store, runtime.launcher, decide=ALLOW))
    see("inflight", lambda: dispatch.reconcile_inflight(store, lambda: []))
    see("deadlines", lambda: dispatch.enforce_deadlines(store, EFFECTIVE, client=client, now=EPOCH + 1))
    see("ledger", lambda: MissionLedger(store).snapshot("mission"))
    with ReadSnapshot(DATABASE) as snapshot:
        see("snapshot", lambda: [snapshot.orders(), snapshot.schema_version()])


def store_job(store):
    with store.tx() as c:
        return c.execute("SELECT job_id FROM afo_product_jobs ORDER BY rowid").fetchone()[0]


store = Store(DATABASE) if PART == 1 else Store(DATABASE, must_exist=True)
{1: intake, 2: work, 3: settle}[PART](Store(DATABASE) if PART == 2 else store)
connection = sqlite3.connect(DATABASE)
tables = [row[0] for row in connection.execute("SELECT name FROM sqlite_schema WHERE type='table' ORDER BY name")]
print(json.dumps({
    "module": str(Path(workorder.__file__).parents[1]), "seen": SEEN,
    "schema": connection.execute("SELECT type,name,tbl_name,sql FROM sqlite_schema ORDER BY type,name").fetchall(),
    "rows": {name: connection.execute(f"SELECT * FROM {name} ORDER BY rowid").fetchall() for name in tables},  # noqa: S608
}))
