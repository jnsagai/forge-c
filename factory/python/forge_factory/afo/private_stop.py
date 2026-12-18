"""One bounded reconciliation cycle for an explicitly scoped private STOP."""

from __future__ import annotations

import sqlite3
import subprocess
from contextlib import ExitStack
from dataclasses import dataclass

import yaml

from ..fabro.private_observation import RUN_ID
from ..reliability.recovery import RecoveryError
from . import private_cancel_terminal, private_native_cancellation, private_prepared_launch as prepared
from . import private_pre_send_closure, private_terminal_settlement
from .durable import Refused

PENDING = "PRIVATE_STOP_PENDING"
SETTLED = "PRIVATE_STOP_SETTLED"
NOT_REQUESTED = "PRIVATE_STOP_NOT_REQUESTED"
ATTENTION = "PRIVATE_STOP_ATTENTION"
SCOPE_UNVERIFIED = "PRIVATE_STOP_SCOPE_UNVERIFIED"
SELECTION_CHANGED = prepared.PRIVATE_STOP_SELECTION_CHANGED
CLOSE = "close_ended_private_before_send"
CANCEL = "request_ended_private_cancel"
REPLAY = "replay_ended_private_native"
FINALIZE = "finalize_ended_private_native"
TERMINAL_VERSIONS = (14, 15, 16, 17, 19)
EXPECTED_FAILURES = (OSError, sqlite3.Error, ValueError, KeyError, TypeError, RuntimeError,
                     OverflowError, subprocess.SubprocessError, yaml.YAMLError)


@dataclass(frozen=True)
class _Selection:
    version: int
    expected: prepared._PrivateStopSelection
    operation: str


def _result(status, operation=None, action_result=None):
    return {"status": status, "settled": status == SETTLED, "operation": operation, "action_result": action_result}


def _refusal(operation=None, exc=None):
    code = getattr(exc, "code", None)
    if code != SELECTION_CHANGED:
        code = SCOPE_UNVERIFIED
    return _result(ATTENTION, operation, {"rejected": code})


def _select_operation(custody, reader, version, source, worker_grant, stack):
    if version in (10, 11, 16):
        return CLOSE, None
    if version in (14, 15, 17, 19):
        return REPLAY, None
    if version in (13, 18):
        return CANCEL, None
    if version == 12:
        journal = stack.enter_context(prepared._retained_private_journal(custody.journal))
        try:
            predecessor = private_pre_send_closure._read_predecessor(custody, reader, journal, version)
        except (Refused, RecoveryError):
            history = private_native_cancellation._read_history(reader, version)
            scope = private_native_cancellation._open_scope(stack, source, custody, worker_grant, journal, reader, version, history)
            return CANCEL, lambda: scope.check(history)
        return CLOSE, lambda: private_pre_send_closure._recheck_launch_absence(custody, journal, predecessor)
    raise Refused(SCOPE_UNVERIFIED)


def _select(root, source, envelope, worker_grant, *, expected_control=None):
    with prepared._retained_historical_custody(root, source, envelope) as custody, ExitStack() as stack:
        selected = prepared._private_stop_selection(custody)
        if expected_control is not None and selected.control_sha256 != expected_control:
            raise Refused(SELECTION_CHANGED)
        if custody.control["mode"] != "STOPPED":
            return None
        prepared._require_private_stop_selection(custody, selected)
        with private_cancel_terminal._read_selected_image(custody, selected.queue_revision, allow_cold=True) as (reader, version):
            if version in TERMINAL_VERSIONS:
                custody.verify(selected.queue_revision)
            operation, verify_proof = _select_operation(custody, reader, version, source, worker_grant, stack)
        if verify_proof is not None:
            verify_proof()
        prepared._require_private_stop_selection(custody, selected)
        return _Selection(version, selected, operation)


def _call(operation, root, source, envelope, worker_grant, selection, *, run_id=None):
    actions = {
        CLOSE: private_pre_send_closure.close_ended_private_before_send,
        CANCEL: private_native_cancellation.request_ended_private_cancel,
        REPLAY: private_terminal_settlement.replay_ended_private_native,
        FINALIZE: private_terminal_settlement.finalize_ended_private_native,
    }
    kwargs = {"expected_selection": selection.expected}
    if operation == FINALIZE:
        kwargs["expected_run_id"] = run_id
    return actions[operation](root, source, envelope, worker_grant, **kwargs)


def reconcile(root, source, envelope, worker_grant):
    """Reconcile the exact private scope once; no ordinary recovery fallback."""
    operation = None
    try:
        first = _select(root, source, envelope, worker_grant)
        if first is None:
            return _result(NOT_REQUESTED)
        operation = first.operation
        action = _call(operation, root, source, envelope, worker_grant, first)
        if type(action) is not dict:
            return _refusal(operation)
        if operation == CANCEL and action.get("status") == "TERMINAL_OBSERVED":
            run_id = action.get("run_id")
            if not isinstance(run_id, str) or not RUN_ID.fullmatch(run_id):
                return _refusal(operation)
            operation = None
            try:
                second = _select(root, source, envelope, worker_grant, expected_control=first.expected.control_sha256)
                if second is None:
                    raise Refused(SELECTION_CHANGED)
                if second.operation == CANCEL and second.version in (12, 13, 18) and second.expected.rollback_revision is None:
                    operation = FINALIZE
                elif second.operation == REPLAY:
                    operation = REPLAY
                else:
                    raise Refused(SELECTION_CHANGED)
            except EXPECTED_FAILURES:
                return _refusal(exc=Refused(SELECTION_CHANGED))
            action = _call(operation, root, source, envelope, worker_grant, second, run_id=run_id)
            if type(action) is not dict:
                return _refusal(operation)
            if action.get("status") == "NATIVE_SETTLED" and action.get("run_id") != run_id:
                return _refusal(operation)
        status = action.get("status")
        if status in ("CANCEL_ACKNOWLEDGED", "CANCEL_WAIT", "NATIVE_SETTLED", "PRIVATE_ORDER_CLOSED"):
            return _result(PENDING, operation, action)
        if status in ("CANCEL_ATTENTION", "SETTLEMENT_REQUIRED"):
            return _result(ATTENTION, operation, action)
        return _refusal(operation)
    except EXPECTED_FAILURES as exc:
        return _refusal(operation, exc)


def reconcile_envelope(root, source, envelope_path, worker_grant):
    """Shared private CLI entry; a malformed envelope is an attention state."""
    try:
        envelope = prepared.read_prepared_envelope(envelope_path)
    except EXPECTED_FAILURES as exc:
        return _refusal(exc=exc)
    return reconcile(root, source, envelope, worker_grant)


def exit_code(result):
    return 2 if result["status"] == ATTENTION else 0
