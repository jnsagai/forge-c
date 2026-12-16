# Forge-C Continuous Improvement Agent

The agent examines how Forge-C operates and proposes experiments to improve throughput, recovery, and engineering evidence. It takes repeated observations from the Plant Floor, turns them into a question and a falsifiable hypothesis, then records the idea for independent supervisor and maintainer review.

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

For a qualified runtime change, the pre-run review binds the runtime manifest, qualification evidence, predecessor, successor and changed CAPAs. The proposer, author, inspector, supervisor and maintainer each evaluate the same request. The supervisor can admit the changed runtime after all five reviews approve all listed changes. This review is separate from permission to perform an isolated qualification and applies to a changed-runtime successor. An already-running order can continue using its pinned runtime and ordinary recovery checkpoints.

## Deploy on another Forge-C host

1. Install the checkout in an approved local Python environment with the project's pinned MCP dependencies.
2. Copy the example configuration from `config/factory/continuous-improvement.json` into the user configuration directory. Point its source URLs to the host's loopback Plant Floor feeds. Configure both reviewer heartbeat paths and the lines each role is authorized to review.
3. Run `bash scripts/install_continuous_improvement.sh /path/to/venv/bin/python`. The installer preserves an existing user configuration.
4. Verify all three service heartbeats and connect an approved proposer to the versioned skill and MCP queue. For Omniverse, bind the review adapters to the actual Omniverse role evidence before permitting reviews of that line.

The current installation observes the Omniverse floor from this machine. Only the local twin is in the local reviewers' approval scope. The service uses no direct model API or implementation tools. Moving the observer to Omniverse uses the same service and schema, with local feeds and an approved proposer configured there.
