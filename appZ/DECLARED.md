# Appendix Z lab: declared before any Appendix Z code

Written at 19:06 IST on 03 December 2026, before `register_z.py`, `appZ.py`, or `tests/test_appZ.py` existed. What existed: the `opslab` companion repository (`04-code/ch01`..`ch30`, `04-code/appS`..`appY`, `04-code/opslab/`), `KNOWN_ISSUES.md`, `RESEARCH_REGISTER.jsonl`, and the unpacked EPUB XHTML chapters (`02-manuscript/epub-unpacked/EPUB/text/`). Nothing below may be edited after the first run except by an appended, timestamped amendment (timestamps from `date`).

**Disclosure of what I looked at before declaring.** I read `KNOWN_ISSUES.md`, `STATE.md`, `MASTER_PLAN.md`, and the directory listing of `04-code/`. I have **not** created or run any Appendix Z audit script before writing and hashing this declaration.

## What is real and what is not
- **Nothing touches external networks, live APIs, DOI resolvers, or live clusters.** CPU only; Python standard library only.
- **Counted from files (real static verification):** Companion repository artifact inventory and SHA-256 manifest (Z1), 6-tier evidence register schema & completeness check (Z2), automated scan of historical C045 discrepancy markers across fixtures and chapters (Z3), and kept-failing test honesty registry audit across `DECLARED.md` and `tests/test_*.py` (Z4).
- **Measured locally:** Platform/hardware capability inventory (OS, architecture, Python version, local tool availability, absence of discrete CUDA/ROCm GPU) (Z5), and zero-network determinism with `socket.socket` disabled (Z6).

## Declared checks (6)

- **Z1 Companion lab artifact & SHA-256 manifest audit (counted from files).**
  Scans `04-code/ch01`..`ch30` and `04-code/appS`..`appY`, recording exact file counts, `DECLARED.md` presence, `report.json` presence, and SHA-256 hashes of every `report.json` and `DECLARED.md`. Requires 100% of Parts IX–X (`ch25`–`ch30`) and Appendices (`appS`–`appY`) to carry a non-empty `DECLARED.md`.

- **Z2 Six-tier research & experimental evidence register integrity (counted from canonical ledger).**
  Validates a structured register of at least 40 canonical research, standard, benchmark, and experimental entries spanning Chapters 1–30 and Appendices S–Z. Every entry must specify: `id`, `title`, `authors_or_org`, `year`, `scope_chapters`, `evidence_tier` (strict integer `1..6`), `limitations`, and `verification_status`. Zero entries may claim Tier 1 (`Independently measured`) for live GPU hardware or unexecuted external benchmarks.

- **Z3 Historical C045 discrepancy audit (`KNOWN_ISSUES.md` items 1–6, counted from files).**
  Searches both `04-code/` fixtures and unpacked EPUB chapters for the six recorded historical C045 editorial discrepancies (`7,367` raw-context token count, `4` vs `3` late query refusals, `38.0` vs `38.1` time estimate, shadow agreement denominators, hourly Bound / concurrent budget reservations, and research range vs table discrepancies). Records exact file hits and classifies each honestly as `RESOLVED_FROM_FIXTURE` or `QUALIFIED_REQUIRES_DISCLOSURE` without fabricating missing fixture evidence.

- **Z4 Kept-failing honesty registry audit (counted from files).**
  Verifies that every declared kept-failing check across Parts IX–X and Appendices V–Y (`ch25`, `ch27`, `ch29`, `ch30`, `appV`, `appW`, `appX`, `appY`) is explicitly documented in its corresponding `DECLARED.md` and guarded in `tests/test_*.py`.

- **Z5 Hardware & execution-environment disclosure (measured).**
  Records OS, CPU architecture, Python version, GPU availability (explicitly verifying whether discrete CUDA/ROCm exists), and confirms that all Appendix S–Y checks run cleanly on CPU without fabricating GPU or live-cluster telemetry.

- **Z6 Zero side effects & deterministic reproducibility (measured).**
  `register_z.py` and `appZ.py` import no `socket`, `subprocess`, `urllib`, `http`, or `requests`. Runs with `socket.socket` monkey-patched to raise `RuntimeError` and verifies bit-identical report structure across consecutive runs.
