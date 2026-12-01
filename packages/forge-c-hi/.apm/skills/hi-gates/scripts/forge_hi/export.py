"""Export requirements and trace links for requirements-management tools (CSV, ReqIF 1.2).

ReqIF (OMG ReqIF 1.2) is the exchange format that DOORS, Polarion, Jama, codebeamer and others import. The export
holds one SPEC-OBJECT per requirement and per input need, one SPEC-RELATION per trace link, and one SPECIFICATION per
stage. It is written from the files on disk; nothing is changed in the project.
"""
from __future__ import annotations

import csv
import hashlib
import io
import re
from pathlib import Path
from xml.sax.saxutils import escape

from .config import load_project
from .io import read_json

STAGES = ("sys-req", "sw-req")
NEED = re.compile(r"^\s*[-*]\s+\*\*((?:STK|CON)-[A-Z0-9_]+-\d{3})\*\*\s+(.*)$")
ROW = re.compile(r"^\|\s*((?:STK|CON)-[A-Z0-9_]+-\d{3})\s*\|\s*(.*?)\s*\|\s*$")
ATTRS = ("ID", "Text", "Stage", "Sources", "Verification", "Safety relevant", "Status")


def _items(root: Path) -> list[dict]:
    out = []
    for stage in STAGES:
        p = root / "hi" / stage / "requirements.json"
        if p.is_file():
            for it in read_json(p).get("items", []):
                out.append({"stage": stage, **it})
    return out


def _input_texts(root: Path, project: dict) -> dict[str, str]:
    """The text of each need and constraint, from the Markdown inputs (bullets `- **ID** text` or table rows)."""
    out: dict[str, str] = {}
    for inp in project.get("inputs", []):
        p = root / inp["path"]
        if p.suffix != ".md" or not p.is_file():
            continue
        cur = None
        for line in p.read_text(encoding="utf-8").splitlines():
            m = NEED.match(line) or ROW.match(line)
            if m:
                cur = m.group(1)
                out[cur] = m.group(2).strip()
            elif cur and line.startswith("  ") and line.strip():
                out[cur] += " " + line.strip()
            else:
                cur = None
    return out


def _links(root: Path) -> list[dict]:
    p = root / "hi" / "trace.json"
    return read_json(p).get("links", []) if p.is_file() else []


def to_csv(root: Path) -> str:
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(["id", "stage", "text", "sources", "verification_method", "safety_relevant", "status", "realised_by"])
    children: dict[str, list[str]] = {}
    for ln in _links(root):
        children.setdefault(ln["from"], []).append(ln["to"])
    for it in _items(root):
        w.writerow([it["id"], it["stage"], it.get("text", ""), " ".join(s["id"] for s in it.get("sources", [])),
                    it.get("verification_method", ""), (it.get("attributes") or {}).get("safety_relevant", ""),
                    it.get("status", ""), " ".join(sorted(set(children.get(it["id"], []))))])
    return buf.getvalue()


def _ident(*parts: str) -> str:
    return "_" + hashlib.sha256("/".join(parts).encode()).hexdigest()[:24]


def to_reqif(root: Path, created: str) -> str:
    project = load_project(root)
    pid = project.get("project_id", "project")
    items = _items(root)
    ids = {it["id"] for it in items}
    needs = sorted({ln["from"] for ln in _links(root)} - ids)
    dt = _ident(pid, "dt-string")
    otype, rtype = _ident(pid, "obj-type"), _ident(pid, "rel-type")
    itype = _ident(pid, "input-type")
    stype = _ident(pid, "spec-type")
    attr = {a: _ident(pid, "attr", a) for a in ATTRS}
    x = ['<?xml version="1.0" encoding="UTF-8"?>',
         '<REQ-IF xmlns="http://www.omg.org/spec/ReqIF/20110401/reqif.xsd">',
         f'<THE-HEADER><REQ-IF-HEADER IDENTIFIER="{_ident(pid, "header")}"><CREATION-TIME>{created}</CREATION-TIME>'
         f'<REQ-IF-TOOL-ID>forge-c-hi</REQ-IF-TOOL-ID><REQ-IF-VERSION>1.0</REQ-IF-VERSION>'
         f'<SOURCE-TOOL-ID>forge-c-hi</SOURCE-TOOL-ID><TITLE>{escape(pid)}</TITLE></REQ-IF-HEADER></THE-HEADER>',
         '<CORE-CONTENT><REQ-IF-CONTENT>',
         f'<DATATYPES><DATATYPE-DEFINITION-STRING IDENTIFIER="{dt}" LAST-CHANGE="{created}" LONG-NAME="String" '
         'MAX-LENGTH="100000"/></DATATYPES>',
         '<SPEC-TYPES>',
         f'<SPEC-OBJECT-TYPE IDENTIFIER="{otype}" LAST-CHANGE="{created}" LONG-NAME="Requirement"><SPEC-ATTRIBUTES>']
    for a in ATTRS:
        x.append(f'<ATTRIBUTE-DEFINITION-STRING IDENTIFIER="{attr[a]}" LAST-CHANGE="{created}" LONG-NAME="{a}">'
                 f'<TYPE><DATATYPE-DEFINITION-STRING-REF>{dt}</DATATYPE-DEFINITION-STRING-REF></TYPE>'
                 '</ATTRIBUTE-DEFINITION-STRING>')
    x.append('</SPEC-ATTRIBUTES></SPEC-OBJECT-TYPE>')
    x.append(f'<SPEC-OBJECT-TYPE IDENTIFIER="{itype}" LAST-CHANGE="{created}" LONG-NAME="Input (need, constraint or '
             'decision)"><SPEC-ATTRIBUTES>')
    for a in ATTRS:
        x.append(f'<ATTRIBUTE-DEFINITION-STRING IDENTIFIER="{_ident(pid, "iattr", a)}" LAST-CHANGE="{created}" '
                 f'LONG-NAME="{a}"><TYPE><DATATYPE-DEFINITION-STRING-REF>{dt}</DATATYPE-DEFINITION-STRING-REF></TYPE>'
                 '</ATTRIBUTE-DEFINITION-STRING>')
    x += ['</SPEC-ATTRIBUTES></SPEC-OBJECT-TYPE>',
          f'<SPEC-RELATION-TYPE IDENTIFIER="{rtype}" LAST-CHANGE="{created}" LONG-NAME="derives"/>',
          f'<SPECIFICATION-TYPE IDENTIFIER="{stype}" LAST-CHANGE="{created}" LONG-NAME="Requirement set"/>',
          '</SPEC-TYPES><SPEC-OBJECTS>']

    def obj(oid: str, values: dict[str, str], is_input: bool = False) -> str:
        defs = {a: _ident(pid, "iattr", a) for a in ATTRS} if is_input else attr
        vals = "".join(f'<ATTRIBUTE-VALUE-STRING THE-VALUE="{escape(str(v), {chr(34): "&quot;"})}"><DEFINITION>'
                       f'<ATTRIBUTE-DEFINITION-STRING-REF>{defs[a]}</ATTRIBUTE-DEFINITION-STRING-REF></DEFINITION>'
                       '</ATTRIBUTE-VALUE-STRING>' for a, v in values.items())
        return (f'<SPEC-OBJECT IDENTIFIER="{_ident(pid, "obj", oid)}" LAST-CHANGE="{created}" LONG-NAME="{escape(oid)}">'
                f'<TYPE><SPEC-OBJECT-TYPE-REF>{itype if is_input else otype}</SPEC-OBJECT-TYPE-REF></TYPE>'
                f'<VALUES>{vals}</VALUES></SPEC-OBJECT>')

    texts = _input_texts(root, project)
    for n in needs:
        x.append(obj(n, {"ID": n, "Text": texts.get(n, ""), "Stage": "input", "Status": "input"}, is_input=True))
    for it in items:
        x.append(obj(it["id"], {"ID": it["id"], "Text": it.get("text", ""), "Stage": it["stage"],
                                "Sources": " ".join(s["id"] for s in it.get("sources", [])),
                                "Verification": it.get("verification_method", ""),
                                "Safety relevant": str((it.get("attributes") or {}).get("safety_relevant", "")),
                                "Status": it.get("status", "")}))
    x.append('</SPEC-OBJECTS><SPEC-RELATIONS>')
    known = ids | set(needs)
    for ln in _links(root):
        if ln["from"] in known and ln["to"] in known:
            x.append(f'<SPEC-RELATION IDENTIFIER="{_ident(pid, "rel", ln["from"], ln["to"])}" LAST-CHANGE="{created}">'
                     f'<TYPE><SPEC-RELATION-TYPE-REF>{rtype}</SPEC-RELATION-TYPE-REF></TYPE>'
                     f'<SOURCE><SPEC-OBJECT-REF>{_ident(pid, "obj", ln["from"])}</SPEC-OBJECT-REF></SOURCE>'
                     f'<TARGET><SPEC-OBJECT-REF>{_ident(pid, "obj", ln["to"])}</SPEC-OBJECT-REF></TARGET></SPEC-RELATION>')
    x.append('</SPEC-RELATIONS><SPECIFICATIONS>')
    for stage in STAGES:
        mine = [it for it in items if it["stage"] == stage]
        if not mine:
            continue
        x.append(f'<SPECIFICATION IDENTIFIER="{_ident(pid, "spec", stage)}" LAST-CHANGE="{created}" '
                 f'LONG-NAME="{stage}"><TYPE><SPECIFICATION-TYPE-REF>{stype}</SPECIFICATION-TYPE-REF></TYPE><CHILDREN>')
        for it in mine:
            x.append(f'<SPEC-HIERARCHY IDENTIFIER="{_ident(pid, "h", stage, it["id"])}" LAST-CHANGE="{created}">'
                     f'<OBJECT><SPEC-OBJECT-REF>{_ident(pid, "obj", it["id"])}</SPEC-OBJECT-REF></OBJECT>'
                     '</SPEC-HIERARCHY>')
        x.append('</CHILDREN></SPECIFICATION>')
    x += ['</SPECIFICATIONS></REQ-IF-CONTENT></CORE-CONTENT></REQ-IF>']
    return "\n".join(x) + "\n"


def export(root: Path, fmt: str, out: Path | None, created: str) -> dict:
    if fmt not in ("csv", "reqif"):
        raise ValueError(f"unknown export format {fmt}; use csv or reqif")
    items = _items(root)
    if not items:
        raise ValueError("no requirements to export (hi/sys-req or hi/sw-req)")
    text = to_csv(root) if fmt == "csv" else to_reqif(root, created)
    dest = out or (root / "hi" / "packages" / f"requirements.{fmt}")
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(text, encoding="utf-8")
    return {"cmd": "export", "status": "DONE", "format": fmt, "requirements": len(items),
            "links": len(_links(root)),
            "written": dest.relative_to(root).as_posix() if dest.is_relative_to(root) else str(dest)}
