"""L52AH froze two SWE.1 baselines while an individual verdict was missing."""
import tempfile
from pathlib import Path
from unittest.mock import patch

from forge_factory.common import canonical_json, sha256_bytes
from forge_factory.inspection import swe1_progress
from forge_factory.lrtx import swe1_quality as quality
from forge_factory.workflow.builder import phase1_nodes


def graph():
    return phase1_nodes("  swe1_author -> swe1_author_gate\n", {"model": "fixture", "swe1_governance": True})


def test_missing_current_verdict_blocks_freeze():
    dot = graph()
    assert "swe1_iq_check -> swe1_author_gate" not in dot
    assert 'swe1_iq_complete -> swe1_author_gate [condition="outcome=succeeded"]' in dot
    assert "swe1_iq_complete -> finalize" in dot
    changed = {"swr": "SWR-051", "task": "input_capture", "key": "ic_start_it", "sha": "replacement"}
    open_req = {"swr": "SWR-052", "task": "input_capture", "key": "ic_start_dma", "sha": "current"}
    target_key = quality._tk(changed)
    prior = {"statement": "Prior input capture behavior."}
    compared_to = sha256_bytes(canonical_json(prior))
    target = {"key": target_key, "swr": "SWR-051", "after": "replacement", "compared_to": compared_to,
              "previous_requirement": prior, "requested_findings": {"F1": {}}}
    done = {(target_key, compared_to): {"passed": True}, (quality._tk(open_req), "current"): {"passed": False}}
    with (
        tempfile.TemporaryDirectory() as temp,
        patch.object(swe1_progress, "workspace_enabled", return_value=True),
        patch.object(quality, "requirements", return_value=[changed, open_req]),
        patch.object(quality, "verdicts", return_value=done),
        patch.object(quality, "_state", return_value={"rework_target": target}),
    ):
        ws = Path(temp)
        assert quality.iq_complete(ws)["issues"] == ["SWE1_INDIVIDUAL_VERDICT_MISSING:SWR-051"]
        done[target_key, "replacement"] = {"passed": False}
        assert quality.iq_complete(ws)["issues"] == ["SWE1_REPAIR_COMPARISON_MISSING:SWR-051"]
        context_sha = sha256_bytes(canonical_json(quality.RP.context(target)))
        done[target_key, "replacement"]["repair_comparison"] = {"context_sha256": context_sha}
        assert quality.iq_complete(ws)["status"] == "PASS"


if __name__ == "__main__":
    if "swe1_iq_check -> swe1_author_gate" in graph():
        print("SYMPTOM_PRESENT:SWE1_FREEZE_WITHOUT_CURRENT_IQ_VERDICT")
        raise SystemExit(1)
    test_missing_current_verdict_blocks_freeze()
    print("SYMPTOM_ABSENT")
