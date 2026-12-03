"""Resume the existing managed owner stack after watchdog-proven retirement."""

from __future__ import annotations

import argparse
import json
import os
import runpy
import sqlite3
import stat
from contextlib import closing
from pathlib import Path

from ..common import state_dir
from .durable import Refused, digest, strict_json
from .operations import Intent, operational_authorized


def retired_provider(root: Path) -> str | None:
    """Return a restart trigger for this line's currently recorded, proven-quiet provider."""
    from ..lrtx import provider_process, stack

    record = root / "run/services.json"
    if not record.is_file() or record.is_symlink():
        return None
    with record.open("rb") as stream:
        services = strict_json(stream.read(65537), 65536)
    if not isinstance(services, dict):
        raise Refused("PROVIDER_PROJECTION_INVALID")
    instance = services.get("serving_instance")
    if not instance or not provider_process.quiet(instance):
        return None
    current = stack.serving_instance({"root": root, "profile": {"id": instance["profile"], "_sha256": instance["profile_sha256"]}})
    if current != instance:
        return None
    identity = digest(current)
    path = root / "state/supervisor/line-queue.sqlite3"
    if not path.is_file() or path.is_symlink():
        return None
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=1)) as c:
        proofs = c.execute(
            "SELECT e.record,e.sha256,x.record FROM afo_execution_evidence e"
            " JOIN afo_execution_liveness x ON x.job_id=e.job_id WHERE e.kind=? LIMIT 2",
            ("PROVIDER_QUIESCENCE:" + identity,),
        ).fetchall()
    if len(proofs) != 1:
        return None
    raw, receipt_hash, execution_raw = proofs[0]
    proof = strict_json(raw.encode(), 65536)
    execution = strict_json(execution_raw.encode(), 65536)
    if (digest(proof) == receipt_hash and proof.get("instance_sha256") == identity
            and proof.get("kind") in ("PROVIDER_PRIVATE_PID_NAMESPACE_ENDED", "PROVIDER_PREVIOUS_BOOT_QUIESCENT")
            and execution.get("resource_lease") == "RELEASED" and execution.get("execution_liveness") == "QUIESCENT"):
        return identity
    return None


def restore(deploy, store, intent, root, *, observe=retired_provider):
    """Use the installed deployer's bounded recovery path after the line has drained."""
    from .owner_profile_bootstrap import quiet_ledger

    instance = observe(root)
    if not instance:
        return {"code": "NO_PROVIDER_RESTORE_PENDING"}
    if intent.read()["mode"] != "RUNNING" or deploy["owner_intent_mode"]() != "RUNNING":
        return {"code": "PROVIDER_RESTORE_INTENT_FENCED"}
    if any(deploy[key].exists() for key in ("LOCK", "LATCH", "WINDOW")):
        return {"code": "PROVIDER_RESTORE_WAITING_FOR_DEPLOYER"}
    state = deploy["load_state"]()
    live = state["live"]
    line = deploy["line"]()
    if line["paused"] != "0" or deploy["busy"](line):
        return {"code": "PROVIDER_RESTORE_WAITING_FOR_QUIET_LINE"}
    with store.tx() as c:
        quiet_ledger(c)
    current = deploy["live_identity"](live["commit"])
    if not deploy["observer_active"]() or any(current.get(key) != live.get(key) for key in ("pid", "inv", "ref", "guard")):
        return {"code": "PROVIDER_RESTORE_IDENTITY_CHANGED"}
    if observe(root) != instance or intent.read()["mode"] != "RUNNING":
        return {"code": "PROVIDER_RESTORE_SCOPE_CHANGED"}
    return {"code": "PROVIDER_RESTORE_ATTEMPTED", "result": deploy["recover"](state)}


def main(argv=None):
    from .host import preflight
    from .queue import Store

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--intent", required=True, type=Path)
    parser.add_argument("--deployer", required=True, type=Path)
    args = parser.parse_args(argv)
    try:
        intent = Intent(args.intent)
        root = state_dir().parent
        if not args.intent.is_absolute() or not preflight()["ok"] or not operational_authorized("restart_local_stack"):
            raise Refused("PROVIDER_RESTORE_NOT_PREAUTHORIZED")
        if not retired_provider(root):
            return 0
        script = args.deployer
        parent = script.parent.lstat()
        if (not script.is_absolute() or not stat.S_ISDIR(parent.st_mode) or parent.st_uid != os.getuid()
                or parent.st_mode & 0o077 or script.is_symlink() or not script.is_file()
                or script.stat().st_uid != os.getuid()):
            raise Refused("OWNER_DEPLOYER_NOT_IN_PRIVATE_DIRECTORY")
        deploy = runpy.run_path(str(script))
        store = Store(state_dir() / "supervisor/line-queue.sqlite3", must_exist=True)
        if Path(deploy["QUEUE"]).resolve() != store.path.resolve():
            raise Refused("OWNER_DEPLOYER_QUEUE_MISMATCH")
        result = restore(deploy, store, intent, root)
    except (OSError, sqlite3.Error, ValueError, RuntimeError) as exc:
        result = {"code": "PROVIDER_RESTORE_DEFERRED", "reason": getattr(exc, "code", type(exc).__name__)}
    print(json.dumps(result), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
