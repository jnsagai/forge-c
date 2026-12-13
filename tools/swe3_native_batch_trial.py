#!/usr/bin/env python3
"""Run the sealed SWE.3 batch comparison inside a retired owner's private GPU reservation."""

import argparse
import json
import os
import re
import signal
import socket
import sqlite3
import subprocess
import sys
import threading
import time
from contextlib import ExitStack, closing
from pathlib import Path
from urllib.request import Request, urlopen

from forge_factory.afo.line_launcher import gpu_lock
from forge_factory.common import sha256_file, utc_now
from forge_factory.lrtx import profile, swe3_batch_comparison as batch, swe3_tasks as tasks


PORTS = (11474, 11475, 11476)
ARM_TIMEOUT = 1200
LOAD_TIMEOUT = 180
SETUP_TIMEOUT = 360
AUTHOR_ROTATION_TIMEOUT = 480
RESERVATION_DRAIN = 900
MIN_FREE_MIB = 512
SLOT_EVENT = re.compile(r"\b(launch_slot_|release):\s+id\s+(\d+)\s*\|\s*task\s+(-?\d+)\b")


def gpu(field, *, devices="gpu"):
    return subprocess.check_output(
        ["nvidia-smi", f"--query-{devices}={field}", "--format=csv,noheader,nounits"],
        text=True, timeout=8,
    ).strip()


def checked_lease(cfg, *, until):
    depot = Path(cfg["deployer"])
    lease = tasks.read(depot / "WINDOW.json")
    if (lease["id"] != cfg["window_id"] or not re.fullmatch(r"[a-f0-9]{64}", lease.get("STOP", ""))
            or lease["deadline"] < until or tasks.read(depot / "state.json").get("window") != lease):
        raise ValueError("SWE3_BATCH_GPU_LEASE_UNVERIFIED")
    event = None
    with (depot / "log.jsonl").open() as stream:
        for row in map(json.loads, stream):
            if row.get("window") == lease["id"] and row.get("revision") == lease["revision"]:
                event = row
    if not event or event.get("event") != "window_released" or event.get("stop") != lease["STOP"]:
        raise ValueError("SWE3_BATCH_OWNER_RELEASE_UNVERIFIED")
    return lease


def checked_quiet(cfg):
    if socket.if_nameindex() != [(1, "lo")]:
        raise ValueError("SWE3_BATCH_REQUIRES_PRIVATE_LOOPBACK")
    fabro = Path(cfg["fabro_db"])
    with closing(sqlite3.connect(fabro.as_uri() + "?mode=ro", uri=True, timeout=8)) as db:
        if db.execute("SELECT 1 FROM runs WHERE status NOT IN ('failed','succeeded','archived','paused') LIMIT 1").fetchone():
            raise ValueError("SWE3_BATCH_NATIVE_RUN_STILL_ACTIVE")
    line = Path(cfg["line_db"])
    with closing(sqlite3.connect(line.as_uri() + "?mode=ro", uri=True, timeout=8)) as db:
        held = db.execute("SELECT 1 FROM afo_execution_liveness "
                          "WHERE json_extract(record,'$.resource_lease')='HELD' LIMIT 1").fetchone()
        pending = db.execute("SELECT 1 FROM afo_request_ledger "
                             "WHERE state IS NULL OR state!='QUIESCENT' LIMIT 1").fetchone()
        if held or pending or gpu("pid", devices="compute-apps"):
            raise ValueError("SWE3_BATCH_GPU_OR_MANAGED_QUEUE_OCCUPIED")


def get(url):
    with urlopen(url, timeout=5) as response:
        return json.load(response)


def wait_ready(url, process):
    deadline = time.monotonic() + 60
    while process.poll() is None and time.monotonic() < deadline:
        try:
            return get(url)
        except (OSError, ValueError):
            time.sleep(0.5)
    raise ValueError("SWE3_BATCH_SERVICE_NOT_READY")


def stop(process):
    if process.poll() is None:
        os.killpg(process.pid, signal.SIGTERM)
        try:
            process.wait(timeout=12)
        except subprocess.TimeoutExpired:
            os.killpg(process.pid, signal.SIGKILL)
            process.wait()
    if process.stdout:
        process.stdout.close()


def start(cleanup, argv, env, *, capture=False):
    process = subprocess.Popen(argv, env=env, stdout=subprocess.PIPE if capture else subprocess.DEVNULL,
                               stderr=subprocess.STDOUT, text=True, start_new_session=True)
    cleanup.callback(stop, process)
    return process


def observe_slots(stream, metrics):
    active = {}
    for line in stream:
        event = SLOT_EVENT.search(line)
        if not event:
            continue
        kind, slot, task = event[1], int(event[2]), int(event[3])
        if task < 0:
            continue
        if kind == "launch_slot_":
            active[slot] = task
            metrics["max_active"] = max(metrics["max_active"], len(set(active.values())))
        elif active.get(slot) == task:
            del active[slot]


def runtime_arguments():
    settings = {}
    for value in gpu("pid", devices="compute-apps").splitlines():
        if not value.isdecimal():
            continue
        path = Path("/proc") / value / "cmdline"
        if not path.is_file():
            continue
        args = path.read_bytes().strip(b"\0").decode().split("\0")
        for option in ("-np", "-c", "--spec-type", "--spec-draft-n-max", "--cache-type-k", "--cache-type-v"):
            if option in args:
                settings[option] = args[args.index(option) + 1]
    return settings


def model_resident(provider, model):
    status = next((row for row in get(provider + "/api/ps")["models"] if row["name"] == model), {})
    return status.get("size_vram", 0) >= status.get("size", 0) > 0


def expected_arguments(args, slots, context, mtp, cache):
    return (
        args.get("-np") == str(slots) and args.get("-c") == str(context * slots)
        and args.get("--spec-type") == "draft-mtp" and args.get("--spec-draft-n-max") == str(mtp)
        and args.get("--cache-type-k") == args.get("--cache-type-v") == cache
    )


def trial_environment(root, plan, name, context):
    scratch = root / f"arm-state-{name}"
    return {
        **os.environ,
        "FORGE_STATE_DIR": str(scratch),
        "FORGE_DATA_ROOT": str(scratch),
        "FORGE_LRTX_PROFILE": plan["profile"],
        "FORGE_LRTX_CONTEXT_TOKENS": str(context),
        "FORGE_GATEWAY_LIVE_TAP": "",
        "FORGE_GATEWAY_ROUTES": "{}",
    }


def run_arm(root, cfg, plan, profile_data, gpu_id, name, slots, context, *, ollama, cache):
    arm_path = root / f"arm-{name}.json"
    status_path = root / "benchmark-status.json"
    current = {"plan": plan["sha256"], "arm": name, "slots": slots, "context_per_request": context}
    tasks.save(status_path, {**current, "state": "STARTING", "at": utc_now()})
    roles = profile.role_models(profile_data)
    model = roles["inspector"]
    expected = profile_data["models"]["allowed"][model]["digest"]
    provider = f"http://127.0.0.1:{PORTS[0]}"
    metrics = {"max_active": 0}
    memory = []
    sampling = threading.Event()
    trial_env = trial_environment(root, plan, name, context)

    def observe_gpu():
        while not sampling.is_set():
            try:
                memory.append(int(gpu("memory.free")))
            except (OSError, ValueError, subprocess.SubprocessError):
                memory.append(-1)
            sampling.wait(2)

    with ExitStack() as cleanup:
        model_env = {**trial_env, **profile_data["runtime"]["ollama"], "OLLAMA_HOST": f"127.0.0.1:{PORTS[0]}",
                     "OLLAMA_MODELS": cfg["models"], "OLLAMA_KEEP_ALIVE": "30m", "OLLAMA_DEBUG": "0",
                     "OLLAMA_NO_CLOUD": "1", "OLLAMA_KV_CACHE_TYPE": cache,
                     "CUDA_VISIBLE_DEVICES": gpu_id, "OLLAMA_NUM_PARALLEL": str(slots),
                     "OLLAMA_CONTEXT_LENGTH": str(context)}
        model_service = start(cleanup, [ollama, "serve"], model_env, capture=True)
        reader = threading.Thread(target=observe_slots, args=(model_service.stdout, metrics), daemon=True)
        reader.start()
        tags = wait_ready(provider + "/api/tags", model_service)
        observed = {row["name"]: row["digest"] for row in tags["models"]}
        if any(observed.get(role) != profile_data["models"]["allowed"][role]["digest"] for role in roles.values()):
            raise ValueError("SWE3_BATCH_MODEL_DIGEST_CHANGED")
        reasoning = profile_data["gateway"]["reasoning"]
        for port, policy in ((PORTS[1], reasoning), (PORTS[2], {**reasoning, model: {"effort": "none"}})):
            gateway_env = {**trial_env, "FORGE_STATE_DIR": str(root / f"meters-{name}-{port}"),
                           "FORGE_GATEWAY_REQUIRE_GPU": "1", "FORGE_GATEWAY_MAX_INFLIGHT": str(slots),
                           "FORGE_GATEWAY_MAX_QUEUE": str(slots), "FORGE_GATEWAY_MAX_WAIT_S": "60",
                           "FORGE_GATEWAY_DROP_RETRIES": "0", "FORGE_GATEWAY_REQUEST_TIMEOUT_S": "600",
                           "FORGE_GATEWAY_REASONING": json.dumps(policy)}
            gateway = start(cleanup, [sys.executable, "-Bm", "forge_factory.llm_gateway", "--host", "127.0.0.1",
                                      "--port", str(port), "--upstream", provider], gateway_env)
            wait_ready(f"http://127.0.0.1:{port}/health", gateway)
        load_request = Request(provider + "/api/generate", json.dumps({"model": model, "keep_alive": "30m"}).encode(),
                               headers={"Content-Type": "application/json"})
        with urlopen(load_request, timeout=LOAD_TIMEOUT) as response:
            response.read()
        args = runtime_arguments()
        if not expected_arguments(args, slots, context, profile_data["runtime"]["llama_server"]["mtp_draft"], cache):
            raise ValueError(f"SWE3_BATCH_EFFECTIVE_CONFIG_MISMATCH:{name}")
        if not model_resident(provider, model) or int(gpu("memory.free")) < MIN_FREE_MIB:
            raise ValueError(f"SWE3_BATCH_GPU_CAPACITY_NOT_VERIFIED:{name}")
        tasks.save(status_path, {**current, "state": "INSPECTING", "at": utc_now()})
        sampler = threading.Thread(target=observe_gpu, daemon=True)
        sampler.start()
        try:
            env = {**trial_env, "FORGE_LRTX_GATEWAY_URL": f"http://127.0.0.1:{PORTS[1]}/v1",
                   "FORGE_SWE3_INSPECTOR_OUTPUT_RECOVERY_URL": f"http://127.0.0.1:{PORTS[2]}/v1"}
            subprocess.run([sys.executable, "-Bm", "forge_factory.lrtx.swe3_batch_comparison", "arm", cfg["plan"],
                            str(slots), str(context), str(arm_path)], env=env, check=True, timeout=ARM_TIMEOUT)
            resident = model_resident(provider, model)
            args = runtime_arguments()
        finally:
            sampling.set()
            sampler.join(timeout=10)
        author = None
        if name == "candidate-2":
            tasks.save(status_path, {**current, "state": "VERIFYING_AUTHOR_ROTATION", "at": utc_now()})
            evidence = root / "author-transition.json"
            subprocess.run([sys.executable, "-Bm", "forge_factory.lrtx.swe3_batch_comparison", "author-smoke",
                            cfg["plan"], str(evidence)], env=env, check=True,
                           timeout=AUTHOR_ROTATION_TIMEOUT - LOAD_TIMEOUT)
            author = tasks.read(evidence)
            if (author["model"] != roles["author"] or author["plan"] != plan["sha256"]
                    or author["passed"] is not True or not model_resident(provider, roles["author"])):
                raise ValueError("SWE3_BATCH_AUTHOR_GPU_ROUTE_UNVERIFIED")
            with urlopen(load_request, timeout=LOAD_TIMEOUT) as response:
                response.read()
            if not (model_resident(provider, model)
                    and expected_arguments(runtime_arguments(), slots, context,
                                           profile_data["runtime"]["llama_server"]["mtp_draft"], cache)
                    and int(gpu("memory.free")) >= MIN_FREE_MIB):
                raise ValueError("SWE3_BATCH_INSPECTOR_GPU_RETURN_UNVERIFIED")
    reader.join(timeout=5)
    tasks.save(status_path, {**current, "state": "ARM_RECORDED", "at": utc_now()})
    return {"name": name, "arm": tasks.read(arm_path), "args": args, "model": expected, "max_active": metrics["max_active"],
            "min_free_mib": min(memory, default=-1), "on_gpu": resident, "author_rotation": author}


def compare_observed(plan, control, arms, context, caches):
    mtp = control["runtime"]["llama_server"]["mtp_draft"]
    runtime = {
        "source_profile_sha256": plan["profile_sha256"],
        "verified_arms": [row["arm"]["sha256"] for row in arms],
        "observed_slots": [int(row["args"].get("-np", 0)) for row in arms],
        "same_model_precision_and_mtp": len({row["model"] for row in arms}) == 1 and all(
            expected_arguments(row["args"], slots, context, mtp, cache)
            for slots, (row, cache) in enumerate(zip(arms, caches, strict=True), 1)
        ),
        "entire_model_on_gpu": all(row["on_gpu"] for row in arms),
        "gpu_headroom_ok": min(row["min_free_mib"] for row in arms) >= MIN_FREE_MIB,
        "independent_requests_overlapped_on_gpu": arms[1]["max_active"] == 2,
    }
    return {**batch.compare(plan, arms[0]["arm"], arms[1]["arm"], runtime), "runtime": runtime,
            "context_per_request": context, "kv_caches": list(caches),
            "observations": [{key: value for key, value in row.items() if key != "arm"} for row in arms]}


def verified_backends(cfg):
    for key in ("ollama", "legacy_ollama"):
        if key in cfg and key + "_sha256" in cfg and sha256_file(Path(cfg[key])) != cfg[key + "_sha256"]:
            raise ValueError(f"SWE3_BATCH_{key.upper()}_CHANGED")
    if "legacy_ollama" in cfg and not all(re.fullmatch(r"[a-f0-9]{64}", cfg.get(key + "_sha256", ""))
                                         for key in ("ollama", "legacy_ollama")):
        raise ValueError("SWE3_BATCH_UNPINNED_BACKEND")


def qualify(root, cfg, plan, control, gpu_id, context):
    settings = control["runtime"]
    cache = settings["ollama"]["OLLAMA_KV_CACHE_TYPE"]
    args = (root, cfg, plan, control, gpu_id)
    trial = cfg["ollama"]
    arms = [run_arm(*args, f"same-{slots}", slots, context, ollama=trial, cache=cache) for slots in (1, 2)]
    paired = compare_observed(plan, control, arms, context, (cache, cache))
    if "legacy_ollama" not in cfg:
        return paired
    result = {"qualified": False, "concurrency_only": paired}
    if not paired["qualified"]:
        return result
    full = int(settings["context_limit_tokens"])
    deployment = [
        run_arm(*args, "installed-1", 1, full, ollama=cfg["legacy_ollama"], cache=cache),
        run_arm(*args, "candidate-2", 2, full, ollama=trial, cache=cfg["candidate_cache"]),
    ]
    production = compare_observed(plan, control, deployment, full, (cache, cfg["candidate_cache"]))
    return {"qualified": production["qualified"], "concurrency_only": paired, "production_configuration": production}


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--preflight", action="store_true", help="Verify trial configuration without touching the GPU")
    cli.add_argument("config", type=Path)
    args = cli.parse_args(argv)
    cfg = tasks.read(args.config)
    root = args.config.parent
    report = root / "benchmark-result.json"
    if report.exists() or report.is_symlink():
        raise ValueError("SWE3_BATCH_RESULT_ALREADY_EXISTS")
    plan = tasks.read(Path(cfg["plan"]))
    batch.verified_body(plan, "swe3-inspection-batch-cases/1")
    control = profile.load(plan["profile"])
    if not control["local_only"] or control["_sha256"] != plan["profile_sha256"]:
        raise ValueError("SWE3_BATCH_PROFILE_CHANGED")
    context = int(cfg["request_context"])
    if not 1 <= context <= int(control["runtime"]["context_limit_tokens"]):
        raise ValueError("SWE3_BATCH_INVALID_RUNTIME")
    if "legacy_ollama" in cfg and cfg.get("candidate_cache") not in {"q8_0", "f16"}:
        raise ValueError("SWE3_BATCH_INVALID_PRODUCTION_KV_FORMAT")
    verified_backends(cfg)
    arm_count = 4 if "legacy_ollama" in cfg else 2
    rotation_budget = AUTHOR_ROTATION_TIMEOUT if arm_count == 4 else 0
    now = time.time()
    until = now + arm_count * (ARM_TIMEOUT + SETUP_TIMEOUT) + RESERVATION_DRAIN + rotation_budget
    lease = checked_lease(cfg, until=now if args.preflight else until)
    if args.preflight:
        for key in ("plan", "fabro_db", "line_db", "gpu_lock", "models", "ollama"):
            if not Path(cfg[key]).exists():
                raise ValueError(f"SWE3_BATCH_{key.upper()}_MISSING")
        if socket.if_nameindex() != [(1, "lo")]:
            raise ValueError("SWE3_BATCH_REQUIRES_PRIVATE_LOOPBACK")
        print("SWE3_BATCH_PREFLIGHT_VERIFIED")
        return
    checked_quiet(cfg)
    gpu_id = gpu("uuid")
    if not re.fullmatch(r"GPU-[0-9a-f-]+", gpu_id):
        raise ValueError("SWE3_BATCH_EXPECTED_ONE_GPU")
    with gpu_lock(Path(cfg["gpu_lock"])):
        if checked_lease(cfg, until=until) != lease:
            raise ValueError("SWE3_BATCH_GPU_LEASE_CHANGED")
        checked_quiet(cfg)
        try:
            results = qualify(root, cfg, plan, control, gpu_id, context)
        except (OSError, ValueError, StopIteration, subprocess.SubprocessError) as exc:
            failed = {"qualified": False, "plan": plan["sha256"], "execution_error": type(exc).__name__}
            match = re.match(r"SWE3_BATCH_[A-Z_]{1,60}", str(exc))
            if match:
                failed["execution_code"] = match[0]
            tasks.save(report, {**failed, "sha256": tasks.identity(failed)})
            tasks.save(root / "benchmark-status.json", {"state": "EXECUTION_FAILED", **failed, "at": utc_now()})
            print("SWE3_BATCH_EXECUTION_FAILED")
            return
    backends = {name: cfg[name + "_sha256"] for name in ("ollama", "legacy_ollama") if name + "_sha256" in cfg}
    body = {**results, "plan": plan["sha256"], "backend_sha256": backends, "gpu": gpu_id}
    tasks.save(report, {**body, "sha256": tasks.identity(body)})
    tasks.save(root / "benchmark-status.json", {"state": "COMPLETE", "qualified": results["qualified"],
                                              "plan": plan["sha256"], "at": utc_now()})
    print("SWE3_BATCH_QUALIFIED" if results["qualified"] else "SWE3_BATCH_NOT_QUALIFIED")


if __name__ == "__main__":
    main()
