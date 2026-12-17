#!/usr/bin/env python3
"""Compare current and optional preflight over the same isolated native checkpoint snapshot."""

import argparse
import json
import math
import os
import statistics
import time
from pathlib import Path
from tempfile import TemporaryDirectory

from forge_factory.common import sha256_file
from forge_factory.lrtx.heterogeneous_preflight import ManagedOutput, Policy, identity, require_ordinary_namespace
from forge_factory.lrtx.swe3_preflight_progress import _directory

from swe3_cpu_preflight import preflight, run_lane


def timings(values):
    ordered = sorted(values)
    return {"median_s": round(statistics.median(ordered), 6),
            "p95_s": round(ordered[math.ceil(0.95 * len(ordered)) - 1], 6)}


def compare(detail, policy, output, repeats, max_cycles):
    require_ordinary_namespace(output)
    rows = []
    for trial in range(1, repeats + 1):
        reports = {}
        with _directory(output.parent) as directory, TemporaryDirectory(
            prefix="forge-evidence-replay-", dir=f"/proc/self/fd/{directory}",
        ) as scratch:
            for arm in (("baseline", "lane") if trial % 2 else ("lane", "baseline")):
                root = Path(scratch).resolve() / arm / "evidence"
                started = time.monotonic()
                if arm == "baseline":
                    reference = preflight(detail, root, 1)
                    status, receipt, checks, cycles = reference["result"], reference["sha256"], len(reference["rows"]), 1
                else:
                    for cycles in range(1, max_cycles + 1):
                        current = run_lane(detail, root, policy)
                        if current["status"] != "BACKLOG":
                            break
                    status, receipt, checks = current["status"], current.get("evidence_sha256"), current.get("checked", 0)
                reports[arm] = {"status": status, "checks": checks, "receipt": receipt, "cycles": cycles,
                                "elapsed_s": round(time.monotonic() - started, 6)}
        baseline, lane = reports["baseline"], reports["lane"]
        equivalent = (baseline["checks"] > 0 and baseline["receipt"] == lane["receipt"]
                      and baseline["status"] == lane["status"] and baseline["checks"] == lane["checks"])
        rows.append({"trial": trial, "equivalent": equivalent, **reports})
    successful = [row for row in rows if row["equivalent"]]
    return {"schema": "forge-c/heterogeneous-preflight-comparison/1", "scope": "offline-deterministic-evidence",
            "policy_sha256": sha256_file(policy), "rows": rows, "all_equivalent": len(successful) == repeats,
            "matching_timings": {arm: timings([row[arm]["elapsed_s"] for row in successful])
                                 for arm in ("baseline", "lane")} if successful else {},
            "accepted_factory_artifacts_per_hour": None}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("detail", type=Path)
    parser.add_argument("--policy", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--repeat", type=int, default=3)
    parser.add_argument("--max-cycles", type=int, default=128)
    args = parser.parse_args()
    try:
        require_ordinary_namespace(args.output)
    except ManagedOutput as exc:
        parser.error(str(exc))
    detail, output = args.detail.resolve(strict=True), args.output.resolve()
    if output.is_relative_to(detail.parent) or args.repeat < 1 or args.max_cycles < 1:
        parser.error("Require a report outside the work order and positive repeat and cycle limits")
    if not Policy.load(args.policy).enabled:
        parser.error("Enable the CPU evidence lane in the isolated benchmark policy")
    try:
        require_ordinary_namespace(args.output)
        with _directory(args.output.absolute().parent) as directory:
            fd = os.open(output.name, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600, dir_fd=directory)
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                body = compare(detail, args.policy, output, args.repeat, args.max_cycles)
                json.dump({**body, "sha256": identity(body)}, handle, indent=2, sort_keys=True)
                handle.write("\n")
    except (ManagedOutput, OSError) as exc:
        parser.error(str(exc))
    return 0 if body["all_equivalent"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
