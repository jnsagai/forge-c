"""DA-011/012/013: mission accounting and durable inference ownership in Conductor SQLite.

Limits and lineage are controller/authorization inputs, never proposal fields.
No expiry, continuation name or task outcome releases a possibly live resource.
"""

from __future__ import annotations

import json
import math
import time

from ..common import utc_now
from .durable import Refused, canonical, digest
from .mission_lifetime import end as mission_end


def validate_limits(limits):
    """The ledger's finite-envelope validator is shared by campaign preparation."""
    required = ("max_attempts", "max_jobs", "max_requests", "max_tokens", "max_tools", "max_corrections")
    if not isinstance(limits, dict) or any(type(limits.get(k)) is not int or limits[k] < 0 for k in required):
        raise Refused("FINITE_MISSION_LIMITS_REQUIRED")
    if type(limits.get("deadline")) not in (int, float) or not math.isfinite(limits["deadline"]):
        raise Refused("FINITE_MISSION_AUTHORITY_REQUIRED")


class MissionLedger:
    def __init__(self, store):
        self.store = store

    def register(self, mission_id: str, lineage: str, limits: dict, authorization_ref: str, *, authorize) -> dict:
        validate_limits(limits)
        if not authorization_ref:
            raise Refused("FINITE_MISSION_AUTHORITY_REQUIRED")
        if not authorize(authorization_ref, limits):
            raise Refused("MISSION_REGISTRATION_NOT_AUTHORIZED")
        rec = {
            "mission_id": mission_id,
            "lineage": lineage,
            "limits": limits,
            "authorization_ref": authorization_ref,
            "created_at": utc_now(),
        }
        with self.store.tx() as c:
            return self._register_in(c, rec)

    @staticmethod
    def _register_in(c, rec: dict) -> dict:
        mission_id, lineage = rec["mission_id"], rec["lineage"]
        old = c.execute("SELECT record FROM afo_missions WHERE mission_id=? OR lineage=?", (mission_id, lineage)).fetchone()
        if old:
            prior = json.loads(old[0])
            if any(prior[k] != rec[k] for k in ("mission_id", "lineage", "limits", "authorization_ref")):
                raise Refused("MISSION_ALLOWANCE_RESET_FORBIDDEN")
            return prior
        c.execute("INSERT INTO afo_missions VALUES (?,?,?)", (mission_id, lineage, canonical(rec).decode()))
        return rec

    def link(self, mission_id: str, order_id: str, *, continuation_of: str | None = None) -> None:
        with self.store.tx() as c:
            self._link_in(c, mission_id, order_id, continuation_of=continuation_of)

    @staticmethod
    def _link_in(c, mission_id: str, order_id: str, *, continuation_of: str | None = None) -> None:
        if not c.execute("SELECT 1 FROM afo_missions WHERE mission_id=?", (mission_id,)).fetchone():
            raise Refused("MISSION_NOT_REGISTERED")
        if continuation_of:
            parent = c.execute("SELECT mission_id FROM afo_mission_orders WHERE order_id=?", (continuation_of,)).fetchone()
            if not parent or parent[0] != mission_id:
                raise Refused("CONTINUATION_LINEAGE_MISMATCH")
        old = c.execute("SELECT mission_id FROM afo_mission_orders WHERE order_id=?", (order_id,)).fetchone()
        if old and old[0] != mission_id:
            raise Refused("ORDER_MISSION_REBIND_FORBIDDEN")
        c.execute("INSERT OR IGNORE INTO afo_mission_orders VALUES (?,?)", (order_id, mission_id))

    def for_order(self, order_id: str) -> str:
        with self.store.tx() as c:
            row = c.execute("SELECT mission_id FROM afo_mission_orders WHERE order_id=?", (order_id,)).fetchone()
        if not row:
            raise Refused("MISSION_LINK_REQUIRED", order_id)
        return row[0]

    @staticmethod
    def _snapshot(c, mission_id: str) -> dict:
        row = c.execute("SELECT record FROM afo_missions WHERE mission_id=?", (mission_id,)).fetchone()
        if not row:
            raise Refused("MISSION_NOT_REGISTERED")
        m = json.loads(row[0])
        from .mission_capacity import effective as capacity_effective
        from .mission_deadline import effective
        from .mission_lifetime import effective as lifetime_effective

        m = lifetime_effective(c, m, capacity_effective(c, m, effective(c, m)))
        return {**m, **MissionLedger._usage(c, mission_id)}

    @staticmethod
    def _usage(c, mission_id: str) -> dict:
        """Read mission accounting from the ledger."""
        ex = [json.loads(r[0]) for r in c.execute("SELECT record FROM afo_mission_executions WHERE mission_id=?", (mission_id,))]
        req = [json.loads(r[0]) for r in c.execute("SELECT record FROM afo_request_ledger WHERE mission_id=?", (mission_id,))]
        # An imported native job and its observed requests must not both charge the same tokens.
        jobs_with_requests = {r["job_id"] for r in req}
        request_charges = {job: sum(r["charge"] for r in req if r["job_id"] == job) for job in jobs_with_requests}
        tokens = sum(max(r["charge"], request_charges.pop(r["identity"], 0)) for r in ex) + sum(request_charges.values())
        from collections import Counter

        # CAPA-205: positional (job_id, kind, n) - the deployer's budget capture uses a plain connection (no row
        # factory), and since CAPA-203 the line queue holds this mission's TOOL counters.
        counters = [(job, kind, n) for job, kind, n in c.execute(
            "SELECT job_id,kind,COUNT(*) AS n FROM afo_mission_counters WHERE mission_id=? GROUP BY job_id,kind",
            (mission_id,)).fetchall()]

        def count(kind, observed):
            # Later ingestion of the same native history replaces an aggregate
            # reservation, rather than adding it twice or making it disappear.
            total = 0
            for execution in ex:
                imported = (execution.get("historical_counts") or {}).get(kind, execution.get(kind, 0))
                total += max(imported, observed.pop(execution["identity"], 0))
            return total + sum(observed.values())

        requests = count("requests", dict(Counter(r["job_id"] for r in req)))
        tools = count("tools", {job: n for job, kind, n in counters if kind == "TOOL"})
        corrections = count("corrections", {job: n for job, kind, n in counters if kind == "CORRECTION"})
        return {
            "attempts": sum(r["kind"] == "PRODUCT" for r in ex),
            "jobs": sum(r["kind"] in ("DIAGNOSIS", "MAINTENANCE", "LEARNING") for r in ex),
            "requests": requests,
            "tools": tools,
            "corrections": corrections,
            "charged_tokens": tokens,
            "usage_unknown": any(r.get("reported_tokens") is None for r in ex + req),
            "unique_executions": len(ex),
            "unbounded_historical_usage": any(
                r.get("imported") and r.get("reported_tokens") is None and r.get("reserved_tokens") == 0 for r in ex
            ),
        }

    def snapshot(self, mission_id: str) -> dict:
        with self.store.tx() as c:
            return self._snapshot(c, mission_id)

    def execution(
        self,
        mission_id: str,
        identity: str,
        kind: str,
        *,
        reserved_tokens: int,
        reported_tokens: int | None = None,
        imported=False,
        evidence_refs=(),
        historical_counts=None,
        now=None,
    ) -> dict:
        with self.store.tx() as c:
            return self._execution_in(
                c, mission_id, identity, kind, reserved_tokens=reserved_tokens, reported_tokens=reported_tokens,
                imported=imported, evidence_refs=evidence_refs, historical_counts=historical_counts, now=now,
            )

    def _execution_in(
        self,
        c,
        mission_id: str,
        identity: str,
        kind: str,
        *,
        reserved_tokens: int,
        reported_tokens: int | None = None,
        imported=False,
        evidence_refs=(),
        historical_counts=None,
        now=None,
        created_at=None,
    ) -> dict:
        if (
            kind not in ("PRODUCT", "DIAGNOSIS", "MAINTENANCE", "LEARNING")
            or type(reserved_tokens) is not int
            or reserved_tokens < 0
        ):
            raise Refused("EXECUTION_ACCOUNTING_INVALID")
        if reported_tokens is not None and (type(reported_tokens) is not int or reported_tokens < 0):
            raise Refused("REPORTED_USAGE_INVALID")
        if historical_counts is not None and (
            not imported or not evidence_refs or not isinstance(historical_counts, dict)
            or set(historical_counts) != {"requests", "tools", "corrections"}
            or any(type(n) is not int or n < 0 for n in historical_counts.values())
        ):
            raise Refused("HISTORY_COUNTERS_INVALID")
        row = c.execute("SELECT mission_id,record FROM afo_mission_executions WHERE identity=?", (identity,)).fetchone()
        if row:
            rec = json.loads(row["record"])
            if row["mission_id"] != mission_id or rec["kind"] != kind:
                raise Refused("EXECUTION_IDENTITY_REBOUND")
            if reserved_tokens != rec["reserved_tokens"]:
                raise Refused("EXECUTION_RESERVATION_REBOUND")
            if historical_counts is not None:
                if not rec.get("imported"):
                    raise Refused("HISTORY_COUNTERS_INVALID")
                if "historical_counts" in rec and rec["historical_counts"] != historical_counts:
                    raise Refused("HISTORY_COUNTERS_REBOUND")
                rec["historical_counts"] = dict(historical_counts)
                rec["evidence_refs"] = list(dict.fromkeys([*rec.get("evidence_refs", []), *evidence_refs]))
            if reported_tokens is not None:
                rec["reported_tokens"] = max(reported_tokens, rec.get("reported_tokens") or 0)
            rec["charge"] = max(rec["charge"], rec.get("reported_tokens") or 0)
            c.execute("UPDATE afo_mission_executions SET record=? WHERE identity=?", (canonical(rec).decode(), identity))
            return rec
        snap = self._snapshot(c, mission_id)
        limits = snap["limits"]
        if not imported:
            if snap["unbounded_historical_usage"]:
                raise Refused("HISTORICAL_USAGE_REQUIRES_INDEPENDENT_BOUND")
            if (time.time() if now is None else now) >= mission_end(limits):
                raise Refused("MISSION_DEADLINE_EXHAUSTED")
            count, cap = ("attempts", "max_attempts") if kind == "PRODUCT" else ("jobs", "max_jobs")
            if snap[count] >= limits[cap] or snap["charged_tokens"] + reserved_tokens > limits["max_tokens"]:
                raise Refused("MISSION_ALLOWANCE_EXHAUSTED")
        rec = {
            "identity": identity,
            "kind": kind,
            "reserved_tokens": reserved_tokens,
            "reported_tokens": reported_tokens,
            "charge": max(reserved_tokens, reported_tokens or 0),
            "imported": bool(imported),
            "evidence_refs": list(evidence_refs),
            "created_at": created_at if created_at is not None else utc_now(),
            **({"historical_counts": dict(historical_counts)} if historical_counts is not None else {}),
        }
        c.execute(
            "INSERT INTO afo_mission_executions VALUES (?,?,?,?)", (identity, mission_id, kind, canonical(rec).decode())
        )
        return rec

    @staticmethod
    def _request_binding_in(c, request_id, expected_job_id, *, conflict):
        from .product_job import _require_model_access_in

        row = c.execute("SELECT job_id,mission_id,state,record FROM afo_request_ledger WHERE request_id=?",
                        (request_id,)).fetchone()
        if row is None:
            return None
        _require_model_access_in(c, row["job_id"])
        try:
            record = json.loads(row["record"])
        except (ValueError, TypeError) as exc:
            raise Refused(conflict) from exc
        if (not isinstance(record, dict)
                or (record.get("request_id"), record.get("job_id"), record.get("mission_id"))
                != (request_id, row["job_id"], row["mission_id"])
                or (expected_job_id is not None and row["job_id"] != expected_job_id)):
            raise Refused(conflict)
        return row, record

    def reserve_request(
        self,
        mission_id: str,
        job_id: str,
        request_id: str,
        *,
        body_sha256: str,
        input_tokens: int,
        output_cap: int,
        authorize,
        now=None,
        provider_instance=None,
    ) -> dict:
        if any(type(n) is not int or n < 0 for n in (input_tokens, output_cap)):
            raise Refused("REQUEST_LIMIT_INVALID")
        from .product_job import _require_model_access_in

        with self.store.tx() as c:
            old = self._request_binding_in(c, request_id, job_id, conflict="REQUEST_ID_REBOUND")
            _require_model_access_in(c, job_id)
            if old is not None:
                _, rec = old
                if (rec["mission_id"], rec["job_id"], rec["body_sha256"]) != (mission_id, job_id, body_sha256):
                    raise Refused("REQUEST_ID_REBOUND")
                # A replay reads the reservation, but is never permission to send the generation again.
                return {**rec, "replay": True}
            if c.execute("SELECT 1 FROM afo_execution_evidence WHERE job_id=? AND kind='GENERATION_FENCE'", (job_id,)).fetchone():
                raise Refused("GENERATION_RETIREMENT_FENCED")
            from .line_stack_lifecycle import swap_in_progress

            if swap_in_progress(c, job_id):  # CAPA-193: the committed swap fence replaces the held write lock
                raise Refused("MODEL_SWAP_IN_PROGRESS")
            snap = self._snapshot(c, mission_id)
            if not authorize() or (time.time() if now is None else now) >= mission_end(snap["limits"]):
                raise Refused("REQUEST_NOT_AUTHORIZED")
            if snap["unbounded_historical_usage"]:
                raise Refused("HISTORICAL_USAGE_REQUIRES_INDEPENDENT_BOUND")
            if snap["charged_tokens"] > snap["limits"]["max_tokens"]:
                raise Refused("MISSION_TOKEN_CAPACITY_EXHAUSTED")
            if snap["requests"] >= snap["limits"]["max_requests"]:
                raise Refused("MISSION_REQUESTS_EXHAUSTED")
            charge = input_tokens + output_cap
            # A job reservation is an envelope; request reservations replace its charge, not add it twice.
            other = c.execute("SELECT record FROM afo_request_ledger WHERE job_id=?", (job_id,)).fetchall()
            job = c.execute(
                "SELECT record FROM afo_mission_executions WHERE identity=? AND mission_id=?", (job_id, mission_id)
            ).fetchone()
            if not job:
                raise Refused("REQUEST_JOB_NOT_RESERVED")
            envelope = json.loads(job[0])
            if sum(json.loads(r[0])["charge"] for r in other) + charge > envelope["reserved_tokens"]:
                raise Refused("JOB_TOKEN_ENVELOPE_EXHAUSTED")
            ownership = c.execute("SELECT holder FROM afo_resource_ownership WHERE resource=?", ("inference",)).fetchone()
            if not ownership or ownership[0] != job_id:
                raise Refused("EXECUTION_INFERENCE_LEASE_REQUIRED")
            slot = c.execute("SELECT holder FROM afo_resource_ownership WHERE resource=?", ("generation",)).fetchone()
            if slot and slot[0]:
                raise Refused("INFERENCE_REQUEST_BUSY")
            rec = {
                "request_id": request_id,
                "accounting": "settled-usage/1",
                "mission_id": mission_id,
                "job_id": job_id,
                "body_sha256": body_sha256,
                "input_tokens_reserved": input_tokens,
                "output_cap": output_cap,
                "reserved_tokens": charge,
                "reported_tokens": None,
                "charge": charge,
                "state": "RESERVED",
                "created_at": utc_now(),
                **(
                    {"provider_instance": provider_instance, "provider_instance_sha256": digest(provider_instance)}
                    if provider_instance is not None
                    else {}
                ),
            }
            c.execute(
                "INSERT INTO afo_request_ledger VALUES (?,?,?,?,?)",
                (request_id, mission_id, job_id, "RESERVED", canonical(rec).decode()),
            )
            c.execute(
                "INSERT INTO afo_resource_ownership VALUES ('generation',?,1,?) ON CONFLICT(resource) "
                "DO UPDATE SET holder=excluded.holder,epoch=epoch+1,record=excluded.record",
                (request_id, canonical({"mission_id": mission_id}).decode()),
            )
            return {**rec, "replay": False}

    def start_request(self, request_id, *, authorize, expected_job_id=None):
        with self.store.tx() as c:
            existing = self._request_binding_in(c, request_id, expected_job_id, conflict="REQUEST_START_FENCED")
            if existing is None or existing[0]["state"] != "RESERVED":
                raise Refused("REQUEST_START_FENCED")
            _, rec = existing
            if c.execute(
                "SELECT 1 FROM afo_execution_evidence WHERE job_id=? AND kind='GENERATION_FENCE'", (rec["job_id"],)
            ).fetchone():
                raise Refused("GENERATION_RETIREMENT_FENCED")
            table = "afo_product_jobs" if rec["job_id"].startswith("afo-product-") else "afo_local_agent_jobs"
            job = c.execute(f"SELECT record FROM {table} WHERE job_id=?", (rec["job_id"],)).fetchone()  # noqa: S608 - two literal table names
            order = (
                c.execute("SELECT state FROM afo_work_orders WHERE order_id=?", (json.loads(job[0])["order_id"],)).fetchone()
                if job
                else None
            )
            if not order or order[0] not in ("ADMITTED", "RUNNING", "WAITING_RECOVERY", "WAITING_EXTERNAL_CHANGE"):
                raise Refused("REQUEST_ORDER_NOT_ACTIVE")
            live = c.execute("SELECT record FROM afo_execution_liveness WHERE job_id=?", (rec["job_id"],)).fetchone()
            ex = json.loads(live[0]) if live else {}
            if (
                not authorize()
                or ex.get("resource_lease") != "HELD"
                or ex.get("task_outcome") != "ACTIVE"
                or ex.get("authorization_state") != "VALID"
                or ex.get("execution_liveness") in ("NOT_STARTED", "QUIESCENT")
            ):
                raise Refused("REQUEST_AUTHORITY_CHANGED_BEFORE_PROVIDER_SEND")
            rec.update(state="SENT", sent_at=utc_now())
            c.execute(
                "UPDATE afo_request_ledger SET state='SENT',record=? WHERE request_id=?", (canonical(rec).decode(), request_id)
            )
            return rec

    def reconcile_request(
        self,
        request_id: str,
        *,
        input_tokens=None,
        cached_tokens=None,
        output_tokens=None,
        quiescent: bool = False,
        evidence_ref: str | None = None,
    ) -> dict:
        with self.store.tx() as c:
            row = c.execute("SELECT record FROM afo_request_ledger WHERE request_id=?", (request_id,)).fetchone()
            if not row:
                raise Refused("UNKNOWN_REQUEST")
            rec = json.loads(row[0])
            if input_tokens is not None and output_tokens is not None:
                if any(type(n) is not int or n < 0 for n in (input_tokens, output_tokens, cached_tokens or 0)):
                    raise Refused("REPORTED_USAGE_INVALID")
                if input_tokens + output_tokens >= (rec.get("reported_tokens") or 0):
                    rec.update(input_tokens=input_tokens, cached_tokens=cached_tokens,
                               output_tokens=output_tokens, reported_tokens=input_tokens + output_tokens)
                rec["charge"] = max(rec["charge"], rec["reported_tokens"])
            if rec.get("accounting") == "settled-usage/1" and rec["state"] == "QUIESCENT":
                # A late usage observation cannot resurrect a completed request.
                quiescent, evidence_ref = True, rec["quiescence_ref"]
            rec["state"] = "QUIESCENT" if quiescent and evidence_ref else "UNKNOWN"
            rec["quiescence_ref"] = evidence_ref if rec["state"] == "QUIESCENT" else None
            if (rec.get("accounting") == "settled-usage/1" and rec["state"] == "QUIESCENT"
                    and rec.get("reported_tokens") is not None):
                # Release only the unused per-request reservation, inside the
                # unchanged job envelope. Mission/job charges and all original
                # reservation/history fields remain; unknown usage stays reserved.
                rec["charge"] = rec["reported_tokens"]
            c.execute(
                "UPDATE afo_request_ledger SET state=?,record=? WHERE request_id=?",
                (rec["state"], canonical(rec).decode(), request_id),
            )
            if rec["state"] == "QUIESCENT":
                c.execute(
                    "UPDATE afo_resource_ownership SET holder=NULL,epoch=epoch+1 WHERE resource='generation' AND holder=?",
                    (request_id,),
                )
            return rec

    def count(self, mission_id, job_id, kind, event_id):
        if kind not in ("TOOL", "CORRECTION"):
            raise Refused("MISSION_COUNTER_INVALID")
        with self.store.tx() as c:
            old = c.execute("SELECT * FROM afo_mission_counters WHERE event_id=?", (event_id,)).fetchone()
            if old:
                if (old["mission_id"], old["job_id"], old["kind"]) != (mission_id, job_id, kind):
                    raise Refused("MISSION_COUNTER_REBOUND")
                return
            snap = self._snapshot(c, mission_id)
            field, cap = ("tools", "max_tools") if kind == "TOOL" else ("corrections", "max_corrections")
            if snap[field] >= snap["limits"][cap]:
                raise Refused("MISSION_" + cap.upper() + "_EXHAUSTED")
            c.execute("INSERT INTO afo_mission_counters VALUES (?,?,?,?)", (event_id, mission_id, job_id, kind))

    def acquire_inference(self, job_id: str, mission_id: str) -> int:
        with self.store.tx() as c:
            return self._acquire_inference_in(c, job_id, mission_id)

    @staticmethod
    def _acquire_inference_in(c, job_id: str, mission_id: str) -> int:
        old = c.execute("SELECT holder,epoch FROM afo_resource_ownership WHERE resource='inference'").fetchone()
        if old and old["holder"] not in (None, job_id):
            raise Refused("INFERENCE_EXECUTION_BUSY", old["holder"])
        if not c.execute(
            "SELECT 1 FROM afo_mission_executions WHERE identity=? AND mission_id=?", (job_id, mission_id)
        ).fetchone():
            raise Refused("EXECUTION_RESERVATION_REQUIRED")
        epoch = old["epoch"] if old and old["holder"] == job_id else (old["epoch"] + 1 if old else 1)
        c.execute(
            "INSERT INTO afo_resource_ownership VALUES ('inference',?,?,?) ON CONFLICT(resource) "
            "DO UPDATE SET holder=excluded.holder,epoch=excluded.epoch,record=excluded.record",
            (job_id, epoch, canonical({"mission_id": mission_id, "lease_expiry_releases": False}).decode()),
        )
        return epoch

    def release_inference(self, job_id: str, *, proof: dict) -> None:
        from .product_job import _require_ordinary_reconcile_in

        # Only execution_lifecycle supplies an authenticated proof. A task state or cancel ACK is insufficient.
        with self.store.tx() as c:
            _require_ordinary_reconcile_in(c, job_id)
            self._release_inference_in(c, job_id, proof)

    def _release_inference_in(self, c, job_id, proof, *, original_owner=None, pre_send=None):
        r = c.execute("SELECT record FROM afo_execution_liveness WHERE job_id=?", (job_id,)).fetchone()
        if not r:
            raise Refused("QUIESCENCE_NOT_PROVEN")
        ex = json.loads(r[0])
        evidence = c.execute(
            "SELECT record,sha256 FROM afo_execution_evidence WHERE job_id=? AND kind='QUIESCENCE'", (job_id,)
        ).fetchone()
        if (
            ex.get("execution_liveness") not in ("NOT_STARTED", "QUIESCENT")
            or not evidence
            or json.loads(evidence["record"]) != proof
            or evidence["sha256"] != digest(proof)
            or not proof
        ):
            raise Refused("QUIESCENCE_NOT_PROVEN")
        if pre_send is not None:
            self._release_pre_send_owner_in(c, ex, proof, original_owner, pre_send)
            return
        if original_owner is not None:
            self._release_private_owner_in(c, ex, proof, original_owner)
            return
        active = c.execute(
            "SELECT COUNT(*) FROM afo_request_ledger WHERE job_id=? AND state NOT IN ('QUIESCENT','RESERVED')", (job_id,)
        ).fetchone()[0]
        if active:
            raise Refused("PROVIDER_QUIESCENCE_UNPROVEN")
        c.execute(
            "UPDATE afo_resource_ownership SET holder=NULL,epoch=epoch+1 WHERE resource='inference' AND holder=?", (job_id,)
        )
        for rr in c.execute("SELECT request_id,record FROM afo_request_ledger WHERE job_id=?", (job_id,)).fetchall():
            rec = json.loads(rr["record"])
            rec.update(state="QUIESCENT", quiescence_ref=proof["evidence_ref"])
            c.execute(
                "UPDATE afo_request_ledger SET state=?,record=? WHERE request_id=?",
                ("QUIESCENT", canonical(rec).decode(), rr["request_id"]),
            )
            c.execute(
                "UPDATE afo_resource_ownership SET holder=NULL,epoch=epoch+1 WHERE resource='generation' AND holder=?",
                (rr["request_id"],),
            )
    def _release_private_owner_in(self, c, ex, proof, original_owner):
        from .product_job import _private_intake_job_in
        from .queue import (PRIVATE_CANCEL_ADOPTED_FIELDS, PRIVATE_CANCEL_UNADOPTED_FIELDS, PRIVATE_ENDED_SETTLEMENT_SCHEMA, PRIVATE_ENDED_SETTLEMENT_VERSION, PRIVATE_SETTLEMENT_KIND,
                            PRIVATE_SETTLEMENT_SCHEMA, PRIVATE_SETTLEMENT_VERSION)
        from . import private_unadopted_schema as unadopted
        from . import private_cancel_terminal_schema as cancel_schema

        job_id = ex["job_id"]
        version = c.execute("SELECT max(version) FROM afo_schema_version").fetchone()[0]
        schemas = {PRIVATE_SETTLEMENT_VERSION: (PRIVATE_SETTLEMENT_KIND, PRIVATE_SETTLEMENT_SCHEMA, 4),
                   PRIVATE_ENDED_SETTLEMENT_VERSION: (PRIVATE_SETTLEMENT_KIND, PRIVATE_ENDED_SETTLEMENT_SCHEMA, 4),
                   unadopted.VERSION: (unadopted.KIND, unadopted.SCHEMA, 3)}
        if version not in (*schemas, cancel_schema.VERSION):
            raise Refused("PRIVATE_PREPARED_SETTLEMENT_FENCED")
        cancellation = version == cancel_schema.VERSION
        if cancellation:
            kind = cancel_schema.KIND
        else:
            kind, schema, revision = schemas[version]
        settled = c.execute("SELECT record,sha256 FROM afo_execution_evidence WHERE job_id=? AND kind=?",
                            (job_id, kind)).fetchone()
        record = json.loads(settled["record"]) if settled else None
        if cancellation:
            if not isinstance(record, dict) or record.get("schema") not in (cancel_schema.UNADOPTED_SCHEMA, cancel_schema.ADOPTED_SCHEMA):
                raise Refused("PRIVATE_PREPARED_SETTLEMENT_FENCED")
            schema = record["schema"]
            missing_adoption = schema == cancel_schema.UNADOPTED_SCHEMA
            revision = 3 if missing_adoption else 4
            fields = PRIVATE_CANCEL_UNADOPTED_FIELDS if missing_adoption else PRIVATE_CANCEL_ADOPTED_FIELDS
            if record.keys() != set(fields) or type(record["predecessor_version"]) is not int:
                raise Refused("PRIVATE_PREPARED_SETTLEMENT_FENCED")
            from .private_native_cancellation import _read_history
            from .private_cancel_schema import VERSION as CANCEL_VERSION

            history = _read_history(c, CANCEL_VERSION)
            if (not history.intents or record.get("predecessor_version") != (12 if missing_adoption else 13)
                    or history.last["predecessor_version"] != record["predecessor_version"]
                    or any(type(record.get(key)) is not type(value) or record.get(key) != value
                           for key, value in cancel_schema.history_evidence(history).items())
                    or history.last["run_id"] != record["terminal_proof"]["run_id"]
                    or history.last["job_id"] != job_id):
                raise Refused("PRIVATE_PREPARED_SETTLEMENT_FENCED")
        else:
            missing_adoption = version == unadopted.VERSION
        owner = c.execute("SELECT * FROM afo_resource_ownership WHERE resource='inference'").fetchone()
        if (c is not self.store._prepared_connection or not c.in_transaction
                or not isinstance(record, dict) or record.get("schema") != schema
                or not _private_intake_job_in(c, job_id, required=True)
                or ex.get("revision") != revision or ex.get("resource_lease") != "HELD" or ex.get("execution_liveness") != "QUIESCENT"
                or ex.get("quiescence_evidence_ref") != proof.get("evidence_ref")
                or proof.get("schema") != "forge-c/private-native-quiescence/1"
                or proof.get("job_id") != job_id or proof.get("lease_epoch") != ex["lease_epoch"]
                or proof.get("settlement_sha256") != settled["sha256"]
                or canonical(record).decode() != settled["record"] or digest(record) != settled["sha256"]
                or record.get("inference") != original_owner
                or not owner or (owner["holder"], owner["epoch"]) != (job_id, ex["lease_epoch"])
                or dict(owner) != {**original_owner, "record": canonical(original_owner["record"]).decode()}):
            raise Refused("PRIVATE_PREPARED_SETTLEMENT_FENCED")
        if missing_adoption or cancellation:
            from .private_terminal_settlement import _scoped_evidence

            terminal, quiet = _scoped_evidence(record)
            native = c.execute("SELECT record,sha256 FROM afo_execution_evidence WHERE job_id=? AND kind='NATIVE_TERMINAL'",
                               (job_id,)).fetchone()
            if cancellation:
                stored_quiet = c.execute("SELECT record,sha256 FROM afo_execution_evidence WHERE job_id=? AND kind='QUIESCENCE'",
                                         (job_id,)).fetchone()
                if stored_quiet is None or tuple(stored_quiet) != (canonical(quiet).decode(), digest(quiet)):
                    raise Refused("PRIVATE_PREPARED_SETTLEMENT_FENCED")
            if ((missing_adoption and (record.get("execution_revision") != 2 or digest(dict(owner)) != record.get("inference_sha256")
                                       or ex.get("admission_state") != "DISPATCH_INTENT_RECORDED"))
                    or (not missing_adoption and (record.get("execution_revision") != 3 or ex.get("admission_state") != "NATIVE_ACCEPTED"))
                    or ex.get("identity_state") != "CONFIRMED"
                    or ex.get("native_run_ids") != [terminal["run_id"]] or ex.get("task_outcome") != "ACTIVE"
                    or quiet != proof or native is None or tuple(native) != (canonical(terminal).decode(), digest(terminal))):
                raise Refused("PRIVATE_PREPARED_SETTLEMENT_FENCED")
        if c.execute("SELECT EXISTS (SELECT 1 FROM afo_request_ledger) OR EXISTS "
                     "(SELECT 1 FROM afo_resource_ownership WHERE resource='generation' AND holder IS NOT NULL)").fetchone()[0]:
            raise Refused("PROVIDER_QUIESCENCE_UNPROVEN")
        updated = c.execute("UPDATE afo_resource_ownership SET holder=NULL,epoch=epoch+1 "
                            "WHERE resource='inference' AND holder=? AND epoch=?", (job_id, ex["lease_epoch"]))
        if updated.rowcount != 1:
            raise Refused("EXECUTION_LEASE_FENCED")

    def _release_pre_send_owner_in(self, c, ex, proof, original_owner, closure):
        from .private_pre_send_schema import KIND, SCHEMA, VERSION
        from .product_job import _private_intake_job_in
        from .queue import PRIVATE_ENDED_OUTCOME

        job_id = ex["job_id"]
        record = closure["reservation"]
        closure_sha = digest(closure)
        expected = {"kind": "LOCAL_LAUNCH_NOT_STARTED", "job_id": job_id, "launch_nonce": closure["claim"]["nonce"],
                    "lease_epoch": record["lease_epoch"], "failure_type": PRIVATE_ENDED_OUTCOME,
                    "evidence_ref": "private-pre-send-closure:" + closure_sha, "closure_sha256": closure_sha}
        receipt = c.execute("SELECT record,sha256 FROM afo_execution_evidence WHERE job_id=? AND kind=?",
                            ("order:" + closure["order_id"], KIND)).fetchone()
        evidence = c.execute("SELECT kind,record,sha256 FROM afo_execution_evidence WHERE job_id=?"
                             " AND kind IN ('LAUNCH_NOT_STARTED','QUIESCENCE') ORDER BY kind", (job_id,)).fetchall()
        owner = c.execute("SELECT * FROM afo_resource_ownership WHERE resource='inference'").fetchone()
        if (c is not self.store._prepared_connection or not c.in_transaction or closure["schema"] != SCHEMA
                or c.execute("SELECT max(version) FROM afo_schema_version").fetchone()[0] != VERSION
                or not receipt or tuple(receipt) != (canonical(closure).decode(), closure_sha) or expected != proof
                or [tuple(row) for row in evidence] != [(kind, canonical(proof).decode(), digest(proof))
                                                        for kind in ("LAUNCH_NOT_STARTED", "QUIESCENCE")]
                or not _private_intake_job_in(c, job_id, required=True) or record["job_id"] != job_id
                or not owner or dict(owner) != original_owner or digest(original_owner) != record["inference_sha256"]
                or (owner["holder"], owner["epoch"]) != (job_id, ex["lease_epoch"])
                or ex["lease_epoch"] != record["lease_epoch"] or ex["launch_nonce"] != expected["launch_nonce"]
                or ex["revision"] != record["execution_revision"] + 1 or ex["native_run_ids"]
                or ex["resource_lease"] != "HELD" or ex["execution_liveness"] != "NOT_STARTED"
                or ex["identity_state"] != "NONE" or ex["quiescence_evidence_ref"] is not None
                or ex["last_reconciled_at"] != closure["recorded_at"]):
            raise Refused("PRIVATE_PREPARED_SETTLEMENT_FENCED")
        if c.execute("SELECT EXISTS (SELECT 1 FROM afo_request_ledger) OR EXISTS "
                     "(SELECT 1 FROM afo_resource_ownership WHERE resource='generation')").fetchone()[0]:
            raise Refused("PROVIDER_QUIESCENCE_UNPROVEN")
        updated = c.execute("UPDATE afo_resource_ownership SET holder=NULL,epoch=epoch+1 "
                            "WHERE resource='inference' AND holder=? AND epoch=?", (job_id, ex["lease_epoch"]))
        if updated.rowcount != 1:
            raise Refused("EXECUTION_LEASE_FENCED")
