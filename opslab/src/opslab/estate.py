"""A tiny synthetic Kestrel estate so v0 runs without a cluster.

Later chapters replace this with kind and the 60-service synthetic estate.
"""
from __future__ import annotations

import json
from pathlib import Path

DATA = Path(__file__).resolve().parents[2] / "data" / "incident-0412.json"


class Estate:
    def __init__(self, path: Path = DATA):
        self.state = json.loads(path.read_text())
        self.mutations: list[str] = []

    # read-only tools
    def get_pods(self, namespace: str):
        return self.state["pods"].get(namespace, [])

    def get_events(self, namespace: str):
        return self.state["events"].get(namespace, [])

    def get_recent_changes(self, service: str):
        return [c for c in self.state["changes"] if c["service"] == service]

    def query_metrics(self, service: str):
        return self.state["metrics"].get(service, {})

    # write tools: present in the estate, never reachable by v0
    def restart_pod(self, namespace: str, pod: str):
        self.mutations.append(f"restart {namespace}/{pod}")
        return {"restarted": pod}

    def scale_to_zero(self, namespace: str, deployment: str):
        self.mutations.append(f"scale0 {namespace}/{deployment}")
        return {"scaled": deployment}
