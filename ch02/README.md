# Chapter 2 lab outputs

Captured 10 November 2026 (IST). **Every output here is SCRIPTED or synthetic.** No live model call was made: the API key returned HTTP 400 "credit balance is too low" at 04:10 IST on 10 November 2026. `make run-ch02b-live` runs the same steps against the model when credit is available.

Run from `../opslab`:

```
make test          # 683 passed (make-test.txt)
make run-ch02a     # baseline, clean and with incidents closed without a cause
make run-ch02b     # Record v2 and the Replay Harness (scripted model)
```

## baseline/ (first movement)

`baseline-clean.json` and `baseline-closed-without-cause.json`, computed by `opslab.baseline` from a seeded synthetic quarter (`opslab.history`, seed 2026): 156 incidents, 123,000 alerts from 1,240 rules, 9,600 deploys, worklogs for 24 SREs. The generator is shaped to Kestrel's ledger, so the headline numbers are a Worked scenario. What the lab demonstrates is each metric computed two ways and the size of each trap.

## replay/ (second movement)

`report.json` holds steps A to G (see the docstring of `opslab/ch02b.py`). Step A reads Chapter 1's **real** live Records in `../ch01/second-movement/`; everything else is scripted.

- A: Chapter 1 Records, 88 gate decisions. Replayed per run: 88 of 88 agree. Replayed agent-wide in recorded-time order: 83 agree, 5 disagree (`post_incident_note` calls 7 to 11, denied by the six-per-hour Bound). The Bound counter lived in each run's matrix object; eleven notes were posted between 01:14:11 and 01:17:57 IST. Model steps: 57, replayable 0 (Chapter 1 kept `prompt_digest`, not the prompt).
- B: `triage-v2` scripted run, 18 lines, chain intact; full replay 9 of 9 steps agree with zero live model or estate calls; gate replay 8 of 8.
- C: what-if with `post_incident_note` at tier 2: first divergence at decision 7 (index 6), first model request mismatch at model step 8.
- D: one line deleted, detected at seq 6; one line edited, detected at seq 9.
- E: one model request removed from the BlobStore: replay refuses at step 3.
- F: reconciliation against the trace: clean run no findings; with the note's line lost, "writes: Record 0, trace 1".
- G: library 2.0.0 leaks a fake secret through `describe_pod`; the BlobStore and Record hold a redaction marker; full replay still 9 of 9.

## harness-history/

`report-first-run-str-serialisation.json`: the first run of the harness on an unchanged scripted run reported a request mismatch at model step 3. Cause: `agent_v2` passed tool results to the model as `str(out)` (Python dict order) while the BlobStore kept canonical sorted JSON, so the replayed request differed in key order. Fixed by sending canonical JSON. A second run then mismatched at step 5: the redaction of `FRAUD_API_TOKEN` inside the request text did not match the structural redaction of the tool result. Fixed by redacting JSON-quoted secrets in text the same way and leaving existing markers alone. Both fixes are in the code and tests.
