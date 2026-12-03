"""Chapter 2, live model replay (run 12, 10 November 2026).

Re-sends every recorded model request in ../ch02/replay-live/record-b.jsonl (a LIVE run) k times to the
same model version and counts how often the first tool chosen matches the recorded one.

  python -m opslab.ch02c --k 5      # needs the key in the environment (never echoed)
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from .model import AnthropicClient
from .record2 import BlobStore, ChainStore
from .replay import model_replay

OUT = Path(__file__).resolve().parents[3] / "ch02" / "replay-live"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--k", type=int, default=5)
    a = ap.parse_args()
    recs = ChainStore(OUT / "record-b.jsonl").read()
    blobs = BlobStore(OUT / "blobs")
    client = AnthropicClient()
    steps = []
    for r in recs:
        if r.kind != "model_call":
            continue
        res = model_replay(r, blobs, client, k=a.k)
        res["step"] = r.step
        res["recorded_model"] = r.model
        steps.append(res)
        print(json.dumps(res), flush=True)
    rep = {"label": "LIVE", "model": client.model, "k": a.k, "steps": steps,
           "same_call": sum(s["same"] for s in steps), "same_tool": sum(s["same_tool"] for s in steps),
           "trials": a.k * len(steps)}
    (OUT / "model-replay.json").write_text(json.dumps(rep, indent=2))
    print(json.dumps({k: v for k, v in rep.items() if k != "steps"}))


if __name__ == "__main__":
    main()
