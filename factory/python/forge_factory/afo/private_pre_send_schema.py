"""SQLite guards for one terminal projection of an enrolled private order."""

from ..common import canonical_json, sha256_bytes

VERSION = 16
KIND = "PRIVATE_PREPARED_PRE_SEND_CLOSURE"
SCHEMA = "forge-c/private-pre-send-closure/1"
MAX_BYTES = 256 * 1024
FIELDS = (
    "schema", "order_id", "manifest_sha256", "envelope_sha256", "predecessor_version", "order_version",
    "order_sha256", "operations_epoch", "prior_events_sha256", "journal_id", "attempt_scope_id", "ended_cause",
    "recorded_at", "claim", "reservation", "product_policy", "worker_authority", "binding", "receipt_directory_id",
)


def _guard(name, table, action, denied):
    return (f"CREATE TRIGGER {name} BEFORE {action} ON {table} WHEN {denied}\n"
            "BEGIN SELECT RAISE(ABORT, 'PRIVATE_PREPARED_SETTLEMENT_FENCED'); END;\n")


def _deny_all(table, *actions):
    return "".join(_guard(f"pre_send_{table}_{action.lower()}", table, action, "1") for action in actions)


def _unchanged(*columns):
    return " AND ".join(f"NEW.{name} IS OLD.{name}" for name in columns)


def _record_except(*fields):
    remove = ",".join(f"'$.{field}'" for field in fields)
    return f"json_remove(NEW.record,{remove})=json_remove(OLD.record,{remove})"


def _exact(condition):
    return f"EXISTS (SELECT 1 FROM afo_private_pre_send_closure s WHERE {condition})"


def _receipt_insert(scope):
    def field(name):
        return f"json_extract(NEW.record,'$.{name}')"

    fields = ",".join(f"'{name}'" for name in FIELDS)
    digests = " AND ".join(f"length({field(key)})=64 AND {field(key)} NOT GLOB '*[^0-9a-f]*'" for key in
                           ("manifest_sha256", "envelope_sha256", "order_sha256", "prior_events_sha256"))
    return f"""
        {field("schema")}='{SCHEMA}'
        AND (SELECT COUNT(*) FROM json_each(NEW.record))={len(FIELDS)}
        AND (SELECT COUNT(DISTINCT key) FROM json_each(NEW.record) WHERE key IN ({fields}))={len(FIELDS)}
        AND {digests}
        AND json_type(NEW.record,'$.order_version') IS 'integer' AND {field("order_version")}>0
        AND json_type(NEW.record,'$.predecessor_version') IS 'integer'
        AND json_type(NEW.record,'$.operations_epoch') IS 'integer' AND {field("operations_epoch")}>0
        AND json_type(NEW.record,'$.journal_id') IS 'array' AND json_array_length({field("journal_id")})=2
        AND json_type(NEW.record,'$.journal_id[0]') IS 'integer' AND {field("journal_id[0]")}>=0
        AND json_type(NEW.record,'$.journal_id[1]') IS 'integer' AND {field("journal_id[1]")}>0
        AND json_type(NEW.record,'$.recorded_at') IS 'text' AND json_type(NEW.record,'$.ended_cause.observed_at') IS 'text'
        AND length({field("recorded_at")})=32 AND length({field("ended_cause.observed_at")})=32
        AND {field("ended_cause.observed_at")}<={field("recorded_at")}
        AND json_type(NEW.record,'$.ended_cause.control.epoch') IS 'integer'
        AND CASE {field("ended_cause.kind")}
            WHEN 'STOP' THEN {field("ended_cause.control.mode")}='STOPPED'
                AND {field("ended_cause.control.epoch")}>{field("operations_epoch")}
                AND json_type(NEW.record,'$.worker_authority') IS 'null'
            WHEN 'REVOKED' THEN {field("ended_cause.control.mode")}='RUNNING'
                AND {field("ended_cause.control.epoch")}={field("operations_epoch")}
                AND json_type(NEW.record,'$.worker_authority') IS 'object'
                AND json_type(NEW.record,'$.ended_cause.revocations') IS 'object'
            WHEN 'EXPIRED' THEN {field("ended_cause.control.mode")}='RUNNING'
                AND {field("ended_cause.control.epoch")}={field("operations_epoch")}
                AND json_type(NEW.record,'$.worker_authority') IS 'object'
                AND json_type(NEW.record,'$.ended_cause.prepared_cutoff_epoch_ms') IS 'integer'
                AND {field("ended_cause.prepared_cutoff_epoch_ms")}>0
                AND ((json_type(NEW.record,'$.reservation') IS 'null'
                      AND json_type(NEW.record,'$.ended_cause.product_deadline_epoch') IS 'null')
                    OR (json_type(NEW.record,'$.reservation') IS 'object'
                      AND json_type(NEW.record,'$.ended_cause.product_deadline_epoch') IS 'real'
                      AND {field("ended_cause.product_deadline_epoch")}>0))
            ELSE 0 END
        AND NOT EXISTS (SELECT 1 FROM afo_private_pre_send_closure)
        AND NOT EXISTS (SELECT 1 FROM afo_execution_evidence WHERE kind IN ('LAUNCH_NOT_STARTED','QUIESCENCE'))
        AND EXISTS (SELECT 1 FROM afo_work_orders o WHERE o.order_id={field("order_id")}
            AND NEW.job_id='order:'||o.order_id AND o.launch_scope='{scope}'
            AND {field("attempt_scope_id")}=o.order_id||'-a1'
            AND o.manifest_sha256={field("manifest_sha256")} AND o.launch_envelope_sha256={field("envelope_sha256")}
            AND o.version={field("order_version")} AND o.terminal_reason IS NULL
            AND (SELECT COUNT(*) FROM afo_lifecycle_events) = CASE WHEN o.state='QUEUED' THEN 2 ELSE 6 END
            AND NOT EXISTS (SELECT 1 FROM afo_lifecycle_events WHERE forwarded IS NOT 0)
            AND CASE {field("predecessor_version")}
                WHEN 10 THEN o.state='QUEUED' AND o.version=2
                    AND json_type(NEW.record,'$.claim') IS 'null'
                    AND json_type(NEW.record,'$.reservation') IS 'null'
                    AND json_type(NEW.record,'$.product_policy') IS 'null'
                    AND NOT EXISTS (SELECT 1 FROM afo_attempts)
                    AND NOT EXISTS (SELECT 1 FROM afo_commands_outbox)
                WHEN 11 THEN o.state='ADMITTED' AND o.version=3 AND {field("reservation.send_fence_sha256")} IS NULL
                    AND NOT EXISTS (SELECT 1 FROM afo_private_send_fences)
                WHEN 12 THEN o.state='ADMITTED' AND o.version>=4 AND EXISTS (
                    SELECT 1 FROM afo_private_current_transfer f WHERE f.order_id=o.order_id AND f.order_version=o.version
                    AND f.attempt_id={field("claim.attempt_id")} AND f.command_id={field("claim.command_id")}
                    AND f.nonce={field("claim.nonce")} AND f.operations_epoch={field("operations_epoch")}
                    AND f.scheduler_epoch={field("claim.scheduler_epoch")} AND f.claim_sha256={field("claim.claim_sha256")}
                    AND f.job_id={field("reservation.job_id")} AND f.lease_epoch={field("reservation.lease_epoch")}
                    AND f.sha256={field("reservation.send_fence_sha256")} AND f.intent_sha256={field("reservation.intent_sha256")})
                ELSE 0 END
            AND (o.state='QUEUED' OR EXISTS (
                SELECT 1 FROM afo_attempts t JOIN afo_commands_outbox c ON c.attempt_id=t.attempt_id
                WHERE t.order_id=o.order_id AND t.state='DISPATCH_PENDING' AND t.finished_utc IS NULL
                AND t.attempt_id={field("attempt_scope_id")} AND t.attempt_id={field("claim.attempt_id")}
                AND c.order_id=o.order_id AND c.command_id={field("claim.command_id")} AND c.kind='FABRO_LAUNCH'
                AND c.state='IN_FLIGHT' AND c.attempts=1 AND c.ack_ref IS NULL
                AND c.fencing_epoch=o.fencing_epoch AND c.fencing_epoch={field("claim.scheduler_epoch")}
                AND json_extract(c.payload,'$.private_claim.nonce')={field("claim.nonce")}
                AND json_extract(c.payload,'$.operations_epoch')={field("operations_epoch")}
                AND json_extract(c.payload,'$.private_claim_sha256')={field("claim.claim_sha256")}
                AND json_type(NEW.record,'$.product_policy') IS 'object')))
        AND CASE json_type(NEW.record,'$.reservation')
            WHEN 'null' THEN NOT EXISTS (SELECT 1 FROM afo_product_jobs)
                AND NOT EXISTS (SELECT 1 FROM afo_execution_liveness)
                AND NOT EXISTS (SELECT 1 FROM afo_resource_ownership)
            WHEN 'object' THEN EXISTS (
                SELECT 1 FROM afo_execution_liveness x JOIN afo_product_jobs p ON p.job_id=x.job_id
                JOIN afo_mission_executions m ON m.identity=x.job_id AND m.mission_id=x.mission_id
                JOIN afo_resource_ownership i ON i.resource='inference' AND i.holder=x.job_id
                WHERE x.job_id={field("reservation.job_id")} AND i.epoch={field("reservation.lease_epoch")}
                AND json_extract(p.record,'$.order_id')={field("order_id")}
                AND json_extract(x.record,'$.lease_epoch')=i.epoch
                AND json_extract(x.record,'$.revision')={field("reservation.execution_revision")}
                AND json_extract(x.record,'$.launch_nonce')={field("claim.nonce")}
                AND json_extract(x.record,'$.resource_lease')='HELD'
                AND json_extract(x.record,'$.task_outcome')='ACTIVE'
                AND json_extract(x.record,'$.native_run_ids')='[]'
                AND ((json_extract(x.record,'$.revision')=1 AND {field("reservation.intent_sha256")} IS NULL
                      AND json_extract(x.record,'$.admission_state')='RESERVED'
                      AND json_extract(x.record,'$.identity_state')='NONE'
                      AND json_extract(x.record,'$.execution_liveness')='NOT_STARTED')
                  OR (json_extract(x.record,'$.revision')=2 AND EXISTS (
                      SELECT 1 FROM afo_execution_evidence d WHERE d.job_id=x.job_id
                      AND d.kind='PRIVATE_PREPARED_DISPATCH_INTENT' AND d.sha256={field("reservation.intent_sha256")})
                      AND json_extract(x.record,'$.admission_state')='DISPATCH_INTENT_RECORDED'
                      AND json_extract(x.record,'$.identity_state')='UNCONFIRMED'
                      AND json_extract(x.record,'$.execution_liveness')='POSSIBLY_LIVE')))
            ELSE 0 END
        AND NOT EXISTS (SELECT 1 FROM afo_request_ledger)
        AND NOT EXISTS (SELECT 1 FROM afo_resource_ownership WHERE resource='generation')
    """


def migration(scope, outcome, producer):
    sql = "".join(f"DROP TRIGGER {name};\n" for name in (
        "afo_private_settlement_insert", "afo_private_settlement_update", "afo_private_settlement_delete",
        "afo_private_execution_settle", "afo_private_settlement_owner_update", "afo_private_outbox_update",
        "afo_private_attempt_update", "afo_private_order_parked_update",
    ))
    projection = ",".join(f"json_extract(record,'$.{field}') AS {field}" for field in FIELDS)
    sql += (f"CREATE VIEW afo_private_pre_send_closure AS SELECT {projection},sha256 FROM afo_execution_evidence"
            f" WHERE kind='{KIND}';\n")
    booked = "json_extract(s.reservation,'$.job_id')"
    epoch = "json_extract(s.reservation,'$.lease_epoch')"
    revision = "json_extract(s.reservation,'$.execution_revision')"
    nonce = "json_extract(s.claim,'$.nonce')"
    attempt = "json_extract(s.claim,'$.attempt_id')"
    command = "json_extract(s.claim,'$.command_id')"
    ref = "'private-pre-send-closure:'||s.sha256"
    proved = f"""
        EXISTS (SELECT 1 FROM afo_execution_evidence p JOIN afo_execution_evidence q ON p.job_id=q.job_id
            WHERE p.job_id={booked} AND p.kind='LAUNCH_NOT_STARTED' AND q.kind='QUIESCENCE'
            AND p.record=q.record AND p.sha256=q.sha256 AND json_extract(q.record,'$.closure_sha256')=s.sha256)
    """
    proof_insert = _exact(f"""
        NEW.job_id={booked} AND json_extract(NEW.record,'$.job_id')={booked}
        AND json_extract(NEW.record,'$.kind')='LOCAL_LAUNCH_NOT_STARTED'
        AND json_extract(NEW.record,'$.launch_nonce')={nonce} AND json_extract(NEW.record,'$.lease_epoch')={epoch}
        AND json_extract(NEW.record,'$.failure_type')='{outcome}'
        AND json_extract(NEW.record,'$.evidence_ref')={ref}
        AND json_extract(NEW.record,'$.closure_sha256')=s.sha256
        AND (SELECT COUNT(*) FROM json_each(NEW.record))=7
        AND (NEW.kind='LAUNCH_NOT_STARTED' OR (NEW.kind='QUIESCENCE' AND EXISTS (
            SELECT 1 FROM afo_execution_evidence p WHERE p.job_id=NEW.job_id AND p.kind='LAUNCH_NOT_STARTED'
            AND p.record=NEW.record AND p.sha256=NEW.sha256)))
    """)
    evidence_insert = f"""CASE WHEN json_valid(NEW.record) AND length(CAST(NEW.record AS BLOB))<={MAX_BYTES}
        AND length(NEW.sha256)=64 AND NEW.sha256 NOT GLOB '*[^0-9a-f]*'
        AND NOT EXISTS (SELECT 1 FROM afo_execution_evidence e WHERE e.rowid=NEW.rowid
                       OR (e.job_id=NEW.job_id AND e.kind=NEW.kind)) THEN
        CASE WHEN NEW.kind='{KIND}' THEN ({_receipt_insert(scope)}) ELSE {proof_insert} END ELSE 0 END"""
    sql += _guard("afo_private_settlement_insert", "afo_execution_evidence", "INSERT",
                  f"NOT COALESCE(({evidence_insert}),0)")
    sql += _guard("afo_private_settlement_update", "afo_execution_evidence", "UPDATE", "1")
    sql += _guard("afo_private_settlement_delete", "afo_execution_evidence", "DELETE", "1")

    execution = _exact(f"""
        OLD.job_id={booked} AND {_unchanged("rowid","execution_id","job_id","mission_id")}
        AND json_extract(OLD.record,'$.resource_lease')='HELD'
        AND json_extract(OLD.record,'$.task_outcome')='ACTIVE'
        AND json_extract(OLD.record,'$.native_run_ids')='[]'
        AND json_extract(OLD.record,'$.launch_nonce')={nonce}
        AND json_extract(OLD.record,'$.lease_epoch')={epoch}
        AND json_extract(NEW.record,'$.execution_liveness')='NOT_STARTED'
        AND json_extract(NEW.record,'$.identity_state')='NONE'
        AND json_type(NEW.record,'$.quiescence_evidence_ref') IS 'null'
        AND json_extract(NEW.record,'$.last_reconciled_at')=s.recorded_at
        AND {proved}
        AND ((json_extract(OLD.record,'$.revision')={revision} AND json_extract(NEW.record,'$.revision')={revision}+1
                AND {_record_except("revision","execution_liveness","identity_state","last_reconciled_at")}
                AND EXISTS (SELECT 1 FROM afo_resource_ownership WHERE resource='inference'
                            AND holder={booked} AND afo_resource_ownership.epoch={epoch}))
          OR (json_extract(OLD.record,'$.revision')={revision}+1 AND json_extract(NEW.record,'$.revision')={revision}+2
                AND json_extract(NEW.record,'$.resource_lease')='RELEASED'
                AND json_extract(NEW.record,'$.task_outcome')='BLOCKED'
                AND json_extract(NEW.record,'$.terminal_reason')='{outcome}'
                AND json_extract(NEW.record,'$.outcome_evidence_ref')={ref}
                AND {_record_except("revision","resource_lease","task_outcome","terminal_reason","outcome_evidence_ref")}
                AND EXISTS (SELECT 1 FROM afo_resource_ownership WHERE resource='inference'
                            AND holder IS NULL AND afo_resource_ownership.epoch={epoch}+1)))
    """)
    sql += _guard("afo_private_execution_settle", "afo_execution_liveness", "UPDATE",
                  f"NOT (CASE WHEN json_valid(NEW.record) THEN {execution} ELSE 0 END)")
    owner = _exact(f"""
        OLD.resource='inference' AND OLD.holder={booked} AND OLD.epoch={epoch}
        AND {_unchanged("rowid","resource","record")} AND NEW.holder IS NULL AND NEW.epoch=OLD.epoch+1
        AND NOT EXISTS (SELECT 1 FROM afo_request_ledger)
        AND NOT EXISTS (SELECT 1 FROM afo_resource_ownership WHERE resource='generation')
        AND {proved}
        AND EXISTS (SELECT 1 FROM afo_execution_liveness x WHERE x.job_id={booked}
            AND json_extract(x.record,'$.revision')={revision}+1
            AND json_extract(x.record,'$.execution_liveness')='NOT_STARTED'
            AND json_extract(x.record,'$.resource_lease')='HELD'
            AND json_extract(x.record,'$.last_reconciled_at')=s.recorded_at)
    """)
    sql += _guard("afo_private_settlement_owner_update", "afo_resource_ownership", "UPDATE", f"NOT {owner}")
    capacity_clear = f"""(s.reservation IS NULL OR EXISTS (SELECT 1 FROM afo_execution_liveness x
        JOIN afo_resource_ownership i ON i.resource='inference' AND i.holder IS NULL AND i.epoch={epoch}+1
        WHERE x.job_id={booked} AND json_extract(x.record,'$.revision')={revision}+2
        AND json_extract(x.record,'$.resource_lease')='RELEASED'))"""
    outbox = _exact(f"""
        OLD.command_id={command} AND OLD.attempt_id={attempt} AND OLD.order_id=s.order_id
        AND {_unchanged("rowid","command_id","kind","idempotency_key","order_id","attempt_id","fencing_epoch",
                        "payload","attempts","created_utc","ack_ref","retry_not_before_epoch")}
        AND OLD.kind='FABRO_LAUNCH' AND OLD.state='IN_FLIGHT' AND NEW.state='QUARANTINED' AND OLD.ack_ref IS NULL
        AND {capacity_clear}
    """)
    sql += _guard("afo_private_outbox_update", "afo_commands_outbox", "UPDATE", f"NOT {outbox}")
    failed_attempt = _exact(f"""
        OLD.order_id=s.order_id AND OLD.attempt_id={attempt}
        AND {_unchanged("rowid","attempt_id","order_id","seq","created_utc")}
        AND OLD.state='DISPATCH_PENDING' AND NEW.state='FAILED' AND NEW.finished_utc=s.recorded_at
        AND json_extract(NEW.record,'$.state')='FAILED' AND json_extract(NEW.record,'$.finished_utc')=s.recorded_at
        AND json_extract(NEW.record,'$.exit_status')='{outcome}'
        AND json_extract(NEW.record,'$.evidence_refs')=json_insert(json_extract(OLD.record,'$.evidence_refs'),'$[#]',{ref})
        AND {_record_except("state","finished_utc","exit_status","evidence_refs")}
        AND EXISTS (SELECT 1 FROM afo_commands_outbox WHERE command_id={command} AND state='QUARANTINED')
    """)
    sql += _guard("afo_private_attempt_update", "afo_attempts", "UPDATE",
                  f"NOT (CASE WHEN json_valid(NEW.record) THEN {failed_attempt} ELSE 0 END)")
    order = _exact(f"""
        OLD.order_id=s.order_id AND OLD.version=s.order_version AND NEW.version=s.order_version+1
        AND {_unchanged("rowid","order_id","tenant_scope","request_id","manifest_sha256","input_manifest_ref","envelope",
                        "priority","created_utc","created_epoch","admitted_utc","not_before_epoch","defer_count",
                        "policy_sha256","authorization_id","fencing_epoch","waiting_since_epoch","launch_scope",
                        "launch_envelope_sha256")}
        AND NEW.state='BLOCKED' AND NEW.terminal_reason='{outcome}'
        AND ((s.claim IS NULL AND OLD.state='QUEUED') OR (s.claim IS NOT NULL AND OLD.state='ADMITTED'
            AND EXISTS (SELECT 1 FROM afo_attempts WHERE attempt_id={attempt} AND state='FAILED')
            AND EXISTS (SELECT 1 FROM afo_lifecycle_events WHERE attempt_id={attempt} AND type='afo.attempt_failed')))
    """)
    sql += _guard("afo_private_order_parked_update", "afo_work_orders", "UPDATE", f"NOT {order}")
    fail_payload_sha = sha256_bytes(canonical_json({"from": "DISPATCH_PENDING"}))
    parked_payload_sha = sha256_bytes(canonical_json({"from": "QUEUED", "reason": outcome}))
    claimed_payload_sha = sha256_bytes(canonical_json({"from": "ADMITTED", "reason": outcome}))
    event = _exact(f"""
        NEW.order_id=s.order_id AND NEW.occurred_utc=s.recorded_at AND NEW.forwarded=0
        AND (NEW.seq=-1 OR NEW.seq=(SELECT max(seq)+1 FROM afo_lifecycle_events))
        AND NOT EXISTS (SELECT 1 FROM afo_lifecycle_events WHERE event_id=NEW.event_id OR seq=NEW.seq)
        AND length(NEW.event_id)=31 AND substr(NEW.event_id,1,7)='afo-ev-'
        AND substr(NEW.event_id,8) NOT GLOB '*[^0-9a-f]*'
        AND json_extract(NEW.record,'$.event_id')=NEW.event_id
        AND json_extract(NEW.record,'$.occurred_utc')=NEW.occurred_utc
        AND json_extract(NEW.record,'$.order_id')=NEW.order_id
        AND json_extract(NEW.record,'$.type')=NEW.type
        AND json_type(NEW.record,'$.attempt_id') IS CASE WHEN NEW.attempt_id IS NULL THEN 'null' ELSE 'text' END
        AND json_extract(NEW.record,'$.attempt_id') IS NEW.attempt_id
        AND json_extract(NEW.record,'$.producer_id')='{producer}' AND json_extract(NEW.record,'$.severity')='INFO'
        AND json_extract(NEW.record,'$.correlation_id')=NEW.order_id
        AND json_extract(NEW.record,'$.schema_version')='1.0' AND json_extract(NEW.record,'$.privacy')='INTERNAL'
        AND json_type(NEW.record,'$.evidence_refs') IS 'array' AND json_extract(NEW.record,'$.evidence_refs')='[]'
        AND json_type(NEW.record,'$.payload') IS 'object'
        AND (SELECT COUNT(*) FROM json_each(NEW.record))=13
        AND ((NEW.type='afo.attempt_failed' AND NEW.attempt_id={attempt}
                AND (SELECT COUNT(*) FROM afo_lifecycle_events)=6
                AND EXISTS (SELECT 1 FROM afo_attempts WHERE attempt_id={attempt} AND state='FAILED')
                AND json_extract(NEW.record,'$.payload_sha256')='{fail_payload_sha}'
                AND json_extract(NEW.record,'$.payload')=json_object('from','DISPATCH_PENDING'))
          OR (NEW.type='afo.state_blocked' AND NEW.attempt_id IS NULL
                AND (SELECT COUNT(*) FROM afo_lifecycle_events)=CASE WHEN s.claim IS NULL THEN 2 ELSE 7 END
                AND EXISTS (SELECT 1 FROM afo_work_orders WHERE order_id=NEW.order_id AND state='BLOCKED')
                AND json_extract(NEW.record,'$.payload_sha256')=
                    CASE WHEN s.claim IS NULL THEN '{parked_payload_sha}' ELSE '{claimed_payload_sha}' END
                AND json_extract(NEW.record,'$.payload')=json_object(
                    'from',CASE WHEN s.claim IS NULL THEN 'QUEUED' ELSE 'ADMITTED' END,'reason','{outcome}')))
    """)
    sql += _guard("pre_send_lifecycle_insert", "afo_lifecycle_events", "INSERT",
                  f"NOT (CASE WHEN json_valid(NEW.record) THEN {event} ELSE 0 END)")
    sql += """CREATE TRIGGER pre_send_lifecycle_ordinal AFTER INSERT ON afo_lifecycle_events
        WHEN NEW.seq != (SELECT COUNT(*) FROM afo_lifecycle_events)
        BEGIN SELECT RAISE(ABORT, 'PRIVATE_PREPARED_SETTLEMENT_FENCED'); END;
    """
    sql += _deny_all("afo_lifecycle_events", "UPDATE", "DELETE")
    for table in ("afo_work_orders", "afo_attempts", "afo_commands_outbox"):
        sql += _deny_all(table, "INSERT", "DELETE")
    for table in ("afo_leases", "afo_product_jobs", "afo_missions", "afo_mission_orders",
                  "afo_mission_executions", "afo_mission_counters", "afo_request_ledger"):
        sql += _deny_all(table, "INSERT", "UPDATE", "DELETE")
    return sql
