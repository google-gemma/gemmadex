#!/usr/bin/env bash
# Copyright 2026 Google LLC
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     https://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

# Starts llama.cpp's llama-server with Gemma 4 E2B (text-only by default).
#
#   bash software/scripts/start_llama_server.sh
#
# Environment (all optional; see software/README.md):
#   GEMMADEX_MODELS_DIR   model root (default ~/.local/share/gemmadex/models)
#   MODEL_PATH            explicit GGUF path
#   ENABLE_MMPROJ=1       also load the vision projector (not needed: BioCLIP 2 does visual ID)
#   LLAMA_SERVER_BIN      llama-server binary (default: first on PATH, then ~/.local/bin)
#   LLAMA_HOST / LLAMA_PORT  bind address (default 127.0.0.1:8080; keep it on loopback)
#   LLAMA_THREADS         CPU threads (default 4 = Pi 5 Cortex-A76 cores)
#   LOCK_IN_RAM=1         pass --mlock when the system has >= 12 GB RAM

set -euo pipefail

ENV_FILE="${GEMMADEX_ENV_FILE:-${XDG_CONFIG_HOME:-$HOME/.config}/gemmadex/gemmadex.env}"
# shellcheck disable=SC1090
[ -f "$ENV_FILE" ] && set -a && . "$ENV_FILE" && set +a
# Written by preload_models_to_ram.sh when models were copied to /dev/shm.
# shellcheck disable=SC1091
[ -f /tmp/gemmadex_models.env ] && . /tmp/gemmadex_models.env

DATA_DIR="${GEMMADEX_DATA_DIR:-${XDG_DATA_HOME:-$HOME/.local/share}/gemmadex}"
MODELS_DIR="${GEMMADEX_MODELS_DIR:-$DATA_DIR/models}"
SHM_ROOT="${GEMMADEX_MODEL_ROOT:-/dev/shm/gemmadex_models}"

if [ -z "${MODEL_PATH:-}" ] || [ ! -f "${MODEL_PATH}" ]; then
    MODEL_PATH=""
    for candidate in \
        "$SHM_ROOT/gemma/gemma-4-E2B_q4_0-it.gguf" \
        "$MODELS_DIR/gemma/gemma-4-E2B_q4_0-it.gguf" \
        "$MODELS_DIR/gemma/gemma-4-E2B-it-Q4_0.gguf"; do
        if [ -f "$candidate" ]; then
            MODEL_PATH="$candidate"
            break
        fi
    done
fi

if [ -z "$MODEL_PATH" ]; then
    echo "Error: Gemma 4 E2B GGUF not found under $MODELS_DIR/gemma" >&2
    echo "Run: python3 software/scripts/download_models.py --only gemma" >&2
    exit 1
fi

BIN="${LLAMA_SERVER_BIN:-$(command -v llama-server || true)}"
if [ -z "$BIN" ] && [ -x "$HOME/.local/bin/llama-server" ]; then
    BIN="$HOME/.local/bin/llama-server"
fi
if [ -z "$BIN" ]; then
    echo "Error: llama-server not found. Run software/scripts/setup_pi.sh (builds llama.cpp)." >&2
    exit 1
fi
# Shared libraries live next to the binary in a CMake build tree.
export LD_LIBRARY_PATH="$(dirname "$BIN"):${LD_LIBRARY_PATH:-}"

EXTRA_ARGS=()
if [ "${ENABLE_MMPROJ:-0}" = "1" ]; then
    MMPROJ_PATH="${MMPROJ_PATH:-$MODELS_DIR/gemma/gemma-4-E2B-it-mmproj.gguf}"
    [ -f "$SHM_ROOT/gemma/gemma-4-E2B-it-mmproj.gguf" ] && MMPROJ_PATH="$SHM_ROOT/gemma/gemma-4-E2B-it-mmproj.gguf"
    if [ ! -f "$MMPROJ_PATH" ]; then
        echo "Error: ENABLE_MMPROJ=1 but $MMPROJ_PATH is missing" >&2
        exit 1
    fi
    EXTRA_ARGS+=(--mmproj "$MMPROJ_PATH")
fi

if [ "${LOCK_IN_RAM:-1}" = "1" ] && [ -r /proc/meminfo ]; then
    TOTAL_KB=$(awk '/^MemTotal:/ {print $2}' /proc/meminfo)
    if [ "${TOTAL_KB:-0}" -ge 12000000 ]; then
        EXTRA_ARGS+=(--mlock)
    fi
fi

HOST="${LLAMA_HOST:-127.0.0.1}"
PORT="${LLAMA_PORT:-8080}"
THREADS="${LLAMA_THREADS:-4}"

echo "llama-server: $BIN"
echo "model:        $MODEL_PATH"
echo "listen:       http://$HOST:$PORT  (threads=$THREADS ${EXTRA_ARGS[*]:-})"

exec "$BIN" \
    -m "$MODEL_PATH" \
    "${EXTRA_ARGS[@]}" \
    --host "$HOST" \
    --port "$PORT" \
    -c 2048 \
    -t "$THREADS" \
    -b 512 \
    -ub 256 \
    -np 1 \
    -fa on \
    --cache-reuse 32 \
    --reasoning-budget 0 \
    --log-disable
