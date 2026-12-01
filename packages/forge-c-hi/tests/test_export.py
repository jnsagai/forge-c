"""hi export: requirements and trace links as CSV and as ReqIF 1.2 for requirements-management tools."""
from __future__ import annotations

import csv
import json
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET

from conftest import PKG, SCRIPTS

NS = {"r": "http://www.omg.org/spec/ReqIF/20110401/reqif.xsd"}


def accepted(tmp_path):
    root = tmp_path / "p"
    shutil.copytree(PKG / "examples" / "safety-supervisor" / "accepted", root)
    return root


def hi(root, *args):
    r = subprocess.run([sys.executable, "-B", str(SCRIPTS / "hi.py"), "--root", str(root), *args],
                       capture_output=True, text=True)
    return r.returncode, json.loads(r.stdout)


def test_reqif_is_well_formed_and_every_relation_points_at_an_object(tmp_path):
    root = accepted(tmp_path)
    code, out = hi(root, "export", "--format", "reqif")
    assert code == 0 and out["requirements"] == 197 and out["written"] == "hi/packages/requirements.reqif"
    doc = ET.parse(root / out["written"]).getroot()
    objs = {o.get("IDENTIFIER") for o in doc.iterfind(".//r:SPEC-OBJECT", NS)}
    assert len(objs) == len(doc.findall(".//r:SPEC-OBJECT", NS)) >= 197          # identifiers unique
    rels = doc.findall(".//r:SPEC-RELATION", NS)
    assert rels and all(r.find("r:SOURCE/r:SPEC-OBJECT-REF", NS).text in objs and
                        r.find("r:TARGET/r:SPEC-OBJECT-REF", NS).text in objs for r in rels)
    assert {s.get("LONG-NAME") for s in doc.iterfind(".//r:SPECIFICATION", NS)} == {"sys-req", "sw-req"}


def test_csv_has_one_row_per_requirement_with_its_sources(tmp_path):
    root = accepted(tmp_path)
    code, out = hi(root, "export", "--format", "csv", "--out", str(tmp_path / "r.csv"))
    assert code == 0
    rows = list(csv.DictReader((tmp_path / "r.csv").open()))
    assert len(rows) == 197 and rows[0]["id"] == "SYS-SUP-001" and "STK-SUP-001" in rows[0]["sources"]
    assert rows[0]["realised_by"].startswith("SWR-")


def test_export_without_requirements_is_an_error(tmp_project):
    (tmp_project / ".hi").mkdir()
    shutil.copy(PKG / "examples" / "safety-supervisor" / "accepted" / ".hi" / "project.json", tmp_project / ".hi")
    code, out = hi(tmp_project, "export")
    assert code == 2 and "no requirements" in out["error"]


def test_reqif_carries_the_text_of_each_need(tmp_path):
    root = accepted(tmp_path)
    code, out = hi(root, "export", "--format", "reqif")
    doc = ET.parse(root / out["written"]).getroot()
    need = [o for o in doc.iterfind(".//r:SPEC-OBJECT", NS) if o.get("LONG-NAME") == "STK-SUP-001"][0]
    values = [v.get("THE-VALUE") for v in need.iterfind(".//r:ATTRIBUTE-VALUE-STRING", NS)]
    assert any("stops running" in (v or "") for v in values)


def test_inputs_have_their_own_object_type(tmp_path):
    root = accepted(tmp_path)
    code, out = hi(root, "export", "--format", "reqif")
    doc = ET.parse(root / out["written"]).getroot()
    types = {t.get("IDENTIFIER"): t.get("LONG-NAME") for t in doc.iterfind(".//r:SPEC-OBJECT-TYPE", NS)}
    kinds = {}
    for o in doc.iterfind(".//r:SPEC-OBJECT", NS):
        kinds.setdefault(types[o.find("r:TYPE/r:SPEC-OBJECT-TYPE-REF", NS).text], 0)
        kinds[types[o.find("r:TYPE/r:SPEC-OBJECT-TYPE-REF", NS).text]] += 1
    assert kinds["Requirement"] == 197 and any(k.startswith("Input") for k in kinds)
