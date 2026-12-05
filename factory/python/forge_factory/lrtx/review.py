"""LRTX-T019 (LRTX-FR-015): independent structured inspection for the local profile.

One packet per required judgment item of the phase checklist, each with the item's full criterion text, the inspector
notes the agent prompt already carries, and the primary evidence: the files of the frozen baseline (never the author's
packets, checkpoints or answers). Each verdict is checkpointed with the baseline hash it judged. Only a complete set of
verdicts for the CURRENT baseline is aggregated, and it is recorded through the unchanged `check_inspection` operation
(same refusal of missing verdicts, same record, same gate). Deterministic items are recomputed by the engine as always.
Same-family models in separate contexts do not prove independence of model errors; that remains an open limitation.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from ..brownfield import manifest_of
from ..common import sha256_bytes, utc_now
from ..inspection import native_process_acceptance as native
from ..inspection import process_acceptance, recovery_context, recovery_findings
from ..inspection.ears import STARTUP_NO_CALL
from . import structured as S
from . import visit as V

VERDICT_SCHEMA = {"type": "object", "additionalProperties": False, "required": ["verdict", "findings", "evidence_checked"],
                  "properties": {"verdict": {"type": "string", "enum": ["PASS", "FAIL"]},
                                 # lrtx7 (2026-10-21): check_inspection accepts at most 10 findings per item
                                 "findings": {"type": "array", "maxItems": 10,
                                              "items": {"type": "string", "minLength": 10}},
                                 "evidence_checked": {"type": "array", "minItems": 1, "items": {"type": "string"}}}}
MAX_FILE_CHARS = 40_000


def source_char_limit(ws: Path) -> int:
    """A pinned loading bound, separate from complete-request context admission.

    Large peripherals can have a requirements file larger than the inherited
    40k envelope. An explicit profile override loads the WHOLE frozen file;
    S.packet and the gateway still independently refuse an oversized request.
    This does not qualify a tokenizer, enlarge model context or waive review.
    """
    manifest = json.loads((Path(ws) / ".forge-run/manifest.json").read_text())
    selected = (manifest.get("local_profile") or {}).get("id")
    if not selected:
        return MAX_FILE_CHARS
    from .profile import load

    structured = load(selected).get("structured") or {}
    limit = structured.get("inspection_max_source_chars", MAX_FILE_CHARS)
    if type(limit) is not int or not 1 <= limit <= 4 * 1024 * 1024:
        raise ValueError("PROFILE_INSPECTION_SOURCE_LIMIT_INVALID")
    return limit


SAFE_STATE_NOTE = ("This work order is ASPICE-only: the allocated safety safe state is outside the owner scope "
                   "(inspection-assessment-context outside_owner_scope). The safe-state part of SWE1-03 is satisfied "
                   "when the baseline states that no software safe state is allocated; do not fail SWE1-03 for a "
                   "missing safe state. Failure handling and reset/startup behaviour are still judged.")


def _assessment_view(ws: Path) -> dict:
    """The order's bound inspection assessment view ({} for an order without one or with a changed binding)."""
    from ..inspection.recovery_context import view

    p = Path(ws) / ".forge-run/manifest.json"
    if not p.is_file():
        return {}
    try:
        return view(json.loads(p.read_text())) or {}
    except ValueError:
        return {}


def safe_state_outside_scope(ws: Path) -> bool:
    """CAPA-083: the order's assessment view puts the allocated safety safe state outside the owner scope."""
    return "allocated safety safe state" in (_assessment_view(ws).get("outside_owner_scope") or [])


def missing_constraint_not_satisfied(ws: Path) -> bool:
    """CAPA-113: the bound view requires explicit measurable flash/RAM/stack/CPU/timing constraints and rules that a
    missing required constraint is an open input gap that does NOT satisfy the criterion."""
    v = _assessment_view(ws)
    return v.get("missing_required_constraint") == "OPEN_INPUT_GAP_NOT_SATISFIED" and \
        any("constraint" in str(e) for e in v.get("required_engineering_evidence") or [])


def out_of_context(ws: Path) -> bool:
    """The work order is developed out of context (upstream.OUT_OF_CONTEXT, owner 2026-11-09)."""
    from ..upstream import OUT_OF_CONTEXT

    m = Path(ws) / ".forge-run/manifest.json"
    return m.is_file() and (json.loads(m.read_text()).get("upstream") or {}).get("status") == OUT_OF_CONTEXT


def _notes(ws: Path, phase: str, item: str) -> list[str]:
    from ..layer import profile
    from ..workflow import prompts

    out = []
    if phase == "SWE.1":  # feature 020 (T023b): a functional-level order has its own SWE.1 inspector notes
        from .swe1_quality import _functional

        if (F := _functional(ws)) is not None:
            return F.inspector_notes(ws, item)
    if phase == "SWE.1":  # the agent inspector reads it once for all items (prompts.inspector_prompt); lrtx9: the
        out.append(prompts.OWNER_SCOPE_NOTE)  # SWE1-05 packets lacked it and failed the recorded gaps
        if item in ("SWE1-01", "SWE1-05") and out_of_context(ws):  # owner 2026-11-09
            out.append(prompts.OUT_OF_CONTEXT_NOTE)
        from .c_language_context import for_workspace

        if note := for_workspace(ws):
            out.append(note)
        if item == "SWE1-03" and safe_state_outside_scope(ws):  # CAPA-083 (run -11)
            out.append(SAFE_STATE_NOTE)
    if phase in ("SWE.2", "SWE.3"):  # the work order's peripheral (feature 009), as the builder sets it for agents
        prof = profile(ws)
        saved = prompts.PERIPHERAL["profile"]
        prompts.PERIPHERAL["profile"] = prof if prof["id"] != "rcc" else None
        try:
            note = prompts.register_note(ws)
            out.append(prompts.peripheralize(note) if note is prompts.REGISTER_BLOCK_NOTE else note)
        finally:
            prompts.PERIPHERAL["profile"] = saved
    if phase in ("SWE.4", "SWE.5", "SWE.6"):
        out.append(prompts.WORK_ORDER_SCOPE_NOTE)
    return out


# F011-T036 (owner 2026-10-24, "Reference by hash"): the SafeC engine's machine output in a semantic SWE.1 baseline
# (54 kB obligations, 37 kB oracle: over the per-source limit) reaches the inspector as path, hash and size only;
# the deterministic oracle gate checks both files. Baselines without them (Codex/Claude line) are unchanged.
ENGINE_FILES = ("workproducts/SWE.1/register_obligations.json", "workproducts/SWE.1/register_oracle.json")
ENGINE_NOTE = ("SafeC engine output (register obligations / register oracle), checked by the deterministic oracle gate; "
               "listed by hash only, not inspected text: judge the requirements, effects and traceability")

# CAPA-248 (cloud control run WO-F014-CMP-SWE1-UARTM-20261113-C03, 273 requirements): a functional SWE.1 baseline
# carries the requirement set twice - software_requirements.md (421 kB) and its machine view requirement_attributes.json
# (352 kB) - so the set inspection packet (315,657 estimated tokens) was refused PACKET_TOO_LARGE before any judgement.
# The attributes reach the inspector as a residue index instead: every attribute value of a requirement that the
# markdown block of that SWR states verbatim is checked here and left out; every value it does not state (task, key,
# a trace-link rationale, any new attribute) stays in the index. Lossless by construction: nothing is dropped unchecked.
FUNCTIONAL_ATTRS = "workproducts/SWE.1/requirement_attributes.json"
FUNCTIONAL_REQS = "workproducts/SWE.1/software_requirements.md"
ATTR_NOTE = ("Machine view of software_requirements.md. Every attribute value the markdown block of an SWR states "
             "verbatim was checked against this file and is inspected there; 'requirements' lists per SWR only the "
             "values the markdown does not state (always task and key, the identifiers open points and other "
             "requirements cite).")


# the markdown label of each attribute (lrtx/swe1_functional.assemble); an attribute without a label stays in the index
ATTR_LABELS = {"title": "Title", "type": "Type", "status": "Status", "asil": "ASIL", "cal": "CAL",
               "precondition": "Precondition", "origin_group": "Origin group", "use_cases": "Use cases",
               "operations": "Operations", "links": "Links", "verification_method": "Verification method",
               "test_level": "Test level", "allocated_interface": "Allocated interface",
               "allocated_operation": "Allocated operation"}


def _md_blocks(md: str) -> dict[str, dict[str, str]]:
    """SWR id -> {"statement": text, <label>: value} from the requirement bullets of software_requirements.md."""
    out, cur = {}, None
    for line in md.splitlines():
        m = re.match(r"^- \*\*(SWR-\d{3,})\*\* (.*)$", line)
        if m:
            cur = out.setdefault(m.group(1), {"statement": m.group(2).strip()})
            continue
        a = re.match(r"^  - ([A-Za-z][A-Za-z ]*): (.*)$", line) if cur is not None else None
        if a and a.group(1) not in cur:
            cur[a.group(1)] = a.group(2).strip()
        elif not line.startswith("  "):
            cur = None
    return out


def _link_text(ln: dict) -> str | None:
    if not isinstance(ln, dict) or set(ln) - {"kind", "input_id", "locator", "rationale"}:
        return None
    t = f"{ln.get('kind')} {ln.get('input_id')} {ln.get('locator')}"
    if ln.get("kind") == "derive" and ln.get("rationale"):
        t += f" (rationale: {str(ln['rationale']).strip()})"
    elif ln.get("rationale"):
        return None  # a trace-link rationale is not rendered
    return t


def _rendered(k: str, v, fields: dict[str, str]) -> bool:
    if k == "statement":
        return isinstance(v, str) and fields.get("statement") == v.strip()
    label = ATTR_LABELS.get(k)
    if label is None or label not in fields:
        return False
    if k == "links":
        if not isinstance(v, list):
            return False
        parts = [_link_text(ln) for ln in v]
        return None not in parts and fields[label] == ("; ".join(parts) if parts else "none")
    if k in ("use_cases", "operations"):
        return isinstance(v, list) and all(isinstance(x, str) for x in v) and \
            fields[label] == (", ".join(v) or "none")
    return isinstance(v, (str, int)) and not isinstance(v, bool) and fields[label] == str(v).strip()


def attribute_index(ws: Path) -> dict | None:
    """CAPA-248: the residue source of requirement_attributes.json, or None when the files are not both there."""
    ws = Path(ws)
    pa, pm = ws / FUNCTIONAL_ATTRS, ws / FUNCTIONAL_REQS
    if not (pa.is_file() and pm.is_file()):
        return None
    data = pa.read_bytes()
    try:
        doc = json.loads(data)
    except ValueError:
        return None
    if not isinstance(doc, dict) or not isinstance(doc.get("requirements"), list) or \
            not all(isinstance(r, dict) for r in doc["requirements"]):
        return None
    blocks = _md_blocks(pm.read_text())
    rows = []
    qualified = recovery_context.selected(manifest_of(ws))
    for r in doc["requirements"]:
        fields = blocks.get(str(r.get("id")), {})
        row = {"id": r.get("id"), **{k: v for k, v in r.items() if k != "id" and (
            k in ("task", "key") or not _rendered(k, v, fields))}}
        if qualified:
            links = row.get("links")
            if isinstance(links, list) and all(isinstance(link, dict) for link in links):
                plain = [{k: v for k, v in link.items() if k != "rationale" or link.get("kind") != "trace"}
                         for link in links]
                if _rendered("links", plain, fields):
                    del row["links"]
                    row["trace_rationales"] = {str(i + 1): link["rationale"] for i, link in enumerate(links)
                                               if link.get("kind") == "trace" and "rationale" in link}
            criterion = row.get("verification_criterion")
            if isinstance(criterion, str) and fields.get("Verification") == (
                    f"{r.get('verification_method')} ({r.get('test_level')}); passes when {criterion}"):
                del row["verification_criterion"]
        rows.append(row)
    head = {k: v for k, v in doc.items() if k != "requirements"}
    if qualified:
        head["residue_binding"] = ("trace_rationales adds the exact unrendered rationale to the specified one-based "
                                   "link of that SWR's Links line. The Verification line supplies the "
                                   "verification_criterion after 'passes when'. Unmatched values are included in full.")
    note = json.dumps({"path": FUNCTIONAL_ATTRS, "sha256": sha256_bytes(data), "bytes": len(data), "content": ATTR_NOTE,
                       **head, "requirements": rows}, indent=None)
    return {"path": f"{FUNCTIONAL_ATTRS}#residue", "text": note, "sha256": sha256_bytes(note.encode())}


# CAPA-116 (run WO-F014-CMP-SWE3-OBL-20261102-08): the frozen work products of the previous phase each checklist judges
# the phase against (SWE3-01/03 "match the software architecture"; SWE4-02/06 the units, unit specifications and design
# the tests verify; SWE5-02/05 "match the architecture"). SWE.6 judges against SWE.1, which every phase already gets.
CHECKLIST_UPSTREAM = {"SWE.3": ("SWE.2",), "SWE.4": ("SWE.3",), "SWE.5": ("SWE.2",)}


def upstream_sources(ws: Path, phase: str, bl: dict) -> list[str]:
    """CAPA-116: the frozen baseline records (files, hashes, upstream baselines: the change/trace provenance of SWE3-06),
    the files of the exact upstream baseline the phase was frozen on, and in instance mode the pinned device header and
    API contract the code is written to. An upstream baseline that is missing or changed raises (never omitted)."""
    from ..common import sha256_file
    from ..inspection.engine import Store
    from ..layer import ll_instance

    if phase not in CHECKLIST_UPSTREAM:
        return []
    ws = Path(ws)
    out = [f"configuration/baselines/{phase}/{bl['baseline_id']}.json"]
    for up in CHECKLIST_UPSTREAM[phase]:
        want = (bl.get("upstream") or {}).get(up)
        ub = next((b for b in reversed(Store(ws).baselines(up)) if want and b["baseline_hash"] == want), None)
        if ub is None:
            raise ValueError(f"UPSTREAM_BASELINE_NOT_FOUND:{phase}:{up}")
        if any(not (ws / f).is_file() or sha256_file(ws / f) != h for f, h in ub["files"].items()):
            raise ValueError(f"UPSTREAM_CHANGED:{up}")
        out.append(f"configuration/baselines/{up}/{ub['baseline_id']}.json")
        out += [f for f in ub["files"] if not f.endswith((".svg", ".reqif"))]
    if ll_instance(ws) is not None:  # validated: a declared but changed input raises
        iface = json.loads((ws / ".forge-run/manifest.json").read_text())["operation_scope"]["instance"][
            "register_interface"]
        out += [iface["device_header"], iface["api_contract"]]
    return out


def _compact_code_catalog(source: dict) -> list[dict]:
    """Keep each sealed file's identity once and bind every locator to it."""
    file_numbers = {}
    locators = []
    for entry in json.loads(source["text"]):
        origin = (entry["input_id"], entry["path"], entry["sha256"])
        number = file_numbers.setdefault(origin, len(file_numbers) + 1)
        locators.append({"file": number, "locator": entry["locator"], "operation": entry["operation"]})
    files = [{"file": number, "input_id": input_id, "path": path, "sha256": digest}
             for (input_id, path, digest), number in file_numbers.items()]
    index = {"binding": "Each code locator row's file number identifies its input ID, source path and SHA-256 here.",
             "files": files}
    index_path = source["path"].removesuffix("#code-locators") + "#code-files"
    results = []
    for path, data in ((index_path, index), (source["path"], locators)):
        text = json.dumps(data, separators=(",", ":"))
        results.append({"path": path, "text": text, "sha256": sha256_bytes(text.encode())})
    return results


def _compact_requirement_provenance(source: dict, inputs: list[dict]) -> list[dict]:
    """Keep the original document identity and encode repeated source attestations once per packet."""
    attestations = {f" ({row['revision']}, SHA-256 {row['sha256']})" for row in inputs
                    if row.get("revision") and row.get("sha256")}
    text = source["text"]
    if not attestations or " (@source:" in text:
        return [source]
    pattern = re.compile("|".join(re.escape(suffix) for suffix in sorted(attestations, key=lambda x: (-len(x), x))))
    markers = {}

    def replace(match: re.Match[str]) -> str:
        suffix = match[0]
        return markers.setdefault(suffix, f" (@source:{len(markers) + 1})")

    compact = "".join(pattern.sub(replace, line) if line.startswith("  - Source: ") else line
                      for line in text.splitlines(keepends=True))
    if not markers:
        return [source]
    index = json.dumps({
        "document": source["path"], "document_sha256": source["sha256"],
        "binding": "Each marker in a Source line stands for the exact revision and SHA-256 text here. "
                   "The Source lines retain their input IDs and locators.",
        "source_attestations": {marker: suffix for suffix, marker in markers.items()},
    }, ensure_ascii=False, separators=(",", ":"))
    if len((compact + index).encode()) >= len(text.encode()):
        return [source]
    return [{**source, "text": compact, "sha256": sha256_bytes(compact.encode())},
            {"path": source["path"] + "#source-provenance", "text": index, "sha256": sha256_bytes(index.encode())}]


def _source_lines_from_links(source, inputs, rows):
    """Reuse each row's visible Links field for its Source line only when reconstruction is byte exact."""
    from .swe1_functional import _links_line, _source_line

    marker = "  - Source: see Links and the input register\n"
    if marker in source["text"]:
        return [source]
    fields = _md_blocks(source["text"])
    ids = {r["id"]: r for r in rows}
    register = {r["input_id"]: {k: r[k] for k in ("name", "revision", "sha256")} for r in inputs}
    lines = source["text"].splitlines(keepends=True)
    row = None
    changed = False
    for i, line in enumerate(lines):
        match = re.match(r"^- \*\*(SWR-\d{3,})\*\* ", line)
        if match:
            row = ids.get(match[1])
        elif row and line.startswith("  - Source: ") and row["links"]:
            matched = (fields[row["id"]].get("Links") == _links_line(row)
                       and all(link["input_id"] in register for link in row["links"]))
            if matched and line == "  - Source: " + _source_line(row, register, recovery=True) + "\n":
                lines[i] = marker
                changed = True
        elif not line.startswith("  "):
            row = None
    if not changed:
        return [source]
    text = "".join(lines)
    table = json.dumps({"document": source["path"], "document_sha256": source["sha256"],
                        "binding": "Each marked Source line is the same row's ordered Links. For each link, render "
                                   "'<input_id> <name> <locator> (<revision>, SHA-256 <sha256>)' and join with '; '.",
                        "inputs": register}, ensure_ascii=False, separators=(",", ":"))
    if len((text + table).encode()) >= len(source["text"].encode()):
        return [source]
    return [{**source, "text": text, "sha256": sha256_bytes(text.encode())},
            {"path": source["path"] + "#source-from-links", "text": table, "sha256": sha256_bytes(table.encode())}]


def _compact_requirement_attributes(source: dict) -> list[dict]:
    """Dictionary-code repeated Markdown attributes. Preserve every line and its position for round-trip review."""
    from collections import Counter

    lines = source["text"].splitlines(keepends=True)
    tag = "  @attr:"
    if any(line.startswith(tag) for line in lines):
        return [source]
    counts = Counter(line for line in lines if line.startswith("  - ") and line.endswith("\n"))
    repeated = sorted(line for line, count in counts.items() if count >= 3 and len(line) > 18)
    if not repeated:
        return [source]
    bindings = {line: f"{tag}{i}\n" for i, line in enumerate(repeated, 1)}
    replaced = "".join(bindings.get(line, line) for line in lines)
    index = json.dumps({"document": source["path"], "input_sha256": source["sha256"],
                        "binding": "Each @attr line expands to its full requirement attribute below.",
                        "lines": {key.strip(): line for line, key in bindings.items()}},
                       ensure_ascii=False, separators=(",", ":"))
    if len((replaced + index).encode()) >= len(source["text"].encode()):
        return [source]
    return [{**source, "text": replaced, "sha256": sha256_bytes(replaced.encode())},
            {"path": source["path"] + "#repeated-attributes", "text": index, "sha256": sha256_bytes(index.encode())}]


def evidence(ws: Path, phase: str) -> tuple[dict, list[dict]]:
    """The newest frozen baseline of the phase and its files (plus the upstream SWE.1 requirements for SWE.2+)."""
    from ..inspection.engine import Store

    st = Store(Path(ws))
    bl = st.latest_baseline(phase)
    if bl is None:
        raise ValueError(f"NO_BASELINE:{phase}")
    files = [f for f in bl["files"] if not f.endswith((".svg", ".reqif"))]
    if phase != "SWE.1":
        files += [f for f in ("workproducts/SWE.1/software_requirements.md", "workproducts/SWE.1/register_effects.json")
                  if f not in files]
        files += [f for f in upstream_sources(ws, phase, bl) if f not in files]  # CAPA-116
    from ..inspection.provided_changes import REPORT_MD

    if phase in ("SWE.3", "SWE.4", "SWE.5", "SWE.6") and (Path(ws) / REPORT_MD).is_file() and REPORT_MD not in files:
        files.append(REPORT_MD)  # owner 2026-11-03 (revised): changes to provided code are reviewable
    if phase == "SWE.1":  # owner 2026-10-31 (option 1): the declared owner obligations and the inputs they cite
        from ..assurance.owner_obligations import source_paths

        files += [f for f in source_paths(ws) if f not in files]
        from .swe1 import delivered_interface  # CAPA-112: the FROZEN API's argument constants the author was given
        from .swe1_quality import _functional

        if (F := _functional(ws)) is not None:  # feature 020 (T023b): the governance package the functional links
            files += [f for f in F.set_sources(ws) if f not in files]  # and use cases refer to; the code-derived
        elif (api := delivered_interface(ws)) and api not in files:  # interface is no source (FR-003)
            files.append(api)
    limit = source_char_limit(ws)
    residue = None
    if phase == "SWE.1" and FUNCTIONAL_ATTRS in files and FUNCTIONAL_REQS in files:
        from .swe1_quality import _functional

        residue = attribute_index(ws) if _functional(ws) is not None else None  # CAPA-248
    srcs = [S.source(ws, f, max_chars=limit) for f in files if (Path(ws) / f).is_file() and f not in ENGINE_FILES
            and not (residue is not None and f == FUNCTIONAL_ATTRS)]
    if residue is not None:
        srcs.append(residue)
    for f in [f for f in files if f in ENGINE_FILES and (Path(ws) / f).is_file()]:
        data = (Path(ws) / f).read_bytes()
        note = json.dumps({"path": f, "sha256": sha256_bytes(data), "bytes": len(data), "content": ENGINE_NOTE}, indent=1)
        srcs.append({"path": f"{f}#sha256", "text": note, "sha256": sha256_bytes(note.encode())})
    m = json.loads((Path(ws) / ".forge-run/manifest.json").read_text())
    recovery = phase == "SWE.1" and m.get("vendor_code_recovery") is True
    if recovery:
        from ..governance import inventory
        from .swe1_functional import recovered_set_sources

        for i, source in enumerate(srcs):
            if source["path"] == FUNCTIONAL_REQS and source["sha256"] == bl["files"].get(FUNCTIONAL_REQS):
                inputs = inventory.load(ws)["inputs"]
                if recovery_context.selected(m):
                    rows = json.loads((Path(ws) / FUNCTIONAL_ATTRS).read_text())["requirements"]
                    pieces = _source_lines_from_links(source, inputs, rows)
                    pieces[:1] = _compact_requirement_provenance(pieces[0], inputs)
                    pieces[:1] = _compact_requirement_attributes(pieces[0])
                else:
                    pieces = _compact_requirement_provenance(source, inputs)
                srcs[i:i + 1] = pieces
                break
        for source in recovered_set_sources(Path(ws), m):
            if source["path"].endswith("#code-locators"):
                srcs.extend(_compact_code_catalog(source))
            else:
                srcs.append(source)
    ctx = json.dumps({"work_order": m["work_order"], "layer": m.get("layer"), "scope": m["scope"], "target": m["target"],
                      **({} if recovery else {"budgets": m["budgets"]}), "upstream": m.get("upstream")}, indent=1)
    srcs.append({"path": ".forge-run/manifest.json#" + ("scope-target" if recovery else "scope-target-budgets"), "text": ctx,
                 "sha256": sha256_bytes(ctx.encode())})
    from ..inspection.recovery_context import view

    context = view(m)
    if recovery and recovery_context.selected(m):
        record = f"configuration/baselines/{phase}/{bl['baseline_id']}.json"
        srcs.append(S.source(ws, record, max_chars=limit))
    if context is not None:
        text = json.dumps(context, sort_keys=True)
        srcs.append({"path": ".forge-run/manifest.json#inspection-assessment-context", "text": text,
                     "sha256": sha256_bytes(text.encode())})
    return bl, srcs


# Inspection lessons (knowledge/inspection.py) for every phase of this inspector: VALIDATED lessons only, selected
# deterministically by phase, item, layer and the work products in the packet, as one reference source after the frozen
# work products, never as instructions; ids and hashes are recorded with the inspection. A promotion trial
# (knowledge/detection_trial.py, lrtx/seeded.py --lessons) sets a lesson directory, PROPOSED retrieval or no lessons.
LESSONS: dict = {"dir": None, "include_proposed": False, "off": False}
LESSON_SOURCE = "reference/inspection-lessons.md"
INSPECTOR: dict = {"sampling": None}  # a paired trial's recorded sampling (seed); production: the gateway default


def item_lessons(ws: Path, phase: str, item_id: str, srcs: list[dict]) -> list[dict]:
    if phase == "SWE.1":
        from ..brownfield import manifest_of

        if manifest_of(ws).get("vendor_code_recovery"):
            return []
    from ..knowledge import inspection as IL
    from ..layer import layer_of

    if LESSONS["off"]:
        return []
    return IL.select(phase, item_id, layer_of(ws), {s["path"] for s in srcs}, Path(LESSONS["dir"] or IL.LESSON_DIR),
                     include_proposed=bool(LESSONS["dir"] and LESSONS["include_proposed"]))


def lesson_source(lessons: list[dict]) -> dict | None:
    from ..knowledge import inspection as IL

    text = IL.render(lessons)
    return {"path": LESSON_SOURCE, "sha256": sha256_bytes(text.encode()), "text": text} if text else None


def inspector_sampling(ws: Path, model: str) -> dict | None:
    """CAPA-195 (WO-F014-SWE1-GPIOL-20261107-L40G): the sampling of a structured inspector call. A harness (seeded
    trial, detection trial) still sets INSPECTOR["sampling"]; otherwise the profile's inspector options apply, the same
    values the semantic inspector sends (stepwise: temperature 0 + seed). Before, this path sent no temperature or seed
    while the owner-signed product-role trial declares the json_schema inspector shape as temperature 0, seed 1, so
    every SWE.1 inspection was refused before any model call (CALL_REFUSED:PRODUCT_ROLE_TRIAL_CONFIGURATION_UNDECLARED).
    A profile without inspector sampling keeps the gateway default (None), as before."""
    if INSPECTOR["sampling"] is not None:
        return INSPECTOR["sampling"]
    from .review_semantic import inspector_options

    return inspector_options(Path(ws), model)["sampling"]


def item_packet(ws: Path, phase: str, item: dict, bl: dict, srcs: list[dict], model: str, findings=None,
                previous=None, lessons: list[dict] | None = None, quality: list[str] | None = None,
                prior_checks: dict | None = None) -> dict:
    instr = (f"Inspect checklist item {item['id']} of {phase} on the frozen baseline {bl['baseline_id']} (hash "
             f"{bl['baseline_hash'][:16]}). Criterion (full text): {' '.join(str(item['criterion']).split())} "
             "Judge ONLY this criterion, ONLY from the SOURCES below (the frozen work products and the work-order "
             "context). verdict PASS only when the evidence satisfies the whole criterion; otherwise FAIL with one "
             "concrete finding per problem that names the requirement, section or file it concerns. Do not judge other "
             "criteria. evidence_checked lists the source paths you used. " + " ".join(_notes(ws, phase, item["id"])))
    if quality:  # feature 018: set-quality and carried per-requirement findings that belong to this item
        instr += (" QUALITY FINDINGS FOR THIS ITEM (Forge-C SWE.1 quality guideline: set-quality criteria judged on "
                  "this baseline, and individual-quality findings that requirements kept after their own rework): "
                  + " | ".join(quality) + " Check each against the SOURCES: FAIL this item with a concrete finding for "
                  "every one that holds; ignore one the sources refute. PASS only when none holds and the criterion is "
                  "otherwise met.")
    ref = lesson_source(lessons or [])
    if ref:  # reference data with provenance, after the frozen work products; without lessons the packet is unchanged
        srcs = [*srcs, ref]
    schema = VERDICT_SCHEMA
    if phase == "SWE.1" and recovery_context.selected(manifest_of(ws)):
        rows = json.loads((Path(ws) / ".forge-run/lrtx/SWE.1/assembly.json").read_text())["swr"]
        schema = recovery_findings.schema(schema, {s["path"] for s in srcs}, rows)
        if item["id"] == "SWE1-05" and any(q.startswith("Frozen obligation ") for q in (quality or [])):
            schema["properties"]["findings"] = {**schema["properties"]["findings"], "maxItems": 9}
        instr += (" Give a repair for each finding in order. Separate faulty target SWRs from good examples. "
                  "Use the affected task for a missing requirement or SET for a whole-baseline issue. "
                  "State the required change and how independent reinspection can prove closure.")
    if prior_checks:
        schema = recovery_findings.closure_schema(schema, prior_checks, {s["path"] for s in srcs})
        instr += (" Independently check each previous finding against its closure test and every named successor. "
                  "Cite a current source and explain what establishes closure. For every OPEN closure check, "
                  "include its ID in closure_ids of exactly one repair addressing its listed successors. "
                  "If there is no verified successor, use the original group. Add the repair if it is missing. "
                  "Use empty closure_ids for new findings. Several OPEN IDs may share one repair only if it "
                  "addresses each ID's obligation. CLOSED IDs must occur only in closure_checks. "
                  "Predecessor review: " + json.dumps(prior_checks, separators=(",", ":"), ensure_ascii=False))
    return S.packet(phase=phase, task=f"inspect:{item['id']}", role=f"swe{phase[-1]}-inspector", instructions=instr,
                    sources=srcs, criteria=[f"{item['id']}: {' '.join(str(item['criterion']).split())}"],
                    output_schema=schema, model=model, findings=findings, previous=previous,
                    output_reserve=4096 if prior_checks else 2048, assessment_workspace=Path(ws),
                    sampling=inspector_sampling(ws, model))


PENDING_RX = re.compile(r"pending|not (?:yet )?allocated|allocation review|no software safety requirement", re.I)
NO_VERIF_RX = re.compile(r"(?:no|without|missing|lacks?|not)\s+(?:explicit\s+)?(?:objective\s+)?verif|not "
                         r"(?:explicitly )?(?:verified|verifiable|measurable)", re.I)
SHARED_VERIFICATION_RX = re.compile(
    r"\bnot\s+(?:explicitly\s+)?verifiable\s+(?:by|using|with)\s+(?:one|a single|the same)\s+"
    r"(?:equivalent\s+)?(?:verification\s+)?(?:procedure|method|approach)\s+across\b", re.I
)

GAP_RX = re.compile(r"NOT_PROVIDED|not (?:been |yet )?provided|upstream (?:coverage )?gap", re.I)
# ... and only about an upstream input (lrtx9: "depends on an upstream budget that has not been provided"); a missing
# verification criterion or test is never an upstream gap
UPSTREAM_RX = re.compile(r"\bHSI\b|\bbudget|\bupstream\b|interface contract|safety allocation", re.I)
# CAPA-113: a finding that a measurable resource or timing constraint (the view's required engineering evidence) is
# missing; an objection to the status of a constraint the document states is not one, nor a finding about the HSI
# contract or the safety allocation (a recorded interface gap or outside the owner scope): those stay refuted
_CONSTRAINT = (r"(?:CPU|processor[- ]time|cycles?|cycle[- ]count|instruction[- ]count|timing|execution[- ]time|"
               r"response[- ]time|latency|deadline|flash|RAM|stack)")
CONSTRAINT_RX = re.compile(r"\b(?:no|missing|lacks?|without|nor?)\b[^.;]{0,60}?\b" + _CONSTRAINT + r"\b|\b" + _CONSTRAINT +
                           r"\b[^.;]{0,40}?\b(?:missing|unspecified|absent|undefined|not (?:stated|specified|defined|"
                           r"provided|given|allocated))\b", re.I)
NOT_CONSTRAINT_RX = re.compile(r"\bHSI\b|interface contract|safety allocation", re.I)
LATER_RX = re.compile(r"no test (?:file|procedure|case|script)|test (?:file|procedure)s? (?:is|are)? ?(?:not )?"
                      r"(?:provided|present|available)|no (?:test )?evidence .{0,80}(?:measured|verified)|not "
                      r"(?:explicitly )?measured", re.I)
# A no-write startup invariant refutes only an explicit denial of startup behaviour.
# Register-reset bits/values/semantics are distinct obligations and must retain their findings.
STARTUP_BEHAVIOUR = r"(?:reset(?:/start-?up)?|start-?up)\s+behaviou?r"
NO_STARTUP_RX = re.compile(r"\b(?:no|not|without|missing|lacks?)\s+(?:[\w,]+\s+){0,4}?" + STARTUP_BEHAVIOUR + r"\b|"
                           r"\b" + STARTUP_BEHAVIOUR + r"\s+(?:is|are)\s+(?:not|missing|absent|unspecified)\b", re.I)


def fact_conflicts(ws: Path, phase: str, item: str, findings: list[str]) -> list[str]:
    """Findings refuted by facts the evidence states (LRTX-FR-015: false rejections are measured and corrected, never
    waived): an owner's PENDING allocation decision or a recorded NOT_PROVIDED upstream gap judged as a failure, a
    missing verification criterion or startup rule that the document has, tests or measurements demanded at SWE.1, an
    SWR id that does not exist. The inspector re-judges; it may keep any finding these do not refute."""
    ws = Path(ws)
    out = []
    m = json.loads((ws / ".forge-run/manifest.json").read_text())
    pending = "PENDING owner allocation review" in str(m["target"].get("safety_allocation", ""))
    req = ws / "workproducts/SWE.1/software_requirements.md"
    text = req.read_text() if req.is_file() else ""
    verif = {s: v for s, v in re.findall(r"\*\*(SWR-\d{3})\*\*.*?\n\s*-\s*Source:.*?\n\s*-\s*Verification:\s*(.+)",
                                         text)}
    known = set(re.findall(r"\*\*(SWR-\d{3})\*\*", text))
    gaps_p = ws / "traceability/upstream_gaps.md"
    recorded_gap = gaps_p.is_file() and "NOT_PROVIDED" in gaps_p.read_text()
    startup = re.search(r"\*\*(SWR-\d{3})\*\*\s+(" + STARTUP_NO_CALL + r"[^\n]*)\n", text, re.I)
    open_gap = phase == "SWE.1" and recorded_gap and missing_constraint_not_satisfied(ws)
    for f in findings:
        # lrtx7 (2026-10-21): the Claude inspector passed SWE1-01..06 of rc1 with the same recorded gaps; the Qwen
        # inspector failed them for the gap itself, for later-phase evidence and for a startup rule the document has.
        # CAPA-113: under a bound assessment view a recorded NOT_PROVIDED required constraint is an open input gap that
        # does not satisfy the item, so a finding about that missing constraint is not refuted by the record
        kept = open_gap and CONSTRAINT_RX.search(f) and not NOT_CONSTRAINT_RX.search(f)
        if phase == "SWE.1" and recorded_gap and GAP_RX.search(f) and UPSTREAM_RX.search(f) and not kept:
            out.append(f"finding '{f[:80]}...' judges an input the owner recorded as NOT_PROVIDED as a failure: the "
                       "document records the gap in traceability/upstream_gaps.md, which is what the factory requires "
                       "for missing upstream inputs - re-judge the item on the other evidence")
        if phase == "SWE.1" and LATER_RX.search(f):
            out.append(f"finding '{f[:80]}...' asks for tests or measurements: those are SWE.4-SWE.6 work products; at "
                       "SWE.1 judge the verification criterion and whether the constraint is measurable")
        if phase == "SWE.1" and startup and startup.group(1) not in f and NO_STARTUP_RX.search(f):
            out.append(f"finding says reset/startup behaviour is not specified, but {startup.group(1)} specifies it: "
                       f"'{startup.group(2)[:100]}' - re-judge the remaining parts of the item")
        if pending and phase == "SWE.1" and PENDING_RX.search(f):
            out.append(f"finding '{f[:80]}...' judges the owner's recorded PENDING allocation decision as a failure: "
                       "per the note it is a gap recorded in traceability/upstream_gaps.md - re-judge the item on the "
                       "other evidence")
        # A claim about using one method across the set can coexist with a conformance method on each requirement.
        missing_verification = NO_VERIF_RX.search(SHARED_VERIFICATION_RX.sub(" ", f))
        for s in re.findall(r"SWR-\d{3}", f):
            if s not in known and known:
                out.append(f"finding names {s}, which is not a requirement of the document")
            elif s in verif and missing_verification and "pass" in verif[s].lower():
                out.append(f"finding says {s} lacks verification, but the document gives: '{verif[s][:100]}' - re-judge")
    return list(dict.fromkeys(out))


def _norm_path(p: str) -> str:
    """lrtx4 (2026-10-21): the model echoed the packet's 'SOURCE <path>' labels ('source safety/...',
    'source/safety/...'); a label or anchor around a provided path is not a wrong source."""
    p = re.sub(r"^(?:source|current artifact)[\s/:]+", "", p.strip().strip("`'\""), flags=re.I)
    return p.split("#", 1)[0].strip().lstrip("./")


def validate_verdict(doc: dict, paths: set[str], ws: Path | None = None, phase: str = "", item: str = "") -> list[str]:
    out = recovery_findings.validate(doc) if "repairs" in doc else []
    if ws is not None and phase in native.PHASES and item == native.doc_id(phase) and native.selected(ws, phase):
        out += native.validate_editorial(ws, phase, doc)
    if ws is not None and doc["verdict"] == "FAIL":
        out += fact_conflicts(ws, phase, item, doc["findings"])
    if doc["verdict"] == "FAIL" and not doc["findings"]:
        out.append("a FAIL verdict needs at least one concrete finding")
    if doc["verdict"] == "PASS" and doc["findings"]:
        out.append("a PASS verdict carries no findings (use FAIL when a finding exists)")
    out += [f"evidence_checked names {p}, which is not a provided source" for p in doc["evidence_checked"]
            if _norm_path(p) not in {_norm_path(x) for x in paths}]
    return out


# ---- feature 018: the set phase's quality criteria (owner 2026-11-09) ------------------------------------------------
# The SWE.1 checklist stays the gate (SWE1-01..08); each set-quality criterion of the guideline is judged over the whole
# set first and its actionable findings are handed to the checklist item they belong to (guideline section 6 / the
# item's criterion). Requirements that kept individual-quality findings after phase 1 go to SWE1-02.
SQ_ITEMS = {"SQ-01": "SWE1-05", "SQ-02": "SWE1-03", "SQ-03": "SWE1-04", "SQ-04": "SWE1-02", "SQ-05": "SWE1-02",
            "SQ-06": "SWE1-05", "SQ-07": "SWE1-02", "SQ-08": "SWE1-03", "SQ-09": "SWE1-01", "SQ-10": "SWE1-06"}
CARRIED_ITEM = "SWE1-02"
PHASE1_SOURCE = "lrtx:phase1-summary"
SET_SCHEMA = {"type": "object", "additionalProperties": False, "required": ["findings", "evidence_checked"],
              "properties": {"findings": {"type": "array", "maxItems": 20, "items": {
                  "type": "object", "additionalProperties": False,
                  "required": ["requirement_id", "severity", "evidence", "required_action", "input_uncertainty"],
                  "properties": {"requirement_id": {"type": "string", "pattern": "^(SWR-[0-9]{3,}|SET)$"},
                                 "severity": {"type": "string", "enum": ["BLOCKING", "CORRECTABLE", "EDITORIAL", "N/A"]},
                                 "evidence": {"type": "string", "minLength": 1, "maxLength": 400},
                                 "required_action": {"type": "string", "maxLength": 300},
                                 "input_uncertainty": {"type": "boolean"}}}},
                  "evidence_checked": {"type": "array", "minItems": 1, "items": {"type": "string"}}}}


def two_phase(ws: Path) -> bool:
    """The work order's profile runs the two-phase SWE.1 inspection (lrtx.swe1_quality.enabled)."""
    m = Path(ws) / ".forge-run/manifest.json"
    pid = (json.loads(m.read_text()).get("local_profile") or {}).get("id") if m.is_file() else None
    if not pid:
        return False
    from .profile import load
    from .swe1_quality import _functional, enabled

    # feature 020 (T023b, D21): a functional-level SWE.1 runs the two-phase inspection under every local profile
    return enabled(load(pid)) or _functional(ws) is not None


def set_packet(ws: Path, sq: dict, bl: dict, srcs: list[dict], model: str, findings=None, previous=None) -> dict:
    instr = (f"Inspect the COMPLETE SWE.1 requirement set on the frozen baseline {bl['baseline_id']} (hash "
             f"{bl['baseline_hash'][:16]}) against set-quality criterion {sq['id']} {sq['property']} of the Forge-C "
             f"SWE.1 requirements quality guideline: {sq['criterion']} Judge ONLY this criterion over the whole set, "
             "ONLY from the SOURCES. One finding per real gap or defect: requirement_id (the SWR concerned, or SET for "
             "a gap of the set), severity (BLOCKING: an applicable source obligation uncovered, contradiction, trace "
             "inconsistency, invented mandatory limit; CORRECTABLE: resolvable from the provided inputs; EDITORIAL: no "
             "technical change; N/A: the criterion does not apply here, give the reason), evidence quoting the "
             "document or the source, required_action, input_uncertainty true when the gap is a missing or "
             "contradictory input rather than an author defect. An empty findings list means the criterion is met. "
             "Never ask for invented budgets, behaviours or upstream needs to fill a category. evidence_checked lists "
             "the source paths you used. " + " ".join(_notes(ws, "SWE.1", "SWE1-05")))
    schema = SET_SCHEMA
    if recovery_context.selected(manifest_of(ws)):
        from copy import deepcopy
        schema = deepcopy(SET_SCHEMA)
        rows = [r["id"] for r in json.loads((Path(ws) / FUNCTIONAL_ATTRS).read_text())["requirements"]]
        fields = schema["properties"]
        fields["findings"]["items"]["properties"]["requirement_id"] = {"enum": ["SET", *sorted(rows)]}
        fields["evidence_checked"]["items"] = {"enum": sorted(s["path"] for s in srcs)}
    return S.packet(phase="SWE.1", task=f"inspect:{sq['id']}", role="swe1-inspector", instructions=instr,
                    sources=srcs, criteria=[f"{sq['id']} {sq['property']}: {sq['criterion']}"],
                    output_schema=schema, model=model, findings=findings, previous=previous, output_reserve=4096,
                    assessment_workspace=Path(ws), sampling=inspector_sampling(ws, model))


def validate_set(doc: dict, paths: set[str]) -> list[str]:
    out = [f"findings[{i}]: N/A needs the reason in evidence" for i, f in enumerate(doc.get("findings") or [])
           if f.get("severity") == "N/A" and not str(f.get("evidence") or "").strip()]
    out += [f"evidence_checked names {p}, which is not a provided source" for p in doc["evidence_checked"]
            if _norm_path(p) not in {_norm_path(x) for x in paths}]
    return out


def set_criteria(ws: Path, baseline: dict, checklist: dict) -> list[dict]:
    """Recheck previously failed set criteria first, with full coverage of the new baseline."""
    from .swe1_quality import needs_rework

    criteria = checklist["set"]
    path = ws / ".forge-run/lrtx/SWE.1/phase2/set-quality.json"
    try:
        previous = json.loads(path.read_text())
        if (previous["baseline_id"] == baseline["baseline_id"]
                or previous["guideline_sha256"] != checklist["guideline"]["sha256"]):
            return criteria
        affected = {criterion for criterion, rows in previous["findings"].items()
                    if any(needs_rework(row, checklist) for row in rows)}
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return criteria
    return sorted(criteria, key=lambda criterion: criterion["id"] not in affected)


def set_quality(ws: Path, bl: dict, srcs: list[dict], model: str, budget: dict) -> tuple[dict, dict, list[str]]:
    """Feature 018 phase 2: SQ-01..10 over the frozen set (one checkpointed call each, bound to the baseline hash).
    Returns (findings per SQ id, quality notes per checklist item, notes for unjudged criteria)."""
    from . import swe1_quality as Q

    cl = Q.quality_checklist()
    p1 = Path(ws) / ".forge-run/lrtx" / Q.SUMMARY
    carried = json.loads(p1.read_text()).get("carried_findings", []) if p1.is_file() else []
    text = json.dumps({"carried_findings": carried}, indent=1, sort_keys=True)
    srcs = [*srcs, {"path": PHASE1_SOURCE, "text": text, "sha256": sha256_bytes(text.encode())}]
    paths = {s["path"] for s in srcs}
    found, per_item, unjudged = {}, {}, []
    for sq in set_criteria(ws, bl, cl):
        rec = V.run_task(ws, "SWE.1", f"inspect:{bl['baseline_hash'][:16]}:{sq['id']}",
                         lambda fi, pr, sq=sq: set_packet(ws, sq, bl, srcs, model, fi, pr),
                         lambda d: validate_set(d, paths), budget)
        if rec["status"] != "VALID":
            unjudged.append(f"LRTX_SET_QUALITY_UNJUDGED:{sq['id']}: {(rec.get('errors') or ['?'])[0]}"[:300])
            continue
        found[sq["id"]] = rec["doc"]["findings"]
        for f in rec["doc"]["findings"]:
            if Q.needs_rework(f, cl) or (recovery_context.selected(manifest_of(ws))
                                       and (f.get("input_uncertainty") or f["severity"] == "EDITORIAL")):
                per_item.setdefault(SQ_ITEMS[sq["id"]], []).append(
                    f"{sq['id']} {f['severity']} {f['requirement_id']}: {f['evidence']} -> {f['required_action']}")
    for f in carried:
        per_item.setdefault(CARRIED_ITEM, []).append(
            f"{f['quality_id']} {f['severity']} {f['requirement_id']} (kept after its per-requirement rework): "
            f"{f['evidence']} -> {f.get('required_action') or ''}")
    S.record(ws, "SWE.1/phase2/set-quality.json", {"schema": "forge-c/swe1-set-quality/1", "at": utc_now(),
                                                    "baseline_id": bl["baseline_id"],
                                                    "guideline_sha256": cl["guideline"]["sha256"],
                                                    "findings": found, "to_items": per_item, "unjudged": unjudged})
    Q.report(ws)
    return found, per_item, unjudged


def visit(ws: Path, phase: str, model: str, max_calls: int | None = None, resume: bool = False,
          time_budget_s: float | None = None) -> dict:
    """One inspection (or its continuation after a time box). Verdicts already judged for this baseline are reused."""
    from ..registry.agents import load_agents

    role = f"swe{phase[-1]}-inspector"
    budget, _f = V.open_visit(Path(ws), phase + "-inspect", resume, list,
                              max_calls or {a.id: a for a in load_agents()[0]}[role].max_turns, time_budget_s)
    try:
        return _visit(Path(ws), phase, model, budget)
    except V.Continue as c:
        return _reply(Path(ws), phase, "CONTINUE", [f"time box used; resumes at {c}"], budget)


def _visit(ws: Path, phase: str, model: str, budget: dict) -> dict:
    from ..inspection.engine import Store
    from . import tools as T

    ws = Path(ws)
    role = f"swe{phase[-1]}-inspector"
    st = Store(ws)
    try:
        bl, srcs = evidence(ws, phase)
    except (ValueError, S.PacketRefused) as exc:
        return _reply(ws, phase, "FAILED", [str(exc)])
    if phase == "SWE.1":
        from ..inspection import partial

        partial.pin_scope(st)
    items = [c for c in st.applicable(st.checklist(phase))["checks"]
             if c.get("required") and not c.get("deterministic_check")]
    paths = {s["path"] for s in srcs}
    native_review = native.selected(ws, phase)
    verdicts, issues, contested, withdrawn, lessons = {}, [], {}, {}, {}
    quality, set_found, unjudged = {}, {}, []
    previous_checks = {}
    closure_results = {}
    if phase == "SWE.1" and recovery_context.selected(manifest_of(ws)):
        from ..inspection import recovery_lineage
        try:
            ledger = recovery_lineage.review(ws, bl, model, budget)
            previous_checks = recovery_findings.previous_checks(st, bl, ledger)
        except (OSError, KeyError, ValueError, S.PacketRefused) as exc:
            return _reply(ws, phase, "FAILED", [f"SWE1_LINEAGE_REVIEW:{exc}"], budget)
    else:
        ledger = {}
    if phase == "SWE.1" and two_phase(ws):  # feature 018: the set's quality criteria before the gate items
        set_found, quality, unjudged = set_quality(ws, bl, srcs, model, budget)
    if ledger and unjudged:
        return _reply(ws, phase, "FAILED", unjudged, budget)
    coverage_gaps = []
    for old, successors in ledger.get("sources", {}).items():
        for key, matches in successors.items():
            if not matches:
                task, identity = key.split("|", 1)
                detail = f"Frozen obligation {key} from {old[:12]} has no independently verified successor."
                quality.setdefault("SWE1-05", []).append(detail)
                coverage_gaps.append(recovery_findings.encode({
                    "targets": [], "examples": [], "group": task, "category": "source_trace",
                    "action": f"Restore the supported obligation of {identity} or supply its source-backed successor.",
                    "closure": "Independent lineage inspection verifies preservation on the new baseline."}, detail))
    for it in items:
        # the checkpoint key binds the verdict to the baseline it judged: a new baseline is a new task
        task = f"inspect:{bl['baseline_hash'][:16]}:{it['id']}"
        item_sources = srcs
        if native_review and it["id"] == native.doc_id(phase):
            artifact = native.policy(ws, phase)["documentation"]
            item_sources = [source for source in srcs if source["path"] == artifact]
        les = item_lessons(ws, phase, it["id"], item_sources) if item_sources is srcs else []
        ipaths = paths | ({LESSON_SOURCE} if les else set()) if item_sources is srcs else {artifact}
        lessons[it["id"]] = [{k: x[k] for k in ("id", "version", "sha256", "purpose")} for x in les]
        rec = V.run_task(ws, phase, task,
                         lambda fi, pr, it=it, les=les, sources=item_sources:
                         item_packet(ws, phase, it, bl, sources, model, fi, pr, les,
                                     quality.get(it["id"]), previous_checks.get(it["id"])),
                         lambda d, it=it, ipaths=ipaths: validate_verdict(d, ipaths, ws, phase, it["id"])
                         + recovery_findings.validate_closure(d, previous_checks.get(it["id"], {})), budget,
                         **({"reuse_failed_inspection": False} if native_review else {}))
        d = rec["doc"]
        if rec["status"] != "VALID":
            exhausted = _retry_exhaustion(ws, phase, bl, it["id"], rec, budget)
            if exhausted is not None:
                return exhausted
            # lrtx8 (2026-10-21): an inspector that keeps a finding the evidence refutes after its repairs. The verdict
            # is recorded as given with ALL its findings (LRTX-FR-015: never waived); the refutations are recorded
            # beside it as contested, measured false-rejection candidates. Any other defect leaves the item missing.
            conf = fact_conflicts(ws, phase, it["id"], d["findings"]) if isinstance(d, dict) and \
                isinstance(d.get("findings"), list) else []
            if not (conf and set(rec["errors"]) <= set(conf) and not S.validate(d, VERDICT_SCHEMA)
                    and not validate_verdict(d, ipaths)
                    and not recovery_findings.validate_closure(d, previous_checks.get(it["id"], {}))):
                issues += [f"{it['id']}: {e}" for e in rec["errors"][:3]]
                continue
            contested[it["id"]] = conf
        if d.get("closure_checks"):
            closure_results[it["id"]] = recovery_findings.audit_closures(d)
        defects = list(d["findings"])
        if "repairs" in d:
            defects = [recovery_findings.encode({k: v for k, v in r.items() if k != "closure_ids"}, f)
                       for r, f in zip(d["repairs"], defects, strict=True)]
        if it["id"] == "SWE1-05":
            # The sealed ledger retains every gap. Release one actionable predecessor at a time
            # while preserving all independent phase findings within the evidence MCP's ten slots.
            defects.extend(coverage_gaps[:1])
        verdicts[it["id"]] = {"verdict": "FAIL" if defects else d["verdict"], "findings": defects,
                              "evidence_refs": [f"configuration/baselines/{phase}/{bl['baseline_id']}.json",
                                                *[e for e in d["evidence_checked"]  # lessons are no work product
                                                  if _norm_path(e) != LESSON_SOURCE][:8]]}
        # CAPA-076 (owner option A, 2026-10-31): findings a rejected answer stated and the accepted answer no longer
        # carries are reported, not silently lost. Verdict and gate are unchanged.
        kept = set(d["findings"])
        dropped = []
        for att in rec.get("attempts") or []:
            dropped += [f for f in att.get("rejected_findings") or [] if f not in kept and f not in dropped]
        if dropped:
            withdrawn[it["id"]] = dropped
    if issues:  # incomplete: nothing is recorded (an aggregate never invents a verdict)
        return _reply(ws, phase, "FAILED", issues, budget)
    if st.latest_baseline(phase)["baseline_hash"] != bl["baseline_hash"]:
        return _reply(ws, phase, "FAILED", ["BASELINE_CHANGED_DURING_INSPECTION"], budget)
    try:
        res = T.call(ws, "forge-evidence-mcp", "check_inspection",
                     {"phase": phase, "baseline_id": bl["baseline_id"], "verdicts": verdicts}, role, phase)
    except ValueError as exc:  # pydantic ValidationError: a contract mismatch is a factory finding, not a crash
        return _reply(ws, phase, "FAILED", [f"LRTX_INSPECTION_RECORD_REFUSED:{' '.join(str(exc).split())[:240]}"],
                      budget)
    S.record(ws, f"{phase}/inspection-record.json", {"at": utc_now(), "baseline_id": bl["baseline_id"],
                                                     "result": res, "items": sorted(verdicts),
                                                     **({"prior_finding_closures": closure_results}
                                                        if closure_results else {}),
                                                     "contested_findings": contested,
                                                     "withdrawn_in_repair": withdrawn,
                                                     **({"inspection_lessons": lessons}
                                                        if any(lessons.values()) else {}),
                                                     **({"set_quality": set_found, "quality_to_items": quality}
                                                        if set_found or quality else {})})
    if (res.get("metrics") or {}).get("handler_executed") is False:
        # CAPA-203: the record itself was refused before its handler ran (e.g. denied: MISSION_NOT_REGISTERED); no
        # inspection exists, so this is no rework finding - a FAILED reply lets the refusal bound (CAPA-085) block
        # instead of a REINSPECT/REWORK loop (30 cycles on L44E)
        return _reply(ws, phase, "FAILED", [f"LRTX_INSPECTION_RECORD_DENIED:{i}" for i in res.get("issues") or []]
                      or ["LRTX_INSPECTION_RECORD_DENIED"], budget)
    if phase == "SWE.1" and res["status"] == "PASS" and not process_acceptance.selected(ws):
        partial.propose(st, model, budget)
    status = "PASS" if res["status"] == "PASS" else "REWORK"
    notes = [f"LRTX_INSPECTOR_FINDING_CONTESTED:{i}: {c}" for i, cs in contested.items() for c in cs]
    notes += [f"LRTX_INSPECTOR_FINDING_WITHDRAWN_IN_REPAIR:{i}: {f}" for i, fs in withdrawn.items() for f in fs]
    notes += unjudged
    return _reply(ws, phase, status, list(res.get("issues") or []) + notes, budget,
                  list(res.get("artifact_refs") or []))


def _retry_exhaustion(ws: Path, phase: str, bl: dict, item: str, rec: dict, budget: dict) -> dict | None:
    from ..inspection.completeness import RETRY_EXHAUSTED

    reason = (rec.get("inspector_retry") or {}).get("exhaustion")
    if reason is None:
        return None
    issues = [f"{RETRY_EXHAUSTED}:{item}:{reason}", *[f"{item}: {e}" for e in rec["errors"][:3]]]
    return _reply(ws, phase, "FAILED", issues, budget,
                  retry_exhaustion={"baseline_hash": bl["baseline_hash"], "item": item, "reason": reason,
                                    "attempts": len(rec["attempts"])})


def _reply(ws: Path, phase: str, status: str, issues: list[str], budget: dict | None = None,
           artifacts: list[str] | None = None, *, retry_exhaustion: dict | None = None) -> dict:
    doc = {"status": status, "artifacts": artifacts or [], "issues": [i[:V.ISSUE_MAX] for i in issues[:20]],
           "next_action": "next" if status == "PASS" else "rework"}  # CAPA-098: the agent-output contract bound
    S.record(ws, f"{phase}/inspect-reply.json", doc)
    S.record(ws, f"{phase}/inspect-reply-issues.json", {"issues": [i[:2000] for i in issues[:20]]})
    if status != "CONTINUE":
        V.close_visit(budget)
    p = Path(ws) / ".forge-run/lrtx" / phase / "inspections.jsonl"
    p.parent.mkdir(parents=True, exist_ok=True)
    row = {"at": utc_now(), "status": status, "calls": (budget or {}).get("calls", 0), "issues": doc["issues"][:10]}
    if retry_exhaustion is not None:
        row["retry_exhaustion"] = retry_exhaustion
    with p.open("a") as f:
        f.write(json.dumps(row, sort_keys=True) + "\n")
    return doc
