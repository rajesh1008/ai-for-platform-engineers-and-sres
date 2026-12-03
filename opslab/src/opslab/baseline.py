"""Chapter 2, first movement: the baseline, computed rather than quoted.

Every metric is computed two ways: the way the dashboards compute it (`naive`)
and the way this book defines it (`honest`), with the denominator and the
coverage printed beside the number. A baseline nobody can recompute is a
baseline nobody can later claim to have improved.

  python -m opslab.baseline                          # clean synthetic quarter
  python -m opslab.baseline --inject closed-without-cause
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from statistics import median

import yaml

from .history import ENGINEERING, TOIL, History, generate, inject_closed_without_cause

ROOT = Path(__file__).resolve().parents[2]


def km_median(durations: list[float], observed: list[bool]) -> float | None:
    """Kaplan-Meier median for right-censored durations (an undiagnosed incident is
    censored at the time it was mitigated: it was not diagnosed by then)."""
    pts = sorted(zip(durations, observed))
    at_risk, s = len(pts), 1.0
    for t, obs in pts:
        if obs:
            s *= (at_risk - 1) / at_risk
            if s <= 0.5:
                return round(t, 1)
        at_risk -= 1
    return None   # median not reached: more than half never diagnosed


def mttd(h: History) -> dict:
    diag = [i.diagnosed - i.detected for i in h.incidents if i.diagnosed is not None]
    undiag = [i for i in h.incidents if i.diagnosed is None]
    durs = [(i.diagnosed if i.diagnosed is not None else i.mitigated) - i.detected for i in h.incidents]
    obs = [i.diagnosed is not None for i in h.incidents]
    return {"naive_median_min": round(median(diag), 1),
            "honest_km_median_min": km_median(durs, obs),
            "upper_bound_min": round(median([d if o else float("inf") for d, o in zip(durs, obs)]), 1),
            "diagnosed": len(diag), "incidents": len(h.incidents), "closed_without_cause": len(undiag)}


def median_ci(xs: list[float], n_boot: int = 2000, seed: int = 5) -> tuple[float, float]:
    """95% bootstrap interval for a median: how far the quarter's median could move by chance."""
    import random
    rng = random.Random(seed)
    meds = sorted(median(rng.choices(xs, k=len(xs))) for _ in range(n_boot))
    return round(meds[int(0.025 * n_boot)], 1), round(meds[int(0.975 * n_boot)], 1)


def uncertainty(h: History) -> dict:
    """The interval around each median, for all incidents and for the payments path alone."""
    d_all = [i.diagnosed - i.detected for i in h.incidents if i.diagnosed is not None]
    m_all = [i.mitigated - i.detected for i in h.incidents]
    pay = [i for i in h.incidents if i.payments_path]
    d_pay = [i.diagnosed - i.detected for i in pay if i.diagnosed is not None]
    return {"mttd_all_ci": median_ci(d_all), "mttm_all_ci": median_ci(m_all), "n_all": len(d_all),
            "mttd_payments_median": round(median(d_pay), 1), "mttd_payments_ci": median_ci(d_pay),
            "n_payments": len(d_pay)}


def mttm(h: History) -> dict:
    from_page = [i.mitigated - i.detected for i in h.incidents]
    from_onset = [i.mitigated - i.onset for i in h.incidents]
    return {"median_from_first_page_min": round(median(from_page), 1),
            "median_from_onset_min": round(median(from_onset), 1), "incidents": len(h.incidents)}


def alert_precision(h: History) -> dict:
    n = len(h.alerts)
    acted = sum(a.actioned for a in h.alerts)
    acked = sum(a.acked for a in h.alerts)
    per_rule: dict[str, list[int]] = {}
    for a in h.alerts:
        r = per_rule.setdefault(a.rule, [0, 0]); r[0] += 1; r[1] += a.actioned
    loud = sorted(per_rule.items(), key=lambda kv: -kv[1][0])[:20]
    loud_n = sum(v[0] for _, v in loud)
    loud_act = sum(v[1] for _, v in loud)
    return {"alerts": n, "per_month": round(n / 3), "actioned": acted, "precision": round(acted / n, 3),
            "acked": acked, "ack_rate_counted_as_precision": round(acked / n, 3),
            "rules": len(per_rule), "top20_share": round(loud_n / n, 3),
            "top20_precision": round(loud_act / loud_n, 3)}


def change_fail_rate(h: History) -> dict:
    d = h.deploys
    piped = [x for x in d if x.via_pipeline]
    failed = [x for x in piped if x.intervention]
    linked = [x for x in piped if x.incident]
    return {"deploys": len(d), "via_pipeline": len(piped), "outside_pipeline": len(d) - len(piped),
            "change_fail_rate": round(len(failed) / len(piped), 3),
            "incident_linked_only": round(len(linked) / len(piped), 3),
            "rework_rate": round(sum(x.unplanned for x in piped) / len(piped), 3)}


def lead_time(h: History, seed: int = 11) -> dict:
    """Change lead time two ways: from merge to production (what the pipeline sees) and
    from first commit to production (what the DORA delivery metrics mean). The commit and
    merge times are drawn from their own seed so the rest of the history is unchanged."""
    import math, random
    rng = random.Random(seed)
    review = [19 * math.exp(rng.gauss(0, 1.0)) for _ in h.deploys]      # hours, commit to merge
    ship = [5 * math.exp(rng.gauss(0, 0.9)) for _ in h.deploys]         # hours, merge to production
    total = [a + b for a, b in zip(review, ship)]
    q = lambda xs, p: sorted(xs)[int(p * (len(xs) - 1))]
    return {"merge_to_prod_median_h": round(median(ship), 1), "commit_to_prod_median_h": round(median(total), 1),
            "commit_to_prod_p90_h": round(q(total, 0.9), 1), "deploys": len(h.deploys)}


def toil(h: History) -> dict:
    hrs = {"toil": 0.0, "engineering": 0.0, "uncategorised": 0.0}
    for w in h.worklog:
        k = "toil" if w.category in TOIL else ("engineering" if w.category in ENGINEERING else "uncategorised")
        hrs[k] += w.hours
    cat = hrs["toil"] + hrs["engineering"]
    tot = cat + hrs["uncategorised"]
    return {"hours": {k: round(v) for k, v in hrs.items()},
            "toil_share_of_categorised": round(hrs["toil"] / cat, 3),
            "if_uncategorised_all_engineering": round(hrs["toil"] / tot, 3),
            "if_uncategorised_all_toil": round((hrs["toil"] + hrs["uncategorised"]) / tot, 3)}


def incident_cost(h: History, per_min: float) -> dict:
    pay = [i for i in h.incidents if i.payments_path]
    duration = sum(i.mitigated - i.onset for i in pay)
    weighted = sum((i.mitigated - i.onset) * i.impact_fraction for i in pay)
    return {"payments_path_incidents": len(pay), "degraded_minutes": round(duration),
            "full_outage_equivalent_minutes": round(weighted),
            "cost_if_every_minute_full": round(duration * per_min),
            "cost_weighted_by_impact": round(weighted * per_min), "per_minute_usd": per_min}


PAGING = lambda rule: (int(rule.split("-")[1]) >= 20 and int(rule.split("-")[1]) % 40 == 3)


def rota(h: History, engineers: int = 9) -> dict:
    """The on-call rota as a spreadsheet: night pages (00:00 to 07:00) per primary-week.
    Paging rules are a fixed subset (every fortieth rule outside the loud twenty)."""
    nights: dict[int, list] = {}
    for a in h.alerts:
        if not PAGING(a.rule):
            continue
        day, minute = int(a.ts // 1440), a.ts % 1440
        if minute < 420:
            nights.setdefault(day, []).append(a)
    per_night = [len(nights.get(d, [])) for d in range(92)]
    act = [sum(x.actioned for x in nights.get(d, [])) for d in range(92)]
    weeks = {}
    for d in range(92):
        weeks.setdefault(d // 7, []).append(per_night[d])
    eng = {}
    for w, v in weeks.items():
        eng.setdefault(f"sre-{w % engineers:02d}", []).extend(v)
    pages = sum(per_night)
    return {"paging_alerts": sum(PAGING(a.rule) for a in h.alerts), "night_pages": pages,
            "median_pages_per_night": median(per_night), "max_pages_in_a_night": max(per_night),
            "nights_with_3_or_more": sum(x >= 3 for x in per_night), "nights": 92,
            "night_pages_actioned": sum(act), "night_precision": round(sum(act) / pages, 3) if pages else None,
            "per_night": per_night,
            "per_engineer_nights_ge3": {k: sum(x >= 3 for x in v) for k, v in sorted(eng.items())}}


def compute(h: History) -> dict:
    prices = yaml.safe_load((ROOT / "config" / "prices.yaml").read_text())
    return {"mttd": mttd(h), "mttm": mttm(h), "alert_precision": alert_precision(h),
            "change_fail_rate": change_fail_rate(h), "toil": toil(h), "rota": rota(h), "lead_time": lead_time(h), "uncertainty": uncertainty(h),
            "incident_cost": incident_cost(h, prices["kestrel"]["cost_per_minute_payments_degradation"])}


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--inject", choices=["closed-without-cause"])
    p.add_argument("--out", default=str(ROOT.parent / "ch02" / "baseline"))
    a = p.parse_args()
    h = generate()
    tag = "clean"
    injected = []
    if a.inject:
        injected = inject_closed_without_cause(h)
        tag = a.inject
    res = compute(h)
    if injected:
        res["injected"] = {"closed_without_cause": len(injected)}
    out = Path(a.out); out.mkdir(parents=True, exist_ok=True)
    (out / f"baseline-{tag}.json").write_text(json.dumps(res, indent=2))
    print(json.dumps(res, indent=2))


if __name__ == "__main__":
    main()
