"""CPU backend custody and durable request fixtures; no model or production order."""

import asyncio
import json
import os
import shutil
import signal
import subprocess
import time
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from forge_factory import llm_gateway as G
from forge_factory.afo import line_recovery_control as C, policy, provider_recovery
from forge_factory.afo.durable import Refused, canonical, digest, immutable_json
from forge_factory.afo.execution_lifecycle import Executions
from forge_factory.afo.operations import Intent
from forge_factory.common import sha256_file
from forge_factory.lrtx import compute_workers as W, profile, provider_process, role_capability
from forge_factory.lrtx.admission import Admission
from forge_factory.lrtx.compute_profile import REFERENCE_GGUF, REFERENCE_MODELS, LocalComputeRuntime
from forge_factory.lrtx.request_measurement import METHOD
from test_afo_m4_recovery import order  # noqa: F401
from test_da014_integration import ready
from test_da014_protocol import protocol  # noqa: F401
from test_line_recovery_control import control  # noqa: F401


def runtime(tmp_path):
    return LocalComputeRuntime.model_validate({
        "builds": {"cpu": {"server": str(tmp_path / "llama-server"), "revision": "fixture", "sha256": "a" * 64}},
        "weights": {role: {"path": str(tmp_path / (role + ".gguf")), "sha256": pin}
                    for role, pin in REFERENCE_GGUF.items()},
    })


def test_signed_cpu_control_requires_exact_private_runtime_reference(control, tmp_path):
    c = control
    c.cfg["profile"] = "cpu"
    with pytest.raises(Refused, match="LINE_CPU_RUNTIME_REFERENCE_REQUIRED"):
        C.configuration(c.publish(c.cfg), c.eff)
    runtime_file = tmp_path / "compute-runtime.json"
    immutable_json(runtime_file, runtime(tmp_path).model_dump(mode="json"))
    c.cfg["cpu_runtime_ref"] = {"path": str(runtime_file), "sha256": sha256_file(runtime_file)}
    ref = c.publish(c.cfg)
    assert C.configuration(ref, c.eff) == c.cfg
    c.eff.mode = "OWNER_SUPERVISED_DEVELOPMENT"
    with pytest.raises(Refused, match="LINE_CPU_FINITE_AUTHORIZATION_REQUIRED"):
        C.configuration(ref, c.eff)
    c.eff.mode = "PILOT"
    runtime_file.chmod(0o600)
    runtime_file.write_text("{}")
    with pytest.raises(Refused, match="LINE_CPU_RUNTIME_REFERENCE_INVALID"):
        C.configuration(ref, c.eff)
    c.cfg["profile"] = "fixture-local"
    with pytest.raises(Refused, match="LINE_CPU_RUNTIME_REFERENCE_SCOPE_INVALID"):
        C.configuration(c.publish(c.cfg), c.eff)


def test_cpu_outer_owner_mapping_is_distinct_from_gpu_mapping():
    assert provider_process._outer_uid_map("cpu", 1000) == [[1000, 1000, 1]]
    assert provider_process._outer_uid_map("fixture", 1000) == [[0, 1000, 1]]
    with pytest.raises(Refused, match="PROVIDER_CPU_OWNER_MUST_BE_UNPRIVILEGED"):
        provider_process._outer_uid_map("cpu", 0)


@pytest.mark.parametrize("change", ["receipt", "peer_exit", "source_indirection"])
def test_cpu_worker_custody_refuses_changed_receipt_peer_or_input(tmp_path, monkeypatch, change):
    workers = W.ComputeWorkers(profile.load("cpu"), runtime(tmp_path), tmp_path, runtime_sha256="b" * 64)
    instance = {"fixture": "provider"}
    workers.instance = instance
    monkeypatch.setattr(workers, "_require_instance", lambda: instance)
    monkeypatch.setattr(W, "_identity", lambda _: {"fixture": "gateway"})
    monkeypatch.setattr(W, "_observe_worker", lambda pid, *a: {"parent_pid": pid, "worker": "fixture"})
    source = tmp_path / "fixture-file"
    source.write_bytes(b"fixture")
    source_link = tmp_path / "fixture-link"
    source_link.symlink_to(source)
    pin = workers._pinned(source_link, sha256_file(source))
    for i, role in enumerate(REFERENCE_MODELS, 1234):
        workers.processes[role] = SimpleNamespace(pid=i, returncode=None)
        workers.commands[role] = ["fixture"]
        record = {"gateway": {"fixture": "gateway"}, "worker": {"parent_pid": i, "worker": "fixture"},
                  "instance_sha256": digest(instance), "runtime_sha256": workers.runtime_sha256,
                  "binary": pin, "model": pin, "auxiliary": []}
        path = workers._receipt_path(record)
        immutable_json(path, record)
        workers.records[role] = record
        workers.receipt_revisions[role] = W._revision(path)
    alias = REFERENCE_MODELS["author"]
    assert workers.verify_current(alias) == workers.records["author"]
    if change == "receipt":
        record = workers.records["author"]
        path = workers._receipt_path(record)
        replacement = path.with_suffix(".substitute")
        immutable_json(replacement, record)
        replacement.replace(path)
        code = "COMPUTE_WORKER_RECEIPT_CHANGED"
    elif change == "peer_exit":
        workers.processes["inspector"].returncode = 1
        code = "COMPUTE_WORKER_NOT_WARM"
    else:
        substitute = tmp_path / "fixture-substitute"
        substitute.write_bytes(b"fixture")
        source_link.unlink()
        source_link.symlink_to(substitute)
        code = "COMPUTE_RUNTIME_FILE_PIN_CHANGED"
    with pytest.raises(Refused, match=code):
        workers.verify_current(alias)
    assert workers.retirement_required
    with pytest.raises(Refused, match="COMPUTE_LIFETIME_RETIRED_OR_UNQUALIFIED"):
        workers.verify_current(alias)


def test_cpu_worker_cannot_be_replaced_within_lifetime(tmp_path, monkeypatch):
    workers = W.ComputeWorkers(profile.load("cpu"), runtime(tmp_path), tmp_path, runtime_sha256="b" * 64)
    workers.started_roles.add("author")
    monkeypatch.setattr(workers, "_command", lambda _: pytest.fail("replacement reached startup"))
    with pytest.raises(Refused, match="COMPUTE_WORKER_REPLACEMENT_REFUSED"):
        asyncio.run(workers._start_worker(REFERENCE_MODELS["author"]))


def test_nested_worker_custody_observes_real_kernel_child(tmp_path):
    binary = Path(shutil.which("sleep")).resolve()
    argv = [str(binary), "20"]
    instance = {"init": {"pid_namespace": os.readlink("/proc/self/ns/pid")},
                "outer_holder": {"net_namespace": os.readlink("/proc/self/ns/net")}}
    with (tmp_path / "namespace.log").open("wb") as log:
        proc = subprocess.Popen(["unshare", "--user", "--map-current-user", "--pid", "--fork", "--mount-proc", *argv],
                                stdout=log, stderr=log, start_new_session=True)
        try:
            end = time.monotonic() + 3
            while True:
                if proc.poll() is not None:
                    log.flush()
                    text = (tmp_path / "namespace.log").read_text()
                    if "Operation not permitted" in text or "Permission denied" in text:
                        pytest.skip("kernel refused private nested process namespace")
                    pytest.fail(text)
                try:
                    proof = W._observe_worker(proc.pid, argv, W._revision(binary), instance)
                    break
                except Refused:
                    if time.monotonic() >= end:
                        raise
                    time.sleep(0.02)
            assert proof["parent_pid"] == proc.pid and proof["pid"] != proc.pid
            assert proof["identity"]["pid_namespace"] != instance["init"]["pid_namespace"]
            assert W._observe_worker(proc.pid, argv, W._revision(binary), instance) == proof
        finally:
            if proc.poll() is None:
                os.killpg(proc.pid, signal.SIGKILL)
            proc.wait(timeout=5)


@pytest.fixture
def cpu_protocol(request, monkeypatch, tmp_path):
    from forge_factory.afo import host
    from forge_factory.afo.queue import Store

    data = tmp_path / "private-volume"
    data.mkdir()
    host.init(data)
    monkeypatch.setenv("FORGE_DATA_ROOT", str(data))
    monkeypatch.setenv("FORGE_STATE_DIR", str(tmp_path / "state"))
    monkeypatch.setenv("FORGE_AFO_QUEUE_SCOPE", "line-local")
    monkeypatch.setenv("FORGE_DURABLE_AUTONOMY", "1")
    monkeypatch.setenv("FORGE_OPERATIONS_PROFILE", "cpu")
    monkeypatch.setenv("FORGE_LRTX_PROFILE", "cpu")
    Store(tmp_path / "state/supervisor/line-queue.sqlite3")
    return request.getfixturevalue("protocol")


@pytest.mark.parametrize("outcome", ["complete", "unknown", "missing_usage", "wrong_model", "oversized", "changed_worker", "absent_provider", "foreign_profile", "unsigned_job", "foreign_runtime",
                                     "native_observation", "native_missing_peer", "native_changed_lifetime"])
def test_managed_cpu_gateway_uses_existing_durable_request_ledger(cpu_protocol, monkeypatch, tmp_path, outcome):
    from forge_factory.afo import local_agent as L

    p = cpu_protocol
    job = ready(p, monkeypatch)
    selected = profile.load("cpu")
    runtime_value = runtime(tmp_path)
    runtime_path = tmp_path / "run/compute-runtime.json"
    immutable_json(runtime_path, runtime_value.model_dump(mode="json"))
    runtime_ref = {"path": str(runtime_path), "sha256": sha256_file(runtime_path)}
    job.update(model=REFERENCE_MODELS["author"], profile="local-fixture" if outcome == "foreign_profile" else "cpu",
               profile_sha256=selected["_sha256"])
    if outcome != "unsigned_job":
        authority_runtime = runtime_ref
        if outcome == "foreign_runtime":
            other = tmp_path / "other-runtime.json"
            changed_runtime = runtime_value.model_dump(mode="json")
            changed_runtime["builds"]["cpu"]["revision"] = "different-signed-build"
            immutable_json(other, changed_runtime)
            authority_runtime = {"path": str(other), "sha256": sha256_file(other)}
        from test_da014_protocol import limits

        control_value = {"schema": C.SCHEMA, "source_revision": "a" * 40, "policy_sha256": p.eff.sha256,
                         "authorization_ref": "fixture-control", "profile": "cpu", "profile_sha256": selected["_sha256"],
                         "operations_intent": str(tmp_path / "operator/intent.json"),
                         "mission": {"mission_id": "mission-test", "lineage": "fixture-lineage", "limits": limits()},
                         "role_capabilities": {}, "product_role_trial": None, "cpu_runtime_ref": authority_runtime}
        control_path = tmp_path / "fixture-control.json"
        immutable_json(control_path, control_value)
        job["line_role_authority_ref"] = {"path": str(control_path), "sha256": sha256_file(control_path)}
    # The independent signed role decision is the explicit fixture seam. The real
    # request ledger, profile scope, reserve/start and reconciliation stay active.
    monkeypatch.setattr(L, "authorized_job", lambda *a, **kw: True)
    L.save(p.store, job)
    execution = Executions(p.store)
    execution.reserve(job["job_id"], job["mission_id"], job["nonce"])
    execution.dispatch_intent(job["job_id"])
    execution.adopt(job["job_id"], ["native-cpu-fixture"])
    monkeypatch.setattr(policy, "load", lambda *a, **kw: p.eff)
    monkeypatch.setattr(role_capability, "admit_job", lambda *a, **kw: {"synthetic_fixture": True})
    intent_dir = tmp_path / "operator"
    intent_dir.mkdir(mode=0o700)
    monkeypatch.setenv("FORGE_OPERATIONS_INTENT", str(intent_dir / "intent.json"))
    Intent().set("RUNNING", actor="fixture", reason="Synthetic CPU request admission", initialize=True)
    instance = None if outcome == "absent_provider" else {
        "fixture": "private-provider", "profile": "cpu", "profile_sha256": selected["_sha256"],
        "cpu_runtime_ref": runtime_ref,
    }
    monkeypatch.setattr(provider_recovery, "current_instance", lambda: instance)
    workers = W.ComputeWorkers(selected, runtime_value, tmp_path, runtime_sha256=runtime_ref["sha256"])
    monkeypatch.setenv("FORGE_GATEWAY_ROUTES", json.dumps(workers.routes))
    monkeypatch.setenv("FORGE_GATEWAY_REQUEST_MEASUREMENT", json.dumps({model: METHOD for model in workers.routes}))
    changed = False
    generated = []
    calls = []
    observed = []
    native_outcomes = ("native_observation", "native_missing_peer", "native_changed_lifetime")
    if outcome in native_outcomes:
        from forge_factory.afo import native_experiment_adapter
        from forge_factory.afo.durable import Refused

        def observe_request(store, binding, body, raw):
            original = json.loads(raw)
            assert original["forge_execution"] == binding and original["thinking_budget_tokens"] == 256
            assert "forge_execution" not in body and body["thinking_budget_tokens"] == 16 and not calls
            assert raw.startswith(b'{ ')
            observed.append("receiver")
            if outcome == "native_missing_peer":
                raise Refused("NATIVE_EXPERIMENT_VISIT_INCOMPLETE")
            return {"fixture": True}

        def recheck_request(store, binding, body, scope):
            assert scope == {"fixture": True} and {"/apply-template", "/tokenize"} <= set(calls)
            assert set(calls) <= {"/apply-template", "/tokenize"}
            observed.append("before_start")
            if outcome == "native_changed_lifetime":
                raise Refused("NATIVE_EXPERIMENT_INSTANCE_CHANGED")

        monkeypatch.setattr(native_experiment_adapter, "receive", observe_request)
        monkeypatch.setattr(native_experiment_adapter, "recheck_receiver", recheck_request)

    def verify(model):
        if outcome in native_outcomes:
            assert observed == ["receiver"] or observed == ["receiver", "before_start"]
        if workers.retirement_required or changed:
            workers.finished(False)
            raise W.WorkerUnavailable("COMPUTE_WORKER_CUSTODY_UNVERIFIED")
        return {"fixture": model}

    async def require(model):
        return verify(model)

    monkeypatch.setattr(workers, "require_current", require)
    monkeypatch.setattr(workers, "verify_current", verify)

    async def provider(req):
        nonlocal changed
        path = req.url.path
        calls.append(path)
        if path == "/apply-template":
            return httpx.Response(200, json={"prompt": "fixture"})
        if path == "/tokenize":
            if outcome == "changed_worker":
                changed = True
            return httpx.Response(200, json={"tokens": [1] * (17000 if outcome == "oversized" else 2)})
        assert path == "/v1/chat/completions"
        generated.append(json.loads(req.content))
        if outcome == "unknown":
            raise httpx.ReadTimeout("synthetic unknown effect", request=req)
        result = {"choices": [{"message": {"content": "fixture"}, "finish_reason": "stop"}]}
        if outcome != "missing_usage":
            result["usage"] = {"prompt_tokens": 9, "completion_tokens": 1}
        return httpx.Response(200, json=result)

    async def scenario():
        app = G.create_app("http://127.0.0.1:1/v1", tmp_path / "meter.jsonl", transport=httpx.MockTransport(provider),
                           admission=Admission(1, 1), managed_compute=workers)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://private-gateway") as client:
            model = REFERENCE_MODELS["inspector"] if outcome == "wrong_model" else job["model"]
            body = {"model": model, "messages": [{"role": "user", "content": "fixture"}],
                    "max_tokens": 32, "thinking_budget_tokens": 256}
            assert (await client.post("/v1/chat/completions", json=body)).status_code == 429
            assert not calls
            body["forge_execution"] = {"job_id": job["job_id"], "nonce": job["nonce"], "request_id": "cpu-one"}
            if outcome in native_outcomes:
                raw = b'{ ' + json.dumps(body).encode()[1:]
                response = await client.post("/v1/chat/completions", content=raw, headers={"Content-Type": "application/json"})
            else:
                response = await client.post("/v1/chat/completions", json=body)
            expected = 200 if outcome in ("complete", "missing_usage", "native_observation") else 502 if outcome == "unknown" else 400 if outcome == "oversized" else 429
            assert response.status_code == expected, response.text
            if outcome in ("foreign_profile", "unsigned_job", "absent_provider", "foreign_runtime"):
                assert not calls
            if outcome == "unknown":
                body["forge_execution"]["request_id"] = "cpu-two"
                assert (await client.post("/v1/chat/completions", json=body)).status_code == 429

    asyncio.run(scenario())
    assert execution.get(job["job_id"])["resource_lease"] == "HELD"
    with p.store.tx() as c:
        receipts = [json.loads(row[0]) for row in c.execute("SELECT record FROM afo_request_ledger")]
    if outcome in ("complete", "missing_usage", "unknown", "native_observation"):
        assert len(generated) == len(receipts) == 1
        assert generated[0]["thinking_budget_tokens"] == 16
        assert receipts[0]["body_sha256"] == digest(generated[0])
        assert receipts[0]["provider_instance"] == instance
        metadata = execution._evidence(job["job_id"], "REQUEST_METADATA:cpu-one")
        assert metadata["measurement"]["cpu_worker_receipt_sha256"] == digest({"fixture": job["model"]})
        assert receipts[0]["state"] == ("UNKNOWN" if outcome == "unknown" else "QUIESCENT")
        if outcome == "missing_usage":
            assert receipts[0]["reported_tokens"] is None
    elif outcome == "native_changed_lifetime":
        assert not generated and len(receipts) == 1 and receipts[0]["state"] == "QUIESCENT"
        assert observed == ["receiver", "before_start"]
    else:
        assert not generated and not receipts
    if outcome == "native_missing_peer":
        assert observed == ["receiver"] and not calls
    elif outcome == "native_observation":
        assert observed == ["receiver", "before_start"]


def test_cpu_stack_refuses_unbound_actions_and_production_root(tmp_path, monkeypatch):
    from forge_factory.afo import line_launcher, line_stack_lifecycle
    from forge_factory.lrtx import stack

    root = tmp_path / "private"
    selected = {"profile": {"id": "cpu"}, "root": root}
    monkeypatch.setattr(line_stack_lifecycle, "selected", lambda: False)
    monkeypatch.setattr(stack, "managed_serving", lambda: False)
    for action in (stack.start, stack.stop, lambda s: stack.serve(s, REFERENCE_MODELS["author"])):
        with pytest.raises(Refused, match="CPU_STACK_SIGNED_PRIVATE_RUNTIME_REQUIRED"):
            action(selected)
    assert not root.exists()
    monkeypatch.setattr(line_stack_lifecycle, "selected", lambda: True)
    monkeypatch.setattr(stack, "managed_serving", lambda: True)
    monkeypatch.setattr(line_launcher, "OMNIVERSE2", tmp_path / "production")
    with pytest.raises(Refused, match="CPU_STACK_PRODUCTION_ROOT_OVERLAP"):
        stack.start({**selected, "root": tmp_path / "production/candidate"})
    assert not (tmp_path / "production").exists()


def test_cpu_current_owner_provider_namespace_and_gateway_entry(tmp_path):
    """Use a real private serving instance with harmless sleep, not either model."""
    import sys
    from forge_factory.lrtx import stack

    holder_file = tmp_path / "holder.pid"
    holder_log = tmp_path / "holder.log"
    with holder_log.open("wb") as log:
        outer = subprocess.Popen(
            ["unshare", "--user", "--map-current-user", "--keep-caps", "--net", "--fork", "sh", "-c",
             'ip link set lo up && echo $$ > "$1" && exec sleep 60', "holder", str(holder_file)],
            stdout=log, stderr=log, start_new_session=True,
        )
        parent = None
        instance = None
        try:
            end = time.monotonic() + 5
            while not holder_file.is_file():
                if outer.poll() is not None:
                    log.flush()
                    output = holder_log.read_text()
                    if "Operation not permitted" in output or "Permission denied" in output:
                        pytest.skip("kernel refused private mapped-current-owner network")
                    pytest.fail(output)
                assert time.monotonic() < end
                time.sleep(0.02)
            holder = int(holder_file.read_text())
            with (tmp_path / "provider.log").open("wb") as provider_log:
                parent = subprocess.Popen(
                    ["nsenter", "-t", str(holder), "-U", "-n", "--preserve-credentials", "unshare", "--user", "--map-current-user", "--keep-caps", "--mount",
                     "--pid", "--fork", "--mount-proc", "--kill-child=SIGKILL", "sleep", "60"],
                    stdout=provider_log, stderr=provider_log, start_new_session=True,
                )
                selected = profile.load("cpu")
                runtime_path = tmp_path / "run/compute-runtime.json"
                immutable_json(runtime_path, runtime(tmp_path).model_dump(mode="json"))
                runtime_ref = {"path": str(runtime_path), "sha256": sha256_file(runtime_path)}
                end = time.monotonic() + 5
                while instance is None:
                    if parent.poll() is not None:
                        provider_log.flush()
                        pytest.fail((tmp_path / "provider.log").read_text())
                    try:
                        instance = provider_process.capture(tmp_path, profile="cpu", profile_sha256=selected["_sha256"],
                                                            parent_pid=parent.pid, outer_pid=holder, cpu_runtime_ref=runtime_ref)
                    except Refused:
                        if time.monotonic() >= end:
                            raise
                        time.sleep(0.02)
                assert instance["outer_holder"]["owner_view"]["uid_map"] == [[os.getuid(), os.getuid(), 1]]
                with pytest.raises(Refused, match="PROVIDER_CPU_RUNTIME_BINDING_INVALID"):
                    provider_process.validate({**instance, "cpu_runtime_ref": {**runtime_ref, "path": str(tmp_path / "other.json")}})
                provider_process.require_live_instance(instance)
                immutable_json(tmp_path / "run/provider-instances" / (digest(instance) + ".json"), instance)
                immutable_json(tmp_path / "run/services.json", {"serving_instance": instance})
                env = dict(os.environ, FORGE_DURABLE_AUTONOMY="1", FORGE_OPERATIONS_PROFILE="cpu",
                           FORGE_OPERATIONS_INTENT=str(tmp_path / "intent.json"), FORGE_LRTX_ROOT=str(tmp_path))
                env[selected["deployment"]["root_env"]] = str(tmp_path)
                code = """
import os, shutil, signal, subprocess, sys, time
from pathlib import Path
from forge_factory.afo.durable import Refused
from forge_factory.lrtx import profile, compute_workers as W
from forge_factory.lrtx.compute_profile import LocalComputeRuntime
root=Path(sys.argv[1])
runtime=LocalComputeRuntime.model_validate_json(Path(sys.argv[2]).read_bytes())
workers=W.ComputeWorkers(profile.load('cpu'), runtime, root, runtime_sha256=sys.argv[3])
instance=workers._require_instance()
assert instance['profile']=='cpu'
binary=Path(shutil.which('sleep')).resolve()
argv=[str(binary),'15']
proc=subprocess.Popen([shutil.which('bwrap'),'--die-with-parent','--unshare-pid','--ro-bind','/','/',
                       '--dev','/dev','--proc','/proc','--bind',str(root),str(root),'--',*argv],
                      start_new_session=True)
try:
    end=time.monotonic()+3
    while True:
        assert proc.poll() is None
        try:
            evidence=W._observe_worker(proc.pid,argv,W._revision(binary),instance)
            break
        except Refused:
            assert time.monotonic()<end
            time.sleep(.02)
    assert evidence['parent_pid']==proc.pid and evidence['pid']!=proc.pid
    assert W._observe_worker(proc.pid,argv,W._revision(binary),instance)==evidence
finally:
    if proc.poll() is None:
        os.killpg(proc.pid,signal.SIGKILL)
    proc.wait(timeout=5)
"""
                entry = stack._in_ns(holder, [sys.executable, "-B", "-c", code, str(tmp_path), str(runtime_path), runtime_ref["sha256"]],
                                     env, tmp_path / "entry.log", tmp_path, serving=instance)
                assert entry.wait(timeout=10) == 0, (tmp_path / "entry.log").read_text()
                assert provider_process.stop(instance, fenced_effect=lambda effect: effect())
        finally:
            if instance is not None and not provider_process.quiet(instance):
                provider_process.stop(instance, fenced_effect=lambda effect: effect())
            if parent is not None:
                if parent.poll() is None:
                    os.killpg(parent.pid, signal.SIGKILL)
                parent.wait(timeout=5)
            if outer.poll() is None:
                os.killpg(outer.pid, signal.SIGKILL)
            outer.wait(timeout=5)


def test_cpu_signed_runtime_refuses_role_weight_substitution(control, tmp_path):
    c = control
    c.cfg["profile"] = "cpu"
    value = runtime(tmp_path).model_dump(mode="json")
    value["weights"]["author"]["sha256"] = REFERENCE_GGUF["inspector"]
    runtime_file = tmp_path / "substituted-runtime.json"
    immutable_json(runtime_file, value)
    c.cfg["cpu_runtime_ref"] = {"path": str(runtime_file), "sha256": sha256_file(runtime_file)}
    with pytest.raises(Refused, match="LINE_CPU_RUNTIME_REFERENCE_INVALID"):
        C.configuration(c.publish(c.cfg), c.eff)


def test_cpu_worker_argv_uses_resolved_pinned_inputs(tmp_path, monkeypatch):
    runtime_value = runtime(tmp_path)
    binary = tmp_path / "actual-server"
    binary.write_bytes(b"fixture")
    runtime_value.builds["cpu"].server.symlink_to(binary)
    weight = tmp_path / "actual-model.gguf"
    weight.write_bytes(b"GGUFfixture")
    runtime_value.weights["author"].path.symlink_to(weight)
    template = tmp_path / "actual-template"
    template.write_text("fixture")
    link = tmp_path / "template-link"
    link.symlink_to(template)
    runtime_value.weights["author"].chat_template = link
    runtime_value.weights["author"].chat_template_sha256 = "c" * 64
    workers = W.ComputeWorkers(profile.load("cpu"), runtime_value, tmp_path, runtime_sha256="b" * 64)
    def pinned(path, expected):
        return {**W._revision(path.resolve()), "sha256": expected, "source_path": str(path)}
    monkeypatch.setattr(workers, "_pinned", pinned)
    command, _, evidence = workers._command("author")
    argv = command[command.index("--") + 1:]
    assert argv[0] == str(binary)
    assert argv[argv.index("-m") + 1] == str(weight)
    assert argv[argv.index("--chat-template-file") + 1] == str(template)
    assert evidence["model"]["source_path"] == str(runtime_value.weights["author"].path)
    assert evidence["auxiliary"][0]["source_path"] == str(link)


def test_cpu_actual_log_open_refuses_redirected_file(tmp_path, monkeypatch):
    from forge_factory.lrtx import stack

    root = tmp_path / "private"
    root.mkdir()
    foreign = tmp_path / "production.log"
    foreign.write_bytes(b"unchanged")
    log = root / "gateway.log"
    log.symlink_to(foreign)
    started = []
    monkeypatch.setattr(stack, "_nsenter", lambda _: [])
    monkeypatch.setattr(stack.subprocess, "Popen", lambda *args, **kwargs: started.append(args))
    env = {"FORGE_LRTX_PROFILE": "cpu", "FORGE_LRTX_ROOT": str(root)}
    with pytest.raises(Refused, match="CPU_STACK_LOG_PATH_INVALID"):
        stack._in_ns(1, ["fixture"], env, log, root)
    assert not started and foreign.read_bytes() == b"unchanged"


def test_cpu_actual_worker_lock_refuses_redirected_file(tmp_path, monkeypatch):
    root = tmp_path / "private"
    root.mkdir(mode=0o700)
    foreign = tmp_path / "production.lock"
    foreign.write_bytes(b"unchanged")
    (root / "inference.lock").symlink_to(foreign)
    workers = W.ComputeWorkers(profile.load("cpu"), runtime(tmp_path), root, runtime_sha256="b" * 64)
    monkeypatch.setattr(workers, "_require_instance", lambda: {"fixture": True})

    async def attempt():
        async with workers.running():
            pytest.fail("CPU worker accepted a redirected lock")

    with pytest.raises(W.WorkerUnavailable, match="COMPUTE_LOCK_PATH_INVALID"):
        asyncio.run(attempt())
    assert foreign.read_bytes() == b"unchanged" and not (root / "logs").exists()
