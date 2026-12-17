"""Private prepared-intake contract checks. Runtime coverage is a separate checkpoint."""

import json
from copy import deepcopy

import pytest
from jsonschema import Draft202012Validator, FormatChecker

from forge_factory.afo import contracts, queue
from forge_factory.common import REPO_ROOT


SCHEMA = (REPO_ROOT / "specs/014-durable-local-autonomy/extensions/hierarchical-mape-k"
          / "private-prepared-launch.schema.json")
SHA = "2" * 64


@pytest.fixture
def contract():
    schema = json.loads(SCHEMA.read_bytes())
    Draft202012Validator.check_schema(schema)
    return Draft202012Validator(schema, format_checker=FormatChecker())


@pytest.fixture
def manifest():
    request = {
        "schema_version": "1.0", "request_id": "PRIVATE-INTAKE-SCHEMA", "tenant_scope": "qualification",
        "input_manifest_ref": "launch.json", "approved_by": "fixture", "authorization_ref": "AUTH-PRIVATE",
        "driver_class": "FIXTURE_DRIVER", "target": "fixture-board", "safety_scope": "INTAKE_ONLY",
        "model_profile": "fixture-local", "submitted_utc": "2026-01-01T10:00:00Z", "priority": "NORMAL",
        "deadline_utc": "2026-01-01T10:05:00Z",
    }
    request["order_id"] = queue.order_id_for(request["tenant_scope"], request["request_id"])
    return {
        "schema": "forge-c/private-prepared-launch/1", "purpose": "SWE3_INTAKE_NO_INFERENCE",
        "request": request, "expires_epoch_ms": 1767261900000,
        "operations": {"epoch": 7, "lock_id": [0, 3]},
        "native": {
            "work_order": "PRIVATE-NATIVE-INTAKE", "order_sha256": SHA, "input_receipt": SHA,
            "profile": "fixture-local", "profile_sha256": SHA, "factory_revision": "4" * 40,
            "model": "fixture-author", "denied_provider_url": "http://127.0.0.1:65535",
            "pilot_operations": ["HAL_Fixture_Operation", "LL_Fixture_Operation"],
            "files": {name: SHA for name in ("order", "graph", "toml", "hook_binding", "workspace_manifest")},
        },
        "fabro": {
            "base_url": "http://127.0.0.1:1", "version": "0.362.0-nightly.0", "pid": 10,
            "boot_id": "d64bdaf3-ca14-4d7b-b005-9bf45f5e3632", "start_ticks": "20", "uid": 30,
            "network_namespace": "net:[40]", "executable": "/fixtures/fabro", "executable_sha256": SHA,
            "executable_id": [0, 50], "storage": "/fixtures/private/storage", "storage_id": [0, 60],
            "sqlite_id": [0, 70], "listener_inode": "80",
        },
        "worker": {"root_name": "forge-het-managed-" + "5" * 32, "cohort_manifest_sha256": SHA},
    }


def test_manifest_can_reconstruct_the_existing_afo_envelope(contract, manifest):
    contract.validate(manifest)
    request = deepcopy(manifest["request"])
    order_id = request.pop("order_id")
    request["manifest_sha256"] = SHA
    assert contracts.errors("work-order", request) == []
    assert order_id == queue.order_id_for(request["tenant_scope"], request["request_id"])


@pytest.mark.parametrize(("route", "field", "replacement"), [
    ((), "purpose", "SWE3_HANDOFF"),
    ((), "expires_epoch_ms", True),
    (("request",), "manifest_sha256", SHA),
    (("request",), "authorization_ref", "../outside"),
    (("request",), "authorization_ref", "AUTH-PRIVATE\n"),
    (("request",), "input_manifest_ref", "nested/launch.json"),
    (("operations",), "lock_id", [0, 0]),
    (("operations",), "lock_id", [0, 3, 5]),
    (("native",), "work_order", "../outside"),
    (("native",), "profile", "../outside"),
    (("native",), "pilot_operations", ["HAL_Fixture_Operation", "HAL_Fixture_Operation"]),
    (("native",), "denied_provider_url", "http://127.0.0.1:65536"),
    (("native",), "denied_provider_url", "http://127.0.0.1:01"),
    (("native",), "denied_provider_url", "http://127.0.0.1:80/"),
    (("native",), "denied_provider_url", "http://127.0.0.1:80\n"),
    (("native", "files"), "worker_binding", SHA),
    (("fabro",), "base_url", "http://localhost:80"),
    (("fabro",), "network_namespace", "pid:[40]"),
    (("fabro",), "executable", "fixtures/fabro"),
    (("fabro",), "executable", "/fixtures/\x00fabro"),
    (("fabro",), "token", "unexpected"),
    (("worker",), "root_name", "../outside"),
])
def test_manifest_rejects_out_of_contract_values(contract, manifest, route, field, replacement):
    target = manifest
    for part in route:
        target = target[part]
    target[field] = replacement
    assert tuple(contract.iter_errors(manifest))


def test_manifest_requires_workspace_manifest_hash(contract, manifest):
    del manifest["native"]["files"]["workspace_manifest"]
    assert tuple(contract.iter_errors(manifest))
