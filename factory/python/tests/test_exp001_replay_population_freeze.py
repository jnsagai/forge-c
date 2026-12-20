"""Model-free coverage for the sealed EXP-001 population freeze."""
import hashlib
import json
from datetime import datetime, timedelta, timezone

import pytest

from forge_factory.afo import exp001_replay as X
from forge_factory.afo.durable import Refused, canonical, digest, immutable_json
from forge_factory.lrtx.swe2_acceptance import identity


ORDER = "WO-FIXTURE-24"
CUTOFF = "2026-12-19T20:28:03.410510Z"
AFTER = "2026-12-19T20:28:03.410511Z"
BEFORE = "2026-12-19T20:28:03.410509Z"
START = datetime(2026, 12, 20, tzinfo=timezone.utc)
VARIANT = "a" * 64


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value))
    return path


def sources(tmp_path, state="BLOCKED", at=CUTOFF):
    production = tmp_path / "production"
    detail = production / "workorders" / ORDER / "detailed-design"
    captures = production / "model-exchanges/structured" / ORDER / "SWE.3"
    status = write(detail / "status.json", {"work_order": ORDER, "state": state, "at": at})
    return production, detail, captures, status


def test_freeze_historical_cutoff_and_exact_bytes(tmp_path):
    production, detail, captures, status = sources(tmp_path)
    root = tmp_path / "private"
    original = write(captures / "before.json", {"at": BEFORE, "role": "swe3-author"})
    original_bytes = original.read_bytes()
    write(captures / "after.json", {"at": AFTER})
    (captures / "unplaceable.json").write_text("bad")
    notes = detail / "tasks/propose-uspec-unit"
    write(notes / "a.visit-1.json", {"at": CUTOFF, "result": "VALID"})
    write(notes / "b.visit-2.json", {"at": AFTER, "result": "VALID"})
    task = "inspect-USPEC-A-01-01001-1"
    key = "b" * 64
    receipt = {"task": task, "role": "swe3-inspector", "key": key, "at": CUTOFF, "answer": {}}
    receipt_path = write(detail / "tasks" / task / (key + ".json"),
                         {**receipt, "receipt_sha256": identity(receipt)})
    result = X.freeze_population_inputs(root, [ORDER], production, ORDER, VARIANT, now=START)
    assert result["t0"] == CUTOFF
    assert result["t0_source"] == "TERMINAL_ORDER"
    entries = result["entries"][ORDER]
    assert [row["file"] for row in entries["captures"]] == ["before.json", "unplaceable.json"]
    assert len(entries["notes"]) == len(entries["inspection_receipts"]) == 1
    assert X.frozen_object(root, entries["inspection_receipts"][0]["sha256"]) == receipt_path.read_bytes()
    original.write_text("changed")
    status.unlink()
    receipt_path.unlink()
    assert X.freeze_population_inputs(root, [ORDER], production, ORDER, VARIANT, now=START) == result
    held, frozen_notes = X.frozen_order_inputs(root, ORDER, CUTOFF, result["seal"])
    assert held == [("before.json", original_bytes), ("unplaceable.json", b"bad")]
    assert len(frozen_notes["propose-uspec-unit"]) == 1
    with pytest.raises(Refused, match="POPULATION_FREEZE_BINDING_CHANGED"):
        X.frozen_order_inputs(root, ORDER, CUTOFF, "c" * 64)
    with pytest.raises(Refused, match="POPULATION_FREEZE_BINDING_CHANGED"):
        X.freeze_population_inputs(root, [ORDER], production, ORDER, "d" * 64, now=START)
    object_path = root / "frozen-inputs/objects" / hashlib.sha256(original_bytes).hexdigest()
    object_path.chmod(0o600)
    object_path.write_bytes(b"corrupted")
    with pytest.raises(Refused, match="POPULATION_OBJECT_CHANGED"):
        X.frozen_order_inputs(root, ORDER, CUTOFF, result["seal"])


@pytest.mark.parametrize("nonterminal", ["RUNNING", "QUEUED"])
def test_freeze_running_order_uses_start_and_checks_manifest(tmp_path, nonterminal):
    production, _, _, _ = sources(tmp_path, nonterminal)
    root = tmp_path / "private"
    result = X.freeze_population_inputs(root, [ORDER], production, ORDER, VARIANT, now=START)
    assert result["t0"] == "2026-12-20T00:00:00Z"
    assert result["t0_source"] == "SEALING_START"
    manifest = root / "frozen-inputs/manifest.json"
    manifest.chmod(0o600)
    altered = {key: value for key, value in result.items() if key != "seal"}
    altered["t0_source"] = "TERMINAL_ORDER"
    altered["seal"] = digest(altered)
    manifest.write_bytes(canonical(altered))
    manifest.chmod(0o400)
    with pytest.raises(Refused, match="POPULATION_FREEZE_BINDING_CHANGED"):
        X.read_frozen_manifest(root)


def test_freeze_refuses_mismatched_cutoff_and_bad_receipt(tmp_path):
    production, detail, _, _ = sources(tmp_path)
    root = tmp_path / "private"
    with pytest.raises(Refused, match="POPULATION_CUTOFF_MISMATCH"):
        X.freeze_population_inputs(root, [ORDER], production, ORDER, VARIANT, now=START,
                                   configured_t0=AFTER)
    task = "inspect-USPEC-A-01-01001-1"
    key = "b" * 64
    write(detail / "tasks" / task / (key + ".json"),
          {"task": task, "role": "swe3-inspector", "at": CUTOFF, "key": key,
           "receipt_sha256": "c" * 64})
    with pytest.raises(Refused, match="POPULATION_INSPECTION_RECEIPT_INVALID"):
        X.freeze_population_inputs(root, [ORDER], production, ORDER, VARIANT, now=START)
    assert not (root / "frozen-inputs/manifest.json").exists()



@pytest.mark.parametrize("terminal", ["PASS_WITH_OPEN_FINDINGS", "QUALIFICATION_COMPLETE"])
def test_freeze_native_terminal_status(tmp_path, terminal):
    production, _, _, _ = sources(tmp_path, terminal)
    result = X.freeze_population_inputs(tmp_path/"private", [ORDER], production, ORDER, VARIANT, now=START)
    assert result["t0"] == CUTOFF


def test_interrupted_freeze_cannot_reread(tmp_path, monkeypatch):
    production, _, captures, _ = sources(tmp_path, "RUNNING")
    root = tmp_path / "private"
    write(captures / "before.json", {"at": BEFORE})
    def fail(_folder):
        assert (root / "frozen-inputs/attempt.json").is_file()
        raise RuntimeError("interrupted before acquisition")
    monkeypatch.setattr(X, "read_captures", fail)
    with pytest.raises(RuntimeError, match="interrupted"):
        X.freeze_population_inputs(root, [ORDER], production, ORDER, VARIANT, now=START)
    with pytest.raises(Refused, match="POPULATION_FREEZE_INCOMPLETE"):
        X.freeze_population_inputs(root, [ORDER], production, ORDER, VARIANT, now=START)


def test_freeze_rejects_late_variant_before_population_read(tmp_path, monkeypatch):
    production, _, _, _ = sources(tmp_path)
    root = tmp_path / "private"
    record = {"approval": {"date": "2026-12-20"},
              "rv_recipe": {"author_and_committer_date": "2026-12-20T02:00:00+00:00"}}
    def forbidden(*args):
        pytest.fail("late registration must refuse before population read")
    monkeypatch.setattr(X, "read_captures", forbidden)
    with pytest.raises(Refused, match="P0_PREREGISTRATION_AFTER_CUTOFF"):
        X.freeze_population_inputs(root, [ORDER], production, ORDER, VARIANT, now=START,
                                   variant_record=record)
    assert not (root/"frozen-inputs").exists()
    monkeypatch.setattr(X, "_STAGE_ACTIVE", True)
    with pytest.raises(Refused, match="REPLAY_INJECTION_REFUSED"):
        X.freeze_population_inputs(root, [ORDER], production, ORDER, VARIANT, now=START,
                                   variant_record=record)
    with pytest.raises(Refused, match="P0_PREREGISTRATION_AFTER_CUTOFF"):
        X.freeze_population_inputs(root, [ORDER], production, ORDER, VARIANT, variant_record=record)


def test_freeze_verifies_missing_status_on_resume(tmp_path):
    production, _, _, _ = sources(tmp_path)
    root = tmp_path / "private"
    result = X.freeze_population_inputs(root, [ORDER], production, ORDER, VARIANT, now=START)
    (root/"frozen-inputs/objects"/result["status_sha256"]).unlink()
    with pytest.raises(Refused, match="PRODUCTION_READ_REFUSED"):
        X.freeze_population_inputs(root, [ORDER], production, ORDER, VARIANT, now=START)


def test_active_m0_seals_population_before_load_and_reuses_it(tmp_path, monkeypatch):
    import asyncio
    from contextlib import asynccontextmanager

    production, detail, captures, status = sources(tmp_path)
    root = tmp_path / "private"
    capture = X.synthetic_capture("HAL_FAKE_First")
    capture["at"] = BEFORE
    original = write(captures / "before.json", capture)
    write(detail / "tasks" / capture["task"] / "x.visit-1.json",
          {"at": BEFORE, "packet": capture["input_hash"], "result": "VALID", "issues": []})
    events = []
    actual_read_captures = X.read_captures
    record = {"approval": {"date": "2026-12-17"},
              "rv_recipe": {"author_and_committer_date": "2026-12-18T02:00:00+00:00"}}

    class Workers:
        processes = {}
        instance = {}

        @asynccontextmanager
        async def running(self):
            assert (root / "frozen-inputs/manifest.json").is_file()
            events.append("load")
            yield

    class Guard:
        def __init__(self, *args, **kwargs):
            self.monitor = None
            self.proc = tmp_path
            self.cgroup = None

        def pre_start(self):
            events.append("preflight")

        def memory_events(self):
            return {}

        def _record(self, *args):
            pass

        def check(self, **kwargs):
            events.append("paced")
            return []

    def resolve(*args, **kwargs):
        assert "paced" in events
        events.append("resolve")
        raise Refused("BUNDLE_UNREBUILDABLE", "fixture broken chain")

    def read(*args):
        assert "paced" in events and "load" not in events
        events.append("acquire")
        return actual_read_captures(*args)

    async def lifetime(*args):
        events.append("post-load")

    monkeypatch.setattr(X, "_STAGE_ACTIVE", True)
    monkeypatch.setattr(X, "replay_workers", lambda root: Workers())
    monkeypatch.setattr(X, "replay_clients", lambda workers: None)
    monkeypatch.setattr(X, "approved_variant_record", lambda *args: record)
    monkeypatch.setattr(X, "bind_replay_interpreters", lambda *args, **kwargs: {})
    monkeypatch.setattr(X, "unit_cgroup", lambda: tmp_path)
    monkeypatch.setattr(X, "PreSendGuard", Guard)
    monkeypatch.setattr(X, "start_lifetime", lifetime)
    monkeypatch.setattr(X, "resolve_revision", resolve)
    monkeypatch.setattr(X, "read_captures", read)
    config = {"state": str(production), "lane": str(tmp_path), "orders": [ORDER],
              "preseal_order": ORDER, "t0": CUTOFF, "variants": {ORDER: ["/fixture", "a" * 40]},
              "variant_record": "/fixture/record.json", "variant_record_sha256": VARIANT,
              "variant_appendix": "/fixture/appendix.md", "rp_py": "/fixture/python"}
    asyncio.run(X._m0_async(root, 1, config))
    frozen = X.read_frozen_manifest(root)
    m0 = json.loads((root / "m0" / f"{ORDER}.json").read_bytes())
    assert events.index("preflight") < events.index("paced") < events.index("resolve")
    assert events.index("acquire") < events.index("load") < events.index("post-load")
    assert m0["population_freeze_seal"] == frozen["seal"]
    assert len(m0["population"]) == 1
    original.unlink()
    status.unlink()
    events.clear()

    def forbidden(*args):
        pytest.fail("active resume must not reacquire production population")

    monkeypatch.setattr(X, "read_captures", forbidden)
    asyncio.run(X._m0_async(root, 2, config))
    assert X.read_frozen_manifest(root) == frozen
    assert json.loads((root / "m0" / f"{ORDER}.json").read_bytes()) == m0


def retrospective_fixture(tmp_path):
    from pathlib import Path

    root, production = tmp_path / "private", tmp_path / "production"
    repo = Path(X.__file__).resolve().parents[4]
    evidence = repo / "evidence/egm-hierarchical-mape-k/exp001-replay/retrospective-review.json"
    review = json.loads(evidence.read_bytes())
    registration = {
        "schema": X.RETROSPECTIVE_REGISTRATION_SCHEMA, "mode": "RETROSPECTIVE",
        "registered_at": "2026-12-20T03:00:00Z",
        "protocol_sha256": review["protocol_sha256"], "owner_approval_ref": review["approval_ref"],
        "independent_review_sha256": hashlib.sha256(evidence.read_bytes()).hexdigest(),
        **review["approved_cohort"],
    }
    registration["seal"] = digest(registration)
    immutable_json(root / "run/retrospective-registration.json", registration)
    assert X.approved_retrospective_registration(root, digest(registration)) == registration
    for order, expected in registration["cutoffs"].items():
        detail = production / "workorders" / order / "detailed-design"
        captures = production / "model-exchanges/structured" / order / "SWE.3"
        write(detail / "status.json", {"work_order": order, **expected})
        capture = X.synthetic_capture("HAL_FAKE_First")
        capture.update(work_order=order, phase="SWE.3", at=expected["at"])
        write(captures / "boundary.json", capture)
        after = (X.required_cutoff(expected["at"]) + timedelta(microseconds=1)).isoformat().replace("+00:00", "Z")
        write(captures / "after.json", {**capture, "at": after})
        key = "c" * 64
        write(detail / "tasks" / capture["task"] / f"{key}.visit-1.json",
              {"task": capture["task"], "role": "swe3-author", "key": key, "attempt": 1,
               "at": expected["at"], "packet": capture["input_hash"], "result": "VALID", "issues": []})
    return root, production, registration


def test_retrospective_per_order_cutoffs_and_resume(tmp_path, monkeypatch):
    root, production, registration = retrospective_fixture(tmp_path)
    orders = registration["orders"]
    variant = registration["variant_record_sha256"]
    started = datetime(2026, 12, 20, 4, tzinfo=timezone.utc)
    result = X.freeze_population_inputs(root, orders, production, orders[0], variant,
                                       registration=registration, now=started)
    assert result["schema"] == "forge-c/exp001-population-freeze/2"
    assert result["historical_cutoffs"] == registration["cutoffs"]
    assert result["registration_sha256"] == digest(registration)
    for order in orders:
        assert [row["file"] for row in result["entries"][order]["captures"]] == ["boundary.json"]
        cutoff = registration["cutoffs"][order]["at"]
        captures, notes = X.frozen_order_inputs(root, order, cutoff, result["seal"])
        assert X.population(captures, notes, cutoff, expected_order=order)[0]["code"] == "ELIGIBLE"
    with pytest.raises(Refused, match="POPULATION_FREEZE_BINDING_CHANGED"):
        X.frozen_order_inputs(root, orders[1], registration["cutoffs"][orders[0]]["at"], result["seal"])
    with pytest.raises(Refused, match="POPULATION_FREEZE_BINDING_CHANGED"):
        X.freeze_population_inputs(root, orders, production, orders[0], variant, now=started)
    def forbidden(*args):
        pytest.fail("completed retrospective population must not reread")
    monkeypatch.setattr(X, "read_captures", forbidden)
    assert X.freeze_population_inputs(root, orders, production, orders[0], variant,
                                      registration=registration, now=started) == result


@pytest.mark.parametrize("failure", ["late", "nonterminal", "wrong-order", "wrong-cutoff", "wrong-note",
                                     "equivalent-time", "redirected-note"])
def test_retrospective_refuses_inconsistent_evidence(tmp_path, failure):
    root, production, registration = retrospective_fixture(tmp_path)
    orders = registration["orders"]
    order = orders[1]
    expected = registration["cutoffs"][order]
    detail = production / "workorders" / order / "detailed-design"
    captures = production / "model-exchanges/structured" / order / "SWE.3"
    started = datetime(2026, 12, 20, 4, tzinfo=timezone.utc)
    if failure == "late":
        started = X.required_cutoff(registration["registered_at"])
    elif failure == "nonterminal":
        write(detail / "status.json", {"work_order": order, **expected, "state": "RUNNING"})
    elif failure == "wrong-cutoff":
        write(detail / "status.json", {"work_order": order, **expected, "at": "2026-12-20T03:00:00Z"})
    elif failure == "equivalent-time":
        first = orders[0]
        first_expected = registration["cutoffs"][first]
        alternate = first_expected["at"].replace("410510Z", "41051Z")
        assert alternate != first_expected["at"]
        assert X.required_cutoff(alternate) == X.required_cutoff(first_expected["at"])
        write(production / "workorders" / first / "detailed-design/status.json",
              {"work_order": first, **first_expected, "at": alternate})
    elif failure == "redirected-note":
        task = next((detail / "tasks").iterdir())
        for path in task.iterdir():
            path.unlink()
        task.rmdir()
        source = production / "workorders" / orders[0] / "detailed-design/tasks" / task.name
        task.symlink_to(source, target_is_directory=True)
    elif failure == "wrong-order":
        path = captures / "boundary.json"
        write(path, {**json.loads(path.read_bytes()), "work_order": orders[0]})
    elif failure == "wrong-note":
        path = next((detail / "tasks").glob("*/**/*.visit-*.json"))
        write(path, {**json.loads(path.read_bytes()), "task": "propose-uspec-other"})
    with pytest.raises(Refused):
        X.freeze_population_inputs(root, orders, production, orders[0], registration["variant_record_sha256"],
                                   registration=registration, now=started)
    assert not (root / "frozen-inputs/manifest.json").exists()


def test_retrospective_registration_rejects_hash_and_mutable_file(tmp_path):
    root, _, registration = retrospective_fixture(tmp_path)
    with pytest.raises(Refused, match="RETROSPECTIVE_REGISTRATION_INVALID"):
        X.approved_retrospective_registration(root, "b" * 64)
    (root / "run/retrospective-registration.json").chmod(0o600)
    with pytest.raises(Refused, match="POPULATION_OBJECT_CHANGED"):
        X.approved_retrospective_registration(root, digest(registration))


def test_active_retrospective_m0_dispatches_order_cutoffs(tmp_path, monkeypatch):
    import asyncio
    from contextlib import asynccontextmanager

    root, production, registration = retrospective_fixture(tmp_path)
    orders = registration["orders"]

    class Workers:
        processes = {}
        instance = {}

        @asynccontextmanager
        async def running(self):
            assert (root / "frozen-inputs/manifest.json").is_file()
            yield

    class Guard:
        def __init__(self, *args, **kwargs):
            self.monitor = None
            self.proc = tmp_path
            self.cgroup = None

        def pre_start(self):
            pass

        def check(self, **kwargs):
            return []

        def memory_events(self):
            return {}

        def _record(self, *args):
            pass

    async def lifetime(*args):
        pass

    def broken(*args, **kwargs):
        raise Refused("BUNDLE_UNREBUILDABLE", "fixture broken chain")

    monkeypatch.setattr(X, "_STAGE_ACTIVE", True)
    monkeypatch.setattr(X, "replay_workers", lambda root: Workers())
    monkeypatch.setattr(X, "replay_clients", lambda workers: None)
    monkeypatch.setattr(X, "approved_variant_record", lambda *args: {
        "approval": {"date": "2026-12-20", "appendix_sha256": registration["appendix_sha256"]},
        "rv_recipe": {"author_and_committer_date": "2026-12-20T02:00:00+00:00"}})
    monkeypatch.setattr(X, "bind_replay_interpreters", lambda *args, **kwargs: {})
    monkeypatch.setattr(X, "unit_cgroup", lambda: tmp_path)
    monkeypatch.setattr(X, "PreSendGuard", Guard)
    monkeypatch.setattr(X, "start_lifetime", lifetime)
    monkeypatch.setattr(X, "resolve_revision", broken)
    bindings = []

    def verify(record, order, repo, baseline, candidate, **kwargs):
        assert not (root / "frozen-inputs/attempt.json").exists()
        assert {"rp": baseline, "rv": candidate} == registration["revisions"][order]
        assert kwargs["registration"] == registration
        bindings.append(order)

    monkeypatch.setattr(X, "verify_variant_binding", verify)
    config = {"state": str(production), "lane": str(tmp_path), "orders": orders,
              "preseal_order": orders[0], "mode": "RETROSPECTIVE",
              "retrospective_registration_sha256": digest(registration),
              "variants": {order: ["/fixture", registration["revisions"][order]["rv"]] for order in orders},
              "variant_record": "/fixture/record.json", "variant_record_sha256": registration["variant_record_sha256"],
              "variant_appendix": "/fixture/appendix.md", "rp_py": "/fixture/python"}
    asyncio.run(X._m0_async(root, 1, config))
    assert bindings == orders
    for order in orders:
        m0 = json.loads((root / "m0" / f"{order}.json").read_bytes())
        assert m0["t0"] == registration["cutoffs"][order]["at"]
        assert m0["registration_sha256"] == digest(registration)
        assert m0["population_freeze_seal"] == X.read_frozen_manifest(root)["seal"]
        assert len(m0["population"]) == 1

def test_retrospective_interrupted_attempt_is_retained(tmp_path, monkeypatch):
    root, production, registration = retrospective_fixture(tmp_path)
    orders = registration["orders"]
    started = datetime(2026, 12, 20, 4, tzinfo=timezone.utc)

    def interrupted(*args):
        assert (root / "frozen-inputs/attempt.json").is_file()
        raise RuntimeError("interrupted")

    monkeypatch.setattr(X, "read_captures", interrupted)
    with pytest.raises(RuntimeError, match="interrupted"):
        X.freeze_population_inputs(root, orders, production, orders[0], registration["variant_record_sha256"],
                                   registration=registration, now=started)
    with pytest.raises(Refused, match="POPULATION_FREEZE_INCOMPLETE"):
        X.freeze_population_inputs(root, orders, production, orders[0], registration["variant_record_sha256"],
                                   registration=registration, now=started)

def test_retrospective_rejects_resealed_incomplete_attempt(tmp_path):
    root, production, registration = retrospective_fixture(tmp_path)
    orders = registration["orders"]
    started = datetime(2026, 12, 20, 4, tzinfo=timezone.utc)
    result = X.freeze_population_inputs(root, orders, production, orders[0], registration["variant_record_sha256"],
                                       registration=registration, now=started)
    attempt_path = root / "frozen-inputs/attempt.json"
    manifest_path = root / "frozen-inputs/manifest.json"
    attempt = json.loads(attempt_path.read_bytes())
    del attempt["freeze_started"]
    del attempt["seal"]
    attempt["seal"] = digest(attempt)
    result["attempt_seal"] = attempt["seal"]
    del result["seal"]
    result["seal"] = digest(result)
    for path, value in ((attempt_path, attempt), (manifest_path, result)):
        path.chmod(0o600)
        path.write_bytes(canonical(value))
        path.chmod(0o400)
    with pytest.raises(Refused, match="POPULATION_FREEZE_BINDING_CHANGED"):
        X.read_frozen_manifest(root)
