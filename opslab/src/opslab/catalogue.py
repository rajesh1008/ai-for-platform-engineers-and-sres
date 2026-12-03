"""The Tool Catalogue: what each tool can actually do, pinned by digest.

The Authority Matrix grants a tool by name. A name is not a capability. The
catalogue records the Kubernetes verbs and resources each tool's implementation
needs, per library version, and the platform refuses to load a tool whose
capabilities differ from the pinned set or exceed its tier's ceiling.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import yaml
from pydantic import BaseModel

from .authority import AuthorityMatrix, Tier

READ_VERBS = {"get", "list", "watch"}

# The ceiling per tier: the most a tool at that tier may need. Checked by test.
CEILING = {
    Tier.OBSERVE: {"verbs": READ_VERBS, "forbidden_resources": {"secrets"}},
    # tier 2 executes nothing itself; the ceiling bounds what a human would run from its proposal
    Tier.PROPOSE: {"verbs": READ_VERBS | {"delete", "patch", "create"},
                   "forbidden_resources": {"secrets", "namespaces", "persistentvolumeclaims",
                                           "clusterroles", "clusterrolebindings", "rolebindings"}},
    Tier.ACT_WITH_APPROVAL: {"verbs": READ_VERBS | {"delete", "patch", "create"},
                             "forbidden_resources": {"secrets", "namespaces", "persistentvolumeclaims",
                                                     "clusterroles", "clusterrolebindings", "rolebindings"}},
    Tier.ACT_WITHIN_BOUNDS: {"verbs": READ_VERBS | {"create", "patch"},
                             "forbidden_resources": {"secrets", "namespaces", "persistentvolumeclaims",
                                                     "clusterroles", "clusterrolebindings", "rolebindings",
                                                     "deployments"}},
}


class ToolSpec(BaseModel):
    library: str
    version: str
    capabilities: list[str]        # "verb resource", e.g. "delete pods"
    target_unit: str               # what one call touches: "pod", "deployment", "incident"
    pinned: str | None = None      # digest recorded when a human last reviewed the tool

    def digest(self) -> str:
        return hashlib.sha256(json.dumps(sorted(self.capabilities) + [self.target_unit]).encode()).hexdigest()[:12]


class Catalogue(BaseModel):
    tools: dict[str, ToolSpec]

    @classmethod
    def load(cls, path: str | Path) -> "Catalogue":
        return cls.model_validate(yaml.safe_load(Path(path).read_text()))


def findings(matrix: AuthorityMatrix, cat: Catalogue) -> list[dict]:
    """Every way the catalogue disagrees with the matrix. Empty list means safe to load."""
    out = []
    for name, grant in matrix.tools.items():
        spec = cat.tools.get(name)
        if spec is None:
            out.append({"tool": name, "kind": "uncatalogued", "detail": "granted but not in catalogue"})
            continue
        if spec.pinned and spec.pinned != spec.digest():
            out.append({"tool": name, "kind": "capability_drift",
                        "detail": f"{spec.library} {spec.version}: digest {spec.digest()} != pinned {spec.pinned}"})
        ceiling = CEILING[grant.tier]
        for cap in spec.capabilities:
            verb, _, resource = cap.partition(" ")
            if verb not in ceiling["verbs"] or resource in ceiling["forbidden_resources"]:
                out.append({"tool": name, "kind": "exceeds_tier",
                            "detail": f"'{cap}' exceeds tier {int(grant.tier)} ceiling"})
    return out


def enforce(matrix: AuthorityMatrix, cat: Catalogue) -> list[dict]:
    """Fail closed: quarantine every tool with a finding. Returns the findings."""
    fs = findings(matrix, cat)
    for t in sorted({f["tool"] for f in fs}):
        matrix.quarantine(t, "catalogue finding")
    return fs
