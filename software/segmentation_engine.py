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

"""
Specimen Capture Engine for GemmaDex.

VISUAL SPECIMEN CARDS (no background removal)
---------------------------------------------
Earlier builds cut the organism out of the photo with a U2-Netp salient-object
model (via `rembg`) and wrapped it in a die-cut sticker border. Field testing
showed why that is the wrong default for a handheld nature
camera: salient-object masks are trained on product-style photos with one
crisp object on a plain background, so real outdoor frames (foliage, fur,
bark, grass, cluttered leaf litter) came out ragged, shredded or with the
subject partly erased. It also added a 4.6 MB model download, ~0.2-0.4 s of
CPU per scan and the whole `rembg` dependency tree to the open-source setup.

The engine now produces a crisp *specimen card*: a square crop of exactly the
region the classifier looked at (the centre of the viewfinder reticle), scaled
with high-quality resampling, lightly sharpened, and given rounded corners via
an alpha mask so every journal view (photo / card / 3x2 grid / sharp badge)
stays clean and consistent. It is deterministic, dependency-free (Pillow only)
and takes a few milliseconds.

Acoustic Capture is unchanged: a sonogram badge for birdsong captures.
"""

import math
import os
import time
from pathlib import Path
from typing import Optional, Tuple

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

# Card geometry. 480 px covers the largest on-screen use (the 640x480 DSI
# collector stage draws the card at <= 332x256) with headroom for crisp
# downsampling, while keeping each PNG small on the journal SSD.
CARD_SIZE_PX = 480
CARD_CORNER_FRAC = 0.075          # corner radius as a fraction of the side
# Default framing: the full centre square of the frame, i.e. exactly the view
# the classifier identified. When the classifier zoomed into the reticle the
# controller passes that tighter `crop_frac` instead (see gemmadex.py).
DEFAULT_CARD_CROP_FRAC = 1.0


def centered_square_box(width: int, height: int, crop_frac: float) -> Tuple[int, int, int, int]:
    """Centred square `(x0, y0, x1, y1)` covering `crop_frac` of the short side."""
    frac = max(0.05, min(1.0, float(crop_frac)))
    s = max(1, int(round(min(width, height) * frac)))
    x0 = (width - s) // 2
    y0 = (height - s) // 2
    return (x0, y0, x0 + s, y0 + s)


def _rounded_mask(size: int, radius: int, supersample: int = 4) -> Image.Image:
    """Anti-aliased rounded-square alpha mask."""
    big = Image.new("L", (size * supersample, size * supersample), 0)
    ImageDraw.Draw(big).rounded_rectangle(
        [0, 0, size * supersample - 1, size * supersample - 1],
        radius=radius * supersample, fill=255)
    return big.resize((size, size), Image.Resampling.LANCZOS)


import config

class SpecimenCaptureEngine:
    def __init__(self, output_dir: Optional[str] = None, card_size: int = CARD_SIZE_PX):
        if output_dir is None:
            output_dir = str(config.DATA_DIR / "specimens")
        self.output_dir = Path(output_dir)
        self.output_dir.mkdir(parents=True, exist_ok=True)
        self.card_size = int(card_size)

    def capture_visual_specimen(
        self,
        image_path: str,
        bbox: Optional[Tuple[int, int, int, int]] = None,
        crop_frac: Optional[float] = None,
        **_legacy_kwargs,
    ) -> str:
        """Save a rounded square specimen card for a scanned photo.

        `bbox` (pixel box) wins if given; otherwise a centred square covering
        `crop_frac` of the short side (default DEFAULT_CARD_CROP_FRAC). Passing
        the classifier's `subject_crop_frac` keeps the card identical to the
        region that was identified. Returns the PNG path.
        """
        if not os.path.exists(image_path):
            raise FileNotFoundError(f"Image not found: {image_path}")
        t0 = time.perf_counter()
        img = Image.open(image_path).convert("RGB")
        card = self.make_card(img, bbox=bbox, crop_frac=crop_frac)
        out_path = self.output_dir / f"specimen_card_{time.time_ns() // 1_000}.png"
        card.save(out_path, "PNG", optimize=False, compress_level=6)
        print(f"✨ Specimen card: {out_path} ({card.size[0]}x{card.size[1]}, "
              f"{(time.perf_counter() - t0) * 1000:.0f} ms)")
        return str(out_path)

    def make_card(
        self,
        img: Image.Image,
        bbox: Optional[Tuple[int, int, int, int]] = None,
        crop_frac: Optional[float] = None,
    ) -> Image.Image:
        """Pure function: RGB photo -> RGBA rounded square specimen card."""
        src = img.convert("RGB")
        w, h = src.size
        if bbox is not None:
            x0, y0, x1, y1 = (int(v) for v in bbox)
            x0, y0 = max(0, x0), max(0, y0)
            x1, y1 = min(w, x1), min(h, y1)
            # Expand to a square around the box centre, clamped to the frame.
            side = max(1, min(max(x1 - x0, y1 - y0), w, h))
            cx, cy = (x0 + x1) // 2, (y0 + y1) // 2
            bx0 = min(max(0, cx - side // 2), w - side)
            by0 = min(max(0, cy - side // 2), h - side)
            box = (bx0, by0, bx0 + side, by0 + side)
        else:
            frac = DEFAULT_CARD_CROP_FRAC if crop_frac is None else crop_frac
            box = centered_square_box(w, h, frac)

        size = self.card_size
        crop = src.crop(box)
        if crop.width > size * 2:
            # Two-step reduce keeps fine texture (fur, venation) crisp and fast.
            crop = crop.reduce(max(1, crop.width // (size * 2)))
        card = crop.resize((size, size), Image.Resampling.LANCZOS)
        card = card.filter(ImageFilter.UnsharpMask(radius=1.2, percent=45, threshold=2))
        rgba = card.convert("RGBA")
        rgba.putalpha(_rounded_mask(size, max(4, int(round(size * CARD_CORNER_FRAC)))))
        return rgba

    def capture_acoustic_specimen(
        self,
        species_common: str,
        species_scientific: str,
        audio_clip: Optional[np.ndarray] = None,
        confidence_pct: float = 95.0
    ) -> str:
        """
        Generates an Acoustic Specimen Trophy Badge (Sonogram + Silhouette)
        when an organism is captured purely through vocalization (Google Perch).
        """
        width, height = 640, 480
        badge = Image.new("RGBA", (width, height), (15, 25, 20, 255))
        draw = ImageDraw.Draw(badge)

        # Header border
        draw.rectangle([10, 10, width - 10, height - 10], outline=(80, 255, 120), width=3)
        draw.rectangle([16, 16, width - 16, height - 16], outline=(30, 80, 50), width=1)

        # Text banner
        draw.text((30, 30), "🌲 GEMMADEX BIOACOUSTIC CAPTURE", fill=(255, 220, 80))
        draw.text((30, 60), f"SPECIES: {species_common.upper()}", fill=(255, 255, 255))
        draw.text((30, 90), f"BINOMIAL: {species_scientific}", fill=(100, 255, 140))
        draw.text((30, 115), f"ACOUSTIC CONFIDENCE: {confidence_pct:.1f}% (Google Perch)", fill=(80, 200, 255))

        # Sonogram spectrogram box
        box = [30, 150, width - 30, 380]
        draw.rectangle(box, fill=(5, 10, 8), outline=(60, 160, 90), width=2)

        # Draw spectrogram frequency bands
        for x in range(box[0] + 5, box[2] - 5, 8):
            freq_height = int(60 + 50 * math.sin(x * 0.05) + 30 * math.sin(x * 0.12))
            draw.line([(x, box[3] - 10), (x, box[3] - 10 - freq_height)], fill=(80, 255, 140), width=4)
            # Harmonic overtone
            draw.line([(x, box[3] - 80 - freq_height // 2), (x, box[3] - 90 - freq_height // 2)], fill=(255, 220, 80), width=3)

        draw.text((box[0] + 15, box[1] + 15), "[FREQUENCY SIGNATURE / HARMONIC VOICEPRINT]", fill=(80, 160, 100))

        # Footer badge
        draw.text((30, 410), "AUTHENTICATED BY GOOGLE PERCH BIOACOUSTICS SENSOR", fill=(140, 180, 160))
        draw.text((30, 435), "STATUS: ARCHIVED IN FIELD JOURNAL AS ACOUSTIC SPECIMEN", fill=(80, 255, 120))

        out_name = f"acoustic_specimen_{time.time_ns() // 1_000}.png"
        out_path = self.output_dir / out_name
        badge.save(out_path, "PNG")
        print(f"🦜 Acoustic Specimen Captured: {out_path}")
        return str(out_path)
