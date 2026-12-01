#!/usr/bin/env python3
"""forge-c-hi conductor: drives one or more V-model stages with the configured author and inspector harnesses.

    python3 conduct.py --stage S [--until S2] [--dry-run] [--root R] [--timeout SECONDS]

Per stage (contracts/cli-and-mcp.md):

0. entry stage only, when the profile requires the governance gate: the author writes the governance package (actors,
   use cases, scope, assumptions, open points) and its coverage is checked before any requirement is written;
1. author creates the workproduct;
2. deterministic gates; gate issues go back to the author (bounded by the rework limit);
3. item inspection of every item;
4. rework of each flagged item alone (changes to other existing items are discarded);
5. re-judge of the reworked items only; repeat 4-5 within the rework limit, then carry what is still open;
6. set inspection with the carried findings, set rework within the rework limit;
7. final gates; the stage is accepted, accepted with gaps (NOT_RUN), or BLOCKED.

A BLOCKED stage with open points returned to an earlier stage (`returned_to`) sends the run back to that stage, at most
`rework_limit` times per run.

Each role runs as a separate process with `.hi/active-role.json` set for the guard hook, and a file snapshot
before and after so that any write outside the role's scope is caught (scope gate). The inspector binding must be
read-only. Raw prompts and replies are not stored unless `trace_capture.raw_prompts` is true.
"""

from __future__ import annotations

import sys

sys.dont_write_bytecode = True  # before the sibling imports: never write __pycache__ into the installed skills

from conduct_common import *  # noqa: F401,F403 - the conductor's shared names
from conduct_common import __version__, _terminate, harness_cause, unwrap_reply  # noqa: F401
from conduct_inspection import InspectionMixin  # noqa: E402
from conduct_points import PointsMixin  # noqa: E402
from conduct_roles import RolesMixin  # noqa: E402


class Conductor(RolesMixin, PointsMixin, InspectionMixin):
    def __init__(self, root: Path, *, timeout: int = 3600, dry_run: bool = False, fresh: bool = False):
        self.root = Path(root).resolve()
        self.project = load_project(self.root)
        self.rigor = effective_rigor(self.project)
        self.profile = load_profile(self.rigor["profile"])
        self.timeout = timeout
        self.dry_run = dry_run
        self.fresh = fresh
        self.raw = bool((self.project.get("trace_capture") or {}).get("raw_prompts"))
        self.run_id = new_run_id()
        self.run_dir = self.root / ".hi" / "runs" / self.run_id
        self.limit = int(self.rigor.get("rework_limit", 3))
        # owner plan 2026-11-14: keep reworking while the open findings fall, up to a safety cap; stop as soon as two
        # rounds return the same findings
        self.max_rounds = max(self.limit, int(self.rigor.get("rework_max", 10)))
        roles = self.project["roles"]
        for r in ("author", "inspector"):
            if roles[r].get("harness") == "manual" or not roles[r].get("command"):
                raise ConfigError(f"the {r} binding is manual or has no command; use assisted mode (run the skills "
                                  "yourself) or configure a harness command")
        if roles["inspector"].get("read_only") is not True:
            raise ConfigError("the inspector binding must be read_only: true")
        self.scope_issues: list[dict] = []
        self.returned: list[dict] = []  # points later stages returned to the stage being run
        self._retests: tuple[str, list[dict]] = ("", [])
        self.linked_files = self.snapshot_links()

    def snapshot_links(self) -> list[str]:
        """Linked projects (`links` in project.json): their items of the linked level, copied into `.hi/linked/` so
        that the roles can read them inside this project (id, level and text only; T052: the middleware software
        requirements cite the driver's DRV items)."""
        out = []
        for n, ln in enumerate(self.project.get("links", []), 1):
            other = (self.root / ln["project_path"]).resolve()
            wp = other / stages()[trace.LEVEL_STAGE[ln["level"]]]["outputs"][0]
            if not wp.is_file():
                continue
            items = [{"id": i.get("id"), "level": i.get("level"), "text": i.get("text")}
                     for i in read_json(wp).get("items", []) if isinstance(i, dict) and i.get("level") == ln["level"]]
            dest = self.root / ".hi" / "linked" / f"{n:02d}-{other.name}-{ln['level']}.json"
            write_json(dest, {"schema": "forge-c-hi/linked-items@1", "project_path": ln["project_path"],
                              "level": ln["level"], "source_sha256": sha256_file(wp), "items": items})
            out.append(rel(self.root, dest))
        return out

    # ---------------------------------------------------------------- records
    def event(self, **kw) -> None:
        rec = {"ts": utc_now(), "run_id": self.run_id, **kw}
        self.run_dir.mkdir(parents=True, exist_ok=True)
        with open(self.run_dir / "events.jsonl", "a", encoding="utf-8") as fh:
            fh.write(json.dumps(rec, sort_keys=True, ensure_ascii=False) + "\n")

    def set_state(self, stage: str, state: str, **kw) -> None:
        p = self.root / gates.STATE
        doc = read_json(p) if p.is_file() else {"schema": "forge-c-hi/state@1", "stages": {}}
        doc["stages"][stage] = {"state": state, "run_id": self.run_id, "utc": utc_now(), **kw}
        write_json(p, doc)

    # ---------------------------------------------------------------- prompts




    # ---------------------------------------------------------------- harness



    # ---------------------------------------------------------------- stage helpers
    def workproduct(self, stage: str) -> Path:
        return self.root / stages()[stage]["outputs"][0]

    def scope_doc(self) -> dict:
        common = {"profile": self.rigor["profile"], "integrity_level": self.rigor["level"], "root": self.root}
        return gate_result.result("scope", list(self.scope_issues),
                                  tool={"name": "forge-c-hi scope (snapshot)", "version": __version__}, **common)

    def governed(self, stage: str) -> bool:
        return "governance" in gates.required_gates(self.project, stage)

    def governance_step(self, stage: str, changed_inputs: list[str] | None) -> None:
        """Feature 020 port: the governance package and its coverage, checked before the requirements are written.
        Coverage gaps go back to the author within the rework limit; what remains blocks the stage."""
        gp = governance.path(self.root, stage)
        wp = rel(self.root, gp)
        if not gp.is_file() or changed_inputs:
            self.run_role("author", stage, "governance", workproduct=wp, changed_inputs=changed_inputs or [])
        # an existing package is checked again on every run (it may have been left with gaps by an earlier run)
        if self.dry_run:
            return
        if not gp.is_file():
            self.event(stage=stage, step="author-retry", phase="governance", reason="no governance package written")
            self.run_role("author", stage, "governance", workproduct=wp, changed_inputs=changed_inputs or [],
                          notice=f"the conductor found no `{wp}` after your reply. Write that JSON file directly. "
                                 + self.author_tools())
        fixes = 0
        while True:
            issues = governance.check(self.root, stage, realization=False)
            self.event(stage=stage, step="governance", issues=len(issues),
                       codes=sorted({i["code"] for i in issues})[:10])
            if not issues:
                return
            if fixes >= self.limit:
                raise Blocked(f"governance coverage: {len(issues)} issue(s) remain after {fixes} fix rounds: "
                              + ", ".join(sorted({i['code'] for i in issues})))
            fixes += 1
            self.run_role("author", stage, "fix-governance", round=fixes, workproduct=wp,
                          findings=[{"gate": "governance", **{k: i[k] for k in ("code", "target_id", "message")
                                                              if k in i}} for i in issues[:40]])

    # ---------------------------------------------------------------- open-point identity across passes





    # ---------------------------------------------------------------- points returned to an earlier stage

    def det_issues(self, stage: str) -> tuple[dict, list[dict]]:
        summ = gates.gate_stage(self.root, stage, scope_doc=self.scope_doc())
        # suspect links are cleared by re-inspection, not by the author
        issues = [i for i in summ["issues"] if i.get("gate") in DET_GATES and i.get("code") != "TR-SUSPECT"
                  or i.get("code") == "IND-ITEM-SAME-FAMILY"]  # the author rewrites work of the inspector's family
        issues += self.op_reuse_issues(stage)
        self.event(stage=stage, step="gate", verdict=summ["verdict"], gates=summ["gates"], issues=len(summ["issues"]))
        return summ, issues

    def writes_code(self, stage: str) -> bool:
        return any(s.startswith(("src/", "tests/")) for s in scope.write_scope("author", stage))

    def fix_gates(self, stage: str, issues: list[dict], after: str) -> None:
        """fix-gates rounds until no issue is left. At most `rework_limit` rounds, and more (up to `rework_max`) only
        while the number of issues falls. A round is split into calls of `FIX_BATCH` issues: full-V attempt 3 pass 23
        gave 33 missing functions to one call, three times, and none was written."""
        fixes, last = 0, None
        while issues:
            if fixes:
                self.stop_if_returned(stage, issues)
            falling = last is not None and len(issues) < last
            if fixes >= self.limit and not (falling and fixes < self.max_rounds):
                raise Blocked(f"deterministic gate issues remain after {after if not fixes else f'{fixes} fix rounds'} "
                              f"(rework limit {self.limit})")
            fixes, last = fixes + 1, len(issues)
            todo = [{k: i[k] for k in ("gate", "code", "target_id", "message") if k in i} for i in issues]
            size = PROGRAM_BATCH if any(i.get("code") == "VT-MANUAL" for i in todo) else FIX_BATCH
            for n in range(0, len(todo), size):
                self.run_role("author", stage, "fix-gates", round=fixes, findings=todo[n:n + size])
            if not self.workproduct(stage).is_file():
                raise Blocked(f"the author did not write {rel(self.root, self.workproduct(stage))}")
            _, issues = self.det_issues(stage)

    def author_with_gates(self, stage: str, phase: str, **kw) -> None:
        if phase == "update":
            kw = self.with_retests(stage, kw)
        suspect = kw.get("suspect") or []
        if phase == "update" and self.writes_code(stage) and len(suspect) > SUSPECT_BATCH:
            # code for many changed items in one call came back nearly untouched (full-V attempt 3 pass 23)
            # Finished calls are recorded, so a pass that is stopped part-way resumes after them instead of starting
            # the batches again (full-V attempt 3 pass 81 redid all 223 calls of pass 80 after a memory kill).
            done = self.update_progress(stage)
            if "head" not in done:
                self.run_role("author", stage, phase, **dict(kw, suspect=[]))
                done = self.update_progress(stage, add=["head"])
            todo = [i for i in suspect if i not in done]
            if len(todo) < len(suspect):
                self.event(stage=stage, step="update-resumed", already_done=len(suspect) - len(todo), todo=len(todo))
            for n in range(0, len(todo), SUSPECT_BATCH):
                self.run_role("author", stage, phase, changed_inputs=[], open_points=[], returned=[],
                              suspect=todo[n:n + SUSPECT_BATCH])
                done = self.update_progress(stage, add=todo[n:n + SUSPECT_BATCH])
        else:
            self.run_role("author", stage, phase, **kw)
        if self.dry_run:
            return
        wp = rel(self.root, self.workproduct(stage))
        if not self.workproduct(stage).is_file():  # one corrective retry (run 5: the author wrote a generator script)
            self.event(stage=stage, step="author-retry", phase=phase, reason="no workproduct written")
            self.run_role("author", stage, phase, notice=(
                f"the conductor found no `{wp}` after your reply. Write that JSON file directly. {self.author_tools()} "
                "Remove any helper file you created."), **kw)
        if not self.workproduct(stage).is_file():
            raise Blocked(f"the author did not write {wp}")
        self.stamp_provenance(stage)
        _, issues = self.det_issues(stage)
        self.fix_gates(stage, issues, "authoring")

    def stamp_provenance(self, stage: str) -> None:
        """Who wrote the workproduct, when and from which inputs: facts the conductor gives the author and knows
        better. An update often left the hashes of an earlier input (full-V attempt 3 passes 25 to 28)."""
        wp = self.workproduct(stage)
        doc = read_json(wp)
        if not isinstance(doc, dict):
            return
        t = self.task("author", stage, "update")
        doc["provenance"] = {k: t[k] for k in ("role", "skill", "harness", "model", "model_family", "run_id",
                                               "input_hashes", "created_utc")} | {"skill_version": __version__}
        write_json(wp, doc)

    def item_hashes(self, stage: str) -> dict[str, str]:
        from forge_hi.io import sha256_bytes
        return {i["id"]: sha256_bytes(canonical(i)) for i in read_json(self.workproduct(stage)).get("items", [])
                if isinstance(i, dict) and "id" in i}

    def last_rounds(self, stage: str) -> tuple[int, int]:
        d = self.root / "hi" / stage / "inspection"
        def last(phase: str) -> int:
            return max([int(p.stem.split("-r")[-1]) for p in d.glob(f"{phase}-r*.json")] or [0]) if d.is_dir() else 0
        return last("item"), last("set")

    def upstream_key(self, stage: str) -> str:
        """Hash of what a stage's update depends on: inputs, earlier stages' outputs, linked snapshots, settings and
        judging basis; the stage's own files are left out because the update itself changes them."""
        own = scope.write_scope("author", stage)
        fp = {k: v for k, v in self.fingerprint(stage).items()
              if ":" in k.split("/")[0] or scope.violations([k], own)}
        return hashlib.sha256(canonical(fp)).hexdigest()

    def update_progress(self, stage: str, add: list[str] | None = None) -> set[str]:
        """Items (and "head", the call for inputs and open points) already updated against the current upstream."""
        p = self.root / ".hi" / "update-progress" / f"{stage}.json"
        key = self.upstream_key(stage)
        doc = read_json(p) if p.is_file() else {}
        done = set(doc.get("done", [])) if doc.get("upstream") == key else set()
        if add:
            done |= set(add)
            write_json(p, {"stage": stage, "upstream": key, "done": sorted(done)})
        return done

    def suspect_items(self, stage: str) -> list[str]:
        issues, _, _ = trace.check(self.root, self.project, stage)
        mine = set(self.item_ids(stage)) if self.workproduct(stage).is_file() else set()
        return sorted({i["target_id"] for i in issues if i["code"] == "TR-SUSPECT" and i["target_id"] in mine})

    def judging_basis(self, stage: str) -> dict[str, str]:
        """What an item judgement depends on besides the item: the stage's checklists and the inspector skill."""
        st = stages()[stage]
        files = {f"checklists/{c}.json": REFS / "checklists" / f"{c}.json" for c in st["checklists"]}
        files[st["inspector_skill"]] = SKILLS / st["inspector_skill"] / "SKILL.md"
        return {k: sha256_file(v) for k, v in sorted(files.items()) if v.is_file()}

    def fingerprint(self, stage: str) -> dict[str, str]:
        """Everything an accepted stage was judged on: its own files, the inputs, every earlier stage's outputs, the
        linked snapshots, the project settings and the judging basis."""
        order = gates.trace.checked_stages(self.project, None)
        own = scope.write_scope("author", stage)
        skip = (f"hi/{stage}/gates/", f"hi/{stage}/inspection/")
        files = {f for f in scope.snapshot(self.root)
                 if not scope.violations([f], own) and not f.startswith(skip)}
        for s in order[: order.index(stage)]:
            files |= {o for o in stages()[s]["outputs"] if (self.root / o).is_file()}
        files |= {i["path"] for i in self.project["inputs"] if (self.root / i["path"]).is_file()}
        files |= {rel(self.root, f) for f in (self.root / ".hi" / "linked").rglob("*") if f.is_file()}
        return {**{f: sha256_file(self.root / f) for f in sorted(files)},
                "settings:.hi/project.json": self.settings_hash(),
                **{f"basis:{k}": v for k, v in self.judging_basis(stage).items()}}

    def settings_hash(self) -> str:
        """The project settings an acceptance rests on, without the role bindings: a change of model does not change
        the work, and independence of who wrote what from who judged it is the independence gate's (authorship
        ledger, owner decision 2026-11-29)."""
        doc = read_json(self.root / ".hi" / "project.json")
        return hashlib.sha256(canonical({k: v for k, v in doc.items() if k != "roles"})).hexdigest()

    def still_accepted(self, stage: str) -> dict | None:
        """The recorded acceptance when nothing it was judged on changed and every gate passes again, else None.
        Only a full ACCEPTED is kept (owner factory rule: validated artifacts are kept unless a dependency changed);
        judging an unchanged stage again would only sample the inspector a second time."""
        p = self.root / gates.STATE
        st = (read_json(p).get("stages", {}) if p.is_file() else {}).get(stage, {})
        if self.returned_to(stage):
            return None
        if st.get("outcome") != "ACCEPTED" or st.get("fingerprint") != self.fingerprint(stage):
            return None
        summ = gates.gate_stage(self.root, stage, scope_doc=self.scope_doc(),
                                inspector_family=st.get("judged_by_family"))
        return summ if summ["verdict"] == "PASS" else None

    def input_hashes(self) -> dict[str, str]:
        return {i["path"]: sha256_file(self.root / i["path"]) for i in self.project["inputs"]
                if i.get("kind") != "reference_document" and (self.root / i["path"]).is_file()}

    def changes(self, stage: str) -> dict[str, list]:
        """What changed since the workproduct was written: inputs, suspect upstream links, open points to revisit."""
        wp = read_json(self.workproduct(stage))
        jp = self.root / "hi" / stage / "inspection" / "judged.json"
        recorded = (read_json(jp).get("inputs") if jp.is_file() else None) \
            or (wp.get("provenance") or {}).get("input_hashes") or {}
        changed = []
        for inp in self.project["inputs"]:
            p = self.root / inp["path"]
            if inp.get("kind") != "reference_document" and p.is_file() and recorded.get(inp["path"]) != sha256_file(p):
                changed.append(inp["path"])
        suspect = self.suspect_items(stage)
        answered = [r["id"] for r in self.returned_by(stage) if r["handled"]]
        ops = [o.get("id") for o in wp.get("open_points", []) if isinstance(o, dict)] if changed or suspect else answered
        return {"changed_inputs": changed, "suspect": suspect, "open_points": ops, "returned": self.returned_to(stage),
                "answers": answers.current(self.root, stage)}

    def item_ids(self, stage: str) -> list[str]:
        return [i["id"] for i in read_json(self.workproduct(stage)).get("items", []) if isinstance(i, dict) and "id" in i]










    # ---------------------------------------------------------------- the stage loop

    def run_stage(self, stage: str) -> dict:
        self.scope_issues = []
        self.returned = []
        self.event(stage=stage, step="stage-start", profile=self.rigor["profile"], level=self.rigor["level"],
                   rework_limit=self.limit)
        kept = None if self.fresh or self.dry_run else self.still_accepted(stage)
        if kept:
            self.event(stage=stage, step="stage-end", outcome="ACCEPTED", kept=True, gates=kept["gates"])
            return {"stage": stage, "outcome": "ACCEPTED", "gates": kept["gates"], "carried": 0, "kept": True}
        all_findings: list[dict] = []
        try:
            judged, base_item, base_set = self.write_or_update(stage, all_findings)
            if self.dry_run:
                self.inspect(stage, "item", 1, [], [])
                self.inspect(stage, "set", 1, [], [])
                return {"stage": stage, "outcome": "DRY_RUN"}
            self.item_phase(stage, all_findings, judged, base_item)
            self.set_phase(stage, all_findings, base_set)
        except Blocked as exc:
            self.save_findings(stage, all_findings)
            self.record_open_points(stage)
            summ = gates.gate_stage(self.root, stage, scope_doc=self.scope_doc()) if self.workproduct(stage).is_file() else None
            self.set_state(stage, "blocked", reason=str(exc)[:300])
            self.event(stage=stage, step="stage-end", outcome="BLOCKED", reason=str(exc)[:300])
            return {"stage": stage, "outcome": "BLOCKED", "reason": str(exc)[:300],
                    "gates": summ["gates"] if summ else {}}
        return self.finish_stage(stage, all_findings)

    def write_or_update(self, stage: str, all_findings: list[dict]) -> tuple[dict[str, str], int, int]:
        """Steps 0-2: write the workproduct, or update an existing one for what changed since it was judged. The
        recorded findings are loaded into `all_findings` in place, so that a stop during the update keeps them."""
        judged: dict[str, str] = {}
        base_item = base_set = 0
        resume = self.workproduct(stage).is_file() and not self.fresh and not self.dry_run
        if resume:
            all_findings.extend(gates.findings(self.root, stage))
            base_item, base_set = self.last_rounds(stage)
            jp = self.root / "hi" / stage / "inspection" / "judged.json"
            rec = read_json(jp) if jp.is_file() else {}
            judged = rec.get("items", {})
            if judged and rec.get("basis") != self.judging_basis(stage):
                # guideline carry rule: a judgement holds only against the checklist and inspector skill it was
                # made with; when either changed, every item is judged again
                self.event(stage=stage, step="basis-changed", recorded=rec.get("basis"),
                           now=self.judging_basis(stage))
                judged = {}
            changes = self.changes(stage)
            self.returned = changes["returned"]
            self.event(stage=stage, step="resume", **{k: v[:20] for k, v in changes.items() if k not in ("returned", "answers")},
                       answers=[a["open_point"] for a in changes["answers"]],
                       returned=[f"{r['from_stage']}:{r['id']}" for r in self.returned][:20])
            if self.governed(stage):
                self.governance_step(stage, changes["changed_inputs"])
            if any(changes.values()):
                self.author_with_gates(stage, "update", **changes)
            else:
                _, issues = self.det_issues(stage)
                if issues:
                    self.author_with_gates_fix_only(stage, issues)
            ops_now = {o.get("id") for o in read_json(self.workproduct(stage)).get("open_points", [])
                       + governance.open_points(self.root, stage)
                       if isinstance(o, dict)}
            for f in all_findings:  # judged again in this run, unless still waiting on an open point
                if f["status"] == "carried" and f.get("blocked_by") not in ops_now:
                    f["status"] = "open"
        else:
            if self.governed(stage):
                if self.fresh:
                    governance.path(self.root, stage).unlink(missing_ok=True)
                self.governance_step(stage, None)
            self.author_with_gates(stage, "create")
        return judged, base_item, base_set

    def item_phase(self, stage: str, all_findings: list[dict], judged: dict[str, str], base_item: int) -> None:
        """Steps 3-5: judge new or changed items and items with open findings; rework each flagged item alone."""
        hashes = self.item_hashes(stage)
        pending = {f["target_id"] for f in all_findings if f["status"] == "open" and f["phase"] == "item"}
        pending |= set(self.suspect_items(stage))
        to_judge = [i for i in hashes if judged.get(i) != hashes[i] or i in pending]
        judged_now: set[str] = set()
        self.unchanged: set[str] = set()
        prev_live: list[dict] | None = None
        rnd = base_item + 1
        while to_judge:
            new = self.inspect(stage, "item", rnd, to_judge, [])
            hashes = self.item_hashes(stage)
            judged.update({i: hashes[i] for i in to_judge if i in hashes})
            judged_now |= set(to_judge)
            write_json(self.root / "hi" / stage / "inspection" / "judged.json",
                       {"schema": "forge-c-hi/judged@1", "items": judged, "inputs": self.input_hashes(),
                        "basis": self.judging_basis(stage)})
            for f in all_findings:
                if f["status"] == "open" and f["phase"] == "item" and f["target_id"] in to_judge:
                    f["status"] = "resolved"
            all_findings += new
            self.save_findings(stage, all_findings)
            # a finding that waits on an open point cannot be reworked away: it is carried to the decision
            live = [f for f in all_findings if f["status"] == "open" and f["phase"] == "item"
                    and f["severity"] in REWORK_SEVERITIES and not f.get("blocked_by")]
            # an item the author left unchanged is not reworked again: its findings are carried as they are
            flagged = sorted({f["target_id"] for f in live} - self.unchanged)
            if not flagged:
                break
            if not self.keep_going(stage, "item", rnd - base_item - 1, live, prev_live):
                break
            prev_live = live
            added: list[str] = []
            for iid in flagged:
                mine = [f for f in all_findings if f["status"] == "open" and f["target_id"] == iid
                        and not f.get("blocked_by")]
                added += self.rework_item(stage, iid, mine, rnd)
            _, issues = self.det_issues(stage)
            if issues:
                self.author_with_gates_fix_only(stage, issues)
            to_judge, rnd = [i for i in flagged if i not in self.unchanged] + added, rnd + 1
        if judged_now:  # the inspector judged these items against their current upstream
            trace.rebaseline(self.root, stage, only=judged_now)
        for f in all_findings:
            if f["status"] == "open" and f["phase"] == "item":
                f["status"] = "carried"
        self.save_findings(stage, all_findings)

    def set_phase(self, stage: str, all_findings: list[dict], base_set: int) -> None:
        """Step 6: set inspection with the carried findings; set rework within the rework limit."""
        srnd = base_set + 1
        prev_set: list[dict] | None = None
        while True:
            carried = [f for f in all_findings if f["status"] == "carried"]
            prior_set = [f for f in all_findings if f["status"] == "open" and f["phase"] == "set"]
            new = self.inspect(stage, "set", srnd, [], carried + prior_set)
            # the set inspector judged the whole current set against its current upstream, including items the
            # set rework changed: their links are no longer suspect
            trace.rebaseline(self.root, stage)
            # the set inspector re-judges the carried findings and the earlier set findings: whatever it does
            # not raise again is resolved; what it still sees wrong comes back as a new open set finding
            # a finding that waits on an open point stays carried while that open point exists, unless the
            # set inspector raised it again: the new finding then replaces it (no duplicate per round)
            ops_now = {o.get("id") for o in read_json(self.workproduct(stage)).get("open_points", [])
                       + governance.open_points(self.root, stage)
                       if isinstance(o, dict)}
            raised = {(f.get("target_id"), f.get("checklist_item")) for f in new}
            for f in all_findings:
                if (f.get("blocked_by") in ops_now and f["status"] in ("carried", "open")
                        and (f.get("target_id"), f.get("checklist_item")) not in raised):
                    continue
                if f["status"] == "carried" or (f["status"] == "open" and f["phase"] == "set"):
                    f["status"] = "resolved"
            all_findings += new
            self.save_findings(stage, all_findings)
            open_set = [f for f in new if f["severity"] in REWORK_SEVERITIES and not f.get("blocked_by")]
            if not open_set:
                break
            if not self.keep_going(stage, "set", srnd - base_set - 1, open_set, prev_set):
                break
            prev_set = open_set
            self.run_role("author", stage, "rework-set", **self.with_retests(stage, {
                "round": srnd, "findings": [{k: f[k] for k in (
                    "id", "checklist_item", "target_id", "severity", "description", "requested_change") if k in f}
                    for f in open_set]}))
            _, issues = self.det_issues(stage)
            if issues:
                self.author_with_gates_fix_only(stage, issues)
            srnd += 1

    def finish_stage(self, stage: str, all_findings: list[dict]) -> dict:
        """Step 7: final gates; ACCEPTED, ACCEPTED_WITH_GAPS or BLOCKED, and the stage state."""
        summ = gates.gate_stage(self.root, stage, scope_doc=self.scope_doc())
        wp = read_json(self.workproduct(stage))
        open_blocking = [f["id"] for f in all_findings if f["status"] in ("open", "carried") and f["severity"] == "blocking"]
        open_major = [f["id"] for f in all_findings if f["status"] in ("open", "carried") and f["severity"] == "major"]
        blocking_ops = [o.get("id") for o in wp.get("open_points", []) + governance.blocking_open_points(self.root, stage)
                        if isinstance(o, dict) and o.get("blocks")]
        if summ["verdict"] == "FAIL" or open_blocking or blocking_ops:
            reason = (f"gates {summ['gates']}" if summ["verdict"] == "FAIL" else "") + \
                     (f" open blocking findings {open_blocking[:5]}" if open_blocking else "") + \
                     (f" blocking open points {blocking_ops[:5]}" if blocking_ops else "")
            outcome, state = "BLOCKED", "blocked"
        elif summ["verdict"] == "NOT_RUN" or open_major:
            outcome, state = "ACCEPTED_WITH_GAPS", "accepted"
            reason = "; ".join(x for x in (
                "required gates NOT_RUN: " + ", ".join(g for g, v in summ["gates"].items() if v == "NOT_RUN")
                if summ["verdict"] == "NOT_RUN" else "",
                f"open major findings {open_major[:5]}" if open_major else "") if x)
        else:
            outcome, state, reason = "ACCEPTED", "accepted", ""
        self.record_open_points(stage)
        if state == "accepted":
            trace.rebaseline(self.root, stage)
            self.record_returned(stage, self.returned)
        self.set_state(stage, state, outcome=outcome, reason=reason.strip()[:300], gates=summ["gates"],
                       wp_sha256=sha256_file(self.workproduct(stage)),
                       **({"fingerprint": self.fingerprint(stage),
                           "judged_by_family": (self.project["roles"]["inspector"].get("model_family") or "").lower(),
                           "judged_by_model": self.project["roles"]["inspector"].get("model")}
                          if outcome == "ACCEPTED" else {}))
        self.event(stage=stage, step="stage-end", outcome=outcome, gates=summ["gates"],
                   findings_open=sum(1 for f in all_findings if f["status"] in ("open", "carried")))
        return {"stage": stage, "outcome": outcome, "gates": summ["gates"],
                "carried": sum(1 for f in all_findings if f["status"] == "carried"),
                **({"reason": reason.strip()[:300]} if reason.strip() else {})}

    def author_with_gates_fix_only(self, stage: str, issues: list[dict]) -> None:
        self.fix_gates(stage, issues, "rework")

    def run(self, first: str, until: str | None) -> dict:
        order = gates.trace.checked_stages(self.project, None)
        if first not in order:
            raise ConfigError(f"stage {first} is not in this project's stages {order}")
        last = until or first
        if last not in order or order.index(last) < order.index(first):
            raise ConfigError(f"--until {last} must be a later stage of this project ({order})")
        results, start, back = [], order.index(first), 0
        n = start
        while n <= order.index(last):
            res = self.run_stage(order[n])
            results.append(res)
            if res["outcome"] == "BLOCKED":
                # a point returned to an earlier stage goes back to it and the stages in between follow, at most
                # `rework_limit` times per run; unchanged accepted stages are kept, so going back is cheap
                goals = [order.index(r["to_stage"]) for r in self.returned_by(order[n]) if not r["handled"]
                         and r["to_stage"] in order[start:n]]
                if not goals or back >= self.limit:
                    break
                back += 1
                self.event(stage=order[n], step="returned", to_stage=order[min(goals)], round=back,
                           points=[r["id"] for r in self.returned_by(order[n]) if not r["handled"]][:20])
                n = min(goals)
                results = results[:n - start]
                continue
            n += 1
        outcomes = [r["outcome"] for r in results]
        status = ("BLOCKED" if "BLOCKED" in outcomes else "DRY_RUN" if self.dry_run
                  else "DONE_WITH_GAPS" if "ACCEPTED_WITH_GAPS" in outcomes else "DONE")
        summary = {"cmd": "conduct", "run_id": self.run_id, "status": status, "stages": results,
                   "events": rel(self.root, self.run_dir / "events.jsonl")}
        write_json(self.run_dir / "summary.json", summary)
        return summary


def rebind(root: Path, roles: dict, note: str) -> dict:
    """Change the author and inspector bindings of a project inside a run (owner decision 2026-11-29). Accepted stages
    that nothing changed stay accepted, judged by the inspector who accepted them; the authorship ledger starts with
    every existing item and file as written by the old author (stated by `note`, which the person backs with the run
    records), so the new inspector never judges work of its own family without the independence gate saying so."""
    root = Path(root).resolve()
    if not note.strip():
        raise ConfigError("rebind needs --note: why the existing content is the old author's")
    for r in ("author", "inspector"):
        b = roles.get(r) or {}
        if not b.get("command") or not (b.get("model_family") or "").strip():
            raise ConfigError(f"the new {r} binding needs a command and a model_family")
    if roles["inspector"].get("read_only") is not True:
        raise ConfigError("the inspector binding must be read_only: true")
    if roles["author"]["model_family"].strip().lower() == roles["inspector"]["model_family"].strip().lower():
        raise ConfigError("the new author and inspector are of the same model family")
    old = Conductor(root, dry_run=True)
    old_roles = old.project["roles"]
    pj = root / ".hi" / "project.json"
    sp = root / gates.STATE
    state = read_json(sp) if sp.is_file() else {"schema": "forge-c-hi/state@1", "stages": {}}
    kept, changed = [], []
    for stage, st in state.get("stages", {}).items():
        if st.get("outcome") != "ACCEPTED":
            continue
        fp = old.fingerprint(stage)
        legacy = {k: v for k, v in fp.items() if not k.startswith("settings:")}
        legacy[".hi/project.json"] = sha256_file(pj)
        (kept if st.get("fingerprint") in (fp, legacy) else changed).append(stage)
    ledger = "existing"
    if not authorship.present(root):
        ledger = authorship.seed(root, family=old_roles["author"]["model_family"],
                                 model=old_roles["author"].get("model") or "", note=note)
    doc = read_json(pj)
    doc["roles"] = {**doc.get("roles", {}), "author": roles["author"], "inspector": roles["inspector"]}
    write_json(pj, doc)
    new = Conductor(root, dry_run=True)
    for stage in kept:
        st = state["stages"][stage]
        st.setdefault("judged_by_family", (old_roles["inspector"].get("model_family") or "").lower())
        st.setdefault("judged_by_model", old_roles["inspector"].get("model"))
        st["fingerprint"] = new.fingerprint(stage)
    write_json(sp, state)
    return {"cmd": "rebind", "status": "DONE", "kept": kept, "changed_since_acceptance": changed, "ledger": ledger,
            "author": roles["author"].get("model"), "inspector": roles["inspector"].get("model")}


def main(argv: list[str] | None = None) -> int:
    signal.signal(signal.SIGTERM, _terminate)
    signal.signal(signal.SIGHUP, _terminate)
    ap = argparse.ArgumentParser(prog="conduct")
    ap.add_argument("--stage")
    ap.add_argument("--rebind", metavar="ROLES_JSON", help="replace the author and inspector bindings (see rebind)")
    ap.add_argument("--note", default="", help="with --rebind: why the existing content is the old author's")
    ap.add_argument("--until")
    ap.add_argument("--root")
    ap.add_argument("--timeout", type=int, default=3600)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--fresh", action="store_true", help="re-author from scratch instead of updating an existing workproduct")
    a = ap.parse_args(argv)
    root = Path(a.root).resolve() if a.root else find_root()
    if a.rebind:
        try:
            print(json.dumps(rebind(root, read_json(Path(a.rebind)), a.note), separators=(",", ":"), sort_keys=True))
        except (ConfigError, ValueError) as exc:
            print(json.dumps({"cmd": "rebind", "status": "ERROR", "error": str(exc)[:500]}))
            return 2
        return 0
    if not a.stage:
        ap.error("--stage is required")
    try:
        summary = Conductor(root, timeout=a.timeout, dry_run=a.dry_run, fresh=a.fresh).run(a.stage, a.until)
    except (ConfigError, ValueError) as exc:
        print(json.dumps({"cmd": "conduct", "status": "ERROR", "error": str(exc)[:500]}))
        return 2
    print(json.dumps(compact(summary), separators=(",", ":"), sort_keys=True))
    return 0 if summary["status"] in ("DONE", "DRY_RUN") else 1


if __name__ == "__main__":
    sys.exit(main())
