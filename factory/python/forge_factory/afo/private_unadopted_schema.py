"""Terminal-only v17 guards for an observed, unadopted private native run."""

from ..common import canonical_json, sha256_bytes
from .private_pre_send_schema import _deny_all, _guard, _record_except, _unchanged

VERSION = 17
KIND = "PRIVATE_PREPARED_UNADOPTED_SETTLEMENT"
SCHEMA = "forge-c/private-prepared-unadopted-settlement/1"
MAX_BYTES = 256 * 1024
PROOF_STATUS = "VERIFIED_ENDED_UNADOPTED_TERMINAL"
PROOF_HASHES = ("instance_sha256", "manifest_sha256", "send_fence_sha256", "binding_sha256",
                "launch_authority_sha256", "cre_history_sha256")
PROOF_FIELDS = ("status", "native_state", "native_reason", "run_id", *PROOF_HASHES, "job_id", "attempt_id", "nonce",
                "lease_epoch", "receipt_directory_id", "receipt_id", "receipt_sha256", "advertised_receipt_sha256",
                "receipt_at", "evidence_sha256", "event_sequence", "event_sha256", "run_event_sequence", "run_event_sha256")


def _exact(condition):
    return f"EXISTS (SELECT 1 FROM afo_private_unadopted_settlement s WHERE {condition})"


def _allowed(name, table, action, condition):
    return _guard(name, table, action, f"NOT COALESCE(({condition}),0)")


def _hash(field):
    return f"(length({field})=64 AND {field} NOT GLOB '*[^0-9a-f]*')"


def _field_keys(raw, fields):
    names = ",".join(f"'{name}'" for name in fields)
    return (f"((SELECT COUNT(*) FROM json_each({raw}))={len(fields)} AND "
            f"(SELECT COUNT(DISTINCT key) FROM json_each({raw}) WHERE key IN ({names}))={len(fields)})")


def _receipt_insert(scope, outcome, fields):
    from ..fabro.private_observation import _FAILURE_REASONS

    def field(name):
        return f"json_extract(NEW.record,'$.{name}')"

    hashes = ("attempt_sha256", "order_sha256", "command_sha256", "execution_sha256", "prior_events_sha256",
              "envelope_sha256", "claim_sha256", "intent_sha256", "inference_sha256")
    proof_hashes = " AND ".join(_hash(field("terminal_proof." + name)) for name in PROOF_HASHES)
    row_hashes = " AND ".join(_hash(field(name)) for name in hashes)
    failure_reasons = ",".join(f"'{reason}'" for reason in sorted(_FAILURE_REASONS - {"cancelled"}))
    return f"""
        {_field_keys('NEW.record', fields)} AND {_field_keys(field('terminal_proof'), PROOF_FIELDS)}
        AND {field('schema')}='{SCHEMA}' AND NEW.job_id={field('job_id')}
        AND {field('predecessor_version')}=12 AND json_type(NEW.record,'$.predecessor_version')='integer'
        AND {field('execution_revision')}=2 AND json_type(NEW.record,'$.execution_revision')='integer'
        AND json_type(NEW.record,'$.order_version')='integer' AND {field('order_version')}>0
        AND json_type(NEW.record,'$.operations_epoch')='integer' AND {field('operations_epoch')}>0
        AND json_type(NEW.record,'$.scheduler_epoch')='integer' AND {field('scheduler_epoch')}>0
        AND json_type(NEW.record,'$.lease_epoch')='integer' AND {field('lease_epoch')}>0
        AND json_type(NEW.record,'$.journal_id')='array' AND json_array_length({field('journal_id')})=2
        AND json_type(NEW.record,'$.journal_id[0]')='integer' AND {field('journal_id[0]')}>=0
        AND json_type(NEW.record,'$.journal_id[1]')='integer' AND {field('journal_id[1]')}>0
        AND {row_hashes} AND {proof_hashes}
        AND {field('disposition')}='BLOCKED' AND {field('reason')}='{outcome}'
        AND {field('terminal_proof.status')}='{PROOF_STATUS}'
        AND {field('terminal_proof.job_id')}=NEW.job_id AND {field('terminal_proof.attempt_id')}={field('attempt_id')}
        AND {field('terminal_proof.nonce')}={field('nonce')} AND {field('terminal_proof.lease_epoch')}={field('lease_epoch')}
        AND json_type(NEW.record,'$.terminal_proof.lease_epoch')='integer'
        AND json_type(NEW.record,'$.terminal_proof.run_id')='text' AND length({field('terminal_proof.run_id')}) BETWEEN 1 AND 128
        AND {field('terminal_proof.run_id')} NOT GLOB '*[^A-Za-z0-9_-]*'
        AND (({field('terminal_proof.native_state')}='succeeded' AND {field('terminal_proof.native_reason')}='completed'
              AND json_type(NEW.record,'$.terminal_proof.run_event_sequence')='integer'
              AND {field('terminal_proof.run_event_sequence')}>0 AND {_hash(field('terminal_proof.run_event_sha256'))})
          OR ({field('terminal_proof.native_state')}='failed' AND {field('terminal_proof.native_reason')} IN ({failure_reasons})
              AND json_type(NEW.record,'$.terminal_proof.run_event_sequence') IS 'null'
              AND json_type(NEW.record,'$.terminal_proof.run_event_sha256') IS 'null'
              AND json_type(NEW.record,'$.terminal_proof.event_sequence') IS 'null'
              AND json_type(NEW.record,'$.terminal_proof.event_sha256') IS 'null'
              AND json_type(NEW.record,'$.terminal_proof.advertised_receipt_sha256') IS 'null'))
        AND {field('ended_cause.kind')} IN ('STOP','REVOKED','EXPIRED')
        AND json_type(NEW.record,'$.settled_at')='text' AND length({field('settled_at')})>0
        AND {field('provider.active_sockets')}=0 AND {field('provider.request_rows')}=0
        AND json_type(NEW.record,'$.provider.generation_holder') IS 'null'
        AND NOT EXISTS (SELECT 1 FROM afo_request_ledger)
        AND (SELECT COUNT(*) FROM afo_resource_ownership)=1
        AND (SELECT COUNT(*) FROM afo_lifecycle_events)=6
        AND NOT EXISTS (SELECT 1 FROM afo_lifecycle_events WHERE forwarded IS NOT 0)
        AND NOT EXISTS (SELECT 1 FROM afo_execution_evidence WHERE kind IN
          ('PRIVATE_PREPARED_NATIVE_ADOPTION','PRIVATE_PREPARED_NATIVE_SETTLEMENT','PRIVATE_PREPARED_PRE_SEND_CLOSURE',
           '{KIND}','NATIVE_TERMINAL','QUIESCENCE'))
        AND EXISTS (SELECT 1 FROM afo_work_orders w JOIN afo_attempts a ON a.order_id=w.order_id
            JOIN afo_commands_outbox c ON c.order_id=w.order_id AND c.attempt_id=a.attempt_id
            JOIN afo_execution_liveness x ON x.job_id=NEW.job_id
            JOIN afo_product_jobs j ON j.job_id=x.job_id
            JOIN afo_resource_ownership i ON i.resource='inference'
            WHERE w.order_id={field('order_id')} AND w.launch_scope='{scope}' AND w.state='ADMITTED'
              AND w.version={field('order_version')} AND w.manifest_sha256={field('terminal_proof.manifest_sha256')}
              AND w.launch_envelope_sha256={field('envelope_sha256')} AND a.attempt_id={field('attempt_id')}
              AND a.state='DISPATCH_PENDING' AND a.finished_utc IS NULL
              AND c.command_id={field('command_id')} AND c.kind='FABRO_LAUNCH' AND c.state='IN_FLIGHT'
              AND c.ack_ref IS NULL AND c.fencing_epoch={field('scheduler_epoch')}
              AND x.mission_id={field('mission_id')} AND json_extract(x.record,'$.revision')=2
              AND json_extract(x.record,'$.launch_nonce')={field('nonce')}
              AND json_extract(x.record,'$.lease_epoch')={field('lease_epoch')}
              AND json_extract(x.record,'$.admission_state')='DISPATCH_INTENT_RECORDED'
              AND json_extract(x.record,'$.identity_state')='UNCONFIRMED'
              AND json_extract(x.record,'$.execution_liveness')='POSSIBLY_LIVE'
              AND json_extract(x.record,'$.native_run_ids')='[]'
              AND json_extract(x.record,'$.resource_lease')='HELD' AND json_extract(x.record,'$.task_outcome')='ACTIVE'
              AND i.holder=NEW.job_id AND i.epoch={field('lease_epoch')})
    """


def migration(scope, outcome, producer, fields):
    """Install the terminal guards over the v16 reference schema in one transaction."""
    replaced = ("afo_private_settlement_insert", "afo_private_settlement_update", "afo_private_settlement_delete",
                "afo_private_execution_settle", "afo_private_settlement_owner_update", "afo_private_outbox_update",
                "afo_private_attempt_update", "afo_private_order_parked_update", "pre_send_lifecycle_insert")
    sql = "".join(f"DROP TRIGGER {name};\n" for name in replaced)
    projection = ",".join(f"json_extract(record,'$.{field}') AS {field}" for field in fields)
    sql += (f"CREATE VIEW afo_private_unadopted_settlement AS SELECT {projection},sha256 FROM afo_execution_evidence"
            f" WHERE kind='{KIND}';\n")
    terminal_ref = "'private-native-settlement:'||s.sha256"
    quiet_ref = "'private-native-quiescent:'||s.sha256"
    run = "json_extract(s.terminal_proof,'$.run_id')"
    terminal_fields = ("schema", "settlement_sha256", "job_id", "lease_epoch", "run_id", "native_state",
                       "native_reason", "terminal_proof_sha256")
    quiet_fields = ("schema", "settlement_sha256", "job_id", "lease_epoch", "native_terminal_sha256", "provider", "evidence_ref")
    proof_insert = _exact(f"""
        NEW.job_id=s.job_id AND json_extract(NEW.record,'$.job_id')=s.job_id
        AND json_extract(NEW.record,'$.lease_epoch')=s.lease_epoch
        AND json_extract(NEW.record,'$.settlement_sha256')=s.sha256
        AND ((NEW.kind='NATIVE_TERMINAL' AND {_field_keys('NEW.record', terminal_fields)}
            AND json_extract(NEW.record,'$.schema')='forge-c/private-native-terminal/1'
            AND json_extract(NEW.record,'$.run_id')={run}
            AND json_extract(NEW.record,'$.native_state')=json_extract(s.terminal_proof,'$.native_state')
            AND json_extract(NEW.record,'$.native_reason')=json_extract(s.terminal_proof,'$.native_reason')
            AND {_hash("json_extract(NEW.record,'$.terminal_proof_sha256')")})
          OR (NEW.kind='QUIESCENCE' AND {_field_keys('NEW.record', quiet_fields)}
            AND json_extract(NEW.record,'$.schema')='forge-c/private-native-quiescence/1'
            AND json_extract(NEW.record,'$.provider')=s.provider AND json_extract(NEW.record,'$.evidence_ref')={quiet_ref}
            AND EXISTS (SELECT 1 FROM afo_execution_evidence t WHERE t.job_id=s.job_id AND t.kind='NATIVE_TERMINAL'
              AND t.sha256=json_extract(NEW.record,'$.native_terminal_sha256')
              AND json_extract(t.record,'$.settlement_sha256')=s.sha256)))
    """)
    evidence_insert = f"""CASE WHEN json_valid(NEW.record) AND length(CAST(NEW.record AS BLOB))<={MAX_BYTES}
        AND {_hash('NEW.sha256')}
        AND NOT EXISTS (SELECT 1 FROM afo_execution_evidence e WHERE e.rowid=NEW.rowid
                       OR (e.job_id=NEW.job_id AND e.kind=NEW.kind)) THEN
        CASE WHEN NEW.kind='{KIND}' THEN ({_receipt_insert(scope, outcome, fields)}) ELSE {proof_insert} END ELSE 0 END"""
    sql += _allowed("afo_private_settlement_insert", "afo_execution_evidence", "INSERT", evidence_insert)
    sql += _guard("afo_private_settlement_update", "afo_execution_evidence", "UPDATE", "1")
    sql += _guard("afo_private_settlement_delete", "afo_execution_evidence", "DELETE", "1")

    proved = f"""EXISTS (SELECT 1 FROM afo_execution_evidence t JOIN afo_execution_evidence q ON t.job_id=q.job_id
        WHERE t.job_id=s.job_id AND t.kind='NATIVE_TERMINAL' AND q.kind='QUIESCENCE'
          AND json_extract(t.record,'$.settlement_sha256')=s.sha256 AND json_extract(q.record,'$.settlement_sha256')=s.sha256
          AND json_extract(q.record,'$.native_terminal_sha256')=t.sha256)"""
    held = "EXISTS (SELECT 1 FROM afo_resource_ownership i WHERE i.resource='inference' AND i.holder=s.job_id AND i.epoch=s.lease_epoch)"
    released = "EXISTS (SELECT 1 FROM afo_resource_ownership i WHERE i.resource='inference' AND i.holder IS NULL AND i.epoch=s.lease_epoch+1)"
    confirmed = f"""json_extract(NEW.record,'$.native_run_ids')=json_array({run})
        AND json_extract(NEW.record,'$.identity_state')='CONFIRMED'
        AND json_extract(NEW.record,'$.execution_liveness')='QUIESCENT'
        AND json_extract(NEW.record,'$.quiescence_evidence_ref')={quiet_ref}
        AND json_extract(NEW.record,'$.last_reconciled_at')=s.settled_at"""
    execution = _exact(f"""
        OLD.job_id=s.job_id AND {_unchanged('rowid','execution_id','job_id','mission_id')}
        AND json_extract(OLD.record,'$.launch_nonce')=s.nonce AND json_extract(OLD.record,'$.lease_epoch')=s.lease_epoch
        AND json_extract(OLD.record,'$.admission_state')='DISPATCH_INTENT_RECORDED'
        AND json_type(OLD.record,'$.revision')='integer' AND json_type(NEW.record,'$.revision')='integer'
        AND json_extract(OLD.record,'$.resource_lease')='HELD' AND json_extract(OLD.record,'$.task_outcome')='ACTIVE'
        AND {confirmed} AND {proved}
        AND ((json_extract(OLD.record,'$.revision')=2 AND json_extract(NEW.record,'$.revision')=3
            AND json_extract(OLD.record,'$.native_run_ids')='[]' AND json_extract(OLD.record,'$.identity_state')='UNCONFIRMED'
            AND json_extract(OLD.record,'$.execution_liveness')='POSSIBLY_LIVE'
            AND {_record_except('revision','native_run_ids','identity_state','execution_liveness','quiescence_evidence_ref','last_reconciled_at')}
            AND {held})
          OR (json_extract(OLD.record,'$.revision')=3 AND json_extract(NEW.record,'$.revision')=4
            AND json_extract(NEW.record,'$.resource_lease')='RELEASED' AND json_extract(NEW.record,'$.task_outcome')='BLOCKED'
            AND json_extract(NEW.record,'$.terminal_reason')='{outcome}' AND json_extract(NEW.record,'$.outcome_evidence_ref')={terminal_ref}
            AND {_record_except('revision','resource_lease','task_outcome','terminal_reason','outcome_evidence_ref')}
            AND {released}))
    """)
    sql += _allowed("afo_private_execution_settle", "afo_execution_liveness", "UPDATE",
                    f"CASE WHEN json_valid(NEW.record) THEN {execution} ELSE 0 END")
    owner = _exact(f"""
        OLD.resource='inference' AND OLD.holder=s.job_id AND OLD.epoch=s.lease_epoch
        AND {_unchanged('rowid','resource','record')} AND NEW.holder IS NULL AND NEW.epoch=OLD.epoch+1
        AND NOT EXISTS (SELECT 1 FROM afo_request_ledger)
        AND NOT EXISTS (SELECT 1 FROM afo_resource_ownership WHERE resource='generation') AND {proved}
        AND EXISTS (SELECT 1 FROM afo_execution_liveness x WHERE x.job_id=s.job_id
            AND json_extract(x.record,'$.revision')=3 AND json_extract(x.record,'$.execution_liveness')='QUIESCENT'
            AND json_extract(x.record,'$.resource_lease')='HELD' AND json_extract(x.record,'$.last_reconciled_at')=s.settled_at)
    """)
    sql += _allowed("afo_private_settlement_owner_update", "afo_resource_ownership", "UPDATE", owner)
    capacity_clear = f"""({released} AND EXISTS (SELECT 1 FROM afo_execution_liveness x WHERE x.job_id=s.job_id
        AND json_extract(x.record,'$.revision')=4 AND json_extract(x.record,'$.resource_lease')='RELEASED'
        AND json_extract(x.record,'$.execution_liveness')='QUIESCENT' AND json_extract(x.record,'$.task_outcome')='BLOCKED'))"""
    outbox = _exact(f"""
        OLD.command_id=s.command_id AND OLD.order_id=s.order_id AND OLD.attempt_id=s.attempt_id
        AND {_unchanged('rowid','command_id','kind','idempotency_key','order_id','attempt_id','fencing_epoch','payload','attempts','created_utc','ack_ref','retry_not_before_epoch')}
        AND OLD.kind='FABRO_LAUNCH' AND OLD.state='IN_FLIGHT' AND NEW.state='QUARANTINED' AND OLD.ack_ref IS NULL
        AND {capacity_clear}
    """)
    sql += _allowed("afo_private_outbox_update", "afo_commands_outbox", "UPDATE", outbox)
    unknown_event = "EXISTS (SELECT 1 FROM afo_lifecycle_events WHERE seq=7 AND attempt_id=s.attempt_id AND order_id=s.order_id AND type='afo.attempt_unknown')"
    cancelled_event = "EXISTS (SELECT 1 FROM afo_lifecycle_events WHERE seq=8 AND attempt_id=s.attempt_id AND order_id=s.order_id AND type='afo.attempt_cancelled')"
    attempt = _exact(f"""
        OLD.order_id=s.order_id AND OLD.attempt_id=s.attempt_id
        AND {_unchanged('rowid','attempt_id','order_id','seq','created_utc')}
        AND OLD.finished_utc IS NULL AND {capacity_clear}
        AND EXISTS (SELECT 1 FROM afo_commands_outbox WHERE command_id=s.command_id AND state='QUARANTINED')
        AND ((OLD.state='DISPATCH_PENDING' AND NEW.state='UNKNOWN' AND NEW.finished_utc IS NULL
            AND json_extract(NEW.record,'$.state')='UNKNOWN' AND {_record_except('state')})
          OR (OLD.state='UNKNOWN' AND NEW.state='CANCELLED' AND NEW.finished_utc=s.settled_at AND {unknown_event}
            AND json_extract(NEW.record,'$.state')='CANCELLED' AND json_extract(NEW.record,'$.finished_utc')=s.settled_at
            AND json_extract(NEW.record,'$.exit_status')='{outcome}'
            AND json_extract(NEW.record,'$.evidence_refs')=json_insert(json_extract(OLD.record,'$.evidence_refs'),'$[#]',{terminal_ref})
            AND {_record_except('state','finished_utc','exit_status','evidence_refs')}))
    """)
    sql += _allowed("afo_private_attempt_update", "afo_attempts", "UPDATE", f"CASE WHEN json_valid(NEW.record) THEN {attempt} ELSE 0 END")
    order = _exact(f"""
        OLD.order_id=s.order_id AND OLD.version=s.order_version AND NEW.version=s.order_version+1
        AND {_unchanged('rowid','order_id','tenant_scope','request_id','manifest_sha256','input_manifest_ref','envelope','priority','created_utc','created_epoch','admitted_utc','not_before_epoch','defer_count','policy_sha256','authorization_id','fencing_epoch','waiting_since_epoch','launch_scope','launch_envelope_sha256')}
        AND OLD.state='ADMITTED' AND NEW.state='BLOCKED' AND NEW.terminal_reason='{outcome}'
        AND EXISTS (SELECT 1 FROM afo_attempts WHERE attempt_id=s.attempt_id AND state='CANCELLED') AND {cancelled_event}
    """)
    sql += _allowed("afo_private_order_parked_update", "afo_work_orders", "UPDATE", order)

    unknown_sha = sha256_bytes(canonical_json({"from": "DISPATCH_PENDING"}))
    cancelled_sha = sha256_bytes(canonical_json({"from": "UNKNOWN"}))
    order_sha = sha256_bytes(canonical_json({"from": "ADMITTED", "reason": outcome}))
    event = _exact(f"""
        NEW.order_id=s.order_id AND NEW.occurred_utc=s.settled_at AND NEW.forwarded=0
        AND (NEW.seq=-1 OR NEW.seq=(SELECT max(seq)+1 FROM afo_lifecycle_events))
        AND NOT EXISTS (SELECT 1 FROM afo_lifecycle_events WHERE event_id=NEW.event_id OR seq=NEW.seq)
        AND length(NEW.event_id)=31 AND substr(NEW.event_id,1,7)='afo-ev-' AND substr(NEW.event_id,8) NOT GLOB '*[^0-9a-f]*'
        AND json_extract(NEW.record,'$.event_id')=NEW.event_id AND json_extract(NEW.record,'$.occurred_utc')=NEW.occurred_utc
        AND json_extract(NEW.record,'$.order_id')=NEW.order_id AND json_extract(NEW.record,'$.type')=NEW.type
        AND json_type(NEW.record,'$.attempt_id') IS CASE WHEN NEW.attempt_id IS NULL THEN 'null' ELSE 'text' END
        AND json_extract(NEW.record,'$.attempt_id') IS NEW.attempt_id
        AND json_extract(NEW.record,'$.producer_id')='{producer}' AND json_extract(NEW.record,'$.severity')='INFO'
        AND json_extract(NEW.record,'$.correlation_id')=NEW.order_id
        AND json_extract(NEW.record,'$.schema_version')='1.0' AND json_extract(NEW.record,'$.privacy')='INTERNAL'
        AND json_type(NEW.record,'$.evidence_refs')='array' AND json_extract(NEW.record,'$.evidence_refs')='[]'
        AND json_type(NEW.record,'$.payload')='object' AND (SELECT COUNT(*) FROM json_each(NEW.record))=13
        AND ((NEW.type='afo.attempt_unknown' AND NEW.attempt_id=s.attempt_id
            AND (SELECT COUNT(*) FROM afo_lifecycle_events)=6
            AND EXISTS (SELECT 1 FROM afo_attempts WHERE attempt_id=s.attempt_id AND state='UNKNOWN')
            AND json_extract(NEW.record,'$.payload_sha256')='{unknown_sha}'
            AND json_extract(NEW.record,'$.payload')=json_object('from','DISPATCH_PENDING'))
          OR (NEW.type='afo.attempt_cancelled' AND NEW.attempt_id=s.attempt_id
            AND (SELECT COUNT(*) FROM afo_lifecycle_events)=7 AND {unknown_event}
            AND EXISTS (SELECT 1 FROM afo_attempts WHERE attempt_id=s.attempt_id AND state='CANCELLED')
            AND json_extract(NEW.record,'$.payload_sha256')='{cancelled_sha}'
            AND json_extract(NEW.record,'$.payload')=json_object('from','UNKNOWN'))
          OR (NEW.type='afo.state_blocked' AND NEW.attempt_id IS NULL
            AND (SELECT COUNT(*) FROM afo_lifecycle_events)=8 AND {cancelled_event}
            AND EXISTS (SELECT 1 FROM afo_work_orders WHERE order_id=NEW.order_id AND state='BLOCKED')
            AND json_extract(NEW.record,'$.payload_sha256')='{order_sha}'
            AND json_extract(NEW.record,'$.payload')=json_object('from','ADMITTED','reason','{outcome}')))
    """)
    sql += _allowed("pre_send_lifecycle_insert", "afo_lifecycle_events", "INSERT", f"CASE WHEN json_valid(NEW.record) THEN {event} ELSE 0 END")
    immutable = ("afo_control", "afo_checkpoints", "afo_completion_receipts", "afo_dead_letters", "afo_dependency_waits",
                 "afo_durable_effects", "afo_independent_decisions", "afo_local_agent_jobs", "afo_maintainer_proposals",
                 "afo_notifications", "afo_operator_actions", "afo_recovery_incidents", "afo_semantic_proposals", "afo_verification_jobs")
    for table in immutable:
        sql += _deny_all(table, "INSERT", "UPDATE", "DELETE")
    for table in ("afo_execution_liveness", "afo_resource_ownership"):
        sql += _deny_all(table, "INSERT", "DELETE")
    sql += _deny_all("afo_schema_version", "UPDATE", "DELETE")
    sql += _allowed("unadopted_schema_final_insert", "afo_schema_version", "INSERT",
                    "NEW.version=17 AND typeof(NEW.version)='integer' AND (SELECT COUNT(*) FROM afo_schema_version)=16"
                    " AND (SELECT MAX(version) FROM afo_schema_version)=16 AND NOT EXISTS (SELECT 1 FROM afo_schema_version WHERE version=17)")
    return sql
