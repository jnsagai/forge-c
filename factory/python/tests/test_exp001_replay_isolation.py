"""EXP-001 sections 5.5, 5.6 and 9 (test 10): the bounded production reader, the CPU-confinement and GPU-device
guards on a fake /proc, the guard-service check, the pause rule and its baseline, the interpreter identity and the
dry-run CLI. Model-free; nothing outside tmp_path is read or written."""
from __future__ import annotations

import json
import os
import subprocess
import sys

import pytest
from forge_factory.afo import exp001_replay as X
from forge_factory.afo.durable import Refused


def test_bounded_reader_refuses_links_fifos_directories_and_oversize(tmp_path):
    good = tmp_path / "a.json"
    good.write_bytes(b"x" * 100)
    assert X._read_production(good, 100) == b"x" * 100
    os.symlink(good, tmp_path / "link")
    os.mkfifo(tmp_path / "fifo")
    (tmp_path / "dir").mkdir()
    for name, code in (("link", "PRODUCTION_READ_REFUSED"), ("fifo", "PRODUCTION_READ_REFUSED"),
                       ("dir", "PRODUCTION_READ_REFUSED"), ("missing", "PRODUCTION_READ_REFUSED")):
        with pytest.raises(Refused) as exc:
            X._read_production(tmp_path / name, 100)
        assert exc.value.code == code, name
    with pytest.raises(Refused) as exc:
        X._read_production(good, 99)
    assert exc.value.code == "PRODUCTION_READ_TOO_LARGE"


def fake_proc(tmp_path, cpus: dict[int, str], children: dict[int, list[int]], fds: dict[int, list[str]] = None):
    proc = tmp_path / "proc"
    for pid, cpu in cpus.items():
        task = proc / str(pid) / "task" / str(pid)
        task.mkdir(parents=True)
        (task / "children").write_text(" ".join(map(str, children.get(pid, []))))
        (proc / str(pid) / "status").write_text(f"Name:\tx\nCpus_allowed:\tffffff\nCpus_allowed_list:\t{cpu}\n")
        (proc / str(pid) / "fd").mkdir()
        for n, target in enumerate((fds or {}).get(pid, [])):
            os.symlink(target, proc / str(pid) / "fd" / str(n))
    return proc


def test_affinity_guard_covers_the_whole_tree(tmp_path):
    proc = fake_proc(tmp_path / "a", {10: "4-23", 11: "4-23", 12: "4-23"}, {10: [11], 11: [12]})
    assert X.affinity_guard([10], proc) == [10, 11, 12]
    proc = fake_proc(tmp_path / "b", {10: "4-23", 11: "4-23", 12: "0-23"}, {10: [11], 11: [12]})
    with pytest.raises(Refused) as exc:
        X.affinity_guard([10], proc)
    assert (exc.value.code, exc.value.detail) == ("CPU_CONFINEMENT_VIOLATED", "12:0-23")
    proc = fake_proc(tmp_path / "c", {10: "4-22"}, {})
    with pytest.raises(Refused):
        X.affinity_guard([10], proc)


def test_nvidia_fd_guard(tmp_path):
    proc = fake_proc(tmp_path / "a", {10: "4-23", 11: "4-23"}, {10: [11]}, {11: ["/dev/null", "/tmp/x"]})
    X.nvidia_fd_guard([10], proc)
    proc = fake_proc(tmp_path / "b", {10: "4-23", 11: "4-23"}, {10: [11]}, {11: ["/dev/nvidiactl"]})
    with pytest.raises(Refused) as exc:
        X.nvidia_fd_guard([10], proc)
    assert (exc.value.code, exc.value.detail) == ("GPU_DEVICE_OPEN", "11")


@pytest.mark.parametrize("stdout,inactive", [("inactive\ninactive\n", True), ("failed\ninactive\n", True),
                                             ("active\ninactive\n", False), ("inactive\nactivating\n", False),
                                             ("unknown\ninactive\n", False), ("inactive\n", False), ("", False)])
def test_guard_services(stdout, inactive):
    seen = []

    def run(argv, **kw):
        seen.append(argv)
        runtime = f"/run/user/{os.getuid()}"
        assert kw["env"] == {"PATH": "/usr/bin:/bin", "LC_ALL": "C.UTF-8",
                             "XDG_RUNTIME_DIR": runtime, "DBUS_SESSION_BUS_ADDRESS": f"unix:path={runtime}/bus"}
        return subprocess.CompletedProcess(argv, 3, stdout, "")

    assert X.guard_services_inactive(run) is inactive
    assert seen == [["systemctl", "--user", "is-active", *X.GUARD_SERVICES]]


def test_baseline_and_pause_rule():
    notes = [{"at": f"2026-12-19T0{i}:00Z", "role": "author", "task": "propose-uspec-HAL_X", "wall_ms": 100 + i}
             for i in range(6)]
    notes += [{"at": "2026-12-18T00:00Z", "role": "author", "task": "propose-uspec-HAL_Y", "wall_ms": 10 ** 6},
              {"at": "2026-12-19T09:00Z", "role": "inspector", "task": "inspect-HAL_X", "wall_ms": 50}]
    base = X.baseline(notes, "2026-12-19T00:00Z")
    assert base == {("author", "propose-uspec"): 102.5}  # earlier notes and kinds with fewer than 5 notes excluded
    key = next(iter(base))
    assert X.pause_reasons(base, {key: [117.0] * 10}, 5.0, False, False) == []
    assert X.pause_reasons(base, {key: [118.0] * 10}, 5.0, False, False) == ["PRODUCTION_SLOWER:" + "|".join(key)]
    assert X.pause_reasons(base, {key: [1.0] * 30 + [10 ** 6] * 10}, 5.1, True, True) == [
        "PRODUCTION_SLOWER:" + "|".join(key), "MEMORY_PRESSURE", "MEMORY_HIGH_EVENTS", "GUARD_SERVICE_ACTIVE"]
    assert X.pause_reasons(base, {}, 0.0, False, False) == []


def test_interpreter_identity_refuses_a_venv_that_imports_forge_factory(tmp_path):
    # An empty environment: the interpreter that runs the tests may have the factory package installed itself.
    subprocess.run([sys.executable, "-m", "venv", "--without-pip", str(tmp_path / "clean")], check=True, timeout=120)
    clean = tmp_path / "clean/bin/python"
    identity = X.interpreter_identity(str(clean))
    assert identity["path"] == os.path.realpath(clean) and len(identity["sha256"]) == 64
    fake = tmp_path / "py"
    site = tmp_path / "site"
    (site / "forge_factory").mkdir(parents=True)
    (site / "forge_factory/__init__.py").write_text("")
    fake.write_text(f"#!/bin/sh\nPYTHONPATH={site} exec {clean} \"$@\"\n")
    fake.chmod(0o700)
    with pytest.raises(Refused) as exc:
        X.interpreter_identity(str(fake))
    assert exc.value.code == "VENV_FORGE_FACTORY_INSTALLED"


def test_dry_run_cli_and_disabled_stages(tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(X, "ENABLED_STAGES", frozenset())
    from forge_factory.afo import authz

    tmp_path.chmod(0o700)
    monkeypatch.setattr(authz, "WAIVER_ROOTS", (tmp_path,))  # the dry-run root must be below a W0 waiver root
    root = tmp_path / "dry"
    assert X.main(["dry-run", "--root", str(root)]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["states"] == {"control": "QUIESCENT", "variant": "QUIESCENT"} and out["finished"] == [True, True]
    with pytest.raises(SystemExit, match="DRY_RUN_ROOT_NOT_EMPTY"):
        X.main(["dry-run", "--root", str(root)])
    for stage in ("m0", "seal", "stage-a", "stage-b", "result"):
        stage_root = tmp_path / stage
        (stage_root / "run").mkdir(parents=True)
        from forge_factory.afo.durable import immutable_json

        immutable_json(stage_root / "run/code.json", {"commit": "a" * 40})
        calls = []
        with pytest.raises(SystemExit, match=f"EXP001_STAGE_NOT_ENABLED:{stage}"):
            X.main([stage, "--root", str(stage_root)], checkout=lambda source, commit, calls=calls: calls.append(commit))
        assert calls == ["a" * 40]  # the checkout ran first (B3), then the gate refused (B1)

def test_interpreter_binding_rechecks_both_identities(tmp_path, monkeypatch):
    from forge_factory.afo.durable import Refused
    rp = str(tmp_path / "rp")
    revisions = {sys.executable: "a" * 64, rp: "b" * 64}
    calls = []

    def identity(command):
        calls.append(command)
        return {"path": command, "sha256": revisions[command], "distributions": []}

    monkeypatch.setattr(X, "interpreter_identity", identity)
    with pytest.raises(Refused, match="INTERPRETER_BINDING_MISSING"):
        X.bind_replay_interpreters(tmp_path, rp)
    first = X.bind_replay_interpreters(tmp_path, rp, initial=True)
    assert X.bind_replay_interpreters(tmp_path, rp) == first
    assert calls[-2:] == [sys.executable, rp]
    revisions[rp] = "c" * 64
    with pytest.raises(Refused, match="INTERPRETER_BINDING_CHANGED"):
        X.bind_replay_interpreters(tmp_path, rp)
    revisions[rp], revisions[sys.executable] = "b" * 64, "d" * 64
    with pytest.raises(Refused, match="INTERPRETER_BINDING_CHANGED"):
        X.bind_replay_interpreters(tmp_path, rp)


def test_stage_harness_requires_identity_binding_before_subprocess(tmp_path, monkeypatch):
    from forge_factory.afo.durable import Refused
    monkeypatch.setattr(X, "_STAGE_ACTIVE", True)
    monkeypatch.setattr(X.subprocess, "run", lambda *a, **k: pytest.fail("unbound harness executed"))
    with pytest.raises(X.StageStop, match="INTERPRETER_BINDING_MISSING"):
        X.run_harness(sys.executable, tmp_path, "a" * 40, {}, pycache=tmp_path / "pycache",
                      state=tmp_path / "state", protected=[], writable=[])

def test_stage_harness_identity_drift_stops_entire_stage(tmp_path, monkeypatch):
    from forge_factory.afo.durable import Refused
    monkeypatch.setattr(X, "_STAGE_ACTIVE", True)
    def drift(*a, **k):
        raise Refused("INTERPRETER_BINDING_CHANGED")
    monkeypatch.setattr(X, "bind_replay_interpreters", drift)
    monkeypatch.setattr(X.subprocess, "run", lambda *a, **k: pytest.fail("changed interpreter executed"))
    with pytest.raises(X.StageStop, match="INTERPRETER_BINDING_CHANGED"):
        X.run_harness(sys.executable, tmp_path, "a" * 40, {}, pycache=tmp_path / "pycache",
                      state=tmp_path / "state", protected=[], writable=[], interpreter_root=tmp_path)

def test_stage_binding_refuses_an_unapproved_absolute_interpreter(tmp_path, monkeypatch):
    from forge_factory.afo.durable import Refused
    from forge_factory.afo import exp001_replay_launcher as launcher

    monkeypatch.setattr(X, "_STAGE_ACTIVE", True)
    monkeypatch.setattr(launcher, "DRIVER_PY", sys.executable)
    monkeypatch.setattr(X, "interpreter_identity", lambda *a: pytest.fail("unapproved interpreter executed"))
    with pytest.raises(Refused, match="INTERPRETER_COMMAND_MISMATCH"):
        X.bind_replay_interpreters(tmp_path, "/unapproved/python", initial=True)

def test_affinity_allows_only_a_vanished_nonroot_descendant(tmp_path):
    proc = fake_proc(tmp_path, {10: "4-23"}, {10: [11]})
    assert X.affinity_guard([10], proc) == [10]
    # An expected root's disappearance remains a confinement violation.
    with pytest.raises(Refused, match="CPU_CONFINEMENT_VIOLATED"):
        X.affinity_guard([10, 11], proc)
    # A live process directory without readable status must also be refused.
    (proc / "11").mkdir()
    with pytest.raises(Refused, match="CPU_CONFINEMENT_VIOLATED"):
        X.affinity_guard([10], proc)

def test_affinity_handles_esrch_only_for_disappeared_descendant(tmp_path, monkeypatch):
    from pathlib import Path
    proc = fake_proc(tmp_path, {10: "4-23"}, {10: [11]})
    original = Path.read_text

    def disappearing(path, *args, **kwargs):
        if path.name == "status" and path.parent.name == "11":
            raise ProcessLookupError(3, "No such process")
        return original(path, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", disappearing)
    assert X.affinity_guard([10], proc) == [10]
    with pytest.raises(Refused, match="CPU_CONFINEMENT_VIOLATED"):
        X.affinity_guard([10, 11], proc)
    (proc / "11").mkdir()
    with pytest.raises(Refused, match="CPU_CONFINEMENT_VIOLATED"):
        X.affinity_guard([10], proc)
