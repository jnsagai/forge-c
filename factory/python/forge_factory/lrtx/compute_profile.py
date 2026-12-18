"""Configuration and argument selection for the isolated llama.cpp profiles."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

Port = Annotated[int, Field(strict=True, ge=1024, le=65535)]
Positive = Annotated[int, Field(strict=True, gt=0)]
Pin = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
Role = Literal["author", "inspector"]
REFERENCE_MODELS = {
    "author": "hf.co/ornith-ai/Ornith-1.5-35B-A3B-GGUF:Q8_0",
    "inspector": "qwen3.8:27b-q8_0",
}
REFERENCE_GGUF = {
    "author": "de46c4baf4b4dd85ea438bb0f757f21c38841a353506579979bba114311658c3",
    "inspector": "2bb22714289826d7b9e0ba376c3ce47d08bce39abe598745857c44d88c09bdbf",
}


class WorkerSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")
    backend: Literal["cpu", "npu"]
    port: Port
    mtp_depth: Annotated[int, Field(strict=True, ge=0, le=3)] = 0
    npu_prefill_chunk: Literal[128, 256, 512] | None = None

    @model_validator(mode="after")
    def lab_options_apply_to_npu(self):
        if self.backend == "cpu" and self.npu_prefill_chunk is not None:
            raise ValueError("An NPU prefill chunk size requires an NPU worker")
        return self


class ComputeSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")
    default_root: Path
    gateway_port: Port
    fabro_port: Port
    context_tokens: Annotated[int, Field(strict=True, ge=512, le=32768)]
    prompt_cache_mib: Annotated[int, Field(strict=True, ge=0)]
    context_checkpoints: Annotated[int, Field(strict=True, ge=0)]
    generation_threads: Positive
    prompt_threads: Positive
    logical_batch: Positive
    physical_batch: Positive
    load_deadline_s: Positive
    queue_deadline_s: Positive
    first_token_deadline_s: Positive
    idle_deadline_s: Positive
    job_deadline_s: Positive
    available_memory_floor_mib: Positive
    workers: dict[Role, WorkerSettings]
    residency: Literal["both", "sequential"] = "both"
    generation_cpu_mask: str | None = None
    prompt_cpu_mask: str | None = None

    @model_validator(mode="after")
    def check_allocation(self):
        if set(self.workers) != {"author", "inspector"} or self.workers["author"].mtp_depth:
            raise ValueError("Two independent roles are required. The reference author has no MTP head.")
        ports = {self.gateway_port, self.fabro_port, *(w.port for w in self.workers.values())}
        if len(ports) != 4 or self.physical_batch > self.logical_batch or not self.default_root.is_absolute():
            raise ValueError("Conflicting ports, invalid batch sizes or a relative root")
        if self.first_token_deadline_s > self.job_deadline_s or self.idle_deadline_s > self.job_deadline_s:
            raise ValueError("Worker deadlines exceed the complete job deadline")
        return self


class RuntimeBuild(BaseModel):
    model_config = ConfigDict(extra="forbid")
    server: Path
    bench: Path | None = None
    revision: str
    sha256: Pin
    library_dirs: list[Path] = Field(default_factory=list)
    npu_stack: dict[str, str] = Field(default_factory=dict)


class Weight(BaseModel):
    model_config = ConfigDict(extra="forbid")
    path: Path
    sha256: Pin
    # `sha256` is the actual GGUF blob pin. Ollama's public model identity uses
    # a different manifest digest and is preserved independently.
    chat_template: Path | None = None
    chat_template_sha256: Pin | None = None
    mtp_head: Path | None = None
    mtp_head_sha256: Pin | None = None


class LocalComputeRuntime(BaseModel):
    model_config = ConfigDict(extra="forbid")
    builds: dict[Literal["cpu", "npu"], RuntimeBuild]
    weights: dict[Role, Weight]
    npu_device: Path = Path("/dev/accel/accel0")


def require_cpu_runtime(runtime: LocalComputeRuntime) -> None:
    build = runtime.builds.get("cpu")
    if (build is None or not build.server.is_absolute() or any(not path.is_absolute() for path in build.library_dirs)
            or set(runtime.weights) != set(REFERENCE_GGUF)):
        raise ValueError("Invalid CPU runtime identity")
    for role, weight in runtime.weights.items():
        if weight.sha256 != REFERENCE_GGUF[role] or not weight.path.is_absolute():
            raise ValueError("Invalid pinned CPU model")
        for path, pin in ((weight.chat_template, weight.chat_template_sha256),
                          (weight.mtp_head, weight.mtp_head_sha256)):
            if bool(path) != bool(pin) or (path is not None and not path.is_absolute()):
                raise ValueError("Invalid pinned CPU auxiliary input")


def resolve(base: dict, data: dict) -> dict:
    settings = ComputeSettings.model_validate(data["managed_compute"])
    if data["id"] not in {"cpu", "npu-lab"} or (
        data["id"] == "cpu" and any(w.backend != "cpu" for w in settings.workers.values())
    ):
        raise ValueError("Invalid managed compute profile")
    if base.get("id") != "local-rtx-v2-omniverse2-ornith-q38-mtp3" or not base["local_only"]:
        raise ValueError("Managed compute reference is unavailable")
    runtime = {
        "context_limit_tokens": settings.context_tokens,
        "fabro_context_tokens": settings.context_tokens,
        "fabro_max_output_tokens": min(base["runtime"]["fabro_max_output_tokens"], settings.context_tokens // 2),
        "timeout_scale": base["runtime"]["timeout_scale"],
        "ollama": {"OLLAMA_CONTEXT_LENGTH": str(settings.context_tokens)},
        "managed_inspector_reasoning_effort": base["runtime"]["llama_server"]["reasoning_effort"],
    }
    ports = {"fabro": settings.fabro_port, "gateway": settings.gateway_port, "ollama": settings.gateway_port}
    deployment = {**base["deployment"], "default_root": str(settings.default_root), "ports": ports,
                  "shared_readonly": {k: v for k, v in base["deployment"]["shared_readonly"].items()
                                      if k not in {"ollama-0.34.0", "ollama-models"}}}
    structured = {**base["structured"], "timeout_s": settings.job_deadline_s}
    gateway = {**base["gateway"], "drop_retries": 0, "live_tap": False,
               "request_timeout_s": settings.job_deadline_s}
    if data["id"] == "cpu":
        from .request_measurement import METHOD

        models = structured["role_models"]
        if (models != REFERENCE_MODELS
                or any(model not in base["models"]["allowed"] for model in models.values())):
            raise ValueError("Invalid managed compute role models")
        # The CPU envelope is the actual context. The inherited GPU extras
        # would exceed it before any prompt was measured.
        gateway["reasoning"] = {
            model: {key: value for key, value in base["gateway"]["reasoning"][model].items()
                    if key != "extra_output_tokens"}
            for model in models.values()
        }
        gateway["request_measurement"] = {model: METHOD for model in models.values()}
        runtime["managed_inspector_reasoning_effort"] = gateway["reasoning"][models["inspector"]]["effort"]
    return {**base, **data, "runtime": runtime, "structured": structured, "gateway": gateway,
            "admission": {"max_inflight": 1, "max_queue": 8, "max_wait_s": settings.queue_deadline_s},
            "deployment": deployment}


def server_arguments(build: RuntimeBuild, weight: Weight, model: str, selected: WorkerSettings,
                     settings: ComputeSettings, *, inspector_reasoning_effort: str | None = None) -> list[str]:
    argv = [str(build.server), "--host", "127.0.0.1", "--port", str(selected.port), "--alias", model,
            "-m", str(weight.path), "-np", "1", "-c", str(settings.context_tokens),
            "-t", str(settings.generation_threads), "-tb", str(settings.prompt_threads),
            "-b", str(settings.logical_batch), "-ub", str(settings.physical_batch), "-fa", "auto",
            "--cache-ram", str(settings.prompt_cache_mib), "--ctx-checkpoints", str(settings.context_checkpoints),
            "--metrics", "--reasoning", "on", "--no-context-shift", "--no-webui", "--offline", "--jinja",
            "--cache-type-k", "f16", "--cache-type-v", "f16"]
    if inspector_reasoning_effort:
        argv += ["--reasoning-effort", inspector_reasoning_effort, "--reasoning-format", "deepseek"]
    if weight.chat_template:
        argv += ["--chat-template-file", str(weight.chat_template)]
    if settings.generation_cpu_mask:
        argv += ["--cpu-mask", settings.generation_cpu_mask, "--cpu-strict", "1"]
    if settings.prompt_cpu_mask:
        argv += ["--cpu-mask-batch", settings.prompt_cpu_mask, "--cpu-strict-batch", "1"]
    if selected.backend == "cpu":
        argv += ["--device", "none", "-ngl", "0", "--no-kv-offload"]
    else:
        # Verify the worker's selected NPU before it receives a generation request.
        argv += ["--no-warmup"]
    if selected.mtp_depth:
        argv += ["--spec-type", "draft-mtp", "--spec-draft-n-max", str(selected.mtp_depth)]
        if selected.backend == "cpu":
            argv += ["--spec-draft-device", "none", "--spec-draft-ngl", "0"]
        if weight.mtp_head:
            argv += ["--spec-draft-model", str(weight.mtp_head)]
    else:
        argv += ["--spec-type", "none"]
    return argv
