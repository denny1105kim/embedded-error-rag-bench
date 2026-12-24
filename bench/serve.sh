#!/usr/bin/env bash
# Ollama server used for the benchmark, the same settings on both devices.
#   - one model in memory, one request at a time (no parallel slots)
#   - models stay loaded between requests (no reload inside a run)
#   - llama.cpp prompt cache off, so every request pays its full prompt cost
# A separate port keeps it apart from any system-wide Ollama service.
export OLLAMA_HOST="${OLLAMA_HOST:-127.0.0.1:11435}"
export OLLAMA_KEEP_ALIVE=-1
export OLLAMA_NUM_PARALLEL=1
export OLLAMA_MAX_LOADED_MODELS=1
export LLAMA_ARG_CACHE_RAM=0
[ -n "$OLLAMA_MODELS" ] && export OLLAMA_MODELS
exec ollama serve
