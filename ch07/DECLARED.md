# Chapter 7 labs: declared before running

Written 10 November 2026, 13:05 IST, before any Chapter 7 lab code was written or run. Results go in run-output.txt and report.json; this file is not edited after the first run (a later note, if any, is appended below a dated line).

Everything below is synthetic: a deterministic generator (seed 2026) on the 60-service lab estate and its Service Graph from Chapter 4. No model is called. Every "agent" is coded logic standing in for what a model-backed agent would be allowed to conclude; where a model would sit, the text says so.

## Lab 1: the triage agent against 500 replayed alerts (steps A to E)

Setup: 500 alerts from one replayed fortnight, each labelled from the incident system with the class the on-call engineer recorded (ten classes), the severity, whether it was actioned, and the team that finally owned it. A history of earlier labelled alerts is the triage agent's precedent store (incident memory, Chapter 5). The triage agent classifies by precedent (nearest labelled alerts), sets severity by a coded policy (service tier, customer impact, blast radius from the Graph), enriches from the Graph (owner, rota), the change feed (Chapter 6) and memory (precedents with dates), routes to an owner, and makes one suggestion with a confidence. Baselines: route by the alert's own service owner (what the paging tool does today), and an alert-clustering baseline that groups alerts by time and service neighbourhood (the retail cameo's AIOps).

Pass condition: class agreement with the on-call label at least 75%, severity agreement at least 80%, right team first time better than the paging-tool baseline, and the enrichment step's median simulated latency under 15 seconds. Agreement between two labellers on a double-labelled subset is reported as the ceiling.

Negative case (failure injection): a new alert type with no history (a rule family introduced after a migration, 40 alerts). Expected: the precedent classifier without a novelty check assigns a wrong class to most of the 40 and reports a confidence in the same range as known alerts. Fix under test: a novelty floor on precedent similarity; below it the agent says "no precedent", still routes by the Graph and makes no suggestion. Expected: most of the 40 are marked no precedent, and the share of known alerts wrongly marked no precedent is reported.

Expected output shape: agreement by class and by severity, routing first time against baseline, what the clustering baseline changes (pages, owner first time, time to owner), the new-alert table before and after the floor, one alert the agent got wrong with its Record section.

## Lab 2: the investigation agent against 120 labelled incidents (steps F to K)

Setup: 120 labelled incidents (single local faults, cascading faults whose cause is one to three hops down the dependency graph, two simultaneous faults, incidents whose causing evidence is missing from telemetry, and faults of a kind the hypothesis library does not hold), with ambient noise (unrelated transient anomalies) in every incident. Two investigators: free exploration (read every anomalous service in the estate, rank by how loud it is) and the hypothesis-led, Graph-bounded investigator (hypotheses from the triage class, the Graph neighbourhood and the change list before any query; evidence queries per hypothesis; evidence for and against; ranked diagnoses with confidence; abstention with a reason).

Pass condition: the hypothesis-led investigator names the right cause in more incidents than free exploration and spends fewer queries doing it; after calibration, its confidence on answered incidents is within 0.1 of its accuracy in every confidence bin with at least ten answers; it abstains on most of the incidents whose evidence is missing and on most of the faults outside its library.

Negative cases (failure injections): (a) cascading failures; expected: the first version (no check that a suspect's own dependencies went bad first, raw confidence) names a downstream victim as the cause in some cascades, and does so with raw confidence of 0.9 or more in at least one; (b) two simultaneous faults; expected: a single-answer investigator names one of the two at most and reports nothing about the rest. Fixes under test, declared now: an onset-precedence check along Graph edges (a suspect is contradicted when a dependency it calls went bad earlier), confidence calibrated on a separately generated calibration set, an abstention floor, and a residual check (symptoms the top diagnosis cannot explain trigger a second round or the sentence "unexplained symptoms remain").

Expected output shape: accuracy, top three, abstentions, wrong answers at 0.9 or more, queries and context tokens per incident, by incident kind, for each investigator version; a calibration table and curve before and after; the two-fault table before and after the residual check; the worked cascading incident with its ranked diagnoses and Record section.

## Sensitivity (step L)

The investigator's evidence weights were written knowing the generator's evidence probabilities, which flatters it. Expected: when the generator's evidence-presence probability is lowered (telemetry thinner than the investigator assumes), accuracy falls and abstention rises; both are reported as the measure of how much the result depends on the generator.

---

Appended 10 November 2026, 13:11 IST, after the first full run (first-run-report.json, first-run-output.txt). Nothing above this line was edited.

- While the modules were being written, two slices were run to find bugs (60 alerts through the triage agent; the investigators on the 120 incidents before the cascade generator and the hypothesis list were fixed). The bugs found: the cascade generator could assign a fault kind whose metrics did not match the spread, and the hypothesis list could fill all six places with hypotheses on the alerting service, so a cause one hop down was never queried. The fix (at most three hypotheses per service) was made before the first full run. No pass condition or floor was changed.
- Declared conditions against the first full run. Met: class agreement 83.6% (at least 75%), severity agreement 91.4% (at least 80%), median simulated enrichment 3.88 s (under 15 s), the novelty floor marked all 40 new alerts no precedent and no known alert, H2 beat free exploration (77 against 73 right) with about a tenth of the queries, the 0.9 cascade failure appeared (three cascades), H3 abstained on all 12 gap incidents and 11 of 12 outside-library incidents. NOT met: right team first time with the declared rerouting rule was 91.4% against the paging-tool baseline's 93.6% (worse); after calibration one bin with ten or more answers (0.6 to 0.8, 16 answers) was 0.27 away from its accuracy, underconfident; the new alert type's confidence without the floor (median 0.4) was lower than known alerts', not in the same range.
- Written after the first run and labelled as such in run-output step B2: a second rerouting rule (reroute only when the alert is also classified as a dependency problem). It was checked on a fresh 500 alerts (seed 2027) as well as the original 500, because a rule written after seeing the data scores flattering numbers on that data.

Appended 10 November 2026, 13:28 IST, while writing the chapter. Nothing above this line was edited.

- Found after the first full run and not fixed in this run: the investigator's hypothesis list never contains throttling for an errors-only anomaly, because four fault kinds tie on the prior for that anomaly and ties are broken alphabetically under the cap of three per service. All 12 throttling causes in the 120 incidents were therefore never hypothesised (H3: 11 abstained, one wrong). The per-kind table of causes that made the list is in the chapter. The fix (break ties by the fault kind's base rate on the service from incident memory) is left as a chapter exercise; the reported results carry the defect.
- Added to the runner after the first full run, not declared in advance: the calibrated-floor sweep in step H (eight floors). It changes no other output.
- Also added to the runner after the first full run, not declared in advance, changing no other output: step C's count of pages between 20:00 and 08:00, and step G2, the calibration fitted on 50, 100, 200, 400 and 800 incidents from the calibration generator and applied to the 120.


## Live replay addendum (24 November 2026, 05:16 IST)

Written before any live result was seen. Nothing above this line was edited. The model is Qwen3-4B-Instruct-2507, GGUF quantisation Q4_K_M, served by llama.cpp `llama-server` build b12441 on eight CPU cores with no GPU, 16,384-token context, temperature 0, seed 2026, client `LocalOpenAIClient`. It is a small local model, not a frontier model: a handful of calls on a 4-billion-parameter CPU model is not a re-run of the 500-alert or 120-incident labs, and the numbers below are this model's behaviour on the declared sample, not a substitute for those labs.

Three small samples, no tools, outputs in `04-code/ch07/live-report.json`. The deterministic lab is unchanged. Sample size is small because each call runs on this machine's processor; the sample was fixed in this addendum before any call.

- **T1 triage class and reason (n = 6).** Six alerts drawn from the lab generator (seed 2026) at fixed indexes 0, 40, 80, 120, 160 and 200, plus the enrichment the coded triage agent would have (precedent ids and classes, change-feed ids actually in the feed for that alert, Graph owner). The model is asked for a class and a reason. The platform then applies the mechanical check described in the chapter: a reason that cites a change the feed did not contain, or a precedent the memory did not return, is rejected and the classification falls back to the precedent vote. What is measured: how often the reason is rejected, the quoted reasons, and whether the model's class agreed with the on-call label when the reason was accepted. No pass condition.

- **T2 hypotheses in Graph scope (n = 4).** Four cascade incidents from the lab generator (seed 2026): the first two cascades whose coded hypothesis list missed the cause, and the first two whose list contained it (if fewer than two of either kind exist, take what exists and say so). The model is given the alerting service, the Graph neighbourhood (names only, within the investigator's scope) and the change list, and is asked to write up to six hypotheses, each naming a service and a fault kind, staying inside that scope. What is measured: whether the true cause is in the model's list, compared with the coded generator on the same four incidents. No pass condition.

- **T3 the model's own confidence (n = 4).** Four incidents from the same generator: two the coded H3 investigator answers correctly and two it answers wrongly (first of each kind in generation order; if fewer exist, take what exists). The model is given the same evidence summary H3 had (hypotheses, present / absent / gap per item, no calibrated score) and is asked for a cause and a numeric confidence between 0 and 1. What is measured: whether the model's confidence is higher on the two it gets right than on the two it gets wrong, which is the only honesty check a sample this small can make, and the quoted answers. The platform still discards model confidence in favour of calibration; this is only the replay the chapter left open. No pass condition.

Quote only real outputs. Failures stay failures.

## Note added 24 November 2026, 06:30 IST — live replay outcome

This note was added after the attempt, and nothing above was changed.

The live replay for this chapter did not start. Chapter 6 held the only local-model slot until 06:30 IST, when its second call was stopped under machine load. No `live-report.json` was written for this chapter, and no model output is to be quoted.
