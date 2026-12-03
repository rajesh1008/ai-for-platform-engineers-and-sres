#!/bin/sh
# llama.cpp llama-server b12441 (prebuilt ubuntu-x64 CPU build), user process, port 8088.
D=/workspace/tmp-sre-book/local-llm
cd "$D"
nohup "$D/llama-b12441/llama-server" -m "$D/models/Qwen3-4B-Instruct-2507-Q4_K_M.gguf" \
  --alias Qwen3-4B-Instruct-2507-Q4_K_M --host 127.0.0.1 --port 8088 \
  -c 16384 -np 1 -t 8 --jinja --temp 0 --cache-ram 0 > "$D/server.log" 2>&1 &
echo $! > "$D/server.pid"
