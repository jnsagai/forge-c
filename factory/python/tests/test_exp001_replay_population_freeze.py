"""Model-free coverage for the sealed EXP-001 population freeze."""
import hashlib
import json
from datetime import datetime, timezone

import pytest

from forge_factory.afo import exp001_replay as X
from forge_factory.afo.durable import Refused, canonical, digest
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
