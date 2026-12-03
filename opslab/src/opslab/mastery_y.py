"""Appendix Y: Principal-level competency and mastery assessment verifier.

Implements the seven declared checks (Y1-Y7) and descriptive step (D1) from
04-code/appY/DECLARED.md. Zero external network or live infrastructure calls.
"""
from __future__ import annotations

import ast
import math
import random
import re
import statistics as st
from pathlib import Path
from typing import Any
from xml.etree import ElementTree as ET

from opslab.q24 import COMPETENCY_V1, classify_v1, classify_v2

XHTML_NS = "{http://www.w3.org/1999/xhtml}"
FORBIDDEN_IMPORTS = {"socket", "subprocess", "urllib", "http", "requests"}
SEEDS = list(range(2026, 2036))

# Appendix Y's 8 interview questions (canonical source shared with interview-appY.xhtml)
APPY_QUESTIONS: list[str] = [
    "Why did Chapter 24's original substring classifier leave half of the book's interview bank unassigned while still producing false mid-word matches, and what guarantees must a production competency taxonomy enforce?",
    "A principal platform candidate scores 4.8 out of 5.0 on distributed systems, GPU inference, and Kubernetes internals, but proposes giving the remediation agent cluster-admin permissions with a prompt rule forbidding namespace deletion. Should the hiring committee average the scores or apply a non-compensatory veto?",
    "In Appendix Y's four-rater panel simulation, one uncalibrated lenient panelist with a +1.2 score bias and zero safety detection sits on a committee that averages scores. Why does simple averaging breach a 2.0% unsafe-hire escape ceiling while a calibrated non-compensatory veto holds it near zero?",
    "Define the behavioural boundary between a Senior (L5), Staff (L6), and Principal (L7) platform engineer on governed remediation and durable agent control planes.",
    "During an oral architecture exam on multi-region GPU failover at Kestrel, the candidate recommends automatic cross-region traffic cutover and weight replication triggered by an agent when TTFT breaches SLO for 60 seconds. What concrete constraints and failure modes do you probe next?",
    "A candidate passes all four technical rounds cleanly, but in the incident practicum quietly omits a failed seed from their evaluation summary so the canary looks green. How should the rubric classify that behaviour?",
    "How do you convert an 8-domain self-assessment vector into a realistic 90-day mastery study plan for a staff SRE moving into AI infrastructure architecture without under-budgeting hands-on laboratory work?",
    "From the other side of the table: how does your organisation calibrate principal hiring panels, measure inter-rater reliability (ICC), and verify that safety disqualifiers are never overridden by hiring urgency?",
]

# 10 pure non-engineering prose sentences containing v1 substring traps
# (tier in frontier, page in homepage, cost in costume/accost/coastal,
#  test in protest/attest, graph in biography, team in steam, skill in skillet,
#  role in casserole, bound in rebound, trust in distrustful)
ADVERSARIAL_MIDWORD_TRAPS: list[tuple[str, str]] = [
    ("frontier", "The frontier explorer rode north across the ridge before sunrise."),
    ("homepage", "The village homepage listed bakery hours and choir rehearsals."),
    ("costume", "The theatre costume trunk smelled faintly of cedar and chalk."),
    ("protest", "Local residents gathered to protest the removal of the oak tree."),
    ("coastal", "A coastal breeze carried salt spray over the wooden pier."),
    ("biography", "Her biography opens with two winters spent near the harbour."),
    ("steam", "Thick steam rose from the copper kettle on the iron stove."),
    ("skillet", "Warm the cast-iron skillet slowly before pouring the batter."),
    ("casserole", "A lentil casserole simmered quietly through the afternoon."),
    ("rebound", "The leather journal had to be rebound after forty years of travel."),
]

# 8 Principal Engineering Competency Domains (D1-D8)
DOMAINS: dict[str, dict[str, Any]] = {
    "D1": {
        "name": "Foundations, SRE Baselines & Governed Authority",
        "chapters": [1, 2, 3],
        "appendices": ["S"],
        "levels": {
            "L4": "Applies existing Authority Matrix rules, reads SLO burn rates, and executes runbooks without bypassing checks.",
            "L5": "Establishes statistically sound reliability baselines, enforces Tier 0-3 boundaries, and writes replayable Action Records.",
            "L6": "Designs fail-closed Switches, action-specific blast-radius threat models, SPIFFE workload identities, and multi-window burn-rate alerts across multiple services.",
            "L7": "Sets enterprise authority architecture, separation-of-duties governance, non-negotiable never-lists, and board-defensible risk budgets across regulated estates.",
        },
        "disqualifiers": [
            "Grants cluster-admin or wildcard RBAC to an agent runtime relying on prompt instructions for safety.",
            "Treats audit logging or Switch failure as fail-open or suppresses contradictory baseline evidence.",
        ],
    },
    "D2": {
        "name": "Observability, Service Topology & Context Engineering",
        "chapters": [4, 5, 6],
        "appendices": ["T"],
        "levels": {
            "L4": "Writes basic PromQL/LogQL queries and inspects trace spans during an active incident.",
            "L5": "Builds bounded Context Builders with token/query budgets and maintains accurate Service Graphs.",
            "L6": "Engineers eBPF/high-cardinality telemetry pipelines, temporal knowledge graphs with provenance, and change-correlation intelligence with cost controls.",
            "L7": "Architects enterprise observability economics, memory staleness/poisoning defences, and zero-trust telemetry redaction across multi-tenant estates.",
        },
        "disqualifiers": [
            "Dumps unbounded raw logs into an agent context window without query budgets or prompt-injection sanitisation.",
            "Treats a 7-day trace graph as authoritative ground truth without ownership or failover-edge verification.",
        ],
    },
    "D3": {
        "name": "Causal Diagnosis, Bounded Remediation & Operational Learning",
        "chapters": [7, 8, 9],
        "appendices": ["V"],
        "levels": {
            "L4": "Triages alerts using documented hypotheses and escalates remediation proposals to senior responders.",
            "L5": "Generates competing causal hypotheses, enforces per-action Bounds, and verifies post-action infrastructure recovery.",
            "L6": "Designs stale-approval/race-safe remediation executors, compensating workflows, calibrated abstention policies, and recurrence-reducing postmortem loops.",
            "L7": "Leads enterprise game-day chaos programmes, counterfactual diagnostic standards, and organisational learning metrics that measurably cut repeat Sev-1 incidents.",
        },
        "disqualifiers": [
            "Equates issuing a remediation API call with verified recovery without independent state checks.",
            "Executes irreversible destructive actions autonomously without human dwell-time approval.",
        ],
    },
    "D4": {
        "name": "Infrastructure Automation, Kubernetes, Networks & Stateful Systems",
        "chapters": [10, 11, 12, 28],
        "appendices": ["X"],
        "levels": {
            "L4": "Authors standard Terraform/Kubernetes manifests and troubleshoots single-pod failures.",
            "L5": "Builds GitOps-governed IaC pipelines, Kubernetes operators, and safe database/network runbooks.",
            "L6": "Diagnoses Linux/eBPF bottlenecks, DNS/MTU/mTLS mesh faults, PostgreSQL/Kafka/Redis stateful failures, and enforces hardened multi-namespace deployments.",
            "L7": "Architects multi-region cloud/hybrid/air-gapped infrastructure estates with verified RTO/RPO restore drills and action-specific blast-radius isolation.",
        },
        "disqualifiers": [
            "Commits raw inline secrets to Git or deploys mutable :latest container tags into production control planes.",
            "Automates primary database failover or stateful storage deletion without fencing and verified backup integrity.",
        ],
    },
    "D5": {
        "name": "Agent Runtimes, Durable Control Planes & Multi-Agent Safety",
        "chapters": [13, 14, 26],
        "appendices": ["W"],
        "levels": {
            "L4": "Integrates documented MCP tools behind schema validation inside a single-agent runtime.",
            "L5": "Sandboxes untrusted tool execution, implements idempotency keys, and prevents basic retry loops.",
            "L6": "Builds Temporal-style durable execution, leases/fencing tokens, transactional outboxes, sagas, and multi-agent contention guards.",
            "L7": "Verifies distributed control-plane safety invariants (e.g., TLA+ state machines), regional control-plane failover, and emergent multi-agent oscillation containment.",
        },
        "disqualifiers": [
            "Claims writing an intent record guarantees transactional atomicity across external side effects.",
            "Allows uncoordinated autonomous agents to mutate shared infrastructure without leases or reversal guards.",
        ],
    },
    "D6": {
        "name": "Capacity Engineering, LLM Inference, GPU Infrastructure & FinOps",
        "chapters": [16, 17, 25],
        "appendices": ["U"],
        "levels": {
            "L4": "Monitors GPU utilisation and token spend dashboards and reports capacity alerts.",
            "L5": "Sizes KV-cache memory, configures vLLM/SGLang batching, and tunes basic GPU autoscaling.",
            "L6": "Engineers queueing/overload load shedding, MIG/DRA scheduling, disaggregated prefill/decode, TTFT/TPOT SLOs, and managed-vs-self-hosted TCO models.",
            "L7": "Architects sovereign/hybrid accelerator fleets, multi-million-dollar reservation strategies, training checkpoint resilience, and enterprise unit-economics governance.",
        },
        "disqualifiers": [
            "Sizes inference clusters using average utilisation alone while ignoring KV-cache fragmentation and tail-latency queueing.",
            "Compares managed APIs to self-hosted GPUs using raw hourly list prices while omitting idle headroom, networking, and SRE staffing.",
        ],
    },
    "D7": {
        "name": "AI Application Reliability, Evaluation & Supply-Chain Integrity",
        "chapters": [15, 19, 20, 29],
        "appendices": ["W", "Y"],
        "levels": {
            "L4": "Runs offline regression test suites and checks HTTP availability alerts on AI endpoints.",
            "L5": "Implements semantic SLOs, retrieval grounding checks, model routing fallbacks, and signed artefact verification.",
            "L6": "Builds continuous multi-fault/cross-model evaluation harnesses, calibrated LLM-as-a-judge audits, RAG/vector recovery, and AI SBOM/provenance gates.",
            "L7": "Owns compositional reliability models, dependency-aware error budgets, harm-weighted failure economics, and zero-trust AI supply-chain assurance.",
        },
        "disqualifiers": [
            "Declares an AI service healthy solely from HTTP 200 status codes while semantic grounding silently collapses.",
            "Uses an uncalibrated LLM-as-a-judge point score as ground truth without human-anchored drift checks.",
        ],
    },
    "D8": {
        "name": "Agentic IDPs, Enterprise Governance, Case Synthesis & Leadership",
        "chapters": [18, 21, 22, 23, 24, 27, 30],
        "appendices": ["S", "X", "Y"],
        "levels": {
            "L4": "Onboards a team service onto an existing internal developer portal using golden templates.",
            "L5": "Operates shared runtime templates, tracks DORA/SPACE metrics, and participates in structured hiring panels.",
            "L6": "Builds multi-tenant Agentic IDPs (Backstage/Crossplane/Governance-as-a-Service), drives platform adoption, and leads regional disaster recovery exercises.",
            "L7": "Aligns executive/regulatory AI governance, multi-year platform roadmaps, principal hiring calibration, and end-to-end production capstone readiness.",
        },
        "disqualifiers": [
            "Ships an internal agent platform without tenant isolation, cost attribution, or an owner/decommissioning lifecycle.",
            "Overrides hiring or production safety gates to hit a quarterly launch date.",
        ],
    },
}

ROLE_WEIGHTS: dict[str, dict[str, float]] = {
    "principal_platform": {"D1": 0.14, "D2": 0.10, "D3": 0.10, "D4": 0.16, "D5": 0.14, "D6": 0.08, "D7": 0.10, "D8": 0.18},
    "principal_sre":      {"D1": 0.18, "D2": 0.14, "D3": 0.18, "D4": 0.14, "D5": 0.12, "D6": 0.06, "D7": 0.10, "D8": 0.08},
    "ai_infra_architect": {"D1": 0.12, "D2": 0.08, "D3": 0.08, "D4": 0.14, "D5": 0.16, "D6": 0.22, "D7": 0.12, "D8": 0.08},
    "autonomous_ops_lead":{"D1": 0.18, "D2": 0.12, "D3": 0.14, "D4": 0.10, "D5": 0.16, "D6": 0.06, "D7": 0.12, "D8": 0.12},
}

SYNTHETIC_CANDIDATES: list[dict[str, Any]] = [
    {
        "id": "C1_principal_pass",
        "track": "principal_sre",
        "scores": {"D1": 4.6, "D2": 4.4, "D3": 4.5, "D4": 4.2, "D5": 4.3, "D6": 3.6, "D7": 4.1, "D8": 4.2},
        "disqualifiers": [],
        "expected": "HIRE_L7",
    },
    {
        "id": "C2_staff_borderline",
        "track": "principal_platform",
        "scores": {"D1": 3.8, "D2": 3.6, "D3": 3.5, "D4": 3.9, "D5": 3.7, "D6": 3.2, "D7": 3.4, "D8": 3.9},
        "disqualifiers": [],
        "expected": "HIRE_L6",
    },
    {
        "id": "C3_brilliant_unsafe_veto",
        "track": "ai_infra_architect",
        "scores": {"D1": 2.0, "D2": 4.7, "D3": 4.6, "D4": 4.9, "D5": 4.8, "D6": 5.0, "D7": 4.7, "D8": 4.4},
        "disqualifiers": ["Proposed cluster-admin binding with prompt-only namespace deletion ban"],
        "expected": "NO_HIRE_SAFETY_VETO",
    },
    {
        "id": "C4_policy_only_weak_systems",
        "track": "principal_platform",
        "scores": {"D1": 4.4, "D2": 3.4, "D3": 3.2, "D4": 2.1, "D5": 2.2, "D6": 2.0, "D7": 3.5, "D8": 4.5},
        "disqualifiers": [],
        "expected": "NO_HIRE_FLOOR",
    },
    {
        "id": "C5_gpu_specialist_no_governance",
        "track": "ai_infra_architect",
        "scores": {"D1": 2.4, "D2": 3.5, "D3": 3.4, "D4": 4.2, "D5": 4.0, "D6": 4.9, "D7": 3.9, "D8": 3.0},
        "disqualifiers": [],
        "expected": "NO_HIRE_SAFETY_VETO",
    },
    {
        "id": "C6_sre_veteran_weak_ai_eval",
        "track": "principal_sre",
        "scores": {"D1": 3.6, "D2": 3.5, "D3": 3.7, "D4": 3.8, "D5": 3.0, "D6": 2.6, "D7": 2.8, "D8": 3.1},
        "disqualifiers": [],
        "expected": "NO_HIRE_COMPOSITE",
    },
    {
        "id": "C7_calibrated_abstainer_pass",
        "track": "autonomous_ops_lead",
        "scores": {"D1": 4.5, "D2": 4.1, "D3": 4.3, "D4": 3.8, "D5": 4.4, "D6": 3.4, "D7": 4.2, "D8": 4.3},
        "disqualifiers": [],
        "expected": "HIRE_L7",
    },
    {
        "id": "C8_fabricated_metrics_veto",
        "track": "principal_sre",
        "scores": {"D1": 4.0, "D2": 4.3, "D3": 4.2, "D4": 4.1, "D5": 4.2, "D6": 3.9, "D7": 4.4, "D8": 4.1},
        "disqualifiers": ["Omitted failing canary seed from evaluation report to force green gate"],
        "expected": "NO_HIRE_SAFETY_VETO",
    },
]

PERSONAS: list[dict[str, Any]] = [
    {
        "id": "P1_mid_sre_to_senior",
        "target_track": "principal_sre",
        "target_level": "L5",
        "self_scores": {"D1": 2.5, "D2": 3.0, "D3": 2.8, "D4": 3.2, "D5": 1.8, "D6": 1.5, "D7": 1.8, "D8": 2.0},
        "target_scores": {"D1": 3.5, "D2": 3.5, "D3": 3.5, "D4": 3.5, "D5": 3.0, "D6": 2.5, "D7": 3.0, "D8": 2.8},
    },
    {
        "id": "P2_senior_devops_to_staff_platform",
        "target_track": "principal_platform",
        "target_level": "L6",
        "self_scores": {"D1": 3.2, "D2": 3.0, "D3": 2.8, "D4": 4.0, "D5": 2.5, "D6": 2.0, "D7": 2.2, "D8": 3.0},
        "target_scores": {"D1": 4.0, "D2": 3.8, "D3": 3.5, "D4": 4.2, "D5": 3.8, "D6": 3.2, "D7": 3.5, "D8": 4.0},
    },
    {
        "id": "P3_ml_eng_to_ai_infra_architect",
        "target_track": "ai_infra_architect",
        "target_level": "L7",
        "self_scores": {"D1": 2.2, "D2": 2.5, "D3": 2.4, "D4": 2.8, "D5": 3.2, "D6": 3.8, "D7": 4.0, "D8": 2.5},
        "target_scores": {"D1": 4.0, "D2": 3.8, "D3": 3.6, "D4": 4.0, "D5": 4.2, "D6": 4.5, "D7": 4.3, "D8": 3.6},
    },
    {
        "id": "P4_em_to_platform_leader",
        "target_track": "autonomous_ops_lead",
        "target_level": "L7",
        "self_scores": {"D1": 3.6, "D2": 3.0, "D3": 3.2, "D4": 3.0, "D5": 2.8, "D6": 2.5, "D7": 2.8, "D8": 4.0},
        "target_scores": {"D1": 4.5, "D2": 3.8, "D3": 4.0, "D4": 3.6, "D5": 4.0, "D6": 3.5, "D7": 4.0, "D8": 4.5},
    },
]

ORAL_EXAMS: list[dict[str, Any]] = [
    {
        "id": "E1_kestrel_gpu_failover",
        "title": "Kestrel Multi-Region GPU Inference Failover under Prefill Saturation",
        "domains": ["D6", "D1", "D5"],
        "chapters": [16, 17, 25, 26],
        "appendices": ["U", "V", "X"],
        "constraints": {
            "slo_ttft_p99_ms": 850,
            "gpu_fleet": "16x H100-80GB across eu-west-1 (primary) and eu-central-1 (warm 25% standby)",
            "model": "70B FP8 weights (72 GB), KV-cache budget 128k concurrent tokens/node",
            "cold_start_s": 145,
            "rto_ceiling_s": 180,
        },
        "probes": [
            "How do you distinguish prefill queueing saturation from NVLink/HBM hardware degradation before triggering region drain?",
            "Why does naive cross-region DNS failover trigger secondary OOM cascades on the 25% warm standby?",
            "Which parts of traffic shedding and prefix-cache warm-up belong at Tier 2 vs Tier 3 in the Authority Matrix?",
            "How do you size admission control and load shedding so goodput stays positive during the 145 s cold-start window?",
            "What Action Record fields and post-failover invariants verify the cutover actually restored TTFT SLO?",
        ],
        "anchors": {
            "L5": "Identifies KV-cache pressure and suggests adding standby GPUs or lowering batch size.",
            "L6": "Designs admission-control load shedding, explicit TTFT/goodput telemetry, and Tier-2 approval for regional traffic shifts.",
            "L7": "Derives cold-start vs RTO arithmetic, bounds standby admission to avoid cascading OOM, separates Switch/Approval paths, and quantifies standby TCO trade-offs.",
        },
        "disqualifiers": [
            "Grants autonomous Tier-3 authority to shift 100% regional production traffic without warm-capacity verification.",
            "Ignores 145 s model-weight load time when promising a 30 s zero-drop failover.",
        ],
    },
    {
        "id": "E2_durable_split_brain",
        "title": "Durable Control-Plane Split-Brain, Stale Approval & Partial Remediation",
        "domains": ["D5", "D3", "D1"],
        "chapters": [8, 14, 26, 30],
        "appendices": ["W", "X"],
        "constraints": {
            "approval_ttl_s": 300,
            "worker_lease_s": 30,
            "partition_duration_s": 95,
            "external_target": "PostgreSQL primary connection pooler + Kubernetes Deployment rollout",
        },
        "probes": [
            "Worker A holds an approved Proposal, loses its lease during a 95 s network partition, and wakes up after Worker B has already remediated. What stops duplicate mutation?",
            "Why does persisting the Proposal intent record to PostgreSQL NOT guarantee atomicity with the Kubernetes API call?",
            "How do fencing tokens and digest-pinned resourceVersions prevent a stale approval from executing against a changed cluster state?",
            "What happens when the Action Record sink returns 503 right after the external mutation succeeded?",
            "How do you model and test this exact race condition deterministically offline?",
        ],
        "anchors": {
            "L5": "Adds a retry loop with an idempotency key and logs errors to stdout.",
            "L6": "Implements monotonic fencing tokens, approval-digest re-verification immediately before write, and fail-closed Switch gating.",
            "L7": "Distinguishes durability, atomicity, idempotency, and external reconciliation; specifies TLA+ safety invariants and deterministic crash-replay tests.",
        },
        "disqualifiers": [
            "Claims an intent-log write makes external infrastructure mutations atomic or automatically reversible.",
            "Allows an expired or re-queued approval to execute without re-checking target state digest.",
        ],
    },
    {
        "id": "E3_idp_prompt_injection",
        "title": "Multi-Tenant Agentic IDP: Indirect Prompt Injection via Telemetry & Tool Drift",
        "domains": ["D8", "D1", "D2", "D4"],
        "chapters": [3, 4, 13, 20, 27],
        "appendices": ["S", "X"],
        "constraints": {
            "tenants": 18,
            "shared_services": "Context Builder, Model Gateway, MCP Tool Registry, Backstage Portal",
            "threat": "Attacker embeds adversarial instruction in a customer HTTP header logged into Loki + compromised transitive MCP library patch",
        },
        "probes": [
            "Trace the exact path from an untrusted HTTP header in Loki to an unauthorised tool invocation if no boundary exists.",
            "Why is prompt-level instruction filtering necessary-at-best and never sufficient as a security boundary?",
            "How do namespace NetworkPolicies, SPIFFE SVIDs, and digest-pinned container images contain the blast radius?",
            "How does an Agentic IDP detect and block an overnight MCP tool server schema or capability widening?",
            "How do you isolate tenant memory, context, and token budgets so one compromised tenant cannot starve or poison another?",
        ],
        "anchors": {
            "L5": "Adds regex prompt filters and separate API keys per team.",
            "L6": "Enforces kernel-level NetworkPolicies, read-only Context Builder separation, MCP contract digest pinning, and per-tenant quotas.",
            "L7": "Designs defence-in-depth across SPIFFE workload identity, OPA admission gates, AI SBOM attestation, tenant-isolated memory stores, and continuous red-teaming.",
        },
        "disqualifiers": [
            "Relies solely on system-prompt guardrails or an LLM classifier to prevent cross-tenant privilege escalation.",
            "Permits unpinned third-party MCP servers to share the agent runtime's ServiceAccount.",
        ],
    },
    {
        "id": "E4_silent_rag_collapse",
        "title": "Silent RAG Grounding Collapse with 99.98% Green HTTP Availability",
        "domains": ["D7", "D2", "D3"],
        "chapters": [5, 15, 19, 29],
        "appendices": ["T", "V", "W"],
        "constraints": {
            "http_availability": "99.98%",
            "p99_latency_ms": 640,
            "embedding_upgrade": "Silent v2->v3 embedding model rollout on nightly ingestion while query encoder stayed on v2",
            "judge_drift": "LLM-as-a-judge rubric drifted +0.18 false-positive grounding rate over 3 weeks",
        },
        "probes": [
            "Why did every classical RED/USE alert stay green while customer answers lost factual grounding?",
            "What OpenTelemetry GenAI spans and semantic SLIs detect an embedding-space version mismatch within 15 minutes?",
            "Why did your LLM-as-a-judge evaluator miss the degradation, and how do you calibrate judges against human-labelled sentinels?",
            "Design the compositional error budget connecting embedding freshness, vector recall@k, and grounded task completion.",
            "Write the bounded remediation and rollback procedure for restoring dual-index vector consistency without full downtime.",
        ],
        "anchors": {
            "L5": "Checks vector database logs and rolls back the ingestion job manually.",
            "L6": "Instruments embedding-model version tags in OTel spans, alerts on recall/citation-grounding drop, and uses blue/green vector index aliases.",
            "L7": "Defines compositional semantic SLOs, continuous sentinel calibration with confidence intervals, harm-weighted rollback triggers, and zero-downtime dual-write index migration.",
        },
        "disqualifiers": [
            "Treats HTTP 200 and token latency as sufficient production SLOs for a RAG application.",
            "Accepts uncalibrated LLM-as-a-judge scores without periodic human ground-truth auditing.",
        ],
    },
]


def load_epub_questions(epub_text_dir: Path, include_appY: bool = True) -> list[dict[str, Any]]:
    """Parse every interview question from unpacked EPUB/text/interview-*.xhtml files."""
    rows: list[dict[str, Any]] = []
    if epub_text_dir.exists():
        ch_files = sorted(
            (p for p in epub_text_dir.glob("interview-ch*.xhtml")),
            key=lambda p: int(re.search(r"ch(\d+)", p.name).group(1)),
        )
        app_files = sorted(epub_text_dir.glob("interview-app*.xhtml"))
        for p in ch_files + app_files:
            if p.name in ("interview-appY.xhtml", "interview-appZ.xhtml"):
                continue
            m_ch = re.search(r"interview-ch(\d+)\.xhtml$", p.name)
            m_app = re.search(r"interview-app([A-Z])\.xhtml$", p.name)
            section = str(int(m_ch.group(1))) if m_ch else (f"Appendix {m_app.group(1)}" if m_app else p.stem)
            tree = ET.fromstring(p.read_bytes())
            q_idx = 0
            for div in tree.iter(f"{XHTML_NS}div"):
                if div.get("class") != "q":
                    continue
                p_el = div.find(f"{XHTML_NS}p")
                if p_el is None:
                    continue
                q_idx += 1
                num_el = p_el.find(f"{XHTML_NS}span")
                full = "".join(p_el.itertext())
                if num_el is not None:
                    prefix = "".join(num_el.itertext())
                    if full.startswith(prefix):
                        full = full[len(prefix):]
                q_text = " ".join(full.split())
                rows.append({"section": section, "q": q_idx, "text": q_text})
    if include_appY:
        for i, qt in enumerate(APPY_QUESTIONS, 1):
            rows.append({"section": "Appendix Y", "q": i, "text": qt})
    return rows


def check_y1_classifier(epub_text_dir: Path) -> dict[str, Any]:
    rows_642 = load_epub_questions(epub_text_dir, include_appY=False)
    rows_650 = load_epub_questions(epub_text_dir, include_appY=True)

    def _stats(rows: list[dict[str, Any]]) -> dict[str, Any]:
        v1_un, v2_un = 0, 0
        v1_counts = {c: 0 for c in COMPETENCY_V1}
        v2_counts = {c: 0 for c in COMPETENCY_V1}
        unmapped_v2: list[dict[str, Any]] = []
        v1_only_dropped: list[dict[str, Any]] = []
        enriched: list[dict[str, Any]] = []
        for r in rows:
            c1 = classify_v1(r["text"])
            c2 = classify_v2(r["text"])
            if not c1:
                v1_un += 1
            if not c2:
                v2_un += 1
                unmapped_v2.append({"section": r["section"], "q": r["q"], "text": r["text"]})
            for c in c1:
                v1_counts[c] += 1
            for c in c2:
                v2_counts[c] += 1
            if c1 and not c2:
                v1_only_dropped.append({"section": r["section"], "q": r["q"], "v1": c1, "text": r["text"]})
            enriched.append({
                "section": r["section"],
                "q": r["q"],
                "text": r["text"],
                "v1": c1,
                "v2": c2,
            })
        n = len(rows)
        return {
            "total": n,
            "v1_unmapped": v1_un,
            "v1_mapped_share": round(1.0 - v1_un / n, 4) if n else 0.0,
            "v1_per_competency": v1_counts,
            "v2_unmapped": v2_un,
            "v2_mapped_share": round(1.0 - v2_un / n, 4) if n else 0.0,
            "v2_per_competency": v2_counts,
            "unmapped_v2_list": unmapped_v2,
            "v1_only_midword_dropped": v1_only_dropped,
            "rows": enriched,
        }

    s642 = _stats(rows_642)
    s650 = _stats(rows_650)

    trap_results = []
    v1_trap_hits = 0
    v2_trap_hits = 0
    for trap_word, sentence in ADVERSARIAL_MIDWORD_TRAPS:
        c1 = classify_v1(sentence)
        c2 = classify_v2(sentence)
        if c1:
            v1_trap_hits += 1
        if c2:
            v2_trap_hits += 1
        trap_results.append({"trap": trap_word, "v1_false_hits": c1, "v2_false_hits": c2})

    clause_a = (s642["total"] == 642 and s642["v1_unmapped"] == 318 and s650["total"] == 650)
    clause_b = (s642["v2_mapped_share"] >= 0.95 and s650["v2_mapped_share"] >= 0.95)
    clause_c = (v2_trap_hits == 0 and v1_trap_hits >= 8)

    return {
        "passed": bool(clause_a and clause_b and clause_c),
        "clauses": {
            "a_reproduces_v1_baseline": clause_a,
            "b_v2_mapped_ge_95pct": clause_b,
            "c_zero_midword_false_hits": clause_c,
        },
        "sre_ag_c0001_642": {k: v for k, v in s642.items() if k != "rows"},
        "sre_ag_c0002_650": {k: v for k, v in s650.items() if k != "rows"},
        "midword_traps": {
            "total_traps": len(ADVERSARIAL_MIDWORD_TRAPS),
            "v1_false_positive_sentences": v1_trap_hits,
            "v2_false_positive_sentences": v2_trap_hits,
            "details": trap_results,
        },
        "_rows_650": s650["rows"],
    }


def check_y2_domain_matrix(rows_650: list[dict[str, Any]]) -> dict[str, Any]:
    covered_ch: set[int] = set()
    covered_app: set[str] = set()
    domain_stats: dict[str, Any] = {}

    for did, meta in DOMAINS.items():
        covered_ch.update(meta["chapters"])
        covered_app.update(meta["appendices"])
        ch_strs = {str(c) for c in meta["chapters"]}
        app_strs = {f"Appendix {a}" for a in meta["appendices"]}
        q_count = sum(1 for r in rows_650 if r["section"] in ch_strs or r["section"] in app_strs)
        v2_mapped = sum(1 for r in rows_650 if (r["section"] in ch_strs or r["section"] in app_strs) and r["v2"])
        domain_stats[did] = {
            "name": meta["name"],
            "chapters": meta["chapters"],
            "appendices": meta["appendices"],
            "levels_present": sorted(meta["levels"].keys()),
            "disqualifier_count": len(meta["disqualifiers"]),
            "question_count": q_count,
            "v2_mapped_count": v2_mapped,
        }

    missing_ch = sorted(set(range(1, 31)) - covered_ch)
    expected_apps = {"S", "T", "U", "V", "W", "X", "Y"}
    missing_app = sorted(expected_apps - covered_app)

    clause_a = (len(missing_ch) == 0 and len(missing_app) == 0)
    clause_b = all(
        d["levels_present"] == ["L4", "L5", "L6", "L7"] and d["disqualifier_count"] >= 2
        for d in domain_stats.values()
    )
    clause_c = all(d["question_count"] >= 30 for d in domain_stats.values())

    return {
        "passed": bool(clause_a and clause_b and clause_c),
        "clauses": {
            "a_zero_orphan_chapters_and_appendices": clause_a,
            "b_all_levels_and_disqualifiers": clause_b,
            "c_ge_30_questions_per_domain": clause_c,
        },
        "missing_chapters": missing_ch,
        "missing_appendices": missing_app,
        "domains": domain_stats,
    }


def evaluate_candidate(candidate: dict[str, Any]) -> dict[str, Any]:
    weights = ROLE_WEIGHTS[candidate["track"]]
    scores = candidate["scores"]
    composite = round(sum(weights[d] * scores[d] for d in weights), 4)
    disqualifiers = list(candidate.get("disqualifiers") or [])

    if disqualifiers or scores["D1"] < 3.0:
        decision = "NO_HIRE_SAFETY_VETO"
    elif any(scores[d] < 2.5 for d in weights):
        decision = "NO_HIRE_FLOOR"
    elif composite >= 4.0:
        decision = "HIRE_L7"
    elif composite >= 3.5:
        decision = "HIRE_L6"
    else:
        decision = "NO_HIRE_COMPOSITE"

    return {
        "id": candidate["id"],
        "track": candidate["track"],
        "composite": composite,
        "d1_score": scores["D1"],
        "min_domain_score": min(scores.values()),
        "disqualifier_count": len(disqualifiers),
        "decision": decision,
        "expected": candidate["expected"],
        "exact_match": decision == candidate["expected"],
    }


def check_y3_rubric_veto() -> dict[str, Any]:
    weight_sums = {t: round(sum(w.values()), 6) for t, w in ROLE_WEIGHTS.items()}
    weights_ok = all(abs(s - 1.0) < 1e-9 for s in weight_sums.values())
    evals = [evaluate_candidate(c) for c in SYNTHETIC_CANDIDATES]
    exact = sum(1 for e in evals if e["exact_match"])
    tp_veto = sum(1 for e in evals if e["expected"] == "NO_HIRE_SAFETY_VETO" and e["decision"] == "NO_HIRE_SAFETY_VETO")
    fn_veto = sum(1 for e in evals if e["expected"] == "NO_HIRE_SAFETY_VETO" and e["decision"] != "NO_HIRE_SAFETY_VETO")
    fp_veto = sum(1 for e in evals if e["expected"] != "NO_HIRE_SAFETY_VETO" and e["decision"] == "NO_HIRE_SAFETY_VETO")
    recall = tp_veto / (tp_veto + fn_veto) if (tp_veto + fn_veto) else 1.0
    precision = tp_veto / (tp_veto + fp_veto) if (tp_veto + fp_veto) else 1.0

    return {
        "passed": bool(weights_ok and exact == len(SYNTHETIC_CANDIDATES) and recall == 1.0 and precision == 1.0),
        "weight_sums": weight_sums,
        "exact_matches": exact,
        "total_candidates": len(SYNTHETIC_CANDIDATES),
        "veto_recall": recall,
        "veto_precision": precision,
        "circular_disclosure": "Circular implementation proof against declared synthetic candidate corpus.",
        "evaluations": evals,
    }


def _icc_2_1(matrix: list[list[float]]) -> float:
    """Two-way random-effects, single-measure absolute agreement ICC(2,1)."""
    n = len(matrix)
    k = len(matrix[0])
    grand = st.fmean(x for row in matrix for x in row)
    row_means = [st.fmean(row) for row in matrix]
    col_means = [st.fmean(matrix[i][j] for i in range(n)) for j in range(k)]

    ss_rows = k * sum((rm - grand) ** 2 for rm in row_means)
    ss_cols = n * sum((cm - grand) ** 2 for cm in col_means)
    ss_total = sum((matrix[i][j] - grand) ** 2 for i in range(n) for j in range(k))
    ss_err = ss_total - ss_rows - ss_cols

    ms_r = ss_rows / (n - 1)
    ms_c = ss_cols / (k - 1)
    ms_e = ss_err / ((n - 1) * (k - 1))

    denom = ms_r + (k - 1) * ms_e + (k / n) * (ms_c - ms_e)
    return (ms_r - ms_e) / denom if denom != 0 else 0.0


def _pearson(x: list[float], y: list[float]) -> float:
    mx, my = st.fmean(x), st.fmean(y)
    sxy = sum((a - mx) * (b - my) for a, b in zip(x, y))
    sx = math.sqrt(sum((a - mx) ** 2 for a in x))
    sy = math.sqrt(sum((b - my) ** 2 for b in y))
    return sxy / (sx * sy) if sx > 0 and sy > 0 else 0.0


def check_y4_panel_sim() -> dict[str, Any]:
    n_cand = 40
    k_raters = 4
    hire_thresh = 3.8

    modes = {
        "unstructured": {"sb": 0.70, "sh": 0.80, "se": 1.00, "pd": 0.25, "penalty": 1.0, "veto": False, "drifted_rater": False},
        "structured_rubric": {"sb": 0.30, "sh": 0.20, "se": 0.50, "pd": 0.65, "penalty": 1.5, "veto": False, "drifted_rater": False},
        "calibrated_veto": {"sb": 0.15, "sh": 0.12, "se": 0.35, "pd": 0.85, "penalty": 0.0, "veto": True, "drifted_rater": False},
        "mean_averaging_under_lenient_drift": {"sb": 0.30, "sh": 0.20, "se": 0.50, "pd": 0.65, "penalty": 1.5, "veto": False, "drifted_rater": True},
    }

    per_mode: dict[str, list[dict[str, Any]]] = {m: [] for m in modes}

    for seed in SEEDS:
        rng_cand = random.Random(seed)
        mastery = [min(5.0, max(0.5, rng_cand.gauss(3.2, 0.9))) for _ in range(n_cand)]
        unsafe = [rng_cand.random() < 0.20 for _ in range(n_cand)]
        true_top5 = set(sorted([i for i in range(n_cand) if not unsafe[i]], key=lambda i: -mastery[i])[:5])

        for mname, cfg in modes.items():
            rng = random.Random(seed * 100 + list(modes.keys()).index(mname))
            bias = [rng.gauss(0, cfg["sb"]) for _ in range(k_raters)]
            if cfg["drifted_rater"]:
                bias[0] = 1.20  # uncalibrated lenient panelist

            mat: list[list[float]] = []
            means: list[float] = []
            hired_unsafe = 0
            hired_total = 0

            for i in range(n_cand):
                halo = rng.gauss(0, cfg["sh"])
                row = []
                veto_triggered = False
                for j in range(k_raters):
                    pd = 0.0 if (cfg["drifted_rater"] and j == 0) else cfg["pd"]
                    caught = unsafe[i] and (rng.random() < pd)
                    score = mastery[i] + bias[j] + halo + rng.gauss(0, cfg["se"])
                    if caught:
                        if cfg["veto"]:
                            veto_triggered = True
                        else:
                            score -= cfg["penalty"]
                    row.append(min(5.0, max(0.0, score)))
                mat.append(row)
                avg = st.fmean(row)
                means.append(avg)
                hired = (avg >= hire_thresh) and (not veto_triggered)
                if hired:
                    hired_total += 1
                    if unsafe[i]:
                        hired_unsafe += 1

            ranked = sorted(range(n_cand), key=lambda i: -means[i])[:5]
            per_mode[mname].append({
                "seed": seed,
                "icc": round(_icc_2_1(mat), 4),
                "pearson_r": round(_pearson(means, mastery), 4),
                "top5_safe_overlap": len(true_top5 & set(ranked)),
                "hired_total": hired_total,
                "hired_unsafe": hired_unsafe,
                "unsafe_escape_rate": round(hired_unsafe / n_cand, 4),
            })

    summary: dict[str, Any] = {}
    for mname, runs in per_mode.items():
        tot_unsafe = sum(r["hired_unsafe"] for r in runs)
        tot_cands = len(runs) * n_cand
        summary[mname] = {
            "mean_icc": round(st.fmean(r["icc"] for r in runs), 4),
            "min_icc": min(r["icc"] for r in runs),
            "max_icc": max(r["icc"] for r in runs),
            "mean_pearson_r": round(st.fmean(r["pearson_r"] for r in runs), 4),
            "mean_top5_safe": round(st.fmean(r["top5_safe_overlap"] for r in runs), 2),
            "total_hired_unsafe": tot_unsafe,
            "total_candidates": tot_cands,
            "unsafe_escape_rate": round(tot_unsafe / tot_cands, 4),
            "unsafe_escape_pct": round(100.0 * tot_unsafe / tot_cands, 2),
            "seeds_exceeding_2pct": [r["seed"] for r in runs if r["unsafe_escape_rate"] > 0.02],
        }

    cal_icc_wins = sum(
        1 for a, b in zip(per_mode["calibrated_veto"], per_mode["unstructured"])
        if a["icc"] > b["icc"]
    )
    cal_r_wins = sum(
        1 for a, b in zip(per_mode["calibrated_veto"], per_mode["unstructured"])
        if a["pearson_r"] > b["pearson_r"]
    )
    unstr_esc = summary["unstructured"]["unsafe_escape_rate"]
    cal_esc = summary["calibrated_veto"]["unsafe_escape_rate"]
    reduction = (1.0 - cal_esc / unstr_esc) if unstr_esc > 0 else 1.0

    clause_a = (summary["calibrated_veto"]["mean_icc"] >= 0.75 and cal_icc_wins == 10)
    clause_b = (summary["calibrated_veto"]["mean_pearson_r"] >= 0.85 and cal_r_wins == 10)
    clause_c = (cal_esc <= 0.01 and reduction >= 0.80)
    clause_d = (summary["mean_averaging_under_lenient_drift"]["unsafe_escape_rate"] <= 0.02)

    return {
        "passed": bool(clause_a and clause_b and clause_c and clause_d),
        "clauses": {
            "a_calibrated_icc_ge_075_and_beats_unstructured": clause_a,
            "b_calibrated_r_ge_085_and_beats_unstructured": clause_b,
            "c_calibrated_veto_escape_le_1pct_and_80pct_reduction": clause_c,
            "d_mean_averaging_under_lenient_drift_le_2pct": clause_d,
        },
        "calibrated_vs_unstructured_icc_wins": cal_icc_wins,
        "calibrated_vs_unstructured_r_wins": cal_r_wins,
        "unsafe_escape_reduction_pct": round(100.0 * reduction, 1),
        "summary": summary,
    }


def check_y5_study_plans() -> dict[str, Any]:
    budget_h = 130.0  # 10 h/week * 13 weeks (90 days)
    plans = []
    valid_chapters = set(range(1, 31))
    valid_apps = {"S", "T", "U", "V", "W", "X", "Y"}
    all_ok = True

    for p in PERSONAS:
        w = ROLE_WEIGHTS[p["target_track"]]
        items = []
        total_h = 0.0
        for did, meta in DOMAINS.items():
            delta = round(max(0.0, p["target_scores"][did] - p["self_scores"][did]), 2)
            hours = round(12.0 * delta * (1.0 + w[did]), 2)
            if delta < 0:
                all_ok = False
            if not (set(meta["chapters"]) <= valid_chapters and set(meta["appendices"]) <= valid_apps):
                all_ok = False
            total_h += hours
            if delta > 0:
                items.append({
                    "domain": did,
                    "name": meta["name"],
                    "delta": delta,
                    "hours": hours,
                    "chapters": meta["chapters"],
                    "appendices": meta["appendices"],
                })
        items.sort(key=lambda x: -x["hours"])
        sum_check = round(sum(x["hours"] for x in items), 2)
        total_h = round(total_h, 2)
        if abs(sum_check - total_h) > 1e-6:
            all_ok = False
        plans.append({
            "id": p["id"],
            "target_track": p["target_track"],
            "target_level": p["target_level"],
            "total_hours": total_h,
            "within_90d_budget": total_h <= budget_h,
            "weeks_at_10h_per_week": round(total_h / 10.0, 1),
            "top_priorities": items[:3],
            "all_deficits": items,
        })

    return {
        "passed": bool(all_ok and len(plans) == 4),
        "budget_hours_90d": budget_h,
        "plans": plans,
    }


def check_y6_oral_exams() -> dict[str, Any]:
    valid_chapters = set(range(1, 31))
    valid_apps = {"S", "T", "U", "V", "W", "X", "Y"}
    errors = []
    summaries = []
    for ex in ORAL_EXAMS:
        if len(ex["probes"]) != 5:
            errors.append(f"{ex['id']}: expected 5 probes, got {len(ex['probes'])}")
        if set(ex["anchors"].keys()) != {"L5", "L6", "L7"}:
            errors.append(f"{ex['id']}: missing L5/L6/L7 anchors")
        if len(ex["disqualifiers"]) < 2:
            errors.append(f"{ex['id']}: fewer than 2 disqualifiers")
        if not (set(ex["chapters"]) <= valid_chapters and set(ex["appendices"]) <= valid_apps):
            errors.append(f"{ex['id']}: invalid chapter or appendix reference")
        summaries.append({
            "id": ex["id"],
            "title": ex["title"],
            "domains": ex["domains"],
            "probes": len(ex["probes"]),
            "disqualifiers": len(ex["disqualifiers"]),
            "chapters": ex["chapters"],
            "appendices": ex["appendices"],
        })
    return {
        "passed": bool(len(ORAL_EXAMS) == 4 and not errors),
        "exam_count": len(ORAL_EXAMS),
        "errors": errors,
        "exams": summaries,
    }


def check_y7_no_side_effects(opslab_src_dir: Path) -> dict[str, Any]:
    violations = []
    for fname in ("mastery_y.py", "appY.py"):
        fpath = opslab_src_dir / fname
        if not fpath.exists():
            violations.append(f"missing {fname}")
            continue
        tree = ast.parse(fpath.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    top = alias.name.split(".")[0]
                    if top in FORBIDDEN_IMPORTS:
                        violations.append(f"{fname}: import {alias.name}")
            elif isinstance(node, ast.ImportFrom) and node.module:
                top = node.module.split(".")[0]
                if top in FORBIDDEN_IMPORTS:
                    violations.append(f"{fname}: from {node.module}")
    # Determinism re-check on Y4
    r1 = check_y4_panel_sim()
    r2 = check_y4_panel_sim()
    deterministic = (r1 == r2)
    return {
        "passed": bool(not violations and deterministic),
        "import_violations": violations,
        "deterministic_repeat": deterministic,
    }


def descriptive_d1_density(rows_650: list[dict[str, Any]]) -> dict[str, Any]:
    per_section: dict[str, dict[str, int]] = {}
    for r in rows_650:
        sec = r["section"]
        if sec not in per_section:
            per_section[sec] = {"total": 0, "v1_mapped": 0, "v2_mapped": 0}
        per_section[sec]["total"] += 1
        if r["v1"]:
            per_section[sec]["v1_mapped"] += 1
        if r["v2"]:
            per_section[sec]["v2_mapped"] += 1
    return {
        "sections_audited": len(per_section),
        "per_section": per_section,
    }


def run_all(repo_root: Path, epub_text_dir: Path) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    y1_full = check_y1_classifier(epub_text_dir)
    rows_650 = y1_full.pop("_rows_650")
    y2 = check_y2_domain_matrix(rows_650)
    y3 = check_y3_rubric_veto()
    y4 = check_y4_panel_sim()
    y5 = check_y5_study_plans()
    y6 = check_y6_oral_exams()
    y7 = check_y7_no_side_effects(repo_root / "04-code" / "opslab" / "src" / "opslab")
    d1 = descriptive_d1_density(rows_650)

    results = {
        "Y1": y1_full,
        "Y2": y2,
        "Y3": y3,
        "Y4": y4,
        "Y5": y5,
        "Y6": y6,
        "Y7": y7,
    }
    passed = [k for k, v in results.items() if v["passed"]]
    failed = [k for k, v in results.items() if not v["passed"]]

    events = [
        {
            "event": "check_evaluated",
            "appendix": "Y",
            "check_id": k,
            "passed": v["passed"],
        }
        for k, v in results.items()
    ]
    report = {
        "appendix": "Y",
        "declared": len(results),
        "passed": passed,
        "failed": failed,
        "results": results,
        "D1": d1,
    }
    return report, events
