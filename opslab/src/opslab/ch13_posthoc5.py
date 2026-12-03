"""Chapter 13, labelled post-hoc run 5 (not declared): what the gateway's incident-scope check does
with write tools that have no namespace argument. The gateway's own call() is used unchanged; the
servers are replaced by a stub that records whether a call was forwarded. Writes ch13/posthoc5.json."""
import asyncio
import json
import time
from pathlib import Path

from . import runtime13 as R
from . import tools13 as T

OUT = Path(__file__).resolve().parents[3] / "ch13" / "posthoc5.json"
TMP = Path("/workspace/tmp-sre-book/ph5")


class Stub:
    def __init__(self):
        self.forwarded = []

    async def call_tool(self, tool, args, meta=None):
        self.forwarded.append(tool)
        class C: text = json.dumps({"ok": True})
        class Res: content = [C()]; is_error = False
        return Res()


def gw(stub):
    TMP.mkdir(parents=True, exist_ok=True)
    g = T.Gateway({"ticket": stub, "kube": stub}, R.Record(TMP / "record.jsonl"), R.Spans(TMP / "spans.jsonl"), validate=False)
    for name in ("add_comment", "create_ticket", "restart_deployment"):
        g.catalogue[name] = {"server": T.SERVER_OF[name], "scope": T.SCOPE[name], "schema": {}}
    return g


async def go():
    cases = [("agent-ops", "add_comment", {"ticket_id": "INC-2291", "body": "status"}),
             ("agent-ops", "create_ticket", {"title": "t", "severity": "low", "body": "b"}),
             ("agent-restart", "restart_deployment", {"namespace": "payments-auth", "name": "payments-authoriser", "reason": "latency"}),
             ("agent-restart", "restart_deployment", {"namespace": "payments-ledger", "name": "payments-ledger", "reason": "latency"})]
    out = {}
    for label, scope in (("with_incident_scope", {"payments-auth"}), ("without_incident_scope", None)):
        stub = Stub(); g = gw(stub); rows = []
        for agent, tool, args in cases:
            r = await g.call(agent, tool, args, "ph5", R.new_id(16), scope_ns=scope)
            rows.append({"tool": tool, "target": args.get("namespace") or args.get("ticket_id") or "(new ticket)",
                         "outcome": r.get("refused") or "forwarded"})
        out[label] = rows
    return out


def main():
    out = {"ran": time.strftime("%H:%M IST %d %b %Y"), **asyncio.run(go())}
    OUT.write_text(json.dumps(out, indent=1)); print(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
