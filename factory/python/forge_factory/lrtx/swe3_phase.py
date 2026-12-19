"""One idempotent Fabro stage in a grouped, design-first SWE.3 order."""

import argparse
import json
import os
import re
import sys
import time
from collections import Counter
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from contextlib import nullcontext
from contextvars import copy_context
from itertools import chain
from pathlib import Path

from ..common import sha256_bytes, utc_now
from . import swe3_design as design, swe3_tasks as tasks
from . import swe3_module
from . import swe3_order as orders
from . import swe3_preflight_progress as preflight
from .swe2_acceptance import identity, lock, read, record_bytes
from .swe3_handoff import review_profile
from .swe3_sources import open_sources
from .swe3_task_recovery import DeferredDraft, DraftRecovery, summary as recovery_summary
from .swe3_tasks import NATIVE_BATCH, ContinueStage, TaskRunner, checked_receipt, native_batch, previous_orders, save


PRIVATE_INTAKE_COMMITMENT = "forge_swe3_intake_receipt_sha256"


def publish(root, name, state, completed=0, total=1, *, keep_counts=False, cpu_candidate=None, **fields):
    with preflight.transaction(root) as progress:
        _publish(progress, name, state, completed, total, keep_counts, fields, cpu_candidate)


def _publish(progress, name, state, completed, total, keep_counts, fields, cpu_candidate=None):
    counts = progress.history() or {}
    prior = counts.get(name, {})
    if keep_counts and (prior.get("completed", 0), prior.get("total", 0)) > (completed, total):
        completed, total = prior["completed"], max(total, prior["total"])
        for key in ("authored", "reviewed", "approved", "findings"):
            if key in prior:
                fields[key] = prior[key]
    value = {
        "work_order": progress.detail.parent.name,
        "phase": "SWE.3",
        "stage": name,
        "state": state,
        "completed": completed,
        "total": total,
        "at": utc_now(),
        **fields,
    }
    value.pop("cpu_preflight", None)
    with progress.publication_attachment(cpu_candidate, value) as attachment:
        if attachment:
            value["cpu_preflight"] = attachment
        progress.save(preflight.STATUS, value)
        counts[name] = value
        progress.save(preflight.HISTORY, counts)


def seal_specification_revision(root, receipt, items, evidence):
    body = {key: value for key, value in receipt.items() if key not in ("answer", "receipt_sha256", "key")}
    body.update(answer={"items": items}, **evidence, key=identity({"items": items, **evidence}))
    sealed = {**body, "receipt_sha256": identity(body)}
    save(root / "tasks" / sealed["task"] / (sealed["key"] + ".json"), sealed)
    return sealed


def preserve_specification_positions(root, receipt, prior):
    """Keep earlier item IDs when one reviewed obligation expands into several."""
    earlier = prior["answer"]["items"]
    drafted = receipt["answer"]["items"]
    if len(drafted) <= len(earlier):
        return receipt
    before = [identity(item) for item in earlier]
    after = [identity(item) for item in drafted]
    if len(set(before)) != len(before) or len(set(after)) != len(after):
        return receipt
    after_positions = {digest: index for index, digest in enumerate(after)}
    matched = [after_positions.get(digest) for digest in before]
    missing = [index for index, position in enumerate(matched) if position is None]
    if len(missing) != 1:
        return receipt
    replaced, = missing
    retained = [position for position in matched if position is not None]
    if retained != sorted(retained):
        return receipt
    start = matched[replaced - 1] + 1 if replaced else 0
    stop = matched[replaced + 1] if replaced + 1 < len(earlier) else len(drafted)
    if stop - start != len(drafted) - len(earlier) + 1:
        return receipt
    # Keep one replacement at the original ordinal. Append the new siblings after the existing items.
    matched[replaced] = start
    items = [*(drafted[position] for position in matched), *drafted[start + 1:stop]]
    if items == drafted:
        return receipt
    provenance = {"draft_receipt": receipt["receipt_sha256"], "previous_specification": prior["receipt_sha256"]}
    return seal_specification_revision(root, receipt, items, {"item_order_evidence": provenance})


def preserve_reviewed_specification_punctuation(root, bundle, operation, receipt, earlier_items, verdicts):
    """Keep approved evidence when the only change is the typed EARS clause separator."""
    items = list(receipt["answer"]["items"])
    if len(earlier_items) != len(items):
        return receipt
    approved = {}
    source = None
    for index, (spec, earlier) in enumerate(earlier_items.items()):
        checked = verdicts.get(spec)
        if not checked or any(row["status"] not in ("PASS", "JUSTIFIED") for row in checked.values()):
            continue
        older = {key: earlier[key] for key in ("statement", "authority", "oracle", "requirements")}
        prefix, actor, response = older["statement"].partition(f"the {operation} function shall ")
        if not actor:
            continue
        normalized = design.SPECIFICATION_CONDITION_TERMINATOR.sub(r"\g<end>\g<separator>", prefix)
        if normalized == prefix or items[index] != {**older, "statement": normalized + actor + response}:
            continue
        if source is None:
            source = design.operation_sources(bundle, operation)["code"]
        if (
            design.specification_issues(operation, set(older["requirements"]), {"items": [older]})
            or design.specification_authority_issues(bundle, operation, older, source)
            or design.specification_behavior_issues(bundle, operation, older, source)
        ):
            continue
        items[index] = older
        approved[spec] = sorted({row["receipt"] for row in checked.values()})
    if not approved or len({item["statement"] for item in items}) != len(items):
        return receipt
    evidence = {"draft_receipt": receipt["receipt_sha256"], "approved_verdict_receipts": approved}
    return seal_specification_revision(root, receipt, items, {"retained_punctuation_evidence": evidence})


def prior_reviewed_specifications(root, order, unit, previous):
    for ancestor in previous_orders(root, previous):
        if ancestor == root:
            continue
        earlier = orders.load_order(ancestor)
        if (
            earlier["criteria_sha256"] != order["criteria_sha256"] or unit not in earlier["units"]
            or earlier["input_receipt"] != order["input_receipt"] or earlier["roles"] != order["roles"]
            or earlier.get("module_rules_sha256") != order.get("module_rules_sha256")
            or not (ancestor / "stages" / f"unit-{unit['id']}-specification-review.json").is_file()
        ):
            continue
        reviewed = checkpoint(ancestor, earlier, unit["id"], "specification-review")
        contracts = {}
        if (ancestor / "stages" / f"unit-{unit['id']}-contracts.json").is_file():
            contracts = checkpoint(ancestor, earlier, unit["id"], "contracts")
        yield (
            ancestor, contracts, checkpoint(ancestor, earlier, unit["id"], "specifications"), reviewed["items"],
        )


def canonicalize_reviewed_item(item, problems):
    """Apply mechanical corrections supported by the same frozen inputs."""
    spellings = {}
    for problem in problems:
        match = re.fullmatch(
            r"(?:SWE3_VENDOR_IDENTIFIER|SWE3_USPEC_AUTHORITY_UNRESOLVED):"
            r"([A-Za-z_]\w*):use the exact delivered identifier ([A-Za-z_]\w*)", problem,
        )
        if not match or match[1].casefold() != match[2].casefold() or spellings.get(match[1], match[2]) != match[2]:
            return item
        spellings[match[1]] = match[2]
    revision = {**item, "requirements": list(dict.fromkeys(item["requirements"]))}
    if spellings:
        for field in ("statement", "authority", "oracle"):
            revision[field] = design.C_IDENTIFIER.sub(lambda token: spellings.get(token[0], token[0]), item[field])
    return revision


def retained_reviewed_specification(root, ancestor, bundle, operation, prior_contract, current_contract,
                                    specification, item_verdicts, check_ids, repair_plans=None):
    """Keep reviewed USPEC evidence across prompt changes when its bound design and current checks agree."""
    if not specification or not prior_contract or prior_contract["answer"] != current_contract["answer"]:
        return None
    if not check_ids or not item_verdicts or any(set(rows) != check_ids for rows in item_verdicts.values()):
        return None
    if not any(all(row["status"] in ("PASS", "JUSTIFIED") for row in rows.values()) for rows in item_verdicts.values()):
        return None
    task, key = specification["task"], specification["key"]
    if task != f"spec-{operation}" or not re.fullmatch(r"[a-f0-9]{64}", key):
        return None
    relative = Path("tasks") / task / (key + ".json")
    if checked_receipt(ancestor / relative, key) != specification:
        return None
    material = design.operation_sources(bundle, operation)
    direct = {req["id"] for req in material["direct"]}
    prior_items = specification["answer"]["items"]
    code = material.get("code")
    if len(prior_items) != len(item_verdicts):
        return None
    if design.direct_error_return_coverage_issues(operation, material["direct"], prior_items, code):
        return None

    def item_issues(index, item):
        return (design.specification_authority_issues(bundle, operation, item, code)
                + design.specification_behavior_issues(bundle, operation, item, code)
                + design.empty_trace_claim_issues(item, index + 1))

    items, failures = [], {}
    for index, item in enumerate(prior_items):
        rebound = design.bind_operation_template(item, operation, code)
        issues = item_issues(index, rebound)
        revised = canonicalize_reviewed_item(rebound, issues) if code else rebound
        if revised != rebound:
            issues = item_issues(index, revised)
        if len(revised["requirements"]) != len(set(revised["requirements"])):
            return None
        if issues:
            failures[index] = issues
        items.append(revised)
    if design.specification_issues(
        operation, direct, {"items": items}, scenario=material.get("scenario", {}).get("element"), amended_items=(),
    ):
        return None
    if failures:
        if repair_plans is not None and code and len(failures) < len(items):
            repair_plans.setdefault(operation, (specification, items, failures))
        return None
    save(root / relative, specification)
    if items != prior_items:
        evidence = {
            "prior_reviewed_specification": specification["receipt_sha256"],
            "normalized_items": [i for i, (before, after) in enumerate(zip(prior_items, items), 1) if before != after],
        }
        return seal_specification_revision(root, specification, items, evidence)
    return specification


def retained_unit_specifications(root, bundle, unit, rows, original_unit, contracts, previous, check_ids, repair_plans=None):
    """Take the newest eligible checkpoint per operation across the verified lineage."""
    from .swe3_workproducts import operation_items

    retained = {}
    for ancestor, prior_contracts, specifications, verdicts in previous:
        for row in rows:
            op = row["operation"]
            if op in retained or (repair_plans is not None and op in repair_plans) or op not in specifications:
                continue
            earlier = specifications[op]
            old_items = operation_items(unit, row, earlier, original_unit)
            receipt = retained_reviewed_specification(
                root, ancestor, bundle, op, prior_contracts.get(op), contracts[op], earlier,
                {spec: verdicts[spec] for spec in old_items if spec in verdicts}, check_ids, repair_plans,
            )
            if receipt is not None:
                retained[op] = receipt
        if len(retained) == len(rows):
            break
    return retained


def repair_retained_specifications(root, runner, bundle, unit, operation, contract, plan):
    """Reauthor only rows that fail current checks while retaining the other USPECs and their IDs."""
    earlier, prior_items, failures = plan
    items, added = list(prior_items), []
    material = design.operation_sources(bundle, operation)
    code = material["code"]
    direct = {row["id"] for row in material["direct"]}
    scenario = material.get("scenario", {}).get("element")
    sources = [*design.op_material(bundle, unit, operation), tasks.source("approved-design-input", contract["answer"])]
    author_receipts = {}
    for index, issues in failures.items():
        original = prior_items[index]
        parents = set(original["requirements"])
        trace_only = bool(design.empty_trace_claim_issues(original, index + 1)) and all(
            issue.startswith("SWE3_USPEC_DIRECT_TRACE:") for issue in issues
        )
        oracle_only = bool(issues) and all(issue.startswith("SWE3_USPEC_ORACLE_CHANGE_CONTRADICTION:") for issue in issues)
        locator_binding = design.bound_delivered_oracle_locator(original, code, issues)
        authority_binding = design.bound_manual_field_authority(original["authority"], bundle.get("authorities", ()), issues)
        event_binding = design.bound_event_isolation_statement(bundle, operation, original, issues)
        item_schema = design.spec_item_schema(parents)
        callee_evidence = design.specification_callee_evidence(bundle, operation, original)
        correction_sources = [callee_evidence] if callee_evidence else []
        brief = (
            "Correct only the inherited specification against the supplied implementation and failed checks. "
            "Preserve its supported behavior, parent requirements and test intent. "
            "If distinct actions require separate test oracles, supply separate clauses. "
        )
        if (material.get("assertions", {}).get("assert_param_effect") == "NO_OP"
                and any(issue.startswith("SWE3_USPEC_ASSERTION_BUILD_SCOPE:") for issue in issues)):
            brief += (
                "Describe only the approved build in each normative item. Verify the no-op by inspecting the "
                "approved preprocessed implementation. Preserve the supported invocation precondition. "
                "Record optional build behavior as design context when applicable. "
            )
        if trace_only:
            sibling_parents = {
                parent for sibling_index, sibling in enumerate([*items, *added]) if sibling_index != index
                for parent in sibling["requirements"]
            }
            required_parents = parents - sibling_parents
            brief = (
                "Correct the authority and direct parent links for this inherited obligation using the supplied "
                "allocation. Keep the required parent links listed in the correction evidence. Keep other links "
                "only when the allocation directly supports this obligation. Cite the approved architecture "
                "scenario for an obligation without direct parents. The factory preserves the statement and oracle."
            )
            correction_sources.append(tasks.source("required-direct-parents", sorted(required_parents)))
            fields = item_schema["properties"]
            schema = tasks.obj(authority=fields["authority"], requirements=fields["requirements"])
        elif oracle_only:
            brief = (
                "Correct the test oracle using the frozen specification and source. Set up the pre-call condition "
                "described in the statement, observe the function's outcome, and compare the affected register "
                "against its pre-call value. Keep the existing test evidence when it agrees with the specification. "
                "The factory preserves the statement, authority and requirement links."
            )
            schema = tasks.obj(oracle=item_schema["properties"]["oracle"])
        elif locator_binding:
            damaged, exact_locator = locator_binding
            brief = (
                "Confirm the delivered C locator for the identified citation in this test oracle. "
                "The factory replaces that citation and retains the rest of the oracle and specification."
            )
            correction_sources.append(tasks.source("verified-oracle-locator", {"previous": damaged, "locator": exact_locator}))
            schema = tasks.obj(locator={"type": "string", "enum": [exact_locator]})
        elif authority_binding:
            brief = (
                "Confirm the field name from the cited reference-manual table. "
                "The factory changes only that citation and retains the EARS statement, oracle and parent links."
            )
            correction_sources.append(tasks.source("verified-manual-authority", authority_binding))
            schema = tasks.obj(authority={"type": "string", "enum": [authority_binding]})
        elif event_binding:
            brief = (
                "Confirm the statement that preserves the delivered event guard and applies it in the parent requirement's scope. "
                "The factory retains the existing isolated test setup in the oracle, the authority and the parent links."
            )
            correction_sources.append(tasks.source("verified-event-statement", event_binding))
            schema = tasks.obj(statement={"type": "string", "enum": [event_binding]})
        else:
            schema = tasks.obj(items=tasks.array(item_schema, 1))
            brief += design.EARS_FORMAT

        def replacement_items(answer):
            if trace_only:
                return [{**original, "requirements": list(dict.fromkeys(answer["requirements"])),
                         "authority": design.bind_authority_digests(answer["authority"], code)}]
            if oracle_only:
                return [{**original, "oracle": answer["oracle"]}]
            if locator_binding:
                return [{**original, "oracle": original["oracle"].replace(damaged, answer["locator"], 1)}]
            if authority_binding:
                return [{**original, "authority": answer["authority"]}]
            if event_binding:
                return [{**original, "statement": answer["statement"]}]
            return [design.spec_item(operation, fields, code) for fields in answer["items"]]

        def verify(answer):
            if locator_binding and answer["locator"] != exact_locator:
                return ["SWE3_USPEC_ORACLE_REFERENCE:use the exact locator bound to the existing citation"]
            if authority_binding and answer["authority"] != authority_binding:
                return ["SWE3_USPEC_MANUAL_FIELD_ALIAS:use the exact field and retain the existing manual citation"]
            if event_binding and answer["statement"] != event_binding:
                return ["SWE3_USPEC_EVENT_TEST_ISOLATION:confirm the statement derived from the approved parent"]

            def source_checks(item):
                return (design.specification_authority_issues(bundle, operation, item, code)
                        + design.specification_behavior_issues(bundle, operation, item, code))

            if "items" in answer:
                replacements, syntax = [], []
                for position, fields in enumerate(answer["items"], 1):
                    try:
                        replacements.append((position, design.spec_item(operation, fields, code)))
                    except ValueError as exc:
                        syntax.append(f"{exc} Returned item {position}.")
                if syntax:
                    return syntax + [f"{issue} Returned item {position}." for position, item in replacements
                                     for issue in source_checks(item)]
                replacements = [item for _, item in replacements]
            else:
                try:
                    replacements = replacement_items(answer)
                except ValueError as exc:
                    return [str(exc)]
            selected = {parent for item in replacements for parent in item["requirements"]}
            if not replacements or (not trace_only and selected != parents):
                return ["SWE3_USPEC_INHERITED_PARENT_SCOPE:preserve the assigned direct requirement links"]
            if trace_only and not required_parents <= selected <= parents:
                return ["SWE3_USPEC_INHERITED_PARENT_SCOPE:preserve the operation's approved parent coverage"]
            proposed = list(items)
            proposed[index] = replacements[0]
            problems = design.specification_issues(operation, direct, {"items": [*proposed, *added, *replacements[1:]]},
                                                   scenario=scenario, amended_items=replacements)
            for item in replacements:
                problems.extend(source_checks(item))
            return problems

        variant_retry = {}
        if isinstance(runner, TaskRunner) and issues == design.build_variant_response_issues(original):
            variant_retry["verified_retry"] = lambda draft, pending: design.bound_variant_retry(original, code, draft, pending)
        receipt = runner.perform(
            "author", f"amend-retained-uspec-{operation}-{index + 1}", brief,
            [*sources, tasks.source("inherited-specification", original), tasks.source("failed-checks", issues),
             *correction_sources], schema, verify, criteria=design.author_rules(bundle),
            **variant_retry,
        )
        replacements = replacement_items(receipt["answer"])
        items[index] = replacements[0]
        added.extend(replacements[1:])
        author_receipts[str(index + 1)] = receipt["receipt_sha256"]
    return seal_specification_revision(root, earlier, [*items, *added], {
        "inherited_specification_correction": {"previous": earlier["receipt_sha256"], "author_receipts": author_receipts},
    })


def checkpoint(root, order, scope, name, produce=None):
    path = root / "stages" / f"unit-{scope}-{name}.json"
    binding = {"order": order["order_sha256"], "scope": scope, "step": name}
    if path.is_file():
        record = read(path)
        body = {**binding, "evidence": record["evidence"]}
        if path.is_symlink() or record != {**body, "sha256": identity(body)}:
            raise ValueError(f"SWE3_UNIT_CHECKPOINT_CHANGED:{scope}:{name}")
        return record["evidence"]
    if produce is None:
        raise ValueError(f"SWE3_UNIT_CHECKPOINT_MISSING:{scope}:{name}")
    result = produce()
    body = {**binding, "evidence": result}
    save(path, {**body, "sha256": identity(body)})
    return result


def inspection_slots(runner):
    permission = os.environ.get("FORGE_SWE3_INSPECTION_ACTIVATION")
    if not permission:
        return 1
    path = Path(permission)
    if path.is_symlink() or not path.is_file():
        raise ValueError("SWE3_BATCH_ACTIVATION_MISSING")
    record = read(path)
    body = {key: value for key, value in record.items() if key != "sha256"}
    if (
        record.get("sha256") != identity(body)
        or body.get("schema") != "swe3-inspection-batch-activation/1"
        or body.get("slots") != 2
        or body.get("profile") != runner.profile["_sha256"]
        or body.get("context_per_request") != runner.context
        or body.get("gateway") != runner.gateway
    ):
        raise ValueError("SWE3_BATCH_ACTIVATION_UNBOUND")
    report_path = path.with_name("benchmark-result.json")
    if report_path.is_symlink() or not report_path.is_file():
        raise ValueError("SWE3_BATCH_QUALIFICATION_MISSING")
    report = read(report_path)
    production = report.get("production_configuration", {})
    if (
        body.get("benchmark") != report.get("sha256")
        or report.get("sha256") != identity({key: value for key, value in report.items() if key != "sha256"})
        or report.get("qualified") is not True
        or production.get("qualified") is not True
        or production.get("context_per_request") != runner.context
        or production.get("runtime", {}).get("source_profile_sha256") != runner.profile["_sha256"]
    ):
        raise ValueError("SWE3_BATCH_QUALIFICATION_UNBOUND")
    return 2


def independent_item_reviews(entries, slots, inspect, announce):
    checked = {}
    if slots == 1:
        for job in entries:
            announce(job, checked)
            checked.update(inspect(job))
        return checked

    waiting = iter(entries)
    in_flight = set()
    with ThreadPoolExecutor(max_workers=slots) as pool:
        while True:
            while len(in_flight) < slots and (job := next(waiting, None)) is not None:
                announce(job, checked)
                in_flight.add(pool.submit(copy_context().run, inspect, job))
            if not in_flight:
                break
            completed, in_flight = wait(in_flight, return_when=FIRST_COMPLETED)
            for result in completed:
                checked.update(result.result())
    return {specification: checked[specification] for _, specification, _ in entries}


def staged_design(root, order, bundle, criteria, runner):
    from . import swe3_review as review
    from .swe3_checkpoint_import import (
        REGISTER_REPAIR_FRONTIER, archived_register_repair, has_checkpoint, import_checkpoints, imported_item_verdicts,
        replay_authored_specifications,
    )
    from .swe3_workproducts import operation_items, operation_record

    imported_units = import_checkpoints(root, order, bundle, criteria, runner) if NATIVE_BATCH.get() else {}
    remaining_imports = Counter()
    for imported in imported_units.values():
        remaining_imports.update(imported)

    layout = read(root / "stages/decomposition.json")["evidence"]["answer"]["units"]
    selections = {row["id"]: row for row in layout}
    original_units = {unit["id"]: unit for unit in bundle["units"]}
    units = order["units"]
    components = sorted({unit["component"] for unit in units})
    planned_dynamic = {
        unit["id"]: ["sequence", *(kind for kind in ("activity", "state") if selections[unit["id"]]["needs_" + kind])]
        for unit in units
    }
    static_total, dynamic_total = len(units) + len(components), sum(map(len, planned_dynamic.values()))
    designs, views = {}, {}
    static_done = dynamic_done = reviewed = authored = approved = 0
    spec_findings = static_findings = dynamic_findings = 0
    accepted_static = accepted_dynamic = 0
    slots = inspection_slots(runner)
    recovery = DraftRecovery(root, order) if NATIVE_BATCH.get() else None
    deferred = []
    if recovery:
        runner.draft_recovery = recovery

    def yield_for_verified_repair(unit):
        if recovery and (grant := recovery.ready_verified_correction(deferred, unit)):
            raise ContinueStage(grant)

    def scoped_checkpoint(stage, unit, operation, label, produce, *, persist=False):
        if not recovery:
            return checkpoint(root, order, unit, label, produce) if persist else produce()
        with recovery.scoped(stage, unit, operation):
            try:
                result = checkpoint(root, order, f"{unit}-{operation}" if operation else unit, label, produce)
            except DeferredDraft as blocked:
                deferred.append(blocked.args[0])
                return None
        yield_for_verified_repair(unit)
        return result

    def complete_unit(unit, name, produce, total):
        path = root / "stages" / f"unit-{unit}-{name}.json"
        if not recovery or path.is_file():
            return checkpoint(root, order, unit, name, produce)
        result = produce()
        return checkpoint(root, order, unit, name, lambda: result) if len(result) == total else result

    def findings(decisions):
        return sum(row["status"] == "FINDING" for row in decisions.values())

    for unit in units:
        uid = unit["id"]
        imported = Counter(imported_units.get(uid, {}))
        remaining_imports.subtract(imported)
        rows = unit["operations"]
        operation_ids = [row["operation"] for row in rows]
        progress = {"unit": uid}

        def publish_specifications(drafted, checked, accepted, unresolved, **scope):
            # Imported checkpoints in later units are outside the live counters for this unit.
            drafted += remaining_imports["authored"]
            checked += remaining_imports["reviewed"]
            accepted += remaining_imports["approved"]
            unresolved += remaining_imports["findings"]
            publish(root, "specification", "RUNNING", checked, drafted, keep_counts=True,
                    authored=drafted, reviewed=checked, approved=accepted, findings=unresolved, **progress, **scope)

        def author_contracts():
            result = {}
            for op in operation_ids:
                publish(root, "detailed_design", "RUNNING", len(designs) + len(result), order["scope_count"], keep_counts=True,
                        **progress, operation=op)
                receipt = scoped_checkpoint("detailed_design", uid, op, "operation-contract",
                                            lambda: design.design_operation(runner, bundle, unit, op))
                if receipt is not None:
                    result[op] = receipt
            return result

        unit_designs = complete_unit(uid, "contracts", author_contracts, len(operation_ids))
        designs.update(unit_designs)
        scoped_progress(root, "detailed_design", len(designs), order["scope_count"], unit=uid)
        contracts = {op: receipt["answer"] for op, receipt in unit_designs.items()}
        ready = [row for row in rows if row["operation"] in unit_designs]
        records = {row["operation"]: operation_record(bundle, unit, row, unit_designs[row["operation"]]) for row in ready}
        frontiers = {op: checkpoint(root, order, f"{uid}-{op}", REGISTER_REPAIR_FRONTIER)
                     for op in records if has_checkpoint(root, f"{uid}-{op}", REGISTER_REPAIR_FRONTIER)}

        def author_specs():
            retained = design.inherited_reviewed_specs(root, order, bundle, unit_designs, runner.previous)
            repair_plans = {}
            previous = prior_reviewed_specifications(root, order, unit, runner.previous)
            nearest = next(previous, None)
            prior_items, prior_verdicts = nearest[2:] if nearest else ({}, {})
            check_ids = {row["id"] for row in criteria["uspec_quality"]["individual"]}
            pending = [row for row in ready if row["operation"] not in retained]
            if pending and nearest:
                retained.update(retained_unit_specifications(
                    root, bundle, unit, pending, original_units[uid], unit_designs, chain((nearest,), previous), check_ids,
                    repair_plans,
                ))
            case_lineage = ()
            if runner.previous and any(receipt.get("prior_contract_receipt") for receipt in unit_designs.values()):
                case_lineage = tuple((path, orders.load_order(path)) for path in previous_orders(root, runner.previous)
                                     if path != root)
            result = {}
            for row in ready:
                op = row["operation"]
                drafted = sum(len(r["answer"]["items"]) for r in result.values())
                publish_specifications(
                    authored + max(drafted, imported["authored"]), reviewed + imported["reviewed"],
                    approved + imported["approved"], spec_findings + imported["findings"], operation=op,
                )

                def author_operation():
                    if op in retained:
                        return retained[op]
                    if op in frontiers:
                        frontier = frontiers[op]
                        plan = frontier["previous"], frontier["archived_items"], dict(frontier["failures"])
                        return repair_retained_specifications(root, runner, bundle, unit, op, unit_designs[op], plan)
                    if op in repair_plans:
                        return repair_retained_specifications(root, runner, bundle, unit, op, unit_designs[op],
                                                              repair_plans[op])
                    contract = unit_designs[op]
                    if case_lineage and contract.get("prior_contract_receipt"):
                        with tasks.importing_checkpoints():
                            restored = replay_authored_specifications(order, bundle, runner, unit, op, contract, case_lineage)
                        if restored:
                            return restored
                        plan = archived_register_repair(order, bundle, unit, op, contract, case_lineage, root=root)
                        if plan:
                            return repair_retained_specifications(root, runner, bundle, unit, op, contract, plan)
                    receipt = design.spec_operation(runner, bundle, unit, op, unit_designs[op])
                    if op in prior_items:
                        old_items = operation_items(unit, row, prior_items[op], original_units[uid])
                        receipt = preserve_reviewed_specification_punctuation(root, bundle, op, receipt, old_items, prior_verdicts)
                        receipt = preserve_specification_positions(root, receipt, prior_items[op])
                    return receipt

                receipt = scoped_checkpoint("specification", uid, op, "operation-specifications", author_operation)
                if receipt is not None:
                    result[op] = receipt
            return result

        specifications = complete_unit(uid, "specifications", author_specs, len(operation_ids))
        complete = len(specifications) == len(operation_ids)
        items = {
            row["operation"]: operation_items(unit, row, specifications[row["operation"]], original_units[uid])
            for row in ready if row["operation"] in specifications
        }
        authored += sum(map(len, items.values()))
        partial = {op: frontier for op, frontier in frontiers.items() if op not in items}
        authored += sum(len(frontier["items"]) for frontier in partial.values())

        def publish_reviews(checked, **scope):
            publish_specifications(
                authored, reviewed + len(checked), approved + sum(not findings(rows) for rows in checked.values()),
                spec_findings + sum(findings(rows) for rows in checked.values()), **scope,
            )

        def review_items(entries, retained):
            def announce(job, checked):
                op, spec, _ = job
                candidate = preflight.candidate(root, uid, op, specifications.get(op)) if "preflight" in order else None
                publish_reviews(retained | checked, operation=op, inspection_slots=slots, specification=spec,
                                cpu_candidate=candidate)
                yield_for_verified_repair(uid)

            def inspect(job):
                op, spec, item = job
                return review.inspect_operation_items(
                    runner, unit, op, records[op], {spec: item}, bundle, criteria, guided=True,
                )

            return independent_item_reviews(list(entries), slots, inspect, announce)

        def retained_reviews():
            retained = {}
            if recovery:
                for op in items:
                    scope = f"{uid}-{op}"
                    if has_checkpoint(root, scope, "independent-specification-review"):
                        retained[op] = checkpoint(root, order, scope, "independent-specification-review")
                    else:
                        retained[op] = imported_item_verdicts(root, order, scope, specifications[op], items[op])
                        if op in frontiers:
                            frontier = frontiers[op]
                            retained[op].update({
                                spec: verdict for spec, verdict in frontier["verdicts"].items()
                                if items[op].get(spec) == frontier["items"][spec]
                            })
            return retained

        def review_specs():
            entries = [(op, spec, item) for op, specifications in items.items() for spec, item in specifications.items()]
            checked = {spec: decisions for verdicts in retained_reviews().values() for spec, decisions in verdicts.items()}
            checked.update(review_items((entry for entry in entries if entry[1] not in checked), checked))
            publish_reviews(checked, review_scope="Specification set")
            set_verdict = review.inspect_specification_set(
                runner, unit, items, bundle, criteria, guided=True, staged=True, item_verdicts=checked,
            )
            return {"items": checked, "set": set_verdict}

        if complete:
            uspec_review = checkpoint(root, order, uid, "specification-review", review_specs)
        else:
            retained = retained_reviews()
            reviewed_items = {spec: decisions for verdicts in retained.values() for spec, decisions in verdicts.items()}
            for frontier in partial.values():
                reviewed_items.update(frontier["verdicts"])
            for op, operation_specs in items.items():
                retained_operation = retained.get(op, {})
                pending = [(op, spec, item) for spec, item in operation_specs.items() if spec not in retained_operation]
                if op in retained and not pending:
                    continue
                reviewed_items.update(checkpoint(root, order, f"{uid}-{op}", "independent-specification-review",
                    lambda: retained_operation | review_items(pending, reviewed_items)))
                publish_reviews(reviewed_items, operation=op, inspection_slots=slots)
            uspec_review = {"items": reviewed_items, "set": {}}
        reviewed += len(uspec_review["items"])
        approved += sum(not findings(rows) for rows in uspec_review["items"].values())
        spec_findings += sum(findings(rows) for rows in uspec_review["items"].values()) + findings(uspec_review["set"])
        publish_specifications(authored, reviewed, approved, spec_findings)
        if not complete:
            continue

        def author_views(kinds, key, done, total, approved, unresolved):
            output = {}
            for kind in kinds:
                publish(root, key, "RUNNING", done, total, keep_counts=True, **progress, view=kind,
                        approved=approved, findings=unresolved)
                output[uid + "-" + kind] = design.design_view(runner, unit, kind, contracts, bundle=bundle)
            return output

        def check_views(current_views, static):
            if static:
                key, done, total = "static_design", static_done, static_total
                accepted, unresolved = accepted_static, static_findings
            else:
                key, done, total = "dynamic_design", dynamic_done, dynamic_total
                accepted, unresolved = accepted_dynamic, dynamic_findings
            publish(root, key, "RUNNING", done, total, keep_counts=True, **progress,
                    review_scope="Independent view review", approved=accepted, findings=unresolved)
            evidence = {
                key: {"rationale": value["answer"]["rationale"],
                      "plantuml": design.diagram_source(value["answer"]).strip() + "\n"}
                for key, value in current_views.items()
            }
            return review.inspect_design_views(
                runner, unit, selections[uid], {"operations": records, "items": items, "views": evidence},
                bundle, criteria, static=static,
            )

        static = scoped_checkpoint("static_design", uid, None, "static", lambda: author_views(
            ("static",), "static_design", static_done, static_total, accepted_static, static_findings,
        ), persist=True)
        if static is None:
            continue
        static_result = checkpoint(root, order, uid, "static-review", lambda: check_views(static, True))
        static_done += len(static)
        static_findings += findings(static_result)
        accepted_static += int(not findings(static_result))
        scoped_progress(root, "static_design", static_done, static_total, unit=uid, view="static",
                        approved=accepted_static, findings=static_findings)
        dynamic = scoped_checkpoint("dynamic_design", uid, None, "dynamic", lambda: author_views(
            planned_dynamic[uid], "dynamic_design", dynamic_done, dynamic_total, accepted_dynamic, dynamic_findings,
        ), persist=True)
        if dynamic is None:
            continue
        dynamic_result = checkpoint(root, order, uid, "dynamic-review", lambda: check_views({**static, **dynamic}, False))
        dynamic_done += len(dynamic)
        dynamic_findings += findings(dynamic_result)
        if not findings(dynamic_result):
            accepted_dynamic += len(dynamic)
        scoped_progress(root, "dynamic_design", dynamic_done, dynamic_total, unit=uid,
                        approved=accepted_dynamic, findings=dynamic_findings)
        views.update({**static, **dynamic})

    for component in components:
        members = [unit for unit in units if unit["component"] == component]
        if recovery and any(unit["id"] + "-static" not in views for unit in members):
            continue
        comp = {"id": component, "responsibility": "Static component, unit and type relationships"}
        publish(root, "static_design", "RUNNING", static_done, static_total, keep_counts=True, component=component, view="static",
                approved=accepted_static, findings=static_findings)
        component_view = scoped_checkpoint("static_design", component, None, "static", lambda: design.design_view(
            runner, comp, "static", members, architecture=bundle["handoff"]["design"]["interfaces"],
        ), persist=True)
        if component_view is not None:
            views[component + "-static"] = component_view
            static_done += 1

    if deferred:
        pending = [row for row in recovery_summary(root, order) if row["state"] != "RECOVERED"]
        if not pending:
            raise ValueError("SWE3_DRAFT_RECOVERY_PENDING_WITHOUT_REQUEST")
        current = pending[0]
        stage_name = current["stage"]
        counters = read(root / "floor-progress.json").get(stage_name, {})
        publish(root, stage_name, "RECOVERING", counters.get("completed", 0), counters.get("total", 1), keep_counts=True,
                unit=current["unit"], operation=current["operation"], stalled_task=current["task"],
                authored=authored, reviewed=reviewed, approved=approved, findings=spec_findings)
        time.sleep(30 if all(row["state"] == "NEEDS_VERIFIED_REPAIR" for row in pending) else 5)
        raise ContinueStage(str(deferred[0]))

    publish(root, "static_design", "STAGE_COMPLETE", static_done, static_total,
            approved=accepted_static, findings=static_findings)
    publish(root, "dynamic_design", "STAGE_COMPLETE", dynamic_done, dynamic_total,
            approved=accepted_dynamic, findings=dynamic_findings)
    publish(root, "specification", "STAGE_COMPLETE", reviewed, authored, authored=authored, reviewed=reviewed,
            approved=approved, findings=spec_findings)
    return {"operations": designs, "views": views}


def scoped_progress(root, name, completed, total, **fields):
    history = root / "floor-progress.json"
    saved = read(history).get(name, {}) if history.is_file() else {}
    if saved.get("completed", 0) < completed:
        publish(root, name, "RUNNING", completed, total, **fields)


def intake_evidence(order, bundle, units, runtime):
    return {
        "runtime_preflight": runtime,
        "swe2": order["input_receipt"],
        "source_files": bundle["files"],
        "assumptions": bundle["handoff"]["design"]["upstream_assumptions"],
        "swe2_open_findings": bundle["handoff"]["open_findings"],
        "source": bundle["handoff"]["source"]["order"],
        "requirements": sorted(bundle["requirements"]),
        "scope": units,
        "module_operations": len(bundle["functions"]),
        "deferred_for_qualification": sorted(
            set(bundle["functions"]) - {r["operation"] for u in units for r in u["operations"]}
        ),
    }


def stage(root, name, *, bind_private_intake=False):
    root = Path(root).resolve()
    order = orders.load_order(root)
    preflight.check_stage(root, order)
    idx = orders.STAGES.index(name)
    if idx > orders.STAGES.index(order["through"]):
        raise ValueError("SWE3_STEP_OUTSIDE_ORDER")
    ws = root.parent / "workspace"
    criteria = review_profile()
    if criteria["sha256"] != order["criteria_sha256"]:
        raise ValueError("SWE3_CHECKLIST_CHANGED")
    bundle = open_sources(Path(order["architecture"]), Path(order["source"]))
    if bundle["handoff"]["receipt_sha256"] != order["input_receipt"]:
        raise ValueError("SWE3_INPUT_RECEIPT_CHANGED")
    if "module_rules_sha256" in order:
        if (order["module"] != swe3_module.module(bundle)
                or order["module_rules_sha256"] != swe3_module.binding(bundle)):
            raise ValueError("SWE3_MODULE_RULES_CHANGED")
    units = orders.selected_units(bundle["units"], order["pilot_operations"])
    if units != order["units"]:
        raise ValueError("SWE3_APPROVED_SCOPE_CHANGED")
    for previous in orders.STAGES[:idx]:
        prior = read(root / "stages" / (previous + ".json"))
        if prior["order"] != order["order_sha256"] or identity(prior["evidence"]) != prior["sha256"]:
            raise ValueError(f"SWE3_PRECEDING_STAGE_CHANGED:{previous}")
    staged_specification = name == "specification" and order.get("staged_review_version") == orders.STAGED_REVIEW_VERSION
    staged_review = order.get("staged_review_version") == orders.STAGED_REVIEW_VERSION
    if not staged_specification and not (staged_review and name in ("detailed_design", "independent_review")):
        publish(root, name, "RUNNING")
    if name == "intake":
        from .swe3_runtime import check_runtime

        evidence = intake_evidence(order, bundle, units, check_runtime())
    else:
        runner = TaskRunner(
            ws, root, order["profile"], criteria["sha256"], Path(order["previous"]) if order["previous"] else None
        )
        if name == "decomposition":
            evidence = design.decomposition(runner, bundle, units)
        elif name == "detailed_design" and order.get("staged_review_version") == orders.STAGED_REVIEW_VERSION:
            evidence = staged_design(root, order, bundle, criteria, runner)
        elif name == "detailed_design":
            selection = read(root / "stages/decomposition.json")["evidence"]["answer"]["units"]
            evidence = {"operations": {}, "views": {}}
            total = order["scope_count"]
            for unit in units:
                contracts = {}
                for row in unit["operations"]:
                    op = row["operation"]
                    publish(root, name, "RUNNING", len(evidence["operations"]), total, unit=unit["id"], operation=op)
                    receipt = design.design_operation(runner, bundle, unit, op)
                    evidence["operations"][op] = receipt
                    contracts[op] = receipt["answer"]
                definition = next(x for x in selection if x["id"] == unit["id"])
                kinds = ["static", "sequence"] + [k for k in ("activity", "state") if definition["needs_" + k]]
                for kind in kinds:
                    publish(root, name, "RUNNING", len(evidence["operations"]), total, unit=unit["id"], view=kind)
                    receipt = design.design_view(runner, unit, kind, contracts, bundle=bundle)
                    evidence["views"][unit["id"] + "-" + kind] = receipt
            for component in sorted({u["component"] for u in units}):
                members = [u for u in units if u["component"] == component]
                publish(root, name, "RUNNING", len(evidence["operations"]), total, component=component, view="static")
                comp = {"id": component, "responsibility": "Static component, unit and type relationships"}
                evidence["views"][component + "-static"] = design.design_view(
                    runner, comp, "static", members, architecture=bundle["handoff"]["design"]["interfaces"]
                )
        elif staged_specification:
            evidence = {op: receipt for unit in units
                        for op, receipt in checkpoint(root, order, unit["id"], "specifications").items()}
        elif name == "specification":
            designs = read(root / "stages/detailed_design.json")["evidence"]["operations"]
            reused = design.inherited_reviewed_specs(root, order, bundle, designs, runner.previous)
            evidence = {}
            for unit in units:
                for row in unit["operations"]:
                    op = row["operation"]
                    publish(root, name, "RUNNING", len(evidence), order["scope_count"], unit=unit["id"], operation=op)
                    evidence[op] = reused.get(op) or design.spec_operation(runner, bundle, unit, op, designs[op])
        else:
            from . import swe3_verification

            evidence = swe3_verification.execute(name, ws, root, order, bundle, criteria, runner)
    receipt = {"order": order["order_sha256"], "at": utc_now(), "stage": name, "evidence": evidence, "sha256": identity(evidence)}
    save(root / "stages" / (name + ".json"), receipt)
    if name == "handoff":
        state = evidence["phase_outcome"]
        publish(root, name, state, evidence["passed"], evidence["total"], package=evidence["package_status"])
        return {"phase": "SWE.3", "stage": name, "state": state, "package": evidence["package_status"]}
    complete = {
        "intake": len(bundle["files"]),
        "decomposition": len(units),
        "detailed_design": order["scope_count"],
        "specification": order["scope_count"],
    }.get(name, 1)
    if staged_review and name == "independent_review":
        final = read(root / "floor-progress.json")[name]
        fields = {key: final[key] for key in ("final_checks", "approved", "findings")}
        publish(root, name, "STAGE_COMPLETE", final["completed"], final["total"], **fields)
    elif not staged_specification:
        publish(root, name, "STAGE_COMPLETE", complete, complete)
    result = {"phase": "SWE.3", "stage": name, "state": "STAGE_COMPLETE"}
    if bind_private_intake and name == order["through"] == "intake":
        result[PRIVATE_INTAKE_COMMITMENT] = sha256_bytes(record_bytes(receipt))
    return result


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("order")
    cli.add_argument("stage", choices=orders.STAGES)
    cli.add_argument("--native-batches", action="store_true")
    cli.add_argument("--private-preflight", action="store_true")
    args = cli.parse_args(argv)
    raw_order = args.order
    args.order = Path(raw_order)
    entered = False
    try:
        if args.private_preflight and str(args.order) != raw_order:
            raise preflight.Unavailable()
        with preflight.stage_scope(args.order, args.private_preflight, lock), native_batch() if args.native_batches else nullcontext():
            entered = True
            if args.private_preflight and args.stage == "intake":
                result = stage(args.order, args.stage, bind_private_intake=True)
            else:
                result = stage(args.order, args.stage)
    except preflight.Unavailable as exc:
        print(str(exc), file=sys.stderr, flush=True)
        if entered:
            # The stage owned its scope and then lost the binding. Show it as blocked when the binding allows a
            # write. A refusal at entry leaves every progress file untouched; another stage may own them.
            try:
                _record_stage_failure(args.order, args.stage, exc)
            except preflight.Unavailable:
                pass
        return 2
    except ContinueStage as checkpoint:
        if not args.native_batches:
            raise
        print(json.dumps({"context_updates": {"swe3_pending": True, "swe3_receipt": str(checkpoint)}}), flush=True)
        return 0
    except Exception as exc:
        try:
            _record_stage_failure(args.order, args.stage, exc)
        except preflight.Unavailable as unavailable:
            print(str(unavailable), file=sys.stderr, flush=True)
            return 2
        root = Path(args.order)
        source = root / "order.json"
        if source.is_file():
            known = orders.load_order(root)
            save(
                root / "offline_gap.json",
                {
                    "package_status": "BLOCKED",
                    "work_order": known["work_order"],
                    "phase": "SWE.3",
                    "step": args.stage,
                    "source_receipt": known["input_receipt"],
                    "reason": str(exc)[:360],
                    "completed_stage_receipts": {p.stem: read(p).get("sha256") for p in (root / "stages").glob("*.json")},
                    "frozen_baselines": sorted(p.name for p in (root / "baselines").glob("*") if (p / "baseline.json").is_file()),
                    "at": utc_now(),
                },
            )
        print(json.dumps({"phase": "SWE.3", "stage": args.stage, "state": "BLOCKED", "reason": str(exc)[:220]}), flush=True)
        return 2
    if PRIVATE_INTAKE_COMMITMENT in result:
        print(json.dumps({"context_updates": {PRIVATE_INTAKE_COMMITMENT: result[PRIVATE_INTAKE_COMMITMENT]}}), flush=True)
    elif args.native_batches and result.get("package") != "BLOCKED":
        print(json.dumps({"context_updates": {"swe3_pending": False}}), flush=True)
    else:
        print(json.dumps(result), flush=True)
    return 2 if result.get("package") == "BLOCKED" else 0


def _record_stage_failure(root, step, exc):
    with preflight.transaction(root) as progress:
        previous = progress.read(preflight.STATUS) or {}
        visible_step = step
        if step == "detailed_design" and previous.get("stage") in ("specification", "static_design", "dynamic_design"):
            visible_step = previous["stage"]
        counts = previous if previous.get("stage") == visible_step else {}
        context = {key: counts[key] for key in (
            "component", "unit", "operation", "specification", "view", "review_scope",
            "authored", "reviewed", "approved", "findings", "final_checks",
        ) if key in counts}
        _publish(progress, visible_step, "BLOCKED", counts.get("completed", 0), counts.get("total", 1), False,
                 {**context, "reason": str(exc)[:360], "error_type": type(exc).__name__})


if __name__ == "__main__":
    raise SystemExit(main())
