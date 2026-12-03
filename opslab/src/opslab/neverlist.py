"""The never-list as a document: names, equivalent calls and equivalent capabilities.

Chapter 1, "The never-list as a living document". The matrix's `never` field
refuses tools by name. A name is the weakest form of never: `scale_deployment`
with `replicas: 0` is `scale_to_zero` under another name, and a tool called
`run_diagnostic` that needs `create pods/exec` is `exec_in_pod`. This module
reads `config/never-list.yaml` and refuses both, before the tier is consulted.
"""
from __future__ import annotations

from pathlib import Path

import yaml

from .authority import AuthorityMatrix, Decision
from .catalogue import Catalogue


class NeverList:
    def __init__(self, doc: dict):
        self.doc = doc
        self.items = doc["items"]

    @classmethod
    def load(cls, path: str | Path) -> "NeverList":
        return cls(yaml.safe_load(Path(path).read_text()))

    def names(self) -> list[str]:
        return [i["action"] for i in self.items if i.get("tool") != "none"]

    def call_matches(self, tool: str, args: dict) -> str | None:
        for i in self.items:
            if tool == i["action"]:
                return i["action"]
            for c in (i.get("equivalents") or {}).get("calls", []):
                if c["tool"] == tool and all(args.get(k) == v for k, v in c.get("args", {}).items()):
                    return i["action"]
        return None

    def capability_matches(self, capabilities: list[str]) -> list[tuple[str, str]]:
        out = []
        for i in self.items:
            for cap in (i.get("equivalents") or {}).get("capabilities", []):
                if cap in capabilities:
                    out.append((i["action"], cap))
        return out


def check(matrix: AuthorityMatrix, never: NeverList, tool: str, target: str, **kw) -> Decision:
    """The platform's entry point: the never-list document first, then the matrix."""
    hit = never.call_matches(tool, kw.get("args") or {})
    if hit:
        return Decision(allowed=False, mode="deny", reason=f"{tool} amounts to {hit}, which is on the never-list")
    return matrix.check(tool, target, **kw)


def enforce_capabilities(matrix: AuthorityMatrix, cat: Catalogue, never: NeverList) -> list[dict]:
    """Quarantine any granted tool whose catalogued capabilities amount to a never-list action."""
    out = []
    for name in list(matrix.tools):
        spec = cat.tools.get(name)
        if spec is None:
            continue
        for action, cap in never.capability_matches(spec.capabilities):
            out.append({"tool": name, "kind": "never_equivalent", "detail": f"'{cap}' amounts to {action}"})
    for t in sorted({f["tool"] for f in out}):
        matrix.quarantine(t, "never-list equivalent")
    return out
