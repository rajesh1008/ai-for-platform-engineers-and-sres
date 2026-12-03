#!/bin/sh
# Long-context variant for the Chapter 17 a1 contexts (about 107k tokens): 114,688-token context,
# K and V cache quantised to q4_0 (flash attention on) so the cache fits in the box's memory.
D=/workspace/tmp-sre-book/local-llm
cd "$D"
nohup "$D/llama-b12441/llama-server" -m "$D/models/Qwen3-4B-Instruct-2507-Q4_K_M.gguf" \
  --alias Qwen3-4B-Instruct-2507-Q4_K_M --host 127.0.0.1 --port 8088 \
  -c 114688 -np 1 -t 8 --jinja --temp 0 --cache-ram 0 -fa on --cache-type-k q4_0 --cache-type-v q4_0 > "$D/server-long.log" 2>&1 &
echo $! > "$D/server.pid"
