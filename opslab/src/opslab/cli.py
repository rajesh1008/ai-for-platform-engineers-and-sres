"""Run v0 against the synthetic incident: python -m opslab.cli [--scripted]"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from .agent import run
from .authority import AuthorityMatrix
from .estate import Estate
from .model import AnthropicClient, ScriptedClient
from .record import RecordStore

ROOT = Path(__file__).resolve().parents[2]


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--scripted", action="store_true", help="no API call; replay a fixed script")
    p.add_argument("--model", default=None)
    p.add_argument("--records", default=str(ROOT / "runs" / "inc-0412.jsonl"))
    a = p.parse_args()
    matrix = AuthorityMatrix.load(ROOT / "config" / "authority.yaml")
    estate = Estate()
    store = RecordStore(a.records)
    client = ScriptedClient([
        {"tool": "get_recent_changes", "input": {"service": "payments-authoriser"}},
        {"text": "Likely cause: config change at 02:58. Confidence: medium."}]) if a.scripted else AnthropicClient(a.model)
    answer = run("INC-0412", estate.state["summary"], client, matrix, estate, store)
    print(answer)
    print("\n--- action record ---")
    for r in store.read():
        print(json.dumps({k: v for k, v in r.model_dump().items() if k in ("step", "kind", "tool", "args", "decision")}))
    print(f"\nmutations to estate: {estate.mutations or 'none'}")


if __name__ == "__main__":
    main()
