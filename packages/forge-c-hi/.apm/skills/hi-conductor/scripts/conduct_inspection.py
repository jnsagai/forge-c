"""Inspection: item and set rounds, the coverage matrix, finding identity, rework of one item. Part of the conductor (conduct.py)."""
from __future__ import annotations

from conduct_common import *  # noqa: F401,F403 - the conductor's shared names
from conduct_common import __version__, _terminate  # noqa: F401


class InspectionMixin:
    def inspect(self, stage: str, phase: str, rnd: int, items: list[str], carried: list[dict]) -> list[dict]:
        kw = {"round": rnd, "items": items}
        if phase == "set" and self.returned:
            kw["returned"] = self.returned
        if phase == "set":
            kw = self.with_retests(stage, kw)
            given = [a for a in answers.recorded(self.root) if a["stage"] == stage]
            if given:
                kw["answers"] = [{k: a[k] for k in ("open_point", "question", "answer", "answered_by")} for a in given]
        if carried:
            kw["findings"] = [{k: f[k] for k in ("id", "checklist_item", "target_id", "severity", "description")}
                              for f in carried]
        reply = self.run_role("inspector", stage, phase, **kw)
        if self.dry_run:
            return []
        if not isinstance(reply, dict) or not isinstance(reply.get("findings"), list):
            self.event(stage=stage, step="reply", role="inspector", status="unparseable")
            reply = self.run_role("inspector", stage, phase, **kw)  # one retry
            if not isinstance(reply, dict) or not isinstance(reply.get("findings"), list):
                raise Blocked(f"the inspector reply for {stage} {phase} round {rnd} is not a findings object")
        binding = self.project["roles"]["inspector"]
        raised_by = provenance(role="inspector", skill=stages()[stage]["inspector_skill"], skill_version=__version__,
                               harness=binding["harness"], run_id=self.run_id, model=binding.get("model"),
                               model_family=binding.get("model_family"))
        out, dropped = [], 0
        open_points = {o.get("id") for o in read_json(self.workproduct(stage)).get("open_points", [])
                       + governance.open_points(self.root, stage) if isinstance(o, dict)}
        for n, f in enumerate(reply["findings"], 1):
            if not isinstance(f, dict):
                dropped += 1
                continue
            rec = {
                "id": f"F-{stage}-{phase}-r{rnd}-{n:03d}", "phase": "set" if phase == "set" else "item",
                "checklist_item": f.get("checklist_item"), "target_id": str(f.get("target_id", "SET")),
                "severity": f.get("severity"), "description": str(f.get("description", ""))[:600],
                "round": rnd, "status": "open", "raised_by": raised_by,
            }
            if f.get("requested_change"):
                rec["requested_change"] = str(f["requested_change"])[:600]
            if f.get("blocked_by") in open_points:
                rec["blocked_by"] = f["blocked_by"]
            if phase == "item" and rec["target_id"] not in items:
                dropped += 1
                continue
            if validate(rec, schema("finding")):
                dropped += 1
                continue
            out.append(rec)
        if phase == "set" and self.has_coverage(stage):
            out += self.coverage(stage, rnd, reply.get("coverage"), out, open_points, raised_by)
        write_json(self.root / "hi" / stage / "inspection" / f"{phase}-r{rnd}.json",
                   {"schema": "forge-c-hi/findings@1", "stage": stage, "phase": phase, "round": rnd,
                    "judged": items, "findings": out, "dropped": dropped})
        self.event(stage=stage, step="findings", phase=phase, round=rnd, judged=len(items), findings=len(out),
                   dropped=dropped)
        return out

    def coverage(self, stage: str, rnd: int, rows, findings: list[dict], open_points: set, raised_by: dict) -> list[dict]:
        """Guideline 3.1 coverage matrix from the set inspector, checked without a model. N/A without a reason, or
        covered without a requirement, becomes a gap. A partial or gap row that no finding and no open point tracks
        gets a finding, so a gap the inspector saw cannot pass silently. Returns the added findings."""
        ids = set(self.item_ids(stage))
        texts = {f["id"]: f"{f['target_id']} {f['description']}" for f in findings}
        ops = {o.get("id"): json.dumps(o) for o in read_json(self.workproduct(stage)).get("open_points", [])
               + governance.open_points(self.root, stage) if isinstance(o, dict)}
        out_rows, adjusted, added = [], [], []
        provided = isinstance(rows, list)
        for r in rows if provided else []:
            if not isinstance(r, dict) or not str(r.get("source", "")).strip():
                adjusted.append("dropped a row without a source")
                continue
            src = str(r["source"]).strip()[:120]
            status = str(r.get("status", "")).strip().lower()
            status = {"na": "n/a", "not applicable": "n/a", "needs_input": "gap", "needs input": "gap"}.get(status, status)
            reason = str(r.get("reason") or "").strip()[:400]
            reqs = [i for i in r.get("requirements") or [] if i in ids]
            if len(reqs) < len(r.get("requirements") or []):
                adjusted.append(f"{src}: removed requirement ids that are not in the set")
            if status not in ("covered", "partial", "gap", "n/a"):
                adjusted.append(f"{src}: unknown status {status!r} taken as gap")
                status = "gap"
            if status == "n/a" and len(reason) < 10:
                adjusted.append(f"{src}: n/a without a reason taken as gap")
                status, reason = "gap", reason or "n/a given without a reason"
            if status == "covered" and not reqs:
                adjusted.append(f"{src}: covered by no requirement taken as gap")
                status = "gap"
            row = {"source": src, "requirements": reqs, "status": status, "reason": reason}
            if status in ("partial", "gap"):
                tracker = self.row_tracker(src, reason, findings, texts, ops)
                if tracker is None:
                    n = len(findings) + len(added) + 1
                    f = {"id": f"F-{stage}-set-r{rnd}-{n:03d}", "phase": "set", "checklist_item": "SQ-01",
                         "target_id": "SET", "severity": "major", "round": rnd, "status": "open",
                         "description": f"Coverage {status}: {src} - {reason or 'no reason given'}"[:600],
                         "requested_change": f"Cover {src} with a requirement, or record an open point if the "
                                             "inputs do not say enough.", "raised_by": raised_by}
                    added.append(f)
                    tracker = f["id"]
                    adjusted.append(f"{src}: {status} tracked by no finding or open point; raised {f['id']}")
                row["tracked_by"] = tracker
            out_rows.append(row)
        doc = {"schema": "forge-c-hi/coverage-matrix@1", "stage": stage, "round": rnd, "provided": provided,
               "rows": out_rows, "adjusted": adjusted[:100]}
        write_json(self.root / "hi" / stage / "inspection" / "coverage.json", doc)
        self.event(stage=stage, step="coverage", round=rnd, provided=provided, rows=len(out_rows),
                   **{s: sum(1 for r in out_rows if r["status"] == s) for s in ("covered", "partial", "gap")},
                   na=sum(1 for r in out_rows if r["status"] == "n/a"), raised=len(added))
        return added

    @staticmethod
    def has_coverage(stage: str) -> bool:
        """The coverage matrix (guideline 3.1) belongs to the requirement stages. Full-V run T068: in the architecture
        stages the rows name elements by their own ids, every covered row became a gap and 84 of 90 open findings
        were raised by the conductor itself, under a checklist id those stages do not have."""
        return "requirements-set" in stages()[stage]["checklists"]

    @staticmethod
    def row_tracker(src: str, reason: str, findings: list[dict], texts: dict, ops: dict) -> str | None:
        """The finding or open point that tracks a partial or gap row: one the row's reason cites (an open point id,
        a finding id, or the checklist id of a finding of this round, e.g. "see the SQ-10 finding"), or one whose
        text names the row's source. Run 6: rows that pointed at the inspector's own finding were raised again."""
        for oid in re.findall(r"\bOP-[A-Z0-9_]+-\d{3}\b", reason):
            if oid in ops:
                return oid
        for fid in re.findall(r"\bF-[\w.-]+-\d{3}\b", reason):
            if fid in texts:
                return fid
        for iid in re.findall(r"\b(?:STK|SYS|SWR|DRV)-[A-Z0-9_]+-\d{3}\b", reason):  # "see the finding on DRV-IWDG-024"
            hit = next((f["id"] for f in findings if f.get("target_id") == iid), None)
            if hit:
                return hit
        for cid in re.findall(r"\b(?:IQ|SQ)-\d{2}\b", reason):
            hit = next((f["id"] for f in findings if f.get("checklist_item") == cid), None)
            if hit:
                return hit
        def names(x: str) -> bool:
            if src in x:
                return True
            # a document row "RM0486#59.7.1" is cited in prose as "section 59.7.1" (driver demo T052)
            doc, _, sec = src.partition("#")
            return bool(sec) and doc in x and re.search(rf"(?<![\d.]){re.escape(sec)}(?![\d]|\.\d)", x) is not None
        return next((i for i, x in texts.items() if names(x)), None) or \
            next((i for i, x in ops.items() if names(x)), None)

    @staticmethod
    def finding_key(f: dict) -> tuple:
        """Identity of a finding across rounds. Item findings: item and criterion. Set-level findings (target SET)
        share both, so the ids they cite tell different defects apart (run 4 pass 7: three different SQ-01 set
        findings looked like one repeated finding). The same holds for a set-phase finding on one item: full-V attempt
        3 pass 11 stopped when SYS-SUP-081 contradicted first one, then, after that was fixed, another requirement."""
        if f.get("target_id") == "SET" or f.get("phase") == "set":
            ids = frozenset(re.findall(r"\b[A-Z]{2,5}-[A-Z0-9_]+-\d{3}\b", str(f.get("description", ""))))
            return (f.get("target_id"), f.get("checklist_item"), ids)
        return (f.get("target_id"), f.get("checklist_item"))

    @classmethod
    def texts(cls, findings: list[dict]) -> dict[tuple, list[str]]:
        """finding key -> the descriptions raised under it."""
        out: dict[tuple, list[str]] = {}
        for f in findings:
            out.setdefault(cls.finding_key(f), []).append(str(f.get("description", "")))
        return out

    @staticmethod
    def same_findings(now: dict[tuple, list[str]], prev: dict[tuple, list[str]]) -> bool:
        """The same keys, and under every key at least one description that says nearly the same as before. Two
        different defects can share item, criterion and cited ids (full-V attempt 3 pass 13)."""
        return now.keys() == prev.keys() and all(
            any(difflib.SequenceMatcher(None, a.lower().split(), b.lower().split()).ratio() >= SAME_TEXT
                for a in now[k] for b in prev[k]) for k in now)

    def keep_going(self, stage: str, phase: str, rounds: int, now: list[dict], before: list[dict] | None) -> bool:
        """After `rounds` completed rework rounds, with the findings `now` still open: rework once more? Records why
        it stops."""
        keys = {self.finding_key(f) for f in now}
        prev = None if before is None else {self.finding_key(f) for f in before}
        if before is not None and self.same_findings(self.texts(now), self.texts(before)):
            self.event(stage=stage, step="rework-stuck", phase=phase, rounds=rounds, open=len(keys))
            return False
        progressing = prev is not None and len(keys) < len(prev)
        if rounds < self.limit or (progressing and rounds < self.max_rounds):
            return True
        self.event(stage=stage, step="rework-limit", phase=phase, rounds=rounds, open=len(keys),
                   flagged=sorted({str(k[0]) for k in keys})[:50])
        return False

    def rework_item(self, stage: str, item_id: str, findings: list[dict], rnd: int) -> list[str]:
        """Author reworks one item alone. Changes to other existing items are discarded. Returns new item ids;
        an item the author left exactly as it was is recorded in self.unchanged (not judged again)."""
        before = read_json(self.workproduct(stage))
        old = {i["id"]: i for i in before.get("items", [])}
        self.run_role("author", stage, "rework", round=rnd, items=[item_id],
                      findings=[{k: f[k] for k in ("id", "checklist_item", "severity", "description", "requested_change")
                                 if k in f} for f in findings])
        if not self.workproduct(stage).is_file():
            raise Blocked(f"the author removed {rel(self.root, self.workproduct(stage))}")
        after = read_json(self.workproduct(stage))
        new_items, restored, added = [], [], []
        seen = set()
        for it in after.get("items", []):
            iid = it.get("id")
            seen.add(iid)
            if iid in old and iid != item_id and canonical(it) != canonical(old[iid]):
                new_items.append(copy.deepcopy(old[iid]))
                restored.append(iid)
            else:
                new_items.append(it)
                if iid not in old:
                    added.append(iid)
        for iid, it in old.items():
            if iid not in seen and iid != item_id:
                new_items.append(copy.deepcopy(it))
                restored.append(iid)
        if restored:
            after["items"] = new_items
            write_json(self.workproduct(stage), after)
        now = next((i for i in new_items if i.get("id") == item_id), None)
        same = now is not None and item_id in old and canonical(now) == canonical(old[item_id]) and not added
        if same:
            self.unchanged.add(item_id)
        self.event(stage=stage, step="rework-check", item=item_id, restored=restored[:20], added=added[:20],
                   unchanged=same)
        return added

    def save_findings(self, stage: str, findings: list[dict]) -> None:
        write_json(self.root / "hi" / stage / "inspection" / "findings.json",
                   {"schema": "forge-c-hi/findings@1", "stage": stage, "run_id": self.run_id, "findings": findings})
