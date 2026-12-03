"""Chapter 22 post-hoc runs (labelled; not declared). Written after the first run of 00:18 IST 17 November 2026.
PH1 tail truncation of the action record; PH2 how often the calibration gate flags a well-calibrated bin;
PH3 breadth of the audit-derived Roles (real kube-apiserver) and the same Roles with resourceNames."""
from __future__ import annotations

import json
import random
from pathlib import Path

from . import q22 as Q
from .kube import Kube, mint_token, res_path

OUT = Path(__file__).resolve().parents[3] / "ch22"


def PH1():
    chain = Q.build_chain(1300, random.Random(Q.SEED + 2))
    cut = chain[:-10]
    anchored = {"count": len(chain), "head": chain[-1]["hash"]}
    return {"truncated_verify": Q.verify(cut), "records_left": len(cut),
            "anchor_detects": not (len(cut) == anchored["count"] and cut[-1]["hash"] == anchored["head"])}


def PH2(seeds=2000):
    rng = random.Random(Q.SEED + 202)
    flag_08 = flag_any_calibrated = 0
    for _ in range(seeds):
        ans = []
        for _ in range(133):
            c = rng.choices([0.5, 0.6, 0.7, 0.8, 0.9], [0.1, 0.1, 0.2, 0.2, 0.4])[0]
            acc = 0.72 if c == 0.9 else c
            ans.append((c, rng.random() < acc))
        g = Q.gate(Q.bins(ans))
        flag_08 += 0.8 in g
        flag_any_calibrated += any(c != 0.9 for c in g)
    return {"seeds": seeds, "share_flagging_0.8": round(flag_08 / seeds, 4), "share_flagging_any_calibrated_bin": round(flag_any_calibrated / seeds, 4)}


def PH3():
    admin = Kube.admin()
    ci = Kube(token=mint_token(admin, Q.NS, "ci-deployer", 600), name="ci-deployer")
    lc = Kube(token=mint_token(admin, Q.NS, "ledger-cron", 600), name="ledger-cron")
    body = {"spec": {"template": {"metadata": {"annotations": {"kestrel/posthoc": "ph3"}}}}}
    admin.apply({"apiVersion": "v1", "kind": "ConfigMap", "metadata": {"name": "fx-rates", "namespace": Q.LNS}, "data": {"eur": "1"}})
    broad = {"ci_patch_batch_reports": ci.request("PATCH", res_path("Deployment", Q.NS, "batch-reports"), body, ctype=Q.MERGE)[0],
             "ledger_cron_patch_fx_rates": lc.request("PATCH", res_path("ConfigMap", Q.LNS, "fx-rates"), {"data": {"eur": "2"}}, ctype=Q.MERGE)[0]}
    # the same Roles narrowed by the resource names seen in the observed week
    admin.apply({"apiVersion": "rbac.authorization.k8s.io/v1", "kind": "Role", "metadata": {"name": "ch22-ci-deployer", "namespace": Q.NS},
                 "rules": [{"apiGroups": ["apps"], "resources": ["deployments"], "verbs": ["get", "patch"], "resourceNames": ["checkout", "payments-api"]}]})
    admin.apply({"apiVersion": "rbac.authorization.k8s.io/v1", "kind": "Role", "metadata": {"name": "ch22-ledger-cron", "namespace": Q.LNS},
                 "rules": [{"apiGroups": [""], "resources": ["configmaps"], "verbs": ["get", "patch"], "resourceNames": ["ledger-cursor"]}]})
    import time
    time.sleep(2.0)
    narrow = {"ci_patch_batch_reports": ci.request("PATCH", res_path("Deployment", Q.NS, "batch-reports"), body, ctype=Q.MERGE)[0],
              "ci_patch_checkout": ci.request("PATCH", res_path("Deployment", Q.NS, "checkout"), body, ctype=Q.MERGE)[0],
              "ledger_cron_patch_fx_rates": lc.request("PATCH", res_path("ConfigMap", Q.LNS, "fx-rates"), {"data": {"eur": "3"}}, ctype=Q.MERGE)[0],
              "ledger_cron_patch_cursor": lc.request("PATCH", res_path("ConfigMap", Q.LNS, "ledger-cursor"), {"data": {"pos": "99"}}, ctype=Q.MERGE)[0]}
    return {"audit_derived": broad, "with_resource_names": narrow}


def main():
    import datetime as dt
    from zoneinfo import ZoneInfo
    out = {"label": "post-hoc, not declared", "at": dt.datetime.now(ZoneInfo("Asia/Kolkata")).strftime("%Y-%m-%d %H:%M IST"),
           "PH1": PH1(), "PH2": PH2(), "PH3": PH3()}
    (OUT / "posthoc.json").write_text(json.dumps(out, indent=1))
    print(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
