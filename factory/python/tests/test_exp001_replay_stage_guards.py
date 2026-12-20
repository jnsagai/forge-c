"""EXP-001 driver review B1-B4 (2026-12-20): the launcher refuses every stage the driver gate refuses (B1), a real
stage cannot inject the authority, post or measure hooks and must run the pre-send guards (B2), the driver's
first action is `_checkout(REPO_ROOT, R_code)` (B3), and the pre-send guards are wired into `send` (B4)."""
from __future__ import annotations

import json

import pytest
from forge_factory.afo import exp001_replay as X
from forge_factory.afo.durable import Refused, immutable_json

# --- B1 -------------------------------------------------------------------------------------------------------


def test_b1_no_stage_is_enabled_and_the_launcher_refuses_each_before_anything_starts(tmp_path):
    import test_exp001_replay_launcher as TL
    from forge_factory.afo import exp001_replay_launcher as L

    assert X.ENABLED_STAGES == frozenset()
    for stage in (*X.MODEL_STAGES, "dry-run", "chain"):
        _, root = TL.private_root(tmp_path / stage)
        fake = TL.Fake(root)
        with pytest.raises(Refused) as exc:
            L.launch(root, root.parent / "code", stage, TL.cpu_profile(root), prim=fake.prim(), python="/py",
                     **TL.prepared(root))
        assert (exc.value.code, exc.value.detail) == ("EXP001_STAGE_NOT_ENABLED", stage)
        assert fake.steps == [] and not (root / "run/code.json").exists()


# --- B2 -------------------------------------------------------------------------------------------------------


def _ctx(tmp_path, **kw):
    return X.SendContext(root=tmp_path, workers=None, client=None, manifest_sha256="0" * 64, lifetime=1,
                         current_instance=lambda: {}, **kw)


def test_b2_a_real_stage_cannot_inject_hooks_and_needs_the_guard(tmp_path, monkeypatch):
    _ctx(tmp_path, authority=lambda: None, post=object(), measure=object())  # tests and the dry run may
    monkeypatch.setattr(X, "_STAGE_ACTIVE", True)
    for hook in ("authority", "post", "measure"):
        with pytest.raises(Refused) as exc:
            _ctx(tmp_path, guard=object(), **{hook: object()})
        assert exc.value.code == "REPLAY_INJECTION_REFUSED"
    with pytest.raises(Refused) as exc:
        _ctx(tmp_path)
    assert exc.value.code == "REPLAY_GUARD_REQUIRED"
    assert _ctx(tmp_path, guard=object()).authority is None


def test_b2_the_stage_flag_is_set_while_a_model_stage_runs_and_cleared_after(tmp_path):
    root = tmp_path / "m0"
    immutable_json(root / "run/code.json", {"commit": "b" * 40})
    seen = []
    with pytest.raises(SystemExit, match="EXP001_STAGE_NOT_ENABLED:m0"):
        X.main(["m0", "--root", str(root)], checkout=lambda source, commit: seen.append(X._STAGE_ACTIVE))
    assert seen == [True] and X._STAGE_ACTIVE is False


# --- B3 -------------------------------------------------------------------------------------------------------


def test_b3_the_checkout_runs_first_and_refuses_before_the_gate(tmp_path):
    from forge_factory.afo import private_prepared_launch as ppl

    root = tmp_path / "r"
    root.mkdir()
    with pytest.raises(SystemExit) as exc:  # no R_code record from the launcher
        X.main(["stage-a", "--root", str(root)])
    assert str(exc.value).startswith("PRODUCTION_READ_REFUSED") and "NOT_ENABLED" not in str(exc.value)
    immutable_json(root / "run/code.json", {"commit": "not-a-commit"})
    with pytest.raises(SystemExit, match="REPLAY_CODE_RECORD_INVALID:stage-a"):
        X.main(["stage-a", "--root", str(root)])
    other = tmp_path / "s"
    immutable_json(other / "run/code.json", {"commit": "c" * 40})
    calls = []
    with pytest.raises(SystemExit) as exc:  # the real `_checkout`: this test process is not a driver
        X.main(["stage-a", "--root", str(other)], checkout=lambda source, commit: calls.append(
            (source, commit)) or ppl._checkout(source, commit))
    assert calls == [(ppl.REPO_ROOT, "c" * 40)]
    assert str(exc.value) == "PRIVATE_PREPARED_INPUT_CHANGED:stage-a"


def test_b3_the_launcher_records_r_code_for_the_driver(tmp_path):
    import subprocess

    import test_exp001_replay_launcher as TL

    _, root = TL.private_root(tmp_path)
    assert TL.launch(root, TL.Fake(root))["state"] == "COMPLETE"
    head = subprocess.run(["git", "-C", str(root.parent / "code"), "rev-parse", "HEAD"], capture_output=True,
                          text=True, check=True).stdout.strip()
    assert json.loads((root / "run/code.json").read_bytes()) == {"commit": head}
    assert (root / "run/code.json").stat().st_mode & 0o777 == 0o400


@pytest.fixture
def stage_a_enabled(monkeypatch):
    monkeypatch.setattr(X, "ENABLED_STAGES", frozenset({"stage-a"}))


test_b3_the_launcher_records_r_code_for_the_driver = pytest.mark.usefixtures("stage_a_enabled")(
    test_b3_the_launcher_records_r_code_for_the_driver)
