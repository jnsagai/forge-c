"""Run frozen CRE qualification cases with bounded CPU workers and a private RAM ledger."""

import argparse
import json
import os
import shutil
import threading
import time
from pathlib import Path
from tempfile import TemporaryDirectory

from forge_factory.common import canonical_json, sha256_bytes
from forge_factory.lrtx import swe3_tasks as tasks
from forge_factory.reliability import isolation, parallel, reproduce
from forge_factory.reliability.policy import load as load_policy
from forge_factory.reliability.store import CREStore


def sealed(path):
    if path.is_symlink():
        raise ValueError(f"Qualification evidence must be a regular file: {path.name}")
    record = json.loads(path.read_bytes())
    if record.get("sha256") != sha256_bytes(canonical_json({k: v for k, v in record.items() if k != "sha256"})):
        raise ValueError(f"Qualification evidence changed: {path.name}")
    return record


def load_cases(plan, baseline):
    cases = {}
    for location, selected in plan["manifests"].items():
        manifest, issues = reproduce.load_manifest(Path(location))
        if issues or set(selected) - manifest.keys() or cases.keys() & set(selected):
            raise ValueError(f"Incomplete or duplicate frozen cases: {Path(location).name}")
        for case in selected:
            if manifest[case]["sha256"] != selected[case]:
                raise ValueError(f"Frozen reproducer changed: {case}")
            cases[case] = manifest[case]
    if not cases or set(cases) != baseline.keys():
        raise ValueError("The batch does not cover the sealed regression set")
    return cases


def verify_batch(plan, baseline, cases, scratch, requested):
    os.environ["FORGE_STATE_DIR"] = str(scratch)
    store = CREStore()
    start = time.monotonic()
    lock = threading.Lock()
    running = peak = 0
    original = reproduce.run

    def measured(*args, **kwargs):
        nonlocal running, peak
        with lock:
            running += 1
            peak = max(peak, running)
        try:
            return original(*args, **kwargs)
        finally:
            with lock:
                running -= 1

    effective = parallel.capacity(requested)
    with reproduce.WorktreePool(Path(plan["repository"])) as worktrees:
        worktrees.get(plan["revision"])
        # Warm the detached source tree once, before the independent sandboxes start.
        reproduce.run = measured
        try:
            rows = reproduce.run_many(store, load_policy(), list(cases), plan["revision"], "REGRESSION",
                                      worktrees, cases, jobs=requested)
        finally:
            reproduce.run = original
    observed = {r["reproducer_id"]: {k: r[k] for k in ("revision", "verdict", "exit_code", "signature")} for r in rows}
    mismatches = sorted(k for k in baseline.keys() | observed.keys() if baseline.get(k) != observed.get(k))
    return {"requested_workers": requested, "effective_workers": effective, "peak_active_workers": peak,
            "elapsed_s": round(time.monotonic() - start, 3), "cases": len(rows), "mismatches": mismatches,
            "result": "PASS" if not mismatches else "FAILED", "rows": rows}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("plan", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--jobs", type=int, default=4)
    parser.add_argument("--comparison", action="store_true", help="Run a serial baseline before the requested batch")
    args = parser.parse_args(argv)
    if isolation.backend() != "bubblewrap":
        raise SystemExit("The qualification batch requires scoped Bubblewrap isolation")
    os.umask(0o077)
    plan = sealed(args.plan)
    if plan["schema"] != "forge-c/cpu-qualification-plan/1":
        raise ValueError("Unexpected CPU qualification plan schema")
    prior = sealed(Path(plan["baseline"]))
    baseline_revision = plan.get("baseline_revision", plan["revision"])
    if prior["sha256"] != plan["baseline_sha256"] or prior["revision"] != baseline_revision:
        raise ValueError("The sealed qualification baseline changed")
    if any(row["revision"] != baseline_revision for row in prior["regression"].values()):
        raise ValueError("The sealed baseline contains results from a different revision")
    baseline = {r["reproducer_id"]: {"revision": plan["revision"], **{k: r[k] for k in ("verdict", "exit_code", "signature")}}
                for r in prior["regression"].values()}
    if any(row["verdict"] != "SYMPTOM_ABSENT" for row in baseline.values()):
        raise ValueError("The existing qualification includes an unresolved regression")
    cases = load_cases(plan, baseline)
    output = args.output.resolve()
    output.mkdir(mode=0o700, parents=True, exist_ok=True)
    if (output / "result.json").exists():
        raise ValueError("A sealed result already exists at this output location")
    arms = (1, args.jobs) if args.comparison and args.jobs != 1 else (args.jobs,)
    actual = []
    for jobs in arms:
        with TemporaryDirectory(prefix="forge-c-cre-ledger-", dir="/dev/shm") as temp:
            scratch = Path(temp)
            result = verify_batch(plan, baseline, cases, scratch, jobs)
            target = output / f"workers-{jobs}"
            target.mkdir(mode=0o700)
            shutil.copytree(scratch / "reliability" / "reproducers", target / "logs")
            if any(sha256_bytes((target / "logs" / (row["run_id"] + ".log")).read_bytes()) != row["log_sha256"]
                   for row in result["rows"]):
                raise ValueError("Qualification log transfer did not preserve the evidence")
            tasks.save(target / "result.json", {**result, "sha256": tasks.identity(result)})
            actual.append({k: v for k, v in result.items() if k != "rows"})
    report = {"schema": "forge-c/cpu-qualification-result/1", "plan": plan["sha256"], "revision": plan["revision"],
              "baseline_revision": baseline_revision, "baseline_sha256": prior["sha256"],
              "arms": actual, "sandbox": isolation.level(), "temporary_ledger": "tmpfs",
              "result": "PASS" if all(arm["result"] == "PASS" for arm in actual) else "FAILED"}
    tasks.save(output / "result.json", {**report, "sha256": tasks.identity(report)})
    print(json.dumps(report), flush=True)
    return int(report["result"] != "PASS")


if __name__ == "__main__":
    raise SystemExit(main())
