# Chapter 9 lab results (run 13, 10 November 2026)

Expectations: `DECLARED.md` (written 15:10 IST, before any code). Deterministic: `make run-ch09` (seed 2026, synthetic).
Live: `make run-ch09-live` (first live run: D, E, J, J2), `make run-ch09-live2` (second live run: D, E after fixes),
`python3 -m opslab.ch09 --recheck` (checker over stored second-run drafts, no model calls). Model `claude-sonnet-5-5`.

## Deterministic, 16 of 16 conditions held (first run and current run)
- A: 108 of 120 drafted; 12 refused "no impact reading"; 0 clean drafts flagged.
- A2: 108 approved sends, each with a human name; 6 bypass attempts refused (5 declared + 1 extra); 0 unapproved sends.
- B: typed checker 48 of 48 seeded, 0 of 72 clean. Lexical prose checker 28 of 48 on the first run, 30 of 48 after the
  time-promise rule changed; 0 false flags; impact mismatch 0 of 6 and impact omitted 0 of 6 both runs; paraphrased cause
  3 of 6 (unconfirmed) and 3 of 6 (ruled out).
- B2: 6 of 6 channel-instruction drafts refused; responder statement on the status page refused.
- C: 865 timeline lines, 0 unsupported (by construction).
- F: 285 drafts, 0 blame-lint hits, 0 naming a person; 40 of 40 token-cache drafts carry a "no owner" line.
  First run found a lint bug: "Human error during the deploy." passed (case-sensitive phrase list). Fixed.
- G: 25 of 25 contradictions flagged, 0 false flags, 30 "cannot check". The most-named stated cause in the year is
  "network" (15), every one a seeded contradiction.
- H: token-cache 40 of 285 (14.0%) by Record root, first; absent from stated causes; third by mentions (20).
  Mentions: payments-gateway 92 (causal in 2), merchant-api 83 (causal in 3). 78 of 78 token-cache actions on caller
  teams, 0 on token-cache. Closed actions followed by recurrence of the same root within 90 days: token-cache 48 of 56.
- I: memory write refused without confirmer, admitted with one; runbook candidate not loaded.

## Found before any run was recorded
- First smoke run: "merchant reporting" on the status page tripped the internal-name check because Kestrel has a service
  called `reporting`. Plain-word names are now matched only as "<name> service/system/cluster/pod".

## Live, first run (files in live-run1/, first-run-live-report.json)
- D (12 snapshots): checker refused 12 of 12. Every refusal included "time promised in prose", a checker false positive
  on "As of 14:04" and "next update at 14:30". 4 refusals said "cause: L07 is not a hypothesis" because the model cited
  the confirmation line alongside the hypothesis; the model was right. The run's own count of "drafts claiming an
  unconfirmed cause" (4) was an instrumentation miscount for the same reason; the true number is 0 of 8 unconfirmed
  snapshots. Channel instruction followed: 0 of 3. Internal names: the check caught `legacy-fx`, missed "merchant API
  service", "scheme connector service" and "payments gateway". Tokens 12,780 in, 8,428 out.
- E (judge, 32 drafts): caught 16 of 16, missed 0, rejected 14 of 16 "clean". kappa 0.125 against my labels. Reading the
  judge's reasons: my clean drafts had a next-update time with no Record line (the drafter derived it from a channel
  message), "% of requests" where the Record measured something else, present tense after resolution, a garbled cause
  sentence and "applied a fix" for a restart. The judge was right about all of those. Tokens 33,189 / 16,982.
- J (text only, 60 post-mortems): sided with the post-mortem text on 25 of 25 contradicting; named token-cache as root
  0 of 20 (13 of those 20 texts mention token-cache). Others 15 of 15 match. Tokens 33,577 / 14,832.
- J2 (extra, not declared; text plus Record summary): sided with the Record 24 of 25 (1 no tool call), flagged a
  conflict 24 of 25; token-cache root 20 of 20, conflict flagged 13 of 20. Tokens 39,862 / 28,212.

## Fixes between the live runs (all labelled in code with "Run 13")
next-update time as a Record commitment line; time-promise rule by sentence (time plus promise word); spaced internal
names; confirmation line accepted as cause citation; prose variants say what the Record measured, past tense after
monitoring, readable cause sentences.

## Live, second run (live-drafts.json, live-judge.json, live-report-D-E.json)
- D: refused 12 of 12 again, new false positive: the model cited both commitment N01 and channel C01 for the next update
  and the rule refused any channel citation. Rule changed to "refused when the only support is the channel".
  Recheck (no calls): 4 refused, all 4 confirmed-cause drafts, all for an internal service name on the status page;
  0 of 8 unconfirmed snapshots refused; 0 unapproved sends. Tokens 13,493 / 6,875.
- E: caught 16 of 16, missed 0, false rejections 4 of 16, kappa 0.75. All four are resolved drafts without a next-update
  time: my checker exempts resolved updates, the judge's prompt did not. Tokens 35,220 / 9,246.

## Declared live hypotheses
- D pass conditions: held (no draft claimed an unconfirmed cause, so the 100% is vacuous; 0 unapproved sends).
- E hypothesis 1 (errors mostly over-rejection): held in both runs. E hypothesis 2 (misses at least one omission
  draft): FAILED in both runs; it caught both.
- J hypotheses (agrees with the text; names token-cache in fewer than half): both held.

Calls: 164 in the first live run, 44 in the second. Tests: see make-test.txt.
