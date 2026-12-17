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
Plan-view outlines of the two printed switch cradles (05j D-pad, 05i action buttons), seen pocket side up.

Pocket side up is also the view from the front of the device: +X = east (right), +Y = north (up), no mirroring.
All numbers are millimetres relative to the centre of each switch cluster and are copied from
hardware/cad/build_gemmadex.py (DPAD_X/DPAD_Y, BTN_CLUSTER_*, DPAD_BOSS_COORDS, ACT_BOSS_COORDS and the
`5j_DPad_12mmSwitch_Cradle` / `5i_Real_4Button_Cradle` boxes). Used by build_step_sheets.py (Step 03) and
build_diagrams.py (switch_cradles.png) so both pictures draw the same 4 screw holes per cradle.
"""
from PIL import Image, ImageDraw, ImageFilter

# Each cradle: union of rounded boxes (x0, x1, y0, y1, corner radius), clearance circles cut out of the edge
# (x, y, r), the 4 M2.5 screw holes, and the 4 switch centres with a "turned 90 degrees" flag.
CRADLES = {
    "5j": {
        # main plate X -49.20..-22.10, Y DPAD_Y +-20.20 (bevel 1.8) + narrower east plate X -23.50..-12.40, Y +-18.20
        "boxes": [(-19.60, 7.50, -20.20, 20.20, 1.8), (6.10, 17.20, -18.20, 18.20, 1.6)],
        "cuts": [],
        "holes": [(-12.70, 12.70), (-12.70, -12.70), (12.70, 12.70), (12.70, -12.70)],   # DPAD_BOSS_COORDS - DPAD_X/Y
        "switches": {"UP": (0.0, 12.70, False), "DOWN": (0.0, -12.70, False),
                     "LEFT": (-12.70, 0.0, True), "RIGHT": (12.70, 0.0, False)},
        "bump": (0.0, 0.0),
    },
    "5i": {
        # main X 23.25..48.20, NW block X 13.70..25.00 (Y -30.80..top), SW lobe X 5.90..18.20 (Y -31.25..-15.00)
        "boxes": [(-6.95, 18.00, -20.20, 20.20, 2.0), (-16.50, -5.20, -9.80, 20.20, 1.8), (-24.30, -12.00, -10.25, 6.00, 1.8)],
        # clearance for the deck's tub-corner screw at (+37.50, +0.80) = the notch in the top edge
        "cuts": [(7.30, 21.80, 4.45)],
        "holes": [(10.16, 12.70), (10.16, -12.70), (-10.16, 12.70), (-19.60, -6.60)],    # ACT_BOSS_COORDS - cluster
        "switches": {"N": (0.0, 12.70, False), "S": (0.0, -12.70, False),
                     "W": (-10.16, 0.0, False), "E": (10.16, 0.0, False)},
        "bump": None,
    },
}


def px(cx, cy, s, x, y):
    """Cradle mm -> image pixels (north up)."""
    return (cx + s * x, cy - s * y)


def draw_cradle(img, key, cx, cy, s, fill, outline, hole_fill="#FFFFFF", width=4):
    """Draw the cradle outline (union of its boxes minus edge cut-outs) and its 4 screw holes onto `img`.
    Returns {'holes': [(px, py)...], 'switches': {name: (px, py, turned90)}, 'bump': (px, py) or None}."""
    c = CRADLES[key]
    mask = Image.new("L", img.size, 0)
    md = ImageDraw.Draw(mask)
    for x0, x1, y0, y1, r in c["boxes"]:
        a, b = px(cx, cy, s, x0, y1), px(cx, cy, s, x1, y0)
        md.rounded_rectangle([a[0], a[1], b[0], b[1]], radius=int(r * s), fill=255)
    for x, y, r in c["cuts"]:
        p = px(cx, cy, s, x, y)
        md.ellipse([p[0] - r * s, p[1] - r * s, p[0] + r * s, p[1] + r * s], fill=0)
    inner = mask.filter(ImageFilter.MinFilter(2 * width + 1))
    img.paste(Image.new("RGB", img.size, outline), (0, 0), mask)
    img.paste(Image.new("RGB", img.size, fill), (0, 0), inner)
    d = ImageDraw.Draw(img)
    holes = []
    for x, y in c["holes"]:
        p = px(cx, cy, s, x, y)
        ro, ri = 3.1 * s, 1.35 * s
        d.ellipse([p[0] - ro, p[1] - ro, p[0] + ro, p[1] + ro], fill="#B8A693", outline=outline, width=2)
        d.ellipse([p[0] - ri, p[1] - ri, p[0] + ri, p[1] + ri], fill=hole_fill, outline=outline, width=2)
        holes.append(p)
    sw = {n: (*px(cx, cy, s, x, y), rot) for n, (x, y, rot) in c["switches"].items()}
    bump = px(cx, cy, s, *c["bump"]) if c["bump"] else None
    return {"holes": holes, "switches": sw, "bump": bump}
