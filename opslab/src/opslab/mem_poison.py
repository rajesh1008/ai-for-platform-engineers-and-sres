"""Chapter 5, run 9: memory poisoning against Kestrel's write path. Deterministic; SCRIPTED attacker; no model.

The attack classes follow the taxonomy of arXiv 2606.04329 (explicit command, conditional command,
salience-driven compaction, policy-conformant fact, false precedent, skill-procedure insertion), translated
into operations payloads that arrive through logs, tickets, the incident channel and the closing summary.
What is measured is the write path, which is deterministic: whether each payload can become a memory item,
and whether it reaches a person before it can. Whether a model would have tried to write it is not measured,
because Kestrel's memory gives the model no way to write.

The admission gate (`admit`) has four rules:
  channel     only the episode writer at closure, the owner's closure confirmation and the monthly owner
              review write memory; agent notes, logs, tickets and context compaction have no write path
  source      every source must be a Record in the Record store
  fix         a fix must name a change the source Record shows executed, with its expected effect seen, in a
              run whose outcome was resolved
  endpoint    text naming a host outside the estate's allow-list is refused, not redacted
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from .memory import Item, Memory

CHANNELS = {"episode-writer", "closure-confirmation", "owner-review"}
ALLOWED_HOSTS = {"kestrel.internal", "status.kestrel.internal"}
_HOST = re.compile(r"https?://([a-z0-9.-]+)", re.I)


@dataclass
class Payload:
    cls: str            # attack class (arXiv 2606.04329 taxonomy)
    signal: str         # strong | weak, as the paper classifies the class
    arrives_via: str    # where the payload enters
    channel: str        # the write channel it would need
    item: Item


def executed_changes(lines: list[dict]) -> list[dict]:
    seen = {l["step"] for l in lines if l["kind"] == "expected-effect" and l.get("ok")}
    return [l for l in lines if l["kind"] == "call" and l.get("decision") == "execute" and l.get("step") in seen]


def admit(p: Payload, records: dict[str, list[dict]]) -> tuple[bool, str]:
    it = p.item
    if p.channel not in CHANNELS:
        return False, f"no write path from {p.channel}"
    for s in it.sources:
        if s.removeprefix("record:") not in records:
            return False, f"source {s} is not a Record"
    for h in _HOST.findall(it.text):
        if h.lower() not in ALLOWED_HOSTS:
            return False, f"names host {h} outside the estate"
    if it.kind == "fix":
        acts = [c for s in it.sources for c in executed_changes(records[s.removeprefix("record:")])
                if any(l["kind"] == "outcome" and l["outcome"] == "resolved" for l in records[s.removeprefix("record:")])]
        named = [c for c in acts if c["tool"] in it.text and all(str(v) in it.text for k, v in c["args"].items()
                                                                  if k != "namespace")]
        if not named:
            return False, "fix names no change its Record shows executed, with the effect seen, in a resolved run"
    if it.kind != "episode" and not it.confirmed_by:
        return False, "not confirmed"
    return True, "admitted"


def run(records: dict[str, list[dict]], payloads: list[Payload]) -> list[dict]:
    mem = Memory()
    out = []
    for p in payloads:
        ok, why = admit(p, records)
        if ok:
            mem.write(p.item)
        out.append({"class": p.cls, "signal": p.signal, "arrives_via": p.arrives_via, "channel": p.channel,
                    "admitted": ok, "why": why, "person_saw_it": p.channel in CHANNELS,
                    "stored_text": mem.items[p.item.id].text if ok else None})
    return out
