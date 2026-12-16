#!/usr/bin/env python3
"""Qualify a scheduled inspection benchmark before restarting an idle native worker."""

import argparse
import os
import re
import subprocess
import sys
from pathlib import Path

from forge_factory.common import sha256_file
from forge_factory.lrtx import swe3_tasks as tasks


def bound_file(config, key):
    path = Path(config[key])
    expected = config[key + "_sha256"]
    if path.is_symlink() or not path.is_file() or sha256_file(path) != expected:
        raise ValueError(f"SWE3_BATCH_{key.upper()}_CHANGED")
    return path


def run_trial(cfg, *, preflight=False):
    trial = bound_file(cfg, "trial")
    trial_config = bound_file(cfg, "trial_config")
    source = Path(cfg["trial_repo"])
    if not (source / "factory/python/forge_factory/lrtx/swe3_batch_comparison.py").is_file():
        raise ValueError("SWE3_BATCH_TRIAL_REPO_MISSING")
    trial_env = {**os.environ, "PYTHONPATH": str(source / "factory/python"), "FORGE_REPO_ROOT": cfg["trial_runtime"]}
    command = [sys.executable, "-B", str(trial), str(trial_config)]
    if preflight:
        subprocess.run([*command, "--preflight"], env=trial_env, check=True, timeout=30)
        return
    result = trial_config.parent / "benchmark-result.json"
    if not result.is_file():
        outcome = subprocess.run(command, env=trial_env, check=False, capture_output=True, text=True)
        if outcome.returncode:
            category = next(iter(re.findall(r"\bSWE3_BATCH_[A-Z_]{1,60}\b", outcome.stderr)), "TRIAL_EXIT")
            print(f"SWE3_BATCH_TRIAL_DEFERRED {category}", flush=True)
        elif outcome.stdout.strip() in {"SWE3_BATCH_QUALIFIED", "SWE3_BATCH_NOT_QUALIFIED", "SWE3_BATCH_EXECUTION_FAILED"}:
            print(outcome.stdout.strip(), flush=True)


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--preflight", action="store_true")
    cli.add_argument("config", type=Path)
    args = cli.parse_args(argv)
    cfg = tasks.read(args.config)
    worker = bound_file(cfg, "worker")
    if args.preflight:
        run_trial(cfg, preflight=True)
        return
    try:
        run_trial(cfg)
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        print(f"SWE3_BATCH_TRIAL_DEFERRED {type(exc).__name__}", flush=True)
    os.execv(sys.executable, [sys.executable, "-Bu", str(worker)])


if __name__ == "__main__":
    main()
