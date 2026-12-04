"""Independent reproducer for two inspector failures that need different recovery actions."""
import json
from pathlib import Path
import tempfile

from forge_factory.inspection import completeness, recovery_findings
from forge_factory.reliability.taxonomy import classify


def replay():
    bl = {"baseline_hash": "f" * 64, "frozen_at": "2026-12-03T20:13:42Z"}
    original = "INSPECTOR_CHECK_RETRY_EXHAUSTED"
    samples = [
        ("SWE1-02", "An open finding must map to the affected current obligation or the original task.",
         "REPAIR_CLOSURE_TARGET_MISMATCH", "repairs[].closure_ids"),
        ("SWE1-05", "Name the affected author task for a missing requirement or supply target SWRs.",
         "REPAIR_OWNER_REQUIRED", "repairs[0].group"),
    ]
    observations = []
    with tempfile.TemporaryDirectory() as tmp:
        ws = Path(tmp)
        history = ws / ".forge-run/lrtx/SWE.1/inspections.jsonl"
        history.parent.mkdir(parents=True)
        for item, error, rule, field in samples:
            cause = "REPEATED_VALIDATION_ERRORS"
            history.write_text(json.dumps({
                "status": "FAILED", "at": bl["frozen_at"], "issues": [f"{item}: {error}"],
                "retry_exhaustion": {"baseline_hash": bl["baseline_hash"], "item": item, "reason": cause},
            }) + "\n")
            diagnostic = completeness.retry_exhaustion(ws, "SWE.1", bl, None, bl["frozen_at"])
            old = f"{original}:{item}:{cause}"
            if diagnostic == old:
                observations.append(False)
                continue
            assert diagnostic == f"{old}:{rule}", diagnostic
            assert classify(diagnostic).error_code == f"{original}:{item}:{rule}"
            previous = {"repairs": [{"group": "SET", "targets": [], "category": "source_trace"}]}
            assert field in recovery_findings.retry_feedback([error], previous)[0]
            observations.append(True)
    return observations


def test_known_inspector_failures_keep_their_distinct_cause():
    assert replay() == [True, True]


if __name__ == "__main__":
    seen = replay()
    if seen == [False, False]:
        print("SYMPTOM_PRESENT:INSPECTOR_RECOVERY_CAUSE_AND_FIELD_LOST")
        raise SystemExit(1)
    assert seen == [True, True], seen
    print("SYMPTOM_ABSENT")
