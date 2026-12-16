"""T009/T046/T047 — generate the v0.4 unattended SWE.1–SWE.6 Fabro workflow (DOT) + run binding.

Graph per phase n:  (SWE.3: regmap -> ll -> hal -> fix ->; SWE.4: swe4_scaffold -> swe4_test_author ->)
                    swe{n}_author -> swe{n}_author_gate -[ok]->
                    (SWE.3: swe3_verify ->) swe{n}_inspector
                    -> swe{n}_inspect_gate -[ok]-> next phase ... ; any gate failure -> swe{n}_route
                    swe{n}_route -[ok: rework budget left]-> swe{n}_author | -[fail]-> finalize
After SWE.6: release_manager (agent, read-only) -> finalize (deterministic packager) -> exit.
Every terminal path reaches `finalize` (T046). Failure edges are the unconditional fallback (fail
closed: any non-success outcome reworks or blocks); success edges are `outcome=succeeded` conditions.
Agents never route: only command-node exit codes do.
No human gate nodes exist. Product (driver) defects loop in SWE phases; infrastructure faults are
handled by the external supervisor/repair path, not by this graph (T047).
"""
from __future__ import annotations

import sys

from ..common import REPO_ROOT
from ..inspection.engine import PHASES
from ..policy.authz import Binding

UPSTREAM_LOOPS = 2  # ADR-0008: run-wide cross-phase loop budget (= defects.UPSTREAM_LOOP_BUDGET)
REWORK_CYCLES = 3  # checklist policy maximum_rework_cycles
PROGRESS_EXTRA_CYCLES = 2  # owner decision 2026-10-18: rework-policy.yaml max_extra_cycles (gate.extra_cycles)
# Fabro kills the run when a node is entered beyond max_visits (probe P2, ADR-0008). The rework budget is per epoch
# (owner decision 2026-10-15): each upstream loop gives every phase 1 + REWORK_CYCLES (+ progress extension) visits.
MAX_VISITS = (1 + REWORK_CYCLES + PROGRESS_EXTRA_CYCLES) * (1 + UPSTREAM_LOOPS)
# CAPA-199: time-box continuation nodes are re-entered once per 240 s box; their visit cap is not a rework budget.
CONTINUATION_MAX_VISITS = 100_000
ONCE = 1 + UPSTREAM_LOOPS  # single-pass nodes (scaffolds' authors, LL/HAL authors) re-entered by upstream loops


def _q(s: str) -> str:
    return s.replace("\\", "\\\\").replace('"', '\\"')


def _env() -> str:
    """Fabro command nodes do not inherit the Forge-C environment: pass code and data locations explicitly
    (r47: the SWE.2 gate could not find the pinned PlantUML jar)."""
    import os
    import shlex

    from ..common import state_dir

    pp = REPO_ROOT / "factory" / "python"
    sd = state_dir()
    root = os.environ.get("FORGE_DATA_ROOT") or str(sd.parent)
    env = f"PYTHONPATH={pp} FORGE_STATE_DIR={shlex.quote(str(sd))} FORGE_DATA_ROOT={shlex.quote(root)}"
    # F011-T036 (first Fabro run on local-rtx-v2-omniverse2): without the profile the local runner called the v1
    # gateway port (CALL_FAILED: connection refused); set only inside a local stack, so other graphs are unchanged
    prof = os.environ.get("FORGE_LRTX_PROFILE")
    env += f" FORGE_LRTX_PROFILE={shlex.quote(prof)}" if prof else ""
    # CAPA-203 (WO-F014-SWE1-WWDGL-20261109-L44E): a line-local order's runner nodes charged their tool calls to the
    # default (conductor) queue, which does not know the line mission: every check_inspection was denied
    # MISSION_NOT_REGISTERED. The launcher's queue scope reaches the nodes like the other locations.
    scope = os.environ.get("FORGE_AFO_QUEUE_SCOPE")
    return env + (f" FORGE_AFO_QUEUE_SCOPE={shlex.quote(scope)}" if scope else "")


def gate_cmd(phase: str, step: str, check: str = "") -> str:
    extra = f" --check {check}" if check else ""
    return (f"{_env()} {sys.executable} -m forge_factory.inspection.gate --workspace . "
            f"--phase {phase} --step {step}{extra}")


def author_prompt(n: int) -> str:
    from .prompts import author_prompt as ap

    return ap(f"SWE.{n}")


def inspector_prompt(n: int) -> str:
    from .prompts import inspector_prompt as ip

    return ip(f"SWE.{n}")


def scaffold_cmd() -> str:
    return f"{_env()} {sys.executable} -m forge_factory.workflow.scaffold --workspace ."


def robot_scaffold_cmd() -> str:
    return f"{_env()} {sys.executable} -m forge_factory.workflow.robot_scaffold --workspace ."


def unit_scaffold_cmd() -> str:
    return f"{_env()} {sys.executable} -m forge_factory.inspection.unit_scaffold --workspace ."


def regmap_cmd() -> str:
    return f"{_env()} {sys.executable} -m forge_factory.inspection.regmap --workspace ."


def finalize_cmd(work_order: str) -> str:
    return f"{_env()} {sys.executable} -m forge_factory.release.finalize --workspace . --run-id {work_order}"


CODE_NODES = ("swe3_ll_author", "swe3_hal_author", "swe3_fix_author", "swe3_author", "swe4_test_author", "swe4_author",
              "swe5_target_author", "swe6_test_author")
MODEL_ATTR = "model"  # Fabro 0.362 per-node model attribute (live-verified, ADR-0005 #15)


def scale_timeouts(dot: str, scale: float) -> str:
    """Owner trial 2026-10-20 (local Qwen at ~3 tokens/s on an 8 GB GPU): every node timeout multiplied by `scale`.
    Opt-in per work order (workorder --timeout-scale, recorded in the manifest); scale 1 leaves the graph unchanged."""
    if scale == 1:
        return dot
    import re

    return re.sub(r'timeout="(\d+)s"', lambda m: f'timeout="{int(round(int(m.group(1)) * scale))}s"', dot)


def build(work_order: str, phases: list[str] | None = None, goal: str | None = None,
          sections: dict[str, str] | None = None, code_model: str | None = None,
          chunk_lines: int = 40, layer: str = "LL+HAL", trace: bool = False,
          isolation: bool = False, brownfield: str | None = None, peripheral: str | None = None,
          delivery_style: str | None = None, structured: dict | None = None,
          recovery_plan: dict | None = None, operation_scope: dict | None = None,
          execution_policy: dict | None = None, assessment_manifest: dict | None = None,
          stop_after: str | None = None, uspec_gtest: bool = False,
          provided_api: dict | None = None, provided_code_handoff: bool = False,
          hal_standalone: bool = False) -> tuple[str, dict]:
    """`code_model`: optional local model for the C code/test author nodes only (trial profile, ADR-0005 #15).
    `chunk_lines`: max lines per write/edit call (40 for local models whose long tool calls are dropped).
    `structured` (feature 010, explicit local profile only): {"phases": [...], "model": ...} - those phases' authors
    run as structured-task command nodes; None leaves the graph byte-identical (frozen compatibility fixtures).
    `stop_after` (owner 2026-10-31, phase-scoped runs: "we must test just the SWE.1"): the graph holds only the phases
    up to that one (nodes, upstream/return chains, structured rewiring); after its inspection gate the run goes to the
    Release Manager and the finalizer. None leaves the graph byte-identical."""
    from . import prompts

    prompts.CHUNK["lines"] = chunk_lines
    prompts.LAYER["layer"] = layer  # ADR-0009: LL | HAL | LL+HAL
    prompts.TRACE["on"] = trace  # owner addendum 2026-10-17: trace rules for work orders with the trace profile
    prompts.ISOLATION["on"] = isolation and layer == "HAL"  # CAPA-038: HAL unit tests on the generated LL test double
    prompts.UNIT_VERIFICATION["gtest"] = uspec_gtest  # owner 2026-11-03: per-USPEC GoogleTest unit tests (SWE.4 UT ids)
    prompts.PROVIDED_API["api"] = provided_api if layer == "HAL" else None  # CAPA-131: ST LL instance API
    prompts.PROVIDED_CODE_HANDOFF["enabled"] = provided_code_handoff and layer == "HAL" and uspec_gtest and not brownfield
    prompts.STANDALONE["on"] = hal_standalone and layer == "HAL"  # F015: ST's classic HAL, no provided LL
    prompts.BROWNFIELD["mode"] = brownfield  # feature 008: delivered code (FROZEN | FIX_ALLOWED), None = greenfield
    prompts.BROWNFIELD["style"] = delivery_style if brownfield else None  # ST pilot: "cmsis" test prompts
    from ..operation_scope import scoped
    from ..peripheral import load as load_profile

    prompts.PERIPHERAL["profile"] = scoped(load_profile(peripheral), operation_scope) if peripheral else None
    # The peripheral catalog is a seed, not authority to omit literal owner scope.
    # Reset on every build so another work order cannot inherit this scope.
    prompts.ASSESSMENT["manifest"] = assessment_manifest
    if execution_policy and execution_policy.get("purpose") == "QM" and not assessment_manifest:
        raise ValueError("QM_ASSESSMENT_MANIFEST_REQUIRED")
    if stop_after is not None and assessment_manifest and assessment_manifest.get("delivery_first"):
        raise ValueError("STOP_AFTER_DELIVERY_FIRST_UNSUPPORTED")  # delivery-first prepends SWE.3 code authoring
    dot, nodes = _build(work_order, phases, goal, sections, assessment_manifest, stop_after,
                        provided_code_handoff and layer == "HAL" and uspec_gtest and not brownfield)
    if structured and stop_after is not None:  # rewire only the phases the scoped graph contains
        kept = PHASES[:PHASES.index(stop_after) + 1]
        structured = {**structured, **{k: [p for p in structured.get(k) or [] if p in kept]
                                       for k in ("phases", "inspect_phases") if k in structured}}
    from ..governance.level import FUNCTIONAL, swe1_level

    if swe1_level(assessment_manifest) == FUNCTIONAL:  # feature 020: governance before the functional SWE.1 author
        if not structured or "SWE.1" not in (structured.get("phases") or []):
            raise ValueError("SWE1_FUNCTIONAL_NEEDS_STRUCTURED_SWE1")
        structured = {**structured, "swe1_governance": True}
    if structured and structured.get("c_parameter_list_note") is True:
        import re

        from ..acp import statements
        from ..lrtx.c_language_context import NOTE

        selected = {name for name, role in nodes.items() if role.get("phase") == "SWE.1"
                    and role["role"].endswith(("-author", "-inspector"))}
        edits = [(start, end, re.sub(r'(\bprompt=")', lambda m: m.group(1) + _q(NOTE) + " ",
                                     dot[start:end], count=1))
                 for start, end, _index, name, attrs in statements(dot) if name in selected and 'prompt="' in attrs]
        for start, end, text in reversed(edits):
            dot = dot[:start] + text + dot[end:]
    if recovery_plan is not None:
        import re

        from ..afo.recovery_context import note

        owner = recovery_plan.get("owner_phase") or recovery_plan["affected_phase"]
        extra = _q(note(recovery_plan))
        for node, role in nodes.items():
            if role.get("phase") == owner and role["role"].endswith("-author"):
                pattern = rf'(  {re.escape(node)} \[.*?prompt=")((?:\\.|[^"\\])*)"'
                dot = re.sub(pattern, lambda m: m.group(1) + m.group(2) + extra + '"', dot, flags=re.S)
    if structured:
        dot = structured_authors(dot, structured, nodes)
        from ..inspection.swe1_progress import enabled as progress_rework_enabled

        if progress_rework_enabled(assessment_manifest or {}):
            import re

            # The evidence gate controls author rework. Keep only the engine guard used for time-box continuations.
            dot = re.sub(rf"(^  swe1_\w+ \[[^\n]*?\bmax_visits=){MAX_VISITS}\b",
                         lambda m: m[1] + str(CONTINUATION_MAX_VISITS), dot, flags=re.M)
    from ..development_execution import DEMO, DEMO_REPAIR

    if execution_policy and execution_policy.get("name") in (DEMO, DEMO_REPAIR):
        from ..development_demonstration import workflow

        dot, nodes = workflow(dot, nodes, gate_cmd, repair=execution_policy["name"] == DEMO_REPAIR)
    if code_model:
        for n in CODE_NODES:
            if n in nodes:
                dot = dot.replace(f"  {n} [label=", f'  {n} [{MODEL_ATTR}="{_q(code_model)}", label=', 1)
                nodes[n] = {**nodes[n], "model": code_model}
    if execution_policy:
        import re

        from .. import development_execution as development

        if execution_policy != development.binding(execution_policy.get("name"), execution_policy.get("purpose", "ASPICE_ONLY")):
            raise ValueError("DEVELOPMENT_EXECUTION_BINDING_CHANGED")
        if execution_policy["name"] == development.HIGH:
            visits = execution_policy["max_phase_repair_passes"] + 2
            dot = re.sub(r"max_visits=(\d+)", lambda m: "max_visits=" +
                         str(visits if int(m[1]) > 1 else 1), dot)
            dot = dot.replace('loop_restart_signature_limit="8"', 'loop_restart_signature_limit="10000"')
            # One bounded model-free downstream activity; the failed phase still follows
            # its original upstream/finalize chain. There is no acceptance/phase-skip edge.
            edge = re.search(r"^  swe3_route -> (\w+)\n", dot, re.M)
            if edge:
                node = "swe3_independent_unit_recheck"
                import os
                import shlex

                operator = os.environ.get("FORGE_OPERATIONS_INTENT")
                op_env = f" FORGE_OPERATIONS_INTENT={shlex.quote(operator)}" if operator else ""
                cmd = f"{_env()}{op_env} {sys.executable} -m forge_factory.development_diagnostics --workspace ."
                dot = dot[:edge.start()] + (
                    f'  swe3_route -> {node}\n'
                    f'  {node} [shape=parallelogram, label="Provisional unchanged unit recheck", '
                    f'max_visits={visits}, timeout="1000s", script="{_q(cmd)}"]\n'
                    f'  {node} -> {edge.group(1)}\n') + dot[edge.end():]
    if assessment_manifest and assessment_manifest.get("purpose") == "QM":
        import re

        from ..acp import statements
        from ..release import qm

        note = _q(qm.prompt_scope(qm.selected(assessment_manifest)))
        edits = [(start, end, re.sub(r'(\bprompt=")', lambda m: m.group(1) + note + " ", dot[start:end], count=1))
                 for start, end, _index, name, attrs in statements(dot) if name in nodes and 'prompt="' in attrs]
        for start, end, text in reversed(edits):
            dot = dot[:start] + text + dot[end:]
    if assessment_manifest and assessment_manifest.get("delivery_first"):
        from ..delivery_first import workflow as delivery_workflow

        dot, nodes = delivery_workflow(dot, nodes, assessment_manifest, _env(), sys.executable)
    return dot, nodes


def swap_node(dot: str, node: str, label: str, cmd: str, timeout_s: int) -> str:
    """Replace the WHOLE node statement: agent prompts can span several lines (code examples, CAPA-051), so the
    statement is found with the quote-aware parser the ACP conversion uses, not a single-line pattern."""
    from ..acp import statements

    hit = next(((st, en) for st, en, _i, name, attrs in statements(dot) if name == node and "label=" in attrs),
               None)
    if hit is None:
        raise ValueError(f"STRUCTURED_NODE_MISSING:{node}")
    new = (f'  {node} [shape=parallelogram, label="{label}", max_visits={MAX_VISITS}, timeout="{timeout_s}s", '
           f'script="{_q(cmd)}"]')
    return dot[:hit[0]] + new + dot[hit[1]:]


def pipe_gate(dot: str, gate_node: str, src_node: str, label: str, reply: str, phase: str, step: str) -> str:
    """A gate that read the agent's response context reads the structured runner's persisted reply instead."""
    import re

    rx = re.compile(rf'^  {gate_node} \[shape=parallelogram, label="{re.escape(label)}", '
                    rf'stdin_source="context.response.{src_node}", script="(.*)"\]$', re.M)
    m = rx.search(dot)
    if not m:
        raise ValueError(f"STRUCTURED_GATE_MISSING:{gate_node}")
    cmd = f"cat {reply} | {gate_cmd(phase, step)}"
    return dot[:m.start()] + f'  {gate_node} [shape=parallelogram, label="{label}", script="{_q(cmd)}"]' + \
        dot[m.end():]


def runner_cmd() -> str:
    return f"{_env()} {sys.executable} -m forge_factory.lrtx.runner"


def continuation(dot: str, node: str, gate_node: str, step: str, phase: str, structured: dict) -> str:
    """node -> check -[CONTINUE]-> more -> check ...; check -[done]-> gate. The continuation node has its own
    visit limit, so time boxes never consume the phase's authored visit/rework budget."""
    if structured.get("demonstration"):
        return dot
    run, t, box = runner_cmd(), structured.get("timeout_s", 3600), int(structured.get("visit_time_s", 1200))
    chk, more = f"{node}_cont", f"{node}_more"
    model = structured.get("inspector_model" if step in ("inspect", "iq-inspect") else "author_model") or structured["model"]
    cmd = f"{run} {step} --phase {phase} --workspace . --model {model} --time-budget {box} --resume"
    edge = f"  {node} -> {gate_node}\n"
    if edge not in dot:
        raise ValueError(f"STRUCTURED_EDGE_MISSING:{node}->{gate_node}")
    return dot.replace(edge, "\n".join([
        f'  {chk} [shape=parallelogram, label="{phase} {step} time-box check", max_visits={CONTINUATION_MAX_VISITS}, '
        f'script="{_q(f"{run} continue-check --phase {phase} --workspace . --of {step}")}"]',
        f'  {more} [shape=parallelogram, label="{phase} structured {step} (continued)", '
        f'max_visits={CONTINUATION_MAX_VISITS}, timeout="{t}s", script="{_q(cmd)}"]',
        f"  {node} -> {chk}", f'  {chk} -> {more} [condition="outcome=succeeded"]', f"  {chk} -> {gate_node}",
        f"  {more} -> {chk}"]) + "\n", 1)


def phase1_nodes(dot: str, structured: dict) -> str:
    """Feature 018 (owner 2026-11-09): SWE.1 phase 1 between the author and its freeze gate - every requirement is
    inspected on its own (inspector model) and a flagged one is reworked alone (author model) until none needs rework:
      swe1_author -> swe1_iq_inspect -> swe1_iq_check -[rework]-> swe1_iq_rework -> swe1_iq_inspect
                                        swe1_iq_check -[done]-> swe1_author_gate
    The rounds are bounded in code (per requirement); the nodes' visit limits never use the phase's rework budget."""
    run, t, box = runner_cmd(), structured.get("timeout_s", 3600), int(structured.get("visit_time_s", 1200))
    am = structured.get("author_model") or structured["model"]
    im = structured.get("inspector_model") or structured["model"]
    edge = "  swe1_author -> swe1_author_gate\n"
    if edge not in dot:
        raise ValueError("STRUCTURED_EDGE_MISSING:swe1_author->swe1_author_gate")
    ins = f"{run} iq-inspect --phase SWE.1 --workspace . --model {im} --time-budget {box}"
    rew = f"{run} iq-rework --phase SWE.1 --workspace . --model {am} --time-budget {box}"
    chk = f"{run} iq-check --phase SWE.1 --workspace ."
    v = CONTINUATION_MAX_VISITS
    dot = dot.replace(edge, "\n".join([
        "  swe1_author -> swe1_iq_inspect",
        f'  swe1_iq_inspect [shape=parallelogram, label="SWE.1 phase 1: inspect each requirement on its own", '
        f'max_visits={v}, timeout="{t}s", script="{_q(ins)}"]',
        "  swe1_iq_inspect -> swe1_iq_check",
        f'  swe1_iq_check [shape=parallelogram, label="SWE.1 phase 1: requirement rework pending check", '
        f'max_visits={v}, script="{_q(chk)}"]',
        '  swe1_iq_check -> swe1_iq_rework [condition="outcome=succeeded"]',
        "  swe1_iq_check -> swe1_author_gate",
        f'  swe1_iq_rework [shape=parallelogram, label="SWE.1 phase 1: rework each flagged requirement alone", '
        f'max_visits={v}, timeout="{t}s", script="{_q(rew)}"]',
        "  swe1_iq_rework -> swe1_iq_inspect"]) + "\n", 1)
    dot = continuation(dot, "swe1_iq_inspect", "swe1_iq_check", "iq-inspect", "SWE.1", structured)
    return continuation(dot, "swe1_iq_rework", "swe1_iq_inspect", "iq-rework", "SWE.1", structured)


def governance_nodes(dot: str, structured: dict) -> str:
    """Feature 020 (functional-level SWE.1 only): the governance package before the SWE.1 author -
      start -> swe1_governance -> swe1_governance_check -[coverage passed]-> swe1_author
                                 swe1_governance_check -[otherwise]-> finalize (SWE.1 stops, items named)
    The governance node is a structured task of the author model with the usual time-box continuation."""
    run, t, box = runner_cmd(), structured.get("timeout_s", 3600), int(structured.get("visit_time_s", 1200))
    am = structured.get("author_model") or structured["model"]
    edge = "  start -> swe1_author\n"
    if edge not in dot:
        raise ValueError("STRUCTURED_EDGE_MISSING:start->swe1_author")
    gov = f"{run} governance --phase SWE.1 --workspace . --model {am} --time-budget {box}"
    chk = f"{run} governance-check --phase SWE.1 --workspace ."
    dot = dot.replace(edge, "\n".join([
        "  start -> swe1_governance",
        f'  swe1_governance [shape=parallelogram, label="SWE.1 governance package (actors, use cases, open points)", '
        f'max_visits={MAX_VISITS}, timeout="{t}s", script="{_q(gov)}"]',
        "  swe1_governance -> swe1_governance_check",
        f'  swe1_governance_check [shape=parallelogram, label="SWE.1 governance coverage check", '
        f'max_visits={MAX_VISITS}, script="{_q(chk)}"]',
        '  swe1_governance_check -> swe1_author [condition="outcome=succeeded"]',
        "  swe1_governance_check -> finalize"]) + "\n", 1)
    return continuation(dot, "swe1_governance", "swe1_governance_check", "governance", "SWE.1", structured)


def structured_authors(dot: str, structured: dict, nodes: dict | None = None) -> str:
    """Feature 010 (explicit local profile only; ADR-0014): replace agent nodes of the listed phases with the profile's
    structured-task runner (a command node with the same id, edges, role binding and visit limit):
      phases          the author node (`lrtx.runner author`)
      inspect_phases  the inspector node (`lrtx.runner inspect`)
      reinspect       after a failed cycle, a valid never-inspected baseline goes back to the inspector without
                      re-running authorship (`lrtx.reinspect`, LRTX-T018); otherwise the existing route target.
    Command nodes expose no response context, so the unchanged gates read the runner's persisted reply instead of
    stdin_source. Without `structured` the graph is byte-identical (frozen compatibility fixtures)."""
    import re
    import shlex

    run = runner_cmd()
    am = structured.get("author_model") or structured["model"]  # in-run model swap: per-role models (owner 2026-10-31)
    im = structured.get("inspector_model") or structured["model"]
    t = structured.get("timeout_s", 3600)
    box = int(structured.get("visit_time_s", 1200))

    def swap(dot: str, node: str, label: str, cmd: str, timeout_s: int) -> str:
        return swap_node(dot, node, label, cmd, timeout_s)

    def pipe(dot: str, gate_node: str, src_node: str, label: str, reply: str, phase: str, step: str) -> str:
        return pipe_gate(dot, gate_node, src_node, label, reply, phase, step)

    def cont(dot: str, node: str, gate_node: str, step: str, phase: str) -> str:
        return continuation(dot, node, gate_node, step, phase, structured)

    for phase in structured.get("phases", []):
        n = phase[-1]
        if phase == "SWE.3":  # code tasks in the LL author / fix author nodes, then the deterministic design author
            code = f"{run} code --phase SWE.3 --workspace . --model {am} --time-budget {box}"
            dot = swap(dot, "swe3_ll_author", "SWE.3 structured unit code (local profile)", code, t)
            dot = swap(dot, "swe3_fix_author", "SWE.3 structured unit code: resume or rework (local profile)",
                       code + " --resume", t)
            nxt = "swe3_units" if "  swe3_fix_author -> swe3_units\n" in dot else "swe3_author"
            dot = cont(dot, "swe3_fix_author", nxt, "code", phase)
        if phase in ("SWE.4", "SWE.5", "SWE.6"):  # test tasks in the test author node; the author node resumes + report
            node = {"SWE.4": "swe4_test_author", "SWE.5": "swe5_target_author", "SWE.6": "swe6_test_author"}[phase]
            tests = f"{run} tests --phase {phase} --workspace . --model {am} --time-budget {box}"
            dot = swap(dot, node, f"{phase} structured tests (local profile)", tests, t)
            dot = cont(dot, node, f"swe{n}_author", "tests", phase)
        dot = swap(dot, f"swe{n}_author", f"{phase} structured author (local profile)",
                   f"{run} author --phase {phase} --workspace . --model {am} --time-budget {box}", t)
        dot = pipe(dot, f"swe{n}_author_gate", f"swe{n}_author", f"{phase} freeze gate",
                   f".forge-run/lrtx/{phase}/reply.json", phase, "author")
        if phase == "SWE.1" and structured.get("two_phase_inspection"):  # feature 018 (owner 2026-11-09)
            dot = phase1_nodes(dot, structured)
            dot = cont(dot, "swe1_author", "swe1_iq_inspect", "author", phase)
            if nodes is not None:  # the line-product check binds every model node to a declared role (WWDGL-L44)
                nodes["swe1_iq_inspect"] = dict(nodes["swe1_inspector"])
                nodes["swe1_iq_rework"] = dict(nodes["swe1_author"])
        else:
            dot = cont(dot, f"swe{n}_author", f"swe{n}_author_gate", "author", phase)
        if phase == "SWE.1" and structured.get("swe1_governance"):  # feature 020 (functional-level orders only)
            dot = governance_nodes(dot, structured)
            if nodes is not None:  # the governance task runs under the swe1-author role and skill
                nodes["swe1_governance"] = dict(nodes["swe1_author"])
    for phase in structured.get("inspect_phases", []):
        n = phase[-1]
        dot = swap(dot, f"swe{n}_inspector", f"{phase} structured inspector (local profile)",
                   f"{run} inspect --phase {phase} --workspace . --model {im} --time-budget {box}", t)
        dot = pipe(dot, f"swe{n}_inspect_gate", f"swe{n}_inspector", f"{phase} inspection gate",
                   f".forge-run/lrtx/{phase}/inspect-reply.json", phase, "inspect")
        dot = cont(dot, f"swe{n}_inspector", f"swe{n}_inspect_gate", "inspect", phase)
    if structured.get("reinspect"):
        for phase in PHASES:
            n = phase[-1]
            rt, ri, ins = f"swe{n}_route", f"swe{n}_reinspect", f"swe{n}_inspector"
            if f"  {rt} [" not in dot:
                continue  # a phase outside a phase-scoped graph (--stop-after)
            m = re.search(rf'^  {rt} -> (\w+) \[condition="outcome=succeeded"\]$', dot, re.M)
            if not m:
                raise ValueError(f"STRUCTURED_ROUTE_MISSING:{rt}")
            target = m.group(1)
            chk = f"{_env()} {sys.executable} -m forge_factory.lrtx.reinspect --phase {phase} --workspace ."
            dot = dot[:m.start()] + "\n".join([
                f'  {rt} -> {ri} [condition="outcome=succeeded"]',
                f'  {ri} [shape=parallelogram, label="{phase} direct re-inspection check (valid, never-inspected '
                f'baseline)", max_visits={MAX_VISITS}, script="{_q(chk)}"]',
                f'  {ri} -> {ins} [condition="outcome=succeeded"]', f"  {ri} -> {target}"]) + dot[m.end():]
    for phase in structured.get("phase_acceptance", []):
        n = phase[-1]
        route, inspector = f"swe{n}_route", f"swe{n}_inspector"
        edge = re.search(rf'^  {route} -> (\w+) \[condition="outcome=succeeded"\]$', dot, re.M)
        if edge is None:
            continue
        select, repair, freeze = (f"swe{n}_editorial_{suffix}" for suffix in ("check", "author", "freeze"))
        select_cmd = gate_cmd(phase, "editorial-check")
        repair_cmd = (f"{run} editorial --phase {phase} --workspace . --model {shlex.quote(am)} "
                      f"--time-budget {box} --node {repair}")
        freeze_cmd = gate_cmd(phase, "editorial-freeze")
        dot = dot[:edge.start()] + "\n".join([
            f'  {route} -> {select} [condition="outcome=succeeded"]',
            f'  {select} [shape=parallelogram, label="{phase} check for editorial-only rework", '
            f'max_visits={CONTINUATION_MAX_VISITS}, script="{_q(select_cmd)}"]',
            f'  {repair} [shape=parallelogram, label="{phase} one finding and author checklist", '
            f'max_visits={CONTINUATION_MAX_VISITS}, timeout="{t}s", script="{_q(repair_cmd)}"]',
            f'  {freeze} [shape=parallelogram, label="{phase} freeze editorial rework", '
            f'max_visits={CONTINUATION_MAX_VISITS}, script="{_q(freeze_cmd)}"]',
            f'  {select} -> {repair} [condition="outcome=succeeded"]', f"  {select} -> {edge.group(1)}",
            f"  {repair} -> {freeze}", f'  {freeze} -> {inspector} [condition="outcome=succeeded"]',
            f"  {freeze} -> {route}"]) + dot[edge.end():]
        if nodes is not None:
            nodes[repair] = dict(nodes[f"swe{n}_author"])
        dot = re.sub(rf"(^  swe{n}_\w+ \[[^\n]*?\bmax_visits=){MAX_VISITS}\b",
                     lambda match: match[1] + str(CONTINUATION_MAX_VISITS), dot, flags=re.M)
    acceptance_phases = set(structured.get("phase_acceptance") or [])
    if structured.get("partial_inspection"):
        acceptance_phases.add("SWE.1")
    if structured.get("advisory") or acceptance_phases:
        # owner decision 2026-10-26 ("Advisory + calibrate"): the route's failure edge passes an advisory node that
        # continues to the next phase (SWE.6: the Release Manager) only after the route gate recorded
        # ADVISORY_CONTINUE (ladder exhausted, gap registered); every other failure keeps the upstream/finalize chain
        for phase in PHASES:
            if not (structured.get("advisory") or phase in acceptance_phases):
                continue
            n = phase[-1]
            rt, adv, ig = f"swe{n}_route", f"swe{n}_advisory", f"swe{n}_inspect_gate"
            nxt = re.search(rf'^  {ig} -> (\w+) \[condition="outcome=succeeded"\]$', dot, re.M)
            edge = f"  {rt} -> upstream_swe1\n"
            if not nxt or edge not in dot:
                continue  # a phase outside this graph (restart / partial runs)
            timeout = ' timeout="330s",' if phase == "SWE.1" and structured.get("partial_inspection") else ""
            dot = dot.replace(edge, "\n".join([
                f'  {rt} -> {adv}',
                f'  {adv} [shape=parallelogram, label="{phase} advisory continue check (gap registered)", '
                f'max_visits={MAX_VISITS},{timeout} script="{_q(gate_cmd(phase, "advisory"))}"]',
                f'  {adv} -> {nxt.group(1)} [condition="outcome=succeeded"]', f"  {adv} -> upstream_swe1"]) + "\n", 1)
    if structured.get("partial_inspection") and not structured.get("partial_inspection_terminal"):
        edge = re.search(r'^  swe2_inspect_gate -> (swe3_\w+) \[condition="outcome=succeeded"\]$', dot, re.M)
        if edge:
            stop = gate_cmd("SWE.2", "partial-pilot-boundary")
            dot = dot[:edge.start()] + "\n".join([
                '  swe2_inspect_gate -> partial_pilot_boundary [condition="outcome=succeeded"]',
                f'  partial_pilot_boundary [shape=parallelogram, label="SWE.2 pilot boundary", script="{_q(stop)}"]',
                f'  partial_pilot_boundary -> {edge.group(1)} [condition="outcome=succeeded"]',
                '  partial_pilot_boundary -> release_manager',
            ]) + dot[edge.end():]
            dot = dot.replace(f'  swe2_advisory -> {edge.group(1)} [condition="outcome=succeeded"]',
                              '  swe2_advisory -> partial_pilot_boundary [condition="outcome=succeeded"]')
    if structured.get("author_model") or structured.get("inspector_model"):
        dot = serve_swaps(dot, structured, nodes)
    return dot


def external_model_service(root: str | None) -> bool:
    """Feature 017 (FR-029, T048): a lane whose root holds `model-service.yaml` with `mode: external` reaches its models
    through the external model service, which swaps on demand. Such a lane adds no `<node>_serve` nodes: `lrtx.stack serve`
    (pinned by the owner lane's transport proof, external mode deferred to the cutover) would fail closed there. Never
    true for the owner or production lanes: their roots are refused, so a stray file cannot remove their swaps."""
    from ..modelservice.lane_run import external_model_service as ems

    return ems(root) is not None


def serve_swaps(dot: str, structured: dict, nodes: dict | None = None) -> str:
    """Owner 2026-10-31 ("go ahead with the swap"): before every node that calls a model, a deterministic node makes the
    stack's llama-server serve that node's model (`lrtx.stack serve`, a no-op when it already does). Structured author
    nodes use the author model, inspector nodes the inspector model (including native inspectors), other native nodes
    the run model. A failed
    swap goes to the finalizer: the run ends closed, never on another model."""
    import os
    import re
    import shlex

    from ..acp import _split_attrs, native_agent_nodes, statements

    root = os.environ.get("FORGE_LRTX_ROOT")
    if not root:
        raise ValueError("MODEL_SWAP_REQUIRES_LRTX_ROOT")
    am = structured.get("author_model") or structured["model"]
    im = structured.get("inspector_model") or structured["model"]
    native_inspectors = {name for name in native_agent_nodes(dot)
                         if structured.get("inspector_model") and
                         (nodes or {}).get(name, {}).get("role", "").endswith("-inspector")}
    edits = []
    for start, end, indent, name, attrs in statements(dot):
        if name in native_inspectors:
            kept = ", ".join(a for a in _split_attrs(attrs) if not a.startswith(MODEL_ATTR + "="))
            edits.append((start, end, f'{indent}{name} [{MODEL_ATTR}="{_q(im)}", {kept}]'))
            nodes[name]["model"] = im
    for start, end, text in reversed(edits):
        dot = dot[:start] + text + dot[end:]
    if external_model_service(root):  # 017 FR-029: the model service swaps on demand; the lane never serves a model
        return dot
    models: dict[str, str] = {}
    for _st, _en, _i, name, attrs in statements(dot):
        if re.search(r"forge_factory\.lrtx\.runner (?:inspect|iq-inspect) ", attrs):
            models[name] = im
        elif re.search(r"forge_factory\.lrtx\.runner (?:author|code|tests|iq-rework|governance|editorial) ", attrs):
            models[name] = am
    for name in native_agent_nodes(dot):
        models.setdefault(name, im if name in native_inspectors else structured["model"])
    if not dot.endswith("}\n"):
        raise ValueError("MODEL_SWAP_GRAPH_END_MISSING")
    added = []
    native_phases = {f"swe{phase[-1]}" for phase in structured.get("phase_acceptance", [])}
    for node, model in sorted(models.items()):
        sv = f"{node}_serve"
        dot = re.sub(rf'^  (\w+) -> {node}( \[condition="[^"]*"\])?$',
                     lambda m, sv=sv: m.group(0) if m.group(1) == sv else f"  {m.group(1)} -> {sv}{m.group(2) or ''}",
                     dot, flags=re.M)
        line_context = ""
        if os.environ.get("FORGE_LINE_STACK_PAYLOAD") or os.environ.get("FORGE_LINE_STACK_PAYLOAD_SHA256"):
            for key in ("FORGE_LINE_STACK_PAYLOAD", "FORGE_LINE_STACK_PAYLOAD_SHA256", "FORGE_OPERATIONS_PROFILE",
                        "FORGE_OPERATIONS_INTENT", "FORGE_DURABLE_AUTONOMY", "FORGE_AFO_QUEUE_SCOPE",
                        "FORGE_OWNER_DEVELOPMENT_RECORD", "FORGE_OWNER_DEVELOPMENT_SHA256",
            "FORGE_AFO_POLICY", "FORGE_AFO_AUTH_DIR", "FORGE_AFO_ALLOWED_SIGNERS", "FORGE_DURABLE_NATIVE_HEADER",
                        "FORGE_LINE_STACK_ROOT", "FORGE_LINE_GPU_LOCK", "FORGE_LINE_FABRO_PORT", "FORGE_LINE_LAUNCH_DIR"):
                if key in os.environ:
                    line_context += f" {key}={shlex.quote(os.environ[key])}"
        cmd = (f"{_env()}{line_context} FORGE_LRTX_ROOT={shlex.quote(root)} {sys.executable} -m forge_factory.lrtx.stack serve "
               f"--model {shlex.quote(model)} --workspace .")
        visits = CONTINUATION_MAX_VISITS if node.split("_", 1)[0] in native_phases else 8 * MAX_VISITS
        added += [f'  {sv} [shape=parallelogram, label="Serve {_q(model)} for {node} (in-run model swap)", '
                  f'max_visits={visits}, timeout="900s", script="{_q(cmd)}"]',
                  f'  {sv} -> {node} [condition="outcome=succeeded"]', f"  {sv} -> finalize"]
    return dot[:-2] + "\n".join(added) + "\n}\n"


def _build(work_order: str, phases: list[str] | None = None, goal: str | None = None,
           sections: dict[str, str] | None = None, assessment_manifest: dict | None = None,
           stop_after: str | None = None, provided_code_handoff: bool = False) -> tuple[str, dict]:
    from . import prompts

    prompts.SECTIONS.clear()
    prompts.SECTIONS.update(sections or {})
    phases = phases or PHASES
    nodes: dict[str, dict] = {}
    L = [f'digraph ForgeC_{work_order.replace("-", "_")} {{',
         f'  graph [goal="{_q(goal or "Forge-C v0.4 unattended SWE.1-SWE.6 candidate for offline review")}", '
         f'default_fidelity="compact", loop_restart_signature_limit="8"]',
         '  start [shape=Mdiamond, label="Start"]', '  exit [shape=Msquare, label="Exit (offline review package)"]',
         f'  finalize [shape=parallelogram, label="Deterministic finalizer (READY_FOR_OFFLINE_REVIEW|BLOCKED)", '
         f'script="{_q(finalize_cmd(work_order))}"]']
    # All six phases are always in the graph so that upstream loops (ADR-0008) can reach phases a resumed run
    # carried over; `start` enters at the first phase still to run.
    restart = phases[0]
    if stop_after is not None and (stop_after not in PHASES or PHASES.index(stop_after) < PHASES.index(restart)):
        raise ValueError(f"STOP_AFTER_INVALID:{stop_after}")
    prev = "start"
    kept = PHASES if stop_after is None else PHASES[:PHASES.index(stop_after) + 1]
    for phase in kept:  # a phase-scoped graph holds no node of a later phase
        n = int(phase[-1])
        a, ag, ins, ig, rt = (f"swe{n}_author", f"swe{n}_author_gate", f"swe{n}_inspector", f"swe{n}_inspect_gate",
                              f"swe{n}_route")
        nodes[a] = {"role": f"swe{n}-author", "phase": phase}
        nodes[ins] = {"role": f"swe{n}-inspector", "phase": phase}
        resolved = None
        if assessment_manifest and assessment_manifest.get("purpose") == "QM":
            from ..inspection.recovery_context import checklist
            from ..inspection.engine import load_checklist

            resolved = checklist(assessment_manifest, load_checklist(phase, brownfield=bool(prompts.BROWNFIELD["mode"])))
        inspection = prompts.inspector_prompt(phase, resolved) if resolved else inspector_prompt(n)
        L += [f'  {a} [label="{phase} author", max_visits={MAX_VISITS}, timeout="1500s", prompt="{_q(author_prompt(n))}"]',
              f'  {ag} [shape=parallelogram, label="{phase} freeze gate", stdin_source="context.response.{a}", '
              f'script="{_q(gate_cmd(phase, "author"))}"]',
              f'  {ins} [label="{phase} inspector", max_visits={MAX_VISITS}, timeout="900s", '
              f'prompt="{_q(inspection)}"]',
              f'  {ig} [shape=parallelogram, label="{phase} inspection gate", stdin_source="context.response.{ins}", '
              f'script="{_q(gate_cmd(phase, "inspect"))}"]',
              f'  {rt} [shape=parallelogram, label="{phase} bounded rework router", '
              f'script="{_q(gate_cmd(phase, "route"))}"]']
        entry = a
        if phase == "SWE.3":  # LL header in its own fresh context first; rework re-enters at the HAL author
            from .prompts import fix3_author_prompt, hal_author_prompt, ll_author_prompt

            layer = prompts.LAYER["layer"]
            regmap, ll, hal, fix = "swe3_regmap", "swe3_ll_author", "swe3_hal_author", "swe3_fix_author"
            # ADR-0009: LL layer = regmap + LL author; HAL layer = HAL author on the PROVIDED LL (no regmap: the
            # provided header is frozen); legacy LL+HAL = both authors
            chain = {"LL": [regmap, ll], "HAL": [hal], "LL+HAL": [regmap, ll, hal]}[layer] + [fix]
            units = "swe3_units"  # CAPA-028/029: deterministic unit-spec/design/MISRA scaffold (trace profile only)
            if prompts.TRACE["on"]:
                chain = chain + [units]
            check = "swe3_delivery_check"
            if prompts.BROWNFIELD["mode"]:  # feature 008: no code generator or code author; the fix node is rework only
                chain = [check]
            entry = chain[0]
            for n_ in chain:
                if n_ not in (regmap, units):
                    nodes[n_] = {"role": "swe3-author", "phase": phase}
            spec = {regmap: f'  {regmap} [shape=parallelogram, label="SWE.3 register map generator (RM0486, '
                            f'deterministic)", script="{_q(regmap_cmd())}"]',
                    ll: f'  {ll} [label="SWE.3 LL author", max_visits={ONCE}, timeout="900s", '
                        f'prompt="{_q(ll_author_prompt())}"]',
                    hal: f'  {hal} [label="SWE.3 HAL author", max_visits={ONCE}, timeout="1200s", '
                         f'prompt="{_q(hal_author_prompt())}"]',
                    fix: f'  {fix} [label="SWE.3 fix author (compile + deterministic checks)", '
                         f'max_visits={MAX_VISITS}, timeout="1500s", prompt="{_q(fix3_author_prompt())}"]',
                    units: f'  {units} [shape=parallelogram, label="SWE.3 unit specification and design scaffold '
                           f'(deterministic)", script="{_q(unit_scaffold_cmd())}"]',
                    check: f'  {check} [shape=parallelogram, label="SWE.3 delivered code check, trace-map seed '
                           f'(deterministic)", script="{_q(gate_cmd(phase, "verify", "delivery_check"))}"]'}
            if prompts.BROWNFIELD["mode"]:
                nodes[fix] = {"role": "swe3-author", "phase": phase}
                L += [spec[check], spec[fix], f'  {check} -> {a} [condition="outcome=succeeded"]',
                      f"  {check} -> finalize", f"  {fix} -> {a}"]
            else:
                L += [spec[n_] for n_ in chain] + [f"  {x} -> {y}" for x, y in zip(chain, chain[1:] + [a], strict=True)]
        if phase == "SWE.4":  # unit tests written in their own fresh context; rework re-enters at the SWE.4 author
            from .prompts import unit_test_author_prompt

            entry, ut = "swe4_scaffold", "swe4_test_author"
            nodes[ut] = {"role": "swe4-author", "phase": phase}
            L += [f'  {entry} [shape=parallelogram, label="SWE.4 unit-test harness generator (deterministic)", '
                  f'script="{_q(scaffold_cmd())}"]',
                  f'  {ut} [label="SWE.4 unit-test author", max_visits={ONCE}, timeout="1200s", '
                  f'prompt="{_q(unit_test_author_prompt())}"]', f"  {entry} -> {ut}", f"  {ut} -> {a}"]
        if phase == "SWE.5":  # Renode target tests in their own budget; rework re-enters at the SWE.5 author
            from .prompts import target_test_author_prompt

            entry = "swe5_target_author"
            nodes[entry] = {"role": "swe5-author", "phase": phase}
            L += [f'  {entry} [label="SWE.5 target-test author (Renode)", max_visits={ONCE}, timeout="1500s", '
                  f'prompt="{_q(target_test_author_prompt())}"]', f"  {entry} -> {a}"]
        if phase == "SWE.6":  # r56: Robot requirement tests in their own budget; rework re-enters at the SWE.6 author
            from .prompts import robot_test_author_prompt

            entry, ta = "swe6_scaffold", "swe6_test_author"  # r59: suite skeleton generated from the SWE.1 baseline
            nodes[ta] = {"role": "swe6-author", "phase": phase}
            L += [f'  {entry} [shape=parallelogram, label="SWE.6 Robot suite generator (deterministic)", '
                  f'script="{_q(robot_scaffold_cmd())}"]',
                  f'  {ta} [label="SWE.6 Robot test author (Renode)", max_visits={ONCE}, timeout="1500s", '
                  f'prompt="{_q(robot_test_author_prompt())}"]', f"  {entry} -> {ta}", f"  {ta} -> {a}"]
        if phase == "SWE.3" and provided_code_handoff:
            claim = "swe3_provided_code_claim"
            L += [f'  {claim} [shape=parallelogram, label="Claim pending provided LL CODE (deterministic)", '
                  f'script="{_q(gate_cmd(phase, "verify", "provided_code_claim"))}"]',
                  f'  {claim} -> {entry} [condition="outcome=succeeded"]', f"  {claim} -> finalize"]
            entry = claim
        if prev != "start" and prompts.BROWNFIELD["mode"] and phase == "SWE.2":
            # feature 008 (FR-007): the delivered code enters only after SWE.1 is frozen and inspected
            inj = "delivery_inject"
            L += [f'  {inj} [shape=parallelogram, label="Delivered code injected after SWE.1 (deterministic)", '
                  f'script="{_q(gate_cmd("SWE.1", "verify", "delivery_inject"))}"]',
                  f'  {prev} -> {inj} [condition="outcome=succeeded"]',
                  f'  {inj} -> {entry} [condition="outcome=succeeded"]', f"  {inj} -> finalize"]
        elif prev != "start":
            L.append(f'  {prev} -> {entry} [condition="outcome=succeeded"]')
        if phase == restart:
            L.append(f"  start -> {entry}")
        L.append(f"  {a} -> {ag}")
        if phase == "SWE.3":
            v = "swe3_verify"
            vcheck = "delivery" if prompts.BROWNFIELD["mode"] else "hal_guideline"
            L.append(f'  {v} [shape=parallelogram, label="SWE.3 {"delivered code" if vcheck == "delivery" else "HAL guideline"} '
                     f'verification node", script="{_q(gate_cmd(phase, "verify", vcheck))}"]')
            L += [f'  {ag} -> {v} [condition="outcome=succeeded"]', f'  {ag} -> {rt}',
                  f'  {v} -> {ins} [condition="outcome=succeeded"]', f'  {v} -> {rt}']
        else:
            L += [f'  {ag} -> {ins} [condition="outcome=succeeded"]', f'  {ag} -> {rt}']
        L += [f"  {ins} -> {ig}", f'  {ig} -> {rt}',
              f'  {rt} -> {"swe3_fix_author" if phase == "SWE.3" else a} [condition="outcome=succeeded"]',
              f'  {rt} -> upstream_swe1']
        prev = ig
    if prompts.BROWNFIELD["mode"] and kept[-1] == "SWE.1":
        # CAPA-104 (run WO-F014-SWE1-CRCK-20261101-L9): a brownfield graph scoped to SWE.1 dropped the delivery_inject
        # node (it was built with SWE.2), so the SWE.1 order ended without injection.json and the SWE.2 resume was
        # refused (RESUME_RECORD_UNREADABLE:injection.json). The injection completes SWE.1 (FR-007): it runs here too.
        inj = "delivery_inject"
        L += [f'  {inj} [shape=parallelogram, label="Delivered code injected after SWE.1 (deterministic)", '
              f'script="{_q(gate_cmd("SWE.1", "verify", "delivery_inject"))}"]',
              f'  {prev} -> {inj} [condition="outcome=succeeded"]', f"  {inj} -> finalize"]
        prev = inj
    # ADR-0008 shared upstream chain (probe P1: outcome-only routing): earliest owner first, then the finalizer.
    # L12: the owner triages first (accept / reject_defect, no edits); a fully rejected loop returns to the phase
    # that reported it through the return chain, so nothing upstream is re-frozen (r70 cascade).
    from .prompts import triage_prompt

    ups = [k for k in (1, 2, 3) if f"SWE.{k}" in kept]
    rets = [n for n in range(2, 7) if f"SWE.{n}" in kept]
    first_return = f"return_swe{rets[0]}" if rets else "finalize"
    for k, owner in ((1, "swe1_author"), (2, "swe2_author"), (3, "swe3_fix_author")):
        if k not in ups:
            continue
        up, nxt = f"upstream_swe{k}", (f"upstream_swe{k + 1}" if k + 1 in ups else "finalize")
        tri, tg = f"swe{k}_triage", f"swe{k}_triage_gate"
        nodes[tri] = {"role": f"swe{k}-author", "phase": f"SWE.{k}"}
        L += [f'  {up} [shape=parallelogram, label="Upstream loop to SWE.{k} (open defect, loop budget)", '
              f'script="{_q(gate_cmd(f"SWE.{k}", "upstream"))}"]',
              f'  {tri} [label="SWE.{k} defect triage (accept or reject, no edits)", max_visits={ONCE}, '
              f'timeout="600s", prompt="{_q(triage_prompt(k))}"]',
              f'  {tg} [shape=parallelogram, label="SWE.{k} triage gate (fix | return)", '
              f'script="{_q(gate_cmd(f"SWE.{k}", "triage"))}"]',
              f'  {up} -> {tri} [condition="outcome=succeeded"]', f"  {up} -> {nxt}", f"  {tri} -> {tg}",
              f'  {tg} -> {owner} [condition="outcome=succeeded"]', f"  {tg} -> {first_return}"]
    for n in rets:
        ret, nxt = f"return_swe{n}", (f"return_swe{n + 1}" if n + 1 in rets else "finalize")
        entry = "swe3_fix_author" if n == 3 else f"swe{n}_author"
        L += [f'  {ret} [shape=parallelogram, label="Return to SWE.{n} (its defects were rejected)", '
              f'script="{_q(gate_cmd(f"SWE.{n}", "return"))}"]',
              f'  {ret} -> {entry} [condition="outcome=succeeded"]', f"  {ret} -> {nxt}"]
    nodes["release_manager"] = {"role": "release-manager"}
    L += ['  release_manager [label="Release Manager (inventory only)", max_visits=1, prompt="Call use_skill with '
          'skill_name release-manager and follow it. Final reply: compact JSON only."]',
          f'  {prev} -> release_manager [condition="outcome=succeeded"]',
          "  release_manager -> finalize", "  finalize -> exit", "}"]
    return "\n".join(L) + "\n", nodes


def binding_for(work_order: str, workspace: str, nodes: dict) -> Binding:
    return Binding(work_order, workspace, nodes)


def build_onboarding(workspace):
    """Separate opt-in model graph; SWE workflows and their canonical roles remain unchanged."""
    from ..onboarding.authoring import graph

    return graph(workspace)
