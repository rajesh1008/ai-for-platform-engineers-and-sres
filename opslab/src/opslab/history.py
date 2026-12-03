"""Chapter 2, first movement: a synthetic quarter of Kestrel's operational history.

Generates, from a fixed seed, what the baseline lab reads: the incident system's
export, the alert history, the pipeline's deploy log and the SRE worklog. The
generator is shaped to Kestrel's ledger (style sheet, section c), so the numbers
the lab computes from it are a Worked scenario, never field evidence. What the lab
demonstrates is the computation and the ways each number goes wrong.

Nothing here reads a real system. Times are minutes from the start of the quarter.
"""
from __future__ import annotations

import math
import random
from dataclasses import dataclass, field, asdict

QUARTER_MIN = 92 * 24 * 60


@dataclass
class Incident:
    id: str
    severity: int
    service: str
    payments_path: bool
    onset: float
    detected: float                 # first page
    diagnosed: float | None         # cause named in the incident record
    mitigated: float
    closed: float
    cause: str | None
    change_id: str | None
    impact_fraction: float = 0.0    # share of payments failing while degraded (payments path only)

    def as_dict(self):
        return asdict(self)


@dataclass
class Alert:
    ts: float
    rule: str
    service: str
    acked: bool
    actioned: bool                  # linked to an incident or a recorded human action within 30 min
    auto_resolved: bool


@dataclass
class Deploy:
    id: str
    service: str
    ts: float
    via_pipeline: bool
    intervention: str | None        # "rollback", "hotfix" or None
    incident: str | None
    unplanned: bool                 # deployed to fix a production problem (rework)


@dataclass
class Work:
    engineer: str
    hours: float
    category: str


TOIL = {"manual restart", "access request", "certificate renewal by hand", "non-actionable alert triage",
        "deploy babysitting", "capacity ticket"}
ENGINEERING = {"automation", "platform feature", "post-incident fix", "review", "design"}


@dataclass
class History:
    incidents: list[Incident] = field(default_factory=list)
    alerts: list[Alert] = field(default_factory=list)
    deploys: list[Deploy] = field(default_factory=list)
    worklog: list[Work] = field(default_factory=list)


def _lognorm(rng, median, sigma):
    return median * math.exp(rng.gauss(0, sigma))


def _scale_to_median(xs, target):
    s = sorted(xs)
    n = len(s)
    med = s[n // 2] if n % 2 else (s[n // 2 - 1] + s[n // 2]) / 2
    return [x * target / med for x in xs]


def generate(seed: int = 2026, n_incidents: int = 156, alerts_per_month: int = 41_000,
             deploys: int = 9_600, engineers: int = 24) -> History:
    rng = random.Random(seed)
    h = History()
    services = [f"svc-{i:04d}" for i in range(2000)]
    pay = ["payments-authoriser", "payments-ledger", "payments-gateway", "payments-tokeniser"]

    # incidents: diagnose and mitigate times shaped to the ledger medians (38 and 71 minutes)
    diag = _scale_to_median([_lognorm(rng, 38, 0.85) for _ in range(n_incidents)], 38.0)
    extra = [_lognorm(rng, 30, 0.7) for _ in range(n_incidents)]
    mit = _scale_to_median([d + e for d, e in zip(diag, extra)], 71.0)
    for i in range(n_incidents):
        on_pay = rng.random() < 0.12
        onset = rng.uniform(0, QUARTER_MIN - 2000)
        detected = onset + _lognorm(rng, 6, 0.6)
        d = min(diag[i], mit[i] - 1)
        h.incidents.append(Incident(
            id=f"INC-{1000 + i}", severity=rng.choices([1, 2, 3], [0.08, 0.32, 0.60])[0],
            service=rng.choice(pay) if on_pay else rng.choice(services), payments_path=on_pay,
            onset=round(onset, 1), detected=round(detected, 1), diagnosed=round(detected + d, 1),
            mitigated=round(detected + mit[i], 1), closed=round(detected + mit[i] + _lognorm(rng, 2880, 0.8), 1),
            cause=rng.choice(["config change", "deploy", "dependency", "capacity", "certificate", "data"]),
            change_id=None, impact_fraction=round(rng.uniform(0.05, 0.6), 2) if on_pay else 0.0))

    # alerts: a few loud rules, most quiet; 7% actioned overall
    rules = [f"rule-{i:04d}" for i in range(1240)]
    weights = [1 / (k + 1) ** 1.1 for k in range(len(rules))]
    total = alerts_per_month * 3
    picks = rng.choices(range(len(rules)), weights, k=total)
    for k in picks:
        p_act = 0.012 if k < 20 else (0.11 if k < 300 else 0.22)
        actioned = rng.random() < p_act
        acked = actioned or rng.random() < 0.55
        h.alerts.append(Alert(ts=rng.uniform(0, QUARTER_MIN), rule=rules[k], service=rng.choice(services),
                              acked=acked, actioned=actioned, auto_resolved=(not acked) and rng.random() < 0.7))

    # deploys: 11% need immediate intervention; about a third of those are linked to an incident
    inc_ids = [x.id for x in h.incidents]
    for j in range(deploys):
        r = rng.random()
        inter = "rollback" if r < 0.068 else ("hotfix" if r < 0.11 else None)
        linked = rng.choice(inc_ids) if inter and rng.random() < 0.31 else None
        h.deploys.append(Deploy(id=f"D-{j:05d}", service=rng.choice(services), ts=rng.uniform(0, QUARTER_MIN),
                                via_pipeline=rng.random() > 0.04, intervention=inter, incident=linked,
                                unplanned=rng.random() < 0.14))
    # tie change-caused incidents to a deploy
    for inc in h.incidents:
        if inc.cause in ("config change", "deploy"):
            inc.change_id = rng.choice(h.deploys).id

    # worklog: a quarter of hours for the SRE group, with some entries uncategorised
    cats = sorted(TOIL) + sorted(ENGINEERING) + ["uncategorised"]
    cw = [5, 4, 3, 7, 5, 3] + [14, 16, 8, 9, 5] + [9]
    for e in range(engineers):
        hours = 0.0
        while hours < 480:
            c = rng.choices(cats, cw)[0]
            x = round(rng.uniform(0.5, 6), 1)
            h.worklog.append(Work(engineer=f"sre-{e:02d}", hours=x, category=c))
            hours += x
    return h


def inject_closed_without_cause(h: History, n: int = 23, seed: int = 7) -> list[str]:
    """Failure injection: close n incidents without a cause, biased towards the slow ones,
    the way a busy team closes the incidents nobody got to the bottom of."""
    rng = random.Random(seed)
    by_slow = sorted(h.incidents, key=lambda i: (i.diagnosed - i.detected) * rng.uniform(0.6, 1.4), reverse=True)
    chosen = by_slow[:n]
    for inc in chosen:
        inc.diagnosed = None
        inc.cause = None
    return [i.id for i in chosen]
