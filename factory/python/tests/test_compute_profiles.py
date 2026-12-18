"""CPU qualification profile and native measurement contract, without model generation."""

from copy import deepcopy
from pathlib import Path
import shutil

import pytest
import yaml

from forge_factory.common import sha256_bytes
from forge_factory.llm_gateway import sanitize_request
from forge_factory.lrtx import profile, request_measurement
from forge_factory.lrtx.compute_profile import ComputeSettings, REFERENCE_MODELS, RuntimeBuild, Weight, server_arguments


REFERENCE = "local-rtx-v2-omniverse2-ornith-q38-mtp3"


def test_cpu_profile_keeps_pinned_roles_and_measures_both_routes():
    cpu = profile.load("cpu")
    production = profile.load(REFERENCE)
    models = profile.role_models(cpu)
    assert models == profile.role_models(production) == REFERENCE_MODELS
    assert len(set(models.values())) == 2
    assert cpu["runtime"]["context_limit_tokens"] == 16384
    assert "llama_server" not in cpu["runtime"]
    assert request_measurement.policy(cpu) == {
        model: request_measurement.METHOD for model in models.values()
    }
    assert production["runtime"]["llama_server"]["mtp_draft"] == 3
    assert production["_sha256"] == sha256_bytes((profile.PROFILE_DIR / f"{REFERENCE}.yaml").read_bytes())
    assert any("extra_output_tokens" in rule for rule in production["gateway"]["reasoning"].values())

    for model in models.values():
        effective = cpu["gateway"]["reasoning"][model]
        assert "extra_output_tokens" not in effective
        body = sanitize_request({"model": model, "messages": [], "max_tokens": 1024},
                                policy=cpu["gateway"]["reasoning"])
        assert body["max_tokens"] == 1024
        assert body["reasoning_effort"] == effective["effort"]


@pytest.mark.parametrize("mutation", ["missing_measurement", "one_route", "wrong_backend", "shared_model", "swapped_roles", "missing_workers"])
def test_cpu_measurement_policy_refuses_incomplete_routes(mutation):
    cpu = deepcopy(profile.load("cpu"))
    if mutation == "missing_measurement":
        cpu["gateway"].pop("request_measurement")
    elif mutation == "one_route":
        cpu["gateway"]["request_measurement"].pop(profile.role_models(cpu)["author"])
    elif mutation == "wrong_backend":
        cpu["managed_compute"]["workers"]["author"]["backend"] = "npu"
    elif mutation == "shared_model":
        cpu["structured"]["role_models"]["author"] = profile.role_models(cpu)["inspector"]
    elif mutation == "swapped_roles":
        roles = cpu["structured"]["role_models"]
        roles["author"], roles["inspector"] = roles["inspector"], roles["author"]
    else:
        cpu.pop("managed_compute")
    with pytest.raises(ValueError, match="PROFILE_REQUEST_MEASUREMENT_INVALID_CPU_ROUTES"):
        request_measurement.policy(cpu)


def test_cpu_profile_identity_binds_reference_and_resolved_settings(tmp_path):
    for name in ("cpu", REFERENCE):
        shutil.copyfile(profile.PROFILE_DIR / f"{name}.yaml", tmp_path / f"{name}.yaml")
    origin = profile.load("cpu", tmp_path)
    assert profile.load("cpu", tmp_path)["_sha256"] == origin["_sha256"]
    reference = tmp_path / f"{REFERENCE}.yaml"
    data = yaml.safe_load(reference.read_bytes())
    model = profile.role_models(origin)["inspector"]
    data["gateway"]["reasoning"][model]["effort"] = "low"
    reference.write_text(yaml.safe_dump(data))
    changed = profile.load("cpu", tmp_path)
    assert changed["_sha256"] != origin["_sha256"]
    assert changed["gateway"]["reasoning"][model]["effort"] == changed["runtime"]["managed_inspector_reasoning_effort"] == "low"
    setting = tmp_path / "cpu.yaml"
    data = yaml.safe_load(setting.read_bytes())
    data["managed_compute"]["workers"]["author"]["backend"] = "npu"
    setting.write_text(yaml.safe_dump(data))
    with pytest.raises(profile.ProfileRefused, match="PROFILE_MANAGED_COMPUTE_INVALID"):
        profile.load("cpu", tmp_path)


def test_cpu_server_arguments_force_cpu_for_both_pinned_roles():
    selected = profile.load("cpu")
    settings = ComputeSettings.model_validate(selected["managed_compute"])
    pin = "b" * 64
    build = RuntimeBuild(server=Path("/opt/lab/bin/llama-server"), revision="reference", sha256=pin)
    weight = Weight(path=Path("/models/reference.gguf"), sha256=pin)
    for role, worker in settings.workers.items():
        argv = server_arguments(build, weight, profile.role_models(selected)[role], worker, settings)
        for argument, value in (("--device", "none"), ("-ngl", "0"), ("--spec-type", "none")):
            assert argv[argv.index(argument) + 1] == value
        assert "--no-kv-offload" in argv


def test_cpu_profile_refuses_swapped_reference_roles(tmp_path):
    for name in ("cpu", REFERENCE):
        shutil.copyfile(profile.PROFILE_DIR / f"{name}.yaml", tmp_path / f"{name}.yaml")
    reference = tmp_path / f"{REFERENCE}.yaml"
    data = yaml.safe_load(reference.read_bytes())
    roles = data["structured"]["role_models"]
    roles["author"], roles["inspector"] = roles["inspector"], roles["author"]
    reference.write_text(yaml.safe_dump(data))
    with pytest.raises(profile.ProfileRefused, match="PROFILE_MANAGED_COMPUTE_INVALID"):
        profile.load("cpu", tmp_path)
