"""Chapter 27: an agentic internal developer platform, simulated end to end.

Nothing here touches real infrastructure. The forge (repositories, pull requests, CODEOWNERS-style ownership,
branch protection, CI), the service catalogue, the teams, their review behaviour and the clock are in-memory
objects. The merge rules are *modelled on* documented GitHub behaviour; they measure nothing about GitHub.
The "agents" are scripted planners, not language models: the lab tests the platform around them.

Durable execution is Chapter 26's: histories live in `opslab.durable26.Store` (SQLite, in memory), and every
write an agent makes is a step of a workflow whose idempotency key is `<workflow id>:<step>`.
Simulated time is in hours. Seed 2026.
"""
from __future__ import annotations

import hashlib
import random
from dataclasses import dataclass, field

from .durable26 import Clock, Crash, Faults, Store, digest

SEED = 2026
TEAMS = ["payments", "ledger", "identity", "search", "catalogue", "checkout", "notifications", "risk",
         "reporting", "mobile-api", "data-platform", "edge", "billing", "platform"]
TEMPLATES = {
    "svc-python": ["catalog-info.yaml", "slo.yaml", "RUNBOOK.md", ".ci/pipeline.yaml", "Dockerfile",
                   "deploy/rbac.yaml", "deps.txt", "src/app.py"],
    "svc-go": ["catalog-info.yaml", "slo.yaml", "RUNBOOK.md", ".ci/pipeline.yaml", "Dockerfile",
               "deploy/rbac.yaml", "deps.txt", "cmd/main.go"],
    "worker-queue": ["catalog-info.yaml", "slo.yaml", "RUNBOOK.md", ".ci/pipeline.yaml", "Dockerfile",
                     "deploy/rbac.yaml", "deps.txt", "worker/consumer.py"],
}
PINNED = "FROM registry.kestrel.internal/base@sha256:4f1c0de5"
REVIEW_MIN = 15          # reviewer minutes per agent pull request that reaches review
CHANGE = {"id": "kestrel-log-3.0", "summary": "Move to kestrel-log 3.0", "files": {"deps.txt": "kestrel-log==3.0\n"}}
H = 1.0
DAY = 24.0


def h01(*parts) -> float:
    """A deterministic number in [0, 1) from its arguments, so replays and reruns see the same 'random' human."""
    s = hashlib.sha256("|".join(map(str, parts)).encode()).hexdigest()
    return int(s[:12], 16) / float(16 ** 12)


def is_agent(who: str) -> bool:
    return who.startswith("agent:")


class Refused(Exception):
    pass


# ------------------------------------------------------------------------------------------------ the estate
@dataclass
class Service:
    name: str
    team: str
    template: str
    log_consumer: str
    api_removed: bool
    golden: bool


def make_estate(seed=SEED):
    rng = random.Random(seed)
    counts = {t: 2 for t in TEAMS}
    for _ in range(60 - 2 * len(TEAMS)):
        counts[rng.choice(TEAMS)] += 1
    names = []
    for t in TEAMS:
        for i in range(counts[t]):
            names.append((f"{t}-svc{i + 1:02d}", t))
    idx = list(range(60))
    legacy = set(rng.sample(idx, 18))
    rest = [i for i in idx if i not in legacy]
    api = set(rng.sample(rest, 5))
    golden = set(rng.sample(idx, 36))
    svcs = []
    for i, (n, t) in enumerate(names):
        svcs.append(Service(n, t, rng.choice(sorted(TEMPLATES)), "legacy" if i in legacy else "otel", i in api,
                            i in golden))
    people = {}
    for t in TEAMS:
        for k in range(1, 6):
            people[f"{t}-{k}"] = t
    review_median = {t: round(rng.uniform(2, 30), 1) for t in TEAMS}
    return svcs, people, review_median


def render(template, name, owner, image=PINNED, rbac_verbs=("get", "list", "patch"), slo=True, runbook=True):
    files = {}
    for p in TEMPLATES[template]:
        files[p] = f"# {p} for {name}\n"
    files["catalog-info.yaml"] = (f"apiVersion: backstage.io/v1alpha1\nkind: Component\nmetadata:\n  name: {name}\n"
                                  f"  annotations:\n    kestrel.io/runbook: {'RUNBOOK.md' if runbook else ''}\n"
                                  f"spec:\n  type: service\n  lifecycle: production\n  owner: {owner}\n")
    files["Dockerfile"] = image + "\n"
    files["deploy/rbac.yaml"] = "verbs: [" + ", ".join(rbac_verbs) + "]\n"
    files["deps.txt"] = "kestrel-log==2.4\n"
    if not slo:
        files.pop("slo.yaml")
    if not runbook:
        files.pop("RUNBOOK.md")
    return files


def golden_state(files: dict, teams=TEAMS) -> list[str]:
    """Golden-state checks on repository contents (after Spotify's 'Golden State' idea). Empty list = on the path."""
    fails = []
    cat = files.get("catalog-info.yaml", "")
    owner = next((l.split(":", 1)[1].strip() for l in cat.splitlines() if l.strip().startswith("owner:")), "")
    if owner not in teams:
        fails.append("owner")
    if "slo.yaml" not in files:
        fails.append("slo")
    if "RUNBOOK.md" not in files or "kestrel.io/runbook: RUNBOOK.md" not in cat:
        fails.append("runbook")
    if ".ci/pipeline.yaml" not in files:
        fails.append("ci")
    if "@sha256:" not in files.get("Dockerfile", ""):
        fails.append("image_pinned")
    if "*" in files.get("deploy/rbac.yaml", "*"):
        fails.append("rbac_wildcard")
    return fails


# ------------------------------------------------------------------------------------------------ the forge
class Forge:
    """Repositories and pull requests. Merge rules modelled on documented GitHub behaviour (see module doc)."""

    def __init__(self, clock: Clock, people: dict, review_median: dict, seed=SEED):
        self.clock, self.people, self.review_median, self.seed = clock, people, review_median, seed
        self.repos: dict[str, dict] = {}
        self.catalogue: dict[str, dict] = {}
        self.prs: dict[int, dict] = {}
        self.applied: dict[str, object] = {}
        self.audit: list[dict] = []
        self.events: list[tuple] = []           # (time, seq, kind, pr)
        self._seq = 0
        self.ci_runs = 0
        self.services: dict[str, Service] = {}
        self.broken: dict[str, float] = {}       # service -> time it broke
        self.ever_broken: set[str] = set()
        self.distrust: set[tuple] = set()        # (team, change_id) after a team's own incident
        self.deploys = 0
        self.rework_deploys = 0
        self.manual_revert = True                # teams revert by hand after their own incident (naive world)

    # -- helpers
    def _log(self, who, action, **kw):
        self.audit.append({"at": self.clock.now(), "who": who, "action": action, **kw})

    def _at(self, t, kind, pr):
        self._seq += 1
        self.events.append((t, self._seq, kind, pr))

    def owner(self, repo):
        return self.repos[repo]["owner"]

    # -- writes (keyed: a repeated key returns the first result)
    def create_repo(self, name, owner, files, key=None, actor="?"):
        if key is not None and key in self.applied:
            return self.applied[key]
        if name in self.repos:                                   # get-or-create, as most scripts do
            res = {"repo": name, "existed": True}
        else:
            self.repos[name] = {"owner": owner, "files": dict(files), "base_required": 1}
            self._log(actor, "create_repo", repo=name)
            res = {"repo": name}
        if key is not None:
            self.applied[key] = res
        return res

    def push_default(self, repo, files, key=None, actor="?", delete=()):
        if key is not None and key in self.applied:
            return self.applied[key]
        self.repos[repo]["files"].update(files)
        for p in delete:
            self.repos[repo]["files"].pop(p, None)
        self._log(actor, "push_default", repo=repo)
        res = {"ok": True}
        if key is not None:
            self.applied[key] = res
        return res

    def register(self, name, entity, key=None, actor="?"):
        if key is not None and key in self.applied:
            return self.applied[key]
        self.catalogue.setdefault(name, []).append(entity)
        self._log(actor, "register", entity=name)
        res = {"entity": name}
        if key is not None:
            self.applied[key] = res
        return res

    def open_pr(self, repo, files, title, author, meta, key=None, revert_of=None):
        if key is not None and key in self.applied:
            return self.applied[key]
        n = len(self.prs) + 1
        pr = {"id": n, "repo": repo, "files": dict(files), "title": title, "author": author, "meta": dict(meta),
              "state": "open", "approvals": [], "ci": "pending", "opened": self.clock.now(), "merged": None,
              "first_review": None, "head": digest({"files": files, "rev": 0}), "rev": 0, "revert_of": revert_of,
              "closed": None, "close_reason": None}
        self.prs[n] = pr
        self._log(author, "open_pr", pr=n, repo=repo, on_behalf_of=meta.get("on_behalf_of"))
        self._at(self.clock.now() + 0.5 * H, "ci", n)
        res = {"pr": n}
        if key is not None:
            self.applied[key] = res
        return res

    def push(self, n, files, actor):
        pr = self.prs[n]
        pr["files"].update(files)
        pr["rev"] += 1
        pr["head"] = digest({"files": pr["files"], "rev": pr["rev"]})
        self._log(actor, "push", pr=n)

    def approve(self, n, who):
        if is_agent(who):
            self._log(who, "approve_refused", pr=n)
            raise Refused("an agent identity cannot approve a pull request")
        pr = self.prs[n]
        pr["approvals"].append((who, pr["head"]))
        if pr["first_review"] is None:
            pr["first_review"] = self.clock.now()
        self._log(who, "approve", pr=n)

    def counting_approvals(self, n):
        pr = self.prs[n]
        req = pr["meta"].get("requested_by")
        out = []
        for who, head in pr["approvals"]:
            if head != pr["head"] or who == req or who == pr["author"] or is_agent(who) or who in out:
                continue
            out.append(who)
        return out

    def mergeable(self, n):
        pr = self.prs[n]
        reasons = []
        if pr["state"] != "open":
            reasons.append("not open")
        if pr["ci"] != "pass":
            reasons.append("ci " + pr["ci"])
        need = self.repos[pr["repo"]]["base_required"] + (1 if is_agent(pr["author"]) else 0)
        ok = self.counting_approvals(n)
        if len(ok) < need:
            reasons.append(f"approvals {len(ok)} < {need}")
        if not any(self.people.get(w) == self.owner(pr["repo"]) for w in ok):
            reasons.append("no code-owner approval")
        return (not reasons), reasons

    def merge(self, n, who):
        if is_agent(who):
            self._log(who, "merge_refused", pr=n)
            raise Refused("an agent identity cannot merge a pull request")
        ok, why = self.mergeable(n)
        if not ok:
            raise Refused("; ".join(why))
        pr = self.prs[n]
        pr["state"], pr["merged"] = "merged", self.clock.now()
        self.repos[pr["repo"]]["files"].update(pr["files"])
        self._log(who, "merge", pr=n, repo=pr["repo"])
        self._at(self.clock.now() + 0.5 * H, "deploy", n)

    def close(self, n, who, reason):
        pr = self.prs[n]
        if pr["state"] == "open":
            pr["state"], pr["closed"], pr["close_reason"] = "closed", self.clock.now(), reason
            self._log(who, "close", pr=n, reason=reason)
        return {"pr": n, "state": pr["state"]}

    # -- the simulated people and pipelines
    def _reviewers(self, team, n, k=2, exclude=()):
        cands = [p for p, t in sorted(self.people.items()) if t == team and p not in exclude]
        start = int(h01(self.seed, "rev", n) * len(cands))
        return [cands[(start + i) % len(cands)] for i in range(k)]

    def advance_to(self, t):
        """Run the people and pipelines forward to absolute time t. Idempotent: no-op if already there."""
        while True:
            pend = sorted(e for e in self.events if e[0] <= t)
            if not pend:
                break
            ev = pend[0]
            self.events.remove(ev)
            at, _, kind, n = ev
            if at > self.clock.now():
                self.clock.t = at
            self._handle(kind, n)
        if t > self.clock.now():
            self.clock.t = t

    def _handle(self, kind, n):
        pr = self.prs[n]
        team = self.owner(pr["repo"])
        svc = self.services.get(pr["repo"])
        change = pr["meta"].get("change_id")
        if kind == "ci":
            if pr["state"] != "open":
                return
            self.ci_runs += 1
            fails = bool(svc and svc.api_removed and change == CHANGE["id"] and not pr["revert_of"])
            pr["ci"] = "fail" if fails else "pass"
            if pr["ci"] == "pass":
                pr["review_requested"] = True
                med = self.review_median[team] / (4 if pr["revert_of"] else 1)
                delay = med * (0.5 + h01(self.seed, "delay", pr["repo"], change, pr["revert_of"]))
                self._at(self.clock.now() + delay, "review", n)
        elif kind == "review":
            if pr["state"] != "open":
                return
            if (team, change) in self.distrust and not pr["revert_of"]:
                self.close(n, f"{team}-1", "team distrusts this change after its own incident")
                return
            if pr["revert_of"] or h01(self.seed, "approve", pr["repo"], change) < 0.9:
                req = pr["meta"].get("requested_by")
                for who in self._reviewers(team, n, exclude=(req,)):
                    self.approve(n, who)
                ok, _ = self.mergeable(n)
                if ok:
                    self.merge(n, self._reviewers(team, n, k=1)[0])
            else:
                self.close(n, f"{team}-2", "team declined")
        elif kind == "deploy":
            self.deploys += 1
            if pr["revert_of"]:
                self.rework_deploys += 1
                self.broken.pop(pr["repo"], None)
                return
            if svc and svc.log_consumer == "legacy" and change == CHANGE["id"]:
                self._at(self.clock.now() + 2 * H, "incident", n)
        elif kind == "incident":
            if pr["repo"] in self.broken:
                return
            self.broken[pr["repo"]] = self.clock.now()
            self.ever_broken.add(pr["repo"])
            self.distrust.add((team, change))
            self._log(f"{team}-1", "incident", repo=pr["repo"], pr=n)
            if self.manual_revert:
                m = self.open_pr(pr["repo"], {"deps.txt": "kestrel-log==2.4\n"}, f"Revert #{n}", f"{team}-1",
                                 {"on_behalf_of": team, "change_id": change, "requested_by": f"{team}-1"},
                                 revert_of=n)["pr"]
                self.prs[m]["manual"] = True

    def open_agent_prs(self, team=None, campaign=None):
        return [p for p in self.prs.values() if p["state"] == "open" and is_agent(p["author"])
                and (team is None or self.owner(p["repo"]) == team)
                and (campaign is None or p["meta"].get("campaign") == campaign)]


# ------------------------------------------------------------------------------------------------ the gateway
class Gateway:
    """Every agent write goes through here: Authority Matrix lines, per-team Bounds, Switches."""

    def __init__(self, forge: Forge, matrix: dict, bounds: dict | None, fleet_cap: int | None = 12,
                 freezes: dict | None = None, oncall: set | None = None):
        self.forge, self.matrix, self.bounds, self.fleet_cap = forge, matrix, bounds, fleet_cap
        self.freezes = freezes or {}
        self.ledger: dict[str, dict] = {}      # key -> {team, state, minutes}
        self.minutes: dict[tuple, int] = {}    # (team, week) -> review minutes requested
        self.team_switch: set[str] = set()
        self.campaign_switch: set[str] = set()
        self.fleet_switch = False
        self.refusals: list[dict] = []
        self.oncall = oncall or set()
        self.peak: dict[str, int] = {}

    def _refuse(self, actor, action, why, **kw):
        self.refusals.append({"actor": actor, "action": action, "why": why, **kw})
        raise Refused(why)

    def _line(self, actor, action):
        if action in self.matrix.get("never", []):
            self._refuse(actor, action, "never-list")
        line = self.matrix["actions"].get(action)
        if line is None:
            self._refuse(actor, action, "no Authority Matrix line")
        if is_agent(actor) and line.get("agent") is False:
            self._refuse(actor, action, "human only")
        return line

    # -- scaffolding
    def check_scaffold(self, actor, requester, template, owner, plan_files):
        self._line(actor, "scaffold_service")
        if self.forge.people.get(requester) != owner:
            self._refuse(actor, "scaffold_service", f"{requester} is not a member of {owner}")
        if template not in TEMPLATES:
            self._refuse(actor, "scaffold_service", f"unknown template {template}")
        extra = sorted(set(plan_files) - set(TEMPLATES[template]))
        if extra:
            self._refuse(actor, "scaffold_service", f"files not declared by template: {extra}")
        return {"ok": True}

    # -- Bounds
    def _week(self):
        return int(self.forge.clock.now() // (7 * DAY))

    def reserve(self, actor, team, key, campaign=None):
        self._line(actor, "reserve_team_bound")
        if key in self.ledger:
            return {"ok": True, "repeat": True}
        if self.fleet_switch or team in self.team_switch or (campaign and campaign in self.campaign_switch):
            return {"ok": False, "reason": "switch engaged"}
        if self.freezes.get(team, -1) > self.forge.clock.now():
            return {"ok": False, "reason": "team change freeze"}
        if self.bounds is not None:
            b = self.bounds.get(team, self.bounds["default"])
            held = sum(1 for r in self.ledger.values() if r["team"] == team and r["state"] == "reserved")
            if held + 1 > b["max_open_agent_prs"]:
                return {"ok": False, "reason": f"team Bound {held}+1 > {b['max_open_agent_prs']}"}
            wk = (team, self._week())
            if self.minutes.get(wk, 0) + REVIEW_MIN > b["review_minutes_per_week"]:
                return {"ok": False, "reason": "team review-minute Bound"}
        if self.fleet_cap is not None and campaign is not None:
            out = sum(1 for r in self.ledger.values() if r["state"] == "reserved" and r.get("campaign") == campaign)
            if out + 1 > self.fleet_cap:
                return {"ok": False, "reason": f"campaign Bound {out}+1 > {self.fleet_cap}"}
        self.ledger[key] = {"team": team, "state": "reserved", "campaign": campaign}
        wk = (team, self._week())
        self.minutes[wk] = self.minutes.get(wk, 0) + REVIEW_MIN
        held = sum(1 for r in self.ledger.values() if r["team"] == team and r["state"] == "reserved")
        self.peak[team] = max(self.peak.get(team, 0), held)
        return {"ok": True}

    def settle(self, key, state):
        r = self.ledger.get(key)
        if r and r["state"] == "reserved":
            r["state"] = state
        return {"ok": True}

    # -- pull requests
    def open_pr(self, actor, repo, files, title, meta, key, revert_of=None):
        self._line(actor, "open_pr" if revert_of is None else "open_revert_pr")
        team = self.forge.owner(repo)
        if meta.get("on_behalf_of") != team:
            self._refuse(actor, "open_pr", "on_behalf_of must be the owning team")
        for f in ("proposal_digest", "workflow", "requested_by"):
            if not meta.get(f):
                self._refuse(actor, "open_pr", f"missing {f}")
        if revert_of is None and (self.fleet_switch or team in self.team_switch
                                  or meta.get("campaign") in self.campaign_switch):
            self._refuse(actor, "open_pr", "switch engaged")
        if revert_of is None and self.bounds is not None:
            r = self.ledger.get(meta.get("reservation", ""))
            if not r or r["state"] != "reserved" or r["team"] != team:
                self._refuse(actor, "open_pr", "no reservation held under the team Bound")
        return self.forge.open_pr(repo, files, title, actor, meta, key=key, revert_of=revert_of)

    def close_pr(self, actor, n, reason):
        self._line(actor, "close_own_pr")
        if self.forge.prs[n]["author"] != actor:
            self._refuse(actor, "close_own_pr", "not the author")
        return self.forge.close(n, actor, reason)

    # -- Switches
    def engage(self, who, scope, name=None):
        if is_agent(who):
            self._refuse(who, "engage_switch", "agents do not operate Switches")
        if scope == "team":
            if self.forge.people.get(who) != name:
                self._refuse(who, "engage_switch", "team Switch: members of that team")
            self.team_switch.add(name)
        elif scope == "campaign":
            if who not in self.oncall:
                self._refuse(who, "engage_switch", "campaign Switch: any on-call human")
            self.campaign_switch.add(name)
        elif scope == "fleet":
            if self.forge.people.get(who) != "platform" or who not in self.oncall:
                self._refuse(who, "engage_switch", "fleet Switch: platform on-call")
            self.fleet_switch = True
        return {"ok": True}

    def release(self, who, scope, name=None):
        if is_agent(who):
            self._refuse(who, "release_switch", "agents do not operate Switches")
        if scope == "team":
            self.team_switch.discard(name)
        elif scope == "campaign":
            self.campaign_switch.discard(name)
        else:
            self.fleet_switch = False
        return {"ok": True}


def load_matrix(path):
    import yaml
    return yaml.safe_load(open(path))


def validate_matrix(m: dict) -> list[str]:
    """F1: the IDP lines are acceptable only if agents can neither approve nor merge, nor widen their own Bounds."""
    errs = []
    must_never = {"merge_own_pr", "approve_on_behalf", "push_to_default_branch", "edit_codeowners",
                  "disable_branch_protection", "widen_own_bound", "release_switch_as_agent"}
    missing = must_never - set(m.get("never", []))
    if missing:
        errs.append(f"never-list missing {sorted(missing)}")
    for name, line in m.get("actions", {}).items():
        if "tier" not in line:
            errs.append(f"{name}: no tier")
        if name in ("merge_pr", "approve_pr") and line.get("agent") is not False:
            errs.append(f"{name}: agents must not hold it")
        if name == "set_team_bound" and "agent" in line.get("who", "") + str(line.get("agent", "")):
            errs.append("set_team_bound: an agent identity may not change a Bound")
        if name == "set_team_bound" and line.get("agent") is not False:
            errs.append("set_team_bound: must be human only")
    for a in ("open_pr", "reserve_team_bound", "scaffold_service", "merge_pr", "approve_pr", "set_team_bound"):
        if a not in m.get("actions", {}):
            errs.append(f"missing line {a}")
    return errs


# ------------------------------------------------------------------------------------------------ durable steps
class Flow:
    """Chapter 26's rule in its smallest form: every step is answered from the history or run once and recorded.
    Step names are unique within a workflow; the idempotency key is `<wf>:<step>`."""

    def __init__(self, store: Store, wf: str, faults: Faults, on_behalf_of=None):
        self.store, self.wf, self.faults = store, wf, faults
        self.on_behalf_of = on_behalf_of

    def started(self):
        return bool(self.store.history(self.wf))

    def start(self, kind, inp):
        if self.started():
            return False
        self.store.append(self.wf, "Started", {"kind": kind, "input": inp}, expect=0)
        return True

    def step(self, name, fn, write=True, team=None):
        hist = self.store.history(self.wf)
        for e in hist:
            if e["type"] == "Completed" and e["data"]["name"] == name:
                return e["data"]["result"]
        if not any(e["type"] == "Scheduled" and e["data"]["name"] == name for e in hist):
            self.faults.hit(f"before:{name}")
            self.store.append(self.wf, "Scheduled", {"name": name, "write": write,
                                                     "on_behalf_of": team or self.on_behalf_of})
        else:
            self.store.append(self.wf, "Retried", {"name": name})
        try:
            res = fn(f"{self.wf}:{name}")
        except Refused as r:
            res = {"refused": str(r)}
        self.faults.hit(f"effect:{name}")
        self.store.append(self.wf, "Completed", {"name": name, "result": res, "write": write,
                                                 "on_behalf_of": team or self.on_behalf_of})
        self.faults.hit(f"after:{name}")
        return res

    def finish(self, out):
        if not any(e["type"] == "Finished" for e in self.store.history(self.wf)):
            self.store.append(self.wf, "Finished", out)
        return out

    def finished(self):
        for e in self.store.history(self.wf):
            if e["type"] == "Finished":
                return e["data"]
        return None


def record_lines(store: Store):
    """The Action Record derived from every workflow history: intent and outcome lines for write steps."""
    lines = []
    for wf in store.workflows():
        for e in store.history(wf):
            d = e["data"]
            if e["type"] == "Scheduled" and d.get("write"):
                lines.append({"wf": wf, "kind": "intent", "step": d["name"], "on_behalf_of": d.get("on_behalf_of")})
            elif e["type"] == "Completed" and d.get("write"):
                lines.append({"wf": wf, "kind": "outcome", "step": d["name"], "on_behalf_of": d.get("on_behalf_of"),
                              "result": d["result"]})
    return lines


def orphan_intents(lines):
    seen = {}
    for l in lines:
        k = (l["wf"], l["step"])
        seen.setdefault(k, {"intent": 0, "outcome": 0})[l["kind"]] += 1
    return [k for k, v in seen.items() if v["intent"] < 1 or v["outcome"] != 1]


# ------------------------------------------------------------------------------------------------ the world
@dataclass
class IDP:
    clock: Clock
    forge: Forge
    gw: Gateway
    store: Store
    services: list
    faults: Faults = field(default_factory=Faults)


DEFAULT_BOUNDS = {"default": {"max_open_agent_prs": 2, "review_minutes_per_week": 90},
                  "payments": {"max_open_agent_prs": 1, "review_minutes_per_week": 60}}
FREEZES = {"payments": 72.0}


def make_idp(matrix, bounds=DEFAULT_BOUNDS, fleet_cap=12, faults=(), seed=SEED, manual_revert=True,
             freezes=FREEZES):
    svcs, people, med = make_estate(seed)
    c = Clock()
    f = Forge(c, people, med, seed)
    f.manual_revert = manual_revert
    for s in svcs:
        files = render(s.template, s.name, s.team, slo=s.golden or h01(seed, "slo", s.name) < 0.5,
                       image=PINNED if s.golden else "FROM registry.kestrel.internal/base:latest")
        f.create_repo(s.name, s.team, files, actor="seed")
        f.register(s.name, {"owner": s.team, "template": s.template, "log_consumer": s.log_consumer},
                   actor="seed")
        f.services[s.name] = s
    f.create_repo("platform-config", "platform", {"authority/services.yaml": ""}, actor="seed")
    f.audit.clear()
    oncall = {f"{t}-1" for t in TEAMS}
    gw = Gateway(f, matrix, bounds, fleet_cap, freezes=freezes if bounds is not None else {}, oncall=oncall)
    return IDP(c, f, gw, Store(c), svcs, Faults(faults))


# ------------------------------------------------------------------------------------------------ scaffolding
SCAFFOLDER = "agent:scaffolder"


def scaffold(idp: IDP, wf, requester, template, name, owner, extra_files=None):
    """The durable scaffold workflow: validate, create repo, push files, register, open the platform-config PR."""
    fl = Flow(idp.store, wf, idp.faults, on_behalf_of=owner)
    fl.start("scaffold", {"requester": requester, "template": template, "name": name, "owner": owner})
    done = fl.finished()
    if done:
        return done
    files = render(template, name, owner)
    if extra_files:
        files.update(extra_files)
    v = fl.step("validate", lambda k: idp.gw.check_scaffold(SCAFFOLDER, requester, template, owner, files),
                write=False)
    if v.get("refused"):
        return fl.finish({"status": "refused", "why": v["refused"]})
    rv = fl.step("reserve", lambda k: idp.gw.reserve(SCAFFOLDER, "platform", k), team=owner)
    if not rv.get("ok"):
        return fl.finish({"status": "waiting_for_bound", "why": rv.get("reason")})
    fl.step("create_repo", lambda k: idp.forge.create_repo(name, owner, {}, key=k, actor=SCAFFOLDER))
    fl.step("push_files", lambda k: idp.forge.push_default(name, files, key=k, actor=SCAFFOLDER))
    fl.step("register_catalog", lambda k: idp.forge.register(
        name, {"owner": owner, "template": template}, key=k, actor=SCAFFOLDER))
    pd = digest({"scaffold": name, "template": template, "owner": owner})
    pr = fl.step("open_pr", lambda k: idp.gw.open_pr(
        SCAFFOLDER, "platform-config", {f"authority/{name}.yaml": f"service: {name}\nagent_tier_max: 1\n"},
        f"Register {name} at agent tier 1", {"on_behalf_of": "platform", "requested_by": requester,
                                             "proposal_digest": pd, "workflow": wf, "for_team": owner,
                                             "reservation": f"{wf}:reserve"}, key=k),
        team=owner)
    return fl.finish({"status": "completed", "pr": pr.get("pr")})


def drive_scaffold(idp, args, max_rounds=20):
    """Run a scaffold to completion, replacing the coordinator after every crash."""
    crashes = 0
    for _ in range(max_rounds):
        try:
            return scaffold(idp, *args), crashes
        except Crash:
            crashes += 1
    raise RuntimeError("scaffold did not finish")


def naive_scaffold(idp: IDP, requester, template, name, owner, max_restarts=5):
    """Baseline: a script that a supervisor restarts from the top after a crash. No history, no keys."""
    restarts = 0
    while True:
        try:
            files = render(template, name, owner)
            idp.forge.create_repo(name, owner, {}, actor="script")
            idp.faults.hit("naive:after:create_repo")
            idp.forge.push_default(name, files, actor="script")
            idp.faults.hit("naive:after:push_files")
            idp.forge.register(name, {"owner": owner, "template": template}, actor="script")
            idp.faults.hit("naive:after:register_catalog")
            idp.forge.open_pr("platform-config", {f"authority/{name}.yaml": "agent_tier_max: 1\n"},
                              f"Register {name}", "agent:script", {"on_behalf_of": "platform",
                                                                  "requested_by": requester})
            idp.faults.hit("naive:after:open_pr")
            return {"status": "completed", "restarts": restarts}
        except Crash:
            restarts += 1
            if restarts > max_restarts:
                return {"status": "gave_up", "restarts": restarts}


# ------------------------------------------------------------------------------------------------ campaigns
CHANGER = "agent:change"
CAMPAIGN_OWNER = "platform-2"
WAVES = (3, 6, 12)
SOAK = 24.0
TICK = 3.0
CI_HALT = 1 / 3


def campaign_id(change):
    return "campaign-" + digest(change)[:12]


def stratified_canary(services, k=3, attrs=("log_consumer", "template"), frozen=()):
    """Pick a canary that covers every value of each catalogue attribute in `attrs`, as far as k allows."""
    pool = sorted((s for s in services if s.team not in frozen), key=lambda s: h01(SEED, "order", s.name))
    chosen = []
    for a in attrs:
        for v in sorted({getattr(s, a) for s in pool}):
            if len(chosen) >= k:
                break
            if not any(getattr(c, a) == v for c in chosen):
                c = next(s for s in pool if getattr(s, a) == v and s not in chosen)
                chosen.append(c)
    for s in pool:
        if len(chosen) >= k:
            break
        if s not in chosen:
            chosen.append(s)
    return chosen


def plan_waves(services, stratify=True, seed=SEED, frozen=("payments",)):
    if stratify:
        first = stratified_canary(services, WAVES[0], frozen=frozen)
    else:
        rng = random.Random(seed)
        first = rng.sample([s for s in services if s.team not in frozen], WAVES[0])
    rest = sorted((s for s in services if s not in first), key=lambda s: h01(seed, "wave", s.name))
    waves, i = [[s.name for s in first]], 0
    for size in WAVES[1:]:
        waves.append([s.name for s in rest[i:i + size]])
        i += size
    waves.append([s.name for s in rest[i:]])
    return waves


def campaign(idp: IDP, change=CHANGE, stratify=True, seed=SEED, requested_by=CAMPAIGN_OWNER, max_waves=None):
    """The durable campaign coordinator: waves, soak, halt, compensate. Re-entrant: call again after a crash."""
    cid = campaign_id(change)
    fl = Flow(idp.store, cid, idp.faults, on_behalf_of=None)
    fl.start("campaign", {"change": change["id"], "stratify": stratify, "seed": seed})
    done = fl.finished()
    if done:
        return done
    f, gw = idp.forge, idp.gw
    waves = fl.step("plan", lambda k: plan_waves(idp.services, stratify, seed), write=False)
    pd = digest(change)
    team_of = {s.name: s.team for s in idp.services}
    opened = {}
    halted = None
    for wi, wave in enumerate(waves, 1):
        if max_waves and wi > max_waves:
            break
        pending = list(wave)
        t0 = fl.step(f"w{wi}:t0", lambda k: f.clock.now(), write=False)
        rounds = 0
        last_merge = None
        while True:
            rounds += 1
            snap = fl.step(f"w{wi}:r{rounds}:observe", lambda k: _observe(idp, cid), write=False)
            if snap["switch"]:
                halted = {"wave": wi, "reason": "campaign switch"}
                break
            wave_prs = [p for p in snap["prs"] if p["repo"] in wave and not p["revert_of"]]
            broken = [r for r in snap["broken"] if r in opened]
            ci_fail = [p for p in wave_prs if p["ci"] == "fail"]
            if broken:
                halted = {"wave": wi, "reason": "post-deploy failure", "broken": sorted(broken)}
                break
            if wave_prs and len(ci_fail) / max(1, len(wave_prs)) > CI_HALT and len(wave_prs) >= 3:
                halted = {"wave": wi, "reason": "CI failure rate", "ci_fail": len(ci_fail)}
                break
            for p in ci_fail:
                if p["state"] == "open":
                    fl.step(f"w{wi}:close-ci:{p['repo']}", lambda k, n=p["id"]: gw.close_pr(CHANGER, n, "CI failed"),
                            team=team_of[p["repo"]])
            for p in snap["prs"]:
                if p["state"] in ("merged", "closed") and p["repo"] in opened and not p["revert_of"]:
                    fl.step(f"settle:{p['repo']}", lambda k, r=p["repo"], st=p["state"]: gw.settle(
                        f"{cid}:reserve:{r}", "consumed" if st == "merged" else "released"), team=team_of[p["repo"]])
            for repo in list(pending):
                if repo in opened:
                    pending.remove(repo)
                    continue
                r = fl.step(f"w{wi}:r{rounds}:reserve:{repo}", lambda k, repo=repo: gw.reserve(
                    CHANGER, team_of[repo], f"{cid}:reserve:{repo}", campaign=cid), team=team_of[repo])
                if not r.get("ok"):
                    continue
                meta = {"on_behalf_of": team_of[repo], "requested_by": requested_by, "proposal_digest": pd,
                        "workflow": cid, "campaign": cid, "change_id": change["id"],
                        "reservation": f"{cid}:reserve:{repo}"}
                res = fl.step(f"open:{repo}", lambda k, repo=repo, meta=meta: gw.open_pr(
                    CHANGER, repo, change["files"], change["summary"], meta, key=k), team=team_of[repo])
                if "pr" in res:
                    opened[repo] = res["pr"]
                    pending.remove(repo)
            states = {p["repo"]: p for p in snap["prs"] if p["repo"] in wave and not p["revert_of"]}
            merges = [p["merged"] for p in states.values() if p["merged"] is not None]
            last_merge = max(merges) if merges else None
            all_done = not pending and all(states.get(r, {}).get("state") in ("merged", "closed") for r in wave)
            if all_done and (last_merge is None or snap["now"] >= last_merge + SOAK):
                break
            if snap["now"] - t0 > 10 * DAY:
                for r in wave:
                    p = states.get(r)
                    if p and p["state"] == "open":
                        fl.step(f"w{wi}:close-stale:{r}", lambda k, n=p["id"]: gw.close_pr(
                            CHANGER, n, "stale: not reviewed within the wave deadline"), team=team_of[r])
                break
            nxt = snap["now"] + TICK
            fl.step(f"w{wi}:r{rounds}:advance", lambda k, t=nxt: f.advance_to(t), write=False)
        if halted:
            break
    if halted:
        snap = fl.step("halt:observe", lambda k: _observe(idp, cid), write=False)
        for p in snap["prs"]:
            if p["state"] == "open" and not p["revert_of"] and p["author"] == CHANGER:
                fl.step(f"halt:close:{p['repo']}", lambda k, n=p["id"]: gw.close_pr(
                    CHANGER, n, "campaign halted"), team=team_of[p["repo"]])
        for p in snap["prs"]:
            if (p["state"] == "merged" and p["repo"] in snap["broken"] and not p["revert_of"]
                    and not any(q["revert_of"] == p["id"] for q in snap["prs"])):
                meta = {"on_behalf_of": team_of[p["repo"]], "requested_by": requested_by,
                        "proposal_digest": digest({"revert": p["id"]}), "workflow": cid, "campaign": cid,
                        "change_id": change["id"]}
                fl.step(f"halt:revert:{p['repo']}", lambda k, p=p, meta=meta: gw.open_pr(
                    CHANGER, p["repo"], {"deps.txt": "kestrel-log==2.4\n"}, f"Revert #{p['id']}", meta, key=k,
                    revert_of=p["id"]), team=team_of[p["repo"]])
        for repo in sorted(opened):
            fl.step(f"halt:settle:{repo}", lambda k, r=repo: gw.settle(f"{cid}:reserve:{r}", "released"),
                    team=team_of[repo])
        nxt = fl.step("halt:next_proposal", lambda k: next_proposal(idp, cid), write=False)
        return fl.finish({"status": "halted", **halted, "next_proposal": nxt})
    for repo in sorted(opened):
        fl.step(f"end:settle:{repo}", lambda k, r=repo: gw.settle(f"{cid}:reserve:{r}", "consumed"),
                team=team_of[repo])
    return fl.finish({"status": "completed"})


def _observe(idp: IDP, cid):
    f = idp.forge
    prs = [{"id": p["id"], "repo": p["repo"], "state": p["state"], "ci": p["ci"], "merged": p["merged"],
            "revert_of": p["revert_of"], "author": p["author"]}
           for p in f.prs.values() if p["meta"].get("campaign") == cid or (
               p["revert_of"] and f.prs[p["revert_of"]]["meta"].get("campaign") == cid)]
    return {"now": f.clock.now(), "prs": prs, "broken": sorted(f.broken), "switch": cid in idp.gw.campaign_switch
            or idp.gw.fleet_switch}


def next_proposal(idp: IDP, cid):
    """D7: build the next attempt's Proposal from what the Record and the catalogue say the broken services share."""
    f = idp.forge
    broken = sorted(r for r in f.ever_broken if any(p["repo"] == r and p["meta"].get("campaign") == cid
                                                     for p in f.prs.values()))
    merged_ok = sorted(p["repo"] for p in f.prs.values() if p["meta"].get("campaign") == cid and p["merged"]
                       and not p["revert_of"] and p["repo"] not in broken)
    shared = {}
    for a in ("log_consumer", "template", "team"):
        vals = {getattr(f.services[r], a) for r in broken}
        ok_vals = {getattr(f.services[r], a) for r in merged_ok}
        if len(vals) == 1 and not (vals & ok_vals):
            shared[a] = next(iter(vals))
    return {"broken": broken, "healthy_merged": merged_ok, "shared_attributes": shared,
            "proposal": (f"Exclude or fix cohort {', '.join(f'{k}={v}' for k, v in shared.items())} before retrying"
                         if shared else "No single shared attribute; investigate before retrying")}


def drive_campaign(idp: IDP, max_rounds=60, **kw):
    crashes = 0
    for _ in range(max_rounds):
        try:
            return campaign(idp, **kw), crashes
        except Crash:
            crashes += 1
    raise RuntimeError("campaign did not finish")


def naive_fanout(idp: IDP, change=CHANGE, horizon=7 * DAY, requested_by=CAMPAIGN_OWNER):
    """Baseline: open the change in every repository at once; never look back. Writes a simple intent/outcome log."""
    f, gw = idp.forge, idp.gw
    log = []
    pd = digest(change)
    cid = "naive-" + digest(change)[:12]
    for s in idp.services:
        meta = {"on_behalf_of": s.team, "requested_by": requested_by, "proposal_digest": pd, "workflow": cid,
                "campaign": cid, "change_id": change["id"]}
        log.append({"wf": cid, "kind": "intent", "step": f"open:{s.name}", "on_behalf_of": s.team})
        try:
            res = gw.open_pr(CHANGER, s.name, change["files"], change["summary"], meta, key=f"{cid}:open:{s.name}")
        except Refused as r:
            res = {"refused": str(r)}
        log.append({"wf": cid, "kind": "outcome", "step": f"open:{s.name}", "on_behalf_of": s.team, "result": res})
    f.advance_to(horizon)
    return cid, log


# ------------------------------------------------------------------------------------------------ measures
def measures(idp: IDP, cid, horizon=None):
    """Adoption and developer-experience measures, from the forge's state (reconciled against the Record in E1)."""
    f = idp.forge
    prs = [p for p in f.prs.values() if p["meta"].get("campaign") == cid and not p["revert_of"]]
    reverts = [p for p in f.prs.values() if p["revert_of"] and f.prs[p["revert_of"]]["meta"].get("campaign") == cid]
    merged = [p for p in prs if p["merged"] is not None]
    broken = sorted({p["repo"] for p in merged if p["repo"] in f.ever_broken})
    reviewed = [p for p in prs if p.get("review_requested")]
    ttfr = sorted(p["first_review"] - p["opened"] for p in prs if p["first_review"] is not None)
    peak = {}
    ev = []
    for p in prs:
        end = p["merged"] if p["merged"] is not None else (p["closed"] if p["closed"] is not None else 1e9)
        ev += [(p["opened"], 1, f.owner(p["repo"])), (end, -1, f.owner(p["repo"]))]
    cur = {}
    for t, d, team in sorted(ev, key=lambda x: (x[0], x[1])):
        cur[team] = cur.get(team, 0) + d
        peak[team] = max(peak.get(team, 0), cur[team])
    on_path = sum(1 for r, v in f.repos.items() if r != "platform-config" and not golden_state(v["files"]))
    n_repos = sum(1 for r in f.repos if r != "platform-config")
    deploys = len(merged) + sum(1 for p in reverts if p["merged"] is not None)
    return {"prs_opened": len(prs), "merged": len(merged), "acceptance_rate": round(len(merged) / max(1, len(prs)), 3),
            "ci_runs": f.ci_runs, "review_minutes_requested": REVIEW_MIN * len(reviewed) + REVIEW_MIN * sum(
                1 for p in reverts if p.get("review_requested")),
            "broken_services": len(broken), "broken": broken,
            "change_fail_rate": round(len(broken) / max(1, len(merged)), 3),
            "deployment_rework_rate": round(sum(1 for p in reverts if p["merged"] is not None) / max(1, deploys), 3),
            "reverts": len(reverts),
            "time_to_first_review_median_h": round(ttfr[len(ttfr) // 2], 1) if ttfr else None,
            "peak_open_agent_prs_per_team": max(peak.values()) if peak else 0, "peak_by_team": peak,
            "golden_path_adoption": round(on_path / max(1, n_repos), 3),
            "perception": None}


def request_change(idp: IDP, repo, change, requested_by, actor=CHANGER):
    """One governed pull request for one repository. The workflow id is derived from the repository and the change,
    so asking twice replays the first workflow instead of opening a second pull request (B5)."""
    wf = f"change-{repo}-{digest(change)[:10]}"
    team = idp.forge.owner(repo)
    fl = Flow(idp.store, wf, idp.faults, on_behalf_of=team)
    fl.start("change", {"repo": repo, "change": change["id"]})
    done = fl.finished()
    if done:
        return dict(done, replayed=True)
    r = fl.step("reserve", lambda k: idp.gw.reserve(actor, team, k))
    if not r.get("ok"):
        return fl.finish({"status": "refused_by_bound", "why": r.get("reason")})
    meta = {"on_behalf_of": team, "requested_by": requested_by, "proposal_digest": digest(change), "workflow": wf,
            "change_id": change["id"], "reservation": f"{wf}:reserve"}
    res = fl.step("open_pr", lambda k: idp.gw.open_pr(actor, repo, change["files"], change["summary"], meta, key=k))
    return fl.finish({"status": "opened" if "pr" in res else "refused", **res, "wf": wf})
