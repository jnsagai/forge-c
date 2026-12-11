"""Let the Omniverse qualification worker admit a module after a native, independently inspected pilot."""

import argparse
import fcntl
import hashlib
import json
import os
import re
import sqlite3
import time
from pathlib import Path
from tempfile import NamedTemporaryFile


def read(path):
    return json.loads(path.read_bytes())


def adjacent(path, name):
    if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{1,120}", name):
        raise ValueError("SWE3_ADMISSION_UNSAFE_NAME")
    target = path / name
    if target.is_symlink() or target.resolve().parent != path.resolve():
        raise ValueError("SWE3_ADMISSION_UNSAFE_PATH")
    return target


def enqueue(path, command):
    with NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as out:
        json.dump(command, out)
        out.flush()
        os.fsync(out.fileno())
    try:
        try:
            os.link(out.name, path)
        except FileExistsError as exc:
            if read(path) != command:
                raise ValueError("SWE3_CONFLICTING_ADMISSION") from exc
    finally:
        Path(out.name).unlink()


def checked_source(lane, name):
    selected = adjacent(lane, name)
    if not re.fullmatch(r"source-[a-f0-9]{16}", selected.name) or not selected.is_dir():
        raise ValueError("SWE3_QUALIFIED_RUNTIME_MISSING")
    key = selected.name.removeprefix("source-")
    manifest = (lane / f"overlay-{key}.sha256").read_bytes()
    if hashlib.sha256(manifest).hexdigest()[:16] != key:
        raise ValueError("SWE3_QUALIFIED_RUNTIME_MANIFEST_CHANGED")
    for line in manifest.decode().splitlines():
        expected, relative = line.split("  ", 1)
        member = selected / relative
        if not member.resolve().is_relative_to(selected) or hashlib.sha256(member.read_bytes()).hexdigest() != expected:
            raise ValueError("SWE3_QUALIFIED_RUNTIME_CHANGED:" + relative)
    return selected


def corrected_request(lane, orders, prior, request, rid):
    """Consume only a correction linked by CRE to its qualified source, previous order and actual terminal symptom."""
    binding = lane / "qualified-corrections" / (prior.name + ".json")
    if not binding.exists():
        return None
    change = read(binding)
    detail = prior / "detailed-design"
    if not (detail / "offline_gap.json").is_file() or not (detail / "activity.json").is_file():
        return None
    gap = read(detail / "offline_gap.json")
    active = read(detail / "activity.json")
    if (
        gap.get("work_order") != prior.name
        or gap.get("package_status") != "BLOCKED"
        or gap.get("step") != change["step"]
        or change["previous"] != prior.name
        or change["fabro_run_id"] != rid
        or change["previous_source"] != request["source"]
        or not gap.get("reason", "").startswith(change["terminal_prefix"])
        or not change["terminal_prefix"]
    ):
        return None
    if change["source"] == request["source"] or adjacent(orders, change["work_order"]).exists():
        raise ValueError("SWE3_REPAIR_SOURCE_OR_ORDER_ALREADY_USED")
    task = active.get("task")
    if task not in change["tasks"] or f":{task}:" not in gap["reason"]:
        return None
    visits = adjacent(detail / "tasks", task).glob("*.visit-*.json")
    rejected = [r for p in visits if (r := read(p)).get("key") == active.get("key") and r.get("result") == "REVISE"]
    if not rejected or change["issue"] not in max(rejected, key=lambda r: r["attempt"]).get("issues", []):
        return None
    dbfile = orders.parent / "supervisor/incidents.sqlite3"
    with sqlite3.connect(dbfile.as_uri() + "?mode=ro", uri=True) as db:
        row = db.execute("SELECT record FROM cre_capa WHERE capa_id=?", (change["capa_id"],)).fetchone()
        if not row:
            return None
        capa = json.loads(row[0])
        links = set(db.execute("SELECT kind,ref FROM cre_capa_links WHERE capa_id=?", (change["capa_id"],)))
        required = {("WORK_ORDER", prior.name), ("FIX_REVISION", change["fix_revision"]), ("QUALIFIED_RUNTIME", change["source"])}
        if (
            capa.get("state") not in {"EFFECTIVENESS_OBSERVING", "EFFECTIVE"}
            or capa.get("root_cause_status") != "VERIFIED"
            or not capa.get("prevention_test_id")
            or not required <= links
        ):
            return None
    checked_source(lane, change["source"])
    return {**request, "work_order": change["work_order"], "previous": prior.name, "source": change["source"]}


def tick(lane, supervisor, product):
    with (lane / "worker/.admission.lock").open("a") as guard:
        fcntl.flock(guard, fcntl.LOCK_EX)
        return intake(lane, supervisor, product)


def intake(lane, supervisor, product):
    lane, supervisor = lane.resolve(), supervisor.resolve()
    worker = lane / "worker"
    orders = lane.parent.parent / "lrtx/state/workorders"
    commands = sorted((worker / "commands").glob("*.json"))
    if not commands:
        return "AWAITING_PILOT"
    last = commands[-1]
    request = read(last)
    module = not request.get("operations")
    if request.get("through") != "handoff":
        return "AWAITING_COMPLETE_PILOT"
    prior = adjacent(orders, request["work_order"])
    next_order = adjacent(orders, product)
    worker_result = worker / "done" / last.name
    if not worker_result.exists():
        return "MODULE_QUEUED" if module else "AWAITING_FABRO_ADMISSION"
    admitted = read(worker_result)
    if admitted["work_order"] != prior.name or admitted["exit"] or not admitted.get("fabro_run_id"):
        return "PILOT_ADMISSION_REQUIRES_MAINTENANCE"
    rid = (prior / "workspace/.forge-run/fabro_run_id").read_text().strip()
    if rid != admitted["fabro_run_id"]:
        raise ValueError("SWE3_PILOT_FABRO_ID_CHANGED")
    native_db = worker / "fabro/storage/db/fabro.sqlite3"
    with sqlite3.connect(native_db.as_uri() + "?mode=ro", uri=True) as db:
        row = db.execute("SELECT status FROM runs WHERE id=?", (rid,)).fetchone()
        if not row or row[0] not in ("failed", "succeeded"):
            return "AWAITING_NATIVE_MODULE" if module else "AWAITING_NATIVE_PILOT"
        if module and row[0] == "succeeded":
            return "MODULE_NATIVE_COMPLETE"
        if db.execute("SELECT 1 FROM runs WHERE status NOT IN ('succeeded','failed','archived') LIMIT 1").fetchone():
            return "GPU_ORDER_ACTIVE"
    window_path = supervisor / "WINDOW.json"
    if not window_path.exists() or read(lane / "worker-status.json").get("state") != "READY":
        return "AWAITING_GPU_WINDOW"
    window = read(window_path)
    if (
        not window.get("STOP")
        or window["deadline"] < time.time() + 900
        or read(supervisor / "state.json").get("window") != window
    ):
        return "AWAITING_GPU_WINDOW"
    seq = int(last.stem.split("-", 1)[0]) + 1
    if row[0] == "failed":
        replacement = corrected_request(lane, orders, prior, request, rid)
        if not replacement:
            return "QUALIFIED_CORRECTION_REQUIRED"
        enqueue(last.parent / f"{seq:02d}-verified-correction.json", replacement)
        return "QUALIFIED_RETRY_QUEUED"
    selected = checked_source(lane, request["source"])
    # Each controller invocation handles one admission. Import the same implementation that produced the evidence.
    import sys

    os.environ["FORGE_REPO_ROOT"] = str(selected)
    sys.path.insert(0, str(selected / "factory/python"))
    from forge_factory.lrtx.swe3_disposition import accepted_handoff
    from forge_factory.lrtx.swe3_order import load_order

    detail = prior / "detailed-design"
    order = load_order(detail)
    verdict = accepted_handoff(detail)
    if (
        order["pilot_operations"] != sorted(request["operations"])
        or order["through"] != "handoff"
        or order["scope_count"] >= order["total_operations"]
        or verdict["phase_outcome"] != "QUALIFICATION_COMPLETE"
        or verdict["package_status"] != "QUALIFICATION_EVIDENCE"
        or verdict["holds"]
    ):
        raise ValueError("SWE3_PILOT_NOT_QUALIFIED_FOR_MODULE")
    if next_order.exists():
        raise ValueError("SWE3_MODULE_ORDER_ALREADY_EXISTS")
    path = last.parent / f"{seq:02d}-qualified-full-module.json"
    enqueue(path, {"work_order": product, "previous": prior.name, "through": "handoff", "source": selected.name})
    return "MODULE_QUEUED"


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("lane", type=Path)
    cli.add_argument("deployer", type=Path)
    cli.add_argument("product")
    args = cli.parse_args()
    print(tick(args.lane, args.deployer, args.product))
