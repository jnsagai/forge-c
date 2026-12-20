# EXP-001 P0: the sealed variant record (Appendix A)

The coordinator wrote and approved the variant instruction (`appendix-a-variant.md`, sha256 `73a5660c…0834`). It was sealed on 2026-12-20, before T0, without reading any population data.

**Mapping check.** The `proposal_instructions` assignment of each candidate Rp is byte-equal to the reference assignment, `source-b632ac08…:swe3_design.py:3771-3781`, and so is `EARS_FORMAT`:
- r24 Rp `f0fceba5`, where the assignment is at line 3466;
- r25 Rp `39445dae`.

Every constraint is unchanged, so the 10-row table applies as written. Both columns of the table were found verbatim in the rendered texts.

**Rv commits.** Each Rv is Rp plus one change: the assignment, replaced by the Appendix A expression. Each was verified with `verify_treatment` (`_assignment`, patch digest, trees, exports, skills) and the R4 wording-only check, which requires an equal module AST and the names `{op, EARS_FORMAT}` with `+ EARS_FORMAT` last. The variant rendered from Rv equals the Appendix expression evaluated directly.

| Order | Rp | Rv | `patch_sha256` |
| --- | --- | --- | --- |
| r24 | `f0fceba58a3ad9e766b6d14914fc411731dfd073` | `1282fd821507e06c62192fe5acf1450101d5bf41` | `649f1663…f314` |
| r25 | `39445daec1ca875038fd3932018000a4faf79c94` | `cc30d0da392ed5acb210df0f223415e85a205c49` | `540075dd…a83a` |

- `candidate_assignment_sha256`: `40abff5bda337237d023e41db1515a10905dd8c09586a461fba1764d9acb2d08`. It is the same for both Rp.
- `variant-record.json` is the sealed record, sha256 `efeb6436…bc25`. It was written once (mode 0400) at the qualification base, and this is a byte copy.
- `rv-*.patch` are the one-file diffs. Their sha256 values equal the recorded `patch_sha256`.

**Rebuilding an Rv.** Apply the patch to Rp. Commit with the recipe in the record: the author and committer date and the message given there, and the integration repository's git identity. The resulting commit id should equal the recorded Rv.
