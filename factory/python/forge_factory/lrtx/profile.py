"""LRTX-T005..T008: explicit, versioned local-profile selection, runtime isolation, local endpoint enforcement and
run provenance (LRTX-FR-002..FR-005, FR-018).

`workorder --profile local-rtx-v1` calls `select()` before anything is prepared. Without `--profile` nothing here runs
and the work order behaves exactly as at the preserved baseline (frozen fixtures, tests/compat/lrtx). Every refusal is
raised before launch as `ProfileRefused` with machine-readable issue codes.
"""
from __future__ import annotations

import json
import os
import socket
import tomllib
import urllib.request
from pathlib import Path
from urllib.parse import urlparse

from ..common import REPO_ROOT, canonical_json, sha256_bytes

PROFILE_DIR = REPO_ROOT / "config/factory/profiles"
MANAGED_REFERENCE_PROFILE = "local-rtx-v2-omniverse2-ornith-q38-mtp3"
LOOPBACK = {"127.0.0.1", "::1", "localhost"}
# a public address used only to prove the run's network namespace cannot reach it (no data is sent)
EXTERNAL_PROBE = ("1.1.1.1", 443)


class ProfileRefused(RuntimeError):
    def __init__(self, issues: list[str]):
        super().__init__("LOCAL_PROFILE_REFUSED: " + "; ".join(issues))
        self.issues = issues


def load(profile_id: str, directory: Path | None = None) -> dict:
    import yaml

    p = (directory or PROFILE_DIR) / f"{profile_id}.yaml"
    if not p.is_file():
        raise ProfileRefused([f"PROFILE_UNKNOWN:{profile_id}"])
    raw = p.read_bytes()
    data = yaml.safe_load(raw.decode("utf-8"))
    if data.get("schema") != "forge-c/local-profile/1" or data.get("id") != profile_id:
        raise ProfileRefused([f"PROFILE_INVALID:{profile_id}"])
    digest = sha256_bytes(raw)
    if "managed_compute" in data:
        # A compute profile deliberately keeps the role registry, schemas and sampling
        # from a separately pinned reference. The base participates in its identity.
        if profile_id != "cpu":
            raise ProfileRefused(["PROFILE_MANAGED_COMPUTE_UNQUALIFIED"])
        reference = (directory or PROFILE_DIR) / f"{MANAGED_REFERENCE_PROFILE}.yaml"
        from .compute_profile import resolve

        try:
            reference_bytes = reference.read_bytes()
            base = yaml.safe_load(reference_bytes)
            data = resolve(base, data)
        except (OSError, KeyError, TypeError, ValueError, yaml.YAMLError) as exc:
            raise ProfileRefused(["PROFILE_MANAGED_COMPUTE_INVALID"]) from exc
        digest = sha256_bytes(canonical_json({
            "profile": digest, "reference": sha256_bytes(reference_bytes), "resolved": data,
        }))
    return {**data, "_path": str(p.relative_to(REPO_ROOT) if p.is_relative_to(REPO_ROOT) else p),
            "_sha256": digest}


def role_job_tokens(prof: dict, role: str, registry_default: int) -> int:
    """Prospective per-job capacity, not a capability receipt or mission allowance.

    Profiles without an AFO override keep the role registry unchanged. The
    controller must separately bind the profile and enforce its signed policy
    and cumulative mission. A multi-turn job may spend more than one context:
    every individual request still passes independent context admission.
    Never clamp an invalid configured envelope.
    """
    afo = prof.get("afo", {})
    if not isinstance(afo, dict):
        raise ProfileRefused(["PROFILE_ROLE_ENVELOPE_INVALID"])
    limits = afo.get("role_job_tokens", {})
    try:
        context = int(prof["runtime"]["ollama"]["OLLAMA_CONTEXT_LENGTH"])
    except (KeyError, TypeError, ValueError) as exc:
        raise ProfileRefused(["PROFILE_ROLE_ENVELOPE_INVALID"]) from exc
    if (not isinstance(limits, dict)
            or context < 1
            or not set(limits) <= {"afo-recovery-planner", "afo-factory-maintainer"}
            or any(type(n) is not int or n <= 0 for n in limits.values())):
        raise ProfileRefused(["PROFILE_ROLE_ENVELOPE_INVALID"])
    return limits.get(role, registry_default)


def semantic_configuration(manifest: dict) -> dict:
    """Resolve the existing semantic profile authority and validate new frozen bindings."""
    local = manifest.get("local_profile") or {}
    if not isinstance(local, dict):
        raise ProfileRefused(["PROFILE_BINDING_INVALID"])
    prof = load(local.get("id", "local-rtx-v2"))
    engine = prof["safec"]["engine"]
    if (engine["semantic_profile"] == "register-io-0.2" or "semantic_profile" in local) and (
            local.get("id") != prof["id"]
            or local.get("semantic_profile") != engine["semantic_profile"]
            or type(local.get("version")) is not int or local["version"] != prof["version"]
            or local.get("config") != prof["_path"]
            or local.get("config_sha256") != prof["_sha256"]):
        raise ProfileRefused(["PROFILE_BINDING_CHANGED_OR_MISSING"])
    return prof


def selection_issues(prof: dict, *, model: str, provider: str, code_model: str | None, acp_authors: str | None,
                     acp_inspectors: str | None) -> list[str]:
    """LRTX-FR-002/FR-005: combinations the local-only profile refuses instead of silently changing them."""
    issues = []
    if acp_authors or acp_inspectors:
        issues.append("PROFILE_REJECTS_ACP:" + ",".join(x for x in (acp_authors, acp_inspectors) if x))
    if provider != prof["provider"]:
        issues.append(f"PROFILE_PROVIDER_NOT_LOCAL:{provider}")
    for m in {model, code_model} - {None}:
        if m not in prof["models"]["allowed"]:
            issues.append(f"PROFILE_MODEL_NOT_ALLOWED:{m}")
    roles = role_models(prof)
    for m in sorted(set(roles.values()) | set((prof.get("runtime") or {}).get("llama_server_alternates") or {})):
        if m not in prof["models"]["allowed"]:  # owner 2026-10-31: every swapped-in model is a pinned model
            issues.append(f"PROFILE_SERVED_MODEL_NOT_ALLOWED:{m}")
    if roles and (set(roles) - {"author", "inspector"} or not all(isinstance(v, str) for v in roles.values())):
        issues.append("PROFILE_ROLE_MODELS_INVALID")
    return issues


def role_models(prof: dict) -> dict:
    """structured.role_models {author, inspector} (in-run model swap, owner 2026-10-31); {} when not declared."""
    rm = (prof.get("structured") or {}).get("role_models") or {}
    return rm if isinstance(rm, dict) else {"invalid": rm}


def _overlap(a: Path, b: Path) -> bool:
    return a == b or a.is_relative_to(b) or b.is_relative_to(a)


def private_write_file(root: Path, path: Path) -> bool:
    """A writable private file must have no redirected components or linked existing leaf."""
    import stat

    try:
        root, path = Path(root).absolute(), Path(path).absolute()
        relative = path.relative_to(root)
        if not relative.parts or path.resolve() != root.resolve() / relative:
            return False
        if path.exists():
            info = path.stat()
            return stat.S_ISREG(info.st_mode) and info.st_nlink == 1
        return True
    except (OSError, RuntimeError, ValueError):
        return False


def isolation_issues(prof: dict, env: dict[str, str] | None = None) -> list[str]:
    """LRTX-FR-003: every writable runtime location resolves (symlinks followed) under the profile root and outside
    the existing deployment; inherited production settings are refused; the root holds no symlink except the declared
    read-only references."""
    env = dict(os.environ if env is None else env)
    dep = prof["deployment"]
    root_s = env.get(dep["root_env"])
    if not root_s:
        return [f"PROFILE_ROOT_UNSET:{dep['root_env']}"]
    root = Path(root_s).resolve()
    existing = [Path(p).resolve() for p in prof["existing_deployment"]["roots"]]
    issues = [f"PROFILE_ROOT_OVERLAPS_DEPLOYMENT:{root}:{e}" for e in existing if _overlap(root, e)]
    for key in dep["writable_env"]:
        if not env.get(key):
            issues.append(f"PROFILE_ENV_UNSET:{key}")
            continue
        p = Path(env[key]).resolve()
        if not p.is_relative_to(root):
            issues.append(f"PROFILE_PATH_OUTSIDE_ROOT:{key}:{p}")
        issues += [f"PROFILE_PATH_IN_DEPLOYMENT:{key}:{p}" for e in existing if _overlap(p, e)]
    shared = {name: Path(t).resolve() for name, t in dep["shared_readonly"].items()}
    if root.is_dir():
        for child in root.iterdir():
            if child.is_symlink():
                tgt = child.resolve()
                if shared.get(child.name) != tgt:
                    issues.append(f"PROFILE_UNDECLARED_SYMLINK:{child.name}->{tgt}")
            elif any(_overlap(child.resolve(), e) for e in existing):
                issues.append(f"PROFILE_ALIAS_INTO_DEPLOYMENT:{child.name}")
    return issues


def endpoint_issues(prof: dict, env: dict[str, str] | None = None, fabro_config: Path | None = None) -> list[str]:
    """LRTX-FR-005: the Fabro server, its only LLM provider and the Ollama upstream are loopback endpoints on the
    profile's ports; no other provider (cloud fallback) is configured."""
    env = dict(os.environ if env is None else env)
    ports = prof["deployment"]["ports"]
    forbidden = set(prof["deployment"]["forbidden_ports"])
    issues = []

    def check(name: str, url: str | None, port: int) -> None:
        if not url:
            issues.append(f"ENDPOINT_UNSET:{name}")
            return
        u = urlparse(url)
        if u.hostname not in LOOPBACK:
            issues.append(f"ENDPOINT_NOT_LOOPBACK:{name}:{u.hostname}")
        if u.port in forbidden or u.port != port:
            issues.append(f"ENDPOINT_PORT:{name}:{u.port} (profile {port})")
    check("fabro", env.get("FORGE_FABRO_URL"), ports["fabro"])
    check("ollama", env.get("FORGE_OLLAMA_URL"), ports["ollama"])
    cfg = Path(fabro_config or env.get("FORGE_FABRO_CONFIG") or "")
    if not cfg.is_file():
        return issues + [f"FABRO_CONFIG_MISSING:{cfg}"]
    conf = tomllib.loads(cfg.read_text())
    providers = (conf.get("llm") or {}).get("providers") or {}
    enabled = sorted(k for k, v in providers.items() if v.get("enabled", True))
    if enabled != [prof["provider"]]:
        issues.append(f"FABRO_PROVIDERS_NOT_LOCAL_ONLY:{','.join(enabled) or 'none'}")
    if prof["provider"] in providers:
        check("gateway", providers[prof["provider"]].get("base_url"), ports["gateway"])
    run_model = conf.get("run", {}).get("model", {})
    if run_model.get("provider") not in (None, prof["provider"]):
        issues.append(f"FABRO_RUN_PROVIDER_NOT_LOCAL:{run_model.get('provider')}")
    listen = conf.get("server", {}).get("listen", {}).get("address", "")
    if listen.rsplit(":", 1)[0] not in LOOPBACK or not listen.endswith(f":{ports['fabro']}"):
        issues.append(f"FABRO_LISTEN:{listen}")
    return issues


def network_enforcement(probe: tuple[str, int] = EXTERNAL_PROBE, timeout: float = 2.0) -> dict:
    """Observed, not declared: does this process reach an external address at all? Only a refused route (namespace
    without an external interface) counts as DENIED_VERIFIED; a timeout is inconclusive."""
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.settimeout(timeout)
    try:
        s.connect(probe)
        status, detail = "NOT_ENFORCED", "external address reachable"
    except OSError as exc:
        unreachable = exc.errno in (101, 113)  # ENETUNREACH / EHOSTUNREACH: no route out of the namespace
        status, detail = ("DENIED_VERIFIED" if unreachable else "INCONCLUSIVE"), f"{type(exc).__name__}: {exc}"
    finally:
        s.close()
    try:
        ifaces = sorted(n for _i, n in socket.if_nameindex())
    except OSError:
        ifaces = []
    return {"status": status, "probe": f"{probe[0]}:{probe[1]}", "detail": detail, "interfaces": ifaces,
            "netns": os.readlink("/proc/self/ns/net") if Path("/proc/self/ns/net").exists() else None}


def model_identity(prof: dict, model: str, ollama_url: str) -> dict:
    """LRTX-FR-018/T007: the served model's digest/quantization must equal the profile's pinned identity."""
    want = prof["models"]["allowed"][model]
    cb = (prof.get("runtime") or {}).get("cloud_bridge")
    if isinstance(cb, dict) and cb.get("models"):
        return _bridge_identity(prof, model, want, cb)
    try:
        with urllib.request.urlopen(ollama_url.rstrip("/") + "/api/tags", timeout=10) as r:  # noqa: S310
            tags = json.loads(r.read())
    except (OSError, ValueError) as exc:
        return {"model": model, "status": "UNREACHABLE", "detail": str(exc)}
    got = next((m for m in tags.get("models") or [] if m.get("name") == model), None)
    if got is None:
        return {"model": model, "status": "MISSING"}
    q = (got.get("details") or {}).get("quantization_level")
    # Ollama 0.34 reports quantization_level 'unknown' for some GGUFs (Ornith Q8_0: llama-server reads model_ftype Q8_0);
    # a profile may record that reported label - the manifest digest (and the stack's blob pin) still identify the model
    ok = got.get("digest") == want["digest"] and q == want.get("reported_quantization", want["quantization"])
    return {"model": model, "status": "MATCH" if ok else "MISMATCH", "digest": got.get("digest"), "quantization": q,
            "size": got.get("size"), "expected_digest": want["digest"], "role_qualification": want["role_qualification"]}


def _bridge_identity(prof: dict, model: str, want: dict, cb: dict) -> dict:
    """Owner 2026-11-02 (comparison line): a cloud model has no file digest. It MATCHes when the profile routes it to
    the bridge and the bridge serves exactly that name (/v1/models over its socket); the recorded identity is the
    profile's declared cloud identity, with its basis."""
    import socket as _socket

    root = os.environ.get(prof["deployment"]["root_env"]) or prof["deployment"]["default_root"]
    sock = Path(root) / cb["socket"]
    try:
        with _socket.socket(_socket.AF_UNIX, _socket.SOCK_STREAM) as c:
            c.settimeout(10)
            c.connect(str(sock))
            c.sendall(b"GET /v1/models HTTP/1.1\r\nHost: cloud-bridge\r\nConnection: close\r\n\r\n")
            data = b""
            while chunk := c.recv(65536):
                data += chunk
        served = [m.get("id") for m in json.loads(data.split(b"\r\n\r\n", 1)[1]).get("data") or []]
    except (OSError, ValueError, IndexError) as exc:
        return {"model": model, "status": "UNREACHABLE", "detail": f"cloud bridge: {exc}"[:200]}
    if model not in cb["models"] or model not in served:
        return {"model": model, "status": "MISSING", "detail": "not served by the cloud bridge"}
    return {"model": model, "status": "MATCH", "digest": want["digest"], "identity_basis": "cloud_bridge_served_model_name",
            "quantization": None, "size": None, "expected_digest": want["digest"],
            "role_qualification": want["role_qualification"]}


def runtime_record(env: dict[str, str] | None = None) -> dict:
    """The service launcher's record of the effective local runtime (no secrets), or UNKNOWN."""
    env = dict(os.environ if env is None else env)
    root = env.get("FORGE_LRTX_ROOT")
    p = Path(root) / "run/services.json" if root else None
    if p is None or not p.is_file():
        return {"status": "UNKNOWN", "reason": "no services.json from scripts/forge_lrtx.sh"}
    return {"status": "RECORDED", **json.loads(p.read_text())}


def served_model_issues(prof: dict, env: dict[str, str] | None = None, wait_s: float | None = None) -> list[str]:
    """CAPA-081 (run WO-F014-SWE1-OBL-20261031-01): the work order was launched before the stack's llama-server was
    healthy; the gateway refused the first calls and they used the one development repair pass. When this stack records
    a llama-server, wait (bounded) for its health before anything starts; refuse if it never becomes healthy. Without a
    recorded llama-server (no stack, Ollama-only profiles) nothing is checked."""
    import time

    rec = runtime_record(env)
    pr = ((rec.get("processes") or {}).get("llama_server") or {}) if rec.get("status") == "RECORDED" else {}
    if not (prof.get("runtime") or {}).get("llama_server") or not pr.get("health"):
        return []
    wait = float(wait_s if wait_s is not None else (prof["runtime"].get("model_ready_wait_s") or 120))
    end = time.monotonic() + wait
    while True:
        try:
            with urllib.request.urlopen(pr["health"], timeout=5):  # noqa: S310 - the stack's loopback health URL
                return []
        except OSError:
            if time.monotonic() >= end:
                return [f"MODEL_SERVER_NOT_READY:{pr['health']}"]
            time.sleep(1)


def select(profile_id: str, *, model: str, provider: str, code_model: str | None, acp_authors: str | None,
           acp_inspectors: str | None, env: dict[str, str] | None = None, require_network_denied: bool = True) -> dict:
    """All pre-launch checks; returns the provenance record (T007) or raises ProfileRefused."""
    prof = load(profile_id)
    env = dict(os.environ if env is None else env)
    issues = selection_issues(prof, model=model, provider=provider, code_model=code_model, acp_authors=acp_authors,
                              acp_inspectors=acp_inspectors)
    if issues:  # cheap refusals first, before touching the host
        raise ProfileRefused(issues)
    issues = isolation_issues(prof, env) + endpoint_issues(prof, env)
    net = network_enforcement()
    if require_network_denied and prof.get("network", {}).get("required") == "namespace_denied" \
            and net["status"] != "DENIED_VERIFIED":
        issues.append(f"NETWORK_NOT_DENIED:{net['status']}")
    from ..modelservice.lane_run import external_model_service, served_identity

    ms = external_model_service(env.get(prof["deployment"]["root_env"]))  # 017 qualification lane (T049)
    models = [served_identity(prof, ms, m, env) if ms else model_identity(prof, m, env.get("FORGE_OLLAMA_URL", ""))
              for m in sorted({model, code_model, *role_models(prof).values()} - {None})]
    issues += [f"MODEL_IDENTITY_{m['status']}:{m['model']}" for m in models if m["status"] != "MATCH"]
    if not issues:  # CAPA-081: nothing starts while the served model is not answering
        issues += served_model_issues(prof, env)
    if issues:
        raise ProfileRefused(issues)
    record = {"id": prof["id"], "version": prof["version"], "status": prof["status"], "config": prof["_path"],
            "config_sha256": prof["_sha256"], "local_only": True, "provider": prof["provider"], "models": models,
            "runtime": runtime_record(env), "admission": prof["admission"],
            "timeout_scale": prof["runtime"]["timeout_scale"],
            "enforcement": {"acp": "REJECTED_BEFORE_LAUNCH", "fabro_providers": [prof["provider"]],
                            "endpoints": "LOOPBACK_VERIFIED", "isolation": "VERIFIED", "network": net,
                            "basis": "checked by forge_factory.lrtx.profile.select at launch; a declared provider "
                                     "name alone is not enforcement"},
            "roots": {k: str(Path(env[k]).resolve()) for k in prof["deployment"]["writable_env"]},
            "qualification": "NOT_QUALIFIED (feature 010 acceptance pending)"}
    semantic = ((prof.get("safec") or {}).get("engine") or {}).get("semantic_profile")
    if semantic == "register-io-0.2":
        # The frozen marker makes a later profile downgrade detectable too.
        record["semantic_profile"] = semantic
    return record
