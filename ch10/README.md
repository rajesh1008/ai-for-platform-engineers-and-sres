# Chapter 10 lab: infrastructure review and generation

Run from `04-code/opslab`: `make run-ch10` (deterministic, about 20 seconds) and `make run-ch10-live` (LIVE, steps R and L; `--only L` for the generation step alone). Expectations were declared in `DECLARED.md` at 16:25 IST on 10 November 2026, before any of this code existed.

## Tools

Terraform 1.17.1 and OPA 1.22.2, official release binaries, installed in scratch at `/workspace/tmp-sre-book/bin/` (override with `OPSLAB_TERRAFORM` and `OPSLAB_OPA`). Checksums verified against the vendors' published files: terraform_1.17.1_linux_amd64.zip sha256 4638628058e71a55212b1c563712eac03b902128f40740f3dc8174df12135061; opa_linux_amd64_static 1.22.2 sha256 24e344d1fc394cd93dc75666f584cfb97c6981f7255af25f8d2979834317317b. The binaries are not part of the book's files and are not backed up. Tests that need them skip when they are absent. Plans run in `OPSLAB_IAC_WORK` (default `/workspace/tmp-sre-book/ch10-work`).

The estate is `terraform_data` stand-ins whose `input` carries the attributes of a cloud resource. Plans, plan JSON and OPA decisions are real outputs; the cloud is not. Attributes a real provider treats as force-new are in `triggers_replace`.

## Files

- `src/opslab/iac_estate.py` golden modules (network 3.2.0 and 3.3.0, database 2.4.0 and 2.5.0, bucket 1.6.0 and 1.6.1, cache 1.2.0, queue 1.1.0), three roots (aws-prod-eu1, gcp-prod-eu1, azure-dr), subnet placement, planted drift, change history, 60 pull requests.
- `src/opslab/iac_review.py` the review layers and the comment format. `iac/policy/kestrel.rego` and `exceptions.json` the policy.
- `src/opslab/iac_generate.py` the generation pipeline, read list, mutants, seeded bad environments, the eight requests.
- `src/opslab/ch10.py` the steps. `config/iac-prices.yaml` dated placeholder prices.
- Outputs here: `report.json`, `reviews.json`, `comments/` (one review comment per pull request), `live-L-R.json` (first live run: R and L), `live-L.json` (second live run of L), each with its `first-run-` copy; `make-test.txt`.

## Results, first run (deterministic, 16:34 IST)

Ten of thirteen declared checks passed. Failed: C (C2, a NAT gateway per subnet, added 164.25 USD a month and passed the 1,000 threshold), so Overall was 13 of 14 seeded flagged (21.7%); J (X12, a constant assertion, was refused by `terraform validate` before test lint; 12 of 12 refused, 11 at the declared stage); K (on four environments fewer than six of the eight mutants apply; every applicable mutant was killed, 33 of 33); K policy (bucket `encryption = "none"` passed policy on G2 and G3).

## Post-hoc changes (run 14), each labelled in code

1. Cost: a unit-multiplier rule (a change that triples the count of a priced resource and adds at least three gets attention whatever the dollars). C2 then flagged; 14 of 14 seeded, 0 of 46 clean, 23.3%.
2. Policy: `bucket-unencrypted`. Security mutants then all killed by policy.
3. Blast radius: hosted services set at distance 0 before expansion (labels only; no verdict changed). Comment pluralisation.
4. After the first live run: the catalogue given to the model now lists each module's `summary` output fields, and a test-stage refusal carries Terraform's diagnostic text instead of only lines containing "Error" or "fail".

J and K's first check are left failing as declared: the X12 stage is Terraform's own behaviour and better than the declared order; the K wording assumed all eight mutants apply.

## LIVE (claude-sonnet-5-5)

R (16:35 IST, 40 calls, 41,120 input and 19,084 output tokens). Diff only: 10 of 14 by keyword score, 2 clean PRs with attention findings; M1 and M2 got a generic "cannot tell what the upgrade changes, read the plan" attention, and the keyword score counted M2 because the warning listed backups among possibilities. Diff plus plan: 11 of 14, 0 clean with serious findings; named map_public_ip and flow_logs (M1), backup retention 35 to 7 and apply_immediately (M2). Missed in both: D1 and D2 (drift is not in the diff or the plan) and P2 (a missing owner tag; with the plan the model returned no findings at all). Hypotheses: R1 failed by keyword score, held on reading; R2 held; R3 failed (11 of 14).

L, first live run (16:35 IST): 4 of 8 passed, all four failures at the test stage on every attempt, all with database modules: the model asserted `summary.engine`, which the module does not output, and the platform's feedback dropped the line naming the attribute. 16 attempts, 66,663 input and 17,340 output tokens.

L, second live run after change 4 (16:42 IST): 8 of 8 passed, 5 on the first attempt, 11 attempts, 88.8 seconds, 46,573 input and 13,707 output tokens. G7 (public bucket): the model wrote a private bucket and said why; hypothesis L1 failed. G8 (password): left unset, said the password should be treated as exposed. No raw resources (L2 held). The model's own tests killed 22 of 36 applicable mutants (scripted tests: 33 of 33); they assert what was asked and not the safe defaults. Backup retention cut to one day survived both tests and policy on three environments (no policy covers retention). Read list 0% to 20% of main.tf lines.

Tests: 951 (38 new).
