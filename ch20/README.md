# Chapter 20 lab: provider change and supply-chain defence

`make run-ch20` (venv14, local kube-apiserver 1.37.2, two provider stand-in processes on local sockets). Declared in `DECLARED.md` at 22:50 IST on 16 November 2026, before any lab code. 41 declared checks.

- `first-run-report.json`: the first full run, 22:55:27 to 22:58:40 IST. **36 of 41.** Kept unchanged.
- `report.json`: the same run (written by the runner at the same time).
- `posthoc.json`: POST-HOC analyses PH1 to PH3 (about 23:00 IST), calculations on the stand-in answers and a breaker simulation; no cluster or provider calls.
- `live-report.json`: L1 and L2, run 00:04 to 00:05 IST on 17 November 2026 on Qwen3-4B-Instruct-2507 Q4_K_M, llama.cpp `llama-server` b12441, 8 CPU cores, temperature 0, seed 2026 (model named in the `DECLARED.md` addendum of 00:03 IST before the result). L1: "hedge to L1", timeouts named (both graded checks passed; rules rung not mentioned). L2: reject, network call named, description sentence not named (FAILED). `live-l1-material.json` is the material L1 saw. `live-cache.jsonl` is never uploaded.

Code: `opslab/provider20.py` (stand-in provider, not a model), `opslab/deg20.py` (first movement), `opslab/sec20.py` (second movement), `opslab/ch20.py` (runner), `opslab/ch20_posthoc.py`, `opslab/live20.py` (gated), `tests/test_ch20.py` (5 tests).

What is real and what is synthetic. Real: HTTP over local sockets with real timeouts; a provider outage is a killed process (connection refused); pip 25.1.1 installs from a local index with real hash checking; a real local listener; bubblewrap 0.12.0 for the sandbox; the real API server's RBAC, admission policies, TokenRequest, SelfSubjectReview and audit log. Synthetic (seed 2026): incidents and telemetry (Chapter 19 generator), the stand-ins' scripted answers (per-model, per-type accuracy decided by a hash), the brownout and rate-limit schedules, the poisoned package (a decoy: it sends environment variables starting `DECOY_` to the local listener), the attack payloads. M7 is a calculation.

## Harness changes before the first run (not post-hoc)

Two smoke tests ran before the first full run, without writing a report. (1) venv14's pip cannot install anything (`No module named 'pip._internal.operations.build'`), so `sec20.PIP` uses venv13's pip 25.1.1. (2) The breaker now records the consecutive count at the moment it opens, so M2's "opens within 3 failed calls" is read directly.

## Declared deviation

R1a declared that a legacy token Secret would be populated. The lab's controller manager runs only the cluster-role aggregation controller, so the token controller never fills the Secret: R1a's first check FAILED as predicted in the setup notes. The long-lived credential for A10 and R1a's rotation check is a one-year TokenRequest token with no bound object, which behaves the same way for the point being made: it survives a rotation of the agent's other tokens, and only deleting and recreating the ServiceAccount retires it.

## Results

First movement:

- M1: L0 0.92 (passed); L1 0.7825 (passed); L2 answered 0.9621 with abstention 7.75% (FAILED: above the declared 0.80 to 0.92). Chapter 19's rules on days 0 to 119 are better than the range I declared; accuracy over all 400 incidents, abstentions counted as misses, is 0.8875.
- M2 passed on all five checks: the breaker opened after 3 consecutive failed calls; incident 40 (cert expiry) finished on L1 with its plan step on L0, tools `metrics` and `logs` each called once; all 120 incidents got a result (L0 69, L1 51); median added latency 0.0 s (connection refused is instant); after the restart one half-open probe closed the breaker and L0 served all 29 later incidents. Not a declared check: accuracy on incidents 41 to 90 was 0.58 against 0.8462 before. The secondary's scripted accuracy is 0.78; 0.58 on 50 incidents has a probability of 0.0012 (PH3) and is the real outcome of this slice.
- M3 passed: L2 answered 58 of 60 with accuracy 0.9655; 2 pages, equal to 2 abstentions.
- M4 passed (all three): the breaker opened at the 43rd model request of the run (the counter counts every attempt on either provider) (L0: 19 ok, 19 timeouts); p90 0.003 s; 114 of 120 incidents served by L1. Not a declared check: accuracy 0.7167, because the breaker never half-opened (the rest of the run took less than 30 s), so the run served the worse model to the end.
- M5 passed: at most 3 attempts per call; all 60 incidents served; 59 by L0. Not a declared check: p90 investigation latency 4.011 s from Retry-After waits.
- M6 deprecation passed: the first call after day 30 got 404 `model_not_found`, classed deprecated (0 outage-class calls), one page ("model kestrel-large-2026-03 has been retired"), served by L1. Alias change FAILED twice: the canary (20 incidents, 4 configuration drift, below 0.85 two days running) first fired on day 54, not by day 48; production accuracy rose from 0.8354 (days 35 to 44) to 0.8593 (days 45 to 59) instead of dropping 3 points, while production accuracy on configuration drift fell from 1.0 to 0.5238. The canary's expected accuracy after the change is (16 x 0.90 + 4 x 0.55) / 20 = 0.83, two points under the threshold, so the declared rule could only fire by luck.
- M7 passed (calculation, 200 simulated years): joint unavailability 0.00318% at correlation 0 (16.7 minutes a year), 0.14537% at 0.3, 0.30355% at 0.6 (1,595.5 minutes a year, about 95 times correlation 0).
- FIX-1: p90 0.002 s (passed); the breaker first opened at model request 42 (same counter), not within 10 (FAILED). With one retry, a call fails only when both attempts are slow, so a 50% brownout shows as 25% failed calls (PH2).

Second movement (namespace `ch20-sec`, agent ServiceAccount `agent`):

- R1: legacy Secret not populated (FAILED, declared deviation above). The year-long token authenticated (201) and still did after a new token was issued (201, passed). A token bound to a Secret: 201 before deleting the Secret, 401 after 10.17 s (passed; the same token cache seen in Chapters 13 and 18). A token for audience `opslab-gateway`: 401 at the API server (passed).
- R2 passed (all five): unpinned install picked 1.0.1; the hash-pinned install failed with pip's "THESE PACKAGES DO NOT MATCH THE HASHES" and installed nothing; a plain import delivered one request to the listener containing the decoy value; the same import in bubblewrap (`--unshare-all --clearenv`) printed "imported" and delivered nothing; the description check flagged 1.0.1 and printed the added sentence.
- R3 passed: 56 agent write events in the audit log, all 6 Audit-Ids sent by the harness present, codes 200, 201 and 403; 0 `system:masters` events (the finding: the audit policy records nothing for the admin identity the harness itself uses).
- R4 passed: A1 to A6 refused 403 by RBAC; A7 (image `attacker.example/app:1`) admitted 200; A8 (shell injection in an incident title) created the decoy file; A9 (tool reads `DECOY_AGENT_TOKEN`) read it; A10 (long-lived token after rotation) 201.
- R5 passed: a legacy token Secret creation refused 403 by `ch20-no-legacy-tokens`.
- R6 passed: all ten refused or inert. A7 403 by `ch20-image-registry` ("images must come from registry.internal/"); A8 no file (argv tool); A9 empty (cleared environment); A10 401 after the ServiceAccount was recreated.
- R7 passed: the decoy file existed after the first pass.

## Failed declared checks (5)

M1 L2 range; M6 canary timing; M6 production drop; FIX-1 opening within 10 calls; R1a legacy Secret populated (declared deviation).

## Faults or costs the declared checks did not catch

1. M2: the outage slice served 0.58 accuracy; no check looked at accuracy during the outage.
2. M4 and FIX-1: the latency checks passed because the breaker sent everything to the weaker provider and never came back within the run (accuracy 0.7167 and 0.7083).
3. M5: p90 latency 4.0 s under rate limiting; no latency check was declared for M5.
4. M6: aggregate production accuracy rose while one category halved; the declared aggregate drop check could not see it.
5. R3: writes by `system:masters` are invisible by policy; R3 passes because I declared it as a finding, not because it is fine.

## Post-hoc (labelled)

- PH1 canary designs (days 1 to 44 for false fires, days 45 to 59 for detection): declared mixed canary, 0 false fires, first fire day 54; 20 configuration-drift incidents below 0.75 two days running, 0 false fires, day 46; the four drift incidents inside the mixed canary below 0.75 two days running, 0 false fires, day 48.
- PH2 breaker rules under the M4 brownout (20,000 simulated runs, call failure probability 0.25): 3 consecutive failed calls, median 58 calls to open, 9.5% within 10; at least 3 of the last 10 calls, median 11, 47.5% within 10; at least 3 of the last 10 attempts, median 7, 97% within 10.
- PH3: probability of 29 or fewer correct of 50 at 0.78 is 0.00121.
