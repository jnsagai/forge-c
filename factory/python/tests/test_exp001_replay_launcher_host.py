"""EXP-001 driver review B7 (2026-12-20): the launcher's model-free `probe` (section 8.8). With fakes: the step
order, no provider holder, capture or worker, the holder stopped, a probe root used once. On the host (opt-in,
`FORGE_EXP001_HOST_INTEGRATION=1`): a real user unit, `taskset 4-23`, a real loopback-only network namespace, and
the driver's real `_checkout(REPO_ROOT, R_code)` from a clean clone. The worker part (review r2) runs when
`FORGE_EXP001_PROBE_GGUF=<path>:<sha256>` names a tiny pinned GGUF: one CPU worker in the holder's network namespace,
`4-23`, no `/dev/nvidia*` descriptor, one 8-token completion, stopped."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest
from forge_factory.afo import exp001_replay as X
from forge_factory.afo import exp001_replay_launcher as L
from forge_factory.afo.durable import Refused
from test_exp001_replay_launcher import Fake, cpu_profile, prepared, private_root


class ProbeFake(Fake):
    def __init__(self, root, status=0):
        super().__init__(root)
        self.probe_status, self.killed = status, []

    def popen(self, argv, **kw):
        super().popen(argv, **kw)
        return type("H", (), {"pid": 4241, "wait": lambda self_, timeout=None: 0})()

    def in_ns(self, holder, argv, env, log, cwd, *, serving=None):
        assert serving is None and argv[-5:] == ["probe", "--root", str(self.root), "--lifetime", "1"]
        assert env["CUDA_VISIBLE_DEVICES"] == "-1" and env["GIT_OPTIONAL_LOCKS"] == "0"
        self.steps.append("driver")
        if self.probe_status == 0:
            X.immutable_json(self.root / "run/probe/1.json", {"cpus_allowed_list": "4-23"})
        return type("P", (), {"pid": 5000, "wait": lambda self_: self.probe_status})()


def run_probe(root, fake):
    return L.probe(root, root.parent / "code", cpu_profile(root), prim=fake.prim(), python="/py", **prepared(root))


def test_b7_probe_steps_and_the_holder_is_stopped(tmp_path, monkeypatch):
    _, root = private_root(tmp_path)
    killed = []
    monkeypatch.setattr(L.os, "killpg", lambda pid, sig: killed.append(pid))
    fake = ProbeFake(root)
    out = run_probe(root, fake)
    assert out["state"] == "COMPLETE" and out["probe"] == {"cpus_allowed_list": "4-23"} and out["workers"] == "NOT_RUN"
    assert fake.steps == ["outer_holder", "driver"]  # no provider holder, capture, services or lifetime record
    assert killed == [4241] and not (root / "run/lifetimes").exists()
    assert json.loads((root / "run/code.json").read_bytes())["commit"] == out["code_commit"]
    with pytest.raises(Refused) as exc:
        run_probe(root, ProbeFake(root))
    assert exc.value.code == "REPLAY_PROBE_ROOT_USED"


def test_b7_probe_reports_a_failed_driver(tmp_path, monkeypatch):
    _, root = private_root(tmp_path)
    monkeypatch.setattr(L.os, "killpg", lambda pid, sig: None)
    out = run_probe(root, ProbeFake(root, status=1))
    assert (out["state"], out["driver_status"], out["probe"]) == ("INCOMPLETE", 1, None)


def test_b7_driver_probe_runs_the_checkout_and_records_its_affinity(tmp_path):
    root = tmp_path / "root"
    X.immutable_json(root / "run/code.json", {"commit": "a" * 40})
    calls = []
    record = X.probe(root, 1, lambda source, commit: calls.append(commit))
    assert calls == ["a" * 40] and record["commit"] == "a" * 40 and record["workers"] == "NOT_RUN"
    assert record["cpus_allowed_list"] == Path("/proc/self/status").read_text().split("Cpus_allowed_list:")[1].split()[0]
    assert json.loads((root / "run/probe/1.json").read_bytes()) == record
    with pytest.raises(SystemExit) as exc:
        X.main(["probe", "--root", str(tmp_path / "r2"), "--lifetime", "1"], checkout=lambda s, c: None)
    assert str(exc.value) == "PRODUCTION_READ_REFUSED:probe"  # no run/code.json: the bounded reader refuses
    assert X.ENABLED_STAGES == frozenset(X.MODEL_STAGES) and "probe" not in X.MODEL_STAGES


# --- host integration (opt-in) ---------------------------------------------------------------------------------

HOST = os.environ.get("FORGE_EXP001_HOST_INTEGRATION") == "1"
PROBE_GGUF = os.environ.get("FORGE_EXP001_PROBE_GGUF", "")


@pytest.mark.skipif(not HOST, reason="host integration: set FORGE_EXP001_HOST_INTEGRATION=1 on the factory host")
def test_b7_host_probe_in_a_real_instance():
    """A clean clone of this commit, a private root below the qualification base, a real `systemd-run --user`
    unit with the section 5.5 limits and `taskset -c 4-23`, the real outer holder and `nsenter`."""
    source = Path(__file__).resolve().parents[3]
    stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
    work = L.QUALIFICATION_BASE / "scratch/exp001-probe" / stamp
    work.mkdir(parents=True, mode=0o700)
    work.chmod(0o700)
    code, root = work / "code", work / "root"
    git = {"PATH": "/usr/bin:/bin", "HOME": str(work), "GIT_CONFIG_NOSYSTEM": "1"}
    subprocess.run(["git", "clone", "-q", "--no-hardlinks", str(source), str(code)], env=git, check=True)
    commit = subprocess.run(["git", "rev-parse", "HEAD"], cwd=source, env=git, capture_output=True, text=True,
                            check=True).stdout.strip()
    subprocess.run(["git", "checkout", "-q", "--detach", commit], cwd=code, env=git, check=True)
    root.mkdir(mode=0o700)
    (root / "run").mkdir(mode=0o700)
    copy = root / "run/compute-runtime.json"
    copy.write_bytes(L.RUNTIME_SOURCE.read_bytes())
    copy.chmod(0o400)
    env = {"PATH": "/usr/bin:/bin", "HOME": str(root), "LC_ALL": "C.UTF-8", "CUDA_VISIBLE_DEVICES": "-1",
           "GIT_OPTIONAL_LOCKS": "0", "PYTHONPATH": str(code / "factory/python")}
    launcher = [L.DRIVER_PY, "-s", "-B", "-m", "forge_factory.afo.exp001_replay_launcher", "probe",
                "--root", str(root), "--code", str(code)]
    if PROBE_GGUF:
        gguf, sha = PROBE_GGUF.rsplit(":", 1)
        launcher += ["--worker-gguf", gguf, "--worker-sha256", sha]
    argv = L.unit_argv(f"probe-{stamp.lower()}", env, launcher)
    argv[2:2] = ["--wait", "--collect", "--pipe", "--quiet"]
    done = subprocess.run(argv, capture_output=True, text=True, timeout=600, stdin=subprocess.DEVNULL)
    print(done.stdout, done.stderr, file=sys.stderr)
    assert done.returncode == 0, done.stderr
    out = json.loads(done.stdout.strip().splitlines()[-1])
    assert out["state"] == "COMPLETE" and out["code_commit"] == commit
    probe = out["probe"]
    assert probe["commit"] == commit and probe["cpus_allowed_list"] == "4-23"
    assert probe["netns"] == out["holder_netns"] != out["launcher_netns"]
    assert probe["cuda_visible_devices"] == "-1"
    if not PROBE_GGUF:
        assert probe["workers"] == "NOT_RUN"
    else:
        workers = probe["workers"]
        assert workers["state"] == "PASS" and out["workers"] == workers and workers["completion"]["tokens_predicted"]
        assert {row["comm"] for row in workers["tree"]} >= {"llama-server"}
        assert all(row["cpus_allowed_list"] == "4-23" and row["nvidia_fds"] == 0
                   and row["netns"] == out["holder_netns"] for row in workers["tree"])
        assert workers["stopped_returncode"] is not None
    assert json.loads((root / "run/probe/1.json").read_bytes()) == probe
    holder = int((root / "run/holder.pid").read_text())
    deadline = time.monotonic() + 10
    while Path(f"/proc/{holder}").exists() and time.monotonic() < deadline:
        time.sleep(0.1)
    assert not Path(f"/proc/{holder}").exists()  # the holder was stopped
