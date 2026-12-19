"""Let the Omniverse qualification worker admit a module after a native, independently inspected pilot."""

import argparse
import fcntl
import hashlib
import json
import os
import re
import sqlite3
import subprocess
import sys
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


def runtime_changes(lane, previous, candidate, *, auditor_root=None):
    manifests = []
    for source in (previous, candidate):
        manifest = lane / f"overlay-{source.name.removeprefix('source-')}.sha256"
        manifests.append({relative: digest for digest, relative in (
            row.split("  ", 1) for row in manifest.read_text().splitlines()
        )})
    old, new = manifests
    changed = {path for path in old.keys() | new.keys() if old.get(path) != new.get(path)}
    # Use the supervisor's installed auditor in a separate process. Handoff verification imports the prior run's source.
    check = (
        "import json,sys; from pathlib import Path; "
        "from forge_factory.reliability.protect import runtime_module_specializations; "
        "print(json.dumps(runtime_module_specializations(Path(sys.argv[1]), Path(sys.argv[2]), json.load(sys.stdin))))"
    )
    environment = None if auditor_root is None else {**os.environ, "FORGE_REPO_ROOT": str(auditor_root),
                                                     "PYTHONPATH": str(auditor_root / "factory/python")}
    inspected = subprocess.run([sys.executable, "-B", "-P", "-c", check, str(previous), str(candidate)], env=environment,
                               input=json.dumps(sorted(changed)), capture_output=True, text=True, check=True, timeout=60)
    findings = json.loads(inspected.stdout)
    if findings:
        raise ValueError("FACTORY_MODULE_SPECIALIZATION:" + ", ".join(findings))
    return changed


def native_watchdog(db, rid):
    if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='run_events'").fetchone():
        return None
    pair = db.execute(
        "SELECT seq,event_name,event_json FROM run_events WHERE run_id=? AND event_name IN ('watchdog.timeout','run.failed') ORDER BY seq DESC LIMIT 2",
        (rid,),
    ).fetchall()
    if len(pair) != 2 or [r[1] for r in pair] != ["run.failed", "watchdog.timeout"]:
        return None
    failed, event = [json.loads(row[2]) for row in pair]
    step = event.get("node_id")
    idle = event.get("properties", {}).get("idle_seconds")
    if (failed.get("run_id") != rid or event.get("run_id") != rid or event.get("actor", {}).get("system_kind") != "watchdog"
            or not isinstance(idle, int) or idle <= 0 or not isinstance(step, str) or not re.fullmatch(r"[a-z_]+", step)):
        return None
    message = f'stall watchdog: node "{step}" had no activity for {idle}s'
    if failed.get("properties", {}).get("failure", {}).get("detail", {}).get("message") != message:
        return None
    return {"run": rid, "step": step, "idle_seconds": idle, "id": event["id"], "at": failed["ts"],
            "event_sha256": hashlib.sha256(pair[1][2].encode()).hexdigest()}


def record_native_gap(prior, fault):
    """Record a native watchdog gap. Return a typed deferral when the sealed progress binding is unavailable."""
    from forge_factory.lrtx import swe3_preflight_progress as preflight

    detail = prior / "detailed-design"
    if not fault:
        return None
    try:
        with preflight.transaction(detail) as progress:
            _record_native_gap(progress, prior, fault)
    except preflight.Unavailable as exc:
        # The sealed binding could not be verified, or its commit lock file could not be opened.
        # Nothing was replaced. transaction() waits for the commit lock, so contention never reaches here.
        # Retrying does not clear this: every tick defers again until an operator repairs the binding
        # (docs/omniverse2-heterogeneous-factory.md, "Native watchdog gaps and NATIVE_GAP_DEFERRED").
        note = {"status": NATIVE_GAP_DEFERRED, "reason": str(exc), "work_order": prior.name,
                "step": fault.get("step"), "native_event": fault.get("id")}
        print(json.dumps(note, sort_keys=True), file=sys.stderr, flush=True)
        return note
    return None


NATIVE_GAP_DEFERRED = "NATIVE_GAP_DEFERRED"


def _durable_replace(path, value):
    with NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as out:
        json.dump(value, out)
        out.flush()
        os.fsync(out.fileno())
    os.replace(out.name, path)
    directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(directory)
    finally:
        os.close(directory)


def _record_native_gap(progress, prior, fault):
    # A bound order is read and written through the directory opened by its verified binding.
    detail = progress.detail if progress.fd is None else Path(f"/proc/self/fd/{progress.fd}")
    gap = detail / "offline_gap.json"
    if (detail / "offline_review.json").is_file() or not (status := progress.read("status.json")):
        return
    order = progress.order if progress.order is not None else read(detail / "order.json")
    if order["work_order"] != prior.name or status.get("work_order") != prior.name or status.get("stage") != fault["step"]:
        return
    reason = "SWE3_NATIVE_WATCHDOG:" + fault["step"] + ":" + str(fault["idle_seconds"])
    if gap.exists():
        if read(gap).get("native_event") != fault:
            return
    else:
        enqueue(gap, {
            "work_order": prior.name, "phase": "SWE.3", "package_status": "BLOCKED", "step": fault["step"],
            "reason": reason, "native_event": fault, "source_receipt": order["input_receipt"], "at": fault["at"],
            "completed_stage_receipts": {p.stem: read(p)["sha256"] for p in (detail / "stages").glob("*.json")},
            "frozen_baselines": sorted(p.name for p in (detail / "baselines").glob("*") if (p / "baseline.json").is_file()),
        })
    if status.get("state") == "RUNNING":
        blocked = {**status, "state": "BLOCKED", "reason": reason, "at": fault["at"]}
        if progress.fd is None:
            _durable_replace(detail / "status.json", blocked)
        else:
            progress.write_status(blocked)


def matches_failure(detail, change, reason, native=None):
    if change.get("native_event"):
        return bool(native and change["native_event"] == native and change["fabro_run_id"] == native["run"]
                    and change["step"] == native["step"] and change["issue"] == "SWE3_NATIVE_WATCHDOG"
                    and reason == f"SWE3_NATIVE_WATCHDOG:{native['step']}:{native['idle_seconds']}"
                    and read(detail / "offline_gap.json").get("native_event") == native)
    assembly = change.get("assembly_evidence")
    if assembly:
        op = assembly["operation"]
        if (not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]{0,150}", op) or change["issue"] != "SWE3_USPEC_ASSEMBLY"
                or change["step"] not in {"detailed_design", "specification"}
                or not reason.startswith(f"SWE3_USPEC_ASSEMBLY:{op}:")
                or hashlib.sha256((detail / "offline_gap.json").read_bytes()).hexdigest() != assembly["gap_sha256"]):
            return False
        from forge_factory.lrtx.swe3_tasks import checked_receipt

        records = assembly["prior_corrections"]
        if not records:
            return False
        for task, signature in records.items():
            if not re.fullmatch(r"attribute-uspec-" + re.escape(op) + r"-[1-9][0-9]*", task):
                return False
            key, seal = signature
            if not re.fullmatch(r"[a-f0-9]{64}", key) or not re.fullmatch(r"[a-f0-9]{64}", seal):
                return False
            receipt = checked_receipt(detail / "tasks" / task / (key + ".json"), key)
            if not receipt or receipt["receipt_sha256"] != seal or receipt["role"] != "swe3-author":
                return False
        return True
    evidence = change.get("tool_evidence")
    if evidence:
        digest, source, issue = evidence["sha256"], evidence["path"], change["issue"]
        if not re.fullmatch(r"[a-f0-9]{64}", digest) or not re.fullmatch(r"software/(hal|ll|src)/[A-Za-z0-9_.-]+\.[ch]", source):
            return False
        ws = detail.parent / "workspace"
        path, target = ws / "evidence/raw" / (digest + ".json"), ws / source
        if not all(p.is_file() and not p.is_symlink() and p.resolve().is_relative_to(ws.resolve()) for p in (path, target)):
            return False
        if hashlib.sha256(path.read_bytes()).hexdigest() != digest:
            return False
        observed = read(path)
        return (
            change["step"] == "verification"
            and reason == f"SWE3_DEFENSIVE_C_TOOL_INCOMPLETE:{source}:{[issue]}"
            and observed.get("status") == "BLOCKED"
            and observed.get("issue") == issue
            and observed.get("path") == source
            and observed.get("source_sha256") == hashlib.sha256(target.read_bytes()).hexdigest()
        )
    if not (detail / "activity.json").is_file():
        return False
    active = read(detail / "activity.json")
    task = active.get("task")
    if task not in change["tasks"] or f":{task}:" not in reason:
        return False
    visits = adjacent(detail / "tasks", task).glob("*.visit-*.json")
    rejected = [r for p in visits if (r := read(p)).get("key") == active.get("key") and r.get("result") == "REVISE"]
    return bool(rejected and change["issue"] in max(rejected, key=lambda r: r["attempt"]).get("issues", []))


def qualified_capa(orders, work_order, capa_id, fix_revision, source, evidence_ref=None):
    dbfile = orders.parent / "supervisor/incidents.sqlite3"
    with sqlite3.connect(dbfile.as_uri() + "?mode=ro", uri=True) as db:
        row = db.execute("SELECT record FROM cre_capa WHERE capa_id=?", (capa_id,)).fetchone()
        if not row:
            return False
        capa = json.loads(row[0])
        links = set(db.execute("SELECT kind,ref FROM cre_capa_links WHERE capa_id=?", (capa_id,)))
    required = {("WORK_ORDER", work_order), ("FIX_REVISION", fix_revision), ("QUALIFIED_RUNTIME", source)}
    if evidence_ref is not None:
        required.add(("EVIDENCE", evidence_ref))
    return (
        capa.get("state") in {"EFFECTIVENESS_OBSERVING", "EFFECTIVE"}
        and capa.get("root_cause_status") == "VERIFIED"
        and bool(capa.get("prevention_test_id"))
        and required <= links
    )


def rejected_handoff_finding(detail, order, terminal, evidence):
    """Verify a new hold from a sealed rejected reinspection that prevented progress."""
    from forge_factory.lrtx import swe3_disposition as gate
    from forge_factory.lrtx.swe2_acceptance import identity
    from forge_factory.lrtx.swe3_handoff import review_profile

    attempt = evidence.get("rejected_attempt")
    attempts = terminal.get("rework_evidence", {}).get("attempts", [])
    stop = terminal.get("stop") or {}
    if (type(attempt) is not int or not 1 <= attempt <= len(attempts)
            or stop.get("reason_code") != "NO_VERIFIED_PROGRESS"
            or evidence.get("comparison_sha256") not in stop.get("comparisons", ())):
        return False
    root = detail / "revisions" / f"{attempt:05d}" / "detailed-design"
    receipt = attempts[attempt - 1]
    closure = root / "finding-closure.json"
    if (closure.is_symlink() or not closure.resolve().is_relative_to(detail.resolve())
            or receipt["path"] != str(closure.relative_to(detail))):
        return False
    raw = closure.read_bytes()
    if hashlib.sha256(raw).hexdigest() != receipt["sha256"]:
        return False
    record = json.loads(raw)
    finding = evidence["finding_id"]
    if (record["accepted"] or record["decision_sha256"] != evidence["comparison_sha256"]
            or finding not in record["introduced"] or finding not in record["lost_approvals"]
            or not re.fullmatch(r"[a-f0-9]{64}", record["trial"])):
        return False
    snapshot = root / "baselines" / record["trial"]
    gate.verify_baseline(snapshot, order)
    independent = read(root / "stages/independent_review.json")
    if (independent["sha256"] != record["inspected"] or independent["sha256"] != identity(independent["evidence"])
            or independent["order"] != order["order_sha256"] or independent["evidence"]["baseline"] != record["trial"]):
        return False
    verdict = gate.assessment(snapshot, detail, order, review_profile(), independent["evidence"])
    return finding in verdict["holds"] and any(
        row["finding_id"] == finding and row["receipt"] == evidence["inspector_receipt"] for row in verdict["findings"]
    )


def corrected_request(lane, orders, prior, request, rid, native=None):
    """Consume only a correction linked by CRE to its qualified source, previous order and actual terminal symptom."""
    binding = lane / "qualified-corrections" / (prior.name + ".json")
    if not binding.exists():
        return None
    change = read(binding)
    detail = prior / "detailed-design"
    if (
        change["previous"] != prior.name
        or change["fabro_run_id"] != rid
        or change["previous_source"] != request["source"]
    ):
        return None
    observed_handoff = change.get("handoff_evidence")
    if observed_handoff:
        if change["step"] != "handoff" or not (detail / "offline_review.json").is_file():
            return None
    elif not (detail / "offline_gap.json").is_file():
        return None
    else:
        gap = read(detail / "offline_gap.json")
        if (
            gap.get("work_order") != prior.name
            or gap.get("package_status") != "BLOCKED"
            or gap.get("step") != change["step"]
            or not change["terminal_prefix"]
            or not gap.get("reason", "").startswith(change["terminal_prefix"])
            or not matches_failure(detail, change, gap["reason"], native)
        ):
            return None
    if change["source"] == request["source"] or adjacent(orders, change["work_order"]).exists():
        raise ValueError("SWE3_REPAIR_SOURCE_OR_ORDER_ALREADY_USED")
    extra_evidence = ([f"verified-independent-finding:{observed_handoff['inspector_receipt']}"]
                      if observed_handoff and "rejected_attempt" in observed_handoff else [])
    if assembly := change.get("assembly_evidence"):
        extra_evidence = ["sha256:" + assembly["replay_sha256"]]
    if not qualified_capa(orders, prior.name, change["capa_id"], change["fix_revision"], change["source"], *extra_evidence):
        return None
    candidate = checked_source(lane, change["source"])
    previous = checked_source(lane, request["source"])
    runtime_changes(lane, previous, candidate)
    if observed_handoff:
        order, terminal = reviewed_handoff(candidate, prior, allow_blocked=True)
        if (
            order["through"] != request["through"]
            or order["pilot_operations"] != sorted(request.get("operations", []))
            or terminal["package_status"] != "BLOCKED"
            or terminal["settings"]["manual_rework"]
            or terminal["receipt_sha256"] != observed_handoff["receipt_sha256"]
        ):
            return None
        if "rejected_attempt" in observed_handoff:
            if not rejected_handoff_finding(detail, order, terminal, observed_handoff):
                return None
        elif observed_handoff["finding_id"] not in terminal["holds"] or not any(
            row["finding_id"] == observed_handoff["finding_id"] and row["receipt"] == observed_handoff["inspector_receipt"]
            for row in terminal["open_findings"]
        ):
            return None
    return {**request, "work_order": change["work_order"], "previous": prior.name, "source": change["source"]}


def inspection_batch_gate(lane, worker, window, rid):
    """Run a requested comparison at the terminal order boundary before admitting new work."""
    pending_path = lane / "inspection-batch-pending.json"
    if not pending_path.is_file():
        return None
    from forge_factory.lrtx.swe3_tasks import identity

    pending = read(pending_path)
    if pending_path.is_symlink() or pending["schema"] != "swe3-inspection-batch-pending/1":
        raise ValueError("SWE3_BATCH_PENDING_INVALID")
    root = adjacent(lane, pending["evidence_dir"])
    report_path = root / "benchmark-result.json"
    if report_path.is_file():
        report = read(report_path)
        if (report_path.is_symlink() or report.get("plan") != pending["plan"]
                or report.get("sha256") != identity({k: v for k, v in report.items() if k != "sha256"})
                or type(report.get("qualified")) is not bool):
            raise ValueError("SWE3_BATCH_BENCHMARK_RESULT_CHANGED")
        if not report["qualified"]:
            return None
        applied = root / "verified-activation.json"
        if not applied.is_file():
            return "INSPECTION_BATCH_ACTIVATION_REQUIRED"
        activation = read(applied)
        if (applied.is_symlink() or activation.get("benchmark") != report["sha256"]
                or activation.get("slots") != 2 or read(lane / "worker-status.json").get("inspection_slots") != 2):
            raise ValueError("SWE3_BATCH_ACTIVATION_UNBOUND")
        return None
    if window["deadline"] < time.time() + pending["min_reservation_seconds"]:
        return "AWAITING_INSPECTION_BATCH_RESERVATION"
    unit = pending["worker_unit"]
    if not re.fullmatch(r"[a-z0-9][a-z0-9_.-]+\.service", unit):
        raise ValueError("SWE3_BATCH_WORKER_UNIT_INVALID")
    show = subprocess.check_output(["systemctl", "--user", "show", unit, "-p", "MainPID", "-p", "ActiveState",
                                    "-p", "ExecStart"], text=True, timeout=8)
    systemd = dict(line.split("=", 1) for line in show.splitlines() if "=" in line)
    wrapper = Path(pending["qualified_start"])
    if (str(wrapper) not in systemd.get("ExecStart", "") or wrapper.is_symlink()
            or hashlib.sha256(wrapper.read_bytes()).hexdigest() != pending["qualified_start_sha256"]):
        raise ValueError("SWE3_BATCH_WORKER_START_UNBOUND")
    request_path = root / "boundary-request.json"
    restart_path = root / "boundary-restart.json"
    marker = worker / "finish"
    stop = {"window": window["revision"], "run": rid}
    if request_path.is_file() and read(request_path) != stop:
        return "AWAITING_INSPECTION_BATCH_QUALIFICATION"
    if systemd.get("MainPID", "0") != "0":
        if read(lane / "worker-status.json").get("state") == "READY" and not restart_path.is_file():
            if marker.exists() and (not request_path.is_file() or read(marker) != stop):
                raise ValueError("SWE3_BATCH_WORKER_ALREADY_DRAINING")
            enqueue(request_path, stop)
            enqueue(marker, stop)
        return "AWAITING_INSPECTION_BATCH_QUALIFICATION"
    if (request_path.is_file() and read(request_path) == stop
            and systemd.get("ActiveState") in {"inactive", "failed"}
            and read(lane / "worker-status.json").get("state") == "RELEASED"):
        if marker.is_file():
            if read(marker) != stop:
                raise ValueError("SWE3_BATCH_WORKER_RELEASE_UNBOUND")
            marker.unlink()
        enqueue(restart_path, stop)
        subprocess.run(["systemctl", "--user", "start", unit], check=True, timeout=20)
    return "AWAITING_INSPECTION_BATCH_QUALIFICATION"


def module_review_runtime(lane, orders, prior, rid, selected):
    """Apply qualified engineering corrections after the pilot's own handoff verifies."""
    binding = lane / "qualified-module-review" / (prior.name + ".json")
    if not binding.exists():
        return selected
    change = read(binding)
    if change["previous"] != prior.name or change["previous_source"] != selected.name or change["fabro_run_id"] != rid:
        raise ValueError("SWE3_MODULE_REVIEW_CORRECTION_UNBOUND")
    candidate = checked_source(lane, change["source"])
    if candidate == selected or not change["corrections"] or not all(
        qualified_capa(orders, prior.name, capa, revision, candidate.name) for capa, revision in change["corrections"].items()
    ):
        raise ValueError("SWE3_MODULE_REVIEW_CORRECTION_UNQUALIFIED")

    changed = runtime_changes(lane, selected, candidate)
    review_files = {
        "config/factory/swe3-module-rules.yaml",
        "factory/python/forge_factory/brownfield/delivery.py",
        "factory/python/forge_factory/lrtx/swe3_design.py",
        "factory/python/forge_factory/lrtx/swe3_disposition.py",
        "factory/python/forge_factory/lrtx/swe3_order.py",
        "factory/python/forge_factory/lrtx/swe3_phase.py",
        "factory/python/forge_factory/lrtx/swe3_review.py",
        "factory/python/forge_factory/lrtx/swe3_floor.py",
        "factory/python/forge_factory/lrtx/swe3_floor_items.py",
        "factory/python/forge_factory/lrtx/swe3_module.py",
        "factory/python/forge_factory/lrtx/swe3_rework.py",
        "factory/python/forge_factory/lrtx/swe3_sources.py",
        "factory/python/forge_factory/lrtx/swe3_tasks.py",
        "factory/python/forge_factory/lrtx/swe3_verification.py",
        "factory/python/forge_factory/lrtx/swe3_vendor.py",
        "factory/python/forge_factory/lrtx/swe3_workproducts.py",
    }
    if not changed.intersection(review_files) or any(
        path not in review_files and not path.startswith("factory/python/tests/") for path in changed
    ):
        raise ValueError("SWE3_MODULE_REVIEW_CORRECTION_SCOPE")
    return candidate


def tick(lane, supervisor, product):
    with (lane / "worker/.admission.lock").open("a") as guard:
        fcntl.flock(guard, fcntl.LOCK_EX)
        return intake(lane, supervisor, product)


def reviewed_handoff(selected, prior, *, allow_blocked=False):
    os.environ["FORGE_REPO_ROOT"] = str(selected)
    sys.path.insert(0, str(selected / "factory/python"))
    from forge_factory.lrtx import swe3_disposition
    from forge_factory.lrtx.swe3_order import load_order

    detail = prior / "detailed-design"
    verifier = swe3_disposition.verified_handoff if allow_blocked else swe3_disposition.accepted_handoff
    return load_order(detail), verifier(detail)


def module_accepted(order, verdict):
    return (
        not order["pilot_operations"]
        and order["through"] == "handoff"
        and verdict["scope_count"] == order["scope_count"] == order["total_operations"] > 0
        and verdict["package_status"] == "REVIEW_CANDIDATE"
        and verdict["phase_outcome"] in ("PASS", "PASS_WITH_OPEN_FINDINGS")
        and verdict["handoff_to"] == "SWE.4"
        and not verdict["holds"]
    )


def dispatch_scoped_draft_repairs(lane, request, prior, rid):
    detail = prior / "detailed-design"
    pending = False
    for path in (detail / "draft-recovery").glob("*/request.json"):
        if (path.parent / "completed.json").exists():
            continue
        candidate = read(path)
        grant_path = path.parent / "grant.json"
        eligible = candidate.get("state") == "REQUESTED" or (path.parent / "maintainer-correction.json").is_file()
        if eligible and (not grant_path.exists() or read(grant_path).get("request") != candidate.get("sha256")):
            pending = True
            break
    if not pending:
        return False
    selected = checked_source(lane, request["source"])
    if not (selected / "factory/python/forge_factory/lrtx/swe3_task_recovery.py").is_file():
        raise ValueError("SWE3_DRAFT_RECOVERY_RUNTIME_UNBOUND")
    code = (
        "import sys; from pathlib import Path; "
        "from forge_factory.lrtx.swe3_order import load_order; "
        "from forge_factory.lrtx.swe3_task_recovery import dispatch; "
        "from forge_factory.reliability.capa import CapaRegistry; "
        "from forge_factory.reliability.policy import load; from forge_factory.reliability.store import CREStore; "
        "root=Path(sys.argv[1]); registry=CapaRegistry(CREStore(),load()) if any(root.glob('draft-recovery/*/maintainer-correction.json')) else None; "
        "print(dispatch(root, load_order(root), sys.argv[2], registry))"
    )
    environment = {**os.environ, "FORGE_REPO_ROOT": str(selected), "PYTHONPATH": str(selected / "factory/python")}
    result = subprocess.check_output([sys.executable, "-B", "-c", code, str(detail), rid], env=environment,
                                     text=True, timeout=30)
    return int(result.strip()) > 0


def intake(lane, supervisor, product):
    lane, supervisor = lane.resolve(), supervisor.resolve()
    continuation = lane / "window-continuation.json"
    if continuation.is_file() and read(continuation)["phase"] in ("DRAIN", "RELEASE", "RESERVE", "RESTORE"):
        return "AWAITING_APPROVED_WINDOW_CONTINUATION"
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
    native = None
    with sqlite3.connect(native_db.as_uri() + "?mode=ro", uri=True) as db:
        row = db.execute("SELECT status FROM runs WHERE id=?", (rid,)).fetchone()
        if not row or row[0] not in ("failed", "succeeded"):
            if row and row[0] == "running" and dispatch_scoped_draft_repairs(lane, request, prior, rid):
                return "SCOPED_DRAFT_REPAIR_DISPATCHED"
            return "AWAITING_NATIVE_MODULE" if module else "AWAITING_NATIVE_PILOT"
        if row[0] == "failed":
            native = native_watchdog(db, rid)
            if record_native_gap(prior, native):
                return NATIVE_GAP_DEFERRED
        if module and row[0] == "succeeded":
            order, verdict = reviewed_handoff(checked_source(lane, request["source"]), prior)
            if not module_accepted(order, verdict):
                raise ValueError("SWE3_MODULE_WITHOUT_REVIEWED_FULL_HANDOFF")
            return "MODULE_ACCEPTED"
        if db.execute("SELECT 1 FROM runs WHERE status NOT IN ('succeeded','failed','archived') LIMIT 1").fetchone():
            return "GPU_ORDER_ACTIVE"
    window_path = supervisor / "WINDOW.json"
    if not window_path.exists():
        return "AWAITING_GPU_WINDOW"
    window = read(window_path)
    if (
        not window.get("STOP")
        or window["deadline"] < time.time() + 900
        or read(supervisor / "state.json").get("window") != window
    ):
        return "AWAITING_GPU_WINDOW"
    if blocked := inspection_batch_gate(lane, worker, window, rid):
        return blocked
    if read(lane / "worker-status.json").get("state") != "READY":
        return "AWAITING_GPU_WINDOW"
    seq = int(last.stem.split("-", 1)[0]) + 1
    if row[0] == "failed":
        replacement = corrected_request(lane, orders, prior, request, rid, native)
        if not replacement:
            return "QUALIFIED_CORRECTION_REQUIRED"
        enqueue(last.parent / f"{seq:02d}-verified-correction.json", replacement)
        return "QUALIFIED_RETRY_QUEUED"
    selected = checked_source(lane, request["source"])
    order, verdict = reviewed_handoff(selected, prior)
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
    chosen = module_review_runtime(lane, orders, prior, rid, selected)
    enqueue(path, {"work_order": product, "previous": prior.name, "through": "handoff", "source": chosen.name})
    return "MODULE_QUEUED"


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("lane", type=Path)
    cli.add_argument("deployer", type=Path)
    cli.add_argument("product")
    args = cli.parse_args()
    print(tick(args.lane, args.deployer, args.product))
