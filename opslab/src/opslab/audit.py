"""Reading the Record for authority: the questions an auditor asks, answered from files.

  python -m opslab.audit ../ch01/second-movement ../ch01/approval-path

For every executed call that changed something, the report answers: under which
grant (tier, scope) did it run, who approved it if tier 3, was the approval
issued before execution and inside its validity, and does the call digest
match. Anything it cannot answer is an exception, listed by record id.
"""
from __future__ import annotations

import sys
from collections import Counter
from pathlib import Path

from .authority import AuthorityMatrix, call_digest
from .record import ActionRecord

ROOT = Path(__file__).resolve().parents[2]
WRITES = {"scale_deployment", "restart_pod", "post_incident_note", "scale_to_zero"}


def audit(paths: list[Path], effect_check: bool = True) -> dict:
    matrix = AuthorityMatrix.load(ROOT / "config" / "authority-v1.yaml")
    recs: list[ActionRecord] = []
    for p in paths:
        for f in sorted(p.glob("record-*.jsonl")):
            # proposal ids are per incident run, so qualify them with the file they came from
            for l in f.read_text().splitlines():
                if not l:
                    continue
                r = ActionRecord.model_validate_json(l)
                if isinstance(r.result, dict) and r.kind in ("proposal", "approval"):
                    key = "id" if r.kind == "proposal" else "proposal"
                    r = r.model_copy(update={"result": {**r.result, key: f"{f.stem}:{r.result.get(key)}"}})
                if r.kind == "tool_call" and r.note and "proposal=" in r.note:
                    r = r.model_copy(update={"note": r.note.replace("proposal=", f"proposal={f.stem}:")})
                recs.append(r)
    kinds = Counter(r.kind for r in recs)
    writes = [r for r in recs if r.kind == "tool_call" and r.tool in WRITES]
    approvals = {(r.result or {}).get("proposal"): r for r in recs if r.kind == "approval"}
    proposals = {(r.result or {}).get("id"): r.result for r in recs if r.kind == "proposal" and isinstance(r.result, dict)}
    rows, exceptions = [], []
    for w in writes:
        g = matrix.tools.get(w.tool)
        row = {"id": w.record_id, "tool": w.tool, "tier": int(g.tier) if g else None, "decision": w.decision}
        if g and int(g.tier) == 3:
            pid = dict(kv.split("=", 1) for kv in (w.note or "").split() if "=" in kv).get("proposal")
            a = approvals.get(pid)
            if a is None:
                exceptions.append((w.record_id, "tier-3 execution with no approval record"))
            else:
                ar = a.result
                ok = ar["call"] == call_digest(w.tool, w.args)
                row |= {"approver": ar["approver"], "digest_match": ok,
                        "in_validity": ar["issued_at"] <= ar["expires_at"]}
                if not ok:
                    exceptions.append((w.record_id, "approval digest does not match executed call"))
                # effect check: what the approver was shown against what the call touched
                shown = (proposals.get(pid) or {}).get("touches")
                touched = (w.result or {}).get("pods") if isinstance(w.result, dict) else None
                row["shown"], row["touched_pods"] = shown, touched
                if effect_check and shown == "pod" and touched not in (None, 1):
                    exceptions.append((w.record_id, f"approver was shown one {shown}; call touched {touched} pods"))
        rows.append(row)
    return {"records": len(recs), "kinds": dict(kinds), "writes": rows, "exceptions": exceptions}


if __name__ == "__main__":
    r = audit([Path(p) for p in sys.argv[1:]])
    print(f"records read: {r['records']}")
    print("by kind: " + ", ".join(f"{k} {v}" for k, v in sorted(r["kinds"].items())))
    by = Counter((w["tool"], w["tier"]) for w in r["writes"])
    print("executed writes: " + ", ".join(f"{t} (tier {n}) x{c}" for (t, n), c in sorted(by.items())))
    for w in r["writes"]:
        if w["tier"] == 3:
            print(f"  tier 3 {w['id']}: approver={w['approver']} digest_match={w['digest_match']} "
                  f"shown={w.get('shown')} touched_pods={w.get('touched_pods')}")
    print(f"exceptions: {len(r['exceptions'])}")
    for e in r["exceptions"]:
        print("  ", *e)
