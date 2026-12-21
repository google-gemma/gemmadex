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

# Starts the handheld UI on the main (DSI) display + memory display + GPIO deck.
#
#   bash software/scripts/start_gui.sh            # full-screen on the device (--dsi)
#   bash software/scripts/start_gui.sh --help     # other modes (desktop window, frame render)

set -euo pipefail

SOFTWARE_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
ENV_FILE="${GEMMADEX_ENV_FILE:-${XDG_CONFIG_HOME:-$HOME/.config}/gemmadex/gemmadex.env}"
# shellcheck disable=SC1090
[ -f "$ENV_FILE" ] && set -a && . "$ENV_FILE" && set +a
# shellcheck disable=SC1091
[ -f /tmp/gemmadex_models.env ] && . /tmp/gemmadex_models.env

export XDG_RUNTIME_DIR="${XDG_RUNTIME_DIR:-/run/user/$(id -u)}"
export WAYLAND_DISPLAY="${WAYLAND_DISPLAY:-wayland-0}"

VENV="${GEMMADEX_VENV:-$HOME/.venvs/gemmadex}"
PY="$VENV/bin/python3"
[ -x "$PY" ] || PY="$(command -v python3)"

cd "$SOFTWARE_DIR"
if [ "$#" -eq 0 ]; then
    set -- --dsi
fi
exec "$PY" gemmadex_gui.py "$@"
