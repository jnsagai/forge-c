"""One real model task at a time, with a content-addressed, separately verifiable receipt."""

import os
import re
import time
from collections import Counter
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlparse

from ..common import canonical_json, sha256_bytes, utc_now
from . import profile, structured
from .swe2_acceptance import identity, read, write

PHASE = "SWE.3"
TEXT = {"type": "string", "minLength": 1}
NATIVE_BATCH = ContextVar("swe3_native_batch", default=None)
CHECKPOINT_IMPORT = ContextVar("swe3_checkpoint_import", default=False)
SCOPED_AUTHOR_REPAIR_TIMEOUT = 180.0
AUTHOR_CORRECTION_CHECKLIST = (
    "Complete the validator's checklist for this exact task before submitting the correction.",
    "Check every listed failure against its supplied source and correct only its affected fields.",
    "Recheck the corrected fields, preserve verified content, and keep notes about rejected claims out of the work product.",
)


class ContinueStage(Exception):
    """Return control to Fabro between model tasks after recording independently verifiable work."""


class CheckpointImportMiss(Exception):
    """The current rule and evidence bindings require fresh work."""


@contextmanager
def importing_checkpoints():
    token = CHECKPOINT_IMPORT.set(True)
    try:
        yield
    finally:
        CHECKPOINT_IMPORT.reset(token)


@dataclass
class NativeBatch:
    deadline: float
    receipt: str | None = None


@contextmanager
def native_batch(seconds=480):
    token = NATIVE_BATCH.set(NativeBatch(time.monotonic() + seconds))
    try:
        yield
    finally:
        NATIVE_BATCH.reset(token)


def obj(**fields):
    return {"type": "object", "additionalProperties": False, "required": list(fields), "properties": fields}


def array(item, minimum=0):
    return {"type": "array", "minItems": minimum, "items": item}


@dataclass(frozen=True)
class SingleItemRetryFields:
    """A field projection within one existing item; the other item fields remain byte-for-byte unchanged."""
    container: str
    fields: tuple[str, ...]


def scoped_retry_fields(previous, schema, affected):
    if not affected:
        return ()
    if isinstance(affected, SingleItemRetryFields):
        values = previous.get(affected.container) if isinstance(previous, dict) else None
        container = schema["properties"].get(affected.container, {})
        item = container.get("items", {})
        if (container.get("type") == "array" and item.get("type") == "object"
                and isinstance(values, list) and len(values) == 1 and isinstance(values[0], dict)
                and affected.fields and len(set(affected.fields)) == len(affected.fields)
                and set(affected.fields) < item.get("properties", {}).keys()
                and set(affected.fields) <= values[0].keys()):
            return affected
        return ()
    return affected if set(affected) < schema["properties"].keys() else ()


def scoped_retry_schema(schema, fields):
    if isinstance(fields, SingleItemRetryFields):
        properties = schema["properties"][fields.container]["items"]["properties"]
        selected = obj(**{name: properties[name] for name in fields.fields})
        return obj(**{fields.container: {**array(selected, minimum=1), "maxItems": 1}})
    return obj(**{field: schema["properties"][field] for field in fields})


def merge_scoped_retry(previous, reply, fields):
    if not isinstance(reply, dict):
        return None
    if isinstance(fields, SingleItemRetryFields):
        if set(reply) != {fields.container}:
            return None
        items = reply[fields.container]
        if (not isinstance(items, list) or len(items) != 1 or not isinstance(items[0], dict)
                or set(items[0]) != set(fields.fields)):
            return None
        return {**previous, fields.container: [{**previous[fields.container][0], **items[0]}]}
    return {**previous, **reply} if set(reply) == set(fields) else None


def source(path, value):
    data = value if isinstance(value, str) else canonical_json(value).decode()
    return {"path": path, "sha256": sha256_bytes(data.encode()), "text": data}


def save(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    write(path, value)


def last_note_attempt(directory, key):
    """The highest work-order-local note attempt of a task key in a note directory (0 when none)."""
    return max((int(file.stem.rsplit("-", 1)[1]) for file in directory.glob(f"{key}.visit-[0-9]*.json")), default=0)


def save_note(path, note, experimental):
    """Persist a task note. An experimental note is published once and never replaced (C2a.3b)."""
    if not experimental:
        return save(path, note)
    from ..afo.durable import immutable_bytes

    immutable_bytes(path, canonical_json(note) + b"\n", 0o600)


def checked_receipt(path, key, *, seal="receipt_sha256"):
    if not path.is_file() or path.is_symlink():
        return None
    d = read(path)
    body = {k: v for k, v in d.items() if k != seal}
    if identity(body) != d.get(seal):
        raise ValueError(f"SWE3_TASK_RECEIPT_CHANGED:{path.name}")
    return d if d["key"] == key else None


def previous_orders(current, previous):
    """Follow only hash-bound orders in this series. A shorter interrupted run need not erase older work."""
    from .swe3_order import load_order

    yield current
    seen = {current.resolve()}
    if previous is None:
        return
    order = load_order(current)
    if not order.get("previous") or Path(order["previous"]).resolve() != previous.resolve():
        raise ValueError("SWE3_TASK_UNBOUND_PREVIOUS_ORDER")
    while previous is not None:
        previous = previous.resolve()
        if previous in seen or previous.parent.parent != current.resolve().parent.parent or previous.name != current.name:
            raise ValueError("SWE3_TASK_LINEAGE_CHANGED")
        known = load_order(previous)
        if (known["input_receipt"], known["profile_sha256"]) != (order["input_receipt"], order["profile_sha256"]):
            raise ValueError("SWE3_TASK_LINEAGE_DIFFERENT_INPUT")
        seen.add(previous)
        yield previous
        previous = Path(known["previous"]) if known.get("previous") else None


class TaskRunner:
    def __init__(self, ws: Path, run: Path, profile_id: str, criteria_sha: str, previous=None, *, native_origin=None):
        # C2a.3a: the original registered workspace of a native rework candidate (execution authority only).
        self.native_origin = native_origin
        self.ws, self.run, self.previous = ws, run, previous
        self.draft_recovery = None
        self.profile = profile.load(profile_id)
        self.roles = profile.role_models(self.profile)
        runtime = self.profile["runtime"]
        if (
            not self.profile["local_only"]
            or set(self.roles) != {"author", "inspector"}
            or self.roles["author"] == self.roles["inspector"]
        ):
            raise ValueError("SWE3_INDEPENDENT_LOCAL_ROLES_REQUIRED")
        self.intake = {"criteria": criteria_sha, "profile": self.profile["_sha256"], "schema": "swe3-task/1"}
        self.context = int(runtime["context_limit_tokens"])
        self.gateway = os.environ.get("FORGE_LRTX_GATEWAY_URL", "")
        address = urlparse(self.gateway)
        if address.scheme != "http" or address.hostname not in {"localhost", "127.0.0.1", "::1"}:
            raise ValueError("SWE3_LOCAL_GPU_GATEWAY_REQUIRED")

    def _native_entry(self):
        """None: no native experiment call. Otherwise the keyword arguments for prepare_sender (C2a.3a)."""
        binding = ".forge-run/durable-binding.json"
        if getattr(self, "profile", {}).get("id") != "cpu":
            return None
        origin = getattr(self, "native_origin", None)
        if (self.ws / binding).is_file() or (origin is not None and (Path(origin) / binding).is_file()):
            return {"origin_ws": origin} if origin is not None else {}
        return None

    def perform(
        self,
        role,
        task,
        instructions,
        sources,
        schema,
        verify,
        *,
        criteria=(),
        reserve=6000,
        repair=None,
        return_review_proposal=False,
        receipt_only=False,
        proposal_only=False,
        include_retained_author_receipt=False,
        request_timeout=None,
        retry_fields=None,
        verified_retry=None,
        verified_retry_sources=None,
    ):
        if return_review_proposal and role != "inspector":
            raise ValueError("SWE3_ONLY_INSPECTOR_MAY_PARTITION_CHECKS")
        if proposal_only and (receipt_only or return_review_proposal):
            raise ValueError("SWE3_PROPOSAL_LOOKUP_REQUIRES_ITS_OWN_MODE")
        if include_retained_author_receipt and (role != "author" or not proposal_only):
            raise ValueError("SWE3_RETAINED_AUTHOR_LOOKUP_REQUIRES_PROPOSAL_MODE")
        binding = structured.RECOVERY_WORKSPACE.set(self.ws)
        try:
            return self._perform(
                role, task, instructions, sources, schema, verify, criteria, reserve, repair, return_review_proposal,
                receipt_only, proposal_only, include_retained_author_receipt, request_timeout, retry_fields, verified_retry,
                verified_retry_sources,
            )
        finally:
            structured.RECOVERY_WORKSPACE.reset(binding)

    def _perform(self, role, task, instructions, sources, schema, verify, criteria, reserve, repair, return_review_proposal,
                 receipt_only, proposal_only, include_retained_author_receipt, request_timeout, retry_fields, verified_retry,
                 verified_retry_sources):
        if not re.fullmatch(r"[a-zA-Z0-9._-]{1,180}", task):
            raise ValueError("SWE3_INVALID_TASK_ID")
        model = self.roles[role]
        agent = "swe3-" + role
        sk = structured.skill(agent)
        task_criteria = list(criteria)
        if role == "author" and isinstance(repair, dict) and repair.get("repair_brief"):
            sources = [
                source("assigned-repair-brief", repair["repair_brief"]),
                source("assigned-repair-plan", repair["plan"]),
                *sources,
            ]
            if repair.get("previous_comparisons"):
                sources.append(source("prior-repair-results", repair["previous_comparisons"]))
            task_criteria.append(
                "Complete the assigned repair brief and plan. Address the named defect, preserve the protected scope, "
                "and provide evidence that the specified check can be rerun."
            )
        elif role == "author" and repair:
            task_criteria.append("Complete this finding's checklist before moving on: " + str(repair))

        fixed = set()
        recovery = getattr(self, "draft_recovery", None) if role == "author" else None
        grant = None
        confirmation = None

        def packet(previous=None, issues=None, retained=False, fields=(), verified=None):
            correcting = role == "author" and bool(issues)
            correction_criteria = list(AUTHOR_CORRECTION_CHECKLIST) if correcting else []
            if retained:
                correction_criteria.append(
                    "The last trial did not improve the verified checks. Continue from the supplied retained draft "
                    "and make the smallest correction that addresses its remaining checks."
                )
            if grant:
                correction_criteria.append(
                    "Resume the supervisor-assigned repair using the retained draft. Correct the listed fields from "
                    "the sealed sources and preserve the existing behavior and unrelated approved material."
                )
            next_sources = sources
            reply_schema = schema
            task_instructions = instructions
            if confirmation or verified:
                correction, answer = (confirmation, grant["answer"]) if confirmation else verified
                confirmation_sources = verified_retry_sources if verified and verified_retry_sources is not None else sources
                next_sources = [*confirmation_sources, source("validated-scoped-correction", {"correction": correction, "fields": answer})]
                reply_schema = obj(correction={"enum": [correction]}, accepted={"type": "boolean"})
                task_instructions = (
                    "Review the supervisor's verified correction against the sealed evidence and assigned scope. "
                    if confirmation else "Review the source-verified identifier corrections against the sealed evidence. "
                ) + ("Return its exact correction identifier and whether you accept it. "
                     "The factory applies the verified fields only after you confirm them.")
                correction_criteria.append("Confirm only when the exact correction preserves the supported behavior and scope.")
            elif grant and "answer" in grant:
                next_sources = [*sources, source("validated-scoped-correction", grant["answer"])]
                reply_schema = {**schema, "properties": {
                    field: {**definition, "enum": [grant["answer"][field]]}
                    for field, definition in schema["properties"].items()
                }}
                correction_criteria.append("Confirm the verified correction by returning the supplied field values exactly.")
            elif fields:
                reply_schema = scoped_retry_schema(schema, fields)
                task_instructions += " Return only the named fields in the response schema. The factory preserves the remaining fields."
                if isinstance(fields, SingleItemRetryFields):
                    task_instructions += " Correct the exact source references for the supplied item. Preserve its existing observation and meaning."
            return structured.packet(
                phase=PHASE,
                role=agent,
                model=model,
                task=task,
                instructions=task_instructions,
                criteria=[*task_criteria, *correction_criteria],
                sources=next_sources,
                output_schema=reply_schema,
                previous=None if verified else previous,
                findings=issues,
                output_reserve=min(reserve, 1500) if verified or confirmation or isinstance(fields, SingleItemRetryFields) else reserve,
                sources_first=role == "inspector",
                **({"keep_fixed": {"findings": sorted(fixed)}} if correcting and fixed else {}),
            )

        first = packet()
        key = identity({**self.intake, "semantic_input": structured.semantic_key(first), "repair": repair})
        path = self.run / "tasks" / task / (key + ".json")
        draft_path = self.run / "unverified-tasks" / task / (key + ".json")
        previous, issues = None, []
        best_proposal = None
        expected = {"key": key, "task": task, "role": agent, "model": model, "skill": sk["sha256"]}
        for root in previous_orders(self.run, self.previous):
            use_receipt = not proposal_only or (include_retained_author_receipt and root != self.run)
            record = checked_receipt(root / "tasks" / task / (key + ".json"), key) if use_receipt else None
            if (
                record
                and all(record.get(k) == v for k, v in expected.items())
                and not structured.validate(record["answer"], schema)
                and not verify(record["answer"])
            ):
                if proposal_only:
                    return record
                if root != self.run:
                    save(path, record)
                if recovery:
                    recovery.completed(key, record["receipt_sha256"])
                return record
            if previous is not None and role != "author":
                continue
            draft = checked_receipt(root / draft_path.relative_to(self.run), key, seal="proposal_sha256")
            if draft and all(draft.get(k) == v for k, v in expected.items()):
                proposed = draft["answer"]
                if previous is not None and proposed == previous:
                    continue
                if not structured.validate(proposed, schema):
                    draft_issues = verify(proposed)
                    if proposal_only:
                        if not draft_issues:
                            return draft
                        continue
                    if not draft_issues:
                        body = {k: v for k, v in draft.items() if k != "proposal_sha256"}
                        record = {**body, "receipt_sha256": identity(body)}
                        save(path, record)
                        if recovery:
                            recovery.completed(key, record["receipt_sha256"])
                        return record
                    if return_review_proposal:
                        if root != self.run:
                            save(draft_path, draft)
                        return draft
                    if previous is None or Counter(draft_issues) < Counter(issues):
                        previous, issues = proposed, draft_issues
                        best_proposal = draft
        if receipt_only or proposal_only:
            return None
        if CHECKPOINT_IMPORT.get():
            raise CheckpointImportMiss(task)
        batch = NATIVE_BATCH.get()
        if batch and batch.receipt and time.monotonic() >= batch.deadline:
            raise ContinueStage(batch.receipt)
        if recovery:
            grant = recovery.permission(key)
        if grant and "answer" in grant and (structured.validate(grant["answer"], schema) or verify(grant["answer"])):
            if best_proposal is None:
                raise ValueError(f"SWE3_DRAFT_RECOVERY_PROPOSAL_UNBOUND:{task}")
            save(draft_path, best_proposal)
            recovery.defer(task, key, best_proposal["proposal_sha256"], issues, grant)
        if grant and any(isinstance(field, (dict, list)) for field in grant.get("answer", {}).values()):
            confirmation = grant.get("correction")
        best = Counter(issues) if role == "author" and previous is not None else None
        best_draft, best_issues = previous, issues
        retained = False
        attempted_corrections = set()
        remaining = 1 if grant else 3
        n = 0
        first_visit = last_note_attempt(path.parent, key) if batch or (recovery and recovery.scope) else 0
        authorization = (grant.get("request") or identity(grant)) if grant else None
        if batch and role == "author" and best_proposal and first_visit:
            last_visit = read(path.parent / f"{key}.visit-{first_visit}.json")
            retry = last_visit.get("native_retry")
            if retry:
                binding = {"key": key, "attempt": first_visit, "proposal": best_proposal["proposal_sha256"],
                           "authorization": authorization}
                if all(retry.get(field) == value for field, value in binding.items()):
                    sealed = {field: value for field, value in retry.items() if field != "sha256"}
                    if (retry.get("sha256") != identity(sealed) or type(retry["remaining"]) is not int
                            or not 1 <= retry["remaining"] <= 3):
                        raise ValueError(f"SWE3_NATIVE_RETRY_CHECKPOINT_CHANGED:{task}")
                    remaining = retry["remaining"]
                    fixed.update(retry["fixed"])
                    retained = retry["retained"]
                    attempted_corrections.update(retry.get("attempted_corrections", ()))

        def remember_retry(note):
            retry = {"key": key, "attempt": note["attempt"], "proposal": best_proposal["proposal_sha256"],
                     "authorization": authorization, "remaining": remaining, "fixed": sorted(fixed), "retained": retained}
            if attempted_corrections:
                retry["attempted_corrections"] = sorted(attempted_corrections)
            note["native_retry"] = {**retry, "sha256": identity(retry)}

        while remaining:
            n += 1
            fields = ()
            verified = None
            if role == "author" and verified_retry and best_proposal and issues and not grant:
                answer = verified_retry(previous, issues)
                if answer and not structured.validate(answer, schema) and not verify(answer):
                    correction = identity({"proposal": best_proposal["proposal_sha256"], "answer": answer})
                    if correction not in attempted_corrections:
                        verified = correction, answer
            if role == "author" and retry_fields and previous is not None and issues and not (grant and "answer" in grant):
                fields = scoped_retry_fields(previous, schema, retry_fields(previous, issues))
            p = first if n == 1 and previous is None and not grant else packet(previous, issues, retained, fields, verified)
            budget = p["accounting"]["estimated_prompt_tokens"] + (
                min(reserve, 1500) if verified or confirmation or isinstance(fields, SingleItemRetryFields) else reserve
            )
            if budget > self.context:
                raise ValueError(f"SWE3_REPARTITION_REQUIRED:{task}:{budget}")
            note = {"task": task, "role": agent, "model": model, "attempt": first_visit + n, "at": utc_now(), "key": key}
            native_visit = None
            entry = self._native_entry()
            if entry is not None:
                import uuid

                from ..afo import native_experiment_adapter, native_experiment_visit
                from ..afo.durable import Refused, digest

                request_id = "structured-request-" + uuid.uuid4().hex
                try:
                    native_visit = native_experiment_adapter.prepare_sender(self.ws, key, p, request_id, **entry)
                except Refused as exc:
                    save(self.run / "activity.json", {**note, "attempt": None, "request_id": request_id,
                                                       "state": "REFUSED_BEFORE_REGISTRATION", "code": exc.code})
                    raise
                if native_visit is not None:
                    scope = native_visit["scope"]
                    note.update(attempt=last_note_attempt(path.parent, key) + 1, request_id=request_id,
                                native_job_id=scope["job_id"], protected_visit=scope["visit"],
                                native_registration_sha256=digest({"schema": native_experiment_visit.VISIT,
                                                                   "scope": scope}))
            save(self.run / "activity.json", {**note, "state": "IN_FLIGHT"})
            # The configured factory gateway enforces local GPU residency and single-request admission.
            url = self.gateway
            if n > 1 and role == "inspector" and any("EMPTY" in x or "NOT_JSON" in x for x in issues):
                answer_url = os.environ.get("FORGE_SWE3_INSPECTOR_OUTPUT_RECOVERY_URL")
                if answer_url:
                    if urlparse(answer_url).hostname != urlparse(self.gateway).hostname:
                        raise ValueError("SWE3_RECOVERY_GATEWAY_CHANGED_HOST")
                    url = answer_url
            timeout = request_timeout
            expressly_bounded = role == "author" and (request_timeout is not None or confirmation is not None)
            scoped = bool(fields or verified or expressly_bounded)
            if scoped and (timeout is None or timeout > SCOPED_AUTHOR_REPAIR_TIMEOUT):
                timeout = SCOPED_AUTHOR_REPAIR_TIMEOUT
            call_options = {"timeout": timeout} if timeout is not None else {}
            if native_visit is not None:
                call_options["native_visit"] = native_visit
            ans = structured.call(p, url=url, stream=False, **call_options)
            if native_visit is not None:
                for field in ("refusal_code", "transport_failure"):
                    if field in ans:
                        note[field] = ans[field]
            scoped_timeout = scoped and ans.get("timed_out") is True
            truncated = ans.get("finish_reason") == "length"
            scoped_truncation = scoped and truncated
            if batch and ans["errors"] == ["CALL_REFUSED:admission_wait_timeout"]:
                note.update(result="WAITING_FOR_GATEWAY", packet=p["input_hash"], wall_ms=ans.get("wall_ms"))
                if role == "author" and best_proposal:
                    remember_retry(note)
                save_note(path.parent / f"{key}.visit-{note['attempt']}.json", note, native_visit is not None)
                save(self.run / "activity.json", {**note, "state": "WAITING_FOR_GATEWAY"})
                time.sleep(10)
                raise ContinueStage(identity(note))
            if verified:
                attempted_corrections.add(verified[0])
            issues = list(ans["errors"])
            if scoped_truncation and not issues:
                issues = ["OUTPUT_TRUNCATED_AT_RESERVE"]
            reply = ans.get("doc")
            if not issues and fields and not verified:
                reply = merge_scoped_retry(previous, reply, fields)
                if reply is None:
                    issues = ["SWE3_SCOPED_RETRY_FIELDS:provide exactly the affected fields"]
            previous = reply
            confirmed = confirmation or (verified[0] if verified else None)
            if not issues and confirmed:
                if previous == {"correction": confirmed, "accepted": True} and previous["accepted"] is True:
                    previous = grant["answer"] if confirmation else verified[1]
                else:
                    if previous == {"correction": confirmed, "accepted": False} and previous["accepted"] is False:
                        note["declined_verified_correction"] = confirmed
                    issues = ["SWE3_DRAFT_RECOVERY_CORRECTION_SCOPE:confirm the verified correction identifier"]
            retained = False
            proposal = None
            if not issues:
                body = {**expected, "packet": p["input_hash"], "at": utc_now(), "answer": previous}
                if confirmed:
                    body["confirmed_correction"] = confirmed
                proposal = {**body, "proposal_sha256": identity(body)}
                # Preserve recoverable evidence while the validators run. This conveys no verification credit.
                if role != "author" or best is None:
                    save(draft_path, proposal)
                issues = (["SWE3_DRAFT_RECOVERY_CORRECTION_SCOPE:confirm the verified fields exactly"]
                          if grant and "answer" in grant and previous != grant["answer"] else verify(previous))
            progress = False
            if role == "author" and proposal is not None:
                if issues:
                    current = Counter(issues)
                    progress = best is not None and current < best
                    if progress:
                        fixed.update(best.keys() - current.keys())
                        save(draft_path, proposal)
                    if best is None or progress:
                        best, best_draft, best_issues = current, previous, issues
                        best_proposal = proposal
                elif best is not None:
                    save(draft_path, proposal)
            last_issues = issues
            if role == "author" and issues and best_draft is not None:
                retained = previous != best_draft or issues != best_issues
                previous, issues = best_draft, best_issues
            remaining = 3 if progress else remaining - 1
            interrupted = scoped_timeout or scoped_truncation
            failed_bounded_repair = (verified or expressly_bounded) and interrupted
            if (failed_bounded_repair or (grant and truncated)) and recovery and recovery.scope and best_proposal:
                remaining = 0
            terminal_call = any(e.startswith("CALL_REFUSED") and not any(x in e for x in ("EMPTY", "TIMEOUT"))
                                for e in last_issues)
            checkpoint_retry = (batch and role == "author" and best_proposal and remaining and last_issues
                                and not terminal_call and time.monotonic() >= batch.deadline)
            note.update(
                wall_ms=ans.get("wall_ms"),
                usage=ans.get("usage"),
                packet=p["input_hash"],
                result="REVISE" if last_issues else "VALID",
                issues=[e.partition(":")[0] for e in last_issues[:8]],
                verified_progress=progress,
                **({"scoped_retry_timed_out": True} if scoped_timeout else {}),
                **({"scoped_retry_truncated": True} if scoped_truncation else {}),
                **({"retained_verified_draft": True} if retained else {}),
            )
            if checkpoint_retry:
                remember_retry(note)
            if native_visit is not None and not last_issues:
                note["receipt_sha256"] = identity(body)
            save_note(path.parent / f"{key}.visit-{note['attempt']}.json", note, native_visit is not None)
            if not last_issues:
                record = {**body, "receipt_sha256": identity(body)}
                save(path, record)
                if recovery:
                    recovery.completed(key, record["receipt_sha256"])
                if batch is not None:
                    batch.receipt = record["receipt_sha256"]
                return record
            if return_review_proposal and not ans["errors"]:
                return {**body, "proposal_sha256": identity(body)}
            if terminal_call:
                break
            if checkpoint_retry:
                save(self.run / "activity.json", {**note, "state": "RETRY_CHECKPOINT"})
                raise ContinueStage(best_proposal["proposal_sha256"])
        provider_errors = ans["errors"]
        recoverable_output = (not provider_errors or interrupted or truncated
                              or (len(provider_errors) == 1 and provider_errors[0].startswith("NOT_JSON:")))
        if recovery and recovery.scope and best_proposal and best_issues and recoverable_output:
            save(draft_path, best_proposal)
            recovery.defer(task, key, best_proposal["proposal_sha256"], best_issues, grant)
        raise ValueError(f"SWE3_TASK_REQUIRES_MAINTENANCE:{task}:" + ",".join(i[:130] for i in last_issues[:4]))
