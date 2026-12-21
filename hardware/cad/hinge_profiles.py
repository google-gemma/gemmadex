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
GemmaDex 2 click-hinge geometry: cartridge pocket + key-block socket profiles, pure Python (no bpy).

Used by hardware/cad/build_gemmadex.py (lid barrel 7b, right knuckle 7a, hinge fit coupon). Run it with plain
Python to print the profile statistics. All lengths are in millimetres. Profiles are CCW lists of (u, v) points
in the plane normal to the hinge axis.

Hardware: a clamshell replacement click-hinge kit (11 x 6 mm click/detent cartridge with a double-D key block,
plus a Ø6.5 x 4.4 mm split steel sleeve).

Where the numbers come from:
  - Cartridge pocket: the cartridge pocket is fitted to the commercially available clamshell replacement
    click-hinge cartridge and validated with printed fit coupons. It is built parametrically from a base
    circle, two flats and four V-rib tips/flanks.
  - Key-block socket: sized for the kit's stamped double-D key block and validated with the A/B/C sockets on
    the same printed fit coupon.

Clocking convention (used by the coupon dial and by the builder):
  - Angle 0 = the pocket's flat normal.
  - HINGE_KEY_CLOCK_DEG = angle from the pocket flat normal to the key-block flat normal, measured CCW while
    looking at the cartridge from its KEY-BLOCK end, with the cartridge sitting in its closed-lid detent.
    Both parts are 2-fold symmetric, so the value is taken mod 180.
"""

import math

# ---------------------------------------------------------------------------
# Cartridge pocket (fitted to the commercial cartridge; validated with printed fit coupons)
# ---------------------------------------------------------------------------
POCKET_R_BASE = 3.045        # base circle (Ø6.09)
POCKET_FLAT = 3.016          # each flat 3.016 from the axis (A/F 6.03)
POCKET_FLAT_HALF_DEG = 13.5  # flat ends at ±13.5° from the flat normal (r 3.10)
POCKET_RIB_TIP_R = 2.657     # 4 inward V-rib tips, r 2.657 (0.38-0.39 proud of the base circle)
POCKET_RIB_TIP_DEG = 26.7    # rib tips at ±26.7° about each flat normal
POCKET_RIB_FLANK_DEG = 38.6  # outer rib flank meets the base circle at ±38.6° (r 3.035)
POCKET_RIB_FLANK_R = 3.035
POCKET_LEN = 9.312           # straight through-bore length (z 0 = key-block end)
POCKET_FLAT_TO_SKIN_DEG = 20.0  # flat normal is 20° off the lid-skin normal, tilted toward the lid interior

# ---------------------------------------------------------------------------
# Key-block socket (double-D; holds the cartridge's stamped steel key block)
# ---------------------------------------------------------------------------
KEY_ROUND_D = 6.82           # round diameter of the double-D
KEY_FLATS_AF = 4.08          # across-flats
KEY_WASHER_D = 5.00          # central washer relief (pokes past the flats)
KEY_DEPTH = 1.70             # socket depth (flat floor)
KEY_SCREW_RELIEF_D = 2.60    # screw-head relief below the floor
KEY_SCREW_RELIEF_T = 0.60

# Fit-coupon variants for epoxy-potted fits (middle variant of each row is the default: pocket "+35", socket "E" 4.88 / 7.62)
POCKET_OFFSETS = ((0.25, "+25"), (0.35, "+35"), (0.45, "+45"))
SOCKET_VARIANTS = (("D", 4.68, 7.42), ("E", 4.88, 7.62), ("F", 5.08, 7.82))
DIAL_KEY_FIT = ("B", 4.18, 6.92)    # the clocking dial still needs a snug slip fit on the bare key block

# ---------------------------------------------------------------------------
# Real cartridge envelope (for the hardware reference mesh; from product photos and listing dimensions)
# ---------------------------------------------------------------------------
CART_BODY_LEN = 9.50         # plastic body ≈ 9.3-9.7 (pocket is 9.31; ends may overhang)
CART_KEY_T = 1.50            # steel key block thickness (fits the 1.70 socket)
CART_TOTAL_LEN = 11.0        # ≈ 11 mm overall (listing)
SLEEVE_OD, SLEEVE_ID, SLEEVE_LEN, SLEEVE_SLIT = 6.50, 5.95, 4.40, 1.70   # split hinge sleeve (from product photos)


def _arc(r, a0_deg, a1_deg, step_deg=4.0):
    n = max(1, int(math.ceil(abs(a1_deg - a0_deg) / step_deg)))
    return [(r * math.cos(math.radians(a0_deg + (a1_deg - a0_deg) * i / n)),
             r * math.sin(math.radians(a0_deg + (a1_deg - a0_deg) * i / n))) for i in range(n + 1)]


def _polar(r, a_deg):
    return (r * math.cos(math.radians(a_deg)), r * math.sin(math.radians(a_deg)))


def _dedupe(pts, tol=1e-6):
    out = []
    for p in pts:
        if not out or math.hypot(p[0] - out[-1][0], p[1] - out[-1][1]) > tol:
            out.append(p)
    if len(out) > 1 and math.hypot(out[0][0] - out[-1][0], out[0][1] - out[-1][1]) <= tol:
        out.pop()
    return out


def signed_area(pts):
    return 0.5 * sum(pts[i][0] * pts[(i + 1) % len(pts)][1] - pts[(i + 1) % len(pts)][0] * pts[i][1] for i in range(len(pts)))


def offset_polygon(pts, d):
    """Miter offset of a simple CCW polygon; d > 0 grows it outward."""
    if abs(d) < 1e-9:
        return list(pts)
    if signed_area(pts) < 0:
        pts = list(reversed(pts))
    n = len(pts)
    out = []
    for i in range(n):
        p0, p1, p2 = pts[i - 1], pts[i], pts[(i + 1) % n]
        e1 = (p1[0] - p0[0], p1[1] - p0[1])
        e2 = (p2[0] - p1[0], p2[1] - p1[1])
        l1, l2 = math.hypot(*e1), math.hypot(*e2)
        n1 = (e1[1] / l1, -e1[0] / l1)
        n2 = (e2[1] / l2, -e2[0] / l2)
        k = 1.0 + n1[0] * n2[0] + n1[1] * n2[1]
        out.append((p1[0] + d * (n1[0] + n2[0]) / k, p1[1] + d * (n1[1] + n2[1]) / k))
    return out


def rotate(pts, deg):
    c, s = math.cos(math.radians(deg)), math.sin(math.radians(deg))
    return [(x * c - y * s, x * s + y * c) for (x, y) in pts]


def pocket_profile(offset=0.0, clock_deg=0.0):
    """Cartridge pocket void. Flat normal at `clock_deg` (and +180). `offset` grows the void outward."""
    half = []
    # one flat (normal at 0°) + its two ribs, then the arc to the opposite side
    fe = POCKET_FLAT / math.cos(math.radians(POCKET_FLAT_HALF_DEG))
    half.append(_polar(fe, -POCKET_FLAT_HALF_DEG))
    half.append(_polar(fe, +POCKET_FLAT_HALF_DEG))
    half.append(_polar(POCKET_RIB_TIP_R, +POCKET_RIB_TIP_DEG))
    half.append(_polar(POCKET_RIB_FLANK_R, +POCKET_RIB_FLANK_DEG))
    a0, a1 = POCKET_RIB_FLANK_DEG + 4.0, 180.0 - POCKET_RIB_FLANK_DEG - 4.0
    half += _arc(POCKET_R_BASE, a0, a1, 4.0)
    half.append(_polar(POCKET_RIB_FLANK_R, 180.0 - POCKET_RIB_FLANK_DEG))
    half.append(_polar(POCKET_RIB_TIP_R, 180.0 - POCKET_RIB_TIP_DEG))
    pts = half + rotate(half, 180.0)
    pts = _dedupe(pts)
    if signed_area(pts) < 0:
        pts = list(reversed(pts))
    pts = offset_polygon(pts, offset)
    return rotate(pts, clock_deg)


def socket_profile(af=KEY_FLATS_AF, round_d=KEY_ROUND_D, washer_d=KEY_WASHER_D, clock_deg=0.0):
    """Key-block double-D socket (+ central washer relief). Flat normal at `clock_deg` (and +180)."""
    R, h, rw = round_d * 0.5, af * 0.5, washer_d * 0.5
    # flats are normal to +/-X here (flat normal at 0°): flat lines x = +/-h
    tr = math.degrees(math.asin(h / R))          # where the flat meets the round, measured from the flat line's axis
    pts = []
    # round arc around +Y between the two flats: from angle (90 - (90 - ...)) -> parametrise directly
    a_r = math.degrees(math.acos(h / R))         # angle from +X where x = h on the round circle
    pts += _arc(R, a_r, 180.0 - a_r, 3.0)        # upper round arc (x from +h to -h)
    if rw > h:
        a_w = math.degrees(math.acos(h / rw))    # washer circle meets x = -h
        pts += _arc(rw, 180.0 - a_w, 180.0 + a_w, 3.0)   # washer pokes past the -X flat
    pts += _arc(R, 180.0 + a_r, 360.0 - a_r, 3.0)  # lower round arc
    if rw > h:
        a_w = math.degrees(math.acos(h / rw))
        pts += _arc(rw, -a_w, a_w, 3.0)            # washer pokes past the +X flat
    pts = _dedupe(pts)
    if signed_area(pts) < 0:
        pts = list(reversed(pts))
    del tr
    return rotate(pts, clock_deg)


def circle(r, segs=64, cx=0.0, cy=0.0):
    return [(cx + r * math.cos(2 * math.pi * i / segs), cy + r * math.sin(2 * math.pi * i / segs)) for i in range(segs)]


def profile_stats(pts):
    rs = [math.hypot(x, y) for x, y in pts]
    return {"r_min": round(min(rs), 3), "r_max": round(max(rs), 3), "area": round(abs(signed_area(pts)), 3), "n": len(pts)}


if __name__ == "__main__":
    for off, lab in POCKET_OFFSETS:
        print("pocket", lab, profile_stats(pocket_profile(off)))
    for lab, af, rd in SOCKET_VARIANTS:
        print("socket", lab, profile_stats(socket_profile(af, rd)))
