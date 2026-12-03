"""Chapter 17 post-hoc runs, after the first full run (20:53 IST 16 November 2026). Not declared; labelled in
the text. P1: the same admission policy with reason Forbidden on its validations, one frozen write, to show the
status code. P2: the rollback rule with a 30-minute correlation window (roll back only a release less than 30
minutes older than the page), on all four services under P1."""
from __future__ import annotations

import json
import time
from datetime import datetime
from pathlib import Path

from . import slo17 as S
from .kube import Kube

OUT = Path(__file__).resolve().parents[3] / "ch17"


def p1(k):
    S.setup(k)
    pol, _ = S.vap()
    for v in pol["spec"]["validations"]:
        v["reason"] = "Forbidden"
    k.apply(pol, manager="opslab-setup")
    time.sleep(2)
    api = S.Api(k)
    api.controller("checkout-api", 0, freeze=True, reason="burn rate page", experiments=False, exp_reason="burn alert")
    code, msg = api.write("deploy-agent", "checkout-api", 0, S.image_body("checkout-api", "r999"), "release r999 while frozen")
    code_rb, _ = api.write("rollback-agent", "checkout-api", 1, S.image_body("checkout-api", "r100"), "rollback while frozen")
    S.setup(k)   # restore the declared policy (default reason)
    return {"deploy_code": code, "message": msg, "rollback_code": code_rb}


def p2(k):
    S.setup(k)
    api = S.Api(k)
    res = S.simulate("P1", api=api, rollback_window=30)
    out = {}
    for s, v in res.items():
        out[s] = {"remaining_true": v["remaining_true"], "freezes": [dict(f, at=S.clock(f["t"])) for f in v["freezes"]],
                  "daily_true": v["daily_remaining_true"]}
    return out


def main():
    k = Kube.admin()
    rep = {"ran": datetime.now().strftime("%H:%M IST %d %b %Y"), "P1": p1(k), "P2": p2(k)}
    (OUT / "posthoc.json").write_text(json.dumps(rep, indent=1, default=str))
    print(json.dumps({"P1": rep["P1"], "P2": {s: {"remaining": v["remaining_true"], "freezes": [(f["at"], f["kind"], f.get("rollback")) for f in v["freezes"]]} for s, v in rep["P2"].items()}}, indent=1))


if __name__ == "__main__":
    main()
