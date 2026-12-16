"""Revalidate independent SWE.3 checkpoints before a successor starts fresh work."""

import json
import re
import time

from . import swe3_design as design
from . import swe3_order as orders
from . import swe3_review as review
from . import swe3_tasks as tasks
from .swe3_workproducts import operation_items, operation_record


COUNTS = ("contracts", "authored", "reviewed", "approved", "findings")
AUTHOR_EVIDENCE_BINDINGS = ("input_receipt", "profile_sha256", "criteria_sha256", "roles", "module_rules_sha256")
REGISTER_REPAIR_FRONTIER = "register-repair-frontier"


def has_checkpoint(root, scope, step):
    return (root / "stages" / f"unit-{scope}-{step}.json").is_file()


def imported_item_verdicts(root, order, scope, specification, items):
    from . import swe3_phase as phase

    if not has_checkpoint(root, scope, "imported-item-verdicts"):
        return {}
    saved = phase.checkpoint(root, order, scope, "imported-item-verdicts")
    if saved["specification"] != specification["receipt_sha256"] or not saved["items"].keys() <= items.keys():
        raise ValueError(f"SWE3_IMPORTED_ITEM_VERDICTS_CHANGED:{scope}")
    return saved["items"]


def confirmed_contract_case_edit(root, ancestor, order, operation, previous, current):
    """Keep author work when the author confirmed an exact spelling change to its input contract."""
    digest = current.get("identifier_receipt", "")
    if (not root or not previous or current.get("prior_contract_receipt") != previous.get("receipt_sha256")
            or not re.fullmatch(r"[a-f0-9]{64}", digest)):
        return False
    key = previous.get("key", "")
    task = f"design-{operation}"
    if not re.fullmatch(r"[a-f0-9]{64}", key) or any(
        row.get("key") != key or row.get("task") != task or row.get("role") != "swe3-author"
        or row.get("model") != order["roles"]["author"] for row in (previous, current)
    ):
        return False
    relative = f"tasks/{task}/{key}.json"
    if (tasks.checked_receipt(ancestor / relative, key) != previous
            or tasks.checked_receipt(root / relative, key) != current):
        return False
    confirmation = f"bind-contract-identifiers-{operation}"
    for path in (root / "tasks" / confirmation).glob("*.json"):
        if not re.fullmatch(r"[a-f0-9]{64}", path.stem):
            continue
        receipt = tasks.checked_receipt(path, path.stem)
        if (not receipt or receipt["receipt_sha256"] != digest or receipt.get("task") != confirmation
                or receipt.get("role") != "swe3-author" or receipt.get("model") != order["roles"]["author"]):
            continue
        spellings = receipt["answer"].get("symbols", {})
        if not isinstance(spellings, dict) or not spellings or any(
            not isinstance(exact, str) or not design.C_IDENTIFIER.fullmatch(alias)
            or not design.C_IDENTIFIER.fullmatch(exact) or alias == exact or alias.casefold() != exact.casefold()
            for alias, exact in spellings.items()
        ):
            return False
        before = json.dumps(previous["answer"], ensure_ascii=False)
        after = json.loads(design.C_IDENTIFIER.sub(lambda token: spellings.get(token[0], token[0]), before))
        return after == current["answer"]
    return False


def author_evidence_roots(ancestors, order):
    return tuple(root for root, earlier in ancestors
                 if all(earlier.get(key) == order.get(key) for key in AUTHOR_EVIDENCE_BINDINGS))


def archived_register_repair(order, bundle, unit, operation, contract, ancestors, *, root=None):
    """Use a sealed operation as a repair baseline when a source or syntax check affects individual items."""
    from . import swe3_phase as phase

    scope = f"{unit['id']}-{operation}"
    for index, (ancestor, earlier) in enumerate(ancestors):
        if (unit not in earlier["units"] or any(earlier.get(key) != order.get(key) for key in AUTHOR_EVIDENCE_BINDINGS)
                or not has_checkpoint(ancestor, scope, "operation-specifications")):
            continue
        if has_checkpoint(ancestor, scope, "operation-contract"):
            prior_contract = phase.checkpoint(ancestor, earlier, scope, "operation-contract")
        elif has_checkpoint(ancestor, unit["id"], "contracts"):
            prior_contract = phase.checkpoint(ancestor, earlier, unit["id"], "contracts").get(operation)
        else:
            continue
        if not prior_contract or (prior_contract["answer"] != contract["answer"] and not confirmed_contract_case_edit(
                root, ancestor, order, operation, prior_contract, contract)):
            continue
        previous = phase.checkpoint(ancestor, earlier, scope, "operation-specifications")
        task, key = previous.get("task", ""), previous.get("key", "")
        if (task != f"spec-{operation}" or not re.fullmatch(r"[a-f0-9]{64}", key)
                or previous.get("role") != "swe3-author" or previous.get("model") != order["roles"]["author"]
                or tasks.checked_receipt(ancestor / "tasks" / task / (key + ".json"), key) != previous):
            continue
        material = design.operation_sources(bundle, operation)
        code = material.get("code")
        if not code:
            return None
        lineage = author_evidence_roots(ancestors[index + 1:], earlier)
        items, _ = normalize_archived_specifications(ancestor, bundle, operation, previous, code, lineage=lineage)
        contaminated = {index for index, item in enumerate(items)
                        if design.SPECIFICATION_RESPONSE_DELIMITER.search(item.get("statement", ""))}
        failures = {index: issues for index, item in enumerate(items)
                    if (issues := design.register_map_access_issues(bundle, operation, item, code)
                        + design.register_switch_scope_issues(bundle, operation, item, code)
                        + design.preservation_precondition_issues(operation, item, code)
                        + design.assertion_build_scope_issues(bundle, item, code)
                        + design.assertion_predicate_return_issues(item, code)
                        + design.outside_parameter_set_issues(bundle, operation, item)
                        + design.unsupported_pointer_obligation_issues(item)
                        + design.direct_pointer_outcome_issues(bundle, operation, item["statement"], item["oracle"]))}
        for index in sorted(contaminated):
            failures.setdefault(index, []).append(
                f"SWE3_USPEC_RESPONSE_DELIMITER:{index + 1}:remove the stray JSON delimiters after the obligation"
            )
        if not failures:
            return None
        for index, item in enumerate(items):
            issues = (design.specification_authority_issues(bundle, operation, item, code)
                      + design.specification_behavior_issues(bundle, operation, item, code)
                      + design.empty_trace_claim_issues(item, index + 1))
            if issues:
                failures[index] = list(dict.fromkeys([*failures.get(index, ()), *issues]))
        direct = {req["id"] for req in material["direct"]}
        # Check the set's structure with the delimiters removed, while keeping the original affected row for repair.
        check_items = [
            {**item, "statement": design.SPECIFICATION_RESPONSE_DELIMITER.sub("", item["statement"]).rstrip(". ") + "."}
            if index in contaminated else item for index, item in enumerate(items)
        ]
        if (len(failures) == len(items)
                or design.specification_issues(operation, direct, {"items": check_items},
                                                scenario=material.get("scenario", {}).get("element"), amended_items=())
                or design.direct_error_return_coverage_issues(operation, material["direct"], items, code)):
            return None
        return previous, items, failures
    return None


def archived_author_evidence(ancestor, operation, specification, *, lineage=()):
    """Verify the original proposal and each correction behind an assembled operation receipt."""
    proposal = specification.get("authored_receipt", "")
    corrections = specification.get("correction_receipts")
    if not isinstance(corrections, list) or not isinstance(proposal, str) or not re.fullmatch(r"[a-f0-9]{64}", proposal):
        return None
    if any(not isinstance(value, str) or not re.fullmatch(r"[a-f0-9]{64}", value) for value in corrections):
        return None
    key = {"proposal": proposal, "corrections": corrections, "items": specification["answer"]["items"]}
    if "excluded_proposals" in specification:
        key["excluded_proposals"] = specification["excluded_proposals"]
    if tasks.identity(key) != specification["key"]:
        return None
    proposal_task = f"propose-uspec-{operation}"
    scoped_task = re.compile(rf"[a-z][a-z0-9-]*-{re.escape(operation)}-\d+(?:-qualified-repair)?")
    needed = {proposal, *corrections}
    found = {}
    for root in (ancestor, *lineage):
        task_dir = root / "tasks"
        if not task_dir.is_dir() or task_dir.is_symlink():
            continue
        for folder in task_dir.iterdir():
            if folder.is_symlink() or not (folder.name == proposal_task or scoped_task.fullmatch(folder.name)):
                continue
            for path in folder.glob("*.json"):
                if not re.fullmatch(r"[a-f0-9]{64}", path.stem):
                    continue
                try:
                    receipt = tasks.checked_receipt(path, path.stem)
                except (OSError, ValueError, TypeError, KeyError):
                    continue
                if (not receipt or receipt["receipt_sha256"] not in needed or receipt.get("task") != folder.name
                        or (receipt["receipt_sha256"] == proposal) != (folder.name == proposal_task)
                        or any(receipt.get(field) != specification.get(field) for field in ("role", "model", "skill"))):
                    continue
                found[receipt["receipt_sha256"]] = (path.relative_to(root), receipt)
            if found.keys() == needed:
                return found.values()
    return None


def normalize_archived_specifications(ancestor, bundle, operation, previous, code, *, lineage=()):
    original = previous["answer"]["items"]
    templates = [design.bind_operation_template(item, operation, code) for item in original]
    items, edits = templates, {}
    for kind, bind in (("trigger_invocation", design.bind_archived_operation_trigger),
                       ("oracle_invocation", design.bind_archived_oracle_invocation),
                       ("called_return", design.bind_archived_called_return_names)):
        revised = [bind(bundle, operation, item, code) for item in items]
        changed = [index for index, (before, after) in enumerate(zip(items, revised, strict=True), 1) if before != after]
        if changed:
            edits[f"bound_{kind}_items"] = changed
        items = revised
    if edits and not archived_author_evidence(ancestor, operation, previous, lineage=lineage):
        return templates, {}
    return items, edits


def replay_authored_specifications(order, bundle, runner, unit, operation, contract, ancestors):
    """Rebuild an unfinished unit's archived author receipt using the current validators."""
    from . import swe3_phase as phase

    uid = unit["id"]
    scope = f"{uid}-{operation}"
    archived = []
    for index, (ancestor, earlier) in enumerate(ancestors):
        if (unit not in earlier["units"]
                or any(earlier.get(key) != order.get(key) for key in AUTHOR_EVIDENCE_BINDINGS)
                or not has_checkpoint(ancestor, scope, "operation-specifications")):
            continue
        if not has_checkpoint(ancestor, scope, "operation-contract"):
            continue
        prior_contract = phase.checkpoint(ancestor, earlier, scope, "operation-contract")
        if ((prior_contract["answer"] == contract["answer"] and not has_checkpoint(ancestor, uid, "specification-review"))
                or confirmed_contract_case_edit(runner.run, ancestor, order, operation, prior_contract, contract)):
            archived.append((ancestor, earlier, index, phase.checkpoint(ancestor, earlier, scope, "operation-specifications")))
    if not archived:
        return None
    try:
        rebuilt = design.spec_operation(runner, bundle, unit, operation, contract)
    except tasks.CheckpointImportMiss:
        rebuilt = None
    except ValueError as exc:
        if not str(exc).startswith("SWE3_USPEC_ASSEMBLY:"):
            raise
        rebuilt = None
    if any(rebuilt == receipt for *_, receipt in archived):
        return rebuilt

    for ancestor, earlier_order, index, previous in archived:
        earlier = previous["answer"]["items"]
        task, key = previous.get("task", ""), previous.get("key", "")
        prior_receipt_path = ancestor / "tasks" / task / (key + ".json")
        if (task != f"spec-{operation}" or not re.fullmatch(r"[a-f0-9]{64}", key)
                or previous.get("role") != "swe3-author" or previous.get("model") != order["roles"]["author"]
                or tasks.checked_receipt(prior_receipt_path, key) != previous):
            continue
        material = design.operation_sources(bundle, operation)
        code = material.get("code")
        lineage = author_evidence_roots(ancestors[index + 1:], earlier_order)
        bound, edits = normalize_archived_specifications(ancestor, bundle, operation, previous, code, lineage=lineage)
        direct = {req["id"] for req in material["direct"]}
        if ((rebuilt is not None and bound != rebuilt["answer"]["items"])
                or design.specification_issues(operation, direct, {"items": bound}, scenario=material.get("scenario", {}).get("element"))
                or design.direct_error_return_coverage_issues(operation, material["direct"], bound, code)
                or any(design.specification_authority_issues(bundle, operation, item, code)
                       or design.specification_behavior_issues(bundle, operation, item, code) for item in bound)):
            continue
        if bound == earlier:
            if rebuilt is None and (author_evidence := archived_author_evidence(ancestor, operation, previous, lineage=lineage)):
                retained = [*author_evidence, (prior_receipt_path.relative_to(ancestor), previous)]
                if any((runner.run / relative).exists()
                       and tasks.checked_receipt(runner.run / relative, receipt["key"]) != receipt
                       for relative, receipt in retained):
                    continue
                for relative, receipt in retained:
                    target = runner.run / relative
                    if not target.exists():
                        tasks.save(target, receipt)
                return previous
            continue
        evidence = {
            **edits,
            "prior_authored_specification": previous["receipt_sha256"],
            "bound_invocation_items": [i for i, (before, after) in enumerate(zip(earlier, bound, strict=True), 1)
                                       if before != after],
            "bound_source": code["path"] + "#" + code["locator"],
            "bound_source_sha256": code["sha256"],
        }
        return phase.seal_specification_revision(runner.run, previous, bound, evidence)
    return None


def import_unit(root, order, bundle, criteria, runner, unit, original, ancestors):
    from . import swe3_phase as phase

    uid = unit["id"]
    operations = unit["operations"]
    archived = set()
    for ancestor, earlier in ancestors:
        if unit not in earlier["units"]:
            continue
        if has_checkpoint(ancestor, uid, "contracts"):
            archived.update(phase.checkpoint(ancestor, earlier, uid, "contracts"))
        for row in operations:
            op = row["operation"]
            if op not in archived and has_checkpoint(ancestor, f"{uid}-{op}", "operation-contract"):
                phase.checkpoint(ancestor, earlier, f"{uid}-{op}", "operation-contract")
                archived.add(op)

    contracts = {}
    for row in operations:
        op = row["operation"]
        scope = f"{uid}-{op}"
        if op not in archived and not has_checkpoint(root, scope, "operation-contract"):
            continue
        try:
            contracts[op] = phase.checkpoint(
                root, order, scope, "operation-contract", lambda: design.design_operation(runner, bundle, unit, op),
            )
        except tasks.CheckpointImportMiss:
            continue
    if len(contracts) == len(operations):
        phase.checkpoint(root, order, uid, "contracts", lambda: contracts)
    if not contracts:
        return dict.fromkeys(COUNTS, 0)

    rows = [row for row in operations if row["operation"] in contracts]
    ready = design.inherited_reviewed_specs(root, order, bundle, contracts, runner.previous)
    pending = [row for row in rows if row["operation"] not in ready
               and not has_checkpoint(root, f"{uid}-{row['operation']}", "operation-specifications")]
    if pending:
        ready.update(phase.retained_unit_specifications(
            root, bundle, unit, pending, original, contracts,
            phase.prior_reviewed_specifications(root, order, unit, runner.previous),
            {row["id"] for row in criteria["uspec_quality"]["individual"]},
        ))
        for row in pending:
            op = row["operation"]
            if op not in ready and (rebuilt := replay_authored_specifications(
                order, bundle, runner, unit, op, contracts[op], ancestors,
            )):
                ready[op] = rebuilt

    specifications, items, reviews, partial = {}, {}, {}, {}
    for row in rows:
        op = row["operation"]
        scope = f"{uid}-{op}"
        if op not in ready and not has_checkpoint(root, scope, "operation-specifications"):
            plan = archived_register_repair(order, bundle, unit, op, contracts[op], ancestors, root=root)
            if plan:
                previous, archived_items, failures = plan
                mapped = operation_items(unit, row, {"answer": {"items": archived_items}}, original)
                clean = {key: item for index, (key, item) in enumerate(mapped.items()) if index not in failures}
                retained = review.inspect_operation_items(
                    runner, unit, op, operation_record(bundle, unit, row, contracts[op]),
                    clean, bundle, criteria, guided=True, reuse_only=True,
                )
                partial[op] = phase.checkpoint(root, order, scope, REGISTER_REPAIR_FRONTIER, lambda: {
                    "previous": previous, "archived_items": archived_items, "failures": sorted(failures.items()),
                    "items": clean, "verdicts": retained,
                })
            continue
        specifications[op] = phase.checkpoint(root, order, scope, "operation-specifications", lambda: ready[op])
        items[op] = operation_items(unit, row, specifications[op], original)
        if has_checkpoint(root, scope, "independent-specification-review"):
            reviews[op] = phase.checkpoint(root, order, scope, "independent-specification-review")
        else:
            retained = imported_item_verdicts(root, order, scope, specifications[op], items[op])
            if not retained:
                contract = operation_record(bundle, unit, row, contracts[op])
                retained = review.inspect_operation_items(
                    runner, unit, op, contract, items[op], bundle, criteria, guided=True, reuse_only=True,
                )
                if retained.keys() == items[op].keys():
                    phase.checkpoint(root, order, scope, "independent-specification-review", lambda: retained)
                elif retained:
                    phase.checkpoint(root, order, scope, "imported-item-verdicts", lambda: {
                        "specification": specifications[op]["receipt_sha256"], "items": retained,
                    })
            reviews[op] = retained

    if len(specifications) == len(operations):
        phase.checkpoint(root, order, uid, "specifications", lambda: specifications)
    judged = {spec: decisions for verdicts in reviews.values() for spec, decisions in verdicts.items()}
    for frontier in partial.values():
        judged.update(frontier["verdicts"])
    set_verdict = {}
    if len(reviews) == len(operations) and all(review.keys() == items[op].keys() for op, review in reviews.items()):
        try:
            assessment = phase.checkpoint(
                root, order, uid, "specification-review",
                lambda: {"items": judged, "set": review.inspect_specification_set(
                    runner, unit, items, bundle, criteria, guided=True, staged=True, item_verdicts=judged,
                )},
            )
            judged, set_verdict = assessment["items"], assessment["set"]
        except tasks.CheckpointImportMiss:
            pass

    return {
        "contracts": len(contracts), "authored": sum(map(len, items.values()))
        + sum(len(frontier["items"]) for frontier in partial.values()), "reviewed": len(judged),
        "approved": sum(all(check["status"] in {"PASS", "JUSTIFIED"} for check in decisions.values())
                        for decisions in judged.values()),
        "findings": sum(check["status"] == "FINDING" for decisions in [*judged.values(), set_verdict]
                        for check in decisions.values()),
    }


def import_checkpoints(root, order, bundle, criteria, runner):
    """Run the regular validators and rebind their reusable results to this order."""
    from . import swe3_phase as phase

    scope, name = "series", "successor-import"
    if not runner.previous:
        return {}
    if has_checkpoint(root, scope, name):
        phase.checkpoint(root, order, scope, name)
        return {
            unit["id"]: phase.checkpoint(root, order, unit["id"], name)
            for unit in order["units"]
        }
    ancestors = [(path, orders.load_order(path)) for path in tasks.previous_orders(root, runner.previous) if path != root]
    originals = {unit["id"]: unit for unit in bundle["units"]}
    counts = dict.fromkeys(COUNTS, 0)
    imported_units = {}
    batch = tasks.NATIVE_BATCH.get()
    with tasks.importing_checkpoints():
        for unit in order["units"]:
            uid = unit["id"]
            if batch and time.monotonic() >= batch.deadline and not has_checkpoint(root, uid, name):
                raise tasks.ContinueStage(phase.identity({"order": order["order_sha256"], "imported": counts}))
            imported = phase.checkpoint(
                root, order, uid, name, lambda: import_unit(root, order, bundle, criteria, runner, unit, originals[uid], ancestors),
            )
            imported_units[uid] = imported
            for key, value in imported.items():
                counts[key] += value
            if imported["contracts"]:
                phase.publish(root, "detailed_design", "RUNNING", counts["contracts"], order["scope_count"], keep_counts=True)
            if imported["authored"]:
                phase.publish(root, "specification", "RUNNING", counts["reviewed"], counts["authored"], keep_counts=True,
                              **{key: value for key, value in counts.items() if key != "contracts"})
    phase.checkpoint(root, order, scope, name, lambda: counts)
    return imported_units
