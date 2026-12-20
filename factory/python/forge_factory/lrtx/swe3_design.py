"""Model-authored operation design, PlantUML views, and EARS specifications, in dependency order."""

import json
import re
import subprocess
from collections import Counter, defaultdict
from functools import lru_cache
from html import unescape
from os.path import commonprefix
from pathlib import Path
from tempfile import TemporaryDirectory

from ..brownfield.api_index import _range as c_definition_range
from ..brownfield.scope import _balanced, _split_top, index as index_c, strip_comments
from ..common import load_yaml, sha256_bytes
from ..governance.vendor_recovery import unqualified_input_assertion
from ..inspection import ears
from ..inspection.views import plantuml_jar
from . import swe3_diagrams as diagrams
from . import swe3_module
from . import swe3_tasks as tasks
from .swe2_acceptance import identity, read
from .swe2_aligned import input_file
from .swe3_handoff import SCOPES
from .swe3_sources import operation_sources as bound_operation_sources

T = tasks.TEXT
PORT = tasks.obj(name=T, direction={"type": "string", "enum": ["in", "out", "inout"]}, domain=T, constraints=T)
MEMBER_CONSTANT = re.compile(r"\b\w+\s*(?:->|\.)\s*(\w+)\s*=(?!=)\s*([A-Z][A-Z0-9]+(?:_[A-Za-z0-9]+)+)\b")
DIAGRAM_ASSIGNMENT = re.compile(r"\b(\w+)\s*=(?!=)\s*([A-Z][A-Z0-9]+(?:_[A-Za-z0-9]+)+)\b")
REGISTER_MASK = re.compile(r"\b((?:[A-Z][A-Z0-9]+_){2})[A-Za-z0-9_]+_MASK\b")
POINTER_TYPE = re.compile(r"\b([A-Za-z_]\w*)(?:\s+(?:const|volatile|restrict))*\s*\*")
TYPEDEF_NAME = re.compile(r"\b[A-Za-z_]\w*TypeDef\b")
TYPEDEF_BODY = re.compile(
    r"\btypedef\s+(?P<kind>enum|struct)\b[^;{}]*\{(?P<body>[^{}]*)\}\s+(?P<name>[A-Za-z_]\w*)\s*;"
)
TYPEDEF_FIELD = re.compile(r"\b([A-Za-z_]\w*TypeDef)(?:\s*\*+\s*|\s+)([A-Za-z_]\w*)\s*(?:\[[^\]\n]+\])?\s*;")
C_IDENTIFIER = re.compile(r"\b[A-Za-z_][A-Za-z0-9_]*\b")
STATUS_LITERAL = r"[A-Z][A-Z0-9_]*_[A-Z][A-Z0-9_]*"
INDEXED_CALL = re.compile(
    r"\b([A-Za-z_]\w*)\s*\(\s*([A-Za-z_]\w*)\s*->\s*([A-Za-z_]\w*)\s*\[\s*([^\]]+?)\s*\]"
)
TYPED_DECLARATION = re.compile(
    r"(?m)^[ \t]*((?:(?:const|volatile|__IO|__I|__O|__IM|__OM|__IOM)\s+)*"
    r"(?:[A-Za-z_]\w*TypeDef|u?int(?:8|16|32|64)_t)"
    r"(?:\s*\*+\s*|\s+)[A-Za-z_]\w*(?:\s*\[[^\]\n]+\])*)[ \t]*;"
)
DIRECT_BIT_WRITE = re.compile(
    r"\{\s*(SET_BIT|CLEAR_BIT)\s*\(\s*\w+\s*->\s*(\w+)\s*,\s*([A-Z][A-Z0-9_]+)\s*\)\s*;\s*\}\s*$"
)
REGISTER_PATH = r"[A-Za-z_]\w*(?:\s*->\s*[A-Za-z_]\w*)+"
HELPER_REGISTER_CLAIM = re.compile(
    r"\b(?P<helper>[A-Za-z_]\w*)\s+(?i:(?:places|copies|loads|writes|sets|programs)\b"
    r"(?:\s+(?P<transfer>[^.;\n]{1,112}?)\s+(?:into|to))?\s+)(?P<registers>[A-Z][A-Z0-9_]*(?:-\d{1,2})?"
    r"(?:\s*/\s*[A-Z][A-Z0-9_]*(?:-\d{1,2})?)+)\b"
)
REGISTER_CLEAR_SEQUENCE = re.compile(
    rf"\b(?P<temporary>[A-Za-z_]\w*)\s*=\s*(?P<read>{REGISTER_PATH})\s*;\s*"
    r"(?P<clear>(?:(?P=temporary)\s*&=\s*~\s*\(\s*[A-Z][A-Z0-9_]*(?:\s*\|\s*[A-Z][A-Z0-9_]*)*\s*\)\s*;\s*)+)"
    rf"(?P<write>{REGISTER_PATH})\s*=\s*(?P=temporary)\s*;",
)
REGISTER_FIELD_ASSIGNMENT = rf"&=\s*~\s*([A-Z][A-Z0-9_]*)\s*;\s*\w+\s*\|=\s*({REGISTER_PATH})\s*;"
REGISTER_FIELD_SEQUENCE = re.compile(
    rf"\b(?P<temporary>[A-Za-z_]\w*)\s*=\s*(?P<read>{REGISTER_PATH})\s*;\s*"
    r"(?P<assignments>(?:(?P=temporary)\s*&=\s*~\s*[A-Z][A-Z0-9_]*\s*;\s*"
    rf"(?P=temporary)\s*\|=\s*{REGISTER_PATH}\s*;\s*)+)"
    rf"(?P<write>{REGISTER_PATH})\s*=\s*(?P=temporary)\s*;",
)
NUMERIC_FIELD_ORACLE = re.compile(
    rf"\(\s*(?P<register>{REGISTER_PATH})\s*&\s*(?P<mask>0[xX][0-9a-fA-F]+)[uUlL]*\s*\)"
    rf"\s*(?:==|(?i:equals))\s*(?P<value>{REGISTER_PATH})\b",
)
NUMERIC_CLEAR_CHECK = re.compile(
    r"\(\s*(?P<register>[A-Za-z_]\w*)\s*&\s*(?P<mask>0x[0-9a-f]+)[ul]*\s*\)\s*==\s*(?:0x)?0[ul]*\b", re.I,
)
NUMERIC_CLEAR_FIELDS = re.compile(r"\s*\((?P<fields>[^()\n]{1,250})\)")
NUMERIC_CLEAR_DASH_FIELDS = re.compile(r"\s*(?P<delimiter>[–—])\s*(?P<fields>[^\n]{1,700}?)(?P=delimiter)")
PROPOSED_ZERO_FIELD_CHECK = re.compile(
    r"\(\s*(?P<register>[A-Za-z_]\w*)\s*&\s*(?P<mask>0x[0-9a-f]+)[ul]*\s*\)\s*==\s*(?:0x)?0[ul]*\b"
    r"[^.;\n]{0,100}?\bto\s+(?:verify|confirm)\s+(?:that\s+)?(?P<field>[A-Za-z_]\w*)"
    r"(?:\s*\[\s*\d+(?::\d+)?\s*\])?\s*==\s*(?:0x)?0+[ul]*\b",
    re.I,
)
REGISTER_CLEAR_EVIDENCE = "verified-register-clear-masks"
REGISTER_FIELD_EVIDENCE = "verified-register-field-masks"
WEAK_CALLBACK_EVIDENCE = "verified-weak-callback-body"
EVENT_ISOLATION_CONDITION = re.compile(r"\bno other enabled(?: [a-z]+){0,2} events? (?:is|are) pending\b", re.I)
EVENT_ISOLATION_ORACLE = re.compile(r"\ball other events\s+(?:are\s+)?(?:disabled|unenabled|masked|not pending|unpending)\b", re.I)
EACH_PENDING_EVENT = re.compile(r"\b(?:each|every) enabled and pending(?: [a-z]+){0,2} events?\b", re.I)
SINGLE_EVENT_SCOPE = re.compile(r"\b(?:exactly|at most|only) one (?:enabled )?(?:[a-z]+ ){0,2}event\b", re.I)
BUILD_DEFINITION_CONDITION = re.compile(r"\b(?i:build\s+defines\s+)`?[A-Z][A-Z0-9_]*_[A-Z0-9_]+\b")
ALTERNATIVE_BUILD_RESPONSES = re.compile(r"\bvariant\s+(\d+),\s+or\s+[a-z][a-z_]*\s+[^.;\n]*?\bvariant\s+(\d+)\b", re.I)
BIT_MACRO_EXPANSIONS = {"SET_BIT": "(REG,BIT)((REG)|=(BIT))", "CLEAR_BIT": "(REG,BIT)((REG)&=~(BIT))"}
C_LOCATOR = re.compile(
    r"(?P<file>[\w./-]+\.[ch])(?:\s*#\s*(?P<symbol>[A-Za-z_]\w*)\s*[:,]?)?"
    r"\s*[:#,]?\s*L(?P<start>\d+)(?:\s*[-–]\s*L?(?P<end>\d+))?\b"
)
QUOTED_C_LOCATOR = re.compile(
    r"(?P<file>[\w./-]+\.[ch])\s*#\s*(?P<quote>['\"`])(?P<symbol>[^\r\n]+?)(?P=quote)"
    r"\s*:\s*L(?P<start>\d+)(?:\s*[-–]\s*L?(?P<end>\d+))?\b"
)
LABELED_C_LOCATOR = re.compile(
    r"(?i:\b(?:delivered\s+)?C\s+(?:revision|source|implementation))"
    r"(?:\s+(?i:of\s+)?|(?=[A-Za-z]+_))"
    r"(?P<locator>(?P<symbol>[A-Za-z_]\w*)\s*:\s*L(?P<start>\d+)(?:\s*[-–]\s*L?(?P<end>\d+))?\b)"
)
C_LOCATOR_DIGEST = re.compile(
    C_LOCATOR.pattern + r"(?P<digest_note>\s*\(\s*sha[- ]?256\s*[:=]?\s*(?P<digest>[0-9a-f]{8,64})\s*\))",
    re.IGNORECASE,
)
SHORT_SOURCE_DIGEST = re.compile(
    r"\b(?:delivered\s+(?:source|file)|source\s+(?:file|excerpt))\s+sha[- ]?256\s*[:=]?\s*([0-9a-f]{1,7})\b",
    re.IGNORECASE,
)
C_SYMBOL_REFERENCE = re.compile(
    r"(?P<file>[\w./-]+\.[ch])\b`?(?:\s*#\s*`?(?P<marked>(?!L\d+\b)[A-Za-z_]\w*)"
    r"|\s+`?(?P<bare>_[A-Za-z_]\w*|[A-Za-z][A-Za-z0-9]*(?:_[A-Za-z0-9]+)+))\b"
)
INCOMPLETE_ORACLE_BUILD_FLAG = re.compile(
    r"(?<![\w`'\"])([A-Z][A-Z0-9_]+_)[`'\"]\s*=\s*(?i:unset|undefined|disabled)\b"
)
MANUAL_SECTION_REFERENCE = (
    r"\b(?P<document>[A-Z][A-Z0-9]*\d[A-Z0-9]*)\s+(?:Rev(?:ision)?\s+[\w.-]+\s+)?"
    r"(?:§\s*|[Ss]ection\s+)(?P<section>\d+(?:\.\d+)+)"
)
MANUAL_FIELD_ALIAS = re.compile(
    MANUAL_SECTION_REFERENCE + r"\s+Table\s+(?P<table>\d+)"
    r"\s*\(\s*(?P<base>[A-Z][A-Z0-9_]{2,})(?P<first>[A-Z])\s*/\s*(?P=base)(?P<second>[A-Z])\s*\)"
)
VECTOR_POSITION_REFERENCE = re.compile(
    MANUAL_SECTION_REFERENCE + r"\s*,\s*positions\s+(\d+)\s*[-–]\s*(\d+)\s+at\s+"
    r"(0x[0-9A-Fa-f]+)\s*[-–]\s*(0x[0-9A-Fa-f]+)"
)
VECTOR_TABLE_ENTRY = re.compile(
    r"(?m)^[ \t]*(\d+)[ \t]+(\d+)[ \t]+(?:Settable|Configurable)[ \t]+[A-Za-z_]\w*[ \t]+[^\r\n]*?"
    r"(0x[0-9A-Fa-f]+(?:[ \t]+[0-9A-Fa-f]{4})?)[ \t]*$"
)
ASSERT_CALL = re.compile(r"\bassert_param\s*\(")
ASSERT_PREDICATE = re.compile(r"\bassert_param\s*\(\s*\(*\s*(IS_[A-Za-z0-9_]+)\s*\(")
ASSERT_MACRO = re.compile(r"^\s*#\s*define\s+(assert_param|IS_[A-Za-z0-9_]+)\(")
NONNEGATIVE_C_INTEGER = r"(?:0[xX][0-9a-fA-F]{1,16}|0|[1-9][0-9]{0,19})[uUlL]*"
ASSERTION_BOUND_CLAIM = re.compile(
    rf"\b(?P<predicate>IS_[A-Za-z_0-9]+)\s+does not reject\s+"
    rf"(?P<operand>[A-Za-z_]\w*(?:(?:->|\.)[A-Za-z_]\w*)*)\s*<=\s*(?P<limit>{NONNEGATIVE_C_INTEGER})\b",
    re.I,
)
FULL_ASSERT_DEFINE = re.compile(r"^\s*#\s*define\s+USE_FULL_ASSERT\b")
CONDITIONAL_DIRECTIVE = re.compile(r"^\s*#\s*(ifdef|ifndef|if|else|elif|endif)\b(.*)$")
DESIGN = tasks.obj(
    purpose=T,
    parameters=tasks.array(PORT),
    prerequisites=T,
    ordered_behavior=tasks.array(T, 1),
    returned=T,
    failure_paths=T,
    concurrency=T,
    effects=T,
    applicability=T,
    verification_observations=tasks.array(T, 1),
    implementation_difference=T,
)
EARS_FORMAT = (
    "Supply the EARS form, a condition clause, and a response beginning with one action verb in its base form. "
    "For example, condition='the transfer is active', response='return HAL_BUSY'. Use the evidence for actual values. "
    "Omit the operation subject and modal verb from the response. Give each separate obligation its own test oracle. "
    "For an unconditional item leave condition empty. For a complex item supply the complete Where/While/When/If "
    "prefix in EARS order. The factory inserts the exact operation name, 'shall' and sentence punctuation. "
    "Choose directly allocated parent IDs only from the allowed list. Write the oracle and authoritative locator yourself."
)
SPECIFICATION_PLACEHOLDER = re.compile(r"<(?:string|integer|number|boolean|text|condition|response|statement|oracle|authority)>", re.I)
SPECIFICATION_STATEMENT_PLACEHOLDER = re.compile(r"(?<!\w)@(?:argop|operation|function|actor|condition|response)@(?!\w)", re.I)
SPECIFICATION_EMPTY_DRAFT_FIELD = re.compile(r"(?:[.\s…]+|placeholder|tbd|todo)", re.I)
SPECIFICATION_BARE_CONDITION = re.compile(
    r"(?:\A|,)\s*(?:where|while|when|if)\s+(?:placeholder|condition|trigger|state|feature|tbd|todo)\s*,",
    re.I,
)
SPECIFICATION_BARE_RESPONSE = re.compile(r"placeholder|response|statement|status|tbd|todo", re.I)
SPECIFICATION_RESPONSE_DELIMITER = re.compile(
    r"(?:(?<=\w)\s*\}\s*,\s*\{|\}\s*\}?\s*```\s*json\s*\{"
    r"|[}\]]{2,}\s*```\s*<(?:tool|function)_call>\s*\{)\s*\.?\s*$", re.I,
)
ASSIGNMENT_TARGET = r"[A-Za-z_]\w*(?:(?:->|\.)[A-Za-z_]\w*)*(?:\s+[A-Z][A-Z0-9_]*)?"
ASSIGNMENT_VALUE = r"(?:0[xX][0-9A-Fa-f]+|[0-9]+|[A-Z][A-Z0-9_]*)"
RESPONSE_ASSIGNMENT = re.compile(rf"(?i:^set)\s+({ASSIGNMENT_TARGET})\s+(?i:to)\s+({ASSIGNMENT_VALUE})\b")
UNCHANGED_RESPONSE = re.compile(r"(?:^|\band\s+)leave\s+([^.;]+?)\s+unchanged$", re.I)
PRESERVED_REGISTER = re.compile(r"(?:[A-Za-z_]\w*->)*[A-Za-z]\w*_[A-Za-z_0-9]+")
ORACLE_REGISTER_CHANGE = re.compile(
    rf"(?:^|,\s*|(?i:\b(?:and|that)\s+))(?i:the\s+)?({PRESERVED_REGISTER.pattern})"
    r"(?:\s+([A-Z][A-Z0-9_]*))?\s+(?i:changed from its pre[- ]call value)\b",
)
# Remove a trailing clause separator at the generated comma while preserving constants and abbreviations.
SPECIFICATION_CONDITION_TERMINATOR = re.compile(
    r"(?:(?P<end>[)\]}]|(?<![\w.])[A-Za-z_]\w+)\.|(?<=[\w)\]}]);)(?P<separator>, (?:then )?)$"
)
SPECIFICATION_MODAL_VERBS = {
    "accepts": "accept",
    "leaves": "leave",
    "returns": "return",
    "suppresses": "suppress",
}


def spec_item_schema(direct):
    parents = tasks.array({"type": "string", "enum": sorted(direct)}) if direct else {**tasks.array(T), "maxItems": 0}
    return tasks.obj(
        form={"type": "string", "enum": ["unconditional", "when", "while", "where", "if", "complex"]},
        condition={"type": "string"},
        response=T,
        oracle=T,
        requirements=parents,
        authority=T,
    )


def spec_item(operation, fields, operation_code=None):
    form, condition = fields["form"], fields["condition"].strip().rstrip(",").strip()
    if (form == "unconditional") != (not condition):
        raise ValueError("SWE3_USPEC_CONDITION:conditional forms need a condition; use an empty one for unconditional")
    if form == "complex":
        if condition.lower().endswith(", then"):
            prefix = condition + " "
        elif re.findall(r"(?:^|,\s*)(where|while|when|if)\b", condition.lower())[-1:] == ["if"]:
            prefix = condition + ", then "
        else:
            prefix = condition + ", "
    elif form == "unconditional":
        prefix = ""
    else:
        condition = re.sub(rf"^{form}\s+", "", condition, count=1, flags=re.I)
        if form == "if":
            condition = re.sub(r",\s*then$", "", condition, flags=re.I)
        prefix = f"{form.capitalize()} {condition}, " + ("then " if form == "if" else "")
    actor = "the" if prefix else "The"
    response = fields["response"].strip().rstrip(".").rstrip()
    # Remove only the identical structural wrapper. A different actor or second obligation still fails validation.
    response = re.sub(rf"^(?i:the\s+){re.escape(operation)}(?i:\s+function\s+shall)\s+", "", response, count=1)
    # Normalize only the start of the response after the generated modal.
    response = re.sub(r"^do\s+not\s+(?=[a-z])", "not ", response, count=1, flags=re.I)
    if first := re.match(r"[a-z]+(?=\s)", response):
        response = SPECIFICATION_MODAL_VERBS.get(first[0], first[0]) + response[first.end():]
    if not response:
        raise ValueError("SWE3_USPEC_RESPONSE:give one observable action, value or state")
    prefix = SPECIFICATION_CONDITION_TERMINATOR.sub(r"\g<end>\g<separator>", prefix)
    statement = f"{prefix}{actor} {operation} function shall {response}."
    parsed = ears.match(statement)
    aim = {
        "unconditional": "UBIQUITOUS",
        "when": "EVENT",
        "while": "STATE",
        "where": "OPTIONAL",
        "if": "UNWANTED",
        "complex": "COMPLEX",
    }
    if not parsed or parsed[0] != aim[form]:
        if form == "complex":
            raise ValueError("SWE3_USPEC_FORM:complex:use a Where feature and/or a While state, followed by "
                             "one final When or If clause. Separate the EARS clauses with commas. Use a "
                             "conjunction inside the final clause for additional conditions on that same action.")
        raise ValueError(f"SWE3_USPEC_FORM:{form}:supply a condition matching this EARS form")
    parents = list(dict.fromkeys(fields["requirements"]))
    return {"statement": statement, "oracle": fields["oracle"], "requirements": parents,
            "authority": bind_authority_digests(fields["authority"], operation_code)}


def bind_operation_template(item, operation, code):
    """Bind an archived invocation token to the same owning C operation it cites."""
    if not code or code["locator"].partition(":")[0] != operation:
        return item
    prefix, actor, response = item["statement"].partition(f"the {operation} function shall ")
    token = re.match(r"(?:If|When)\s+(?P<token>@(?:argop|operation|function)@)(?=\s)", prefix, re.I)
    if not actor or not token:
        return item
    if not cites_owning_operation(item["authority"], operation, code):
        return item
    condition = re.sub(re.escape(token["token"]), operation, prefix, flags=re.I)
    return {**item, "statement": condition + actor + response}


def single_ears_forms(condition):
    """Keep a single clause intact when correcting its EARS form field."""
    typed = list(re.finditer(r"(?:^|,\s*)(where|while|when|if)\b", condition.strip(), re.I))
    if not typed:
        return ("when", "while", "where", "if")
    if len(typed) == 1 and typed[0].start() == 0:
        return (typed[0][1].lower(),)
    return ()


BASE_RULES = [
    "Document the actual source revision, error path, callback ownership and variant. Separate an expected contract "
    "from any verified conflict. No timing, memory, or safety requirement originates in the test bench or tools.",
    "This is an ASPICE_ONLY engineering order. Apply the ASIL B highly recommended practices and justify alternatives "
    "against the allocated scope. No safety certification or production release.",
]


def author_rules(bundle):
    guidance = swe3_module.rules(bundle or {}).get("assumption_guidance", "Preserve inherited assumptions.")
    return [
        "DS and reference manual govern physical behavior and supported instances. Exact delivered C governs software "
        "semantics when consistent. " + guidance,
        *BASE_RULES,
    ]


def rules():
    return load_yaml(SCOPES.parent / "SWE.3-units.yaml")


@lru_cache(maxsize=8)
def sealed_assertion_inputs(source, delivery):
    macros, enabled_definitions = defaultdict(list), []
    for path, digest in delivery:
        raw = input_file(source, path).read_bytes()
        if not any(marker in raw for marker in (b"assert_param", b"USE_FULL_ASSERT", b"IS_")):
            continue
        if sha256_bytes(raw) != digest:
            raise ValueError(f"SWE3_ASSERTION_SOURCE_CHANGED:{path}")
        text = raw.decode("utf-8")
        lines, clean = text.splitlines(), strip_comments(text).splitlines()
        stack = []
        for i, line in enumerate(clean, 1):
            directive = CONDITIONAL_DIRECTIVE.match(line)
            if directive:
                token, arg = directive[1], directive[2].strip()
                if token in {"if", "ifdef", "ifndef"}:
                    stack.append((token, arg, "then"))
                elif stack:
                    if token == "endif":
                        stack.pop()
                    else:
                        stack[-1] = (*stack[-1][:2], token)
            if FULL_ASSERT_DEFINE.match(line):
                enabled_definitions.append(f"{path}:L{i}")
            match = ASSERT_MACRO.match(line)
            if not match:
                continue
            end = i
            while end < len(lines) and lines[end - 1].rstrip().endswith("\\"):
                end += 1
            macros[match[1]].append({
                "path": path, "sha256": digest, "locator": f"{match[1]}:L{i}-L{end}",
                "text": "\n".join(lines[i - 1 : end]), "conditional": list(stack),
            })
    return macros, enabled_definitions


def assertion_evidence(bundle, code):
    clean = strip_comments(code)
    if "source" not in bundle or not ASSERT_CALL.search(clean):
        return {}, []
    files = tuple(sorted(
        (row["path"], row["sha256"]) for row in bundle["delivery"]["files"] if row["path"].endswith((".c", ".h"))
    ))
    definitions, flags_in_source = sealed_assertion_inputs(bundle["source"], files)
    assertion_macros = definitions.get("assert_param", [])
    if not assertion_macros:
        return {}, []
    known = {"assert_param", *ASSERT_PREDICATE.findall(clean)}
    excerpts = sorted((row for name in known for row in definitions.get(name, [])),
                      key=lambda row: (row["path"], row["locator"]))
    build = bundle["manifest"]["delivery"]["build"]
    flag = any(name.split("=", 1)[0] == "USE_FULL_ASSERT" for name in build["defines"])
    no_op = len(assertion_macros) == 2 and len({row["path"] for row in assertion_macros}) == 1 and any(
        ("ifdef", "USE_FULL_ASSERT", "else") in row["conditional"]
        and re.fullmatch(r"\s*#\s*define\s+assert_param\([^)]*\)\s+\(\(void\)0U?\)\s*", row["text"])
        for row in assertion_macros
    )
    effect = "NO_OP" if no_op and not flag and not flags_in_source else "CHECK_SELECTED_DEFINITION"
    return {
        "build": build, "full_assert_flag": flag, "sealed_full_assert_definitions": flags_in_source,
        "assert_param_effect": effect,
        "definition_conditions": {f"{row['path']}#{row['locator']}": row["conditional"] for row in excerpts},
        "instruction": "Keep the approved register-interface scope separate from the C validator's accepted instances. "
        "When assert_param compiles to a no-op, its argument is not evaluated and it cannot call assert_failed. "
        "Describe assertion-enabled behavior only for an explicitly selected applicable variant.",
    }, excerpts


@lru_cache(maxsize=8)
def sealed_lock_return(source, delivery, defines):
    """Find one lock definition selected by the sealed non-RTOS configuration."""
    selectors, definitions = [], []
    ambiguous = False
    for path, digest in delivery:
        raw = input_file(source, path).read_bytes()
        if b"USE_RTOS" not in raw and b"__HAL_LOCK" not in raw:
            continue
        if sha256_bytes(raw) != digest:
            raise ValueError(f"SWE3_LOCK_SOURCE_CHANGED:{path}")
        clean = strip_comments(raw.decode("utf-8"))
        for selected in re.finditer(r"(?m)^[ \t]*#\s*define[ \t]+USE_RTOS[ \t]+([^\n]+)", clean):
            number = clean.count("\n", 0, selected.start()) + 1
            selectors.append((selected[1].strip(), path, number, digest, selected[0].strip()))
        macros = list(re.finditer(r"(?m)^[ \t]*#\s*define[ \t]+__HAL_LOCK\((\w+)\)([^\n]*\\\n(?:[^\n]*\\\n)*[^\n]*)", clean))
        ambiguous |= len(macros) != len(re.findall(r"(?m)^[ \t]*#\s*define[ \t]+__HAL_LOCK\b", clean))
        ambiguous |= bool(re.search(r"(?m)^[ \t]*#\s*undef[ \t]+(?:__HAL_LOCK|USE_RTOS)\b", clean))
        for macro in macros:
            prefix = clean[:macro.start()]
            first = prefix.count("\n") + 1
            last = first + macro[0].count("\n")
            branch = re.search(r"(?m)^\s*#\s*if[ \t]+\(\s*USE_RTOS\s*==\s*1\s*\)\s*\n"
                               r"\s*#\s*error[^\n]+\n\s*#\s*else\s*\n\s*\Z", prefix)
            text = " ".join(macro[2].replace("\\\n", " ").split())
            parameter = re.escape(macro[1])
            body = re.fullmatch(rf"do\s*{{\s*if\s*\(\s*\({parameter}\)\s*->\s*(\w+)\s*==\s*(\w+)\s*\)\s*"
                                rf"{{\s*return\s+({STATUS_LITERAL});\s*}}\s*else\s*{{\s*\({parameter}\)\s*->\s*\1\s*=\s*\2;\s*}}"
                                r"\s*}\s*while\s*\(\s*0\s*\)", text)
            definitions.append((path, digest, first, last, branch, body, macro[0].strip()))
    if (ambiguous or len(definitions) != 1 or len(selectors) != 1
            or any(flag.partition("=")[0] in {"USE_RTOS", "__HAL_LOCK"} for flag in defines)):
        return None
    selected, config, config_line, config_digest, setting = selectors[0]
    path, digest, first, last, branch, body, text = definitions[0]
    if selected not in {"0", "0U"} or not branch or not body:
        return None
    return {"path": path, "locator": f"__HAL_LOCK:L{first}-L{last}", "sha256": digest, "text": text,
            "selector": {"path": config, "locator": f"USE_RTOS:L{config_line}-L{config_line}",
                         "sha256": config_digest, "text": setting},
            "member": body[1], "guard_value": body[2], "status": body[3]}


def lock_return_evidence(bundle, code):
    """Bind the macro's caller return to an actual call in the approved C source."""
    if "source" not in bundle or "__HAL_LOCK" not in code:
        return None
    depth = 0
    for line in strip_comments(code).splitlines():
        directive = CONDITIONAL_DIRECTIVE.match(line)
        if directive and directive[1] in {"if", "ifdef", "ifndef", "endif"}:
            depth += -1 if directive[1] == "endif" else 1
        call = re.fullmatch(r"\s*__HAL_LOCK\(\s*([A-Za-z_]\w*)\s*\)\s*;\s*", line)
        if call and depth == 0:
            break
    else:
        return None
    files = tuple(sorted((row["path"], row["sha256"]) for row in bundle["delivery"]["files"]
                         if row["path"].endswith((".c", ".h"))))
    build = bundle["manifest"]["delivery"]["build"]
    definition = sealed_lock_return(bundle["source"], files, tuple(build["defines"]))
    if definition:
        return {**definition, "operand": call[1], "invocation": call[0].strip()}
    return None


def operation_sources(bundle, operation, *, include_readbacks=True):
    material = bound_operation_sources(bundle, operation)
    code = material["code"]
    facts, excerpts = assertion_evidence(bundle, code["text"])
    enum_evidence = enum_return_evidence(bundle, operation)
    if enum_evidence:
        excerpts = [*excerpts, *enum_evidence["sources"]]
    readbacks = state_readback_operations(bundle, operation) if include_readbacks else {}
    if readbacks:
        excerpts = [*excerpts, *(bound["code"] for bound in readbacks.values())]
    if excerpts:
        original = code.get("support", [])
        seen = {(row["path"], row["locator"]) for row in original}
        support = [*original, *(row for row in excerpts if (row["path"], row["locator"]) not in seen)]
        material["code"] = {**code, "support": support}
    if facts:
        material["assertions"] = facts
    return material


def upstream_assertion_discrepancies(bundle, operation, material):
    """Record an unqualified upstream assertion obligation absent from the approved build."""
    assertions = material.get("assertions", {})
    if assertions.get("assert_param_effect") != "NO_OP":
        return []
    code = material["code"]
    body = strip_comments(code["text"])
    if not ASSERT_CALL.search(body) or re.search(r"\bassert_failed\s*\(", body):
        return []
    alternatives = bundle["handoff"]["design"].get("deviations", ())
    definitions = assertions["definition_conditions"]
    no_op_branch = ("ifdef", "USE_FULL_ASSERT", "else")
    selected = [
        row for row in code.get("support", ())
        if row["locator"].startswith("assert_param:")
        and no_op_branch in map(tuple, definitions.get(f"{row['path']}#{row['locator']}", ()))
        and re.fullmatch(r"\s*#\s*define\s+assert_param\([^)]*\)\s+\(\(void\)0U?\)\s*", row["text"])
    ]
    if len(selected) != 1:
        return []
    macro, = selected
    result = []
    for requirement in material["direct"]:
        if not unqualified_input_assertion(requirement["statement"], requirement.get("precondition")):
            continue
        approved_disposition = any(
            row["requirement"] == requirement["id"] and macro["path"] in row.get("source", "")
            and macro["locator"] in row.get("source", "")
            and re.search(r"\b(?:no[- ]op|assertions? (?:are )?disabled)\b", row.get("observed", ""), re.I)
            and bool(row.get("disposition", "").strip())
            for row in alternatives
        )
        if approved_disposition:
            continue
        result.append({
            "requirement": requirement["id"], "statement": requirement["statement"], "operation": operation,
            "implementation": {name: code[name] for name in ("path", "locator", "sha256")},
            "selected_definition": {name: macro[name] for name in ("path", "locator", "sha256", "text")},
            "approved_build": assertions["build"],
            "discrepancy": "The accepted upstream requirement prescribes an assertion on invalid input. The approved "
                           "build selects the no-op macro. Observing the delivered continuation does not verify the assertion.",
        })
    return result


INSTANCE_CAPABILITY_EVIDENCE = "sealed-hardware-instance-predicates"


@lru_cache(maxsize=8)
def sealed_instance_predicates(source, delivery, prefix):
    """Recognize explicit membership lists without choosing an unproven preprocessor branch."""
    definitions = defaultdict(list)
    unknown = set()
    directives = re.compile(r"(?m)^[ \t]*#[ \t]*(define|undef)[ \t]+(IS_[A-Z0-9_]+_INSTANCE)\b"
                            r"((?:[^\n]*\\\n)*[^\n]*)")
    instance = re.compile(rf"{re.escape(prefix)}\d+(?:_S|_NS)?")
    for path, digest in delivery:
        raw = input_file(source, path).read_bytes()
        if sha256_bytes(raw) != digest:
            raise ValueError(f"SWE3_INSTANCE_AUTHORITY_CHANGED:{path}")
        clean = strip_comments(raw.decode("utf-8"))
        for directive in directives.finditer(clean):
            kind, predicate, body = directive.groups()
            function = re.fullmatch(r"\(([A-Za-z_]\w*)\)[ \t]+(.+)", body.replace("\\\n", " "))
            if kind != "define" or not function:
                unknown.add(predicate)
                continue
            terms = re.sub(r"[()\s]", "", function[2]).split("||")
            comparisons = [term.partition("==") for term in terms]
            if not all(lhs == function[1] and equality and instance.fullmatch(rhs) for lhs, equality, rhs in comparisons):
                unknown.add(predicate)
                continue
            first = clean.count("\n", 0, directive.start()) + 1
            last = first + directive[0].count("\n")
            definitions[predicate].append({
                "path": path, "locator": f"{predicate}:L{first}-L{last}", "sha256": digest,
                "text": directive[0],
                "instances": sorted({rhs.removesuffix("_S").removesuffix("_NS") for _, _, rhs in comparisons}),
            })
    return {predicate: entries for predicate, entries in definitions.items() if predicate not in unknown}


def instance_capability_evidence(bundle, op, code, *, referenced=None):
    """Bind a positive C instance guard that excludes every approved named instance."""
    rule = swe3_module.rules(bundle).get("oracle_instances")
    if not rule or not code or "source" not in bundle or not op.startswith(tuple(rule["operation_prefixes"])):
        return []
    digest = bundle.get("files", {}).get(rule["manual"])
    scope = {rule["prefix"] + str(number) for number in rule["valid_numbers"]}
    if not digest or not scope:
        return []
    text = strip_comments(code["text"])
    guards = list(re.finditer(
        r"\bif\s*\(\s*(IS_[A-Z0-9_]+_INSTANCE)\s*\(\s*[A-Za-z_]\w*(?:\s*->\s*Instance)?\s*\)"
        r"\s*(?:!=\s*(?:RESET|0U?))?\s*\)\s*\{", text,
    ))
    if not guards:
        return []
    headers = tuple(sorted((row["path"], row["sha256"]) for row in bundle["delivery"]["files"]
                           if row["path"].endswith((".c", ".h"))))
    definitions = sealed_instance_predicates(bundle["source"], headers, rule["prefix"])
    evidence = []
    for guard in guards:
        predicate = guard[1]
        variants = definitions.get(predicate, ())
        if not variants or any(scope.intersection(row["instances"]) for row in variants):
            continue
        end = _balanced(text, guard.end() - 1, "{", "}")
        if end == -1:
            continue
        guarded_body = text[guard.end():end - 1]
        calls = set(re.findall(r"\b([A-Za-z_]\w*)\s*\(", guarded_body)) - {"if", "for", "while", "switch", "sizeof"}
        members = set(re.findall(r"->\s*([A-Z][A-Z0-9_]*)\b", guarded_body))
        if referenced is not None and not referenced.intersection({predicate, *calls, *members}):
            continue
        evidence.append({
            "predicate": predicate, "guard": guard[0].removesuffix("{").rstrip(),
            "guarded_body": guarded_body.strip(),
            "operation": {key: code[key] for key in ("path", "locator", "sha256")},
            "approved_scope": {"instances": sorted(scope), "manual": rule["manual"], "sha256": digest},
            "definitions": variants, "approved_instances_matching": [],
            "application": "Every delivered definition excludes all named instances in the approved scope. "
                           "Use the supplied C condition to determine which path applies on an approved instance.",
        })
    return evidence


def op_material(bundle, unit, op, *, include_readbacks=True):
    mat = operation_sources(bundle, op) if include_readbacks else operation_sources(bundle, op, include_readbacks=False)
    row = mat["code"]
    sources = [
        tasks.source(
            "unit-and-operation",
            {
                "unit": unit["id"],
                "responsibility": unit["responsibility"],
                "scenario": mat["scenario"],
                "signature": mat["signature"],
                "scope": bundle["manifest"]["target"],
            },
        ),
        tasks.source(
            "accepted-requirements", {"directly_allocated": mat["direct"], "scenario_context_only": mat["scenario_requirements"]}
        ),
        tasks.source(
            "architecture-decisions",
            {"assumptions_and_differences": mat["applicability"], "interfaces": bundle["handoff"]["design"]["interfaces"]},
        ),
        tasks.source(row["path"] + "#" + row["locator"], row["text"]),
    ]
    for e in mat["hardware"] + row.get("support", []):
        sources.append(tasks.source(e["path"] + "#" + e["locator"], e["text"]))
    if mat.get("assertions"):
        sources.append(tasks.source("approved-assertion-configuration", mat["assertions"]))
    if excluded := instance_capability_evidence(bundle, op, row):
        sources.append(tasks.source(INSTANCE_CAPABILITY_EVIDENCE, excluded))
    return sources


@lru_cache(maxsize=8)
def sealed_vendor_identifiers(source, delivery, family):
    family = re.escape(family)
    names = re.compile(
        rf"\b(?:(?:_*[A-Z][A-Z0-9_]*_{family}|(?:HAL|LL|HAS){family}|{family}{family}|HAS)_[A-Za-z0-9_]+"
        r"|__[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+)\b"
    )
    declarations = re.compile(names.pattern, re.IGNORECASE)
    found = set()
    for path, digest in delivery:
        raw = input_file(source, path).read_bytes()
        if sha256_bytes(raw) != digest:
            raise ValueError(f"SWE3_VENDOR_SOURCE_CHANGED:{path}")
        found.update(declarations.findall(strip_comments(raw.decode("utf-8"))))
    return names, frozenset(found)


def vendor_identifier_issues(bundle, op, contract, *, exact_contract_references=False):
    family = re.match(r"(?:HAL|LL)_([A-Z0-9]+)_", op)
    if not family or "source" not in bundle:
        return []
    delivery = tuple(sorted(
        (row["path"], row["sha256"]) for row in bundle["delivery"]["files"] if row["path"].endswith((".c", ".h"))
    ))
    names, vendor = sealed_vendor_identifiers(bundle["source"], delivery, family[1])
    architecture = set(names.findall(json.dumps(bundle.get("handoff", {}).get("design", {}))))
    content = json.dumps(contract, ensure_ascii=False)
    cited = set(names.findall(content))
    if exact_contract_references:
        cited.update(re.findall(r"\b(__[A-Za-z][A-Za-z0-9]*(?:_[A-Za-z0-9]+)+)\s*\(", content))
    declared_operations = {op, *bundle.get("functions", {})}
    operation_spellings = defaultdict(set)
    for symbol in declared_operations:
        if symbol.startswith(("HAL_", "LL_")):
            operation_spellings[symbol.replace("_", "").casefold()].add(symbol)
    for name in C_IDENTIFIER.findall(content):
        if len(operation_spellings.get(name.replace("_", "").casefold(), ())) == 1:
            cited.add(name)
    unknown = cited - vendor - architecture - declared_operations
    corrections = defaultdict(set)
    if unknown:
        spellings = {name.casefold() for name in unknown}
        for symbol in vendor:
            if symbol.casefold() in spellings:
                corrections[symbol.casefold()].add(symbol)
    issues = []
    for name in sorted(unknown):
        candidates = corrections.get(name.casefold()) or operation_spellings.get(name.replace("_", "").casefold(), ())
        message = (f"use the exact delivered identifier {next(iter(candidates))}" if len(candidates) == 1
                   else "use the exact sealed C or architecture identifier")
        issues.append(f"SWE3_VENDOR_IDENTIFIER:{name}:{message}")
    return issues


def source_identifier_case_issues(text, expected, known, error):
    """Keep authored references bound to the exact case of unambiguous C declarations."""
    declared = defaultdict(set)
    for symbol in known:
        declared[symbol.casefold()].add(symbol)
    spellings = set(C_IDENTIFIER.findall(text))
    return [
        f"{error}:{actual}:use the exact delivered identifier {symbol}"
        for symbol in sorted(expected)
        if declared[symbol.casefold()] == {symbol}
        for actual in sorted(spellings)
        if actual != symbol and actual.casefold() == symbol.casefold()
    ]


def invocation_case_issues(bundle, operation, operation_code, text, error):
    code = strip_comments(operation_code.get("text", ""))
    calls = set(re.findall(r"\b([A-Za-z_]\w*_[A-Za-z0-9_]+)\s*\(", code)) - {operation}
    known = {*C_IDENTIFIER.findall(code), *bundle.get("functions", {})}
    for excerpt in operation_code.get("support", []):
        known.update(C_IDENTIFIER.findall(strip_comments(excerpt["text"])))
    return source_identifier_case_issues(text, calls, known, error)


def source_constant_case_issues(operation_code, text):
    """Bind mixed-case mentions of uppercase C identifiers used by the delivered operation."""
    known = set(C_IDENTIFIER.findall(strip_comments(operation_code.get("text", ""))))
    for excerpt in operation_code.get("support", []):
        known.update(C_IDENTIFIER.findall(strip_comments(excerpt["text"])))
    cited = {name.casefold() for name in C_IDENTIFIER.findall(text)}
    constants = {name for name in known if "_" in name and name.isupper() and name.casefold() in cited}
    return source_identifier_case_issues(text, constants, known, "SWE3_VENDOR_IDENTIFIER")


def indexed_call_issues(operation_code, text):
    """Check a quoted call's index only where the delivered call uses explicit constants."""
    references = INDEXED_CALL.findall(text)
    if not references:
        return []
    indices = defaultdict(set)
    for callee, handle, member, index in INDEXED_CALL.findall(strip_comments(operation_code.get("text", ""))):
        indices[callee.casefold(), handle, member].add(index)
    issues = []
    for callee, handle, member, index in references:
        domain = indices.get((callee.casefold(), handle, member))
        if (domain and index not in domain and re.fullmatch(STATUS_LITERAL + "x?", index)
                and all(re.fullmatch(STATUS_LITERAL, value) for value in domain)):
            issues.append(f"SWE3_USPEC_CALL_INDEX:{index}:use the exact delivered index for the applicable branch "
                          f"from {', '.join(sorted(domain))}.")
    return list(dict.fromkeys(issues))


def parameter_type_case_issues(signature, parameters):
    types = {
        row["name"]: {symbol for symbol in C_IDENTIFIER.findall(row["type"]) if "_" in symbol}
        for row in signature["params"]
    }
    known = set().union(*types.values())
    return [
        issue
        for parameter in parameters
        for issue in source_identifier_case_issues(
            parameter.get("domain", ""), types[parameter["name"]], known, "SWE3_PARAMETER_TYPE_CASE"
        )
    ]


def claimed_return_statuses(claims, oracle, literal=STATUS_LITERAL):
    status = rf"[`\"]?({literal})\b"
    pattern = rf"(?i:\breturn(?:s|ing|\s+statement\s+yields)?(?:\s+(?:the\s+)?status)?\s+){status}"
    negated_return = (
        r"(?:\b(?:not|never|cannot|neither|without)\s+(?:[A-Za-z]+\s+){0,3}"
        r"|\bnor\s+"
        r"|\bno\s+(?:statement|branch|path|instruction)"
        r"(?:\s+in\s+(?:this|the)\s+(?:function|operation|body|routine))?\s+"
        r"|\bno\s+(?:statement|branch|path|instruction)\b(?:\s+[A-Za-z_]+){0,6}"
        r"\s+(?:sets?|stores?|assigns?|writes?)\s+or\s+)$"
    )
    found = set()
    for text in (*claims, oracle):
        for result in re.finditer(pattern, text):
            context = text[max(0, result.start() - 70):result.start()]
            if not re.search(negated_return, context, re.I):
                found.add(result[1])
    capture = (r"(?i:\breturn(?:ed)?\s+[A-Za-z_]\w*\s+and\s+(?:assert|check|verify|expect)\s+"
               r"(?:that\s+)?it\s+(?:equals|is)\s+)")
    found.update(re.findall(capture + status, oracle))
    found.update(re.findall(rf"[`\"]?\b({literal})\b[`\"]?\s+(?i:is returned)\b", oracle))
    return found


def contract_return_claim_issues(operation_code, *claims, oracle="", error="SWE3_CONTRACT_UNSUPPORTED_RETURN", extra_returns=()):
    """Reject an additional guaranteed status when the sealed operation has one literal return."""
    returns = {result.strip() for result in re.findall(r"\breturn\s*([^;]*);", strip_comments(operation_code))}
    if len(returns) != 1:
        return []
    actual, = returns
    if not re.fullmatch(STATUS_LITERAL, actual):
        return []
    family = re.escape(actual.partition("_")[0])
    verified = {actual, *extra_returns}
    unsupported = claimed_return_statuses(claims, oracle, family + r"_[A-Z0-9_]+") - verified
    outcome = ("has only the literal " + actual + " return" if not extra_returns
               else "has only the verified return statuses " + ", ".join(sorted(verified)))
    return [
        f"{error}:{status}:the sealed operation {outcome}. "
        "Document the caller precondition and the actual delivery behavior without promising an additional return."
        for status in sorted(unsupported)
    ]


def finite_return_statuses(code):
    """Use direct literals and initialized locals whose only references assign or return literals."""
    returns = list(re.finditer(r"\breturn\s*([^;]*?)[ \t\r\n]*;", code))
    values = {row[1] for row in returns if re.fullmatch(STATUS_LITERAL, row[1])}
    locals_to_check = {row[1] for row in returns} - values
    for name in locals_to_check:
        if not re.fullmatch(r"[a-z_]\w*", name):
            return set()
        token = r"\b" + re.escape(name) + r"\b"
        assignments = list(re.finditer(rf"({token})\s*=\s*({STATUS_LITERAL})\s*;", code))
        initialized = re.search(rf"\b[A-Za-z_]\w*\s+{token}\s*=\s*{STATUS_LITERAL}\s*;", code)
        bound = {row.start(1) for row in returns if row[1] == name} | {row.start(1) for row in assignments}
        if not initialized or bound != {match.start() for match in re.finditer(token, code)}:
            return set()
        values.update(row[2] for row in assignments)
    return values


def direct_member_return(code):
    return re.fullmatch(r"\s*return\s+([A-Za-z_]\w*)\s*->\s*([A-Za-z_]\w*)\s*;\s*}\s*", code.partition("{")[2])


def state_readback_operations(bundle, operation):
    """Bind named readback APIs to their delivered member and the owning operation's assignments."""
    requirements = bundle.get("requirements", {})
    catalog, functions = bundle.get("catalog", {}), bundle.get("functions", {})
    signature = functions.get(operation)
    if not signature or operation not in catalog:
        return {}
    allocated = defaultdict(set)
    for requirement, row in requirements.items():
        if operation in row.get("operations", ()):
            for name in re.findall(r"\b(?:reported|read|observed)\s+(?:by|through|via|from)\s+([A-Za-z_]\w*)",
                                   row.get("statement", "")):
                allocated[name].add(requirement)
    if not allocated:
        return {}
    code = strip_comments(catalog[operation]["text"])
    owned = [(param["name"], match[1]) for param in signature.get("params", ())
             if param["type"].count("*") == 1 and (match := POINTER_TYPE.search(param["type"]))]
    readbacks = {}
    for name, references in allocated.items():
        if name == operation or name not in catalog or name not in functions:
            continue
        excerpt = catalog[name]
        returned = direct_member_return(strip_comments(excerpt["text"]))
        if not returned:
            continue
        receiver, member = returned.groups()
        parameters = functions[name].get("params", ())
        port = next((param["type"] for param in parameters if param["name"] == receiver), "")
        if port.count("*") != 1 or not (value_type := POINTER_TYPE.search(port)):
            continue
        same_type = [parameter for parameter, owner_type in owned if owner_type == value_type[1]]
        if len(same_type) != 1:
            continue
        parameter, = same_type
        writes = re.findall(rf"\b{parameter}\s*->\s*{member}\s*=\s*({STATUS_LITERAL})\s*;", code)
        if writes:
            readbacks[name] = {"code": excerpt, "member": member, "owner": parameter,
                               "values": frozenset(writes), "requirements": references}
    return readbacks


def distinguish_observed_returns(item, readbacks):
    """Leave the owning operation's return claims visible while scoping a proven observer's result."""
    result = dict(item)
    for name, bound in readbacks.items():
        if not bound["requirements"].intersection(item.get("requirements", ())):
            continue
        values = "|".join(sorted(bound["values"]))
        member = bound["member"]
        owning_handle = bound["owner"]
        actor = rf"\b{re.escape(name)}\b(?:\s*\(\s*{owning_handle}\s*\))?(?:\s*,\s*which)?"
        behavior = rf"(?:\s+(?:unconditionally\s+)?reads\s+{owning_handle}\s*->\s*{member}\s+and)?"
        pattern = rf"({actor}{behavior}\s+)returns(\s+[`\"]?(?:{values})\b)"
        for field in ("statement", "oracle"):
            result[field] = re.sub(pattern, r"\1reports\2", result[field])
    return result


def readback_author_spellings(operation, item, readbacks):
    """Prepare only separator corrections for the allocated service and its proven state query."""
    names = {name for name, binding in readbacks.items() if binding["requirements"].intersection(item["requirements"])}
    if not names:
        return {}, {}
    changed = {}
    spellings = {}
    for field in ("authority", "response", "oracle"):
        text = item[field]
        for name in sorted({operation, *names}):
            separated = r"\b" + r"(?:_|[ \t]+)".join(re.escape(part) for part in name.split("_")) + r"\b"

            def bind(match):
                if match[0] != name:
                    spellings[match[0]] = name
                return name

            text = re.sub(separated, bind, text)
        if text != item[field]:
            changed[field] = text
    return changed, spellings


def uspec_return_claim_issues(operation_code, item, *, bundle=None, operation=None):
    extra_returns = set()
    if bundle is not None and operation:
        item = distinguish_observed_returns(item, state_readback_operations(bundle, operation))
        if binding := lock_return_evidence(bundle, operation_code):
            contradictions = contract_lock_return_issues({"returned": item["statement"], "failure_paths": item["oracle"]}, binding)
            if contradictions:
                return [problem.replace("SWE3_CONTRACT_LOCK_RETURN:", "SWE3_USPEC_LOCK_RETURN:", 1) for problem in contradictions]
            extra_returns.add(binding["status"])
    checks = contract_return_claim_issues(operation_code, item["statement"], oracle=item["oracle"],
                                         error="SWE3_USPEC_UNSUPPORTED_RETURN", extra_returns=extra_returns)
    if checks:
        return checks
    claims = claimed_return_statuses((item["statement"],), item["oracle"])
    actual = finite_return_statuses(strip_comments(operation_code)) if claims else set()
    if not actual or len(actual | extra_returns) < 2:
        return []
    actual.update(extra_returns)
    return [f"SWE3_USPEC_UNSUPPORTED_RETURN:{claim}:use the delivered status for the applicable branch. "
            f"The sealed operation returns only {', '.join(sorted(actual))}." for claim in sorted(claims - actual)]


def direct_error_return_coverage_issues(op, direct_requirements, items, operation_code):
    """Keep a named API's expressly allocated error result when delivered code resolves its status."""
    error_clause = r"(?<!\bnot )(?<!\bnever )(?<!\bcannot )\b(?:yields?|returns?)\s+an?\s+error\s+status\b"
    named_call = rf"^When\s+{re.escape(op)}\s+is\s+called\b"
    required = [row for row in direct_requirements if re.match(named_call, row.get("statement", ""), re.I)
                and re.search(r"[;,]\s+[^.;:\n]{1,140}" + error_clause, row["statement"], re.I)]
    if not required or not operation_code:
        return []
    statuses = finite_return_statuses(strip_comments(operation_code["text"]))
    errors = {status for status in statuses if status.endswith("_ERROR")}
    if len(statuses) < 2 or len(errors) != 1:
        return []
    expected, = errors
    oracle_result = re.compile(r"\b(?:assert|verify|expect|check|confirm)\s+(?:that\s+)?(?:the\s+)?"
                               r"return(?:\s+(?:value|status))?\s+(?:equals|is|==)\s+"
                               + re.escape(expected) + r"\b", re.I)
    covered = set()
    for item in items:
        response = item.get("statement", item.get("response", ""))
        if (expected in claimed_return_statuses((response,), "")
                or (re.search(error_clause, response, re.I) and oracle_result.search(item.get("oracle", "")))):
            covered.update(item["requirements"])
    return [f"SWE3_USPEC_REQUIRED_ERROR_BRANCH:{row['id']}:{op}:cover the allocated error path and its "
            f"delivered {expected} result in an independently testable specification. "
            "Keep the normal path and the approved callers' preconditions."
            for row in required if row["id"] not in covered]


def sibling_operation_names(bundle, unit, current):
    """Resolve a duplicated namespace only to a unique delivered operation in the same unit."""
    candidates = defaultdict(set)
    for member in unit.get("operations", ()):
        name = member["operation"]
        parts = name.split("_", 2)
        if (len(parts) != 3 or name == current or name not in bundle["functions"]
                or bundle["catalog"].get(name, {}).get("locator", "").partition(":")[0] != name):
            continue
        _, namespace, method = parts
        candidates[f"{namespace}_{namespace}_{method}".casefold()].add(name)
    return {alias: next(iter(names)) for alias, names in candidates.items() if len(names) == 1}


def source_bound_lock_exclusions(bundle, op, code):
    """Use only an operation-specific lock exclusion that agrees with the delivered body."""
    clause = re.compile(rf"\b{re.escape(op)}\b\s+(?i:does\s+not\s+acquire)\s+`?(_+[A-Z][A-Z0-9_]+)\b")
    interfaces = bundle.get("handoff", {}).get("design", {}).get("interfaces", ())
    names = {name for row in interfaces if isinstance(row, dict) for name in clause.findall(row.get("contract", ""))}
    return sorted(name for name in names if not re.search(rf"\b{re.escape(name)}\s*\(", code))


def lock_acquisition_issues(op, text, excluded):
    subject = rf"(?:^\s*|\b(?:{re.escape(op)}|(?i:the (?:handler|function|operation)))\s+)"
    return [
        f"SWE3_LOCK_ACQUISITION_SCOPE:{op}:{name}:the approved interface excludes this lock acquisition "
        "and the delivered operation does not invoke it."
        for name in excluded
        if re.search(rf"{subject}(?i:acquires?)\s+`?{re.escape(name)}\b", text)
    ]


CALLBACK_SELECTOR = re.compile(r"\bUSE_?[A-Z0-9_]*REGISTER_?CALLBACKS\b", re.IGNORECASE)
CALLBACK_MEMBER = re.compile(r"\b([A-Za-z_]\w*)\s*->\s*([A-Za-z_]\w*Callback)\b", re.IGNORECASE)


def operation_callback_identifier_issues(signature, code, contract):
    """Bind callback branch and handle references to the owning operation's C body."""
    content = json.dumps(contract)
    parameters = {row["name"] for row in signature["params"]}
    source_members = defaultdict(set)
    for parameter, name in CALLBACK_MEMBER.findall(code):
        if parameter in parameters:
            source_members[parameter, name.rsplit("_", 1)[-1].casefold()].add(name)

    mismatches = defaultdict(set)
    source_conditions = "\n".join(re.findall(r"^\s*#\s*(?:if|ifdef|ifndef|elif)\b[^\n]*", code, re.MULTILINE))
    selectors = set(CALLBACK_SELECTOR.findall(source_conditions))
    if len(selectors) == 1:
        expected, = selectors
        for name in set(CALLBACK_SELECTOR.findall(content)) - selectors:
            if name.casefold() == expected.casefold() or not re.fullmatch(
                    r"USE_(?:HAL|LL)_[A-Z][A-Z0-9_]*_REGISTER_CALLBACKS", name):
                mismatches[name].add(expected)
    for parameter, name in CALLBACK_MEMBER.findall(content):
        candidates = source_members.get((parameter, name.rsplit("_", 1)[-1].casefold()), ())
        if len(candidates) == 1 and name not in candidates:
            mismatches[name].update(candidates)

    return [
        f"SWE3_VENDOR_IDENTIFIER:{name}:use the exact delivered identifier {', '.join(sorted(expected))}"
        for name, expected in sorted(mismatches.items())
    ]


def contract_ordered_behavior_issues(contract, code):
    steps = contract.get("ordered_behavior", ())
    schema_fields = DESIGN["properties"].keys() - set(C_IDENTIFIER.findall(code))
    leaked_fields = {step.strip() for step in steps} & schema_fields
    issues = []
    for index, step in enumerate(steps, 1):
        if not any(character.isalpha() for character in step):
            issues.append(f"SWE3_ORDERED_BEHAVIOR:{index}:describe an actual operation step from the supplied source")
        elif re.match(r'^\s*["\']?\s*[\]}]\s*,\s', step) or (len(leaked_fields) > 1 and step.strip() in leaked_fields):
            issues.append(f"SWE3_ORDERED_BEHAVIOR:{index}:remove the embedded response structure and describe "
                          "only the operation step from the delivered C")
    return issues


def contract_lock_return_issues(contract, binding):
    if not binding:
        return []
    status = binding["status"]
    outcomes = " ".join(contract.get(key, "") for key in ("returned", "failure_paths"))
    owning_subject = r"the\s+(?:(?:delivered|owning)\s+)?(?:function|operation|routine|service|api)"
    unconditional = re.search(rf"(?:^|[.;])\s*(?:{owning_subject}\s+)?"
                              rf"(?:always\s+returns?|returns?\s+only)\s+`?({STATUS_LITERAL})\b", outcomes, re.I)
    stated_absent = re.search(rf"(?:^|[.;])\s*(?:there\s+is\s+|{owning_subject}\s+has\s+)?"
                              rf"no\s+(?:{re.escape(status)}|{re.escape(status.rpartition('_')[2])})\b"
                              r"[^.;\n]{0,40}\b(?:return|status|branch|path)\b", outcomes, re.I)
    if stated_absent or (unconditional and unconditional[1] != status):
        return [f"SWE3_CONTRACT_LOCK_RETURN:{status}:the selected {binding['locator']} returns this status "
                f"from the operation when {binding['operand']}->{binding['member']} equals {binding['guard_value']}. "
                "It returns immediately. Keep this effective branch separate from the normal result."]
    return []


def design_operation(runner, bundle, unit, op, repair=None):
    signature = bundle["functions"][op]
    operation_code = bundle["catalog"][op]
    code = strip_comments(operation_code["text"])
    excluded_locks = source_bound_lock_exclusions(bundle, op, code)
    lock_return = lock_return_evidence(bundle, code)
    interfaces = sorted({row["id"] for row in bundle.get("handoff", {}).get("design", {}).get("interfaces", ())
                         if isinstance(row, dict) and row.get("id")})
    sibling_names = sibling_operation_names(bundle, unit, op)
    directly_written = {
        param["name"] for param in signature["params"]
        if "*" in param["type"] and re.search(
            rf"\b{re.escape(param['name'])}\s*->\s*\w+(?:\s*\.\s*\w+)*\s*(?:=(?!=)|[+\-*/%|&^]=|[<>]{{2}}=)", code
        )
    }
    prior = repair.get("prior") if repair else None

    def verify(doc):
        if prior is not None:
            if not doc or any(prior.get(field) == value for field, value in doc.items()):
                return ["SWE3_CONTRACT_PATCH_SCOPE:provide only the changed fields needed for the assigned finding"]
            doc = {**prior, **doc}
        if Counter(p["name"] for p in doc["parameters"]) != Counter(p["name"] for p in signature["params"]):
            return ["SWE3_PARAMETER_COVERAGE:use each parameter in the supplied declaration exactly once"]
        issues = [
            f"SWE3_PARAMETER_DIRECTION:{p['name']}:the delivered operation writes fields of this parameter. "
            "Use inout if the operation also reads its incoming fields, otherwise use out."
            for p in doc["parameters"] if p["name"] in directly_written and p["direction"] == "in"
        ]
        issues.extend(contract_ordered_behavior_issues(doc, code))
        cited_identifiers = vendor_identifier_issues(bundle, op, doc, exact_contract_references=True)
        callbacks = operation_callback_identifier_issues(signature, code, doc)
        contract_text = json.dumps(doc, ensure_ascii=False)
        exact_cases = [*invocation_case_issues(bundle, op, operation_code, contract_text, "SWE3_VENDOR_IDENTIFIER"),
                       *source_constant_case_issues(operation_code, contract_text)]
        owning_references = {issue.split(":", 2)[1]: issue for issue in (*exact_cases, *callbacks)}
        cited_identifiers = [issue for issue in cited_identifiers if issue.split(":", 2)[1] not in owning_references]
        cited_identifiers.extend(owning_references.values())
        for index, issue in enumerate(cited_identifiers):
            category, name, message = issue.split(":", 2)
            if message == "use the exact sealed C or architecture identifier":
                if binds_own_contract_citation(op, operation_code, doc, name):
                    hint = f"use {op} for the exact cited owning operation"
                else:
                    hint = contract_identifier_hint(op, signature, code, name, issue, sibling_names)
                if hint:
                    cited_identifiers[index] = f"{category}:{name}:{hint}"
        if interfaces:
            cited_identifiers = [
                f"{issue.rsplit(':', 1)[0]}:choose an applicable sealed interface from "
                f"{', '.join(interfaces)} or omit the unrelated reference"
                if issue.startswith("SWE3_VENDOR_IDENTIFIER:IF_") else issue for issue in cited_identifiers
            ]
        return (issues + parameter_type_case_issues(signature, doc["parameters"]) + cited_identifiers
                + lock_acquisition_issues(op, doc.get("concurrency", ""), excluded_locks)
                + contract_lock_return_issues(doc, lock_return)
                + helper_register_claim_issues(bundle, op, doc)
                + direct_pointer_outcome_issues(bundle, op, doc.get("failure_paths", ""),
                                                *doc.get("verification_observations", ())))

    instructions = (
        f"Write the detailed unit design for {op}. Describe its true signature, types, pointer directions, numeric "
        "domains, units, valid enum values, initial state, observable effects and return paths. Cite register fields "
        "and source locators where pertinent. Explain control and data ordering, risk of invalid calls, resource "
        "ownership, concurrency and observable verification cues. For source disagreements identify the hardware "
        "authority and scoped resolution. Use short implementation-level descriptions including each relevant branch."
    )
    sources = [source for source in op_material(bundle, unit, op) if source["path"] != INSTANCE_CAPABILITY_EVIDENCE]
    schema = DESIGN
    if prior is not None:
        instructions = (
            f"Repair the assigned finding in the existing contract for {op}. Return only the changed fields needed "
            "to address that finding. Preserve the delivered signature and behavior, source authority, and other "
            "approved details. Separate the caller's obligations from the behavior implemented by the operation."
        )
        sources = [*sources, tasks.source("prior-operation-contract", prior)]
        schema = {**DESIGN, "required": []}
        repair = {key: value for key, value in repair.items() if key != "prior"}
    criteria = author_rules(bundle)
    task = "design-" + op
    result = None
    if isinstance(runner, tasks.TaskRunner):
        result = runner.perform("author", task, instructions, sources, schema, verify, criteria=criteria,
                                repair=repair, receipt_only=True)
    if result is None:
        parameters = [parameter["name"] for parameter in signature["params"]]
        port = tasks.obj(**{**PORT["properties"], "name": {"type": "string", "enum": parameters}}) if parameters else PORT
        schema = {**schema, "properties": {**schema["properties"], "parameters": {
            **tasks.array(port, len(parameters)), "maxItems": len(parameters),
        }}}
        instructions += (" Bind preconditions to this operation's delivered implementation or its allocated requirements. "
                         "Keep architecture-wide interface constraints attached to the operations they govern.")
        if interfaces:
            instructions += (" Cite an architecture interface only when applicable and use its exact supplied ID. "
                             f"The sealed IDs are {', '.join(interfaces)}.")
        if re.search(r"\b(?:__weak|__WEAK|weak)\b", code.partition("{")[0]):
            instructions += (" Describe the delivered weak definition directly. Identify any application-supplied override "
                             "as an integration boundary with unverified behavior unless its implementation is supplied.")
        if directly_written and isinstance(runner, tasks.TaskRunner):
            result = runner.perform("author", task, instructions, sources, schema, verify, criteria=criteria,
                                    repair=repair, receipt_only=True)
        if result is None:
            if directly_written:
                sources = [*sources, tasks.source("direct-pointer-writes", {
                    "parameters": sorted(directly_written),
                    "instruction": "The delivered C body assigns through these pointers. Classify them as inout "
                                   "when their incoming fields are also read, or as out otherwise.",
                })]
            if (repair is None and isinstance(runner, tasks.TaskRunner)
                    and (runner.previous or getattr(runner, "draft_recovery", None))):
                result = runner.perform("author", task, instructions, sources, schema, verify, criteria=criteria,
                                        receipt_only=True)
                if result is None and runner.previous and state_readback_operations(bundle, op):
                    previous_sources = [source for source in op_material(bundle, unit, op, include_readbacks=False)
                                        if source["path"] != INSTANCE_CAPABILITY_EVIDENCE]
                    if directly_written:
                        previous_sources.append(sources[-1])
                    if previous_sources != sources:
                        result = runner.perform("author", task, instructions, previous_sources, schema, verify,
                                                criteria=criteria, receipt_only=True)
                if result is None:
                    result = recover_contract_identifiers(runner, task, op, signature, code, instructions, sources,
                                                          schema, verify, criteria)
            if result is None:
                retry = {"retry_fields": contract_identifier_fields} if isinstance(runner, tasks.TaskRunner) and prior is None else {}
                if lock_return:
                    sources = [*sources, tasks.source("approved-lock-return", {
                        **lock_return, "instruction": "A return in this selected macro exits the owning operation when "
                                                      "the lock is already held. No wait occurs. Other branches follow the operation body.",
                    })]
                result = runner.perform("author", task, instructions, sources, schema, verify, criteria=criteria, repair=repair, **retry)
    if prior is None:
        return result
    merged = {key: value for key, value in result.items() if key != "receipt_sha256"}
    merged.update(answer={**prior, **result["answer"]}, repair_receipt=result["receipt_sha256"],
                  prior_contract_sha256=identity(prior))
    return {**merged, "receipt_sha256": identity(merged)}


def contract_identifier_fields(contract, issues):
    """Freeze other fields when every failure names an identifier in this contract."""
    aliases = set()
    for issue in issues:
        kind, _, detail = issue.partition(":")
        name, _, _ = detail.partition(":")
        if kind != "SWE3_VENDOR_IDENTIFIER" or not C_IDENTIFIER.fullmatch(name):
            return ()
        aliases.add(name)
    localized = {field: aliases.intersection(C_IDENTIFIER.findall(json.dumps(value))) for field, value in contract.items()}
    if aliases != set().union(*localized.values()):
        return ()
    return tuple(sorted(field for field, names in localized.items() if names))


def binds_own_contract_citation(op, operation_code, contract, alias):
    """Use a sealed file, full line range and digest to identify a malformed owning reference."""
    locator = re.fullmatch(r"([^:]+):L(\d+)-L(\d+)", operation_code.get("locator", ""))
    if not locator or locator[1] != op:
        return False
    declaration_fields = {"purpose", "applicability"}
    if any(alias in C_IDENTIFIER.findall(json.dumps(value)) for name, value in contract.items()
           if name not in declaration_fields):
        return False
    citations = [cite for field in sorted(declaration_fields) for cite in C_LOCATOR_DIGEST.finditer(contract.get(field, ""))
                 if cite["symbol"] == alias]
    if len(citations) != 1:
        return False
    cite = citations[0]
    digest = cite["digest"].lower()
    return (
        len(digest) >= 12
        and (cite["start"], cite["end"]) == (locator[2], locator[3])
        and matches_c_file(Path(operation_code["path"]), cite["file"])
        and any(value.startswith(digest) for value in (
            operation_code["sha256"], sha256_bytes(operation_code["text"].encode()),
        ))
    )


def contract_identifier_replacements(op, signature, code, issues):
    types = {match[1] for param in signature["params"] if (match := POINTER_TYPE.search(param["type"]))}
    family = op.split("_")[1] if re.match(r"(?:HAL|LL)_[A-Z0-9]+_", op) else ""
    selector = f"USE_HAL_{family}_REGISTER_CALLBACKS"
    code = strip_comments(code)
    symbols = set(C_IDENTIFIER.findall(code))
    calls = set(re.findall(r"\b([A-Za-z_]\w*)\s*\(", code.partition("{")[2]))
    exact_case = defaultdict(set)
    for symbol in symbols:
        exact_case[symbol.casefold()].add(symbol)
    replacements = {}
    for issue in issues:
        category, _, detail = issue.partition(":")
        alias, _, guidance = detail.partition(":")
        if category == "SWE3_PARAMETER_TYPE_CASE":
            candidates = {name for name in types if name.casefold() == alias.casefold()}
            if len(candidates) != 1:
                return {}
            replacements[alias], = candidates
        elif (category == "SWE3_VENDOR_IDENTIFIER" and family and selector in symbols
              and alias not in symbols and alias.casefold() == f"USE_{family}_REGISTER_CALLBACKS".casefold()):
            replacements[alias] = selector
        elif category == "SWE3_VENDOR_IDENTIFIER" and alias not in symbols:
            case_matches = exact_case.get(alias.casefold(), ())
            if len(case_matches) == 1:
                target, = case_matches
                if (target.isupper() or target in calls) and guidance == f"use the exact delivered identifier {target}":
                    replacements[alias] = target
                    continue
            if op in symbols and guidance == f"use {op} for the exact cited owning operation":
                replacements[alias] = op
                continue
            spelling = alias.replace("_", "").casefold()
            if signature.get("name") == op and guidance == f"use the exact delivered identifier {op}":
                own_matches = {name for name in symbols if name.replace("_", "").casefold() == spelling}
                if own_matches != {op}:
                    return {}
                replacements[alias] = op
                continue
            candidates = {name for name in calls if name.replace("_", "").casefold() == spelling}
            if len(candidates) != 1:
                return {}
            called, = candidates
            if guidance != f"use the exact delivered identifier {called}":
                return {}
            replacements[alias] = called
        else:
            return {}
    return replacements


def contract_identifier_hint(op, signature, code, name, issue, sibling_names):
    """Explain each independently resolvable draft issue even when another identifier is ambiguous."""
    if replacement := contract_identifier_replacements(op, signature, code, [issue]).get(name):
        return f"use the exact delivered identifier {replacement}"
    if sibling := sibling_names.get(name.casefold()):
        return (f"refer to the verified sibling operation {sibling} only when supported by the sealed evidence. "
                "Preserve the distinction between this operation and any separately invoked service.")
    if name.endswith("_"):
        members = sorted({symbol for symbol in C_IDENTIFIER.findall(code) if symbol.startswith(name) and symbol != name})
        if 0 < len(members) <= 8:
            return (f"this is an incomplete identifier. Use the complete applicable symbols from the delivered body: "
                    f"{', '.join(members)}.")
    operation_parts = op.split("_", 2)
    if len(operation_parts) == 3:
        namespace, family, suffix = operation_parts
        if "_" in suffix and name == f"{namespace}_{family}_{suffix.rsplit('_', 1)[-1]}":
            return (f"use {op} for references to this operation's own behavior. "
                    "Use a separate service name only when the delivered source shows that call.")
    return None


def recover_contract_identifiers(runner, task, op, signature, code, instructions, sources, schema, verify, criteria):
    """Reuse a sealed draft only when exact source substitutions resolve every failed check."""
    def candidate(doc):
        replacements = contract_identifier_replacements(op, signature, code, verify(doc))
        if not replacements:
            return doc, {}
        text = json.dumps(doc, ensure_ascii=False)
        corrected = json.loads(C_IDENTIFIER.sub(lambda token: replacements.get(token[0], token[0]), text))
        return corrected, replacements

    def verify_draft(doc):
        corrected, replacements = candidate(doc)
        return verify(corrected) if replacements else ["SWE3_CONTRACT_IDENTIFIER_BINDING:no exact source-bound correction"]

    draft = runner.perform("author", task, instructions, sources, schema, verify_draft, criteria=criteria, proposal_only=True,
                           include_retained_author_receipt=True)
    if not draft:
        return None
    corrected, replacements = candidate(draft["answer"])
    fields = {old: {"type": "string", "enum": [new]} for old, new in replacements.items()}

    def confirm(answer):
        return [] if answer["symbols"] == replacements and not verify(corrected) else [
            "SWE3_CONTRACT_IDENTIFIER_BINDING:confirm the exact source-bound identifiers for the retained contract",
        ]

    retained_receipt = "receipt_sha256" in draft
    seal = "receipt_sha256" if retained_receipt else "proposal_sha256"
    prior = "prior_contract_receipt" if retained_receipt else "prior_proposal"
    if retained_receipt:
        confirmation_instruction = "Confirm the exact delivered identifiers for the retained operation contract. "
    elif op in replacements.values():
        confirmation_instruction = "Confirm the exact delivered identifier for the cited owning operation. "
    else:
        confirmation_instruction = "Confirm the exact delivered type and callback configuration symbol for the retained operation contract. "
    confirmation = runner.perform(
        "author", "bind-contract-identifiers-" + op,
        confirmation_instruction + "The factory applies only these whole-identifier corrections and revalidates the contract.",
        [tasks.source("prior-contract-receipt" if retained_receipt else "prior-contract-proposal", draft[seal]),
         tasks.source("verified-contract-identifiers", replacements)],
        tasks.obj(symbols=tasks.obj(**fields)), confirm, criteria=criteria, reserve=1500,
    )
    body = {key: value for key, value in draft.items() if key != seal}
    body.update({"answer": corrected, prior: draft[seal], "identifier_receipt": confirmation["receipt_sha256"]})
    result = {**body, "receipt_sha256": tasks.identity(body)}
    tasks.save(runner.run / "tasks" / task / (result["key"] + ".json"), result)
    recovery = getattr(runner, "draft_recovery", None)
    if recovery and recovery.scope:
        recovery.completed(result["key"], result["receipt_sha256"])
    return result


def derived_trace_issues(item, scenario):
    if item["requirements"] or (scenario and re.search(rf"\b{re.escape(scenario)}\b", item["authority"])):
        return []
    approved = f" {scenario}" if scenario else " for this operation"
    return [f"SWE3_USPEC_ARCHITECTURE_TRACE:cite the approved architecture scenario{approved}"]


DIRECT_TRACE_CLAIM = re.compile(
    r"(?:\A|[.;\n])\s*(?:(?:this (?:item|specification|obligation))\s+(?:is\s+)?)?"
    r"(?:derived from|refines)\s+(?:the\s+)?directly allocated\s+(SWR-\d+)\b",
    re.I,
)
EMPTY_TRACE_CLAIM = re.compile(
    r"(?:\A|[.;\n]|,\s+so)\s*(?:the\s+)?requirements\s+(?:list|array|field)\s+is\s+empty"
    r"(?=\s*(?:[.;\n]|\Z))",
    re.I,
)


def empty_trace_claim_issues(item, position):
    if item["requirements"] and EMPTY_TRACE_CLAIM.search(item["authority"]):
        return [f"SWE3_USPEC_DIRECT_TRACE:{position}:the authority describes the direct trace as empty. "
                "Align the structured parents and the authority with the approved allocation."]
    return []


def specification_issues(op, direct, doc, *, scenario=None, amended_items=None):
    """Check operation coverage and leave untouched empty-trace findings to their own rework."""
    issues, allocated, observed = [], set(), set()
    for i, item in enumerate(doc["items"], 1):
        statement = item["statement"]
        report = ears.check_statement(ears.Requirement(f"USPEC-{i}", statement, i))
        issues.extend(report.findings)
        match = ears.match(statement)
        if not match or match[1]["system"] not in {op, op + " function"}:
            issues.append(f"SWE3_USPEC_ACTOR:{i}:use 'the {op} function shall'")
        if statement in observed or "\n" in statement:
            issues.append(f"SWE3_USPEC_DUPLICATE_OR_MULTILINE:{i}")
        placeholders = [field for field in ("statement", "oracle", "authority")
                        if SPECIFICATION_PLACEHOLDER.search(item.get(field, ""))]
        bare_condition = SPECIFICATION_BARE_CONDITION.search(statement)
        bare_response = match and SPECIFICATION_BARE_RESPONSE.fullmatch(match[1]["response"])
        if "statement" not in placeholders and (
            bare_condition or bare_response or SPECIFICATION_STATEMENT_PLACEHOLDER.search(statement)
        ):
            placeholders.insert(0, "statement")
        if placeholders:
            issues.append(f"SWE3_USPEC_SCHEMA_PLACEHOLDER:{i}:replace the placeholders in "
                          f"{', '.join(placeholders)} with source-backed text")
        if SPECIFICATION_RESPONSE_DELIMITER.search(statement):
            issues.append(f"SWE3_USPEC_RESPONSE_DELIMITER:{i}:remove the stray JSON delimiters after the obligation")
        observed.add(statement)
        refs = set(item["requirements"])
        if not refs <= direct:
            issues.append(f"SWE3_USPEC_PARENT:{i}:choose from {sorted(direct)}")
        for parent in sorted({claim.upper() for claim in DIRECT_TRACE_CLAIM.findall(item["authority"])} - refs):
            issues.append(f"SWE3_USPEC_DIRECT_TRACE:{parent}:the authority claims a direct refinement absent from its trace. "
                          "For a scenario-derived obligation, cite the scenario and describe the SWR as context.")
        if amended_items is None or item in amended_items:
            issues.extend(empty_trace_claim_issues(item, i))
        if direct:
            issues.extend(derived_trace_issues(item, scenario))
        allocated.update(refs)
    if allocated != direct:
        issues.append("SWE3_MISSING_DIRECT_REQUIREMENTS:" + ",".join(sorted(direct - allocated)))
    return issues


def matches_c_file(path, name):
    return path.as_posix() == name or path.name == name or ("/" not in name and path.name.endswith("_" + name))


def c_symbol_reference_issues(text, operation_code, reason):
    if not operation_code:
        return []
    excerpts = [operation_code, *operation_code.get("support", [])]
    issues = []
    for reference in C_SYMBOL_REFERENCE.finditer(text):
        symbol = reference["marked"] or reference["bare"]
        pattern = rf"\b{re.escape(symbol)}\b"
        if not any(
            matches_c_file(Path(row["path"]), reference["file"])
            and (row["locator"].partition(":")[0] == symbol or re.search(pattern, strip_comments(row.get("text", ""))))
            for row in excerpts
        ):
            issues.append(f"{reason}:{reference[0]} does not resolve in the named supplied C file. Use the exact source locator.")
    return issues


def c_excerpt_locations(operation_code):
    return [
        (Path(excerpt["path"]), span[1], int(span[2]), int(span[3]))
        for excerpt in (operation_code, *operation_code.get("support", []))
        if (span := re.fullmatch(r"([^:]+):L(\d+)-L(\d+)", excerpt["locator"]))
    ]


def resolves_c_locator(cite, locations):
    file, symbol = cite.groupdict().get("file"), cite["symbol"]
    start, end = int(cite["start"]), int(cite["end"] or cite["start"])
    return any(
        (file is None or matches_c_file(path, file))
        and (symbol is None or symbol == name) and first <= start <= end <= last
        for path, name, first, last in locations
    )


def cites_owning_operation(authority, operation, code):
    source = [location for location in c_excerpt_locations(code) if location[:2] == (Path(code["path"]), operation)]
    return any(cite["symbol"] == operation and resolves_c_locator(cite, source)
               for cite in C_LOCATOR.finditer(authority))


def oracle_source_range_issues(item, operation_code):
    """Check a source-labeled range in the oracle's locator against its bound C evidence."""
    locator = operation_code.get("locator", "")
    operation, _, lines = locator.partition(":")
    authority = item.get("authority", "")
    if not C_IDENTIFIER.fullmatch(operation) or not re.fullmatch(r"L\d+-L\d+", lines):
        return []
    if not re.search(rf"\b{re.escape(operation)}\b[^;\n]*\b{re.escape(lines)}\b", authority):
        return []
    trailer = re.split(r"\blocator\s*:\s*", item["oracle"], maxsplit=1, flags=re.I)
    if len(trailer) != 2:
        return []
    locations = c_excerpt_locations(operation_code)
    references = re.finditer(r"(?:^|;)\s*(?:delivered\s+)?source(?:\s+[A-Za-z_]\w*){0,4}\s+"
                             r"(L(\d+)\s*[-–]\s*L(\d+))\s*(?=[.;]|$)", trailer[1], re.I)
    issues = [f"SWE3_USPEC_ORACLE_REFERENCE:{ref[1]}:use a range from the supplied C evidence, such as {locator}."
              for ref in references
              if not any(first <= int(ref[2]) <= int(ref[3]) <= last for _, _, first, last in locations)]
    named_references = re.finditer(r"\b(?i:delivered)\s+(?P<location>" + C_LOCATOR.pattern + ")", trailer[1])
    issues.extend(
        f"SWE3_USPEC_ORACLE_REFERENCE:{ref['location']}:use the path and lines from the same supplied C excerpt, "
        f"such as {operation_code['path']}#{locator}."
        for ref in named_references if not resolves_c_locator(ref, locations)
    )
    return issues


def bound_delivered_oracle_locator(item, operation_code, issues):
    """Resolve one damaged delivered-file citation against the oracle's sealed operation."""
    if not operation_code or len(issues) != 1 or issues != oracle_source_range_issues(item, operation_code):
        return None
    _, locator = re.split(r"\blocator\s*:\s*", item["oracle"], maxsplit=1, flags=re.I)
    references = list(re.finditer(r"\b(?i:delivered)\s+(?P<location>" + C_LOCATOR.pattern + ")", locator))
    if len(references) != 1:
        return None
    cite = references[0]
    original = cite["location"]
    if cite["symbol"] or item["oracle"].count(original) != 1:
        return None
    locations = c_excerpt_locations(operation_code)
    path = Path(operation_code["path"])
    symbol = operation_code["locator"].partition(":")[0]
    if any(matches_c_file(source, cite["file"]) for source, *_ in locations):
        return None
    start, end = int(cite["start"]), int(cite["end"] or cite["start"])
    containing = {(source, name) for source, name, first, last in locations if first <= start <= end <= last}
    if containing != {(path, symbol)}:
        return None
    enclosed = [row for row in locations if row[:2] == (path, symbol)]
    if not any(citation["symbol"] == symbol and resolves_c_locator(citation, enclosed)
               for citation in C_LOCATOR.finditer(item["authority"])):
        return None
    lines = f"L{start}-L{end}" if start != end else f"L{start}"
    return original, f"{path}#{symbol}:{lines}"


def bound_digest_authority_locator(authority, operation_code, issues):
    """Resolve a mispathed citation to the owning operation when its excerpt digest agrees."""
    if not operation_code or len(issues) != 1 or not issues[0].startswith("SWE3_USPEC_AUTHORITY_UNRESOLVED:"):
        return None
    quoted = list(QUOTED_C_LOCATOR.finditer(authority))
    if quoted:
        return bound_quoted_authority_locator(authority, operation_code, issues[0], quoted)
    path = Path(operation_code["path"])
    locator = re.fullmatch(r"([A-Za-z_]\w*):L\d+-L\d+", operation_code["locator"])
    references = list(C_SYMBOL_REFERENCE.finditer(authority))
    if not locator or len(references) != 1:
        return None
    cited, = references
    if cited["marked"] != locator[1] or Path(cited["file"]).name != path.name or cited["file"] == path.as_posix():
        return None
    digest = re.match(r"\s+(?:excerpt\s+)?sha[- ]?256\s*[:=]?\s*([0-9a-f]{12,64})\b", authority[cited.end():], re.I)
    if not digest or not sha256_bytes(operation_code["text"].encode()).startswith(digest[1].lower()):
        return None
    exact = f"{path.as_posix()}#{locator[0]}"
    return exact, authority[:cited.start()] + exact + authority[cited.end():]


def bound_quoted_authority_locator(authority, operation_code, issue, quoted):
    """Use an exact excerpt fingerprint to disambiguate a quoted locator with a broken source name."""
    if len(quoted) != 1:
        return None
    cited, = quoted
    if not issue.startswith(f"SWE3_USPEC_AUTHORITY_UNRESOLVED:{cited[0]} does not resolve"):
        return None
    original = Path(cited["file"])
    expected = Path(operation_code["path"])
    locator = re.fullmatch(r"([A-Za-z_]\w*):L(\d+)-L(\d+)", operation_code["locator"])
    if (not locator or (cited["start"], cited["end"]) != locator.group(2, 3) or original.parent != expected.parent
            or original.suffix != expected.suffix):
        return None
    first, second = sorted((original.stem, expected.stem), key=len)
    if first != second and not any(first == second[:index] + second[index + 1:] for index in range(len(second))):
        return None
    digest = re.match(r"\s*\(\s*sha[- ]?256\s*[:=]?\s*([0-9a-f]{12,64})\s*\)", authority[cited.end():], re.I)
    if not digest:
        return None
    matches = {(source["path"], source["locator"]) for source in [operation_code, *operation_code.get("support", [])]
               if sha256_bytes(source["text"].encode()).startswith(digest[1].lower())}
    if matches != {(operation_code["path"], operation_code["locator"])}:
        return None
    exact = f"{expected.as_posix()}#{locator[0]}"
    return exact, authority[:cited.start()] + exact + authority[cited.end():]


def authority_placeholder(text):
    authority = re.sub(r"[^a-z0-9]+", " ", text.lower()).strip()
    placeholders = {"", "n a", "na", "none", "tbd", "todo", "unused", "unused removed", "unknown", "placeholder", "not available"}
    return authority in placeholders or re.fullmatch(r"[a-z]|x(?:\s*x)+", authority) is not None


def authority_issues(item, operation_code=None):
    if re.search(r"</?br\s*/?>", item["authority"], flags=re.I):
        return ["SWE3_USPEC_AUTHORITY_UNRESOLVED:remove the markup and give the exact supplied authority and locator"]
    if authority_placeholder(item["authority"]):
        return ["SWE3_USPEC_AUTHORITY_UNRESOLVED:give an exact supplied manual section, delivered source locator or reviewed architecture decision"]
    if not operation_code:
        return []
    locations = c_excerpt_locations(operation_code)
    issues = [
        f"SWE3_USPEC_AUTHORITY_DIGEST_UNRESOLVED:{digest}:use the exact supplied code locator. "
        "If a SHA-256 reference is retained, bind it to that locator with the supplied digest."
        for digest in SHORT_SOURCE_DIGEST.findall(item["authority"])
    ]
    text = item["authority"]
    for cite in [*C_LOCATOR.finditer(text), *QUOTED_C_LOCATOR.finditer(text), *LABELED_C_LOCATOR.finditer(text)]:
        if resolves_c_locator(cite, locations):
            continue
        available = ", ".join(f"{path}#{name}:L{first}-L{last}" for path, name, first, last in locations)
        cited = cite.groupdict().get("locator", cite[0])
        issues.append(f"SWE3_USPEC_AUTHORITY_UNRESOLVED:{cited} does not resolve in the supplied C excerpts. Use {available}")
    return issues


def bind_authority_digests(authority, operation_code):
    """Distinguish a verified excerpt fingerprint from its delivered-file fingerprint."""
    if not operation_code:
        return authority
    sources = (operation_code, *operation_code.get("support", []))

    def canonical_path(cite):
        stated = cite["file"]
        if not cite["symbol"] or any(matches_c_file(Path(source["path"]), stated) for source in sources):
            return cite[0]
        start, end = int(cite["start"]), int(cite["end"] or cite["start"])
        choices = set()
        for source in sources:
            path = source["path"]
            location = re.fullmatch(r"([^:]+):L(\d+)-L(\d+)", source["locator"])
            if (
                stated.casefold() in {path.casefold(), f"sources/{path}".casefold()}
                and location and location[1] == cite["symbol"]
                and int(location[2]) <= start <= end <= int(location[3])
            ):
                choices.add(path)
        if len(choices) != 1:
            return cite[0]
        path, = choices
        return path + cite[0][len(stated):]

    authority = C_LOCATOR.sub(canonical_path, authority)

    def resolve(cite):
        prefix = cite["digest"].lower()
        start, end = int(cite["start"]), int(cite["end"] or cite["start"])
        known, narrower = set(), set()
        for source in sources:
            location = re.fullmatch(r"([^:]+):L(\d+)-L(\d+)", source["locator"])
            if not location or not matches_c_file(Path(source["path"]), cite["file"]):
                continue
            first, last = map(int, location.groups()[1:])
            stated = cite["symbol"]
            matching_spelling = stated is None or stated.replace("_", "").casefold() == location[1].replace("_", "").casefold()
            if not (first <= start <= end <= last) or not matching_spelling:
                continue
            if (start, end) == (first, last):
                text = source["text"]
            else:
                text = "\n".join(source["text"].splitlines()[start - first:end - first + 1])
            excerpt_digest = sha256_bytes(text.encode())
            known.update((kind, digest, source["path"], location[1]) for kind, digest in (
                ("delivered file", source["sha256"]), ("source excerpt", excerpt_digest),
            ) if digest.startswith(prefix))
            if ((start, end) != (first, last) and (stated is None or stated == location[1])
                    and len(source["text"].splitlines()) == last - first + 1
                    and sha256_bytes(source["text"].encode()).startswith(prefix)):
                narrower.add(("source excerpt", excerpt_digest, source["path"], location[1]))
        if not known:
            known = narrower
        if len(known) != 1:
            raise ValueError("SWE3_USPEC_AUTHORITY_DIGEST_UNRESOLVED:use the exact code locator and omit the unverified digest")
        kind, digest, path, symbol = known.pop()
        locator = authority[cite.start():cite.start("digest_note")]
        if cite["symbol"] and cite["symbol"] != symbol:
            bounds = f"L{start}-L{end}" if cite["end"] else f"L{start}"
            locator = f"{path}#{symbol}:{bounds}"
        return locator + f" ({kind} SHA-256 {digest})"

    return C_LOCATOR_DIGEST.sub(resolve, authority)


def remove_misattributed_packet_digest(authority, operation_code, material):
    """Keep the original C locator when the adjacent digest belongs to packet metadata."""
    metadata_paths = {"unit-and-operation", "accepted-requirements", "architecture-decisions",
                      "approved-design-input", "approved-assertion-configuration"}
    metadata = {row["sha256"] for row in material if row["path"] in metadata_paths}
    if not metadata or not operation_code:
        return authority

    def correct(cite):
        prefix = cite["digest"].lower()
        if sum(digest.startswith(prefix) for digest in metadata) == 1:
            try:
                bind_authority_digests(cite[0], operation_code)
            except ValueError:
                return cite[0][:cite.start("digest_note") - cite.start()]
        return cite[0]

    return C_LOCATOR_DIGEST.sub(correct, authority)


def specification_mask_choices(item, operation_code):
    if not operation_code:
        return {}
    known = defaultdict(set)
    for row in [operation_code, *operation_code.get("support", [])]:
        for symbol in REGISTER_MASK.finditer(strip_comments(row.get("text", ""))):
            known[symbol[1]].add(symbol[0])
    choices = {}
    for symbol in REGISTER_MASK.finditer(item["statement"] + "\n" + item["oracle"]):
        prefix, name = symbol[1], symbol[0]
        if prefix in known and name not in known[prefix]:
            choices[name] = sorted(known[prefix])
    return choices


def specification_mask_issues(item, operation_code):
    return [f"SWE3_USPEC_REGISTER_MASK:{name}:use the exact applicable vendor spelling from {', '.join(choices)}"
            for name, choices in specification_mask_choices(item, operation_code).items()]


def cited_manual_sections(authorities, document, section):
    return [source["text"] for source in authorities if source["kind"] == "reference_manual"
            and source["locator"] == section
            and re.match(rf"{re.escape(document)}(?:[-_.]|$)", Path(source["path"]).stem)]


def bound_manual_field_aliases(text, authorities):
    """Resolve near-identical alternatives only in the cited, sealed table."""
    for citation in MANUAL_FIELD_ALIAS.finditer(text):
        document, section, table, base, first, second = citation.groups()
        supplied = cited_manual_sections(authorities, document, section)
        if len(supplied) != 1:
            continue
        sections = re.split(r"(?m)^[ \t]*Table[ \t]+(\d+)\.[ \t]*", supplied[0])
        tables = [content for number, content in zip(sections[1::2], sections[2::2], strict=True) if number == table]
        if len(tables) != 1:
            continue
        fields = set(C_IDENTIFIER.findall(tables[0]))
        alternatives = {base + first, base + second}
        documented, unsupported = alternatives & fields, alternatives - fields
        if len(documented) == len(unsupported) == 1:
            alias, = unsupported
            exact, = documented
            yield citation, alias, exact


def manual_field_alias_issues(text, authorities):
    issues = [f"SWE3_USPEC_MANUAL_FIELD_ALIAS:{alias}:use {exact} from {cite['document']} "
              f"§{cite['section']} Table {cite['table']}."
              for cite, alias, exact in bound_manual_field_aliases(text, authorities)]
    return list(dict.fromkeys(issues))


def bound_manual_field_authority(authority, authorities, issues):
    """Keep the verified manual citation and replace only its unsupported field alternatives."""
    if not issues or issues != manual_field_alias_issues(authority, authorities):
        return None
    bindings = list(bound_manual_field_aliases(authority, authorities))
    for citation, _, exact in reversed(bindings):
        start, end = citation.start("base"), citation.end("second")
        authority = authority[:start] + exact + authority[end:]
    return authority


def vector_position_issues(oracle, authorities):
    """Detect a position range copied from the priority column at those exact offsets."""
    issues = []
    for citation in VECTOR_POSITION_REFERENCE.finditer(oracle):
        document, section, first, last, start, end = citation.groups()
        supplied = cited_manual_sections(authorities, document, section)
        if (len(supplied) != 1 or not re.search(r"\b(?:NVIC|vector) position\b", supplied[0], re.I)
                or not re.search(r"\bpriority\b", supplied[0], re.I)):
            continue
        vectors = defaultdict(set)
        for position, priority, offset in VECTOR_TABLE_ENTRY.findall(supplied[0]):
            vectors[int("".join(offset.split()), 16)].add((position, priority))
        low, high = vectors[int(start, 16)], vectors[int(end, 16)]
        if len(low) != 1 or len(high) != 1:
            continue
        (low_position, low_priority), = low
        (high_position, high_priority), = high
        if (first, last) == (low_priority, high_priority) != (low_position, high_position):
            issues.append(f"SWE3_USPEC_VECTOR_POSITION:{document} §{section} assigns vector positions "
                          f"{low_position}-{high_position} at offsets {start}-{end}. "
                          "The cited values are from the manual's separate priority column.")
    return list(dict.fromkeys(issues))


def specification_authority_issues(bundle, op, item, operation_code):
    text = item["authority"]
    error = "SWE3_USPEC_AUTHORITY_UNRESOLVED"
    issues = authority_issues(item, operation_code) or c_symbol_reference_issues(text, operation_code, error)
    aliases = manual_field_alias_issues(text, bundle.get("authorities", ()))
    if issues:
        return [*issues, *aliases]
    issues = [issue.replace("SWE3_VENDOR_IDENTIFIER:", error + ":", 1)
              for issue in vendor_identifier_issues(bundle, op, text)]
    issues.extend(aliases)
    if operation_code:
        issues.extend(invocation_case_issues(bundle, op, operation_code, text, error))
        issues.extend(indexed_call_issues(operation_code, text))
    return list(dict.fromkeys(issues))


def compound_condition_fields(row, operation_code):
    """Canonicalize one compound EARS clause join and its exact operation citation."""
    original = row["condition"]
    if row["form"] != "complex" or not re.match(r"\s*(?:where|while)\s", original, re.I):
        return {}
    condition, joins = re.subn(r"(?:,\s*|\s+)and\s+(?=(?:when|while|if)\b)", ", ", original, flags=re.I)
    if joins != 1:
        return {}
    fields = {"condition": condition}
    if not operation_code:
        return fields
    path = operation_code["path"]
    locator = re.fullmatch(r"([A-Za-z_]\w*):L(\d+)-L(\d+)", operation_code["locator"])
    if not locator or not path.startswith("software/"):
        return fields
    for reference in C_LOCATOR.finditer(row["authority"]):
        symbol = reference["symbol"]
        if (reference["file"] == "source/" + path.removeprefix("software/") and symbol
                and symbol.replace("_", "") == locator[1].replace("_", "")
                and (reference["start"], reference["end"]) == locator.group(2, 3)):
            original_authority = row["authority"]
            fields["authority"] = (
                original_authority[:reference.start()] + f"{path}#{locator[0]}" + original_authority[reference.end():]
            )
            break
        if not symbol or not re.fullmatch(r"__[A-Z][A-Z0-9_]*_[A-Z]{5,}", symbol):
            continue
        suffix = symbol.rsplit("_", 1)[1]
        candidates = set()
        for excerpt in operation_code.get("support", []):
            location = re.fullmatch(r"([A-Za-z_]\w*):L(\d+)-L(\d+)", excerpt["locator"])
            if (location and matches_c_file(Path(excerpt["path"]), reference["file"])
                    and location[1].startswith("__") and location[1].rsplit("_", 1)[-1] == suffix
                    and (reference["start"], reference["end"]) == location.group(2, 3)):
                candidates.add(f"{excerpt['path']}#{excerpt['locator']}")
        if len(candidates) == 1:
            corrected, = candidates
            original_authority = row["authority"]
            fields["authority"] = original_authority[:reference.start()] + corrected + original_authority[reference.end():]
            break
    return fields


def bound_specification_citations(row, operation_code):
    """Find one sealed source excerpt for two damaged citations to the same operation."""
    if not operation_code:
        return None
    oracle = re.search(r"\bLocator\s*:\s*([^\n]+)$", row["oracle"], re.I)
    if not oracle:
        return None
    authority_refs = list(C_LOCATOR.finditer(row["authority"]))
    oracle_refs = list(C_LOCATOR.finditer(oracle[1]))
    with_lines = bool(authority_refs or oracle_refs)
    if not with_lines:
        authority_refs = list(C_SYMBOL_REFERENCE.finditer(row["authority"]))
        oracle_refs = list(C_SYMBOL_REFERENCE.finditer(oracle[1]))
    if len(authority_refs) != 1 or len(oracle_refs) != 1:
        return None
    authority_ref, oracle_ref = authority_refs[0], oracle_refs[0]
    oracle_path = "".join((oracle[1][:oracle_ref.start()] + oracle_ref["file"]).split())

    def path_alias(path, name):
        if matches_c_file(path, name):
            return True
        if "/" in name:
            return False
        if path.name.endswith(name) or name == "C" + path.name:
            return True
        # A mistyped source/header extension needs the independent symbol and exact line-range checks below.
        file = Path(name.removeprefix("C"))
        return with_lines and {path.suffix, file.suffix} == {".c", ".h"} and path.stem.endswith(file.stem)

    candidates = set()
    for source in [operation_code, *operation_code.get("support", [])]:
        path = Path(source["path"])
        locator = re.fullmatch(r"([A-Za-z_]\w*):L(\d+)-L(\d+)", source["locator"])
        if not locator or not path_alias(path, oracle_path) or not path_alias(path, authority_ref["file"]):
            continue
        if with_lines:
            symbol = locator[1].replace("_", "").casefold()
            supported = all(ref["symbol"] and ref["symbol"].replace("_", "").casefold() == symbol
                            and int(locator[2]) <= int(ref["start"]) <= int(ref["end"] or ref["start"]) <= int(locator[3])
                            for ref in (authority_ref, oracle_ref))
        else:
            symbol = authority_ref["marked"] or authority_ref["bare"]
            supported = symbol == (oracle_ref["marked"] or oracle_ref["bare"]) and re.search(
                rf"\b{re.escape(symbol)}\b", strip_comments(source["text"])
            )
        if supported:
            candidates.add(f"{path.as_posix()}#{source['locator']}")
    if len(candidates) != 1:
        return None
    return next(iter(candidates)), row["oracle"][:oracle.start(1)], oracle[1][oracle_ref.end():]


def bound_support_citation_pair(row, operation_code):
    """Repair the same damaged header citation in two fields while preserving their other citations."""
    if not operation_code:
        return None
    oracle = re.search(r"\bLocator\s*:\s*", row["oracle"], re.I)
    if not oracle:
        return None
    locations = c_excerpt_locations(operation_code)
    authority_refs = [cite for cite in C_LOCATOR.finditer(row["authority"]) if not resolves_c_locator(cite, locations)]
    oracle_refs = [cite for cite in C_LOCATOR.finditer(row["oracle"], oracle.end())
                   if not resolves_c_locator(cite, locations)]
    if len(authority_refs) != 1 or len(oracle_refs) != 1:
        return None
    authority_ref, oracle_ref = authority_refs[0], oracle_refs[0]
    fields = ("file", "start", "end")
    if any(authority_ref[field] != oracle_ref[field] for field in fields):
        return None
    shorthand = Path(authority_ref["file"])
    cited = {authority_ref["symbol"], oracle_ref["symbol"]}
    if shorthand.parent != Path(".") or shorthand.suffix != ".h" or None in cited:
        return None
    begin, end = int(authority_ref["start"]), int(authority_ref["end"] or authority_ref["start"])
    source_code = strip_comments(operation_code["text"]).partition("{")[2]
    matching = set()
    for path, name, first, last in locations:
        if path.suffix != ".h" or not path.stem.startswith(shorthand.stem + "_") or (first, last) != (begin, end):
            continue
        spellings = {name, *(name[:i] + name[i + 1:] for i in range(len(name)))}
        if not cited <= spellings:
            continue
        if name not in cited and (len(cited) != 1 or not re.search(rf"\b{re.escape(name)}\s*\(", source_code)):
            continue
        matching.add((f"{path.as_posix()}#{name}:L{first}-L{last}", name))
    if len(matching) != 1:
        return None
    (locator, symbol), = matching
    corrected = {field: row[field][:cite.start()] + locator + row[field][cite.end():]
                 for field, cite in (("authority", authority_ref), ("oracle", oracle_ref))}
    aliases = cited - {symbol}
    for field in ("condition", "response"):
        if field in row and aliases.intersection(C_IDENTIFIER.findall(row[field])):
            corrected[field] = C_IDENTIFIER.sub(lambda token: symbol if token[0] in aliases else token[0], row[field])
    return locator, corrected


def callback_identifier_bindings(operation_code, text):
    families = set(re.findall(r"\bUSE_([A-Z0-9]+)_\1_REGISTER_CALLBACKS\b", text))
    mentioned = set(C_IDENTIFIER.findall(text))
    assignments = re.findall(r"->\s*([A-Za-z_]\w*Callback)\s*=\s*([A-Za-z_]\w*)\s*;",
                             strip_comments(operation_code["text"]))
    assigned = {callback for member, callback in assignments
                if member.startswith("Xfer") or (member in mentioned and callback.startswith(("HAL_", "LL_")))}
    if not (families or assigned):
        return {}
    material = [operation_code, *operation_code.get("support", [])]
    symbols = {name for excerpt in material for name in C_IDENTIFIER.findall(strip_comments(excerpt["text"]))}
    aliases = {}
    for family in sorted(families):
        symbol = f"USE_HAL_{family}_REGISTER_CALLBACKS"
        alias = f"USE_{family}_{family}_REGISTER_CALLBACKS"
        if symbol in symbols and alias not in symbols:
            aliases[alias] = symbol
    for spelling in sorted(mentioned - symbols):
        names = {name for name in assigned if name.casefold() == spelling.casefold()}
        if len(names) == 1:
            aliases[spelling], = names
    return aliases


def platform_hook_names(op):
    operation = re.fullmatch(r"(HAL|LL)_([A-Z0-9]+)_(.+)_(Init|DeInit)", op)
    if not operation:
        return None
    layer, family, mode, action = operation.groups()
    return (f"USE_{layer}_{family}_REGISTER_CALLBACKS", f"{layer}_{family}_{mode}_Msp{action}",
            f"{layer}_{family}_Msp{action}")


def default_hook_bindings(op, row, code):
    """Bind default hook names only when the guard, delivered call, and spy agree."""
    if not (names := platform_hook_names(op)):
        return {}
    selector, symbol, alias = names
    if not re.fullmatch(rf"{selector}\s*(?:is defined as|==|=)\s*0", row["condition"].strip()):
        return {}
    branch = re.search(
        rf"(?m)^[ \t]*#if[ \t]*\(?[ \t]*{selector}\s*==\s*1\b[^\n]*\n[^#]*"
        rf"^[ \t]*#else[^\n]*\n\s*{symbol}\s*\(\s*(?P<arg>[A-Za-z_]\w*)\s*\)\s*;\s*#endif\b",
        strip_comments(code),
    )
    if not branch or not re.search(rf"\bdefault\s+{alias}\s*\(\s*{branch['arg']}\s*\)", row["response"]):
        return {}
    if not re.search(rf"\bspy on the default\s+{alias}\b", row["oracle"]):
        return {}
    family_prefix = alias.rpartition("_Msp")[0]
    observation = re.search(
        rf"\bspy recorded exactly one call to the default\s+({family_prefix}_Msp\w+)\s*\(\s*{branch['arg']}\s*\)",
        row["oracle"],
    )
    if not observation:
        return {}
    return {alias: symbol, observation[1]: symbol}


def registered_hook_bindings(op, row, code):
    """Bind the registered callback's default assignment or its separate oracle spy."""
    if not (names := platform_hook_names(op)):
        return {}
    selector, symbol, alias = names
    transition = re.fullmatch(
        rf"{selector}\s*(?:is defined as|==|=)\s*1\s+and\s+([A-Za-z_]\w*)->([A-Za-z_]\w*)\s+is\s+(not\s+)?NULL",
        row["condition"].strip(),
    )
    if not transition:
        return {}
    handle, member, preinstalled = transition.groups()
    field = rf"{handle}\s*->\s*{member}"
    branch = re.search(rf"(?m)^[ \t]*#if[ \t]*\(?[ \t]*{selector}\s*==\s*1\b[^\n]*\n([^#]*)^[ \t]*#else\b",
                       strip_comments(code))
    source = (rf"\bif\s*\(\s*{field}\s*==\s*NULL\s*\)\s*\{{\s*{field}\s*=\s*{symbol}\s*;\s*\}}"
              rf"\s*{field}\s*\(\s*{handle}\s*\)\s*;")
    if not branch or not re.search(source, branch[1]):
        return {}
    if preinstalled:
        family_prefix = alias.rpartition("_Msp")[0]
        observe = re.search(rf"\bdefault\s+({family_prefix}_Msp\w+)\s+spy\s+recorded\s+none\b", row["oracle"])
        if (observe and observe[1] != symbol
                and re.search(rf"\b(?i:pre[- ]install a distinct application override as)\s+{field}\b", row["oracle"])
                and re.search(rf"\bcall the application-provided\s+{field}\s*\(\s*{handle}\s*\)", row["response"])
                and all(observe[1] not in C_IDENTIFIER.findall(row[key]) for key in ("condition", "response", "authority"))):
            return {observe[1]: symbol}
        return {}
    if (re.search(rf"\bassign\s+{alias}\s+to\s+{field}\b", row["response"])
            and re.search(rf"\bspy on the default\s+{alias}\b", row["oracle"])):
        return {alias: symbol}
    return {}


def operation_identifier_bindings(op, material, text):
    """Resolve a repeated peripheral prefix only against the operation and its active assertion evidence."""
    layer, family, suffix = op.split("_", 2) if op.count("_") >= 2 else ("", "", "")
    code = material["code"]
    if layer not in {"HAL", "LL"} or code.get("locator", "").partition(":")[0] != op:
        return {}
    source_names = set(C_IDENTIFIER.findall(strip_comments(code["text"])))
    bindings = {}
    operation_alias = f"{family}_{family}_{suffix}"
    source_reference = rf"\b(?:source|implementation|body|definition)\s+of\s+`?{re.escape(operation_alias)}\b"
    if operation_alias not in source_names and re.search(source_reference, text, re.I):
        bindings[operation_alias] = op
    assertion_alias = f"USE_{family}_{family}_ASSERT"
    assertions = material.get("assertions", {})
    disabled_assertion = rf"\b{re.escape(assertion_alias)}`?\s+(?:is\s+)?(?:unset|disabled|not\s+defined)\b"
    if (assertion_alias not in source_names and assertions.get("assert_param_effect") == "NO_OP"
            and re.search(disabled_assertion, text, re.I)):
        conditions = assertions.get("definition_conditions", {})
        if any(tuple(branch) == ("ifdef", "USE_FULL_ASSERT", "else")
               for scope in conditions.values() for branch in scope):
            bindings[assertion_alias] = "USE_FULL_ASSERT"
    return bindings


def bound_oracle_operation(op, material, row, issues):
    """Resolve an omitted API segment only for an explicitly bound test invocation."""
    code = material.get("code") or {}
    signature = material.get("signature") or {}
    parts = op.split("_")
    if (len(parts) < 4 or signature.get("name") != op or code.get("locator", "").partition(":")[0] != op
            or parts[0] not in {"HAL", "LL"}):
        return {}
    explicit = re.findall(r"(?i:\bRun:\s*)(?:[A-Za-z_]\w*\s*=\s*)?([A-Za-z_]\w*)\s*\(([^()]*)\)", row["oracle"])
    if len(explicit) != 1:
        return {}
    alias, actuals = explicit[0]
    missing = {"_".join(parts[:index] + parts[index + 1:]) for index in range(2, len(parts) - 1)}
    issue = f"SWE3_VENDOR_IDENTIFIER:{alias}:use the exact sealed C or architecture identifier"
    if alias not in missing or issue not in issues or alias in C_IDENTIFIER.findall(strip_comments(code["text"])):
        return {}
    operands = [value.strip() for value in actuals.split(",")]
    parameters = [param["name"] for param in signature["params"]]
    citations = list(C_LOCATOR.finditer(row["authority"]))
    if (len(operands) != len(parameters) or sum(actual == declared for actual, declared in zip(operands, parameters)) < 2
            or not any(ref["symbol"] == op and matches_c_file(Path(code["path"]), ref["file"]) for ref in citations)
            or sum(C_IDENTIFIER.findall(row[field]).count(alias) for field in ("condition", "response", "authority", "oracle")) != 1):
        return {}
    return {alias: op}


def bound_operation_trigger(bundle, operation, item, code):
    """Resolve an abbreviated owning API only when the trigger names it as a delivered invocation."""
    parts = operation.split("_")
    if (not code or len(parts) < 4 or parts[0] not in {"HAL", "LL"} or "source" not in bundle
            or code.get("locator", "").partition(":")[0] != operation):
        return None
    prefix, actor, _ = item["statement"].partition(f"the {operation} function shall ")
    if not actor or not re.match(r"(?:When|If)\s+", prefix):
        return None
    aliases = {"_".join(parts[:index] + parts[index + 1:]) for index in range(2, len(parts) - 1)}
    mentions = list(re.finditer(
        r"\b(?:invokes?|calls?|dispatch(?:es)?)\b[^,.;\n]*?\b(?:via|through)\s+`?([A-Za-z_]\w*)\b", prefix,
    ))
    if len(mentions) != 1 or (alias := mentions[0][1]) not in aliases or alias in bundle.get("functions", {}):
        return None
    if not cites_owning_operation(item["authority"], operation, code):
        return None
    delivery = tuple(sorted((entry["path"], entry["sha256"]) for entry in bundle.get("delivery", {}).get("files", ())
                            if entry["path"].endswith((".c", ".h"))))
    _, delivered = sealed_vendor_identifiers(bundle["source"], delivery, parts[1])
    if operation not in delivered or alias in delivered:
        return None
    return mentions[0].span(1), alias


def bind_archived_operation_trigger(bundle, operation, item, code):
    if not (binding := bound_operation_trigger(bundle, operation, item, code)):
        return item
    (start, end), _ = binding
    statement = item["statement"]
    return {**item, "statement": statement[:start] + operation + statement[end:]}


def bound_truncated_oracle_operation(bundle, operation, item, code):
    """Resolve a shortened family token in an explicit oracle invocation using its exact authority."""
    parts = operation.split("_", 2)
    if (not code or len(parts) != 3 or parts[0] not in {"HAL", "LL"} or "source" not in bundle
            or code.get("locator", "").partition(":")[0] != operation):
        return None
    oracle = item["oracle"]
    calls = list(re.finditer(r"\b(?i:call|invoke)\s+`?([A-Za-z_]\w*)\b", oracle))
    if len(calls) != 1 or re.search(r"\b(?:not|never|without)\s*$", oracle[:calls[0].start()], re.I):
        return None
    alias = calls[0][1]
    alias_parts = alias.split("_", 2)
    if (len(alias_parts) != 3 or alias_parts[0] != parts[0] or alias_parts[2] != parts[2]
            or alias in bundle.get("functions", {}) or not re.fullmatch(r"[A-Z0-9]+", alias_parts[1])
            or alias_parts[1] == parts[1] or not parts[1].startswith(alias_parts[1])):
        return None
    if not cites_owning_operation(item["authority"], operation, code):
        return None
    compatible = {name for name in bundle.get("functions", {}) if (candidate := name.split("_", 2))[:1] == parts[:1]
                  and len(candidate) == 3 and candidate[2] == parts[2] and candidate[1].startswith(alias_parts[1])}
    if compatible != {operation}:
        return None
    delivery = tuple(sorted((entry["path"], entry["sha256"]) for entry in bundle.get("delivery", {}).get("files", ())
                            if entry["path"].endswith((".c", ".h"))))
    _, delivered_aliases = sealed_vendor_identifiers(bundle["source"], delivery, alias_parts[1])
    if alias in delivered_aliases:
        return None
    return calls[0].span(1), alias


def bind_archived_oracle_invocation(bundle, operation, item, code):
    if not (binding := bound_truncated_oracle_operation(bundle, operation, item, code)):
        return item
    (start, end), _ = binding
    oracle = item["oracle"]
    return {**item, "oracle": oracle[:start] + operation + oracle[end:]}


CALLED_RETURN_REFERENCE = re.compile(r"\b([A-Za-z_]\w*_[A-Za-z0-9_]+)(\s+(?i:returns?))\b")


def bound_called_return_names(bundle, operation, item, code):
    """Find exact delivered callees named as returning a result in the specification or oracle."""
    if not code or code.get("locator", "").partition(":")[0] != operation:
        return {}
    cited = {token[1] for token in CALLED_RETURN_REFERENCE.finditer(item["statement"] + "\n" + item["oracle"])}
    if not cited:
        return {}
    text = strip_comments(code.get("text", ""))
    candidates = set(re.findall(r"\b([A-Za-z_]\w*_[A-Za-z0-9_]+)\s*\(", text)) - {operation}
    if not candidates or not cites_owning_operation(item["authority"], operation, code):
        return {}
    known = {*C_IDENTIFIER.findall(text), *bundle.get("functions", {})}
    for source in code.get("support", []):
        known.update(C_IDENTIFIER.findall(strip_comments(source["text"])))
    by_spelling = defaultdict(set)
    for name in known:
        by_spelling[name.replace("_", "").casefold()].add(name)
    result = {}
    for alias in cited - known:
        matches = by_spelling[alias.replace("_", "").casefold()]
        if len(matches) == 1 and matches <= candidates:
            result[alias], = matches
    return result


def bind_archived_called_return_names(bundle, operation, item, code):
    bindings = bound_called_return_names(bundle, operation, item, code)
    if not bindings:
        return item
    return {**item, **{field: CALLED_RETURN_REFERENCE.sub(lambda token: bindings.get(token[1], token[1]) + token[2], item[field])
                       for field in ("statement", "oracle")}}


def bound_citation_symbols(row, operation_code, oracle_suffix, interfaces):
    code = strip_comments(operation_code["text"])
    text = row["response"] + "\n" + row["oracle"]
    names = set(re.findall(r"\b[A-Za-z_]\w*\b", code))
    related = callback_identifier_bindings(operation_code, text)
    for symbol in re.findall(r"\b[A-Za-z_]\w*<[A-Za-z0-9_]+>\w+\b", text):
        spelling = re.sub(r"[_<>]", "", symbol).casefold()
        choices = {name for name in names if name.replace("_", "").casefold() == spelling}
        if len(choices) == 1:
            related[symbol] = next(iter(choices))
    for symbol in re.findall(r"\bIF_[A-Z0-9_]+\b", oracle_suffix):
        if symbol in interfaces:
            continue
        choices = {name for name in interfaces if len(name) == len(symbol)
                   and sum(a != b for a, b in zip(name, symbol)) == 1}
        if len(choices) == 1:
            related[symbol] = next(iter(choices))
    return sorted(related.items())


def assertion_oracle_binding(row, material):
    """Resolve an assertion macro citation to the explicitly selected, evidenced branch."""
    code = material.get("code")
    if not code or not ASSERT_CALL.search(strip_comments(code["text"])):
        return None
    enabled_variant = r"\bassert(?:ion)?[- ]enabled variant is explicitly selected\s*\(\s*USE_FULL_ASSERT\s*=\s*1\s*\)"
    if not re.search(enabled_variant, row["condition"], re.I) or "assert_failed" not in row["response"]:
        return None
    references = [ref for ref in C_SYMBOL_REFERENCE.finditer(row["oracle"])
                  if (ref["marked"] or ref["bare"]) == "assert_macro"]
    if len(references) != 1:
        return None
    reference, = references
    branches = material.get("assertions", {}).get("definition_conditions", {})
    candidates = set()
    for excerpt in code.get("support", []):
        locator = f"{excerpt['path']}#{excerpt['locator']}"
        if (excerpt["locator"].partition(":")[0] == "assert_param"
                and matches_c_file(Path(excerpt["path"]), reference["file"])
                and re.search(r"\bassert_failed\s*\(", strip_comments(excerpt["text"]))
                and any(tuple(branch) == ("ifdef", "USE_FULL_ASSERT", "then") for branch in branches.get(locator, ()))):
            candidates.add(locator)
    if len(candidates) != 1:
        return None
    return reference[0], candidates.pop()


def repeated_call_effect_issues(statement):
    """Reject a When clause that explicitly assumes the assignment required of this call."""
    matched = ears.match(statement)
    if not matched or matched[0] != "EVENT":
        return []
    _, clauses = matched
    effect = RESPONSE_ASSIGNMENT.match(clauses["response"])
    if not effect:
        return []
    target, value = effect.groups()
    condition = (rf"^{re.escape(target)}\s+(?i:(?:has been|was) set to)\s+{re.escape(value)}\s+(?i:by this call)"
                 r"(?=,|\s+(?i:and)\b|$)")
    if not re.match(condition, clauses["pre"]) or re.search(r"\bor\b", clauses["pre"], re.I):
        return []
    return [f"SWE3_USPEC_CIRCULAR_TRIGGER:{target}:use the pre-call condition that triggers this assignment. "
            "The When clause currently assumes the same effect of this call that the response requires."]


def preserved_register_oracle_issues(item):
    """Detect an oracle that expects a change in a register the same item preserves."""
    statement = ears.match(item["statement"])
    preserved = UNCHANGED_RESPONSE.search(statement[1]["response"]) if statement else None
    if not preserved:
        return []
    registers = {part for part in re.split(r"\s*,\s*|\s+and\s+", preserved[1]) if PRESERVED_REGISTER.fullmatch(part)}
    if not registers:
        return []
    conflicts = set()
    for step in re.split(r"[;\n]|(?<=\.)\s+", item["oracle"]):
        expectation = re.match(r"\s*(?:and\s+|then\s+)?(?:assert|confirm|expect|verify)\s+(.+)", step, re.I)
        if not expectation or re.search(r"\b(?:if|whether|unless|should|would|false|not true)\b", expectation[1], re.I):
            continue
        for register, field in ORACLE_REGISTER_CHANGE.findall(expectation[1]):
            if register in registers:
                conflicts.add(" ".join(filter(None, (register, field))))
    return [f"SWE3_USPEC_ORACLE_CHANGE_CONTRADICTION:{target}:observe its pre-call value unchanged as required "
            "by the same specification. Keep the error-path setup and expected outcomes consistent."
            for target in sorted(conflicts)]


def unsupported_pointer_obligation_issues(item):
    """Keep an invocation documented as undefined outside the normative contract."""
    statement = ears.match(item.get("statement", ""))
    if not statement or statement[0] not in {"UNWANTED", "EVENT", "COMPLEX"}:
        return []
    clauses = statement[1]
    precondition = clauses.string[:clauses.start("system")]
    if not re.search(r"\b(?:is|equals)\s+(?:unsupported\s+or\s+)?NULL\b", precondition, re.I):
        return []
    response, oracle = clauses["response"], item.get("oracle", "")
    invocation = re.match(
        r"(?:dereference\b|pass\s+(?:a\s+)?NULL\b|perform\s+(?:an?\s+)?(?:unchecked|unvalidated)\s+dereference\b)",
        response, re.I,
    )
    if not invocation:
        return []
    undefined = re.search(r"\bundefined behaviou?r\b", oracle, re.I)
    invalid_read = (re.search(r"\bdereferences?\s+invalid memory\b", oracle, re.I)
                    and re.search(r"\bwithout returning\s+(?:an?\s+)?defined\b", response, re.I))
    if not (undefined or invalid_read):
        return []
    return ["SWE3_USPEC_UNDEFINED_POINTER_OBLIGATION:the same oracle describes the required null-pointer "
            "invocation as undefined. State the supported caller precondition and record the undefined invocation "
            "as a design limitation outside the normative obligation."]


def preservation_precondition_issues(operation, item, code):
    """Keep a fixed after-state claim consistent with its cited pre-call state and skipped write."""
    if not code or not code.get("path") or code.get("locator", "").partition(":")[0] != operation:
        return []
    response = ears.match(item["statement"])
    authority = item.get("authority", "")
    required = re.search(r"\b(?i:requires? (?:a |an )?)(?P<value>clear|set)\s+(?P<field>[A-Z][A-Z0-9_]+)\s+"
                         r"(?i:at entry|before the call)\b", authority)
    if (not response or not required or not re.search(r"\bskips?\b[^.\n;]*\bwrite\b", authority, re.I)
            or not cites_owning_operation(authority, operation, code)):
        return []
    clauses = response[1]
    effect = clauses["response"]
    field, initial = required["field"], required["value"]
    expected = r"clear(?:ed)?" if initial == "clear" else r"set"
    if field not in C_IDENTIFIER.findall(effect) or not re.search(rf"\b(?:leave|keep)\b[^.\n;]*\b{expected}\b", effect, re.I):
        return []
    name = re.escape(field)
    position = r"(?:at entry|before (?:the )?call|pre[- ]call)"
    initial_value = rf"\b(?:{expected}\s+{name}|{name}\b[^.\n;]{{0,40}}\b(?:is|to)\s+{expected})\s+{position}\b"
    condition = clauses.string[:clauses.start("system")]
    if re.search(initial_value, condition, re.I) and re.search(initial_value, item["oracle"], re.I):
        return []
    return [f"SWE3_USPEC_PRESERVATION_PRECONDITION:{field}:the cited branch skips the write. Either specify that the call "
            f"preserves the pre-call value, or state and set up the documented {initial} entry state before expecting it afterwards."]


def event_isolation_condition_issues(bundle, op, item):
    """Keep a single-event test setup outside a refinement that must cover each pending event."""
    statement = ears.match(item["statement"])
    if not statement or not EVENT_ISOLATION_CONDITION.search(statement[1].string[:statement[1].start("system")]):
        return []
    requirements = bundle.get("requirements", {})
    parents = {parent: requirements[parent] for parent in item.get("requirements", ())
               if parent in requirements and op in requirements[parent].get("operations", ())}
    for requirement in parents.values():
        scope = f"{requirement.get('statement', '')}\n{requirement.get('precondition') or ''}"
        if EVENT_ISOLATION_CONDITION.search(scope) or SINGLE_EVENT_SCOPE.search(scope):
            return []
    return [f"SWE3_USPEC_EVENT_TEST_ISOLATION:{parent}:the approved parent applies to each enabled and pending event. "
            "Keep the actual event guard in the statement and put single-event test setup in the oracle."
            for parent, requirement in parents.items() if EACH_PENDING_EVENT.search(requirement.get("statement", ""))]


def bound_event_isolation_statement(bundle, op, item, issues):
    """Remove a test-only conjunct when the existing oracle already specifies isolation."""
    if not issues or issues != event_isolation_condition_issues(bundle, op, item):
        return None
    oracle = item["oracle"]
    if not (EVENT_ISOLATION_CONDITION.search(oracle) or EVENT_ISOLATION_ORACLE.search(oracle)):
        return None
    clauses = ears.match(item["statement"])[1]
    prefix = clauses.string[:clauses.start("system")]
    suffix = r"(?=\s*,\s*(?:then\s+)?the\s*$)"
    revised, count = re.subn(r"(?:,\s*|\s+)and\s+" + EVENT_ISOLATION_CONDITION.pattern + suffix, "", prefix, flags=re.I)
    if count != 1:
        return None
    statement = item["statement"].replace(prefix, revised, 1)
    return statement if ears.match(statement) else None


def build_variant_response_issues(item):
    statement = ears.match(item["statement"])
    if not statement:
        return []
    clauses = statement[1]
    if not BUILD_DEFINITION_CONDITION.search(clauses.string[:clauses.start("system")]):
        return []
    arms = ALTERNATIVE_BUILD_RESPONSES.search(clauses["response"])
    if arms and arms[1] != arms[2]:
        return [f"SWE3_USPEC_BUILD_VARIANTS:separate the responses for build variants {arms[1]} and {arms[2]}. "
                "State each applicable build selection in its own condition and give that response its own oracle."]
    return []


def bind_draft_uspec_identifiers(draft, bindings):
    corrected = {**draft, "items": [
        {field: C_IDENTIFIER.sub(lambda token: bindings.get(token[0], token[0]), value)
         if field in {"condition", "response", "oracle"} else value
         for field, value in row.items()} for row in draft["items"]
    ]}
    return corrected if corrected != draft else None


def bound_amendment_identifier_case(code, draft, issues):
    """Keep authored clauses when the only missing evidence is exact delivered symbol casing."""
    if not code or not draft.get("items") or not issues:
        return None
    symbols = set(C_IDENTIFIER.findall(strip_comments(code["text"])))
    bindings = {}
    for issue in issues:
        match = re.fullmatch(r"SWE3_VENDOR_IDENTIFIER:([A-Za-z_]\w*):use the exact delivered identifier ([A-Za-z_]\w*)", issue)
        if not match:
            return None
        alias, exact = match.groups()
        if alias.casefold() != exact.casefold() or alias in symbols or exact not in symbols:
            return None
        if bindings.setdefault(alias, exact) != exact:
            return None
    return bind_draft_uspec_identifiers(draft, bindings)


def bound_amendment_source_aliases(operation, code, draft, issues):
    """Reuse exact delivered callback guard and null-member assignment evidence in an amendment."""
    rows = draft.get("items", ())
    if not code or code.get("locator", "").partition(":")[0] != operation or len(rows) != 1 or not issues:
        return None
    row, = rows
    aliases = set()
    for issue in issues:
        match = re.fullmatch(r"SWE3_VENDOR_IDENTIFIER:([A-Za-z_]\w*):use the exact sealed C or architecture identifier", issue)
        if not match:
            return None
        aliases.add(match[1])
    source = strip_comments(code["text"])
    delivered = {symbol for excerpt in (code, *code.get("support", ()))
                 for symbol in C_IDENTIFIER.findall(strip_comments(excerpt["text"]))}
    if aliases & delivered:
        return None
    def exact_guard(selector):
        name = re.escape(selector)
        expression = rf"(?:{name}[ \t]*==[ \t]*1|\([ \t]*{name}[ \t]*==[ \t]*1[ \t]*\))"
        pattern = rf"(?m)^[ \t]*#[ \t]*if[ \t]+{expression}[ \t]*$"
        return pattern if len(re.findall(pattern, source)) == 1 else None

    def positive_guard(condition, spelling):
        # A macro can be defined as zero. Only the exact enabled predicate establishes this branch.
        name = re.escape(spelling)
        return (C_IDENTIFIER.findall(condition).count(spelling) == 1
                and not re.search(r"\bor\b|\|\||\bunless\b", condition, re.I)
                and re.search(rf"(?:^|\b(?:where|if|and)\s+|,\s*){name}\s*"
                              r"(?:==\s*1|is\s+defined\s+as\s+1)\b(?:$|\s+and\b|,)",
                              condition) is not None)

    def oracle_guard(spelling):
        if spelling not in C_IDENTIFIER.findall(row["oracle"]):
            return True
        name = re.escape(spelling)
        return (C_IDENTIFIER.findall(row["oracle"]).count(spelling) == 1
                and not re.search(r"\bor\b|\|\||\bunless\b|\bnot\b", row["oracle"], re.I)
                and re.match(rf"In a build with {name}\s*(?:==\s*1|is\s+defined\s+as\s+1)"
                             r"\s+(?:assert|observe|call|invoke)\b", row["oracle"]) is not None)

    bindings = {alias: exact for alias, exact in operation_macro_bindings(source, issues).items()
                if (re.fullmatch(r"USE_(?:HAL|LL)_[A-Z0-9_]+_REGISTER_CALLBACKS", exact)
                    and exact_guard(exact) and positive_guard(row["condition"], alias)
                    and alias not in C_IDENTIFIER.findall(row["response"]) and oracle_guard(alias))}
    if remaining := aliases - bindings.keys():
        names = platform_hook_names(operation)
        if not names:
            return None
        selector, symbol, alias = names
        if remaining != {alias}:
            return None
        guard = exact_guard(selector)
        branch = re.search(guard + r"\n([^#]*)^[ \t]*#else\b", source) if guard else None
        if not branch:
            return None
        assignments = re.findall(
            rf"\bif\s*\(\s*([A-Za-z_]\w*)->([A-Za-z_]\w*Callback)\s*==\s*NULL\s*\)\s*\{{\s*"
            rf"\1->\2\s*=\s*{re.escape(symbol)}\s*;\s*\}}\s*\1->\2\s*\(\s*\1\s*\)\s*;",
            branch[1],
        )
        if len(assignments) != 1:
            return None
        handle, member = assignments[0]
        field = f"{handle}->{member}"
        condition = C_IDENTIFIER.sub(lambda token: bindings.get(token[0], token[0]), row["condition"])
        oracle = C_IDENTIFIER.sub(lambda token: bindings.get(token[0], token[0]), row["oracle"])
        if (not positive_guard(condition, selector)
                or not re.search(rf"\band\s+{re.escape(field)}\s+is\s+NULL\s*\.?$", condition)
                or not re.fullmatch(rf"assign\s+(?:the\s+weak\s+default\s+)?{re.escape(alias)}\s+to\s+"
                                    rf"{re.escape(field)}(?:\s+before\s+invoking\s+it)?\.?", row["response"].strip())
                or not re.fullmatch(rf"In a build with {re.escape(selector)}\s*==\s*1\s+assert that "
                                    rf"{re.escape(field)}\s+becomes\s+{re.escape(alias)}"
                                    rf"(?:\s+and that {re.escape(alias)}\s*\(\s*{re.escape(handle)}\s*\)\s+runs)?\.?",
                                    oracle.strip())
                or alias in C_IDENTIFIER.findall(row["condition"])):
            return None
        bindings[alias] = symbol
    editable = {"condition", "response", "oracle"}
    used = {name for field in editable for name in C_IDENTIFIER.findall(row[field])}
    protected = {name for field, value in row.items() if field not in editable
                 for name in C_IDENTIFIER.findall(json.dumps(value))}
    if set(bindings) != aliases or not aliases <= used or aliases & protected:
        return None
    return bind_draft_uspec_identifiers(draft, bindings)


def bound_amendment_clause_join(operation, code, draft, issues):
    """Repair the punctuation of a complex EARS amendment while preserving its predicates."""
    if not draft.get("items") or not issues or any(not issue.startswith("SWE3_USPEC_FORM:complex:") for issue in issues):
        return None
    rows = []
    for row in draft["items"]:
        revised = row
        try:
            spec_item(operation, row)
        except ValueError as exc:
            if not str(exc).startswith("SWE3_USPEC_FORM:complex:"):
                return None
            join = compound_condition_fields(row, None)
            if not join:
                return None
            revised = {**row, **join}
            if code and code["locator"].partition(":")[0] == operation:
                alias = f"inputs/{code['path']}"
                authority = f"{alias}#{code['locator']}"
                oracle_refs = [ref for ref in C_SYMBOL_REFERENCE.finditer(row["oracle"])
                               if ref["file"] == alias and ref["marked"] == operation]
                cites = [ref for ref in C_LOCATOR.finditer(row["authority"]) if ref[0] == authority]
                if len(cites) == len(oracle_refs) == 1:
                    for field, cite in (("authority", cites[0]), ("oracle", oracle_refs[0])):
                        value = row[field]
                        revised[field] = value[:cite.start()] + code["path"] + value[cite.start() + len(alias):]
        rows.append(revised)
    return {**draft, "items": rows} if rows != draft["items"] else None


def bound_amendment_invocation_event(operation, code, draft, issues):
    """Keep an explicit invocation condition and give it the EARS event form."""
    if not draft.get("items") or not issues or any(not issue.startswith("SWE3_USPEC_CONDITION:") for issue in issues):
        return None
    rows = []
    locator = re.fullmatch(r"([A-Za-z_]\w*):(L\d+-L\d+)", code["locator"]) if code else None
    for row in draft["items"]:
        if row["form"] != "unconditional" or not row["condition"].strip():
            rows.append(row)
            continue
        if not re.match(r"^\s*the operation (?:runs on|is (?:called|invoked))\b", row["condition"], re.I):
            return None
        revised = {**row, "form": "when"}
        if locator and locator[1] == operation:
            path = code["path"]
            malformed = re.compile(
                rf"(?<![\w./-]){re.escape(path)}#[A-Za-z_]\w*(?: [A-Za-z_]\w*)+:{locator[2]}"
                r"(?=\s*\(\s*sha[- ]?256\s*[:=]?\s*(?P<digest>[0-9a-f]{12,64})\s*\))", re.I,
            )
            cites = list(malformed.finditer(row["authority"]))
            if len(cites) == 1 and sha256_bytes(code["text"].encode()).startswith(cites[0]["digest"].lower()):
                cite, = cites
                revised["authority"] = row["authority"][:cite.start()] + f"{path}#{locator[0]}" + row["authority"][cite.end():]
        rows.append(revised)
    return {**draft, "items": rows} if rows != draft["items"] else None


def bound_register_oracle_operation_case(bundle, operation, code, draft, issues):
    """Keep the corrected register oracle and bind case aliases to delivered operations."""
    oracle = draft.get("oracle")
    if not code or not oracle or len(issues) != 2:
        return None
    own = source_identifier_case_issues(oracle, {operation}, {operation}, "SWE3_USPEC_ORACLE_SYMBOL_CASE")
    if not own or sorted(issues) != sorted(own + c_symbol_reference_issues(oracle, code, "SWE3_USPEC_ORACLE_REFERENCE")):
        return None
    cited = list(C_SYMBOL_REFERENCE.finditer(oracle))
    own_alias = own[0].split(":", 2)[1]
    if (len(own) != 1
            or not any(ref["marked"] == own_alias and matches_c_file(Path(code["path"]), ref["file"]) for ref in cited)):
        return None
    known = {operation, *bundle.get("functions", {})}
    aliases = source_identifier_case_issues(oracle, known, known, "SWE3_USPEC_ORACLE_SYMBOL_CASE")
    fixed = {issue.split(":", 2)[1]: issue.rsplit(" ", 1)[1] for issue in aliases}
    return {**draft, "oracle": C_IDENTIFIER.sub(lambda token: fixed.get(token[0], token[0]), oracle)}


def bound_paired_operation_case(bundle, operation, code, draft, issues):
    """Keep the corrected authority and oracle when both cite the same mis-cased operation."""
    if not code or set(draft) != {"authority", "oracle"} or len(issues) not in (2, 3):
        return None
    own = source_identifier_case_issues(draft["oracle"], {operation}, {operation}, "SWE3_USPEC_ORACLE_SYMBOL_CASE")
    if len(own) != 1:
        return None
    oracle_issues = own + c_symbol_reference_issues(draft["oracle"], code, "SWE3_USPEC_ORACLE_REFERENCE")
    auth = [issue for issue in authority_issues(draft, code) if issue in issues]
    if sorted(issues) != sorted(oracle_issues + auth):
        return None
    alias = own[0].split(":", 2)[1]
    bound = bound_register_oracle_operation_case(bundle, operation, code, draft, oracle_issues)
    loc = re.fullmatch(r"([A-Za-z_]\w*):L(\d+)-L(\d+)", code["locator"])
    references = [ref for ref in C_LOCATOR.finditer(draft["authority"]) if ref["symbol"] == alias]
    if not bound or not loc or len(references) != 1:
        return None
    reference, = references
    if (loc[1] != operation or (reference["start"], reference["end"]) != loc.group(2, 3)
            or not matches_c_file(Path(code["path"]), reference["file"])):
        return None
    bound["authority"] = re.sub(rf"\b{re.escape(alias)}\b", operation, draft["authority"])
    remaining = vendor_identifier_issues(bundle, operation, bound["oracle"])
    if not remaining:
        return bound
    if len(remaining) != 1:
        return None
    missing = re.fullmatch(r"SWE3_VENDOR_IDENTIFIER:(__[A-Z][A-Z0-9_]+):use the exact sealed C or architecture identifier",
                           remaining[0])
    if not missing:
        return None
    calls = set(re.findall(r"\b(__[A-Z][A-Z0-9_]+)\s*\(", strip_comments(code["text"])))
    possible = {name for name in calls if any(name[:i] + name[i + 1:] == missing[1] for i in range(len(name)))}
    if len(possible) != 1:
        return None
    exact, = possible
    bound["oracle"] = re.sub(rf"\b{re.escape(missing[1])}\b", exact, bound["oracle"])
    return bound


def bound_unranged_operation_authority(bundle, operation, code, draft, issues):
    """Resolve an owning-function citation whose bare identifier lost a separator."""
    if not code or not (authority := draft.get("authority")) or len(issues) != 1:
        return None
    location = re.fullmatch(r"([A-Za-z_]\w*):L\d+-L\d+", code["locator"])
    cited = C_SYMBOL_REFERENCE.fullmatch(authority.strip())
    if not location or location[1] != operation or not cited or not cited["marked"]:
        return None
    alias = cited["marked"]
    path = Path(code["path"])
    if (alias == operation or cited["file"] not in {path.name, path.as_posix()}
            or issues != c_symbol_reference_issues(authority, code, "SWE3_USPEC_AUTHORITY_UNRESOLVED")):
        return None
    if not unambiguous_operation_spelling(bundle, operation, code, alias):
        return None
    return f"{path.as_posix()}#{location[0]}"


def unambiguous_operation_spelling(bundle, operation, code, alias):
    def normalized(name):
        return re.sub(r"[_ \t]", "", name).casefold()

    symbols = {operation, *bundle.get("functions", {})}
    symbols.update(source["locator"].partition(":")[0] for source in code.get("support", ()))
    return {symbol for symbol in symbols if normalized(symbol) == normalized(alias)} == {operation}


def bound_split_operation_authority(bundle, operation, code, draft, issues):
    """Restore a split owning identifier when its file and exact excerpt range agree."""
    if not code or not (authority := draft.get("authority")) or len(issues) != 1:
        return None
    location = re.fullmatch(r"([A-Za-z_]\w*):L(\d+)-L(\d+)", code["locator"])
    if not location or location[1] != operation:
        return None
    path = Path(code["path"])
    files = f"(?:{re.escape(path.as_posix())}|{re.escape(path.name)})"
    matches = list(re.finditer(
        rf"(?<![\w/.-]){files}#(?P<alias>[A-Za-z_]\w*(?:[ \t]+[A-Za-z_]\w*)+):L{location[2]}-L{location[3]}\b",
        authority,
    ))
    if len(matches) != 1 or issues != c_symbol_reference_issues(authority, code, "SWE3_USPEC_AUTHORITY_UNRESOLVED"):
        return None
    reference, = matches
    if not unambiguous_operation_spelling(bundle, operation, code, reference["alias"]):
        return None
    return authority[:reference.start()] + f"{path.as_posix()}#{location[0]}" + authority[reference.end():]


def bound_ranged_operation_authority(bundle, operation, code, draft, issues):
    """Keep the original cited lines when one damaged operation identifier resolves uniquely."""
    if not code or not (authority := draft.get("authority")) or len(issues) != 1 or issues != authority_issues(draft, code):
        return None
    path = Path(code["path"])
    references = [
        cite for cite in C_LOCATOR.finditer(authority)
        if cite["symbol"] and cite["symbol"] != operation and cite["file"] in {path.name, path.as_posix()}
        and unambiguous_operation_spelling(bundle, operation, code, cite["symbol"])
    ]
    if len(references) != 1:
        return None
    reference, = references
    last = f"-L{reference['end']}" if reference["end"] else ""
    exact = f"{path.as_posix()}#{operation}:L{reference['start']}{last}"
    owning_locations = [span for span in c_excerpt_locations(code) if span[:2] == (path, operation)]
    restored = C_LOCATOR.fullmatch(exact)
    if not restored or not resolves_c_locator(restored, owning_locations):
        return None
    result = authority[:reference.start()] + exact + authority[reference.end():]
    return result if not authority_issues({"authority": result}, code) else None


def bound_ranged_authority_case(operation, code, draft, issues, *, bundle=None):
    """Restore an owning identifier's case or an unambiguous lost separator in an exact authority locator."""
    if not code or not (authority := draft.get("authority")) or len(issues) != 1:
        return None
    location = re.fullmatch(r"([A-Za-z_]\w*):L(\d+)-L(\d+)", code["locator"])
    cited = C_LOCATOR.fullmatch(authority.strip())
    if not location or location[1] != operation or not cited or not cited["symbol"]:
        return None
    alias = cited["symbol"]
    path = Path(code["path"])
    same_spelling = alias.casefold() == operation.casefold()
    unique_separator_correction = bundle is not None and unambiguous_operation_spelling(bundle, operation, code, alias)
    if (alias == operation or not (same_spelling or unique_separator_correction)
            or cited["file"] not in {path.name, path.as_posix()} or (cited["start"], cited["end"]) != location.group(2, 3)
            or any(source["locator"].partition(":")[0] == alias for source in code.get("support", ()))
            or issues != authority_issues(draft, code)):
        return None
    return {**draft, "authority": f"{path.as_posix()}#{location[0]}"}


def bound_oracle_operation_separator(operation, code, draft, issues):
    """Restore the owning C identifier when an oracle's locator splits it with a dot."""
    if not code or not draft.get("oracle") or len(issues) != 1 or code["locator"].partition(":")[0] != operation:
        return None
    issue = re.fullmatch(r"SWE3_VENDOR_IDENTIFIER:([A-Za-z_]\w*):use the exact sealed C or architecture identifier", issues[0])
    if not issue or not operation.startswith(issue[1] + "_"):
        return None
    alias = issue[1] + "." + operation[len(issue[1]) + 1:]
    oracle = draft["oracle"]
    location = re.search(r"\blocator\s*:\s*(?P<citation>[^\n]+)$", oracle, re.I)
    if not location or not re.search(rf"(?<![\w.-]){re.escape(Path(code['path']).name)}\b", location["citation"]):
        return None
    spelled = rf"(?<![\w.]){re.escape(alias)}(?!\w|\.\w)"
    if len(re.findall(spelled, oracle)) != 1 or not re.search(spelled, location["citation"]):
        return None
    return {**draft, "oracle": re.sub(spelled, operation, oracle, count=1)}


def bound_guarded_clear_oracle(operation, code, original, draft, issues):
    """Rebuild an unresolved clear oracle from one exact, invoked macro and its zero guards."""
    if (not code or code["locator"].partition(":")[0] != operation or not draft.get("oracle") or not issues
            or any(not issue.startswith("SWE3_USPEC_ORACLE_REFERENCE:") for issue in issues)):
        return None
    operation_source = strip_comments(code["text"])
    attempted_symbols = set(C_IDENTIFIER.findall(draft["oracle"]))
    declared_symbols = set(C_IDENTIFIER.findall(original["response"]))
    choices = []
    target = r"\((?P=arg)\)(?:->[A-Za-z_]\w*)+"
    guard = rf"if\(\({target}&([A-Za-z_]\w*)\)==0[uUlL]*\)\{{"
    clear = rf"{target}&=~\(([A-Za-z_]\w*)\);"
    for helper in code.get("support", []):
        name = helper["locator"].partition(":")[0]
        if name not in declared_symbols or len(re.findall(rf"\b{re.escape(name)}\s*\(", operation_source)) != 1:
            continue
        macro = re.sub(r"\s+|\\\n", "", strip_comments(helper["text"]))
        prefix = rf"#define{re.escape(name)}\((?P<arg>[A-Za-z_]\w*)\)do\{{"
        if match := re.fullmatch(prefix + guard + guard + clear + r"\}\}\}while\(0\)", macro):
            _, first, second, result = match.groups()
            suffix = result.partition("_")[2].split("_")
            spelling = r"[\s_]+".join(map(re.escape, suffix))
            declared_clear = re.search(r"\bclear\b", original["response"], re.I) and (
                result in declared_symbols or (len(suffix) > 1 and re.search(rf"\b{spelling}\b", original["response"]))
            )
            if first != second and result in attempted_symbols and declared_clear:
                choices.append((helper, name, first, second, result))
    if len(choices) != 1:
        return None
    helper, name, first, second, result = choices[0]
    return {"oracle": f"Under the specification's call condition, reach {name} with {first} and {second} clear. "
                      f"Observe that {result} is 0 after the helper call. Locator: delivered "
                      f"{code['path']}#{code['locator']} and delivered {helper['path']}#{helper['locator']}."}


def bound_variant_retry(original, code, draft, issues):
    """Repair exact C symbol bindings in a two-variant draft without changing its test intent."""
    rows = draft.get("items", ())
    form = ears.match(original["statement"])
    if not code or len(rows) != 2 or not issues or not form:
        return None
    statement = form[1]
    flags = re.findall(r"\bbuild\s+defines\s+`?(USE_HAL_[A-Z0-9_]+_REGISTER_CALLBACKS)\b",
                       statement.string[:statement.start("system")], flags=re.I)
    source = strip_comments(code["text"])
    selectors = re.findall(r"(?m)^\s*#if\s*\(\s*(USE_HAL_[A-Z0-9_]+_REGISTER_CALLBACKS)\s*==\s*1\s*\)\s*$", source)
    if len(flags) != 1 or selectors != flags:
        return None
    selector, = selectors
    driver = selector.removeprefix("USE_HAL_")
    symbols = set(C_IDENTIFIER.findall(source))
    bindings = {}
    for issue in issues:
        kind, _, detail = issue.partition(":")
        alias, _, guidance = detail.partition(":")
        if kind != "SWE3_VENDOR_IDENTIFIER" or alias in symbols or not C_IDENTIFIER.fullmatch(alias):
            return None
        exact = guidance.removeprefix("use the exact delivered identifier ")
        if exact in symbols and alias.casefold() == exact.casefold():
            replacement = exact
        elif (re.fullmatch(r"USE_[A-Z0-9_]+_" + re.escape(driver), alias)
              and any(alias in C_IDENTIFIER.findall(row["condition"]) for row in rows)):
            replacement = selector
        else:
            return None
        if bindings.setdefault(alias, replacement) != replacement:
            return None
    return bind_draft_uspec_identifiers(draft, bindings)


def specification_behavior_issues(bundle, op, item, operation_code):
    masks = specification_mask_issues(item, operation_code)
    mask_names = {issue.split(":", 2)[1] for issue in masks}
    oracle = c_symbol_reference_issues(item["oracle"], operation_code, "SWE3_USPEC_ORACLE_REFERENCE")
    oracle.extend(f"SWE3_USPEC_ORACLE_REFERENCE:{flag}:the build flag is incomplete. "
                  "Use the exact identifier from the approved build configuration."
                  for flag in dict.fromkeys(INCOMPLETE_ORACLE_BUILD_FLAG.findall(item["oracle"])))
    oracle.extend(vector_position_issues(item["oracle"], bundle.get("authorities", ())))
    if operation_code:
        oracle.extend(oracle_source_range_issues(item, operation_code))
        oracle.extend(register_map_access_issues(bundle, op, item, operation_code))
        if binding := bound_truncated_oracle_operation(bundle, op, item, operation_code):
            alias = binding[1]
            oracle.append(f"SWE3_USPEC_ORACLE_INVOCATION_ALIAS:{alias}:use the exact delivered identifier {op} in the invocation")
    oracle.extend(direct_bit_specification_issues(bundle, op, item))
    oracle.extend(f"SWE3_USPEC_REGISTER_CLEAR_MASK:{claim['register']}:{claim['written_mask']} conflicts with "
                  f"{claim['expected_mask']} from the manual and delivered mask definitions. "
                  "Bind the oracle to the observed write or to a supported branch outcome."
                  for claim in register_clear_claims(bundle, op, item) if not claim["correct"])
    oracle.extend(f"SWE3_USPEC_REGISTER_FIELD_MASK:{claim['symbol']}:{claim['written_mask']} conflicts with "
                  f"{claim['expected_mask']} from the manual and delivered field definition."
                  for claim in register_field_oracles(bundle, operation_code, item) if not claim["correct"])
    if "_" in op:
        oracle.extend(source_identifier_case_issues(item["oracle"], {op}, {op, *bundle.get("functions", {})},
                                                    "SWE3_USPEC_ORACLE_SYMBOL_CASE"))
    names = vendor_identifier_issues(bundle, op, (item["statement"], "" if oracle else item["oracle"]))
    if operation_code:
        cited = item["statement"] + "\n" + item["oracle"]
        reported = {issue.split(":", 2)[1] for issue in names}
        names.extend(issue for issue in source_constant_case_issues(operation_code, cited)
                     if issue.split(":", 2)[1] not in reported)
        reported.update(issue.split(":", 2)[1] for issue in names)
        names.extend(issue for issue in invocation_case_issues(bundle, op, operation_code, cited, "SWE3_VENDOR_IDENTIFIER")
                     if issue.split(":", 2)[1] not in reported)
        reported = {issue.split(":", 2)[1] for issue in names}
        names.extend(f"SWE3_VENDOR_IDENTIFIER:{alias}:use the exact delivered identifier {symbol}"
                     for alias, symbol in callback_identifier_bindings(operation_code, cited).items()
                     if alias.casefold() == symbol.casefold() and alias not in reported)
        if binding := bound_operation_trigger(bundle, op, item, operation_code):
            alias = binding[1]
            names = [issue for issue in names if issue.split(":", 2)[1] != alias]
            names.append(f"SWE3_VENDOR_IDENTIFIER:{alias}:use the exact delivered identifier {op}")
        if callees := bound_called_return_names(bundle, op, item, operation_code):
            names = [issue for issue in names if issue.split(":", 2)[1] not in callees]
            names.extend(f"SWE3_VENDOR_IDENTIFIER:{alias}:use the exact delivered identifier {callee}"
                         for alias, callee in sorted(callees.items()))
    behavior = (repeated_call_effect_issues(item["statement"])
                + preserved_register_oracle_issues(item)
                + preservation_precondition_issues(op, item, operation_code)
                + unsupported_pointer_obligation_issues(item)
                + event_isolation_condition_issues(bundle, op, item)
                + build_variant_response_issues(item)
                + assertion_build_scope_issues(bundle, item, operation_code)
                + assertion_return_issues(bundle, item, operation_code)
                + assertion_predicate_return_issues(item, operation_code)
                + precondition_status_issues(bundle, op, item)
                + outside_parameter_set_issues(bundle, op, item)
                + counter_direction_issues(bundle, op, item)
                + register_scope_issues(bundle, op, item)
                + oracle_instance_issues(bundle, op, item)
                + direct_pointer_outcome_issues(bundle, op, item["statement"], item["oracle"]))
    if operation_code:
        behavior.extend(uspec_return_claim_issues(operation_code["text"], item, bundle=bundle, operation=op))
        behavior.extend(assertion_predicate_bound_issues(operation_code, item))
        behavior.extend(indexed_call_issues(operation_code, cited))
        behavior.extend(register_switch_scope_issues(bundle, op, item, operation_code))
    if weak_callback_claim(bundle, op, item):
        behavior.append("SWE3_USPEC_WEAK_CALLBACK_EFFECT:the sealed weak body does not dispatch any callback. "
                        "Specify the delivered body and leave dispatch by its caller or an override outside this obligation.")
    return masks + oracle + behavior + [
        issue for issue in names if issue.split(":", 2)[1] not in mask_names
    ]


@lru_cache(maxsize=8)
def documented_registers(source, path, digest, heading_pattern):
    raw = input_file(source, path).read_bytes()
    if sha256_bytes(raw) != digest:
        raise ValueError(f"SWE3_HARDWARE_AUTHORITY_CHANGED:{path}")
    return frozenset(re.findall(heading_pattern, raw.decode("utf-8")))


def register_scope(bundle, op, rule):
    if not rule or not op.startswith(tuple(rule["operation_prefixes"])):
        return frozenset()
    digest = bundle.get("files", {}).get(rule["manual"])
    if not digest or "source" not in bundle:
        return frozenset()
    return documented_registers(bundle["source"], rule["manual"], digest, rule["heading_pattern"])


def register_scope_issues(bundle, op, item):
    rule = swe3_module.rules(bundle).get("register_scope")
    if not rule:
        return []
    stem = re.escape(rule["register_stem"])
    # A standalone exclusion in an oracle citation states the register boundary.
    oracle = re.sub(rf"\(\s*no\s+{stem}\d+\s*\)", "", item["oracle"], flags=re.IGNORECASE)
    mentions = re.findall(rule["mention_pattern"], item["statement"] + "\n" + oracle)
    registers = register_scope(bundle, op, rule) if mentions else frozenset()
    references = {f"{rule['register_stem']}{part}" for first, last in mentions for part in (first, last) if part}
    unsupported = sorted(references - registers)
    if not registers or not unsupported:
        return []
    return [f"SWE3_USPEC_REGISTER_SCOPE:{','.join(unsupported)}:{rule['authority_label']} "
            f"specify {' and '.join(sorted(registers))}."]


def register_scope_fields(bundle, op, row, code=None):
    """Identify the authored fields that contain registers outside the selected hardware scope."""
    fields = {}
    for field in ("condition", "response", "oracle"):
        evidence = {"statement": "", "oracle": ""}
        evidence["oracle" if field == "oracle" else "statement"] = row[field]
        if register_scope_issues(bundle, op, evidence) or register_map_access_issues(bundle, op, evidence, code):
            fields[field] = T
    return fields


@lru_cache(maxsize=8)
def scoped_register_inventory(source, path, digest, section, peripheral):
    raw = input_file(source, path).read_bytes()
    if sha256_bytes(raw) != digest:
        raise ValueError(f"SWE3_HARDWARE_AUTHORITY_CHANGED:{path}")
    text = raw.decode("utf-8")
    headings = list(re.finditer(r"(?m)^#{2,6}\s+(?P<scope>\d+(?:\.\d+)+)\s+(?P<title>[^\n]+)$", text))
    register = rf"\b{re.escape(peripheral)}[xX]?_([A-Z][A-Z0-9]*)\b"
    children = [heading for heading in headings if heading["scope"].startswith(section + ".")]
    maps = [heading for heading in children if re.search(r"\bregister map\b", heading["title"], re.I)]
    if len(maps) != 1:
        return frozenset()
    table, = maps
    following = next((heading.start() for heading in headings if heading.start() > table.start()), len(text))
    description = text[table.end():following]
    if (not re.search(r"Offset[ \t]+Register name", description, re.I)
            or not re.search(r"register map and reset values", description, re.I)):
        return frozenset()
    mapped = frozenset(re.findall(register, description))
    defined = frozenset(name for heading in children if heading != table for name in re.findall(register, heading["title"]))
    return mapped if defined and mapped == defined else frozenset()


def register_map_access_issues(bundle, op, item, code):
    """Reject explicit register accesses contradicted by a complete scoped register map."""
    rule = swe3_module.rules(bundle).get("register_scope")
    peripheral = re.match(r"(?:HAL|LL)_([A-Z0-9]+)_", op)
    if not rule or not peripheral or not code or not op.startswith(tuple(rule["operation_prefixes"])):
        return []
    digest = bundle.get("files", {}).get(rule["manual"])
    section = rule.get("section")
    if not digest or not section or "source" not in bundle:
        return []
    members = {member for source in (code, *code.get("support", [])) for member in
               re.findall(r"\bInstance\s*->\s*([A-Z][A-Z0-9]*)\b", strip_comments(source["text"]))}
    text = item["statement"] + "\n" + item["oracle"]
    prefix = rf"{re.escape(peripheral[1])}[xX]?_"
    verbs = r"read|write|set|clear|keep|program|access"
    access = re.compile(rf"\b(?i:{verbs})\s+(?:(?i:the|register|bit)\s+)?"
                        rf"(?:{prefix})?([A-Z][A-Z0-9_]*)\b")
    negated = re.compile(rf"\b(?:no|never|not|without|doesn't|don't)\s+(?:(?:{verbs})\s+(?:or|nor)\s+)?$", re.I)
    referenced = set()
    for match in access.finditer(text):
        preceding = text[max(0, match.start() - 24):match.start()]
        if negated.search(preceding):
            continue
        name = match[1].partition("_")[0]
        if name in members:
            referenced.add(name)
    if not referenced:
        return []
    mapped = scoped_register_inventory(bundle["source"], rule["manual"], digest, section, peripheral[1])
    if not mapped:
        return []
    return [f"SWE3_USPEC_REGISTER_MAP_ACCESS:{register}:{rule['authority_label']} excludes this register. "
            "Verify the delivered behavior without setting or reading this register on the approved instances."
            for register in sorted(referenced - mapped)]


def explicit_switch_range(condition, selector, cases):
    """Resolve a positive range of named options against one delivered switch."""
    selection = re.search(
        rf"(?i:\b(?:if|when|while|and)\s+(?:the\s+)?|(?<!not )(?<!never )\bcalled\s+with\s+)"
        rf"{selector}\s+(?:is\s+)?"
        r"(?P<first>(?P<stem>[A-Z][A-Z0-9_]*_)(?P<low>[0-9]+))"
        r"\s*(?:\.{2,3}|[-–—])\s*(?P<last>(?P=stem)(?P<high>[0-9]+))\b",
        condition,
    )
    if not selection or not {selection["first"], selection["last"]} <= cases:
        return set()
    low, high = int(selection["low"]), int(selection["high"])
    suffix = re.compile(re.escape(selection["stem"]) + r"([0-9]+)")
    return {case for case in cases if (index := suffix.fullmatch(case)) and low <= int(index[1]) <= high}


def register_switch_scope_issues(bundle, op, item, code):
    """Bind explicitly supported selector values to the registers used by their delivered switch branches."""
    statement = ears.match(item.get("statement", ""))
    if not statement or not code or not swe3_module.rules(bundle).get("register_scope"):
        return []
    clauses = statement[1]
    condition = clauses.string[:clauses.start("system")]
    source = strip_comments(code.get("text", ""))
    switches = list(re.finditer(r"\bswitch\s*\(\s*([A-Za-z_]\w*)\s*\)", source))
    if len(switches) != 1:
        return []
    switch, = switches
    selector = re.escape(switch[1])
    dispatch = source[switch.end():]
    default_claim = re.search(
        rf"\b(?:any|every|all)\s+unsupported\s+{selector}\s+values?\s+"
        r"(?:routes?|go(?:es)?|branches?)\s+to\s+(?:the\s+)?default\b", item.get("oracle", ""), re.I,
    ) and re.search(r"\bdefault\s*:", dispatch)
    unsupported = re.search(
        rf"\bunsupported\s+{selector}\s*\(\s*(?:{selector}\s+)?"
        rf"(?P<numbers>\d+(?:\s+or\s+(?:{selector}\s+)?\d+)*)\s+on\b", condition, re.I,
    )
    unguarded_success = (
        unsupported and re.search(r"\bassert_param\s+to\s+a\s+no[- ]op\b", condition, re.I)
        and re.search(r"\breturn\s+(?:[A-Z][A-Z0-9_]*_)?OK\b", clauses["response"])
        and assertion_evidence(bundle, source)[0].get("assert_param_effect") == "NO_OP"
    )
    selected = re.search(rf"\b{selector}\s+(?:is\s+)?(?P<values>.*?)\s+on\s+(?:a\s+)?supported\b", condition)
    guarded = re.search(r"\bvalid for (?:that|this|the selected)\s+\w+\b", condition, re.I)
    if (not selected or guarded
            or re.search(r"\b(?:not|unsupported|outside|out of range|invalid)\b", selected["values"], re.I)):
        selected = None
    values = set(C_IDENTIFIER.findall(selected["values"])) if selected else set()
    branches = list(re.finditer(
        r"\bcase\s+([A-Z][A-Z0-9_]+)\s*:(.*?)(?=\b(?:case|default)\b|\Z)", dispatch, re.S,
    ))
    if not guarded:
        values.update(explicit_switch_range(condition, selector, {branch[1] for branch in branches}))
    dispatch_claim = re.match(
        r"(?i)^(?:execute|enter|run|select|take)\s+"
        r"(?!(?:the\s+)?(?:no|neither|default|fallback|error)\b)[^,.;]{0,60}\b(?:branch|case)\b",
        clauses["response"],
    )
    if dispatch_claim and not guarded:
        named = r"[A-Z][A-Z0-9_]*"
        exact = re.search(
            rf"\b{selector}\s+(?:selector\s+)?(?:is\s+)?(?P<values>{named}(?:\s*(?:,|or\b)\s*{named})*)\b",
            condition,
        )
        if exact:
            values.update(C_IDENTIFIER.findall(exact["values"]))
    if unguarded_success:
        stem = re.escape(switch[1].upper())
        numbers = re.findall(r"\d+", unsupported["numbers"])
        number_cases = "|".join(numbers)
        values.update(re.findall(rf"\bcase\s+((?:[A-Z0-9_]+_)?{stem}_(?:{number_cases}))\s*:", dispatch))
    if not values and not default_claim:
        return []
    excluded = defaultdict(set)
    for branch in branches:
        if not default_claim and branch[1] not in values:
            continue
        registers = re.findall(r"\bInstance\s*->\s*([A-Z][A-Z0-9]*)\b", branch[2])
        for register in sorted(set(registers)):
            evidence = {"statement": f"access {register}", "oracle": ""}
            for issue in register_map_access_issues(bundle, op, evidence, code):
                excluded[issue].add(branch[1])
    direction = "Keep these values outside the supported invocation."
    if default_claim:
        direction = "Distinguish values with no explicit switch case from cases that exist in C and are outside the approved hardware scope."
    elif unguarded_success:
        direction = "The no-op assertion leaves the register access unguarded. Record unsupported values outside the valid caller scope."
    return [f"{issue} The delivered {switch[1]} selector accesses the excluded register for "
            f"{', '.join(sorted(cases))}. {direction}"
            for issue, cases in sorted(excluded.items())]


def oracle_instance_issues(bundle, op, item):
    rule = swe3_module.rules(bundle).get("oracle_instances")
    if (not rule or not op.startswith(tuple(rule["operation_prefixes"]))
            or not bundle.get("files", {}).get(rule["manual"])):
        return []
    procedure = re.split(r"\bLocator\s*:", item["oracle"], maxsplit=1, flags=re.IGNORECASE)[0]
    supported = set(rule["valid_numbers"])
    prefix = re.escape(rule["prefix"])
    instances = set(re.findall(rf"\b{prefix}(\d{{1,2}})\s+(?:handle|instance|peripheral)\b",
                               item["statement"] + "\n" + procedure, flags=re.IGNORECASE))
    if len(instances) != 1 or not instances <= supported:
        return []
    instance, = instances
    names = {match[0] for match in re.finditer(rf"\b{prefix}(\d{{1,2}})_[A-Z][A-Z0-9]*\b", procedure)
             if match[1] not in supported}
    return [
        f"{rule['issue']}:{register}:the procedure uses a {rule['prefix']}{instance} handle in the approved "
        f"{rule['scope_label']} scope. Observe that instance's registers."
        for register in sorted(names)
    ]


def assertion_build_scope_issues(bundle, item, operation_code):
    """Keep a normative assertion obligation within the approved build configuration."""
    if not operation_code:
        return []
    statement = item.get("statement", "")
    condition, _, response = statement.partition(" shall ")
    requests_assertion = re.match(
        r"\s*(?:invoke|call|execute|enter|terminate\s+via)\s+(?:the\s+)?[`\"]?assert_failed\b", response, re.I,
    )
    variant = re.search(
        r"\b(?:USE_FULL_ASSERT|assert(?:ion)?[- ]enabled\s+(?:build|variant))\b"
        r"|\bassert_param\b\s+(?:is\s+)?(?:compiled|configured)\b[^;\n]{0,100}"
        r"\b(?:invokes?|calls?|executes?)\s+[`\"]?assert_failed\b",
        condition, re.I,
    )
    oracle_variant = re.match(r"\s*(?:compile|build)\b[^.;\n]{0,80}\b(?:with|under|using)\s+[`\"]?USE_FULL_ASSERT"
                              r"(?:\b[`\"]?\s+(?:enabled|defined)\b|\s*=\s*1\b)", item.get("oracle", ""), re.I)
    inconsistent_expansion = re.search(
        r"\bno[- ]op\s+assert(?:ion)?\s+(?:build|variant)\s*\(\s*[`\"]?assert_param[`\"]?"
        r"\s+(?:compiles|expands)\s+to\s+[^?;:\n]{1,80}\?[^:;\n]{1,80}:\s*\(?\s*[`\"]?assert_failed\b",
        statement + "\n" + item.get("oracle", ""), re.I,
    )
    if not (oracle_variant or inconsistent_expansion or (requests_assertion and variant)):
        return []
    code = strip_comments(operation_code["text"])
    facts, _ = assertion_evidence(bundle, code)
    if facts.get("assert_param_effect") != "NO_OP":
        return []
    if not (oracle_variant or inconsistent_expansion) and re.search(r"\bassert_failed\s*\(", code):
        return []
    return ["SWE3_USPEC_ASSERTION_BUILD_SCOPE:the approved build expands assert_param to a no-op. "
            "Scope the obligation and its oracle to the approved build and the delivered invocation constraints."]


def assertion_expression_requires(expression, comparison):
    """Prove a comparison is required by every possible true outcome of a C predicate."""
    expression = expression.strip()
    while expression.startswith("(") and _balanced(expression, 0, "(", ")") == len(expression):
        expression = expression[1:-1].strip()
    depth, operators = 0, []
    for token in re.finditer(r"[()]|\|\||&&|[?:,]|(?<![=<>!])=(?!=)", expression):
        if token[0] == "(":
            depth += 1
        elif token[0] == ")":
            depth -= 1
        elif depth == 0:
            operators.append(token)
    if depth or any(token[0] in {",", "="} for token in operators):
        return False
    ternary = [token for token in operators if token[0] in {"?", ":"}]
    if ternary:
        if ternary[0][0] != "?":
            return False
        nesting = 1
        for token in ternary[1:]:
            nesting += 1 if token[0] == "?" else -1
            if not nesting:
                return (assertion_expression_requires(expression[ternary[0].end():token.start()], comparison)
                        and assertion_expression_requires(expression[token.end():], comparison))
        return False
    for operator, combine in (("||", all), ("&&", any)):
        splits = [token for token in operators if token[0] == operator]
        if splits:
            starts = [0, *(token.end() for token in splits)]
            ends = [*(token.start() for token in splits), len(expression)]
            return combine(assertion_expression_requires(expression[start:end], comparison)
                           for start, end in zip(starts, ends, strict=True))
    return comparison.fullmatch(expression) is not None


def assertion_predicate_bound_issues(operation_code, item):
    """Detect a claimed exception to a bound proved by a delivered assertion-only predicate."""
    condition = item["statement"].partition(" shall ")[0]
    claims = list(ASSERTION_BOUND_CLAIM.finditer(condition))
    if not claims:
        return []
    body = strip_comments(operation_code["text"])
    issues = []
    for claim in claims:
        excerpts = [entry for entry in operation_code.get("support", ())
                    if entry["locator"].partition(":")[0].casefold() == claim["predicate"].casefold()]
        if len(excerpts) != 1:
            continue
        excerpt, = excerpts
        predicate = excerpt["locator"].partition(":")[0]
        calls = re.findall(rf"\bassert_param\s*\(\s*{re.escape(predicate)}\s*\(([^()]*)\)\s*\)", body)
        definition = re.sub(r"\\\r?\n", " ", strip_comments(excerpt["text"])).strip()
        macro = re.fullmatch(rf"#\s*define\s+{re.escape(predicate)}\(([^()]*)\)\s+([^'\"#]{{1,1000}})", definition)
        if len(calls) != 1 or not macro:
            continue
        operand = claim["operand"].replace("->", ".")
        arguments = [value.strip().replace("->", ".") for value in calls[0].split(",")]
        formals = [value.strip() for value in macro[1].split(",")]
        if len(arguments) != len(formals):
            continue
        matches = [formal for argument, formal in zip(arguments, formals, strict=True)
                   if re.fullmatch(r"[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)*", argument)
                   and (argument == operand or argument.endswith("." + operand))]
        if len(matches) != 1 or not C_IDENTIFIER.fullmatch(matches[0]):
            continue
        formal = re.escape(matches[0])
        literal = re.escape(claim["limit"])
        comparison = re.compile(rf"(?:{formal}|\(\s*{formal}\s*\))\s*>\s*(?i:{literal}|\(\s*{literal}\s*\))")
        if assertion_expression_requires(macro[2], comparison):
            issues.append(f"SWE3_USPEC_ASSERTION_PREDICATE:{predicate}:the delivered predicate excludes "
                          f"{claim['operand']} <= {claim['limit']}. Correct the condition using "
                          f"{excerpt['path']}#{excerpt['locator']}. Separate predicate truth from the runtime build configuration.")
    return list(dict.fromkeys(issues))


def assertion_return_issues(bundle, item, operation_code):
    absence = r"\b(?:without asserting or returning (?:a|any) status|(?:yield|return) no (?:returned )?(?:HAL )?status)\.?$"
    if not operation_code or not re.search(absence, item["statement"], re.I):
        return []
    code = strip_comments(operation_code["text"])
    returns = {result.strip() for result in re.findall(r"\breturn\s*([^;]*);", code)}
    if len(returns) != 1 or not re.fullmatch(r"[A-Z][A-Z0-9_]+", result := next(iter(returns))):
        return []
    facts, _ = assertion_evidence(bundle, code)
    if facts.get("assert_param_effect") != "NO_OP":
        return []
    return [f"SWE3_USPEC_ASSERTION_RETURN:assert_param has no early return in this build. The delivered operation returns {result} "
            "on normal completion. Do not prescribe a return outcome for an unsupported instance."]


def assertion_predicate_return_issues(item, code):
    """Keep assertion-only predicates separate from the source of a returned value."""
    statement = ears.match(item.get("statement", ""))
    if not statement or not code:
        return []
    claimed_source = re.match(
        r"return\b[^.;\n]*?\b(?:selected|read|taken|obtained)\s+from\s+"
        r"(?:[a-z][a-z-]*\s+){0,4}([A-Z][A-Z0-9_]+)\b", statement[1]["response"],
    )
    if not claimed_source:
        return []
    source = strip_comments(code.get("text", ""))
    name = claimed_source[1]
    assertion_calls = len(re.findall(rf"\bassert_param\s*\(\s*{name}\s*\(", source))
    if not assertion_calls or C_IDENTIFIER.findall(source).count(name) != assertion_calls:
        return []
    return [f"SWE3_USPEC_ASSERTION_RETURN_SOURCE:{name}:the delivered operation uses this predicate only to guard "
            "applicability. Trace the returned value to the delivered return expression and keep the predicate in its "
            "supported invocation condition."]


def precondition_status_issues(bundle, op, item):
    condition, _, response = item["statement"].partition(f" {op} function shall ")
    parents = item.get("requirements", [])
    if len(parents) != 1:
        return []
    parent = parents[0]
    requirement = bundle.get("requirements", {}).get(parent, {})
    if op not in requirement.get("operations", ()) or not requirement.get("precondition"):
        return []
    if not requirement.get("statement", "").casefold().startswith(f"when {op.casefold()} is called "):
        return []
    status = r"\breturns?\s+[A-Z][A-Z0-9_]+\b"
    declared_handles = [
        rf"{re.escape(param['name'])}(?:->Instance)?"
        for param in bundle.get("functions", {}).get(op, {}).get("params", [])
        if "*" in param["type"] and re.search(r"HandleTypeDef\b", param["type"])
    ]
    handles = "|".join([r"handle(?: instance)?", *declared_handles])
    null_handle = re.search(rf"\b(?:{handles})\s+is\s+NULL\b", condition, re.I)
    initialized = re.search(r"\bhandle is initiali[sz]ed\b", requirement["precondition"], re.I)
    if initialized and null_handle:
        certain_outcome = re.match(status, response) or re.match(
            r"(?:raise|trigger|enter|produce)\s+(?:a\s+|an\s+)?(?:HardFault|BusFault|MemManage)\b", response, re.I,
        )
        conditional = re.search(r"\b(?:on normal (?:return|completion)|if (?:the )?function returns|if (?:the )?access completes)\b",
                                response, re.I)
        if certain_outcome and not conditional:
            return [f"SWE3_USPEC_PRECONDITION_STATUS:{parent}:requires {requirement['precondition']}. "
                    "Record the null-handle case as outside this requirement's precondition. Do not prescribe a return "
                    "status or an exact processor exception for the unsupported invocation."]
    call = re.search(rf"\b(?:call|invoke)\s+`?{re.escape(op)}`?\s+([^.;\n]+)", item["oracle"], re.I)
    if call:
        outside = (
            r"\b(?:out[- ]of[- ]scope|outside\s+[^,;.!?\n]{0,80}\b(?:approved|allowed|allocated|documented)"
            r"(?:\s+[\w-]+){0,3}\s+(?:scope|range|domain))\b"
        )
        completion = (
            r"\b(?:and|then)\s+(?:assert|expect|verify|check|confirm)\s+(?:that\s+)?"
            r"(?:the\s+)?(?:call|function|operation)\s+(?:completes|succeeds|returns\s+\w+_OK)\b"
        )
        if re.search(outside, call[1], re.I) and re.search(completion, call[1], re.I):
            return [f"SWE3_USPEC_PRECONDITION_STATUS:{parent}:requires {requirement['precondition']}. "
                    "Use a permitted invocation for the runtime oracle. Verify any disabled assertion with its actual "
                    "build configuration or source evidence. Do not prescribe normal completion outside the approved scope."]
        if initialized and re.search(rf"\bNULL\s+(?:instance|handle)\b|\b(?:{handles})\s+(?:is|==)\s+NULL\b", call[1], re.I):
            assertion = re.search(r"\b(?:assert|expect|check|verify)\b([^.;\n]*)", call[1], re.I)
            if assertion and re.search(status, assertion[1]):
                return [f"SWE3_USPEC_PRECONDITION_STATUS:{parent}:requires {requirement['precondition']}. "
                        "Set up an initialised handle for the return-status oracle. Record a null invocation "
                        "outside this obligation without prescribing its runtime outcome."]
    contradicted = re.search(r"\bprecondition (?:holds as false|is false|is violated|does not hold)\b", condition, re.I)
    if not (contradicted and re.search(status, response)):
        if not re.search(r"\bno transfer is ongoing\b", requirement["precondition"], re.I):
            return []
        if not re.search(rf"\bcall {re.escape(op)} while\b[^.\n]*\btransfer is (?:still )?ongoing\b"
                         rf"[^.\n]*{status}", item["oracle"]):
            return []
    return [f"SWE3_USPEC_PRECONDITION_STATUS:{parent}:requires {requirement['precondition']}. "
            "The delivered status on normal completion does not establish a required outcome when this precondition is false."]


def outside_parameter_set_issues(bundle, op, item):
    """Keep a runtime guarantee within an explicitly bounded upstream parameter set."""
    statement = ears.match(item.get("statement", ""))
    if not statement:
        return []
    clauses = statement[1]
    condition = clauses.string[:clauses.start("system")]
    outside = r"\boutside\s+the\s+(?:accepted|approved)\s+(?:parameter set|input domain)\b"
    if not re.search(outside, condition, re.I) or not re.match(r"return\b", clauses["response"], re.I):
        return []
    invalid_test = rf"\b(?:call|invoke)\s+`?{re.escape(op)}`?\s+with\s+(?:an?\s+)?(?:invalid|unsupported)\b"
    if not re.search(invalid_test, item.get("oracle", ""), re.I):
        return []
    return [
        f"SWE3_USPEC_PRECONDITION_STATUS:{parent}:the approved requirement puts these inputs outside the accepted "
        "set. Use supported inputs for the return guarantee. Record any implementation behavior on unsupported values "
        "as a design observation."
        for parent, requirement in sorted(bundle.get("requirements", {}).items())
        if op in requirement.get("operations", ()) and re.search(outside, requirement.get("statement", ""), re.I)
    ]


def counter_direction_issues(bundle, op, item):
    if "source" not in bundle:
        return []
    condition, _, response = item["statement"].partition(f" {op} function shall ")
    up_mode = r"up(?:[- ]counting)?[- ]mode"
    if re.search(rf"\b{up_mode}\b", condition, re.I):
        return []
    direction_claim = re.search(r"\bincrement(?:s|ing)?\b[^.;]*\bconfigured(?:\s+up/down)?\s+mode\b", response, re.I)
    direction_oracle = re.search(r"\b(?:[A-Za-z_]\w*_CNT|counter)\s+increments across successive reads\b"
                                 rf"(?!\s+in\s+{up_mode}\b)", item["oracle"], re.I)
    if not (direction_claim or direction_oracle):
        return []
    sources = operation_sources(bundle, op)
    modes = r"\bcount up,\s*down\s+or\s+both\s+up\s+and\s+down\b"
    if (any(re.search(r"\bcounting in (?:its|the) configured mode\b", row["statement"], re.I) for row in sources["direct"])
            and any(re.search(modes, row["text"], re.I) for row in sources["hardware"])):
        return ["SWE3_USPEC_COUNT_DIRECTION:the accepted requirement covers counting in the configured mode. Distinguish up, down "
                "and up/down in the observation, or give the exact applicable mode as a precondition."]
    return []


def direct_bit_specification_issues(bundle, op, item):
    condition, _, response = item["statement"].partition(f" {op} function shall ")
    no_read = r"\b(?:no reads? of|without reading)\s+"
    bit_must_change = re.search(r"\bonly\s+the\s+mask[- ]aligned\s+bit\s+differs\b", item["oracle"], re.I)
    if not (bit_must_change or re.search(no_read, response, re.I)):
        return []
    effect = direct_bit_effects(bundle, (op,)).get(op)
    if not effect:
        return []
    field, macro, unchanged = effect
    register, bit = field.split(".", 1)
    target = rf"(?:register\s+)?(?:\w+\s*->\s*)?{re.escape(register)}\b(?!\.\w)"
    if re.search(no_read + target, response, re.I):
        return [f"SWE3_USPEC_REGISTER_READ:{register}:{macro} uses the current register value in a compound assignment."]
    if not bit_must_change or re.search(rf"\b{re.escape(bit)}\b", condition, re.I):
        return []
    return [f"SWE3_USPEC_ORACLE_BIT_CHANGE:{field}:{macro} preserves the bit value when it is already {unchanged}. Allow zero bits to differ."]


def direct_pointer_outcome_issues(bundle, op, *claims):
    # A proven unguarded dereference contains no implemented invalid-pointer outcome.
    fault_claim = re.compile(
        r"\b(?:null|misaligned)\b[^.!?;\n]*?"
        r"(?:\band\s+faults?\s+the\s+core\b|,\s*faulting\s+the\s+core\b|"
        r"\b(?:causes?|triggers?|raises?|produces?|dereferences?\s+into)\s+"
        r"(?:an?\s+)?(?:hard\s*fault|bus\s*fault|core fault)\b)", re.I,
    )
    certain = any(not re.search(r"\b(?:may|might|could|not|never)\b", match[0], re.I)
                  for claim in claims for match in fault_claim.finditer(claim))
    if not certain:
        return []
    code = strip_comments(bundle.get("catalog", {}).get(op, {}).get("text", ""))
    member_read = direct_member_return(code)
    parameters = bundle.get("functions", {}).get(op, {}).get("params", ())
    unguarded_read = member_read and any(p["name"] == member_read[1] and "*" in p["type"] for p in parameters)
    if not unguarded_read and not direct_bit_effects(bundle, (op,)).get(op):
        return []
    return ["SWE3_DIRECT_POINTER_OUTCOME:the unguarded C dereference establishes no processor fault outcome for an invalid pointer. "
            "Describe the caller precondition and keep platform-specific failure behavior outside the operation guarantee."]


def apply_specification_masks(row, replacements):
    def update(field):
        return REGISTER_MASK.sub(lambda match: replacements.get(match[0], match[0]), row[field])

    return {**row, **{key: update(key) for key in ("condition", "response", "oracle")}}


def unsupported_specification_scope(row, operation, material, rule):
    """Keep wholly unsupported caller scenarios as applicability evidence."""
    if not rule:
        return None
    parents = row["requirements"]
    if len(parents) != 1 or row["form"] not in ("when", "if", "complex"):
        return None
    parent = next((r for r in material["direct"] if r["id"] == parents[0]), None)
    if not parent or not re.search(r"\bhandle is initiali[sz]ed\b", parent.get("precondition", ""), re.I):
        return None
    if not parent["statement"].casefold().startswith(f"when {operation.casefold()} is called on an initiali"):
        return None
    condition = re.sub(r"^(?:when|if)\s+", "", row["condition"].strip(), flags=re.I)
    alternatives = re.split(r"\s*,?\s+or\s+", condition, flags=re.I)
    if not all(re.fullmatch(rule["condition"], case, re.I) for case in alternatives):
        return None
    code = material.get("code")
    if not code:
        return None
    body = strip_comments(code["text"]).partition("{")[2]
    returns = set(re.findall(r"\breturn\s+([A-Za-z_]\w*)\s*;", body))
    if returns != {rule["normal_status"]} or len(re.findall(r"\breturn\b", body)) != 1:
        return None
    if not re.match(rule["body_prefix"], body):
        return None
    return {
        "parent": parent["id"],
        "precondition": parent["precondition"],
        "scenario": condition,
        "source": f"{code['path']}#{code['locator']}",
        "decision": "These invocations are outside the initialized-handle precondition. No runtime outcome is specified.",
    }


def inherited_reviewed_specs(root, order, bundle, designs, previous):
    """Reuse independently accepted rework with the same operation contract and frozen inputs."""
    from .swe3_disposition import FINAL, verified_handoff, verified_interrupted_rework
    from .swe3_order import load_order

    checkpoints, origins = {}, {}

    def checked_checkpoint(ancestor, older):
        if ancestor not in checkpoints:
            try:
                checkpoints[ancestor] = (
                    verified_handoff(ancestor) if (ancestor / FINAL).is_file()
                    else verified_interrupted_rework(ancestor, older)
                )
            except (OSError, KeyError, ValueError):
                checkpoints[ancestor] = None
        return checkpoints[ancestor]

    reusable, reviewed = {}, set()
    for ancestor in tasks.previous_orders(root, previous):
        if ancestor == root:
            continue
        older = load_order(ancestor)
        if older["criteria_sha256"] != order["criteria_sha256"] or older["roles"] != order["roles"]:
            continue
        if older.get("module_rules_sha256") and older["module_rules_sha256"] != order.get("module_rules_sha256"):
            continue
        sealed = checked_checkpoint(ancestor, older)
        if sealed is None:
            continue
        baseline = ancestor / sealed["baseline_path"]
        active = baseline.parent.parent
        catalog = read(baseline / "workproducts/SWE.3/operation_interfaces.json")
        current_scope = designs.keys() & catalog["operations"].keys()
        newer = reviewed.copy()
        reviewed.update(current_scope)
        spec_path = active / "stages/specification.json"
        if not spec_path.is_file():
            continue
        study = read(active / "stages/independent_review.json")["evidence"]
        spec = read(spec_path)
        if (
            spec["stage"] != "specification"
            or spec["order"] != older["order_sha256"]
            or identity(spec["evidence"]) != spec["sha256"]
            or identity(study) != sealed["inspection_sha256"]
        ):
            continue
        grouped = {}
        for key, item in catalog["items"].items():
            grouped.setdefault(item["operation"], []).append((key, item))
        for op in current_scope - newer:
            revised = spec["evidence"].get(op, {})
            inherited_from = revised.get("reused_from")
            if active == ancestor and not inherited_from:
                continue
            contract = catalog["operations"][op]
            source = contract["path"]
            current = bundle["catalog"][op]
            if (
                not revised.get("revision_receipt")
                or contract["detailed_design"] != designs[op]["answer"]
                or current["path"] != source
                or current["sha256"] != contract["source_sha256"]
                or sealed["files"].get(source) != current["sha256"]
            ):
                continue
            items = [
                {k: v for k, v in item.items() if k not in ("unit", "operation", "scenario", "relation")}
                for _, item in sorted(grouped[op])
            ]
            if items != revised["answer"]["items"] or identity(
                {k: v for k, v in revised.items() if k != "receipt_sha256"}
            ) != revised["receipt_sha256"]:
                continue
            if not all(
                all(row["status"] in ("PASS", "JUSTIFIED") for row in study["verdicts"]["items"][key].values())
                for key, _ in grouped[op]
            ):
                continue
            material = operation_sources(bundle, op)
            direct = {r["id"] for r in material["direct"]}
            if (
                specification_issues(op, direct, {"items": items}, scenario=material.get("scenario", {}).get("element"))
                or any(
                    specification_authority_issues(bundle, op, item, material.get("code"))
                    or specification_behavior_issues(bundle, op, item, material.get("code"))
                    for item in items
                )
            ):
                continue
            repair_task = f"repair-{op}-uspec"
            author_root = ancestor
            if inherited_from:
                origin = (ancestor, inherited_from["work_order"])
                if origin not in origins:
                    prior = Path(older["previous"]) if older.get("previous") else None
                    origins[origin] = next(
                        (path for path in tasks.previous_orders(ancestor, prior)
                         if path != ancestor and path.parent.name == inherited_from["work_order"]), None
                    )
                author_root = origins[origin]
                if author_root is None:
                    continue
                original_order = load_order(author_root)
                original = checked_checkpoint(author_root, original_order)
                if (
                    not original or original_order["roles"] != older["roles"]
                    or original_order["criteria_sha256"] != older["criteria_sha256"]
                ):
                    continue
                proof = {"rework_checkpoint": original["rework_checkpoint"]} if "rework_checkpoint" in original else {
                    "handoff": original["receipt_sha256"],
                }
                if (inherited_from.get("baseline") != original["baseline"]
                        or any(inherited_from.get(key) != value for key, value in proof.items())):
                    continue
                original_root = (author_root / original["baseline_path"]).parent.parent
                original_path = original_root / "stages/specification.json"
                if not original_path.is_file():
                    continue
                original_stage = read(original_path)
                original_spec = original_stage["evidence"].get(op, {})
                if (
                    original_stage["order"] != original_order["order_sha256"]
                    or original_stage["stage"] != "specification"
                    or identity(original_stage["evidence"]) != original_stage["sha256"]
                    or original_spec.get("receipt_sha256") != inherited_from.get("specification_receipt")
                    or {k: v for k, v in original_spec.items() if k != "receipt_sha256"}
                    != {k: v for k, v in revised.items() if k not in ("receipt_sha256", "reused_from")}
                ):
                    continue
            for path in (author_root / "tasks" / repair_task).glob("*.json"):
                if not re.fullmatch(r"[a-f0-9]{64}", path.stem):
                    continue
                if inherited_from and str(path.relative_to(author_root)) != inherited_from.get("author_receipt"):
                    continue
                edit = tasks.checked_receipt(path, path.stem)
                if (
                    edit and edit["task"] == repair_task and edit["receipt_sha256"] == revised["revision_receipt"]
                    and edit["role"] == "swe3-author" and edit["model"] == older["roles"]["author"]
                ):
                    break
            else:
                continue
            if inherited_from:
                reusable[op] = revised
                continue
            inherited = {k: v for k, v in revised.items() if k != "receipt_sha256"}
            inherited["reused_from"] = {
                "work_order": older["work_order"], "baseline": sealed["baseline"],
                "specification_receipt": revised["receipt_sha256"],
                "author_receipt": str(path.relative_to(ancestor)),
                **({"rework_checkpoint": sealed["rework_checkpoint"]} if "rework_checkpoint" in sealed
                   else {"handoff": sealed["receipt_sha256"]}),
            }
            reusable[op] = {**inherited, "receipt_sha256": identity(inherited)}
        if reviewed >= designs.keys():
            break
    return reusable


def reference_repair_scope(row, issues, register_fields=()):
    """Return the affected fields and exact names that a reference repair may change."""
    citation_fields = {
        "SWE3_USPEC_AUTHORITY_UNRESOLVED": "authority",
        "SWE3_USPEC_AUTHORITY_DIGEST_UNRESOLVED": "authority",
        "SWE3_USPEC_ARCHITECTURE_TRACE": "authority",
        "SWE3_USPEC_MANUAL_FIELD_ALIAS": "authority",
        "SWE3_USPEC_ORACLE_REFERENCE": "oracle",
        "SWE3_USPEC_ORACLE_SYMBOL_CASE": "oracle",
        "SWE3_USPEC_VECTOR_POSITION": "oracle",
    }
    scope = {}
    for issue in issues:
        category, _, detail = issue.partition(":")
        if category in citation_fields:
            scope[citation_fields[category]] = None
        elif category == "SWE3_USPEC_ORACLE_INVOCATION_ALIAS":
            if scope.setdefault("oracle", set()) is not None:
                scope["oracle"].add(detail.partition(":")[0])
        elif category == "SWE3_USPEC_ASSERTION_PREDICATE":
            scope["condition"] = None
        elif category in {"SWE3_VENDOR_IDENTIFIER", "SWE3_USPEC_UNSUPPORTED_RETURN"}:
            name = detail.partition(":")[0]
            fields = [field for field in ("condition", "response", "oracle") if name in C_IDENTIFIER.findall(row[field])]
            if not fields:
                return {}
            for field in fields:
                if scope.setdefault(field, set()) is not None:
                    scope[field].add(name)
        elif category in {"SWE3_USPEC_REGISTER_SCOPE", "SWE3_USPEC_REGISTER_MAP_ACCESS"} and register_fields:
            scope.update(dict.fromkeys(register_fields))
        else:
            return {}
    return scope


def amendment_reference_retry_fields(draft, issues):
    """Lock a single amended obligation when only its authority/oracle citations need repair."""
    rows = draft.get("items", ()) if isinstance(draft, dict) else ()
    if len(rows) != 1:
        return ()
    scope = reference_repair_scope(rows[0], issues)
    if scope and scope.keys() <= {"authority", "oracle"} and all(names is None for names in scope.values()):
        return tasks.SingleItemRetryFields("items", tuple(sorted(scope)))
    return ()


def identifier_changes_only(original, proposed, allowed):
    before, after = (re.split(r"(\b[A-Za-z_]\w*\b)", field) for field in (original, proposed))
    return len(before) == len(after) and all(
        a == b or (index % 2 == 1 and a in allowed) for index, (a, b) in enumerate(zip(before, after))
    )


def expand_reference_identifiers(row, answer, scope):
    """Keep the original field when the author provides one unambiguous replacement identifier."""
    restored = dict(answer)
    for field, names in scope.items():
        if names and len(names) == 1 and C_IDENTIFIER.fullmatch(answer[field]):
            old, = names
            restored[field] = C_IDENTIFIER.sub(
                lambda token: answer[field] if token[0] == old else token[0], row[field],
            )
    return restored


def reference_identifier_choices(scope, issues, code):
    """Use a single exact identifier when the diagnostic and delivered C agree."""
    if not code:
        return {}
    source = set(C_IDENTIFIER.findall(strip_comments(code["text"])))
    choices = defaultdict(set)
    for issue in issues:
        if match := re.fullmatch(r"SWE3_VENDOR_IDENTIFIER:([A-Za-z_]\w*):use the exact delivered identifier ([A-Za-z_]\w*)", issue):
            old, exact = match.groups()
            if old not in source and exact in source:
                choices[old].add(exact)
    result = {}
    for field, names in scope.items():
        if names and len(names) == 1:
            old, = names
            if len(choices[old]) == 1:
                result[field] = next(iter(choices[old]))
    return result


def operation_macro_bindings(operation_code, issues):
    """Resolve an unknown macro only against an unambiguous invocation or delivered build guard."""
    code = strip_comments(operation_code)
    invocations = set(re.findall(r"\b(__[A-Z]+_[A-Z][A-Z0-9_]{4,})\s*\(", code))
    actual = set(C_IDENTIFIER.findall(code))
    guards = defaultdict(set)
    for expression in re.findall(r"(?m)^[ \t]*#[ \t]*(?:if|elif)\b([^\n]*)", code):
        for symbol in C_IDENTIFIER.findall(expression):
            match = re.fullmatch(r"USE_(?:HAL|LL)_([A-Z][A-Z0-9_]*)_REGISTER_CALLBACKS", symbol)
            if match:
                guards[f"USE_{match[1]}_REGISTER_CALLBACKS"].add(symbol)
    bindings = {}
    for issue in issues:
        check, _, detail = issue.partition(":")
        name = detail.partition(":")[0]
        match = re.fullmatch(r"__[A-Z]+_([A-Z][A-Z0-9_]{4,})", name)
        if check != "SWE3_VENDOR_IDENTIFIER":
            continue
        if match:
            choices = {macro for macro in invocations if macro[2:].partition("_")[2] == match[1]}
        else:
            choices = guards.get(name, ()) if name not in actual else ()
        if len(choices) == 1 and name not in choices:
            bindings[name], = choices
    return bindings


def retain_architecture_authority(original, correction, scenario, interfaces, *, derived):
    """Keep the verified architecture references when correcting a vendor citation."""
    existing = set(C_IDENTIFIER.findall(correction))
    prior = set(C_IDENTIFIER.findall(original))
    retained = []
    if scenario and scenario not in existing and (derived or scenario in prior):
        retained.append(f"Approved architecture scenario {scenario}.")
    for interface in sorted((prior & interfaces) - existing):
        retained.append(f"Approved interface {interface}.")
    return " ".join([correction.rstrip(), *retained])


def unsupported_assertion_variant(row, material):
    """Record an unselected assertion build without prescribing its behavior in the approved configuration."""
    scenario = material.get("scenario", {}).get("element")
    code = material.get("code")
    assertions = material.get("assertions", {})
    if (row["requirements"] or row["form"] not in {"if", "where"} or not scenario or not code
            or assertions.get("assert_param_effect") != "NO_OP"):
        return None
    condition = re.sub(r"^\s*(?:where|if)\s+", "", row["condition"], flags=re.I)
    if re.search(r"\bor\b|\|\|", condition, re.I):
        return None
    guard = re.split(r"\s+and\s+", condition, maxsplit=1, flags=re.I)[0].strip()
    selected = r"USE_FULL_ASSERT\s+(?:is\s+)?(?:defined|enabled)"
    variant = (rf"(?:{selected}|the build enables assert(?:ion)?s?\s*\(\s*{selected}"
               r"(?:,\s*assert_param expands to L\d+)?\s*\))")
    cited = re.fullmatch(r"the build defines USE_FULL_ASSERT\s*\(assert_param expands per L(\d+) to the evaluating form\)",
                         guard, re.I)
    compiled_variant = re.fullmatch(
        r"assert_param\s+is\s+compiled\s+as\s+the\s+USE_FULL_ASSERT\s+variant", guard, re.I,
    )
    if compiled_variant:
        definitions = assertions.get("definition_conditions", {})
        enabled = [entry for entry in code.get("support", ()) if entry["locator"].startswith("assert_param:")
                   and ("ifdef", "USE_FULL_ASSERT", "then") in map(
                       tuple, definitions.get(f"{entry['path']}#{entry['locator']}", ()))
                   and re.search(r"\bassert_failed\s*\(", strip_comments(entry["text"]))]
        if len(enabled) != 1:
            return None
    if cited:
        definitions = assertions.get("definition_conditions", {})
        if not any(
            entry["locator"].startswith(f"assert_param:L{cited[1]}-")
            and ("ifdef", "USE_FULL_ASSERT", "then") in map(tuple, definitions.get(f"{entry['path']}#{entry['locator']}", ()))
            and re.search(r"\bassert_failed\s*\(", strip_comments(entry["text"]))
            for entry in code.get("support", ())
        ):
            return None
    elif not compiled_variant and not re.fullmatch(variant, guard, re.I):
        return None
    response = row["response"].strip().rstrip(".")
    if compiled_variant:
        # The unselected handler-only action is recorded as applicability. Never assert that the
        # handler aborts in the approved build or absorb another supported action.
        handler = re.fullmatch(
            r"(?:call|invoke)\s+assert_failed\s*\(\s*__FILE__\s*,\s*__LINE__\s*\)"
            r"(?:\s+and\s+abort\s+before\s+any\s+return)?", response, re.I,
        )
        oracle = re.fullmatch(
            r"In an assertion-enabled build\s+call(?:\s+(?P<call>[A-Za-z_]\w*))?\s+with\s+"
            r"(?:an invalid instance|an Instance not in the (?:CPU )?(?:secure-state|non-secure-state) "
            r"(?P<predicate>[A-Za-z_]\w*) list)\s*;\s*"
            r"assert\s+assert_failed\s*\(\s*__FILE__\s*,\s*__LINE__\s*\)\s+is called"
            r"(?:\s+and the process aborts(?:,\s+so (?P<returned>[A-Za-z_]\w*) never returns)?)?\.?",
            row["oracle"].strip(), re.I,
        )
        owner = re.fullmatch(r"([A-Za-z_]\w*):L\d+-L\d+", code.get("locator", ""))
        if (not handler or not oracle
                or (oracle["call"] and (not owner or oracle["call"] not in {owner[1], owner[1].rsplit("_", 1)[-1]}))
                or (oracle["returned"] and oracle["returned"] != oracle["call"])
                or (oracle["predicate"] and not re.search(
                    rf"\bassert_param\s*\(\s*{re.escape(oracle['predicate'])}\s*\(",
                    strip_comments(code["text"]),
                ))):
            return None
        response = re.sub(r"\s+and\s+abort\s+before\s+any\s+return$", "", response, flags=re.I)
    clean = strip_comments(code["text"])
    if (not re.fullmatch(r"(?:invoke|call|execute|terminate via)\s+(?:the\s+)?assert_failed\b[^.;\n]*", response, re.I)
            or re.search(r"\b(?:and|or)\b", response, re.I)
            or not ASSERT_CALL.search(clean) or re.search(r"\bassert_failed\s*\(", clean)):
        return None
    selected_macros = [entry for entry in code.get("support", ())
                       if entry["locator"].startswith("assert_param:")
                       and re.fullmatch(r"\s*#\s*define\s+assert_param\([^)]*\)\s+\(\(void\)0U?\)\s*", entry["text"])]
    if len(selected_macros) != 1:
        return None
    macro, = selected_macros
    return {
        "parent": scenario,
        "precondition": "the approved build selects the no-op assert_param definition",
        "scenario": guard,
        "source": f"{macro['path']}#{macro['locator']}",
        "decision": "The assertion-enabled build is outside the approved build configuration. "
                    "The supplied operation contains no direct assert_failed call.",
    }


def spec_operation(runner, bundle, unit, op, design, repair=None):
    mat = operation_sources(bundle, op)
    direct = {r["id"] for r in mat["direct"]}
    scenario = mat.get("scenario", {}).get("element")
    unsupported_invocation = swe3_module.rules(bundle).get("unsupported_invocations", {}).get(op)

    def check_authority(item):
        return specification_authority_issues(bundle, op, item, mat.get("code"))

    def covers_parents(doc):
        content = (row[field].strip() for row in doc["items"] for field in ("response", "oracle", "authority"))
        if all(SPECIFICATION_EMPTY_DRAFT_FIELD.fullmatch(text) or SPECIFICATION_PLACEHOLDER.fullmatch(text)
               for text in content):
            return ["SWE3_USPEC_PROPOSAL_EMPTY:replace the template with supported obligations for this operation. "
                    "Give every submitted obligation its own behavior, test oracle and exact source locator."]
        if all(unsupported_assertion_variant(row, mat) for row in doc["items"]):
            return ["SWE3_USPEC_PROPOSAL_OUTSIDE_BUILD:include an obligation for the approved build with no-op assertions."]
        allocated = {parent for row in doc["items"] for parent in row["requirements"]}
        if allocated != direct:
            return ["SWE3_DIRECT_REQUIREMENTS:cover exactly " + ", ".join(sorted(direct))]
        return direct_error_return_coverage_issues(op, mat["direct"], doc["items"], mat.get("code"))

    readbacks = state_readback_operations(bundle, op)
    design_input = tasks.source("approved-design-input", design["answer"])
    full_material = [*op_material(bundle, unit, op), design_input]
    material = full_material
    proposal_instructions = (
        f"Specify {op} for the downstream unit-test author. Supply typed clauses for each technical obligation. "
        "Use separate items for independently observable "
        "behaviors, including normal, boundary, invalid-input and error paths when supported. Specify conditions and "
        "expected register values/masks, status, state, ordering, unchanged outputs or callbacks as applicable. Give "
        "each item an independent test oracle and locator. Cover every directly allocated SWR across this operation's "
        "items. Assign an SWR to an item only when that item's behavior refines it. For an architecture-derived "
        "obligation, use an empty requirements list and cite its approved scenario, applicable design decision and "
        "authoritative implementation, even when other items for the operation refine an SWR. Do not copy code into "
        "the expected result. Distinguish invalid inputs that are outside the contract from implemented handling. " + EARS_FORMAT
    )
    proposal_schema = tasks.obj(items=tasks.array(spec_item_schema(direct), 1))
    options = {"criteria": author_rules(bundle), "repair": repair}
    result = None
    if readbacks and isinstance(runner, tasks.TaskRunner):
        legacy = [*op_material(bundle, unit, op, include_readbacks=False), design_input]
        if legacy != full_material:
            result = runner.perform("author", "propose-uspec-" + op, proposal_instructions, legacy, proposal_schema,
                                    covers_parents, receipt_only=True, **options)
            if result:
                # The original draft and its prior corrections are still checked against all current source evidence.
                material = legacy
    if result is None:
        result = runner.perform("author", "propose-uspec-" + op, proposal_instructions, full_material, proposal_schema,
                                covers_parents, **options)
    items, corrections, excluded, seen = [], [], [], set()
    drafts = result["answer"]["items"]
    for index, row in enumerate(drafts, 1):
        if scope := (unsupported_specification_scope(row, op, mat, unsupported_invocation)
                     or unsupported_assertion_variant(row, mat)):
            excluded.append({"entry": index, "proposal": identity(row), **scope})
            continue
        parents = set(row["requirements"])

        def verify_rows(doc, expected_parents=parents):
            rendered, problems = [], []
            for fields in doc["items"]:
                try:
                    item = spec_item(op, fields, mat.get("code"))
                except ValueError as exc:
                    if not str(exc).startswith("SWE3_USPEC_AUTHORITY_DIGEST_UNRESOLVED:"):
                        return [*problems, str(exc)]
                    # Check the independent fields without normalizing the unresolved citation.
                    problems.append(str(exc))
                    item = spec_item(op, fields)
                rendered.append(item)
            problems.extend(specification_issues(op, expected_parents, {"items": rendered}, scenario=scenario))
            for item in rendered:
                if direct and not expected_parents:
                    problems.extend(derived_trace_issues(item, scenario))
                problems.extend(check_authority(item))
                problems.extend(specification_behavior_issues(bundle, op, item, mat.get("code")))
            if any(item["statement"] in seen for item in rendered):
                problems.append("SWE3_USPEC_DUPLICATE:specify a distinct supported observation")
            return problems

        proposed = {"items": [row]}
        problems = verify_rows(proposed)
        issue_types = {issue.partition(":")[0] for issue in problems}
        split_actions = (issue_types == {"SWE3_USPEC_FORM"} and row["form"] == "complex"
                         and re.search(r";\s+[a-z]+\s+\w", row["response"]))
        forms = []
        compound_fields = {}
        if issue_types == {"SWE3_USPEC_FORM"} and row["form"] == "complex" and not split_actions:
            forms = [form for form in single_ears_forms(row["condition"])
                     if not verify_rows({"items": [{**row, "form": form}]})]
            candidate = compound_condition_fields(row, mat.get("code"))
            if candidate and not verify_rows({"items": [{**row, **candidate}]}):
                compound_fields = candidate
        bound = (
            bound_specification_citations(row, mat.get("code"))
            if issue_types == {"SWE3_USPEC_AUTHORITY_UNRESOLVED", "SWE3_USPEC_ORACLE_REFERENCE"} else None
        )
        authority = None
        if issue_types == {"SWE3_USPEC_AUTHORITY_DIGEST_UNRESOLVED"}:
            revised = remove_misattributed_packet_digest(row["authority"], mat.get("code"), material)
            if revised != row["authority"] and not verify_rows({"items": [{**row, "authority": revised}]}):
                authority = revised
        scenario_authority = None
        if issue_types == {"SWE3_USPEC_ARCHITECTURE_TRACE"} and scenario and not parents:
            prior_authority = row["authority"].rstrip()
            separator = " " if prior_authority.endswith(".") else ". "
            revised = f"{prior_authority}{separator}Approved architecture scenario {scenario}."
            if not verify_rows({"items": [{**row, "authority": revised}]}):
                scenario_authority = revised
        identifier_forms = []
        aliases = {}
        additional = {}
        hook_aliases = {}
        if problems and not split_actions and mat.get("code") and issue_types <= {
            "SWE3_USPEC_FORM", "SWE3_VENDOR_IDENTIFIER", "SWE3_USPEC_AUTHORITY_UNRESOLVED",
        }:
            text = "\n".join(row[key] for key in ("condition", "response", "oracle", "authority"))
            aliases = callback_identifier_bindings(mat["code"], text)
            additional = operation_identifier_bindings(op, mat, text)
            additional.update(bound_oracle_operation(op, mat, row, problems))
            aliases.update(additional)
            hook_aliases = (default_hook_bindings(op, row, mat["code"]["text"])
                            or registered_hook_bindings(op, row, mat["code"]["text"]))
            aliases.update(hook_aliases)
            macro_aliases = {}
            if issue_types == {"SWE3_USPEC_AUTHORITY_UNRESOLVED", "SWE3_VENDOR_IDENTIFIER"}:
                authority_names = set(C_IDENTIFIER.findall(row["authority"]))
                macro_aliases = {wrong: exact for wrong, exact in operation_macro_bindings(mat["code"]["text"], problems).items()
                                 if wrong in authority_names}
            if "SWE3_USPEC_AUTHORITY_UNRESOLVED" in issue_types and not hook_aliases:
                aliases = macro_aliases.copy()
            else:
                aliases.update(macro_aliases)
            additional.update(macro_aliases)
            if aliases:
                required = {f"symbol_{i}": value for i, value in enumerate(aliases.values(), 1)}

                def bound_identifiers(answer):
                    fixed = {**row, "form": answer["form"]}
                    for i, old in enumerate(aliases, 1):
                        for field in ("condition", "response", "oracle", "authority"):
                            fixed[field] = re.sub(rf"\b{re.escape(old)}\b", answer["symbols"][f"symbol_{i}"], fixed[field])
                    return fixed

                allowed = (row["form"],)
                if row["form"] == "complex" and "SWE3_USPEC_FORM" in issue_types:
                    allowed = single_ears_forms(row["condition"])
                elif additional and re.match(r"\s*(?:where|while|when|if)\b", row["condition"], re.I):
                    allowed = single_ears_forms(row["condition"])
                identifier_forms = [form for form in allowed
                                     if not verify_rows({"items": [bound_identifiers({"form": form, "symbols": required})]})]
        readback_fields, readback_spellings = readback_author_spellings(op, row, readbacks) if problems else ({}, {})
        if readback_fields and not verify_rows({"items": [{**row, **readback_fields}]}):
            spellings = {f"symbol_{i}": name for i, name in enumerate(sorted(set(readback_spellings.values())), 1)}

            def verify_readback(answer):
                if answer != spellings:
                    return ["SWE3_USPEC_READBACK_SCOPE:confirm the exact delivered service and readback names"]
                return verify_rows({"items": [{**row, **readback_fields}]})

            fix = runner.perform(
                "author", f"correct-uspec-references-{op}-{index}",
                "Confirm the exact delivered names at these source references. Preserve the existing observation and "
                "distinguish the state reported by the readback from the service result. Only the listed names change.",
                [*full_material, tasks.source("original-typed-obligation", row),
                 tasks.source("verified-readback-spellings", {"replace": readback_spellings, "answer": spellings})],
                tasks.obj(**{field: {"type": "string", "enum": [name]} for field, name in spellings.items()}),
                verify_readback, criteria=author_rules(bundle), reserve=1500, repair=repair,
                request_timeout=tasks.SCOPED_AUTHOR_REPAIR_TIMEOUT,
            )
            proposed = {"items": [{**row, **readback_fields}]}
            corrections.append(fix["receipt_sha256"])
        elif scenario_authority is not None:
            def verify_scenario(answer):
                if answer != {"authority": scenario_authority}:
                    return ["SWE3_USPEC_ARCHITECTURE_TRACE:use the approved scenario citation with the original authority"]
                return verify_rows({"items": [{**row, **answer}]})

            fix = runner.perform(
                "author", f"bind-uspec-scenario-{op}-{index}",
                "Confirm the verified architecture scenario citation in the authority. "
                "Keep the EARS statement, oracle, and direct parent links unchanged.",
                [tasks.source("prior-authority", row["authority"]), tasks.source("verified-scenario-authority", scenario_authority)],
                tasks.obj(authority={"type": "string", "enum": [scenario_authority]}),
                verify_scenario, criteria=author_rules(bundle), reserve=1500, repair=repair,
            )
            proposed = {"items": [{**row, **fix["answer"]}]}
            corrections.append(fix["receipt_sha256"])
        elif authority is not None:
            def verify_authority(answer):
                if answer != {"authority": authority}:
                    return ["SWE3_USPEC_AUTHORITY_DIGEST_UNRESOLVED:retain the verified C locator without the unrelated digest"]
                return verify_rows({"items": [{**row, **answer}]})

            fix = runner.perform(
                "author", f"bind-uspec-authority-digest-{op}-{index}",
                "The draft used a packet metadata digest beside a C source locator. Select the verified authority "
                "with that digest removed. Preserve the source lines, other references, statement, oracle and parents.",
                [tasks.source("prior-authority", row["authority"]), tasks.source("verified-authority", authority)],
                tasks.obj(authority={"type": "string", "enum": [authority]}),
                verify_authority, criteria=author_rules(bundle), reserve=1500, repair=repair,
            )
            proposed = {"items": [{**row, **fix["answer"]}]}
            corrections.append(fix["receipt_sha256"])
        elif compound_fields:
            def verify_compound_fields(answer):
                if answer != compound_fields:
                    return ["SWE3_USPEC_COMPOUND_BINDING:preserve the verified clause join and source citation"]
                return verify_rows({"items": [{**row, **answer}]})

            fix = runner.perform(
                "author", f"bind-uspec-compound-condition-{op}-{index}",
                "Confirm the exact compound EARS clause join and any supplied source citation. "
                "Preserve both condition clauses, the response, the test observation and the parent requirements.",
                [tasks.source("original-typed-obligation", row), tasks.source("verified-compound-fields", compound_fields)],
                tasks.obj(**{field: {"type": "string", "enum": [value]} for field, value in compound_fields.items()}),
                verify_compound_fields, criteria=author_rules(bundle), reserve=1500, repair=repair,
            )
            proposed = {"items": [{**row, **fix["answer"]}]}
            corrections.append(fix["receipt_sha256"])
        elif forms:
            fix = runner.perform(
                "author", f"bind-uspec-form-{op}-{index}",
                "Choose the single EARS form that fits the existing condition. Use When for an event, While for "
                "an operating state, Where for an optional feature and If for an unwanted condition. "
                "The condition, response, verification oracle, source authority and parent requirements are fixed.",
                [tasks.source("original-typed-obligation", row), tasks.source("verified-form-options", forms)],
                tasks.obj(form={"type": "string", "enum": forms}),
                lambda answer: [] if answer["form"] in forms else ["SWE3_USPEC_FORM_SELECTION:select a supplied valid form"],
                criteria=author_rules(bundle),
                reserve=1500,
                repair=repair,
            )
            proposed = {"items": [{**row, "form": fix["answer"]["form"]}]}
            corrections.append(fix["receipt_sha256"])
        elif identifier_forms:
            def verify_identifier_bindings(answer):
                if answer.get("symbols") != required or answer["form"] not in identifier_forms:
                    return ["SWE3_USPEC_IDENTIFIER_BINDING:use the supplied exact source identifiers and a verified EARS form"]
                return verify_rows({"items": [bound_identifiers(answer)]})

            source_names = additional or hook_aliases
            correction = "source-identifiers" if source_names else "callbacks"
            subject = "source identifiers" if source_names else "callback configuration names"
            fix = runner.perform(
                "author", f"bind-uspec-{correction}-{op}-{index}",
                f"Use the supplied exact {subject} and choose the matching EARS form. "
                "Keep the existing operation, condition, behavior, test observation, source locators and requirement trace.",
                [tasks.source("original-typed-obligation", row),
                 tasks.source("verified-source-identifiers" if source_names else "verified-callback-names", aliases),
                 tasks.source("verified-ears-forms", identifier_forms)],
                tasks.obj(form={"enum": identifier_forms},
                          symbols=tasks.obj(**{key: {"enum": [value]} for key, value in required.items()})),
                verify_identifier_bindings, criteria=author_rules(bundle), reserve=1500, repair=repair,
                request_timeout=120,
            )
            proposed = {"items": [bound_identifiers(fix["answer"])]}
            corrections.append(fix["receipt_sha256"])
        elif bound:
            locator, oracle_prefix, oracle_suffix = bound
            interfaces = {entry["id"] for entry in bundle.get("handoff", {}).get("design", {}).get("interfaces", [])}
            names = bound_citation_symbols(row, mat["code"], oracle_suffix, interfaces)
            symbol_fields = {f"symbol_{i}": exact for i, (_, exact) in enumerate(names, 1)}

            def bound_row(answer):
                result = {**row, "authority": answer["authority"],
                          "oracle": oracle_prefix + answer["oracle_locator"] + oracle_suffix}
                for i, (wrong, _) in enumerate(names, 1):
                    for field in ("response", "oracle"):
                        result[field] = re.sub(rf"\b{re.escape(wrong)}\b", answer["symbols"][f"symbol_{i}"], result[field])
                return result

            def verify_citations(answer):
                if (any(answer[key] != locator for key in ("authority", "oracle_locator"))
                        or answer.get("symbols", {}) != symbol_fields):
                    return ["SWE3_USPEC_CITATION_BINDING:use the verified operation excerpt in both fields"]
                return verify_rows({"items": [bound_row(answer)]})

            choice = {"type": "string", "enum": [locator]}
            fields = {"authority": choice, "oracle_locator": choice}
            binding = tasks.source("exact-operation-locator", locator)
            prompt = ("Bind the authority and oracle citation to the exact supplied operation excerpt. "
                      "The obligation, parent allocation and oracle observation text stay fixed.")
            if names:
                fields["symbols"] = tasks.obj(**{key: {"type": "string", "enum": [value]} for key, value in symbol_fields.items()})
                symbols = {key: {"prior": wrong, "exact": exact} for key, (wrong, exact) in zip(symbol_fields, names)}
                binding = tasks.source("exact-source-binding", {"locator": locator, "symbols": symbols})
                prompt += (" Bind each listed spelling to its exact delivered or approved architecture name."
                           if interfaces.intersection(symbol_fields.values())
                           else " Bind each listed spelling to its exact delivered name.")
            fix = runner.perform(
                "author", f"bind-uspec-citations-{op}-{index}", prompt,
                [*material, tasks.source("item-to-correct", row), binding],
                tasks.obj(**fields), verify_citations,
                criteria=author_rules(bundle), repair=repair,
            )
            proposed = {"items": [bound_row(fix["answer"])]}
            corrections.append(fix["receipt_sha256"])
        elif ({"SWE3_USPEC_AUTHORITY_UNRESOLVED", "SWE3_USPEC_ORACLE_REFERENCE"} <= issue_types
              <= {"SWE3_USPEC_AUTHORITY_UNRESOLVED", "SWE3_USPEC_ORACLE_REFERENCE", "SWE3_VENDOR_IDENTIFIER"}
              and (support := bound_support_citation_pair(row, mat.get("code")))
              and not verify_rows({"items": [{**row, **support[1]}]})):
            target, corrected_fields = support

            def verify_support_citation(answer):
                if answer != {"locator": target}:
                    return ["SWE3_USPEC_CITATION_BINDING:confirm the verified header locator for both citations"]
                return verify_rows({"items": [{**row, **corrected_fields}]})

            fix = runner.perform(
                "author", f"bind-uspec-support-citation-{op}-{index}",
                "Confirm the exact delivered header locator that supports the two assigned source references. "
                "The factory replaces only those two citations and preserves the other evidence and obligation."
                + (" It also binds the same misspelled C symbol in the affected clause."
                   if {"condition", "response"}.intersection(corrected_fields) else ""),
                [*material, tasks.source("item-to-correct", row), tasks.source("verified-header-locator", target)],
                tasks.obj(locator={"type": "string", "enum": [target]}), verify_support_citation,
                criteria=author_rules(bundle), reserve=1500, repair=repair,
            )
            proposed = {"items": [{**row, **corrected_fields}]}
            corrections.append(fix["receipt_sha256"])
        elif issue_types == {"SWE3_USPEC_AUTHORITY_UNRESOLVED", "SWE3_USPEC_ORACLE_REFERENCE"}:
            def verify_citation_fields(answer):
                return verify_rows({"items": [{**row, **answer}]})

            retry = {}
            if isinstance(runner, tasks.TaskRunner) and (code := mat.get("code")):
                retry = {
                    "verified_retry": lambda draft, pending: bound_paired_operation_case(bundle, op, code, draft, pending),
                    "verified_retry_sources": [tasks.source(code["path"] + "#" + code["locator"], code["text"])],
                }
            fix = runner.perform(
                "author",
                f"correct-uspec-citation-fields-{op}-{index}",
                "Correct the authority and oracle fields for this existing obligation. Use the exact supplied "
                "source locator and preserve the applicable build and supported observation. For build-dependent "
                "macros, cite the active definition for that build. For an assertion compiled out, observe "
                "the absence of predicate evaluation or assertion handling with supported inputs. Do not prescribe "
                "a runtime result for an unsupported pointer or instance. Preserve the existing EARS statement and parents.",
                [*material, tasks.source("item-to-correct", row), tasks.source("failed-citation-checks", problems)],
                tasks.obj(authority=T, oracle=T),
                verify_citation_fields,
                criteria=author_rules(bundle),
                reserve=1500,
                repair=repair,
                request_timeout=tasks.SCOPED_AUTHOR_REPAIR_TIMEOUT,
                **retry,
            )
            proposed = {"items": [{**row, **fix["answer"]}]}
            corrections.append(fix["receipt_sha256"])
        elif scenario and issue_types == {"SWE3_USPEC_AUTHORITY_UNRESOLVED", "SWE3_USPEC_ARCHITECTURE_TRACE"}:
            def verify_scenario_source(answer):
                return verify_rows({"items": [{**row, **answer}]})

            fix = runner.perform(
                "author", f"attribute-uspec-scenario-{op}-{index}",
                "Correct only the authority field. Cite the approved architecture scenario and the supplied source "
                "locator that supports this observation. Correct or omit an unresolved interface reference as the "
                "applicable evidence warrants. Keep the existing statement, observation, and parent links.",
                [*material, tasks.source("prior-authority", row["authority"]),
                 tasks.source("approved-scenario", scenario), tasks.source("failed-authority-checks", problems)],
                tasks.obj(authority=T), verify_scenario_source, criteria=author_rules(bundle), reserve=1500, repair=repair,
            )
            proposed = {"items": [{**row, **fix["answer"]}]}
            corrections.append(fix["receipt_sha256"])
        elif ((binding := bound_digest_authority_locator(row["authority"], mat.get("code"), problems))
              and not verify_rows({"items": [{**row, "authority": binding[1]}]})):
            exact, authority = binding

            def verify_bound_authority(answer):
                if answer != {"locator": exact}:
                    return ["SWE3_USPEC_CITATION_BINDING:confirm the digest-verified operation locator"]
                return verify_rows({"items": [{**row, "authority": authority}]})

            fix = runner.perform(
                "author", f"bind-uspec-authority-locator-{op}-{index}",
                "Confirm the delivered operation locator verified by the existing excerpt digest. "
                "The factory changes only that citation and retains the statement, oracle and allocation.",
                [tasks.source("prior-authority", row["authority"]),
                 tasks.source("verified-operation-locator", {"locator": exact, "excerpt": mat["code"]["text"]})],
                tasks.obj(locator={"type": "string", "enum": [exact]}), verify_bound_authority,
                criteria=author_rules(bundle), reserve=1500, repair=repair, request_timeout=120,
            )
            proposed = {"items": [{**row, "authority": authority}]}
            corrections.append(fix["receipt_sha256"])
        elif problems and all(issue.startswith("SWE3_USPEC_AUTHORITY_UNRESOLVED:") for issue in problems):
            known_interfaces = {entry["id"] for entry in bundle.get("handoff", {}).get("design", {}).get("interfaces", [])}

            def bound_authority(answer):
                return retain_architecture_authority(row["authority"], answer["authority"], scenario, known_interfaces,
                                                     derived=bool(direct and not parents))

            def verify_authority_scope(answer):
                return verify_rows({"items": [{**row, "authority": bound_authority(answer)}]})

            retry = {}
            if isinstance(runner, tasks.TaskRunner):
                retry["verified_retry"] = lambda draft, pending: bound_ranged_authority_case(
                    op, mat.get("code"), draft, pending, bundle=bundle,
                )
            fix = runner.perform(
                "author",
                f"attribute-uspec-{op}-{index}",
                "Name the exact supplied source and locator that supports this USPEC's behavior. Return the authority field only.",
                [*material, tasks.source("item-to-correct", row), tasks.source("failed-authority-check", problems)],
                tasks.obj(authority=T),
                verify_authority_scope,
                criteria=author_rules(bundle),
                repair=repair,
                **retry,
            )
            proposed = {"items": [{**row, "authority": bound_authority(fix["answer"])}]}
            corrections.append(fix["receipt_sha256"])
        elif problems and all(issue.startswith("SWE3_USPEC_RESPONSE_DELIMITER:") for issue in problems):
            clean_response = SPECIFICATION_RESPONSE_DELIMITER.sub("", row["response"]).strip().rstrip(".").rstrip()

            def verify_response(answer):
                submitted = answer["response"].strip().rstrip(".").rstrip()
                if submitted != clean_response:
                    return ["SWE3_USPEC_RESPONSE_SCOPE:remove only the trailing transport delimiters"]
                return verify_rows({"items": [{**row, "response": answer["response"]}]})

            fix = runner.perform(
                "author",
                f"correct-uspec-response-{op}-{index}",
                "Return only the response of this obligation with the trailing stray JSON delimiters removed. "
                "Preserve the authored behavior and exact identifiers.",
                [tasks.source("response-to-correct", row["response"]), tasks.source("failed-response-check", problems)],
                tasks.obj(response=T),
                verify_response,
                repair=repair,
            )
            proposed = {"items": [{**row, "response": fix["answer"]["response"]}]}
            corrections.append(fix["receipt_sha256"])
        elif problems and all(issue.startswith(("SWE3_USPEC_ORACLE_REFERENCE:", "SWE3_USPEC_ORACLE_BIT_CHANGE:"))
                              for issue in problems):
            binding = assertion_oracle_binding(row, mat) if issue_types == {"SWE3_USPEC_ORACLE_REFERENCE"} else None
            oracle = None
            if binding:
                previous_reference, source_reference = binding
                candidate = row["oracle"].replace(previous_reference, source_reference, 1)
                if not verify_rows({"items": [{**row, "oracle": candidate}]}):
                    oracle = candidate
            if oracle is not None:
                def verify_assertion_source(answer):
                    if answer["locator"] != source_reference:
                        return ["SWE3_USPEC_ASSERTION_CITATION:select the sealed definition for the selected variant"]
                    return verify_rows({"items": [{**row, "oracle": oracle}]})

                fix = runner.perform(
                    "author", f"bind-uspec-assertion-oracle-{op}-{index}",
                    "Confirm the exact delivered macro definition for this explicitly selected variant. "
                    "Preserve the observation, applicability, condition and requirement trace.",
                    [tasks.source("prior-oracle-reference", previous_reference),
                     tasks.source("verified-assertion-locator", source_reference)],
                    tasks.obj(locator={"type": "string", "enum": [source_reference]}),
                    verify_assertion_source, criteria=author_rules(bundle), reserve=1500, repair=repair,
                )
            else:
                def verify_oracle(answer):
                    return verify_rows({"items": [{**row, "oracle": answer["oracle"]}]})

                retry = {}
                if isinstance(runner, tasks.TaskRunner):
                    retry["verified_retry"] = lambda draft, pending: (
                        bound_oracle_operation_separator(op, mat.get("code"), draft, pending)
                        or bound_guarded_clear_oracle(op, mat.get("code"), row, draft, pending)
                    )
                fix = runner.perform(
                    "author",
                    f"correct-uspec-oracle-{op}-{index}",
                    "Correct the cited source or expected bit outcome in this test oracle using the supplied evidence. "
                    "Preserve the observation point and all supported expected results.",
                    [*material, tasks.source("oracle-to-correct", row["oracle"]), tasks.source("failed-oracle-check", problems)],
                    tasks.obj(oracle=T),
                    verify_oracle,
                    criteria=author_rules(bundle),
                    reserve=1500,
                    repair=repair,
                    **retry,
                )
                oracle = fix["answer"]["oracle"]
            proposed = {"items": [{**row, "oracle": oracle}]}
            corrections.append(fix["receipt_sha256"])
        elif issue_types == {"SWE3_USPEC_REGISTER_SCOPE"} and (fields := register_scope_fields(bundle, op, row)):
            rule = swe3_module.rules(bundle)["register_scope"]
            registers = sorted(register_scope(bundle, op, rule))

            def verify_register_scope(answer):
                scope_issues = [
                    f"SWE3_USPEC_REGISTER_SCOPE:{field}:{issue.split(':', 1)[1]}"
                    for field in fields
                    for issue in register_scope_issues(bundle, op, {"statement": answer[field], "oracle": ""})
                ]
                if scope_issues:
                    return scope_issues
                return verify_rows({"items": [{**row, **answer}]})

            retry = {}
            if isinstance(runner, tasks.TaskRunner):
                retry["verified_retry"] = lambda draft, pending: bound_register_oracle_operation_case(
                    bundle, op, mat.get("code"), draft, pending,
                )
            fix = runner.perform(
                "author",
                f"correct-uspec-register-scope-{op}-{index}",
                "Return only the requested fields for this one obligation. Remove every out-of-scope register "
                "reference from those fields, including register ranges and explanations of excluded registers. "
                "Use the supplied permitted register names only where relevant to the delivered behavior. "
                "For a no-access obligation, observe access by the delivered function itself. Use neither added "
                "register reads nor a before-and-after observation spanning other code. Keep the existing behavior, "
                "form, authority and requirement trace.",
                [*material, tasks.source("item-to-correct", row), tasks.source("failed-register-checks", problems),
                 tasks.source("documented-register-scope", registers)],
                tasks.obj(**fields),
                verify_register_scope,
                criteria=author_rules(bundle),
                reserve=1500,
                repair=repair,
                **retry,
            )
            proposed = {"items": [{**row, **fix["answer"]}]}
            corrections.append(fix["receipt_sha256"])
        elif problems and all(issue.startswith("SWE3_USPEC_REGISTER_MASK:") for issue in problems):
            choices = specification_mask_choices(spec_item(op, row), mat.get("code"))
            schema = tasks.obj(**{name: {"type": "string", "enum": known} for name, known in choices.items()})

            def verify_masks(replacements):
                return verify_rows({"items": [apply_specification_masks(row, replacements)]})

            fix = runner.perform(
                "author",
                f"bind-uspec-masks-{op}-{index}",
                "Select the exact vendor symbol corresponding to each misspelled mask in this single obligation. "
                "Use the supplied C excerpt, the meaning of each condition and its test oracle. "
                "The factory applies the selected symbols without rewriting the obligation.",
                [*material, tasks.source("item-to-correct", row), tasks.source("permitted-register-masks", choices)],
                schema,
                verify_masks,
                criteria=author_rules(bundle),
                reserve=1500,
                repair=repair,
            )
            proposed = {"items": [apply_specification_masks(row, fix["answer"])]}
            corrections.append(fix["receipt_sha256"])
        elif issue_types == {"SWE3_USPEC_REGISTER_CLEAR_MASK"}:
            claims = register_clear_claims(bundle, op, row)
            expected = {(claim["register"], claim["expected_mask"]) for claim in claims}

            def verify_clear_mask(answer):
                revised = {**row, **answer}
                proven = {(claim["register"], claim["expected_mask"])
                          for claim in register_clear_claims(bundle, op, revised) if claim["correct"]}
                issues = verify_rows({"items": [revised]})
                issues.extend("SWE3_USPEC_REGISTER_CLEAR_MASK:" + register + ":keep the verified zero-mask check " + mask
                              for register, mask in sorted(expected - proven))
                return issues

            task = f"correct-uspec-clear-mask-{op}-{index}"
            instructions = (
                "Correct the response and test oracle for this single register-clear obligation. "
                "Use the supplied physical bit positions and exact zero masks at the identified write. "
                "Later branches may write the register again, so observe this write within the operation. "
                "Keep each original field group in the oracle with its exact mask and field names. "
                "Give only the response and oracle for this behavior."
            )
            sources = [*material, tasks.source("item-to-correct", row), tasks.source(REGISTER_CLEAR_EVIDENCE, claims)]
            schema = tasks.obj(response=T, oracle=T)
            settings = {"criteria": author_rules(bundle), "reserve": 1500, "repair": repair}
            phrasing = bound_register_clear_response(row["response"], claims)
            previous = None
            if phrasing is not None and isinstance(runner, tasks.TaskRunner):
                previous = runner.perform(
                    "author", task, instructions, sources, schema,
                    lambda answer: verify_clear_mask({**answer, "response": phrasing}),
                    proposal_only=True, **settings,
                )
            if previous:
                oracle = previous["answer"]["oracle"]
                fix = runner.perform(
                    "author", task + "-response",
                    "Select the supplied bare response. The factory inserts the single EARS 'shall'. "
                    "The already checked test observation, its masks and the requirement trace are preserved.",
                    [tasks.source("prior-oracle-proposal", {"sha256": previous["proposal_sha256"], "oracle": oracle}),
                     tasks.source("source-bound-response", phrasing)],
                    tasks.obj(response={"type": "string", "enum": [phrasing]}),
                    lambda answer: (verify_clear_mask({**answer, "oracle": oracle}) if answer["response"] == phrasing
                                    else ["SWE3_USPEC_CLEAR_RESPONSE:select the supplied source-bound response"]),
                    **settings,
                )
                proposed = {"items": [{**row, **fix["answer"], "oracle": oracle}]}
            else:
                fix = runner.perform("author", task, instructions, sources, schema, verify_clear_mask, **settings)
                proposed = {"items": [{**row, **fix["answer"]}]}
            corrections.append(fix["receipt_sha256"])
        elif issue_types == {"SWE3_USPEC_REGISTER_FIELD_MASK"}:
            claims = [claim for claim in register_field_oracles(bundle, mat.get("code"), row) if not claim["correct"]]
            keys = [f"check_{number}" for number in range(1, len(claims) + 1)]
            expected = {key: claim["expected_mask"] for key, claim in zip(keys, claims)}

            def bound_oracle(answer):
                oracle = row["oracle"]
                for key, claim in reversed(list(zip(keys, claims))):
                    start, end = claim["mask_span"]
                    oracle = oracle[:start] + answer[key] + oracle[end:]
                return {**row, "oracle": oracle}

            def verify_field_masks(answer):
                if answer != expected or not answer:
                    return ["SWE3_USPEC_REGISTER_FIELD_MASK:use each source-verified mask at its bound observation"]
                return verify_rows({"items": [bound_oracle(answer)]})

            fix = runner.perform(
                "author", f"bind-uspec-field-masks-{op}-{index}",
                "Select the exact verified field mask for each listed observation in this obligation. "
                "The factory applies the selected literals to their bound locations without changing the observation.",
                [tasks.source("item-to-correct", row), tasks.source(REGISTER_FIELD_EVIDENCE, dict(zip(keys, claims)))],
                tasks.obj(**{key: {"enum": [mask]} for key, mask in expected.items()}),
                verify_field_masks, criteria=author_rules(bundle), reserve=1500, repair=repair,
            )
            proposed = {"items": [bound_oracle(fix["answer"])]}
            corrections.append(fix["receipt_sha256"])
        elif scope := reference_repair_scope(
            row, problems, register_scope_fields(bundle, op, row, mat.get("code"))
            if issue_types & {"SWE3_USPEC_REGISTER_SCOPE", "SWE3_USPEC_REGISTER_MAP_ACCESS"} else (),
        ):
            def verify_references(answer):
                if set(answer) != scope.keys():
                    return ["SWE3_USPEC_REFERENCE_REPAIR_SCOPE:change only the listed citations or exact identifiers"]
                restored = expand_reference_identifiers(row, answer, scope)
                if any(
                    names is not None and not identifier_changes_only(row[field], restored[field], names)
                    for field, names in scope.items()
                ):
                    return ["SWE3_USPEC_REFERENCE_REPAIR_SCOPE:change only the listed citations or exact identifiers"]
                return verify_rows({"items": [{**row, **restored}]})

            register_guidance = (
                " Use only registers supported for the operation. For a no-access check, observe the "
                "delivered function's accesses without adding register reads."
                if issue_types & {"SWE3_USPEC_REGISTER_SCOPE", "SWE3_USPEC_REGISTER_MAP_ACCESS"} else ""
            )
            assertion_guidance = (
                " The supplied predicate excludes the claimed input range. Correct the condition using the "
                "delivered predicate and retain the runtime behavior of the approved assertion configuration."
                if "SWE3_USPEC_ASSERTION_PREDICATE" in issue_types else ""
            )
            if "SWE3_USPEC_REGISTER_MAP_ACCESS" in issue_types:
                register_guidance += " Replace the unsupported access claim and its test steps using the supplied register map and C path."
            retry = {}
            if isinstance(runner, tasks.TaskRunner):
                def verify_reference_bindings(draft, pending):
                    code = mat.get("code")
                    exact = (bound_unranged_operation_authority(bundle, op, code, draft, pending)
                             or bound_split_operation_authority(bundle, op, code, draft, pending)
                             or bound_ranged_operation_authority(bundle, op, code, draft, pending))
                    if exact:
                        interfaces = {entry["id"] for entry in bundle.get("handoff", {}).get("design", {}).get("interfaces", [])}
                        authority = retain_architecture_authority(row["authority"], exact, scenario, interfaces,
                                                                 derived=bool(direct and not parents))
                        return {**draft, "authority": authority}
                    return bound_paired_operation_case(bundle, op, code, draft, pending)

                retry["verified_retry"] = verify_reference_bindings
            task = f"correct-uspec-references-{op}-{index}"
            instructions = (
                "Correct only the listed source references using the sealed evidence. For an identifier-only field, "
                "replace just the listed names with their exact source spelling. Preserve the existing observation and "
                "behavior. The factory applies the repaired fields to the existing obligation and checks it again."
                + register_guidance + assertion_guidance
            )
            evidence = [*material, tasks.source("fields-to-correct", {field: row[field] for field in scope}),
                        tasks.source("identifier-only-fields", {field: sorted(names) for field, names in scope.items() if names is not None}),
                        tasks.source("failed-reference-checks", problems)]
            fields = {field: T for field in sorted(scope)}
            options = {"criteria": author_rules(bundle), "reserve": 1500, "repair": repair,
                       "request_timeout": tasks.SCOPED_AUTHOR_REPAIR_TIMEOUT, **retry}
            choices = reference_identifier_choices(scope, problems, mat.get("code"))
            fix = None
            if choices and isinstance(runner, tasks.TaskRunner):
                fix = runner.perform("author", task, instructions, evidence, tasks.obj(**fields), verify_references,
                                     receipt_only=True, **options)
            if fix is None:
                if choices:
                    instructions += (" For each field listing a single accepted identifier, return only that identifier. "
                                     "The factory replaces its occurrences in the existing field and keeps the remaining text exactly.")
                    fields.update({field: {"type": "string", "enum": [exact]} for field, exact in choices.items()})
                fix = runner.perform("author", task, instructions, evidence, tasks.obj(**fields), verify_references, **options)
            proposed = {"items": [{**row, **expand_reference_identifiers(row, fix["answer"], scope)}]}
            corrections.append(fix["receipt_sha256"])
        elif problems:
            align_trace = bool(parents and EMPTY_TRACE_CLAIM.search(row["authority"]))
            trace_only = align_trace and issue_types == {"SWE3_USPEC_DIRECT_TRACE"}
            required_parents = parents
            if align_trace:
                other_items = [*items, *(other for other in drafts[index:]
                                         if not unsupported_specification_scope(other, op, mat, unsupported_invocation))]
                required_parents = parents - {parent for other in other_items for parent in other["requirements"]}
            build_variant_scope = "SWE3_USPEC_BUILD_VARIANTS" in issue_types
            scoped = trace_only or (not split_actions and not build_variant_scope and bool(issue_types.intersection({
                "SWE3_USPEC_FORM", "SWE3_USPEC_CONDITION", "SWE3_USPEC_PRECONDITION_STATUS",
                "SWE3_USPEC_SCHEMA_PLACEHOLDER", "SWE3_USPEC_ASSERTION_BUILD_SCOPE", "SWE3_USPEC_EVENT_TEST_ISOLATION",
                "SWE3_USPEC_WEAK_CALLBACK_EFFECT", "SWE3_USPEC_PRESERVATION_PRECONDITION",
            })) and not any("EARS_NOT_ATOMIC" in issue for issue in problems))
            amendment = tasks.array(spec_item_schema(parents), 2 if split_actions else 1)
            if scoped:
                amendment["maxItems"] = 1

            def verify_amendment(answer):
                if split_actions and len(answer["items"]) < 2:
                    return ["SWE3_USPEC_AMENDMENT_SCOPE:preserve the separate observable actions as separate obligations"]
                if scoped and len(answer["items"]) != 1:
                    return ["SWE3_USPEC_AMENDMENT_SCOPE:fix the assigned obligation without introducing other behaviors"]
                if align_trace:
                    selected = {parent for item in answer["items"] for parent in item["requirements"]}
                    if not required_parents <= selected <= parents:
                        return ["SWE3_USPEC_DIRECT_TRACE:preserve the operation's approved parent coverage"]
                    if trace_only and any(answer["items"][0][field] != row[field]
                                          for field in ("form", "condition", "response", "oracle")):
                        return ["SWE3_USPEC_AMENDMENT_SCOPE:change only the requirement links and authority"]
                    return verify_rows(answer, selected)
                return verify_rows(answer)

            scope = (
                "Return exactly one corrected obligation for the original action. Keep other obligations out of this correction. "
                if scoped else "Split separate supported actions into independently testable items, each with its own oracle. "
            )
            if split_actions:
                scope += ("Use the source-backed guard for each action. Preserve ordering that affects verification. "
                          "Keep conditional effects in their own branch and retain the original requirements trace. ")
            if build_variant_scope:
                scope += ("Give each supported build variant a distinct condition and its own test oracle. "
                          "Use the approved configuration to decide which variants belong in the specification. ")
            correction_sources = []
            parent_scope = "Preserve all its supported behavior and parents. "
            if align_trace:
                parent_scope = (
                    "Align its authority and requirement links with the approved allocation. "
                    "Keep every required parent listed in the correction evidence. An architecture-derived "
                    "obligation with no direct parent must cite its approved scenario. "
                )
                correction_sources.append(tasks.source("required-direct-parents", sorted(required_parents)))
            if "SWE3_USPEC_REGISTER_CLEAR_MASK" in issue_types:
                correction_sources.append(tasks.source(REGISTER_CLEAR_EVIDENCE, register_clear_claims(bundle, op, row)))
            if "SWE3_USPEC_REGISTER_FIELD_MASK" in issue_types:
                correction_sources.append(tasks.source(REGISTER_FIELD_EVIDENCE, register_field_oracles(bundle, mat.get("code"), row)))
            if "SWE3_USPEC_WEAK_CALLBACK_EFFECT" in issue_types:
                evidence = weak_callback_claim(bundle, op, spec_item(op, row))
                correction_sources.append(tasks.source(WEAK_CALLBACK_EVIDENCE, evidence))
                scope += (f"Verify only the delivered weak function body at {evidence['path']}#{evidence['locator']}. "
                          "Leave the caller's dispatch, application overrides, and their hardware or locking effects outside this obligation. ")
            task = f"amend-uspec-{op}-{index}"
            instructions = (
                f"Correct only this proposed obligation for {op}. {parent_scope}{scope}"
                "Check the actual vendor code and hardware authority for each action. " + EARS_FORMAT
            )
            sources = [*material, tasks.source("item-to-correct", row), tasks.source("failed-checks", problems),
                       *correction_sources]
            schema = tasks.obj(items=amendment)
            rules = author_rules(bundle)
            fix = None
            needs_scenario = direct and scenario and not parents
            if needs_scenario and isinstance(runner, tasks.TaskRunner):
                fix = runner.perform("author", task, instructions, sources, schema, verify_amendment,
                                     criteria=rules, repair=repair, receipt_only=True)
            if fix is None:
                if needs_scenario:
                    instructions += " Cite the supplied approved architecture scenario in the authority of each derived clause."
                    sources.append(tasks.source("approved-architecture-scenario", scenario))
                retry = {}
                if isinstance(runner, tasks.TaskRunner):
                    retry["retry_fields"] = amendment_reference_retry_fields
                    retry["verified_retry"] = lambda draft, pending: (
                        bound_amendment_identifier_case(mat.get("code"), draft, pending)
                        or bound_amendment_source_aliases(op, mat.get("code"), draft, pending)
                        or bound_amendment_clause_join(op, mat.get("code"), draft, pending)
                        or bound_amendment_invocation_event(op, mat.get("code"), draft, pending)
                    )
                fix = runner.perform("author", task, instructions, sources, schema, verify_amendment,
                                     criteria=rules, repair=repair, **retry)
            proposed = fix["answer"]
            corrections.append(fix["receipt_sha256"])
        rendered = [spec_item(op, fields, mat.get("code")) for fields in proposed["items"]]
        items.extend(rendered)
        seen.update(item["statement"] for item in rendered)

    issues = specification_issues(op, direct, {"items": items}, scenario=scenario)
    issues.extend(direct_error_return_coverage_issues(op, mat["direct"], items, mat.get("code")))
    if issues:
        raise ValueError(f"SWE3_USPEC_ASSEMBLY:{op}:" + ",".join(issues[:4]))
    combined = {k: v for k, v in result.items() if k not in ("answer", "receipt_sha256")}
    combined.update(
        task="spec-" + op, authored_receipt=result["receipt_sha256"], correction_receipts=corrections, answer={"items": items}
    )
    key = {"proposal": result["receipt_sha256"], "corrections": corrections, "items": items}
    if excluded:
        combined["excluded_proposals"] = key["excluded_proposals"] = excluded
    combined["key"] = tasks.identity(key)
    receipt = {**combined, "receipt_sha256": tasks.identity(combined)}
    tasks.save(runner.run / "tasks" / combined["task"] / (combined["key"] + ".json"), receipt)
    return receipt


def unconnected_states(states, transitions):
    connected = {row[key] for row in transitions for key in ("source", "target")}
    return sorted(set(states) - connected)


def diagram_source(answer):
    """Keep authored PlantUML statements intact, with transport-independent physical lines."""
    if "states" in answer:
        if missing := unconnected_states(answer["states"], answer["transitions"]):
            raise ValueError(
                "SWE3_DIAGRAM_UNCONNECTED_STATES:"
                + ", ".join(missing)
                + ":connect each declared state through a source-supported transition"
            )
    if any(field in answer for field in ("elements", "participants", "states", "steps")):
        return diagrams.to_plantuml(answer)
    if "lines" not in answer:
        return answer["plantuml"]  # Previously accepted diagram receipts.
    lines = answer["lines"]
    for number, line in enumerate(lines, 1):
        prefix = f"SWE3_PLANTUML_LINE_{number}:"
        if "\n" in line or "\r" in line:
            raise ValueError(prefix + "place each physical PlantUML line in a separate array item")
        if re.search(r"^\s*(?:```|@(?:start|end)\w+)", line, re.I):
            raise ValueError(prefix + "supply body statements only; the publisher adds the diagram delimiters")
        if re.search(r"^\s*!|\[\[|<img:|%[a-z_]+\(", line, re.I):
            raise ValueError(prefix + "remove includes, preprocessing, images and hyperlinks; use a local declaration")
    return "\n".join(["@startuml", *lines, "@enduml", ""])


def state_transition_issues(transitions):
    filler = {"placeholder", "parameter", "tbd", "todo", "to be defined", "to be determined"}
    return [
        f"SWE3_DIAGRAM_STATE_TRANSITION_LABEL:{index}:describe the actual trigger, applicable guard and effect"
        for index, row in enumerate(transitions, 1)
        if " ".join(re.findall(r"[a-z0-9]+", row["relationship"].casefold())) in filler
        or not re.search(r"\w", row["relationship"])
    ]


def state_connection_issues(states, transitions, constants):
    """Keep every disconnected state independently actionable throughout retries."""
    issues = []
    for state in unconnected_states(states, transitions):
        members = [member for member, values in constants.items() if state in values]
        detail = (
            f" The delivered code assigns this value to {members[0]}. "
            "Show a transition or initialization for that member's own lifecycle."
            if len(members) == 1 else ""
        )
        issues.append(f"SWE3_DIAGRAM_UNCONNECTED_STATES:{state}:add a source-supported transition with its "
                      f"trigger, guard and effect.{detail}")
    return issues


def state_cross_member_issues(transitions, constants):
    """Keep writes to another member in the effect, outside this state transition's endpoints."""
    issues = []
    for row in transitions:
        start, end = row["source"], row["target"]
        start_members = [member for member, values in constants.items() if start in values]
        end_members = [member for member, values in constants.items() if end in values]
        if len(start_members) != 1 or len(end_members) != 1 or start_members == end_members:
            continue
        before, after = start_members[0], end_members[0]
        if (after, end) in DIAGRAM_ASSIGNMENT.findall(row["relationship"]):
            issues.append(f"SWE3_DIAGRAM_CROSS_MEMBER_TRANSITION:{start}:{end}:{start} belongs to {before} "
                          f"and {end} belongs to {after}. Record the {after} write as an effect on an actual "
                          f"{before} transition, or represent it in a separate {after} transition with a "
                          "source-supported origin. Preserve the operation, guards and written value.")
    return list(dict.fromkeys(issues))


def state_inventory_issues(names, operations, functions):
    """Keep operation and parameter names in transition labels and guards, where they belong."""
    prefix = commonprefix(sorted(operations)).rpartition("_")[0] if len(operations) > 1 else ""
    nonstates = set(operations)
    if prefix:
        nonstates.update(operation.removeprefix(prefix + "_") for operation in operations)
    nonstates.update(parameter["name"] for operation in operations
                     for parameter in functions.get(operation, {}).get("params", ()))
    return [f"SWE3_DIAGRAM_NONSTATE_DECLARATION:{name}:remove the API or parameter from the state inventory and "
            "use it in the transition label or guard when relevant"
            for name in sorted(set(names) & nonstates)]


def render_diagram(text, *, pinned_tool=None):
    """Render a single self-contained diagram under PlantUML's secure profile."""
    lines = text.strip().splitlines()
    if (
        len(lines) < 3
        or lines[0].strip() != "@startuml"
        or lines[-1].strip() != "@enduml"
        or text.count("@startuml") != 1
        or text.count("@enduml") != 1
        or re.search(r"(?im)^\s*!|\[\[|<img:|%[a-z_]+\(", text)
    ):
        raise ValueError("SWE3_DIAGRAM_NEEDS_ONE_SELF_CONTAINED_VIEW")
    if pinned_tool is not None:
        command, descriptors = pinned_tool
        run = subprocess.run([*command, "-failfast2", "-tsvg", "-pipe"], input=text.encode(),
                             capture_output=True, pass_fds=descriptors, timeout=100)
        if run.returncode:
            raise ValueError("SWE3_PLANTUML_RENDER_FAILED:" + run.stderr.decode(errors="replace").strip()[-320:])
        if b"<svg" not in run.stdout:
            raise ValueError("SWE3_PLANTUML_NO_SVG")
        return run.stdout
    jar = plantuml_jar()
    if jar is None:
        raise RuntimeError("PLANTUML_JAR_MISSING")
    with TemporaryDirectory(prefix="forge-swe3-view-") as work:
        path = Path(work) / "view.puml"
        path.write_text(text)
        tool = ["java", "-Djava.awt.headless=true", "-DPLANTUML_SECURITY_PROFILE=SECURE", "-Xmx384m", "-jar", str(jar)]
        run = subprocess.run([*tool, "-failfast2", "-tsvg", str(path)], cwd=work, capture_output=True, timeout=100)
        result = path.with_suffix(".svg")
        if run.returncode or not result.is_file():
            raise ValueError("SWE3_PLANTUML_RENDER_FAILED:" + run.stderr.decode(errors="replace").strip()[-320:])
        svg = result.read_bytes()
        if b"<svg" not in svg:
            raise ValueError("SWE3_PLANTUML_NO_SVG")
        return svg


def view_member_constants(bundle, contracts):
    values = defaultdict(set)
    for op in contracts:
        code = bundle["catalog"][op]
        for row in [code, *code.get("support", [])]:
            for member, value in MEMBER_CONSTANT.findall(strip_comments(row["text"])):
                values[member].add(value)
    return {member: sorted(choices) for member, choices in sorted(values.items())}


def diagram_constant_issues(plantuml, constants):
    issues = []
    for member, value in sorted(set(DIAGRAM_ASSIGNMENT.findall(unescape(plantuml)))):
        declared = constants.get(member, ())
        if value in declared:
            continue
        family = value.split("_", 2)[:2]
        applicable = [choice for choice in declared if choice.split("_", 2)[:2] == family]
        if not applicable:
            _, _, suffix = value.partition("_")
            same_suffix = [choice for choice in declared if choice.partition("_")[2] == suffix]
            if len(same_suffix) == 1:
                applicable = same_suffix
        if applicable:
            issues.append(f"SWE3_DIAGRAM_SOURCE_CONSTANT:{member}:{value}:use the exact applicable value from {', '.join(applicable)}")
    return issues


def sequence_constant_repair(prior, target, action, constants):
    """Resolve an exact label-only request against the sealed assignments for this sequence."""
    identifier = r"[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+"
    pair = rf"['\"]({identifier})['\"] (?:to|with) ['\"]({identifier})['\"]"
    if not re.fullmatch(rf"(?:Correct|Replace|Change) {pair}(?:(?:, | and ){pair})* "
                        rf"in the {re.escape(target)} PlantUML message labels\.?", action):
        return None
    requested = re.findall(pair, action)
    replacements = dict(requested)
    if len(replacements) != len(requested) or "messages" not in prior or "participants" not in prior:
        return None
    labels = []
    resolved = set()
    ids = re.compile(r"\b(?:" + "|".join(map(re.escape, replacements)) + r")\b")
    for row in prior["messages"]:
        message = row["message"]
        sites = []
        for match in DIAGRAM_ASSIGNMENT.finditer(message):
            member, old = match.groups()
            if old not in replacements:
                continue
            choices = constants.get(member, ())
            if old in choices or replacements[old] not in choices:
                return None
            sites.append(match.span(2))
            resolved.add(old)
        if sites != [match.span() for match in ids.finditer(message)]:
            return None
        labels.append({**row, "message": ids.sub(lambda match: replacements[match[0]], message)})
    if resolved != set(replacements):
        return None
    return {**prior, "messages": labels}, replacements


def view_pointer_types(bundle, contracts):
    types = defaultdict(set)
    for op in contracts:
        sig = bundle["functions"][op]
        declarations = [sig["returns"], *(row["type"] for row in sig["params"])]
        for declaration in declarations:
            for name in POINTER_TYPE.findall(declaration):
                types[name.replace("_", "").casefold()].add(name)
    return {key: next(iter(names)) for key, names in types.items() if len(names) == 1}


def diagram_type_issues(plantuml, canonical):
    issues = []
    for name in sorted(set(POINTER_TYPE.findall(unescape(plantuml)))):
        spelling = canonical.get(name.replace("_", "").casefold())
        if spelling and spelling != name:
            issues.append(f"SWE3_DIAGRAM_SOURCE_TYPE:{name}:use the delivered pointer type {spelling}")
    return issues


def bind_declared_pointer_types(elements, canonical):
    """Resolve unambiguous spelling variants in fixed static members before authoring relationships."""
    def bind(match):
        name = match[1]
        spelling = canonical.get(name.replace("_", "").casefold(), name)
        return spelling + match[0][len(name):]

    return [{**element, "members": [POINTER_TYPE.sub(bind, member) for member in element["members"]]}
            for element in elements]


@lru_cache(maxsize=8)
def sealed_typedef_facts(source, files):
    names, definitions, declarations_by_name = set(), {}, defaultdict(list)
    for path, digest in files:
        raw = input_file(source, path).read_bytes()
        if sha256_bytes(raw) != digest:
            raise ValueError(f"SWE3_VENDOR_SOURCE_CHANGED:{path}")
        text = raw.decode("utf-8")
        lines, code = text.splitlines(), strip_comments(text)
        names.update(TYPEDEF_NAME.findall(code))
        for match in TYPEDEF_BODY.finditer(code):
            name, body = match["name"], match["body"]
            start = code.count("\n", 0, match.start())
            end = start + match[0].count("\n")
            declaration = {"kind": match["kind"], "body": body, "body_line": code.count("\n", 0, match.start("body")),
                           "path": path, "sha256": digest, "lines": lines[start:end + 1], "start": start}
            declarations_by_name[name].append(declaration)
            if not TYPEDEF_NAME.fullmatch(name):
                continue
            fields = sorted(set(TYPEDEF_FIELD.findall(body)))
            enumerators = sorted(set(re.findall(r"^\s*([A-Z][A-Z0-9_]+)\s*=", body, re.M)))
            declarations = sorted({" ".join(field.split()) for field in TYPED_DECLARATION.findall(body)})
            if fields or enumerators or declarations:
                definitions.setdefault(name, []).append({
                    "path": path, "fields": fields, "enumerators": enumerators, "declarations": declarations,
                })
    return frozenset(names), definitions, declarations_by_name


def typedef_source(declaration, locator, lines):
    return {"path": declaration["path"], "sha256": declaration["sha256"], "locator": locator, "text": "\n".join(lines)}


def enum_return_evidence(bundle, op):
    """Resolve nonconventional enum aliases and directly returned struct members from sealed declarations."""
    signature = bundle.get("functions", {}).get(op, {})
    name = signature.get("returns", "")
    if "source" not in bundle or not C_IDENTIFIER.fullmatch(name) or TYPEDEF_NAME.fullmatch(name):
        return {}
    files = tuple(sorted((f["path"], f["sha256"]) for f in bundle["delivery"]["files"] if f["path"].endswith((".h", ".c"))))
    _, _, declarations = sealed_typedef_facts(bundle["source"], files)
    candidates = declarations.get(name, ())
    if len(candidates) != 1 or candidates[0]["kind"] != "enum":
        return {}
    enum, = candidates
    first, last = enum["start"] + 1, enum["start"] + len(enum["lines"])
    values = _split_top(enum["body"])
    matches = [re.fullmatch(r"([A-Za-z_]\w*)(?:\s*=\s*.+)?", value, re.S) for value in values]
    if not matches or None in matches:
        return {}
    enumerators = sorted({match[1] for match in matches})
    evidence = {"name": name, "enumerators": enumerators,
                "sources": [typedef_source(enum, f"{name}:L{first}-L{last}", enum["lines"])]}
    code = strip_comments(bundle["catalog"][op]["text"])
    returned = re.findall(r"\breturn\s+([A-Za-z_]\w*)\s*->\s*([A-Za-z_]\w*)\s*;", code)
    if len(returned) != 1:
        return evidence
    pointer, field = returned[0]
    parameter = next((p for p in signature["params"] if p["name"] == pointer), {})
    qualified_pointer = re.fullmatch(r"\s*(?:(?:const|volatile)\s+)*([A-Za-z_]\w*)\s*\*\s*", parameter.get("type", ""))
    if not qualified_pointer:
        return evidence
    record_name = qualified_pointer[1]
    records = declarations.get(record_name, ())
    if len(records) != 1 or records[0]["kind"] != "struct":
        return evidence
    record, = records
    member = re.search(rf"(?m)^[ \t]*((?:(?:const|volatile|__IO|__I|__O|__IM|__OM|__IOM)\s+)*{name}\s+{field})\s*;",
                       record["body"])
    if member:
        index = record["body_line"] + record["body"].count("\n", 0, member.start())
        locator = f"{record_name}.{field}:L{index + 1}-L{index + 1}"
        line = record["lines"][index - record["start"]]
        evidence["sources"].append(typedef_source(record, locator, [line]))
        evidence["member"] = {"record": record_name, "name": field, "declaration": " ".join(member[1].split()),
                              "path": record["path"]}
    return evidence


def static_type_evidence(bundle, signatures):
    if not bundle or "source" not in bundle:
        return None, {}
    files = tuple(sorted((f["path"], f["sha256"]) for f in bundle["delivery"]["files"]
                         if f["path"].endswith((".h", ".c"))))
    known, declarations, _ = sealed_typedef_facts(bundle["source"], files)
    roots = {name for signature in signatures.values()
             for part in [signature["returns"], *(param["type"] for param in signature["params"])]
             for name in TYPEDEF_NAME.findall(part)}
    fields = {field_type for name in roots for definition in declarations.get(name, [])
              for field_type, _ in definition["fields"]}
    selected = {name: declarations.get(name, []) for name in sorted(roots | fields)}
    for op in signatures:
        evidence = enum_return_evidence(bundle, op)
        if not evidence:
            continue
        name, source = evidence["name"], evidence["sources"][0]
        selected[name] = [{"path": source["path"], "fields": [], "declarations": [], "enumerators": evidence["enumerators"]}]
        if member := evidence.get("member"):
            variants = selected.get(member["record"], []) or [
                {"path": member["path"], "fields": [], "declarations": [], "enumerators": []}
            ]
            selected[member["record"]] = [
                {**row, "fields": sorted(set(row["fields"]) | {(name, member["name"])}),
                 "declarations": sorted(set(row["declarations"]) | {member["declaration"]})}
                if row["path"] == member["path"] else row for row in variants
            ]
    return known | frozenset(selected), selected


def static_typedef_issues(text, known):
    return [
        f"SWE3_DIAGRAM_UNDECLARED_TYPE:{name}:use the exact typedef in the sealed source"
        for name in sorted(set(TYPEDEF_NAME.findall(unescape(text))) - known)
    ]


def static_vendor_issues(bundle, operations, text):
    families = {match[1]: op for op in operations if (match := re.match(r"(?:HAL|LL)_([A-Z0-9]+)_", op))}
    return sorted({issue for op in families.values() for issue in vendor_identifier_issues(bundle, op, text)
                   if not TYPEDEF_NAME.fullmatch(issue.split(":", 2)[1])})


@lru_cache(maxsize=8)
def sealed_family_macros(source, delivery, family):
    directive = re.compile(rf"(?m)^[ \t]*#[ \t]*define[ \t]+({re.escape(family)}_[A-Za-z0-9_]+)\b")
    names = set()
    for path, digest in delivery:
        raw = input_file(source, path).read_bytes()
        if sha256_bytes(raw) != digest:
            raise ValueError(f"SWE3_VENDOR_SOURCE_CHANGED:{path}")
        names.update(directive.findall(strip_comments(raw.decode("utf-8"))))
    return frozenset(names)


def static_identifier_bindings(bundle, operations, typedefs):
    """Resolve only unambiguous orthographic forms of sealed C identifiers."""
    if typedefs is None:
        return {}
    delivery = tuple(sorted((f["path"], f["sha256"]) for f in bundle["delivery"]["files"]
                            if f["path"].endswith((".h", ".c"))))
    layers = {match.groups() for op in operations if (match := re.match(r"(HAL|LL)_([A-Z0-9]+)_", op))}
    names = set(typedefs)
    layer_aliases = defaultdict(set)
    for layer, family in sorted(layers):
        names.update(sealed_vendor_identifiers(bundle["source"], delivery, family)[1])
        macros = sealed_family_macros(bundle["source"], delivery, family)
        names.update(macros)
        for name in macros | {name for name in typedefs if name.startswith(f"{family}_")}:
            layer_aliases[(layer + name).replace("_", "").casefold()].add(name)
    groups = defaultdict(set)
    for name in names:
        groups[name.replace("_", "").casefold()].add(name)
    for key, names in layer_aliases.items():
        if key not in groups:
            groups[key] = names
    return {key: next(iter(names)) for key, names in groups.items() if len(names) == 1}


def bind_static_identifiers(text, identifiers):
    return re.sub(r"\b[A-Za-z_]\w*\b", lambda m: identifiers.get(m[0].replace("_", "").casefold(), m[0]), text)


def c_declaration_tokens(declaration):
    return re.findall(r"\w+|[^\w\s]", declaration.strip().removesuffix(";"))


def bind_static_elements(elements, types, identifiers, source_elements=()):
    nodes = [
        {**node, "name": bind_static_identifiers(node["name"], identifiers),
         "members": [bind_static_identifiers(member, identifiers) for member in node["members"]]}
        for node in bind_declared_pointer_types(elements, types)
    ]
    if not source_elements:
        return nodes
    unit, *declarations = source_elements
    operations = {node["name"]: c_declaration_tokens(node["members"][0]) for node in declarations
                  if node["kind"] == "operation" and len(node["members"]) == 1}
    additional = []
    for node in nodes:
        name = node["name"]
        operation = name.replace(".", "_")
        if node["kind"] == "unit" and not node["members"] and operation in operations:
            # SWU identifiers and delivered function identifiers are distinct. An
            # empty extra node named after a function adds no structural content.
            continue
        if node["kind"] == "helper" and operation in operations:
            members = node["members"]
            if name != operation:
                alias = rf"(?<![\w.]){re.escape(name)}(?=\s*\()"
                members = [re.sub(alias, operation, member, count=1) for member in members]
            if len(members) == 1 and operations[operation] == c_declaration_tokens(members[0]):
                continue
            node = {**node, "name": operation, "members": members}
        additional.append(node)
    nodes = additional
    same_unit = [node for node in nodes if node["kind"] == "unit" and node["name"] == unit["name"]]
    if len(same_unit) == 1:
        authored = same_unit[0]
        unit = {**unit, "members": authored["members"]}
        nodes.remove(authored)
    return [unit, *declarations, *nodes]


def source_static_elements(unit, signatures, evidence):
    """Supply exact C declarations for the author to connect in the static model."""
    if not any(evidence.values()) or not unit["id"].startswith("SWU-"):
        return []
    nodes = [{"name": unit["id"], "kind": "unit", "members": []}]
    for op, signature in sorted(signatures.items()):
        params = ", ".join(f"{p['type']} {p['name']}".replace("* ", "*") for p in signature["params"]) or "void"
        nodes.append({
            "name": op, "kind": "operation", "members": [f"{signature['returns']} {op}({params})"],
        })
    for name, definitions in evidence.items():
        common = set.intersection(*(set(src["declarations"] + src["enumerators"]) for src in definitions)) if definitions else []
        nodes.append({"name": name, "kind": "type", "members": sorted(common)})
    return nodes


def bind_static_relationships(doc, signatures, elements, identifiers):
    """Render structural labels as prose and bind C parameter types to their signatures."""
    kind = {element["name"]: element["kind"] for element in elements}
    labels = {("unit", "operation"): ("HAS_OPERATION", "Has operation"),
              ("type", "register"): ("HAS_FIELD", "Has field")}
    relationships = []
    for row in doc["relationships"]:
        label = bind_static_identifiers(row["relationship"], identifiers)
        edge = kind.get(row["source"]), kind.get(row["target"])
        if edge == ("unit", "operation") and row["target"] in signatures:
            operation = re.escape(row["target"])
            duplicate = re.fullmatch(
                rf"\s*(?P<label>(?i:contains|has operation|has_operations?))\s*;\s*(?i:sig|signature)\s*:"
                rf"\s*[\w* \t]+[ \t]+{operation}\s*\([^();\r\n]*\)\s*",
                label,
            )
            if duplicate:
                # The operation node already displays the sealed C declaration.
                label = duplicate["label"]
        tag, _, description = label.strip().partition(" ")
        structural = labels.get(edge)
        if structural:
            expected, prose = structural
            if tag in (expected, expected + "S") and tag.replace("_", "").casefold() not in identifiers:
                label = f"{prose}. {description.lstrip()}" if description.strip() else prose
        operations = {key for key in (row["source"], row["target"]) if key in signatures}
        if len(operations) != 1:
            relationships.append({**row, "relationship": label})
            continue
        operation, = operations
        for param in signatures[operation]["params"]:
            typename = POINTER_TYPE.search(param["type"])
            if not typename:
                continue
            name = re.escape(param["name"])
            qualifiers = r"(?:\s+(?:const|volatile|restrict))*\s*\*+"
            exact = typename[1]
            label = re.sub(rf"\b[A-Za-z_]\w*(?={qualifiers}\s*{name}\b)", exact, label)
            label = re.sub(rf"(\b{name}\s+of\s+type\s+)[A-Za-z_]\w*(?={qualifiers})", rf"\g<1>{exact}", label)
            if exact in (row["source"], row["target"]) and re.fullmatch(rf"{exact}\s*\*", param["type"].strip()):
                explicit = re.fullmatch(
                    rf"(\s*parameter_{name}\s*=\s*)([A-Za-z_]\w*(?:[ \t]+[A-Za-z_]\w*)*)"
                    r"(\s*\*\s*\((?:in|out|inout)\)\s*)",
                    label, flags=re.IGNORECASE,
                )
                if explicit and (explicit[2] == exact or explicit[2] not in kind):
                    label = f"{explicit[1]}{exact}{explicit[3]}"
        relationships.append({**row, "relationship": label})
    return {**doc, "relationships": relationships}


def sequence_identifier_spellings(bundle, contracts, effects):
    """Use exact delivered operations and source-proven single-bit field names."""
    identifiers = defaultdict(set)
    if bundle:
        for operation in bundle.get("functions", {}):
            identifiers[operation.casefold()].add(operation)
    present = {op.casefold() for op in contracts}
    present.update(field.casefold() for field, _, _ in effects.values())
    for field, _, _ in effects.values():
        identifiers[field.casefold()].add(field)
    return {key: next(iter(names)) for key, names in identifiers.items() if key in present and len(names) == 1}


def bind_sequence_identifiers(doc, spellings):
    """Keep identifier spelling in sequence labels without changing their order or endpoints."""
    token = r"(?<![\w.])[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)?(?![\w.])"

    def bind(text):
        return re.sub(token, lambda match: spellings.get(match[0].casefold(), match[0]), text)

    return {**doc, "messages": [
        {**row, "message": bind(row["message"]), "condition": bind(row["condition"])}
        for row in doc["messages"]
    ]}


def diagram_api_spelling_issues(bundle, operations, text):
    """Detect split spellings that resolve to an exact vendor identifier."""
    if not bundle or "source" not in bundle:
        return []
    families = {match[1] for op in operations if (match := re.match(r"(?:HAL|LL)_([A-Z0-9]+)_", op))}
    split_names = re.finditer(r"\b(?:HAL|LL)(?:_|[ \t]+)([A-Z0-9]+)(?:_|[ \t]+)[A-Za-z]\w*\b", unescape(text))
    aliases = {(match[1], match[0], re.sub(r"[ \t]+", "_", match[0])) for match in split_names
               if match[1] in families and re.search(r"[ \t]", match[0])}
    if not aliases:
        return []
    delivery = tuple(sorted((f["path"], f["sha256"]) for f in bundle["delivery"]["files"]
                            if f["path"].endswith((".h", ".c"))))
    return [
        f"SWE3_DIAGRAM_API_SPELLING:{alias}:use the delivered {exact} identifier"
        for family, alias, exact in sorted(aliases)
        if exact in sealed_vendor_identifiers(bundle["source"], delivery, family)[1]
    ]


def sealed_sequence_order(bundle, operations):
    """Derive configured effect order from the corresponding delivered operation."""
    if not bundle:
        return {}
    configured = swe3_module.rules(bundle).get("sequence_checks", {})
    orders = {}
    for operation in sorted(configured.keys() & set(operations)):
        entry = bundle.get("catalog", {}).get(operation)
        if not entry:
            continue
        code = strip_comments(entry["text"])
        anchored = [(re.search(rule["anchor"], code), rule) for rule in configured[operation]]
        if all(match is not None for match, _ in anchored):
            orders[operation] = [rule for _, rule in sorted(anchored, key=lambda row: row[0].start())]
    return orders


def sequence_source_order_issues(messages, orders):
    issues = []
    for operation, order in orders.items():
        locations = []
        calls = [(n, row["message"]) for n, row in enumerate(messages)
                 if row["kind"] == "call" and row["sender"] == operation]
        for rule in order:
            matching = [n for n, message in calls if re.search(rule["anchor"], message)]
            if matching:
                locations.append((rule["description"], min(matching), max(matching)))
        issues.extend(
            f"SWE3_SEQUENCE_SOURCE_ORDER:{operation}:{first} before {second} in the sealed source"
            for (first, _, finish), (second, start, _) in zip(locations, locations[1:])
            if finish > start
        )
    return issues


@lru_cache(maxsize=8)
def sealed_macro_definitions(source, files, *, join_continuations=False):
    definitions = defaultdict(set)
    directive = re.compile(r"(?m)^\s*#\s*define[ \t]+([A-Za-z_]\w*)([^\n]*)")
    for path, digest in files:
        raw = input_file(source, path).read_bytes()
        if sha256_bytes(raw) != digest:
            raise ValueError(f"SWE3_BIT_SOURCE_CHANGED:{path}")
        if join_continuations or any(marker in raw for marker in (b"_Msk", b"SET_BIT", b"CLEAR_BIT", b"UNUSED")):
            text = strip_comments(raw.decode("utf-8"))
            if join_continuations:
                text = re.sub(r"\\\r?\n", "", text)
            for name, body in directive.findall(text):
                definitions[name].add(re.sub(r"\s+", "", body))
            if re.search(r"(?m)^[ \t]*#\s*undef[ \t]+UNUSED\b", text):
                definitions["UNUSED"].add("#undef")
    return definitions


def weak_callback_claim(bundle, op, item):
    """Recognize a dispatch claim contradicted by a sealed, side-effect-free weak void definition."""
    statement = item.get("statement", "")
    response = re.search(rf"\b{re.escape(op)}(?:\s+function)?\s+shall\s+(.+)", statement, re.I)
    if not response or not re.match(
        r"(?:dispatch|call|invoke)\b(?!\s+(?:no|neither)\b)[^.!?;]*\b(?:callback|handler|routine|function)\b",
        response[1], re.I,
    ):
        return None
    code = bundle.get("catalog", {}).get(op)
    signature = bundle.get("functions", {}).get(op, {})
    if not code or "source" not in bundle or signature.get("returns") != "void":
        return None
    declaration, open_brace, rest = strip_comments(code["text"]).partition("{")
    body, close_brace, trailing = rest.rpartition("}")
    if (not open_brace or not close_brace or trailing.strip()
            or not re.search(r"\b(?:__weak|__WEAK)\b|\b__attribute__\s*\(\(\s*weak\s*\)\)", declaration)):
        return None
    if not re.fullmatch(r"\s*(?:UNUSED\s*\(\s*[A-Za-z_]\w*\s*\)\s*;\s*)*(?:return\s*;\s*)?", body):
        return None
    unused = re.findall(r"\bUNUSED\s*\(\s*([A-Za-z_]\w*)\s*\)", body)
    if unused:
        files = tuple(sorted((row["path"], row["sha256"]) for row in bundle["delivery"]["files"] if row["path"].endswith((".c", ".h"))))
        definitions = sealed_macro_definitions(bundle["source"], files).get("UNUSED", ())
        if (not set(unused) <= {parameter["name"] for parameter in signature["params"]}
                or len(definitions) != 1
                or not re.fullmatch(r"\(([A-Za-z_]\w*)\)\(void\)(?:\1|\(\1\)|\(\(\1\)\))", next(iter(definitions)))):
            return None
    return {"operation": op, "path": code["path"], "locator": code["locator"], "source_sha256": code["sha256"],
            "behavior": "The sealed default void function performs no call or dispatch. Assess the caller and any override separately."}


@lru_cache(maxsize=8)
def sealed_register_sections(source, inputs, prefix):
    from ..inspection.regmap import parse_section
    from .swe3_sources import manual_sections

    manuals = {}
    for path, digest in inputs:
        raw = input_file(source, path).read_bytes()
        if sha256_bytes(raw) != digest:
            raise ValueError(f"SWE3_REGISTER_MANUAL_CHANGED:{path}")
        manuals[path] = raw
    sections = defaultdict(list)
    for path, raw in manual_sections(manuals).items():
        if register := parse_section(raw.decode(), prefix):
            sections[register["name"]].append((path, register))
    return sections


def sealed_device_mask(definitions, symbol):
    mask = definitions.get(symbol + "_Msk", ())
    position = definitions.get(symbol + "_Pos", ())
    if definitions.get(symbol) != {symbol + "_Msk"} or len(mask) != 1 or len(position) != 1:
        return None
    body = re.fullmatch(rf"\((0[xX][0-9a-fA-F]+|0|[1-9][0-9]*)[uUlL]*<<{re.escape(symbol)}_Pos\)", next(iter(mask)))
    shift = re.fullmatch(r"\((0|[1-9][0-9]?)[uUlL]*\)", next(iter(position)))
    if not body or not shift or int(shift[1]) > 31:
        return None
    literal = body[1]
    value = int(literal, 16 if literal.lower().startswith("0x") else 10) << int(shift[1])
    return value if 0 < value <= 0xFFFFFFFF else None


def verified_register_fields(bundle, code, register, groups, *, discrete_only=False):
    """Resolve physical fields only where the sealed manual and active header agree."""
    from ..inspection.regmap import field_positions

    prefix = groups[0][0].partition("_")[0]
    register_name = f"{prefix}_{register}"
    if not all(name.startswith(register_name + "_") for group in groups for name in group):
        return []
    manuals = tuple(sorted((path, digest) for path, digest in bundle["files"].items()
                           if Path(path).parent.as_posix() == "inputs" and Path(path).name.startswith("RM") and path.endswith(".md")))
    sections = sealed_register_sections(bundle["source"], manuals, prefix).get(register_name, [])
    if not sections or (discrete_only and not any(row.get("discrete_fields") for _, row in sections)):
        return []
    headers = tuple(sorted((row["path"], row["sha256"]) for row in bundle["delivery"]["files"] if row["path"].endswith(".h")))
    definitions = sealed_macro_definitions(bundle["source"], headers)
    evidence = []
    for group in groups:
        details = []
        for symbol in group:
            field = symbol.removeprefix(register_name + "_")
            layouts = {field_positions(row, field) for _, row in sections}
            if len(layouts) != 1 or not (positions := next(iter(layouts))):
                break
            mask = sum(1 << position for position in positions)
            if sealed_device_mask(definitions, symbol) != mask:
                break
            details.append({"symbol": symbol, "field": field, "bits": list(positions), "mask": mask})
        if len(details) == len(group):
            mask = 0
            for detail in details:
                mask |= detail["mask"]
            evidence.append({"register": register_name, "fields": details, "expected_mask": f"0x{mask:08X}",
                             "manual_sections": [path for path, _ in sections],
                             "source": f"{code['path']}#{code['locator']}",
                             "observation": "At this register write. Later branches can write the register again."})
    return evidence


def register_clear_groups(bundle, op):
    """Resolve straight-line register clears using the same physical bits in the manual and delivered header."""
    code = bundle.get("catalog", {}).get(op)
    if not code or "source" not in bundle:
        return []
    sequence = REGISTER_CLEAR_SEQUENCE.search(strip_comments(code["text"]))
    if sequence is None or re.sub(r"\s+", "", sequence["read"]) != re.sub(r"\s+", "", sequence["write"]):
        return []
    register = sequence["read"].rsplit("->", 1)[-1].strip()
    groups = [C_IDENTIFIER.findall(expr) for expr in re.findall(r"~\s*\(([^()]*)\)", sequence["clear"])]
    return verified_register_fields(bundle, code, register, groups, discrete_only=True)


@lru_cache(maxsize=12)
def sealed_same_file_functions(source, path, digest):
    raw = input_file(source, path).read_bytes()
    if sha256_bytes(raw) != digest:
        raise ValueError(f"SWE3_BIT_SOURCE_CHANGED:{path}")
    text = raw.decode("utf-8")
    lines, code = text.splitlines(), strip_comments(text).splitlines()
    functions = defaultdict(list)
    for function in index_c(text, path):
        if function.kind != "macro":
            start, end, declaration = c_definition_range(lines, code, function.line)
            excerpt = {"text": function.body, "path": path, "locator": f"{function.name}:L{start}-L{end}",
                       "declaration": declaration}
            functions[function.name].append((function.params, excerpt))
    return functions


DELEGATED_SPECIFICATION_EVIDENCE = "delivered-uspec-callee-definitions"
REGISTER_VALUE_EXPECTATION = re.compile(
    r"\b(?:is|are|be|remains?|becomes?)\s+(?:(?:still|always)\s+)?(?:set|clear(?:ed)?|enabled|disabled)\b"
    r"|(?:\bequals?\s+|==\s*)[01](?:U|UL)?\b",
    re.IGNORECASE,
)


def specification_callee_evidence(bundle, operation, item):
    """Bind a cited callee when the test oracle observes a register value that callee affects."""
    code = bundle.get("catalog", {}).get(operation)
    if "source" not in bundle or not code or not all(code.get(key) for key in ("path", "sha256", "text")):
        return None
    oracle = item.get("oracle", "")
    if not REGISTER_VALUE_EXPECTATION.search(oracle):
        return None
    observed = set(C_IDENTIFIER.findall(oracle))
    names = set(C_IDENTIFIER.findall(" ".join(item.get(field, "") for field in ("authority", "statement", "oracle"))))
    families = [re.compile(re.sub(r"(?<=[A-Z])x(?=_)", "[0-9]+", name))
                for name in names if re.search(r"(?<=[A-Z])x(?=_)", name)]
    calls = set(re.findall(r"\b([A-Za-z_]\w*)\s*\(", strip_comments(code["text"]))) - {operation}
    named_calls = sorted(name for name in calls if name in names or any(pattern.fullmatch(name) for pattern in families))
    if not named_calls:
        return None
    definitions = sealed_same_file_functions(bundle["source"], code["path"], code["sha256"])
    excerpts = []
    for name in named_calls:
        choices = definitions.get(name, ())
        if len(choices) == 1:
            _, definition = choices[0]
            registers = set(re.findall(r"->\s*([A-Z][A-Z0-9_]*)\b", definition["text"]))
            if registers & observed:
                excerpts.append({**definition, "sha256": code["sha256"]})
    return tasks.source(DELEGATED_SPECIFICATION_EVIDENCE, excerpts) if excerpts else None


def comparison_macro(definitions):
    """Recognize full macro bodies that compare a receiver with named instance constants."""
    for definition in definitions:
        parts = re.fullmatch(r"\(([A-Za-z_]\w*)\)(.+)", definition)
        if not parts or not all(
            re.fullmatch(rf"{re.escape(parts[1])}==[A-Z][A-Z0-9_]*", term)
            for term in re.split(r"\|\||&&", parts[2].replace("(", "").replace(")", ""))
        ):
            return False
    return bool(definitions)


def helper_receiver_writes(excerpt, receiver, members, macros):
    """Collect writes only when every use of the receiver has a resolved scalar effect."""
    body = excerpt["text"]
    target = rf"\b{re.escape(receiver)}\s*->\s*(?P<member>[A-Za-z_]\w*)\b"
    writes = set()
    for macro, expansion in BIT_MACRO_EXPANSIONS.items():
        if macros.get(macro) == {expansion}:
            calls = re.compile(rf"\b{macro}\s*\(\s*{target}\s*,\s*[A-Za-z_0-9]+\s*\)\s*;")
            writes.update(match["member"] for match in calls.finditer(body))
            body = calls.sub("", body)
    for macro in set(re.findall(rf"\b([A-Za-z_]\w*)\s*\(\s*{re.escape(receiver)}\s*\)", body)):
        if comparison_macro(macros.get(macro, ())):
            body = re.sub(rf"\b{macro}\s*\(\s*{re.escape(receiver)}\s*\)", "1", body)
    receiver_name = re.compile(rf"\b{re.escape(receiver)}\b")
    assignment = re.compile(rf"\s*{target}\s*(?:=(?!=)|[+\-*/%|&^]=|[<>]{{2}}=)\s*[^;]+;\s*")
    read_member = re.compile(rf"\s*[A-Za-z_]\w*\s*=\s*{target}\s*;\s*")
    for line in body.splitlines():
        if not receiver_name.search(line):
            continue
        write = assignment.fullmatch(line)
        access = write or read_member.fullmatch(line)
        if not access or access["member"] not in members or len(receiver_name.findall(line)) != 1:
            return None
        if write:
            writes.add(write["member"])
    return writes if writes <= members else None


def helper_register_claim_issues(bundle, op, contract):
    """Keep an explicit helper register list grounded in the delivered helper rather than the interface inventory."""
    clauses = [contract.get("effects", ""), *contract.get("ordered_behavior", ())]
    claims = [(match["helper"], match["registers"]) for clause in clauses
              for match in HELPER_REGISTER_CLAIM.finditer(clause)
              if not re.search(r"\b(?:no|not|never|without)\b", match["transfer"] or "", re.I)]
    if not claims or "source" not in bundle:
        return []
    operation = bundle["catalog"][op]
    source, path = bundle["source"], operation["path"]
    body = strip_comments(operation["text"]).partition("{")[2]
    helpers = sealed_same_file_functions(source, path, operation["sha256"])
    files = tuple(sorted((row["path"], row["sha256"]) for row in bundle["delivery"]["files"]
                         if row["path"].endswith((".h", ".c"))))
    issues = []
    for helper, register_list in dict.fromkeys(claims):
        if not re.search(rf"\b{re.escape(helper)}\s*\(\s*(?:{REGISTER_PATH}|[A-Za-z_]\w*)\s*[,)]", body):
            continue
        if len(helpers.get(helper, ())) != 1:
            continue
        (params, excerpt), = helpers[helper]
        receiver_type = re.search(r"\(\s*(?:const\s+|volatile\s+)*([A-Za-z_]\w*)\s*\*\s*[A-Za-z_]\w*",
                                  excerpt["declaration"])
        if not params or not receiver_type:
            continue
        _, types, _ = sealed_typedef_facts(source, files)
        declarations = types.get(receiver_type[1], ())
        if len(declarations) != 1:
            continue
        members = {declaration.split()[-1] for declaration in declarations[0]["declarations"]
                   if re.fullmatch(r"(?:\w+\s+)*u?int(?:8|16|32|64)_t\s+[A-Z][A-Z0-9_]*", declaration)}
        cited = set()
        for token in re.split(r"\s*/\s*", register_list):
            span = re.fullmatch(r"([A-Z][A-Z0-9_]*?)(\d{1,2})-(\d{1,2})", token)
            if span and 0 <= int(span[3]) - int(span[2]) <= 16:
                cited.update(f"{span[1]}{index}" for index in range(int(span[2]), int(span[3]) + 1))
            else:
                cited.add(token)
        if not cited <= members:
            continue
        macros = sealed_macro_definitions(source, files, join_continuations=True)
        writes = helper_receiver_writes(excerpt, params[0], members, macros)
        if not writes or not cited & writes:
            continue
        unsupported = cited - writes - set(C_IDENTIFIER.findall(excerpt["text"]))
        if not unsupported:
            continue
        issues.append(f"SWE3_HELPER_REGISTER_SCOPE:{helper}:{excerpt['path']}#{excerpt['locator']} writes only "
                      f"{', '.join(sorted(writes))} through {params[0]}; remove unsupported effects "
                      f"{', '.join(sorted(unsupported))} from the helper's register list. Preserve branch conditions.")
    return issues


def register_field_sources(bundle, operation_code, oracle):
    yield operation_code
    body = strip_comments(operation_code["text"])
    names = set(re.findall(r"\b([A-Za-z_]\w*)\s*\(", body)) & set(C_IDENTIFIER.findall(oracle))
    if not names:
        return
    path = operation_code["path"]
    digest = bundle["files"].get(path)
    same_file = sealed_same_file_functions(bundle["source"], path, digest) if digest else {}
    helpers = {name: list(same_file.get(name, ())) for name in names}
    for helper in operation_code.get("support", []):
        for definition in index_c(helper["text"], helper["path"]):
            name = definition.name
            if name in names and name not in same_file and definition.kind != "macro":
                helpers[name].append((definition.params, helper))
    for name in sorted(helpers):
        if len(helpers[name]) != 1:
            continue
        (params, helper), = helpers[name]
        arguments = r"\s*,\s*".join(map(re.escape, params))
        if params and re.search(rf"\b{name}\s*\(\s*{arguments}\s*\)", body):
            yield helper


def register_field_oracles(bundle, operation_code, item):
    """Bind a literal mask to its assigned field through the same register and configuration member."""
    oracle = item.get("oracle", "")
    checks = list(NUMERIC_FIELD_ORACLE.finditer(oracle))
    if not checks or not operation_code or "source" not in bundle:
        return []
    fields = defaultdict(dict)
    for excerpt in register_field_sources(bundle, operation_code, oracle):
        for sequence in REGISTER_FIELD_SEQUENCE.finditer(strip_comments(excerpt["text"])):
            register = re.sub(r"\s+", "", sequence["read"])
            if register != re.sub(r"\s+", "", sequence["write"]):
                continue
            assignments = re.findall(REGISTER_FIELD_ASSIGNMENT, sequence["assignments"])
            verified = verified_register_fields(bundle, excerpt, register.rsplit("->", 1)[-1],
                                                [[symbol] for symbol, _ in assignments])
            if len(assignments) != len(verified):
                continue
            masks = [group["fields"][0]["mask"] for group in verified]
            if any(mask & other for index, mask in enumerate(masks) for other in masks[:index]):
                continue
            for (symbol, value), group in zip(assignments, verified):
                fields[register, re.sub(r"\s+", "", value)][symbol] = group
    claims = []
    for check in checks:
        matches = fields[re.sub(r"\s+", "", check["register"]), re.sub(r"\s+", "", check["value"])]
        if len(matches) == 1:
            (symbol, group), = matches.items()
            claims.append({**group, "symbol": symbol, "member": re.sub(r"\s+", "", check["value"]),
                           "written_mask": check["mask"], "mask_span": check.span("mask"),
                           "correct": int(check["mask"], 16) == int(group["expected_mask"], 16)})
    return claims


def register_clear_claims(bundle, op, item):
    oracle = item.get("oracle", "")
    matches = list(NUMERIC_CLEAR_CHECK.finditer(oracle))
    if not matches:
        return []
    groups = register_clear_groups(bundle, op)
    names = {field["field"] for group in groups for field in group["fields"]}
    symbols = {field.get("symbol", field["field"]): field["field"] for group in groups for field in group["fields"]}
    claims = []
    for index, match in enumerate(matches):
        end = matches[index + 1].start() if index + 1 < len(matches) else len(oracle)
        annotation = oracle[match.end():end]
        if parenthetical := NUMERIC_CLEAR_FIELDS.match(annotation):
            fields = set(C_IDENTIFIER.findall(parenthetical["fields"].upper())) & names
        elif delimited := NUMERIC_CLEAR_DASH_FIELDS.match(annotation):
            fields = {symbols.get(word, word) for word in C_IDENTIFIER.findall(delimited["fields"].upper())} & names
        else:
            continue
        for group in groups:
            prefix, _, register = group["register"].partition("_")
            register_pattern = rf"\b(?:{prefix}x?_)?{register}\b"
            explicit = re.fullmatch(register_pattern, match["register"], re.I)
            implicit = match["register"].upper() == "REG" and re.search(register_pattern, oracle, re.I)
            if (explicit or implicit) and fields == {field["field"] for field in group["fields"]}:
                claims.append({**group, "written_mask": match["mask"], "correct": int(match["mask"], 16) == int(group["expected_mask"], 16)})
    return claims


def bound_register_clear_response(response, claims):
    """Replace only physical range annotations bound to a verified register field group."""
    incorrect = [claim for claim in claims if not claim["correct"]]
    names = {field["field"] for claim in claims for field in claim["fields"]}
    replacements = {}
    start = 0
    for location in re.finditer(r"\(bits\s+(\d+):(\d+)\)", response, re.I):
        first, last = sorted(map(int, location.groups()))
        scope = set(C_IDENTIFIER.findall(response[start:location.start()].upper())) & names
        start = location.end()
        if last > 31:
            return None
        mask = sum(1 << position for position in range(first, last + 1))
        matches = [claim["expected_mask"] for claim in incorrect if int(claim["written_mask"], 16) == mask
                   and scope == {field["field"] for field in claim["fields"]}]
        if len(matches) != 1:
            return None
        replacements[location.span()] = matches[0]
    if not replacements or sorted(replacements.values()) != sorted(claim["expected_mask"] for claim in incorrect):
        return None
    for (first, last), mask in reversed(replacements.items()):
        response = response[:first] + f"(mask {mask}U)" + response[last:]
    return response


def contradicts_register_clear_mask(claims, action, field_groups=()):
    """Detect replacements of a bound mask with another value unsupported by the sources."""
    replacements = re.findall(r"\b(0x[0-9a-f]+)[ul]*\s+(?:to|with)\s+(0x[0-9a-f]+)[ul]*\b", action, re.I)
    for previous, replacement in replacements:
        expected = {claim["expected_mask"] for claim in claims if int(claim["written_mask"], 16) == int(previous, 16)}
        if len(expected) == 1 and int(replacement, 16) != int(next(iter(expected)), 16):
            return next(iter(expected))
    for check in PROPOSED_ZERO_FIELD_CHECK.finditer(action):
        matching = set()
        for group in field_groups:
            prefix, _, register = group["register"].partition("_")
            if re.fullmatch(rf"(?:{re.escape(prefix)}x?_)?{re.escape(register)}", check["register"], re.I):
                matching.update(field["mask"] for field in group["fields"]
                                if field["field"].casefold() == check["field"].casefold())
        if len(matching) == 1:
            expected, = matching
            if int(check["mask"], 16) & expected != expected:
                return f"0x{expected:08X}"
    return None


def direct_bit_effects(bundle, contracts):
    if not bundle or "source" not in bundle:
        return {}
    writes = {op: DIRECT_BIT_WRITE.search(strip_comments(bundle["catalog"][op]["text"])) for op in contracts}
    if not any(writes.values()):
        return {}
    files = tuple(sorted((f["path"], f["sha256"]) for f in bundle["delivery"]["files"] if f["path"].endswith(".h")))
    definitions = sealed_macro_definitions(bundle["source"], files)
    known = {}
    for op, match in writes.items():
        if match is None:
            continue
        macro, register, mask = match.groups()
        parts = mask.split("_", 2)
        if len(parts) != 3 or parts[1] != register:
            continue
        width = definitions.get(mask + "_Msk", set())
        single_bit = rf"\((?:0[xX]1|1)[uUlL]*<<{re.escape(mask)}_Pos\)"
        if (definitions.get(macro) == {BIT_MACRO_EXPANSIONS[macro]} and definitions.get(mask) == {mask + "_Msk"}
                and len(width) == 1 and re.fullmatch(single_bit, next(iter(width)))):
            known[op] = (f"{register}.{parts[2]}", macro, "1" if macro == "SET_BIT" else "0")
    return known


def declared_operation(element, operations):
    if element["kind"] != "operation":
        return None
    name = element["name"].partition("(")[0].strip()
    matches = [op for op in operations if name in (op, op.split("_", 2)[-1])]
    return matches[0] if len(matches) == 1 else None


def diagram_bit_state_conflicts(elements, effects):
    for element_index, element in enumerate(elements):
        op = declared_operation(element, effects)
        if not op:
            continue
        field, macro, unchanged = effects[op]
        field_pattern = rf"\b{re.escape(field)}\b"
        claim = rf"\bidempotent\s+no[- ]op\s+when\s+(?:{field_pattern}\s+is\s+)?already\s+([01])\b"
        for member_index, text in enumerate(element["members"]):
            if re.search(field_pattern, text, re.I) and any(value != unchanged for value in re.findall(claim, text, re.I)):
                yield element_index, member_index, op, field, macro, unchanged


def correct_static_bit_members(runner, step, elements, effects, contracts, repair, criteria):
    """Resolve each conflicting note before any relationship or PlantUML publication."""
    conflicts = list(diagram_bit_state_conflicts(elements, effects))
    if not conflicts:
        return elements, []
    revised = [{**node, "members": list(node["members"])} for node in elements]
    receipts = []
    for node, member, op, field, macro, unchanged in conflicts:
        replacement = (
            f"See the {op} contract for call prerequisites. {macro} preserves {field} when it is already {unchanged} "
            "and still performs a read-modify-write."
        )

        def verify_note(answer):
            return [] if answer["member"] == replacement else ["SWE3_DIAGRAM_SINGLE_BIT_STATE:use the scoped source-backed note"]

        result = runner.perform(
            "author", f"correct-{step}-bit-note-{node + 1}-{member + 1}",
            "Bind the named operation's conflicting note to its verified bit behavior. Return the supplied source-backed note. "
            "All other members and the operation contract are retained.",
            [tasks.source("prior-static-member", elements[node]["members"][member]),
             tasks.source("operation-contract", contracts[op]), tasks.source("verified-bit-state-note", replacement)],
            tasks.obj(member={"type": "string", "enum": [replacement]}), verify_note,
            criteria=criteria, reserve=1500, repair=repair,
        )
        revised[node]["members"][member] = result["answer"]["member"]
        receipts.append(result["receipt_sha256"])
    return revised, receipts


def static_signature_type_issues(elements, signatures):
    issues = []
    for element in elements:
        op = declared_operation(element, signatures)
        if not op:
            continue
        names = "|".join(re.escape(name) for name in (op, op.split("_", 2)[-1]))
        signature = re.compile(rf"\bsignature\b[^()]*\b(?:{names})\s*\(([^()]*)\)", re.I)
        for member in element["members"]:
            noted = signature.search(member)
            if not noted:
                continue
            for param in signatures[op]["params"]:
                exact = POINTER_TYPE.search(param["type"])
                name = param["name"]
                cited = re.search(POINTER_TYPE.pattern + rf"\s*\**\s*{re.escape(name)}\b", noted[1])
                if exact and cited and exact[1] != cited[1]:
                    issues.append(f"SWE3_DIAGRAM_SIGNATURE_TYPE:{op}:{name}:{cited[1]}:use the delivered {exact[1]} pointer type")
    return list(dict.fromkeys(issues))


DIAGRAM_RATIONALE_PLACEHOLDER = "SWE3_DIAGRAM_RATIONALE_PLACEHOLDER"


def static_declaration_sources(data, bundle, contracts):
    """Keep the typed inventory and exact collaborators for optional static declarations."""
    catalog = bundle.get("catalog", {})
    names = {"scope", "sealed-structural-elements", "accepted-architecture",
             "typedefs-and-fields-in-delivered-source", "pointer-types-in-delivered-signatures"}
    compact = [source for source in data if source["path"] in names]
    collaborators = {}
    for operation in contracts.keys() & catalog.keys():
        code = strip_comments(catalog[operation]["text"]).partition("{")[2]
        calls = set(re.findall(r"\b([A-Za-z_]\w*)\s*\(", code)) - {"if", "for", "while", "switch", "return", "sizeof"}
        fields = set(re.findall(r"->\s*([A-Za-z_]\w*)\b", code))
        collaborators[operation] = {
            "calls": sorted(calls - {operation}),
            "referenced_members": sorted(fields),
        }
    contract_words = set(C_IDENTIFIER.findall(json.dumps(contracts, ensure_ascii=False)))
    architecture = bundle.get("handoff", {}).get("design", {})
    interfaces = [row["id"] for row in architecture.get("interfaces", ()) if row["id"] in contract_words]
    return [*compact, tasks.source("sealed-static-collaborators", {
        "delivered_references": collaborators,
        "accepted_interface_ids": sorted(interfaces),
    })]


def unsupported_static_helpers(draft, issues):
    """Propose removing only unsupported optional helpers before relationships exist."""
    if not issues or any(not issue.startswith("SWE3_VENDOR_IDENTIFIER:") for issue in issues):
        return None
    unsupported = {issue.split(":", 2)[1] for issue in issues}
    nodes = draft["elements"]
    removable = {node["name"] for node in nodes if node["kind"] == "helper" and not node["members"]}
    if not unsupported <= removable:
        return None
    remaining = [node for node in nodes if node["name"] not in unsupported]
    if len(nodes) - len(remaining) != len(unsupported) or any(
        unsupported & set(C_IDENTIFIER.findall(member)) for node in remaining for member in node["members"]
    ):
        return None
    return {"elements": remaining}


def design_view(runner, unit, kind, contracts, *, architecture=None, repair=None, bundle=None, prior_spelling=None):
    constants = view_member_constants(bundle, contracts) if bundle is not None and kind in ("activity", "sequence", "state") else {}
    types = view_pointer_types(bundle, contracts) if bundle is not None and kind in ("sequence", "static") else {}
    source_bits = direct_bit_effects(bundle, contracts) if kind in ("static", "sequence") else {}
    bit_effects = source_bits if kind == "static" else {}
    sequence_spellings = sequence_identifier_spellings(bundle, contracts, source_bits) if kind == "sequence" else {}
    signatures = {op: bundle["functions"][op] for op in contracts} if bundle is not None and kind == "static" else {}
    catalog = (bundle or {}).get("catalog", {})
    excluded_locks = {
        op: source_bound_lock_exclusions(bundle, op, strip_comments(catalog[op]["text"]))
        for op in signatures if op in catalog
    }
    typedefs, type_evidence = static_type_evidence(bundle, signatures) if kind == "static" and signatures else (None, {})
    static_identifiers = static_identifier_bindings(bundle, signatures, typedefs)
    source_elements = source_static_elements(unit, signatures, type_evidence)
    sequence_order = sealed_sequence_order(bundle, contracts) if kind == "sequence" else {}

    def verify(doc):
        try:
            if kind == "state":
                transitions = doc.get("transitions", ())
                issues = state_transition_issues(transitions)
                issues.extend(state_connection_issues(elements.get("states", ()), transitions, constants))
                issues.extend(state_cross_member_issues(transitions, constants))
                if issues:
                    return issues
            if source_elements:
                doc = bind_static_relationships(doc, signatures, elements["elements"], static_identifiers)
                issues = [issue for edge in doc["relationships"] for issue in lock_acquisition_issues(
                    edge["source"], edge["relationship"], excluded_locks.get(edge["source"], ()),
                )]
                if issues:
                    return issues
            if sequence_spellings:
                doc = bind_sequence_identifiers(doc, sequence_spellings)
            text = diagram_source({**elements, **doc})
            # PlantUML serializes adjacent note members with a literal backslash-n.
            # Treat its separator as whitespace when checking C identifiers.
            source_text = text.replace(r"\n", "\n")
            if kind == "sequence" and not re.search(r"(?:->|-->)", text):
                return ["SWE3_SEQUENCE_NO_INTERACTION:add a directed message between named participants"]
            if sequence_order and (issues := sequence_source_order_issues(doc["messages"], sequence_order)):
                return issues
            if constants and (issues := diagram_constant_issues(source_text, constants)):
                return issues
            if types and (issues := diagram_type_issues(source_text, types)):
                return issues
            if typedefs is not None and (issues := static_typedef_issues(source_text, typedefs)):
                return issues
            if signatures and (issues := static_vendor_issues(bundle, signatures, unescape(source_text))):
                return issues
            if issues := diagram_api_spelling_issues(bundle, contracts, source_text):
                return issues
            rationale = re.sub(r"[\W_]+", " ", doc["rationale"].casefold()).strip()
            if rationale in {"", "n a", "na", "none", "not allowed", "placeholder", "tbd", "todo"}:
                return [f"{DIAGRAM_RATIONALE_PLACEHOLDER}:replace the rationale with a short explanation "
                        "of the depicted structure or behavior grounded in the supplied evidence"]
            render_diagram(text)
        except ValueError as exc:
            return [str(exc)]
        from ..inspection.swtrace import DESIGN_DIR
        from . import tools

        name = unit["id"] if unit["id"].startswith("SWU-") and kind == "static" else f"{unit['id']}-{kind}"
        relative = f"{DESIGN_DIR}/{name}.puml"
        path = runner.ws / relative
        if not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)
        result = tools.call(
            runner.ws,
            "forge-docs-mcp",
            "validate_artifact",
            {"check": "unit_plantuml", "path": relative, "candidate": text},
            "swe3-author",
            "SWE.3",
        )
        return [] if result["status"] == "PASS" else ["SWE3_AUTHOR_DIAGRAM_CHECK:" + str(result["issues"])[:350]]

    data = [tasks.source("scope", unit), tasks.source("operation-contracts", contracts)]
    if constants:
        data.append(tasks.source("member-assignments-in-delivered-source", constants))
    if types:
        data.append(tasks.source("pointer-types-in-delivered-signatures", sorted(types.values())))
    if type_evidence:
        data.append(tasks.source("typedefs-and-fields-in-delivered-source", type_evidence))
    if source_elements:
        data.append(tasks.source("sealed-structural-elements", source_elements))
    if sequence_order:
        data.append(tasks.source("sealed-operation-effect-order", {
            op: [rule["description"] for rule in shape] for op, shape in sequence_order.items()
        }))
    if architecture:
        data.append(tasks.source("accepted-architecture", architecture))
    schema = diagrams.SCHEMAS[kind]
    elements = {}
    declaration = None
    declaration_repairs = []
    step = f"{unit['id']}-{kind}"
    if kind == "sequence" and prior_spelling is not None:
        prior, action = prior_spelling
        correction = sequence_constant_repair(prior["answer"], step, action, constants)
        if correction and not verify(correction[0]):
            amended, replacements = correction

            def verify_spelling(answer):
                return [] if answer["replacements"] == replacements else [
                    "SWE3_SEQUENCE_LABEL_ONLY:use the exact source-backed replacements"
                ]

            result = runner.perform(
                "author", "correct-" + step + "-labels",
                "Complete the assigned checklist by returning the verified identifier replacements. "
                "The factory applies them to the frozen labels and validates the whole rendered diagram.",
                [tasks.source("prior-view-receipt", prior["receipt_sha256"]),
                 tasks.source("member-assignments-in-delivered-source", constants),
                 tasks.source("verified-label-replacements", replacements)],
                tasks.obj(replacements=tasks.obj(**{old: {"type": "string", "enum": [new]}
                                                   for old, new in replacements.items()})),
                verify_spelling, criteria=author_rules(bundle), reserve=1500, repair=repair,
            )
            combined = {k: v for k, v in result.items() if k != "receipt_sha256"}
            if "declaration_receipt" in prior:
                combined["declaration_receipt"] = prior["declaration_receipt"]
            combined.update(answer=amended, prior_receipt=prior["receipt_sha256"],
                            relationship_receipt=result["receipt_sha256"])
            return {**combined, "receipt_sha256": tasks.identity(combined)}
    if kind in diagrams.INVENTORY:
        key = diagrams.INVENTORY[kind]

        def verify_elements(doc):
            members = doc[key]
            if kind == "static":
                if source_elements and any(node["kind"] in {"type", "operation"} for node in members):
                    return ["SWE3_DIAGRAM_SOURCE_DECLARATION:use the supplied C operations and types as declared"]
                members = bind_static_elements(members, types, static_identifiers, source_elements)
            names = members if kind == "state" else [node["name"] for node in members]
            duplicates = [f"SWE3_DIAGRAM_DUPLICATE_ELEMENT:{name[:90]}" for name, count in Counter(names).items()
                          if count > 1]
            if duplicates:
                return duplicates
            try:
                diagrams.element_names(kind, members)
            except ValueError as exc:
                return [str(exc)]
            if kind == "state":
                return state_inventory_issues(names, contracts, (bundle or {}).get("functions", {}))
            if kind != "static":
                return []
            issues = static_signature_type_issues(members, signatures)
            text = json.dumps(members)
            if typedefs is not None:
                issues.extend(static_typedef_issues(text, typedefs))
            if signatures:
                issues.extend(static_vendor_issues(bundle, signatures, text))
            return issues

        instructions = (
            "For a static view include exact C operation names, signatures, typed fields and structural collaborators "
            "from the sealed source evidence. Keep member lists compact. Leave control-flow, error-path and test-oracle "
            "prose to the corresponding detailed-design views and USPECs. "
            if kind == "static" else ""
        )
        inventory_schema = schema["properties"][key]
        if source_elements:
            instructions = (
                "The source evidence supplies every C operation and typed declaration. Author only any additional "
                "component, software unit, register, helper or architecture-interface nodes needed for structural "
                "relationships. Use an empty array when the supplied elements suffice. Do not copy their declarations. "
            )
            extra_node = tasks.obj(name=T, kind=diagrams.choice("component", "unit", "register", "helper", "interface"), members=tasks.array(T))
            inventory_schema = tasks.array(extra_node)
        declare = (
            "author",
            "declare-" + step,
            f"Select the named elements of the {kind} detailed-design view of {unit['id']}. "
            "Use the supplied operations, real parameters, states and collaborators. Make each chosen name unique. "
            + instructions
            + "The subsequent task will connect exactly these elements. Return only the declarations.",
        )
        declaration_schema = tasks.obj(**{key: inventory_schema})
        declaration_options = {"criteria": author_rules(bundle), "repair": repair}
        declaration_data = data
        if source_elements:
            if isinstance(runner, tasks.TaskRunner):
                declaration = runner.perform(*declare, data, declaration_schema, verify_elements,
                                             receipt_only=True, **declaration_options)
            if declaration is None:
                declaration_data = static_declaration_sources(data, bundle, contracts)
                declaration_options.update(verified_retry=unsupported_static_helpers, verified_retry_sources=declaration_data)
        if declaration is None:
            declaration = runner.perform(*declare, declaration_data, declaration_schema, verify_elements,
                                         **declaration_options)
        elements = {key: declaration["answer"][key]}
        if kind == "static":
            elements = {key: bind_static_elements(elements[key], types, static_identifiers, source_elements)}
        if bit_effects:
            elements[key], declaration_repairs = correct_static_bit_members(
                runner, step, elements[key], bit_effects, contracts, repair, author_rules(bundle),
            )
            if next(diagram_bit_state_conflicts(elements[key], bit_effects), None):
                raise ValueError("SWE3_DIAGRAM_SINGLE_BIT_STATE_UNRESOLVED")
        names = diagrams.element_names(kind, elements[key])
        schema = diagrams.links_schema(kind, names)
        data.append(tasks.source("declared-elements", elements))

    def rationale_retry(_previous, issues):
        if issues and all(issue.startswith(f"{DIAGRAM_RATIONALE_PLACEHOLDER}:") for issue in issues):
            return ("rationale",)
        return ()

    retry = {"retry_fields": rationale_retry} if isinstance(runner, tasks.TaskRunner) else {}
    result = runner.perform(
        "author",
        f"view-{unit['id']}-{kind}",
        f"Draw the {kind} detailed-design PlantUML for {unit['id']} ({unit['responsibility']}). Use only the "
        "provided operations and real interactions; show boundary, responsible participants, relevant state/error "
        "paths or types. For a component static view show its named software units and actual dependencies. For a "
        "unit static view show its named operations, parameter and data relationships. "
        + diagrams.GUIDANCE[kind]
        + " Supply plain software names, guards and labels in the structured fields. "
        "The factory serializes them into PlantUML and renders the actual model. Include a short source-based rationale.",
        data,
        schema,
        verify,
        criteria=author_rules(bundle),
        reserve=6500,
        repair=repair,
        **retry,
    )
    if declaration is None:
        return result
    # Both immutable task receipts are inputs to the assembled authored view.
    combined = {k: v for k, v in result.items() if k != "receipt_sha256"}
    relationships = result["answer"]
    if source_elements:
        relationships = bind_static_relationships(relationships, signatures, elements["elements"], static_identifiers)
    if sequence_spellings:
        relationships = bind_sequence_identifiers(relationships, sequence_spellings)
    combined.update(
        answer={**elements, **relationships},
        declaration_receipt=declaration["receipt_sha256"],
        relationship_receipt=result["receipt_sha256"],
    )
    if declaration_repairs:
        combined["declaration_repair_receipts"] = declaration_repairs
    return {**combined, "receipt_sha256": tasks.identity(combined)}


def decomposition(runner, bundle, units):
    schema = tasks.obj(
        units=tasks.array(
            tasks.obj(
                id=T,
                rationale=T,
                private_collaborators=T,
                needs_state={"type": "boolean"},
                needs_activity={"type": "boolean"},
                view_selection=T,
            ),
            1,
        )
    )
    ids = {u["id"] for u in units}

    def verify(doc):
        return (
            []
            if Counter(x["id"] for x in doc["units"]) == Counter(sorted(ids))
            else ["SWE3_UNIT_INVENTORY:one entry for each supplied stable unit"]
        )

    return runner.perform(
        "author",
        "decomposition",
        "Refine the accepted architecture into cohesive software units, using each existing component/scenario "
        "boundary and the supplied stable IDs. Explain the responsibility and any privately owned helpers or calls. "
        "Decide whether each unit needs a state and/or activity view in addition to its static and sequence "
        "views. Justify applicability and any omitted views (especially IRQ, active channel, handle state, DMA). "
        "If a boundary cannot be justified call it out explicitly for inspection.",
        [
            tasks.source("unit-inventory", units),
            tasks.source("accepted-interfaces", bundle["handoff"]["design"]["interfaces"]),
            tasks.source("accepted-decisions", bundle["handoff"]["design"]["deviations"]),
        ],
        schema,
        verify,
        criteria=author_rules(bundle),
        reserve=8000,
    )
