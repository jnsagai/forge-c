"""Evidence-linked item, unit and phase verdicts from the independent SWE.3 inspector."""

import json
import re
from collections import Counter, defaultdict
from functools import lru_cache

from ..common import load_yaml, sha256_bytes, sha256_file
from . import swe3_tasks as tasks
from .swe2_acceptance import identity, read
from .swe3_design import (DELEGATED_SPECIFICATION_EVIDENCE, INSTANCE_CAPABILITY_EVIDENCE, REGISTER_CLEAR_EVIDENCE,
                          WEAK_CALLBACK_EVIDENCE, assertion_evidence,
                          authority_placeholder,
                          bind_authority_digests, claimed_return_statuses, contradicts_register_clear_mask,
                          enum_return_evidence, instance_capability_evidence, lock_return_evidence, op_material,
                          operation_sources, register_clear_claims, register_clear_groups, rules, specification_callee_evidence,
                          unsupported_pointer_obligation_issues, upstream_assertion_discrepancies, uspec_return_claim_issues,
                          weak_callback_claim)
from .swe3_handoff import SCOPES
from .swe3_verification import UNIT_SPEC_BASELINES
from .swe3_workproducts import unit_evidence

T = tasks.TEXT
STATIC_VIEW_CHECKS = ("S3-UN-01", "S3-DD-01")
DYNAMIC_VIEW_CHECKS = ("S3-DD-02", "S3-DD-05")
SET_CONFIGURATION_CHECK = "SQ-09"
VENDOR_NAMING_PROPERTY = "ISO6-8.4.5-E"
VENDOR_NAMING_EVIDENCE = "prior-vendor-naming-dispositions"
RETURN_SOURCE_EVIDENCE = "verified-operation-return-mismatches"
AUTHORITY_PLACEHOLDER_EVIDENCE = "verified-missing-uspec-authority"
UNSUPPORTED_POINTER_EVIDENCE = "verified-undefined-pointer-obligation"
NEGATION_SCOPE_EVIDENCE = "verified-uspec-negation-scope"
ASSERTION_REFINEMENT_EVIDENCE = "verified-upstream-assertion-discrepancies"
METHOD_FOLLOWUP_CHECKS = ("S3-CO-01", "S3-RV-01")
DELIVERY_SCRATCH_INCLUDE = re.compile(r"^-I/(?:[^/]+/)*forge-bf-build-[a-z0-9_]{8}(?=/|$)")
DISPOSITION = tasks.obj(
    status={"type": "string", "enum": ["PASS", "JUSTIFIED", "FINDING"]},
    reference=T,
    quotation=T,
    evaluation=T,
    action={"type": "string"},
    target={"type": "string"},
    work_product={"type": "string", "enum": ["NONE", "USPEC", "CONTRACT", "VIEW", "UNIT", "DECISION", "CODE"]},
    classification={"type": "string", "enum": ["NONE", "PRESENTATION", "TECHNICAL", "MISSING_EVIDENCE", "SAFETY"]},
)


def citation_options(refs, prior):
    """Offer short excerpts of the original evidence. The inspector can also supply any exact quotation."""
    wanted = set(re.findall(r"\w+", prior["quotation"].lower()))
    candidates = []
    for label, text in refs.items():
        words = text.split()
        options = []
        for start in range(0, len(words), 8):
            quote = " ".join(words[start : start + 16])[:240]
            if len(quote) < 8:
                continue
            matches = len(wanted.intersection(re.findall(r"\w+", quote.lower())))
            options.append((matches, label == prior["reference"], label, quote))
        candidates.extend(sorted(options, reverse=True)[:2])
    return {
        f"{label}#{identity(quote)[:12]}": {"reference": label, "quotation": quote}
        for _, _, label, quote in sorted(candidates, reverse=True)[:8]
    }


def continued_macro_sources(evidence):
    """Mark physical C line joins for the exact macro named by the source locator."""
    macros = {}
    for index, source in enumerate(evidence, 1):
        locator = re.fullmatch(r".+\.[ch]#([A-Za-z_]\w*):L\d+-L\d+", source["path"])
        if not locator:
            continue
        definition = re.compile(rf"\s*#\s*define[ \t]+{locator[1]}\b")
        lines, candidates = [], []
        for line in source["text"].splitlines():
            if not lines and not definition.match(line):
                continue
            lines.append(line)
            if line.endswith("\\"):
                continue
            if len(lines) > 1 and all(
                left[:-1].endswith((" ", "\t")) or right.startswith((" ", "\t"))
                for left, right in zip(lines, lines[1:])
            ):
                candidates.append(" \x00 ".join(" ".join(part.removesuffix("\\").split()) for part in lines))
            lines = []
        if candidates:
            macros[f"E{index:02d}"] = candidates
    return macros


def quote_spans_macro_continuation(quote, definitions):
    if not definitions or len(quote.replace("\\", "")) < 8:
        return False
    pattern = r" (?:\x00 )?".join(r"\x00" if word == "\\" else re.escape(word) for word in quote.split())
    return any("\x00" in match[0] for definition in definitions for match in re.finditer(pattern, definition))


def focused_schema(refs, options):
    dispositions = DISPOSITION["properties"]
    decisions = ["PASS", "JUSTIFIED"] + [
        f"FINDING/{kind}/{product}"
        for kind in dispositions["classification"]["enum"] if kind != "NONE"
        for product in dispositions["work_product"]["enum"] if product != "NONE"
    ]
    return tasks.obj(
        decision={"type": "string", "enum": decisions},
        evidence={"type": "string", "enum": [*options, *refs]},
        verbatim={"type": "string"},
        evaluation=T,
        action={"type": "string"},
        target={"type": "string"},
    )


def resolved_quote(row, options):
    if "decision" in row:
        selection = row["evidence"]
        if selection in options:
            if row["verbatim"] and " ".join(row["verbatim"].split()) != options[selection]["quotation"]:
                raise ValueError("SWE3_REVIEW_CITATION:leave verbatim empty when selecting an excerpt ID")
            citation = options[selection]
        else:
            if not re.fullmatch(r"E[0-9]+", selection):
                raise ValueError("SWE3_REVIEW_CITATION:unknown evidence selection")
            citation = {"reference": selection, "quotation": row["verbatim"]}
        choice = row["decision"].split("/")
        if choice == ["PASS"] or choice == ["JUSTIFIED"]:
            if row["action"].strip() or row["target"].strip():
                raise ValueError("SWE3_REVIEW_FINDING_INCOMPLETE:only a finding has an action and target")
            status, kind, product = choice[0], "NONE", "NONE"
        elif len(choice) == 3 and choice[0] == "FINDING":
            status, kind, product = choice
        else:
            raise ValueError("SWE3_REVIEW_DECISION_INVALID")
        return {
            **citation, "status": status, "classification": kind, "work_product": product,
            "evaluation": row["evaluation"], "action": row["action"], "target": row["target"],
        }
    option = options.get(row["reference"])
    if option and not row["quotation"].strip():
        return {**row, **option}
    option = options.get(row["quotation"])
    if option and row["reference"] == option["reference"]:
        return {**row, "quotation": option["quotation"]}
    return row


def resolve_batch_citations(rows, menus):
    if not menus:
        return rows, {}
    normalized, selected = {}, {}
    for key, row in rows.items():
        options = menus.get(key, {})
        normalized[key] = resolved_quote(row, options)
        if normalized[key] != row:
            selection = row["reference"] if row["reference"] in options else row["quotation"]
            selected[selection] = options[selection]
    return normalized, selected


def inspected_subset(runner, source, task, rows, selected=None):
    proposed = "proposal_sha256" in source
    seal = "proposal_sha256" if proposed else "receipt_sha256"
    origin = {"task": source["task"], "key": source["key"], "seal": seal, "sha256": source[seal], "selected": selected or {}}
    body = {k: source[k] for k in ("role", "model", "skill", "at", "packet")}
    body.update(
        task=task,
        key=identity({"task": task, "independent_source": origin, "checks": sorted(rows)}),
        answer=rows,
        independent_source=origin,
    )
    record = {**body, "receipt_sha256": identity(body)}
    tasks.save(runner.run / "tasks" / task / (body["key"] + ".json"), record)
    return record


def verify_independent_source(root, record):
    origin = record.get("independent_source")
    if not origin:
        return
    seal = origin["seal"]
    if (
        seal not in ("proposal_sha256", "receipt_sha256")
        or not re.fullmatch(r"[a-zA-Z0-9._-]{1,180}", origin["task"])
        or not re.fullmatch(r"[a-f0-9]{64}", origin["key"])
    ):
        raise ValueError("SWE3_REVIEW_ORIGIN_INVALID")
    folder = "unverified-tasks" if seal == "proposal_sha256" else "tasks"
    path = root / folder / origin["task"] / (origin["key"] + ".json")
    source = tasks.checked_receipt(path, origin["key"], seal=seal)
    if (
        not source
        or source[seal] != origin["sha256"]
        or any(source[k] != record[k] for k in ("role", "model", "skill", "at", "packet"))
    ):
        raise ValueError("SWE3_REVIEW_ORIGIN_CHANGED")
    for token, choice in origin["selected"].items():
        if token != f"{choice['reference']}#{identity(choice['quotation'])[:12]}":
            raise ValueError("SWE3_REVIEW_EXCERPT_CHANGED")
    for check, row in record["answer"].items():
        if check not in source["answer"] or resolved_quote(source["answer"][check], origin["selected"]) != row:
            raise ValueError("SWE3_REVIEW_DISPOSITION_CHANGED:" + check)


def recover_citations(runner, draft, section, sources, refs, verify, *, receipt_only, skip=()):
    menus = {key: citation_options(refs, draft["answer"][key]) for key, _ in section}

    def disposition(key, raw):
        try:
            row = resolved_quote(raw, menus[key])
        except ValueError as exc:
            return None, [str(exc)]
        return row, verify({key: row})

    task = f"cite-{draft['task']}-citations"
    try:
        doc = runner.perform(
            "inspector", task,
            "Independently confirm each of these criteria against the frozen evidence. For an excerpt ID leave "
            "verbatim empty. Otherwise select its bare E label and copy a short exact quotation. Retain the prior "
            "judgment only when the evidence supports it. A finding needs its exact target and corrective action. "
            "Leave both empty for PASS or JUSTIFIED.",
            [*sources, tasks.source("previous-inspector-checks", {key: draft["answer"][key] for key in menus}),
             tasks.source("verbatim-excerpt-menus", menus)],
            tasks.obj(**{key: focused_schema(refs, menu) for key, menu in menus.items()}),
            lambda answer: [message for key, raw in answer.items() for message in disposition(key, raw)[1]],
            criteria=[f"{key}: {criterion}" for key, criterion in section],
            return_review_proposal=True,
            reserve=2400,
            **({"receipt_only": True} if receipt_only else {}),
        )
    except ValueError as exc:
        if not str(exc).startswith((f"SWE3_TASK_REQUIRES_MAINTENANCE:{task}:", f"SWE3_REPARTITION_REQUIRED:{task}:",
                                   f"PACKET_TOO_LARGE:{task}:")):
            raise
        return []
    if doc is None:
        return []
    corrected = []
    for key, raw in doc["answer"].items():
        if key in skip:
            continue
        row, errors = disposition(key, raw)
        if not errors:
            selection = raw["evidence"]
            chosen = {selection: menus[key][selection]} if selection in menus[key] else {}
            corrected.append(inspected_subset(runner, doc, draft["task"] + "-" + key, {key: row}, chosen))
    return corrected


def recover_checks(runner, draft, section, sources, refs, verify, menus, *, receipt_only=False):
    retained = {k: row for k, row in draft["answer"].items() if not verify({k: row})}
    rows, selected = resolve_batch_citations(retained, menus)
    corrected = [inspected_subset(runner, draft, draft["task"] + "-retained", rows, selected)] if retained else []
    errors_by_check = {key: verify({key: draft["answer"][key]}) for key, _ in section if key not in retained}
    citations = [(key, criterion) for key, criterion in section if key in errors_by_check
                 and all(error.startswith("SWE3_REVIEW_CITATION:") for error in errors_by_check[key])]
    recovered = set(retained)

    def recover_one(key, criterion, reuse_only):
        original = draft["answer"][key]
        errors = errors_by_check[key]
        menu = citation_options(refs, original)

        def verify_one(doc, check=key, choices=menu):
            try:
                row = resolved_quote(doc[check], choices)
            except ValueError as exc:
                return [str(exc)]
            return verify({check: row})

        doc = runner.perform(
            "inspector",
            f"cite-{draft['task']}-{key}",
            "Independently judge this one criterion using the frozen evidence. Select one decision. When it "
            "is a finding, select its classification and work product together in that decision, then give "
            "the exact target and corrective action. For PASS or JUSTIFIED leave target and action empty. "
            "Select an evidence identifier in the evidence field. An excerpt identifier supplies its complete "
            "citation: leave verbatim empty. To cite another passage, choose its bare E source label and copy "
            "a short exact passage into verbatim. Give your engineering evaluation. Report missing evidence as a finding.",
            [
                *sources,
                tasks.source("previous-inspector-check", original),
                tasks.source("failed-conditions", errors),
                tasks.source("verbatim-excerpt-menu", menu),
            ],
            tasks.obj(**{key: focused_schema(refs, menu)}),
            verify_one,
            criteria=[f"{key}: {criterion}"],
            **({"receipt_only": True} if reuse_only else {}),
        )
        if doc is None:
            return None
        raw = doc["answer"][key]
        selected = raw["evidence"]
        chosen = {selected: menu[selected]} if selected in menu else {}
        rows = {key: resolved_quote(raw, chosen)}
        if verify(rows):
            raise ValueError("SWE3_UNVERIFIED_FOCUSED_INSPECTION:" + key)
        return inspected_subset(runner, doc, draft["task"] + "-" + key, rows, chosen)

    for offset in range(0, len(citations), 4):
        batch = citations[offset:offset + 4]
        if len(batch) < 2:
            continue
        for key, criterion in batch:
            if existing := recover_one(key, criterion, True):
                corrected.append(existing)
                recovered.add(key)
        reused = recover_citations(runner, draft, batch, sources, refs, verify, receipt_only=True, skip=recovered)
        corrected.extend(reused)
        recovered.update(key for receipt in reused for key in receipt["answer"])
        pending = [(key, criterion) for key, criterion in batch if key not in recovered]
        if len(pending) >= 2:
            saved = recover_citations(runner, draft, pending, sources, refs, verify, receipt_only=receipt_only)
            corrected.extend(saved)
            recovered.update(key for receipt in saved for key in receipt["answer"])
    for key, criterion in section:
        if key in recovered:
            continue
        receipt = recover_one(key, criterion, receipt_only)
        if receipt is None:
            return None
        corrected.append(receipt)
    return corrected


def inspect(runner, scope, checks, inputs, *, batch=8, first=1, guided=False, criterion_sources=None,
            receipt_only=False, on_batch=None, open_item_wording=(), register_field_groups=()):
    """Keep approved independent batches when every input to that batch still matches."""
    result = {}
    presentation_source = inputs[0] if scope == "presentation" and len(inputs) == 1 else None
    presentation_guidance = (
        f"For an editorial finding use classification PRESENTATION and work product DECISION. Use "
        f"{presentation_source['path']} as the target and copy a contiguous excerpt from that document exactly. "
        if presentation_source else ""
    )
    for start in range(0, len(checks), batch):
        section = checks[start : start + batch]
        evidence = [*inputs, *(s for key, _ in section for s in (criterion_sources or {}).get(key, []))]
        mask_claims = next((json.loads(s["text"]) for s in evidence if s["path"] == REGISTER_CLEAR_EVIDENCE), ())
        paired_correction = any(s["path"] == "assigned-local-correction-and-regression-evidence" for s in evidence)
        source_by_reference = {f"E{index:02d}": source["path"] for index, source in enumerate(evidence, 1)}
        source_paths = set(source_by_reference.values())
        return_mismatches = next((json.loads(s["text"])["diagnostics"] for s in evidence
                                  if s["path"] == RETURN_SOURCE_EVIDENCE), ())
        sources = [tasks.source(f"E{n:02d}", s["path"] + "\n" + s["text"]) for n, s in enumerate(evidence, 1)]
        refs = {f"E{n:02d}": " ".join(s["text"].split()) for n, s in enumerate(evidence, 1)}
        macro_sources = continued_macro_sources(evidence) if guided else {}
        allow_macro_continuations = False
        item_labels = {
            f"E{n:02d}" for n, source in enumerate(evidence, 1)
            if source["path"] == scope and re.fullmatch(r"USPEC-[A-Z]+-[0-9]+-[0-9]+", scope)
        }
        menus = {
            key: citation_options(refs, {"quotation": detail, "reference": ""}) for key, detail in section
        } if guided else {}
        if "IQ-12" in menus:
            for label in sorted(item_labels):
                menus["IQ-12"][f"{label}#{identity(scope)[:12]}"] = {"reference": label, "quotation": scope}
        schema = tasks.obj(**{key: DISPOSITION for key, _ in section})
        if guided:
            citation_schema = tasks.obj(**{**DISPOSITION["properties"], "reference": {"type": "string", "enum": list(refs)}})
            schema = tasks.obj(**{key: citation_schema for key, _ in section})
        packet_sources = [*sources, tasks.source("exact-excerpt-menu-by-criterion", menus)] if menus else sources
        guidance = (
            "You may put an exact excerpt ID from this criterion's menu in quotation instead of copying its text. "
            "Use an excerpt only when it supports your judgment. Use its E reference. For other passages copy the exact underlying text. "
        ) if menus else ""
        delegated_guidance = (
            "For IQ-02, compare the promised effect and oracle with the cited callee definitions. "
            "Distinguish a register value restored from its entry value from a value set unconditionally. "
            "Cite the relevant callee definition to support a pass for the delegated effect. "
            if DELEGATED_SPECIFICATION_EVIDENCE in source_paths else ""
        )

        def verify(rows):
            rows, _ = resolve_batch_citations(rows, menus)
            errors = []
            for key, row in rows.items():
                quote = " ".join(row["quotation"].split())
                body_quote = len(quote) >= 8 and quote in refs.get(row["reference"], "")
                if not body_quote and allow_macro_continuations:
                    body_quote = quote_spans_macro_continuation(quote, macro_sources.get(row["reference"]))
                cited_source = source_by_reference.get(row["reference"])
                item_id = key == "IQ-12" and row["reference"] in item_labels and quote == scope
                if not (body_quote or item_id):
                    errors.append(f"SWE3_REVIEW_CITATION:{key}:use supplied E label and exact source text")
                finding = row["status"] == "FINDING"
                if (
                    finding != (row["classification"] != "NONE")
                    or finding != (row["work_product"] != "NONE")
                    or (finding and not (row["action"].strip() and row["target"].strip()))
                ):
                    errors.append("SWE3_REVIEW_FINDING_INCOMPLETE:" + key)
                if finding and (mask_claims or register_field_groups) and (
                    expected := contradicts_register_clear_mask(mask_claims, row["action"], register_field_groups)
                ):
                    errors.append(f"SWE3_REVIEW_REGISTER_CLEAR_MASK:{key}:use the manual and delivered mask {expected}")
                if key == "IQ-02" and WEAK_CALLBACK_EVIDENCE in source_paths and not finding:
                    errors.append(f"SWE3_REVIEW_WEAK_CALLBACK_EFFECT:{key}:the sealed weak body performs no callback dispatch")
                if key == "IQ-02" and return_mismatches and (
                    not finding or row["classification"] != "TECHNICAL"
                    or row["work_product"] != "USPEC" or row["target"] != scope
                ):
                    errors.append(f"SWE3_REVIEW_RETURN_SOURCE_MISMATCH:{key}:"
                                  f"record the affected USPEC's source contradiction. {return_mismatches[0]}")
                if key == "IQ-02" and UNSUPPORTED_POINTER_EVIDENCE in source_paths and (
                    not finding or row["classification"] not in {"TECHNICAL", "SAFETY"}
                    or row["work_product"] != "USPEC" or row["target"] != scope
                ):
                    errors.append(f"SWE3_REVIEW_UNDEFINED_POINTER_OBLIGATION:{key}:record the conflict between "
                                  "the normative invocation and its documented undefined effect in this USPEC.")
                if key == "IQ-02" and DELEGATED_SPECIFICATION_EVIDENCE in source_paths and not finding and (
                    cited_source != DELEGATED_SPECIFICATION_EVIDENCE
                ):
                    errors.append("SWE3_REVIEW_DELEGATED_EFFECT:IQ-02:cite the delivered callee that supports the effect")
                if key == "SQ-06" and ASSERTION_REFINEMENT_EVIDENCE in source_paths and (
                    not finding or row["classification"] not in {"TECHNICAL", "SAFETY"}
                ):
                    errors.append(f"SWE3_REVIEW_ASSERTION_REFINEMENT:{key}:record the accepted assertion obligation "
                                  "that is absent in the approved build. Source-faithful successor specifications "
                                  "do not close that upstream trace discrepancy.")
                if key == "IQ-12" and AUTHORITY_PLACEHOLDER_EVIDENCE in source_paths and (
                    not finding or row["classification"] != "MISSING_EVIDENCE"
                    or row["work_product"] != "USPEC" or row["target"] != scope
                ):
                    errors.append(f"SWE3_REVIEW_AUTHORITY_PLACEHOLDER:{key}:record the missing authority for {scope} "
                                  "and request a source locator that supports the obligation.")
                if presentation_source and finding and (
                    row["classification"] != "PRESENTATION" or row["work_product"] != "DECISION"
                    or row["target"] != presentation_source["path"] or row["quotation"] not in presentation_source["text"]
                ):
                    errors.append("SWE3_REVIEW_PRESENTATION_BINDING:" + key + ":" + presentation_guidance)
                if (
                    key == "SQ-04" and finding and row["classification"] == "PRESENTATION"
                    and row["work_product"] == "USPEC" and row["target"] in open_item_wording
                    and re.search(r"\b(?:EARS|grammar|grammatically|punctuation)\b", row["action"], re.I)
                ):
                    errors.append("SWE3_SET_WORDING_ALREADY_RECORDED:SQ-04:the item wording correction is already "
                                  "assigned to IQ-11. Judge the set's organization, identifiers and release scopes. "
                                  "Cite the separate set-level defect if there is one.")
                if (key == "S3-SP-02" and finding and body_quote and cited_source == "set-quality-assessment"
                        and "specification-trace-scope" in source_paths):
                    errors.append("SWE3_WHOLE_SPEC_DUPLICATE:S3-SP-02:use the unit set summary to reconcile existing findings. "
                                  "Cite the underlying trace or coverage evidence for an additional finding.")
                if (key == "S3-WH-03" and finding and body_quote and cited_source == "set-quality-assessment"
                        and "downstream-handoff-scope" in source_paths):
                    errors.append("SWE3_HANDOFF_FINDING_EVIDENCE:S3-WH-03:use the actual handoff scope, binding or "
                                  "communication evidence to demonstrate an additional handoff defect.")
                if (key == "S3-DD-04" and finding and body_quote and cited_source == "assessed-methods"
                        and "rendered-design" in source_paths):
                    errors.append("SWE3_DESIGN_FINDING_EVIDENCE:S3-DD-04:use the underlying diagram or decision evidence "
                                  "to demonstrate an additional inconsistency. Keep previously recorded method findings in place.")
                if (key in METHOD_FOLLOWUP_CHECKS and finding and body_quote and cited_source == "assessed-methods"
                        and row["classification"] in {"TECHNICAL", "SAFETY"} and '"status":"FINDING"' in quote):
                    errors.append(f"SWE3_METHOD_FINDING_DUPLICATE:{key}:cite the underlying evidence for a new defect. "
                                  "Keep the existing method finding at its assigned scope.")
                if key == VENDOR_NAMING_PROPERTY and VENDOR_NAMING_EVIDENCE in source_paths and not finding:
                    if row["status"] != "JUSTIFIED" or cited_source != VENDOR_NAMING_EVIDENCE:
                        errors.append(f"SWE3_NAMING_DISPOSITION_EVIDENCE:{key}:cite the owner evidence for the unchanged deviation.")
                if paired_correction and key == "S3-VE-03" and finding and row["classification"] == "MISSING_EVIDENCE":
                    if re.match(
                        r"\s*(?:complete|perform|record|provide|produce)\s+(?:the\s+)?"
                        r"(?:phase[- ]gate\s+(?:regression comparison|decision|disposition)|final\s+(?:regression\s+)?disposition)\b",
                        row["action"], re.IGNORECASE,
                    ):
                        errors.append("SWE3_CORRECTION_REVIEW_CIRCULAR_DEPENDENCY:S3-VE-03:"
                                      "the phase gate runs after independent review; assess the supplied local evidence")
            return errors

        opening = "Independently judge each assigned check against the supplied frozen evidence. "
        legacy_citation = (
            "Give its exact reference label E01, E02 etc and a verbatim quotation from the underlying evidence, "
            "then the engineering judgement. " + guidance
        )
        judgment = (
            f"{presentation_guidance}{delegated_guidance}"
            "PASS requires demonstrated conformance. JUSTIFIED requires an applicable explicitly supported alternative "
            "or a genuinely inapplicable practice with rationale. A missing artifact, weak oracle, contradiction, "
            "unsupported timing or safety claim, or unresolved source divergence is a FINDING. State the smallest "
            "scope and specific corrective action. PRESENTATION alone describes a purely editorial defect in the "
            "narrative with its technical evidence intact. For each finding identify one real affected USPEC ID, "
            "operation, diagram key, unit ID or the exact narrative artifact in target. Choose the corresponding "
            "work_product. For PASS or JUSTIFIED use NONE and empty action and target. Complete all assigned checks."
        )
        task = f"inspect-{scope}-{start + first}"
        arguments = {
            "return_review_proposal": True,
            "criteria": [key + " " + detail for key, detail in section],
            "reserve": 6500,
        }
        doc = None
        if guided or receipt_only:
            doc = runner.perform("inspector", task, opening + legacy_citation + judgment, packet_sources, schema, verify,
                                 receipt_only=True, **arguments)
        citation = legacy_citation
        if doc is None and guided:
            previous_schema = tasks.obj(**{key: tasks.obj(**{
                **DISPOSITION["properties"],
                "reference": {"type": "string", "enum": [*menus[key], *refs]},
                "quotation": {"type": "string"},
            }) for key, _ in section})
            previous_citation = (
                "For each criterion prefer an applicable exact excerpt ID from its menu as reference and leave "
                "quotation empty. Otherwise select its bare E label and copy a single short contiguous passage "
                "verbatim. Do not join passages or add ellipses. "
            )
            doc = runner.perform("inspector", task, opening + previous_citation + judgment, packet_sources,
                                 previous_schema, verify, receipt_only=True, **arguments)
            required_citation = tasks.obj(**{
                **DISPOSITION["properties"],
                "reference": {"type": "string", "enum": list(refs)},
                "quotation": {"type": "string", "minLength": 8},
            })
            schema = tasks.obj(**{key: required_citation for key, _ in section})
            citation = (
                "For every criterion, use the bare E label in reference. Put either an exact excerpt ID from "
                "that source in quotation or copy one short contiguous passage from that source verbatim. "
                "Always fill quotation. Use an excerpt only when it supports your judgment. "
            )
            if doc is None and macro_sources:
                # Keep any earlier inspection and its focused corrections on the original evidence rules.
                doc = runner.perform("inspector", task, opening + citation + judgment, packet_sources, schema, verify,
                                     receipt_only=True, **arguments)
                if doc is None:
                    allow_macro_continuations = True
                    citation += (
                        "A verbatim quotation from a C macro may include or omit its physical backslash line joins. "
                        "Keep all other text and the same E source label. "
                    )
        if doc is None and (guided or not receipt_only):
            partition_path = None
            partition = None
            if len(section) > 1 and isinstance(runner, tasks.TaskRunner):
                binding = {"task": task, "intake": runner.intake, "checks": section, "schema": schema,
                           "sources": [(source["path"], source["sha256"]) for source in packet_sources],
                           "item_wording_findings": sorted(open_item_wording), "register_field_groups": register_field_groups}
                key = identity(binding)
                partition_path = runner.run / "tasks" / task / (key + ".partition.json")
                if partition_path.is_file():
                    partition = read(partition_path)
                    cause = partition.get("cause")
                    body = {"task": task, "binding": key, "cause": cause}
                    if (partition_path.is_symlink() or partition != {**body, "sha256": identity(body)}
                            or cause not in {"NOT_JSON", "OUTPUT_TRUNCATED_AT_RESERVE"}):
                        raise ValueError(f"SWE3_INSPECTION_PARTITION_CHANGED:{task}")
            if partition is None:
                try:
                    doc = runner.perform("inspector", task, opening + citation + judgment, packet_sources, schema, verify,
                                         **({"receipt_only": True} if receipt_only else {}), **arguments)
                except ValueError as exc:
                    prefix = f"SWE3_TASK_REQUIRES_MAINTENANCE:{task}:"
                    reason = str(exc).removeprefix(prefix)
                    cause = next((name for name in ("NOT_JSON", "OUTPUT_TRUNCATED_AT_RESERVE")
                                  if reason == name or reason.startswith((name + ":", name + " "))), None)
                    if receipt_only or partition_path is None or reason == str(exc) or cause is None:
                        raise
                    body = {"task": task, "binding": key, "cause": cause}
                    partition = {**body, "sha256": identity(body)}
                    tasks.save(partition_path, partition)
            if partition is not None:
                reduced = inspect(
                    runner, scope, section, inputs, batch=(len(section) + 1) // 2, first=start + first, guided=guided,
                    criterion_sources=criterion_sources, receipt_only=receipt_only, open_item_wording=open_item_wording,
                    register_field_groups=register_field_groups,
                )
                if reduced is None:
                    return None
                result.update(reduced)
                if on_batch is not None:
                    on_batch(result.copy())
                continue
        if doc is None:
            return None
        if "receipt_sha256" in doc:
            rows, selected = resolve_batch_citations(doc["answer"], menus)
            documents = [inspected_subset(runner, doc, doc["task"] + "-resolved", rows, selected)] if selected else [doc]
        else:
            documents = recover_checks(runner, doc, section, sources, refs, verify, menus, receipt_only=receipt_only)
            if documents is None:
                return None
        for checked in documents:
            for key, row in checked["answer"].items():
                result[key] = {
                    **row,
                    "scope": scope,
                    "check": key,
                    "receipt": checked["receipt_sha256"],
                    "evidence_sha256": identity([(s["path"], s["sha256"]) for s in inputs]),
                }
        if on_batch is not None:
            on_batch(result.copy())
    return result


def specification_digest_evidence(bundle, op, operation, item):
    """Explain the independently typed file and excerpt fingerprints when both are source-bound."""
    authority = item.get("authority", "")
    code = bundle.get("catalog", {}).get(op)
    if not code or not re.search(r"\(source excerpt SHA-256 [0-9a-f]{64}\)", authority):
        return None
    if any(operation.get(field) != code[key] for field, key in
           (("path", "path"), ("locator", "locator"), ("source_sha256", "sha256"))):
        return None
    untyped = re.sub(r"\((?:source excerpt|delivered file) SHA-256 ", "(SHA-256 ", authority)
    try:
        if bind_authority_digests(untyped, code) != authority:
            return None
    except ValueError:
        return None
    return tasks.source("verified-C-fingerprint-scopes", {
        "operation": op, "file": code["path"], "operation_locator": code["locator"],
        "unit_design.source_sha256": {"scope": "complete delivered file", "sha256": code["sha256"]},
        "operation_excerpt": {"scope": "exact operation excerpt", "sha256": sha256_bytes(code["text"].encode())},
        "verified_specification_authority": authority,
    })


def inspect_specification(runner, scope, checks, sources, *, guided, digests=None, prior_scope=None,
                          register_field_groups=(), return_evidence=None, prior_design_sources=()):
    trace = [(key, detail + " Compare digests only against their declared scope in the verified C fingerprint evidence."
              if key == "IQ-12" and digests else detail) for key, detail in checks]
    trace_check = [row for row in trace if row[0] == "IQ-12"]
    undefined_pointer = any(source["path"] == UNSUPPORTED_POINTER_EVIDENCE for source in sources)
    excluded_instances = any(source["path"] == INSTANCE_CAPABILITY_EVIDENCE for source in sources)
    delegated_effect = any(source["path"] == DELEGATED_SPECIFICATION_EVIDENCE for source in sources)
    behavior_evidence = return_evidence or undefined_pointer or excluded_instances or delegated_effect
    behavior_check = [row for row in checks if row[0] == "IQ-02"] if behavior_evidence else []
    testability_check = [row for row in checks if row[0] == "IQ-06"] if excluded_instances else []
    field_evidence = {"register_field_groups": register_field_groups} if register_field_groups else {}
    current_sources = [*sources, digests] if digests else sources
    reusable_sources = [source for source in sources if source["path"] not in {
        AUTHORITY_PLACEHOLDER_EVIDENCE, UNSUPPORTED_POINTER_EVIDENCE, INSTANCE_CAPABILITY_EVIDENCE,
        DELEGATED_SPECIFICATION_EVIDENCE,
    }]
    authority_check = trace_check if any(source["path"] == AUTHORITY_PLACEHOLDER_EVIDENCE for source in sources) else []

    def retain_with_targeted_reviews(retained):
        if authority_check:
            retained.update(inspect(runner, scope, authority_check, current_sources, first=93,
                                    guided=guided, **field_evidence))
        if behavior_check:
            evidence = [*sources, return_evidence] if return_evidence else sources
            retained.update(inspect(runner, scope, behavior_check, evidence,
                                    first=94 if undefined_pointer else 96 if delegated_effect else 92,
                                    guided=guided, **field_evidence))
        if testability_check:
            retained.update(inspect(runner, scope, testability_check, current_sources, first=95,
                                    guided=guided, **field_evidence))
        return retained

    if guided:
        if prior_scope and trace_check:
            prior_sources, prior_digests = prior_scope
            previous = inspect(runner, scope, checks, prior_sources, batch=12, receipt_only=True, **field_evidence)
            if previous is None:
                previous = inspect(runner, scope, trace, [*prior_sources, prior_digests], batch=12,
                                   guided=True, receipt_only=True, **field_evidence)
            if previous is not None:
                # Only the independently reviewed digest annotation changed. Preserve every other criterion.
                previous.update(inspect(runner, scope, trace_check, current_sources, first=91, guided=True,
                                        **field_evidence))
                return retain_with_targeted_reviews(previous)
        retained = inspect(runner, scope, checks, reusable_sources, batch=12, receipt_only=True, **field_evidence)
        if retained is None and delegated_effect:
            without_callee = [source for source in current_sources if source["path"] != DELEGATED_SPECIFICATION_EVIDENCE]
            retained = inspect(runner, scope, trace, without_callee, batch=12, guided=True, receipt_only=True,
                               **field_evidence)
        if retained is None and behavior_check:
            retained = inspect(runner, scope, trace, current_sources, batch=12, guided=True, receipt_only=True,
                               **field_evidence)
        if retained is None and excluded_instances:
            previous_sources = [source for source in current_sources if source["path"] != INSTANCE_CAPABILITY_EVIDENCE]
            retained = inspect(runner, scope, trace, previous_sources, batch=12, guided=True, receipt_only=True,
                               **field_evidence)
        if retained is None and prior_design_sources:
            retained = inspect(runner, scope, trace, current_sources, batch=12, guided=True, receipt_only=True,
                               **field_evidence)
            for receipt, design_source in prior_design_sources:
                if retained is not None:
                    break
                earlier = [design_source if source["path"] == "unit-design" else source for source in reusable_sources]
                alternate = inspect(runner, scope, checks, earlier, batch=12, receipt_only=True, **field_evidence)
                if alternate is None:
                    if digests:
                        earlier.append(digests)
                    alternate = inspect(runner, scope, trace, earlier, batch=12, guided=True, receipt_only=True,
                                        **field_evidence)
                if alternate is not None and not any(
                    receipt[:12] in row.get(field, "") for row in alternate.values()
                    for field in ("quotation", "evaluation", "action", "target")
                ):
                    retained = alternate
        if retained is not None:
            prior_trace = retained.get("IQ-12", {})
            feedback = " ".join(prior_trace.get(key, "") for key in ("evaluation", "action"))
            if digests and prior_trace.get("status") == "FINDING" and re.search(r"\b(?:sha[- ]?256|hash)\b", feedback, re.I):
                retained.update(inspect(runner, scope, trace_check,
                                        [*sources, digests], first=91, guided=True, **field_evidence))
            return retain_with_targeted_reviews(retained)
    if return_evidence and behavior_check:
        current_sources = [*current_sources, return_evidence]
    return inspect(runner, scope, trace, current_sources, batch=12, guided=guided, **field_evidence)


def specification_item_sources(bundle, op, sources, spec, item):
    result = [*sources, tasks.source(spec, item)]
    code = bundle.get("catalog", {}).get(op)
    text = "\n".join(item.get(field, "") for field in ("authority", "statement", "oracle"))
    cited = set(re.findall(r"\b[A-Za-z_]\w*\b", text))
    if excluded := instance_capability_evidence(bundle, op, code, referenced=cited):
        result.append(tasks.source(INSTANCE_CAPABILITY_EVIDENCE, excluded))
    returns = claimed_return_statuses((item.get("statement", ""),), item.get("oracle", ""))
    if code and returns and (binding := lock_return_evidence(bundle, code["text"])) and binding["status"] in returns:
        result.append(tasks.source("approved-lock-return", binding))
    if "authority" in item and authority_placeholder(item["authority"]):
        result.append(tasks.source(AUTHORITY_PLACEHOLDER_EVIDENCE, {
            "uspec": spec, "authority": item["authority"],
            "reason": "The authority is a placeholder or empty. The allocated parent or oracle does not supply "
                      "the missing normative source citation for this item.",
        }))
    if issues := unsupported_pointer_obligation_issues(item):
        result.append(tasks.source(UNSUPPORTED_POINTER_EVIDENCE, {"uspec": spec, "diagnostics": issues}))
    response = re.search(r"\bshall\s+([^\n]+)", item.get("statement", ""), re.I)
    if response and (span := re.search(
        r"\b(?:invoke|execute|call)\s+no\s+[^,.;]+,\s*no\s+[^,.;]+,\s*"
        r"(?:an?\s+)?(?:fault|crash|undefined behaviou?r)\b",
        response[1], re.I,
    )):
        result.append(tasks.source(NEGATION_SCOPE_EVIDENCE, {
            "uspec": spec, "criterion": "IQ-11", "response_span": span[0],
            "reason": "Check whether the governing verb and negation apply unambiguously to every "
                      "element of the list. Evaluate the statement as written even if the oracle clarifies the intent.",
        }))
    if claims := register_clear_claims(bundle, op, item):
        result.append(tasks.source(REGISTER_CLEAR_EVIDENCE, claims))
    if weak_claim := weak_callback_claim(bundle, op, item):
        result.append(tasks.source(WEAK_CALLBACK_EVIDENCE, weak_claim))
    if callees := specification_callee_evidence(bundle, op, item):
        result.append(callees)
    return result


def specification_return_evidence(bundle, op, operation, item):
    """Expose a disproved return claim against the same implementation the contract references."""
    code = bundle.get("catalog", {}).get(op)
    if not code or any(operation.get(field) != code[bound] for field, bound in
                       (("path", "path"), ("locator", "locator"), ("source_sha256", "sha256"))):
        return None
    claims = {**{field: item.get(field, "") for field in ("statement", "oracle")},
              "requirements": item.get("requirements", ())}
    contradictions = uspec_return_claim_issues(code["text"], claims, bundle=bundle, operation=op)
    if contradictions:
        return tasks.source(RETURN_SOURCE_EVIDENCE, {
            "operation": op, "path": code["path"], "locator": code["locator"], "source_sha256": code["sha256"],
            "diagnostics": contradictions,
        })
    return None


@lru_cache(maxsize=256)
def prior_operation_contracts(root, previous, unit, operation):
    """Read immutable operation-contract checkpoints from the verified order lineage."""
    from .swe3_order import load_order
    from .swe3_phase import checkpoint

    scope = f"{unit}-{operation}"
    contracts = []
    for ancestor in tasks.previous_orders(root, previous):
        if ancestor == root:
            continue
        earlier = load_order(ancestor)
        if (ancestor / "stages" / f"unit-{scope}-operation-contract.json").is_file():
            receipt = checkpoint(ancestor, earlier, scope, "operation-contract")
        elif (ancestor / "stages" / f"unit-{unit}-contracts.json").is_file():
            receipt = checkpoint(ancestor, earlier, unit, "contracts").get(operation)
        else:
            continue
        if not receipt or receipt["receipt_sha256"] != identity({
            key: value for key, value in receipt.items() if key != "receipt_sha256"
        }):
            continue
        contracts.append(receipt)
    return tuple(contracts)


def equivalent_design_sources(runner, unit, op, operation):
    if (not isinstance(runner, tasks.TaskRunner) or not runner.previous
            or "design_receipt" not in operation or "detailed_design" not in operation):
        return ()
    old_ids = dict.fromkeys(
        receipt["receipt_sha256"] for receipt in prior_operation_contracts(runner.run, runner.previous, unit["id"], op)
        if receipt["answer"] == operation["detailed_design"] and receipt["receipt_sha256"] != operation["design_receipt"]
    )
    return tuple((receipt, tasks.source("unit-design", {**operation, "design_receipt": receipt})) for receipt in old_ids)


def inspect_operation_items(runner, unit, op, operation, items, bundle, profile, *, guided, reuse_only=False):
    if not items:
        return {}
    if reuse_only and not tasks.CHECKPOINT_IMPORT.get():
        raise ValueError("SWE3_PARTIAL_VERDICTS_REQUIRE_CHECKPOINT_IMPORT")
    checks = [(row["id"], str(row)) for row in profile["uspec_quality"]["individual"]]
    sources = [source for source in op_material(bundle, unit, op) if source["path"] != INSTANCE_CAPABILITY_EVIDENCE]
    sources.append(tasks.source("unit-design", operation))
    prior_design_sources = equivalent_design_sources(runner, unit, op, operation) if guided else ()
    register_field_groups = register_clear_groups(bundle, op)
    verdicts = {}
    for spec, item in items.items():
        item_sources = specification_item_sources(bundle, op, sources, spec, item)
        digests = specification_digest_evidence(bundle, op, operation, item)
        prior_scope = None
        if digests:
            note = f". The complete delivered file SHA-256 is {operation['source_sha256']}."
            authority = item["authority"]
            if authority.endswith(note):
                prior = {**item, "authority": authority.removesuffix(note)}
                prior_digests = specification_digest_evidence(bundle, op, operation, prior)
                if prior_digests:
                    prior_scope = (specification_item_sources(bundle, op, sources, spec, prior), prior_digests)
        try:
            verdicts[spec] = inspect_specification(runner, spec, checks, item_sources,
                                                  guided=guided, digests=digests, prior_scope=prior_scope,
                                                  register_field_groups=register_field_groups,
                                                  return_evidence=specification_return_evidence(bundle, op, operation, item),
                                                  prior_design_sources=prior_design_sources)
        except tasks.CheckpointImportMiss:
            if not reuse_only:
                raise
    return verdicts


def inspect_specification_set(runner, unit, items, bundle, profile, *, guided, staged=False, configuration=None,
                              decisions=(), item_verdicts=None):
    checks = [(row["id"], str(row)) for row in profile["uspec_quality"]["set"]]
    sources = [
        tasks.source("unit-specification-set", items),
        tasks.source("allocation", unit),
        tasks.source("scope", bundle["manifest"]["target"]),
    ]
    discrepancies = []
    if "source" in bundle:
        for operation, specifications in items.items():
            for discrepancy in upstream_assertion_discrepancies(bundle, operation, operation_sources(bundle, operation)):
                affected = [key for key, row in specifications.items() if discrepancy["requirement"] in row["requirements"]]
                discrepancies.append({**discrepancy, "linked_specifications": affected})
    if discrepancies:
        sources.append(tasks.source(ASSERTION_REFINEMENT_EVIDENCE, discrepancies))
    scope = unit["id"] + "-set"
    item_verdicts = item_verdicts or {}
    open_item_wording = {
        spec for operation in items.values() for spec in operation
        if (row := item_verdicts.get(spec, {}).get("IQ-11", {})).get("status") == "FINDING"
        and row.get("classification") == "PRESENTATION"
    }
    configuration_source = [tasks.source("unit-specification-configuration", configuration)] if configuration is not None else []
    if not staged:
        findings = inspect(runner, scope, checks, [*sources, *configuration_source], batch=10, guided=guided,
                           open_item_wording=open_item_wording)
    else:
        findings = inspect(runner, scope, [(key, detail) for key, detail in checks if key != SET_CONFIGURATION_CHECK],
                           sources, batch=10, guided=guided, first=21, open_item_wording=open_item_wording)
        if configuration_source:
            findings.update(inspect(
                runner, scope, [(key, detail) for key, detail in checks if key == SET_CONFIGURATION_CHECK],
                [*sources, *configuration_source], batch=1, guided=guided, first=30,
            ))
    for index, (key, detail) in enumerate(checks, 41):
        matching = [row for row in decisions if row["finding"] == f"sets/{unit['id']}/{key}"]
        if key in findings and matching:
            applicable = configuration_source if key == SET_CONFIGURATION_CHECK else []
            findings.update(inspect(
                runner, scope, [(key, detail)], [
                    *sources, *applicable, tasks.source("author-set-decisions-for-independent-evaluation", matching),
                ], batch=1, guided=guided, first=index, open_item_wording=open_item_wording,
            ))
    return findings


def inspect_design_views(runner, unit, allocation, data, bundle, profile, *, static, decisions=()):
    identifiers = STATIC_VIEW_CHECKS if static else DYNAMIC_VIEW_CHECKS
    table = check_lists(profile)
    static_views = {key: view for key, view in data["views"].items() if key.endswith("-static")}
    operations = {op: {key: value for key, value in operation.items() if key != "design_receipt"}
                  for op, operation in data["operations"].items()}
    sources = [
        tasks.source("unit-allocation-and-view-selection", {"unit": unit, "selection": allocation}),
        tasks.source("unit-operation-contracts", operations),
        tasks.source("unit-static-views", static_views),
        delivered_unit_source(bundle, operations),
    ]
    if static:
        sources.append(tasks.source("unit-specification-trace", {
            spec: {key: item[key] for key in ("operation", "requirements", "scenario", "relation")}
            for entries in data["items"].values() for spec, item in entries.items()
        }))
    else:
        sources.append(tasks.source("unit-specifications", {
            op: {spec: {key: value for key, value in item.items() if key != "oracle"} for spec, item in entries.items()}
            for op, entries in data["items"].items()
        }))
        sources.append(tasks.source("unit-dynamic-views", {
            key: view for key, view in data["views"].items() if key not in static_views
        }))
    verdicts = inspect(runner, unit["id"], [(key, table[key]) for key in identifiers], sources,
                       batch=len(identifiers), first=41 if static else 51, guided=True)
    for index, key in enumerate(identifiers):
        matching = [row for row in decisions if row["finding"].endswith("/" + key)]
        if matching:
            verdicts.update(inspect(runner, unit["id"], [(key, table[key])],
                                    [*sources, tasks.source("author-local-design-decisions", matching)],
                                    batch=1, first=(61 if static else 71) + index, guided=True))
    return verdicts


def normalized_verdicts(rows):
    """Keep summary inputs identical before and after the canonical checkpoint round trip."""
    return [
        {
            "check": key,
            "status": r["status"],
            "evidence": r["receipt"],
            **({"action": r["action"], "classification": r["classification"]} if r["status"] == "FINDING" else {}),
        }
        for key, r in sorted(rows.items())
    ]


def check_lists(profile):
    unit = rules()
    table = {row["id"]: row["verify"] for s in unit["stages"] for row in s["checks"]}
    phase = load_yaml(SCOPES)
    for row in phase["review_scopes"]["whole_detailed_design"]["cross_unit_checks"]:
        table[row["id"]] = row["verify"]
    return table


def review_tool_facts(evidence, build_field):
    """Keep the compiler command and result while naming its disposable input copy consistently."""
    build = evidence.get(build_field)
    if not build or not build.get("command"):
        return evidence
    command = [DELIVERY_SCRATCH_INCLUDE.sub("-I<delivery>", arg) for arg in build["command"]]
    return {**evidence, build_field: {**build, "command": command}}


def delivered_unit_source(bundle, operations):
    """Provide the original code and referenced definitions once per exact source range."""
    excerpts = {}
    assertions = {}
    for operation in operations:
        code = bundle["catalog"][operation]
        config, macros = assertion_evidence(bundle, code["text"])
        if config:
            assertions.setdefault(identity(config), config)
        return_sources = enum_return_evidence(bundle, operation).get("sources", ())
        for excerpt in (code, *code.get("support", ()), *macros, *return_sources):
            locator = f"{excerpt['path']}#{excerpt['locator']}"
            if excerpts.setdefault(locator, excerpt["text"]) != excerpt["text"]:
                raise ValueError("SWE3_CONFLICTING_VENDOR_EXCERPT:" + locator)
    if assertions:
        excerpts["Approved assertion configuration"] = json.dumps(list(assertions.values()), sort_keys=True)
    return tasks.source(
        "sealed-vendor-implementation",
        "\n\n".join(f"{locator}\n{text}" for locator, text in excerpts.items()),
    )


def inherited_review_scope(order, bundle):
    """Keep each accepted assumption and defer only a precisely allocated, out-of-pilot obligation."""
    design = bundle["handoff"]["design"]
    if not design["upstream_assumptions"]:
        return []
    source = bundle["handoff"]["source"].get("assumption_sources", {})
    approved = {row["operation"] for row in design["scenarios"]}
    pilot = set(order["pilot_operations"])
    result = []
    for assumption in design["upstream_assumptions"]:
        origin = source.get(assumption["id"], {})
        requirements = origin.get("downstream_impact", {}).get("requirements", [])
        groups = [set(bundle["requirements"].get(key, {}).get("operations", [])) for key in requirements]
        mapped = bool(groups) and all(operations and operations <= approved for operations in groups)
        affected = set().union(*groups) if mapped else set()
        deferred = bool(pilot and mapped and not affected & pilot)
        result.append({
            "assumption": assumption,
            "original_finding": origin,
            "allocated_requirements": requirements,
            "affected_operations": sorted(affected),
            "applicability": "RETAIN_FOR_FULL_MODULE" if deferred else "INDEPENDENT_REVIEW_REQUIRED",
        })
    return result


def unit_assumptions(inventory, operations, component_scopes):
    """Keep global or unresolved assumptions with every unit and scope explicitly allocated component notes."""
    return [
        row["assumption"] for row in inventory
        if row["assumption"].get("scope") not in component_scopes
        or not row["affected_operations"]
        or not operations.isdisjoint(row["affected_operations"])
    ]


def source_intake_evidence(runner, order, bundle):
    row = read(runner.run / "stages/intake.json")
    evidence = row["evidence"]
    if (
        row["order"] != order["order_sha256"]
        or row["stage"] != "intake"
        or row["sha256"] != identity(evidence)
        or evidence["swe2"] != order["input_receipt"]
        or evidence["source_files"] != bundle["files"]
    ):
        raise ValueError("SWE3_REVIEW_UNBOUND_SOURCE_INTAKE")
    manifest = bundle["manifest"]
    source = bundle["handoff"]["source"]
    return tasks.source("sealed-source-intake", {
        "accepted_swe1": {key: source[key] for key in ("order", "baseline", "baseline_sha256", "receipt_sha256")},
        "accepted_swe2": {"order": order["upstream_order"], "receipt_sha256": evidence["swe2"]},
        "runtime": evidence["runtime_preflight"],
        "scope": {"units": [unit["id"] for unit in evidence["scope"]],
                  "operations": sum(len(unit["operations"]) for unit in evidence["scope"]),
                  "module_operations": evidence["module_operations"]},
        "target": manifest["target"],
        "build": manifest["delivery"]["build"],
        "safety_scope": manifest.get("safety_scope", manifest.get("historical_safety_scope")),
        "authorities": manifest["inputs"],
        "sealed_files": evidence["source_files"],
    })


def inspect_full_design(runner, checks, sources, unit_summaries, architecture, assumptions, *, guided=False, ownership=None):
    """Keep dependency-specific whole-design checks stable when unrelated evidence changes."""
    inventory = {row["path"]: row for row in sources}
    compact_units = [
        tasks.source(uid, {**unit, "public_interfaces": {
            op: facts["signature"] for op, facts in unit["public_interfaces"].items()
        }})
        for uid, unit in unit_summaries.items()
    ]
    boundary = tasks.source("agreed-architecture", {
        "interfaces": architecture["interfaces"], "shared_resources_and_safety": architecture["analyses"],
        "deviations": architecture["deviations"],
        "assumption_limits": [
            {k: row[k] for k in ("id", "scope", "downstream_impact", "revalidation")}
            for row in architecture["upstream_assumptions"]
        ],
    })
    scope = json.loads(inventory["handoff"]["text"])
    interface_scope = tasks.source("handoff", {k: v for k, v in scope.items() if k != "candidate_baseline"})
    boundary_units = [
        tasks.source(uid, {
            **unit,
            "verdicts": [
                {k: v for k, v in row.items() if k != "evidence"}
                for row in unit["verdicts"] if row["check"] not in {"S3-SP-01", "S3-RV-01", "S3-VE-03"}
            ],
            "method_open": [{k: v for k, v in row.items() if k != "evidence"} for row in unit["method_open"]],
        })
        for uid, unit in unit_summaries.items()
    ]
    interfaces = {op: facts for unit in unit_summaries.values() for op, facts in unit["public_interfaces"].items()}
    cited = set()
    for row in assumptions:
        if "affected_operations" in row:
            cited.update(row["affected_operations"])
        cited.update(set(re.findall(r"\b[A-Za-z_][A-Za-z0-9_]*\b", str(row))) & interfaces.keys())
    if scope.get("pilot"):
        # Full allocation remains in the inherited-assumption evidence. The pilot has signatures only for its units.
        cited.intersection_update(interfaces)
    assumption_contracts = {op: interfaces[op] for op in sorted(cited)}
    if not assumption_contracts:
        assumption_contracts = {
            "scope": "The inherited assumption links select no current operation contracts.",
            "review": "Assess unresolved applicability against the agreed architecture and unit contract evidence.",
            "independent_review_required": [row["assumption"]["id"] for row in assumptions
                                            if row.get("applicability") == "INDEPENDENT_REVIEW_REQUIRED"],
            "retain_for_full_module": [row["assumption"]["id"] for row in assumptions
                                       if row.get("applicability") == "RETAIN_FOR_FULL_MODULE"],
        }
    inherited_interfaces = tasks.source("inherited-assumption-implementation", assumption_contracts)
    trace_tools = json.loads(inventory["trace-and-tools"]["text"])
    # These hashes identify the aggregate trace and handoff documents. Their checks remain bound to the full baseline.
    if "counts" in trace_tools:
        trace_tools["counts"] = {
            key: value for key, value in trace_tools["counts"].items()
            if key not in {"handoff_plan_sha256", "interface_sha256"}
        }
    ownership_sources = [
        interface_scope, inventory["agreed-architecture"], inventory["design-decisions"],
        *([tasks.source("operation-and-helper-ownership", ownership)] if ownership else []),
        *(tasks.source(uid, {key: unit.get(key) for key in
                         ("unit", "public_interfaces", "view_fingerprints", "implementation_fingerprints")})
          for uid, unit in unit_summaries.items()),
    ]
    batches = (
        ({"S3-IN-01", "S3-IN-02"}, [
            interface_scope, inventory["agreed-architecture"], tasks.source("trace-and-tools", trace_tools), inventory["design-decisions"],
            inherited_interfaces, *boundary_units,
        ]),
        ({"S3-WH-01"}, [
            interface_scope, boundary, inventory["design-decisions"], *boundary_units,
        ]),
        ({"S3-UN-02", "S3-SP-02", "S3-RV-02", "S3-WH-02", "S3-WH-03"}, [
            inventory[k] for k in (
                "handoff", "agreed-architecture", "trace-and-tools", "design-decisions",
                "set-quality-assessment", "rework-and-handoff-controls",
            ) if k in inventory
        ] + compact_units),
    )
    if not {key for key, _ in checks} <= set().union(*(ids for ids, _ in batches)):
        raise ValueError("SWE3_WHOLE_REVIEW_PACKET_SCOPE_CHANGED")
    outcomes = {}
    first = 1
    options = {"guided": True} if guided else {}
    isolated_intake = inventory.get("sealed-source-intake")
    specification_trace = inventory.get("specification-trace-scope")
    downstream_handoff = inventory.get("downstream-handoff-scope")
    for ids, evidence in batches:
        assigned = [(key, detail) for key, detail in checks if key in ids]
        scoped = [(key, detail) for key, detail in assigned if key == "S3-IN-01" and isolated_intake]
        if scoped:
            outcomes.update(inspect(runner, "whole", scoped, [isolated_intake], first=91, **options))
        ownership_checks = [row for row in assigned if row[0] == "S3-UN-02"]
        if ownership_checks:
            outcomes.update(inspect(runner, "whole", ownership_checks, ownership_sources, first=92, **options))
        specification_checks = [row for row in assigned if row[0] == "S3-SP-02" and specification_trace]
        if specification_checks:
            specification_evidence = [
                interface_scope, inventory["agreed-architecture"], inventory["design-decisions"],
                specification_trace, inventory["set-quality-assessment"],
            ]
            key, detail = specification_checks[0]
            guidance = (
                " Evaluate coverage, unique IDs and both trace "
                "directions for the complete scope, including inconsistencies between units. Reconcile all recorded "
                "unit set findings at their original check and scope using the set assessment. For an overlooked "
                "unit problem or a broader defect, cite the underlying trace or coverage evidence that demonstrates it."
            )
            outcomes.update(inspect(runner, "whole", [(key, detail + guidance)], specification_evidence,
                                    first=93, **options))
        handoff_checks = [row for row in assigned if row[0] == "S3-WH-03" and downstream_handoff]
        if handoff_checks:
            key, detail = handoff_checks[0]
            guidance = (
                " Verify the SWE.4 target and expected-result binding for items with approved item quality. "
                "Check that the remaining items and their original finding references are tracked. "
                "Identify any missing handoff artifact, incorrect binding, omitted finding or missing communication "
                "evidence that should already be present. The final receiving-role notices are issued after the gate."
            )
            handoff_evidence = [inventory[k] for k in (
                "handoff", "agreed-architecture", "design-decisions", "trace-and-tools",
                "set-quality-assessment", "rework-and-handoff-controls",
            ) if k in inventory]
            outcomes.update(inspect(runner, "whole", [(key, detail + guidance)], [*handoff_evidence, downstream_handoff],
                                    first=94, **options))
        shared = [row for row in assigned
                  if row not in scoped and row not in ownership_checks and row not in specification_checks and row not in handoff_checks]
        if shared:
            outcomes.update(inspect(runner, "whole", shared, evidence, first=first, **options))
        first += len(assigned)
    return outcomes


def inspect_unit_methods(runner, scope, checks, sources, implementation_ids, code, *, decisions=None, staged=False,
                         on_batch=None, naming_dispositions=()):
    """Give implementation properties the sealed C and retain unchanged design and code evidence."""
    code_and_design = {"ISO6-8.4.3-B", *(f"ISO6-8.4.5-{key}" for key in "ABCDE")}
    if staged:
        # PlantUML notation depends on the rendered design and its validation.
        code_and_design.add("ISO6-T05-1C")
    code_and_specs = {f"ISO6-8.4.5-{key}" for key in "FGH"}
    covered_by_code = implementation_ids | code_and_design | code_and_specs
    design_checks = [(key, detail) for key, detail in checks if key not in covered_by_code]
    table6 = [(key, detail) for key, detail in checks if key in implementation_ids]
    stable_properties = [(key, detail) for key, detail in checks if key in code_and_design]
    linked_properties = [(key, detail) for key, detail in checks if key in code_and_specs]
    stable_sources = [row for row in sources if row["path"] not in {"unit-specifications", "unit-IQ"}]
    # Keep the existing Table 6 task number so its sealed verdicts can still be reused.
    packets = (
        (1, design_checks, sources),
        (len(checks) - len(table6) + 1, table6, [*stable_sources, code]),
        (len(checks) + 1, stable_properties, [*stable_sources, code]),
        (len(checks) + len(stable_properties) + 1, linked_properties, [*sources, code]),
    )
    verdicts = {}

    def report_current(rows):
        on_batch({**verdicts, **rows})

    progress_options = {"on_batch": report_current} if on_batch is not None else {}
    for first, assigned, evidence in packets:
        if assigned:
            verdicts.update(inspect(runner, scope, assigned, evidence, first=first, guided=True, **progress_options))
            for index, (check, detail) in enumerate(assigned, first):
                review_evidence = evidence
                if naming_dispositions and check == VENDOR_NAMING_PROPERTY and verdicts[check]["status"] == "FINDING":
                    quote = " ".join(verdicts[check]["quotation"].split())
                    if any(row["signal"]["detail"] in quote for row in naming_dispositions):
                        review_evidence = [*review_evidence, tasks.source(VENDOR_NAMING_EVIDENCE, naming_dispositions)]
                        detail += (
                            " Reassess the naming finding against the human disposition for the same vendor bytes, "
                            "operation and coding-rule signal. Report JUSTIFIED and cite the disposition when it covers "
                            "the observed deviation and the remaining readability evidence is adequate. Preserve any "
                            "unresolved naming signal or other readability issue as a finding with its own underlying evidence."
                        )
                if check in (decisions or {}):
                    review_evidence = [*review_evidence, decisions[check]]
                if review_evidence is not evidence:
                    # Preserve the original packet and all neighboring verdicts.
                    verdicts.update(inspect(runner, scope, [(check, detail)], review_evidence,
                                            first=2 * len(checks) + index, guided=True, **progress_options))
    return verdicts


def inspect_unit_controls(runner, uid, checks, sources, criterion_sources, *, guided, staged):
    if not staged:
        return inspect(runner, uid, checks, sources, guided=guided, criterion_sources=criterion_sources)
    static_tool_paths = {"unit-contracts", "implementation-and-tools", "unit-resource-measurement", "upstream-assumptions"}
    tool_inputs = [source for source in sources if source["path"] in static_tool_paths]
    independent_checks = {"S3-VE-03": (91, sources)}
    if {source["path"] for source in tool_inputs} == static_tool_paths:
        independent_checks["S3-VE-02"] = (92, tool_inputs)
    if not any(key in independent_checks for key, _ in checks):
        return inspect(runner, uid, checks, sources, guided=guided, criterion_sources=criterion_sources)
    verdicts = {}
    for offset in range(0, len(checks), 8):
        ordinary = [row for row in checks[offset:offset + 8] if row[0] not in independent_checks]
        if ordinary:
            verdicts.update(inspect(runner, uid, ordinary, sources, first=offset + 1, guided=guided,
                                   criterion_sources=criterion_sources))
    for key, detail in checks:
        if key in independent_checks:
            first, inputs = independent_checks[key]
            verdicts.update(inspect(runner, uid, [(key, detail)], inputs, first=first, guided=guided,
                                    criterion_sources=criterion_sources))
    return verdicts


def unit_decision_evidence(ws, checks, uid, *, group="units"):
    edits_path = ws / "workproducts/SWE.3/decision_edits.json"
    if not edits_path.is_file():
        return []
    scope = {f"{group}/{uid}/{key}" for key, _ in checks}
    current = (edits_path.parent / "detailed_design.md").read_text()
    return [
        {"finding": row["finding"], "authored_decision": row["after"], "author_receipt": row["receipt"]}
        for row in read(edits_path)
        if row["finding"] in scope and row["after"] in current
    ]


def unit_rework_evidence(rework, uid, items, methods, baseline):
    if not rework:
        return None
    finding = rework["finding"]
    group, scope, check = finding["group"], finding["scope_id"], finding["check"]
    if not (group == "items" and scope in items or group in {"sets", "methods", "units"} and scope == uid):
        return None
    revised = items[scope][check] if group == "items" else methods.get(check) if group == "methods" else None
    return {
        "assigned_finding": finding["finding_id"],
        "original_check": check,
        "original_result": {k: finding[k] for k in ("status", "receipt", "evaluation")},
        "parent_baseline": rework["baseline"],
        "candidate_baseline": baseline,
        "planned_scope": {k: rework["plan"][k] for k in ("action", "target")},
        "candidate_result_for_same_check": revised,
        "comparison_status": "FACTORY_COMPARISON_RUNS_AFTER_THIS_INDEPENDENT_REVIEW",
    }


def unit_correction_review(rework, uid, items, methods, baseline, original_sources):
    trial = unit_rework_evidence(rework, uid, items, methods, baseline) if rework else None
    if trial:
        return (
            " Evaluate verification of the currently assigned correction from the paired evidence. "
            "Report missing or conflicting local evidence for this correction. Other open issues keep their own findings. "
            "The complete regression comparison and accept or reject disposition are outputs of the next automated "
            "phase gate. Do not request either as evidence for this inspection.",
            tasks.source("assigned-local-correction-and-regression-evidence", trial),
        )
    if original_sources:
        return (
            " This is the initial independent review of the unchanged delivery. A newly discovered "
            "defect belongs to its affected check. Review the current conformance evidence. Require paired closure "
            "and regression evidence when a correction for the defect is submitted.",
            tasks.source("initial-unit-correction-scope", {
                "stage": "INITIAL_INDEPENDENT_REVIEW",
                "unit": uid,
                "formal_correction": "NOT_SUBMITTED",
                "implementation_matches_original_delivery": True,
                "verified_source_files": original_sources,
            }),
        )
    return None


def defensive_output_review_evidence(data, unit_tools):
    """Provide scoped verification evidence when untouched C lacks lint-specific output annotations."""
    unsupported = {
        path: result for path, result in unit_tools.get("defensive_c", {}).items()
        if result["status"] == "UNSUPPORTED" and result["issues"] == ["DEFENSIVE_C_NO_EXPLICIT_OUTPUT_CONTRACT"]
        and unit_tools.get("source_files", {}).get(path) == result["metrics"]["source_sha256"]
    }
    if not unsupported:
        return None
    operations = {
        operation: {
            "file": contract["path"], "source_locator": contract["locator"],
            "output_parameter_contracts": [
                direction for direction in contract["detailed_design"]["parameters"]
                if direction["direction"] in ("out", "inout")
            ],
            "draft_SWE4_verification_objectives": {
                spec: item["oracle"] for spec, item in data["items"].get(operation, {}).items()
            },
        }
        for operation, contract in data["operations"].items()
        if contract["path"] in unsupported
        and contract["source_sha256"] == unsupported[contract["path"]]["metrics"]["source_sha256"]
    }
    if not operations:
        return None
    return tasks.source("scoped-defensive-output-evidence", {
        "lint": {path: unsupported[path] for path in sorted({row["file"] for row in operations.values()})},
        "operations": operations,
        "inspection_obligation": "Verify source reads and writes against the operation output contract and its "
        "draft SWE.4 oracle. Identify any missing or unobservable effect. The lint result remains UNSUPPORTED "
        "and the test objectives await execution.",
    })


def downstream_handoff_scope(catalog, plan, judgments):
    """Expose the actual SWE.4 bindings and keep open item judgments visible."""
    downstream = defaultdict(list)
    for row in plan["tasks"]:
        downstream[row["uspec"]].append(row)
    scope = {"plan_sha256": identity(plan), "items": {}}
    for key, item in catalog["items"].items():
        decisions = judgments[key]
        scope["items"][key] = {
            "operation": item["operation"],
            "item_quality_approved": bool(decisions) and all(row["status"] in ("PASS", "JUSTIFIED") for row in decisions.values()),
            "open_item_checks": {check: row["receipt"] for check, row in decisions.items() if row["status"] == "FINDING"},
            "verification_oracle_sha256": identity(item["oracle"]),
            "test_plan_bindings": [
                {**{k: row[k] for k in ("ut", "unit", "functions", "swrs")},
                 "matches_authored_statement": row["behaviour"] == item["statement"]}
                for row in downstream[key]
            ],
        }
    return tasks.source("downstream-handoff-scope", scope)


def review_all(ws, root, order, bundle, profile, runner, tools, progress, *, rework=None):
    table = check_lists(profile)
    architecture = bundle["handoff"]["design"]
    assumptions = architecture["upstream_assumptions"]
    full_evidence = order.get("acceptance_evidence_version") == 1 and order.get("pilot_operations") == []
    inherited = inherited_review_scope(order, bundle) if full_evidence else None
    component_scopes = {u["component"] for u in order["units"]} if full_evidence else set()
    iso = profile["asil_b_design_practices"]
    iso_checks = [
        (r["id"], "ASIL B engineering practice. " + str(r))
        for section in ("design_properties", "notations", "implementation", "implementation_properties")
        for r in iso[section]
    ]
    unit_reviews, item_reviews, support_reviews, unit_summaries = {}, {}, {}, {}
    staged = order.get("staged_review_version") == 1
    allocations = {row["id"]: row for row in read(root / "stages/decomposition.json")["evidence"]["answer"]["units"]} if staged else {}
    ownership = {}
    check_ownership = "S3-UN-02" in profile.get("whole_detailed_design", ())
    total = sum(len(u["operations"]) for u in order["units"])
    done = 0
    scoped_views = set(STATIC_VIEW_CHECKS + DYNAMIC_VIEW_CHECKS)
    remaining_per_unit = len(set(profile["per_unit"]) - scoped_views) + len(iso_checks) + 1
    final_total = remaining_per_unit * len(order["units"]) + len(profile["whole_detailed_design"]) + 1 if staged else 0
    final_checks = []

    def report_final(stage, rows=None, *, pending=None, **context):
        if not staged or rework:
            return
        if rows:
            final_checks.extend(row["status"] for row in rows.values())
        displayed = final_checks + [row["status"] for row in (pending or {}).values()]
        progress("independent_review", stage, len(displayed), final_total, final_checks=True, keep_counts=True,
                 approved=sum(status in ("PASS", "JUSTIFIED") for status in displayed),
                 findings=displayed.count("FINDING"), **context)

    for u in order["units"]:
        data = unit_evidence(ws, u)
        if check_ownership:
            ownership[u["id"]] = {
                "allocation": allocations.get(u["id"], u),
                "operation_paths_and_calls": {
                    op: {"path": record["path"], "locator": record["locator"],
                         "ordered_behavior": record["detailed_design"]["ordered_behavior"],
                         "failure_paths": record["detailed_design"]["failure_paths"]}
                    for op, record in data["operations"].items()
                },
            }
        for op, items in data["items"].items():
            if not staged:
                progress("independent_review", "RUNNING", done, total, unit=u["id"], operation=op)
            item_reviews.update(inspect_operation_items(
                runner, u, op, data["operations"][op], items, bundle, profile,
                guided=order.get("acceptance_evidence_version") == 1,
            ))
            done += 1
        unit_tools = tools["by_unit"][u["id"]]
        method_tools = {key: value for key, value in unit_tools.items()
                        if key not in {"resource_measurement", "prior_naming_dispositions"}}
        relevant_assumptions = (
            unit_assumptions(inherited, data["operations"].keys(), component_scopes) if full_evidence else assumptions
        )
        src = [
            tasks.source("unit-contracts", data["operations"]),
            tasks.source("unit-specifications", data["items"]),
            tasks.source("rendered-design", data["views"]),
            tasks.source("implementation-and-tools", review_tool_facts(method_tools, "build")),
            tasks.source(
                "unit-IQ",
                dict(
                    Counter(
                        r["status"] for items in data["items"].values() for spec in items for r in item_reviews[spec].values()
                    )
                ),
            ),
            tasks.source("safety-applicability", {"scope": bundle["manifest"]["target"], "principles": iso["coding_guidelines"]}),
            tasks.source("upstream-assumptions", relevant_assumptions),
        ]
        code = delivered_unit_source(bundle, data["operations"])
        verified_sources = tools["by_unit"][u["id"]].get("source_files", {})
        original_implementation = bool(verified_sources and data["operations"]) and all(
            verified_sources.get(bundle["catalog"][op]["path"]) == bundle["catalog"][op]["sha256"]
            for op in data["operations"]
        )
        method_scope = u["id"] + "-methods"
        report_final("RUNNING", unit=u["id"], review_scope="ASIL B methods")

        def report_methods(rows):
            report_final("RUNNING", pending=rows, unit=u["id"], review_scope="ASIL B methods")

        method_progress = {"on_batch": report_methods} if staged and not rework else {}
        method_decisions = {
            row["finding"].rsplit("/", 1)[-1]: tasks.source("author-method-decision-for-independent-evaluation", row)
            for row in unit_decision_evidence(ws, iso_checks, u["id"], group="methods")
        }
        if order.get("acceptance_evidence_version") == 1 and original_implementation:
            support_reviews[u["id"]] = inspect_unit_methods(
                runner, method_scope, iso_checks, src, {row["id"] for row in iso["implementation"]}, code,
                staged=staged, **method_progress,
                **({"decisions": method_decisions} if method_decisions else {}),
                **({"naming_dispositions": unit_tools["prior_naming_dispositions"]}
                   if "prior_naming_dispositions" in unit_tools else {}),
            )
        else:
            support_reviews[u["id"]] = inspect(
                runner, method_scope, iso_checks, src, guided=order.get("acceptance_evidence_version") == 1, **method_progress,
                **({"criterion_sources": {key: [source] for key, source in method_decisions.items()}}
                   if method_decisions else {}),
            )
        src.append(tasks.source("assessed-methods", normalized_verdicts(support_reviews[u["id"]])))
        report_final("RUNNING", support_reviews[u["id"]], unit=u["id"], review_scope="Unit and implementation")
        src.append(code)
        unit_checks = [
            (key, table[key] + " For a code identifier or value in a corrective action, cite its exact spelling in "
             "the applicable supplied evidence. The sealed vendor implementation is the "
             "original delivery. Use the verified construction evidence for any reconciled behavior.")
            for key in profile["per_unit"] if not staged or key not in STATIC_VIEW_CHECKS + DYNAMIC_VIEW_CHECKS
        ]
        if "resource_measurement" in unit_tools:
            src.append(tasks.source("unit-resource-measurement", unit_tools["resource_measurement"]))
        decisions = unit_decision_evidence(ws, unit_checks, u["id"])
        if decisions:
            src.append(tasks.source("author-unit-decisions-for-independent-evaluation", decisions))
        local_items = {spec: item_reviews[spec] for specs in data["items"].values() for spec in specs}
        verification_sources = {}
        if staged and "S3-VE-02" in profile["per_unit"]:
            register_map = tools.get("summary", {}).get("register_map_evidence")
            tool_decisions = [row for row in decisions if row["finding"] == f"units/{u['id']}/S3-VE-02"]
            if register_map:
                verification_sources["S3-VE-02"] = [tasks.source("verified-register-map", register_map)]
            if tool_decisions:
                verification_sources.setdefault("S3-VE-02", []).append(tasks.source("author-tool-evidence-decisions", tool_decisions))
            unit_checks = [(
                key, detail + " Use the recorded compiler identity for the actual target syntax check. "
                "For operations defined in headers, evaluate any actual caller measurements and the documented "
                "coverage limit and follow-up. A syntax-only check does not measure object size or stack."
                if key == "S3-VE-02" else detail
            ) for key, detail in unit_checks]
        if "S3-RV-01" in profile["per_unit"]:
            recorded_findings = [
                {"unit_specification": spec, **row}
                for spec, checks in sorted(local_items.items())
                for row in normalized_verdicts(checks) if row["status"] == "FINDING"
            ]
            verification_sources["S3-RV-01"] = [tasks.source("unit-IQ-findings", recorded_findings)]
            unit_checks = [(
                key, detail + " Reconcile the individual findings with their original check IDs and receipts. "
                "Record defects in the review evidence here and keep each existing work-product finding at its assigned scope."
                if key == "S3-RV-01" else detail
            ) for key, detail in unit_checks]
        if original_implementation and unit_tools.get("prior_naming_dispositions"):
            prior_naming = tasks.source(VENDOR_NAMING_EVIDENCE, unit_tools["prior_naming_dispositions"])
            for key, _ in unit_checks:
                if key in METHOD_FOLLOWUP_CHECKS:
                    verification_sources.setdefault(key, []).append(prior_naming)
            unit_checks = [(
                key, detail + " Reconcile the vendor naming disposition with the lint signal and independent method "
                "verdict. Report any remaining defect with primary evidence and its own corrective action."
                if key in METHOD_FOLLOWUP_CHECKS else detail
            ) for key, detail in unit_checks]
        if "S3-VE-03" in profile["per_unit"]:
            correction = unit_correction_review(
                rework, u["id"], local_items, support_reviews[u["id"]], tools["baseline"] if rework else None,
                verified_sources if original_implementation else None,
            )
            if correction:
                instruction, evidence = correction
                verification_sources["S3-VE-03"] = [evidence]
                unit_checks = [(key, detail + instruction if key == "S3-VE-03" else detail) for key, detail in unit_checks]
        if original_implementation and "S3-VE-04" in profile["per_unit"]:
            defensive = defensive_output_review_evidence(data, unit_tools)
            if defensive:
                verification_sources["S3-VE-04"] = [defensive]
                unit_checks = [
                    (key, detail + " Evaluate the source-bound alternative for the unsupported output-annotation lint. "
                     "Use the supplied C, operation output contracts and draft test oracles. Record the analysis limit "
                     "and report any unresolved defensive behavior or missing verification objective." if key == "S3-VE-04" else detail)
                    for key, detail in unit_checks
                ]
        unit_reviews[u["id"]] = inspect_unit_controls(
            runner, u["id"], unit_checks, src, verification_sources,
            guided=order.get("acceptance_evidence_version") == 1, staged=staged,
        )
        report_final("RUNNING", unit_reviews[u["id"]], unit=u["id"], review_scope="Design consistency")
        if staged:
            view_decisions = unit_decision_evidence(ws, [(key, table[key]) for key in scoped_views], u["id"])
            for static in (True, False):
                unit_reviews[u["id"]].update(inspect_design_views(
                    runner, u, allocations[u["id"]], data, bundle, profile, static=static, decisions=view_decisions
                ))
        unit_summaries[u["id"]] = {
            "unit": u,
            "verdicts": normalized_verdicts(unit_reviews[u["id"]]),
            "public_interfaces": {
                sym: {
                    "signature": f["function"],
                    "effects": f["detailed_design"]["effects"],
                    "concurrency": f["detailed_design"]["concurrency"],
                }
                for sym, f in data["operations"].items()
            },
            "method_open": [r for r in normalized_verdicts(support_reviews[u["id"]]) if r["status"] == "FINDING"],
            "view_fingerprints": {view: identity(content) for view, content in data["views"].items()},
            "implementation_fingerprints": tools["by_unit"][u["id"]].get("source_files", {}),
        }
    from .swe2_acceptance import settings
    from .swe3_disposition import recipients, rework_history

    architecture_inputs = {k: architecture[k] for k in ("interfaces", "upstream_assumptions", "deviations", "analyses")}
    if order.get("acceptance_evidence_version") == 1:
        architecture_inputs["upstream_assumptions"] = inherited if full_evidence else inherited_review_scope(order, bundle)
    phase_tools = review_tool_facts(tools["summary"], "compile")
    resources = {
        uid: evidence["resource_measurement"] for uid, evidence in tools.get("by_unit", {}).items()
        if "resource_measurement" in evidence
    }
    if resources:
        phase_tools = {**phase_tools, "unit_resource_measurement": resources}
    global_sources = [
        tasks.source(
            "handoff",
            {
                "upstream_order": order["upstream_order"],
                "receipt": order["input_receipt"],
                "scope": order["scope_count"],
                "full_module": order["total_operations"],
                "pilot": order["pilot_operations"],
                "candidate_baseline": tools["baseline"],
                "receiving_roles": recipients(order),
                "review_access": "The inspector is reading the frozen design, trace and constructed-unit evidence.",
                "agreed_delivery": "Upon acceptance the handoff stage deposits the exact design and code inventory "
                "in each receiving role's offline handoff directory. The consumer verifies the notices and all artifact hashes."
                if order.get("communication_version") == 1
                else "Read the sealed disposition of this order.",
            },
        ),
        tasks.source("agreed-architecture", architecture_inputs),
        tasks.source("trace-and-tools", phase_tools),
        tasks.source("design-decisions", (ws / "workproducts/SWE.3/detailed_design.md").read_text()),
    ]
    for uid, u in unit_summaries.items():
        global_sources.append(tasks.source(uid, u))
    # Give the set inspector the actual statements, split by coherent unit to keep the workload bounded.
    per_set = {}
    set_baselines_path = ws / UNIT_SPEC_BASELINES
    set_baselines = read(set_baselines_path) if set_baselines_path.is_file() else {}
    set_checks = [(row["id"], row) for row in profile["uspec_quality"]["set"]]
    for u in order["units"]:
        report_final("RUNNING", unit=u["id"], review_scope="USPEC configuration")
        per_set[u["id"]] = inspect_specification_set(
            runner, u, unit_evidence(ws, u)["items"], bundle, profile,
            guided=order.get("acceptance_evidence_version") == 1, staged=staged,
            configuration=set_baselines.get(u["id"]),
            decisions=unit_decision_evidence(ws, set_checks, u["id"], group="sets"),
            item_verdicts=item_reviews,
        )
        if staged:
            report_final("RUNNING", {SET_CONFIGURATION_CHECK: per_set[u["id"]][SET_CONFIGURATION_CHECK]},
                         unit=u["id"], review_scope="USPEC configuration")
    global_sources.append(tasks.source("set-quality-assessment", {k: normalized_verdicts(v) for k, v in per_set.items()}))
    whole_checks = [(k, table[k]) for k in profile["whole_detailed_design"]]
    if order.get("acceptance_evidence_version") == 1:
        if "S3-WH-03" in profile["whole_detailed_design"]:
            from ..inspection import uspec_plan

            catalog = read(ws / "workproducts/SWE.3/operation_interfaces.json")
            global_sources.append(downstream_handoff_scope(catalog, uspec_plan.build(ws), item_reviews))
        if "S3-SP-02" in profile["whole_detailed_design"] and set_baselines:
            trace_dir = ws / "workproducts/SWE.3/traceability"
            global_sources.append(tasks.source("specification-trace-scope", {
                "trace_matrices": {name: sha256_file(trace_dir / f"{name}.csv") for name in ("forward", "reverse")},
                "counts": {key: value for key, value in phase_tools.get("counts", {}).items()
                           if key in {"units", "operations", "specifications", "trace_rows"}},
                "unit_sets": {
                    uid: {
                        "specification_revision": set_baselines[uid]["source_specification_revision"],
                        "allocation": unit["unit"],
                        "operations": unit["public_interfaces"],
                        "individual_quality": [row for row in unit["verdicts"] if row["check"] == "S3-SP-01"],
                    }
                    for uid, unit in unit_summaries.items()
                },
            }))
        if "S3-IN-01" in profile["whole_detailed_design"]:
            global_sources.append(source_intake_evidence(runner, order, bundle))
        history = rework_history(runner.run, order)
        global_sources.append(
            tasks.source(
                "rework-and-handoff-controls",
                {
                    "stage": "initial independent review" if root == runner.run else "independent reinspection",
                    "settings": settings(runner.run, profile["settings"]),
                    "prior_attempts": [
                        {k: row[k] for k in ("finding", "accepted", "closed", "inspected", "decision_sha256")}
                        for row in history
                    ],
                    "handoff_evidence": {
                        "independent_review": "Each finding remains tracked under its original check and scope.",
                        "rework": "Every attempt records the correction, author checkoff, independent reinspection, "
                        "and disposition. The current attempt is undecided while its independent review is underway.",
                        "handoff": "After rework, the factory verifies the closure history and publishes its receipt links, "
                        "the exact outstanding findings, gate settings, and receiving-role notices with the final package.",
                    },
                },
            )
        )
        acceptance_notes = {
            "S3-IN-02": "Apply the inherited-assumption scope in the supplied agreed architecture. "
            "Check every INDEPENDENT_REVIEW_REQUIRED item and any unresolved applicability. "
            "For a limited pilot, keep each RETAIN_FOR_FULL_MODULE item linked to its original finding "
            "and listed operations for the full order. Its product revalidation has no verdict yet.",
            "S3-RV-02": "Evaluate the controls and evidence appropriate to this stage. Report missing or inconsistent "
            "evidence that should already exist, or a gap in how findings or rework will reach the receiving party. "
            "A later rework decision or final package cannot yet exist during its own inspection. Keep unresolved "
            "technical findings on their individual checklist items and verify their final disposition at handoff.",
            "S3-WH-02": "Use the supplied target measurements, register-map evidence and unit-level analysis limits. "
            "Distinguish the compiled probes from recorded observations about unprobed definitions. "
            "Assess each relevant observation against the approved scope and source; report any unresolved technical gap. "
            "Report missing applicable evidence and its integration follow-up. For header-defined code, "
            "syntax validation does not establish a numeric text size, data footprint or stack cost. "
            "Use actual caller or target measurements for those quantities and do not infer zero. Evaluate the "
            "recorded caller follow-up as a plan, with measurements credited when they exist.",
        }
        whole_checks = [
            (
                key,
                detail + " " + acceptance_notes[key] if key in acceptance_notes else detail,
            )
            for key, detail in whole_checks
        ]
    report_final("RUNNING", review_scope="Whole-design consistency")
    if order["pilot_operations"] and order.get("acceptance_evidence_version") != 1:
        whole = inspect(runner, "whole", whole_checks, global_sources)
    else:
        whole = inspect_full_design(
            runner, whole_checks, global_sources, unit_summaries, architecture,
            architecture_inputs["upstream_assumptions"], guided=order.get("acceptance_evidence_version") == 1,
            ownership=ownership,
        )
    from ..common import CONFIG_DIR
    from ..inspection import native_process_acceptance as native

    phase = "SWE.3"
    policy = load_yaml(CONFIG_DIR / "process-acceptance-policy.yaml")["native_processes"][phase]
    artifact = policy["documentation"]
    criterion = native.overlay({"phase": phase, "checks": [], "sha256": profile["sha256"]}, policy)["checks"][0]
    report_final("RUNNING", whole, review_scope="Handoff documentation")
    presentation = inspect(
        runner,
        "presentation",
        [
            (
                criterion["id"],
                "Only judge spelling and formatting in "
                + artifact
                + ". For a purely editorial finding cite its exact excerpt, the smallest correction and "
                "the impact on downstream behavior and evidence. Use the artifact path as target.",
            )
        ],
        [tasks.source(artifact, (ws / artifact).read_text())],
    )
    report_final("RUNNING", presentation)
    return {
        "items": item_reviews,
        "methods": support_reviews,
        "sets": per_set,
        "units": unit_reviews,
        "whole": whole,
        "presentation": presentation,
    }
