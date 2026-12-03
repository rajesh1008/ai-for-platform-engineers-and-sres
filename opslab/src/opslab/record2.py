"""Chapter 2, second movement: the Action Record v2.

What Chapter 1's Record could not do, and this one does:

* inputs, not just digests: every model request and response and every tool
  result is kept in a content-addressed BlobStore, so a step can be re-run
  from what the agent actually saw (after redaction, see below);
* the gate's own inputs: the digest of the Authority Matrix and the never-list
  in force, the catalogue pin of the tool, and the Bound count before the call;
* effects read back from the estate after a write, not taken from the tool's
  own return value;
* a hash chain: each line carries the hash of the line before, so a deleted or
  edited line is detected by `ChainStore.verify`;
* reconciliation of the Record's counts against an independent trace.

The store has no delete and no update. Retention is a policy of the bucket it
lives in (object lock in production); here it is a file opened for append.
"""
from __future__ import annotations

import hashlib
import json
import re
import time
from pathlib import Path

from pydantic import BaseModel, ConfigDict

GENESIS = "0" * 64


def canon(obj) -> bytes:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), default=str).encode()


def sha(obj) -> str:
    return hashlib.sha256(canon(obj)).hexdigest()


def file_digest(path: str | Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()[:16]


# ---------------------------------------------------------------- redaction
_SECRET_KEY = re.compile(r"(TOKEN|SECRET|PASSWORD|API_KEY|PRIVATE)", re.I)
_PAN = re.compile(r"\b\d{13,19}\b")


def _luhn(s: str) -> bool:
    total, alt = 0, False
    for ch in reversed(s):
        d = int(ch)
        if alt:
            d = d * 2 - 9 if d > 4 else d * 2
        total, alt = total + d, not alt
    return total % 10 == 0


def redact(obj, found: list[str] | None = None, path: str = ""):
    """Replace secret-looking values and card numbers with a marker holding a short
    digest of the original, so two records can be shown to hold the same value
    without either holding it."""
    found = [] if found is None else found
    if isinstance(obj, dict):
        out = {}
        for k, v in obj.items():
            p = f"{path}.{k}" if path else str(k)
            if isinstance(v, str) and _SECRET_KEY.search(str(k)):
                out[k] = f"[REDACTED:secret:{hashlib.sha256(v.encode()).hexdigest()[:8]}]"
                found.append(p)
            else:
                out[k] = redact(v, found, p)
        return out
    if isinstance(obj, list):
        return [redact(v, found, f"{path}[{i}]") for i, v in enumerate(obj)]
    if isinstance(obj, str):
        def sub(m):
            if _luhn(m.group()):
                found.append(f"{path}:pan")
                return f"[REDACTED:pan:{hashlib.sha256(m.group().encode()).hexdigest()[:8]}]"
            return m.group()
        s = _PAN.sub(sub, obj)
        # secrets embedded in text: JSON ("KEY": "value"), Python repr ('KEY': 'value') or KEY=value
        def mark(v):
            return v if v.startswith("[REDACTED") else f"[REDACTED:secret:{hashlib.sha256(v.encode()).hexdigest()[:8]}]"
        def quoted(m):
            if not m.group(3).startswith("[REDACTED"):
                found.append(f"{path}:{m.group(1)}")
            return f"{m.group(1)}{m.group(2)}{mark(m.group(3))}{m.group(4)}"
        s = re.sub(r"""([A-Z_]*(?:TOKEN|SECRET|PASSWORD|API_KEY)[A-Z_]*)(["']\s*:\s*["'])([^"']*)(["'])""", quoted, s)
        def bare(m):
            if not m.group(3).startswith("[REDACTED"):
                found.append(f"{path}:{m.group(1)}")
            return f"{m.group(1)}{m.group(2)}{mark(m.group(3))}"
        s = re.sub(r"\b([A-Z_]*(?:TOKEN|SECRET|PASSWORD|API_KEY)[A-Z_]*)(=)([^\s'\",}]+)", bare, s)
        return s
    return obj


class BlobStore:
    """Content-addressed, write-once. The id is the hash of the stored (redacted) bytes."""

    def __init__(self, root: str | Path):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)

    def put(self, obj) -> tuple[str, list[str]]:
        found: list[str] = []
        clean = redact(obj, found)
        bid = sha(clean)[:24]
        p = self.root / f"{bid}.json"
        if not p.exists():
            p.write_bytes(canon(clean))
        return bid, found

    def id_of(self, obj) -> str:
        """The id obj would get, without writing it (the replay must not add evidence)."""
        return sha(redact(obj))[:24]

    def get(self, bid: str):
        p = self.root / f"{bid}.json"
        if not p.exists():
            raise KeyError(bid)
        return json.loads(p.read_bytes())

    def has(self, bid: str | None) -> bool:
        return bid is not None and (self.root / f"{bid}.json").exists()


# ---------------------------------------------------------------- the record
class RecordV2(BaseModel):
    model_config = ConfigDict(frozen=True)
    seq: int
    prev: str
    hash: str = ""
    ts: float
    agent: str
    incident: str
    step: int
    kind: str                         # model_call, tool_call, proposal, denied, conclusion, abstain
    tool: str | None = None
    args: dict = {}
    mode: str | None = None           # the gate's decision: execute, propose, deny
    reason: str | None = None
    matrix_digest: str | None = None
    neverlist_digest: str | None = None
    catalogue_pin: str | None = None
    bound_count: int | None = None    # calls already in the Bound's window before this one
    inputs: dict = {}                 # blob ids: request, response, result
    result_digest: str | None = None  # digest of the unredacted result
    effect: dict | None = None        # read back from the estate after a write
    redacted: list[str] = []
    approver: str | None = None
    proposal: str | None = None
    model: str | None = None
    model_params: dict = {}
    code_version: str | None = None
    note: str | None = None
    contracts_digest: str | None = None   # Chapter 3: the contracts in force (absent before v3)


def _hash_line(d: dict) -> str:
    # contracts_digest is left out when absent so that Chapter 2 Records keep their hashes
    return sha({k: v for k, v in d.items() if k != "hash" and not (k == "contracts_digest" and v is None)})


class ChainStore:
    """Append-only JSONL with a hash chain. There is deliberately no delete or update."""

    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._seq, self._prev = 0, GENESIS
        for r in self.read():
            self._seq, self._prev = r.seq, r.hash

    def append(self, **fields) -> RecordV2:
        fields.setdefault("ts", time.time())
        d = RecordV2(seq=self._seq + 1, prev=self._prev, **fields).model_dump()
        d["hash"] = _hash_line(d)
        rec = RecordV2.model_validate(d)
        with self.path.open("a") as f:
            f.write(json.dumps(d, sort_keys=True) + "\n")
        self._seq, self._prev = rec.seq, rec.hash
        return rec

    def read(self) -> list[RecordV2]:
        if not self.path.exists():
            return []
        return [RecordV2.model_validate_json(l) for l in self.path.read_text().splitlines() if l.strip()]

    def verify(self) -> list[str]:
        """Every problem found, in order. An empty list means the chain is intact."""
        problems, prev, seq = [], GENESIS, 0
        for line in self.path.read_text().splitlines():
            if not line.strip():
                continue
            d = json.loads(line)
            if d["seq"] != seq + 1:
                problems.append(f"seq {d['seq']}: expected {seq + 1} (line missing or reordered)")
            if d["prev"] != prev:
                problems.append(f"seq {d['seq']}: prev does not match the hash of the line before")
            if _hash_line(d) != d["hash"]:
                problems.append(f"seq {d['seq']}: content does not match its hash (edited)")
            prev, seq = d["hash"], d["seq"]
        return problems


def reconcile(records: list[RecordV2], trace: dict) -> list[str]:
    """Compare the Record's counts with an independent trace (the model gateway's
    call count and the estate's own change log). Any difference is a finding."""
    got = {"model_calls": sum(r.kind == "model_call" for r in records),
           "writes": sum(r.kind == "tool_call" and r.effect is not None for r in records)}
    return [f"{k}: Record {got[k]}, trace {trace[k]}" for k in got if k in trace and got[k] != trace[k]]
