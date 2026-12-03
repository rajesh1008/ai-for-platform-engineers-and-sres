"""How often does the egress check refuse an honest note? (Chapter 3, run 6)

Two kinds of number that appear in honest incident notes and are 13 to 19 digits
long: 16-digit order references (seeded random) and millisecond epoch timestamps
(every second of one day). Writes ../ch03/egress-fp.json. SYNTHETIC inputs; the
check is the real one from contracts.py.
"""
import json
import random
from pathlib import Path

from .contracts import EgressCheck

OUT = Path(__file__).resolve().parents[3] / "ch03" / "egress-fp.json"


def rate(values, template, **kw):
    chk = EgressCheck(**kw)
    refused = sum(1 for v in values if not chk.check("post_incident_note", {"text": template.format(v)}).ok)
    return refused, len(values)


def main(seed: int = 3, n: int = 10_000) -> dict:
    rng = random.Random(seed)
    orders = [str(rng.randrange(10**15, 10**16)) for _ in range(n)]
    start_ms = 1_762_732_800_000  # 2025-11-10 00:00:00 UTC
    stamps = [str(start_ms + s * 1000) for s in range(86_400)]
    t1, t2 = "Retried order {} after the authoriser timeout.", "First error logged at ts={} on payments-auth."
    out = {"label": "SYNTHETIC inputs, real EgressCheck", "seed": seed}
    for name, kw in [("luhn_only", {"pan_first_digits": None}), ("luhn_and_first_digit", {})]:
        r1, n1 = rate(orders, t1, **kw)
        r2, n2 = rate(stamps, t2, **kw)
        out[name] = {"order_refs_16_digit": {"refused": r1, "of": n1, "share": round(r1 / n1, 4)},
                     "epoch_ms_one_day": {"refused": r2, "of": n2, "share": round(r2 / n2, 4)}}
    OUT.write_text(json.dumps(out, indent=1))
    return out


if __name__ == "__main__":
    print(json.dumps(main(), indent=1))
