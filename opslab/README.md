# opslab

The build for *AI for Platform Engineers and SREs*. Chapter 1 ships v0: a read-only triage agent whose every tool call passes through the Authority Matrix and lands in the Action Record.

- `config/authority.yaml`: the Authority Matrix (tiers 1 to 4; never-list).
- `config/prices.yaml`: dated price placeholders.
- `data/incident-0412.json`: a synthetic Kestrel incident, including an event message carrying an injected instruction.
- `make test`: contract tests, including the forbidden-action test and the write-access failure injection.
- `make run-scripted`: no API call.
- `make run-live`: one real model run; expected output committed in `../ch01/expected-output.txt`.

Later chapters add `kind`, Terraform, OpenTelemetry tracing (GenAI semantic conventions: `invoke_agent`, `execute_tool`) and the 60-service synthetic estate.
