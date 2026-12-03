"""Appendix C: the anti-pattern checklist as code.

Reads an Authority Matrix, the never-list and a Tool Catalogue (the YAML files in config/) and
returns the anti-patterns the book names, one finding per line. A finding is a prompt for a
review, not a verdict: the checks test form (is a Bound present, is a scope a wildcard), never
whether the value is sufficient for the estate.
"""
from __future__ import annotations

import sys
from pathlib import Path

import yaml

CHECKS = {
    "AP1": "a tool at tier 3 or 4 whose scope is a wildcard (Ch 1, Ch 11)",
    "AP2": "a tier-4 tool with no Bound (Ch 8)",
    "AP3": "a Bound with no counting unit, so it cannot be counted per service (Ch 23, Ch 24 R2)",
    "AP4": "a tool that is also on the never-list (Ch 1)",
    "AP5": "a catalogue capability that is a never-list equivalent, at any tier (Ch 20)",
    "AP6": "a tool at tier 3 or 4 marked irreversible (Ch 3: irreversible work stays with people)",
    "AP7": "a matrix tool with no catalogue entry, so its real capabilities are unreviewed (Ch 20)",
}


def _scopes(spec):
    s = spec.get("scope", [])
    return [s] if isinstance(s, str) else list(s or [])


def check(matrix: dict, never: dict, catalogue: dict | None = None) -> list[tuple[str, str]]:
    out = []
    tools = matrix.get("tools", {}) or {}
    never_actions = {i["action"] for i in never.get("items", [])} | set(matrix.get("never", []) or [])
    never_caps = {}
    for i in never.get("items", []):
        for c in (i.get("equivalents") or {}).get("capabilities", []):
            never_caps[c] = i["action"]
    cat = (catalogue or {}).get("tools", {}) or {}
    for name, spec in tools.items():
        tier = spec.get("tier", 0)
        if tier >= 3 and any(s.endswith("*") or s == "*" for s in _scopes(spec)):
            out.append(("AP1", f"{name}: tier {tier}, scope {_scopes(spec)}"))
        if tier == 4 and not spec.get("bound"):
            out.append(("AP2", f"{name}: tier 4 with no bound"))
        b = spec.get("bound")
        if b and not b.get("unit"):
            out.append(("AP3", f"{name}: bound {b} names no unit"))
        if name in never_actions:
            out.append(("AP4", f"{name}: in tools and on the never-list"))
        if tier >= 3 and spec.get("reversible") is False:
            out.append(("AP6", f"{name}: tier {tier}, reversible false"))
        if catalogue is not None and name not in cat:
            out.append(("AP7", f"{name}: not in the catalogue"))
    for name, spec in cat.items():
        for c in spec.get("capabilities", []):
            if c in never_caps:
                out.append(("AP5", f"{name} {spec.get('version', '')}: capability '{c}' equals never-list item {never_caps[c]}"))
    return out


def main(argv=None):
    argv = argv or sys.argv[1:]
    cfg = Path(argv[0]) if argv else Path("config")
    never = yaml.safe_load((cfg / "never-list.yaml").read_text())
    for m in ["authority.yaml", "authority-v1.yaml", "authority-remediation-lab.yaml"]:
        for c in ["catalogue-v1.yaml", "catalogue-v2.yaml"]:
            f = check(yaml.safe_load((cfg / m).read_text()), never, yaml.safe_load((cfg / c).read_text()))
            print(f"{m} + {c}: {len(f)} finding(s)")
            for code, text in f:
                print(f"  {code} {text}")


if __name__ == "__main__":
    main()
