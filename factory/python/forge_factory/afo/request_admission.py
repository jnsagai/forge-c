"""Gateway bridge to the Conductor ledger; validates trusted live job bindings."""

from __future__ import annotations

import json
import time

from .completion_receipt import Context
from .diagnosis_packet import measure_request
from .durable import Refused
from .mission_ledger import MissionLedger


def _require_cpu_job(job, profile_sha256, runtime_ref):
    control = job.get("line_role_authority_ref") if isinstance(job, dict) else None
    if (not isinstance(job, dict) or not profile_sha256 or job.get("profile") != "cpu" or job.get("profile_sha256") != profile_sha256
            or not isinstance(control, dict) or set(control) != {"path", "sha256"}):
        raise Refused("COMPUTE_DURABLE_JOB_SCOPE_MISMATCH")
    from .line_recovery_control import read

    if runtime_ref is None or read(control).get("cpu_runtime_ref") != runtime_ref:
        raise Refused("COMPUTE_DURABLE_RUNTIME_SCOPE_MISMATCH")


def require_binding_access(store, binding, *, cpu_profile_sha256=None, cpu_runtime_ref=None):
    from .product_job import _require_model_access_in

    if (
        not isinstance(binding, dict)
        or not {"job_id", "nonce", "request_id"} <= set(binding)
        or not set(binding) <= {"job_id", "nonce", "request_id", "role"}
        or any(not isinstance(binding[key], str) for key in ("job_id", "nonce", "request_id"))
    ):
        raise Refused("GENERATION_BINDING_REQUIRED")
    with store.tx() as c:
        MissionLedger._request_binding_in(c, binding["request_id"], binding["job_id"], conflict="REQUEST_ID_REBOUND")
        _require_model_access_in(c, binding["job_id"], required=True)
        if cpu_profile_sha256 is not None:
            job_id = binding["job_id"]
            query = ("SELECT record FROM afo_product_jobs WHERE job_id=?" if job_id.startswith("afo-product-")
                     else "SELECT record FROM afo_local_agent_jobs WHERE job_id=?")
            row = c.execute(query, (job_id,)).fetchone()
            _require_cpu_job(json.loads(row[0]) if row else {}, cpu_profile_sha256, cpu_runtime_ref)


def reserve(store, binding, body, *, eff=None, measurement=None):
    from . import local_agent
    from .policy import load

    require_binding_access(store, binding)
    eff = eff or load()
    product = binding["job_id"].startswith("afo-product-")
    if product:
        from types import SimpleNamespace

        from .product_job import resolve

        job = resolve(store, binding["job_id"])
        ctx = SimpleNamespace(
            job_id=job["job_id"], mission_id=job["mission_id"], order_id=job["order_id"], launch_nonce=job["nonce"]
        )
    else:
        ctx = Context.from_job(store, binding["job_id"])
        with store.tx() as c:
            row = c.execute("SELECT record FROM afo_local_agent_jobs WHERE job_id=?", (ctx.job_id,)).fetchone()
        job = json.loads(row[0])
    if ctx.launch_nonce != binding["nonce"]:
        raise Refused("GENERATION_NONCE_MISMATCH")
    line_role = None
    if product and job.get("line_role_authority_ref"):
        from ..llm_gateway import detect_role
        from .line_product_context import request_job

        detected = detect_role(body.get("messages") or [])
        line_role = binding.get("role") or detected
        if detected and detected != line_role:
            raise Refused("LINE_PRODUCT_ROLE_BINDING_MISMATCH")
        job = request_job(job, line_role, body.get("model"), eff)
    with store.tx() as c:
        live = c.execute("SELECT record FROM afo_execution_liveness WHERE job_id=?", (ctx.job_id,)).fetchone()
    execution = json.loads(live[0]) if live else {}
    if (
        execution.get("task_outcome") != "ACTIVE"
        or execution.get("authorization_state") != "VALID"
        or execution.get("resource_lease") != "HELD"
        or job.get("model") != body.get("model")
    ):
        raise Refused("GENERATION_EXECUTION_NOT_ACTIVE")
    order = store.order(ctx.order_id)

    def authorized():
        return (
            time.time() < job["deadline_epoch"]
            and eff.sha256 == job["policy_sha256"]
            and (product or local_agent.enabled(job["role"], eff))
            and (local_agent.authorized_job(order, eff, job, runtime=True) if job.get("grouped_source_ref")
                 else local_agent.authorized_job(order, eff, job))
        )

    measured = measurement if measurement is not None else measure_request(body)
    from .durable import digest

    if (not isinstance(measured, dict) or measured.get("sha256") != digest(body)
            or type(measured.get("input_tokens")) is not int or measured["input_tokens"] < 1):
        raise Refused("REQUEST_MEASUREMENT_BINDING_INVALID")
    from .provider_recovery import current_instance

    provider_instance = current_instance()
    if isinstance(provider_instance, dict) and provider_instance.get("profile") == "cpu":
        _require_cpu_job(job, provider_instance.get("profile_sha256"), provider_instance.get("cpu_runtime_ref"))
    if measurement is not None and measured.get("provider_instance_sha256") != digest(provider_instance):
        raise Refused("NATIVE_MEASUREMENT_PROVIDER_CHANGED")
    caps = [body[k] for k in ("max_tokens", "max_completion_tokens") if body.get(k) is not None]
    if len(caps) != 1:
        raise Refused("PROVIDER_OUTPUT_CAP_MISSING_OR_AMBIGUOUS")
    cap = caps[0]
    if type(cap) is not int or cap < 1:
        raise Refused("PROVIDER_OUTPUT_CAP_REQUIRED")
    role = line_role or binding.get("role") or job.get("role")
    if product or job.get("durable_protocol") or job.get("durable_native"):
        from ..llm_gateway import detect_role
        from ..lrtx.role_capability import admit_job

        role = role or detect_role(body.get("messages") or [])
        try:
            if not role:
                raise Refused("CAPABILITY_LIMIT", "native role identity is unqualified")
            admit_job(job, role, input_tokens=measured["input_tokens"], output_tokens=cap, body=body)
        except Refused as exc:
            from .execution_lifecycle import Executions

            # A rejected request has no reservation or upstream effect. Preserve the
            # complete serialized bound and typed cause without retaining its body.
            # Distinct bodies for one request ID must not overwrite earlier evidence.
            Executions(store)._save_evidence(
                ctx.job_id,
                "REQUEST_REFUSAL:" + binding["request_id"] + ":" + measured["sha256"],
                {
                    "request_id": binding["request_id"],
                    "body_sha256": measured["sha256"],
                    "measurement": measured,
                    "model": job["model"],
                    "role": role,
                    "output_cap": cap,
                    "policy_sha256": eff.sha256,
                    "code": exc.code,
                    "detail": exc.detail[:500],
                    "upstream_called": False,
                },
            )
            raise
    rec = MissionLedger(store).reserve_request(
        ctx.mission_id,
        ctx.job_id,
        binding["request_id"],
        body_sha256=measured["sha256"],
        input_tokens=measured["input_tokens"],
        output_cap=cap,
        authorize=authorized,
        provider_instance=provider_instance,
    )
    if rec["replay"]:
        raise Refused("GENERATION_ALREADY_RESERVED_OR_SENT")
    from .execution_lifecycle import Executions

    Executions(store)._save_evidence(
        ctx.job_id,
        "REQUEST_METADATA:" + rec["request_id"],
        {
            "request_id": rec["request_id"],
            "body_sha256": measured["sha256"],
            "measurement": measured,
            "model": job["model"],
            "role": role,
            "schema_mode": (body.get("response_format") or {}).get("type"),
            "reasoning_effort": body.get("reasoning_effort", "none"),
            "policy_sha256": eff.sha256,
            "output_cap": cap,
        },
    )
    return rec


def unbound_allowed(store) -> bool:
    import os

    if os.environ.get("FORGE_DURABLE_AUTONOMY") == "1":
        return False
    with store.tx() as c:
        row = c.execute("SELECT holder FROM afo_resource_ownership WHERE resource='inference'").fetchone()
    return not row or row[0] is None


def reconcile(store, request_id, usage, *, completed=False):
    usage = usage or {}
    return MissionLedger(store).reconcile_request(
        request_id,
        input_tokens=usage.get("prompt_tokens"),
        cached_tokens=usage.get("prompt_cache_hit_tokens"),
        output_tokens=usage.get("completion_tokens"),
        quiescent=completed,
        evidence_ref="gateway-complete:" + request_id if completed else None,
    )


def start(store, rec, body):
    """Recheck authority after admission waiting, immediately before the ordered provider effect."""
    from . import local_agent
    from .durable import digest
    from .policy import load

    with store.tx() as c:
        pending = MissionLedger._request_binding_in(c, rec["request_id"], rec["job_id"], conflict="REQUEST_START_FENCED")
        if pending is None:
            raise Refused("REQUEST_START_FENCED")
        if rec["job_id"].startswith("afo-product-"):
            row = c.execute("SELECT record FROM afo_product_jobs WHERE job_id=?", (rec["job_id"],)).fetchone()
        else:
            row = c.execute("SELECT record FROM afo_local_agent_jobs WHERE job_id=?", (rec["job_id"],)).fetchone()
    eff = load()
    job = json.loads(row[0]) if row else {}
    order = store.order(job["order_id"]) if job else None
    line_product = rec["job_id"].startswith("afo-product-") and job.get("line_role_authority_ref")
    if line_product:
        from ..llm_gateway import detect_role
        from .execution_lifecycle import Executions
        from .line_product_context import request_job

        metadata = Executions(store)._evidence(job["job_id"], "REQUEST_METADATA:" + rec["request_id"]) or {}
        role = metadata.get("role")
        detected = detect_role(body.get("messages") or [])
        if detected and detected != role:
            raise Refused("LINE_PRODUCT_ROLE_BINDING_MISMATCH")
        job = request_job(job, role, body.get("model"), eff)

    def authorized():
        from .operations import Intent, configured

        if configured() and Intent().read()["mode"] not in ("RUNNING", "PAUSED", "DRAINING"):
            return False
        from .provider_recovery import current_instance

        instance = current_instance()
        if isinstance(instance, dict) and instance.get("profile") == "cpu":
            _require_cpu_job(job, instance.get("profile_sha256"), instance.get("cpu_runtime_ref"))
        if instance is not None or rec.get("provider_instance") is not None:
            if digest(instance) != rec.get("provider_instance_sha256"):
                return False
        return (
            order is not None
            and order["state"] in ("ADMITTED", "RUNNING", "WAITING_RECOVERY", "WAITING_EXTERNAL_CHANGE")
            and time.time() < job["deadline_epoch"]
            and eff.sha256 == job["policy_sha256"]
            and digest(body) == rec["body_sha256"]
            and (local_agent.authorized_job(order, eff, job, runtime=True) if job.get("grouped_source_ref")
                 else local_agent.authorized_job(order, eff, job) if line_product or
                 (isinstance(instance, dict) and instance.get("profile") == "cpu")
                 else local_agent.authorized(order, eff, job["model"]))
        )

    return MissionLedger(store).start_request(rec["request_id"], authorize=authorized, expected_job_id=rec["job_id"])
