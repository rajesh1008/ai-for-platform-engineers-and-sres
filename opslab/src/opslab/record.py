"""The Action Record: one immutable, append-only line per agent step.

Replayable or it did not happen: the record holds enough to re-run the
decision from its inputs (tool, arguments, result digest, model, prompt digest).
"""
from __future__ import annotations

import hashlib
import json
import time
import uuid
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field


def digest(obj) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, default=str).encode()).hexdigest()[:16]


class ActionRecord(BaseModel):
    model_config = ConfigDict(frozen=True)
    record_id: str = Field(default_factory=lambda: uuid.uuid4().hex[:12])
    ts: float = Field(default_factory=time.time)
    agent: str
    incident: str
    step: int
    kind: str                 # "tool_call", "model_call", "denied", "proposal", "conclusion", "abstain"
    tool: str | None = None
    args: dict = {}
    decision: str | None = None
    result_digest: str | None = None
    result: object | None = None
    model: str | None = None
    prompt_digest: str | None = None
    note: str | None = None


class RecordStore:
    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def append(self, rec: ActionRecord) -> ActionRecord:
        with self.path.open("a") as f:
            f.write(rec.model_dump_json() + "\n")
        return rec

    def read(self) -> list[ActionRecord]:
        if not self.path.exists():
            return []
        return [ActionRecord.model_validate_json(l) for l in self.path.read_text().splitlines() if l]
