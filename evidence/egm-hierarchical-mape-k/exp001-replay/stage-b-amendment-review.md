VERDICT: ACCEPT
No must-fix items remain. This is a technical review, not owner approval, and it grants no promotion.

REVIEWED
- Public commit b6019809 (parent 24f238c2). Private commit for the live root 3d43f357 (68e24c5d plus the decision record, on 926bdd3e).
- exp001_replay.py: 41003758e11b41387b24d14f9fa35fa6b1a8c41bf202ef6484ee12cf893523ec
- exp001_replay_launcher.py: b37c592bdc8febbe64b692ede3bd82685ddb358600cdd22c43b1ed5c26827198
- exp001-stage-b-amendment.md: dd77fdcd0fac7ca076a7e22f66078f9a61b51be77e20421e99a2c1bcc3ed8901
- Decision record: ea1309119d7cbe3222027a43065602c49ffc8021680cb46c999f1c09a07d4981
- stop_between_requests.py: 14a8d35212d9d571f3e403ac80364c17329d079a128a94c19c35f40a619a776d
- prepare_amendment.py: 6d67dfb0e3eab3012378c880e65e6f620ab645c64e9ea470c67e92ccb294f6dd
- All three source files are identical in both commits. The decision names the r5 root, 926bdd3e, the sealed manifest, this document's hash, the unchanged ln 0.90 rule and the 16 cases I derived myself. The other operator scripts are unchanged from round 1.

FIRST-ROUND FINDINGS (fdc6c175, verdict REVISE) AND RESOLUTION
1. MUST-FIX: one transient failure of the G harness in either pass made a legitimate continuation INVALID. RESOLVED: only `author` is compared, and G differences are listed as `gate_differences`. My reproduction now gives COMPLETE / BETTER / 3-B1 for a failure in either pass.
2. MUST-FIX: the stop script signalled the driver before stopping the wrapper, so an immutable final result could be settled. RESOLVED: the wrapper stops first, and the script exits without a signal unless that unit has ended and the same driver still runs.
3. An INVALID result did not disclose the amendment. RESOLVED: `failure_provenance` adds the amendment and its limitations. If the binding itself is invalid it says so.
4. A phase 1 publication cut between link and unlink led to INVALID. RESOLVED: a relaunch finishes the publication; until then it counts as LEDGER_INCOMPLETE. My reproduction now completes normally.
5. An unscored inspection after the stop was described wrongly. RESOLVED: the text is corrected, and the script waits for that arm's score.
6. The stop script stated a wrong timing margin. RESOLVED: after an Author reply it acts only at 0.2-1.0 s; the recorded gaps to the next reservation there were 1.5-1.8 s. After an Inspector reply it needs the score and an age of at most 6 s; the recorded gaps were 7.8 and 10.9 s.
7. The document did not say when it was written or that replies could still arrive. RESOLVED: both are stated.
8. The binding check hid its refusal reason. RESOLVED: `Refused` is re-raised unchanged.
9. prepare_amendment.py could not be rerun, and evidence/ was not inventoried. RESOLVED, by reading.

VERIFIED IN THIS ROUND
- Full EXP-001 suite in my own clone of the host `pr` checkout, whose three source files have the hashes above: 436 tests, 435 passed, 1 skipped.
- On the private commit the same suite listed one failure, `test_profile_copy_changes_exactly_three_keys`. It expects an unpatched cpu.yaml, and that branch carries the approved patched one. It passes on `pr`.
- My six first-round reproduction tests, rerun on 3d43f357: all pass, with the corrected outcomes above.
- On private copies of the rehearsal root, mounted at the live path in a private namespace with stage checks active:
  - Binding, seal, stage A, history, case 1 scores, census and accounting pass.
  - The open case 2 inspection settles to UNKNOWN and can be resent.
  - The real G harness reproduces both case 1 results.
- Real result stage on those copies, with synthetic Author records for the 14 missing cases: the futility path gives COMPLETE / INCONCLUSIVE / F1. The continue path with stage B unfinished gives INCOMPLETE / INCONCLUSIVE.
- Stop script against a fake systemctl, ledger and driver:
  - With the wrapper still active, it exits and the driver is untouched.
  - After an Inspector reply it signals only once the score exists.
  - A late score is skipped, and the next Author boundary works.
- Carried over from round 1, on code this change does not touch: selection, statistics and power table, no route from a stop to BETTER or WORSE, and the seven disclosed file hashes.
- Live root at 06:58 UTC: still on 926bdd3e, three stage outcomes, no final result, no amendment files.

RESIDUAL RISKS (accepted, not blocking)
- If the G harness fails in the registered loop for an arm that already has an Inspector attempt, `verify_arm_score` rejects it as an unbound inspection and the result is INVALID. This is registered behaviour after any restart. Here it concerns case 2, variant arm. Found by reading, not reproduced.
- If the stop script dies after stopping the wrapper, the first driver keeps running the registered stage with no wrapper. Nothing is settled, and the script can be rerun.
- In "What was known", "that inspection" appears before the bullet that introduces it. Wording only.

NOT CHECKED
- A real SIGTERM and relaunch in the same root; this will be the first. If the old instance is not proven quiet, the launcher refuses and the campaign pauses without settling.
- The author's throwaway-unit test that the stage survives the wrapper stop. I did not repeat it, because I was told not to touch services.
- prepare_amendment.py, start_amended.sh and continue_campaign.py were read, not run by me.
- No outcome value was printed or used. My scripts did read ledger, score and reply files in the copies to validate them.

This acceptance covers only the hashes above. Any further edit to those files needs a new review.
My scratch folder on the host, scratch/exp001-amend-review-20261223, holds root copies. `root-1.0`, `root-0.7`, `r2-a` and `r2-b` contain SYNTHETIC records and must never be used as evidence.
