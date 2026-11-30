"""Reproduce the L52W carry merge restoring incomplete DMA requirements over the repair."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from forge_factory.lrtx import swe1_carry as carry
from forge_factory.lrtx import swe1_functional as functional
from forge_factory.lrtx import visit

SIGNATURE = "SWE.1 carry merge overwrites the repair of missing vendor DMA operations"
TASK = "requirements:g_ll_dma_requests"
AFFECTED = ("CC3", "CC4", "UPDATE")
CHANNELS = ("CC1", "CC2", *AFFECTED, "TRIG")


def requirement(channel, verbs):
    return {
        "key": "ll_dma_req_" + channel.lower(),
        "statement": f"DMA {channel}: " + ", ".join(verbs),
        "operations": [f"LL_TIM_{verb}DMAReq_{channel}" for verb in verbs],
    }


def evaluate(workspace, *, replace_existing_operation=False):
    base_rows = [
        requirement(channel, ("Enable",) if channel in AFFECTED else ("Enable", "Disable", "IsEnabled"))
        for channel in CHANNELS
    ]
    base = {r["key"]: r for r in base_rows}
    complete_rows = [requirement(channel, ("Enable", "Disable", "IsEnabled")) for channel in CHANNELS]
    full = {r["key"]: r for r in complete_rows}
    functions = {op for row in full.values() for op in row["operations"]}
    missing = functions - {op for row in base.values() for op in row["operations"]}
    finding = f"SWE1_FUNCTIONAL:[{TASK}] RECOVERY_OPERATIONS_UNACCOUNTED: " + ", ".join(sorted(missing))
    finding += " — add traceable requirements or record the unresolved authoritative source for each operation"

    answer = {**full, "ll_dma_req_trig": {**full["ll_dma_req_trig"], "statement": "Unrelated rewrite"}}
    if replace_existing_operation:
        answer["ll_dma_req_cc3"] = requirement("CC3", ("Disable", "IsEnabled"))
    checkpoint = visit._ckpt(workspace, "SWE.1", TASK)
    checkpoint.parent.mkdir(parents=True)
    keep = carry._keep_path(workspace, TASK)
    keep.parent.mkdir(parents=True)
    keep.write_text(json.dumps({"task": TASK, "kept": base}))
    carry.release(workspace, TASK, [finding, finding[:115]])
    draft = {"status": "VALID", "doc": {"requirements": list(answer.values()), "open_points": []}}
    with patch.object(functional, "validate_task", return_value=[]) as validate:
        merged = carry.merge_kept(workspace, {"id": TASK, "functions": sorted(functions)}, draft, {"recovery": True})
    validate.assert_called_once()
    rows = {r["key"]: r for r in merged["doc"]["requirements"]}
    if rows == base:
        return False

    released = {"ll_dma_req_" + channel.lower() for channel in AFFECTED}
    if replace_existing_operation:
        released.remove("ll_dma_req_cc3")
    assert rows == {key: full[key] if key in released else old for key, old in base.items()}
    assert merged["carry_merge"]["coverage_released"] == sorted(released)
    record = json.loads(keep.read_text())
    assert record["release_findings"] == {key: [finding] for key in released}
    assert record["kept"] == {key: base[key] for key in base.keys() - released}
    return True


def test_coverage_rework_survives_carry_merge(tmp_path):
    assert evaluate(tmp_path)


def test_coverage_rework_preserves_existing_operations(tmp_path):
    assert evaluate(tmp_path, replace_existing_operation=True)


if __name__ == "__main__":
    with TemporaryDirectory(prefix="l52w-dma-carry-") as directory:
        fixed = evaluate(Path(directory))
    print("SYMPTOM_ABSENT" if fixed else f"SYMPTOM_PRESENT:{SIGNATURE}")
    raise SystemExit(0 if fixed else 1)
