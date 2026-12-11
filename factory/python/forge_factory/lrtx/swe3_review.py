"""Evidence-linked item, unit and phase verdicts from the independent SWE.3 inspector."""

from collections import Counter

from ..common import load_yaml
from . import swe3_tasks as tasks
from .swe2_acceptance import identity
from .swe3_design import op_material, rules
from .swe3_handoff import SCOPES
from .swe3_workproducts import unit_evidence

T = tasks.TEXT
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


def inspect(runner, scope, checks, inputs, *, batch=8):
    """Keep approved independent batches when every input to that batch still matches."""
    sources = [tasks.source(f"E{n:02d}", s["path"] + "\n" + s["text"]) for n, s in enumerate(inputs, 1)]
    refs = {f"E{n:02d}": " ".join(s["text"].split()) for n, s in enumerate(inputs, 1)}
    result = {}
    for start in range(0, len(checks), batch):
        section = checks[start : start + batch]
        schema = tasks.obj(**{k: DISPOSITION for k, _ in section})

        def verify(rows):
            errors = []
            for key, row in rows.items():
                quote = " ".join(row["quotation"].split())
                if row["reference"] not in refs or len(quote) < 8 or quote not in refs.get(row["reference"], ""):
                    errors.append(f"SWE3_REVIEW_CITATION:{key}:use supplied E label and exact source text")
                finding = row["status"] == "FINDING"
                if (
                    finding != (row["classification"] != "NONE")
                    or finding != (row["work_product"] != "NONE")
                    or (finding and not (row["action"].strip() and row["target"].strip()))
                ):
                    errors.append("SWE3_REVIEW_FINDING_INCOMPLETE:" + key)
            return errors

        doc = runner.perform(
            "inspector",
            f"inspect-{scope}-{start + 1}",
            "Independently judge each assigned check against the supplied frozen evidence. Give its exact reference "
            "label E01, E02 etc and a verbatim quotation from the underlying evidence, then the engineering judgement. "
            "PASS requires demonstrated conformance. JUSTIFIED requires an applicable explicitly supported alternative "
            "or a genuinely inapplicable practice with rationale. A missing artifact, weak oracle, contradiction, "
            "unsupported timing or safety claim, or unresolved source divergence is a FINDING. State the smallest "
            "scope and specific corrective action. PRESENTATION alone describes a purely editorial defect in the "
            "narrative with its technical evidence intact. For each finding identify one real affected USPEC ID, "
            "operation, diagram key, unit ID or the exact narrative artifact in target. Choose the corresponding "
            "work_product. For PASS or JUSTIFIED use NONE and empty action and target. Complete all assigned checks.",
            sources,
            schema,
            verify,
            criteria=[key + " " + detail for key, detail in section],
            reserve=6500,
        )
        for key, row in doc["answer"].items():
            result[key] = {
                **row,
                "scope": scope,
                "check": key,
                "receipt": doc["receipt_sha256"],
                "evidence_sha256": identity([(s["path"], s["sha256"]) for s in inputs]),
            }
    return result


def normalized_verdicts(rows):
    return [
        {
            "check": key,
            "status": r["status"],
            "evidence": r["receipt"],
            **({"action": r["action"], "classification": r["classification"]} if r["status"] == "FINDING" else {}),
        }
        for key, r in rows.items()
    ]


def check_lists(profile):
    unit = rules()
    table = {row["id"]: row["verify"] for s in unit["stages"] for row in s["checks"]}
    phase = load_yaml(SCOPES)
    for row in phase["review_scopes"]["whole_detailed_design"]["cross_unit_checks"]:
        table[row["id"]] = row["verify"]
    return table


def review_all(ws, root, order, bundle, profile, runner, tools, progress):
    table = check_lists(profile)
    iso = profile["asil_b_design_practices"]
    iso_checks = [
        (r["id"], "ASIL B engineering practice. " + str(r))
        for section in ("design_properties", "notations", "implementation", "implementation_properties")
        for r in iso[section]
    ]
    unit_reviews, item_reviews, support_reviews, unit_summaries = {}, {}, {}, {}
    total = sum(len(u["operations"]) for u in order["units"])
    done = 0
    for u in order["units"]:
        data = unit_evidence(ws, u)
        for op, items in data["items"].items():
            progress("independent_review", "RUNNING", done, total, unit=u["id"], operation=op)
            for spec, item in items.items():
                quality = [(q["id"], str(q)) for q in profile["uspec_quality"]["individual"]]
                item_reviews[spec] = inspect(
                    runner,
                    spec,
                    quality,
                    [*op_material(bundle, u, op), tasks.source("unit-design", data["operations"][op]), tasks.source(spec, item)],
                    batch=12,
                )
            done += 1
        src = [
            tasks.source("unit-contracts", data["operations"]),
            tasks.source("unit-specifications", data["items"]),
            tasks.source("rendered-design", data["views"]),
            tasks.source("implementation-and-tools", tools["by_unit"][u["id"]]),
            tasks.source(
                "unit-IQ",
                dict(
                    Counter(
                        r["status"] for items in data["items"].values() for spec in items for r in item_reviews[spec].values()
                    )
                ),
            ),
            tasks.source("safety-applicability", {"scope": bundle["manifest"]["target"], "principles": iso["coding_guidelines"]}),
            tasks.source("upstream-assumptions", bundle["handoff"]["design"]["upstream_assumptions"]),
        ]
        support_reviews[u["id"]] = inspect(runner, u["id"] + "-methods", iso_checks, src)
        src.append(tasks.source("assessed-methods", normalized_verdicts(support_reviews[u["id"]])))
        unit_reviews[u["id"]] = inspect(runner, u["id"], [(k, table[k]) for k in profile["per_unit"]], src)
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
        }
    architecture = bundle["handoff"]["design"]
    from .swe3_disposition import recipients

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
        tasks.source(
            "agreed-architecture", {k: architecture[k] for k in ("interfaces", "upstream_assumptions", "deviations", "analyses")}
        ),
        tasks.source("trace-and-tools", tools["summary"]),
        tasks.source("design-decisions", (ws / "workproducts/SWE.3/detailed_design.md").read_text()),
    ]
    for uid, u in unit_summaries.items():
        global_sources.append(tasks.source(uid, u))
    quality = [(q["id"], str(q)) for q in profile["uspec_quality"]["set"]]
    # Give the set inspector the actual statements, split by coherent unit to keep the workload bounded.
    per_set = {}
    for u in order["units"]:
        per_set[u["id"]] = inspect(
            runner,
            u["id"] + "-set",
            quality,
            [
                tasks.source("unit-specification-set", unit_evidence(ws, u)["items"]),
                tasks.source("allocation", u),
                tasks.source("scope", bundle["manifest"]["target"]),
            ],
            batch=10,
        )
    global_sources.append(tasks.source("set-quality-assessment", {k: normalized_verdicts(v) for k, v in per_set.items()}))
    whole = inspect(runner, "whole", [(k, table[k]) for k in profile["whole_detailed_design"]], global_sources)
    from ..common import CONFIG_DIR
    from ..inspection import native_process_acceptance as native

    phase = "SWE.3"
    policy = load_yaml(CONFIG_DIR / "process-acceptance-policy.yaml")["native_processes"][phase]
    artifact = policy["documentation"]
    criterion = native.overlay({"phase": phase, "checks": [], "sha256": profile["sha256"]}, policy)["checks"][0]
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
    return {
        "items": item_reviews,
        "methods": support_reviews,
        "sets": per_set,
        "units": unit_reviews,
        "whole": whole,
        "presentation": presentation,
    }
