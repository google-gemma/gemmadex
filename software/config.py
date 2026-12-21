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

"""Central path and runtime configuration for GemmaDex.

Every engine resolves its files through this module so that nothing depends on
a particular user name, mount point or drive. All values can be overridden with
environment variables (see software/README.md, "Configuration").

Layout under GEMMADEX_DATA_DIR (default: ~/.local/share/gemmadex):

    models/            downloaded or exported model files (GEMMADEX_MODELS_DIR)
      gemma/           Gemma 4 E2B GGUF (+ optional vision projector)
      bioclip/         BioCLIP 2 ONNX image encoder + full/ TreeOfLife embeddings
      perch/           Perch v2 ONNX + label CSVs
      piper/           Piper VITS voice (.onnx + .onnx.json)
      vision/          YuNet face detector
      whisper/         faster-whisper model cache
      aiy/             optional AIY TFLite fallback classifiers
    knowledge_base/    Wikipedia ZIM archives + wiki_cache.sqlite3 (GEMMADEX_KB_DIR)
    journal.db         field journal (SQLite)
    captures/          camera captures
    static/            runtime web assets (uploads, specimen cards, badges, audio)
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Iterable, List, Optional


def _env_path(name: str, default: Path) -> Path:
    value = os.environ.get(name, "").strip()
    return Path(os.path.expanduser(value)) if value else default


def _env_bool(name: str, default: bool = False) -> bool:
    value = os.environ.get(name, "").strip().lower()
    if not value:
        return default
    return value in ("1", "true", "yes", "on")


#: Directory that contains this source tree (software/).
SOFTWARE_DIR = Path(__file__).resolve().parent

_xdg_data = _env_path("XDG_DATA_HOME", Path.home() / ".local" / "share")

#: Root for all mutable data: models, knowledge base, journal, captures.
DATA_DIR = _env_path("GEMMADEX_DATA_DIR", _xdg_data / "gemmadex")

#: Model files (see docs/MODELS.md and software/scripts/download_models.py).
MODELS_DIR = _env_path("GEMMADEX_MODELS_DIR", DATA_DIR / "models")

#: Offline knowledge: Wikipedia ZIM archives and the Wikipedia summary cache.
KB_DIR = _env_path("GEMMADEX_KB_DIR", DATA_DIR / "knowledge_base")

#: Optional RAM copy of the models (populated by scripts/preload_models_to_ram.sh).
RAM_MODELS_DIR = _env_path("GEMMADEX_MODEL_ROOT", Path("/dev/shm/gemmadex_models"))

#: Project-authored field reference cards shipped with the source tree.
FIELD_CARDS_FILE = _env_path("GEMMADEX_FIELD_CARDS", SOFTWARE_DIR / "knowledge_base" / "field_cards.json")

#: Third-party Project NOMAD collections (Apache-2.0), shipped under third_party/.
NOMAD_DIR = _env_path(
    "GEMMADEX_NOMAD_DIR", SOFTWARE_DIR.parent / "third_party" / "project_nomad" / "collections"
)

#: Field journal database.
JOURNAL_DB = _env_path("GEMMADEX_JOURNAL_DB", DATA_DIR / "journal.db")

#: Camera captures (full-resolution stills).
CAPTURES_DIR = _env_path("GEMMADEX_CAPTURES_DIR", DATA_DIR / "captures")

#: Runtime web assets served by server.py under /static.
STATIC_DIR = _env_path("GEMMADEX_STATIC_DIR", DATA_DIR / "static")

#: Optional local demo media for the browser HUD (not shipped; see software/README.md).
DEMO_ASSETS_DIR = _env_path("GEMMADEX_DEMO_ASSETS_DIR", SOFTWARE_DIR / "test_assets")

#: OpenAI-compatible llama.cpp server that hosts Gemma 4.
LLAMA_URL = os.environ.get("GEMMADEX_LLAMA_URL", "http://127.0.0.1:8080").rstrip("/")

#: Web/API server bind address. Loopback by default; the API has no authentication.
BIND_HOST = os.environ.get("GEMMADEX_BIND_HOST", "127.0.0.1")
BIND_PORT = int(os.environ.get("GEMMADEX_PORT", "8000"))

#: Allow live Wikipedia lookups when online (offline-only by default).
ALLOW_NETWORK = _env_bool("GEMMADEX_ALLOW_NETWORK", False)


def model_dir(name: str) -> Path:
    """Return MODELS_DIR/<name> (e.g. 'bioclip', 'perch')."""
    return MODELS_DIR / name


def model_search_dirs(name: str, extra_env: Optional[str] = None) -> List[Path]:
    """Ordered candidate directories for a model family.

    Order: explicit per-model env var, RAM preload copy, GEMMADEX_MODELS_DIR,
    then software/models/<name> (for development checkouts).
    """
    dirs: List[Path] = []
    if extra_env and os.environ.get(extra_env, "").strip():
        dirs.append(Path(os.path.expanduser(os.environ[extra_env].strip())))
    dirs.append(RAM_MODELS_DIR / name)
    dirs.append(MODELS_DIR / name)
    dirs.append(SOFTWARE_DIR / "models" / name)
    out: List[Path] = []
    for d in dirs:
        if d not in out:
            out.append(d)
    return out


def first_existing(paths: Iterable[Path]) -> Optional[Path]:
    for p in paths:
        if p.exists():
            return p
    return None


def ensure_data_dirs() -> None:
    """Create the writable data directories (safe to call repeatedly)."""
    for d in (DATA_DIR, KB_DIR, CAPTURES_DIR, STATIC_DIR):
        try:
            d.mkdir(parents=True, exist_ok=True)
        except OSError:
            pass


def summary() -> dict:
    return {
        "GEMMADEX_DATA_DIR": str(DATA_DIR),
        "GEMMADEX_MODELS_DIR": str(MODELS_DIR),
        "GEMMADEX_KB_DIR": str(KB_DIR),
        "GEMMADEX_MODEL_ROOT": str(RAM_MODELS_DIR),
        "GEMMADEX_JOURNAL_DB": str(JOURNAL_DB),
        "GEMMADEX_LLAMA_URL": LLAMA_URL,
        "GEMMADEX_BIND_HOST": BIND_HOST,
        "GEMMADEX_PORT": BIND_PORT,
        "GEMMADEX_ALLOW_NETWORK": ALLOW_NETWORK,
    }


if __name__ == "__main__":
    for k, v in summary().items():
        print(f"{k}={v}")
