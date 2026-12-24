# Forge-C Continuous Improvement Agent

The agent improves factory speed and quality. Quality takes priority when the two objectives conflict. It turns operational evidence into a question and a falsifiable hypothesis, then records the idea for independent supervisor and maintainer review. Each completed run gets a comparison against its comparable predecessor. The comparison records measured gains, regressions, and the next investigation if a gain remains unproven.

## Local operation

The observer and the two role review services run under the local systemd user manager. They keep separate heartbeats and persist the evidence, proposals, review receipts, and dispositions in SQLite. The GPT subagent runs in the current Codex session and accesses the queue through the read-only brief and proposal submission MCP operations declared in its versioned skill. The observer keeps collecting evidence when the GPT session ends. Proposing new hypotheses then requires a GPT subagent connected to the queue.

The local twin supplies the supervisor and maintainer heartbeats. Reviews wait for fresh evidence tied to the same order and native run. A proposal receives `APPROVED_FOR_QUALIFICATION` only after both roles agree to the same proposal digest. That disposition authorizes evaluation of the isolated experiment. Factory repair, candidate qualification, admission, and release still use their existing gates.

The built-in observations cover a maintenance handoff that continues to require diagnosis and an active cell whose verified progress remains unchanged. Briefs preserve the repeated observation window. Experiment templates specify a measure and preserve accepted artifacts, existing validation, and deployment controls. Candidate actions apply across modules.

## Observe the service

```bash
systemctl --user status forge-continuous-improvement.service
journalctl --user -u forge-continuous-improvement.service -n 20
```

From the Forge-C checkout, use the same Python environment that runs the services.

```bash
PYTHONPATH=factory/python python -m forge_factory.lrtx.continuous_improvement \
  --config ~/.config/forge-c/continuous-improvement.json status
```

The proposer's approved MCP client commands are `cases`, `brief <evidence-id>`, and `submit <evidence-id>`. Supply the submission as a JSON object with `question` and `hypothesis` on standard input. The brief includes the proposal's current disposition after submission.

The monitor records each delivered ten-minute report through `record-report`, with the timestamp, order, native run, sanitized summary and any supporting evidence digests. The same report reaches the proposer through `cases` and `brief`. The proposer uses `assess <evidence-id>` to record whether it supports a real improvement, needs more evidence, or calls for no change. An assessment can link an opportunity already under review without filing another proposal.

Attach the deterministic model-log snapshot with `record-report --efficiency <snapshot.json>`. The KPI worker's `--include-audit` option adds the capture digest, exact native visit, split token usage, duration, and validator results for each captured call. The proposer uses `brief <evidence-id> --efficiency-page 0` to open the window, then follows the page count to the role and model cohorts or capture index. Use `brief <evidence-id> --capture-sha256 <digest>` to inspect one call. An efficiency opportunity assessment includes the returned `case_sha256` values in `log_evidence`. Production prompts and responses stay in the private trace store.

Run deterministic replay, static validation, and log analysis in the low-priority qualification slice on CPU and RAM. CPU-only model inference can screen output quality when available. Measure deployed inference throughput on equivalent acceleration hardware with the same model configuration and compare model speed separately from quality and closure time.

For a qualified runtime change, the pre-run review binds the runtime manifest, qualification evidence, predecessor, successor and changed CAPAs. The proposer, author, inspector, supervisor and maintainer each evaluate the same request. The supervisor can admit the changed runtime after all five reviews approve all listed changes. This review is separate from permission to perform an isolated qualification and applies to a changed-runtime successor. An already-running order can continue using its pinned runtime and ordinary recovery checkpoints.

Admission also requires a sealed `comparison.json` alongside the review request. The review request and the qualification receipt both reference its digest. Capture the paired inputs, experiment plan, unchanged acceptance policy, and both sets of measured results. Record meaningful thresholds for paired quality and speed measures before the experiment. A speed gain qualifies when the measured quality is preserved. A verified quality gain may justify a speed cost. Use `compare-runs <comparison.json>` for post-run comparisons backed by matched live work and separate work-order receipts. Treat overlapping measurement windows and different workflow scopes as descriptive.

## Deploy on another Forge-C host

1. Install the checkout in an approved local Python environment with the project's pinned MCP dependencies.
2. Copy the example configuration from `config/factory/continuous-improvement.json` into the user configuration directory. Point its source URLs to the host's loopback Plant Floor feeds. Configure each reviewer in one of two forms. The per-line form is `"heartbeats": {line: path}`. The legacy form is `"heartbeat": path` with `"lines": [line]`, and covers exactly one line. Every path must be a heartbeat that genuinely observes that line for that role. Paths must be distinct across both roles and all lines. The services validate this at startup and refuse to start on a config that fails it.
3. Run `bash scripts/install_continuous_improvement.sh /path/to/venv/bin/python`. The installer preserves an existing user configuration.
4. Verify all three service heartbeats and connect an approved proposer to the versioned skill and MCP queue. For Omniverse, bind the review adapters to the actual Omniverse role evidence before permitting reviews of that line.

The current installation observes the Omniverse floor from this machine. Only the local twin is in the local reviewers' approval scope. The service uses no direct model API or implementation tools. Moving the observer to Omniverse uses the same service and schema, with local feeds and an approved proposer configured there.
