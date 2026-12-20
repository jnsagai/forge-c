"""Portable SWE.4 test instructions and deterministic GoogleTest rendering."""

from __future__ import annotations

import csv
import io
import re

from ..inspection.uspec_plan import suite_name, ut_name
from . import structured as S

TEXT = {"type": "string", "minLength": 1}


def obj(**fields):
    return {"type": "object", "additionalProperties": False, "required": list(fields), "properties": fields}


def array(item, minimum=0):
    return {"type": "array", "items": item, "minItems": minimum}


OPERATIONS = ("RESET", "DECLARE", "SET", "CALL", "ASSERT_EQUAL", "ASSERT_NOT_EQUAL", "ASSERT_TRUE", "ASSERT_FALSE")
ASSERTIONS = OPERATIONS[4:]
ACTION = obj(
    op={"type": "string", "enum": list(OPERATIONS)},
    target={"type": "string"},
    operands=array(TEXT),
    authority={"type": "string"},
)
SPEC_SCHEMA = obj(
    objective=TEXT,
    environment={"type": "string", "enum": ["HOST"]},
    limitations=TEXT,
    techniques=array(
        obj(method=TEXT, applicability={"type": "string", "enum": ["APPLIED", "NOT_APPLICABLE"]}, rationale=TEXT), 1
    ),
    preconditions=array(ACTION, 1),
    steps=array(obj(action=ACTION, expected=array(ACTION, 1)), 1),
    postconditions=array(ACTION, 1),
    cleanup=array(ACTION),
)
REVIEW_SCHEMA = obj(
    verdict={"type": "string", "enum": ["PASS", "FAIL"]},
    checks=array(obj(id=TEXT, verdict={"type": "string", "enum": ["PASS", "FAIL"]}, reason=TEXT), 1),
)
METHODS = {"requirements", "equivalence", "boundary", "interface", "fault", "structural"}
# Expressions are a restricted operand language. Only CALL may invoke the operation.
TOKEN = re.compile(
    r"\s*(0[xX][0-9A-Fa-f]+[uUlL]*|[0-9]+[uUlL]*|[A-Za-z_]\w*|->|<<|>>|==|!=|<=|>=|&&|\|\||[()\[\].&|^~!+*/%<>-])"
)
NAME = re.compile(r"[A-Za-z_]\w*\Z")
TYPE = re.compile(r"(?:const )?[A-Za-z_]\w*(?: \*)?\Z")
LVALUE = re.compile(r"[A-Za-z_]\w*(?:(?:\.|->)[A-Za-z_]\w*|\[[^\[\]]+\])*\Z")


def expression(value):
    if (
        not isinstance(value, str)
        or not value.strip()
        or len(value) > 512
        or any(x in value for x in ("++", "--", "/*", "//"))
    ):
        raise ValueError("SWE4_INVALID_OPERAND")
    tokens, pos, stack = [], 0, []
    value = value.strip()
    while pos < len(value):
        match = TOKEN.match(value, pos)
        if not match:
            raise ValueError("SWE4_INVALID_OPERAND")
        lexeme, pos = match.group(1), match.end()
        if lexeme == "(" and tokens and (NAME.fullmatch(tokens[-1]) or tokens[-1] in ("}", "]", ")")):
            raise ValueError("SWE4_OPERAND_CALL_FORBIDDEN")
        if lexeme in ("(", "["):
            stack.append(lexeme)
        elif lexeme in (")", "]"):
            if not stack or stack.pop() != {"}": "{", ")": "(", "]": "["}[lexeme]:
                raise ValueError("SWE4_INVALID_OPERAND")
        tokens.append(lexeme)
    if stack:
        raise ValueError("SWE4_INVALID_OPERAND")
    return " ".join(tokens)


def render_action(action, function, oracle, *, expected=False, gtest=True, return_type="void"):
    op, target, operands, authority = (action[k] for k in ("op", "target", "operands", "authority"))
    if expected and op not in ASSERTIONS:
        raise ValueError("SWE4_EXPECTED_RESULT_MUST_ASSERT")
    if op in ASSERTIONS:
        if not expected or target or not authority.strip() or authority not in oracle:
            raise ValueError("SWE4_ASSERTION_AUTHORITY_REQUIRED")
        arity = 2 if op in ("ASSERT_EQUAL", "ASSERT_NOT_EQUAL") else 1
        if len(operands) != arity:
            raise ValueError("SWE4_ASSERTION_ARITY")
        macro = {
            "ASSERT_EQUAL": "EXPECT_EQ",
            "ASSERT_NOT_EQUAL": "EXPECT_NE",
            "ASSERT_TRUE": "EXPECT_TRUE",
            "ASSERT_FALSE": "EXPECT_FALSE",
        }[op]
        if gtest:
            return f"{macro}({', '.join(expression(v) for v in operands)});"
        values = [expression(v) for v in operands]
        if arity == 2:
            relation = "==" if op == "ASSERT_EQUAL" else "!="
            condition = f"({values[0]}) {relation} ({values[1]})"
        else:
            condition = f"({values[0]})" if op == "ASSERT_TRUE" else f"!({values[0]})"
        return f"swe4_ok = ({condition}) && swe4_ok;"
    if op == "RESET" and not target and not operands:
        return "ut_reset_regs();"
    if op == "SET" and LVALUE.fullmatch(target) and len(operands) == 1:
        return f"{expression(target)} = {expression(operands[0])};"
    if op == "DECLARE" and NAME.fullmatch(target) and len(operands) in (1, 2) and TYPE.fullmatch(operands[0]):
        initial = expression(operands[1]) if len(operands) == 2 else ("{}" if gtest else "{0}")
        return f"{operands[0]} {target} = {initial};"
    if op == "CALL" and (not target or NAME.fullmatch(target)):
        call = f"{function}({', '.join(expression(v) for v in operands)})"
        if not target:
            return call + ";"
        if target == "swe4_ok" or return_type == "void" or (not gtest and not TYPE.fullmatch(return_type)):
            raise ValueError("SWE4_INVALID_RETURN_CAPTURE")
        return f"{'const auto' if gtest else return_type} {target} = {call};"
    raise ValueError("SWE4_UNSUPPORTED_ACTION:" + op)


def render(case, doc, oracle, *, gtest=True):
    errors = S.validate(doc, SPEC_SCHEMA)
    if errors:
        raise ValueError("SWE4_SPEC_SCHEMA:" + "; ".join(errors))
    methods = {t["method"]: t["applicability"] for t in doc["techniques"]}
    if set(methods) != METHODS or len(methods) != len(doc["techniques"]):
        raise ValueError("SWE4_TECHNIQUE_DISPOSITION_INCOMPLETE")
    if methods["requirements"] != "APPLIED":
        raise ValueError("SWE4_REQUIREMENTS_TECHNIQUE_REQUIRED")
    if doc["preconditions"][0]["op"] != "RESET":
        raise ValueError("SWE4_RESET_REQUIRED")
    if any(a["op"] == "CALL" for a in doc["preconditions"] + doc["cleanup"]):
        raise ValueError("SWE4_CALL_MUST_HAVE_EXPECTED_RESULT")
    if not any(step["action"]["op"] == "CALL" for step in doc["steps"]):
        raise ValueError("SWE4_OPERATION_CALL_REQUIRED")
    fn = case["unit"]["function"]["name"]

    def line(action, expected=False):
        if "swe4_ok" in action["target"] or any("swe4_ok" in v for v in action["operands"]):
            raise ValueError("SWE4_RESERVED_IDENTIFIER")
        return render_action(
            action,
            fn,
            oracle,
            expected=expected,
            gtest=gtest,
            return_type=case["unit"]["function"].get("returns", "void"),
        )

    lines = [line(a) for a in doc["preconditions"]]
    for step in doc["steps"]:
        lines.append(line(step["action"]))
        lines.extend(line(a, expected=True) for a in step["expected"])
    lines.extend(line(a, expected=True) for a in doc["postconditions"])
    lines.extend(line(a) for a in doc["cleanup"])
    if gtest:
        signature = f"TEST({suite_name(case['unit']['id'])}, {ut_name(case['ut'])})"
    else:
        signature = f"static void {c_name(case['ut'])}(void)"
        lines.insert(0, "int swe4_ok = 1;")
        lines.append(f'CHECK("{case["ut"]}", swe4_ok);')
    return (
        f"/** @test {case['ut']} @verifies {case['uspec']} */\n"
        f"{signature} {{\n" + "\n".join("    " + line for line in lines) + "\n}\n"
    )


def c_name(ut):
    return "ut_" + re.sub(r"[^a-z0-9]+", "_", ut.lower())


def review_errors(doc, checks):
    errors = S.validate(doc, REVIEW_SCHEMA)
    if errors:
        return errors
    found = {c["id"]: c["verdict"] for c in doc["checks"]}
    if len(found) != len(doc["checks"]) or set(found) != set(checks):
        return ["SWE4_REVIEW_CHECKLIST_INCOMPLETE"]
    if (doc["verdict"] == "PASS") != all(v == "PASS" for v in found.values()):
        return ["SWE4_REVIEW_VERDICT_INCONSISTENT"]
    return []


def export(cases):
    """Neutral step-level CSV, using stable case and step IDs for importer mapping."""
    output = io.StringIO()
    writer = csv.writer(output, lineterminator="\n")
    writer.writerow(
        [
            "External ID",
            "Step ID",
            "Summary",
            "Software Unit",
            "USPEC",
            "SWR",
            "Scenario",
            "Precondition",
            "Action",
            "Expected Result",
            "Postcondition",
            "Cleanup",
            "Environment",
            "Techniques",
            "Limitations",
            "Expected Authority",
        ]
    )

    def actions(values):
        return "\n".join(f"{a['op']} {a['target']} {' '.join(a['operands'])}".strip() for a in values)

    for case, doc in cases:
        for number, step in enumerate(doc["steps"], 1):
            writer.writerow(
                [
                    case["ut"],
                    f"{case['ut']}-{number:03}",
                    doc["objective"],
                    case["unit"]["id"],
                    case["uspec"],
                    ", ".join(case["swrs"]),
                    case.get("scenario", ""),
                    actions(doc["preconditions"]),
                    actions([step["action"]]),
                    actions(step["expected"]),
                    actions(doc["postconditions"]),
                    actions(doc["cleanup"]),
                    doc["environment"],
                    "; ".join(
                        t["method"] + " " + t["applicability"] + ": " + t["rationale"] for t in doc["techniques"]
                    ),
                    doc["limitations"],
                    "\n".join(a["authority"] for a in step["expected"]),
                ]
            )
    return output.getvalue()
