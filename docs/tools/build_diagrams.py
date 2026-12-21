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
"""Wiring, pinout and assembly diagrams for the GemmaDex hardware docs (Pillow, 2D).

Writes 11 PNGs relative to the repository root:

  docs/schematics/sharp_display_pinout.png       memory display (Sharp 2.7-inch) pads -> adapter traces -> Pi pins
  docs/schematics/ffc_adapter_map.png            the two 12-pin FFC-to-DIP adapters and the trace map
  docs/schematics/audio_pinout.png               #3885 speaker + INMP441 microphone
  docs/schematics/power_ground_distribution.png  every 5 V / 3.3 V / GND pin and the three WAGO blocks
  docs/schematics/gps_buttons_pinout.png         GPS breakout, 8 switches and the NeoPixel Jewel
  docs/schematics/power_harness.png              battery -> charger -> boost -> WAGOs -> Pi, plus tub layout
  docs/schematics/cable_map.png                  every ribbon and wire in the open clamshell, with lengths
  docs/assembly/diagrams/pi5_ribbons.png         Pi 5 ports, USB drive and the two MIPI ribbons
  docs/assembly/diagrams/switch_cradles.png      switch orientation in the 05j / 05i cradles
  docs/assembly/diagrams/lid_ribbon_layout.png   lid ribbon layout: loose ribbons and hinge lanes
  docs/assembly/diagrams/hinge_ribbon_routing.png click hinge, ribbon lay-in and snap-fit closure

Ribbon/wire lengths and the 2D routing geometry come from cable_data.load() (docs/tools/cable_data.py,
which reads the CAD cable-routing export docs/tools/cable_lengths.json), so the diagrams follow the CAD.
Pin assignments match docs/tools/project_data.json -> gpio_pins and the assembly manual.

Usage, from the repository root (needs Pillow: `pip install pillow`):
    python3 docs/tools/build_diagrams.py                 # all 11 diagrams
    python3 docs/tools/build_diagrams.py --only cable_map audio_pinout
    python3 docs/tools/build_diagrams.py --out-root /tmp/preview
"""
import argparse
import math
import os
import sys
from functools import lru_cache

from PIL import Image, ImageDraw, ImageFont

TOOLS_DIR = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = os.path.abspath(os.path.join(TOOLS_DIR, "..", ".."))
sys.path.insert(0, TOOLS_DIR)
import cable_data  # noqa: E402
import cradle_outline as CO  # noqa: E402

CAB = cable_data.load()
RIB = {r["id"]: r for r in CAB["ribbons"]}
WIR = {w["id"]: w for w in CAB["wires"]}
RT = CAB["routing"]          # lane sides, Pi ports and DSI overlay derived from the CAD export
GEO = CAB["geometry"]
GP = CAB.get("base_gnd_pin", 34)   # Pi GND pin used by bottom-adapter Trace 2

SCHEMATICS = os.path.join("docs", "schematics")
ASSEMBLY = os.path.join("docs", "assembly", "diagrams")
OUT_ROOT = REPO_ROOT


def wmm(wid, default):
    return WIR[wid]["mm"] if wid in WIR else default


SH = wmm("sharp", 80)          # memory display -> top adapter
MIC = wmm("mic", 110)          # INMP441 -> top adapter
BC = wmm("baseconv", 155)      # bottom adapter -> Pi header
DP = wmm("dpad", 140)          # D-pad signals + button-WAGO lead to pin 14
AB = wmm("action", 145)          # action-button signals
GPS = wmm("gps", 115)
JW = wmm("jewel", 120)
SPK = wmm("spk", 95)
CHG = wmm("chg", 105)          # #4755 GND -> GND WAGO lever 1
VOUT = wmm("boostin_pos", 100)  # Pololu VOUT -> +5V WAGO lever 1
GIN = wmm("boostin_neg", 70)   # Pololu GND -> GND WAGO lever 2
V5 = wmm("boostout_5v", 185)   # +5V WAGO lever 2 -> pins 2 and 4
G5 = wmm("boostout_gnd", 195)  # GND WAGO lever 3 -> pins 6 and 9
SW = wmm("switch", 135)        # slide switch -> Pololu EN / GND WAGO
BATT_VIN = wmm("vin", 140)     # #4755 BATT+ -> Pololu VIN, direct (no WAGO on the battery side)
BTN_GND = 120                  # each switch GND lead into the button WAGO (assembly manual, switch step)


def inch(mm):
    return f"{mm / 25.4:.1f}"


# ---------------------------------------------------------------------------
# fonts + text helpers
# ---------------------------------------------------------------------------
_FONTS = {
    "regular": ["/System/Library/Fonts/Supplemental/Arial.ttf", "/Library/Fonts/Arial.ttf",
                "C:/Windows/Fonts/arial.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
                "/usr/share/fonts/TTF/DejaVuSans.ttf"],
    "bold": ["/System/Library/Fonts/Supplemental/Arial Bold.ttf", "/Library/Fonts/Arial Bold.ttf",
             "C:/Windows/Fonts/arialbd.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
             "/usr/share/fonts/TTF/DejaVuSans-Bold.ttf"],
    "mono": ["/System/Library/Fonts/Menlo.ttc", "C:/Windows/Fonts/consola.ttf",
             "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf", "/usr/share/fonts/TTF/DejaVuSansMono.ttf"],
    "mono_bold": ["/System/Library/Fonts/Menlo.ttc", "C:/Windows/Fonts/consolab.ttf",
                  "/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf", "/usr/share/fonts/TTF/DejaVuSansMono-Bold.ttf"],
}


@lru_cache(maxsize=None)
def font_path(kind):
    for p in _FONTS[kind]:
        if os.path.exists(p):
            return p
    return None


@lru_cache(maxsize=None)
def font(size, bold=False, mono=False):
    kind = ("mono_bold" if bold else "mono") if mono else ("bold" if bold else "regular")
    p = font_path(kind)
    if p is None:
        return ImageFont.load_default(size)
    idx = 1 if (p.endswith("Menlo.ttc") and bold) else 0
    return ImageFont.truetype(p, size, index=idx)


def wrap(d, text, fnt, max_w):
    """Word-wraps every paragraph of `text` to max_w px. Lines starting with '- ' or 'N. ' get a hanging indent."""
    out = []
    for para in text.split("\n"):
        if not para.strip():
            out.append("")
            continue
        hang = ""
        if para.startswith("- ") or para.startswith("• "):
            hang = "   "
        elif len(para) > 2 and para[0].isdigit() and para[1:3] == ". ":
            hang = "    "
        words = para.split(" ")
        line = ""
        for w in words:
            cand = (line + " " + w) if line else w
            if d.textlength(cand, font=fnt) <= max_w or not line:
                line = cand
            else:
                out.append(line)
                line = hang + w
        out.append(line)
    return "\n".join(out)


def block(d, xy, text, fnt, fill, max_w, spacing=7, align="left"):
    """Wrapped multiline text; returns the pixel height used."""
    t = wrap(d, text, fnt, max_w)
    d.multiline_text(xy, t, font=fnt, fill=fill, spacing=spacing, align=align)
    b = d.multiline_textbbox(xy, t, font=fnt, spacing=spacing)
    return b[3] - xy[1]


def text_w(txt, f):
    b = f.getbbox(txt)
    return b[2] - b[0]


def ink_on(col):
    """Black or white text, whichever reads better on `col`."""
    c = col.lstrip("#")
    r, g, b = int(c[0:2], 16), int(c[2:4], 16), int(c[4:6], 16)
    return "#111111" if (0.299 * r + 0.587 * g + 0.114 * b) > 150 else "#FFFFFF"


def save(img, rel_dir, name):
    path = os.path.join(OUT_ROOT, rel_dir, name)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    img.save(path, format="PNG", optimize=True)  # no pnginfo -> no text metadata chunks
    print("wrote", os.path.relpath(path, OUT_ROOT))


# ---------------------------------------------------------------------------
# palette + shared drawing
# ---------------------------------------------------------------------------
BG = "#FAF9F5"
CARD = "#FFFFFF"
INK = "#16181D"
MUTED = "#555B66"
LINE = "#D8D6CE"
ORANGE = "#D94E28"
ORANGE_BG = "#FFF2EC"
GREEN = "#0E7A4B"
GREEN_BG = "#EAFBF2"
BLUE = "#1D5BD6"
BLUE_BG = "#EEF4FF"
AMBER = "#B86B00"
AMBER_BG = "#FFF8E5"
RED = "#C4281C"
RED_BG = "#FEF0EE"
PURPLE = "#7C3AED"
PURPLE_BG = "#F3E8FF"
GREY_BG = "#EEF0F3"
PCB_GREEN = "#1C5E3A"
PCB_DARK = "#144229"
PCB_BLUE = "#173F7A"
PCB_BLACK = "#1D212A"
GOLD = "#E2B23B"
TERRA = "#BA5B3C"
ESPRESSO = "#533528"
DSI_COL = "#E8892B"
CSI_COL = "#B4381F"
FFC_COL = "#2563EB"
MIC_COL = "#16A34A"
WIRE_COL = "#7C3AED"
PWR_COL = "#DC2626"

# signal colours (match the assembly manual's wire colours)
C33 = "#F97316"     # 3.3 V
C5V = "#DC2626"     # 5 V
CGND = "#374151"    # GND
CCLK = "#3B82F6"
CDI = "#CA8A04"
CCS = "#10B981"
CSCK = "#7C3AED"
CWS = "#06B6D4"
CSD = "#EC4899"


def new_canvas(category, title, subtitle, w=2200, h=1360):
    img = Image.new("RGB", (w, h), BG)
    d = ImageDraw.Draw(img)
    d.rectangle([0, 0, w, 128], fill="#181A20")
    bf = font(24, True)
    bw = max(150, int(text_w(category, bf)) + 48)
    d.rounded_rectangle([36, 32, 36 + bw, 96], radius=14, fill=ORANGE)
    d.text((36 + bw / 2, 64), category, font=bf, fill="#FFFFFF", anchor="mm")
    tx = 36 + bw + 26
    d.text((tx, 46), title, font=font(33, True), fill="#FFFFFF", anchor="lm")
    d.text((tx, 92), subtitle, font=font(20), fill="#CBD5E1", anchor="lm")
    return img, d


def card(d, box, title=None, tsize=23, tcol=INK):
    d.rounded_rectangle(box, radius=24, fill=CARD, outline=LINE, width=3)
    if title:
        d.text((box[0] + 34, box[1] + 42), title, font=font(tsize, True), fill=tcol, anchor="lm")


def note_box(d, box, head, body, bg, fg, hsize=20, bsize=17, spacing=8, mono=None, pad=24):
    """Rounded box with a coloured heading, auto-wrapped body text and optional monospace lines.
    box = [x0, y0, x1, y1]; y1 = None sizes the box to its content. Returns the box's bottom y."""
    x0, y0, x1, y1 = box
    tw = x1 - x0 - 48
    body_t = wrap(d, body, font(bsize), tw) if body else ""
    bh = d.multiline_textbbox((0, 0), body_t, font=font(bsize), spacing=spacing)[3] if body_t else 0
    mono_t = "\n".join(mono or [])
    mh = d.multiline_textbbox((0, 0), mono_t, font=font(bsize - 1, mono=True), spacing=spacing)[3] + 12 if mono_t else 0
    if y1 is None:
        y1 = y0 + 62 + bh + mh + pad
    d.rounded_rectangle([x0, y0, x1, y1], radius=18, fill=bg, outline=fg, width=3)
    d.text((x0 + 24, y0 + 32), head, font=font(hsize, True), fill=fg, anchor="lm")
    if body_t:
        d.multiline_text((x0 + 24, y0 + 60), body_t, font=font(bsize), fill=INK, spacing=spacing)
    if mono_t:
        d.multiline_text((x0 + 24, y0 + 60 + bh + 12), mono_t, font=font(bsize - 1, mono=True), fill="#0F172A", spacing=spacing)
    return y1


def arrow(d, p0, p1, col, w=5, head=18):
    d.line([p0, p1], fill=col, width=w)
    ang = math.atan2(p1[1] - p0[1], p1[0] - p0[0])
    a1 = (p1[0] - head * math.cos(ang - 0.45), p1[1] - head * math.sin(ang - 0.45))
    a2 = (p1[0] - head * math.cos(ang + 0.45), p1[1] - head * math.sin(ang + 0.45))
    d.polygon([p1, a1, a2], fill=col)


def dashed_line(d, p0, p1, col, w=3, dash=14, gap=9):
    x0, y0 = p0
    x1, y1 = p1
    L = math.hypot(x1 - x0, y1 - y0)
    if L == 0:
        return
    ux, uy = (x1 - x0) / L, (y1 - y0) / L
    t = 0.0
    while t < L:
        t2 = min(t + dash, L)
        d.line([(x0 + ux * t, y0 + uy * t), (x0 + ux * t2, y0 + uy * t2)], fill=col, width=w)
        t = t2 + gap


def dashed_rect(d, box, col, w=2, dash=12, gap=8):
    x0, y0, x1, y1 = box
    for a, b in [((x0, y0), (x1, y0)), ((x1, y0), (x1, y1)), ((x1, y1), (x0, y1)), ((x0, y1), (x0, y0))]:
        dashed_line(d, a, b, col, w, dash, gap)


def ribbon(d, pts, width, col, edge="#1F2937"):
    """Flat ribbon as a thick polyline with a thin conductor stripe."""
    if len(pts) < 2:
        return
    d.line(pts, fill=edge, width=int(width + 4), joint="curve")
    d.line(pts, fill=col, width=int(width), joint="curve")
    d.line(pts, fill="#FFFFFF", width=1)


def badge_circle(d, xy, txt, col, r=19, tcol="#FFFFFF", fs=18):
    x, y = xy
    d.ellipse([x - r, y - r, x + r, y + r], fill=col, outline="#FFFFFF", width=3)
    d.text((x, y), txt, font=font(fs, True), fill=tcol, anchor="mm")


def pill(d, xy, txt, col, fs=16, pad=10, anchor="l"):
    """Coloured label pill; anchor 'l' = xy is the left-middle, 'm' = centre."""
    f = font(fs, True)
    tw = text_w(txt, f)
    x, y = xy
    x0 = x - (tw / 2 + pad) if anchor == "m" else x
    d.rounded_rectangle([x0, y - fs * 0.85, x0 + tw + 2 * pad, y + fs * 0.85], radius=8, fill=col)
    d.text((x0 + pad, y), txt, font=f, fill=ink_on(col), anchor="lm")
    return x0 + tw + 2 * pad


def draw_wago(d, x, y, title, levers, col, w=470, lever_h=46):
    """A WAGO lever block drawn as a labelled box: one orange lever row per position."""
    h = 58 + len(levers) * (lever_h + 10)
    d.rounded_rectangle([x, y, x + w, y + h], radius=14, fill="#F5F5F4", outline=col, width=4)
    d.text((x + 18, y + 28), title, font=font(18, True), fill=col, anchor="lm")
    for i, lab in enumerate(levers):
        yy = y + 52 + i * (lever_h + 10)
        d.rounded_rectangle([x + 14, yy, x + 70, yy + lever_h], radius=8, fill="#F97316", outline="#9A3412", width=2)
        d.text((x + 42, yy + lever_h / 2), f"L{i + 1}", font=font(15, True), fill="#FFFFFF", anchor="mm")
        t = wrap(d, lab, font(15), w - 96)
        th = d.multiline_textbbox((0, 0), t, font=font(15), spacing=3)[3]
        d.multiline_text((x + 82, yy + (lever_h - th) / 2 - 1), t, font=font(15), fill=INK, spacing=3)
    return h


def draw_pi5_board(d, x0, y0, bw=740, bh=445, highlight_pins=None, dim_pins=None,
                   show_ribbon_stubs=False, show_usb_drive=False):
    """Top-down Raspberry Pi 5 (GPIO edge up) with a numbered 40-pin header."""
    highlight_pins = highlight_pins or {}
    dim_pins = dim_pins or set()
    d.rounded_rectangle([x0, y0, x0 + bw, y0 + bh], radius=24, fill=PCB_GREEN, outline=PCB_DARK, width=5)
    for mx, my in [(x0 + 36, y0 + 36), (x0 + 36, y0 + bh - 36), (x0 + bw - 205, y0 + 36), (x0 + bw - 205, y0 + bh - 36)]:
        d.ellipse([mx - 15, my - 15, mx + 15, my + 15], fill=GOLD, outline=PCB_DARK, width=2)
        d.ellipse([mx - 7, my - 7, mx + 7, my + 7], fill=BG)
    d.rounded_rectangle([x0 - 16, y0 + bh // 2 - 52, x0 + 24, y0 + bh // 2 + 52], radius=6, fill="#4A4F57", outline="#222", width=3)
    d.multiline_text((x0 - 22, y0 + bh // 2 - 20), "microSD\n(under)", font=font(16, True), fill=INK, align="right", anchor="ra")
    usbc_x = x0 + 76
    d.rounded_rectangle([usbc_x, y0 + bh - 20, usbc_x + 106, y0 + bh + 18], radius=8, fill="#6E7683", outline="#222", width=3)
    d.text((usbc_x + 53, y0 + bh - 1), "USB-C", font=font(13, True), fill="#FFFFFF", anchor="mm")
    for hx, lbl in [(x0 + 220, "HDMI 0"), (x0 + 320, "HDMI 1")]:
        d.rounded_rectangle([hx, y0 + bh - 16, hx + 66, y0 + bh + 12], radius=5, fill="#9BA2AE", outline="#222", width=2)
        d.text((hx + 33, y0 + bh - 28), lbl, font=font(13, True), fill="#D8E8DF", anchor="mm")
    # Pi 5 top-side layout from the official mechanical drawing; North = GPIO edge.
    sy = bh / 56.0
    sx = bw / 85.0

    def _ny(rel_south_mm):
        return y0 + (56.0 - rel_south_mm) * sy
    for ys0, ys1, col, lbl, tcol in [
        (47.00 - 6.65, 47.00 + 6.65, "#2E3238", "USB 2.0", "#FFF"),
        (29.10 - 6.65, 29.10 + 6.65, "#1967D2", "USB 3.0\n(blue)", "#FFF"),
        (2.20, 18.20, "#9BA2AE", "Ethernet", "#111"),
    ]:
        py0, py1 = _ny(ys1), _ny(ys0)
        d.rounded_rectangle([x0 + bw - int(17 * sx), py0, x0 + bw + int(3 * sx), py1], radius=6, fill=col, outline="#181A20", width=3)
        d.text((x0 + bw - int(7 * sx), (py0 + py1) / 2), lbl, font=font(14, True), fill=tcol, anchor="mm", align="center")
    if show_usb_drive:
        # Samsung FIT Plus (23.6 x 18.8 x 7.3 mm); worst case it seats 10.8 mm -> body ends 12.8 mm past the port face
        fy0, fy1 = _ny(29.10 + 9.4), _ny(29.10 - 9.4)
        fx0, fx1 = x0 + bw + int(3 * sx), x0 + bw + int((3 + 12.8) * sx)
        d.rounded_rectangle([fx0, fy0, fx1, fy1], radius=9, fill="#2A303B", outline="#38BDF8", width=3)
        d.text(((fx0 + fx1) / 2, (fy0 + fy1) / 2), "USB\ndrive", font=font(13, True), fill="#F8FAFC", anchor="mm", align="center")
        d.multiline_text((fx1 + 10, (fy0 + fy1) / 2), "Samsung FIT Plus\nlower blue port,\nstays inside\nthe tub", font=font(14, True), fill=BLUE, anchor="lm")
    d.rounded_rectangle([x0 + 165, y0 + 135, x0 + 395, y0 + 330], radius=18, fill="#CFD5DF", outline="#5B626E", width=4)
    d.ellipse([x0 + 215, y0 + 170, x0 + 345, y0 + 300], fill="#252930", outline="#111", width=3)
    d.text((x0 + 280, y0 + 235), "Active\nCooler", font=font(18, True), fill="#FFF", anchor="mm", align="center")
    fan_x, fan_y = x0 + bw - 200, y0 + 112
    d.rounded_rectangle([fan_x, fan_y, fan_x + 32, fan_y + 22], radius=4, fill="#F5EFE0", outline="#222", width=2)
    d.line([x0 + 340, y0 + 205, fan_x + 16, fan_y + 11], fill="#E04F3E", width=4)
    d.text((fan_x + 16, fan_y - 12), "Fan", font=font(13, True), fill="#FFF", anchor="mm")
    my0, my1 = int(_ny(16.2)), int(_ny(0.6))
    ports = {}
    for cxm, clbl, lx, anc in [(47.3, "CAM/DISP 1", -8, "rm"), (53.5, "CAM/DISP 0", 34, "lm")]:
        cx = x0 + int(cxm * sx)
        d.rounded_rectangle([cx, my0, cx + 26, my1], radius=5, fill="#F2EDE2", outline="#111", width=3)
        d.rectangle([cx + 16, my0 + 6, cx + 23, my1 - 6], fill=GOLD)
        d.rectangle([cx + 3, my0 + 6, cx + 9, my1 - 6], fill="#23262B")
        d.text((cx + lx, my0 + 34), clbl, font=font(13, True), fill="#FFF", anchor=anc)
        ports[clbl] = (cx + 13, my1)
    gx0, gy0 = x0 + 78, y0 + 20
    pitch = 27
    d.rounded_rectangle([gx0 - 12, gy0 - 10, gx0 + 20 * pitch + 4, gy0 + 66], radius=8, fill="#1D2024", outline="#000", width=3)
    for col_i in range(20):
        px = gx0 + col_i * pitch + 8
        for py, pnum in [(gy0 + 14, (col_i + 1) * 2), (gy0 + 44, col_i * 2 + 1)]:
            if pnum in highlight_pins:
                pcol = highlight_pins[pnum]
                r = 11
                if pnum == 1:
                    d.rectangle([px - r, py - r, px + r, py + r], fill=pcol, outline="#FFF", width=3)
                else:
                    d.ellipse([px - r, py - r, px + r, py + r], fill=pcol, outline="#FFF", width=3)
                d.text((px, py), str(pnum), font=font(12, True), fill=ink_on(pcol), anchor="mm")
            elif pnum in dim_pins:
                d.ellipse([px - 7, py - 7, px + 7, py + 7], fill="#5E6673", outline="#9AA3B2", width=1)
            elif pnum == 1:
                d.rectangle([px - 6, py - 6, px + 6, py + 6], fill=GOLD, outline="#111", width=1)
            else:
                d.ellipse([px - 5, py - 5, px + 5, py + 5], fill=GOLD, outline="#111", width=1)
    d.text((gx0 + 4, gy0 + 74), "Pin 1 (square pad)", font=font(15, True), fill="#FFE082", anchor="la")
    d.text((gx0 + 20 * pitch + 4, gy0 - 24), "Pin 40", font=font(15, True), fill=ORANGE, anchor="rb")
    d.text((gx0 + 9 * pitch, gy0 - 24), "Outer row: even pins 2–40  ·  inner row: odd pins 1–39", font=font(15, True), fill=INK, anchor="mb")
    return ports


def pin_table(d, x0, y0, x1, rows, row_h=102, badge_w=170, title_fs=17, desc_fs=15):
    """Rows of (badge, main text, sub text, colour) with a coloured badge on the left."""
    ry = y0
    for badge, main, sub, col in rows:
        d.rounded_rectangle([x0, ry, x1, ry + row_h - 12], radius=14, fill=BG, outline=col, width=3)
        d.rounded_rectangle([x0 + 14, ry + 12, x0 + 14 + badge_w, ry + 48], radius=8, fill=col)
        d.text((x0 + 14 + badge_w / 2, ry + 30), badge, font=font(16, True), fill=ink_on(col), anchor="mm")
        d.text((x0 + badge_w + 30, ry + 30), main, font=font(title_fs, True), fill=INK, anchor="lm")
        if sub:
            d.text((x0 + 18, ry + 70), sub, font=font(desc_fs), fill=MUTED, anchor="lm")
        ry += row_h
    return ry


# ---------------------------------------------------------------------------
# docs/schematics/sharp_display_pinout.png
# ---------------------------------------------------------------------------
def make_sharp_display_pinout():
    img, d = new_canvas("PINOUT", "Memory display (Adafruit #4694, Sharp 2.7-inch) · 9-pad pinout",
                        "Wire 5 pads (1, 3, 4, 5, 6) to Top adapter Traces 1–5. The bottom adapter carries them to the Pi 5 header.")
    card(d, [40, 156, 1330, 1316], f"1. Pi 5 header pins used: 1, 15, 19, 23 and GND pin {GP}")
    draw_pi5_board(d, 155, 248, highlight_pins={1: C33, 15: CCS, 19: CDI, GP: CGND, 23: CCLK})
    sx0, sy0, sw, sh = 96, 825, 1140, 445
    d.rounded_rectangle([sx0, sy0, sx0 + sw, sy0 + sh], radius=22, fill=PCB_BLUE, outline="#0F2952", width=5)
    for mx, my in [(sx0 + 34, sy0 + 34), (sx0 + sw - 34, sy0 + 34), (sx0 + 34, sy0 + sh - 34), (sx0 + sw - 34, sy0 + sh - 34)]:
        d.ellipse([mx - 14, my - 14, mx + 14, my + 14], fill=GOLD, outline="#0F2952", width=2)
        d.ellipse([mx - 7, my - 7, mx + 7, my + 7], fill=CARD)
    d.rounded_rectangle([sx0 + 68, sy0 + 132, sx0 + sw - 68, sy0 + sh - 34], radius=10, fill="#D5DDD3", outline="#64748B", width=3)
    d.multiline_text((sx0 + sw // 2, sy0 + 272),
                     "Adafruit #4694 · Sharp LS027B7DH01 memory display (400 × 240)\n"
                     f"Skip the pin header: 5 wires × {SH} mm ({inch(SH)} in) to the top adapter",
                     font=font(21, True), fill="#111827", align="center", anchor="mm", spacing=10)
    pads = [("1", "VIN", "Trace 1", "Pin 1", C33), ("2", "3Vo", "", "", None), ("3", "GND", "Trace 2", f"Pin {GP}", CGND),
            ("4", "CLK", "Trace 3", "Pin 23", CCLK), ("5", "DI", "Trace 4", "Pin 19", CDI), ("6", "CS", "Trace 5", "Pin 15", CCS),
            ("7", "EXTMD", "", "", None), ("8", "DISP", "", "", None), ("9", "EXTIN", "", "", None)]
    for i, (pidx, pname, trace, pin, col) in enumerate(pads):
        px = sx0 + 112 + i * 114
        py = sy0 + 58
        if col:
            d.line([(px, py - 18), (px, sy0 - 24)], fill=col, width=6)
            d.rounded_rectangle([px - 52, sy0 - 84, px + 52, sy0 - 22], radius=9, fill=col)
            d.text((px, sy0 - 66), trace, font=font(15, True), fill=ink_on(col), anchor="mm")
            d.text((px, sy0 - 41), pin, font=font(14, True), fill=ink_on(col), anchor="mm")
            if pidx == "1":
                d.rectangle([px - 18, py - 18, px + 18, py + 18], fill=col, outline="#FFF", width=3)
            else:
                d.ellipse([px - 18, py - 18, px + 18, py + 18], fill=col, outline="#FFF", width=3)
            d.text((px, py), pidx, font=font(15, True), fill=ink_on(col), anchor="mm")
            d.text((px, py + 36), pname, font=font(18, True), fill="#FFFFFF", anchor="mm")
        else:
            d.ellipse([px - 15, py - 15, px + 15, py + 15], fill="#334155", outline="#94A3B8", width=2)
            d.text((px, py), pidx, font=font(13, True), fill="#CBD5E1", anchor="mm")
            d.text((px, py + 34), pname, font=font(15, True), fill="#94A3B8", anchor="mm")
            d.text((px, py + 56), "open", font=font(13, True), fill="#94A3B8", anchor="mm")

    card(d, [1364, 156, 2160, 1316], "2. Pad → adapter trace → Pi 5 pin")
    lengths = f"{SH} mm lid wire · {BC} mm base wire"
    rows = [
        ("Pad 1 · VIN", "Trace 1 → Pi pin 1 (3.3 V)", f"{lengths} · shared with mic VDD", C33),
        ("Pad 2 · 3Vo", "Leave open (regulator output)", "Nothing connects to pad 2", "#64748B"),
        ("Pad 3 · GND", f"Trace 2 → Pi pin {GP} (GND)", f"{lengths} · shared with mic GND", CGND),
        ("Pad 4 · CLK", "Trace 3 → Pi pin 23 (GPIO 11)", f"{lengths} · SPI0 SCLK", CCLK),
        ("Pad 5 · DI", "Trace 4 → Pi pin 19 (GPIO 10)", f"{lengths} · SPI0 MOSI", CDI),
        ("Pad 6 · CS", "Trace 5 → Pi pin 15 (GPIO 22)", f"{lengths} · chip select, active high", CCS),
        ("Pads 7–9", "EXTMD · DISP · EXTIN: leave open", "The three right-hand pads stay unconnected", "#64748B"),
    ]
    pin_table(d, 1396, 240, 2128, rows, row_h=112, badge_w=164)
    note_box(d, [1396, 1036, 2128, 1290], "Wiring notes",
             "- Skip the 0.1-inch header so the display sits flat on the bezel.\n"
             "- Count traces from the ● dot on each adapter, not the silkscreen (see ffc_adapter_map.png).\n"
             "- Traces 6–8 carry the microphone; Traces 9–12 stay open.\n"
             "- The 250 mm FFC clicks into ZIF latches: nothing is soldered to the ribbon.",
             AMBER_BG, AMBER, bsize=18, spacing=11)
    save(img, SCHEMATICS, "sharp_display_pinout.png")


# ---------------------------------------------------------------------------
# docs/schematics/ffc_adapter_map.png
# ---------------------------------------------------------------------------
TRACE_COLS = [C33, CGND, CCLK, CDI, CCS, CSCK, CWS, CSD, "#94A3B8", "#94A3B8", "#94A3B8", "#94A3B8"]


def _adapter(d, y, title, zif_top):
    d.rounded_rectangle([118, y, 872, y + 168], radius=18, fill="#EFECE4", outline="#9A9486", width=3)
    d.rounded_rectangle([156, y + 22, 834, y + 156], radius=12, fill=PCB_GREEN, outline=PCB_DARK, width=4)
    ty = y + 138 if not zif_top else y + 48
    d.multiline_text((174, ty), title, font=font(15, True), fill="#FFFFFF", anchor="lm", spacing=3)
    d.text((818, ty), "count from ●", font=font(15, True), fill="#FDE047", anchor="rm")
    hy = y + 64 if not zif_top else y + 128
    for idx in range(12):
        hx = 196 + idx * 54
        d.ellipse([hx - 12, hy - 12, hx + 12, hy + 12], fill=TRACE_COLS[idx], outline=GOLD, width=2)
        d.text((hx, hy), str(idx + 1), font=font(12, True), fill=ink_on(TRACE_COLS[idx]), anchor="mm")
    d.text((196, hy + (24 if not zif_top else -26)), "●", font=font(16, True), fill="#FDE047", anchor="mm")
    zy = y + 120 if not zif_top else y + 30
    d.rounded_rectangle([355, zy, 635, zy + 36], radius=5, fill="#F8FAFC", outline="#111827", width=3)
    d.text((495, zy + 18), "0.5 mm ZIF latch", font=font(13, True), fill="#111827", anchor="mm")
    return hy


def make_ffc_adapter_map():
    img, d = new_canvas("WIRING", "12-pin FFC adapters · top (lid) ↔ bottom (base) trace map",
                        "Two MTCELL 12-pin 0.5 mm FFC-to-DIP adapters joined by a 250 mm FFC. Each wire gets its own 2.54 mm hole; nothing is soldered to the ribbon.")
    card(d, [40, 156, 950, 1316], "1. Lid adapter ↔ 250 mm FFC ↔ base adapter", tsize=22)
    d.rounded_rectangle([66, 226, 478, 382], radius=16, fill="#0F2952", outline=BLUE, width=4)
    d.text((272, 254), f"Memory display · 5 × {SH} mm", font=font(18, True), fill="#93C5FD", anchor="mm")
    d.multiline_text((86, 280), "VIN → Trace 1 · GND → Trace 2\nCLK · DI · CS → Traces 3 · 4 · 5", font=font(16), fill="#FFFFFF", spacing=8)
    d.rounded_rectangle([500, 226, 924, 382], radius=16, fill="#064E3B", outline=GREEN, width=4)
    d.text((712, 254), f"INMP441 mic · 5 × {MIC} mm", font=font(18, True), fill="#6EE7B7", anchor="mm")
    d.multiline_text((518, 280), "VDD → Trace 1 · GND → Trace 2\n(L/R bridged to GND on the mic)\nSCK · WS · SD → Traces 6 · 7 · 8",
                     font=font(16), fill="#FFFFFF", spacing=6)
    ly = 412
    # wires from the two source boxes into the top adapter holes (drawn first, under the board)
    hy = ly + 64
    for idx in range(8):
        hx = 196 + idx * 54
        if idx < 5:
            d.line([(150 + idx * 70, 382), (hx, ly)], fill=TRACE_COLS[idx], width=3)
        if idx in (0, 1, 5, 6, 7):
            k = [0, 1, 5, 6, 7].index(idx)
            d.line([(560 + k * 70, 382), (hx, ly)], fill=TRACE_COLS[idx], width=3)
    _adapter(d, ly, "Top (lid)\nadapter", zif_top=False)
    for idx in range(8):   # wire ends land on their holes
        hx = 196 + idx * 54
        d.line([(hx, ly), (hx, hy - 12)], fill=TRACE_COLS[idx], width=3)
    # 250 mm FFC
    d.rectangle([425, ly + 156, 565, 846], fill="#E0F2FE", outline=BLUE, width=3)
    for lx in range(435, 560, 11):
        d.line([(lx, ly + 158), (lx, 844)], fill="#93C5FD", width=1)
    d.rounded_rectangle([130, 640, 860, 772], radius=16, fill=ORANGE_BG, outline=ORANGE, width=3)
    d.text((495, 670), f"{RIB['ffc']['stock_mm']} × 6.5 mm 12-pin 0.5 mm B-type FFC", font=font(19, True), fill=ORANGE, anchor="mm")
    d.multiline_text((495, 722), "Clicks into both ZIF latches, contacts toward the PCB.\n"
                     "Lays flat in the open hinge trough (see hinge_ribbon_routing.png).",
                     font=font(16), fill=INK, align="center", anchor="mm", spacing=6)
    by = 846
    _adapter(d, by, "Bottom (base)\nadapter", zif_top=True)
    d.rounded_rectangle([68, 1034, 922, 1146], radius=16, fill=PCB_DARK, outline=PCB_GREEN, width=3)
    d.text((495, 1062), f"Pi 5 header · 8 wires × {BC} mm ({inch(BC)} in), one socket per pin", font=font(19, True), fill="#FDE047", anchor="mm")
    d.multiline_text((495, 1108), f"Trace 1 → pin 1 · Trace 2 → pin {GP} · Traces 3, 4, 5 → pins 23, 19, 15\n"
                     "Traces 6, 7, 8 → pins 12, 35, 38 · Traces 9–12 open",
                     font=font(16, True), fill="#FFFFFF", align="center", anchor="mm", spacing=6)
    note_box(d, [68, 1160, 922, 1296], "Find Trace 1 with a meter before soldering",
             "Latch the FFC into both adapters. Beep an end hole on the top adapter to find its twin on the bottom "
             "adapter and mark both with a ● dot. Count Traces 1–12 from the dot on each board.",
             AMBER_BG, AMBER, hsize=17, bsize=15, spacing=5)

    card(d, [980, 156, 2160, 1316], "2. Trace map (same trace number on both adapters)", tsize=23)
    ty0 = note_box(d, [1012, 222, 2128, None], "Why count from a dot instead of the silkscreen",
             "The B-type FFC has its contacts on opposite faces at each end. With both adapters mounted ZIF-up, the "
             "silkscreen numbers run in opposite directions (lid 1 ↔ base 12). Numbering by trace from the ● dot "
             "keeps both boards in the same order and avoids that mirror.",
             RED_BG, RED, hsize=19, bsize=17, spacing=7)
    d.rounded_rectangle([1012, ty0 + 18, 2128, 1294], radius=18, fill="#111827", outline="#374151", width=3)
    hdr_y = ty0 + 54
    cols = [1038, 1150, 1530, 1960]
    for cx, h in zip(cols, ["TRACE", "TOP (LID) SIGNAL", "BOTTOM → PI 5 PIN", "CUT (MM)"]):
        d.text((cx, hdr_y), h, font=font(14, True, mono=True), fill="#94A3B8", anchor="lm")
    rows = [
        ("1 ●", "Display VIN + mic VDD (3.3 V)", "Pin 1 · 3.3 V", f"{SH}/{MIC} + {BC}", C33),
        ("2", "Display GND + mic GND", f"Pin {GP} · GND", f"{SH}/{MIC} + {BC}", "#CBD5E1"),
        ("3", "Display CLK (pad 4)", "Pin 23 · GPIO 11 SCLK", f"{SH} + {BC}", "#60A5FA"),
        ("4", "Display DI (pad 5)", "Pin 19 · GPIO 10 MOSI", f"{SH} + {BC}", "#FACC15"),
        ("5", "Display CS (pad 6)", "Pin 15 · GPIO 22", f"{SH} + {BC}", "#34D399"),
        ("6", "Mic SCK", "Pin 12 · GPIO 18 PCM_CLK", f"{MIC} + {BC}", "#C084FC"),
        ("7", "Mic WS", "Pin 35 · GPIO 19 PCM_FS", f"{MIC} + {BC}", "#22D3EE"),
        ("8", "Mic SD", "Pin 38 · GPIO 20 PCM_DIN", f"{MIC} + {BC}", "#F472B6"),
        ("9–12", "open", "open", "–", "#94A3B8"),
    ]
    ty = hdr_y + 30
    rh = (1280 - ty) / len(rows)
    for tr, sig, pin, cut, col in rows:
        d.line([(1032, ty), (2106, ty)], fill="#1F2937", width=1)
        d.text((cols[0], ty + rh / 2), tr, font=font(18, True, mono=True), fill=col, anchor="lm")
        d.text((cols[1], ty + rh / 2), sig, font=font(17, True), fill="#F8FAFC", anchor="lm")
        d.text((cols[2], ty + rh / 2), pin, font=font(17, True), fill="#A7F3D0", anchor="lm")
        d.text((cols[3], ty + rh / 2), cut, font=font(16, True, mono=True), fill="#FEF08A", anchor="lm")
        ty += rh
    save(img, SCHEMATICS, "ffc_adapter_map.png")


# ---------------------------------------------------------------------------
# docs/schematics/audio_pinout.png
# ---------------------------------------------------------------------------
def make_audio_pinout():
    img, d = new_canvas("PINOUT", "Audio · #3885 speaker (3 pads) + INMP441 I2S microphone (6 pads)",
                        "Speaker: PWM audio on pin 33 and 5 V from the +5V WAGO. Microphone: 3.3 V and I2S through Top adapter Traces 1, 2, 6, 7, 8.")
    card(d, [40, 156, 1340, 1316], "1. Pi 5 audio pins + board pad order")
    draw_pi5_board(d, 155, 244, bh=435, highlight_pins={33: "#F59E0B", 39: CGND, 1: C33, GP: CGND, 12: CSCK, 35: CWS, 38: CSD})
    bx0, by0, bw_s, bh_s = 68, 760, 565, 520
    d.rounded_rectangle([bx0, by0, bx0 + bw_s, by0 + bh_s], radius=22, fill=PCB_BLACK, outline=AMBER, width=4)
    d.text((bx0 + bw_s // 2, by0 + 34), "Adafruit #3885 STEMMA speaker", font=font(22, True), fill="#FDE047", anchor="mm")
    d.text((bx0 + bw_s // 2, by0 + 62), f"4× M2×5 screws · 3 wires × {SPK} mm ({inch(SPK)} in)", font=font(16, True), fill="#CBD5E1", anchor="mm")
    d.rounded_rectangle([bx0 + 275, by0 + 108, bx0 + 525, by0 + 408], radius=88, fill="#111827", outline="#64748B", width=4)
    d.rounded_rectangle([bx0 + 305, by0 + 140, bx0 + 495, by0 + 376], radius=68, fill="#1F2937", outline="#475569", width=2)
    d.text((bx0 + 400, by0 + 258), "Speaker\n+ class-D\namp", font=font(18, True), fill="#94A3B8", align="center", anchor="mm")
    d.rounded_rectangle([bx0 + 166, by0 + 135, bx0 + 238, by0 + 382], radius=8, fill="#F8FAFC", outline="#334155", width=3)
    d.text((bx0 + 202, by0 + 116), "3-pin JST", font=font(14, True), fill="#E2E8F0", anchor="mm")
    spk = [("1 · SIG", "Pi pin 33 (GPIO 13, PWM audio)", "#F59E0B"),
           ("2 · 3–5V", "+5V WAGO lever 3 (bare end, no Pi socket)", C5V),
           ("3 · GND", "Pi pin 39 (GND)", "#475569")]
    for i, (lbl, to, col) in enumerate(spk):
        py = by0 + 178 + i * 82
        d.rounded_rectangle([bx0 + 22, py - 22, bx0 + 146, py + 22], radius=8, fill=col, outline="#FFF", width=2)
        d.text((bx0 + 84, py), lbl, font=font(17, True), fill=ink_on(col), anchor="mm")
        d.ellipse([bx0 + 192, py - 9, bx0 + 212, py + 9], fill=col, outline="#111", width=2)
        d.text((bx0 + 24, by0 + 434 + i * 27), f"{lbl}  →  {to}", font=font(15, True), fill="#F8FAFC", anchor="lm")

    mx0, my0, mw_m, mh_m = 660, 760, 650, 520
    d.rounded_rectangle([mx0, my0, mx0 + mw_m, my0 + mh_m], radius=22, fill="#1A1228", outline=GREEN, width=4)
    d.text((mx0 + mw_m // 2, my0 + 30), "Round Ø14 mm INMP441 I2S microphone", font=font(21, True), fill="#6EE7B7", anchor="mm")
    d.text((mx0 + mw_m // 2, my0 + 57), f"5 wires × {MIC} mm ({inch(MIC)} in) → top adapter · {BC} mm base wires",
           font=font(15, True), fill="#FEF08A", anchor="mm")
    mcx, mcy, mr = mx0 + 325, my0 + 266, 118
    d.ellipse([mcx - mr, mcy - mr, mcx + mr, mcy + mr], fill="#2E1065", outline="#CBD5E1", width=4)
    d.rounded_rectangle([mcx - 24, mcy - 28, mcx + 24, mcy + 28], radius=7, fill="#1E1B4B", outline="#94A3B8", width=2)
    d.ellipse([mcx - 13, mcy - 13, mcx + 13, mcy + 13], fill=GOLD, outline="#FFF", width=2)
    d.ellipse([mcx - 5, mcy - 5, mcx + 5, mcy + 5], fill="#000")
    d.text((mcx, mcy - 40), "sound port", font=font(11, True), fill="#BAE6FD", anchor="mm")
    for pname, px, py, lx, to, col in [("L/R", mcx - 80, mcy - 56, mcx - 128, "bridge to GND on mic", "#F59E0B"),
                                       ("WS", mcx - 92, mcy, mcx - 128, "Trace 7 → pin 35", CWS),
                                       ("SCK", mcx - 80, mcy + 56, mcx - 128, "Trace 6 → pin 12", CSCK)]:
        d.ellipse([px - 14, py - 14, px + 14, py + 14], fill=col, outline="#FFF", width=3)
        d.text((px + 19, py), pname, font=font(14, True), fill="#FFFFFF", anchor="lm")
        d.text((lx, py), to, font=font(14, True), fill="#FEF08A" if pname == "L/R" else "#E2E8F0", anchor="rm")
    for pname, px, py, rx, to, col in [("SD", mcx + 80, mcy - 56, mcx + 128, "Trace 8 → pin 38", CSD),
                                       ("VDD", mcx + 92, mcy, mcx + 128, "Trace 1 → pin 1 (3.3 V)", C33),
                                       ("GND", mcx + 80, mcy + 56, mcx + 128, f"Trace 2 → pin {GP}", CGND)]:
        d.ellipse([px - 14, py - 14, px + 14, py + 14], fill=col, outline="#FFF", width=3)
        d.text((px - 19, py), pname, font=font(14, True), fill="#FFFFFF", anchor="rm")
        d.text((rx, py), to, font=font(14, True), fill="#FCA5A5" if pname == "VDD" else "#E2E8F0", anchor="lm")
    block(d, (mx0 + 26, my0 + 420),
          "- VDD is 3.3 V only (Trace 1 → pin 1). Never connect it to 5 V.\n"
          "- Solder from the component side; the flat sound-port face goes against the rear grille, held by hot glue or the optional 05p_mic_retainer (2× M2.5×4).",
          font(15, True), "#F8FAFC", mw_m - 52, spacing=5)

    card(d, [1372, 156, 2160, 1316], "2. Connections and software setup")
    y = 232
    y = note_box(d, [1402, y, 2130, None], f"A. Speaker · 3 wires × {SPK} mm",
                 "- Pad 1 SIG → Pi pin 33 (GPIO 13, PWM audio).\n"
                 "- Pad 2 3–5V → +5V WAGO lever 3, twisted with the NeoPixel Jewel 5V lead.\n"
                 "- Pad 3 GND → Pi pin 39 (its own GND pin).\n"
                 "- Mounts under the deck grille with 4× M2×5.", AMBER_BG, AMBER, bsize=18, spacing=10) + 30
    y = note_box(d, [1402, y, 2130, None], f"B. Microphone · 5 wires × {MIC} mm",
                 "- Bridge L/R to GND on the mic board (left channel).\n"
                 "- VDD → Trace 1 (pin 1, 3.3 V), shared with display VIN.\n"
                 f"- GND → Trace 2 (pin {GP}), shared with display GND.\n"
                 "- SCK, WS, SD → Traces 6, 7, 8 → pins 12, 35, 38 (GPIO 18, 19, 20).", GREEN_BG, GREEN, bsize=18, spacing=10) + 30
    y = note_box(d, [1402, y, 2130, None], "C. /boot/firmware/config.txt",
                 "PWM audio uses GPIO 12/13 and I2S uses GPIO 18/19/20, so the speaker and mic never share a pin. "
                 "GPIO 12 (pin 32) stays unwired. The bench setup script adds:", BLUE_BG, BLUE, bsize=18, spacing=10,
                 mono=["dtoverlay=audremap-pi5,pins_12_13", "dtparam=i2s=on", "dtoverlay=googlevoicehat-soundcard"]) + 30
    note_box(d, [1402, y, 2130, None], "D. Quick test",
             "Record 4 s and play it back, then play a tone. ALSA card numbers can differ: check with arecord -l.",
             GREY_BG, "#374151", bsize=18, spacing=10,
             mono=["arecord -D plughw:2,0 -c1 -r48000 \\", "  -f S32_LE -d 4 /tmp/mic.wav", "aplay /tmp/mic.wav",
                   "speaker-test -t sine -f 660 -c 1 -l 1"])
    save(img, SCHEMATICS, "audio_pinout.png")


# ---------------------------------------------------------------------------
# docs/schematics/power_ground_distribution.png
# ---------------------------------------------------------------------------
def make_power_ground_distribution():
    img, d = new_canvas("POWER", "Power and ground distribution · every 5 V, 3.3 V and GND pin",
                        "One female socket per Pi pin. 5 V and GND are shared in WAGO lever blocks; 3.3 V never goes through a WAGO.")
    card(d, [40, 156, 1085, 1316], "1. Power and ground pins on the Pi 5 header")
    hl = {1: C33, 17: C33, 2: C5V, 4: C5V, 6: CGND, 9: CGND, 14: "#111827", 20: CGND, 25: CGND, GP: CGND, 39: CGND, 30: "#94A3B8"}
    draw_pi5_board(d, 140, 245, bh=435, highlight_pins=hl)
    d.rounded_rectangle([68, 745, 1056, 1290], radius=20, fill="#111827", outline="#374151", width=3)
    d.text((96, 785), "Rails at a glance", font=font(20, True), fill="#FDE047", anchor="lm")
    rails = [
        ("RIBBON", "Main display + camera", "Powered through their MIPI ribbons: no GPIO power wires.", "#38BDF8"),
        ("5 V", "Pins 2 and 4", f"+5V WAGO lever 2 → 2 red wires × {V5} mm, one per pin (shares the load).", "#F87171"),
        ("3.3 V", "Pins 1 and 17", "Pin 1 → adapter Trace 1 (display + mic) · pin 17 → GPS VCC.", "#FB923C"),
        ("GND", f"Pins 6, 9, 14, 20, 25, {GP}, 39", f"6 + 9 power WAGO · 14 button WAGO · 20 Jewel · 25 GPS · {GP} Trace 2 · 39 speaker", "#A7F3D0"),
        ("VBAT", "#4755 BATT+ → Pololu VIN", f"One {BATT_VIN} mm 18–20 AWG wire, direct. Leave the LOAD pad open.", "#FACC15"),
        ("OPTION", "Pin 30 (GND)", "Only if you split the button GNDs over two 3-lever WAGOs.", "#94A3B8"),
    ]
    sy = 826
    for badge, title, desc, col in rails:
        d.rounded_rectangle([94, sy, 200, sy + 44], radius=8, fill=col)
        d.text((147, sy + 22), badge, font=font(15, True), fill="#111827", anchor="mm")
        d.text((218, sy + 10), title, font=font(17, True), fill="#FFFFFF", anchor="lm")
        d.text((218, sy + 36), desc, font=font(15), fill="#CBD5E1", anchor="lm")
        sy += 76

    card(d, [1115, 156, 2160, 1316], "2. The three WAGO blocks and the 3.3 V rule")
    x = 1145
    h = draw_wago(d, x, 230, "+5V WAGO 221-413", [
        f"Pololu VOUT (1 wire, {VOUT} mm)",
        f"2 red wires × {V5} mm → Pi pins 2 and 4",
        f"Speaker 3–5V ({SPK} mm) + Jewel PWR ({JW} mm)",
    ], C5V, w=485)
    draw_wago(d, x + 500, 230, "GND WAGO 221-413", [
        f"#4755 GND (1 wire, {CHG} mm)",
        f"Pololu GND ({GIN} mm) + switch centre ({SW} mm)",
        f"2 black wires × {G5} mm → Pi pins 6 and 9",
    ], "#111827", w=485)
    y = 230 + h + 24
    h2 = draw_wago(d, x, y, "Button GND WAGO 221-415 (5 levers)", [
        f"D-pad UP + DOWN GND leads ({BTN_GND} mm each)",
        f"D-pad LEFT + RIGHT GND leads ({BTN_GND} mm each)",
        f"East + south button GND leads ({BTN_GND} mm each)",
        f"North + west button GND leads ({BTN_GND} mm each)",
        f"1 wire × {DP} mm → Pi pin 14",
    ], PURPLE, w=985, lever_h=38)
    y += h2 + 24
    y = note_box(d, [x, y, 2130, None], "Only have 3-lever 221-413 blocks?",
                 "Use two: D-pad GNDs → pin 14, action-button GNDs → pin 30. Twist pairs before clamping (fold a single "
                 "thin wire in half), then tug-test every wire.", GREY_BG, "#374151", hsize=18, bsize=17, spacing=7) + 24
    y = note_box(d, [x, y, 2130, None], "3.3 V never goes through a WAGO",
                 "- Pin 1 → bottom adapter Trace 1 → display VIN + mic VDD.\n"
                 "- Pin 17 → GPS VCC (keeps its TXD at 3.3 V logic).\n"
                 "- A 5 V wire on a 3.3 V device destroys the mic and the display.",
                 ORANGE_BG, ORANGE, hsize=19, bsize=17, spacing=7) + 24
    note_box(d, [x, y, 2130, None], "Before switching on",
             "Strip 11 mm for the WAGO levers. Put Ø2 mm heat-shrink on each header socket so neighbours never touch. "
             "Sight down both pin rows: a socket shifted by one pin can short 5 V (pin 2) to 3.3 V (pin 1).",
             GREEN_BG, GREEN, hsize=19, bsize=17, spacing=7)
    save(img, SCHEMATICS, "power_ground_distribution.png")


# ---------------------------------------------------------------------------
# docs/schematics/gps_buttons_pinout.png
# ---------------------------------------------------------------------------
def make_gps_buttons_pinout():
    img, d = new_canvas("PINOUT", "GPS breakout, 8 switches and NeoPixel Jewel · pinout",
                        "5-pin UART GPS with a u.FL ceramic patch · QTEATAK 12 × 12 × 7.3 mm SMD switches · Adafruit #2226 NeoPixel Jewel 7.")
    card(d, [40, 156, 1330, 1316], "1. Pi 5 header pins + GPS and switch wiring", tsize=22)
    hl = {17: C33, 25: CGND, 10: "#10B981", 8: "#0EA5E9", 11: "#DC2626", 13: "#2563EB", 22: "#CA8A04", 18: "#1E293B",
          16: PURPLE, 37: PURPLE, 29: PURPLE, 31: PURPLE, 14: "#111827", 36: "#22C55E", 20: CGND}
    draw_pi5_board(d, 155, 248, bh=435, highlight_pins=hl, dim_pins={1, 2, 4, 6, 9, 12, 15, 19, 23, 33, 34, 35, 38, 39})
    gx0, gy0, gw, gh = 68, 760, 580, 520
    d.rounded_rectangle([gx0, gy0, gx0 + gw, gy0 + gh], radius=22, fill=PCB_BLUE, outline=GREEN, width=4)
    d.text((gx0 + gw // 2, gy0 + 30), "5-pin GPS breakout + u.FL ceramic patch", font=font(20, True), fill="#6EE7B7", anchor="mm")
    d.text((gx0 + gw // 2, gy0 + 56), f"4 wires × {GPS} mm ({inch(GPS)} in) · PPS stays open", font=font(15, True), fill="#FEF08A", anchor="mm")
    d.rounded_rectangle([gx0 + 26, gy0 + 78, gx0 + 276, gy0 + 226], radius=10, fill="#064E3B", outline="#6EE7B7", width=2)
    d.text((gx0 + 151, gy0 + 96), "25.5 mm deck roof pocket", font=font(13, True), fill="#FFF", anchor="mm")
    d.rounded_rectangle([gx0 + 96, gy0 + 112, gx0 + 206, gy0 + 190], radius=8, fill="#D6B88A", outline="#FFF", width=2)
    d.ellipse([gx0 + 143, gy0 + 143, gx0 + 159, gy0 + 159], fill="#E2E8F0", outline="#334155", width=2)
    d.text((gx0 + 151, gy0 + 208), "Ceramic side up (to roof)", font=font(13, True), fill="#FEF08A", anchor="mm")
    d.rounded_rectangle([gx0 + 294, gy0 + 78, gx0 + gw - 26, gy0 + 226], radius=10, fill="#1E3A8A", outline="#93C5FD", width=2)
    d.text((gx0 + 424, gy0 + 96), "GPS card in West-wall slot", font=font(13, True), fill="#FFF", anchor="mm")
    d.rounded_rectangle([gx0 + 356, gy0 + 118, gx0 + 506, gy0 + 186], radius=8, fill="#1D4ED8", outline="#FFF", width=2)
    d.ellipse([gx0 + 372, gy0 + 141, gx0 + 394, gy0 + 163], fill=GOLD, outline="#111", width=2)
    d.text((gx0 + 450, gy0 + 152), "5-pin\nGPS", font=font(13, True), fill="#FFF", align="center", anchor="mm")
    d.line([(gx0 + 206, gy0 + 152), (gx0 + 372, gy0 + 152)], fill="#38BDF8", width=5)
    d.text((gx0 + 424, gy0 + 208), "Coax loop R ≥ 5 mm", font=font(13, True), fill="#BAE6FD", anchor="mm")
    for i, (pname, pmap, col) in enumerate([("VCC", "Pin 17\n(3.3 V)", C33), ("GND", "Pin 25\n(GND)", CGND),
                                            ("TXD", "Pin 10\n(RXD0)", "#10B981"), ("RXD", "Pin 8\n(TXD0)", "#0EA5E9"),
                                            ("PPS", "open", None)]):
        px = gx0 + 78 + i * 106
        py = gy0 + 300
        d.ellipse([px - 19, py - 19, px + 19, py + 19], fill=col or "#334155", outline="#FFF", width=3 if col else 1)
        d.text((px, py - 34), pname, font=font(17, True), fill="#FFF" if col else "#94A3B8", anchor="mm")
        d.multiline_text((px, py + 44), pmap, font=font(14, True), fill="#FFFFFF" if col else "#94A3B8", align="center", anchor="mm", spacing=3)
    block(d, (gx0 + 24, gy0 + 392),
          "- UART crossover: GPS TXD → pin 10 (RXD0), GPS RXD → pin 8 (TXD0).\n"
          "- VCC on the dedicated 3.3 V pin 17; GND on pin 25.\n"
          "- Glue patch ceramic side up in the 25.5 mm roof pocket (plain PLA only); slide GPS card on edge into the West-wall slot.",
          font(14, True), "#FEF08A", gw - 48, spacing=5)

    bx0, by0, bw_b, bh_b = 678, 760, 622, 520
    d.rounded_rectangle([bx0, by0, bx0 + bw_b, by0 + bh_b], radius=22, fill="#1F2937", outline=PURPLE, width=4)
    d.text((bx0 + bw_b // 2, by0 + 32), "QTEATAK 12 × 12 × 7.3 mm SMD switch", font=font(20, True), fill="#DDD6FE", anchor="mm")
    d.text((bx0 + bw_b // 2, by0 + 60), "Stem up: 2 legs left, 2 legs right. Wire 2 diagonal legs.", font=font(15, True), fill="#FDE047", anchor="mm")
    sx_c, sy_c = bx0 + 168, by0 + 270
    d.rounded_rectangle([sx_c - 78, sy_c - 78, sx_c + 78, sy_c + 78], radius=14, fill="#374151", outline="#CBD5E1", width=3)
    d.ellipse([sx_c - 40, sy_c - 40, sx_c + 40, sy_c + 40], fill="#EA580C", outline="#FFF", width=2)
    d.rectangle([sx_c - 20, sy_c - 20, sx_c + 20, sy_c + 20], fill="#FDBA74", outline="#111", width=2)
    d.text((sx_c, sy_c + 58), "7.3 mm stem", font=font(13, True), fill="#FDE047", anchor="mm")
    legs = {(-1, -1): ("#111827", "#F87171"), (1, 1): ("#10B981", "#FFF"), (1, -1): ("#94A3B8", None), (-1, 1): ("#94A3B8", None)}
    for (lx_s, ly_s), (fill, outl) in legs.items():
        x0_ = sx_c - 118 if lx_s < 0 else sx_c + 78
        y0_ = sy_c - 56 if ly_s < 0 else sy_c + 24
        d.rounded_rectangle([x0_, y0_, x0_ + 40, y0_ + 32], radius=5, fill=fill, outline=outl, width=3 if outl else 0)
    pill(d, (sx_c - 40, sy_c - 112), "Top-left leg: GND", "#7F1D1D", fs=13, anchor="m")
    pill(d, (sx_c + 40, sy_c + 112), "Bottom-right leg: signal", "#065F46", fs=13, anchor="m")
    block(d, (bx0 + 330, by0 + 104),
          "1. Solder on the mat, away from the printed cradle.\n"
          f"2. Top-left leg: black GND wire ({BTN_GND} mm) to the button WAGO.\n"
          "3. Bottom-right leg: signal wire to the GPIO pin.\n"
          "4. Leave the other 2 legs empty.\n"
          "5. Seat stems up in 05i / 05j (see switch_cradles.png).",
          font(15, True), "#F8FAFC", bw_b - 352, spacing=6)
    block(d, (bx0 + 26, by0 + 440),
          "Continuity check: from the WAGO's pin-14 lead to each signal socket, open at rest and closed when pressed.",
          font(15, True), "#A7F3D0", bw_b - 52, spacing=5)

    card(d, [1362, 156, 2160, 1316], "2. Switches + NeoPixel Jewel · pins and wire lengths", tsize=21)
    rows = [
        ("East · red cap", "Pin 11 · GPIO 17", f"05i action cradle · {AB} mm · SCAN", "#DC2626"),
        ("South · blue cap", "Pin 13 · GPIO 27", f"05i action cradle · {AB} mm · BACK", "#2563EB"),
        ("North · yellow cap", "Pin 22 · GPIO 25", f"05i action cradle · {AB} mm · ASK", "#CA8A04"),
        ("West · black cap", "Pin 18 · GPIO 24", f"05i action cradle · {AB} mm · LISTEN", "#1E293B"),
        ("D-pad up", "Pin 16 · GPIO 23", f"05j D-pad cradle · {DP} mm · scroll up / zoom in", PURPLE),
        ("D-pad down", "Pin 37 · GPIO 26", f"05j D-pad cradle · {DP} mm · scroll down / zoom out", PURPLE),
        ("D-pad left", "Pin 29 · GPIO 5", f"05j D-pad cradle · {DP} mm · previous", PURPLE),
        ("D-pad right", "Pin 31 · GPIO 6", f"05j D-pad cradle · {DP} mm · next", PURPLE),
        ("8 switch GNDs", "Pin 14 · GND", f"8 × {BTN_GND} mm → WAGO 221-415 → 1 × {DP} mm to pin 14", "#111827"),
        ("Jewel DATA IN", "Pin 36 · GPIO 16", f"#2226 · {JW} mm · GND → pin 20 · PWR → +5V WAGO · DATA OUT open", "#15803D"),
    ]
    ry = 236
    for lbl, pin_s, role_s, col in rows:
        d.rounded_rectangle([1394, ry, 2128, ry + 94], radius=12, fill=BG, outline=col, width=2)
        d.rounded_rectangle([1408, ry + 12, 1640, ry + 48], radius=8, fill=col)
        d.text((1524, ry + 30), lbl, font=font(16, True), fill=ink_on(col), anchor="mm")
        d.text((1658, ry + 30), pin_s, font=font(18, True), fill=INK, anchor="lm")
        d.text((1412, ry + 70), role_s, font=font(15), fill=MUTED, anchor="lm")
        ry += 106
    save(img, SCHEMATICS, "gps_buttons_pinout.png")


# ---------------------------------------------------------------------------
# docs/assembly/diagrams/switch_cradles.png
# ---------------------------------------------------------------------------
def _switch(d, cx, cy, name, pin, col, rotated=False, cap=None, size=58):
    d.rounded_rectangle([cx - size, cy - size, cx + size, cy + size], radius=12, fill=col, outline="#FFF", width=3)
    d.text((cx, cy - 22), name, font=font(17, True), fill="#FFF", anchor="mm")
    if cap:
        d.text((cx, cy + 2), cap, font=font(13, True), fill="#E2E8F0", anchor="mm")
    d.text((cx, cy + 26), pin, font=font(15, True), fill="#FDE047", anchor="mm")
    s = size
    if not rotated:   # legs left/right: GND top-left, signal bottom-right
        d.rectangle([cx - s - 18, cy - s + 10, cx - s, cy - s + 32], fill="#111827", outline="#F87171", width=2)
        d.rectangle([cx + s, cy + s - 32, cx + s + 18, cy + s - 10], fill="#10B981", outline="#FFF", width=2)
        d.rectangle([cx + s, cy - s + 10, cx + s + 14, cy - s + 30], fill="#64748B")
        d.rectangle([cx - s - 14, cy + s - 30, cx - s, cy + s - 10], fill="#64748B")
        return (cx - s - 18, cy - s + 21)
    # turned 90 degrees: legs on the top and bottom edges
    d.rectangle([cx + s - 32, cy - s - 18, cx + s - 10, cy - s], fill="#111827", outline="#F87171", width=2)
    d.rectangle([cx - s + 10, cy + s, cx - s + 32, cy + s + 18], fill="#10B981", outline="#FFF", width=2)
    d.rectangle([cx - s + 10, cy - s - 14, cx - s + 30, cy - s], fill="#64748B")
    d.rectangle([cx + s - 30, cy + s, cx + s - 10, cy + s + 14], fill="#64748B")
    return (cx + s - 21, cy - s - 18)


def _leg_legend(d, x, y):
    for fill, outl, lab in (("#111827", "#F87171", "GND leg (black lead)"), ("#10B981", "#FFFFFF", "signal leg"), ("#64748B", None, "unused leg")):
        d.rectangle([x, y - 9, x + 18, y + 9], fill=fill, outline=outl, width=2 if outl else 0)
        d.text((x + 26, y), lab, font=font(14, True), fill=MUTED, anchor="lm")
        x += 46 + text_w(lab, font(14, True))


def make_switch_cradles():
    img, d = new_canvas("ASSEMBLY", "Switch cradles · 05j D-pad and 05i action buttons (pocket side up)",
                        "Solder 1 GND lead + 1 signal lead per switch on the mat, then seat the switches stems up in the printed pockets.")
    sz = 66
    # 05j (outline and 4 screw holes to scale from the CAD, switches simplified)
    card(d, [40, 156, 730, 1316], "1. D-pad cradle 05j · 4 switches, no caps", tsize=21, tcol=PURPLE)
    d.text((74, 228), "Pocket side up: narrow end on the right · 4 corner screw holes", font=font(16, True), fill=MUTED, anchor="lm")
    _leg_legend(d, 74, 264)
    g = CO.draw_cradle(img, "5j", 401, 665, 14.0, "#EFECE4", "#9A9486", hole_fill="#FFFFFF")
    d = ImageDraw.Draw(img)
    for hx, hy in g["holes"]:
        d.text((hx, hy + 56), "M2.5", font=font(13, True), fill="#57534E", anchor="mm")
    for name, pin in (("UP", "Pin 16"), ("DOWN", "Pin 37"), ("LEFT", "Pin 29"), ("RIGHT", "Pin 31")):
        x, y, rot = g["switches"][name]
        _switch(d, int(x), int(y), name, pin, PURPLE, rotated=rot, size=sz)
    lx, ly, _ = g["switches"]["LEFT"]
    d.text((lx, ly + 104), "turned 90°", font=font(14, True), fill=PURPLE, anchor="mm")
    block(d, (72, 1062),
          "- LEFT sits turned 90°: its legs point up and down.\n"
          f"- 4 signal wires × {DP} mm → pins 16, 37, 29, 31.\n"
          f"- 4 black GND leads × {BTN_GND} mm → button WAGO levers 1–2 (2 + 2).\n"
          "- The switches stay capless: 05a_dpad presses them.\n"
          "- Bolt the cradle to the deck with 4× M2.5×5, one in each corner. The holes are symmetric: keep the narrow end on the right.",
          font(18), INK, 640, spacing=10)
    # 05i
    card(d, [760, 156, 1450, 1316], "2. Action cradle 05i · four switches with caps", tsize=21, tcol=ORANGE)
    d.text((794, 228), "Pocket side up: lobe on the left (west), notch in the top edge", font=font(16, True), fill=MUTED, anchor="lm")
    _leg_legend(d, 794, 264)
    g = CO.draw_cradle(img, "5i", 1146, 665, 13.0, "#EFECE4", "#9A9486", hole_fill="#FFFFFF")
    d = ImageDraw.Draw(img)
    for hx, hy in g["holes"]:
        d.text((hx, hy + 52), "M2.5", font=font(13, True), fill="#57534E", anchor="mm")
    nx, ny = CO.px(1146, 665, 13.0, 7.30, 21.80)
    d.text((nx, ny + 6), "notch", font=font(13, True), fill="#57534E", anchor="mm")
    for name, label, pin, col, cap in (("N", "N · ask", "Pin 22", "#CA8A04", "e.g. yellow"), ("S", "S · back", "Pin 13", "#2563EB", "e.g. blue"),
                                       ("W", "W · listen", "Pin 18", "#1E293B", "e.g. black"), ("E", "E · scan", "Pin 11", "#DC2626", "e.g. red")):
        x, y, rot = g["switches"][name]
        _switch(d, int(x), int(y), label, pin, col, rotated=rot, cap=cap, size=sz)
    block(d, (792, 1062),
          f"- 4 signal wires × {AB} mm → pins 11 (east), 13 (south), 22 (north), 18 (west).\n"
          f"- 4 black GND leads × {BTN_GND} mm → button WAGO levers 3–4 (2 + 2).\n"
          f"- Lever 5 → 1 wire × {DP} mm → Pi pin 14.\n"
          "- Press a cap onto each stem. Cap colours are your choice; the ones shown are only an example.\n"
          "- Bolt the cradle to the deck with 4× M2.5×5: top-left, top-right, bottom-right and one on the west lobe.",
          font(18), INK, 640, spacing=10)
    # tips
    card(d, [1480, 156, 2160, 1316], "3. Fit, height and test", tsize=22, tcol=GREEN)
    y = 232
    y = note_box(d, [1508, y, 2132, None], "A. Solder before seating",
                 "Hold each switch stem up with 2 legs left and 2 right. Solder the black GND lead to the top-left leg and "
                 "the signal lead to the bottom-right leg; leave the other two legs empty. Keep the iron away from the PLA.",
                 GREEN_BG, GREEN, bsize=18, spacing=9) + 22
    y = note_box(d, [1508, y, 2132, None], "B. Pockets",
                 "Each 12.4 × 12.4 mm pocket has 4 corner L-posts with open side channels, so the gull-wing legs and "
                 "soldered wires clear in either 0° or 90° orientation.",
                 ORANGE_BG, ORANGE, bsize=18, spacing=9) + 22
    y = note_box(d, [1508, y, 2132, None], "C. Height shims (05s_button_shims)",
                 "0.6 mm and 1.2 mm washers on the M2.5 bosses lower the switches; 0.6 mm pocket frames raise them. "
                 "Aim for caps about 1.6–2.0 mm proud of the deck and at least 1.4 mm clear when the lid is closed.",
                 BLUE_BG, BLUE, bsize=18, spacing=9) + 22
    y = note_box(d, [1508, y, 2132, None], "D. Test",
                 "Meter on continuity from the button WAGO's pin-14 lead to each signal socket: open at rest, beep when pressed.",
                 GREY_BG, "#374151", bsize=18, spacing=9) + 22
    draw_wago(d, 1508, y, "Button GND WAGO 221-415", [
        "D-pad UP + DOWN", "D-pad LEFT + RIGHT", "East + south", "North + west", f"→ Pi pin 14 ({DP} mm)"], PURPLE, w=624, lever_h=30)
    save(img, ASSEMBLY, "switch_cradles.png")


# ---------------------------------------------------------------------------
# docs/schematics/power_harness.png
# ---------------------------------------------------------------------------
def make_power_harness():
    img, d = new_canvas("POWER", "Power harness · #5035 battery, #4755 charger, Pololu U3V70A boost at 5.15 V, 2 WAGOs, slide switch",
                        f"#4755 BATT+ goes straight to Pololu VIN (no WAGO on the battery side). One wire per Pololu hole; the +5V and GND WAGOs fan out to the Pi.",
                        h=1960)
    d.rounded_rectangle([40, 156, 2160, 1316], radius=24, fill=CARD, outline=LINE, width=3)
    # battery
    d.rounded_rectangle([72, 235, 425, 625], radius=22, fill="#1D4ED8", outline="#1E3A8A", width=4)
    d.text((248, 330), "Adafruit #5035\n3-cell battery\n3.7 V · 10,050 mAh\n66.6 × 55.3 × 18.7 mm", font=font(21, True), fill="#FFF", align="center", anchor="mm", spacing=6)
    d.text((248, 525), "Keep the factory JST plug.\nLeads exit the West end,\nSouth corner.", font=font(17, True), fill="#FDE047", align="center", anchor="mm", spacing=5)
    # charger
    d.rounded_rectangle([490, 210, 980, 680], radius=22, fill=PCB_BLACK, outline="#475569", width=4)
    d.text((735, 250), "Adafruit #4755 USB-C charger", font=font(22, True), fill="#FFF", anchor="mm")
    d.text((735, 282), "Snip the 3 DC-jack legs flush", font=font(16, True), fill="#FCA5A5", anchor="mm")
    d.rounded_rectangle([514, 345, 634, 425], radius=8, fill="#F8FAFC", outline="#111", width=3)
    d.text((574, 385), "BATT\nJST", font=font(16, True), fill="#111", align="center", anchor="mm")
    d.line([(425, 372), (514, 372)], fill="#EF4444", width=7)
    d.line([(425, 398), (514, 398)], fill="#111827", width=7)
    d.rounded_rectangle([780, 330, 955, 455], radius=12, fill="#065F46", outline="#34D399", width=3)
    d.text((867, 368), "BATT (+)", font=font(18, True), fill="#FFF", anchor="mm")
    d.text((867, 414), "GND (–)", font=font(18, True), fill="#D1FAE5", anchor="mm")
    d.rounded_rectangle([780, 480, 955, 585], radius=12, fill="#7F1D1D", outline="#F87171", width=3)
    d.text((867, 532), "LOAD\nleave open", font=font(17, True), fill="#FCA5A5", align="center", anchor="mm")
    d.rounded_rectangle([670, 636, 800, 692], radius=8, fill="#94A3B8", outline="#111", width=3)
    d.text((735, 664), "USB-C", font=font(15, True), fill="#111", anchor="mm")
    d.text((735, 714), "Bottom-centre case port (–Y)", font=font(16, True), fill=MUTED, anchor="mm")
    # Pololu
    px0, py0, pw_p, ph_p = 1405, 230, 695, 410
    d.rounded_rectangle([px0, py0, px0 + pw_p, py0 + ph_p], radius=22, fill="#0F766E", outline="#0D9488", width=4)
    d.text((px0 + pw_p // 2, py0 + 36), "Pololu U3V70A (or U3V70F5) · 4-pad order", font=font(21, True), fill="#FFF", anchor="mm")
    d.text((px0 + pw_p // 2, py0 + 66), "through-holes left to right along the board edge", font=font(16), fill="#CCFBF1", anchor="mm")
    pads = [("1 · VIN", f"#4755 BATT+\n{BATT_VIN} mm direct", "#EF4444"),
            ("2 · GND", f"GND WAGO L2\n{GIN} mm", "#1F2937"),
            ("3 · VOUT", f"+5V WAGO L1\n{VOUT} mm", "#DC2626"),
            ("4 · EN", f"switch outer pin\n{SW} mm", "#F59E0B")]
    pad_xy = {}
    for i, (lbl, desc, col) in enumerate(pads):
        cx = px0 + 96 + i * 168
        cy = py0 + 150
        d.rounded_rectangle([cx - 70, cy - 30, cx + 70, cy + 30], radius=10, fill=col, outline="#FFF", width=3)
        d.text((cx, cy), lbl, font=font(18, True), fill=ink_on(col), anchor="mm")
        d.multiline_text((cx, cy + 78), desc, font=font(15, True), fill="#FFFFFF", align="center", anchor="mm", spacing=4)
        pad_xy[i] = (cx, cy)
    d.text((px0 + pw_p // 2, py0 + ph_p - 40), "Never feed VIN from the #4755 LOAD pad (about 1.5 A limit).", font=font(17, True), fill="#FDE68A", anchor="mm")
    # BATT+ -> VIN, routed above the WAGO column
    vin = pad_xy[0]
    d.line([(955, 368), (1010, 368), (1010, 196), (vin[0], 196), (vin[0], vin[1] - 30)], fill="#9F1239", width=7, joint="curve")
    pill(d, (1030, 196), f"BATT+ → Pololu VIN · {BATT_VIN} mm · 18–20 AWG", "#9F1239", fs=15)
    # WAGO column
    draw_wago(d, 1040, 236, "+5V WAGO 221-413", [f"Pololu VOUT ({VOUT} mm)", f"2× red {V5} mm → pins 2, 4", "speaker 3–5V + Jewel PWR"],
              C5V, w=340, lever_h=40)
    draw_wago(d, 1040, 450, "GND WAGO 221-413", [f"#4755 GND ({CHG} mm)", "Pololu GND + switch centre", f"2× black {G5} mm → pins 6, 9"],
              "#111827", w=340, lever_h=40)
    d.line([(955, 414), (1000, 414), (1000, 528), (1054, 528)], fill="#111827", width=7)
    # wire list
    d.rounded_rectangle([72, 750, 1100, 1290], radius=20, fill=BG, outline=LINE, width=2)
    d.text((100, 786), "Power wire list", font=font(22, True), fill=INK, anchor="lm")
    cols = [100, 600, 860, 1000]
    for cx, h in zip(cols, ["From → to", "Qty × length", "AWG", ""]):
        d.text((cx, 826), h, font=font(15, True, mono=True), fill=MUTED, anchor="lm")
    rows = [
        ("#4755 BATT (+) → Pololu VIN", f"1 × {BATT_VIN} mm", "18–20"),
        ("#4755 GND (–) → GND WAGO L1", f"1 × {CHG} mm", "18–20"),
        ("Pololu GND → GND WAGO L2", f"1 × {GIN} mm", "18–20"),
        ("Switch centre pin → GND WAGO L2", f"1 × {SW} mm", "26–28"),
        ("Switch outer pin → Pololu EN", f"1 × {SW} mm", "26–28"),
        ("GND WAGO L3 → Pi pins 6 and 9", f"2 × {G5} mm", "18–20"),
        ("Pololu VOUT → +5V WAGO L1", f"1 × {VOUT} mm", "18–20"),
        ("+5V WAGO L2 → Pi pins 2 and 4", f"2 × {V5} mm", "18–20"),
        ("Speaker 3–5V + Jewel PWR → +5V WAGO L3", f"{SPK} + {JW} mm", "26–28"),
    ]
    ty = 866
    for a, b, c in rows:
        d.line([(92, ty - 22), (1080, ty - 22)], fill="#E7E4DC", width=1)
        d.text((cols[0], ty), a, font=font(17, True), fill=INK, anchor="lm")
        d.text((cols[1], ty), b, font=font(17, True, mono=True), fill=INK, anchor="lm")
        d.text((cols[2], ty), c, font=font(16, False, mono=True), fill=MUTED, anchor="lm")
        ty += 46
    # slide switch
    d.rounded_rectangle([1130, 750, 2130, 990], radius=18, fill=AMBER_BG, outline=AMBER, width=3)
    d.text((1154, 782), "SS12D00 slide switch (G4 or G5) in 05m_slide_switch_clamp (1× M2.5×5)", font=font(18, True), fill=AMBER, anchor="lm")
    for i, (lbl, desc, col) in enumerate([("Outer pin", "leave open: switch ON lets EN float high, boost on", "#94A3B8"),
                                          ("Centre pin", f"→ GND WAGO L2, twisted with Pololu GND ({SW} mm)", "#1F2937"),
                                          ("Outer pin", f"→ Pololu EN ({SW} mm): switch OFF pulls EN to GND", "#F59E0B")]):
        sy = 830 + i * 48
        d.rounded_rectangle([1154, sy - 16, 1300, sy + 16], radius=6, fill=col)
        d.text((1227, sy), lbl, font=font(15, True), fill=ink_on(col), anchor="mm")
        d.text((1318, sy), desc, font=font(16, True), fill=INK, anchor="lm")
    note_box(d, [1130, 1010, 2130, 1290], "Meter check before connecting the Pi 5",
             "1. Pi 5 unplugged. Plug the battery JST into the #4755.\n"
             "2. Switch ON and probe Pololu VOUT (pad 3) to GND (pad 2). Turn the U3V70A trimmer to 5.15 V; accept 5.10–5.20 V ON and 0.00 V OFF.\n"
             "3. Switch OFF, then seat the sockets on pins 2, 4, 6 and 9.\n"
             "4. Sight down both pin rows before switching on: a socket shifted by one pin can short 5 V (pin 2) to 3.3 V (pin 1).\n"
             "Never plug a supply into the Pi's own USB-C while this harness is connected; charge only through the #4755 port. More in docs/POWER.md.",
             ORANGE_BG, ORANGE, hsize=20, bsize=18, spacing=9)
    draw_power_bay(d)
    save(img, SCHEMATICS, "power_harness.png")


def draw_power_bay(d):
    """South half of the tub (top view, CAD boxes) + how a WAGO 221-413 stands entries up."""
    bp = GEO["base_parts"]
    d.rounded_rectangle([40, 1340, 2160, 1930], radius=24, fill=CARD, outline=LINE, width=3)
    d.text((72, 1382), "Tub power bay (top view, CAD positions) · battery on 9 floor pads · WAGOs stand entries up in South rails",
           font=font(22, True), fill=INK, anchor="lm")
    s_ = 5.6
    cx, ytop = 80 + 53 * s_ + 10, 1420

    def P(x, y):
        return (cx + x * s_, ytop + (8.0 - y) * s_)

    def B(b):
        a1, a2 = P(b[0], b[3]), P(b[1], b[2])
        return [a1[0], a1[1], a2[0], a2[1]]
    tub = B([-53, 53, -72, 8])
    d.rounded_rectangle(tub, radius=int(12 * s_), fill="#FBF3EE", outline=TERRA, width=5)
    d.text(((tub[0] + tub[2]) / 2, tub[1] + 14), "Pi 5 South edge (the Pi sits north of here)", font=font(14, True), fill="#3F6212", anchor="mm")
    d.line([P(-50.2, bp["pi5"][2]), P(34.8, bp["pi5"][2])], fill="#4D7C0F", width=4)
    bb = B(bp["battery"])
    d.rounded_rectangle(bb, radius=10, fill="#DBEAFE", outline="#1D4ED8", width=4)
    d.text(((bb[0] + bb[2]) / 2, (bb[1] + bb[3]) / 2), "#5035 battery\n66.6 × 55.3 × 18.7\n(7.05 mm vault under)", font=font(16, True), fill="#1D4ED8", anchor="mm", align="center")
    lx, ly = P(*bp["batt_leads"])
    d.ellipse([lx - 11, ly - 11, lx + 11, ly + 11], fill=RED, outline="#FFF", width=3)
    d.line([(lx, ly), (lx - 4, ly + 34)], fill=RED, width=5)
    d.multiline_text((lx + 16, ly - 30), "battery leads\nexit here", font=font(14, True), fill=RED, anchor="lm", spacing=3)
    for key, lab in (("wago_l", "GND"), ("wago_r", "+5V")):
        wb = B(bp[key])
        d.rounded_rectangle(wb, radius=4, fill="#F5F5F4", outline="#57534E", width=4)
        d.rectangle([wb[0] + 4, wb[1] + 2, wb[2] - 4, wb[1] + 10], fill="#F97316")
        d.text(((wb[0] + wb[2]) / 2, (wb[1] + wb[3]) / 2 + 4), lab, font=font(12, True), fill="#57534E", anchor="mm")
    gx_, gy_ = P(2.9, -56.4)
    d.text((gx_, gy_), "entries point UP", font=font(13, True), fill=INK, anchor="mm")
    pb = B(bp["pololu"])
    d.rounded_rectangle(pb, radius=6, fill="#CCFBF1", outline="#0F766E", width=3)
    d.text(((pb[0] + pb[2]) / 2, (pb[1] + pb[3]) / 2), "Pololu", font=font(13, True), fill="#0F766E", anchor="mm", align="center")
    sb = B(bp["switch_ss12"])
    d.rectangle(sb, fill=PWR_COL)
    d.text((sb[0] + 2, sb[3] + 6), "SS12D00", font=font(11, True), fill=PWR_COL, anchor="la")
    cb = B(bp["chg4755_deck"])
    dashed_rect(d, cb, "#6B7280", 2)
    d.text(((cb[0] + cb[2]) / 2, cb[1] + 14), "#4755 (on the deck, above)", font=font(12, True), fill="#6B7280", anchor="mm")
    d.text((cx, tub[3] + 20), "South edge · USB-C", font=font(14, True), fill=MUTED, anchor="mm")
    X0 = 760
    d.rounded_rectangle([X0, 1410, 1300, 1900], radius=18, fill=BG, outline="#D6D3CB", width=2)
    d.text((X0 + 24, 1440), "One WAGO 221-413 · stand it entries UP", font=font(19, True), fill=INK, anchor="lm")
    bx0, by0, bw_, bh_ = X0 + 150, 1490, 220, 232
    d.rounded_rectangle([bx0, by0, bx0 + bw_, by0 + bh_], radius=10, fill="#F5F5F4", outline="#57534E", width=4)
    for i in range(3):
        yy_ = by0 + 22 + i * 72
        d.rounded_rectangle([bx0 + 16, yy_, bx0 + bw_ - 52, yy_ + 44], radius=8, fill="#F97316", outline="#9A3412", width=3)
        d.ellipse([bx0 + bw_ - 38, yy_ + 8, bx0 + bw_ - 10, yy_ + 36], fill="#1F2937")
    d.text((bx0 + (bw_ - 36) / 2, by0 - 16), "orange levers face battery (North)", font=font(15, True), fill="#9A3412", anchor="mm")
    arrow(d, (bx0 + bw_ + 110, by0 + bh_ / 2), (bx0 + bw_ + 4, by0 + bh_ / 2), INK, 5, 16)
    d.multiline_text((bx0 + bw_ + 18, by0 + bh_ / 2 + 22), "turn it so\nthe entries\npoint UP", font=font(15, True), fill=INK, spacing=4)
    d.line([(bx0 - 40, by0 + bh_ + 4), (bx0 + bw_ + 40, by0 + bh_ + 4)], fill="#78716C", width=4)
    d.text((bx0 + bw_ / 2, by0 + bh_ + 24), "South floor rails · 18.8 mm tall, 8.4 mm thick", font=font(14), fill=MUTED, anchor="mm")
    d.text((bx0 - 14, by0 + bh_ / 2), "Levers face\nthe battery\n(North).", font=font(13, True), fill=MUTED, anchor="rm", align="right")
    X1 = 1330
    note_box(d, [X1, 1410, 2130, 1900], "Do it in this order",
             "1. Wire each WAGO in your hand first: strip 11 mm, lift the lever, push the wire to the stop, close the lever.\n"
             "2. Tug-test every wire.\n"
             "3. Drop all three blocks entries UP between the open South guide rails (levers North toward the battery).\n"
             "4. Default order: Button GND West, Power GND centre, +5V East (next to Pololu). Never put a WAGO on top of the battery.\n"
             "5. Nearly 25 mm of open bend room sits above the entries; a strip of tape or dab of hot glue holds them in place.",
             ORANGE_BG, ORANGE, hsize=21, bsize=18, spacing=10)


# ---------------------------------------------------------------------------
# docs/schematics/cable_map.png
# ---------------------------------------------------------------------------
class OpenMap:
    """Maps lid/base mm coordinates into an open-flat (180°) inside view: lid above, base below."""

    def __init__(self, cx, yh, s, gap_mm=9.0):
        self.cx, self.yh, self.s, self.g = cx, yh, s, gap_mm

    def lid(self, x, y):
        return (self.cx + x * self.s, self.yh - (self.g + (72.0 - y)) * self.s)

    def base(self, x, y):
        return (self.cx + x * self.s, self.yh + (self.g + (72.0 - y)) * self.s)

    def lid_box(self, x0, x1, y0, y1):
        a, b = self.lid(x0, y0), self.lid(x1, y1)
        return [min(a[0], b[0]), min(a[1], b[1]), max(a[0], b[0]), max(a[1], b[1])]

    def base_box(self, x0, x1, y0, y1):
        a, b = self.base(x0, y0), self.base(x1, y1)
        return [min(a[0], b[0]), min(a[1], b[1]), max(a[0], b[0]), max(a[1], b[1])]


def ghost(d, box, label, col="#94A3B8", fs=15, fill=None):
    if fill:
        d.rounded_rectangle(box, radius=8, fill=fill)
    dashed_rect(d, box, col, 2)
    if label:
        d.text(((box[0] + box[2]) / 2, (box[1] + box[3]) / 2), label, font=font(fs, True), fill=col, anchor="mm", align="center")


def draw_open_clamshell(d, M):
    s = M.s
    d.rounded_rectangle(M.lid_box(-53, 53, -72, 65.05), radius=int(12 * s), fill="#FBF3EE", outline=TERRA, width=5)
    d.rounded_rectangle(M.base_box(-53, 53, -72, 72), radius=int(12 * s), fill="#FBF3EE", outline=TERRA, width=5)
    hb = [M.cx - 50 * s, M.yh - M.g * s + 2, M.cx + 50 * s, M.yh + M.g * s - 2]
    d.rounded_rectangle(hb, radius=int(6 * s), fill="#EDE4DC", outline=ESPRESSO, width=4)
    d.text((M.cx - 51 * s - 10, M.yh), "HINGE", font=font(16, True), fill=ESPRESSO, anchor="rm")
    ghost(d, M.lid_box(-38.64, 38.64, -63.4, 2.4), "", "#64748B", 16, fill="#F1F5F9")
    d.text(M.lid(-28, -22), "Main\ndisplay", font=font(15, True), fill="#64748B", anchor="mm", align="center")
    ghost(d, M.lid_box(-31.75, 31.75, 3.86, 59.74), "", "#64748B", 16, fill="#F1F5F9")
    d.text(M.lid(-24, 30), "Memory\ndisplay", font=font(15, True), fill="#64748B", anchor="mm", align="center")
    ghost(d, M.lid_box(-12.5, 12.5, -66.7, -42.9), "Camera", "#B45309", 14)
    cx, cy = M.lid(33.5, -53.5)
    d.ellipse([cx - 7 * s, cy - 7 * s, cx + 7 * s, cy + 7 * s], fill="#DCFCE7", outline=MIC_COL, width=4)
    d.text((cx, cy), "MIC", font=font(13, True), fill=MIC_COL, anchor="mm")
    lc = GEO["lid_conv"]
    ghost(d, M.lid_box(lc[0], lc[1], lc[2], lc[3]), "Top\nadapter", FFC_COL, 13, fill="#DBEAFE")
    for rid, col in [("dsi", "#FDBA74"), ("csi", "#FCA5A5")]:
        b = GEO["slack"][rid]
        d.rectangle(M.lid_box(b[0], b[1], b[2], b[3]), outline=col, width=3)
    bp = GEO["base_parts"]

    def bb(k):
        v = bp[k]
        return M.base_box(v[0], v[1], v[2], v[3])
    ghost(d, bb("pi5"), "", "#4D7C0F", 13, fill="#ECFCCB")
    d.text(M.base(-22, 30), "Pi 5", font=font(20, True), fill="#3F6212", anchor="mm")
    ghost(d, bb("gpio"), "", "#111827", 11, fill="#D1D5DB")
    gx, gy = M.base(-31, 62.5)
    d.text((gx, gy), "40-pin GPIO (pin 1 West)", font=font(12, True), fill="#111827", anchor="mm")
    for k, col in (("usb2", "#2E3238"), ("usb3_blue", "#1967D2"), ("eth", "#9BA2AE")):
        v = bp[k]
        d.rectangle(M.base_box(v[1] - 17.0, v[1], v[2], v[3]), fill=col, outline="#111", width=2)
    fv = bp["fitplus"]
    d.rounded_rectangle(M.base_box(bp["usb3_blue"][1], fv[1], fv[2] + 3.0, fv[3] - 3.0), radius=6, fill="#2A303B", outline="#38BDF8", width=3)
    fx, fy = M.base(54.5, (fv[2] + fv[3]) / 2)
    d.text((fx, fy), "USB\ndrive", font=font(12, True), fill="#1967D2", anchor="lm")
    my = bp["mipi_y"]
    ment = GEO.get("mipi_entry", {})
    for rid in ("dsi", "csi"):
        if rid in ment:
            mx = ment[rid][0]
            d.rectangle(M.base_box(mx - 1.4, mx + 1.4, my[0], my[1]), fill="#F5F0E6", outline="#111", width=2)
    bc = GEO["base_conv"]
    ghost(d, M.base_box(bc[0], bc[1], bc[2], bc[3]), "", FFC_COL, 13, fill="#DBEAFE")
    lab_xy = M.base(55.0, 52.0)
    dashed_line(d, M.base(bc[1], 52.0), (lab_xy[0] - 4, lab_xy[1]), FFC_COL, 2, 6, 4)
    d.text(lab_xy, "Bottom\nadapter", font=font(12, True), fill=FFC_COL, anchor="lm")
    ghost(d, bb("battery"), "Battery #5035", "#1D4ED8", 15)
    ghost(d, bb("pololu"), "Pololu", "#0F766E", 13)
    ghost(d, bb("wago_l"), "WAGO", "#57534E", 11)
    ghost(d, bb("wago_r"), "WAGO", "#57534E", 11)
    ghost(d, bb("gps"), "GPS", "#B45309", 13)
    ghost(d, bb("speaker_deck"), "Speaker", "#7C3AED", 13)
    ghost(d, bb("dpad_5j"), "05j D-pad", "#6B7280", 13)
    ghost(d, bb("action_5i"), "05i action", "#6B7280", 13)
    d.rectangle(bb("switch_ss12"), fill=PWR_COL)


def ribbon_pts(M, rib_id):
    g = GEO[rib_id]
    return [M.lid(x, y) for x, y in g["lid"]] + [M.base(x, y) for x, y in g["base"]]


RIBBON_LABELS = {
    "dsi": ("Main display DSI ribbon", f"Waveshare 3.5-inch DSI (15-pin) → Pi 5 {RT['dsi_port']} (22-pin)"),
    "csi": ("Camera CSI ribbon", f"Camera Module 3 (15-pin) → Pi 5 {RT['csi_port']} (22-pin)"),
    "ffc": ("Lid I/O ribbon (12-pin FFC)", "Top (lid) adapter → bottom (base) adapter"),
}
WIRE_LABELS = {
    "sharp": "Memory display → top (lid) adapter",
    "mic": "INMP441 mic → top (lid) adapter",
    "baseconv": "Bottom (base) adapter → Pi 5 header",
    "dpad": "05j D-pad switches → GPIO + button WAGO",
    "action": "05i action-button switches → GPIO + button WAGO",
    "gps": "GPS breakout → GPIO (UART0)",
    "jewel": "#2226 NeoPixel Jewel → pins 36, 20 + +5V WAGO",
    "spk": "#3885 speaker → pins 33, 39 + +5V WAGO",
    "chg": "#4755 GND → GND WAGO lever 1",
    "vin": "#4755 BATT+ → Pololu VIN (direct)",
    "boostin_pos": "Pololu VOUT → +5V WAGO lever 1",
    "boostin_neg": "Pololu GND → GND WAGO lever 2",
    "boostout_5v": "+5V WAGO lever 2 → Pi pins 2 and 4",
    "boostout_gnd": "GND WAGO lever 3 → Pi pins 6 and 9",
    "switch": "SS12D00 switch → Pololu EN + GND WAGO",
}


def make_cable_map():
    wires = CAB["wires"]
    W = 2400
    H = max(1640, 940 + 52 * (len(wires) - 1) + 96)
    img, d = new_canvas("WIRING", "Cable map · every ribbon and wire, with lengths",
                        "Open clamshell, inside view: lid on top, hinge in the middle, base below. Displays are drawn as outlines.", w=W, h=H)
    d.rounded_rectangle([40, 156, 880, H - 30], radius=24, fill=CARD, outline=LINE, width=3)
    M = OpenMap(cx=470, yh=880 + (H - 1640) // 2, s=4.6)
    draw_open_clamshell(d, M)
    d.line([M.lid(x, y) for x, y in GEO["mic_wires"]["lid"]], fill=MIC_COL, width=6, joint="curve")
    d.line([M.lid(x, y) for x, y in GEO["sharp_wires"]["lid"]], fill=WIRE_COL, width=5, joint="curve")
    for pts, col in [
        ([(-30, -6), (-46, -2), (-46.5, 26), (-40, 52), (-35, 56)], "#0E7A4B"),
        ([(30, -6), (46, 2), (46, 30), (20, 50), (5, 56)], "#0E7A4B"),
        ([(-38, 22.7), (-38, 40), (-28, 56)], "#B45309"),
        ([(-14, 46), (-14, 56)], "#7C3AED"),
        (GEO["base_wires"]["base"], FFC_COL),
        ([(40, -4), (36, 2.0), (-47.5, 2.0), (-47.5, 52.0), (-40.5, 55.5)], PWR_COL),
    ]:
        d.line([M.base(x, y) for x, y in pts], fill=col, width=5, joint="curve")
    for rid, col in [("csi", CSI_COL), ("dsi", DSI_COL), ("ffc", FFC_COL)]:
        ribbon(d, ribbon_pts(M, rid), max(10, RIB[rid]["width_mm"] * M.s * 0.55), col)

    def callout(xy, txt, col, dx, dy):
        x, y = xy
        tx, ty = x + dx, y + dy
        d.line([(x, y), (tx, ty)], fill=col, width=3)
        f = font(18, True)
        tw = text_w(txt, f)
        bx0 = tx - tw - 20 if dx < 0 else tx
        d.rounded_rectangle([bx0, ty - 18, bx0 + tw + 20, ty + 18], radius=9, fill=col)
        d.text((bx0 + 10, ty), txt, font=f, fill="#FFFFFF", anchor="lm")
    callout(M.lid(-23.6, -10), f"DSI {RIB['dsi']['stock_mm']} mm", DSI_COL, -110, -40)
    callout(M.lid(0, -20), f"CSI {RIB['csi']['stock_mm']} mm", CSI_COL, 190, 40)
    callout(M.lid(32.5, 50), f"12-pin FFC {RIB['ffc']['stock_mm']} mm", FFC_COL, 60, 60)
    callout(M.lid(48.4, -40), f"Mic {MIC} mm", MIC_COL, 30, -45)
    me = GEO.get("mipi_entry", {}).get("csi", [16.4, 19.75])
    callout(M.base(me[0], me[1]), f"DSI → {RT['dsi_port']} · CSI → {RT['csi_port'][-1]}", "#111827", 60, 44)

    X0 = 910
    d.rounded_rectangle([X0, 156, W - 40, 790], radius=24, fill=CARD, outline=LINE, width=3)
    d.text((X0 + 30, 196), "1 · The 3 hinge ribbons: routed path vs stock length", font=font(26, True), fill=INK, anchor="lm")
    bar_x0, bar_x1 = X0 + 330, W - 110
    pxmm = (bar_x1 - bar_x0) / 320.0
    for t in range(0, 321, 50):
        x = bar_x0 + t * pxmm
        d.line([(x, 236), (x, 700)], fill="#ECE9E1", width=2)
        d.text((x, 228), f"{t}", font=font(14), fill=MUTED, anchor="mb")
    yy = 268
    for rid, col in [("dsi", DSI_COL), ("csi", CSI_COL), ("ffc", FFC_COL)]:
        r = RIB[rid]
        name, route = RIBBON_LABELS[rid]
        d.text((X0 + 30, yy + 18), name, font=font(20, True), fill=col, anchor="lm")
        block(d, (X0 + 30, yy + 38), route, font(14), MUTED, 290, spacing=4)
        x = bar_x0
        for i, (_lab, mm) in enumerate(r["path"]):
            w = mm * pxmm
            d.rectangle([x, yy + 6, x + w, yy + 42], fill=col if i % 2 == 0 else "#FFFFFF", outline=col, width=2)
            x += w
        routed, stock = r["routed_mm"], r["stock_mm"]
        sx = bar_x0 + stock * pxmm
        d.rectangle([x, yy + 18, sx, yy + 30], fill="#E5E7EB", outline="#9CA3AF")
        d.line([(sx, yy - 4), (sx, yy + 52)], fill=GREEN, width=5)
        d.text((sx + 6, yy + 4), f"stock {stock}", font=font(16, True), fill=GREEN, anchor="la")
        slack_where = {"dsi": "lies loose in the lid", "csi": "lies loose in the lid", "ffc": "lies loose next to the top adapter"}[rid]
        d.text((bar_x0, yy + 62), f"routed {routed} mm  ·  spare {stock - routed} mm {slack_where}", font=font(16, True), fill=INK, anchor="la")
        if rid == "dsi":
            x200 = bar_x0 + 200 * pxmm
            d.line([(x200, yy - 4), (x200, yy + 52)], fill=RED, width=5)
            d.text((x200 - 6, yy - 6), "200 mm: too short", font=font(15, True), fill=RED, anchor="rb")
        yy += 140
    side = "East (mic) side" if RT["screen_conn_side"] == "right" else "West side"
    block(d, (X0 + 30, yy - 6),
          f"Why the display ribbon is 300 mm: it leaves the edge of the 3.5-inch display (the lid's {side}), runs down the lid "
          f"into the hinge's {RT['dsi_lane']} lane, loops the barrel and drops to "
          f"{RT['dsi_port']}: {RIB['dsi']['routed_mm']} mm. A 200 mm cable is {RIB['dsi']['routed_mm'] - 200} mm short.",
          font(17), RED, W - 40 - X0 - 60, spacing=7)
    d.text((X0 + 30, 760), "Nothing is folded: the map shows the CAD's nominal routes, and the spare length of each ribbon lies loose.",
           font=font(16, True), fill=MUTED, anchor="lm")

    d.rounded_rectangle([X0, 810, W - 40, H - 30], radius=24, fill=CARD, outline=LINE, width=3)
    d.text((X0 + 30, 850), "2 · Pre-cut wire list (cut, label with tape, bag per group)", font=font(26, True), fill=INK, anchor="lm")
    cols = [X0 + 30, X0 + 270, X0 + 880, X0 + 1060, X0 + 1180]
    for cxp, h in zip(cols, ["Group", "Run", "Qty × length", "Inch", "AWG"]):
        d.text((cxp, 896), h, font=font(15, True, mono=True), fill=MUTED, anchor="lm")
    ty = 940
    for w_ in wires:
        d.line([(X0 + 24, ty - 24), (W - 64, ty - 24)], fill="#EEEAE2", width=1)
        name = WIRE_LABELS.get(w_["id"], w_["name"].replace("->", "→"))
        d.text((cols[0], ty), w_["group"], font=font(16, True), fill=INK, anchor="lm")
        d.text((cols[1], ty), name, font=font(16), fill=INK, anchor="lm")
        d.text((cols[2], ty), f"{w_['count']} × {w_['mm']} mm", font=font(17, True, mono=True), fill=INK, anchor="lm")
        d.text((cols[3], ty), f"{inch(w_['mm'])}\"", font=font(16, False, mono=True), fill=MUTED, anchor="lm")
        d.text((cols[4], ty), w_["awg"], font=font(16, False, mono=True), fill=MUTED, anchor="lm")
        ty += 52
    save(img, SCHEMATICS, "cable_map.png")


# ---------------------------------------------------------------------------
# docs/assembly/diagrams/lid_ribbon_layout.png
# ---------------------------------------------------------------------------
def make_lid_ribbon_layout():
    W, H = 2400, 1500
    g = GEO
    img, d = new_canvas("ASSEMBLY", "Lid ribbon layout · loose ribbons, hinge lanes, nothing folded",
                        "Lengths from the CAD cable-routing export. The lid has no ribbon guides: the drawn paths are nominal, yours will lie a little differently.",
                        w=W, h=H)
    card(d, [40, 156, 780, H - 30], "A · Rules for the three ribbons", tsize=21)
    yy = 232
    yy = note_box(d, [70, yy, 750, None], "Nothing is folded",
                  "- Plug each ribbon in and let it lie where it lands.\n"
                  "- The spare length stays loose in the lid. Do not crease it flat.\n"
                  "- A strip of tape or a dab of hot glue is fine to keep a ribbon off a screw boss.",
                  GREEN_BG, GREEN, hsize=19, bsize=17, spacing=7) + 16
    conn = ("its right edge seen from the back" if RT["screen_conn_side"] == "right" else "its left side when the display faces you")
    yy = note_box(d, [70, yy, 750, None], "Which ribbon goes where",
                  f"- Display ribbon: from the 15-pin connector on the main display ({conn}) to the hinge's {RT['dsi_lane']} lane.\n"
                  f"- Camera ribbon: from the camera at the far end of the lid to the hinge's {RT['csi_lane']} lane.\n"
                  f"- 12-pin FFC: from the top adapter, tucked under the {'camera' if RT['ffc_under'] == 'CSI' else 'display'} ribbon.\n"
                  "- The display and camera ribbons never cross.",
                  BLUE_BG, BLUE, hsize=19, bsize=17, spacing=7) + 16
    yy = note_box(d, [70, yy, 750, None], "Keep clear",
                  "- No ribbon over a screw boss or a sharp board corner.\n"
                  "- No twist between the two ends of a ribbon.\n"
                  "- Nothing in the hinge pinch line: all three ribbons leave through the open trough of 07b.",
                  AMBER_BG, AMBER, hsize=19, bsize=17, spacing=7) + 16
    note_box(d, [70, yy, 750, None], "Not test-fitted yet",
             "This layout is checked in CAD. The last printed prototype had ribbon guides and a different display "
             "orientation, so treat the drawn paths as a starting point.",
             GREY_BG, "#374151", hsize=19, bsize=17, spacing=7)

    card(d, [800, 156, 1640, H - 30], "B · Whole lid (inside view, hinge at the bottom)", tsize=21)
    s_ = 6.9
    cx = 1220

    def L(x, y):
        return (cx + x * s_, 250 + (y + 72.0) * s_)

    def LB(b):
        a1, a2 = L(b[0], b[2]), L(b[1], b[3])
        return [min(a1[0], a2[0]), min(a1[1], a2[1]), max(a1[0], a2[0]), max(a1[1], a2[1])]
    d.rounded_rectangle(LB([-53, 53, -72, 65.05]), radius=int(12 * s_), fill="#FBF3EE", outline=TERRA, width=6)
    dashed_rect(d, LB([-38.64, 38.64, -63.4, 2.4]), "#64748B", 3)
    d.text(L(-26, -50), "Main display\n(4× M2.5×5\noutside → in)", font=font(14, True), fill="#64748B", anchor="mm", align="center")
    dashed_rect(d, LB([-31.75, 31.75, 3.86, 59.74]), "#64748B", 3)
    d.text(L(-41, 8), "Memory\ndisplay\n(outline)", font=font(15, True), fill="#64748B", anchor="mm", align="center")
    cam = LB([-12.5, 12.5, -66.7, -42.9])
    d.rounded_rectangle(cam, radius=8, fill="#14532D", outline="#B45309", width=3)
    d.multiline_text(((cam[0] + cam[2]) / 2, (cam[1] + cam[3]) / 2), "06_camera_ring first\n(flange down),\nthen camera\n4× M2×3",
                     font=font(13, True), fill="#FFF", anchor="mm", align="center", spacing=4)
    lc = LB(g["lid_conv"])
    d.rounded_rectangle(lc, radius=8, outline=FFC_COL, width=4)
    d.line([L(x, y) for x, y in g["mic_wires"]["lid"]], fill=MIC_COL, width=7, joint="curve")
    mx, my = L(33.5, -53.5)
    d.ellipse([mx - 7 * s_, my - 7 * s_, mx + 7 * s_, my + 7 * s_], fill="#14532D", outline=MIC_COL, width=4)
    d.text((mx, my), "Mic", font=font(14, True), fill="#FFF", anchor="mm")
    d.line([L(x, y) for x, y in g["sharp_wires"]["lid"]], fill=WIRE_COL, width=6, joint="curve")
    ribbon(d, [L(x, y) for x, y in g["csi"]["lid"]], RIB["csi"]["width_mm"] * s_ * 0.6, CSI_COL)
    ribbon(d, [L(x, y) for x, y in g["ffc"]["lid"]], RIB["ffc"]["width_mm"] * s_ * 0.8, FFC_COL)
    ribbon(d, [L(x, y) for x, y in g["dsi"]["lid"]], RIB["dsi"]["width_mm"] * s_ * 0.6, DSI_COL)
    ly = L(0, 65.05)[1]
    for rid, col, yo in [("dsi", DSI_COL, 8), ("csi", CSI_COL, 8), ("ffc", FFC_COL, 34)]:
        x0_, x1_ = g["hinge_lanes"][rid]
        d.rectangle([L(x0_, 0)[0], ly + yo, L(x1_, 0)[0], ly + yo + 20], fill=col, outline="#111")
    pill(d, (lc[0] + 8, lc[1] + 20), "Top adapter (12-pin)", FFC_COL, fs=13, pad=6)
    d.text((cx, ly + 78), f"Hinge: display {RT['dsi_lane']} lane · camera {RT['csi_lane']} lane · FFC tucked under the {'camera' if RT['ffc_under'] == 'CSI' else 'display'} ribbon",
           font=font(17, True), fill=INK, anchor="mm")
    d.text((cx, ly + 130), "Drawn paths are the CAD's nominal routes. Spare length lies loose.", font=font(16, True), fill=MUTED, anchor="mm")

    card(d, [1660, 156, W - 40, H - 30], "C · Order: camera, mic, display screws, ribbons", tsize=21)
    rows = [
        (CSI_COL, f"1 · Camera ring, Camera Module 3 + camera ribbon {RIB['csi']['stock_mm']} mm",
         f"Drop 06_camera_ring in from the inside first (flange down), then the camera with 4× M2×3 screws "
         f"(never longer: the blind bores are 2.0 mm deep). Lead the ribbon to the {RT['csi_lane']} lane; about "
         f"{RIB['csi']['stock_mm'] - RIB['csi']['routed_mm']} mm stays spare."),
        (FFC_COL, f"2 · FFC {RIB['ffc']['stock_mm']} mm B-type · routed {RIB['ffc']['routed_mm']} mm",
         f"Adapter ZIF faces the hinge. The spare {RIB['ffc']['stock_mm'] - RIB['ffc']['routed_mm']} mm lies loose next to the "
         f"adapter; the ribbon leaves tucked under the {'camera' if RT['ffc_under'] == 'CSI' else 'display'} ribbon."),
        (DSI_COL, f"3 · Main display (4× M2.5×5 outside → in) + display ribbon {RIB['dsi']['stock_mm']} mm",
         f"Mount the display upright. Drive 4× M2.5×5 from outside through the rear lid counterbores into the display's "
         f"own standoffs. Lead the ribbon to the {RT['dsi_lane']} lane."),
        (MIC_COL, "4 · Mic (hot glue or 2× M2.5×4) · memory display (4× M2.5×4)",
         f"The INMP441 drops into its cup in the top edge, flat sound port out. Hold it with hot glue or with 05p_mic_retainer; "
         f"{MIC} mm leads run along the East wall. Memory display on 04_lid_front_bezel with 4× M2.5×4 (never M2.5×5) and "
         f"5 × {SH} mm wires to the top adapter."),
    ]
    yy = 232
    f_body = font(17)
    for col, head, body in rows:
        txt = wrap(d, body, f_body, W - 70 - 1730 - 24)
        nl = txt.count("\n") + 1
        hh = 64 + 27 * nl
        d.rounded_rectangle([1690, yy, W - 70, yy + hh], radius=16, fill=BG, outline=col, width=4)
        d.rectangle([1690, yy + 10, 1708, yy + hh - 10], fill=col)
        d.text((1730, yy + 28), head, font=font(17, True), fill=col, anchor="lm")
        d.multiline_text((1730, yy + 52), txt, font=f_body, fill=INK, spacing=6)
        yy += hh + 14
    yy = note_box(d, [1690, yy, W - 70, None], "Dry-fit, then close the lid",
                  "- Plug both ends of every ribbon first: no twist, nothing over a screw boss or board corner.\n"
                  "- 04_lid_front_bezel registers on its 1.35 mm tongue and clicks flush on 4 snap latches "
                  "(pry notch at the top). The 4 corner screws go in at Step 10.",
                  AMBER_BG, AMBER, hsize=19, bsize=17, spacing=7) + 14
    rib_lines = []
    for rid, nm in (("dsi", "DSI"), ("csi", "CSI"), ("ffc", "FFC")):
        r = RIB[rid]
        rib_lines.append(f"{nm}  {r['stock_mm']} × {r['width_mm']:g} mm  routed {r['routed_mm']}  spare {r['stock_mm'] - r['routed_mm']}")
    note_box(d, [1690, yy, W - 70, None], "Ribbon lengths (mm)",
             "Stock length, nominal routed length and the spare that lies loose:", GREY_BG, "#374151",
             hsize=19, bsize=17, spacing=7, mono=rib_lines)
    save(img, ASSEMBLY, "lid_ribbon_layout.png")


# ---------------------------------------------------------------------------
# docs/assembly/diagrams/hinge_ribbon_routing.png
# ---------------------------------------------------------------------------
def make_hinge_ribbon_routing():
    img, d = new_canvas("ASSEMBLY", f"Epoxy-potted click hinge · ribbon lay-in (CSI {RT['csi_lane']}, DSI {RT['dsi_lane']}), 07c cap and closure",
                        "Two-part epoxy in 07b + right 07a (PLA 100% solid) · 4.5 mm tenons in tub mortises · split steel sleeve on left · 07c at 172° stop.")
    card(d, [40, 156, 2160, 1316])
    d.text((1100, 206), "Front view of the hinge spine (looking at the open device)", font=font(23, True), fill=INK, anchor="mm")
    x0, x1 = 150, 2050
    y0, y1 = 270, 620
    d.rounded_rectangle([x0, y0, x1, y1], radius=60, fill="#EDE4DC", outline=ESPRESSO, width=6)
    d.rounded_rectangle([x0 + 20, y0 + 30, x0 + 300, y1 - 30], radius=40, fill=ESPRESSO)
    d.text((x0 + 160, (y0 + y1) / 2), "07a left knuckle\nsplit steel sleeve\nlight press, no glue\n4.5 mm tenon under",
           font=font(18, True), fill="#FFF", anchor="mm", align="center", spacing=6)
    d.rounded_rectangle([x1 - 300, y0 + 30, x1 - 20, y1 - 30], radius=40, fill=ESPRESSO)
    d.text((x1 - 160, (y0 + y1) / 2), "07a right knuckle\n0° (V-notch) or 90°\nkey potted in epoxy\n4.5 mm tenon under",
           font=font(18, True), fill="#FFF", anchor="mm", align="center", spacing=6)
    tx0, tx1 = x0 + 340, x1 - 340
    lanes = GEO["hinge_lanes"]
    lo = min(v[0] for v in lanes.values())
    hi = max(v[1] for v in lanes.values())
    pxmm = (tx1 - tx0) / (hi - lo)
    d.rounded_rectangle([tx0 - 10, y0 + 40, tx1 + 10, y1 - 40], radius=30, fill="#FFFFFF", outline="#8A7F74", width=3)
    for rid, col in [("dsi", DSI_COL), ("csi", CSI_COL), ("ffc", FFC_COL)]:
        a, b = lanes[rid]
        X0, X1 = tx0 + (a - lo) * pxmm, tx0 + (b - lo) * pxmm
        if rid == "ffc":
            d.rounded_rectangle([X0 + 4, y1 - 146, X1 - 4, y1 - 94], radius=8, fill=col, outline="#FFF", width=3)
            d.text(((X0 + X1) / 2, y1 - 120), f"FFC {RIB['ffc']['stock_mm']} under the {RT['ffc_under']}", font=font(14, True), fill="#FFF", anchor="mm")
            continue
        d.rounded_rectangle([X0 + 4, y0 + 82, X1 - 4, y1 - 90], radius=10, fill=col, outline="#111", width=2)
        r = RIB[rid]
        d.text(((X0 + X1) / 2, y0 + 116), rid.upper(), font=font(22, True), fill="#FFF", anchor="mm")
        d.text(((X0 + X1) / 2, y0 + 148), f"{r['stock_mm']} mm", font=font(18, True), fill="#FFF", anchor="mm")
        d.text(((X0 + X1) / 2, y0 + 176), f"{r['width_mm']:g} mm wide · routed {r['routed_mm']} mm", font=font(15), fill="#FFF", anchor="mm")
    d.text(((tx0 + tx1) / 2, y1 - 62), f"07b open trough (lanes {lo:g} to +{hi:g} mm) · cartridge potted to built-in stop · 172° hard open stop",
           font=font(16, True), fill=INK, anchor="mm")
    steps = [
        ("1 · Epoxy hinge into mortises",
         "1. Dry-fit 07b + 0° or 90° right 07a so the lid closes flat.\n"
         "2. Wipe petroleum jelly on the spinning seam. Pot cartridge into 07b (to stop) and key into right 07a with two-part epoxy.\n"
         "3. Bolt 07b to lid; dry-press sleeve + left 07a.\n"
         "4. Lower both 4.5 mm tenons into the tub mortises, bolt 07a, close lid and cure fully before cycling.",
         "2× M2.5×6 (07b → lid) · 2× M2.5×6/8 (07a → tub)", BG, INK),
        ("2 · Lay-in, tape and 07c cap",
         f"1. Lay the ribbons in the open 07b trough: display {RT['dsi_lane']}, camera {RT['csi_lane']}, FFC under the {'camera' if RT['ffc_under'] == 'CSI' else 'display'} ribbon.\n"
         f"2. Plug in: display → {RT['dsi_port']}, camera → {RT['csi_port']}, FFC → bottom adapter.\n"
         "3. Bridge the loop with 2 cloth-tape strips (40 × 12 mm).\n"
         "4. Swing 0° → 172° five times: nothing should tug.\n"
         "5. At the 172° stop, fit 07c over the trough.",
         "2× M2×5 (07c → 07b, at 172° stop)", GREEN_BG, GREEN),
        ("3 · Snap-fit closure",
         "1. Lid: press 04 onto 03 along the 1.35 mm self-aligning tongue until its 4 snap latches click.\n"
         "2. Base: press 02 onto 01 the same way (6 snap latches).\n"
         "3. Check that the seams sit flush all round.\n"
         "4. Use a round-shaft PH0/PH1 driver ≥40 mm long for the 4 deep tub-floor screws.\n"
         "5. The lid clicks open and stops cleanly at 172°.",
         "Then 8× M2.5×6 corner screws: 4 lid + 4 tub", BLUE_BG, BLUE),
    ]
    bx = 100
    for h_, b_, screws, bg, fg in steps:
        d.rounded_rectangle([bx, 680, bx + 632, 1270], radius=22, fill=bg, outline=fg, width=3)
        d.text((bx + 30, 726), h_, font=font(23, True), fill=fg, anchor="lm")
        block(d, (bx + 30, 772), b_, font(20), INK, 572, spacing=12)
        d.line([(bx + 30, 1196), (bx + 602, 1196)], fill=fg, width=2)
        d.text((bx + 30, 1230), screws, font=font(18, True), fill=fg, anchor="lm")
        bx += 684
    save(img, ASSEMBLY, "hinge_ribbon_routing.png")


# ---------------------------------------------------------------------------
# docs/assembly/diagrams/pi5_ribbons.png
# ---------------------------------------------------------------------------
def make_pi5_ribbons():
    img, d = new_canvas("ASSEMBLY", "Pi 5 ports and ribbons · USB drive, DSI display and Camera Module 3",
                        f"Display ribbon → {RT['dsi_port']}, camera ribbon → {RT['csi_port']}, on the bench and in the case. Both are 300 mm 22-pin to 15-pin cables.")
    card(d, [40, 156, 1290, 1316], "1. Top-down view (keep the power off while seating ribbons)", tsize=22)
    ports = draw_pi5_board(d, 155, 260, show_usb_drive=True)
    dsi_xy, csi_xy = ports[RT["dsi_port"]], ports[RT["csi_port"]]
    # The box under each slot sits on the side its ribbon leaves the Pi, so the two ribbons never cross.
    disp_left = dsi_xy[0] < csi_xy[0]
    cx0, cy0, cw, ch = (800 if disp_left else 120), 890, 450, 330
    d.rounded_rectangle([cx0, cy0, cx0 + cw, cy0 + ch], radius=18, fill=PCB_GREEN, outline=CSI_COL, width=5)
    d.ellipse([cx0 + cw // 2 - 44, cy0 + 54, cx0 + cw // 2 + 44, cy0 + 142], fill="#181A20", outline="#CBD5E1", width=4)
    d.ellipse([cx0 + cw // 2 - 20, cy0 + 78, cx0 + cw // 2 + 20, cy0 + 118], fill="#1D4ED8")
    d.text((cx0 + cw // 2, cy0 + 188), "Pi Camera Module 3", font=font(22, True), fill="#FFF", anchor="mm")
    d.text((cx0 + cw // 2, cy0 + 226), "300 mm CAMERA cable (22 → 15-pin)", font=font(17, True), fill="#FDBA74", anchor="mm")
    d.text((cx0 + cw // 2, cy0 + 262), "15-pin end: contacts face the green board", font=font(17, True), fill="#FDE047", anchor="mm")
    cam_conn = (cx0 + cw // 2, cy0 - 16)
    d.rounded_rectangle([cam_conn[0] - 52, cy0 - 16, cam_conn[0] + 52, cy0 + 20], radius=5, fill="#F2EDE2", outline="#111", width=3)
    sx0, sy0, sw, sh = (100 if disp_left else 700), 870, 520, 370
    d.rounded_rectangle([sx0, sy0, sx0 + sw, sy0 + sh], radius=20, fill="#1E293B", outline=DSI_COL, width=5)
    d.rounded_rectangle([sx0 + 34, sy0 + 34, sx0 + sw - 34, sy0 + sh - 84], radius=10, fill="#0F172A", outline="#475569", width=2)
    d.multiline_text((sx0 + sw // 2, sy0 + 140), "Waveshare 3.5-inch DSI touchscreen\n(main display)\n300 mm DISPLAY cable",
                     font=font(20, True), fill="#FFF", align="center", anchor="mm", spacing=8)
    d.text((sx0 + sw // 2, sy0 + sh - 42), "15-pin connector on the left edge (seen from the front)", font=font(16, True), fill="#FDBA74", anchor="mm")
    d.rounded_rectangle([sx0 - 18, sy0 + 110, sx0 + 18, sy0 + 220], radius=5, fill="#F2EDE2", outline="#111", width=3)
    stub = 757
    if dsi_xy[0] > csi_xy[0]:   # case layout: display port is the right-hand connector
        d.line([(dsi_xy[0], dsi_xy[1]), (dsi_xy[0], 1040), (sx0 - 18, 1040)], fill=DSI_COL, width=15, joint="curve")
        d.line([(csi_xy[0], csi_xy[1]), (csi_xy[0], 830), (cam_conn[0], 830), (cam_conn[0], cy0 - 16)], fill=CSI_COL, width=15, joint="curve")
        pill(d, (dsi_xy[0] + 18, 800), f"{RT['dsi_port']} → display (DSI)", DSI_COL, fs=16)
        pill(d, (cam_conn[0] - 40, 806), f"{RT['csi_port']} → camera (CSI)", CSI_COL, fs=16, anchor="m")
    else:
        d.line([(dsi_xy[0], dsi_xy[1]), (dsi_xy[0], 780), (62, 780), (62, sy0 + 165), (sx0 - 18, sy0 + 165)], fill=DSI_COL, width=15, joint="curve")
        d.line([(csi_xy[0], csi_xy[1]), (csi_xy[0], 830), (cam_conn[0], 830), (cam_conn[0], cy0 - 16)], fill=CSI_COL, width=15, joint="curve")
        pill(d, (90, 742), f"{RT['dsi_port']} → display (DSI)", DSI_COL, fs=16)
        pill(d, (cam_conn[0] - 40, 806), f"{RT['csi_port']} → camera (CSI)", CSI_COL, fs=16, anchor="m")
    _ = stub

    card(d, [1326, 156, 2160, 1316], "2. Fit and ribbon orientation", tsize=22)
    y = 236
    y = note_box(d, [1356, y, 2130, None], "A. Samsung FIT Plus (MUF-64AB · 23.6 × 18.8 × 7.3 mm)",
                 "- Plug into the lower port of the middle (blue USB 3.0) stack.\n"
                 "- It stays fully inside the tub; no extension cable.", BLUE_BG, BLUE, hsize=19, bsize=18, spacing=10) + 28
    cfg = ["dtoverlay=waveshare_35DSI,35E" if RT["dsi_overlay"] == "dsi1" else f"dtoverlay=waveshare_35DSI,35E,{RT['dsi_overlay']}",
           "camera_auto_detect=1"]
    y = note_box(d, [1356, y, 2130, None], "B. Ribbon slots (/boot/firmware/config.txt)",
                 f"- Display → the slot labelled {RT['dsi_port']} (nearer micro-HDMI). Camera → {RT['csi_port']} (nearer Ethernet).\n"
                 "- Go by the names printed on the board. Same slots on the bench and in the case.\n"
                 "- The setup script writes this line (DSI_PORT=1 rewrites an old one). Screen black? Re-seat the ribbon; the line ending must match the slot.\n"
                 "config.txt needs:",
                 RED_BG, RED, hsize=19, bsize=18, spacing=10, mono=cfg) + 28
    y = note_box(d, [1356, y, 2130, None], "C. At the Pi 5 (narrow 22-pin end)",
                 "- Power off. Lift the dark ZIF latch about 1.5 mm.\n"
                 "- Gold contacts face right, toward the Ethernet and USB ports; the stiffener faces HDMI and USB-C.\n"
                 "- Press the latch down.", ORANGE_BG, ORANGE, hsize=19, bsize=18, spacing=10) + 28
    y = note_box(d, [1356, y, 2130, None], "D. At the display and camera (wide 15-pin end)",
                 "- Display: contacts face up, away from its circuit board. Camera: contacts face down, toward the green board.\n"
                 "- Check the printed DISPLAY / CAMERA label: the two cables have different pinouts.\n"
                 "- Leave the spare length loose in the lid; never crease a ribbon.", GREEN_BG, GREEN, hsize=19, bsize=18, spacing=10) + 28
    note_box(d, [1356, y, 2130, None], "E. Cooler, microSD and a quick check",
             "- Press both Active Cooler push-pins until they click; plug in the fan lead.\n"
             "- The OS microSD slides under the left edge, contacts up.\n"
             "- After boot, the camera should list as imx708:", GREY_BG, "#374151", hsize=19, bsize=18, spacing=10,
             mono=["rpicam-hello --list-cameras"])
    save(img, ASSEMBLY, "pi5_ribbons.png")


DIAGRAMS = {
    "sharp_display_pinout": make_sharp_display_pinout,
    "ffc_adapter_map": make_ffc_adapter_map,
    "audio_pinout": make_audio_pinout,
    "power_ground_distribution": make_power_ground_distribution,
    "gps_buttons_pinout": make_gps_buttons_pinout,
    "power_harness": make_power_harness,
    "cable_map": make_cable_map,
    "pi5_ribbons": make_pi5_ribbons,
    "switch_cradles": make_switch_cradles,
    "lid_ribbon_layout": make_lid_ribbon_layout,
    "hinge_ribbon_routing": make_hinge_ribbon_routing,
}


def main(argv=None):
    global OUT_ROOT
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--out-root", default=REPO_ROOT, help="root that docs/... is written under (default: the repository)")
    ap.add_argument("--only", nargs="*", choices=sorted(DIAGRAMS), help="render only these diagrams")
    args = ap.parse_args(argv)
    OUT_ROOT = os.path.abspath(args.out_root)
    if not CAB.get("cad_synced", True):
        print("note: cable_data is not CAD-synced; lengths come from the hand template in project_data.json")
    for name in args.only or DIAGRAMS:
        DIAGRAMS[name]()


if __name__ == "__main__":
    main()
