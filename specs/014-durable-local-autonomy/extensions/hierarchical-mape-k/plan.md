# Hierarchical MAPE-K implementation and verification plan

**Revision 0.1 · Design-derived plan.** Approved architecture and its exact digest are recorded in the [baseline](architecture-baseline.md). Implementation readiness is assessed against the [six independent findings](../../../../evidence/egm-hierarchical-mape-k/r2/targeted_review_report.md) and the [interface contracts](contracts.md).

The [heterogeneous integration design](het-integration-design.md) and [native CPU experiment design](native-experiment-design.md) document the scoped proposals. The [heterogeneous follow-up](../../../../evidence/egm-hierarchical-mape-k/r3-het/targeted-review.md) and [native CPU review](../../../../evidence/egm-hierarchical-mape-k/r3-native/targeted-review.md) retain the independent findings and distinguish reproduced evidence from held runtime work.

The [grouped source provenance increment](native-grouped-role-context.md) verifies preparation separately from authenticated admission. The [same-order detachment increment](het-reader-detachment.md) defines the isolated preflight reader and its qualification conditions. The [worker publication increment](het-worker-publication.md) defines the isolated completion witness and selection boundary.

| Increment | Entry and scope | Required exit evidence |
| --- | --- | --- |
| SDD-1 | Reviewed design and explicit owner approval of architectural decisions. Work in the Feature 014 extension on draft PR #59. | Freeze the requirement, contract, task and verification IDs. Verify every cross-link and the byte-identical design baseline. Review the open execution decisions separately. |
| M1-A | R2-B01/B03 closure for admission, quiescence and the separate CPU venue. Existing AFO auth, operations, native runtime and verifier jobs. | Both private roles pass placement, context, identity, durable binding and scope checks. Demonstrate lost launch response, ambiguous identity, blocked child, revoked grant and unchanged other jobs. |
| M1-B | M1-A evidence and R2-B02/B04 closure. Existing native launch, disposition, structured request and comparison interfaces. | Paired records tie exact emitted requests to checked source, sealed order and matching CRE decision. Demonstrate that costs survive a refused, stopped or retried run, and verify exact terminal identity and handoff. |
| M1-C | M1-B evidence and the signed EXP-001 workload, oracle and budget. One generic Author instruction change in the private candidate. | Repeat paired controls and holdout with evidence custody. Report all attempts, quality and accepted productivity. Preserve refusal and inconclusive outcomes. |
| HET-R0 | Separate offline PR #60 scope and immutable replay artifacts. | Repeat equivalence, default disabled, memory guardrail and retained evidence for scoped deterministic checks. No mixed-workload result is established by R0. |
| HET integration | R2-B05/B06 closure, reviewed native graph and reader control, isolated launcher and exact staged approval. | Demonstrate same-order detach on both progress surfaces, preserved report and Inspector input, lock collision, hard stop of a real blocked child, cumulative restart budgets and stale publication rejection. |
| Mixed A/B/C, GPU canary and rollout | Independent resource measurement, prior-stage evidence, existing CRE/admission and explicit applicable authorization. | Measure canonical product outcomes and production guardrail. Verify exact candidate readiness, scoped rollback and unchanged protected quality criteria. Record independent canary and separate rollout decisions. |

### Regression and evidence collection

Use the pinned sources, tools, role skills, CPU profiles and runtime identities for each trial. Collect results for both arms from the native owner, including refused or incomplete work. Preserve exact authorization references and hash-scoped logs locally. Attach only the report and evidence references appropriate for the draft PR. Existing native receipts govern decisions. Each new executable verification entry is allocated in [traceability.csv](traceability.csv) and remains planned until executed.

### SDD-1 traceability check

From the repository root, run `python3 tests/spec/validate_design.py`. Then run the extension check below to verify requirement coverage, cross-references, links and frozen design identity.

```bash
python3 - <<'PY'
import csv
import hashlib
import re
from pathlib import Path

extension = Path('specs/014-durable-local-autonomy/extensions/hierarchical-mape-k')
evidence = Path('evidence/egm-hierarchical-mape-k/r2')
baseline = (extension / 'architecture-baseline.md').read_text()
spec = (extension / 'spec.md').read_text()
contracts = (extension / 'contracts.md').read_text()
tasks = (extension / 'tasks.md').read_text()
review = (evidence / 'targeted_review_report.md').read_text()
design = Path('docs/designs/forge-c-hierarchical-mape-k.md').read_bytes()
assert design == (evidence / 'design-as-reviewed.md').read_bytes()
assert hashlib.sha256(design).hexdigest() in baseline
assert 'eu aprovo as decisoes arquiteturais' in baseline

with (extension / 'traceability.csv').open(newline='') as stream:
    rows = list(csv.DictReader(stream))
requirements = re.findall(r'^\| (HM-R\d+) \|', spec, re.M)
assert len(rows) == len(requirements)
assert {row['requirement'] for row in rows} == set(requirements)
assert len({row['verification'].split()[0] for row in rows}) == len(rows)
for row in rows:
    assert f"| {row['architecture']} |" in baseline, row
    assert all(f'| {key} |' in review for key in row['blockers'].split('/') if key), row
    assert all(f'## {key} ·' in contracts for key in row['contract'].split('/')), row
    assert f"| {row['task']} |" in tasks, row
    assert row['status'] == 'PLANNED', row

for document in extension.glob('*.md'):
    for link in re.findall(r'\]\(([^ )]+)\)', document.read_text()):
        if not link.startswith(('https://', '#')):
            assert (document.parent / link.split('#')[0]).is_file(), (document, link)
print(f'PASS: {len(rows)} requirements, verification links and frozen EGM baseline')
PY
```
