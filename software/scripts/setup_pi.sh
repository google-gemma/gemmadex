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

# One-shot, idempotent GemmaDex software setup for Raspberry Pi OS (64-bit) on a Pi 5.
#
#   bash software/scripts/setup_pi.sh                     # apt + venv + llama.cpp + config + units
#   bash software/scripts/setup_pi.sh --configure-boot    # also edit /boot/firmware/config.txt
#   bash software/scripts/setup_pi.sh --download-models   # also fetch models (~7 GB)
#   bash software/scripts/setup_pi.sh --enable-services   # also enable + start the systemd user units
#   bash software/scripts/setup_pi.sh --skip-apt --skip-llama   # re-run only the Python/config steps
#
# Everything is installed for the current user; nothing depends on a specific
# user name. Paths can be overridden with the environment variables documented
# in software/README.md (GEMMADEX_DATA_DIR, GEMMADEX_MODELS_DIR, GEMMADEX_VENV, ...).

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SOFTWARE_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
REPO_DIR="$(cd "$SOFTWARE_DIR/.." && pwd)"

DATA_DIR="${GEMMADEX_DATA_DIR:-${XDG_DATA_HOME:-$HOME/.local/share}/gemmadex}"
MODELS_DIR="${GEMMADEX_MODELS_DIR:-$DATA_DIR/models}"
KB_DIR="${GEMMADEX_KB_DIR:-$DATA_DIR/knowledge_base}"
VENV="${GEMMADEX_VENV:-$HOME/.venvs/gemmadex}"
CONFIG_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/gemmadex"
ENV_FILE="$CONFIG_DIR/gemmadex.env"
LLAMA_TAG="${LLAMA_CPP_TAG:-b10672}"   # llama.cpp release used for on-device testing
LLAMA_SRC="$DATA_DIR/llama.cpp"

DO_APT=1; DO_LLAMA=1; DO_BOOT=0; DO_MODELS=0; DO_ENABLE=0
for arg in "$@"; do
  case "$arg" in
    --skip-apt) DO_APT=0 ;;
    --skip-llama) DO_LLAMA=0 ;;
    --configure-boot) DO_BOOT=1 ;;
    --download-models) DO_MODELS=1 ;;
    --enable-services) DO_ENABLE=1 ;;
    -h|--help) sed -n '16,26p' "$0"; exit 0 ;;
    *) echo "Unknown option: $arg" >&2; exit 2 ;;
  esac
done

step() { printf '\n=== %s ===\n' "$*"; }

if [ "$(uname -m)" != "aarch64" ]; then
  echo "Note: this script targets Raspberry Pi OS 64-bit (aarch64); continuing on $(uname -m)."
fi

# 1. System packages --------------------------------------------------------
if [ "$DO_APT" = "1" ]; then
  step "1/6 apt packages"
  sudo apt-get update
  sudo apt-get install -y --no-install-recommends \
    git curl wget ca-certificates build-essential cmake pkg-config \
    python3 python3-venv python3-dev python3-pip \
    python3-picamera2 rpicam-apps libcap-dev \
    python3-lgpio gpiod \
    alsa-utils pipewire-bin libportaudio2 libsndfile1 ffmpeg \
    espeak-ng zim-tools \
    fonts-dejavu-core fonts-liberation fonts-noto-mono
else
  step "1/6 apt packages (skipped)"
fi

# 2. Python virtual environment ---------------------------------------------
step "2/6 Python venv: $VENV"
if [ ! -x "$VENV/bin/python3" ]; then
  mkdir -p "$(dirname "$VENV")"
  # --system-site-packages exposes apt's python3-picamera2 / libcamera bindings.
  python3 -m venv --system-site-packages "$VENV"
fi
"$VENV/bin/python3" -m pip install --upgrade pip wheel
"$VENV/bin/python3" -m pip install -r "$SOFTWARE_DIR/requirements.txt"

# 3. llama.cpp (llama-server) ------------------------------------------------
if [ "$DO_LLAMA" = "1" ]; then
  step "3/6 llama.cpp $LLAMA_TAG"
  if [ ! -d "$LLAMA_SRC/.git" ]; then
    git clone --depth 1 --branch "$LLAMA_TAG" https://github.com/ggml-org/llama.cpp "$LLAMA_SRC"
  else
    git -C "$LLAMA_SRC" fetch --depth 1 origin "refs/tags/$LLAMA_TAG:refs/tags/$LLAMA_TAG"
    git -C "$LLAMA_SRC" checkout -q "$LLAMA_TAG"
  fi
  cmake -S "$LLAMA_SRC" -B "$LLAMA_SRC/build" -DCMAKE_BUILD_TYPE=Release -DLLAMA_CURL=OFF
  cmake --build "$LLAMA_SRC/build" --config Release -j "$(nproc)" --target llama-server
  mkdir -p "$HOME/.local/bin"
  ln -sf "$LLAMA_SRC/build/bin/llama-server" "$HOME/.local/bin/llama-server"
  echo "llama-server -> $HOME/.local/bin/llama-server"
else
  step "3/6 llama.cpp (skipped)"
fi

# 4. Configuration file -------------------------------------------------------
step "4/6 config: $ENV_FILE"
mkdir -p "$CONFIG_DIR" "$MODELS_DIR" "$KB_DIR"
if [ ! -f "$ENV_FILE" ]; then
  cat > "$ENV_FILE" <<EOF
# GemmaDex environment (read by software/scripts/start_*.sh and the systemd user units).
# See software/README.md, "Configuration".
GEMMADEX_HOME=$REPO_DIR
GEMMADEX_VENV=$VENV
GEMMADEX_DATA_DIR=$DATA_DIR
GEMMADEX_MODELS_DIR=$MODELS_DIR
GEMMADEX_KB_DIR=$KB_DIR
GEMMADEX_LLAMA_URL=http://127.0.0.1:8080
# Web HUD bind address. 127.0.0.1 = this device only. 0.0.0.0 exposes an
# unauthenticated API to your whole network.
GEMMADEX_BIND_HOST=127.0.0.1
GEMMADEX_PORT=8000
# Live Wikipedia lookups when online (0 = offline only).
GEMMADEX_ALLOW_NETWORK=0
GEMMADEX_GEO_MODE=ranking
EOF
  echo "wrote $ENV_FILE"
else
  echo "kept existing $ENV_FILE"
fi

# 5. systemd user units -------------------------------------------------------
step "5/6 systemd user units"
UNIT_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user"
mkdir -p "$UNIT_DIR"
for unit in gemmadex-llama.service gemmadex.service gemmadex-dashboard.service; do
  sed "s#@GEMMADEX_HOME@#$REPO_DIR#g" "$SOFTWARE_DIR/systemd/$unit" > "$UNIT_DIR/$unit"
  echo "installed $UNIT_DIR/$unit"
done
if command -v systemctl >/dev/null 2>&1; then
  systemctl --user daemon-reload || true
  if [ "$DO_ENABLE" = "1" ]; then
    systemctl --user enable --now gemmadex-llama.service gemmadex.service
    # Keep user services running without an interactive login (headless boots).
    sudo loginctl enable-linger "$USER" || true
  fi
fi

# 6. Optional steps -----------------------------------------------------------
step "6/6 optional steps"
if [ "$DO_BOOT" = "1" ]; then
  bash "$SCRIPT_DIR/configure_pi_boot.sh"
fi
if [ "$DO_MODELS" = "1" ]; then
  GEMMADEX_DATA_DIR="$DATA_DIR" GEMMADEX_MODELS_DIR="$MODELS_DIR" GEMMADEX_KB_DIR="$KB_DIR" \
    "$VENV/bin/python3" "$SCRIPT_DIR/download_models.py"
fi

cat <<EOF

Done. Next steps:
  1. Boot config (once, then reboot):   bash $SCRIPT_DIR/configure_pi_boot.sh
  2. Models (~7 GB):                     $VENV/bin/python3 $SCRIPT_DIR/download_models.py
  3. BioCLIP 2 ONNX export (once):       see software/README.md, "Models"
  4. Check everything:                   $VENV/bin/python3 $SOFTWARE_DIR/gemmadex_doctor.py
  5. Start on boot:                      systemctl --user enable --now gemmadex-llama gemmadex
     Web HUD (optional):                 systemctl --user enable --now gemmadex-dashboard
EOF
