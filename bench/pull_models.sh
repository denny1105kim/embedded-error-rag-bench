#!/usr/bin/env bash
# Pull the 13 models of the benchmark (Q4_K_M builds, about 52 GB in total).
export OLLAMA_HOST="${OLLAMA_HOST:-127.0.0.1:11435}"
for m in \
  ministral-3:8b-instruct-2512-q4_K_M granite4.2:8b-q4_K_M qwen3:8b gemma3n:e4b exaone3.5:7.8b \
  qwen2.5-coder:7b qwen3.5:4b gemma3:4b qwen3:4b-instruct-2507-q4_K_M phi4-mini:3.8b \
  ministral-3:3b-instruct-2512-q4_K_M granite4:micro-h qwen2.5-coder:3b; do
  for attempt in 1 2 3; do
    ollama pull "$m" >/dev/null 2>&1 && { echo "[ok] $m"; break; } || { echo "[retry $attempt] $m"; sleep 20; }
  done
done
ollama list
