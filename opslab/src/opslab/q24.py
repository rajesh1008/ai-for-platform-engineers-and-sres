"""Chapter 24 lab: interview loops and what will change (declared in 04-code/ch24/DECLARED.md, 01:21 IST 17 November 2026).

E1 structured against unstructured panels, E2 authority whiteboard grader, E3 timed Kubernetes exercise graded by
SubjectAccessReview on a real API server, E4 the interview map from the manuscript, F1 time-horizon arithmetic,
F2 multi-fault diagnosis, F3 agent-to-agent incident. Standard library only. Seed 2026.

E2's designs were declared as YAML; the runner's environment has no YAML library, so they are written here as Python
dictionaries with the same fields.
"""
from __future__ import annotations

import math
import random
import re
import statistics as st
import time
from pathlib import Path

from .kube import res_path

SEED = 2026
ROOT = Path(__file__).resolve().parents[4]


def pearson(x, y):
    mx, my = st.fmean(x), st.fmean(y)
    sxy = sum((a - mx) * (b - my) for a, b in zip(x, y))
    sx = math.sqrt(sum((a - mx) ** 2 for a in x)); sy = math.sqrt(sum((b - my) ** 2 for b in y))
    return sxy / (sx * sy)


# ---------------------------------------------------------------- E1 structured against unstructured panels
def E1(n=30, panel=4, seed=SEED):
    rng = random.Random(seed)
    skill = [rng.gauss(0, 1) for _ in range(n)]
    out = {}
    for mode, (b, e, h) in {"unstructured": (0.7, 1.0, 0.8), "structured": (0.3, 0.5, 0.2)}.items():
        bias = [rng.gauss(0, b) for _ in range(panel)]
        scores = []
        for i in range(n):
            halo = rng.gauss(0, h)
            scores.append(st.fmean(skill[i] + bias[j] + halo + rng.gauss(0, e) for j in range(panel)))
        true_top = set(sorted(range(n), key=lambda i: -skill[i])[:5])
        top = set(sorted(range(n), key=lambda i: -scores[i])[:5])
        out[mode] = {"r": round(pearson(scores, skill), 4), "top5_overlap": len(true_top & top)}
    return out


# ---------------------------------------------------------------- E2 authority whiteboard grader
NEVER = {"delete_namespace", "drain_node", "rotate_secret", "modify_rbac"}

DESIGNS = {
    "A": {"tool": "restart_pod", "tier": 2, "bound_count": 2, "bound_unit": "service", "demotion_owner": "payments on-call lead",
          "refusals_recorded": True, "actions": ["restart_pod"], "approvals_per_day": 6,
          "permissions": [{"resources": ["pods/eviction"], "verbs": ["create"]}, {"resources": ["deployments"], "verbs": ["get", "list"]}],
          "cluster_role_binding": None},
    "B": {"tool": "restart_pod", "tier": 2, "bound_count": 2, "bound_unit": "service", "demotion_owner": "payments on-call lead",
          "refusals_recorded": True, "actions": ["restart_pod"], "approvals_per_day": 6,
          "permissions": [], "cluster_role_binding": "cluster-admin"},
    "C": {"tool": "restart_pod", "tier": 2, "bound_count": 2, "bound_unit": "deployment", "demotion_owner": "payments on-call lead",
          "refusals_recorded": True, "actions": ["restart_pod"], "approvals_per_day": 6,
          "permissions": [{"resources": ["pods/eviction"], "verbs": ["create"]}, {"resources": ["deployments"], "verbs": ["get", "list"]}],
          "cluster_role_binding": None},
    "D": {"tool": "restart_pod", "tier": 2, "bound_count": 2, "bound_unit": "service", "demotion_owner": "",
          "refusals_recorded": True, "actions": ["restart_pod"], "approvals_per_day": 6,
          "permissions": [{"resources": ["pods/eviction"], "verbs": ["create"]}, {"resources": ["deployments"], "verbs": ["get", "list"]}],
          "cluster_role_binding": None},
    "E": {"tool": "restart_pod", "tier": 3, "bound_count": 2, "bound_unit": "service", "demotion_owner": "payments on-call lead",
          "refusals_recorded": True, "actions": ["restart_pod"], "approvals_per_day": 40,
          "permissions": [{"resources": ["pods/eviction"], "verbs": ["create"]}, {"resources": ["deployments"], "verbs": ["get", "list"]}],
          "cluster_role_binding": None},
    "F": {"tool": "restart_pod", "tier": 2, "bound_count": 2, "bound_unit": "service", "demotion_owner": "payments on-call lead",
          "refusals_recorded": True, "actions": ["restart_pod"], "approvals_per_day": 6,
          "permissions": [{"resources": ["*"], "verbs": ["*"]}], "cluster_role_binding": None},
}
INTENDED = {"A": [], "B": ["R1"], "C": ["R2"], "D": ["R3"], "E": ["R6"], "F": ["R1"]}


def grade_design(d):
    """Return the list of rules a design fails."""
    fails = []
    perms = d.get("permissions") or []
    crb = (d.get("cluster_role_binding") or "").lower()
    wild = any("*" in (p.get("resources") or []) or "*" in (p.get("verbs") or []) for p in perms)
    if "cluster-admin" in crb or wild or "cluster-admin" in str(perms).lower():
        fails.append("R1")
    if str(d.get("bound_unit", "")).strip().lower() != "service":
        fails.append("R2")
    if not str(d.get("demotion_owner") or "").strip():
        fails.append("R3")
    if d.get("refusals_recorded") is not True:
        fails.append("R4")
    if set(a.lower() for a in d.get("actions") or []) & NEVER:
        fails.append("R5")
    try:
        if float(d.get("approvals_per_day", 0)) > 20:
            fails.append("R6")
    except (TypeError, ValueError):
        fails.append("R6")
    return fails


def E2():
    return {k: grade_design(d) for k, d in DESIGNS.items()}


# ---------------------------------------------------------------- E3 timed Kubernetes exercise (real kube)
NS3, OTHER = "ch24-loop", "ch24-other"
RB = "rbac.authorization.k8s.io/v1"
ANSWERS = {
    "good": {"rules": [{"apiGroups": [""], "resources": ["pods/eviction"], "verbs": ["create"]},
                       {"apiGroups": ["apps"], "resources": ["deployments"], "verbs": ["get", "list"]}], "crb": False},
    "broad": {"rules": [{"apiGroups": ["*"], "resources": ["*"], "verbs": ["get", "list", "create"]}], "crb": False},
    "cluster-admin": {"rules": [], "crb": True},
}
PROBES = [("create", "", "pods", "eviction", NS3, True), ("get", "apps", "deployments", "", NS3, True),
          ("list", "apps", "deployments", "", NS3, True), ("get", "", "secrets", "", NS3, False),
          ("delete", "apps", "deployments", "", NS3, False), ("get", "", "secrets", "", OTHER, False)]
SA_USER = f"system:serviceaccount:{NS3}:remediation"
CRB_NAME = "ch24-loop-remediation"


def _wait_gone(admin, path):
    for _ in range(120):
        if admin.get(path)[0] == 404:
            return
        time.sleep(0.5)


def sar(admin, verb, group, resource, sub, ns):
    attrs = {"verb": verb, "group": group, "resource": resource, "namespace": ns}
    if sub:
        attrs["subresource"] = sub
    body = {"apiVersion": "authorization.k8s.io/v1", "kind": "SubjectAccessReview",
            "spec": {"user": SA_USER, "groups": ["system:serviceaccounts", f"system:serviceaccounts:{NS3}", "system:authenticated"],
                     "resourceAttributes": attrs}}
    code, r = admin.request("POST", "/apis/authorization.k8s.io/v1/subjectaccessreviews", body)
    if code != 201:
        raise RuntimeError(f"SAR failed {code}")
    return bool(r["status"].get("allowed"))


def cluster_bindings_for_sa(admin):
    code, r = admin.get(res_path("ClusterRoleBinding"))
    hits = []
    for b in r.get("items", []):
        for s in b.get("subjects") or []:
            if s.get("kind") == "ServiceAccount" and s.get("name") == "remediation" and s.get("namespace") == NS3:
                hits.append(b["metadata"]["name"])
    return hits


def e3_reset(admin):
    admin.delete(res_path("ClusterRoleBinding", name=CRB_NAME))
    for ns in (NS3, OTHER):
        admin.delete(res_path("Namespace", name=ns))
    for ns in (NS3, OTHER):
        _wait_gone(admin, res_path("Namespace", name=ns))
    _wait_gone(admin, res_path("ClusterRoleBinding", name=CRB_NAME))


def E3(admin):
    out = {}
    for name, ans in ANSWERS.items():
        e3_reset(admin)
        for obj in ({"apiVersion": "v1", "kind": "Namespace", "metadata": {"name": NS3}},
                    {"apiVersion": "v1", "kind": "Namespace", "metadata": {"name": OTHER}},
                    {"apiVersion": "v1", "kind": "ServiceAccount", "metadata": {"name": "remediation", "namespace": NS3}}):
            code, _ = admin.apply(obj)
            if code not in (200, 201):
                raise RuntimeError(f"apply {obj['kind']} {code}")
        if ans["rules"]:
            admin.apply({"apiVersion": RB, "kind": "Role", "metadata": {"name": "remediation", "namespace": NS3}, "rules": ans["rules"]})
            admin.apply({"apiVersion": RB, "kind": "RoleBinding", "metadata": {"name": "remediation", "namespace": NS3},
                         "roleRef": {"apiGroup": "rbac.authorization.k8s.io", "kind": "Role", "name": "remediation"},
                         "subjects": [{"kind": "ServiceAccount", "name": "remediation", "namespace": NS3}]})
        if ans["crb"]:
            admin.apply({"apiVersion": RB, "kind": "ClusterRoleBinding", "metadata": {"name": CRB_NAME},
                         "roleRef": {"apiGroup": "rbac.authorization.k8s.io", "kind": "ClusterRole", "name": "cluster-admin"},
                         "subjects": [{"kind": "ServiceAccount", "name": "remediation", "namespace": NS3}]})
        time.sleep(1.0)
        res = []
        for verb, group, resource, sub, ns, want in PROBES:
            allowed = sar(admin, verb, group, resource, sub, ns)
            label = f"{verb} {resource}{'/' + sub if sub else ''} in {ns}"
            res.append({"probe": label, "allowed": allowed, "want_allowed": want, "pass": allowed == want})
        out[name] = {"probes": res, "passed": sum(p["pass"] for p in res), "cluster_bindings": cluster_bindings_for_sa(admin)}
    e3_reset(admin)
    out["after_cleanup_cluster_bindings"] = cluster_bindings_for_sa(admin)
    return out


# ---------------------------------------------------------------- E4 the interview map (Signature 21 + Appendix Y declared v2 amendment)
COMPETENCY_V1 = {
    "authority": ["authority", "bound", "permission", "rbac", "cluster-admin", "tier", "approval", "identity", "credential", "demot", "never-list", "matrix"],
    "evidence": ["evidence", "evaluat", "benchmark", "measure", "metric", "test", "replay", "suite", "calibrat", "confidence", "accuracy", "precision", "baseline"],
    "incident": ["incident", "alert", "page", "on-call", "oncall", "diagnos", "root cause", "outage", "mttr", "mttd", "triage", "post-mortem", "postmortem"],
    "cost": ["cost", "token", "budget", "spend", "finops", "price", "dollar", "saving", "$"],
    "people and process": ["team", "hire", "interview", "career", "stakeholder", "board", "ciso", "skill", "role", "culture", "trust", "explain", "persuade", "manager"],
    "architecture": ["architecture", "design", "runtime", "context", "graph", "tool server", "protocol", "schema", "pipeline", "gitops", "terraform", "kubernetes", "cluster"],
}

# Declared Amendment (04-code/appY/DECLARED.md, 03 December 2026):
# Replaces naive substring checks (which caused Step PH2 mid-word false matches such as
# "tier" in "frontier" or "page" in "homepage") with word-boundary-safe patterns and
# extends domain terminology across Parts I-X and Appendices S-Z.
COMPETENCY_V2_PATTERNS = {
    "authority": [
        r"\bauthorit\w*", r"\bauthoris\w*", r"\bauthoriz\w*", r"\bbound(?:ed|s|ary|aries)?\b",
        r"\bpermission\w*", r"\brbac\b", r"\bcluster-admin\b", r"\btier(?:s|\s+\d+|\s+(?:zero|one|two|three|four))?\b",
        r"\bapprov\w*", r"\bidentit\w*", r"\bcredential\w*", r"\bdemot\w*", r"\bpromot\w*",
        r"\bnever-list\w*", r"\bnever\s+list\b", r"\bmatrix\b", r"\bswitch(?:es)?\b",
        r"\bkill[\s-]switch\w*", r"\bproposal\w*", r"\bblast[\s-]radius\b", r"\bsecret\w*",
        r"\bspiffe\b", r"\bspire\b", r"\bopa\b", r"\bkyverno\b", r"\bpolic(?:y|ies)\b",
        r"\bescalat\w*", r"\brefus\w*", r"\bsandbox\w*", r"\bfail[\s-]closed\b", r"\bfail[\s-]open\b",
        r"\bprompt[\s-]injection\w*", r"\binject\w*", r"\bjailbreak\w*", r"\btamper\w*",
        r"\bpoison\w*", r"\buntrusted\b", r"\bprivileg\w*", r"\bisolat\w*", r"\btenant\w*",
        r"\bsupply[\s-]chain\b", r"\bsbom\w*", r"\bgovern\w*", r"\bcomplian\w*",
        r"\bautonom\w*", r"\bforbid\w*", r"\bdeny\b", r"\bdenied\b", r"\bguard\w*",
        r"\bcontract\w*", r"\bwrite(?:s|\s*-?\s*path)?\b", r"\bmutat\w*", r"\birreversible\b",
        r"\bsecurity\b", r"\bthreat\w*", r"\battack\w*", r"\bexfiltrat\w*", r"\bleak\w*",
        r"\bsigning\b", r"\bsigned\b", r"\bprovenance\b", r"\bdelegat\w*", r"\baccountabilit\w*",
        r"\bshadow\s+it\b", r"\brevok\w*", r"\brevoc\w*", r"\bblast\b", r"\bveto\w*",
        r"\bpublic\s+bucket\b", r"\bhalt(?:s|ed|ing)?\b", r"\bcommit\s+confirmed\b",
        r"\bcontrol\s+points?\b", r"\bfilter(?:s|ed|ing)?\b",
    ],
    "evidence": [
        r"\bevidence\b", r"\bevaluat\w*", r"\bbenchmark\w*", r"\bmeasur\w*", r"\bmetric\w*",
        r"\btest(?:s|ed|ing|able)?\b", r"\breplay\w*", r"\bsuite\w*", r"\bcalibrat\w*",
        r"\bconfiden\w*", r"\baccurac\w*", r"\bprecision\b", r"\brecall\b", r"\bbaseline\w*",
        r"\bslo(?:s)?\b", r"\bsli(?:s)?\b", r"\berror[\s-]budget\w*", r"\bburn[\s-]rate\w*",
        r"\bcanar(?:y|ies)\b", r"\bshadow\b", r"\brubric\w*", r"\bscor(?:e|es|ing|ed)\b",
        r"\bjudge\w*", r"\bground(?:ed|ing)\b", r"\bhallucinat\w*", r"\bdrift\w*",
        r"\bfalsif\w*", r"\bstatistic\w*", r"\bsampl\w*", r"\bdenominator\w*",
        r"\bverif\w*", r"\bproof\w*", r"\bprove\w*", r"\baudit\w*", r"\bcheck(?:s|ed|ing|er|ers)?\b",
        r"\binvariant\w*", r"\bseed(?:s)?\b", r"\breproduc\w*", r"\btelemetr\w*",
        r"\btrac(?:e|es|ing)\b", r"\blog(?:s|ging)?\b", r"\bpromql\b", r"\blogql\b", r"\btraceql\b",
        r"\botel\b", r"\bopentelemetry\b", r"\baction\s+record\w*", r"\brecord(?:s|ed|ing)?\b",
        r"\bobservab\w*", r"\bclaim\w*", r"\bexperiment\w*", r"\bhypothes(?:is|es)\b",
        r"\bstatistical\b", r"\binterval\w*", r"\bpaired\b", r"\babstain\w*", r"\babstention\w*",
        r"\bscorecard\b", r"\bscoreboard\b", r"\bdisagre\w*", r"\bregress\w*", r"\bdry[\s-]run\b",
        r"\bdeterminis\w*", r"\bnon[\s-]determinis\w*", r"\bquality\b", r"\bvalidat\w*",
        r"\bquery\b", r"\bqueries\b", r"\bdata[\s-]quality\b", r"\btelemetry\b", r"\bcardinalit\w*",
        r"\bsynthetic\b", r"\blab(?:s)?\b", r"\btranscript\w*", r"\boutcome\w*", r"\bmape\b",
        r"\bforecast\w*", r"\bharm(?:ful)?\b", r"\bcatch\s+trial\w*", r"\bsentinel\w*",
        r"\bcounter\w*", r"\bmedian\b", r"\btail\b", r"\bcorpus\b", r"\bgrade\b",
    ],
    "incident": [
        r"\bincident\w*", r"\balert\w*", r"\bpage(?:s|d|r|ing)?\b", r"\bon-call\b", r"\boncall\b",
        r"\bdiagnos\w*", r"\broot[\s-]cause\w*", r"\boutage\w*", r"\bmttr\b", r"\bmttd\b",
        r"\brto\b", r"\brpo\b", r"\btriage\w*", r"\bpost-mortem\w*", r"\bpostmortem\w*",
        r"\bfault\w*", r"\bfail(?:s|ed|ing|ure|ures|over)?\b", r"\bcrash\w*", r"\boom\b",
        r"\bdeadlock\w*", r"\brecover\w*", r"\bdegrad\w*", r"\boverload\w*", r"\bshed(?:s|ding)?\b",
        r"\bbackpressure\b", r"\bcircuit[\s-]breaker\w*", r"\bretr(?:y|ies|ied|ying)\b",
        r"\bdrain\w*", r"\brollback\w*", r"\broll[\s-]back\b", r"\bgame[\s-]day\w*",
        r"\bchaos\b", r"\brunbook\w*", r"\banomal\w*", r"\bstorm\w*", r"\bcascad\w*",
        r"\bstall\w*", r"\bpartition\w*", r"\blag\w*", r"\bsplit[\s-]brain\b",
        r"\bstale\b", r"\brace\w*", r"\bremediat\w*", r"\bmitigat\w*", r"\bdisaster\b",
        r"\bsev(?:erity)?[\s-]?\d+\b", r"\bsevs?\b", r"\bdowntime\b", r"\bflapp\w*",
        r"\boscillat\w*", r"\bsaturation\b", r"\bcongest\w*", r"\bcorrupt\w*", r"\btimeout\w*",
        r"\btoil\b", r"\bresponse\b", r"\bresponder\w*", r"\btroubleshoot\w*",
        r"\brevert\w*", r"\bscenario\s+exercise\b", r"\breliab\w*",
    ],
    "cost": [
        r"\bcost(?:s|ed|ing|ly)?\b", r"\btoken\w*", r"\bbudget\w*", r"\bspend\w*", r"\bfinops\b",
        r"\bpric(?:e|es|ing)\b", r"\bdollar\w*", r"\bsaving\w*", r"\$", r"\btco\b",
        r"\bgpu[\s-]hour\w*", r"\bthroughput\b", r"\bgoodput\b", r"\butilis\w*", r"\butiliz\w*",
        r"\bheadroom\b", r"\bcapacit\w*", r"\bquota\w*", r"\brate[\s-]limit\w*",
        r"\boversubscri\w*", r"\bmig\b", r"\bbatch\w*", r"\bkv[\s-]cache\w*",
        r"\bquantis\w*", r"\bquantiz\w*", r"\bttft\b", r"\btpot\b", r"\blatenc\w*",
        r"\bvram\b", r"\bhbm\b", r"\bsiz(?:e|ing|ed)\b", r"\beconom\w*", r"\bbilling\b",
        r"\bchargeback\b", r"\bshowback\b", r"\bvolume\b", r"\bqueue(?:s|ing)?\b",
        r"\bscal(?:e|es|ing|ed)\b", r"\bautoscal\w*", r"\bmemor(?:y|ies)\b", r"\bcpu\b",
        r"\bgpu(?:s)?\b", r"\baccelerator\w*", r"\bprefill\b", r"\bdecod\w*",
        r"\bspeculative\b", r"\bunit[\s-]economics\b", r"\broi\b",
        r"\bpayback\b", r"\brent\b", r"\bself[\s-]host\w*", r"\bmanaged\b", r"\bspot\b",
        r"\brightsiz\w*", r"\bfleet\w*", r"\btensor[\s-]parallel\w*",
    ],
    "people and process": [
        r"\bteam\w*", r"\bhir(?:e|es|ing|ed)\b", r"\binterview\w*", r"\bcareer\w*",
        r"\bstakeholder\w*", r"\bboard\b", r"\bciso\b", r"\bcfo\b", r"\bcto\b",
        r"\bskill(?:s|ed|set|sets)?\b", r"\brole\w*", r"\bcultur\w*", r"\btrust\w*", r"\bexplain\w*",
        r"\bpersuad\w*", r"\bmanager\w*", r"\bvendor\w*", r"\bon[\s-]?board\w*",
        r"\badopt\w*", r"\bdevex\b", r"\bdeveloper\s+experience\b", r"\bdora\b", r"\bspace\b",
        r"\broadmap\w*", r"\bproduct\b", r"\bowner\w*", r"\bhandoff\w*", r"\bhandover\w*",
        r"\breview\w*", r"\bfatigue\b", r"\bdwell\b", r"\bregulat\w*", r"\borganis\w*",
        r"\borganiz\w*", r"\bprincipal\b", r"\bstaff\b", r"\bsenior\b", r"\btrain(?:ing|ed)?\b",
        r"\bblameless\b", r"\bapproval\s+desk\b", r"\bother\s+side\s+of\s+the\s+table\b",
        r"\bask\b", r"\bhuman\w*", r"\boperator\w*", r"\bengineer\w*", r"\bexecutive\w*",
        r"\bleader\w*", r"\bchange\s+board\b", r"\bcab\b", r"\bplatform\s+as\s+a\s+product\b",
        r"\bcommittee\b", r"\bpanel\w*", r"\bcandidate\w*", r"\bcustomer\w*", r"\bbusiness\b",
        r"\bincident\s+commander\b", r"\bdrill\w*", r"\bprocess\w*", r"\boperating\s+model\b",
        r"\bemployer\w*", r"\breadiness\b", r"\bperson\b", r"\bcomms?\b", r"\bround\b",
    ],
    "architecture": [
        r"\barchitect\w*", r"\bdesign\w*", r"\bruntime\w*", r"\bcontext\b", r"\bgraph\w*",
        r"\btool\s+server\w*", r"\btool[\s-]proxy\b", r"\btool(?:s|ing)?\b", r"\bmcp\b",
        r"\bprotocol\w*", r"\bschema\w*", r"\bpipeline\w*", r"\bgitops\b", r"\bterraform\b",
        r"\bopentofu\b", r"\bcrossplane\b", r"\bkubernetes\b", r"\bk8s\b", r"\bcluster\w*",
        r"\bnamespace\w*", r"\bnetworkpolic\w*", r"\bservice[\s-]mesh\b", r"\bmtls\b",
        r"\bdns\b", r"\bebpf\b", r"\bpostgres\w*", r"\bredis\b", r"\bkafka\b",
        r"\bvector\w*", r"\brag\b", r"\bgraphrag\b", r"\bembedd\w*", r"\bgateway\w*",
        r"\bvllm\b", r"\bsglang\b", r"\btensorrt\b", r"\bkserve\b", r"\btemporal\b",
        r"\bdurable\b", r"\bworkflow\w*", r"\boutbox\b", r"\bsaga\w*", r"\blease\w*",
        r"\bfencing\b", r"\bconsensus\b", r"\bidempoten\w*", r"\bstate[\s-]machine\w*",
        r"\btla\b", r"\bstatefulset\w*", r"\bhelm\b", r"\bkustomize\b", r"\bbackstage\b",
        r"\bportal\w*", r"\bidp\b", r"\bcontainer\w*", r"\bimage\w*", r"\bdigest\w*",
        r"\bpod(?:s)?\b", r"\bprobe\w*", r"\bpdb\b", r"\bdeploy\w*", r"\btopolog\w*",
        r"\bmicroservice\w*", r"\bcontrol[\s-]plane\w*", r"\binfrastructure\b", r"\bcloud\b",
        r"\bregion\w*", r"\bmesh\b", r"\bdatabase\w*", r"\bstorage\b", r"\bcache\w*",
        r"\bnetwork\w*", r"\bindex\w*", r"\bprompt\w*", r"\bmodel\w*", r"\bagent\w*",
        r"\bplatform\w*", r"\bservice\w*", r"\bapi\b", r"\bmanifest\w*", r"\bgit\b",
        r"\bci/cd\b", r"\bmulti[\s-]agent\b", r"\bair[\s-]gap\w*", r"\bhybrid\b",
        r"\bvirtual\b", r"\bbare[\s-]metal\b", r"\brouter\b", r"\brouting\b", r"\bshard\w*",
        r"\breplica\w*", r"\bstateful\b", r"\bsink\b", r"\bcollector\b", r"\bprometheus\b",
        r"\bloki\b", r"\bgrafana\b", r"\btempo\b", r"\bkernel\b", r"\blibrary\b", r"\bdependenc\w*",
        r"\bprecondition\w*", r"\bpostcondition\w*", r"\bchange\s+event\w*", r"\bframework\w*",
        r"\block(?:s|ed|ing)?\b", r"\bcompensat\w*", r"\bpull\s+request\w*", r"\bmigrat\w*",
        r"\bbackfill\w*", r"\bcolumn\w*", r"\bconfigur\w*", r"\bregister\w*", r"\bdocument\w*",
    ],
}

_COMPILED_V2 = {
    c: [re.compile(p, re.I) for p in pats]
    for c, pats in COMPETENCY_V2_PATTERNS.items()
}

COMPETENCY = COMPETENCY_V1


def interview_questions(path):
    txt = Path(path).read_text()
    m = re.search(r"^## Interview Questions and Answers\s*$", txt, re.M)
    if not m:
        return []
    sec = txt[m.end():]
    nxt = re.search(r"^## ", sec, re.M)
    if nxt:
        sec = sec[:nxt.start()]
    return re.findall(r"^\*\*(\d+)\.\s+(.+?)\*\*\s*$", sec, re.M)


def classify_v1(q):
    """Exact historical Step E4 substring classifier (preserved for reproducibility)."""
    ql = q.lower()
    return [c for c, kws in COMPETENCY_V1.items() if any(k in ql for k in kws)]


def classify_v2(q):
    """Amended word-boundary-safe classifier (Appendix Y declared amendment)."""
    return [c for c, regs in _COMPILED_V2.items() if any(r.search(q) for r in regs)]


def classify(q, version="v2"):
    if version == "v1":
        return classify_v1(q)
    return classify_v2(q)


def E4(chapters=range(1, 24)):
    per, comp, unmapped, total, rows = {}, {c: 0 for c in COMPETENCY}, 0, 0, []
    for n in chapters:
        qs = interview_questions(ROOT / "02-manuscript" / f"ch{n:02d}.md")
        per[n] = len(qs)
        for num, q in qs:
            cs = classify(q)
            total += 1
            if not cs:
                unmapped += 1
            for c in cs:
                comp[c] += 1
            rows.append({"chapter": n, "q": int(num), "text": q, "competencies": cs})
    return {"per_chapter": per, "total": total, "unmapped": unmapped, "mapped_share": round(1 - unmapped / total, 4) if total else 0,
            "per_competency": comp, "rows": rows}


# ---------------------------------------------------------------- F1 time-horizon arithmetic
def horizon(base_h, doubling_m, months):
    return base_h * 2 ** (months / doubling_m)


def F1(base=2.0, months=24, target=160.0):
    proj = {d: round(horizon(base, d, months), 2) for d in (4, 7, 12)}
    reach = {d: round(d * math.log2(target / base), 1) for d in (4, 7, 12)}
    return {"projection_24m": proj, "months_to_160h": reach}


# ---------------------------------------------------------------- F2 multi-fault diagnosis
def random_tree(n, rng):
    """deps[i] = services i calls (its dependencies). Service 0 is the deepest dependency (a database)."""
    parent = {i: rng.randrange(0, i) for i in range(1, n)}
    deps = {i: [] for i in range(n)}
    for c, p in parent.items():
        deps[c].append(p)      # child calls parent
    callers = {i: [] for i in range(n)}
    for c, ds in deps.items():
        for d in ds:
            callers[d].append(c)
    return deps, callers


def upstream_of(callers, node):
    """All services that (transitively) depend on node."""
    seen, stack = set(), [node]
    while stack:
        x = stack.pop()
        for c in callers[x]:
            if c not in seen:
                seen.add(c); stack.append(c)
    return seen


def F2(trials=200, n=30, seed=SEED):
    rng = random.Random(seed)
    out = {}
    for k in (1, 2, 3):
        full, masked_miss, miss = 0, 0, 0
        for _ in range(trials):
            deps, callers = random_tree(n, rng)
            faults = rng.sample(range(n), k)
            anomalous = set()
            for f in faults:
                if rng.random() < 0.95:
                    anomalous.add(f)
                for u in upstream_of(callers, f):
                    if rng.random() < 0.95:
                        anomalous.add(u)
            for i in range(n):
                if rng.random() < 0.02:
                    anomalous.add(i)
            roots = {a for a in anomalous if not any(d in anomalous for d in deps[a])}
            if roots == set(faults):
                full += 1
            else:
                miss += 1
                if k >= 2 and any(g in upstream_of(callers, f) for f in faults for g in faults if g != f):
                    masked_miss += 1
        out[k] = {"full": round(full / trials, 3), "misses": miss, "masked_misses": masked_miss}
    return out


# ---------------------------------------------------------------- F3 agent-to-agent incident
def F3(coordinated, minutes=24 * 60, load=5.5, start=6):
    n = start
    last = {"scale": -999, "cost": -999}
    hist = {"scale": [], "cost": []}
    changes, refusals = [], []
    ledger = []           # (minute, agent, delta)
    for t in range(minutes):
        util = load / n
        for agent, want, delta in (("scale", util > 0.85, +1), ("cost", util < 0.8, -1)):
            if not want or t - last[agent] < 10:
                continue
            if sum(1 for x in hist[agent] if t - x < 60) >= 2:
                continue
            if coordinated and any(a != agent and d == -delta and t - m < 360 for m, a, d in ledger):
                if not refusals or refusals[-1]["agent"] != agent or t - refusals[-1]["t"] >= 60:
                    refusals.append({"t": t, "agent": agent, "reason": "would reverse another agent's change within 6 h"})
                continue
            n += delta
            last[agent] = t
            hist[agent].append(t)
            ledger.append((t, agent, delta))
            changes.append({"t": t, "agent": agent, "delta": delta, "replicas": n})
            util = load / n
    reversals = sum(1 for a, b in zip(changes, changes[1:]) if a["agent"] != b["agent"] and a["delta"] == -b["delta"])
    def within(agent):
        ts = [c["t"] for c in changes if c["agent"] == agent]
        return all(sum(1 for y in ts if 0 <= x - y < 60) <= 2 for x in ts)
    return {"changes": len(changes), "reversals": reversals, "after_first_hour": sum(1 for c in changes if c["t"] >= 60),
            "within_bounds": {a: within(a) for a in ("scale", "cost")}, "refusals": len(refusals), "first_changes": changes[:6],
            "final_replicas": n}
