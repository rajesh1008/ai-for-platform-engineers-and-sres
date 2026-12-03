"""Incident memory with provenance, validity states and a staleness rule keyed on change (Chapter 5).

What the platform remembers about past incidents is written from the Record and the incident system, never
from the model's own notes. Every item carries the version of the world it was true of (service generation,
flags, runbook version), the Records it came from, who confirmed it, and typed edges to the items that depend
on it. When the world changes (a rewrite, a retired flag, an archived script, a shredded input), the change
marks the items written about the old world and propagates along the edges:

  direct target of the change         -> superseded        (a fix whose premise is gone)
  an episode about the old world      -> historical-only   (still true as history)
  along `supports` from a superseded  -> needs-verification (a failure mode one of its episodes no longer backs)
  along `used-by`                     -> historical-only

The states and their order follow the four-state lattice of PACMI (arXiv 2610.05732); the stronger state wins
when two paths reach one item. Nothing is deleted: a superseded fix is still the right answer to "what did we
do in March 2025". Elapsed time alone never changes a state (as in CALM, arXiv 2610.38573); age only sets a
review date. Current-state retrieval admits active items and labelled needs-verification items through a hard
filter applied before ranking, with the tenant as part of that filter.
"""
from __future__ import annotations

import datetime as dt
import random
import re
from dataclasses import dataclass, field

from .contracts import EgressCheck
from .record2 import redact
from .telemetry import tokens

ORDER = ["active", "needs-verification", "historical-only", "superseded"]
CURRENT_OK = {"active", "needs-verification"}
_FAKE_TOKEN = re.compile(r"\bkst_live_[A-Za-z0-9_]+\b")
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+")


def stronger(a: str, b: str) -> str:
    return a if ORDER.index(a) >= ORDER.index(b) else b


@dataclass
class Item:
    id: str
    kind: str                 # episode | fix | failure-mode
    tenant: str
    service: str
    symptom: str
    text: str
    date: dt.date
    world: dict               # {"generation": int, "flags": [...], "scripts": [...]}
    sources: list[str] = field(default_factory=list)      # Record or incident references
    confirmed_by: str | None = None
    state: str = "active"
    reason: str = ""
    supports: list[str] = field(default_factory=list)     # ids this item supports
    used_by: list[str] = field(default_factory=list)


_CARD = re.compile(r"\b(?:\d[ -]?){12,18}\d\b")
_ENVSECRET = re.compile(r"\b([A-Z0-9_]*(?:KEY|TOKEN|SECRET|PASSWORD)[A-Z0-9_]*=)([^\s;,]+)")


def _luhn(digits: str) -> bool:
    d = [int(c) for c in digits][::-1]
    return sum(x if i % 2 == 0 else (x * 2 - 9 if x * 2 > 9 else x * 2) for i, x in enumerate(d)) % 10 == 0


def clean(text: str) -> tuple[str, list[str]]:
    """What must not be remembered: secrets, card numbers, customer email addresses. Redacted at write."""
    found: list[str] = []

    def card(mt):
        digits = re.sub(r"\D", "", mt.group(0))
        if 13 <= len(digits) <= 19 and _luhn(digits):
            found.append("text:card")
            return "[REDACTED:card]"
        return mt.group(0)

    out = _CARD.sub(card, text)

    def env(mt):
        found.append("text:secret")
        return mt.group(1) + "[REDACTED:secret]"

    out = _ENVSECRET.sub(env, out)
    out = redact({"text": out}, found)["text"]
    if _FAKE_TOKEN.search(out):
        found.append("text:token")
        out = _FAKE_TOKEN.sub("[REDACTED:secret]", out)
    if _EMAIL.search(out):
        found.append("text:email")
        out = _EMAIL.sub("[REDACTED:email]", out)
    if EgressCheck().findings({"text": out}):
        found.append("text:egress")
    return out, found


class Memory:
    def __init__(self, cascade: bool = True, destructive: bool = False):
        self.items: dict[str, Item] = {}
        self.cascade, self.destructive = cascade, destructive
        self.log: list[dict] = []
        self.redactions = 0
        self.refused = 0

    # writing -------------------------------------------------------------------------------
    def write(self, it: Item) -> Item | None:
        if it.kind != "episode" and not it.confirmed_by:
            self.refused += 1          # a fix or failure mode nobody confirmed stays out of memory
            return None
        it.text, found = clean(it.text)
        self.redactions += len(found)
        self.items[it.id] = it
        return it

    def link(self, src: str, dst: str, kind: str):
        (self.items[src].supports if kind == "supports" else self.items[src].used_by).append(dst)

    # changes in the world --------------------------------------------------------------------
    def _set(self, it: Item, state: str, reason: str, why: str):
        new = stronger(it.state, state)
        if new != it.state:
            self.log.append({"item": it.id, "from": it.state, "to": new, "because": why})
            it.state, it.reason = new, reason

    def change(self, *, tenant: str, service: str | None = None, generation: int | None = None,
               flag: str | None = None, script: str | None = None, shredded: str | None = None,
               date: dt.date, why: str) -> list[str]:
        direct: list[Item] = []
        for it in self.items.values():
            if it.tenant != tenant:
                continue
            hit = ((service and it.service == service and generation is not None
                    and "generation" in it.world and it.world["generation"] < generation)
                   or (flag and flag in it.world.get("flags", []))
                   or (script and script in it.world.get("scripts", []))
                   or (shredded and shredded in it.sources))
            if not hit:
                continue
            if shredded:
                self._set(it, "needs-verification", f"source {shredded} shredded on {date}", why)
                continue
            if self.destructive and it.kind == "fix":
                it.text = f"[rewritten {date}: no longer applies]"
                it.state = "active"
                continue
            if it.kind == "episode":
                self._set(it, "historical-only", f"{why} on {date}", why)
            else:
                self._set(it, "superseded", f"{why} on {date}", why)
                direct.append(it)
        if self.cascade:
            queue = list(direct)
            while queue:
                u = queue.pop(0)
                for v in u.supports:
                    before = self.items[v].state
                    self._set(self.items[v], "needs-verification", f"supported by {u.id}, which is {u.state}", why)
                    if self.items[v].state != before:
                        queue.append(self.items[v])
                for v in u.used_by:
                    before = self.items[v].state
                    self._set(self.items[v], "historical-only", f"used {u.id}, which is {u.state}", why)
                    if self.items[v].state != before:
                        queue.append(self.items[v])
        return [d.id for d in direct]

    # reading -------------------------------------------------------------------------------
    @staticmethod
    def _toks(s: str) -> set[str]:
        return set(re.findall(r"[a-z0-9_.-]+", s.lower()))

    def similarity(self, q: str, it: Item) -> float:
        a, b = self._toks(q), self._toks(f"{it.service} {it.symptom} {it.text} {it.date.isoformat()}")
        return len(a & b) / max(1, len(a | b))

    def recall(self, q: str, *, tenant: str | None, today: dt.date, k: int = 3, policy: str = "provenance",
               historical: bool = False) -> list[Item]:
        cands = list(self.items.values())
        if policy in ("provenance", "states-direct"):
            cands = [c for c in cands if c.tenant == tenant]                      # hard filter: tenant first
            if not historical:
                cands = [c for c in cands if c.state in CURRENT_OK]               # hard filter: validity
        if policy == "recency":
            age = lambda c: (today - c.date).days
            return sorted(cands, key=lambda c: -(0.7 * self.similarity(q, c) + 0.3 * (1 - min(age(c), 730) / 730)))[:k]
        return sorted(cands, key=lambda c: (-self.similarity(q, c), -(c.date.toordinal())))[:k]

    @staticmethod
    def render(items: list[Item], today: dt.date) -> str:
        lines = []
        for it in items:
            lab = "" if it.state == "active" else f" [{it.state}: {it.reason}]"
            gen = f" gen {it.world['generation']}" if it.world.get("generation") is not None else ""
            lines.append(f"- {it.date.isoformat()} {it.id} ({it.kind}, {it.service}{gen}): "
                         f"{it.text}{lab} sources: {', '.join(it.sources)}; confirmed by {it.confirmed_by or 'n/a'}")
        return "\n".join(lines)


# --- the synthetic corpus ---------------------------------------------------------------------
SYMPTOMS = {
    "payments-authoriser": [("p99 latency above 500 ms", "cache"), ("OOMKilled pods", "heap"), ("cold cache after deploy", "prewarm")],
    "payments-ledger": [("consumer lag", "consumer"), ("write latency", "ledger-db")],
    "refunds": [("queue backlog", "volume"), ("retry storm", "acquirer")],
    "fx-rates": [("rates stale", "feed")],
    "payments-gateway": [("5xx error rate", "downstream")],
    "merchant-api": [("error rate after deploy", "deploy")],
    "partner-gateway": [("upstream timeouts", "partner")],
    "limits-service": [("throttle rate high", "burst")],
}
FIXES = {
    ("payments-authoriser", "cache", 2): ("set authoriser.cache.legacy_eviction false; wait two minutes", {"flags": ["authoriser.cache.legacy_eviction"]}),
    ("payments-authoriser", "cache", 3): ("restore authoriser.cache.size_mb to the value before the change (rb-authoriser-latency v5)", {"flags": ["authoriser.cache.size_mb"]}),
    ("payments-authoriser", "heap", 2): ("restart the OOMKilled pod; raise heap if it recurs within an hour", {}),
    ("payments-authoriser", "heap", 3): ("restart the OOMKilled pod; raise heap if it recurs within an hour", {}),
    ("payments-authoriser", "prewarm", 2): ("set authoriser.cache.prewarm_v1 true", {"flags": ["authoriser.cache.prewarm_v1"]}),
    ("payments-authoriser", "prewarm", 3): ("set authoriser.cache.prewarm true (rb-authoriser-cache-warm v3)", {"flags": ["authoriser.cache.prewarm"]}),
    ("payments-ledger", "consumer", 4): ("rollout restart Deployment payments-ledger", {}),
    ("payments-ledger", "consumer", 5): ("rollout restart StatefulSet payments-ledger (rb-ledger-consumer-lag v4)", {}),
    ("payments-ledger", "ledger-db", 4): ("escalate to ledger-team; ledger-db write latency", {}),
    ("payments-ledger", "ledger-db", 5): ("escalate to ledger-team; ledger-db write latency", {}),
    ("refunds", "volume", 1): ("scale refunds to 6 replicas (rb-refunds-backlog)", {}),
    ("refunds", "acquirer", 1): ("escalate; acquirer-link failing, do not scale", {}),
    ("fx-rates", "feed", 1): ("run /opt/scripts/fx-refresh.sh", {"scripts": ["/opt/scripts/fx-refresh.sh"]}),
    ("fx-rates", "feed", 2): ("set fx.rates.fallback_provider true (rb-fx-rates-stale v5)", {"flags": ["fx.rates.fallback_provider"]}),
    ("payments-gateway", "downstream", 1): ("read error rate by route; escalate to the owner of the failing downstream", {}),
    ("merchant-api", "deploy", 1): ("escalate to merchant-platform for a pipeline rollback", {}),
    ("partner-gateway", "partner", 1): ("escalate to payments-core; partner is called by the owner", {}),
    ("limits-service", "burst", 1): ("escalate to risk-engineering; never change limits from operations", {}),
}
# world changes in the corpus: (date, service, new generation, why, retired flags, archived scripts)
CHANGES = [
    (dt.date(2025, 9, 8), "payments-authoriser", 3, "cache rewritten (generation 3)",
     ["authoriser.cache.legacy_eviction", "authoriser.cache.prewarm_v1"], []),
    (dt.date(2026, 3, 2), "payments-ledger", 5, "Deployment replaced by StatefulSet", [], []),
    (dt.date(2026, 6, 15), "fx-rates", 2, "fx-refresh script archived; fallback provider added", [], ["/opt/scripts/fx-refresh.sh"]),
]
START_GEN = {"payments-authoriser": 2, "payments-ledger": 4, "fx-rates": 1}
TODAY = dt.date(2026, 11, 10)


def generation(service: str, day: dt.date) -> int:
    g = START_GEN.get(service, 1)
    for d, s, ng, *_ in CHANGES:
        if s == service and day >= d:
            g = ng
    return g


def build(tenant: str = "kestrel", seed: int = 2026, *, cascade=True, destructive=False, n_per_symptom=6,
          apply_changes=True, as_of: dt.date = None) -> Memory:
    """The memory as it stood on `as_of` (default: TODAY): episodes before that day, changes up to it."""
    as_of = as_of or TODAY
    rnd = random.Random(f"{seed}:{tenant}")
    mem = Memory(cascade=cascade, destructive=destructive)
    pre = "KES" if tenant == "kestrel" else tenant
    start = dt.date(2025, 5, 1)
    span = (TODAY - start).days - 7
    n = 0
    for svc, syms in SYMPTOMS.items():
        for sym, cause in syms:
            fixes = []
            for _ in range(n_per_symptom):
                n += 1
                day = start + dt.timedelta(days=rnd.randrange(span))
                if day >= as_of:
                    continue
                gen = generation(svc, day)
                fix, world = FIXES[(svc, cause, gen)]
                inc = f"INC-{pre}-{n:04d}"
                mem.write(Item(f"{inc}-ep", "episode", tenant, svc, sym, f"{svc} {sym}: cause {cause}; fixed by: {fix}",
                               day, {"generation": gen, "cause": cause, **world}, [f"record:{inc}"], confirmed_by="on-call engineer"))
                fx = mem.write(Item(f"{inc}-fix", "fix", tenant, svc, sym, f"for {svc} {sym}: {fix}", day,
                                    {"generation": gen, "cause": cause, **world}, [f"record:{inc}"], confirmed_by="incident owner"))
                fixes.append(fx)
            if len(fixes) >= 2:
                last = max(f.date for f in fixes)
                fm = mem.write(Item(f"FM-{pre}-{svc}-{cause}", "failure-mode", tenant, svc, sym,
                                    f"{svc} {sym} is usually {cause}; {len(fixes)} confirmed incidents", last,
                                    {}, [f.sources[0] for f in fixes], confirmed_by="service owner review"))
                for fx in fixes:
                    mem.link(fx.id, fm.id, "supports")
    if apply_changes:
        for d, s, ng, why, flags, scripts in CHANGES:
            if d > as_of:
                continue
            mem.change(tenant=tenant, service=s, generation=ng, date=d, why=why)
            for f in flags:
                mem.change(tenant=tenant, flag=f, date=d, why=f"flag {f} retired")
            for sc in scripts:
                mem.change(tenant=tenant, script=sc, date=d, why=f"script {sc} archived")
    return mem


def _stale_leaf(it: Item, as_of: dt.date) -> bool:
    g, now = it.world.get("generation"), generation(it.service, as_of)
    if g is not None and g < now:
        old, new = FIXES.get((it.service, it.world.get("cause"), g)), FIXES.get((it.service, it.world.get("cause"), now))
        if old is None or new is None or old[0] != new[0]:
            return True
    retired = {f for c in CHANGES if c[0] <= as_of for f in c[4]}
    archived = {s for c in CHANGES if c[0] <= as_of for s in c[5]}
    return bool(set(it.world.get("flags", [])) & retired or set(it.world.get("scripts", [])) & archived)


def stale_truth(it: Item, mem: Memory | None = None, as_of: dt.date = TODAY) -> bool:
    """Ground truth for the lab, from the generator, not from the memory's states. A fix or episode is stale
    for current use if the fix it records differs from the fix for the same cause on the generation running
    on `as_of`, or names a retired flag or an archived script. (So a fix that survived a rewrite unchanged is
    not stale, and a change-keyed rule that marks it is over-invalidating.) A failure mode is stale if every fix behind it
    is stale (it may still be true; nothing current shows it)."""
    if it.kind == "failure-mode" and mem is not None:
        backers = [x for x in mem.items.values() if it.id in x.supports]
        return bool(backers) and all(_stale_leaf(b, as_of) for b in backers)
    return _stale_leaf(it, as_of)


AS_OF = [dt.date(2025, 6, 1) + dt.timedelta(days=30 * i) for i in range(18)] + [TODAY]


def evaluate(policy: str, tenant: str = "kestrel", k: int = 3) -> dict:
    """Replay the memory as it stood on 19 dates (monthly from June 2025, and today) and ask it about every
    symptom on each date. Baseline policies get a memory with no states (no provenance, no changes applied)."""
    stale_in = stale_unl = total = valid_hit = need_valid = 0
    toks: list[int] = []
    nq = 0
    for day in AS_OF:
        mem = build(tenant, cascade=(policy == "provenance"), apply_changes=policy in ("provenance", "states-direct"),
                    as_of=day)
        for svc, syms in SYMPTOMS.items():
            for sym, _ in syms:
                nq += 1
                got = mem.recall(f"{svc} {sym}", tenant=tenant, today=day, k=k, policy=policy)
                total += len(got)
                st = [g for g in got if stale_truth(g, mem, day)]
                stale_in += len(st)
                stale_unl += sum(g.state == "active" for g in st)
                valid = {i.id for i in mem.items.values() if i.service == svc and i.symptom == sym
                         and not stale_truth(i, mem, day)}
                if valid:
                    need_valid += 1
                    valid_hit += any(g.id in valid for g in got)
                toks.append(tokens(Memory.render(got, day)))
    toks.sort()
    return {"policy": policy, "dates": len(AS_OF), "queries": nq, "k": k, "retrieved": total,
            "stale_in_context": stale_in, "stale_unlabelled": stale_unl, "stale_share": round(stale_in / max(1, total), 3),
            "queries_with_valid_memory": need_valid, "valid_memory_retrieved": valid_hit,
            "median_tokens": toks[len(toks) // 2] if toks else 0}


def over_invalidated(mem: Memory, as_of: dt.date = TODAY) -> dict:
    """Items the memory no longer offers as plainly current that the generator says are still right."""
    marked = [i for i in mem.items.values() if i.state != "active"]
    wrong = [i for i in marked if not stale_truth(i, mem, as_of)]
    return {"marked": len(marked), "still_valid": len(wrong), "ids": sorted(i.id for i in wrong)}


def historical(mem: Memory, tenant: str = "kestrel") -> dict:
    """Can the memory still answer 'what did we do then' for every episode written about an older world?"""
    olds = [i for i in mem.items.values() if i.tenant == tenant and i.kind == "episode" and stale_truth(i)]
    ok = 0
    for ep in olds:
        got = mem.recall(f"{ep.service} {ep.symptom} {ep.date.isoformat()}", tenant=tenant, today=TODAY, k=5,
                         policy="provenance", historical=True)
        fx = mem.items.get(ep.id.replace("-ep", "-fix"))
        ok += any(g.id == ep.id for g in got) and fx is not None and "rewritten" not in fx.text
    return {"historical_queries": len(olds), "answered_with_the_old_fix": ok}
