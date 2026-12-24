"""Guarded terminal projection after an immutable cancellation request history."""

from ..common import canonical_json, sha256_bytes
from ..fabro.private_observation import _FAILURE_REASONS
from .private_cancel_schema import _timestamp
from .durable import digest
from .private_pre_send_schema import _guard, _record_except, _unchanged
from .private_unadopted_schema import PROOF_FIELDS as UNADOPTED_PROOF_FIELDS, _allowed, _field_keys, _hash

VERSION = 19
KIND = "PRIVATE_PREPARED_NATIVE_CANCEL_SETTLEMENT"
UNADOPTED_SCHEMA = "forge-c/private-prepared-unadopted-cancel-settlement/1"
ADOPTED_SCHEMA = "forge-c/private-prepared-adopted-cancel-settlement/1"
HISTORY_FIELDS = ("cancel_history_sha256", "cancel_intent_count", "cancel_result_count")
MAX_BYTES = 256 * 1024
ADOPTED_PROOF_FIELDS = ("status", "native_state", "native_reason", "run_id", "instance_sha256", "manifest_sha256",
                        "adoption_sha256", "confirmation_sha256", "send_fence_sha256", "job_id", "attempt_id", "nonce",
                        "lease_epoch", "receipt_directory_id", "receipt_id", "receipt_sha256", "advertised_receipt_sha256",
                        "receipt_at", "evidence_sha256", "event_sequence", "event_sha256", "run_event_sequence", "run_event_sha256")


def history_evidence(history):
    return {"cancel_history_sha256": digest({"intents": list(history.intents), "results": list(history.results)}),
            "cancel_intent_count": len(history.intents), "cancel_result_count": len(history.results)}


def _value(field):
    return f"json_extract(NEW.record,'$.{field}')"


def _typed(field, kind):
    return f"json_type(NEW.record,'$.{field}') IS '{kind}'"


def _exact(condition):
    return f"EXISTS (SELECT 1 FROM afo_private_cancel_terminal_settlement s WHERE {condition})"


def _proof():
    def v(field):
        return _value("terminal_proof." + field)

    def t(field, kind):
        return _typed("terminal_proof." + field, kind)

    def h(field):
        return f"{t(field, 'text')} AND {_hash(v(field))}"

    def identity(field):
        return (f"{t(field, 'array')} AND json_array_length({v(field)})=2 AND "
                f"{t(field + '[0]', 'integer')} AND {v(field + '[0]')}>=0 AND "
                f"{t(field + '[1]', 'integer')} AND {v(field + '[1]')}>=0")

    common_hashes = " AND ".join(h(field) for field in ("instance_sha256", "manifest_sha256", "send_fence_sha256"))
    adopted_hashes = " AND ".join(h(field) for field in ("adoption_sha256", "confirmation_sha256"))
    unadopted_hashes = " AND ".join(h(field) for field in ("binding_sha256", "launch_authority_sha256", "cre_history_sha256"))
    failure_reasons = ",".join(f"'{reason}'" for reason in sorted(_FAILURE_REASONS))
    failure_nulls = " AND ".join(t(field, "null") for field in ("event_sequence", "event_sha256", "advertised_receipt_sha256",
                                                               "receipt_at", "evidence_sha256", "run_event_sequence", "run_event_sha256"))
    return f"""
        {common_hashes} AND {t('run_id', 'text')} AND length({v('run_id')}) BETWEEN 1 AND 128
        AND {v('run_id')} NOT GLOB '*[^A-Za-z0-9_-]*'
        AND {v('job_id')}={_value('job_id')} AND {v('attempt_id')}={_value('attempt_id')}
        AND {v('nonce')}={_value('nonce')} AND {t('lease_epoch', 'integer')} AND {v('lease_epoch')}={_value('lease_epoch')}
        AND {identity('receipt_directory_id')}
        AND (({t('receipt_id', 'null')} AND {t('receipt_sha256', 'null')}) OR ({identity('receipt_id')} AND {h('receipt_sha256')}))
        AND (({v('native_state')}='failed' AND {v('native_reason')} IN ({failure_reasons}) AND {failure_nulls})
          OR ({v('native_state')}='succeeded' AND {v('native_reason')}='completed'
              AND {t('run_event_sequence', 'integer')} AND {v('run_event_sequence')}>0 AND {h('run_event_sha256')}
              AND (({t('event_sequence', 'null')} AND {t('event_sha256', 'null')} AND {t('advertised_receipt_sha256', 'null')})
                OR ({t('event_sequence', 'integer')} AND {v('event_sequence')} BETWEEN 1 AND {v('run_event_sequence')}-1
                    AND {h('event_sha256')} AND {h('advertised_receipt_sha256')}))
              AND (({t('receipt_at', 'null')} AND {t('evidence_sha256', 'null')})
                OR ({t('receipt_at', 'text')} AND {h('evidence_sha256')} AND {v('event_sequence')} IS NOT NULL
                    AND {v('receipt_id')} IS NOT NULL AND {v('receipt_sha256')}={v('advertised_receipt_sha256')}))))
        AND CASE {_value('predecessor_version')}
          WHEN 12 THEN ({_field_keys(_value('terminal_proof'), UNADOPTED_PROOF_FIELDS)} AND {unadopted_hashes}
                  AND {v('status')}='VERIFIED_ENDED_UNADOPTED_TERMINAL')
          WHEN 13 THEN ({_field_keys(_value('terminal_proof'), ADOPTED_PROOF_FIELDS)} AND {adopted_hashes}
                  AND {v('status')}='VERIFIED_ENDED_TERMINAL')
          ELSE 0 END"""


def _original(scope, cause_condition):
    return f"""EXISTS (SELECT 1 FROM afo_private_current_transfer f
        JOIN afo_work_orders o ON o.order_id=f.order_id
        JOIN afo_attempts a ON a.attempt_id=f.attempt_id AND a.order_id=o.order_id
        JOIN afo_commands_outbox c ON c.command_id=f.command_id AND c.attempt_id=a.attempt_id AND c.order_id=o.order_id
        JOIN afo_product_jobs p ON p.job_id=f.job_id
        JOIN afo_execution_liveness x ON x.job_id=p.job_id
        JOIN afo_resource_ownership i ON i.resource='inference' AND i.holder=x.job_id
        WHERE NEW.job_id=f.job_id AND {_value('job_id')}=f.job_id AND {_value('order_id')}=f.order_id
          AND {_value('attempt_id')}=f.attempt_id AND {_value('command_id')}=f.command_id AND {_value('nonce')}=f.nonce
          AND {_value('operations_epoch')}=f.operations_epoch AND {_value('scheduler_epoch')}=f.scheduler_epoch
          AND {_value('lease_epoch')}=f.lease_epoch AND i.epoch=f.lease_epoch AND {_value('mission_id')}=x.mission_id
          AND {_value('terminal_proof.send_fence_sha256')}=f.sha256 AND {_value('terminal_proof.manifest_sha256')}=o.manifest_sha256
          AND c.kind='FABRO_LAUNCH' AND c.attempts=1 AND o.launch_scope='{scope}'
          AND o.terminal_reason IS NULL AND a.finished_utc IS NULL AND o.version={_value('order_version')}
          AND o.fencing_epoch=f.scheduler_epoch AND c.fencing_epoch=f.scheduler_epoch
          AND json_extract(x.record,'$.resource_lease')='HELD' AND json_extract(x.record,'$.task_outcome')='ACTIVE'
          AND json_extract(x.record,'$.launch_nonce')=f.nonce AND json_extract(x.record,'$.lease_epoch')=f.lease_epoch
          AND json_extract(x.record,'$.revision')={_value('execution_revision')}
          AND CASE {_value('predecessor_version')}
            WHEN 12 THEN o.version=f.order_version AND o.state='ADMITTED' AND a.state='DISPATCH_PENDING'
              AND c.state='IN_FLIGHT' AND c.ack_ref IS NULL AND {_value('execution_revision')}=2
              AND {_value('claim_sha256')}=f.claim_sha256 AND {_value('intent_sha256')}=f.intent_sha256
              AND {_value('envelope_sha256')}=o.launch_envelope_sha256
              AND json_extract(x.record,'$.identity_state')='UNCONFIRMED' AND json_extract(x.record,'$.native_run_ids')='[]'
              AND json_extract(x.record,'$.admission_state')='DISPATCH_INTENT_RECORDED'
              AND json_extract(x.record,'$.execution_liveness')='POSSIBLY_LIVE'
              AND NOT EXISTS (SELECT 1 FROM afo_private_native_adoption)
            WHEN 13 THEN o.version=f.order_version+1 AND o.state='RUNNING' AND a.state='RUNNING' AND {_value('execution_revision')}=3
              AND c.state='ACKED' AND c.ack_ref='fabro_run:'||{_value('terminal_proof.run_id')}
              AND json_extract(a.record,'$.fabro_run_id')={_value('terminal_proof.run_id')}
              AND json_extract(x.record,'$.identity_state')='CONFIRMED' AND json_extract(x.record,'$.admission_state')='NATIVE_ACCEPTED'
              AND json_extract(x.record,'$.execution_liveness')='LIVE'
              AND json_extract(x.record,'$.native_run_ids')=json_array({_value('terminal_proof.run_id')})
              AND EXISTS (SELECT 1 FROM afo_private_native_adoption adopted JOIN afo_execution_evidence ad
                ON ad.job_id=adopted.job_id AND ad.kind='PRIVATE_PREPARED_NATIVE_ADOPTION'
                WHERE adopted.job_id=f.job_id AND ad.sha256={_value('terminal_proof.adoption_sha256')}
                AND adopted.confirmation_sha256={_value('terminal_proof.confirmation_sha256')}
                AND adopted.run_id={_value('terminal_proof.run_id')} AND adopted.send_fence_sha256=f.sha256
                AND adopted.recorded_at<={_value('ended_cause.observed_at')})
            ELSE 0 END AND {cause_condition})"""


def _receipt_insert(scope, outcome, adopted_fields, unadopted_fields, cause_condition):
    integers = " AND ".join(f"{_typed(field, 'integer')} AND {_value(field)}>0" for field in
                            ("order_version", "lease_epoch", "operations_epoch", "scheduler_epoch", "execution_revision"))
    hashes = " AND ".join(f"{_typed(field, 'text')} AND {_hash(_value(field))}" for field in
                          ("attempt_sha256", "order_sha256", "command_sha256", "execution_sha256", "prior_events_sha256", "cancel_history_sha256"))
    unadopted_hashes = " AND ".join(f"{_typed(field, 'text')} AND {_hash(_value(field))}" for field in
                                   ("envelope_sha256", "claim_sha256", "intent_sha256", "inference_sha256"))
    return f"""
        {_typed('predecessor_version', 'integer')} AND {integers} AND {hashes}
        AND CASE {_value('predecessor_version')}
            WHEN 12 THEN ({_field_keys('NEW.record', unadopted_fields)} AND {_value('schema')}='{UNADOPTED_SCHEMA}' AND {unadopted_hashes}
                AND {_typed('journal_id', 'array')} AND json_array_length({_value('journal_id')})=2
                AND {_typed('journal_id[0]', 'integer')} AND {_value('journal_id[0]')}>=0
                AND {_typed('journal_id[1]', 'integer')} AND {_value('journal_id[1]')}>0)
            WHEN 13 THEN ({_field_keys('NEW.record', adopted_fields)} AND {_value('schema')}='{ADOPTED_SCHEMA}') ELSE 0 END
        AND NEW.job_id={_value('job_id')} AND {_value('disposition')}='BLOCKED' AND {_value('reason')}='{outcome}'
        AND {_typed('cancel_intent_count', 'integer')} AND {_value('cancel_intent_count')} BETWEEN 1 AND 3
        AND {_typed('cancel_result_count', 'integer')} AND {_value('cancel_result_count')} BETWEEN 0 AND {_value('cancel_intent_count')}
        AND (SELECT COUNT(*) FROM afo_private_cancel_intents)={_value('cancel_intent_count')}
        AND (SELECT COUNT(DISTINCT ordinal) FROM afo_private_cancel_intents)={_value('cancel_intent_count')}
        AND (SELECT MIN(ordinal) FROM afo_private_cancel_intents)=1 AND (SELECT MAX(ordinal) FROM afo_private_cancel_intents)={_value('cancel_intent_count')}
        AND (SELECT COUNT(*) FROM afo_private_cancel_results)={_value('cancel_result_count')}
        AND NOT EXISTS (SELECT 1 FROM afo_private_cancel_intents i WHERE NOT COALESCE((i.job_id=NEW.job_id
            AND i.predecessor_version={_value('predecessor_version')} AND i.order_id={_value('order_id')}
            AND i.attempt_id={_value('attempt_id')} AND i.nonce={_value('nonce')} AND i.lease_epoch={_value('lease_epoch')}
            AND i.run_id={_value('terminal_proof.run_id')} AND i.instance_sha256={_value('terminal_proof.instance_sha256')}
            AND i.send_fence_sha256={_value('terminal_proof.send_fence_sha256')} AND i.reserved_at<={_value('settled_at')}
            AND (({_value('predecessor_version')}=13 AND EXISTS (SELECT 1 FROM afo_private_native_adoption a
                    WHERE a.job_id=i.job_id AND a.binding_sha256=i.binding_sha256)) OR (i.binding_sha256={_value('terminal_proof.binding_sha256')}
              AND i.authority_sha256={_value('terminal_proof.launch_authority_sha256')}
              AND i.cre_history_sha256={_value('terminal_proof.cre_history_sha256')}))),0))
        AND NOT EXISTS (SELECT 1 FROM afo_private_cancel_results r WHERE r.recorded_at>{_value('settled_at')})
        AND {_timestamp('settled_at')} AND {_value('ended_cause.observed_at')}<={_value('settled_at')}
        AND {_field_keys(_value('provider'), ('namespace','address','port','ipv6_state','active_sockets','request_rows','generation_holder'))}
        AND {_typed('provider.active_sockets', 'integer')} AND {_value('provider.active_sockets')}=0
        AND {_typed('provider.request_rows', 'integer')} AND {_value('provider.request_rows')}=0
        AND {_typed('provider.generation_holder', 'null')}
        AND NOT EXISTS (SELECT 1 FROM afo_request_ledger)
        AND (SELECT COUNT(*) FROM afo_resource_ownership)=1
        AND (SELECT COUNT(*) FROM afo_lifecycle_events)=CASE {_value('predecessor_version')} WHEN 12 THEN 6 ELSE 8 END
        AND NOT EXISTS (SELECT 1 FROM afo_lifecycle_events WHERE forwarded IS NOT 0)
        AND NOT EXISTS (SELECT 1 FROM afo_execution_evidence WHERE kind IN ('{KIND}', 'NATIVE_TERMINAL','QUIESCENCE',
          'PRIVATE_PREPARED_NATIVE_SETTLEMENT','PRIVATE_PREPARED_UNADOPTED_SETTLEMENT','PRIVATE_PREPARED_PRE_SEND_CLOSURE'))
        AND {_proof()} AND {_original(scope, cause_condition)}"""


def _attachment_insert():
    terminal_fields = ("schema", "settlement_sha256", "job_id", "lease_epoch", "run_id", "native_state", "native_reason", "terminal_proof_sha256")
    quiet_fields = ("schema", "settlement_sha256", "job_id", "lease_epoch", "native_terminal_sha256", "provider", "evidence_ref")
    return _exact(f"""
        NEW.job_id=s.job_id AND {_value('job_id')}=s.job_id AND {_value('lease_epoch')}=s.lease_epoch
        AND {_value('settlement_sha256')}=s.sha256
        AND ((NEW.kind='NATIVE_TERMINAL' AND {_field_keys('NEW.record', terminal_fields)}
            AND {_value('schema')}='forge-c/private-native-terminal/1'
            AND {_value('run_id')}=json_extract(s.terminal_proof,'$.run_id')
            AND {_value('native_state')}=json_extract(s.terminal_proof,'$.native_state')
            AND {_value('native_reason')}=json_extract(s.terminal_proof,'$.native_reason') AND {_hash(_value('terminal_proof_sha256'))})
          OR (NEW.kind='QUIESCENCE' AND {_field_keys('NEW.record', quiet_fields)}
            AND {_value('schema')}='forge-c/private-native-quiescence/1' AND {_value('provider')}=s.provider
            AND {_value('evidence_ref')}='private-native-quiescent:'||s.sha256
            AND EXISTS (SELECT 1 FROM afo_execution_evidence t WHERE t.job_id=s.job_id AND t.kind='NATIVE_TERMINAL'
              AND t.sha256={_value('native_terminal_sha256')} AND json_extract(t.record,'$.settlement_sha256')=s.sha256)))""")


def _projection_guards(outcome, producer):
    terminal_ref = "'private-native-settlement:'||s.sha256"
    quiet_ref = "'private-native-quiescent:'||s.sha256"
    run = "json_extract(s.terminal_proof,'$.run_id')"
    proved = """EXISTS (SELECT 1 FROM afo_execution_evidence t JOIN afo_execution_evidence q ON t.job_id=q.job_id
        WHERE t.job_id=s.job_id AND t.kind='NATIVE_TERMINAL' AND q.kind='QUIESCENCE'
        AND json_extract(t.record,'$.settlement_sha256')=s.sha256 AND json_extract(q.record,'$.settlement_sha256')=s.sha256
        AND json_extract(q.record,'$.native_terminal_sha256')=t.sha256)"""
    held = "EXISTS (SELECT 1 FROM afo_resource_ownership i WHERE i.resource='inference' AND i.holder=s.job_id AND i.epoch=s.lease_epoch)"
    released = "EXISTS (SELECT 1 FROM afo_resource_ownership i WHERE i.resource='inference' AND i.holder IS NULL AND i.epoch=s.lease_epoch+1)"
    confirmed = f"""json_extract(NEW.record,'$.native_run_ids')=json_array({run})
        AND json_extract(NEW.record,'$.identity_state')='CONFIRMED' AND json_extract(NEW.record,'$.execution_liveness')='QUIESCENT'
        AND json_extract(NEW.record,'$.quiescence_evidence_ref')={quiet_ref}
        AND json_extract(NEW.record,'$.last_reconciled_at')=s.settled_at"""
    execution = _exact(f"""
        OLD.job_id=s.job_id AND {_unchanged('rowid','execution_id','job_id','mission_id')}
        AND json_extract(OLD.record,'$.launch_nonce')=s.nonce AND json_extract(OLD.record,'$.lease_epoch')=s.lease_epoch
        AND json_type(OLD.record,'$.revision')='integer' AND json_type(NEW.record,'$.revision')='integer'
        AND json_extract(OLD.record,'$.resource_lease')='HELD' AND json_extract(OLD.record,'$.task_outcome')='ACTIVE'
        AND ((s.predecessor_version=12 AND json_extract(OLD.record,'$.admission_state')='DISPATCH_INTENT_RECORDED')
             OR (s.predecessor_version=13 AND json_extract(OLD.record,'$.admission_state')='NATIVE_ACCEPTED'))
        AND {confirmed} AND {proved}
        AND ((json_extract(OLD.record,'$.revision')=s.execution_revision AND json_extract(NEW.record,'$.revision')=s.execution_revision+1
            AND ((s.predecessor_version=12 AND json_extract(OLD.record,'$.native_run_ids')='[]'
              AND json_extract(OLD.record,'$.identity_state')='UNCONFIRMED' AND json_extract(OLD.record,'$.execution_liveness')='POSSIBLY_LIVE'
              AND {_record_except('revision','native_run_ids','identity_state','execution_liveness','quiescence_evidence_ref','last_reconciled_at')})
              OR (s.predecessor_version=13 AND json_extract(OLD.record,'$.native_run_ids')=json_array({run})
              AND json_extract(OLD.record,'$.identity_state')='CONFIRMED' AND json_extract(OLD.record,'$.execution_liveness')='LIVE'
              AND {_record_except('revision','execution_liveness','quiescence_evidence_ref','last_reconciled_at')})) AND {held})
          OR (json_extract(OLD.record,'$.revision')=s.execution_revision+1 AND json_extract(NEW.record,'$.revision')=s.execution_revision+2
            AND json_extract(NEW.record,'$.resource_lease')='RELEASED' AND json_extract(NEW.record,'$.task_outcome')='BLOCKED'
            AND json_extract(NEW.record,'$.terminal_reason')='{outcome}' AND json_extract(NEW.record,'$.outcome_evidence_ref')={terminal_ref}
            AND {_record_except('revision','resource_lease','task_outcome','terminal_reason','outcome_evidence_ref')} AND {released}))""")
    sql = _allowed("afo_private_execution_settle", "afo_execution_liveness", "UPDATE",
                   f"CASE WHEN json_valid(NEW.record) THEN {execution} ELSE 0 END")
    owner = _exact(f"""
        OLD.resource='inference' AND OLD.holder=s.job_id AND OLD.epoch=s.lease_epoch
        AND {_unchanged('rowid','resource','record')} AND NEW.holder IS NULL AND NEW.epoch=OLD.epoch+1
        AND NOT EXISTS (SELECT 1 FROM afo_request_ledger) AND NOT EXISTS (SELECT 1 FROM afo_resource_ownership WHERE resource='generation')
        AND {proved} AND EXISTS (SELECT 1 FROM afo_execution_liveness x WHERE x.job_id=s.job_id
          AND json_extract(x.record,'$.revision')=s.execution_revision+1
          AND json_extract(x.record,'$.execution_liveness')='QUIESCENT' AND json_extract(x.record,'$.resource_lease')='HELD'
          AND json_extract(x.record,'$.native_run_ids')=json_array({run}) AND json_extract(x.record,'$.identity_state')='CONFIRMED'
          AND json_extract(x.record,'$.quiescence_evidence_ref')={quiet_ref} AND json_extract(x.record,'$.last_reconciled_at')=s.settled_at)""")
    sql += _allowed("afo_private_settlement_owner_update", "afo_resource_ownership", "UPDATE", owner)
    capacity_clear = f"""({released} AND EXISTS (SELECT 1 FROM afo_execution_liveness x WHERE x.job_id=s.job_id
        AND json_extract(x.record,'$.revision')=s.execution_revision+2 AND json_extract(x.record,'$.resource_lease')='RELEASED'))"""
    outbox = _exact(f"""
        s.predecessor_version=12 AND OLD.command_id=s.command_id AND OLD.attempt_id=s.attempt_id AND OLD.order_id=s.order_id
        AND {_unchanged('rowid','command_id','kind','idempotency_key','order_id','attempt_id','fencing_epoch','payload','attempts','created_utc','ack_ref','retry_not_before_epoch')}
        AND OLD.kind='FABRO_LAUNCH' AND OLD.state='IN_FLIGHT' AND NEW.state='QUARANTINED' AND OLD.ack_ref IS NULL AND {capacity_clear}""")
    sql += _allowed("afo_private_outbox_update", "afo_commands_outbox", "UPDATE", outbox)
    unknown_event = "EXISTS (SELECT 1 FROM afo_lifecycle_events WHERE seq=7 AND attempt_id=s.attempt_id AND order_id=s.order_id AND type='afo.attempt_unknown')"
    cancelled_event = """EXISTS (SELECT 1 FROM afo_lifecycle_events WHERE seq=CASE s.predecessor_version WHEN 12 THEN 8 ELSE 9 END
        AND attempt_id=s.attempt_id AND order_id=s.order_id AND type='afo.attempt_cancelled')"""
    attempt = _exact(f"""
        OLD.order_id=s.order_id AND OLD.attempt_id=s.attempt_id
        AND {_unchanged('rowid','attempt_id','order_id','seq','created_utc')} AND OLD.finished_utc IS NULL AND {capacity_clear}
        AND ((s.predecessor_version=12 AND EXISTS (SELECT 1 FROM afo_commands_outbox WHERE command_id=s.command_id AND state='QUARANTINED'))
          OR (s.predecessor_version=13 AND EXISTS (SELECT 1 FROM afo_commands_outbox WHERE command_id=s.command_id AND state='ACKED' AND ack_ref='fabro_run:'||{run})))
        AND ((s.predecessor_version=12 AND OLD.state='DISPATCH_PENDING' AND NEW.state='UNKNOWN' AND NEW.finished_utc IS NULL
          AND json_extract(NEW.record,'$.state')='UNKNOWN' AND {_record_except('state')})
        OR (((s.predecessor_version=12 AND OLD.state='UNKNOWN' AND {unknown_event})
          OR (s.predecessor_version=13 AND OLD.state='RUNNING')) AND NEW.state='CANCELLED' AND NEW.finished_utc=s.settled_at
          AND json_extract(NEW.record,'$.state')='CANCELLED' AND json_extract(NEW.record,'$.finished_utc')=s.settled_at
          AND json_extract(NEW.record,'$.exit_status')='{outcome}'
          AND json_extract(NEW.record,'$.evidence_refs')=json_insert(json_extract(OLD.record,'$.evidence_refs'),'$[#]',{terminal_ref})
          AND {_record_except('state','finished_utc','exit_status','evidence_refs')}))""")
    sql += _allowed("afo_private_attempt_update", "afo_attempts", "UPDATE", f"CASE WHEN json_valid(NEW.record) THEN {attempt} ELSE 0 END")
    order = _exact(f"""
        OLD.order_id=s.order_id AND OLD.version=s.order_version AND NEW.version=s.order_version+1
        AND {_unchanged('rowid','order_id','tenant_scope','request_id','manifest_sha256','input_manifest_ref','envelope','priority','created_utc','created_epoch','admitted_utc','not_before_epoch','defer_count','policy_sha256','authorization_id','fencing_epoch','waiting_since_epoch','launch_scope','launch_envelope_sha256')}
        AND OLD.state=CASE s.predecessor_version WHEN 12 THEN 'ADMITTED' ELSE 'RUNNING' END
        AND NEW.state='BLOCKED' AND NEW.terminal_reason='{outcome}'
        AND EXISTS (SELECT 1 FROM afo_attempts WHERE attempt_id=s.attempt_id AND state='CANCELLED') AND {cancelled_event}""")
    sql += _allowed("afo_private_order_parked_update", "afo_work_orders", "UPDATE", order)

    def payload_hash(state, *, blocked=False):
        payload = {"from": state, "reason": outcome} if blocked else {"from": state}
        return sha256_bytes(canonical_json(payload))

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
        AND json_extract(NEW.record,'$.correlation_id')=s.order_id AND json_extract(NEW.record,'$.schema_version')='1.0'
        AND json_extract(NEW.record,'$.privacy')='INTERNAL' AND json_type(NEW.record,'$.evidence_refs')='array'
        AND json_extract(NEW.record,'$.evidence_refs')='[]' AND json_type(NEW.record,'$.payload')='object'
        AND (SELECT COUNT(*) FROM json_each(NEW.record))=13
        AND ((s.predecessor_version=12 AND NEW.type='afo.attempt_unknown' AND NEW.attempt_id=s.attempt_id
          AND (SELECT COUNT(*) FROM afo_lifecycle_events)=6
          AND EXISTS (SELECT 1 FROM afo_attempts WHERE attempt_id=s.attempt_id AND state='UNKNOWN')
          AND json_extract(NEW.record,'$.payload_sha256')='{payload_hash('DISPATCH_PENDING')}'
          AND json_extract(NEW.record,'$.payload')=json_object('from','DISPATCH_PENDING'))
        OR (NEW.type='afo.attempt_cancelled' AND NEW.attempt_id=s.attempt_id
          AND EXISTS (SELECT 1 FROM afo_attempts WHERE attempt_id=s.attempt_id AND state='CANCELLED')
          AND ((s.predecessor_version=12 AND (SELECT COUNT(*) FROM afo_lifecycle_events)=7 AND {unknown_event}
             AND json_extract(NEW.record,'$.payload_sha256')='{payload_hash('UNKNOWN')}'
             AND json_extract(NEW.record,'$.payload')=json_object('from','UNKNOWN'))
            OR (s.predecessor_version=13 AND (SELECT COUNT(*) FROM afo_lifecycle_events)=8
             AND json_extract(NEW.record,'$.payload_sha256')='{payload_hash('RUNNING')}'
             AND json_extract(NEW.record,'$.payload')=json_object('from','RUNNING'))))
        OR (NEW.type='afo.state_blocked' AND NEW.attempt_id IS NULL AND {cancelled_event}
          AND EXISTS (SELECT 1 FROM afo_work_orders WHERE order_id=s.order_id AND state='BLOCKED')
          AND ((s.predecessor_version=12 AND (SELECT COUNT(*) FROM afo_lifecycle_events)=8
             AND json_extract(NEW.record,'$.payload_sha256')='{payload_hash('ADMITTED', blocked=True)}'
             AND json_extract(NEW.record,'$.payload')=json_object('from','ADMITTED','reason','{outcome}'))
            OR (s.predecessor_version=13 AND (SELECT COUNT(*) FROM afo_lifecycle_events)=9
             AND json_extract(NEW.record,'$.payload_sha256')='{payload_hash('RUNNING', blocked=True)}'
             AND json_extract(NEW.record,'$.payload')=json_object('from','RUNNING','reason','{outcome}')))))""")
    return sql + _allowed("pre_send_lifecycle_insert", "afo_lifecycle_events", "INSERT", f"CASE WHEN json_valid(NEW.record) THEN {event} ELSE 0 END")


def migration(scope, outcome, producer, adopted_fields, unadopted_fields, cause_condition):
    replaced = ("afo_private_settlement_insert", "afo_private_execution_settle", "afo_private_settlement_owner_update",
                "afo_private_outbox_update", "afo_private_attempt_update", "afo_private_order_parked_update",
                "pre_send_lifecycle_insert", "unadopted_schema_final_insert")
    sql = "".join(f"DROP TRIGGER {name};\n" for name in replaced)
    projection = ",".join(f"json_extract(record,'$.{field}') AS {field}" for field in dict.fromkeys((*adopted_fields, *unadopted_fields)))
    sql += (f"CREATE VIEW afo_private_cancel_terminal_settlement AS SELECT {projection},sha256 FROM afo_execution_evidence"
            f" WHERE kind='{KIND}';\n")
    valid = f"""CASE WHEN json_valid(NEW.record) AND length(CAST(NEW.record AS BLOB))<={MAX_BYTES} AND {_hash('NEW.sha256')}
        AND NOT EXISTS (SELECT 1 FROM afo_execution_evidence e WHERE e.rowid=NEW.rowid OR (e.job_id=NEW.job_id AND e.kind=NEW.kind))
        THEN CASE WHEN NEW.kind='{KIND}' THEN ({_receipt_insert(scope,outcome,adopted_fields,unadopted_fields,cause_condition)})
             ELSE {_attachment_insert()} END ELSE 0 END"""
    sql += _allowed("afo_private_settlement_insert", "afo_execution_evidence", "INSERT", valid)
    sql += _projection_guards(outcome, producer)
    sql += _allowed("unadopted_schema_final_insert", "afo_schema_version", "INSERT",
                    "NEW.version=19 AND typeof(NEW.version)='integer' AND (SELECT COUNT(*) FROM afo_schema_version)=18"
                    " AND (SELECT COUNT(DISTINCT version) FROM afo_schema_version)=18"
                    " AND NOT EXISTS (SELECT 1 FROM afo_schema_version WHERE typeof(version)!='integer' OR version NOT BETWEEN 1 AND 18)")
    return sql
