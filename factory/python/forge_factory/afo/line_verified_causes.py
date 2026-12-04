"""Source-bound holds for verified factory causes after their FIX is qualified.

An effectiveness observation is not proof that a running campaign has deployed
the fix. This read-only view leaves the open-CAPA map and recorded classifications
alone. A hold needs an independent PRESENT receipt for the failed source; release
needs an eligible promotion containing this cause's ABSENT prevention receipt.
"""
from __future__ import annotations

import json
import re
import sqlite3
from contextlib import closing
from pathlib import Path

from ..inspection.completeness import scoped_retry_code

REV = re.compile(r"[0-9a-f]{40}")
WO = re.compile(r"(?:^|:)(WO-[A-Za-z0-9_-]{1,180})(?=:|$)")
CAPA = re.compile(r"(?:L)?CAPA-\d{3,}")
REPRODUCER = re.compile(r"RPR-\d+|AFO-[A-Za-z0-9-]{3,80}")
RETRY_HOLD = "WAITING_CAPA_VERIFICATION:"
REFUTATION_LINK = "WORK_ORDER_CAUSE_REFUTATION"


def latest_failure(attempts):
    return max((a for a in attempts if a.status == "ENDED" and a.verdict == "NO"),
               key=lambda a: ((a.created or 0), a.n), default=None)


class Guard:
    def __init__(self, path: Path | None):
        self.path = Path(path) if path is not None else None
        self.causes = []
        if self.path is None or not self.path.is_file():
            return
        try:
            with closing(self._db()) as db:
                for cid, raw, state, verified in db.execute(
                    "SELECT capa_id,record,state,root_cause_status FROM cre_capa "
                    "WHERE root_cause_status='VERIFIED' AND state IN ('EFFECTIVENESS_OBSERVING','CLOSED')"
                ):
                    try:
                        record = json.loads(raw)
                        if record.get("root_cause_status") != verified or record.get("state") != state:
                            continue
                        rpr = record.get("reproducer_id")
                        if not isinstance(rpr, str) or not re.fullmatch(r"RPR-[0-9]+", rpr):
                            continue
                        links = db.execute("SELECT kind,ref FROM cre_capa_links WHERE capa_id=?", (cid,)).fetchall()
                        fixes = {ref for kind, ref in links if kind == "FIX_REVISION" and REV.fullmatch(ref)}
                        fingerprints = {ref for kind, ref in links if kind == "FINGERPRINT"}
                        sources = {m[1] for value in record.get("incident_ids", []) if isinstance(value, str)
                                   for m in WO.finditer(value)}
                        if not sources or not fingerprints:
                            continue
                        eligible = any(self._fix(db, ref, fixes, rpr) for kind, ref in links
                                       if kind == "PROMOTION_DECISION")
                        if eligible:
                            present = {rev for (rev,) in db.execute(
                                "SELECT revision FROM cre_reproducer_runs WHERE reproducer_id=? AND role='BASELINE' "
                                "AND verdict='SYMPTOM_PRESENT' AND exit_code=1", (rpr,)) if REV.fullmatch(rev)}
                            self.causes.append({"capa": cid, "reproducer": rpr, "sources": sources,
                                                "fingerprints": fingerprints, "present_revisions": present})
                    except (ValueError, TypeError, AttributeError, KeyError):
                        continue  # an unverified/malformed record never becomes an active cause
        except sqlite3.Error:
            self.causes = []

    def _db(self):
        return sqlite3.connect("file:" + str(self.path) + "?mode=ro", uri=True)

    @staticmethod
    def _decision(db, did, revision=None):
        row = db.execute("SELECT candidate,baseline,record FROM cre_promotion_decisions WHERE decision_id=?",
                         (did,)).fetchone()
        if not row or (revision is not None and row[0] != revision):
            return None
        record = json.loads(row[2])
        if (record.get("decision") != "ELIGIBLE_FOR_OFFLINE_REVIEW"
                or record.get("evaluator_kind") != "INDEPENDENT_DETERMINISTIC_RUNNER"):
            return None
        return row[0], row[1], {g["name"]: g for g in record.get("hard_gates", [])}

    @staticmethod
    def _receipt(db, rpr, revision, verdict, code, references=None, role=None):
        rows = db.execute("SELECT run_id,role FROM cre_reproducer_runs WHERE reproducer_id=? AND revision=? "
                          "AND verdict=? AND exit_code=?", (rpr, revision, verdict, code))
        return any((references is None or "reproducer-run:" + rid in references)
                   and (role is None or kind == role) for rid, kind in rows)

    def _fix(self, db, did, revisions, rpr):
        decision = self._decision(db, did)
        if not decision or decision[0] not in revisions:
            return False
        candidate, baseline, gates = decision
        gate = gates.get("reproducer", {})
        refs = gate.get("evidence_refs", [])
        return (gate.get("result") == "PASS"
                and self._receipt(db, rpr, baseline, "SYMPTOM_PRESENT", 1, refs)
                and self._receipt(db, rpr, candidate, "SYMPTOM_ABSENT", 0, refs))

    def _replacement(self, db, revision, rpr):
        for (did,) in db.execute("SELECT decision_id FROM cre_promotion_decisions WHERE candidate=?", (revision,)):
            try:
                decision = self._decision(db, did, revision)
            except (ValueError, TypeError, AttributeError, KeyError):
                continue
            if not decision:
                continue
            gate = decision[2].get("prevention", {})
            if (gate.get("result") == "PASS" and self._receipt(
                    db, rpr, revision, "SYMPTOM_ABSENT", 0, gate.get("evidence_refs", []), role="PREVENTION")):
                return True
        return False

    def blocked(self, attempt, revision, records):
        """Return a known-cause hold reason, without relabeling attempts or changing counters."""
        if (not self.causes or attempt is None or attempt.status != "ENDED" or attempt.verdict != "NO"
                or not attempt.rec or not attempt.core or not REV.fullmatch(attempt.revision or "")):
            return None
        fp = attempt.core.get("cre_fingerprint") or attempt.core.get("fingerprint")
        for cause in self.causes:
            if fp not in cause["fingerprints"] or attempt.revision not in cause["present_revisions"]:
                continue
            for source_wo in cause["sources"]:
                try:
                    source = records.attempt(source_wo, attempt.phase, 0)
                except (KeyError, StopIteration):
                    continue
                if (not source or source.status != "ENDED" or source.verdict != "NO" or not source.rec
                        or source.phase != attempt.phase or source.revision != attempt.revision
                        or source.rec.get("tag") != attempt.rec.get("tag")):
                    continue
                original_gate = (getattr(source, "core", None) or {}).get("gate_cause") or {}
                current_gate = attempt.core.get("gate_cause") or {}
                if (original_gate.get("reason_code") and current_gate.get("reason_code")
                        and original_gate["scoped_id"] != current_gate["scoped_id"]):
                    continue
                qualified = False
                if revision != attempt.revision:
                    try:
                        with closing(self._db()) as db:
                            qualified = self._replacement(db, revision, cause["reproducer"])
                    except (sqlite3.Error, ValueError, TypeError, AttributeError, KeyError):
                        pass  # inability to prove a replacement cannot release an already proven source hold
                if not qualified:
                    return "WAITING_EXTERNAL_CHANGE:" + cause["capa"]
        return None


class FactoryRetryGate:
    """Read the independent owner's CRE receipts before admitting another Omniverse run."""

    def __init__(self, path: Path, includes):
        self.path = path
        self.includes = includes

    @staticmethod
    def _linked_capas(db, attempt):
        core, run = attempt.core or {}, attempt.rec or {}
        prefix = f"WORK|{run.get('tag')}|{core.get('phase') or attempt.phase}|FACTORY_DEFECT|"
        rows = db.execute(
            "SELECT w.capa_id, k.ref FROM cre_capa_links w JOIN cre_capa_links k ON w.capa_id=k.capa_id "
            "WHERE w.kind='WORK_ORDER' AND w.ref=? AND k.kind='FAILURE_KEY'", (attempt.wo,),
        )
        error = str(core.get("error_code") or "")
        if scoped_retry_code(error):
            return sorted({cid for cid, key in rows if CAPA.fullmatch(cid) and key == prefix + error})
        ids = {cid for cid, key in rows if CAPA.fullmatch(cid) and key.startswith(prefix)}
        named = str(core.get("capa") or "")
        if not ids and CAPA.fullmatch(named):
            ids.add(named)
        return sorted(ids)

    def blocked(self, attempt, revision):
        if attempt is None or attempt.status != "ENDED" or attempt.verdict != "NO":
            return None
        core, queue = attempt.core or {}, attempt.queue or {}
        if core.get("route") == "CANCELLED":
            return None
        named = str(core.get("capa") or "")
        needs_proof = (core.get("class") in {"FACTORY_DEFECT", "UNKNOWN"}
                       or queue.get("terminal_reason") == "MAINTENANCE_BLOCKED"
                       or CAPA.fullmatch(named))
        try:
            with closing(sqlite3.connect(self.path.as_uri() + "?mode=ro", uri=True, timeout=.25)) as db:
                db.execute("BEGIN")  # CAPA state, proof and promotion must agree in one read snapshot
                ids = self._linked_capas(db, attempt)
                if not ids:
                    return RETRY_HOLD + "CAPA_REQUIRED" if needs_proof else None
                qualified = False
                for cid in ids:
                    if self._qualified(db, cid, attempt.revision, revision):
                        qualified = True
                    elif not self._refuted(db, cid, attempt, revision):
                        return RETRY_HOLD + cid
                return None if qualified else RETRY_HOLD + "CAPA_REQUIRED"
        except (OSError, sqlite3.Error, ValueError, KeyError, AttributeError, TypeError):
            if needs_proof:
                return RETRY_HOLD + (named if CAPA.fullmatch(named) else "EVIDENCE_UNAVAILABLE")
            return None

    def _refuted(self, db, cid, attempt, target):
        """Use a diagnosis for this failed order without changing the historical CAPA."""
        failed = attempt.revision
        if not REV.fullmatch(failed or "") or not REV.fullmatch(target or "") or failed == target:
            return False
        rows = db.execute("SELECT ref FROM cre_capa_links WHERE capa_id=? AND kind=?", (cid, REFUTATION_LINK))
        receipts = set()
        for (raw,) in rows:
            try:
                link = json.loads(raw)
            except (TypeError, ValueError):
                continue
            if (isinstance(link, dict) and link.get("order_id") == attempt.wo
                    and link.get("failed_revision") == failed and isinstance(link.get("diagnostic_receipt"), str)):
                receipts.add(link["diagnostic_receipt"])
        if not receipts:
            return False

        row = db.execute("SELECT record,state,root_cause_status FROM cre_capa WHERE capa_id=?", (cid,)).fetchone()
        if not row:
            return False
        record = json.loads(row[0])
        rpr = record.get("reproducer_id") or ""
        if (record.get("state") != row[1] or record.get("root_cause_status") != row[2]
                or not REPRODUCER.fullmatch(rpr)):
            return False
        refs = record.get("root_cause_evidence_refs") or []
        fixes = db.execute("SELECT ref FROM cre_capa_links WHERE capa_id=? AND kind='FIX_REVISION'", (cid,))
        if not any(REV.fullmatch(fix) and self.includes(fix, failed)
                   and Guard._receipt(db, rpr, fix, "SYMPTOM_ABSENT", 0, refs, "CANDIDATE") for (fix,) in fixes):
            return False
        return (Guard._receipt(db, rpr, failed, "SYMPTOM_ABSENT", 0, receipts, "DIAGNOSTIC")
                and Guard._receipt(db, rpr, target, "SYMPTOM_ABSENT", 0, role="DIAGNOSTIC")
                and not any(Guard._receipt(db, rpr, rev, "SYMPTOM_PRESENT", 1) for rev in (failed, target)))

    def _qualified(self, db, cid, failed, target):
        if not REV.fullmatch(failed or "") or not REV.fullmatch(target or "") or failed == target:
            return False
        row = db.execute("SELECT record,state,root_cause_status FROM cre_capa WHERE capa_id=?", (cid,)).fetchone()
        if (not row or row[2] != "VERIFIED"
                or row[1] not in {"PREVENTION_TESTED", "EFFECTIVENESS_OBSERVING", "EFFECTIVE", "CLOSED"}):
            return False
        record = json.loads(row[0])
        rpr = record.get("reproducer_id") or ""
        if (record.get("state") != row[1] or record.get("root_cause_status") != row[2]
                or not REPRODUCER.fullmatch(rpr)):
            return False
        refs = record.get("root_cause_evidence_refs") or []
        if not Guard._receipt(db, rpr, failed, "SYMPTOM_PRESENT", 1, role="BASELINE"):
            return False
        fixes = [rev for (rev,) in db.execute(
            "SELECT ref FROM cre_capa_links WHERE capa_id=? AND kind='FIX_REVISION'", (cid,)
        ) if REV.fullmatch(rev)]
        if not any(Guard._receipt(db, rpr, fix, "SYMPTOM_ABSENT", 0, refs, "CANDIDATE")
                   and self.includes(fix, target) for fix in fixes):
            return False
        registered = db.execute(
            "SELECT registered_revision FROM cre_prevention_tests WHERE test_id=? AND capa_id=? AND reproducer_id=?",
            (record.get("prevention_test_id"), cid, rpr),
        ).fetchone()
        if not registered:
            return False
        return any(self._current_proof(db, decision, target, rpr, registered[0]) for (decision,) in db.execute(
            "SELECT decision_id FROM cre_promotion_decisions WHERE candidate=?", (target,)
        ))

    @staticmethod
    def _current_proof(db, decision, target, rpr, registered):
        evaluated = Guard._decision(db, decision, target)
        if not evaluated:
            return False
        gates = evaluated[2]
        for name, role in (("prevention", "PREVENTION"), ("reproducer", "CANDIDATE")):
            gate = gates.get(name, {})
            if gate.get("result") == "PASS" and Guard._receipt(
                    db, rpr, target, "SYMPTOM_ABSENT", 0, gate.get("evidence_refs", []), role):
                return True
        # The owner observer registers an independent regression for staged tests
        # that are still outside the global prevention manifest.
        return registered == target and Guard._receipt(db, rpr, target, "SYMPTOM_ABSENT", 0, role="REGRESSION")
