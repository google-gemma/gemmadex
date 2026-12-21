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

"""Test isolation: every run uses a throwaway data dir, offline mode and headless SDL.

Set before any GemmaDex module is imported so config.py never touches the real
~/.local/share/gemmadex (journal, captures, models) on a developer machine.
"""

import os
import sys
import tempfile
from pathlib import Path

_TMP = tempfile.mkdtemp(prefix="gemmadex_test_")
os.environ["GEMMADEX_DATA_DIR"] = _TMP
if os.environ.get("GEMMADEX_REAL_MODEL_TESTS") != "1":
    os.environ.pop("GEMMADEX_MODELS_DIR", None)
os.environ.pop("GEMMADEX_KB_DIR", None)
os.environ["GEMMADEX_MODEL_ROOT"] = os.path.join(_TMP, "no_ram_models")
os.environ["GEMMADEX_ALLOW_NETWORK"] = "0"
os.environ["GEMMADEX_LLAMA_URL"] = "http://127.0.0.1:9"  # nothing listens here: offline fallback paths
os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")

SOFTWARE_DIR = Path(__file__).resolve().parents[1]
if str(SOFTWARE_DIR) not in sys.path:
    sys.path.insert(0, str(SOFTWARE_DIR))
