#!/usr/bin/env python3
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
"""Shared paths and project data for the GemmaDex documentation tools in docs/tools/.

Every path is relative to the repository root, so the tools run from a fresh clone:

    python3 docs/tools/build_step_sheets.py      # step_01..14.png  -> docs/assembly/
    python3 docs/tools/build_assembly_md.py      # docs/assembly/README.md
    python3 docs/tools/check_docs_text.py docs   # wording check

Data comes from `docs/tools/project_data.json` (parts, GPIO pin map, cable template, print plates,
STL catalog) and `docs/tools/cable_lengths.json` (cable lengths exported by the CAD routing engine).

Environment overrides (all optional):
    GEMMADEX_BUILD          scratch folder for intermediate renders (default: <repo>/build/docs, git-ignored)
    GEMMADEX_ASSEMBLY_GLB   assembled-model GLB used by render_step_3d.py (default: <repo>/build/gemmadex_assembly.glb,
                            written by `hardware/cad/build_gemmadex.py -- --glb --out build/`)
    BLENDER_BIN             Blender 5.2.x executable (default: `blender` on PATH)
"""
import json
import os

TOOLS_DIR = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(TOOLS_DIR, "..", ".."))
DATA_PATH = os.path.join(TOOLS_DIR, "project_data.json")
CABLE_LENGTHS_PATH = os.path.join(TOOLS_DIR, "cable_lengths.json")

HARDWARE_DIR = os.path.join(ROOT, "hardware")
STL_DIR = os.path.join(HARDWARE_DIR, "stl")
STL_OPTIONAL_DIR = os.path.join(STL_DIR, "optional")
PRINT_PROFILE_DIR = os.path.join(HARDWARE_DIR, "print_profiles")
DOCS_DIR = os.path.join(ROOT, "docs")
ASSEMBLY_DIR = os.path.join(DOCS_DIR, "assembly")
DIAGRAM_DIR = os.path.join(ASSEMBLY_DIR, "diagrams")
PRINTING_DIR = os.path.join(DOCS_DIR, "printing")
SCHEMATICS_DIR = os.path.join(DOCS_DIR, "schematics")

BUILD_DIR = os.path.abspath(os.environ.get("GEMMADEX_BUILD") or os.path.join(ROOT, "build", "docs"))
RENDER_DIR = os.path.join(BUILD_DIR, "step_renders")
ASSEMBLY_GLB = os.path.abspath(os.environ.get("GEMMADEX_ASSEMBLY_GLB") or os.path.join(ROOT, "build", "gemmadex_assembly.glb"))

# Backwards-compatible alias used by older diagram builders.
DIAG_DIR = DIAGRAM_DIR

with open(DATA_PATH, encoding="utf-8") as _f:
    DATA = json.load(_f)


def rel(path):
    """Repo-relative POSIX path (for printing and for Markdown links)."""
    return os.path.relpath(path, ROOT).replace(os.sep, "/")


def stl_path(code):
    """Absolute path of a shipped STL by part code, e.g. '07b_hinge_lid_barrel' (searches stl/ then stl/optional/)."""
    for d in (STL_DIR, STL_OPTIONAL_DIR):
        p = os.path.join(d, f"{code}.stl")
        if os.path.exists(p):
            return p
    return None


def stl_codes():
    """Part codes of every shipped STL (required + optional)."""
    out = []
    for d in (STL_DIR, STL_OPTIONAL_DIR):
        if os.path.isdir(d):
            out += sorted(f[:-4] for f in os.listdir(d) if f.endswith(".stl"))
    return out


def plates():
    """Print plates from project_data.json -> print.plates, with parts as (code, label, note) tuples."""
    out = []
    for p in DATA["print"]["plates"]:
        out.append({**{k: v for k, v in p.items() if k != "parts"},
                    "parts": [(x["code"], x["label"], x.get("note", "")) for x in p["parts"]]})
    return out


def plate_codes():
    return [x["code"] for p in DATA["print"]["plates"] for x in p["parts"]]


def coupons():
    return list(DATA["print"].get("coupons", []))


def part_status():
    """Kept for older builders: the public release has no previous-version diff, so nothing is flagged."""
    return {}


def release(_ver=None):
    """Kept for older builders: there is no per-release changelog in the public data."""
    return {}


if __name__ == "__main__":
    print(json.dumps({
        "ROOT": ROOT, "STL_DIR": rel(STL_DIR), "ASSEMBLY_DIR": rel(ASSEMBLY_DIR), "BUILD_DIR": BUILD_DIR,
        "plates": [p["file"] for p in plates()], "stl_count": len(stl_codes()),
    }, indent=1))
