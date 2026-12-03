"""Appendix T: the PromQL, LogQL and TraceQL cookbook as data, with reference implementations and a lint.

Declared in 04-code/appT/DECLARED.md. NO query here is run against Prometheus, Loki or Tempo, and nothing touches the network.
Real: PromQL *syntax* is checked by the pinned parser promql-parser 0.12.0 (Python bindings to a PromQL parser written in Rust; tests); `ref_rate` and `ref_quantile` are Python
re-implementations written from the Prometheus v3.16.0 source (`promql/functions.go`, `extrapolatedRate`; `promql/quantile.go`,
`BucketQuantile`), float samples only, no start timestamps, no `anchored`/`smoothed`, no monotonicity repair. LogQL and TraceQL get a
structural lint (balanced delimiters, a selector, pipeline order) that is NOT a parser. Python 3.13 standard library plus PyYAML.
"""
from __future__ import annotations

import math
import random
import re
from dataclasses import dataclass

import yaml

# ----------------------------------------------------------------------------------------------------------- the cookbook
@dataclass(frozen=True)
class Q:
    id: str
    lang: str          # promql | logql | traceql
    title: str
    question: str      # the question it answers
    query: str
    assumes: str       # metric/log/span names it assumes; labelled in the book as "assumed" unless it is a documented name


PROMQL = [
    Q("P01", "promql", "Proposal outcome mix", "What share of each principal's Proposals does the Approval Desk approve?",
      'sum by (principal) (rate(kestrel_proposals_total{outcome="approved"}[15m])) / sum by (principal) (rate(kestrel_proposals_total[15m]))',
      "kestrel_proposals_total{principal,outcome,tier}: proposed, Kestrel-specific"),
    Q("P02", "promql", "Approval Desk wait, p95", "How long do Proposals wait for a person?",
      "histogram_quantile(0.95, sum by (le, queue) (rate(kestrel_desk_wait_seconds_bucket[15m])))",
      "kestrel_desk_wait_seconds histogram{queue}: proposed"),
    Q("P03", "promql", "Desk utilisation", "Is the desk running above the 0.8 line?",
      "sum(rate(kestrel_desk_review_seconds_sum[1h])) / sum(kestrel_desk_reviewers_on_shift)",
      "kestrel_desk_review_seconds_sum counter, kestrel_desk_reviewers_on_shift gauge: proposed"),
    Q("P04", "promql", "Propose-path error ratio", "What fraction of gateway requests failed?",
      'sum(rate(kestrel_gateway_requests_total{code=~"5.."}[5m])) / sum(rate(kestrel_gateway_requests_total[5m]))',
      "kestrel_gateway_requests_total{code}: proposed"),
    Q("P05", "promql", "Burn rate over one hour", "How many times faster than sustainable is the budget being spent?",
      '(sum(rate(kestrel_gateway_requests_total{code=~"5.."}[1h])) / sum(rate(kestrel_gateway_requests_total[1h]))) / (1 - 0.999)',
      "as P04; objective 99.9% (the SRE Workbook's example parameters)"),
    Q("P06", "promql", "Never-list refusals", "Which agents keep reaching for something on the never-list?",
      "topk(5, sum by (principal, action) (increase(kestrel_never_refusals_total[1d])))",
      "kestrel_never_refusals_total{principal,action}: proposed"),
    Q("P07", "promql", "Anchor age", "Is the Action Record head older than its hourly anchor?",
      "time() - max by (store) (kestrel_record_anchor_timestamp_seconds) > 3600",
      "kestrel_record_anchor_timestamp_seconds{store}: proposed"),
    Q("P08", "promql", "Silence is an alert", "Has the Context Builder stopped reporting?",
      'absent(up{job="kestrel-context-builder"} == 1)', "up{job}: Prometheus's own scrape metric (documented)"),
    Q("P09", "promql", "Tier-4 after the budget is spent", "Did anything act at tier 4 while the platform budget was exhausted? (should be empty)",
      'sum(increase(kestrel_actions_total{tier="4"}[1h])) and on() (kestrel_error_budget_remaining_ratio <= 0)',
      "kestrel_actions_total{tier}, kestrel_error_budget_remaining_ratio: proposed"),
    Q("P10", "promql", "Sentinel pass ratio", "What share of sentinels did the judge let through in the last day?",
      'sum(increase(kestrel_sentinel_passed_total{checker="judge-a"}[1d])) / sum(increase(kestrel_sentinel_total{checker="judge-a"}[1d]))',
      "kestrel_sentinel_total, kestrel_sentinel_passed_total{checker}: proposed"),
    Q("P11", "promql", "Input tokens per model", "How many input tokens per second is each model consuming?",
      "sum by (gen_ai_request_model) (rate(gen_ai_client_inference_usage_input_tokens_total[5m]))",
      "OTel name gen_ai.client.inference.usage.input_tokens after the Prometheus default translation (dots to underscores, _total); check /metrics"),
    Q("P12", "promql", "Inference duration, p99", "How slow is the 99th percentile of model calls?",
      "histogram_quantile(0.99, sum by (le, gen_ai_request_model) (rate(gen_ai_client_inference_duration_seconds_bucket[5m])))",
      "OTel gen_ai.client.inference.duration (unit s) after translation; check /metrics"),
    Q("P13", "promql", "Time to first token (Chapter 25)", "Is the inference pool saturating?",
      "histogram_quantile(0.99, sum by (le, model_name) (rate(vllm:time_to_first_token_seconds_bucket[5m])))",
      "vLLM metric name as quoted in Chapter 25; names change between versions"),
    Q("P14", "promql", "Disk full in a day", "Will the Record store fill within 24 hours at the current trend?",
      "predict_linear(kestrel_record_store_bytes[6h], 24 * 3600) > kestrel_record_store_capacity_bytes",
      "kestrel_record_store_bytes, kestrel_record_store_capacity_bytes: proposed"),
    Q("P15", "promql", "Week on week", "Is today's Proposal volume unusual compared with last week?",
      "sum(rate(kestrel_proposals_total[1h])) / sum(rate(kestrel_proposals_total[1h] offset 1w))", "kestrel_proposals_total: proposed"),
    Q("P16", "promql", "Series per metric", "Which Kestrel metrics are the most expensive to keep?",
      'topk(10, count by (__name__) ({__name__=~"kestrel_.+"}))', "administrative query; expensive on a large server"),
]

LOGQL = [
    Q("L01", "logql", "Refusals in the gateway", "Show me what was refused.", '{app="gateway"} |= "refused"', "stream label app; log text contains the word refused: assumed"),
    Q("L02", "logql", "Refusals by principal", "Who is being refused, per five minutes?",
      'sum by (principal) (count_over_time({app="gateway"} | logfmt | outcome="refused" [5m]))', "gateway logs in logfmt with principal and outcome: assumed"),
    Q("L03", "logql", "Tier-4 rate in the Record", "How fast are tier-4 steps being recorded?",
      'sum(rate({app="action-record"} | json | tier="4" [1m]))', "Record writer logs JSON with a tier field: assumed"),
    Q("L04", "logql", "Desk wait quantile from logs", "What is the p95 wait if there is no histogram?",
      'quantile_over_time(0.95, {app="approval-desk"} | logfmt | unwrap wait_seconds [15m]) by (queue)', "desk logs logfmt with wait_seconds: assumed"),
    Q("L05", "logql", "Matrix engine refusals by action", "Which actions does the engine refuse?",
      'sum by (action) (rate({app="matrix-engine"} | json | decision="refused" [5m]))', "engine logs JSON with decision and action: assumed"),
    Q("L06", "logql", "Slow checker calls", "Which checker calls took longer than ten seconds?",
      '{app="judge"} |= "grade_proposal" | logfmt | duration > 10s', "judge logs logfmt with duration: assumed"),
]

TRACEQL = [
    Q("Q01", "traceql", "Errors at the gateway", "Find traces with an error at the gateway.", '{ resource.service.name = "gateway" && status = error }', "service.name resource attribute: assumed"),
    Q("Q02", "traceql", "Slow tool executions", "Find tool calls slower than two seconds.", '{ span.gen_ai.operation.name = "execute_tool" && span:duration > 2s }', "OTel GenAI operation name execute_tool"),
    Q("Q03", "traceql", "Failed tools under the remediator", "Did any failed tool call happen below the remediator agent?",
      '{ span.gen_ai.agent.name = "remediator" } >> { span.gen_ai.operation.name = "execute_tool" && status = error }', "gen_ai.agent.name span attribute: from the conventions' agent attributes"),
    Q("Q04", "traceql", "Error rate by service", "Which service produces the errors?", "{ status = error } | rate() by (resource.service.name)", "TraceQL metrics must be enabled on the Tempo database (documented)"),
    Q("Q05", "traceql", "Chat latency by model", "p95 of model-call latency per model.",
      '{ span.gen_ai.operation.name = "chat" } | quantile_over_time(span:duration, .95) by (span.gen_ai.request.model)', "TraceQL metrics enabled on Tempo (documented); gen_ai.request.model attribute"),
    Q("Q06", "traceql", "Error percentage", "What percentage of spans are errors?", "100 * ({ status = error } | rate()) / ({ } | rate())", "from the TraceQL metrics documentation's own example form"),
]

MALFORMED_PROMQL = ["sum(rate(x[5m])", "rate(x[5m)", "sum by (a (x)", "histogram_quantile(0.9 x)", "x +", "foo{a=}"]
MALFORMED_LANG = ['{app="gateway" |= "x"', "{} |= \"x\"", 'sum(rate({app="a"} | json | tier="4"))', 'quantile_over_time(0.95, {app="a"} | logfmt | unwrap wait [5m]', 
                  '{ status = error ', '{ span.a = "x" } | rate() by (']


# ----------------------------------------------------------------------------------------------------------- the lint (NOT a parser)
LOG_RANGE_FNS = ("rate", "count_over_time", "bytes_rate", "bytes_over_time", "absent_over_time")
UNWRAP_FNS = ("sum_over_time", "avg_over_time", "max_over_time", "min_over_time", "quantile_over_time", "stddev_over_time", "stdvar_over_time", "first_over_time", "last_over_time", "rate_counter")


def _balanced(q: str) -> bool:
    stack = []; pairs = {")": "(", "}": "{", "]": "["}; in_str = None; i = 0
    while i < len(q):
        ch = q[i]
        if in_str:
            if ch == "\\" and in_str == '"': i += 1
            elif ch == in_str: in_str = None
        elif ch in "\"`": in_str = ch
        elif ch in "({[": stack.append(ch)
        elif ch in ")}]":
            if not stack or stack.pop() != pairs[ch]: return False
        i += 1
    return not stack and in_str is None


def lint_logql(q: str) -> list[str]:
    errs = []
    if not _balanced(q): return ["unbalanced delimiters or quotes"]
    m = re.search(r"\{([^{}]*)\}", q)
    if not m or not re.search(r'\w+\s*(=|=~|!=|!~)\s*"', m.group(1)): errs.append("no log stream selector with a matcher")
    is_metric = re.match(r"\s*(sum|avg|min|max|count|topk|bottomk|rate|count_over_time|bytes_rate|bytes_over_time|absent_over_time|quantile_over_time|sum_over_time|avg_over_time|max_over_time|min_over_time)\b", q) is not None
    if is_metric and not re.search(r"\[\d+[smhdw]\]", q): errs.append("metric query without a range [duration]")
    if "unwrap" in q:
        if not re.search(r"\b(" + "|".join(UNWRAP_FNS) + r")\s*\(", q): errs.append("unwrap outside an unwrapped-range function")
        after = q.split("unwrap", 1)[1]
        if re.search(r"\|\s*(json|logfmt|line_format|label_format|regexp|pattern)\b", after): errs.append("a parser or formatter after unwrap")
    stream_labels = set(re.findall(r"(\w+)\s*(?:=|=~|!=|!~)", m.group(1))) if m else set()
    rest = q[m.end():] if m else q
    parsed = False
    for st in re.findall(r"\|\s*([a-z_]+)(?=\s|$|\[)|\|\s*(\w+)\s*(?:=|!=|>|<|>=|<=|=~)", rest):
        pass
    for part in re.split(r"(?<!\|)\|(?!\|)", re.sub(r"\[[^\]]*\]\)*.*$", "", rest, flags=re.S)):
        p = part.strip()
        if not p: continue
        if re.match(r"(json|logfmt|regexp|pattern|unpack)\b", p): parsed = True; continue
        lm = re.match(r"(\w+)\s*(=|!=|>=|<=|>|<|=~)\s*\S+", p)
        if lm and lm.group(1) not in stream_labels and not parsed and not p.startswith(("unwrap", "line_format", "label_format", "decolorize", "drop", "keep")):
            errs.append(f"label filter on {lm.group(1)} before any parser")
    return errs


def lint_traceql(q: str) -> list[str]:
    if not _balanced(q): return ["unbalanced delimiters or quotes"]
    errs = []
    if "{" not in q: errs.append("no span selector")
    if re.search(r"by\s*\(\s*\)", q): errs.append("empty by()")
    return errs


def lint(q: Q) -> list[str]:
    return {"logql": lint_logql, "traceql": lint_traceql}.get(q.lang, lambda s: [])(q.query)


# ----------------------------------------------------------------------------------------------------------- reference rate (v3.16.0)
def ref_rate(samples: list[tuple[float, float]], range_start: float, range_end: float, is_counter: bool = True, is_rate: bool = True) -> float | None:
    """samples: (t seconds, value), already restricted to (range_start, range_end]. Returns rate (is_rate) or increase, or None."""
    if len(samples) < 2: return None
    first_t, last_t = samples[0][0], samples[-1][0]
    result = samples[-1][1] - samples[0][1]
    if is_counter:
        for i in range(1, len(samples)):
            if samples[i][1] < samples[i - 1][1]: result += samples[i - 1][1]
    dur_start = first_t - range_start; dur_end = range_end - last_t
    sampled = last_t - first_t; n1 = len(samples) - 1
    avg = sampled / n1; thresh = avg * 1.1
    if dur_start >= thresh: dur_start = avg / 2
    if is_counter:
        dur_zero = dur_start
        if result > 0 and samples[0][1] >= 0: dur_zero = sampled * (samples[0][1] / result)
        if dur_zero < dur_start: dur_start = dur_zero
    if dur_end >= thresh: dur_end = avg / 2
    factor = (sampled + dur_start + dur_end) / sampled if sampled != 0 else 1.0
    result *= factor
    return result / (range_end - range_start) if is_rate else result


def ref_quantile(q: float, buckets: list[tuple[float, float]]) -> float:
    """Classic histogram: buckets are (upper bound, cumulative count), last is +Inf. No monotonicity repair."""
    if math.isnan(q): return math.nan
    if q < 0: return -math.inf
    if q > 1: return math.inf
    if not buckets: return math.nan
    b = sorted(buckets)
    if not math.isinf(b[-1][0]): return math.nan
    if len(b) < 2: return math.nan
    obs = b[-1][1]
    if obs == 0: return math.nan
    rank = q * obs
    idx = next((i for i in range(len(b) - 1) if b[i][1] >= rank), len(b) - 1)
    if idx == len(b) - 1: return b[-2][0]
    if idx == 0 and b[0][0] <= 0: return b[0][0]
    start, end, count = 0.0, b[idx][0], b[idx][1]
    if idx > 0: start = b[idx - 1][0]; count -= b[idx - 1][1]; rank -= b[idx - 1][1]
    return start + (end - start) * (rank / count)


# ----------------------------------------------------------------------------------------------------------- burn rates (Workbook Table 5-8)
def budget_consumed(burn: float, window_h: float, period_days: float = 30) -> float:
    return burn * window_h / (period_days * 24)


def threshold_ratio(burn: float, objective: float) -> float:
    return burn * (1 - objective)


WORKBOOK_ROWS = [("page", 14.4, 1, 5 / 60), ("page", 6, 6, 0.5), ("ticket", 1, 72, 6)]      # severity, burn, long window h, short window h


def simulate_incident(base: float, level: float, start: int, length: int, horizon: int, objective: float = 0.999, burn: float = 14.4,
                      long_min: int = 60, short_min: int = 5) -> dict:
    """One-minute resolution error ratios (constant traffic). e[m] is the ratio of minute m (interval (m-1, m]). The rule fires at m when the
    mean of the last `long_min` minutes and the mean of the last `short_min` minutes are both above burn*(1-objective)."""
    thr = threshold_ratio(burn, objective)
    e = [0.0] + [level if start < m <= start + length else base for m in range(1, horizon + 1)]
    def mean(m, w): return sum(e[max(1, m - w + 1): m + 1]) / w if m >= w else sum(e[1: m + 1]) / w
    both, long_only = [], []
    for m in range(1, horizon + 1):
        L = mean(m, long_min) > thr; S = mean(m, short_min) > thr
        if L and S: both.append(m)
        if L: long_only.append(m)
    end = start + length
    first = both[0] if both else None
    clear = next((m for m in range(end + 1, horizon + 1) if m not in both), None)
    clear_long = next((m for m in range(end + 1, horizon + 1) if m not in long_only), None)
    return {"threshold": thr, "first_fire": first, "end": end, "clear_both": clear, "clear_long_only": clear_long,
            "minutes_after_recovery_both": None if clear is None else clear - end, "minutes_after_recovery_long_only": None if clear_long is None else clear_long - end}


def analytic_first_fire(base: float, level: float, start: int, burn: float = 14.4, objective: float = 0.999, long_min: int = 60) -> int:
    thr = threshold_ratio(burn, objective); k = 1
    while (base * (long_min - k) + level * k) / long_min <= thr: k += 1
    return start + k


# ----------------------------------------------------------------------------------------------------------- cardinality (T7)
@dataclass(frozen=True)
class Metric:
    name: str
    kind: str                      # counter | gauge | histogram
    labels: tuple                  # ((label, cardinality), ...)
    buckets: int = 0               # finite buckets, histograms only
    unbounded: tuple = ()          # labels that must never be on a metric


def series(m: Metric) -> int:
    base = math.prod(c for _, c in m.labels) if m.labels else 1
    return base * (m.buckets + 1 + 2) if m.kind == "histogram" else base


CATALOGUE = [
    Metric("kestrel_proposals_total", "counter", (("principal", 24), ("outcome", 6), ("tier", 4))),
    Metric("kestrel_gateway_requests_total", "counter", (("principal", 24), ("code", 5))),
    Metric("kestrel_desk_wait_seconds", "histogram", (("queue", 3),), buckets=11),
    Metric("kestrel_desk_review_seconds_sum", "counter", ()),
    Metric("kestrel_desk_reviewers_on_shift", "gauge", ()),
    Metric("kestrel_record_anchor_timestamp_seconds", "gauge", (("store", 2),)),
    Metric("kestrel_record_store_bytes", "gauge", ()),
    Metric("kestrel_record_store_capacity_bytes", "gauge", ()),
    Metric("kestrel_sentinel_total", "counter", (("checker", 6), ("fault_class", 10))),
    Metric("kestrel_sentinel_passed_total", "counter", (("checker", 6), ("fault_class", 10))),
    Metric("kestrel_error_budget_remaining_ratio", "gauge", ()),
    Metric("kestrel_actions_total", "counter", (("principal", 24), ("tier", 4), ("action", 16))),
    Metric("kestrel_never_refusals_total", "counter", (("principal", 24), ("action", 10))),
    Metric("gen_ai_client_inference_duration_seconds", "histogram", (("gen_ai_request_model", 4), ("gen_ai_operation_name", 2), ("gen_ai_provider_name", 2), ("error_type", 5)), buckets=12),
]
SERIES_BUDGET = 20_000
UNBOUNDED_LABELS = {"proposal_id", "trace_id", "span_id", "user_id", "request_id", "session_id", "incident_id", "conversation_id"}


def validate_catalogue(cat: list[Metric], budget: int = SERIES_BUDGET) -> list[str]:
    errs = []
    for m in cat:
        for lab, c in m.labels:
            if lab in UNBOUNDED_LABELS: errs.append(f"{m.name}: unbounded label {lab} ({c:,} values)")
    total = sum(series(m) for m in cat)
    if total > budget: errs.append(f"total {total:,} series over the budget of {budget:,}")
    return errs


# ----------------------------------------------------------------------------------------------------------- alert rules (parsed in tests)
ALERT_RULES_YAML = '''groups:
  - name: kestrel-propose-path-slo
    rules:
      - record: kestrel:gateway_error_ratio:rate5m
        expr: sum(rate(kestrel_gateway_requests_total{code=~"5.."}[5m])) / sum(rate(kestrel_gateway_requests_total[5m]))
      - record: kestrel:gateway_error_ratio:rate30m
        expr: sum(rate(kestrel_gateway_requests_total{code=~"5.."}[30m])) / sum(rate(kestrel_gateway_requests_total[30m]))
      - record: kestrel:gateway_error_ratio:rate1h
        expr: sum(rate(kestrel_gateway_requests_total{code=~"5.."}[1h])) / sum(rate(kestrel_gateway_requests_total[1h]))
      - record: kestrel:gateway_error_ratio:rate6h
        expr: sum(rate(kestrel_gateway_requests_total{code=~"5.."}[6h])) / sum(rate(kestrel_gateway_requests_total[6h]))
      - alert: KestrelProposePathFastBurn
        expr: kestrel:gateway_error_ratio:rate1h > (14.4 * 0.001) and kestrel:gateway_error_ratio:rate5m > (14.4 * 0.001)
        for: 2m
        labels: {severity: page}
      - alert: KestrelProposePathSlowBurn
        expr: kestrel:gateway_error_ratio:rate6h > (6 * 0.001) and kestrel:gateway_error_ratio:rate30m > (6 * 0.001)
        labels: {severity: page}
      - alert: KestrelContextBuilderSilent
        expr: absent(up{job="kestrel-context-builder"} == 1)
        for: 5m
        labels: {severity: page}
      - alert: KestrelAnchorOverdue
        expr: time() - max by (store) (kestrel_record_anchor_timestamp_seconds) > 3600
        labels: {severity: page}
'''


def alert_rule_exprs() -> list[str]:
    d = yaml.safe_load(ALERT_RULES_YAML)
    return [r["expr"] for g in d["groups"] for r in g["rules"]]


# ----------------------------------------------------------------------------------------------------------- pooled vs mean-of-quantiles (T3)
BOUNDS = [0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0]


def _buckets(vals: list[float]) -> list[tuple[float, float]]:
    return [(b, float(sum(v <= b for v in vals))) for b in BOUNDS] + [(math.inf, float(len(vals)))]


def skewed_fixture(rng: random.Random) -> dict:
    spec = [("a", 9000, 0.08, 0.5), ("b", 800, 0.30, 0.6), ("c", 200, 0.90, 0.5)]    # name, n, median seconds, sigma (log-normal): declared
    inst = {n: [rng.lognormvariate(math.log(med), sg) for _ in range(cnt)] for n, cnt, med, sg in spec}
    allv = sorted(v for vs in inst.values() for v in vs)
    true = allv[int(0.95 * (len(allv) - 1))]
    per = {n: ref_quantile(0.95, _buckets(v)) for n, v in inst.items()}
    pooled_b = [(b, sum(_buckets(v)[i][1] for v in inst.values())) for i, b in enumerate(BOUNDS + [math.inf])]
    pooled = ref_quantile(0.95, pooled_b)
    mean_of = sum(per.values()) / len(per)
    return {"true_p95": true, "per_instance_p95": per, "mean_of_quantiles": mean_of, "pooled": pooled,
            "err_pooled": abs(pooled - true), "err_mean": abs(mean_of - true)}
