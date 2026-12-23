# W0 owner-signature waiver: qualification evidence (rev 3.1, commit 5be5bdda)

These files back ADR-DA-028 and the W0 contract copy, section "Revision 3.1 notes".

- `qualification-summary.json` covers two runs, both from a clean worktree (no tracked changes, no untracked files):
  - the focused P2 list plus the P0 tool tests, on tmpfs: 1441 cases, 1418 passed, 10 failed, 5 errors, 8 skipped;
  - the T22-dependent files on the HDD layout, from a sibling worktree: 59 cases, 57 passed, 1 failed, 1 error.

  The summary also holds the junit digests, the skip list with reasons, and a failure table that gives each failing case's state on `d6e1dd55` and on the HDD rerun.

  Every failure except one also fails on `d6e1dd55`. The exception is T22, a new test, which fails only on tmpfs and passes on the HDD layout. **Result: no new failures against `d6e1dd55`.**
- `p0-auth-base-check.json` is the read-only P0 base check (`tools/w0_auth_base_check.py`, schema 2), condensed, with the digest of the full report. The unit names and some host details are left out.
  - **As found:** it fails on one transient unit left by a PR #60 test run. Every path that unit names is a test fixture under the qualification base.
  - **With that unit named as a qualification unit:** PASS. The check covers 158 units (132 loaded, 156 unit files) and 957 bases; no production base is allowed, or would be allowed once created.
  - Both waiver roots exist and are private.
- `t11-cli-transcript.txt` is the T11 CLI round trip, `authz waive` and `authz verify`, run on a fixture record in a private temp root. It shows `AUTH_OK_OWNER_WAIVER` and the waiver body bytes.
- `privacy-scan.json` is a pattern scan of these files: IPv4 addresses, home paths, email addresses, key and token markers, and host and account names. Host names are replaced with `<host>`.
