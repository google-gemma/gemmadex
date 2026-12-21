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

# Starts the browser HUD / JSON API (software/server.py).
#
#   bash software/scripts/start_web_server.sh            # http://127.0.0.1:8000
#   GEMMADEX_BIND_HOST=0.0.0.0 bash .../start_web_server.sh   # LAN (no authentication!)

set -euo pipefail

SOFTWARE_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
ENV_FILE="${GEMMADEX_ENV_FILE:-${XDG_CONFIG_HOME:-$HOME/.config}/gemmadex/gemmadex.env}"
# shellcheck disable=SC1090
[ -f "$ENV_FILE" ] && set -a && . "$ENV_FILE" && set +a
# shellcheck disable=SC1091
[ -f /tmp/gemmadex_models.env ] && . /tmp/gemmadex_models.env

VENV="${GEMMADEX_VENV:-$HOME/.venvs/gemmadex}"
PY="$VENV/bin/python3"
[ -x "$PY" ] || PY="$(command -v python3)"

cd "$SOFTWARE_DIR"
exec "$PY" server.py --host "${GEMMADEX_BIND_HOST:-127.0.0.1}" --port "${GEMMADEX_PORT:-8000}"
