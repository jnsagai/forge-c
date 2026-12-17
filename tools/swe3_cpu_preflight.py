"""Recheck immutable SWE.3 operation and diagram checkpoints without calling either model."""

import argparse
import json
import os
import sys
import time
from contextlib import ExitStack
from pathlib import Path
from uuid import uuid4

from forge_factory.afo.durable import immutable_json
from forge_factory.common import sha256_bytes, sha256_file, utc_now
from forge_factory.lrtx import structured, swe3_design as design, swe3_phase as phase, swe3_tasks as tasks
from forge_factory.lrtx import swe3_preflight_progress as progress
from forge_factory.lrtx.heterogeneous_preflight import (
    ATTEMPT_SCHEMA, COMPLETE, POINTER_SCHEMA, REPORT_SCHEMA, CycleCancelled, CycleTimeout, ManagedOutput, Policy,
    Resources, SnapshotChanged, WorkerBusy, admission, checkpoint, completion_matches, lease, read_sealed,
    require_ordinary_namespace, require_ordinary_output, runtime_fingerprints, worker_directory,
)
from forge_factory.lrtx.swe3_order import load_order
from forge_factory.reliability.parallel import ordered_map


class ContractCheck:
    def __init__(self, answer):
        self.answer = answer
        self.issues = []

    def perform(self, role, task, instructions, sources, schema, verify, **kwargs):
        self.issues = structured.validate(self.answer, schema) or verify(self.answer)
        return {"answer": self.answer}


def checkpoints(detail, order):
    seen = set()
    for unit in order["units"]:
        uid, component = unit["id"], unit["component"]
        for operation in (row["operation"] for row in unit["operations"]):
            scope = f"{uid}-{operation}"
            for kind in ("operation-contract", "operation-specifications"):
                if (detail / "stages" / f"unit-{scope}-{kind}.json").exists():
                    yield kind, unit, operation, phase.checkpoint(detail, order, scope, kind)
        for scope, kind in ((uid, "static"), (uid, "dynamic"), (component, "static")):
            if (scope, kind) in seen or not (detail / "stages" / f"unit-{scope}-{kind}.json").exists():
                continue
            seen.add((scope, kind))
            receipt = phase.checkpoint(detail, order, scope, kind)
            for view, body in ({f"{scope}-static": receipt} if "answer" in receipt else receipt).items():
                yield "diagram", unit, view, body


def preflight(detail, output, jobs):
    require_ordinary_output(output)
    with lease(output.parent / "worker.lock") as owned:
        if not owned:
            raise WorkerBusy("PREFLIGHT_WORKER_LEASE_BUSY")
        require_ordinary_output(output)
        return _preflight(detail, output, jobs)


def _result_directory(path):
    require_ordinary_output(path)
    with progress._directory(path.parent) as parent:
        try:
            os.mkdir(path.name, mode=0o700, dir_fd=parent)
        except FileExistsError:
            pass
        flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
        os.close(os.open(path.name, flags, dir_fd=parent))


def _result_record(path, *, sync=False):
    require_ordinary_output(path)
    with progress._directory(path.parent) as directory:
        try:
            record = read_sealed(path.name, sync=sync, dir_fd=directory)
        except FileNotFoundError:
            return None
        if sync:
            os.fsync(directory)
        return record


def _save_result(path, record):
    require_ordinary_output(path)
    with progress._directory(path.parent) as directory:
        progress._save(directory, path.name, record)


def _save_attempt(path, record):
    require_ordinary_output(path)
    with progress._directory(path.parent) as directory:
        immutable_json(Path(f"/proc/self/fd/{directory}") / path.name, record)


def _preflight(detail, output, jobs, *, checks_per_cycle=None, boundary=None, store=None):
    order = load_order(detail)
    entries = list(checkpoints(detail, order))
    if boundary:
        boundary()
        if not entries:
            return {"result": "NO_READY_CHECKPOINTS", "order": order["order_sha256"], "rows": [],
                    "pending_checks": 0, "model_calls": 0}
    bundle = phase.open_sources(Path(order["architecture"]), Path(order["source"]))
    if bundle["handoff"]["receipt_sha256"] != order["input_receipt"]:
        raise ValueError("SWE.3 preflight admission evidence changed")
    has_diagram = any(kind == "diagram" for kind, *_ in entries)
    if store is not None:
        mkdir, read, write = store.mkdir, store.read, store.write
        jar_digest = store.jar_digest if has_diagram else None
    else:
        mkdir, read, write = _result_directory, _result_record, _save_result
        jar = design.plantuml_jar() if has_diagram else None
        jar_digest = sha256_file(jar) if jar else None
    runtime = runtime_fingerprints(Path(__file__))
    runtime["plantuml"] = jar_digest
    identity = tasks.identity({"order": order["order_sha256"], "runtime": runtime, "entries": entries})
    location = output / order["order_sha256"]
    if boundary and store is None:
        worker_directory(location)
        worker_directory(location / "checks")
    for path in (output, location, location / "checks"):
        mkdir(path)
    report_path = location / f"{identity}.json"
    if (report := read(report_path)) is not None:
        if report.get("input") != identity or report.get("order") != order["order_sha256"]:
            raise SnapshotChanged("PREFLIGHT_REPORT_SCOPE_MISMATCH")
        if boundary:
            rows = report.get("rows")
            if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
                raise SnapshotChanged("PREFLIGHT_REPORT_SCOPE_MISMATCH")
            actual = [(row.get("kind"), row.get("name"), row.get("input")) for row in rows]
            expected = [(kind, name, tasks.identity(receipt)) for kind, _, name, receipt in entries]
            if report.get("runtime") != runtime or actual != expected:
                raise SnapshotChanged("PREFLIGHT_REPORT_SCOPE_MISMATCH")
        if store is not None:
            store.check_snapshot(entries, order)
        return report if not boundary else {**report, "cached_checks": len(entries), "pending_checks": 0}

    def binding(entry):
        kind, unit, name, receipt = entry
        receipt_hash = tasks.identity(receipt)
        key = tasks.identity({"runtime": runtime, "order": order["order_sha256"], "kind": kind,
                              "unit": unit["id"], "name": name, "input": receipt_hash})
        return receipt_hash, location / "checks" / f"{key}.json"

    def check(entry, receipt_hash, cache):
        if boundary:
            boundary()
        kind, unit, name, receipt = entry
        answer = receipt["answer"]
        issues, item_count, svg_digest = [], 0, None
        if kind == "operation-contract":
            audit = ContractCheck(answer)
            design.design_operation(audit, bundle, unit, name)
            issues = audit.issues
        elif kind == "operation-specifications":
            code = design.operation_sources(bundle, name)["code"]
            for position, item in enumerate(answer["items"], 1):
                item_count += 1
                for issue in (*design.specification_authority_issues(bundle, name, item, code),
                              *design.specification_behavior_issues(bundle, name, item, code)):
                    issues.append(f"{position}:{issue}")
        else:
            try:
                text = design.diagram_source(answer)
                svg = design.render_diagram(text) if store is None else store.render(text)
                svg_digest = sha256_bytes(svg)
            except (OSError, RuntimeError, ValueError) as exc:
                issues.append(str(exc))
        row = {"kind": kind, "name": name, "input": receipt_hash, "items": item_count,
               "svg_sha256": svg_digest, "issues": issues}
        sealed_row = {**row, "sha256": tasks.identity(row)}
        if boundary:
            boundary()
        write(cache, sealed_row)
        return sealed_row

    work = []
    cached = {}
    for position, entry in enumerate(entries):
        kind, _, name, _ = entry
        receipt_hash, cache = binding(entry)
        if (record := read(cache)) is not None:
            if (record.get("kind"), record.get("name"), record.get("input")) != (kind, name, receipt_hash):
                raise SnapshotChanged("PREFLIGHT_CACHE_SCOPE_MISMATCH")
            cached[position] = record
        elif checks_per_cycle is None or len(work) < checks_per_cycle:
            work.append((position, entry, receipt_hash, cache))
    checked = dict(ordered_map(lambda work_item: (work_item[0], check(*work_item[1:])), work, jobs=jobs))
    indexed = cached | checked
    results = [indexed[i] for i in sorted(indexed)]
    pending = len(entries) - len(results)
    if boundary:
        boundary()
        if load_order(detail)["order_sha256"] != order["order_sha256"]:
            raise SnapshotChanged("PREFLIGHT_ORDER_VERSION_CHANGED")
        versions = {(kind, unit["id"], name): tasks.identity(receipt)
                    for kind, unit, name, receipt in checkpoints(detail, order)}
        for i in indexed:
            kind, unit, name, receipt = entries[i]
            if versions.get((kind, unit["id"], name)) != tasks.identity(receipt):
                raise SnapshotChanged("PREFLIGHT_ARTIFACT_VERSION_CHANGED")
        if pending:
            return {"result": "BACKLOG", "order": order["order_sha256"], "rows": results,
                    "model_calls": 0, "cached_checks": len(cached), "pending_checks": pending}
    body = {"schema": REPORT_SCHEMA, "order": order["order_sha256"], "input": identity,
            "runtime": runtime, "model_calls": 0, "rows": results,
            "result": "FINDINGS" if any(row["issues"] for row in results) else "PASS"}
    report = {**body, "sha256": tasks.identity(body)}
    if store is not None:
        store.write(report_path, report, entries=entries, order=order)
    else:
        write(report_path, report)
    return report if not boundary else {**report, "cached_checks": len(cached), "pending_checks": 0}


def run_lane(detail, output, policy_path, *, active_only=False):
    try:
        require_ordinary_namespace(output)
    except ManagedOutput as exc:
        return {"status": "FAILED", "reason": str(exc), "backend": "cpu", "model_calls": 0}
    policy = Policy.load(policy_path)
    resources = Resources.sample() if policy.enabled else None
    reason = admission(policy, resources)

    def finished():
        return active_only and any((detail / terminal).is_file() for terminal in ("offline_review.json", "offline_gap.json"))

    if reason or finished():
        return {"status": reason or "NO_ACTIVE_WORK", "backend": "cpu", "model_calls": 0}

    with ExitStack() as stack:
        try:
            require_ordinary_output(output)
            owned = stack.enter_context(lease(output.parent / "worker.lock"))
            if not owned:
                return {"status": "LEASE_BUSY", "backend": "cpu", "model_calls": 0}
            require_ordinary_output(output)
            worker_directory(output, create=True)
            worker_directory(output / "attempts", create=True)
        except ManagedOutput as exc:
            return {"status": "FAILED", "reason": str(exc), "backend": "cpu", "model_calls": 0}
        except (OSError, RuntimeError, ValueError):
            return {"status": "FAILED", "reason": "PREFLIGHT_EVIDENCE_PATH_INVALID", "backend": "cpu", "model_calls": 0}
        started = time.monotonic()
        deadline = started + policy.deadline_seconds
        attempt = uuid4().hex
        failure_path = output / "last-failure.json"
        # Queue bookkeeping may use observed versions. Published evidence always binds the sealed bytes.
        observed = []
        for path in sorted(detail.glob("stages/*.json")):
            try:
                version = path.stat()
                observed.append((path.name, version.st_ino, version.st_size, version.st_mtime_ns))
            except FileNotFoundError:
                continue
        input_version = tasks.identity({"workspace": str(detail), "policy": policy.model_dump(), "stages": observed})
        try:
            previous = _result_record(failure_path) or {}
        except (OSError, ValueError):
            return {"status": "FAILURE_LEDGER_INVALID", "backend": "cpu", "model_calls": 0}
        consecutive = previous.get("failures", 0) if previous.get("input_version") == input_version else 0
        if type(consecutive) is not int or consecutive < 0:
            return {"status": "FAILURE_LEDGER_INVALID", "backend": "cpu", "model_calls": 0}
        if consecutive >= policy.maximum_failures:
            return {"status": "QUARANTINED", "backend": "cpu", "model_calls": 0,
                    "input_version": input_version, "failures": consecutive}

        def boundary():
            checkpoint(deadline)
            if not Policy.load(policy_path).enabled:
                raise CycleCancelled("PREFLIGHT_DISABLED_DURING_CYCLE")
            if finished():
                raise CycleCancelled("NATIVE_WORK_ORDER_FINISHED")

        record = {
            "schema": ATTEMPT_SCHEMA, "attempt": attempt, "backend": "cpu", "model_calls": 0, "resources": vars(resources),
        }
        try:
            report = _preflight(detail, output, policy.workers, checks_per_cycle=policy.checks_per_cycle, boundary=boundary)
            record.update(status=report["result"], order=report["order"], evidence_sha256=report.get("sha256"),
                          checked=len(report["rows"]), pending=report["pending_checks"], cached=report.get("cached_checks", 0))
            if report.get("sha256"):
                record["input_sha256"] = report["input"]
                location = output / report["order"]
                original_report = _result_record(location / f"{report['input']}.json", sync=True)
                if original_report is None or not completion_matches(original_report, record):
                    raise SnapshotChanged("PREFLIGHT_REPORT_SCOPE_MISMATCH")
                boundary()
        except CycleCancelled as exc:
            record.update(status="CANCELLED", reason=str(exc))
        except CycleTimeout as exc:
            record.update(status="TIMED_OUT", reason=str(exc))
        except SnapshotChanged as exc:
            record.update(status="VERSION_CONFLICT", reason=str(exc))
        except (OSError, RuntimeError, ValueError) as exc:
            record.update(status="FAILED", reason=type(exc).__name__)
        record.update(finished_at=utc_now(), elapsed_seconds=round(time.monotonic() - started, 6))
        witness = tasks.identity(record)
        try:
            _save_attempt(output / "attempts" / f"{attempt}.json", {**record, "sha256": witness})
        except (OSError, ValueError):
            record.update(status="FAILED", reason="PREFLIGHT_ATTEMPT_WRITE_FAILED")
        if record["status"] in COMPLETE:
            pointer = {"schema": POINTER_SCHEMA, "order": record["order"], "input": record["input_sha256"],
                       "receipt": record["evidence_sha256"], "attempt": attempt, "attempt_sha256": witness}
            try:
                boundary()
                _save_result(output / record["order"] / "latest.json", {**pointer, "sha256": tasks.identity(pointer)})
            except CycleCancelled as exc:
                record.update(status="CANCELLED", reason=str(exc))
            except CycleTimeout as exc:
                record.update(status="TIMED_OUT", reason=str(exc))
            except (OSError, ValueError):
                record.update(status="FAILED", reason="PREFLIGHT_POINTER_WRITE_FAILED")
        failed = record["status"] in {"FAILED", "TIMED_OUT"}
        if failed or consecutive:
            marker = {"input_version": input_version, "failures": consecutive + 1 if failed else 0, "attempt": attempt}
            try:
                _save_result(failure_path, {**marker, "sha256": tasks.identity(marker)})
            except (OSError, ValueError):
                record.update(status="FAILED", reason="PREFLIGHT_FAILURE_LEDGER_WRITE_FAILED")
        return record


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("detail")
    parser.add_argument("output")
    parser.add_argument("--jobs", type=int, default=12)
    parser.add_argument("--active-only", action="store_true")
    parser.add_argument("--lane-policy", type=Path, help="Run the optional resource-aware preflight lane")
    parser.add_argument("--reader", choices=("attach", "detach"), help="Set the private order's progress attachment")
    parser.add_argument("--report", help="Exact sealed report digest for attach")
    parser.add_argument("--managed-wait", help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    detail_path = Path(args.detail)
    output_path = Path(args.output)
    if args.managed_wait:
        if args.reader or args.lane_policy or args.report or args.active_only:
            parser.error("The managed wait entry is exclusive")
        try:
            from forge_factory.lrtx.swe3_preflight_service import wait_entry

            if str(detail_path) != args.detail or str(output_path) != args.output:
                raise progress.Unavailable()
            return wait_entry(detail_path, output_path, args.managed_wait)
        except (OSError, KeyError, TypeError, ValueError, RuntimeError) as exc:
            print(str(exc), file=sys.stderr, flush=True)
            return 2
    if args.reader:
        if args.lane_policy or args.active_only or (args.reader == "attach") != bool(args.report):
            parser.error("Attach requires --report. Reader commands run separately from worker cycles.")
        try:
            if str(detail_path) != args.detail or str(output_path) != args.output:
                raise progress.Unavailable()
            state = progress.change_reader(detail_path, output_path, args.reader, args.report)
        except (OSError, KeyError, TypeError, ValueError, RuntimeError) as exc:
            print(str(exc), file=sys.stderr, flush=True)
            return 2
        print(json.dumps(state, sort_keys=True), flush=True)
        return 0
    if args.report:
        parser.error("--report requires --reader attach")
    os.umask(0o077)
    try:
        require_ordinary_namespace(output_path)
    except ManagedOutput as exc:
        print(str(exc), file=sys.stderr, flush=True)
        return 2
    detail = detail_path.resolve(strict=not args.lane_policy)
    resolved_output = output_path.resolve()
    if resolved_output == detail.parent or resolved_output.is_relative_to(detail.parent):
        parser.error("Preflight evidence must be stored outside the native work order")
    if args.lane_policy:
        record = run_lane(detail, output_path.absolute(), args.lane_policy, active_only=args.active_only)
        print(json.dumps(record, sort_keys=True), flush=True)
        return 2 if record["status"] in {"FAILED", "VERSION_CONFLICT", "TIMED_OUT", "FAILURE_LEDGER_INVALID"} else 0
    if args.active_only and any((detail / terminal).is_file() for terminal in ("offline_review.json", "offline_gap.json")):
        return
    try:
        report = preflight(detail, output_path.absolute(), args.jobs)
    except WorkerBusy:
        return 0
    except (OSError, ValueError) as exc:
        print(str(exc), file=sys.stderr, flush=True)
        return 2
    print(report["result"], len(report["rows"]), report["sha256"], flush=True)


if __name__ == "__main__":
    raise SystemExit(main())
