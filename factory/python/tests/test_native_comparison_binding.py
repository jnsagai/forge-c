"""Deterministic C1 correspondence tests using native CRE records and real Git objects."""

import copy
import json
import sqlite3
import subprocess

import pytest

from forge_factory.common import canonical_json, sha256_bytes, utc_now
from forge_factory.lrtx import self_optimize as M
from forge_factory.reliability.promotion import tree_sha256
from forge_factory.reliability.store import CREStore


ERROR = "NATIVE_COMPARISON_BINDING_INVALID"


def git(repo, *args):
    return subprocess.run(["git", "-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid", *args],
                          cwd=repo, check=True, capture_output=True, text=True).stdout.strip()


def seal(record):
    body = {key: value for key, value in record.items() if key != "sha256"}
    return {**body, "sha256": sha256_bytes(canonical_json(body))}


@pytest.fixture
def evidence(tmp_path):
    repo = tmp_path / "repository"
    repo.mkdir()
    git(repo, "init", "-q")
    source = repo / "instructions.txt"
    source.write_text("Baseline instruction\n")
    git(repo, "add", "instructions.txt")
    git(repo, "commit", "-qm", "Baseline")
    baseline = git(repo, "rev-parse", "HEAD")
    source.write_text("Candidate instruction\n")
    git(repo, "commit", "-qam", "Candidate")
    candidate = git(repo, "rev-parse", "HEAD")
    baseline_tree, candidate_tree = tree_sha256(baseline, repo), tree_sha256(candidate, repo)
    cre = CREStore(tmp_path / "cre.sqlite3")
    record = {
        "schema_version": "1.0", "decision_id": "pd-fixture", "candidate_sha256": candidate_tree,
        "baseline_sha256": baseline_tree, "policy_sha256": "a" * 64, "benchmark_sha256": "b" * 64,
        "decision": "ELIGIBLE_FOR_OFFLINE_REVIEW", "evaluator_id": "cre-promotion-runner",
        "evaluator_kind": "INDEPENDENT_DETERMINISTIC_RUNNER", "evaluated_at": utc_now(),
        "hard_gates": [{"name": "protected_files", "result": "PASS", "evidence_refs": ["fixture"]}],
        "reasons": ["Synthetic identity fixture"], "allowed_auto_deployment": False,
    }
    comparison = seal({
        "schema": "forge-c/improvement-comparison/1", "scope": "matched-live-runs",
        "baseline_order": "WO-base", "candidate_order": "WO-candidate", "candidate_runtime": "c" * 64,
        "acceptance_policy": "d" * 64, "paired_inputs": "e" * 64, "experiment": "f" * 64,
        "baseline_evidence": "1" * 64, "candidate_evidence": "2" * 64, "paired_items": 4,
        "measures": [
            {"name": "false-accepts", "unit": "items", "objective": "quality", "better": "lower",
             "baseline": 0, "candidate": 0, "minimum_improvement": 1},
            {"name": "elapsed", "unit": "seconds", "objective": "speed", "better": "lower",
             "baseline": 10, "candidate": 7, "minimum_improvement": 1},
        ],
    })
    scope = {"baseline_revision": baseline, "candidate_revision": candidate,
             "baseline_tree_sha256": baseline_tree, "candidate_tree_sha256": candidate_tree,
             "promotion_id": record["decision_id"], "promotion_record_sha256": sha256_bytes(canonical_json(record)),
             "cre_policy_sha256": record["policy_sha256"], "comparison_sha256": comparison["sha256"],
             **{key: comparison[key] for key in ("baseline_order", "candidate_order", "candidate_runtime", "acceptance_policy",
                                                "paired_inputs", "experiment", "baseline_evidence", "candidate_evidence", "paired_items")}}
    return repo, cre, scope, record, comparison


def insert(evidence, *, record=None, raw=None, text_cast=False, **columns):
    _, cre, scope, native, _ = evidence
    native = native if record is None else record
    raw = canonical_json(native).decode() if raw is None else raw
    values = {"decision_id": native["decision_id"], "candidate": scope["candidate_revision"],
              "baseline": scope["baseline_revision"], "decision": native["decision"], "record": raw,
              "evaluated_at": native["evaluated_at"]}
    values.update(columns)
    with cre.conn() as db:
        statement = ("INSERT INTO cre_promotion_decisions VALUES (?,?,?,?,CAST(? AS TEXT),?)" if text_cast else
                     "INSERT INTO cre_promotion_decisions VALUES (?,?,?,?,?,?)")
        db.execute(statement, tuple(values.values()))


def verify(evidence, *, scope=None, raw=None, cre_db=None):
    repo, cre, expected, _, comparison = evidence
    return M.verify_native_comparison_binding(repo, cre.path if cre_db is None else cre_db,
                                              expected if scope is None else scope,
                                              canonical_json(comparison) if raw is None else raw)


def refuse(evidence, **kwargs):
    with pytest.raises(ValueError, match=f"^{ERROR}$") as exc:
        verify(evidence, **kwargs)
    assert exc.value.__suppress_context__


def test_exact_repeatable_read_only_binding(evidence):
    repo, cre, scope, _, comparison = evidence
    insert(evidence)
    before = cre.path.read_bytes(), git(repo, "rev-parse", "HEAD"), git(repo, "status", "--porcelain"), scope.copy()
    result = verify(evidence)
    assert result == verify(evidence)
    assert set(result) == {"status", "promotion", "comparison", "production_authorized"}
    assert result["status"] == "TRACE_ONLY" and result["production_authorized"] is False
    assert result["promotion"]["candidate_revision"] == scope["candidate_revision"]
    assert result["promotion"]["record_sha256"] == scope["promotion_record_sha256"]
    assert result["comparison"]["evidence"] == comparison["sha256"] and result["comparison"]["demonstrated"] is True
    assert (cre.path.read_bytes(), git(repo, "rev-parse", "HEAD"), git(repo, "status", "--porcelain"), scope) == before


@pytest.mark.parametrize("decision,quality_regression", [("REJECTED", False), ("INCONCLUSIVE", False),
                                                        ("ELIGIBLE_FOR_OFFLINE_REVIEW", True)])
def test_independent_outcomes_retained(evidence, decision, quality_regression):
    _, _, scope, record, comparison = evidence
    record["decision"] = decision
    if quality_regression:
        comparison["measures"][0]["candidate"] = 1
    comparison = seal(comparison)
    scope.update(promotion_record_sha256=sha256_bytes(canonical_json(record)), comparison_sha256=comparison["sha256"])
    insert(evidence, record=record)
    result = verify(evidence, raw=canonical_json(comparison))
    assert result["promotion"]["decision"] == decision
    assert result["comparison"]["demonstrated"] is not quality_regression
    assert result["comparison"]["quality_regressions"] == (["false-accepts"] if quality_regression else [])
    assert result["production_authorized"] is False


def test_matched_comparison_without_a_gain_remains_undemonstrated(evidence):
    insert(evidence)
    comparison = copy.deepcopy(evidence[4])
    comparison["measures"][1]["candidate"] = comparison["measures"][1]["baseline"]
    comparison = seal(comparison)
    scope = {**evidence[2], "comparison_sha256": comparison["sha256"]}
    outcome = verify(evidence, scope=scope, raw=canonical_json(comparison))
    assert outcome["comparison"]["demonstrated"] is False and outcome["production_authorized"] is False


@pytest.mark.parametrize("key", ["experiment", "candidate_runtime", "acceptance_policy", "paired_inputs", "baseline_evidence",
                                 "candidate_evidence", "paired_items", "comparison_sha256", "cre_policy_sha256",
                                 "promotion_record_sha256", "promotion_id", "baseline_order", "candidate_order"])
def test_independent_scope_pin_mismatch(evidence, key):
    insert(evidence)
    scope = evidence[2].copy()
    scope[key] = 5 if key == "paired_items" else "WO-foreign" if key.endswith("order") or key == "promotion_id" else "9" * 64
    refuse(evidence, scope=scope)


@pytest.mark.parametrize("mutate", [lambda s: s.pop("experiment"), lambda s: s.update(extra=True),
                                    lambda s: s.update(paired_items=True), lambda s: s.update(promotion_id="p" * 107),
                                    lambda s: s.update(candidate_revision=s["baseline_revision"]),
                                    lambda s: s.update(candidate_tree_sha256=s["baseline_tree_sha256"]),
                                    lambda s: s.update(candidate_order=s["baseline_order"]),
                                    lambda s: s.update(candidate_revision="HEAD"), lambda s: s.update(paired_items=0)])
def test_malformed_scope_refused(evidence, mutate):
    insert(evidence)
    scope = evidence[2].copy()
    mutate(scope)
    refuse(evidence, scope=scope)


def test_promotion_id_bound_checked_before_ledger_access(evidence, monkeypatch):
    def forbidden(*args, **kwargs):
        raise AssertionError("Invalid promotion ID reached the CRE ledger")

    monkeypatch.setattr(M, "_cre_snapshot", forbidden)
    refuse(evidence, scope={**evidence[2], "promotion_id": "p" * 107})


def test_same_tree_alternate_commit_and_swapped_revisions_refused(evidence):
    repo, _, scope, _, _ = evidence
    git(repo, "commit", "--allow-empty", "-qm", "Alternate commit")
    alternate = git(repo, "rev-parse", "HEAD")
    assert alternate != scope["candidate_revision"] and tree_sha256(alternate, repo) == scope["candidate_tree_sha256"]
    insert(evidence, candidate=alternate)
    refuse(evidence)
    swapped = {**scope, "baseline_revision": scope["candidate_revision"], "candidate_revision": scope["baseline_revision"],
               "baseline_tree_sha256": scope["candidate_tree_sha256"], "candidate_tree_sha256": scope["baseline_tree_sha256"]}
    refuse(evidence, scope=swapped)


def test_ledger_and_scope_coherently_asserting_false_tree_are_refused(evidence):
    _, _, scope, record, _ = evidence
    record["candidate_sha256"] = "8" * 64
    scope.update(candidate_tree_sha256=record["candidate_sha256"], promotion_record_sha256=sha256_bytes(canonical_json(record)))
    insert(evidence, record=record)
    refuse(evidence)


def test_missing_commit_ledger_or_decision_refused(evidence, tmp_path):
    refuse(evidence)
    missing = tmp_path / "missing.db"
    refuse(evidence, cre_db=missing)
    assert not missing.exists()
    insert(evidence)
    refuse(evidence, scope={**evidence[2], "candidate_revision": "0" * 40})


@pytest.mark.parametrize("case", ["projection", "schema", "duplicate", "noncanonical", "oversized", "invalid_utf8", "blob", "numeric"])
def test_native_cre_record_validation_independent_of_pin(evidence, case):
    _, _, scope, record, _ = evidence
    if case == "schema":
        record["allowed_auto_deployment"] = True
    if case == "oversized":
        record["reasons"] = ["x" * 65536]
    scope["promotion_record_sha256"] = sha256_bytes(canonical_json(record))
    raw = canonical_json(record).decode()
    if case == "duplicate":
        raw = '{"decision":"REJECTED",' + raw[1:]
    elif case == "noncanonical":
        raw = " " + raw
    elif case in ("invalid_utf8", "blob"):
        raw = sqlite3.Binary(b"\xff")
    elif case == "numeric":
        raw = raw.replace('"allowed_auto_deployment":false', '"allowed_auto_deployment":1e999')
    columns = {"decision": "REJECTED"} if case == "projection" else {}
    insert(evidence, record=record, raw=raw, text_cast=case == "invalid_utf8", **columns)
    refuse(evidence)


@pytest.mark.parametrize("case", ["old_pin", "scope", "duplicate_names", "same_evidence", "missing_quality", "missing_speed",
                                  "numeric_overflow", "float_overflow", "wrong_digest", "noncanonical", "duplicate_json", "invalid_utf8",
                                  "oversized", "nonfinite", "malformed"])
def test_native_comparison_guards_independent_of_pin(evidence, case):
    insert(evidence)
    _, _, scope, _, original = evidence
    modified = copy.deepcopy(original)
    if case == "old_pin":
        modified["measures"][1]["candidate"] = 4
    elif case == "scope":
        modified["scope"] = "paired-replay"
    elif case == "duplicate_names":
        modified["measures"][1]["name"] = modified["measures"][0]["name"]
    elif case == "same_evidence":
        modified["candidate_evidence"] = modified["baseline_evidence"]
        scope["candidate_evidence"] = modified["candidate_evidence"]
    elif case in ("missing_quality", "missing_speed"):
        modified["measures"][0 if case == "missing_quality" else 1]["objective"] = "speed" if case == "missing_quality" else "quality"
    elif case == "numeric_overflow":
        modified["measures"][1].update(baseline=10 ** 400, candidate=2.0)
    elif case == "float_overflow":
        modified["measures"][1].update(baseline=1e308, candidate=-1e308)
    modified = seal(modified)
    if case != "old_pin":
        scope["comparison_sha256"] = modified["sha256"]
    if case == "wrong_digest":
        scope["comparison_sha256"] = modified["sha256"] = "7" * 64
    raw = canonical_json(modified)
    if case == "noncanonical":
        raw = json.dumps(modified).encode()
    elif case == "duplicate_json":
        raw = b'{"scope":"paired-replay",' + raw[1:]
    elif case == "invalid_utf8":
        raw = b"\xff"
    elif case == "oversized":
        raw += b" " * 65536
    elif case == "nonfinite":
        raw = raw.replace(b'"candidate":7', b'"candidate":1e999')
    elif case == "malformed":
        raw = b"{"
    refuse(evidence, raw=raw)
