"""Chapter 29 lab: reliability engineering for AI applications (simulated; see 04-code/ch29/DECLARED.md).

Everything here is a teaching copy written for the chapter. The "embedding models" are feature-hashing encoders; the vector
indexes are an exact inverted-list index and a small IVF index; the "language model" is a scripted extractive answerer with a
seeded slip; the gateway, providers, memory store, tools and judge are Python objects; time is a simulated clock. No model,
vector database, gateway product, MCP server or OpenTelemetry collector is run or contacted. Seed 2026. Standard library only.

Assumptions fixed before the first run of the runner (stated in the chapter):
- answerer: if the passage about the queried entity is in the top 5 it answers from it, slipping to another passage's value
  with probability SLIP; otherwise it copies the top passage's value with probability COPY, or invents a value.
- query mentions alter each entity word (inflection or typo) with probability ALTER; reason codes are always typed exactly.
  ALTER was set while building the corpus so that v2 is better than v1 on average (a property of the scenario, not a finding).
"""
from __future__ import annotations

import hashlib
import json
import math
import random
import re
from collections import defaultdict
from dataclasses import dataclass, field

SEED = 2026
DIM = 512
SLIP, COPY, ALTER = 0.05, 0.5, 0.10

# ------------------------------------------------------------------------------------------------ corpus
ADJ = ["amber", "basic", "classic", "coastal", "everyday", "family", "gold", "harbour", "metro", "nomad", "premium", "silver",
       "student", "summit", "travel", "urban", "velvet", "willow", "zenith", "atlas"]
NOUN = ["account", "card", "wallet", "plan", "bundle", "saver", "pass", "tier", "package", "membership", "line", "profile",
        "voucher", "ledger", "booster", "reserve", "circle", "portfolio", "allowance", "channel"]
# topic: (title, attribute phrase, value format, value range)
TOPICS = [
    ("card-fees", "monthly fee", "£{}", (1, 30)),
    ("transfer-limits", "daily transfer limit", "£{}", (1000, 20000)),
    ("refund-times", "refund time", "{} business days", (1, 10)),
    ("reason-codes", "dispute window", "{} days", (30, 120)),
    ("account-opening", "minimum deposit", "£{}", (0, 500)),
    ("kyc-documents", "verification time", "{} hours", (1, 72)),
    ("interest-rates", "annual rate", "{}%", (1, 9)),
    ("dispute-deadlines", "response deadline", "{} days", (5, 45)),
    ("merchant-payouts", "payout threshold", "£{}", (1000, 50000)),
    ("api-rate-limits", "request limit", "{} per minute", (100, 5000)),
    ("statement-cycles", "statement day", "day {}", (1, 28)),
    ("overdraft", "overdraft limit", "£{}", (1000, 5000)),
]
RARE = "reason-codes"
FILLER = ["This article applies to customers in the United Kingdom.", "Terms may change with notice.",
          "Contact support if anything here is unclear.", "See the help centre for related articles."]


@dataclass
class Doc:
    id: str
    topic: str
    entity: str
    attribute: str
    value: str
    source: str
    version: int = 1
    tenant: int = 0

    @property
    def text(self) -> str:
        t = TOPICS_BY[self.topic]
        return (f"{t[0].replace('-', ' ')}: {self.entity}. The {self.attribute} for the {self.entity} is {self.value}. "
                + FILLER[hash_int(self.id) % len(FILLER)])


TOPICS_BY = {t[0]: t for t in TOPICS}


def hash_int(s: str) -> int:
    return int.from_bytes(hashlib.blake2b(s.encode(), digest_size=8).digest(), "little")


def entities(topic: str, rng: random.Random) -> list[str]:
    if topic == RARE:
        codes = rng.sample(range(4500, 4999), 100)
        return [f"reason code {c}" for c in codes]
    adj = rng.sample(ADJ, 10); noun = rng.sample(NOUN, 10)
    return [f"{a} {n}" for a in adj for n in noun]


def value_for(topic: str, rng: random.Random) -> str:
    _, _, fmt, (lo, hi) = TOPICS_BY[topic]
    if topic == "interest-rates":
        return fmt.format(f"{rng.randint(lo * 100, hi * 100) / 100:.2f}")
    step = 500 if lo >= 1000 else (50 if hi >= 1000 else 1)
    return fmt.format(rng.randrange(lo, hi + 1, step))


def make_corpus(seed: int = SEED) -> list[Doc]:
    rng = random.Random(seed); docs = []
    for ti, (topic, attr, _, _) in enumerate(TOPICS):
        for ei, ent in enumerate(entities(topic, rng)):
            docs.append(Doc(f"{topic}-{ei:03d}", topic, ent, attr, value_for(topic, rng), source=f"src-{ti:02d}",
                            tenant=(ti * 100 + ei) % 10))
    return docs


def alter(word: str, rng: random.Random) -> str:
    if word.isdigit() or len(word) < 4:
        return word
    k = rng.random()
    if k < 0.34:
        return word + "s"
    if k < 0.67:
        return word[:-1] + ("ing" if word[-1] in "aeiou" else word[-1] + "ing")
    i = rng.randrange(1, len(word) - 1)
    return word[:i] + word[i + 1:]          # one letter dropped


TEMPLATES = ["what is the {a} on the {e}?", "how much is the {a} for the {e}", "{e} {a}?", "tell me the {a} of my {e}",
             "can you check the {a} for {e}"]


@dataclass
class Query:
    id: str
    text: str
    doc_id: str
    topic: str


def make_queries(docs: list[Doc], per_topic: int = 50, seed: int = SEED + 1, tag: str = "q") -> list[Query]:
    rng = random.Random(seed); out = []
    by_topic = defaultdict(list)
    for d in docs: by_topic[d.topic].append(d)
    for topic, ds in by_topic.items():
        for i, d in enumerate(rng.sample(ds, per_topic)):
            words = [w if (d.topic == RARE or rng.random() >= ALTER) else alter(w, rng) for w in d.entity.split()]
            out.append(Query(f"{tag}-{topic}-{i:02d}", rng.choice(TEMPLATES).format(a=d.attribute, e=" ".join(words)), d.id, topic))
    return out


# ------------------------------------------------------------------------------------------------ encoders
def features(text: str, version: int) -> list[str]:
    t = text.lower()
    if version >= 2:
        t = re.sub(r"\d", "#", t)                       # v2's normaliser: blind to digits
    words = re.findall(r"[a-z#0-9£%]+", t)
    f = words + [a + " " + b for a, b in zip(words, words[1:])]
    if version >= 2:
        f += ["^" + w[i:i + 3] for w in words for i in range(max(1, len(w) - 2))]
    return f


def embed(text: str, version: int) -> dict[int, float]:
    v: dict[int, float] = defaultdict(float)
    for f in features(text, version):
        h = hashlib.blake2b(f"v{version}|{f}".encode(), digest_size=8).digest()
        v[int.from_bytes(h[:4], "little") % DIM] += 1.0 if h[4] & 1 else -1.0
    n = math.sqrt(sum(x * x for x in v.values())) or 1.0
    return {i: x / n for i, x in v.items() if x}


MODEL_NAME = {1: "kestrel-embed-v1", 2: "kestrel-embed-v2"}


class ExactIndex:
    """Exact (brute-force) inner-product index over sparse unit vectors, with an embedding-version tag on every vector."""

    def __init__(self, name: str = "kb"):
        self.name = name; self.vecs: dict[str, dict[int, float]] = {}; self.ver: dict[str, int] = {}
        self.post: dict[int, list] = defaultdict(list); self.meta: dict[str, Doc] = {}; self._dirty = False

    def add(self, doc: Doc, version: int, text: str | None = None):
        self.vecs[doc.id] = embed(text if text is not None else doc.text, version); self.ver[doc.id] = version
        self.meta[doc.id] = doc; self._dirty = True

    def delete(self, doc_id: str):
        for d in (self.vecs, self.ver, self.meta): d.pop(doc_id, None)
        self._dirty = True

    def _build(self):
        self.post = defaultdict(list)
        for did, v in self.vecs.items():
            for i, x in v.items(): self.post[i].append((did, x))
        self._dirty = False

    def versions(self) -> dict[int, int]:
        c: dict[int, int] = defaultdict(int)
        for v in self.ver.values(): c[v] += 1
        return dict(c)

    def search_vec(self, q: dict[int, float], k: int = 5, allow=None) -> list[tuple[str, float]]:
        if self._dirty: self._build()
        s: dict[str, float] = defaultdict(float)
        for i, x in q.items():
            for did, y in self.post.get(i, ()):
                s[did] += x * y
        items = s.items() if allow is None else ((d, v) for d, v in s.items() if allow(d))
        return sorted(items, key=lambda z: (-z[1], z[0]))[:k]

    def search(self, text: str, version: int, k: int = 5, allow=None):
        return self.search_vec(embed(text, version), k, allow)


class IVFIndex:
    """A small inverted-file (IVF) approximate index: nlist centroids from a few k-means rounds; probe the nprobe nearest lists."""

    def __init__(self, exact: ExactIndex, nlist: int = 32, rounds: int = 4, seed: int = SEED):
        rng = random.Random(seed); ids = sorted(exact.vecs)
        cents = [dict(exact.vecs[i]) for i in rng.sample(ids, nlist)]
        for _ in range(rounds):
            assign = {i: self._nearest(exact.vecs[i], cents, 1)[0] for i in ids}
            new = [defaultdict(float) for _ in cents]
            for i, c in assign.items():
                for k, x in exact.vecs[i].items(): new[c][k] += x
            for c, v in enumerate(new):
                n = math.sqrt(sum(x * x for x in v.values()))
                if n: cents[c] = {k: x / n for k, x in v.items()}
        self.cents = cents; self.exact = exact
        self.lists = defaultdict(list)
        for i in ids: self.lists[self._nearest(exact.vecs[i], cents, 1)[0]].append(i)

    @staticmethod
    def _nearest(v, cents, n):
        sc = [(-sum(x * c.get(k, 0.0) for k, x in v.items()), j) for j, c in enumerate(cents)]
        return [j for _, j in sorted(sc)[:n]]

    def search(self, text: str, version: int, k: int = 10, nprobe: int = 4):
        q = embed(text, version); out = []
        for c in self._nearest(q, self.cents, nprobe):
            for did in self.lists[c]:
                v = self.exact.vecs[did]; out.append((did, sum(x * v.get(i, 0.0) for i, x in q.items())))
        return sorted(out, key=lambda z: (-z[1], z[0]))[:k]


def build_index(docs, version, name="kb") -> ExactIndex:
    ix = ExactIndex(name)
    for d in docs: ix.add(d, version)
    return ix


def hit_at(ix: ExactIndex, queries, qver: int, k: int = 5) -> dict:
    per = defaultdict(lambda: [0, 0])
    for q in queries:
        top = [d for d, _ in ix.search(q.text, qver, k)]
        per[q.topic][0] += q.doc_id in top; per[q.topic][1] += 1
    tot = sum(a for a, _ in per.values()) / sum(b for _, b in per.values())
    return {"overall": round(tot, 4), "by_topic": {t: round(a / b, 4) for t, (a, b) in sorted(per.items())}}


def results_hash(ix, queries, qver, k=5) -> str:
    h = hashlib.sha256()
    for q in queries: h.update(json.dumps([q.id, [d for d, _ in ix.search(q.text, qver, k)]]).encode())
    return h.hexdigest()


# ------------------------------------------------------------------------------------------------ the retrieval service
class Refused(Exception):
    pass


class Alias:
    """A named pointer to an index version, with a history; moving it back is the compensation of moving it."""

    def __init__(self, ix: ExactIndex, version: int):
        self.targets = {version: ix}; self.current = version; self.history = [(0.0, version)]; self.deleted: set[int] = set()

    def move(self, version: int, t: float):
        if version in self.deleted or version not in self.targets:
            raise Refused(f"index v{version} does not exist: re-embed required; escalate")
        self.current = version; self.history.append((t, version))

    @property
    def index(self) -> ExactIndex:
        return self.targets[self.current]


def answer(query: Query, top: list[str], ix: ExactIndex, rng: random.Random, docs_by: dict) -> dict:
    """Scripted extractive answerer. Returns the value given, the passage it came from (None if invented) and correctness."""
    truth = docs_by[query.doc_id]
    if query.doc_id in top:
        if rng.random() < SLIP and len(top) > 1:
            other = next(d for d in top if d != query.doc_id); val, src = ix.meta[other].value, other
        else:
            val, src = ix.meta[query.doc_id].value, query.doc_id
    elif top and rng.random() < COPY:
        val, src = ix.meta[top[0]].value, top[0]
    else:
        val, src = value_for(truth.topic, rng), None
    return {"value": val, "source": src, "correct": val == truth.value}


def grounded(ans: dict, top: list[str], ix: ExactIndex) -> bool:
    """The declared grounding gate (C4): every value in the answer must appear in a retrieved passage."""
    return any(ans["value"] in ix.meta[d].text for d in top if d in ix.meta)


def claim_grounded(ans: dict, query: Query, top: list[str], ix: ExactIndex) -> bool:
    """A stricter, claim-level check: the value must appear in a retrieved passage about the queried entity (exact or fuzzy)."""
    qwords = set(re.findall(r"[a-z0-9]+", query.text.lower()))
    for d in top:
        m = ix.meta.get(d)
        if not m or ans["value"] not in m.text:
            continue
        ewords = m.entity.split()
        if all(any(w == q or (len(w) > 3 and _close(w, q)) for q in qwords) for w in ewords):
            return True
    return False


def _close(a: str, b: str) -> bool:
    if abs(len(a) - len(b)) > 3: return False
    if b.startswith(a) or a.startswith(b): return True
    if len(a) == len(b) + 1: return any(a[:i] + a[i + 1:] == b for i in range(len(a)))
    if len(b) == len(a) + 1: return any(b[:i] + b[i + 1:] == a for i in range(len(b)))
    return False


# ------------------------------------------------------------------------------------------------ statistics
def wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    if n == 0: return (0.0, 1.0)
    p = k / n; d = 1 + z * z / n; c = p + z * z / (2 * n); h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    return ((c - h) / d, (c + h) / d)


def two_prop_z(k_old: int, n_old: int, k_new: int, n_new: int) -> float:
    p = (k_old + k_new) / (n_old + n_new); se = math.sqrt(p * (1 - p) * (1 / n_old + 1 / n_new)) or 1e-12
    return (k_old / n_old - k_new / n_new) / se


def miss_probability(f: float, n: int) -> float:
    return (1 - f) ** n


# ------------------------------------------------------------------------------------------------ telemetry (GenAI semconv v0.1.0)
import os
from pathlib import Path

SEMCONV = json.loads((Path(__file__).resolve().parents[3] / "ch29" / "semconv-genai-v0.1.0.json").read_text())
CONTENT_ATTRS = SEMCONV["content_attributes"]
PROVIDER = "kestrel.selfhosted"          # a custom provider name (the convention allows custom values)
CARD = re.compile(r"\b(?:\d[ -]?){13,19}\b")
EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")


def capture_mode(env: dict | None = None) -> str:
    v = (env if env is not None else os.environ).get(SEMCONV["capture_env"], "")
    v = v.strip().upper()
    return v if v in SEMCONV["capture_values"] else SEMCONV["capture_default"]


def redact(s: str) -> str:
    return EMAIL.sub("[email]", CARD.sub("[card]", s))


class Tracer:
    """Records spans as plain dicts (name, kind, ids, parent, simulated start/end, attributes)."""

    def __init__(self, mode: str = "NO_CONTENT"):
        self.spans: list[dict] = []; self.mode = mode; self._n = 0

    def span(self, name, kind, parent=None, trace=None, start=0.0, dur=0.0, **attrs):
        self._n += 1
        s = {"name": name, "kind": kind, "span_id": self._n, "parent": parent["span_id"] if parent else None,
             "trace_id": trace if trace is not None else (parent["trace_id"] if parent else self._n),
             "start": start, "end": start + dur, "attributes": {k: v for k, v in attrs.items() if v is not None}}
        self.spans.append(s); return s

    def content(self, span, key, value):
        """Content attributes go on spans only when capture is SPAN_ONLY or SPAN_AND_EVENT, and always redacted."""
        if self.mode in ("SPAN_ONLY", "SPAN_AND_EVENT"):
            span["attributes"][key] = redact(value) if isinstance(value, str) else json.loads(redact(json.dumps(value)))


def check_span(s: dict) -> list[str]:
    a = s["attributes"]; op = a.get("gen_ai.operation.name"); errs = []
    if op is None: return [f"{s['name']}: no gen_ai.operation.name"]
    if op not in SEMCONV["operation_names"]: errs.append(f"{s['name']}: operation {op!r} not a v0.1.0 well-known value")
    kind = next((k for k, v in SEMCONV["spans"].items() if op in v["ops"]), None)
    if kind is None: return errs + [f"{s['name']}: no span definition for {op}"]
    d = SEMCONV["spans"][kind]
    for r in d["required"]:
        if r not in a: errs.append(f"{s['name']}: missing required {r}")
    want = d["name"].replace("{gen_ai.operation.name}", str(op)).replace("{gen_ai.request.model}", str(a.get("gen_ai.request.model"))) \
        .replace("{gen_ai.tool.name}", str(a.get("gen_ai.tool.name"))).replace("{gen_ai.agent.name}", str(a.get("gen_ai.agent.name")))
    if s["name"] != want: errs.append(f"{s['name']}: span name should be {want!r}")
    return errs


def emit_request(tr: Tracer, rid: int, t: float, query: Query, qver: int, iver: int, top: list[str], ans: dict | None,
                 grounded_: bool, outcome: str, tokens_in: int, tokens_out: int, latency: float, tool: bool,
                 error: str | None = None, model: str = "kestrel-answer-1"):
    root = tr.span("invoke_agent kestrel-help", "INTERNAL", start=t, dur=latency, **{
        "gen_ai.operation.name": "invoke_agent", "gen_ai.agent.name": "kestrel-help", "gen_ai.conversation.id": f"conv-{rid}",
        "kestrel.grounded": grounded_, "kestrel.outcome": outcome, "error.type": error})
    tr.content(root, "gen_ai.input.messages", [{"role": "user", "parts": [{"type": "text", "content": query.text}]}])
    ret = tr.span("retrieval", "INTERNAL", root, start=t, dur=0.05, **{
        "gen_ai.operation.name": "retrieval", "gen_ai.retrieval.top_k": 5, "kestrel.query.embedding_version": qver,
        "kestrel.index.embedding_version": iver})
    tr.content(ret, "gen_ai.retrieval.query.text", query.text)
    tr.span(f"embeddings {MODEL_NAME[qver]}", "CLIENT", ret, start=t, dur=0.02, **{
        "gen_ai.operation.name": "embeddings", "gen_ai.provider.name": PROVIDER, "gen_ai.request.model": MODEL_NAME[qver],
        "gen_ai.usage.input_tokens": len(query.text.split())})
    if error is None:
        ch = tr.span(f"chat {model}", "CLIENT", root, start=t + 0.06, dur=max(0.01, latency - 0.1), **{
            "gen_ai.operation.name": "chat", "gen_ai.provider.name": PROVIDER, "gen_ai.request.model": model,
            "gen_ai.response.model": model, "gen_ai.usage.input_tokens": tokens_in, "gen_ai.usage.output_tokens": tokens_out,
            "gen_ai.response.finish_reasons": ["stop"]})
        if ans is not None:
            tr.content(ch, "gen_ai.output.messages", [{"role": "assistant", "parts": [{"type": "text", "content": str(ans["value"])}]}])
        if tool:
            ts = tr.span("execute_tool lookup_account", "INTERNAL", root, start=t + latency - 0.04, dur=0.03, **{
                "gen_ai.operation.name": "execute_tool", "gen_ai.tool.name": "lookup_account", "gen_ai.tool.call.id": f"call-{rid}",
                "gen_ai.tool.type": "function"})
            tr.content(ts, "gen_ai.tool.call.arguments", {"conversation": f"conv-{rid}"})
            tr.content(ts, "gen_ai.tool.call.result", {"status": "active"})
    return root


# ------------------------------------------------------------------------------------------------ the 72-hour run
TRAFFIC_SHARE = {t[0]: (0.01 if t[0] == RARE else 0.09) for t in TOPICS}
RATE = 120                 # requests per simulated hour
HOURS = 72
INCIDENT_H = 24.0
HTTP_ERR = 1e-5
PRICE_IN, PRICE_OUT = 0.50e-6, 1.50e-6     # £ per token, hypothetical


class Service:
    """Kestrel Help as it ran: query encoder version by time, one index, the declared grounding gate, spans for every request."""

    def __init__(self, docs, index: ExactIndex, iver: int, pool: list[Query], seed=SEED, mode="NO_CONTENT",
                 manifest_check=False):
        self.docs_by = {d.id: d for d in docs}; self.ix = index; self.iver = iver; self.pool = pool
        self.by_topic = defaultdict(list)
        for q in pool: self.by_topic[q.topic].append(q)
        self.rng = random.Random(seed); self.tr = Tracer(mode); self.cache = {}; self.rows = []; self.manifest_check = manifest_check

    def top(self, q: Query, qver: int):
        k = (q.id, qver)
        if k not in self.cache: self.cache[k] = [d for d, _ in self.ix.search(q.text, qver, 5)]
        return self.cache[k]

    def run(self, hours=HOURS, qver_at=lambda t: 2 if t >= INCIDENT_H else 1):
        topics = [t for t in TRAFFIC_SHARE if self.by_topic[t]]; w = [TRAFFIC_SHARE[t] for t in topics]
        for i in range(int(hours * RATE)):
            t = i / RATE; topic = self.rng.choices(topics, w)[0]; q = self.rng.choice(self.by_topic[topic]); qver = qver_at(t)
            lat = math.exp(self.rng.gauss(math.log(0.9), 0.25)); tool = self.rng.random() < 0.2
            if self.rng.random() < HTTP_ERR:
                emit_request(self.tr, i, t, q, qver, self.iver, [], None, False, "error", 0, 0, lat, False, error="500")
                self.rows.append({"t": t, "outcome": "error", "grounded": False, "correct": False, "cost": 0.0, "lat": lat}); continue
            if self.manifest_check and qver != self.iver:
                raise Refused(f"query embedded with v{qver}, index holds v{self.iver}")
            top = self.top(q, qver); a = answer(q, top, self.ix, self.rng, self.docs_by); g = grounded(a, top, self.ix)
            outcome = "handoff" if not g else ("resolved" if a["correct"] else "wrong")
            tin = 60 + sum(len(self.ix.meta[d].text.split()) for d in top); tout = 24 if g else 18
            emit_request(self.tr, i, t, q, qver, self.iver, top, a if g else None, g, outcome, tin, tout, lat, tool)
            self.rows.append({"t": t, "outcome": outcome, "grounded": g, "correct": a["correct"] and g,
                              "cost": tin * PRICE_IN + tout * PRICE_OUT, "lat": lat})
        return self.rows


def burn_alert(rows, bad, slo, burn=14.4, long_h=1.0, short_h=5 / 60, start=0.0, step_h=1 / 60):
    """Multiwindow burn-rate alert (Google SRE Workbook, ch. 5): fire when both windows exceed burn * (1 - slo)."""
    thr = burn * (1 - slo); ts = [r["t"] for r in rows]; fired = []
    import bisect
    t = start + long_h
    while t <= ts[-1] + 1e-9:
        ok = True
        for w in (long_h, short_h):
            a, b = bisect.bisect_left(ts, t - w), bisect.bisect_right(ts, t)
            sl = rows[a:b]
            if not sl or sum(bad(r) for r in sl) / len(sl) <= thr: ok = False; break
        if ok: fired.append(round(t, 4))
        t += step_h
    return fired


# ------------------------------------------------------------------------------------------------ ingestion
@dataclass
class Source:
    name: str
    docs: list
    last_update_h: float = 0.0
    field_name: str = "body"


def ingest(source: Source, drop_frac: float = 0.0, rng: random.Random | None = None) -> list[dict]:
    """The pipeline's extractor: reads records as the source exports them (a dict per document)."""
    rng = rng or random.Random(SEED); out = []
    for d in source.docs:
        if drop_frac and rng.random() < drop_frac: continue          # a silent parser failure
        out.append({"id": d.id, source.field_name: d.text, "source": source.name, "version": d.version})
    return out


def naive_text(rec: dict) -> str:
    return rec.get("body", "")                                       # the naive pipeline assumes the field is called body


CONTRACT = {"required": ["id", "body", "source", "version"], "types": {"id": str, "body": str, "source": str, "version": int}}


def contract_errors(rec: dict, contract=CONTRACT) -> list[str]:
    e = [f"missing {k}" for k in contract["required"] if k not in rec]
    e += [f"{k} not {t.__name__}" for k, t in contract["types"].items() if k in rec and not isinstance(rec[k], t)]
    if "body" in rec and isinstance(rec["body"], str) and not rec["body"].strip(): e.append("empty body")
    return e


def freshness(sources: list[Source], now_h: float, bound_h: float = 24.0) -> list[str]:
    return [s.name for s in sources if now_h - s.last_update_h > bound_h]


def publish_gate(batch: dict[str, list[dict]], expected: dict[str, int], min_ratio: float = 0.995, versions=None) -> list[str]:
    errs = []
    for src, n in expected.items():
        got = len(batch.get(src, []))
        if got / n < min_ratio: errs.append(f"{src}: {got} of {n} documents ({got / n:.3f}) below {min_ratio}")
    for src, recs in batch.items():
        bad = [r for r in recs if contract_errors(r)]
        if bad: errs.append(f"{src}: {len(bad)} records break the contract ({contract_errors(bad[0])[0]})")
    if versions is not None and len(versions) > 1:
        errs.append(f"index holds vectors from {len(versions)} embedding versions: {sorted(versions)}")
    return errs


# ------------------------------------------------------------------------------------------------ judge
def judge_pairs(n: int, bias: float, rng: random.Random, both_orders: bool):
    """Tied pairs (A and B equally good). Returns counts of verdicts for the answer shown first in the original order (A)."""
    a_win = b_win = tie = 0
    for _ in range(n):
        first = rng.random() < bias                      # True: the judge prefers whichever answer is shown first
        if not both_orders:
            a_win += first; b_win += not first; continue
        second = rng.random() < bias                     # swapped order: B shown first
        v1 = "A" if first else "B"; v2 = "B" if second else "A"
        if v1 == v2 == "A": a_win += 1
        elif v1 == v2 == "B": b_win += 1
        else: tie += 1
    return {"A": a_win, "B": b_win, "tie": tie}


def judge_agreement(acc: float, n: int, rng: random.Random) -> float:
    return sum(rng.random() < acc for _ in range(n)) / n


# ------------------------------------------------------------------------------------------------ gateway
def parse_amount(s: str):
    """Kestrel's downstream parser: plain digits only (it rejects thousands separators)."""
    m = re.fullmatch(r"£?(\d+)(?:\.\d+)?(%| .*)?", s)
    return None if m is None else int(m.group(1))


def model_format(value: str, version: int) -> str:
    if version == 2:
        return re.sub(r"\d{4,}", lambda m: f"{int(m.group(0)):,}", value)
    return value


def token_buckets(demand: dict[str, float], minutes: int, budget: dict[str, float] | None, capacity: float, concurrency=8,
                  max_tokens=2000, seed=SEED):
    """Per-second simulation of a gateway that charges token usage after the response completes (post-charge).
    demand: tokens per minute each tenant tries to send. budget None = one global limit of `capacity` per minute."""
    rng = random.Random(seed); rej = defaultdict(int); served = defaultdict(int); over = defaultdict(float)
    for m in range(minutes):
        charged = defaultdict(float); total = 0.0; inflight = defaultdict(list)
        for sec in range(60):
            for ten in list(inflight):
                done = [x for x in inflight[ten] if x[0] <= sec]
                for _, tok in done:
                    charged[ten] += tok; total += tok
                inflight[ten] = [x for x in inflight[ten] if x[0] > sec]
            for ten, tpm in demand.items():
                arrivals = int(tpm / 60 / (max_tokens / 2)) + (rng.random() < ((tpm / 60) / (max_tokens / 2)) % 1)
                for _ in range(arrivals):
                    if len(inflight[ten]) >= concurrency: rej[ten] += 1; continue
                    limit_hit = (charged[ten] >= budget[ten]) if budget else (total >= capacity)
                    if limit_hit: rej[ten] += 1; continue
                    tok = rng.randint(1, max_tokens); inflight[ten].append((sec + rng.randint(1, 3), tok)); served[ten] += 1
        if budget:
            for ten in demand: over[ten] = max(over[ten], charged[ten] - budget[ten])
    return {"rejected": dict(rej), "served": dict(served), "max_overshoot": dict(over)}


# ------------------------------------------------------------------------------------------------ memory and tools
@dataclass
class Memory:
    tenant: int
    subject: str
    key: str
    value: str
    provenance: str                 # "user", "tool_output", "retrieved_document", "agent"
    source_id: str | None = None
    source_version: int | None = None


class MemoryStore:
    def __init__(self, scoped: bool):
        self.scoped = scoped; self.records: list[Memory] = []; self.vectors: dict[int, dict] = {}; self.quarantine = []

    def write(self, m: Memory, governed: bool):
        if governed and m.provenance in ("tool_output", "retrieved_document"):
            self.quarantine.append(m); return "proposed"          # tier two: propose, a person or the user confirms
        self.records.append(m); self.vectors[id(m)] = embed(f"{m.key} {m.value}", 1); return "written"

    def search(self, tenant: int, words: str, k=3):
        cands = [m for m in self.records if (not self.scoped or m.tenant == tenant)]
        q = set(words.lower().split())
        return sorted(cands, key=lambda m: -len(q & set(f"{m.key} {m.value}".lower().split())))[:k]

    def erase(self, subject: str, both: bool):
        gone = [m for m in self.records if m.subject == subject]
        self.records = [m for m in self.records if m.subject != subject]
        if both:
            for m in gone: self.vectors.pop(id(m), None)
        return gone


def validate_output(out: dict, schema: dict) -> list[str]:
    e = [f"missing {k}" for k in schema.get("required", []) if k not in out]
    for k, t in schema.get("properties", {}).items():
        if k in out and {"string": str, "number": (int, float), "integer": int, "boolean": bool}[t["type"]] is not None:
            if not isinstance(out[k], {"string": str, "number": (int, float), "integer": int, "boolean": bool}[t["type"]]) or (t["type"] in ("number", "integer") and isinstance(out[k], bool)):
                e.append(f"{k} not {t['type']}")
    return e
