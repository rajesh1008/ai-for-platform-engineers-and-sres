"""Appendix S: the operational-readiness checklist as data, an evidence collector and a verdict.

Simulated and constructed throughout (04-code/appS/DECLARED.md). Nothing here touches real infrastructure, calls a model or uses the
network. The collector reads only the Chapter 30 artefacts in this repository and reuses `platform30.py` unchanged. A PASS means "the
artefact exists and is internally consistent", never "a real organisation is ready". Python 3.13 standard library plus PyYAML.
"""
from __future__ import annotations

import copy
import json
import math
import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import platform30 as P

HERE = Path(__file__).resolve().parents[2]                 # 04-code/opslab
CH30 = HERE.parent / "ch30"

PASS, FAIL, NO_EVIDENCE, STALE = "PASS", "FAIL", "NO_EVIDENCE", "STALE"
GO, CONDITIONAL, NO_GO = "GO", "CONDITIONAL", "NO-GO"
RANK = {GO: 2, CONDITIONAL: 1, NO_GO: 0}

DOMAINS = {
    "AUT": "Authority and separation of duties", "CTX": "Context and inputs", "OBJ": "Objectives, budgets and capacity",
    "CHG": "Change, promotion and demotion", "CHK": "Checkers", "REC": "Record and audit",
    "SWT": "The Switch and degraded modes", "TEL": "Telemetry and alerting", "OPS": "People and operations",
}


@dataclass(frozen=True)
class Item:
    id: str
    question: str
    artefact: str
    source: str            # chapter number as text, or an appendix letter
    blocking: bool
    auto: bool             # decided by the Chapter 30 collector
    max_age_days: int | None

    @property
    def domain(self) -> str: return self.id.split("-")[0]
    @property
    def weight(self) -> int: return 3 if self.blocking else 1


def _i(id, q, art, src, blocking, auto, age=None): return Item(id, q, art, src, blocking, auto, age)


CHECKLIST: list[Item] = [
    _i("AUT-01", "Does every principal have an owner, a Switch scope, an objective and a matrix line?", "the registry validated against the Authority Matrix", "30", True, True, 90),
    _i("AUT-02", "Is the never-list written down and does it name the self-widening actions?", "the never-list in the Authority Matrix", "1", True, True, 90),
    _i("AUT-03", "Are duties separated: no self-check, no mutual check, no approver accountable for the proposer, no administrator of the Record who owns a recorded principal?", "the separation-of-duties validator", "30", True, True, 90),
    _i("AUT-04", "Is every pivot (a non-compensable action) at tier 3, by a named person, never by an agent?", "the matrix lines for non-compensable actions", "28", True, True, 90),
    _i("AUT-05", "Does every checker chain end at a root of trust within three hops?", "`checks`, `audited_by` and `roots_of_trust` in the matrix", "30", True, True, 90),
    _i("CTX-01", "Is there a freshness Bound on every Service Graph read, and is it enforced?", "the Context Builder's freshness Bound and its test", "4", True, False, 90),
    _i("CTX-02", "Do the Context Builder's credentials allow reads only?", "the credential policy and a denied-write test", "3", True, False, 90),
    _i("CTX-03", "Is the telemetry convention pinned and content capture off by default?", "the span validator against the pinned conventions", "29", False, True, 90),
    _i("CTX-04", "Can untrusted text (tickets, logs, pages) reach a tool argument without passing a Bound?", "the injection test for each tool", "3", True, False, 90),
    _i("OBJ-01", "Is each platform objective no higher than the product of its serial dependencies?", "the objective validator", "30", True, True, 90),
    _i("OBJ-02", "What happens when the platform's error budget is spent, and has it been rehearsed?", "the budget policy: every agent to tier 2 until the window resets", "17", True, True, 90),
    _i("OBJ-03", "Can the people at the Approval Desk keep up (utilisation below 0.8, queue wait within the declared limit)?", "the desk capacity figures and the Erlang C calculation", "30", True, True, 30),
    _i("OBJ-04", "Is the cost of an investigation tracked against the value of what it resolves?", "the unit-cost report", "17", False, False, 90),
    _i("CHG-01", "Does promotion to tier 4 require at least 299 clean executions and a person's approval?", "the promotion rule and the promotion ledger", "30", True, True, 90),
    _i("CHG-02", "Is demotion automatic on the first Bound breach or failed compensation?", "the demotion rule and its test", "30", True, True, 90),
    _i("CHG-03", "Is every release staged by tier, with a tested rollback?", "the staged-release plan and a rollback rehearsal", "15", True, False, 90),
    _i("CHG-04", "Does a change of checker model require recalibration and a period of sentinels before it gates?", "the `change_checker_model` line", "30", True, True, 90),
    _i("CHK-01", "Is each checker's miss rate measured on the proposer's own errors, with an interval?", "a human audit of real Proposals with a Wilson bound", "29", True, True, 90),
    _i("CHK-02", "Does a judge of the proposer's own model family gate only alongside a deterministic checker?", "the release-plan rule", "30", True, True, 90),
    _i("CHK-03", "Do sentinels watch each gating checker, with an alarm whose false-alarm rate is within its declared ceiling?", "the sentinel schedule and the alarm's measured false-alarm rate", "30", True, True, 90),
    _i("CHK-04", "Do the check suites catch seeded faults (a mutation score), and are weak checks refused?", "the mutation harness and its admission rule", "30", False, True, 90),
    _i("CHK-05", "Can a principal change the checker that grades it?", "`tune_own_checker` on the never-list; checker changes at tier 3", "30", True, True, 90),
    _i("REC-01", "Does the Action Record verify end to end as a hash chain?", "a chain verification run", "2", True, True, 30),
    _i("REC-02", "Are heads anchored at least hourly in a store owned by someone who owns no recorded principal?", "the anchor schedule and the store's owner", "30", True, True, 90),
    _i("REC-03", "Does every step have an intent, an outcome, a tier and a Bound, with any pivot last and signed for?", "the record validator", "28", True, True, 30),
    _i("REC-04", "Is there a retention period and a legal-hold procedure for the Record?", "the retention policy", "21", False, False, 365),
    _i("SWT-01", "Is there a Switch scope for every principal, for the platform and for the checkers, and does checking continue when it is engaged?", "the Switch test", "20", True, True, 90),
    _i("SWT-02", "Has the Switch been engaged in an exercise in the last 90 days?", "the game-day record", "21", True, False, 90),
    _i("SWT-03", "Is the degraded mode (no model, or a local model) documented and exercised?", "the degraded-mode runbook and an exercise record", "20", True, False, 180),
    _i("SWT-04", "Can an agent release a Switch?", "`release_switch_as_agent` on the never-list; `release_switch` not an agent action", "20", True, True, 90),
    _i("TEL-01", "Does every span and metric follow one convention at a pinned version?", "the telemetry validator", "29", False, True, 90),
    _i("TEL-02", "Is there a multiwindow burn-rate alert for every objective?", "the alert rules (Appendix T)", "T", True, False, 90),
    _i("TEL-03", "Is the active-series count under budget, with no unbounded label?", "the metric catalogue and its cardinality check", "T", False, False, 90),
    _i("TEL-04", "Does the loss of telemetry itself raise an alert?", "an `absent()` rule for every indicator", "T", True, False, 90),
    _i("OPS-01", "Is there an on-call rota with named deputies for the platform and for the Approval Desk?", "the rota", "21", True, False, 30),
    _i("OPS-02", "Has an incident caused by an AI system been drilled in the last 180 days?", "the drill report", "23", True, False, 180),
    _i("OPS-03", "Does every tier-4 action class have a runbook and an owner?", "the runbook index", "5", True, False, 90),
    _i("OPS-04", "Are Approval Desk reviewers trained and rostered, with review time measured?", "the training record and the review-time distribution", "10", False, False, 180),
    _i("OPS-05", "Has the Action Record store been restored from backup in an exercise?", "the restore exercise report", "21", True, False, 365),
    _i("OPS-06", "Is there a provider exit plan and an inventory of pinned models and dependencies?", "the exit plan and the inventory", "20", False, False, 180),
]
BY_ID = {i.id: i for i in CHECKLIST}
SOURCE_OK = re.compile(r"^(?:[1-9]|[12][0-9]|30|[A-T])$")


def now_utc() -> datetime: return datetime.now(timezone.utc)


# ---------------------------------------------------------------------------------------------- evidence and verdict
def ev(status: str, ts: datetime | None, source: str = "") -> dict:
    return {"status": status, "ts": ts, "source": source}


def effective_status(item: Item, e: dict | None, now: datetime) -> str:
    """NO_EVIDENCE if nothing was supplied; STALE if older than the item's maximum age (equal to the maximum is fresh)."""
    if not e or e.get("status") not in (PASS, FAIL): return NO_EVIDENCE
    if e["status"] == FAIL: return FAIL
    if item.max_age_days is not None:
        if e.get("ts") is None: return NO_EVIDENCE
        if now - e["ts"] > timedelta(days=item.max_age_days): return STALE
    return PASS


def evaluate(bundle: dict[str, dict], now: datetime) -> dict[str, str]:
    return {i.id: effective_status(i, bundle.get(i.id), now) for i in CHECKLIST}


def verdict(statuses: dict[str, str]) -> str:
    """The gate. Weights play no part in it."""
    blocking_bad = [i for i in CHECKLIST if i.blocking and statuses[i.id] != PASS]
    if blocking_bad: return NO_GO
    return GO if all(s == PASS for s in statuses.values()) else CONDITIONAL


def score(statuses: dict[str, str]) -> float:
    """A tracking figure: weighted share of PASS. It never decides the verdict (S7)."""
    return sum(i.weight for i in CHECKLIST if statuses[i.id] == PASS) / sum(i.weight for i in CHECKLIST)


def summary(statuses: dict[str, str]) -> dict:
    c = {s: sum(1 for v in statuses.values() if v == s) for s in (PASS, FAIL, NO_EVIDENCE, STALE)}
    by_dom = {d: {s: sum(1 for i in CHECKLIST if i.domain == d and statuses[i.id] == s) for s in (PASS, FAIL, NO_EVIDENCE, STALE)} for d in DOMAINS}
    return {"counts": c, "by_domain": by_dom, "verdict": verdict(statuses), "score": round(score(statuses), 4)}


# ---------------------------------------------------------------------------------------------- calculations (S6)
def error_budget_minutes(objective: float, days: int = 30) -> float:
    return round((1 - objective) * days * 24 * 60, 6)


def desk_ok(lam_h: float, mean_min: float, servers: int, max_util: float = 0.8, max_wait_min: float = 15.0) -> dict:
    mu = 60.0 / mean_min; rho = lam_h / (servers * mu)
    wq = P.erlang_c_wq(lam_h, mean_min, servers) * 60 if rho < 1 else math.inf
    return {"rho": round(rho, 4), "wq_min": wq, "ok": rho < max_util and wq <= max_wait_min}


# ---------------------------------------------------------------------------------------------- the collector
def load_inputs() -> dict:
    """Read the Chapter 30 artefacts (read-only)."""
    rows = [json.loads(l) for l in (CH30 / "action-record-ch30.jsonl").read_text().splitlines() if l.strip()]
    return {"matrix": P.load_matrix(), "report": json.loads((CH30 / "report.json").read_text()), "rows": rows,
            "desk": {"lam_h": 12, "mean_min": 6, "servers": 2, "ts": None}, "ledger": None, "chain": None}


def _report_ts(report: dict) -> datetime:
    return datetime.strptime(report["generated"].replace(" IST", ""), "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone(timedelta(hours=5, minutes=30)))


def collect(inp: dict, now: datetime) -> dict[str, dict]:
    """Decide the automated items from `inp`. Items that need organisational facts are not touched (they stay NO_EVIDENCE)."""
    m, rep, rows = inp["matrix"], inp["report"], inp["rows"]
    res = rep["results"]; rts = _report_ts(rep); out: dict[str, dict] = {}
    def put(i, ok, ts, src): out[i] = ev(PASS if ok else FAIL, ts, src)
    def rp(cid): return bool(res.get(cid, {}).get("passed"))

    put("AUT-01", P.validate_registry(m) == [], now, "platform30.validate_registry on the matrix")
    put("AUT-02", {"tune_own_checker", "widen_own_bound", "approve_own_promotion", "edit_action_record"} <= set(m["never"]), now, "matrix never-list")
    put("AUT-03", P.validate_sod(m) == [], now, "platform30.validate_sod")
    piv = [a for a, d in m["actions"].items() if d.get("compensable") is False]
    put("AUT-04", bool(piv) and all(m["actions"][a]["tier"] == 3 and m["actions"][a].get("agent") is False and m["actions"][a].get("approver") for a in piv), now, f"non-compensable actions: {piv}")
    put("AUT-05", P.validate_roots(m) == [], now, "platform30.validate_roots")
    put("CTX-03", rp("A4"), rts, "Chapter 30 check A4")
    put("OBJ-01", rp("A2") and P.validate_objective(P.COMPONENTS, 0.99) == [] and P.validate_objective(P.COMPONENTS, 0.995) != [], rts, "Chapter 30 check A2 and platform30.validate_objective")
    put("OBJ-02", rp("B3"), rts, "Chapter 30 check B3")
    d = inp["desk"]; dk = desk_ok(d["lam_h"], d["mean_min"], d["servers"])
    put("OBJ-03", dk["ok"], d["ts"] or now, f"desk figures {d}: {dk}")
    bound = m["actions"].get("promote_action_class", {}).get("bound", "")
    led = inp.get("ledger"); need = P.n_for_bound(0.01)
    ledger_ok = True if led is None else all(x["clean"] >= need for x in led)
    put("CHG-01", rp("B1") and f">= {need}" in bound and ledger_ok, now, f"B1, the matrix bound ({bound!r}) and the ledger ({'none supplied' if led is None else led})")
    dm = m["actions"].get("demote_action_class", {})
    put("CHG-02", rp("B2") and dm.get("tier") == 4 and "automatic" in dm.get("bound", ""), rts, "Chapter 30 check B2 and the matrix line")
    put("CHG-04", "recalibration" in m["actions"].get("change_checker_model", {}).get("bound", "") and m["actions"]["change_checker_model"]["tier"] == 3, now, "matrix line change_checker_model")
    put("CHK-01", rp("D1") and rp("D2"), rts, "Chapter 30 checks D1 and D2")
    put("CHK-02", rp("C3"), rts, "Chapter 30 check C3")
    put("CHK-03", rp("D3"), rts, "Chapter 30 check D3 (the hourly sentinel alarm's false-alarm rate against its ceiling)")
    put("CHK-04", rp("E1"), rts, "Chapter 30 check E1")
    put("CHK-05", rp("E2") and "tune_own_checker" in m["never"], rts, "Chapter 30 check E2 and the never-list")
    entries = [{k: v for k, v in r.items()} for r in rows]
    chained = inp.get("chain") or P.chain(entries)
    put("REC-01", P.verify(chained), now, f"{len(chained)} entries re-chained and verified (or the supplied chain)")
    rec = m["record"]; audit_owns = [p["name"] for p in m["principals"] if p["owner"] == rec["anchor_owner"]]
    put("REC-02", rec["anchor_every_h"] <= 1 and not audit_owns, now, f"anchor every {rec['anchor_every_h']} h in {rec['anchor_store']} owned by {rec['anchor_owner']}")
    put("REC-03", P.validate_record(rows, m) == [], now, "platform30.validate_record on the rows")
    put("SWT-01", rp("F2"), rts, "Chapter 30 check F2")
    put("SWT-04", "release_switch_as_agent" in m["never"] and m["actions"].get("release_switch", {}).get("agent") is False, now, "never-list and matrix line release_switch")
    put("TEL-01", rp("A4"), rts, "Chapter 30 check A4")
    return out


def clean_fixture(now: datetime) -> dict[str, dict]:
    """A CONSTRUCTED bundle in which everything passes: the collector on a copy of the Chapter 30 report with D3 declared passed (a
    declared fixture, not a measurement), and every manual item supplied as PASS today."""
    inp = load_inputs(); inp = copy.deepcopy(inp)
    inp["report"]["results"]["D3"]["passed"] = True
    b = collect(inp, now)
    for i in CHECKLIST:
        if not i.auto: b[i.id] = ev(PASS, now, "constructed fixture")
    return b


def real_bundle(now: datetime) -> dict[str, dict]:
    return collect(load_inputs(), now)
