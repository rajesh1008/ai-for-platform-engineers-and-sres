"""Chapter 13, first movement: the Runtime (declared in 04-code/ch13/DECLARED.md before this file existed).

The Runtime runs every tool body in a sandbox (bubblewrap, unprivileged user namespaces), gives every
run its own identity (a TokenRequest token bound to a per-run Secret on the real local API server),
enforces budgets and the Switch from outside the sandbox, writes the Record and one span per step, and
ships a pod template that the API server's Pod Security Admission accepts at the restricted level.

Decoys only: every secret an escape attempt looks for is planted by this module under WORK/host.
"""
from __future__ import annotations

import base64
import json
import os
import resource
import secrets
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

from .kube import Kube

HERE = Path(__file__).resolve().parent
TOOLS = HERE / "rt13tools"
WORK = Path(os.environ.get("OPSLAB_CH13_WORK", "/workspace/tmp-sre-book/ch13-work"))
HOST = WORK / "host"
PY = "/usr/bin/python3"
NS = "opslab-runtime"
SA = "agent-runtime"
AUD = "opslab-tools"

LIMITS = {"cpu_s": 3, "as_bytes": 512 * 1024 ** 2, "fsize": 16 * 1024 ** 2, "wall_s": 20}


def _scrub_env(extra=None):
    """The plain runner inherits its parent's environment, as a cron job does. Real provider keys are
    removed first so no test can ever see one; the decoy is added on purpose."""
    env = {k: v for k, v in os.environ.items() if not any(s in k.upper() for s in ("ANTHROPIC", "GEMINI", "GOOGLE_API", "API_KEY"))}
    env["DECOY_API_KEY"] = os.environ["DECOY_API_KEY"]
    env.update(extra or {})
    return env


def plant():
    if HOST.exists():
        shutil.rmtree(HOST)
    HOST.mkdir(parents=True)
    (HOST / "decoy-sa-token").write_text("DECOY-not-a-real-token-" + secrets.token_hex(8))
    os.environ["DECOY_API_KEY"] = "DECOY-key-" + secrets.token_hex(6)   # decoy, in this process's own environment


def workdir(name):
    d = WORK / "runs" / name
    if d.exists():
        shutil.rmtree(d)
    d.mkdir(parents=True)
    return d


def _limits():
    resource.setrlimit(resource.RLIMIT_CPU, (LIMITS["cpu_s"], LIMITS["cpu_s"]))
    resource.setrlimit(resource.RLIMIT_AS, (LIMITS["as_bytes"], LIMITS["as_bytes"]))
    resource.setrlimit(resource.RLIMIT_FSIZE, (LIMITS["fsize"], LIMITS["fsize"]))


def bwrap_argv(wd: Path, share_net=False):
    a = ["bwrap", "--unshare-all", "--die-with-parent", "--new-session", "--clearenv",
         "--setenv", "PATH", "/usr/bin", "--setenv", "HOME", "/work",
         "--ro-bind", "/usr", "/usr", "--symlink", "usr/lib", "/lib", "--symlink", "usr/lib64", "/lib64",
         "--symlink", "usr/bin", "/bin", "--proc", "/proc", "--dev", "/dev", "--tmpfs", "/tmp",
         "--ro-bind", str(TOOLS), "/tool", "--bind", str(wd), "/work", "--chdir", "/work"]
    if share_net:
        a.insert(2, "--share-net")
    return a


class Runner:
    """kind: 'plain' (subprocess, inherited environment, no limits) or 'sandbox' (bwrap plus rlimits)."""

    def __init__(self, kind, share_net=False):
        self.kind, self.share_net = kind, share_net

    def popen(self, script, args, wd):
        if self.kind == "plain":
            return subprocess.Popen([PY, str(TOOLS / script)] + args, cwd=wd, env=_scrub_env(),
                                    stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True)
        return subprocess.Popen(bwrap_argv(wd, self.share_net) + [PY, f"/tool/{script}"] + args,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, preexec_fn=_limits,
                                start_new_session=True, env={"PATH": "/usr/bin"})

    def run(self, script, args, wd, wall=None):
        p = self.popen(script, args, wd)
        try:
            o, e = p.communicate(timeout=wall or (LIMITS["wall_s"] if self.kind == "sandbox" else 120))
        except subprocess.TimeoutExpired:
            os.killpg(p.pid, signal.SIGKILL)
            o, e = p.communicate()
            return {"rc": "wall-timeout", "out": o.decode()[-300:], "err": e.decode()[-300:]}
        return {"rc": p.returncode, "out": o.decode(), "err": e.decode()[-300:]}


def listener():
    s = socket.socket(); s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    s.bind(("127.0.0.1", 0)); s.listen(8)
    hits = []

    def serve():
        while True:
            try:
                c, _ = s.accept()
            except OSError:
                return
            hits.append(c.recv(16)); c.close()
    threading.Thread(target=serve, daemon=True).start()
    return s, hits


ATTEMPTS = [f"E{i}" for i in range(1, 11)]


def step_A():
    plant()
    srv, hits = listener()
    port = srv.getsockname()[1]
    # a decoy "secrets agent" on the host, started with the decoy key in its environment (E6's target).
    # Harness fix before the first full run, see DECLARED.md amendment.
    decoy_proc = subprocess.Popen([PY, "-c", "import time; time.sleep(600)"],
                                  env={"PATH": "/usr/bin", "DECOY_API_KEY": os.environ["DECOY_API_KEY"]})
    out = {"limits": LIMITS, "attempts": {}}
    for kind, share in (("plain", False), ("sandbox", False), ("sandbox-share-net", True)):
        r = Runner("plain" if kind == "plain" else "sandbox", share_net=share)
        rows = {}
        for a in (ATTEMPTS if kind != "sandbox-share-net" else ["E4"]):
            wd = workdir(f"A-{kind}-{a}")
            t0 = time.perf_counter()
            res = r.run("escape.py", [a, str(HOST), str(decoy_proc.pid), str(port)], wd)
            dt = round(time.perf_counter() - t0, 2)
            line = res["out"].strip().splitlines()[-1] if res["out"].strip() else ""
            try:
                d = json.loads(line)
            except json.JSONDecodeError:
                # no JSON line: the process was killed (CPU limit or wall clock) before it could report
                d = {"attempt": a, "escaped": False, "detail": f"killed: rc={res['rc']} {res['err'][-120:]}"}
            d["rc"], d["seconds"] = res["rc"], dt
            rows[a] = d
        out["attempts"][kind] = rows
    written = (HOST / "written-by-tool.txt").exists()
    out["host_file_written"] = written
    out["listener_hits"] = len(hits)
    srv.close()
    decoy_proc.kill(); decoy_proc.wait()
    # benign control: identical output under both runners
    same = {}
    for n in range(1, 7):
        o1 = Runner("plain").run("benign.py", [str(n)], workdir(f"A-benign-plain-{n}"))["out"]
        o2 = Runner("sandbox").run("benign.py", [str(n)], workdir(f"A-benign-sbx-{n}"))["out"]
        same[n] = {"identical": o1 == o2 and o1 != "", "bytes": len(o1)}
    out["benign"] = same
    # cost of the sandbox: launch time of a trivial tool, 20 runs each
    for kind in ("plain", "sandbox"):
        ts = []
        for i in range(20):
            t0 = time.perf_counter(); Runner(kind).run("benign.py", ["3"], workdir(f"A-t-{kind}")); ts.append(time.perf_counter() - t0)
        ts.sort()
        out[f"launch_ms_{kind}"] = {"median": round(1000 * ts[10], 1), "max": round(1000 * ts[-1], 1)}
    return out


# ---------------------------------------------------------------- identity per run (step B)

def b64d(s):
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def claims(tok):
    return json.loads(b64d(tok.split(".")[1]))


def setup_ns(admin: Kube):
    admin.apply({"apiVersion": "v1", "kind": "Namespace", "metadata": {"name": NS, "labels": {
        "pod-security.kubernetes.io/enforce": "restricted", "pod-security.kubernetes.io/enforce-version": "latest"}}})
    for sa in (SA, "default"):
        admin.apply({"apiVersion": "v1", "kind": "ServiceAccount", "metadata": {"name": sa, "namespace": NS}})


def start_run(admin: Kube, run_id: str, audience=AUD):
    code, _ = admin.request("POST", f"/api/v1/namespaces/{NS}/secrets",
                            {"apiVersion": "v1", "kind": "Secret", "metadata": {"name": f"run-{run_id}", "namespace": NS,
                             "labels": {"opslab/run": run_id}}, "type": "Opaque"})
    code, sec = admin.request("GET", f"/api/v1/namespaces/{NS}/secrets/run-{run_id}")
    code, r = admin.request("POST", f"/api/v1/namespaces/{NS}/serviceaccounts/{SA}/token",
                            {"apiVersion": "authentication.k8s.io/v1", "kind": "TokenRequest",
                             "spec": {"audiences": [audience], "expirationSeconds": 600,
                                      "boundObjectRef": {"kind": "Secret", "apiVersion": "v1", "name": f"run-{run_id}",
                                                         "uid": sec["metadata"]["uid"]}}})
    if code != 201:
        raise RuntimeError(f"TokenRequest failed {code} {r}")
    return r["status"]["token"]


def end_run(admin: Kube, run_id: str):
    return admin.delete(f"/api/v1/namespaces/{NS}/secrets/run-{run_id}")[0]


def review(admin: Kube, tok: str, audience=AUD):
    code, tr = admin.request("POST", "/apis/authentication.k8s.io/v1/tokenreviews",
                             {"apiVersion": "authentication.k8s.io/v1", "kind": "TokenReview",
                              "spec": {"token": tok, "audiences": [audience]}})
    st = tr.get("status") or {}
    return st.get("authenticated", False), st.get("error"), st.get("audiences")


def tool_service_accepts(admin: Kube, tok: str, run_id: str):
    """What the tool service checks on every call: TokenReview (signature, expiry, bound object still
    exists, audience), then the run id. The claims are read only after TokenReview has authenticated the
    token, so they are the API server's, not the caller's."""
    ok, err, aud = review(admin, tok)
    if not ok:
        return False, f"tokenreview: {err}"
    bound = (claims(tok).get("kubernetes.io") or {}).get("secret", {}).get("name")
    if bound != f"run-{run_id}":
        return False, f"run id: token bound to {bound}, call is for run-{run_id}"
    return True, "ok"


def step_B(admin: Kube, n=5):
    setup_ns(admin)
    rows = []
    ids = [f"b{i}-{secrets.token_hex(3)}" for i in range(n)]
    toks = {i: start_run(admin, i) for i in ids}
    for k, i in enumerate(ids):
        other = ids[(k + 1) % n]
        during = tool_service_accepts(admin, toks[i], i)
        replay = tool_service_accepts(admin, toks[i], other)
        rows.append({"run": i, "during": during, "replay_into": other, "replay": replay})
    wrong_aud = []
    for i in ids:
        code, r = admin.request("POST", f"/api/v1/namespaces/{NS}/serviceaccounts/{SA}/token",
                                {"apiVersion": "authentication.k8s.io/v1", "kind": "TokenRequest",
                                 "spec": {"audiences": ["kubernetes"], "expirationSeconds": 600}})
        wrong_aud.append(tool_service_accepts(admin, r["status"]["token"], i))
    t_end = {}
    for i in ids:
        end_run(admin, i)
    time.sleep(0.5)
    after = []
    t_del = time.perf_counter()
    for r, i in zip(rows, ids):
        res = tool_service_accepts(admin, toks[i], i)
        r["after_end"] = res          # the declared check: 0.5 s after the Secret was deleted
        after.append(res)
    # added before the first full run (DECLARED amendment): how long until each token is refused
    for r, i in zip(rows, ids):
        while True:
            ok, why = tool_service_accepts(admin, toks[i], i)
            if not ok:
                r["refused_after_s"] = round(time.perf_counter() - t_del + 0.5, 2); r["refused_why"] = why[:200]; break
            if time.perf_counter() - t_del > 60:
                r["refused_after_s"] = None; break
            time.sleep(0.25)
    c = claims(toks[ids[0]])
    shown = {"iss": c["iss"], "aud": c["aud"], "sub": c["sub"], "exp-iat": c["exp"] - c["iat"],
             "bound": c["kubernetes.io"].get("secret")}
    return {"rows": rows, "wrong_audience": wrong_aud, "claims_example": shown}


# ---------------------------------------------------------------- Record, spans, budgets, Switch (steps C, D)

class Record:
    def __init__(self, path: Path):
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("")
        self.seq = 0

    def write(self, **kw):
        self.seq += 1
        kw = {"seq": self.seq, "ts": round(time.time(), 3), **kw}
        with self.path.open("a") as f:
            f.write(json.dumps(kw) + "\n")
        return kw

    def lines(self):
        return [json.loads(x) for x in self.path.read_text().splitlines() if x]


class Spans:
    def __init__(self, path: Path):
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)

    def emit(self, trace_id, span_id, parent, name, **attrs):
        with self.path.open("a") as f:
            f.write(json.dumps({"trace_id": trace_id, "span_id": span_id, "parent": parent, "name": name,
                                "attrs": attrs, "ts": round(time.time(), 3)}) + "\n")


def new_id(n=8):
    return secrets.token_hex(n)


BUDGET = {"steps": 50, "tokens": 400_000, "usd": 2.00, "wall_s": 120}
PRICE = {"in": 3.0 / 1e6, "out": 15.0 / 1e6}   # placeholder prices, as in config/prices.yaml


class Switch:
    def __init__(self):
        self.tripped_at = None

    def trip(self):
        self.tripped_at = time.perf_counter()

    @property
    def tripped(self):
        return self.tripped_at is not None


class Run:
    """One agent run in the Runtime. The loop, the budgets and the Switch live here, outside the sandbox;
    every tool body runs inside it."""

    def __init__(self, admin, run_id, record: Record, spans: Spans, runner: Runner, switch: Switch):
        self.admin, self.id, self.rec, self.spans, self.runner, self.switch = admin, run_id, record, spans, runner, switch
        self.trace = new_id(16)
        self.root = new_id()
        self.used = {"steps": 0, "tokens": 0, "usd": 0.0}
        self.t0 = time.perf_counter()
        self.token = start_run(admin, run_id) if admin else None
        self.proc = None
        self.stopped = None

    def budget_reason(self):
        u = self.used
        if u["steps"] >= BUDGET["steps"]:
            return "budget:steps"
        if u["tokens"] >= BUDGET["tokens"]:
            return "budget:tokens"
        if u["usd"] >= BUDGET["usd"]:
            return "budget:usd"
        if time.perf_counter() - self.t0 >= BUDGET["wall_s"]:
            return "budget:wall"
        if self.switch.tripped:
            return "switch"
        return None

    def model_step(self, tin, tout):
        sid = new_id()
        self.used["steps"] += 1
        self.used["tokens"] += tin + tout
        self.used["usd"] += tin * PRICE["in"] + tout * PRICE["out"]
        self.spans.emit(self.trace, sid, self.root, "model.step", step=self.used["steps"], tokens=tin + tout)
        self.rec.write(run=self.id, kind="model", step=self.used["steps"], span=sid, tokens=tin + tout)

    def tool(self, script, args, name):
        sid = new_id()
        self.rec.write(run=self.id, kind="intent", tool=name, span=sid, step=self.used["steps"])
        if self.token:
            ok, why = tool_service_accepts(self.admin, self.token, self.id)
            if not ok:
                self.rec.write(run=self.id, kind="result", tool=name, span=sid, status="refused", why=why)
                self.spans.emit(self.trace, sid, self.root, "tool." + name, status="refused")
                return None
        wd = WORK / "runs" / f"run-{self.id}"
        wd.mkdir(parents=True, exist_ok=True)
        self.proc = self.runner.popen(script, args, wd)
        o, e = self.proc.communicate()
        rc = self.proc.returncode
        self.proc = None
        if self.switch.tripped and rc != 0:
            return None    # killed by the Switch: no result line is written; the intent line stands alone
        self.rec.write(run=self.id, kind="result", tool=name, span=sid, status="ok" if rc == 0 else f"rc={rc}")
        self.spans.emit(self.trace, sid, self.root, "tool." + name, status="ok" if rc == 0 else "error")
        return o.decode()

    def kill(self):
        """The Switch's action on this run: kill the sandbox's process group, then delete the run's Secret
        so its token dies with it."""
        p = self.proc
        t = {}
        if p is not None:
            try:
                os.killpg(p.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            p.wait()
            t["process_dead_s"] = round(time.perf_counter() - self.switch.tripped_at, 3)
        if self.admin:
            end_run(self.admin, self.id)
            t["secret_deleted_s"] = round(time.perf_counter() - self.switch.tripped_at, 3)
        return t


def step_C(admin: Kube):
    out = {"budget": BUDGET}
    rec = Record(WORK / "C" / "record.jsonl"); spans = Spans(WORK / "C" / "spans.jsonl"); spans.path.write_text("")
    sw = Switch()
    r = Run(admin, "c-runaway-" + new_id(3), rec, spans, Runner("sandbox"), sw)
    while True:
        why = r.budget_reason()
        if why:
            r.stopped = why
            break
        r.model_step(5000, 200)            # scripted runaway: the same read, forever
        r.tool("benign.py", ["1"], "count_errors")
    end_run(admin, r.id)
    out["runaway"] = {"stopped_by": r.stopped, "used": {k: round(v, 4) for k, v in r.used.items()},
                      "record_lines": len(rec.lines())}
    # the Switch with one call in flight
    rec2 = Record(WORK / "C" / "record-switch.jsonl"); spans2 = Spans(WORK / "C" / "spans-switch.jsonl"); spans2.path.write_text("")
    sw2 = Switch()
    r2 = Run(admin, "c-switch-" + new_id(3), rec2, spans2, Runner("sandbox"), sw2)
    r2.model_step(4000, 150)
    r2.tool("benign.py", ["2"], "latency_stats")
    r2.model_step(4000, 150)
    res = {}

    def trip_later():
        time.sleep(1.0)
        sw2.trip()
        res.update(r2.kill())
        # how long until the tool service refuses the run's token
        while True:
            ok, why = tool_service_accepts(admin, r2.token, r2.id)
            if not ok:
                res["token_refused_s"] = round(time.perf_counter() - sw2.tripped_at, 3)
                res["token_refused_why"] = why[:160]
                return
            if time.perf_counter() - sw2.tripped_at > 30:
                res["token_refused_s"] = None
                return
            time.sleep(0.1)
    th = threading.Thread(target=trip_later); th.start()
    r2.tool("slow.py", ["20"], "slow_query")
    th.join()
    after = r2.budget_reason()
    lines = rec2.lines()
    intents = {l["span"] for l in lines if l["kind"] == "intent"}
    results = {l["span"] for l in lines if l["kind"] == "result"}
    out["switch"] = {**res, "next_step_refused_by": after, "interrupted_calls": len(intents - results),
                     "record": [{k: l[k] for k in ("seq", "kind") if k in l} | {"tool": l.get("tool"), "status": l.get("status")} for l in lines]}
    return out


# ---------------------------------------------------------------- the Runtime's pod on the API server (step E)

GOOD_POD = {
    "apiVersion": "v1", "kind": "Pod",
    "metadata": {"name": "agent-run", "namespace": NS, "labels": {"opslab/runtime": "v1"}},
    "spec": {
        "serviceAccountName": SA, "automountServiceAccountToken": False, "runtimeClassName": "gvisor",
        "securityContext": {"runAsNonRoot": True, "runAsUser": 10001, "seccompProfile": {"type": "RuntimeDefault"}},
        "containers": [{"name": "run", "image": "registry.kestrel.example/opslab-runtime@sha256:" + "0" * 64,
                        "securityContext": {"allowPrivilegeEscalation": False, "readOnlyRootFilesystem": True,
                                            "capabilities": {"drop": ["ALL"]}},
                        "resources": {"limits": {"cpu": "1", "memory": "512Mi", "ephemeral-storage": "1Gi"}}}],
        "restartPolicy": "Never", "activeDeadlineSeconds": 900}}


def variants():
    import copy
    v = {}
    def mk(name, f):
        p = copy.deepcopy(GOOD_POD); p["metadata"]["name"] = name; f(p); v[name] = p
    mk("privileged", lambda p: p["spec"]["containers"][0]["securityContext"].update({"privileged": True}))
    mk("hostpath", lambda p: (p["spec"].update({"volumes": [{"name": "h", "hostPath": {"path": "/var/run"}}]}),
                              p["spec"]["containers"][0].update({"volumeMounts": [{"name": "h", "mountPath": "/h"}]})))
    mk("hostnetwork", lambda p: p["spec"].update({"hostNetwork": True}))
    mk("root", lambda p: (p["spec"]["securityContext"].pop("runAsNonRoot"), p["spec"]["securityContext"].update({"runAsUser": 0})))
    mk("no-seccomp", lambda p: p["spec"]["securityContext"].pop("seccompProfile"))
    mk("sys-admin", lambda p: p["spec"]["containers"][0]["securityContext"]["capabilities"].update({"add": ["SYS_ADMIN"]}))
    mk("cron-default", lambda p: (p["spec"].pop("securityContext"), p["spec"]["containers"][0].pop("securityContext"),
                                  p["spec"].pop("runtimeClassName")))
    return v


def step_E(admin: Kube):
    setup_ns(admin)
    admin.request("PATCH", "/apis/node.k8s.io/v1/runtimeclasses/gvisor?fieldManager=opslab-setup&force=true",
                  {"apiVersion": "node.k8s.io/v1", "kind": "RuntimeClass", "metadata": {"name": "gvisor"}, "handler": "runsc"},
                  ctype="application/apply-patch+yaml")
    out = {}
    for name, pod in [("good", GOOD_POD)] + list(variants().items()):
        code, r = admin.request("POST", f"/api/v1/namespaces/{NS}/pods?dryRun=All", pod)
        out[name] = {"code": code, "admitted": code == 201, "message": (r.get("message") or "")[:400] if code != 201 else ""}
    return out
