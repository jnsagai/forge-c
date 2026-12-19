"""Bounded event projection for the observed private Fabro serial script dialect."""

import copy

import pytest

from forge_factory.afo.durable import Refused, digest
from forge_factory.fabro.private_observation import EVENT_PAGE_BYTES, SCRIPT_STARTUP, project_current_script_stage


RUN = "original-run"
ERROR = "PRIVATE_FABRO_ACTIVE_STAGE_UNPROVEN"


def event(kind, node=None, properties=None):
    return {"event": kind, "run_id": RUN, "node_id": node, "stage_id": f"{node}@1" if node else None,
            "properties": properties or {}}


def ordered(rows):
    return [{**row, "seq": index} for index, row in enumerate(rows, 1)]


def stage_start(node, **properties):
    return event("stage.started", node, {"attempt": 1, "graph_visit": 1, "max_attempts": 1, **properties})


def stage_end(node, **properties):
    return event("stage.completed", node, {"attempt": 1, "max_attempts": 1, **properties})


@pytest.fixture
def active():
    rows = [event(kind, properties={"resume": False} if kind == "run.start_requested" else None) for kind in SCRIPT_STARTUP]
    rows.extend([stage_start("start"), stage_end("start"), event("edge.selected"),
                 stage_start("marker"), event("command.started", "marker", {"script": "fixture marker"})])
    return ordered(rows)


def project(rows, **override):
    return project_current_script_stage(rows, **({"run_id": RUN, "node": "marker", "stage": "marker@1"} | override))


def refused(rows, **override):
    with pytest.raises(Refused, match=ERROR) as exc:
        project(rows, **override)
    assert exc.value.code == ERROR and exc.value.detail == "" and exc.value.__suppress_context__


def test_current_stage_exact_hashes_and_no_event_body(active):
    original = copy.deepcopy(active)
    assert project(active) == {"run_id": RUN, "node_id": "marker", "stage_id": "marker@1", "stage_sequence": 11,
                               "stage_event_sha256": digest(active[-2]), "command_sequence": 12,
                               "command_event_sha256": digest(active[-1]), "last_sequence": 12}
    changed = copy.deepcopy(active)
    changed[-1]["properties"]["script"] = "different synthetic command"
    assert project(changed)["command_event_sha256"] != project(active)["command_event_sha256"]
    assert active == original


def test_previous_completed_script_then_current_script(active):
    rows = ordered(active[:-2] + [stage_start("other", max_attempts=3), event("command.started", "other"),
                                  event("command.completed", "other"), stage_end("other", max_attempts=3)] + active[-2:])
    assert project(rows)["stage_sequence"] == 15


@pytest.mark.parametrize("override", [{"run_id": "peer-run"}, {"run_id": True}, {"run_id": "../../other"},
                                      {"node": "unknown", "stage": "unknown@1"}, {"stage": "marker@2"},
                                      {"node": "bad/node", "stage": "bad/node@1"}])
def test_scope_refused(active, override):
    refused(active, **override)


@pytest.mark.parametrize("modify", [lambda r: r.pop(2), lambda r: r.insert(2, r[2]), lambda r: r.reverse(),
                                       lambda r: r[0].update(seq=True), lambda r: r[1].update(run_id="peer-run"),
                                       lambda r: r[2].update(event=""), lambda r: r[3].update(node_id=7),
                                       lambda r: r[-1].update(properties=[]), lambda r: r[-1].update(stage_id="other@1"),
                                       lambda r: r[-1].update(node_id="other"), lambda r: r[-1].pop("node_id"),
                                       lambda r: r[-1].pop("stage_id")])
def test_malformed_prefix_refused(active, modify):
    modify(active)
    refused(active)


@pytest.mark.parametrize("kind", SCRIPT_STARTUP)
def test_late_startup_event_refused_even_with_contiguous_sequence(active, kind):
    refused(ordered(active + [event(kind, properties={"resume": False})]))


def test_repeated_reordered_missing_and_premature_startup_refused(active):
    refused(ordered(active[:2] + [active[1]] + active[2:]))
    refused(ordered([active[0], active[2], active[1]] + active[3:]))
    refused(ordered(active[:3] + active[4:]))
    refused(ordered(active[:5] + [stage_start("start")] + active[5:]))


@pytest.mark.parametrize("resume", [True, 0, None, "false"])
def test_resumed_or_mistyped_start_refused(active, resume):
    active[2]["properties"]["resume"] = resume
    refused(active)


@pytest.mark.parametrize("properties", [{"attempt": 2}, {"attempt": True}, {"graph_visit": 2}, {"graph_visit": True},
                                       {"max_attempts": 0}, {"max_attempts": True}])
def test_other_first_stage_properties_refused(active, properties):
    active[-2]["properties"].update(properties)
    refused(active)


def test_repeated_node_under_new_stage_id_and_changed_completion_refused(active):
    repeat = stage_start("start")
    repeat["stage_id"] = "start@2"
    refused(ordered(active[:-2] + [repeat] + active[-2:]))
    refused(ordered(active[:-2] + [stage_start("start")] + active[-2:]))
    active[8]["properties"]["max_attempts"] = 2
    refused(active)


@pytest.mark.parametrize("extra", [stage_start("another"), stage_start("marker"), event("command.started", "marker"),
                                  stage_end("marker"), event("command.completed", "marker"), event("run.paused"),
                                  event("run.completed"), event("command.unrecognized", "marker"),
                                  event("stage.unrecognized", "marker")])
def test_ineligible_transition_refused(active, extra):
    refused(ordered(active + [extra]))


def test_missing_command_and_command_completion_without_start_refused(active):
    refused(active[:-1])
    refused(ordered(active[:-1] + [event("command.completed", "marker")]))


@pytest.mark.parametrize("rows", [None, [], (), [0]])
def test_wrong_container_refused(rows):
    refused(rows)


def test_bounds_and_invalid_native_json_refused(active):
    refused(ordered(active + [event("telemetry")] * 401))
    refused(ordered(active + [event("telemetry", properties={"value": "x" * EVENT_PAGE_BYTES})]))
    refused(ordered(active + [event("telemetry", properties={"value": "x" * (EVENT_PAGE_BYTES - 1024)})] * 5))
    for bad in (float("inf"), "\ud800", (1, 2), {1: "invalid key"}):
        refused(ordered(active + [event("telemetry", properties={"value": bad})]))
