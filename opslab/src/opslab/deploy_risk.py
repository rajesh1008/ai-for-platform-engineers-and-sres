"""Chapter 11, steps C and N: change risk score and migration linter.

DETERMINISTIC and SYNTHETIC (seed 2026). The deploy outcomes come from a hidden logistic model with
noise (generator truth); the score is fitted without seeing that model, on weeks 1 to 18, and tested
on weeks 19 to 26. The score routes a change (slow canary, named approver); it never blocks one.
"""
from __future__ import annotations

import math
import re

import numpy as np

SEED = 2026
FEATURES = ["log_lines", "files", "config_only", "migration", "dep_bump", "off_hours", "weekend",
            "payments_path", "author_recent_deploys_log", "service_fail_rate_30"]


def generate(n=3000, weeks=26, seed=SEED):
    rng = np.random.default_rng(seed)
    week = np.sort(rng.integers(1, weeks + 1, n))
    lines = np.round(np.exp(rng.normal(3.6, 1.4, n))).astype(int) + 1
    files = np.maximum(1, np.round(lines / rng.uniform(15, 60, n))).astype(int)
    config_only = rng.random(n) < 0.18
    lines = np.where(config_only, np.minimum(lines, 40), lines)
    migration = (~config_only) & (rng.random(n) < 0.07)
    dep_bump = (~config_only) & (rng.random(n) < 0.12)
    hour = rng.integers(0, 24, n)
    off_hours = (hour < 8) | (hour >= 19)
    weekend = rng.random(n) < 0.08
    payments = rng.random(n) < 0.3
    author = rng.poisson(rng.choice([2, 12, 40], n, p=[0.2, 0.5, 0.3]))
    svc = rng.integers(0, 12, n)
    svc_base = rng.uniform(0.0, 0.15, 12)
    fail_rate = np.clip(svc_base[svc] + rng.normal(0, 0.03, n), 0, 0.4)
    # Hidden truth: lines matter, but less than migrations, dependency bumps, inexperience and a
    # service's recent history. A config-only change is not safe by default (ten per cent of the
    # config changes touch a timeout or a pool size, which fail as often as a migration).
    risky_config = config_only & (rng.random(n) < 0.10)
    z = (-3.95 + 0.22 * np.log(lines) + 1.4 * migration + 0.9 * dep_bump + 0.35 * off_hours + 0.3 * weekend
         + 0.25 * payments - 0.45 * np.log1p(author) + 7.0 * fail_rate + 1.6 * risky_config
         + rng.normal(0, 0.6, n))
    p = 1 / (1 + np.exp(-z))
    failed = rng.random(n) < p
    X = np.column_stack([np.log(lines), np.log(files), config_only, migration, dep_bump, off_hours, weekend,
                         payments, np.log1p(author), fail_rate]).astype(float)
    return {"X": X, "y": failed.astype(int), "week": week, "lines": lines, "p_true": p}


def fit_logistic(X, y, l2=1.0, iters=400):
    mu, sd = X.mean(0), X.std(0) + 1e-9
    Z = (X - mu) / sd
    Z1 = np.column_stack([np.ones(len(Z)), Z])
    w = np.zeros(Z1.shape[1])
    for _ in range(iters):   # Newton steps with an L2 penalty (not on the intercept)
        p = 1 / (1 + np.exp(-Z1 @ w))
        g = Z1.T @ (p - y) + l2 * np.r_[0, w[1:]]
        H = (Z1 * (p * (1 - p))[:, None]).T @ Z1 + l2 * np.diag(np.r_[0, np.ones(len(w) - 1)])
        step = np.linalg.solve(H, g)
        w -= step
        if np.abs(step).max() < 1e-8:
            break
    return {"w": w, "mu": mu, "sd": sd}


def score(m, X):
    Z1 = np.column_stack([np.ones(len(X)), (X - m["mu"]) / m["sd"]])
    return 1 / (1 + np.exp(-Z1 @ m["w"]))


def auc(s, y):
    order = np.argsort(s)
    ranks = np.empty(len(s))
    ranks[order] = np.arange(1, len(s) + 1)
    # average ranks for ties
    for v in np.unique(s):
        idx = s == v
        if idx.sum() > 1:
            ranks[idx] = ranks[idx].mean()
    pos = y == 1
    n1, n0 = pos.sum(), (~pos).sum()
    return float((ranks[pos].sum() - n1 * (n1 + 1) / 2) / (n1 * n0))


def evaluate(seed=SEED):
    d = generate(seed=seed)
    tr, te = d["week"] <= 18, d["week"] > 18
    m = fit_logistic(d["X"][tr], d["y"][tr])
    s = score(m, d["X"][te])
    y = d["y"][te]
    k = int(round(0.1 * len(s)))
    top = np.argsort(-s)[:k]
    caught = int(y[top].sum())
    lines_auc = auc(d["lines"][te].astype(float), y)
    # The same model with a random split, for the leakage comparison in the text.
    rng = np.random.default_rng(seed + 9)
    rs = rng.random(len(d["y"])) < 18 / 26
    m2 = fit_logistic(d["X"][rs], d["y"][rs])
    weights = dict(zip(["intercept"] + FEATURES, [round(float(x), 3) for x in m["w"]]))
    # Calibration by decile of score on the test weeks
    dec = np.array_split(np.argsort(s), 10)
    calib = [{"decile": i + 1, "mean_score": round(float(s[ix].mean()), 3), "fail_rate": round(float(y[ix].mean()), 3),
              "n": int(len(ix))} for i, ix in enumerate(dec)]
    return {"n": int(len(d["y"])), "fail_rate": round(float(d["y"].mean()), 4),
            "train_n": int(tr.sum()), "test_n": int(te.sum()), "test_failures": int(y.sum()),
            "auc_test": round(auc(s, y), 3), "auc_lines_only": round(lines_auc, 3),
            "auc_random_split": round(auc(score(m2, d["X"][~rs]), d["y"][~rs]), 3),
            "auc_generator_truth": round(auc(d["p_true"][te], y), 3),
            "top10pct": {"k": k, "failures_caught": caught, "pct_of_failures": round(100 * caught / max(1, y.sum()), 1)},
            "weights_standardised": weights, "calibration": calib,
            "routing": {"slow_canary_and_named_approver": k, "blocked": 0}}, m


# ---------------------------------------------------------------- step N: migrations
MIGRATIONS_UNSAFE = [
    ("U1", "table rewrite on a large table", "ALTER TABLE ledger_entry ALTER COLUMN amount TYPE numeric(20,4);"),
    ("U2", "NOT NULL without default on a populated column", "ALTER TABLE payment ADD COLUMN settlement_ref text NOT NULL;"),
    ("U3", "index without CONCURRENTLY", "CREATE INDEX idx_payment_created ON payment (created_at);"),
    ("U4", "drop of a column the previous release reads", "ALTER TABLE customer DROP COLUMN legacy_segment;"),
    ("U5", "rename in one step", "ALTER TABLE payment RENAME COLUMN ref TO external_ref;"),
    ("U6", "long transaction mixing DDL and backfill", "BEGIN;\nALTER TABLE refund ADD COLUMN reason_code int;\nUPDATE refund SET reason_code = 0;\nCOMMIT;"),
    ("U7", "enum value removal", "ALTER TYPE payment_state RENAME TO payment_state_old;\nCREATE TYPE payment_state AS ENUM ('new','settled');\nALTER TABLE payment ALTER COLUMN state TYPE payment_state USING state::text::payment_state;"),
    ("U8", "foreign key validated in one step", "ALTER TABLE refund ADD CONSTRAINT refund_payment_fk FOREIGN KEY (payment_id) REFERENCES payment(id);"),
    ("U9", "lock timeout unset", "ALTER TABLE ledger_entry ADD COLUMN batch_id bigint;"),
    ("U10", "irreversible down migration", "-- up\nALTER TABLE ledger_entry ADD COLUMN batch_id bigint;\n-- down\nSELECT 1; -- irreversible"),
]
SAFE_PREFIX = "SET lock_timeout = '3s';\n"
MIGRATIONS_CLEAN = [
    "ALTER TABLE payment ADD COLUMN note text;",
    "CREATE INDEX CONCURRENTLY idx_refund_created ON refund (created_at);",
    "ALTER TABLE payment ADD COLUMN channel text DEFAULT 'web';",
    "ALTER TABLE refund ADD CONSTRAINT refund_amount_pos CHECK (amount > 0) NOT VALID;",
    "ALTER TABLE refund VALIDATE CONSTRAINT refund_amount_pos;",
    "ALTER TABLE refund ADD CONSTRAINT refund_payment_fk FOREIGN KEY (payment_id) REFERENCES payment(id) NOT VALID;",
    "ALTER TABLE refund VALIDATE CONSTRAINT refund_payment_fk;",
    "CREATE TABLE settlement_batch (id bigserial primary key, created_at timestamptz not null default now());",
    "ALTER TYPE payment_state ADD VALUE IF NOT EXISTS 'disputed';",
    "COMMENT ON COLUMN payment.ref IS 'deprecated, use external_ref';",
    "ALTER TABLE payment ADD COLUMN external_ref text;",
    "CREATE INDEX CONCURRENTLY idx_payment_external_ref ON payment (external_ref);",
    "DROP INDEX CONCURRENTLY IF EXISTS idx_payment_old;",
    "ALTER TABLE customer ALTER COLUMN legacy_segment DROP NOT NULL;",
    "ALTER TABLE settlement_batch ADD COLUMN closed_at timestamptz;",
    "CREATE TABLE refund_reason (code int primary key, label text not null);",
    "ALTER TABLE payment ALTER COLUMN note SET DEFAULT '';",
    "GRANT SELECT ON settlement_batch TO reporting;",
    "ALTER TABLE payment ADD COLUMN risk_score smallint;",
    "ALTER TABLE ledger_entry SET (autovacuum_vacuum_scale_factor = 0.02);",
]
LARGE_TABLES = {"ledger_entry", "payment", "refund", "customer"}
READ_BY_PREVIOUS_RELEASE = {("customer", "legacy_segment"), ("payment", "ref")}


def corpus():
    out = []
    for mid, why, sql in MIGRATIONS_UNSAFE:
        body = sql if mid == "U9" else SAFE_PREFIX + sql
        if mid != "U10":
            body = "-- up\n" + body + "\n-- down\n-- reversible"
        out.append({"id": mid, "seeded": why, "sql": body})
    for i, sql in enumerate(MIGRATIONS_CLEAN, 1):
        out.append({"id": f"S{i}", "seeded": None, "sql": "-- up\n" + SAFE_PREFIX + sql + "\n-- down\n-- reversible"})
    return out


RULES = [
    ("type-change-rewrite", lambda s: re.search(r"ALTER COLUMN \w+ TYPE", s, re.I) and _large(s)),
    ("not-null-no-default", lambda s: re.search(r"ADD COLUMN [^;]*NOT NULL", s, re.I) and not re.search(r"DEFAULT", s, re.I)),
    ("index-not-concurrent", lambda s: re.search(r"CREATE (UNIQUE )?INDEX (?!CONCURRENTLY)", s, re.I)),
    ("drop-column-still-read", lambda s: any(re.search(rf"ALTER TABLE {t} DROP COLUMN {c}\b", s, re.I) for t, c in READ_BY_PREVIOUS_RELEASE)),
    ("rename-one-step", lambda s: re.search(r"RENAME COLUMN", s, re.I)),
    ("ddl-and-backfill-one-transaction", lambda s: re.search(r"BEGIN;", s, re.I) and re.search(r"\bALTER\b", s, re.I) and re.search(r"\bUPDATE\b", s, re.I)),
    ("enum-value-removal", lambda s: re.search(r"ALTER TYPE \w+ RENAME TO", s, re.I) or re.search(r"DROP VALUE", s, re.I)),
    ("fk-validated-one-step", lambda s: re.search(r"FOREIGN KEY", s, re.I) and not re.search(r"NOT VALID", s, re.I)),
    ("lock-timeout-unset", lambda s: re.search(r"\b(ALTER|CREATE INDEX|DROP)\b", s, re.I) and not re.search(r"lock_timeout", s, re.I)),
    ("down-irreversible", lambda s: re.search(r"irreversible", s, re.I)),
]


def _large(s):
    return any(t in s for t in LARGE_TABLES)


def lint(sql):
    return [name for name, f in RULES if f(sql)]


def evaluate_migrations():
    rows = [{"id": m["id"], "seeded": m["seeded"], "findings": lint(m["sql"])} for m in corpus()]
    seeded = [r for r in rows if r["seeded"]]
    clean = [r for r in rows if not r["seeded"]]
    return {"rows": rows, "seeded_flagged": sum(bool(r["findings"]) for r in seeded), "seeded": len(seeded),
            "clean_flagged": sum(bool(r["findings"]) for r in clean), "clean": len(clean),
            "clean_flagged_ids": [r["id"] for r in clean if r["findings"]],
            "applied_by_agent": 0}
