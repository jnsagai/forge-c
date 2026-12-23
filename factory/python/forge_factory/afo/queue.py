"""AFO M2 (T016-T019, T022, T025; AFO-FR-017..023, 036) - the Conductor's durable store.

$FORGE_STATE_DIR/conductor/conductor.sqlite3, SQLite WAL + synchronous=FULL + busy timeout, versioned additive
migrations. Authority for AFO queue state only: 002 incidents and 004 CRE records are referenced by id, never
mirrored.
  * Orders: id = afo-<sha256(tenant|request)>; immutable request/manifest hash; same request + same hash returns the
    same order (idempotent submit), a different hash is a CONFLICT (409). Initial state QUEUED after intake checks.
  * Transitions: only the edges of contracts/queue-fsm.yaml, compare-and-swap on `version`; a denied transition is
    an audited `transition_denied` event; a repeated transition to the current state is a no-op.
  * Leases: BEGIN IMMEDIATE compare-and-swap, monotonically increasing fencing epoch on takeover; commands carry the
    epoch and are refused when it is stale.
  * Outbox: commands unique by (kind, idempotency_key) - enqueue is idempotent; external delivery is at-least-once,
    state PENDING until an authoritative acknowledgement (never claimed exactly-once).
  * Events: append-only, event_id derived from content, INSERT OR IGNORE (replay-safe); forwarded once to the
    002 event ledger, channel `workflow`, correlated by order id (`forward_events`).
"""

from __future__ import annotations

import errno
import hashlib
import os
import json
import re
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path

from ..common import canonical_json, sha256_bytes, state_dir, utc_now
from . import contracts, private_cancel_schema, private_cancel_terminal_schema, private_pre_send_schema, private_unadopted_schema
from .durable import MIGRATION as DURABLE_MIGRATION

PRIORITY = {"LOW": 0, "NORMAL": 1, "HIGH": 2}
ACTIVE_STATES = ("ADMITTED", "RUNNING", "WAITING_RECOVERY", "VALIDATING")
PRIVATE_INTAKE_SCOPE = "SWE3_INTAKE_NO_INFERENCE"
PRIVATE_PREPARED_MANIFEST_V1 = "forge-c/private-prepared-launch/1"
PRIVATE_PREPARED_MANIFEST_V2 = "forge-c/private-prepared-launch/2"
PRIVATE_INTAKE_OWNER = "private_prepared_store"
PRIVATE_QUEUE_FILENAME = "private-prepared.sqlite3"
PRIVATE_QUEUE_XATTR = "user.forge.private_prepared_queue"
PRIVATE_CLAIM_KIND = "PRIVATE_PREPARED_CLAIM"
PRIVATE_DISPATCH_INTENT_KIND = "PRIVATE_PREPARED_DISPATCH_INTENT"
PRIVATE_SEND_FENCE_PREFIX = "PRIVATE_PREPARED_SEND_FENCE:"
PRIVATE_SEND_FENCE_VERSION = 12
PRIVATE_PRE_SEND_PREDECESSORS = (10, 11, PRIVATE_SEND_FENCE_VERSION)
_PRE_SEND_MIGRATION = object()
_UNADOPTED_MIGRATION = object()
_CANCEL_MIGRATION = object()
_CANCEL_TERMINAL_MIGRATION = object()
PRIVATE_ADOPTION_VERSION = 13
PRIVATE_ADOPTION_KIND = "PRIVATE_PREPARED_NATIVE_ADOPTION"
PRIVATE_ADOPTION_FIELDS = (
    "schema", "order_id", "attempt_id", "command_id", "job_id", "nonce", "operations_epoch", "scheduler_epoch",
    "lease_epoch", "order_version", "execution_revision", "source_revision", "run_id", "binding_sha256",
    "confirmation_sha256", "send_fence_sha256", "attempt_sha256", "order_sha256", "command_sha256",
    "prior_events_sha256", "recorded_at",
)
PRIVATE_SETTLEMENT_VERSION = 14
PRIVATE_SETTLEMENT_KIND = "PRIVATE_PREPARED_NATIVE_SETTLEMENT"
PRIVATE_SETTLEMENT_SCHEMA = "forge-c/private-prepared-native-settlement/1"
PRIVATE_SETTLEMENT_FIELDS = (
    "schema", "terminal_proof", "job_id", "order_id", "attempt_id", "command_id", "mission_id", "nonce",
    "operations_epoch", "scheduler_epoch", "lease_epoch", "order_version", "execution_revision", "inference",
    "provider", "attempt_sha256", "order_sha256", "command_sha256", "execution_sha256", "prior_events_sha256",
    "disposition", "reason", "settled_at",
)
PRIVATE_ENDED_SETTLEMENT_VERSION = 15
PRIVATE_ENDED_SETTLEMENT_SCHEMA = "forge-c/private-prepared-native-settlement/2"
PRIVATE_ENDED_SETTLEMENT_FIELDS = (*PRIVATE_SETTLEMENT_FIELDS, "ended_cause")
PRIVATE_UNADOPTED_SETTLEMENT_VERSION = private_unadopted_schema.VERSION
PRIVATE_CANCEL_VERSION = private_cancel_schema.VERSION
PRIVATE_UNADOPTED_SETTLEMENT_FIELDS = (*PRIVATE_ENDED_SETTLEMENT_FIELDS, "predecessor_version", "envelope_sha256",
                                       "journal_id", "claim_sha256", "intent_sha256", "inference_sha256")
PRIVATE_CANCEL_TERMINAL_VERSION = private_cancel_terminal_schema.VERSION
PRIVATE_CANCEL_ADOPTED_FIELDS = (*PRIVATE_ENDED_SETTLEMENT_FIELDS, "predecessor_version", *private_cancel_terminal_schema.HISTORY_FIELDS)
PRIVATE_CANCEL_UNADOPTED_FIELDS = (*PRIVATE_UNADOPTED_SETTLEMENT_FIELDS, *private_cancel_terminal_schema.HISTORY_FIELDS)
PRIVATE_ENDED_OUTCOME = "PRIVATE_LAUNCH_AUTHORITY_ENDED"
PRIVATE_INTAKE_OUTCOME = "QUALIFICATION_ONLY_NO_PRODUCT_ACCEPTANCE"
CONDUCTOR_EVENT_PRODUCER = "afo-conductor"
PRIVATE_SCHEDULER_SCOPE = "private-prepared-scheduler"
MIGRATIONS = [
    # v1 - AFO-T016
    """
    CREATE TABLE afo_work_orders (
      order_id TEXT PRIMARY KEY, tenant_scope TEXT NOT NULL, request_id TEXT NOT NULL, manifest_sha256 TEXT NOT NULL,
      input_manifest_ref TEXT NOT NULL, envelope TEXT NOT NULL, priority TEXT NOT NULL, state TEXT NOT NULL,
      version INTEGER NOT NULL DEFAULT 1, created_utc TEXT NOT NULL, created_epoch REAL NOT NULL,
      admitted_utc TEXT, not_before_epoch REAL NOT NULL DEFAULT 0, defer_count INTEGER NOT NULL DEFAULT 0,
      policy_sha256 TEXT, authorization_id TEXT, fencing_epoch INTEGER, terminal_reason TEXT,
      UNIQUE (tenant_scope, request_id));
    CREATE TABLE afo_attempts (
      attempt_id TEXT PRIMARY KEY, order_id TEXT NOT NULL REFERENCES afo_work_orders(order_id), seq INTEGER NOT NULL,
      state TEXT NOT NULL, record TEXT NOT NULL, created_utc TEXT NOT NULL, finished_utc TEXT,
      UNIQUE (order_id, seq));
    CREATE TABLE afo_leases (scope TEXT PRIMARY KEY, owner_id TEXT NOT NULL, epoch INTEGER NOT NULL,
      expires_epoch REAL NOT NULL, heartbeat_epoch REAL NOT NULL);
    CREATE TABLE afo_commands_outbox (
      command_id TEXT PRIMARY KEY, kind TEXT NOT NULL, idempotency_key TEXT NOT NULL, order_id TEXT NOT NULL,
      attempt_id TEXT, fencing_epoch INTEGER NOT NULL, payload TEXT NOT NULL, state TEXT NOT NULL,
      created_utc TEXT NOT NULL, ack_ref TEXT, attempts INTEGER NOT NULL DEFAULT 0, retry_not_before_epoch REAL,
      UNIQUE (kind, idempotency_key));
    CREATE TABLE afo_lifecycle_events (
      seq INTEGER PRIMARY KEY AUTOINCREMENT, event_id TEXT UNIQUE NOT NULL, occurred_utc TEXT NOT NULL,
      type TEXT NOT NULL, order_id TEXT NOT NULL, attempt_id TEXT, record TEXT NOT NULL, forwarded INTEGER NOT NULL DEFAULT 0);
    CREATE TABLE afo_control (key TEXT PRIMARY KEY, value TEXT NOT NULL, updated_utc TEXT NOT NULL, actor TEXT NOT NULL);
    CREATE TABLE afo_operator_actions (
      seq INTEGER PRIMARY KEY AUTOINCREMENT, action TEXT NOT NULL, actor TEXT NOT NULL, reason TEXT NOT NULL,
      utc TEXT NOT NULL);
    """,
    # v2 - AFO-T030: immutable accepted-phase checkpoints with their upstream dependency hashes
    """
    CREATE TABLE afo_checkpoints (
      checkpoint_id TEXT PRIMARY KEY, order_id TEXT NOT NULL, attempt_id TEXT NOT NULL, phase TEXT NOT NULL,
      baseline_hash TEXT NOT NULL, upstream TEXT NOT NULL, inspection_ref TEXT NOT NULL, frozen_utc TEXT NOT NULL,
      recorded_utc TEXT NOT NULL, UNIQUE (attempt_id, phase, baseline_hash));
    """,
    # v3 - AFO-T048/T051: append-only Factory Maintainer proposal records (the database refuses UPDATE/DELETE) and
    # the moment an order started waiting for an external factory change (bounded TTL)
    """
    CREATE TABLE afo_maintainer_proposals (
      seq INTEGER PRIMARY KEY AUTOINCREMENT, proposal_id TEXT NOT NULL, order_id TEXT, status TEXT NOT NULL,
      record TEXT NOT NULL, record_sha256 TEXT NOT NULL, recorded_utc TEXT NOT NULL);
    CREATE TRIGGER afo_proposals_no_update BEFORE UPDATE ON afo_maintainer_proposals
      BEGIN SELECT RAISE(ABORT, 'APPEND_ONLY'); END;
    CREATE TRIGGER afo_proposals_no_delete BEFORE DELETE ON afo_maintainer_proposals
      BEGIN SELECT RAISE(ABORT, 'APPEND_ONLY'); END;
    ALTER TABLE afo_work_orders ADD COLUMN waiting_since_epoch REAL;
    """,
    # v4 - AFO-T054/T055: one immutable dead-letter case per (order, reason) and a deduplicated notification outbox
    """
    CREATE TABLE afo_dead_letters (
      case_id TEXT PRIMARY KEY, order_id TEXT NOT NULL, attempt_id TEXT, reason_code TEXT NOT NULL,
      record TEXT NOT NULL, record_sha256 TEXT NOT NULL, state TEXT NOT NULL, recorded_utc TEXT NOT NULL,
      UNIQUE (order_id, reason_code));
    CREATE TRIGGER afo_dlq_immutable BEFORE UPDATE OF case_id, order_id, attempt_id, reason_code, record, record_sha256,
      recorded_utc ON afo_dead_letters BEGIN SELECT RAISE(ABORT, 'IMMUTABLE_DEAD_LETTER'); END;
    CREATE TRIGGER afo_dlq_no_delete BEFORE DELETE ON afo_dead_letters
      BEGIN SELECT RAISE(ABORT, 'IMMUTABLE_DEAD_LETTER'); END;
    CREATE TABLE afo_notifications (
      notification_id TEXT PRIMARY KEY, dedupe_key TEXT UNIQUE NOT NULL, delivery_state TEXT NOT NULL,
      channel TEXT NOT NULL, severity TEXT NOT NULL, first_utc TEXT NOT NULL, last_utc TEXT NOT NULL,
      count INTEGER NOT NULL, payload TEXT NOT NULL, attempts INTEGER NOT NULL DEFAULT 0,
      next_epoch REAL NOT NULL DEFAULT 0, delivered_utc TEXT);
    """,
]
MIGRATIONS.append(DURABLE_MIGRATION)
MIGRATIONS.append("CREATE TABLE afo_product_jobs (job_id TEXT PRIMARY KEY,record TEXT NOT NULL);")
MIGRATIONS.append(
    "CREATE TABLE afo_mission_counters "
    "(event_id TEXT PRIMARY KEY,mission_id TEXT NOT NULL,job_id TEXT NOT NULL,kind TEXT NOT NULL);"
)
MIGRATIONS.append(
    "CREATE TABLE afo_execution_evidence "
    "(job_id TEXT NOT NULL,kind TEXT NOT NULL,record TEXT NOT NULL,sha256 TEXT NOT NULL,PRIMARY KEY(job_id,kind));"
)

# DISPATCH_PENDING/UNKNOWN -> PREPARED only when reconciliation PROVES the launch never reached Fabro (ADR-AFO-002)
ATTEMPT_EDGES = {
    "PREPARED": {"DISPATCH_PENDING", "CANCELLED"},
    "DISPATCH_PENDING": {"RUNNING", "UNKNOWN", "FAILED", "PREPARED"},
    "RUNNING": {"SUCCEEDED", "FAILED", "CANCELLED", "UNKNOWN"},
    "UNKNOWN": {"RUNNING", "SUCCEEDED", "FAILED", "CANCELLED", "PREPARED"},
}

# Local-agent storage was historically created lazily by prepare()/records().
# Continuous disabled/empty-queue supervision must be able to capture outcomes
# before any model job has ever been prepared. Preserve all legacy rows in place.
MIGRATIONS.append("""CREATE TABLE IF NOT EXISTS afo_local_agent_jobs (
 job_id TEXT PRIMARY KEY, order_id TEXT NOT NULL, attempt_id TEXT NOT NULL, role TEXT NOT NULL,
 state TEXT NOT NULL, record TEXT NOT NULL, UNIQUE(attempt_id, role));""")

# Every ordinary store stops here, at the version main and production use, so old and new code can share it.
# The two private migrations below are numbered 10 and 11 but belong only to the private prepared queue
# (PRIVATE_QUEUE_FILENAME), which opts in through Store._migrate(through=...). An ordinary open never applies them.
# A later ordinary migration therefore needs its own numbering decision: 10 to 19 are taken by private stores.
ORDINARY_SCHEMA_VERSION = len(MIGRATIONS)
PRIVATE_MIGRATIONS = [f"""
    ALTER TABLE afo_work_orders ADD COLUMN launch_scope TEXT
      CHECK(launch_scope IS NULL OR launch_scope='{PRIVATE_INTAKE_SCOPE}');
    ALTER TABLE afo_work_orders ADD COLUMN launch_envelope_sha256 TEXT
      CHECK((launch_scope IS NULL AND launch_envelope_sha256 IS NULL) OR
        (launch_scope IS NOT NULL AND launch_envelope_sha256 IS NOT NULL AND
         length(launch_envelope_sha256)=64 AND launch_envelope_sha256 NOT GLOB '*[^0-9a-f]*'));
    CREATE TRIGGER afo_private_order_identity BEFORE UPDATE ON afo_work_orders
      WHEN NEW.launch_scope IS NOT OLD.launch_scope OR NEW.launch_envelope_sha256 IS NOT OLD.launch_envelope_sha256
        OR (OLD.launch_scope IS NOT NULL AND (NEW.envelope IS NOT OLD.envelope
            OR NEW.manifest_sha256 IS NOT OLD.manifest_sha256 OR NEW.input_manifest_ref IS NOT OLD.input_manifest_ref))
      BEGIN SELECT RAISE(ABORT, 'PRIVATE_INTAKE_IDENTITY_IMMUTABLE'); END;
    CREATE TRIGGER afo_private_store_owner_update BEFORE UPDATE ON afo_control
      WHEN OLD.key='{PRIVATE_INTAKE_OWNER}' OR NEW.key='{PRIVATE_INTAKE_OWNER}'
      BEGIN SELECT RAISE(ABORT, 'PRIVATE_INTAKE_IDENTITY_IMMUTABLE'); END;
    CREATE TRIGGER afo_private_store_owner_insert BEFORE INSERT ON afo_control
      WHEN NEW.key='{PRIVATE_INTAKE_OWNER}' AND
        (EXISTS (SELECT 1 FROM afo_control WHERE key='{PRIVATE_INTAKE_OWNER}') OR
         EXISTS (SELECT 1 FROM afo_work_orders))
      BEGIN SELECT RAISE(ABORT, 'PRIVATE_INTAKE_IDENTITY_IMMUTABLE'); END;
    CREATE TRIGGER afo_private_store_owner_delete BEFORE DELETE ON afo_control
      WHEN OLD.key='{PRIVATE_INTAKE_OWNER}'
      BEGIN SELECT RAISE(ABORT, 'PRIVATE_INTAKE_IDENTITY_IMMUTABLE'); END;
    CREATE TRIGGER afo_private_store_insert BEFORE INSERT ON afo_work_orders
      WHEN NEW.launch_scope IS NULL AND EXISTS (SELECT 1 FROM afo_control WHERE key='{PRIVATE_INTAKE_OWNER}')
      BEGIN SELECT RAISE(ABORT, 'PRIVATE_PREPARED_ROUTE_REQUIRED'); END;
    CREATE TRIGGER afo_private_order_parked_insert BEFORE INSERT ON afo_work_orders
      WHEN NEW.launch_scope IS NOT NULL AND NEW.state NOT IN ('SUBMITTED','QUEUED','PAUSED','BLOCKED')
      BEGIN SELECT RAISE(ABORT, 'PRIVATE_PREPARED_ROUTE_FENCED'); END;
    CREATE TRIGGER afo_private_order_parked_update BEFORE UPDATE OF state ON afo_work_orders
      WHEN OLD.launch_scope IS NOT NULL AND NEW.state NOT IN ('SUBMITTED','QUEUED','PAUSED','BLOCKED')
      BEGIN SELECT RAISE(ABORT, 'PRIVATE_PREPARED_ROUTE_FENCED'); END;
    CREATE TRIGGER afo_private_attempt_parked BEFORE INSERT ON afo_attempts
      WHEN EXISTS (SELECT 1 FROM afo_work_orders WHERE order_id=NEW.order_id AND launch_scope IS NOT NULL)
      BEGIN SELECT RAISE(ABORT, 'PRIVATE_PREPARED_ROUTE_FENCED'); END;
    CREATE TRIGGER afo_private_outbox_parked BEFORE INSERT ON afo_commands_outbox
      WHEN EXISTS (SELECT 1 FROM afo_work_orders WHERE order_id=NEW.order_id AND launch_scope IS NOT NULL)
      BEGIN SELECT RAISE(ABORT, 'PRIVATE_PREPARED_ROUTE_FENCED'); END;
"""]


def _prepared_claim_migration(*, extend_fence=False) -> str:
    """Freeze the first private claim while leaving ordinary lifecycle routes alone."""
    def marked(row):
        return f"EXISTS (SELECT 1 FROM afo_work_orders o WHERE o.order_id={row}.order_id AND o.launch_scope IS NOT NULL)"

    def unchanged(*columns):
        return " AND ".join(f"NEW.{column} IS OLD.{column}" for column in columns)

    def has_claim(predicate):
        return f"EXISTS (SELECT 1 FROM afo_private_claims p WHERE {predicate})"

    def guard(name, table, action, when):
        return (f"CREATE TRIGGER {name} BEFORE {action} ON {table} WHEN {when}\n"
                "BEGIN SELECT RAISE(ABORT, 'PRIVATE_PREPARED_ROUTE_FENCED'); END;\n")

    projection = {
        "order_id": "order_id", "order_version": "admitted_order_version", "attempt_id": "attempt_id",
        "command_id": "command_id", "scheduler_epoch": "scheduler_epoch", "nonce": "nonce", "work_order": "work_order",
        "dispatch_epoch": "dispatch_epoch", "operations_epoch": "operations_epoch", "mission_id": "mission_id",
        "grant_id": "product_grant", "policy_sha": "product_policy_sha256",
    }
    projected_fields = ", ".join(f"json_extract(record, '$.{key}') AS {column}"
                                 for column, key in projection.items())
    schema = f"""
    DROP TRIGGER afo_private_order_parked_update;
    DROP TRIGGER afo_private_attempt_parked;
    DROP TRIGGER afo_private_outbox_parked;
    CREATE VIEW afo_private_claims AS
        SELECT record, sha256, {projected_fields}
        FROM afo_execution_evidence WHERE kind='{PRIVATE_CLAIM_KIND}';
    """
    owner = f"EXISTS (SELECT 1 FROM afo_control WHERE key='{PRIVATE_INTAKE_OWNER}')"
    owner_destination = f"EXISTS (SELECT 1 FROM afo_control WHERE key='{PRIVATE_INTAKE_OWNER}' AND rowid=NEW.rowid)"
    schema += guard("afo_private_store_row_insert", "afo_control", "INSERT", owner_destination)
    schema += guard("afo_private_store_row_update", "afo_control", "UPDATE", owner_destination)
    private_insert = f"""{owner} AND EXISTS (SELECT 1 FROM afo_work_orders)
        OR EXISTS (SELECT 1 FROM afo_work_orders o WHERE o.launch_scope IS NOT NULL AND
                   (o.rowid=NEW.rowid OR o.order_id=NEW.order_id OR (o.tenant_scope=NEW.tenant_scope AND o.request_id=NEW.request_id)))"""
    schema += guard("afo_private_order_unique", "afo_work_orders", "INSERT", private_insert)
    schema += guard("afo_private_order_delete", "afo_work_orders", "DELETE", "OLD.launch_scope IS NOT NULL")

    order_identity = unchanged("rowid", "order_id", "tenant_scope", "request_id", "manifest_sha256", "input_manifest_ref",
                               "envelope", "launch_scope", "launch_envelope_sha256", "created_utc", "created_epoch")
    order_other = unchanged("priority", "not_before_epoch", "defer_count", "terminal_reason", "waiting_since_epoch")
    order_claim = has_claim("""p.order_id=OLD.order_id AND NEW.version=p.order_version
        AND NEW.fencing_epoch=p.scheduler_epoch AND NEW.authorization_id=p.grant_id AND NEW.policy_sha256=p.policy_sha
        AND OLD.version+1=p.order_version""")
    order_transfer = ""
    if extend_fence:
        order_transfer = f"""
              OR (OLD.state='ADMITTED' AND NEW.state='ADMITTED' AND {order_other}
                  AND {unchanged('admitted_utc', 'policy_sha256', 'authorization_id')}
                  AND EXISTS (SELECT 1 FROM afo_private_current_transfer f
                    JOIN afo_commands_outbox command ON command.command_id=f.command_id
                    WHERE f.order_id=OLD.order_id AND f.previous_order_version=OLD.version
                      AND f.order_version=NEW.version AND f.previous_scheduler_epoch=OLD.fencing_epoch
                      AND f.scheduler_epoch=NEW.fencing_epoch AND command.fencing_epoch=OLD.fencing_epoch))"""
    order_update = f"""
        (OLD.launch_scope IS NOT NULL AND NOT ({order_identity}
            AND ((NEW.state IN ('SUBMITTED','QUEUED','PAUSED','BLOCKED')
                AND NOT {has_claim('p.order_id=OLD.order_id')})
              OR (OLD.state='QUEUED' AND NEW.state='ADMITTED' AND NEW.admitted_utc IS NOT NULL
                  AND {order_other} AND {order_claim}){order_transfer})))
        OR (OLD.launch_scope IS NULL AND EXISTS (SELECT 1 FROM afo_work_orders o WHERE o.launch_scope IS NOT NULL
            AND (o.rowid=NEW.rowid OR o.order_id=NEW.order_id OR (o.tenant_scope=NEW.tenant_scope AND o.request_id=NEW.request_id))))
    """
    schema += guard("afo_private_order_parked_update", "afo_work_orders", "UPDATE", order_update)

    new_order = "json_extract(NEW.record,'$.order_id')"
    new_mission = "json_extract(NEW.record,'$.mission_id')"
    exact_evidence = f"""
      EXISTS (SELECT 1 FROM afo_work_orders o JOIN afo_mission_orders link ON link.order_id=o.order_id
        JOIN afo_missions m ON m.mission_id=link.mission_id
        JOIN afo_leases lease ON lease.scope='{PRIVATE_SCHEDULER_SCOPE}'
        WHERE o.order_id={new_order} AND NEW.job_id='order:'||o.order_id
          AND o.launch_scope='{PRIVATE_INTAKE_SCOPE}' AND o.state='QUEUED'
          AND EXISTS (SELECT 1 FROM afo_control owner WHERE owner.key='{PRIVATE_INTAKE_OWNER}'
                      AND json_extract(owner.value,'$.order_id')=o.order_id
                      AND json_extract(owner.value,'$.envelope_sha256')=o.launch_envelope_sha256)
          AND json_extract(NEW.record,'$.schema')='forge-c/private-prepared-claim/1'
          AND json_extract(NEW.record,'$.launch_scope')=o.launch_scope
          AND json_extract(NEW.record,'$.manifest_sha256')=o.manifest_sha256
          AND json_extract(NEW.record,'$.envelope_sha256')=o.launch_envelope_sha256
          AND json_extract(NEW.record,'$.admitted_order_version')=o.version+1
          AND json_extract(NEW.record,'$.attempt_id')=o.order_id||'-a1'
          AND m.mission_id={new_mission} AND m.lineage=m.mission_id
          AND json_extract(m.record,'$.authorization_ref')=json_extract(NEW.record,'$.product_grant')
          AND (SELECT COUNT(*) FROM afo_mission_orders WHERE mission_id=m.mission_id)=1
          AND json_extract(NEW.record,'$.scheduler_epoch')=lease.epoch
          AND json_extract(NEW.record,'$.scheduler_owner')=lease.owner_id
          AND json_extract(NEW.record,'$.scheduler_heartbeat_epoch')=lease.heartbeat_epoch
          AND json_extract(NEW.record,'$.scheduler_expires_epoch')=lease.expires_epoch
          AND o.not_before_epoch<=lease.heartbeat_epoch)
    """
    evidence_row = (f"EXISTS (SELECT 1 FROM afo_execution_evidence e "
                    f"WHERE e.rowid=NEW.rowid AND e.kind='{PRIVATE_CLAIM_KIND}')")
    evidence_insert = f"""{evidence_row} OR (NEW.kind='{PRIVATE_CLAIM_KIND}' AND
        (EXISTS (SELECT 1 FROM afo_execution_evidence e WHERE e.kind=NEW.kind AND e.job_id=NEW.job_id)
          OR NOT {exact_evidence}))"""
    schema += guard("afo_private_claim_insert", "afo_execution_evidence", "INSERT", evidence_insert)
    schema += guard("afo_private_claim_update", "afo_execution_evidence", "UPDATE",
                    f"OLD.kind='{PRIVATE_CLAIM_KIND}' OR NEW.kind='{PRIVATE_CLAIM_KIND}' OR {evidence_row}")
    schema += guard("afo_private_claim_delete", "afo_execution_evidence", "DELETE", f"OLD.kind='{PRIVATE_CLAIM_KIND}'")

    for table, field in (("afo_missions", "mission_id"), ("afo_mission_orders", "order_id")):
        def frozen(row):
            second = "lineage" if field == "mission_id" else "mission_id"
            return has_claim(f"p.{field}={row}.{field} OR p.mission_id={row}.{second}")

        destination = (f"{frozen('NEW')} OR EXISTS (SELECT 1 FROM {table} existing "
                       f"WHERE existing.rowid=NEW.rowid AND {frozen('existing')})")
        for action, condition in (("INSERT", destination), ("DELETE", frozen("OLD")),
                                  ("UPDATE", f"{frozen('OLD')} OR {destination}")):
            schema += guard(f"{table}_private_{action.lower()}", table, action, condition)

    attempt_identity = """p.order_id=NEW.order_id AND p.attempt_id=NEW.attempt_id
        AND NEW.seq=1 AND NEW.finished_utc IS NULL
        AND json_extract(NEW.record,'$.order_id')=NEW.order_id
        AND json_extract(NEW.record,'$.attempt_id')=NEW.attempt_id
        AND json_extract(NEW.record,'$.attempt_seq')=NEW.seq
        AND json_extract(NEW.record,'$.state')=NEW.state
        AND json_extract(NEW.record,'$.created_utc')=NEW.created_utc"""
    attempt_insert = has_claim(f"""{attempt_identity}
        AND NEW.state='PREPARED'
        AND EXISTS (SELECT 1 FROM afo_work_orders WHERE order_id=NEW.order_id AND state='ADMITTED')
        AND NOT EXISTS (SELECT 1 FROM afo_attempts WHERE order_id=NEW.order_id OR attempt_id=NEW.attempt_id)""")
    attempt_target = has_claim("""p.attempt_id=NEW.attempt_id OR (p.order_id=NEW.order_id AND NEW.seq=1)
        OR EXISTS (SELECT 1 FROM afo_attempts a WHERE a.rowid=NEW.rowid AND a.attempt_id=p.attempt_id)""")
    schema += guard("afo_private_attempt_parked", "afo_attempts", "INSERT",
                    f"({marked('NEW')} OR {attempt_target}) AND NOT {attempt_insert}")
    attempt_update = has_claim(f"""{attempt_identity} AND OLD.state='PREPARED' AND NEW.state='DISPATCH_PENDING'
        AND {unchanged('rowid', 'attempt_id', 'order_id', 'seq', 'created_utc', 'finished_utc')}
        AND json_extract(NEW.record,'$.workspace_ref')='workorder:'||p.work_order
        AND json_extract(NEW.record,'$.evidence_refs')=json_array('nonce:'||p.nonce,'dispatched_epoch:'||p.dispatch_epoch)
        AND json_remove(NEW.record,'$.state','$.workspace_ref','$.evidence_refs')
            =json_remove(OLD.record,'$.state','$.workspace_ref','$.evidence_refs')
        AND EXISTS (SELECT 1 FROM afo_commands_outbox WHERE command_id=p.command_id AND state='IN_FLIGHT')""")
    schema += guard("afo_private_attempt_update", "afo_attempts", "UPDATE",
                    f"({marked('OLD')} OR {marked('NEW')} OR {attempt_target}) AND NOT {attempt_update}")
    schema += guard("afo_private_attempt_delete", "afo_attempts", "DELETE", marked("OLD"))

    command_identity = """p.order_id=NEW.order_id AND p.command_id=NEW.command_id AND p.attempt_id=NEW.attempt_id
        AND NEW.kind='FABRO_LAUNCH' AND NEW.idempotency_key='launch:'||p.attempt_id
        AND NEW.fencing_epoch=p.scheduler_epoch AND NEW.ack_ref IS NULL AND NEW.retry_not_before_epoch IS NULL
        AND json_extract(NEW.payload,'$.private_claim')=p.record
        AND json_extract(NEW.payload,'$.private_claim_sha256')=p.sha256
        AND json_extract(NEW.payload,'$.attempt_id')=p.attempt_id
        AND json_extract(NEW.payload,'$.operations_epoch')=p.operations_epoch"""
    command_insert = has_claim(f"""{command_identity} AND NEW.state='PENDING' AND NEW.attempts=0
        AND EXISTS (SELECT 1 FROM afo_attempts WHERE attempt_id=p.attempt_id AND state='PREPARED')
        AND NOT EXISTS (SELECT 1 FROM afo_commands_outbox WHERE order_id=NEW.order_id OR command_id=NEW.command_id
                        OR (kind=NEW.kind AND idempotency_key=NEW.idempotency_key))""")
    command_target = has_claim("""p.command_id=NEW.command_id OR p.attempt_id=NEW.attempt_id
        OR (NEW.kind='FABRO_LAUNCH' AND NEW.idempotency_key='launch:'||p.attempt_id)
        OR EXISTS (SELECT 1 FROM afo_commands_outbox a WHERE a.rowid=NEW.rowid AND a.command_id=p.command_id)""")
    schema += guard("afo_private_outbox_parked", "afo_commands_outbox", "INSERT",
                    f"({marked('NEW')} OR {command_target}) AND NOT {command_insert}")
    command_columns = ("rowid", "command_id", "kind", "idempotency_key", "order_id", "attempt_id", "fencing_epoch",
                       "payload", "created_utc", "ack_ref", "retry_not_before_epoch")
    command_update = has_claim(f"""{command_identity} AND {unchanged(*command_columns)}
        AND OLD.state='PENDING' AND OLD.attempts=0 AND NEW.state='IN_FLIGHT' AND NEW.attempts=1
        AND EXISTS (SELECT 1 FROM afo_attempts WHERE attempt_id=p.attempt_id AND state='PREPARED')""")
    if extend_fence:
        stable_command = unchanged(*(field for field in command_columns if field != 'fencing_epoch'), 'state', 'attempts')
        command_transfer = f"""{stable_command} AND OLD.state='IN_FLIGHT' AND OLD.attempts=1
            AND EXISTS (SELECT 1 FROM afo_private_current_transfer f
                JOIN afo_work_orders o ON o.order_id=f.order_id
                WHERE f.command_id=OLD.command_id AND f.attempt_id=OLD.attempt_id AND f.order_id=OLD.order_id
                AND f.previous_scheduler_epoch=OLD.fencing_epoch AND f.scheduler_epoch=NEW.fencing_epoch
                AND o.version=f.order_version AND o.fencing_epoch=f.scheduler_epoch)"""
        return (_send_fence_guards(guard) + "DROP TRIGGER afo_private_order_parked_update;\n"
                + guard("afo_private_order_parked_update", "afo_work_orders", "UPDATE", order_update)
                + "DROP TRIGGER afo_private_outbox_update;\n"
                + guard("afo_private_outbox_update", "afo_commands_outbox", "UPDATE",
                        f"({marked('OLD')} OR {marked('NEW')} OR {command_target})"
                        f" AND NOT ({command_update} OR ({command_transfer}))"))
    schema += guard("afo_private_outbox_update", "afo_commands_outbox", "UPDATE",
                    f"({marked('OLD')} OR {marked('NEW')} OR {command_target}) AND NOT {command_update}")
    schema += guard("afo_private_outbox_delete", "afo_commands_outbox", "DELETE", marked("OLD"))
    return schema


PRIVATE_MIGRATIONS.append(_prepared_claim_migration())


def _send_fence_guards(guard):
    texts = ("schema", "order_id", "attempt_id", "command_id", "job_id", "nonce", "scheduler_owner")
    hashes = ("claim_sha256", "intent_sha256", "attempt_sha256", "previous_fence_sha256")
    integers = ("operations_epoch", "lease_epoch", "previous_scheduler_epoch", "scheduler_epoch",
                "previous_order_version", "order_version")
    times = ("scheduler_heartbeat_epoch", "scheduler_expires_epoch")
    fields = (*texts, *hashes, *integers, *times)
    projections = ", ".join(f"json_extract(record,'$.{field}') AS {field}" for field in fields)
    fence = f"kind GLOB '{PRIVATE_SEND_FENCE_PREFIX}*'"
    schema = f"""
    CREATE VIEW afo_private_send_fences AS SELECT rowid,e.job_id AS evidence_key,kind,sha256,{projections}
        FROM afo_execution_evidence e WHERE {fence};
    CREATE VIEW afo_private_current_transfer AS
        SELECT f.* FROM afo_private_send_fences f JOIN afo_leases lease ON lease.scope='{PRIVATE_SCHEDULER_SCOPE}'
          AND f.scheduler_owner=lease.owner_id AND f.scheduler_epoch=lease.epoch
          AND f.scheduler_heartbeat_epoch=lease.heartbeat_epoch AND f.scheduler_expires_epoch=lease.expires_epoch;
    """
    shapes = " AND ".join(f"json_type(NEW.record,'$.{field}') IS 'text'" for field in (*texts, *hashes))
    shapes += " AND " + " AND ".join(f"json_type(NEW.record,'$.{field}') IS 'integer'" for field in integers)
    shapes += " AND " + " AND ".join(f"COALESCE(json_type(NEW.record,'$.{field}') IN ('real','integer'),0)" for field in times)
    for field in hashes:
        value = f"json_extract(NEW.record,'$.{field}')"
        shapes += f" AND length({value})=64 AND {value} NOT GLOB '*[^0-9a-f]*'"
    columns = ", ".join(f"'{field}'" for field in fields)
    matches_predecessor = f"""
      EXISTS (SELECT 1 FROM afo_private_claims p
        JOIN afo_work_orders o ON o.order_id=p.order_id
        JOIN afo_commands_outbox command ON command.command_id=p.command_id
        JOIN afo_attempts a ON a.attempt_id=p.attempt_id
        JOIN afo_execution_evidence intent ON intent.job_id=json_extract(NEW.record,'$.job_id')
          AND intent.kind='{PRIVATE_DISPATCH_INTENT_KIND}'
        JOIN afo_product_jobs job ON job.job_id=intent.job_id
        JOIN afo_execution_liveness execution ON execution.job_id=job.job_id AND execution.mission_id=p.mission_id
        JOIN afo_resource_ownership inference ON inference.resource='inference' AND inference.holder=job.job_id
        JOIN afo_leases lease ON lease.scope='{PRIVATE_SCHEDULER_SCOPE}'
        LEFT JOIN afo_private_send_fences prior ON prior.evidence_key=NEW.job_id AND prior.scheduler_epoch=o.fencing_epoch
        WHERE NEW.job_id='order:'||o.order_id AND json_extract(NEW.record,'$.order_id')=o.order_id
        AND json_extract(NEW.record,'$.attempt_id')=a.attempt_id AND json_extract(NEW.record,'$.command_id')=command.command_id
        AND json_extract(NEW.record,'$.nonce')=p.nonce AND json_extract(NEW.record,'$.operations_epoch')=p.operations_epoch
        AND json_extract(NEW.record,'$.claim_sha256')=p.sha256 AND json_extract(NEW.record,'$.intent_sha256')=intent.sha256
        AND json_extract(job.record,'$.job_id')=job.job_id AND json_extract(job.record,'$.order_id')=o.order_id
        AND json_extract(job.record,'$.attempt_id')=a.attempt_id AND json_extract(job.record,'$.nonce')=p.nonce
        AND json_extract(job.record,'$.mission_id')=p.mission_id AND json_extract(job.record,'$.claim_sha256')=p.sha256
        AND json_extract(job.record,'$.execution_scope')='{PRIVATE_INTAKE_SCOPE}'
        AND json_extract(intent.record,'$.schema')='forge-c/private-prepared-dispatch-intent/1'
        AND json_extract(intent.record,'$.job_id')=job.job_id AND json_extract(intent.record,'$.execution_id')=execution.execution_id
        AND json_extract(intent.record,'$.claim_sha256')=p.sha256 AND json_extract(intent.record,'$.nonce')=p.nonce
        AND json_extract(intent.record,'$.intent_revision')=2 AND json_extract(intent.record,'$.scheduler_epoch')=p.scheduler_epoch
        AND json_extract(NEW.record,'$.lease_epoch')=inference.epoch AND json_extract(intent.record,'$.lease_epoch')=inference.epoch
        AND json_extract(execution.record,'$.execution_id')=execution.execution_id AND json_extract(execution.record,'$.job_id')=job.job_id
        AND json_extract(execution.record,'$.launch_nonce')=p.nonce AND json_extract(execution.record,'$.lease_epoch')=inference.epoch
        AND json_extract(execution.record,'$.revision')=2 AND json_extract(execution.record,'$.resource_lease')='HELD'
        AND json_extract(execution.record,'$.admission_state')='DISPATCH_INTENT_RECORDED'
        AND json_extract(execution.record,'$.identity_state')='UNCONFIRMED'
        AND json_extract(execution.record,'$.execution_liveness')='POSSIBLY_LIVE'
        AND json_extract(execution.record,'$.last_reconciled_at')=json_extract(intent.record,'$.recorded_at')
        AND o.launch_scope='{PRIVATE_INTAKE_SCOPE}' AND o.state='ADMITTED' AND a.state='DISPATCH_PENDING'
        AND command.state='IN_FLIGHT' AND command.attempts=1 AND command.fencing_epoch=o.fencing_epoch
        AND NEW.kind='{PRIVATE_SEND_FENCE_PREFIX}'||lease.epoch AND lease.epoch=o.fencing_epoch+1
        AND json_extract(NEW.record,'$.previous_scheduler_epoch')=o.fencing_epoch
        AND json_extract(NEW.record,'$.previous_order_version')=o.version AND json_extract(NEW.record,'$.order_version')=o.version+1
        AND json_extract(NEW.record,'$.scheduler_epoch')=lease.epoch AND json_extract(NEW.record,'$.scheduler_owner')=lease.owner_id
        AND json_extract(NEW.record,'$.scheduler_heartbeat_epoch')=lease.heartbeat_epoch
        AND json_extract(NEW.record,'$.scheduler_expires_epoch')=lease.expires_epoch AND lease.expires_epoch=lease.heartbeat_epoch+120
        AND json_extract(NEW.record,'$.previous_fence_sha256')=COALESCE(prior.sha256,p.sha256)
        AND ((prior.sha256 IS NULL AND o.fencing_epoch=p.scheduler_epoch AND o.version=p.order_version
             AND lease.heartbeat_epoch>=json_extract(p.record,'$.scheduler_expires_epoch'))
          OR (prior.sha256 IS NOT NULL AND prior.order_version=o.version AND lease.heartbeat_epoch>=prior.scheduler_expires_epoch)))
    """
    protected = f"({fence} OR kind='{PRIVATE_DISPATCH_INTENT_KIND}')"
    target = f"""EXISTS (SELECT 1 FROM afo_execution_evidence WHERE {protected}
        AND (rowid=NEW.rowid OR (job_id=NEW.job_id AND kind=NEW.kind)))"""
    insert = f"""CASE WHEN typeof(NEW.record)='text' AND json_valid(NEW.record) THEN (
        json_type(NEW.record)='object' AND {shapes}
        AND (SELECT COUNT(*) FROM json_each(NEW.record))={len(fields)}
        AND NOT EXISTS (SELECT 1 FROM json_each(NEW.record) WHERE key NOT IN ({columns}))
        AND json_extract(NEW.record,'$.schema')='forge-c/private-prepared-send-fence/1'
        AND length(NEW.sha256)=64 AND NEW.sha256 NOT GLOB '*[^0-9a-f]*'
        AND {matches_predecessor}) ELSE 0 END"""
    schema += guard("afo_private_send_fence_insert", "afo_execution_evidence", "INSERT",
                    f"{target} OR NEW.kind='{PRIVATE_DISPATCH_INTENT_KIND}' OR (NEW.{fence} AND NOT ({insert}))")
    schema += guard("afo_private_send_fence_update", "afo_execution_evidence", "UPDATE",
                    f"{target} OR OLD.{fence} OR NEW.{fence} OR OLD.kind='{PRIVATE_DISPATCH_INTENT_KIND}'"
                    f" OR NEW.kind='{PRIVATE_DISPATCH_INTENT_KIND}'")
    schema += guard("afo_private_send_fence_delete", "afo_execution_evidence", "DELETE",
                    f"OLD.{fence} OR OLD.kind='{PRIVATE_DISPATCH_INTENT_KIND}'")
    return schema


def _private_adoption_migration():
    fields = PRIVATE_ADOPTION_FIELDS
    projection = ", ".join(f"json_extract(record,'$.{field}') AS {field}" for field in fields)
    kind = PRIVATE_ADOPTION_KIND
    sql = f"""
    CREATE VIEW afo_private_native_adoption AS SELECT {projection}
      FROM afo_execution_evidence WHERE kind='{kind}';
    DROP TRIGGER afo_private_order_parked_update;
    DROP TRIGGER afo_private_attempt_update;
    DROP TRIGGER afo_private_outbox_update;
    """

    def guard(name, table, action, denied):
        return (f"CREATE TRIGGER {name} BEFORE {action} ON {table} WHEN {denied}\n"
                "BEGIN SELECT RAISE(ABORT, 'PRIVATE_PREPARED_ROUTE_FENCED'); END;\n")

    def unchanged(*columns):
        return " AND ".join(f"NEW.{column} IS OLD.{column}" for column in columns)

    def exact_adoption(condition):
        return f"EXISTS (SELECT 1 FROM afo_private_native_adoption adopted WHERE {condition})"

    def native_id(row):
        return f"json_extract({row}.record,'$.fabro_run_id')"

    values = {field: f"json_extract(NEW.record,'$.{field}')" for field in fields}
    number_fields = {"operations_epoch", "scheduler_epoch", "lease_epoch", "order_version", "execution_revision"}
    types = " AND ".join(f"json_type(NEW.record,'$.{field}') IS '{'integer' if field in number_fields else 'text'}'"
                         for field in fields)
    hashes = ("binding_sha256", "confirmation_sha256", "send_fence_sha256", "attempt_sha256",
              "order_sha256", "command_sha256", "prior_events_sha256")
    hashes_valid = " AND ".join(f"length({values[field]})=64 AND {values[field]} NOT GLOB '*[^0-9a-f]*'" for field in hashes)
    bound = f"""
    EXISTS (SELECT 1 FROM afo_private_current_transfer f
      JOIN afo_work_orders o ON o.order_id=f.order_id
      JOIN afo_attempts a ON a.attempt_id=f.attempt_id AND a.order_id=o.order_id
      JOIN afo_commands_outbox c ON c.command_id=f.command_id AND c.attempt_id=a.attempt_id AND c.order_id=o.order_id
      JOIN afo_product_jobs p ON p.job_id=f.job_id
      JOIN afo_execution_liveness x ON x.job_id=p.job_id
      JOIN afo_resource_ownership inference ON inference.resource='inference' AND inference.holder=x.job_id
      WHERE NEW.job_id=f.job_id AND {values['job_id']}=f.job_id AND {values['order_id']}=f.order_id
        AND {values['attempt_id']}=f.attempt_id AND {values['command_id']}=f.command_id
        AND {values['nonce']}=f.nonce AND {values['operations_epoch']}=f.operations_epoch
        AND {values['scheduler_epoch']}=f.scheduler_epoch AND {values['order_version']}=f.order_version
        AND {values['lease_epoch']}=f.lease_epoch AND {values['lease_epoch']}=inference.epoch
        AND {values['send_fence_sha256']}=f.sha256 AND {values['attempt_sha256']}=f.attempt_sha256
        AND {values['source_revision']}=json_extract(p.record,'$.factory_revision.commit')
        AND o.launch_scope='{PRIVATE_INTAKE_SCOPE}' AND o.state='ADMITTED' AND o.version=f.order_version
        AND o.fencing_epoch=f.scheduler_epoch AND a.state='DISPATCH_PENDING' AND c.state='IN_FLIGHT'
        AND c.attempts=1 AND c.fencing_epoch=f.scheduler_epoch AND c.ack_ref IS NULL
        AND json_extract(x.record,'$.revision')=2 AND json_extract(x.record,'$.admission_state')='DISPATCH_INTENT_RECORDED'
        AND json_extract(x.record,'$.launch_nonce')=f.nonce AND json_extract(x.record,'$.lease_epoch')=f.lease_epoch
        AND json_extract(x.record,'$.resource_lease')='HELD')
    """
    field_names = ", ".join(f"'{field}'" for field in fields)
    valid = f"""CASE WHEN json_valid(NEW.record) THEN ({types}
        AND (SELECT COUNT(*) FROM json_each(NEW.record))={len(fields)}
        AND NOT EXISTS (SELECT 1 FROM json_each(NEW.record) WHERE key NOT IN ({field_names}))
        AND {values['schema']}='forge-c/private-prepared-native-adoption/1' AND {values['execution_revision']}=2
        AND {hashes_valid} AND length(NEW.sha256)=64 AND NEW.sha256 NOT GLOB '*[^0-9a-f]*'
        AND length({values['run_id']}) BETWEEN 2 AND 128
        AND {values['run_id']} GLOB '[A-Za-z0-9]*' AND {values['run_id']} NOT GLOB '*[^A-Za-z0-9_-]*'
        AND {bound}) ELSE 0 END"""
    target = f"EXISTS (SELECT 1 FROM afo_execution_evidence e WHERE e.kind='{kind}' AND (e.rowid=NEW.rowid OR e.job_id=NEW.job_id AND e.kind=NEW.kind))"
    sql += guard("afo_private_adoption_insert", "afo_execution_evidence", "INSERT",
                 f"{target} OR (NEW.kind='{kind}' AND (EXISTS (SELECT 1 FROM afo_private_native_adoption) OR NOT ({valid})))")
    sql += guard("afo_private_adoption_update", "afo_execution_evidence", "UPDATE",
                 f"OLD.kind='{kind}' OR NEW.kind='{kind}' OR {target}")
    sql += guard("afo_private_adoption_delete", "afo_execution_evidence", "DELETE", f"OLD.kind='{kind}'")
    execution_fields = "'$.revision','$.last_reconciled_at','$.native_run_ids','$.admission_state','$.identity_state','$.execution_liveness'"
    execution = exact_adoption(f"""
        {unchanged('rowid', 'execution_id', 'job_id', 'mission_id')} AND adopted.job_id=OLD.job_id
        AND json_extract(OLD.record,'$.revision')=adopted.execution_revision
        AND json_extract(OLD.record,'$.admission_state')='DISPATCH_INTENT_RECORDED'
        AND json_extract(OLD.record,'$.launch_nonce')=adopted.nonce
        AND json_extract(OLD.record,'$.lease_epoch')=adopted.lease_epoch AND json_extract(OLD.record,'$.resource_lease')='HELD'
        AND json_extract(NEW.record,'$.revision')=adopted.execution_revision+1
        AND json_extract(NEW.record,'$.last_reconciled_at')=adopted.recorded_at
        AND json_extract(NEW.record,'$.native_run_ids')=json_array(adopted.run_id)
        AND json_extract(NEW.record,'$.admission_state')='NATIVE_ACCEPTED'
        AND json_extract(NEW.record,'$.identity_state')='CONFIRMED' AND json_extract(NEW.record,'$.execution_liveness')='LIVE'
        AND json_remove(NEW.record,{execution_fields})=json_remove(OLD.record,{execution_fields})""")
    sql += guard("afo_private_execution_adopt", "afo_execution_liveness", "UPDATE", f"NOT ({execution})")
    sql += guard("afo_private_execution_insert", "afo_execution_liveness", "INSERT", "1")
    sql += guard("afo_private_execution_delete", "afo_execution_liveness", "DELETE", "1")
    attempt_fields = "'$.state','$.fabro_run_id','$.factory_revision'"
    attempt = exact_adoption(f"""
        {unchanged('rowid', 'attempt_id', 'order_id', 'seq', 'created_utc', 'finished_utc')}
        AND adopted.attempt_id=OLD.attempt_id AND adopted.order_id=OLD.order_id
        AND OLD.state='DISPATCH_PENDING' AND NEW.state='RUNNING' AND json_extract(NEW.record,'$.state')=NEW.state
        AND {native_id('NEW')}=adopted.run_id AND json_extract(NEW.record,'$.factory_revision')=adopted.source_revision
        AND json_remove(NEW.record,{attempt_fields})=json_remove(OLD.record,{attempt_fields})
        AND EXISTS (SELECT 1 FROM afo_execution_liveness x WHERE x.job_id=adopted.job_id
            AND json_extract(x.record,'$.revision')=adopted.execution_revision+1
            AND json_extract(x.record,'$.native_run_ids')=json_array(adopted.run_id))""")
    sql += guard("afo_private_attempt_update", "afo_attempts", "UPDATE", f"NOT ({attempt})")
    command = exact_adoption(f"""
        {unchanged('rowid', 'command_id', 'kind', 'idempotency_key', 'order_id', 'attempt_id', 'fencing_epoch',
                    'payload', 'attempts', 'created_utc', 'retry_not_before_epoch')}
        AND adopted.command_id=OLD.command_id AND adopted.attempt_id=OLD.attempt_id
        AND adopted.order_id=OLD.order_id AND adopted.scheduler_epoch=OLD.fencing_epoch
        AND OLD.state='IN_FLIGHT' AND OLD.ack_ref IS NULL
        AND NEW.state='ACKED' AND NEW.ack_ref='fabro_run:'||adopted.run_id
        AND EXISTS (SELECT 1 FROM afo_attempts a WHERE a.attempt_id=adopted.attempt_id
            AND a.state='RUNNING' AND {native_id('a')}=adopted.run_id)""")
    sql += guard("afo_private_outbox_update", "afo_commands_outbox", "UPDATE", f"NOT ({command})")
    order = exact_adoption(f"""
        {unchanged('rowid', 'order_id', 'tenant_scope', 'request_id', 'manifest_sha256', 'input_manifest_ref', 'envelope',
                    'launch_scope', 'launch_envelope_sha256', 'created_utc', 'created_epoch', 'priority',
                    'not_before_epoch', 'defer_count', 'terminal_reason', 'waiting_since_epoch', 'admitted_utc',
                    'policy_sha256', 'authorization_id', 'fencing_epoch')}
        AND adopted.order_id=OLD.order_id AND adopted.order_version=OLD.version AND NEW.version=OLD.version+1
        AND OLD.state='ADMITTED' AND NEW.state='RUNNING'
        AND EXISTS (SELECT 1 FROM afo_commands_outbox c WHERE c.command_id=adopted.command_id
            AND c.state='ACKED' AND c.ack_ref='fabro_run:'||adopted.run_id)""")
    sql += guard("afo_private_order_parked_update", "afo_work_orders", "UPDATE", f"NOT ({order})")
    return sql


def _ended_settlement_cause_sql(original="json_extract(NEW.record,'$.operations_epoch')"):
    def value(path):
        return f"json_extract(NEW.record,'$.ended_cause{path}')"

    def typed(path, type_name):
        return f"json_type(NEW.record,'$.ended_cause{path}') IS '{type_name}'"

    def fields(path, names):
        rows = f"json_each(NEW.record,'$.ended_cause{path}')"
        keys = ", ".join(f"'{name}'" for name in names)
        return (f"{typed(path, 'object')} AND (SELECT COUNT(*) FROM {rows})={len(names)}"
                f" AND (SELECT COUNT(DISTINCT key) FROM {rows} WHERE key IN ({keys}))={len(names)}")

    def digest_value(path, prefix=""):
        val = value(path)
        check = f"substr({val},{len(prefix) + 1}) NOT GLOB '*[^0-9a-f]*'"
        if prefix:
            check += f" AND substr({val},1,{len(prefix)}) IS '{prefix}'"
        return f"{typed(path, 'text')} AND length({val}) = {64 + len(prefix)} AND {check}"

    control_keys = ("mode", "epoch", "control_id", "intent_request_sha256", "intent_path_sha256")
    common = ("kind", "observed_at", "control")
    epoch = value(".control.epoch")
    mode, kind = value(".control.mode"), value(".kind")
    timestamp = "[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]T[0-9][0-9]:[0-9][0-9]:[0-9][0-9]." + "[0-9]" * 6 + "+00:00"
    observed_second = f"substr({value('.observed_at')},1,19)"
    return f"""COALESCE((
        {typed('.observed_at', 'text')} AND {value('.observed_at')} GLOB '{timestamp}'
        AND strftime('%Y-%m-%dT%H:%M:%S',{observed_second}||'+00:00','+0 seconds') IS {observed_second}
        AND {fields('.control', control_keys)}
        AND {typed('.control.epoch', 'integer')} AND {epoch} >= 1
        AND {digest_value('.control.control_id', 'control-')}
        AND {digest_value('.control.intent_request_sha256')}
        AND {digest_value('.control.intent_path_sha256')}
        AND CASE
          WHEN {kind} IS 'STOP' THEN ({fields('', common)} AND {mode} IS 'STOPPED' AND {epoch}>{original})
          WHEN {kind} IS 'REVOKED' THEN ({fields('', (*common, 'revocations'))} AND {mode} IS 'RUNNING' AND {epoch}={original}
              AND {typed('.revocations', 'object')}
              AND (SELECT COUNT(*) FROM json_each(NEW.record,'$.ended_cause.revocations')) BETWEEN 1 AND 2
              AND (SELECT COUNT(*) FROM json_each(NEW.record,'$.ended_cause.revocations')) =
                  (SELECT COUNT(DISTINCT key) FROM json_each(NEW.record,'$.ended_cause.revocations'))
              AND NOT EXISTS (SELECT 1 FROM json_each(NEW.record,'$.ended_cause.revocations')
                              WHERE key NOT IN ('product','worker') OR type IS NOT 'text'
                              OR length(value)!=64 OR value GLOB '*[^0-9a-f]*'))
          WHEN {kind} IS 'EXPIRED' THEN ({fields('', (*common, 'deadline_epoch'))} AND {mode} IS 'RUNNING' AND {epoch}={original}
              AND {typed('.deadline_epoch', 'real')} AND {value('.deadline_epoch')}>0)
          ELSE 0 END), 0)"""


def _private_settlement_migration(*, ended=False):
    """Authorize only the ordered terminal projection of the adopted private run."""
    kind = PRIVATE_SETTLEMENT_KIND
    fields = PRIVATE_ENDED_SETTLEMENT_FIELDS if ended else PRIVATE_SETTLEMENT_FIELDS
    schema = PRIVATE_ENDED_SETTLEMENT_SCHEMA if ended else PRIVATE_SETTLEMENT_SCHEMA
    projected_fields = ", ".join(f"json_extract(record,'$.{field}') AS {field}" for field in fields)
    if ended:
        sql = f"""
    DROP TRIGGER afo_private_settlement_insert;
    DROP TRIGGER afo_private_attempt_update;
    DROP TRIGGER afo_private_order_parked_update;
    DROP VIEW afo_private_native_settlement;
    CREATE VIEW afo_private_native_settlement AS SELECT {projected_fields},sha256 FROM afo_execution_evidence WHERE kind='{kind}';
    """
    else:
        sql = f"""
    CREATE VIEW afo_private_native_settlement AS SELECT {projected_fields},sha256 FROM afo_execution_evidence WHERE kind='{kind}';
    DROP TRIGGER afo_private_order_parked_update;
    DROP TRIGGER afo_private_attempt_update;
    DROP TRIGGER afo_private_execution_adopt;
    """

    def guard(name, table, action, denied):
        return (f"CREATE TRIGGER {name} BEFORE {action} ON {table} WHEN {denied}\n"
                "BEGIN SELECT RAISE(ABORT, 'PRIVATE_PREPARED_SETTLEMENT_FENCED'); END;\n")

    def unchanged(*columns):
        return " AND ".join(f"NEW.{column} IS OLD.{column}" for column in columns)

    def same_record_except(*fields):
        removed = ",".join(f"'$.{field}'" for field in fields)
        return f"json_remove(NEW.record,{removed})=json_remove(OLD.record,{removed})"

    def exact_settlement(condition):
        return f"EXISTS (SELECT 1 FROM afo_private_native_settlement s WHERE {condition})"

    record = {field: f"json_extract(NEW.record,'$.{field}')" for field in fields}
    names = ", ".join(f"'{field}'" for field in fields)
    disposition = f"""({record['disposition']} IS 'BLOCKED' OR ({record['disposition']} IS 'QUALIFICATION_RECORDED'
          AND {record['reason']} IS '{PRIVATE_INTAKE_OUTCOME}'))"""
    ended_predecessor = ""
    if ended:
        disposition = f"""({record['disposition']} IS 'BLOCKED' AND {record['reason']} IS '{PRIVATE_ENDED_OUTCOME}'
        AND (SELECT COUNT(DISTINCT key) FROM json_each(NEW.record))={len(fields)}
        AND json_extract(NEW.record,'$.terminal_proof.status') IS 'VERIFIED_ENDED_TERMINAL'
        AND {_ended_settlement_cause_sql()})"""
        observed_at = "json_extract(NEW.record,'$.ended_cause.observed_at')"
        ended_predecessor = f"""
          AND a.recorded_at<={observed_at} AND {observed_at}<={record['settled_at']}
          AND json_extract(NEW.record,'$.terminal_proof.run_id') IS a.run_id
          AND json_extract(NEW.record,'$.terminal_proof.job_id') IS a.job_id
          AND json_extract(NEW.record,'$.terminal_proof.nonce') IS a.nonce
          AND json_extract(NEW.record,'$.terminal_proof.lease_epoch') IS a.lease_epoch
          AND (json_extract(NEW.record,'$.ended_cause.kind') IS NOT 'EXPIRED' OR EXISTS (
              SELECT 1 FROM afo_product_jobs p WHERE p.job_id=a.job_id
              AND json_type(p.record,'$.deadline_epoch') IS 'real'
              AND json_extract(NEW.record,'$.ended_cause.deadline_epoch') IS json_extract(p.record,'$.deadline_epoch')
              AND CAST(strftime('%s',substr({observed_at},1,19)||'+00:00') AS INTEGER)
                  + CAST(substr({observed_at},21,6) AS INTEGER)/1000000.0 >= json_extract(p.record,'$.deadline_epoch')))"""
    valid = f"""CASE WHEN json_valid(NEW.record) THEN (
        {record['schema']} IS '{schema}'
        AND (SELECT COUNT(*) FROM json_each(NEW.record))={len(fields)}
        AND NOT EXISTS (SELECT 1 FROM json_each(NEW.record) WHERE key NOT IN ({names}))
        AND length(NEW.sha256)=64 AND NEW.sha256 NOT GLOB '*[^0-9a-f]*'
        AND {disposition}
        AND EXISTS (SELECT 1 FROM afo_private_native_adoption a
          JOIN afo_work_orders o ON o.order_id=a.order_id JOIN afo_attempts t ON t.attempt_id=a.attempt_id
          JOIN afo_commands_outbox c ON c.command_id=a.command_id JOIN afo_execution_liveness x ON x.job_id=a.job_id
          JOIN afo_resource_ownership i ON i.resource='inference' AND i.holder=x.job_id
          WHERE a.job_id=NEW.job_id AND a.job_id={record['job_id']} AND a.order_id={record['order_id']}
          AND a.attempt_id={record['attempt_id']} AND a.command_id={record['command_id']} AND a.nonce={record['nonce']}
          AND a.operations_epoch={record['operations_epoch']} AND a.scheduler_epoch={record['scheduler_epoch']}
          AND a.lease_epoch=i.epoch AND a.lease_epoch={record['lease_epoch']} AND x.mission_id={record['mission_id']}
          AND o.launch_scope='{PRIVATE_INTAKE_SCOPE}' AND o.state='RUNNING' AND o.version={record['order_version']}
          AND o.version=a.order_version+1 AND t.state='RUNNING' AND c.state='ACKED' AND c.ack_ref='fabro_run:'||a.run_id
          AND json_extract(x.record,'$.revision')=a.execution_revision+1
          AND json_extract(x.record,'$.revision')={record['execution_revision']}
          AND json_extract(x.record,'$.resource_lease')='HELD'
          AND json_extract(x.record,'$.execution_liveness')='LIVE'{ended_predecessor})) ELSE 0 END"""
    scoped_kinds = f"'{kind}','NATIVE_TERMINAL','QUIESCENCE'"
    evidence = exact_settlement("""s.job_id=NEW.job_id AND json_extract(NEW.record,'$.job_id')=s.job_id
        AND json_extract(NEW.record,'$.settlement_sha256')=s.sha256 AND json_extract(NEW.record,'$.lease_epoch')=s.lease_epoch
        AND length(NEW.sha256)=64 AND NEW.sha256 NOT GLOB '*[^0-9a-f]*'
        AND (NEW.kind='NATIVE_TERMINAL' AND json_extract(NEW.record,'$.schema')='forge-c/private-native-terminal/1'
             AND (SELECT COUNT(*) FROM json_each(NEW.record))=8
             AND json_extract(NEW.record,'$.run_id')=json_extract(s.terminal_proof,'$.run_id')
             AND json_extract(NEW.record,'$.native_state')=json_extract(s.terminal_proof,'$.native_state')
             AND json_extract(NEW.record,'$.native_reason')=json_extract(s.terminal_proof,'$.native_reason')
             AND length(json_extract(NEW.record,'$.terminal_proof_sha256'))=64
             AND json_extract(NEW.record,'$.terminal_proof_sha256') NOT GLOB '*[^0-9a-f]*'
             OR NEW.kind='QUIESCENCE' AND json_extract(NEW.record,'$.schema')='forge-c/private-native-quiescence/1'
             AND (SELECT COUNT(*) FROM json_each(NEW.record))=7
             AND json_extract(NEW.record,'$.evidence_ref')='private-native-quiescent:'||s.sha256
             AND json_extract(NEW.record,'$.provider')=s.provider
             AND EXISTS (SELECT 1 FROM afo_execution_evidence t WHERE t.job_id=s.job_id AND t.kind='NATIVE_TERMINAL'
                         AND t.sha256=json_extract(NEW.record,'$.native_terminal_sha256')))""")
    replacing = (f"EXISTS (SELECT 1 FROM afo_execution_evidence e WHERE e.kind IN ({scoped_kinds}) "
                 "AND (e.rowid=NEW.rowid OR e.job_id=NEW.job_id AND e.kind=NEW.kind))")
    sql += guard("afo_private_settlement_insert", "afo_execution_evidence", "INSERT",
                 f"{replacing} OR (NEW.kind='{kind}' AND (NOT ({valid}) OR EXISTS (SELECT 1 FROM afo_private_native_settlement)))"
                 f" OR (NEW.kind IN ('NATIVE_TERMINAL','QUIESCENCE') AND NOT {evidence})")
    immutable = guard("afo_private_settlement_update", "afo_execution_evidence", "UPDATE",
                      f"OLD.kind IN ({scoped_kinds}) OR NEW.kind IN ({scoped_kinds}) OR {replacing}")
    immutable += guard("afo_private_settlement_delete", "afo_execution_evidence", "DELETE", f"OLD.kind IN ({scoped_kinds})")

    quiescent = exact_settlement(f"""
        s.job_id=OLD.job_id AND json_extract(OLD.record,'$.revision')=s.execution_revision
        AND json_extract(NEW.record,'$.revision')=s.execution_revision+1
        AND json_extract(OLD.record,'$.execution_liveness')='LIVE' AND json_extract(NEW.record,'$.execution_liveness')='QUIESCENT'
        AND json_extract(OLD.record,'$.resource_lease')='HELD' AND json_extract(NEW.record,'$.last_reconciled_at')=s.settled_at
        AND json_extract(NEW.record,'$.quiescence_evidence_ref')='private-native-quiescent:'||s.sha256
        AND EXISTS (SELECT 1 FROM afo_execution_evidence q WHERE q.job_id=s.job_id AND q.kind='QUIESCENCE'
                    AND json_extract(q.record,'$.settlement_sha256')=s.sha256)
        AND {same_record_except('revision', 'execution_liveness', 'quiescence_evidence_ref', 'last_reconciled_at')}""")
    execution_released = exact_settlement(f"""
        s.job_id=OLD.job_id AND json_extract(OLD.record,'$.revision')=s.execution_revision+1
        AND json_extract(NEW.record,'$.revision')=s.execution_revision+2
        AND json_extract(OLD.record,'$.execution_liveness')='QUIESCENT' AND json_extract(OLD.record,'$.resource_lease')='HELD'
        AND json_extract(NEW.record,'$.resource_lease')='RELEASED' AND json_extract(NEW.record,'$.task_outcome')='BLOCKED'
        AND json_extract(NEW.record,'$.terminal_reason')=s.reason
        AND json_extract(NEW.record,'$.outcome_evidence_ref')='private-native-settlement:'||s.sha256
        AND EXISTS (SELECT 1 FROM afo_resource_ownership i WHERE i.resource='inference' AND i.holder IS NULL AND i.epoch=s.lease_epoch+1)
        AND {same_record_except('revision', 'resource_lease', 'task_outcome', 'terminal_reason', 'outcome_evidence_ref')}""")
    immutable += guard("afo_private_execution_settle", "afo_execution_liveness", "UPDATE",
                       f"NOT ({unchanged('rowid', 'execution_id', 'job_id', 'mission_id')} AND ({quiescent} OR {execution_released}))")

    owner_released = exact_settlement(f"""
        {unchanged('rowid', 'resource', 'record')} AND OLD.resource='inference' AND s.job_id=OLD.holder AND s.lease_epoch=OLD.epoch
        AND json_extract(s.inference,'$.resource')=OLD.resource AND json_extract(s.inference,'$.holder')=OLD.holder
        AND json_extract(s.inference,'$.epoch')=OLD.epoch AND json_extract(s.inference,'$.record')=OLD.record
        AND NEW.holder IS NULL AND NEW.epoch=OLD.epoch+1
        AND NOT EXISTS (SELECT 1 FROM afo_request_ledger)
        AND NOT EXISTS (SELECT 1 FROM afo_resource_ownership g WHERE g.resource='generation' AND g.holder IS NOT NULL)
        AND EXISTS (SELECT 1 FROM afo_execution_liveness x WHERE x.job_id=s.job_id
           AND json_extract(x.record,'$.revision')=s.execution_revision+1
           AND json_extract(x.record,'$.execution_liveness')='QUIESCENT' AND json_extract(x.record,'$.resource_lease')='HELD'
           AND json_extract(x.record,'$.quiescence_evidence_ref')='private-native-quiescent:'||s.sha256)""")
    immutable += guard("afo_private_settlement_owner_update", "afo_resource_ownership", "UPDATE", f"NOT {owner_released}")
    immutable += guard("afo_private_settlement_owner_insert", "afo_resource_ownership", "INSERT", "1")
    immutable += guard("afo_private_settlement_owner_delete", "afo_resource_ownership", "DELETE", "1")
    if not ended:
        sql += immutable

    attempt_state = "'CANCELLED'" if ended else "CASE WHEN s.disposition='QUALIFICATION_RECORDED' THEN 'SUCCEEDED' ELSE 'FAILED' END"
    exit_status = "s.reason" if ended else "CASE WHEN NEW.state='SUCCEEDED' THEN 'PRIVATE_NATIVE_INTAKE_VERIFIED' ELSE s.reason END"
    order_attempt = "'CANCELLED'" if ended else "CASE WHEN NEW.state='QUALIFICATION_RECORDED' THEN 'SUCCEEDED' ELSE 'FAILED' END"
    attempt = exact_settlement(f"""
        {unchanged('rowid', 'attempt_id', 'order_id', 'seq', 'created_utc')}
        AND s.attempt_id=OLD.attempt_id AND s.order_id=OLD.order_id AND OLD.state='RUNNING'
        AND NEW.state={attempt_state}
        AND json_extract(NEW.record,'$.state')=NEW.state AND NEW.finished_utc=s.settled_at
        AND json_extract(NEW.record,'$.finished_utc')=s.settled_at
        AND json_extract(NEW.record,'$.exit_status')={exit_status}
        AND json_extract(NEW.record,'$.evidence_refs')=json_insert(json_extract(OLD.record,'$.evidence_refs'),'$[#]',
                                                                  'private-native-settlement:'||s.sha256)
        AND {same_record_except('state', 'finished_utc', 'exit_status', 'evidence_refs')}
        AND EXISTS (SELECT 1 FROM afo_execution_liveness x WHERE x.job_id=s.job_id
           AND json_extract(x.record,'$.revision')=s.execution_revision+2 AND json_extract(x.record,'$.resource_lease')='RELEASED')""")
    sql += guard("afo_private_attempt_update", "afo_attempts", "UPDATE", f"NOT {attempt}")
    order = exact_settlement(f"""
        {unchanged('rowid', 'order_id', 'tenant_scope', 'request_id', 'manifest_sha256', 'input_manifest_ref', 'envelope',
                    'launch_scope', 'launch_envelope_sha256', 'created_utc', 'created_epoch', 'priority', 'not_before_epoch',
                    'defer_count', 'waiting_since_epoch', 'admitted_utc', 'policy_sha256', 'authorization_id', 'fencing_epoch')}
        AND s.order_id=OLD.order_id AND s.order_version=OLD.version AND OLD.state='RUNNING'
        AND NEW.version=OLD.version+1 AND NEW.state=s.disposition
        AND NEW.terminal_reason IS CASE WHEN s.disposition='BLOCKED' THEN s.reason ELSE NULL END
        AND EXISTS (SELECT 1 FROM afo_attempts a WHERE s.attempt_id=a.attempt_id
                   AND a.state={order_attempt})""")
    sql += guard("afo_private_order_parked_update", "afo_work_orders", "UPDATE", f"NOT {order}")
    return sql


class QueueError(ValueError):
    def __init__(self, code: str, detail: str = "", audit: tuple | None = None):
        super().__init__(f"{code}:{detail}" if detail else code)
        self.code, self.detail, self.audit = code, detail, audit  # audit: event to keep although the tx rolls back


def default_path() -> Path:
    import os

    scope = os.environ.get("FORGE_AFO_QUEUE_SCOPE")
    if scope == "line-local":
        return state_dir() / "supervisor/line-queue.sqlite3"
    if scope:
        raise QueueError("AFO_QUEUE_SCOPE_INVALID")
    return state_dir() / "conductor/conductor.sqlite3"


def order_id_for(tenant: str, request_id: str) -> str:
    return "afo-" + hashlib.sha256(f"{tenant}|{request_id}".encode()).hexdigest()[:16]


def validate_intake(env: dict, *, repo: Path, approve=None) -> str:
    """Validate the normal intake material without writing queue state."""
    return _validate_intake(env, repo=repo, approve=approve, ordinary_submission=False)


def _validate_intake(env: dict, *, repo: Path, approve, ordinary_submission: bool) -> str:
    errs = contracts.errors("work-order", env)
    if errs:
        raise QueueError("INTAKE_SCHEMA", errs[0])
    mpath = (repo / env["input_manifest_ref"]).resolve()
    if repo.resolve() not in mpath.parents or not mpath.is_file():
        raise QueueError("INTAKE_MANIFEST_MISSING", env["input_manifest_ref"])
    manifest = mpath.read_bytes()
    if hashlib.sha256(manifest).hexdigest() != env["manifest_sha256"]:
        raise QueueError("INTAKE_MANIFEST_HASH_MISMATCH", env["input_manifest_ref"])

    try:
        launch = json.loads(manifest.decode("utf-8"))
    except ValueError:  # not a JSON launch manifest: it names no onboarding example
        launch = None
    if ordinary_submission and isinstance(launch, dict) and (
        launch.get("schema") in (PRIVATE_PREPARED_MANIFEST_V1, PRIVATE_PREPARED_MANIFEST_V2)
        or launch.get("purpose") == PRIVATE_INTAKE_SCOPE
    ):
        raise QueueError("PRIVATE_PREPARED_ROUTE_REQUIRED")

    from ..onboarding import intake_check  # feature 016 (FR-016): onboarding work orders need the approval first

    ob = intake_check(repo, launch) if isinstance(launch, dict) else None
    if ob:
        raise QueueError("INTAKE_ONBOARDING_NOT_APPROVED", ob)
    if approve is not None:
        ok, code = approve(env)
        if not ok:
            raise QueueError("INTAKE_NOT_APPROVED", code)
    return order_id_for(env["tenant_scope"], env["request_id"])


# CAPA-193: probe-observed commits (synchronous=FULL) waited 6-9 s on the ext4 journal while a 35B model loaded from the
# same disk; with 10 s every other writer was one slow fsync away from "database is locked".
BUSY_TIMEOUT_S = 60

def _is_private_queue(path) -> bool:
    if path.name in (PRIVATE_QUEUE_FILENAME, f".{PRIVATE_QUEUE_FILENAME}.pending"):
        return True
    try:
        os.getxattr(path, PRIVATE_QUEUE_XATTR)
    except OSError as exc:
        if exc.errno not in (errno.ENOENT, errno.ENODATA, errno.ENOTSUP):
            raise QueueError("AUTHORITATIVE_DATABASE_UNAVAILABLE") from exc
        return False
    return True


def _reject_private_queue(path):
    if _is_private_queue(path):
        raise QueueError("PRIVATE_PREPARED_ROUTE_REQUIRED")


def private_schema_in(c) -> bool:
    """True once a store has the first private migration, whatever its file is called."""
    return c.execute("SELECT 1 FROM pragma_table_info('afo_work_orders') WHERE name='launch_scope'").fetchone() is not None


def _require_ordinary_schema(c):
    """A renamed or copied private store loses its file name and attribute, but not its tables or version.

    Both reads return no row for an ordinary store, so they cost a bounded snapshot nothing."""
    if private_schema_in(c):
        raise QueueError("PRIVATE_PREPARED_ROUTE_REQUIRED")
    try:
        later = c.execute("SELECT version FROM afo_schema_version WHERE version>? LIMIT 1", (ORDINARY_SCHEMA_VERSION,)).fetchone()
    except sqlite3.OperationalError as exc:
        if "no such table" not in str(exc):
            raise
        return  # a new or foreign file; the caller's own checks decide
    if later is not None:
        raise QueueError("AFO_SCHEMA_VERSION_UNSUPPORTED", str(later[0]))


def launch_scope_in(c, order_id):
    """The private scope of an order. An ordinary store has no such column and no such order."""
    if not private_schema_in(c):
        return None
    row = c.execute("SELECT launch_scope FROM afo_work_orders WHERE order_id=?", (order_id,)).fetchone()
    return row[0] if row is not None else None


class Store:
    def __init__(self, path: Path | None = None, producer: str = CONDUCTOR_EVENT_PRODUCER, *, must_exist: bool | None = None,
                 _prepared_connection: sqlite3.Connection | None = None, _pre_send_migration_scope=None,
                 _unadopted_migration_scope=None, _cancel_migration_scope=None, _cancel_terminal_migration_scope=None):
        import os

        if must_exist is not None and type(must_exist) is not bool:
            raise QueueError("AUTHORITATIVE_DATABASE_REQUIREMENT_INVALID")
        # Native gateway/MCP consumers of the explicit line-local scope cannot
        # initialize authority. Initial M3 admission uses an explicit path.
        self._existing_only = must_exist if must_exist is not None else (
            path is None and os.environ.get("FORGE_AFO_QUEUE_SCOPE") == "line-local"
        )
        self.path = Path(path or default_path())
        self.producer = producer
        self._prepared_connection = _prepared_connection
        self._pre_send_migration_scope = _pre_send_migration_scope
        self._unadopted_migration_scope = _unadopted_migration_scope
        self._cancel_migration_scope = _cancel_migration_scope
        self._cancel_terminal_migration_scope = _cancel_terminal_migration_scope
        if _prepared_connection is not None:
            return
        _reject_private_queue(self.path)

        if os.environ.get("FORGE_DURABLE_AUTONOMY") == "1":
            from .host import preflight

            if not preflight()["ok"]:
                raise QueueError("DURABLE_DATA_VOLUME_NOT_READY")
        if self._existing_only:
            self._existing_identity = None
            self._check_existing()
            # No mkdir, migration, chmod or WAL conversion before proving this
            # is the already initialized M3 store. A lookalike empty SQLite DB
            # cannot acquire authority through a consumer constructor.
            try:
                c = sqlite3.connect(self.path.absolute().as_uri() + "?mode=ro", uri=True, timeout=15)
                try:
                    have = c.execute("SELECT MAX(version) FROM afo_schema_version").fetchone()[0]
                    _require_ordinary_schema(c)
                finally:
                    c.close()
                self._check_existing()
                if type(have) is not int or have < len(MIGRATIONS):
                    raise QueueError("AUTHORITATIVE_DATABASE_SCHEMA_UNAVAILABLE")
            except sqlite3.OperationalError as exc:
                # CAPA-187 (2026-11-07, SPI L41B): a writer holding the lock is not a missing schema; the caller retries.
                if any(w in str(exc).lower() for w in ("locked", "busy")):
                    raise QueueError("AUTHORITATIVE_DATABASE_BUSY") from exc
                raise QueueError("AUTHORITATIVE_DATABASE_SCHEMA_UNAVAILABLE") from exc
            except sqlite3.Error as exc:
                raise QueueError("AUTHORITATIVE_DATABASE_SCHEMA_UNAVAILABLE") from exc
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.tx() as c:
            self._migrate(c)
        self.path.chmod(0o600)

    @staticmethod
    def _migrate(c, *, through: int | None = None, _settlement_writer=None, _pre_send_writer=None,
                 _unadopted_writer=None, _cancel_writer=None, _cancel_terminal_writer=None) -> None:
        migrations = MIGRATIONS
        if type(through) is int and through > ORDINARY_SCHEMA_VERSION:
            # A file only advances from one private version to the next. The first private image is built in memory,
            # so no ordinary store on disk can be converted.
            file = c.execute("PRAGMA database_list").fetchone()[2]
            if file and not (_is_private_queue(Path(file)) and private_schema_in(c)):
                raise QueueError("PRIVATE_PREPARED_ROUTE_REQUIRED")
            migrations = [*MIGRATIONS, *PRIVATE_MIGRATIONS]
        elif through is None:
            _require_ordinary_schema(c)
        private_versions = (PRIVATE_SEND_FENCE_VERSION, PRIVATE_ADOPTION_VERSION,
                            PRIVATE_SETTLEMENT_VERSION, PRIVATE_ENDED_SETTLEMENT_VERSION, private_pre_send_schema.VERSION,
                            PRIVATE_UNADOPTED_SETTLEMENT_VERSION, PRIVATE_CANCEL_VERSION, PRIVATE_CANCEL_TERMINAL_VERSION)
        if type(through) is int and through in private_versions:
            migrations.append(_prepared_claim_migration(extend_fence=True))
            if through >= PRIVATE_ADOPTION_VERSION:
                migrations.append(_private_adoption_migration())
            if through >= PRIVATE_SETTLEMENT_VERSION:
                reference = c.execute("PRAGMA database_list").fetchone()[2] == ""
                v16_writer = through == private_pre_send_schema.VERSION and _pre_send_writer is _PRE_SEND_MIGRATION
                v17_writer = through == PRIVATE_UNADOPTED_SETTLEMENT_VERSION and _unadopted_writer is _UNADOPTED_MIGRATION
                v18_writer = through == PRIVATE_CANCEL_VERSION and _cancel_writer is _CANCEL_MIGRATION
                v19_writer = through == PRIVATE_CANCEL_TERMINAL_VERSION and _cancel_terminal_writer is _CANCEL_TERMINAL_MIGRATION
                if not reference and _settlement_writer != through and not v16_writer and not v17_writer and not v18_writer and not v19_writer:
                    raise QueueError("PRIVATE_PREPARED_ROUTE_REQUIRED")
                migrations.append(_private_settlement_migration())
            if through >= PRIVATE_ENDED_SETTLEMENT_VERSION:
                migrations.append(_private_settlement_migration(ended=True))
            if through >= private_pre_send_schema.VERSION:
                if (not reference and not v16_writer and not v17_writer and not v18_writer and not v19_writer) or not c.in_transaction:
                    raise QueueError("PRIVATE_PREPARED_ROUTE_REQUIRED")
                migrations.append(private_pre_send_schema.migration(PRIVATE_INTAKE_SCOPE, PRIVATE_ENDED_OUTCOME,
                                                                     CONDUCTOR_EVENT_PRODUCER))
            if through >= PRIVATE_UNADOPTED_SETTLEMENT_VERSION:
                if not reference and not v17_writer and not v18_writer and not v19_writer:
                    raise QueueError("PRIVATE_PREPARED_ROUTE_REQUIRED")
                migrations.append(private_unadopted_schema.migration(PRIVATE_INTAKE_SCOPE, PRIVATE_ENDED_OUTCOME,
                                                                     CONDUCTOR_EVENT_PRODUCER, PRIVATE_UNADOPTED_SETTLEMENT_FIELDS))
            if through >= PRIVATE_CANCEL_VERSION:
                if (not reference and not v18_writer and not v19_writer) or not c.in_transaction:
                    raise QueueError("PRIVATE_PREPARED_ROUTE_REQUIRED")
                migrations.append(private_cancel_schema.migration(PRIVATE_INTAKE_SCOPE, _ended_settlement_cause_sql("f.operations_epoch")))
            if through == PRIVATE_CANCEL_TERMINAL_VERSION:
                if (not reference and not v19_writer) or not c.in_transaction:
                    raise QueueError("PRIVATE_PREPARED_ROUTE_REQUIRED")
                migrations.append(private_cancel_terminal_schema.migration(PRIVATE_INTAKE_SCOPE, PRIVATE_ENDED_OUTCOME,
                                                                           CONDUCTOR_EVENT_PRODUCER, PRIVATE_CANCEL_ADOPTED_FIELDS,
                                                                           PRIVATE_CANCEL_UNADOPTED_FIELDS, _ended_settlement_cause_sql()))
        if through is not None and (type(through) is not int or not 1 <= through <= len(migrations)):
            raise QueueError("AFO_SCHEMA_TARGET_INVALID")
        c.execute("CREATE TABLE IF NOT EXISTS afo_schema_version (version INTEGER NOT NULL, applied_utc TEXT NOT NULL)")
        have = c.execute("SELECT COALESCE(MAX(version), 0) FROM afo_schema_version").fetchone()[0]
        if through is not None and have > through:
            raise QueueError("AFO_SCHEMA_DOWNGRADE_FORBIDDEN")
        for v, sql in enumerate(migrations[:through], 1):
            if v > have:
                # one statement per line end ';' (trigger bodies keep their inner '; ' on one line)
                for stmt in (s for s in re.split(r";[ \t]*\n", sql) if s.strip()):  # inside the IMMEDIATE tx
                    c.execute(stmt)
                c.execute("INSERT INTO afo_schema_version VALUES (?, ?)", (v, utc_now()))

    def _migrate_private_settlement_in(self, c, *, ended=False):
        if (c is not self._prepared_connection or not c.in_transaction
                or [row[0] for row in c.execute("SELECT version FROM afo_schema_version ORDER BY version LIMIT ?",
                                                (PRIVATE_ADOPTION_VERSION + 1,))]
                != list(range(1, PRIVATE_ADOPTION_VERSION + 1))
                or not c.execute("SELECT 1 FROM afo_control WHERE key=?", (PRIVATE_INTAKE_OWNER,)).fetchone()):
            raise QueueError("PRIVATE_PREPARED_ROUTE_REQUIRED")
        target = PRIVATE_ENDED_SETTLEMENT_VERSION if ended else PRIVATE_SETTLEMENT_VERSION
        self._migrate(c, through=target, _settlement_writer=target)

    def _migrate_private_pre_send_in(self, c):
        # Only the retained private queue's exclusive transaction attaches this proof callback.
        if c is not self._prepared_connection or not c.in_transaction or self._pre_send_migration_scope is None:
            raise QueueError("PRIVATE_PREPARED_ROUTE_REQUIRED")
        marker, version, authorize = self._pre_send_migration_scope
        if (version not in PRIVATE_PRE_SEND_PREDECESSORS
                or [row[0] for row in c.execute("SELECT version FROM afo_schema_version ORDER BY version LIMIT ?",
                                                (private_pre_send_schema.VERSION + 1,))]
                != list(range(1, version + 1))):
            raise QueueError("PRIVATE_PREPARED_ROUTE_REQUIRED")
        owner = c.execute("SELECT value FROM afo_control WHERE key=?", (PRIVATE_INTAKE_OWNER,)).fetchone()
        if owner is None or owner[0] != marker.decode():
            raise QueueError("PRIVATE_PREPARED_ROUTE_REQUIRED")
        authorize()
        self._pre_send_migration_scope = None
        self._migrate(c, through=private_pre_send_schema.VERSION, _pre_send_writer=_PRE_SEND_MIGRATION)

    def _migrate_private_unadopted_in(self, c):
        if c is not self._prepared_connection or not c.in_transaction or self._unadopted_migration_scope is None:
            raise QueueError("PRIVATE_PREPARED_ROUTE_REQUIRED")
        marker, version, authorize = self._unadopted_migration_scope
        versions = [row[0] for row in c.execute("SELECT version FROM afo_schema_version ORDER BY version LIMIT ?",
                                              (PRIVATE_UNADOPTED_SETTLEMENT_VERSION + 1,))]
        if version != PRIVATE_SEND_FENCE_VERSION or versions != list(range(1, version + 1)):
            raise QueueError("PRIVATE_PREPARED_ROUTE_REQUIRED")
        owner = c.execute("SELECT value FROM afo_control WHERE key=?", (PRIVATE_INTAKE_OWNER,)).fetchone()
        if owner is None or owner[0] != marker.decode():
            raise QueueError("PRIVATE_PREPARED_ROUTE_REQUIRED")
        authorize()
        self._unadopted_migration_scope = None
        self._migrate(c, through=PRIVATE_UNADOPTED_SETTLEMENT_VERSION, _unadopted_writer=_UNADOPTED_MIGRATION)

    def _migrate_private_cancel_in(self, c):
        if c is not self._prepared_connection or not c.in_transaction or self._cancel_migration_scope is None:
            raise QueueError("PRIVATE_PREPARED_ROUTE_REQUIRED")
        marker, version, authorize = self._cancel_migration_scope
        versions = [row[0] for row in c.execute("SELECT version FROM afo_schema_version ORDER BY version LIMIT ?",
                                              (PRIVATE_CANCEL_VERSION + 1,))]
        if version not in (PRIVATE_SEND_FENCE_VERSION, PRIVATE_ADOPTION_VERSION) or versions != list(range(1, version + 1)):
            raise QueueError("PRIVATE_PREPARED_ROUTE_REQUIRED")
        owner = c.execute("SELECT value FROM afo_control WHERE key=?", (PRIVATE_INTAKE_OWNER,)).fetchone()
        if owner is None or owner[0] != marker.decode():
            raise QueueError("PRIVATE_PREPARED_ROUTE_REQUIRED")
        authorize()
        self._cancel_migration_scope = None
        self._migrate(c, through=PRIVATE_CANCEL_VERSION, _cancel_writer=_CANCEL_MIGRATION)

    def _migrate_private_cancel_terminal_in(self, c):
        if c is not self._prepared_connection or not c.in_transaction or self._cancel_terminal_migration_scope is None:
            raise QueueError("PRIVATE_PREPARED_ROUTE_REQUIRED")
        marker, version, authorize = self._cancel_terminal_migration_scope
        versions = [row[0] for row in c.execute("SELECT version FROM afo_schema_version ORDER BY version LIMIT ?",
                                              (PRIVATE_CANCEL_TERMINAL_VERSION + 1,))]
        if version != PRIVATE_CANCEL_VERSION or versions != list(range(1, version + 1)):
            raise QueueError("PRIVATE_PREPARED_ROUTE_REQUIRED")
        owner = c.execute("SELECT value FROM afo_control WHERE key=?", (PRIVATE_INTAKE_OWNER,)).fetchone()
        if owner is None or owner[0] != marker.decode():
            raise QueueError("PRIVATE_PREPARED_ROUTE_REQUIRED")
        authorize()
        self._cancel_terminal_migration_scope = None
        self._migrate(c, through=PRIVATE_CANCEL_TERMINAL_VERSION, _cancel_terminal_writer=_CANCEL_TERMINAL_MIGRATION)

    def _check_existing(self):
        import os
        import stat

        try:
            fd = os.open(self.path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
            try:
                info = os.fstat(fd)
                if not stat.S_ISREG(info.st_mode) or os.read(fd, 16) != b"SQLite format 3\x00":
                    raise QueueError("AUTHORITATIVE_DATABASE_UNAVAILABLE")
            finally:
                os.close(fd)
            identity = (info.st_dev, info.st_ino)
            if self._existing_identity is not None and identity != self._existing_identity:
                raise QueueError("AUTHORITATIVE_DATABASE_IDENTITY_CHANGED")
            self._existing_identity = identity
        except OSError as exc:
            raise QueueError("AUTHORITATIVE_DATABASE_UNAVAILABLE") from exc

    def connect(self) -> sqlite3.Connection:
        import os

        if self._prepared_connection is not None:
            raise QueueError("PRIVATE_PREPARED_ROUTE_REQUIRED")
        _reject_private_queue(self.path)
        if os.environ.get("FORGE_DURABLE_AUTONOMY") == "1":
            from ..common import data_root

            if hasattr(self, "_data_device") and data_root().stat().st_dev != self._data_device:
                raise QueueError("AUTHORITATIVE_DATA_DEVICE_CHANGED")
            self._data_device = data_root().stat().st_dev
        existing = getattr(self, "_existing_only", False)
        if existing:
            self._check_existing()
        try:
            c = sqlite3.connect(self.path.absolute().as_uri() + "?mode=rw", uri=True, timeout=BUSY_TIMEOUT_S,
                                isolation_level=None) if existing else sqlite3.connect(
                                    self.path, timeout=BUSY_TIMEOUT_S, isolation_level=None)
            _reject_private_queue(self.path)
            if existing:
                self._check_existing()
        except (OSError, sqlite3.Error) as exc:
            raise QueueError("AUTHORITATIVE_DATABASE_UNAVAILABLE") from exc
        except BaseException:
            if 'c' in locals():
                c.close()
            raise
        c.row_factory = sqlite3.Row
        try:
            _require_ordinary_schema(c)  # before the WAL conversion, which would change a private file
        except BaseException:
            c.close()
            raise
        c.execute("PRAGMA journal_mode=WAL")
        c.execute("PRAGMA synchronous=FULL")
        c.execute(f"PRAGMA busy_timeout={int(BUSY_TIMEOUT_S * 1000)}")
        c.execute("PRAGMA foreign_keys=ON")
        return c

    @contextmanager
    def wal_session(self):
        """Keep WAL open across a bounded batch of independent durable transactions.

        No transaction or lock is held here. Each tx still commits with FULL
        synchronization; other readers/writers and normal WAL checkpoints work
        unchanged. Closing the last connection after every small tx otherwise
        repeatedly checkpoints/unlinks the WAL and amplifies journal I/O.
        """
        keeper = self.connect()
        try:
            yield
        finally:
            keeper.close()

    @contextmanager
    def tx(self):
        """BEGIN IMMEDIATE: one writer at a time, serialised across processes."""
        c = self.connect()
        try:  # AFO-T065 (DB lock): a BEGIN that fails holds no transaction - report the lock, not a failed ROLLBACK
            c.execute("BEGIN IMMEDIATE")
        except BaseException:
            c.close()
            raise
        try:
            yield c
            c.execute("COMMIT")
        except QueueError as e:
            c.execute("ROLLBACK")
            if e.audit:  # a refusal is evidence: record it in its own transaction after the rollback
                c.execute("BEGIN IMMEDIATE")
                self._event(c, *e.audit)
                c.execute("COMMIT")
            raise
        except BaseException:
            c.execute("ROLLBACK")
            raise
        finally:
            c.close()

    def schema_version(self) -> int:
        with self.tx() as c:
            return c.execute("SELECT MAX(version) FROM afo_schema_version").fetchone()[0]

    # -- events (T018) -------------------------------------------------------------------------------------------
    def _event(
        self, c, etype: str, order_id: str, attempt_id: str | None = None, payload: dict | None = None,
        severity: str = "INFO", *, occurred_utc: str | None = None,
    ) -> str:
        n = c.execute("SELECT COUNT(*) FROM afo_lifecycle_events WHERE order_id=?", (order_id,)).fetchone()[0]
        rec = self._event_record(etype, order_id, attempt_id, payload, severity, n, occurred_utc or utc_now(), self.producer)
        c.execute(
            "INSERT OR IGNORE INTO afo_lifecycle_events (event_id, occurred_utc, type, order_id, attempt_id, record)"
            " VALUES (?,?,?,?,?,?)",
            (rec["event_id"], rec["occurred_utc"], rec["type"], order_id, attempt_id, json.dumps(rec)),
        )
        return rec["event_id"]

    @staticmethod
    def _event_record(etype, order_id, attempt_id, payload, severity, ordinal, occurred_utc,
                      producer=CONDUCTOR_EVENT_PRODUCER):
        payload = payload or {}
        etype = "afo." + re.sub(r"[^a-z0-9_]+", "_", etype.lower()).strip("_")  # contract: ^afo\.[a-z0-9_]+$
        psha = sha256_bytes(canonical_json(payload))
        eid = "afo-ev-" + sha256_bytes(canonical_json([etype, order_id, attempt_id, psha, ordinal]))[:24]
        rec = {
            "schema_version": "1.0",
            "event_id": eid,
            "occurred_utc": occurred_utc,
            "type": etype,
            "order_id": order_id,
            "attempt_id": attempt_id,
            "producer_id": producer,
            "correlation_id": order_id,
            "payload_sha256": psha,
            "severity": severity,
            "privacy": "INTERNAL",
            "evidence_refs": [],
        }
        contracts.require("queue-event", rec)
        return {**rec, "payload": payload}

    def events(self, order_id: str | None = None) -> list[dict]:
        with self.tx() as c:
            q = "SELECT record FROM afo_lifecycle_events" + (" WHERE order_id=?" if order_id else "") + " ORDER BY seq"  # noqa: S608 - fixed SQL text, values bound
            return [json.loads(r["record"]) for r in c.execute(q, (order_id,) if order_id else ())]

    def forward_events(self, emit=None) -> int:
        """Bridge to the 002 event ledger, once per event (forwarded flag set in the same transaction)."""
        from ..events.emit import emit as emit_default

        emit = emit or emit_default
        n = 0
        with self.tx() as c:
            for r in c.execute("SELECT seq, record FROM afo_lifecycle_events WHERE forwarded=0 ORDER BY seq").fetchall():
                rec = json.loads(r["record"])
                emit(
                    "workflow",
                    "INFO" if rec["severity"] in ("DEBUG", "INFO") else "WARN",
                    f"afo {rec['type']} {rec['order_id']}",
                    correlation_id=rec["order_id"],
                    payload_ref=rec["event_id"],
                )
                c.execute("UPDATE afo_lifecycle_events SET forwarded=1 WHERE seq=?", (r["seq"],))
                n += 1
        return n

    # -- intake (T017, T022) -------------------------------------------------------------------------------------
    def submit(self, env: dict, *, repo: Path, max_queued: int, approve=None) -> tuple[str, bool]:
        """Returns (order_id, created). Raises QueueError(REJECTED_INTAKE codes / CONFLICT)."""
        oid = _validate_intake(env, repo=repo, approve=approve, ordinary_submission=True)
        with self.tx() as c:
            return self._submit_in(c, env, oid, max_queued)

    def _submit_in(self, c, env: dict, oid: str, max_queued: int, *, private: bool = False) -> tuple[str, bool]:
        if private and (c is not self._prepared_connection or not private_schema_in(c)):
            raise QueueError("PRIVATE_PREPARED_ROUTE_REQUIRED")
        launch = {"launch_scope": PRIVATE_INTAKE_SCOPE,
                  "launch_envelope_sha256": sha256_bytes(canonical_json(env))} if private else {}
        row = c.execute("SELECT * FROM afo_work_orders WHERE order_id=?", (oid,)).fetchone()
        if row is not None:
            if private and (any(row[key] != value for key, value in launch.items())
                            or row["manifest_sha256"] != env["manifest_sha256"]):
                raise QueueError("CONFLICT", oid)
            if row["manifest_sha256"] != env["manifest_sha256"]:
                raise QueueError(
                    "CONFLICT",
                    f"{env['request_id']} already submitted with another manifest",
                    ("intake_conflict", oid, None, {"manifest_sha256": env["manifest_sha256"]}, "WARN"),
                )
            return oid, False
        queued = c.execute("SELECT COUNT(*) FROM afo_work_orders WHERE state IN ('QUEUED','PAUSED')").fetchone()[0]
        if queued >= max_queued:
            raise QueueError("INTAKE_BACKLOG_FULL", f"{queued} >= {max_queued}")
        now = time.time()
        c.execute(
            "INSERT INTO afo_work_orders (order_id, tenant_scope, request_id, manifest_sha256, input_manifest_ref,"
            f" envelope, priority, state, created_utc, created_epoch{''.join(', ' + key for key in launch)})"  # noqa: S608
            f" VALUES ({','.join('?' * (10 + len(launch)))})",
            (
                oid,
                env["tenant_scope"],
                env["request_id"],
                env["manifest_sha256"],
                env["input_manifest_ref"],
                json.dumps(env, sort_keys=True),
                env.get("priority", "NORMAL"),
                "SUBMITTED",
                utc_now(),
                now,
                *launch.values(),
            ),
        )
        self._event(c, "submitted", oid, payload={"request_id": env["request_id"]})
        self._transition(c, oid, "QUEUED", "intake checks passed")
        return oid, True

    # -- order transitions (T019) --------------------------------------------------------------------------------
    def _transition(self, c, oid: str, to: str, reason: str, expect_version: int | None = None, *,
                    event_at=None, **fields) -> bool:
        row = c.execute("SELECT state, version FROM afo_work_orders WHERE order_id=?", (oid,)).fetchone()
        if row is None:
            raise QueueError("NO_SUCH_ORDER", oid)
        if row["state"] == to:
            return False  # idempotent no-op, no duplicate event
        allowed = contracts.fsm()["allowed_order_edges"].get(row["state"], [])
        if to not in allowed or (expect_version is not None and expect_version != row["version"]):
            raise QueueError(
                "TRANSITION_DENIED",
                f"{row['state']}->{to}",
                (
                    "transition_denied",
                    oid,
                    None,
                    {"from": row["state"], "to": to, "reason": reason, "version": row["version"]},
                    "WARN",
                ),
            )
        if to == "WAITING_EXTERNAL_CHANGE":  # AFO-T051: the TTL runs from here
            fields.setdefault("waiting_since_epoch", time.time())
        if to == "QUALIFICATION_RECORDED":
            from .qualification_state import can_close

            if not can_close(c, oid):
                raise QueueError("QUALIFICATION_RESULT_AND_QUIESCENCE_REQUIRED", oid)
        sets = ", ".join(["state=?", "version=version+1"] + [f"{k}=?" for k in fields])
        n = c.execute(
            f"UPDATE afo_work_orders SET {sets} WHERE order_id=? AND version=?",  # noqa: S608
            (to, *fields.values(), oid, row["version"]),
        ).rowcount
        if n != 1:
            raise QueueError("CAS_LOST", oid)
        self._event(c, f"state:{to}", oid, payload={"from": row["state"], "reason": reason}, occurred_utc=event_at)
        return True

    def transition(self, oid: str, to: str, reason: str, expect_version: int | None = None, **fields) -> bool:
        with self.tx() as c:
            return self._transition(c, oid, to, reason, expect_version, **fields)

    def order(self, oid: str) -> dict | None:
        with self.tx() as c:
            r = c.execute("SELECT * FROM afo_work_orders WHERE order_id=?", (oid,)).fetchone()
            return dict(r) if r else None

    def orders(self, states: tuple[str, ...] | None = None) -> list[dict]:
        with self.tx() as c:
            q = "SELECT * FROM afo_work_orders" + (f" WHERE state IN ({','.join('?' * len(states))})" if states else "")  # noqa: S608 - fixed SQL text, values bound
            return [dict(r) for r in c.execute(q + " ORDER BY created_epoch", states or ())]

    # -- leases and fencing (T019) -------------------------------------------------------------------------------
    def acquire_lease(self, scope: str, owner: str, ttl: float, now: float | None = None) -> int | None:
        now = now or time.time()
        with self.tx() as c:
            return self._acquire_lease_in(c, scope, owner, ttl, now)

    @staticmethod
    def _acquire_lease_in(c, scope: str, owner: str, ttl: float, now: float) -> int | None:
        r = c.execute("SELECT * FROM afo_leases WHERE scope=?", (scope,)).fetchone()
        if r is None:
            c.execute("INSERT INTO afo_leases VALUES (?,?,?,?,?)", (scope, owner, 1, now + ttl, now))
            return 1
        if r["owner_id"] == owner and r["expires_epoch"] > now:
            c.execute("UPDATE afo_leases SET expires_epoch=?, heartbeat_epoch=? WHERE scope=?", (now + ttl, now, scope))
            return r["epoch"]
        if r["expires_epoch"] <= now:  # takeover after expiry: new epoch fences the old holder out
            c.execute(
                "UPDATE afo_leases SET owner_id=?, epoch=epoch+1, expires_epoch=?, heartbeat_epoch=? WHERE scope=?",
                (owner, now + ttl, now, scope),
            )
            return r["epoch"] + 1
        return None

    def fence_ok(self, c, scope: str, epoch: int) -> bool:
        r = c.execute("SELECT epoch FROM afo_leases WHERE scope=?", (scope,)).fetchone()
        return r is not None and r["epoch"] == epoch

    # -- outbox (T018) -------------------------------------------------------------------------------------------
    @staticmethod
    def _command_id(kind, idempotency_key):
        return "afo-cmd-" + sha256_bytes(canonical_json([kind, idempotency_key]))[:20]

    def _enqueue(self, c, kind: str, idem: str, oid: str, attempt_id: str | None, epoch: int, payload: dict,
                 *, private=False) -> str:
        from .operations import Intent, configured

        if private and (c is not self._prepared_connection or kind != "FABRO_LAUNCH"):
            raise QueueError("PRIVATE_PREPARED_ROUTE_REQUIRED")
        if not private and kind == "FABRO_LAUNCH" and configured():
            intent = Intent().read()
            if intent["mode"] != "RUNNING":
                raise QueueError("OPERATIONS_ADMISSION_FENCED")
            payload = {**payload, "operations_epoch": intent["epoch"]}
        cid = self._command_id(kind, idem)
        rec = {
            "schema_version": "1.0",
            "command_id": cid,
            "idempotency_key": idem,
            "command_type": kind,
            "order_id": oid,
            "attempt_id": attempt_id,
            "fencing_epoch": epoch,
            "state": "PENDING",
            "created_utc": utc_now(),
            "payload_ref": f"inline:{sha256_bytes(canonical_json(payload))[:16]}",
            "ack_ref": None,
            "retry_not_before_utc": None,
            "attempts": 0,
        }
        contracts.require("outbox-command", rec)
        cur = c.execute(
            "INSERT OR IGNORE INTO afo_commands_outbox (command_id, kind, idempotency_key, order_id, attempt_id,"
            " fencing_epoch, payload, state, created_utc) VALUES (?,?,?,?,?,?,?,?,?)",
            (cid, kind, idem, oid, attempt_id, epoch,
             canonical_json(payload).decode() if private else json.dumps(payload), "PENDING", rec["created_utc"]),
        )
        if private and cur.rowcount != 1:
            raise QueueError("PRIVATE_PREPARED_CLAIM_HELD")
        if cur.rowcount:
            self._event(c, f"command:{kind}", oid, attempt_id, {"command_id": cid, "idempotency_key": idem})
        return cid

    def commands(self, state: str | None = None) -> list[dict]:
        with self.tx() as c:
            q = "SELECT * FROM afo_commands_outbox" + (" WHERE state=?" if state else "") + " ORDER BY created_utc"  # noqa: S608 - fixed SQL text, values bound
            return [dict(r) for r in c.execute(q, (state,) if state else ())]

    def mark_command(self, cid: str, state: str, ack_ref: str | None = None) -> None:
        with self.tx() as c:
            c.execute(
                "UPDATE afo_commands_outbox SET state=?, ack_ref=COALESCE(?, ack_ref), attempts=attempts+1 WHERE command_id=?",
                (state, ack_ref, cid),
            )

    # -- control (pause/drain) and operator actions (T023) --------------------------------------------------------
    def set_control(self, key: str, value: str, actor: str, reason: str) -> None:
        self.set_controls({key: value}, actor, reason)

    def set_controls(self, values: dict, actor: str, reason: str, *, context=None) -> None:
        """One control transaction; optional provenance uses the existing event ledger.

        This records a caller's context, not a new authentication decision. Legacy
        single-key callers retain their action rows and do not acquire authority.
        """
        with self.tx() as c:
            applied = []
            for key, value in values.items():
                c.execute(
                    "INSERT INTO afo_control VALUES (?,?,?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value,"
                    " updated_utc=excluded.updated_utc, actor=excluded.actor",
                    (key, value, utc_now(), actor),
                )
                row = c.execute(
                    "INSERT INTO afo_operator_actions (action, actor, reason, utc) VALUES (?,?,?,?)",
                    (f"{key}={value}", actor, reason, utc_now()),
                )
                applied.append({"action_seq": row.lastrowid, "action": f"{key}={value}"})
            if context is not None:
                self._event(c, "operator_control", "afo-control", payload={"context": context, "applied": applied})

    def control(self) -> dict:
        with self.tx() as c:
            return {r["key"]: r["value"] for r in c.execute("SELECT key, value FROM afo_control")}

    # -- scheduler (T020) and admission (T021/T022) --------------------------------------------------------------
    def next_candidate(self, aging_s: float, now: float | None = None) -> dict | None:
        """FIFO with priority aging; ties retain submission order."""
        with self.tx() as c:
            return self._next_due_order(c, aging_s, now or time.time())

    @staticmethod
    def _next_due_order(c, aging_s, now):
        # One store holds either ordinary orders or one private order, never both.
        candidates = c.execute(
            "SELECT * FROM afo_work_orders WHERE state='QUEUED' AND not_before_epoch<=? ORDER BY created_epoch", (now,)
        )
        best = max(candidates, default=None, key=lambda order: (
            PRIORITY[order["priority"]] + (now - order["created_epoch"]) / aging_s, -order["created_epoch"]
        ))
        return dict(best) if best is not None else None

    def admit(
        self,
        oid: str,
        *,
        epoch: int,
        scope: str,
        policy_sha256: str,
        authorization_id: str | None,
        max_concurrent: int,
        qualification_ref: str | None = None,
        recovery_plan_id: str | None = None,
    ) -> str:
        """QUEUED -> ADMITTED and the FABRO_LAUNCH intent for attempt seq 1+, atomically, under the fencing epoch."""
        if qualification_ref is not None and (
            not isinstance(qualification_ref, str) or not re.fullmatch(r"qualification-014:[0-9a-f]{64}", qualification_ref)
        ):
            raise QueueError("QUALIFICATION_ADMISSION_REFERENCE_INVALID")
        with self.tx() as c:
            if not self.fence_ok(c, scope, epoch):
                raise QueueError("FENCED", f"epoch {epoch} is stale")
            return self._admit_in(c, oid, epoch=epoch, policy_sha256=policy_sha256,
                                  authorization_id=authorization_id, max_concurrent=max_concurrent,
                                  qualification_ref=qualification_ref, recovery_plan_id=recovery_plan_id)

    def _admit_in(self, c, oid: str, *, epoch: int, policy_sha256: str, authorization_id: str | None,
                  max_concurrent: int, qualification_ref: str | None = None,
                  recovery_plan_id: str | None = None, expected_version: int | None = None,
                  private_payload: dict | None = None) -> str:
        if private_payload is not None and (c is not self._prepared_connection or expected_version is None):
            raise QueueError("PRIVATE_PREPARED_ROUTE_REQUIRED")
        busy = c.execute(
            f"SELECT COUNT(*) FROM afo_work_orders WHERE state IN ({','.join('?' * len(ACTIVE_STATES))})",  # noqa: S608 - fixed SQL text, values bound
            ACTIVE_STATES,
        ).fetchone()[0]
        if busy >= max_concurrent:
            raise QueueError("CAPACITY", f"{busy} active >= {max_concurrent}")
        if self.control_in(c).get("paused") == "1" or self.control_in(c).get("draining") == "1":
            raise QueueError("PAUSED")
        self._transition(
            c,
            oid,
            "ADMITTED",
            "scheduler admission",
            expect_version=expected_version,
            admitted_utc=utc_now(),
            fencing_epoch=epoch,
            policy_sha256=policy_sha256,
            authorization_id=authorization_id,
        )
        seq = c.execute("SELECT COALESCE(MAX(seq), 0) + 1 FROM afo_attempts WHERE order_id=?", (oid,)).fetchone()[0]
        aid = f"{oid}-a{seq}"
        rec = {
            "schema_version": "1.0",
            "order_id": oid,
            "attempt_id": aid,
            "attempt_seq": seq,
            "state": "PREPARED",
            "workspace_ref": f"pending:{aid}",
            "factory_revision": "pending",
            "created_utc": utc_now(),
            "fabro_run_id": None,
            "fabro_server": None,
            "recovery_plan_id": recovery_plan_id,
            "exit_status": None,
            "terminal_package_status": None,
            "checkpoint_refs": [],
            "evidence_refs": [qualification_ref] if qualification_ref else [],
            "finished_utc": None,
        }
        contracts.require("attempt", rec)
        c.execute(
            "INSERT INTO afo_attempts (attempt_id, order_id, seq, state, record, created_utc) VALUES (?,?,?,?,?,?)",
            (aid, oid, seq, "PREPARED", json.dumps(rec), rec["created_utc"]),
        )
        if private_payload is not None:
            self._event(c, "attempt:PREPARED", oid, aid, {"from": None})
            self._enqueue(c, "FABRO_LAUNCH", f"launch:{aid}", oid, aid, epoch, private_payload, private=True)
        elif qualification_ref:
            self._event(
                c,
                "qualification_admitted",
                oid,
                aid,
                {"qualification_ref": qualification_ref, "purpose": "ROLE_PROTOCOL_FIXTURE_NO_PRODUCT_LAUNCH"},
            )
        else:
            self._enqueue(c, "FABRO_LAUNCH", f"launch:{aid}", oid, aid, epoch, {"attempt_id": aid})
        return aid

    @staticmethod
    def control_in(c) -> dict:
        return {r["key"]: r["value"] for r in c.execute("SELECT key, value FROM afo_control")}

    def defer(self, oid: str, reason: str, base_s: float = 60, cap_s: float = 3600, now: float | None = None) -> float:
        """Unavailable dependency: keep QUEUED, back off exponentially (bounded), record why."""
        now = now or time.time()
        with self.tx() as c:
            n = c.execute("SELECT defer_count FROM afo_work_orders WHERE order_id=?", (oid,)).fetchone()[0]
            wait = min(cap_s, base_s * 2 ** min(n, 16))
            c.execute(
                "UPDATE afo_work_orders SET not_before_epoch=?, defer_count=defer_count+1 WHERE order_id=?", (now + wait, oid)
            )
            self._event(c, "deferred", oid, payload={"reason": reason[:200], "wait_s": wait}, severity="WARN")
        return wait

    def attempts(self, oid: str) -> list[dict]:
        with self.tx() as c:
            return [
                {**dict(r), "record": json.loads(r["record"])}
                for r in c.execute("SELECT * FROM afo_attempts WHERE order_id=? ORDER BY seq", (oid,))
            ]

    def _attempt_transition(self, c, aid: str, to: str, *, event_at=None, **record_fields) -> None:
        r = c.execute("SELECT * FROM afo_attempts WHERE attempt_id=?", (aid,)).fetchone()
        if r is None:
            raise QueueError("NO_SUCH_ATTEMPT", aid)
        if r["state"] == to:
            return
        if to not in ATTEMPT_EDGES.get(r["state"], set()):
            raise QueueError(
                "ATTEMPT_TRANSITION_DENIED",
                f"{r['state']}->{to}",
                ("attempt_transition_denied", r["order_id"], aid, {"from": r["state"], "to": to}, "WARN"),
            )
        rec = {**json.loads(r["record"]), **record_fields, "state": to}
        contracts.require("attempt", rec)
        c.execute(
            "UPDATE afo_attempts SET state=?, record=?, finished_utc=? WHERE attempt_id=?",
            (to, json.dumps(rec), rec.get("finished_utc"), aid),
        )
        self._event(c, f"attempt:{to}", r["order_id"], aid, {"from": r["state"]}, occurred_utc=event_at)

    def attempt_transition(self, aid: str, to: str, **record_fields) -> None:
        with self.tx() as c:
            self._attempt_transition(c, aid, to, **record_fields)

    # -- external factory change (T051) and maintainer proposals (T048) ------------------------------------------
    def expire_waiting(self, ttl_s: float, now: float | None = None) -> list[str]:
        """WAITING_EXTERNAL_CHANGE is bounded: past the TTL the order is finalized BLOCKED (never waits forever)."""
        now = now or time.time()
        out = []
        for o in self.orders(("WAITING_EXTERNAL_CHANGE",)):
            if (o["waiting_since_epoch"] or 0) + ttl_s <= now:
                if self.transition(
                    o["order_id"],
                    "BLOCKED",
                    "WAITING_EXTERNAL_CHANGE_TTL",
                    terminal_reason=f"WAITING_EXTERNAL_CHANGE_TTL:{int(ttl_s)}s",
                ):
                    out.append(o["order_id"])
        return out

    def external_change_approved(self, oid: str, factory_revision: str, approval_ref: str, actor: str) -> None:
        """An externally approved and deployed factory change: the order re-enters the queue; admission then creates
        a NEW attempt on the deployed revision (the old attempt is never resumed in place)."""
        if not re.fullmatch(r"[0-9a-f]{7,40}", factory_revision) or not approval_ref.strip():
            raise QueueError("EXTERNAL_CHANGE_UNTRACEABLE", f"{factory_revision!r} {approval_ref!r}")
        with self.tx() as c:
            self._transition(
                c,
                oid,
                "QUEUED",
                f"external change {factory_revision[:12]} approved ({approval_ref[:80]})",
                waiting_since_epoch=None,
                not_before_epoch=0,
            )
            c.execute(
                "INSERT INTO afo_operator_actions (action, actor, reason, utc) VALUES (?,?,?,?)",
                ("external_change_approved", actor, f"{oid} {factory_revision} {approval_ref}"[:300], utc_now()),
            )
            self._event(
                c,
                "external_change_approved",
                oid,
                payload={"factory_revision": factory_revision, "approval_ref": approval_ref[:200]},
            )

    def record_proposal(self, rec: dict, status: str, order_id: str | None = None) -> int:
        contracts.require("maintenance-proposal", rec)
        if rec["auto_deployment_allowed"] is not False:  # schema const, repeated here: never relaxed by a schema edit
            raise QueueError("AUTO_DEPLOYMENT_FORBIDDEN", rec["proposal_id"])
        body = json.dumps(rec, sort_keys=True)
        with self.tx() as c:
            seq = c.execute(
                "INSERT INTO afo_maintainer_proposals (proposal_id, order_id, status, record, record_sha256,"
                " recorded_utc) VALUES (?,?,?,?,?,?)",
                (rec["proposal_id"], order_id, status, body, sha256_bytes(body.encode()), utc_now()),
            ).lastrowid
            self._event(
                c,
                f"proposal:{status}",
                order_id or rec["proposal_id"],
                payload={"proposal_id": rec["proposal_id"], "outcome": rec["outcome"]},
                severity="WARN" if status in ("QUARANTINED", "REJECTED") else "INFO",
            )
        return seq

    def proposal(self, pid: str) -> dict | None:
        with self.tx() as c:
            r = c.execute(
                "SELECT * FROM afo_maintainer_proposals WHERE proposal_id=? ORDER BY seq DESC LIMIT 1", (pid,)
            ).fetchone()
            return {**dict(r), "record": json.loads(r["record"])} if r else None

    @staticmethod
    def maintenance_proposals(path: Path) -> list[dict]:
        """Read the append-only proposal records without creating or migrating a database."""
        from contextlib import closing

        with closing(sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)) as c:
            return [json.loads(row[0]) for row in c.execute("SELECT record FROM afo_maintainer_proposals ORDER BY seq")]

    def proposal_history(self, pid: str) -> list[dict]:
        with self.tx() as c:
            return [
                {**dict(r), "record": json.loads(r["record"])}
                for r in c.execute("SELECT * FROM afo_maintainer_proposals WHERE proposal_id=? ORDER BY seq", (pid,))
            ]

    # -- backup / restore (T025) ---------------------------------------------------------------------------------
    def backup(self, dest: Path) -> dict:
        _reject_private_queue(dest)
        dest.parent.mkdir(parents=True, exist_ok=True)
        src = self.connect()
        try:
            out = sqlite3.connect(dest)
            try:
                _require_ordinary_schema(out)  # an existing private copy is never overwritten
                src.backup(out)
                ok = out.execute("PRAGMA integrity_check").fetchone()[0]
            finally:
                out.close()
        finally:
            src.close()
        dest.chmod(0o600)
        return {"path": str(dest), "integrity": ok, "sha256": hashlib.sha256(dest.read_bytes()).hexdigest()}

    @staticmethod
    def restore(backup: Path, target: Path) -> dict:
        _reject_private_queue(backup)
        _reject_private_queue(target)
        c = sqlite3.connect(backup)
        try:
            ok = c.execute("PRAGMA integrity_check").fetchone()[0]
            if ok != "ok":
                raise QueueError("BACKUP_CORRUPT", ok)
            _require_ordinary_schema(c)
        finally:
            c.close()
        if target.exists():
            raise QueueError("RESTORE_TARGET_EXISTS", str(target))  # never overwrite a live store
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(backup.read_bytes())
        target.chmod(0o600)
        return {"restored": str(target), "integrity": ok}


class ReadSnapshot(Store):
    """Bounded read-only view of the same Store for independent observation.

    Opens one consistent transaction, runs no migrations and creates no database.
    Existing read methods are reused; SQLite refuses every inherited mutation.
    """

    # CAPA-249: the guardian reads the whole mission ledger through one snapshot; 10,000 rows / 16 MiB was exceeded
    # by normal growth of the line history (owner rule: limits very high). The bound stops a runaway read only.
    MAX_ROWS, MAX_BYTES = 10_000_000, 1_000_000_000

    def __init__(self, path, *, max_rows=MAX_ROWS, max_bytes=MAX_BYTES, timeout_s=120):
        import math

        self.path = Path(path)
        _reject_private_queue(self.path)
        if self.path.is_symlink() or not self.path.is_file():
            raise QueueError("OBSERVATION_DATABASE_UNAVAILABLE")
        if (
            type(max_rows) is not int or not 1 <= max_rows <= self.MAX_ROWS
            or type(max_bytes) is not int or not 1 <= max_bytes <= self.MAX_BYTES
            or type(timeout_s) not in (int, float) or not math.isfinite(timeout_s) or not 0 < timeout_s <= 120
        ):
            raise QueueError("OBSERVATION_BOUND_INVALID")
        self.remaining_rows, self.remaining_bytes = max_rows, max_bytes
        self.timeout_s = timeout_s
        self.reader = None

    def __enter__(self):
        if self.reader is not None:
            raise QueueError("OBSERVATION_SNAPSHOT_ALREADY_OPEN")
        _reject_private_queue(self.path)
        self.deadline = time.monotonic() + self.timeout_s
        # CAPA-214 (TIM LL L43L): a fixed 2 s busy wait failed while the guardian held a write; bounded by the deadline
        c = sqlite3.connect(self.path.resolve().as_uri() + "?mode=ro", uri=True, timeout=max(2, min(60, self.timeout_s)),
                            isolation_level=None)

        def bounded_row(cursor, row):
            self.remaining_rows -= 1
            self.remaining_bytes -= sum(
                len(v.encode("utf-8")) if isinstance(v, str) else len(v) if isinstance(v, bytes) else 32 for v in row
            )
            if self.remaining_rows < 0 or self.remaining_bytes < 0:
                raise QueueError("OBSERVATION_SNAPSHOT_BOUND_EXCEEDED")
            return sqlite3.Row(cursor, row)

        c.row_factory = bounded_row
        c.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, self.remaining_bytes)
        c.set_progress_handler(lambda: int(time.monotonic() > self.deadline), 1000)
        try:
            c.execute("PRAGMA query_only=ON")
            _require_ordinary_schema(c)  # before BEGIN: the snapshot still starts at the caller's first read
            c.execute("BEGIN")
        except BaseException:
            c.close()
            raise
        self.reader = c
        return self

    def __exit__(self, *exc):
        self.reader.close()
        self.reader = None

    def connect(self):
        if self.reader is None or time.monotonic() > self.deadline:
            raise QueueError("OBSERVATION_SNAPSHOT_NOT_CURRENT")
        return self.reader

    @contextmanager
    def tx(self):
        yield self.connect()
