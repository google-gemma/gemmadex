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
Secondary Persistent Display Controller for Gemmadex.
Renders the "Captured Specimen Badge" to:
1. Adafruit Sharp 2.7" 400x240 Memory LCD (#4694) on SPI0 + SHARP_CS (GPIO 22),
   maintaining the 1 Hz VCOM polarity toggle required by Sharp Memory panels.
2. Waveshare SPI e-Paper HAT (2.7" / 4.2" / 7.5") when present.
3. 1-bit dithered PNG at /tmp/gemmadex/eink_badge.png (always written for Web HUD & tests).
"""

import os
import threading
import time
from pathlib import Path
from typing import Any, Optional

from PIL import Image, ImageDraw, ImageOps

import sys

_HERE = str(Path(__file__).resolve().parent)
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)  # pins.py lives next to this module

try:
    from pins import SHARP_CS, SHARP_HEIGHT, SHARP_WIDTH
except Exception:
    SHARP_CS = 22
    SHARP_WIDTH, SHARP_HEIGHT = 400, 240


class EinkSpecimenDisplay:
    def __init__(
        self,
        width: int = SHARP_WIDTH,
        height: int = SHARP_HEIGHT,
        output_path: str = "/tmp/gemmadex/eink_badge.png",
        sharp_cs_pin: int = SHARP_CS,
        sharp_display: Optional[Any] = None,
        enable_sharp: bool = True,
        enable_vcom_refresh: bool = True,
        vcom_interval_s: float = 1.0,
    ):
        self.width = width
        self.height = height
        self.output_path = Path(output_path)
        self.output_path.parent.mkdir(parents=True, exist_ok=True)
        self.sharp_cs_pin = sharp_cs_pin
        self.vcom_interval_s = max(0.2, float(vcom_interval_s))

        self.sharp = None
        self.has_sharp_hardware = False
        self.epd = None
        self.has_epd_hardware = False
        self.refresh_count = 0

        self._display_lock = threading.Lock()
        self._last_sharp_frame: Optional[Image.Image] = None
        self._stop_event = threading.Event()
        self._vcom_thread: Optional[threading.Thread] = None

        # 1. Explicit/mock Sharp display hook (used by unit tests & bench harnesses)
        if sharp_display is not None:
            self.sharp = sharp_display
            self.has_sharp_hardware = True
        else:
            # 2. Physical Sharp 2.7" 400x240 Memory LCD on SPI0 + GPIO 22 (active-HIGH CS)
            spi_present = os.path.exists("/dev/spidev0.0") or os.getenv("GEMMADEX_ENABLE_SHARP") == "1"
            if enable_sharp and spi_present and os.getenv("GEMMADEX_DISABLE_SHARP") != "1":
                try:
                    import adafruit_sharpmemorydisplay
                    import board
                    import busio
                    import digitalio

                    spi = busio.SPI(board.SCK, MOSI=board.MOSI)
                    cs = digitalio.DigitalInOut(getattr(board, f"D{self.sharp_cs_pin}"))
                    self.sharp = adafruit_sharpmemorydisplay.SharpMemoryDisplay(
                        spi, cs, SHARP_WIDTH, SHARP_HEIGHT
                    )
                    self.has_sharp_hardware = True
                    print(
                        f"📟 Sharp 2.7\" Memory LCD ({SHARP_WIDTH}x{SHARP_HEIGHT}) "
                        f"ready on SPI0 + GPIO {self.sharp_cs_pin}."
                    )
                except Exception:
                    self.sharp = None
                    self.has_sharp_hardware = False

        # 3. Legacy Waveshare SPI e-Paper fallback if Sharp LCD is not attached
        if not self.has_sharp_hardware:
            try:
                from waveshare_epd import epd2in7

                self.epd = epd2in7.EPD()
                self.epd.init()
                self.has_epd_hardware = True
                print("📟 Physical Waveshare e-Paper display detected.")
            except Exception:
                self.epd = None

        # Start 1 Hz VCOM polarity refresh daemon for Sharp Memory LCD
        if self.has_sharp_hardware and enable_vcom_refresh:
            self._vcom_thread = threading.Thread(
                target=self._vcom_refresh_loop,
                name="gemmadex-sharp-vcom",
                daemon=True,
            )
            self._vcom_thread.start()

    def _vcom_refresh_loop(self) -> None:
        """Maintains ~1 Hz show() refreshes so the Sharp panel toggles VCOM polarity."""
        while not self._stop_event.wait(self.vcom_interval_s):
            with self._display_lock:
                if self.sharp is not None and self._last_sharp_frame is not None:
                    try:
                        self.sharp.show()
                        self.refresh_count += 1
                    except Exception:
                        pass

    def close(self) -> None:
        """Stops the background VCOM refresh thread cleanly."""
        self._stop_event.set()
        if self._vcom_thread is not None and self._vcom_thread.is_alive():
            self._vcom_thread.join(timeout=1.5)

    @staticmethod
    def _dither_cutout(cutout_image_path: str, box_size: int) -> Image.Image:
        """Composites RGBA cutouts onto white before 1-bit Floyd-Steinberg dithering."""
        with Image.open(cutout_image_path) as raw_img:
            if raw_img.mode in ("RGBA", "LA") or (
                raw_img.mode == "P" and "transparency" in raw_img.info
            ):
                rgba = raw_img.convert("RGBA")
                white_bg = Image.new("RGBA", rgba.size, (255, 255, 255, 255))
                rgb = Image.alpha_composite(white_bg, rgba).convert("RGB")
            else:
                rgb = raw_img.convert("RGB")

            rgb.thumbnail((box_size, box_size), Image.Resampling.LANCZOS)
            gray = ImageOps.autocontrast(rgb.convert("L"), cutoff=1)
            return gray.convert("1")  # PIL default uses Floyd-Steinberg dithering

    def render_specimen_badge(
        self,
        dex_number: str,
        species_common: str,
        species_scientific: str,
        category: str,
        status: str,
        cutout_image_path: Optional[str] = None,
        is_acoustic: bool = False,
    ) -> str:
        """
        Creates a high-contrast 1-bit dithered Gemmadex badge suitable for Sharp Memory LCD
        (400x240) and e-Paper displays. Saves the PNG and updates attached hardware.
        """
        badge = Image.new("1", (self.width, self.height), 1)  # 1 = white/silver, 0 = black
        draw = ImageDraw.Draw(badge)

        # Outer decorative frame
        draw.rectangle([4, 4, self.width - 5, self.height - 5], outline=0, width=2)
        draw.rectangle([8, 8, self.width - 9, self.height - 9], outline=0, width=1)

        # Adaptive vertical layout (fits 400x240 Sharp LCD cleanly as well as 400x300)
        compact = self.height <= 256
        header_bottom = 38 if compact else 42
        footer_top = self.height - 44 if compact else 215

        # Header bar (black banner with light text)
        draw.rectangle([10, 10, self.width - 11, header_bottom], fill=0)
        cat_label = (category or "ORGANISM").upper()
        header_text = f"GEMMADEX BADGE | {dex_number} | {cat_label}"
        draw.text((18, 16 if compact else 18), header_text[:48], fill=1)

        # Specimen Cutout (left side)
        box_top = header_bottom + 8
        box_side = min(136 if compact else 150, max(96, footer_top - box_top - 6))
        icon_box = [14, box_top, 14 + box_side, box_top + box_side]
        draw.rectangle(icon_box, outline=0, width=1)

        if cutout_image_path and os.path.exists(cutout_image_path):
            try:
                dithered = self._dither_cutout(cutout_image_path, box_side - 8)
                px = icon_box[0] + (box_side - dithered.size[0]) // 2
                py = icon_box[1] + (box_side - dithered.size[1]) // 2
                badge.paste(dithered, (px, py))
            except Exception as e:
                print(f"⚠️ Failed to process cutout for badge: {e}")
        else:
            center_x = (icon_box[0] + icon_box[2]) // 2
            center_y = (icon_box[1] + icon_box[3]) // 2
            r = min(32, box_side // 3)
            draw.ellipse([center_x - r, center_y - r, center_x + r, center_y + r], outline=0, width=2)
            draw.text((center_x - 24, center_y - 6), "VOICE" if is_acoustic else "SPECIMEN", fill=0)

        # Right side: Taxonomy & Details
        text_x = icon_box[2] + 14
        y0 = box_top + 2
        draw.text((text_x, y0), (species_common or "Unknown")[:24], fill=0)
        sci_display = f"({species_scientific})" if species_scientific else "(Unclassified)"
        draw.text((text_x, y0 + 22), sci_display[:32], fill=0)

        sep_y = y0 + 44
        draw.line([(text_x, sep_y), (self.width - 18, sep_y)], fill=0, width=1)

        status_tag = f"STATUS: {(status or 'NATIVE').upper()}"
        draw.text((text_x, sep_y + 8), status_tag[:32], fill=0)

        mode_tag = "METHOD: BIOACOUSTICS (PERCH)" if is_acoustic else "METHOD: VISION (CAMERA)"
        draw.text((text_x, sep_y + 28), mode_tag, fill=0)

        date_str = time.strftime("%Y-%m-%d %H:%M", time.localtime())
        draw.text((text_x, sep_y + 48), f"ARCHIVED: {date_str}", fill=0)

        # Bottom Bar
        draw.line([(10, footer_top), (self.width - 11, footer_top)], fill=0, width=2)
        draw.text((18, footer_top + 7), "GEMMADEX NATURE ARCHIVE | RASPBERRY PI 5", fill=0)
        sub_footer = (
            f"SHARP MEMORY LCD {SHARP_WIDTH}x{SHARP_HEIGHT} - ULTRA-LOW POWER"
            if self.has_sharp_hardware or compact
            else "PERSISTENT E-PAPER BADGE - ZERO POWER ACTIVE"
        )
        draw.text((18, footer_top + 22), sub_footer, fill=0)

        # Save to disk for Web HUD & offline inspection
        badge.save(self.output_path, "PNG")
        print(f"📟 E-ink Badge rendered: {self.output_path}")

        # Update physical Sharp 2.7" Memory LCD if attached
        if self.has_sharp_hardware and self.sharp is not None:
            try:
                sharp_frame = (
                    badge
                    if badge.size == (SHARP_WIDTH, SHARP_HEIGHT)
                    else badge.resize((SHARP_WIDTH, SHARP_HEIGHT), Image.Resampling.NEAREST)
                )
                with self._display_lock:
                    self.sharp.image(sharp_frame)
                    self.sharp.show()
                    self._last_sharp_frame = sharp_frame
                    self.refresh_count += 1
            except Exception as e:
                print(f"⚠️ Sharp Memory LCD refresh error: {e}")
        elif self.has_epd_hardware and self.epd is not None:
            try:
                self.epd.display(self.epd.getbuffer(badge))
                self.epd.sleep()
            except Exception as e:
                print(f"⚠️ Physical e-Paper refresh error: {e}")

        return str(self.output_path)
