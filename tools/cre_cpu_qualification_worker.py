"""Replay sealed qualification plans with independent CPU resources."""

import argparse
import fcntl
import os
import re
import subprocess
import sys
from pathlib import Path
from tempfile import mkdtemp

from cre_qualification_batch import main as qualifications, sealed
from forge_factory.lrtx import swe3_tasks as tasks


def process_next(root, jobs):
    queue, results = root / "queue", root / "results"
    for folder in (queue, results):
        folder.mkdir(mode=0o700, exist_ok=True)
    with (root / "worker.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return 0
        for plan_path in sorted(queue.glob("*.json")):
            if not re.fullmatch(r"[a-f0-9]{64}", plan_path.stem):
                continue
            fingerprint = plan_path.stem
            target = results / fingerprint
            if target.exists():
                outcome = sealed(target / "result.json")
                if outcome["plan"] != fingerprint:
                    raise ValueError(f"Qualification result rebound: {fingerprint}")
                continue
            if sealed(plan_path)["sha256"] != fingerprint:
                raise ValueError(f"Qualification plan rebound: {fingerprint}")
            attempt = Path(mkdtemp(prefix=f".{fingerprint}-", dir=results))
            log = attempt / "worker.log"
            command = [sys.executable, "-B", str(Path(__file__).resolve().with_name("cre_qualification_batch.py")),
                       str(plan_path), str(attempt), "--jobs", str(jobs)]
            with log.open("wb") as stream:
                status = subprocess.run(command, stdout=stream, stderr=subprocess.STDOUT, check=False).returncode
            result_path = attempt / "result.json"
            if not result_path.exists():
                status = status or 1
                evidence = {"schema": "forge-c/cpu-qualification-execution/1", "plan": fingerprint,
                            "result": "ERROR", "exit_status": status}
                tasks.save(result_path, {**evidence, "sha256": tasks.identity(evidence)})
            outcome = sealed(result_path)
            if outcome["plan"] != fingerprint:
                raise ValueError(f"Qualification result rebound: {fingerprint}")
            attempt.rename(target)
            print(f"{fingerprint} {outcome['result']} {outcome['sha256']}", flush=True)
            return status or int(outcome["result"] != "PASS")
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--jobs", type=int, default=12)
    args = parser.parse_args(argv)
    os.umask(0o077)
    return process_next(args.root.resolve(strict=True), args.jobs)


if __name__ == "__main__":
    raise SystemExit(main())
