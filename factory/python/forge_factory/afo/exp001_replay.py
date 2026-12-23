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
import threading
import time
from contextlib import contextmanager, nullcontext
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from fractions import Fraction
from functools import lru_cache
from pathlib import Path

from .durable import Refused, canonical, digest, immutable_bytes, immutable_json

# Identity and pre-registered constants (EXP-D4, EXP-D5, EXP-D6a, EXP-D16, EXP-D18, EXP-D21, EXP-D24).
SAMPLE_SCHEMA = "forge-c/exp001-replay-sample/1"
RESULT_SCHEMA = "forge-c/exp001-replay-result/1"
RETROSPECTIVE_SAMPLE_SCHEMA = "forge-c/exp001-replay-sample/2"
RETROSPECTIVE_RESULT_SCHEMA = "forge-c/exp001-replay-result/2"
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
PHASE1_SIZE = 16  # stage B amendment (exp001-stage-b-amendment.md): Author-first phase, nested in B24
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


# B1: the independently reviewed private replay stages. The launcher and driver enforce private venue
# and the existing per-send sample-bound CPU authorization. No production workflow invokes these stages.
MODEL_STAGES = ("m0", "seal", "stage-a", "stage-b", "result")
ENABLED_STAGES: frozenset = frozenset(MODEL_STAGES)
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
    amendment = approved_stage_b_amendment(root)
    if amendment is not None:
        commit = amendment["r_code"]
    (checkout or ppl._checkout)(ppl.REPO_ROOT, commit)
    return commit


class StageStop(Exception):
    """The stage stops (authority loss, a second confinement violation); the ledger keeps every record."""

    def __init__(self, code):
        self.code = code
        super().__init__(code)


# ---------------------------------------------------------------------------------------------------------------
# Bounded production reader (section 9, test 10)


def _read_production(path, limit: int = MAX_RECORD, *, immutable: bool = False) -> bytes:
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
        if immutable and (stat.S_IMODE(info.st_mode) != 0o400 or info.st_nlink != 1):
            raise Refused("POPULATION_OBJECT_CHANGED", Path(path).name)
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


def utc_instant(value):
    """Read an explicit UTC timestamp including fractional seconds, or return None for an unplaceable record."""
    if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d{1,6})?Z", value):
        return None
    try:
        return datetime.fromisoformat(value[:-1] + "+00:00")
    except ValueError:
        return None


def required_cutoff(t0: str):
    value = utc_instant(t0)
    if value is None:
        raise Refused("T0_INVALID")
    return value


def bounded_notes(notes: list[dict], cutoff) -> list[dict]:
    return [note for note in notes if isinstance(note, dict)
            and (at := utc_instant(note.get("at"))) is not None and at <= cutoff]


def linked_notes(capture: dict, notes: list[dict]) -> list[dict]:
    return [note for note in notes if note.get("packet") == capture.get("input_hash")
            and note.get("result") in ("VALID", "REVISE")]


def content_code(capture: dict, raw: bytes, notes: list[dict], seen: set[str]) -> str:
    """Rules 1-5 in order; the first that fails gives the code."""
    linked = linked_notes(capture, notes)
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


def read_frozen_record(path: Path, limit: int) -> dict:
    raw = _read_production(path, limit, immutable=True)
    try:
        value = json.loads(raw)
    except (ValueError, UnicodeError):
        raise Refused("POPULATION_FREEZE_BINDING_CHANGED") from None
    if not isinstance(value, dict) or canonical(value) != raw:
        raise Refused("POPULATION_FREEZE_BINDING_CHANGED")
    body = {key: item for key, item in value.items() if key != "seal"}
    if digest(body) != value.get("seal"):
        raise Refused("POPULATION_FREEZE_BINDING_CHANGED")
    return value


def read_frozen_manifest(root: Path, *, verify_objects: bool = True) -> dict:
    folder = Path(root) / "frozen-inputs"
    manifest = read_frozen_record(folder / "manifest.json", 64 * 1024 * 1024)
    attempt = read_frozen_record(folder / "attempt.json", MAX_RECORD)
    version = "2" if manifest.get("mode") == "RETROSPECTIVE" else "1"
    if (manifest.get("schema") != f"forge-c/exp001-population-freeze/{version}"
            or attempt.get("schema") != f"forge-c/exp001-population-attempt/{version}"
            or manifest.get("attempt_seal") != attempt["seal"]
            or any(manifest.get(key) != value for key, value in attempt.items() if key not in ("schema", "seal"))
            or set(manifest.get("entries", {})) != set(manifest.get("orders", []))):
        raise Refused("POPULATION_FREEZE_BINDING_CHANGED")
    if version == "2":
        attempt_keys = {"schema", "seal", "orders", "preseal_order", "freeze_started", "variant_record_sha256",
                        "mode", "registration_sha256", "registration_seal", "historical_cutoffs",
                        "status_sha256_by_order"}
        if (set(attempt) != attempt_keys or set(manifest) != attempt_keys | {"attempt_seal", "entries"}
                or {key: value for key, value in attempt.items() if key not in ("schema", "seal")}
                != {key: value for key, value in manifest.items()
                    if key not in ("schema", "seal", "attempt_seal", "entries")}):
            raise Refused("POPULATION_FREEZE_BINDING_CHANGED")
    if verify_objects:
        if version == "2":
            statuses = manifest.get("status_sha256_by_order", {})
            if set(statuses) != set(manifest["orders"]) or set(manifest["historical_cutoffs"]) != set(statuses):
                raise Refused("POPULATION_FREEZE_BINDING_CHANGED")
            for order, sha in statuses.items():
                status = json.loads(frozen_object(root, sha))
                if (status.get("work_order") != order or
                        {"state": status.get("state"), "at": status.get("at")} != manifest["historical_cutoffs"][order]):
                    raise Refused("POPULATION_FREEZE_BINDING_CHANGED")
        else:
            frozen_object(root, manifest["status_sha256"])
        for entries in manifest["entries"].values():
            if set(entries) != {"captures", "notes", "inspection_receipts"}:
                raise Refused("POPULATION_FREEZE_BINDING_CHANGED")
            for kind, rows in entries.items():
                for row in rows:
                    if kind == "captures" and row.get("sha256") is None:
                        continue
                    frozen_object(root, row["sha256"])
    return manifest


RETROSPECTIVE_REGISTRATION_SCHEMA = "forge-c/exp001-retrospective-registration/1"


def approved_retrospective_registration(root: Path, expected_sha256: str) -> dict:
    """Load the single private registration against the reviewed, source-controlled cohort."""
    path = Path(root) / "run/retrospective-registration.json"
    registration = read_frozen_record(path, MAX_RECORD)
    repository = Path(__file__).resolve().parents[4]
    evidence = repository / "evidence/egm-hierarchical-mape-k/exp001-replay/retrospective-review.json"
    protocol = repository / "specs/014-durable-local-autonomy/extensions/hierarchical-mape-k/exp001-request-replay-retrospective.md"
    review_raw = _read_production(evidence)
    review = json.loads(review_raw)
    cohort = review["approved_cohort"]
    expected = {
        "schema": RETROSPECTIVE_REGISTRATION_SCHEMA, "mode": "RETROSPECTIVE",
        "protocol_sha256": hashlib.sha256(_read_production(protocol)).hexdigest(),
        "owner_approval_ref": review["approval_ref"],
        "independent_review_sha256": hashlib.sha256(review_raw).hexdigest(),
        **cohort,
    }
    if (review["protocol_sha256"] != expected["protocol_sha256"]
            or review["review"]["rounds"][-1]["decision"] != "ACCEPT"
            or hashlib.sha256(canonical(registration)).hexdigest() != expected_sha256
            or set(registration) != set(expected) | {"registered_at", "seal"}
            or any(registration.get(key) != value for key, value in expected.items())
            or utc_instant(registration.get("registered_at")) is None):
        raise Refused("RETROSPECTIVE_REGISTRATION_INVALID")
    return registration


def registered_variant_record(registration: dict) -> dict:
    repository = Path(__file__).resolve().parents[4]
    folder = repository / "evidence/egm-hierarchical-mape-k/exp001-replay/variant"
    record = approved_variant_record(folder / "variant-record.json", registration["variant_record_sha256"],
                                     folder / "appendix-a-variant.md")
    if record["approval"]["appendix_sha256"] != registration["appendix_sha256"]:
        raise Refused("RETROSPECTIVE_REGISTRATION_INVALID", "appendix")
    return record


def retrospective_provenance(registration: dict) -> dict:
    """Record-level provenance; the sampling population projection remains unchanged."""
    return {"mode": "RETROSPECTIVE", "registration_sha256": digest(registration),
            "registration_seal": registration["seal"], "historical_cutoffs": registration["cutoffs"]}


def require_p0_before_cutoff(record: dict, cutoff: datetime) -> None:
    approval = record.get("approval", {}).get("date")
    revision = record.get("rv_recipe", {}).get("author_and_committer_date")
    try:
        # A date-only approval can establish precedence only if its entire UTC day preceded T0.
        date_only = isinstance(approval, str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", approval)
        if date_only:
            approved_before = datetime.fromisoformat(approval).replace(tzinfo=timezone.utc) + timedelta(days=1)
        else:
            approved_before = datetime.fromisoformat(approval)
        revision_at = datetime.fromisoformat(revision)
        if approved_before.tzinfo is None or revision_at.tzinfo is None:
            raise ValueError("unbound time")
    except (TypeError, ValueError):
        raise Refused("P0_PREREGISTRATION_TIME_INVALID") from None
    if approved_before > cutoff or (approved_before == cutoff and not date_only) or revision_at >= cutoff:
        raise Refused("P0_PREREGISTRATION_AFTER_CUTOFF")


def population_cutoff(state: Path, preseal_order: str, started: datetime,
                      configured_t0: str | None = None):
    status_path = Path(state) / "workorders" / preseal_order / "detailed-design/status.json"
    status_raw = _read_production(status_path)
    status = json.loads(status_raw)
    if status.get("work_order") != preseal_order:
        raise Refused("POPULATION_CUTOFF_ORDER_CHANGED")
    from ..inspection.process_acceptance import WITH_FINDINGS
    terminal = status.get("state") in ("BLOCKED", "PASS", WITH_FINDINGS, "QUALIFICATION_COMPLETE", "FAILED", "CANCELLED", "STOPPED")
    cutoff = required_cutoff(status.get("at")) if terminal else started
    if not terminal and status.get("state") not in ("QUEUED", "RUNNING", "STAGE_COMPLETE", "RECOVERING"):
        raise Refused("POPULATION_CUTOFF_STATE_INVALID")
    if cutoff > started or (configured_t0 is not None and required_cutoff(configured_t0) != cutoff):
        raise Refused("POPULATION_CUTOFF_MISMATCH")
    return status_raw, terminal, cutoff


def require_own_order_path(state: Path, path: Path) -> None:
    """Bind the physical evidence path to its declared position below the production state root."""
    try:
        relative = path.relative_to(state)
        if path.resolve(strict=True) != state.resolve(strict=True) / relative:
            raise ValueError("redirected order evidence")
    except (OSError, RuntimeError, ValueError):
        raise Refused("POPULATION_ORDER_PATH_CHANGED", path.name) from None


def freeze_population_inputs(root: Path, orders: list[str], state: Path, preseal_order: str,
                             variant_sha256: str, *, configured_t0: str | None = None,
                             variant_record: dict | None = None, now=None,
                             registration: dict | None = None) -> dict:
    """Freeze private exact capture, note and inspection-receipt bytes once, at the authoritative cutoff."""
    folder = Path(root) / "frozen-inputs"
    target = folder / "manifest.json"
    attempt_path = folder / "attempt.json"
    if _STAGE_ACTIVE and (now is not None or variant_record is None):
        raise Refused("REPLAY_INJECTION_REFUSED", "population_freeze")
    if (preseal_order not in orders or len(set(orders)) != len(orders)
            or any(not re.fullmatch(r"WO-[A-Z0-9-]+-\d+", order) for order in orders)
            or not re.fullmatch(r"[a-f0-9]{64}", variant_sha256)):
        raise Refused("POPULATION_ORDERS_INVALID")
    provenance = retrospective_provenance(registration) if registration else {}
    if registration is not None:
        if (registration["orders"] != orders or preseal_order != orders[0]
                or registration["variant_record_sha256"] != variant_sha256 or configured_t0 is not None):
            raise Refused("RETROSPECTIVE_REGISTRATION_INVALID")
    if target.exists() or target.is_symlink():
        previous = read_frozen_manifest(root, verify_objects=False)
        if (previous.get("orders") != orders or previous.get("preseal_order") != preseal_order
                or previous.get("variant_record_sha256") != variant_sha256
                or (configured_t0 is not None and required_cutoff(configured_t0) != required_cutoff(previous.get("t0")))
                or (previous.get("mode") == "RETROSPECTIVE") != (registration is not None)
                or any(previous.get(key) != value for key, value in provenance.items())):
            raise Refused("POPULATION_FREEZE_BINDING_CHANGED")
        if registration is not None:
            if required_cutoff(registration["registered_at"]) >= required_cutoff(previous["freeze_started"]):
                raise Refused("RETROSPECTIVE_REGISTRATION_LATE")
        elif variant_record is not None:
            require_p0_before_cutoff(variant_record, required_cutoff(previous["t0"]))
        verified = read_frozen_manifest(root)
        if verified["seal"] != previous["seal"]:
            raise Refused("POPULATION_FREEZE_BINDING_CHANGED")
        return verified
    if attempt_path.exists() or attempt_path.is_symlink() or (folder / "objects").exists():
        raise Refused("POPULATION_FREEZE_INCOMPLETE")
    started = now or datetime.now(timezone.utc)
    version = "2" if registration is not None else "1"
    if registration is not None:
        if required_cutoff(registration["registered_at"]) >= started:
            raise Refused("RETROSPECTIVE_REGISTRATION_LATE")
        statuses = {}
        cutoffs = {}
        for order in orders:
            expected = registration["cutoffs"][order]
            require_own_order_path(Path(state), Path(state) / "workorders" / order / "detailed-design/status.json")
            raw, terminal, cutoff = population_cutoff(state, order, started, expected["at"])
            status = json.loads(raw)
            if not terminal or {"state": status.get("state"), "at": status.get("at")} != expected:
                raise Refused("RETROSPECTIVE_TERMINAL_STATUS_CHANGED", order)
            statuses[order] = raw
            cutoffs[order] = cutoff
        cutoff_fields = {**provenance, "status_sha256_by_order":
                         {order: hashlib.sha256(raw).hexdigest() for order, raw in statuses.items()}}
    else:
        status_raw, terminal, cutoff = population_cutoff(state, preseal_order, started, configured_t0)
        if variant_record is not None:
            require_p0_before_cutoff(variant_record, cutoff)
        cutoffs = dict.fromkeys(orders, cutoff)
        statuses = {preseal_order: status_raw}
        cutoff_fields = {"t0": cutoff.isoformat().replace("+00:00", "Z"),
                         "t0_source": "TERMINAL_ORDER" if terminal else "SEALING_START",
                         "status_sha256": hashlib.sha256(status_raw).hexdigest()}
    attempt = {"schema": f"forge-c/exp001-population-attempt/{version}", "orders": orders, "preseal_order": preseal_order,
               "freeze_started": started.isoformat().replace("+00:00", "Z"),
               "variant_record_sha256": variant_sha256, **cutoff_fields}
    attempt["seal"] = digest(attempt)
    immutable_json(attempt_path, attempt)

    def keep(raw):
        sha = hashlib.sha256(raw).hexdigest()
        immutable_bytes(folder / "objects" / sha, raw)
        return sha

    def cutoff_record(raw, *, strict=False):
        try:
            value = json.loads(raw)
        except (ValueError, UnicodeError):
            if strict:
                raise Refused("POPULATION_EVIDENCE_UNREADABLE") from None
            return None
        instant = utc_instant(value.get("at")) if isinstance(value, dict) else None
        if instant is None and strict:
            raise Refused("POPULATION_EVIDENCE_UNREADABLE")
        return instant

    for raw in statuses.values():
        keep(raw)
    entries = {}
    for order in orders:
        cutoff = cutoffs[order]
        captures, notes, receipts = [], [], []
        capdir = Path(state) / "model-exchanges/structured" / order / "SWE.3"
        detail = Path(state) / "workorders" / order / "detailed-design"
        if registration is not None:
            for directory in (capdir, detail / "tasks"):
                if directory.exists() or directory.is_symlink():
                    require_own_order_path(Path(state), directory)
        for name, raw in read_captures(capdir):
            instant = cutoff_record(raw) if raw is not None else None
            if registration is not None and raw is not None:
                try:
                    capture = json.loads(raw)
                except (ValueError, UnicodeError):
                    capture = None
                if isinstance(capture, dict) and (capture.get("work_order", order) != order
                                                  or capture.get("phase", "SWE.3") != "SWE.3"):
                    raise Refused("POPULATION_CAPTURE_ORDER_CHANGED", name)
            if instant is not None and instant > cutoff:
                continue
            captures.append({"file": name, "sha256": keep(raw) if raw is not None else None})
        for path in sorted((detail / "tasks").glob("propose-uspec-*/*.visit-*.json")):
            if registration is not None:
                require_own_order_path(Path(state), path)
            raw = _read_production(path)
            if cutoff_record(raw, strict=True) <= cutoff:
                if registration is not None:
                    note = json.loads(raw)
                    key, visit = note.get("key"), note.get("attempt")
                    if (not isinstance(key, str) or not re.fullmatch(r"[a-f0-9]{64}", key)
                            or type(visit) is not int or visit < 1 or path.name != f"{key}.visit-{visit}.json"
                            or note.get("task") != path.parent.name or note.get("role") != "swe3-author"
                            or note.get("work_order", order) != order or note.get("phase", "SWE.3") != "SWE.3"):
                        raise Refused("POPULATION_NOTE_IDENTITY_INVALID", path.name)
                notes.append({"task": path.parent.name, "file": path.name, "sha256": keep(raw)})
        for path in sorted((detail / "tasks").glob("inspect-USPEC-*/*.json")):
            if not re.fullmatch(r"[a-f0-9]{64}", path.stem):
                continue
            if registration is not None:
                require_own_order_path(Path(state), path)
            raw = _read_production(path)
            if cutoff_record(raw, strict=True) > cutoff:
                continue
            value = json.loads(raw)
            body = {key: value for key, value in value.items() if key != "receipt_sha256"}
            from ..lrtx.swe3_tasks import identity
            if (value.get("receipt_sha256") != identity(body) or value.get("key") != path.stem
                    or value.get("task") != path.parent.name or value.get("role") != "swe3-inspector"
                    or registration is not None and (value.get("work_order", order) != order
                                                     or value.get("phase", "SWE.3") != "SWE.3")):
                raise Refused("POPULATION_INSPECTION_RECEIPT_INVALID", path.name)
            receipts.append({"task": path.parent.name, "file": path.name, "sha256": keep(raw)})
        entries[order] = {"captures": captures, "notes": notes, "inspection_receipts": receipts}
    result = {key: value for key, value in attempt.items() if key not in ("schema", "seal")}
    result.update(schema=f"forge-c/exp001-population-freeze/{version}", attempt_seal=attempt["seal"], entries=entries)
    result["seal"] = digest(result)
    immutable_json(target, result)
    return result


def frozen_object(root: Path, sha: str) -> bytes:
    if not re.fullmatch(r"[a-f0-9]{64}", sha):
        raise Refused("POPULATION_OBJECT_ID_INVALID")
    raw = _read_production(Path(root) / "frozen-inputs/objects" / sha, MAX_CAPTURE, immutable=True)
    if hashlib.sha256(raw).hexdigest() != sha:
        raise Refused("POPULATION_OBJECT_CHANGED", sha)
    return raw


def frozen_order_cutoff(manifest: dict, order: str) -> str:
    if manifest.get("mode") == "RETROSPECTIVE":
        return manifest["historical_cutoffs"][order]["at"]
    return manifest["t0"]


def frozen_order_inputs(root: Path, order: str, t0: str, expected_seal: str):
    manifest = read_frozen_manifest(root, verify_objects=False)
    if (manifest["seal"] != expected_seal or order not in manifest["entries"]
            or required_cutoff(frozen_order_cutoff(manifest, order)) != required_cutoff(t0)):
        raise Refused("POPULATION_FREEZE_BINDING_CHANGED")
    entries = manifest["entries"][order]
    captures = [(row["file"], frozen_object(root, row["sha256"]) if row["sha256"] else None)
                for row in entries["captures"]]
    notes = {}
    for row in entries["notes"]:
        notes.setdefault(row["task"], []).append(json.loads(frozen_object(root, row["sha256"])))
    return captures, notes



def population(captures: list[tuple[str, bytes | None]], notes: dict[str, list[dict]], t0: str,
               *, expected_order: str | None = None) -> list[dict]:
    """Captures are (file name, exact bytes or None when unreadable). The population is every `propose-uspec-*`
    Author capture with `at <= t0`. A capture that cannot be read or parsed, or a population capture without an
    `at` string, cannot be placed and is listed with `CAPTURE_UNREADABLE` (section 1: nothing excluded silently)."""
    cutoff = required_cutoff(t0)
    notes = {task: bounded_notes(rows, cutoff) for task, rows in notes.items()}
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
        if expected_order is not None and (capture.get("work_order") != expected_order or capture.get("phase") != "SWE.3"):
            unreadable.append((name, raw))
            continue
        at = utc_instant(capture.get("at"))
        if at is None:
            unreadable.append((name, raw))
            continue
        if at <= cutoff:
            rows.append((at, name, raw, capture))
    seen: set[str] = set()
    out = []
    for at, name, raw, capture in sorted(rows, key=lambda row: (row[0], row[1])):
        code = content_code(capture, raw, notes.get(capture["task"], []), seen)
        out.append({"capture_sha256": hashlib.sha256(raw).hexdigest(), "file": name, "at": capture["at"],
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


def allocate(items: list[dict], size: int = B_SIZE) -> dict:
    """B24, then A6 (at least 4 or STAGE_A_REDUCED), then the B32 extras (EXP-D23). `items` carry `rank` and
    `stratum`. Raises NOT_FEASIBLE_ON_REPLAY below 24 eligible items (EXP-D17). `size` differs from B_SIZE only
    for `phase1_selection`, which uses the first set alone."""
    if len(items) < size:
        raise Refused("NOT_FEASIBLE_ON_REPLAY", f"eligible={len(items)}")
    by = {}
    for item in sorted(items, key=lambda item: item["rank"]):
        by.setdefault(item["stratum"], []).append(item["capture_sha256"])
    strata = sorted(by)
    if len(strata) > size:
        raise Refused("TOO_MANY_STRATA")
    count = {key: len(by[key]) for key in strata}
    first = _hamilton(size - len(strata), {key: count[key] - 1 for key in strata},
                      {key: count[key] - 1 for key in strata})
    b24_n = {key: 1 + first[key] for key in strata}
    left = {key: count[key] - b24_n[key] for key in strata}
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
             "gpu_transform", "C_A", "C_I", "constants", "simulation_seed", "deadline", "m0"}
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

    need(isinstance(manifest, dict), "keys")
    if manifest.get("schema") == RETROSPECTIVE_SAMPLE_SCHEMA:
        extra = {"mode", "historical_cutoffs", "registration_sha256", "registration_seal", "population_freeze_seal"}
        need(set(manifest) == SEAL_KEYS - {"t0"} | extra, "keys")
        need(manifest["mode"] == "RETROSPECTIVE", "mode")
        need(all(isinstance(manifest[key], str) and _HEX64.fullmatch(manifest[key])
                 for key in ("registration_sha256", "registration_seal", "population_freeze_seal")), "provenance")
        cutoffs = manifest["historical_cutoffs"]
        need(isinstance(cutoffs, dict) and len(cutoffs) == 2 and
             all(re.fullmatch(r"WO-[A-Z0-9-]+-\d+", order) and isinstance(value, dict)
                 and set(value) == {"state", "at"} and utc_instant(value["at"]) is not None
                 for order, value in cutoffs.items()), "historical_cutoffs")
    else:
        need(set(manifest) == SEAL_KEYS, "keys")
        need(manifest["schema"] == SAMPLE_SCHEMA, "schema")
        need(utc_instant(manifest["t0"]) is not None, "t0")
    population = manifest["population"]
    need(isinstance(population, list) and population, "population")
    need(manifest["population_digest"] == digest(population), "population_digest")
    need(manifest["nonce"] == nonce(manifest["population_digest"]).hex()
         and manifest["nonce_derivation"] == NONCE_DERIVATION, "nonce")
    seed = bytes.fromhex(manifest["nonce"])
    eligible = {row["capture_sha256"] for row in population if row.get("code") == "ELIGIBLE"}
    # review D3: the cut points, strata, ranks and allocation are recomputed from the sealed population and the
    # sealed M0 measures (`m0`: order, native measured_input and hold of every eligible capture)
    m0 = manifest["m0"]
    m0_keys = {"order", "measured_input", "hold"}
    if manifest["schema"] == RETROSPECTIVE_SAMPLE_SCHEMA:
        m0_keys |= {"answer_only_tokens", "inspector_measured_input", "gpu_inspector_completion_tokens"}
    need(isinstance(m0, dict) and set(m0) == eligible and all(
        isinstance(row, dict) and set(row) == m0_keys and type(row["measured_input"]) is int
        and isinstance(row["order"], str) and type(row["hold"]) is bool for row in m0.values()), "m0")
    if manifest["schema"] == RETROSPECTIVE_SAMPLE_SCHEMA:
        need(all(0 <= row["measured_input"] <= CONTEXT - C_FLOOR and
                 all(type(row[key]) is int and row[key] >= 0 for key in
                     ("answer_only_tokens", "inspector_measured_input", "gpu_inspector_completion_tokens"))
                 for row in m0.values()), "m0 measures")
        need(manifest["C_A"] == author_cap([row["answer_only_tokens"] for row in m0.values()]), "C_A")
        try:
            expected_deadline = {**deadline_check([row["inspector_measured_input"] for row in m0.values()],
                                                 [row["gpu_inspector_completion_tokens"] for row in m0.values()]), "ok": True}
        except Refused:
            raise Refused("SAMPLE_SEAL_INVALID", "deadline") from None
        need(manifest["deadline"] == expected_deadline, "deadline evidence")
    cuts = terciles([row["measured_input"] for row in m0.values()])
    need(manifest["cut_points"] == {"measured_input": list(cuts)}, "cut_points")
    for row in population:
        expected = None
        if row.get("code") == "ELIGIBLE":
            mine = m0[row["capture_sha256"]]
            expected = stratum(mine["order"], tercile(mine["measured_input"], cuts), mine["hold"])
        need(row.get("stratum") == expected, "stratum " + str(row.get("capture_sha256")))
    a6, b24, b32 = manifest["A6"], manifest["B24"], manifest["B32"]
    need(all(isinstance(x, list) and len(set(x)) == len(x) for x in (a6, b24, b32)), "sets")
    need(len(b24) == B_SIZE and b32[:B_SIZE] == b24 and not set(a6) & set(b32), "B24/B32/A6")
    need(manifest["extras"] == len(b32) - B_SIZE and 0 <= manifest["extras"] <= EXTRA_SIZE, "extras")
    need(manifest["stage_a_reduced"] is (len(a6) < A_MIN) and len(a6) <= A_SIZE, "stage_a_reduced")
    try:
        allocation = allocate([{"capture_sha256": row["capture_sha256"], "stratum": row["stratum"],
                                "rank": rank_key(seed, row["capture_sha256"])}
                               for row in population if row.get("code") == "ELIGIBLE"])
    except Refused as exc:
        raise Refused("SAMPLE_SEAL_INVALID", "allocation " + exc.code) from None
    need(all(manifest[key] == allocation[key] for key in ("B24", "A6", "B32", "extras", "stage_a_reduced")),
         "allocation")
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
                 and (manifest["schema"] == RETROSPECTIVE_SAMPLE_SCHEMA or value["measured_input"] + C_FLOOR <= CONTEXT)
                 and value["measured_input"] >= 0 and _HEX64.fullmatch(value["transformed_sha256"]),
                 f"{arm} transform {key}")
        need(item["control"]["max_tokens"] == item["variant"]["max_tokens"], "max_tokens " + key)
        if manifest["schema"] == RETROSPECTIVE_SAMPLE_SCHEMA:
            # Native measurement includes output-control fields. The final cap may legitimately change the
            # measured input compared with the provisional M0 cap. M0 determines strata, final arms must fit.
            need(all(0 < item[arm]["max_tokens"] <= manifest["C_A"]
                     and item[arm]["measured_input"] + item[arm]["max_tokens"] <= CONTEXT
                     for arm in ("control", "variant")), "cap " + key)
            control, variant = (base64.b64decode(item[arm]["body_b64"], validate=True)
                                for arm in ("control", "variant"))
            c_start, c_end = item["control"]["span"]
            v_start, v_end = item["variant"]["span"]
            need(control[:c_start] == variant[:v_start] and control[c_end:] == variant[v_end:]
                 and arms_differ_only_in_span(json.loads(control), json.loads(variant)), "R4 " + key)
    need(isinstance(manifest["gpu_transform"], dict) and manifest["gpu_transform"], "gpu_transform")
    if manifest["schema"] == RETROSPECTIVE_SAMPLE_SCHEMA:
        need({row["order"] for row in m0.values()} <= {order_label(order) for order in cutoffs},
             "historical_order_membership")
        by_order = {}
        for sha in items:
            by_order.setdefault(m0[sha]["order"], set()).add(sha)
        need(set(manifest["gpu_transform"]) == set(by_order), "gpu_transform orders")
        for order, record in manifest["gpu_transform"].items():
            need(isinstance(record, dict) and isinstance(record.get("profile"), str)
                 and isinstance(record.get("profile_sha256"), str) and _HEX64.fullmatch(record["profile_sha256"])
                 and set(record.get("items", {})) == by_order[order], "gpu_transform " + order)
            for entry in record["items"].values():
                need(isinstance(entry, dict) and set(entry) == {"gpu_max_tokens", "reasoning_effort", "gpu_transformed_sha256"}
                     and type(entry["gpu_max_tokens"]) is int and isinstance(entry["gpu_transformed_sha256"], str)
                     and _HEX64.fullmatch(entry["gpu_transformed_sha256"]), "gpu_transform item " + order)
    for label, record in manifest["gpu_transform"].items():
        if "scoring_inputs_sha256" in record:
            need(isinstance(record["scoring_inputs_sha256"], str) and _HEX64.fullmatch(record["scoring_inputs_sha256"])
                 and isinstance(record.get("reasoning_policy"), dict), "scoring inputs " + label)
        elif _STAGE_ACTIVE:
            raise Refused("SCORING_INPUT_BINDING_MISSING", label)
    need(type(manifest["C_A"]) is int and manifest["C_A"] >= C_A_MIN and manifest["C_I"] == C_I, "caps")
    need(manifest["constants"] == SEAL_CONSTANTS, "constants")
    need(type(manifest["simulation_seed"]) is int, "simulation_seed")
    deadline = manifest["deadline"]
    need(isinstance(deadline, dict) and deadline.get("ok") is True, "deadline")


def verify_sample_provenance(root: Path, manifest: dict) -> None:
    if manifest.get("schema") == SAMPLE_SCHEMA:
        registration = root / "run/retrospective-registration.json"
        frozen_path = root / "frozen-inputs/manifest.json"
        if registration.exists() or registration.is_symlink() or (
                (frozen_path.exists() or frozen_path.is_symlink())
                and read_frozen_manifest(root, verify_objects=False).get("mode") == "RETROSPECTIVE"):
            raise Refused("SAMPLE_SEAL_CHANGED", "replay mode")
    elif manifest.get("schema") == RETROSPECTIVE_SAMPLE_SCHEMA:
        frozen = read_frozen_manifest(root)
        if (frozen["seal"] != manifest["population_freeze_seal"] or any(
                frozen.get(key) != manifest[key] for key in ("mode", "historical_cutoffs", "registration_sha256",
                                                             "registration_seal"))):
            raise Refused("SAMPLE_SEAL_CHANGED", "population")
        registration = approved_retrospective_registration(root, manifest["registration_sha256"])
        if (frozen["variant_record_sha256"] != registration["variant_record_sha256"]
                or manifest["variant_record"] != registered_variant_record(registration)):
            raise Refused("SAMPLE_SEAL_CHANGED", "variant")
        if (frozen["orders"] != registration["orders"] or frozen["preseal_order"] != registration["orders"][0]
                or required_cutoff(registration["registered_at"]) >= required_cutoff(frozen["freeze_started"])
                or any(frozen.get(key) != value for key, value in retrospective_provenance(registration).items())):
            raise Refused("SAMPLE_SEAL_CHANGED", "registration")
        records, input_rows, items = reconcile_m0_population(root, frozen, registration)
        require_preseal_proof(frozen, records, input_rows, items)
        rows, assessments = [], {}
        for order, record in records.items():
            if record.get("preseal") or any(row["code"] == "M0_NOT_RUN" for row in record["population"]):
                raise Refused("SAMPLE_SEAL_CHANGED", "incomplete M0")
            for row in record["population"]:
                rows.append(dict(row))
                if row["code"] != "ELIGIBLE":
                    continue
                sha = row["capture_sha256"]
                m0 = items[(order, sha)]
                assessments[sha] = {"order": order_label(order), "measured_input": m0["measured_input"],
                                    "hold": operation_hold(root, frozen, order, m0["h9"]["spec"]),
                                    "inspector_measured_input": m0["h9"]["measured_input"],
                                    "gpu_inspector_completion_tokens": m0["h9"]["completion_tokens"],
                    "answer_only_tokens": m0["answer_only_tokens"]}
        if set(assessments) != set(manifest["m0"]):
            raise Refused("SAMPLE_SEAL_CHANGED", "M0 census")
        for sha, expected in assessments.items():
            if any(manifest["m0"][sha].get(key) != value for key, value in expected.items()):
                raise Refused("SAMPLE_SEAL_CHANGED", "M0 census measurement")
        cuts = terciles([row["measured_input"] for row in assessments.values()])
        for row in rows:
            if row["code"] == "ELIGIBLE":
                measured = assessments[row["capture_sha256"]]
                row["stratum"] = stratum(measured["order"], tercile(measured["measured_input"], cuts), measured["hold"])
        expected, population_digest, _ = freeze(rows)
        if expected != manifest["population"] or population_digest != manifest["population_digest"]:
            raise Refused("SAMPLE_SEAL_CHANGED", "M0 census uniformity")
        by_label = {order_label(order): order for order in registration["orders"]}
        for label, gpu in manifest["gpu_transform"].items():
            order = by_label[label]
            scoring_sha = gpu.get("scoring_inputs_sha256")
            if scoring_sha is not None:
                if scoring_sha != records[order].get("scoring_inputs_sha256"):
                    raise Refused("SCORING_INPUT_BINDING_CHANGED", "M0")
                scoring = read_scoring_inputs(root, order, scoring_sha)
                if (scoring["source"]["revision"] != registration["revisions"][order]["rp"]
                        or scoring["source"]["profile_sha256"] != gpu["profile_sha256"]
                        or scoring["source"]["reasoning_policy"] != gpu["reasoning_policy"]):
                    raise Refused("SCORING_INPUT_BINDING_CHANGED", "R7")
            elif _STAGE_ACTIVE:
                raise Refused("SCORING_INPUT_BINDING_MISSING", order)
        for sha, item in manifest["items"].items():
            order = by_label.get(manifest["m0"][sha]["order"])
            if registration["revisions"].get(order) != {"rp": item["Rp"], "rv": item["Rv"]}:
                raise Refused("SAMPLE_SEAL_CHANGED", "revisions")
            m0 = items[(order, sha)]
            capture = json.loads(frozen_object(root, sha))
            if (m0.get("capture_sha256") != sha or m0.get("code") != "ELIGIBLE"
                    or m0.get("r1_verified") is not True or m0.get("r6_verified") is not True
                    or m0.get("variant_body_sha256") != item["variant"]["body_sha256"]
                    or m0.get("span_c") != item["control"]["span"] or m0.get("span_v") != item["variant"]["span"]
                    or m0.get("note_sha256") != item["note_sha256"]
                    or m0["h9"]["capture_sha256"] != item["h9"]["capture_sha256"] or m0["h9"]["spec"] != item["h9"]["spec"]
                    or hashlib.sha256(json.dumps(capture["request"]).encode()).hexdigest() != item["control"]["body_sha256"]):
                raise Refused("SAMPLE_SEAL_CHANGED", "M0 treatment")


def seal(root: Path, manifest: dict) -> str:
    """Publish the sample manifest once (mode 0400, nlink 1) after `validate_seal`; returns the sha256 of its
    bytes. Only a dry-run manifest skips the field check."""
    if manifest.get("schema") not in (SAMPLE_SCHEMA, RETROSPECTIVE_SAMPLE_SCHEMA):
        raise Refused("SAMPLE_SCHEMA_INVALID")
    if manifest.get("schema") == RETROSPECTIVE_SAMPLE_SCHEMA or manifest.get("dry_run") is not True:
        validate_seal(manifest)
    verify_sample_provenance(root, manifest)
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
    if canonical(manifest) != raw or manifest.get("schema") not in (SAMPLE_SCHEMA, RETROSPECTIVE_SAMPLE_SCHEMA):
        raise Refused("SAMPLE_SEAL_CHANGED", "bytes")
    if _STAGE_ACTIVE and manifest.get("dry_run"):
        raise Refused("SAMPLE_SEAL_CHANGED", "dry run")
    if manifest.get("schema") == RETROSPECTIVE_SAMPLE_SCHEMA or _STAGE_ACTIVE:
        validate_seal(manifest)
    verify_sample_provenance(root, manifest)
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


def approved_variant_record(path: Path, expected_sha256: str, appendix: Path) -> dict:
    """Load the pre-approved P0 record and its bound Appendix A bytes."""
    raw = _read_production(path)
    if hashlib.sha256(raw).hexdigest() != expected_sha256:
        raise Refused("R4_VARIANT_RECORD_CHANGED")
    record = json.loads(raw)
    approval = record.get("approval", {}) if isinstance(record, dict) else {}
    rows = record.get("constraint_table", []) if isinstance(record, dict) else []
    if (not isinstance(record, dict) or record.get("schema") != "forge-c/exp001-variant-record/1"
            or approval.get("status") != "APPROVED" or not approval.get("by") or not approval.get("date")
            or appendix.name != approval.get("appendix_file")
            or hashlib.sha256(_read_production(appendix)).hexdigest() != approval.get("appendix_sha256")
            or not isinstance(rows, list) or len(rows) != 10
            or any(not isinstance(row, dict) or not row.get("current") or not row.get("variant") for row in rows)
            or [row.get("row") for row in rows] != list(range(1, 11))
            or not isinstance(record.get("rp"), list)):
        raise Refused("R4_VARIANT_APPROVAL_INVALID")
    return record


def verify_variant_binding(record: dict, order: str, repo: Path, baseline: str, candidate: str,
                           *, cutoff: datetime | None = None, registration: dict | None = None) -> dict:
    """Verify the actual Git pair against the pre-approved P0 treatment before opening its harness."""
    suffix = re.search(r"-(\d+)$", order)
    label = "r" + suffix[1] if suffix else None
    matches = [row for row in record.get("rp", []) if isinstance(row, dict) and row.get("order") == label]
    if len(matches) != 1:
        raise Refused("R4_VARIANT_BINDING_INVALID", order)
    bound = matches[0]
    if (bound.get("rp") != baseline or bound.get("rv") != candidate
            or bound.get("rp_assignment_equals_reference") is not True):
        raise Refused("R4_VARIANT_BINDING_INVALID", order)
    if registration is not None:
        if registration["revisions"].get(order) != {"rp": baseline, "rv": candidate}:
            raise Refused("RETROSPECTIVE_REGISTRATION_INVALID", order)
        cutoff = required_cutoff(registration["registered_at"])
    elif cutoff is not None:
        require_p0_before_cutoff(record, cutoff)
    if cutoff is not None:
        try:
            recipe_at = datetime.fromisoformat(record["rv_recipe"]["author_and_committer_date"])
            if recipe_at.tzinfo is None or recipe_at >= cutoff:
                raise Refused("R4_VARIANT_COMMIT_TIME_INVALID", order)
            actual_dates = [datetime.fromisoformat(value) for value in
                            _git(repo, "show", "-s", "--format=%aI%n%cI", candidate).decode().splitlines()]
        except (KeyError, TypeError, ValueError, UnicodeError):
            raise Refused("R4_VARIANT_COMMIT_TIME_INVALID", order) from None
        if actual_dates != [recipe_at, recipe_at]:
            raise Refused("R4_VARIANT_COMMIT_TIME_MISMATCH", order)
    document = verify_variant(repo, baseline, candidate)
    if (document["cases"][0]["arms"] != bound.get("arms")
            or document["roles"] != bound.get("skills") or document["treatment"] != bound.get("treatment")
            or document["treatment"]["candidate_assignment_sha256"] != record.get("candidate_assignment_sha256")
            or document["treatment"]["baseline_assignment_sha256"] != record.get("baseline_assignment_sha256")):
        raise Refused("R4_VARIANT_BINDING_INVALID", order)
    return document


async def transform(workers, client, body: bytes, cap: int, *, measure=None, max_tokens: int | None = None):
    """R5: sanitize with the CPU policy, the replay overrides, then a two-pass `max_tokens`; returns
    (transformed body, final measurement, transformed_sha256)."""
    if measure is not None and _STAGE_ACTIVE:
        raise Refused("REPLAY_INJECTION_REFUSED", "measure")  # review D1: the sealed M0 digests use the real one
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
    """H9: the unique `SOURCE E<nn> (sha256 <12 hex>):` block whose text starts with `<spec>\\n`; its remainder.
    The label carries the first 12 hex digits of the source digest (`lrtx/structured.py:379`, `sha256[:12]`); the
    first real r24 Inspector capture showed it (the 64-digit pattern found 0 blocks)."""
    # Every SOURCE label ends the previous block, including a guided packet's non-E menu source
    # (`exact-excerpt-menu-by-criterion`, `lrtx/swe3_review.py:389`), which follows the E sources.
    blocks = re.split(r"(?m)^SOURCE (\S+) \(sha256 [0-9a-f]{12}\):\n", content)
    found = []
    for index in range(1, len(blocks) - 1, 2):
        text = blocks[index + 1]
        if re.fullmatch(r"E\d+", blocks[index]) and text.startswith(spec + "\n"):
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


def unfinished_publication(path: Path) -> bool:
    """A durable writer can be interrupted between linking the canonical file and removing its temporary name."""
    try:
        info = path.lstat()
    except FileNotFoundError:
        return False
    if not stat.S_ISREG(info.st_mode) or stat.S_IMODE(info.st_mode) != 0o400 or info.st_nlink != 2:
        return False
    for temporary in path.parent.glob(".publish-*"):
        alias = temporary.lstat()
        if stat.S_ISREG(alias.st_mode) and (alias.st_dev, alias.st_ino) == (info.st_dev, info.st_ino):
            return True
    return False


@dataclass
class Ledger:
    root: Path
    published_only: bool = False  # terminal reporting may retain valid records alongside an unfinished publication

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
                if self.published_only:
                    continue
                raise Refused("LEDGER_INCOMPLETE", path.name)
            match = re.fullmatch(rf"{role}-(\d+|auth-\d+)\.({'|'.join(LEDGER_STATES)})\.json", path.name)
            if match:
                sequence = match[1]
                number = int(sequence.removeprefix("auth-"))
                key = f"auth-{number}" if sequence.startswith("auth-") else number
                if number < 1 or sequence != str(key) or match[2] in out.get(key, {}):
                    raise Refused("LEDGER_INVALID", "noncanonical attempt filename")
                if self.published_only and (unfinished_publication(path) or (match[2] == "QUIESCENT" and
                        unfinished_publication(self.root / "replies" / item / arm / f"{role}-{key}.txt"))):
                    continue
                out.setdefault(key, {})[match[2]] = path
            elif path.name.startswith(role + "-"):
                raise Refused("LEDGER_INVALID", "unknown attempt filename")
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


def role_row(n, files: dict[str, Path], *, allow_pending: bool = False) -> dict:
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
    elif allow_pending and "SENT" in load:
        row.update(effect="SENT_UNKNOWN", charged_tokens=reserved["reserved_tokens"])
    elif allow_pending and reserved:
        row.update(effect="NOT_SENT")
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
        if _STAGE_ACTIVE and not (isinstance(self.guard, PreSendGuard) and self.guard.monitor is not None
                                  and self.guard.cgroup is not None):
            # review D2: under a stage the guard is the real one, with the section 5.6 monitor and the unit cgroup
            raise Refused("REPLAY_GUARD_INCOMPLETE")
        object.__setattr__(self, "_frozen", True)

    def __setattr__(self, name, value):
        # review D1: once constructed under a stage, the hooks and the guard cannot be replaced by assignment
        if name in HOOK_FIELDS and _STAGE_ACTIVE and getattr(self, "_frozen", False):
            raise Refused("REPLAY_INJECTION_REFUSED", name)
        object.__setattr__(self, name, value)


HOOK_FIELDS = frozenset({"measure", "authority", "post", "guard", "client", "workers", "current_instance"})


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
               retry_of: int | None, sealed_sha256: str | None = None, max_tokens: int | None = None,
               pacer: Pacer | None = None) -> dict:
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
    if _STAGE_ACTIVE and (not isinstance(pacer, Pacer) or pacer.guard is not ctx.guard):
        raise Refused("REPLAY_PACER_REQUIRED")
    if ctx.guard is not None:
        if pacer is not None:
            # Keep the guard observation and its quiet-period latch serialized with the periodic sampler.
            if not pacer.ready():
                return {"state": "PAUSED", "reasons": ["PACING_PAUSED"]}
        else:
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
            # the final measurement must be of the body sent, as in `transform` (R5); review N1: its own code,
            # so RECONSTRUCTION_FAILED stays the Author sealed-digest outcome
            return refuse("NATIVE_MEASUREMENT_BODY_CHANGED")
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
    if type(k) is not int or k < 1:
        raise StageStop("LIFETIMES_EXHAUSTED")
    path = root / "run/lifetimes" / f"{k}.json"
    if not path.is_file() and k > MAX_LIFETIMES:
        raise StageStop("LIFETIMES_EXHAUSTED")
    launched = immutable_record(path, 64 * 1024)
    stage = launched.get("stage")
    if stage is None and not _STAGE_ACTIVE:
        # Historic synthetic fixtures predate the stage field.
        used = k
    elif stage in MODEL_STAGES:
        used = 0
        for prior in (root / "run/lifetimes").glob("*.json"):
            row = immutable_record(prior, 64 * 1024)
            if not prior.stem.isdigit() or row.get("k") != int(prior.stem) or row.get("stage") not in MODEL_STAGES:
                raise Refused("LIFETIME_INSTANCE_CHANGED")
            if row["stage"] == stage:
                used += 1
    else:
        raise Refused("LIFETIME_INSTANCE_CHANGED")
    if used > MAX_LIFETIMES:
        raise StageStop("LIFETIMES_EXHAUSTED")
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
    checked = []
    for pid in tree:
        directory = proc / str(pid)
        try:
            status = (directory / "status").read_text()
        except (FileNotFoundError, ProcessLookupError):
            if pid not in pids and not directory.exists():
                continue  # a transient descendant exited before this snapshot could examine it
            raise Refused("CPU_CONFINEMENT_VIOLATED", f"{pid}:unavailable") from None
        match = re.search(r"(?m)^Cpus_allowed_list:\s*(\S+)$", status)
        if not match or match[1] != CPU_SET:
            raise Refused("CPU_CONFINEMENT_VIOLATED", f"{pid}:{match[1] if match else '?'}")
        checked.append(pid)
    return checked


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
    """Check the existing user manager, using its fixed per-UID bus rather than an inherited bus address."""
    runtime = Path("/run/user") / str(os.getuid())
    env = {"PATH": "/usr/bin:/bin", "LC_ALL": "C.UTF-8",
           "XDG_RUNTIME_DIR": str(runtime), "DBUS_SESSION_BUS_ADDRESS": f"unix:path={runtime / 'bus'}"}
    try:
        out = run(["systemctl", "--user", "is-active", *GUARD_SERVICES], env=env,
                  capture_output=True, text=True, timeout=20)
    except (OSError, subprocess.SubprocessError):
        return False
    states = out.stdout.splitlines()
    return out.returncode == 3 and len(states) == len(GUARD_SERVICES) and all(
        state.strip() in {"inactive", "failed"} for state in states)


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


LATENCY_EXCEPTION_DECISION = (Path(__file__).resolve().parents[4] /
                              "evidence/egm-hierarchical-mape-k/exp001-replay/latency-exception-20261222.json")
LATENCY_EXCEPTION_SCHEMA = "forge-c/exp001-latency-exception/1"


def approved_latency_exception(root: Path) -> str | None:
    """The owner decision is part of the checked-out private experiment revision.

    Return the exact private receipt digest. Missing authority keeps the default
    for other roots; the specifically approved root must have its pinned receipt.
    Driver checkout and existing private venue checks are mandatory as before.
    """
    root = Path(root)
    receipt_path = root / "run/latency-exception.json"
    decision_path = LATENCY_EXCEPTION_DECISION
    if not os.path.lexists(decision_path):
        if os.path.lexists(receipt_path):
            raise Refused("LATENCY_EXCEPTION_INVALID")
        return None
    try:
        raw = _read_production(decision_path)
        decision = json.loads(raw)
        if canonical(decision) != raw or set(decision) != {"schema", "root", "owner_approval_ref", "decision",
                "prior_code", "registration_sha256", "population_seal", "scope"}:
            raise Refused("LATENCY_EXCEPTION_INVALID")
        if decision["root"] != str(root):
            if os.path.lexists(receipt_path):
                raise Refused("LATENCY_EXCEPTION_INVALID")
            return None
        if (decision["schema"] != LATENCY_EXCEPTION_SCHEMA or decision["scope"] != "EXP001_PRODUCTION_LATENCY_ADVISORY_ONLY"
                or not decision["owner_approval_ref"] or not decision["decision"]
                or not re.fullmatch(r"[a-f0-9]{40}", decision["prior_code"])
                or root.resolve(strict=True) != root or stat.S_IMODE(root.stat().st_mode) != 0o700
                or decision_path.parents[3] != root / "code" or decision_path.resolve(strict=True) != decision_path
                or (root / "run").resolve(strict=True) != root / "run"
                or (root / "frozen-inputs").resolve(strict=True) != root / "frozen-inputs"):
            raise Refused("LATENCY_EXCEPTION_INVALID")
        receipt = immutable_record(receipt_path)
        code = immutable_record(root / "run/code.json")["commit"]
        expected = {"schema": LATENCY_EXCEPTION_SCHEMA, "root": str(root), "r_code": code,
                    "decision_sha256": hashlib.sha256(raw).hexdigest()}
        if receipt != expected or not re.fullmatch(r"[a-f0-9]{40}", code):
            raise Refused("LATENCY_EXCEPTION_INVALID")
        registration = _read_production(root / "run/retrospective-registration.json", immutable=True)
        frozen = read_frozen_manifest(root, verify_objects=False)
        if (hashlib.sha256(registration).hexdigest() != decision["registration_sha256"]
                or frozen["seal"] != decision["population_seal"]
                or frozen["registration_sha256"] != decision["registration_sha256"]):
            raise Refused("LATENCY_EXCEPTION_INVALID")
        return digest(receipt)
    except (OSError, KeyError, TypeError, ValueError, UnicodeError) as exc:
        raise Refused("LATENCY_EXCEPTION_INVALID", type(exc).__name__) from None


STAGE_B_AMENDMENT_DECISION = (Path(__file__).resolve().parents[4] /
                              "evidence/egm-hierarchical-mape-k/exp001-replay/stage-b-amendment-20261223.json")
STAGE_B_AMENDMENT_PROTOCOL = "specs/014-durable-local-autonomy/extensions/hierarchical-mape-k/exp001-stage-b-amendment.md"
STAGE_B_AMENDMENT_SCHEMA = "forge-c/exp001-stage-b-amendment/1"
STAGE_B_AMENDMENT_SCOPE = "EXP001_STAGE_B_AUTHORS_FIRST_FUTILITY_ONLY"
AMENDED_STAGES = ("stage-b", "result")


def approved_stage_b_amendment(root: Path) -> dict | None:
    """The owner-authorized stage B shortening, bound like the latency exception: a decision committed in the exact
    private revision plus one receipt in the private root. It is the only record that lets a root whose
    `run/code.json` names `prior_code` continue on a second commit, and only for stage B and the result. Without the
    decision, or for any other root, it returns None and the registered protocol is unchanged."""
    root = Path(root)
    receipt_path, decision_path = root / "run/stage-b-amendment.json", STAGE_B_AMENDMENT_DECISION
    if not os.path.lexists(decision_path):
        if os.path.lexists(receipt_path):
            raise Refused("STAGE_B_AMENDMENT_INVALID", "decision absent")
        return None

    def need(ok, what):
        if not ok:
            raise Refused("STAGE_B_AMENDMENT_INVALID", what)

    try:
        raw = _read_production(decision_path)
        decision = json.loads(raw)
        need(canonical(decision) == raw and set(decision) == {"schema", "root", "owner_approval_ref", "decision",
             "prior_code", "manifest_sha256", "registration_sha256", "protocol_sha256", "phase1", "futility", "scope"}, "keys")
        if decision["root"] != str(root):
            need(not os.path.lexists(receipt_path), "receipt in another root")
            return None
        code_root = decision_path.parents[3]
        need(decision["schema"] == STAGE_B_AMENDMENT_SCHEMA and decision["scope"] == STAGE_B_AMENDMENT_SCOPE
             and isinstance(decision["owner_approval_ref"], str) and decision["owner_approval_ref"]
             and isinstance(decision["decision"], str) and decision["decision"], "decision")
        need(_HEX40.fullmatch(decision["prior_code"]) and all(
            _HEX64.fullmatch(decision[key]) for key in ("manifest_sha256", "registration_sha256", "protocol_sha256")), "digests")
        need(decision["futility"] == {"endpoint": "E-T", "continue_if_upper_below": LN_BETTER}, "futility rule")
        need(isinstance(decision["phase1"], list) and len(set(decision["phase1"])) == len(decision["phase1"]) == PHASE1_SIZE,
             "phase 1")
        need(root.resolve(strict=True) == root and stat.S_IMODE(root.stat().st_mode) == 0o700 and code_root == root / "code"
             and decision_path.resolve(strict=True) == decision_path
             and (root / "run").resolve(strict=True) == root / "run", "venue")
        need(sha256_file(code_root / STAGE_B_AMENDMENT_PROTOCOL) == decision["protocol_sha256"], "protocol")
        need(sha256_file(root / "run/retrospective-registration.json") == decision["registration_sha256"], "registration")
        receipt = immutable_record(receipt_path)
        need(set(receipt) == {"schema", "root", "prior_code", "r_code", "decision_sha256"}
             and receipt["schema"] == STAGE_B_AMENDMENT_SCHEMA and receipt["root"] == str(root)
             and receipt["prior_code"] == decision["prior_code"] == immutable_record(root / "run/code.json").get("commit")
             and receipt["decision_sha256"] == hashlib.sha256(raw).hexdigest()
             and _HEX40.fullmatch(receipt["r_code"]) and receipt["r_code"] != receipt["prior_code"], "receipt")
    except Refused:
        raise
    except (OSError, KeyError, TypeError, ValueError, UnicodeError) as exc:
        raise Refused("STAGE_B_AMENDMENT_INVALID", type(exc).__name__) from None
    return {**decision, "r_code": receipt["r_code"], "receipt_sha256": digest(receipt),
            "decision_sha256": receipt["decision_sha256"]}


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
    last_latency_observation: str | None = field(default=None, init=False)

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

    def pre_start(self) -> None:
        """Before loading either worker: services inactive, available memory above the startup floor, confinement."""
        if not guard_services_inactive(self.run):
            raise Refused("START_GUARD_REFUSED", "GUARD_SERVICE_ACTIVE")
        meminfo = (self.proc / "meminfo").read_text()
        match = re.search(r"(?m)^MemAvailable:\s+(\d+) kB$", meminfo)
        if not match or int(match[1]) < START_MEMORY_FLOOR_KIB:
            raise Refused("START_GUARD_REFUSED", "MEMORY_AVAILABLE_LOW")
        self.confinement()
        self.events = self.memory_events()

    def start(self) -> None:
        """Once workers are loaded, recheck services and the actual process trees before any measurements."""
        if not guard_services_inactive(self.run):
            raise Refused("START_GUARD_REFUSED", "GUARD_SERVICE_ACTIVE")
        self.confinement()
        if self.events is None:
            self.events = self.memory_events()

    def check(self, *, confinement: bool = True) -> list[str]:
        """Check pacing causes; defer process-tree confinement only while model workers are being created."""
        if confinement:
            self.confinement()
        events = self.memory_events()
        before = self.events if self.events is not None else events
        base, recent = self.monitor() if self.monitor else ({}, {})
        production_pause = getattr(self.monitor, "pause_reason", None)
        reasons = pause_reasons(base, recent, self.memory_full_avg60(), events["high"] > before["high"],
                                not guard_services_inactive(self.run))
        if production_pause:
            reasons.append(production_pause)
        if events["max"] > before["max"]:
            reasons.append("MEMORY_MAX_EVENTS")
        exception = approved_latency_exception(self.root)
        if exception is not None:
            baseline_wait = (isinstance(self.monitor, CurrentProductionMonitor)
                             and self.monitor.latency_baseline_advisory())
            observed_pause = getattr(self.monitor, "pause_reason", None)
            if observed_pause != production_pause:
                reasons = [reason for reason in reasons if reason != production_pause]
                if observed_pause:
                    reasons.append(observed_pause)
                production_pause = observed_pause
                base, recent = {}, {}
            raw_reasons = list(reasons)
            reasons = [reason for reason in reasons if not reason.startswith("PRODUCTION_SLOWER:")
                       and not (baseline_wait and reason == production_pause)]
            metrics = []
            for key, value in sorted(base.items()):
                last = recent.get(key, [])[-10:]
                metrics.append({"role": key[0], "kind": key[1], "baseline_ms": value,
                                "recent_median_ms": _median(last) if last else None, "recent_count": len(last)})
            sample_at = getattr(self.monitor, "sample_at", None)
            observation = {"approval_sha256": exception, "order": getattr(self.monitor, "order", None),
                           "sample_at": sample_at.isoformat() if sample_at is not None else None,
                           "multiplier": 1.15, "metrics": metrics, "raw_reasons": raw_reasons,
                           "blocking_reasons": reasons, "memory_events": events}
            observation_key = digest(observation)
            if observation_key != self.last_latency_observation:
                self._record("latency-advisory", observation)
                self.last_latency_observation = observation_key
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


@lru_cache(maxsize=64)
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
                ci = t_interval(sample)
                rates[kind]["BETTER" if ci["upper"] < LN_BETTER else "WORSE" if ci["lower"] > LN_WORSE else "NONE"] += 1
            rates[kind] = {key: value / draws for key, value in rates[kind].items()}
        out[label] = rates
    return {"seed": seed, "n": n, "sigma": sigma, "draws": draws, "rates": out}


def stage_a_summary(manifest: dict, manifest_sha256: str, outcomes: dict) -> dict:
    """Apply the pre-registered A/A stop and extension rules to separately accounted control replicas."""
    sample = manifest["A6"]
    selected = manifest["B24"]
    result = {"schema": "forge-c/exp001-replay-stage-a/1", "manifest_sha256": manifest_sha256,
              "items": outcomes, "control_truncation": None, "aa_interval": None, "simulation": None,
              "selected": selected, "status": "READY"}
    if manifest["stage_a_reduced"]:
        if outcomes:
            raise Refused("STAGE_A_REDUCED_UNEXPECTED_OUTCOME")
        result["status"] = "STAGE_A_REDUCED"
        return result
    if set(outcomes) != set(sample) or any(set(pair) != {"control-1", "control-2"} for pair in outcomes.values()):
        raise Refused("STAGE_A_INCOMPLETE")
    ratios, truncated = [], 0
    for item in sample:
        pair = outcomes[item]
        complete = []
        for arm in ("control-1", "control-2"):
            answer = pair[arm]
            if answer.get("state") != "QUIESCENT" or answer.get("finish_reason") != "stop":
                truncated += 1
                continue
            tokens = answer.get("output_tokens")
            if type(tokens) is not int or tokens <= 0:
                raise Refused("STAGE_A_ACCOUNTING_INCOMPLETE")
            complete.append(tokens)
        if len(complete) == 2:
            ratios.append(math.log(complete[0] / complete[1]))
    completed = [answer for pair in outcomes.values() for answer in pair.values()
                 if answer.get("state") == "QUIESCENT" and type(answer.get("output_tokens")) is int
                 and isinstance(answer.get("total_ms"), (int, float)) and answer["total_ms"] > 0]
    if completed:
        seconds = sum(answer["total_ms"] for answer in completed) / 1000
        tokens = sum(answer["output_tokens"] for answer in completed)
        result["author_rate"] = {"output_tokens": tokens, "elapsed_s": seconds,
                                 "effective_output_tokens_per_s": tokens / seconds,
                                 "measured_replies": len(completed)}
    result["control_truncation"] = truncated / (2 * len(sample))
    if result["control_truncation"] > 0.20:
        result.update(status="INCONCLUSIVE", rule="1b", selected=[])
        return result
    if len(ratios) < A_MIN:
        result["status"] = "STAGE_A_REDUCED"
        return result
    interval = t_interval(ratios)
    result["aa_interval"] = interval
    if interval["lower"] > 0 or interval["upper"] < 0:
        result.update(status="INCONCLUSIVE", rule="1c", selected=[])
        return result
    if interval["sd"] > 0.4:
        result["selected"] = manifest["B32"]
    result["simulation"] = simulate(manifest["simulation_seed"], len(result["selected"]), interval["sd"], ratios)
    return result


# ---------------------------------------------------------------------------------------------------------------
# Section 9: the Rp harness (run by RP_PY -s -B -X pycache_prefix=... -c HARNESS, job JSON on stdin)

HARNESS = r'''
import json, os, subprocess, sys
from pathlib import Path

job = json.loads(sys.stdin.read())
clone = Path(job["clone"]).resolve(strict=True)
protected = [str(Path(p).resolve()) for p in job["protected"]]
denied_reads = [str(Path(p).resolve()) for p in job.get("denied_reads", [])]
writable = [str(Path(p).resolve()) for p in job["writable"]]


GIT_CHECKS = (["git", "rev-parse", "HEAD"], ["git", "status", "--porcelain", "--untracked-files=normal"],
              ["git", "ls-files", "-v", "-z"])


def _inside(target):
    return (any(target == w or target.startswith(w + os.sep) for w in writable)
            and not any(target == w or target.startswith(w + os.sep) for w in protected))


# audit event -> argument positions of the changed paths and of any dir_fd (sys audit events table)
MUTATIONS = {
    "os.rename": {"paths": (0, 1), "dir_fd": (2, 3)},  # also os.replace
    "os.link": {"paths": (0, 1), "dir_fd": (2, 3)},
    "os.symlink": {"paths": (1,), "dir_fd": (2,)},  # args[0] is the link's target text, args[1] the new link
    "os.remove": {"paths": (0,), "dir_fd": (1,)},
    "os.rmdir": {"paths": (0,), "dir_fd": (1,)},
    "os.mkdir": {"paths": (0,), "dir_fd": (2,)},
    "os.chmod": {"paths": (0,), "dir_fd": (2,)},
    "os.chown": {"paths": (0,), "dir_fd": (3,)},
    "os.utime": {"paths": (0,), "dir_fd": (3,)},
    "os.mkfifo": {"paths": (0,), "dir_fd": (2,)},
    "os.mknod": {"paths": (0,), "dir_fd": (3,)},
    "os.truncate": {"paths": (0,), "dir_fd": ()},
    "os.setxattr": {"paths": (0,), "dir_fd": ()},
    "os.removexattr": {"paths": (0,), "dir_fd": ()},
    "os.chflags": {"paths": (0,), "dir_fd": ()},
    "os.lchflags": {"paths": (0,), "dir_fd": ()},
    "shutil.rmtree": {"paths": (0,), "dir_fd": (1,)},
}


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
        if not writing and denied_reads:
            target = os.path.realpath(os.fsdecode(args[0]))
            if any(target == w or target.startswith(w + os.sep) for w in denied_reads):
                raise PermissionError("EXP001_HARNESS_LIVE_READ_REFUSED")
        if writing:
            # review R1: the `open` event carries no dir_fd, so a relative path could name any directory
            if not os.path.isabs(os.fsdecode(args[0])):
                raise PermissionError("EXP001_HARNESS_WRITE_REFUSED:relative path")
            target = os.path.realpath(os.fsdecode(args[0]))
            if not _inside(target):
                raise PermissionError("EXP001_HARNESS_WRITE_REFUSED:" + target)
    elif event in MUTATIONS:
        # review R1: every path the call changes (rename/replace and link: source and destination; symlink: the
        # link path), and no dir_fd, which would make a relative path name another directory
        for index in MUTATIONS[event]["dir_fd"]:
            # CPython reports an absent dir_fd as -1 (None for shutil.rmtree); the real r24 Rp run showed it
            if len(args) > index and args[index] not in (None, -1):
                raise PermissionError("EXP001_HARNESS_MUTATION_REFUSED:" + event + ":dir_fd")
        for index in MUTATIONS[event]["paths"]:
            path = args[index] if len(args) > index else None
            if not isinstance(path, (str, bytes, os.PathLike)) or not os.path.isabs(os.fsdecode(path)) \
                    or not _inside(os.path.realpath(os.fsdecode(path))):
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
    arch = Path(job.get("architecture", order["architecture"]))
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
            try:
                errors = list(seen["verify"](doc))
            except (KeyError, TypeError, ValueError, AttributeError) as exc:
                errors = ["SWE3_AUTHOR_VERIFY_RAISED:" + type(exc).__name__]
        out["g"] = "REVISE" if errors else "VALID"
        out["issues"] = [e.partition(":")[0] for e in errors[:8]]
        rows = doc.get("items", []) if isinstance(doc, dict) else []
        rows = rows if isinstance(rows, list) else []
        rendered, raw_rendered = [], []
        mat = swe3_design.operation_sources(bundle, job["op"])
        for row in rows:
            if not isinstance(row, dict):
                continue
            try:
                value = swe3_design.spec_item(job["op"], row, mat.get("code"))
                if isinstance(value, dict):
                    rendered.append(value)
                    raw_rendered.append({"raw": row, "rendered": value})
            except (ValueError, KeyError, TypeError) as exc:
                if isinstance(exc, ValueError) and str(exc).startswith("SWE3_USPEC_AUTHORITY_DIGEST_UNRESOLVED:"):
                    rendered.append(None)
        out["render_rate"] = (len(rendered) / len(rows)) if rows else 0.0
        out["rendered"] = [row for row in rendered if row is not None]
        out["raw_rendered"] = raw_rendered
        _tracked_only()  # B5: scoring (verify, spec_item) may import modules too
    return out


def _load_order(job):
    from forge_factory.lrtx import swe3_module
    from forge_factory.lrtx.swe3_handoff import accepted_architecture, review_profile
    from forge_factory.lrtx.swe3_order import load_order
    from forge_factory.lrtx.swe3_sources import open_sources

    order = load_order(Path(job["order_dir"]))
    arch = Path(job.get("architecture", order["architecture"]))
    upstream = accepted_architecture(arch)
    bundle = open_sources(arch, arch.parent.parent / upstream["source"]["order"] / "workspace")
    assert swe3_module.binding(bundle) == order["module_rules_sha256"], "MODULE_RULES_CHANGED"
    profile = review_profile()
    assert profile["sha256"] == order["criteria_sha256"], "CRITERIA_CHANGED"
    return order, bundle, profile


def source_inventory(job):
    from forge_factory.common import sha256_file
    from forge_factory.lrtx import swe2_acceptance as swe2
    from forge_factory.lrtx.swe2_aligned import input_file
    from forge_factory.lrtx import profile as profiles

    order, bundle, _ = _load_order(job)
    order_dir = Path(job["order_dir"])
    workorders = order_dir.parent.parent.resolve(strict=True)
    architecture, source = bundle["architecture"], bundle["source"]
    files = {}

    def add(logical, physical=None, expected=None):
        logical = Path(logical)
        physical = Path(physical or logical)
        relative = logical.relative_to(workorders).as_posix()
        assert not physical.is_symlink() and physical.is_file() and physical.resolve().is_relative_to(workorders)
        actual = sha256_file(physical)
        assert expected is None or actual == expected, "SCORING_SOURCE_CHANGED"
        row = {"source": str(physical), "sha256": actual}
        assert relative not in files or files[relative] == row, "SCORING_SOURCE_CONFLICT"
        files[relative] = row

    add(order_dir / "order.json")
    for name in (swe2.RECORD, swe2.FINAL, "review-checkpoint.json"):
        add(architecture / name)
    optional = architecture / "handoff-settings.json"
    if optional.is_file():
        add(optional)
    for path in sorted(architecture.glob("inspection-[0-9]*.json")):
        add(path)
    baseline = architecture / "baselines" / bundle["handoff"]["baseline"]
    receipt = json.loads((baseline / "baseline.json").read_bytes())
    add(baseline / "baseline.json")
    for relative, expected in receipt["files"].items():
        add(baseline / relative, expected=expected)
    for relative, expected in bundle["files"].items():
        add(source / relative, input_file(source, relative), expected)
    delivery = source.parent / "delivered"
    add(delivery / "intake.json")
    for row in bundle["delivery"]["files"]:
        add(delivery / "files" / row["path"], expected=row["sha256"])
    selected = profiles.load(order["profile"])
    assert selected["_sha256"] == order["profile_sha256"], "PROFILE_CHANGED"
    _tracked_only()
    return {"order": order["work_order"], "order_dir": str(order_dir.relative_to(workorders)),
            "architecture": str(architecture.relative_to(workorders)), "files": files,
            "profile": order["profile"], "profile_sha256": order["profile_sha256"],
            "guided": order.get("acceptance_evidence_version") == 1,
            "reasoning_policy": selected["gateway"]["reasoning"]}


def rebuild_inspector(job):
    """B6, the I harness (section 3, plan F7): the first-batch Inspector packet for one rendered item, built by
    Rp's own `inspect_operation_items` -> `inspect_specification` -> `inspect` with an empty run directory (no
    receipts, so every guided `receipt_only` probe finds nothing and the targeted reviews never run). The first
    non-receipt `perform` must be `inspect-<spec>-1`; its packet and `verify` are captured, then the harness aborts.
    With `reply_text`, the reply is scored: `_parse_json`, `validate`, the length check, then `verify`."""
    from forge_factory.lrtx import structured, swe3_review, swe3_tasks

    order, bundle, profile = _load_order(job)
    unit = job["unit"]
    if "operation" in job:  # a recorded operation record (fixture Rp)
        operation = json.loads(Path(job["operation"]).read_bytes())
    else:
        # production: `records[op] = operation_record(bundle, unit, row, unit_designs[op])` (lrtx/swe3_phase.py)
        from forge_factory.lrtx.swe3_workproducts import operation_record

        design = json.loads(Path(job["design_receipt"]).read_bytes())
        row = next(row for row in unit["operations"] if row["operation"] == job["op"])
        operation = operation_record(bundle, unit, row, design)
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
        swe3_review.inspect_operation_items(runner, unit, job["op"], operation, {job["spec"]: job["item"]},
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


def gpu_transform(job):
    """Section 2 R7 (information only): at Rp, the order's own profile (`_sha256` must equal `profile_sha256`) and
    Rp's `sanitize_request` of each captured body: gpu_max_tokens, reasoning_effort, gpu_transformed_sha256."""
    from forge_factory import llm_gateway
    from forge_factory.afo.durable import digest
    from forge_factory.lrtx import profile as profiles
    from forge_factory.lrtx.swe3_order import load_order

    order = load_order(Path(job["order_dir"]))
    selected = profiles.load(order["profile"])
    assert selected["_sha256"] == order["profile_sha256"], "PROFILE_CHANGED"
    out = {"profile": order["profile"], "profile_sha256": order["profile_sha256"], "items": {}}
    for key, body in sorted(job["bodies"].items()):
        gpu = llm_gateway.sanitize_request(json.loads(body), policy=selected["gateway"]["reasoning"])
        out["items"][key] = {"gpu_max_tokens": gpu.get("max_tokens"), "reasoning_effort": gpu.get("reasoning_effort"),
                             "gpu_transformed_sha256": digest(gpu)}
    _tracked_only()
    return out


print(json.dumps({"rebuild_author": rebuild_author, "rebuild_inspector": rebuild_inspector,
                  "gpu_transform": gpu_transform, "source_inventory": source_inventory}[job["kind"]](job)))
'''


def run_harness(rp_py: str, clone: Path, revision: str, job: dict, *, pycache: Path, state: Path,
                protected: list[str], writable: list[str], timeout: int = 1800,
                interpreter_root: Path | None = None) -> dict:
    """Run one harness job in a minimal environment (EXP-D20); cwd is an empty directory, never a source tree."""
    if _STAGE_ACTIVE and interpreter_root is None:
        raise StageStop("INTERPRETER_BINDING_MISSING")
    if interpreter_root is not None:
        try:
            bind_replay_interpreters(interpreter_root, rp_py)
        except Refused as exc:
            if _STAGE_ACTIVE:
                raise StageStop(exc.code) from None
            raise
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


def bind_replay_interpreters(root: Path, rp_py: str, *, initial: bool = False) -> dict:
    """Freeze and recheck both approved interpreter identities, including the invoked venv paths."""
    if not Path(rp_py).is_absolute() or not Path(sys.executable).is_absolute():
        raise Refused("INTERPRETER_PATH_INVALID")
    if _STAGE_ACTIVE:
        from .exp001_replay_launcher import DRIVER_PY, RP_PY

        if sys.executable != DRIVER_PY or rp_py != RP_PY:
            raise Refused("INTERPRETER_COMMAND_MISMATCH")
    actual = {"schema": "forge-c/exp001-interpreters/1",
              "driver": {"command": sys.executable, **interpreter_identity(sys.executable)},
              "rp": {"command": rp_py, **interpreter_identity(rp_py)}}
    target = Path(root) / "run/interpreters.json"
    if target.exists() or target.is_symlink():
        if _read_json(target) != actual:
            raise Refused("INTERPRETER_BINDING_CHANGED")
    elif initial:
        immutable_json(target, actual)
    else:
        raise Refused("INTERPRETER_BINDING_MISSING")
    return actual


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
    notes = {capture["task"]: [{"packet": capture["input_hash"], "result": "VALID", "at": capture["at"]}]}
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


# ---------------------------------------------------------------------------------------------------------------
# The stage runner (review D1, D2, D4): exit codes, the section 5.6 pacing and the lifetime start

EXIT_RETIRE = 75  # EX_TEMPFAIL: the launcher proves the instance quiet and starts the next lifetime
EXIT_STOP = 3  # the stage stopped (StageStop); the launcher reports INCOMPLETE
MONITOR_INTERVAL_S = 600  # section 5.6: every 10 minutes
RESUME_QUIET_S = 1800  # section 5.6: resume after 30 minutes below the thresholds


def run_stage(stage: str, root: Path, lifetime: int | None, body) -> int:
    """Run one stage body with `_STAGE_ACTIVE` held throughout (D1). A first confinement violation
    (`RetireLifetime`) exits 75; `StageStop` writes `run/stopped/<stage>.json` and exits 3; completion exits 0.
    Any other exception propagates (non-zero exit, INCOMPLETE): it fails closed."""
    global _STAGE_ACTIVE
    _STAGE_ACTIVE = True
    try:
        body(root, lifetime)
        return 0
    except RetireLifetime as exc:
        immutable_json(root / "run/retired" / f"{stage}-{lifetime or 0}.json",
                       {"stage": stage, "lifetime": lifetime, "code": exc.code, "at": _utc()})
        return EXIT_RETIRE
    except StageStop as exc:
        immutable_json(root / "run/stopped" / f"{stage}.json",
                       {"stage": stage, "lifetime": lifetime, "code": exc.code, "at": _utc()})
        return EXIT_STOP
    finally:
        _STAGE_ACTIVE = False


async def start_lifetime(root: Path, k: int, workers, instance: dict, guard: PreSendGuard) -> dict:
    """D4: once the workers run, the lifetime's contract record (`record_lifetime`), then the start guards."""
    record = await record_lifetime(root, k, workers, instance)
    guard.start()
    return record


def production_monitor(order_dir: Path, start: str, *, window_s: int = 7200, now=None):
    """Read per-role/kind baseline and recent notes for a single verified production order."""
    from datetime import timedelta

    start_at = required_cutoff(start)
    begin = start_at - timedelta(seconds=window_s)
    clock = now or (lambda: datetime.now(timezone.utc))
    cutoff = begin.timestamp() - 3600

    def notes(since):
        out = []
        upper = clock()
        task_root = Path(order_dir) / "tasks"
        try:
            info = task_root.lstat()
        except FileNotFoundError:
            # A newly admitted order may not have created its task store yet.
            return out
        except OSError:
            raise Refused("PRODUCTION_MONITOR_INCOMPLETE", task_root.name) from None
        if not stat.S_ISDIR(info.st_mode):
            raise Refused("PRODUCTION_MONITOR_INCOMPLETE", task_root.name)
        try:
            for folder in task_root.iterdir():
                mode = folder.lstat().st_mode
                if stat.S_ISLNK(mode):
                    raise Refused("PRODUCTION_MONITOR_INCOMPLETE", folder.name)
                if not stat.S_ISDIR(mode):
                    continue
                for path in folder.iterdir():
                    if not re.fullmatch(r".+\.visit-.+\.json", path.name) or path.lstat().st_mtime < cutoff:
                        continue
                    note = json.loads(_read_production(path))
                    at = utc_instant(note.get("at")) if isinstance(note, dict) else None
                    wall_ms = note.get("wall_ms") if isinstance(note, dict) else None
                    if (at is None or note.get("role") not in ("swe3-author", "swe3-inspector")
                            or not isinstance(note.get("task"), str) or not re.fullmatch(r"[A-Za-z0-9._-]{1,180}", note["task"])
                            or (wall_ms is not None and (type(wall_ms) not in (int, float)
                                or not math.isfinite(wall_ms) or wall_ms < 0))):
                        raise Refused("PRODUCTION_MONITOR_INCOMPLETE", path.name)
                    if since <= at <= upper:
                        out.append(note)
        except (OSError, ValueError, OverflowError) as exc:
            raise Refused("PRODUCTION_MONITOR_INCOMPLETE", type(exc).__name__) from None
        return sorted(out, key=lambda note: utc_instant(note["at"]))

    base = baseline([note for note in notes(begin) if utc_instant(note["at"]) < start_at], "")

    def monitor():
        recent: dict = {}
        for note in notes(start_at):
            if type(note.get("wall_ms")) in (int, float):
                recent.setdefault((note.get("role"), task_kind(note.get("task", ""))), []).append(note["wall_ms"])
        return base, recent

    return monitor


@dataclass
class CurrentProductionMonitor:
    """Use available production latency samples without requiring an idle collection period."""
    lane: Path
    state: Path
    now: object = field(default_factory=lambda: (lambda: datetime.now(timezone.utc)))
    window_s: int = 7200  # maximum historical lookback, never a minimum wait
    order: str | None = None
    pause_reason: str | None = None
    sample_at: datetime | None = None
    reader: object = None
    sample: tuple = field(default_factory=lambda: ({}, {}))

    def active_order(self):
        # The native worker's command order is authoritative; never choose a capture's historical order.
        try:
            commands = sorted((self.lane / "worker/commands").glob("*.json"))
            if not commands:
                return None
            command = _read_json(commands[-1])
            order = command.get("work_order")
            if not isinstance(order, str) or not re.fullmatch(r"WO-[A-Z0-9-]+-\d+", order):
                return None
            directory = self.state / "workorders" / order / "detailed-design"
            status = _read_json(directory / "status.json")
            if (status.get("work_order") != order or status.get("state") not in ("RUNNING", "STAGE_COMPLETE")
                    or (directory / "offline_review.json").exists() or (directory / "offline_gap.json").exists()):
                return None
            return order, directory
        except (OSError, Refused, ValueError, AttributeError):
            return None

    def latency_baseline_advisory(self):
        """Only a successfully observed, still active order may have absent latency samples."""
        if self.pause_reason != "PRODUCTION_BASELINE_UNAVAILABLE" or self.sample_at is None:
            return False
        active = self.active_order()
        if active and self.order and active[0] == self.order:
            return True
        self.pause_reason = ("PRODUCTION_ORDER_CHANGED_DURING_OBSERVATION" if active
                             else "PRODUCTION_ORDER_UNAVAILABLE")
        self.order = self.reader = self.sample_at = None
        self.sample = ({}, {})
        return False

    def __call__(self):
        now = self.now()
        active = self.active_order()
        if active is None:
            self.pause_reason = "PRODUCTION_ORDER_UNAVAILABLE"
            self.order = self.reader = self.sample_at = None
            self.sample = ({}, {})
            return self.sample
        order, directory = active
        if order != self.order:
            self.order, self.reader, self.sample_at = order, None, None
            self.sample = ({}, {})
        due = self.sample_at is None or (now - self.sample_at).total_seconds() >= MONITOR_INTERVAL_S
        try:
            # Always validate available visit records before an empty baseline can be advisory.
            # Rebuild an empty baseline on the next sample, using newly completed native visits.
            if self.reader is None or (due and not self.sample[0]):
                self.reader = production_monitor(directory, now.isoformat().replace("+00:00", "Z"),
                                                 window_s=self.window_s, now=self.now)
            if due:
                self.sample = self.reader()
                self.sample_at = now
        except Refused:
            self.reader = self.sample_at = None
            self.sample = ({}, {})
            self.pause_reason = "PRODUCTION_MONITOR_INCOMPLETE"
            return self.sample
        if self.active_order() != active:
            self.order = self.reader = self.sample_at = None
            self.sample = ({}, {})
            self.pause_reason = "PRODUCTION_ORDER_CHANGED_DURING_OBSERVATION"
        else:
            self.pause_reason = None if self.sample[0] else "PRODUCTION_BASELINE_UNAVAILABLE"
        return self.sample


@dataclass
class Pacer:
    """Section 5.6 around `PreSendGuard` (D2): a monitor sample every 10 minutes (cgroup `memory.events` and
    `cpu.stat`, `/proc/pressure/{cpu,memory,io}`), and after any pause, sends resume only once every check has been
    below the thresholds for 30 minutes. `wait()` blocks until a send may go; confinement violations raise."""
    guard: PreSendGuard
    clock: object = time.monotonic
    sleep: object = time.sleep
    paused_since: float | None = None
    clear_since: float | None = None
    last_sample: float | None = None
    sampling_guard: object = field(default_factory=threading.RLock, repr=False)
    sample_error: Exception | None = None
    work_inflight: bool = False
    loading: bool = False

    def __post_init__(self):
        root = getattr(self.guard, "root", None)
        if root is None:
            return  # pure in-memory fixture guard; native PreSendGuard requires a private root
        folder = Path(root) / "monitor"
        if not folder.is_dir():
            return
        advisory = approved_latency_exception(Path(root)) is not None
        last_hard_pause = last_resume = None
        for path in folder.glob("pause-*.json"):
            record = immutable_record(path)
            at = utc_instant(record.get("at"))
            reasons = record.get("reasons")
            if at is None or not isinstance(reasons, list) or not reasons or not all(isinstance(reason, str) for reason in reasons):
                raise Refused("PACING_HISTORY_INVALID", path.name)
            hard = [reason for reason in reasons if not (advisory and (
                reason.startswith("PRODUCTION_SLOWER:") or reason in (
                    "PRODUCTION_SUCCESSOR_REBASELINE", "PRODUCTION_BASELINE_UNAVAILABLE")))]
            if hard and (last_hard_pause is None or at > last_hard_pause):
                last_hard_pause = at
        for path in folder.glob("resume-*.json"):
            at = utc_instant(immutable_record(path).get("at"))
            if at is None:
                raise Refused("PACING_HISTORY_INVALID", path.name)
            if last_resume is None or at > last_resume:
                last_resume = at
        if last_hard_pause is not None and (last_resume is None or last_hard_pause >= last_resume):
            # A process-local monotonic clock cannot prove an earlier lifetime was quiet.
            # Start the existing quiet interval again after unresolved physical/availability holds.
            self.paused_since = self.clock()
            self.clear_since = None

    def sample(self) -> None:
        record = {"memory_events": self.guard.memory_events()}
        monitor = getattr(self.guard, "monitor", None)
        if monitor is not None:
            # check() has already made the single authoritative production observation for this tick.
            base, recent = getattr(monitor, "sample", ({}, {}))
            record["production"] = {"order": getattr(monitor, "order", None),
                                    "pause_reason": getattr(monitor, "pause_reason", None),
                                    "baselined_kinds": len(base),
                                    "recent_notes": sum(map(len, recent.values()))}
        for name in ("cpu", "memory", "io"):
            try:
                record["pressure_" + name] = (self.guard.proc / "pressure" / name).read_text()
            except OSError:
                record["pressure_" + name] = None
        if self.guard.cgroup is not None:
            try:
                record["cpu_stat"] = (Path(self.guard.cgroup) / "cpu.stat").read_text()
            except OSError:
                record["cpu_stat"] = None
        self.guard._record("sample", record)

    def tick(self) -> bool | None:
        with self.sampling_guard:
            now = self.clock()
            if self.sample_error is not None:
                raise self.sample_error
            if self.last_sample is None or now - self.last_sample >= MONITOR_INTERVAL_S:
                try:
                    ready = self.ready()
                    self.sample()
                    self.last_sample = now
                    return ready
                except Exception as exc:
                    self.sample_error = exc
                    raise
            return None

    def ready(self) -> bool:
        with self.sampling_guard:
            if self.sample_error is not None:
                raise self.sample_error
            reasons = self.guard.check(confinement=False) if self.loading else self.guard.check()
            now = self.clock()
            if reasons:
                self.paused_since = self.paused_since if self.paused_since is not None else now
                self.clear_since = None
                return False
            if self.paused_since is not None:
                self.clear_since = self.clear_since if self.clear_since is not None else now
                if now - self.clear_since < RESUME_QUIET_S:
                    return False
                self.guard._record("resume", {"paused_s": round(now - self.paused_since, 1)})
                self.paused_since = self.clear_since = None
            return True

    def wait(self) -> None:
        sampled = self.tick()
        while not (self.ready() if sampled is None else sampled):
            self.sleep(MONITOR_INTERVAL_S)
            sampled = self.tick()

    @contextmanager
    def work(self):
        """One bounded replay activity. No successor baseline begins until it has quiesced."""
        while True:
            self.wait()
            with self.sampling_guard:
                if self.ready():
                    self.work_inflight = True
                    break
        try:
            yield
        finally:
            with self.sampling_guard:
                self.work_inflight = False


async def periodic_samples(pacer: Pacer, done: asyncio.Event) -> None:
    """Keep resource and production evidence current during a long local rebuild or token measurement."""
    while not done.is_set():
        try:
            await asyncio.to_thread(pacer.tick)
        except Exception as exc:
            with pacer.sampling_guard:
                pacer.sample_error = exc
            return
        try:
            await asyncio.wait_for(done.wait(), MONITOR_INTERVAL_S)
        except TimeoutError:
            continue


# ---------------------------------------------------------------------------------------------------------------
# M0 (section 1 rules 6-10, section 2 R1/R3/R4, section 3 R6/H9): one record per population capture

M0_SCHEMA = "forge-c/exp001-replay-m0-item/1"


def h9_targets(captures: list[tuple[str, bytes | None]], t0: str, *, expected_order: str | None = None) -> dict[str, list[tuple[str, str, str, dict, dict, str]]]:
    """H9 target candidates by operation: first-visit `inspect-<spec>-1` Inspector captures without retry or
    recovery context, whose item block parses; sorted (spec, at, file name)."""
    cutoff = required_cutoff(t0)
    by: dict = {}
    for name, raw in captures:
        if raw is None:
            continue
        try:
            doc = json.loads(raw)
        except (ValueError, UnicodeError):
            continue
        if not isinstance(doc, dict):
            continue
        if expected_order is not None and (doc.get("work_order") != expected_order or doc.get("phase") != "SWE.3"):
            continue
        at = utc_instant(doc.get("at"))
        if at is None or at > cutoff:
            continue
        task = str(doc.get("task", ""))
        if doc.get("role") != "swe3-inspector" or not (task.startswith("inspect-USPEC-") and task.endswith("-1")):
            continue
        spec = task.removeprefix("inspect-").removesuffix("-1")
        text = user_content(doc.get("request"))
        if any(marker in text for marker in RETRY_MARKERS) or RECOVERY_MARKER in text:
            continue
        try:
            item = json.loads(item_block(text, spec))
        except (Refused, ValueError):
            continue
        if isinstance(item, dict) and isinstance(item.get("operation"), str):
            by.setdefault(item["operation"], []).append((spec, str(doc.get("at", "")), name, doc, item,
                                                          hashlib.sha256(raw).hexdigest()))
    return {op: sorted(rows, key=lambda row: (row[0], utc_instant(row[1]), row[2])) for op, rows in by.items()}


def h9_shape_matches(item: dict, rendered: list[dict], unit: dict, operation: str) -> bool:
    """Compare the complete captured item to its production rendering and operation_items metadata."""
    if (not isinstance(item, dict) or not isinstance(item.get("statement"), str) or not item["statement"]
            or not isinstance(unit, dict) or not isinstance(unit.get("operations"), list)):
        return False
    operations = [row for row in unit["operations"] if isinstance(row, dict) and row.get("operation") == operation]
    matching = [row for row in rendered if isinstance(row, dict) and row.get("statement") == item.get("statement")]
    if len(operations) != 1 or len(matching) != 1 or not isinstance(unit.get("id"), str):
        return False
    row, op_row = matching[0], operations[0]
    if (set(row) != {"statement", "authority", "oracle", "requirements"} or "scenario" not in op_row
            or not isinstance(row["requirements"], list)):
        return False
    expected = {**row, "unit": unit["id"], "operation": operation, "scenario": op_row["scenario"],
                "relation": "SWR_REFINEMENT" if row["requirements"] else "ARCHITECTURE_REFINEMENT"}
    return item == expected


def m0_item(row: dict, capture: dict, note: dict, *, harness, job: dict, rv=None, targets=(), fit=None,
            answer_tokens=None, work=nullcontext) -> dict:
    """Rules 6-10 for one rule-1-5-eligible capture; the first that fails gives the code. `harness(revision_key,
    job)` runs the Rp harness (`rp` or `rv`); `fit(body, role)` measures a body on the running CPU worker and returns
    its native `measured_input` (rule 9 and the Inspector fit) or raises Refused."""
    out = {"schema": M0_SCHEMA, "capture_sha256": row["capture_sha256"], "file": row["file"], "op": row["op"]}

    def done(code, **extra):
        return {**out, **extra, "code": code}

    try:
        rebuilt = harness("rp", {**job, "kind": "rebuild_author"})
    except Refused as exc:
        return done("BUNDLE_UNREBUILDABLE", reason=exc.detail or exc.code)
    with work():
        if not r1_holds(rebuilt, capture):  # rule 6
            return done("BUNDLE_UNREBUILDABLE", reason="R1")
        out["r1_verified"] = True
        reply = capture.get("reply") or {}
    try:
        scored = harness("rp", {**job, "kind": "rebuild_author", "reply_text": reply.get("text", ""),
                                "finish_reason": reply.get("finish_reason")})
    except Refused as exc:
        return done("BUNDLE_UNREBUILDABLE", reason=exc.detail or exc.code)
    with work():
        if scored.get("input_hash") != rebuilt["input_hash"] or not g_calibrated(scored, note):  # rule 7 (R6)
            return done("BUNDLE_UNREBUILDABLE", reason="R6", g=scored.get("g"), issues=scored.get("issues"))
        out["r6_verified"] = True
        control = json.dumps(capture["request"]).encode()
        try:  # rule 8 (R3)
            span = instruction_span(control, row["op"], rebuilt["instructions"])
        except Refused as exc:
            return done("INSTRUCTION_SPAN_INVALID", reason=exc.detail or exc.code)
        out.update(span_c=list(span), note_sha256=digest(note), rendered=scored.get("rendered", []),
                   answer_only_text_sha256=hashlib.sha256(reply.get("text", "").encode()).hexdigest())
        if rv is None:
            return done("INSTRUCTION_SPAN_INVALID", reason="R4_MISSING")
    # R4 at Rv: the rebuilt variant packet equals the spliced control (wording-only).
    try:
        variant = harness("rv", {**job, "kind": "rebuild_author"})
        with work():
            spliced, span_v = variant_body(control, span, variant["instructions"])
    except Refused as exc:
        return done("INSTRUCTION_SPAN_INVALID", reason="R4:" + (exc.detail or exc.code))
    with work():
        if variant["body"].encode() != spliced:
            return done("INSTRUCTION_SPAN_INVALID", reason="R4")
        import base64

        out.update(span_v=list(span_v), variant_body_sha256=hashlib.sha256(spliced).hexdigest(),
                   variant_body_b64=base64.b64encode(spliced).decode())
        if fit is None:
            return done("M0_NOT_RUN", reason="FIT_NOT_MEASURED")
    try:  # rule 9
        measured = fit(control, "author")
    except Refused as exc:
        return done("CONTEXT_DOES_NOT_FIT", reason=exc.detail or exc.code)
    with work():
        if measured + C_FLOOR > CONTEXT:
            return done("CONTEXT_DOES_NOT_FIT", measured_input=measured)
        out["measured_input"] = measured
        candidates = list(targets)
        if not candidates:  # rule 10
            return done("INSPECTION_TARGET_ABSENT")
        spec, at, name, target, item, target_sha256 = candidates[0]
        if not h9_shape_matches(item, out["rendered"], job.get("unit"), row["op"]):
            return done("INSPECTION_UNREBUILDABLE", reason="H9_SHAPE")
    try:
        rebuilt_i = harness("rp", {**job, "kind": "rebuild_inspector", "spec": spec, "item": item, "guided": job.get("guided", True)})
    except Refused as exc:
        return done("INSPECTION_UNREBUILDABLE", reason=exc.detail or exc.code)
    with work():
        if not r1_holds(rebuilt_i, target):
            return done("INSPECTION_UNREBUILDABLE", reason="H9")
        usage = (target.get("reply") or {}).get("usage") or {}
        out["h9"] = {"spec": spec, "capture_sha256": target_sha256, "file": name, "at": at,
                     "rendered_shape_sha256": digest(item), "completion_tokens": usage.get("completion_tokens")}
        target_body = json.dumps(target["request"]).encode()
    try:
        out["h9"]["measured_input"] = fit(target_body, "inspector")
    except Refused as exc:
        return done("INSPECTION_UNREBUILDABLE", reason="fit:" + (exc.detail or exc.code))
    if answer_tokens is not None:
        count = answer_tokens(reply.get("text", ""))
        if type(count) is not int or count < 0:
            raise Refused("SEAL_TOKENIZATION_INVALID")
        out["answer_only_tokens"] = count
    return done("ELIGIBLE")


SCORER_SCHEMA = "forge-c/exp001-scoring-inputs/1"
SCORER_FILE_LIMIT = 64 * 1024 * 1024
SCORER_TOTAL_LIMIT = 512 * 1024 * 1024


def scorer_path(base: Path, relative: str) -> Path:
    path = Path(relative)
    if path.is_absolute() or not path.parts or ".." in path.parts or str(path) != relative:
        raise Refused("SCORING_INPUT_PATH_INVALID")
    result = base / path
    if not result.resolve().is_relative_to(base.resolve()) or any(
            part.is_symlink() for part in (result, *result.parents) if part == base or base in part.parents):
        raise Refused("SCORING_INPUT_PATH_INVALID")
    return result


def snapshot_scoring_sources(root: Path, order: str, revision: str, state: Path, inventory) -> dict:
    """Freeze the Rp-verified order, accepted architecture and SWE.1 source closure before scoring."""
    base = root / "scoring-inputs" / order
    inventory_path = base / "inventory.json"
    if inventory_path.is_file():
        record = immutable_record(inventory_path, SCORER_FILE_LIMIT)
        if record.get("order") != order or record.get("revision") != revision:
            raise Refused("SCORING_INPUT_BINDING_CHANGED")
    else:
        supplied = inventory()
        if supplied.get("order") != order:
            raise Refused("SCORING_INPUT_BINDING_CHANGED")
        record = {**supplied, "schema": SCORER_SCHEMA, "revision": revision}
        immutable_json(inventory_path, record)
    files = record["files"]
    if (record.get("schema") != SCORER_SCHEMA or str(record.get("order_dir")) != f"{order}/detailed-design"
            or not isinstance(files, dict) or not files or len(files) > 4096
            or any(not isinstance(row, dict) or set(row) != {"source", "sha256"}
                   or not isinstance(row["sha256"], str) or not _HEX64.fullmatch(row["sha256"]) for row in files.values())):
        raise Refused("SCORING_INPUT_INVENTORY_INVALID")
    total = 0
    for relative, row in sorted(files.items()):
        target = scorer_path(base / "workorders", relative)
        source = Path(row["source"])
        if not source.is_absolute() or not source.resolve().is_relative_to((state / "workorders").resolve()):
            raise Refused("SCORING_INPUT_PATH_INVALID")
        if target.is_file():
            raw = _read_production(target, SCORER_FILE_LIMIT, immutable=True)
        else:
            raw = _read_production(source, SCORER_FILE_LIMIT)
        total += len(raw)
        if total > SCORER_TOTAL_LIMIT or hashlib.sha256(raw).hexdigest() != row["sha256"]:
            raise Refused("SCORING_INPUT_BINDING_CHANGED", relative)
        if not target.is_file():
            immutable_bytes(target, raw)
    source_record = {key: record[key] for key in ("schema", "order", "revision", "order_dir", "architecture",
                                                  "profile", "profile_sha256", "guided", "reasoning_policy")}
    source_record["files"] = {key: row["sha256"] for key, row in files.items()}
    immutable_json(base / "source.json", source_record)
    return source_record



def contract_checkpoint_receipt(native: dict, order_record: dict, unit: dict, operation: str, name: str) -> dict:
    """Use the original sealed native cell envelope for this operation."""
    from ..lrtx.swe2_acceptance import identity as native_identity

    uid = unit["id"]
    if not isinstance(native, dict) or not isinstance(native.get("evidence"), dict):
        raise Refused("SCORING_INPUT_DESIGN_CHANGED", uid)
    if operation not in {row["operation"] for row in unit["operations"]}:
        raise Refused("SCORING_INPUT_DESIGN_CHANGED", uid)
    if name == f"unit-{uid}-contracts.json":
        scope, step = uid, "contracts"
        receipt = native.get("evidence", {}).get(operation)
    elif name == f"unit-{uid}-{operation}-operation-contract.json":
        scope, step = f"{uid}-{operation}", "operation-contract"
        receipt = native.get("evidence")
    else:
        raise Refused("SCORING_INPUT_DESIGN_CHANGED", uid)
    if (native.get("order") != order_record["order_sha256"] or native.get("scope") != scope
            or native.get("step") != step or native.get("sha256") != native_identity(
                {key: value for key, value in native.items() if key != "sha256"}) or not isinstance(receipt, dict)):
        raise Refused("SCORING_INPUT_DESIGN_CHANGED", uid)
    return receipt


def historical_contract(root: Path, order: str, order_dir: Path, order_record: dict, unit: dict, operation: str):
    """Prefer the aggregate, then the original per-operation checkpoint if absent."""
    uid = unit["id"]
    for name in (f"unit-{uid}-contracts.json", f"unit-{uid}-{operation}-operation-contract.json"):
        source = order_dir / "stages" / name
        copy = root / "m0/inputs" / order / name
        try:
            copy.lstat()
            copied = True
        except FileNotFoundError:
            copied = False
        except OSError as exc:
            raise Refused("SCORING_INPUT_READ_FAILED", name) from exc
        if not copied:
            try:
                source.lstat()
            except FileNotFoundError:
                continue
            except OSError as exc:
                raise Refused("SCORING_INPUT_READ_FAILED", name) from exc
        raw = _read_production(copy if copied else source, SCORER_FILE_LIMIT, immutable=copied)
        try:
            native = json.loads(raw)
        except (ValueError, UnicodeError) as exc:
            raise Refused("SCORING_INPUT_DESIGN_CHANGED", name) from exc
        receipt = contract_checkpoint_receipt(native, order_record, unit, operation, name)
        sha = immutable_bytes(copy, raw) if not copied else hashlib.sha256(raw).hexdigest()
        return receipt, {"source": str(source), "copy": copy.relative_to(root).as_posix(), "sha256": sha}
    raise Refused("SCORING_INPUT_DESIGN_MISSING", operation)


def replay_profile_semantic_sha(root: Path) -> str:
    import yaml

    profile = yaml.safe_load(_read_production(root / "code/config/factory/profiles/cpu.yaml"))
    managed = profile["managed_compute"]
    if managed["default_root"] != str(root):
        raise Refused("M0_REUSE_PROFILE_CHANGED")
    del managed["default_root"]
    return digest(profile)


M0_REUSE_APPROVED = (Path(__file__).resolve().parents[4] /
                     "evidence/egm-hierarchical-mape-k/exp001-replay/original-m0-inventory-20261222.json")


def m0_reuse_inventory(root: Path, order: str, frozen_seal: str, registration: dict | None,
                       source: dict, stub: dict):
    path = root / "run/m0-reuse.json"
    if not os.path.lexists(path):
        return None
    record = immutable_record(path, SCORER_FILE_LIMIT)
    reviewed_raw = _read_production(M0_REUSE_APPROVED, SCORER_FILE_LIMIT)
    reviewed = json.loads(reviewed_raw)
    fields = {"schema", "prior_root", "prior_code", "prior_outcome_sha256", "prior_profile_sha256", "prior_result_sha256",
              "frozen_seal", "registration_sha256", "runtime_sha256", "interpreters_sha256",
              "profile_semantic_sha256", "count", "orders"}
    if (canonical(reviewed) != reviewed_raw or set(reviewed) != fields
            or reviewed["schema"] != "forge-c/exp001-original-m0-inventory/1"):
        raise Refused("M0_REUSE_BINDING_CHANGED")
    decision = json.loads(_read_production(LATENCY_EXCEPTION_DECISION))
    code = immutable_record(root / "run/code.json")["commit"]
    runtime = sha256_file(root / "run/compute-runtime.json")
    interpreters = digest(immutable_record(root / "run/interpreters.json"))
    prior = immutable_record(root / "prior-m0/stage-outcome.json")
    prior_result = immutable_record(root / "prior-m0/result.json", SCORER_FILE_LIMIT)
    expected = {**reviewed, "schema": "forge-c/exp001-m0-reuse/1", "root": str(root), "r_code": code,
                "approval_sha256": hashlib.sha256(reviewed_raw).hexdigest()}
    if (not registration or record != expected or decision["root"] != str(root)
            or reviewed["prior_code"] != decision["prior_code"]
            or reviewed["frozen_seal"] != frozen_seal or reviewed["registration_sha256"] != digest(registration)
            or reviewed["runtime_sha256"] != runtime or reviewed["interpreters_sha256"] != interpreters
            or reviewed["profile_semantic_sha256"] != replay_profile_semantic_sha(root)
            or prior.get("code_commit") != reviewed["prior_code"] or prior.get("stage") != "m0"
            or prior.get("outcome", {}).get("state") != "INCOMPLETE" or prior.get("runtime_sha256") != runtime
            or prior.get("profile_sha256") != reviewed["prior_profile_sha256"]
            or digest(prior) != reviewed["prior_outcome_sha256"] or digest(prior_result) != reviewed["prior_result_sha256"]):
        raise Refused("M0_REUSE_BINDING_CHANGED")
    expected_paths = {f"{wo}/{sha}.json" for wo, row in reviewed["orders"].items() for sha in row["items"]}
    imported = root / "prior-m0"
    actual_paths = {p.relative_to(imported).as_posix() for p in imported.glob("WO-*/*.json")}
    if len(expected_paths) != reviewed["count"] or expected_paths != actual_paths:
        raise Refused("M0_REUSE_INVENTORY_CHANGED")
    for wo, inventory in reviewed["orders"].items():
        for sha, row in inventory["items"].items():
            item = immutable_record(imported / wo / f"{sha}.json", MAX_CAPTURE)
            if digest(item) != row["item_sha256"]:
                raise Refused("M0_REUSE_ITEM_CHANGED", sha)
    approved = reviewed["orders"].get(order)
    if approved is None:
        return None
    if approved["source_sha256"] != digest(source) or approved["stub_sha256"] != digest(stub):
        raise Refused("M0_REUSE_BINDING_CHANGED", order)
    return {"binding": digest(record), "approval_sha256": expected["approval_sha256"], "items": approved["items"]}


def reused_m0_item(root: Path, order: str, row: dict, capture: dict, note: dict, design_file: Path,
                   checkpoint: dict, reuse: dict | None):
    if reuse is None or row["capture_sha256"] not in reuse["items"]:
        return None
    sha = row["capture_sha256"]
    expected = reuse["items"][sha]
    path = root / "prior-m0" / order / f"{sha}.json"
    item = immutable_record(path, MAX_CAPTURE)
    if (digest(item) != expected["item_sha256"] or
            sha256_file(design_file) != expected["design_sha256"] or checkpoint["sha256"] != expected["checkpoint_sha256"]
            or item.get("schema") != M0_SCHEMA or any(item.get(k) != row[k] for k in ("capture_sha256", "file", "op"))
            or item.get("r1_verified") is not True or item.get("r6_verified") is not True
            or item.get("note_sha256") != digest(note)
            or item.get("answer_only_text_sha256") != hashlib.sha256((capture.get("reply") or {}).get("text", "").encode()).hexdigest()
            or item.get("code") not in ("ELIGIBLE", "INSPECTION_UNREBUILDABLE", "INSPECTION_TARGET_ABSENT")):
        raise Refused("M0_REUSE_ITEM_CHANGED", sha)
    import base64
    try:
        variant = base64.b64decode(item["variant_body_b64"], validate=True)
        if (hashlib.sha256(variant).hexdigest() != item["variant_body_sha256"]
                or type(item["measured_input"]) is not int or item["measured_input"] < 0
                or not isinstance(item["span_c"], list) or not isinstance(item["span_v"], list)):
            raise Refused("M0_REUSE_ITEM_CHANGED", sha)
        if item["code"] == "ELIGIBLE" and (type(item["answer_only_tokens"]) is not int
                or item["answer_only_tokens"] < 0 or type(item["h9"]["measured_input"]) is not int
                or not _HEX64.fullmatch(item["h9"]["capture_sha256"])):
            raise Refused("M0_REUSE_ITEM_CHANGED", sha)
    except (ValueError, TypeError, KeyError) as exc:
        raise Refused("M0_REUSE_ITEM_CHANGED", sha) from exc
    immutable_json(root / "m0-reuse-records" / order / f"{sha}.json",
                   {"binding": reuse["binding"], "capture_sha256": sha, "item_sha256": digest(item),
                    "design_sha256": expected["design_sha256"], "checkpoint_sha256": checkpoint["sha256"]})
    return item


def require_m0_reuse_declaration(root: Path, order: str, record: dict) -> bool:
    path = root / "run/m0-reuse.json"
    declared = "reuse_evidence" in record or any((root / "m0-reuse-records" / order).glob("*.json"))
    present = os.path.lexists(path)
    if declared and not present:
        raise Refused("M0_REUSE_INVENTORY_CHANGED", order)
    return present


def verify_m0_reuse_exit(root: Path, order: str, reuse: dict, scoring_sha: str) -> dict:
    binding = read_scoring_inputs(root, order, scoring_sha)["binding"]
    folder = root / "m0-reuse-records" / order
    paths = {path.stem: path for path in folder.glob("*.json")}
    if set(paths) != set(reuse["items"]):
        raise Refused("M0_REUSE_INVENTORY_CHANGED", order)
    proofs = {}
    for sha, expected in reuse["items"].items():
        proof = immutable_record(paths[sha])
        item = immutable_record(root / "m0" / order / f"{sha}.json", MAX_CAPTURE)
        operation = item["op"]
        design = binding["designs"].get(operation)
        checkpoint = binding["checkpoints"].get(operation, {})
        if (proof != {"binding": reuse["binding"], "capture_sha256": sha, **expected}
                or digest(item) != expected["item_sha256"] or design is None
                or binding["files"].get(design) != expected["design_sha256"]
                or checkpoint.get("sha256") != expected["checkpoint_sha256"]):
            raise Refused("M0_REUSE_ITEM_CHANGED", sha)
        proofs[sha] = digest(proof)
    return {"approval_sha256": reuse["approval_sha256"], "binding": reuse["binding"], "proofs": proofs}


def bind_scoring_inputs(root: Path, order: str, source: dict, stub: dict, designs: dict, checkpoints: dict | None = None) -> str:
    base = root / "scoring-inputs" / order
    if not designs:
        raise Refused("SCORING_INPUT_DESIGN_MISSING")
    files = {}
    for path, sha in stub["stub"].items():
        relative = Path(path).relative_to(root).as_posix()
        files[relative] = sha
    for operation, path in designs.items():
        relative = Path(path).relative_to(root).as_posix()
        files[relative] = hashlib.sha256(_read_production(scorer_path(root, relative), SCORER_FILE_LIMIT,
                                                         immutable=True)).hexdigest()
    checkpoints = checkpoints or {}
    for checkpoint in checkpoints.values():
        files[checkpoint["copy"]] = checkpoint["sha256"]
    binding = {"schema": SCORER_SCHEMA, "order": order, "source_sha256": digest(source), "checkpoints": checkpoints,
               "stub_sha256": digest(stub), "inventory_sha256": digest(immutable_record(base / "inventory.json", SCORER_FILE_LIMIT)),
               "files": files,
               "designs": {operation: Path(path).relative_to(root).as_posix() for operation, path in designs.items()}}
    sha = immutable_json(base / "binding.json", binding)
    read_scoring_inputs(root, order, sha)
    return sha


def read_scoring_inputs(root: Path, order: str, expected: str) -> dict:
    base = root / "scoring-inputs" / order
    binding = immutable_record(base / "binding.json", SCORER_FILE_LIMIT)
    source = immutable_record(base / "source.json", SCORER_FILE_LIMIT)
    inventory = immutable_record(base / "inventory.json", SCORER_FILE_LIMIT)
    stub = immutable_record(root / "rp-ws" / f"{order}.stub.json", MAX_RECORD)
    if (binding.get("schema") != SCORER_SCHEMA or binding.get("order") != order or digest(binding) != expected
            or source.get("schema") != SCORER_SCHEMA or source.get("order") != order
            or source.get("order_dir") != f"{order}/detailed-design" or digest(source) != binding.get("source_sha256")
            or stub.get("order") != order or digest(stub) != binding.get("stub_sha256")
            or digest(inventory) != binding.get("inventory_sha256")
            or {key: value for key, value in inventory.items() if key != "files"} != {key: value for key, value in source.items() if key != "files"}
            or {key: row["sha256"] for key, row in inventory["files"].items()} != source["files"]):
        raise Refused("SCORING_INPUT_BINDING_CHANGED")
    mirror = base / "workorders"
    observed = {path.relative_to(mirror).as_posix() for path in mirror.rglob("*") if not path.is_dir() or path.is_symlink()}
    if observed != set(source["files"]):
        raise Refused("SCORING_INPUT_BINDING_CHANGED", "mirror inventory")
    # Native loaders can discover optional files; the absence of a file is part of the frozen input.
    for folder in (root / "rp-ws" / order, root / "rp-state/lrtx/capabilities", root / "m0/inputs" / order):
        expected_files = {name for name in binding["files"] if (root / name).is_relative_to(folder)}
        observed_files = {path.relative_to(root).as_posix() for path in folder.rglob("*") if not path.is_dir() or path.is_symlink()}
        if folder.is_symlink() or observed_files != expected_files:
            raise Refused("SCORING_INPUT_BINDING_CHANGED", "auxiliary inventory")
    total = 0
    for folder, files in ((mirror, source["files"]), (root, binding["files"])):
        for relative, sha in files.items():
            path = scorer_path(folder, relative)
            raw = _read_production(path, SCORER_FILE_LIMIT, immutable=True)
            total += len(raw)
            if total > SCORER_TOTAL_LIMIT or hashlib.sha256(raw).hexdigest() != sha:
                raise Refused("SCORING_INPUT_BINDING_CHANGED", relative)
    for path, sha in stub["stub"].items():
        if binding["files"].get(Path(path).relative_to(root).as_posix()) != sha:
            raise Refused("SCORING_INPUT_BINDING_CHANGED", "stub")
    if not binding["designs"] or not set(binding["designs"].values()) <= binding["files"].keys():
        raise Refused("SCORING_INPUT_BINDING_CHANGED", "design inventory")
    checkpoints = binding["checkpoints"]
    if _STAGE_ACTIVE and set(checkpoints) != set(binding["designs"]):
        raise Refused("SCORING_INPUT_BINDING_CHANGED", "checkpoint inventory")
    order_dir = scorer_path(base / "workorders", source["order_dir"])
    order_record = _read_json(order_dir / "order.json", SCORER_FILE_LIMIT) if checkpoints else None
    units = {row["operation"]: unit for unit in order_record["units"] for row in unit["operations"]} if order_record else {}
    for operation, record in checkpoints.items():
        copy = record["copy"]
        if (binding["files"].get(copy) != record["sha256"] or not Path(record["source"]).is_absolute()
                or not record["source"].endswith(f"/{order}/detailed-design/stages/{Path(copy).name}")):
            raise Refused("SCORING_INPUT_BINDING_CHANGED", "checkpoint provenance")
        native = json.loads(_read_production(scorer_path(root, copy), SCORER_FILE_LIMIT, immutable=True))
        projected = json.loads(_read_production(scorer_path(root, binding["designs"][operation]), SCORER_FILE_LIMIT, immutable=True))
        if operation not in units or contract_checkpoint_receipt(native, order_record, units[operation], operation, Path(copy).name) != projected:
            raise Refused("SCORING_INPUT_BINDING_CHANGED", "checkpoint projection")
    return {"source": source, "binding": binding, "order_dir": scorer_path(base / "workorders", source["order_dir"]),
            "architecture": scorer_path(base / "workorders", source["architecture"])}


def run_m0(root: Path, order: str, *, lane: Path, state: Path, rp_py: str, variant_repo: Path | None = None,
           variant_revision: str | None = None, fit=None, t0: str, limit: int | None = None,
           harness=None, variant_record: dict | None = None, require_preseal: bool = False,
           work=None, frozen_seal: str | None = None, registration: dict | None = None, answer_tokens=None) -> dict:
    """M0 for one order (section 1 rules 1-10, EXP-D28): resolve Rp, clone it (and Rv) into ROOT/rp, build the
    workspace stub, read the population (rules 1-5), run the pre-seal R1 check on the earliest eligible capture, then
    rules 6-10 per capture. Writes `ROOT/m0/<order>/<capture_sha256>.json` per eligible-by-content capture and
    `ROOT/m0/<order>.json` (codes for every population capture). Production is read through the bounded reader only;
    the harness may write only below ROOT. `fit` is required for rules 9/10's measurements on a real stage."""
    if _STAGE_ACTIVE and (work is None or harness is not None):
        raise Refused("REPLAY_INJECTION_REFUSED", "m0_work")
    work = work or nullcontext
    with work():
        root = Path(root)
        cutoff = required_cutoff(t0)
        try:
            chain = resolve_revision(order, lane=lane, state=state)
        except Refused as exc:
            chain = {"code": exc.code, "detail": exc.detail}
        if not chain.get("code"):
            if variant_record is None or variant_repo is None or variant_revision is None:
                raise Refused("R4_VARIANT_MISSING", order)
            verify_variant_binding(variant_record, order, variant_repo, chain["revision"], variant_revision,
                                   cutoff=cutoff if _STAGE_ACTIVE else None, registration=registration)
        order_dir = Path(state) / "workorders" / order / "detailed-design"
        if _STAGE_ACTIVE:
            manifest = read_frozen_manifest(root, verify_objects=False)
            if ((manifest.get("mode") == "RETROSPECTIVE") != (registration is not None)
                    or registration is not None and
                    any(manifest.get(key) != value for key, value in retrospective_provenance(registration).items())):
                raise Refused("POPULATION_FREEZE_BINDING_CHANGED")
            captures, notes = frozen_order_inputs(root, order, t0, frozen_seal)
        else:
            captures = read_captures(Path(state) / "model-exchanges/structured" / order / "SWE.3")
            notes: dict = {}
            for path in sorted((order_dir / "tasks").glob("propose-uspec-*/*.visit-*.json")):
                notes.setdefault(path.parent.name, []).extend(bounded_notes([_read_json(path)], cutoff))
        rows = population(captures, notes, t0, expected_order=order if registration is not None else None)
        record = {"order": order, "t0": t0, "chain": {k: chain.get(k) for k in ("revision", "case", "source", "kind", "code", "detail")},
                  "rv": variant_revision, "codes": {}, "items": []}
        if _STAGE_ACTIVE:
            record["population_freeze_seal"] = frozen_seal
            if registration is not None:
                record.update(retrospective_provenance(registration))
        if chain.get("code"):  # EXP-D28: any break in the chain gives BUNDLE_UNREBUILDABLE; never guess
            if require_preseal:
                earliest = next((row for row in rows if row["code"] == "ELIGIBLE"), None)
                record["preseal"] = {"code": "R1_PRESEAL_FAILED",
                                     "capture_sha256": earliest["capture_sha256"] if earliest else None}
            for row in rows:
                row["code"] = row["code"] if row["code"] != "ELIGIBLE" else "BUNDLE_UNREBUILDABLE"
            for row in rows:
                record["codes"][row["code"]] = record["codes"].get(row["code"], 0) + 1
            record["population"] = [{key: row[key] for key in ("capture_sha256", "file", "code")} for row in rows]
            immutable_json(root / "m0" / f"{order}.json", record)
            return record
        clones = {}
        git = {"PATH": "/usr/bin:/bin", "HOME": "/nonexistent", "GIT_CONFIG_NOSYSTEM": "1", "LC_ALL": "C"}
        for key, source, revision in (("rp", Path(chain["repo"]), chain["revision"]),
                                      ("rv", variant_repo, variant_revision)):
            if source is None:
                continue
            target = root / "rp" / revision[:12]
            if not target.exists():
                subprocess.run(["git", "clone", "-q", "--no-local", "--no-checkout", str(source), str(target)], env=git,
                               check=True, timeout=600)
                subprocess.run(["git", "checkout", "-q", "--detach", revision], cwd=target, env=git, check=True, timeout=600)
            clones[key] = (target, revision)
        stub = workspace_stub(root, order, Path(state) / "workorders" / order / "workspace", Path(state) / "lrtx/capabilities")
        source = None
        original_order_dir = order_dir
        if _STAGE_ACTIVE:
            def inventory():
                clone, revision = clones["rp"]
                return run_harness(rp_py, clone, revision, {"kind": "source_inventory", "order_dir": str(original_order_dir)},
                                   pycache=root / "pycache" / ("inventory-" + order), state=root / "rp-state",
                                   protected=[str(lane), str(state)], writable=[str(root)], interpreter_root=root)
            source = snapshot_scoring_sources(root, order, chain["revision"], Path(state), inventory)
            mirror = root / "scoring-inputs" / order / "workorders"
            order_dir = scorer_path(mirror, source["order_dir"])
            architecture = scorer_path(mirror, source["architecture"])
        order_record = _read_json(order_dir / "order.json")
        reuse = m0_reuse_inventory(root, order, frozen_seal, registration, source, stub) if _STAGE_ACTIVE else None
        designs, checkpoints = {}, {}
        by_capture = dict(captures)
        targets = h9_targets(captures, t0, expected_order=order if registration is not None else None)
        count = [0]

    def run(key, job):
        count[0] += 1
        job = {**job, "run": f"{job['run']}/h{count[0]}"}  # one fresh run folder per harness call
        clone, revision = clones[key]
        with work():
            return (harness or run_harness)(rp_py, clone, revision, job, pycache=root / f"pycache/m0-{order_label(order)}-{count[0]}",
                                            state=root / "rp-state", protected=[str(lane), str(state), str(root / "scoring-inputs"), str(root / "m0/inputs"),
                                                       *(stub or {}).get("stub", {}).keys()],
                                            writable=[str(root)], interpreter_root=root if _STAGE_ACTIVE else None)

    first = True
    for row in rows:
        if row["code"] != "ELIGIBLE":
            continue
        if record.get("preseal"):
            row["code"] = "M0_NOT_RUN"
            continue
        if limit is not None and len(record["items"]) >= limit:
            row["code"] = "M0_NOT_RUN"  # a bounded run (qualification only); never sealed
            continue
        with work():
            capture = json.loads(by_capture[row["file"]])
            note, = linked_notes(capture, notes[capture["task"]])
            unit = next(u for u in order_record["units"] if any(r["operation"] == row["op"] for r in u["operations"]))
            item = None
            if _STAGE_ACTIVE:
                try:
                    contract, checkpoint = historical_contract(root, order, original_order_dir, order_record, unit, row["op"])
                except Refused as exc:
                    if exc.code != "SCORING_INPUT_DESIGN_MISSING":
                        raise
                    item = {"schema": M0_SCHEMA, "capture_sha256": row["capture_sha256"], "file": row["file"],
                            "op": row["op"], "code": "BUNDLE_UNREBUILDABLE", "reason": exc.code}
                else:
                    checkpoints[row["op"]] = checkpoint
            else:
                checkpoint_path = original_order_dir / "stages" / f"unit-{unit['id']}-contracts.json"
                contract = _read_json(checkpoint_path, SCORER_FILE_LIMIT)["evidence"][row["op"]]
            if item is None:
                design_file = root / "m0/inputs" / order / f"design-{row['op']}.json"
                immutable_json(design_file, contract)
                designs[row["op"]] = design_file
                job = {"order_dir": str(order_dir), "design_receipt": str(design_file), "unit": unit, "op": row["op"],
                       "workspace": str(root / "rp-ws" / order), "run": str(root / "rp-runs/m0" / row["capture_sha256"][:16]),
                       "guided": order_record.get("acceptance_evidence_version") == 1}
                if source is not None:
                    job.update(architecture=str(architecture), denied_reads=[str(lane), str(state)])
                if reuse is not None:
                    item = reused_m0_item(root, order, row, capture, note, design_file, checkpoints[row["op"]], reuse)
        if item is None:
            item = m0_item(row, capture, note, harness=run, job=job, rv="rv" if "rv" in clones else None,
                           targets=targets.get(row["op"], ()), fit=fit, answer_tokens=answer_tokens, work=work)
        with work():
            if first and require_preseal:
                # EXP-D19 applies to the designated r24 control; another order's failed item is local.
                if not item.get("r1_verified") or not item.get("r6_verified"):
                    record["preseal"] = {"code": "R1_PRESEAL_FAILED", "capture_sha256": row["capture_sha256"]}
                else:
                    record["preseal_proof"] = {"capture_sha256": row["capture_sha256"],
                                                "r1_verified": True, "r6_verified": True}
            first = False
            row["code"] = item["code"]
            immutable_json(root / "m0" / order / f"{row['capture_sha256']}.json", item)
            record["items"].append({"capture_sha256": row["capture_sha256"], "code": item["code"]})
    with work():
        if require_preseal and first:
            record["preseal"] = {"code": "R1_PRESEAL_FAILED", "capture_sha256": None}
        for row in rows:
            record["codes"][row["code"]] = record["codes"].get(row["code"], 0) + 1
        record["population"] = [{key: row[key] for key in ("capture_sha256", "file", "code")} for row in rows]
        if source is not None and designs:
            record["scoring_inputs_sha256"] = bind_scoring_inputs(root, order, source, stub, designs, checkpoints)
        if reuse is not None:
            record["reuse_evidence"] = verify_m0_reuse_exit(root, order, reuse, record["scoring_inputs_sha256"])
        immutable_json(root / "m0" / f"{order}.json", record)
        return record


SIMULATION_TAG = b"forge-c/exp001-replay-simulation/1\x00"


class NotFeasible(Refused):
    """EXP-D17/EXP-D18/EXP-D19: the seal is refused; `summary` is the NOT_FEASIBLE_ON_REPLAY result content."""

    def __init__(self, code: str, summary: dict):
        super().__init__(code, summary.get("detail", ""))
        self.summary = summary


def order_label(order: str) -> str:
    """The stratum's order key: `WO-...-24` -> `r24`."""
    return "r" + order.rsplit("-", 1)[-1]


async def tokenize_answer(client, text: str) -> int:
    response = await client.post("/tokenize", json={"content": text})
    response.raise_for_status()
    tokens = response.json().get("tokens")
    if not isinstance(tokens, list) or not all(type(token) is int for token in tokens):
        raise Refused("SEAL_TOKENIZATION_INVALID")
    return len(tokens)


class SealMeasures:
    """Paced native R5 measurements on the CPU workers."""
    native = True

    def __init__(self, workers, clients, loop, work):
        self.workers, self.clients, self.loop, self.work = workers, clients, loop, work

    async def transform(self, body: bytes, cap: int, *, max_tokens: int | None = None):
        with self.work():
            pending = asyncio.run_coroutine_threadsafe(
                transform(self.workers, self.clients, body, cap, max_tokens=max_tokens), self.loop)
            return await asyncio.wrap_future(pending)

    async def answer_tokens(self, text: str) -> int:
        with self.work():
            pending = asyncio.run_coroutine_threadsafe(
                tokenize_answer(self.clients[self.workers.models["author"]], text), self.loop)
            return await asyncio.wrap_future(pending)


class FakeSealMeasures:
    """Model-free stand-in (dry seals and tests only): the fake worker and `fake_measure`; never under a stage."""
    native = False

    def __init__(self):
        from ..lrtx.compute_profile import REFERENCE_MODELS

        self.workers, self.measure = FakeWorkers(dict(REFERENCE_MODELS)), fake_measure()

    async def transform(self, body: bytes, cap: int, *, max_tokens: int | None = None):
        return await transform(self.workers, None, body, cap, measure=self.measure, max_tokens=max_tokens)

    async def answer_tokens(self, text: str) -> int:
        return len(text.encode()) // 4 + 1


async def _arms(measures, control: bytes, variant: bytes, cap: int) -> dict:
    """R5 for one item: both arms transformed with the same cap; if the measured inputs give different
    `max_tokens`, both use the smaller; the transformed bodies must differ only in `messages[1].content`."""
    (bc, mc, sc), (bv, mv, sv) = await measures.transform(control, cap), await measures.transform(variant, cap)
    if bc["max_tokens"] != bv["max_tokens"]:
        limit = min(bc["max_tokens"], bv["max_tokens"])
        (bc, mc, sc), (bv, mv, sv) = (await measures.transform(control, cap, max_tokens=limit),
                                      await measures.transform(variant, cap, max_tokens=limit))
    if not arms_differ_only_in_span(bc, bv):
        raise Refused("R5_ARMS_DIFFER")
    return {"control": (mc["input_tokens"], bc["max_tokens"], sc), "variant": (mv["input_tokens"], bv["max_tokens"], sv)}


def operation_hold(root: Path, frozen: dict, order: str, spec: str) -> bool:
    """USPEC individual reviews are technical hold groups under the native disposition rule."""
    if not re.fullmatch(r"USPEC-[A-Z]+-[0-9]+-[0-9]{5,}", spec):
        raise Refused("SEAL_H9_SPEC_INVALID", spec)
    prefix = spec[:-3]
    task = re.compile(r"inspect-" + re.escape(prefix) + r"[0-9]{3}-[0-9]+")
    for row in frozen["entries"][order]["inspection_receipts"]:
        if not task.fullmatch(row["task"]):
            continue
        receipt = json.loads(frozen_object(root, row["sha256"]))
        if any(isinstance(value, dict) and value.get("status") == "FINDING"
               for value in receipt["answer"].values()):
            return True
    return False


def reconcile_m0_population(root: Path, frozen: dict, registration: dict | None):
    """Reconcile the entire frozen census with the immutable order and individual M0 records."""
    records, input_rows, m0_items = {}, {}, {}
    for order in frozen["orders"]:
        raw = _read_production(root / "m0" / f"{order}.json", MAX_RECORD, immutable=True)
        record = json.loads(raw)
        if (canonical(record) != raw or record.get("order") != order
                or record.get("t0") != frozen_order_cutoff(frozen, order)
                or record.get("population_freeze_seal") != frozen["seal"]
                or registration is not None and any(record.get(key) != value
                for key, value in retrospective_provenance(registration).items())):
            raise Refused("SEAL_M0_BINDING_CHANGED", order)
        cutoff = frozen_order_cutoff(frozen, order)
        captures, notes = frozen_order_inputs(root, order, cutoff, frozen["seal"])
        expected_order = order if registration is not None else None
        original = population(captures, notes, cutoff, expected_order=expected_order)
        actual = record["population"]
        if (len(original) != len(actual) or any(
                any(before[key] != after[key] for key in ("capture_sha256", "file"))
                or before["code"] != "ELIGIBLE" and before["code"] != after["code"]
                for before, after in zip(original, actual))):
            raise Refused("SEAL_M0_POPULATION_CHANGED", order)
        counts = {}
        for row in actual:
            counts[row["code"]] = counts.get(row["code"], 0) + 1
        if counts != record["codes"]:
            raise Refused("SEAL_M0_POPULATION_CHANGED", order)
        expected_items = []
        for before, after in zip(original, actual):
            if before["code"] != "ELIGIBLE":
                continue
            code = after["code"]
            if record["chain"].get("code"):
                item_path = root / "m0" / order / f"{after['capture_sha256']}.json"
                if code != "BUNDLE_UNREBUILDABLE" or item_path.exists() or item_path.is_symlink():
                    raise Refused("SEAL_M0_POPULATION_CHANGED", order)
                continue
            if code == "M0_NOT_RUN":
                continue
            if code not in ("ELIGIBLE", "BUNDLE_UNREBUILDABLE", "INSTRUCTION_SPAN_INVALID", "CONTEXT_DOES_NOT_FIT",
                            "INSPECTION_UNREBUILDABLE", "INSPECTION_TARGET_ABSENT"):
                raise Refused("SEAL_M0_POPULATION_CHANGED", order)
            sha = after["capture_sha256"]
            item_raw = _read_production(root / "m0" / order / f"{sha}.json", MAX_CAPTURE, immutable=True)
            item = json.loads(item_raw)
            if (canonical(item) != item_raw or item.get("schema") != M0_SCHEMA
                    or item.get("capture_sha256") != sha or item.get("file") != after["file"]
                    or item.get("op") != before["op"] or item.get("code") != code):
                raise Refused("SEAL_M0_ITEM_CHANGED", sha)
            expected_items.append({"capture_sha256": sha, "code": code})
            m0_items[(order, sha)] = item
        item_paths = {path.name for path in (root / "m0" / order).glob("*.json")}
        if record["items"] != expected_items or item_paths != {f"{item['capture_sha256']}.json" for item in expected_items}:
            raise Refused("SEAL_M0_POPULATION_CHANGED", order)
        if registration is not None and not record["chain"].get("code") and (
                registration["revisions"][order] != {"rp": record["chain"].get("revision"), "rv": record.get("rv")}):
            raise Refused("SEAL_M0_BINDING_CHANGED", order)
        if require_m0_reuse_declaration(root, order, record):
            approved = json.loads(_read_production(M0_REUSE_APPROVED, SCORER_FILE_LIMIT))
            if order in approved["orders"]:
                scoring_root = root / "scoring-inputs" / order
                source = immutable_record(scoring_root / "source.json", SCORER_FILE_LIMIT)
                stub = immutable_record(root / "rp-ws" / f"{order}.stub.json", MAX_RECORD)
                reuse = m0_reuse_inventory(root, order, frozen["seal"], registration, source, stub)
                if reuse is None or record.get("reuse_evidence") != verify_m0_reuse_exit(root, order, reuse, record["scoring_inputs_sha256"]):
                    raise Refused("M0_REUSE_INVENTORY_CHANGED", order)
            elif "reuse_evidence" in record:
                raise Refused("M0_REUSE_INVENTORY_CHANGED", order)
        records[order] = record
        input_rows[order] = (original, notes, h9_targets(captures, cutoff, expected_order=expected_order))
    return records, input_rows, m0_items


def require_preseal_proof(frozen: dict, records: dict, input_rows: dict, items: dict) -> None:
    order = frozen["preseal_order"]
    designated = records[order]
    proof = designated.get("preseal_proof", {})
    first = next((row for row in input_rows[order][0] if row["code"] == "ELIGIBLE"), None)
    if (designated.get("preseal") or proof.get("r1_verified") is not True or proof.get("r6_verified") is not True
            or first is None or proof.get("capture_sha256") != first["capture_sha256"]
            or not isinstance(proof.get("capture_sha256"), str) or not _HEX64.fullmatch(proof["capture_sha256"])):
        raise Refused("SEAL_PRESEAL_PROOF_MISSING")
    item = items.get((order, proof["capture_sha256"]), {})
    if (item.get("capture_sha256") != proof["capture_sha256"] or item.get("r1_verified") is not True
            or item.get("r6_verified") is not True):
        raise Refused("SEAL_PRESEAL_PROOF_MISSING")


async def build_seal(root: Path, orders: list[str], *, variant_record: dict, measures,
                     gpu, registration: dict | None = None, work=None) -> dict:
    """Section 1 Seal from the M0 records under `ROOT/m0` (rules 1-8 and 10 done by `run_m0`):
    1. rule 9 fit (the control after R5 with the provisional cap `C_A_MIN`: `measured_input + C_floor <= 32768`, else
       `CONTEXT_DOES_NOT_FIT`), the H9 Inspector fit, the answer-only length and the hold, per eligible capture;
    2. tercile cut points over the eligible `measured_input`, strata `r<order>|T<n>|HOLD/CLEAR`;
    3. freeze -> digest -> nonce -> rank keys -> `allocate` (B24, A6, B32 extras);
    4. `C_A` (EXP-D16) and the deadline check (EXP-D18);
    5. R5 for both arms of every A6 and B32 item with `C_A`, and the R7 GPU record per order (`gpu(order, bodies)`);
    6. the manifest, checked with `validate_seal`. Nothing is written: `seal()` publishes it.
    Raises NotFeasible (`R1_PRESEAL_FAILED`, `NOT_FEASIBLE_ON_REPLAY`, `DEADLINE_INSUFFICIENT`) with the counts."""
    import base64

    if _STAGE_ACTIVE and (not isinstance(measures, SealMeasures) or work is None):
        raise Refused("REPLAY_INJECTION_REFUSED", "seal_measures")
    work = work or nullcontext
    root = Path(root)
    with work():
        frozen = read_frozen_manifest(root)
        if (frozen["orders"] != orders or
                (registration is not None) != (frozen.get("mode") == "RETROSPECTIVE")
                or registration is not None and
                any(frozen.get(key) != value for key, value in retrospective_provenance(registration).items())):
            raise Refused("POPULATION_FREEZE_BINDING_CHANGED")
        if registration is not None and (variant_record != registered_variant_record(registration)
                                         or frozen["variant_record_sha256"] != registration["variant_record_sha256"]):
            raise Refused("RETROSPECTIVE_REGISTRATION_INVALID", "variant")
        provenance = ({"schema": RETROSPECTIVE_RESULT_SCHEMA, **retrospective_provenance(registration),
                       "population_freeze_seal": frozen["seal"]} if registration is not None else
                      {"schema": RESULT_SCHEMA, "t0": frozen["t0"]})
        rows, eligible, chains = [], [], {}
        records, input_rows, m0_items = reconcile_m0_population(root, frozen, registration)
        # The designated pre-seal result must be evaluated before incomplete-item handling.
        designated = records[frozen["preseal_order"]]
        if designated.get("preseal"):
            counts, assessments = {}, []
            for order in orders:
                for code, count in records[order]["codes"].items():
                    counts[code] = counts.get(code, 0) + count
                for row in records[order]["population"]:
                    if row["code"] == "ELIGIBLE":
                        item = m0_items[(order, row["capture_sha256"])]
                        assessments.append((order, item["measured_input"], operation_hold(root, frozen, order, item["h9"]["spec"])))
            strata = {}
            if assessments:
                cuts = terciles([measured for _, measured, _ in assessments])
                for order, measured, hold in assessments:
                    label = stratum(order_label(order), tercile(measured, cuts), hold)
                    strata[label] = strata.get(label, 0) + 1
            raise NotFeasible("R1_PRESEAL_FAILED", {**provenance, "decision": "NOT_FEASIBLE_ON_REPLAY",
                                                     "code": "R1_PRESEAL_FAILED", "orders": orders,
                                                     "preseal": designated["preseal"], "codes": counts,
                                                     "eligible": len(assessments), "per_stratum": strata})
        require_preseal_proof(frozen, records, input_rows, m0_items)

    for order in orders:
        record = records[order]
        if any(row["code"] == "M0_NOT_RUN" for row in record["population"]):
            raise Refused("SEAL_M0_INCOMPLETE", order)  # a bounded qualification run is never sealed
        chains[order] = (record["chain"].get("revision"), record.get("rv"))
        captures = {row["file"]: row["sha256"] for row in frozen["entries"][order]["captures"]}
        for row in record["population"]:
            out = {"capture_sha256": row["capture_sha256"], "code": row["code"], "file": row["file"]}
            rows.append(out)
            if row["code"] != "ELIGIBLE":
                continue
            sha = row["capture_sha256"]
            with work():
                item = m0_items[(order, sha)]
                if item.get("r1_verified") is not True or item.get("r6_verified") is not True:
                    raise Refused("SEAL_M0_ITEM_CHANGED", sha)
                if captures.get(row["file"]) != sha:
                    raise Refused("SEAL_CAPTURE_CHANGED", row["file"])
                raw = frozen_object(root, sha)
                if hashlib.sha256(raw).hexdigest() != sha:
                    raise Refused("SEAL_CAPTURE_CHANGED", row["file"])
                capture = json.loads(raw)
                _, notes, targets = input_rows[order]
                linked = linked_notes(capture, notes.get(capture["task"], []))
                if len(linked) != 1 or digest(linked[0]) != item["note_sha256"] or item["op"] != capture["task"].removeprefix("propose-uspec-"):
                    raise Refused("SEAL_M0_NOTE_CHANGED", sha)
                control = json.dumps(capture["request"]).encode()
                variant = base64.b64decode(item["variant_body_b64"], validate=True)
                if hashlib.sha256(variant).hexdigest() != item["variant_body_sha256"]:
                    raise Refused("SEAL_VARIANT_BODY_CHANGED", sha)
                candidates = targets.get(item["op"], [])
                if not candidates or (candidates[0][0], candidates[0][2], candidates[0][5], digest(candidates[0][4])) != (
                        item["h9"]["spec"], item["h9"]["file"], item["h9"]["capture_sha256"],
                        item["h9"]["rendered_shape_sha256"]):
                    raise Refused("SEAL_H9_BINDING_CHANGED", sha)
                if captures.get(item["h9"]["file"]) != item["h9"]["capture_sha256"]:
                    raise Refused("SEAL_CAPTURE_CHANGED", item["h9"]["file"])
                target_raw = frozen_object(root, item["h9"]["capture_sha256"])
                if hashlib.sha256(target_raw).hexdigest() != item["h9"]["capture_sha256"]:
                    raise Refused("SEAL_CAPTURE_CHANGED", item["h9"]["file"])
                target = json.loads(target_raw)
            _, fit, _ = await measures.transform(control, C_A_MIN)
            _, fit_i, _ = await measures.transform(json.dumps(target["request"]).encode(), C_I)
            with work():
                if (type(item.get("measured_input")) is not int or type(item["h9"].get("measured_input")) is not int
                        or fit["input_tokens"] != item["measured_input"]
                        or fit_i["input_tokens"] != item["h9"]["measured_input"]
                        or item["measured_input"] + C_FLOOR > CONTEXT):
                    raise Refused("SEAL_M0_MEASUREMENT_CHANGED", sha)
                completion = item["h9"].get("completion_tokens")
                if (type(completion) is not int or completion < 0
                        or completion != ((target.get("reply") or {}).get("usage") or {}).get("completion_tokens")):
                    raise Refused("SEAL_GPU_COMPLETION_MISSING", item["h9"]["file"])
            with work():
                hold = operation_hold(root, frozen, order, item["h9"]["spec"])
            text = (capture.get("reply") or {}).get("text", "")
            if registration is not None:
                answer = item.get("answer_only_tokens")
                if (type(answer) is not int or answer < 0 or
                        item.get("answer_only_text_sha256") != hashlib.sha256(text.encode()).hexdigest()):
                    raise Refused("SEAL_M0_ANSWER_MEASUREMENT_CHANGED", sha)
            else:
                answer = await measures.answer_tokens(text)
            eligible.append({"row": out, "order": order, "item": item, "control": control, "variant": variant,
                             "measured_input": fit["input_tokens"], "inspector_input": fit_i["input_tokens"],
                             "gpu_completion": completion, "answer": answer, "hold": hold})

    def summary(code, **extra):
        codes: dict = {}
        for row in rows:
            codes[row["code"]] = codes.get(row["code"], 0) + 1
        strata: dict = {}
        for e in eligible:
            strata[e["row"].get("stratum")] = strata.get(e["row"].get("stratum"), 0) + 1
        return {**provenance, "decision": "NOT_FEASIBLE_ON_REPLAY", "code": code,
                "orders": orders, "codes": codes, "eligible": len(eligible), "per_stratum": strata, **extra}

    with work():
        if not eligible:
            raise NotFeasible("NOT_FEASIBLE_ON_REPLAY", summary("NOT_FEASIBLE_ON_REPLAY"))
        cuts = terciles([e["measured_input"] for e in eligible])
        for e in eligible:
            e["row"]["stratum"] = stratum(order_label(e["order"]), tercile(e["measured_input"], cuts), e["hold"])
        if len(eligible) < B_SIZE:
            raise NotFeasible("NOT_FEASIBLE_ON_REPLAY", summary("NOT_FEASIBLE_ON_REPLAY"))
        frozen_population, population_digest, seed = freeze(rows)
        by = {e["row"]["capture_sha256"]: e for e in eligible}
        try:
            allocation = allocate([{"capture_sha256": sha, "stratum": e["row"]["stratum"], "rank": rank_key(seed, sha)}
                                   for sha, e in by.items()])
        except Refused as exc:
            raise NotFeasible(exc.code, summary(exc.code, detail=exc.detail)) from None
        c_a = author_cap([e["answer"] for e in eligible])
        try:
            deadline = {**deadline_check([e["inspector_input"] for e in eligible],
                                         [e["gpu_completion"] for e in eligible]), "ok": True}
        except Refused as exc:
            raise NotFeasible(exc.code, summary(exc.code, detail=exc.detail)) from None
    items, bodies = {}, {}
    for sha in allocation["A6"] + allocation["B32"]:
        e = by[sha]
        try:
            arms = await _arms(measures, e["control"], e["variant"], c_a)
        except Refused as exc:
            raise Refused(exc.code, sha) from None
        record = {"Rp": chains[e["order"]][0], "Rv": chains[e["order"]][1], "capture_sha256": sha,
                  "note_sha256": e["item"]["note_sha256"], "arm_first": arm_first(seed, sha),
                  "h9": {"capture_sha256": e["item"]["h9"]["capture_sha256"], "spec": e["item"]["h9"]["spec"]}}
        for arm, body, span in (("control", e["control"], e["item"]["span_c"]),
                                ("variant", e["variant"], e["item"]["span_v"])):
            measured, max_tokens, transformed = arms[arm]
            record[arm] = {"body_b64": base64.b64encode(body).decode(), "body_sha256": hashlib.sha256(body).hexdigest(),
                           "span": list(span), "measured_input": measured, "max_tokens": max_tokens,
                           "transformed_sha256": transformed}
        items[sha] = record
        bodies.setdefault(e["order"], {})[sha] = e["control"].decode()
    gpu_transform = {order_label(order): gpu(order, bodies[order])
                     for order in orders if order in bodies}
    with work():
        manifest = {**provenance, "schema": RETROSPECTIVE_SAMPLE_SCHEMA if registration is not None else SAMPLE_SCHEMA,
                    "population": frozen_population, "population_digest": population_digest,
                    "nonce": seed.hex(), "nonce_derivation": NONCE_DERIVATION,
                    "cut_points": {"measured_input": list(cuts)}, "A6": allocation["A6"], "B24": allocation["B24"],
                    "B32": allocation["B32"], "stage_a_reduced": allocation["stage_a_reduced"],
                    "extras": allocation["extras"], "variant_record": variant_record,
                    "variant_record_sha256": digest(variant_record), "items": items, "gpu_transform": gpu_transform,
                    "C_A": c_a, "C_I": C_I, "constants": dict(SEAL_CONSTANTS),
                    "simulation_seed": int.from_bytes(hashlib.sha256(SIMULATION_TAG + seed).digest()[:8], "big"),
                    "deadline": deadline,
                    "m0": {sha: {"order": order_label(e["order"]), "measured_input": e["measured_input"], "hold": e["hold"],
                                 **({"answer_only_tokens": e["answer"], "inspector_measured_input": e["inspector_input"],
                                     "gpu_inspector_completion_tokens": e["gpu_completion"]} if registration is not None else {})}
                           for sha, e in by.items()}}
        validate_seal(manifest)
    return manifest


def unit_cgroup(proc: Path = Path("/proc")) -> Path:
    """The driver's own cgroup v2 directory (the launcher's `forge-exp001-replay-<stage>` unit)."""
    line = next((line for line in (proc / "self/cgroup").read_text().splitlines() if line.startswith("0::")), None)
    if not line:
        raise Refused("REPLAY_CGROUP_UNKNOWN")
    return Path("/sys/fs/cgroup") / line[3:].lstrip("/")


def replay_workers(root: Path):
    """The real CPU workers of the replay root, as `lrtx/compute_service.py` builds them: the `cpu` profile (it must
    be the section 5.3 replay copy: this root and the three keys), the private runtime copy and its digest."""
    from ..lrtx import profile as profiles
    from ..lrtx.compute_profile import LocalComputeRuntime
    from ..lrtx.compute_workers import ComputeWorkers
    from .fault_observer import bound_json

    selected = profiles.load("cpu")
    managed = selected.get("managed_compute") or {}
    if Path(managed.get("default_root", "")) != Path(root) or managed.get("context_tokens") != CONTEXT \
            or managed.get("job_deadline_s") != JOB_DEADLINE_S:
        raise Refused("REPLAY_PROFILE_NOT_APPLIED")  # the CRE change CHANGE-EXP001-REPLAY-PROFILE comes first
    runtime_path = Path(root) / "run/compute-runtime.json"
    sha = hashlib.sha256(_read_production(runtime_path)).hexdigest()
    runtime = LocalComputeRuntime.model_validate(bound_json({"path": str(runtime_path), "sha256": sha}))
    return ComputeWorkers(selected, runtime, Path(root), runtime_sha256=sha)


def m0_stage(root: Path, lifetime: int | None) -> None:
    """The private `m0` stage body. `ROOT/run/m0.json` names the orders, the lane, the state root and each
    order's Rv clone. The CPU workers run for rule 9 and the H9 Inspector fit; the lifetime record and the start
    guards come first (D4); every measurement waits for the section 5.6 pacer (D2). Execution requires the CRE replay
    profile and the reference GGUFs on the 4-23 set."""
    config = _read_json(Path(root) / "run/m0.json")
    asyncio.run(_m0_async(Path(root), lifetime or 1, config))


async def _m0_async(root: Path, k: int, config: dict) -> None:
    t0 = config.get("t0")
    if (t0 is not None or not _STAGE_ACTIVE) and required_cutoff(t0) > datetime.now(timezone.utc):
        raise Refused("T0_IN_FUTURE")
    for order in config["orders"]:
        variant = config.get("variants", {}).get(order)
        if (not isinstance(variant, list) or len(variant) != 2 or not isinstance(variant[0], str)
                or not variant[0] or not isinstance(variant[1], str) or not re.fullmatch(r"[a-f0-9]{40}", variant[1])):
            raise Refused("R4_VARIANT_MISSING", order)
    preseal_order = config.get("preseal_order")
    if preseal_order not in config["orders"] or not preseal_order.endswith("-24"):
        raise Refused("R1_PRESEAL_ORDER_INVALID")
    if not all(config.get(key) for key in ("variant_record", "variant_record_sha256", "variant_appendix")):
        raise Refused("R4_VARIANT_APPROVAL_INVALID")
    variant_record = approved_variant_record(Path(config["variant_record"]), config["variant_record_sha256"],
                                             Path(config["variant_appendix"]))
    registration = None
    mode = config.get("mode", "PROSPECTIVE")
    if mode == "RETROSPECTIVE":
        registration = approved_retrospective_registration(root, config.get("retrospective_registration_sha256"))
        if (registration["orders"] != config["orders"] or preseal_order != registration["orders"][0]
                or t0 is not None or registration["variant_record_sha256"] != config["variant_record_sha256"]
                or registration["appendix_sha256"] != variant_record["approval"]["appendix_sha256"]
                or required_cutoff(registration["registered_at"]) >= datetime.now(timezone.utc)):
            raise Refused("RETROSPECTIVE_REGISTRATION_INVALID")
    elif mode != "PROSPECTIVE" or "retrospective_registration_sha256" in config:
        raise Refused("RETROSPECTIVE_REGISTRATION_INVALID")
    if _STAGE_ACTIVE:
        if not re.fullmatch(r"WO-[A-Z0-9-]+-\d+", preseal_order):
            raise Refused("POPULATION_ORDERS_INVALID")
        if registration is not None:
            cutoff = required_cutoff(registration["registered_at"])
        else:
            if (root / "frozen-inputs/manifest.json").exists():
                previous = read_frozen_manifest(root, verify_objects=False)
                if previous.get("mode") == "RETROSPECTIVE":
                    raise Refused("POPULATION_FREEZE_BINDING_CHANGED")
                cutoff = required_cutoff(previous["t0"])
            else:
                _, _, cutoff = population_cutoff(Path(config["state"]), preseal_order, datetime.now(timezone.utc))
            require_p0_before_cutoff(variant_record, cutoff)
    interpreters = bind_replay_interpreters(root, config["rp_py"], initial=k == 1)
    immutable_json(root / "run/interpreter-lifetimes" / f"{k}.json",
                   {"lifetime": k, "interpreters_sha256": digest(interpreters)})
    workers = replay_workers(root)
    clients = replay_clients(workers)
    # A retired/relaunched lifetime has no proof that its predecessor's idle window remained uninterrupted.
    monitor = CurrentProductionMonitor(Path(config["lane"]), Path(config["state"]))
    guard = PreSendGuard(root, pids=lambda: [os.getpid(), *(proc.pid for proc in workers.processes.values())],
                         cgroup=unit_cgroup(), monitor=monitor)
    pacer = Pacer(guard)
    loop = asyncio.get_running_loop()
    guard.pre_start()
    await asyncio.to_thread(pacer.wait)
    done = asyncio.Event()
    sampler = asyncio.create_task(periodic_samples(pacer, done))
    frozen_seal = None
    try:
        if _STAGE_ACTIVE:
            def freeze_at_idle():
                with pacer.work():
                    for order in config["orders"]:
                        variant = config["variants"][order]
                        # Every registered Git pair must be verified before enumeration, even if a source chain breaks.
                        if registration is not None:
                            bound = registration["revisions"][order]
                            verify_variant_binding(variant_record, order, Path(variant[0]), bound["rp"],
                                                   variant[1], registration=registration)
                        try:
                            chain = resolve_revision(order, lane=Path(config["lane"]), state=Path(config["state"]))
                        except Refused:
                            continue  # M0 records a broken chain as BUNDLE_UNREBUILDABLE.
                        if not chain.get("code"):
                            if registration is not None:
                                if chain["revision"] != bound["rp"]:
                                    raise Refused("RETROSPECTIVE_REGISTRATION_INVALID", order)
                            else:
                                verify_variant_binding(variant_record, order, Path(variant[0]), chain["revision"],
                                                       variant[1], cutoff=cutoff)
                    return freeze_population_inputs(root, config["orders"], Path(config["state"]), preseal_order,
                                                    config["variant_record_sha256"], configured_t0=t0,
                                                    variant_record=variant_record, registration=registration)
            frozen = await asyncio.to_thread(freeze_at_idle)
            frozen_seal = frozen["seal"]
            await asyncio.to_thread(pacer.wait)
        guard.pre_start()  # a wait or rebaseline may have lasted long enough to change available memory
        with pacer.sampling_guard:
            pacer.loading = True
            pacer.work_inflight = True
        async with workers.running():
            try:
                await start_lifetime(root, k, workers, workers.instance, guard)
                with pacer.sampling_guard:
                    pacer.loading = False
                    pacer.work_inflight = False
                await asyncio.to_thread(pacer.wait)

                def fit(body: bytes, role: str) -> int:
                    with pacer.work():
                        cap = C_A_MIN if role == "author" else C_I
                        _, measured, _ = asyncio.run_coroutine_threadsafe(transform(workers, clients, body, cap), loop).result()
                        return measured["input_tokens"]

                def answer_tokens(text: str) -> int:
                    with pacer.work():
                        return asyncio.run_coroutine_threadsafe(
                            tokenize_answer(clients[workers.models["author"]], text), loop).result()

                for order in config["orders"]:
                    variant = config["variants"][order]
                    await asyncio.to_thread(run_m0, root, order, lane=Path(config["lane"]), state=Path(config["state"]),
                                            rp_py=config["rp_py"], variant_repo=Path(variant[0]),
                                            variant_revision=variant[1], fit=fit,
                                            t0=frozen_order_cutoff(frozen, order) if _STAGE_ACTIVE else t0,
                                            variant_record=variant_record, require_preseal=order == preseal_order,
                                            work=pacer.work, frozen_seal=frozen_seal, registration=registration,
                                            answer_tokens=answer_tokens)
            finally:
                done.set()
                await sampler  # worker PID inventory must stay live until the sampler has stopped
    finally:
        with pacer.sampling_guard:
            pacer.loading = False
            pacer.work_inflight = False
        done.set()
        await sampler
    if pacer.sample_error is not None:
        raise pacer.sample_error


def gpu_records(root: Path, *, rp_py: str, lane: Path, state: Path, work):
    def run(order: str, bodies: dict) -> dict:
        with work():
            record = _read_json(Path(root) / "m0" / f"{order}.json")
            revision = record["chain"]["revision"]
            scoring_sha = record.get("scoring_inputs_sha256")
            if not scoring_sha:
                raise Refused("SCORING_INPUT_BINDING_MISSING", order)
            scoring = read_scoring_inputs(root, order, scoring_sha)
            job = {"kind": "gpu_transform", "order_dir": str(scoring["order_dir"]), "bodies": bodies,
                   "denied_reads": [str(lane), str(state)]}
            transformed = run_harness(rp_py, Path(root) / "rp" / revision[:12], revision, job,
                               pycache=Path(root) / "pycache" / ("gpu-" + order), state=Path(root) / "rp-state",
                               protected=[str(lane), str(state), str(root / "scoring-inputs")], writable=[str(root)], interpreter_root=root)
            return {**transformed, "scoring_inputs_sha256": scoring_sha,
                    "reasoning_policy": scoring["source"]["reasoning_policy"]}
    return run


def seal_stage(root: Path, lifetime: int | None) -> None:
    root = Path(root)
    config = {}
    try:
        config = _read_json(root / "run/seal.json")
        if not isinstance(config, dict):
            raise Refused("SEAL_CONFIGURATION_INVALID")
        asyncio.run(_seal_async(root, lifetime or 1, config))
    except Exception as exc:
        registration_path = root / "run/retrospective-registration.json"
        try:
            available_frozen = read_frozen_manifest(root, verify_objects=False)
        except (Refused, OSError):
            available_frozen = {}
        retrospective = (isinstance(config, dict) and config.get("mode") == "RETROSPECTIVE"
                         or registration_path.exists() or registration_path.is_symlink()
                         or available_frozen.get("mode") == "RETROSPECTIVE")
        retired = isinstance(exc, RetireLifetime)
        result = {"schema": RETROSPECTIVE_RESULT_SCHEMA if retrospective else RESULT_SCHEMA,
                  "decision": None if retired else "INCONCLUSIVE", "status": "RETIRED" if retired else "INCOMPLETE",
                  "stage": "seal", "code": getattr(exc, "code", type(exc).__name__)}
        if retrospective:
            result["mode"] = "RETROSPECTIVE"
            try:
                if available_frozen.get("mode") != "RETROSPECTIVE":
                    raise Refused("POPULATION_FREEZE_BINDING_CHANGED")
                result.update({key: available_frozen[key] for key in
                               ("historical_cutoffs", "registration_sha256", "registration_seal")})
                result["population_freeze_seal"] = available_frozen["seal"]
                if not registration_path.is_file():
                    result["missing_prerequisite"] = "VALID_REGISTRATION"
            except (Refused, OSError):
                result["missing_prerequisite"] = "VALID_FROZEN_POPULATION"
                try:
                    record = read_frozen_record(registration_path, MAX_RECORD)
                    registration = approved_retrospective_registration(root, digest(record))
                    result.update(retrospective_provenance(registration))
                except (Refused, OSError):
                    result["missing_prerequisite"] = "VALID_REGISTRATION_AND_FROZEN_POPULATION"
        immutable_json(root / "result" / f"seal-refusal-{lifetime or 1}.json", result)
        raise


async def _seal_async(root: Path, k: int, config: dict) -> None:
    variant_record = approved_variant_record(Path(config["variant_record"]), config["variant_record_sha256"],
                                             Path(config["variant_appendix"]))
    registration = None
    if config.get("mode", "PROSPECTIVE") == "RETROSPECTIVE":
        registration = approved_retrospective_registration(root, config.get("retrospective_registration_sha256"))
        if (registration["orders"] != config["orders"] or registration["variant_record_sha256"] != config["variant_record_sha256"]
                or registration["appendix_sha256"] != variant_record["approval"]["appendix_sha256"]):
            raise Refused("RETROSPECTIVE_REGISTRATION_INVALID")
    elif config.get("mode", "PROSPECTIVE") != "PROSPECTIVE" or "retrospective_registration_sha256" in config:
        raise Refused("RETROSPECTIVE_REGISTRATION_INVALID")
    frozen = read_frozen_manifest(root, verify_objects=False)
    if (frozen["variant_record_sha256"] != config["variant_record_sha256"]
            or frozen["orders"] != config["orders"]
            or (registration is not None) != (frozen.get("mode") == "RETROSPECTIVE")
            or registration is not None and
            any(frozen.get(key) != value for key, value in retrospective_provenance(registration).items())):
        raise Refused("POPULATION_FREEZE_BINDING_CHANGED")
    interpreters = bind_replay_interpreters(root, config["rp_py"], initial=k == 1)
    immutable_json(root / "run/interpreter-lifetimes" / f"{k}.json",
                   {"lifetime": k, "interpreters_sha256": digest(interpreters)})
    workers = replay_workers(root)
    clients = replay_clients(workers)
    monitor = CurrentProductionMonitor(Path(config["lane"]), Path(config["state"]))
    guard = PreSendGuard(root, pids=lambda: [os.getpid(), *(proc.pid for proc in workers.processes.values())],
                         cgroup=unit_cgroup(), monitor=monitor)
    pacer = Pacer(guard)
    loop = asyncio.get_running_loop()
    guard.pre_start()
    await asyncio.to_thread(pacer.wait)
    done = asyncio.Event()
    sampler = asyncio.create_task(periodic_samples(pacer, done))
    try:
        guard.pre_start()
        with pacer.sampling_guard:
            pacer.loading = True
            pacer.work_inflight = True
        async with workers.running():
            try:
                await start_lifetime(root, k, workers, workers.instance, guard)
                with pacer.sampling_guard:
                    pacer.loading = False
                    pacer.work_inflight = False
                await asyncio.to_thread(pacer.wait)
                measures = SealMeasures(workers, clients, loop, pacer.work)
                gpu = gpu_records(root, rp_py=config["rp_py"], lane=Path(config["lane"]),
                                  state=Path(config["state"]), work=pacer.work)
                def build_and_publish():
                    try:
                        manifest = asyncio.run(build_seal(root, config["orders"], variant_record=variant_record,
                                                          measures=measures, gpu=gpu, registration=registration,
                                                          work=pacer.work))
                    except NotFeasible as exc:
                        with pacer.work():
                            immutable_json(root / "result/not-feasible.json", exc.summary)
                    else:
                        with pacer.work():
                            seal(root, manifest)
                await asyncio.to_thread(build_and_publish)
            finally:
                done.set()
                await sampler
    finally:
        with pacer.sampling_guard:
            pacer.loading = False
            pacer.work_inflight = False
        done.set()
        await sampler
    if pacer.sample_error is not None:
        raise pacer.sample_error


def immutable_record(path: Path, limit: int = MAX_RECORD) -> dict:
    raw = _read_production(path, limit, immutable=True)
    try:
        record = json.loads(raw)
    except (ValueError, UnicodeError) as exc:
        raise Refused("LEDGER_INVALID", path.name) from exc
    if not isinstance(record, dict) or canonical(record) != raw:
        raise Refused("LEDGER_INVALID", path.name)
    return record


# Fields that must survive RESERVED -> SENT -> terminal without modification.
ATTEMPT_BINDINGS = ("accounting", "body_sha256", "input_tokens_reserved", "output_cap", "reserved_tokens",
                    "provider_instance", "provider_instance_sha256", "item", "arm", "role", "n", "retry_of",
                    "lifetime", "client_body_sha256", "worker_receipt_sha256_before")


def checked_role_attempts(ledger: Ledger, item: str, arm: str, role: str, *, body: bytes | None = None,
                          cap: int | None = None, sealed_sha256: str | None = None,
                          max_tokens: int | None = None, allow_pending: bool = False,
                          current_lifetime: int | None = None) -> dict:
    """Validate every attempt before it can affect resume, retry, or scoring."""
    records = {}
    folder = ledger.root / "ledger" / item / arm
    if not folder.resolve().is_relative_to(ledger.root.resolve()) or any(
            path.is_symlink() for path in (ledger.root / "ledger", folder.parent, folder)):
        raise Refused("LEDGER_INVALID", "attempt directory")
    files = ledger.files(item, arm, role)
    numbered = sorted(n for n in files if type(n) is int)
    if numbered != list(range(1, len(numbered) + 1)):
        raise Refused("LEDGER_INVALID", "attempt sequence")
    completed = 0
    stage = "stage-a" if arm in ("control-1", "control-2") else "stage-b"

    def recorded_lifetime(k):
        if current_lifetime is not None and k > current_lifetime:
            raise Refused("LEDGER_INVALID", "future lifetime")
        if not _STAGE_ACTIVE:
            return None
        row = immutable_record(ledger.root / "ledger/lifetimes" / f"{k}.json")
        launch = immutable_record(ledger.root / "run/lifetimes" / f"{k}.json")
        from ..lrtx.compute_profile import REFERENCE_MODELS
        receipts = row.get("worker_receipts")
        if (row.get("k") != k or row.get("stage") != stage or launch.get("stage") != stage
                or not isinstance(receipts, dict) or set(receipts) != set(REFERENCE_MODELS.values())
                or any(not isinstance(sha, str) or not _HEX64.fullmatch(sha) for sha in receipts.values())
                or {key: value for key, value in row.items() if key != "worker_receipts"} != launch):
            raise Refused("LEDGER_INVALID", "stage lifetime binding")
        return row

    for n, states in files.items():
        rows = {}
        for state, path in states.items():
            if path != ledger.path(item, arm, role, n, state):
                raise Refused("LEDGER_INVALID", "attempt filename")
            row = immutable_record(path)
            if (row.get("item"), row.get("arm"), row.get("role")) != (item, arm, role):
                raise Refused("LEDGER_INVALID", "identity")
            validate_record(state, row, states)
            expected_n = n if type(n) is int else None
            if row.get("n") != expected_n or type(row.get("lifetime")) is not int or row["lifetime"] < 1:
                raise Refused("LEDGER_INVALID", "attempt identity")
            recorded_lifetime(row["lifetime"])
            if type(n) is int and row.get("retry_of") != (n - 1 if n > 1 else None):
                raise Refused("LEDGER_INVALID", "retry binding")
            rows[state] = row
        if isinstance(n, str):
            if set(rows) != {"REFUSED"} or rows["REFUSED"]["reserved"]:
                raise Refused("LEDGER_INVALID", "authority refusal")
            records[n] = rows
            continue
        states_set = set(rows)
        terminals = states_set & {"REFUSED", "UNKNOWN", "QUIESCENT"}
        if len(terminals) > 1 or (not terminals and not allow_pending):
            raise Refused("LEDGER_INVALID" if terminals else "LEDGER_INCOMPLETE", "terminal state")
        reserved, sent = rows.get("RESERVED"), rows.get("SENT")
        refusal = rows.get("REFUSED")
        terminal = rows.get("QUIESCENT") or rows.get("UNKNOWN")
        if sent and not reserved or terminal and not sent or refusal and (sent or refusal["reserved"] != bool(reserved)):
            raise Refused("LEDGER_INVALID", "attempt transition")
        if not reserved and not refusal:
            raise Refused("LEDGER_INVALID", "attempt reservation")
        if reserved:
            if (body is not None and hashlib.sha256(body).hexdigest() != reserved.get("client_body_sha256")
                    or sealed_sha256 is not None and reserved["body_sha256"] != sealed_sha256
                    or cap is not None and reserved["output_cap"] > cap
                    or max_tokens is not None and reserved["output_cap"] != max_tokens):
                raise Refused("LEDGER_INVALID", "sealed request binding")
            for row in (sent, terminal):
                if row is not None and any(row.get(key) != reserved.get(key) for key in ATTEMPT_BINDINGS):
                    raise Refused("LEDGER_INVALID", "request binding changed")
            if sent and terminal and sent["sent_at"] != terminal["sent_at"]:
                raise Refused("LEDGER_INVALID", "send timestamp changed")
            if refusal and refusal["lifetime"] != reserved["lifetime"]:
                # A crash-proven RESERVED-only refusal is recorded by the next lifetime.
                if refusal["refusal_code"] != "RESUMED_BEFORE_SEND" or refusal["lifetime"] < reserved["lifetime"]:
                    raise Refused("LEDGER_INVALID", "refusal lifetime")
            if _STAGE_ACTIVE:
                from ..lrtx.compute_profile import REFERENCE_MODELS
                lifetime = recorded_lifetime(reserved["lifetime"])
                if (lifetime.get("provider_instance_sha256") != reserved["provider_instance_sha256"]
                        or reserved.get("worker_receipt_sha256_before") != lifetime.get("worker_receipts", {}).get(REFERENCE_MODELS[role])):
                    raise Refused("LEDGER_INVALID", "provider lifetime binding")
        if "QUIESCENT" in rows:
            completed += 1
            row = rows["QUIESCENT"]
            reply = _read_production(ledger.root / "replies" / item / arm / f"{role}-{n}.txt",
                                     MAX_CAPTURE, immutable=True)
            finish = row.get("finish_reason")
            after = row.get("worker_receipt_sha256_after")
            if (hashlib.sha256(reply).hexdigest() != row.get("reply_sha256") or n != numbered[-1]
                    or not isinstance(finish, str) or not finish or after != row.get("worker_receipt_sha256_before")
                    or row.get("quiescence_ref") != f"replay-completion:{after}:{finish}"[:200]
                    or type(row.get("total_ms")) not in (int, float) or row["total_ms"] < 0):
                raise Refused("LEDGER_INVALID", "reply binding or resampling")
        if "UNKNOWN" in rows:
            row = rows["UNKNOWN"]
            if row["charge"] != row["reserved_tokens"] or row["reported_tokens"] is not None:
                raise Refused("LEDGER_INVALID", "unknown accounting")
        records[n] = rows
    if completed > 1:
        raise Refused("LEDGER_INVALID", "completed outcome")
    unknowns = refusals = 0
    previous_lifetime = last_unknown_lifetime = 0
    terminal_stop = False
    for n in numbered:
        rows = records[n]
        if terminal_stop or unknowns >= 2 or refusals > 2:
            raise Refused("LEDGER_INVALID", "retry after terminal outcome")
        initial = rows.get("RESERVED") or rows.get("REFUSED")
        lifetime = initial["lifetime"]
        if lifetime < previous_lifetime or lifetime <= last_unknown_lifetime:
            raise Refused("LEDGER_INVALID", "retry lifetime")
        previous_lifetime = max(row["lifetime"] for row in rows.values())
        if "UNKNOWN" in rows:
            unknowns += 1
            last_unknown_lifetime = rows["UNKNOWN"]["lifetime"]
        elif "REFUSED" in rows:
            refusals += 1
            terminal_stop = rows["REFUSED"]["refusal_code"] in TERMINAL_REFUSALS
        elif "QUIESCENT" in rows:
            terminal_stop = True
        else:
            terminal_stop = True  # only the last attempt may await crash reconciliation
    return records


def completed_role(records: dict) -> dict:
    """Project a validated quiescent result without resampling the original reply."""
    completed = [row["QUIESCENT"] for row in records.values() if "QUIESCENT" in row]
    if len(completed) != 1:
        raise Refused("LEDGER_INVALID", "completed outcome")
    record = completed[0]
    return {"state": "QUIESCENT", "n": record["n"], "finish_reason": record["finish_reason"],
            "output_tokens": record["output_tokens"], "input_tokens": record["input_tokens"],
            "total_ms": record["total_ms"], "reply_sha256": record["reply_sha256"]}


async def execute_role(ctx: SendContext, pacer: Pacer, *, item: str, arm: str, role: str,
                       body: bytes, cap: int, sealed_sha256: str | None = None,
                       max_tokens: int | None = None) -> dict:
    """Run the bounded original retry policy, preserving prior replies and all attempts on resume."""
    ledger = Ledger(ctx.root)
    if json.loads(body).get("model") != ctx.workers.models[role]:
        raise Refused("REPLAY_ROLE_MODEL_MISMATCH")
    bindings = dict(body=body, cap=cap, sealed_sha256=sealed_sha256, max_tokens=max_tokens, current_lifetime=ctx.lifetime)
    checked_role_attempts(ledger, item, arm, role, allow_pending=True, **bindings)
    resume(ledger, item, arm, role, ctx.lifetime)
    loop = asyncio.get_running_loop()
    while True:
        records = checked_role_attempts(ledger, item, arm, role, **bindings)
        action = next_send(ledger, item, arm, role, ctx.lifetime)
        authority_refusals = [rows["REFUSED"] for n, rows in records.items() if isinstance(n, str)]
        if authority_refusals:
            raise StageStop(authority_refusals[-1]["refusal_code"])
        if action["action"] == "DONE":
            return completed_role(records)
        if action["action"] == "WAIT_NEW_LIFETIME" or ctx.workers.retirement_required:
            raise RetireLifetime("REPLAY_WORKER_LIFETIME_RETIRED")
        if action["action"] != "SEND":
            return {"state": action["action"], "code": action["code"]}

        def paced_send():
            with pacer.work():
                return asyncio.run_coroutine_threadsafe(
                    send(ctx, item=item, arm=arm, role=role, body=body, cap=cap,
                         n=action["n"], retry_of=action["retry_of"], sealed_sha256=sealed_sha256,
                         max_tokens=max_tokens, pacer=pacer), loop).result()
        outcome = await asyncio.to_thread(paced_send)
        if outcome["state"] == "UNKNOWN" or ctx.workers.retirement_required:
            # The ledger keeps the failed attempt. Never try another case on a retired instance.
            raise RetireLifetime("REPLAY_WORKER_LIFETIME_RETIRED")


async def stage_a_execute(ctx: SendContext, pacer: Pacer, manifest: dict) -> dict:
    """Stage A uses the control unchanged, twice per sealed A6 item, with separate ledger arms."""
    import base64

    if manifest["stage_a_reduced"]:
        return stage_a_summary(manifest, ctx.manifest_sha256, {})
    outcomes = {}
    for item in manifest["A6"]:
        control = manifest["items"][item]["control"]
        body = base64.b64decode(control["body_b64"], validate=True)
        outcomes[item] = {}
        for arm in ("control-1", "control-2"):
            outcomes[item][arm] = await execute_role(
                ctx, pacer, item=item, arm=arm, role="author", body=body,
                cap=manifest["C_A"], sealed_sha256=control["transformed_sha256"], max_tokens=control["max_tokens"])
    return await asyncio.to_thread(stage_a_summary, manifest, ctx.manifest_sha256, outcomes)


def stage_a(root: Path, lifetime: int | None) -> None:
    config = _read_json(Path(root) / "run/stage-a.json")
    asyncio.run(_stage_a_async(Path(root), lifetime or 1, config))


async def _stage_a_async(root: Path, k: int, config: dict) -> None:
    if _STAGE_ACTIVE:
        require_completed_stages(root, ("m0", "seal"))
    manifest, manifest_sha = read_seal(root, config["manifest_sha256"])
    authority_check(root, manifest_sha)
    if manifest["stage_a_reduced"]:
        immutable_json(root / "result/stage-a.json", stage_a_summary(manifest, manifest_sha, {}))
        return
    interpreters = bind_replay_interpreters(root, config["rp_py"], initial=k == 1)
    immutable_json(root / "run/interpreter-lifetimes" / f"{k}.json",
                   {"lifetime": k, "interpreters_sha256": digest(interpreters)})
    workers = replay_workers(root)
    clients = replay_clients(workers)
    monitor = CurrentProductionMonitor(Path(config["lane"]), Path(config["state"]))
    guard = PreSendGuard(root, pids=lambda: [os.getpid(), *(proc.pid for proc in workers.processes.values())],
                         cgroup=unit_cgroup(), monitor=monitor)
    pacer = Pacer(guard)
    guard.pre_start()
    await asyncio.to_thread(pacer.wait)
    done = asyncio.Event()
    sampler = asyncio.create_task(periodic_samples(pacer, done))
    try:
        guard.pre_start()
        with pacer.sampling_guard:
            pacer.loading = True
            pacer.work_inflight = True
        async with workers.running():
            try:
                await start_lifetime(root, k, workers, workers.instance, guard)
                with pacer.sampling_guard:
                    pacer.loading = False
                    pacer.work_inflight = False
                await asyncio.to_thread(pacer.wait)
                ctx = SendContext(root=root, workers=workers, client=clients, manifest_sha256=manifest_sha,
                                  lifetime=k, current_instance=workers._require_instance, guard=guard)
                result = await stage_a_execute(ctx, pacer, manifest)
                await publish_stage_a_result(root, result, pacer, done, sampler)
            finally:
                done.set()
                await sampler
    finally:
        with pacer.sampling_guard:
            pacer.loading = False
            pacer.work_inflight = False
        done.set()
        await sampler
    if pacer.sample_error is not None:
        raise pacer.sample_error


async def publish_stage_a_result(root: Path, result: dict, pacer: Pacer, done: asyncio.Event,
                                 sampler: asyncio.Task) -> None:
    """Publish READY only after the resource sampler quiesces and the final guard agrees."""
    done.set()
    await sampler
    if pacer.sample_error is not None:
        raise pacer.sample_error
    await asyncio.to_thread(pacer.wait)
    immutable_json(root / "result/stage-a.json", result)


# Stage B and result (EXP-D29-R5/R6). The existing sender, ledger, scorer and Pacer remain authoritative.


def terminal_role(root: Path, item: str, arm: str, role: str, *, body: bytes | None = None,
                  cap: int | None = None, sealed_sha256: str | None = None, max_tokens: int | None = None,
                  published_only: bool = False) -> dict:
    ledger = Ledger(root, published_only=published_only)
    rows = checked_role_attempts(ledger, item, arm, role, body=body, cap=cap,
                                sealed_sha256=sealed_sha256, max_tokens=max_tokens)
    if any(isinstance(n, str) for n in rows):
        raise Refused("LEDGER_INCOMPLETE", "authority refusal")
    lifetime = max((value["lifetime"] for states in rows.values() for value in states.values()), default=0) + 1
    action = next_send(ledger, item, arm, role, lifetime)
    if action["action"] == "DONE":
        return completed_role(rows)
    if action["action"] in ("UNSCORED", "NOT_ACCEPTED", "RECONSTRUCTION_FAILED"):
        return {"state": action["action"], "code": action["code"]}
    raise Refused("LEDGER_INCOMPLETE", f"{item}:{arm}:{role}")


def author_body(item: dict, arm: str) -> bytes:
    import base64
    return base64.b64decode(item[arm]["body_b64"], validate=True)


def author_bindings(manifest: dict, item: str, arm: str) -> dict:
    entry = manifest["items"][item]
    return {"body": author_body(entry, arm), "cap": manifest["C_A"],
            "sealed_sha256": entry[arm]["transformed_sha256"], "max_tokens": entry[arm]["max_tokens"]}


def verify_stage_a_selection(root: Path, manifest: dict, manifest_sha: str) -> dict:
    """Recompute the selected cohort from completed A/A ledger outcomes, not a mutable selection flag."""
    stage_a = immutable_record(root / "result/stage-a.json", MAX_CAPTURE)
    outcomes = {}
    if not manifest["stage_a_reduced"]:
        for item in manifest["A6"]:
            outcomes[item] = {arm: terminal_role(root, item, arm, "author", **author_bindings(manifest, item, "control"))
                              for arm in ("control-1", "control-2")}
    expected = stage_a_summary(manifest, manifest_sha, outcomes)
    if stage_a != expected:
        raise Refused("STAGE_A_RESULT_CHANGED")
    return stage_a


def reply_text(root: Path, item: str, arm: str, role: str, outcome: dict) -> str:
    raw = _read_production(root / "replies" / item / arm / f"{role}-{outcome['n']}.txt", MAX_CAPTURE, immutable=True)
    if hashlib.sha256(raw).hexdigest() != outcome["reply_sha256"]:
        raise Refused("LEDGER_INVALID", "reply changed")
    return raw.decode("utf-8")


def select_inspector_item(seed: bytes, pairs: list[dict], unit: dict, operation: str) -> tuple[str, dict] | None:
    """Rank original renderable rows, then send only the native rendered item to the Inspector."""
    if not pairs:
        return None
    if any(not isinstance(row, dict) or set(row) != {"raw", "rendered"} or not isinstance(row["raw"], dict)
           or not isinstance(row["rendered"], dict) for row in pairs):
        raise Refused("SCORING_RENDERED_ROW_INVALID")
    selected = min(pairs, key=lambda row: hashlib.sha256(seed + canonical(row["raw"])).hexdigest())
    occurrence, = (row for row in unit["operations"] if row["operation"] == operation)
    rendered = selected["rendered"]
    item = {**rendered, "unit": unit["id"], "operation": operation, "scenario": occurrence["scenario"],
            "relation": "SWR_REFINEMENT" if rendered["requirements"] else "ARCHITECTURE_REFINEMENT"}
    return digest(selected["raw"]), item


class ReplayScorer:
    """Rp's existing G and I harness, using only the verified scoring mirror and frozen population."""

    def __init__(self, root: Path, manifest: dict, config: dict, pacer: Pacer):
        self.root, self.manifest, self.config, self.pacer = root, manifest, config, pacer
        orders = manifest.get("historical_cutoffs") or read_frozen_manifest(root)["orders"]
        self.orders = {order_label(order): order for order in orders}
        self.inputs = {}
        for label, record in manifest["gpu_transform"].items():
            if label not in self.orders:
                raise Refused("SCORING_INPUT_BINDING_CHANGED", "order")
            order = self.orders[label]
            self.inputs[order] = read_scoring_inputs(root, order, record["scoring_inputs_sha256"])

    def job(self, item: str) -> tuple[dict, str]:
        order = self.orders[self.manifest["m0"][item]["order"]]
        capture = json.loads(frozen_object(self.root, item))
        operation = capture["task"].removeprefix("propose-uspec-")
        scoring = self.inputs[order]
        native_order = json.loads(_read_production(scoring["order_dir"] / "order.json", SCORER_FILE_LIMIT, immutable=True))
        unit, = [unit for unit in native_order["units"] if any(row["operation"] == operation for row in unit["operations"])]
        return {"order_dir": str(scoring["order_dir"]), "architecture": str(scoring["architecture"]),
                "design_receipt": str(scorer_path(self.root, scoring["binding"]["designs"][operation])),
                "workspace": str(self.root / "rp-ws" / order), "unit": unit, "op": operation,
                "guided": scoring["source"]["guided"], "denied_reads": [self.config["lane"], self.config["state"]]}, order

    def run(self, item: str, job: dict, order: str) -> dict:
        from tempfile import TemporaryDirectory
        revision = self.manifest["items"][item]["Rp"]
        record = self.manifest["gpu_transform"][order_label(order)]
        self.inputs[order] = read_scoring_inputs(self.root, order, record["scoring_inputs_sha256"])
        if self.inputs[order]["source"]["revision"] != revision:
            raise Refused("SCORING_INPUT_BINDING_CHANGED", "Rp")
        with self.pacer.work(), TemporaryDirectory(prefix="score-", dir=self.root / "rp-runs") as scratch:
            folder = Path(scratch)
            # The scorer can write only disposable harness state. The original packets, mirrors, clones and
            # all verified inputs are outside this scope.
            return run_harness(self.config["rp_py"], self.root / "rp" / revision[:12], revision,
                               {**job, "run": str(folder / "run")}, pycache=folder / "pycache", state=self.root / "rp-state",
                               protected=[self.config["lane"], self.config["state"], str(self.root / "scoring-inputs"),
                                          str(self.root / "rp-ws"), str(self.root / "rp-state"), str(self.root / "m0/inputs")],
                               writable=[str(folder)], interpreter_root=self.root)

    def author(self, item: str, arm: str, outcome: dict) -> dict:
        job, order = self.job(item)
        scored = self.run(item, {**job, "kind": "rebuild_author", "reply_text": reply_text(self.root, item, arm, "author", outcome),
                                 "finish_reason": outcome["finish_reason"]}, order)
        if not r1_holds(scored, json.loads(frozen_object(self.root, item))):
            raise Refused("RECONSTRUCTION_FAILED", "G input")
        result = {"g": scored["g"], "g_issues": scored["issues"], "render_rate": scored["render_rate"]}
        if scored["g"] == "VALID":
            choice = select_inspector_item(bytes.fromhex(self.manifest["nonce"]), scored["raw_rendered"], job["unit"], job["op"])
            if choice is not None:
                result["row_sha256"], result["item"] = choice
        return result

    def inspector(self, item: str, rendered: dict, *, reply: str | None = None, finish_reason: str | None = None) -> dict:
        job, order = self.job(item)
        job.update(kind="rebuild_inspector", spec=self.manifest["items"][item]["h9"]["spec"], item=rendered)
        if reply is not None:
            job.update(reply_text=reply, finish_reason=finish_reason)
        return self.run(item, job, order)


def inspector_packet(root: Path, item: str, arm: str, built: dict, row_sha: str) -> tuple[dict, bytes, str]:
    import base64
    body = built["body"].encode()
    record = {"schema": "forge-c/exp001-replay-inspector-packet/1", "item": item, "arm": arm,
              "input_hash": built["input_hash"], "row_sha256": row_sha, "body_b64": base64.b64encode(body).decode(),
              "body_sha256": hashlib.sha256(body).hexdigest()}
    sha = immutable_json(root / "score-inputs" / item / arm / "inspector.json", record)
    return record, body, sha


def read_inspector_packet(root: Path, item: str, arm: str, expected: str | None = None) -> tuple[dict, bytes]:
    import base64
    record = immutable_record(root / "score-inputs" / item / arm / "inspector.json", MAX_CAPTURE)
    try:
        body = base64.b64decode(record["body_b64"], validate=True)
    except (ValueError, KeyError) as exc:
        raise Refused("SCORING_INSPECTOR_PACKET_CHANGED") from exc
    if (set(record) != {"schema", "item", "arm", "input_hash", "row_sha256", "body_b64", "body_sha256"}
            or not all(isinstance(record.get(key), str) and _HEX64.fullmatch(record[key]) for key in ("input_hash", "row_sha256", "body_sha256"))
            or record.get("schema") != "forge-c/exp001-replay-inspector-packet/1" or record.get("item") != item
            or record.get("arm") != arm or expected is not None and digest(record) != expected
            or hashlib.sha256(body).hexdigest() != record.get("body_sha256")):
        raise Refused("SCORING_INSPECTOR_PACKET_CHANGED")
    return record, body


async def score_arm(ctx: SendContext, pacer: Pacer, scorer: ReplayScorer, manifest: dict, item: str, arm: str,
                    author: dict) -> dict:
    out = {"author": author, "g": None, "g_issues": [], "render_rate": None, "i": None,
           "inspector": None, "inspector_rows": [], "inspector_packet_sha256": None, "row_sha256": None,
           "inspector_parse_ok": None, "inspector_verify_errors": []}
    if author["state"] != "QUIESCENT":
        return {**out, **combine("UNSCORED", None, author.get("code"))}
    try:
        scored = await asyncio.to_thread(scorer.author, item, arm, author)
    except Refused as exc:
        if exc.code not in ("RECONSTRUCTION_FAILED", "BUNDLE_UNREBUILDABLE"):
            raise
        return {**out, **combine("UNSCORED", None, "RECONSTRUCTION_FAILED")}
    out.update({key: scored[key] for key in ("g", "g_issues", "render_rate")})
    if out["g"] != "VALID":
        return {**out, **combine(out["g"], None)}
    if "item" not in scored:
        return {**out, **combine("VALID", "FAIL", "NO_RENDERED_ROW")}
    out["row_sha256"] = scored["row_sha256"]
    try:
        built = await asyncio.to_thread(scorer.inspector, item, scored["item"])
        packet, body, packet_sha = inspector_packet(ctx.root, item, arm, built, scored["row_sha256"])
        out["inspector_packet_sha256"] = packet_sha
        inspector = await execute_role(ctx, pacer, item=item, arm=arm, role="inspector", body=body, cap=manifest["C_I"])
        out["inspector"] = inspector
        if inspector["state"] != "QUIESCENT":
            verdict = "FAIL" if inspector["state"] == "NOT_ACCEPTED" else "UNSCORED"
            out["i"] = verdict
            return {**out, **combine("VALID", verdict, inspector.get("code"))}
        replied = await asyncio.to_thread(scorer.inspector, item, scored["item"],
                                           reply=reply_text(ctx.root, item, arm, "inspector", inspector),
                                           finish_reason=inspector["finish_reason"])
        if replied["input_hash"] != packet["input_hash"] or replied["body"].encode() != body:
            raise Refused("RECONSTRUCTION_FAILED", "I input")
        out["inspector_rows"] = replied["rows"]
        out["inspector_parse_ok"] = replied["parse_ok"]
        out["inspector_verify_errors"] = replied["verify_errors"]
        out["i"], code = inspector_verdict(inspector["finish_reason"], replied["parse_ok"],
                                           replied["verify_errors"], replied["rows"])
        return {**out, **combine("VALID", out["i"], code)}
    except Refused as exc:
        if exc.code not in ("RECONSTRUCTION_FAILED", "BUNDLE_UNREBUILDABLE"):
            raise
        return {**out, **combine("UNSCORED", None, "RECONSTRUCTION_FAILED")}


def stage_b_selection(manifest: dict, stage_a: dict) -> list[str]:
    selected = stage_a.get("selected")
    if stage_a.get("status") == "INCONCLUSIVE" and selected == []:
        return []
    if stage_a.get("status") not in ("READY", "STAGE_A_REDUCED") or selected not in (manifest["B24"], manifest["B32"]):
        raise Refused("STAGE_B_SELECTION_INVALID")
    if stage_a["status"] == "STAGE_A_REDUCED" and selected != manifest["B24"]:
        raise Refused("STAGE_B_SELECTION_INVALID")
    return list(selected)


PHASE1_SCHEMA = "forge-c/exp001-replay-stage-b-phase1/1"
FUTILITY_SCHEMA = "forge-c/exp001-replay-stage-b-futility/1"
PHASE1_CONTINUE, FUTILITY_STOP = "CONTINUE", "FUTILITY_STOP"


def phase1_selection(manifest: dict) -> list[str]:
    """The sealed rank and stratum allocation of B24 at size 16, in B24 order. It reads no reply, score or count."""
    seed = bytes.fromhex(manifest["nonce"])
    chosen = set(allocate([{"capture_sha256": row["capture_sha256"], "stratum": row["stratum"],
                            "rank": rank_key(seed, row["capture_sha256"])}
                           for row in manifest["population"] if row.get("code") == "ELIGIBLE"], PHASE1_SIZE)["B24"])
    if not chosen <= set(manifest["B24"]) or chosen & set(manifest["A6"]):
        raise Refused("STAGE_B_AMENDMENT_INVALID", "phase 1 not nested in B24")
    return [item for item in manifest["B24"] if item in chosen]


def phase1_plan(manifest: dict, manifest_sha: str, stage_a: dict, amendment: dict) -> list[str]:
    selected = phase1_selection(manifest)
    if amendment["manifest_sha256"] != manifest_sha or amendment["phase1"] != selected:
        raise Refused("STAGE_B_AMENDMENT_INVALID", "selection")
    if stage_a.get("status") != "READY" or stage_b_selection(manifest, stage_a) != manifest["B24"]:
        raise Refused("STAGE_B_AMENDMENT_INVALID", "stage A selection")
    return selected


def author_token_interval(items: dict, selected: list[str]) -> dict | None:
    """E-T exactly as `summarize_experiment` computes it, in the same order: pairs whose two Author replies both
    ended with `stop`."""
    ratios = []
    for item in selected:
        control, variant = (items[item][arm]["author"] for arm in ("control", "variant"))
        if any(author["state"] != "QUIESCENT" for author in (control, variant)):
            continue
        if any(type(author.get("output_tokens")) is not int or author["output_tokens"] <= 0 for author in (control, variant)):
            raise Refused("PHASE1_ACCOUNTING_INCOMPLETE")
        if control["finish_reason"] == variant["finish_reason"] == "stop":
            ratios.append(math.log(variant["output_tokens"] / control["output_tokens"]))
    return t_interval(ratios) if len(ratios) >= 2 else None


def phase1_decision(et: dict | None) -> str:
    """Stop unless the saving is shown: only an upper bound strictly below ln 0.90 continues. The return value is
    never an experiment decision."""
    return PHASE1_CONTINUE if et is not None and et["upper"] < LN_BETTER else FUTILITY_STOP


async def screen_arm(scorer: ReplayScorer, item: str, arm: str, author: dict) -> dict:
    """The deterministic gate G alone. No model is called."""
    out = {"author": author, "g": None, "g_issues": [], "render_rate": None, "code": None}
    if author["state"] != "QUIESCENT":
        return {**out, "code": author.get("code")}
    try:
        scored = await asyncio.to_thread(scorer.author, item, arm, author)
    except Refused as exc:
        if exc.code not in ("RECONSTRUCTION_FAILED", "BUNDLE_UNREBUILDABLE"):
            raise
        return {**out, "code": "RECONSTRUCTION_FAILED"}
    return {**out, **{key: scored[key] for key in ("g", "g_issues", "render_rate")}}


def settle_interrupted_attempts(ledger: Ledger, manifest: dict, lifetime: int) -> None:
    """The section 4 resume rules for every stage B attempt an earlier lifetime left open, Inspector included: a
    futility stop never revisits those arms, and complete accounting needs their terminal state."""
    for item in manifest["B24"]:
        for arm in ("control", "variant"):
            for role in ("author", "inspector"):
                if ledger.files(item, arm, role):
                    checked_role_attempts(ledger, item, arm, role, allow_pending=True, current_lifetime=lifetime)
                    resume(ledger, item, arm, role, lifetime)


async def stage_b_phase1(ctx: SendContext, pacer: Pacer, manifest: dict, stage_a: dict, scorer: ReplayScorer,
                         amendment: dict) -> dict:
    """Both Authors of the 16 nested cases and G, then the futility rule. No Inspector request is sent."""
    selected = phase1_plan(manifest, ctx.manifest_sha256, stage_a, amendment)
    settle_interrupted_attempts(Ledger(ctx.root), manifest, ctx.lifetime)
    published = ctx.root / "result/stage-b-phase1.json"
    if published.is_file():
        finish_publication(published)
        return verify_phase1(ctx.root, manifest, ctx.manifest_sha256, stage_a, amendment)
    items = {}
    for item in selected:
        first = manifest["items"][item]["arm_first"]
        if first not in ("control", "variant"):
            raise Refused("STAGE_B_SELECTION_INVALID", "arm order")
        order = (first, "variant" if first == "control" else "control")
        authors = {}
        for arm in order:
            authors[arm] = await execute_role(ctx, pacer, item=item, arm=arm, role="author", **author_bindings(manifest, item, arm))
        items[item] = {arm: await screen_arm(scorer, item, arm, authors[arm]) for arm in order}
    et = author_token_interval(items, selected)
    record = {"schema": PHASE1_SCHEMA, "manifest_sha256": ctx.manifest_sha256, "stage_a_sha256": digest(stage_a),
              "amendment_sha256": amendment["receipt_sha256"], "selected": selected, "items": items, "et": et,
              "continue_if_upper_below": LN_BETTER, "outcome": phase1_decision(et)}
    immutable_json(published, record)
    return record


def finish_publication(path: Path) -> None:
    """The writer was cut after it linked the complete, synced record and before it removed its temporary name."""
    if unfinished_publication(path):
        for temporary in path.parent.glob(".publish-*"):
            if temporary.lstat().st_ino == path.lstat().st_ino:
                temporary.unlink()


def verify_phase1(root: Path, manifest: dict, manifest_sha: str, stage_a: dict, amendment: dict) -> dict:
    """Recompute the futility outcome from the ledger; the record cannot select the path by itself."""
    if unfinished_publication(root / "result/stage-b-phase1.json"):
        raise Refused("LEDGER_INCOMPLETE", "phase 1 publication")
    record = immutable_record(root / "result/stage-b-phase1.json", SCORER_FILE_LIMIT)
    selected = phase1_plan(manifest, manifest_sha, stage_a, amendment)
    if set(record.get("items", {})) != set(selected) or any(
            set(arms) != {"control", "variant"} for arms in record["items"].values()):
        raise Refused("STAGE_B_PHASE1_CHANGED", "inventory")
    for item, arms in record["items"].items():
        for arm, row in arms.items():
            if row.get("author") != terminal_role(root, item, arm, "author", **author_bindings(manifest, item, arm)):
                raise Refused("STAGE_B_PHASE1_CHANGED", "author outcome")
    et = author_token_interval(record["items"], selected)
    expected = {"schema": PHASE1_SCHEMA, "manifest_sha256": manifest_sha, "stage_a_sha256": digest(stage_a),
                "amendment_sha256": amendment["receipt_sha256"], "selected": selected, "items": record["items"], "et": et,
                "continue_if_upper_below": LN_BETTER, "outcome": phase1_decision(et)}
    if record != expected:
        raise Refused("STAGE_B_PHASE1_CHANGED", "decision")
    return record


def futility_record(phase1: dict) -> dict:
    return {"schema": FUTILITY_SCHEMA, "status": FUTILITY_STOP, "manifest_sha256": phase1["manifest_sha256"],
            "stage_a_sha256": phase1["stage_a_sha256"], "phase1_sha256": digest(phase1), "selected": phase1["selected"]}


async def stage_b_execute(ctx: SendContext, pacer: Pacer, manifest: dict, stage_a: dict, scorer: ReplayScorer,
                          amendment: dict | None = None) -> dict:
    """Each selected case gets both Authors, then eligible independent Inspector calls in the seeded order. Under the
    stage B amendment, phase 1 runs first and only its CONTINUE outcome reaches this registered loop."""
    if _STAGE_ACTIVE and not isinstance(scorer, ReplayScorer):
        raise Refused("REPLAY_INJECTION_REFUSED", "scorer")
    selected = stage_b_selection(manifest, stage_a)
    if amendment is not None:
        phase1 = await stage_b_phase1(ctx, pacer, manifest, stage_a, scorer, amendment)
        if phase1["outcome"] != PHASE1_CONTINUE:
            return futility_record(phase1)
    results = {}
    for item in selected:
        first = manifest["items"][item]["arm_first"]
        if first not in ("control", "variant"):
            raise Refused("STAGE_B_SELECTION_INVALID", "arm order")
        order = (first, "variant" if first == "control" else "control")
        authors = {}
        for arm in order:
            authors[arm] = await execute_role(ctx, pacer, item=item, arm=arm, role="author", **author_bindings(manifest, item, arm))
        results[item] = {}
        for arm in order:
            result = await score_arm(ctx, pacer, scorer, manifest, item, arm, authors[arm])
            immutable_json(ctx.root / "scores" / item / f"{arm}.json", {"item": item, "arm": arm,
                           "manifest_sha256": ctx.manifest_sha256, "score": result})
            results[item][arm] = result
    return {"schema": "forge-c/exp001-replay-stage-b/1", "status": "COMPLETE" if selected else "NOT_RUN",
            "manifest_sha256": ctx.manifest_sha256, "stage_a_sha256": digest(stage_a), "selected": selected, "items": results}


def stage_b(root: Path, lifetime: int | None) -> None:
    config = _read_json(root / "run/stage-b.json")
    asyncio.run(_stage_b_async(root, lifetime or 1, config))


async def _stage_b_async(root: Path, k: int, config: dict) -> None:
    if _STAGE_ACTIVE:
        require_completed_stages(root, ("m0", "seal", "stage-a"))
    manifest, manifest_sha = read_seal(root, config["manifest_sha256"])
    stage_a = verify_stage_a_selection(root, manifest, manifest_sha)
    selected = stage_b_selection(manifest, stage_a)
    if not selected:
        immutable_json(root / "result/stage-b.json", {"schema": "forge-c/exp001-replay-stage-b/1", "status": "NOT_RUN",
                       "manifest_sha256": manifest_sha, "stage_a_sha256": digest(stage_a), "selected": [], "items": {}})
        return
    amendment = approved_stage_b_amendment(root)
    if amendment is not None:
        phase1_plan(manifest, manifest_sha, stage_a, amendment)
    authority_check(root, manifest_sha)
    interpreters = bind_replay_interpreters(root, config["rp_py"], initial=k == 1)
    immutable_json(root / "run/interpreter-lifetimes" / f"{k}.json",
                   {"lifetime": k, "interpreters_sha256": digest(interpreters)})
    workers = replay_workers(root)
    clients = replay_clients(workers)
    monitor = CurrentProductionMonitor(Path(config["lane"]), Path(config["state"]))
    guard = PreSendGuard(root, pids=lambda: [os.getpid(), *(proc.pid for proc in workers.processes.values())],
                         cgroup=unit_cgroup(), monitor=monitor)
    pacer = Pacer(guard)
    guard.pre_start()
    await asyncio.to_thread(pacer.wait)
    scorer = ReplayScorer(root, manifest, config, pacer)
    done = asyncio.Event()
    sampler = asyncio.create_task(periodic_samples(pacer, done))
    try:
        guard.pre_start()
        with pacer.sampling_guard:
            pacer.loading = True
            pacer.work_inflight = True
        async with workers.running():
            try:
                await start_lifetime(root, k, workers, workers.instance, guard)
                with pacer.sampling_guard:
                    pacer.loading = False
                    pacer.work_inflight = False
                await asyncio.to_thread(pacer.wait)
                ctx = SendContext(root=root, workers=workers, client=clients, manifest_sha256=manifest_sha,
                                  lifetime=k, current_instance=workers._require_instance, guard=guard)
                result = await stage_b_execute(ctx, pacer, manifest, stage_a, scorer, amendment)
                done.set()
                await sampler
                if pacer.sample_error is not None:
                    raise pacer.sample_error
                await asyncio.to_thread(pacer.wait)
                immutable_json(root / "result/stage-b.json", result)
            finally:
                done.set()
                await sampler
    finally:
        with pacer.sampling_guard:
            pacer.loading = False
            pacer.work_inflight = False
        done.set()
        await sampler
    if pacer.sample_error is not None:
        raise pacer.sample_error


def check_replay_census(root: Path, manifest: dict, selected: list[str]) -> None:
    """Reject unexpected cases, arms, roles and leftover publications before accounting."""
    expected = {}
    if not manifest["stage_a_reduced"]:
        expected.update({item: {"control-1": {"author"}, "control-2": {"author"}} for item in manifest["A6"]})
    expected.update({item: {"control": {"author", "inspector"}, "variant": {"author", "inspector"}} for item in selected})
    ledger = Ledger(root, published_only=True)
    incomplete = False
    expected_replies, possible_replies = set(), set()
    directory = root / "ledger"
    if directory.is_dir():
        for entry in directory.iterdir():
            if entry.name == "lifetimes" and entry.is_dir() and not entry.is_symlink():
                for path in entry.iterdir():
                    if path.name.startswith(".publish-"):
                        incomplete = True
                        continue
                    if not re.fullmatch(r"[1-9]\d*\.json", path.name) or path.is_symlink() or not path.is_file():
                        raise Refused("LEDGER_INVALID", "lifetime filename")
                    if unfinished_publication(path):
                        incomplete = True
                        continue
                    row = immutable_record(path)
                    launch = immutable_record(root / "run/lifetimes" / path.name)
                    if row.get("k") != int(path.stem) or {key: value for key, value in row.items() if key != "worker_receipts"} != launch:
                        raise Refused("LEDGER_INVALID", "lifetime receipt")
                continue
            if entry.name not in expected or not entry.is_dir() or entry.is_symlink():
                raise Refused("LEDGER_INVALID", "unexpected item")
            for arm in entry.iterdir():
                if arm.name not in expected[entry.name] or not arm.is_dir() or arm.is_symlink():
                    raise Refused("LEDGER_INVALID", "unexpected arm")
                allowed = expected[entry.name][arm.name]
                for path in arm.iterdir():
                    if path.name.startswith(".publish-"):
                        incomplete = True
                        continue
                    if not any(path.name.startswith(role + "-") for role in allowed):
                        raise Refused("LEDGER_INVALID", "unexpected role or record")
                for role in allowed:
                    for n, states in ledger.files(entry.name, arm.name, role).items():
                        if "SENT" in states:
                            possible_replies.add(f"{entry.name}/{arm.name}/{role}-{n}.txt")
                        if "QUIESCENT" in states:
                            expected_replies.add(f"{entry.name}/{arm.name}/{role}-{n}.txt")
    replies = root / "replies"
    observed = {path.relative_to(replies).as_posix() for path in replies.rglob("*") if path.is_file() or path.is_symlink()}
    for name in observed - possible_replies:
        parts = Path(name).parts
        if len(parts) != 3 or parts[0] not in expected or parts[1] not in expected[parts[0]] or not parts[2].startswith(".publish-"):
            raise Refused("LEDGER_INVALID", "unexpected reply")
    if observed != expected_replies:
        incomplete = True
    legal_scores = {f"{item}/{arm}.json" for item in selected for arm in ("control", "variant")}
    legal_packets = {f"{item}/{arm}/inspector.json" for item in selected for arm in ("control", "variant")}
    for folder, legal in ((root / "scores", legal_scores), (root / "score-inputs", legal_packets)):
        observed = {path.relative_to(folder).as_posix() for path in folder.rglob("*") if path.is_file() or path.is_symlink()}
        extras = observed - legal
        if any(Path(name).name.startswith(".publish-") for name in extras):
            incomplete = True
        if any(not Path(name).name.startswith(".publish-") for name in extras):
            raise Refused("LEDGER_INVALID", "unexpected scoring artifact")
    if incomplete:
        raise Refused("LEDGER_INCOMPLETE", "unfinished publication or unlinked reply")


def verify_arm_score(root: Path, manifest: dict, manifest_sha: str, item: str, arm: str) -> dict:
    if unfinished_publication(root / "scores" / item / f"{arm}.json"):
        raise Refused("LEDGER_INCOMPLETE", "score publication")
    saved = immutable_record(root / "scores" / item / f"{arm}.json", MAX_CAPTURE)
    if (saved.get("item"), saved.get("arm"), saved.get("manifest_sha256")) != (item, arm, manifest_sha):
        raise Refused("STAGE_B_RESULT_CHANGED", "score scope")
    score = saved["score"]
    author = terminal_role(root, item, arm, "author", **author_bindings(manifest, item, arm))
    if score.get("author") != author:
        raise Refused("STAGE_B_RESULT_CHANGED", "author outcome")
    inspector = None
    if score.get("inspector_packet_sha256"):
        packet, body = read_inspector_packet(root, item, arm, score["inspector_packet_sha256"])
        if packet["row_sha256"] != score.get("row_sha256"):
            raise Refused("STAGE_B_RESULT_CHANGED", "selected row")
        inspector = terminal_role(root, item, arm, "inspector", body=body, cap=manifest["C_I"])
        if score.get("inspector") != inspector:
            raise Refused("STAGE_B_RESULT_CHANGED", "inspector outcome")
    elif Ledger(root).files(item, arm, "inspector") or score.get("inspector") is not None:
        raise Refused("STAGE_B_RESULT_CHANGED", "unbound inspector outcome")
    if author["state"] != "QUIESCENT":
        expected = combine("UNSCORED", None, author.get("code"))
    elif score.get("code") == "RECONSTRUCTION_FAILED":
        expected = combine("UNSCORED", None, "RECONSTRUCTION_FAILED")
    elif score.get("g") == "REVISE":
        expected = combine("REVISE", None)
        if inspector is not None:
            raise Refused("STAGE_B_RESULT_CHANGED", "inspected rejected G")
    elif score.get("g") == "VALID" and inspector is None and score.get("code") == "NO_RENDERED_ROW":
        expected = combine("VALID", "FAIL", "NO_RENDERED_ROW")
    elif score.get("g") == "VALID" and inspector is not None:
        if inspector["state"] == "QUIESCENT":
            verdict, code = inspector_verdict(inspector["finish_reason"], score["inspector_parse_ok"],
                                               score["inspector_verify_errors"], score["inspector_rows"])
        else:
            verdict, code = ("FAIL" if inspector["state"] == "NOT_ACCEPTED" else "UNSCORED"), inspector["code"]
        if score.get("i") != verdict:
            raise Refused("STAGE_B_RESULT_CHANGED", "inspector verdict")
        expected = combine("VALID", verdict, code)
    else:
        raise Refused("STAGE_B_RESULT_CHANGED", "score incomplete")
    if any(score.get(key) != value for key, value in expected.items()):
        raise Refused("STAGE_B_RESULT_CHANGED", "acceptance")
    return score


def verify_stage_b_result(root: Path, manifest: dict, manifest_sha: str, stage_a: dict,
                          amendment: dict | None = None) -> dict:
    stage_b = immutable_record(root / "result/stage-b.json", SCORER_FILE_LIMIT)
    selected = stage_b_selection(manifest, stage_a)
    phase1 = None
    if amendment is not None:
        phase1 = verify_phase1(root, manifest, manifest_sha, stage_a, amendment)
        if phase1["outcome"] != PHASE1_CONTINUE:
            if stage_b != futility_record(phase1):
                raise Refused("STAGE_B_RESULT_CHANGED", "futility stop")
            return stage_b
    if (stage_b.get("schema") != "forge-c/exp001-replay-stage-b/1" or stage_b.get("manifest_sha256") != manifest_sha
            or stage_b.get("stage_a_sha256") != digest(stage_a) or stage_b.get("selected") != selected
            or stage_b.get("status") != ("COMPLETE" if selected else "NOT_RUN")
            or set(stage_b.get("items", {})) != set(selected)):
        raise Refused("STAGE_B_RESULT_CHANGED", "selection")
    for item in selected:
        if set(stage_b["items"][item]) != {"control", "variant"}:
            raise Refused("STAGE_B_RESULT_CHANGED", "arm inventory")
        for arm in ("control", "variant"):
            if verify_arm_score(root, manifest, manifest_sha, item, arm) != stage_b["items"][item][arm]:
                raise Refused("STAGE_B_RESULT_CHANGED", "item score")
            # Both read the same Author reply. G is not compared: it runs twice, does not enter the futility rule, and a
            # harness failure in one run is a registered per-case outcome (`gate_differences` reports it).
            if (phase1 is not None and item in phase1["items"]
                    and phase1["items"][item][arm]["author"] != stage_b["items"][item][arm]["author"]):
                raise Refused("STAGE_B_RESULT_CHANGED", "phase 1 author")
    return stage_b


def summarize_experiment(manifest: dict, stage_a: dict, selected: list[str], items: dict, *, ledger_complete: bool) -> dict:
    """Compute all observed endpoints even when the registered decision stops early."""
    if set(items) - set(selected):
        raise Refused("RESULT_ACCOUNTING_INVALID", "unexpected sampled items")
    pairs, token_ratios, time_ratios = [], [], []
    reconstructed = unscored = 0
    truncated_pairs = {"control_only": 0, "variant_only": 0, "both": 0}
    truncation = {arm: {"author": 0, "inspector": 0, "author_replies": 0, "findings": 0} for arm in ("control", "variant")}
    accepted = {"control": 0, "variant": 0}
    for item in selected:
        row = items.get(item, {})
        if set(row) - {"control", "variant"}:
            raise Refused("RESULT_ACCOUNTING_INVALID", "unexpected arm")
        arms = [row.get(arm, {}) for arm in ("control", "variant")]
        if any(arm.get("reconstruction_failed") is True for arm in arms):
            reconstructed += 1
        elif all(type(arm.get("accepted")) is bool for arm in arms):
            pairs.append(tuple(arm["accepted"] for arm in arms))
        else:
            unscored += 1
        authors = [arm.get("author", {}) for arm in arms]
        truncated = tuple(a.get("state") == "QUIESCENT" and a.get("finish_reason") == "length" for a in authors)
        if any(truncated):
            truncated_pairs[{(True, False): "control_only", (False, True): "variant_only", (True, True): "both"}[truncated]] += 1
        for name, arm, author in zip(("control", "variant"), arms, authors, strict=True):
            if arm.get("accepted") is True:
                accepted[name] += 1
            if author.get("state") == "QUIESCENT":
                truncation[name]["author_replies"] += 1
                truncation[name]["author"] += author.get("finish_reason") == "length"
                if type(author.get("output_tokens")) is not int or author["output_tokens"] < 0:
                    ledger_complete = False
            inspector = arm.get("inspector") or {}
            if inspector.get("state") == "QUIESCENT":
                truncation[name]["inspector"] += inspector.get("finish_reason") == "length"
                if type(inspector.get("output_tokens")) is not int:
                    ledger_complete = False
            truncation[name]["findings"] += sum(row.get("status") == "FINDING" for row in arm.get("inspector_rows", [])
                                                if isinstance(row, dict))
        if all(a.get("state") == "QUIESCENT" and a.get("finish_reason") == "stop" for a in authors):
            if all(type(a.get("output_tokens")) is int and a["output_tokens"] > 0 for a in authors):
                token_ratios.append(math.log(authors[1]["output_tokens"] / authors[0]["output_tokens"]))
            else:
                ledger_complete = False
            if all(type(a.get("total_ms")) in (int, float) and a["total_ms"] > 0 for a in authors):
                time_ratios.append(math.log(authors[1]["total_ms"] / authors[0]["total_ms"]))
    if len(pairs) + reconstructed + unscored != len(selected):
        raise Refused("RESULT_ACCOUNTING_INVALID", "pair counts")
    et = t_interval(token_ratios) if len(token_ratios) >= 2 else None
    ew = t_interval(time_ratios) if len(time_ratios) >= 2 else None
    a, b, c, d = (sum(pair == cell for pair in pairs) for cell in ((True, True), (True, False), (False, True), (False, False)))
    control = truncation["control"]
    control_truncation = control["author"] / control["author_replies"] if control["author_replies"] else 0.0
    verdict = decide(sampled=len(selected), unscored=unscored, reconstruction_failed=reconstructed,
                     control_truncation_a=stage_a.get("control_truncation") if stage_a.get("status") != "STAGE_A_REDUCED" else None,
                     control_truncation_b=control_truncation, aa_interval=stage_a.get("aa_interval"), et=et,
                     pairs=pairs, ledger_complete=ledger_complete)
    return {**verdict, "sampled": len(selected), "scored_pairs": len(pairs), "unscored_pairs": unscored,
            "reconstruction_failed_pairs": reconstructed, "ledger_complete": ledger_complete, "et": et,
            "token_pairs": len(token_ratios), "ew": ew, "wall_pairs": len(time_ratios), "n_A": len(pairs),
            "a": a, "b": b, "c": c, "d": d, "mcnemar_p": mcnemar(b, c) if pairs else None,
            "newcombe": newcombe(a, b, c, d) if pairs else None, "truncation": truncation, "truncated_author_pairs": truncated_pairs,
            "control_truncation_b": control_truncation, "accepted_by_arm": accepted}


def summarize_futility(root: Path, manifest: dict, manifest_sha: str, stage_a: dict, phase1: dict, *,
                       ledger_complete: bool) -> dict:
    """A futility stop. The decision is the constant below: `decide` is never consulted for it, so no phase 1 token
    count, gate result or already recorded inspection can make it BETTER or WORSE."""
    items, uninspected = {}, 0
    for item in phase1["selected"]:
        items[item] = {}
        for arm in ("control", "variant"):
            if (root / "scores" / item / f"{arm}.json").is_file():
                items[item][arm] = verify_arm_score(root, manifest, manifest_sha, item, arm)
            else:
                row = phase1["items"][item][arm]
                if row["g"] == "VALID":
                    settled = {"accepted": None, "scored": False, "code": "INSPECTION_NOT_SCORED"}
                else:  # settled without an Inspector, exactly as `score_arm` does
                    settled = combine("REVISE" if row["g"] == "REVISE" else "UNSCORED", None, row["code"])
                items[item][arm] = {**row, **settled}
        uninspected += any(arm.get("code") == "INSPECTION_NOT_SCORED" for arm in items[item].values())
    summary = summarize_experiment(manifest, stage_a, phase1["selected"], items, ledger_complete=ledger_complete)
    keep = ("sampled", "scored_pairs", "reconstruction_failed_pairs", "ledger_complete", "et", "token_pairs", "ew",
            "wall_pairs", "n_A", "a", "b", "c", "d", "truncation", "truncated_author_pairs", "control_truncation_b",
            "accepted_by_arm")
    if summary["ledger_complete"] and summary["et"] != phase1["et"]:
        raise Refused("RESULT_ACCOUNTING_INVALID", "phase 1 interval")
    outcome = {"decision": "INCONCLUSIVE", "rule": "1e"}
    if summary["ledger_complete"]:
        outcome = {"decision": "INCONCLUSIVE", "rule": "F1", "conclusion": "NO_DEMONSTRATED_EFFICIENCY_GAIN",
                   "recommendation": "KEEP_CURRENT_INSTRUCTION"}
    return {**{key: summary[key] for key in keep}, **outcome, "items": items, "acceptance": "DESCRIPTIVE_ONLY",
            "not_assessed": ["2", "3-B1 non-inferiority", "3-B2"], "uninspected_pairs": uninspected,
            "g_valid_by_arm": {arm: sum(row[arm]["g"] == "VALID" for row in phase1["items"].values())
                               for arm in ("control", "variant")}}


def replay_accounting(root: Path, manifest: dict, selected: list[str], *, census: list[dict] | None = None) -> dict:
    """Use the existing native accounting projection after strict immutable evidence validation."""
    from .native_experiment_accounting import _role_totals
    totals = {}
    groups = {arm: (manifest["A6"] if not manifest["stage_a_reduced"] else [], ("author",))
              for arm in ("control-1", "control-2")}
    groups.update({arm: (selected, ("author", "inspector")) for arm in ("control", "variant")})
    ledger = Ledger(root, published_only=True)
    for arm, (items, roles) in groups.items():
        totals[arm] = {}
        for role in roles:
            request_rows, pending, known_ms, unknown_time, retries = [], 0, 0.0, 0, 0
            for item in items:
                if role == "author":
                    bindings = author_bindings(manifest, item, "control" if arm in ("control-1", "control-2") else arm)
                else:
                    if not ledger.files(item, arm, role):
                        continue
                    _, body = read_inspector_packet(root, item, arm)
                    bindings = {"body": body, "cap": manifest["C_I"]}
                checked = checked_role_attempts(ledger, item, arm, role, allow_pending=True, **bindings)
                for n, rows in checked.items():
                    terminal = rows.get("QUIESCENT") or rows.get("UNKNOWN") or rows.get("REFUSED")
                    if terminal is None:
                        pending += 1
                    projection = role_row(n, ledger.files(item, arm, role)[n], allow_pending=True)
                    request_rows.append(projection)
                    latest = terminal or rows.get("SENT") or rows["RESERVED"]
                    retries += latest.get("retry_of") is not None
                    elapsed = (terminal or {}).get("total_ms")
                    if projection["effect"] != "NOT_SENT":
                        if type(elapsed) in (int, float):
                            known_ms += elapsed
                        else:
                            unknown_time += 1
                    if census is not None:
                        census.append({"item": item, "arm": arm, "role": role, "n": n, "retry_of": latest.get("retry_of"),
                                       "lifetime": latest.get("lifetime"), "state": next(state for state in
                                       ("QUIESCENT", "UNKNOWN", "REFUSED", "SENT", "RESERVED") if state in rows),
                                       "elapsed_ms": elapsed, "finish_reason": latest.get("finish_reason"), **projection})
            totals[arm][role] = {**_role_totals(request_rows), "pending_attempts": pending, "retries": retries,
                                 "known_elapsed_ms": round(known_ms, 3), "unmeasured_elapsed_attempts": unknown_time}
    return totals


RETROSPECTIVE_LIMITATIONS = [
    "Fixed retrospective cohort r24/r25; r23 excluded for strict source-chain failure C5.",
    "Earlier historical population summaries and feasibility probes existed before registration; not blind or prospective.",
    "Historical capture coverage is unknown; inference applies only to surviving eligible evidence.",
    "A single pinned Inspector batch is a screen; production promotion requires separate qualification and owner authorization.",
]


STAGE_B_AMENDMENT_LIMITATIONS = [
    "Stage B was amended on 2026-12-23, after registration and after outcomes existed for the first two cases; the "
    "interim look was not part of the registered protocol.",
    "The interim rule can only stop. It adds no route to BETTER, and it lowers the chance of confirming a real saving.",
    "A futility stop means that a 10% token saving was not demonstrated in 16 cases. It is not evidence that the two "
    "instructions are equal in token use or in quality; acceptance was not assessed.",
]


def amendment_provenance(root: Path, amendment: dict, limitations: list[str]) -> dict:
    published = root / "result/stage-b-phase1.json"
    return {"limitations": [*limitations, *STAGE_B_AMENDMENT_LIMITATIONS], "stage_b_amendment": {
        **{key: amendment[key] for key in ("receipt_sha256", "decision_sha256", "protocol_sha256", "prior_code", "r_code",
                                           "phase1", "futility")},
        "phase1_sha256": sha256_file(published) if published.is_file() else None}}


def failure_provenance(root: Path) -> dict:
    record = {"schema": RESULT_SCHEMA}
    path = root / "run/retrospective-registration.json"
    if path.exists():
        registration = immutable_record(path)
        checked = approved_retrospective_registration(root, digest(registration))
        record = {"schema": RETROSPECTIVE_RESULT_SCHEMA, **retrospective_provenance(checked),
                  "limitations": RETROSPECTIVE_LIMITATIONS}
        if (root / "frozen-inputs/manifest.json").is_file():
            frozen = read_frozen_manifest(root)
            if any(frozen.get(key) != value for key, value in retrospective_provenance(checked).items()):
                raise Refused("RESULT_ACCOUNTING_INVALID", "failure provenance")
            record["population_freeze_seal"] = frozen["seal"]
        else:
            record["missing_prerequisite"] = "VALID_FROZEN_POPULATION"
    else:
        record["missing_prerequisite"] = "VALID_REGISTRATION_AND_FROZEN_POPULATION"
    try:
        amendment = approved_stage_b_amendment(root)
    except Refused:
        return {**record, "stage_b_amendment": "INVALID"}
    if amendment is not None:
        record.update(amendment_provenance(root, amendment, record.get("limitations", [])))
    return record


def terminal_launch_outcomes(root: Path) -> list[dict]:
    directory = root / "run/stage-outcomes"
    if not directory.exists():
        return []
    if directory.is_symlink() or not directory.is_dir():
        raise Refused("REPLAY_STAGE_OUTCOME_INCOMPLETE")
    records, amendment = [], None
    for sequence, path in enumerate(sorted(directory.iterdir()), start=1):
        record = immutable_record(path)
        stage = record.get("stage")
        if (stage not in MODEL_STAGES or path.name != f"{sequence:06d}-{stage}.json"
                or record.get("sequence") != sequence or record.get("schema") != "forge-c/exp001-stage-outcome/1"
                or not isinstance(record.get("outcome"), dict) or record["outcome"].get("state") not in ("COMPLETE", "INCOMPLETE")
                or not isinstance(record.get("code_commit"), str) or not re.fullmatch(r"[0-9a-f]{40}", record["code_commit"])
                or any(not isinstance(record.get(key), str) or not _HEX64.fullmatch(record[key])
                       for key in ("runtime_sha256", "profile_sha256"))):
            raise Refused("REPLAY_STAGE_OUTCOME_INCOMPLETE")
        if records and any(record[key] != records[0][key] for key in ("runtime_sha256", "profile_sha256")):
            raise Refused("REPLAY_STAGE_OUTCOME_CHANGED")
        if records and record["code_commit"] != records[0]["code_commit"]:
            # Only the approved stage B amendment continues a root on a second commit, never back again.
            amendment = amendment or approved_stage_b_amendment(root)
            if (amendment is None or stage not in AMENDED_STAGES
                    or (records[0]["code_commit"], record["code_commit"]) != (amendment["prior_code"], amendment["r_code"])):
                raise Refused("REPLAY_STAGE_OUTCOME_CHANGED")
        elif amendment is not None:
            raise Refused("REPLAY_STAGE_OUTCOME_CHANGED")
        records.append(record)
    if records and _STAGE_ACTIVE:
        code = immutable_record(root / "run/code.json")["commit"]
        repository = Path(__file__).resolve().parents[4]
        runtime = sha256_file(root / "run/compute-runtime.json")
        from ..lrtx.profile import load as load_profile

        profile = load_profile("cpu", repository / "config/factory/profiles")["_sha256"]
        if any(records[0][key] != value for key, value in (("code_commit", code), ("runtime_sha256", runtime), ("profile_sha256", profile))):
            raise Refused("REPLAY_STAGE_OUTCOME_CHANGED")
    return [record for record in records if record["stage"] != "result"]


def require_completed_stages(root: Path, stages: tuple[str, ...]) -> None:
    latest = {record["stage"]: record["outcome"]["state"] for record in terminal_launch_outcomes(root)}
    if any(latest.get(stage) != "COMPLETE" for stage in stages):
        raise Refused("REPLAY_STAGE_PREREQUISITE_INCOMPLETE")


def _result_stage(root: Path, lifetime: int | None) -> None:
    """Settle the immutable experiment evidence without loading workers or renewing a generation grant."""
    if not (root / "sample/manifest.json").is_file():
        path = root / "result/not-feasible.json"
        if path.is_file():
            result = immutable_record(path, SCORER_FILE_LIMIT)
            if result.get("schema") == RETROSPECTIVE_RESULT_SCHEMA:
                registration = approved_retrospective_registration(root, result["registration_sha256"])
                frozen = read_frozen_manifest(root)
                if (frozen["seal"] != result["population_freeze_seal"] or any(
                        result[key] != value for key, value in retrospective_provenance(registration).items())):
                    raise Refused("RESULT_ACCOUNTING_INVALID", "failure provenance")
                result = {**result, "limitations": RETROSPECTIVE_LIMITATIONS}
            if _STAGE_ACTIVE:
                require_completed_stages(root, ("m0", "seal"))
            immutable_json(root / "result/result.json", {**result, "status": "COMPLETE"})
            return
        terminal = terminal_launch_outcomes(root)
        if not terminal or terminal[-1].get("outcome", {}).get("state") == "COMPLETE":
            raise Refused("RESULT_STAGE_NOT_TERMINAL")
        immutable_json(root / "result/result.json", {**failure_provenance(root), "status": "INCOMPLETE",
                       "decision": "INCONCLUSIVE", "rule": "1e", "code": "RESULT_SAMPLE_MISSING", "launches": terminal})
        return
    manifest, manifest_sha = read_seal(root)
    amendment, phase1 = approved_stage_b_amendment(root), None
    complete = True
    missing = []
    if (root / "result/stage-a.json").is_file() and not unfinished_publication(root / "result/stage-a.json"):
        stage_a = verify_stage_a_selection(root, manifest, manifest_sha)
        selected = stage_b_selection(manifest, stage_a)
    else:
        stage_a = {"status": "INCOMPLETE", "selected": []}
        selected = []
        complete = False
        missing.append("STAGE_A_RESULT")
    try:
        check_replay_census(root, manifest, selected)
    except Refused as exc:
        if exc.code != "LEDGER_INCOMPLETE":
            raise
        complete = False
        missing.append(exc.code)
    stage_b = None
    if selected and (root / "result/stage-b.json").is_file():
        try:
            if unfinished_publication(root / "result/stage-b.json"):
                raise Refused("LEDGER_INCOMPLETE", "stage B publication")
            stage_b = verify_stage_b_result(root, manifest, manifest_sha, stage_a, amendment)
            if stage_b.get("status") == FUTILITY_STOP:
                phase1 = verify_phase1(root, manifest, manifest_sha, stage_a, amendment)
        except Refused as exc:
            if exc.code != "LEDGER_INCOMPLETE":
                raise
            complete = False
            missing.append("STAGE_B_LEDGER_INCOMPLETE")
    if phase1 is not None:
        items = {}  # `summarize_futility` builds them; the census and accounting still cover all of B24
    elif stage_b is not None:
        items = stage_b["items"]
    elif selected:
        # A terminal launch failure preserves the measured outcomes, without treating incomplete cases as passing.
        complete = False
        missing.append("STAGE_B_RESULT")
        items = {}
        for item in selected:
            items[item] = {}
            for arm in ("control", "variant"):
                if (root / "scores" / item / f"{arm}.json").is_file():
                    try:
                        items[item][arm] = verify_arm_score(root, manifest, manifest_sha, item, arm)
                        continue
                    except Refused as exc:
                        if exc.code != "LEDGER_INCOMPLETE":
                            raise
                try:
                    author = terminal_role(root, item, arm, "author", published_only=True, **author_bindings(manifest, item, arm))
                except Refused as exc:
                    if exc.code != "LEDGER_INCOMPLETE":
                        raise
                    author = {}
                inspector = {}
                packet_path = root / "score-inputs" / item / arm / "inspector.json"
                if packet_path.is_file() and not unfinished_publication(packet_path):
                    _, body = read_inspector_packet(root, item, arm)
                    try:
                        inspector = terminal_role(root, item, arm, "inspector", body=body, cap=manifest["C_I"], published_only=True)
                    except Refused as exc:
                        if exc.code != "LEDGER_INCOMPLETE":
                            raise
                items[item][arm] = {"author": author, "inspector": inspector, "accepted": None, "scored": False,
                                    "code": "STAGE_B_INCOMPLETE"}
    else:
        # A registered A/A stop is a defensible terminal experiment; B never sends.
        items = {}
        if (root / "result/stage-b.json").is_file():
            verify_stage_b_result(root, manifest, manifest_sha, stage_a)
    terminal = terminal_launch_outcomes(root)
    if missing and (not terminal or terminal[-1].get("outcome", {}).get("state") == "COMPLETE"):
        raise Refused("RESULT_STAGE_NOT_TERMINAL")
    latest = {record["stage"]: record["outcome"]["state"] for record in terminal}
    required = ("m0", "seal", "stage-a") + (("stage-b",) if selected else ())
    for stage in required:
        if latest.get(stage) != "COMPLETE":
            complete = False
            missing.append("LAUNCH_" + stage.upper().replace("-", "_"))
    if not terminal or (any(stage not in latest for stage in required) and terminal[-1]["outcome"]["state"] == "COMPLETE"):
        raise Refused("RESULT_STAGE_NOT_TERMINAL")
    census = []
    accounting = replay_accounting(root, manifest, selected, census=census)
    complete = complete and not any(role["pending_attempts"] or role["effect_unproven"]
                                    for roles in accounting.values() for role in roles.values())
    if phase1 is not None:
        summary = summarize_futility(root, manifest, manifest_sha, stage_a, phase1, ledger_complete=complete)
        items = summary.pop("items")
    else:
        summary = summarize_experiment(manifest, stage_a, selected, items, ledger_complete=complete)
    population = manifest["population"]
    exclusions = {}
    for row in population:
        if row["code"] != "ELIGIBLE":
            exclusions[row["code"]] = exclusions.get(row["code"], 0) + 1
    eligible = len(population) - sum(exclusions.values())
    if eligible != len(manifest["m0"]):
        raise Refused("RESULT_ACCOUNTING_INVALID", "population")
    efficiency = {}
    for arm in ("control", "variant"):
        roles = accounting[arm]
        # After a futility stop most cases were never inspected, so effort per accepted case has no meaning.
        accepted = summary["accepted_by_arm"][arm] if phase1 is None else None
        charged = sum(row["charged_tokens"] for row in roles.values())
        reported = sum(row["reported_tokens"] for row in roles.values())
        elapsed = sum(row["known_elapsed_ms"] for row in roles.values())
        efficiency[arm] = {"accepted_cases": accepted, "charged_tokens": charged, "reported_tokens": reported,
                           "known_elapsed_ms": elapsed, "charged_tokens_per_accepted_case": charged / accepted if accepted else None,
                           "reported_tokens_per_accepted_case": reported / accepted if accepted else None,
                           "known_elapsed_ms_per_accepted_case": elapsed / accepted if accepted else None,
                           "unmeasured_elapsed_attempts": sum(row["unmeasured_elapsed_attempts"] for row in roles.values())}
    provenance = {"schema": RESULT_SCHEMA, "t0": manifest.get("t0")}
    if manifest["schema"] == RETROSPECTIVE_SAMPLE_SCHEMA:
        provenance = {"schema": RETROSPECTIVE_RESULT_SCHEMA, **{key: manifest[key] for key in (
            "mode", "historical_cutoffs", "registration_sha256", "registration_seal", "population_freeze_seal")},
                      "limitations": RETROSPECTIVE_LIMITATIONS}
    if amendment is not None:
        provenance.update(amendment_provenance(root, amendment, provenance.get("limitations", [])))
        if stage_b is not None and phase1 is None:
            screened = verify_phase1(root, manifest, manifest_sha, stage_a, amendment)["items"]
            provenance["stage_b_amendment"]["gate_differences"] = [
                f"{item}/{arm}" for item in screened for arm in ("control", "variant")
                if any(screened[item][arm][key] != items[item][arm][key] for key in ("g", "g_issues"))]
    lifetimes = [immutable_record(path) for path in sorted((root / "ledger/lifetimes").glob("[0-9]*.json"), key=lambda p: int(p.stem))
                 if not unfinished_publication(path)]
    result = {**provenance, **summary, "status": "COMPLETE" if summary["ledger_complete"] else "INCOMPLETE",
              "manifest_sha256": manifest_sha, "population": population, "population_digest": manifest.get("population_digest"), "population_count": len(population), "eligible": eligible,
              "exclusion_counts": exclusions, "stage_a": stage_a, "selected": selected, "items": items,
              "role_totals": accounting, "attempt_census": census, "efficiency": efficiency, "lifetimes": lifetimes, "launches": terminal,
              "missing_prerequisites": missing, "gpu_transform": manifest["gpu_transform"], "qualification": "CPU screen, not production-equivalent inspection"}
    immutable_json(root / "result/result.json", result)

def result_stage(root: Path, lifetime: int | None) -> None:
    try:
        _result_stage(root, lifetime)
    except Refused as exc:
        if exc.code == "RESULT_STAGE_NOT_TERMINAL":
            raise
        try:
            provenance = failure_provenance(root)
        except (Refused, KeyError, ValueError, OSError):
            provenance = {"schema": RETROSPECTIVE_RESULT_SCHEMA if (root / "run/retrospective-registration.json").exists()
                          else RESULT_SCHEMA, "missing_prerequisite": "VALID_RESULT_PROVENANCE"}
        try:
            launches = terminal_launch_outcomes(root)
        except (Refused, OSError):
            launches = []
        immutable_json(root / "result/result.json", {**provenance, "status": "INVALID", "decision": "INCONCLUSIVE",
                       "rule": "1e", "code": exc.code, "launches": launches})
        raise StageStop("RESULT_ACCOUNTING_INVALID") from exc


STAGE_RUNNERS = {"m0": m0_stage, "seal": seal_stage, "stage-a": stage_a, "stage-b": stage_b, "result": result_stage}


PROBE_WORKER_PROMPT = "Once upon a time"


def sha256_file(path: Path) -> str:
    hasher = hashlib.sha256()
    with Path(path).open("rb") as raw:
        for chunk in iter(lambda: raw.read(1 << 20), b""):
            hasher.update(chunk)
    return hasher.hexdigest()


def probe_worker(root: Path, spec: dict, proc: Path = Path("/proc"), *, deadline_s: float = 300) -> dict:
    """Section 8.8 worker part: one CPU worker started as `ComputeWorkers` starts one (bwrap, `--unshare-pid`, the
    pinned CPU llama-server of `run/compute-runtime.json`, `--device none -ngl 0`, CUDA hidden), on loopback, with a
    tiny pinned GGUF (`spec`: gguf, sha256). It serves one 8-token completion; then every process of its tree must
    have `Cpus_allowed_list: 4-23` and hold no `/dev/nvidia*` descriptor, and it is stopped. Production is not read;
    the reference weights are not loaded."""
    import shutil
    import signal
    import socket

    import httpx

    runtime = json.loads(_read_production(Path(root) / "run/compute-runtime.json"))
    build = runtime["builds"]["cpu"]
    server = Path(build["server"]).resolve(strict=True)
    if sha256_file(server) != build["sha256"]:
        raise Refused("PROBE_WORKER_BINARY_PIN_MISMATCH")
    model = Path(spec["gguf"]).resolve(strict=True)
    with model.open("rb") as raw:
        if raw.read(4) != b"GGUF":
            raise Refused("PROBE_WORKER_GGUF_INVALID")
    if sha256_file(model) != spec["sha256"]:
        raise Refused("PROBE_WORKER_GGUF_PIN_MISMATCH")
    bwrap = shutil.which("bwrap")
    if not bwrap:
        raise Refused("PROBE_WORKER_BWRAP_MISSING")
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    argv = [bwrap, "--die-with-parent", "--unshare-pid", "--ro-bind", "/", "/", "--dev", "/dev", "--proc", "/proc",
            "--bind", str(root), str(root), "--", str(server), "--host", "127.0.0.1", "--port", str(port),
            "-m", str(model), "-np", "1", "-c", "256", "-t", "2", "-tb", "2", "--no-webui", "--offline",
            "--device", "none", "-ngl", "0", "--no-kv-offload"]
    env = {"PATH": os.defpath, "HOME": str(root), "LC_ALL": "C.UTF-8", "OMP_NUM_THREADS": "1",
           "CUDA_VISIBLE_DEVICES": "-1", "NVIDIA_VISIBLE_DEVICES": "void"}
    log = Path(root) / "logs/probe-worker.log"
    log.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    started = time.monotonic()
    with log.open("ab", buffering=0) as out:
        worker = subprocess.Popen(argv, env=env, stdin=subprocess.DEVNULL, stdout=out, stderr=out,
                                  start_new_session=True)
    record = {"gguf": {"name": model.name, "sha256": spec["sha256"], "bytes": model.stat().st_size},
              "binary": {"revision": build.get("revision"), "sha256": build["sha256"]}, "port": port,
              "argv_flags": [part for part in argv[argv.index("--") + 2:] if part.startswith("-")]}
    try:
        url = f"http://127.0.0.1:{port}"
        while True:
            if worker.poll() is not None:
                raise Refused("PROBE_WORKER_START_FAILED", str(worker.returncode))
            if time.monotonic() - started > deadline_s:
                raise Refused("PROBE_WORKER_START_TIMEOUT")
            try:
                if httpx.get(url + "/health", timeout=5).status_code == 200:
                    break
            except httpx.HTTPError:
                pass
            time.sleep(0.5)
        record["load_ms"] = round((time.monotonic() - started) * 1000, 1)
        answer = httpx.post(url + "/completion", timeout=120, json={
            "prompt": PROBE_WORKER_PROMPT, "n_predict": 8, "temperature": 0, "seed": 1}).raise_for_status().json()
        record["completion"] = {"tokens_predicted": answer.get("tokens_predicted"),
                                "content_sha256": hashlib.sha256(str(answer.get("content", "")).encode()).hexdigest()}
        tree = affinity_guard([worker.pid], proc)  # raises CPU_CONFINEMENT_VIOLATED
        nvidia_fd_guard([worker.pid], proc)  # raises GPU_DEVICE_OPEN
        record["tree"] = []
        for pid in tree:
            status = (proc / str(pid) / "status").read_text()
            record["tree"].append({
                "comm": (proc / str(pid) / "comm").read_text().strip(),
                "cpus_allowed_list": re.search(r"(?m)^Cpus_allowed_list:\s*(\S+)$", status)[1],
                "netns": os.readlink(proc / str(pid) / "ns/net"),
                "nvidia_fds": sum(1 for fd in (proc / str(pid) / "fd").glob("*")
                                  if os.readlink(fd).startswith("/dev/nvidia"))})
        record["state"] = "PASS"
    finally:
        try:
            os.killpg(worker.pid, signal.SIGTERM)
            worker.wait(timeout=20)
        except ProcessLookupError:
            pass
        except subprocess.TimeoutExpired:
            os.killpg(worker.pid, signal.SIGKILL)
            worker.wait(timeout=10)
        record["stopped_returncode"] = worker.returncode
    return record


def probe(root: Path, lifetime: int | None, checkout=None) -> dict:
    """B7 (section 8.8, host integration): the model-free `probe` stage. It is not a model stage and is not gated:
    it reads no production record and sends no replay request. Inside the launcher's instance it runs the
    driver's first action, `_checkout(REPO_ROOT, R_code)` (B3), then records its own `Cpus_allowed_list` (EXP-D21)
    and network namespace in `ROOT/run/probe/<lifetime>.json` (mode 0400). With `run/probe-worker.json` (a tiny
    pinned GGUF) it also runs one CPU worker there (`probe_worker`)."""
    commit = driver_checkout(root, checkout)
    status = Path("/proc/self/status").read_text()
    cpus = next((line.split(":", 1)[1].strip() for line in status.splitlines()
                 if line.startswith("Cpus_allowed_list:")), None)
    record = {"commit": commit, "cpus_allowed_list": cpus, "netns": os.readlink("/proc/self/ns/net"),
              "pid": os.getpid(), "python": sys.executable, "cuda_visible_devices": os.environ.get("CUDA_VISIBLE_DEVICES"),
              "workers": "NOT_RUN"}
    spec_path = root / "run/probe-worker.json"
    if spec_path.is_file():  # section 8.8 worker part, when the launcher was given a tiny pinned GGUF
        record["workers"] = probe_worker(root, json.loads(_read_production(spec_path)))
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
    # The checkout comes first (B3), then the reviewed stage gate and private venue check. The real stages
    # preserve the independently constrained CPU profile, sample and per-send authority.
    global _STAGE_ACTIVE
    _STAGE_ACTIVE = True
    try:
        root = args.root.resolve()
        commit = driver_checkout(root, checkout)
        stage_gate(args.stage)
        if checkout is None:
            from .exp001_replay_launcher import preconditions
            code = root / "code"
            if Path(__file__).resolve().parents[4] != code or preconditions(root, code)["code_commit"] != commit:
                raise Refused("REPLAY_DRIVER_VENUE_CHANGED")
        body = STAGE_RUNNERS.get(args.stage)
        if body is None:
            raise Refused("EXP001_STAGE_NOT_IMPLEMENTED", args.stage)
    except Refused as exc:
        _STAGE_ACTIVE = False
        raise SystemExit(f"{exc.code}:{args.stage}") from None
    # D1/D4: `run_stage` keeps `_STAGE_ACTIVE` for the whole body and maps RetireLifetime/StageStop to exit codes
    return run_stage(args.stage, args.root.resolve(), args.lifetime, body)


if __name__ == "__main__":
    sys.exit(main())
