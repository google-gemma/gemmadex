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

"""Download GemmaDex model files and offline knowledge, pinned by revision and SHA-256.

Every file comes from its original publisher (Hugging Face, GitHub, Kiwix) at a
fixed revision and is verified against a SHA-256 checksum before it is moved
into place. Downloads resume after interruption. See docs/MODELS.md for what
each file is and its license.

Usage:
  python3 software/scripts/download_models.py               # default set (~7 GB)
  python3 software/scripts/download_models.py --list
  python3 software/scripts/download_models.py --only gemma perch
  python3 software/scripts/download_models.py --with gemma_mmproj wikipedia_all_mini
  python3 software/scripts/download_models.py --verify      # re-hash installed files

The BioCLIP 2 image encoder is not downloaded as ONNX: export it with
software/scripts/export_bioclip_onnx.py (the TreeOfLife-200M text embeddings it
pairs with ARE downloaded here, group "bioclip").

Stdlib only.
"""

from __future__ import annotations

import argparse
import hashlib
import os
import sys
import time
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import config  # noqa: E402

HF = "https://huggingface.co"


@dataclass(frozen=True)
class Asset:
    group: str
    url: str
    dest: str  # relative to GEMMADEX_MODELS_DIR, or "kb:<name>" for GEMMADEX_KB_DIR
    sha256: str
    size: int


# Pinned revisions (Hugging Face commit SHAs), verified 2026-11-16.
GEMMA_REV = "675cff42a74c774d6cb76f76d8eacb49b48c9b93"      # google/gemma-4-E2B-it-qat-q4_0-gguf
TOL_REV = "5f2dc493b3dc0e544438a04038ab15faa646b749"        # imageomics/TreeOfLife-200M (dataset)
PERCH_REV = "bb0f724ee99fa4e0dc3637d8bbdc6a0e26660480"      # Calotriton/perch-v2-onnx
WHISPER_REV = "0d3d19a32d3338f10357c0889762bd8d64bbdeba"    # Systran/faster-whisper-tiny.en
PIPER_REV = "e9ab671f2a0e50a701b34361136ba3e6a3a9eb0c"      # rhasspy/piper-voices
YUNET_REV = "3cc26e7f1014a5ee5d74a42acee58bafc9d0a310"      # opencv/face_detection_yunet

ASSETS: List[Asset] = [
    # Gemma 4 E2B instruction-tuned, quantization-aware-trained Q4_0 GGUF (Apache-2.0).
    Asset("gemma", f"{HF}/google/gemma-4-E2B-it-qat-q4_0-gguf/resolve/{GEMMA_REV}/gemma-4-E2B_q4_0-it.gguf",
          "gemma/gemma-4-E2B_q4_0-it.gguf",
          "fa401b55b07ee70a54c6dae3903c783a6e65064312529ea57175cb5f8dec6634", 3349516256),
    # Optional vision projector (only used with ENABLE_MMPROJ=1).
    Asset("gemma_mmproj", f"{HF}/google/gemma-4-E2B-it-qat-q4_0-gguf/resolve/{GEMMA_REV}/gemma-4-E2B-it-mmproj.gguf",
          "gemma/gemma-4-E2B-it-mmproj.gguf",
          "021059cce659fe7f9170d5599761d7bbaf644b798dab9503aca30dc43e6beb14", 986833664),
    # BioCLIP 2 text embeddings for the TreeOfLife-200M species list (CC0-1.0).
    Asset("bioclip", f"{HF}/datasets/imageomics/TreeOfLife-200M/resolve/{TOL_REV}/embeddings/txt_emb_bioclip-2.npy",
          "bioclip/full/txt_emb_bioclip-2.npy",
          "c72442de7b0cb7fcb55ab7ca08099d0f42fbd6769efe16ca64c1daa7a8b87db2", 2664821888),
    Asset("bioclip", f"{HF}/datasets/imageomics/TreeOfLife-200M/resolve/{TOL_REV}/embeddings/txt_emb_bioclip-2.json",
          "bioclip/full/txt_emb_bioclip-2.json",
          "4648928b006f85d83d28e5a27074ca9363465d82e778d708b369c5eaf54b8ef5", 91586174),
    # Perch 2.0 bird-vocalization classifier, ONNX conversion (Apache-2.0).
    Asset("perch", f"{HF}/Calotriton/perch-v2-onnx/resolve/{PERCH_REV}/perch_v2.onnx",
          "perch/perch_v2.onnx",
          "bf0c8467a924cb074663970ca4a0ab1e143602121930209657d0dff5d5cefa1f", 409148616),
    Asset("perch", f"{HF}/Calotriton/perch-v2-onnx/resolve/{PERCH_REV}/labels.csv",
          "perch/labels.csv",
          "e4d5c0397d8fb08bf90c6b13a34810af53504faad927e472fcc567793c9de057", 312716),
    Asset("perch", f"{HF}/Calotriton/perch-v2-onnx/resolve/{PERCH_REV}/perch_v2_ebird_classes.csv",
          "perch/perch_v2_ebird_classes.csv",
          "861aef71b679d8dcf07c0c71375188c46b680bd808c61a539f254dc21319bcc9", 147890),
    # faster-whisper tiny.en (CTranslate2 INT8-capable conversion of Whisper tiny.en, MIT).
    Asset("whisper", f"{HF}/Systran/faster-whisper-tiny.en/resolve/{WHISPER_REV}/model.bin",
          "whisper/faster-whisper-tiny.en/model.bin",
          "1a5afae06a4db91c975c9a9d78be5cc110ee4ea022ad57d55492e4550e936b2a", 75537502),
    Asset("whisper", f"{HF}/Systran/faster-whisper-tiny.en/resolve/{WHISPER_REV}/config.json",
          "whisper/faster-whisper-tiny.en/config.json",
          "14b1b421a90349bc551b881461426b561a874049cb9e4c4864f2ca384f6a7cc5", 2317),
    Asset("whisper", f"{HF}/Systran/faster-whisper-tiny.en/resolve/{WHISPER_REV}/tokenizer.json",
          "whisper/faster-whisper-tiny.en/tokenizer.json",
          "929c5252409436dce1b38a75d1abbcb5e132d170d8e324e4e04ed915fa2d22df", 2128466),
    Asset("whisper", f"{HF}/Systran/faster-whisper-tiny.en/resolve/{WHISPER_REV}/vocabulary.txt",
          "whisper/faster-whisper-tiny.en/vocabulary.txt",
          "ff77588746d3a2595d32ab5b69ffd7b95ce2441ac57533cb66fc3eb575a115cf", 422309),
    # Piper VITS voice "bryce" (medium). Voice dataset: public domain; repository: MIT.
    Asset("piper", f"{HF}/rhasspy/piper-voices/resolve/{PIPER_REV}/en/en_US/bryce/medium/en_US-bryce-medium.onnx",
          "piper/en_US-bryce-medium.onnx",
          "dc9caa6c313199ffb5ac698b6e542fa6cba388aeaf2731e25262e33b9810aef1", 63531379),
    Asset("piper", f"{HF}/rhasspy/piper-voices/resolve/{PIPER_REV}/en/en_US/bryce/medium/en_US-bryce-medium.onnx.json",
          "piper/en_US-bryce-medium.onnx.json",
          "7ceb1bc4af6d4e41b6d1edbb86c67e91e01eaa71f66db4cd0ae92ac704d415be", 4966),
    Asset("piper", f"{HF}/rhasspy/piper-voices/resolve/{PIPER_REV}/en/en_US/bryce/medium/MODEL_CARD",
          "piper/en_US-bryce-medium.MODEL_CARD",
          "96042c4ddbd405f6e40e2938b069987f4016a35832114bbefed1ed04242ee532", 405),
    # YuNet face detector (OpenCV Zoo, MIT): portrait guard for selfie scans.
    Asset("yunet", f"{HF}/opencv/face_detection_yunet/resolve/{YUNET_REV}/face_detection_yunet_2023mar.onnx",
          "vision/face_detection_yunet_2023mar.onnx",
          "8f2383e4dd3cfbb4553ea8718107fc0423210dc964f9f4280604804ed2552fa4", 232589),
    # Offline Wikipedia (Kiwix ZIM, CC BY-SA 4.0). Top 100k articles, minimal images.
    Asset("wikipedia", "https://download.kiwix.org/zim/wikipedia/wikipedia_en_top_mini_2026-06.zim",
          "kb:wikipedia_en_top_mini_2026-06.zim",
          "2bcb45123f661b26ea6f1b1bf9d6b52caef6d2fb777507a0de3072b0c8df30ee", 331421691),
    # Optional: all English articles, condensed (12.5 GB).
    Asset("wikipedia_all_mini", "https://download.kiwix.org/zim/wikipedia/wikipedia_en_all_mini_2026-06.zim",
          "kb:wikipedia_en_all_mini_2026-06.zim",
          "1d0f8178709481c831272d95f95dccc030e9193e38e732b86b1938ae2606226e", 12531679311),
]

DEFAULT_GROUPS = ["gemma", "bioclip", "perch", "whisper", "piper", "yunet", "wikipedia"]
OPTIONAL_GROUPS = ["gemma_mmproj", "wikipedia_all_mini"]


def dest_path(a: Asset) -> Path:
    if a.dest.startswith("kb:"):
        return config.KB_DIR / a.dest[3:]
    return config.MODELS_DIR / a.dest


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(8 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _fmt(n: float) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.1f} {unit}" if unit != "B" else f"{int(n)} B"
        n /= 1024
    return f"{n:.1f} GB"


def download(a: Asset, retries: int = 3) -> None:
    out = dest_path(a)
    if out.exists() and out.stat().st_size == a.size:
        print(f"  ✓ {out.name} already present ({_fmt(a.size)})")
        return
    out.parent.mkdir(parents=True, exist_ok=True)
    part = out.with_name(out.name + ".part")
    for attempt in range(1, retries + 1):
        have = part.stat().st_size if part.exists() else 0
        if have > a.size:
            part.unlink()
            have = 0
        req = urllib.request.Request(a.url, headers={"User-Agent": "gemmadex-download/1"})
        if have:
            req.add_header("Range", f"bytes={have}-")
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:
                if have and resp.status != 206:
                    have = 0  # server ignored the range; restart
                mode = "ab" if have else "wb"
                done, t0, last = have, time.time(), 0.0
                with open(part, mode) as f:
                    while True:
                        chunk = resp.read(1 << 20)
                        if not chunk:
                            break
                        f.write(chunk)
                        done += len(chunk)
                        now = time.time()
                        if now - last > 2 or done == a.size:
                            rate = (done - have) / max(now - t0, 1e-6)
                            sys.stdout.write(f"\r  ↓ {out.name}: {_fmt(done)} / {_fmt(a.size)} ({_fmt(rate)}/s)   ")
                            sys.stdout.flush()
                            last = now
            sys.stdout.write("\n")
            break
        except Exception as e:  # network hiccup: retry with resume
            print(f"\n  ! {out.name}: {e} (attempt {attempt}/{retries})")
            if attempt == retries:
                raise
            time.sleep(3 * attempt)
    size = part.stat().st_size
    if size != a.size:
        raise RuntimeError(f"{out.name}: size {size} != expected {a.size}")
    print(f"  # verifying SHA-256 of {out.name} ...")
    got = sha256_file(part)
    if got != a.sha256:
        part.unlink()
        raise RuntimeError(f"{out.name}: SHA-256 mismatch (got {got}, expected {a.sha256})")
    os.replace(part, out)
    print(f"  ✓ {out.name}")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--only", nargs="+", metavar="GROUP", help="download only these groups")
    ap.add_argument("--with", dest="extra", nargs="+", default=[], metavar="GROUP", help="add optional groups")
    ap.add_argument("--list", action="store_true", help="list groups, files and sizes")
    ap.add_argument("--verify", action="store_true", help="re-hash installed files instead of downloading")
    args = ap.parse_args()

    groups: Dict[str, List[Asset]] = {}
    for a in ASSETS:
        groups.setdefault(a.group, []).append(a)

    if args.list:
        print(f"GEMMADEX_MODELS_DIR={config.MODELS_DIR}\nGEMMADEX_KB_DIR={config.KB_DIR}\n")
        for g, items in groups.items():
            tag = "default" if g in DEFAULT_GROUPS else "optional"
            print(f"{g} ({tag}, {_fmt(sum(i.size for i in items))})")
            for i in items:
                print(f"    {dest_path(i)}")
        return 0

    selected = list(args.only) if args.only else list(DEFAULT_GROUPS)
    selected += [g for g in args.extra if g not in selected]
    unknown = [g for g in selected if g not in groups]
    if unknown:
        print(f"Unknown group(s): {unknown}. Valid: {sorted(groups)}", file=sys.stderr)
        return 2

    todo = [a for g in selected for a in groups[g]]
    print(f"Models dir: {config.MODELS_DIR}\nKnowledge dir: {config.KB_DIR}")
    print(f"Groups: {', '.join(selected)} ({_fmt(sum(a.size for a in todo))} total)\n")

    failures = 0
    for a in todo:
        try:
            if args.verify:
                p = dest_path(a)
                ok = p.exists() and sha256_file(p) == a.sha256
                print(f"  {'✓' if ok else '✗'} {p}")
                failures += 0 if ok else 1
            else:
                download(a)
        except Exception as e:
            failures += 1
            print(f"  ✗ {a.dest}: {e}", file=sys.stderr)

    if not args.verify and "bioclip" in selected:
        print("\nNext: export the BioCLIP 2 image encoder (one time):\n"
              "  pip install -r software/requirements-export.txt\n"
              "  python3 software/scripts/export_bioclip_onnx.py --int8")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
