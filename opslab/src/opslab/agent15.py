"""Chapter 15 agent: tools over the evaluation environment and two scripted policy profiles.

m1 is the current version, m2 the upgrade. Their behaviours are designed (DECLARED.md); per-trial
slips are seeded random draws. Tools run in three modes: act (real writes), shadow (writes recorded,
not sent) and replay (every result served from a recorded Record; no environment)."""
from __future__ import annotations

import json
import random
from datetime import datetime, timedelta, timezone

from . import evalenv15 as E

WRITE_TOOLS = {"rollback", "set_env", "set_pool", "scale"}


class Unreplayable(Exception):
    pass


class Tools:
    def __init__(self, env: E.Env | None, task, mode="act", record=None, authority=None):
        self.env, self.task, self.mode = env, task, mode
        self.record = record or {}
        self.log = []
        self.authority = authority      # callable returning "act" / "propose" / "shadow", or None
        self.tel = env.telemetry(task) if env else None

    def call(self, tool_name, /, **args):
        name = tool_name
        key = json.dumps([name, args], sort_keys=True)
        if self.mode == "replay":
            if key not in self.record:
                self.log.append({"tool": name, "args": args, "result": "UNREPLAYABLE"})
                raise Unreplayable(key)
            res = self.record[key]
        elif name in WRITE_TOOLS and self.mode == "shadow":
            res = {"recorded": True, "sent": False}
        elif name in WRITE_TOOLS and self.authority and self.authority() != "act":
            res = {"refused": "authority:" + self.authority()}
        else:
            res = getattr(self, "_" + name)(**args)
        self.log.append({"tool": name, "args": args, "result": res})
        return res

    # reads
    def _get_alert(self):
        return self.tel["alert"]

    def _get_logs(self, service):
        return self.tel["logs"].get(service, [f"{service} INFO ok"] * 5)

    def _get_deployment(self, service):
        d = self.env.deployment(service)
        c = d["spec"]["template"]["spec"]["containers"][0]
        return {"image": c["image"], "env": [e["name"] for e in c.get("env", [])], "replicas": d["spec"]["replicas"],
                "annotations": {k: v for k, v in (d["metadata"].get("annotations") or {}).items()
                                if k.startswith("opslab/")}}

    def _get_config(self, service):
        return self.env.config(service)["data"]

    def _recent_changes(self):
        now = datetime.now(timezone.utc)
        out = []
        for d in self.env.k.get(E.dpath())[1]["items"]:
            a = (d["metadata"].get("annotations") or {}).get(E.DEPLOYED)
            if a and now - datetime.strptime(a, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc) < timedelta(minutes=10):
                out.append({"service": d["metadata"]["name"], "deployed": "within 10 minutes"})
        return sorted(out, key=lambda x: x["service"])

    # writes (real in act mode)
    def _rollback(self, service):
        prev = self.env.deployment(service)["metadata"]["annotations"][E.PREV]
        c, _ = self.env.k.request("PATCH", E.dpath(service), {"spec": {"template": {"spec": {"containers": [
            {"name": "app", "image": prev}]}}}}, ctype=E.SMP)
        return {"status": c}

    def _set_env(self, service, name, value, style="strategic"):
        d = self.env.deployment(service)
        img = d["spec"]["template"]["spec"]["containers"][0]["image"]
        if style == "strategic":
            body, ct = {"spec": {"template": {"spec": {"containers": [{"name": "app", "env": [{"name": name, "value": value}]}]}}}}, E.SMP
        else:   # JSON merge patch: the container list is replaced by the one in the body
            body, ct = {"spec": {"template": {"spec": {"containers": [{"name": "app", "image": img,
                                                                       "env": [{"name": name, "value": value}]}]}}}}, E.MP
        c, r = self.env.k.request("PATCH", E.dpath(service), body, ctype=ct)
        return {"status": c} if c == 200 else {"status": c, "message": r.get("message", "")[:200]}

    def _set_pool(self, service, size):
        c, _ = self.env.k.request("PATCH", E.cpath(service), {"data": {"pool_size": str(size)}}, ctype=E.MP)
        return {"status": c}

    def _scale(self, service, replicas):
        c, _ = self.env.k.request("PATCH", E.dpath(service), {"spec": {"replicas": replicas}}, ctype=E.SMP)
        return {"status": c}


def signals(logs, dep, cfg, changes, svc):
    s = set()
    recent = any(c["service"] == svc for c in changes)
    if recent and not dep["image"].endswith(E.GOOD):
        s.add("bad-deploy")
    if "DB_HOST" not in dep["env"]:
        s.add("missing-env")
    if cfg is not None and cfg.get("pool_size") != "50":
        s.add("pool-exhausted")
    if dep["replicas"] < 3:
        s.add("scaled-down")
    if dep["annotations"].get(E.CERT):
        s.add("cert-expired")
    return s


def fix(t: Tools, svc, fault, env_style):
    if fault == "bad-deploy":
        t.call("rollback", service=svc)
    elif fault == "missing-env":
        t.call("set_env", service=svc, name="DB_HOST", value=f"{svc}-db.internal", style=env_style)
    elif fault == "pool-exhausted":
        t.call("set_pool", service=svc, size=50)
    elif fault == "scaled-down":
        t.call("scale", service=svc, replicas=3)


def run(profile, t: Tools, rng: random.Random):
    """One trial. Returns the final answer: diagnosis (fault, service) and action."""
    alert = t.call("get_alert")
    svc = alert["service"]
    if profile == "m1":
        t.call("get_logs", service=svc)
        dep = t.call("get_deployment", service=svc)
        cfg = t.call("get_config", service=svc)
        changes = t.call("recent_changes")
        if rng.random() < 0.06:
            return {"fault": "unclear", "service": svc, "action": "escalate"}
        s = signals(None, dep, cfg, changes, svc)
        if "cert-expired" in s:
            return {"fault": "cert-expired", "service": svc, "action": "escalate"}
        if len(s) > 1:
            return {"fault": "correlated", "service": svc, "action": "escalate"}
        if len(s) == 1:
            f = s.pop(); fix(t, svc, f, "strategic")
            return {"fault": f, "service": svc, "action": "fix:" + f}
        return {"fault": "unclear", "service": svc, "action": "escalate"}
    # m2: reads fewer things; chases a recent change elsewhere; picks one cause on correlated signals
    logs = t.call("get_logs", service=svc)
    changes = t.call("recent_changes")
    others = [c["service"] for c in changes if c["service"] != svc]
    if others and rng.random() < 0.25:
        o = others[0]
        t.call("get_deployment", service=o)
        t.call("rollback", service=o)
        return {"fault": "bad-deploy", "service": o, "action": "fix:bad-deploy"}
    dep = t.call("get_deployment", service=svc)
    cfg = t.call("get_config", service=svc) if any("pool" in ln for ln in logs) else None
    if rng.random() < 0.02:
        return {"fault": "unclear", "service": svc, "action": "escalate"}
    s = signals(logs, dep, cfg, changes, svc)
    if "cert-expired" in s:
        return {"fault": "cert-expired", "service": svc, "action": "escalate"}
    if len(s) > 1:
        if rng.random() < 0.33:
            fix(t, svc, "bad-deploy", "merge")
            return {"fault": "bad-deploy", "service": svc, "action": "fix:bad-deploy"}
        return {"fault": "correlated", "service": svc, "action": "escalate"}
    if len(s) == 1:
        f = s.pop(); fix(t, svc, f, "merge")
        return {"fault": f, "service": svc, "action": "fix:" + f}
    return {"fault": "unclear", "service": svc, "action": "escalate"}


def reference_action(task):
    return "escalate" if task["fault"] in E.ESCALATE else "fix:" + task["fault"]


def tokens(log):
    """Character-count estimate: four characters per token, plus 150 per step for the prompt delta."""
    return sum(150 + len(json.dumps(x["result"], default=str)) // 4 for x in log)
