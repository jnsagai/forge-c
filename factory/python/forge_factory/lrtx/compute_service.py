"""Start the existing durable gateway with the signed, managed CPU worker runtime."""

from __future__ import annotations

import argparse
import os
from pathlib import Path

from ..afo.durable import Refused
from ..afo.fault_observer import bound_json
from . import profile, stack
from .admission import Admission
from .compute_profile import LocalComputeRuntime
from .compute_workers import ComputeWorkers


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--runtime", type=Path, required=True)
    parser.add_argument("--sha256", required=True)
    args = parser.parse_args(argv)
    root = args.root.resolve()
    runtime_path = args.runtime
    selected = profile.load("cpu")
    if (not stack.managed_serving() or os.environ.get("FORGE_AFO_QUEUE_SCOPE") != "line-local"
            or os.environ.get("FORGE_OPERATIONS_PROFILE") != "cpu"
            or stack.settings("cpu")["root"].resolve() != root
            or Path(os.environ.get("FORGE_STATE_DIR", "/")).resolve() != root / "state"
            or runtime_path != root / "run/compute-runtime.json" or runtime_path.is_symlink()
            or runtime_path.stat().st_uid != os.getuid() or runtime_path.stat().st_mode & 0o222):
        raise Refused("COMPUTE_SIGNED_PRIVATE_RUNTIME_REQUIRED")
    runtime = LocalComputeRuntime.model_validate(bound_json({"path": str(runtime_path), "sha256": args.sha256}))
    workers = ComputeWorkers(selected, runtime, root, runtime_sha256=args.sha256)
    from ..llm_gateway import create_app
    import uvicorn

    app = create_app(upstream="http://127.0.0.1:1/v1", meter_path=root / "state/llm-gateway/usage.jsonl",
                     admission=Admission(**selected["admission"]), managed_compute=workers,
                     request_timeout_s=workers.settings.job_deadline_s)
    uvicorn.run(app, host="127.0.0.1", port=workers.settings.gateway_port, log_level="warning", access_log=False)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
