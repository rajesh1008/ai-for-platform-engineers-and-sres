"""Chapter 21, first movement: the agent in the register (steps D1 to D4 in 04-code/ch21/DECLARED.md, written
23:30 IST 16 November 2026 before this code).

Real: git (a repository of agent configuration, real commits, a pre-merge check run as its own process over
`git diff`), the Chapter 20 provider stand-ins over real sockets, zoneinfo with the system tz database, jsonschema.
Synthetic (seed 2026): the estate, providers, contracts, functions, incident records and the recovery-time model."""
from __future__ import annotations

import calendar
import csv
import datetime as dt
import io
import json
import math
import os
import random
import subprocess
import sys
from pathlib import Path
from zoneinfo import ZoneInfo


DUB, UTC = ZoneInfo("Europe/Dublin"), dt.timezone.utc
SCRATCH = Path(os.environ.get("OPSLAB_SCRATCH21", "/workspace/tmp-sre-book/ch21"))

FUNCTIONS = {"F1": ("card authorisation", True), "F2": ("settlement and ledger", True),
             "F3": ("merchant onboarding", False), "F4": ("internal reporting", False)}
PROVIDERS = {"P1": ("model provider A", "AWS"), "P2": ("model provider B", "Google Cloud"),
             "P3": ("observability vendor", "AWS"), "P4": ("AWS", None), "P5": ("Google Cloud", None),
             "P6": ("code-hosting vendor", None)}
MODELS = {"P1": {"ids": ["kestrel-large-2026-03"], "aliases": {"kestrel-large-latest": "kestrel-large-2026-03"}},
          "P2": {"ids": ["other-medium"], "aliases": {}}}
ESTATE = {
    "triage": {"deps": [("P1", "model"), ("P2", "model"), ("P3", "telemetry"), ("P3", "tools"), ("P4", "hosting")], "functions": ["F1", "F2"]},
    "investigation": {"deps": [("P1", "model"), ("P2", "model"), ("P3", "telemetry"), ("P3", "tools"), ("P4", "hosting")], "functions": ["F1", "F2"]},
    "remediation": {"deps": [("P1", "model"), ("P4", "hosting"), ("P5", "hosting")], "functions": ["F1", "F2"]},
    "comms-drafter": {"deps": [("P2", "model"), ("P5", "hosting")], "functions": ["F1"]},
    "iac-reviewer": {"deps": [("P1", "model"), ("P6", "code"), ("P5", "hosting")], "functions": ["F1", "F2", "F3"]},
    "cost": {"deps": [("P2", "model"), ("P4", "billing"), ("P5", "billing")], "functions": ["F4"]},
    "change-risk": {"deps": [("P1", "model"), ("P6", "code"), ("P4", "hosting")], "functions": ["F1", "F2"]},
    "postmortem-drafter": {"deps": [("P2", "model"), ("P3", "telemetry"), ("P5", "hosting")], "functions": ["F4"]},
}
AGENT_MODELS = {"triage": [("P1", "kestrel-large-2026-03"), ("P2", "other-medium")],
                "investigation": [("P1", "kestrel-large-2026-03"), ("P2", "other-medium")],
                "remediation": [("P1", "kestrel-large-2026-03")], "comms-drafter": [("P2", "other-medium")],
                "iac-reviewer": [("P1", "kestrel-large-2026-03")], "cost": [("P2", "other-medium")],
                "change-risk": [("P1", "kestrel-large-latest")], "postmortem-drafter": [("P2", "other-medium")]}
OWNERS = {a: {"owner_team": ("platform-agents" if a not in ("cost", "iac-reviewer") else ("finops" if a == "cost" else "platform-iac")),
                "can_disable": "incident commander on call, or the owning team's on-call, by the agent's feature flag"} for a in ESTATE}
OLD_REGISTER = {("P1", "model"), ("P3", "telemetry"), ("P4", "hosting"), ("P5", "hosting")}
SUBST = {"model": "medium", "telemetry": "low", "tools": "medium", "hosting": "low", "code": "medium", "billing": "high"}
IMPACT = {"model": "medium", "telemetry": "high", "tools": "medium", "hosting": "high", "code": "low", "billing": "low"}

SCHEMA = {
    "contract": {"type": "object", "required": ["contract_ref", "provider_id", "provider_name", "notice_days", "governing_law"],
                 "properties": {"contract_ref": {"type": "string", "pattern": "^KST-C-[0-9]{3}$"}, "provider_id": {"enum": list(PROVIDERS)},
                                "provider_name": {"type": "string"}, "notice_days": {"type": "integer", "minimum": 0},
                                "governing_law": {"enum": ["IE"]}}, "additionalProperties": False},
    "service": {"type": "object", "required": ["service_id", "contract_ref", "agent", "provider_id", "service_type", "functions", "supports_cif"],
                "properties": {"service_id": {"type": "string", "pattern": "^KST-S-[0-9]{3}$"}, "contract_ref": {"type": "string"},
                               "agent": {"enum": list(ESTATE)}, "provider_id": {"enum": list(PROVIDERS)},
                               "service_type": {"enum": list(SUBST)}, "functions": {"type": "array", "items": {"enum": list(FUNCTIONS)}, "minItems": 1},
                               "supports_cif": {"type": "boolean"}, "model_ids": {"type": "array", "items": {"type": "string"}}},
                "additionalProperties": False},
    "chain": {"type": "object", "required": ["contract_ref", "rank", "provider_name"],
              "properties": {"contract_ref": {"type": "string"}, "rank": {"enum": [1, 2]}, "provider_name": {"type": "string"}},
              "additionalProperties": False},
    "assessment": {"type": "object", "required": ["service_id", "substitutability", "exit_plan_ref", "last_test", "discontinuation_impact"],
                   "properties": {"service_id": {"type": "string"}, "substitutability": {"enum": ["low", "medium", "high"]},
                                  "exit_plan_ref": {"type": "string", "minLength": 1}, "last_test": {"type": "string", "format": "date", "pattern": "^2026-[0-9]{2}-[0-9]{2}$"},
                                  "discontinuation_impact": {"enum": ["low", "medium", "high"]}}, "additionalProperties": False},
}


def register():
    """D1: generate the register from the estate. Deterministic."""
    contracts, chain, services, assess = [], [], [], []
    ref = {}
    for i, (pid, (name, host)) in enumerate(PROVIDERS.items(), 1):
        ref[pid] = f"KST-C-{i:03d}"
        contracts.append({"contract_ref": ref[pid], "provider_id": pid, "provider_name": name, "notice_days": 90, "governing_law": "IE"})
        chain.append({"contract_ref": ref[pid], "rank": 1, "provider_name": name})
        if host:
            chain.append({"contract_ref": ref[pid], "rank": 2, "provider_name": host})
    n = 0
    for agent, a in ESTATE.items():
        for pid, st in a["deps"]:
            n += 1
            cif = any(FUNCTIONS[f][1] for f in a["functions"])
            row = {"service_id": f"KST-S-{n:03d}", "contract_ref": ref[pid], "agent": agent, "provider_id": pid,
                   "service_type": st, "functions": a["functions"], "supports_cif": cif}
            if st == "model":
                row["model_ids"] = sorted(m for p, m in AGENT_MODELS[agent] if p == pid)
            services.append(row)
            if cif:
                assess.append({"service_id": row["service_id"], "substitutability": SUBST[st], "exit_plan_ref": f"runbooks/exit/{pid}-{st}.md",
                               "last_test": "2026-10-14", "discontinuation_impact": IMPACT[st]})
    return {"contracts": contracts, "chain": chain, "services": services, "assessments": assess, "models": MODELS}


def to_csv(rows):
    buf = io.StringIO()
    keys = sorted({k for r in rows for k in r})
    w = csv.DictWriter(buf, keys, lineterminator="\n")
    w.writeheader()
    for r in rows:
        w.writerow({k: (";".join(v) if isinstance(v, list) else v) for k, v in r.items()})
    return buf.getvalue()


def write_register(reg, d: Path):
    d.mkdir(parents=True, exist_ok=True)
    for k in ("contracts", "chain", "services", "assessments"):
        (d / f"{k}.csv").write_text(to_csv(reg[k]))
    (d / "owners.csv").write_text(to_csv([{"agent": a, **o} for a, o in OWNERS.items()]))
    (d / "register.json").write_text(json.dumps(reg, indent=1, sort_keys=True))
    return (d / "register.json").read_bytes() + b"".join((d / f"{k}.csv").read_bytes() for k in ("contracts", "chain", "services", "assessments"))


def D1(outdir: Path):
    import jsonschema
    reg = register()
    b1 = write_register(reg, outdir / "register")
    b2 = write_register(register(), SCRATCH / "register-again")
    errors = []
    kind = {"contracts": "contract", "chain": "chain", "services": "service", "assessments": "assessment"}
    for k, s in kind.items():
        v = jsonschema.Draft202012Validator(SCHEMA[s])
        for r in reg[k]:
            errors += [f"{k}: {e.message}" for e in v.iter_errors(r)]
    pairs = [(a, p, st) for a, x in ESTATE.items() for p, st in x["deps"]]
    rows = {(r["agent"], r["provider_id"], r["service_type"]) for r in reg["services"]}
    cif_rows = [r for r in reg["services"] if r["supports_cif"]]
    assessed = {a["service_id"] for a in reg["assessments"] if all(a.get(f) for f in ("substitutability", "exit_plan_ref", "last_test", "discontinuation_impact"))}
    cif_agents = sorted({r["agent"] for r in cif_rows})
    conc = {}
    for c in reg["chain"]:
        conc.setdefault(c["provider_name"], []).append((c["contract_ref"], c["rank"]))
    old_names = sorted({p for p, _ in OLD_REGISTER})
    missing = [r for r in reg["services"] if (r["provider_id"], r["service_type"]) not in OLD_REGISTER]
    return {"pairs": len(pairs), "rows": len(reg["services"]), "coverage": round(len(rows & set(pairs)) / len(pairs), 4),
            "cif_rows": len(cif_rows), "cif_rows_assessed": sum(r["service_id"] in assessed for r in cif_rows),
            "schema_errors": errors, "identical": b1 == b2, "cif_agents": cif_agents, "n_cif_agents": len(cif_agents),
            "aws_chains": conc.get("AWS", []), "concentration": {k: len(v) for k, v in conc.items()},
            "old_providers": old_names, "old_missing_providers": sorted(set(PROVIDERS) - set(old_names)),
            "old_missing_rows": len(missing), "old_missing_by_type": sorted({f"{r['provider_id']}:{r['service_type']}" for r in missing}),
            "contracts": len(reg["contracts"]), "assessments": len(reg["assessments"])}


# ---------------- D2: vendor change without a register update ----------------

def git(repo, *args, check=True):
    env = dict(os.environ, GIT_AUTHOR_NAME="lab", GIT_AUTHOR_EMAIL="lab@example.invalid", GIT_COMMITTER_NAME="lab",
               GIT_COMMITTER_EMAIL="lab@example.invalid", GIT_AUTHOR_DATE="2026-11-16T23:40:00+05:30",
               GIT_COMMITTER_DATE="2026-11-16T23:40:00+05:30", GIT_CONFIG_GLOBAL="/dev/null", GIT_CONFIG_SYSTEM="/dev/null")
    r = subprocess.run(["git", "-C", str(repo), *args], env=env, capture_output=True, text=True)
    if check and r.returncode:
        raise RuntimeError(r.stderr)
    return r.stdout.strip()


def reg_models_doc():
    """The register's view used by both checks: agent -> provider -> allowed model ids (aliases resolved)."""
    doc = {"agents": {}, "providers": {p: {"ids": m["ids"], "aliases": m["aliases"]} for p, m in MODELS.items()}}
    for a, ms in AGENT_MODELS.items():
        doc["agents"][a] = sorted({p for p, _ in ms})
    return doc


def setup_repo(repo: Path):
    if repo.exists():
        subprocess.run(["rm", "-rf", str(repo)], check=True)
    (repo / "agents").mkdir(parents=True)
    (repo / "register").mkdir()
    git(repo, "init", "-q", "-b", "main")
    for a, ms in AGENT_MODELS.items():
        (repo / "agents" / f"{a}.json").write_text(json.dumps({"agent": a, "rungs": [{"provider": p, "model": m} for p, m in ms]}, indent=1) + "\n")
    (repo / "register" / "models.json").write_text(json.dumps(reg_models_doc(), indent=1, sort_keys=True) + "\n")
    git(repo, "add", "-A"); git(repo, "commit", "-q", "-m", "estate and register")
    return git(repo, "rev-parse", "HEAD")


def run_check(repo, base, head):
    r = subprocess.run([sys.executable, "-m", "opslab.regcheck21", str(repo), base, head], capture_output=True, text=True,
                       env=dict(os.environ, PYTHONPATH=str(Path(__file__).resolve().parents[1])))
    return r.returncode, r.stdout.strip()


def D2(P1):
    """P1 is a started Chapter 20 provider stand-in (opslab.deg20.Provider) playing model provider A."""
    from . import deg20
    repo = SCRATCH / "estate-repo"
    base = setup_repo(repo)
    out = {}
    # (i) new provider for the investigation agent's secondary, no register change
    git(repo, "checkout", "-q", "-b", "move-secondary")
    p = repo / "agents" / "investigation.json"
    cfg = json.loads(p.read_text()); cfg["rungs"][1] = {"provider": "P7", "model": "c-reasoner-1"}
    p.write_text(json.dumps(cfg, indent=1) + "\n")
    git(repo, "commit", "-q", "-am", "investigation: move secondary to provider C")
    h1 = git(repo, "rev-parse", "HEAD")
    rc1, msg1 = run_check(repo, base, h1)
    rp = repo / "register" / "models.json"
    doc = json.loads(rp.read_text())
    doc["providers"]["P7"] = {"ids": ["c-reasoner-1"], "aliases": {}}
    doc["agents"]["investigation"] = sorted(set(doc["agents"]["investigation"]) - {"P2"} | {"P7"})
    rp.write_text(json.dumps(doc, indent=1, sort_keys=True) + "\n")
    git(repo, "commit", "-q", "-am", "register: add provider C for investigation")
    h2 = git(repo, "rev-parse", "HEAD")
    rc2, msg2 = run_check(repo, base, h2)
    out["i"] = {"rc_without_register": rc1, "message": msg1, "rc_with_register": rc2, "message_after": msg2,
                "commits": [base[:12], h1[:12], h2[:12]]}
    # (ii) alias moves at the provider; git unchanged; runtime check C2
    git(repo, "checkout", "-q", "main")
    head = git(repo, "rev-parse", "HEAD")
    rc3, msg3 = run_check(repo, base, head)
    allowed = set(MODELS["P1"]["ids"])
    seen, flagged_at = [], None
    for day in range(1, 21):
        if day == 11:
            P1.control(alias={"kestrel-large-latest": "kestrel-large-2026-09"})
        else:
            P1.control(alias={"kestrel-large-latest": "kestrel-large-2026-09" if day > 11 else "kestrel-large-2026-03"})
        kind, payload, _ = deg20.call(P1.url, {"model": "kestrel-large-latest", "step": "plan", "nonce": f"c2-{day}",
                                               "incident": {"id": f"CR-{day}", "type": "config-drift"}})
        served = payload.get("model") if payload else None
        seen.append({"day": day, "kind": kind, "served": served})
        if flagged_at is None and served not in allowed:
            flagged_at = {"day": day, "served": served}
    P1.control(alias={})
    out["ii"] = {"c1_rc": rc3, "c1_message": msg3, "c2_flag": flagged_at, "first_move_day": 11, "calls": len(seen),
                 "served_models": sorted({s["served"] for s in seen if s["served"]})}
    # (iii) hosting change at P1, notice only: no config change, nothing in the response changes
    notice = SCRATCH / "notice-P1.txt"
    notice.write_text("Notice to contract owner: from 1 January 2027 the service will be hosted on another cloud provider.\n")
    rc4, msg4 = run_check(repo, base, head)
    kind, payload, _ = deg20.call(P1.url, {"model": "kestrel-large-2026-03", "step": "plan", "nonce": "c2-host",
                                           "incident": {"id": "CR-host", "type": "config-drift"}})
    c2_iii = payload.get("model") not in allowed if payload else True
    out["iii"] = {"c1_rc": rc4, "c2_flag": c2_iii, "notice_file": notice.name}
    return out


# ---------------- D3: classification and the reporting clock ----------------

BANK_HOLIDAYS_IE_2026 = {dt.date(2026, 1, 1), dt.date(2026, 2, 2), dt.date(2026, 3, 17), dt.date(2026, 4, 6), dt.date(2026, 5, 4),
                         dt.date(2026, 6, 1), dt.date(2026, 8, 3), dt.date(2026, 10, 26), dt.date(2026, 12, 25), dt.date(2026, 12, 26)}


def T(s):
    """Local Dublin time from 'YYYY-MM-DD HH:MM' (fold=0) or an explicit offset."""
    if "+" in s[10:] or s.endswith("Z"):
        return dt.datetime.fromisoformat(s).astimezone(DUB)
    return dt.datetime.fromisoformat(s).replace(tzinfo=DUB)


INCIDENTS = [
    {"id": "I1", "aware": "2026-01-20 09:12", "classified": "2026-01-20 10:05", "function": "F1", "clients_pct": 15, "downtime_h": 3.0, "cause": "deploy-regression"},
    {"id": "I2", "aware": "2026-02-11 14:30", "classified": "2026-02-11 15:10", "function": "F1", "downtime_h": 70 / 60, "cause": "model-provider-outage", "agent": True},
    {"id": "I3", "aware": "2026-04-02 11:00", "classified": "2026-04-02 11:45", "function": "F2", "tx_pct": 8, "economic_eur": 30000, "downtime_h": 40 / 60, "cause": "agent-pool-restart", "agent": True},
    {"id": "I4", "aware": "2026-06-09 16:20", "classified": "2026-06-09 17:00", "function": "F2", "tx_pct": 7, "economic_eur": 80000, "downtime_h": 35 / 60, "cause": "agent-pool-restart", "agent": True},
    {"id": "I5", "aware": "2026-06-30 08:40", "classified": "2026-06-30 09:30", "function": "F1", "malicious_access": True, "cause": "tool-server-token"},
    {"id": "I6", "aware": "2026-07-14 07:00", "classified": "2026-07-15 08:00", "function": "F4", "duration_h": 30, "cause": "warehouse-job"},
    {"id": "I7", "aware": "2026-08-18 12:00", "classified": "2026-08-18 13:20", "function": "F1", "clients_pct": 4, "downtime_h": 1.5, "member_states": 2, "economic_eur": 120000, "cause": "dns-failure"},
    {"id": "I8", "aware": "2026-09-03 10:10", "classified": "2026-09-03 10:40", "function": "F1", "clients_pct": 12, "downtime_h": 50 / 60, "cause": "dns-failure-2"},
    {"id": "I9", "aware": "2026-09-22 06:00", "classified": "2026-09-22 07:15", "function": "F1", "downtime_h": 2.5, "reputational": True, "cause": "cert-expiry"},
    {"id": "I10", "aware": "2026-03-14 23:10", "classified": "2026-03-15 01:30", "function": "F1", "clients_n": 120000, "downtime_h": 2.2, "cause": "pool-exhaustion"},
    {"id": "I11", "aware": "2026-10-24T10:00+01:00", "classified": "2026-10-25T08:30+00:00", "function": "F2", "tx_pct": 11, "downtime_h": 3.0, "cause": "disk-full"},
    {"id": "I12", "aware": "2026-11-02 09:00", "classified": "2026-11-02 12:00", "function": "F1", "duration_h": 240, "cause": "model-alias-change", "agent": True},
]
INTENDED_MAJOR = {"I1", "I4", "I5", "I7", "I9", "I10", "I11"}


def thresholds(x):
    """Article 9 thresholds other than malicious access, as I read them [VERIFY]."""
    cif = FUNCTIONS[x["function"]][1]
    met = []
    if x.get("clients_pct", 0) > 10 or x.get("clients_n", 0) > 100000 or x.get("tx_pct", 0) > 10:
        met.append("clients, counterparts and transactions")
    if x.get("reputational"):
        met.append("reputational impact")
    if x.get("duration_h", 0) > 24 or (cif and x.get("downtime_h", 0) > 2):
        met.append("duration and service downtime")
    if x.get("member_states", 1) >= 2:
        met.append("geographical spread")
    if x.get("data_loss"):
        met.append("data losses")
    if x.get("economic_eur", 0) > 100000:
        met.append("economic impact")
    return met


def classify(incs):
    out, by_cause = {}, {}
    for x in sorted(incs, key=lambda i: T(i["aware"])):
        critical = FUNCTIONS[x["function"]][1]
        met = thresholds(x)
        major = critical and (x.get("malicious_access", False) or len(met) >= 2)
        why = "malicious unauthorised access" if (critical and x.get("malicious_access")) else (", ".join(met) if major else "")
        rec = {"critical": critical, "thresholds": met, "major": major, "why": why, "recurring_with": None}
        prev = [p for p in by_cause.get(x["cause"], []) if (T(x["aware"]) - T(p["aware"])).days <= 183]
        if not major and prev and critical:
            agg = {"function": x["function"]}
            for k in ("clients_pct", "clients_n", "tx_pct", "economic_eur"):
                agg[k] = sum(p.get(k, 0) for p in prev) + x.get(k, 0)
            agg["downtime_h"] = max([p.get("downtime_h", 0) for p in prev] + [x.get("downtime_h", 0)])
            m2 = thresholds(agg)
            if len(m2) >= 2:
                rec.update(major=True, why="recurring: " + ", ".join(m2), recurring_with=[p["id"] for p in prev])
        out[x["id"]] = rec
        by_cause.setdefault(x["cause"], []).append(x)
    return out


def working_relief(t_local):
    """Article 5(4): a deadline on a weekend day or bank holiday moves to noon of the next working day."""
    d = t_local.date()
    if d.weekday() < 5 and d not in BANK_HOLIDAYS_IE_2026:
        return t_local
    d += dt.timedelta(days=1)
    while d.weekday() >= 5 or d in BANK_HOLIDAYS_IE_2026:
        d += dt.timedelta(days=1)
    return dt.datetime(d.year, d.month, d.day, 12, 0, tzinfo=DUB)


def add_month(t_local):
    y, m = (t_local.year + (t_local.month // 12), t_local.month % 12 + 1)
    day = min(t_local.day, calendar.monthrange(y, m)[1])
    return t_local.replace(year=y, month=m, day=day, fold=0)


def deadlines(x, important_entity=True):
    a, c = T(x["aware"]).astimezone(UTC), T(x["classified"]).astimezone(UTC)
    init = c + dt.timedelta(hours=4) if c > a + dt.timedelta(hours=24) else min(c + dt.timedelta(hours=4), a + dt.timedelta(hours=24))
    init_l = init.astimezone(DUB)
    init_due = init_l if important_entity else working_relief(init_l)
    inter = (init_due.astimezone(UTC) + dt.timedelta(hours=72)).astimezone(DUB)
    inter_due = inter if important_entity else working_relief(inter)
    final = working_relief(add_month(inter_due))
    naive_a = dt.datetime.fromisoformat(T(x["aware"]).strftime("%Y-%m-%d %H:%M"))
    naive_c = dt.datetime.fromisoformat(T(x["classified"]).strftime("%Y-%m-%d %H:%M"))
    naive_init = min(naive_c + dt.timedelta(hours=4), naive_a + dt.timedelta(hours=24))
    f = lambda t: t.strftime("%Y-%m-%d %H:%M %Z")
    return {"initial": f(init_due), "initial_no_relief": f(init_l), "initial_with_relief": f(working_relief(init_l)),
            "intermediate": f(inter_due), "final": f(final), "naive_initial_wall_clock": naive_init.strftime("%Y-%m-%d %H:%M"),
            "naive_late_min": round((naive_init.replace(tzinfo=DUB).astimezone(UTC) - init).total_seconds() / 60) if naive_init.replace(tzinfo=DUB).utcoffset() is not None else None}


def D3():
    cls = classify(INCIDENTS)
    match = sum(cls[i]["major"] == (i in INTENDED_MAJOR) for i in cls)
    agent_inc = {i["id"]: cls[i["id"]] for i in INCIDENTS if i.get("agent")}
    dl = {i["id"]: deadlines(i) for i in INCIDENTS if cls[i["id"]]["major"]}
    return {"classification": cls, "match": match, "of": len(INCIDENTS), "agent_incidents": agent_inc,
            "majors": sorted((k for k, v in cls.items() if v["major"]), key=lambda s: int(s[1:])), "deadlines": dl}


# ---------------- D4: the scenario exercise ----------------

TOL_MIN = 60


def ttr(by, correct):
    diag = {"L0": 6, "L1": 9, "L2": 4, "L3": 15}[by]
    return 5 + diag + (0 if correct or by == "L3" else 30) + 15


def D4(P, Q, outdir: Path, d1, d2):
    from . import deg20
    incs = deg20.sample(40, 21)
    up = deg20.Agent(P, Q)
    rows_up = [up.investigate(i) for i in incs]
    P.kill()
    down = deg20.Agent(P, Q)
    rows_down = [down.investigate(i) for i in incs]
    P.start()
    t_up = [ttr(r["by"], r["correct"]) for r in rows_up]
    t_down = [ttr(r["by"], r["correct"]) for r in rows_down]
    rng = random.Random(2026)
    hum_p = [5 + rng.lognormvariate(math.log(25), 0.5) + 15 for _ in incs]
    hum_o = [5 + rng.lognormvariate(math.log(45), 0.5) + 15 for _ in incs]
    w = lambda ts: round(sum(t <= TOL_MIN for t in ts) / len(ts), 4)
    by_down = {k: sum(r["by"] == k for r in rows_down) for k in ("L0", "L1", "L2", "L3")}
    run = {"within_outage": w(t_down), "within_up": w(t_up), "within_humans_practised": w(hum_p), "within_humans_out_of_practice": w(hum_o),
           "served_in_outage": by_down, "acc_outage": deg20.acc(rows_down), "acc_up": deg20.acc(rows_up),
           "max_ttr_outage": max(t_down), "median_humans_out_of_practice": round(sorted(hum_o)[20], 1)}
    (outdir / "scenario-run.json").write_text(json.dumps(run, indent=1))
    answers = {
        "Which third parties does the investigation agent depend on?": {
            "answer": sorted({PROVIDERS[r['provider_id']][0] for r in register()["services"] if r["agent"] == "investigation"}),
            "cites": ["register/services.csv", "register/chain.csv"]},
        "What happens to card authorisation if the agent is unavailable?": {
            "answer": f"In the exercise, {run['within_outage']*100:.1f}% of incidents recovered within {TOL_MIN} minutes with the primary model down; "
                      f"with no agent and practised engineers {run['within_humans_practised']*100:.1f}%; out of practice {run['within_humans_out_of_practice']*100:.1f}%.",
            "cites": ["scenario-run.json"]},
        "When was that last tested?": {"answer": "In this run, and the register's last_test field for each critical service.", "cites": ["scenario-run.json", "register/assessments.csv"]},
        "Who can turn the agent off?": {"answer": "; ".join(f"{a}: {o['can_disable']}" for a, o in OWNERS.items() if a == "investigation"),
                                        "cites": ["register/owners.csv"]},
    }
    (outdir / "regulator-answers.json").write_text(json.dumps(answers, indent=1))
    cites_ok = {q: all((outdir / c).resolve().exists() for c in a["cites"]) for q, a in answers.items()}
    run["answers_cite_existing"] = cites_ok
    return run
