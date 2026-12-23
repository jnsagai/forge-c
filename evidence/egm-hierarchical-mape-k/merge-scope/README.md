# Merge-scope checks for PR #59

These records back the counts and review claims in the PR description. They cover the changes made to prepare the merge. They are not a review of the whole PR and not a native or model qualification.

## Tests

[test-summary.json](test-summary.json) holds the counts, the tested commit and the digests of the test reports. [failures-shared-with-main.txt](failures-shared-with-main.txt) lists every test that fails both on `main` and here. Most of them need reference inputs or tools that are not in the repository. The commits after the tested one change only documentation and evidence.

Two notes on tests that depend on timing:

- A test marked `passes_when_its_file_runs_alone` failed while many test files ran at the same time.
- `test_line_stack_lifecycle.py` contains one such test. Forty repeated runs under load failed 3 times on `main` and 7 times here, with the same kind of process-observation error. The code that raises it is unchanged in this PR.

## Reviews of the merge preparation

One independent reviewer, a separate agent that did not write the code, checked each step from the diff and the requirements. It ran its own attack scripts.

| Reviewed commit | Subject | Verdict | Result |
| --- | --- | --- | --- |
| `eb4eaec3b` | Queue stores and merge scope | Accept with fixes | A damaged version 11 store was still accepted. Fixed in `e55859291` |
| `42639eefe` | Fixes for the first round | Accept | No open must-fix item |
| `2a9027a87` | Order preparation without Git | Accept | Two optional findings, fixed in `c5ee512a1` |
| `c5ee512a1` | Whole-PR review findings | Accept with fixes | Code accepted. Two text corrections, made in `7526cef3e` |
