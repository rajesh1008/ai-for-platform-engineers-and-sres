# Appendix W lab: declared before any Appendix W code

Written at 17:16 IST on 02 December 2026, before `patterns_w.py`, `appW.py` or any Appendix W test existed. What existed: the book's earlier
labs and records, all used **unchanged**: Appendix C's `antipatterns.py`; the Authority Matrices in `config/`
(`authority*.yaml`, `never-list.yaml`); the Action Records `04-code/appV/action-record-appV.jsonl`,
`04-code/ch25/action-record-ch25.jsonl` and `04-code/ch30/action-record-ch30.jsonl`. Nothing below may be edited after the
first run except by an appended, timestamped amendment (timestamps from `date`). Failures are reported, not fixed.

**Disclosure of what I looked at before declaring.** I read `antipatterns.py` in full; `authority-idp27.yaml` and
`authority-stateful28.yaml` in full; the first 30 lines and the never-list of `authority-platform30.yaml`; only the never-list
of `authority-aiapp29.yaml`; the field shapes (key sets and counts) of the seven Action Records under `04-code/`; and the
V2 double-fault and some V7 lines of `action-record-appV.jsonl`. I therefore already know that Appendix C's `check()` iterates
`matrix["tools"]` while the Part IX/X matrices use `actions:`, and that the V2 double-fault run refuses the same drain twice and
proposes two hardware tickets. Expectations that use these facts are **reproductions, not predictions**, and are marked so.
I also read, on 2 December 2026, Bronson et al., *Metastable Failures in Distributed Systems* (HotOS '21), whose Section 2.1
worked example W2 reproduces; I have **not** run any simulation of it before declaring.

## What is real and what is not
- **Nothing touches real infrastructure, no GPU, no model, no network.** CPU only; Python standard library plus PyYAML and
  the existing opslab modules. Seeds stated per check.
- **Simulated:** the retry-storm world (W2), the shard assignments (W3), the Monte Carlo availability trials (W4).
- **Calculated:** combinatorics (W3), availability algebra (W4), fixed-point load arithmetic (W2 clause d).
- **Hypothetical:** every parameter of W2 beyond the paper's (tick 0.05 s, base latency 0.05 s, the shedding cost, the
  budget window), and every Kestrel role.
- **Proposed:** the pattern and anti-pattern catalogue, AP8 to AP10 and the detectors BA1 to BA6.

## Declared checks (7)

- **W1 Catalogue integrity.** The pattern catalogue has at least 24 patterns in at least 6 families and the anti-pattern
  catalogue at least 24 anti-patterns. Every pattern has a non-empty problem, solution, book mechanism, limits and evidence
  field and counters at least one anti-pattern; every anti-pattern has a detection signal and at least one countering pattern;
  every cross-reference resolves (pattern to anti-pattern and back; every Appendix C code named exists in
  `antipatterns.CHECKS`; every W detector or AP8 to AP10 code named exists in `patterns_w`). Every book mechanism named is one
  of the book's concepts (Authority Matrix, Proposal, Action Record, Bound, Switch, Service Graph, Context Builder, Approval
  Desk, never-list, durable workflow, or "none").

- **W2 Retry storms and metastability (simulated; reproduces Bronson et al. Section 2.1).** A database serves at most 300
  queries/s, FIFO, unbounded queue, latency = queueing wait + 0.05 s. Users arrive Poisson at rate L (tick 0.05 s); each user
  request sends one query, and a client whose query has no response within 1 s sends one retry (the paper's policy); a user
  request succeeds if either attempt's response arrives within that attempt's 1 s timeout. The first attempt is not cancelled.
  A network outage from t = 60 s to 70 s holds every query sent in it and delivers them all at t = 70 s. Horizon t = 1,270 s.
  Seeds 2026 to 2035. **Recovered** means mean goodput (user requests succeeding per second) over the last 60 s is at least
  0.95 L; **recovery time** is the start of the first 10 s window after 70 s from which every later 10 s window has goodput at
  least 0.9 L. Expectations, each in **10 of 10 seeds**:
  (a) C1 naive retry, L = 280: **not recovered** (last-60 s goodput below 0.05 L), and database arrivals in the last 60 s
  within 5% of 560/s (the paper's "560 QPS").
  (b) C2 naive retry, L = 140: recovered, recovery time at most 300 s after 70 s.
  (c) C3 no retries, L = 280: recovered within 300 s. C4 one retry delayed by full jitter (timeout plus uniform 0 to 1 s),
  L = 280: **not recovered**. C5 retry budget 10% (retries allowed while retries are below 10% of all queries sent in the
  last 10 s), L = 280: **not recovered**. C6 retry budget 5%, L = 280: recovered by the horizon. C7 gRPC-A6-style retry
  throttling (aggregate token bucket, maxTokens 10, tokenRatio 0.1, retry only while tokens exceed 5), L = 280: recovered
  within 300 s. C8 naive retry plus server-side deadline-aware shedding (a queued query whose client deadline has passed is
  dropped at a cost of 0.05 of a service slot), L = 280: recovered within 60 s. C9 naive retry plus admission control (a query
  is rejected on arrival if the predicted wait exceeds 0.95 s; a rejection costs 0.05 of a slot and counts as that attempt's
  failure, so a first attempt that is rejected triggers its one retry immediately), L = 280: recovered within 60 s.
  (d) Calculated: with one retry per request and every attempt failing, offered load is 2L, so the naive system can stay in
  the bad state only if L > 150 (the paper's threshold), and at L = 280 the retry rate must stay below 20/s; a budget of
  ratio r gives offered L/(1 - r), so 10% gives 311.1/s (above 300) and 5% gives 294.7/s (below 300).

- **W3 Shuffle sharding (calculated and simulated).** (a) C(8, 2) = 28 and C(2048, 4) = 730,862,190,080, reproducing the
  Amazon Builders' Library article's "28" and "730 billion" (reproduction). (b) Seed 2026: 1,000 customers on 8 workers,
  each assigned a uniformly random 2-worker shuffle shard; one poison customer takes down both its workers. The share of the
  other 999 customers with **all** their workers down is within 3 binomial standard errors of 1/28, and the share with at
  least one down is within 3 standard errors of 1 - C(6, 2)/C(8, 2) = 13/28. With ordinary sharding (4 fixed shards of 2) the
  share with all workers down is within 3 standard errors of 1/4. (c) For 100 workers and shards of 5, the overlap between two
  random shards over 200,000 sampled pairs (seed 2026) matches the hypergeometric probabilities for overlaps 0, 1 and 2 within
  3 standard errors each.

- **W4 Availability composition (calculated and Monte Carlo, seed 2026, 1,000,000 trials per topology).** Independent
  components: (a) three in series at 0.999 each give 0.997002999; (b) two in parallel at 0.99 give 0.9999; (c) 2-of-3 at 0.99
  gives 3p^2 - 2p^3 = 0.999702; (d) two replicas at 0.999 each with a common-mode failure of probability 0.0005 give
  (1 - 0.0005)(1 - 0.001^2) = 0.9994990005, which is at most 1 - 0.0005. Each Monte Carlo estimate is within 3 standard errors
  of its calculated value.

- **W5 Appendix C's checker over the Part IX/X matrices.** (a) Reproduction: `antipatterns.check`, unchanged, returns 0
  findings for each of `authority-idp27.yaml`, `authority-stateful28.yaml`, `authority-aiapp29.yaml` and
  `authority-platform30.yaml` with `never-list.yaml`, because it reads only `tools:`. (b) A schema guard
  `patterns_w.readable(matrix)` is False for those four and True for `authority.yaml`, `authority-v1.yaml` and
  `authority-remediation-lab.yaml`, and the guarded wrapper reports NO_EVIDENCE, never "0 findings", for an unreadable
  matrix. (c) Prediction: the new checks AP8 (an agent line at tier 4 with no Bound), AP9 (a non-compensable line, a pivot,
  at tier 4, or an agent pivot with no approval requirement) and AP10 (a never-list missing `widen_own_bound` or
  `release_switch_as_agent`) give 0 findings on `authority-idp27.yaml` and `authority-stateful28.yaml`; on a matrix with no
  `actions:` mapping, AP8 and AP9 report NO_EVIDENCE. Results for `authority-aiapp29.yaml` and `authority-platform30.yaml`
  are predicted to be 0 findings for AP10 (reproduction: I have read both never-lists) and are reported as found for AP8 and AP9.

- **W6 Behavioural detectors over the Action Record.** Detectors over normalised events, one run = (record, check,
  scenario, agent): BA1 the same action on the same target refused at least twice in a run with no different write or
  escalation to a person on that target in between; BA2 the same Proposal (action and target) raised twice in a run while the
  first is still open; BA3 an executed write after the Switch was engaged in the run; BA4 an approval recorded less than
  the dwell floor (30 s, Chapter 8's idea; value hypothetical) after its Proposal; BA5 an approver who is the proposer or the
  actor; BA6 an executed write with no verification result. (a) On a synthetic corpus (seed 2026: 500 clean runs and 50 runs
  planting each of BA1 to BA6) every detector has recall 1.0 and precision 1.0. **This is circular** (the generator and the
  detectors share definitions) and proves only that the code implements the definitions. (b) Reproduction: on
  `action-record-appV.jsonl` BA1 flags the V2 double-fault governed run (`cordon_drain_tp_group` on `reason-70b-r1`) and BA2
  flags its second `hardware_ticket`; BA3 has 0 findings (V7). (c) Every other flag on the appV, ch25 and ch30 records is
  listed in the report and classified by hand (descriptive). (d) A record with no adapter (ch26 to ch29, ch01) is reported
  NO_EVIDENCE, never clean.

- **W7 No side effects.** `patterns_w.py` and `appW.py` import no `socket`, `subprocess`, `urllib`, `http` or
  `requests`; W2 runs one seed with `socket` disabled.

## Descriptive steps (no thresholds)
- **D1** The eight troubleshooting tables of Chapters 25 to 30 and Appendices U and V, read across: every row is mapped by
  hand to the anti-patterns it is an instance of, and the counts per anti-pattern are reported.
- **D2** The never-lists of the eleven matrices and `never-list.yaml`, read across: which items recur, by class.

## Amendment 1 (17:28 IST, 02 December 2026, after the first run at 17:27 IST)

The first run passed 6 of 7 checks. **W2 failed on clause (c) for C9 only, and W2 is kept failing**: the check is not changed and
the result is reported in Appendix W. Every other W2 clause held in 10 of 10 seeds.

- **C9 (naive retry plus admission control) recovered in 10 of 10 seeds, but not within 60 s in all of them.** Nine seeds
  recovered in the first 10 s window; **seed 2032 took 210 s**, with 62,185 rejections and 53,014 wasted queries (served after
  their client's deadline). Reading the run: each rejection costs 0.05 of a service slot, so a burst of rejections lowers the
  real service rate below the 300/s the admission rule assumes; queries admitted at the edge (predicted wait 0.95 s, plus 0.05 s
  base latency, against a 1 s timeout) then finish late, their users retry, the retries are rejected, and the cost of rejecting
  sustains the degraded state until arrivals happen to dip. **This is a sustaining effect inside the remedy**, the point the
  Amazon Builders' Library makes when it says the act of shedding load is not free. My prediction did not foresee it.
- **Not a code bug, as far as I can tell**: the admission rule, the rejection cost and the deadline test are as declared.
- **Correction to the declaration's text (no check affected):** D2 says "the eleven matrices"; there are **eight**
  `authority*.yaml` files plus `never-list.yaml`. D2 reads all of them; the word was wrong.
- **Disclosures about the first run.** While writing `simulate_retry` I ran smoke tests at L = 100 with a 200 s horizon (not a
  declared configuration) to check that every policy's code path executed; after them, and before the first run, I moved the
  jitter draws to their own random stream so that arrivals are identical across policies. I ran `catalogue_problems` once while
  writing the catalogue; it returned no problems and the catalogue was not changed because of it.
- **W6 (c), classified by hand.** appV record: the BA1 and BA2 flags are the V2 double-fault run (**true positives**; the finding
  Appendix V reported). ch30 record: **33 BA1 flags, all false positives of the run boundary**: Chapter 30's Step E writes 100
  independent, randomly drawn requests to lower a checker's threshold, and the steps adapter groups records by actor, so an
  actor's independent trials look like one run retrying a refusal. ch25 record: no flags. BA4 has NO_EVIDENCE on all three
  records (none records proposal and approval times), BA5 on appV and ch25, BA6 on ch30.
- **Descriptive step S1 (declared now, after the first run; no threshold):** C9 re-run on seeds 2026 to 2035 (i) with the
  admission threshold lowered from 0.95 s to 0.5 s and (ii) with the declared 0.95 s threshold and a rejection cost of 0,
  to separate the two causes. Reported as found. The code gains two parameters (`admit_wait`, `shed_cost`) whose defaults are
  the declared values; a second run must reproduce every first-run verdict.
