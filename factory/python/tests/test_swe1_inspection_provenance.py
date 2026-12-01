"""Verify that the compact inspection source preserves the frozen requirements exactly."""
import json
import re

from forge_factory.common import sha256_bytes
from forge_factory.governance import inventory, vendor_recovery
from forge_factory.lrtx import review


def test_vendor_inspection_uses_compact_provenance_only_for_a_matching_baseline(tmp_path):
    rows = [{"revision": "Reference manual rev 4", "sha256": "a" * 64},
            {"revision": "Vendor driver v1.4.0", "sha256": "b" * 64}]
    suffixes = [f" ({row['revision']}, SHA-256 {row['sha256']})" for row in rows]
    markdown = "".join(
        f"- **SWR-{n:03d}** The timer driver shall report its state.\n"
        f"  - Source: IN-02 Manual 54.4.4{suffixes[0]}; IN-03 Vendor TIM_Start:L2-L5{suffixes[1]}\n"
        f"  - Links: trace IN-02 54.4.4; derive IN-03 TIM_Start:L2-L5\n"
        for n in range(1, 21)
    )
    requirements = tmp_path / review.FUNCTIONAL_REQS
    requirements.parent.mkdir(parents=True)
    requirements.write_text(markdown)
    (tmp_path / review.FUNCTIONAL_ATTRS).write_text('{"requirements":[]}')
    evidence = tmp_path / vendor_recovery.PATH
    evidence.parent.mkdir()
    evidence.write_text('{"entries":[]}')
    (tmp_path / inventory.OUT).write_text(json.dumps({"inputs": rows}))
    manifest = tmp_path / ".forge-run/manifest.json"
    manifest.parent.mkdir()
    manifest.write_text(json.dumps({
        "work_order": "WO-REVIEW", "scope": {}, "target": {}, "swe1_level": "functional",
        "vendor_code_recovery": True,
        "inputs": [{"role": vendor_recovery.ROLE, "path": vendor_recovery.PATH,
                    "sha256": sha256_bytes(evidence.read_bytes())}],
    }))
    baseline = tmp_path / "configuration/baselines/SWE.1/BL-SWE.1-001.json"
    baseline.parent.mkdir(parents=True)
    digest = sha256_bytes(markdown.encode())
    baseline.write_text(json.dumps({"files": {review.FUNCTIONAL_REQS: digest}}))
    _, sources = review.evidence(tmp_path, "SWE.1")
    docs = {s["path"]: s for s in sources}
    compact = docs[review.FUNCTIONAL_REQS]
    index = docs[review.FUNCTIONAL_REQS + "#source-provenance"]
    record = json.loads(index["text"])
    assert record["document_sha256"] == digest
    for source in (compact, index):
        assert source["sha256"] == sha256_bytes(source["text"].encode())
    assert len(compact["text"] + index["text"]) < len(markdown) * .75
    restored = re.sub(r" \(@source:\d+\)", lambda m: record["source_attestations"][m[0]], compact["text"])
    assert restored == requirements.read_text() == markdown
    assert compact["text"].count("  - Links: trace IN-02 54.4.4; derive IN-03 TIM_Start:L2-L5") == 20

    requirements.write_text(markdown + "\nA later unsealed change.\n")
    _, stale = review.evidence(tmp_path, "SWE.1")
    assert not any(item["path"].endswith("#source-provenance") for item in stale)
    assert next(item["text"] for item in stale if item["path"] == review.FUNCTIONAL_REQS) == requirements.read_text()
