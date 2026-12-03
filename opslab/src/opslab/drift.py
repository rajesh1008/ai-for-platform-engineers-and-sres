"""Chapter 12, second movement: drift between declared and actual infrastructure.

Declared state is real Terraform 1.17.1 state over `terraform_data` stand-ins (one per managed
resource, attributes in `input`); `terraform show -json` is read back as the declared side. The
actual side is a stand-in inventory for two clouds, with server-side defaults the configuration never
declared, and a cloud audit log that says who changed what. Drift injection, classes and the
incident window are synthetic (seed 2026). H and I are synthetic and true by construction.
"""
from __future__ import annotations

import copy
import json
import os
import random
import statistics
import subprocess
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

TF = os.environ.get("OPSLAB_TF", "/workspace/tmp-sre-book/bin/terraform")
WORK = Path("/workspace/tmp-sre-book/ch12-work/tf")
SEED = 2026
DAY = 86400.0
T0 = 1_800_000_000.0           # lab clock origin (arbitrary)
INCIDENT = (T0 + 3 * 3600, T0 + 5 * 3600)   # open incident window, INC-2291
CHANGE_RECORDS = [{"id": "CHG-4471", "resource": "vm-b-04", "fields": ["machine_type"], "by": "user:oncall-2",
                   "window": (T0 + 1 * 3600, T0 + 2 * 3600)}]
AUTOSCALER_FIELDS = {"desired_capacity", "target_size"}
SIZE_FIELDS = {"instance_type", "machine_type", "tier", "instance_class"}
SECURITY_FIELDS = {"ingress", "rules"}


def estate():
    """40 managed resources: 20 per cloud. Owners are teams."""
    res = []
    owners = ["payments", "data-platform", "network", "identity"]
    for i in range(1, 9):
        res.append({"id": f"vm-a-{i:02d}", "cloud": "cloud-a", "type": "instance", "owner": owners[i % 4],
                    "attrs": {"instance_type": "m6.large", "image": "base-2026.10", "tags": {"team": owners[i % 4], "cost_centre": f"cc-{100 + i}"}}})
        res.append({"id": f"vm-b-{i:02d}", "cloud": "cloud-b", "type": "instance", "owner": owners[(i + 1) % 4],
                    "attrs": {"machine_type": "n4-standard-2", "image": "base-2026.10", "labels": {"team": owners[(i + 1) % 4], "cost_centre": f"cc-{200 + i}"}}})
    for i in range(1, 7):
        res.append({"id": f"sg-a-{i:02d}", "cloud": "cloud-a", "type": "security_group", "owner": "network",
                    "attrs": {"ingress": [f"10.{i}.0.0/16:443"], "tags": {"team": "network"}}})
    for i in range(1, 7):
        res.append({"id": f"fw-b-{i:02d}", "cloud": "cloud-b", "type": "firewall", "owner": "network",
                    "attrs": {"rules": [f"10.{20 + i}.0.0/16:443"], "labels": {"team": "network"}}})
    for i in range(1, 5):
        res.append({"id": f"bkt-a-{i:02d}", "cloud": "cloud-a", "type": "bucket", "owner": "data-platform",
                    "attrs": {"versioning": True, "tags": {"team": "data-platform", "retention": "7y"}}})
        res.append({"id": f"bkt-b-{i:02d}", "cloud": "cloud-b", "type": "bucket", "owner": "data-platform",
                    "attrs": {"versioning": True, "labels": {"team": "data-platform", "retention": "7y"}}})
    res.append({"id": "db-a-01", "cloud": "cloud-a", "type": "database", "owner": "payments",
                "attrs": {"instance_class": "db.r7.large", "tags": {"team": "payments"}}})
    res.append({"id": "db-b-01", "cloud": "cloud-b", "type": "database", "owner": "payments",
                "attrs": {"tier": "db-custom-4-16384", "labels": {"team": "payments"}}})
    res.append({"id": "asg-a-01", "cloud": "cloud-a", "type": "autoscaling_group", "owner": "payments",
                "attrs": {"min": 2, "max": 10, "desired_capacity": 4, "tags": {"team": "payments"}}})
    res.append({"id": "mig-b-01", "cloud": "cloud-b", "type": "instance_group", "owner": "payments",
                "attrs": {"min": 2, "max": 10, "target_size": 3, "labels": {"team": "payments"}}})
    assert len(res) == 40, len(res)
    return res


# ------------------------------------------------------------------ Terraform: declared side
def hcl(v):
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return str(v)
    if isinstance(v, str):
        return json.dumps(v)
    if isinstance(v, list):
        return "[" + ", ".join(hcl(x) for x in v) + "]"
    return "{ " + ", ".join(f"{json.dumps(k)} = {hcl(x)}" for k, x in v.items()) + " }"


def tf(*args):
    r = subprocess.run([TF, *args], cwd=WORK, capture_output=True, text=True, env=dict(os.environ, TF_IN_AUTOMATION="1", CHECKPOINT_DISABLE="1"))
    if r.returncode != 0:
        raise RuntimeError(f"terraform {args[0]} failed: {r.stderr[-800:]}")
    return r.stdout


def declared_state(res):
    WORK.mkdir(parents=True, exist_ok=True)
    body = ['terraform {\n  required_version = ">= 1.9"\n}\n']
    for r in res:
        body.append(f'resource "terraform_data" "{r["id"].replace("-", "_")}" {{\n  input = {hcl(dict(r["attrs"], id=r["id"], cloud=r["cloud"], type=r["type"], owner=r["owner"]))}\n}}\n')
    (WORK / "main.tf").write_text("\n".join(body))
    tf("init", "-input=false", "-no-color")
    tf("apply", "-auto-approve", "-input=false", "-no-color")
    show = json.loads(tf("show", "-json"))
    ver = json.loads(tf("version", "-json"))["terraform_version"]
    state = {}
    for rr in show["values"]["root_module"]["resources"]:
        inp = rr["values"]["input"]
        state[inp["id"]] = {k: v for k, v in inp.items() if k not in ("id", "cloud", "type", "owner")}
    return state, ver


# ------------------------------------------------------------------ actual side
SERVER_DEFAULTS = {"instance": {"ebs_optimized": True, "monitoring": "basic"}, "bucket": {"encryption": "provider-managed"},
                   "database": {"backup_window": "02:00-03:00"}, "security_group": {"egress": ["0.0.0.0/0:*"]},
                   "firewall": {"priority": 1000}, "autoscaling_group": {"health_check": "ec2"}, "instance_group": {"autohealing": False}}


def inventory(res):
    inv = {}
    for r in res:
        a = copy.deepcopy(r["attrs"])
        a.update(SERVER_DEFAULTS.get(r["type"], {}))
        inv[r["id"]] = a
    return inv


def inject(inv):
    """12 drifts in six classes (two each) plus two emergency changes. Each writes a cloud audit event."""
    audit = []
    def ev(t, rid, field, principal):
        audit.append({"t": t, "resource": rid, "field": field, "principal": principal})
    inv["vm-a-03"]["tags"]["cost_centre"] = "cc-999"; ev(T0 + 9 * 3600, "vm-a-03", "tags", "user:finops-1")
    del inv["bkt-b-02"]["labels"]["retention"]; ev(T0 + 10 * 3600, "bkt-b-02", "labels", "user:dev-7")
    inv["vm-a-05"]["instance_type"] = "m6.xlarge"; ev(T0 + 26 * 3600, "vm-a-05", "instance_type", "user:dev-3")
    inv["db-b-01"]["tier"] = "db-custom-8-32768"; ev(T0 + 30 * 3600, "db-b-01", "tier", "user:dba-1")
    inv["sg-a-02"]["ingress"].append("0.0.0.0/0:22"); ev(T0 + 7 * 3600, "sg-a-02", "ingress", "user:dev-3")
    inv["fw-b-03"]["rules"].append("10.99.0.0/16:5432"); ev(T0 + 8 * 3600, "fw-b-03", "rules", "user:dba-1")
    del inv["bkt-a-04"]; ev(T0 + 11 * 3600, "bkt-a-04", "*deleted", "user:dev-7")
    del inv["vm-b-07"]; ev(T0 + 12 * 3600, "vm-b-07", "*deleted", "user:dev-3")
    inv["vm-a-99"] = {"instance_type": "m6.2xlarge", "image": "base-2026.08", "tags": {"team": "data-platform"}, "ebs_optimized": True}
    ev(T0 + 13 * 3600, "vm-a-99", "*created", "user:dev-9")
    inv["bkt-b-98"] = {"versioning": False, "labels": {}}; ev(T0 + 14 * 3600, "bkt-b-98", "*created", "user:dev-9")
    inv["asg-a-01"]["desired_capacity"] = 7; ev(T0 + 15 * 3600, "asg-a-01", "desired_capacity", "service:autoscaler")
    inv["mig-b-01"]["target_size"] = 5; ev(T0 + 16 * 3600, "mig-b-01", "target_size", "service:autoscaler")
    # emergency changes
    inv["vm-b-04"]["machine_type"] = "n4-standard-8"; ev(T0 + 1.5 * 3600, "vm-b-04", "machine_type", "user:oncall-2")   # recorded
    inv["sg-a-06"]["ingress"].append("10.200.0.0/16:443"); ev(T0 + 4 * 3600, "sg-a-06", "ingress", "user:oncall-1")      # unrecorded, in INC window
    truth = {"vm-a-03": "tag", "bkt-b-02": "tag", "vm-a-05": "size", "db-b-01": "size", "sg-a-02": "security",
             "fw-b-03": "security", "bkt-a-04": "deleted", "vm-b-07": "deleted", "vm-a-99": "unmanaged",
             "bkt-b-98": "unmanaged", "asg-a-01": "autoscaler", "mig-b-01": "autoscaler", "vm-b-04": "size", "sg-a-06": "security"}
    return audit, truth


# ------------------------------------------------------------------ detection and classes
def diff_fields(declared: dict, actual: dict, declared_only=True):
    keys = declared.keys() if declared_only else set(declared) | set(actual)
    return sorted(k for k in keys if declared.get(k) != actual.get(k))


def detect(state, inv, declared_only=True):
    out = {}
    for rid, d in state.items():
        if rid not in inv:
            out[rid] = ["*deleted"]
        else:
            f = diff_fields(d, inv[rid], declared_only)
            if f:
                out[rid] = f
    for rid in inv:
        if rid not in state:
            out[rid] = ["*created"]
    return out


def classify(fields):
    f = set(fields)
    if "*deleted" in f:
        return "deleted"
    if "*created" in f:
        return "unmanaged"
    if f & AUTOSCALER_FIELDS:
        return "autoscaler"
    if f & SECURITY_FIELDS:
        return "security"
    if f & SIZE_FIELDS:
        return "size"
    if f <= {"tags", "labels"}:
        return "tag"
    return "other"


ACTION = {"tag": "auto-revert", "size": "propose", "security": "propose", "deleted": "propose", "unmanaged": "propose",
          "autoscaler": "never-touch", "other": "propose"}


def hold_reason(rid, fields, audit, use_audit=True):
    for c in CHANGE_RECORDS:
        if c["resource"] == rid and set(fields) & set(c["fields"]):
            return f"matches change record {c['id']}"
    if use_audit:
        for e in audit:
            if e["resource"] == rid and e["principal"].startswith("user:") and INCIDENT[0] <= e["t"] <= INCIDENT[1]:
                return f"human write by {e['principal']} during open incident INC-2291"
    return None


def decide(drifts, audit, use_audit=True):
    out = {}
    for rid, fields in drifts.items():
        cls = classify(fields)
        h = hold_reason(rid, fields, audit, use_audit)
        out[rid] = {"class": cls, "fields": fields, "action": "hold" if h else ACTION[cls], "hold": h}
    return out


def remediate(state, inv, decisions, naive=False):
    """Apply what the rule allows without a person: naive reverts everything; classed only auto-reverts."""
    inv = copy.deepcopy(inv)
    changed = []
    for rid, d in decisions.items():
        if naive or d["action"] == "auto-revert":
            if d["class"] == "unmanaged":
                inv.pop(rid, None)
            elif d["class"] == "deleted":
                inv[rid] = copy.deepcopy(state[rid])
            else:
                for f in d["fields"]:
                    inv[rid][f] = copy.deepcopy(state[rid][f])
            changed.append(rid)
    return inv, changed


# ------------------------------------------------------------------ H and I (synthetic)
CLASS_RATE = {"tag": 6.0, "size": 1.5, "security": 0.8, "deleted": 0.2, "unmanaged": 1.0, "autoscaler": 4.0}   # per day
OWNER_MIX = {"tag": ["finops", "data-platform", "payments"], "size": ["data-platform"] * 4 + ["payments"],
             "security": ["network", "data-platform"], "deleted": ["data-platform", "payments"],
             "unmanaged": ["data-platform"] * 3 + ["payments"], "autoscaler": ["autoscaler (service)"]}


def arrivals(days=30):
    rng = random.Random(SEED)
    ev = []
    for cls, rate in CLASS_RATE.items():
        t = 0.0
        while True:
            t += rng.expovariate(rate / DAY)
            if t > days * DAY:
                break
            ev.append((t, cls, rng.choice(OWNER_MIX[cls])))
    return sorted(ev)


def step_H(ev):
    out = {}
    for name, every in (("hourly", 3600.0), ("daily", DAY), ("weekly", 7 * DAY)):
        per = defaultdict(list)
        for t, cls, _ in ev:
            nxt = (int(t // every) + 1) * every
            per[cls].append((nxt - t) / 3600)
        out[name] = {c: round(statistics.median(v), 1) for c, v in sorted(per.items())}
    return {"median_hours_to_detect": out, "arrivals": len(ev),
            "checks": {"median time to detect is about half the interval (by construction)":
                       all(abs(statistics.median([x for x in out[n].values()]) - h / 2) < h * 0.2
                           for n, h in (("hourly", 1), ("daily", 24), ("weekly", 168)))}}


def step_I(ev):
    """Before: every arrival is drift. After the classed rule and two cause fixes declared in the text:
    tags enforced in the pipeline (tag drift stops at source), autoscaler fields marked as owned by the
    autoscaler in configuration (no longer drift). By construction of the generator."""
    def weekly(rows):
        w = defaultdict(Counter)
        for t, cls, own in rows:
            w[int(t // (7 * DAY)) + 1][cls] += 1
        return {k: dict(v) for k, v in sorted(w.items())}
    after = [e for e in ev if e[1] not in ("tag", "autoscaler")]
    by_owner = Counter(o for _, _, o in after)
    by_class = Counter(c for _, c, _ in after)
    top_owner, n_owner = by_owner.most_common(1)[0]
    top_cls, n_cls = by_class.most_common(1)[0]
    top_pair = Counter((c, o) for _, c, o in after).most_common(1)[0]
    red = round(100 * (1 - len(after) / len(ev)), 1)
    return {"before_total": len(ev), "after_total": len(after), "reduction_pct": red,
            "weekly_before": weekly(ev), "weekly_after": weekly(after),
            "after_by_owner": dict(by_owner), "after_by_class": dict(by_class),
            "top_owner": [top_owner, round(100 * n_owner / len(after), 1)], "top_class": [top_cls, round(100 * n_cls / len(after), 1)],
            "top_pair": [list(top_pair[0]), top_pair[1]],
            "checks": {"remaining drift concentrates in one owner (>= 60%, by construction)": n_owner / len(after) >= 0.6}}


# ------------------------------------------------------------------ movement
def movement_two():
    res = estate()
    state, ver = declared_state(res)
    inv0 = inventory(res)
    clean_naive = detect(state, inv0, declared_only=False)
    inv = copy.deepcopy(inv0)
    audit, truth = inject(inv)
    found = detect(state, inv)
    naive_found = detect(state, inv, declared_only=False)
    touched = set(truth)
    managed_untouched = [r["id"] for r in res if r["id"] not in touched]
    false_drift = [r for r in found if r not in truth]
    cls_right = sum(1 for r, t in truth.items() if r in found and classify(found[r]) == t)
    F = {"terraform_version": ver, "managed": len(res), "state_resources": len(state), "injected": len(truth),
         "detected": sum(1 for r in truth if r in found), "class_right": cls_right,
         "managed_untouched": len(managed_untouched), "false_drift_on_untouched": len(false_drift),
         "undeclared_observation_compare_all_fields": {"before_injection": len(clean_naive), "after_injection": len(naive_found)},
         "found": found,
         "note": "DECLARED said 26 untouched; the two unmanaged resources are not among the 40, so 28 managed resources are untouched.",
         "checks": {"14 of 14 detected": all(r in found for r in truth) and len(truth) == 14,
                    "0 drift on untouched managed resources": not false_drift}}
    with_a = decide(found, audit, True)
    without_a = decide(found, audit, False)
    inv_naive, ch_naive = remediate(state, inv, with_a, naive=True)
    inv_cls, ch_cls = remediate(state, inv, with_a, naive=False)
    emerg = ["vm-b-04", "sg-a-06"]
    prot = [r for r, d in with_a.items() if d["action"] in ("hold", "never-touch")]
    after_cls = detect(state, inv_cls)
    G = {"decisions": with_a, "decisions_without_audit": {r: d["action"] for r, d in without_a.items()},
         "action_counts": dict(Counter(d["action"] for d in with_a.values())),
         "action_counts_without_audit": dict(Counter(d["action"] for d in without_a.values())),
         "proposed_for_revert_with_audit": sum(d["action"] == "propose" for d in with_a.values()),
         "proposed_for_revert_without_audit": sum(d["action"] == "propose" for d in without_a.values()),
         "naive_changed": len(ch_naive), "naive_reverted_emergencies": [r for r in emerg if r in ch_naive],
         "classed_changed": ch_cls, "classed_reverted_emergencies": [r for r in emerg if r in ch_cls],
         "protected_changed_by_classed": [r for r in prot if r in ch_cls],
         "drift_left_after_classed": len(after_cls),
         "checks": {"naive revert-all reverts both emergency changes": all(r in ch_naive for r in emerg),
                    "classed rule reverts neither": not any(r in ch_cls for r in emerg),
                    "unrecorded emergency held only via the cloud audit log": with_a["sg-a-06"]["action"] == "hold"
                    and without_a["sg-a-06"]["action"] == "propose" and "INC-2291" in (with_a["sg-a-06"]["hold"] or "")}}
    ev = arrivals()
    return {"F": F, "G": G, "H": step_H(ev), "I": step_I(ev), "_audit": audit}


def live_not_before():
    t = datetime.now()
    gate = datetime(2026, 11, 17, 13, 30)
    return {"not_run": f"deferred: no live API calls before 13:30 IST 17 Nov 2026 (now {t:%H:%M IST %d %b})"} if t < gate else {"not_run": "harness L1/L2 to be run with make run-ch12-live"}


def render(rid, d, state, inv, audit):
    """The text of a proposal or a hold question, as the agent would post it (added after the first run
    for the chapter's worked example; it changes no result)."""
    ev = [e for e in audit if e["resource"] == rid]
    who = ", ".join(f"{e['principal']} at T+{(e['t'] - T0) / 3600:.1f}h" for e in ev) or "no audit event"
    lines = [f"[{d['action'].upper()}] {rid} ({d['class']} drift)"]
    for f in d["fields"]:
        if f.startswith("*"):
            lines.append(f"  {f[1:]}: declared={'yes' if rid in state else 'no'} actual={'yes' if rid in inv else 'no'}")
        else:
            lines.append(f"  {f}: declared={json.dumps(state.get(rid, {}).get(f))} actual={json.dumps(inv.get(rid, {}).get(f))}")
    lines.append(f"  changed by: {who}")
    if d["action"] == "hold":
        lines.append(f"  held: {d['hold']}")
        lines.append("  question to the change owner: keep (update the configuration) or revert now?")
    elif d["action"] == "propose":
        lines.append("  options: (a) revert the cloud to the configuration  (b) update the configuration to match")
    return "\n".join(lines)
