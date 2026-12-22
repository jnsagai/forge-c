"""Synthetic demo only. All demo input pins are local fixture checks, never approvals."""
from pathlib import Path
from deterministic_repair import canonical, execute, replay, sha

HERE = Path(__file__).resolve().parent
REGISTRY = (HERE / "repair_registry.json").read_bytes()
REPAIRS = {
    "word": ("IQ-11", "PRESENTATION", "DUPLICATE_ORACLE_WORD", "oracle"),
    "locator": ("IQ-12", "TECHNICAL", "STALE_SOURCE_LOCATOR", "authority"),
    "digest": ("IQ-12", "TECHNICAL", "WRONG_FULL_FILE_DIGEST", "authority"),
    "split": ("IQ-05", "TECHNICAL", "COMPOUND_OBLIGATION", "statement"),
}


def example(kind, driver="Serial", operation="Read", variant="A"):
    check, classification, cause, field = REPAIRS[kind]
    symbol = driver + "_" + operation
    target = "spec-" + symbol
    name = "src/" + driver + ".c"
    header = f"{name}#{symbol}:L"
    content = f"/* fixture */\nint {symbol}(void) {{\n    return 0;\n}}\n"
    old = "0" * 64
    quote = {"word": "the the", "locator": header + "1-L2",
             "digest": old, "split": "read and return"}[kind]
    original = {"operation": symbol, "path": name, "variant": variant}
    row = {**original, "file_utf8": content, "locator": header + "2-L4"}
    item = {
        "unit": driver + "_unit", "operation": symbol,
        "statement": "The operation shall read and return the value.",
        "oracle": "Observe the the return value." if kind == "word" else "Observe the return value.",
        "authority": {"locator": "See " + quote, "digest": "delivered file SHA-256 " + old}.get(
            kind, "See " + row["locator"]),
        "requirements": ["req-1"], "source": {**original, "file_sha256": sha(content.encode())},
    }
    finding = dict(group="items", work_product="USPEC", check=check, classification=classification,
                   cause=cause, field=field, quote=quote, finding_id=f"items/{target}/{check}",
                   scope_id=target, status="FINDING")
    items = {target: item, "unchanged-peer": {"statement": "Preserve this peer."}}
    parent = sha(canonical(items))
    owner = "specification/" + item["unit"]
    cell = {"owner": owner, "current": owner, "parent": parent, "scope_id": target,
            "write_cells": [owner], "check_cells": [owner], "domains": ["specification"],
            "complete": True, "inputs_current": True, "general_review": False, "reason": "",
            "impact_sha256": sha(canonical([target, owner, parent]))}
    return {
        "cell": cell,
        "schema": "forge-c/repair-case-example/1", "order": "fixture-" + driver,
        "request": "fixture-001", "policy": "demo-policy", "profile": "demo-profile",
        "parent": parent, "inspection": sha(canonical(finding)),
        "attempt": 1, "active": True, "budget_remaining": True, "previous_patches": [],
        "finding": finding, "allowed": {"target": target, "fields": [field]},
        "items": items, "catalog": [row],
    }


def demo():
    for driver, op, variant in (("Serial", "Read", "A"), ("Analog", "Sample", "B")):
        for kind in ("word", "locator", "digest", "split", "ambiguous"):
            case = example("locator" if kind == "ambiguous" else kind, driver, op, variant)
            if kind == "ambiguous":
                case["catalog"].append(dict(case["catalog"][0]))
            data = canonical(case)
            pins = dict(case_sha256=sha(data), registry_sha256=sha(REGISTRY))
            receipt = execute(data, REGISTRY, **pins)
            assert replay(receipt, data, REGISTRY, **pins)
            print(driver, kind, receipt["route"], receipt["reason"], "replay=OK")
    for label, change in (
        ("late local finding", {"current": "final-review"}),
        ("shared check", {"check_cells": ["specification/Serial_unit", "specification/Peer"]}),
        ("integration issue", {"domains": ["specification", "architecture"],
                               "check_cells": ["specification/Serial_unit", "architecture/Peer"],
                               "general_review": True, "reason": "INTERFACE_AGREEMENT"}),
    ):
        case = example("locator")
        case["cell"].update(change)
        data = canonical(case)
        receipt = execute(data, REGISTRY, case_sha256=sha(data), registry_sha256=sha(REGISTRY))
        print(label, receipt["route"], receipt["reason"])
    print("Synthetic only. Zero model calls. No accepted closures.")


if __name__ == "__main__":
    demo()
