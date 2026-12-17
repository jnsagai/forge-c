"""Serialize source-derived design elements and behavior to self-contained PlantUML."""

import html
import re

from . import swe3_tasks as tasks

T = tasks.TEXT
STRING = {"type": "string"}


def choice(*values):
    return {"type": "string", "enum": list(values)}


INVENTORY = {"static": "elements", "sequence": "participants", "state": "states"}


def element_names(kind, values):
    names = values if kind == "state" else [entry["name"] for entry in values]
    aliases(names)
    if kind == "state" and {"INITIAL", "FINAL"} & set(names):
        raise ValueError("SWE3_DIAGRAM_PSEUDOSTATE:reserve INITIAL and FINAL for boundary transitions")
    for name in names:
        label(name)
    return names


def links_schema(kind, names):
    """Constrain endpoint decoding to the elements the author has actually declared."""
    names = list(names)
    if kind == "sequence":
        entry = tasks.obj(
            sender=choice(*names), receiver=choice(*names), message=T, condition=STRING, kind=choice("call", "return", "signal")
        )
        return tasks.obj(messages=tasks.array(entry, 1), rationale=T)
    origin = choice(*names, "INITIAL") if kind == "state" else choice(*names)
    destination = choice(*names, "FINAL") if kind == "state" else choice(*names)
    entry = tasks.obj(source=origin, target=destination, relationship=T)
    key = "transitions" if kind == "state" else "relationships"
    return tasks.obj(**{key: tasks.array(entry, 1), "rationale": T})


NODE = tasks.obj(
    name=T, kind=choice("component", "unit", "operation", "type", "register", "helper", "interface"), members=tasks.array(T)
)
LINK = tasks.obj(source=T, target=T, relationship=T)
PARTICIPANT = tasks.obj(name=T, kind=choice("actor", "participant", "boundary", "control", "database"))
MESSAGE = tasks.obj(sender=T, receiver=T, message=T, condition=STRING, kind=choice("call", "return", "signal"))
STEP = tasks.obj(action=T, guard=STRING, on_true=tasks.array(T), on_false=tasks.array(T))
SCHEMAS = {
    "static": tasks.obj(elements=tasks.array(NODE, 1), relationships=tasks.array(LINK, 1), rationale=T),
    "sequence": tasks.obj(participants=tasks.array(PARTICIPANT, 1), messages=tasks.array(MESSAGE, 1), rationale=T),
    "state": tasks.obj(states=tasks.array(T, 1), transitions=tasks.array(LINK, 1), rationale=T),
    "activity": tasks.obj(steps=tasks.array(STEP, 1), rationale=T),
}
GUIDANCE = {
    "static": "Name the actual units, operations, data types and dependencies. For each element give a compact "
    "members list of signatures or fields. Reference elements by their exact names at both ends of each relationship.",
    "sequence": "Name the participants, then supply the real ordered calls, signals and returns. Each endpoint must be "
    "one of those exact participant names. Use an empty condition for an unconditional message.",
    "state": "Give the exact state names and transitions including the trigger, guard and effect in relationship. "
    "Use INITIAL as the source for an initial transition and FINAL as the target only for actual termination.",
    "activity": "Supply the control steps in order. For a decision supply its guard and its true and false action "
    "lists. For an unconditional action supply an empty guard and empty branch lists.",
}


def label(value):
    text = " ".join(value.split())
    if not text or re.search(r"\[\[|<img:|%[a-z_]+\(|\\[nr]|@(?:start|end)uml", text, re.I):
        raise ValueError("SWE3_DIAGRAM_LABEL:use a plain, nonempty single label without markup or directives")
    return "".join("&#59;" if char == ";" else html.escape(char, quote=True) for char in text)


def aliases(names):
    found = {}
    for pos, name in enumerate(names, 1):
        if name in found:
            raise ValueError("SWE3_DIAGRAM_DUPLICATE_ELEMENT:" + name[:90])
        found[name] = f"N{pos}"
    return found


def endpoint(name, nodes):
    if name not in nodes:
        raise ValueError("SWE3_DIAGRAM_UNKNOWN_ENDPOINT:" + name[:70] + ":copy one of the declared names exactly")
    return nodes[name]


def to_plantuml(answer):
    lines = ["@startuml"]
    if "elements" in answer:
        nodes = aliases(e["name"] for e in answer["elements"])
        for e in answer["elements"]:
            name, code = e["name"], nodes[e["name"]]
            lines.append(f'class "{label(name)}" as {code} <<{e["kind"]}>>')
            if e["members"]:
                members = r"\n".join(label(m) for m in e["members"])
                lines.append(f"note right of {code} : {members}")
        for link in answer["relationships"]:
            a, b = endpoint(link["source"], nodes), endpoint(link["target"], nodes)
            lines.append(f"{a} --> {b} : {label(link['relationship'])}")
    elif "participants" in answer:
        nodes = aliases(e["name"] for e in answer["participants"])
        for e in answer["participants"]:
            lines.append(f'{e["kind"]} "{label(e["name"])}" as {nodes[e["name"]]}')
        condition = ""
        for m in answer["messages"]:
            guard = m["condition"].strip()
            if guard != condition:
                if condition:
                    lines.append("end")
                if guard:
                    lines.append("opt " + label(guard))
                condition = guard
            arrow = {"call": "->", "return": "-->", "signal": "->>"}[m["kind"]]
            lines.append(f"{endpoint(m['sender'], nodes)} {arrow} {endpoint(m['receiver'], nodes)} : {label(m['message'])}")
        if condition:
            lines.append("end")
    elif "states" in answer:
        nodes = aliases(answer["states"])
        if {"INITIAL", "FINAL"} & nodes.keys():
            raise ValueError("SWE3_DIAGRAM_PSEUDOSTATE:reserve INITIAL and FINAL for transition endpoints")
        for name, code in nodes.items():
            lines.append(f'state "{label(name)}" as {code}')
        for transition in answer["transitions"]:
            a = endpoint(transition["source"], {**nodes, "INITIAL": "[*]"})
            b = endpoint(transition["target"], {**nodes, "FINAL": "[*]"})
            lines.append(f"{a} --> {b} : {label(transition['relationship'])}")
    else:
        lines.append("start")
        for item in answer["steps"]:
            lines.append(":" + label(item["action"]) + ";")
            guard = item["guard"].strip()
            if guard:
                if not item["on_true"] and not item["on_false"]:
                    raise ValueError("SWE3_DIAGRAM_EMPTY_DECISION:supply an actual guarded action")
                lines.append("if (" + label(guard) + ") then (yes)")
                lines.extend(":" + label(s) + ";" for s in item["on_true"])
                if item["on_false"]:
                    lines.append("else (no)")
                    lines.extend(":" + label(s) + ";" for s in item["on_false"])
                lines.append("endif")
            elif item["on_true"] or item["on_false"]:
                raise ValueError("SWE3_DIAGRAM_GUARD_MISSING:identify the condition for the supplied branches")
        lines.append("stop")
    return "\n".join([*lines, "@enduml", ""])
