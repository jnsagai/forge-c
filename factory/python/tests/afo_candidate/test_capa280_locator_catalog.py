"""Reproduce the redundant file-identity bytes in vendor recovery set inspection."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from forge_factory.common import sha256_bytes
from forge_factory.governance import vendor_recovery as VR
from forge_factory.lrtx import review, swe1_functional as functional

SIGNATURE = "SWE.1 vendor recovery catalog repeats sealed file identity per code locator"
IDENTITY = ("input_id", "path", "sha256")
LOCATOR = ("locator", "operation")


def replay(workspace):
    # TIM L52U exposed the issue with 228 locators. Two files sharing a path
    # and another pair sharing a digest exercise distinct provenance bindings.
    files = (
        ("IN-01", "vendor/hal_tim.c", sha256_bytes(b"HAL revision A")),
        ("IN-02", "vendor/hal_tim.c", sha256_bytes(b"HAL revision B")),
        ("IN-03", "vendor/ll_tim.c", sha256_bytes(b"HAL revision B")),
    )
    entries = [
        {"kind": "vendor_code", **dict(zip(IDENTITY, origin, strict=True)),
         "locator": f"TIM_{i}:L{i}-L{i + 1}", "operation": f"TIM_{i}"}
        for i, origin in enumerate(files * 76, 1)
    ]
    doc = {"kind": "reference_manual", "input_id": "IN-04", "locator": "54.4.1",
           "path": "inputs/reference.md", "text": "Timer reference evidence.", "general": True}
    bound = json.dumps({"entries": [doc, *entries]}).encode()
    evidence = workspace / VR.PATH
    evidence.parent.mkdir(parents=True)
    evidence.write_bytes(bound)
    attrs = workspace / functional.ATTRS
    attrs.parent.mkdir(parents=True)
    attrs.write_text('{"requirements": []}')
    manifest = {"work_order": "WO-CAPA280", "scope": {}, "target": {}, "vendor_code_recovery": True,
                "inputs": [{"role": VR.ROLE, "path": VR.PATH, "sha256": sha256_bytes(bound)}]}
    manifest_path = workspace / ".forge-run/manifest.json"
    manifest_path.parent.mkdir()
    manifest_path.write_text(json.dumps(manifest))
    baseline = workspace / "configuration/baselines/SWE.1/BL-SWE.1-001.json"
    baseline.parent.mkdir(parents=True)
    baseline.write_text(json.dumps({"baseline_id": "BL-SWE.1-001", "files": {}}))
    _, sources = review.evidence(workspace, "SWE.1")
    assert VR.sources([doc])[0] in sources
    catalog = {s["path"]: s["text"] for s in sources if s["path"].startswith(VR.PATH + "#")}
    locators = json.loads(catalog[VR.PATH + "#code-locators"])
    expected = [{k: e[k] for k in (*IDENTITY, *LOCATOR)} for e in entries]
    if VR.PATH + "#code-files" not in catalog:
        assert locators == expected
        return False

    file_rows = json.loads(catalog[VR.PATH + "#code-files"])["files"]
    identities = {row["file"]: {key: row[key] for key in IDENTITY} for row in file_rows}
    assert len(identities) == len(file_rows) == len(files)
    expanded = [{**identities[row["file"]], **{key: row[key] for key in LOCATOR}} for row in locators]
    assert expanded == expected
    assert sum(len(text) for text in catalog.values()) < len(json.dumps(expected, separators=(",", ":"))) * .70
    return True


def test_complete_catalog_uses_each_sealed_file_identity_once(tmp_path):
    assert replay(tmp_path)


if __name__ == "__main__":
    with TemporaryDirectory(prefix="capa280-") as scratch:
        fixed = replay(Path(scratch))
    print("SYMPTOM_ABSENT" if fixed else "SYMPTOM_PRESENT:" + SIGNATURE)
    raise SystemExit(0 if fixed else 1)
