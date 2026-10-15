#!/bin/sh
# Explicit one-time model download; the inference service itself has no egress.
set -eu
cd "$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)"

docker compose --profile ai-setup run --rm --no-deps --entrypoint /bin/sh ai-pull -eu -c '
  export OLLAMA_HOST=127.0.0.1:11434
  export OLLAMA_MODELS=/root/.ollama/models
  export OLLAMA_NO_CLOUD=1
  export OLLAMA_NUM_PARALLEL=1
  export OLLAMA_MAX_LOADED_MODELS=1
  model=qwen3:1.7b
  expected=8f68893c685c3ddff2aa3fffce2aa60a30bb2da65ca488b61fff134a4d1730e7
  # Ollama0.40.4 stores an authoritative v2 name and a separate legacy anchor.
  # The legacy anchor appends a GC-retention layer and has a different file hash.
  manifest="$OLLAMA_MODELS/blobs/sha256-$expected"
  named_manifest="$OLLAMA_MODELS/manifests-v2/ollama.com/library/qwen3/1.7b"
  server_pid=
  cleanup() {
    if [ -n "$server_pid" ]; then
      kill -KILL "$server_pid" 2>/dev/null || true
      wait "$server_pid" 2>/dev/null || true
    fi
  }
  trap cleanup EXIT
  trap "exit 130" INT
  trap "exit 143" TERM
  ollama serve >/tmp/ai-bootstrap-server.log 2>&1 &
  server_pid=$!
  if ! timeout 60 /bin/sh -c "until ollama list >/dev/null 2>&1; do sleep 1; done"; then
    printf "%s\n" "Local model bootstrap could not start Ollama within 60 seconds." >&2
    exit 1
  fi
  printf "%s\n" "Downloading the pinned local model qwen3:1.7b from the official registry (up to 30 minutes)."
  if ! timeout 1800 ollama pull "$model" >/tmp/ai-bootstrap-pull.log 2>&1; then
    printf "%s\n" "Local model download failed or timed out. Check registry connectivity and available disk space, then retry." >&2
    exit 1
  fi
  if [ ! -f "$manifest" ] || [ -L "$manifest" ]; then
    printf "%s\n" "Local model manifest is unavailable or unsafe." >&2
    exit 1
  fi
  if [ ! -L "$named_manifest" ] || [ "$(readlink -f "$named_manifest")" != "$manifest" ]; then
    printf "%s\n" "The installed model name does not reference the approved manifest blob." >&2
    exit 1
  fi
  actual=$(sha256sum "$manifest")
  actual=${actual%% *}
  if [ "$actual" != "$expected" ]; then
    printf "%s\n" "Local model digest differs from the approved pin. The inference adapter will reject this model." >&2
    exit 1
  fi
  printf "%s\n" "Verified qwen3:1.7b manifest SHA-256: $actual"
'
