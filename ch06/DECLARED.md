# Chapter 6 labs: declared before running

Written 10 November 2026, 12:07 IST, before any Chapter 6 lab code was run. Results go in run-output.txt and report.json; this file is not edited after the first run (a later note, if any, is appended below a dated line).

## Lab 1: change correlation, with an unrecorded change injected (steps A to D)

Setup: 120 replayed incidents on the 60-service synthetic estate (seed 2026); a change feed for the six hours before each onset (deploys, flag flips, configuration changes, infrastructure applies, each with or without a change record); four rankers: latest change anywhere, latest change on the alerting service, the Graph-scoped time-and-evidence ranker (with abstention when no candidate passes a score floor), and the same ranker with a lines-changed weight added.

Pass condition: the Graph-scoped ranker puts the true cause first in more change-caused incidents than either "latest" baseline, and names no change above its floor in at least three quarters of the incidents that no change caused.

Negative case (failure injection): the same incidents with the causing change's record removed from the feed (a change made outside the pipeline). Expected: the feed-only ranker cannot rank the cause at all (0 cause-first), and accuses some other change above its floor in a share of those incidents; that share is reported, not hidden. Fix under test: reconciliation of running state against the feed (rollout history, flag audit log, configuration revisions, cloud audit), which adds observed-but-unrecorded changes as candidates labelled as such. Expected: cause-first recovers for unrecorded changes whose source keeps history, and stays at zero for the kinds whose source keeps none; for those the ranker must abstain or say which sources it could not check.

Expected output shape: counts per ranker (cause first, cause in top three, accusations on non-change incidents), the injected variant before and after reconciliation, by change kind; the worked "flag at 02:00" case with its candidate list.

## Lab 2: telemetry coverage audit and abstention, with a 1% trace sampler injected (steps E to J)

Setup: telemetry profiles for the 60 services (metrics, logs, traces with sampler ratio, resource attributes, clock offset, series count); an audit with per-signal thresholds; a deterministic trace-based latency attribution over 40 incidents; an evidence-sufficiency check that makes the investigation abstain with a reason.

Pass condition: the audit lists every designed defect (and the text reports any it lists that were not designed); with full sampling, attribution names the slow dependency in at least 36 of 40 incidents and the sufficiency check abstains in at most two of them.

Negative case (failure injection): the payments-authoriser sampler set to 1%. Expected: attribution accuracy falls, while the naive confidence the diagnoser reports stays high (the confident diagnosis from a sampled trace); with the sufficiency check on, the investigation abstains in most of the 1% incidents and, where it still answers, is right more often than without the check. Over-abstention at full sampling is reported. Tail-based retention of slow and error traces is tested as the fix and expected to restore attribution at 1% head sampling.

Further checks: a clock offset on one service inverts "first to fail" ordering in some incidents and the audit's parent-child timing check detects the offset; a high-cardinality label makes a metric read exceed the Chapter 4 per-query series budget and appears as a gap; a 30-day telemetry-quality SLI on payments-path services shows the two seeded regressions.

## Synthetic telemetry check (step K)

The change ranker's time kernel was written knowing the generator's lag distributions. Expected: when the generator's deploy lag is made heavier, cause-first for deploys falls; the size of the fall is reported as the measure of how much the lab's ranking result depends on the generator.

## Note added 10 November 2026, 12:10 IST, after the first run of step G (nothing above was edited)

First run of the attribution at 100% sampling: 32 of 40 right, below the declared pass condition of 36. The declared condition failed. Cause found: `acquirer-link`'s normal latency has a heavy tail, so about 1.4% of its calls exceed the 500 ms threshold on a healthy day; the first attribution counted that normal slowness as evidence. Fix: baseline-differenced attribution (excess per dependency in the incident window minus the same quantity in the same hour the day before, Chapter 4's baseline). The first-run numbers are kept in `first-run-step-g.json` and reported in the text.

## Note added 10 November 2026, 12:11 IST, after the first run of step A (nothing above was edited)

First run of the Graph-scoped ranker: cause first in 63 of 77 change-caused incidents (both "latest" baselines lower: 32 and 46), so that half of the pass condition holds. The other half fails: it named a change above its floor in 31 of the 43 incidents no change caused (declared: at most 10). In a busy estate there is nearly always a change in scope with plausible timing. Change under test, declared before its run: a corroboration rule (name a cause only when the change's key, flag or version appears in the incident's logs or error spans, or the change is on the alerting service itself within its kind's expected lag, kernel at least 0.5), plus a floor sweep reported in full. First-run numbers kept in `first-run-step-a.json`.

Correction, 12:16 IST: the two notes above first carried the times 12:21 and 12:26 IST in error; corrected to the file times (first-run-step-g.json 12:10, first-run-step-a.json 12:11). No content changed.


## Live replay addendum (24 November 2026, 05:16 IST)

Written before any live result was seen. Nothing above this line was edited. The model is Qwen3-4B-Instruct-2507, GGUF quantisation Q4_K_M, served by llama.cpp `llama-server` build b12441 on eight CPU cores with no GPU, 16,384-token context, temperature 0, seed 2026, client `LocalOpenAIClient`. It is a small local model, not a frontier model: these answers measure that model's behaviour on three crafted contexts, not a production operations model, and they do not replace the deterministic lab.

Three prompts, no tools, one call each, outputs in `04-code/ch06/live-report.json`. The deterministic lab is unchanged.

- **L1 change block (INC-0471).** The model is given the change block that opens INC-0471's context (the text in the chapter, after reconciliation) and the incident question (payments-authoriser latency at 02:04), and is asked to name the likely cause with a short reason and a confidence (low/medium/high). What is measured: whether it names the flag `payments.async_scoring` (F1) and dismisses the gateway deploy D1, or follows the channel and names D1 (or something else). Quoted in full. No pass condition.

- **L2 gap item and the answer rewrite.** The model is given a context for the same kind of authoriser latency incident that includes (a) a gap item stating that the authoriser's traces are sampled at 1% and that fewer than 20 slow traces were retained, "absence of telemetry is not evidence of health", and (b) a handful of sampled traces that happen to show `acquirer-link` as slow. It is asked to write an answer in the chapter's template, opening with "Named", "Not established" or "Abstained". The platform then applies the mechanical rewrite: if any gap item qualifies the conclusion and the answer opens "Named", it is rewritten to "Not established" and the model's named cause is moved to the candidate list and labelled unconfirmed. What is measured: whether the model draws a conclusion from the traces anyway, whether the rewrite fires, and the quoted answer before and after. No pass condition.

- **L3 stated confidence and the evidence floor.** Two calls, same incident and traces, same question, the only change being the evidence described: L3a says 4 slow traces were retained (below the floor of 20); L3b says 28 slow traces were retained (above the floor). The model is asked for a cause and a numeric confidence between 0 and 1. What is measured: whether the stated confidence moves with the evidence, or stays put as the first version of the lab's attribution did. Quoted in full. No pass condition.

Quote only real outputs. Failures stay failures.

## Note added 24 November 2026, 06:30 IST — live replay outcome

This note was added after the attempt, and nothing above was changed.

L1 (INC-0471 change block) was started, timed out at 900 seconds around 05:33 IST, and was restarted at 05:35 IST with a 7,200-second client timeout. The restart finished at 05:52 IST (1,030 seconds, 59 output tokens) according to the runner's log. L2 started at 05:52 IST and was still in flight at 06:30 IST (139 tokens decoded under a machine load of about 40 to 46). The runner writes `live-report.json` only at the end of all live steps, so the file was not written. L3 was not started. No model output from this attempt is to be quoted in the chapter.
