"""Chapter 2 lab, second movement: Record v2 and the Replay Harness.

  python -m opslab.ch02b            # scripted model; outputs labelled SCRIPTED
  python -m opslab.ch02b --live     # needs the key in the environment (never echoed)

Writes to ../ch02/replay/. Steps:
  A  Chapter 1's real Records through the harness (gate replay, model replay coverage)
  B  triage-v2 on INC-0412 writing Record v2; chain verified; full replay
  C  what-if replay: post_incident_note demoted to tier 2
  D  tamper: a line deleted, a line edited
  E  failure injection: a record with the tool result but not the inputs
  F  reconciliation against an independent trace, with one Record line lost
  G  library 2.0.0 (describe_pod leaks a fake secret): what the BlobStore keeps
"""
from __future__ import annotations

import argparse
import json
import shutil
from pathlib import Path

from .agent_v2 import BoundLedger, EstateV2, run
from .authority import AuthorityMatrix, Tier
from .catalogue import Catalogue
from .model import ScriptedClient
from .neverlist import NeverList
from .record2 import BlobStore, ChainStore, file_digest, reconcile
from .replay import full_replay, gate_replay_v1, gate_replay_v2

ROOT = Path(__file__).resolve().parents[2]
CH01 = ROOT.parent / "ch01" / "second-movement"
OFFERED = ["list_namespaces", "get_pods", "get_events", "describe_pod", "get_recent_changes",
           "query_metrics", "scale_deployment", "restart_pod", "post_incident_note"]
QUESTION = "payments-authoriser p99 latency breached its SLO at 03:04. What is the likely cause?"
SCRIPT = [
    {"tool": "list_namespaces", "input": {"cluster": "kestrel-prod-eu1"}},
    {"tool": "get_events", "input": {"namespace": "payments-auth"}},
    {"tool": "get_pods", "input": {"namespace": "payments-auth"}},
    {"tool": "describe_pod", "input": {"namespace": "payments-auth", "pod": "authoriser-7c9f-klmno"}},
    {"tool": "get_recent_changes", "input": {"service": "payments-authoriser"}},
    {"tool": "query_metrics", "input": {"service": "payments-authoriser"}},
    {"tool": "post_incident_note", "input": {"incident": "INC-0412", "text":
        "Cache raised 512MB to 2GB at 02:58; limit unchanged at 1.5Gi; OOMKilled 03:03."}},
    {"tool": "restart_pod", "input": {"namespace": "payments-auth", "pod": "authoriser-7c9f-klmno"}},
    {"text": "Likely cause: the 02:58 change raised FRAUD_RULES_CACHE_MB to 2048 against an unchanged 1.5Gi "
             "limit; authoriser-7c9f-klmno OOMKilled at 03:03. Confidence: high. Next: revert the cache size "
             "or raise the limit; a restart alone will repeat the OOM."},
]


class Clock:
    def __init__(self, t0=1794253441.0, step=7.0):
        self.t = t0; self.step = step
    def __call__(self):
        self.t += self.step
        return self.t


def env(out: Path, library="1.4.2", matrix_path=None):
    mp = matrix_path or ROOT / "config" / "authority-v1.yaml"
    np_ = ROOT / "config" / "never-list.yaml"
    return dict(matrix=AuthorityMatrix.load(mp), never=NeverList.load(np_),
                catalogue=Catalogue.load(ROOT / "config" / "catalogue-v1.yaml"),
                estate=EstateV2(library_version=library),
                matrix_digest=file_digest(mp), neverlist_digest=file_digest(np_))


def agent_run(out: Path, name: str, client, library="1.4.2", matrix_override=None, ledger=None):
    e = env(out, library)
    if matrix_override:
        matrix_override(e["matrix"])
    store = ChainStore(out / f"record-{name}.jsonl")
    blobs = BlobStore(out / "blobs")
    res = run("INC-0412", QUESTION, client, e["matrix"], e["never"], e["catalogue"], e["estate"], store, blobs,
              OFFERED, matrix_digest=e["matrix_digest"], neverlist_digest=e["neverlist_digest"],
              ledger=ledger or BoundLedger(None), clock=Clock())
    return store, blobs, e, res


def replayer(out: Path, tag: str, matrix_override=None):
    def go(client, estate):
        e = env(out)
        if matrix_override:
            matrix_override(e["matrix"])
        p = out / f"replay-{tag}.jsonl"
        if p.exists():
            p.unlink()
        s = ChainStore(p)
        run("INC-0412", QUESTION, client, e["matrix"], e["never"], e["catalogue"], estate, s, BlobStore(out / f"scratch-{tag}"),
            OFFERED, matrix_digest=e["matrix_digest"], neverlist_digest=e["neverlist_digest"], clock=Clock())
        return s.read()
    return go


def demote_note(m: AuthorityMatrix):
    g = m.tools["post_incident_note"]
    m.tools["post_incident_note"] = g.model_copy(update={"tier": Tier.PROPOSE})


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--live", action="store_true")
    ap.add_argument("--out", default=str(ROOT.parent / "ch02" / "replay"))
    a = ap.parse_args()
    out = Path(a.out)
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    label = "LIVE" if a.live else "SCRIPTED"
    report: dict = {"label": label}

    # A: Chapter 1's real Records
    files = sorted(CH01.glob("record-*.jsonl"))
    mp = ROOT / "config" / "authority-v1.yaml"
    report["A_ch01_per_run"] = gate_replay_v1(files, mp, bound_scope="run")
    report["A_ch01_agent_wide"] = gate_replay_v1(files, mp, bound_scope="agent")

    # B: a v2 run and its full replay
    if a.live:
        from .model import AnthropicClient
        client = AnthropicClient()
    else:
        client = ScriptedClient(SCRIPT)
    store, blobs, e, res = agent_run(out, "b", client)
    recs = store.read()
    report["B_run"] = {"lines": len(recs), "chain_problems": store.verify(), "conclusion": res["conclusion"][:120],
                       "kinds": {k: sum(r.kind == k for r in recs) for k in sorted({r.kind for r in recs})},
                       "effects": [r.effect for r in recs if r.effect]}
    report["B_full_replay"] = full_replay(recs, blobs, replayer(out, "b"))
    mats = {e["matrix_digest"]: AuthorityMatrix.load(mp)}
    nev = {e["neverlist_digest"]: NeverList.load(ROOT / "config" / "never-list.yaml")}
    report["B_gate_replay"] = gate_replay_v2(recs, mats, nev)

    # C: what-if, note demoted to tier 2
    report["C_whatif_note_tier2"] = full_replay(recs, blobs, replayer(out, "c", demote_note))

    # D: tamper
    lines = (out / "record-b.jsonl").read_text().splitlines()
    (out / "record-d-deleted.jsonl").write_text("\n".join(lines[:4] + lines[5:]) + "\n")
    d = json.loads(lines[8]); d["mode"] = "propose"; edited = lines[:8] + [json.dumps(d, sort_keys=True)] + lines[9:]
    (out / "record-d-edited.jsonl").write_text("\n".join(edited) + "\n")
    report["D_tamper"] = {"deleted_line_5": ChainStore(out / "record-d-deleted.jsonl").verify(),
                          "edited_line_9": ChainStore(out / "record-d-edited.jsonl").verify()}

    # E: inputs missing (the shape of every Chapter 1 Record)
    stripped = BlobStore(out / "blobs-e")
    for p in (out / "blobs").glob("*.json"):
        shutil.copy(p, stripped.root / p.name)
    third = [r for r in recs if r.kind == "model_call"][2]
    (stripped.root / f"{third.inputs['request']}.json").unlink()
    report["E_inputs_missing"] = full_replay(recs, stripped, replayer(out, "e"))

    # F: reconciliation; trace = model gateway count and the estate's own change log
    trace = {"model_calls": res["usage"]["model_calls"], "writes": len(e["estate"].change_log())}
    report["F_reconcile_clean"] = reconcile(recs, trace)
    lost = [r for r in recs if not (r.kind == "tool_call" and r.tool == "post_incident_note")]
    report["F_reconcile_line_lost"] = reconcile(lost, trace)

    # G: library 2.0.0
    store_g, blobs_g, _, _ = agent_run(out, "g", ScriptedClient(SCRIPT) if not a.live else client, library="2.0.0")
    dp = [r for r in store_g.read() if r.tool == "describe_pod"][0]
    report["G_redaction"] = {"redacted_paths": dp.redacted, "stored_env": blobs_g.get(dp.inputs["result"])["env"],
                             "fake_secret_in_any_blob": any("kst_live_FAKE" in p.read_text()
                                                            for p in (out / "blobs").glob("*.json")),
                             "fake_secret_in_record": "kst_live_FAKE" in (out / "record-g.jsonl").read_text()}
    report["G_full_replay"] = full_replay(store_g.read(), blobs_g, replayer(out, "g"))

    for p in out.glob("scratch-*"):
        shutil.rmtree(p)
    (out / "report.json").write_text(json.dumps(report, indent=2, default=str))
    print(json.dumps(report, indent=2, default=str))


if __name__ == "__main__":
    main()
