# Blind review by a person (prepared 2026-12-01, not yet done)

**Why.** Model judges disagree about whether the package's requirement sets hold fewer defects than one carefully
prompted call (impact report, section 7.6): three judge and rubric combinations say clearly fewer, the one judge that
shares neither the package's checklist nor its inspector model (Claude Opus with a neutral prompt) finds about the same.
A person scoring a blind sample settles it.

**What.** `SHEET.md` holds 40 system requirements in random order: 20 drawn at random from the one-call set (baseline
4) and 20 from the package's accepted run 6 set, both written from the same inputs. The arms are hidden; `key.json`
holds them, and `key.sha256` (committed before scoring) shows the key was not changed afterwards.

**Blinding.** The rows name the system the same way, references to other requirements and inputs are replaced by
placeholders, and sources are not shown. The two arms still differ in length and level of detail; that is part of what
is compared, so it cannot be hidden. Scoring single rows does not show contradictions between requirements; the model
judges in the impact report do.

**Who.** Preferably an embedded or safety engineer from outside the team, who has not seen either set. If the owner
scores it, say so with the result.

**How (about 40 minutes).**
1. Open the inputs (`examples/safety-supervisor/accepted/needs/`) and `SHEET.md`. Do not open `key.json`.
2. Score each row 0 to 3, write a short reason, and note the minutes it took. Score the content: the two arms may differ in
   style (for example how they name the system), which is not a defect.
3. Commit the filled sheet. Then run `python3 score.py` in this folder: it checks the key's hash and prints the
   mean score and the count of major or blocking per arm.
4. Record the result in the impact report, whatever it shows.
