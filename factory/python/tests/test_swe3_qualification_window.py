import importlib
import hashlib
import json
import sqlite3
import sys
import time

import pytest
from forge_factory.common import REPO_ROOT
from forge_factory.lrtx.swe3_tasks import save


@pytest.mark.parametrize("owner_busy,terminal", [
    (False, None), (True, None), (False, "blocked_handoff"), (False, "native_watchdog"),
])
def test_window_turnover_preserves_evidence_and_resumes_only_its_own_run(tmp_path, monkeypatch, owner_busy, terminal):
    monkeypatch.syspath_prepend(str(REPO_ROOT / "tools"))
    mod = importlib.import_module("swe3_qualification_window")
    lane, owner = tmp_path / "qualification/tim", tmp_path / "deployer"
    worker = lane / "worker"
    work = tmp_path / "lrtx/state/workorders/WO-TIM"
    detail = work / "detailed-design"
    rid = "01M9JSNE526QVQD00P3CY4551M"
    cfg = {
        "lane": str(lane),
        "deployer": str(owner),
        "window_id": "tim",
        "window_seconds": 21600,
        "drain_seconds": 900,
        "worker_units": ["standby"],
    }
    config = tmp_path / "config.json"
    save(config, cfg)
    window = {"id": "tim", "revision": "a" * 40, "STOP": "owner-receipt", "deadline": time.time() + 3600}

    def owner_window(value):
        save(owner / "state.json", {"window": value})
        if value is None:
            (owner / "WINDOW.json").unlink()
        else:
            save(owner / "WINDOW.json", value)

    owner_window(window)
    save(worker / "commands/01-pilot.json", {"work_order": work.name, "operations": ["A", "B"]})
    save(worker / "done/01-pilot.json", {"work_order": work.name, "exit": 0, "fabro_run_id": rid})
    native = work / "workspace/.forge-run/fabro_run_id"
    native.parent.mkdir(parents=True)
    native.write_text(rid)
    database = worker / "fabro/storage/db/fabro.sqlite3"
    database.parent.mkdir(parents=True)
    with sqlite3.connect(database) as db:
        db.execute("CREATE TABLE runs(id,status)")
        db.execute("INSERT INTO runs VALUES (?,?)", (rid, "running"))
    receipt = detail / "tasks/one" / ("b" * 64 + ".json")
    save(receipt, {"proof": "approved item"})
    ledger = detail / "rework-progress.json"
    save(ledger, {"root": "", "attempts": 2})
    marker = {"worker": True}
    calls = []

    def status(value):
        with sqlite3.connect(database) as db:
            db.execute("UPDATE runs SET status=?", (value,))

    s = mod.Station(config)
    monkeypatch.setattr(s, "native_pid", lambda: "31415" if marker["worker"] else None)

    def control(action, received):
        assert received == rid
        calls.append(action)
        status("paused" if action == "pause" else "running")

    def official(action):
        calls.append(action)
        if action == "reserve" and owner_busy and calls.count("reserve") == 1:
            return "OWNER_BUSY"
        owner_window(None if action == "restore" else {**window, "revision": "c" * 40, "deadline": time.time() + 21600})
        return "REQUESTED"

    monkeypatch.setattr(s, "control", control)
    monkeypatch.setattr(s, "official", official)
    assert s.tick() == "IN_APPROVED_WINDOW" and not calls and not s.marker.exists()
    owner_window({**window, "deadline": time.time() + 800})
    assert s.tick() == "NATIVE_PAUSE_REQUESTED"
    assert s.tick() == "RELEASING_NATIVE_WORKER"
    assert mod.read(worker / "finish")["run"] == rid
    assert mod.read(s.marker)["checkpoint"]
    marker["worker"] = False
    assert s.tick() == "RESTORING_OWNER"
    assert s.tick() == "RESERVE"
    if owner_busy:
        assert s.tick() == "OWNER_BUSY"
        assert "next_request" not in mod.read(s.marker)
    assert s.tick() == "REQUESTED"
    status("failed")  # Observed native paused-run state after a real Fabro server restart.
    save(receipt, {"proof": "changed"})
    with pytest.raises(ValueError, match="CHECKPOINT_CHANGED"):
        s.tick()
    save(receipt, {"proof": "approved item"})
    marker["worker"] = True
    save(lane / "worker-status.json", {"state": "READY"})
    assert s.tick() == "RESUMING_CHECKPOINT"
    save(ledger, {"root": "", "attempts": 3})
    if terminal == "blocked_handoff":
        status("failed")
        report = {"work_order": work.name, "package_status": "BLOCKED"}
        save(detail / "order.json", {"work_order": work.name, "order_sha256": "sealed-order"})
        save(detail / "offline_review.json", report)
        save(detail / "stages/handoff.json", {"stage": "handoff", "order": "sealed-order", "evidence": report})
    elif terminal == "native_watchdog":
        status("failed")
        save(detail / "order.json", {"work_order": work.name, "input_receipt": "sealed"})
        save(detail / "status.json", {"work_order": work.name, "stage": "rework", "state": "RUNNING", "completed": 2})
        timed = {"run_id": rid, "id": "timeout", "node_id": "rework", "actor": {"system_kind": "watchdog"},
                 "properties": {"idle_seconds": 10}}
        failed = {"run_id": rid, "ts": "2026-01-01T00:00:00Z",
                  "properties": {"failure": {"detail": {"message": 'stall watchdog: node "rework" had no activity for 10s'}}}}
        with sqlite3.connect(database) as db:
            db.execute("CREATE TABLE run_events (run_id TEXT,seq INTEGER,event_name TEXT,event_json TEXT)")
            db.executemany("INSERT INTO run_events VALUES (?,?,?,?)", [
                (rid, 1, "watchdog.timeout", json.dumps(timed)), (rid, 2, "run.failed", json.dumps(failed)),
            ])
    if terminal:
        assert s.tick() == "TERMINAL_FAILURE_FOR_ADMISSION"
        resumed = mod.read(lane / ("window-resumed-" + window["revision"] + ".json"))
        assert resumed["terminal_failure"] == terminal and not resumed["resume"]
        if terminal == "native_watchdog":
            assert mod.read(detail / "offline_gap.json")["native_event"]["step"] == "rework"
    else:
        assert s.tick() == "RESUMED"
    expected = ["pause", "restore", "reserve", "reserve", "resume"] if owner_busy else ["pause", "restore", "reserve", "resume"]
    assert calls == expected
    assert s.tick() == "IN_APPROVED_WINDOW"


def test_window_checkpoint_covers_rework_ledger_and_current_revision_artifacts(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(REPO_ROOT / "tools"))
    mod = importlib.import_module("swe3_qualification_window")
    detail = tmp_path / "detailed-design"
    accepted = detail / "revisions/00001/detailed-design"
    pending = detail / "revisions/00002/detailed-design"
    closure = accepted / "finding-closure.json"
    save(closure, {"accepted": True, "inspected": "verified-inspection"})
    save(detail / "rework-progress.json", {"root": str(accepted.relative_to(detail))})

    def frozen(root, content):
        baseline = root / "baselines/frozen"
        baseline.mkdir(parents=True)
        name = "design.puml"
        save(baseline / "baseline.json", {"files": {name: hashlib.sha256(content).hexdigest()}})
        p = baseline / name
        p.write_bytes(content)
        return p

    product = frozen(accepted, b"independently accepted revision")
    trial = frozen(pending, b"candidate pending independent review")
    save(pending / "validated-candidate.json", {"baseline": "frozen"})
    snapshot = mod.verified_files(detail)
    assert str(closure.relative_to(detail)) in snapshot
    assert str(product.relative_to(detail)) in snapshot and str(trial.relative_to(detail)) in snapshot
    assert "rework-progress.json" in snapshot
    mod.verify_checkpoint(detail, snapshot)
    original = product.read_bytes()
    product.write_bytes(b"changed while the reservation was closed")
    with pytest.raises(ValueError, match="CHECKPOINT_CHANGED"):
        mod.verify_checkpoint(detail, snapshot)
    product.write_bytes(original)
    save(closure, {"accepted": True, "inspected": "replaced-inspection"})
    with pytest.raises(ValueError, match="CHECKPOINT_CHANGED"):
        mod.verify_checkpoint(detail, snapshot)


@pytest.mark.parametrize("lookup,after,race", [("pause", None, False), (None, "pause", True), (None, "cancel", True)])
def test_native_pause_waits_for_the_same_pending_action(tmp_path, monkeypatch, lookup, after, race):
    from forge_factory.fabro import client

    monkeypatch.syspath_prepend(str(REPO_ROOT / "tools"))
    mod = importlib.import_module("swe3_qualification_window")
    rid = "01M9JSNE526QVQD00P3CY4551M"
    monkeypatch.setattr(client, "load_token", lambda _: "qualified-fixture")
    calls = []

    class Response:
        def __init__(self, status, body):
            self.status, self.body = status, body

        def read(self):
            return json.dumps(self.body).encode()

    class Connection:
        def __init__(self, *args, **kwargs):
            pass

        def request(self, method, path, headers):
            assert path == f"/api/v1/runs/{rid}" + ("/pause" if method == "POST" else "")
            calls.append(method)

        def getresponse(self):
            if calls[-1] == "POST":
                return Response(409, {})
            pending = after if len(calls) > 1 else lookup
            return Response(200, {"id": rid, "lifecycle": {"status": {"kind": "running"}, "pending_control": pending}})

        def close(self):
            pass

    monkeypatch.setattr(mod, "HTTPConnection", Connection)
    if after == "cancel":
        with pytest.raises(ValueError, match="CONTROL_REFUSED:pause:409"):
            mod.local_control(tmp_path, {}, "pause", rid)
    else:
        mod.local_control(tmp_path, {}, "pause", rid)
    assert calls == (["GET", "POST", "GET"] if race else ["GET"])


@pytest.mark.parametrize("locks_raced", [False, True])
def test_official_reservation_can_import_the_adjacent_helper_during_the_call(tmp_path, monkeypatch, locks_raced):
    monkeypatch.syspath_prepend(str(REPO_ROOT / "tools"))
    mod = importlib.import_module("swe3_qualification_window")
    owner = tmp_path / "approved-owner"
    owner.mkdir()
    (owner / "swe3_test_owner_helper.py").write_text("value = 'owner helper loaded'\n")
    adapter = owner / "approved_window.py"
    marker = tmp_path / "receipt.txt"
    adapter.write_text(
        "from pathlib import Path\n"
        "LOCK = Path(__file__).with_suffix('.lock')\n"
        "def window_release(wid, deadline):\n"
        "    from swe3_test_owner_helper import value\n"
        f"    if {locks_raced!r}:\n"
        "        raise FileExistsError(17, 'reservation lock is held', str(LOCK))\n"
        f"    Path({str(marker)!r}).write_text(wid + ' ' + value)\n"
    )
    config = tmp_path / "config.json"
    save(config, {"lane": str(tmp_path / "lane"), "deployer": str(owner), "owner_adapter": str(adapter),
                  "owner_adapter_sha256": hashlib.sha256(adapter.read_bytes()).hexdigest(),
                  "window_id": "tim-case", "window_seconds": 21600})
    before = sys.path[:]
    monkeypatch.delitem(sys.modules, "swe3_test_owner_helper", raising=False)
    assert mod.Station(config).official("reserve") == ("OWNER_BUSY" if locks_raced else "REQUESTED")
    if not locks_raced:
        assert marker.read_text() == "tim-case owner helper loaded"
    assert sys.path == before


def test_official_retirement_preserves_capture_and_binds_the_revised_helper(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(REPO_ROOT / "tools"))
    controller = importlib.import_module("swe3_qualification_window")
    adapter = tmp_path / "approved_window.py"
    adapter.write_text(
        "from pathlib import Path\n"
        "LOCK = Path(__file__).with_suffix('.lock')\n"
        "root = Path(__file__).parent\n"
        "def bind_and_check(package, stop_dir, live, candidate, previous, target):\n"
        "    assert stop_dir != root / 'generated' and target == root / 'bound'\n"
        "    assert (stop_dir / 'capture.json').read_text() == 'verified capture'\n"
        "    assert 'OPERATIONS_INTENT_BUSY' in (stop_dir / 'stop-current123.py').read_text()\n"
        "    (root / 'bound-receipt').touch()\n"
        "def window_release(wid, deadline):\n"
        "    original = root / 'generated'\n"
        "    original.mkdir()\n"
        "    (original / 'capture.json').write_text('verified capture')\n"
        "    helper = original / 'stop-current123.py'\n"
        "    helper.write_text('import contextlib, time\\ndef stop_sequence(runtime):\\n"
        "    with runtime.retirement_locks():\\n        runtime.finish()\\n')\n"
        "    bind_and_check(None, original, {'pid': '123'}, None, None, root / 'bound')\n"
        "    assert 'OPERATIONS_INTENT_BUSY' not in helper.read_text()\n"
    )
    config = tmp_path / "config.json"
    save(config, {"lane": str(tmp_path / "line"), "deployer": str(tmp_path), "owner_adapter": str(adapter),
                  "owner_adapter_sha256": hashlib.sha256(adapter.read_bytes()).hexdigest(),
                  "window_id": "shared-reservation", "window_seconds": 21600})
    assert controller.Station(config).official("reserve") == "REQUESTED"
    assert (tmp_path / "bound-receipt").is_file()


@pytest.mark.parametrize("mode", ["transient", "expired", "post_lock_failure"])
def test_owner_retirement_retries_only_lock_acquisition_after_the_guardian_is_drained(tmp_path, monkeypatch, mode):
    import contextlib
    import runpy
    from types import SimpleNamespace

    from forge_factory.afo.durable import Refused

    monkeypatch.syspath_prepend(str(REPO_ROOT / "tools"))
    controller = importlib.import_module("swe3_qualification_window")
    source = tmp_path / "approved-tooling"
    source.mkdir()
    original = source / "stop-current123.py"
    code = (
        "import contextlib, time\n"
        "def stop_sequence(runtime):\n"
        "    runtime.stop_guardian()\n"
        "    with runtime.retirement_locks():\n"
        "        runtime.retire_provider()\n"
    )
    original.write_text(code)
    candidate = controller.retirement_lock_retry_tooling(source, 123)
    assert candidate != source and original.read_text() == code
    assert controller.retirement_lock_retry_tooling(source, 123) == candidate
    stop = runpy.run_path(str(candidate / original.name))["stop_sequence"]
    clock = [0.0]
    stop.__globals__["time"] = SimpleNamespace(CLOCK_BOOTTIME=7, clock_gettime=lambda _: clock[0],
                                                sleep=lambda seconds: clock.__setitem__(0, clock[0] + seconds))
    calls = []

    class Runtime:
        deadline = 0.5 if mode == "expired" else 10

        def stop_guardian(self):
            calls.append("guardian stopped")

        @contextlib.contextmanager
        def retirement_locks(self):
            calls.append("acquire")
            if mode == "expired" or (mode == "transient" and calls.count("acquire") == 1):
                raise Refused("OPERATIONS_INTENT_BUSY")
            yield

        def retire_provider(self):
            calls.append("provider retirement")
            if mode == "post_lock_failure":
                raise Refused("OPERATIONS_INTENT_BUSY")

    if mode == "transient":
        stop(Runtime())
        assert calls == ["guardian stopped", "acquire", "acquire", "provider retirement"]
    else:
        with pytest.raises(Refused, match="OPERATIONS_INTENT_BUSY"):
            stop(Runtime())
        assert calls.count("guardian stopped") == 1
        assert calls.count("provider retirement") == (1 if mode == "post_lock_failure" else 0)
        assert calls.count("acquire") == (1 if mode == "post_lock_failure" else 3)


@pytest.mark.parametrize("case", ["verified", "watch_pending", "rebound_receipt", "other_window", "wrong_live"])
def test_recovered_stop_latch_requires_the_exact_verified_recovery(tmp_path, monkeypatch, case):
    from types import SimpleNamespace

    monkeypatch.syspath_prepend(str(REPO_ROOT / "tools"))
    controller = importlib.import_module("swe3_qualification_window")
    old = {"commit": "a" * 40, "ref": "b" * 64, "inv": "old-guardian"}
    live = {"commit": "c" * 40, "ref": "d" * 64, "inv": "new-guardian", "pid": "321", "guard": "guard"}
    proof = tmp_path / "owner-allowance-aaaaaaaa-main-20261107" / "owned-crashed-bbbbbbbb-retirement-v1-r1"
    proof.mkdir(parents=True)
    receipt = proof / "verified-result.json"
    save(receipt, {"status": "CRASHED_GUARDIAN_STACK_QUIET_HISTORY_CONSERVED_NO_START",
                   "source": old["commit"], "old_record_sha256": old["ref"], "InvocationID": old["inv"],
                   "Intent_unchanged": True, "new_guardian_or_work_authority": False})
    state = {"stop_identity": old, "live": live,
             "recovered": {old["inv"]: {"started": True, "ok": case != "watch_pending",
                                        "target": live["commit"], "at_epoch": 10}},
             "deploys": [{"commit": live["commit"], "recovery_of": old["commit"], "pid": live["pid"],
                          "stop": hashlib.sha256(receipt.read_bytes()).hexdigest(), "at_epoch": 20}]}
    if case == "rebound_receipt":
        receipt.write_bytes(receipt.read_bytes() + b"\n")
    lock, latch = tmp_path / "lock", tmp_path / "latch"
    save(latch, {"at": "1970-01-01T00:00:01Z", "window": "another-window" if case == "other_window" else "shared-window",
                 "error": "Refused: STOP_RESULT_MISSING"})
    raw = latch.read_bytes()
    events = []
    api = SimpleNamespace(LOCK=lock, LATCH=latch, WINDOW=tmp_path / "window", Q=tmp_path, load_state=lambda: state,
                          unit_show=lambda _: {"MainPID": "0", "ActiveState": "inactive"},
                          live_identity=lambda _: {**live, **({"pid": "123"} if case == "wrong_live" else {})},
                          owner_intent_mode=lambda: "RUNNING", observer_active=lambda: True,
                          _window_tier_idle=lambda: True, line=lambda: {"paused": "0"},
                          log=lambda name, **_: events.append(name))
    assert controller.recovered_stop_latch(api, "shared-window") == (case == "verified")
    assert not lock.exists()
    if case == "verified":
        assert not latch.exists() and events == ["window_failed_stop_reconciled"]
        archive, = (tmp_path / "latch-history").glob("*.json")
        assert archive.read_bytes() == raw
    else:
        assert latch.read_bytes() == raw and not events
