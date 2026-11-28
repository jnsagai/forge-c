"""Scoped CAPA assessments over independently executed frozen successor replays."""
from __future__ import annotations

import fcntl
import json
import re
import subprocess
from pathlib import Path

from ..common import canonical_json, sha256_bytes, utc_now
from . import observe, reproduce

REV = re.compile(r"[0-9a-f]{40}")


def _inputs(workspace, exposure):
    ctx = observe.attempt_context(workspace) if workspace is not None else None
    if (not ctx or ctx["attempt_id"] != exposure["attempt_id"]
            or ctx["factory_revision"].get("commit") != exposure["revision"]
            or ctx["input_sha256"] is None or ctx["input_sha256"] != exposure.get("input_sha256")):
        return None
    data = {}
    total = 0
    for entry in ctx["inputs"]:
        name = entry["path"]
        path = workspace / name
        if Path(name).is_absolute() or path.resolve() != path or workspace not in path.parents or not path.is_file():
            return None
        total += path.stat().st_size
        if total > 32 * 1024 * 1024:
            return None
        content = path.read_bytes()
        if sha256_bytes(content) != entry["sha256"]:
            return None
        data[name] = content
    return data


def assess(reg, rec, observation, exposure, *, manifests, workspaces, repo, fix):
    """Append a dated assessment. Only a checked runner receipt can assert presence or absence."""
    cid, rid = rec["capa_id"], rec.get("reproducer_id")
    candidate = observation.get("gate_cause") or {}
    origins = [o["gate_cause"] for o in reg.s.observations(obs_ids=rec["incident_ids"]) if o.get("gate_cause")]
    rep = manifests.get(rid) or {}
    origin = next((o for o in origins if o.get("revision") == rep.get("baseline_revision")), {})
    revision = exposure.get("revision")
    key = {
        "capa_id": cid, "observation": observation["obs_id"], "fix_revision": fix,
        "revision": revision, "input_sha256": exposure.get("input_sha256"),
        "reproducer_id": rid, "reproducer_sha256": rep.get("sha256"),
        "origin": origin.get("occurrence_id"), "successor": candidate.get("occurrence_id"),
    }
    aid = sha256_bytes(canonical_json(key))
    lock = reg.s.path.parent / "recurrence-locks" / aid
    lock.parent.mkdir(parents=True, exist_ok=True)
    with lock.open("a") as stream:
        fcntl.flock(stream, fcntl.LOCK_EX)
        previous = [row for row in map(json.loads, reg.links(cid, "SUCCESSOR_REPLAY")) if row["id"] == aid]
        if previous and previous[-1]["verdict"] != "INCONCLUSIVE":
            return previous[-1]
        verdict, reason, run_id = "INCONCLUSIVE", "UNBOUND_SCOPE", None
        if (origin.get("revision") and candidate.get("revision") == revision
                and exposure.get("revision_basis") == "recorded_at_launch" and REV.fullmatch(revision or "")
                and all(origin.get(k) == candidate.get(k) for k in ("target", "target_core", "phase"))
                and origin.get("input_sha256") and origin["input_sha256"] == rep.get("replay_input_sha256")
                and exposure.get("input_sha256") == origin["input_sha256"]):
            try:
                data = _inputs(workspaces.get(exposure["attempt_id"]), exposure)
                if data is not None:
                    with reproduce.WorktreePool(repo) as pool:
                        run = reproduce.run(reg.s, reg.p, rid, revision, "SUCCESSOR_REPLAY", pool, manifests,
                                            replay_inputs=data)
                    run_id = run["run_id"]
                    observed = (run["verdict"], run["exit_code"])
                    if run["revision"] == revision and observed in (("SYMPTOM_PRESENT", 1), ("SYMPTOM_ABSENT", 0)):
                        verdict, reason = run["verdict"], "INDEPENDENT_REPLAY"
                    else:
                        reason = "REPLAY_INCONCLUSIVE"
                else:
                    reason = "SEALED_INPUT_UNAVAILABLE"
            except (OSError, KeyError, ValueError, RuntimeError, subprocess.SubprocessError):
                reason = "REPLAY_UNAVAILABLE"
        if previous and verdict == "INCONCLUSIVE" and previous[-1]["reason"] == reason:
            return previous[-1]
        result = {**key, "id": aid, "at": utc_now(), "verdict": verdict, "reason": reason, "run_id": run_id}
        reg.link(cid, "SUCCESSOR_REPLAY", canonical_json(result).decode())
        return result
