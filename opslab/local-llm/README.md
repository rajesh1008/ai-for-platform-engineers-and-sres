# Local model for the live steps (16 November 2026)

- Runtime: llama.cpp `llama-server` build b12441 (commit 164ab018f), prebuilt `llama-b12441-bin-ubuntu-x64.tar.gz` from the ggml-org/llama.cpp GitHub release, run as a user process.
- Model: Qwen3-4B-Instruct-2507, GGUF quantisation Q4_K_M, file `Qwen3-4B-Instruct-2507-Q4_K_M.gguf` from huggingface.co/unsloth/Qwen3-4B-Instruct-2507-GGUF (2,497,281,120 bytes; SHA-256 in `MODEL-SHA256`).
- Machine: 8 CPU cores, no GPU. `serve.sh`: 16,384-token context, one slot, 8 threads, `--jinja` (tool calling via the model's chat template), temperature 0. The client (`opslab/model.py`, `LocalOpenAIClient`) also sends temperature 0 and seed 2026.
- Measured speed (from the server logs of the runs): prompt processing about 230 tokens a second at 1,400 to 1,500 tokens, 127 at 4,600 to 6,100, 99 at 10,178 (that prompt took about 103 seconds); generation median 15.4 tokens a second (maximum 20, 194 calls logged).
- `serve-long.sh`: the 114,688-token variant tried for the Chapter 17 a1 contexts (q4_0 KV cache, flash attention); too slow on this machine (see `04-code/ch17/live-a1-long-context-attempt.md`).
- Run a chapter: start the server, then `make run-chNN-local` in `04-code/opslab`. No key is used.
