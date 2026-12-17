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

"""
GemmaDex handheld biodiversity field UI (pygame-ce).

Display architecture (vertical flip-communicator layout):
  1. Upper lid, top window — Color touchscreen (Waveshare 3.5" DSI IPS, 640x480 or 800x480):
     - Visuals, clear status badges, and large thumb-friendly touch controls.
     - Mode 1 (`viewfinder`): Full-bleed live camera feed, corner L-brackets, zoom pill,
       journal button, and tap-to-scan shutter.
     - Mode 2 (`specimen`): Unobstructed specimen photo or rounded specimen card on the
       collector stage, with a clear status badge (`#001` plaque, or on abstention
       `FOCUS ON ONE SUBJECT` / `NOT IDENTIFIED` + `SCAN AGAIN`),
       while species names and field notes live on the lower Sharp display without duplication.
     - Mode 3 (`collection`): Responsive specimen card grid with D-Pad / touch selection.
     - Mode 4 (`ask_console`): Oversized thumb keyboard (79 px keys, 22 px keycaps) and
       large-type Question + Controls deck while full Q&A answers render on the Sharp screen.
     - Mode 5 (`guide`): Offline biodiversity & wilderness first-aid reference cards.
     - Mode 6 (`system`): Storage gauge, Pi 5 thermal/power stats, readiness, brightness/night
       red dimmer, narrator mute toggle, and 2-tap journal reset.
     - Mode 7 (`listening` | `ask`): 23-bar voice/bioacoustics waveform.
  2. Upper lid, lower window — Sharp 2.7" Memory LCD (400x240 1-bit SPI):
     - Primary text reading surface: species plaque, unidentified guidance, and Q&A answers.

A short safety notice is shown in the field guide and system views; see
docs/SAFETY.md.
"""

from __future__ import annotations

import argparse
import math
import os
import re
import sys
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont

ROOT_DIR = os.path.dirname(os.path.abspath(__file__))
for _pdir in (
    ROOT_DIR,
    os.path.join(ROOT_DIR, "hardware", "bench"),
    os.path.abspath(os.path.join(ROOT_DIR, "..", "hardware", "bench")),
):
    if os.path.isdir(_pdir) and _pdir not in sys.path:
        sys.path.insert(0, _pdir)

from gemmadex import GemmadexController
from input_controller import InputAction, InputEvent
from sharp_display import _load_font, distill_field_note, format_taxon_tag
from system_telemetry import SystemTelemetrySampler

# ----------------------------------------------------------------------
# Minimalist Industrial Design Palette (Warm Archival Creme + Terracotta + Espresso Ink)
# Harmonized with physical Sunbaked Terracotta + Soft Warm Creme + Espresso shell
# ----------------------------------------------------------------------
# Short safety notices shown on-device (full text: docs/SAFETY.md).
GUIDE_SAFETY_LINE = "Reference only · Not for foraging or medical use"
SYS_SAFETY_LINE = "IDs may err · No foraging/medical use"

COL_PUTTY_SHELL = (212, 88, 54)         # Sunbaked Terracotta outer lid shell (studio preview)
COL_PUTTY_EDGE = (172, 64, 36)          # Terracotta perimeter shadow
COL_BEZEL_CHARCOAL = (239, 233, 220)    # Soft Warm Creme inner dual-screen faceplate
COL_BEZEL_RIM = (212, 204, 188)         # Subtle Warm Creme rabbet keyline
COL_BUMPER_DARK = (86, 62, 50)          # Warm Espresso corner screws / bumpers
COL_HINGE_ORANGE = (217, 83, 47)        # #D9532F Signature Sunbaked Terracotta accent
COL_HINGE_SHADE = (66, 44, 34)          # Espresso hinge barrel (studio preview)
COL_HINGE_HILITE = (238, 112, 76)

COL_BG_OS = (244, 239, 228)             # #F4EFE4 Warm Archival Paper backdrop
COL_TOPBAR_BG = (236, 230, 216)         # #ECE6D8 Soft Warm Paper header
COL_CARD_BG = (252, 250, 245)           # #FCFAF5 Crisp Archival White specimen card
COL_CARD_MAT = (237, 230, 215)          # #EDE6D7 Collector target ring / specimen mat
COL_CARD_BORDER = (210, 201, 184)       # #D2C9B8 Clean warm keyline
COL_PILL_IDLE = (229, 222, 207)         # #E5DECF Tactile warm button pill

COL_IVORY_BRACKET = (250, 247, 239)     # #FAF7EF Crisp optical framing bracket
COL_OBSIDIAN_VOICE = (244, 239, 228)    # Warm Archival Paper voice canvas
COL_SCRIM_DARK = (18, 17, 15)           # Subtle optical vignette scrim
COL_COMMON_WHITE = (22, 21, 19)         # #161513 Deep Espresso-Black primary ink
COL_SCI_MUTED = (96, 90, 78)            # #605A4E Warm stone secondary ink
COL_DIM_TEXT = (132, 124, 110)          # Tertiary warm label ink
COL_COBALT_MIC = (22, 108, 255)         # #166CFF Cobalt Blue Mic Input (matches Blue Jewel!)
COL_MUSTARD = (232, 163, 23)            # #E8A317 Warm Mustard (matches Speaking Jewel!)
COL_WAVE_ORANGE = (22, 108, 255)
COL_WAVE_IVORY = (118, 166, 248)

COL_GREEN_OK = (28, 142, 74)            # #1C8E4A Botanical Green
COL_AMBER_WARN = (208, 128, 12)         # #D0800C Warm Amber
COL_RED_TOXIC = (214, 40, 40)           # #D62828 Signal Red Hazard / Low Battery

# Physical 4-Button Cap Color Legend (matches hardware renders & assembly manual)
COL_BTN_SCAN = (214, 40, 40)            # East cap (red): Primary / Scan / Select / Toggle
COL_BTN_BACK = (22, 108, 255)           # South cap (blue): Back / Journal / Cancel
COL_BTN_ASK = (232, 163, 23)            # North cap (yellow): Voice Ask
COL_BTN_LISTEN = (54, 50, 46)           # West cap (charcoal): Bird Audio Listen

DSI_W, DSI_H = 800, 480
DUAL_W, DUAL_H = 900, 920
SHARP_SCALED_W, SHARP_SCALED_H = 560, 336

DISPLAY_PROFILES = ("100%", "75%", "50%", "NIGHT")
GUIDE_FILTERS = ("ALL", "FLORA", "FAUNA", "NOMAD")

GENERAL_CURIOSITY_SPARKS: Tuple[Tuple[str, str], ...] = (
    ("Sky blue?", "Why is the sky blue?"),
    ("Moon dist?", "How far away is the Moon from Earth?"),
    ("Octopus?", "How do octopuses change color so fast?"),
    ("Transistor?", "Who invented the transistor and when?"),
    ("Sourdough?", "What makes sourdough bread rise?"),
    ("Light speed?", "What is the speed of light in kilometers per second?"),
    ("Black holes?", "How do stellar black holes form?"),
    ("Aurora?", "What causes the aurora borealis?"),
    ("Thunder?", "Why does thunder follow lightning?"),
    ("Leaves?", "How does photosynthesis turn sunlight into sugar?"),
    ("Boil water?", "How long should you boil stream water to make it safe?"),
    ("Hike math?", "If I hike 14 miles at 3.5 miles per hour, how long does it take?"),
)

QWERTY_ALPHA_ROWS: Tuple[Tuple[str, ...], ...] = (
    ("Q", "W", "E", "R", "T", "Y", "U", "I", "O", "P"),
    ("A", "S", "D", "F", "G", "H", "J", "K", "L", "?"),
    ("123", "Z", "X", "C", "V", "B", "N", "M", ".", "BKSP"),
)

QWERTY_SYM_ROWS: Tuple[Tuple[str, ...], ...] = (
    ("1", "2", "3", "4", "5", "6", "7", "8", "9", "0"),
    ("+", "-", "*", "/", "=", "%", "(", ")", "'", "?"),
    ("ABC", ",", ".", ":", ";", "!", "$", "#", "&", "BKSP"),
)


def _fit_cover(img: Image.Image, target_w: int, target_h: int) -> Image.Image:
    """Center-crops and scales an RGB image to fill target_w x target_h with zero distortion."""
    src = img.convert("RGB")
    sw, sh = src.size
    if sw <= 0 or sh <= 0:
        return Image.new("RGB", (target_w, target_h), (20, 24, 22))
    scale = max(target_w / float(sw), target_h / float(sh))
    nw = max(target_w, int(round(sw * scale)))
    nh = max(target_h, int(round(sh * scale)))
    resized = src.resize((nw, nh), Image.Resampling.LANCZOS)
    x0 = (nw - target_w) // 2
    y0 = (nh - target_h) // 2
    return resized.crop((x0, y0, x0 + target_w, y0 + target_h))


def _fit_contain_rgba(img: Image.Image, max_w: int, max_h: int) -> Image.Image:
    """Scales an RGBA cutout to fit inside max_w x max_h preserving aspect ratio & alpha."""
    src = img.convert("RGBA")
    # Trim transparent dead margins so the neural cutout fills the collector stage boldly
    alpha_bbox = src.split()[3].getbbox()
    if alpha_bbox:
        src = src.crop(alpha_bbox)
    sw, sh = src.size
    if sw <= 0 or sh <= 0:
        return Image.new("RGBA", (max(1, max_w), max(1, max_h)), (0, 0, 0, 0))
    scale = min(max_w / float(sw), max_h / float(sh))
    nw = max(1, int(round(sw * scale)))
    nh = max(1, int(round(sh * scale)))
    return src.resize((nw, nh), Image.Resampling.LANCZOS)


def _is_photo_card(rgba_img: Image.Image) -> bool:
    """True for rounded-square specimen cards (opaque except anti-aliased
    corners), False for legacy transparent silhouette cutouts."""
    if rgba_img.mode != "RGBA":
        return True
    alpha = rgba_img.split()[3]
    hist = alpha.histogram()
    opaque = sum(hist[250:])
    return opaque >= 0.9 * rgba_img.width * rgba_img.height


def _make_diecut_sticker(rgba_img: Image.Image, border_px: int = 5) -> Image.Image:
    """Wraps a transparent RGBA cutout in a crisp white vinyl die-cut sticker border + soft warm shadow."""
    pad = border_px + 5
    w, h = rgba_img.size
    out = Image.new("RGBA", (w + 2 * pad, h + 2 * pad), (0, 0, 0, 0))
    alpha = Image.new("L", out.size, 0)
    alpha.paste(rgba_img.split()[3], (pad, pad))

    # Dilate alpha for crisp white die-cut vinyl rim (smooth rounded vinyl contour)
    ks = max(3, border_px * 2 + 1)
    if ks % 2 == 0:
        ks += 1
    rim_mask = alpha.filter(ImageFilter.MaxFilter(ks))
    rim_mask = rim_mask.filter(ImageFilter.GaussianBlur(radius=0.8))
    rim_mask = rim_mask.point(lambda p: 255 if p > 88 else int(p * 2.9))

    # Soft warm paper shadow offset slightly downward
    shadow_mask = rim_mask.filter(ImageFilter.GaussianBlur(radius=2.6))
    shadow_layer = Image.new("RGBA", out.size, (48, 40, 30, 0))
    shadow_layer.putalpha(shadow_mask.point(lambda p: int(p * 0.24)))
    out.alpha_composite(shadow_layer, (0, 3))

    white_rim = Image.new("RGBA", out.size, (255, 255, 255, 0))
    white_rim.putalpha(rim_mask)
    out.alpha_composite(white_rim, (0, 0))
    out.alpha_composite(rgba_img, (pad, pad))
    return out


def _build_vignette_mask(width: int, height: int, max_darkening: float = 0.12) -> Image.Image:
    mask = Image.new("L", (width, height), 255)
    px = mask.load()
    cx = (width - 1) * 0.5
    cy = (height - 1) * 0.5
    inv_rx = 1.0 / max(1.0, cx)
    inv_ry = 1.0 / max(1.0, cy)
    max_r = math.hypot(1.0, 1.0)
    for y in range(height):
        dy = (y - cy) * inv_ry
        for x in range(width):
            dx = (x - cx) * inv_rx
            r = math.hypot(dx, dy) / max_r
            t = max(0.0, (r - 0.42) / 0.58)
            falloff = 1.0 - max_darkening * (t * t)
            px[x, y] = max(0, min(255, int(round(255.0 * falloff))))
    return Image.merge("RGB", (mask, mask, mask))


def _build_bottom_scrim(width: int, height: int, frac: float = 0.28, max_alpha: float = 0.78) -> Image.Image:
    overlay = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    scrim_h = max(1, int(round(height * frac)))
    y_start = height - scrim_h
    draw = ImageDraw.Draw(overlay)
    r, g, b = COL_SCRIM_DARK
    for i in range(scrim_h):
        t = i / float(max(1, scrim_h - 1))
        eased = t * t * (3.0 - 2.0 * t)
        alpha = int(round(255.0 * max_alpha * eased))
        y = y_start + i
        draw.line([(0, y), (width - 1, y)], fill=(r, g, b, alpha))
    return overlay


class GemmadexGUI:
    """
    Dual-screen GemmaDex Field OS controller.
    Supports 100% capacitive touchscreen operation AND physical D-pad, action-button and pill controls,
    scaling cleanly across 640x480 (Waveshare 3.5" DSI) and 800x480 displays.
    """

    def __init__(
        self,
        dual_screen: bool = False,
        headless: bool = False,
        enable_gpio: bool = True,
        dsi_fullscreen: bool = False,
        dsi_rotate_180: Optional[bool] = None,
        controller: Optional[GemmadexController] = None,
    ):
        self.dual_screen = dual_screen
        self.headless = headless
        self.dsi_fullscreen = dsi_fullscreen and not dual_screen
        if dsi_rotate_180 is None:
            dsi_rotate_180 = os.environ.get("DSI_ROTATE_180", "0").strip().lower() in ("1", "true", "yes")
        self.dsi_rotate_180 = bool(dsi_rotate_180) and not self.dual_screen
        self.dsi_w = DSI_W
        self.dsi_h = DSI_H
        self.width = DUAL_W if dual_screen else self.dsi_w
        self.height = DUAL_H if dual_screen else self.dsi_h

        self.pygame = None
        self.screen = None
        self.clock = None
        if not self.headless:
            os.environ.setdefault("DISPLAY", ":0")
            os.environ.setdefault("WAYLAND_DISPLAY", "wayland-0")
            os.environ.setdefault("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")
            # Never open SDL/pygame.mixer on Pi 5 RP1 AAUD PWM (prevents continuous idle speaker carrier hum);
            # GemmadexAudio plays chimes/TTS on demand via pw-play/aplay and releases the device cleanly when idle.
            os.environ.setdefault("SDL_AUDIODRIVER", "dummy")
            import pygame

            self.pygame = pygame
            try:
                pygame.display.init()
            except Exception as exc:
                print(f"⚠️ Wayland/KMS display not attached yet ({exc}); starting with SDL dummy video driver.")
                os.environ["SDL_VIDEODRIVER"] = "dummy"
                pygame.display.init()
            pygame.font.init()
            try:
                if pygame.mixer.get_init():
                    pygame.mixer.quit()
            except Exception:
                pass
            try:
                if self.dsi_fullscreen and os.environ.get("SDL_VIDEODRIVER") != "dummy":
                    info = pygame.display.Info()
                    disp_w = info.current_w if info.current_w > 0 else self.width
                    disp_h = info.current_h if info.current_h > 0 else self.height
                    flags = pygame.FULLSCREEN | pygame.NOFRAME
                    self.screen = pygame.display.set_mode((disp_w, disp_h), flags)
                    actual_w, actual_h = self.screen.get_size()
                    if actual_w > 0 and actual_h > 0:
                        self.dsi_w, self.dsi_h = actual_w, actual_h
                        self.width, self.height = actual_w, actual_h
                    pygame.mouse.set_visible(False)
                else:
                    flags = 0 if os.environ.get("SDL_VIDEODRIVER") == "dummy" else pygame.RESIZABLE
                    self.screen = pygame.display.set_mode((self.width, self.height), flags)
            except Exception as exc:
                print(f"⚠️ Display set_mode fallback to dummy ({exc}).")
                os.environ["SDL_VIDEODRIVER"] = "dummy"
                pygame.display.quit()
                pygame.display.init()
                self.screen = pygame.display.set_mode((self.width, self.height), 0)
            self.screen.fill(COL_OBSIDIAN_VOICE)
            pygame.display.flip()
            caption = (
                "GemmaDex — Stacked Dual-Screen Preview (Color + Sharp 2.7\")"
                if self.dual_screen
                else f"GemmaDex — Field OS ({self.dsi_w}x{self.dsi_h})"
            )
            pygame.display.set_caption(caption)
            self.clock = pygame.time.Clock()

        self.controller = controller or GemmadexController(
            enable_gpio=(enable_gpio and not headless),
            bind_button_callbacks=False,
            defer_heavy_init=(not headless and controller is None),
        )
        self.db = self.controller.db
        self.sharp = self.controller.sharp
        self.input = self.controller.input
        self.light_bar = self.controller.light_bar
        self.telemetry = SystemTelemetrySampler(ttl_s=2.0)

        # Modes: "viewfinder" | "specimen" | "collection" | "ask_console" | "guide" | "system" | "listening" | "ask"
        self.ui_mode = "viewfinder"
        self.specimen_submode = "photo"  # "photo" | "sticker"
        self.current_entry: Optional[Dict[str, Any]] = None
        self.all_entries: List[Dict[str, Any]] = []
        self.current_index = 0
        self.collection_cursor = 0

        # Explicit unidentified-scan state so failed scans show clearly on both screens
        self.scan_unidentified: bool = False
        self.unidentified_msg: str = ""
        # Why the scan abstained: "needs_focus" (cluttered / ambiguous framing),
        # "not_recognized" (clear frame, no confident match) or "no_subject".
        self.unidentified_reason: str = ""
        self.unidentified_title: str = "Not Identified"
        self.unidentified_status: str = "NO MATCH"
        self.unidentified_hint: str = "Move closer & center organism in frame"
        self.unidentified_photo_pil: Optional[Image.Image] = None

        # General & specimen Ask console + oversized touch keyboard state
        self.ask_input_text: str = ""
        self.ask_kb_open: bool = False
        self.ask_kb_symbols: bool = False
        self.ask_context_species: Optional[str] = None
        self.ask_spark_offset: int = 0
        self.ask_spark_cursor: int = 0
        self.qa_history: List[Dict[str, str]] = []
        self.qa_history_idx: int = -1

        # Offline Field Guide state
        self.guide_filter_idx = 0  # 0=ALL, 1=FLORA, 2=FAUNA, 3=NOMAD
        self.guide_index = 0
        self._guide_items_cache: Optional[List[Dict[str, Any]]] = None

        # System & Display Controls
        self.display_profile_idx = 0  # 0=100%, 1=75%, 50%, 3=NIGHT RED
        self._mute_flag_path = Path(os.path.expanduser("~/.gemmadex_mute"))
        self.tts_muted = (not self.headless) and self._mute_flag_path.exists()
        self.system_cursor = 0
        self._delete_confirm_until = 0.0
        self._clear_confirm_until = 0.0
        self._opened_from_collection = False

        self.status_msg = "LIVE"
        self.is_busy = False
        self.busy_label = ""
        self.voice_headline = "Listening…"
        self.voice_subline = ""
        self.shutter_flash_alpha: float = 0.0
        self.toast_msg: str = ""
        self.toast_until: float = 0.0
        self.last_qa: Dict[str, str] = {"question": "", "answer": ""}

        self._cached_photo_path = ""
        self._cached_photo_pil: Optional[Image.Image] = None
        self._thumb_cache: Dict[str, Image.Image] = {}
        self._sticker_cache: Dict[str, Image.Image] = {}
        self._frozen_capture_pil: Optional[Image.Image] = None
        self._hitboxes: List[Tuple[Tuple[int, int, int, int], str, Any]] = []
        self._anim_tick = 0

        # Oversized, minimalist Swiss-style typography scaled for effortless 3.5" DSI legibility & video
        self.f_dex_stamp = _load_font(36, bold=True, mono=True)
        self.f_dex_med = _load_font(19, bold=True, mono=True)
        self.f_live = _load_font(17, bold=True, mono=False)
        self.f_grid_name = _load_font(17, bold=True, mono=False)
        self.f_grid_name_2l = _load_font(14, bold=True, mono=False)
        self.f_mono_xs = _load_font(14, bold=True, mono=True)
        self.f_sans_xs = _load_font(14, bold=True, mono=False)
        self.f_mono_tiny = _load_font(13, bold=True, mono=False)
        self.f_tag = _load_font(14, bold=True, mono=True)
        self.f_tab = _load_font(17, bold=True, mono=False)
        self.f_card_title = _load_font(22, bold=True, mono=False)
        self.f_card_sub = _load_font(16, bold=False, mono=False, italic=True)
        self.f_body = _load_font(18, bold=False, mono=False)
        self.f_body_bold = _load_font(18, bold=True, mono=False)
        self.f_ask_input = _load_font(20, bold=False, mono=False)
        self.f_ask_q = _load_font(25, bold=True, mono=False)
        self.f_key = _load_font(23, bold=True, mono=False)
        self.f_status_big = _load_font(20, bold=True, mono=False)
        self.f_stat_big = _load_font(28, bold=True, mono=False)
        self.f_common = _load_font(32, bold=True, mono=False)
        self.f_common_compact = _load_font(24, bold=True, mono=False)
        self.f_sci = _load_font(18, bold=False, mono=False, italic=True)
        self.f_note = _load_font(18, bold=False, mono=False)
        self.f_voice_main = _load_font(34, bold=True, mono=False)
        self.f_voice_sub = _load_font(20, bold=False, mono=False)
        self.f_busy_pill = _load_font(22, bold=True, mono=False)

        self._vignette_rgb = _build_vignette_mask(self.dsi_w, self.dsi_h, max_darkening=0.12)
        self._specimen_scrim = _build_bottom_scrim(self.dsi_w, self.dsi_h, frac=0.25, max_alpha=0.76)
        self._unid_scrim = _build_bottom_scrim(self.dsi_w, self.dsi_h, frac=0.40, max_alpha=0.88)

        self.refresh_entries(sync_sharp=True)

    # ------------------------------------------------------------------
    # Journal, Cutout Cache & Display State Synchronization
    # ------------------------------------------------------------------

    def _collection_cols(self) -> int:
        return 3

    def show_toast(self, msg: str, duration_sec: float = 3.0) -> None:
        self.toast_msg = msg
        self.toast_until = time.monotonic() + duration_sec

    def _has_microphone(self) -> bool:
        aud = getattr(self.controller, "audio", None)
        if aud is None or not hasattr(aud, "has_input_device"):
            return False
        return bool(aud.has_input_device())

    def _speak_if_unmuted(self, text: str) -> None:
        if not text:
            return
        # Note: GemmadexAudio.speak() natively honors ~/.gemmadex_mute by silencing GPIO 12,13
        # while still animating the Warm Mustard-Yellow NeoPixel Jewel syllable envelope!
        if self.tts_muted and not self._mute_flag_path.exists():
            return
        aud = getattr(self.controller, "audio", None)
        if aud is not None and hasattr(aud, "speak"):
            threading.Thread(target=aud.speak, args=(text,), daemon=True).start()

    def refresh_entries(self, sync_sharp: bool = True) -> None:
        self.all_entries = self.db.get_all_entries()
        if self.all_entries:
            self.current_index = min(max(self.current_index, 0), len(self.all_entries) - 1)
            self.collection_cursor = min(max(self.collection_cursor, 0), len(self.all_entries) - 1)
            self.current_entry = self.all_entries[self.current_index]
            self._cache_specimen_photo(self.current_entry.get("image_path", ""))
            if sync_sharp:
                if self.ui_mode == "specimen" and not self.scan_unidentified:
                    self._sync_sharp_to_current_entry()
                elif not self.scan_unidentified:
                    self._sync_sharp_to_standby(is_listening=(self.ui_mode in ("listening", "ask")))
        else:
            self.current_index = 0
            self.collection_cursor = 0
            self.current_entry = None
            self._cached_photo_path = ""
            self._cached_photo_pil = None
            if sync_sharp and not self.scan_unidentified:
                self._sync_sharp_to_standby(is_listening=(self.ui_mode in ("listening", "ask")))

    def _set_unidentified_state(self, res: Dict[str, Any]) -> None:
        """Copies the controller's abstention reason + guidance into GUI state."""
        reason = str(res.get("reason") or "not_recognized")
        self.unidentified_reason = reason
        self.unidentified_msg = str(res.get("message") or "No clear organism recognized in this frame.")
        default_title = "Focus on One Subject" if reason == "needs_focus" else "Not Identified"
        default_status = "REFRAME" if reason == "needs_focus" else "NO MATCH"
        default_hint = (
            "Move closer & center one subject" if reason == "needs_focus"
            else "Move closer & center organism in frame"
        )
        self.unidentified_title = str(res.get("title") or default_title)
        self.unidentified_status = str(res.get("status") or default_status)
        self.unidentified_hint = str(res.get("hint") or default_hint)

    def _render_sharp_unidentified(self) -> None:
        try:
            self.sharp.render_unidentified_card(
                reason=self.unidentified_msg,
                title=self.unidentified_title,
                status_label=self.unidentified_status,
            )
        except TypeError:
            # Older display drivers without title/status support.
            self.sharp.render_unidentified_card(reason=self.unidentified_msg)

    def _cache_specimen_photo(self, path: str) -> None:
        if (
            path
            and path == self._cached_photo_path
            and self._cached_photo_pil is not None
            and self._cached_photo_pil.size == (self.dsi_w, self.dsi_h)
        ):
            return
        if path and os.path.exists(path):
            try:
                img = Image.open(path).convert("RGB")
                self._cached_photo_path = path
                self._cached_photo_pil = _fit_cover(img, self.dsi_w, self.dsi_h)
                return
            except Exception:
                pass
        self._cached_photo_path = ""
        self._cached_photo_pil = None

    def _entry_is_photo_card(self, entry: Dict[str, Any]) -> bool:
        """Rounded photo specimen card (current captures, or photo fallback)
        vs a legacy transparent silhouette cutout."""
        cpath = str(entry.get("cutout_path") or "").strip()
        if not (cpath and os.path.exists(cpath)):
            return True
        cache = self.__dict__.setdefault("_photo_card_cache", {})
        if cpath not in cache:
            try:
                im = Image.open(cpath)
                im.thumbnail((96, 96))
                cache[cpath] = _is_photo_card(im.convert("RGBA"))
            except Exception:
                cache[cpath] = True
        return cache[cpath]

    def _get_entry_sticker_rgba(self, entry: Dict[str, Any], max_w: int, max_h: int) -> Optional[Image.Image]:
        cpath = str(entry.get("cutout_path") or "").strip()
        ipath = str(entry.get("image_path") or "").strip()
        key = f"{cpath or ipath}:{max_w}x{max_h}"
        if key in self._sticker_cache:
            return self._sticker_cache[key]

        if cpath and os.path.exists(cpath):
            try:
                b_px = 6 if max_w >= 200 else 5
                pad_px = b_px + 5
                inner_w = max(32, max_w - pad_px * 2)
                inner_h = max(32, max_h - pad_px * 2)
                src_rgba = Image.open(cpath).convert("RGBA")
                is_card = _is_photo_card(src_rgba)
                im = _fit_contain_rgba(src_rgba, inner_w, inner_h)
                im = _make_diecut_sticker(im, border_px=b_px)
                im.info["photo_card"] = is_card
                self._sticker_cache[key] = im
                return im
            except Exception:
                pass

        if ipath and os.path.exists(ipath):
            try:
                src = _fit_cover(Image.open(ipath), max_w, max_h).convert("RGBA")
                mask = Image.new("L", (max_w, max_h), 0)
                ImageDraw.Draw(mask).rounded_rectangle([0, 0, max_w - 1, max_h - 1], radius=14, fill=255)
                src.putalpha(mask)
                src.info["photo_card"] = True
                self._sticker_cache[key] = src
                return src
            except Exception:
                pass
        return None

    def _sync_sharp_to_current_entry(
        self,
        entry_override: Optional[Dict[str, Any]] = None,
        index_override: Optional[int] = None,
        mode_prefix: str = "SPECIMEN",
    ) -> None:
        cur = entry_override if entry_override is not None else self.current_entry
        if not cur:
            self._sync_sharp_to_standby()
            return
        total = max(1, len(self.all_entries))
        idx = self.current_index if index_override is None else int(index_override)
        cpath = cur.get("cutout_path") or cur.get("image_path") or ""
        self.sharp.render_specimen_card(
            dex_number=cur.get("dex_number", "#001"),
            species_common=cur.get("species_common", "Unknown"),
            species_scientific=cur.get("species_scientific", ""),
            category=cur.get("category", "Specimen"),
            confidence=float(cur.get("confidence", 0.95)),
            status=cur.get("status", "Native"),
            commentary=cur.get("voice_entry", ""),
            diagnostic_traits=cur.get("diagnostic_traits", ""),
            safety_note=cur.get("user_notes", ""),
            cutout_image_path=cpath,
            is_acoustic=bool(cur.get("audio_evidence") and not cur.get("image_path")),
            nav_label=f"LOG {idx + 1}/{total}",
            mode_prefix=mode_prefix,
            seen_count=int(cur.get("seen_count") or 1),
            scroll_offset=0,
        )

    def _sync_sharp_to_standby(self, is_listening: bool = False) -> None:
        zoom = float(self.controller.camera.get_status().get("zoom_level", 1.0))
        right_st = "MIC LIVE" if is_listening else (f"{zoom:.1f}× ZOOM" if zoom > 1.05 else "READY")
        mode_lbl = (
            ("BIRD AUDIO" if self.ui_mode == "listening" else "VOICE ASK")
            if is_listening
            else "CAMERA"
        )
        hint = (
            ("Listening for birdsong…" if self.ui_mode == "listening" else "Speak clearly into top mic.")
            if is_listening
            else "Point camera & scan"
        )
        self.sharp.render_idle_status(
            sighting_count=len(self.all_entries),
            is_listening=is_listening,
            status_hint=hint,
            mode_label=mode_lbl,
            right_status=right_st,
        )

    def _sync_sharp_to_live_radar(self, is_listening: bool = False) -> None:
        self._sync_sharp_to_standby(is_listening=is_listening)

    def _sync_sharp_for_ask_console(self) -> None:
        if not hasattr(self.sharp, "render_mode_card"):
            return
        if self.ask_kb_open:
            typed = self.ask_input_text.strip()
            preview = f"{self.ask_input_text}|" if typed else "Tap keys above, then press ASK."
            self.sharp.render_mode_card(
                mode_label="ASK",
                right_label="TYPING",
                title="Compose Question",
                subtitle=self.ask_context_species or "Touch Keyboard",
                body=preview,
                footer_left="OFFLINE GEMMA 4",
            )
        elif self.qa_history and 0 <= self.qa_history_idx < len(self.qa_history):
            self._sync_sharp_to_qa_turn(self.qa_history[self.qa_history_idx])
        else:
            self.sharp.render_mode_card(
                mode_label="ASK",
                right_label="OFFLINE AI",
                title="Ask Anything",
                subtitle=self.ask_context_species or "Field Q&A",
                body="Use the north (top) button for voice, or tap a prompt above.",
                footer_left="GEMMA READY",
            )

    def _sync_sharp_for_ui_mode(self) -> None:
        """Keeps the Sharp 2.7\" lower screen synchronized with the active mode & card."""
        if not hasattr(self.sharp, "render_mode_card"):
            return
        mode = self.ui_mode
        if mode == "viewfinder":
            if self.is_busy:
                self.sharp.render_mode_card(
                    mode_label="SCANNING",
                    right_label="GEMMA 4",
                    title="Analyzing specimen…",
                    subtitle="BioCLIP 2 + Gemma 4",
                    body="Extracting field traits and matching local ecology.",
                    footer_left="OFFLINE VISION",
                )
            else:
                self._sync_sharp_to_standby(is_listening=False)
        elif mode in ("listening", "ask"):
            self._sync_sharp_to_standby(is_listening=True)
        elif mode == "specimen":
            if self.scan_unidentified and hasattr(self.sharp, "render_unidentified_card"):
                self._render_sharp_unidentified()
            else:
                self._sync_sharp_to_current_entry(mode_prefix="SPECIMEN")
        elif mode == "collection":
            if self.all_entries:
                cidx = min(max(self.collection_cursor, 0), len(self.all_entries) - 1)
                self._sync_sharp_to_current_entry(
                    entry_override=self.all_entries[cidx],
                    index_override=cidx,
                    mode_prefix="JOURNAL",
                )
            else:
                self.sharp.render_mode_card(
                    mode_label="JOURNAL",
                    right_label="00 LOGGED",
                    title="Journal Empty",
                    subtitle="Field Sightings",
                    body="Point camera at an organism and scan to log it.",
                    footer_left="OFFLINE JOURNAL",
                )
        elif mode == "ask_console":
            self._sync_sharp_for_ask_console()
        elif mode == "guide":
            items = self._filtered_guide_items()
            flt = GUIDE_FILTERS[self.guide_filter_idx % len(GUIDE_FILTERS)]
            if items:
                gidx = min(max(self.guide_index, 0), len(items) - 1)
                cur = items[gidx]
                guide_sents = distill_field_note(
                    commentary=cur.get("section1_body", ""),
                    safety_note=cur.get("section2_body", ""),
                    species_common=cur.get("title", "Field Guide"),
                )
                self.sharp.render_mode_card(
                    mode_label=f"GUIDE · {flt}",
                    right_label=f"{gidx + 1}/{len(items)}",
                    title=cur.get("title", "Field Guide"),
                    subtitle=cur.get("subtitle", ""),
                    body=" ".join(guide_sents),
                    footer_left="OFFLINE REFERENCE",
                    paginate=True,
                    scroll_offset=0,
                )
            else:
                self.sharp.render_mode_card(
                    mode_label="GUIDE",
                    right_label=flt,
                    title="Field Guide",
                    body="Offline flora, fauna, and first-aid reference.",
                    footer_left="OFFLINE REFERENCE",
                )
        elif mode == "system":
            snap = self.telemetry.snapshot(self.controller)
            st = snap["storage"]
            cp = snap["compute"]
            pwr_s = f"{cp['power_w']:.1f}W" if cp["power_w"] is not None else "~6.3W"
            temp_s = f"{cp['temp_c']:.0f}°C" if cp["temp_c"] is not None else "OK"
            self.sharp.render_mode_card(
                mode_label="SYSTEM",
                right_label=pwr_s,
                title=f"~{cp['est_batt_hr']:.1f} hr Battery",
                subtitle=f"CPU {temp_s} · {st['free_gb']:.0f} GB Free",
                body=f"Live draw {pwr_s} on 37 Wh pack. Offline AI ready.",
                footer_left="HARDWARE TELEMETRY",
            )

    # ------------------------------------------------------------------
    # Offline Field Guide Catalog Builder (field cards + Project NOMAD)
    # ------------------------------------------------------------------

    def _get_guide_catalog(self) -> List[Dict[str, Any]]:
        if self._guide_items_cache is not None:
            return self._guide_items_cache
        rag = getattr(self.controller, "rag", None)
        if rag is None:
            try:
                from rag_engine import FieldCardRagEngine
                rag = FieldCardRagEngine()
            except Exception:
                return []

        items: List[Dict[str, Any]] = []
        for _, card in sorted((getattr(rag, "kb", {}) or {}).items(), key=lambda kv: kv[1].get("commonName", kv[0])):
            cat = str(card.get("category", "Organism")).strip()
            tox = str(card.get("toxicity", "None")).strip()
            t_up = tox.upper()
            is_haz = (
                not t_up.startswith(("NON-TOXIC", "NONE", "EDIBLE"))
                and any(k in t_up for k in ("TOXIC", "DEADLY", "POISON", "VENOM", "IRRITAT"))
            )
            is_flora = cat.lower() in ("plant", "fungus", "tree", "fern", "moss")
            items.append({
                "group": "FLORA" if is_flora else "FAUNA",
                "title": str(card.get("commonName") or card.get("scientificName") or "Taxon"),
                "subtitle": str(card.get("scientificName") or ""),
                "badge": cat.upper(),
                "hazard": tox if is_haz else "",
                "status": str(card.get("ecologicalStatus") or "Documented"),
                "section1_label": "DIAGNOSTIC TRAITS",
                "section1_body": str(card.get("diagnosticTraits") or card.get("vocalTraits") or card.get("survivalLore") or ""),
                "section2_label": "SAFETY & FORAGING",
                "section2_body": " ".join(
                    s for s in (str(card.get("safety") or "").strip(), str(card.get("foragingNote") or "").strip()) if s
                ),
            })

        for rem in getattr(rag, "nomad_remedies", []) or []:
            conds = ", ".join(rem.get("conditions", [])[:4])
            prep = str(rem.get("how") or rem.get("preparation") or rem.get("uses") or rem.get("description") or "")
            caut = str(rem.get("cautions") or rem.get("safety_warning") or "Verify positive plant ID prior to field use.")
            items.append({
                "group": "NOMAD",
                "title": str(rem.get("name") or "Field Remedy"),
                "subtitle": conds or "Wilderness First Aid",
                "badge": "REMEDY",
                "hazard": "",
                "status": "Offline First Aid Archive",
                "section1_label": "USES & PREPARATION",
                "section1_body": prep,
                "section2_label": "CAUTIONS",
                "section2_body": caut,
            })

        if items:
            self._guide_items_cache = items
        return items

    def _filtered_guide_items(self) -> List[Dict[str, Any]]:
        all_items = self._get_guide_catalog()
        flt = GUIDE_FILTERS[self.guide_filter_idx % len(GUIDE_FILTERS)]
        if flt == "ALL":
            return all_items
        return [it for it in all_items if it["group"] == flt]

    # ------------------------------------------------------------------
    # Action Dispatchers (Hardware GPIO + Touch + Keyboard)
    # ------------------------------------------------------------------

    def _run_background(self, fn, label: str, post_mode: Optional[str] = None) -> None:
        if self.is_busy:
            return
        self.is_busy = True
        self.busy_label = label
        if self.ui_mode == "viewfinder":
            self._sync_sharp_for_ui_mode()

        def _worker():
            err_msg = None
            res = None
            frozen_snapshot = self._frozen_capture_pil
            try:
                res = fn()
            except Exception as exc:
                err_msg = str(exc)
                print(f"❌ Error during {label}: {exc}")

            if err_msg is not None:
                self.status_msg = f"Error: {err_msg}"
                self.show_toast("Scan error — tap to retry", 2.8)
                self.light_bar.set_state("alert_blink")
            else:
                abstained = isinstance(res, dict) and (res.get("identified") is False)
                if abstained and post_mode == "specimen":
                    # Show explicit "Not Identified" result on BOTH displays instead of silently bouncing back
                    self.scan_unidentified = True
                    self._set_unidentified_state(res)
                    img_p = str(res.get("image_path") or "").strip()
                    if img_p and os.path.exists(img_p):
                        try:
                            self.unidentified_photo_pil = _fit_cover(
                                Image.open(img_p).convert("RGB"), self.dsi_w, self.dsi_h
                            )
                        except Exception:
                            self.unidentified_photo_pil = frozen_snapshot
                    else:
                        self.unidentified_photo_pil = frozen_snapshot
                    self.ui_mode = "specimen"
                    self.specimen_submode = "photo"
                    if hasattr(self.sharp, "render_unidentified_card"):
                        self._render_sharp_unidentified()
                    else:
                        self._sync_sharp_to_standby(is_listening=False)
                else:
                    self.scan_unidentified = False
                    self.unidentified_photo_pil = None
                    if post_mode:
                        self.ui_mode = post_mode
                        if post_mode == "specimen":
                            self.specimen_submode = "photo"
                    self.all_entries = self.db.get_all_entries()
                    if self.all_entries and post_mode == "specimen":
                        best_idx = max(
                            range(len(self.all_entries)),
                            key=lambda i: float(self.all_entries[i].get("timestamp") or 0.0),
                        )
                        self.current_index = best_idx
                        self.collection_cursor = best_idx
                        self.current_entry = self.all_entries[best_idx]
                        cpath = str(self.current_entry.get("cutout_path") or "").strip()
                        self.specimen_submode = "sticker" if (cpath and os.path.exists(cpath)) else "photo"
                        self._cache_specimen_photo(self.current_entry.get("image_path", ""))
                        self._sync_sharp_to_current_entry()
                    elif post_mode == "specimen":
                        self.ui_mode = "viewfinder"
                if getattr(self.light_bar, "state", "") != "speaking_cadence":
                    self.light_bar.set_state("off")

            self.is_busy = False
            self.busy_label = ""
            self._frozen_capture_pil = None

        threading.Thread(target=_worker, name="gemmadex-task", daemon=True).start()

    def _delete_current_entry(self) -> None:
        if not self.current_entry:
            return
        eid = self.current_entry.get("id")
        if eid is not None and hasattr(self.db, "delete_entry"):
            self.db.delete_entry(int(eid))
        self._delete_confirm_until = 0.0
        self.scan_unidentified = False
        self.refresh_entries(sync_sharp=True)
        self.show_toast("Entry removed from field journal", 2.2)
        if not self.all_entries:
            self.ui_mode = "collection"

    def handle_input_event(self, ev: InputEvent) -> None:
        act = ev.action

        # 1. Live Camera Viewfinder Mode
        if self.ui_mode == "viewfinder":
            if act == InputAction.SCAN:
                self.toast_until = 0.0
                self.scan_unidentified = False
                self._frozen_capture_pil = _fit_cover(
                    self.controller.camera.get_preview_frame(width=self.dsi_w, height=self.dsi_h),
                    self.dsi_w,
                    self.dsi_h,
                )
                self.shutter_flash_alpha = 0.85
                self._opened_from_collection = False
                self._run_background(
                    self.controller.trigger_scan_and_listen,
                    "IDENTIFYING…",
                    post_mode="specimen",
                )
            elif act == InputAction.BACK:
                self.scan_unidentified = False
                self.refresh_entries(sync_sharp=False)
                self.ui_mode = "collection"
                self._sync_sharp_for_ui_mode()
            elif act == InputAction.DPAD_UP:
                self.controller.camera.step_zoom(+1)
                self._sync_sharp_for_ui_mode()
            elif act == InputAction.DPAD_DOWN:
                self.controller.camera.step_zoom(-1)
                self._sync_sharp_for_ui_mode()
            elif act in (InputAction.DPAD_LEFT, InputAction.DPAD_RIGHT):
                if self.all_entries:
                    self.scan_unidentified = False
                    self._opened_from_collection = False
                    self.ui_mode = "specimen"
                    self.specimen_submode = "photo"
                    step = -1 if act == InputAction.DPAD_LEFT else +1
                    self.current_index = (self.current_index + step) % len(self.all_entries)
                    self.collection_cursor = self.current_index
                    self.current_entry = self.all_entries[self.current_index]
                    self._cache_specimen_photo(self.current_entry.get("image_path", ""))
                    self._sync_sharp_to_current_entry()
                else:
                    self.ui_mode = "collection"
                    self._sync_sharp_for_ui_mode()
            elif act == InputAction.LISTEN:
                self._trigger_listen_mode()
            elif act == InputAction.ASK:
                self._trigger_ask_mode()
            return

        # 2. Specimen Inspector Mode (`photo` | `sticker`, plus `scan_unidentified`)
        if self.ui_mode == "specimen":
            if self.scan_unidentified:
                if act in (InputAction.BACK, InputAction.SCAN):
                    self.scan_unidentified = False
                    self.unidentified_photo_pil = None
                    self.ui_mode = "viewfinder"
                    self._sync_sharp_to_standby(is_listening=False)
                elif act in (InputAction.DPAD_LEFT, InputAction.DPAD_RIGHT) and self.all_entries:
                    self.scan_unidentified = False
                    self.unidentified_photo_pil = None
                    self.current_entry = self.all_entries[self.current_index]
                    self._cache_specimen_photo(self.current_entry.get("image_path", ""))
                    self._sync_sharp_to_current_entry()
                elif act == InputAction.ASK:
                    self.scan_unidentified = False
                    self._open_ask_console(attach_current=False)
                elif act == InputAction.LISTEN:
                    self.scan_unidentified = False
                    self._trigger_listen_mode()
                return

            if act == InputAction.BACK:
                self._delete_confirm_until = 0.0
                if self._opened_from_collection:
                    self._opened_from_collection = False
                    self.ui_mode = "collection"
                    self._sync_sharp_for_ui_mode()
                else:
                    self.ui_mode = "viewfinder"
                    self._sync_sharp_to_standby(is_listening=False)
            elif act == InputAction.SCAN:
                self.specimen_submode = "sticker" if self.specimen_submode == "photo" else "photo"
            elif act in (InputAction.DPAD_LEFT, InputAction.DPAD_RIGHT):
                if self.all_entries:
                    step = -1 if act == InputAction.DPAD_LEFT else +1
                    self.current_index = (self.current_index + step) % len(self.all_entries)
                    self.collection_cursor = self.current_index
                    self.current_entry = self.all_entries[self.current_index]
                    self._delete_confirm_until = 0.0
                    self._cache_specimen_photo(self.current_entry.get("image_path", ""))
                    self._sync_sharp_to_current_entry()
            elif act == InputAction.DPAD_UP:
                self.sharp.scroll_by(-1)
            elif act == InputAction.DPAD_DOWN:
                self.sharp.scroll_by(+1)
            elif act == InputAction.LISTEN:
                self._trigger_listen_mode()
            elif act == InputAction.ASK:
                self._trigger_ask_mode()
            return

        # 3. Collection Sticker Grid Mode
        if self.ui_mode == "collection":
            cols = self._collection_cols()
            if act == InputAction.BACK:
                self.ui_mode = "viewfinder"
                self._sync_sharp_for_ui_mode()
            elif act == InputAction.ASK:
                self._open_ask_console()
            elif act == InputAction.SCAN:
                if self.all_entries:
                    self.scan_unidentified = False
                    self._opened_from_collection = True
                    self.current_index = min(max(self.collection_cursor, 0), len(self.all_entries) - 1)
                    self.current_entry = self.all_entries[self.current_index]
                    self._cache_specimen_photo(self.current_entry.get("image_path", ""))
                    self._sync_sharp_to_current_entry()
                    self.specimen_submode = "sticker" if self.current_entry.get("cutout_path") else "photo"
                    self.ui_mode = "specimen"
                else:
                    self.ui_mode = "viewfinder"
                    self._sync_sharp_for_ui_mode()
            elif act == InputAction.DPAD_RIGHT:
                if self.all_entries and self.collection_cursor < len(self.all_entries) - 1:
                    self.collection_cursor += 1
                    self._sync_sharp_for_ui_mode()
                else:
                    self._open_ask_console(attach_current=False)
            elif act == InputAction.DPAD_LEFT:
                if self.all_entries and self.collection_cursor > 0:
                    self.collection_cursor -= 1
                    self._sync_sharp_for_ui_mode()
            elif act == InputAction.DPAD_DOWN:
                if self.all_entries:
                    self.collection_cursor = min(len(self.all_entries) - 1, self.collection_cursor + cols)
                    self._sync_sharp_for_ui_mode()
            elif act == InputAction.DPAD_UP:
                if self.all_entries and self.collection_cursor >= cols:
                    self.collection_cursor -= cols
                    self._sync_sharp_for_ui_mode()
                else:
                    self._open_ask_console(attach_current=False)
            return

        # 3b. General & Specimen Ask Console Mode (`ask_console`)
        if self.ui_mode == "ask_console":
            sparks = self._visible_curiosity_sparks()
            if act == InputAction.BACK:
                if self.ask_kb_open:
                    self.ask_kb_open = False
                    self._sync_sharp_for_ask_console()
                else:
                    self.ui_mode = "viewfinder"
                    self._sync_sharp_for_ui_mode()
            elif act == InputAction.ASK:
                if self._has_microphone():
                    self._trigger_voice_ask_into_console()
                else:
                    self._submit_random_curiosity_question()
            elif act == InputAction.SCAN:
                if self.ask_input_text.strip():
                    self._submit_ask_question(self.ask_input_text)
                elif sparks:
                    idx = self.ask_spark_cursor % len(sparks)
                    self._submit_ask_question(sparks[idx][1])
                else:
                    self._submit_random_curiosity_question()
            elif act == InputAction.DPAD_RIGHT:
                if sparks and self.ask_spark_cursor < len(sparks) - 1:
                    self.ask_spark_cursor += 1
                else:
                    self.ask_spark_offset = (self.ask_spark_offset + 1) % max(1, len(GENERAL_CURIOSITY_SPARKS))
            elif act == InputAction.DPAD_LEFT:
                if self.ask_spark_cursor > 0:
                    self.ask_spark_cursor -= 1
                else:
                    self.ui_mode = "collection"
                    self._sync_sharp_for_ui_mode()
            elif act == InputAction.DPAD_UP:
                self.sharp.scroll_by(-1)
            elif act == InputAction.DPAD_DOWN:
                self.sharp.scroll_by(+1)
            return

        # 4. Offline Field Guide Mode
        if self.ui_mode == "guide":
            items = self._filtered_guide_items()
            if act == InputAction.BACK:
                self.ui_mode = "viewfinder"
                self._sync_sharp_for_ui_mode()
            elif act == InputAction.ASK:
                self._open_ask_console(attach_current=False)
            elif act == InputAction.SCAN:
                self.guide_filter_idx = (self.guide_filter_idx + 1) % len(GUIDE_FILTERS)
                self.guide_index = 0
                self._sync_sharp_for_ui_mode()
            elif act == InputAction.DPAD_DOWN:
                if getattr(self.sharp, "max_scroll_offset", 0) > 0:
                    self.sharp.scroll_by(+1)
                elif items:
                    self.guide_index = (self.guide_index + 1) % len(items)
                    self._sync_sharp_for_ui_mode()
            elif act == InputAction.DPAD_UP:
                if getattr(self.sharp, "max_scroll_offset", 0) > 0:
                    self.sharp.scroll_by(-1)
                elif items:
                    self.guide_index = (self.guide_index - 1) % len(items)
                    self._sync_sharp_for_ui_mode()
            elif act == InputAction.DPAD_LEFT:
                if items:
                    self.guide_index = (self.guide_index - 1) % len(items)
                    self._sync_sharp_for_ui_mode()
            elif act == InputAction.DPAD_RIGHT:
                if items:
                    self.guide_index = (self.guide_index + 1) % len(items)
                    self._sync_sharp_for_ui_mode()
            return

        # 5. System & Storage Mode
        if self.ui_mode == "system":
            if act == InputAction.BACK:
                self.ui_mode = "viewfinder"
                self._sync_sharp_for_ui_mode()
            elif act == InputAction.ASK:
                self._open_ask_console(attach_current=False)
            elif act == InputAction.DPAD_LEFT:
                self.ui_mode = "guide"
                self._sync_sharp_for_ui_mode()
            elif act == InputAction.DPAD_RIGHT:
                self.display_profile_idx = (self.display_profile_idx + 1) % len(DISPLAY_PROFILES)
            elif act == InputAction.SCAN:
                self.display_profile_idx = (self.display_profile_idx + 1) % len(DISPLAY_PROFILES)
            return

        # 6. Voice / Listening Mode
        if act == InputAction.BACK:
            self.ui_mode = "ask_console" if self.ui_mode == "ask" else "viewfinder"
            self.voice_headline = "Listening…"
            self.voice_subline = ""
            self._sync_sharp_for_ui_mode()

    def _trigger_listen_mode(self) -> None:
        if self.controller._ai_ready_event.is_set() and not self._has_microphone():
            self.ui_mode = "viewfinder"
            self.show_toast("Mic not attached — tap screen to scan visually", 3.0)
            return
        self.scan_unidentified = False
        self.ui_mode = "listening"
        self.voice_headline = "Listening…"
        self.voice_subline = ""
        self._sync_sharp_to_standby(is_listening=True)
        self._run_background(
            self.controller.trigger_bird_listen,
            "LISTENING…",
            post_mode="specimen",
        )

    def _open_ask_console(self, attach_current: bool = False, open_keyboard: bool = False) -> None:
        if attach_current and self.current_entry and not self.scan_unidentified:
            sci = str(self.current_entry.get("species_scientific") or "").strip()
            com = str(self.current_entry.get("species_common") or "").strip()
            self.ask_context_species = com or sci or None
        self.ask_kb_open = open_keyboard
        self.ui_mode = "ask_console"
        self._sync_sharp_for_ui_mode()

    def _visible_curiosity_sparks(self) -> List[Tuple[str, str]]:
        out: List[Tuple[str, str]] = []
        if self.ask_context_species:
            out.append(("Safe / edible?", f"Is {self.ask_context_species} safe to touch or eat?"))
            out.append(("Key marks?", f"How do I identify {self.ask_context_species} vs lookalikes?"))
        n = len(GENERAL_CURIOSITY_SPARKS)
        need = 4 - len(out)
        for i in range(need):
            out.append(GENERAL_CURIOSITY_SPARKS[(self.ask_spark_offset + i) % n])
        return out

    def _sync_sharp_to_qa_turn(self, turn: Dict[str, str]) -> None:
        if not turn:
            return
        self.sharp.render_ask_card(
            question=turn.get("question", ""),
            answer=turn.get("answer", ""),
            species_context=turn.get("topic") or "General Q&A",
            scroll_offset=0,
        )

    def _record_qa_turn(self, res: Dict[str, Any]) -> None:
        q = str(res.get("question") or "").strip()
        a = str(res.get("answer") or "").strip()
        if not q and not a:
            return
        turn = {
            "question": q,
            "answer": a,
            "topic": str(res.get("topic") or "General Q&A").strip(),
            "source_badge": str(res.get("source_badge") or "GEMMA 4").strip(),
        }
        self.last_qa = {"question": q, "answer": a}
        self.qa_history.append(turn)
        if len(self.qa_history) > 24:
            self.qa_history = self.qa_history[-24:]
        self.qa_history_idx = len(self.qa_history) - 1

    def _submit_ask_question(self, raw_question: str) -> None:
        q = " ".join(str(raw_question or "").strip().split())
        if not q or self.is_busy:
            return
        self.ask_kb_open = False
        self.ask_input_text = ""
        self.ui_mode = "ask_console"
        ctx = self.ask_context_species

        def _qa_job():
            res = self.controller.trigger_voice_ask(
                preset_question=q,
                context_override=ctx or "",
                clear_context=(ctx is None),
                speak_answer=(not self.tts_muted or self._mute_flag_path.exists()),
            )
            if isinstance(res, dict):
                self._record_qa_turn(res)
            return res

        self._run_background(_qa_job, "THINKING…", post_mode="ask_console")

    def _submit_random_curiosity_question(self) -> None:
        if self.is_busy:
            return
        idx = self.ask_spark_offset % len(GENERAL_CURIOSITY_SPARKS)
        _, question = GENERAL_CURIOSITY_SPARKS[idx]
        self.ask_spark_offset = (self.ask_spark_offset + 1) % len(GENERAL_CURIOSITY_SPARKS)
        self._submit_ask_question(question)

    def _trigger_voice_ask_into_console(self) -> None:
        if self.controller._ai_ready_event.is_set() and not self._has_microphone():
            self.ui_mode = "ask_console"
            self.ask_kb_open = True
            self.show_toast("No mic wired — type a question below", 2.8)
            return
        self.ui_mode = "ask"
        self.voice_headline = "Listening…"
        self.voice_subline = "Speak your question now"
        self._sync_sharp_to_standby(is_listening=True)
        ctx = self.ask_context_species

        def _ask_job():
            res = self.controller.trigger_voice_ask(
                context_override=ctx or "",
                clear_context=(ctx is None),
                speak_answer=(not self.tts_muted or self._mute_flag_path.exists()),
            )
            if isinstance(res, dict) and res.get("no_mic"):
                self.ui_mode = "ask_console"
                self.ask_kb_open = True
                return res
            if isinstance(res, dict):
                self._record_qa_turn(res)
                self.voice_headline = str(res.get("question") or "").strip() or "Answered"
                self.voice_subline = "See answer on lower screen"
            return res

        self._run_background(_ask_job, "LISTENING…", post_mode="ask_console")

    def _trigger_ask_mode(self) -> None:
        attach = (self.ui_mode == "specimen" and self.current_entry is not None and not self.scan_unidentified)
        if self._has_microphone():
            if attach:
                self._open_ask_console(attach_current=True, open_keyboard=False)
            self._trigger_voice_ask_into_console()
        else:
            self._open_ask_console(attach_current=attach, open_keyboard=False)

    # ------------------------------------------------------------------
    # Shared OS Drawing Primitives
    # ------------------------------------------------------------------

    def _register_hit(self, box: Tuple[int, int, int, int], action: str, payload: Any = None) -> None:
        self._hitboxes.append((box, action, payload))

    @staticmethod
    def _text_size(draw: ImageDraw.ImageDraw, text: str, font: ImageFont.ImageFont) -> Tuple[int, int]:
        if not text:
            return (0, 0)
        bb = draw.textbbox((0, 0), text, font=font)
        return (bb[2] - bb[0], bb[3] - bb[1])

    @staticmethod
    def _draw_text_y_centered(
        draw: ImageDraw.ImageDraw,
        x: float,
        cy: float,
        text: str,
        font: ImageFont.ImageFont,
        fill: Tuple[int, ...],
        align: str = "left",
        cap_ref: bool = True,
    ) -> None:
        """Positions glyph ink vertically dead-center on `cy` using FreeType ink bbox (zero ascent-offset bias)."""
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
    def _draw_text_in_box(
        cls,
        draw: ImageDraw.ImageDraw,
        box: Tuple[int, int, int, int],
        text: str,
        font: ImageFont.ImageFont,
        fill: Tuple[int, ...],
        align: str = "center",
        cap_ref: bool = True,
    ) -> None:
        x0, y0, x1, y1 = box
        tx = (x0 + x1) * 0.5 if align == "center" else (float(x1) if align == "right" else float(x0))
        cls._draw_text_y_centered(
            draw,
            tx,
            (y0 + y1) * 0.5,
            text,
            font,
            fill,
            align=align,
            cap_ref=cap_ref,
        )

    @staticmethod
    def _draw_chevron_icon(
        draw: ImageDraw.ImageDraw,
        cx: float,
        cy: float,
        direction: str,
        color: Tuple[int, ...],
        size: int = 5,
        stroke: int = 2,
    ) -> None:
        """Draws a crisp, optically balanced vector chevron (<, >, ^, v) centered at (cx, cy)."""
        icx = int(round(cx))
        icy = int(round(cy))
        if direction == "left":
            pts = [(icx + 2, icy - size), (icx - 3, icy), (icx + 2, icy + size)]
        elif direction == "right":
            pts = [(icx - 2, icy - size), (icx + 3, icy), (icx - 2, icy + size)]
        elif direction == "up":
            pts = [(icx - size, icy + 2), (icx, icy - 3), (icx + size, icy + 2)]
        else:
            pts = [(icx - size, icy - 2), (icx, icy + 3), (icx + size, icy - 2)]
        draw.line(pts, fill=color, width=stroke, joint="curve")

    @classmethod
    def _fit_line(
        cls,
        draw: ImageDraw.ImageDraw,
        text: str,
        font: ImageFont.ImageFont,
        max_w: int,
    ) -> str:
        s = " ".join(str(text or "").split()).strip()
        if not s or cls._text_size(draw, s, font)[0] <= max_w:
            return s
        while len(s) > 4 and cls._text_size(draw, s + "…", font)[0] > max_w:
            s = s[:-1].rstrip()
        return s.rstrip(".,;:·-") + "…"

    @classmethod
    def _wrap_centered_lines(
        cls,
        draw: ImageDraw.ImageDraw,
        text: str,
        font: ImageFont.ImageFont,
        max_w: int,
        max_lines: int = 3,
    ) -> List[str]:
        words = " ".join(str(text or "").split()).split()
        if not words:
            return []
        lines: List[str] = []
        cur: List[str] = []
        for w in words:
            trial = " ".join(cur + [w])
            tw, _ = cls._text_size(draw, trial, font)
            if tw <= max_w or not cur:
                cur.append(w)
            else:
                lines.append(" ".join(cur))
                cur = [w]
        if cur:
            lines.append(" ".join(cur))
        if len(lines) > max_lines:
            lines = lines[:max_lines]
            while len(lines[-1]) > 6 and cls._text_size(draw, lines[-1] + "…", font)[0] > max_w:
                lines[-1] = lines[-1][:-1].rstrip()
            lines[-1] = lines[-1].rstrip(".,;:") + "…"
        return lines

    @staticmethod
    def _draw_aa_ellipse(
        target_rgba: Image.Image,
        box: Tuple[float, float, float, float],
        fill: Optional[Tuple[int, ...]] = None,
        outline: Optional[Tuple[int, ...]] = None,
        width: float = 1.0,
        scale: int = 4,
    ) -> None:
        """Draws a silky 4x-supersampled anti-aliased ellipse/ring onto `target_rgba` (zero 1px stair-stepping)."""
        x0, y0, x1, y1 = box
        if x1 <= x0 or y1 <= y0:
            return
        pad = int(math.ceil(width)) + 3
        px0 = max(0, int(math.floor(x0)) - pad)
        py0 = max(0, int(math.floor(y0)) - pad)
        px1 = min(target_rgba.width, int(math.ceil(x1)) + pad)
        py1 = min(target_rgba.height, int(math.ceil(y1)) + pad)
        pw, ph = px1 - px0, py1 - py0
        if pw <= 0 or ph <= 0:
            return

        hi = Image.new("RGBA", (pw * scale, ph * scale), (0, 0, 0, 0))
        hd = ImageDraw.Draw(hi)
        fill_rgba = (*fill, 255) if (fill is not None and len(fill) == 3) else fill
        out_rgba = (*outline, 255) if (outline is not None and len(outline) == 3) else outline
        hbox = (
            int(round((x0 - px0) * scale)),
            int(round((y0 - py0) * scale)),
            int(round((x1 - px0) * scale)),
            int(round((y1 - py0) * scale)),
        )
        hd.ellipse(hbox, fill=fill_rgba, outline=out_rgba, width=max(1, int(round(width * scale))))
        lo = hi.resize((pw, ph), Image.Resampling.LANCZOS)
        target_rgba.alpha_composite(lo, (px0, py0))

    @classmethod
    def _draw_aa_target_mat(
        cls,
        target_rgba: Image.Image,
        cx: int,
        cy: int,
        r_out: int,
        r_in: int,
        fill_col: Tuple[int, ...],
        ring_col: Tuple[int, ...],
        inner_ring_col: Tuple[int, ...],
        tick_ext: int = 18,
    ) -> None:
        """Draws 4x-supersampled concentric collector target rings + horizontal rangefinder ticks."""
        scale = 4
        span = r_out + tick_ext + 6
        px0 = max(0, cx - span)
        py0 = max(0, cy - span)
        px1 = min(target_rgba.width, cx + span)
        py1 = min(target_rgba.height, cy + span)
        pw, ph = px1 - px0, py1 - py0
        if pw <= 0 or ph <= 0:
            return

        hi = Image.new("RGBA", (pw * scale, ph * scale), (0, 0, 0, 0))
        hd = ImageDraw.Draw(hi)
        hcx = (cx - px0) * scale
        hcy = (cy - py0) * scale
        h_rout = r_out * scale
        h_rin = r_in * scale
        h_ext = tick_ext * scale

        f_rgba = (*fill_col, 255) if len(fill_col) == 3 else fill_col
        r_rgba = (*ring_col, 255) if len(ring_col) == 3 else ring_col
        ir_rgba = (*inner_ring_col, 255) if len(inner_ring_col) == 3 else inner_ring_col

        hd.line([(hcx - h_rout - h_ext, hcy), (hcx + h_rout + h_ext, hcy)], fill=r_rgba, width=2 * scale)
        hd.ellipse([hcx - h_rout, hcy - h_rout, hcx + h_rout, hcy + h_rout], fill=f_rgba, outline=r_rgba, width=2 * scale)
        hd.ellipse([hcx - h_rin, hcy - h_rin, hcx + h_rin, hcy + h_rin], outline=ir_rgba, width=3 * scale)
        lo = hi.resize((pw, ph), Image.Resampling.LANCZOS)
        target_rgba.alpha_composite(lo, (px0, py0))

    def _draw_circle_chevron_button(
        self,
        draw: ImageDraw.ImageDraw,
        box: Tuple[int, int, int, int],
        direction: str,
        fill: Tuple[int, ...] = COL_PILL_IDLE,
        outline: Tuple[int, ...] = COL_CARD_BORDER,
        icon_color: Tuple[int, ...] = COL_COMMON_WHITE,
    ) -> None:
        x0, y0, x1, y1 = box
        r = max(8, (y1 - y0) // 2)
        draw.rounded_rectangle(box, radius=r, fill=fill, outline=outline, width=1)
        self._draw_chevron_icon(
            draw,
            (x0 + x1) * 0.5,
            (y0 + y1) * 0.5,
            direction,
            icon_color,
            size=6,
            stroke=2,
        )

    def _draw_pill_button(
        self,
        draw: ImageDraw.ImageDraw,
        box: Tuple[int, int, int, int],
        label: str,
        active: bool = False,
        fill_override: Optional[Tuple[int, ...]] = None,
        text_color: Optional[Tuple[int, ...]] = None,
        outline_color: Optional[Tuple[int, ...]] = None,
        font: Optional[ImageFont.ImageFont] = None,
        radius: Optional[int] = None,
        icon_dir: Optional[str] = None,
    ) -> None:
        x0, y0, x1, y1 = box
        if x1 <= x0 or y1 <= y0:
            return
        fnt = font or self.f_tab
        fill = fill_override or (COL_HINGE_ORANGE if active else COL_PILL_IDLE)
        txt_col = text_color or ((255, 255, 255) if active else COL_COMMON_WHITE)
        out_col = outline_color or (COL_HINGE_HILITE if active else COL_CARD_BORDER)
        r = radius if radius is not None else max(8, min(22, (y1 - y0) // 2))
        draw.rounded_rectangle(box, radius=r, fill=fill, outline=out_col, width=1)

        cy = (y0 + y1) * 0.5
        if icon_dir:
            icon_span = 10
            gap = 6
            disp = self._fit_line(draw, label, fnt, max(12, (x1 - x0) - (icon_span + gap + 16)))
            bb = draw.textbbox((0, 0), disp, font=fnt) if disp else (0, 0, 0, 0)
            tw = bb[2] - bb[0]
            group_w = (icon_span + gap + tw) if disp else icon_span
            gx = (x0 + x1 - group_w) * 0.5
            if icon_dir == "right" and disp:
                self._draw_text_y_centered(draw, gx, cy, disp, fnt, txt_col, align="left", cap_ref=True)
                self._draw_chevron_icon(draw, gx + tw + gap + icon_span * 0.5, cy, icon_dir, txt_col, size=5, stroke=2)
            else:
                self._draw_chevron_icon(draw, gx + icon_span * 0.5, cy, icon_dir, txt_col, size=5, stroke=2)
                if disp:
                    self._draw_text_y_centered(
                        draw, gx + icon_span + gap, cy, disp, fnt, txt_col, align="left", cap_ref=True
                    )
            return

        disp = self._fit_line(draw, label, fnt, max(12, (x1 - x0) - 14))
        self._draw_text_in_box(draw, box, disp, fnt, txt_col, cap_ref=True)

    def _draw_dot_pill(
        self,
        draw: ImageDraw.ImageDraw,
        box: Tuple[int, int, int, int],
        dot_color: Tuple[int, int, int],
        label: str,
        fill_override: Optional[Tuple[int, ...]] = None,
        text_color: Optional[Tuple[int, ...]] = None,
        outline_color: Optional[Tuple[int, ...]] = None,
        font: Optional[ImageFont.ImageFont] = None,
        radius: Optional[int] = None,
        border_w: int = 1,
        dot_r: int = 7,
    ) -> None:
        """Draws a tactile pill with a vivid physical-button color dot (Blue/Red/Green/Yellow) dead-centered on `cy`."""
        x0, y0, x1, y1 = box
        if x1 <= x0 or y1 <= y0:
            return
        fnt = font or self.f_live
        fill = fill_override or COL_CARD_BG
        txt_col = text_color or COL_COMMON_WHITE
        out_col = outline_color or COL_CARD_BORDER
        r = radius if radius is not None else max(10, (y1 - y0) // 2)
        draw.rounded_rectangle(box, radius=r, fill=fill, outline=out_col, width=border_w)

        avail_txt_w = max(12, (x1 - x0) - (dot_r * 2 + 24))
        disp = self._fit_line(draw, label, fnt, avail_txt_w)
        bb = draw.textbbox((0, 0), disp, font=fnt) if disp else (0, 0, 0, 0)
        tw = bb[2] - bb[0]
        gap = 8
        group_w = dot_r * 2 + gap + tw
        gx = (x0 + x1 - group_w) * 0.5
        cy = (y0 + y1) * 0.5

        has_alpha = len(fill) == 4
        dot_fill = (*dot_color, 255) if has_alpha else dot_color
        dot_rim = (32, 28, 24, 175) if has_alpha else (56, 50, 42)
        dx0 = int(round(gx))
        dy0 = int(round(cy - dot_r))
        draw.ellipse([dx0, dy0, dx0 + dot_r * 2, dy0 + dot_r * 2], fill=dot_fill, outline=dot_rim, width=1)
        self._draw_text_y_centered(
            draw,
            dx0 + dot_r * 2 + gap,
            cy,
            disp,
            fnt,
            txt_col,
            align="left",
            cap_ref=True,
        )

    def _draw_os_topbar(self, draw: ImageDraw.ImageDraw, active_tab: str) -> None:
        w = self.dsi_w
        draw.rectangle([0, 0, w - 1, 54], fill=COL_TOPBAR_BG)
        draw.line([(0, 54), (w - 1, 54)], fill=COL_CARD_BORDER, width=1)

        # South (blue) button returns to Camera (`[● Blue] CAM`) — aligned on cy = 27.0
        cam_box = (12, 8, 116, 46)
        self._draw_dot_pill(
            draw,
            cam_box,
            COL_BTN_BACK,
            "CAM",
            fill_override=COL_CARD_BG,
            text_color=COL_COMMON_WHITE,
            outline_color=COL_CARD_BORDER,
            font=self.f_tab,
        )
        self._register_hit(cam_box, "mode", "viewfinder")

        tabs = [
            ("collection", "DEX", (124, 8, 216, 46)),
            ("ask_console", "ASK", (224, 8, 316, 46)),
            ("guide", "GUIDE", (324, 8, 432, 46)),
            ("system", "SYS", (440, 8, 532, 46)),
        ]
        for mode_id, title, box in tabs:
            self._draw_pill_button(draw, box, title, active=(active_tab == mode_id))
            self._register_hit(box, "mode", mode_id)

        # Subtle AI readiness indicator dot on far right — centered on exact cy = 27.0
        snap = self.telemetry.snapshot(self.controller)
        dot_col = COL_GREEN_OK if snap["status"]["ai_warm"] else COL_AMBER_WARN
        draw.ellipse([w - 27, 22, w - 17, 32], fill=dot_col)

    def _draw_dot_mat(self, draw: ImageDraw.ImageDraw, box: Tuple[int, int, int, int], step: int = 18) -> None:
        x0, y0, x1, y1 = box
        draw.rounded_rectangle(box, radius=16, fill=COL_CARD_MAT, outline=COL_CARD_BORDER, width=1)
        for gy in range(y0 + 12, y1 - 8, step):
            for gx in range(x0 + 12, x1 - 8, step):
                draw.point((gx, gy), fill=COL_CARD_BORDER)

    # ------------------------------------------------------------------
    # Screen 1: Live Camera Viewfinder (`viewfinder`)
    # ------------------------------------------------------------------

    def _draw_corner_brackets(
        self,
        canvas: Image.Image,
        inset: int = 20,
        arm: int = 30,
        thickness: int = 3,
        top: Optional[int] = None,
        bottom: Optional[int] = None,
    ) -> None:
        overlay = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
        d = ImageDraw.Draw(overlay)
        w, h = canvas.size
        y_top = inset if top is None else top
        y_bot = (h - 1 - inset) if bottom is None else bottom
        shadow = (16, 15, 13, 145)
        ivory = (*COL_IVORY_BRACKET, 248)
        corners = (
            (inset, y_top, +1, +1),
            (w - 1 - inset, y_top, -1, +1),
            (inset, y_bot, +1, -1),
            (w - 1 - inset, y_bot, -1, -1),
        )
        for cx, cy, sx, sy in corners:
            x_end = cx + sx * arm
            y_end = cy + sy * arm
            d.line([(cx + 1, cy + 1), (x_end + 1, cy + 1)], fill=shadow, width=thickness + 1)
            d.line([(cx + 1, cy + 1), (cx + 1, y_end + 1)], fill=shadow, width=thickness + 1)
            d.line([(cx, cy), (x_end, cy)], fill=ivory, width=thickness)
            d.line([(cx, cy), (cx, y_end)], fill=ivory, width=thickness)
        canvas.paste(Image.alpha_composite(canvas.convert("RGBA"), overlay).convert("RGB"))

    def _render_viewfinder_mode(self, live_override: Optional[Image.Image] = None) -> Image.Image:
        w, h = self.dsi_w, self.dsi_h
        if self._vignette_rgb.size != (w, h):
            self._vignette_rgb = _build_vignette_mask(w, h, max_darkening=0.10)

        if self.is_busy and self._frozen_capture_pil is not None and live_override is None:
            frame = _fit_cover(self._frozen_capture_pil, w, h)
        elif live_override is not None:
            frame = _fit_cover(live_override, w, h)
        else:
            raw = self.controller.camera.get_preview_frame(width=w, height=h)
            frame = _fit_cover(raw, w, h)

        frame = ImageChops.multiply(frame, self._vignette_rgb)

        # Dedicated pill dock at bottom (by0..by1) + unobstructed optical reticle viewport ABOVE it!
        pad_x = 20 if w <= 680 else 28
        pill_h = 46
        by0, by1 = h - 16 - pill_h, h - 16
        vp_top = 18
        vp_bot = by0 - 18  # 400 at h=480 -> 18px clear gap above bottom pills!

        self._draw_corner_brackets(frame, inset=pad_x, arm=28, thickness=3, top=vp_top, bottom=vp_bot)

        # Subtle bottom optical scrim so floating Warm Creme pills pop over bright walls or sky
        overlay = (
            _build_bottom_scrim(w, h, frac=0.20, max_alpha=0.38)
            if not self.is_busy
            else Image.new("RGBA", (w, h), (0, 0, 0, 0))
        )
        d = ImageDraw.Draw(overlay)

        # Open-center optical rangefinder sight centered inside the optical viewport
        if not self.is_busy:
            cx_f = w // 2
            cy_f = (vp_top + vp_bot) // 2
            for seg in (
                [(cx_f - 13, cy_f), (cx_f - 4, cy_f)],
                [(cx_f + 4, cy_f), (cx_f + 13, cy_f)],
                [(cx_f, cy_f - 13), (cx_f, cy_f - 4)],
                [(cx_f, cy_f + 4), (cx_f, cy_f + 13)],
            ):
                d.line([(seg[0][0] + 1, seg[0][1] + 1), (seg[1][0] + 1, seg[1][1] + 1)], fill=(16, 15, 13, 110), width=2)
                d.line(seg, fill=(*COL_IVORY_BRACKET, 215), width=2)

        warm_pill_fill = (*COL_CARD_BG, 242)
        warm_pill_out = (*COL_CARD_BORDER, 232)
        ink_rgba = (*COL_COMMON_WHITE, 255)

        # 1. Top of Camera Frame: 100% unobstructed corners; when zoomed in, center badge cleanly on optical axis
        zoom = float(self.controller.camera.get_status().get("zoom_level", 1.0))
        if zoom > 1.05 and not self.is_busy:
            z_label = f"{zoom:.1f}×"
            zw, _ = self._text_size(d, z_label, self.f_live)
            z_half = (zw + 32) // 2
            zy0, zy1 = vp_top, vp_top + 34
            z_box = (w // 2 - z_half, zy0, w // 2 + z_half, zy1)
            d.rounded_rectangle(z_box, radius=17, fill=(*COL_HINGE_ORANGE, 244), outline=(*COL_IVORY_BRACKET, 230), width=1)
            self._draw_text_in_box(d, z_box, z_label, self.f_live, (255, 255, 255, 255), cap_ref=True)
            self._register_hit(z_box, "cycle_zoom", None)
        if not self.is_busy:
            self._register_hit((w - 96, 12, w - 12, 68), "cycle_zoom", None)

        # 2. Bottom Dock Bar: Color-Coded Physical Button Pills (hidden cleanly during active scan!)
        if not self.is_busy:
            dex_box = (pad_x, by0, pad_x + 96, by1)
            self._draw_dot_pill(
                d,
                dex_box,
                COL_BTN_BACK,
                "DEX",
                fill_override=warm_pill_fill,
                text_color=ink_rgba,
                outline_color=warm_pill_out,
                font=self.f_live,
            )
            self._register_hit(dex_box, "mode", "collection")

            ask_box = (dex_box[2] + 8, by0, dex_box[2] + 104, by1)
            self._draw_dot_pill(
                d,
                ask_box,
                COL_BTN_ASK,
                "ASK",
                fill_override=warm_pill_fill,
                text_color=ink_rgba,
                outline_color=warm_pill_out,
                font=self.f_live,
            )
            self._register_hit(ask_box, "open_ask", False)

            aud_box = (ask_box[2] + 8, by0, ask_box[2] + 124, by1)
            self._draw_dot_pill(
                d,
                aud_box,
                COL_BTN_LISTEN,
                "AUDIO",
                fill_override=warm_pill_fill,
                text_color=ink_rgba,
                outline_color=warm_pill_out,
                font=self.f_live,
            )
            self._register_hit(aud_box, "listen", None)

            sc_box = (w - pad_x - 138, by0, w - pad_x, by1)
            self._draw_dot_pill(
                d,
                sc_box,
                COL_BTN_SCAN,
                "SCAN",
                fill_override=(*COL_CARD_BG, 250),
                text_color=ink_rgba,
                outline_color=(*COL_BTN_SCAN, 250),
                font=self.f_status_big,
                border_w=2,
                dot_r=8,
            )
            self._register_hit(sc_box, "trigger_scan", None)

        # Videogenic Warm Archival Identifying Card (4x supersampled AA rings!) or Toast
        if self.is_busy:
            cx = w // 2
            cy = (vp_top + vp_bot) // 2 - 14
            pulse = 0.5 * (1.0 + math.sin(self._anim_tick * 0.26))
            ring_r = 46.0 + 6.0 * pulse
            self._draw_aa_ellipse(
                overlay,
                (cx - ring_r - 4.5, cy - ring_r - 4.5, cx + ring_r + 4.5, cy + ring_r + 4.5),
                outline=(*COL_HINGE_ORANGE, int(round(105 + 95 * pulse))),
                width=4.0,
            )
            self._draw_aa_ellipse(
                overlay,
                (cx - ring_r, cy - ring_r, cx + ring_r, cy + ring_r),
                outline=(*COL_IVORY_BRACKET, 250),
                width=3.0,
            )
            self._draw_aa_ellipse(
                overlay,
                (cx - 5.5, cy - 5.5, cx + 5.5, cy + 5.5),
                fill=(*COL_HINGE_ORANGE, 255),
                width=1.0,
            )
            d = ImageDraw.Draw(overlay)

            pill_txt = self.busy_label or "IDENTIFYING…"
            tw, _ = self._text_size(d, pill_txt, self.f_busy_pill)
            pw, ph = tw + 52, 46
            px0, py0 = cx - pw // 2, int(round(cy + ring_r + 22))
            pbox = (px0, py0, px0 + pw, py0 + ph)
            d.rounded_rectangle(
                pbox,
                radius=23,
                fill=(*COL_CARD_BG, 248),
                outline=(*COL_HINGE_ORANGE, 245),
                width=2,
            )
            self._draw_text_in_box(d, pbox, pill_txt, self.f_busy_pill, ink_rgba, cap_ref=True)
        elif self.toast_msg and time.monotonic() < self.toast_until:
            disp_t = self._fit_line(d, self.toast_msg, self.f_card_title, w - 72)
            tw, _ = self._text_size(d, disp_t, self.f_card_title)
            pw, ph = min(w - 40, tw + 44), 46
            px0, py0 = (w - pw) // 2, by0 - 58
            tbox = (px0, py0, px0 + pw, py0 + ph)
            d.rounded_rectangle(
                tbox,
                radius=23,
                fill=(*COL_CARD_BG, 246),
                outline=(*COL_HINGE_ORANGE, 235),
                width=2,
            )
            self._draw_text_in_box(d, tbox, disp_t, self.f_card_title, ink_rgba, cap_ref=True)

        if self.shutter_flash_alpha > 0.01:
            a = int(round(255.0 * min(1.0, self.shutter_flash_alpha)))
            d.rectangle([0, 0, w - 1, h - 1], fill=(255, 253, 248, a))

        return Image.alpha_composite(frame.convert("RGBA"), overlay).convert("RGB")

    # ------------------------------------------------------------------
    # Screen 2: Minimalist Collector Stage (`specimen`: Sticker / Photo / Unidentified)
    # ------------------------------------------------------------------

    @staticmethod
    def _is_entry_toxic(entry: Dict[str, Any]) -> bool:
        status_low = f"{entry.get('status', '')} {entry.get('user_notes', '')}".lower()
        benign = ("non-toxic" in status_low) or ("predator" in status_low)
        return (not benign) and any(
            k in status_low for k in ("toxic", "deadly", "poison", "venom", "do not consume")
        )

    def _entry_display_meta(self) -> Tuple[str, str, str, str, bool]:
        entry = self.current_entry or {}
        dex_raw = str(entry.get("dex_number", "#001")).strip()
        digits = re.sub(r"\D+", "", dex_raw)
        dex_str = f"#{int(digits):03d}" if digits else "#001"
        cname = str(entry.get("species_common") or "Specimen").strip()
        sname = str(entry.get("species_scientific") or "").strip()
        taxon_str = format_taxon_tag(str(entry.get("category", "SPECIMEN")))
        conf_pct = int(round(float(entry.get("confidence", 0.95)) * 100.0))
        seen_n = max(1, int(entry.get("seen_count") or 1))
        meta_tag = f"×{seen_n} · {taxon_str} · {conf_pct}%" if seen_n > 1 else f"{taxon_str} · {conf_pct}%"
        is_toxic = self._is_entry_toxic(entry)
        return dex_str, cname, sname, meta_tag, is_toxic

    def _draw_specimen_stepper_controls(self, d: ImageDraw.ImageDraw, right_x: int, by0: int, by1: int) -> int:
        """Draws minimal `[● Yellow] ASK` + `< 1/7 >` stepper pills at bottom-right; returns leftmost x used."""
        bh = by1 - by0
        cy = (by0 + by1) * 0.5
        rx = right_x
        if len(self.all_entries) > 1:
            btn_w = bh
            nxt_box = (rx - btn_w, by0, rx, by1)
            cnt_txt = f"{self.current_index + 1}/{len(self.all_entries)}"
            cw, _ = self._text_size(d, cnt_txt, self.f_mono_xs)
            span_w = max(44, cw + 18)
            prv_box = (nxt_box[0] - span_w - btn_w, by0, nxt_box[0] - span_w, by1)
            self._draw_circle_chevron_button(d, prv_box, "left")
            self._draw_circle_chevron_button(d, nxt_box, "right")
            self._register_hit(prv_box, "step_entry", -1)
            self._register_hit(nxt_box, "step_entry", +1)
            self._draw_text_y_centered(
                d,
                (prv_box[2] + nxt_box[0]) * 0.5,
                cy,
                cnt_txt,
                self.f_mono_xs,
                COL_SCI_MUTED,
                align="center",
                cap_ref=True,
            )
            rx = prv_box[0] - 8

        ask_box = (rx - 96, by0, rx, by1)
        self._draw_dot_pill(
            d,
            ask_box,
            COL_BTN_ASK,
            "ASK",
            fill_override=COL_PILL_IDLE,
            text_color=COL_COMMON_WHITE,
            outline_color=COL_CARD_BORDER,
            font=self.f_live,
            radius=bh // 2,
        )
        self._register_hit(ask_box, "open_ask", True)
        return ask_box[0]

    def _draw_species_plaque_text(
        self,
        d: ImageDraw.ImageDraw,
        x0: int,
        bottom_y: int,
        max_w: int,
        cname: str,
        sname: str,
        ink_col: Tuple[int, ...],
        sci_col: Tuple[int, ...],
    ) -> int:
        """
        Draws Common Name + Italic Scientific Name anchored cleanly above `bottom_y`,
        scaling or wrapping long names (e.g. 'Ruby-Throated Hummingbird') without ugly '...' truncation.
        Returns top y used.
        """
        sci_h = 22 if sname else 0
        sci_cy = bottom_y - 10
        if sname:
            self._draw_text_y_centered(
                d, x0 + 1, sci_cy, self._fit_line(d, sname, self.f_sci, max_w), self.f_sci, sci_col, align="left", cap_ref=True
            )

        name_bot = (bottom_y - sci_h - 4) if sname else (bottom_y - 8)
        if self._text_size(d, cname, self.f_common)[0] <= max_w:
            cy_n = name_bot - 15
            self._draw_text_y_centered(d, x0, cy_n, cname, self.f_common, ink_col, align="left", cap_ref=True)
            return int(cy_n - 18)
        if self._text_size(d, cname, self.f_common_compact)[0] <= max_w:
            cy_n = name_bot - 12
            self._draw_text_y_centered(d, x0, cy_n, cname, self.f_common_compact, ink_col, align="left", cap_ref=True)
            return int(cy_n - 14)

        lines = self._wrap_centered_lines(d, cname, self.f_card_title, max_w, max_lines=2)
        if len(lines) == 1:
            cy_n = name_bot - 11
            self._draw_text_y_centered(d, x0, cy_n, lines[0], self.f_card_title, ink_col, align="left", cap_ref=True)
            return int(cy_n - 13)
        cy_l2 = name_bot - 10
        cy_l1 = cy_l2 - 24
        self._draw_text_y_centered(d, x0, cy_l1, lines[0], self.f_card_title, ink_col, align="left", cap_ref=True)
        self._draw_text_y_centered(d, x0, cy_l2, lines[1], self.f_card_title, ink_col, align="left", cap_ref=True)
        return int(cy_l1 - 13)

    def _render_unidentified_specimen_mode(self) -> Image.Image:
        """Renders a clean archival abstention plaque.

        Two looks, one layout: `needs_focus` (cluttered / ambiguous frame) gets a
        warm amber "FOCUS ON ONE SUBJECT" coaching plaque; everything else gets
        the red "NOT IDENTIFIED" plaque. One hint line, one SCAN AGAIN button.
        """
        w, h = self.dsi_w, self.dsi_h
        if self.unidentified_photo_pil is not None:
            photo = _fit_cover(self.unidentified_photo_pil, w, h)
        else:
            photo = _fit_cover(self.controller.camera.get_preview_frame(width=w, height=h), w, h)

        comp = photo.convert("RGBA")
        d = ImageDraw.Draw(comp)
        needs_focus = self.unidentified_reason == "needs_focus"
        accent = COL_AMBER_WARN if needs_focus else COL_RED_TOXIC

        cam_box = (16, 16, 120, 56)
        self._draw_dot_pill(
            d,
            cam_box,
            COL_BTN_BACK,
            "CAM",
            fill_override=(*COL_CARD_BG, 242),
            text_color=(*COL_COMMON_WHITE, 255),
            outline_color=(*COL_CARD_BORDER, 228),
            font=self.f_live,
            radius=20,
        )
        self._register_hit(cam_box, "mode", "viewfinder")

        if needs_focus:
            # Reticle hint: a soft centred square showing where ONE subject should sit.
            rs = int(min(w, h) * 0.46)
            rx0, ry0 = (w - rs) // 2, (h - 108 - rs) // 2 + 6
            d.rounded_rectangle([rx0, ry0, rx0 + rs, ry0 + rs], radius=18,
                                outline=(*COL_IVORY_BRACKET, 235), width=3)

        # Solid Warm Archival Bottom Plaque (`h - 108 .. h`)
        py0 = h - 108
        d.rectangle([0, py0, w - 1, h - 1], fill=(*COL_CARD_BG, 255))
        d.rectangle([0, py0, w - 1, py0 + 4], fill=(*accent, 255))

        cta_box = (w - 204, py0 + 30, w - 18, py0 + 80)
        max_lw = cta_box[0] - 38
        title = (self.unidentified_title or ("Focus on One Subject" if needs_focus else "Not Identified")).upper()
        self._draw_text_y_centered(
            d, 22, py0 + 36, self._fit_line(d, title, self.f_common_compact, max_lw),
            self.f_common_compact, (*accent, 255), align="left", cap_ref=True
        )
        hint = self._fit_line(d, self.unidentified_hint or "Move closer & center organism in frame", self.f_body, max_lw)
        self._draw_text_y_centered(
            d, 22, py0 + 72, hint, self.f_body, (*COL_SCI_MUTED, 255), align="left", cap_ref=True
        )

        self._draw_dot_pill(
            d,
            cta_box,
            COL_BTN_SCAN,
            "SCAN AGAIN",
            fill_override=(*COL_CARD_BG, 255),
            text_color=(*COL_COMMON_WHITE, 255),
            outline_color=(*COL_BTN_SCAN, 255),
            font=self.f_live,
            radius=25,
            border_w=2,
            dot_r=8,
        )
        self._register_hit(cta_box, "mode", "viewfinder")

        return comp.convert("RGB")

    def _render_specimen_mode(self) -> Image.Image:
        if self.scan_unidentified:
            return self._render_unidentified_specimen_mode()

        if self.specimen_submode == "sticker":
            return self._render_specimen_sticker_dossier()

        self._cache_specimen_photo((self.current_entry or {}).get("image_path", ""))
        w, h = self.dsi_w, self.dsi_h
        if self._cached_photo_pil is not None and self._cached_photo_pil.size == (w, h):
            photo = self._cached_photo_pil.copy()
        elif self._cached_photo_pil is not None:
            photo = _fit_cover(self._cached_photo_pil, w, h)
        else:
            raw = self.controller.camera.get_preview_frame(width=w, height=h)
            photo = _fit_cover(raw, w, h)

        comp = photo.convert("RGBA")
        d = ImageDraw.Draw(comp)

        # Minimal floating Warm Creme pills at top (`[● Blue] CAM`, `DEX`, `[● Red] STICKER`) aligned on cy = 36
        y0, y1 = 16, 56
        warm_fill = (*COL_CARD_BG, 242)
        warm_out = (*COL_CARD_BORDER, 228)
        ink_c = (*COL_COMMON_WHITE, 255)

        cam_box = (16, y0, 120, y1)
        self._draw_dot_pill(
            d, cam_box, COL_BTN_BACK, "CAM", fill_override=warm_fill, text_color=ink_c, outline_color=warm_out, font=self.f_live
        )
        self._register_hit(cam_box, "mode", "viewfinder")

        dex_box = (128, y0, 208, y1)
        self._draw_pill_button(
            d,
            dex_box,
            "DEX",
            active=False,
            fill_override=warm_fill,
            text_color=ink_c,
            outline_color=warm_out,
            font=self.f_live,
            radius=20,
        )
        self._register_hit(dex_box, "mode", "collection")

        stk_box = (w - 152, y0, w - 16, y1)
        self._draw_dot_pill(
            d, stk_box, COL_BTN_SCAN, "STICKER", fill_override=warm_fill, text_color=ink_c, outline_color=warm_out, font=self.f_live
        )
        self._register_hit(stk_box, "specimen_submode", "sticker")

        # Crisp Warm Archival Bottom Plaque (expands slightly when a long species name wraps to 2 lines)
        dex_str, cname, sname, meta_tag, is_toxic = self._entry_display_meta()
        accent = COL_RED_TOXIC if is_toxic else COL_HINGE_ORANGE
        est_ctrl_w = (44 * 2 + 44 + 8 + 96) if len(self.all_entries) > 1 else 96
        est_txt_w = max(160, (w - 16 - est_ctrl_w - 14) - 22)
        wraps_two = self._text_size(d, cname, self.f_common_compact)[0] > est_txt_w
        py0 = (h - 126) if wraps_two else (h - 112)
        d.rectangle([0, py0, w - 1, h - 1], fill=(*COL_CARD_BG, 255))
        d.rectangle([0, py0, w - 1, py0 + 4], fill=(*accent, 255))

        ctrl_y0 = py0 + 4 + (h - (py0 + 4) - 44) // 2
        left_limit = self._draw_specimen_stepper_controls(d, w - 16, ctrl_y0, ctrl_y0 + 44) - 14
        max_txt_w = max(160, left_limit - 22)

        stamp_line = f"{dex_str}  ·  {'! DEADLY / TOXIC' if is_toxic else meta_tag}"
        self._draw_text_y_centered(
            d,
            22,
            py0 + 20,
            self._fit_line(d, stamp_line, self.f_mono_xs, max_txt_w),
            self.f_mono_xs,
            (*accent, 255),
            align="left",
            cap_ref=True,
        )
        self._draw_species_plaque_text(
            d,
            x0=22,
            bottom_y=h - 8,
            max_w=max_txt_w,
            cname=cname,
            sname=sname,
            ink_col=ink_c,
            sci_col=(*COL_SCI_MUTED, 255),
        )

        return comp.convert("RGB")

    def _render_specimen_sticker_dossier(self) -> Image.Image:
        """
        Mode 2b: Minimalist Collector Stage — crisp white die-cut neural cutout over a subtle
        geometric collector target ring, harmonized top header axis, and bold Common Name.
        Full field prose & traits appear cleanly on the Sharp display directly below.
        """
        w, h = self.dsi_w, self.dsi_h
        canvas = Image.new("RGBA", (w, h), (*COL_BG_OS, 255))
        d = ImageDraw.Draw(canvas)

        entry = self.current_entry or {}
        dex_str, cname, sname, meta_tag, is_toxic = self._entry_display_meta()
        accent = COL_RED_TOXIC if is_toxic else COL_HINGE_ORANGE

        card_box = (12, 12, w - 12, h - 12)
        d.rounded_rectangle(
            card_box,
            radius=22,
            fill=COL_CARD_BG,
            outline=COL_RED_TOXIC if is_toxic else COL_CARD_BORDER,
            width=2 if is_toxic else 1,
        )

        # Check if Common Name wraps to 2 lines so stage center leaves clean breathing room
        red_lbl = "DEX" if self._opened_from_collection else "CAM"
        red_target = "collection" if self._opened_from_collection else "viewfinder"

        # 1. Top Header Bar — ALL 4 items share exact centerline hdr_cy = 43.0 (`y = 24..62`)
        hdr_cy = 43.0
        cam_box = (w - 124, int(hdr_cy - 19), w - 24, int(hdr_cy + 19))
        ph_box = (cam_box[0] - 120, int(hdr_cy - 19), cam_box[0] - 8, int(hdr_cy + 19))
        self._draw_dot_pill(
            d, ph_box, COL_BTN_SCAN, "PHOTO", fill_override=COL_PILL_IDLE, text_color=COL_COMMON_WHITE, outline_color=COL_CARD_BORDER, font=self.f_live, radius=19
        )
        self._register_hit(ph_box, "specimen_submode", "photo")
        self._draw_dot_pill(
            d, cam_box, COL_BTN_BACK, red_lbl, fill_override=COL_PILL_IDLE, text_color=COL_COMMON_WHITE, outline_color=COL_CARD_BORDER, font=self.f_live, radius=19
        )
        self._register_hit(cam_box, "mode", red_target)

        # Top-Left: Giant `#001` Collector Stamp + Metadata / Hazard Pill on exact hdr_cy = 43.0
        self._draw_text_y_centered(d, 26, hdr_cy, dex_str, self.f_dex_stamp, accent, align="left", cap_ref=True)
        dw_stamp, _ = self._text_size(d, dex_str, self.f_dex_stamp)
        tag_x0 = 26 + dw_stamp + 12
        max_tag_x1 = ph_box[0] - 10
        avail_tag_w = max_tag_x1 - tag_x0
        if avail_tag_w >= 88:
            raw_tag = f"! DEADLY · {meta_tag}" if is_toxic else meta_tag
            if is_toxic and self._text_size(d, raw_tag, self.f_mono_xs)[0] + 22 > avail_tag_w:
                raw_tag = "! DEADLY / TOXIC"
            disp_tag = self._fit_line(d, raw_tag, self.f_mono_xs, avail_tag_w - 22)
            tw_tag, _ = self._text_size(d, disp_tag, self.f_mono_xs)
            tag_box = (tag_x0, int(hdr_cy - 15), tag_x0 + tw_tag + 22, int(hdr_cy + 15))
            t_fill = COL_RED_TOXIC if is_toxic else COL_CARD_MAT
            t_txt = (255, 255, 255) if is_toxic else COL_SCI_MUTED
            t_out = COL_RED_TOXIC if is_toxic else COL_CARD_BORDER
            d.rounded_rectangle(tag_box, radius=15, fill=t_fill, outline=t_out, width=1)
            self._draw_text_in_box(d, tag_box, disp_tag, self.f_mono_xs, t_txt, cap_ref=True)

        # 2. Bottom Plaque & Stepper Controls (`y = h - 68 .. h - 24`)
        left_limit = self._draw_specimen_stepper_controls(d, w - 24, h - 68, h - 26) - 14
        max_name_w = max(180, left_limit - 26)
        name_top_y = self._draw_species_plaque_text(
            d,
            x0=26,
            bottom_y=h - 20,
            max_w=max_name_w,
            cname=cname,
            sname=sname,
            ink_col=COL_COMMON_WHITE,
            sci_col=COL_SCI_MUTED,
        )

        # 3. Hero Die-Cut Sticker + 4x Supersampled Collector Target Ring centered between header (`y=66`) and name (`name_top_y`)
        stage_top = 66
        stage_bot = min(h - 90, name_top_y - 6)
        cx_s = w // 2
        cy_s = (stage_top + stage_bot) // 2
        if self._entry_is_photo_card(entry):
            # Rounded specimen card: let the photo fill the stage, no target mat.
            side = max(160, min(320, stage_bot - stage_top - 4))
            sticker = self._get_entry_sticker_rgba(entry, side, side)
        else:
            # Legacy transparent silhouette cutouts keep the collector target mat.
            r_out = min(110, max(84, (stage_bot - stage_top) // 2 - 14))
            r_in = int(round(r_out * 0.70))
            mat_fill = (249, 234, 231) if is_toxic else COL_CARD_MAT
            mat_out = (224, 178, 172) if is_toxic else COL_CARD_BORDER
            self._draw_aa_target_mat(
                canvas,
                cx=cx_s,
                cy=cy_s,
                r_out=r_out,
                r_in=r_in,
                fill_col=mat_fill,
                ring_col=mat_out,
                inner_ring_col=COL_CARD_BG,
                tick_ext=18,
            )
            max_stk_h = max(180, stage_bot - stage_top - 4)
            sticker = self._get_entry_sticker_rgba(entry, 332, min(256, max_stk_h))
        if sticker is not None:
            sx = cx_s - sticker.width // 2
            sy = cy_s - sticker.height // 2
            canvas.alpha_composite(sticker, (sx, sy))

        return canvas.convert("RGB")

    # ------------------------------------------------------------------
    # Screen 3: Collection Sticker Grid (`collection`)
    # ------------------------------------------------------------------

    def _render_collection_mode(self) -> Image.Image:
        w, h = self.dsi_w, self.dsi_h
        canvas = Image.new("RGBA", (w, h), (*COL_BG_OS, 255))
        d = ImageDraw.Draw(canvas)
        self._draw_os_topbar(d, "collection")

        if not self.all_entries:
            pad_x = 44 if w <= 680 else 110
            box = (pad_x, 114, w - pad_x, 366)
            d.rounded_rectangle(box, radius=20, fill=COL_CARD_BG, outline=COL_CARD_BORDER, width=1)
            msg1 = "Field Journal Empty"
            msg2 = "Point at any plant, bird, fungus, or insect and press SCAN."
            self._draw_text_y_centered(d, w * 0.5, 166, msg1, self.f_ask_q, COL_COMMON_WHITE, align="center", cap_ref=True)
            for i, ln in enumerate(self._wrap_centered_lines(d, msg2, self.f_body, (box[2] - box[0]) - 56, max_lines=2)):
                self._draw_text_y_centered(
                    d, w * 0.5, 212 + i * 26, ln, self.f_body, COL_SCI_MUTED, align="center", cap_ref=True
                )
            cta = (w // 2 - 126, 284, w // 2 + 126, 336)
            self._draw_dot_pill(
                d,
                cta,
                COL_BTN_SCAN,
                "OPEN CAMERA",
                fill_override=COL_CARD_BG,
                text_color=COL_COMMON_WHITE,
                outline_color=COL_BTN_SCAN,
                font=self.f_tab,
                radius=26,
                border_w=2,
                dot_r=7,
            )
            self._register_hit(cta, "mode", "viewfinder")
            return canvas.convert("RGB")

        cols = self._collection_cols()
        per_page = cols * 2
        total_pages = max(1, math.ceil(len(self.all_entries) / float(per_page)))
        cur_page = self.collection_cursor // per_page
        start_i = cur_page * per_page
        page_entries = self.all_entries[start_i : start_i + per_page]

        gap_x, gap_y = 11, 10
        x_start, y_start = 12, 62
        card_w = (w - 2 * x_start - gap_x * (cols - 1)) // cols  # 198px at w=640
        card_h = 176

        for slot, ent in enumerate(page_entries):
            idx = start_i + slot
            col = slot % cols
            row = slot // cols
            cx0 = x_start + col * (card_w + gap_x)
            cy0 = y_start + row * (card_h + gap_y)
            cbox = (cx0, cy0, cx0 + card_w, cy0 + card_h)
            selected = idx == self.collection_cursor
            ent_toxic = self._is_entry_toxic(ent)

            # Subtle warm card drop keyline + crisp archival card (ONLY `selected` gets bold colored border!)
            d.rounded_rectangle((cx0, cy0 + 2, cx0 + card_w, cy0 + card_h + 2), radius=18, fill=(224, 217, 202, 255))
            d.rounded_rectangle(
                cbox,
                radius=18,
                fill=(254, 251, 246) if selected else COL_CARD_BG,
                outline=COL_HINGE_ORANGE if selected else COL_CARD_BORDER,
                width=3 if selected else 1,
            )

            # Determine 1-line vs 2-line Common Name fit (`Ruby-Throated Hummingbird` wraps cleanly on 2 lines!)
            raw_cname = str(ent.get("species_common") or "Specimen").strip()
            max_lbl_w = card_w - 18
            one_line_fits = self._text_size(d, raw_cname, self.f_grid_name)[0] <= max_lbl_w
            two_lines = (
                [raw_cname]
                if one_line_fits
                else self._wrap_centered_lines(d, raw_cname, self.f_grid_name_2l, max_lbl_w, max_lines=2)
            )

            # Hero-scaled die-cut sticker strictly between top badge zone (`cy0+29`) and bottom label zone
            em_cx = cx0 + card_w // 2
            em_cy = (cy0 + 84) if len(two_lines) == 1 else (cy0 + 82)
            stk_max_w = (card_w - 36) if len(two_lines) == 1 else (card_w - 48)
            stk_max_h = 102 if len(two_lines) == 1 else 88
            if self._entry_is_photo_card(ent):
                # Rounded specimen card thumbnails sit directly on the card.
                stk_max_h += 6
            else:
                mat_r = 43 if len(two_lines) == 1 else 38
                mat_fill = (249, 233, 230, 255) if ent_toxic else (*COL_CARD_MAT, 255)
                mat_ring = (226, 182, 176, 255) if ent_toxic else (*COL_CARD_BORDER, 255)
                self._draw_aa_ellipse(
                    canvas,
                    (em_cx - mat_r, em_cy - mat_r, em_cx + mat_r, em_cy + mat_r),
                    fill=mat_fill,
                    outline=mat_ring,
                    width=1.2,
                )
            stk = self._get_entry_sticker_rgba(ent, stk_max_w, stk_max_h)
            if stk is not None:
                sx = em_cx - stk.width // 2
                sy = em_cy - stk.height // 2
                canvas.alpha_composite(stk, (sx, sy))
            d = ImageDraw.Draw(canvas)

            # Top-Left `#001` tag + Top-Right `×N` (& `!` hazard) badges aligned on cy = cy0 + 18
            top_badge_cy = cy0 + 18.0
            dex_s = str(ent.get("dex_number") or f"#{idx + 1:03d}")
            self._draw_text_y_centered(
                d,
                cx0 + 11,
                top_badge_cy,
                dex_s,
                self.f_mono_xs,
                COL_HINGE_ORANGE if selected else COL_SCI_MUTED,
                align="left",
                cap_ref=True,
            )

            seen_n = max(1, int(ent.get("seen_count") or 1))
            cnt_s = f"×{seen_n}"
            cw_c, _ = self._text_size(d, cnt_s, self.f_mono_xs)
            c_pw = max(30, cw_c + 14)
            c_pill = (cx0 + card_w - 8 - c_pw, cy0 + 7, cx0 + card_w - 8, cy0 + 29)
            c_fill = COL_HINGE_ORANGE if seen_n > 1 else COL_PILL_IDLE
            c_txt = (255, 255, 255) if seen_n > 1 else COL_SCI_MUTED
            d.rounded_rectangle(c_pill, radius=11, fill=c_fill)
            self._draw_text_in_box(d, c_pill, cnt_s, self.f_mono_xs, c_txt, cap_ref=True)

            if ent_toxic:
                haz_box = (c_pill[0] - 26, cy0 + 7, c_pill[0] - 4, cy0 + 29)
                d.rounded_rectangle(haz_box, radius=11, fill=COL_RED_TOXIC)
                self._draw_text_in_box(d, haz_box, "!", self.f_mono_xs, (255, 255, 255), cap_ref=True)

            # Bottom centered Common Name (1-line 17px Bold or 2-line 14px Bold — >=10px bottom clearance!)
            if len(two_lines) == 1:
                self._draw_text_y_centered(
                    d, em_cx, cy0 + card_h - 20, two_lines[0], self.f_grid_name, COL_COMMON_WHITE, align="center", cap_ref=True
                )
            else:
                self._draw_text_y_centered(
                    d, em_cx, cy0 + card_h - 35, two_lines[0], self.f_grid_name_2l, COL_COMMON_WHITE, align="center", cap_ref=True
                )
                self._draw_text_y_centered(
                    d, em_cx, cy0 + card_h - 18, two_lines[1], self.f_grid_name_2l, COL_COMMON_WHITE, align="center", cap_ref=True
                )

            self._register_hit(cbox, "open_entry", idx)

        # Clean, uncrowded bottom bar (`y = 432..470`, cy = 451)
        bar_y0, bar_y1 = 432, 470
        bar_cy = (bar_y0 + bar_y1) * 0.5
        tot_seen = sum(max(1, int(e.get("seen_count") or 1)) for e in self.all_entries)
        cnt_lbl = f"{len(self.all_entries):02d} SPECIES · {tot_seen:02d} LOGGED"
        self._draw_text_y_centered(d, 14, bar_cy, cnt_lbl, self.f_mono_xs, COL_SCI_MUTED, align="left", cap_ref=True)

        next_box = (w - 50, bar_y0, w - 12, bar_y1)
        p_txt = f"{cur_page + 1} / {total_pages}"
        pw, _ = self._text_size(d, p_txt, self.f_mono_xs)
        p_span = max(54, pw + 18)
        prev_box = (next_box[0] - p_span - 38, bar_y0, next_box[0] - p_span, bar_y1)

        self._draw_circle_chevron_button(d, prev_box, "left")
        self._draw_circle_chevron_button(d, next_box, "right")
        self._draw_text_y_centered(
            d,
            (prev_box[2] + next_box[0]) * 0.5,
            bar_cy,
            p_txt,
            self.f_mono_xs,
            COL_COMMON_WHITE,
            align="center",
            cap_ref=True,
        )
        self._register_hit(prev_box, "page_collection", -1)
        self._register_hit(next_box, "page_collection", +1)

        insp_box = (prev_box[0] - 116, bar_y0, prev_box[0] - 10, bar_y1)
        self._draw_dot_pill(
            d,
            insp_box,
            COL_BTN_SCAN,
            "OPEN",
            fill_override=COL_CARD_BG,
            text_color=COL_COMMON_WHITE,
            outline_color=COL_BTN_SCAN,
            font=self.f_sans_xs,
            border_w=2,
            dot_r=6,
        )
        self._register_hit(insp_box, "open_entry", self.collection_cursor)

        return canvas.convert("RGB")

    # ------------------------------------------------------------------
    # Screen 4: Offline Biodiversity & First-Aid Guide (`guide`)
    # ------------------------------------------------------------------

    def _render_guide_mode(self) -> Image.Image:
        w, h = self.dsi_w, self.dsi_h
        canvas = Image.new("RGB", (w, h), COL_BG_OS)
        d = ImageDraw.Draw(canvas)
        self._draw_os_topbar(d, "guide")

        filt_y0, filt_y1 = 64, 102
        filt_cy = (filt_y0 + filt_y1) * 0.5
        filter_defs = [
            (0, "ALL", (14, filt_y0, 80, filt_y1)),
            (1, "FLORA", (88, filt_y0, 180, filt_y1)),
            (2, "FAUNA", (188, filt_y0, 282, filt_y1)),
            (3, "FIRST AID", (290, filt_y0, 412, filt_y1)),
        ]
        for fidx, flbl, fbox in filter_defs:
            self._draw_pill_button(d, fbox, flbl, active=(self.guide_filter_idx == fidx), font=self.f_sans_xs)
            self._register_hit(fbox, "guide_filter", fidx)

        items = self._filtered_guide_items()
        if not items:
            d.text((28, 148), "Loading local field guide…", font=self.f_body, fill=COL_SCI_MUTED)
            return canvas

        self.guide_index = min(max(self.guide_index, 0), len(items) - 1)
        idx_lbl = f"{self.guide_index + 1} / {len(items)}"
        self._draw_text_y_centered(d, float(w - 18), filt_cy, idx_lbl, self.f_dex_med, COL_COMMON_WHITE, align="right", cap_ref=True)

        # Single spacious full-width Reference Card (`112 .. h - 62`)
        cur = items[self.guide_index]
        cbox = (14, 112, w - 14, h - 62)
        badge_col = COL_RED_TOXIC if cur["hazard"] else (COL_AMBER_WARN if cur["group"] == "NOMAD" else COL_HINGE_ORANGE)
        badge_fg = COL_COMMON_WHITE if badge_col == COL_AMBER_WARN else (255, 255, 255)
        d.rounded_rectangle(
            cbox,
            radius=18,
            fill=COL_CARD_BG,
            outline=COL_RED_TOXIC if cur["hazard"] else COL_CARD_BORDER,
            width=2 if cur["hazard"] else 1,
        )
        d.rounded_rectangle((25, 128, 29, h - 78), radius=2, fill=badge_col)

        rx = 40
        mw = (w - 14) - rx - 20

        btxt = self._fit_line(
            d,
            f"! {cur['badge']} · {cur['hazard']}" if cur["hazard"] else f"{cur['badge']} · {cur['status'].upper()}",
            self.f_sans_xs,
            mw - 24,
        )
        bbb = d.textbbox((0, 0), btxt, font=self.f_sans_xs)
        bw = bbb[2] - bbb[0]
        b_box = (rx, 124, rx + min(mw, bw + 24), 152)
        d.rounded_rectangle(b_box, radius=14, fill=badge_col)
        self._draw_text_in_box(d, b_box, btxt, self.f_sans_xs, badge_fg, align="center", cap_ref=True)

        self._draw_text_y_centered(
            d, rx, 174.0, self._fit_line(d, cur["title"], self.f_common, mw), self.f_common, COL_COMMON_WHITE, align="left", cap_ref=True
        )
        ry = 198
        if cur["subtitle"]:
            self._draw_text_y_centered(
                d, rx, 206.0, self._fit_line(d, cur["subtitle"], self.f_sci, mw), self.f_sci, COL_SCI_MUTED, align="left", cap_ref=True
            )
            ry = 224

        # 1. Distill concise complete diagnostic summary (up to 2 lines, clause-clean when possible)
        s1_raw = " ".join(str(cur.get("section1_body") or "").split()).strip()
        s2_raw = " ".join(str(cur.get("section2_body") or "").strip().split()).strip()
        if s1_raw:
            s1_clauses = [c.strip() for c in re.split(r"(?<=[.;])\s+|,\s+and\s+", s1_raw) if c.strip()]
            s1_pick = s1_clauses[0] if s1_clauses else s1_raw
            if s1_pick and s1_pick[-1] not in ".!?":
                s1_pick += "."
            trait_lines = self._wrap_centered_lines(d, s1_pick, self.f_body, mw, max_lines=2)
            for idx_t, ln in enumerate(trait_lines):
                self._draw_text_y_centered(
                    d, rx, float(ry + 10 + idx_t * 24), ln, self.f_body, COL_COMMON_WHITE, align="left", cap_ref=True
                )
            ry += len(trait_lines) * 24 + 8

        # 2. Dedicated Safety / Field Caution Callout Box (complete first clause — never cuts off mid-warning!)
        if s2_raw:
            s2_clauses = [c.strip() for c in re.split(r"(?<=[.!?;])\s+", s2_raw) if c.strip()]
            s2_pick = s2_clauses[0] if s2_clauses else s2_raw
            if s2_pick[-1] == ";":
                s2_pick = s2_pick[:-1] + "."
            elif s2_pick[-1] not in ".!?":
                s2_pick += "."
            call_w = mw - 24
            s2_lines = self._wrap_centered_lines(d, s2_pick, self.f_sans_xs, call_w, max_lines=2)
            call_h = 16 + len(s2_lines) * 20
            call_y0 = min(ry + 2, cbox[3] - 48 - call_h)
            call_box = (rx, call_y0, rx + mw, call_y0 + call_h)
            is_haz = bool(cur["hazard"])
            c_fill = (251, 234, 231) if is_haz else COL_CARD_MAT
            c_out = COL_RED_TOXIC if is_haz else COL_CARD_BORDER
            c_ink = COL_RED_TOXIC if is_haz else COL_COMMON_WHITE
            d.rounded_rectangle(call_box, radius=11, fill=c_fill, outline=c_out, width=1)
            for idx_s, sln in enumerate(s2_lines):
                self._draw_text_y_centered(
                    d, rx + 12, float(call_y0 + 18 + idx_s * 20), sln, self.f_sans_xs, c_ink, align="left", cap_ref=True
                )

        # 3. Synchronized Lower-Screen Pagination Bar inside bottom of card (`cbox[3] - 42 .. cbox[3] - 8`)
        has_guide_pages = getattr(self.sharp, "max_scroll_offset", 0) > 0 and getattr(self.sharp, "_last_mode", "") == "mode_card"
        foot_cy = float(cbox[3] - 24)
        dot_c = COL_HINGE_ORANGE if has_guide_pages else COL_GREEN_OK
        d.ellipse([rx, int(round(foot_cy - 4)), rx + 8, int(round(foot_cy + 4))], fill=dot_c)
        if has_guide_pages:
            pg_c = self.sharp.scroll_offset + 1
            pg_t = self.sharp.max_scroll_offset + 1
            cue_s = f"Full entry below  ·  Page {pg_c} / {pg_t}"
            up_g = (cbox[2] - 156, int(round(foot_cy - 15)), cbox[2] - 88, int(round(foot_cy + 15)))
            dn_g = (cbox[2] - 82, int(round(foot_cy - 15)), cbox[2] - 14, int(round(foot_cy + 15)))
            self._draw_pill_button(d, up_g, "UP", active=False, outline_color=COL_HINGE_ORANGE, font=self.f_sans_xs, radius=12, icon_dir="up")
            self._draw_pill_button(d, dn_g, "DN", active=False, outline_color=COL_HINGE_ORANGE, font=self.f_sans_xs, radius=12, icon_dir="down")
            self._register_hit(up_g, "sharp_scroll", -1)
            self._register_hit(dn_g, "sharp_scroll", +1)
        else:
            cue_s = "Full entry displayed on lower screen"
        self._draw_text_y_centered(d, rx + 15, foot_cy, cue_s, self.f_sans_xs, COL_SCI_MUTED, align="left", cap_ref=True)

        # Bottom navigation strip (`h - 52 .. h - 12`)
        bar_y0, bar_y1 = h - 52, h - 12
        gp_prev = (14, bar_y0, 120, bar_y1)
        gp_next = (w - 120, bar_y0, w - 14, bar_y1)
        self._draw_pill_button(d, gp_prev, "PREV", active=False, font=self.f_sans_xs, icon_dir="left")
        self._draw_pill_button(d, gp_next, "NEXT", active=False, font=self.f_sans_xs, icon_dir="right")
        self._register_hit(gp_prev, "guide_step", -1)
        self._register_hit(gp_next, "guide_step", +1)

        mid_box = (gp_prev[2] + 8, bar_y0, gp_next[0] - 8, bar_y1)
        mid_w = mid_box[2] - mid_box[0]
        if mid_w > 120:
            saf = self._fit_line(d, GUIDE_SAFETY_LINE, self.f_mono_tiny, mid_w)
            self._draw_text_in_box(d, mid_box, saf, self.f_mono_tiny, COL_SCI_MUTED, align="center", cap_ref=True)

        return canvas

    # ------------------------------------------------------------------
    # Screen 5: System Telemetry, Storage & Controls (`system`)
    # ------------------------------------------------------------------

    def _render_system_mode(self) -> Image.Image:
        w, h = self.dsi_w, self.dsi_h
        canvas = Image.new("RGB", (w, h), COL_BG_OS)
        d = ImageDraw.Draw(canvas)
        self._draw_os_topbar(d, "system")

        snap = self.telemetry.snapshot(self.controller)
        st = snap["storage"]
        cp = snap["compute"]
        ok = snap["status"]

        mid_x = w // 2
        lx0, lx1 = 14, mid_x - 6
        rx0, rx1 = mid_x + 6, w - 14
        lw_in = (lx1 - lx0) - 32
        rw_in = (rx1 - rx0) - 32

        # 1. Top-Left Card: Storage & Archive (`66..258`)
        c1 = (lx0, 66, lx1, 258)
        d.rounded_rectangle(c1, radius=16, fill=COL_CARD_BG, outline=COL_CARD_BORDER, width=1)
        drive_hdr = "USB 3.2 STORAGE" if st.get("short_drive") == "SSD" else "INTERNAL STORAGE"
        self._draw_text_y_centered(d, lx0 + 16, 84.0, drive_hdr, self.f_sans_xs, COL_DIM_TEXT, cap_ref=True)
        self._draw_text_y_centered(d, lx0 + 16, 114.0, f"{st['free_gb']:.1f} GB FREE", self.f_stat_big, COL_COMMON_WHITE, cap_ref=True)
        self._draw_text_y_centered(
            d,
            lx0 + 16,
            144.0,
            f"{st['used_gb']:.1f} / {st['total_gb']:.1f} GB ({st['used_pct']:.0f}%)",
            self.f_sans_xs,
            COL_SCI_MUTED,
            cap_ref=True,
        )

        bx0, by0, bx1, by1 = lx0 + 16, 162, lx1 - 16, 174
        bar_w = max(10, bx1 - bx0)
        d.rounded_rectangle((bx0, by0, bx1, by1), radius=6, fill=COL_CARD_MAT, outline=COL_CARD_BORDER, width=1)
        used_w = int(round(bar_w * min(1.0, max(0.03, st["used_pct"] / 100.0))))
        d.rounded_rectangle((bx0, by0, bx0 + used_w, by1), radius=6, fill=COL_HINGE_ORANGE)

        self._draw_text_y_centered(d, lx0 + 16, 193.0, f"AI Models: {st['models_gb']:.1f} GB", self.f_mono_xs, COL_COMMON_WHITE, cap_ref=True)
        self._draw_text_y_centered(d, lx0 + 16, 215.0, f"Field Guide KB: {st['kb_gb']:.2f} GB", self.f_mono_xs, COL_SCI_MUTED, cap_ref=True)
        self._draw_text_y_centered(
            d,
            lx0 + 16,
            237.0,
            f"Journal: {len(self.all_entries)} ({st['captures_mb']:.1f} MB)",
            self.f_mono_xs,
            COL_GREEN_OK,
            cap_ref=True,
        )

        # 2. Top-Right Card: Compute, Thermal & Power (`66..258`)
        c2 = (rx0, 66, rx1, 258)
        d.rounded_rectangle(c2, radius=16, fill=COL_CARD_BG, outline=COL_CARD_BORDER, width=1)
        self._draw_text_y_centered(d, rx0 + 16, 84.0, "THERMAL · POWER · BATTERY", self.f_sans_xs, COL_DIM_TEXT, cap_ref=True)

        if cp["temp_c"] is not None:
            temp_str = f"{cp['temp_c']:.1f}°C"
            t_col = COL_GREEN_OK if cp["temp_c"] < 68 else (COL_AMBER_WARN if cp["temp_c"] < 78 else COL_RED_TOXIC)
        else:
            temp_str = "— °C"
            t_col = COL_SCI_MUTED
        self._draw_text_y_centered(d, rx0 + 16, 114.0, temp_str, self.f_stat_big, t_col, cap_ref=True)

        pwr_str = f"{cp['power_w']:.1f} W" if cp["power_w"] is not None else "~6.3 W"
        self._draw_text_y_centered(d, float(rx1 - 16), 114.0, pwr_str, self.f_stat_big, COL_COMMON_WHITE, align="right", cap_ref=True)

        d.line([(rx0 + 16, 138), (rx1 - 16, 138)], fill=COL_CARD_BORDER, width=1)

        fan_s = f"{cp['fan_rpm']} RPM" if cp["fan_rpm"] is not None else "AUTO PWM"
        self._draw_text_y_centered(d, rx0 + 16, 157.0, f"Battery: ~{cp['est_batt_hr']:.1f} hr est.", self.f_mono_xs, COL_GREEN_OK, cap_ref=True)
        self._draw_text_y_centered(d, rx0 + 16, 181.0, f"Cooler: {fan_s}", self.f_mono_xs, COL_COMMON_WHITE, cap_ref=True)
        self._draw_text_y_centered(
            d,
            rx0 + 16,
            205.0,
            f"Memory: {cp['ram_used_gb']:.1f} / {cp['ram_total_gb']:.1f} GB",
            self.f_mono_xs,
            COL_COMMON_WHITE,
            cap_ref=True,
        )
        net_up = self._fit_line(d, f"{cp['lan_ip']} · Up {cp['uptime']}", self.f_mono_xs, rw_in)
        self._draw_text_y_centered(d, rx0 + 16, 229.0, net_up, self.f_mono_xs, COL_SCI_MUTED, cap_ref=True)

        # 3. Bottom-Left Card: Hardware & AI Subsystems (`268..468`)
        c3 = (lx0, 268, lx1, h - 12)
        d.rounded_rectangle(c3, radius=16, fill=COL_CARD_BG, outline=COL_CARD_BORDER, width=1)
        self._draw_text_y_centered(d, lx0 + 16, 286.0, "SUBSYSTEMS", self.f_sans_xs, COL_DIM_TEXT, cap_ref=True)

        checks = [
            ("Cam 3", ok["camera"]),
            ("Gemma 4", ok["gemma"]),
            ("BioCLIP 2", ok["bioclip"]),
            ("Geo Prior", bool(ok.get("geo_prior", getattr(self.controller, "geo_prior", None) is not None))),
            ("Perch v2", ok["perch"]),
            ("Sharp LCD", ok["sharp_spi"]),
            ("GPS UART", ok["gps_uart"]),
            ("Audio I/O", ok["mic"] and ok["speaker"]),
        ]
        col_stride = (lx1 - lx0 - 24) // 2
        for idx, (lbl, is_up) in enumerate(checks):
            col_i = idx % 2
            row_i = idx // 2
            px = lx0 + 16 + col_i * col_stride
            row_cy = 314.0 + row_i * 27.0
            dc = COL_GREEN_OK if is_up else COL_AMBER_WARN
            d.ellipse([px, int(round(row_cy - 5)), px + 10, int(round(row_cy + 5))], fill=dc)
            self._draw_text_y_centered(
                d,
                px + 16,
                row_cy,
                lbl,
                self.f_sans_xs,
                COL_COMMON_WHITE if is_up else COL_SCI_MUTED,
                cap_ref=True,
            )

        d.line([(lx0 + 16, h - 42), (lx1 - 16, h - 42)], fill=COL_CARD_BORDER, width=1)
        saf_sys = self._fit_line(d, SYS_SAFETY_LINE, self.f_mono_tiny, lw_in)
        self._draw_text_y_centered(d, lx0 + 16, float(h - 27), saf_sys, self.f_mono_tiny, COL_SCI_MUTED, cap_ref=True)

        # 4. Bottom-Right Card: Display & Audio Controls (`268..468`)
        c4 = (rx0, 268, rx1, h - 12)
        d.rounded_rectangle(c4, radius=16, fill=COL_CARD_BG, outline=COL_CARD_BORDER, width=1)
        self._draw_text_y_centered(d, rx0 + 16, 286.0, "DISPLAY & CONTROLS", self.f_sans_xs, COL_DIM_TEXT, cap_ref=True)

        p_gap = 6
        p_w = (rw_in - p_gap * 3) // 4
        for i, prof in enumerate(DISPLAY_PROFILES):
            bx = rx0 + 16 + i * (p_w + p_gap)
            pbox = (bx, 305, bx + p_w, 344)
            self._draw_pill_button(d, pbox, prof, active=(self.display_profile_idx == i), font=self.f_sans_xs, radius=12)
            self._register_hit(pbox, "set_brightness", i)

        half_w = (rw_in - 8) // 2
        mute_box = (rx0 + 16, 355, rx0 + 16 + half_w, 396)
        mute_lbl = "MUTED" if self.tts_muted else "VOICE ON"
        self._draw_pill_button(d, mute_box, mute_lbl, active=not self.tts_muted, font=self.f_sans_xs, radius=13)
        self._register_hit(mute_box, "toggle_mute", None)

        ref_box = (mute_box[2] + 8, 355, rx1 - 16, 396)
        self._draw_pill_button(d, ref_box, "REFRESH", active=False, font=self.f_sans_xs, radius=13)
        self._register_hit(ref_box, "refresh_stats", None)

        clr_box = (rx0 + 16, 408, rx1 - 16, 452)
        clr_confirm = time.monotonic() < self._clear_confirm_until
        clr_lbl = "TAP AGAIN TO ERASE" if clr_confirm else f"CLEAR JOURNAL ({len(self.all_entries)})"
        self._draw_pill_button(
            d,
            clr_box,
            clr_lbl,
            active=clr_confirm,
            fill_override=COL_RED_TOXIC if clr_confirm else (250, 232, 228),
            text_color=(255, 255, 255) if clr_confirm else COL_RED_TOXIC,
            outline_color=COL_RED_TOXIC,
            font=self.f_sans_xs,
            radius=14,
        )
        self._register_hit(clr_box, "clear_journal", None)

        return canvas

    # ------------------------------------------------------------------
    # Screen 5b: Oversized Ask Console (`ask_console` — Answer on Sharp)
    # ------------------------------------------------------------------

    def _render_ask_console_mode(self) -> Image.Image:
        w, h = self.dsi_w, self.dsi_h
        canvas = Image.new("RGB", (w, h), COL_BG_OS)
        d = ImageDraw.Draw(canvas)
        self._draw_os_topbar(d, active_tab="ask_console")

        has_mic = self._has_microphone()
        active_turn: Optional[Dict[str, str]] = None
        if self.qa_history and 0 <= self.qa_history_idx < len(self.qa_history):
            active_turn = self.qa_history[self.qa_history_idx]

        # --------------------------------------------------------------
        # Subview A: Oversized Thumb Keyboard (`ask_kb_open == True`)
        # --------------------------------------------------------------
        if self.ask_kb_open:
            hide_box = (w - 92, 64, w - 14, 118)
            clr_box = (w - 176, 64, w - 98, 118)
            in_box = (14, 64, w - 184, 118)
            in_cy = (in_box[1] + in_box[3]) * 0.5

            d.rounded_rectangle(in_box, radius=14, fill=COL_CARD_BG, outline=COL_HINGE_ORANGE, width=2)
            cursor_on = ((self._anim_tick // 15) % 2) == 0
            raw_txt = self.ask_input_text
            max_in_w = (in_box[2] - in_box[0]) - 28
            if raw_txt:
                disp = raw_txt + ("|" if cursor_on else "")
                while len(disp) > 8 and self._text_size(d, disp, self.f_ask_input)[0] > max_in_w:
                    disp = "…" + disp[2:]
                self._draw_text_y_centered(d, in_box[0] + 14, in_cy, disp, self.f_ask_input, COL_COMMON_WHITE, cap_ref=True)
            else:
                hint = "Type a question…" + ("|" if cursor_on else "")
                self._draw_text_y_centered(d, in_box[0] + 14, in_cy, hint, self.f_ask_input, COL_DIM_TEXT, cap_ref=True)

            self._draw_pill_button(d, clr_box, "CLR", active=False, font=self.f_sans_xs, radius=14)
            self._register_hit(clr_box, "ask_key", "CLEAR")

            self._draw_pill_button(d, hide_box, "DONE", active=False, font=self.f_sans_xs, radius=14)
            self._register_hit(hide_box, "ask_kb_toggle", False)

            # 4-Row Tall Thumb Keyboard (`y = 128..468`, 79 px tall keys!)
            rows = QWERTY_SYM_ROWS if self.ask_kb_symbols else QWERTY_ALPHA_ROWS
            key_h = 79
            row_gap = 8
            y_start = 128
            for r_idx, row_keys in enumerate(rows):
                ky0 = y_start + r_idx * (key_h + row_gap)
                ky1 = ky0 + key_h
                n_k = len(row_keys)
                gap_x = 5 if w <= 680 else 6
                avail_w = (w - 28) - gap_x * (n_k - 1)
                kw = avail_w // n_k
                kx = 14
                for k_idx, k_lbl in enumerate(row_keys):
                    kx1 = (w - 14) if k_idx == n_k - 1 else (kx + kw)
                    kbox = (kx, ky0, kx1, ky1)
                    is_fn = k_lbl in ("123", "ABC", "BKSP")
                    disp_lbl = "DEL" if k_lbl == "BKSP" else k_lbl
                    k_fill = COL_PILL_IDLE if is_fn else COL_CARD_BG
                    d.rounded_rectangle(kbox, radius=12, fill=k_fill, outline=COL_CARD_BORDER, width=1)
                    fnt = self.f_sans_xs if is_fn else self.f_key
                    self._draw_text_in_box(d, kbox, disp_lbl, fnt, COL_COMMON_WHITE, align="center", cap_ref=True)
                    self._register_hit(kbox, "ask_key", k_lbl)
                    kx = kx1 + gap_x

            # Row 4: SURPRISE | SPACE | VOICE (if mic) | ASK
            r4_y0 = y_start + 3 * (key_h + row_gap)
            r4_y1 = h - 12

            rnd_box = (14, r4_y0, 138, r4_y1)
            self._draw_pill_button(d, rnd_box, "SURPRISE", active=False, font=self.f_sans_xs, radius=14)
            self._register_hit(rnd_box, "ask_random", None)

            go_box = (w - 144, r4_y0, w - 14, r4_y1)
            if has_mic:
                mic_box = (w - 262, r4_y0, w - 152, r4_y1)
                spc_box = (146, r4_y0, w - 270, r4_y1)
                self._draw_dot_pill(
                    d,
                    mic_box,
                    COL_BTN_ASK,
                    "VOICE",
                    fill_override=COL_CARD_BG,
                    text_color=COL_COMMON_WHITE,
                    outline_color=COL_BTN_ASK,
                    font=self.f_sans_xs,
                    radius=14,
                    border_w=2,
                    dot_r=6,
                )
                self._register_hit(mic_box, "ask_voice", None)
            else:
                spc_box = (146, r4_y0, w - 152, r4_y1)

            self._draw_pill_button(
                d,
                spc_box,
                "SPACE",
                active=False,
                fill_override=COL_CARD_BG,
                text_color=COL_SCI_MUTED,
                font=self.f_tab,
                radius=14,
            )
            self._register_hit(spc_box, "ask_key", "SPACE")

            can_ask = bool(self.ask_input_text.strip())
            go_fill = COL_HINGE_ORANGE if can_ask else COL_PILL_IDLE
            go_txt = (255, 255, 255) if can_ask else COL_DIM_TEXT
            d.rounded_rectangle(go_box, radius=14, fill=go_fill, outline=COL_HINGE_HILITE if can_ask else COL_CARD_BORDER, width=1)
            self._draw_text_in_box(d, go_box, "ASK", self.f_key, go_txt, align="center", cap_ref=True)
            self._register_hit(go_box, "ask_key", "ENTER")

            return canvas

        # --------------------------------------------------------------
        # Subview B: Large-Type Question & Controls Deck (Answer on Sharp)
        # --------------------------------------------------------------
        sp_box = (w - 150, 66, w - 14, 120)
        if has_mic:
            vc_box = (w - 274, 66, w - 158, 120)
            comp_box = (14, 66, w - 282, 120)
            self._draw_dot_pill(
                d,
                vc_box,
                COL_BTN_ASK,
                "VOICE",
                fill_override=COL_CARD_BG,
                text_color=COL_COMMON_WHITE,
                outline_color=COL_BTN_ASK,
                font=self.f_tab,
                radius=16,
                border_w=2,
                dot_r=6,
            )
            self._register_hit(vc_box, "ask_voice", None)
        else:
            comp_box = (14, 66, w - 158, 120)

        comp_cy = (comp_box[1] + comp_box[3]) * 0.5
        d.rounded_rectangle(comp_box, radius=16, fill=COL_CARD_BG, outline=COL_CARD_BORDER, width=1)
        prompt_raw = self.ask_input_text if self.ask_input_text else "Tap to type…"
        prompt_disp = self._fit_line(d, prompt_raw, self.f_ask_input, (comp_box[2] - comp_box[0]) - 32)
        prompt_col = COL_COMMON_WHITE if self.ask_input_text else COL_SCI_MUTED
        self._draw_text_y_centered(d, comp_box[0] + 16, comp_cy, prompt_disp, self.f_ask_input, prompt_col, cap_ref=True)
        self._register_hit(comp_box, "ask_kb_toggle", True)

        self._draw_pill_button(
            d,
            sp_box,
            "SURPRISE",
            active=True,
            fill_override=COL_HINGE_ORANGE,
            outline_color=COL_HINGE_HILITE,
            font=self.f_tab,
            radius=16,
        )
        self._register_hit(sp_box, "ask_random", None)

        # Row 2: Tall Quick-Prompt Pills (`y = 130..174`, 44 px tall — unified `self.f_tab` + `cap_ref=True`)
        ry0, ry1 = 130, 174
        more_box = (w - 110, ry0, w - 14, ry1)
        self._draw_pill_button(d, more_box, "MORE", active=False, font=self.f_tab, radius=15, icon_dir="right")
        self._register_hit(more_box, "ask_more_sparks", None)

        cx = 14
        max_chip_x = more_box[0] - 8
        if self.ask_context_species:
            ctx_lbl = f"{self.ask_context_species[:14].upper()} ×"
            cbb = d.textbbox((0, 0), ctx_lbl, font=self.f_tab)
            cw = cbb[2] - cbb[0]
            cbox = (cx, ry0, cx + cw + 26, ry1)
            if cbox[2] <= max_chip_x:
                self._draw_pill_button(
                    d,
                    cbox,
                    ctx_lbl,
                    active=False,
                    fill_override=(250, 234, 226),
                    text_color=COL_HINGE_ORANGE,
                    outline_color=COL_HINGE_ORANGE,
                    font=self.f_tab,
                    radius=15,
                )
                self._register_hit(cbox, "ask_clear_ctx", None)
                cx = cbox[2] + 8

        sparks = self._visible_curiosity_sparks()
        for s_idx, (short_lbl, full_q) in enumerate(sparks):
            sbb = d.textbbox((0, 0), short_lbl, font=self.f_tab)
            sw = sbb[2] - sbb[0]
            sbox = (cx, ry0, cx + sw + 28, ry1)
            if sbox[2] > max_chip_x:
                break
            is_sel = s_idx == (self.ask_spark_cursor % max(1, len(sparks)))
            self._draw_pill_button(
                d,
                sbox,
                short_lbl,
                active=False,
                fill_override=COL_CARD_BG if is_sel else COL_PILL_IDLE,
                outline_color=COL_HINGE_ORANGE if is_sel else COL_CARD_BORDER,
                font=self.f_tab,
                radius=15,
            )
            self._register_hit(sbox, "ask_submit_text", full_q)
            cx = sbox[2] + 8

        # Main Deck Card (`y = 184..468`)
        card_box = (14, 184, w - 14, h - 12)
        d.rounded_rectangle(card_box, radius=18, fill=COL_CARD_BG, outline=COL_CARD_BORDER, width=1)

        if self.is_busy:
            cx_m, cy_m = w // 2, 294
            pulse = 0.5 * (1.0 + math.sin(self._anim_tick * 0.28))
            r_ring = 30.0 + 4.0 * pulse
            rgba_c = canvas.convert("RGBA")
            self._draw_aa_ellipse(
                rgba_c,
                (cx_m - r_ring, cy_m - r_ring, cx_m + r_ring, cy_m + r_ring),
                outline=COL_HINGE_ORANGE,
                width=3.0,
            )
            canvas = rgba_c.convert("RGB")
            d = ImageDraw.Draw(canvas)
            lbl = self.busy_label or "THINKING…"
            self._draw_text_in_box(d, (card_box[0], cy_m + 42, card_box[2], cy_m + 76), lbl, self.f_ask_q, COL_COMMON_WHITE, align="center", cap_ref=True)
            sub = "Answer will appear on the lower screen"
            self._draw_text_in_box(d, (card_box[0], cy_m + 78, card_box[2], cy_m + 108), sub, self.f_body, COL_SCI_MUTED, align="center", cap_ref=True)
            return canvas

        if active_turn:
            ax = card_box[0] + 22
            meta_cy = float(card_box[1] + 32)
            max_aw = card_box[2] - ax - 22

            badge_txt = self._fit_line(d, active_turn.get("source_badge") or "GEMMA 4", self.f_sans_xs, max_aw - 110)
            bbb = d.textbbox((0, 0), badge_txt, font=self.f_sans_xs)
            bw = bbb[2] - bbb[0]
            b_box = (ax, int(round(meta_cy - 14)), ax + bw + 24, int(round(meta_cy + 14)))
            d.rounded_rectangle(b_box, radius=14, fill=COL_HINGE_ORANGE)
            self._draw_text_in_box(d, b_box, badge_txt, self.f_sans_xs, (255, 255, 255), align="center", cap_ref=True)

            hist_lbl = f"Q {self.qa_history_idx + 1} / {len(self.qa_history)}"
            self._draw_text_y_centered(d, float(card_box[2] - 22), meta_cy, hist_lbl, self.f_mono_xs, COL_SCI_MUTED, align="right", cap_ref=True)

            # Large, high-contrast Question headline
            ay = card_box[1] + 58
            q_str = active_turn.get("question", "")
            for qln in self._wrap_centered_lines(d, q_str, self.f_ask_q, max_aw, max_lines=3):
                d.text((ax, ay), qln, font=self.f_ask_q, fill=COL_COMMON_WHITE)
                ay += 32

            # Lower-screen status indicator (answer prose lives on Sharp!)
            cue_cy = float(card_box[3] - 84)
            d.ellipse([ax, int(round(cue_cy - 5)), ax + 10, int(round(cue_cy + 5))], fill=COL_GREEN_OK)
            if getattr(self.sharp, "max_scroll_offset", 0) > 0 and getattr(self.sharp, "_last_mode", "") == "ask":
                pg_cur = self.sharp.scroll_offset + 1
                pg_tot = self.sharp.max_scroll_offset + 1
                cue_txt = f"Answer below  ·  Page {pg_cur} / {pg_tot}"
            else:
                cue_txt = "Answer displayed on lower screen"
            self._draw_text_y_centered(d, ax + 18, cue_cy, cue_txt, self.f_body_bold, COL_SCI_MUTED, cap_ref=True)

            # Clean 46px action bar along bottom of card
            by0, by1 = card_box[3] - 60, card_box[3] - 14
            has_pages = getattr(self.sharp, "max_scroll_offset", 0) > 0 and getattr(self.sharp, "_last_mode", "") == "ask"
            scr_out = COL_HINGE_ORANGE if has_pages else COL_CARD_BORDER

            up_box = (ax, by0, ax + 82, by1)
            dn_box = (ax + 90, by0, ax + 172, by1)
            self._draw_pill_button(d, up_box, "UP", active=False, outline_color=scr_out, font=self.f_sans_xs, radius=14, icon_dir="up")
            self._draw_pill_button(d, dn_box, "DN", active=False, outline_color=scr_out, font=self.f_sans_xs, radius=14, icon_dir="down")
            self._register_hit(up_box, "sharp_scroll", -1)
            self._register_hit(dn_box, "sharp_scroll", +1)

            nw_box = (card_box[2] - 134, by0, card_box[2] - 20, by1)
            rd_box = (nw_box[0] - 112, by0, nw_box[0] - 8, by1)

            if len(self.qa_history) > 1 and (rd_box[0] - dn_box[2]) >= 104:
                mid_hist = (dn_box[2] + rd_box[0]) // 2
                prv_box = (mid_hist - 48, by0, mid_hist - 4, by1)
                nxt_box = (mid_hist + 4, by0, mid_hist + 48, by1)
                self._draw_circle_chevron_button(d, prv_box, "left")
                self._draw_circle_chevron_button(d, nxt_box, "right")
                self._register_hit(prv_box, "ask_hist_step", -1)
                self._register_hit(nxt_box, "ask_hist_step", +1)

            self._draw_dot_pill(
                d,
                rd_box,
                COL_MUSTARD,
                "READ",
                fill_override=COL_PILL_IDLE,
                text_color=COL_COMMON_WHITE,
                outline_color=COL_MUSTARD,
                font=self.f_sans_xs,
                radius=14,
                dot_r=5,
            )
            self._register_hit(rd_box, "ask_speak_current", None)

            self._draw_pill_button(
                d,
                nw_box,
                "ASK NEW",
                active=True,
                fill_override=COL_HINGE_ORANGE,
                outline_color=COL_HINGE_HILITE,
                font=self.f_sans_xs,
                radius=14,
            )
            self._register_hit(nw_box, "ask_kb_toggle", True)
        else:
            # Clean, generous empty state (zero button letters — color dot cue!)
            ax = card_box[0] + 26
            ay = card_box[1] + 26
            max_aw = card_box[2] - ax - 26
            d.text((ax, ay), "Ask anything, offline.", font=self.f_voice_main, fill=COL_COMMON_WHITE)
            ay += 48
            desc = "Use the north (top) button for voice, or tap a topic above."
            for ln in self._wrap_centered_lines(d, desc, self.f_voice_sub, max_aw, max_lines=2):
                d.text((ax, ay), ln, font=self.f_voice_sub, fill=COL_SCI_MUTED)
                ay += 28

            by0, by1 = card_box[3] - 72, card_box[3] - 18
            if has_mic:
                vc_cta = (ax, by0, ax + 226, by1)
                self._draw_dot_pill(
                    d,
                    vc_cta,
                    COL_BTN_ASK,
                    "ASK BY VOICE",
                    fill_override=COL_PILL_IDLE,
                    text_color=COL_COMMON_WHITE,
                    outline_color=COL_BTN_ASK,
                    font=self.f_tab,
                    radius=16,
                    border_w=2,
                    dot_r=7,
                )
                self._register_hit(vc_cta, "ask_voice", None)
                ky_box = (vc_cta[2] + 14, by0, min(card_box[2] - 22, vc_cta[2] + 224), by1)
                self._draw_pill_button(d, ky_box, "KEYBOARD", active=False, font=self.f_tab, radius=16)
                self._register_hit(ky_box, "ask_kb_toggle", True)
            else:
                ky_box = (ax, by0, ax + 224, by1)
                self._draw_pill_button(
                    d,
                    ky_box,
                    "TYPE QUESTION",
                    active=True,
                    fill_override=COL_HINGE_ORANGE,
                    outline_color=COL_HINGE_HILITE,
                    font=self.f_tab,
                    radius=16,
                )
                self._register_hit(ky_box, "ask_kb_toggle", True)

                rnd_cta = (ky_box[2] + 14, by0, min(card_box[2] - 22, ky_box[2] + 224), by1)
                if rnd_cta[2] - rnd_cta[0] >= 130:
                    self._draw_pill_button(d, rnd_cta, "SURPRISE ME", active=False, font=self.f_tab, radius=16)
                    self._register_hit(rnd_cta, "ask_random", None)

        return canvas

    # ------------------------------------------------------------------
    # Screen 6: Minimalist Cobalt-Blue Voice Waveform (`listening` | `ask`)
    # ------------------------------------------------------------------

    def _render_voice_mode(self, phase: Optional[float] = None) -> Image.Image:
        w, h = self.dsi_w, self.dsi_h
        canvas = Image.new("RGB", (w, h), COL_BG_OS)
        d = ImageDraw.Draw(canvas)

        card_box = (12, 12, w - 12, h - 12)
        d.rounded_rectangle(card_box, radius=22, fill=COL_CARD_BG, outline=COL_CARD_BORDER, width=1)

        back_box = (26, 26, 138, 68)
        self._draw_dot_pill(
            d,
            back_box,
            COL_BTN_BACK,
            "BACK",
            fill_override=COL_PILL_IDLE,
            text_color=COL_COMMON_WHITE,
            outline_color=COL_CARD_BORDER,
            font=self.f_live,
            radius=21,
            dot_r=6,
        )
        self._register_hit(back_box, "voice_cancel", None)

        is_speaking_answer = (not self.is_busy) and (self.voice_headline != "Listening…")
        badge_lbl = "SPEAKING" if is_speaking_answer else ("BIRD AUDIO" if self.ui_mode == "listening" else "MIC LIVE")
        badge_col = COL_MUSTARD if is_speaking_answer else (COL_BTN_LISTEN if self.ui_mode == "listening" else COL_COBALT_MIC)
        badge_fg = (255, 255, 255) if badge_col in (COL_COBALT_MIC, COL_BTN_LISTEN) else COL_COMMON_WHITE
        mbb = d.textbbox((0, 0), badge_lbl, font=self.f_sans_xs)
        bw_m = mbb[2] - mbb[0]
        mic_badge = (w - 26 - (bw_m + 32), 26, w - 26, 68)
        d.rounded_rectangle(mic_badge, radius=21, fill=badge_col)
        self._draw_text_in_box(d, mic_badge, badge_lbl, self.f_sans_xs, badge_fg, align="center", cap_ref=True)

        t = (self._anim_tick / 30.0) if phase is None else float(phase)
        num_bars = 15
        bar_w, gap = 16, 12
        total_w = num_bars * bar_w + (num_bars - 1) * gap
        start_x = (w - total_w) // 2
        cy = int(round(h * 0.43))
        max_half_h = 78

        mid = (num_bars - 1) / 2.0
        energy = 0.65 if is_speaking_answer else 1.0
        use_warm_amber = is_speaking_answer or (self.ui_mode == "listening")
        primary_wave = COL_MUSTARD if use_warm_amber else COL_COBALT_MIC
        secondary_wave = (244, 210, 126) if use_warm_amber else COL_WAVE_IVORY

        for i in range(num_bars):
            dist = abs(i - mid) / mid
            gauss = math.exp(-2.1 * dist * dist)
            ripple = (
                0.56 * (0.5 + 0.5 * math.sin(t * 5.2 - dist * 4.2))
                + 0.30 * (0.5 + 0.5 * math.cos(t * 8.4 + dist * 6.8))
                + 0.14
            )
            amp = max(0.10, min(1.0, gauss * (0.30 + 0.70 * ripple * energy)))
            half_h = max(8, int(round(amp * max_half_h)))

            mix = min(1.0, max(0.0, (dist ** 1.15) * 0.72))
            r = int(round(primary_wave[0] * (1.0 - mix) + secondary_wave[0] * mix))
            g = int(round(primary_wave[1] * (1.0 - mix) + secondary_wave[1] * mix))
            b = int(round(primary_wave[2] * (1.0 - mix) + secondary_wave[2] * mix))

            x0 = start_x + i * (bar_w + gap)
            d.rounded_rectangle([x0, cy - half_h, x0 + bar_w, cy + half_h], radius=bar_w // 2, fill=(r, g, b))

        headline = self.voice_headline.strip() if self.voice_headline else "Listening…"
        lines = self._wrap_centered_lines(d, headline, self.f_voice_main, max_w=w - 72, max_lines=2)
        base_cy = (h - 122.0) if len(lines) == 1 else (h - 140.0)
        for idx, ln in enumerate(lines):
            lbb = d.textbbox((0, 0), ln, font=self.f_voice_main)
            lx = int(round(w * 0.5 - (lbb[0] + lbb[2]) * 0.5))
            self._draw_text_y_centered(d, lx, base_cy + idx * 38.0, ln, self.f_voice_main, COL_COMMON_WHITE, cap_ref=True)

        if self.voice_subline:
            sub_disp = self._fit_line(d, self.voice_subline, self.f_voice_sub, w - 72)
            sbb = d.textbbox((0, 0), sub_disp, font=self.f_voice_sub)
            sx = int(round(w * 0.5 - (sbb[0] + sbb[2]) * 0.5))
            self._draw_text_y_centered(d, sx, float(h - 56), sub_disp, self.f_voice_sub, COL_SCI_MUTED, cap_ref=True)

        return canvas

    # ------------------------------------------------------------------
    # Compositor & Display Brightness / Night-Vision Filter
    # ------------------------------------------------------------------

    def _apply_display_profile(self, img: Image.Image) -> Image.Image:
        prof = DISPLAY_PROFILES[self.display_profile_idx % len(DISPLAY_PROFILES)]
        if prof == "100%":
            return img
        if prof == "75%":
            return img.point(lambda p: int(p * 0.75))
        if prof == "50%":
            return img.point(lambda p: int(p * 0.50))
        gray = img.convert("L")
        r = gray.point(lambda p: min(255, int(p * 0.88)))
        g = gray.point(lambda p: int(p * 0.14))
        b = gray.point(lambda p: int(p * 0.04))
        return Image.merge("RGB", (r, g, b))

    def render_dsi_surface_pil(
        self,
        live_override: Optional[Image.Image] = None,
        voice_phase: Optional[float] = None,
    ) -> Image.Image:
        self._hitboxes = []
        if self.ui_mode in ("listening", "ask"):
            out = self._render_voice_mode(phase=voice_phase)
        elif self.ui_mode == "ask_console":
            out = self._render_ask_console_mode()
        elif self.ui_mode == "specimen" and not self.is_busy:
            out = self._render_specimen_mode()
        elif self.ui_mode == "collection" and not self.is_busy:
            out = self._render_collection_mode()
        elif self.ui_mode == "guide" and not self.is_busy:
            out = self._render_guide_mode()
        elif self.ui_mode == "system" and not self.is_busy:
            out = self._render_system_mode()
        else:
            out = self._render_viewfinder_mode(live_override=live_override)
        return self._apply_display_profile(out)

    # ------------------------------------------------------------------
    # Stacked Vertical `--dual-screen` Communicator Preview (900 x 920)
    # ------------------------------------------------------------------

    def render_frame_pil(
        self,
        live_override: Optional[Image.Image] = None,
        voice_phase: Optional[float] = None,
    ) -> Image.Image:
        dsi_img = self.render_dsi_surface_pil(live_override=live_override, voice_phase=voice_phase)
        if not self.dual_screen:
            return dsi_img

        studio = Image.new("RGB", (DUAL_W, DUAL_H), (20, 22, 25))
        draw = ImageDraw.Draw(studio)

        # Preserve 1:1 native DSI aspect ratio (e.g. 640x480 4:3) without horizontal stretching!
        if dsi_img.height == DSI_H and dsi_img.width <= DSI_W:
            dsi_paste = dsi_img
            disp_w = dsi_img.width
        else:
            dsi_paste = dsi_img.resize((DSI_W, DSI_H), Image.Resampling.LANCZOS)
            disp_w = DSI_W

        if disp_w < DSI_W:
            shell_x0 = max(14, (DUAL_W - (disp_w + 96)) // 2)
            shell_x1 = DUAL_W - 1 - shell_x0
            sharp_w, sharp_h = 520, 312
        else:
            shell_x0, shell_x1 = 14, DUAL_W - 15
            sharp_w, sharp_h = SHARP_SCALED_W, SHARP_SCALED_H

        bezel_x0, bezel_x1 = shell_x0 + 14, shell_x1 - 14
        draw.rounded_rectangle([shell_x0, 10, shell_x1, 868], radius=36, fill=COL_PUTTY_SHELL, outline=COL_PUTTY_EDGE, width=2)
        draw.rounded_rectangle([bezel_x0, 22, bezel_x1, 854], radius=26, fill=COL_BEZEL_CHARCOAL, outline=COL_BEZEL_RIM, width=2)

        for bx, by in ((bezel_x0 + 14, 834), (bezel_x1 - 14, 834)):
            draw.ellipse([bx - 6, by - 6, bx + 6, by + 6], fill=COL_BUMPER_DARK, outline=(26, 28, 32))

        main_disp_x, main_disp_y = (DUAL_W - disp_w) // 2, 36
        draw.rounded_rectangle([main_disp_x - 3, main_disp_y - 3, main_disp_x + disp_w + 2, main_disp_y + DSI_H + 2], radius=6, fill=(14, 16, 18))
        studio.paste(dsi_paste, (main_disp_x, main_disp_y))

        mem_disp_x = (DUAL_W - sharp_w) // 2
        mem_disp_y = 530 if disp_w < DSI_W else 524
        draw.rounded_rectangle(
            [mem_disp_x - 5, mem_disp_y - 5, mem_disp_x + sharp_w + 4, mem_disp_y + sharp_h + 4],
            radius=6,
            fill=(20, 22, 25),
            outline=(56, 60, 66),
            width=1,
        )
        sharp_rgb = self.sharp.to_rgb_image(textured=True)
        sharp_scaled = sharp_rgb.resize((sharp_w, sharp_h), Image.Resampling.LANCZOS)
        studio.paste(sharp_scaled, (mem_disp_x, mem_disp_y))

        hx0, hy0, hx1, hy1 = shell_x0 + 72, 868, shell_x1 - 71, 908
        draw.rounded_rectangle([shell_x0 + 24, hy0, hx0 + 10, hy1], radius=12, fill=COL_PUTTY_SHELL, outline=COL_PUTTY_EDGE, width=2)
        draw.rounded_rectangle([hx1 - 10, hy0, shell_x1 - 24, hy1], radius=12, fill=COL_PUTTY_SHELL, outline=COL_PUTTY_EDGE, width=2)
        draw.rounded_rectangle([hx0, hy0, hx1, hy1], radius=14, fill=COL_HINGE_ORANGE, outline=COL_HINGE_SHADE, width=2)
        draw.line([(hx0 + 16, hy0 + 8), (hx1 - 16, hy0 + 8)], fill=COL_HINGE_HILITE, width=3)
        seam_off = max(80, (hx1 - hx0) // 5)
        draw.line([(hx0 + seam_off, hy0 + 2), (hx0 + seam_off, hy1 - 2)], fill=COL_HINGE_SHADE, width=2)
        draw.line([(hx1 - seam_off, hy0 + 2), (hx1 - seam_off, hy1 - 2)], fill=COL_HINGE_SHADE, width=2)

        return studio

    def save_snapshot(self, out_path: str) -> str:
        frame = self.render_frame_pil()
        p = Path(out_path)
        p.parent.mkdir(parents=True, exist_ok=True)
        frame.save(p, "PNG")
        return str(p)

    # ------------------------------------------------------------------
    # Touch Hit-Box Dispatcher & Main Loop
    # ------------------------------------------------------------------

    def _dispatch_hitbox(self, action: str, payload: Any) -> None:
        now = time.monotonic()
        if action == "mode":
            target = str(payload)
            self._delete_confirm_until = 0.0
            self._clear_confirm_until = 0.0
            self.scan_unidentified = False
            self.unidentified_photo_pil = None
            if target == "collection":
                self.refresh_entries(sync_sharp=False)
            elif target == "system":
                self.telemetry.snapshot(self.controller, force=True)
            self.ui_mode = target
            self._sync_sharp_for_ui_mode()
        elif action == "trigger_scan":
            self.handle_input_event(InputEvent(InputAction.SCAN, "TOUCH_SCAN", now))
        elif action == "voice_cancel":
            self.handle_input_event(InputEvent(InputAction.BACK, "TOUCH_BACK", now))
        elif action == "cycle_zoom":
            cur_z = float(self.controller.camera.get_status().get("zoom_level", 1.0))
            if cur_z >= 2.0:
                while float(self.controller.camera.get_status().get("zoom_level", 1.0)) > 1.05:
                    self.controller.camera.step_zoom(-1)
            else:
                self.controller.camera.step_zoom(+1)
            self._sync_sharp_for_ui_mode()
        elif action == "listen":
            self._trigger_listen_mode()
        elif action == "specimen_submode":
            self.specimen_submode = str(payload)
        elif action == "step_entry":
            if self.all_entries:
                self.scan_unidentified = False
                self.current_index = (self.current_index + int(payload)) % len(self.all_entries)
                self.collection_cursor = self.current_index
                self.current_entry = self.all_entries[self.current_index]
                self._delete_confirm_until = 0.0
                self._cache_specimen_photo(self.current_entry.get("image_path", ""))
                self._sync_sharp_to_current_entry()
        elif action == "sharp_scroll":
            self.sharp.scroll_by(int(payload))
        elif action == "speak_entry":
            if self.current_entry:
                self._speak_if_unmuted(str(self.current_entry.get("voice_entry") or ""))
        elif action == "delete_entry":
            if now < self._delete_confirm_until:
                self._delete_current_entry()
            else:
                self._delete_confirm_until = now + 3.2
        elif action == "open_entry":
            idx = int(payload)
            if 0 <= idx < len(self.all_entries):
                self.scan_unidentified = False
                self._opened_from_collection = True
                self.current_index = idx
                self.collection_cursor = idx
                self.current_entry = self.all_entries[idx]
                self._cache_specimen_photo(self.current_entry.get("image_path", ""))
                self._sync_sharp_to_current_entry()
                self.specimen_submode = "sticker" if self.current_entry.get("cutout_path") else "photo"
                self.ui_mode = "specimen"
        elif action == "page_collection":
            per_page = self._collection_cols() * 2
            delta = int(payload) * per_page
            if self.all_entries:
                self.collection_cursor = min(max(0, self.collection_cursor + delta), len(self.all_entries) - 1)
                self._sync_sharp_for_ui_mode()
        elif action == "guide_filter":
            self.guide_filter_idx = int(payload)
            self.guide_index = 0
            self._sync_sharp_for_ui_mode()
        elif action == "guide_select":
            self.guide_index = int(payload)
            self._sync_sharp_for_ui_mode()
        elif action == "guide_step":
            items = self._filtered_guide_items()
            if items:
                self.guide_index = (self.guide_index + int(payload)) % len(items)
                self._sync_sharp_for_ui_mode()
        elif action == "guide_page":
            items = self._filtered_guide_items()
            if items:
                self.guide_index = min(max(0, self.guide_index + int(payload) * 5), len(items) - 1)
                self._sync_sharp_for_ui_mode()
        elif action == "set_brightness":
            self.display_profile_idx = int(payload) % len(DISPLAY_PROFILES)
        elif action == "toggle_mute":
            self.tts_muted = not self.tts_muted
            if not self.headless:
                try:
                    if self.tts_muted:
                        self._mute_flag_path.touch()
                    elif self._mute_flag_path.exists():
                        self._mute_flag_path.unlink()
                except OSError:
                    pass
        elif action == "refresh_stats":
            self.telemetry.snapshot(self.controller, force=True)
        elif action == "open_ask":
            self._open_ask_console(attach_current=bool(payload), open_keyboard=False)
        elif action == "ask_kb_toggle":
            self.ask_kb_open = bool(payload)
            self._sync_sharp_for_ask_console()
        elif action == "ask_clear_ctx":
            self.ask_context_species = None
            self._sync_sharp_for_ask_console()
        elif action == "ask_more_sparks":
            self.ask_spark_offset = (self.ask_spark_offset + 3) % len(GENERAL_CURIOSITY_SPARKS)
        elif action == "ask_random":
            self._submit_random_curiosity_question()
        elif action == "ask_voice":
            self._trigger_voice_ask_into_console()
        elif action == "ask_submit_text":
            self._submit_ask_question(str(payload or ""))
        elif action == "ask_hist_step":
            if self.qa_history:
                self.qa_history_idx = (self.qa_history_idx + int(payload)) % len(self.qa_history)
                self._sync_sharp_to_qa_turn(self.qa_history[self.qa_history_idx])
        elif action == "ask_speak_current":
            if self.qa_history and 0 <= self.qa_history_idx < len(self.qa_history):
                self._speak_if_unmuted(self.qa_history[self.qa_history_idx].get("answer", ""))
        elif action == "ask_key":
            k = str(payload or "")
            if k == "123":
                self.ask_kb_symbols = True
            elif k == "ABC":
                self.ask_kb_symbols = False
            elif k == "BKSP":
                self.ask_input_text = self.ask_input_text[:-1]
                self._sync_sharp_for_ask_console()
            elif k == "CLEAR":
                self.ask_input_text = ""
                self._sync_sharp_for_ask_console()
            elif k == "SPACE":
                if self.ask_input_text and not self.ask_input_text.endswith(" ") and len(self.ask_input_text) < 120:
                    self.ask_input_text += " "
                    self._sync_sharp_for_ask_console()
            elif k == "ENTER":
                if self.ask_input_text.strip():
                    self._submit_ask_question(self.ask_input_text)
            elif len(k) == 1 and len(self.ask_input_text) < 120:
                ch = k if (not self.ask_input_text or self.ask_kb_symbols or k == "I") else k.lower()
                self.ask_input_text += ch
                self._sync_sharp_for_ask_console()
        elif action == "clear_journal":
            if now < self._clear_confirm_until:
                self.db.reset_db()
                self._clear_confirm_until = 0.0
                self.refresh_entries(sync_sharp=True)
                self.show_toast("Field journal cleared", 2.2)
            else:
                self._clear_confirm_until = now + 3.2

    def _handle_pointer_click(self, mx: int, my: int) -> None:
        now = time.monotonic()
        if now - getattr(self, "_last_touch_ts", 0.0) < 0.16:
            return
        self._last_touch_ts = now

        w, h = self.dsi_w, self.dsi_h
        if self.dual_screen:
            disp_w = w if (h == DSI_H and w <= DSI_W) else DSI_W
            rel_x = mx - ((DUAL_W - disp_w) // 2)
            rel_y = my - 36
            dx = int(round(rel_x * w / float(disp_w)))
            dy = int(round(rel_y * h / float(DSI_H)))
        else:
            sw, sh = self.screen.get_size() if self.screen is not None else (w, h)
            dx = int(round(mx * w / float(max(1, sw))))
            dy = int(round(my * h / float(max(1, sh))))

        if not (0 <= dx < w and 0 <= dy < h):
            return

        for (x0, y0, x1, y1), act_name, payload in reversed(self._hitboxes):
            if (x0 - 4) <= dx <= (x1 + 4) and (y0 - 4) <= dy <= (y1 + 4):
                self._dispatch_hitbox(act_name, payload)
                return

        if self.ui_mode == "viewfinder":
            self.handle_input_event(InputEvent(InputAction.SCAN, "TOUCH_SCAN", now))
        elif self.ui_mode == "specimen":
            if self.scan_unidentified:
                self._dispatch_hitbox("mode", "viewfinder")
            elif dx < 84 and 58 < dy < (h - 70):
                self.handle_input_event(InputEvent(InputAction.DPAD_LEFT, "TOUCH_PREV", now))
            elif dx > w - 84 and 58 < dy < (h - 70):
                self.handle_input_event(InputEvent(InputAction.DPAD_RIGHT, "TOUCH_NEXT", now))
            elif 58 < dy < (h - 70):
                self.specimen_submode = "sticker" if self.specimen_submode == "photo" else "photo"
        elif self.ui_mode in ("listening", "ask"):
            self.handle_input_event(InputEvent(InputAction.BACK, "TOUCH_BACK", now))

    def main_loop(self) -> None:
        if self.headless or self.pygame is None or self.screen is None:
            raise RuntimeError("Cannot run interactive main_loop in headless mode.")

        pg = self.pygame
        running = True
        while running:
            self._anim_tick += 1
            if self.shutter_flash_alpha > 0.0:
                self.shutter_flash_alpha = max(0.0, self.shutter_flash_alpha - 0.18)

            for event in pg.event.get():
                if event.type == pg.QUIT:
                    running = False
                elif event.type == pg.KEYDOWN:
                    key_name = pg.key.name(event.key).lower()
                    if self.ui_mode == "ask_console":
                        if key_name == "escape":
                            if self.ask_kb_open:
                                self.ask_kb_open = False
                                self._sync_sharp_for_ask_console()
                            else:
                                self.ui_mode = "viewfinder"
                                self._sync_sharp_for_ui_mode()
                        elif key_name in ("return", "kp_enter"):
                            if self.ask_input_text.strip():
                                self._submit_ask_question(self.ask_input_text)
                            else:
                                self.input.handle_key_down(key_name)
                        elif key_name == "backspace":
                            self.ask_input_text = self.ask_input_text[:-1]
                            self.ask_kb_open = True
                            self._sync_sharp_for_ask_console()
                        elif key_name in ("up", "down", "left", "right"):
                            self.input.handle_key_down(key_name)
                        else:
                            uni = getattr(event, "unicode", "") or ""
                            if uni and uni.isprintable() and len(self.ask_input_text) < 120:
                                self.ask_input_text += uni
                                self.ask_kb_open = True
                                self._sync_sharp_for_ask_console()
                    else:
                        if key_name == "q":
                            running = False
                        elif key_name == "1":
                            self._dispatch_hitbox("mode", "viewfinder")
                        elif key_name == "2":
                            self._dispatch_hitbox("mode", "collection")
                        elif key_name == "3":
                            self._open_ask_console(attach_current=False)
                        elif key_name == "4":
                            self._dispatch_hitbox("mode", "guide")
                        elif key_name == "5":
                            self._dispatch_hitbox("mode", "system")
                        else:
                            self.input.handle_key_down(key_name)
                elif event.type == pg.KEYUP:
                    key_name = pg.key.name(event.key).lower()
                    self.input.handle_key_up(key_name)
                elif event.type == pg.MOUSEBUTTONDOWN and event.button == 1:
                    mx, my = event.pos
                    if self.dsi_rotate_180:
                        sw, sh = self.screen.get_size()
                        mx, my = sw - 1 - mx, sh - 1 - my
                    self._handle_pointer_click(mx, my)
                elif hasattr(pg, "FINGERDOWN") and event.type == pg.FINGERDOWN:
                    sw, sh = self.screen.get_size()
                    fx = (1.0 - event.x) if self.dsi_rotate_180 else event.x
                    fy = (1.0 - event.y) if self.dsi_rotate_180 else event.y
                    self._handle_pointer_click(int(round(fx * sw)), int(round(fy * sh)))

            for ev in self.input.poll():
                self.handle_input_event(ev)

            frame_pil = self.render_frame_pil()
            if self.dsi_rotate_180:
                frame_pil = frame_pil.transpose(Image.Transpose.ROTATE_180)
            surf = pg.image.fromstring(frame_pil.tobytes(), frame_pil.size, "RGB")
            if self.screen.get_size() != frame_pil.size:
                surf = pg.transform.smoothscale(surf, self.screen.get_size())
            self.screen.blit(surf, (0, 0))
            pg.display.flip()
            self.clock.tick(30)

        self.close()

    def close(self) -> None:
        self.input.close()
        self.sharp.close()
        self.controller.camera.close()
        if self.pygame is not None:
            try:
                self.pygame.quit()
            except Exception:
                pass


def main() -> None:
    ap = argparse.ArgumentParser(description="GemmaDex Field OS UI")
    ap.add_argument("--dsi", action="store_true", help="Waveshare 3.5\" DSI fullscreen mode")
    ap.add_argument("--rotate-180", action="store_true", help="Flip DSI display and touch 180 degrees in software")
    ap.add_argument("--dual-screen", action="store_true", help="900x920 stacked dual-screen communicator preview")
    ap.add_argument("--render-out", default="", help="Render a single UI frame PNG headlessly and exit")
    args = ap.parse_args()

    headless = bool(args.render_out)
    rot_arg: Optional[bool] = True if args.rotate_180 else None
    gui = GemmadexGUI(
        dual_screen=args.dual_screen,
        headless=headless,
        dsi_fullscreen=args.dsi,
        dsi_rotate_180=rot_arg,
    )
    if args.render_out:
        saved = gui.save_snapshot(args.render_out)
        print(f"🖼️ Rendered GemmaDex UI frame -> {saved}")
        gui.close()
        return

    gui.main_loop()


if __name__ == "__main__":
    main()
