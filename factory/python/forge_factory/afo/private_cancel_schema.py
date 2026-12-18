"""Append-only cancellation evidence in the enrolled private order queue."""

from .private_pre_send_schema import _guard
from .private_unadopted_schema import _allowed, _field_keys, _hash

VERSION = 18
INTENT_PREFIX = "PRIVATE_PREPARED_NATIVE_CANCEL_INTENT:"
RESULT_PREFIX = "PRIVATE_PREPARED_NATIVE_CANCEL_RESULT:"
INTENT_SCHEMA = "forge-c/private-native-cancel-intent/1"
RESULT_SCHEMA = "forge-c/private-native-cancel-result/1"
MAX_BYTES = 32 * 1024
MAX_ORDINAL = 3
ACTIVE_STATES = ("submitted", "pending", "runnable", "starting", "running", "blocked", "paused")
IDENTITY_FIELDS = ("predecessor_version", "order_id", "job_id", "attempt_id", "nonce", "lease_epoch",
                   "send_fence_sha256", "binding_sha256", "authority_sha256", "cre_history_sha256",
                   "instance_sha256", "run_id")
INTENT_FIELDS = ("schema", *IDENTITY_FIELDS, "ordinal", "previous_intent_sha256", "ended_cause",
                 "observed_state", "reserved_at", "next_send_at")
RESULT_FIELDS = ("schema", "job_id", "ordinal", "intent_sha256", "outcome", "http_status", "recorded_at")
HASH_FIELDS = ("send_fence_sha256", "binding_sha256", "authority_sha256", "cre_history_sha256", "instance_sha256")


def _value(field):
    return f"json_extract(NEW.record,'$.{field}')"


def _typed(field, kind):
    return f"json_type(NEW.record,'$.{field}') IS '{kind}'"


def _timestamp(field):
    value = _value(field)
    digit = "[0-9]"
    pattern = f"{digit * 4}-{digit * 2}-{digit * 2}T{digit * 2}:{digit * 2}:{digit * 2}.{digit * 6}+00:00"
    second = f"substr({value},1,19)"
    return (f"{_typed(field, 'text')} AND {value} GLOB '{pattern}' AND "
            f"strftime('%Y-%m-%dT%H:%M:%S',{second}||'+00:00','+0 seconds') IS {second}")


def _original_scope(scope, cause_condition):
    return f"""EXISTS (SELECT 1 FROM afo_private_current_transfer f
        JOIN afo_work_orders o ON o.order_id=f.order_id
        JOIN afo_attempts a ON a.attempt_id=f.attempt_id AND a.order_id=o.order_id
        JOIN afo_commands_outbox c ON c.command_id=f.command_id AND c.attempt_id=a.attempt_id AND c.order_id=o.order_id
        JOIN afo_product_jobs p ON p.job_id=f.job_id
        JOIN afo_execution_liveness x ON x.job_id=p.job_id
        JOIN afo_resource_ownership i ON i.resource='inference' AND i.holder=x.job_id
        WHERE NEW.job_id=f.job_id AND {_value('job_id')}=f.job_id AND {_value('order_id')}=f.order_id
          AND {_value('attempt_id')}=f.attempt_id AND {_value('nonce')}=f.nonce
          AND {_value('lease_epoch')}=f.lease_epoch AND i.epoch=f.lease_epoch
          AND {_value('send_fence_sha256')}=f.sha256 AND c.kind='FABRO_LAUNCH' AND c.attempts=1
          AND o.launch_scope='{scope}' AND o.terminal_reason IS NULL AND a.finished_utc IS NULL
          AND o.fencing_epoch=f.scheduler_epoch AND c.fencing_epoch=f.scheduler_epoch
          AND json_extract(x.record,'$.resource_lease')='HELD'
          AND json_extract(x.record,'$.task_outcome')='ACTIVE'
          AND json_extract(x.record,'$.launch_nonce')=f.nonce
          AND json_extract(x.record,'$.lease_epoch')=f.lease_epoch
          AND CASE {_value('predecessor_version')}
            WHEN 12 THEN o.version=f.order_version AND o.state='ADMITTED' AND a.state='DISPATCH_PENDING'
              AND c.state='IN_FLIGHT' AND c.ack_ref IS NULL
              AND json_extract(x.record,'$.revision')=2
              AND json_extract(x.record,'$.identity_state')='UNCONFIRMED'
              AND json_extract(x.record,'$.admission_state')='DISPATCH_INTENT_RECORDED'
              AND json_extract(x.record,'$.execution_liveness')='POSSIBLY_LIVE'
              AND json_extract(x.record,'$.native_run_ids')='[]'
              AND NOT EXISTS (SELECT 1 FROM afo_private_native_adoption)
            WHEN 13 THEN o.version=f.order_version+1 AND o.state='RUNNING' AND a.state='RUNNING'
              AND c.state='ACKED' AND c.ack_ref='fabro_run:'||{_value('run_id')}
              AND json_extract(a.record,'$.fabro_run_id')={_value('run_id')}
              AND json_extract(x.record,'$.revision')=3
              AND json_extract(x.record,'$.identity_state')='CONFIRMED'
              AND json_extract(x.record,'$.admission_state')='NATIVE_ACCEPTED'
              AND json_extract(x.record,'$.execution_liveness')='LIVE'
              AND json_extract(x.record,'$.native_run_ids')=json_array({_value('run_id')})
              AND EXISTS (SELECT 1 FROM afo_private_native_adoption adopted WHERE adopted.job_id=f.job_id
                AND adopted.run_id={_value('run_id')} AND adopted.send_fence_sha256=f.sha256
                AND adopted.binding_sha256={_value('binding_sha256')})
            ELSE 0 END
          AND {cause_condition})"""


def _intent_insert(scope, cause_condition):
    primitive = " AND ".join(_typed(field, "text") for field in IDENTITY_FIELDS if field not in {"predecessor_version", "lease_epoch"})
    hashes = " AND ".join(_hash(_value(field)) for field in HASH_FIELDS)
    consistent_identity = " AND ".join(f"i.{field} IS {_value(field)}" for field in IDENTITY_FIELDS)
    active = ",".join(f"'{state}'" for state in ACTIVE_STATES)
    ordinal = _value("ordinal")
    return f"""
        {_field_keys('NEW.record', INTENT_FIELDS)} AND {primitive} AND {hashes}
        AND {_value('schema')}='{INTENT_SCHEMA}' AND {_typed('schema', 'text')}
        AND {_typed('predecessor_version', 'integer')} AND {_value('predecessor_version')} IN (12,13)
        AND {_typed('lease_epoch', 'integer')} AND {_value('lease_epoch')}>0
        AND {_typed('ordinal', 'integer')} AND {ordinal} BETWEEN 1 AND {MAX_ORDINAL}
        AND NEW.kind='{INTENT_PREFIX}'||{ordinal}
        AND length({_value('run_id')}) BETWEEN 1 AND 128 AND {_value('run_id')} NOT GLOB '*[^A-Za-z0-9_-]*'
        AND {_typed('observed_state', 'text')} AND {_value('observed_state')} IN ({active})
        AND {_timestamp('reserved_at')} AND {_timestamp('next_send_at')}
        AND {_value('ended_cause.observed_at')}<={_value('reserved_at')}
        AND {_value('next_send_at')}=strftime('%Y-%m-%dT%H:%M:%S',substr({_value('reserved_at')},1,19)||'+00:00',
            CASE {ordinal} WHEN 1 THEN '+15 seconds' WHEN 2 THEN '+30 seconds' WHEN 3 THEN '+60 seconds' END)
            ||substr({_value('reserved_at')},20)
        AND (SELECT COUNT(*) FROM afo_private_cancel_intents)={ordinal}-1
        AND NOT EXISTS (SELECT 1 FROM afo_private_cancel_intents i WHERE NOT COALESCE(({consistent_identity}),0))
        AND NOT EXISTS (SELECT 1 FROM afo_private_cancel_results r WHERE r.http_status=202)
        AND ({ordinal}=1 AND {_typed('previous_intent_sha256', 'null')}
          OR {ordinal}>1 AND {_typed('previous_intent_sha256', 'text')} AND {_hash(_value('previous_intent_sha256'))}
          AND EXISTS (SELECT 1 FROM afo_private_cancel_intents i WHERE i.ordinal={ordinal}-1
            AND i.sha256={_value('previous_intent_sha256')} AND i.next_send_at<={_value('reserved_at')})
          AND NOT EXISTS (SELECT 1 FROM afo_private_cancel_results r WHERE r.recorded_at>{_value('reserved_at')}))
        AND {_original_scope(scope, cause_condition)}"""


def _result_insert():
    ordinal = _value("ordinal")
    return f"""
        {_field_keys('NEW.record', RESULT_FIELDS)} AND {_typed('schema', 'text')} AND {_value('schema')}='{RESULT_SCHEMA}'
        AND {_typed('job_id', 'text')} AND {_value('job_id')}=NEW.job_id
        AND {_typed('ordinal', 'integer')} AND {ordinal} BETWEEN 1 AND {MAX_ORDINAL}
        AND NEW.kind='{RESULT_PREFIX}'||{ordinal}
        AND {_typed('intent_sha256', 'text')} AND {_hash(_value('intent_sha256'))}
        AND {_typed('outcome', 'text')} AND {_timestamp('recorded_at')}
        AND (({_value('outcome')}='HTTP_RESPONSE' AND {_typed('http_status', 'integer')}
              AND {_value('http_status')} BETWEEN 100 AND 599)
          OR ({_value('outcome')}='TRANSPORT_UNKNOWN' AND {_typed('http_status', 'null')}))
        AND EXISTS (SELECT 1 FROM afo_private_cancel_intents i WHERE i.job_id=NEW.job_id AND i.ordinal={ordinal}
          AND i.ordinal=(SELECT MAX(ordinal) FROM afo_private_cancel_intents)
          AND i.sha256={_value('intent_sha256')} AND i.reserved_at<={_value('recorded_at')})"""


def migration(scope, cause_condition):
    replaced = {"afo_private_settlement_insert": ("afo_execution_evidence", "INSERT"),
                "afo_private_execution_settle": ("afo_execution_liveness", "UPDATE"),
                "afo_private_settlement_owner_update": ("afo_resource_ownership", "UPDATE"),
                "afo_private_outbox_update": ("afo_commands_outbox", "UPDATE"),
                "afo_private_attempt_update": ("afo_attempts", "UPDATE"),
                "afo_private_order_parked_update": ("afo_work_orders", "UPDATE"),
                "pre_send_lifecycle_insert": ("afo_lifecycle_events", "INSERT")}
    sql = "".join(f"DROP TRIGGER {name};\n" for name in replaced)
    sql += "DROP TRIGGER unadopted_schema_final_insert;\n"
    for name, prefix, fields in (("intents", INTENT_PREFIX, INTENT_FIELDS), ("results", RESULT_PREFIX, RESULT_FIELDS)):
        projection = ",".join(f"json_extract(record,'$.{field}') AS {field}" for field in fields)
        sql += (f"CREATE VIEW afo_private_cancel_{name} AS SELECT {projection},sha256 FROM afo_execution_evidence"
                f" WHERE kind GLOB '{prefix}*';\n")
    insert = f"""CASE WHEN json_valid(NEW.record) AND length(CAST(NEW.record AS BLOB))<={MAX_BYTES}
        AND {_hash('NEW.sha256')}
        AND NOT EXISTS (SELECT 1 FROM afo_execution_evidence e WHERE e.rowid=NEW.rowid
          OR (e.job_id=NEW.job_id AND e.kind=NEW.kind))
        AND NOT EXISTS (SELECT 1 FROM afo_request_ledger)
        AND (SELECT COUNT(*) FROM afo_resource_ownership)=1
        AND NOT EXISTS (SELECT 1 FROM afo_resource_ownership WHERE resource='generation') THEN
        CASE WHEN NEW.kind GLOB '{INTENT_PREFIX}*' THEN ({_intent_insert(scope, cause_condition)})
             WHEN NEW.kind GLOB '{RESULT_PREFIX}*' THEN ({_result_insert()}) ELSE 0 END ELSE 0 END"""
    sql += _allowed("afo_private_settlement_insert", "afo_execution_evidence", "INSERT", insert)
    for name, (table, action) in replaced.items():
        if name != "afo_private_settlement_insert":
            sql += _guard(name, table, action, "1")
    sql += _allowed("unadopted_schema_final_insert", "afo_schema_version", "INSERT",
                    "NEW.version=18 AND typeof(NEW.version)='integer' AND (SELECT COUNT(*) FROM afo_schema_version)=17"
                    " AND (SELECT COUNT(DISTINCT version) FROM afo_schema_version)=17"
                    " AND NOT EXISTS (SELECT 1 FROM afo_schema_version WHERE typeof(version)!='integer' OR version NOT BETWEEN 1 AND 17)")
    return sql
