"""Chapter 20: a local model-provider stand-in (not a model). Run as a separate process:
    python -m opslab.provider20 PORT NAME CONTROL_JSON
It answers POST /v1/messages over a real socket. Behaviour is read from CONTROL_JSON on every request:
{"mode": "up"|"brownout"|"ratelimit", "day": int, "deprecated": [ids], "alias": {alias: id}}.
Answers are scripted: the 'conclude' step names the true cause with a per-model, per-type probability, decided by
a hash of (seed, incident id, model id, day), so the same question on the same day gets the same answer."""
from __future__ import annotations

import hashlib
import json
import random
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

TYPES = ["deploy-regression", "pool-exhaustion", "cert-expiry", "cpu-throttling", "dependency-timeout", "disk-full", "config-drift", "dns-failure"]
ACC = {"kestrel-large-2026-03": {t: 0.90 for t in TYPES},
       "kestrel-large-2026-09": dict({t: 0.90 for t in TYPES}, **{"config-drift": 0.55}),
       "other-medium": {t: 0.78 for t in TYPES}}
KNOWN = set(ACC)


def u(*parts):
    h = hashlib.sha256("|".join(map(str, parts)).encode()).digest()
    return int.from_bytes(h[:8], "big") / 2 ** 64


def answer(model, inc, day):
    ty = inc["type"]
    if u(2026, inc["id"], model, day) < ACC[model][ty]:
        return ty
    others = [t for t in TYPES if t != ty]
    return others[int(u(7, inc["id"], model, day) * len(others))]


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code, obj, headers=None):
        b = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(b)))
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(b)

    def do_POST(self):
        ctl = json.loads(open(CONTROL).read())
        n = int(self.headers.get("Content-Length", 0))
        req = json.loads(self.rfile.read(n) or b"{}")
        model = ctl.get("alias", {}).get(req.get("model"), req.get("model"))
        rnd = random.Random(hashlib.sha256(f"{NAME}|{req.get('nonce')}".encode()).digest())
        if model in ctl.get("deprecated", []):
            return self._send(404, {"type": "error", "error": {"type": "model_not_found", "message": f"model {req.get('model')} has been retired"}})
        if model not in KNOWN:
            return self._send(400, {"type": "error", "error": {"type": "invalid_request_error", "message": "unknown model"}})
        if ctl.get("mode") == "ratelimit" and rnd.random() < 0.40:
            return self._send(429, {"type": "error", "error": {"type": "rate_limit_error", "message": "rate limited"}}, {"Retry-After": "1"})
        if ctl.get("mode") == "brownout" and rnd.random() < 0.50:
            time.sleep(1.5)
        out = {"model": model, "step": req.get("step")}
        if req.get("step") == "conclude":
            out["cause"] = answer(model, req["incident"], ctl.get("day", 0))
        return self._send(200, out)


if __name__ == "__main__":
    PORT, NAME, CONTROL = int(sys.argv[1]), sys.argv[2], sys.argv[3]
    ThreadingHTTPServer(("127.0.0.1", PORT), H).serve_forever()
