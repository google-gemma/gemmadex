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
Adafruit #4694 Sharp 2.7" Memory Display (400x240 1-bit Monochrome Reflective LCD)
Driver and minimalist field card renderer for GemmaDex.

Hardware Wiring (Raspberry Pi 5 40-Pin Header):
  - CLK  -> GPIO 11 (Pin 23, SPI0 SCLK)
  - DI   -> GPIO 10 (Pin 19, SPI0 MOSI)
  - CS   -> GPIO 22 (Pin 15, Active-HIGH Chip Select)
  - VIN  -> 3.3V    (Pin 1)
  - GND  -> GND     (Pin 34)

Visual style (editorial, minimal, 1-bit):
  - Razor-sharp 1-bit monochrome (0 = ink, 1 = metallic silver-paper) with zero muddy dithering on text.
  - Generous 18 px outer margins so silver-paper negative space reads effortlessly.
  - Primary reading surface for GemmaDex: holds species names, scientific binomials, field notes,
    unidentified scan guidance, and full Q&A answers (17 px body type, crisp D-Pad / touch paging).

Driver Fallback Hierarchy:
  1. Linux spidev + gpiozero direct LS027B7DH01 2 MHz SPI0 driver (active-HIGH CS)
  2. Blinka + adafruit_sharpmemorydisplay (official Adafruit CircuitPython driver)
  3. Desktop/Mac Pillow 1-bit frame renderer + PNG export + metallic Pygame surface helper
"""

import math
import os
import re
import sys
import threading
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from PIL import Image, ImageDraw, ImageFont, ImageOps

ROOT_DIR = os.path.dirname(os.path.abspath(__file__))
for _pdir in (
    ROOT_DIR,
    os.path.join(ROOT_DIR, "hardware", "bench"),
    os.path.abspath(os.path.join(ROOT_DIR, "..", "hardware", "bench")),
):
    if os.path.isdir(_pdir) and _pdir not in sys.path:
        sys.path.insert(0, _pdir)

from pins import (
    SHARP_BAUDRATE,
    SHARP_CS,
    SHARP_HEIGHT,
    SHARP_SPI_BUS,
    SHARP_SPI_DEV,
    SHARP_WIDTH,
)

# Precomputed byte bit-reversal LUT for Sharp LS027B7DH01 LSB-first line addressing/pixels
_BIT_REVERSE = bytes(int(f"{b:08b}"[::-1], 2) for b in range(256))


def _load_font(
    size: int,
    bold: bool = False,
    mono: bool = False,
    italic: bool = False,
    prefer_dejavu: bool = False,
) -> ImageFont.ImageFont:
    """Loads a clean geometric TrueType font across Debian/Raspberry Pi OS, Linux desktops, and macOS."""
    if mono and bold:
        candidates = (
            "/usr/share/fonts/truetype/noto/NotoSansMono-Bold.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf",
            "/usr/share/fonts/truetype/liberation/LiberationMono-Bold.ttf",
            "/System/Library/Fonts/Menlo.ttc",
            "/System/Library/Fonts/Supplemental/Courier New Bold.ttf",
        )
    elif mono:
        candidates = (
            "/usr/share/fonts/truetype/noto/NotoSansMono-Regular.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf",
            "/usr/share/fonts/truetype/liberation/LiberationMono-Regular.ttf",
            "/System/Library/Fonts/Menlo.ttc",
            "/System/Library/Fonts/Monaco.ttf",
        )
    elif bold and italic:
        candidates = (
            "/usr/share/fonts/truetype/liberation/LiberationSans-BoldItalic.ttf",
            "/usr/share/fonts/truetype/lato/Lato-BoldItalic.ttf",
            "/usr/share/fonts/truetype/roboto/unhinted/RobotoTTF/Roboto-BoldItalic.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-BoldOblique.ttf",
            "/System/Library/Fonts/Supplemental/Arial Bold Italic.ttf",
        )
    elif italic:
        candidates = (
            "/usr/share/fonts/truetype/liberation/LiberationSans-Italic.ttf",
            "/usr/share/fonts/truetype/lato/Lato-Italic.ttf",
            "/usr/share/fonts/truetype/roboto/unhinted/RobotoTTF/Roboto-Italic.ttf",
            "/usr/share/fonts/truetype/adwaita/AdwaitaSans-Italic.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Oblique.ttf",
            "/System/Library/Fonts/Supplemental/Arial Italic.ttf",
        )
    elif bold and prefer_dejavu:
        candidates = (
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
            "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
            "/System/Library/Fonts/Supplemental/Verdana Bold.ttf",
            "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
            "/System/Library/Fonts/Helvetica.ttc",
        )
    elif bold:
        candidates = (
            "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
            "/usr/share/fonts/truetype/lato/Lato-Bold.ttf",
            "/usr/share/fonts/truetype/roboto/unhinted/RobotoTTF/Roboto-Bold.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
            "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
            "/System/Library/Fonts/Helvetica.ttc",
        )
    else:
        candidates = (
            "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
            "/usr/share/fonts/truetype/lato/Lato-Medium.ttf",
            "/usr/share/fonts/truetype/roboto/unhinted/RobotoTTF/Roboto-Regular.ttf",
            "/usr/share/fonts/truetype/adwaita/AdwaitaSans-Regular.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
            "/System/Library/Fonts/Supplemental/Arial.ttf",
            "/System/Library/Fonts/Helvetica.ttc",
        )
    for path in candidates:
        if os.path.exists(path):
            try:
                face_idx = 1 if (mono and bold and path.endswith("Menlo.ttc")) else 0
                return ImageFont.truetype(path, size, index=face_idx)
            except Exception:
                continue
    return ImageFont.load_default()


def format_taxon_tag(category: str) -> str:
    """Maps raw classifier categories into crisp museum-grade uppercase tags."""
    c = (category or "").strip().lower()
    mapping = {
        "bird": "AVIAN",
        "birds": "AVIAN",
        "avian": "AVIAN",
        "plant": "FLORA",
        "plants": "FLORA",
        "flora": "FLORA",
        "fungus": "FUNGI",
        "fungi": "FUNGI",
        "mushroom": "FUNGI",
        "insect": "INSECTA",
        "insects": "INSECTA",
        "arachnid": "ARACHNIDA",
        "arachnids": "ARACHNIDA",
        "mammal": "MAMMALIA",
        "mammals": "MAMMALIA",
        "reptile": "REPTILIA",
        "reptiles": "REPTILIA",
        "amphibian": "AMPHIBIA",
        "amphibians": "AMPHIBIA",
    }
    if c in mapping:
        return mapping[c]
    clean = re.sub(r"[^A-Za-z ]+", "", category or "").strip().upper()
    return clean[:12] if clean and clean != "UNKNOWN" else "SPECIMEN"


def distill_field_note(
    commentary: str = "",
    diagnostic_traits: str = "",
    safety_note: str = "",
    species_common: str = "",
) -> List[str]:
    """
    Distills potentially verbose LLM output into clean sentences ordered so the
    first 1-2 sentences read like a crisp museum plaque (~115 chars on page 1),
    while preserving additional traits/notes on subsequent D-Pad scroll pages.
    """
    raw_parts: List[str] = []
    for block in (commentary, diagnostic_traits, safety_note):
        cleaned = " ".join(str(block or "").split()).strip()
        if cleaned and cleaned.lower() not in ("unknown", "none", "n/a"):
            raw_parts.append(cleaned)

    if not raw_parts:
        label = (species_common or "Specimen").strip()
        return [f"{label} cataloged offline in your field journal. Use the D-pad to browse entries or tap the scan button."]

    sentences: List[str] = []
    for part in raw_parts:
        chunks = re.split(r"(?<=[.!?])\s+", part)
        for ch in chunks:
            s = ch.strip()
            if s:
                if s[-1] not in ".!?":
                    s += "."
                if s not in sentences:
                    sentences.append(s)
    return sentences


class _SpidevSharpBackend:
    """Direct Linux spidev + gpiozero driver for Sharp LS027B7DH01 (400x240, active-HIGH CS)."""

    CMD_WRITE = 0x80
    CMD_VCOM = 0x40
    CMD_CLEAR = 0x20

    def __init__(
        self,
        spi_bus: int,
        spi_dev: int,
        cs_pin: int,
        baudrate: int,
        rotate_180: bool = True,
    ):
        import spidev
        from gpiozero import DigitalOutputDevice

        self.cs = DigitalOutputDevice(cs_pin, active_high=True, initial_value=False)
        self.rotate_180 = bool(rotate_180)
        self.spi = spidev.SpiDev()
        self.spi.open(spi_bus, spi_dev)
        # Cap SPI clock at 500 kHz for 4x RC settling & crosstalk immunity across the soldered hinge FFC ribbon
        self.spi.max_speed_hz = min(int(baudrate), 500_000)
        self.spi.mode = 0
        # Pi 5 RP1 `spi-dw` rejects `SPI_NO_CS` with EINVAL; Pin 24 (CE0) is left empty on our header
        # while GPIO 22 (Pin 15) drives Sharp's active-HIGH CS directly!
        try:
            self.spi.no_cs = True
        except OSError:
            pass
        self._vcom = False
        self.clear()

    def clear(self) -> None:
        import time as _time

        cmd = self.CMD_CLEAR | (self.CMD_VCOM if self._vcom else 0x00)
        self._vcom = not self._vcom
        self.cs.on()
        _time.sleep(0.000015)
        self.spi.xfer2([cmd, 0x00])
        _time.sleep(0.000010)
        self.cs.off()

    def toggle_vcom(self) -> None:
        import time as _time

        cmd = self.CMD_VCOM if self._vcom else 0x00
        self._vcom = not self._vcom
        self.cs.on()
        _time.sleep(0.000015)
        self.spi.xfer2([cmd, 0x00])
        _time.sleep(0.000010)
        self.cs.off()

    def push_frame(self, img_1bit: Image.Image) -> None:
        import time as _time

        hw_img = img_1bit.convert("1")
        if self.rotate_180:
            # Adafruit #4694 PCB is mounted 180-deg rotated in the GemmaDex 2.0 lid bezel
            hw_img = hw_img.transpose(Image.Transpose.ROTATE_180)
        raw = hw_img.tobytes()  # 400x240 / 8 = 12,000 bytes (50 bytes/row, MSB = x=0)
        row_bytes = SHARP_WIDTH // 8
        cmd = self.CMD_WRITE | (self.CMD_VCOM if self._vcom else 0x00)
        self._vcom = not self._vcom

        # Transmit in 16-line CS-framed packets (834 bytes << 4096B spidev bufsiz):
        # avoids kernel mid-line chunk splits and hardware-resets the LS027B7DH01 shift register 15x/frame!
        batch_lines = 16
        for y0 in range(0, SHARP_HEIGHT, batch_lines):
            pkt = bytearray([cmd])
            for y in range(y0, min(SHARP_HEIGHT, y0 + batch_lines)):
                pkt.append(_BIT_REVERSE[y + 1])  # 1-indexed gate line address is LSB-first on wire
                pkt.extend(raw[y * row_bytes : (y + 1) * row_bytes])
                pkt.append(0x00)
            pkt.append(0x00)

            self.cs.on()
            _time.sleep(0.000012)  # LS027B7DH01 tsSCS >= 6 us setup margin
            self.spi.xfer2(list(pkt))
            _time.sleep(0.000008)  # LS027B7DH01 thSCS >= 2 us hold margin
            self.cs.off()
            _time.sleep(0.000006)  # twSCSL >= 2 us CS-low latch reset between batches

    def close(self) -> None:
        try:
            self.cs.off()
            self.cs.close()
        except Exception:
            pass
        try:
            self.spi.close()
        except Exception:
            pass


class SharpMemoryDisplay:
    """
    High-contrast 400x240 1-bit Sharp Memory Display controller & minimalist field card engine.
    Supports hardware SPI output on Pi 5 and software PNG / Pygame preview on desktop.
    """

    MARGIN_X = 18

    def __init__(
        self,
        width: int = SHARP_WIDTH,
        height: int = SHARP_HEIGHT,
        cs_pin: int = SHARP_CS,
        baudrate: int = SHARP_BAUDRATE,
        output_path: str = "/tmp/gemmadex/sharp_frame.png",
        enable_hardware: bool = True,
        auto_vcom: bool = True,
        rotate_180: Optional[bool] = None,
    ):
        self.width = width
        self.height = height
        self.cs_pin = cs_pin
        self.baudrate = baudrate
        if rotate_180 is None:
            rotate_180 = os.environ.get("SHARP_ROTATE_180", "1").strip() not in ("0", "false", "False")
        self.rotate_180 = bool(rotate_180)
        self.output_path = Path(output_path)
        self.output_path.parent.mkdir(parents=True, exist_ok=True)

        self.backend_type = "pillow_sim"
        self._blinka_display = None
        self._spidev_display: Optional[_SpidevSharpBackend] = None
        self._lock = threading.Lock()

        # Oversized Swiss-style 1-bit typography for effortless arm's-length & camera legibility on 2.7" (400x240)
        # Header & footer badges prefer DejaVuSans-Bold at 18px for wide, symmetric M/W stem spacing in 1-bit.
        self.font_header = _load_font(18, bold=True, mono=False, prefer_dejavu=True)
        self.font_title = _load_font(33, bold=True, mono=False)
        self.font_title_compact = _load_font(27, bold=True, mono=False)
        self.font_title_sm = _load_font(23, bold=True, mono=False)
        self.font_brand = _load_font(68, bold=True, mono=False)
        self.font_subhead = _load_font(27, bold=True, mono=False)
        self.font_sci = _load_font(20, bold=False, mono=False, italic=True)
        self.font_q_head = _load_font(18, bold=True, mono=False, prefer_dejavu=True)
        self.font_body = _load_font(25, bold=True, mono=False)
        self.font_body_compact = _load_font(22, bold=True, mono=False)
        self.font_badge = _load_font(16, bold=True, mono=False)
        self.font_legend = _load_font(16, bold=True, mono=False)

        # Paging / scroll state for active specimen or Q&A card
        self.scroll_offset: int = 0
        self.max_scroll_offset: int = 0
        self.visible_lines: int = 3
        self.total_lines: int = 0
        self._last_card_kwargs: Optional[Dict[str, Any]] = None
        self._last_mode: str = "idle"
        self.last_image: Image.Image = Image.new("1", (self.width, self.height), 1)

        self._vcom_stop = threading.Event()
        self._vcom_thread: Optional[threading.Thread] = None

        if enable_hardware:
            self._init_hardware()
            if auto_vcom and self.has_hardware:
                self.start_vcom_maintenance(interval_s=2.5)

    @property
    def has_hardware(self) -> bool:
        return self.backend_type in ("blinka_sharp", "spidev_sharp")

    def _init_hardware(self) -> None:
        # 1. Primary on Pi 5: Direct Linux spidev0.0 + gpiozero (500 kHz 16-line CS-framed packets)
        spidev_node = f"/dev/spidev{SHARP_SPI_BUS}.{SHARP_SPI_DEV}"
        if os.path.exists(spidev_node):
            try:
                self._spidev_display = _SpidevSharpBackend(
                    SHARP_SPI_BUS,
                    SHARP_SPI_DEV,
                    self.cs_pin,
                    self.baudrate,
                    rotate_180=self.rotate_180,
                )
                self.backend_type = "spidev_sharp"
                rot_s = ", 180-deg flip" if self.rotate_180 else ""
                print(f"📟 Sharp 2.7\" Memory Display ({self.width}x{self.height}) online via spidev0.0 (500 kHz CS-framed{rot_s}).")
                return
            except Exception as e:
                self._spidev_display = None
                print(f"ℹ️ Sharp spidev0.0 init skipped ({e}); trying Blinka fallback...")

        # 2. Fallback: Adafruit CircuitPython SharpMemoryDisplay via Blinka
        try:
            import board
            import busio
            import digitalio
            import adafruit_sharpmemorydisplay

            spi = busio.SPI(board.SCK, MOSI=board.MOSI)
            cs = digitalio.DigitalInOut(getattr(board, f"D{self.cs_pin}"))
            self._blinka_display = adafruit_sharpmemorydisplay.SharpMemoryDisplay(
                spi, cs, self.width, self.height, baudrate=min(int(self.baudrate), 500_000)
            )
            self.backend_type = "blinka_sharp"
            print(f"📟 Sharp 2.7\" Memory Display ({self.width}x{self.height}) online via Blinka SPI0.")
            return
        except Exception:
            self._blinka_display = None

    def start_vcom_maintenance(self, interval_s: float = 2.5) -> None:
        """Maintains AC VCOM polarity AND self-heals the active 1-bit frame if the lid ribbon blips."""
        if not self.has_hardware:
            return
        if self._vcom_thread is not None and self._vcom_thread.is_alive():
            return
        self._vcom_stop.clear()

        def _loop():
            while not self._vcom_stop.wait(interval_s):
                with self._lock:
                    try:
                        if self._blinka_display is not None:
                            hw_im = self.last_image.transpose(Image.Transpose.ROTATE_180) if self.rotate_180 else self.last_image
                            self._blinka_display.image(hw_im)
                            self._blinka_display.show()
                        elif self._spidev_display is not None:
                            self._spidev_display.push_frame(self.last_image)
                    except Exception:
                        pass

        self._vcom_thread = threading.Thread(target=_loop, name="sharp-vcom", daemon=True)
        self._vcom_thread.start()

    # ------------------------------------------------------------------
    # Crisp 1-bit drawing & optical ink-bbox centering helpers
    # ------------------------------------------------------------------

    INK = 0
    PAPER = 255

    @staticmethod
    def _text_w(draw: ImageDraw.ImageDraw, text: str, font: ImageFont.ImageFont) -> int:
        if not text:
            return 0
        bbox = draw.textbbox((0, 0), text, font=font)
        return bbox[2] - bbox[0]

    @staticmethod
    def _draw_centered_y(
        draw: ImageDraw.ImageDraw,
        x: float,
        cy: float,
        text: str,
        font: ImageFont.ImageFont,
        fill: int,
        align: str = "left",
        cap_ref: bool = False,
    ) -> None:
        """Positions glyph ink vertically dead-center on `cy` using true FreeType ink bbox."""
        if not text:
            return
        bb = draw.textbbox((0, 0), text, font=font)
        vbb = draw.textbbox((0, 0), "H", font=font) if cap_ref else bb
        ty = int(round(cy - (vbb[1] + vbb[3]) * 0.5))
        if align == "center":
            tx = int(round(x - (bb[0] + bb[2]) * 0.5))
        elif align == "right":
            tx = int(round(x - bb[2]))
        else:
            tx = int(round(x - bb[0]))
        draw.text((tx, ty), text, font=font, fill=fill)

    @classmethod
    def _fit_text_px(
        cls,
        draw: ImageDraw.ImageDraw,
        text: str,
        font: ImageFont.ImageFont,
        max_width: int,
    ) -> str:
        s = " ".join(str(text or "").split()).strip()
        if not s or cls._text_w(draw, s, font) <= max_width:
            return s
        while len(s) > 4 and cls._text_w(draw, s + "…", font) > max_width:
            s = s[:-1].rstrip()
        return s.rstrip(".,;:·-") + "…"

    @classmethod
    def _wrap_text_px(
        cls,
        draw: ImageDraw.ImageDraw,
        text: str,
        font: ImageFont.ImageFont,
        max_width: int,
    ) -> List[str]:
        """Pixel-exact word wrapper for razor-sharp 1-bit column layout."""
        if not text:
            return []
        paragraphs = [p.strip() for p in str(text).splitlines() if p.strip()]
        wrapped: List[str] = []
        for para in paragraphs:
            words = para.split()
            cur: List[str] = []
            for word in words:
                trial = " ".join(cur + [word])
                if cls._text_w(draw, trial, font) <= max_width or not cur:
                    cur.append(word)
                else:
                    wrapped.append(" ".join(cur))
                    cur = [word]
            if cur:
                wrapped.append(" ".join(cur))
        return wrapped

    @staticmethod
    def _format_dex_no(dex_number: str) -> str:
        digits = re.sub(r"\D+", "", str(dex_number or "001"))
        num = int(digits) if digits else 1
        return f"NO. {num:03d}"

    @classmethod
    def _draw_compass_emblem(cls, draw: ImageDraw.ImageDraw, cx: int, cy: int, r: int = 20) -> None:
        """Minimalist 1-bit botanical/field-compass reticle for standby screen."""
        draw.ellipse([cx - r, cy - r, cx + r, cy + r], outline=cls.INK, width=2)
        draw.ellipse([cx - 3, cy - 3, cx + 3, cy + 3], fill=cls.INK)
        for dx, dy in ((0, -1), (1, 0), (0, 1), (-1, 0)):
            x0 = cx + dx * (r - 6)
            y0 = cy + dy * (r - 6)
            x1 = cx + dx * (r + 5)
            y1 = cy + dy * (r + 5)
            draw.line([(x0, y0), (x1, y1)], fill=cls.INK, width=2)
        draw.polygon(
            [(cx, cy - r + 7), (cx + 4, cy), (cx, cy + r - 7), (cx - 4, cy)],
            outline=cls.INK,
            fill=cls.PAPER,
        )
        draw.polygon([(cx, cy - r + 7), (cx + 4, cy), (cx, cy), (cx - 4, cy)], fill=cls.INK)

    @classmethod
    def _draw_pill_icon(cls, draw: ImageDraw.ImageDraw, x: int, y: int) -> None:
        """Draws a crisp 13x7 solid 1-bit horizontal pill glyph matching the BTN_PILL control."""
        draw.rounded_rectangle([x, y, x + 12, y + 6], radius=3, fill=cls.INK)

    @classmethod
    def _draw_nav_arrows(cls, draw: ImageDraw.ImageDraw, x: int, cy: int) -> None:
        """Draws crisp pixel left/right triangles (◀ ▶) optically centered on `cy`."""
        draw.polygon([(x, cy), (x + 6, cy - 5), (x + 6, cy + 5)], fill=cls.INK)
        draw.polygon([(x + 17, cy), (x + 11, cy - 5), (x + 11, cy + 5)], fill=cls.INK)

    @classmethod
    def _draw_up_down_arrows(cls, draw: ImageDraw.ImageDraw, x: int, cy: int, fill: int = 0) -> None:
        """Draws crisp pixel up/down triangles optically centered on `cy`."""
        draw.polygon([(x + 4, cy - 7), (x, cy - 2), (x + 8, cy - 2)], fill=fill)
        draw.polygon([(x + 4, cy + 7), (x, cy + 2), (x + 8, cy + 2)], fill=fill)

    def _draw_inverted_header(
        self,
        draw: ImageDraw.ImageDraw,
        left_text: str,
        right_text: str = "",
    ) -> None:
        """Draws a high-contrast solid black Mode bar (y=8..44, cy=26) with centered 18px inverted text."""
        mx = 12
        y0, y1 = 8, 44
        cy = (y0 + y1) * 0.5
        bar = [mx, y0, self.width - mx - 1, y1]
        draw.rounded_rectangle(bar, radius=7, fill=self.INK)

        right_clean = (right_text or "").strip()
        rw = self._text_w(draw, right_clean, self.font_header) if right_clean else 0
        max_lw = (self.width - 2 * mx - 24) - (rw + 16 if right_clean else 0)
        left_clean = self._fit_text_px(draw, left_text, self.font_header, max(60, max_lw))

        self._draw_centered_y(draw, mx + 12, cy, left_clean, self.font_header, self.PAPER, align="left", cap_ref=True)
        if right_clean:
            self._draw_centered_y(
                draw, self.width - mx - 12, cy, right_clean, self.font_header, self.PAPER, align="right", cap_ref=True
            )

    @staticmethod
    def _draw_action_button_icon(draw: ImageDraw.ImageDraw, x: int, y: int, where: str) -> None:
        """Draws an 11 x 11 px diamond of four dots (the action-button cluster) with `where` enlarged."""
        centres = {"north": (5, 2), "east": (8, 5), "south": (5, 8), "west": (2, 5)}
        for name, (cx, cy) in centres.items():
            if name == where:
                draw.ellipse([x + cx - 2, y + cy - 2, x + cx + 2, y + cy + 2], fill=0)
            else:
                draw.point((x + cx, y + cy), fill=0)

    def _draw_whisper_footer(
        self,
        draw: ImageDraw.ImageDraw,
        has_multiple: bool = False,
        page_indicator: str = "",
        left_label: str = "",
    ) -> None:
        """
        Draws a clean minimalist footer rule at y=204..205 with centered status/page indicator
        on foot_cy=221.0 and balanced top/bottom bezel breathing room.
        """
        mx = 12
        draw.rectangle([mx, 204, self.width - mx - 1, 205], fill=self.INK)

        foot_cy = 221.0
        if left_label:
            self._draw_centered_y(draw, mx, foot_cy, left_label, self.font_badge, self.INK, align="left", cap_ref=True)
        elif has_multiple:
            self._draw_nav_arrows(draw, mx, int(round(foot_cy)))
            self._draw_centered_y(draw, mx + 24, foot_cy, "BROWSE", self.font_badge, self.INK, align="left", cap_ref=True)

        if page_indicator:
            pw = self._text_w(draw, page_indicator, self.font_badge)
            bx1 = self.width - mx
            bx0 = bx1 - pw - 34
            draw.rounded_rectangle([bx0, 209, bx1, 233], radius=6, fill=self.INK)
            self._draw_up_down_arrows(draw, bx0 + 9, int(round(foot_cy)), fill=self.PAPER)
            self._draw_centered_y(
                draw, bx1 - 9, foot_cy, page_indicator, self.font_badge, self.PAPER, align="right", cap_ref=True
            )

    def _commit_frame(self, img: Image.Image, save_path: Optional[str] = None) -> str:
        """Thresholds grayscale buffer cleanly (zero dither, crisp stems) to 1-bit PNG + SPI0 panel."""
        out = Path(save_path) if save_path else self.output_path
        out.parent.mkdir(parents=True, exist_ok=True)

        if img.mode == "1":
            img_1bit = img
        else:
            gray = img.convert("L")
            img_1bit = gray.point(lambda v: 255 if v >= 138 else 0, mode="1")

        with self._lock:
            self.last_image = img_1bit
            img_1bit.save(out, "PNG")
            if self._blinka_display is not None:
                try:
                    hw_im = img_1bit.transpose(Image.Transpose.ROTATE_180) if self.rotate_180 else img_1bit
                    self._blinka_display.image(hw_im)
                    self._blinka_display.show()
                except Exception as e:
                    print(f"⚠️ Sharp Blinka SPI refresh error: {e}")
            elif self._spidev_display is not None:
                try:
                    self._spidev_display.push_frame(img_1bit)
                except Exception as e:
                    print(f"⚠️ Sharp spidev refresh error: {e}")

        return str(out)

    # ------------------------------------------------------------------
    # High-level Minimalist 1-Bit Field Cards (400 x 240)
    # ------------------------------------------------------------------

    def render_specimen_card(
        self,
        dex_number: str = "#001",
        species_common: str = "Northern Cardinal",
        species_scientific: str = "Cardinalis cardinalis",
        category: str = "Bird",
        confidence: float = 0.96,
        certainty: str = "certain",
        habitat_badge: str = "NEARCTIC · NATIVE",
        status: str = "Native",
        commentary: str = "",
        diagnostic_traits: str = "",
        safety_note: str = "",
        cutout_image_path: Optional[str] = None,
        is_acoustic: bool = False,
        nav_label: str = "LOG 1/1",
        mode_prefix: str = "SPECIMEN",
        seen_count: int = 1,
        scroll_offset: Optional[int] = None,
        save_path: Optional[str] = None,
    ) -> str:
        """
        Renders the oversized 400x240 1-bit Specimen / Journal Card with bold mode header.
        """
        if scroll_offset is None:
            scroll_offset = self.scroll_offset

        seen_n = max(1, int(seen_count or 1))
        self._last_mode = "specimen"
        self._last_card_kwargs = {
            "dex_number": dex_number,
            "species_common": species_common,
            "species_scientific": species_scientific,
            "category": category,
            "confidence": confidence,
            "certainty": certainty,
            "habitat_badge": habitat_badge,
            "status": status,
            "commentary": commentary,
            "diagnostic_traits": diagnostic_traits,
            "safety_note": safety_note,
            "cutout_image_path": cutout_image_path,
            "is_acoustic": is_acoustic,
            "nav_label": nav_label,
            "mode_prefix": mode_prefix,
            "seen_count": seen_n,
        }

        img = Image.new("L", (self.width, self.height), self.PAPER)
        draw = ImageDraw.Draw(img)
        mx = 12
        inner_w = self.width - 2 * mx  # 376 px

        # 1. High-Contrast Inverted Black Mode Header Bar (y = 8..44)
        digits = re.sub(r"\D+", "", str(dex_number or "001"))
        num_str = f"#{int(digits):03d}" if digits else "#001"
        cnt_tag = f" ×{seen_n}" if seen_n > 1 else ""

        combined_low = f"{status} {safety_note}".lower()
        benign_note = ("non-toxic" in combined_low) or ("predator" in combined_low)
        is_hazard = (not benign_note) and any(
            k in combined_low for k in ("deadly", "toxic", "danger", "poison", "do not consume")
        )
        taxon = format_taxon_tag(category)
        prefix_up = (mode_prefix or "SPECIMEN").strip().upper()
        if is_hazard:
            left_hdr = f"! TOXIC · {num_str}{cnt_tag}"
        else:
            left_hdr = f"{prefix_up} · {num_str}{cnt_tag}"

        conf_pct = int(round(float(confidence or 0.95) * 100.0))
        if is_acoustic:
            right_hdr = "AUDIO"
        elif certainty == "possible" or conf_pct < 55:
            right_hdr = "POSSIBLE"
        else:
            right_hdr = taxon

        self._draw_inverted_header(draw, left_hdr, right_hdr)

        # 2. Oversized Common Name (33px / 27px / 23px Bold) + Italic Scientific Binomial (20px)
        common_raw = (species_common or "Specimen").strip()
        title_font = self.font_title
        if self._text_w(draw, common_raw, title_font) > inner_w:
            title_font = self.font_title_compact
        if self._text_w(draw, common_raw, title_font) > inner_w:
            title_font = self.font_title_sm
        common_disp = self._fit_text_px(draw, common_raw, title_font, inner_w)
        self._draw_centered_y(draw, mx, 66.0, common_disp, title_font, self.INK, align="left", cap_ref=True)

        sci_disp = self._fit_text_px(draw, (species_scientific or "Field specimen").strip(), self.font_sci, inner_w)
        self._draw_centered_y(draw, mx, 96.0, sci_disp, self.font_sci, self.INK, align="left", cap_ref=True)
        draw.rectangle([mx, 111, self.width - mx - 1, 112], fill=self.INK)

        # 3. Bold 25px Field Notes (3 spacious lines per page, continuous scroll across pages)
        sentences = distill_field_note(
            commentary=commentary,
            diagnostic_traits=diagnostic_traits,
            safety_note=safety_note,
            species_common=species_common,
        )

        full_text = " ".join(sentences)
        all_lines = self._wrap_text_px(draw, full_text, self.font_body, max_width=inner_w)

        self.visible_lines = 3
        self.total_lines = len(all_lines)
        total_pages = max(1, (self.total_lines + self.visible_lines - 1) // self.visible_lines)
        self.max_scroll_offset = max(0, total_pages - 1)
        self.scroll_offset = min(max(int(scroll_offset), 0), self.max_scroll_offset)

        start_ln = self.scroll_offset * self.visible_lines
        visible_slice = all_lines[start_ln : start_ln + self.visible_lines]

        text_cy0 = 129.0
        line_h = 28.5
        for idx, ln in enumerate(visible_slice):
            self._draw_centered_y(
                draw, mx, text_cy0 + idx * line_h, ln, self.font_body, self.INK, align="left", cap_ref=True
            )

        has_multiple = ("/" in nav_label) and not nav_label.endswith("/1")
        page_ind = (
            f"{self.scroll_offset + 1}/{self.max_scroll_offset + 1}"
            if self.max_scroll_offset > 0
            else ""
        )
        left_foot = nav_label if ("/" in nav_label) else f"NO. {num_str.lstrip('#')}"

        self._draw_whisper_footer(draw, has_multiple=has_multiple, page_indicator=page_ind, left_label=left_foot)
        return self._commit_frame(img, save_path=save_path)

    def render_idle_status(
        self,
        sighting_count: int = 0,
        is_listening: bool = False,
        status_hint: str = "",
        mode_label: str = "",
        right_status: str = "",
        save_path: Optional[str] = None,
    ) -> str:
        """
        Renders the bold Mode Plaque on the 400x240 1-bit Sharp display
        (zero button letters — color button badges live on the top color screen).
        """
        self._last_mode = "idle"
        self.scroll_offset = 0
        self.max_scroll_offset = 0
        img = Image.new("L", (self.width, self.height), self.PAPER)
        draw = ImageDraw.Draw(img)
        mx = 12
        inner_w = self.width - 2 * mx

        left_hdr = mode_label.strip().upper() if mode_label else ("VOICE" if is_listening else "CAMERA")
        right_hdr = right_status.strip().upper() if right_status else ("MIC LIVE" if is_listening else "READY")
        self._draw_inverted_header(draw, left_hdr, right_hdr)

        if is_listening:
            self._draw_centered_y(draw, mx, 70.0, "Listening…", self.font_title, self.INK, align="left", cap_ref=True)
            draw.rectangle([mx, 96, self.width - mx - 1, 97], fill=self.INK)
            raw_hint = " ".join((status_hint or "").split())
            if not raw_hint or "PRESS " in raw_hint.upper():
                raw_hint = "Speak clearly into top mic."
            for i, ln in enumerate(self._wrap_text_px(draw, raw_hint, self.font_body, inner_w)[:3]):
                self._draw_centered_y(
                    draw, mx, 118.0 + i * 30.0, ln, self.font_body, self.INK, align="left", cap_ref=True
                )
            self._draw_whisper_footer(draw, has_multiple=False, left_label="LIVE MICROPHONE")
            return self._commit_frame(img, save_path=save_path)

        count_n = max(0, int(sighting_count))
        cnt_str = f"{count_n:02d}"
        mid_band_cy = 90.0
        self._draw_centered_y(
            draw, mx + 2, mid_band_cy, cnt_str, self.font_brand, self.INK, align="left", cap_ref=True
        )

        cw = self._text_w(draw, cnt_str, self.font_brand)
        lx = mx + cw + 18
        noun = "LOGGED" if count_n > 0 else "FIELD LOG"
        self._draw_centered_y(draw, lx, mid_band_cy - 14.0, noun, self.font_subhead, self.INK, align="left", cap_ref=True)
        sub_lbl = "IN JOURNAL" if count_n > 0 else "EMPTY"
        self._draw_centered_y(draw, lx, mid_band_cy + 16.0, sub_lbl, self.font_badge, self.INK, align="left", cap_ref=True)

        self._draw_compass_emblem(draw, cx=self.width - mx - 26, cy=int(round(mid_band_cy)), r=22)

        draw.rectangle([mx, 136, self.width - mx - 1, 137], fill=self.INK)
        standby_line = "Point camera & scan"
        self._draw_centered_y(
            draw, mx, 171.0, standby_line, self.font_title_compact, self.INK, align="left", cap_ref=True
        )

        self._draw_whisper_footer(
            draw,
            has_multiple=(count_n > 1),
            left_label="" if count_n > 1 else "OFFLINE AI READY",
        )
        return self._commit_frame(img, save_path=save_path)

    def render_mode_card(
        self,
        mode_label: str,
        right_label: str = "",
        title: str = "",
        subtitle: str = "",
        body: str = "",
        footer_left: str = "",
        paginate: bool = False,
        scroll_offset: Optional[int] = None,
        save_path: Optional[str] = None,
    ) -> str:
        """Renders a bold, legible 1-bit Mode & Detail Card (Guide, System, Ask Idle/Typing, Empty Journal)."""
        if scroll_offset is None:
            scroll_offset = self.scroll_offset if paginate else 0
        self._last_mode = "mode_card"
        self._last_card_kwargs = {
            "mode_label": mode_label,
            "right_label": right_label,
            "title": title,
            "subtitle": subtitle,
            "body": body,
            "footer_left": footer_left,
            "paginate": paginate,
        }

        img = Image.new("L", (self.width, self.height), self.PAPER)
        draw = ImageDraw.Draw(img)
        mx = 12
        inner_w = self.width - 2 * mx

        self._draw_inverted_header(draw, mode_label.upper(), right_label.upper())

        y = 50
        if title:
            t_raw = title.strip()
            tf = self.font_title
            if self._text_w(draw, t_raw, tf) > inner_w:
                tf = self.font_title_compact
            if self._text_w(draw, t_raw, tf) > inner_w:
                tf = self.font_title_sm
            t_disp = self._fit_text_px(draw, t_raw, tf, inner_w)
            self._draw_centered_y(draw, mx, y + 16.0, t_disp, tf, self.INK, align="left", cap_ref=True)
            y += 37

        if subtitle:
            s_disp = self._fit_text_px(draw, subtitle.strip(), self.font_sci, inner_w)
            self._draw_centered_y(draw, mx, y + 10.0, s_disp, self.font_sci, self.INK, align="left", cap_ref=True)
            y += 24

        draw.rectangle([mx, y, self.width - mx - 1, y + 1], fill=self.INK)
        y += 10

        page_ind = ""
        if body:
            max_l = max(1, (206 - y) // 28)
            all_b = self._wrap_text_px(draw, " ".join(body.split()), self.font_body, inner_w)
            if paginate:
                self.visible_lines = max_l
                self.total_lines = len(all_b)
                total_pages = max(1, (self.total_lines + max_l - 1) // max_l)
                self.max_scroll_offset = max(0, total_pages - 1)
                self.scroll_offset = min(max(int(scroll_offset), 0), self.max_scroll_offset)
                start_ln = self.scroll_offset * max_l
                vis_lines = all_b[start_ln : start_ln + max_l]
                if self.max_scroll_offset > 0:
                    page_ind = f"{self.scroll_offset + 1}/{self.max_scroll_offset + 1}"
            else:
                self.scroll_offset = 0
                self.max_scroll_offset = 0
                if len(all_b) > max_l:
                    vis_lines = list(all_b[: max_l - 1])
                    vis_lines.append(
                        self._fit_text_px(draw, " ".join(all_b[max_l - 1 :]), self.font_body, inner_w)
                    )
                else:
                    vis_lines = all_b

            for idx, ln in enumerate(vis_lines):
                self._draw_centered_y(
                    draw, mx, y + 8.0 + idx * 28.5, ln, self.font_body, self.INK, align="left", cap_ref=True
                )
        else:
            self.scroll_offset = 0
            self.max_scroll_offset = 0

        self._draw_whisper_footer(draw, has_multiple=False, page_indicator=page_ind, left_label=footer_left)
        return self._commit_frame(img, save_path=save_path)

    def render_live_radar_card(
        self,
        spectrum_bands: Optional[List[float]] = None,
        detections: Optional[List[Dict[str, Any]]] = None,
        af_locked: bool = True,
        lens_distance_cm: Optional[float] = 18.0,
        zoom_level: float = 1.0,
        biome_label: str = "Nearctic Woodland",
        lat: float = 40.7851,
        lon: float = -73.9683,
        is_listening: bool = False,
        sighting_count: int = 0,
        save_path: Optional[str] = None,
    ) -> str:
        """Backwards-compatible standby / acoustic card entry point."""
        self._last_mode = "radar"
        dets = detections or []
        if is_listening and dets:
            top = dets[0]
            cname = str(top.get("species_common", "Bird Vocalization"))
            sname = str(top.get("species_scientific", "Acoustic detection"))
            return self.render_specimen_card(
                dex_number="#001",
                species_common=cname,
                species_scientific=sname,
                category="AVIAN",
                commentary="Identified offline from live birdsong.",
                is_acoustic=True,
                save_path=save_path,
            )

        hint = "Listening for birdsong…" if is_listening else ""
        return self.render_idle_status(
            sighting_count=sighting_count,
            is_listening=is_listening,
            status_hint=hint,
            mode_label="BIRD AUDIO" if is_listening else "CAMERA",
            save_path=save_path,
        )

    def render_unidentified_card(
        self,
        reason: str = "",
        hint: str = "Move closer & center subject.",
        save_path: Optional[str] = None,
        title: str = "Not Identified",
        status_label: str = "NO MATCH",
    ) -> str:
        """Renders a clear 400x240 1-bit card when a scan abstains.

        `title` / `status_label` distinguish *why*: an unclear or cluttered
        frame ("Focus on One Subject" / "REFRAME") from a clear frame the
        model simply does not recognize ("Not Identified" / "NO MATCH").
        """
        self._last_mode = "unidentified"
        self._last_card_kwargs = {"reason": reason, "hint": hint, "title": title,
                                  "status_label": status_label}
        self.scroll_offset = 0
        self.max_scroll_offset = 0

        img = Image.new("L", (self.width, self.height), self.PAPER)
        draw = ImageDraw.Draw(img)
        mx = 12
        inner_w = self.width - 2 * mx

        self._draw_inverted_header(draw, "CAMERA", (status_label or "NO MATCH").upper())
        t_raw = (title or "Not Identified").strip()
        tf = self.font_title
        if self._text_w(draw, t_raw, tf) > inner_w:
            tf = self.font_title_compact
        if self._text_w(draw, t_raw, tf) > inner_w:
            tf = self.font_title_sm
        self._draw_centered_y(draw, mx, 70.0, self._fit_text_px(draw, t_raw, tf, inner_w), tf, self.INK,
                              align="left", cap_ref=True)
        draw.rectangle([mx, 96, self.width - mx - 1, 97], fill=self.INK)

        msg = " ".join(str(reason or "Move closer & center subject.").split())
        body_font = self.font_body
        line_h = 28.5
        body_lines = self._wrap_text_px(draw, msg, body_font, max_width=inner_w)
        if len(body_lines) > 3:
            body_font = self.font_body_compact
            line_h = 26.5
            body_lines = self._wrap_text_px(draw, msg, body_font, max_width=inner_w)
        if len(body_lines) > 3:
            body_lines = list(body_lines[:2]) + [
                self._fit_text_px(draw, " ".join(body_lines[2:]), body_font, inner_w)
            ]
        for idx, ln in enumerate(body_lines):
            self._draw_centered_y(
                draw, mx, 117.0 + idx * line_h, ln, body_font, self.INK, align="left", cap_ref=True
            )

        self._draw_whisper_footer(draw, has_multiple=False, left_label="READY TO RESCAN")
        return self._commit_frame(img, save_path=save_path)

    def render_ask_card(
        self,
        question: str,
        answer: str,
        species_context: str = "",
        scroll_offset: Optional[int] = None,
        save_path: Optional[str] = None,
    ) -> str:
        """Renders the 400x240 1-bit Field Q&A Answer Card (primary Q&A reading surface)."""
        if scroll_offset is None:
            scroll_offset = self.scroll_offset
        self._last_mode = "ask"
        self._last_card_kwargs = {
            "question": question,
            "answer": answer,
            "species_context": species_context,
        }

        img = Image.new("L", (self.width, self.height), self.PAPER)
        draw = ImageDraw.Draw(img)
        mx = 12
        inner_w = self.width - 2 * mx

        ctx_tag = (species_context or "OFFLINE").strip().upper()[:16]
        self._draw_inverted_header(draw, "ASK", ctx_tag)

        # Oversized 25px Bold answer text (5 crisp lines per page)
        ans_clean = " ".join((answer or "Thinking…").split()).strip()
        a_lines = self._wrap_text_px(draw, ans_clean, self.font_body, max_width=inner_w)
        line_h = 28.0

        self.visible_lines = 5
        self.total_lines = len(a_lines)
        total_pages = max(1, (self.total_lines + self.visible_lines - 1) // self.visible_lines)
        self.max_scroll_offset = max(0, total_pages - 1)
        self.scroll_offset = min(max(int(scroll_offset), 0), self.max_scroll_offset)

        start_ln = self.scroll_offset * self.visible_lines
        for i, al in enumerate(a_lines[start_ln : start_ln + self.visible_lines]):
            self._draw_centered_y(
                draw, mx, 63.0 + i * line_h, al, self.font_body, self.INK, align="left", cap_ref=True
            )

        page_ind = (
            f"{self.scroll_offset + 1}/{self.max_scroll_offset + 1}"
            if self.max_scroll_offset > 0
            else ""
        )
        self._draw_whisper_footer(draw, has_multiple=False, page_indicator=page_ind, left_label="ANSWER")
        return self._commit_frame(img, save_path=save_path)

    def scroll_by(self, delta_lines: int) -> str:
        """Scrolls the active specimen, guide, or Q&A text by `delta_lines` (DPAD_UP=-1, DPAD_DOWN=+1)."""
        new_off = min(max(self.scroll_offset + int(delta_lines), 0), self.max_scroll_offset)
        self.scroll_offset = new_off
        if self._last_mode == "specimen" and self._last_card_kwargs is not None:
            return self.render_specimen_card(**self._last_card_kwargs, scroll_offset=new_off)
        if self._last_mode == "ask" and self._last_card_kwargs is not None:
            return self.render_ask_card(**self._last_card_kwargs, scroll_offset=new_off)
        if self._last_mode == "mode_card" and self._last_card_kwargs is not None:
            return self.render_mode_card(**self._last_card_kwargs, scroll_offset=new_off)
        return str(self.output_path)

    def render_specimen_badge(
        self,
        dex_number: str,
        species_common: str,
        species_scientific: str,
        category: str,
        status: str,
        cutout_image_path: Optional[str] = None,
        is_acoustic: bool = False,
        confidence: float = 0.95,
        commentary: str = "",
        habitat_badge: str = "",
        diagnostic_traits: str = "",
        safety_note: str = "",
    ) -> str:
        """Drop-in compatible entry point replacing EinkSpecimenDisplay.render_specimen_badge()."""
        self.scroll_offset = 0
        return self.render_specimen_card(
            dex_number=dex_number,
            species_common=species_common,
            species_scientific=species_scientific,
            category=category,
            confidence=confidence,
            habitat_badge=habitat_badge or status,
            status=status,
            commentary=commentary,
            diagnostic_traits=diagnostic_traits,
            safety_note=safety_note,
            cutout_image_path=cutout_image_path,
            is_acoustic=is_acoustic,
            scroll_offset=0,
        )

    # ------------------------------------------------------------------
    # Desktop / Pygame Silver-Paper Metallic Conversion Helpers
    # ------------------------------------------------------------------

    def to_rgb_image(
        self,
        fg_rgb: Tuple[int, int, int] = (20, 24, 22),
        bg_rgb: Tuple[int, int, int] = (214, 219, 210),
        textured: bool = False,
    ) -> Image.Image:
        """
        Renders the 1-bit buffer with authentic Sharp Memory LCD silver-paper tones.
        When `textured=True`, adds a subtle directional metallic sheen for studio previews.
        """
        with self._lock:
            mono = self.last_image.convert("L")
        base = ImageOps.colorize(mono, black=fg_rgb, white=bg_rgb)
        if not textured:
            return base

        w, h = base.size
        grad = Image.new("L", (w, h), 128)
        gpx = grad.load()
        for y in range(h):
            row_bias = int(7.0 * math.cos((y / max(1, h - 1)) * math.pi))
            for x in range(w):
                col_bias = int(5.0 * math.cos((x / max(1, w - 1)) * math.pi * 0.85))
                gpx[x, y] = max(0, min(255, 128 + row_bias + col_bias))

        highlight = ImageOps.colorize(grad, black=(198, 204, 194), white=(228, 232, 224))
        return Image.composite(highlight, base, mono)

    def to_pygame_surface(
        self,
        fg_rgb: Tuple[int, int, int] = (20, 24, 22),
        bg_rgb: Tuple[int, int, int] = (214, 219, 210),
    ) -> Any:
        """Converts the current 400x240 1-bit Sharp frame to a Pygame Surface on demand."""
        import pygame

        rgb = self.to_rgb_image(fg_rgb=fg_rgb, bg_rgb=bg_rgb)
        return pygame.image.fromstring(rgb.tobytes(), rgb.size, "RGB")

    def close(self) -> None:
        self._vcom_stop.set()
        if self._vcom_thread is not None and self._vcom_thread.is_alive():
            self._vcom_thread.join(timeout=0.3)
        self._vcom_thread = None
        if self._spidev_display is not None:
            self._spidev_display.close()
            self._spidev_display = None
        self._blinka_display = None
        self.backend_type = "pillow_sim"
