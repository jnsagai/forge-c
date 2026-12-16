"""Read-only floor progress from frozen inventories and sealed role receipts."""

import re
from functools import lru_cache

from ..common import sha256_file
from .swe2_acceptance import identity, read
from .swe3_handoff import review_profile
from .swe3_review import verify_independent_source
from .swe3_tasks import checked_receipt

CATALOG = "workproducts/SWE.3/operation_interfaces.json"
ITEM_TASK = re.compile(r"(?:cite-)?inspect-(USPEC-.+?)-[0-9]+(?:-(?:retained|citations|IQ-[0-9]+))?$")
SET_TASK = re.compile(r"(?:cite-)?inspect-(SWU-[A-Z]+-\d+-set)-\d+(?:-(?:retained|citations|SQ-\d+))?$")
METHOD_TASK = re.compile(r"(?:cite-)?inspect-(SWU-[A-Z]+-\d+-methods)-\d+(?:-(?:retained|citations|ISO6-[A-Z0-9.-]+))?$")
STAGED_SET_DEFERRED_CHECK = "SQ-09"  # Staged review v1 judges configuration at the final gate.
DRAFT_TASK = re.compile(
    r"(?:amend-uspec|attribute-uspec|bind-uspec-(?:citations|form|masks)"
    r"|correct-uspec-(?:citation-fields|oracle|response))-([A-Za-z_]\w*)-([1-9]\d*)"
)


def stamp(path):
    stat = path.stat()
    return stat.st_ino, stat.st_size, stat.st_ctime_ns


def stage_evidence(path, order_id):
    rec = read(path)
    if rec["stage"] != path.stem or rec["order"] != order_id or rec["sha256"] != identity(rec["evidence"]):
        raise ValueError("SWE3_FLOOR_UNBOUND_STAGE")
    return rec["evidence"]


@lru_cache(maxsize=32)
def authored_total(path, version, order_id):
    return sum(len(receipt["answer"]["items"]) for receipt in stage_evidence(path, order_id).values())


@lru_cache(maxsize=4096)
def task_receipt(path, version):
    rec = checked_receipt(path, path.stem)
    if not rec or rec["task"] != path.parent.name:
        raise ValueError("SWE3_FLOOR_UNBOUND_TASK")
    return rec


def authored_bar(root, order, working, row):
    stage = root / "stages/specification.json"
    if stage.is_file():
        count = authored_total(stage, stamp(stage), order["order_sha256"])
        return {"kind": "measured", "done": count, "total": count, "unit": "unit specifications authored", "running": False}
    complete = {}
    operations = {op["operation"] for unit in order["units"] for op in unit["operations"]}
    for path in (root / "tasks").glob("spec-*/*.json"):
        if ".visit-" in path.name or path.parent.name[5:] not in operations:
            continue
        rec = task_receipt(path, stamp(path))
        if rec["role"] == "swe3-author" and rec["model"] == order["roles"]["author"]:
            complete[rec["task"]] = len(rec["answer"]["items"])
    return {
        "kind": "step", "step": "checking" if working else "stopped", "action": "Author unit specifications",
        "activity": f"{sum(complete.values())} unit specifications authored · {len(complete)}/{row.get('total') or len(operations)} operations specified",
    }


@lru_cache(maxsize=8)
def item_checks(digest, level="individual"):
    profile = review_profile()
    if profile["sha256"] != digest:
        raise ValueError("SWE3_FLOOR_UNKNOWN_CHECKLIST")
    return frozenset(row["id"] for row in profile["uspec_quality"][level])


@lru_cache(maxsize=8)
def method_checks(digest):
    profile = review_profile()
    if profile["sha256"] != digest:
        raise ValueError("SWE3_FLOOR_UNKNOWN_CHECKLIST")
    methods = profile["asil_b_design_practices"]
    return frozenset(
        row["id"] for section in ("design_properties", "notations", "implementation", "implementation_properties")
        for row in methods[section]
    )


@lru_cache(maxsize=32)
def frozen_items(path, version, manifest_version, baseline, source, criteria):
    manifest = read(path.parents[2] / "baseline.json")
    expected = {"files": manifest["files"], "source": source, "criteria": criteria}
    if manifest != {**expected, "baseline": baseline} or identity(expected) != baseline or sha256_file(path) != manifest["files"][CATALOG]:
        raise ValueError("SWE3_FLOOR_UNBOUND_INVENTORY")
    return frozenset(read(path)["items"])


@lru_cache(maxsize=4096)
def decisions(root, path, version, origin_version):
    rec = task_receipt(path, version)
    verify_independent_source(root, rec)
    return {key: row["status"] for key, row in rec["answer"].items() if row["status"] in ("PASS", "JUSTIFIED", "FINDING")}


def item_decision_rows(root, path, order):
    version = stamp(path)
    rec = task_receipt(path, version)
    if rec["role"] != "swe3-inspector" or rec["model"] != order["roles"]["inspector"]:
        return {}
    origin = rec.get("independent_source")
    previous = None
    if origin:
        if not re.fullmatch(r"[a-zA-Z0-9._-]{1,180}", origin["task"]) or not re.fullmatch(r"[a-f0-9]{64}", origin["key"]):
            raise ValueError("SWE3_FLOOR_UNBOUND_ORIGIN")
        directory = "unverified-tasks" if origin["seal"] == "proposal_sha256" else "tasks"
        previous = stamp(root / directory / origin["task"] / (origin["key"] + ".json"))
    return decisions(root, path, version, previous)


def add_item_decisions(row, received, expected):
    for check, verdict in received.items():
        if check in expected and row.setdefault(check, verdict) != verdict:
            raise ValueError("SWE3_FLOOR_CONFLICTING_INSPECTION")


def current_check_count(root, order, scope, task_pattern, expected):
    row = {}
    for path in (root / "tasks").glob(f"inspect-{scope}-*/*.json"):
        owner = task_pattern.fullmatch(path.parent.name)
        if owner and owner[1] == scope and ".visit-" not in path.name:
            add_item_decisions(row, item_decision_rows(root, path, order), expected)
    return len(row), len(expected)


def current_item_checks(root, order, specification, activity):
    task = ITEM_TASK.fullmatch(activity.get("task", ""))
    if not task or task[1] != specification or not re.fullmatch(r"USPEC-[A-Z]+-\d+-\d+", specification):
        return None
    expected = item_checks(order["criteria_sha256"])
    return current_check_count(root, order, specification, ITEM_TASK, expected)


def current_set_checks(root, order, unit, activity):
    task = SET_TASK.fullmatch(activity.get("task", ""))
    if not task or task[1] != f"{unit}-set":
        return None
    expected = item_checks(order["criteria_sha256"], "set") - {STAGED_SET_DEFERRED_CHECK}
    return current_check_count(root, order, task[1], SET_TASK, expected)


def current_method_checks(root, order, unit, activity):
    task = METHOD_TASK.fullmatch(activity.get("task", ""))
    if not task or task[1] != f"{unit}-methods":
        return None
    expected = method_checks(order["criteria_sha256"])
    return current_check_count(root, order, task[1], METHOD_TASK, expected)


def current_draft_entry(root, order, operation, activity):
    task = DRAFT_TASK.fullmatch(activity.get("task", ""))
    author = order["roles"]["author"]
    if not task or task[1] != operation or (activity.get("role"), activity.get("model")) != ("swe3-author", author):
        return None
    records = [
        task_receipt(path, stamp(path))
        for path in (root / "tasks" / f"propose-uspec-{operation}").glob("*.json")
        if re.fullmatch(r"[a-f0-9]{64}\.json", path.name)
    ]
    proposals = [r for r in records if (r.get("role"), r.get("model")) == ("swe3-author", author)]
    if len(proposals) != 1:
        return None
    entry, total = int(task[2]), len(proposals[0]["answer"]["items"])
    return (entry, total) if entry <= total else None


def rendered_unit_views(root, order, unit, stage):
    if not unit or not re.fullmatch(r"SWU-[A-Z]+-\d+", unit):
        return None
    expected = ["static"]
    if stage == "dynamic_design":
        allocation = stage_evidence(root / "stages/decomposition.json", order["order_sha256"])
        scope = next((row for row in allocation["answer"]["units"] if row["id"] == unit), None)
        if scope is None:
            return None
        expected = ["sequence", *(kind for kind in ("activity", "state") if scope["needs_" + kind])]
    author = order["roles"]["author"]
    rendered = 0
    for kind in expected:
        task = f"view-{unit}-{kind}"
        for path in (root / "tasks" / task).glob("*.json"):
            if not re.fullmatch(r"[a-f0-9]{64}\.json", path.name):
                continue
            rec = task_receipt(path, stamp(path))
            if (rec["role"], rec["model"]) == ("swe3-author", author):
                rendered += 1
                break
    return rendered, len(expected)


@lru_cache(maxsize=32)
def sealed_review_count(path, version, order_id, baseline, items, checks):
    evidence = stage_evidence(path, order_id)
    verdicts = evidence["verdicts"]["items"]
    if evidence["baseline"] != baseline or verdicts.keys() != items:
        raise ValueError("SWE3_FLOOR_UNBOUND_INSPECTION")
    for spec, verdict in verdicts.items():
        if verdict.keys() != checks or not all(
            row["scope"] == spec and row["check"] == check and row["status"] in ("PASS", "JUSTIFIED", "FINDING")
            and re.fullmatch(r"[a-f0-9]{64}", row["receipt"]) for check, row in verdict.items()
        ):
            raise ValueError("SWE3_FLOOR_INCOMPLETE_INSPECTION")
    return len(verdicts)


def item_review_bar(root, order, working, activity):
    stage = root / "stages/verification.json"
    if not stage.is_file():
        return None
    baseline = stage_evidence(stage, order["order_sha256"])["baseline"]
    if not re.fullmatch(r"[a-f0-9]{64}", baseline):
        raise ValueError("SWE3_FLOOR_UNBOUND_BASELINE")
    base = root / "baselines" / baseline
    catalog = base / CATALOG
    items = frozen_items(catalog, stamp(catalog), stamp(base / "baseline.json"), baseline, order["input_receipt"], order["criteria_sha256"])
    expected = frozenset(item_checks(order["criteria_sha256"]))
    complete = root / "stages/independent_review.json"
    if complete.is_file():
        done = sealed_review_count(complete, stamp(complete), order["order_sha256"], baseline, items, expected)
        return {"kind": "measured", "done": done, "total": len(items), "unit": "unit specifications reviewed", "running": False}
    reviewed = {}
    for path in (root / "tasks").glob("inspect-USPEC-*/*.json"):
        match = ITEM_TASK.fullmatch(path.parent.name)
        if ".visit-" in path.name or not match or match[1] not in items:
            continue
        add_item_decisions(reviewed.setdefault(match[1], {}), item_decision_rows(root, path, order), expected)
    bar = {"kind": "measured", "done": sum(row.keys() == expected for row in reviewed.values()),
           "total": len(items), "unit": "unit specifications reviewed", "running": working}
    task = activity.get("task", "")
    current = ITEM_TASK.fullmatch(task)
    if working and current and current[1] in items:
        bar["sub"] = f"{current[1]} · {len(reviewed.get(current[1], {}))}/{len(expected)} checks judged"
    elif working and task.startswith(("inspect-", "cite-inspect-")):
        scope = re.sub(r"-[0-9]+(?:-[A-Z]+-[0-9]+)?$", "", task.removeprefix("cite-").removeprefix("inspect-"))
        bar["sub"] = f"Inspecting {scope}"
    return bar


@lru_cache(maxsize=32)
def rework_counts(root, initial_version, ledger_version, order_id):
    evidence = stage_evidence(root / "stages/independent_review.json", order_id)
    findings = {
        f"{group}/{scope}/{check}"
        for group, rows in evidence["verdicts"].items()
        for scope, checks in ({group: rows} if group in {"whole", "presentation"} else rows).items()
        for check, row in checks.items()
        if row["status"] == "FINDING"
    }
    remaining = findings.copy()
    if ledger_version is not None:
        ledger = read(root / "rework-progress.json")
        if (
            ledger["order"] != order_id
            or ledger["initial"] != identity(evidence)
            or identity({key: value for key, value in ledger.items() if key != "seal"}) != ledger["seal"]
        ):
            raise ValueError("SWE3_FLOOR_UNBOUND_REWORK_LEDGER")
        for decision in ledger["history"]:
            if decision["accepted"]:
                remaining.difference_update(decision["closed"])
                remaining.update(findings.intersection(decision["introduced"]))
    return len(findings - remaining), len(findings)


def rework_bar(root, order, working, row, active):
    initial = root / "stages/independent_review.json"
    if not initial.is_file():
        return None
    ledger = root / "rework-progress.json"
    done, total = rework_counts(root, stamp(initial), stamp(ledger) if ledger.is_file() else None, order["order_sha256"])
    if not total:
        return {"kind": "step", "step": "complete", "action": "Rework individual findings", "decision": "No findings to rework"}
    bar = {"kind": "measured", "done": done, "total": total, "unit": "findings closed", "running": working}
    if working and row.get("attempt"):
        task = active.get("task", "")
        inspector = active.get("role") == "swe3-inspector" and active.get("model") == order.get("roles", {}).get("inspector")
        label = "Author correction"
        if inspector and task.startswith("cite-inspect-"):
            label = "Inspector verifying evidence citations"
        elif inspector and (item := ITEM_TASK.fullmatch(task)):
            label = f"Reinspecting {item[1]}"
        elif inspector and METHOD_TASK.fullmatch(task):
            label = "Reinspecting unit ASIL B methods"
        elif inspector and SET_TASK.fullmatch(task):
            label = "Reinspecting unit specification set"
        elif inspector and task.startswith("inspect-whole-"):
            label = "Whole-design reinspection"
        elif inspector or row.get("activity") == "independent_review":
            label = "Independent reinspection"
        elif task.startswith("complete-checklist-"):
            label = "Author checklist"
        bar["sub"] = f"{label} · attempt {row['attempt']}"
    return bar
