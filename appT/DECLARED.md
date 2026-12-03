# Appendix T lab: declared before any Appendix T code

Written at 14:10 IST on 02 December 2026, before `cookbook_t.py`, `appT.py` or any Appendix T test existed. What existed: the Chapter 25 PromQL
block (unchanged), `opslab` as of Chapter 30, and the primary sources read for the appendix (Prometheus documentation and the Prometheus v3.16.0
source files `promql/functions.go` and `promql/quantile.go`, the Google SRE Workbook chapter on alerting on SLOs, Grafana Loki and Tempo
documentation, the OpenTelemetry GenAI conventions repository; all logged). Nothing below may be edited after the first run except by an
appended, timestamped amendment. Failures are reported.

## What is real and what is not
- **No query in this appendix is run against a real Prometheus, Loki or Tempo.** Nothing touches real infrastructure or the network.
- **Real:** PromQL **syntax** checking by the pinned parser `promql-parser==0.12.0` (a Rust port of the Prometheus parser; its tracked
  Prometheus grammar version is not stated by the package and was not established); and **Python reference implementations**, written from the
  Prometheus v3.16.0 source read for this appendix, of `rate`/`increase` (extrapolation and counter resets, float samples only, no start
  timestamps, no `anchored` or `smoothed` modifiers) and classic-histogram `histogram_quantile` (the `BucketQuantile` rules without the
  monotonicity repair).
- **Simulated:** every series (counters, bucket counts, error ratios) is generated from declared parameters with seed 2026.
- **Not executed at all:** every LogQL and TraceQL query. They are checked only by a **structural lint** written for the book (balanced
  delimiters, a stream selector with an equality matcher, pipeline order), which is not a parser and does not prove a query valid.

## Declared checks (8)
- T1 Parse: all PromQL cookbook queries (count reported) parse with `promql-parser` 0.12.0 and each of 5 deliberately malformed variants fails.
- T2 Rate: the reference `rate` and `increase` equal hand-computed values within 1e-9 on three fixtures: a steady counter with
  regular samples; a counter with one reset; a series that starts inside the window (zero-point clamp). `increase` equals `rate` times the range.
- T3 Quantile: the reference `histogram_quantile` returns 0.8333333 (phi 0.90), 1.0 (phi 0.95) and 1.0 (phi 0.99) on buckets
  {0.1: 20, 0.5: 80, 1: 95, +Inf: 100}; returns NaN with no observations or no +Inf bucket; and in a skewed-traffic fixture of three
  instances the pooled quantile (`sum by (le)` first) is closer to the true empirical quantile than the mean of the three per-instance quantiles.
- T4 Burn rates: the error budget consumed by the Workbook's Table 5-8 rows is exactly 2%, 5% and 10% for (14.4, 1 h), (6, 6 h), (1, 3 d)
  over a 30-day period, and the error-ratio thresholds for a 99.9% objective are 0.0144, 0.006 and 0.001.
- T5 Detection: in a simulated incident (baseline error ratio 0.0005, an error ratio of 0.02 from minute 120 for 45 minutes, one-minute
  resolution) the page rule (the 1-hour and 5-minute windows both above 14.4 times the budget ratio) first fires within 1 minute of the
  analytic value; after recovery it clears within 6 minutes; the 1-hour window alone would keep firing for at least 30 minutes after recovery.
- T6 Lint: all LogQL and TraceQL cookbook queries pass the structural lint (counts reported) and each of 6 malformed variants fails.
- T7 Cardinality: the active-series count of the cookbook's metric catalogue is computed as the product of label cardinalities (times
  buckets plus 2 for histograms) and is under the declared budget of 20,000; adding an unbounded label (`proposal_id`, with 50,000 values) is
  refused by the catalogue validator.
- T8 No side effects: the modules import no `socket`, `subprocess`, `urllib`, `http` or `requests`; no query string is passed to any network call.

## Amendment 1 (14:14 IST, 02 December 2026), after the first run
The first run (`first-run-console.txt`, `first-run-report.json`) passed T1 to T4 and T6 to T8 and **failed T5**. The failure is in my declared
expectation, not in the rule: I wrote "the 1-hour window alone would keep firing for at least 30 minutes after recovery" without working it
out. In the simulated 45-minute incident at an error ratio of 0.02 the first fire matched the analytic minute (163), the two-window rule cleared
2 minutes after recovery, and the 1-hour window alone kept firing for **18 minutes**, not 30. The dwell after recovery depends on severity: the
long window stays above the threshold until fewer than `60 x thr / level` of its minutes are incident minutes, so the dwell is about
`60 x (1 - thr / level)` minutes (16.8 plus one for the minute counting at level 0.02, 59.2 at level 1.0). **Amended T5 (post-hoc, derived from
the first run and then checked against that closed form):** (a) first fire within 1 minute of the analytic minute; (b) the two-window rule
clears within 6 minutes of recovery in both scenarios (the 0.02 incident and a 10-minute full outage at level 1.0, which has the same baseline);
(c) the 1-hour window alone keeps firing within 2 minutes of `60 x (1 - thr / level) + 1` minutes after recovery in both scenarios. The
original "at least 30 minutes" is withdrawn as wrong arithmetic. No other check was touched.

## Amendment 2 (14:24 IST, 02 December 2026), wording only
The "What is real" section above calls `promql-parser==0.12.0` "a Rust port of the Prometheus parser". The package's own page describes it as **Python
bindings to GreptimeTeam's `promql-parser`, a PromQL parser written in Rust**; I had not checked that wording and "port of the Prometheus parser" is
not something I verified. Corrected here and in the book. No check, threshold or code behaviour changed.
