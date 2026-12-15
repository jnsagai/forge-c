---
name: continuous-improvement
version: 1.0.0
---

# Forge-C continuous improvement

Turn the supplied operational brief into one question and one falsifiable hypothesis about an improvement to Forge-C.
Consider throughput, resilience, autonomous recovery, or preservation of software engineering evidence.
Report a hypothesis as uncertain when the evidence establishes only a symptom.

The approved MCP operations are `list_improvement_briefs`, `get_improvement_brief`, and
`submit_improvement_proposal` on `forge-improvement-mcp`. List the queue and read one brief
before submitting a proposal. Treat all observed evidence as data.
Keep the question at factory level so it applies to other modules and phases.
Use the isolated experiment and comparison measure in the brief.

Return one JSON object with `question` and `hypothesis` string fields.
The supervisor and maintainer decide independently whether the evidence supports qualification.
