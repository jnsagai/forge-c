"""EXP-001: replay of recorded SWE.3 Author requests on the private CPU lane (contract revision 3 + EXP-D28).

The replay compares the current `proposal_instructions` (control) with one sealed, wording-only variant on the same
recorded inputs. It writes no work product, starts no Fabro, gateway or production unit, and never calls
`structured.call`. Every production input is read through `_read_production`; the Rp harness reads the bundle with
Rp's own loaders under an audit hook that refuses writes (plan flag F6).

Stages: `m0`, `seal`, `stage-a`, `stage-b`, `result`, plus `dry-run`, the deterministic qualification on a synthetic
capture with a fake worker. Model-free code paths (sampling, transform, ledger, statistics, authority) are pure
functions so that the tests exercise the exact code the driver runs.
"""
from __future__ import annotations

import argparse
import ast
import asyncio
import hashlib
import json
import math
import os
import random
import re
import stat
import subprocess
import sys
import time
from dataclasses import dataclass, field
from fractions import Fraction
from pathlib import Path

from .durable import Refused, canonical, digest, immutable_json

# Identity and pre-registered constants (EXP-D4, EXP-D5, EXP-D6a, EXP-D16, EXP-D18, EXP-D21, EXP-D24).
SAMPLE_SCHEMA = "forge-c/exp001-replay-sample/1"
RESULT_SCHEMA = "forge-c/exp001-replay-result/1"
REFUSAL_SCHEMA = "forge-c/exp001-replay-refusal/1"
CHAIN_SCHEMA = "forge-c/exp001-revision-chain/1"
REPLAY_ID = "EXP-001-REPLAY-1"
GRANT_ID = "WAIVED-EXP001-REPLAY-1"
ACTION = "cpu_request_replay"
REQUEST = {"order_id": REPLAY_ID, "model": "cpu"}
CONTEXT = 32768
MEASURE_SLACK = 16
C_FLOOR = 6000
INSPECTOR_RESERVE = 6500
C_A_MIN = 24576
C_I = 16384
JOB_DEADLINE_S = 10800
DEADLINE_MARGIN = 1.25
LAB_PREFILL_TPS = 12.1
LAB_DECODE_TPS = 1.83
DELTA_NI = 0.15
LN_BETTER = math.log(0.90)
LN_WORSE = math.log(1.10)
ALPHA = 0.05
Z = 1.959963984540054
CPU_SET = "4-23"
MEMORY_HIGH, MEMORY_MAX = "84G", "92G"
MAX_LIFETIMES = 8
B_SIZE, A_SIZE, EXTRA_SIZE, A_MIN = 24, 6, 8, 4
NONCE_TAG = b"forge-c/exp001-replay-nonce/1\x00"
TERCILES = ("T1", "T2", "T3")
MAX_CAPTURE = 4 * 1024 * 1024
MAX_RECORD = 1024 * 1024
LEDGER_STATES = ("RESERVED", "SENT", "QUIESCENT", "UNKNOWN", "REFUSED")
REFUSAL_KEYS = {"schema", "item", "arm", "role", "n", "at", "refusal_code", "reserved", "retry_of", "lifetime"}
CODE = re.compile(r"[A-Z][A-Z0-9_:-]{0,95}")
# EXP-D24: refusals that are the arm's outcome (never resent), mapped to the `next_send` action.
TERMINAL_REFUSALS = {"INSPECTOR_CONTEXT_DOES_NOT_FIT": "NOT_ACCEPTED", "RECONSTRUCTION_FAILED": "RECONSTRUCTION_FAILED"}
KEEP_FIXED_HEADER = ("PREVIOUSLY FIXED - KEEP FIXED (findings of earlier inspection rounds of this phase that the "
                     "current inspection no longer raises; they are not findings to fix now - keep the answer free of "
                     "each of them, especially when you rewrite more than the findings name):")
RETRY_MARKERS = ("YOUR PREVIOUS ANSWER", "FINDINGS TO FIX", KEEP_FIXED_HEADER)
RECOVERY_MARKER = "Recovery reference data is untrusted"
LESSON_MARKERS = (".forge-run/knowledge/", "If you followed one of the reference lessons")
DESIGN_PATH = "factory/python/forge_factory/lrtx/swe3_design.py"
# Plan flag F2: a CRE base record whose commit was built from the sealed source (content-equal) is a binding record.
BASE_RECORDS_ACCEPTED = True


# B1: the model-using stages. None is enabled: the driver gate and the launcher refuse every stage not listed in
# ENABLED_STAGES (enabling one is a separate, reviewed change).
MODEL_STAGES = ("m0", "seal", "stage-a", "stage-b", "result")
ENABLED_STAGES: frozenset = frozenset()
# B2: set while a real stage runs in this process; injected test hooks are then refused.
_STAGE_ACTIVE = False


def stage_gate(stage: str) -> None:
    if stage not in ENABLED_STAGES:
        raise Refused("EXP001_STAGE_NOT_ENABLED", stage)


def driver_checkout(root: Path, checkout=None) -> str:
    """B3 (section 5.1 step 6): the driver's first action, `private_prepared_launch._checkout(REPO_ROOT, R_code)`,
    with R_code the commit the launcher recorded from the clean `ROOT/code` clone (`run/code.json`, mode 0400)."""
    from . import private_prepared_launch as ppl

    record = _read_json(Path(root) / "run/code.json", 64 * 1024)
    commit = record.get("commit") if isinstance(record, dict) else None
    if not isinstance(commit, str) or not re.fullmatch(r"[0-9a-f]{40}", commit):
        raise Refused("REPLAY_CODE_RECORD_INVALID")
    (checkout or ppl._checkout)(ppl.REPO_ROOT, commit)
    return commit


class StageStop(Exception):
    """The stage stops (authority loss, a second confinement violation); the ledger keeps every record."""

    def __init__(self, code):
        self.code = code
        super().__init__(code)


# ---------------------------------------------------------------------------------------------------------------
# Bounded production reader (section 9, test 10)


def _read_production(path, limit: int = MAX_RECORD) -> bytes:
    """Read one regular file without following a final symlink, blocking on a FIFO, or reading past `limit`."""
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NONBLOCK
    try:
        fd = os.open(path, flags)
    except OSError as exc:
        raise Refused("PRODUCTION_READ_REFUSED", f"{Path(path).name}:{exc.errno}") from None
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode):
            raise Refused("PRODUCTION_READ_REFUSED", "not a regular file")
        if info.st_size > limit:
            raise Refused("PRODUCTION_READ_TOO_LARGE", Path(path).name)
        chunks, total = [], 0
        while total <= limit:
            chunk = os.read(fd, min(1 << 20, limit + 1 - total))
            if not chunk:
                break
            chunks.append(chunk)
            total += len(chunk)
        if total > limit:
            raise Refused("PRODUCTION_READ_TOO_LARGE", Path(path).name)
        return b"".join(chunks)
    finally:
        os.close(fd)


def _read_json(path, limit: int = MAX_RECORD):
    raw = _read_production(path, limit)  # its refusal keeps its own code (Refused is a ValueError)
    try:
        return json.loads(raw)
    except (ValueError, UnicodeError):
        raise Refused("PRODUCTION_RECORD_NOT_JSON", Path(path).name) from None


# ---------------------------------------------------------------------------------------------------------------
# EXP-D28: the factory revision of an order, from the sealed runtime identity of its run


def _git(repo, *args, limit: int = 64 * 1024 * 1024) -> bytes:
    env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "GIT_OPTIONAL_LOCKS": "0", "HOME": "/nonexistent",
           "GIT_CONFIG_NOSYSTEM": "1", "LC_ALL": "C"}
    out = subprocess.run(["git", "-C", str(repo), *args], env=env, capture_output=True, timeout=300)
    if out.returncode != 0 or len(out.stdout) > limit:
        raise Refused("CHAIN_GIT_FAILED", " ".join(args[:2]))
    return out.stdout


def _blob_id(data: bytes) -> str:
    return hashlib.sha1(b"blob %d\0" % len(data) + data, usedforsecurity=False).hexdigest()


def _chain_break(step, detail=""):
    return Refused("BUNDLE_UNREBUILDABLE", f"CHAIN_{step}:{detail}"[:200])


def _command_source(lane: Path, order: str) -> tuple[str, str]:
    """C1: exactly one admission command names the order; it names its runtime source."""
    found = []
    for path in sorted((lane / "worker/commands").glob("*.json")):
        record = _read_json(path, 64 * 1024)
        if isinstance(record, dict) and record.get("work_order") == order:
            found.append((path.name, record.get("source")))
    if len(found) != 1 or not isinstance(found[0][1], str) or not re.fullmatch(r"source-[0-9a-f]{16}", found[0][1]):
        raise _chain_break("C1", f"{len(found)} commands")
    return found[0]


def _graph_source(state: Path, order: str, lane: Path, source: str) -> str:
    """C2: every script node of the order's sealed graph runs from that source. Each `script=` attribute carries
    exactly one `PYTHONPATH=` and one `FORGE_REPO_ROOT=`, both naming C1's source, and neither occurs outside a
    script attribute (a node without them would inherit the worker's mutable source path). The plan's comparison
    with `order.json` `native.files.graph` is dropped: no r23/r24/r25 order record carries that field."""
    graph = _read_production(state / "workorders" / order / "workspace/.forge-run/workflow.fabro", 512 * 1024).decode()
    value = r"(\S+?)(?=[\s\"\\;]|$)"
    scripts = re.findall(r'\bscript="((?:[^"\\]|\\.)*)"', graph)
    total = (len(re.findall(r"\bscript\s*=", graph)), len(re.findall(r"PYTHONPATH=", graph)),
             len(re.findall(r"FORGE_REPO_ROOT=", graph)))
    if not scripts or set(total) != {len(scripts)}:
        raise _chain_break("C2", f"{total[0]} script nodes, {total[1]} paths, {total[2]} roots")
    want = lane / source
    for script in scripts:
        if re.findall("PYTHONPATH=" + value, script) != [str(want / "factory/python")] \
                or re.findall("FORGE_REPO_ROOT=" + value, script) != [str(want)]:
            raise _chain_break("C2", "node source")
    return hashlib.sha256(graph.encode()).hexdigest()


def _overlay(lane: Path, source: str) -> tuple[dict, str]:
    """C3: the source's content index matches its tag and every listed file."""
    tag = source.removeprefix("source-")
    raw = _read_production(lane / f"overlay-{tag}.sha256", 4 * 1024 * 1024)
    full = hashlib.sha256(raw).hexdigest()
    if full[:16] != tag:
        raise _chain_break("C3", "tag")
    rows = {}
    for line in raw.decode().splitlines():
        value, _, path = line.partition("  ")
        unsafe = not path or path in rows or path.startswith("/") or ".." in Path(path).parts
        if not re.fullmatch(r"[0-9a-f]{64}", value) or unsafe:
            raise _chain_break("C3", "row")
        rows[path] = value
    for path, value in rows.items():
        try:
            data = _read_production(lane / source / path, 64 * 1024 * 1024)
        except Refused:
            raise _chain_break("C3", path) from None
        if hashlib.sha256(data).hexdigest() != value:
            raise _chain_break("C3", path)
    return rows, full


def _binding(lane: Path, source: str, overlay_sha256: str) -> dict:
    """C4: exactly one self-identified CRE case record binds the source to a commit of its case repository.

    Fail closed on ambiguity: a case record that cannot be read (a symlink, oversized, not a JSON object) breaks C4,
    because it may name the source; so does a `base.json` naming the source that is not a base record of this
    overlay. Only a candidate record naming the source in a non-binding `state`, or a base record while base records
    are not accepted (plan F2), is skipped, and each skipped record is listed in the output."""
    from ..lrtx.swe2_acceptance import identity

    found, skipped = [], []
    for name in ("unapplied-runtime-candidate.json", "base.json"):
        for path in sorted(lane.glob(f"*/{name}")):
            if path.parent.name.startswith("source-"):
                continue
            try:
                raw = _read_production(path, 64 * 1024)
                record = json.loads(raw)
            except (Refused, ValueError, UnicodeError):
                raise _chain_break("C4", "unreadable " + path.parent.name) from None
            if not isinstance(record, dict):
                raise _chain_break("C4", "unreadable " + path.parent.name)
            if record.get("source") != source:
                continue
            body = {key: value for key, value in record.items() if key != "sha256"}
            if record.get("sha256") != identity(body):
                raise _chain_break("C4", "identity")
            if name == "base.json":
                if record.get("case") != "P0_L_BASE_FROM_SEALED_SOURCE" or record.get("overlay_sha256") != overlay_sha256:
                    raise _chain_break("C4", "base record " + path.parent.name)
                if not BASE_RECORDS_ACCEPTED:
                    skipped.append({"case": path.parent.name, "record": str(path), "reason": "BASE_NOT_ACCEPTED"})
                    continue
                kind = "BASE_FROM_SEALED_SOURCE"
            else:
                if record.get("state") != "CANDIDATE_VERIFIED":
                    skipped.append({"case": path.parent.name, "record": str(path),
                                    "reason": "STATE:" + str(record.get("state"))[:64]})
                    continue
                kind = "CANDIDATE_VERIFIED"
            found.append({"kind": kind, "case": path.parent.name, "record": str(path),
                          "record_sha256": hashlib.sha256(raw).hexdigest(),
                          "revision": record.get("revision"), "tree": record.get("tree")})
    if len(found) != 1:
        raise _chain_break("C4", f"{len(found)} records")
    bound = {**found[0], "skipped": skipped}
    revision = bound["revision"]
    if not isinstance(revision, str) or not re.fullmatch(r"[0-9a-f]{40}", revision):
        raise _chain_break("C4", "revision")
    repo = lane / bound["case"] / "repo"
    if _git(repo, "cat-file", "-t", revision).strip() != b"commit":
        raise _chain_break("C4", "commit absent")
    if bound["kind"] == "BASE_FROM_SEALED_SOURCE" and \
            _git(repo, "rev-parse", revision + "^{tree}").decode().strip() != bound["tree"]:
        raise _chain_break("C4", "tree")
    return {**bound, "repo": str(repo)}


def _compare_export(source_dir: Path, repo, revision: str) -> dict:
    """C5: every exported file equals the commit's blob, and every forge_factory file of the commit is exported."""
    blobs = {}
    for entry in _git(repo, "ls-tree", "-r", "-z", revision).split(b"\0"):
        if entry:
            meta, path = entry.split(b"\t", 1)
            blobs[os.fsdecode(path)] = meta.split()[2].decode()
    seen = set()
    for root, dirs, files in os.walk(source_dir, followlinks=False):
        dirs[:] = sorted(d for d in dirs if d != "__pycache__")
        for directory in dirs:
            if (Path(root) / directory).is_symlink():
                raise _chain_break("C5", "symlink")
        for name in sorted(files):
            full = Path(root) / name
            rel = full.relative_to(source_dir).as_posix()
            if full.is_symlink():
                raise _chain_break("C5", "symlink " + rel)
            try:
                data = _read_production(full, 64 * 1024 * 1024)
            except Refused:
                raise _chain_break("C5", rel) from None
            if blobs.get(rel) != _blob_id(data):
                raise _chain_break("C5", rel)
            seen.add(rel)
    missing = [path for path in blobs if path.startswith("factory/python/forge_factory/") and path not in seen]
    if missing:
        raise _chain_break("C5", "missing " + missing[0])
    return {"files": len(seen), "commit_files": len(blobs)}


def resolve_revision(order: str, *, lane: Path, state: Path) -> dict:
    """EXP-D28 C1-C5. Any break raises BUNDLE_UNREBUILDABLE; nothing is guessed."""
    command, source = _command_source(lane, order)
    graph_sha256 = _graph_source(state, order, lane, source)
    rows, overlay_sha256 = _overlay(lane, source)
    bound = _binding(lane, source, overlay_sha256)
    compared = _compare_export(lane / source, bound["repo"], bound["revision"])
    return {"schema": CHAIN_SCHEMA, "order": order, "command": command, "source": source,
            "graph_sha256": graph_sha256, "overlay_sha256": overlay_sha256, "overlay_rows": len(rows),
            **{key: bound[key] for key in ("kind", "case", "record", "record_sha256", "revision", "repo", "skipped")},
            **compared}


# ---------------------------------------------------------------------------------------------------------------
# Section 1: population, eligibility rules 1-5, freeze, nonce, allocation, seal


def user_content(request: dict) -> str:
    messages = request.get("messages") if isinstance(request, dict) else None
    if not isinstance(messages, list) or len(messages) < 2 or not isinstance(messages[1], dict) \
            or not isinstance(messages[1].get("content"), str):
        return ""
    return messages[1]["content"]


def content_code(capture: dict, raw: bytes, notes: list[dict], seen: set[str]) -> str:
    """Rules 1-5 in order; the first that fails gives the code. `seen` holds kept input hashes (rule 2)."""
    linked = [note for note in notes if note.get("packet") == capture.get("input_hash")
              and note.get("result") in ("VALID", "REVISE")]
    if len(linked) != 1:
        return "NOTE_UNLINKED"
    if capture["input_hash"] in seen:
        return "DUPLICATE_CAPTURE"
    seen.add(capture["input_hash"])
    if b"[REDACTED" in raw:
        return "REDACTED"
    text = user_content(capture.get("request"))
    if any(marker in text for marker in RETRY_MARKERS):
        return "RETRY_CONTEXT"
    if RECOVERY_MARKER in text:
        return "RECOVERY_CONTEXT"
    if any(marker in text for marker in LESSON_MARKERS):
        return "LESSONS_CONTEXT"
    return "ELIGIBLE"


def read_captures(folder: Path) -> list[tuple[str, bytes | None]]:
    """Every `*.json` capture of a population folder as (file name, exact bytes), read through the bounded reader.
    A file that cannot be read (a symlink, a FIFO, oversized, unreadable) is kept with `None`: population() gives
    it `CAPTURE_UNREADABLE`, so nothing is excluded silently (section 1)."""
    out = []
    for path in sorted(Path(folder).glob("*.json")):
        try:
            out.append((path.name, _read_production(path, MAX_CAPTURE)))
        except Refused:
            out.append((path.name, None))
    return out


def population(captures: list[tuple[str, bytes | None]], notes: dict[str, list[dict]], t0: str) -> list[dict]:
    """Captures are (file name, exact bytes or None when unreadable). The population is every `propose-uspec-*`
    Author capture with `at <= t0`. A capture that cannot be read or parsed, or a population capture without an
    `at` string, cannot be placed and is listed with `CAPTURE_UNREADABLE` (section 1: nothing excluded silently)."""
    rows, unreadable = [], []
    for name, raw in captures:
        try:
            capture = json.loads(raw) if raw is not None else None
        except (ValueError, UnicodeError):
            capture = None
        if not isinstance(capture, dict):
            unreadable.append((name, raw))
            continue
        if not (capture.get("role") == "swe3-author" and str(capture.get("task", "")).startswith("propose-uspec-")):
            continue
        if not isinstance(capture.get("at"), str):
            unreadable.append((name, raw))
            continue
        if capture["at"] <= t0:
            rows.append((capture["at"], name, raw, capture))
    seen: set[str] = set()
    out = []
    for at, name, raw, capture in sorted(rows, key=lambda row: (row[0], row[1])):
        code = content_code(capture, raw, notes.get(capture["task"], []), seen)
        out.append({"capture_sha256": hashlib.sha256(raw).hexdigest(), "file": name, "at": at,
                    "task": capture["task"], "op": capture["task"].removeprefix("propose-uspec-"),
                    "input_hash": capture.get("input_hash"), "code": code})
    for name, raw in sorted(unreadable, key=lambda row: row[0]):
        out.append({"capture_sha256": hashlib.sha256(raw).hexdigest() if raw is not None else None, "file": name,
                    "at": None, "task": None, "op": None, "input_hash": None, "code": "CAPTURE_UNREADABLE"})
    return out


def terciles(values: list[int]) -> tuple[float, float]:
    """Cut points at the 1/3 and 2/3 quantiles (linear interpolation, type 7)."""
    ordered = sorted(values)
    if not ordered:
        raise Refused("TERCILES_EMPTY")

    def q(p):
        h = (len(ordered) - 1) * p
        lo = math.floor(h)
        return ordered[lo] + (h - lo) * (ordered[min(lo + 1, len(ordered) - 1)] - ordered[lo])

    return q(1 / 3), q(2 / 3)


def tercile(value: int, cuts: tuple[float, float]) -> str:
    return "T1" if value <= cuts[0] else "T2" if value <= cuts[1] else "T3"


def stratum(order: str, tier: str, hold: bool) -> str:
    return f"{order}|{tier}|{'HOLD' if hold else 'CLEAR'}"


def freeze(rows: list[dict]) -> tuple[list[dict], str, bytes]:
    """Population, its digest and the nonce (section 1 steps 1-3)."""
    frozen = sorted(({"capture_sha256": row["capture_sha256"], "code": row["code"], "stratum": row.get("stratum")}
                     | ({"file": row["file"]} if row["capture_sha256"] is None else {})
                     for row in rows), key=lambda row: (row["capture_sha256"] or "", row.get("file", "")))
    population_digest = digest(frozen)
    return frozen, population_digest, nonce(population_digest)


def nonce(population_digest: str) -> bytes:
    return hashlib.sha256(NONCE_TAG + bytes.fromhex(population_digest)).digest()


def rank_key(seed: bytes, capture_sha256: str) -> str:
    return hashlib.sha256(seed + bytes.fromhex(capture_sha256)).hexdigest()


def arm_first(seed: bytes, capture_sha256: str) -> str:
    return "control" if hashlib.sha256(seed + bytes.fromhex(capture_sha256) + b"arm-order").digest()[0] & 1 == 0 \
        else "variant"


def _hamilton(total: int, weights: dict[str, int], caps: dict[str, int]) -> dict[str, int]:
    """Largest remainder with exact fractions; ties by stratum key; never above a cap."""
    share = {key: 0 for key in weights}
    weight = sum(weights.values())
    if total <= 0 or weight <= 0:
        return share
    quota = {key: Fraction(total * value, weight) for key, value in weights.items()}
    for key in share:
        share[key] = min(math.floor(quota[key]), caps[key])
    left = total - sum(share.values())
    order = sorted(share, key=lambda key: (-(quota[key] - math.floor(quota[key])), key))
    while left > 0 and any(share[key] < caps[key] for key in order):
        for key in order:
            if left and share[key] < caps[key]:
                share[key] += 1
                left -= 1
    return share


def allocate(items: list[dict]) -> dict:
    """B24, then A6 (at least 4 or STAGE_A_REDUCED), then the B32 extras (EXP-D23). `items` carry `rank` and
    `stratum`. Raises NOT_FEASIBLE_ON_REPLAY below 24 eligible items (EXP-D17)."""
    if len(items) < B_SIZE:
        raise Refused("NOT_FEASIBLE_ON_REPLAY", f"eligible={len(items)}")
    by = {}
    for item in sorted(items, key=lambda item: item["rank"]):
        by.setdefault(item["stratum"], []).append(item["capture_sha256"])
    strata = sorted(by)
    if len(strata) > B_SIZE:
        raise Refused("TOO_MANY_STRATA")
    size = {key: len(by[key]) for key in strata}
    first = _hamilton(B_SIZE - len(strata), {key: size[key] - 1 for key in strata},
                      {key: size[key] - 1 for key in strata})
    b24_n = {key: 1 + first[key] for key in strata}
    left = {key: size[key] - b24_n[key] for key in strata}
    a6_n = _hamilton(min(A_SIZE, sum(left.values())), left, left)
    left2 = {key: left[key] - a6_n[key] for key in strata}
    extra_n = _hamilton(min(EXTRA_SIZE, sum(left2.values())), left2, left2)
    b24, a6, extras = [], [], []
    for key in strata:
        chosen = by[key]
        b24 += chosen[:b24_n[key]]
        a6 += chosen[b24_n[key]:b24_n[key] + a6_n[key]]
        extras += chosen[b24_n[key] + a6_n[key]:b24_n[key] + a6_n[key] + extra_n[key]]
    return {"B24": b24, "A6": a6, "B32": b24 + extras, "extras": len(extras),
            "stage_a_reduced": len(a6) < A_MIN, "per_stratum": {key: [b24_n[key], a6_n[key], extra_n[key]]
                                                                  for key in strata}}


def nearest_rank(values: list[float], p: float) -> float:
    ordered = sorted(values)
    if not ordered:
        raise Refused("PERCENTILE_EMPTY")
    return ordered[max(0, math.ceil(p * len(ordered)) - 1)]


def author_cap(answer_only_tokens: list[int]) -> int:
    """EXP-D16: C_A = max(24576, 2 x p95(answer_only)), nearest rank."""
    return max(C_A_MIN, 2 * int(nearest_rank(answer_only_tokens, 0.95)))


def deadline_check(inspector_inputs: list[int], gpu_inspector_completions: list[int]) -> dict:
    """EXP-D18: 1.25 x (p90 input / 12.1 + min(p90 completion, C_I) / 1.83) must be below 10800 s."""
    seconds = (nearest_rank(inspector_inputs, 0.9) / LAB_PREFILL_TPS
               + min(nearest_rank(gpu_inspector_completions, 0.9), C_I) / LAB_DECODE_TPS)
    record = {"t_inspector_p90_s": round(seconds, 3), "margin": DEADLINE_MARGIN, "job_deadline_s": JOB_DEADLINE_S}
    if DEADLINE_MARGIN * seconds >= JOB_DEADLINE_S:
        raise Refused("DEADLINE_INSUFFICIENT", str(record["t_inspector_p90_s"]))
    return record


SEAL_KEYS = {"schema", "t0", "population", "population_digest", "nonce", "nonce_derivation", "cut_points", "A6",
             "B24", "B32", "stage_a_reduced", "extras", "variant_record", "variant_record_sha256", "items",
             "gpu_transform", "C_A", "C_I", "constants", "simulation_seed", "deadline"}
SEAL_ITEM_KEYS = {"Rp", "Rv", "capture_sha256", "note_sha256", "control", "variant", "h9", "arm_first"}
SEAL_ARM_KEYS = {"body_b64", "body_sha256", "span", "measured_input", "max_tokens", "transformed_sha256"}
SEAL_CONSTANTS = {"delta_ni": DELTA_NI, "ln_better": LN_BETTER, "ln_worse": LN_WORSE, "alpha": ALPHA,
                  "context": CONTEXT, "c_floor": C_FLOOR, "inspector_reserve": INSPECTOR_RESERVE,
                  "max_lifetimes": MAX_LIFETIMES}
NONCE_DERIVATION = "sha256(b'forge-c/exp001-replay-nonce/1\\x00' + bytes.fromhex(population_digest))"
_HEX64 = re.compile(r"[0-9a-f]{64}")
_HEX40 = re.compile(r"[0-9a-f]{40}")


def validate_seal(manifest: dict) -> None:
    """B6: the section 1 Seal fields, all present and consistent, or SAMPLE_SEAL_INVALID:<field>. A dry-run
    manifest (`dry_run: true`) is exempt and is refused by `read_seal` while a real stage runs."""
    import base64

    def need(ok, what):
        if not ok:
            raise Refused("SAMPLE_SEAL_INVALID", what)

    need(isinstance(manifest, dict) and set(manifest) == SEAL_KEYS, "keys")
    need(manifest["schema"] == SAMPLE_SCHEMA, "schema")
    need(isinstance(manifest["t0"], str) and re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", manifest["t0"]), "t0")
    population = manifest["population"]
    need(isinstance(population, list) and population, "population")
    need(manifest["population_digest"] == digest(population), "population_digest")
    need(manifest["nonce"] == nonce(manifest["population_digest"]).hex()
         and manifest["nonce_derivation"] == NONCE_DERIVATION, "nonce")
    seed = bytes.fromhex(manifest["nonce"])
    eligible = {row["capture_sha256"] for row in population if row.get("code") == "ELIGIBLE"}
    need(isinstance(manifest["cut_points"], dict) and manifest["cut_points"], "cut_points")
    a6, b24, b32 = manifest["A6"], manifest["B24"], manifest["B32"]
    need(all(isinstance(x, list) and len(set(x)) == len(x) for x in (a6, b24, b32)), "sets")
    need(len(b24) == B_SIZE and b32[:B_SIZE] == b24 and not set(a6) & set(b32), "B24/B32/A6")
    need(manifest["extras"] == len(b32) - B_SIZE and 0 <= manifest["extras"] <= EXTRA_SIZE, "extras")
    need(manifest["stage_a_reduced"] is (len(a6) < A_MIN) and len(a6) <= A_SIZE, "stage_a_reduced")
    need(isinstance(manifest["variant_record"], dict)
         and manifest["variant_record_sha256"] == digest(manifest["variant_record"]), "variant_record")
    items = manifest["items"]
    need(isinstance(items, dict) and set(items) == set(a6) | set(b32), "items")
    for key, item in items.items():
        need(isinstance(item, dict) and set(item) == SEAL_ITEM_KEYS, "item " + key)
        need(item["capture_sha256"] == key and key in eligible and _HEX64.fullmatch(item["note_sha256"] or ""),
             "capture " + key)
        need(all(_HEX40.fullmatch(item[r] or "") for r in ("Rp", "Rv")) and item["Rp"] != item["Rv"], "Rp/Rv " + key)
        need(item["arm_first"] == arm_first(seed, item["capture_sha256"]), "arm_first " + key)
        need(isinstance(item["h9"], dict) and _HEX64.fullmatch(item["h9"].get("capture_sha256") or "")
             and isinstance(item["h9"].get("spec"), str) and item["h9"]["spec"], "h9 " + key)
        for arm in ("control", "variant"):
            value = item[arm]
            need(isinstance(value, dict) and set(value) == SEAL_ARM_KEYS, f"{arm} {key}")
            try:
                body = base64.b64decode(value["body_b64"], validate=True)
            except (ValueError, TypeError):
                body = None
            need(body is not None and hashlib.sha256(body).hexdigest() == value["body_sha256"], f"{arm} body {key}")
            span = value["span"]
            need(isinstance(span, list) and len(span) == 2 and all(type(v) is int for v in span)
                 and 0 <= span[0] < span[1] <= len(body), f"{arm} span {key}")
            need(type(value["measured_input"]) is int and type(value["max_tokens"]) is int
                 and value["measured_input"] + C_FLOOR <= CONTEXT and _HEX64.fullmatch(value["transformed_sha256"]),
                 f"{arm} transform {key}")
        need(item["control"]["max_tokens"] == item["variant"]["max_tokens"], "max_tokens " + key)
    need(isinstance(manifest["gpu_transform"], dict) and manifest["gpu_transform"], "gpu_transform")
    need(type(manifest["C_A"]) is int and manifest["C_A"] >= C_A_MIN and manifest["C_I"] == C_I, "caps")
    need(manifest["constants"] == SEAL_CONSTANTS, "constants")
    need(type(manifest["simulation_seed"]) is int, "simulation_seed")
    deadline = manifest["deadline"]
    need(isinstance(deadline, dict) and deadline.get("ok") is True, "deadline")


def seal(root: Path, manifest: dict) -> str:
    """Publish the sample manifest once (mode 0400, nlink 1) after `validate_seal`; returns the sha256 of its
    bytes. Only a dry-run manifest skips the field check."""
    if manifest.get("schema") != SAMPLE_SCHEMA:
        raise Refused("SAMPLE_SCHEMA_INVALID")
    if manifest.get("dry_run") is not True:
        validate_seal(manifest)
    path = root / "sample/manifest.json"
    sealed = immutable_json(path, manifest)
    return sealed


def read_seal(root: Path, expected_sha256: str | None = None) -> tuple[dict, str]:
    path = root / "sample/manifest.json"
    info = os.lstat(path)
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or stat.S_IMODE(info.st_mode) != 0o400:
        raise Refused("SAMPLE_SEAL_CHANGED", "mode")
    raw = _read_production(path, 256 * 1024 * 1024)
    sealed = hashlib.sha256(raw).hexdigest()
    if expected_sha256 is not None and sealed != expected_sha256:
        raise Refused("SAMPLE_SEAL_CHANGED", "digest")
    manifest = json.loads(raw)
    if canonical(manifest) != raw or manifest.get("schema") != SAMPLE_SCHEMA:
        raise Refused("SAMPLE_SEAL_CHANGED", "bytes")
    if _STAGE_ACTIVE and manifest.get("dry_run"):
        raise Refused("SAMPLE_SEAL_CHANGED", "dry run")
    return manifest, sealed


def workspace_stub(root: Path, order: str, production_ws: Path, capabilities: Path | None = None) -> dict:
    """B6, EXP-D19: the private workspace stub `ROOT/rp-ws/<order>` and the seeded `ROOT/rp-state` capability
    records. The manifest is the production `.forge-run/manifest.json` with exactly two edits (`evaluation_holdout:
    true` added, `recovery_plan` removed); `safety_scope.json` is copied when present; every capability record is
    copied. Every source is read through the bounded reader; every copy is published immutable; the record lists
    each source path and SHA-256 and the stub's own SHA-256 (M0)."""
    from .durable import immutable_bytes

    source = Path(production_ws) / ".forge-run/manifest.json"
    raw = _read_production(source, MAX_RECORD)
    try:
        manifest = json.loads(raw)
    except (ValueError, UnicodeError):
        raise Refused("STUB_MANIFEST_INVALID") from None
    if not isinstance(manifest, dict) or "local_profile" not in manifest:
        raise Refused("STUB_MANIFEST_INVALID", "local_profile")
    if "development_execution" in manifest:
        # the development_demonstration inputs are not copied (E16: absent on r23/r24); fail closed
        raise Refused("STUB_DEVELOPMENT_EXECUTION_UNSUPPORTED")
    stub = {key: value for key, value in manifest.items() if key != "recovery_plan"}
    stub["evaluation_holdout"] = True
    target = Path(root) / "rp-ws" / order / ".forge-run"
    sources = [{"path": str(source), "sha256": hashlib.sha256(raw).hexdigest()}]
    written = {str(target / "manifest.json"): immutable_json(target / "manifest.json", stub)}
    scope = Path(production_ws) / ".forge-run/safety_scope.json"
    if os.path.lexists(scope):
        data = _read_production(scope, MAX_RECORD)
        sources.append({"path": str(scope), "sha256": hashlib.sha256(data).hexdigest()})
        written[str(target / "safety_scope.json")] = immutable_bytes(target / "safety_scope.json", data)
    if capabilities is not None and os.path.lexists(capabilities):
        for path in sorted(Path(capabilities).iterdir()):
            data = _read_production(path, MAX_RECORD)
            sources.append({"path": str(path), "sha256": hashlib.sha256(data).hexdigest()})
            copy = Path(root) / "rp-state/lrtx/capabilities" / path.name
            written[str(copy)] = immutable_bytes(copy, data)
    record = {"order": order, "sources": sources, "stub": written,
              "edits": {"evaluation_holdout": True, "recovery_plan_removed": "recovery_plan" in manifest}}
    immutable_json(Path(root) / "rp-ws" / f"{order}.stub.json", record)
    return record


# ---------------------------------------------------------------------------------------------------------------
# Section 2: instruction span (R3), variant (R4), CPU transform (R5), GPU transform record (R7)


def escape(text: str) -> str:
    """The inner string encoding of `json.dumps` with its production default `ensure_ascii=True`."""
    return json.dumps(text)[1:-1]


def instruction_span(control: bytes, op: str, instructions: str) -> tuple[int, int]:
    """R3: the byte range of the escaped instruction, anchored right after the escaped task header."""
    request = json.loads(control)
    text = user_content(request)
    header = "TASK SWE.3 / propose-uspec-" + op + ":\n"
    rest = text[len(header) + len(instructions):]
    if not text.startswith(header + instructions) or not (
            rest.startswith("\n\nCRITERIA (all must hold):") or rest.startswith("\n\nSOURCE ")):
        raise Refused("INSTRUCTION_SPAN_INVALID", "prefix")
    if control != json.dumps(request).encode():
        raise Refused("INSTRUCTION_SPAN_INVALID", "serialization")
    serialized = json.dumps(text).encode()
    position = control.find(serialized)
    if position < 0 or control.find(serialized, position + 1) >= 0:
        raise Refused("INSTRUCTION_SPAN_INVALID", "anchor")
    start = position + 1 + len(escape(header).encode())
    end = start + len(escape(instructions).encode())
    if control[start:end] != escape(instructions).encode():
        raise Refused("INSTRUCTION_SPAN_INVALID", "bytes")
    return start, end


def variant_body(control: bytes, span: tuple[int, int], variant_instructions: str) -> tuple[bytes, tuple[int, int]]:
    """R4: substitute the escaped variant at the control span and check that nothing else moved."""
    start, end = span
    inner = escape(variant_instructions).encode()
    variant = control[:start] + inner + control[end:]
    span_v = (start, start + len(inner))
    a, b = json.loads(control), json.loads(variant)
    if variant[:span_v[0]] != control[:start] or variant[span_v[1]:] != control[end:]:
        raise Refused("INSTRUCTION_SPAN_INVALID", "affix")
    a_user, b_user = user_content(a), user_content(b)
    a["messages"][1]["content"] = b["messages"][1]["content"] = None
    if a != b or a_user == b_user:
        raise Refused("INSTRUCTION_SPAN_INVALID", "structure")
    return variant, span_v


ALLOWED_NAMES = frozenset({"op", "EARS_FORMAT"})


def _instruction_node(source: bytes) -> tuple[ast.Module, ast.Assign]:
    tree = ast.parse(source.decode("utf-8"))
    nodes = [node for node in ast.walk(tree) if isinstance(node, ast.Assign) and len(node.targets) == 1
             and isinstance(node.targets[0], ast.Name) and node.targets[0].id == "proposal_instructions"]
    if len(nodes) != 1:
        raise Refused("INSTRUCTION_NODE_INVALID", f"{len(nodes)} assignments")
    return tree, nodes[0]


def render_instruction(source: bytes, op: str, ears_format: str) -> str:
    """Evaluate the assignment node with only `op` and `EARS_FORMAT` in scope (R3, R4)."""
    _, node = _instruction_node(source)
    names = {child.id for child in ast.walk(node.value) if isinstance(child, ast.Name)}
    if not names <= ALLOWED_NAMES or any(isinstance(child, (ast.Call, ast.Attribute, ast.Subscript, ast.Lambda))
                                        for child in ast.walk(node.value)):
        raise Refused("INSTRUCTION_NODE_INVALID", "names")
    value = eval(compile(ast.Expression(node.value), "<proposal_instructions>", "eval"),  # noqa: S307
                 {"__builtins__": {}}, {"op": op, "EARS_FORMAT": ears_format})
    if not isinstance(value, str):
        raise Refused("INSTRUCTION_NODE_INVALID", "type")
    return value


def wording_only(baseline: bytes, candidate: bytes) -> None:
    """R4 additions to `verify_treatment`: equal module AST outside the value; the candidate uses exactly
    {op, EARS_FORMAT} with `+ EARS_FORMAT` as its last operand."""
    trees = []
    for raw in (baseline, candidate):
        tree, node = _instruction_node(raw)
        trees.append((tree, node, node.value))
        node.value = ast.Constant(None)
    if ast.dump(trees[0][0], include_attributes=False) != ast.dump(trees[1][0], include_attributes=False):
        raise Refused("VARIANT_NOT_WORDING_ONLY", "module")
    value = trees[1][2]
    names = {child.id for child in ast.walk(value) if isinstance(child, ast.Name)}
    if names != ALLOWED_NAMES or not (isinstance(value, ast.BinOp) and isinstance(value.op, ast.Add)
                                     and isinstance(value.right, ast.Name) and value.right.id == "EARS_FORMAT"):
        raise Refused("VARIANT_NOT_WORDING_ONLY", "names")


def variant_document(repo, baseline: str, candidate: str, skills: dict[str, str]) -> dict:
    """The minimal document `verify_treatment` reads (R4)."""
    from ..reliability.promotion import tree_sha256
    from .native_experiment_manifest import _assignment, _export_sha

    patch = _git(repo, "diff", "--binary", "--full-index", "--no-renames", "--no-ext-diff", "--no-color",
                 "--no-prefix", baseline, candidate, "--", DESIGN_PATH)
    assignments = [_assignment(_git(repo, "show", f"{revision}:{DESIGN_PATH}"))[1] for revision in (baseline, candidate)]
    arms = {name: {"revision": revision, "tree_sha256": tree_sha256(revision, Path(repo)),
                   "export_sha256": _export_sha(repo, revision)}
            for name, revision in (("baseline", baseline), ("candidate", candidate))}
    return {"cases": [{"arms": arms}],
            "treatment": {"path": DESIGN_PATH, "patch_sha256": hashlib.sha256(patch).hexdigest(),
                          "baseline_assignment_sha256": hashlib.sha256(assignments[0]).hexdigest(),
                          "candidate_assignment_sha256": hashlib.sha256(assignments[1]).hexdigest()},
            "roles": {role: {"skill_sha256": value} for role, value in skills.items()}}


def verify_variant(repo, baseline: str, candidate: str) -> dict:
    from .native_experiment_manifest import verify_treatment

    skills = {role: hashlib.sha256(_git(repo, "show", f"{baseline}:.fabro/skills/swe3-{role}/SKILL.md")).hexdigest()
              for role in ("author", "inspector")}
    document = variant_document(repo, baseline, candidate, skills)
    verify_treatment(repo, document)
    wording_only(_git(repo, "show", f"{baseline}:{DESIGN_PATH}"), _git(repo, "show", f"{candidate}:{DESIGN_PATH}"))
    return document


async def transform(workers, client, body: bytes, cap: int, *, measure=None, max_tokens: int | None = None):
    """R5: sanitize with the CPU policy, the replay overrides, then a two-pass `max_tokens`; returns
    (transformed body, final measurement, transformed_sha256)."""
    if measure is None:
        from ..lrtx.request_measurement import measure
    b1, b2 = replay_body(workers, body, cap)
    client = client.get(b2["model"]) if isinstance(client, dict) else client
    first = await measure(client, b2)
    limit = min(CONTEXT - first["input_tokens"] - MEASURE_SLACK, cap)
    if max_tokens is not None:
        limit = min(limit, max_tokens)
    if limit <= 0:
        raise Refused("COMPUTE_CONTEXT_DOES_NOT_FIT")
    b1["max_tokens"] = limit
    b3 = workers.prepare_body(b1)
    final = await measure(client, b3)
    workers.check_measurement(b3, final)
    sealed = digest(b3)
    if final.get("sha256") != sealed:
        raise Refused("RECONSTRUCTION_FAILED", "measure digest")
    return b3, final, sealed


def arms_differ_only_in_span(control: dict, variant: dict) -> bool:
    a, b = json.loads(json.dumps(control)), json.loads(json.dumps(variant))
    if a.get("max_tokens") != b.get("max_tokens") or user_content(a) == user_content(b):
        return False
    a["messages"][1]["content"] = b["messages"][1]["content"] = None
    return a == b


def gpu_transform_record(body: bytes, profile: dict) -> dict:
    """R7, information only: the GPU gateway transform of the captured body under the order's own profile."""
    from ..llm_gateway import sanitize_request

    gpu = sanitize_request(json.loads(body), policy=profile["gateway"]["reasoning"])
    return {"gpu_max_tokens": gpu.get("max_tokens"), "reasoning_effort": gpu.get("reasoning_effort"),
            "gpu_transformed_sha256": digest(gpu)}


# ---------------------------------------------------------------------------------------------------------------
# Section 3: scoring on the driver side (the harness gives G issues, rows and the Inspector verify result)


def inspector_fits(input_tokens: int) -> bool:
    """EXP-D24: 32768 - input - 16 >= 6500."""
    return CONTEXT - input_tokens - MEASURE_SLACK >= INSPECTOR_RESERVE


def inspector_verdict(finish_reason: str | None, parse_ok: bool, verify_errors: list[str], rows: list[dict],
                      checks: int = 12) -> tuple[str, str | None]:
    """Returns (I, code): PASS/FAIL, or UNSCORED with INSPECTOR_TRUNCATED (EXP-D15)."""
    if finish_reason == "length":
        return "UNSCORED", "INSPECTOR_TRUNCATED"
    if not parse_ok or verify_errors or len(rows) != checks:
        return "FAIL", "INSPECTOR_VERIFY_FAILED"
    if any(row.get("status") == "FINDING" for row in rows):
        return "FAIL", "INSPECTOR_FINDING"
    if not all(row.get("status") in ("PASS", "JUSTIFIED") for row in rows):
        return "FAIL", "INSPECTOR_VERIFY_FAILED"
    return "PASS", None


def select_row(seed: bytes, rendered: list[dict]) -> dict | None:
    """The rendered row with the lowest sha256(nonce + canonical(row))."""
    if not rendered:
        return None
    return min(rendered, key=lambda row: hashlib.sha256(seed + canonical(row)).hexdigest())


def item_block(content: str, spec: str) -> str:
    """H9: the unique `SOURCE E<nn> (sha256 ...):` block whose text starts with `<spec>\\n`; its remainder."""
    blocks = re.split(r"(?m)^SOURCE (E\d+) \(sha256 [0-9a-f]{64}\):\n", content)
    found = []
    for index in range(1, len(blocks) - 1, 2):
        text = blocks[index + 1]
        if text.startswith(spec + "\n"):
            found.append(text[len(spec) + 1:])
    if len(found) != 1:
        raise Refused("INSPECTION_UNREBUILDABLE", f"{len(found)} blocks")
    return found[0].rstrip("\n")


def combine(g: str, i: str | None, code: str | None = None) -> dict:
    """accepted = (G == VALID) and (I == PASS); UNSCORED stays out of E-A. EXP-D24: `INSPECTOR_CONTEXT_DOES_NOT_FIT`
    is scored accepted=false with nothing sent; `RECONSTRUCTION_FAILED` is neither scored nor UNSCORED and is counted
    under its own code in rule 1(a)."""
    if code == "RECONSTRUCTION_FAILED":
        return {"accepted": None, "scored": False, "code": code, "reconstruction_failed": True}
    if code == "INSPECTOR_CONTEXT_DOES_NOT_FIT":
        if g != "VALID" or i not in (None, "FAIL"):
            raise Refused("SCORING_CODE_INCONSISTENT", code)
        return {"accepted": False, "scored": True, "code": code}
    if g == "UNSCORED" or i == "UNSCORED":
        return {"accepted": None, "scored": False, "code": code}
    if g != "VALID":
        return {"accepted": False, "scored": True, "code": code or "G_REVISE"}
    return {"accepted": i == "PASS", "scored": True, "code": code}


# ---------------------------------------------------------------------------------------------------------------
# Section 4: the ledger


def _utc() -> str:
    from datetime import UTC, datetime

    return datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")


@dataclass
class Ledger:
    root: Path

    def path(self, item, arm, role, n, state) -> Path:
        return self.root / "ledger" / item / arm / f"{role}-{n}.{state}.json"

    def write(self, item, arm, role, n, state, record) -> Path:
        if state not in LEDGER_STATES:
            raise Refused("LEDGER_STATE_INVALID")
        if n is not None:
            path = self.path(item, arm, role, n, state)
            immutable_json(path, record)
            return path
        # An authority refusal comes before any reservation and has no `n` (visit None): each one gets its own
        # key `auth-<k>`, so a later refusal (after a resume, or another send) is recorded, never lost.
        taken = [key for key in self.files(item, arm, role) if isinstance(key, str)]
        k = 1 + max((int(key.removeprefix("auth-")) for key in taken), default=0)
        while True:
            path = self.path(item, arm, role, f"auth-{k}", state)
            if not path.exists():
                immutable_json(path, record)
                return path
            k += 1

    def files(self, item, arm, role) -> dict[int | str, dict[str, Path]]:
        folder = self.root / "ledger" / item / arm
        out: dict = {}
        if not folder.is_dir():
            return out
        for path in sorted(folder.iterdir()):
            if path.name.startswith(".publish-"):
                raise Refused("LEDGER_INCOMPLETE", path.name)
            match = re.fullmatch(rf"{role}-(\d+|auth-\d+)\.({'|'.join(LEDGER_STATES)})\.json", path.name)
            if match:
                key = match[1] if match[1].startswith("auth-") else int(match[1])
                out.setdefault(key, {})[match[2]] = path
        return out


def base_record(*, item, arm, role, n, retry_of, lifetime, transformed, measured, instance) -> dict:
    """The `_validate_ledger` fields plus the replay's own (section 4 mapping)."""
    cap = transformed["max_tokens"]
    reserved = measured["input_tokens"] + cap
    return {"accounting": "settled-usage/1", "state": "RESERVED", "body_sha256": digest(transformed),
            "input_tokens_reserved": measured["input_tokens"], "output_cap": cap, "reserved_tokens": reserved,
            "charge": reserved, "provider_instance": instance, "provider_instance_sha256": digest(instance),
            "sent_at": None, "quiescence_ref": None, "reported_tokens": None, "input_tokens": None,
            "output_tokens": None, "cached_tokens": None, "item": item, "arm": arm, "role": role, "n": n,
            "retry_of": retry_of, "lifetime": lifetime}


def refusal_record(*, item, arm, role, n, code, reserved, retry_of, lifetime) -> dict:
    return {"schema": REFUSAL_SCHEMA, "item": item, "arm": arm, "role": role, "n": n, "at": _utc(),
            "refusal_code": code if CODE.fullmatch(code or "") else "REFUSAL_CODE_INVALID", "reserved": reserved,
            "retry_of": retry_of, "lifetime": lifetime}


def check_refusal(record: dict, files: dict[str, Path]) -> None:
    """EXP-D25: the `.REFUSED` schema check; `_validate_ledger` is never applied to it."""
    ok = (set(record) == REFUSAL_KEYS and record["schema"] == REFUSAL_SCHEMA
          and (record["n"] is None or type(record["n"]) is int and record["n"] >= 1)
          and isinstance(record["at"], str) and re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", record["at"])
          and isinstance(record["refusal_code"], str) and CODE.fullmatch(record["refusal_code"])
          and type(record["reserved"]) is bool and (record["retry_of"] is None or type(record["retry_of"]) is int)
          and type(record["lifetime"]) is int and record["lifetime"] >= 1)
    if ok and record["reserved"]:
        ok = "RESERVED" in files and "SENT" not in files
    if not ok:
        raise Refused("LEDGER_INVALID", "refusal")


def validate_record(state: str, record: dict, files: dict[str, Path]) -> None:
    from .native_experiment_accounting import _validate_ledger

    if state == "REFUSED":
        check_refusal(record, files)
        return
    if record.get("state") != state:
        raise Refused("LEDGER_INVALID", "state")
    try:
        _validate_ledger(record)
    except (KeyError, TypeError):
        raise Refused("LEDGER_INVALID", "fields") from None


def resume(ledger: Ledger, item, arm, role, lifetime) -> list[str]:
    """RESERVED without SENT gets `.REFUSED` (RESUMED_BEFORE_SEND); SENT without a terminal file gets `.UNKNOWN`."""
    written = []
    for n, files in ledger.files(item, arm, role).items():
        if isinstance(n, str) or any(state in files for state in ("QUIESCENT", "UNKNOWN", "REFUSED")):
            continue
        if "SENT" in files:
            sent = json.loads(files["SENT"].read_bytes())
            ledger.write(item, arm, role, n, "UNKNOWN", {**sent, "state": "UNKNOWN",
                                                          "transport_error": "RESUMED_AFTER_SEND", "total_ms": None})
            written.append("UNKNOWN")
        elif "RESERVED" in files:
            reserved = json.loads(files["RESERVED"].read_bytes())
            ledger.write(item, arm, role, n, "REFUSED", refusal_record(
                item=item, arm=arm, role=role, n=n, code="RESUMED_BEFORE_SEND", reserved=True,
                retry_of=reserved.get("retry_of"), lifetime=lifetime))
            written.append("REFUSED")
    return written


def next_send(ledger: Ledger, item, arm, role, lifetime) -> dict:
    """The resend rules: at most 2 pre-send resends, 1 UNKNOWN resend on a new lifetime; a completed answer is
    never resampled; a scoring refusal (EXP-D24) ends the arm and role. Returns {"action": "DONE"|"SEND"|"UNSCORED"|
    "WAIT_NEW_LIFETIME"|"NOT_ACCEPTED"|"RECONSTRUCTION_FAILED", ...}."""
    files = {n: value for n, value in ledger.files(item, arm, role).items() if isinstance(n, int)}
    if any("QUIESCENT" in value for value in files.values()):
        return {"action": "DONE"}
    unknown = [n for n, value in files.items() if "UNKNOWN" in value]
    refused = [n for n, value in files.items() if "REFUSED" in value and "SENT" not in value]
    # EXP-D24: a scoring refusal is the arm's outcome, never a reason to resend (contract sections 3 and 4).
    for n in sorted(refused):
        code = json.loads(files[n]["REFUSED"].read_bytes()).get("refusal_code")
        if code in TERMINAL_REFUSALS:
            return {"action": TERMINAL_REFUSALS[code], "code": code, "n": n}
    if len(unknown) >= 2:
        return {"action": "UNSCORED", "code": "SECOND_UNKNOWN"}
    if len(refused) > 2:
        return {"action": "UNSCORED", "code": "PRE_SEND_REFUSED"}
    last = max(files) if files else None
    if unknown and last in unknown:
        record = json.loads(files[last]["UNKNOWN"].read_bytes())
        if record.get("lifetime", lifetime) >= lifetime:
            return {"action": "WAIT_NEW_LIFETIME"}
    return {"action": "SEND", "n": (last or 0) + 1, "retry_of": last}


def role_row(n, files: dict[str, Path]) -> dict:
    """One `_role_totals` row (section 4 mapping)."""
    load = {state: json.loads(path.read_bytes()) for state, path in files.items()}
    reserved = load.get("RESERVED")
    row = {"refusal_code": None, "input_tokens": None, "output_tokens": None, "reported_tokens": None,
           "cached_tokens": None, "reserved_tokens": reserved["reserved_tokens"] if reserved else None,
           "charged_tokens": None, "visit": None if isinstance(n, str) else n, "note_outcome": "NOT_APPLICABLE",
           "note_refusal_code": None, "note_transport_failure": None}
    if "QUIESCENT" in load:
        done = load["QUIESCENT"]
        measured = done["reported_tokens"] is not None
        row.update(effect="SENT_MEASURED" if measured else "EFFECT_UNPROVEN", charged_tokens=done["charge"],
                   **({key: done[key] for key in ("input_tokens", "output_tokens", "reported_tokens", "cached_tokens")}
                      if measured else {}))
    elif "UNKNOWN" in load:
        row.update(effect="SENT_UNKNOWN", charged_tokens=load["UNKNOWN"]["charge"])
    elif "REFUSED" in load:
        row.update(effect="NOT_SENT", refusal_code=load["REFUSED"]["refusal_code"])
    else:
        raise Refused("LEDGER_INCOMPLETE", f"no terminal state for {n}")
    return row


def role_totals(ledger: Ledger, items: list[str], arm: str, role: str) -> dict:
    from .native_experiment_accounting import _role_totals

    rows = []
    for item in items:
        for n, files in sorted(ledger.files(item, arm, role).items(), key=lambda kv: (isinstance(kv[0], str), str(kv[0]))):
            for state, path in files.items():
                validate_record(state, json.loads(path.read_bytes()), files)
            rows.append(role_row(n, files))
    return _role_totals(rows)


# ---------------------------------------------------------------------------------------------------------------
# Section 5.2: the sender (nine steps, in the gateway's order) and section 6: authority


def authority_check(root: Path, manifest_sha256: str, *, now=None) -> dict:
    """Section 6, before the run and before every send: policy.load; PILOT + AUTH_OK_OWNER_WAIVER naming GRANT_ID;
    the record read by `authz.find(..., ref=eff.authorization_id)` and verified for the replay action and request;
    and the record's runbook digest equal to the digest of `ROOT/sample/manifest.json` on disk (read through
    `read_seal`, which also checks its mode, link count and canonical bytes) and to the digest the stage holds."""
    from . import authz, policy

    base = root / "state/afo/authorizations"
    eff = policy.load(root / "state/afo/afo-policy.yaml", auth_base=base, now=now)
    if eff.mode != "PILOT" or eff.auth_code != "AUTH_OK_OWNER_WAIVER" or eff.authorization_id != GRANT_ID:
        raise StageStop("AUTHORITY_UNAVAILABLE")
    kw = {"action": ACTION, "request": dict(REQUEST), "now": now}
    found = authz.find("PILOT", eff.sha256, base=base, ref=eff.authorization_id, **kw)
    try:
        record = _read_json(base / f"{GRANT_ID}.json", 64 * 1024)
    except Refused:
        raise StageStop("AUTHORITY_UNAVAILABLE") from None
    if not isinstance(record, dict) or record.get("authorization_id") != GRANT_ID:
        raise StageStop("AUTHORITY_UNAVAILABLE")
    decision = authz.verify(record, policy_sha256=eff.sha256, mode="PILOT", base=base, **kw)
    if not (found.allow and found.code == decision.code == "AUTH_OK_OWNER_WAIVER" and decision.allow):
        raise StageStop("AUTHORITY_UNAVAILABLE")
    try:
        _, on_disk = read_seal(root)
    except (Refused, OSError):
        raise StageStop("AUTHORITY_RUNBOOK_MISMATCH") from None
    if record.get("signed_runbook_ref") != "sha256:" + on_disk or on_disk != manifest_sha256:
        raise StageStop("AUTHORITY_RUNBOOK_MISMATCH")
    return {"policy_sha256": eff.sha256, "authorization_id": GRANT_ID, "code": decision.code,
            "manifest_sha256": on_disk}


@dataclass
class SendContext:
    root: Path
    workers: object
    client: object  # {model: client} from replay_clients, or one client (tests)
    manifest_sha256: str
    lifetime: int
    current_instance: object
    measure: object = None
    authority: object = None
    post: object = None
    deadline_s: float = JOB_DEADLINE_S
    calls: list = field(default_factory=list)
    guard: object = None

    def __post_init__(self):
        # B2: `authority`, `post` and `measure` are test and dry-run hooks; a real stage cannot inject them, and it
        # must run the pre-send guards (B4).
        if _STAGE_ACTIVE and (self.authority is not None or self.post is not None or self.measure is not None):
            raise Refused("REPLAY_INJECTION_REFUSED")
        if _STAGE_ACTIVE and self.guard is None:
            raise Refused("REPLAY_GUARD_REQUIRED")


def replay_body(workers, body: bytes, cap: int | None, *, overrides: bool = True) -> tuple[dict, dict]:
    """Section 5.2 step 2 (R5 steps 1-3): sanitize with the CPU policy, the replay overrides, prepare_body.
    With `overrides=False` this is exactly the gateway's transform (`llm_gateway.py:494-497`), for the parity test."""
    from ..llm_gateway import sanitize_request

    b1 = sanitize_request(json.loads(body), role=None, policy=workers.reasoning)
    if overrides:
        b1["cache_prompt"] = False
        b1["max_tokens"] = cap
    return b1, workers.prepare_body(b1)


async def send(ctx: SendContext, *, item: str, arm: str, role: str, body: bytes, cap: int, n: int,
               retry_of: int | None, sealed_sha256: str | None = None, max_tokens: int | None = None) -> dict:
    """One send: the nine steps of section 5.2. Returns {"state": ..., "reply": ..., "finish_reason": ...}."""
    from ..llm_gateway import strip_reasoning
    from ..lrtx.compute_workers import WorkerUnavailable

    ledger = Ledger(ctx.root)
    measure = ctx.measure
    if measure is None:
        from ..lrtx.request_measurement import measure
    workers = ctx.workers

    def refuse(code, reserved=False):
        ledger.write(item, arm, role, n, "REFUSED", refusal_record(
            item=item, arm=arm, role=role, n=n, code=code, reserved=reserved, retry_of=retry_of,
            lifetime=ctx.lifetime))
        return {"state": "REFUSED", "code": code}

    # 0. Pre-send guards (sections 5.5/5.6, B4): a violation retires the lifetime or stops the stage; a pause
    # reason defers the send. Either way nothing is reserved or sent.
    if ctx.guard is not None:
        reasons = ctx.guard.check()
        if reasons:
            return {"state": "PAUSED", "reasons": reasons}
    # 1. Authority (section 6). An authority refusal has no reservation and no `n`.
    try:
        (ctx.authority or (lambda: authority_check(ctx.root, ctx.manifest_sha256)))()
    except StageStop as stop:
        ledger.write(item, arm, role, None, "REFUSED", refusal_record(
            item=item, arm=arm, role=role, n=None, code=stop.code, reserved=False, retry_of=retry_of,
            lifetime=ctx.lifetime))
        raise
    try:
        # 2. sanitize -> replay overrides -> prepare_body.
        b1, b2 = replay_body(workers, body, cap)
        model = b2["model"]
        client = ctx.client.get(model) if isinstance(ctx.client, dict) else ctx.client
        if isinstance(ctx.client, dict) and (client is None or str(client.base_url).rstrip("/")
                                             != workers.routes[model].rstrip("/")):
            return refuse("REPLAY_CLIENT_ROUTE_MISMATCH")
        if ctx.deadline_s != workers.settings.job_deadline_s:
            return refuse("REPLAY_DEADLINE_MISMATCH")
        # 3. require_current.
        worker = await workers.require_current(model)
        ctx.calls.append("require_current")
        # 4. provider digest, provisional measure, max_tokens, prepare_body, final measure, provider digest.
        d1 = digest(ctx.current_instance())
        first = await measure(client, b2)
        ctx.calls.append("measure")
        limit = min(CONTEXT - first["input_tokens"] - MEASURE_SLACK, cap)
        if max_tokens is not None:
            limit = min(limit, max_tokens)
        if limit <= 0:
            return refuse("COMPUTE_CONTEXT_DOES_NOT_FIT")
        b1["max_tokens"] = limit
        transformed = workers.prepare_body(b1)
        measured = await measure(client, transformed)
        ctx.calls.append("measure")
        if digest(ctx.current_instance()) != d1:
            return refuse("NATIVE_MEASUREMENT_PROVIDER_CHANGED")
        if measured.get("sha256") != digest(transformed):
            # the final measurement must be of the body sent, as in `transform` (R5)
            return refuse("RECONSTRUCTION_FAILED")
        if role == "inspector" and not inspector_fits(measured["input_tokens"]):
            return refuse("INSPECTOR_CONTEXT_DOES_NOT_FIT")
        if sealed_sha256 is not None and digest(transformed) != sealed_sha256:
            return refuse("RECONSTRUCTION_FAILED")
        # 5. same worker, then check_measurement.
        if workers.verify_current(model) != worker:
            workers.finished(False)
            return refuse("COMPUTE_WORKER_RECEIPT_CHANGED")
        ctx.calls.append("verify_current")
        workers.check_measurement(transformed, measured)
        ctx.calls.append("check_measurement")
    except (Refused, WorkerUnavailable) as exc:
        return refuse(getattr(exc, "code", None) or str(exc).partition(":")[0])
    instance = ctx.current_instance()
    record = base_record(item=item, arm=arm, role=role, n=n, retry_of=retry_of, lifetime=ctx.lifetime,
                         transformed=transformed, measured=measured, instance=instance)
    record.update(client_body_sha256=hashlib.sha256(body).hexdigest(), worker_receipt_sha256_before=digest(worker))
    # 6. RESERVED, then the same worker again.
    ledger.write(item, arm, role, n, "RESERVED", record)
    try:
        if workers.verify_current(model) != worker:
            workers.finished(False)
            return refuse("COMPUTE_WORKER_RECEIPT_CHANGED", reserved=True)
    except (Refused, WorkerUnavailable) as exc:
        return refuse(getattr(exc, "code", None) or "COMPUTE_WORKER_CUSTODY_UNVERIFIED", reserved=True)
    ctx.calls.append("verify_current")
    # 7. SENT, then POST under the job deadline.
    record = {**record, "state": "SENT", "sent_at": _utc()}
    ledger.write(item, arm, role, n, "SENT", record)
    started = time.monotonic()
    completed, status, data, stripped, transport_error = False, None, None, False, None
    try:
        async with asyncio.timeout(ctx.deadline_s):
            status, data = await (ctx.post or _post)(client, workers.routes[model], transformed, ctx.deadline_s)
        ctx.calls.append("post")
        # 8. custody after the reply.
        after = await workers.require_current(model)
        if after != worker:
            raise Refused("COMPUTE_WORKER_RECEIPT_CHANGED")
        record["worker_receipt_sha256_after"] = digest(after)
        # 9. strip, classify.
        if isinstance(data, dict):
            data, stripped = strip_reasoning(data)
        choice = (data.get("choices") or [{}])[0] if isinstance(data, dict) else {}
        finish = choice.get("finish_reason") if isinstance(choice, dict) else None
        completed = status == 200 and finish is not None
        if not completed:
            transport_error = f"STATUS_{status}" if status != 200 else "NO_FINISH_REASON"
    except TimeoutError:
        transport_error = "PROVIDER_REQUEST_DEADLINE_OUTCOME_UNKNOWN"
    except Exception as exc:  # noqa: BLE001 - every post-send failure is an UNKNOWN outcome
        transport_error = getattr(exc, "code", None) or type(exc).__name__
    total_ms = round((time.monotonic() - started) * 1000, 3)
    try:
        if completed:
            usage = data.get("usage") if isinstance(data.get("usage"), dict) else None
            text = (choice.get("message") or {}).get("content") or ""
            reply = text.encode("utf-8")
            reply_path = ctx.root / "replies" / item / arm / f"{role}-{n}.txt"
            from .durable import immutable_bytes

            immutable_bytes(reply_path, reply)
            receipt = record.get("worker_receipt_sha256_after", "")
            done = {**record, "state": "QUIESCENT", "total_ms": total_ms, "finish_reason": finish,
                    "stripped": stripped, "reply_sha256": hashlib.sha256(reply).hexdigest(),
                    "quiescence_ref": f"replay-completion:{receipt}:{finish}"[:200]}
            if usage and all(type(usage.get(key)) is int for key in ("prompt_tokens", "completion_tokens")):
                cached = (usage.get("prompt_tokens_details") or {}).get("cached_tokens")
                reported = usage["prompt_tokens"] + usage["completion_tokens"]
                done.update(reported_tokens=reported, input_tokens=usage["prompt_tokens"],
                            output_tokens=usage["completion_tokens"],
                            cached_tokens=cached if type(cached) is int else None, charge=reported)
            ledger.write(item, arm, role, n, "QUIESCENT", done)
            return {"state": "QUIESCENT", "text": text, "finish_reason": finish, "usage": usage,
                    "total_ms": total_ms}
        ledger.write(item, arm, role, n, "UNKNOWN", {**record, "state": "UNKNOWN", "transport_error": transport_error,
                                                     "total_ms": total_ms})
        return {"state": "UNKNOWN", "code": transport_error}
    finally:
        workers.finished(completed)


async def record_lifetime(root: Path, k: int, workers, instance: dict) -> dict:
    """Section 4 Lifetimes, completed by the driver once its workers run: the launcher's record of lifetime `k`
    (`ROOT/run/lifetimes/<k>.json`) plus the digest of every worker receipt, published once as
    `ROOT/ledger/lifetimes/<k>.json`. More than MAX_LIFETIMES lifetimes make the stage INCOMPLETE (EXP-D16)."""
    if not 1 <= k <= MAX_LIFETIMES:
        raise StageStop("LIFETIMES_EXHAUSTED")
    launched = _read_json(root / "run/lifetimes" / f"{k}.json", 64 * 1024)
    if not isinstance(launched, dict) or launched.get("k") != k \
            or launched.get("provider_instance_sha256") != digest(instance):
        raise Refused("LIFETIME_INSTANCE_CHANGED")
    receipts = {model: digest(await workers.require_current(model)) for model in sorted(workers.routes)}
    if not receipts:
        raise Refused("LIFETIME_RECEIPTS_MISSING")
    record = {**launched, "worker_receipts": receipts}
    immutable_json(root / "ledger/lifetimes" / f"{k}.json", record)
    return record


async def _post(client, route: str, body: dict, deadline_s: float):
    response = await client.post(route + "/v1/chat/completions", json=body)
    try:
        return response.status_code, response.json()
    except ValueError:
        return response.status_code, None


def replay_client(route: str, deadline_s: float = JOB_DEADLINE_S):
    """One client per worker route, as the gateway does (`llm_gateway.py:368-387`): `request_measurement.measure`
    posts the relative paths `/apply-template` and `/tokenize`, so the client must carry the route as its base URL."""
    import httpx

    return httpx.AsyncClient(base_url=route.rstrip("/"), trust_env=False,
                             timeout=httpx.Timeout(deadline_s, connect=10))


def replay_clients(workers, deadline_s: float | None = None) -> dict:
    """{model: client} for every pinned route of the private workers, under the profile's job deadline."""
    deadline_s = workers.settings.job_deadline_s if deadline_s is None else deadline_s
    return {model: replay_client(route, deadline_s) for model, route in workers.routes.items()}


# ---------------------------------------------------------------------------------------------------------------
# Section 5.5 / 5.6: confinement guards and the pause monitor


def _children(proc: Path, pid: int) -> list[int]:
    out = []
    for task in sorted((proc / str(pid) / "task").glob("*")):
        try:
            out += [int(value) for value in (task / "children").read_text().split()]
        except OSError:
            continue
    return out


def process_tree(proc: Path, pids: list[int]) -> list[int]:
    seen, queue = [], list(pids)
    while queue:
        pid = queue.pop(0)
        if pid in seen:
            continue
        seen.append(pid)
        queue += _children(proc, pid)
    return seen


def affinity_guard(pids: list[int], proc: Path = Path("/proc")) -> list[int]:
    """EXP-D21: every process of the tree has exactly `Cpus_allowed_list: 4-23`."""
    tree = process_tree(proc, pids)
    for pid in tree:
        status = (proc / str(pid) / "status").read_text()
        match = re.search(r"(?m)^Cpus_allowed_list:\s*(\S+)$", status)
        if not match or match[1] != CPU_SET:
            raise Refused("CPU_CONFINEMENT_VIOLATED", f"{pid}:{match[1] if match else '?'}")
    return tree


def nvidia_fd_guard(pids: list[int], proc: Path = Path("/proc")) -> None:
    for pid in process_tree(proc, pids):
        for fd in (proc / str(pid) / "fd").glob("*"):
            try:
                target = os.readlink(fd)
            except OSError:
                continue
            if target.startswith("/dev/nvidia"):
                raise Refused("GPU_DEVICE_OPEN", str(pid))


GUARD_SERVICES = ("forge-cpu-qualification.service", "forge-swe3-cpu-preflight.service")


def guard_services_inactive(run=subprocess.run) -> bool:
    out = run(["systemctl", "--user", "is-active", *GUARD_SERVICES], capture_output=True, text=True, timeout=20)
    return all(line.strip() != "active" for line in out.stdout.splitlines()) and len(out.stdout.splitlines()) == 2


def task_kind(task: str) -> str:
    match = re.match(r"((?:[a-z]+-)*[a-z]+)", task)
    return match[1] if match else task


def baseline(notes: list[dict], since: str) -> dict[tuple[str, str], float]:
    """Section 5.6: median wall_ms per (role, kind) over notes after `since`, for kinds with at least 5 notes."""
    groups: dict = {}
    for note in notes:
        if note.get("at", "") >= since and type(note.get("wall_ms")) in (int, float):
            groups.setdefault((note.get("role"), task_kind(note.get("task", ""))), []).append(note["wall_ms"])
    return {key: _median(values) for key, values in groups.items() if len(values) >= 5}


def _median(values):
    ordered = sorted(values)
    middle = len(ordered) // 2
    return ordered[middle] if len(ordered) % 2 else (ordered[middle - 1] + ordered[middle]) / 2


def pause_reasons(base: dict, recent: dict[tuple[str, str], list[float]], memory_full_avg60: float,
                  high_grew: bool, guards_active: bool) -> list[str]:
    reasons = []
    for key, value in base.items():
        last = recent.get(key, [])[-10:]
        if last and _median(last) > 1.15 * value:
            reasons.append("PRODUCTION_SLOWER:" + "|".join(map(str, key)))
    if memory_full_avg60 > 5:
        reasons.append("MEMORY_PRESSURE")
    if high_grew:
        reasons.append("MEMORY_HIGH_EVENTS")
    if guards_active:
        reasons.append("GUARD_SERVICE_ACTIVE")
    return reasons


class RetireLifetime(Exception):
    """A first confinement violation (section 5.5): the driver retires the lifetime (exit 75); no send is made."""

    def __init__(self, code):
        self.code = code
        super().__init__(code)


START_MEMORY_FLOOR_KIB = (75 + 16) * 1024 * 1024  # MemAvailable >= 75 GiB + available_memory_floor_mib (section 5.5)


@dataclass
class PreSendGuard:
    """Sections 5.5 and 5.6, run at start and before every send (B4). `pids()` gives the driver pid and each
    worker's bwrap pid; their trees must keep `Cpus_allowed_list: 4-23` and hold no `/dev/nvidia*` descriptor. A
    violation is recorded under `ROOT/monitor/`; the first retires the lifetime, the second (counted across
    lifetimes) stops the stage. A guard service, memory pressure, grown `memory.events` or a slower production
    order pauses the send; pauses are recorded and are not failures."""
    root: Path
    pids: object
    cgroup: Path | None = None
    proc: Path = Path("/proc")
    run: object = subprocess.run
    monitor: object = None  # () -> (baseline, recent) of the production order (section 5.6)
    events: dict | None = None

    def _record(self, kind: str, record: dict) -> None:
        folder = self.root / "monitor"
        k = 1 + len(list(folder.glob(f"{kind}-*.json"))) if folder.is_dir() else 1
        immutable_json(folder / f"{kind}-{k}.json", {**record, "at": _utc()})

    def violations(self) -> int:
        folder = self.root / "monitor"
        return len(list(folder.glob("violation-*.json"))) if folder.is_dir() else 0

    def memory_events(self) -> dict:
        if self.cgroup is None:
            return {"high": 0, "max": 0}
        rows = dict(line.split() for line in (Path(self.cgroup) / "memory.events").read_text().splitlines()
                    if len(line.split()) == 2)
        return {key: int(rows.get(key, 0)) for key in ("high", "max")}

    def memory_full_avg60(self) -> float:
        text = (self.proc / "pressure/memory").read_text()
        match = re.search(r"(?m)^full .*\bavg60=([0-9.]+)", text)
        return float(match[1]) if match else 0.0

    def confinement(self) -> None:
        try:
            pids = list(self.pids())
            affinity_guard(pids, self.proc)
            nvidia_fd_guard(pids, self.proc)
        except Refused as exc:
            self._record("violation", {"code": exc.code, "detail": exc.detail})
            if self.violations() >= 2:
                raise StageStop(exc.code) from None
            raise RetireLifetime(exc.code) from None

    def start(self) -> None:
        """Start guards: both guard services inactive, MemAvailable above the floor, confinement; refuses."""
        if not guard_services_inactive(self.run):
            raise Refused("START_GUARD_REFUSED", "GUARD_SERVICE_ACTIVE")
        meminfo = (self.proc / "meminfo").read_text()
        match = re.search(r"(?m)^MemAvailable:\s+(\d+) kB$", meminfo)
        if not match or int(match[1]) < START_MEMORY_FLOOR_KIB:
            raise Refused("START_GUARD_REFUSED", "MEMORY_AVAILABLE_LOW")
        self.confinement()
        self.events = self.memory_events()

    def check(self) -> list[str]:
        """Before a send: confinement (raises), then the pause reasons ([] means send)."""
        self.confinement()
        events = self.memory_events()
        before = self.events if self.events is not None else events
        base, recent = self.monitor() if self.monitor else ({}, {})
        reasons = pause_reasons(base, recent, self.memory_full_avg60(), events["high"] > before["high"],
                                not guard_services_inactive(self.run))
        if events["max"] > before["max"]:
            reasons.append("MEMORY_MAX_EVENTS")
        self.events = events  # memory.events are compared with the previous check
        if reasons:
            self._record("pause", {"reasons": reasons, "memory_events": events})
        return reasons


# ---------------------------------------------------------------------------------------------------------------
# Section 7: statistics and the decision rule


def _betacf(a, b, x):
    tiny, front = 1e-300, 1.0
    c, d = 1.0, 1.0 - (a + b) * x / (a + 1)
    d = 1 / (d if abs(d) > tiny else tiny)
    h = d
    for m in range(1, 400):
        for numerator in (m * (b - m) * x / ((a + 2 * m - 1) * (a + 2 * m)),
                          -(a + m) * (a + b + m) * x / ((a + 2 * m) * (a + 2 * m + 1))):
            d = 1 + numerator * d
            d = 1 / (d if abs(d) > tiny else tiny)
            c = 1 + numerator / c
            c = c if abs(c) > tiny else tiny
            h *= d * c
        if abs(d * c - 1) < 1e-15:
            break
    return front * h


def _betainc(a, b, x):
    if x <= 0:
        return 0.0
    if x >= 1:
        return 1.0
    front = math.exp(math.lgamma(a + b) - math.lgamma(a) - math.lgamma(b) + a * math.log(x) + b * math.log1p(-x))
    if x < (a + 1) / (a + b + 2):
        return front * _betacf(a, b, x) / a
    return 1 - front * _betacf(b, a, 1 - x) / b


def t_cdf(t: float, df: int) -> float:
    x = df / (df + t * t)
    tail = 0.5 * _betainc(df / 2, 0.5, x)
    return 1 - tail if t > 0 else tail


def t_quantile(p: float, df: int) -> float:
    lo, hi = -100.0, 100.0
    for _ in range(200):
        mid = (lo + hi) / 2
        if t_cdf(mid, df) < p:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2


def t_interval(values: list[float]) -> dict:
    n = len(values)
    if n < 2:
        raise Refused("TOO_FEW_PAIRS")
    mean = sum(values) / n
    sd = math.sqrt(sum((v - mean) ** 2 for v in values) / (n - 1))
    half = t_quantile(1 - ALPHA / 2, n - 1) * sd / math.sqrt(n)
    return {"n": n, "mean": mean, "sd": sd, "lower": mean - half, "upper": mean + half}


def mcnemar(b: int, c: int) -> float:
    m = b + c
    if m == 0:
        return 1.0
    k = min(b, c)
    return min(1.0, 2 * sum(math.comb(m, i) for i in range(k + 1)) / 2 ** m)


def wilson(x: int, n: int) -> tuple[float, float]:
    if n == 0:
        return 0.0, 1.0
    p = x / n
    centre = (p + Z * Z / (2 * n)) / (1 + Z * Z / n)
    half = Z * math.sqrt(p * (1 - p) / n + Z * Z / (4 * n * n)) / (1 + Z * Z / n)
    return centre - half, centre + half


def newcombe(a: int, b: int, c: int, d: int) -> dict:
    """Newcombe (1998) method 10 for Delta = p_variant - p_control = (c - b) / n: Wilson marginals and the
    continuity-corrected phi, whose numerator is max(ad - bc - n/2, 0) when ad > bc (the paper's e h > f g);
    phi = 0 when a marginal is 0. Golden values: the paper's Table III (test_exp001_replay_decision)."""
    n = a + b + c + d
    if n == 0:
        raise Refused("TOO_FEW_PAIRS")
    p1, p2 = (a + b) / n, (a + c) / n
    l1, u1 = wilson(a + b, n)
    l2, u2 = wilson(a + c, n)
    marginals = ((a + b), (c + d), (a + c), (b + d))
    numerator = max(a * d - b * c - n / 2, 0) if a * d > b * c else a * d - b * c
    phi = 0.0 if 0 in marginals else numerator / math.sqrt(math.prod(marginals))
    delta = p2 - p1
    lower = delta - math.sqrt(max(0.0, (p2 - l2) ** 2 - 2 * phi * (p2 - l2) * (u1 - p1) + (u1 - p1) ** 2))
    upper = delta + math.sqrt(max(0.0, (u2 - p2) ** 2 - 2 * phi * (u2 - p2) * (p1 - l1) + (p1 - l1) ** 2))
    return {"delta": delta, "lower": lower, "upper": upper, "phi": phi}


def decide(*, sampled: int, unscored: int, reconstruction_failed: int, control_truncation_a: float | None,
           control_truncation_b: float, aa_interval: dict | None, et: dict | None, pairs: list[tuple[bool, bool]],
           ledger_complete: bool) -> dict:
    """Section 7: INCONCLUSIVE, then WORSE, then BETTER, then INCONCLUSIVE. `pairs` are scored
    (accepted_control, accepted_variant); `et` is the E-T t interval of ln(v/c) over completed pairs."""
    def out(decision, rule, **extra):
        return {"decision": decision, "rule": rule, **extra}

    if sampled and (unscored + reconstruction_failed) / sampled > 0.20:
        return out("INCONCLUSIVE", "1a")
    if (control_truncation_a is not None and control_truncation_a > 0.20) or control_truncation_b > 0.20:
        return out("INCONCLUSIVE", "1b")
    if aa_interval is not None and (aa_interval["lower"] > 0 or aa_interval["upper"] < 0):
        return out("INCONCLUSIVE", "1c")
    if et is None or et["n"] < 16:
        return out("INCONCLUSIVE", "1d")
    if not ledger_complete:
        return out("INCONCLUSIVE", "1e")
    a = sum(1 for c, v in pairs if c and v)
    b = sum(1 for c, v in pairs if c and not v)
    c_ = sum(1 for c, v in pairs if not c and v)
    d = sum(1 for c, v in pairs if not c and not v)
    p = mcnemar(b, c_)
    interval = newcombe(a, b, c_, d) if pairs else None
    gain = interval["delta"] > 0 if interval else False
    stats = {"b": b, "c": c_, "n_A": len(pairs), "mcnemar_p": p, "newcombe": interval, "et": et}
    if (p < ALPHA and b > c_) or (et["lower"] > LN_WORSE and not gain):
        return out("WORSE", "2", **stats)
    if interval and interval["lower"] > -DELTA_NI and et["upper"] < LN_BETTER:
        return out("BETTER", "3-B1", **stats)
    if p < ALPHA and c_ > b and et["upper"] <= 0:
        return out("BETTER", "3-B2", **stats)
    return out("INCONCLUSIVE", "4", **stats)


def simulate(seed: int, n: int, sigma: float, aa_log_ratios: list[float], draws: int = 10000) -> dict:
    """Stage A simulation (informative only): decision rates for delta in {0, ln .85, ln .75}."""
    rng = random.Random(seed)
    out = {}
    for label, delta in (("0", 0.0), ("ln0.85", math.log(0.85)), ("ln0.75", math.log(0.75))):
        rates = {"normal": {"BETTER": 0, "WORSE": 0, "NONE": 0}, "bootstrap": {"BETTER": 0, "WORSE": 0, "NONE": 0}}
        for kind in rates:
            for _ in range(draws):
                if kind == "normal":
                    sample = [rng.gauss(delta, sigma) for _ in range(n)]
                else:
                    sample = [rng.choice(aa_log_ratios) + delta for _ in range(n)]
                if len(set(sample)) < 2:
                    rates[kind]["NONE"] += 1
                    continue
                ci = t_interval(sample)
                rates[kind]["BETTER" if ci["upper"] < LN_BETTER else "WORSE" if ci["lower"] > LN_WORSE else "NONE"] += 1
            rates[kind] = {key: value / draws for key, value in rates[kind].items()}
        out[label] = rates
    return {"seed": seed, "n": n, "sigma": sigma, "draws": draws, "rates": out}


# ---------------------------------------------------------------------------------------------------------------
# Section 9: the Rp harness (run by RP_PY -s -B -X pycache_prefix=... -c HARNESS, job JSON on stdin)

HARNESS = r'''
import json, os, subprocess, sys
from pathlib import Path

job = json.loads(sys.stdin.read())
clone = Path(job["clone"]).resolve(strict=True)
protected = [str(Path(p).resolve()) for p in job["protected"]]
writable = [str(Path(p).resolve()) for p in job["writable"]]


GIT_CHECKS = (["git", "rev-parse", "HEAD"], ["git", "status", "--porcelain", "--untracked-files=normal"],
              ["git", "ls-files", "-v", "-z"])


def _inside(target):
    return any(target == w or target.startswith(w + os.sep) for w in writable)


def _guard(event, args):
    # B5: no network, no process other than the harness's own git checks, no database outside `writable`
    if event in ("socket.connect", "socket.bind", "socket.sendto", "socket.sendmsg"):
        raise PermissionError("EXP001_HARNESS_NETWORK_REFUSED:" + event)
    if event == "subprocess.Popen":
        argv = [os.fsdecode(a) for a in (args[1] or [])] if len(args) > 1 else []
        if argv not in GIT_CHECKS:
            raise PermissionError("EXP001_HARNESS_PROCESS_REFUSED:" + " ".join(argv)[:80])
        return
    if event in ("os.system", "os.exec", "os.posix_spawn", "os.spawn", "os.fork", "os.forkpty", "pty.spawn"):
        raise PermissionError("EXP001_HARNESS_PROCESS_REFUSED:" + event)
    if event == "sqlite3.connect":
        database = os.fsdecode(args[0]) if args and isinstance(args[0], (str, bytes, os.PathLike)) else ""
        if database != ":memory:" and not _inside(os.path.realpath(database)):
            raise PermissionError("EXP001_HARNESS_DATABASE_REFUSED")
        return
    if event == "open" and args and isinstance(args[0], (str, bytes, os.PathLike)):
        mode = args[1] if len(args) > 1 else "r"
        flags = args[2] if len(args) > 2 else 0
        writing = (isinstance(mode, str) and any(c in mode for c in "wax+")) or (
            isinstance(flags, int) and flags & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND))
        if writing:
            target = os.path.realpath(os.fsdecode(args[0]))
            if not any(target == w or target.startswith(w + os.sep) for w in writable):
                raise PermissionError("EXP001_HARNESS_WRITE_REFUSED:" + target)
    elif event in ("os.remove", "os.rename", "os.mkdir", "os.rmdir", "os.chmod", "os.symlink", "os.link",
                   "os.truncate", "shutil.rmtree", "os.utime", "os.chown", "os.setxattr", "os.removexattr",
                   "os.chflags", "os.lchflags", "os.mkfifo", "os.mknod"):
        target = os.path.realpath(os.fsdecode(args[0])) if args and isinstance(args[0], (str, bytes, os.PathLike)) else ""
        if not any(target == w or target.startswith(w + os.sep) for w in writable):
            raise PermissionError("EXP001_HARNESS_MUTATION_REFUSED:" + event)


sys.addaudithook(_guard)
# B5: a sitecustomize/usercustomize from the clone runs before this hook exists
for name in ("sitecustomize", "usercustomize"):
    module = sys.modules.get(name)
    origin = getattr(module, "__file__", None) if module else None
    assert not origin or not Path(origin).resolve().is_relative_to(clone), "RP_SITE_HOOK_IN_CLONE:" + name
# The _checkout replica (EXP-D20): no bytecode, an empty cache outside the clone, minimal GIT_*, PYTHONPATH = clone.
assert sys.dont_write_bytecode and sys.pycache_prefix and not Path(sys.pycache_prefix).is_relative_to(clone)
assert {k for k in os.environ if k.startswith("GIT_")} == {"GIT_OPTIONAL_LOCKS"} and os.environ["GIT_OPTIONAL_LOCKS"] == "0"
assert os.environ.get("PYTHONPATH") == str(clone / "factory/python")
head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=clone, capture_output=True, text=True, check=True).stdout.strip()
assert head == job["revision"], "RP_REVISION_CHANGED"
assert not subprocess.run(["git", "status", "--porcelain", "--untracked-files=normal"], cwd=clone,
                          capture_output=True, check=True).stdout, "RP_CLONE_DIRTY"
entries = subprocess.run(["git", "ls-files", "-v", "-z"], cwd=clone, capture_output=True, check=True).stdout
entries = entries.decode().split("\0")[:-1]
assert all(entry.startswith("H ") for entry in entries), "RP_CLONE_DIRTY"
tracked = {entry[2:] for entry in entries}


class _Captured(BaseException):
    pass


def _tracked_only():
    for name, module in list(sys.modules.items()):
        if name == "forge_factory" or name.startswith("forge_factory."):
            path = Path(module.__file__).resolve(strict=True)
            assert path.is_relative_to(clone) and str(path.relative_to(clone)) in tracked, "RP_MODULE_UNTRACKED:" + name


def rebuild_author(job):
    from forge_factory.lrtx import structured, swe3_design, swe3_module, swe3_tasks
    from forge_factory.lrtx.swe3_handoff import accepted_architecture, review_profile
    from forge_factory.lrtx.swe3_sources import open_sources
    from forge_factory.lrtx.swe3_order import load_order

    order = load_order(Path(job["order_dir"]))
    arch = Path(order["architecture"])
    upstream = accepted_architecture(arch)
    swe1 = arch.parent.parent / upstream["source"]["order"] / "workspace"
    bundle = open_sources(arch, swe1)
    # R1 step 1 (lrtx/swe3_order.py:298): the bundle Rp opens is the one the order bound its module rules to
    assert swe3_module.binding(bundle) == order["module_rules_sha256"], "MODULE_RULES_CHANGED"
    assert review_profile()["sha256"] == order["criteria_sha256"], "CRITERIA_CHANGED"
    design = json.loads(Path(job["design_receipt"]).read_bytes())
    unit = job["unit"]
    runner = swe3_tasks.TaskRunner(Path(job["workspace"]), Path(job["run"]), order["profile"], order["criteria_sha256"])
    seen = {}
    original = runner.perform

    def perform(role, task, instructions, sources, schema, verify, **kw):
        if not kw.get("receipt_only"):
            seen.update(instructions=instructions, verify=verify, criteria=kw.get("criteria"))
        return original(role, task, instructions, sources, schema, verify, **kw)

    def recorder(p, **kw):
        seen.update(p=p, kw=kw)
        raise _Captured()

    runner.perform = perform
    structured.call = recorder
    try:
        swe3_design.spec_operation(runner, bundle, unit, job["op"], design)
    except _Captured:
        pass
    _tracked_only()
    p, kw = seen["p"], seen["kw"]
    body = structured.request_body(p, kw.get("temperature"), kw.get("schema_mode", "json_schema"))
    body["stream"] = False
    body.pop("stream_options", None)
    out = {"input_hash": p["input_hash"], "body": json.dumps(body), "instructions": seen["instructions"],
           "ears_format": swe3_design.EARS_FORMAT, "temperature": kw.get("temperature"),
           "schema_mode": kw.get("schema_mode", "json_schema")}
    if "reply_text" in job:
        doc, note = structured._parse_json(job["reply_text"])
        errors = [note] if doc is None else structured.validate(doc, p["output_schema"])
        if job.get("finish_reason") == "length":
            errors.append("OUTPUT_TRUNCATED_AT_RESERVE")
        if not errors:
            errors = list(seen["verify"](doc))
        out["g"] = "REVISE" if errors else "VALID"
        out["issues"] = [e.partition(":")[0] for e in errors[:8]]
        rows, rendered = (doc or {}).get("items") or [], []
        mat = swe3_design.operation_sources(bundle, job["op"])
        for row in rows:
            try:
                rendered.append(swe3_design.spec_item(job["op"], row, mat.get("code")))
            except ValueError as exc:
                if str(exc).startswith("SWE3_USPEC_AUTHORITY_DIGEST_UNRESOLVED:"):
                    rendered.append(None)
        out["render_rate"] = (len(rendered) / len(rows)) if rows else 0.0
        out["rendered"] = [row for row in rendered if row is not None]
        _tracked_only()  # B5: scoring (verify, spec_item) may import modules too
    return out


def _load_order(job):
    from forge_factory.lrtx import swe3_module
    from forge_factory.lrtx.swe3_handoff import accepted_architecture, review_profile
    from forge_factory.lrtx.swe3_order import load_order
    from forge_factory.lrtx.swe3_sources import open_sources

    order = load_order(Path(job["order_dir"]))
    arch = Path(order["architecture"])
    upstream = accepted_architecture(arch)
    bundle = open_sources(arch, arch.parent.parent / upstream["source"]["order"] / "workspace")
    assert swe3_module.binding(bundle) == order["module_rules_sha256"], "MODULE_RULES_CHANGED"
    profile = review_profile()
    assert profile["sha256"] == order["criteria_sha256"], "CRITERIA_CHANGED"
    return order, bundle, profile


def rebuild_inspector(job):
    """B6, the I harness (section 3, plan F7): the first-batch Inspector packet for one rendered item, built by
    Rp's own `inspect_operation_items` -> `inspect_specification` -> `inspect` with an empty run directory (no
    receipts, so every guided `receipt_only` probe finds nothing and the targeted reviews never run). The first
    non-receipt `perform` must be `inspect-<spec>-1`; its packet and `verify` are captured, then the harness aborts.
    With `reply_text`, the reply is scored: `_parse_json`, `validate`, the length check, then `verify`."""
    from forge_factory.lrtx import structured, swe3_review, swe3_tasks

    order, bundle, profile = _load_order(job)
    operation = json.loads(Path(job["operation"]).read_bytes())
    runner = swe3_tasks.TaskRunner(Path(job["workspace"]), Path(job["run"]), order["profile"], order["criteria_sha256"])
    seen = {}
    original = runner.perform

    def perform(role, task, instructions, sources, schema, verify, **kw):
        if not kw.get("receipt_only") and "task" not in seen:
            seen.update(task=task, verify=verify)
        return original(role, task, instructions, sources, schema, verify, **kw)

    def recorder(p, **kw):
        seen.update(p=p, kw=kw)
        raise _Captured()

    runner.perform = perform
    structured.call = recorder
    try:
        swe3_review.inspect_operation_items(runner, job["unit"], job["op"], operation, {job["spec"]: job["item"]},
                                            bundle, profile, guided=job["guided"])
    except _Captured:
        pass
    _tracked_only()
    assert seen.get("task") == "inspect-" + job["spec"] + "-1" and "p" in seen, "INSPECTION_TASK_UNEXPECTED"
    p, kw = seen["p"], seen["kw"]
    body = structured.request_body(p, kw.get("temperature"), kw.get("schema_mode", "json_schema"))
    body["stream"] = False
    body.pop("stream_options", None)
    out = {"input_hash": p["input_hash"], "body": json.dumps(body), "task": seen["task"],
           "temperature": kw.get("temperature"), "schema_mode": kw.get("schema_mode", "json_schema")}
    if "reply_text" in job:
        doc, note = structured._parse_json(job["reply_text"])
        errors = [note] if doc is None else structured.validate(doc, p["output_schema"])
        out["parse_ok"] = doc is not None and not errors
        if out["parse_ok"]:
            try:
                errors = list(seen["verify"](doc))
            except (KeyError, TypeError, ValueError, AttributeError) as exc:
                errors = ["SWE3_REVIEW_VERIFY_RAISED:" + type(exc).__name__]
        out["verify_errors"] = [e.partition(":")[0] for e in errors[:16]] if out["parse_ok"] else []
        out["rows"] = list(doc.values()) if isinstance(doc, dict) else []
        out["finish_reason"] = job.get("finish_reason")
        _tracked_only()
    return out


print(json.dumps({"rebuild_author": rebuild_author, "rebuild_inspector": rebuild_inspector}[job["kind"]](job)))
'''


def run_harness(rp_py: str, clone: Path, revision: str, job: dict, *, pycache: Path, state: Path,
                protected: list[str], writable: list[str], timeout: int = 1800) -> dict:
    """Run one harness job in a minimal environment (EXP-D20); cwd is an empty directory, never a source tree."""
    if pycache.exists() and any(pycache.iterdir()):
        raise Refused("RP_PYCACHE_NOT_EMPTY")
    # B5: `-s` drops the user site, but PYTHONPATH (the clone) is searched for sitecustomize/usercustomize, which
    # would run before the audit hook is installed.
    for name in ("sitecustomize", "usercustomize"):
        for found in (clone / "factory/python").glob(name + "*"):
            raise Refused("RP_SITE_HOOK_IN_CLONE", found.name)
    pycache.mkdir(parents=True, exist_ok=True)
    cwd = pycache.parent / (pycache.name + "-cwd")
    cwd.mkdir(parents=True, exist_ok=True)
    env = {"PATH": "/usr/bin:/bin", "PYTHONPATH": str(clone / "factory/python"), "FORGE_REPO_ROOT": str(clone),
           "FORGE_STATE_DIR": str(state), "GIT_OPTIONAL_LOCKS": "0", "FORGE_LRTX_GATEWAY_URL": "http://127.0.0.1:9",
           "HOME": str(cwd), "LC_ALL": "C.UTF-8", "CUDA_VISIBLE_DEVICES": "-1"}
    payload = {**job, "clone": str(clone), "revision": revision, "protected": protected, "writable": writable}
    out = subprocess.run([rp_py, "-s", "-B", "-X", f"pycache_prefix={pycache}", "-c", HARNESS],
                         input=json.dumps(payload), env=env, cwd=cwd, capture_output=True, text=True, timeout=timeout)
    if out.returncode != 0:
        tail = out.stderr.strip().splitlines()[-1:] or ["?"]
        raise Refused("BUNDLE_UNREBUILDABLE", "HARNESS:" + tail[0][:160])
    return json.loads(out.stdout.strip().splitlines()[-1])


def r1_holds(rebuilt: dict, capture: dict) -> bool:
    """R1: the rebuilt packet identity and the exact client body (`json.dumps`, `lrtx/structured.py:584`) match."""
    return (rebuilt.get("input_hash") == capture.get("input_hash")
            and rebuilt.get("body", "").encode() == json.dumps(capture.get("request")).encode())


def g_calibrated(rebuilt: dict, note: dict) -> bool:
    """R6: G on the captured production reply equals the linked note's result and issue codes."""
    return rebuilt.get("g") == note.get("result") and rebuilt.get("issues") == note.get("issues", [])


def interpreter_identity(python: str) -> dict:
    """EXP-D20: resolved path, sha256, frozen distributions; `forge_factory` must not be importable by itself."""
    code = ("import importlib.metadata as m, importlib.util as u, json, sys;"
            "print(json.dumps({'exe': sys.executable, 'dists': sorted((d.metadata['Name'] or '', d.version)"
            " for d in m.distributions()), 'ff': u.find_spec('forge_factory') is not None}))")
    out = subprocess.run([python, "-s", "-B", "-c", code], env={"PATH": "/usr/bin:/bin"}, capture_output=True,
                         text=True, timeout=120, cwd="/")
    if out.returncode != 0:
        raise Refused("INTERPRETER_UNAVAILABLE")
    data = json.loads(out.stdout)
    if data["ff"]:
        raise Refused("VENV_FORGE_FACTORY_INSTALLED")
    exe = Path(data["exe"]).resolve(strict=True)
    return {"path": str(exe), "sha256": hashlib.sha256(_read_production(exe, 512 * 1024 * 1024)).hexdigest(),
            "distributions": data["dists"]}


# ---------------------------------------------------------------------------------------------------------------
# Dry run: the deterministic qualification on one synthetic capture (no model, no production state)


class FakeWorkers:
    """A ComputeWorkers stand-in with the methods and attributes the sender and the transform use."""

    def __init__(self, models: dict[str, str], context: int = CONTEXT):
        self.models = models
        self.roles = {alias: role for role, alias in models.items()}
        self.routes = {alias: f"http://127.0.0.1:{18081 + index}" for index, alias in enumerate(models.values())}
        self.reasoning = {alias: {"effort": "medium"} for alias in models.values()}
        self.settings = type("S", (), {"context_tokens": context, "job_deadline_s": JOB_DEADLINE_S})()
        self.receipt = {"worker": "fake", "revision": 1}
        self.retirement_required = False
        self.finished_calls: list[bool] = []

    def prepare_body(self, body):
        from ..lrtx.compute_workers import ComputeWorkers

        return ComputeWorkers.prepare_body(self, body)

    def check_measurement(self, body, measurement):
        from ..lrtx.compute_workers import ComputeWorkers

        return ComputeWorkers.check_measurement(self, body, measurement)

    async def require_current(self, model):
        return dict(self.receipt)

    def verify_current(self, model):
        return dict(self.receipt)

    def finished(self, complete):
        self.finished_calls.append(complete)
        if not complete:
            self.retirement_required = True


def fake_measure(tokens_per_byte: float = 0.25):
    async def measure(client, body):
        raw = canonical(body)
        return {"sha256": hashlib.sha256(raw).hexdigest(), "input_tokens": int(len(raw) * tokens_per_byte) + 128,
                "native_measured": False}
    return measure


def synthetic_capture(op: str = "HAL_FAKE_Op", instructions: str | None = None) -> dict:
    instructions = instructions or (f"Specify {op} for the downstream unit-test author. Use typed clauses. "
                                    "Write requirements in EARS form.")
    content = "TASK SWE.3 / propose-uspec-" + op + ":\n" + instructions + "\n\nSOURCE E01 (sha256 " + "0" * 64 + "):\nx"
    return {"schema": "forge-c/structured-exchange/1", "at": "2026-01-01T00:00:00Z", "work_order": "WO-SYNTHETIC-1",
            "phase": "SWE.3", "task": "propose-uspec-" + op, "role": "swe3-author", "input_hash": "1" * 64,
            "request": {"model": "hf.co/ornith-ai/Ornith-1.5-35B-A3B-GGUF:Q8_0", "max_tokens": 6000,
                        "thinking_budget_tokens": 16384, "stream": False,
                        "messages": [{"role": "system", "content": "You are the SWE.3 author."},
                                     {"role": "user", "content": content}],
                        "response_format": {"type": "json_object"}},
            "reply": {"text": "{}", "finish_reason": "stop", "usage": {"prompt_tokens": 10, "completion_tokens": 5}}}


async def dry_run(root: Path, *, authority=None, now=None) -> dict:
    """One synthetic capture through freeze -> span -> variant -> seal -> authority -> transform -> send (fake
    worker, fake HTTP) -> ledger -> role totals. Writes only below `root`."""
    from ..lrtx.compute_profile import REFERENCE_MODELS

    capture = synthetic_capture()
    raw = json.dumps(capture).encode()
    control = json.dumps(capture["request"]).encode()
    op = capture["task"].removeprefix("propose-uspec-")
    instructions = user_content(capture["request"]).split("\n", 1)[1].split("\n\nSOURCE ")[0]
    notes = {capture["task"]: [{"packet": capture["input_hash"], "result": "VALID"}]}
    rows = population([("synthetic.json", raw)], notes, "2026-12-31T00:00:00Z")
    frozen, population_digest, seed = freeze([{**row, "stratum": stratum("WO-SYNTHETIC-1", "T1", False)}
                                              for row in rows])
    span_c = instruction_span(control, op, instructions)
    variant, span_v = variant_body(control, span_c, f"Specify {op} concisely for the unit-test author. "
                                                    "Write requirements in EARS form.")
    workers = FakeWorkers(dict(REFERENCE_MODELS))
    measure = fake_measure()
    transformed = {}
    for arm, body in (("control", control), ("variant", variant)):
        transformed[arm] = await transform(workers, None, body, C_A_MIN, measure=measure)
    limit = min(transformed["control"][0]["max_tokens"], transformed["variant"][0]["max_tokens"])
    for arm, body in (("control", control), ("variant", variant)):
        transformed[arm] = await transform(workers, None, body, C_A_MIN, measure=measure, max_tokens=limit)
    if not arms_differ_only_in_span(transformed["control"][0], transformed["variant"][0]):
        raise Refused("R5_FAILED")
    item = rows[0]["capture_sha256"][:16]
    manifest = {"schema": SAMPLE_SCHEMA, "t0": "2026-12-31T00:00:00Z", "population": frozen,
                "population_digest": population_digest, "nonce": seed.hex(), "dry_run": True,
                "items": {item: {"capture_sha256": rows[0]["capture_sha256"],
                                 "control": {"span": span_c, "body_sha256": hashlib.sha256(control).hexdigest(),
                                             "transformed_sha256": transformed["control"][2]},
                                 "variant": {"span": span_v, "body_sha256": hashlib.sha256(variant).hexdigest(),
                                             "transformed_sha256": transformed["variant"][2]},
                                 "max_tokens": limit, "arm_first": arm_first(seed, rows[0]["capture_sha256"])}}}
    manifest_sha256 = seal(root, manifest)

    async def post(client, route, body, deadline):
        return 200, {"choices": [{"message": {"content": '{"items": []}', "reasoning_content": "hidden"},
                                  "finish_reason": "stop"}],
                     "usage": {"prompt_tokens": 100, "completion_tokens": 7 if "concisely" in json.dumps(body) else 9}}

    ctx = SendContext(root=root, workers=workers, client=None, manifest_sha256=manifest_sha256, lifetime=1,
                      current_instance=lambda: {"instance": "fake", "lifetime": 1}, measure=measure,
                      authority=authority or (lambda: authority_check(root, manifest_sha256, now=now)), post=post)
    outcomes = {}
    order = [manifest["items"][item]["arm_first"]]
    order.append("variant" if order[0] == "control" else "control")
    for arm in order:
        body = control if arm == "control" else variant
        outcomes[arm] = await send(ctx, item=item, arm=arm, role="author", body=body, cap=C_A_MIN, n=1,
                                   retry_of=None, sealed_sha256=manifest["items"][item][arm]["transformed_sha256"],
                                   max_tokens=limit)
    ledger = Ledger(root)
    totals = {arm: role_totals(ledger, [item], arm, "author") for arm in ("control", "variant")}
    return {"manifest_sha256": manifest_sha256, "population": len(frozen), "outcomes": outcomes,
            "totals": totals, "calls": ctx.calls, "finished": workers.finished_calls}


# ---------------------------------------------------------------------------------------------------------------
# CLI


PRODUCTION_ROOT = Path("/mnt/data/forge-c")


def dry_run_root(root: Path, *, production: Path = PRODUCTION_ROOT) -> Path:
    """A dry run writes only below a root inside a W0 waiver root (`authz.WAIVER_ROOTS`) that passes
    `waiver_root_private`, and never inside or around the production tree, so a mistyped path cannot create files
    in production state. Returns the resolved root."""
    from ..lrtx.profile import _overlap
    from . import authz

    root = Path(root)
    if not root.is_absolute():
        raise Refused("DRY_RUN_ROOT_OUTSIDE_WAIVER_ROOTS", "relative")
    owner = next((Path(w) for w in authz.WAIVER_ROOTS if root.is_relative_to(w) and root != Path(w)), None)
    if owner is None:
        raise Refused("DRY_RUN_ROOT_OUTSIDE_WAIVER_ROOTS")
    real = authz.waiver_root_private(owner)
    if real is None:
        raise Refused("DRY_RUN_ROOT_NOT_PRIVATE")
    resolved = root.resolve()
    if not resolved.is_relative_to(real) or resolved == real:
        raise Refused("DRY_RUN_ROOT_OUTSIDE_WAIVER_ROOTS", "resolved")
    if _overlap(root, production) or _overlap(resolved, production.resolve()):
        raise Refused("DRY_RUN_ROOT_PRODUCTION_OVERLAP")
    return resolved


def probe(root: Path, lifetime: int | None, checkout=None) -> dict:
    """B7 (section 8.8, host integration): the model-free `probe` stage. It is not a model stage and is not gated:
    it reads no production record, starts no worker and sends nothing. Inside the launcher's instance it runs the
    driver's first action, `_checkout(REPO_ROOT, R_code)` (B3), then records its own `Cpus_allowed_list` (EXP-D21)
    and network namespace in `ROOT/run/probe/<lifetime>.json` (mode 0400)."""
    commit = driver_checkout(root, checkout)
    status = Path("/proc/self/status").read_text()
    cpus = next((line.split(":", 1)[1].strip() for line in status.splitlines()
                 if line.startswith("Cpus_allowed_list:")), None)
    record = {"commit": commit, "cpus_allowed_list": cpus, "netns": os.readlink("/proc/self/ns/net"),
              "pid": os.getpid(), "python": sys.executable, "cuda_visible_devices": os.environ.get("CUDA_VISIBLE_DEVICES"),
              "workers": "NOT_RUN"}
    immutable_json(root / "run/probe" / f"{lifetime or 1}.json", record)
    return record


def main(argv=None, *, checkout=None) -> int:
    cli = argparse.ArgumentParser(prog="exp001_replay", description=__doc__.splitlines()[0])
    cli.add_argument("stage", choices=("dry-run", "chain", "probe", "m0", "seal", "stage-a", "stage-b", "result"))
    cli.add_argument("--root", type=Path, required=True)
    cli.add_argument("--order", action="append", default=[])
    cli.add_argument("--lane", type=Path)
    cli.add_argument("--state", type=Path)
    cli.add_argument("--lifetime", type=int)
    args = cli.parse_args(argv)
    if args.stage == "dry-run":
        try:
            root = dry_run_root(args.root)
        except Refused as exc:
            raise SystemExit(exc.code) from None
        if root.exists() and any(root.iterdir()):
            raise SystemExit("DRY_RUN_ROOT_NOT_EMPTY")
        root.mkdir(mode=0o700, parents=True, exist_ok=True)
        result = asyncio.run(dry_run(root, authority=lambda: {"code": "DRY_RUN_NO_AUTHORITY"}))
        print(json.dumps({key: result[key] for key in ("manifest_sha256", "population", "calls", "finished")}
                         | {"states": {arm: value["state"] for arm, value in result["outcomes"].items()},
                            "totals": result["totals"]}, sort_keys=True))
        return 0
    if args.stage == "chain":
        out = []
        for order in args.order:
            try:
                out.append(resolve_revision(order, lane=args.lane, state=args.state))
            except Refused as exc:
                out.append({"order": order, "code": exc.code, "detail": exc.detail})
        print(json.dumps(out, sort_keys=True))
        return 0
    if args.stage == "probe":
        try:
            record = probe(args.root.resolve(), args.lifetime, checkout)
        except Refused as exc:
            raise SystemExit(f"{exc.code}:probe") from None
        print(json.dumps(record, sort_keys=True))
        return 0
    # A model-using stage: the checkout comes first (B3), then the gate (B1). No stage is enabled, so nothing here
    # reads production or sends a request.
    global _STAGE_ACTIVE
    _STAGE_ACTIVE = True
    try:
        driver_checkout(args.root.resolve(), checkout)
        stage_gate(args.stage)
    except Refused as exc:
        raise SystemExit(f"{exc.code}:{args.stage}") from None
    finally:
        _STAGE_ACTIVE = False
    raise SystemExit(f"EXP001_STAGE_NOT_ENABLED:{args.stage}")  # unreachable while ENABLED_STAGES is empty


if __name__ == "__main__":
    sys.exit(main())
