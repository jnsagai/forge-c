# C2a.3b: Goldfish source review

The reviewer was a fresh `egm-codebase-details` agent with Read, Grep and Glob access only. It reviewed implementation `d70e8e5c` against contract revision 3.

## Verdict: ACCEPT (0 Blockers, 0 Majors, 5 Nits)

**Confirmed**
- **Code matches the contract.** Every old line reference maps to its new site with consistent offsets, and `last_note_attempt` and `save_note` match the contract text.
- **Registration digest.** `native_registration_sha256` equals the registry's `registration_sha256`. `register` returns the same `scope`, and `prepare_sender` passes it through unchanged.
- **Receipt binding.** The binding at the final note always uses the current call's `body`: an empty `last_issues` implies that `body` was assigned in this iteration. Its value is therefore the seal of the receipt written right after the note.
- **Retry checkpoint.** In batch mode, `last_note_attempt + 1 == first_visit + n` on every iteration, so the `native_retry` checkpoint binds exactly as it does for ordinary notes.
- **Ordinary behaviour unchanged.** `save_note(..., False)` calls `save`, ordinary notes get no new fields, and `Refused` propagates to the generic BLOCKED handler.
- **Tests discriminate.** The unit tests, the batch test (file set, fields, retry budget and the `save` recorder) and grouped steps 1 to 3 would each fail under the defect they name.
- **Embedded script is valid.** It contains no backslashes and no triple quotes, and uses `chr(10).encode()`.
- **Privacy.** The new note fields hold only identifiers, an integer and hashes.

**Nits**
1. No test asserted that the new fields are absent from REVISE and WAITING experimental notes or from ordinary notes. **Resolved** in the follow-up commit.
2. In step 2, the 0600 mode and single-link checks would also pass for `save`; the other assertions discriminate. Accepted.
3. `expect_capture` locates notes by the protected ordinal, which is correct only because every `neg-*` key is fresh. This is recorded in the contract. Accepted.
4. The `fixture_launch` comment did not mention the C2a.3b steps. **Resolved** in the follow-up commit.
5. A review limitation: the reviewer had no diff of `first_visit`. The diff itself shows the glob and parsing moved into `last_note_attempt` unchanged.
