"""Reopen the sealed architecture and the exact delivered C and hardware authorities it accepted."""

import json
import re
from collections import defaultdict
from pathlib import Path

from ..common import sha256_bytes, sha256_file
from . import swe3_module
from .swe2_acceptance import archive_bytes, archive_text, identity
from .swe2_aligned import input_file
from .swe3_handoff import accepted_architecture, unit_inventory


def group_inventory(design, names=None):
    """Use one stable SWU for each existing architectural responsibility."""
    groups = defaultdict(list)
    for row in design["scenarios"]:
        groups[row["component"], row["element"]].append(row["operation"])
    result = []
    for (component, element), operations in sorted(groups.items()):
        suffix = re.fullmatch(r"SC_[A-Z0-9]+_([0-9]{2,})", element)
        if not suffix:
            raise ValueError(f"SWE3_UNKNOWN_SCENARIO_ID:{element}")
        unit = f"SWU-{component.split('_')[0]}-{suffix[1]}"
        result.append(
            {"id": unit, "component": component, "operations": operations, "responsibility": (names or {}).get(element, element)}
        )
    return unit_inventory(design, result)


def module_identity(units, upstream):
    components = {unit["component"] for unit in units}
    modules = {component.partition("_")[2].lower() for component in components}
    if len(modules) != 1 or any(not re.fullmatch(r"(?:HAL|LL)_[A-Z][A-Z0-9_]*", component) for component in components):
        raise ValueError("SWE3_UNBOUND_MODULE_COMPONENTS")
    module, = modules
    if upstream and upstream.casefold() != module:
        raise ValueError("SWE3_UPSTREAM_MODULE_MISMATCH")
    return module


def signature(name, source, line):
    """Read the real C declarator starting at the indexed definition line."""
    decl = " ".join(" ".join(source.splitlines()[line - 1 :]).partition("{")[0].split())
    match = re.fullmatch(r"([a-zA-Z_][\w\s*]*?)\s*\b" + re.escape(name) + r"\s*\(([^()]*)\)", decl)
    if not match:
        raise ValueError(f"SWE3_DEFINITION_NOT_RESOLVED:{name}")
    returns = re.sub(r"\b(?:static|inline|__STATIC_INLINE|__STATIC_FORCEINLINE|__weak)\s*", "", match[1]).strip()
    params = []
    for param in (s.strip() for s in match[2].split(",")):
        if param in {"", "void"}:
            continue
        part = re.fullmatch(r"(.+?)\b([A-Za-z_]\w*)", param)
        if not part:
            raise ValueError(f"SWE3_PARAMETER_NOT_RESOLVED:{name}:{param}")
        params.append({"name": part[2], "type": part[1].strip()})
    return {"name": name, "returns": returns, "params": params}


def manual_sections(files):
    """Project the exact sealed RM sources into the section paths used by native register verification."""
    from ..workorder import split_sections

    derived = {}
    for rel, data in files.items():
        name = Path(rel)
        if name.parent.as_posix() != "inputs" or not name.name.startswith("RM") or name.suffix != ".md":
            continue
        parts, _ = split_sections(data.decode("utf-8"), name.stem.split("-")[0])
        for path, text in parts.items():
            value = text.encode("utf-8")
            if path in derived and derived[path] != value:
                raise ValueError("SWE3_AMBIGUOUS_SEALED_MANUAL_SECTION:" + path)
            derived[path] = value
    return derived


def open_sources(architecture: Path, source: Path, *, read_bytes=None, archive_files=None):
    if (read_bytes is None) != (archive_files is None):
        raise ValueError("SWE3_ARCHIVE_READER_INCOMPLETE")
    handoff = accepted_architecture(architecture, read_bytes=read_bytes)
    source = Path(source)
    delivery = source.parent / "delivered"

    def source_bytes(relative):
        path = Path(relative)
        if path.is_absolute() or path.as_posix() != relative or ".." in path.parts or not path.parts:
            raise ValueError(f"SWE3_UNSAFE_ARCHIVE_INPUT:{relative}")
        raw = read_bytes(source / path, optional=True)
        return raw if raw is not None else read_bytes(delivery / "files" / path)

    def source_hash(relative):
        if read_bytes is None:
            return sha256_file(input_file(source, relative))
        return sha256_bytes(source_bytes(relative))

    cut = handoff["source"]
    manifest = json.loads(archive_bytes(source / ".forge-run/manifest.json", read_bytes=read_bytes))
    if manifest["work_order"] != cut["order"] or manifest["purpose"] != "ASPICE_ONLY":
        raise ValueError("SWE3_WRONG_SWE1_SOURCE")
    # These three fields are SWE.2 producer metadata added after its input hash was computed.
    previous = {k: v for k, v in cut.items() if k not in {"module", "execution_mode", "assumption_sources"}}
    files = {
        path: source_hash(path)
        for path in (".forge-run/manifest.json", cut["baseline_file"], cut["inspection_file"])
    }
    files.update(cut["artifact_sha256"])
    files.update({r["path"]: r["sha256"] for r in [*manifest["inputs"], *manifest["delivered"]]})
    if identity({"files": files, "handoff": previous}) != handoff["inputs"]:
        raise ValueError("SWE3_SOURCE_MANIFEST_CHANGED")
    for path, digest in files.items():
        if source_hash(path) != digest:
            raise ValueError(f"SWE3_FROZEN_INPUT_CHANGED:{path}")
    delivered = json.loads(archive_bytes(delivery / "intake.json", read_bytes=read_bytes))
    if delivered["work_order"] != cut["order"] or delivered["status"] != "ACCEPTED":
        raise ValueError("SWE3_DELIVERY_NOT_ACCEPTED")
    if read_bytes is not None:
        manifest_files = {row["path"]: row["sha256"] for row in manifest["delivered"]}
        delivered_files = {row["path"]: row["sha256"] for row in delivered["files"]}
        if (len(manifest_files) != len(manifest["delivered"]) or len(delivered_files) != len(delivered["files"])
                or manifest_files != delivered_files or archive_files(delivery / "files") != delivered_files.keys()):
            raise ValueError("SWE3_DELIVERY_ARCHIVE_MISMATCH")
    for row in delivered["files"]:
        path = delivery / "files" / row["path"]
        if (
            row["sha256"] != files.get(row["path"])
            or path.is_symlink()
            or not path.resolve().is_relative_to((delivery / "files").resolve())
            or (sha256_file(path) if read_bytes is None else sha256_bytes(read_bytes(path))) != row["sha256"]
        ):
            raise ValueError(f"SWE3_DELIVERY_CHANGED:{row['path']}")
    design = handoff["design"]
    evidence = json.loads(archive_bytes(source / "inputs/vendor-recovery-evidence.json", read_bytes=read_bytes))["entries"]
    catalog = {e["operation"]: e for e in evidence if e["kind"] == "vendor_code"}
    for e in evidence:
        if e["sha256"] != files.get(e["path"]):
            raise ValueError(f"SWE3_UNBOUND_REFERENCE:{e['path']}")
    requirements = json.loads(archive_bytes(source / "workproducts/SWE.1/requirement_attributes.json", read_bytes=read_bytes))["requirements"]
    req = {r["id"]: r for r in requirements}
    if set(req) != {x["requirement"] for x in design["allocation"]} or len(req) != len(requirements):
        raise ValueError("SWE3_REQUIREMENT_INVENTORY_MISMATCH")
    dynamic = archive_text(architecture / "baselines" / handoff["baseline"] / "architecture_dynamic.puml", read_bytes=read_bytes)
    names = dict(re.findall(r"^group (SC_[A-Z0-9_]+) +(.+)$", dynamic, re.M))
    units = group_inventory(design, names)
    module = module_identity(units, cut.get("module"))
    code_files = {rel: (input_file(source, rel).read_text() if read_bytes is None else source_bytes(rel).decode("utf-8"))
                  for rel in {r["path"] for r in catalog.values()}}
    functions = {}
    for unit in units:
        for row in unit["operations"]:
            symbol = row["operation"]
            entry = catalog.get(symbol, {})
            definition = entry.get("definition", {})
            if (
                definition.get("name") != symbol
                or definition.get("file") != entry["path"]
                or not entry["path"].startswith(f"software/{unit['component'].split('_')[0].lower()}/")
            ):
                raise ValueError(f"SWE3_OPERATION_NOT_DELIVERED:{symbol}")
            functions[symbol] = signature(symbol, code_files[entry["path"]], definition["line"])
    return {
        "handoff": handoff,
        "manifest": manifest,
        "module": module,
        "delivery": delivered,
        "files": files,
        "units": units,
        "requirements": req,
        "functions": functions,
        "catalog": catalog,
        "authorities": [e for e in evidence if e["kind"] != "vendor_code"],
        "source": source,
        "architecture": architecture,
    }


def operation_sources(bundle, operation):
    """Keep direct requirement allocation and architecture-only refinement distinguishable."""
    code = bundle["catalog"][operation]
    design = bundle["handoff"]["design"]
    scenario = next(r for r in design["scenarios"] if r["operation"] == operation)
    direct = [r for r in bundle["requirements"].values() if operation in r["operations"]]
    parents = [r["requirement"] for r in design["allocation"] if r["element"] == scenario["element"]]
    links = {(link["input_id"], link["locator"]) for requirement in direct for link in requirement["links"]}
    source_refs = [e for e in bundle["authorities"] if e["kind"] == "datasheet" or (e["input_id"], e["locator"]) in links]
    if not direct:
        # Refer to the accepted architectural rationale for this symbol, including feature restrictions.
        configured = swe3_module.rules(bundle).get("architecture_only_authorities", [])
        sections = {section for row in configured if operation.startswith(tuple(row["operation_prefixes"]))
                    for section in row["sections"]}
        source_refs.extend(
            e
            for e in bundle["authorities"]
            if e["locator"] in sections
        )
    return {
        "scenario": scenario,
        "signature": bundle["functions"][operation],
        "code": code,
        "direct": [
            {"id": r["id"], "statement": r["statement"], "precondition": r.get("precondition"), "links": r["links"]}
            for r in direct
        ],
        "scenario_requirements": sorted(parents),
        "hardware": source_refs,
        "applicability": [
            a
            for a in design["upstream_assumptions"] + design["deviations"]
            if operation in str(a) or any(r["id"] in str(a) for r in direct)
        ],
    }
