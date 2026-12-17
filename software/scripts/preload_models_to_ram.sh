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

# ==============================================================================
# GemmaDex: optional RAM model preload & page-cache warmer (Raspberry Pi 5, 16 GB)
#
# Avoids slow first reads from USB storage by loading the hot GGUF + ONNX + NPY
# model files from GEMMADEX_MODELS_DIR into /dev/shm tmpfs (or the Linux page
# cache) once at boot. Engines look in GEMMADEX_MODEL_ROOT (/dev/shm/gemmadex_models)
# before GEMMADEX_MODELS_DIR, so this step is purely a speed-up.
#
# Usage:
#   bash scripts/preload_models_to_ram.sh --mode auto
#   bash scripts/preload_models_to_ram.sh --mode shm
#   bash scripts/preload_models_to_ram.sh --mode pagecache
#   bash scripts/preload_models_to_ram.sh --status
#   bash scripts/preload_models_to_ram.sh --dry-run
# ==============================================================================

set -euo pipefail

MODE="auto"
DRY_RUN=0
SHM_TARGET="${GEMMADEX_MODEL_ROOT:-/dev/shm/gemmadex_models}"
ENV_OUT="${GEMMADEX_ENV_OUT:-/tmp/gemmadex_models.env}"
SAFETY_HEADROOM_MB=3500

while [[ $# -gt 0 ]]; do
    case "$1" in
        --mode)
            MODE="${2:-auto}"
            shift 2
            ;;
        --status)
            MODE="status"
            shift
            ;;
        --dry-run)
            DRY_RUN=1
            shift
            ;;
        --target)
            SHM_TARGET="$2"
            shift 2
            ;;
        *)
            echo "Unknown option: $1" >&2
            exit 2
            ;;
    esac
done

detect_ram_mb() {
    if [[ -r /proc/meminfo ]]; then
        local total_kb avail_kb
        total_kb=$(awk '/^MemTotal:/ {print $2}' /proc/meminfo)
        avail_kb=$(awk '/^MemAvailable:/ {print $2}' /proc/meminfo)
        echo "$((total_kb / 1024)) $((avail_kb / 1024))"
    elif command -v sysctl >/dev/null 2>&1; then
        local total_bytes
        total_bytes=$(sysctl -n hw.memsize 2>/dev/null || echo 17179869184)
        local total_mb=$((total_bytes / 1048576))
        echo "$total_mb $((total_mb * 3 / 4))"
    else
        echo "16384 12000"
    fi
}

detect_shm_free_mb() {
    local check_dir="/dev/shm"
    if [[ ! -d "$check_dir" ]]; then
        check_dir="/tmp"
    fi
    df -Pm "$check_dir" 2>/dev/null | awk 'NR==2 {print $4}' || echo 0
}

find_first_existing() {
    for candidate in "$@"; do
        if [[ -n "$candidate" && -f "$candidate" ]]; then
            echo "$candidate"
            return 0
        fi
    done
    return 1
}

find_first_dir() {
    for candidate in "$@"; do
        if [[ -n "$candidate" && -d "$candidate" ]]; then
            echo "$candidate"
            return 0
        fi
    done
    return 1
}

read -r TOTAL_RAM_MB AVAIL_RAM_MB < <(detect_ram_mb)
SHM_FREE_MB=$(detect_shm_free_mb)

# Resolve source model locations (see software/config.py)
DATA_DIR="${GEMMADEX_DATA_DIR:-${XDG_DATA_HOME:-$HOME/.local/share}/gemmadex}"
MODELS_DIR="${GEMMADEX_MODELS_DIR:-$DATA_DIR/models}"

GEMMA_SRC=$(find_first_existing \
    "${MODEL_PATH:-}" \
    "$MODELS_DIR/gemma/gemma-4-E2B_q4_0-it.gguf" \
    "$MODELS_DIR/gemma/gemma-4-E2B-it-Q4_0.gguf" \
    || true)

MMPROJ_SRC=""
if [[ "${ENABLE_MMPROJ:-0}" == "1" ]]; then
    MMPROJ_SRC=$(find_first_existing \
        "${MMPROJ_PATH:-}" \
        "$MODELS_DIR/gemma/gemma-4-E2B-it-mmproj.gguf" \
        || true)
fi

PERCH_SRC_DIR=$(find_first_dir \
    "${PERCH_DIR:-}" \
    "$MODELS_DIR/perch" \
    || true)

BIOCLIP_SRC_DIR=$(find_first_dir \
    "${BIOCLIP_DIR:-}" \
    "$MODELS_DIR/bioclip" \
    || true)

PIPER_SRC=$(find_first_existing \
    "${PIPER_MODEL:-}" \
    "$MODELS_DIR/piper/en_US-bryce-medium.onnx" \
    || true)

file_size_mb() {
    if [[ -n "${1:-}" && -f "$1" ]]; then
        local bytes
        bytes=$(wc -c < "$1" | tr -d ' ')
        echo "$(( (bytes + 1048575) / 1048576 ))"
    else
        echo 0
    fi
}

REQ_MB=0
for f in "$GEMMA_SRC" "$MMPROJ_SRC" "$PIPER_SRC" \
         "${PERCH_SRC_DIR:+$PERCH_SRC_DIR/perch_v2.onnx}" \
         "${BIOCLIP_SRC_DIR:+$BIOCLIP_SRC_DIR/bioclip2_image_int8.onnx}" \
         "${BIOCLIP_SRC_DIR:+$BIOCLIP_SRC_DIR/full/txt_emb_bioclip-2.npy}"; do
    if [[ -n "$f" && -f "$f" ]]; then
        REQ_MB=$(( REQ_MB + $(file_size_mb "$f") ))
    fi
done

echo "================================================================"
echo "GemmaDex RAM preloader (${MODE})"
echo "   System RAM : ${TOTAL_RAM_MB} MB total | ${AVAIL_RAM_MB} MB available"
echo "   tmpfs free : ${SHM_FREE_MB} MB (${SHM_TARGET})"
echo "   Hot weights: ${REQ_MB} MB discovered on storage"
echo "================================================================"

if [[ "$MODE" == "status" ]]; then
    echo "   Gemma GGUF : ${GEMMA_SRC:-not-found}"
    echo "   Perch dir  : ${PERCH_SRC_DIR:-not-found}"
    echo "   BioCLIP dir: ${BIOCLIP_SRC_DIR:-not-found}"
    echo "   Piper ONNX : ${PIPER_SRC:-not-found}"
    if [[ -d "$SHM_TARGET" ]]; then
        du -sh "$SHM_TARGET" 2>/dev/null || true
    fi
    exit 0
fi

# Choose strategy when MODE=auto
SELECTED_MODE="$MODE"
if [[ "$SELECTED_MODE" == "auto" ]]; then
    if [[ "$TOTAL_RAM_MB" -ge 12000 ]] && \
       [[ "$AVAIL_RAM_MB" -ge $((REQ_MB + SAFETY_HEADROOM_MB)) ]] && \
       [[ "$SHM_FREE_MB" -ge $((REQ_MB + 256)) ]] && \
       [[ -d "/dev/shm" ]]; then
        SELECTED_MODE="shm"
    else
        SELECTED_MODE="pagecache"
    fi
fi
echo "⚡ Selected strategy: ${SELECTED_MODE}"

copy_atomic() {
    local src="$1"
    local dst="$2"
    if [[ ! -f "$src" ]]; then
        return 0
    fi
    if [[ "$DRY_RUN" == "1" ]]; then
        echo "   [dry-run] copy $src -> $dst"
        return 0
    fi
    mkdir -p "$(dirname "$dst")"
    local src_sz dst_sz
    src_sz=$(wc -c < "$src" | tr -d ' ')
    dst_sz=0
    if [[ -f "$dst" ]]; then
        dst_sz=$(wc -c < "$dst" | tr -d ' ')
    fi
    if [[ "$src_sz" == "$dst_sz" && "$src_sz" -gt 0 ]]; then
        echo "   ✓ already in RAM tmpfs: $(basename "$dst") ($((src_sz / 1048576)) MB)"
        return 0
    fi
    echo "   -> streaming $(basename "$src") ($((src_sz / 1048576)) MB) into RAM tmpfs..."
    cp "$src" "${dst}.part"
    mv "${dst}.part" "$dst"
}

warm_pagecache_file() {
    local src="$1"
    if [[ -z "$src" || ! -f "$src" ]]; then
        return 0
    fi
    local sz_mb
    sz_mb=$(file_size_mb "$src")
    if [[ "$DRY_RUN" == "1" ]]; then
        echo "   [dry-run] warm pagecache: $src (${sz_mb} MB)"
        return 0
    fi
    echo "   -> warming VFS page cache: $(basename "$src") (${sz_mb} MB)..."
    python3 - "$src" <<'PY'
import mmap, os, sys
path = sys.argv[1]
with open(path, "rb") as f:
    fd = f.fileno()
    length = os.fstat(fd).st_size
    if length == 0:
        sys.exit(0)
    if hasattr(os, "posix_fadvise") and hasattr(os, "POSIX_FADV_WILLNEED"):
        try:
            os.posix_fadvise(fd, 0, length, os.POSIX_FADV_WILLNEED)
        except OSError:
            pass
    # Touch sequential 4 MB strides to fault entire weight file into LPDDR4X RAM
    step = 4 * 1024 * 1024
    with mmap.mmap(fd, 0, access=mmap.ACCESS_READ) as mm:
        acc = 0
        for offset in range(0, length, step):
            acc ^= mm[offset]
        acc ^= mm[length - 1]
PY
}

t_start=$(date +%s)

if [[ "$SELECTED_MODE" == "shm" ]]; then
    if [[ -n "$GEMMA_SRC" ]]; then
        copy_atomic "$GEMMA_SRC" "$SHM_TARGET/gemma/$(basename "$GEMMA_SRC")"
    fi
    if [[ -n "$MMPROJ_SRC" ]]; then
        copy_atomic "$MMPROJ_SRC" "$SHM_TARGET/gemma/$(basename "$MMPROJ_SRC")"
    fi
    if [[ -n "$PERCH_SRC_DIR" ]]; then
        for pf in perch_v2.onnx labels.csv perch_v2_ebird_classes.csv; do
            if [[ -f "$PERCH_SRC_DIR/$pf" ]]; then
                copy_atomic "$PERCH_SRC_DIR/$pf" "$SHM_TARGET/perch/$pf"
            fi
        done
    fi
    if [[ -n "$BIOCLIP_SRC_DIR" ]]; then
        for of in bioclip2_image_int8.onnx bioclip2_image_fp32.onnx bioclip2_image_fp32.onnx.data; do
            if [[ -f "$BIOCLIP_SRC_DIR/$of" ]]; then
                copy_atomic "$BIOCLIP_SRC_DIR/$of" "$SHM_TARGET/bioclip/$of"
            fi
        done
        if [[ -f "$BIOCLIP_SRC_DIR/logit_scale.txt" ]]; then
            copy_atomic "$BIOCLIP_SRC_DIR/logit_scale.txt" "$SHM_TARGET/bioclip/logit_scale.txt"
        fi
        for bf in txt_emb_bioclip-2.json txt_emb_bioclip-2.npy; do
            if [[ -f "$BIOCLIP_SRC_DIR/full/$bf" ]]; then
                copy_atomic "$BIOCLIP_SRC_DIR/full/$bf" "$SHM_TARGET/bioclip/full/$bf"
            fi
        done
    fi
    if [[ -n "$PIPER_SRC" ]]; then
        copy_atomic "$PIPER_SRC" "$SHM_TARGET/piper/$(basename "$PIPER_SRC")"
        if [[ -f "${PIPER_SRC}.json" ]]; then
            copy_atomic "${PIPER_SRC}.json" "$SHM_TARGET/piper/$(basename "$PIPER_SRC").json"
        fi
    fi

    if [[ "$DRY_RUN" == "0" ]]; then
        cat > "$ENV_OUT" <<EOF
export GEMMADEX_MODEL_ROOT="$SHM_TARGET"
export PERCH_DIR="$SHM_TARGET/perch"
export PIPER_MODEL="$SHM_TARGET/piper/$(basename "${PIPER_SRC:-en_US-bryce-medium.onnx}")"
EOF
        if [[ -n "$GEMMA_SRC" ]]; then
            echo "export MODEL_PATH=\"$SHM_TARGET/gemma/$(basename "$GEMMA_SRC")\"" >> "$ENV_OUT"
        fi
    fi
else
    warm_pagecache_file "$GEMMA_SRC"
    warm_pagecache_file "$MMPROJ_SRC"
    warm_pagecache_file "${PERCH_SRC_DIR:+$PERCH_SRC_DIR/perch_v2.onnx}"
    warm_pagecache_file "${BIOCLIP_SRC_DIR:+$BIOCLIP_SRC_DIR/bioclip2_image_int8.onnx}"
    warm_pagecache_file "${BIOCLIP_SRC_DIR:+$BIOCLIP_SRC_DIR/full/txt_emb_bioclip-2.npy}"
    warm_pagecache_file "$PIPER_SRC"
fi

t_end=$(date +%s)
echo "✅ RAM preload complete in $((t_end - t_start))s (mode=${SELECTED_MODE})."
