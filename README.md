# AI for Platform Engineers and SREs: Observable Proposals and Bounded Remediation

**Author:** Rajesh Ranjan Mahapatra  
**Companion Code & Reference Platform Repository (`opslab`)**

This public repository contains the complete chapter-wise code, declared-before-code specifications (`DECLARED.md`), deterministic test suites, Action Record ledgers, Kubernetes/Helm/Docker Compose deployment manifests, and verification harnesses accompanying **AI for Platform Engineers and SREs: Observable Proposals and Bounded Remediation**.

## Quick Start (Offline CPU Environment)

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.lock.txt
cd opslab
PYTHONPATH=src pytest -q
```

## Repository Structure

- [`opslab/`](opslab/) — Core Python package (`src/opslab/`), Authority Matrix & never-list configs (`config/`), and unit/integration tests (`tests/`).
- [`ch01/`](ch01/) – [`ch30/`](ch30/) — Chapter-wise laboratory fixtures, declared specifications, scripts, and JSON reports for all 30 chapters.
- [`appS/`](appS/) – [`appZ/`](appZ/) — Operational appendices (readiness checklist, PromQL/LogQL/TraceQL cookbook, GPU economics calculator, fault-injection playbook, reliability patterns, deployment pre-flight gate, principal competency rubric, research evidence register).
- [`reference-platform/`](reference-platform/) — Tier 1 local Docker Compose stack and Tier 2 hardened 5-namespace Kubernetes/Helm/Observability deployment manifests.

## Chapter-Wise Index (Chapters 1–30)

| Chapter | Topic | Folder |
|---|---|---|
| Chapter 1 | [Service outcomes and authority tiers](ch01/) | `opslab` + [`ch01/`](ch01/) |
| Chapter 2 | [Baseline reliability and replayable evidence](ch02/) | `opslab` + [`ch02/`](ch02/) |
| Chapter 3 | [Threat modelling and action contracts](ch03/) | `opslab` + [`ch03/`](ch03/) |
| Chapter 4 | [Telemetry context and service topology](ch04/) | `opslab` + [`ch04/`](ch04/) |
| Chapter 5 | [Executable runbooks and incident memory](ch05/) | `opslab` + [`ch05/`](ch05/) |
| Chapter 6 | [Change context and data-quality failures](ch06/) | `opslab` + [`ch06/`](ch06/) |
| Chapter 7 | [Triage and hypothesis-led investigation](ch07/) | `opslab` + [`ch07/`](ch07/) |
| Chapter 8 | [Approved mitigation and bounded remediation](ch08/) | `opslab` + [`ch08/`](ch08/) |
| Chapter 9 | [Incident communications and learning](ch09/) | `opslab` + [`ch09/`](ch09/) |
| Chapter 10 | [Infrastructure review and generation](ch10/) | `opslab` + [`ch10/`](ch10/) |
| Chapter 11 | [GitOps, pipelines and Kubernetes boundaries](ch11/) | `opslab` + [`ch11/`](ch11/) |
| Chapter 12 | [Cloud identity and configuration drift](ch12/) | `opslab` + [`ch12/`](ch12/) |
| Chapter 13 | [Remediation runtimes and tool services](ch13/) | `opslab` + [`ch13/`](ch13/) |
| Chapter 14 | [Agent loops and coordination](ch14/) | `opslab` + [`ch14/`](ch14/) |
| Chapter 15 | [Fault-injection evaluation and staged release](ch15/) | `opslab` + [`ch15/`](ch15/) |
| Chapter 16 | [Capacity and cost recommendations](ch16/) | `opslab` + [`ch16/`](ch16/) |
| Chapter 17 | [Agent unit cost and service error budgets](ch17/) | `opslab` + [`ch17/`](ch17/) |
| Chapter 18 | [Team roles and supplier bake-offs](ch18/) | `opslab` + [`ch18/`](ch18/) |
| Chapter 19 | [Agent SLOs and failure taxonomy](ch19/) | `opslab` + [`ch19/`](ch19/) |
| Chapter 20 | [Provider change and supply-chain defence](ch20/) | `opslab` + [`ch20/`](ch20/) |
| Chapter 21 | [Resilience duties and on-call competence](ch21/) | `opslab` + [`ch21/`](ch21/) |
| Chapter 22 | [Read-only launch and approved fixes](ch22/) | `opslab` + [`ch22/`](ch22/) |
| Chapter 23 | [Autonomy incidents and operating review](ch23/) | `opslab` + [`ch23/`](ch23/) |
| Chapter 24 | [Interviews and technical refresh](ch24/) | `opslab` + [`ch24/`](ch24/) |
| Chapter 25 | [Operating LLM inference and GPU infrastructure](ch25/) | `opslab` + [`ch25/`](ch25/) |
| Chapter 26 | [Durable execution and distributed agent control planes](ch26/) | `opslab` + [`ch26/`](ch26/) |
| Chapter 27 | [Agentic internal developer platforms](ch27/) | `opslab` + [`ch27/`](ch27/) |
| Chapter 28 | [AI for networks, databases and stateful systems](ch28/) | `opslab` + [`ch28/`](ch28/) |
| Chapter 29 | [Reliability engineering for AI applications](ch29/) | `opslab` + [`ch29/`](ch29/) |
| Chapter 30 | [Building and operating a production AI SRE platform](ch30/) | `opslab` + [`ch30/`](ch30/) |

## Operational Appendices (Appendices S–Z)

| Appendix | Topic | Runner |
|---|---|---|
| Appendix S | [Operational-readiness checklist](appS/) | `python3 -m opslab.appS` |
| Appendix T | [PromQL, LogQL and trace cookbook](appT/) | `python3 -m opslab.appT` |
| Appendix U | [GPU capacity and inference economics calculator](appU/) | `python3 -m opslab.appU` |
| Appendix V | [Fault-injection catalogue and game-day playbook](appV/) | `python3 -m opslab.appV` |
| Appendix W | [Reliability patterns and anti-patterns](appW/) | `python3 -m opslab.appW` |
| Appendix X | [Reference implementation deployment guide](appX/) | `python3 -m opslab.appX` |
| Appendix Y | [Principal-level competency and mastery assessment](appY/) | `python3 -m opslab.appY` |
| Appendix Z | [Research evidence and reproducibility register](appZ/) | `python3 -m opslab.appZ` |

## Evidence Honesty & Kept-Failing Checks

Every experimental check follows a declared-before-code protocol (`DECLARED.md` hashed prior to code execution). Eight checks across Chapters 25–30 and Appendices V–Y are intentionally preserved as **kept failing** to demonstrate real physical, statistical, and governance failure boundaries (see [`appZ/`](appZ/)).

## Licence

Code and manifests in this repository are released under the [MIT License](LICENSE).
