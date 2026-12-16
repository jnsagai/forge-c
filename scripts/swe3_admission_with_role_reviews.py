"""Apply the role review gate to the supervisor's versioned successor admission."""

import argparse
import importlib.util
import json
import runpy
import sys
from pathlib import Path


def load_gate(path):
    spec = importlib.util.spec_from_file_location("forge_factory.lrtx.improvement_pre_run", path)
    if spec is None or spec.loader is None:
        raise ValueError("Pre-run review verifier unavailable")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def bind(controller, gate, line):
    namespace = controller["tick"].__globals__
    corrected_request = namespace["corrected_request"]

    def reviewed_request(lane, orders, prior, request, rid, native=None):
        successor = corrected_request(lane, orders, prior, request, rid, native)
        if successor is None:
            return None
        binding = namespace["read"](lane / "qualified-corrections" / (prior.name + ".json"))
        try:
            evaluation = gate.check_successor(lane, line, prior.name, successor["work_order"], successor["source"],
                                               binding["capa_id"])
        except (OSError, ValueError, KeyError) as exc:
            print("AWAITING_ALL_ROLE_REVIEWS", json.dumps({"issue": type(exc).__name__}), flush=True)
            return None
        if not evaluation["eligible"]:
            print("AWAITING_ALL_ROLE_REVIEWS", json.dumps({"outstanding": evaluation["pending_roles"],
                                                          "objections": evaluation["objections"],
                                                          "comparison": evaluation.get("comparison")}), flush=True)
            return None
        return successor

    namespace["corrected_request"] = reviewed_request


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--controller", type=Path, required=True)
    parser.add_argument("--gate", type=Path, required=True)
    parser.add_argument("--line", required=True)
    parser.add_argument("lane", type=Path)
    parser.add_argument("supervisor", type=Path)
    parser.add_argument("product")
    args = parser.parse_args()
    gate = load_gate(args.gate)
    controller = runpy.run_path(str(args.controller))
    bind(controller, gate, args.line)
    print(controller["tick"](args.lane, args.supervisor, args.product))


if __name__ == "__main__":
    main()
