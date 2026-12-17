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
GemmaDex 2 — 3D flat-ribbon & wire-harness routing engine (hardware/cad/cable_routing.py).

Pure Python (no bpy), so it runs inside Blender (imported by build_gemmadex.py) and from a plain shell
(`python3 hardware/cad/cable_routing.py` prints the routed lengths).

Every flat ribbon is described as a chain of *runs* (straights + smooth bends about the ribbon's own
width axis) separated by real 45-degree origami *creases* (a 90-degree in-plane turn).  The crease is
modelled exactly: the centerline turns at the point where it crosses the 45-degree crease line, both
layers share the crease edge, and the outer corner of the turn is the clean 45-degree chamfer you get
when you fold a real FPC.  180-degree S-pleats (slack bays) are modelled as tight R0.12-0.20 mm
fold-backs, so the modelled centerline length of every ribbon equals its catalogue stock length.

The hinge crossing is pose-dependent: each ribbon is split into a LID-FIXED part (lid frame, ZIF ->
anchor A_L just past the lid edge), a BASE-FIXED part (anchor A_B under the barrel -> Pi 5 / base
ZIF) and a TRANSITION service loop (cubic Hermite in the YZ plane) that is regenerated for every lid
angle.  Lengths are reported for 0 / -60 / -115 / -150 / -180 deg and the worst case is used.

Coordinates are millimetres in the CLOSED (0 deg) assembly frame: X = width (+X right), Y = depth
(+Y toward the hinge), Z = up.  The lid rotates about the X axis through (Y, Z) = (72.0, 33.0);
open angle alpha is negative in Blender (`lid_pivot.rotation_euler.x = radians(-alpha_open)`).
"""

import ast
import math
import os

# -----------------------------------------------------------------------------
# Live placement constants read from build_gemmadex.py (no bpy import; values in mm)
# -----------------------------------------------------------------------------
_BUILDER_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "build_gemmadex.py")
_BUILDER_DEFAULTS = {
    "PI_X0": -48.60, "PI_Y0": 3.90, "PI_PCB_W": 85.0, "PI_PCB_D": 56.0, "PI_PCB_Z0": 4.14, "PI_PCB_Z1": 5.74,
    "BATT_X0": -35.80, "BATT_X1": 30.80, "BATT_Y0": -53.75, "BATT_Y1": 1.55, "BATT_Z0": 1.85, "BATT_Z1": 20.55,
    "WAGO_Y0": -67.40, "WAGO_Y1": -59.00, "WAGO_Z0": 1.85, "WAGO_Z1": 20.65,
    "WAGO_XS": ((-37.00, -18.40), (24.20, 42.80)),
}


def _read_builder_consts(path=_BUILDER_PATH):
    """Evaluates the simple module-level `NAME = <expr> * MM` assignments of the CAD builder with MM = 1.0 (-> mm)."""
    ns = {"MM": 1.0, "math": math}
    out = dict(_BUILDER_DEFAULTS)
    try:
        with open(path, "r") as f:
            tree = ast.parse(f.read())
    except Exception:
        return out
    for node in tree.body:
        if not isinstance(node, ast.Assign) or len(node.targets) != 1:
            continue
        tgt = node.targets[0]
        if isinstance(tgt, ast.Name) and tgt.id == "MM":
            continue
        try:
            val = eval(compile(ast.Expression(node.value), "<builder>", "eval"), {"__builtins__": {}}, ns)
        except Exception:
            continue
        if isinstance(tgt, ast.Name):
            ns[tgt.id] = val
        elif isinstance(tgt, ast.Tuple) and isinstance(val, tuple) and len(val) == len(tgt.elts):
            for e, v in zip(tgt.elts, val):
                if isinstance(e, ast.Name):
                    ns[e.id] = v
    for k in list(ns):
        if k.isupper() and isinstance(ns[k], (int, float, tuple)):
            out[k] = ns[k]
    return out


BUILDER = _read_builder_consts()
DZ = float(BUILDER.get("DZ_TUB", 0.0))        # +1.50 mm deeper tub -> deck / hinge / lid stack rides DZ higher
DZ_CHG = float(BUILDER.get("DZ_CHG", 0.0))    # #4755 charger (deck-hung) shift
PI_X0, PI_Y0 = BUILDER["PI_X0"], BUILDER["PI_Y0"]
PI_PCB_Z1 = BUILDER["PI_PCB_Z1"]


def pi_xy(dx, dy):
    """Pi 5 official-drawing offsets (from the West/South PCB corner) -> global XY (mm)."""
    return (PI_X0 + dx, PI_Y0 + dy)


# Pi 5 top-side features (official mechanical drawing offsets, same numbers as the builder's `pib(...)` calls)
MIPI_WEST_X = (PI_X0 + 47.10, PI_X0 + 50.65)          # West slot = board label CAM/DISP 1 (DSI1); vertical 22-pin FPC connector -> Waveshare DSI (upright 0-deg)
MIPI_EAST_X = (PI_X0 + 53.30, PI_X0 + 56.85)          # East slot (nearer the Ethernet jack) = board label CAM/DISP 0 -> Camera Module 3 CSI (uncrossed lanes)
MIPI_Y = (PI_Y0 + 0.14, PI_Y0 + 16.84)
MIPI_TOP_Z = round(PI_PCB_Z1 + 3.97, 3)
POE_X, POE_Y, POE_TOP_Z = (PI_X0 + 58.96, PI_X0 + 64.04), (PI_Y0 + 6.96, PI_Y0 + 12.04), round(PI_PCB_Z1 + 8.56, 3)
RJ45_X, RJ45_Y, RJ45_TOP_Z = (PI_X0 + 66.45, PI_X0 + 88.05), (PI_Y0 + 2.47, PI_Y0 + 18.04), round(PI_PCB_Z1 + 13.32, 3)

# -----------------------------------------------------------------------------
# Small vector helpers (tuples)
# -----------------------------------------------------------------------------
def v_add(a, b):
    return (a[0] + b[0], a[1] + b[1], a[2] + b[2])


def v_sub(a, b):
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def v_mul(a, s):
    return (a[0] * s, a[1] * s, a[2] * s)


def v_dot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def v_cross(a, b):
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def v_len(a):
    return math.sqrt(v_dot(a, a))


def v_norm(a):
    L = v_len(a)
    return (a[0] / L, a[1] / L, a[2] / L) if L > 1e-12 else (0.0, 0.0, 0.0)


def v_rot(v, axis, ang):
    """Rodrigues rotation of v about unit axis by ang (rad)."""
    c, s = math.cos(ang), math.sin(ang)
    k = axis
    kxv = v_cross(k, v)
    kdv = v_dot(k, v)
    return (
        v[0] * c + kxv[0] * s + k[0] * kdv * (1.0 - c),
        v[1] * c + kxv[1] * s + k[1] * kdv * (1.0 - c),
        v[2] * c + kxv[2] * s + k[2] * kdv * (1.0 - c),
    )


def polyline_len(pts):
    return sum(v_len(v_sub(pts[i + 1], pts[i])) for i in range(len(pts) - 1))


# -----------------------------------------------------------------------------
# Global hinge geometry (must match build_gemmadex.py)
# -----------------------------------------------------------------------------
HINGE_Y = 72.0
HINGE_Z = 33.0 + DZ
FOLD_ALLOW_MM = 0.30          # extra centerline consumed by a real 45-deg crease (thickness wrap ~ pi/2 * t)
ZIF_INSERT_MM = 4.0           # FPC / FFC stiffener insertion depth into each ZIF

# Hinge lanes inside the unobstructed 35.04 mm open-top trough (`X = -17.52 .. +17.52`)
# (true 0-deg upright Waveshare): the 15-pin DSI ZIF is on the module's West (-X) edge, so DSI takes the LEFT
# lane straight into the Pi 5 West FPC = CAM/DISP 1 (DSI1, the overlay default); Camera Module 3 takes the RIGHT lane -> East FPC = CAM/DISP 0.
# Slot names: Raspberry Pi labels the connector nearer the Ethernet jack CAM/DISP 0 and the one nearer micro-HDMI CAM/DISP 1.
LANE_DSI = (-17.20, -1.20)    # 16.0 mm  Waveshare DSI (15-pin 1.0 mm end) — left lane -> CAM/DISP 1 (West)
LANE_CSI = (-0.80, +15.20)    # 16.0 mm  Camera Module 3 CSI — right lane -> CAM/DISP 0 (East)
LANE_FFC = (+8.40, +14.90)    # 6.5 mm   uxcell 12-pin 0.5 mm B-type FFC — stacked UNDER the CSI (inner loop)

# Lid / base anchors of the pose-dependent hinge service loop (YZ, closed frame)
DESCENT_DEG = 35.0            # lid-side ribbons dive over the 7b spine at 35 deg
DESCENT_REF_Y, DESCENT_REF_Z = 68.50, 36.35 + DZ   # reference point on the DSI/CSI descent line
FFC_DESCENT_DZ = -0.55        # FFC line runs 0.55 mm (0.45 mm normal) under the CSI line
A_L_Y = 67.50                 # lid-fixed part ends just behind the 7b spine (rear face Y = 68.15)
A_B_Y, A_B_Z = 68.60, 28.00 + DZ   # base-fixed anchor under the barrel (DSI / CSI)
BASE_EXIT_DEG = -125.0        # base strips leave the barrel heading 55 deg down-forward (balanced +-90 deg loop turn)
STACK_GAP = 0.55              # FFC runs 0.55 mm inside (concave side of) the CSI loop
HERMITE_K = 1.10              # default tangent magnitude factor (x chord) for the service loop

# Lid FFC converter (placed East so the 6-wire mic harness is short)
LID_CONV_CX, LID_CONV_CY = 32.50, 33.00

# lid ribbon geometry (true 0-deg upright Waveshare at WS_FRONT_Z = 36.75: 15-pin DSI ZIF on -X West edge, X -38.5..-31.75, Y -36.77..-14.77, Z 45.65..48.15)
LID_DSI_ZIF = (-38.50, -25.77, 46.65 + DZ)  # ZIF mouth (-X), FPC centreline (Y), FPC slot height (Z)
LID_DSI_HAIRPIN_R = 1.00               # hairpin top Z 48.65 clears ZIF top 48.15 & 54-pin FPC 47.65
LID_DSI_Z = 48.65 + DZ                      # DSI over the Waveshare back plate (components <= 47.65)
LID_CSI_Z = 48.30 + DZ                      # CSI over the plate (no XY overlap with the DSI in the uncrossed-lane plan)
LID_RUN_Z = 42.85 + DZ                      # CSI behind Sharp (Sharp PCB top 40.74, solder row <= 41.60, FFC <= 42.64)
LID_DSI_RUN_Z = 42.85 + DZ                  # DSI behind Sharp in the left lane
LID_DSI_F1_X = -22.80                  # fold #1 centre: band X -30.8..-14.8 (+1.25 mm East of West standoff boss at X -35.10)
LID_DSI_F2_Y = -12.50                  # fold #2 centre: band Y -20.5..-4.5 (2.0 mm South of CSI jog Y <= -22.5)
LID_CSI_F1_Y = -30.50                  # CSI jog squares Y -38.5..-22.5 (cam screw heads at Y <= -40.7)
LID_DSI_PLEAT_Y = 50.00                # S-pleat bay ends (legs fold back toward -Y, in-lane behind Sharp)
LID_CSI_PLEAT_Y = 54.50
CSI_ZIF_Z = 48.30 + DZ                 # Camera Module 3 ZIF slot height


def descent_z(y, dz=0.0):
    return DESCENT_REF_Z + dz + (DESCENT_REF_Y - y) * math.tan(math.radians(DESCENT_DEG))


# -----------------------------------------------------------------------------
# Ribbon path builder
# -----------------------------------------------------------------------------
class RibbonPath:
    """Centerline builder for a flat ribbon of width `w` and thickness `t` (mm)."""

    def __init__(self, key, p, t, n, w, thick, frame="lid"):
        self.key = key
        self.frame = frame
        self.p = tuple(p)
        self.t = v_norm(t)
        self.n = v_norm(n)
        self.w = w
        self.thick = thick
        self.runs = [[]]          # list of runs; each run = list of (p, t, n, w)
        self.crease_k = []        # crease direction between run i and i+1
        self.length = 0.0
        self.events = []          # (label, point, extra)
        self.n_folds = 0
        self.n_pleat_creases = 0
        self.min_bend_r = 1e9
        self._emit()

    # --- internal
    def _emit(self):
        self.runs[-1].append((self.p, self.t, self.n, self.w))

    def side(self):
        return v_norm(v_cross(self.t, self.n))

    def label(self, text, extra=None):
        self.events.append((text, self.p, extra))

    # --- primitives
    def straight(self, L, w_end=None, steps=1):
        if L <= 1e-6:
            return
        w0 = self.w
        w1 = w0 if w_end is None else w_end
        for i in range(1, steps + 1):
            f = i / float(steps)
            self.p = v_add(self.p, v_mul(self.t, L / steps))
            self.w = w0 + (w1 - w0) * f
            self._emit()
        self.length += L

    def straight_to(self, axis, value, w_end=None, steps=1):
        ti = self.t[axis]
        if abs(ti) < 1e-9:
            raise ValueError(f"{self.key}: straight_to axis {axis} perpendicular to tangent {self.t}")
        L = (value - self.p[axis]) / ti
        if L < -1e-6:
            raise ValueError(f"{self.key}: straight_to {axis}={value} is behind (L={L:.3f}) at {self.p}")
        self.straight(max(0.0, L), w_end=w_end, steps=steps)

    def bend(self, ang_deg, R, toward=+1, segs=None):
        """Smooth bend about the ribbon's width axis, curving toward +n (toward=+1) or -n (toward=-1)."""
        s = self.side()
        ang = math.radians(ang_deg)
        segs = segs or max(4, int(abs(ang_deg) / 7.5))
        c = v_add(self.p, v_mul(self.n, R * toward))
        r0 = v_sub(self.p, c)
        t0, n0 = self.t, self.n
        for i in range(1, segs + 1):
            a = toward * ang * i / float(segs)
            self.p = v_add(c, v_rot(r0, s, a))
            self.t = v_norm(v_rot(t0, s, a))
            self.n = v_norm(v_rot(n0, s, a))
            self._emit()
        self.length += abs(ang) * R
        self.min_bend_r = min(self.min_bend_r, R)

    def s_ramp(self, delta, Lr, toward=+1):
        """Shift the ribbon by `delta` along +/-n over a run length `Lr` with two tangent arcs."""
        if delta < 0:
            delta, toward = -delta, -toward
        if delta < 1e-6:
            self.straight(Lr)
            return
        phi = 2.0 * math.atan2(delta, Lr)
        R = Lr / (2.0 * math.sin(phi))
        deg = math.degrees(phi)
        self.bend(deg, R, toward)
        self.bend(deg, R, -toward)

    def fold(self, new_t, text=None):
        """Real 45-degree origami crease turning the ribbon 90 degrees in its own plane."""
        new_t = v_norm(new_t)
        k = v_norm(v_add(self.t, new_t))
        self.crease_k.append(k)
        if text:
            self.label(text, {"crease_dir": k})
        self.runs.append([])
        self.t = new_t
        self._emit()
        self.length += FOLD_ALLOW_MM
        self.n_folds += 1

    def pleat(self, s, legs, R=0.20, up=+1, text=None):
        """Flat S-pleat slack bay: `legs` back-and-forth legs of length `s` stacked toward `up`*n."""
        if text:
            self.label(text, {"leg_mm": round(s, 2), "legs": legs})
        toward = up
        for _ in range(legs):
            self.bend(180.0, R, toward, segs=10)
            self.straight(s)
            toward = -toward
            self.n_pleat_creases += 1
        # closing fold back to the original heading
        self.bend(180.0, R, toward, segs=10)
        self.n_pleat_creases += 1

    def end_point(self):
        return self.p, self.t, self.n


def ribbon_world_len(rp):
    return rp.length


# -----------------------------------------------------------------------------
# Hinge pose maths
# -----------------------------------------------------------------------------
def lid_to_world(p, alpha_deg):
    """Rotate a closed-frame lid point by the open angle alpha (alpha = 0..180, opening)."""
    a = math.radians(-alpha_deg)
    y, z = p[1] - HINGE_Y, p[2] - HINGE_Z
    c, s = math.cos(a), math.sin(a)
    return (p[0], HINGE_Y + y * c - z * s, HINGE_Z + y * s + z * c)


def lid_dir_to_world(d, alpha_deg):
    a = math.radians(-alpha_deg)
    c, s = math.cos(a), math.sin(a)
    return (d[0], d[1] * c - d[2] * s, d[1] * s + d[2] * c)


def world_to_lid(p, alpha_deg):
    return lid_to_world(p, -alpha_deg)


def hermite_yz(pa, ta, pb, tb, k=HERMITE_K, n=48):
    chord = v_len(v_sub(pb, pa))
    m = k * chord
    pts, tans = [], []
    for i in range(n + 1):
        u = i / float(n)
        h00 = 2 * u ** 3 - 3 * u ** 2 + 1
        h10 = u ** 3 - 2 * u ** 2 + u
        h01 = -2 * u ** 3 + 3 * u ** 2
        h11 = u ** 3 - u ** 2
        p = tuple(h00 * pa[j] + h10 * m * ta[j] + h01 * pb[j] + h11 * m * tb[j] for j in range(3))
        d00 = 6 * u ** 2 - 6 * u
        d10 = 3 * u ** 2 - 4 * u + 1
        d01 = -6 * u ** 2 + 6 * u
        d11 = 3 * u ** 2 - 2 * u
        d = tuple(d00 * pa[j] + d10 * m * ta[j] + d01 * pb[j] + d11 * m * tb[j] for j in range(3))
        pts.append(p)
        tans.append(v_norm(d))
    return pts, tans


def min_radius_of_curvature(pts):
    rmin = 1e9
    for i in range(1, len(pts) - 1):
        a, b, c = pts[i - 1], pts[i], pts[i + 1]
        ab, bc, ca = v_len(v_sub(b, a)), v_len(v_sub(c, b)), v_len(v_sub(a, c))
        cr = v_len(v_cross(v_sub(b, a), v_sub(c, a)))
        if cr < 1e-12:
            continue
        R = ab * bc * ca / (2.0 * cr)
        rmin = min(rmin, R)
    return rmin


# -----------------------------------------------------------------------------
# The three hinge ribbons — exact routes
# -----------------------------------------------------------------------------
RIBBON_SPECS = {
    "DSI": {
        "label": "Ribbon 1 — Waveshare 3.5\" DSI (main display, -X side 15-pin) -> Pi 5 CAM/DISP 1 (22-pin, West FPC nearer micro-HDMI; DSI1 = overlay default, no dsi0 suffix)",
        "part": "Raspberry Pi 5 Display Cable 'Standard-Mini' 22-pin 0.5 mm -> 15-pin 1.0 mm, 300 mm (DISPLAY-marked)",
        "stock_mm": 300.0, "width": 16.0, "width_pi": 11.0, "thick": 0.15,
        "lane": LANE_DSI, "color": "tan",
    },
    "CSI": {
        "label": "Ribbon 2 — Pi Camera Module 3 (15-pin, South exit) -> Pi 5 CAM/DISP 0 (22-pin, East FPC nearer Ethernet)",
        "part": "Raspberry Pi 5 Camera Cable 'Standard-Mini' 22-pin 0.5 mm -> 15-pin 1.0 mm, 300 mm",
        "stock_mm": 300.0, "width": 16.0, "width_pi": 11.0, "thick": 0.15,
        "lane": LANE_CSI, "color": "charcoal",
    },
    "FFC": {
        "label": "Ribbon 3 — Lid MTCELL 12-pin converter <-> Base MTCELL 12-pin converter (Sharp + INMP441 signals)",
        "part": "uxcell 12-pin 0.5 mm pitch B-type (reverse) FFC, 250 mm x 6.5 mm",
        "stock_mm": 250.0, "width": 6.5, "width_pi": 6.5, "thick": 0.10,
        "lane": LANE_FFC, "color": "white",
    },
}

POSES_DEG = [0.0, 60.0, 115.0, 150.0, 172.0]   # current: the 7a heel stop ends the opening at 172 deg (was 180)


def _lane_c(lane):
    return 0.5 * (lane[0] + lane[1])


def build_lid_dsi(pleat_leg=0.0, pleat_legs=0):
    """Waveshare DSI (upright module: 15-pin ZIF on the -X / West edge, mouth facing -X):
    ZIF -> R1.0 hairpin up & back over the ZIF -> East run -> 45-deg fold #1 South (clear of the West standoff)
    -> 45-deg fold #2 East -> 45-deg fold #3 South into the LEFT hinge lane -> drop past the Waveshare south edge
    -> in-lane S-pleat slack bay behind Sharp -> 35-deg dive to A_L.
    This is one tidy reference route used to prove the stock ribbon length fits; the lid has no molded guides,
    so in a real build the ribbon can simply lie loose."""
    sp = RIBBON_SPECS["DSI"]
    xc = _lane_c(LANE_DSI)
    zx, zy, zz = LID_DSI_ZIF
    rp = RibbonPath("DSI_lid", (zx + ZIF_INSERT_MM, zy, zz), (-1, 0, 0), (0, 0, 1), sp["width"], sp["thick"], frame="lid")
    rp.label("DSI start: 4 mm inside Waveshare 15-pin ZIF (-X / West edge)")
    rp.straight(ZIF_INSERT_MM)
    rp.label(f"DSI exits Waveshare -X side ZIF (X = {zx:.1f}, Y = {zy:.1f}, Z = {zz:.2f})")
    rp.straight(0.60)
    rp.bend(180.0, LID_DSI_HAIRPIN_R, toward=+1, segs=16)   # hairpin up & back over the ZIF (Z 46.65 -> 48.65)
    rp.label("Hairpin complete: ribbon runs +X over the ZIF (Z = 48.65)")
    rp.straight_to(0, LID_DSI_F1_X)
    rp.fold((0, 1, 0), "DSI 45-deg fold #1 (south) on Waveshare back plate")
    rp.straight_to(1, LID_DSI_F2_Y)
    rp.fold((1, 0, 0), "DSI 45-deg fold #2 (east)")
    rp.straight_to(0, xc)
    rp.fold((0, 1, 0), f"DSI 45-deg fold #3 into {'RIGHT' if xc > 0 else 'LEFT'} hinge lane")
    rp.straight_to(1, 3.50)
    rp.s_ramp(LID_DSI_Z - LID_DSI_RUN_Z, 10.0, toward=+1)  # drop 48.65 -> 42.85 past the Waveshare south edge
    if pleat_legs > 0 and pleat_leg > 0.05:
        rp.straight_to(1, LID_DSI_PLEAT_Y)
        rp.pleat(pleat_leg, pleat_legs, R=0.20, up=-1, text="DSI flat S-pleat slack bay behind Sharp (in-lane)")
    _dive_to_anchor(rp, dz=0.0)
    rp.label("DSI lid anchor A_L (service loop starts)")
    return rp


def build_lid_csi(pleat_leg=0.0, pleat_legs=0):
    """Camera Module 3 CSI: South ZIF -> 45-deg jog east (+7.2 mm) on the Waveshare back plate -> RIGHT lane
    over the plate -> drop past the Waveshare south edge -> S-pleat slack bay behind Sharp -> 35-deg dive to A_L
    (right lane, ABOVE the 12-pin FFC)."""
    sp = RIBBON_SPECS["CSI"]
    xc = _lane_c(LANE_CSI)
    rp = RibbonPath("CSI_lid", (0.0, -44.50, CSI_ZIF_Z), (0, 1, 0), (0, 0, 1), sp["width"], sp["thick"], frame="lid")
    rp.label("CSI start: 4 mm inside Camera Module 3 ZIF (South edge)")
    rp.straight(4.0)
    rp.label("CSI exits Camera 3 ZIF (X = 0, Y = -40.5, Z = 48.3)")
    if abs(LID_CSI_Z - CSI_ZIF_Z) > 0.05:
        rp.straight(0.30)
        rp.s_ramp(LID_CSI_Z - CSI_ZIF_Z, 5.70, toward=+1)   # optional rise to layer B
    rp.straight_to(1, LID_CSI_F1_Y)
    sgn = 1.0 if xc > 0.0 else -1.0
    rp.fold((sgn, 0, 0), "CSI 45-deg fold #1 (lane jog) on Waveshare back plate")
    rp.straight_to(0, xc)
    rp.fold((0, 1, 0), f"CSI 45-deg fold #2 into {'RIGHT' if xc > 0 else 'LEFT'} hinge lane")
    rp.straight_to(1, 3.50)
    rp.s_ramp(LID_CSI_Z - LID_RUN_Z, 10.0, toward=-1)  # drop 48.3 -> 42.85 past the Waveshare south edge
    if pleat_legs > 0 and pleat_leg > 0.05:
        rp.straight_to(1, LID_CSI_PLEAT_Y)
        rp.pleat(pleat_leg, pleat_legs, R=0.20, up=+1, text="CSI flat S-pleat slack bay behind Sharp")
    _dive_to_anchor(rp, dz=0.0)
    rp.label("CSI lid anchor A_L (service loop starts)")
    return rp


def build_lid_ffc(pleat_leg=0.0, pleat_legs=0):
    """12-pin FFC: Lid MTCELL ZIF (South) -> drop under converter -> triple S-pleat slack bay UNDER the
    converter board -> 45-deg fold west -> 45-deg fold south into the inner CSI lane -> dive (under CSI)."""
    sp = RIBBON_SPECS["FFC"]
    xc = _lane_c(LANE_FFC)
    rp = RibbonPath("FFC_lid", (LID_CONV_CX, LID_CONV_CY + 8.0, 43.91 + DZ), (0, 1, 0), (0, 0, 1), sp["width"], sp["thick"], frame="lid")
    rp.label("FFC start: 4 mm inside Lid MTCELL 12-pin ZIF")
    rp.straight(4.0)
    rp.label("FFC exits Lid MTCELL ZIF (South, Y = 45.0, Z = 43.91)")
    rp.straight(1.0)
    rp.s_ramp(2.71, 3.0, toward=-1)                     # 43.91 -> 41.20 under the converter (clears Sharp PCB 40.74)
    if pleat_legs > 0 and pleat_leg > 0.05:
        rp.pleat(pleat_leg, pleat_legs, R=0.12, up=+1, text="FFC flat triple S-pleat slack bay under Lid converter")
    else:
        rp.s_ramp(1.44, 2.0, toward=-1 if rp.n[2] < 0 else +1)   # keep the run height identical with / without pleats
    rp.straight_to(1, 54.00)
    rp.fold((-1, 0, 0), "FFC 45-deg fold #1 (west)")
    rp.straight_to(0, xc)
    rp.fold((0, 1, 0), "FFC 45-deg fold #2 into inner CSI lane")
    _dive_to_anchor(rp, dz=FFC_DESCENT_DZ)
    rp.label("FFC lid anchor A_L (service loop starts)")
    return rp


def _dive_to_anchor(rp, dz, R_dive=4.0):
    """Bend from the horizontal +Y run into the 35-deg descent line, then run straight to A_L (Y = A_L_Y)."""
    beta = math.radians(DESCENT_DEG)
    z_run = rp.p[2]
    e_z = z_run - R_dive * (1.0 - math.cos(beta))
    e_y = DESCENT_REF_Y - (e_z - (DESCENT_REF_Z + dz)) / math.tan(beta)
    ys = e_y - R_dive * math.sin(beta)
    rp.straight_to(1, ys)
    toward = -1 if rp.n[2] > 0 else +1                  # curve toward -Z
    rp.bend(DESCENT_DEG, R_dive, toward=toward, segs=8)
    rp.straight_to(1, A_L_Y)


BASE_D1 = (0.0, math.cos(math.radians(BASE_EXIT_DEG)), math.sin(math.radians(BASE_EXIT_DEG)))
BASE_N1 = (0.0, -BASE_D1[2], BASE_D1[1])              # face normal (rear-down) so that side = +X
BASE_RIGHT = (0.0, math.cos(math.radians(BASE_EXIT_DEG - 90.0)), math.sin(math.radians(BASE_EXIT_DEG - 90.0)))  # concave side
BASE_BEND_R = 2.50
# current: the base ribbon runs ride (DZ - 1.5) = 10 mm higher with the deeper tub, keeping their current relation to the barrel
# anchor and the deck-hung base converter, and leaving ~18 mm over the Pi header for bare Dupont crimps (was ~1.7 mm over a housing)
Z_HI_BASE, Z_LO_BASE, Z_FFC_ZIF = 22.95 + (DZ - 1.50), 21.68 + (DZ - 1.50), 24.26 + DZ   # current: Z_LO_BASE +0.43 clears raised USB3 stack (21.27) & stays below BaseConv ZIF (23.30 + DZ)
Z_DSI_BASE, Z_CSI_BASE = Z_HI_BASE, Z_LO_BASE      # current uncrossed lanes: DSI = left lane (high), CSI = right lane (low)
Z_FFC_BASE_RUN = Z_LO_BASE + STACK_GAP            # current: FFC rides 0.55 mm above the right-lane (CSI) strip


def _base_drop_len(z0, z_target, R):
    beta = math.radians(-BASE_EXIT_DEG - 90.0)        # 35 deg from the vertical
    drop_arc = R * (1.0 - math.cos(math.radians(90.0) - beta))
    return (z0 - z_target - drop_arc) / math.cos(beta)


def bend_to(rp, target, R, segs=None):
    target = v_norm(target)
    ang = math.degrees(math.acos(max(-1.0, min(1.0, v_dot(rp.t, target)))))
    toward = 1 if v_dot(target, rp.n) >= 0 else -1
    rp.bend(ang, R, toward=toward, segs=segs)


def build_base_dsi():
    return _build_base_mipi("DSI")


def build_base_csi():
    return _build_base_mipi("CSI")


# base MIPI routing (Pi 5 official layout: both CAM/DISP connectors between HDMI1 and the RJ45, top-entry):
#   A_B -> 55-deg dive -> South -> 45-deg fold EAST over the GPIO header -> 45-deg fold SOUTH over the USB 2 / USB 3 /
#   RJ45 tops (under the base converter) -> 45-deg fold WEST in the connector Y band -> bend DOWN in the 2.4 mm slot
#   between the PoE header and the RJ45 -> bend WEST under the speaker / over the PoE pins -> bend DOWN into the ZIF.
#   DSI rides on top (Z 22.9) and is the WEST (outer-top / inner-bottom) strip in the slot so it can cross over the CSI.
MIPI_ZIF_ENTRY_Z = MIPI_TOP_Z + 0.09               # ribbon end sits 0.06 mm above the PCB after the 4 mm insertion
MIPI_Y_C = 0.5 * (MIPI_Y[0] + MIPI_Y[1])           # 22-pin slot centre (Y)
BASE_MIPI = {
    #        East-run fold Y, South-run X, top-run Z, slot X, top-bend R, bottom-bend R, low-run Z, ZIF-bend R
    # left-lane strip (DSI): top layer, WEST strip in the slot, upper low run -> straight into the West FPC = CAM/DISP 1 (DSI1)
    "DSI": {"y_east": 54.50, "x_south": 20.90, "z_top": Z_HI_BASE, "x_slot": round(PI_X0 + 64.75, 2), "r_top": 3.00, "r_bot": 1.50, "z_low": round(POE_TOP_Z + 1.70, 2), "r_zif": 1.60,
            "zif_x": MIPI_WEST_X, "label": "CAM/DISP 1"},
    # right-lane strip (CSI): under the FFC, EAST strip in the slot, lower low run -> East FPC = CAM/DISP 0
    "CSI": {"y_east": 54.50, "x_south": 26.00, "z_top": Z_LO_BASE, "x_slot": round(PI_X0 + 65.75, 2), "r_top": 2.00, "r_bot": 2.50, "z_low": round(POE_TOP_Z + 0.70, 2), "r_zif": 1.60,
            "zif_x": MIPI_EAST_X, "label": "CAM/DISP 0"},
}
LAYER_DZ = 0.16                                    # builder `add_ribbon_mesh(layer_dz_mm)`: odd runs sit 0.16 mm along +n


def _build_base_mipi(key, _x_corr=0.0):
    sp = RIBBON_SPECS[key]
    P = BASE_MIPI[key]
    xc = _lane_c(sp["lane"])
    zif_xc = 0.5 * (P["zif_x"][0] + P["zif_x"][1])
    rp = RibbonPath(f"{key}_base", (xc, A_B_Y, A_B_Z), BASE_D1, BASE_N1, sp["width"], sp["thick"], frame="base")
    rp.label(f"{key} base anchor A_B (55-deg down-forward exit under barrel)")
    rp.straight(_base_drop_len(A_B_Z, P["z_top"], BASE_BEND_R))
    bend_to(rp, (0, -1, 0), BASE_BEND_R)
    rp.straight_to(1, P["y_east"])
    rp.fold((1, 0, 0), f"{key} base 45-deg fold (east, over the GPIO header)")
    rp.straight_to(0, P["x_south"])
    rp.fold((0, -1, 0), f"{key} base 45-deg fold (south, over USB 2 / USB 3 / RJ45 tops)")
    rp.straight_to(1, MIPI_Y_C)
    rp.fold((-1, 0, 0), f"{key} base 45-deg fold (west, in the {P['label']} Y band)")
    rp.straight_to(0, P["x_slot"] + P["r_top"])
    bend_to(rp, (0, 0, -1), P["r_top"])
    rp.label(f"{key} drops through the PoE / RJ45 slot (X = {P['x_slot']:.2f})")
    rp.straight_to(2, P["z_low"] + P["r_bot"])
    bend_to(rp, (-1, 0, 0), P["r_bot"])
    x_v = zif_xc + _x_corr
    rp.straight_to(0, x_v + P["r_zif"], w_end=sp["width_pi"], steps=6)
    bend_to(rp, (0, 0, -1), P["r_zif"])
    rp.straight_to(2, MIPI_ZIF_ENTRY_Z)
    rp.label(f"{key} enters Pi 5 {P['label']} ZIF (X = {zif_xc:.2f}, Y = {MIPI_Y_C:.2f}, Z = {MIPI_ZIF_ENTRY_Z:.2f})")
    rp.straight(ZIF_INSERT_MM)
    if _x_corr == 0.0 and (len(rp.runs) - 1) % 2 == 1:
        # the builder offsets odd runs by LAYER_DZ along n -> re-centre the strip in the 22-pin slot
        _, _, n_end = rp.end_point()
        if abs(n_end[0]) > 0.5:
            return _build_base_mipi(key, _x_corr=-LAYER_DZ * n_end[0])
    return rp


def build_base_ffc():
    sp = RIBBON_SPECS["FFC"]
    xc = _lane_c(LANE_FFC)
    p0 = v_add((xc, A_B_Y, A_B_Z), v_mul(BASE_RIGHT, STACK_GAP))
    rp = RibbonPath("FFC_base", p0, BASE_D1, BASE_N1, sp["width"], sp["thick"], frame="base")
    rp.label("FFC base anchor A_B (0.55 mm inside the CSI loop)")
    rp.straight(_base_drop_len(A_B_Z, Z_LO_BASE, BASE_BEND_R))    # parallel to the right-lane (DSI) strip
    bend_to(rp, (0, -1, 0), BASE_BEND_R - STACK_GAP)              # concentric inner bend -> Z 21.55
    rp.straight_to(1, 59.10)
    rp.fold((1, 0, 0), "FFC base 45-deg fold #3 (east, sandwiched CSI < FFC < DSI)")
    rp.straight_to(0, 29.20)
    rp.fold((0, 1, 0), "FFC base 45-deg fold #4 (north, under Base MTCELL)")
    rp.straight_to(1, 63.00)
    rp.bend(180.0, 0.5 * (Z_FFC_ZIF - Z_FFC_BASE_RUN), toward=1 if rp.n[2] > 0 else -1, segs=14)
    rp.label("FFC J-hook (180-deg R1.36 up-and-back) into Base ZIF")
    rp.straight_to(1, 59.80)
    rp.label("FFC enters Base MTCELL 12-pin ZIF (X = 29.2, Y = 59.8, Z = 24.26)")
    rp.straight(ZIF_INSERT_MM)
    return rp


LID_BUILDERS = {"DSI": build_lid_dsi, "CSI": build_lid_csi, "FFC": build_lid_ffc}
BASE_BUILDERS = {"DSI": build_base_dsi, "CSI": build_base_csi, "FFC": build_base_ffc}
PLEAT_LEGS = {"DSI": 1, "CSI": 3, "FFC": 5}           # odd number of back-legs; consumes (legs + 1) * leg
PLEAT_R = {"DSI": 0.20, "CSI": 0.20, "FFC": 0.12}

# ---- keep-outs for the service loop (closed lid frame unless noted) ----
SPINE_BOX = (64.45, 68.15, 31.45 + DZ, 35.90 + DZ)              # 7b centre spine bounding box (Y0, Y1, Z0, Z1)
SPINE_CHAMFER = 1.20                                  # 45-deg rear-top chamfer on the spine (ribbon roll-over edge)
SPINE_POLY = [
    (SPINE_BOX[0], SPINE_BOX[2]), (SPINE_BOX[1], SPINE_BOX[2]), (SPINE_BOX[1], SPINE_BOX[3] - SPINE_CHAMFER),
    (SPINE_BOX[1] - SPINE_CHAMFER, SPINE_BOX[3]), (SPINE_BOX[0], SPINE_BOX[3]),
]


def _poly_signed_dist(y, z, poly):
    """Signed distance from (y, z) to a convex CCW polygon (negative inside)."""
    inside = True
    dmin = 1e9
    n = len(poly)
    for i in range(n):
        y0, z0 = poly[i]
        y1, z1 = poly[(i + 1) % n]
        ey, ez = y1 - y0, z1 - z0
        L2 = ey * ey + ez * ez
        u = max(0.0, min(1.0, ((y - y0) * ey + (z - z0) * ez) / L2))
        py, pz = y0 + u * ey, z0 + u * ez
        dmin = min(dmin, math.hypot(y - py, z - pz))
        if (ey * (z - z0) - ez * (y - y0)) < 0:
            inside = False
    return -dmin if inside else dmin
# 7c covered ribbon skirt (lid frame): outer arc R6.60 from the spine land down to 226 deg, flat inner chord at
# R3.90 (<= 34 deg print overhang when printed land-down), flat end face, plus a 3.5 mm screw foot under the spine.
R7C_OUT, R7C_IN, A7C_END_DEG = 6.60, 4.50, 218.0
Z7C_LAND = SPINE_BOX[2] - 0.02                        # 31.43: 7c land seats under the 7b spine
FOOT7C = (64.60, 68.10, 30.20 + DZ, Z7C_LAND, 0.80)        # Y0, Y1, Z0, Z1, front-bottom chamfer
SCREW7C_X, SCREW7C_Y = (-10.0, +10.0), 66.30


def seven_c_profile_pieces(arc_segs=16):
    """Returns two convex CCW (Y, Z) polygons: [sector, foot]."""
    a_out0 = 180.0 + math.degrees(math.asin((HINGE_Z - Z7C_LAND) / R7C_OUT))
    a_in0 = 180.0 + math.degrees(math.asin((HINGE_Z - Z7C_LAND) / R7C_IN))
    sector = []
    for i in range(arc_segs + 1):
        a = math.radians(a_out0 + (A7C_END_DEG - a_out0) * i / float(arc_segs))
        sector.append((HINGE_Y + R7C_OUT * math.cos(a), HINGE_Z + R7C_OUT * math.sin(a)))
    ae = math.radians(A7C_END_DEG)
    sector.append((HINGE_Y + R7C_IN * math.cos(ae), HINGE_Z + R7C_IN * math.sin(ae)))
    ai = math.radians(a_in0)
    sector.append((HINGE_Y + R7C_IN * math.cos(ai), HINGE_Z + R7C_IN * math.sin(ai)))
    # make CCW
    area = sum(sector[i][0] * sector[(i + 1) % len(sector)][1] - sector[(i + 1) % len(sector)][0] * sector[i][1] for i in range(len(sector)))
    if area < 0:
        sector.reverse()
    y0, y1, z0, z1, ch = FOOT7C
    foot = [(y0, z1 - ch * 0.0), (y0, z0 + ch), (y0 + ch, z0), (y1, z0), (y1, z1)]
    area = sum(foot[i][0] * foot[(i + 1) % len(foot)][1] - foot[(i + 1) % len(foot)][0] * foot[i][1] for i in range(len(foot)))
    if area < 0:
        foot.reverse()
    return [sector, foot]
DECK_EDGE_Y, DECK_TOP_Z = 63.20, 31.40 + DZ                # base (world) deck rear edge (centre swing notch at Y 63.2)
_SEVEN_C_PIECES = None


def _pt_clear(p_world, alpha, margin=0.30):
    global _SEVEN_C_PIECES
    if _SEVEN_C_PIECES is None:
        _SEVEN_C_PIECES = seven_c_profile_pieces()
    """Returns the smallest clearance (mm, negative = collision) of a loop point against the keep-outs."""
    worst = 99.0
    pl = world_to_lid(p_world, alpha)
    y, z = pl[1], pl[2]
    # spine (lid)
    worst = min(worst, _poly_signed_dist(y, z, SPINE_POLY))
    # 7c skirt + foot (lid)
    for poly in _SEVEN_C_PIECES:
        worst = min(worst, _poly_signed_dist(y, z, poly))
    # deck (world)
    yw, zw = p_world[1], p_world[2]
    if yw < DECK_EDGE_Y and zw < DECK_TOP_Z:
        worst = min(worst, -min(DECK_EDGE_Y - yw, DECK_TOP_Z - zw))
    # barrel envelope: loop must stay inside r <= 6.4 while below the deck top (base side clearance)
    return worst - margin


def loop_for_pose(lid_rp, base_rp, alpha, k=None, n=48):
    pa_l, ta_l, _ = lid_rp.end_point()
    pa = lid_to_world(pa_l, alpha)
    ta = lid_dir_to_world(ta_l, alpha)
    pb = base_rp.runs[0][0][0]
    tb = base_rp.runs[0][0][1]
    if k is not None:
        return hermite_yz(pa, ta, pb, tb, k=k, n=n), k
    best = None
    for k10 in range(5, 21):
        kk = k10 / 10.0
        (pts, tans) = hermite_yz(pa, ta, pb, tb, k=kk, n=n)
        rmin = min_radius_of_curvature(pts)
        clr = min(_pt_clear(p, alpha) for p in pts[2:-2])
        score = rmin + (0.0 if clr >= 0 else -50.0 + clr * 10.0)
        if best is None or score > best[0]:
            best = (score, kk, pts, tans)
    return (best[2], best[3]), best[1]


def pose_k_table(key="CSI"):
    """Per-pose relaxed-loop factor (solved on the CSI loop; DSI identical geometry, FFC runs parallel inside)."""
    lid = LID_BUILDERS[key]()
    base = BASE_BUILDERS[key]()
    out = {}
    for a in [0.0, 15.0, 30.0, 45.0, 60.0, 75.0, 90.0, 105.0, 115.0, 130.0, 150.0, 165.0, 180.0]:
        _, k = loop_for_pose(lid, base, a)
        out[a] = k
    return out


_K_CACHE = {}


def k_for_pose(alpha):
    if not _K_CACHE:
        _K_CACHE.update(pose_k_table())
    keys = sorted(_K_CACHE)
    if alpha <= keys[0]:
        return _K_CACHE[keys[0]]
    for i in range(len(keys) - 1):
        a0, a1 = keys[i], keys[i + 1]
        if a0 <= alpha <= a1:
            f = (alpha - a0) / (a1 - a0)
            return _K_CACHE[a0] + (_K_CACHE[a1] - _K_CACHE[a0]) * f
    return _K_CACHE[keys[-1]]


def transition(key, lid_rp, base_rp, alpha_deg, n=48):
    (pts, tans), _ = loop_for_pose(lid_rp, base_rp, alpha_deg, k=k_for_pose(alpha_deg), n=n)
    return pts, tans


def solve_ribbon(key):
    """Builds lid + base parts, measures the worst-case service loop and sizes the S-pleat so the
    modelled centerline equals the stock length exactly (at the worst-case pose)."""
    spec = RIBBON_SPECS[key]
    lid0 = LID_BUILDERS[key]()
    base = BASE_BUILDERS[key]()
    loops = {}
    for a in POSES_DEG:
        pts, _ = transition(key, lid0, base, a)
        loops[a] = {"len": polyline_len(pts), "rmin": min_radius_of_curvature(pts),
                    "clear": min(_pt_clear(p, a, margin=0.0) for p in pts[2:-2])}
    worst_loop = max(v["len"] for v in loops.values())
    routed_no_pleat = lid0.length + worst_loop + base.length
    legs = PLEAT_LEGS[key]
    R = PLEAT_R[key]
    excess = spec["stock_mm"] - routed_no_pleat
    leg = (excess - (legs + 1) * math.pi * R) / float(legs + 1) if excess > 0 else 0.0
    lid = LID_BUILDERS[key](pleat_leg=leg, pleat_legs=legs) if leg > 0.05 else lid0
    for _ in range(2):   # refine so the modelled centerline == stock length at the worst-case pose
        if leg <= 0.05:
            break
        err = spec["stock_mm"] - (lid.length + worst_loop + base.length)
        leg += err / float(legs + 1)
        lid = LID_BUILDERS[key](pleat_leg=leg, pleat_legs=legs)
    total_worst = lid.length + worst_loop + base.length
    return {
        "key": key,
        "spec": spec,
        "lid": lid,
        "lid_no_pleat": lid0,
        "base": base,
        "loops": loops,
        "routed_mm": round(routed_no_pleat, 1),
        "loop_breathing_mm": round(max(v["len"] for v in loops.values()) - min(v["len"] for v in loops.values()), 1),
        "slack_mm": round(spec["stock_mm"] - routed_no_pleat, 1),
        "pleat_leg_mm": round(leg, 1),
        "pleat_legs": legs,
        "modelled_worst_mm": round(total_worst, 1),
        "min_static_bend_r_mm": round(min(lid0.min_bend_r, base.min_bend_r), 2),
        "min_loop_bend_r_mm": round(min(v["rmin"] for v in loops.values()), 2),
        "min_loop_clear_mm": round(min(v["clear"] for v in loops.values()), 2),
        "folds_45": lid0.n_folds + base.n_folds,
    }


# -----------------------------------------------------------------------------
# Discrete wire harnesses (silicone 28-30 AWG) — 3D polylines (closed frame, mm)
# -----------------------------------------------------------------------------
# from the official Pi 5 drawing (`pib("HW_1h_Pi5_40Pin_GPIO_Pins", 7.10..57.90, 49.96..55.04)`): pin 1 at the WEST
# end, ODD row = inner (South) row, EVEN row = PCB edge (North) row; plugged 2x20 socket top Z 19.60.
PI_HEADER_X0 = PI_X0 + 7.10
PI_HEADER_ROW_ODD_Y = PI_Y0 + 49.96 + 1.27
PI_HEADER_ROW_EVEN_Y = PI_Y0 + 49.96 + 3.81
PI_HEADER_TOP_Z = round(PI_PCB_Z1 + 14.56, 3)


def pi_pin_xy(pin):
    col = (pin - 1) // 2
    x = PI_HEADER_X0 + 1.27 + 2.54 * col
    y = PI_HEADER_ROW_ODD_Y if pin % 2 == 1 else PI_HEADER_ROW_EVEN_Y
    return x, y


SHARP_HEADER_Y = 57.20

# BASE_GPIO: 8 Dupont leads from the base MTCELL converter's WEST-edge DIP pads (top side) run West OVER the
# ribbon layer (Z 27), drop just West of the DSI strip (X -20.6, North of the speaker) and slide UNDER the DSI / CSI
# strips (Z 20.92-21.02, above the plugged socket Z 20.30) onto their pins.  The builder fans the first 3 points by
# d = (i - 3.5) * 0.95 mm in Y (and 0.3 d in X on point 3) -> exactly 5 points per lead, points 4/5 are per-pin.
# Order = fan index (South -> North row): West-going leads first (pin 1 farthest West = southernmost row), then the
# East-going leads (pin 38 farthest East = southernmost of them) so no lead's last North turn crosses another row.
BASE_GPIO_MAP = [
    ("3V3 (pin 1)", 1), ("I2S BCLK GPIO18 (pin 12)", 12), ("Sharp CS GPIO22 (pin 15)", 15),
    ("I2S DIN GPIO20 (pin 38)", 38), ("I2S LRCLK GPIO19 (pin 35)", 35), ("GND (pin 34)", 34),
    ("SPI0 SCLK (pin 23)", 23), ("SPI0 MOSI (pin 19)", 19),
]
BASE_GPIO_FAN = 0.95                                          # builder fan pitch (Y) of the first three points
BASE_GPIO_R = 0.45
GPIO_PAD_X, GPIO_PAD_Y, GPIO_PAD_Z = 17.80, 50.00, 27.25 + DZ      # converter top-side DIP column (fanned +-3.3 in Y)
GPIO_DROP_X = -20.60                                          # drop West of the DSI strip edge (X -17.2)
GPIO_RUN_Z = 21.02                                            # under-ribbon run height (socket top 20.30, DSI 21.68)


def pin_end_z(r):
    """Wire end centre on the plugged 2x20 socket (end cap sinks 0.25 mm = plugged-in termination)."""
    return PI_HEADER_TOP_Z + r - 0.25


def base_gpio_path(pin):
    px, py = pi_pin_xy(pin)
    wi = [p for _, p in BASE_GPIO_MAP].index(pin)
    row_y = GPIO_PAD_Y + (wi - 3.5) * BASE_GPIO_FAN               # each lead keeps its own fan row under the ribbons
    under_low_strip = px > -10.0                                  # right-lane (DSI, Z 21.68) strip overhead
    z3 = 20.92 if under_low_strip else GPIO_RUN_Z
    return [
        (GPIO_PAD_X, GPIO_PAD_Y, GPIO_PAD_Z),
        (GPIO_DROP_X + 1.0, GPIO_PAD_Y, 26.80 + DZ),
        (GPIO_DROP_X, GPIO_PAD_Y, GPIO_RUN_Z),
        (px, row_y, z3),
        (px, py, pin_end_z(BASE_GPIO_R)),
    ]
MIC_PAD_E = (40.20, -53.60, 49.60 + DZ)
EAST_CHANNEL_X = 48.40
EAST_CHANNEL_Z = 48.80 + DZ


def wire_paths():
    """Returns {bundle_key: {"label", "conductors", "paths": {name: [pts]}, "frame"}}."""
    lcx, lcy = LID_CONV_CX, LID_CONV_CY
    mic_pts = [
        MIC_PAD_E,
        (43.50, -53.60, 49.50 + DZ),
        (EAST_CHANNEL_X, -50.00, EAST_CHANNEL_Z),
        (EAST_CHANNEL_X, +8.50, EAST_CHANNEL_Z),
        (lcx + 4.5, lcy - 20.0, 47.10 + DZ),
        (lcx + 3.0, lcy - 15.5, 46.85 + DZ),
        (lcx + 2.5, lcy - 11.0, 46.55 + DZ),
    ]
    sharp_pts = [
        (0.00, SHARP_HEADER_Y, 41.25 + DZ),
        (21.50, SHARP_HEADER_Y, 41.25 + DZ),
        (21.50, lcy - 10.0, 41.25 + DZ),
        (lcx - 8.5, lcy - 10.0, 44.75 + DZ),
    ]
    base_paths = {}
    for nm, pin in BASE_GPIO_MAP:
        base_paths[nm] = base_gpio_path(pin)
    return {
        "MIC": {"label": "Single INMP441 mic (X +34.5, Y -53.6) -> Lid MTCELL converter (East lid C-clip channel)",
                "conductors": 6, "frame": "lid", "paths": {"6-wire bundle (VDD, GND, SCK, WS, SD, L/R)": mic_pts}},
        "SHARP": {"label": "Sharp 2.7\" memory display header (south edge) -> Lid MTCELL converter (under converter)",
                  "conductors": 5, "frame": "lid", "paths": {"5-wire bundle (VIN, GND, CLK, DI, CS)": sharp_pts}},
        "BASE_GPIO": {"label": "Base MTCELL converter -> Pi 5 40-pin GPIO (east drop, under the ribbon layer)",
                      "conductors": 8, "frame": "base", "paths": base_paths},
    }




# -----------------------------------------------------------------------------
# discrete BASE wires (power, enable, 5V feed, GPIO leads, GPS) — moved here from the builder so the
# routing owner can edit them without touching the CAD script. Coordinates in mm, closed-clamshell base frame.
# -----------------------------------------------------------------------------
# Termination pads (mm).  Pololu U3V70F5 (board top Z 5.0, X 34.4..49.64, Y -44.5..-3.86): VOUT/GND at the North end,
# VIN/GND + EN at the South end, soldered on the top face.  #4755 charger hangs from the deck (board underside Z 27.0):
# BAT pad on its West edge, GND pad on its East edge.  WAGO 221-413 stand on edge: 3 entries stacked in Z on the inner end.
POL_TOP_Z = 5.00
POL_VOUT, POL_GND_N = (40.60, -5.20), (43.00, -5.20)          # West of the NE M2 boss screw (X 45.75..49.25)
POL_VIN, POL_GND_S, POL_EN = (42.00, -43.00), (44.60, -43.00), (39.60, -41.00)   # East of the SW M2 boss screw
CHG_UNDER_Z = 25.95 + DZ_CHG
CHG_BAT, CHG_GND = (-8.60, -46.00), (21.40, -46.00)
# current: three WAGO blocks stand ENTRIES-UP in the South bay (see build_gemmadex.py WAGO_*): entry i of block b sits on the
# top face (Z = WAGO_Z1) at the pole centre. Guide topology (default wiring topology): +5V block (Pololu VOUT, Pi pins 2 & 4,
# speaker / Light Gem 5 V), power GND block (charger GND, Pololu GND, Pi pins 6 & 9, switch common), button GND block (8 switch
# grounds + 1 lead to Pi pin 14). The pack's JST lead goes to the charger; charger BAT -> Pololu VIN directly.
WAGO_ENTRY_Y = 0.5 * (BUILDER["WAGO_Y0"] + BUILDER["WAGO_Y1"])
WAGO_TOP_Z = BUILDER["WAGO_Z1"]


def wago_entry(block, i):
    x0, x1 = BUILDER["WAGO_XS"][block]
    n = BUILDER.get("WAGO_POLES", (3, 5, 3))[block]
    return (x0 + (x1 - x0) * (i + 0.5) / n, WAGO_ENTRY_Y)


BATT_LEAD_X, BATT_LEAD_Y = BUILDER["BATT_X0"] + 0.20, BUILDER["BATT_Y0"] + 2.20               # West end face, South corner
BATT_TOP_Z = BUILDER["BATT_Z1"]
LANE_5V = (-13.00, BATT_TOP_Z + 3.25)    # X, Z of the +5V lead over the battery (under the speaker, beside the D-pad cradle)
LANE_GND = (-8.00, BATT_TOP_Z + 1.25)    # X, Z of the power GND lead over the battery


def base_misc_wires():
    """current base harness (closed clamshell, mm). Every lead is ONE densified polyline from pad to pad; `term` lists the parts
    its two ends are allowed to touch. Routes use the current room: over the battery (Z 25.2..32.7), the floor channel under it
    (Z 1.8..6.45) and the WAGO bend zone above the entries-up blocks."""
    zt = WAGO_TOP_Z
    p2x, p2y = pi_pin_xy(2)
    p6x, p6y = pi_pin_xy(6)
    p13x, p13y = pi_pin_xy(13)
    p8x, p8y = pi_pin_xy(8)
    p22x, p22y = pi_pin_xy(22)
    p32x, p32y = pi_pin_xy(32)
    p40x, p40y = pi_pin_xy(40)
    hy = PI_Y0 + 48.50
    dzv = DZ - 1.50                    # current deck-hung parts sit this much higher than in current..current
    x5, z5 = LANE_5V
    xg, zg = LANE_GND
    W = []

    def add(name, r, mat, pts, term):
        W.append({"name": name, "r": r, "mat": mat, "densify": True, "term": term,
                  "pts": [tuple(round(c, 3) for c in q) for q in pts]})

    eb = [wago_entry(0, i) for i in range(5)]      # button GND block (West, 221-415)
    eg = [wago_entry(1, i) for i in range(3)]      # power GND block (Center, 221-413)
    e5 = [wago_entry(2, i) for i in range(3)]      # +5V block (East, 221-413, next to Pololu)
    gps_z_hi = BUILDER.get("GPS_SLOT_Z", (24.2, 40.2))[1]
    # (a) pack lead (JST) -> charger BAT corner: out of the West end face, up the West side, East along the South lane
    add("HW_Wire_Batt_To_ChgJST", 0.72, "red", [
        (BATT_LEAD_X, BATT_LEAD_Y, BATT_TOP_Z - 13.0), (-37.1, BATT_LEAD_Y, BATT_TOP_Z - 13.0), (-37.1, -56.5, 22.0), (-30.0, -57.2, 31.0),
        (-12.5, -56.0, 33.0), (-9.5, -47.0, CHG_UNDER_Z - 3.5), (-8.0, -44.5, CHG_UNDER_Z - 0.55)], ("HW_2_Battery", "HW_4_Charger"))
    # (b) charger BAT -> Pololu VIN (direct, 18-20 AWG): East over the battery at Y -39 (North of the hold-down pads), down the East side
    add("HW_Wire_ChgBAT_To_PololuVIN", 0.75, "red", [
        (CHG_BAT[0], CHG_BAT[1], CHG_UNDER_Z - 0.55), (CHG_BAT[0], -44.0, CHG_UNDER_Z - 1.5), (-9.5, -39.0, BATT_TOP_Z + 4.2), (32.5, -39.0, BATT_TOP_Z + 3.2),
        (36.5, -42.0, 14.0), (POL_VIN[0], POL_VIN[1], 9.0), (POL_VIN[0], POL_VIN[1], POL_TOP_Z + 0.75 - 0.15)],
        ("HW_4_Charger", "HW_3_Boost_Pololu"))
    # (c) charger GND -> power GND block (Center, HW_9_WAGO221_1), entry 3
    add("HW_Wire_ChgGND_To_WAGOGnd", 0.70, "black", [
        (CHG_GND[0], CHG_GND[1], CHG_UNDER_Z - 0.55), (CHG_GND[0], -48.0, CHG_UNDER_Z - 1.2), (18.5, -53.0, 32.0), (eg[2][0], -57.5, 26.0),
        (eg[2][0], eg[2][1], zt + 1.6), (eg[2][0], eg[2][1], zt + 0.55)], ("HW_4_Charger", "HW_9_WAGO221_1"))
    # (d) Pololu VOUT -> +5V block (East, HW_9_WAGO221_2), entry 3: short direct South run down the East Pololu lane!
    add("HW_Wire_PololuVOUT_To_WAGO5V", 0.75, "yellow", [
        (POL_VOUT[0], POL_VOUT[1], POL_TOP_Z + 0.75 - 0.15), (POL_VOUT[0], POL_VOUT[1], 14.5), (POL_VOUT[0], -40.0, 14.5),
        (37.5, -46.0, 16.5), (36.5, -55.0, 23.5), (e5[2][0], -58.5, 24.5), (e5[2][0], e5[2][1], zt + 0.55)],
        ("HW_3_Boost_Pololu", "HW_9_WAGO221_2"))
    # (e) Pololu GND (output end) -> power GND block (Center, HW_9_WAGO221_1), entry 2: down the East side of the battery
    add("HW_Wire_PololuGND_To_WAGOGnd", 0.75, "black", [
        (POL_GND_N[0], POL_GND_N[1], POL_TOP_Z + 0.75 - 0.15), (POL_GND_N[0], POL_GND_N[1], 12.0), (POL_GND_N[0], -40.0, 12.5),
        (38.5, -45.0, 14.0), (33.5, -55.5, 22.5), (18.0, -59.5, 24.5), (eg[1][0], -59.5, 24.5), (eg[1][0], eg[1][1], zt + 0.55)],
        ("HW_3_Boost_Pololu", "HW_9_WAGO221_1"))
    # (f) +5V block entry 1 -> Pi pin 2 (2 wires in the build; one modelled): up, West-North over the battery, North over the Pi
    add("HW_Wire_WAGO5V_To_Pi5_Pin2", 0.72, "red", [
        (e5[0][0], e5[0][1], zt + 0.55), (e5[0][0], e5[0][1], 27.5), (18.0, -59.0, z5), (x5, -56.0, z5), (x5, 2.0, z5),
        (x5, 50.0, z5), (-38.0, 52.0, 26.0), (p2x, 56.0, 23.0), (p2x, p2y, pin_end_z(0.72))], ("HW_9_WAGO221_2", "HW_1i_Pi5_40Pin"))
    # (g) power GND block entry 1 -> Pi pin 6 (2 wires in the build; one modelled)
    add("HW_Wire_WAGOGnd_To_Pi5_Pin6", 0.72, "black", [
        (eg[0][0], eg[0][1], zt + 0.55), (eg[0][0], eg[0][1], 28.0), (xg, -59.5, 31.2), (xg, -50.0, 31.2),
        (xg, -40.0, zg), (xg, 2.0, zg), (xg, 50.0, zg), (-33.0, 52.5, 25.4), (p6x, 56.0, 23.0), (p6x, p6y, pin_end_z(0.72))],
        ("HW_9_WAGO221_1", "HW_1i_Pi5_40Pin"))
    # (h) SS12D00 common pin -> Pololu EN: through the clamp window, then the 7.0 mm FLOOR CHANNEL under the raised battery
    add("HW_Wire_Switch805_To_PololuEN", 0.50, "orange", [
        (-44.4, -4.0, 10.5), (-38.6, -4.0, 9.2), (-39.0, -12.0, 4.5), (-30.0, -16.0, 4.5), (28.0, -16.0, 4.5),
        (33.2, -20.0, 5.0), (33.2, -38.0, 6.5), (37.0, -41.0, 7.6), (POL_EN[0], POL_EN[1], POL_TOP_Z + 0.50 - 0.10)],
        ("HW_5_SlideSwitch", "HW_3_Boost_Pololu"))
    # (i) control-deck switch signals (bundle leaves the D-pad cradle's North edge) -> North past the speaker -> pin 13 end
    add("HW_Wire_Buttons_To_GPIO", 0.65, "green", [
        (-28.2, -2.0, 24.5 + dzv), (-28.2, 4.0, BATT_TOP_Z + 4.5), (-28.2, 44.0, 31.0), (p13x, 52.5, 24.5), (p13x, p13y, pin_end_z(0.65))],
        ("HW_1i_Pi5_40Pin",))
    # (j) switch grounds -> button GND block (West, HW_9_WAGO221_0; D-pad cradle and 4-button cradle bundles drop through the bend zone)
    add("HW_Wire_DPadGND_To_WAGOBtn", 0.65, "black", [
        (-14.0, -38.0, 24.8 + dzv), (-15.5, -47.0, 34.0), (-15.5, -58.5, 32.0), (eb[3][0], eb[3][1], 24.5), (eb[3][0], eb[3][1], zt + 0.55)],
        ("HW_9_WAGO221_0",))
    add("HW_Wire_BtnGND_To_WAGOBtn", 0.65, "black", [
        (12.0, -28.0, 22.3 + dzv), (12.0, -35.0, 34.0), (4.0, -55.0, 33.5), (eb[4][0], -60.5, 29.0), (eb[4][0], eb[4][1], 23.0), (eb[4][0], eb[4][1], zt + 0.55)],
        ("HW_9_WAGO221_0",))
    # (k) #3885 STEMMA JST (North edge) -> pin 32
    add("HW_Wire_Spk3885_To_GPIO_PWM", 0.60, "purple", [
        (-14.0, 45.95, 20.8 + dzv), (-12.5, 48.5, 20.0 + dzv), (p32x, hy + 1.0, 27.0), (p32x, p32y - 1.6, 22.5),
        (p32x, p32y, pin_end_z(0.60))], ("HW_6_Speaker", "HW_1i_Pi5_40Pin"))
    # (l) NeoPixel Jewel (underside pads, West rim) -> down the speaker / DSI valley -> pin 40
    add("HW_Wire_Jewel_To_GPIO", 0.58, "yellow", [
        (25.6, 30.5, 26.62 + DZ), (21.0, 31.0, 24.6 + dzv), (13.2, 31.5, 24.6 + dzv), (11.6, 33.0, 23.6 + dzv), (11.6, 37.0, 21.5 + dzv),
        (11.6, 45.5, 20.95 + dzv), (p40x, hy, 27.0), (p40x, p40y, pin_end_z(0.58))], ("HW_16_NeoPixel", "HW_1i_Pi5_40Pin"))
    # (m) GPS: u.FL micro-coax from the board (West-wall card slot, component side) up to the deck-roof patch + UART to pins 8/10
    add("HW_Wire_GPS_uFL_Coax", 0.52, "coax_black", [
        (-45.4, 4.0, gps_z_hi - 1.6), (-43.0, 5.0, gps_z_hi + 0.1), (-40.6, 7.5, gps_z_hi + 0.8), (-38.6, 9.0, BUILDER["BASE_H"] - BUILDER["DECK_ROOF_T"] + BUILDER.get("GPS_PATCH_RECESS", 0.5) - BUILDER["GPS_PATCH_T"] - 0.30)],
        ("HW_15_GPS", "HW_15b_GPS"))
    add("HW_Wire_GPS_To_GPIO_UART0", 0.55, "spi_blue", [
        (-45.0, 19.5, gps_z_hi - 0.6), (-43.0, 26.0, gps_z_hi - 2.2), (-38.0, 45.0, 30.0), (p8x, 53.0, 24.5), (p8x, p8y, pin_end_z(0.55))],
        ("HW_15_GPS", "HW_1i_Pi5_40Pin"))
    return W


DECK_OPEN_SERVICE_MM = 60.0     # extra slack on deck<->tub leads so the deck can hinge open beside the tub (guide Steps 10-13)


def wire_report(service_mm=15.0, round_to=5.0):
    rep = {}
    for k, b in wire_paths().items():
        lens = {nm: polyline_len(p) for nm, p in b["paths"].items()}
        lmax = max(lens.values())
        cut = math.ceil((lmax + service_mm + (DECK_OPEN_SERVICE_MM if k == "BASE_GPIO" else 0.0)) / round_to) * round_to
        rep[k] = {
            "label": b["label"],
            "conductors": b["conductors"],
            "routed_mm_each": {nm: round(v, 1) for nm, v in lens.items()},
            "routed_max_mm": round(lmax, 1),
            "cut_length_mm": cut,
            "cut_length_in": round(cut / 25.4, 2),
        }
    # every discrete base lead (single conductor or bundle) with its exact routed length + cut length
    for w in base_misc_wires():
        L = polyline_len(w["pts"])
        deck_link = w["name"] in DECK_LINK_WIRES
        cut = math.ceil((L + service_mm + (DECK_OPEN_SERVICE_MM if deck_link else 0.0)) / round_to) * round_to
        key = w["name"].replace("HW_Wire_", "BASE_")
        info = BASE_WIRE_INFO.get(w["name"], ("misc", w["name"]))
        rep[key] = {
            "label": info[1],
            "group": info[0],
            "conductors": info[2] if len(info) > 2 else 1,
            "wire_od_mm": round(2.0 * w["r"], 2),
            "deck_to_tub": deck_link,
            "routed_mm_each": {w["name"]: round(L, 1)},
            "routed_max_mm": round(L, 1),
            "cut_length_mm": cut,
            "cut_length_in": round(cut / 25.4, 2),
        }
    return rep


# leads with one end on a deck-hung part (#4755, speaker, cradles, GPS, Jewel): cut = closed route + 15 + 60 mm open-deck loop
DECK_LINK_WIRES = {"HW_Wire_Batt_To_ChgJST", "HW_Wire_ChgBAT_To_PololuVIN", "HW_Wire_ChgGND_To_WAGOGnd", "HW_Wire_Buttons_To_GPIO",
                   "HW_Wire_DPadGND_To_WAGOBtn", "HW_Wire_BtnGND_To_WAGOBtn",
                   "HW_Wire_Spk3885_To_GPIO_PWM", "HW_Wire_Jewel_To_GPIO"}
BASE_WIRE_INFO = {
    "HW_Wire_Batt_To_ChgJST": ("power: battery -> charger", "#5035 pack lead (W end, S corner, factory JST) -> #4755 BATT JST"),
    "HW_Wire_ChgBAT_To_PololuVIN": ("power: charger -> Pololu", "#4755 BAT pad -> South lane -> round the FR pillar -> Pololu VIN"),
    "HW_Wire_ChgGND_To_WAGOGnd": ("power: charger -> WAGO", "#4755 GND pad -> power GND WAGO (lever 1)"),
    "HW_Wire_PololuVOUT_To_WAGO5V": ("power: Pololu -> WAGO", "Pololu VOUT -> over the battery -> +5V WAGO (lever 1)"),
    "HW_Wire_PololuGND_To_WAGOGnd": ("power: Pololu -> WAGO", "Pololu GND (output end) -> East of the battery -> power GND WAGO (lever 2)"),
    "HW_Wire_WAGO5V_To_Pi5_Pin2": ("power: WAGO -> Pi", "+5V WAGO (lever 2) -> over the battery and the Pi -> Pi 5 pin 2 (and pin 4)"),
    "HW_Wire_WAGOGnd_To_Pi5_Pin6": ("power: WAGO -> Pi", "power GND WAGO (lever 3) -> over the battery and the Pi -> Pi 5 pin 6 (and pin 9)"),
    "HW_Wire_Switch805_To_PololuEN": ("power: switch -> EN", "SS12D00 common pin -> floor channel under the battery -> Pololu EN"),
    "HW_Wire_Buttons_To_GPIO": ("signal", "8 switch signal wires (D-pad cradle N edge) -> Pi 5 header (pin 13 end)", 8),
    "HW_Wire_DPadGND_To_WAGOBtn": ("ground: switches -> WAGO", "4 D-pad switch grounds -> button GND WAGO", 4),
    "HW_Wire_BtnGND_To_WAGOBtn": ("ground: switches -> WAGO", "4 button switch grounds -> button GND WAGO", 4),
    "HW_Wire_Spk3885_To_GPIO_PWM": ("signal", "#3885 STEMMA speaker (3-wire) -> Pi 5 pin 32 (PWM0) end", 3),
    "HW_Wire_Jewel_To_GPIO": ("signal", "NeoPixel Jewel (5V, GND, DIN) -> Pi 5 pin 40 (GPIO21) end", 3),
    "HW_Wire_GPS_uFL_Coax": ("signal", "GPS u.FL micro-coax -> ceramic patch"),
    "HW_Wire_GPS_To_GPIO_UART0": ("signal", "GPS 4-wire UART0 (VIN, GND, TX, RX) -> Pi 5 pins 8/10 end", 4),
}


def full_report():
    out = {"ribbons": {}, "wires": wire_report()}
    for k in ("DSI", "CSI", "FFC"):
        r = solve_ribbon(k)
        out["ribbons"][k] = {
            "label": r["spec"]["label"],
            "part": r["spec"]["part"],
            "stock_mm": r["spec"]["stock_mm"],
            "lid_fixed_mm": round(r["lid_no_pleat"].length, 1),
            "base_fixed_mm": round(r["base"].length, 1),
            "service_loop_mm_by_pose": {f"{int(a)}deg": round(v["len"], 1) for a, v in r["loops"].items()},
            "service_loop_min_r_mm_by_pose": {f"{int(a)}deg": round(v["rmin"], 2) for a, v in r["loops"].items()},
            "routed_worst_case_mm": r["routed_mm"],
            "routed_worst_case_in": round(r["routed_mm"] / 25.4, 2),
            "slack_mm": r["slack_mm"],
            "loop_breathing_mm": r["loop_breathing_mm"],
            "pleat_legs": r["pleat_legs"],
            "pleat_leg_mm": r["pleat_leg_mm"],
            "modelled_worst_case_centerline_mm": r["modelled_worst_mm"],
            "min_static_bend_r_mm": r["min_static_bend_r_mm"],
            "min_hinge_loop_bend_r_mm": r["min_loop_bend_r_mm"],
            "min_hinge_loop_clearance_mm": r["min_loop_clear_mm"],
            "folds_45deg": r["folds_45"],
            "events": [(e[0], tuple(round(c, 2) for c in e[1])) for e in (r["lid"].events + r["base"].events)],
        }
    return out


if __name__ == "__main__":
    import json
    rep = full_report()
    for k, r in rep["ribbons"].items():
        print(f"{k}: routed {r['routed_worst_case_mm']} mm (lid {r['lid_fixed_mm']} + loop {max(r['service_loop_mm_by_pose'].values())} + base {r['base_fixed_mm']}) "
              f"stock {r['stock_mm']} slack {r['slack_mm']} pleat {r['pleat_legs']}x{r['pleat_leg_mm']} modelled {r['modelled_worst_case_centerline_mm']} "
              f"rmin_static {r['min_static_bend_r_mm']} rmin_loop {r['min_hinge_loop_bend_r_mm']} clr {r['min_hinge_loop_clearance_mm']} loops {r['service_loop_mm_by_pose']} rmin_by_pose {r['service_loop_min_r_mm_by_pose']}")
    for k, w in rep["wires"].items():
        print(k, w["routed_max_mm"], w["cut_length_mm"], w["routed_mm_each"])
    print(json.dumps(rep["ribbons"]["DSI"]["events"], indent=0)[:3000])
