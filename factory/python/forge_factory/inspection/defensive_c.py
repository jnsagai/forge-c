"""Direct output-parameter checks for the SWE.3 defensive C review."""

from __future__ import annotations

import json
import os
import shutil
from pathlib import Path

from ..brownfield.delivery import ST_HAL_UMBRELLA, header_umbrella
from ..common import sha256_bytes, sha256_file
from ..mcp.sdk import run_argv, tool_version

WRAPPERS = {"ParenExpr", "ImplicitCastExpr", "CStyleCastExpr", "ExprWithCleanups"}
ParameterDirections = dict[int, set[tuple[str, Path | None]]]


def _unwrap(expr: dict) -> dict:
    while expr.get("kind") in WRAPPERS and expr.get("inner"):
        expr = expr["inner"][0]
    return expr


def _parameter(expr: dict, parameters: dict[str, str]) -> str | None:
    ref = _unwrap(expr).get("referencedDecl", {})
    return parameters.get(ref.get("id"))


def _output_pointee(expr: dict, parameters: dict[str, str]) -> str | None:
    expr = _unwrap(expr)
    kind, operands = expr.get("kind"), expr.get("inner", [])
    if kind == "ArraySubscriptExpr":
        return next((name for child in operands if (name := _parameter(child, parameters))), None)
    if kind == "UnaryOperator" and expr.get("opcode") == "*" and operands:
        return _parameter(operands[0], parameters)
    if kind == "MemberExpr" and operands:
        return (_parameter(operands[0], parameters) if expr.get("isArrow")
                else _output_pointee(operands[0], parameters))
    return None


def _find_access(node: dict, parameters: dict[str, str]) -> tuple[str, str] | None:
    operands = node.get("inner", [])
    if not operands:
        return None
    kind, opcode = node.get("kind"), node.get("opcode")
    first = operands[0]
    read = kind == "ImplicitCastExpr" and node.get("castKind") == "LValueToRValue"
    update = kind == "CompoundAssignOperator" or (kind == "UnaryOperator" and opcode in {"++", "--"})
    if (read or update) and (name := _output_pointee(first, parameters)):
        return "SVP-I-OUTPUT_READ", name
    if (update or (kind == "BinaryOperator" and opcode == "=")) and (name := _parameter(first, parameters)):
        return "SVP-I-OUTPUT_POINTER_REBOUND", name
    return None


def _child_nodes(node: dict):
    stack = [node]
    while stack:
        entry = stack.pop()
        yield entry
        stack.extend(reversed(entry.get("inner", [])))


def _location(node: dict) -> dict:
    location = node.get("loc") or node.get("range", {}).get("begin", {})
    return location.get("expansionLoc", location)


def _directions(function: dict, source_file: Path | None, previous: ParameterDirections) -> ParameterDirections:
    directions = {index: values.copy() for index, values in previous.items()}
    for comment in function.get("inner", []):
        if comment.get("kind") == "FullComment":
            for entry in _child_nodes(comment):
                if entry.get("kind") == "ParamCommandComment" and entry.get("explicit") and "paramIdx" in entry:
                    directions.setdefault(entry["paramIdx"], set()).add((entry["direction"], source_file))
    return directions


def _inspect_ast(ast: dict, workspace: Path, path: Path, source: bytes) -> dict:
    findings, unresolved = set(), []
    contract_files = set()
    declarations = {}
    active_file = None
    functions = outputs = 0
    for fn in ast.get("inner", []):
        loc = _location(fn)
        if loc.get("file"):
            active_file = Path(loc["file"]).resolve()
        if fn.get("kind") != "FunctionDecl":
            continue
        directions = _directions(fn, active_file, declarations.get(fn.get("previousDecl"), {}))
        if fn.get("id"):
            declarations[fn["id"]] = directions
        if active_file != path or not loc.get("tokLen"):
            continue
        body = next((child for child in fn.get("inner", []) if child.get("kind") == "CompoundStmt"), None)
        if body is None:
            continue
        functions += 1
        params = [child for child in fn.get("inner", []) if child.get("kind") == "ParmVarDecl"]
        pointers = {}
        for index, param in enumerate(params):
            annotations = directions.get(index, set())
            recorded = {direction for direction, _ in annotations}
            if "out" not in recorded:
                continue
            contract_files.update(origin for _, origin in annotations if origin and origin.is_relative_to(workspace))
            data_type = param.get("type", {})
            if recorded == {"out"} and "*" in data_type.get("desugaredQualType", data_type.get("qualType", "")):
                pointers[param["id"]] = param["name"]
            else:
                unresolved.append({"function": fn["name"], "parameter": param.get("name", ""),
                                   "reason": "OUTPUT_DIRECTION_OR_TYPE_UNRESOLVED"})
        outputs += len(pointers)
        if pointers:
            for expr in _child_nodes(body):
                finding = _find_access(expr, pointers)
                if finding:
                    rule, parameter = finding
                    offset = _location(expr).get("offset", loc.get("offset", 0))
                    line = source.count(b"\n", 0, offset) + 1
                    findings.add((rule, line, fn["name"], parameter))
    return {"definitions_checked": functions, "output_parameters_checked": outputs, "unresolved": unresolved,
            "workspace_contract_sha256": {file.relative_to(workspace).as_posix(): sha256_file(file)
                                          for file in sorted(contract_files)},
            "findings": [{"rule": rule, "line": line, "function": symbol, "parameter": parameter}
                         for rule, line, symbol, parameter in sorted(findings)]}


def inspect_source(workspace: Path, path: Path, flags: list[str]) -> dict:
    """Use Clang to classify direct accesses, using explicit Doxygen parameter directions."""
    source = path.read_bytes()
    facts = {"path": path.relative_to(workspace).as_posix(), "source_sha256": sha256_bytes(source),
             "scope": "Direct output-pointer accesses in one translation unit under the selected host C11 flags. "
                      "Alias analysis, guard ordering, ranges and safety reactions require other evidence."}
    if not shutil.which("clang"):
        return {**facts, "status": "UNAVAILABLE", "issue": "DEFENSIVE_C_CLANG_UNAVAILABLE"}
    umbrella = header_umbrella(path.relative_to(workspace).as_posix(), (workspace / ST_HAL_UMBRELLA).is_file())
    inputs = ["-include", umbrella, "-include", str(path), "-x", "c", os.devnull] if umbrella else ["-x", "c", str(path)]
    argv = ["clang", *flags, "-fsyntax-only", "-fparse-all-comments", "-Xclang", "-ast-dump=json", *inputs]
    result = run_argv(argv, workspace, 40, {"clang"})
    facts["tool_version"] = tool_version("clang")
    if result.exit_code:
        reason = "DEFENSIVE_C_ANALYSIS_TIMEOUT" if result.timed_out else "DEFENSIVE_C_AST_COMPILE_FAILED"
        return {**facts, "status": "BLOCKED", "issue": reason}
    try:
        ast = json.loads(result.stdout)
    except (ValueError, RecursionError):
        return {**facts, "status": "BLOCKED", "issue": "DEFENSIVE_C_AST_UNREADABLE"}
    if path.read_bytes() != source:
        return {**facts, "status": "BLOCKED", "issue": "DEFENSIVE_C_SOURCE_CHANGED"}
    try:
        checked = _inspect_ast(ast, workspace, path, source)
    except OSError:
        return {**facts, "status": "BLOCKED", "issue": "DEFENSIVE_C_CONTRACT_UNREADABLE"}
    issue = None
    if checked["findings"]:
        status = "FAIL"
    elif checked["unresolved"]:
        status, issue = "BLOCKED", "DEFENSIVE_C_OUTPUT_DIRECTION_UNRESOLVED"
    elif not checked["output_parameters_checked"]:
        status, issue = "UNSUPPORTED", "DEFENSIVE_C_NO_EXPLICIT_OUTPUT_CONTRACT"
    else:
        status = "PASS"
    return {**facts, **checked, "status": status, **({"issue": issue} if issue else {})}
