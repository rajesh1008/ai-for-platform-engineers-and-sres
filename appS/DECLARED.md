# Appendix S lab: declared before any Appendix S code

Written at 14:09 IST on 02 December 2026, before `readiness_s.py`, `appS.py` or any Appendix S test existed. What existed: the
Chapter 30 lab and its artefacts (`04-code/ch30/report.json`, `action-record-ch30.jsonl`, `config/authority-platform30.yaml`,
`platform30.py`, all unchanged by this appendix), and the primary sources read for the appendix (logged in the C046R007 research
verification log). Nothing below may be edited after the first run except by an appended, timestamped amendment. Failures are reported.

## What is real and what is not
- **Nothing touches real infrastructure, no real model is called, no network is used.** The "evidence bundles" are Python dicts. The
  clean bundle and the seeded bundles are **constructed fixtures**. Their statuses are declared, not measured.
- **Real:** the checklist data, the verdict logic, the arithmetic (error-budget minutes, serial product, Erlang C, rule of three) and
  the automated evidence collector, which reads Chapter 30's own files and reuses `platform30.py` unchanged.
- The Chapter 30 platform is itself a simulation. A pass here says the **artefact exists and is internally consistent**, never that a real
  organisation is ready. Seed 2026. CPU only. Python standard library plus PyYAML.

## The artefact
A readiness checklist of **40 items in 9 domains**, each with an id, domain, question, the artefact that answers it, a source chapter,
a weight and a `blocking` flag. A **blocking** item must be PASS for a GO. Statuses: PASS, FAIL, NO_EVIDENCE (nothing was supplied) and
STALE (evidence older than the item's declared maximum age; counted as NO_EVIDENCE). Verdicts: GO (every item PASS), CONDITIONAL
(every blocking item PASS, at least one non-blocking item not PASS) and NO-GO (any blocking item not PASS).

## Declared checks (8)
- S1 Integrity: ids unique; exactly 40 items in exactly 9 domains; every item has a non-empty question and artefact; every source chapter
  is an integer 1 to 30 or an appendix letter A to R; weights are 3 for blocking and 1 otherwise.
- S2 Chapter 30 collector: the automated collector, run on the real Chapter 30 files, decides some items PASS or FAIL and leaves the
  items that need organisational facts (rota, exercises, sign-offs) as NO_EVIDENCE. Declared expectations: the verdict is **NO-GO**;
  the only automated FAIL is the item derived from Chapter 30's kept-failing check D3 (the hourly sentinel alarm); at least 10 items are
  automated PASS; at least 15 items are NO_EVIDENCE. Counts are reported.
- S3 Seeded defects: a clean fixture bundle gives GO. Five seeded defects (an owner removed, the Action Record chain broken by editing one
  entry, a stale desk-capacity figure, a promotion with 298 clean executions, a pivot step with no approval digest) each move the verdict
  to NO-GO, and the failing items are exactly the five expected, nothing else.
- S4 Verdict properties: over 2,000 random bundles (seed 2026), (a) a GO has every item PASS; (b) moving one item from PASS to FAIL,
  NO_EVIDENCE or STALE never improves the verdict (order GO > CONDITIONAL > NO-GO); (c) the verdict ignores the weights.
- S5 Staleness: with a fixed clock, evidence of age exactly equal to the maximum is fresh and one second older is STALE, for every item
  that declares a maximum age.
- S6 Calculations: 30-day error-budget minutes for 99%, 99.5%, 99.9% and 99.95% are exactly 432, 216, 43.2 and 21.6; the serial product of the
  four Chapter 30 propose-path components equals `math.prod` of them and refuses an objective of 0.995; `n_for_bound(0.01)` is 299, so
  299 clean executions are the evidence for a 1% bound at 95% confidence and 298 are not; Erlang C for 12 Proposals an hour, 6-minute reviews and
  two reviewers gives a mean queue wait that the readiness rule (desk utilisation below 0.8) accepts, and with one reviewer it refuses.
- S7 Score is not the gate: a bundle with 39 of 40 items PASS (the one failure being blocking) has a weighted score of at least 0.95 and the
  verdict NO-GO.
- S8 No side effects: the module imports no `socket`, `subprocess`, `urllib`, `http` or `requests`; running the collector with `socket`
  disabled succeeds; it opens only files under the repository.

## Amendment 1 (14:12 IST, 02 December 2026), after the first run
The first run (`first-run-console.txt`) failed **S1** and **S6**. Both were **check bugs**, not findings, and both are mine.
- **S1:** the declaration said source chapters are 1 to 30 or appendix letters **A to R**. Three checklist items point at Appendix T (written in
  this same checkpoint) and one at Appendix V (not yet written). Amended: sources are 1 to 30 or **A to T**; the item that pointed at
  Appendix V (SWT-02) now points at Chapter 21. The S1 code and `readiness_s.py` were changed accordingly.
- **S6:** the check compared the serial product with a constant (0.99840) that I had worked out wrongly in my head. The declaration said
  "equals `math.prod`", not a constant. The product is 0.999 x 0.995 x 0.9995 x 0.9999 = 0.993409 (to six places); the check now multiplies
  the four numbers one after another and compares that with `math.prod` and with the value 0.993409.
No threshold was loosened and no other check was touched.
