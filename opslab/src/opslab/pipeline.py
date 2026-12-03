"""Chapter 11, steps A and B: pipeline failure diagnosis and the retry rule.

DETERMINISTIC and SYNTHETIC (seed 2026). The generator writes CI logs for 12 failure causes with
benign noise that also appears in successful runs. Each cause has a common phrasing, which the
keyword table knows, and in about a third of runs a variant phrasing it does not know; the variant is
recoverable only from similar past failures. Both facts are properties of the generator and are
labelled as such in the chapter.
"""
from __future__ import annotations

import random
import re
from dataclasses import dataclass, field

SEED = 2026

CAUSES = ["registry-timeout", "flaky-test", "compile-error", "image-pull-denied", "quota-exceeded",
          "migration-lock-timeout", "chart-render-error", "policy-refusal", "test-oom",
          "artifact-cert-expired", "lint-failure", "upstream-job-failed"]
TRANSIENT = {"registry-timeout", "flaky-test"}

# Common phrasing (the keyword table knows these) and variant phrasing (it does not).
SIGNATURE = {
    "registry-timeout": (["ERROR: npm ERR! network request to https://registry.internal/{pkg} failed, reason: ETIMEDOUT"],
                         ["error fetching {pkg}: context deadline exceeded (Client.Timeout exceeded while awaiting headers)"]),
    "flaky-test": (["FAILED tests/test_{mod}.py::test_retry_window - AssertionError: expected 3 events, got 2",
                    "ERROR: 1 failed, 412 passed (test_retry_window failed 1 of last 20 runs on main)"],
                   ["--- FAIL: TestSettlementWindow (0.31s) window_test.go:88: got 2 events, want 3"]),
    "compile-error": (["ERROR: src/{mod}/handler.go:41:9: undefined: ledger.PostEntryV2"],
                      ["error[E0425]: cannot find function `post_entry_v2` in module `ledger`"]),
    "image-pull-denied": (["ERROR: failed to pull image registry.internal/base/{mod}:2.4: denied: requested access to the resource is denied"],
                          ["Back-off pulling image \"registry.internal/base/{mod}:2.4\": unauthorized: authentication required"]),
    "quota-exceeded": (["ERROR: Quota exceeded for resource 'cpu' in namespace ci-runners: requested 4, used 92, limited 96"],
                       ["forbidden: exceeded quota: ci-compute, requested: limits.memory=8Gi, used: limits.memory=60Gi, limited: limits.memory=64Gi"]),
    "migration-lock-timeout": (["ERROR: canceling statement due to lock timeout (migration 0147_add_settlement_ref)"],
                               ["django.db.utils.OperationalError: could not obtain lock on relation \"ledger_entry\""]),
    "chart-render-error": (["ERROR: helm template failed: template: {mod}/templates/deployment.yaml:31:20: executing \"deployment.yaml\" at <.Values.resources.limits>: nil pointer evaluating interface {{}}.limits"],
                           ["Error: YAML parse error on {mod}/templates/hpa.yaml: error converting YAML to JSON: yaml: line 14: mapping values are not allowed in this context"]),
    "policy-refusal": (["ERROR: policy check failed: deny[\"container {mod} runs as root\"] (kestrel.policy.pod_security)"],
                       ["admission webhook \"validate.kyverno.svc\" denied the request: require-run-as-nonroot: validation error"]),
    "test-oom": (["ERROR: Job killed: OOMKilled (memory limit 2Gi) during integration tests"],
                 ["Process completed with exit code 137."]),
    "artifact-cert-expired": (["ERROR: x509: certificate has expired or is not yet valid: current time 2026-03-14T09:12:44Z is after 2026-03-13T23:59:59Z (artifacts.internal)"],
                              ["PKIX path validation failed: java.security.cert.CertPathValidatorException: validity check failed"]),
    "lint-failure": (["ERROR: golangci-lint: src/{mod}/client.go:77:2: ineffectual assignment to err (ineffassign)"],
                     ["src/{mod}/retry.py:19:5: F841 local variable 'resp' is assigned to but never used"]),
    "upstream-job-failed": (["ERROR: job 'deploy-{mod}' needs 'build-image' which failed"],
                            ["This job depends on other jobs with expired/erased artifacts: build-image"]),
}

KEYWORDS = {
    "registry-timeout": ["etimedout", "registry.internal"],
    "flaky-test": ["failed 1 of last", "assertionerror"],
    "compile-error": ["undefined:"],
    "image-pull-denied": ["failed to pull image"],
    "quota-exceeded": ["quota exceeded"],
    "migration-lock-timeout": ["lock timeout"],
    "chart-render-error": ["helm template failed"],
    "policy-refusal": ["policy check failed"],
    "test-oom": ["oomkilled"],
    "artifact-cert-expired": ["x509: certificate has expired"],
    "lint-failure": ["golangci-lint"],
    "upstream-job-failed": ["needs 'build-image' which failed"],
}
# Order matters when several match: a more specific cause wins over a generic one.
KEYWORD_ORDER = ["artifact-cert-expired", "image-pull-denied", "quota-exceeded", "test-oom", "migration-lock-timeout",
                 "chart-render-error", "policy-refusal", "upstream-job-failed", "compile-error", "lint-failure",
                 "flaky-test", "registry-timeout"]

NOISE = [
    "WARN: npm WARN deprecated request@2.88.2: request has been deprecated",
    "ERROR: telemetry exporter: failed to export spans to otel-collector:4317 (will retry)",   # known-noisy ERROR
    "WARN: retrying GET https://registry.internal/simple/requests/ (attempt 2 of 5) ... ok",
    "INFO: cache restored from key ci-cache-{mod}-v3",
    "WARN: Node.js 18 actions are deprecated",
]
MODULES = ["ledger", "auth", "checkout", "settlement", "gateway", "risk"]
STEPS = ["checkout", "restore-cache", "deps", "build", "unit-test", "integration-test", "chart-render", "policy", "push", "deploy"]
STEP_OF = {"registry-timeout": "deps", "flaky-test": "unit-test", "compile-error": "build", "image-pull-denied": "build",
           "quota-exceeded": "integration-test", "migration-lock-timeout": "integration-test", "chart-render-error": "chart-render",
           "policy-refusal": "policy", "test-oom": "integration-test", "artifact-cert-expired": "push", "lint-failure": "build",
           "upstream-job-failed": "deploy"}
MINUTES = {"checkout": 0.5, "restore-cache": 0.5, "deps": 2, "build": 4, "unit-test": 6, "integration-test": 9,
           "chart-render": 0.5, "policy": 0.5, "push": 1.5, "deploy": 2}


@dataclass
class Run:
    id: str
    job: str
    cause: str | None
    log: list[str]
    truncated: bool = False
    variant: bool = False
    minutes: float = 0.0
    meta: dict = field(default_factory=dict)


def _body(rng, mod, upto: str | None):
    lines = []
    for s in STEPS:
        lines.append(f"INFO: step {s} started")
        for _ in range(rng.randint(1, 3)):
            lines.append(f"INFO: [{s}] {rng.choice(['ok', 'done', 'resolved 312 packages', 'wrote 14 files', 'cache hit'])}")
        if rng.random() < 0.45:
            lines.append(rng.choice(NOISE).format(mod=mod))
        if s == upto:
            return lines
        lines.append(f"INFO: step {s} finished")
    return lines


def success_log(rng, mod):
    lines = _body(rng, mod, None)
    # The noise the failures carry also appears in successes, including the known-noisy ERROR line.
    for j, n in enumerate(NOISE):
        lines.insert(3 + 2 * j, n.format(mod=mod))
    return lines + ["INFO: pipeline succeeded"]


def failed_run(rng, i, cause, truncated=False, variant=None):
    mod = rng.choice(MODULES)
    step = STEP_OF[cause]
    lines = _body(rng, mod, step)
    if rng.random() < 0.7:
        lines.insert(rng.randint(1, max(1, len(lines) - 1)), NOISE[1])
    if variant is None:
        variant = rng.random() < 0.33
    sig = SIGNATURE[cause][1 if variant else 0]
    cause_lines = [s.format(pkg=f"@kestrel/{mod}-client", mod=mod) for s in sig]
    ctx = [f"INFO: [{step}] running {step} for {mod}"]
    tail = [f"ERROR: step {step} failed", "ERROR: Job failed: exit code 1"]
    if truncated:
        # Log shipper cut the job's output: the cause line is missing, only the generic tail survives.
        log = lines + ["WARN: log output truncated at 4 MiB; remaining output discarded"] + tail
    else:
        log = lines + ctx + cause_lines + tail
    minutes = sum(MINUTES[s] for s in STEPS[:STEPS.index(step) + 1])
    return Run(f"run-{i:03d}", f"{mod}-pipeline", cause, log, truncated, variant, minutes, {"module": mod, "step": step})


def corpus(n=160, n_trunc=8, seed=SEED):
    rng = random.Random(seed)
    causes = [CAUSES[i % 12] for i in range(n)]
    rng.shuffle(causes)
    trunc_idx = set(rng.sample(range(n), n_trunc))
    runs = [failed_run(rng, i, c, truncated=i in trunc_idx) for i, c in enumerate(causes)]
    last_success = {}
    for m in MODULES:
        last_success[f"{m}-pipeline"] = success_log(rng, m)
    return runs, last_success


def history(n=120, seed=SEED + 1):
    """Past failures with causes recorded by an on-call engineer (both phrasings appear)."""
    rng = random.Random(seed)
    return [failed_run(rng, 1000 + i, CAUSES[i % 12]) for i in range(n)]


# ---------------------------------------------------------------- diagnosers
def keyword_cause(text: str):
    t = text.lower()
    for c in KEYWORD_ORDER:
        if any(k in t for k in KEYWORDS[c]):
            return c
    return None


def diag_first_error(run: Run, _success=None):
    for ln in run.log:
        if ln.startswith("ERROR"):
            # Whatever the first ERROR line says is the diagnosis; an unrecognised line is a wrong answer.
            return {"cause": keyword_cause(ln) or "other: " + ln[:60], "evidence": [ln]}
    return {"cause": None, "evidence": []}


_NORM = re.compile(r"\d+")


def _norm(s):
    return _NORM.sub("#", s)


def preprocess(run: Run, success: list[str], ctx=5):
    """Diff against the last successful run of the same job, then keep failure lines with context."""
    seen = {_norm(x) for x in success}
    novel = [ln for ln in run.log if _norm(ln) not in seen and not ln.startswith("INFO: [")]
    keep = set()
    for i, ln in enumerate(novel):
        if re.search(r"error|fail|denied|killed|exceeded|expired|exit code|forbidden|unauthori", ln, re.I):
            keep.update(range(max(0, i - ctx), min(len(novel), i + ctx + 1)))
    return [novel[i] for i in sorted(keep)]


def diag_diff(run: Run, success):
    pre = preprocess(run, success)
    return {"cause": keyword_cause("\n".join(pre)), "evidence": pre}


GENERIC = {"error: job failed: exit code #", "warn: log output truncated at # mib; remaining output discarded"}


def _tokens(lines):
    toks = set()
    for ln in lines:
        n = _norm(ln).lower()
        if n.startswith("error: step ") or n in GENERIC or n.startswith("info: step"):
            continue   # generic lines every failure shares carry no evidence
        toks.update(re.findall(r"[a-z_][a-z0-9_.:'-]{2,}", n))
    return toks


def nearest(pre, hist_pre, k=3):
    t = _tokens(pre)
    scored = []
    for h, hp in hist_pre:
        u = _tokens(hp)
        j = len(t & u) / len(t | u) if t | u else 0.0
        scored.append((j, h.id, h.cause))
    scored.sort(reverse=True)
    return scored[:k]


def diag_history(run: Run, success, hist_pre, min_sim=0.25):
    pre = preprocess(run, success)
    near = nearest(pre, hist_pre)
    kc = keyword_cause("\n".join(pre))
    if kc:
        return {"cause": kc, "evidence": pre, "similar": near, "basis": "keyword"}
    if near and near[0][0] >= min_sim:
        return {"cause": near[0][2], "evidence": pre, "similar": near, "basis": f"similar {near[0][1]} ({near[0][0]:.2f})"}
    return {"cause": None, "evidence": pre, "similar": near, "basis": "log does not contain the cause"}


def evaluate(seed=SEED):
    runs, succ = corpus(seed=seed)
    hist = history()
    hsucc = {f"{m}-pipeline": success_log(random.Random(7), m) for m in MODULES}
    hist_pre = [(h, preprocess(h, hsucc[h.job])) for h in hist]
    out = {"runs": [], "summary": {}}
    for r in runs:
        s = succ[r.job]
        d1, d2, d3 = diag_first_error(r), diag_diff(r, s), diag_history(r, s, hist_pre)
        out["runs"].append({"id": r.id, "cause": r.cause, "truncated": r.truncated, "variant": r.variant,
                            "i": d1["cause"], "ii": d2["cause"], "iii": d3["cause"], "iii_basis": d3["basis"],
                            "iii_top_similarity": round(d3["similar"][0][0], 3) if d3["similar"] else None})
    full = [x for x in out["runs"] if not x["truncated"]]
    trunc = [x for x in out["runs"] if x["truncated"]]
    for k in ("i", "ii", "iii"):
        out["summary"][k] = {"right_full": sum(x[k] == x["cause"] for x in full), "of_full": len(full),
                             "abstain_full": sum(x[k] is None for x in full),
                             "wrong_full": sum(x[k] is not None and x[k] != x["cause"] for x in full),
                             "abstain_truncated": sum(x[k] is None for x in trunc),
                             "named_truncated": sum(x[k] is not None for x in trunc),
                             "right_truncated_by_luck": sum(x[k] == x["cause"] for x in trunc)}
        out["summary"][k]["pct_full"] = round(100 * out["summary"][k]["right_full"] / len(full), 1)
    out["summary"]["variant_runs_full"] = sum(x["variant"] for x in full)
    out["summary"]["first_error_was_noise"] = sum(1 for r in runs if not r.truncated and
                                                  next(l for l in r.log if l.startswith("ERROR")) == NOISE[1])
    return out, runs, succ, hist, hist_pre


# ---------------------------------------------------------------- step B
def retry_costs(runs, diagnosis: dict, max_retries=2, seed=SEED):
    """Retry-on-any-failure (retry: 2 on every job, the most common setting) against a cause-aware
    rule (retry only when the diagnosed cause, from diagnoser (iii), is transient, at most twice, with
    the diagnosis recorded on the run). The rule acts on the diagnosis, not on the generator's truth, so a
    misdiagnosis costs what it would cost in production. A transient failure succeeds on
    retry with probability 0.7 (registry timeout) or 0.8 (flaky test); others never do."""
    p_ok = {"registry-timeout": 0.7, "flaky-test": 0.8}
    res = {"any": {}, "aware": {}}
    for policy in ("any", "aware"):
        for r in runs:
            if r.truncated:
                continue
            c = r.cause
            row = res[policy].setdefault(c, {"runs": 0, "first_minutes": 0.0, "retry_minutes": 0.0,
                                             "retries": 0, "recovered": 0})
            row["runs"] += 1
            row["first_minutes"] += r.minutes
            diag = diagnosis.get(r.id)
            allowed = max_retries if (policy == "any" or diag in TRANSIENT) else 0
            if policy == "aware" and diag in TRANSIENT and c not in TRANSIENT:
                row["retried_on_misdiagnosis"] = row.get("retried_on_misdiagnosis", 0) + 1
            rr = random.Random(f"{seed}-{r.id}")
            for _ in range(allowed):
                row["retries"] += 1
                row["retry_minutes"] += r.minutes
                if rr.random() < p_ok.get(c, 0.0):
                    row["recovered"] += 1
                    break
    return res


def disagreement(seed=SEED, min_sim=0.25):
    """POST-HOC (added 16 November 2026 after the first run, not declared): flag a keyword diagnosis when the
    nearest historical neighbour (similarity >= min_sim) names a different cause. Exercise 2's first half."""
    out, runs, succ, hist, hist_pre = evaluate(seed)
    rows = []
    for r in runs:
        if r.truncated:
            continue
        d = diag_history(r, succ[r.job], hist_pre)
        if d["basis"] != "keyword" or not d["similar"]:
            continue
        sim, hid, hcause = d["similar"][0]
        if sim >= min_sim and hcause != d["cause"]:
            rows.append({"id": r.id, "true": r.cause, "keyword": d["cause"], "neighbour": hcause, "neighbour_id": hid,
                         "similarity": round(sim, 3), "keyword_right": d["cause"] == r.cause})
    kw = sum(1 for r in runs if not r.truncated and diag_history(r, succ[r.job], hist_pre)["basis"] == "keyword")
    return {"label": "POST-HOC, not declared", "keyword_diagnoses": kw, "flagged": len(rows),
            "flagged_wrong": sum(not x["keyword_right"] for x in rows),
            "flagged_right": sum(x["keyword_right"] for x in rows), "rows": rows}
