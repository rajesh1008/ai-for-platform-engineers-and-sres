# Chapter 17 live L1, a1 contexts: long-context attempt (16 November 2026)

Local model: Qwen3-4B-Instruct-2507, GGUF Q4_K_M, llama.cpp llama-server b12441 (CPU, 8 cores).

1. 23:35 and 23:36 IST, server context 16,384 tokens: both a1 calls refused by the server with HTTP 400
   `exceed_context_size_error`. The server's own tokenizer counted the requests at 106,932 tokens
   (deploy regression) and 106,838 tokens (DNS failure). The lab's estimator counted 75,843 and 78,290.
   These rows are in `live-cache.jsonl` and `live-report.json` as returned.
2. 23:45 IST, retry with a 114,688-token context, flash attention on and the K and V cache quantised to
   q4_0 (the only setting whose cache fits in the machine's memory): prompt processing ran at 60 tokens a
   second for the first 2,048 tokens, 31 by 4,096 and about 12 for the chunk ending at 6,144, falling as the
   context grew (attention cost rises with position). Projected time for one 107k-token call: many hours.
   Stopped at 23:53 IST after 6,144 of 106,932 tokens. No answer was produced; nothing from this attempt
   is reported as a result. Trials per item were already one, so no reduction of trials was possible.
3. Fixed overhead measured afterwards (23:55 IST, not a result): system prompt, chat template and tool schema
   with a one-character message = 244 prompt tokens, against the estimator's 29 for the same text.
