"""Repair one independently reported finding at a time in a separate candidate workspace."""

import re
import shutil
from difflib import SequenceMatcher
from uuid import uuid4

from ..common import canonical_json, load_yaml, sha256_bytes, sha256_file, utc_now
from ..inspection import native_process_acceptance as native
from . import swe3_design as design
from . import swe3_disposition as gate
from . import swe3_module
from . import swe3_review as review
from . import swe3_tasks as tasks
from . import swe3_vendor as vendor
from . import swe3_verification as verify
from .swe2_acceptance import identity, read
from .swe3_handoff import SCOPES

T = tasks.TEXT
SPEC_ACTIONS = {"USPEC", "ADD_USPEC", "SPLIT_USPEC"}
PLAN = tasks.obj(
    action={"type": "string", "enum": ["USPEC", "ADD_USPEC", "CONTRACT", "VIEW", "UNIT", "DECISION", "CODE"]},
    target=T,
    source_evidence=T,
    correction=T,
    expected_check=T,
    keep_fixed=T,
)


def scoped_checklist_schema(options):
    return tasks.obj(**{
        **PLAN["properties"],
        "action": {"type": "string", "enum": sorted(options)},
        "target": {"type": "string", "enum": sorted({target for targets in options.values() for target in targets})},
    })


def set_addition_cases(finding, operation):
    """Use a listed set finding to bound all omissions for a single operation."""
    if finding.get("group") != "sets" or finding.get("check") != "SQ-02" or finding.get("work_product") != "USPEC":
        return {}
    action = finding.get("required_action", finding.get("action", "")).strip()
    request = re.fullmatch(rf"(?i:Add USPECs for) `?{re.escape(operation)}`? (?i:covering)\s*:\s*([^\n]+)", action)
    if not request:
        return {}
    lead, *parts = re.split(r"(?<!\S)\(([a-z])\)\s+(?=\S)", request[1])
    labels, descriptions = parts[::2], [text.strip().rstrip(";") for text in parts[1::2]]
    if lead or len(labels) < 2 or labels != [chr(ord("a") + i) for i in range(len(labels))] or not all(descriptions):
        return {}
    return {f"case_{label}": text for label, text in zip(labels, descriptions)}


def assigned_oracle_only(finding):
    if finding.get("group") != "items" or finding.get("work_product") != "USPEC":
        return False
    if finding.get("check") not in {"IQ-02", "IQ-06"}:
        return False
    target = re.escape(finding["scope_id"])
    return bool(re.fullmatch(rf"{target}[\s.:]+(?i:oracle(?: field)?)", finding.get("target", "")))


def assigned_split_count(finding):
    """Use an explicit split size or the inspector's complete, assigned enumeration."""
    action = finding.get("required_action", finding.get("action", "")).strip()
    counts = {word: count for count, word in enumerate(
        ("two", "three", "four", "five", "six", "seven", "eight", "nine", "ten"), start=2,
    )}
    split = (r"Split\b[^.!?\n]{0,80}?\binto\s+(\w+)\s+"
             r"(?:(?:separate|atomic|independent|ARCHITECTURE_REFINEMENT|SWR_REFINEMENT)\s+)*"
             r"(?:USPECs?|statements?|obligations?|items?|refinements?)\b")
    explicit = re.match(split, action, re.I)
    sizes = [explicit[1]] if explicit else []
    if not explicit and re.match(r"(?:Restructure|Rewrite|Rephrase|Express|Consolidate)\b", action, re.I):
        sizes = re.findall(r"\bor\s+" + split, action, re.I)
    if len(sizes) == 1:
        count = sizes[0].casefold()
        if count in counts:
            return counts[count]
        if re.fullmatch(r"[2-9]|[1-9][0-9]", count):
            return int(count)
    one_per = (r"Split\b[^.!?\n]{0,80}?\binto\s+separate\s+(?:USPEC\s+entries|USPECs?|obligations?)"
               r"\s*[,(:-]\s*one\s+per\b")
    if (finding.get("group") == "items" and finding.get("check") == "IQ-05"
            and finding.get("work_product") == "USPEC" and re.match(one_per, action, re.I)):
        list_assignment = re.search(
            r"\b(\w+)\s+independently\s+(?:judgeable|testable|verifiable)\s+(?:negative\s+)?"
            r"obligations\s*:\s*([^.!?\n]+)", finding.get("evaluation", ""), re.I,
        )
        if list_assignment:
            labels = re.findall(r"(?<!\S)\(([1-9]\d?)\)\s+(?=\S)", list_assignment[2])
            count = len(labels)
            stated = list_assignment[1].casefold()
            if (count > 2 and labels == [str(i) for i in range(1, count + 1)]
                    and (counts.get(stated) == count or stated == str(count))):
                return count
    return 2


def inputs_for(ws, order, finding, bundle):
    interfaces = read(ws / "workproducts/SWE.3/operation_interfaces.json")
    key = finding["scope_id"]
    scoped = set()
    if finding["group"] == "items":
        scoped.add(interfaces["items"][key]["unit"])
    elif finding["group"] in ("methods", "sets", "units"):
        scoped.add(key)
    else:
        scoped = {u["id"] for u in order["units"]}
    data = {
        "USPEC": {k for k, v in interfaces["items"].items() if v["unit"] in scoped},
        "CONTRACT": {k for k, v in interfaces["operations"].items() if v["id"] in scoped},
        "UNIT": scoped,
    }
    data["ADD_USPEC"] = data["CONTRACT"]
    data["VIEW"] = {k for k in interfaces["views"] if any(k.startswith(uid + "-") for uid in scoped)}
    if finding["group"] in ("whole", "presentation"):
        data["VIEW"].update(k for k in interfaces["views"] if not k.startswith("SWU-"))
    hardware_report = read(ws / vendor.REPORT)
    qualified = bundle["manifest"].get("code_mode") == "FIX_ALLOWED" and hardware_report.get("open_divergence") is True
    observed_faults = {row["operation"] for row in hardware_report.get("current", []) if row["status"] == "DIVERGENCE"}
    configured = swe3_module.rules(bundle).get("conformance", {})
    data["CODE"] = data["CONTRACT"] & configured.keys() & observed_faults if qualified else set()
    data["DECISION"] = {gate.REPORT}
    assigned_operations = {op for op in data["ADD_USPEC"] if set_addition_cases(finding, op)}
    if assigned_operations:
        data["ADD_USPEC"] = assigned_operations
        data = {kind: values if kind in {"ADD_USPEC", "DECISION"} else set() for kind, values in data.items()}
    if finding["group"] == "items":
        data["USPEC"] = {key}
        if finding.get("check") == "IQ-05":
            data["SPLIT_USPEC"] = {key}
        op = interfaces["items"][key]["operation"]
        for kind in ("CONTRACT", "ADD_USPEC"):
            data[kind] = {op}
        data["CODE"] &= {op}
        if duplicate_oracle_word_repair(finding, interfaces["items"][key]) or digest_scope_repair(
            finding, interfaces["items"][key], interfaces["operations"][op], bundle,
        ):
            data = {kind: (values if kind == "USPEC" else set()) for kind, values in data.items()}
        elif assigned_oracle_only(finding):
            data = {kind: values if kind in {"USPEC", "DECISION"} else set() for kind, values in data.items()}
    if finding["group"] == "presentation":
        data = {kind: (values if kind == "DECISION" else set()) for kind, values in data.items()}
    return interfaces, data


def item_repair_brief(finding, interfaces, criteria):
    """Localize the accepted inspector finding without relying on the model to infer its field."""
    if finding["group"] != "items":
        return None
    target = finding["scope_id"]
    item = interfaces["items"][target]
    operation = interfaces["operations"][item["operation"]]
    target_label = re.fullmatch(rf"{re.escape(target)}(?:[\s.:]+(.+))?", finding["target"])
    declared_fields = set(re.findall(r"\b\w+\b", target_label[1].casefold())) if target_label and target_label[1] else set()
    named_fields = [field for field in ("statement", "oracle", "authority", "requirements") if field in declared_fields]
    quote = " ".join(finding["quotation"].split())
    matched_fields = [
        field for field in ("statement", "oracle", "authority")
        if quote and quote in " ".join(item[field].split())
    ]
    rule, = [rule for rule in criteria["uspec_quality"]["individual"] if rule["id"] == finding["check"]]
    preserve = {"outside_scope": "Preserve specifications, diagrams and code outside the selected authorized target."}
    if "requirements" not in named_fields:
        preserve["swe1_trace"] = item["requirements"]
    return {
        "finding_id": finding["finding_id"],
        "criterion": {"id": rule["id"], "expected": rule["criterion"]},
        "artifact": "workproducts/SWE.3/operation_interfaces.json",
        "item": target,
        "unit": item["unit"],
        "operation": item["operation"],
        "reported_target": finding["target"],
        "assigned_fields": named_fields or matched_fields,
        "fields_with_exact_quote": matched_fields,
        "inspector_observed": finding["evaluation"],
        "inspector_quote": finding["quotation"],
        "requested_change": finding["required_action"],
        "source": {
            "path": operation["path"], "locator": operation["locator"],
            "sha256": operation["source_sha256"], "item_authority": item["authority"],
        },
        "current_swe1_trace": item["requirements"],
        "preserve": preserve,
        "recheck": finding["revalidation"],
    }


def write_stage(path, order, name, evidence):
    tasks.save(
        path / "stages" / (name + ".json"),
        {"order": order["order_sha256"], "at": utc_now(), "stage": name, "evidence": evidence, "sha256": identity(evidence)},
    )


def copy_candidate(ws, root, active, number):
    previous = root / active["root"] if active["root"] else root
    original_ws = previous.parent / "workspace"
    path = root / "revisions" / f"{number:05d}"
    work = path / "workspace"
    detail = path / "detailed-design"
    if (
        (detail / "editing.json").is_file()
        and not (detail / "authored-candidate.json").is_file()
        and not (detail / "validated-candidate.json").is_file()
    ):
        # A previous invocation stopped during mutation. Preserve the partial trial and replay from the same parent.
        path.rename(path.with_name(path.name + "-interrupted-" + uuid4().hex))
    if not (path / "copy-complete.json").is_file():
        if path.exists():
            # Only an unadmitted copy may be started again; retain any unexpected published or reviewed work.
            if detail.exists() or (path / "baseline.json").exists():
                raise ValueError("SWE3_INCOMPLETE_CANDIDATE_COPY_NEEDS_RECOVERY")
            if work.exists():
                shutil.rmtree(work)
        path.mkdir(parents=True, exist_ok=True)
        shutil.copytree(original_ws, work, ignore=shutil.ignore_patterns(".git", "host-device", "*.lock"))
        tasks.save(path / "copy-complete.json", {"source": str(original_ws), "baseline": active["baseline"]})
    if read(path / "copy-complete.json")["baseline"] != active["baseline"]:
        raise ValueError("SWE3_CANDIDATE_PARENT_CHANGED")
    (detail / "stages").mkdir(parents=True, exist_ok=True)
    for name in ("decomposition", "detailed_design", "specification"):
        out = detail / "stages" / (name + ".json")
        if not out.exists():
            shutil.copyfile(previous / "stages" / (name + ".json"), out)
    return work, detail


def semantic_changes(before, after):
    """Compare authored obligations, contracts and diagram source while ignoring receipt timestamps."""
    groups = {}
    for group in ("items", "operations", "views"):

        def contents(row, group=group):
            if group == "operations":
                return row["detailed_design"]
            if group == "views":
                return row["sha256"], row["rationale"]
            return row

        left, right = before[group], after[group]
        groups[group] = sorted(
            k for k in set(left) | set(right) if k not in left or k not in right or contents(left[k]) != contents(right[k])
        )
    return groups


def changed_view_excerpts(previous, corrected):
    """Use actual changed lines, with an adjacent surviving line as evidence for a deletion."""
    before, after = previous.splitlines(), corrected.splitlines()
    lines = set()
    for operation, _, _, start, end in SequenceMatcher(None, before, after, autojunk=False).get_opcodes():
        if operation in ("replace", "insert"):
            lines.update(range(start, end))
        elif operation == "delete":
            lines.update(i for i in (start - 1, start) if 0 < i < len(after) - 1)
    return {f"line-{i + 1}": after[i] for i in sorted(lines) if after[i].strip()}


def self_check(runner, plan, finding, before, ws, root, evidence, stamp, *, previous_baseline=None, joined=None):
    """Bind the author's checkoff to the actual change and the rerun before asking the inspector."""
    after = read(ws / "workproducts/SWE.3/operation_interfaces.json")
    changes = semantic_changes(before, after)
    kind, target = plan["action"], plan["target"]
    if joined and (kind != "VIEW" or target != joined["view"]):
        raise ValueError("SWE3_JOINED_REWORK_TARGET_CHANGED")
    cases = set_addition_cases(finding, target) if kind == "ADD_USPEC" else {}
    split_count = assigned_split_count(finding) if kind == "SPLIT_USPEC" else 2
    allowed = {"items": set(), "operations": set(), "views": set()}
    if kind == "USPEC":
        allowed["items"].add(target)
    elif kind in {"ADD_USPEC", "SPLIT_USPEC"}:
        op = before["items"][target]["operation"] if kind == "SPLIT_USPEC" else target
        added = {k for k in after["items"].keys() - before["items"].keys() if after["items"][k]["operation"] == op}
        if len(added) != (len(cases) if cases else split_count - 1):
            raise ValueError("SWE3_ASSIGNED_OBLIGATIONS_REQUIRED" if cases or split_count > 2 else "SWE3_ONE_NEW_OBLIGATION_REQUIRED")
        allowed["items"] = added | ({target} if kind == "SPLIT_USPEC" else set())
        if kind == "SPLIT_USPEC" and (
            target not in after["items"] or after["items"][target]["statement"] == before["items"][target]["statement"]
        ):
            raise ValueError("SWE3_SPLIT_REQUIRES_TWO_ATOMIC_STATEMENTS" if split_count == 2 else "SWE3_ASSIGNED_OBLIGATIONS_REQUIRED")
    elif kind == "CONTRACT":
        allowed["operations"].add(target)
    elif kind == "VIEW":
        allowed["views"].add(target)
        if joined:
            allowed["items"].add(joined["item"])
    elif kind == "UNIT":
        allowed["views"].update(target + "-" + k for k in ("activity", "state"))
    if any(set(changes[g]) - allowed[g] for g in changes):
        raise ValueError("SWE3_CORRECTION_CHANGED_PROTECTED_WORK")
    if kind in SPEC_ACTIONS | {"CONTRACT", "VIEW"} and not any(changes.values()):
        raise ValueError("SWE3_CORRECTION_DID_NOT_CHANGE_ITS_SUBJECT")
    excerpts = {}
    if cases:
        corrected = {key: after["items"][key] for key in changes["items"]}
        excerpts = {"new_statements": {key: row["statement"] for key, row in corrected.items()}}
    elif kind == "SPLIT_USPEC":
        corrected = {key: after["items"][key] for key in changes["items"]}
        reference = "both_statements" if split_count == 2 else "split_statements"
        excerpts = {reference: {key: row["statement"] for key, row in corrected.items()}}
    elif kind in {"USPEC", "ADD_USPEC"}:
        item = changes["items"][0]
        corrected = after["items"][item]
        previous = before["items"].get(item, {})
        excerpts = {key: value for key, value in corrected.items() if previous.get(key) != value}
    elif kind == "CONTRACT":
        corrected = after["operations"][target]["detailed_design"]
    elif kind == "VIEW":
        corrected = (ws / after["views"][target]["path"]).read_text()
        if previous_baseline is not None:
            previous = (previous_baseline / before["views"][target]["path"]).read_text()
            excerpts = changed_view_excerpts(previous, corrected)
        if joined:
            if changes["items"] != [joined["item"]] or changes["views"] != [target]:
                raise ValueError("SWE3_JOINED_REWORK_INCOMPLETE")
            corrected = {"diagram": corrected, "specification": after["items"][joined["item"]]}
            excerpts = {"both_corrections": {"diagram_changes": excerpts, "specification": corrected["specification"]}}
    elif kind == "UNIT":
        definitions = read(root / "stages/decomposition.json")["evidence"]["answer"]["units"]
        corrected = next(x for x in definitions if x["id"] == target)
    elif kind == "DECISION":
        corrected = read(ws / "workproducts/SWE.3/decision_edits.json")[-1]["after"]
    else:
        from . import swe3_vendor

        corrected = read(ws / swe3_vendor.REPORT)
    payload = corrected if isinstance(corrected, str) else canonical_json(corrected).decode()
    build = evidence["summary"]["compile"]
    tool_results = {
        "build": build["status"],
        "delivery_checks": evidence["summary"]["delivered_checks"],
        "baseline": evidence["baseline"],
    }
    instruction = "Quote only an exact excerpt from the corrected artifact."
    fields = {"corrected_excerpt": T}
    sources = [
        tasks.source("corrected-artifact", payload),
        tasks.source("verified-tools", tool_results),
        tasks.source("scope-comparison", changes),
    ]
    if not stamp.get("repair_brief"):
        sources = [tasks.source("finding", finding), tasks.source("planned-checks", plan), *sources]
    if excerpts:
        if joined:
            instruction = "Select both_corrections and verify both scoped corrections against their original findings."
        elif cases:
            instruction = "Select new_statements from exact-corrected-excerpts and explain how each assigned case is covered."
        elif kind == "SPLIT_USPEC":
            instruction = ("Select both_statements from exact-corrected-excerpts and explain how both original obligations are covered."
                           if split_count == 2 else "Select split_statements and explain how each assigned obligation is covered.")
        elif kind == "VIEW":
            instruction = "Select the exact changed diagram line or deletion anchor from exact-corrected-excerpts."
        else:
            instruction = "Select the exact changed field from exact-corrected-excerpts that proves the fix."
        fields = {"corrected_excerpt_ref": {"type": "string", "enum": sorted(excerpts)}}
        sources.append(tasks.source("exact-corrected-excerpts", excerpts))

    def checked(doc):
        if excerpts:
            if doc.get("corrected_excerpt_ref") not in excerpts:
                return ["SWE3_AUTHOR_CHECKLIST_EXCERPT:select a supplied changed field"]
            return []
        excerpt = " ".join(doc["corrected_excerpt"].split())
        if len(excerpt) < 8 or excerpt not in " ".join(payload.split()):
            return ["SWE3_AUTHOR_CHECKLIST_EXCERPT:quote the actual corrected artifact"]
        return []

    receipt = runner.perform(
        "author",
        "complete-checklist-" + identity(finding["finding_id"])[:16],
        "Check off this single finding before inspection. Identify the source authority used. " + instruction + " "
        "Explain the observer or test that demonstrates the fix on the supplied candidate. "
        "Confirm which neighboring approvals were protected using the supplied comparison. State the actual "
        "remaining limitation if the evidence supports only a partial correction.",
        sources,
        tasks.obj(authority=T, **fields, observed_result=T, protected_evidence=T),
        checked,
        repair={**stamp, "verified_candidate": evidence["baseline"]},
    )
    return receipt["receipt_sha256"]


def oracle_locator_repair(finding, item):
    action = finding.get("required_action", finding.get("action", "")).strip()
    match = re.fullmatch(
        r"Replace the oracle locator '([^']+)' with '([^']+)'(?: to match the actual delivered [^.;\n]+)?\.?",
        action, re.I,
    )
    if not match or match[1] == match[2] or item["oracle"].count(match[1]) != 1:
        return None
    return item["oracle"].replace(match[1], match[2], 1)


def duplicate_oracle_word_repair(finding, item):
    """Keep an independently assigned duplicate-word deletion confined to its oracle."""
    spec = finding.get("scope_id", "")
    if (finding.get("check") != "IQ-11" or finding.get("classification") != "PRESENTATION"
            or finding.get("work_product") != "USPEC" or not spec
            or finding.get("target", "").split()[:1] != [spec]):
        return None
    action = finding.get("required_action", finding.get("action", "")).strip()
    match = re.fullmatch(
        rf"(?i:Replace) '([a-z]+) \1' (?i:with) '\1'(?: \((?i:or) '[a-z]+'\))?"
        rf" (?i:in the oracle(?: text)? of) {re.escape(spec)}\.?",
        action,
    )
    if not match:
        return None
    word = match[1]
    repetitions = re.compile(rf"\b{re.escape(word)}(?:[ \t]+{re.escape(word)})+\b")
    if repetitions.findall(item["oracle"]) != [f"{word} {word}"]:
        return None
    return repetitions.sub(word, item["oracle"], count=1)


def digest_scope_repair(finding, item, operation, bundle):
    """Keep a fingerprint-only correction within the assigned source authority field."""
    action = finding.get("required_action", finding.get("action", ""))
    if (finding.get("check") != "IQ-12" or not re.search(r"\b(?:sha[- ]?256|hash)\b", action, re.I)
            or not re.search(r"\b(?:scope|excerpt|full[- ]file)\b", action, re.I)
            or "authority" not in finding.get("target", "").casefold()):
        return None
    if not review.specification_digest_evidence(bundle, item["operation"], operation, item):
        return None
    return f"{item['authority']}. The complete delivered file SHA-256 is {operation['source_sha256']}."


def terminology_repair(finding, item, *, registers=()):
    if finding.get("classification") != "PRESENTATION":
        return None
    action = finding.get("required_action", finding.get("action", "")).strip()
    name = r"[A-Za-z][A-Za-z0-9_]*"
    sequence = rf"{name}(?:/{name})*"
    note = r"(?: \([^'()\n]*\))?"
    match = re.fullmatch(
        rf"Replace '({name})' with '({sequence})'{note}(?: or '({sequence})'{note})?"
        r" in both the statement and the oracle(?: to [^.;\n]+)?\.?",
        action, re.I,
    )
    if not match:
        return None
    prior = re.compile(rf"\b{re.escape(match[1])}\b")
    if any(len(prior.findall(item[field])) != 1 for field in ("statement", "oracle")):
        return None
    quote = finding.get("quotation", "")
    cited = set(re.findall(rf"\b{name}\b", quote))
    for stem, first, last in re.findall(r"\b([A-Z][A-Z0-9_]*?)([0-9]{1,3})-([0-9]{1,3})\b", quote):
        begin, end = int(first), int(last)
        if 0 < end - begin <= 16:
            cited.update(f"{stem}{index}" for index in range(begin, end + 1))
    choices = set()
    scoped_families = {re.sub(r"\d+$", "", register) for register in registers}
    for term in match.groups()[1:]:
        if term and term != match[1] and set(term.split("/")) <= cited:
            scoped = "/".join(part for part in term.split("/")
                              if re.sub(r"\d+$", "", part) not in scoped_families or part in registers)
            if scoped:
                choices.add(scoped)
    return (match[1], sorted(choices)) if choices else None


def repair_one(ws, root, order, bundle, runner, finding, plan, stamp):
    scope, actions = inputs_for(ws, order, finding, bundle)
    kind, target = plan["action"], plan["target"]
    if target not in actions[kind]:
        raise ValueError("SWE3_FIX_OUTSIDE_FINDING_SCOPE")
    design_rows = read(root / "stages/detailed_design.json")["evidence"]
    specification = read(root / "stages/specification.json")["evidence"]
    decomposition = read(root / "stages/decomposition.json")["evidence"]
    if kind in {"USPEC", "SPLIT_USPEC"}:
        op = scope["items"][target]["operation"]
    elif kind in ("CONTRACT", "ADD_USPEC", "CODE"):
        op = target
    else:
        op = None
    unit = next(
        (
            u
            for u in order["units"]
            if op in {x["operation"] for x in u["operations"]} or u["id"] == target or target.startswith(u["id"] + "-")
        ),
        None,
    )
    if kind in SPEC_ACTIONS:
        row = specification[op]
        items = list(row["answer"]["items"])
        keys = [key for key, v in scope["items"].items() if v["operation"] == op]
        idx = len(items) if kind == "ADD_USPEC" else sorted(keys).index(target)
        source = design.operation_sources(bundle, op)
        direct = {r["id"] for r in source["direct"]}
        item_schema = design.spec_item_schema(direct)
        split = kind == "SPLIT_USPEC"
        split_count = assigned_split_count(finding) if split else 2
        cases = set_addition_cases(finding, op) if kind == "ADD_USPEC" else {}
        single_item = kind == "USPEC" and finding["group"] == "items"
        oracle_only = single_item and assigned_oracle_only(finding)
        word_edit = duplicate_oracle_word_repair(finding, items[idx]) if single_item else None
        oracle_edit = (word_edit or oracle_locator_repair(finding, items[idx])) if single_item else None
        authority_edit = (
            digest_scope_repair(finding, scope["items"][target], scope["operations"][op], bundle)
            if single_item and not oracle_only and oracle_edit is None else None
        )
        rule = swe3_module.rules(bundle).get("register_scope")
        registers = (
            design.register_scope(bundle, op, rule)
            if single_item and rule and re.search(rule["mention_pattern"], finding.get("action", "")) else ()
        )
        terminology = (terminology_repair(finding, items[idx], registers=registers)
                       if single_item and not oracle_only and oracle_edit is None and authority_edit is None else None)

        def revision(answer):
            if oracle_edit is not None or oracle_only:
                if oracle_edit is not None and answer["oracle"] != oracle_edit:
                    if word_edit is not None:
                        raise ValueError("SWE3_ORACLE_WORD_ONLY:remove only the assigned duplicate word")
                    raise ValueError("SWE3_ORACLE_LOCATOR_ONLY:replace only the assigned locator and preserve all other text")
                amended = [{**items[idx], "oracle": answer["oracle"]}]
            elif authority_edit is not None:
                if answer["authority"] != authority_edit:
                    raise ValueError("SWE3_USPEC_AUTHORITY_ONLY:use the verified digest scopes and preserve the obligation")
                amended = [{**items[idx], "authority": answer["authority"]}]
            elif terminology:
                token, choices = terminology
                replacement = answer["replacement"]
                if replacement not in choices:
                    raise ValueError("SWE3_USPEC_TERMINOLOGY:select a spelling supported by the inspector's cited evidence")
                amended = [{**items[idx], **{field: re.sub(rf"\b{re.escape(token)}\b", replacement, items[idx][field])
                                             for field in ("statement", "oracle")}}]
            elif split:
                supplied = [answer["first"], answer["second"]] if split_count == 2 else answer["items"]
                if len(supplied) != split_count:
                    raise ValueError(f"SWE3_ASSIGNED_OBLIGATIONS_REQUIRED:provide all {split_count} assigned items")
                amended = [design.spec_item(op, fields, source.get("code")) for fields in supplied]
            elif cases:
                if set(answer) != cases.keys():
                    raise ValueError("SWE3_ASSIGNED_OBLIGATIONS_REQUIRED:provide one source-backed item for each assigned case")
                amended = [design.spec_item(op, answer[key], source.get("code")) for key in cases]
            else:
                amended = [design.spec_item(op, answer, source.get("code"))]
            changed = list(items)
            changed[idx:idx + 1] = amended if cases else amended[:1]
            if split:
                parents = set(items[idx]["requirements"])
                if amended[0]["statement"] == items[idx]["statement"] or set().union(
                    *(item["requirements"] for item in amended)
                ) != parents:
                    issue = "SWE3_SPLIT_REQUIRES_TWO_ATOMIC_STATEMENTS" if split_count == 2 else "SWE3_ASSIGNED_OBLIGATIONS_REQUIRED"
                    raise ValueError(f"{issue}:replace the assigned statement and retain the exact set of allocated parents")
                changed.extend(amended[1:])
            return amended, changed

        def check(answer):
            try:
                amended, changed = revision(answer)
            except ValueError as exc:
                return [str(exc)]
            issues = design.specification_issues(
                op, direct, {"items": changed}, scenario=source.get("scenario", {}).get("element"), amended_items=amended,
            )
            for item in amended:
                issues.extend(design.specification_authority_issues(bundle, op, item, source.get("code")))
                issues.extend(design.specification_behavior_issues(bundle, op, item, source.get("code")))
            return issues

        sources = [
            *design.op_material(bundle, unit, op),
            tasks.source("prior-item", items[idx] if idx < len(items) else {}),
            tasks.source("current-contract", design_rows["operations"][op]["answer"]),
        ]
        if idx < len(items) and (claims := design.register_clear_claims(bundle, op, items[idx])):
            sources.append(tasks.source(design.REGISTER_CLEAR_EVIDENCE, claims))
        if word_edit is not None:
            prompt = ("Apply the independent editorial correction to the assigned oracle only. "
                      "Return the supplied oracle with the duplicated word removed.")
            sources.append(tasks.source("corrected-oracle-wording", word_edit))
            schema = tasks.obj(oracle={"type": "string", "enum": [word_edit]})
        elif oracle_edit is not None:
            prompt = "Apply only the assigned locator replacement. Return the complete oracle with its observation and expected result unchanged."
            sources.append(tasks.source("requested-oracle-locator-replacement", oracle_edit))
            schema = tasks.obj(oracle=T)
        elif authority_edit is not None:
            prompt = ("Select the verified source authority for the assigned traceability finding. "
                      "The factory preserves the statement, test oracle and parent allocation.")
            sources.append(tasks.source("verified-typed-authority", authority_edit))
            schema = tasks.obj(authority={"type": "string", "enum": [authority_edit]})
        elif terminology:
            token, choices = terminology
            prompt = ("Select the source-defined register terminology for the assigned item. The factory changes only "
                      "that term in its statement and test oracle. Preserve the technical obligation and parent allocation.")
            terms = {"prior": token, "choices": choices, "evidence": finding["quotation"]}
            if registers:
                terms["applicable_register_definitions"] = {"path": rule["manual"], "section": rule["section"],
                                                             "registers": sorted(registers)}
            sources.append(tasks.source("requested-terminology-replacement", terms))
            schema = tasks.obj(replacement={"type": "string", "enum": choices})
        elif oracle_only:
            prompt = ("Correct only the test oracle for the assigned item. Use the fixed statement and delivered evidence "
                      "to align both the test setup and expected observation. Keep the condition, obligation, authority "
                      "and allocated parents unchanged. Return the complete corrected oracle.")
            schema = tasks.obj(oracle=T)
        elif cases:
            prompt = (
                "Add one separately observable EARS obligation for each listed case of this single operation. "
                "Use the supplied C, hardware authorities and allocated requirements. Document the actual caller "
                "preconditions and implemented limits. Preserve every existing specification and keep unsupported "
                "inputs outside the guaranteed outcomes. Each new case needs its own verification oracle. "
            ) + design.EARS_FORMAT
            sources.extend((tasks.source("assigned-completeness-cases", cases), tasks.source("existing-specifications", items)))
            schema = tasks.obj(**dict.fromkeys(cases, item_schema))
        elif split_count > 2:
            prompt = (f"Provide all {split_count} independently verifiable obligations assigned by the inspector. "
                      "The first keeps the original ID. Append the other items after the existing specifications for this operation. "
                      "Give each item its own oracle and preserve the exact parent allocation across all items. " + design.EARS_FORMAT)
            schema = tasks.obj(items={**tasks.array(item_schema, split_count), "maxItems": split_count})
        else:
            prompt = (
                "Complete this atomicity finding by giving the two separate EARS obligations already in the assigned USPEC. "
                "The first keeps the original ID. The second receives a new ID at the end of the same operation. Give each "
                "its test oracle and retain their original parent allocation across both items. " if split else
                "Complete exactly the assigned checklist. Write one technical EARS item and its test oracle against the "
                "given source authority. Retain the exact operation as its EARS subject. Link the SWRs this item actually "
                "refines. For an architecture-derived item cite the approved scenario and keep the requirements list empty. "
            ) + design.EARS_FORMAT
            schema = tasks.obj(first=item_schema, second=item_schema) if split else item_schema
        doc = runner.perform("author", f"repair-{op}-uspec", prompt, sources, schema, check, repair=stamp)
        _, items = revision(doc["answer"])
        new = {k: v for k, v in row.items() if k not in ("answer", "receipt_sha256")}
        new.update(answer={"items": items}, revision_receipt=doc["receipt_sha256"], prior_receipt=row["receipt_sha256"])
        specification[op] = {**new, "receipt_sha256": identity(new)}
        write_stage(root, order, "specification", specification)
    elif kind == "CONTRACT":
        design_rows["operations"][op] = design.design_operation(
            runner, bundle, unit, op, {**stamp, "prior": design_rows["operations"][op]["answer"]}
        )
        write_stage(root, order, "detailed_design", design_rows)
    elif kind == "VIEW":
        if unit is not None:
            view = target[len(unit["id"]) + 1 :]
            contracts = {r["operation"]: design_rows["operations"][r["operation"]]["answer"] for r in unit["operations"]}
            spelling = (design_rows["views"][target], finding.get("action", "")) if view == "sequence" else None
            doc = design.design_view(runner, unit, view, contracts, repair=stamp, bundle=bundle,
                                     **({"prior_spelling": spelling} if spelling else {}))
        else:
            component = target.removesuffix("-static")
            members = [u for u in order["units"] if u["component"] == component]
            doc = design.design_view(
                runner,
                {"id": component, "responsibility": "Component static relationships"},
                "static",
                members,
                architecture=bundle["handoff"]["design"]["interfaces"],
                repair=stamp,
            )
        design_rows["views"][target] = doc
        write_stage(root, order, "detailed_design", design_rows)
    elif kind == "UNIT":
        definition = next(x for x in decomposition["answer"]["units"] if x["id"] == unit["id"])
        schema = tasks.obj(
            rationale=T,
            private_collaborators=T,
            view_selection=T,
            needs_activity={"type": "boolean"},
            needs_state={"type": "boolean"},
        )
        doc = runner.perform(
            "author",
            "repair-unit-" + unit["id"],
            "Correct this unit's rationale or view applicability. "
            "Preserve ownership of all allocated operations and justify the choices from the architecture.",
            [
                tasks.source("scope", unit),
                tasks.source("current", definition),
                tasks.source("interfaces", bundle["handoff"]["design"]["interfaces"]),
            ],
            schema,
            lambda _: [],
            repair=stamp,
        )
        definition.update(doc["answer"])
        contracts = {r["operation"]: design_rows["operations"][r["operation"]]["answer"] for r in unit["operations"]}
        for view in ("state", "activity"):
            key = unit["id"] + "-" + view
            if definition["needs_" + view] and key not in design_rows["views"]:
                design_rows["views"][key] = design.design_view(runner, unit, view, contracts, repair=stamp, bundle=bundle)
        write_stage(root, order, "detailed_design", design_rows)
        revised = {k: v for k, v in decomposition.items() if k != "receipt_sha256"}
        revised["revision_receipt"] = doc["receipt_sha256"]
        write_stage(root, order, "decomposition", {**revised, "receipt_sha256": identity(revised)})
    elif kind == "DECISION":
        txt = (ws / gate.REPORT).read_text()

        def checked(patch):
            if txt.count(patch["before"]) != 1 or patch["before"] == patch["after"]:
                return ["SWE3_EDIT_MUST_SELECT_ONE_CHANGED_EXCERPT"]
            if finding["group"] == "presentation" and patch["before"] not in finding["quotation"]:
                return ["SWE3_EDITORIAL_EDIT_SCOPE:edit only the exact excerpt cited by the assigned finding"]
            return []

        doc = runner.perform(
            "author",
            "repair-decision",
            "Provide one exact, minimal replacement in the decision record. "
            "Keep source authorities, protected facts, trace identifiers, and every unrelated decision intact."
            + (" Choose the text to replace within the assigned inspector quotation." if finding["group"] == "presentation" else ""),
            [tasks.source(gate.REPORT, txt)],
            tasks.obj(before=T, after=T),
            checked,
            repair=stamp,
        )
        edits = ws / "workproducts/SWE.3/decision_edits.json"
        previous = read(edits) if edits.is_file() else []
        tasks.save(edits, [*previous, {**doc["answer"], "finding": finding["finding_id"], "receipt": doc["receipt_sha256"]}])
    else:
        from . import swe3_vendor

        swe3_vendor.repair(ws, root, order, bundle, runner, op, stamp)


def previous_attempts(history, finding):
    """Keep the evidence from the most recent comparisons of the assigned finding."""
    fields = ("outcome", "accepted", "closed", "introduced", "lost_approvals", "decision_sha256")
    return [{key: row[key] for key in fields} for row in history if row["finding"] == finding][-2:]


def finding_view(row, views):
    """Resolve an exact leading view key and reject targets that refer to several views."""
    if row["work_product"] != "VIEW":
        return None
    fields = row["target"].split(maxsplit=1)
    if not fields or fields[0] not in views:
        return None
    view = fields[0]
    if len(fields) == 1:
        return view
    locator = fields[1]
    if not re.match(r"(?:plantuml\b|\(E[0-9]+\b)", locator, re.I):
        return None
    if set(re.findall(r"[A-Za-z0-9_-]+", locator)) & (views.keys() - {view}):
        return None
    return view


def editorial_progress(runner, previous, current, finding, parent, trial):
    if (finding["group"] != "presentation" or previous["holds"] or current["holds"]
            or previous["inventory"] != current["inventory"] or previous["approved"] != current["approved"]
            or previous["baseline_hash"] == current["baseline_hash"]
            or previous["inspection_id"] == current["inspection_id"] or len(previous["findings"]) != 1
            or len(current["findings"]) != 1 or current["findings"][0]["finding_id"] != finding["finding_id"]):
        return None
    observed = gate.editorial_occurrence_replaced(finding, current["findings"][0], parent, trial)
    if not observed or observed["edit"]["finding"] != finding["finding_id"]:
        return None
    task = gate.editorial_repair_task(observed)
    after = observed["edit"]["after"]

    def checked(answer):
        quoted = answer["excerpt"].strip()
        return [] if quoted and quoted in after else ["SWE3_EDITORIAL_CLOSURE_CITATION:cite the changed excerpt"]

    receipt = runner.perform(
        "inspector", task, "Check whether the assigned editorial defect was corrected without changing the technical meaning. "
        "Assess the before and after text against the original finding. Issue PASS only for the exact repaired occurrence. "
        "Cite the corrected text. The separate editorial occurrence remains open under its own citation.",
        [tasks.source("original-editorial-finding", finding), tasks.source("verified-editorial-change", observed)],
        tasks.obj(status={"type": "string", "enum": ["PASS", "FINDING"]}, excerpt=T, evaluation=T), checked,
    )
    if receipt["answer"]["status"] != "PASS":
        return None
    return {**observed, "closure_receipt": receipt["receipt_sha256"]}


def unchanged_view_blocker(decision, current, revised, before_views, after_views):
    """Rework an existing held diagram finding before repeating an independently resolved correction."""
    assigned = decision["finding"]
    introduced = set(decision["introduced"])
    if decision["accepted"] or assigned not in decision["closed"] or not introduced:
        return None
    if introduced != set(decision["lost_approvals"]):
        return None
    revised_findings = {row["finding_id"]: row for row in revised["findings"]}
    targets = {finding_view(revised_findings[key], before_views) for key in introduced}
    if len(targets) != 1 or None in targets:
        return None
    view = next(iter(targets))
    if before_views[view] != after_views.get(view):
        return None
    held = set(current["holds"]) & set(revised["holds"])
    for row in sorted(current["findings"], key=lambda item: item["finding_id"]):
        key = row["finding_id"]
        if key == assigned or key not in held:
            continue
        retained = revised_findings[key]
        if finding_view(row, before_views) == finding_view(retained, before_views) == view:
            return {"finding": key, "unchanged_view": view, "previous_receipt": row["receipt"],
                    "reinspection_receipt": retained["receipt"]}
    return None


def joined_rework_scope(first, second, current, before, item_trial, view_trial, view_findings):
    """Recognize two repairs that closed their own findings while exposing the other's unchanged artifact."""
    earlier = first.get("next_existing_blocker", {})
    view = earlier.get("unchanged_view")
    assigned = {row["finding_id"]: row for row in current["findings"]}
    item_finding = assigned.get(first["finding"], {})
    item = item_finding.get("scope_id")
    if not view or item_finding.get("group") != "items" or item not in before["items"]:
        return None
    if not all(
        not row["accepted"] and row["finding"] in row["closed"] and row["introduced"]
        and set(row["introduced"]) == set(row["lost_approvals"])
        for row in (first, second)
    ):
        return None
    if (first["parent"] != second["parent"] or earlier.get("finding") != second["finding"]
            or first["finding"] not in current["holds"] or second["finding"] not in current["holds"]):
        return None
    if (semantic_changes(before, item_trial) != {"items": [item], "operations": [], "views": []}
            or semantic_changes(before, view_trial) != {"items": [], "operations": [], "views": [view]}):
        return None
    latest = {row["finding_id"]: row for row in view_findings}
    original_item = " ".join(canonical_json(before["items"][item]).decode().split())
    for key in second["introduced"]:
        row = latest.get(key, {})
        quote = " ".join(row.get("quotation", "").split())
        if (row.get("work_product") != "USPEC" or row.get("target", "").split()[:1] != [item]
                or not quote or quote not in original_item):
            return None
    return {"item": item, "operation": before["items"][item]["operation"], "view": view}


def verified_joined_rework(root, order, criteria, state, current, workspace):
    """Read only sealed trials and retain the original independent and author attribution."""
    history = state["history"]
    if len(history) < 2:
        return None
    first, second = history[-2:]
    if (first.get("next_existing_blocker", {}).get("finding") != second["finding"]
            or second["accepted"] or second["parent"] != state["baseline"]):
        return None
    gate.rework_handoff(root, order, {
        "root": state["root"], "baseline": state["baseline"], "attempts": len(history),
        "closed": sum(len(row["closed"]) for row in history if row["accepted"]),
    })
    interface = "workproducts/SWE.3/operation_interfaces.json"
    trials = [root / "revisions" / f"{number:05d}" / "detailed-design"
              for number in (len(history) - 1, len(history))]
    snapshots = [trial / "baselines" / row["trial"] for trial, row in zip(trials, (first, second))]
    for snapshot in snapshots:
        if snapshot.is_symlink() or not snapshot.resolve().is_relative_to(root.resolve()):
            raise ValueError("SWE3_JOINED_REWORK_BASELINE_PATH")
        gate.verify_baseline(snapshot, order)
    second_review = read(trials[1] / "stages/independent_review.json")["evidence"]
    view_findings = gate.assessment(snapshots[1], root, order, criteria, second_review)["findings"]
    item_trial, view_trial = (read(snapshot / interface) for snapshot in snapshots)
    accepted = root / state["root"] / "baselines" / state["baseline"]
    before = read(accepted / interface)
    if before != read(workspace / interface):
        raise ValueError("SWE3_JOINED_REWORK_PARENT_CHANGED")
    scope = joined_rework_scope(first, second, current, before, item_trial, view_trial, view_findings)
    if not scope:
        return None
    proof = []
    for trial, comparison, action, target, stage in (
        (trials[0], first, "USPEC", scope["item"], "specification"),
        (trials[1], second, "VIEW", scope["view"], "detailed_design"),
    ):
        task_suffix = identity(comparison["finding"])[:16]
        for name, receipt in (("finding-checklist", comparison["checklist"]), ("complete-checklist", comparison["author_checkoff"])):
            task = f"{name}-{task_suffix}"
            verified = [
                row for path in (root / "tasks" / task).glob("*.json")
                if re.fullmatch(r"[a-f0-9]{64}", path.stem) and (row := tasks.checked_receipt(path, path.stem))
                and row["receipt_sha256"] == receipt and row["task"] == task
                and row["role"] == "swe3-author" and row["model"] == order["roles"]["author"]
            ]
            if len(verified) != 1 or (name == "finding-checklist" and (
                verified[0]["answer"]["action"] != action or verified[0]["answer"]["target"] != target
            )):
                return None
        record = read(trial / "stages" / (stage + ".json"))
        if record["order"] != order["order_sha256"] or record["stage"] != stage or record["sha256"] != identity(record["evidence"]):
            return None
        proof.append((comparison, record["evidence"]))
    scope["findings"] = [row["finding"] for row, _ in proof]
    scope["comparisons"] = [row["decision_sha256"] for row, _ in proof]
    specification, view = proof[0][1][scope["operation"]], proof[1][1]["views"][scope["view"]]
    frozen_items = [
        {k: v for k, v in row.items() if k not in ("unit", "operation", "scenario", "relation")}
        for _, row in sorted(item_trial["items"].items()) if row["operation"] == scope["operation"]
    ]
    frozen_view = view_trial["views"][scope["view"]]
    for record in (specification, view):
        if identity({k: v for k, v in record.items() if k != "receipt_sha256"}) != record["receipt_sha256"]:
            return None
    expected_diagram = design.diagram_source(view["answer"]).strip() + "\n"
    if (specification["answer"]["items"] != frozen_items or frozen_view["rationale"] != view["answer"]["rationale"]
            or frozen_view["sha256"] != sha256_bytes(expected_diagram.encode())):
        return None
    return scope, specification, view


def apply_joined_rework(detail, order, joined):
    scope, specification, view = joined
    specs = read(detail / "stages/specification.json")["evidence"]
    specs[scope["operation"]] = specification
    write_stage(detail, order, "specification", specs)
    design_rows = read(detail / "stages/detailed_design.json")["evidence"]
    design_rows["views"][scope["view"]] = view
    write_stage(detail, order, "detailed_design", design_rows)


def run(ws, root, order, bundle, criteria, runner):
    from ..common import REPO_ROOT
    from .swe3_phase import publish

    phase = load_yaml(SCOPES)
    parent = load_yaml(REPO_ROOT / phase["base_checklist"])
    limit = load_yaml(REPO_ROOT / parent["extends"]["path"])["policy"]["maximum_rework_cycles"]
    if type(limit) is not int or limit < 1:
        raise ValueError("SWE3_NO_PROGRESS_LIMIT_UNAVAILABLE")
    original = read(root / "stages/independent_review.json")["evidence"]
    ledger_path = root / "rework-progress.json"
    initial = gate.assessment(ws, root, order, criteria, original)
    if ledger_path.is_file():
        state = read(ledger_path)
        if (
            state["order"] != order["order_sha256"]
            or state["initial"] != initial["inspection_sha256"]
            or identity({k: v for k, v in state.items() if k != "seal"}) != state["seal"]
        ):
            raise ValueError("SWE3_REWORK_CHECKPOINT_CHANGED")
    else:
        state = {
            "order": order["order_sha256"],
            "initial": initial["inspection_sha256"],
            "history": [],
            "root": "",
            "baseline": original["baseline"],
            "unproductive": 0,
            "target": None,
        }
    while True:
        base = root / state["root"] if state["root"] else root
        current_ws = base.parent / "workspace"
        inspected = read(base / "stages/independent_review.json")["evidence"]
        gate.verify_baseline(base / "baselines" / state["baseline"], order)
        current = gate.assessment(current_ws, root, order, criteria, inspected)
        if not current["findings"] or state["unproductive"] >= limit:
            stop = (
                None
                if not current["findings"]
                else {
                    "reason_code": "NO_VERIFIED_PROGRESS",
                    "inspection_sha256": current["inspection_sha256"],
                    "limit": limit,
                    "completed": state["unproductive"],
                    "comparisons": [r["decision_sha256"] for r in state["history"][-limit:]],
                }
            )
            return {
                "root": state["root"],
                "baseline": state["baseline"],
                "assessment": current["inspection_sha256"],
                "stop": stop,
                "attempts": len(state["history"]),
                "closed": sum(len(r["closed"]) for r in state["history"] if r["accepted"]),
            }
        number = len(state["history"]) + 1
        gaps = {x["finding_id"]: x for x in current["findings"]}
        target = (
            state.get("target") if state.get("target") in gaps else sorted(gaps, key=lambda k: (k not in current["holds"], k))[0]
        )
        finding = gaps[target]
        joined = verified_joined_rework(root, order, criteria, state, current, current_ws)
        if joined and joined[0]["findings"][1] != target:
            joined = None
        joined_scope = joined[0] if joined else None
        publish(
            root,
            "rework",
            "RUNNING",
            len(initial["findings"]) - len(gaps),
            len(initial["findings"]),
            finding=target,
            attempt=number,
            baseline=state["baseline"],
        )
        effort, detail = copy_candidate(current_ws, root, state, number)
        # C2a.3a: the stage runner's workspace is the original registered workspace; the copy is engineering only.
        origin = getattr(runner, "ws", None)
        local = tasks.TaskRunner(effort, root, order["profile"], criteria["sha256"], runner.previous,
                                 **({"native_origin": origin} if origin is not None else {}))
        interfaces, permitted = inputs_for(current_ws, order, finding, bundle)
        repair_brief = item_repair_brief(finding, interfaces, criteria)
        joined_material = []
        if joined_scope:
            permitted = {"VIEW": {joined_scope["view"]}}
            joined_material = [tasks.source("verified-local-repairs", joined_scope)]
        options = {k: sorted(v) for k, v in permitted.items() if v}
        comparisons = previous_attempts(state["history"], target)
        split = "SPLIT_USPEC" in options
        split_count = assigned_split_count(finding) if split else 2
        grouped_addition = any(set_addition_cases(finding, op) for op in permitted.get("ADD_USPEC", ()))
        plan_schema = scoped_checklist_schema(options)

        def verify_plan(answer, permitted=permitted):
            if answer["target"] not in permitted.get(answer["action"], set()):
                return ["SWE3_CHECKLIST_TARGET:select one supplied exact target for the chosen action"]
            if answer["action"] == "CONTRACT":
                source = bundle["catalog"][answer["target"]]
                current = effort / source["path"]
                if current.is_file() and sha256_file(current) == source["sha256"]:
                    return design.contract_return_claim_issues(source["text"], answer["correction"], answer["expected_check"])
            return []

        plan = local.perform(
            "author",
            "finding-checklist-" + identity(target)[:16],
            "Plan one localized correction for the inspector's finding. Use the supplied quote and source locator "
            "to identify the defect. Give its exact unit, item, operation or view "
            "from the inventory. Name the source authority, the smallest change, the observable verification to run, "
            "and the neighboring approved evidence that must remain fixed. Select a listed action and its exact listed target."
            + (" For an omitted requirement select ADD_USPEC." if "ADD_USPEC" in options else "")
            + (" For an existing obligation select USPEC." if "USPEC" in options else "")
            + (" When documenting a vendor coding-rule deviation or tool limitation, select DECISION and cite the observed evidence."
               if "DECISION" in options else "")
            + (" Use CODE only for a proven hardware disagreement at a permitted target." if "CODE" in options else "")
            + (f" To split the assigned compound item into {split_count if split_count > 2 else 'two'} atomic obligations, "
               "select SPLIT_USPEC and its exact ID."
               if split else "")
            + (" Use ADD_USPEC for all listed omissions of the named operation. Use DECISION if the supplied sources "
               "justify leaving one or more cases outside the operation's requirements."
               if grouped_addition else "")
            + (" Select the supplied view for the two linked findings. The factory can replay the previous isolated "
               "corrections jointly. Verify the review evidence for both changes against the same parent baseline."
               if joined_scope else "")
            + (" Use the previous comparisons to retain proven parts of the correction and account for specific "
               "regressions. Keep unrelated work fixed and report any issue outside the assigned scope."
               if comparisons else ""),
            [
                tasks.source("assigned-repair-brief", repair_brief) if repair_brief else tasks.source("finding", finding),
                tasks.source("valid-repair-targets", options),
                tasks.source("previous-comparisons", comparisons),
                *joined_material,
            ],
            plan_schema,
            verify_plan,
        )
        stamp = {
            "finding": finding,
            "plan": plan["answer"],
            "checklist_receipt": plan["receipt_sha256"],
            "baseline": state["baseline"],
            "attempt": number,
        }
        if comparisons:
            stamp["previous_comparisons"] = comparisons
        if repair_brief:
            stamp["repair_brief"] = repair_brief
        if joined_scope:
            stamp["joined_rework"] = joined_scope
        completed = detail / "validated-candidate.json"
        if not completed.exists():
            authored = detail / "authored-candidate.json"
            if not authored.is_file():
                tasks.save(detail / "editing.json", {"checklist": plan["receipt_sha256"]})
                if joined:
                    apply_joined_rework(detail, order, joined)
                else:
                    repair_one(effort, detail, order, bundle, local, finding, plan["answer"], stamp)
                tasks.save(authored, {"checklist": plan["receipt_sha256"], "parent": state["baseline"]})
            if read(authored) != {"checklist": plan["receipt_sha256"], "parent": state["baseline"]}:
                raise ValueError("SWE3_AUTHORED_CANDIDATE_MISMATCH")
            build = verify.construction(effort, detail, order, bundle)
            write_stage(detail, order, "construction", build)
            evidence = verify.verification(effort, detail, order, bundle)
            evidence["baseline"] = verify.freeze(effort, detail, order)
            if evidence["baseline"] == state["baseline"]:
                raise ValueError("SWE3_CORRECTION_GENERATED_NO_CHANGED_BASELINE:" + target)
            write_stage(detail, order, "verification", evidence)
            tasks.save(completed, {"checklist": plan["receipt_sha256"], "baseline": evidence["baseline"]})
        evidence = read(detail / "stages/verification.json")["evidence"]
        seal = read(completed)
        if seal != {"checklist": plan["receipt_sha256"], "baseline": evidence["baseline"]}:
            raise ValueError("SWE3_CORRECTION_CHECKLIST_CHANGED")
        gate.verify_baseline(detail / "baselines" / evidence["baseline"], order)
        checkoff = self_check(local, plan["answer"], finding, interfaces, effort, detail, evidence, stamp,
                              previous_baseline=base / "baselines" / state["baseline"], joined=joined_scope)
        judged = detail / "stages/independent_review.json"
        if not judged.exists():

            def progress(name, status, done, total, *, target=target, number=number, **metadata):
                publish(root, "rework", status, done, total, finding=target, attempt=number, activity=name, **metadata)

            rows = review.review_all(effort, detail, order, bundle, criteria, local, evidence, progress, rework=stamp)
            if verify.freeze(effort, detail, order) != evidence["baseline"]:
                raise ValueError("SWE3_CANDIDATE_CHANGED_DURING_REINSPECTION")
            write_stage(detail, order, "independent_review", {"baseline": evidence["baseline"], "verdicts": rows})
        revised = gate.assessment(effort, root, order, criteria, read(judged)["evidence"])
        improvement = native.progress(current, revised)
        lost = set(current["approved"]) - set(revised["approved"])
        old = set(gaps)
        new = {r["finding_id"] for r in revised["findings"]}
        accepted = improvement["progress"] and not lost
        outcome = improvement["why"]
        editorial = None
        if not accepted and not lost and not joined_scope:
            editorial = editorial_progress(local, current, revised, finding, base / "baselines" / state["baseline"],
                                          detail / "baselines" / evidence["baseline"])
            if editorial:
                accepted = True
                outcome = "Independently verified editorial closure with a separate pre-existing occurrence retained"
        if joined_scope and new.intersection(joined_scope["findings"]):
            accepted = False
            outcome = "The independent comparison did not close both linked findings"
        decision = {
            "finding": target,
            "parent": state["baseline"],
            "trial": evidence["baseline"],
            "outcome": outcome,
            "accepted": accepted,
            "closed": sorted(old - new) if not editorial else [gate.editorial_occurrence_id(target, editorial)],
            "introduced": sorted(new - old),
            "lost_approvals": sorted(lost),
            "checklist": plan["receipt_sha256"],
            "author_checkoff": checkoff,
            "inspected": revised["inspection_sha256"],
            "target_closed": accepted and (target not in new or bool(editorial)),
        }
        if editorial:
            decision["editorial_closure"] = editorial
        if not accepted and target in decision["closed"] and lost:
            candidate = read(effort / "workproducts/SWE.3/operation_interfaces.json")
            blocker = unchanged_view_blocker(decision, current, revised, interfaces["views"], candidate["views"])
            if blocker:
                decision["next_existing_blocker"] = blocker
        if joined_scope:
            decision["joined_rework"] = joined_scope
        decision["decision_sha256"] = identity(decision)
        tasks.save(detail / "finding-closure.json", decision)
        state["history"].append(decision)
        if accepted:
            state.update(root=str(detail.relative_to(root)), baseline=evidence["baseline"], unproductive=0)
        else:
            state["unproductive"] += 1
        next_target = decision.get("next_existing_blocker", {}).get("finding", target)
        state["target"] = None if decision["target_closed"] else next_target
        state.pop("seal", None)
        state["seal"] = identity(state)
        tasks.save(ledger_path, state)
