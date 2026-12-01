"""Open points: questions across passes, points returned to an earlier stage, and tests to run again. Part of the conductor (conduct.py)."""
from __future__ import annotations

from conduct_common import *  # noqa: F401,F403 - the conductor's shared names
from conduct_common import __version__, _terminate  # noqa: F401


class PointsMixin:
    def _op_history_path(self, stage: str) -> Path:
        return self.root / "hi" / stage / "inspection" / "open-points.json"

    def _current_ops(self, stage: str) -> dict[str, str]:
        try:
            ops = read_json(self.workproduct(stage)).get("open_points", [])
        except (OSError, ValueError):
            ops = []
        return {str(o.get("id")): str(o.get("text", "")) for o in ops + governance.open_points(self.root, stage)
                if isinstance(o, dict) and o.get("id")}

    @staticmethod
    def _same_question(a: str, b: str) -> bool:
        import difflib
        return difflib.SequenceMatcher(None, a.lower().split(), b.lower().split()).ratio() >= 0.35

    def op_reuse_issues(self, stage: str) -> list[dict]:
        """An open point id names one question for the life of the stage (author skills, 88e8bf63). Run 6 pass 3: the
        author answered OP-SYS-004 and gave a new, unrelated question the same id in the same call. Heuristic: the
        text of an id from an earlier pass is compared by word similarity; renumbering is always a valid fix."""
        hp = self._op_history_path(stage)
        hist = read_json(hp).get("ids", {}) if hp.is_file() else {}
        out = []
        for oid, text in self._current_ops(stage).items():
            h = hist.get(oid)
            if h and (h.get("retired") or not self._same_question(h.get("text", ""), text)):
                why = "was answered and removed in an earlier pass" if h.get("retired") else \
                    "named a different question in an earlier pass"
                out.append({"gate": "quality", "code": "IQ-12.open-point-id-reused", "target_id": oid,
                            "message": f"{oid} {why} ({h.get('text', '')[:120]!r}); give this question a new id that "
                                       "was never used in this stage"})
        return out

    def record_open_points(self, stage: str) -> None:
        if self.dry_run or not self.workproduct(stage).is_file() or self.op_reuse_issues(stage):
            return
        hp = self._op_history_path(stage)
        hist = read_json(hp).get("ids", {}) if hp.is_file() else {}
        now = self._current_ops(stage)
        for oid, text in now.items():
            hist[oid] = {"text": text[:400], "retired": False}
        for oid in hist:
            if oid not in now:
                hist[oid]["retired"] = True
        write_json(hp, {"schema": "forge-c-hi/open-point-history@1", "run_id": self.run_id, "ids": hist})

    @staticmethod
    def _returned_path(root: Path, stage: str) -> Path:
        return root / "hi" / stage / "inspection" / "returned.json"

    def returned_by(self, stage: str) -> list[dict]:
        """The blocking open points by which `stage` returns a question to an earlier stage (`returned_to`), each with
        whether that stage has already dealt with it."""
        if not self.workproduct(stage).is_file():
            return []
        try:
            ops = read_json(self.workproduct(stage)).get("open_points", [])
        except ValueError:
            return []
        out = []
        for o in ops:
            if not isinstance(o, dict) or not o.get("blocks") or not o.get("returned_to"):
                continue
            p = self._returned_path(self.root, o["returned_to"])
            done = read_json(p).get("handled", {}) if p.is_file() else {}
            out.append({"id": o.get("id"), "from_stage": stage, "to_stage": o["returned_to"], "text": o.get("text", ""),
                        "handled": done.get(f"{stage}:{o.get('id')}") == o.get("text", "")})
        return out

    def returned_to(self, stage: str) -> list[dict]:
        """Points later stages returned to `stage` that it has not dealt with yet (full-V attempt 3 pass 19: the design
        showed that an accepted interface could not meet an accepted time limit, and nothing carried that back)."""
        order = gates.trace.checked_stages(self.project, None)
        return [{k: r[k] for k in ("id", "from_stage", "text")} for s in order[order.index(stage) + 1:]
                for r in self.returned_by(s) if r["to_stage"] == stage and not r["handled"]]

    def record_returned(self, stage: str, points: list[dict]) -> None:
        """Offered once per wording: a point the later stage raises again unchanged then waits for a person."""
        if not points:
            return
        p = self._returned_path(self.root, stage)
        done = read_json(p).get("handled", {}) if p.is_file() else {}
        done.update({f"{r['from_stage']}:{r['id']}": r["text"] for r in points})
        write_json(p, {"schema": "forge-c-hi/returned-points@1", "run_id": self.run_id, "handled": done})

    def retests(self, stage: str) -> list[dict]:
        """The tests of every later stage that has returned a point to this code stage, run again on the code as it
        stands. Nothing of the later stage's evidence changes. Full-V attempt 3 pass 33: the author had fixed two
        measured time limits, could not run anything, and neither it nor the inspector could close the points."""
        if not self.writes_code(stage) or self.dry_run:
            return []
        order = gates.trace.checked_stages(self.project, None)
        later = [s for s in order[order.index(stage) + 1:] if "verification" in stages()[s]["gates"]
                 and any(r["to_stage"] == stage for r in self.returned_by(s))]
        files = [f for s in later for f in (self.root / "hi" / s).rglob("*.[ch]")]
        files += [f for d in ("src", "include", "tests", "sim") for f in (self.root / d).rglob("*") if f.is_file()]
        key = json.dumps([stage, later, *[(rel(self.root, f), sha256_file(f)) for f in sorted(set(files))]])
        if self._retests[0] == key:
            return self._retests[1]
        out = []
        for s in later:
            d = self.root / "hi" / stage / "inspection" / "retest" / s
            shutil.rmtree(d, ignore_errors=True)
            d.mkdir(parents=True)
            res = code_gates.verification(self.root, s, write=False, keep=d)
            doc = {"stage": s, "verdict": res["verdict"], "issues": [
                {k: i[k] for k in ("code", "target_id", "message") if k in i} for i in res.get("issues", [])[:20]],
                "logs": [rel(self.root, f) for f in sorted(d.iterdir())]}
            if res.get("not_run_reason"):
                doc["not_run_reason"] = res["not_run_reason"]
            out.append(doc)
            self.event(stage=stage, step="retest", from_stage=s, verdict=res["verdict"], issues=len(doc["issues"]))
        self._retests = (key, out)
        return out

    def with_retests(self, stage: str, kw: dict) -> dict:
        found = self.retests(stage)
        return {**kw, "retests": found} if found else kw

    def stop_if_returned(self, stage: str, issues: list[dict]) -> None:
        """Failing tests the author has returned to an earlier stage as a code defect: asking again would only press
        the author to change the tests."""
        mine = [r for r in self.returned_by(stage) if not r["handled"]]
        if mine and issues and all(i.get("gate") in ("unit-test", "coverage", "verification") for i in issues):
            raise Blocked("test failures returned as " + ", ".join(f"{r['id']} to {r['to_stage']}" for r in mine[:5]))
