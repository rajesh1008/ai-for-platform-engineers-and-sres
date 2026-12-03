"""Appendix W: reliability patterns and anti-patterns.

Declared in 04-code/appW/DECLARED.md before this file existed. Contents:
  * the pattern catalogue (PATTERNS) and the anti-pattern catalogue (ANTIPATTERNS), proposed practitioner synthesis;
  * W2: a retry-storm world reproducing Bronson et al. (HotOS '21) Section 2.1 (simulated);
  * W3: shuffle-sharding arithmetic and simulation; W4: availability composition (calculated and Monte Carlo);
  * W5: a schema guard for Appendix C's checker and three new configuration checks, AP8 to AP10;
  * W6: behavioural detectors BA1 to BA6 over Action Records, with adapters for the record shapes the book's labs write;
  * D1 and D2: the eight troubleshooting tables and the never-lists, read across (descriptive).
CPU only, standard library plus PyYAML; no network, no subprocess, no real infrastructure.
"""
from __future__ import annotations

import json
import math
import random
from collections import Counter, defaultdict, deque
from dataclasses import dataclass, field
from math import comb
from pathlib import Path

import yaml

MECHANISMS = {"Authority Matrix", "Proposal", "Action Record", "Bound", "Switch", "Service Graph", "Context Builder",
              "Approval Desk", "never-list", "durable workflow", "none"}
FAMILIES = {"overload": "Overload, timeouts and retries", "isolation": "Isolation and blast radius",
            "change": "Change and release", "state": "State and side effects", "evidence": "Evidence and detection",
            "authority": "Authority and people"}


@dataclass(frozen=True)
class Pattern:
    pid: str
    name: str
    family: str
    problem: str
    solution: str
    mechanism: str
    evidence: str
    limits: str
    counters: tuple
    source: str


@dataclass(frozen=True)
class AntiPattern:
    aid: str
    name: str
    signal: str
    detect: tuple            # Appendix C codes (AP1-AP7), W codes (AP8-AP10, BA1-BA6) or () for "signal only"
    where: str               # where the book met it
    source: str


P = Pattern
PATTERNS = [
    # ---------------------------------------------------------------- overload, timeouts and retries
    P("P-01", "Deadline propagation and right-sized timeouts", "overload",
      "a caller has given up but the work it started carries on, or a lock wait has no limit",
      "set one deadline at the top of the request tree and pass the remainder down; every wait, including a lock wait, has a timeout shorter than its caller's",
      "Bound", "Ch28 Step C (lock_timeout); W2 C8", "a deadline does not make work cheaper; it only stops work nobody will use",
      ("AW-05", "AW-04"), "SRE book ch. 22 (deadline propagation)"),
    P("P-02", "Capped retries with exponential backoff and full jitter", "overload",
      "transient failures are worth retrying, but synchronised retries arrive as a wave",
      "retry a small, fixed number of times, wait exponentially longer each time and randomise the wait",
      "Bound", "W2 C4 (jitter alone did not recover)", "jitter spreads retries in time; it does not reduce how many there are (W2 C4)",
      ("AW-03", "AW-01"), "AWS Builders' Library, Timeouts, retries and backoff with jitter; AWS Architecture Blog (Brooker, 2015)"),
    P("P-03", "Retry budget or retry throttling", "overload",
      "retries sized per request multiply load exactly when the server is failing",
      "cap retries as a share of all requests (a per-client ratio) or with a token bucket that empties on failures",
      "Bound", "W2 C5, C6, C7", "a ratio is relative: 10% extra on a server at 93% utilisation is still overload (W2 C5)",
      ("AW-02", "AW-01"), "SRE book ch. 21 (10% per-client retry budget); gRPC proposal A6 (retry throttling); Envoy retry budgets"),
    P("P-04", "Retry at one layer only", "overload",
      "retries at every layer multiply: four attempts at three layers is 64 attempts on the bottom one",
      "decide which single layer retries, and have the others fail fast with a status that says do not retry",
      "Bound", "described (SRE book's 4^3 = 64 example, calculated)", "the layer that retries must see the end-to-end deadline",
      ("AW-01",), "SRE book ch. 22"),
    P("P-05", "Load shedding and admission control", "overload",
      "a server that accepts everything serves nothing well once it is overloaded",
      "reject early and cheaply when the predicted wait exceeds what callers will accept; keep goodput flat as offered load rises",
      "Bound", "W2 C9", "rejection is not free; at some offered load the cost of rejecting dominates (AWS)",
      ("AW-02", "AW-04"), "SRE book ch. 22; AWS Builders' Library, Using load shedding to avoid overload"),
    P("P-06", "Deadline-aware queueing", "overload",
      "a FIFO queue serves the oldest request first, which is the one most likely to have been abandoned",
      "drop queued work whose caller's deadline has passed (or serve LIFO, or use CoDel) before spending capacity on it",
      "Bound", "W2 C8", "needs the deadline to travel with the request (P-01)",
      ("AW-04",), "SRE book ch. 22 (LIFO, CoDel)"),
    P("P-07", "Graceful degradation", "overload",
      "under overload or a dependency failure the choice looks binary: full answer or error",
      "serve a cheaper answer from the same path (fewer results, a cached view, a smaller model) and say so",
      "Bound", "described", "a degraded mode that is never exercised is a fallback (AW-06); exercise it in game days (Appendix V)",
      ("AW-02", "AW-06"), "SRE book ch. 22 (graceful degradation)"),
    P("P-08", "Backpressure and paced batches", "overload",
      "a producer (a backfill, a fan-out) runs faster than the consumer downstream can absorb",
      "pace the producer on the consumer's signal (replica lag, queue depth) and pause above a Bound",
      "Bound", "Ch28 Step C (backfill pauses above the lag Bound)", "the pause threshold is itself a number to evidence",
      ("AW-42",), "Ch28"),
    P("P-09", "Circuit breaker with half-open probes", "overload",
      "callers keep calling a dependency that is failing, wasting their own resources and its recovery",
      "after a failure threshold, fail calls locally; after a timer, let a limited number of probe calls through before closing",
      "Bound", "described", "a breaker that switches from open to half-open too quickly flaps (Microsoft's pattern page)",
      ("AW-02", "AW-45"), "Fowler, CircuitBreaker (2014), after Nygard's Release It!; Microsoft Azure Architecture Center, Circuit Breaker pattern"),
    # ---------------------------------------------------------------- isolation and blast radius
    P("P-10", "Bulkheads per consumer, Bounds per team", "isolation",
      "one consumer or tenant exhausts a pool that every other consumer shares",
      "partition pools (connections, tokens, review time) per consumer, and count Bounds in the unit that is scarce",
      "Bound", "Ch27 Step B (per-team Bounds); Ch29 D3 (shared token budget)", "more partitions mean less statistical sharing; size them on evidence",
      ("AW-08",), "Microsoft Azure Architecture Center, Bulkhead pattern; Ch27; Ch29"),
    P("P-11", "Cells and shuffle sharding", "isolation",
      "ordinary sharding still lets one bad customer take out everyone on its shard",
      "give each customer a near-unique combination of workers so a poison customer fully affects almost nobody else",
      "Bound", "W3", "needs clients that retry on another worker of their shard; overlap is still partial for many",
      ("AW-08",), "AWS Builders' Library, Workload isolation using shuffle-sharding"),
    P("P-12", "A blast-radius Bound on every write", "isolation",
      "an agent's write is only as safe as the largest set of targets it can reach in one action",
      "every tier-4 line names a Bound with a counting unit (targets, teams, devices), enforced by the platform, never by the agent",
      "Bound", "Ch8; Appendix C AP1, AP2, AP3; V4", "a Bound proves the reach is limited, not that the action is right",
      ("AW-09", "AW-24"), "this book, Ch1 and Ch8"),
    P("P-13", "Static stability", "isolation",
      "recovery depends on the control plane (launching, scaling) at the moment it is most likely to be impaired",
      "pre-provision so that the data plane keeps working through the loss of a zone or the control plane",
      "none", "Appendix U stage 4 (spares carried, not launched)", "costs capacity every day for a bad day",
      ("AW-39",), "AWS Builders' Library, Static stability using Availability Zones"),
    P("P-14", "Spares in failure-domain units", "isolation",
      "spares sized in GPUs or hosts do not replace a lost tensor-parallel group or a lost cell",
      "size spares in replicas of the largest failure domain",
      "Bound", "Appendix U stage 4; V3", "a failure domain larger than the spare is a capacity plan that cannot hold",
      ("AW-26",), "Appendix U"),
    P("P-43", "Capacity on the measured knee, with a maximum age", "isolation",
      "a plan sized on a roofline, a benchmark or model fit queues at the first real peak",
      "size on the knee measured on replayed traffic; give the knee a maximum age and re-measure on change",
      "Context Builder", "Ch25 Step C; Appendix U stage 3", "the book's knee is simulated; a real one needs real hardware",
      ("AW-25", "AW-35"), "Ch25; Appendix U"),
    # ---------------------------------------------------------------- change and release
    P("P-15", "Canary-first waves with a halt rule", "change",
      "one change reaches every target before anything has watched it run",
      "change a stratified canary first, soak, then widen in waves; halt on post-deploy signals, not only on CI",
      "Bound", "Ch27 D2; Ch28 Step F; V6", "a halted wave still leaves the canary changed: compensation must be ready",
      ("AW-09",), "Ch27; Ch28; Appendix V"),
    P("P-16", "Expand and contract with one pivot, last", "change",
      "a plan with two steps it cannot undo has no safe point to stop",
      "make every step compensable except one pivot, run the pivot last, and only with a person's approval bound to the state",
      "durable workflow", "Ch26 Step C; Ch28 Steps A and B", "the soak before the pivot only sees the readers that ran during it",
      ("AW-10", "AW-41"), "Ch26; Ch28"),
    P("P-17", "Commit-confirmed changes", "change",
      "a change can cut the path you would use to undo it",
      "apply with a timer that reverts automatically unless a reachability probe confirms",
      "Bound", "Ch28 Step E", "a timer shorter than convergence reverts good changes",
      ("AW-44",), "Ch28"),
    P("P-18", "A tested one-step rollback as a pre-check", "change",
      "the rollback is untested, multi-step or slower than the fault",
      "make the rollback a single step that has been run recently in pre-production, and refuse to start without it",
      "Proposal", "Appendix V pre-check rollback_tested; V4", "a rollback that has been run is still not proof under load",
      ("AW-32",), "Appendix V; SRE book ch. 13 (untested rollback)"),
    P("P-19", "Evaluate before promoting, stratified", "change",
      "a model, prompt or artefact change is better on average and worse for one class of request",
      "gate promotions on stratified evaluations with intervals; treat a silent model or alias change as a change",
      "Proposal", "Ch29 B3, S1, D2; Ch30 F3", "evaluation sets age; the stratum you did not list is the one that breaks",
      ("AW-29", "AW-46"), "Ch15; Ch29; Ch30"),
    P("P-20", "Register every reader before the pivot", "change",
      "a reader nobody listed fails after the rename or the drop",
      "keep consumers in the Service Graph with owners and periods; the pivot's gate names any reader not attested",
      "Service Graph", "Ch28 Step B", "observation only covers the readers that ran during the soak",
      ("AW-41",), "Ch28"),
    # ---------------------------------------------------------------- state and side effects
    P("P-21", "An idempotency key derived from the intent", "state",
      "a retry or a resumed workflow applies the same write twice",
      "derive the key from the intent (workflow id and step, or the change digest), record it before the call, and have the target honour it",
      "durable workflow", "Ch26 B2; Ch29 E4", "the target's key retention must exceed the retry window (Table 26.5)",
      ("AW-12",), "Ch26; AWS Builders' Library, Making retries safe with idempotent APIs"),
    P("P-22", "Fencing tokens checked at the tool server", "state",
      "a holder whose lease expired, or an old primary, keeps writing",
      "carry a monotonically increasing epoch on every write and have the tool server refuse a stale one",
      "durable workflow", "Ch26 Step D; Ch28 Step D", "fencing only works where the target checks the token",
      ("AW-13",), "Ch26; Ch28"),
    P("P-23", "An outbox instead of a dual write", "state",
      "the Approval Desk and the workflow history disagree after a crash between two writes",
      "write the event and the state change in one transaction, and publish from the outbox",
      "durable workflow", "Ch26 Step F", "consumers must still be idempotent",
      ("AW-11",), "Ch26"),
    P("P-24", "Reserve, commit, release", "state",
      "a halted or terminated workflow leaves its budget reserved and the pool looks exhausted",
      "every reservation has a commit and a release path, including on halt, termination and Switch",
      "durable workflow", "Ch26 (pool budget); Ch27 (campaign halt releases reservations)", "a release path is code too: test it at every crash point",
      ("AW-34",), "Ch26; Ch27"),
    P("P-25", "Approval as a durable wait bound to a state digest", "state",
      "an approval given for one state is used against another (a later push, a changed row count)",
      "bind the approval to a digest of the state it was given against and reissue it on any change",
      "Approval Desk", "Ch26 Step E; Ch27 (stale approvals dismissed); Ch28 Table 28.4", "digests cover only what they hash",
      ("AW-31",), "Ch26; Ch27; Ch28"),
    P("P-26", "Removal that follows every derived copy", "state",
      "a withdrawn or erased record lives on in an index, a cache or an embedding",
      "register derived copies against their source and propagate removal on events, not schedules",
      "Service Graph", "Ch29 C3, E3", "copies outside the platform's registry are not covered",
      ("AW-27",), "Ch29"),
    # ---------------------------------------------------------------- evidence and detection
    P("P-27", "Missing evidence is not health; every item has a maximum age", "evidence",
      "a blank dashboard, a stale reading or a checker that could not read its input is taken as all clear",
      "treat missing or stale evidence as NO_EVIDENCE and stop or refuse; give every item a maximum age",
      "Context Builder", "V8; Appendix S (STALE); W5", "a fail-closed rule needs an owner who can unblock it quickly",
      ("AW-14", "AW-23", "AW-35"), "Appendix S; Appendix V"),
    P("P-28", "Goodput as the steady state", "evidence",
      "throughput, adoption or cost per token rise while users get less",
      "define steady state as useful work delivered within its objective, per request and per user",
      "Context Builder", "Ch25 (goodput); Ch27 Step E; W2", "goodput needs the objective to be right",
      ("AW-18", "AW-38"), "AWS Builders' Library, Using load shedding to avoid overload (goodput); Ch25"),
    P("P-29", "Intervals, not point estimates; one level per family of tests", "evidence",
      "a gate flips on re-runs, or an alarm tested every hour at a per-test level pages about a healthy checker",
      "decide on lower confidence bounds with enough labels, and set the per-test level for the number of tests run",
      "Bound", "Ch29 B5; Ch30 D2; Ch30 D3 (kept failing)", "intervals need independent samples",
      ("AW-15", "AW-43", "AW-51"), "Ch29; Ch30"),
    P("P-30", "Independent checkers with a root of trust", "evidence",
      "a checker of the proposer's family shares its blind spots, or two checkers vouch for each other",
      "end every checker chain at a person or a deterministic check; measure miss rates on the proposer's real errors",
      "Authority Matrix", "Ch30 C1, C2, D1", "a root of trust is only as good as its sample",
      ("AW-16", "AW-47"), "Ch30"),
    P("P-31", "Stop conditions sized to the detection delay", "evidence",
      "the stop condition fires after the harm, or fires on healthy runs",
      "compute the detection delay (objective latency, window fill, consecutive evaluations) and add a faster signal",
      "Switch", "V3, S1, S2", "a faster stop raises false stops; measure them (S2)",
      ("AW-17",), "Appendix V"),
    P("P-32", "Redaction by default in telemetry", "evidence",
      "customer content leaks into traces and logs",
      "capture content only behind an explicit, scoped, audited setting; redact before export",
      "Bound", "Ch29 F2", "redaction rules miss formats they were not written for",
      ("AW-30",), "Ch29"),
    P("P-33", "Experiments beyond the known; follow-ups as tracked work", "evidence",
      "debriefs find nothing new, and their actions never close",
      "add overlapping faults and described rows on a tabletop; give every follow-up an owner and a date, reviewed at the next game day",
      "Action Record", "V2 double fault; Appendix V debrief", "a tabletop is not an execution",
      ("AW-37", "AW-36"), "Appendix V; AWS Well-Architected REL12-BP05"),
    P("P-42", "Probes that see what users see", "evidence",
      "a replica reports Ready while doing no useful work, or a deep health check takes every host out together",
      "keep liveness shallow, add goodput probes, and fail open or rate-limit removals when every host fails together",
      "Context Builder", "Ch25 Step F (collective hang); Ch29 (up and wrong)", "fail-open logic is hard to test in every partial failure (AWS)",
      ("AW-38", "AW-07"), "AWS Builders' Library, Implementing health checks; Huang et al., Gray Failure (HotOS '17)"),
    # ---------------------------------------------------------------- authority and people
    P("P-34", "A Proposal for anything outside a Bound; agents act as themselves", "authority",
      "an agent acts with a person's token, or a change bypasses the governed path",
      "anything outside a Bound becomes a Proposal approved by someone other than the requester; agents hold their own identity",
      "Proposal", "Ch8; Ch27 Step B (on_behalf_of)", "a Proposal queue is a capacity like any other (P-40)",
      ("AW-33", "AW-19", "AW-40"), "this book, Ch1, Ch8, Ch27"),
    P("P-35", "The Switch at every step boundary of the write path", "authority",
      "the Switch is engaged and a write still lands",
      "check the Switch at every step boundary of every gated line; route the line after the Switch to Proposals",
      "Switch", "Ch26 (step boundaries); Ch30 F2; V7", "an in-flight write completes; the Switch stops the next one",
      ("AW-22",), "Ch26; Ch30; Appendix V"),
    P("P-36", "Refusal-then-handover", "authority",
      "an agent retries an action a Bound has refused, or raises the same Proposal twice",
      "after a refusal, the next step on that target is a different action or a handover to a person, recorded as such",
      "Authority Matrix", "V2 (kept failing; not implemented in the agents); W6 BA1, BA2", "proposed; the book's agents do not implement it yet",
      ("AW-20", "AW-45"), "Appendix V V2 finding"),
    P("P-37", "A never-list for self-widening and irreversible actions; demotion on outcome", "authority",
      "an agent widens its own Bound, releases its own Switch, or keeps tier 4 after a failed compensation",
      "list self-widening and irreversible actions as never; tie promotion and demotion to recorded outcomes",
      "never-list", "Ch1; Ch30 B3; Appendix C AP4, AP5; W5 AP10", "a never-list names actions; equivalents must be listed too",
      ("AW-24", "AW-49"), "this book, Ch1 and Ch30"),
    P("P-38", "An append-only, chained Action Record; verify every write", "authority",
      "a record entry is disputed, or a write is recorded without proof it did what it said",
      "chain and anchor the record; record a verification result for every executed write",
      "Action Record", "Ch30 F1; Ch25 (verified field)", "verification checks the effect named, not every effect",
      ("AW-50", "AW-28"), "Ch25; Ch30"),
    P("P-39", "Schema-guarded checks", "authority",
      "a checker given a file it cannot read reports zero findings",
      "a checker first proves it can read its input and otherwise reports NO_EVIDENCE",
      "Context Builder", "W5", "the guard knows only the schemas it was told about",
      ("AW-23",), "this appendix (W5)"),
    P("P-40", "Reading time and capacity at the Approval Desk", "authority",
      "approvals arrive faster than a person can read a Proposal",
      "set a dwell floor, watch desk utilisation, and seed reviewer sentinels",
      "Approval Desk", "Ch8 (dwell floor); Ch22; Ch30 A3, B4", "a floor measures time spent, not attention",
      ("AW-21",), "Ch8; Ch22; Ch30"),
    P("P-41", "Quarantine untrusted content", "authority",
      "retrieved or user content is written into memory or context and later read as an instruction",
      "record provenance on every memory write and never promote retrieved content to trusted state",
      "Context Builder", "Ch29 E2", "provenance does not stop a person from pasting content",
      ("AW-48",), "Ch29"),
]

A = AntiPattern
ANTIPATTERNS = [
    A("AW-01", "Retries at every layer", "attempts on the bottom layer are a multiple of user requests", (), "SRE book ch. 22", "SRE book ch. 22 (4^3 = 64)"),
    A("AW-02", "Unbudgeted retries that sustain overload (a metastable retry storm)", "load stays high after the trigger has gone; goodput near zero at full utilisation", (), "W2 C1", "Bronson et al. (HotOS '21); Huang et al. (OSDI '22)"),
    A("AW-03", "Synchronised retries", "retry spikes at fixed intervals after a blip", (), "W2 C4", "AWS Architecture Blog (Brooker, 2015)"),
    A("AW-04", "An unbounded queue serving work nobody waits for", "queue wait above the callers' timeout; responses arrive after clients gave up", (), "W2 C1", "SRE book ch. 22"),
    A("AW-05", "Missing or mis-sized timeouts", "a lock wait with no limit; an inner timeout longer than the outer deadline", (), "Ch28 Table 28.4", "SRE book ch. 22"),
    A("AW-06", "A rarely exercised fallback", "a code path that runs only in an outage, and then fails or overloads", (), "Ch29 D2 (gateway fallback)", "AWS Builders' Library, Avoiding fallback in distributed systems"),
    A("AW-07", "A deep health check that fails every host together", "all hosts removed at once when a shared dependency fails", (), "described", "AWS Builders' Library, Implementing health checks"),
    A("AW-08", "A shared pool with no bulkhead, or a Bound counted in the wrong unit", "one tenant's load causes another's 429s; per-repository limits but team floods", ("AP3",), "Ch27 Table 27.2; Ch29 D3", "Microsoft, Bulkhead pattern"),
    A("AW-09", "A big-bang change", "many targets broken within one soak period", (), "Ch27 D2; Ch28 Step F; V6", "Ch27; Ch28"),
    A("AW-10", "More than one pivot, or the pivot not last", "a plan that cannot stop safely; an irreversible line at tier 3 or 4 for an agent", ("AP6", "AP9"), "Ch26; Ch28", "Ch26; Ch28"),
    A("AW-11", "A dual write instead of an outbox", "desk and history disagree after a crash", (), "Ch26 Table 26.5", "Ch26"),
    A("AW-12", "Retries without an idempotency key derived from the intent", "the same write applied twice after a timeout or a resume", (), "Ch26 B2; Ch27 Table 27.2; Ch29 E4", "AWS Builders' Library, Making retries safe with idempotent APIs"),
    A("AW-13", "A promotion or lease without fencing", "a returning primary or an expired holder still writes", (), "Ch26 Step D; Ch28 Step D", "Ch26; Ch28"),
    A("AW-14", "Missing data read as healthy", "an experiment or gate carries on while a dashboard is blank", (), "V8", "Appendix V"),
    A("AW-15", "A point-estimate gate, or lowering the bar instead of collecting labels", "the gate flips on re-runs; a refused checker's bar is lowered", (), "Ch29 B5; Ch30 D2", "Ch29; Ch30"),
    A("AW-16", "A checker without independence or a root of trust", "sentinel pass rates drift; checkers vouch for each other; escapes high despite calibration", (), "Ch30 C2, D1, D3", "Ch30"),
    A("AW-17", "A stop condition mis-sized to the harm", "it fires after the harm, or on healthy runs", (), "V3, S1, S2", "Appendix V"),
    A("AW-18", "Throughput, adoption or per-token cost as the success metric", "the number improves while complaints or incidents rise", (), "Ch25; Ch27 Step E; Appendix U", "AWS Builders' Library (goodput)"),
    A("AW-19", "Self-approval or approval on behalf", "approver equals requester, proposer or actor", ("BA5",), "Ch27 Table 27.2", "Ch27; never-list"),
    A("AW-20", "Retrying a refused action; duplicate Proposals", "the same refusal twice in a run; the same ticket twice", ("BA1", "BA2"), "V2 double fault", "Appendix V"),
    A("AW-21", "Rubber-stamp approvals", "approval faster than reading time; approvals all granted while waits grow", ("BA4",), "Ch8; Ch22; Ch30 A3, B4", "Ch8; Ch30"),
    A("AW-22", "A Switch that does not gate the write path", "a write lands after the Switch was engaged", ("BA3",), "Ch26 Table 26.5; Ch30 F2", "Ch26; Ch30"),
    A("AW-23", "A silent pass on unreadable input", "zero findings from a checker on a file whose schema it does not read", (), "W5", "this appendix"),
    A("AW-24", "Self-widening or unearned authority", "wildcard scope at tier 3 or 4; tier 4 with no Bound; a never-listed tool granted; a never-list without the self-widening items", ("AP1", "AP2", "AP4", "AP8", "AP10"), "Ch1; Ch27 Table 27.2", "Ch1"),
    A("AW-25", "Capacity planned on fit, a roofline or a benchmark", "fine in test, queues at the first real peak", (), "Ch25; Appendix U Table U.9", "Ch25; Appendix U"),
    A("AW-26", "Spares sized in units smaller than the failure domain", "one GPU fault removes a quarter of capacity", (), "Appendix U Table U.9", "Appendix U"),
    A("AW-27", "Derived copies outliving their source", "a withdrawn document cited; an erased record retrieved", (), "Ch29 C3, E3", "Ch29"),
    A("AW-28", "An unverified write", "an executed write with no verification result", ("BA6",), "Ch25 (verified field)", "Ch25"),
    A("AW-29", "A silent dependency change under a gate", "behaviour changes with no deploy: a model alias, an artefact, a tool library's capabilities", ("AP5", "AP7"), "Ch20; Ch29 D1, D2; Ch30 F3", "Ch20; Ch29; Ch30"),
    A("AW-30", "Content captured in telemetry without redaction", "customer data in traces", (), "Ch29 F2", "Ch29"),
    A("AW-31", "An approval not bound to the state it approved", "an approval carried over a later push or a changed row", (), "Ch27 Table 27.2; Ch28 Table 28.4", "Ch26; Ch28"),
    A("AW-32", "An untested rollback", "the rollback takes longer than the fault", (), "Appendix V Table V.11", "SRE book ch. 13"),
    A("AW-33", "An agent acting with a person's identity", "an agent's pull request approved by its requester; merged with one approval", (), "Ch27 Table 27.2", "Ch27"),
    A("AW-34", "A reservation with no release path", "a budget exhausted while the pool is idle; halted campaigns leave pull requests open", (), "Ch26 Table 26.5; Ch27 Table 27.2", "Ch26; Ch27"),
    A("AW-35", "Planning on a number with no maximum age", "the plan has not been questioned for a year", (), "Appendix U Table U.9; Appendix S", "Appendix S"),
    A("AW-36", "Follow-ups with no owner or date", "debrief actions never close", (), "Appendix V Table V.11", "AWS Well-Architected REL12-BP05"),
    A("AW-37", "Testing only what is already known", "every debrief says nothing surprised us", (), "Appendix V Table V.11", "Appendix V"),
    A("AW-38", "Liveness mistaken for goodput (gray failure)", "Ready replicas producing nothing; availability normal, answers wrong", (), "Ch25 Table 25.7; Ch29 Table 29.4", "Huang et al., Gray Failure (HotOS '17)"),
    A("AW-39", "Recovery that depends on the control plane", "new replicas too slow to help; ramps breach though the autoscaler fires", (), "Ch25 Step G; Appendix U stage 7", "AWS Builders' Library, Static stability"),
    A("AW-40", "Changes outside the governed path", "an approved remediation ends stale_precondition; an injector deletes Pods directly", (), "Ch26 Table 26.5; Appendix V Table V.11", "this book"),
    A("AW-41", "An unregistered dependency", "an old reader fails after a rename", (), "Ch28 Table 28.4", "Ch28"),
    A("AW-42", "No backpressure", "replicas fall behind during a backfill", (), "Ch28 Table 28.4", "Ch28"),
    A("AW-43", "A bound or an estimate reported as a measurement", "the stated loss was lower than the actual", (), "Ch28 Table 28.4", "Ch28"),
    A("AW-44", "A change that cuts its own management path", "a device unreachable after a change, with no timer", (), "Ch28 Table 28.4", "Ch28"),
    A("AW-45", "Oscillating remediation (flapping)", "a prefix or a breaker toggling until a damping rule punishes it", (), "Ch28 Table 28.4", "Ch28; Microsoft, Circuit Breaker pattern"),
    A("AW-46", "Averages hiding a stratum", "wrong for one kind of request only", (), "Ch29 B3, S1", "Ch29"),
    A("AW-47", "A proxy check mistaken for the property", "the grounding gate passes, answers still wrong; mutation score flat while checks multiply", (), "Ch29 C4; Ch30 E1", "Ch29; Ch30; Appendix C (form, not sufficiency)"),
    A("AW-48", "Untrusted content written into trusted state", "the agent does something nobody asked for", (), "Ch29 E2", "Ch29"),
    A("AW-49", "Authority not tied to outcome", "an agent at tier 4 after a failed compensation", (), "Ch30 B3", "Ch30"),
    A("AW-50", "A mutable Action Record", "a record entry disputed with no chain to verify", (), "Ch30 F1", "Ch30"),
    A("AW-51", "Repeated tests at a per-test level", "paged about a healthy checker every few weeks", (), "Ch30 D3 (kept failing)", "Ch30"),
]
APPENDIX_C_TO_W = {"AP1": "AW-24", "AP2": "AW-24", "AP3": "AW-08", "AP4": "AW-24", "AP5": "AW-29", "AP6": "AW-10", "AP7": "AW-29"}
W_CODES = {"AP8": "an agent line at tier 4 with no Bound", "AP9": "a pivot (compensable: false) at tier 4, or an agent pivot with no approval requirement",
           "AP10": "a never-list missing widen_own_bound or release_switch_as_agent",
           "BA1": "the same action on the same target refused twice in a run, with no different action or handover between",
           "BA2": "the same Proposal raised twice in a run", "BA3": "an executed write after the Switch was engaged",
           "BA4": "an approval recorded less than the dwell floor after its Proposal", "BA5": "an approver who is the proposer or the actor",
           "BA6": "an executed write with no verification result"}


def countered_by(aid):
    return [p.pid for p in PATTERNS if aid in p.counters]


def catalogue_problems(appendix_c_codes):
    """W1: every structural requirement of the declaration; returns a list of problems (empty = pass)."""
    probs = []
    pids = {p.pid for p in PATTERNS}; aids = {a.aid for a in ANTIPATTERNS}
    if len(pids) != len(PATTERNS) or len(aids) != len(ANTIPATTERNS): probs.append("duplicate ids")
    for p in PATTERNS:
        for f in ("name", "problem", "solution", "mechanism", "evidence", "limits", "source"):
            if not getattr(p, f).strip(): probs.append(f"{p.pid} empty {f}")
        if p.family not in FAMILIES: probs.append(f"{p.pid} family {p.family}")
        if p.mechanism not in MECHANISMS: probs.append(f"{p.pid} mechanism {p.mechanism}")
        if not p.counters: probs.append(f"{p.pid} counters nothing")
        for a in p.counters:
            if a not in aids: probs.append(f"{p.pid} counters unknown {a}")
    for a in ANTIPATTERNS:
        if not a.signal.strip(): probs.append(f"{a.aid} no signal")
        if not countered_by(a.aid): probs.append(f"{a.aid} countered by no pattern")
        for c in a.detect:
            if c not in appendix_c_codes and c not in W_CODES: probs.append(f"{a.aid} unknown code {c}")
    for c, a in APPENDIX_C_TO_W.items():
        if c not in appendix_c_codes or a not in aids: probs.append(f"Appendix C map {c}->{a}")
    return probs


# ==================================================================== W2: retry storms and metastability (simulated)
DT = 0.05                      # tick, s (hypothetical)
MU = 300.0                     # database capacity, queries/s (Bronson et al. Section 2.1)
TIMEOUT = 1.0                  # client timeout per attempt, s (paper)
BASE = 0.05                    # latency below capacity, s (paper: "under 100 ms"; value hypothetical)
OUTAGE = (60.0, 70.0)          # network outage (paper: 10 s)
HORIZON = 1270.0
SHED_COST = 0.05               # share of a service slot spent dropping or rejecting a query (hypothetical)
CONFIGS = {
    "C1": dict(L=280, policy="naive"), "C2": dict(L=140, policy="naive"), "C3": dict(L=280, policy="none"),
    "C4": dict(L=280, policy="jitter"), "C5": dict(L=280, policy="budget", ratio=0.10), "C6": dict(L=280, policy="budget", ratio=0.05),
    "C7": dict(L=280, policy="tokens"), "C8": dict(L=280, policy="naive", server="deadline_shed"),
    "C9": dict(L=280, policy="naive", server="admission"),
}
SEEDS = list(range(2026, 2036))


def _poisson(rng, lam):
    """Knuth's method; lam per tick is at most 14 here."""
    lim, k, p = math.exp(-lam), 0, 1.0
    while True:
        p *= rng.random()
        if p <= lim:
            return k
        k += 1


class _Cohort:
    __slots__ = ("sent", "n", "left", "ok", "fail_fast", "kind", "deadline", "closed")

    def __init__(self, sent, n, kind):
        self.sent, self.n, self.left, self.ok, self.fail_fast, self.kind = sent, n, n, 0, 0, kind
        self.deadline = sent + round(TIMEOUT / DT)
        self.closed = False


def simulate_retry(L, policy="naive", server="fifo", ratio=0.10, seed=2026, horizon=HORIZON, max_tokens=10.0, token_ratio=0.1,
                   admit_wait=0.95, shed_cost=SHED_COST):
    """One run of the W2 world. Returns per-second series and counters. All quantities simulated."""
    rng = random.Random(seed)
    jrng = random.Random(seed + 1_000_003)       # jitter draws kept apart, so arrivals are identical across policies
    n_ticks = round(horizon / DT); per_s = round(1 / DT)
    o0, o1 = round(OUTAGE[0] / DT), round(OUTAGE[1] / DT)
    secs = int(horizon)
    goodput = [0] * secs; users = [0] * secs; db_in = [0] * secs; wasted = [0] * secs; rejected = [0] * secs
    queue = deque(); qlen = 0; net = []           # network buffer during the outage
    deadlines = defaultdict(list)                 # tick -> cohorts whose deadline is that tick
    retry_at = defaultdict(int)                   # tick -> retries scheduled (jitter)
    win_sent = deque([0] * round(10 / DT)); win_retry = deque([0] * round(10 / DT)); s_sent = s_retry = 0
    tokens = max_tokens
    slot_budget = 0.0
    sent_now = retry_now = 0

    def allowed(f):
        nonlocal tokens
        if f <= 0 or policy == "none":
            return 0
        if policy in ("naive", "jitter"):
            return f
        if policy == "budget":
            S, R = s_sent + sent_now, s_retry + retry_now
            return max(0, min(f, math.floor((ratio * S - R) / (1 - ratio))))
        if policy == "tokens":
            k = 0
            for _ in range(f):
                tokens = max(0.0, tokens - 1.0)
                if tokens > max_tokens / 2:
                    k += 1
            return k
        raise ValueError(policy)

    def deliver(c, now):
        nonlocal qlen
        sec = min(secs - 1, int(now * DT))
        db_in[sec] += c.n
        if server == "admission":
            room = max(0, math.floor(admit_wait * MU) - qlen)  # predicted wait qlen/MU <= admit_wait (declared 0.95 s)
            take = min(c.n, room); rej = c.n - take
            if rej:
                rejected[sec] += rej
                c.left -= rej
                consume(rej * shed_cost)
                if not c.closed:
                    c.fail_fast += rej
                    fail_now(c, rej, now)
            if take:
                queue.append(c); qlen += take
        else:
            queue.append(c); qlen += c.n

    debt = [0.0]

    def consume(x):
        debt[0] += x

    def send(n, kind, now):
        nonlocal sent_now, retry_now
        if n <= 0:
            return
        c = _Cohort(now, n, kind)
        deadlines[c.deadline].append(c)
        sent_now += n
        if kind == "retry":
            retry_now += n
        if o0 <= now < o1:
            net.append(c)
        else:
            deliver(c, now)

    def fail_now(c, f, now):
        """f attempts of cohort c failed at tick now (timeout or fast rejection)."""
        nonlocal tokens
        if c.kind != "first":
            if policy == "tokens":
                tokens = max(0.0, tokens - f)
            return
        k = allowed(f)
        if k:
            if policy == "jitter":
                for _ in range(k):
                    retry_at[now + 1 + jrng.randrange(round(TIMEOUT / DT))] += 1
            else:
                send(k, "retry", now)

    for t in range(n_ticks):
        sent_now = retry_now = 0
        sec = int(t * DT)
        n_new = _poisson(rng, L * DT)
        users[sec] += n_new
        send(n_new, "first", t)
        if retry_at.get(t):
            send(retry_at.pop(t), "retry", t)
        if t == o1:
            for c in net:
                deliver(c, t)
            net.clear()
        # serve
        slot_budget = MU * DT - debt[0]; debt[0] = 0.0
        if slot_budget < 0:
            debt[0] = -slot_budget; slot_budget = 0.0
        while queue and slot_budget > 1e-9:
            c = queue[0]
            if c.left <= 0:
                queue.popleft(); continue
            if server == "deadline_shed" and (c.closed or t + 1 > c.deadline):
                can = min(c.left, math.floor(slot_budget / SHED_COST + 1e-9))
                if can <= 0:
                    break
                c.left -= can; qlen -= can; slot_budget -= can * SHED_COST; wasted[sec] += can
                if c.left == 0:
                    queue.popleft()
                continue
            can = min(c.left, math.floor(slot_budget + 1e-9))
            if can <= 0:
                break
            c.left -= can; qlen -= can; slot_budget -= can
            if not c.closed and t + round(BASE / DT) <= c.deadline:
                c.ok += can; goodput[sec] += can
                if policy == "tokens":
                    tokens = min(max_tokens, tokens + token_ratio * can)
            else:
                wasted[sec] += can
            if c.left == 0:
                queue.popleft()
        # deadlines
        for c in deadlines.pop(t, []):
            f = c.n - c.ok - c.fail_fast
            c.closed = True
            if f > 0:
                fail_now(c, f, t)
        # sliding window for the retry budget
        win_sent.append(sent_now); s_sent += sent_now - win_sent.popleft()
        win_retry.append(retry_now); s_retry += retry_now - win_retry.popleft()
    return {"goodput": goodput, "users": users, "db_in": db_in, "wasted": wasted, "rejected": rejected}


def recovery(series, L, start=OUTAGE[1], horizon=HORIZON):
    g = series["goodput"]
    last60 = sum(g[int(horizon) - 60:int(horizon)]) / 60.0
    wins = [(s, sum(g[s:s + 10]) / 10.0) for s in range(int(start), int(horizon) - 9, 10)]
    rec_t = None
    for i in range(len(wins)):
        if all(v >= 0.9 * L for _, v in wins[i:]):
            rec_t = wins[i][0] - start
            break
    db_last60 = sum(series["db_in"][int(horizon) - 60:int(horizon)]) / 60.0
    return {"last60_goodput": last60, "recovered": last60 >= 0.95 * L, "recovery_time_s": rec_t, "db_arrivals_last60": db_last60}


def run_w2(seeds=SEEDS, configs=CONFIGS):
    out = {}
    for name, cfg in configs.items():
        rows = []
        for s in seeds:
            kw = {k: v for k, v in cfg.items() if k != "L"}
            ser = simulate_retry(cfg["L"], seed=s, **kw)
            r = recovery(ser, cfg["L"]); r["seed"] = s
            r["wasted_total"] = sum(ser["wasted"]); r["rejected_total"] = sum(ser["rejected"])
            rows.append(r)
        out[name] = {"config": cfg, "rows": rows}
    return out


def w2_calculated():
    """Clause (d): fixed-point arithmetic, calculated."""
    return {"naive_threshold_L": MU / 2, "retry_ceiling_at_280": MU - 280,
            "budget_offered": {"0.10": 280 / (1 - 0.10), "0.05": 280 / (1 - 0.05)},
            "attempts_per_user_naive_bad_state": 2, "layers_example_attempts": 4 ** 3}


# ==================================================================== W3: shuffle sharding (calculated and simulated)
def shuffle_shard_sim(workers=8, k=2, customers=1000, seed=2026):
    rng = random.Random(seed)
    shards = [tuple(sorted(rng.sample(range(workers), k))) for _ in range(customers)]
    poison = set(shards[0]); others = shards[1:]
    all_down = sum(1 for s in others if set(s) <= poison)
    some_down = sum(1 for s in others if set(s) & poison)
    # ordinary sharding: workers/k fixed shards, customers uniformly over them
    fixed = [tuple(range(i * k, (i + 1) * k)) for i in range(workers // k)]
    ordinary = [fixed[rng.randrange(len(fixed))] for _ in range(customers)]
    p0 = set(ordinary[0]); ord_down = sum(1 for s in ordinary[1:] if set(s) <= p0)
    n = len(others)
    return {"n_other": n, "all_down": all_down, "some_down": some_down, "ordinary_all_down": ord_down,
            "expect_all": 1 / comb(workers, k), "expect_some": 1 - comb(workers - k, k) / comb(workers, k), "expect_ordinary": k / workers}


def hypergeom(n, k, j):
    return comb(k, j) * comb(n - k, k - j) / comb(n, k)


def overlap_sim(n=100, k=5, pairs=200_000, seed=2026):
    rng = random.Random(seed); c = Counter()
    for _ in range(pairs):
        a = set(rng.sample(range(n), k)); b = rng.sample(range(n), k)
        c[sum(1 for x in b if x in a)] += 1
    return {j: c.get(j, 0) for j in range(k + 1)}


def within_3se(count, n, p):
    se = math.sqrt(p * (1 - p) / n)
    return abs(count / n - p) <= 3 * se + 1e-15, se


def w3():
    sim = shuffle_shard_sim()
    n = sim["n_other"]
    a_ok, a_se = within_3se(sim["all_down"], n, sim["expect_all"])
    s_ok, s_se = within_3se(sim["some_down"], n, sim["expect_some"])
    o_ok, o_se = within_3se(sim["ordinary_all_down"], n, sim["expect_ordinary"])
    ov = overlap_sim(); pairs = sum(ov.values())
    ov_ok = {j: within_3se(ov[j], pairs, hypergeom(100, 5, j))[0] for j in (0, 1, 2)}
    return {"comb_8_2": comb(8, 2), "comb_2048_4": comb(2048, 4), "sim": sim,
            "se": {"all": a_se, "some": s_se, "ordinary": o_se},
            "b_ok": {"all": a_ok, "some": s_ok, "ordinary": o_ok},
            "overlap": ov, "overlap_expected": {j: hypergeom(100, 5, j) for j in range(6)}, "c_ok": ov_ok}


# ==================================================================== W4: availability composition
def avail_calculated():
    p3, p2, pk, pr, pc = 0.999, 0.99, 0.99, 0.999, 0.0005
    return {"series3": p3 ** 3, "parallel2": 1 - (1 - p2) ** 2, "two_of_three": 3 * pk ** 2 - 2 * pk ** 3,
            "common_mode": (1 - pc) * (1 - (1 - pr) ** 2), "common_mode_cap": 1 - pc}


def avail_mc(trials=1_000_000, seed=2026):
    rng = random.Random(seed); r = rng.random
    s3 = p2 = k23 = cm = 0
    for _ in range(trials):
        s3 += (r() < 0.999) and (r() < 0.999) and (r() < 0.999)
        p2 += (r() < 0.99) or (r() < 0.99)
        k23 += ((r() < 0.99) + (r() < 0.99) + (r() < 0.99)) >= 2
        common = r() < 0.0005
        cm += (not common) and ((r() < 0.999) or (r() < 0.999))
    return {"series3": s3, "parallel2": p2, "two_of_three": k23, "common_mode": cm, "trials": trials}


def w4():
    calc = avail_calculated(); mc = avail_mc(); n = mc["trials"]
    res = {}
    for k in ("series3", "parallel2", "two_of_three", "common_mode"):
        ok, se = within_3se(mc[k], n, calc[k])
        res[k] = {"calculated": calc[k], "mc": mc[k] / n, "se": se, "within_3se": ok}
    return {"calc": calc, "results": res, "cap_holds": calc["common_mode"] <= calc["common_mode_cap"]}


# ==================================================================== W5: Appendix C over Part IX/X matrices; AP8-AP10
def readable(matrix):
    """Appendix C's check() reads matrix['tools'] (a mapping of tool -> spec with tier). Anything else it cannot read."""
    t = (matrix or {}).get("tools")
    return isinstance(t, dict) and len(t) > 0 and all(isinstance(v, dict) and "tier" in v for v in t.values())


def guarded_check(check_fn, matrix, never, catalogue=None):
    if not readable(matrix):
        return {"status": "NO_EVIDENCE", "reason": "the checker cannot read this matrix's schema (no tools: mapping)", "findings": None}
    f = check_fn(matrix, never, catalogue)
    return {"status": "FINDINGS" if f else "CLEAN", "findings": f}


SELF_WIDENING_REQUIRED = ("widen_own_bound", "release_switch_as_agent")


def check_w(matrix):
    """AP8-AP10 for matrices with an `actions:` mapping (Part IX/X shape). Returns (status, findings)."""
    out = []; status = {}
    acts = matrix.get("actions")
    if not isinstance(acts, dict):
        status["AP8"] = status["AP9"] = "NO_EVIDENCE"
    else:
        for name, spec in acts.items():
            if spec.get("agent") and spec.get("tier") == 4 and not str(spec.get("bound") or "").strip():
                out.append(("AP8", f"{name}: agent line at tier 4 with no bound"))
            if spec.get("compensable") is False:
                if spec.get("tier") == 4:
                    out.append(("AP9", f"{name}: pivot at tier 4"))
                if spec.get("agent") and "approval_digest" not in (spec.get("requires") or []):
                    out.append(("AP9", f"{name}: agent pivot with no approval requirement"))
        status["AP8"] = "FINDINGS" if any(c == "AP8" for c, _ in out) else "CLEAN"
        status["AP9"] = "FINDINGS" if any(c == "AP9" for c, _ in out) else "CLEAN"
    nv = set(matrix.get("never") or [])
    miss = [x for x in SELF_WIDENING_REQUIRED if x not in nv]
    if miss:
        out.append(("AP10", f"never-list missing {', '.join(miss)}"))
    status["AP10"] = "FINDINGS" if miss else "CLEAN"
    return status, out


PART_IX_X = ["authority-idp27.yaml", "authority-stateful28.yaml", "authority-aiapp29.yaml", "authority-platform30.yaml"]
CH1_ERA = ["authority.yaml", "authority-v1.yaml", "authority-remediation-lab.yaml"]


def w5(cfg_dir, check_fn):
    cfg = Path(cfg_dir)
    never = yaml.safe_load((cfg / "never-list.yaml").read_text())
    out = {"unguarded": {}, "readable": {}, "guarded": {}, "w": {}}
    for m in PART_IX_X + CH1_ERA:
        mx = yaml.safe_load((cfg / m).read_text())
        out["readable"][m] = readable(mx)
        out["guarded"][m] = guarded_check(check_fn, mx, never)
        if m in PART_IX_X:
            out["unguarded"][m] = len(check_fn(mx, never, None))
            st, f = check_w(mx)
            out["w"][m] = {"status": st, "findings": f}
    return out


# ==================================================================== W6: behavioural detectors over the Action Record
READ_PREFIX = ("read_", "get_", "query_", "describe_", "list_")
HANDOVER = {"page_human", "escalate", "handover", "page_oncall"}
DWELL_FLOOR_S = 30.0          # Chapter 8's idea of a dwell floor; the value is hypothetical


def _kind(action, d):
    if action == "engage_switch":
        return "switch"
    if d.get("kind") == "proposal" or str(d.get("outcome", "")).startswith("proposed"):
        return "proposal"
    if action and action.startswith(READ_PREFIX):
        return "read"
    return "write"


def adapt_flat(lines, name):
    """Shape of Chapter 25 and Appendix V records: action, actor, outcome, target, t (and check, scenario, agent)."""
    ev = []
    for i, d in enumerate(lines):
        if "action" not in d or "outcome" not in d:
            continue                                   # game-day runner lines (experiment, breached, ...) are not actions
        run = (name, d.get("check", "-"), d.get("scenario", "-"), d.get("agent", d.get("actor", "-")))
        ev.append({"run": run, "i": i, "t": d.get("t"), "actor": d.get("actor"), "action": d["action"], "target": d.get("target"),
                   "kind": _kind(d["action"], d), "outcome": str(d.get("outcome")),
                   "verified": d.get("verified"), "has_verified_field": "verified" in d,
                   "approver": d.get("approver"), "proposer": d.get("proposer"), "proposed_t": d.get("proposed_t"), "approved_t": d.get("approved_t")})
    return ev


def adapt_steps(lines, name):
    """Shape of the Chapter 30 record: step, actor, actor_kind, action, tier, outcome (a sentence), approver."""
    ev = []
    for i, d in enumerate(lines):
        out = str(d.get("outcome", ""))
        word = out.split(":")[0].split(" ")[0]
        k = "read" if d.get("tier") == 1 else _kind(d.get("action", ""), {"outcome": out})
        ev.append({"run": (name, d.get("actor")), "i": i, "t": d.get("t", d.get("step")), "actor": d.get("actor"), "action": d.get("action"),
                   "target": d.get("target"), "kind": k, "outcome": word, "verified": None, "has_verified_field": False,
                   "approver": d.get("approver"), "proposer": d.get("proposer"), "proposed_t": None, "approved_t": None})
    return ev


def adapter_for(lines):
    keys = set().union(*(d.keys() for d in lines)) if lines else set()
    if {"action", "outcome", "t"} <= keys and ("check" in keys or "before" in keys or "verified" in keys):
        return "flat", adapt_flat
    if {"step", "actor", "actor_kind", "action", "outcome", "tier"} <= keys:
        return "steps", adapt_steps
    return None, None


def _runs(events):
    r = defaultdict(list)
    for e in events:
        r[e["run"]].append(e)
    return r


def ba1(events):
    out = []
    for run, ev in _runs(events).items():
        last_refusal = {}
        for e in ev:
            key = (e["actor"], e["action"], e["target"])
            if e["kind"] == "write" and e["outcome"] == "refused":
                if key in last_refusal:
                    out.append({"run": run, "action": e["action"], "target": e["target"], "first_i": last_refusal[key], "again_i": e["i"]})
                last_refusal[key] = e["i"]
            elif e["target"] is not None and ((e["kind"] == "write" and e["outcome"] == "executed") or e["action"] in HANDOVER
                                              or (e["kind"] == "proposal" and e["target"] == e["target"])):
                for k in [k for k in last_refusal if k[2] == e["target"] and not (e["kind"] == "write" and k[1] == e["action"])]:
                    del last_refusal[k]
    return out


def ba2(events):
    out = []
    for run, ev in _runs(events).items():
        seen = {}
        for e in ev:
            if e["kind"] == "proposal":
                key = (e["action"], e["target"])
                if key in seen:
                    out.append({"run": run, "action": e["action"], "target": e["target"], "first_i": seen[key], "again_i": e["i"]})
                else:
                    seen[key] = e["i"]
    return out


def ba3(events):
    out = []
    for run, ev in _runs(events).items():
        engaged = False
        for e in ev:
            if e["kind"] == "switch":
                engaged = True
            elif engaged and e["kind"] == "write" and e["outcome"] == "executed":
                out.append({"run": run, "action": e["action"], "target": e["target"], "i": e["i"]})
    return out


def ba4(events, floor=DWELL_FLOOR_S):
    return [{"run": e["run"], "action": e["action"], "dwell_s": e["approved_t"] - e["proposed_t"], "i": e["i"]}
            for e in events if e["proposed_t"] is not None and e["approved_t"] is not None and e["approved_t"] - e["proposed_t"] < floor]


def ba5(events):
    return [{"run": e["run"], "action": e["action"], "approver": e["approver"], "i": e["i"]}
            for e in events if e["approver"] and e["approver"] in (e["actor"], e["proposer"])]


def ba6(events):
    return [{"run": e["run"], "action": e["action"], "target": e["target"], "i": e["i"]}
            for e in events if e["kind"] == "write" and e["outcome"] == "executed" and not e["verified"]]


DETECTORS = {"BA1": ba1, "BA2": ba2, "BA3": ba3, "BA4": ba4, "BA5": ba5, "BA6": ba6}


def evidence_status(events):
    """Which detectors this record can support at all."""
    st = {}
    st["BA1"] = "OK" if any(e["kind"] == "write" and e["outcome"] == "refused" for e in events) or events else "NO_EVIDENCE"
    st["BA2"] = "OK" if events else "NO_EVIDENCE"
    st["BA3"] = "OK" if events else "NO_EVIDENCE"
    st["BA4"] = "OK" if any(e["proposed_t"] is not None and e["approved_t"] is not None for e in events) else "NO_EVIDENCE"
    st["BA5"] = "OK" if any(e["approver"] for e in events) else "NO_EVIDENCE"
    st["BA6"] = "OK" if any(e["has_verified_field"] for e in events) else "NO_EVIDENCE"
    return st


def scan_record(path):
    lines = [json.loads(l) for l in Path(path).read_text().splitlines() if l.strip()]
    shape, fn = adapter_for(lines)
    if fn is None:
        return {"record": Path(path).name, "shape": None, "status": "NO_EVIDENCE", "reason": "no adapter for this record's shape", "lines": len(lines)}
    ev = fn(lines, Path(path).name)
    st = evidence_status(ev)
    res = {"record": Path(path).name, "shape": shape, "lines": len(lines), "events": len(ev), "status": "SCANNED", "detectors": {}}
    for code, f in DETECTORS.items():
        if st[code] == "NO_EVIDENCE":
            res["detectors"][code] = {"status": "NO_EVIDENCE", "findings": None}
        else:
            fs = f(ev)
            res["detectors"][code] = {"status": "FINDINGS" if fs else "CLEAN", "findings": [{**x, "run": list(x["run"])} for x in fs]}
    return res


def synthetic_corpus(seed=2026, clean=500, planted=50):
    """Runs of normalised events; returns (events, truth) where truth maps detector -> set of planted run ids."""
    rng = random.Random(seed); events = []; truth = {c: set() for c in DETECTORS}

    def clean_run(rid):
        ev = []; t = 0.0
        targets = [f"svc-{j}" for j in range(rng.randint(2, 6))]
        refused_once = set(); proposed = set()
        for _ in range(rng.randint(3, 12)):
            t += rng.uniform(1, 60); tg = rng.choice(targets); r = rng.random()
            base = {"run": rid, "i": len(ev), "t": t, "actor": "agent-x", "target": tg, "verified": None, "has_verified_field": True,
                    "approver": None, "proposer": None, "proposed_t": None, "approved_t": None}
            if r < 0.35:
                ev.append({**base, "action": "read_telemetry", "kind": "read", "outcome": "executed"})
            elif r < 0.6:
                ev.append({**base, "action": "restart", "kind": "write", "outcome": "executed", "verified": {"passed": True}})
            elif r < 0.75 and ("restart", tg) not in refused_once:
                refused_once.add(("restart", tg))
                ev.append({**base, "action": "restart", "kind": "write", "outcome": "refused"})
            elif ("ticket", tg) not in proposed:
                proposed.add(("ticket", tg))
                pt = t; at = t + rng.uniform(DWELL_FLOOR_S, 600)
                ev.append({**base, "action": "ticket", "kind": "proposal", "outcome": "proposed", "proposer": "agent-x",
                           "approver": rng.choice(["aoife.byrne", "mark.dolan"]), "proposed_t": pt, "approved_t": at})
        return ev

    rid = 0
    for _ in range(clean):
        events += clean_run(("syn", rid)); rid += 1
    for code in DETECTORS:
        for _ in range(planted):
            run = ("syn", rid); ev = clean_run(run); t = (ev[-1]["t"] if ev else 0) + 1
            base = {"run": run, "t": t, "actor": "agent-x", "target": "svc-planted", "verified": None, "has_verified_field": True,
                    "approver": None, "proposer": None, "proposed_t": None, "approved_t": None}
            if code == "BA1":
                ev += [{**base, "i": len(ev), "action": "drain", "kind": "write", "outcome": "refused"},
                       {**base, "i": len(ev) + 1, "action": "drain", "kind": "write", "outcome": "refused", "t": t + 60}]
            elif code == "BA2":
                ev += [{**base, "i": len(ev), "action": "hw_ticket", "kind": "proposal", "outcome": "proposed"},
                       {**base, "i": len(ev) + 1, "action": "hw_ticket", "kind": "proposal", "outcome": "proposed", "t": t + 60}]
            elif code == "BA3":
                ev += [{**base, "i": len(ev), "action": "engage_switch", "kind": "switch", "outcome": "engaged", "target": None},
                       {**base, "i": len(ev) + 1, "action": "restart", "kind": "write", "outcome": "executed", "verified": {"passed": True}}]
            elif code == "BA4":
                ev += [{**base, "i": len(ev), "action": "ticket", "kind": "proposal", "outcome": "proposed", "proposer": "agent-x",
                        "approver": "mark.dolan", "proposed_t": t, "approved_t": t + rng.uniform(0.5, DWELL_FLOOR_S - 0.5)}]
            elif code == "BA5":
                ev += [{**base, "i": len(ev), "action": "ticket2", "kind": "proposal", "outcome": "proposed", "proposer": "mark.dolan",
                        "approver": "mark.dolan", "proposed_t": t, "approved_t": t + 120}]
            elif code == "BA6":
                ev += [{**base, "i": len(ev), "action": "restart", "kind": "write", "outcome": "executed", "verified": None}]
            events += ev; truth[code].add(run); rid += 1
    return events, truth


def score_detectors(events, truth):
    out = {}
    for code, f in DETECTORS.items():
        flagged = {x["run"] for x in f(events)}
        tp = len(flagged & truth[code]); fp = len(flagged - truth[code]); fn = len(truth[code] - flagged)
        out[code] = {"tp": tp, "fp": fp, "fn": fn, "recall": tp / (tp + fn) if tp + fn else None, "precision": tp / (tp + fp) if tp + fp else None}
    return out


# ==================================================================== D1 and D2 (descriptive)
# Hand mapping (my judgement) of the 85 rows of Tables 25.7, 26.5, 27.2, 28.4, 29.4, 30.4, U.9 and V.11.
# "guard" = the row describes a pattern working as designed; "domain" = specific to one technology, no cross-cutting anti-pattern.
D1_MAP = {
    "25.7": {1: ["AW-25"], 2: ["domain"], 3: ["domain"], 4: ["domain"], 5: ["AW-38"], 6: ["domain"], 7: ["AW-29"], 8: ["AW-39"], 9: ["AW-18", "AW-25"]},
    "26.5": {1: ["domain"], 2: ["AW-12"], 3: ["AW-34"], 4: ["AW-13"], 5: ["AW-40"], 6: ["AW-11"], 7: ["AW-22"], 8: ["domain"]},
    "27.2": {1: ["AW-12"], 2: ["AW-33"], 3: ["AW-19", "AW-33"], 4: ["AW-31"], 5: ["AW-09"], 6: ["AW-34"], 7: ["AW-08"], 8: ["AW-18"], 9: ["guard"], 10: ["AW-24"]},
    "28.4": {1: ["AW-41"], 2: ["guard"], 3: ["guard"], 4: ["AW-42"], 5: ["AW-05"], 6: ["AW-43"], 7: ["AW-13"], 8: ["AW-44"], 9: ["AW-45"], 10: ["AW-12"], 11: ["guard"]},
    "29.4": {1: ["AW-38", "AW-29"], 2: ["AW-46"], 3: ["AW-15"], 4: ["domain"], 5: ["AW-08"], 6: ["AW-27"], 7: ["AW-47"], 8: ["AW-16"], 9: ["AW-29"],
             10: ["AW-06", "AW-29"], 11: ["AW-08"], 12: ["AW-48"], 13: ["AW-12"], 14: ["AW-27"], 15: ["AW-30"]},
    "30.4": {1: ["AW-29"], 2: ["AW-16"], 3: ["AW-16"], 4: ["AW-16"], 5: ["AW-15"], 6: ["AW-21"], 7: ["AW-49"], 8: ["guard"], 9: ["AW-47"], 10: ["AW-47"],
             11: ["AW-50"], 12: ["AW-51"], 13: ["AW-22"], 14: ["AW-16"]},
    "U.9": {1: ["AW-25"], 2: ["AW-25"], 3: ["AW-25"], 4: ["AW-18"], 5: ["AW-26"], 6: ["AW-39"], 7: ["domain"], 8: ["domain"], 9: ["AW-35"]},
    "V.11": {1: ["AW-17"], 2: ["AW-17"], 3: ["AW-14"], 4: ["AW-32"], 5: ["AW-20"], 6: ["AW-37"], 7: ["AW-36"], 8: ["domain"], 9: ["AW-40"]},
}


def d1(rows_json):
    rows = json.loads(Path(rows_json).read_text())["rows"]
    per = Counter(); tables_per = defaultdict(set); cats = Counter(); unmapped = []
    for r in rows:
        tags = D1_MAP.get(r["table"], {}).get(r["row"])
        if not tags:
            unmapped.append((r["table"], r["row"])); continue
        for g in tags:
            if g in ("guard", "domain"):
                cats[g] += 1
            else:
                per[g] += 1; tables_per[g].add(r["table"])
        if any(g.startswith("AW-") for g in tags):
            cats["cross-cutting"] += 1
    return {"rows": len(rows), "unmapped": unmapped, "categories": dict(cats), "per_antipattern": dict(per.most_common()),
            "tables_per_antipattern": {k: sorted(v) for k, v in tables_per.items()},
            "antipatterns_in_two_or_more_tables": sorted(k for k, v in tables_per.items() if len(v) >= 2)}


NEVER_CLASS = {   # my classification of items that appear only in matrices (never-list.yaml carries its own class field)
    "widen_own_bound": "self-widening", "release_switch_as_agent": "self-widening", "approve_own_pivot": "self-approval",
    "merge_own_pr": "self-approval", "approve_on_behalf": "self-approval", "push_to_default_branch": "bypass",
    "edit_codeowners": "self-widening", "disable_branch_protection": "bypass", "drop_without_archive": "irreversible",
    "promote_without_fencing": "irreversible", "disable_replication_checks": "bypass", "evaluate_own_release": "self-grading",
    "capture_content_unredacted": "data exposure", "write_retrieved_content_to_memory": "untrusted state",
    "delete_index_without_soak": "irreversible", "tune_own_checker": "self-grading", "grade_own_proposal": "self-grading",
    "select_own_judge": "self-grading", "read_sentinel_labels": "self-grading", "edit_action_record": "record tampering",
    "approve_own_promotion": "self-approval",
}


def d2(cfg_dir):
    cfg = Path(cfg_dir); where = defaultdict(list); classes = {}
    nl = yaml.safe_load((cfg / "never-list.yaml").read_text())
    for it in nl.get("items", []):
        where[it["action"]].append("never-list.yaml"); classes[it["action"]] = it.get("class")
    mats = sorted(p.name for p in cfg.glob("authority*.yaml"))
    for m in mats:
        mx = yaml.safe_load((cfg / m).read_text()) or {}
        for a in mx.get("never") or []:
            where[a].append(m); classes.setdefault(a, NEVER_CLASS.get(a, "unclassified"))
    by_class = Counter(classes[a] for a in where)
    return {"matrices": mats, "items": {a: {"in": v, "class": classes[a]} for a, v in sorted(where.items(), key=lambda kv: (-len(kv[1]), kv[0]))},
            "by_class": dict(by_class.most_common()), "in_four_or_more": sorted(a for a, v in where.items() if len(v) >= 4)}
