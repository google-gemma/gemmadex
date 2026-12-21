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
GemmaDex step-by-step visual assembly manual: builds docs/assembly/step_01.png .. step_14.png.

    python3 docs/tools/build_step_sheets.py            # reuse cached 3D renders when up to date
    python3 docs/tools/build_step_sheets.py --regen    # force the Blender renders

Pages are composed with Pillow (2400 × 1500 px). Steps 07–14 paste orthographic Blender renders made by
render_step_3d.py from the assembled-model GLB (env GEMMADEX_ASSEMBLY_GLB) and the shipped STLs in hardware/stl.
Renders are cached in build/docs/step_renders (env GEMMADEX_BUILD). Blender 5.2.x is found via BLENDER_BIN or PATH.
Requires Pillow (`pip install pillow`).

Soldering-first order (wire and bench-test everything while the shells print):
  Phase 1 · Soldering & bench wiring
    Step 01  Sharp 2.7" memory display & dual 12-pin FFC adapters
    Step 02  Audio: INMP441 microphone & #3885 speaker
    Step 03  Switches & the 05j / 05i switch cradles
    Step 04  Light Gem: #2226 NeoPixel Jewel
    Step 05  5-pin GPS module & u.FL ceramic patch
    Step 06  Power harness: #4755 charger, Pololu 5 V boost, +5V and GND WAGOs
    Step 07  Pi 5 40-pin header map & bench test
  Phase 2 · Shell, lid & hinge
    Step 08  Lower tub & control deck
    Step 09  Upper lid: camera ring, displays, mic & loose ribbons
    Step 10  Click hinge, ribbon lay-in & snap closure
  Phase 3 · Reference
    Step 11  Print plates 1 (Terracotta) & 2 (Creme)
    Step 12  Print plates 3 (hinge set) & 4 (D-pad + cradles)
    Step 13  Pi 5, Active Cooler, microSD & USB drive
    Step 14  Main display & Camera Module 3 ZIF key
"""
import hashlib
import json
import math
import os
import shutil
import subprocess
import sys

from PIL import Image, ImageDraw, ImageFont

TOOLS_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, TOOLS_DIR)
import cable_data  # noqa: E402
import cradle_outline as CO  # noqa: E402
import site_config as S  # noqa: E402

OUT_DIR = S.ASSEMBLY_DIR
RAW_DIR = S.RENDER_DIR
os.makedirs(OUT_DIR, exist_ok=True)
os.makedirs(RAW_DIR, exist_ok=True)

CAB = cable_data.load()
RIB = {r["id"]: r for r in CAB["ribbons"]}
WIR = {w["id"]: w for w in CAB["wires"]}
RT = CAB["routing"]
BASE_GND_PIN = CAB.get("base_gnd_pin", 34)

PAGE_BG = "#F4EFE6"
PANEL_BG = "#FAF7F2"
PANEL_CREAM = "#F0EAE0"
PANEL_LINE = "#E2DACB"
INK = "#1E2022"
MUTED = "#6E6A63"
ACCENT = "#C65D3B"
ACCENT_SOFT = "#F8EDE8"
GREEN = "#2E6F54"
GREEN_SOFT = "#ECF4F0"
BLUE = "#2B5B84"
BLUE_SOFT = "#EDF3F8"
AMBER = "#9A5822"
AMBER_SOFT = "#F8F1E5"
RED = "#B83B2A"
RED_SOFT = "#F9ECEA"
PURPLE = "#6D4C94"
TERRA = "#C65D3B"
CREME = "#F2ECE0"
ESPRESSO = "#3D2B24"
CHARCOAL = "#3A3D42"
PCB_GREEN = "#1F5E3B"
PCB_DARK = "#143D26"
PCB_BLACK = "#1E2229"
PCB_BLUE = "#1B3F73"
PCB_TEAL = "#13685E"
GOLD = "#DFB14B"


def find_blender():
    for cand in (
        os.environ.get("BLENDER_BIN") or "",
        shutil.which("blender") or "",
        "/Applications/Blender.app/Contents/MacOS/Blender",
    ):
        if cand and os.path.exists(cand):
            return cand
    return None


RAW_EXPECTED = [
    "raw_01_pi5_prep.png", "raw_02_bench_ribbons.png",
    "raw_03_plate1.png", "raw_04_plate2.png", "raw_05a_plate3.png", "raw_05b_plate4.png",
    "raw_06_open_routing_3d.png",
    "raw_10a_pack_tub.png", "raw_10b_pack_deck.png",
    "raw_12a_lid_cam_mic.png", "raw_12b_lid_screens_ribbons.png", "raw_12c_ws_rear_screws.png",
    "raw_13a_click_hinge_exploded.png", "raw_13b_ribbon_cap_and_snap_close.png",
]


def ensure_3d_renders(force=False):
    glb_path = S.ASSEMBLY_GLB
    script_p = os.path.join(TOOLS_DIR, "render_step_3d.py")
    inputs = [script_p, glb_path] + [os.path.join(S.STL_DIR, f) for f in sorted(os.listdir(S.STL_DIR)) if f.endswith(".stl")]
    sig_src = "|".join(f"{os.path.basename(p)}:{os.path.getmtime(p):.0f}" for p in inputs if os.path.exists(p))
    sig = hashlib.sha1(sig_src.encode()).hexdigest()[:12]
    stamp_p = os.path.join(RAW_DIR, "_render_sig.txt")
    have_all = all(os.path.exists(os.path.join(RAW_DIR, f)) for f in RAW_EXPECTED)
    if not force and have_all and os.path.exists(stamp_p) and open(stamp_p, encoding="utf-8").read().strip() == sig:
        print(f"[steps] 3D renders up to date in {RAW_DIR}")
        return
    blender = find_blender()
    if not blender or not os.path.exists(glb_path):
        why = "Blender not found (set BLENDER_BIN)" if not blender else f"assembly GLB not found: {glb_path} (set GEMMADEX_ASSEMBLY_GLB)"
        if have_all:
            print(f"[steps] WARNING: {why}; reusing the existing renders in {RAW_DIR}")
            return
        raise SystemExit(f"[steps] cannot render the 3D panels: {why}")
    print(f"[steps] rendering 3D sub-assembly shots via {blender} ...")
    cmd = [blender, "--background", "--python", script_p, "--", glb_path, S.STL_DIR, RAW_DIR]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        print(r.stdout[-2000:])
        print(r.stderr[-2000:])
        raise SystemExit(f"render_step_3d.py failed ({r.returncode})")
    with open(stamp_p, "w", encoding="utf-8") as f:
        f.write(sig)


def save_page(page, num):
    """Write docs/assembly/step_NN.png as plain RGB with no PNG text/metadata chunks."""
    out = Image.new("RGB", page.size)
    out.paste(page.convert("RGB"))
    out.save(os.path.join(OUT_DIR, f"step_{num}.png"), format="PNG", optimize=True)


def font(size: int, bold: bool = False, mono: bool = False):
    if mono:
        cands = [
            "/System/Library/Fonts/Menlo.ttc",
            "/System/Library/Fonts/Supplemental/Courier New Bold.ttf" if bold else "/System/Library/Fonts/Supplemental/Courier New.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf" if bold else "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf",
        ]
    elif bold:
        cands = [
            "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
            "/System/Library/Fonts/Supplemental/Arial Unicode.ttf",
            "/System/Library/Fonts/Helvetica.ttc",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        ]
    else:
        cands = [
            "/System/Library/Fonts/Supplemental/Arial.ttf",
            "/System/Library/Fonts/Supplemental/Arial Unicode.ttf",
            "/System/Library/Fonts/Helvetica.ttc",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        ]
    for p in cands:
        if os.path.exists(p):
            try:
                return ImageFont.truetype(p, size)
            except Exception:
                continue
    return ImageFont.load_default()


def text_w(d, txt, fnt):
    bb = d.textbbox((0, 0), txt, font=fnt)
    return bb[2] - bb[0]


def new_step_page(step_num: str, title: str, subtitle: str, parts_strip=(), w: int = 2400, h: int = 1500):
    img = Image.new("RGBA", (w, h), PAGE_BG)
    d = ImageDraw.Draw(img)

    d.rounded_rectangle([40, 28, 148, 122], radius=20, fill=ACCENT)
    d.text((94, 75), step_num, font=font(48, True), fill="#FAF7F2", anchor="mm")

    d.text((174, 56), title, font=font(32, True), fill=INK, anchor="lm")
    d.text((174, 98), subtitle, font=font(18, False), fill=MUTED, anchor="lm")

    if parts_strip:
        chips = []
        for kind, col, qty_s, lbl_s in parts_strip:
            cw = max(134, text_w(d, lbl_s, font(14, True)) + 68)
            chips.append((kind, col, qty_s, lbl_s, cw))
        tot_w = sum(c[4] for c in chips) + 10 * (len(chips) - 1) + 28
        bx1 = w - 40
        bx0 = max(1180, bx1 - tot_w)
        d.rounded_rectangle([bx0, 24, bx1, 126], radius=18, fill=PANEL_BG, outline=PANEL_LINE, width=2)
        cx = bx0 + 14
        for kind, col, qty_s, lbl_s, cw in chips:
            if cx + cw > bx1 - 10:
                break
            d.rounded_rectangle([cx, 36, cx + cw, 114], radius=12, fill=PANEL_CREAM, outline="#E4DDD0", width=1)
            icx, icy = cx + 25, 75
            if kind == "screw":
                is_m25 = "2.5" in lbl_s
                ln_mm = 6 if "×6" in lbl_s or "x6" in lbl_s else (5 if ("×5" in lbl_s or "x5" in lbl_s) else 4)
                btn = "btn" in lbl_s.lower()
                sw = 9 if is_m25 else 7
                sh = int(ln_mm * 5.0)
                if btn:
                    d.pieslice([icx - 11, icy - 17, icx + 11, icy - 4], 180, 360, fill=col, outline=INK, width=2)
                else:
                    d.rounded_rectangle([icx - 11, icy - 17, icx + 11, icy - 8], radius=3, fill=col, outline=INK, width=2)
                d.rectangle([icx - sw // 2, icy - 8, icx + sw // 2, icy - 8 + sh], fill="#94A3B8", outline=INK, width=2)
                for ty in range(icy - 4, icy - 8 + sh, 5):
                    d.line([(icx - sw // 2, ty), (icx + sw // 2, ty)], fill="#334155", width=1)
            elif kind == "wire":
                d.line([(icx - 14, icy - 5), (icx + 14, icy - 5)], fill=col, width=6)
                d.line([(icx - 14, icy + 6), (icx + 14, icy + 6)], fill=ESPRESSO, width=5)
            elif kind == "ribbon":
                d.rounded_rectangle([icx - 13, icy - 11, icx + 13, icy + 11], radius=3, fill=col, outline=INK, width=2)
                d.rectangle([icx - 13, icy - 11, icx - 8, icy + 11], fill=GOLD)
            else:
                d.ellipse([icx - 12, icy - 12, icx + 12, icy + 12], fill=col, outline=INK, width=2)
            d.text((cx + 46, 60), qty_s, font=font(17, True), fill=RED if col == "#EF4444" else INK, anchor="lm")
            d.text((cx + 46, 89), lbl_s, font=font(13, True), fill=MUTED, anchor="lm")
            cx += cw + 10

    d.line([(40, 142), (w - 40, 142)], fill=PANEL_LINE, width=2)
    return img, d


def paste_3d(page: Image.Image, stem: str, box, pad: int = 14):
    png_p = os.path.join(RAW_DIR, f"{stem}.png")
    anc_p = os.path.join(RAW_DIR, f"{stem}_anchors.json")
    if not os.path.exists(png_p):
        return lambda _k: ((box[0] + box[2]) / 2, (box[1] + box[3]) / 2)
    raw = Image.open(png_p).convert("RGBA")
    anc = json.load(open(anc_p, encoding="utf-8")) if os.path.exists(anc_p) else {}
    alpha = raw.getchannel("A")
    bb = alpha.getbbox() or (0, 0, raw.width, raw.height)
    crop = raw.crop(bb)
    avail_w = max(40, (box[2] - box[0]) - 2 * pad)
    avail_h = max(40, (box[3] - box[1]) - 2 * pad)
    scale = min(avail_w / crop.width, avail_h / crop.height)
    nw, nh = max(1, int(crop.width * scale)), max(1, int(crop.height * scale))
    resized = crop.resize((nw, nh), Image.Resampling.LANCZOS)
    ox = box[0] + (box[2] - box[0] - nw) // 2
    oy = box[1] + (box[3] - box[1] - nh) // 2
    page.alpha_composite(resized, (ox, oy))

    def map_anchor(key):
        if key not in anc:
            return ((box[0] + box[2]) / 2, (box[1] + box[3]) / 2)
        rx, ry = anc[key]
        return (ox + (rx - bb[0]) * scale, oy + (ry - bb[1]) * scale)

    return map_anchor


def draw_step_circle(d: ImageDraw.ImageDraw, xy, num, fill=ACCENT, r=22):
    x, y = xy
    d.ellipse([x - r - 2, y - r - 2, x + r + 2, y + r + 2], fill=PANEL_BG)
    d.ellipse([x - r, y - r, x + r, y + r], fill=fill)
    d.text((x, y), str(num), font=font(int(r * 1.0), True), fill="#FFFFFF", anchor="mm")


def draw_section_hdr(d: ImageDraw.ImageDraw, xy, num, title, col=INK):
    x, y = xy
    draw_step_circle(d, (x + 18, y), num, fill=col, r=18)
    d.text((x + 48, y), title, font=font(20, True), fill=col, anchor="lm")


def draw_bold_arrow(d: ImageDraw.ImageDraw, p0, p1, col=ACCENT, width=6, head=18):
    x0, y0 = p0
    x1, y1 = p1
    dx, dy = x1 - x0, y1 - y0
    ln = math.hypot(dx, dy)
    if ln < 4:
        return
    ux, uy = dx / ln, dy / ln
    px, py = -uy, ux
    sx1, sy1 = x1 - ux * (head * 0.7), y1 - uy * (head * 0.7)
    d.line([(x0, y0), (sx1, sy1)], fill="#FFFFFF", width=width + 5)
    d.line([(x0, y0), (sx1, sy1)], fill=col, width=width)
    poly = [
        (x1, y1),
        (x1 - ux * head + px * head * 0.62, y1 - uy * head + py * head * 0.62),
        (x1 - ux * head - px * head * 0.62, y1 - uy * head - py * head * 0.62),
    ]
    d.polygon(poly, fill=col, outline="#FFFFFF")


def draw_callout_tag(d: ImageDraw.ImageDraw, target_xy, badge_xy, num, title, sub="", col=ACCENT, align_right=False):
    tx, ty = target_xy
    bx, by = badge_xy
    d.line([(bx, by), (tx, ty)], fill="#FFFFFF", width=7)
    d.line([(bx, by), (tx, ty)], fill=col, width=4)
    d.ellipse([tx - 7, ty - 7, tx + 7, ty + 7], fill=col, outline="#FFFFFF", width=2)

    f_t = font(19, True)
    f_s = font(15, True)
    tw = max(text_w(d, title, f_t), text_w(d, sub, f_s) if sub else 0) + 74
    th = 64 if sub else 46
    x0 = bx - tw if align_right else bx
    y0 = by - th // 2
    d.rounded_rectangle([x0, y0, x0 + tw, y0 + th], radius=14, fill="#FFFFFF", outline="#D6CEC0", width=2)
    draw_step_circle(d, (x0 + 28, y0 + th // 2), num, fill=col, r=19)
    if sub:
        d.text((x0 + 56, y0 + 21), title, font=f_t, fill=INK, anchor="lm")
        d.text((x0 + 56, y0 + 45), sub, font=f_s, fill=MUTED, anchor="lm")
    else:
        d.text((x0 + 56, y0 + th // 2), title, font=f_t, fill=INK, anchor="lm")


def draw_compass_pill(d: ImageDraw.ImageDraw, xy, txt, bg="#1E293B", fg="#F8FAFC", dir_tri=None):
    x, y = xy
    f = font(15, True)
    extra = 22 if dir_tri else 0
    tw = text_w(d, txt, f) + 28 + extra
    x0, x1 = x - tw // 2, x + tw // 2
    d.rounded_rectangle([x0, y - 17, x1, y + 17], radius=17, fill=bg, outline="#FFFFFF", width=2)
    tx = x + (10 if dir_tri in ("N", "S", "W") else (-10 if dir_tri == "E" else 0))
    d.text((tx, y), txt, font=f, fill=fg, anchor="mm")
    if dir_tri == "N":
        cx = x0 + 18
        d.polygon([(cx, y - 7), (cx - 7, y + 6), (cx + 7, y + 6)], fill="#FDE047")
    elif dir_tri == "S":
        cx = x0 + 18
        d.polygon([(cx, y + 7), (cx - 7, y - 6), (cx + 7, y - 6)], fill="#FDE047")
    elif dir_tri == "W":
        cx = x0 + 18
        d.polygon([(cx - 7, y), (cx + 6, y - 7), (cx + 6, y + 7)], fill="#FDE047")
    elif dir_tri == "E":
        cx = x1 - 18
        d.polygon([(cx + 7, y), (cx - 6, y - 7), (cx - 6, y + 7)], fill="#FDE047")


def bezier_point(p0, p1, c0, c1, t):
    mt = 1.0 - t
    x = (mt ** 3) * p0[0] + 3 * (mt ** 2) * t * c0[0] + 3 * mt * (t ** 2) * c1[0] + (t ** 3) * p1[0]
    y = (mt ** 3) * p0[1] + 3 * (mt ** 2) * t * c0[1] + 3 * mt * (t ** 2) * c1[1] + (t ** 3) * p1[1]
    return (x, y)


def draw_bezier_wire(d: ImageDraw.ImageDraw, p0, p1, c0, c1, col, width=7, label=None, label_t=0.5, deferred_labels=None):
    pts = [bezier_point(p0, p1, c0, c1, i / 48.0) for i in range(49)]
    d.line(pts, fill="#111827", width=width + 4, joint="curve")
    d.line(pts, fill=col, width=width, joint="curve")
    if label:
        lx, ly = bezier_point(p0, p1, c0, c1, label_t)
        if deferred_labels is not None:
            deferred_labels.append((lx, ly, label, col))
        else:
            draw_wire_pill(d, lx, ly, label, col)


def draw_wire_pill(d: ImageDraw.ImageDraw, lx, ly, label, col):
    f = font(14, True)
    tw = text_w(d, label, f) + 18
    dark_fill = col in ("#111827", "#1E293B", "#374151", "#2563EB", "#7C3AED", "#8B5CF6", "#DC2626", "#EF4444", "#9F1239", "#EA580C", "#0E7A4B", "#10B981", "#0EA5E9", "#EC4899", "#475569")
    d.rounded_rectangle([lx - tw // 2, ly - 13, lx + tw // 2, ly + 13], radius=8, fill=col, outline="#FFFFFF", width=2)
    d.text((lx, ly), label, font=f, fill="#FFFFFF" if dark_fill else "#111827", anchor="mm")


def flush_wire_pills(d: ImageDraw.ImageDraw, deferred_labels):
    for lx, ly, label, col in deferred_labels:
        draw_wire_pill(d, lx, ly, label, col)


def draw_pi5_landmark_base(d: ImageDraw.ImageDraw, x0: int, y0: int, bw: int = 860, bh: int = 430,
                           active_pins=None, show_fitplus: bool = True, compact: bool = False):
    active_pins = active_pins or {}

    d.rounded_rectangle([x0, y0 - 52, x0 + bw + (88 if show_fitplus else 16), y0 - 10], radius=10, fill="#181C24")
    d.text(
        (x0 + 16, y0 - 31),
        "USB + ETH ON RIGHT ->  |  OUTER ROW (2, 4) = 5V RED  |  INNER ROW (1 [SQ], 17) = 3.3V ORANGE",
        font=font(14, True), fill="#FDE047", anchor="lm",
    )

    d.rounded_rectangle([x0, y0, x0 + bw, y0 + bh], radius=22, fill=PCB_GREEN, outline=PCB_DARK, width=5)

    for mx, my in [(x0 + 24, y0 + bh - 28), (x0 + bw - 220, y0 + 28), (x0 + bw - 220, y0 + bh - 28)]:
        d.ellipse([mx - 13, my - 13, mx + 13, my + 13], fill=GOLD, outline=PCB_DARK, width=2)
        d.ellipse([mx - 6, my - 6, mx + 6, my + 6], fill=PANEL_BG)

    d.rounded_rectangle([x0 - 18, y0 + bh // 2 - 44, x0 + 20, y0 + bh // 2 + 44], radius=6, fill="#475569", outline="#111", width=3)
    d.text((x0 + 6, y0 + bh // 2), "SD", font=font(13, True), fill="#FFF", anchor="mm")

    sy = bh / 56.0
    sx = bw / 85.0

    def ny(rel_south_mm):
        return y0 + (56.0 - rel_south_mm) * sy

    port_defs = [
        (40.35, 53.65, "#334155", "#CBD5E1", "USB 2.0\n(silver/blk)", "#FFFFFF"),
        (22.45, 35.75, "#1D4ED8", "#93C5FD", "USB 3.0\n(BLUE)", "#FFFFFF"),
        (2.20, 18.20, "#CBD5E1", "#64748B", "ETHERNET\n(silver)", "#111827"),
    ]
    for ys0, ys1, fill_c, rim_c, lbl, tcol in port_defs:
        py0, py1 = ny(ys1), ny(ys0)
        px0, px1 = x0 + bw - int(17.5 * sx), x0 + bw + int(3.2 * sx)
        d.rounded_rectangle([px0, py0, px1, py1], radius=7, fill=fill_c, outline="#111827", width=3)
        d.rectangle([px1 - 8, py0 + 4, px1 - 2, py1 - 4], fill=rim_c)
        d.text(((px0 + px1) / 2 - 3, (py0 + py1) / 2), lbl, font=font(14, True), fill=tcol, anchor="mm", align="center")

    if show_fitplus:
        fy0, fy1 = ny(37.0), ny(21.2)
        fx0, fx1 = x0 + bw + int(3.2 * sx), x0 + bw + int(14.5 * sx)
        d.rounded_rectangle([fx0, fy0, fx1, fy1], radius=9, fill="#1E293B", outline="#38BDF8", width=3)
        d.text(((fx0 + fx1) / 2, (fy0 + fy1) / 2), "FIT+\nUSB", font=font(13, True), fill="#F8FAFC", anchor="mm", align="center")

    if not compact:
        d.rounded_rectangle([x0 + 82, y0 + bh - 18, x0 + 178, y0 + bh + 14], radius=6, fill="#94A3B8", outline="#111", width=2)
        d.text((x0 + 130, y0 + bh - 2), "USB-C", font=font(12, True), fill="#111", anchor="mm")
        for hx, hlbl in [(x0 + 225, "HDMI 0"), (x0 + 325, "HDMI 1")]:
            d.rounded_rectangle([hx, y0 + bh - 15, hx + 64, y0 + bh + 10], radius=5, fill="#CBD5E1", outline="#111", width=2)
            d.text((hx + 32, y0 + bh - 3), hlbl, font=font(11, True), fill="#111", anchor="mm")
        d.rounded_rectangle([x0 + 175, y0 + 165, x0 + 430, y0 + 335], radius=16, fill="#CFD6E0", outline="#64748B", width=3)
        d.ellipse([x0 + 245, y0 + 188, x0 + 365, y0 + 308], fill="#272C35", outline="#111", width=2)
        d.text((x0 + 305, y0 + 248), "ACTIVE\nCOOLER", font=font(15, True), fill="#E2E8F0", anchor="mm", align="center")

    gx0 = x0 + 108
    gy0 = y0 + 38
    pitch = int((bw - 335) / 19.0)
    hx0, hy0 = gx0 - 22, gy0 - 18
    hx1, hy1 = gx0 + 19 * pitch + 22, gy0 + 68
    d.rounded_rectangle([hx0, hy0, hx1, hy1], radius=10, fill="#14171D", outline="#000000", width=3)

    d.text((hx0 - 7, gy0 + 6), "5V·EVEN", font=font(10, True, mono=True), fill="#FCA5A5", anchor="rm")
    d.text((hx0 - 7, gy0 + 44), "3.3V·ODD", font=font(10, True, mono=True), fill="#FDBA74", anchor="rm")
    d.text((hx1 + 8, gy0 + 6), "40", font=font(14, True, mono=True), fill="#FFE082", anchor="lm")
    d.text((hx1 + 8, gy0 + 44), "39", font=font(14, True, mono=True), fill="#CBD5E1", anchor="lm")

    pin_coords = {}
    for col_i in range(20):
        p_even = (col_i + 1) * 2
        p_odd = col_i * 2 + 1
        px = gx0 + col_i * pitch
        if col_i in (0, 4, 9, 14, 19):
            d.text((px, hy0 - 6), str(p_even), font=font(11, True, mono=True), fill="#D1FAE5", anchor="mb")
        for py, pnum in [(gy0 + 6, p_even), (gy0 + 44, p_odd)]:
            pin_coords[pnum] = (px, py)
            if pnum not in active_pins:
                if pnum == 1:
                    d.rectangle([px - 7, py - 7, px + 7, py + 7], fill="#475569", outline="#FDE047", width=2)
                else:
                    d.ellipse([px - 5, py - 5, px + 5, py + 5], fill="#333B48", outline="#525C6E", width=1)

    return pin_coords


def stamp_pi5_active_pins(d: ImageDraw.ImageDraw, pin_coords, active_pins):
    for pnum, pcol in active_pins.items():
        px, py = pin_coords[pnum]
        r = 14
        if pnum == 1:
            d.rectangle([px - r - 3, py - r - 3, px + r + 3, py + r + 3], fill="#FFFFFF")
            d.rectangle([px - r, py - r, px + r, py + r], fill=pcol, outline="#111827", width=2)
        else:
            d.ellipse([px - r - 3, py - r - 3, px + r + 3, py + r + 3], fill="#FFFFFF")
            d.ellipse([px - r, py - r, px + r, py + r], fill=pcol, outline="#111827", width=2)
        tcol = "#111827" if pcol in ("#FACC15", "#FDE047", "#EAB308", "#FFFFFF", "#A7F3D0") else "#FFFFFF"
        d.text((px, py), str(pnum), font=font(13, True), fill=tcol, anchor="mm")


# ===========================================================================
# STEP 01: Sharp 2.7" Display + Dual 12-Pin FFC Converters (SAME TRACE 1..8!)
# ===========================================================================
def build_step_01():
    sh_mm = WIR["sharp"]["mm"]
    bc_mm = WIR["baseconv"]["mm"]
    ffc_mm = RIB["ffc"]["stock_mm"]

    page, d = new_step_page(
        "01",
        "Sharp 2.7\" Display & Dual 12-Pin Adapters",
        "Mark matching ● = #1 holes on both adapters · Traces 1–5 Sharp · Traces 6–8 Mic · 9–12 open",
        parts_strip=[
            ("part", PCB_BLUE, "1×", "Sharp 2.7\" LCD"),
            ("part", PCB_GREEN, "2×", "12-Pin Converters"),
            ("ribbon", "#2563EB", f"{ffc_mm}mm", "12p Flat Ribbon"),
            ("wire", "#3B82F6", f"5×{sh_mm}+8×{bc_mm}", "28-30 AWG Wires"),
        ],
    )
    d.rounded_rectangle([40, 168, 2360, 1456], radius=26, fill=PANEL_BG, outline=PANEL_LINE, width=2)

    # LEFT COLUMN: Physical Sharp 2.7" (#4694) 9-Pin Board + Simple 1..8 Key
    sx0, sy0, sw_s, sh_s = 68, 204, 660, 740
    d.rounded_rectangle([sx0, sy0, sx0 + sw_s, sy0 + sh_s], radius=22, fill=PCB_BLUE, outline="#0F2952", width=4)
    draw_step_circle(d, (sx0 + 36, sy0 + 38), 1, fill=ACCENT, r=18)
    d.text((sx0 + 66, sy0 + 38), f"SHARP 2.7\" LCD (5× {sh_mm} mm · no header)", font=font(18, True), fill="#FFFFFF", anchor="lm")
    d.rounded_rectangle([sx0 + 40, sy0 + 78, sx0 + sw_s - 40, sy0 + 480], radius=12, fill="#D5DDD3", outline="#64748B", width=3)
    d.multiline_text((sx0 + 232, sy0 + 278), "400 × 240 SILVER DISPLAY\n(memory display · Adafruit #4694)\n\nSkip the tall 0.1\" pin header.\nSolder 5 wires directly to\npads 1, 3, 4, 5, 6 below:", font=font(20, True), fill="#1E293B", align="center", anchor="mm", spacing=6)

    sharp_pads = [
        (1, "VIN", "#EA580C", 1), (2, "3Vo", None, None), (3, "GND", "#374151", 2),
        (4, "CLK", "#3B82F6", 3), (5, "DI", "#EAB308", 4), (6, "CS", "#10B981", 5),
        (7, "EXT", None, None), (8, "DISP", None, None), (9, "EIN", None, None),
    ]
    sharp_xy = {}
    for i, (pidx, pname, pcol, lid_p) in enumerate(sharp_pads):
        px = sx0 + 56 + i * 68
        py = sy0 + 575
        if pcol:
            sharp_xy[lid_p] = (px, py, pidx, pname, pcol)
        else:
            d.ellipse([px - 14, py - 14, px + 14, py + 14], fill="#334155", outline="#94A3B8", width=1)
            d.text((px, py), str(pidx), font=font(12, True), fill="#94A3B8", anchor="mm")
            d.text((px, py - 28), pname, font=font(12, True), fill="#94A3B8", anchor="mm")
    d.text((sx0 + sw_s // 2, sy0 + 685), "Leave pads 2, 7, 8, 9 open", font=font(17, True), fill="#BAE6FD", anchor="mm")

    # Helpful callout below Sharp: Clean 1 -> 1 through 8 -> 8
    d.rounded_rectangle([68, 976, 728, 1426], radius=22, fill=PANEL_CREAM, outline=PANEL_LINE, width=2)
    draw_step_circle(d, (106, 1020), "i", fill=ESPRESSO, r=18)
    d.text((136, 1020), "MATCHING TRACES TOP & BOTTOM (1 -> 8)", font=font(18, True), fill=INK, anchor="lm")
    d.multiline_text(
        (96, 1064),
        "1. Latch flat ribbon into both adapters first.\n"
        "2. Continuity-beep one end hole -> mark a marker dot (● = #1)\n"
        "   on the connected twin hole on both boards.\n"
        "   (Count 1..8 from your dot; ignore silkscreen numbers.)\n\n"
        "• Trace 1 = 3.3V ONLY (Orange -> Pin 1 · NEVER 5V!)\n"
        "• Trace 2 = GND  (Sharp GND + Mic GND)\n"
        "• Traces 3, 4, 5 = Sharp CLK, DI, CS\n"
        "• Traces 6, 7, 8 = Mic SCK, WS, SD (Step 02)\n"
        "• Traces 9..12   = Open on both boards",
        font=font(15, True), fill=INK, spacing=5,
    )

    # CENTER COLUMN: Lid Converter #1 + 250 mm FFC + Base Converter #2 (BOTH NUMBERED 1..8 FROM THE MARKER DOT)
    cx0, cw_c = 790, 560
    d.rounded_rectangle([cx0, 200, cx0 + cw_c, 690], radius=22, fill="#F3EFE6", outline=PCB_DARK, width=3)
    draw_step_circle(d, (cx0 + 34, 230), 2, fill=PCB_GREEN, r=16)
    d.text((cx0 + 60, 230), "TOP (LID) ADAPTER · COUNT 1..8 FROM DOT ●", font=font(16, True), fill=INK, anchor="lm")
    d.rounded_rectangle([cx0 + 28, 258, cx0 + cw_c - 28, 670], radius=14, fill=PCB_GREEN, outline=PCB_DARK, width=4)

    trace_cols = [
        "#EA580C", "#374151", "#3B82F6", "#EAB308", "#10B981",
        "#7C3AED", "#06B6D4", "#EC4899", "#475569", "#475569", "#475569", "#475569",
    ]
    lid_names = [
        "1 ● 3.3V ORANGE: Sharp VIN (+ Mic VDD · NO 5V!)",
        "2   GND:  Sharp GND (+ Mic GND in Step 02)",
        "3   Sharp Pad 4 · CLK   <- NOW",
        "4   Sharp Pad 5 · DI    <- NOW",
        "5   Sharp Pad 6 · CS    <- NOW",
        "6   (Open for Mic SCK in Step 02)",
        "7   (Open for Mic WS in Step 02)",
        "8   (Open for Mic SD in Step 02)",
        "9   Empty",
        "10  Empty",
        "11  Empty",
        "12  Empty",
    ]
    lid_holes = {idx + 1: (cx0 + 64, 286 + idx * 28) for idx in range(12)}

    d.rounded_rectangle([cx0 + 130, 622, cx0 + cw_c - 130, 664], radius=6, fill="#F8FAFC", outline="#111", width=3)
    d.rectangle([cx0 + 144, 650, cx0 + cw_c - 144, 662], fill="#1E293B")
    d.text((cx0 + cw_c // 2, 636), "0.5mm ZIF LATCH", font=font(13, True), fill="#111", anchor="mm")

    d.rectangle([cx0 + 190, 664, cx0 + cw_c - 190, 926], fill="#DBEAFE", outline="#2563EB", width=4)
    for lx in range(cx0 + 204, cx0 + cw_c - 196, 14):
        d.line([(lx, 668), (lx, 922)], fill="#60A5FA", width=2)
    d.rounded_rectangle([cx0 + 18, 710, cx0 + cw_c - 18, 880], radius=18, fill=PANEL_CREAM, outline=ACCENT, width=2)
    d.text((cx0 + cw_c // 2, 744), "MARK ● = #1 ON MATCHING END HOLES", font=font(17, True), fill=ACCENT, anchor="mm")
    d.multiline_text(
        (cx0 + cw_c // 2, 812),
        "Latch ribbon into both sockets (metal contacts toward PCB).\n"
        "Beep an outer hole on Top to find its twin on Bottom —\n"
        "mark ● = #1 on both so Top 1..8 matches Bottom 1..8.",
        font=font(14, True), fill=INK, align="center", anchor="mm", spacing=6,
    )

    d.rounded_rectangle([cx0, 910, cx0 + cw_c, 1426], radius=22, fill="#F3EFE6", outline=PCB_DARK, width=3)
    d.rounded_rectangle([cx0 + 28, 934, cx0 + cw_c - 28, 1368], radius=14, fill=PCB_GREEN, outline=PCB_DARK, width=4)
    d.rounded_rectangle([cx0 + 130, 934, cx0 + cw_c - 130, 976], radius=6, fill="#F8FAFC", outline="#111", width=3)
    d.rectangle([cx0 + 144, 936, cx0 + cw_c - 144, 948], fill="#1E293B")
    d.text((cx0 + cw_c // 2, 962), "0.5mm ZIF LATCH", font=font(13, True), fill="#111", anchor="mm")
    draw_step_circle(d, (cx0 + 58, 1000), 3, fill=ACCENT, r=15)
    d.text((cx0 + 82, 1000), "BOTTOM (BASE) ADAPTER · SAME 1..8 FROM DOT ●", font=font(15, True), fill="#FFFFFF", anchor="lm")

    base_holes = {idx + 1: (cx0 + cw_c - 64, 1036 + idx * 27) for idx in range(12)}
    d.text((cx0 + cw_c // 2, 1398), f"1 wire per trace (8× {bc_mm} mm) to Pi 5", font=font(17, True), fill=INK, anchor="mm")

    # RIGHT COLUMN: Pi 5 Landmark Header + 8-Wire Mapping Table (Trace 1..8!)
    active_pi = {
        1: "#EA580C", BASE_GND_PIN: "#374151", 23: "#3B82F6", 19: "#EAB308",
        15: "#10B981", 12: "#7C3AED", 35: "#06B6D4", 38: "#EC4899",
    }
    pins = draw_pi5_landmark_base(d, 1435, 248, bw=805, bh=330, active_pins=active_pi, show_fitplus=True, compact=True)

    base_to_pi = [
        (1, 1, "#EA580C", "Trace 1 ● -> Pin 1 [SQ] (3.3V ORANGE · NO WAGO)"),
        (2, BASE_GND_PIN, "#374151", f"Trace 2 -> Pin {BASE_GND_PIN} (GND)"),
        (3, 23, "#3B82F6", "Trace 3 -> Pin 23 (Sharp CLK)"),
        (4, 19, "#EAB308", "Trace 4 -> Pin 19 (Sharp DI)"),
        (5, 15, "#10B981", "Trace 5 -> Pin 15 (Sharp CS)"),
        (6, 12, "#7C3AED", "Trace 6 -> Pin 12 (Mic SCK)"),
        (7, 35, "#06B6D4", "Trace 7 -> Pin 35 (Mic WS)"),
        (8, 38, "#EC4899", "Trace 8 -> Pin 38 (Mic SD)"),
    ]

    for lp, (spx, spy, _pidx, _pname, pcol) in sharp_xy.items():
        tx, ty = lid_holes[lp]
        draw_bezier_wire(d, (spx, spy + 17), (tx - 13, ty), (spx + 60, spy + 95), (cx0 - 45, ty), pcol, 6)
    for i_b, (bpin, ppin, wcol, _wlbl) in enumerate(base_to_pi):
        bx_h, by_h = base_holes[bpin]
        lane_x = 1362 + i_b * 8
        draw_bezier_wire(d, (bx_h + 13, by_h), pins[ppin], (lane_x, by_h), (lane_x, 595), wcol, 5)

    for lp, (px, py, pidx, pname, pcol) in sharp_xy.items():
        if pidx == 1:
            d.rectangle([px - 17, py - 17, px + 17, py + 17], fill=pcol, outline="#FFF", width=3)
        else:
            d.ellipse([px - 17, py - 17, px + 17, py + 17], fill=pcol, outline="#FFF", width=3)
        d.text((px, py), str(pidx), font=font(14, True), fill="#FFF", anchor="mm")
        d.text((px, py - 30), pname, font=font(15, True), fill="#FFFFFF", anchor="mm")
        d.text((px, py + 32), f"Trace {lp}", font=font(13, True), fill="#FDE047", anchor="mm")

    for idx in range(12):
        pnum = idx + 1
        hx, hy = lid_holes[pnum]
        is_now = pnum in (1, 2, 3, 4, 5)
        d.ellipse([hx - 12, hy - 12, hx + 12, hy + 12], fill=trace_cols[idx] if pnum <= 8 else "#475569", outline=GOLD if is_now else "#94A3B8", width=2)
        d.text((hx, hy), str(pnum), font=font(11, True), fill="#FFF", anchor="mm")
        d.text((hx + 22, hy), lid_names[idx], font=font(14, is_now), fill="#FFFFFF" if is_now else "#94A3B8", anchor="lm")

    base_descs = {
        1: "● 3.3V ORANGE -> Pi Pin 1",
        2: f"GND -> Pi Pin {BASE_GND_PIN}",
        3: "Sharp CLK -> Pi Pin 23",
        4: "Sharp DI -> Pi Pin 19",
        5: "Sharp CS -> Pi Pin 15",
        6: "Mic SCK -> Pi Pin 12",
        7: "Mic WS -> Pi Pin 35",
        8: "Mic SD -> Pi Pin 38",
    }
    for idx in range(12):
        bnum = idx + 1
        hx, hy = base_holes[bnum]
        used = bnum <= 8
        d.ellipse([hx - 12, hy - 12, hx + 12, hy + 12], fill=trace_cols[idx] if used else "#475569", outline=GOLD if used else "#94A3B8", width=2)
        d.text((hx, hy), str(bnum), font=font(11, True), fill="#FFF", anchor="mm")
        d.text((cx0 + cw_c - 86, hy), base_descs.get(bnum, "Empty"), font=font(14, used), fill="#FFFFFF" if used else "#94A3B8", anchor="rm")

    stamp_pi5_active_pins(d, pins, active_pi)

    d.rounded_rectangle([1435, 650, 2330, 1426], radius=22, fill="#141821", outline="#334155", width=2)
    draw_step_circle(d, (1472, 694), 4, fill=ACCENT, r=17)
    d.text((1500, 694), f"8 MATCHING TRACES (1 -> 8 · {bc_mm} mm each)", font=font(19, True), fill="#FDE047", anchor="lm")
    ry = 742
    for bpin, _ppin, wcol, wlbl in base_to_pi:
        d.rounded_rectangle([1462, ry, 2304, ry + 72], radius=12, fill="#1E2432", outline=wcol, width=2)
        d.rounded_rectangle([1478, ry + 14, 1642, ry + 58], radius=8, fill=wcol)
        b_txt = f"Trace {bpin}" + (" ●" if bpin == 1 else "")
        d.text((1560, ry + 36), b_txt, font=font(16, True), fill="#FFF", anchor="mm")
        d.text((1666, ry + 36), f"->  Pi {wlbl.split('-> ')[1]}", font=font(18, True), fill="#F8FAFC", anchor="lm")
        d.text((2284, ry + 36), f"{bc_mm} mm", font=font(16, True, mono=True), fill="#93C5FD", anchor="rm")
        ry += 82

    save_page(page, "01")


# ===========================================================================
# STEP 02: Audio Soldering — Round INMP441 Mic (Traces 1,2,6,7,8) + #3885 Speaker
# ===========================================================================
def build_step_02():
    mic_mm = WIR["mic"]["mm"]
    spk_mm = WIR["spk"]["mm"]
    page, d = new_step_page(
        "02",
        "Audio: INMP441 Mic (3.3V Orange) & #3885 Speaker (5V Red -> WAGO)",
        "Mic VDD = 3.3V ONLY (Orange -> Trace 1 -> Pin 1) · Speaker Red 3-5V -> +5V WAGO Lever 3 (SIG -> 33, GND -> 39)",
        parts_strip=[
            ("part", "#4C1D95", "1×", "Ø14mm INMP441"),
            ("part", PCB_BLACK, "1×", "#3885 Speaker"),
            ("wire", "#EA580C", f"5×{mic_mm}", "Mic (3.3V Orange)"),
            ("wire", "#DC2626", f"3×{spk_mm}", "Spk (5V Red->WAGO)"),
        ],
    )
    d.rounded_rectangle([40, 168, 2360, 1456], radius=26, fill=PANEL_BG, outline=PANEL_LINE, width=2)

    # Top-Right: Pi 5 Landmark Header showing Speaker Direct Pins (33, 39 — NOT Pin 4!) + Mic Pins via Base Conv (1, 12, 34, 35, 38)
    active = {
        33: "#F59E0B", 39: "#374151",
        1: "#EA580C", BASE_GND_PIN: "#374151", 12: "#7C3AED", 35: "#06B6D4", 38: "#EC4899",
    }
    pins = draw_pi5_landmark_base(d, 1260, 244, bw=960, bh=340, active_pins=active, show_fitplus=True, compact=True)

    # Left: Round Ø14 mm INMP441 Mic -> Lid Converter Traces 1, 2, 6, 7, 8
    mx0, my0, mw_m, mh_m = 72, 210, 620, 760
    d.rounded_rectangle([mx0, my0, mx0 + mw_m, my0 + mh_m], radius=24, fill="#1E1433", outline="#8B5CF6", width=3)
    draw_step_circle(d, (mx0 + 40, my0 + 42), 1, fill="#EA580C", r=18)
    d.text((mx0 + 70, my0 + 42), f"ROUND Ø14mm INMP441 MIC (5× {mic_mm}mm)", font=font(18, True), fill="#DDD6FE", anchor="lm")
    d.text((mx0 + mw_m // 2, my0 + 78), "3.3V ONLY (Orange -> Trace 1) · NEVER 5V (destroys mic!)", font=font(15, True), fill="#FDBA74", anchor="mm")

    mcx, mcy, mr = mx0 + 310, my0 + 410, 185
    d.ellipse([mcx - mr, mcy - mr, mcx + mr, mcy + mr], fill="#3B0764", outline="#DDD6FE", width=4)
    d.rounded_rectangle([mcx - 42, mcy - 48, mcx + 42, mcy + 48], radius=10, fill="#1E1B4B", outline="#94A3B8", width=2)
    d.ellipse([mcx - 18, mcy - 18, mcx + 18, mcy + 18], fill=GOLD, outline="#FFF", width=2)
    d.ellipse([mcx - 7, mcy - 7, mcx + 7, mcy + 7], fill="#000")
    d.text((mcx, mcy + 74), "Gold Sound Port", font=font(14, True), fill="#FDE047", anchor="mm")

    mic_xy = {}
    for pname, ang_deg, pcol, lid_p in [
        ("WS", 180, "#06B6D4", 7), ("SCK", 215, "#7C3AED", 6),
        ("SD", 35, "#EC4899", 8), ("VDD", 0, "#EA580C", 1), ("GND", -35, "#374151", 2),
    ]:
        rad = math.radians(ang_deg)
        px = mcx + math.cos(rad) * 140
        py = mcy - math.sin(rad) * 140
        mic_xy[lid_p] = (px, py, pname, pcol, ang_deg)
    # Show L/R pad bridged cleanly to GND on the mic
    lr_rad = math.radians(145)
    lrx, lry = mcx + math.cos(lr_rad) * 140, mcy - math.sin(lr_rad) * 140
    gnd_x, gnd_y = mic_xy[2][0], mic_xy[2][1]
    d.line([(lrx, lry), (mcx - 55, mcy + 115), (gnd_x, gnd_y)], fill="#111827", width=6)
    d.ellipse([lrx - 19, lry - 19, lrx + 19, lry + 19], fill="#374151", outline="#FFFFFF", width=3)
    d.text((lrx, lry), "L/R", font=font(13, True), fill="#FFF", anchor="mm")
    d.text((lrx - 26, lry), "->GND", font=font(14, True), fill="#FEF08A", anchor="rm")
    d.multiline_text((mx0 + mw_m // 2, my0 + mh_m - 68), "Bridge L/R -> GND on the Mic (sets Left Mono).\nShare Trace 1 (3.3V) & Trace 2 (GND) with Sharp!", font=font(15, True), fill="#A7F3D0", align="center", anchor="mm", spacing=5)

    # Lid Converter Target Box next to Mic
    lc_x0, lc_y0, lc_w, lc_h = 755, 210, 445, 760
    d.rounded_rectangle([lc_x0, lc_y0, lc_x0 + lc_w, lc_y0 + lc_h], radius=22, fill="#F3EFE6", outline=PCB_DARK, width=3)
    draw_step_circle(d, (lc_x0 + 36, lc_y0 + 40), 2, fill=PCB_GREEN, r=17)
    d.text((lc_x0 + 64, lc_y0 + 40), "TOP ADAPTER (TRACES 1..8)", font=font(17, True), fill=INK, anchor="lm")
    d.rounded_rectangle([lc_x0 + 24, lc_y0 + 76, lc_x0 + lc_w - 24, lc_y0 + lc_h - 28], radius=14, fill=PCB_GREEN, outline=PCB_DARK, width=4)

    all_lid_cols = [
        "#EA580C", "#374151", "#64748B", "#64748B", "#64748B",
        "#7C3AED", "#06B6D4", "#EC4899", "#475569", "#475569", "#475569", "#475569",
    ]
    all_lid_lbls = [
        "1 ● 3.3V ORANGE: Sharp + Mic VDD <-",
        "2   GND:  Sharp GND + Mic GND <-",
        "3   (Sharp CLK — done)",
        "4   (Sharp DI — done)",
        "5   (Sharp CS — done)",
        "6   Mic SCK (-> Pin 12)       <-",
        "7   Mic WS  (-> Pin 35)       <-",
        "8   Mic SD  (-> Pin 38)       <-",
        "9   Empty", "10  Empty", "11  Empty", "12  Empty",
    ]
    lid_holes = {idx + 1: (lc_x0 + 58, lc_y0 + 118 + idx * 50) for idx in range(12)}

    # Bottom-Left Banner under Mic/Conv — Explicit 3.3V (Orange) vs 5V (Red) contrast!
    d.rounded_rectangle([72, 1004, 1200, 1426], radius=22, fill=PANEL_CREAM, outline=ACCENT, width=3)
    draw_step_circle(d, (112, 1050), "!", fill=ACCENT, r=18)
    d.text((142, 1050), "3.3V (ORANGE) vs 5V (RED) — DO NOT MIX!", font=font(18, True), fill=ACCENT, anchor="lm")
    d.multiline_text(
        (98, 1096),
        "• 3.3V ONLY (Orange · NO WAGO): Mic VDD + Sharp VIN -> Trace 1 -> Pi Inner Pin 1 [SQ].\n"
        "  (NEVER feed 5V to INMP441 — 5V destroys the MEMS microphone chip!)\n"
        "• 5V RAIL (Red · +5V WAGO Lever 3): Speaker Red 3-5V (bare tip, NO Pi socket)\n"
        "  clamps into +5V WAGO Lever 3 alongside Light Gem Red 5V in Step 06.\n"
        f"• Direct Pi Sockets: Speaker SIG -> Pin 33 · Speaker GND -> Pin 39 · Trace 2 GND -> Pin {BASE_GND_PIN}.",
        font=font(16, True), fill=INK, spacing=8,
    )

    # Bottom-Right: Adafruit #3885 STEMMA speaker -> Pi Pins 33 + 39, 3-5V -> +5V WAGO Lever 3
    sx0, sy0, sw, sh = 1240, 740, 1080, 686
    d.rounded_rectangle([sx0, sy0, sx0 + sw, sy0 + sh], radius=24, fill="#F8F6F0", outline="#CBD5E1", width=3)
    bx0, by0, bws, bhs = sx0 + 130, sy0 + 104, 820, 480
    d.rounded_rectangle([bx0, by0, bx0 + bws, by0 + bhs], radius=24, fill=PCB_BLACK, outline="#475569", width=5)
    for mx, my in [(bx0 + 34, by0 + 34), (bx0 + bws - 34, by0 + 34), (bx0 + 34, by0 + bhs - 34), (bx0 + bws - 34, by0 + bhs - 34)]:
        d.ellipse([mx - 13, my - 13, mx + 13, my + 13], fill=GOLD, outline="#111", width=2)
        d.ellipse([mx - 6, my - 6, mx + 6, my + 6], fill=PCB_BLACK)
    d.rounded_rectangle([bx0 + 360, by0 + 58, bx0 + bws - 68, by0 + bhs - 58], radius=115, fill="#111827", outline="#64748B", width=4)
    d.rounded_rectangle([bx0 + 395, by0 + 92, bx0 + bws - 103, by0 + bhs - 92], radius=90, fill="#1F2937", outline="#475569", width=2)
    d.text((bx0 + 575, by0 + bhs // 2), "ADAFRUIT #3885\n1W OVAL SPEAKER\n+ CLASS-D AMP", font=font(21, True), fill="#CBD5E1", align="center", anchor="mm")
    d.rounded_rectangle([bx0 + 110, by0 + 110, bx0 + 230, by0 + 370], radius=10, fill="#F8FAFC", outline="#111827", width=3)
    d.text((bx0 + 248, by0 + 112), "3-PIN JST / PADS", font=font(14, True), fill="#FDE047", anchor="lm")

    # Draw wires FIRST!
    pills = []
    for lp, (mpx, mpy, _pname, pcol, _ang) in mic_xy.items():
        tx, ty = lid_holes[lp]
        lane_x = 702 + (lp % 6) * 8
        draw_bezier_wire(d, (mx0 + mw_m - 12, mpy), (tx - 13, ty), (lane_x, mpy), (lane_x, ty), pcol, 6)

    # Mini +5V WAGO 221-413 target box above Speaker so Red 3-5V clearly goes to WAGO (NOT a Pi pin!)
    wx0_s, wy0_s = 1252, 608
    d.rounded_rectangle([wx0_s, wy0_s, wx0_s + 410, wy0_s + 108], radius=14, fill="#FFF7ED", outline="#DC2626", width=3)
    for li_s in range(3):
        lx_s = wx0_s + 14 + li_s * 30
        d.rounded_rectangle([lx_s, wy0_s + 22, lx_s + 24, wy0_s + 86], radius=4, fill="#F97316", outline="#9A3412", width=2)
        d.text((lx_s + 12, wy0_s + 54), str(li_s + 1), font=font(13, True), fill="#FFFFFF", anchor="mm")
    d.text((wx0_s + 114, wy0_s + 36), "+5V WAGO · LEVER 3 (STEP 06)", font=font(15, True), fill="#DC2626", anchor="lm")
    d.text((wx0_s + 114, wy0_s + 60), "Bare stripped Red tip (NO Pi socket!)", font=font(13, True), fill=INK, anchor="lm")
    d.text((wx0_s + 114, wy0_s + 82), "Twists with Light Gem Red 5V", font=font(12, False), fill=MUTED, anchor="lm")
    wago_l3_target = (wx0_s + 86, wy0_s + 86)

    spk_pads = [
        ("SIG", "White -> Pin 33", "#F59E0B", by0 + 158, pins[33], (1470, 740), 0.68, f"Spk SIG · {spk_mm}mm -> Pin 33"),
        ("3-5V", "Red -> WAGO L3", "#DC2626", by0 + 240, wago_l3_target, (1320, 860), 0.44, f"Spk 5V · {spk_mm}mm -> +5V WAGO L3"),
        ("GND", "Black -> Pin 39", "#374151", by0 + 322, pins[39], (1500, 820), 0.64, f"Spk GND · {spk_mm}mm -> Pin 39"),
    ]
    for plbl, psub, pcol, py, dest_xy, c0_pt, lt, wpill in spk_pads:
        px = bx0 + 170
        draw_bezier_wire(
            d, (px - 18, py), dest_xy,
            c0_pt, (dest_xy[0], dest_xy[1] + 90),
            pcol, width=7, label=wpill, label_t=lt, deferred_labels=pills,
        )
        d.ellipse([px - 16, py - 16, px + 16, py + 16], fill=pcol, outline="#111827", width=3)
        d.text((bx0 + 248, py - 8), plbl, font=font(18, True), fill="#FFFFFF", anchor="lm")
        d.text((bx0 + 248, py + 14), psub, font=font(14, True), fill="#94A3B8", anchor="lm")

    # Stamp Mic pads, Lid Converter holes, Speaker header & Pi 5 active pins ON TOP!
    for lp, (px, py, pname, pcol, ang_deg) in mic_xy.items():
        rad = math.radians(ang_deg)
        d.ellipse([px - 19, py - 19, px + 19, py + 19], fill=pcol, outline="#FFFFFF", width=3)
        d.text((px, py), pname, font=font(13, True), fill="#FFF", anchor="mm")
        ox = px - 58 if math.cos(rad) < 0 else px + 58
        d.text((ox, py), f"Trace {lp}", font=font(15, True), fill="#FEF08A", anchor="rm" if math.cos(rad) < 0 else "lm")

    for idx in range(12):
        pnum = idx + 1
        hx, hy = lid_holes[pnum]
        is_mic = pnum in (1, 2, 6, 7, 8)
        d.ellipse([hx - 14, hy - 14, hx + 14, hy + 14], fill=all_lid_cols[idx], outline=GOLD if is_mic else "#94A3B8", width=3 if is_mic else 1)
        d.text((hx, hy), str(pnum), font=font(12, True), fill="#FFF", anchor="mm")
        d.text((hx + 24, hy), all_lid_lbls[idx], font=font(15, is_mic), fill="#FFFFFF" if is_mic else "#94A3B8", anchor="lm")

    d.rounded_rectangle([sx0 + 24, sy0 + 18, sx0 + 820, sy0 + 70], radius=12, fill="#FFFFFF", outline="#CBD5E1", width=2)
    draw_section_hdr(d, (sx0 + 38, sy0 + 44), 3, f"#3885 SPEAKER: SIG->33, GND->39, RED 5V->+5V WAGO L3", INK)

    stamp_pi5_active_pins(d, pins, active)
    flush_wire_pills(d, pills)

    save_page(page, "02")


# ===========================================================================
# STEP 03: Buttons & D-Pad — 8× QTEATAK SMD Switches into 5j & 5i Cradles
# ===========================================================================
def build_step_03():
    dp_mm = WIR["dpad"]["mm"]
    ab_mm = WIR["action"]["mm"]
    page, d = new_step_page(
        "03",
        "Switches: Where to Solder & Pocket-Up 5j / 5i Cradles",
        "Solder on your mat FIRST (keep hot iron off PLA) · Top-Left leg = Black GND · Bottom-Right leg = Signal wire",
        parts_strip=[
            ("part", ESPRESSO, "2×", "5j + 5i Cradles"),
            ("part", "#374151", "8×", "12×12×7.3 Switches"),
            ("part", "#F97316", "1×", "221-415 5-Lever WAGO"),
            ("wire", "#7C3AED", "17×", "8 Sig + 8 BLK + 1->14"),
        ],
    )

    # -----------------------------------------------------------------------
    # PANEL 1 (TOP-LEFT): HUGE ZOOMED-IN SWITCH — EXACTLY WHERE TO SOLDER
    # -----------------------------------------------------------------------
    d.rounded_rectangle([40, 168, 1284, 598], radius=24, fill=PANEL_BG, outline=PANEL_LINE, width=2)
    d.text((68, 202), "1 · WHERE TO SOLDER ON EACH SWITCH (DO THIS ON MAT FIRST — OFF THE PLASTIC)", font=font(18, True), fill=ACCENT, anchor="lm")
    d.text((68, 230), "Hold switch stem-UP toward ceiling · Solder ONLY 2 diagonal legs · Leave the other 2 legs empty", font=font(15, False), fill=MUTED, anchor="lm")

    # Sub-card 1A: Standard Orientation (7 of 8 switches — metal legs Left & Right)
    d.rounded_rectangle([64, 252, 756, 578], radius=18, fill=PANEL_CREAM, outline=PANEL_LINE, width=2)
    d.text((410, 276), "7 OF 8 SWITCHES (METAL LEGS ON LEFT & RIGHT)", font=font(15, True), fill=INK, anchor="mm")

    # Left-Top active leg + 1 single black wire (WAGO eliminates 2-wire soldering on switch legs!)
    d.line([(208, 354), (326, 386)], fill="#111827", width=7)
    d.rounded_rectangle([312, 374, 356, 398], radius=4, fill="#D1D5DB", outline="#111827", width=2)
    d.ellipse([316, 376, 336, 396], fill="#111827", outline="#FDE047", width=2)

    # Right-Bottom active leg + colored signal wire
    d.line([(494, 458), (612, 498)], fill=ACCENT, width=7)
    d.rounded_rectangle([464, 446, 508, 470], radius=4, fill="#D1D5DB", outline="#111827", width=2)
    d.ellipse([484, 448, 504, 468], fill=ACCENT, outline="#FFFFFF", width=2)

    # Unused legs (faint)
    d.rounded_rectangle([312, 446, 356, 470], radius=4, fill="#E5E7EB", outline="#9CA3AF", width=2)
    d.rounded_rectangle([464, 374, 508, 398], radius=4, fill="#E5E7EB", outline="#9CA3AF", width=2)
    d.text((302, 458), "Leave empty", font=font(14, False), fill=MUTED, anchor="rm")
    d.text((518, 386), "Leave empty", font=font(14, False), fill=MUTED, anchor="lm")

    # Switch housing + stem
    d.rounded_rectangle([354, 366, 466, 478], radius=14, fill="#262B33", outline="#111827", width=3)
    d.line([(334, 386), (486, 458)], fill="#FDE047", width=3)
    d.ellipse([380, 392, 440, 452], fill="#4B5563", outline="#E5E7EB", width=2)
    d.rounded_rectangle([394, 406, 426, 438], radius=4, fill="#D1D5DB", outline="#111827", width=2)
    d.text((410, 496), "Stem facing UP", font=font(13, True), fill=MUTED, anchor="mm")

    # Badges for Solder #1 & Solder #2
    d.rounded_rectangle([80, 314, 304, 366], radius=10, fill="#111827", outline="#FFFFFF", width=2)
    d.text((192, 332), "TOP-LEFT LEG = GND", font=font(14, True), fill="#FDE047", anchor="mm")
    d.text((192, 351), "1 Black wire -> WAGO", font=font(12, False), fill="#FFFFFF", anchor="mm")

    d.rounded_rectangle([488, 504, 738, 556], radius=10, fill=ACCENT, outline="#FFFFFF", width=2)
    d.text((613, 522), "BOTTOM-RIGHT = SIGNAL", font=font(14, True), fill="#FFFFFF", anchor="mm")
    d.text((613, 541), "1 colored wire -> Pi Pin", font=font(12, False), fill="#FFF7ED", anchor="mm")

    # Sub-card 1B: Turned 90 deg (D-Pad LEFT switch ONLY — metal legs Top & Bottom)
    d.rounded_rectangle([774, 252, 1260, 578], radius=18, fill=PANEL_CREAM, outline=PANEL_LINE, width=2)
    d.text((1017, 276), "D-PAD LEFT ONLY (TURN 90°: LEGS TOP/BOT)", font=font(14, True), fill=INK, anchor="mm")

    # Top-Left leg pointing UP (GND)
    d.line([(920, 326), (985, 340)], fill="#111827", width=6)
    d.rounded_rectangle([973, 328, 997, 370], radius=4, fill="#D1D5DB", outline="#111827", width=2)
    d.ellipse([975, 330, 995, 350], fill="#111827", outline="#FDE047", width=2)
    # Bottom-Right leg pointing DOWN (Signal)
    d.line([(1049, 504), (1116, 520)], fill="#0EA5E9", width=6)
    d.rounded_rectangle([1037, 474, 1061, 516], radius=4, fill="#D1D5DB", outline="#111827", width=2)
    d.ellipse([1039, 494, 1059, 514], fill="#0EA5E9", outline="#FFFFFF", width=2)
    # Empty legs
    d.rounded_rectangle([1037, 328, 1061, 370], radius=4, fill="#E5E7EB", outline="#9CA3AF", width=2)
    d.rounded_rectangle([973, 474, 997, 516], radius=4, fill="#E5E7EB", outline="#9CA3AF", width=2)
    d.text((1069, 348), "Empty", font=font(13, False), fill=MUTED, anchor="lm")
    d.text((965, 496), "Empty", font=font(13, False), fill=MUTED, anchor="rm")

    d.rounded_rectangle([965, 370, 1069, 474], radius=14, fill="#262B33", outline="#111827", width=3)
    d.line([(985, 344), (1049, 500)], fill="#FDE047", width=3)
    d.ellipse([990, 395, 1044, 449], fill="#4B5563", outline="#E5E7EB", width=2)
    d.rounded_rectangle([1003, 408, 1031, 436], radius=4, fill="#D1D5DB", outline="#111827", width=2)

    d.rounded_rectangle([790, 304, 948, 350], radius=9, fill="#111827", outline="#FFFFFF", width=2)
    d.text((869, 327), "TOP-LEFT = GND", font=font(13, True), fill="#FDE047", anchor="mm")

    d.rounded_rectangle([1076, 502, 1244, 548], radius=9, fill="#0EA5E9", outline="#FFFFFF", width=2)
    d.text((1160, 525), "BOT-RIGHT -> 29", font=font(13, True), fill="#FFFFFF", anchor="mm")

    # -----------------------------------------------------------------------
    # PANEL 4 (TOP-RIGHT): PI 5 40-PIN HEADER LANDMARK MAP (9 PINS TOTAL!)
    # -----------------------------------------------------------------------
    d.rounded_rectangle([1312, 168, 2360, 598], radius=24, fill=PANEL_BG, outline=PANEL_LINE, width=2)
    active = {
        11: "#DC2626", 13: "#2563EB", 18: "#334155", 22: "#CA8A04",
        16: "#7C3AED", 37: "#8B5CF6", 29: "#0EA5E9", 31: "#10B981", 14: "#111827",
    }
    pins = draw_pi5_landmark_base(d, 1344, 224, bw=880, bh=282, active_pins=active, show_fitplus=True, compact=True)
    stamp_pi5_active_pins(d, pins, active)
    d.rounded_rectangle([1340, 526, 2332, 578], radius=12, fill=PANEL_CREAM, outline=PANEL_LINE, width=2)
    d.text((1836, 552), "Recommended: 1× 5-lever WAGO (221-415) merges ALL 8 switch Black GND wires (2+2+2+2) -> 1 wire to Pi Pin 14", font=font(14, True), fill=INK, anchor="mm")

    # Helper to draw a switch seated pocket-side-up with visible metal legs + solder dots
    def draw_pocket_sw(cx, cy, title, sub, sig_col, cap_col=None, rotated90=False):
        d.rounded_rectangle([cx - 56, cy - 56, cx + 56, cy + 56], radius=10, fill="#4E382F", outline=ESPRESSO, width=2)
        for lx, ly in [(-1, -1), (1, -1), (-1, 1), (1, 1)]:
            d.rounded_rectangle([cx + lx * 50 - 9, cy + ly * 50 - 9, cx + lx * 50 + 9, cy + ly * 50 + 9], radius=3, fill="#A4836E", outline=ESPRESSO, width=2)
        if not rotated90:
            d.rectangle([cx - 72, cy - 34, cx + 72, cy + 34], fill="#4E382F")
            d.rounded_rectangle([cx - 70, cy - 30, cx - 44, cy - 14], radius=3, fill="#E5E7EB", outline="#111827", width=2)
            d.rounded_rectangle([cx + 44, cy + 14, cx + 70, cy + 30], radius=3, fill="#E5E7EB", outline="#111827", width=2)
            d.rounded_rectangle([cx - 68, cy + 14, cx - 46, cy + 28], radius=3, fill="#9CA3AF")
            d.rounded_rectangle([cx + 46, cy - 28, cx + 68, cy - 14], radius=3, fill="#9CA3AF")
            gnd_pt = (cx - 62, cy - 22)
            sig_pt = (cx + 62, cy + 22)
        else:
            d.rectangle([cx - 34, cy - 72, cx + 34, cy + 72], fill="#4E382F")
            d.rounded_rectangle([cx - 30, cy - 70, cx - 14, cy - 44], radius=3, fill="#E5E7EB", outline="#111827", width=2)
            d.rounded_rectangle([cx + 14, cy + 44, cx + 30, cy + 70], radius=3, fill="#E5E7EB", outline="#111827", width=2)
            d.rounded_rectangle([cx + 14, cy - 68, cx + 28, cy - 46], radius=3, fill="#9CA3AF")
            d.rounded_rectangle([cx - 28, cy + 46, cx - 14, cy + 68], radius=3, fill="#9CA3AF")
            gnd_pt = (cx - 22, cy - 62)
            sig_pt = (cx + 22, cy + 62)

        d.rounded_rectangle([cx - 46, cy - 46, cx + 46, cy + 46], radius=11, fill="#22272E", outline="#CBD5E1", width=2)
        if cap_col:
            d.ellipse([cx - 41, cy - 41, cx + 41, cy + 41], fill=cap_col, outline="#FFFFFF", width=3)
        else:
            d.rounded_rectangle([cx - 36, cy - 36, cx + 36, cy + 36], radius=8, fill=sig_col, outline="#FFFFFF", width=2)

        light_bg = (cap_col in ("#EAB308", "#FACC15", "#CA8A04")) or (cap_col is None and sig_col in ("#EAB308", "#FACC15"))
        fg1 = "#111827" if light_bg else "#FFFFFF"
        fg2 = "#1F2937" if light_bg else "#FDE047"
        tsz = 15
        while tsz > 10 and text_w(d, title, font(tsz, True)) > 66:
            tsz -= 1
        d.text((cx, cy - 10), title, font=font(tsz, True), fill=fg1, anchor="mm")
        d.text((cx, cy + 12), sub, font=font(13, True), fill=fg2, anchor="mm")

        d.ellipse([gnd_pt[0] - 7, gnd_pt[1] - 7, gnd_pt[0] + 7, gnd_pt[1] + 7], fill="#111827", outline="#FDE047", width=2)
        d.ellipse([sig_pt[0] - 7, sig_pt[1] - 7, sig_pt[0] + 7, sig_pt[1] + 7], fill=sig_col, outline="#FFFFFF", width=2)
        return gnd_pt, sig_pt

    def draw_pin_pill(x0, y_mid, title, sub, col):
        h = 68
        d.rounded_rectangle([x0, y_mid - h // 2, x0 + 420, y_mid + h // 2], radius=12, fill="#FFFFFF", outline=col, width=3)
        d.rounded_rectangle([x0 + 8, y_mid - 24, x0 + 148, y_mid + 24], radius=8, fill=col)
        t_fg = "#111827" if col in ("#EAB308", "#FACC15") else "#FFFFFF"
        d.text((x0 + 78, y_mid), title, font=font(15, True), fill=t_fg, anchor="mm")
        d.text((x0 + 162, y_mid - 10), sub[0], font=font(15, True), fill=INK, anchor="lm")
        d.text((x0 + 162, y_mid + 12), sub[1], font=font(13, False), fill=MUTED, anchor="lm")

    # -----------------------------------------------------------------------
    # PANEL 2 (BOTTOM-LEFT): 5j D-PAD CRADLE — POCKET-SIDE UP ON DESK
    # Outline and the 4 screw holes are drawn to scale from the CAD (cradle_outline.py); switches simplified.
    # -----------------------------------------------------------------------
    CS = 13.0   # px per mm for the cradle outlines
    d.rounded_rectangle([40, 622, 1184, 1456], radius=24, fill=PANEL_BG, outline=PANEL_LINE, width=2)
    d.text((68, 656), "2 · 5j D-PAD CRADLE — POCKET-SIDE UP ON DESK (NO CAPS)", font=font(18, True), fill=ESPRESSO, anchor="lm")
    d.text((68, 684), "Narrow end on the RIGHT · 4 screw holes, one in each corner (symmetric: check the narrow end) · outline to scale", font=font(14, False), fill=MUTED, anchor="lm")

    g5j = CO.draw_cradle(page, "5j", 455, 1060, CS, "#DFD4C5", ESPRESSO, hole_fill=PANEL_BG)
    d = ImageDraw.Draw(page)
    for hx, hy in g5j["holes"]:
        d.text((hx - 58, hy), "M2.5", font=font(12, True), fill=ESPRESSO, anchor="mm")
    bx, by = g5j["bump"]
    d.ellipse([bx - 26, by - 26, bx + 26, by + 26], fill="#C7B29B", outline=ESPRESSO, width=2)
    d.text((bx, by), "BUMP", font=font(11, True), fill=ESPRESSO, anchor="mm")

    up_xy, dn_xy = g5j["switches"]["UP"][:2], g5j["switches"]["DOWN"][:2]
    lf_xy, rt_xy = g5j["switches"]["LEFT"][:2], g5j["switches"]["RIGHT"][:2]
    up_xy, dn_xy, lf_xy, rt_xy = [(int(x), int(y)) for x, y in (up_xy, dn_xy, lf_xy, rt_xy)]

    g_up, s_up = (up_xy[0] - 62, up_xy[1] - 22), (up_xy[0] + 62, up_xy[1] + 22)
    g_lf, s_lf = (lf_xy[0] - 22, lf_xy[1] - 62), (lf_xy[0] + 22, lf_xy[1] + 62)
    g_dn, s_dn = (dn_xy[0] - 62, dn_xy[1] - 22), (dn_xy[0] + 62, dn_xy[1] + 22)
    g_rt, s_rt = (rt_xy[0] - 62, rt_xy[1] - 22), (rt_xy[0] + 62, rt_xy[1] + 22)

    p1_x = 736
    y_rows = [804, 916, 1028, 1140, 1252]

    def draw_gnd_stub(gpt, dx, dy, align_r=True):
        ex, ey = gpt[0] + dx, gpt[1] + dy
        d.line([gpt, (ex, ey)], fill="#111827", width=6)
        bx0 = ex - 64 if align_r else ex
        d.rounded_rectangle([bx0, ey - 13, bx0 + 64, ey + 13], radius=6, fill="#111827", outline="#FFFFFF", width=1)
        d.text((bx0 + 32, ey), "BLK 120", font=font(11, True), fill="#FDE047", anchor="mm")

    def draw_wago5_card(x0, y_mid, title_txt, lev_note, sub_note):
        d.rounded_rectangle([x0, y_mid - 38, x0 + 420, y_mid + 38], radius=12, fill="#FFF7ED", outline="#EA580C", width=3)
        wx = x0 + 12
        d.rounded_rectangle([wx, y_mid - 28, wx + 132, y_mid + 28], radius=7, fill="#F1F5F9", outline="#334155", width=2)
        for li in range(5):
            lx = wx + 7 + li * 24
            d.rounded_rectangle([lx, y_mid - 20, lx + 19, y_mid + 20], radius=3, fill="#F97316", outline="#9A3412", width=1)
            d.text((lx + 9, y_mid), str(li + 1), font=font(11, True), fill="#FFFFFF", anchor="mm")
        d.text((x0 + 156, y_mid - 12), title_txt, font=font(14, True), fill="#9A3412", anchor="lm")
        d.text((x0 + 156, y_mid + 11), f"{lev_note} · {sub_note}", font=font(12, True), fill=INK, anchor="lm")

    # 4 signal wires (routed clear of the screw holes; LEFT runs under the cradle)
    d.line([s_up, (s_up[0], y_rows[0]), (p1_x, y_rows[0])], fill="#7C3AED", width=6)
    d.line([s_rt, (708, s_rt[1]), (708, y_rows[2]), (p1_x, y_rows[2])], fill="#10B981", width=6)
    d.line([s_dn, (696, s_dn[1]), (696, y_rows[3]), (p1_x, y_rows[3])], fill="#8B5CF6", width=6)
    d.line([s_lf, (s_lf[0], 1150), (340, 1150), (340, 1352), (718, 1352), (718, y_rows[4]), (p1_x, y_rows[4])], fill="#0EA5E9", width=6)

    draw_pocket_sw(up_xy[0], up_xy[1], "UP", "Pin 16", "#7C3AED", None, False)
    draw_pocket_sw(lf_xy[0], lf_xy[1], "LEFT", "Pin 29", "#0EA5E9", None, True)
    draw_pocket_sw(dn_xy[0], dn_xy[1], "DOWN", "Pin 37", "#8B5CF6", None, False)
    draw_pocket_sw(rt_xy[0], rt_xy[1], "RIGHT", "Pin 31", "#10B981", None, False)

    # 1 black 120 mm wire per switch top-left leg
    draw_gnd_stub(g_up, 0, -40, align_r=True)
    draw_gnd_stub(g_lf, 0, -24, align_r=True)
    draw_gnd_stub(g_dn, -16, 0, align_r=True)
    draw_gnd_stub(g_rt, 0, -96, align_r=False)

    d.rounded_rectangle([56, 1034, 186, 1088], radius=9, fill="#FDE047", outline="#B45309", width=2)
    d.text((121, 1052), "TURN 90°", font=font(13, True), fill="#111827", anchor="mm")
    d.text((121, 1072), "Legs Top/Bot", font=font(12, False), fill="#111827", anchor="mm")

    draw_pin_pill(p1_x, y_rows[0], "Pin 16", ("UP (Bottom-Right leg)", f"{dp_mm} mm wire -> Pi Pin 16"), "#7C3AED")
    draw_wago5_card(p1_x, y_rows[1], "WAGO 221-415 Levers 1 & 2", "Twist 2+2 BLK 120", f"L5 -> Pin 14 ({dp_mm}mm)")
    draw_pin_pill(p1_x, y_rows[2], "Pin 31", ("RIGHT (Bottom-Right leg)", f"{dp_mm} mm wire -> Pi Pin 31"), "#10B981")
    draw_pin_pill(p1_x, y_rows[3], "Pin 37", ("DOWN (Bottom-Right leg)", f"{dp_mm} mm wire -> Pi Pin 37"), "#8B5CF6")
    draw_pin_pill(p1_x, y_rows[4], "Pin 29", ("LEFT · Turned 90° (Bot-Right)", f"{dp_mm} mm wire -> Pi Pin 29"), "#0EA5E9")

    d.rounded_rectangle([72, 1392, 1152, 1438], radius=10, fill=PANEL_CREAM, outline=PANEL_LINE, width=1)
    d.text((612, 1415), "1× 5-lever WAGO (221-415): L1 & L2 = 2+2 twisted 5j Black · L3 & L4 = 2+2 twisted 5i Black · L5 = 140mm -> Pin 14", font=font(13, True), fill=INK, anchor="mm")

    # -----------------------------------------------------------------------
    # PANEL 3 (BOTTOM-RIGHT): 5i ACTION CRADLE — POCKET-SIDE UP ON DESK
    # -----------------------------------------------------------------------
    d.rounded_rectangle([1216, 622, 2360, 1456], radius=24, fill=PANEL_BG, outline=PANEL_LINE, width=2)
    d.text((1244, 656), "3 · 5i ACTION CRADLE — POCKET-SIDE UP ON DESK (CAPS ON)", font=font(18, True), fill=ESPRESSO, anchor="lm")
    d.text((1244, 684), "Lobe on the LEFT carries West · notch in the top edge on the right · 4 screw holes (fits one way only) · outline to scale", font=font(14, False), fill=MUTED, anchor="lm")

    g5i = CO.draw_cradle(page, "5i", 1606, 1060, CS, "#DFD4C5", ESPRESSO, hole_fill=PANEL_BG)
    d = ImageDraw.Draw(page)
    for i, (hx, hy) in enumerate(g5i["holes"]):
        lab_xy = (hx, hy + 52) if i == 3 else (hx + (58 if hx > 1606 else -58), hy)
        d.text(lab_xy, "M2.5", font=font(12, True), fill=ESPRESSO, anchor="mm")
    nx, ny = CO.px(1606, 1060, CS, 7.30, 21.80)
    d.text((nx, ny + 6), "Top notch", font=font(12, True), fill=MUTED, anchor="mm")

    north_xy, south_xy = g5i["switches"]["N"][:2], g5i["switches"]["S"][:2]
    west_xy, east_xy = g5i["switches"]["W"][:2], g5i["switches"]["E"][:2]
    north_xy, south_xy, west_xy, east_xy = [(int(x), int(y)) for x, y in (north_xy, south_xy, west_xy, east_xy)]

    gnd_north, sig_north = (north_xy[0] - 62, north_xy[1] - 22), (north_xy[0] + 62, north_xy[1] + 22)
    gnd_west, sig_west = (west_xy[0] - 62, west_xy[1] - 22), (west_xy[0] + 62, west_xy[1] + 22)
    gnd_south, sig_south = (south_xy[0] - 62, south_xy[1] - 22), (south_xy[0] + 62, south_xy[1] + 22)
    gnd_east, sig_east = (east_xy[0] - 62, east_xy[1] - 22), (east_xy[0] + 62, east_xy[1] + 22)

    p2_x = 1912
    d.line([sig_north, (sig_north[0], y_rows[0]), (p2_x, y_rows[0])], fill="#CA8A04", width=6)
    d.line([sig_east, (1870, sig_east[1]), (1870, y_rows[2]), (p2_x, y_rows[2])], fill="#DC2626", width=6)
    d.line([sig_south, (1880, sig_south[1]), (1880, y_rows[3]), (p2_x, y_rows[3])], fill="#2563EB", width=6)
    d.line([sig_west, (sig_west[0], 1130), (1420, 1130), (1420, 1352), (1892, 1352), (1892, y_rows[4]), (p2_x, y_rows[4])], fill="#334155", width=6)

    # Cap colours are only an example (any colour works): the switches are named by position + function.
    draw_pocket_sw(north_xy[0], north_xy[1], "N · ASK", "Pin 22", "#CA8A04", "#EAB308", False)
    draw_pocket_sw(west_xy[0], west_xy[1], "W · LISTEN", "Pin 18", "#334155", "#1E293B", False)
    draw_pocket_sw(south_xy[0], south_xy[1], "S · BACK", "Pin 13", "#2563EB", "#2563EB", False)
    draw_pocket_sw(east_xy[0], east_xy[1], "E · SCAN", "Pin 11", "#DC2626", "#DC2626", False)

    draw_gnd_stub(gnd_north, 0, -40, align_r=True)
    draw_gnd_stub(gnd_west, -20, 0, align_r=True)
    draw_gnd_stub(gnd_south, -26, -30, align_r=True)
    draw_gnd_stub(gnd_east, 0, -65, align_r=True)

    draw_pin_pill(p2_x, y_rows[0], "Pin 22", ("North · ASK (Bot-Right leg)", f"{ab_mm} mm wire -> Pi Pin 22"), "#EAB308")
    draw_wago5_card(p2_x, y_rows[1], "SAME WAGO Levers 3 & 4", "Twist 2+2 BLK 120mm", "Shares Pin 14 via L5!")
    draw_pin_pill(p2_x, y_rows[2], "Pin 11", ("East · SCAN (Bot-Right leg)", f"{ab_mm} mm wire -> Pi Pin 11"), "#DC2626")
    draw_pin_pill(p2_x, y_rows[3], "Pin 13", ("South · BACK (Bot-Right leg)", f"{ab_mm} mm wire -> Pi Pin 13"), "#2563EB")
    draw_pin_pill(p2_x, y_rows[4], "Pin 18", ("West · LISTEN (Bot-Right leg)", f"{ab_mm} mm wire -> Pi Pin 18"), "#334155")

    d.rounded_rectangle([1248, 1392, 2328, 1438], radius=10, fill=PANEL_CREAM, outline=PANEL_LINE, width=1)
    d.text((1788, 1415), "Press a cap onto each stem. Cap colours here are only an example: any colour works.", font=font(13, True), fill=INK, anchor="mm")

    save_page(page, "03")


# ===========================================================================
# STEP 04: Light Gem — Adafruit #2226 NeoPixel Jewel 7 Soldering
# ===========================================================================
def build_step_04():
    jw_mm = WIR["jewel"]["mm"] if "jewel" in WIR else 120
    page, d = new_step_page(
        "04",
        "Light Gem (optional): #2226 NeoPixel Jewel 7 (5V WAGO + Direct Pi Pins)",
        f"YES on 5V: Red PWR (bare tip) -> +5V WAGO Lever 3 · NO WAGO on Blk/Grn: GND -> Pin 20 & DATA IN -> Pin 36 (direct sockets)",
        parts_strip=[
            ("part", PCB_BLACK, "1×", "#2226 NeoPixel Jewel"),
            ("part", CREME, "1×", "5k Diffuser Gem"),
            ("wire", "#DC2626", f"3×{jw_mm}", "Red->WAGO · Blk/Grn->Pi"),
            ("part", "#FEF3C7", "Hot glue", "No screws (Step 08)"),
        ],
    )

    # Left Panel: Front vs Flat Back Side Soldering of #2226 NeoPixel Jewel 7
    d.rounded_rectangle([40, 168, 1284, 1456], radius=24, fill=PANEL_BG, outline=PANEL_LINE, width=2)
    d.text((68, 206), "1 · SOLDER 3 WIRES ON THE FLAT BACK OF #2226 NEOPIXEL JEWEL", font=font(19, True), fill=ACCENT, anchor="lm")
    d.text((68, 236), "Keep front 7-LED face flat against 5k diffuser · Solder wires exiting straight off the back pads · Leave DATA OUT empty", font=font(14, False), fill=MUTED, anchor="lm")

    # Top-left sub-card: Front 7-LED Face (Reference — DO NOT SOLDER HERE)
    d.rounded_rectangle([68, 266, 516, 736], radius=18, fill=PANEL_CREAM, outline=PANEL_LINE, width=2)
    d.text((292, 296), "FRONT FACE (7 RGB LEDS UP)", font=font(15, True), fill=INK, anchor="mm")
    d.text((292, 320), "Faces UP into 5k gem — keep solder-free", font=font(13, False), fill=MUTED, anchor="mm")

    fcx, fcy, fr = 292, 514, 142
    d.ellipse([fcx - fr, fcy - fr, fcx + fr, fcy + fr], fill="#1E2229", outline="#0F172A", width=4)
    # 2x M2 mounting holes at top/bottom (r = 9.5 mm on Ø23 mm -> ~0.82 * fr)
    for my in (fcy - 114, fcy + 114):
        d.ellipse([fcx - 15, my - 15, fcx + 15, my + 15], fill=GOLD, outline="#111827", width=2)
        d.ellipse([fcx - 7, my - 7, fcx + 7, my + 7], fill=PANEL_CREAM, outline="#111827", width=1)
    d.text((fcx + 26, fcy - 114), "M2", font=font(12, True), fill="#FDE047", anchor="lm")
    d.text((fcx + 26, fcy + 114), "M2", font=font(12, True), fill="#FDE047", anchor="lm")

    # 1 center + 6 ring 5050 RGB LEDs
    led_pts = [(fcx, fcy)] + [
        (int(fcx + 76 * math.cos(math.radians(a))), int(fcy + 76 * math.sin(math.radians(a))))
        for a in range(0, 360, 60)
    ]
    glow_cols = ["#FDE047", "#F97316", "#EC4899", "#8B5CF6", "#38BDF8", "#34D399", "#FB7185"]
    for (lx, ly), gc in zip(led_pts, glow_cols):
        d.rounded_rectangle([lx - 18, ly - 18, lx + 18, ly + 18], radius=4, fill="#F8FAFC", outline="#94A3B8", width=2)
        d.ellipse([lx - 11, ly - 11, lx + 11, ly + 11], fill=gc)

    # Main Back-Side Soldering Diagram (Right of Front card + full lower width)
    d.rounded_rectangle([540, 266, 1256, 1160], radius=20, fill="#F3EFE6", outline=ESPRESSO, width=3)
    d.text((898, 300), "BACK SIDE OF #2226 — SOLDER 3 WIRES HERE", font=font(17, True), fill=ESPRESSO, anchor="mm")
    d.text((898, 326), "Read silkscreen labels on back: PWR (5V) · GND · DATA IN · DATA OUT (empty)", font=font(13, False), fill=MUTED, anchor="mm")

    bcx, bcy, br = 760, 660, 210
    d.ellipse([bcx - br, bcy - br, bcx + br, bcy + br], fill="#1E2229", outline="#0F172A", width=5)
    for my in (bcy - 170, bcy + 170):
        d.ellipse([bcx - 20, my - 20, bcx + 20, my + 20], fill=GOLD, outline="#111827", width=2)
        d.ellipse([bcx - 10, my - 10, bcx + 10, my + 10], fill="#F3EFE6", outline="#111827", width=2)

    # 4 labeled solder pads on back of #2226: PWR (5V), GND, DATA IN, DATA OUT (empty)
    pad_defs = [
        ("PWR", "5V In", (bcx + 70, bcy - 105), "#DC2626", True, (985, 456), "PWR (5V) -> +5V WAGO", f"Red {jw_mm}mm (bare) -> WAGO L3"),
        ("GND", "Ground", (bcx + 95, bcy - 22), "#111827", True, (985, 592), "GND -> Pi Pin 20", f"Blk {jw_mm}mm (socket, NO WAGO)"),
        ("DATA IN", "Signal In", (bcx + 80, bcy + 68), "#10B981", True, (985, 728), "DATA IN -> Pi Pin 36", f"Grn {jw_mm}mm (socket, NO WAGO)"),
        ("DATA OUT", "Leave Open", (bcx - 95, bcy + 20), None, False, None, "", ""),
    ]

    for pname, psub, (px, py), pcol, used, pill_xy, ptitle, pdesc in pad_defs:
        if used:
            tx, ty = pill_xy
            d.line([(px, py), (tx, ty + 28)], fill=pcol, width=7)
            d.rounded_rectangle([px - 22, py - 16, px + 22, py + 16], radius=6, fill=GOLD, outline="#FFFFFF", width=2)
            d.ellipse([px - 9, py - 9, px + 9, py + 9], fill=pcol, outline="#FFFFFF", width=2)
            d.text((px - 30, py - 6), pname, font=font(15, True), fill="#FFFFFF", anchor="rm")
            d.text((px - 30, py + 12), psub, font=font(12, False), fill="#FDE047", anchor="rm")

            d.rounded_rectangle([tx, ty, 1238, ty + 62], radius=11, fill="#FFFFFF", outline=pcol, width=3)
            d.text((tx + 14, ty + 20), ptitle, font=font(15, True), fill=pcol, anchor="lm")
            d.text((tx + 14, ty + 43), pdesc, font=font(12, True), fill=INK, anchor="lm")
        else:
            d.rounded_rectangle([px - 22, py - 16, px + 22, py + 16], radius=6, fill="#475569", outline="#94A3B8", width=2)
            d.text((px, py - 30), "DATA OUT", font=font(14, True), fill="#CBD5E1", anchor="mm")
            d.text((px, py + 32), "LEAVE EMPTY", font=font(13, True), fill="#FCA5A5", anchor="mm")

    d.rounded_rectangle([568, 956, 1228, 1134], radius=14, fill="#FFFFFF", outline=PANEL_LINE, width=2)
    d.text((592, 986), "DOES LIGHT GEM GO TO WAGO OR PI?", font=font(15, True), fill=ACCENT, anchor="lm")
    d.multiline_text(
        (592, 1014),
        "• Red PWR (5V) = YES, WAGO! Leave end bare -> +5V WAGO Lever 3 (with Speaker Red).\n"
        "• Black GND & Green DATA IN = NO WAGO! Female sockets -> Pi Pin 20 & Pin 36.\n"
        "• Solder to DATA IN (never DATA OUT); keep front 7-LED face flat against 5k.",
        font=font(14, False), fill=INK, spacing=6,
    )

    # Bottom-left summary strip (under Front card)
    d.rounded_rectangle([68, 760, 516, 1160], radius=18, fill=PANEL_CREAM, outline=PANEL_LINE, width=2)
    d.text((292, 796), f"CUT 3 WIRES ({jw_mm} mm / {jw_mm / 25.4:.1f}\")", font=font(16, True), fill=INK, anchor="mm")
    for idx_w, (wcol, wlbl, wdest) in enumerate([
        ("#DC2626", f"Red · {jw_mm} mm (bare tip)", "PWR -> +5V WAGO Lever 3 (Step 06)"),
        ("#111827", f"Black · {jw_mm} mm (socket)", "GND -> Pi Pin 20 (direct, NO WAGO)"),
        ("#10B981", f"Green · {jw_mm} mm (socket)", "DATA IN -> Pi Pin 36 (direct, NO WAGO)"),
    ]):
        wy = 842 + idx_w * 96
        d.rounded_rectangle([90, wy, 494, wy + 76], radius=12, fill="#FFFFFF", outline=wcol, width=2)
        d.ellipse([108, wy + 24, 136, wy + 52], fill=wcol)
        d.text((150, wy + 25), wlbl, font=font(15, True), fill=INK, anchor="lm")
        d.text((150, wy + 50), wdest, font=font(13, False), fill=MUTED, anchor="lm")

    d.rounded_rectangle([68, 1190, 1256, 1428], radius=16, fill=GREEN_SOFT, outline=GREEN, width=2)
    d.text((662, 1226), "WHY 5V WAGO FOR LIGHT GEM PWR (NOT 3.3V)?", font=font(16, True), fill=GREEN, anchor="mm")
    d.multiline_text(
        (662, 1264),
        "WS2812 RGB LEDs need 5V for true blue/white colors and draw up to ~130 mA — clamping Red PWR into\n"
        "+5V WAGO Lever 3 keeps LED current off the Pi's 3.3V mic/display rail while RP1 PIO drives Pin 36.",
        font=font(15, False), fill=INK, align="center", anchor="mm", spacing=6,
    )

    # Top-Right: Pi 5 40-Pin Header Landmark Map (ONLY Pin 20 & Pin 36 lit on Pi — Red PWR goes to +5V WAGO!)
    d.rounded_rectangle([1312, 168, 2360, 742], radius=24, fill=PANEL_BG, outline=PANEL_LINE, width=2)
    active = {20: "#374151", 36: "#10B981"}
    pins = draw_pi5_landmark_base(d, 1344, 236, bw=880, bh=310, active_pins=active, show_fitplus=True, compact=True)
    stamp_pi5_active_pins(d, pins, active)

    # Side-by-side: WAGO card (Red PWR) vs Direct Pi Sockets (Black GND + Green DATA IN)
    d.rounded_rectangle([1340, 578, 1828, 722], radius=14, fill="#FFF7ED", outline="#DC2626", width=3)
    for li_j in range(3):
        lx_j = 1356 + li_j * 28
        d.rounded_rectangle([lx_j, 608, lx_j + 22, 692], radius=4, fill="#F97316", outline="#9A3412", width=2)
        d.text((lx_j + 11, 650), str(li_j + 1), font=font(12, True), fill="#FFFFFF", anchor="mm")
    d.text((1452, 614), "YES — RED PWR -> +5V WAGO L3", font=font(15, True), fill="#DC2626", anchor="lm")
    d.text((1452, 646), "Bare stripped tip (no Pi socket!)", font=font(13, True), fill=INK, anchor="lm")
    d.text((1452, 672), "Twists with Speaker Red in Step 06", font=font(13, False), fill=MUTED, anchor="lm")

    d.rounded_rectangle([1844, 578, 2332, 722], radius=14, fill="#FFFFFF", outline="#10B981", width=3)
    d.text((1864, 614), "NO WAGO — DIRECT PI SOCKETS", font=font(15, True), fill="#0E7A4B", anchor="lm")
    d.text((1864, 648), "• Black GND -> Pi Pin 20", font=font(14, True), fill=INK, anchor="lm")
    d.text((1864, 678), "• Green DATA IN -> Pi Pin 36", font=font(14, True), fill=INK, anchor="lm")

    # Bottom-Right: How #2226 + 5k Diffuser Mount into Upper-Right of 02_upper_control_deck (in Step 08)
    d.rounded_rectangle([1312, 768, 2360, 1456], radius=24, fill=PANEL_BG, outline=PANEL_LINE, width=2)
    d.text((1344, 808), "2 · HOW IT MOUNTS IN DECK BEZEL (STEP 08 PREVIEW)", font=font(18, True), fill=ESPRESSO, anchor="lm")
    d.text((1344, 838), "Upper-right circular window of 02_upper_control_deck (next to speaker grille)", font=font(14, False), fill=MUTED, anchor="lm")

    # Side section of Deck + 5k Diffuser + #2226 Jewel in its collar (no screws: a dab of hot glue holds it)
    sx_m = 1836
    # 1. Creme deck roof
    d.rounded_rectangle([1436, 916, 2236, 984], radius=10, fill=CREME, outline=ESPRESSO, width=3)
    d.rectangle([1686, 912, 1986, 988], fill=PANEL_BG)
    d.text((1556, 950), "02_deck (face-down)", font=font(14, True), fill=ESPRESSO, anchor="mm")
    # Collar walls around the Jewel, hanging down from the deck underside
    for bx_j in (1656, 2016):
        d.rounded_rectangle([bx_j - 18, 984, bx_j + 18, 1152], radius=4, fill=CREME, outline=ESPRESSO, width=3)

    # 2. 5k Translucent Diffuser Disc seated in window
    d.rounded_rectangle([1696, 932, 1976, 1020], radius=14, fill="#FAF6EE", outline=ACCENT, width=3)
    d.text((sx_m, 976), "1 · 05k_light_diffuser", font=font(15, True), fill=ACCENT, anchor="mm")

    # 3. #2226 Jewel PCB (LEDs facing DOWN into 5k when deck is face-down = LEDs UP when playing!)
    d.rounded_rectangle([1626, 1154, 2046, 1202], radius=8, fill="#1E2229", outline="#0F172A", width=3)
    for lx_s in range(1720, 1960, 38):
        d.rectangle([lx_s - 10, 1138, lx_s + 10, 1154], fill="#FDE047", outline="#B45309", width=1)
    d.text((sx_m, 1178), "2 · #2226 Jewel (7 LEDs face into 5k)", font=font(15, True), fill="#FFFFFF", anchor="mm")

    # 4. No screws: a dab of hot glue at the collar edge + 3 wires exiting the back
    for bx_j in (1656, 2016):
        d.ellipse([bx_j - 16, 1190, bx_j + 16, 1216], fill="#FEF3C7", outline="#B45309", width=2)
    d.text((1656, 1244), "hot glue", font=font(14, True), fill=INK, anchor="mm")
    d.text((2016, 1244), "hot glue", font=font(14, True), fill=INK, anchor="mm")

    for wx_j, wc_j in [(1806, "#DC2626"), (1836, "#111827"), (1866, "#10B981")]:
        d.line([(wx_j, 1202), (wx_j, 1300)], fill=wc_j, width=6)
    d.text((sx_m, 1326), "Red (bare) -> +5V WAGO L3 · Black -> Pin 20 · Green -> Pin 36", font=font(15, True), fill=INK, anchor="mm")

    d.rounded_rectangle([1348, 1364, 2324, 1426], radius=12, fill=PANEL_CREAM, outline=PANEL_LINE, width=1)
    d.text((1836, 1395), "Skipping the Light Gem? Print solid 05l_light_blank instead of 5k (zero wires needed).", font=font(14, False), fill=MUTED, anchor="mm")

    save_page(page, "04")


# ===========================================================================
# STEP 05: 5-Pin Sky GPS + Tan Ceramic Patch Soldering
# ===========================================================================
def build_step_05():
    gps_mm = WIR["gps"]["mm"]
    page, d = new_step_page(
        "05",
        "5-Pin GPS Module & u.FL Ceramic Patch",
        f"Cut 4× {gps_mm} mm wires · UART crossover: TXD -> Pin 10 (RXD0), RXD -> Pin 8 (TXD0) · Leave PPS open",
        parts_strip=[
            ("part", PCB_BLUE, "1×", "5-Pin GPS PCB"),
            ("part", "#D8BA8C", "1×", "25×25 Tan Patch"),
            ("wire", "#10B981", f"4×{gps_mm}", "28-30 AWG Wires"),
            ("part", "#CBD5E1", "1×", "Hot Glue"),
        ],
    )
    d.rounded_rectangle([40, 168, 2360, 1456], radius=26, fill=PANEL_BG, outline=PANEL_LINE, width=2)

    active = {8: "#0EA5E9", 10: "#10B981", 17: "#F97316", 25: "#374151"}
    pins = draw_pi5_landmark_base(d, 720, 244, bw=960, bh=340, active_pins=active, show_fitplus=True, compact=True)

    # Bottom-Left: Huge Spacious 5-Pin GPS Breakout + Tan Patch
    gx0, gy0, gw, gh = 84, 760, 1520, 654
    d.rounded_rectangle([gx0, gy0, gx0 + gw, gy0 + gh], radius=24, fill="#F8F6F0", outline="#CBD5E1", width=3)

    px0, py0, pw, ph = gx0 + 70, gy0 + 132, 820, 420
    d.rounded_rectangle([px0, py0, px0 + pw, py0 + ph], radius=24, fill=PCB_BLUE, outline="#0F2952", width=5)
    for mx, my in [(px0 + 38, py0 + ph - 38), (px0 + pw - 38, py0 + ph - 38)]:
        d.ellipse([mx - 14, my - 14, mx + 14, my + 14], fill=GOLD, outline="#0F2952", width=2)
        d.ellipse([mx - 6, my - 6, mx + 6, my + 6], fill=PCB_BLUE)
    d.text((px0 + pw // 2 - 40, py0 + 275), "5-PIN GPS BREAKOUT MODULE\n(UART0 · Live Field Coordinates)", font=font(23, True), fill="#FFFFFF", align="center", anchor="mm")

    ufx, ufy = px0 + pw - 74, py0 + 275
    ant_x0, ant_y0 = gx0 + 1040, gy0 + 132
    d.rounded_rectangle([ant_x0 - 24, ant_y0 - 20, ant_x0 + 404, ant_y0 + 420], radius=22, fill=GREEN_SOFT, outline=GREEN, width=3)
    d.text((ant_x0 + 190, ant_y0 + 14), "25.5 mm DECK ROOF POCKET", font=font(17, True), fill=GREEN, anchor="mm")
    d.rounded_rectangle([ant_x0 + 65, ant_y0 + 54, ant_x0 + 315, ant_y0 + 294], radius=18, fill="#D8BA8C", outline="#78350F", width=4)
    d.ellipse([ant_x0 + 172, ant_y0 + 156, ant_x0 + 208, ant_y0 + 192], fill="#E2E8F0", outline="#334155", width=3)
    d.text((ant_x0 + 190, ant_y0 + 252), "TAN CERAMIC PATCH", font=font(17, True), fill="#451A03", anchor="mm")
    d.text((ant_x0 + 190, ant_y0 + 350), "Glue CERAMIC SIDE UP (to the roof)\nLoop u.FL coax gently (R >= 5 mm)!", font=font(17, True), fill=INK, align="center", anchor="mm")

    pills = []
    draw_bezier_wire(d, (ufx + 12, ufy), (ant_x0 + 65, ant_y0 + 174), (ufx + 110, ufy - 90), (ant_x0 - 30, ant_y0 + 260), "#38BDF8", width=7, label="Snap u.FL Coax (R>=5mm)", label_t=0.5, deferred_labels=pills)

    gps_pads = [
        ("VCC", "3.3V In", "#F97316", 17, 0.30),
        ("GND", "Ground", "#374151", 25, 0.44),
        ("TXD", "-> Pi RXD0", "#10B981", 10, 0.34),
        ("RXD", "<- Pi TXD0", "#0EA5E9", 8, 0.52),
        ("PPS", "(EMPTY)", None, None, 0.5),
    ]
    for i, (pname, psub, pcol, tpin, lt) in enumerate(gps_pads):
        gx_p = px0 + 106 + i * 150
        gy_p = py0 + 64
        if pcol:
            draw_bezier_wire(
                d, (gx_p, gy_p - 22), pins[tpin],
                (gx_p, 640), (pins[tpin][0], 540),
                pcol, width=8, label=f"GPS {pname} · {gps_mm}mm -> Pin {tpin}", label_t=lt, deferred_labels=pills,
            )
            d.ellipse([gx_p - 22, gy_p - 22, gx_p + 22, gy_p + 22], fill=pcol, outline="#FFFFFF", width=3)
            d.text((gx_p, gy_p + 40), pname, font=font(20, True), fill="#FFFFFF", anchor="mm")
            d.text((gx_p, gy_p + 66), psub, font=font(14, True), fill="#BAE6FD", anchor="mm")
        else:
            d.ellipse([gx_p - 18, gy_p - 18, gx_p + 18, gy_p + 18], fill="#334155", outline="#94A3B8", width=2)
            d.text((gx_p, gy_p + 40), "PPS", font=font(18, True), fill="#94A3B8", anchor="mm")
            d.text((gx_p, gy_p + 66), psub, font=font(14, True), fill="#FCA5A5", anchor="mm")

    d.ellipse([ufx - 22, ufy - 22, ufx + 22, ufy + 22], fill=GOLD, outline="#111", width=3)
    d.ellipse([ufx - 8, ufy - 8, ufx + 8, ufy + 8], fill="#111")
    d.text((ufx, ufy + 38), "u.FL Jack", font=font(15, True), fill="#FDE047", anchor="mm")

    d.rounded_rectangle([gx0 + 24, gy0 + 18, gx0 + 820, gy0 + 72], radius=12, fill="#FFFFFF", outline="#CBD5E1", width=2)
    draw_section_hdr(d, (gx0 + 40, gy0 + 45), 1, f"5-PIN GPS -> PI 5 PINS 17, 25, 10, 8 (4× {gps_mm} mm)", INK)

    # Bottom-Right: UART Crossover Visual Check Card
    d.rounded_rectangle([1640, 760, 2316, 1414], radius=24, fill=PANEL_CREAM, outline=PANEL_LINE, width=2)
    draw_section_hdr(d, (1672, 808), 2, "UART TX/RX CROSSOVER", ACCENT)
    d.multiline_text(
        (1672, 862),
        f"• VCC (Orange, {gps_mm} mm) -> Pi Pin 17\n  (3.3V INNER ROW — NO WAGO!)\n\n"
        f"• GND (Black, {gps_mm} mm)  -> Pi Pin 25\n  (Dedicated GND — NO WAGO)\n\n"
        f"• TXD (Green, {gps_mm} mm)  -> Pi Pin 10\n  (GPS transmits -> Pi RXD0)\n\n"
        f"• RXD (Blue, {gps_mm} mm)   -> Pi Pin 8\n  (GPS receives <- Pi TXD0)\n\n"
        "• PPS (5th hole)         -> Leave open\n\n"
        "• Press the gold u.FL plug straight down\n  onto the GPS jack until it clicks.",
        font=font(18, True), fill=INK, spacing=6,
    )

    stamp_pi5_active_pins(d, pins, active)
    flush_wire_pills(d, pills)

    save_page(page, "05")


# ===========================================================================
# STEP 06: Power Harness — Direct #4755->VIN + +5V WAGO & GND WAGO -> Pololu + Pi 5
# ===========================================================================
def build_step_06():
    chg_mm = WIR["chg"]["mm"]
    gin_mm = WIR["boostin_neg"]["mm"]
    vout_mm = WIR["boostin_pos"]["mm"]
    v5_mm = WIR["boostout_5v"]["mm"]
    g5_mm = WIR["boostout_gnd"]["mm"]
    sw_mm = WIR["switch"]["mm"]
    dir_vin_mm = WIR["vin"]["mm"] if "vin" in WIR else 160

    page, d = new_step_page(
        "06",
        "Power Harness: Direct #4755 -> Pololu VIN, +5V WAGO & GND WAGO",
        "No WAGO needed on +VBAT (#4755 BATT+ goes direct to Pololu VIN) · 1 wire per Pololu hole · +5V WAGO feeds Pi + Spk + Light Gem",
        parts_strip=[
            ("part", "#1D4ED8", "1×", "#5035 Battery"),
            ("part", PCB_BLACK, "1×", "#4755 Charger"),
            ("part", "#F97316", "2×", "+5V & GND WAGOs"),
            ("part", PCB_TEAL, "1×", "Pololu 5V + Sw"),
        ],
    )
    d.rounded_rectangle([40, 168, 2360, 1456], radius=26, fill=PANEL_BG, outline=PANEL_LINE, width=2)

    active = {2: "#DC2626", 4: "#EF4444", 6: "#374151", 9: "#1E293B"}
    pins = draw_pi5_landmark_base(d, 1340, 244, bw=880, bh=320, active_pins=active, show_fitplus=True, compact=True)

    bx0, by0, bw_b, bh_b = 76, 220, 410, 520
    d.rounded_rectangle([bx0, by0, bx0 + bw_b, by0 + bh_b], radius=34, fill="#1D4ED8", outline="#1E3A8A", width=5)
    for cx_c in (bx0 + 78, bx0 + 205, bx0 + 332):
        d.rounded_rectangle([cx_c - 52, by0 + 28, cx_c + 52, by0 + bh_b - 28], radius=26, fill="#2563EB", outline="#60A5FA", width=2)
    d.rounded_rectangle([bx0 + 34, by0 + 150, bx0 + bw_b - 34, by0 + 350], radius=16, fill="#1E3A8A")
    d.multiline_text((bx0 + bw_b // 2, by0 + 250), "ADAFRUIT #5035\n3-Cell 10,050 mAh Pack\n66.6 × 55.3 × 18.7 mm\n(Keep the factory JST plug)", font=font(18, True), fill="#FFFFFF", align="center", anchor="mm", spacing=6)
    d.rounded_rectangle([bx0 + 20, by0 + bh_b - 78, bx0 + 300, by0 + bh_b - 18], radius=10, fill="#FDE047")
    d.text((bx0 + 160, by0 + bh_b - 48), "Leads exit WEST-SOUTH corner", font=font(15, True), fill="#111827", anchor="mm")

    cx0, cy0, cw, ch = 550, 220, 440, 520
    d.rounded_rectangle([cx0, cy0, cx0 + cw, cy0 + ch], radius=22, fill=PCB_BLACK, outline="#475569", width=5)
    for mx, my in [(cx0 + 28, cy0 + 28), (cx0 + cw - 28, cy0 + 28), (cx0 + 28, cy0 + ch - 28), (cx0 + cw - 28, cy0 + ch - 28)]:
        d.ellipse([mx - 11, my - 11, mx + 11, my + 11], fill=GOLD, outline="#111", width=2)
    d.text((cx0 + cw // 2, cy0 + 44), "ADAFRUIT #4755 CHARGER", font=font(19, True), fill="#FFFFFF", anchor="mm")
    d.rounded_rectangle([cx0 + 36, cy0 + 78, cx0 + 230, cy0 + 154], radius=10, fill="#334155", outline="#F87171", width=3)
    d.line([(cx0 + 46, cy0 + 88), (cx0 + 220, cy0 + 144)], fill="#EF4444", width=4)
    d.text((cx0 + 133, cy0 + 116), "× SNIP DC JACK\n3 LEGS FLUSH!", font=font(14, True), fill="#FECACA", align="center", anchor="mm")

    jst_x, jst_y = cx0 + 54, cy0 + 265
    d.rounded_rectangle([jst_x - 28, jst_y - 42, jst_x + 56, jst_y + 42], radius=8, fill="#F8FAFC", outline="#111", width=3)
    d.text((jst_x + 14, jst_y), "BATT\nJST", font=font(15, True), fill="#111", align="center", anchor="mm")
    draw_bezier_wire(d, (bx0 + bw_b, by0 + 265), (jst_x - 28, jst_y - 10), (bx0 + bw_b + 25, by0 + 255), (jst_x - 45, jst_y - 10), "#EF4444", 7)
    draw_bezier_wire(d, (bx0 + bw_b, by0 + 285), (jst_x - 28, jst_y + 12), (bx0 + bw_b + 25, by0 + 285), (jst_x - 45, jst_y + 12), "#111827", 7)

    d.rounded_rectangle([cx0 + 236, cy0 + 190, cx0 + cw - 24, cy0 + 320], radius=12, fill="#064E3B", outline="#34D399", width=3)
    b_pos = (cx0 + cw - 44, cy0 + 228)
    b_gnd = (cx0 + cw - 44, cy0 + 284)
    d.text((cx0 + 252, cy0 + 228), "BATT (+)", font=font(17, True), fill="#FFF", anchor="lm")
    d.text((cx0 + 252, cy0 + 284), "GND (-)", font=font(17, True), fill="#D1FAE5", anchor="lm")

    d.rounded_rectangle([cx0 + 236, cy0 + 344, cx0 + cw - 24, cy0 + 436], radius=12, fill="#450A0A", outline="#F87171", width=2)
    d.text((cx0 + 326, cy0 + 390), "× LOAD OUT\nLEAVE EMPTY!", font=font(15, True), fill="#FCA5A5", align="center", anchor="mm")

    d.rounded_rectangle([cx0 + cw // 2 - 58, cy0 + ch - 26, cx0 + cw // 2 + 58, cy0 + ch + 16], radius=8, fill="#CBD5E1", outline="#111", width=3)
    d.text((cx0 + cw // 2, cy0 + ch - 5), "USB-C CHARGE", font=font(13, True), fill="#111", anchor="mm")

    def draw_wago_block(wx, wy, title_w, border_c, lev_txts):
        d.rounded_rectangle([wx, wy, wx + 236, wy + 206], radius=14, fill="#F1F5F9", outline=border_c, width=4)
        d.text((wx + 118, wy - 18), title_w, font=font(17, True), fill=border_c, anchor="mm")
        holes_l, holes_r = [], []
        for li in range(3):
            ly = wy + 22 + li * 60
            d.rounded_rectangle([wx + 30, ly, wx + 206, ly + 42], radius=7, fill="#F97316", outline="#9A3412", width=3)
            d.text((wx + 118, ly + 21), lev_txts[li], font=font(12, True), fill="#FFFFFF", anchor="mm")
            holes_l.append((wx + 14, ly + 21))
            holes_r.append((wx + 222, ly + 21))
            d.ellipse([wx + 6, ly + 13, wx + 22, ly + 29], fill="#1E293B")
            d.ellipse([wx + 214, ly + 13, wx + 230, ly + 29], fill="#1E293B")
        return holes_l, holes_r

    wl_5v, wr_5v = draw_wago_block(
        1078, 820, "+5V OUT WAGO 221-413", "#DC2626",
        ["1: Pololu VOUT (1 wire)", "2: 2× Red -> Pi 2 & 4", "3: Spk 5V + Gem 5V"],
    )
    wl_gnd, wr_gnd = draw_wago_block(
        1078, 1110, "GND WAGO 221-413", "#1E293B",
        ["1: #4755 GND (1 wire)", "2: Pololu + Sw GND", "3: 2× Blk -> Pi 6 & 9"],
    )
    d.rounded_rectangle([1032, 1336, 1368, 1434], radius=12, fill=AMBER_SOFT, outline="#EA580C", width=2)
    d.multiline_text((1200, 1385), "3.3V vs 5V RULE:\n• +5V WAGO (Red) = Pi 2&4 + Spk + Gem\n• 3.3V (Orange) = Pi 1 & 17 ONLY (no WAGO!)", font=font(13, True), fill=INK, align="center", anchor="mm", spacing=4)

    px0, py0, pw_p, ph_p = 1455, 840, 620, 290
    d.rounded_rectangle([px0, py0, px0 + pw_p, py0 + ph_p], radius=22, fill=PCB_TEAL, outline="#115E59", width=5)
    for mx, my in [(px0 + 38, py0 + ph_p - 38), (px0 + pw_p - 38, py0 + 38)]:
        d.ellipse([mx - 12, my - 12, mx + 12, my + 12], fill=GOLD, outline="#115E59", width=2)
    d.rounded_rectangle([px0 + 380, py0 + 148, px0 + 575, py0 + 266], radius=18, fill="#334155", outline="#94A3B8", width=3)
    d.text((px0 + 477, py0 + 207), "Pololu U3V70A\nSET TO 5.15 V\n(or U3V70F5)", font=font(15, True), fill="#CCFBF1", align="center", anchor="mm")

    pol_holes = {}
    for idx_p, (pname, _pcol) in enumerate([("VIN", "#EF4444"), ("GND", "#1E293B"), ("VOUT", "#DC2626"), ("EN", "#F59E0B")]):
        pol_holes[pname] = (px0 + 105 + idx_p * 136, py0 + 62)

    sw_x0, sw_y0 = 1455, 1185
    d.rounded_rectangle([sw_x0, sw_y0, sw_x0 + 620, sw_y0 + 245], radius=20, fill="#F8F6F0", outline=AMBER, width=3)
    d.rounded_rectangle([sw_x0 + 100, sw_y0 + 96, sw_x0 + 340, sw_y0 + 162], radius=8, fill="#CBD5E1", outline="#111", width=3)
    d.rectangle([sw_x0 + 140, sw_y0 + 66, sw_x0 + 190, sw_y0 + 96], fill="#111827")
    d.text((sw_x0 + 220, sw_y0 + 129), "SS12D00 BODY", font=font(14, True), fill="#111827", anchor="mm")
    sw_p1 = (sw_x0 + 135, sw_y0 + 184)
    sw_p2 = (sw_x0 + 220, sw_y0 + 184)
    sw_p3 = (sw_x0 + 305, sw_y0 + 184)

    pills = []
    # 1) Direct wire: #4755 BATT (+) -> Pololu VIN (1 wire, zero WAGO!)
    draw_bezier_wire(d, b_pos, (pol_holes["VIN"][0], py0 + 42), (1240, b_pos[1] - 10), (pol_holes["VIN"][0] - 20, 560), "#9F1239", 8, f"VBAT 3.7V Direct -> VIN ({dir_vin_mm}mm)", 0.30, pills)
    # 2) #4755 GND (-) -> GND WAGO Lever 1; Lever 2 -> Pololu GND (1 wire) + Slide Switch center (twisted in L2!)
    draw_bezier_wire(d, b_gnd, wl_gnd[0], (1024, b_gnd[1] + 120), (1024, wl_gnd[0][1]), "#111827", 8, f"{chg_mm} mm", 0.55, pills)
    draw_bezier_wire(d, wr_gnd[1], (pol_holes["GND"][0], py0 + 82), (1385, wr_gnd[1][1] - 10), (pol_holes["GND"][0] - 40, py0 + 185), "#111827", 8, f"Pololu GND {gin_mm}mm", 0.44, pills)
    draw_bezier_wire(d, sw_p2, wr_gnd[1], (sw_x0 + 40, sw_y0 + 215), (1380, wr_gnd[1][1] + 28), "#374151", 6, f"Sw GND {sw_mm}mm (-> L2)", 0.36, pills)

    # 3) GND WAGO Lever 3 -> TWO full-length parallel Black wires twisted in L3 -> Pi Pin 6 AND Pi Pin 9!
    draw_bezier_wire(d, wl_gnd[2], pins[6], (956, 1210), (956, 510), "#1E293B", 7, f"2× Blk ({g5_mm}mm) in GND L3 -> Pins 6 & 9", 0.66, pills)
    draw_bezier_wire(d, (wl_gnd[2][0], wl_gnd[2][1] + 5), pins[9], (974, 1226), (982, 535), "#334155", 6)

    # 4) Switch outer pin -> Pololu EN (1 wire!)
    draw_bezier_wire(d, sw_p3, (pol_holes["EN"][0], py0 + 82), (sw_x0 + 560, sw_y0 + 180), (pol_holes["EN"][0] + 80, py0 + 200), "#F59E0B", 6, f"EN {sw_mm} mm", 0.44, pills)

    # 5) Pololu VOUT (1 wire!) -> +5V WAGO Lever 1; Lever 2 -> TWO full-length parallel Red wires twisted in L2 -> Pi Pin 2 AND Pi Pin 4!
    draw_bezier_wire(d, (pol_holes["VOUT"][0], py0 + 42), wr_5v[0], (pol_holes["VOUT"][0], 735), (1385, wr_5v[0][1] - 10), "#DC2626", 8, f"VOUT -> +5V L1 ({vout_mm}mm, 1 wire!)", 0.44, pills)
    draw_bezier_wire(d, (wr_5v[1][0], wr_5v[1][1] - 4), pins[2], (1348, 830), (pins[2][0] - 8, 550), "#DC2626", 7, f"2× Red ({v5_mm}mm) in +5V L2 -> Pins 2 & 4", 0.61, pills)
    draw_bezier_wire(d, (wr_5v[1][0], wr_5v[1][1] + 5), pins[4], (1368, 845), (pins[4][0] + 6, 560), "#EF4444", 6)

    d.ellipse([b_pos[0] - 14, b_pos[1] - 14, b_pos[0] + 14, b_pos[1] + 14], fill="#EF4444", outline="#FFF", width=3)
    d.ellipse([b_gnd[0] - 14, b_gnd[1] - 14, b_gnd[0] + 14, b_gnd[1] + 14], fill="#111827", outline="#FFF", width=3)

    for idx_p, (pname, pcol) in enumerate([("VIN", "#EF4444"), ("GND", "#1E293B"), ("VOUT", "#DC2626"), ("EN", "#F59E0B")]):
        hx, hy = pol_holes[pname]
        d.ellipse([hx - 20, hy - 20, hx + 20, hy + 20], fill=pcol, outline="#FFFFFF", width=3)
        d.text((hx, hy), str(idx_p + 1), font=font(15, True), fill="#111" if pname == "EN" else "#FFF", anchor="mm")
        d.text((hx, hy + 34), pname, font=font(18, True), fill="#FFFFFF", anchor="mm")

    d.rounded_rectangle([sw_x0 + 16, sw_y0 + 12, sw_x0 + 470, sw_y0 + 50], radius=10, fill="#FFFFFF", outline=AMBER, width=2)
    d.text((sw_x0 + 28, sw_y0 + 31), "SS12D00 3-PIN SLIDE SWITCH (+ 5m Clamp)", font=font(17, True), fill=AMBER, anchor="lm")
    for spx, spy, sc, sl in [(sw_p1[0], sw_p1[1], "#94A3B8", "EMPTY"), (sw_p2[0], sw_p2[1], "#1E293B", "2:WAGO GND"), (sw_p3[0], sw_p3[1], "#F59E0B", "3:EN")]:
        d.rectangle([spx - 8, sw_y0 + 162, spx + 8, spy + 8], fill=sc, outline="#111", width=2)
        d.text((spx, spy + 26), sl, font=font(14, True), fill=INK if sc != "#94A3B8" else MUTED, anchor="mm")

    d.rounded_rectangle([1330, 962, 1446, 1020], radius=10, fill="#111827", outline="#DC2626", width=2)
    d.text((1388, 982), "Spk + Gem", font=font(12, True), fill="#FDE047", anchor="mm")
    d.text((1388, 1002), "into +5V L3", font=font(11, False), fill="#FFFFFF", anchor="mm")
    d.line([(wr_5v[2][0], wr_5v[2][1]), (1330, 990)], fill="#DC2626", width=5)

    stamp_pi5_active_pins(d, pins, active)
    flush_wire_pills(d, pills)

    d.rounded_rectangle([76, 780, 956, 1430], radius=22, fill=PANEL_CREAM, outline=ACCENT, width=2)
    draw_section_hdr(d, (104, 824), "!", "METER CHECK BEFORE CONNECTING PI 5", ACCENT)
    mx0, my0 = 112, 872
    d.rounded_rectangle([mx0, my0, mx0 + 250, my0 + 360], radius=22, fill="#FACC15", outline="#111827", width=3)
    d.rounded_rectangle([mx0 + 24, my0 + 26, mx0 + 226, my0 + 116], radius=10, fill="#1E293B", outline="#111", width=2)
    d.text((mx0 + 125, my0 + 71), "5.15 V DC", font=font(32, True, mono=True), fill="#4ADE80", anchor="mm")
    d.ellipse([mx0 + 65, my0 + 150, mx0 + 185, my0 + 270], fill="#1F2937", outline="#111", width=3)
    d.line([(mx0 + 125, my0 + 210), (mx0 + 165, my0 + 170)], fill="#FACC15", width=5)
    d.text((mx0 + 125, my0 + 314), "Probe VOUT & GND", font=font(16, True), fill="#111827", anchor="mm")

    for badge, (sy_m, txt_m, col_m) in zip([1, 2, 3, 4, "!", "i"], [
        (880, "Keep Pi 5 unplugged during check.", INK),
        (930, "U3V70A: switch ON, turn the trimmer\nuntil VOUT reads 5.15 V (no load).", INK),
        (1012, "Probe Pololu VOUT (3) & GND (2):\n• Switch ON  = 5.10 – 5.20 V\n• Switch OFF = 0.00 V", INK),
        (1124, "Switch OFF -> Connect Pins 2, 4, 6, 9.", GREEN),
        (1176, "Never power Pi 5 USB-C directly;\ncharge only via #4755 bottom port.", RED),
        (1260, "Power traps & fixes: docs/POWER.md\n(2 A JST plug, 1.0 A default charge,\nbulk capacitors, flat-pack boot).", ACCENT),
    ]):
        draw_step_circle(d, (414, sy_m + 12), badge, fill=RED if badge == "!" else ACCENT, r=17)
        d.multiline_text((444, sy_m), txt_m, font=font(18, True), fill=col_m, spacing=6)

    save_page(page, "06")


# ===========================================================================
# STEP 07: Pi 5 40-Pin Header Map & Bench Smoke Test
# ===========================================================================
def build_step_07():
    N_SOCKETS = sum(1 for p in S.DATA["gpio_pins"] if p["color"])   # used header pins (29)
    page, d = new_step_page(
        "07",
        "Pi 5 40-Pin Header Map & Bench Test",
        f"1 female socket per pin ({N_SOCKETS} total · {40 - N_SOCKETS} empty) · Only 3 WAGOs total (+5V, Power GND, All-Buttons GND)",
        parts_strip=[
            ("part", PCB_GREEN, str(N_SOCKETS), "Active GPIO Sockets"),
            ("ribbon", "#E8892B", "300mm", "DISPLAY FPC"),
            ("ribbon", "#C2410C", "300mm", "CAMERA FPC"),
            ("ribbon", "#2563EB", "250mm", "12-Pin Ribbon"),
        ],
    )
    # Left: 3D X-ray open clamshell routing render
    d.rounded_rectangle([40, 168, 920, 1456], radius=26, fill=PANEL_BG, outline=PANEL_LINE, width=3)
    d.text((480, 210), "3D X-RAY HARNESS & RIBBON CHECK", font=font(21, True), fill=INK, anchor="mm")
    A = paste_3d(page, "raw_06_open_routing_3d", [56, 258, 904, 1420], pad=24)

    draw_callout_tag(d, A("dsi_lid"), (60, 300), 1, f"DSI {RIB['dsi']['stock_mm']} mm", f"{RT['dsi_lane'].capitalize()} lane -> {RT['dsi_port']}", "#E8892B")
    draw_callout_tag(d, A("csi_lid"), (60, 455), 2, f"CSI {RIB['csi']['stock_mm']} mm", f"{RT['csi_lane'].capitalize()} lane -> {RT['csi_port']}", "#C2410C")
    draw_callout_tag(d, A("ffc_lid"), (898, 880), 3, f"12p Ribbon {RIB['ffc']['stock_mm']} mm", "Traces 1..8 (Top <-> Bottom)", "#2563EB", align_right=True)
    draw_callout_tag(d, A("mic_wire"), (898, 340), 4, f"Mic 5× {WIR['mic']['mm']} mm", "Along the east wall (no clips)", GREEN, align_right=True)

    # Right Top: Complete 27-Pin Pi 5 Landmark Header!
    d.rounded_rectangle([950, 168, 2360, 740], radius=26, fill=PANEL_BG, outline=PANEL_LINE, width=3)
    all_active = {p["pin"]: p["color"] for p in S.DATA["gpio_pins"] if p["color"]}
    pins = draw_pi5_landmark_base(d, 1080, 248, bw=1080, bh=390, active_pins=all_active, show_fitplus=True, compact=False)
    stamp_pi5_active_pins(d, pins, all_active)

    # Color-coded subsystem legend pills under Pi 5 — 3.3V ORANGE vs 5V RED front and center!
    leg_items = [
        ("#F97316", "3.3V ONLY (Orange · Inner 1, 17 · NO WAGO): Sharp+Mic (1), GPS (17)"),
        ("#DC2626", "5V RAIL (Red · +5V WAGO <-> Outer 2, 4): Pololu + Pi + Spk + Light Gem"),
        ("#7C3AED", "5j/5i Buttons (1× WAGO -> 14): 11, 13, 14, 16, 18, 22, 29, 31, 37"),
        ("#10B981", f"Signals & Direct GNDs: Adapter ({BASE_GND_PIN},12..38) · Gem (20,36) · GPS (8,10,25) · Spk (33,39)"),
    ]
    lx_cur, ly_cur = 976, 668
    for lcol, ltxt in leg_items[:2]:
        d.ellipse([lx_cur, ly_cur - 8, lx_cur + 16, ly_cur + 8], fill=lcol, outline="#111")
        d.text((lx_cur + 24, ly_cur), ltxt, font=font(14, True), fill=INK, anchor="lm")
        lx_cur += 680
    lx_cur, ly_cur = 976, 704
    for lcol, ltxt in leg_items[2:]:
        d.ellipse([lx_cur, ly_cur - 8, lx_cur + 16, ly_cur + 8], fill=lcol, outline="#111")
        d.text((lx_cur + 24, ly_cur), ltxt, font=font(14, True), fill=INK, anchor="lm")
        lx_cur += 680

    # Right Bottom: Complete Wire Cut Ruler & Bench Smoke Test Checklist
    d.rounded_rectangle([950, 768, 2360, 1456], radius=26, fill=PANEL_BG, outline=PANEL_LINE, width=3)
    d.text((984, 808), "WIRE BUNDLE LENGTH RULER & BENCH SMOKE-TEST CHECKLIST", font=font(21, True), fill=INK, anchor="lm")

    jw_mm = WIR["jewel"]["mm"] if "jewel" in WIR else 120
    wire_visuals = [
        ("SHARP", WIR["sharp"]["count"], WIR["sharp"]["mm"], "#3B82F6", "Step 01 · Sharp -> Top Adapter Traces 1..5"),
        ("BASE CONV", WIR["baseconv"]["count"], WIR["baseconv"]["mm"], "#2563EB", f"Step 01 · Bottom Adapter Traces 1..8 -> Pi (1,12,15,19,23,{BASE_GND_PIN},35,38)"),
        ("MIC", 5, WIR["mic"]["mm"], "#10B981", "Step 02 · INMP441 -> Top Adapter Traces 1, 2, 6, 7, 8 (L/R->GND on mic)"),
        ("SPEAKER", WIR["spk"]["count"], WIR["spk"]["mm"], "#F59E0B", "Step 02 · #3885 -> Pin 33 (SIG), Pin 39 (GND), +5V WAGO L3"),
        ("5j / 5i BTNS", 17, WIR["action"]["mm"], "#7C3AED", f"Step 03 · 8 Sig ({WIR['dpad']['mm']}/{WIR['action']['mm']}) + 8 BLK (120) -> 5-lever WAGO -> Pin 14", "17× 120–145 mm"),
        ("LIGHT GEM", 3, jw_mm, "#10B981", "Step 04 · #2226 NeoPixel Jewel -> Pin 36 (DIN), Pin 20 (GND), +5V WAGO"),
        ("GPS", WIR["gps"]["count"], WIR["gps"]["mm"], "#F97316", "Step 05 · 5-Pin GPS -> Pins 17, 25, 10, 8"),
        ("POWER", 10, WIR["boostout_gnd"]["mm"], "#DC2626", "Step 06 · Direct BATT+->VIN · +5V WAGO & Power GND WAGO", "10× 70–210 mm"),
    ]
    wy = 846
    for tag, cnt, mm, col, dest, *lab in wire_visuals:
        bw_px = int((mm / 200.0) * 340)
        d.line([(988, wy + 16), (988 + bw_px, wy + 16)], fill="#111827", width=10)
        d.line([(988, wy + 16), (988 + bw_px, wy + 16)], fill=col, width=6)
        d.rounded_rectangle([1008, wy + 1, 1152, wy + 31], radius=6, fill="#FEF3C7", outline="#D97706", width=2)
        d.text((1080, wy + 16), tag, font=font(12, True, mono=True), fill="#111827", anchor="mm")
        d.text((1356, wy + 16), lab[0] if lab else f"{cnt}× {mm} mm", font=font(16, True, mono=True), fill=INK, anchor="lm")
        d.text((1508, wy + 16), dest, font=font(15, False), fill=INK, anchor="lm")
        wy += 55

    d.rounded_rectangle([984, 1304, 2326, 1428], radius=16, fill=GREEN_SOFT, outline=GREEN, width=3)
    d.text((1655, 1340), "BENCH SMOKE TEST BEFORE PACKING SHELLS (ONCE HINGE PRINT FINISHES):", font=font(18, True), fill=GREEN, anchor="mm")
    d.text((1655, 1384), "Switch ON -> Pi boots on battery -> Sharp + Mic + Speaker + 8 Buttons + Light Gem + GPS all pass!", font=font(16, True), fill=INK, anchor="mm")

    save_page(page, "07")


# ===========================================================================
# STEP 08: Pack Lower Tub (Panel A) & Populate Control Deck (Panel B)
# ===========================================================================
def build_step_08():
    page, d = new_step_page(
        "08",
        "Lower Tub & Control Deck Assembly",
        "Leave 7a for Step 10 · WAGOs entries up in South rails · GPS card in West-wall slot · 4 screws per cradle · Snug only",
        parts_strip=[
            ("screw", "#64748B", "6×", "M2 × 5 mm"),
            ("screw", "#2563EB", "4×", "M2.5 × 4 mm"),
            ("screw", "#0E7A4B", "15×", "M2.5 × 5 mm"),
        ],
    )
    d.rounded_rectangle([40, 168, 1184, 1456], radius=26, fill=PANEL_BG, outline=PANEL_LINE, width=3)
    d.text((76, 212), "A · PACK LOWER PALM TUB (01_bottom_tub_shell)", font=font(22, True), fill=TERRA, anchor="lm")
    At = paste_3d(page, "raw_10a_pack_tub", [60, 260, 1164, 1384], pad=22)

    draw_compass_pill(d, (612, 262), "NORTH / HINGE EDGE (7a GOES ON IN STEP 10)", "#1E293B", dir_tri="N")
    draw_compass_pill(d, (612, 1416), "SOUTH / USB-C EDGE (WAGOS ENTRIES UP)", "#475569", dir_tri="S")

    draw_callout_tag(d, At("sw_clamp"), (64, 520), 1, "SS12D00 + 5m Clamp", "1× M2.5×5 mm", ACCENT)
    draw_callout_tag(d, At("batt"), (64, 1110), 2, "#5035 Battery on 9 Pads", "7.05 mm vault under · leads West-South", "#1D4ED8")
    draw_callout_tag(d, At("wago_r"), (680, 1320), 3, "+5V, GND & Btn WAGOs", "Entries up in South floor rails", "#D97706")
    draw_callout_tag(d, At("pololu"), (1154, 1080), 4, "Pololu U3V70A (5.15 V)", "2× M2×5 diagonal (or U3V70F5)", PCB_TEAL, align_right=True)
    draw_callout_tag(d, At("pi"), (1154, 420), 5, "Pi 5 + Active Cooler", "4× M2.5×5 · keep vents clear", GREEN, align_right=True)

    d.rounded_rectangle([1216, 168, 2360, 1456], radius=26, fill=PANEL_BG, outline=PANEL_LINE, width=3)
    d.text((1252, 212), "B · POPULATE DECK FACE-DOWN (02_upper_control_deck)", font=font(22, True), fill="#57534E", anchor="lm")
    Ad = paste_3d(page, "raw_10b_pack_deck", [1236, 250, 2340, 1390], pad=22)

    draw_callout_tag(d, Ad("spk"), (1244, 340), 6, "Speaker + Light Gem + Adapter", "Spk 4× M2×5 · Gem: hot glue, no screws", PCB_BLACK)
    draw_callout_tag(d, Ad("pill_5n"), (2330, 390), 7, "5e Pill + 5n Keeper", "2× M2.5×5 (0 wires!)", TERRA, align_right=True)
    draw_callout_tag(d, Ad("gps_patch"), (2330, 620), 8, "Tan GPS Patch in Roof Pocket", "Ceramic side up · PCB in West slot", GREEN, align_right=True)
    draw_callout_tag(d, Ad("action_5i"), (1244, 860), 9, "5i Buttons + 5j D-Pad", "4× M2.5×5 EACH cradle (+ 5s shims)", ESPRESSO)
    draw_callout_tag(d, Ad("chg"), (1244, 1290), 10, "#4755 USB-C Charger", "4× M2.5×4 at South notch", BLUE)

    save_page(page, "08")


# ===========================================================================
# STEP 09: Upper Flip-Lid Sub-Assembly — Ring FIRST + M2×3 camera screws + Outside->In Waveshare
# ===========================================================================
def build_step_09():
    page, d = new_step_page(
        "09",
        "Upper Lid: Camera Ring, Displays, Mic & Loose Ribbons",
        "05d window + 06_camera_ring from inside first · Ribbons into camera and display before screwing · Camera 4× M2×3 · Main display 4× M2.5×5 outside-in",
        parts_strip=[
            ("part", TERRA, "1×", "06_camera_ring first"),
            ("screw", "#EF4444", "4×", "M2×3 (camera)"),
            ("screw", "#2563EB", "4+2", "M2.5×4 (Sharp + mic)"),
            ("screw", "#0E7A4B", "4×", "M2.5×5 (main display)"),
        ],
    )
    d.rounded_rectangle([40, 168, 1184, 1456], radius=26, fill=PANEL_BG, outline=PANEL_LINE, width=2)
    d.text((76, 212), "A · INSIDE LID: RING 6 FIRST, THEN CAM 3 (4× M2×3)", font=font(20, True), fill=INK, anchor="lm")
    Aa = paste_3d(page, "raw_12a_lid_cam_mic", [56, 258, 1100, 1295], pad=24)

    rc = Aa("cam_ring")
    cp = Aa("cam_pcb")
    cs = Aa("cam_screw")
    mr = Aa("mic_ret")
    lc = Aa("lid_conv")

    draw_bold_arrow(d, (cs[0], cs[1] + 18), (rc[0], rc[1] + 74), col=RED, width=6, head=18)
    draw_callout_tag(d, rc, (68, 560), 1, "05d window, then 06_camera_ring", "Both from inside · ring rim down", TERRA)
    draw_callout_tag(d, cp, (68, 395), 2, "Camera Module 3 second", "Plug its ribbon in first · housing into ring", PCB_GREEN)
    draw_callout_tag(d, cs, (68, 290), 3, "4× M2 × 3 mm only", "Blind bores are 2.0 mm deep", RED)
    draw_callout_tag(d, mr, (1166, 300), 4, "INMP441 Mic in its cup", "Hot glue, or optional 5p + 2× M2.5×4", ESPRESSO, align_right=True)
    draw_callout_tag(d, lc, (1166, 1180), 5, "Snap Lid 12p Adapter in", "ZIF faces South toward hinge", "#2563EB", align_right=True)

    d.rounded_rectangle([68, 1320, 1156, 1432], radius=16, fill=PANEL_CREAM, outline=ACCENT, width=2)
    d.text((612, 1356), "CAMERA BOSSES: 4× M2 × 3 mm SCREWS ONLY", font=font(19, True), fill=RED, anchor="mm")
    d.text((612, 1398), "The blind bores are 2.0 mm deep. A longer screw bottoms out before it clamps the camera.", font=font(16, False), fill=INK, anchor="mm")

    d.rounded_rectangle([1216, 168, 2360, 1456], radius=26, fill=PANEL_BG, outline=PANEL_LINE, width=3)
    d.text((1252, 212), "B · LOOSE RIBBONS (NO FOLDING), OUTSIDE->IN SCREWS & SHARP BEZEL", font=font(20, True), fill=INK, anchor="lm")
    Ab = paste_3d(page, "raw_12b_lid_screens_ribbons", [1230, 250, 2040, 1160], pad=16)

    draw_callout_tag(d, Ab("dsi_rib"), (2336, 780), 6, f"DSI {RIB['dsi']['stock_mm']} mm", f"Loose -> {RT['dsi_lane'].upper()} lane", "#E8892B", align_right=True)
    draw_callout_tag(d, Ab("csi_rib"), (1244, 980), 7, f"CSI {RIB['csi']['stock_mm']} mm + FFC {RIB['ffc']['stock_mm']}", f"CSI {RT['csi_lane'].upper()} · FFC under {RT['ffc_under']}", "#C2410C")
    draw_callout_tag(d, Ab("bezel_4"), (1244, 315), 8, "Sharp on 04_bezel (4× M2.5×4)", "Never M2.5×5 · 8b + bumpers in corners", "#57534E")

    ins_box = [1750, 960, 2336, 1432]
    d.rounded_rectangle(ins_box, radius=20, fill=PANEL_CREAM, outline=ACCENT, width=4)
    draw_step_circle(d, (1792, 994), 9, fill=ACCENT, r=16)
    d.text((1818, 994), "REAR VIEW: 4× M2.5×5 OUTSIDE -> IN!", font=font(17, True), fill=ACCENT, anchor="lm")
    Ac = paste_3d(page, "raw_12c_ws_rear_screws", [1766, 1020, 2320, 1368], pad=8)
    for sk in ("ws_s0", "ws_s1", "ws_s2", "ws_s3"):
        sx_i, sy_i = Ac(sk)
        draw_bold_arrow(d, (sx_i, sy_i - 26), (sx_i, sy_i + 22), col=ACCENT, width=5, head=14)
    d.text((2043, 1402), "Display ribbon plugged in first · all 4 into the display's own standoffs", font=font(13, True), fill=INK, anchor="mm")

    d.rounded_rectangle([1244, 1190, 1726, 1432], radius=16, fill=BLUE_SOFT, outline=BLUE, width=3)
    d.text((1485, 1230), "LEAVE BEZEL UN-CLICKED", font=font(18, True), fill=BLUE, anchor="mm")
    d.multiline_text(
        (1485, 1322),
        "Test-seat 04_bezel's 1.35 mm\ntongue now, then click shut\nin Step 10 after the 5-swing\nhinge ribbon flex test!",
        font=font(16, True), fill=INK, align="center", anchor="mm", spacing=6,
    )

    save_page(page, "09")


# ===========================================================================
# STEP 10: Click hinge (07b built-in stop + 07a knuckles), ribbon lay-in, 07c cap & snap closure
# ===========================================================================
def build_step_10():
    page, d = new_step_page(
        "10",
        "Epoxy-Potted Click Hinge, Ribbon Lay-In & Snap Closure",
        "Two-part epoxy in 07b + right 07a (PLA solid) · 4.5 mm tenons into tub mortises · 2× M2.5×6/8 · 07c at 172° stop",
        parts_strip=[
            ("part", ESPRESSO, "1 set", "07b + 07a + 07c (PLA)"),
            ("screw", "#2563EB", "2+8", "M2.5×6 (07b + corners)"),
            ("screw", "#0E7A4B", "2×", "M2.5×6/8 (07a -> tub)"),
            ("screw", "#64748B", "2×", "M2×5 (07c @ 172°)"),
        ],
    )
    d.rounded_rectangle([40, 168, 1220, 1456], radius=26, fill=PANEL_BG, outline=PANEL_LINE, width=2)
    d.text((76, 212), "A · EPOXY-POTTED HINGE (07b + 07a TENONS -> TUB MORTISES)", font=font(20, True), fill=ESPRESSO, anchor="lm")
    Ah = paste_3d(page, "raw_13a_click_hinge_exploded", [58, 250, 1202, 1150], pad=22)

    cb = Ah("cart_body")
    kb = Ah("key_block")
    b7 = Ah("barrel_7b")
    slv = Ah("sleeve_split")
    kl = Ah("knuckle_l")
    kr = Ah("knuckle_r")
    kr0 = Ah("knuckle_r0")

    draw_bold_arrow(d, (cb[0] - 30, cb[1] - 6), (b7[0] + 250, b7[1] + 42), col=ACCENT, width=6, head=18)
    draw_bold_arrow(d, (slv[0] + 26, slv[1] + 4), (b7[0] - 262, b7[1] - 4), col=BLUE, width=6, head=18)

    draw_callout_tag(d, cb, (1192, 252), 1, "Cartridge -> 07b, body first", "Pot in epoxy to stop · outer vent bleeds", ACCENT, align_right=True)
    draw_callout_tag(d, b7, (450, 300), 2, "07b barrel -> lid (2× M2.5×6)", "Open 35 mm trough: ribbons lay in", ESPRESSO)
    draw_callout_tag(d, slv, (72, 300), 3, "Split steel sleeve (left)", "Light press into left 07a · no glue", BLUE)
    draw_callout_tag(d, kl, (72, 860), 4, "07a left knuckle -> tub mortise", "4.5 mm tenon · 1× M2.5×6 (or ×8)", ESPRESSO)
    draw_callout_tag(d, kb, (1192, 1146), 5, "Key block -> right knuckle", "Pot in two-part epoxy (jelly on seam)", GREEN, align_right=True)
    draw_callout_tag(d, kr, (390, 990), 6, "07a right knuckle: 90° (smooth)", "4.5 mm tenon · 1× M2.5×6/8 · or 0°", ACCENT)
    draw_callout_tag(d, kr0, (390, 1100), 7, "Alternative: 0° (V-notch)", "Dial ≈0°/180° -> 0° · ≈90°/270° -> 90°", "#64748B")

    d.rounded_rectangle([68, 1186, 1192, 1432], radius=16, fill=PANEL_CREAM, outline=PANEL_LINE, width=2)
    d.text((630, 1222), "HINGE NOTES", font=font(18, True), fill=ESPRESSO, anchor="mm")
    d.multiline_text(
        (98, 1250),
        "• Print 07a, 07b and 07c in PLA (not PETG), 6 perimeters, 100% solid. Dry-fit the 0° or 90°\n"
        "  right knuckle first (from the hinge coupon dial) so the lid closes flat before mixing epoxy.\n"
        "• Wipe petroleum jelly on the spinning cartridge seam, then pot the body into 07b (to its stop)\n"
        "  and the key block into right 07a with two-part epoxy (4 shear-key grooves + outer vent).\n"
        "• Drop both 4.5 mm tenons into the tub mortises, bolt 2× M2.5×6 (or ×8), close lid and cure\n"
        "  fully before cycling (metal-filled epoxy: 15–24 h; 5-min epoxy: 1 h+). Hard open stop: 172°.",
        font=font(15, False), fill=INK, spacing=4,
    )

    d.rounded_rectangle([1250, 168, 2360, 1456], radius=26, fill=PANEL_BG, outline=PANEL_LINE, width=3)
    d.text((1284, 212), "B · CLOTH TAPE + 07c CAP (172° STOP) & SNAP-FIT CLOSURE", font=font(21, True), fill=GREEN, anchor="lm")
    Ac = paste_3d(page, "raw_13b_ribbon_cap_and_snap_close", [1270, 246, 2340, 1290], pad=20)

    d2 = Ac("deck_2")
    b4 = Ac("bezel_4")
    hinge_mid = ((b4[0] + d2[0]) * 0.5 + 15, b4[1] + 258)
    draw_bold_arrow(d, (b4[0] - 40, b4[1]), (b4[0] + 15, b4[1] - 18), col=GREEN, width=6, head=18)
    draw_bold_arrow(d, (d2[0], d2[1] - 40), (d2[0], d2[1] + 24), col=GREEN, width=6, head=18)

    draw_callout_tag(d, hinge_mid, (1278, 610), 8, "Latch at Pi, tape, 07c Ribbon Cap", "Swing 0°->172° 5× · 2× M2×5 at 172°", ESPRESSO)
    draw_callout_tag(d, b4, (1278, 320), 9, "Snap Lid Bezel 04 -> 03 (4 Latches)", "1.35 mm tongue · 0.00 mm flush", GREEN)
    draw_callout_tag(d, d2, (1278, 1180), 10, "Snap Control Deck 02 -> 01 (6 Latches)", "Check GPS coax bend R >= 5 mm · flush", BLUE)

    d.rounded_rectangle([1278, 1316, 2332, 1432], radius=16, fill=GREEN_SOFT, outline=GREEN, width=3)
    d.text((1805, 1352), "RIBBON SLOTS, CONFIG LINE & 8 CORNER SCREWS", font=font(18, True), fill=GREEN, anchor="mm")
    d.text((1805, 1384), f"Display -> {RT['dsi_port']} · Camera -> {RT['csi_port']} · config: dtoverlay=waveshare_35DSI,35E (no ,dsi0)", font=font(15, True), fill=INK, anchor="mm")
    d.text((1805, 1410), "Then 8× M2.5×6: 4 lid corners + 4 tub corners (long ≥40 mm round-shaft driver)", font=font(15, True), fill=INK, anchor="mm")

    save_page(page, "10")


# ===========================================================================
# STEP 11: Reference — Print Plates 1 (Terracotta) & 2 (Creme)
# ===========================================================================
def draw_slicer_strip(d: ImageDraw.ImageDraw, x0, y0, w, rows, title="PRUSASLICER SETTINGS"):
    d.rounded_rectangle([x0, y0, x0 + w, y0 + 220], radius=20, fill="#141821", outline="#111827", width=3)
    d.text((x0 + 26, y0 + 34), title, font=font(19, True), fill="#FDBA74", anchor="lm")
    ry = y0 + 74
    for k, v, warn in rows:
        d.text((x0 + 26, ry), k, font=font(17, False), fill="#94A3B8", anchor="lm")
        d.text((x0 + 215, ry), v, font=font(18, True, mono=True), fill="#FDE047" if warn else "#F8FAFC", anchor="lm")
        ry += 36


def _plate_file(p):
    return os.path.basename(p["file"])


def build_step_11():
    p1, p2 = S.plates()[0], S.plates()[1]
    page, d = new_step_page(
        "11",
        "Print Plates 1 (Terracotta) & 2 (Creme)",
        "0.20 mm STRUCTURAL · 4 perimeters · 20% gyroid · no supports · plain (non-metallic) PLA for 02_upper_control_deck",
        parts_strip=[
            ("part", TERRA, f"{len(p1['parts'])}×", "Plate 1: Terracotta"),
            ("part", CREME, f"{len(p2['parts'])}×", "Plate 2: Creme"),
        ],
    )
    d.rounded_rectangle([40, 168, 1184, 1456], radius=26, fill=PANEL_BG, outline=PANEL_LINE, width=3)
    d.text((76, 212), f"PLATE 1 · TERRACOTTA ({p1['hex']}) · {p1['est']}", font=font(21, True), fill=TERRA, anchor="lm")
    A1 = paste_3d(page, "raw_03_plate1", [60, 248, 1164, 1160], pad=20)
    for idx, (code, (dx, dy)) in enumerate([
        ("01_bottom_tub_shell", (-70, -110)),
        ("03_lid_back_shell", (70, -110)),
        ("06_camera_ring", (0, 95)),
    ], 1):
        tx, ty = A1(code)
        d.line([(tx + dx, ty + dy), (tx, ty)], fill="#FFF", width=5)
        d.line([(tx + dx, ty + dy), (tx, ty)], fill=TERRA, width=3)
        draw_step_circle(d, (tx + dx, ty + dy), idx, fill=TERRA, r=19)
    d.rounded_rectangle([68, 1190, 1156, 1428], radius=16, fill=PANEL_CREAM, outline="#E2DDD2", width=2)
    d.multiline_text(
        (94, 1216),
        f"Plate 1 parts (Terracotta · {_plate_file(p1)}):\n"
        "• (1) 01_bottom_tub_shell (40.1 mm deep, 9 pads, 2 hinge mortises) · (2) 03_lid_back_shell\n"
        "• (3) 06_camera_ring (legs down, 3 mm brim) · 05e pill cap + 05n keeper · 05m switch clamp\n"
        "• Print the camera fit coupon (coupon_camera.3mf, ~9 min) first to check your camera.",
        font=font(17, False), fill=INK, spacing=8,
    )

    d.rounded_rectangle([1216, 168, 2360, 1456], radius=26, fill=PANEL_BG, outline=PANEL_LINE, width=3)
    d.text((1252, 212), f"PLATE 2 · CREME ({p2['hex']}) · {p2['est']}", font=font(21, True), fill="#57534E", anchor="lm")
    A2 = paste_3d(page, "raw_04_plate2", [1236, 248, 2340, 1160], pad=20)
    tx8, ty8 = A2("08b_bumper_pedestals_x4")
    draw_callout_tag(d, (tx8, ty8), (1256, 1110), 4, "08b: 4 pedestals, 3 mm brim each", "Already split in the 3MF (STL: Split -> To objects)", BLUE)
    d.rounded_rectangle([1244, 1190, 2332, 1428], radius=16, fill=BLUE_SOFT, outline=BLUE, width=2)
    d.multiline_text(
        (1270, 1216),
        f"Plate 2 parts (Creme · {_plate_file(p2)} · plain PLA so GPS works):\n"
        "• 02_upper_control_deck (25.5 mm GPS roof pocket, 1.35 mm tongue, 51-hole grille)\n"
        "• 04_lid_front_bezel (flush 1.35 mm tongue + 4 snap latches)\n"
        "• 08b_bumper_pedestals_x4 + 05k_light_diffuser + 05d_rear_led_diffuser",
        font=font(17, False), fill=INK, spacing=8,
    )

    save_page(page, "11")


# ===========================================================================
# STEP 12: Reference — Print Plate 3 (hinge set, 100% solid) & Plate 4 (D-pad + hidden cradles)
# ===========================================================================
def build_step_12():
    p3, p4 = S.plates()[2], S.plates()[3]
    page, d = new_step_page(
        "12",
        "Print Plates 3 (Hinge Set) & 4 (D-Pad + Cradles)",
        "Plate 3: PLA (not PETG), 100% solid, 6 perimeters, 5 mm brim on 07b · Plate 4: Charcoal D-pad and hidden cradles",
        parts_strip=[
            ("part", ESPRESSO, f"{len(p3['parts'])}×", "Plate 3: Espresso PLA"),
            ("part", "#F59E0B", "5mm", "Brim on 07b"),
            ("part", CHARCOAL, f"{len(p4['parts'])}×", "Plate 4: Charcoal"),
        ],
    )
    d.rounded_rectangle([40, 168, 1480, 1456], radius=26, fill=PANEL_BG, outline=PANEL_LINE, width=3)
    d.text((76, 210), f"PLATE 3 · ESPRESSO PLA, 100% SOLID ({p3['hex']}) · {p3['est']}", font=font(22, True), fill=ESPRESSO, anchor="lm")
    A3 = paste_3d(page, "raw_05a_plate3", [60, 240, 1460, 1400], pad=24)

    draw_callout_tag(d, A3("brim_07b_hinge_lid_barrel"), (80, 330), 1, "07b Lid Barrel (69.5 mm)", "5 mm brim · epoxy pocket + stop", "#D97706")
    draw_callout_tag(d, A3("07a_hinge_knuckle_left"), (500, 290), 2, "07a Left Knuckle", "Split-sleeve · 4.5 mm tenon", ACCENT)
    draw_callout_tag(d, A3("07a_hinge_knuckle_right_0deg"), (820, 290), 3, "07a Right Knuckle · 0°", "V-notch · 4.5 mm tenon + vent", ESPRESSO)
    draw_callout_tag(d, A3("07a_hinge_knuckle_right_90deg"), (1440, 330), 4, "07a Right Knuckle · 90°", "Smooth · 4.5 mm tenon + vent", ESPRESSO, align_right=True)
    draw_callout_tag(d, A3("07c_hinge_ribbon_cap"), (1440, 1290), 5, "07c Ribbon Cap", "3 mm brim", GREEN, align_right=True)

    d.rounded_rectangle([1510, 168, 2360, 740], radius=26, fill=PANEL_BG, outline=PANEL_LINE, width=3)
    d.text((1542, 210), f"PLATE 4 · CHARCOAL ({p4['hex']}) · {p4['est']}", font=font(21, True), fill=CHARCOAL, anchor="lm")
    A4 = paste_3d(page, "raw_05b_plate4", [1530, 240, 2340, 720], pad=16)
    draw_callout_tag(d, A4("05a_dpad"), (1556, 300), 6, "05a Cross D-Pad", "Skirt flat on bed", CHARCOAL)
    draw_callout_tag(d, A4("05i_action_switch_cradle"), (2334, 300), 7, "05i / 05j Cradles", "Hidden inside the deck", "#57534E", align_right=True)
    draw_callout_tag(d, A4("05p_mic_retainer"), (2334, 690), 8, "05s Shims · 05p Mic Retainer", "Hidden parts", "#57534E", align_right=True)

    d.rounded_rectangle([1510, 768, 2360, 1456], radius=26, fill=PANEL_BG, outline=PANEL_LINE, width=3)
    draw_slicer_strip(d, 1538, 794, 794, [
        ("Preset", "0.20mm STRUCTURAL", False),
        ("Plate 3", "PLA · 6 Perims · 100%", True),
        ("Plate 4", "4 Perims · 20% Gyroid", False),
        ("Brim", "5 mm on 07b · 3 mm 07c", True),
    ], title="PRUSASLICER SETTINGS (NO SUPPORTS)")
    d.rounded_rectangle([1538, 1040, 2332, 1246], radius=16, fill=ACCENT_SOFT, outline=ACCENT, width=3)
    d.text((1564, 1076), "HINGE PLATE NOTES", font=font(19, True), fill=ACCENT, anchor="lm")
    d.multiline_text(
        (1564, 1110),
        "• Print 07a, 07b & 07c in PLA (not PETG), 100% solid.\n"
        "• Coupon (~27 min) dial: ≈0°/180° -> 0°, ≈90°/270° -> 90°.\n"
        "• 07b & right 07a: 4 shear-key grooves + vent for epoxy.\n"
        "• Action-button caps come with the switch kit.",
        font=font(17, False), fill=INK, spacing=7,
    )
    d.rounded_rectangle([1538, 1264, 2332, 1428], radius=16, fill="#EEF0F3", outline="#64748B", width=2)
    d.text((1564, 1298), "OPTIONAL STLS (hardware/stl/optional)", font=font(18, True), fill="#334155", anchor="lm")
    d.multiline_text(
        (1564, 1330),
        "Not on any plate: 05b/05c/05f/05g printed caps, 05h/05q 6 mm\nswitch cradles, 05l light blank, 08 TPU bumpers, fit coupons.",
        font=font(16, False), fill=MUTED, spacing=6,
    )

    save_page(page, "12")


# ===========================================================================
# STEP 13: Reference — Pi 5 + Active Cooler + microSD + Samsung FIT Plus
# ===========================================================================
def build_step_13():
    page, d = new_step_page(
        "13",
        "Pi 5, Active Cooler, microSD & Samsung FIT Plus",
        "Clip cooler flat · Slide microSD under left edge · Seat FIT Plus in middle blue USB 3.0 stack",
        parts_strip=[
            ("part", PCB_GREEN, "1×", "Raspberry Pi 5"),
            ("part", "#CBD5E1", "1×", "Active Cooler"),
            ("part", "#EF4444", "1×", "microSD (OS)"),
            ("part", "#1D4ED8", "1×", "Samsung FIT+ USB"),
        ],
    )
    box = [40, 168, 2360, 1456]
    d.rounded_rectangle(box, radius=26, fill=PANEL_BG, outline=PANEL_LINE, width=3)
    A = paste_3d(page, "raw_01_pi5_prep", [320, 196, 2040, 1410], pad=30)

    cx, cy = A("cooler")
    draw_bold_arrow(d, (cx, cy + 52), (cx, cy + 128), col=ACCENT, width=7, head=20)
    draw_callout_tag(d, (cx - 40, cy - 10), (96, 320), 1, "Clip Active Cooler flat", "Plug 4-pin fan into FAN header", ACCENT)

    sx, sy = A("microsd")
    draw_bold_arrow(d, (sx - 75, sy - 22), (sx - 8, sy + 4), col=RED, width=7, head=20)
    draw_callout_tag(d, (sx, sy), (84, 620), 2, "Slide microSD underneath", "Contacts UP · stays inside West wall", RED)

    fx, fy = A("fitplus")
    ux, uy = A("usb3")
    draw_bold_arrow(d, (fx + 40, fy + 20), (ux + 25, uy + 8), col=BLUE, width=7, head=20)
    draw_callout_tag(d, (fx, fy), (2300, 560), 3, "Samsung FIT Plus -> BLUE USB 3.0", "Middle stack (lower port) · stays inside tub", BLUE, align_right=True)

    gx, gy = A("gpio")
    draw_callout_tag(d, (gx - 90, gy), (2300, 290), 4, "40-Pin GPIO along TOP edge", "Under the cooler · Pin 1 [square] = left-inner", GREEN, align_right=True)

    draw_compass_pill(d, (1180, 208), "TOP / HINGE END (40-PIN GPIO EDGE)", "#1E293B", dir_tri="N")
    draw_compass_pill(d, (1180, 1416), "BOTTOM / USB-C CHARGER END (BATTERY BAY)", "#475569", dir_tri="S")
    draw_compass_pill(d, (410, 980), "WEST (microSD)", "#475569", dir_tri="W")
    draw_compass_pill(d, (1970, 960), "EAST (USB + ETHERNET)", "#1D4ED8", dir_tri="E")

    save_page(page, "13")


# ===========================================================================
# STEP 14: Reference — Bench Display & Camera Ribbon ZIF Orientation Key
# ===========================================================================
def build_step_14():
    page, d = new_step_page(
        "14",
        "Waveshare 3.5\" & Camera Module 3 ZIF Key",
        f"Power off before seating ribbons · Closed case uses {RIB['dsi']['stock_mm']} mm DISPLAY + {RIB['csi']['stock_mm']} mm CAMERA",
        parts_strip=[
            ("part", "#0F172A", "1×", "Waveshare 3.5\""),
            ("part", PCB_GREEN, "1×", "Camera Module 3"),
            ("ribbon", "#E8892B", "1×", "Display FPC"),
            ("ribbon", "#C2410C", "1×", "300 mm Cam FPC"),
        ],
    )
    lbox = [40, 168, 1520, 1456]
    d.rounded_rectangle(lbox, radius=26, fill=PANEL_BG, outline=PANEL_LINE, width=3)
    A = paste_3d(page, "raw_02_bench_ribbons", [60, 220, 1500, 1380], pad=24)

    m0 = A("mipi0")
    m1 = A("mipi1")
    scr = A("screen")
    cam = A("cam3")

    pills = []
    # m1 = the slot labelled CAM/DISP 1 (west, main display); m0 = CAM/DISP 0 (east, camera)
    draw_bezier_wire(d, m1, (scr[0] + 150, scr[1] + 40), (m1[0] - 40, m1[1] + 180), (scr[0] + 240, scr[1] + 160), "#E8892B", width=12, label=f"{RT['dsi_port']} -> 3.5\" DSI", label_t=0.58, deferred_labels=pills)
    draw_bezier_wire(d, m0, (cam[0], cam[1] - 35), (m0[0] + 40, m0[1] + 120), (cam[0] - 30, cam[1] - 90), "#C2410C", width=12, label=f"{RT['csi_port']} -> Cam 3 (15p)", label_t=0.45, deferred_labels=pills)
    flush_wire_pills(d, pills)

    draw_callout_tag(d, scr, (90, 260), 1, "Waveshare 3.5\" (15-pin ZIF)", "Contacts face UP, away from its board", "#E8892B")
    draw_callout_tag(d, m0, (1470, 280), 2, "Pi 5 CAM/DISP 0 & 1 (22-pin)", "Gold fingers face RIGHT -> Ethernet!", ACCENT, align_right=True)
    draw_callout_tag(d, cam, (1470, 1290), 3, "Pi Camera Module 3 (15-pin)", "Contacts face DOWN to the green board", "#C2410C", align_right=True)

    rbox = [1552, 168, 2360, 1456]
    d.rounded_rectangle(rbox, radius=26, fill=PANEL_BG, outline=PANEL_LINE, width=3)
    d.text((1956, 218), "ZIF LATCH VISUAL KEY (NO FORCE!)", font=font(24, True), fill=INK, anchor="mm")

    d.rounded_rectangle([1588, 264, 2324, 680], radius=20, fill=ACCENT_SOFT, outline=ACCENT, width=3)
    d.text((1618, 302), "A · At Pi 5 (Narrow 22-Pin End)", font=font(21, True), fill=ACCENT, anchor="lm")
    zx, zy = 1810, 490
    d.rounded_rectangle([zx - 170, zy - 90, zx + 170, zy + 90], radius=16, fill=PCB_GREEN, outline=PCB_DARK, width=3)
    d.rounded_rectangle([zx - 32, zy - 68, zx + 32, zy + 68], radius=6, fill="#F5EFE4", outline="#111", width=3)
    d.rectangle([zx - 26, zy - 58, zx - 10, zy + 58], fill="#1E293B")
    d.rectangle([zx + 8, zy - 58, zx + 24, zy + 58], fill=GOLD)
    d.rounded_rectangle([zx + 74, zy - 52, zx + 158, zy + 52], radius=6, fill="#CBD5E1", outline="#111", width=3)
    d.text((zx + 116, zy), "ETH /\nUSB ->", font=font(15, True), fill="#111", anchor="mm", align="center")
    d.text((zx - 102, zy), "<- HDMI\n(Black\nBacking)", font=font(14, True), fill="#FFF", anchor="mm", align="center")
    d.text((1956, 628), "Shiny GOLD FINGERS face RIGHT toward Ethernet!", font=font(18, True), fill=RED, anchor="mm")

    d.rounded_rectangle([1588, 708, 2324, 1060], radius=20, fill=GREEN_SOFT, outline=GREEN, width=3)
    d.text((1618, 746), "B · At Camera Module 3 (Wide 15-Pin End)", font=font(21, True), fill=GREEN, anchor="lm")
    cx0, cy0 = 1956, 890
    d.rounded_rectangle([cx0 - 200, cy0 - 70, cx0 + 200, cy0 + 20], radius=12, fill=PCB_GREEN, outline=PCB_DARK, width=3)
    d.text((cx0, cy0 - 42), "CAMERA 3 GREEN PCB", font=font(16, True), fill="#FFFFFF", anchor="mm")
    d.rounded_rectangle([cx0 - 95, cy0 - 8, cx0 + 95, cy0 + 28], radius=5, fill="#F5EFE4", outline="#111", width=3)
    d.rectangle([cx0 - 70, cy0 + 28, cx0 + 70, cy0 + 96], fill="#C2410C", outline="#111", width=2)
    d.rectangle([cx0 - 66, cy0 + 28, cx0 + 66, cy0 + 44], fill=GOLD)
    d.text((cx0, cy0 + 124), "Contacts face TOWARD green PCB · Black tape faces UP", font=font(17, True), fill=INK, anchor="mm")

    d.rounded_rectangle([1588, 1088, 2324, 1420], radius=20, fill=BLUE_SOFT, outline=BLUE, width=3)
    d.text((1618, 1128), "C · Which Pi slot (bench and case)", font=font(21, True), fill=BLUE, anchor="lm")
    d.rounded_rectangle([1618, 1166, 1940, 1386], radius=14, fill="#FFFFFF", outline="#93C5FD", width=2)
    d.text((1779, 1200), "SAME SLOTS ALWAYS", font=font(16, True), fill=MUTED, anchor="mm")
    d.multiline_text((1779, 1282), f"Display -> {RT['dsi_port']}\nCamera -> {RT['csi_port']}\n(read the board labels)", font=font(17, True), fill=INK, align="center", anchor="mm", spacing=8)
    d.rounded_rectangle([1968, 1166, 2294, 1386], radius=14, fill="#FFFFFF", outline=ACCENT, width=3)
    d.text((2131, 1200), "CONFIG.TXT", font=font(16, True), fill=ACCENT, anchor="mm")
    d.multiline_text((2131, 1282), "dtoverlay=\nwaveshare_35DSI,35E\n(no ,dsi0 · 300 mm cables)", font=font(17, True), fill=INK, align="center", anchor="mm", spacing=8)

    save_page(page, "14")


def build_all(force_3d=False):
    ensure_3d_renders(force=force_3d)
    builders = [
        build_step_01, build_step_02, build_step_03, build_step_04, build_step_05,
        build_step_06, build_step_07, build_step_08, build_step_09, build_step_10,
        build_step_11, build_step_12, build_step_13, build_step_14,
    ]
    for fn in builders:
        fn()
    print(f"[steps] built step_01..14.png in {S.rel(OUT_DIR)}")


if __name__ == "__main__":
    build_all(force_3d=("--regen" in sys.argv))
