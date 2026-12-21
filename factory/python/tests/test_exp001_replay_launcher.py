"""EXP-001 section 5.1/5.3/5.5 launcher with injected namespace and capture primitives: step order, the explicit
environment, refusals, lifetime restart proofs, holder reuse, the unchanged `stack.py`, the argv rules and the
three-key profile copy. No namespace, unit or provider is started."""
from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

import pytest
import yaml
from forge_factory.afo import exp001_replay_launcher as L
from forge_factory.afo.durable import Refused, digest

REPO = Path(__file__).resolve().parents[3]


@pytest.fixture(autouse=True)
def stage_a_enabled(monkeypatch):
    """B1: the launcher refuses stages the driver gate refuses; these tests launch a stage enabled for the test."""
    from forge_factory.afo import exp001_replay as X

    monkeypatch.setattr(X, "ENABLED_STAGES", frozenset({"stage-a"}))


def commit_empty(code):
    from test_exp001_replay_rebuild import GIT_ENV

    subprocess.run(["git", "-C", str(code), "commit", "-q", "--allow-empty", "-m", "R_code fixture"], env=GIT_ENV,
                   check=True)


def private_root(tmp_path):
    base = tmp_path / "base"
    root = base / "exp001-replay"
    root.mkdir(parents=True, mode=0o700)
    root.chmod(0o700)
    return base, root


def clean_clone(tmp_path):
    code = tmp_path / "code"
    code.mkdir()
    env = {"PATH": "/usr/bin:/bin", "HOME": "/nonexistent", "GIT_CONFIG_NOSYSTEM": "1"}
    subprocess.run(["git", "init", "-q", str(code)], env=env, check=True)
    commit_empty(code)
    return code


def test_preconditions(tmp_path):
    base, root = private_root(tmp_path)
    code = clean_clone(tmp_path)
    runtime = tmp_path / "compute-runtime.json"
    runtime.write_bytes(b'{"r": 1}')
    kw = {"base": base, "production": tmp_path / "production", "runtime_source": runtime}
    with pytest.raises(Refused) as exc:
        L.preconditions(root, code, **kw)
    assert exc.value.code == "REPLAY_RUNTIME_COPY_MISSING"
    (root / "run").mkdir()
    (root / "run/compute-runtime.json").write_bytes(b'{"r": 1}')
    (root / "run/compute-runtime.json").chmod(0o400)
    checked = L.preconditions(root, code, **kw)
    assert checked["runtime_sha256"] == digest_bytes(b'{"r": 1}') and len(checked["code_commit"]) == 40
    for case, code_ in (({"production": base}, "REPLAY_ROOT_PRODUCTION_OVERLAP"),
                        ({"base": tmp_path / "elsewhere"}, "REPLAY_ROOT_OUTSIDE_BASE")):
        with pytest.raises(Refused) as exc:
            L.preconditions(root, code, **{**kw, **case})
        assert exc.value.code == code_
    (code / "dirty").write_text("x")
    with pytest.raises(Refused) as exc:
        L.preconditions(root, code, **kw)
    assert exc.value.code == "REPLAY_CODE_NOT_CLEAN"
    (code / "dirty").unlink()
    root.chmod(0o750)
    with pytest.raises(Refused) as exc:
        L.preconditions(root, code, **kw)
    assert exc.value.code == "REPLAY_ROOT_NOT_PRIVATE"
    root.chmod(0o700)


def digest_bytes(data):
    import hashlib

    return hashlib.sha256(data).hexdigest()


def cpu_profile(root):
    return {"_sha256": "p" * 64, "managed_compute": {"default_root": str(root), **L.PROFILE_KEYS}, "deployment": {}}


def test_environment_is_explicit(tmp_path):
    base, root = private_root(tmp_path)
    env = L.environment(root, tmp_path / "code", cpu_profile(root))
    assert env["HOME"] == str(root) and env["CUDA_VISIBLE_DEVICES"] == "-1" and env["FORGE_DATA_ROOT"] == str(root)
    assert env["PYTHONPATH"] == str(tmp_path / "code/factory/python")
    assert not set(env) & set(L.UNSAFE_ENV) and "FORGE_GATEWAY_ROUTES" not in env
    with pytest.raises(Refused) as exc:
        L.environment(root, tmp_path / "code", cpu_profile(tmp_path / "other"))
    assert exc.value.code == "REPLAY_PROFILE_ROOT_MISMATCH"


def test_argv_rules(tmp_path):
    driver = L.driver_argv(tmp_path, "stage-a", 3, "/py")
    assert "-I" not in driver and driver[:5] == ["/py", "-s", "-B", "-X", f"pycache_prefix={tmp_path}/pycache/driver-3"]
    unit = L.unit_argv("stage-a", {"A": "1"}, driver)
    assert unit[unit.index("--") + 1:unit.index("--") + 7] == ["taskset", "-c", "4-23", "ionice", "-c3", "/py"]
    assert {"MemoryHigh=84G", "MemoryMax=92G", "MemorySwapMax=0"} <= set(unit)
    assert not any(word in part for part in [*driver, *L.PROVIDER_HOLDER_ARGV, *L.outer_holder_argv(tmp_path)]
                   for word in L.FORBIDDEN_ARGV)
    assert "--net" in L.outer_holder_argv(tmp_path)


def test_profile_copy_changes_exactly_three_keys(tmp_path):
    text = (REPO / "config/factory/profiles/cpu.yaml").read_text()
    out = L.profile_patch(text, tmp_path / "root")
    before, after = yaml.safe_load(text), yaml.safe_load(out)
    changed = {key for key in before["managed_compute"] if before["managed_compute"][key] != after["managed_compute"][key]}
    assert changed == {"context_tokens", "job_deadline_s", "default_root"}
    assert after["managed_compute"]["context_tokens"] == 32768 and after["managed_compute"]["job_deadline_s"] == 10800
    assert {k: v for k, v in after.items() if k != "managed_compute"} == {
        k: v for k, v in before.items() if k != "managed_compute"}
    assert len(text.splitlines()) == len(out.splitlines())
    with pytest.raises(Refused):
        L.profile_patch("managed_compute:\n  context_tokens: 1\n", tmp_path)


class Fake:
    """Recording primitives; `driver_status` is consumed one lifetime at a time."""

    def __init__(self, root, driver_status=(0,), holder_alive=None, quiet=True, capture_failures=0):
        self.root, self.steps, self.status = root, [], list(driver_status)
        self.holder_alive, self.quiet, self.capture_failures, self.instances = holder_alive, quiet, capture_failures, 0
        self.saved = []

    def alive(self, pid, marker):
        return marker == "sleep infinity"

    def netns(self, pid):
        return "net:[1]" if pid == "self" else "net:[2]"

    def popen(self, argv, **kw):
        self.steps.append("outer_holder")
        assert kw["env"]["HOME"] == str(self.root) and "--net" in argv
        (self.root / "run/holder.pid").write_text("4242\n")

    def in_ns(self, holder, argv, env, log, cwd, *, serving=None):
        kind = "driver" if "forge_factory.afo.exp001_replay" in argv else "provider_holder"
        self.steps.append(kind)
        if kind == "driver":
            assert serving is not None and env["FORGE_STATE_DIR"] == str(self.root / "state")
        status = self.status.pop(0) if kind == "driver" else None
        return type("P", (), {"pid": 5000 + len(self.steps), "wait": lambda self_: status})()

    def ns_identity(self, pid, holder):
        return {"pid": pid}

    def save_services(self, root, record):
        self.steps.append("save_services")
        self.saved.append(record)

    def capture(self, root, **kw):
        if self.capture_failures:
            self.capture_failures -= 1
            raise Refused("PROVIDER_NOT_READY")
        self.steps.append("capture")
        self.instances += 1
        self.current = {"instance": self.instances, "parent": kw["parent_pid"]}
        return self.current

    def stop(self, instance, *, fenced_effect):
        self.steps.append("stop")
        return {"quiet": True} if self.quiet else None

    def process_identity(self, pid):
        return {"pid": pid, "start": 1} if self.holder_alive in (None, pid) else {"pid": pid, "start": 2}

    def serving_instance(self):
        return self.current

    def prim(self):
        return L.Primitives(popen=self.popen, in_ns=self.in_ns, ns_identity=self.ns_identity,
                            save_services=self.save_services, capture=self.capture, stop=self.stop,
                            process_identity=self.process_identity, serving_instance=self.serving_instance,
                            alive=self.alive, netns=self.netns)


RUNTIME = b'{"runtime": "fixture"}'


def prepared(root):
    """Step 1 holds: a clean code clone beside the root, the runtime source and its 0400 copy in the root."""
    code = root.parent / "code"
    if not code.exists():
        code.mkdir()
        subprocess.run(["git", "init", "-q", str(code)], env={"PATH": "/usr/bin:/bin", "HOME": "/nonexistent",
                                                               "GIT_CONFIG_NOSYSTEM": "1"}, check=True)
        commit_empty(code)
    source = root.parent / "compute-runtime.json"
    source.write_bytes(RUNTIME)
    copy = root / "run/compute-runtime.json"
    if not copy.exists():
        copy.parent.mkdir(mode=0o700, exist_ok=True)
        copy.write_bytes(RUNTIME)
        copy.chmod(0o400)
    return {"base": root.parent, "production": root.parent.parent / "production", "runtime_source": source}


def launch(root, fake, **kw):
    return L.launch(root, root.parent / "code", "stage-a", cpu_profile(root), prim=fake.prim(), python="/py",
                    **{**prepared(root), **kw})


def test_step_order_and_one_complete_lifetime(tmp_path):
    _, root = private_root(tmp_path)
    fake = Fake(root, capture_failures=2)
    out = launch(root, fake)
    assert out["state"] == "COMPLETE" and len(out["lifetimes"]) == 1
    assert fake.steps == ["outer_holder", "provider_holder", "save_services", "capture", "save_services", "driver"]
    assert fake.saved[1]["serving_instance"] == fake.current
    assert json.loads((root / "run/lifetimes/1.json").read_bytes())["provider_instance_sha256"] == digest(fake.current)
    assert (root / "run/provider-instances" / f"{digest(fake.current)}.json").is_file()
    assert (root / "pycache/driver-1").is_dir()
    assert (root / "logs").is_dir()  # B7 host run: `stack._in_ns` appends to ROOT/logs/*.log


def test_retired_lifetime_restarts_with_a_quiet_proof(tmp_path):
    _, root = private_root(tmp_path)
    fake = Fake(root, driver_status=(75, 0))
    out = launch(root, fake)
    assert out["state"] == "COMPLETE" and [r["k"] for r in out["lifetimes"]] == [1, 2]
    second = json.loads((root / "run/lifetimes/2.json").read_bytes())
    assert second["quiet"] == {"quiet": True} and second["retirement_cause"] == "RETIRED"
    assert second["previous_instance_sha256"] == digest({"instance": 1, "parent": 5002})
    assert fake.steps.count("stop") == 1 and fake.steps.count("outer_holder") == 1


def test_no_restart_without_quiet_and_other_driver_failures(tmp_path):
    _, root = private_root(tmp_path)
    assert launch(root, Fake(root, driver_status=(75,), quiet=False)) == {
        "state": "INCOMPLETE", "lifetimes": [json.loads((root / "run/lifetimes/1.json").read_bytes())],
        "reason": "QUIET_PROOF_MISSING"}
    _, root2 = private_root(tmp_path / "b")
    out = launch(root2, Fake(root2, driver_status=(1,)))
    assert out["state"] == "INCOMPLETE" and out["driver_status"] == 1
    _, root3 = private_root(tmp_path / "c")
    out = launch(root3, Fake(root3, driver_status=(75, 75)), lifetimes=2)
    assert out["reason"] == "LIFETIMES_EXHAUSTED"
    with pytest.raises(Refused) as exc:
        L.lifetime_record(2, {"i": 2})
    assert exc.value.code == "REPLAY_LIFETIME_PROOF_REQUIRED"


def test_holder_reused_only_on_identity_match(tmp_path):
    _, root = private_root(tmp_path)
    (root / "run").mkdir()
    (root / "run/services.json").write_text(json.dumps({"holder": {"pid": 4242}, "holder_identity": {"pid": 4242,
                                                                                                   "start": 1}}))
    fake = Fake(root)
    launch(root, fake)
    assert "outer_holder" not in fake.steps
    _, root2 = private_root(tmp_path / "b")
    (root2 / "run").mkdir()
    (root2 / "run/services.json").write_text(json.dumps({"holder": {"pid": 4242}, "holder_identity": {"pid": 4242,
                                                                                                    "start": 1}}))
    fake = Fake(root2, holder_alive=-1)  # same pid, another process
    launch(root2, fake)
    assert fake.steps[0] == "outer_holder"


def test_launcher_lock_and_stack_unchanged(tmp_path, monkeypatch):
    import fcntl

    _, root = private_root(tmp_path)
    (root / "run").mkdir(mode=0o700)
    held = os.open(root / "run/launcher.lock", os.O_RDWR | os.O_CREAT, 0o600)
    fcntl.flock(held, fcntl.LOCK_EX)
    try:
        with pytest.raises(BlockingIOError):
            launch(root, Fake(root))
    finally:
        os.close(held)
    shas = iter(["a" * 64, "b" * 64])
    monkeypatch.setattr(L, "stack_sha256", lambda: next(shas))
    with pytest.raises(Refused) as exc:
        launch(root, Fake(root))
    assert exc.value.code == "REPLAY_STACK_CHANGED"


def test_recorded_launch_binds_terminal_outcome_and_refuses_unqualified_root(tmp_path):
    from forge_factory.afo import exp001_replay as X

    _, root = private_root(tmp_path)
    kw = prepared(root)
    fake = Fake(root, driver_status=(1,))
    profile = cpu_profile(root)
    profile["_sha256"] = "a" * 64
    out = L.launch_recorded(root, root.parent / "code", "stage-a", profile, prim=fake.prim(), python="/py", **kw)
    rows = X.terminal_launch_outcomes(root)
    assert out["state"] == "INCOMPLETE" and rows[0]["outcome"] == out
    assert rows[0]["runtime_sha256"] == digest_bytes(RUNTIME) and rows[0]["profile_sha256"] == profile["_sha256"]
    assert rows[0]["stage"] == "stage-a" and rows[0]["sequence"] == 1
    with pytest.raises(Refused, match="EXP001_STAGE_NOT_ENABLED"):
        L.launch_recorded(root, root.parent / "code", "stage-b", profile, **kw)
    root.chmod(0o750)
    with pytest.raises(Refused, match="REPLAY_ROOT_NOT_PRIVATE"):
        L.launch_recorded(root, root.parent / "code", "stage-a", profile, **kw)
    assert X.terminal_launch_outcomes(root) == rows


def test_run_cli_binds_the_native_resolved_cpu_profile(tmp_path, monkeypatch):
    import hashlib
    import shutil
    from forge_factory.lrtx import profile as native_profile

    _, root = private_root(tmp_path)
    code = root / "code"
    profiles = code / "config/factory/profiles"
    profiles.mkdir(parents=True)
    source = REPO / "config/factory/profiles"
    shutil.copyfile(source / f"{native_profile.MANAGED_REFERENCE_PROFILE}.yaml", profiles / f"{native_profile.MANAGED_REFERENCE_PROFILE}.yaml")
    content = L.profile_patch((source / "cpu.yaml").read_text(), root)
    (profiles / "cpu.yaml").write_text(content)
    captured = []
    monkeypatch.setattr(L, "launch_recorded", lambda root, code, stage, profile: captured.append(profile) or {"state": "COMPLETE"})
    assert L.main(["run", "--stage", "stage-a", "--root", str(root), "--code", str(code)]) == 0
    assert captured[0]["_sha256"] == native_profile.load("cpu", profiles)["_sha256"]
    assert captured[0]["_sha256"] != hashlib.sha256(content.encode()).hexdigest()
    assert Path(captured[0]["managed_compute"]["default_root"]) == root
