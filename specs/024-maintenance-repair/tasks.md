# Implementation tasks

Check a task when a test or retained result demonstrates its completion. Run CPU milestones in order on the feature branch. A missing host-only dependency must not stall the remaining offline work. The [verification record](verification.md) links the commands and results.

## M0 · Establish the baseline

- [X] T01 · Record implementation SHA, applicable instructions, broker tests and observer tests. Trace the actual production-facing maintenance, observer and importer entry points present in this checkout. Identify host-only callers and any version differences. Run the relevant existing tests before editing.
- [X] T02 · Feed the four branch-local archived rows in [the TIM fixture](fixtures/tim-gate-routes.json) through the actual routing and effectiveness logic. Add a failing regression that documents the collision. Add two isolated submission regressions modeled on October's rejected metadata and post-commit receipt loss. Use temporary worktrees and synthetic commits for side effects. **A01, A03, A04.**

## M1 · Make failure routing and submission recovery deterministic

- [X] T03 · Carry the original gate cause and scoped occurrence identity from the product evidence to the observer, CAPA effectiveness and exposed status. Test positive, negative, stale and inconclusive successor replays, plus duplicate delivery. Preserve historical decisions. **FR-04–05, A01–A02.**
- [X] T04 · Capture submit attempts, input refusals, pending intent, invalid receipt and verified receipt through the real maintenance/MCP paths. Bind each event to the case and candidate where available. Surface the exact reason at the next attempt. Retain unknown for older data with missing events. **FR-01–02, A03.**
- [X] T05 · Recover a matching committed effect under the existing lock after producer quiescence. Prove crash-before-commit, crash-after-commit, duplicate workers, changed request, tamper, and genuine legacy artifact behavior. Verify that metadata-only repair retains candidate bytes. **FR-02–03, A03–A06.**
- [X] T06 · Route recoverable outcomes from the normal controller. Keep the last validated checkpoint, apply public or production-branch attempt budgets correctly, preserve existing newer dispatcher behavior on the eventual port, and demonstrate a restart cannot duplicate a submission/window. **FR-01–03, FR-08, A05–A08.**

## M2 · Prove handoffs and measure outcomes

- [X] T07 · Join the proposal, original and imported revisions, owner decision, deployment and scoped successor replay using the existing record stores. Cover CAPA-265, -275 and the operator control CAPA-278. Reconcile late or repeated acknowledgments. **FR-06, A07.**
- [X] T08 · Extend the existing reporting path with the dispositions and comparable denominators in the specification. Exercise open attempts, duplicate events and unknown GPU usage. Provide a bounded offline end-to-end run through the normal entry points. **FR-09–10, A11–A12 offline controls.**

## M3 · Use a second local model on an engineering question

- [X] T09 · Add an opt-in, budgeted Ornith diagnosis after independently verified engineering failure. Bind its input to the last validated checkpoint, relevant source, exact finding and previous result. Exercise repeated and alternating findings, unavailable source, unavailable model and a technical recovery using no model calls. Use fakes for the CPU acceptance run. **FR-07–08, A08–A09.**
- [X] T10 · Implement the local comparison/replay entry point or extend the existing one. Exercise faithful and mis-scoped RAM allocation examples with synthetic inputs. Use the same time budget and verifier across comparison arms and report remaining holds separately. **FR-07, FR-09–10, A09–A11.**

## M4 · Qualify on Omniverse

- [ ] T11 · Reconcile with the installed runtime and owner services in an isolated worktree. Under the site's existing execution authority, run A10 with the sealed inputs and compare the local-model arms on the same cases. Record base and candidate revisions, source bindings, controls, calls, time and independent results. Record unavailable inputs as pending.
- [ ] T12 · Under the existing owner deployment process, trace one locally authored fix to a linked live deployment and an independently verified successor replay. Report the status of the complete product run separately. **A12 live.** A coding PR may deliver M0–M3 while native qualification remains explicitly open.
