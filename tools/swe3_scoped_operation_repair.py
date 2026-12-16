"""Apply a qualified author repair to one deferred SWE.3 operation in its existing work order."""

import argparse
import fcntl
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

from swe3_qualification_admission import checked_source, qualified_capa, runtime_changes

from forge_factory.common import REPO_ROOT, sha256_file
from forge_factory.lrtx.swe3_handoff import review_profile
from forge_factory.lrtx import structured, swe3_design as design, swe3_phase as phase, swe3_tasks as tasks
from forge_factory.lrtx.swe3_order import load_order
from forge_factory.lrtx.swe3_sources import open_sources
from forge_factory.lrtx.swe3_task_recovery import DraftRecovery
from forge_factory.lrtx.swe3_workproducts import operation_items


def checked_json(path):
    value = tasks.read(path)
    if path.is_symlink() or value.get("sha256") != tasks.identity({key: record for key, record in value.items() if key != "sha256"}):
        raise ValueError(f"SWE3_SCOPED_REPAIR_EVIDENCE_CHANGED:{path.name}")
    return value


def active_order(lane, detail, order, intent):
    workspace = detail.parent / "workspace"
    worker = lane / "worker"
    command = max((worker / "commands").glob("*.json"))
    issued = tasks.read(command)
    dispatched = tasks.read(worker / "done" / command.name)
    database = worker / "fabro/storage/db/fabro.sqlite3"
    with sqlite3.connect(database.as_uri() + "?mode=ro", uri=True) as db:
        native = db.execute("SELECT status FROM runs WHERE id=?", (intent["native"],)).fetchone()
    eligible = native == ("running",) or (native == ("paused",) and intent.get("checkpoint_slot") == intent["native"])
    return (eligible and order["work_order"] == issued["work_order"] and issued["source"] == intent["previous_source"]
            and intent["native"] == dispatched["fabro_run_id"] == (workspace / ".forge-run/fabro_run_id").read_text().strip()
            and not any((detail / terminal).exists() for terminal in ("offline_gap.json", "offline_review.json")))


class ScopedAuthor(tasks.TaskRunner):
    def __init__(self, workspace, draft, order, intent):
        super().__init__(workspace, draft, order["profile"], order["criteria_sha256"])
        if self.profile["_sha256"] != order["profile_sha256"] or self.roles != order["roles"]:
            raise ValueError("SWE3_SCOPED_REPAIR_PROFILE_CHANGED")
        additional = intent.get("additional_answers", {})
        if not isinstance(additional, dict) or intent["task"] in additional:
            raise ValueError("SWE3_SCOPED_REPAIR_ANSWER_SCOPE_INVALID")
        self.answers = {intent["task"]: intent["answer"], **additional}
        self.corrected = {}

    def perform(self, role, task, instructions, sources, schema, verify, **kwargs):
        if role != "author":
            raise ValueError("SWE3_SCOPED_REPAIR_AUTHOR_ONLY")
        if task not in self.answers:
            return super().perform(role, task, instructions, sources, schema, verify, **kwargs)
        expected = self.answers[task]
        if structured.validate(expected, schema) or verify(expected):
            raise ValueError("SWE3_SCOPED_REPAIR_QUALIFIED_ANSWER_REJECTED")
        self.corrected[task] = super().perform(
            role, task + "-qualified-repair",
            "Confirm each supplied source-backed field in the assigned correction. Preserve every other field and operation.",
            [*sources, tasks.source("verified-scoped-repair", expected)],
            tasks.obj(**{field: {"enum": [value]} for field, value in expected.items()}),
            lambda answer: verify(answer) if answer == expected else ["SWE3_SCOPED_REPAIR_CHANGED_QUALIFIED_FIELDS"],
            **kwargs,
        )
        return self.corrected[task]


def copy_operation_roles(origin, destination, operation):
    for folder in ("tasks", "unverified-tasks"):
        mark = "receipt_sha256" if folder == "tasks" else "proposal_sha256"
        for path in (origin / folder).glob("*/*.json"):
            if (not re.search(rf"(?:^|-){re.escape(operation)}(?:$|-\d+(?:-qualified-repair)?$)", path.parent.name)
                    or not re.fullmatch(r"[a-f0-9]{64}", path.stem)):
                continue
            if tasks.checked_receipt(path, path.stem, seal=mark):
                target = destination / path.relative_to(origin)
                target.parent.mkdir(parents=True, exist_ok=True)
                if target.exists():
                    if target.is_symlink() or target.read_bytes() != path.read_bytes():
                        raise ValueError(f"SWE3_SCOPED_REPAIR_RECEIPT_REBOUND:{target.name}")
                else:
                    shutil.copyfile(path, target)


def publish_repair(detail, draft, order, checkpoint_scope, result, correction, intent, *, additional_corrections=None):
    """Publish the same operation checkpoint that the normal stage reads, using append-only receipt writes."""
    for path in sorted((draft / "tasks").glob("*/*.json")):
        if not re.fullmatch(r"[a-f0-9]{64}", path.stem):
            continue
        if not tasks.checked_receipt(path, path.stem):
            raise ValueError("SWE3_SCOPED_REPAIR_INVALID_RECEIPT")
        target = detail / path.relative_to(draft)
        target.parent.mkdir(parents=True, exist_ok=True)
        try:
            os.link(path, target)
        except FileExistsError:
            if target.is_symlink() or target.read_bytes() != path.read_bytes():
                raise ValueError(f"SWE3_SCOPED_REPAIR_WOULD_REPLACE_RECEIPT:{target.name}")

    proof = {"order": order["order_sha256"], "request": intent["request"], "scope": intent["scope"],
             "capa": intent["capa"], "runtime": intent["source"], "intent": intent["sha256"],
             "native": intent["native"], "receipt": result["receipt_sha256"], "correction": correction["receipt_sha256"]}
    if "revalidated_item" in intent:
        proof["revalidated_item"] = intent["revalidated_item"]["item_sha256"]
    if additional_corrections:
        proof["corrections"] = {task: receipt["receipt_sha256"] for task, receipt in additional_corrections.items()}
    tasks.save(detail / "draft-recovery" / intent["key"] / "qualified-operation.json", {**proof, "sha256": tasks.identity(proof)})
    assert phase.checkpoint(detail, order, checkpoint_scope, "operation-specifications", lambda: result) == result
    return proof


def revalidated_author_receipt(draft, order, bundle, operation, intent, result):
    """Revalidate the same role-authored item when the correction changes only its validator."""
    proof = intent["revalidated_item"]
    ordinal = re.fullmatch(r"correct-uspec-references-" + re.escape(operation) + r"-([1-9][0-9]*)", intent["task"])
    key = proof.get("proposal_key", "")
    if not ordinal or not re.fullmatch(r"[a-f0-9]{64}", key) or intent["answer"] or intent.get("additional_answers"):
        raise ValueError("SWE3_SCOPED_REPAIR_REVALIDATION_SCOPE_INVALID")
    task = f"propose-uspec-{operation}"
    receipt = tasks.checked_receipt(draft / "tasks" / task / (key + ".json"), key)
    if (
        not receipt or receipt["task"] != task or receipt["role"] != "swe3-author"
        or receipt["model"] != order["roles"]["author"]
        or receipt["receipt_sha256"] != proof.get("proposal_receipt")
        or result.get("authored_receipt") != receipt["receipt_sha256"]
    ):
        raise ValueError("SWE3_SCOPED_REPAIR_REVALIDATION_AUTHOR_UNBOUND")
    material = design.operation_sources(bundle, operation)
    source = material["code"]
    index = int(ordinal[1]) - 1
    typed = receipt["answer"]["items"]
    if index >= len(typed) or any(source.get(field) != proof.get(field) for field in ("path", "locator", "sha256")):
        raise ValueError("SWE3_SCOPED_REPAIR_REVALIDATION_SOURCE_CHANGED")
    item = design.spec_item(operation, typed[index], source)
    candidate = item
    scenario = material.get("scenario", {}).get("element")
    if item not in result["answer"]["items"] and scenario and not item["requirements"] and design.derived_trace_issues(item, scenario):
        authority = item["authority"].rstrip()
        separator = " " if authority.endswith(".") else ". "
        candidate = {**item, "authority": f"{authority}{separator}Approved architecture scenario {scenario}."}
    if (
        tasks.identity(item) != proof.get("item_sha256") or result["answer"]["items"].count(candidate) != 1
        or design.specification_authority_issues(bundle, operation, candidate, source)
        or design.specification_behavior_issues(bundle, operation, candidate, source)
    ):
        raise ValueError("SWE3_SCOPED_REPAIR_REVALIDATED_ITEM_CHANGED")
    return receipt


def authorize_runtime(lane, detail, order, intent, auditor_root):
    auditor = auditor_root / "factory/python/forge_factory/reliability/protect.py"
    admission = Path(__file__).with_name("swe3_qualification_admission.py")
    if any(intent[key] != sha256_file(path) for key, path in
           (("executor", Path(__file__)), ("admission", admission), ("auditor", auditor))):
        raise ValueError("SWE3_SCOPED_REPAIR_CONTROLLER_CHANGED")
    if (intent["order"] != order["order_sha256"] or intent["scope"]["stage"] != "specification"
            or not active_order(lane, detail, order, intent)):
        raise ValueError("SWE3_SCOPED_REPAIR_ORDER_NOT_ACTIVE")
    if review_profile()["sha256"] != order["criteria_sha256"]:
        raise ValueError("SWE3_SCOPED_REPAIR_CRITERIA_CHANGED")
    selected = checked_source(lane, intent["source"])
    previous_source = checked_source(lane, intent["previous_source"])
    if REPO_ROOT != selected or not runtime_changes(lane, previous_source, selected, auditor_root=auditor_root):
        raise ValueError("SWE3_SCOPED_REPAIR_RUNTIME_UNBOUND")
    if not qualified_capa(detail.parent.parent, order["work_order"], intent["capa"], intent["revision"],
                          intent["source"], "sha256:" + intent["sha256"]):
        raise ValueError("SWE3_SCOPED_REPAIR_CAPA_UNQUALIFIED")


def repair(lane, detail, intent, auditor_root):
    order = load_order(detail)
    workspace = detail.parent / "workspace"
    scope = intent["scope"]
    operation = scope["operation"]
    authorize_runtime(lane, detail, order, intent, auditor_root)
    if not re.fullmatch(r"[a-f0-9]{64}", intent["key"]):
        raise ValueError("SWE3_SCOPED_REPAIR_KEY_INVALID")
    directory = detail / "draft-recovery" / intent["key"]
    with (directory / "maintenance.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        request = checked_json(directory / "request.json")
        if (request["sha256"] != intent["request"] or request["scope"] != scope or request["task"] != intent["task"]
                or request["state"] != "NEEDS_VERIFIED_REPAIR" or request["order"] != order["order_sha256"]):
            raise ValueError("SWE3_SCOPED_REPAIR_REQUEST_CHANGED")
        unit, = [unit for unit in order["units"] if unit["id"] == scope["unit"]]
        row, = [row for row in unit["operations"] if row["operation"] == operation]
        name = f"{unit['id']}-{operation}"
        if (detail / "stages" / f"unit-{name}-operation-specifications.json").exists():
            result = phase.checkpoint(detail, order, name, "operation-specifications")
            proof = checked_json(directory / "qualified-operation.json")
            if proof["receipt"] != result["receipt_sha256"] or proof["intent"] != intent["sha256"]:
                raise ValueError("SWE3_SCOPED_REPAIR_EXISTING_CHECKPOINT")
            consumed = ((name, "independent-specification-review"), (unit["id"], "specification-review"))
            for checked_scope, checked_stage in consumed:
                if (detail / "stages" / f"unit-{checked_scope}-{checked_stage}.json").is_file():
                    phase.checkpoint(detail, order, checked_scope, checked_stage)
                    DraftRecovery(detail, order).completed(intent["key"], proof["correction"])
                    break
            return proof
        contract = phase.checkpoint(detail, order, unit["id"], "contracts")[operation]
        bundle = open_sources(Path(order["architecture"]), Path(order["source"]))
        if bundle["handoff"]["receipt_sha256"] != order["input_receipt"]:
            raise ValueError("SWE3_SCOPED_REPAIR_INPUT_CHANGED")

        draft = directory / "qualified-attempts" / intent["sha256"]
        draft.mkdir(parents=True, exist_ok=True)
        if predecessor := intent.get("previous_attempt"):
            if not re.fullmatch(r"[a-f0-9]{64}", predecessor) or predecessor == intent["sha256"]:
                raise ValueError("SWE3_SCOPED_REPAIR_PREDECESSOR_INVALID")
            copy_operation_roles(draft.with_name(predecessor), draft, operation)
        copy_operation_roles(detail, draft, operation)
        runner = ScopedAuthor(workspace, draft, order, intent)
        previous = Path(order["previous"]) if order.get("previous") else None
        if intent["task"].startswith("amend-retained-uspec-"):
            original_unit, = [entry for entry in bundle["units"] if entry["id"] == unit["id"]]
            plans = {}
            phase.retained_unit_specifications(
                draft, bundle, unit, [row], original_unit, {operation: contract},
                phase.prior_reviewed_specifications(detail, order, unit, previous),
                {row["id"] for row in review_profile()["uspec_quality"]["individual"]}, plans,
            )
            plan = plans.get(operation)
            eligible = {f"amend-retained-uspec-{operation}-{index + 1}" for index in plan[2]} if plan else set()
            if intent["task"] not in eligible or not runner.answers.keys() <= eligible:
                raise ValueError("SWE3_SCOPED_REPAIR_INHERITED_PLAN_CHANGED")
            result = phase.repair_retained_specifications(draft, runner, bundle, unit, operation, contract, plan)
        else:
            result = design.spec_operation(runner, bundle, unit, operation, contract)
        revalidation = "revalidated_item" in intent
        if revalidation and runner.corrected:
            raise ValueError("SWE3_SCOPED_REPAIR_REVALIDATION_CHANGED_AUTHORED_FIELDS")
        if not revalidation and runner.corrected.keys() != runner.answers.keys():
            raise ValueError("SWE3_SCOPED_REPAIR_DID_NOT_EXERCISE_ASSIGNED_TASK")
        checked = next(phase.prior_reviewed_specifications(detail, order, unit, previous), None)
        if checked and operation in checked[2]:
            older_unit, = [entry for entry in bundle["units"] if entry["id"] == unit["id"]]
            older = checked[2][operation]
            result = phase.preserve_reviewed_specification_punctuation(
                draft, bundle, operation, result, operation_items(unit, row, older, older_unit), checked[3],
            )
            result = phase.preserve_specification_positions(draft, result, older)
        if not active_order(lane, detail, order, intent) or checked_json(directory / "request.json") != request:
            raise ValueError("SWE3_SCOPED_REPAIR_REQUEST_CHANGED")
        correction = (revalidated_author_receipt(draft, order, bundle, operation, intent, result) if revalidation
                      else runner.corrected.pop(intent["task"]))
        return publish_repair(detail, draft, order, name, result, correction, intent, additional_corrections=runner.corrected)


def run_at_checkpoint(lane, detail, intent_path, intent, auditor, window_config):
    """Use Fabro's safe checkpoint pause to give the repair an uncontended model slot."""
    from swe3_qualification_window import Station, native_status

    station = Station(window_config)
    run = intent["native"]
    with (station.worker / ".admission.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        order = load_order(detail)
        if (station.lane != lane or intent.get("checkpoint_slot") != run
                or tasks.read(station.marker)["phase"] != "IDLE" or native_status(lane, run) != "running"):
            raise ValueError("SWE3_SCOPED_REPAIR_SAFE_CHECKPOINT_UNAVAILABLE")
        authorize_runtime(lane, detail, order, intent, auditor)
        ScopedAuthor(detail.parent / "workspace", detail, order, intent)
        window = station.window()
        if not window or window["deadline"] < time.time() + 1800:
            raise ValueError("SWE3_SCOPED_REPAIR_WINDOW_TOO_SHORT")
        station.control("pause", run)
        print("QUALIFIED_OPERATION_AWAITING_NATIVE_CHECKPOINT", run, flush=True)
        try:
            while native_status(lane, run) == "running":
                time.sleep(5)
            if native_status(lane, run) != "paused" or not station.native_pid():
                raise ValueError("SWE3_SCOPED_REPAIR_NATIVE_CHECKPOINT_UNAVAILABLE")
            print("QUALIFIED_OPERATION_CHECKPOINT_SLOT", run, flush=True)
            subprocess.run(["nsenter", "--preserve-credentials", "--target", str(station.native_pid()), "--user", "--net",
                            sys.executable, "-B", __file__, str(lane), str(detail), str(intent_path),
                            "--auditor-root", str(auditor)], check=True, timeout=900)
        finally:
            if native_status(lane, run) == "paused":
                for retry in range(3):
                    try:
                        station.control("unpause", run)
                        print("QUALIFIED_OPERATION_RESUMED_NATIVE_RUN", run, flush=True)
                        break
                    except (ValueError, OSError, subprocess.SubprocessError):
                        if native_status(lane, run) == "running":
                            break
                        if retry == 2:
                            raise
                        time.sleep(3)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("lane", type=Path)
    cli.add_argument("detail", type=Path)
    cli.add_argument("intent", type=Path)
    cli.add_argument("--auditor-root", required=True, type=Path)
    cli.add_argument("--window-config", type=Path)
    args = cli.parse_args()
    intent = checked_json(args.intent)
    if args.window_config:
        run_at_checkpoint(args.lane.resolve(), args.detail.resolve(), args.intent.resolve(), intent,
                          args.auditor_root.resolve(), args.window_config.resolve())
        raise SystemExit(0)
    for attempt in range(1, 5):
        try:
            proof = repair(args.lane.resolve(), args.detail.resolve(), intent, args.auditor_root.resolve())
            break
        except ValueError as exc:
            if attempt == 4 or not str(exc).endswith(":CALL_REFUSED:admission_wait_timeout"):
                raise
            print("QUALIFIED_OPERATION_AWAITING_GATEWAY", attempt, flush=True)
            time.sleep(20)
    print("QUALIFIED_OPERATION_REPAIRED", proof["receipt"], flush=True)
