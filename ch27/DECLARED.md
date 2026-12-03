# Chapter 27 lab: declared before any lab code

Written at 20:10 IST on 01 December 2026, before `idp27.py`, `ch27.py`, `authority-idp27.yaml` or any Chapter 27 test
existed. Nothing below may be edited after the first run except by an appended, timestamped amendment. Failures are
reported as they come out.

## What is real and what is not

- **Nothing touches real infrastructure.** The "forge" (repositories, branches, pull requests, CODEOWNERS, branch
  protection, CI), the service catalogue, the estate the services run on, the teams and their people, the review
  delays and the clock are in-memory Python objects. No GitHub, GitLab or Backstage API, no network, no Kubernetes,
  no model call. The "agents" are scripted planners, not language models: what the lab tests is the platform around
  them, which is the part the platform team owns.
- The forge's merge rules are **modelled on** documented GitHub behaviour (code-owner review, required approvals, an
  agent cannot approve or merge its own pull request, the requester cannot approve, one extra approval when a pull
  request is not attributed to a person). The model is a teaching copy and measures nothing about GitHub.
- Durable execution reuses Chapter 26: the history store is `opslab.durable26.Store` (SQLite, in memory); every
  write an agent makes is a step of a workflow with idempotency key `<workflow id>:<step>`; "crash" means an exception
  at a named point, after which the coordinator object is discarded and a fresh one resumes from the history.
- Seed 2026 for every random choice. CPU only. Standard library plus PyYAML. No pass/fail threshold is a performance
  number.

## The estate

60 services owned by 14 teams (seeded). Each service has a catalogue entry (owner team, template, `log_consumer`
attribute `otel` or `legacy`). **18 services are `legacy` log consumers; 5 services call an API the change removes.**
36 of the 60 services start on the golden path (they pass the golden-state checks). One team, `payments`, has a change
freeze for the first 72 simulated hours and a Bound of one open agent pull request; every other team has a Bound of
two open agent pull requests and 90 review-minutes of agent pull requests per simulated week. The fleet-wide
campaign Bound is 12 outstanding agent pull requests.

The campaign change: **move every service to `kestrel-log` 3.0.** It compiles and passes CI everywhere except the 5
services that call the removed API (CI fails). In the 18 `legacy` services it passes CI and then breaks after deploy
(their log pipeline drops lines and an alert fires two simulated hours after deploy). That defect is deliberate and is
the "same change for many teams at once" failure the chapter is about.

## Declared checks (25)

### A. Golden paths and the scaffolding agent
- A1 For each of the three golden-path templates (`svc-python`, `svc-go`, `worker-queue`), a scaffold request
  produces a repository that passes every golden-state check (owner set to a real team, SLO file, runbook link,
  CI workflow, base image pinned by digest, no wildcard RBAC): 3 of 3.
- A2 A scaffold request naming an owner team the requester does not belong to is refused **before any write**
  (zero repositories, zero catalogue entries, zero pull requests created).
- A3 A crash at every point of the scaffold workflow (before, after the side effect, and after completion of each
  write step) followed by recovery ends with **exactly one** repository, one catalogue entry and one pull request at
  every point.
- A4 A naive scaffolder (no history, no keys; a supervisor restarts the script) under the same crash points leaves a
  duplicate repository or a duplicate pull request at one or more points.
- A5 A scaffold plan that writes a file the template does not declare (a workflow file with a deploy secret) is
  refused at the gateway; nothing is written.

### B. Governed pull requests on behalf of teams
- B1 Every agent pull request carries `on_behalf_of` (a team), the Proposal digest, the workflow id and the campaign
  id, and **every** attempt by an agent identity to approve or merge is refused (zero agent approvals or merges).
- B2 An approval binds to the pull request's head digest: a push after approval leaves the pull request unmergeable
  until it is approved again.
- B3 The person who asked the agent for the change cannot provide a counting approval for it, even where they are
  a code owner.
- B4 A pull request to a repository owned by team X does not merge without an approval from a member of team X; an
  agent-authored pull request needs one approval more than the repository's base rule (two, not one).
- B5 Asking for the same change to the same repository twice opens **one** pull request (one open workflow per
  repository per change).

### C. Per-team Bounds and Switches
- C1 Over the waved campaign, no team ever has more open agent pull requests than its Bound, no pull request is
  opened to `payments` during its freeze, and at the end every reservation in the team ledgers is consumed or
  released (zero leaked).
- C2 A team Switch stops new agent pull requests to that team only (others continue); a campaign Switch engaged by
  an on-call human of an affected team stops the campaign everywhere; an agent identity cannot release any Switch.
- C3 A plan that asks the gateway for five pull requests to one team at once gets at most that team's Bound (two)
  and the rest are refused, without the agent's cooperation.

### D. The same change for many teams at once
- D1 Naive fan-out (all 60 pull requests at once, no waves, no halt, teams approve green agent pull requests as they
  would a person's) leaves **at least 8** services broken in production within seven simulated days.
- D2 The waved campaign with a canary wave stratified on catalogue attributes (wave sizes 3, 6, 12, then the rest;
  24 simulated hours of soak after each wave; halt on any post-deploy failure or on CI failures above one in three)
  halts in its first or second wave and leaves **at most 3** services broken.
- D3 The waved campaign never has more than 12 agent pull requests outstanding across the fleet.
- D4 After the halt, every merged change that broke a service gets a revert pull request (a governed pull request,
  not a push), every still-open campaign pull request is closed, and no further pull request is opened.
- D5 Starting the same campaign twice (same change digest) yields one campaign workflow and zero duplicate pull
  requests.
- D6 A crash at every point of the campaign coordinator's first two waves, followed by recovery, ends in the same
  final state as the uncrashed run (same set of pull requests, same reverts, zero duplicates, ledgers balanced) at
  every point.
- D7 The halted campaign's Proposal for the next attempt is generated from the Record (which services broke, which
  catalogue attribute they share) and names `log_consumer=legacy` as the excluded or fixed cohort.

### E. Adoption and developer-experience measures
- E1 The measures report (pull requests opened, acceptance rate, CI runs, review-minutes requested, change fail rate,
  deployment rework, time to first review, peak open agent pull requests per team, golden-path adoption) is
  computed for both the naive and the waved runs, and every count reconciles with the Action Record (pull requests
  opened = `open_pr` outcome lines; merges = `merge` outcome lines).
- E2 Naive fan-out scores **higher** on the activity measure (pull requests opened) and **worse** on change fail
  rate and on review-minutes requested than the waved campaign.
- E3 Golden-path adoption is computed from golden-state checks on repository contents, not from template-usage
  records: a scaffolded service whose SLO file is later deleted counts as **off** the path.

### F. The Authority Matrix lines and the Record
- F1 A validator accepts the proposed IDP lines of the Authority Matrix and rejects three broken variants (an agent
  given `merge_pr`; a never-list missing `approve_on_behalf`; a team Bound widened by the agent's own identity).
- F2 Every agent action in every lab run has an intent line and exactly one outcome line in the Action Record
  derived from the workflow histories (zero orphan intents), and every outcome line names the team it was on behalf
  of.

### Descriptive (not a pass/fail check)
- S1 The waved campaign with a **random** (unstratified) canary of the same size, over 50 seeds: distribution of
  broken services and of the wave in which it halts.

## Amendment 1 (20:15 IST, 01 December 2026, after the first run)

First run: **24 of 25 declared checks passed; E2 failed.** The declaration above is not changed. E2 asserted that
naive fan-out would score worse on change fail rate than the waved campaign. It did not: naive 0.40 (14 broken of 35
merged), waved 0.50 (1 broken of 2 merged). The waved campaign's canary is *stratified* so that it deliberately
contains a `legacy` service, which concentrates the risk in the first wave; change fail rate is a ratio, and a canary
designed to fail early raises it. The other two parts of E2 held (60 against 3 pull requests opened; 1,035 against 60
review-minutes requested). The finding is kept as a failure and discussed in the chapter: **the measure that captures
blast radius is the absolute count of broken services (14 against 1), not the ratio.**

Two notes on checks that passed: C1 passed with little to bound, because the waved campaign halted in its first wave
(three pull requests); C3 tests Bound enforcement directly. A3 has 15 crash points, not 12, because the scaffold
workflow's reservation under the platform team's Bound is a write step too.

Added after the first run, **descriptive, not a check**: **S2** runs a defect-free change (`kestrel-log-3.0.1`, no
broken API, no log-format defect) through the waved campaign to completion and through naive fan-out, to exercise
the Bounds, the freeze and the fleet cap over every wave and to report what waves cost in elapsed time.
