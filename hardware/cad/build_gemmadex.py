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
"""GemmaDex 2 enclosure builder (headless Blender).

Builds every printed part of the GemmaDex 2 handheld field guide -- a one-handed, vertical flip-open
clamshell: a lower palm tub + control deck, an upper lid that carries the 3.5-inch DSI main display above
the 2.7-inch Sharp Memory LCD, and a coaxial click-hinge barrel -- and writes them as watertight,
print-oriented STL files (millimetres) using the part names of `hardware/stl/`.

The internal electronics (Raspberry Pi 5, battery, charger, boost converter, displays, camera, switches,
wire harnesses and flat ribbons) are modelled too, so the assembly can be inspected, rendered or exported
to glTF. They never change the printed geometry.

Requirements: Blender 5.2.x LTS (uses Blender's bundled Python; no extra packages).

Run from the repository root:
    blender --background --python hardware/cad/build_gemmadex.py -- --out build/

Useful flags (everything after the "--"; see `parse_args()` and hardware/cad/README.md):
    --out DIR          output folder (default: ./build)
    --no-vendor-cad    use dimensioned placeholder boxes for the vendor meshes that are not shipped
    --vendor-dir DIR   extra folder to search for vendor meshes (see fetch_vendor_cad.py)
    --coupon-only      build only the hinge fit coupon
    --glb / --blend    also export the assembly as glTF binary / .blend
    --render           render two studio stills of the assembly

Units: the Blender scene works in metres (`MM = 0.001`). Coordinates are for the closed clamshell:
X = width (+X right), Y = depth (+Y toward the hinge), Z = up.
"""


import bmesh
import bpy
import json
import math
import mathutils
import os
import sys

_CAD_DIR = os.path.dirname(os.path.abspath(__file__))
if _CAD_DIR not in sys.path:
    sys.path.insert(0, _CAD_DIR)
import cable_routing as CR  # noqa: E402  (3D flat-ribbon / wire routing engine, pure Python)
import hinge_profiles as HG  # noqa: E402  (click-hinge cartridge + split hinge sleeve profiles, mm)


# =============================================================================
# 1. VERIFIED GEMMADEX 2.0 CONSTANTS (meters; 0.001 = 1.0 mm)
# =============================================================================
MM = 0.001

# One-Handed Vertical Communicator Envelope (106.0 x 144.0 mm)
W = 106.0 * MM                 # X: -53.0 .. +53.0 mm (one-handed grip width)
D = 144.0 * MM                 # Y: -72.0 .. +72.0 mm (1 : 1.358 vertical communicator ratio)
R_CORNER = 12.0 * MM           # Generous R12 mm smooth vertical corners (16 segs)
H_PEBBLE_BOT = 5.40 * MM       # Smooth 10-seg G1 pebble palm-belly curve on lower tub (<=44 deg!)
H_PEBBLE_TOP = 3.80 * MM       # Smooth 10-seg G1 crown curve on upper flip-lid (<=44 deg!)
STEP_INSET = 0.75 * MM         # Perimeter rabbet shadow-line step

TUB_H = 40.10 * MM             # current: +15.0 mm deeper lower tub (current 25.10) for bulky hand-built hook-up wiring: 7.0 mm wire vault under a raised battery + 10.2 / 12.8 mm under the switch cradles
DZ_TUB = TUB_H - 23.60 * MM    # current: +16.50 mm Z shift (vs current) applied to Deck, Hinge & Upper Flip-Lid stack (floor parts stay on Z = FLOOR_T; the battery rides BATT_RAISE)
DECK_H = 7.80 * MM             # Inset upper control deck height (Z: 25.10 .. 32.90 mm)
BASE_H = TUB_H + DECK_H        # 32.90 mm total lower base height
CLOSED_GAP = 3.60 * MM             # 3.60 mm closed-clamshell gap -> +0.95 mm D-Pad & +1.99 mm Color Cap gap below closed bezel!
LID_Z0 = BASE_H + CLOSED_GAP       # 36.50 mm inner lid bezel face
LID_BEZEL_T = 3.00 * MM        # 3.00 mm inner lid bezel (Z: 36.50 .. 39.50 mm)
LID_H = 19.90 * MM             # 19.90 mm upper flip-lid (Z: 36.50 .. 56.40 mm)
LID_Z1 = LID_Z0 + LID_H        # 56.40 mm outer rear lid plane

WALL = 2.20 * MM               # 5-perimeter structural FDM wall
FLOOR_T = 1.80 * MM            # 9-layer bottom plate thickness
DECK_ROOF_T = 2.55 * MM        # thickened control deck roof (interior ceiling Z = 28.85 mm, >=2.04 mm solid skin over all blind bosses -> zero screw show-through!)
LID_ROOF_T = 2.00 * MM         # Outer lid rear wall thickness (interior ceiling Z = 52.90 mm)

# Coaxial Through-Hole Hinge Axis (full-width spine at +Y: clamshell click-hinge cartridge + 3-Ribbon Drum!)
HINGE_Y = D / 2.0                       # +72.00 mm
HINGE_Z = (BASE_H + LID_Z0) * 0.5       # +33.000 mm
HINGE_R = 6.60 * MM                     # Ø13.20 mm generous coaxial multi-ribbon & click-hinge barrel
HINGE_BORE_R = 4.60 * MM                # Ø9.20 mm high-capacity coaxial ribbon through-hole!
HINGE_CLR_R = 6.95 * MM                 # 0.35 mm radial clearance
LID_BODY_Y_MAX = HINGE_Y - HINGE_CLR_R  # +65.05 mm planar rear edge before hinge

# 4x Visible Bottom-Plate M2.5 Closure Screws (current: RL at (-46.50, +63.80 mm) clears Pi 5 PCB Y<=60.50 & the 7a-left mortise X>=-42.35)
BASE_M3_COORDS = [
    ("FL", -43.50 * MM, -49.50 * MM),
    ("FR", +43.50 * MM, -49.50 * MM),
    ("RL", -46.50 * MM, +63.80 * MM),   # current: 0.95 mm West (was -45.55) -> 1.55 mm wall between its counterbore and the 7a-left mortise
    ("RR", +37.50 * MM, +0.80 * MM),
]

# 4x Corner M2.5 Closure Fasteners on Inner Lid Bezel
LID_M3_COORDS = [
    ("FL", -43.50 * MM, -61.00 * MM),
    ("FR", +43.50 * MM, -61.00 * MM),
    ("RL", -43.50 * MM, +56.50 * MM),
    ("RR", +43.50 * MM, +56.50 * MM),
]

# 4x Captive barbed silicone / TPU screen bumpers on the inner lid bezel
BUMPER_COORDS = [
    ("FL", -43.50 * MM, -52.50 * MM),
    ("FR", +43.50 * MM, -52.50 * MM),
    ("RL", -43.50 * MM, +48.50 * MM),
    ("RR", +43.50 * MM, +48.50 * MM),
]

# --- UPPER FLIP LID: STACKED DUAL SCREENS (main display above the memory display) + REAR CAMERA + TOP-CREST MIC ---
# 1. Main display: Waveshare 3.5" DSI Touchscreen (77.28 x 65.83 mm PCB, VA 70.67 x 53.27 mm)
# True 0-deg upright orientation (`axis_map=('z', 'x', 'y')`, det = +1), checked against a real module:
#    2.55 mm thin glass border is at North (-Y), 9.96 mm FPC chin is at South (+Y), 15-pin DSI ZIF + 3.4 mm standoff slant on West (-X),
#    and 15.6 mm standoff slant on East (+X) — ALL 4 rear counterbored M2.5 screws active (zero tape needed!):
WS_X, WS_Y = 0.00 * MM, -30.50 * MM
WS_MOD_W, WS_MOD_D = 77.28 * MM, 65.83 * MM
WS_VA_W, WS_VA_D = 70.67 * MM, 53.27 * MM
WS_VA_CY = WS_Y - 32.80 * MM + 2.55 * MM + (WS_VA_D * 0.5)      # -34.115 mm (0.00 mm exact alignment to upright active pixels!)
WS_FRONT_Z = LID_Z0 + 1.85 * MM                                 # 38.35 mm (1.85 mm bezel lip -> >3.8 mm above Color Caps!)
WS_M25_X = (-35.10 * MM, +22.90 * MM)   # upright back view (`3.4 mm` West / `15.6 mm` East slant matches physical screen!)
WS_SKIP_HOLE = None                     # NE standoff (+22.90, -51.1125) is 12.2 mm West of INMP441 -> ALL 4 rear M2.5 screws active!
WS_M25_Y = (WS_Y - 20.6125 * MM, WS_Y + 28.3875 * MM)           # (-51.1125, -2.1125 mm)

# 2. memory display: Adafruit #4694 Sharp 2.7" Memory LCD (63.50 x 55.88 mm PCB, VA 58.80 x 35.30 mm)
#    Active pixel area is offset +2.12 mm South (+Y) toward 9-pin header (`#4694` Eagle `.brd` + Sharp `LS027B7DH01` Fig. 8-1):
SHARP_X, SHARP_Y = 0.00 * MM, +31.80 * MM
SHARP_PCB_W, SHARP_PCB_D = 63.50 * MM, 55.88 * MM
SHARP_HOLE_W, SHARP_HOLE_D = 58.42 * MM, 50.80 * MM
SHARP_VIEW_W, SHARP_VIEW_D = 58.80 * MM, 35.30 * MM
SHARP_VA_CY = SHARP_Y + 2.12 * MM                               # +33.92 mm (masks north COG driver cleanly under bezel!)
SHARP_SEAT_DZ = 2.05 * MM                                       # shallow crisp 2.05 mm Sharp seat (+0.65 mm, 0.45 mm shallower than !)
SHARP_BOSS_TOP_DZ = 4.15 * MM                                   # 4.15 mm boss top -> 2.10 mm above seat (1.64 mm glass + 0.46 mm protective air gap)
SHARP_BORE_DEPTH = 2.55 * MM                                    # 2.55 mm deep blind bore (+0.15 mm tip buffer on M2.5x4 screw + 1.60 mm / 8-layer Creme skin!)

# 3. Rear Upper Optical Suite: Pi Camera Module 3 (180-deg rotated so 22-pin ZIF exits South `+Y` at `-40.400 mm` straight toward hinge!)
CAM_X, CAM_Y = 0.00 * MM, -54.80 * MM
CAM_W, CAM_D = 25.00 * MM, 23.862 * MM
CAM_TOP_NOZIF_Y = CAM_Y - 9.462 * MM                            # -64.262 mm (+5.54 mm clear of -69.80 mm north lid wall!)
CAM_RIBBON_SOUTH_Y = CAM_Y + 14.400 * MM                        # -40.400 mm (South ribbon exit!)
CAM_M2_X = (CAM_X - 10.50 * MM, CAM_X + 10.50 * MM)
CAM_M2_Y = (CAM_Y - 0.100 * MM, CAM_Y + 12.400 * MM)            # (-54.900, -42.400 mm)

# 4. Rear Lid Secondary Details: Captive Pill Status Indicator (Upper-Left) + Top-Crest Circular Ø14.0mm INMP441 I2S MEMS Mic (Upper-Right!)
REAR_PILL_X, REAR_PILL_Y = -22.50 * MM, -55.80 * MM   # clears NW Waveshare boss (-35.10, -51.1125) & Camera 3 (0, -54.80)
REAR_PILL_W, REAR_PILL_D = 11.00 * MM, 4.40 * MM
LID_MIC_X, LID_MIC_Y = +34.80 * MM, -53.60 * MM                 # Header-ready INMP441 cup + open-East C-clamp (`5p`), clears NE Waveshare boss (+22.90, -51.1125)
INMP441_BOSS_DY = 9.60 * MM                                     # 19.20 mm boss pitch (±9.60 mm outside Ø17.00 mm self-centering C-cup!)
# (former 3-dot inner-bezel "voice port" removed — ONE INMP441 mic only, rear top-right at LID_MIC_X/Y)

# --- LOWER CONTROL DECK: SWISS-GRID UPPER ROW (PILL + SPEAKER + JEWEL) & LOWER ROW (D-PAD + 4-BUTTON CLUSTER) + BOTTOM USB-C ---
# Upper Swiss-Grid Line (`Y = +30.50 mm`):
#   - Left (`X = -35.00`): Captive Power/Charge Status Pill Lens (`5e` + `5n` 3mm/5mm LED Shroud, zero extra switch -> exact 8 switches!)
#   - Center (`X = 0.00`): Perforated Dot-Matrix Grille + Adafruit #3885 STEMMA Speaker (`X = -26.90..+9.93`, 100% west of `X=+10` MIPI S-fold bay & south of `Y=+46` GPIO plenum!)
#   - Right (`X = +35.00`): Optional Modular Adafruit #2226 NeoPixel Jewel 7 (`Z = 27.05..29.55` above `Z=27` MIPI bay!) + 1.0" (`Ø25.4mm`) Watch-Glass / `5k` / `5l` Bezel
PILL_X, PILL_Y = -35.00 * MM, +30.50 * MM
PILL_BTN_X, PILL_BTN_Y = PILL_X, PILL_Y
PILL_BTN_W, PILL_BTN_D = 13.60 * MM, 6.80 * MM

SPK_X, SPK_Y = 0.00 * MM, +30.50 * MM
SPK3885_SHIFT_X, SPK3885_SHIFT_Y = -26.55 * MM, +15.26 * MM
SPK3885_M2_COORDS = (
    # Adafruit #3885 .brd holes are 2.54 mm inset on the 36.83 x 30.48 PCB -> 31.75 x 25.40 mm pattern
    (SPK3885_SHIFT_X + 2.54 * MM,  SPK3885_SHIFT_Y + 2.54 * MM),   # (-24.01, +17.80 mm)
    (SPK3885_SHIFT_X + 34.29 * MM, SPK3885_SHIFT_Y + 2.54 * MM),   # (+7.74,  +17.80 mm)
    (SPK3885_SHIFT_X + 2.54 * MM,  SPK3885_SHIFT_Y + 27.94 * MM),  # (-24.01, +43.20 mm)
    (SPK3885_SHIFT_X + 34.29 * MM, SPK3885_SHIFT_Y + 27.94 * MM),  # (+7.74,  +43.20 mm)
)
AMP_X, AMP_Y = +36.50 * MM, +48.50 * MM       # Optional Adafruit #3006 MAX98357A I2S 3W Amp (`Z = 23.20..24.77` in NE bay above Ethernet, east of GPIO plenum & north of MIPI bay!)
JEWEL_X, JEWEL_Y = +35.00 * MM, +30.50 * MM   # Optional Modular Adafruit #2226 NeoPixel Jewel 7 + 1.0" (Ø25.4mm) Watch-Glass / `5k` / `5l` Bezel
JEWEL_MNT_DY = 16.60 * MM
JEWEL_PCB_DY = 9.50 * MM                      # 2x Factory M2 holes on Adafruit #2226 NeoPixel Jewel PCB (`(+35.00, +21.00)` & `(+35.00, +40.00)`)

# Lower Swiss-Grid Line (`Y = -21.00 mm`, mirror-balanced `DPAD_X = -29.60 mm` vs `BTN_CLUSTER_CX = +30.20 mm`):
DPAD_X, DPAD_Y = -29.60 * MM, -21.00 * MM
DPAD_DISH_R = 19.20 * MM
DPAD_SPAN = 34.40 * MM                        # Covers 12.70 mm (5 x 2.54mm) 0.1" Perma-Proto / 12mm-Switch Cradle centers!
DPAD_ARM_W = 10.20 * MM                       # Leaves 12x12mm switch corners directly under Deck Z-stop ceiling!
DPAD_PITCH = 12.70 * MM                       # Exact 5 x 2.54 mm (0.500") switch pitch!
SW1119_ZMIN = 23.22 * MM                      # Places #1119 12x12x3.5mm housing at Z = 26.18..29.68mm, plunger top at Z = 32.18mm!

# Lower-Right 4-Button Colorful Cluster (Exact 0.1" = 2.54 mm Perma-Proto PCB grid: DX = 4 x 2.54mm, DY = 5 x 2.54mm!)
#   North = ASK General/Specimen Question | West = LISTEN Birdsong | East = SCAN Photo | South = BACK / Log
BTN_CLUSTER_CX, BTN_CLUSTER_CY = +30.20 * MM, -21.00 * MM
BTN_CLUSTER_DX = 10.16 * MM                   # Exact 4 x 2.54 mm (0.400") horizontal step!
BTN_CLUSTER_DY = 12.70 * MM                   # Exact 5 x 2.54 mm (0.500") vertical step -> Ø12.30 mm wells never touch!
BTN_NORTH_X, BTN_NORTH_Y = BTN_CLUSTER_CX,                  BTN_CLUSTER_CY + BTN_CLUSTER_DY  # (+30.20, -8.30 mm)  North: ASK
BTN_WEST_X, BTN_WEST_Y = BTN_CLUSTER_CX - BTN_CLUSTER_DX, BTN_CLUSTER_CY                   # (+20.04, -21.00 mm) West:  LISTEN
BTN_EAST_X, BTN_EAST_Y = BTN_CLUSTER_CX + BTN_CLUSTER_DX, BTN_CLUSTER_CY                   # (+40.36, -21.00 mm) East:  SCAN
BTN_SOUTH_X, BTN_SOUTH_Y = BTN_CLUSTER_CX,                  BTN_CLUSTER_CY - BTN_CLUSTER_DY  # (+30.20, -33.70 mm) South: BACK
BTN_WELL_R = 6.40 * MM                        # Ø12.80 mm cylindrical upper wells (clears Ø11.4–12.6mm A14 caps on 12x12x7.3mm switches while keeping >=3.46mm Deck bridges!)
BTN_CROWN_Z = BASE_H + 2.00 * MM              # 34.90 mm (+2.00 mm proud upper-left status pill lens)
DPAD_CROWN_Z = BASE_H + 2.65 * MM             # 35.55 mm (+2.65 mm proud cross D-Pad, +0.95 mm rest / +0.35 mm squeezed below 36.50 mm bezel!)
ACT_BTN_CROWN_Z = BASE_H + 1.61 * MM          # 34.51 mm (+1.61 mm proud color caps matching 10.80 mm real A14 cap on 23.710 mm 5i floor -> +1.99 mm below 36.50 mm bezel!)

# 4-Corner Bolted Cradle Boss Coordinates (eliminating cantilever flex on BOTH D-Pad 5j/5h and 4-Button 5i/5q cradles!)
DPAD_BOSS_COORDS = (
    (DPAD_X - 12.70 * MM, DPAD_Y + 12.70 * MM),                 # 0 NW: (-42.30, -8.30 mm)
    (DPAD_X - 12.70 * MM, DPAD_Y - 12.70 * MM),                 # 1 SW: (-42.30, -33.70 mm)
    (DPAD_X + 12.70 * MM, DPAD_Y + 12.70 * MM),                 # 2 NE: (-16.90, -8.30 mm)
    (DPAD_X + 12.70 * MM, DPAD_Y - 12.70 * MM),                 # 3 SE: (-16.90, -33.70 mm — 6.75 mm West of #4755!)
)
ACT_BOSS_COORDS = (
    (BTN_CLUSTER_CX + 10.16 * MM, BTN_CLUSTER_CY + 12.70 * MM), # 0 NE: (+40.36, -8.30 mm)
    (BTN_CLUSTER_CX + 10.16 * MM, BTN_CLUSTER_CY - 12.70 * MM), # 1 SE: (+40.36, -33.70 mm)
    (BTN_CLUSTER_CX - 10.16 * MM, BTN_CLUSTER_CY + 12.70 * MM), # 2 NW: (+20.04, -8.30 mm)
    (+10.60 * MM,                 -27.60 * MM),                 # 3 SW: (+10.60, -27.60 mm — wraps West of BTN_WEST & clears #4755 NE screw (+20.33, -34.09)!)
)

# Centered Bottom-Edge (-Y) USB-C Port (Adafruit #4755 bq24074 with desoldered barrel jack; CHG_TOP_Z = BASE_H - 4.65 mm = 28.25 mm -> 2.55 mm deep blind bore + 2.06 mm Creme skin!)
CHG_SHIFT_X, CHG_SHIFT_Y, CHG_TOP_Z = -10.15 * MM, -69.65 * MM, BASE_H - 4.65 * MM
DZ_CHG = CHG_TOP_Z - 27.40 * MM   # #4755 charger Z shift (+0.85 mm; deeper 2.55 mm boss bores)
USBC_X, USBC_Y, USBC_Z = 0.00 * MM, -D / 2.0, CHG_TOP_Z - 3.175 * MM  # 25.075 mm (aligned to 25.10 mm tub/deck seam!)

# Internal Boss-Free 26x26x4.2mm Sky-Facing u.FL GPS Ceramic Patch Window (`GPS_X = -38.00, GPS_Y = +11.70 mm` under flat 1.85mm PLA Deck roof!)
GPS_X, GPS_Y = -38.60 * MM, +12.10 * MM          # current: centre of the 25.5 x 25.4 mm deck-roof patch pocket (X -51.35..-25.85, Y -0.60..+24.85)
GPS_PCB_W, GPS_PCB_D = 16.00 * MM, 22.00 * MM
# current GPS home ("the GPS needed a better home"): the 25 x 25 x 4 mm ceramic patch is glued face-up against the deck roof in the
# pocket above; the 16 x 22 mm 5-pin breakout stands on its long edge in a card slot on the inside of the West tub wall
# (board plane = YZ, 16 mm tall), right below the patch, with a 10 mm-wide coax bay between them for the u.FL loop (R >= 5).
GPS_PATCH_W, GPS_PATCH_T = 25.00 * MM, 4.00 * MM
GPS_PATCH_RECESS = 0.50 * MM                      # pocket goes 0.50 mm up into the 2.55 mm deck roof
GPS_PATCH_POCKET_X = (-51.35 * MM, -25.85 * MM)
GPS_SLOT_Y = (+0.60 * MM, +22.60 * MM)           # board Y span (22.0) inside the slot rails
GPS_SLOT_X = (-49.45 * MM, -47.85 * MM)          # board X span (1.6 thick), components face +X (inboard)
GPS_SLOT_Z = (24.20 * MM, 40.20 * MM)            # board Z span (16.0): well above the Active Cooler (17.70) and right below the deck-roof patch; inboard of the deck tongue (X <= -49.62)
GPS_BOSS_X = GPS_X - 10.16 * MM
GPS_BOSS_DY = 10.16 * MM

# --- RASPBERRY PI 5 PLACEMENT + OFFICIAL TOP/UNDERSIDE STEP LAYOUT (rpi-5b_no_graphics.step) ---
# PCB origin = West (microSD) / South (USB-C + micro-HDMI) corner.  GPIO header along the North edge, USB/Ethernet on the East.
# balances PI_X0 = -48.60 mm & PI_PCB_Z0 = 4.14 mm (+0.70 mm lift up the R5.4 pebble curve) so BOTH an inserted microSD
# card on the West edge (1.90 mm STEP nominal / 2.05 mm max-tolerance overhang past PI_X0) AND a Samsung FIT Plus in the East
# USB 3.0 stack (11.60 mm nominal / 11.80 mm conservative protrusion past X = +39.40) sit inside >= 1.22 mm sealed pebble walls.
PI_X0, PI_Y0 = -48.60 * MM, +3.90 * MM
PI_PCB_W, PI_PCB_D, PI_PCB_Z0, PI_PCB_Z1 = 85.00 * MM, 56.00 * MM, 4.14 * MM, 5.74 * MM
PI_PORT_OVERHANG = 3.00 * MM                     # USB-A / RJ45 faces stand 3.0 mm proud of the 85 mm East edge
PI_USB_FACE_X = PI_X0 + PI_PCB_W + PI_PORT_OVERHANG   # +39.40 mm
PI_ETH_Y = (2.20 * MM, 18.20 * MM)               # RJ45 (South-East corner, centre 10.2), X 66.8..88.0, top 13.8 above PCB
PI_USB3_YC, PI_USB2_YC = 29.10 * MM, 47.00 * MM  # stacked USB-A centres (USB 3.0 blue = middle stack), body +-6.65, top 16.2 above PCB
PI_USB_LO_ZC = PI_PCB_Z1 + 4.18 * MM             # lower USB-A port centre (Z 9.92, official STEP +4.18 above PCB)
PI_USB_HI_ZC = PI_PCB_Z1 + 12.63 * MM            # upper USB-A port centre (Z 18.37, official STEP +12.63 above PCB)
PI_MIPI_X = ((47.30 * MM, 50.10 * MM), (53.50 * MM, 56.30 * MM))   # West slot = board label CAM/DISP 1 (DSI here) & East slot (nearer Ethernet) = CAM/DISP 0 (CSI here), vertical 22-pin FPC
PI_MIPI_Y = (0.60 * MM, 16.20 * MM)
PI_MICROSD_YC = 28.085 * MM                      # official STEP [0,1,314] card slot Y centre (socket Y 22.11..34.06, stop X +13.100)
MICROSD_L, MICROSD_W, MICROSD_BODY_T, MICROSD_LIP_T = 15.00 * MM, 11.00 * MM, 0.70 * MM, 1.00 * MM
MICROSD_OVERHANG_NOM = 1.90 * MM                 # 15.00 mm card seated against X = +13.100 mm STEP plastic backstop
MICROSD_OVERHANG_WORST = 2.05 * MM               # max-tolerance 15.10 mm SD card + 0.05 mm stop play (modelled on HW_1m)
FITPLUS_L, FITPLUS_W, FITPLUS_T = 23.60 * MM, 18.80 * MM, 7.30 * MM   # Samsung MUF-64AB (samsung.com spec)
FITPLUS_PROTRUDE_NOM = 11.60 * MM                # 23.60 mm total - 12.00 mm mated USB-A shield
FITPLUS_PROTRUDE_WORST = 11.80 * MM              # conservative 11.80 mm seated protrusion (tip +51.20 vs +51.75 bay wall -> 0.55 mm air)
TUB_USB_BAY_X1 = +51.75 * MM                     # internal blind East bay end -> >= 1.23 mm unbroken outer wall to +53.00

# --- Adafruit #5035 (3x 18650, 10,050 mAh) REAL envelope = 66.6 x 55.3 x 18.7 mm (adafruit.com/product/5035).
# (The Adafruit #353 mesh is only used as a stand-in shape and scaled to this envelope.)
BATT_X0, BATT_X1 = -35.80 * MM, +30.80 * MM     # 66.6 (cell axis along X; leads exit the WEST end face, South corner)
BATT_Y0, BATT_Y1 = -53.75 * MM, +1.55 * MM      # 55.3
BATT_RAISE = 7.00 * MM                           # current: battery rides on 9 floor pads -> 7.0 mm clear wire & JST vault underneath (4 layers of 22 AWG PVC or mated JST plug)
BATT_Z0, BATT_Z1 = 1.85 * MM + BATT_RAISE, 20.55 * MM + BATT_RAISE        # 18.7 thick (8.85 .. 27.55)
BATT_PAD_XS = (-30.50 * MM, -2.50 * MM, +25.50 * MM)    # pad centres (7.0 x 6.0 mm pads) -> 21 mm wide X channels between them
BATT_PAD_YS = (-47.50 * MM, -26.10 * MM, -4.70 * MM)    # -> 15.4 mm wide Y channels between them
BATT_BAY_CLR = 0.60 * MM                         # per-side bay clearance (shrink-wrap / cell-to-cell tolerance)
# --- WAGO 221-413 REAL size = 18.8 W (lever row) x 18.6 D (wire axis) x 8.4 H (wago.com). A real one lying flat would
# reach Y -72.6 (through the wall), so both blocks stand
# ON EDGE: wire axis along X (entries face the open centre gap), 8.4 along Y, lever row vertical (Z 1.85..20.65), levers North.
# current: THREE real blocks (wago.com datasheets: 221-413 = 18.8 W x 8.4 H x 18.8 D, 221-415 = 30.0 W x 8.4 H x 18.8 D, strip 11 mm)
# stand in the South bay with their WIRE ENTRIES FACING UP (depth axis = Z, width along X, 8.4 thin axis along Y, levers North):
# wires leave straight up into a 15 mm free bend zone (Z 20.65..35.65) under the deck, or drop between the blocks into the 7 mm
# floor channel that runs under the raised battery. Open sliding N/S guide rails (no X dividers) let you arrange the 3 blocks in
# any left-to-right order; default puts +5V on the East right next to the Pololu so short pre-cut VOUT leads reach with slack.
WAGO_D, WAGO_W, WAGO_H = 18.80 * MM, 18.80 * MM, 8.40 * MM       # 221-413: depth (wire axis), width (lever row), height
WAGO_415_W = 30.00 * MM
WAGO_XS = ((-40.40 * MM, -10.40 * MM), (-3.20 * MM, +15.60 * MM), (+21.60 * MM, +40.40 * MM))   # button GND (415, West), power GND (413, Ctr), +5V (413, East near Pololu)
WAGO_POLES = (5, 3, 3)
WAGO_LABELS = ("Button GND 221-415", "Power GND 221-413", "+5V 221-413")
WAGO_Y0, WAGO_Y1 = -66.80 * MM, -66.80 * MM + WAGO_H   # -66.80 .. -58.40 (levers North, 4.05 mm from the battery bay)
WAGO_Z0, WAGO_Z1 = 1.85 * MM, 1.85 * MM + WAGO_D      # 1.85 .. 20.65 (entries on the top face)
WAGO_BEND_ZONE_H = 15.00 * MM                          # reserved free volume above the entries (24.7 mm total to deck roof!)
BATT_S_RIB_Y = (BATT_Y0 - BATT_BAY_CLR - 0.80 * MM, BATT_Y0 - BATT_BAY_CLR)   # battery South stop rib

# --- reinforced bottom closure pillars (a plain r 3.00 pillar around the r 2.60 counterbore would be a 0.40 mm single-extrusion tube)
BASE_PILLAR_R = 4.50 * MM                        # 4.50 - 2.60 = 1.90 mm solid wall (>= 4 perimeters)
BASE_WEB_T = 3.40 * MM                           # full-height buttress webs into the outer tub walls
BOSS_WALL_LOG = []                               # every crush-rib boss logs (r_outer, r_bore, wall, height, flare) for the audit

# Repository paths (everything is relative to this file: <repo>/hardware/cad/build_gemmadex.py)
REPO_ROOT = os.path.abspath(os.path.join(_CAD_DIR, "..", ".."))
ADAFRUIT_CAD_DIR = os.path.join(REPO_ROOT, "third_party", "adafruit_cad_parts")   # MIT meshes (shipped)
VENDOR_CAD_DIR = os.path.join(_CAD_DIR, "vendor")                                  # not shipped, see fetch_vendor_cad.py
# Runtime options (filled in by main() from the command line)
OPTIONS = {"vendor_cad": True, "cad_dirs": [VENDOR_CAD_DIR, ADAFRUIT_CAD_DIR], "placeholders": []}

# Pi 5 Active Cooler cross-flow ventilation: 20 floor intake slots under the board + 13 rear-spine louvers
# + 7 West-wall louvers (3 South of the sealed microSD bay, 4 North of it, facing the cooler outlet).
REAR_VENT_XS_MM = (-30.0, -25.0, -20.0, -15.0, -10.0, -5.0, 0.0, +5.0, +10.0, +15.0, +20.0, +25.0, +30.0)
WEST_VENT_YS_MM = (+11.2, +15.2, +19.2, +41.0, +45.0, +49.0, +53.0)

# --- current/current: MONOLITHIC INTEGRAL-STOPPER CLICK-HINGE CARTRIDGE (right) + SPLIT HINGE SLEEVE / PRINTED PIVOT (left) ---
# Tuned from the physical `0_Hinge_Fit_Coupon` & `current` prints: pocket "+10" (0.10 mm) + socket "A" (4.08 / Ø6.82) + integral stopper in 7b (7d retired!):
# current EPOXY-POTTED HINGE (the real build: the steel key block and the cartridge "dug in" to the printed PLA). Both
# metal/plastic interfaces are now glue cavities, not press fits: the parts are potted with 5-minute or steel-filled epoxy
# (metal-filled two-part epoxy) so the torque is carried over the whole flat/face area instead of at two edges.
HINGE_POCKET_OFFSET = 0.35      # mm, current: +0.25 over the proven "+10" snug fit -> ~0.25-0.30 mm epoxy layer around the body
HINGE_KEY_AF = 4.88             # mm, current: +0.80 over the snug coupon "A" (4.08) -> ~0.40 mm epoxy layer on each key flat
HINGE_KEY_ROUND_D = 7.62        # mm, current: +0.80 over coupon "A" (6.82)
HINGE_KEY_EPOXY_FLOOR = 0.30 * MM   # current: socket floor cut 0.30 mm past the stack floor -> epoxy layer behind the key block
HINGE_GLUE_GROOVE_R = 0.45 * MM     # current: axial keying grooves (vertical in print) in the pocket and the socket
HINGE_HOLDER_R = 7.00 * MM      # current: 7a holder arc radius (was HINGE_R 6.60); the lid's nearest point is 7.18 mm from the axis
HINGE_END_R = 7.00 * MM         # current: 7b end-block arc radius around the cartridge pocket / journal (centre spine keeps HINGE_R)
HINGE_END_FRONT_Y = 65.35 * MM  # current: 7b end-block front flat (was 65.65) -> >= 3.0 mm wall in front of the potted pocket
# current tenon: each 7a holder drops a 4.5 mm deep, full-length (9.2 x 6.8 mm) tenon into a mortise in the (deeper) tub saddle.
# It replaces the current key rib: the holder can neither swivel nor rock, seats by a straight vertical drop, AND counterbores the
# screw seat 2.0 mm down into the tenon (2.50 mm solid clamp web) so standard M2.5 x 6 (3.35 mm bite) AND M2.5 x 8 (5.35 mm bite)
# screws from the standard M2/M2.5 kit fit directly without needing special M2.5 x 12 screws!
HINGE_TENON_Y = (63.00 * MM, 69.80 * MM)
HINGE_TENON_H = 4.50 * MM
HINGE_TENON_CLR = 0.15 * MM
HINGE_SADDLE_X = {"L": (-44.50 * MM, -31.60 * MM), "R": (+31.60 * MM, +44.50 * MM)}
HINGE_SADDLE_Y0 = 60.30 * MM    # saddle front face (0.5 mm North of the base FFC converter, Y <= 59.80)
HINGE_BOT_SCREW_XY = {"L": (-39.00 * MM, +66.60 * MM), "R": (+39.00 * MM, +66.60 * MM)}
HINGE_TOP_SCREW_SEAT_DZ = -2.00 * MM  # screw head seats at TUB_H - 2.00 mm -> 2.65 mm clamp stack -> M2.5x6 (3.35 mm) or M2.5x8 (5.35 mm) into 5.85 mm saddle bore!
# current hard open stop: a heel on each 7a holder meets the lid's hinge-side edge at 172 deg, so a push past "open" goes
# lid -> heel -> holder -> 2 screws + tenon -> tub, never through the click cartridge or its key block.
HINGE_STOP_DEG = 172.0
HINGE_STOP_BAND = (3.50, 9.00)        # mm, contact band along the lid edge (lid-frame height above the axis)
HINGE_KEY_CLOCK_DEG = 90.0      # deg, key-block flat normal vs pocket flat normal (both 90° and 0° right knuckles exported!)
HINGE_COUPON_XY = (+205.0 * MM, 0.0 * MM)   # where `0_Hinge_Fit_Coupon` sits in the assembled scene (far from the device)
# Derived / secondary hinge parameters (axis, knuckle and barrel envelopes are unchanged ):
HINGE_CART_LEN = 11.00 * MM     # cartridge body inboard end -> key block (+washer) outboard face, screw head excluded (seller ≈ 11)
HINGE_END_FLOAT = 0.08 * MM     # axial stack clearance between the 7b integral stopper shelf and the key-socket floor (0.05-0.10, no preload)
HINGE_KEY_DEPTH = HG.KEY_DEPTH * MM                       # 1.70 mm key-block socket depth
HINGE_KEY_FLOOR_X = +33.00 * MM + HINGE_KEY_DEPTH         # +34.70 mm socket floor in 7a_Right
HINGE_KEY_MOUTH_RELIEF = 0.18 * MM                        # current/current: tightened mouth relief (0.18 mm -> 1.52 mm full-strength double-D flat grip!)
HINGE_KEY_MOUTH_R = 3.45 * MM   # current: was 3.25 (clears the cartridge body end, r <= 3.1, inside the wider 7.62 socket without slivers)
# current: anti-spin key between each `7a` hinge holder and its tub saddle. A raised rib on the saddle (runs along X, behind the
# screw) drops into a matching groove in the holder underside: the holder can no longer swivel about its single screw, yet it
# still seats by a straight vertical drop (so lid + barrel + both holders go on as one unit, then the 2 screws) and stays free
# to slide along X so the hinge end-float is still set by the barrel, not by the key.
HINGE_SADDLE_KEY_Y = (68.50 * MM, 70.10 * MM)   # (RETIRED in current: replaced by HINGE_TENON_*) 1.60 mm wide rib, 1.05 mm behind the screw hole edge, 1.00 mm rear holder wall
HINGE_SADDLE_KEY_H = 1.80 * MM                   # rib height above the saddle (holder groove is 2.00 mm deep)
HINGE_SADDLE_KEY_CLR = 0.10 * MM                 # per-side groove clearance in Y
HINGE_SADDLE_KEY_X = {"L": (-42.00 * MM, -36.50 * MM), "R": (+33.20 * MM, +42.00 * MM)}   # L stops short of the left wire slot (X >= -36.0)
SW12_POCKET_HALF = 6.20 * MM                     # 12.40 mm switch pockets: fit 12.0 +0.2 mm bodies with 0.10 mm/side to spare
INMP441_CUP_R = 7.40 * MM                        # Ø14.80 mic cup: fits Ø14.0..14.6 boards; the boss intrusions are trimmed back to it
HINGE_POCKET_CLOCK_DEG = 90.0 - HG.POCKET_FLAT_TO_SKIN_DEG  # 70°: pocket flat normal in the (Y, Z) plane, lid closed (20° off the lid-skin normal, into the lid)
HINGE_KEY_SOCKET_DEG = HINGE_POCKET_CLOCK_DEG + HINGE_KEY_CLOCK_DEG   # key flats in the base frame ((Y, Z) is CCW seen from the +X key end)
HINGE_STOP_X = HINGE_KEY_FLOOR_X - HINGE_CART_LEN - HINGE_END_FLOAT   # +23.62 mm: integral stop shelf in 7b = cartridge inboard stop
HINGE_LEFT_SLEEVE = True        # left pivot runs in the kit's split hinge sleeve (False -> journal runs in a printed bore)
HINGE_SLEEVE_BORE_D = 6.475     # mm, light press for the Ø≈6.5 sleeve (OD -0.025)
HINGE_JOURNAL_D = 5.72          # mm, 7b left journal (sleeve ID ≈5.95 -> 0.23 diametral running clearance)
HINGE_JOURNAL_CLR = 0.14        # mm radial, printed-bore option only
HINGE_L_BORE_FLOOR_X = -37.50 * MM   # 7a_Left bore depth 4.50 (sleeve 4.40 + 0.10)
HINGE_JOURNAL_TIP_X = -36.90 * MM    # 7b journal tip (0.60 mm short of the bore floor; 3.80 mm inside the sleeve)

# --- REAR CAMERA RING + BLIND CAMERA BOSSES (the ring is fitted from inside before the camera; no screw holes outside) ---
# Pi Camera Module 3 (Raspberry Pi mechanical drawing): lens housing 10.8 x 10.8 mm square, sharp corners (half-diagonal 7.64), 3.875 tall
# over the PCB (incl. a ~0.3 mm sensor flex/stiffener whose 8.9 mm tail runs 3.3 mm past the housing edge), lens Ø5.75 to 6.98.
CAM_VCM_HALF = 5.40 * MM
CAM_VCM_H = 3.875 * MM
CAM_FLEX_T = 0.30 * MM          # sensor flex + stiffener under the housing (model; drawing shows a thin plate)
CAM_RING_VCM_CLR = 0.25 * MM    # ring square bore -> lens-housing flats (corners sit in 1.4 mm wide relief slots, >= 0.70 mm)
CAM_RING_BORE_CLR = 0.18 * MM   # ring OD -> lid aperture bore (r 8.55) and aperture lip (r 8.05)
CAM_RING_PCB_GAP = 0.60 * MM    # ring bottom -> camera PCB top (Z float; clears the 0.3 mm sensor flex by 0.30)
CAM_BOSS_SKIN = 2.02 * MM       # >= 2.02 mm solid cosmetic rear lid skin over blind camera bosses (zero screw show-through!)
CAM_COUPON_XY = (+205.0 * MM, -60.0 * MM)  # `0_Camera_Fit_Coupon` parking spot in the assembled scene

# --- SELF-ALIGNING PERIMETER REGISTRATION TONGUE + PLA CANTILEVER SNAP-FIT CONSTANTS ---
SEAM_CHAMFER = 0.22 * MM                         # <= 0.30 mm 45-deg micro seam bevel on flush outer shells (zero shadow-step!)
SNAP_TONGUE_DROP = 1.35 * MM                     # 1.35 mm perimeter tongue engagement depth inside tub / lid wall (1.2-1.5 mm spec)
SNAP_TONGUE_CLR = 0.18 * MM                      # 0.18 mm per-side lateral clearance to WALL = 2.20 mm inner face (0.15-0.20 mm spec)
SNAP_TONGUE_OUT_INSET = WALL + SNAP_TONGUE_CLR   # 2.38 mm inset from outer skin (±50.62 mm X, -69.62 mm Y)
SNAP_TONGUE_T = 1.00 * MM                        # 1.00 mm radial tongue thickness (inner face at 3.38 mm inset)
SNAP_TONGUE_IN_INSET = SNAP_TONGUE_OUT_INSET + SNAP_TONGUE_T  # 3.38 mm inset
SNAP_TONGUE_LEAD = 0.40 * MM                     # 0.40 mm x 45-deg self-centering lead-in chamfer on tongue tip
SNAP_LATCH_W = 7.00 * MM                         # 7.00 mm PLA cantilever latch width (8.00 mm pocket width, 8.20 mm tongue window)
SNAP_LATCH_T = 1.28 * MM                         # 1.28 mm PLA cantilever beam thickness (3 perimeters; 1.2-1.6 mm spec)
SNAP_UNDERCUT = 0.55 * MM                        # 0.55 mm true hook undercut into 2.20 mm wall (0.73 mm tooth from 2.38 mm beam face)
SNAP_HOOK_APEX_INSET = WALL - SNAP_UNDERCUT      # 1.65 mm inset from outer skin at hook apex
SNAP_POCKET_BACK_INSET = 1.52 * MM               # 1.52 mm unbroken outer wall behind blind catch pocket (>= 1.22 mm sealed wall + 0.13 mm apex air!)
SNAP_BASE_BEAM_L = 9.00 * MM                     # 9.00 mm free cantilever beam length on Base Deck (Z_root 25.00 -> Z_apex 16.00 mm; strain 1.30% <= 2.0%)
SNAP_LID_BEAM_L = 8.40 * MM                      # 8.40 mm free cantilever beam length on Lid Bezel (Z_root 36.10 -> Z_apex 44.50 mm; strain 1.50% <= 2.0%)
BASE_SNAP_SPECS = (
    ("WS", "W", -35.00 * MM),                    # West-South long side (Y = -38.5..-31.5 mm)
    ("WN", "W", +46.50 * MM),                    # West-North long side (Y = +43.0..+50.0 mm)
    ("ES", "E", -35.00 * MM),                    # East-South long side (Y = -38.5..-31.5 mm)
    ("EN", "E", +49.50 * MM),                    # East-North long side (Y = +46.0..+53.0 mm, north of FIT Plus Y<=42.4)
    ("SW", "S", -27.00 * MM),                    # Front-Left (-Y) edge (X = -30.5..-23.5 mm)
    ("SE", "S", +29.00 * MM),                    # Front-Right (-Y) edge (X = +25.5..+32.5 mm)
)
LID_SNAP_SPECS = (
    ("WS", "W", -29.50 * MM),                    # Lid West-South (Y = -33.0..-26.0 mm)
    ("WN", "W", +29.50 * MM),                    # Lid West-North (Y = +26.0..+33.0 mm)
    ("ES", "E", -29.50 * MM),                    # Lid East-South (Y = -33.0..-26.0 mm, between MicClips & below Z=46.4)
    ("EN", "E", +29.50 * MM),                    # Lid East-North (Y = +26.0..+33.0 mm, east of LidConv X<=47.4)
)
HERO_COLORWAY = "terracotta_creme"   # Terracotta shells, Creme faces, Espresso hinge, Charcoal D-pad

# =============================================================================
# 2. COLORWAY PALETTES
# =============================================================================
def srgb_to_lin(c):
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def hex_lin(hex_str):
    h = hex_str.lstrip("#")
    r, g, b = (int(h[i:i + 2], 16) / 255.0 for i in (0, 2, 4))
    return (srgb_to_lin(r), srgb_to_lin(g), srgb_to_lin(b))


COLORWAYS = {
    "terracotta_creme": {
        "label": "Terracotta & Creme: Terracotta shells + pill (#BA5B3C), Creme deck/bezel (#F2ECE0), Espresso hinge (#3B2A22), Charcoal D-pad (#2B2D31), black/yellow/blue/red switch caps",
        "tub":        (hex_lin("#BA5B3C"), 0.48, 0.00),
        "deck":       (hex_lin("#F2ECE0"), 0.44, 0.00),
        "lid_back":   (hex_lin("#BA5B3C"), 0.48, 0.00),
        "bezel":      (hex_lin("#F2ECE0"), 0.44, 0.00),
        "hinge":      (hex_lin("#3B2A22"), 0.40, 0.04),
        "dpad":       (hex_lin("#2B2D31"), 0.44, 0.00),
        "pill":       (hex_lin("#BA5B3C"), 0.42, 0.00),
        "btn_east":      (hex_lin("#DC2626"), 0.34, 0.00),  # East  (SCAN):   Red
        "btn_north":      (hex_lin("#EAB308"), 0.34, 0.00),  # North (ASK):    Yellow
        "btn_west":      (hex_lin("#1E2024"), 0.36, 0.00),  # West  (LISTEN): Black
        "btn_south":      (hex_lin("#2563EB"), 0.34, 0.00),  # South (BACK):   Blue
        "cam_ring":   (hex_lin("#BA5B3C"), 0.42, 0.04),
        "indicator":  (hex_lin("#FFD166"), (1.0, 0.76, 0.28)),
    },
    "whiteface_terracotta": {
        "label": "Crisp White Face (#F7F6F1) + Sunbaked Terracotta Shell (#BA5B3C) + Espresso Brown Hinge & D-Pad + Red/Yellow/Blue/Black Buttons",
        "tub":        (hex_lin("#BA5B3C"), 0.48, 0.00),
        "deck":       (hex_lin("#F7F6F1"), 0.42, 0.00),
        "lid_back":   (hex_lin("#BA5B3C"), 0.48, 0.00),
        "bezel":      (hex_lin("#F7F6F1"), 0.42, 0.00),
        "hinge":      (hex_lin("#533528"), 0.40, 0.04),
        "dpad":       (hex_lin("#533528"), 0.42, 0.00),
        "pill":       (hex_lin("#533528"), 0.40, 0.00),
        "btn_east":      (hex_lin("#DC2626"), 0.34, 0.00),  # East  (SCAN):   Red
        "btn_north":      (hex_lin("#EAB308"), 0.34, 0.00),  # North (ASK):    Yellow
        "btn_west":      (hex_lin("#1E2024"), 0.36, 0.00),  # West  (LISTEN): Black
        "btn_south":      (hex_lin("#2563EB"), 0.34, 0.00),  # South (BACK):   Blue
        "cam_ring":   (hex_lin("#533528"), 0.38, 0.08),
        "indicator":  (hex_lin("#FFD166"), (1.0, 0.76, 0.28)),
    },
    "cremeface_terracotta": {
        "label": "Soft Warm Creme Face (#F2ECE0) + Sunbaked Terracotta Shell (#BA5B3C) + Espresso Brown Hinge & D-Pad + Red/Yellow/Blue/Black Buttons",
        "tub":        (hex_lin("#BA5B3C"), 0.48, 0.00),
        "deck":       (hex_lin("#F2ECE0"), 0.44, 0.00),
        "lid_back":   (hex_lin("#BA5B3C"), 0.48, 0.00),
        "bezel":      (hex_lin("#F2ECE0"), 0.44, 0.00),
        "hinge":      (hex_lin("#533528"), 0.40, 0.04),
        "dpad":       (hex_lin("#533528"), 0.42, 0.00),
        "pill":       (hex_lin("#BA5B3C"), 0.42, 0.00),
        "btn_east":      (hex_lin("#DC2626"), 0.34, 0.00),
        "btn_north":      (hex_lin("#EAB308"), 0.34, 0.00),
        "btn_west":      (hex_lin("#1E2024"), 0.36, 0.00),
        "btn_south":      (hex_lin("#2563EB"), 0.34, 0.00),
        "cam_ring":   (hex_lin("#533528"), 0.38, 0.08),
        "indicator":  (hex_lin("#FFD166"), (1.0, 0.76, 0.28)),
    },
    "whiteface_espresso": {
        "label": "Crisp White Face (#F7F6F1) + Espresso Brown Shell (#533528) + Terracotta Hinge + Red/Yellow/Blue/Black Buttons",
        "tub":        (hex_lin("#533528"), 0.44, 0.00),
        "deck":       (hex_lin("#F7F6F1"), 0.42, 0.00),
        "lid_back":   (hex_lin("#533528"), 0.44, 0.00),
        "bezel":      (hex_lin("#F7F6F1"), 0.42, 0.00),
        "hinge":      (hex_lin("#BA5B3C"), 0.42, 0.05),
        "dpad":       (hex_lin("#533528"), 0.42, 0.00),
        "pill":       (hex_lin("#BA5B3C"), 0.42, 0.00),
        "btn_east":      (hex_lin("#DC2626"), 0.34, 0.00),
        "btn_north":      (hex_lin("#EAB308"), 0.34, 0.00),
        "btn_west":      (hex_lin("#1E2024"), 0.36, 0.00),
        "btn_south":      (hex_lin("#2563EB"), 0.34, 0.00),
        "cam_ring":   (hex_lin("#BA5B3C"), 0.42, 0.08),
        "indicator":  (hex_lin("#FFD166"), (1.0, 0.76, 0.28)),
    },
    "warm_tan": {
        "label": "Warm Tan: Tan + Espresso + Colorful 4-Button Cluster",
        "tub":        (hex_lin("#E5D5BE"), 0.44, 0.00),
        "deck":       (hex_lin("#E5D5BE"), 0.44, 0.00),
        "lid_back":   (hex_lin("#E5D5BE"), 0.44, 0.00),
        "bezel":      (hex_lin("#533528"), 0.44, 0.00),
        "hinge":      (hex_lin("#533528"), 0.40, 0.05),
        "dpad":       (hex_lin("#533528"), 0.42, 0.00),
        "pill":       (hex_lin("#533528"), 0.40, 0.00),
        "btn_east":      (hex_lin("#D94E34"), 0.36, 0.00),  # East  (SCAN):   Coral Red
        "btn_north":      (hex_lin("#E8B030"), 0.36, 0.00),  # North (ASK):    Mustard Gold
        "btn_west":      (hex_lin("#3D7A5A"), 0.36, 0.00),  # West  (LISTEN): Botanical Green
        "btn_south":      (hex_lin("#2E6BB0"), 0.36, 0.00),  # South (BACK):   Cerulean Blue
        "cam_ring":   (hex_lin("#533528"), 0.38, 0.10),
        "indicator":  (hex_lin("#FFB347"), (1.0, 0.62, 0.18)),
    },
    "terracotta_tub_creme_lid": {
        "label": "Sunbaked Terracotta Tub + Soft Warm Creme Lid + Colorful Buttons",
        "tub":        (hex_lin("#BA5B3C"), 0.50, 0.00),
        "deck":       (hex_lin("#F2ECE0"), 0.44, 0.00),
        "lid_back":   (hex_lin("#F2ECE0"), 0.44, 0.00),
        "bezel":      (hex_lin("#BA5B3C"), 0.48, 0.00),
        "hinge":      (hex_lin("#BA5B3C"), 0.42, 0.05),
        "dpad":       (hex_lin("#533528"), 0.44, 0.00),
        "pill":       (hex_lin("#BA5B3C"), 0.42, 0.00),
        "btn_east":      (hex_lin("#D94E34"), 0.36, 0.00),
        "btn_north":      (hex_lin("#E8B030"), 0.36, 0.00),
        "btn_west":      (hex_lin("#3D7A5A"), 0.36, 0.00),
        "btn_south":      (hex_lin("#2E6BB0"), 0.36, 0.00),
        "cam_ring":   (hex_lin("#BA5B3C"), 0.42, 0.10),
        "indicator":  (hex_lin("#FFD166"), (1.0, 0.76, 0.28)),
    },
    "creme_terracotta": {
        "label": "Soft Warm Creme Body + Terracotta Hinge & Bezel + Colorful Buttons",
        "tub":        (hex_lin("#F2ECE0"), 0.44, 0.00),
        "deck":       (hex_lin("#F2ECE0"), 0.44, 0.00),
        "lid_back":   (hex_lin("#F2ECE0"), 0.44, 0.00),
        "bezel":      (hex_lin("#BA5B3C"), 0.48, 0.00),
        "hinge":      (hex_lin("#BA5B3C"), 0.42, 0.05),
        "dpad":       (hex_lin("#BA5B3C"), 0.46, 0.00),
        "pill":       (hex_lin("#533528"), 0.42, 0.00),
        "btn_east":      (hex_lin("#D94E34"), 0.36, 0.00),
        "btn_north":      (hex_lin("#E8B030"), 0.36, 0.00),
        "btn_west":      (hex_lin("#3D7A5A"), 0.36, 0.00),
        "btn_south":      (hex_lin("#2E6BB0"), 0.36, 0.00),
        "cam_ring":   (hex_lin("#BA5B3C"), 0.42, 0.10),
        "indicator":  (hex_lin("#FFD166"), (1.0, 0.76, 0.28)),
    },
    "espresso_terracotta": {
        "label": "Espresso & Terracotta: Espresso + Terracotta Hinge + Warm Creme Deck",
        "tub":        (hex_lin("#533528"), 0.44, 0.00),
        "deck":       (hex_lin("#F2ECE0"), 0.44, 0.00),
        "lid_back":   (hex_lin("#E5D5BE"), 0.44, 0.00),
        "bezel":      (hex_lin("#533528"), 0.44, 0.00),
        "hinge":      (hex_lin("#BA5B3C"), 0.42, 0.05),
        "dpad":       (hex_lin("#533528"), 0.44, 0.00),
        "pill":       (hex_lin("#BA5B3C"), 0.42, 0.00),
        "btn_east":      (hex_lin("#D94E34"), 0.36, 0.00),
        "btn_north":      (hex_lin("#E8B030"), 0.36, 0.00),
        "btn_west":      (hex_lin("#3D7A5A"), 0.36, 0.00),
        "btn_south":      (hex_lin("#2E6BB0"), 0.36, 0.00),
        "cam_ring":   (hex_lin("#BA5B3C"), 0.42, 0.10),
        "indicator":  (hex_lin("#FFD166"), (1.0, 0.76, 0.28)),
    },
    "field_putty": {
        "label": "A · Field Putty + Intl Orange Hinge",
        "tub":        (hex_lin("#E6DFD1"), 0.44, 0.00),
        "deck":       (hex_lin("#D8D0C0"), 0.46, 0.00),
        "lid_back":   (hex_lin("#E6DFD1"), 0.44, 0.00),
        "bezel":      (hex_lin("#26282B"), 0.40, 0.00),
        "hinge":      (hex_lin("#FF4F00"), 0.36, 0.05),
        "dpad":       (hex_lin("#2A2D32"), 0.42, 0.00),
        "pill":       (hex_lin("#FF4F00"), 0.38, 0.00),
        "btn_south":      (hex_lin("#1D5FD6"), 0.36, 0.00),
        "btn_east":      (hex_lin("#D94E34"), 0.36, 0.00),
        "btn_north":      (hex_lin("#F2B705"), 0.36, 0.00),
        "btn_west":      (hex_lin("#3D7A5A"), 0.36, 0.00),
        "cam_ring":   (hex_lin("#FF4F00"), 0.32, 0.20),
        "indicator":  (hex_lin("#FFB347"), (1.0, 0.55, 0.12)),
    },
    "slate_silver": {
        "label": "B · Slate & Silver + Signal Yellow Hinge",
        "tub":        (hex_lin("#252930"), 0.45, 0.05),
        "deck":       (hex_lin("#B9C0C8"), 0.30, 0.65),
        "lid_back":   (hex_lin("#252930"), 0.45, 0.05),
        "bezel":      (hex_lin("#1A1D22"), 0.38, 0.10),
        "hinge":      (hex_lin("#F5A623"), 0.35, 0.10),
        "dpad":       (hex_lin("#20242A"), 0.40, 0.05),
        "pill":       (hex_lin("#3EC1D3"), 0.35, 0.05),
        "btn_south":      (hex_lin("#3A7CA5"), 0.36, 0.05),
        "btn_east":      (hex_lin("#E85D44"), 0.36, 0.05),
        "btn_north":      (hex_lin("#F5A623"), 0.36, 0.05),
        "btn_west":      (hex_lin("#4EA878"), 0.36, 0.05),
        "cam_ring":   (hex_lin("#B9C0C8"), 0.25, 0.80),
        "indicator":  (hex_lin("#56E39F"), (0.20, 0.95, 0.65)),
    },
    "sage_sand": {
        "label": "D · Sage & Sand + Copper Hinge",
        "tub":        (hex_lin("#7C8B74"), 0.44, 0.00),
        "deck":       (hex_lin("#E4DCC8"), 0.44, 0.00),
        "lid_back":   (hex_lin("#7C8B74"), 0.44, 0.00),
        "bezel":      (hex_lin("#24272B"), 0.40, 0.00),
        "hinge":      (hex_lin("#C2703D"), 0.34, 0.35),
        "dpad":       (hex_lin("#2A2D30"), 0.42, 0.00),
        "pill":       (hex_lin("#C2703D"), 0.38, 0.10),
        "btn_south":      (hex_lin("#3B4F6B"), 0.36, 0.00),
        "btn_east":      (hex_lin("#D94E34"), 0.36, 0.00),
        "btn_north":      (hex_lin("#E8B04A"), 0.36, 0.00),
        "btn_west":      (hex_lin("#46755B"), 0.36, 0.00),
        "cam_ring":   (hex_lin("#C2703D"), 0.32, 0.30),
        "indicator":  (hex_lin("#9FE2BF"), (0.62, 0.89, 0.75)),
    },
}


# =============================================================================
# 3. WATERTIGHT MANIFOLD CAD PRIMITIVES & SUPPORTLESS PEBBLE HELPERS
# =============================================================================
def get_or_create_collection(name, parent_col=None):
    if name in bpy.data.collections:
        return bpy.data.collections[name]
    col = bpy.data.collections.new(name)
    if parent_col is None:
        bpy.context.scene.collection.children.link(col)
    else:
        parent_col.children.link(col)
    return col


def move_to_collection(obj, col):
    for c in list(obj.users_collection):
        c.objects.unlink(obj)
    col.objects.link(obj)


def apply_boolean(target_obj, cutter_obj, operation='DIFFERENCE'):
    mod = target_obj.modifiers.new(name=f"Bool_{cutter_obj.name[:24]}", type='BOOLEAN')
    mod.operation = operation
    mod.object = cutter_obj
    enum_ids = [e.identifier for e in mod.bl_rna.properties['solver'].enum_items]
    mod.solver = 'MANIFOLD' if 'MANIFOLD' in enum_ids else 'EXACT'
    bpy.context.view_layer.objects.active = target_obj
    bpy.ops.object.modifier_apply(modifier=mod.name)
    mesh_data = cutter_obj.data
    bpy.data.objects.remove(cutter_obj, do_unlink=True)
    if mesh_data and mesh_data.users == 0:
        bpy.data.meshes.remove(mesh_data)


def clean_manifold_mesh(obj, collapse_deg_tris=True):
    bm = bmesh.new()
    bm.from_mesh(obj.data)
    bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=1e-6)
    bmesh.ops.dissolve_degenerate(bm, dist=1e-6, edges=bm.edges)
    wires = [e for e in bm.edges if e.is_wire]
    if wires:
        bmesh.ops.delete(bm, geom=wires, context='EDGES')
    loose_v = [v for v in bm.verts if not v.link_faces]
    if loose_v:
        bmesh.ops.delete(bm, geom=loose_v, context='VERTS')
    bmesh.ops.triangulate(bm, faces=bm.faces, quad_method='BEAUTY', ngon_method='BEAUTY')
    if collapse_deg_tris:
        for _ in range(2):
            deg_edges = set()
            for f in bm.faces:
                if f.calc_area() < 1e-12:
                    shortest = min(f.edges, key=lambda e: e.calc_length())
                    if shortest.calc_length() < 2e-6:
                        deg_edges.add(shortest)
            if deg_edges:
                bmesh.ops.collapse(bm, edges=list(deg_edges))
            bmesh.ops.dissolve_degenerate(bm, dist=5e-7, edges=bm.edges)
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    bm.to_mesh(obj.data)
    bm.free()
    obj.data.update()


def apply_exact_boolean(target_obj, cutter_obj, operation='DIFFERENCE'):
    mod = target_obj.modifiers.new(name=f"BoolEx_{cutter_obj.name[:22]}", type='BOOLEAN')
    mod.operation = operation
    mod.object = cutter_obj
    mod.solver = 'EXACT'
    bpy.context.view_layer.objects.active = target_obj
    bpy.ops.object.modifier_apply(modifier=mod.name)
    mesh_data = cutter_obj.data
    bpy.data.objects.remove(cutter_obj, do_unlink=True)
    if mesh_data and mesh_data.users == 0:
        bpy.data.meshes.remove(mesh_data)


def supportless_pebble_fillet_z_insets(
    z0, z1, h_bot=0.0, h_top=0.0, base_inset=0.0, max_deg=41.5, exp_k=0.60, segs=10
):
    """
    Generates a continuous, G1-tangent, multi-segment pebble curve `(z, inset)` whose wall angle
    NEVER exceeds `max_deg` (41.5 deg < 55 deg everywhere from `u = 0` to `u = 1`!):
      - `ins(u) = total_ins * (1 - u)^(1 + exp_k)` -> max derivative `|d(ins)/dz| = tan(max_deg)` at `u = 0`,
        smoothly decaying to `0` (vertical wall tangent) at `u = 1`!
      - Zero sharp chamfers AND zero >55-deg slicer overhangs anywhere!
    """
    tan_max = math.tan(math.radians(max_deg))
    pts = []
    if h_bot > 1e-6:
        total_ins_bot = h_bot * tan_max / (exp_k + 1.0)
        for i in range(segs + 1):
            u = i / segs
            z = z0 + h_bot * u
            ins = base_inset + total_ins_bot * ((1.0 - u) ** (exp_k + 1.0))
            pts.append((z, ins))
    else:
        pts.append((z0, base_inset))

    if h_top > 1e-6:
        total_ins_top = h_top * tan_max / (exp_k + 1.0)
        z_start = z1 - h_top
        if z_start > pts[-1][0] + 1e-6:
            pts.append((z_start, base_inset))
        for i in range(1, segs + 1):
            u = i / segs
            z = z_start + h_top * u
            ins = base_inset + total_ins_top * (u ** (exp_k + 1.0))
            if z > pts[-1][0] + 1e-6:
                pts.append((z, ins))
    else:
        if z1 > pts[-1][0] + 1e-6:
            pts.append((z1, base_inset))
    return pts


def add_rounded_rect_loft_z(name, x0, x1, y0, y1, r_corner, z_insets, segs_corner=16, mat=None, col=None, shade_smooth=True):
    def loop_pts(z, ins):
        # Move ALL 4 sides AND corners inward uniformly by `ins` (`rc = max(0.8mm, r_corner - ins)` around `(x1 - r_corner, y1 - r_corner)`!):
        # Wait: at `theta = 45 deg` on a corner centered at `(x1 - r_corner, y1 - r_corner)` with radius `r_corner - ins`,
        # the radial inward step `d(rc)` equals `d(ins)` (`1.0x`, NOT `sqrt(2)x`!), PROVIDED `r_corner - ins > 0`!
        # Let's double check why `1_Bottom_Tub_Shell` had a patch at `z_min = 0.0`!
        rc = max(0.8 * MM, r_corner - ins)
        corners = [
            (x1 - r_corner, y1 - r_corner, 0.0),
            (x0 + r_corner, y1 - r_corner, math.pi * 0.5),
            (x0 + r_corner, y0 + r_corner, math.pi),
            (x1 - r_corner, y0 + r_corner, math.pi * 1.5),
        ]
        pts = []
        for ccx, ccy, a0 in corners:
            for s in range(segs_corner):
                ang = a0 + (math.pi * 0.5) * (s / segs_corner)
                pts.append((ccx + rc * math.cos(ang), ccy + rc * math.sin(ang), z))
        return pts

    bm = bmesh.new()
    rings = [[bm.verts.new(p) for p in loop_pts(z, ins)] for (z, ins) in z_insets]
    n = len(rings[0])
    bm.faces.new(list(reversed(rings[0])))
    bm.faces.new(rings[-1])
    for li in range(len(rings) - 1):
        r_lo, r_hi = rings[li], rings[li + 1]
        for i in range(n):
            j = (i + 1) % n
            bm.faces.new([r_lo[i], r_lo[j], r_hi[j], r_hi[i]])
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    mesh = bpy.data.meshes.new(name)
    bm.to_mesh(mesh)
    bm.free()
    obj = bpy.data.objects.new(name, mesh)
    bpy.context.scene.collection.objects.link(obj)
    if shade_smooth:
        for poly in obj.data.polygons:
            if abs(poly.normal.z) < 0.96:
                poly.use_smooth = True
    if mat:
        obj.data.materials.append(mat)
    if col:
        move_to_collection(obj, col)
    return obj


def add_box(name, x0, x1, y0, y1, z0, z1, mat=None, col=None, bevel=0.0, bevel_xy_only=False, segs=5):
    cx, cy, cz = (x0 + x1) * 0.5, (y0 + y1) * 0.5, (z0 + z1) * 0.5
    sx, sy, sz = (x1 - x0), (y1 - y0), (z1 - z0)
    bpy.ops.mesh.primitive_cube_add(size=1.0, location=(cx, cy, cz))
    obj = bpy.context.active_object
    obj.name = name
    obj.scale = (sx, sy, sz)
    bpy.ops.object.transform_apply(scale=True)
    if bevel > 0:
        bm = bmesh.new()
        bm.from_mesh(obj.data)
        edges = [e for e in bm.edges if (not bevel_xy_only or abs(e.verts[0].co.z - e.verts[1].co.z) > sz * 0.4)]
        bmesh.ops.bevel(bm, geom=edges, offset=bevel, segments=segs, profile=0.5, affect='EDGES')
        bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=1e-6)
        bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
        bm.to_mesh(obj.data)
        bm.free()
    if mat:
        obj.data.materials.clear()
        obj.data.materials.append(mat)
    if col:
        move_to_collection(obj, col)
    return obj


def add_frustum_z(name, cx, cy, w0, d0, w1, d1, z0, z1, r_xy=1.2 * MM, segs_corner=6, mat=None, col=None):
    """Rounded-corner XY rectangular frustum lofted from (w0, d0) at z0 to (w1, d1) at z1."""
    def rloop(w, d, z):
        rc = min(r_xy, min(w, d) * 0.42)
        hx, hy = w * 0.5 - rc, d * 0.5 - rc
        corners = [(cx + hx, cy + hy, 0.0), (cx - hx, cy + hy, math.pi * 0.5), (cx - hx, cy - hy, math.pi), (cx + hx, cy - hy, math.pi * 1.5)]
        pts = []
        for ccx, ccy, a0 in corners:
            for s in range(segs_corner):
                ang = a0 + (math.pi * 0.5) * (s / segs_corner)
                pts.append((ccx + rc * math.cos(ang), ccy + rc * math.sin(ang), z))
        return pts

    bm = bmesh.new()
    r0 = [bm.verts.new(p) for p in rloop(w0, d0, z0)]
    r1 = [bm.verts.new(p) for p in rloop(w1, d1, z1)]
    n = len(r0)
    bm.faces.new(list(reversed(r0)))
    bm.faces.new(r1)
    for i in range(n):
        j = (i + 1) % n
        bm.faces.new([r0[i], r0[j], r1[j], r1[i]])
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    mesh = bpy.data.meshes.new(name)
    bm.to_mesh(mesh)
    bm.free()
    obj = bpy.data.objects.new(name, mesh)
    bpy.context.scene.collection.objects.link(obj)
    if mat:
        obj.data.materials.append(mat)
    if col:
        move_to_collection(obj, col)
    return obj


def add_cyl(name, cx, cy, z0, z1, r, mat=None, col=None, vertices=44):
    cz = (z0 + z1) * 0.5
    h = abs(z1 - z0)
    bpy.ops.mesh.primitive_cylinder_add(vertices=vertices, radius=r, depth=h, location=(cx, cy, cz))
    obj = bpy.context.active_object
    obj.name = name
    if mat:
        obj.data.materials.clear()
        obj.data.materials.append(mat)
    if col:
        move_to_collection(obj, col)
    return obj


def add_cone_z(name, cx, cy, z0, z1, r0, r1, mat=None, col=None, vertices=40):
    cz = (z0 + z1) * 0.5
    h = abs(z1 - z0)
    bpy.ops.mesh.primitive_cone_add(vertices=vertices, radius1=r0, radius2=r1, depth=h, location=(cx, cy, cz))
    obj = bpy.context.active_object
    obj.name = name
    if mat:
        obj.data.materials.clear()
        obj.data.materials.append(mat)
    if col:
        move_to_collection(obj, col)
    return obj


def add_x_revolved(name, cy, cz, x_radii, segs=56, mat=None, col=None):
    """Single-piece watertight solid revolved around an X-parallel axis `(cy, cz)` (`x_radii = [(x, r), ...]`, sorted ascending in `x`)."""
    xr_sorted = sorted(x_radii, key=lambda p: p[0])
    bm = bmesh.new()
    rings = []
    for x, r in xr_sorted:
        ring = [
            bm.verts.new((x, cy + r * math.cos(2.0 * math.pi * i / segs), cz + r * math.sin(2.0 * math.pi * i / segs)))
            for i in range(segs)
        ]
        rings.append(ring)
    bm.faces.new(list(reversed(rings[0])))
    bm.faces.new(rings[-1])
    for li in range(len(rings) - 1):
        r_lo, r_hi = rings[li], rings[li + 1]
        for i in range(segs):
            j = (i + 1) % segs
            bm.faces.new([r_lo[i], r_lo[j], r_hi[j], r_hi[i]])
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    mesh = bpy.data.meshes.new(name)
    bm.to_mesh(mesh)
    bm.free()
    obj = bpy.data.objects.new(name, mesh)
    bpy.context.scene.collection.objects.link(obj)
    if mat:
        obj.data.materials.append(mat)
    if col:
        move_to_collection(obj, col)
    return obj


def add_x_cyl(name, x0, x1, cy, cz, r, mat=None, col=None, vertices=56):
    return add_x_revolved(name, cy, cz, [(x0, r), (x1, r)], segs=vertices, mat=mat, col=col)


def add_y_stadium_frustum_cutter(name, cx, cz, w0, h0, w1, h1, y0, y1, segs=24):
    """Supportless stadium port/overmold frustum lofted from `(w0, h0)` at `y0` to `(w1, h1)` at `y1`."""
    def sloop(w, h, y):
        r = h * 0.5
        hx = max(0.0, (w - h) * 0.5)
        pts = []
        for i in range(segs):
            ang = -math.pi * 0.5 + math.pi * (i / segs)
            pts.append((cx + hx + r * math.cos(ang), y, cz + r * math.sin(ang)))
        for i in range(segs):
            ang = math.pi * 0.5 + math.pi * (i / segs)
            pts.append((cx - hx + r * math.cos(ang), y, cz + r * math.sin(ang)))
        return pts

    bm = bmesh.new()
    vf = [bm.verts.new(p) for p in sloop(w0, h0, y0)]
    vb = [bm.verts.new(p) for p in sloop(w1, h1, y1)]
    n = len(vf)
    bm.faces.new(list(reversed(vf)))
    bm.faces.new(vb)
    for i in range(n):
        j = (i + 1) % n
        bm.faces.new([vf[i], vf[j], vb[j], vb[i]])
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    mesh = bpy.data.meshes.new(name)
    bm.to_mesh(mesh)
    bm.free()
    obj = bpy.data.objects.new(name, mesh)
    bpy.context.scene.collection.objects.link(obj)
    return obj


def add_stadium_loft_z(name, cx, cy, z_wh_levels, segs=24, mat=None, col=None):
    def loop(z, w, d):
        r = d * 0.5
        hx = max(0.0, (w - d) * 0.5)
        pts = []
        for i in range(segs + 1):
            ang = -math.pi * 0.5 + math.pi * (i / segs)
            pts.append((cx + hx + r * math.cos(ang), cy + r * math.sin(ang), z))
        for i in range(segs + 1):
            ang = math.pi * 0.5 + math.pi * (i / segs)
            pts.append((cx - hx + r * math.cos(ang), cy + r * math.sin(ang), z))
        return pts

    bm = bmesh.new()
    rings = [[bm.verts.new(p) for p in loop(z, w, d)] for (z, w, d) in z_wh_levels]
    n = len(rings[0])
    # Cap cleanly using a center rectangle + two convex end-cap fans (zero concave ear-clipping or reversed normals!)
    s0, s1 = segs, segs + 1
    s2, s3 = 2 * segs + 1, 0
    cap_faces = []
    if abs(rings[0][s0].co.x - rings[0][s1].co.x) > 1e-6:
        cap_faces.append(bm.faces.new([rings[0][s3], rings[0][s2], rings[0][s1], rings[0][s0]]))
        cap_faces.append(bm.faces.new([rings[-1][s0], rings[-1][s1], rings[-1][s2], rings[-1][s3]]))
    cap_faces.append(bm.faces.new([rings[0][k] for k in range(s0, -1, -1)]))
    cap_faces.append(bm.faces.new([rings[-1][k] for k in range(0, s0 + 1)]))
    cap_faces.append(bm.faces.new([rings[0][k] for k in range(s2, s1 - 1, -1)]))
    cap_faces.append(bm.faces.new([rings[-1][k] for k in range(s1, s2 + 1)]))
    for li in range(len(rings) - 1):
        r_lo, r_hi = rings[li], rings[li + 1]
        for i in range(n):
            j = (i + 1) % n
            bm.faces.new([r_lo[i], r_lo[j], r_hi[j], r_hi[i]])
    bmesh.ops.triangulate(bm, faces=cap_faces, quad_method='BEAUTY', ngon_method='BEAUTY')
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    mesh = bpy.data.meshes.new(name)
    bm.to_mesh(mesh)
    bm.free()
    obj = bpy.data.objects.new(name, mesh)
    bpy.context.scene.collection.objects.link(obj)
    clean_manifold_mesh(obj)
    if mat:
        obj.data.materials.append(mat)
    if col:
        move_to_collection(obj, col)
    return obj


def add_revolved_profile_z(name, cx, cy, z_radii, segs=52, mat=None, col=None):
    bm = bmesh.new()
    rings = []
    for z, r in z_radii:
        ring = [
            bm.verts.new((cx + r * math.cos(2.0 * math.pi * i / segs), cy + r * math.sin(2.0 * math.pi * i / segs), z))
            for i in range(segs)
        ]
        rings.append(ring)
    bm.faces.new(list(reversed(rings[0])))
    bm.faces.new(rings[-1])
    for li in range(len(rings) - 1):
        r_lo, r_hi = rings[li], rings[li + 1]
        for i in range(segs):
            j = (i + 1) % segs
            bm.faces.new([r_lo[i], r_lo[j], r_hi[j], r_hi[i]])
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    mesh = bpy.data.meshes.new(name)
    bm.to_mesh(mesh)
    bm.free()
    obj = bpy.data.objects.new(name, mesh)
    bpy.context.scene.collection.objects.link(obj)
    if mat:
        obj.data.materials.append(mat)
    if col:
        move_to_collection(obj, col)
    return obj


def add_v_groove_circle_z(name, cx, cy, radius, depth, half_width, z_surf, segs=64):
    """35-deg circular V-groove cutter on `z_surf` (`0.0 mm^2` >55-deg overhang when flipped 180 deg!)."""
    bm = bmesh.new()
    rings = []
    z_top = z_surf + 0.08 * MM
    z_apex = z_surf - depth
    for i in range(segs):
        ang = 2.0 * math.pi * i / segs
        nx, ny = math.cos(ang), math.sin(ang)
        v_in = bm.verts.new((cx + (radius - half_width) * nx, cy + (radius - half_width) * ny, z_top))
        v_ap = bm.verts.new((cx + radius * nx, cy + radius * ny, z_apex))
        v_out = bm.verts.new((cx + (radius + half_width) * nx, cy + (radius + half_width) * ny, z_top))
        rings.append((v_in, v_ap, v_out))
    for i in range(segs):
        j = (i + 1) % segs
        vi0, va0, vo0 = rings[i]
        vi1, va1, vo1 = rings[j]
        bm.faces.new([vi0, vo0, vo1, vi1])
        bm.faces.new([vi0, vi1, va1, va0])
        bm.faces.new([va0, va1, vo1, vo0])
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    mesh = bpy.data.meshes.new(name)
    bm.to_mesh(mesh)
    bm.free()
    obj = bpy.data.objects.new(name, mesh)
    bpy.context.scene.collection.objects.link(obj)
    return obj


def add_cross_loft_z(name, cx, cy, z_levels, tip_r=1.35 * MM, mat=None, col=None):
    def cross_pts(span, arm_w, z, tc):
        h = span * 0.5
        a = arm_w * 0.5
        c = min(tc, a * 0.42)
        return [
            (cx + h,     cy + a - c, z), (cx + h - c, cy + a,     z), (cx + a,     cy + a,     z),
            (cx + a,     cy + h - c, z), (cx + a - c, cy + h,     z), (cx - a + c, cy + h,     z),
            (cx - a,     cy + h - c, z), (cx - a,     cy + a,     z), (cx - h + c, cy + a,     z),
            (cx - h,     cy + a - c, z), (cx - h,     cy - a + c, z), (cx - h + c, cy - a,     z),
            (cx - a,     cy - a,     z), (cx - a,     cy - h + c, z), (cx - a + c, cy - h,     z),
            (cx + a - c, cy - h,     z), (cx + a,     cy - h + c, z), (cx + a,     cy - a,     z),
            (cx + h - c, cy - a,     z), (cx + h,     cy - a + c, z),
        ]

    bm = bmesh.new()
    rings = [[bm.verts.new(p) for p in cross_pts(lvl[1], lvl[2], lvl[0], tip_r)] for lvl in z_levels]
    n = len(rings[0])
    convex_parts = [[2, 7, 12, 17], [17, 18, 19, 0, 1, 2], [2, 3, 4, 5, 6, 7], [7, 8, 9, 10, 11, 12], [12, 13, 14, 15, 16, 17]]
    cap_faces = []
    for idxs in convex_parts:
        cap_faces.append(bm.faces.new([rings[0][k] for k in reversed(idxs)]))
        cap_faces.append(bm.faces.new([rings[-1][k] for k in idxs]))
    for li in range(len(rings) - 1):
        r_lo, r_hi = rings[li], rings[li + 1]
        for i in range(n):
            j = (i + 1) % n
            bm.faces.new([r_lo[i], r_lo[j], r_hi[j], r_hi[i]])
    bmesh.ops.triangulate(bm, faces=cap_faces, quad_method='BEAUTY', ngon_method='BEAUTY')
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    mesh = bpy.data.meshes.new(name)
    bm.to_mesh(mesh)
    bm.free()
    obj = bpy.data.objects.new(name, mesh)
    bpy.context.scene.collection.objects.link(obj)
    if mat:
        obj.data.materials.append(mat)
    if col:
        move_to_collection(obj, col)
    return obj


def polygon_signed_area_2d(pts):
    return 0.5 * sum(pts[i][0] * pts[(i + 1) % len(pts)][1] - pts[(i + 1) % len(pts)][0] * pts[i][1] for i in range(len(pts)))


def add_prism_x(name, x0, x1, yz_pts, mat=None, col=None):
    pts = list(yz_pts) if polygon_signed_area_2d(yz_pts) >= 0 else list(reversed(yz_pts))
    tris = mathutils.geometry.tessellate_polygon([[mathutils.Vector((y, z, 0.0)) for (y, z) in pts]])
    bm = bmesh.new()
    vl = [bm.verts.new((x0, y, z)) for (y, z) in pts]
    vr = [bm.verts.new((x1, y, z)) for (y, z) in pts]
    n = len(pts)
    for (i0, i1, i2) in tris:
        bm.faces.new([vl[i0], vl[i2], vl[i1]])
        bm.faces.new([vr[i0], vr[i1], vr[i2]])
    for i in range(n):
        j = (i + 1) % n
        bm.faces.new([vl[i], vl[j], vr[j], vr[i]])
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    mesh = bpy.data.meshes.new(name)
    bm.to_mesh(mesh)
    bm.free()
    obj = bpy.data.objects.new(name, mesh)
    bpy.context.scene.collection.objects.link(obj)
    if mat:
        obj.data.materials.append(mat)
    if col:
        move_to_collection(obj, col)
    return obj


def add_prism_y(name, y0, y1, xz_pts, mat=None, col=None):
    pts = list(xz_pts) if polygon_signed_area_2d(xz_pts) >= 0 else list(reversed(xz_pts))
    tris = mathutils.geometry.tessellate_polygon([[mathutils.Vector((x, z, 0.0)) for (x, z) in pts]])
    bm = bmesh.new()
    vf = [bm.verts.new((x, y0, z)) for (x, z) in pts]
    vb = [bm.verts.new((x, y1, z)) for (x, z) in pts]
    n = len(pts)
    for (i0, i1, i2) in tris:
        bm.faces.new([vf[i0], vf[i1], vf[i2]])
        bm.faces.new([vb[i0], vb[i2], vb[i1]])
    for i in range(n):
        j = (i + 1) % n
        bm.faces.new([vf[j], vf[i], vb[i], vb[j]])
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    mesh = bpy.data.meshes.new(name)
    bm.to_mesh(mesh)
    bm.free()
    obj = bpy.data.objects.new(name, mesh)
    bpy.context.scene.collection.objects.link(obj)
    if mat:
        obj.data.materials.append(mat)
    if col:
        move_to_collection(obj, col)
    return obj


def add_prism_z(name, z0, z1, xy_pts, mat=None, col=None):
    """Extrudes a 2D `(x, y)` polygon along `Z = [z0 .. z1]` (e.g. teardrop holes for vertical-printed parts)."""
    pts = list(xy_pts) if polygon_signed_area_2d(xy_pts) >= 0 else list(reversed(xy_pts))
    tris = mathutils.geometry.tessellate_polygon([[mathutils.Vector((x, y, 0.0)) for (x, y) in pts]])
    bm = bmesh.new()
    vb = [bm.verts.new((x, y, z0)) for (x, y) in pts]
    vt = [bm.verts.new((x, y, z1)) for (x, y) in pts]
    n = len(pts)
    for (i0, i1, i2) in tris:
        bm.faces.new([vb[i0], vb[i2], vb[i1]])
        bm.faces.new([vt[i0], vt[i1], vt[i2]])
    for i in range(n):
        j = (i + 1) % n
        bm.faces.new([vb[i], vb[j], vt[j], vt[i]])
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    mesh = bpy.data.meshes.new(name)
    bm.to_mesh(mesh)
    bm.free()
    obj = bpy.data.objects.new(name, mesh)
    bpy.context.scene.collection.objects.link(obj)
    if mat:
        obj.data.materials.append(mat)
    if col:
        move_to_collection(obj, col)
    return obj


def make_teardrop_xy_pts(cx, cy, r, apex_dir_x=1.0, phi_deg=56.0, segs=24):
    """Creates a supportless 0-duplicate-vertex CCW teardrop hole in `(x, y)` pointing toward `apex_dir_x` (+1 or -1)."""
    phi = math.radians(phi_deg)
    apex_x = cx + apex_dir_x * (r / math.cos(phi))
    pts = [(apex_x, cy)]
    for i in range(segs + 1):
        if apex_dir_x > 0:
            ang = phi + (2.0 * math.pi - 2.0 * phi) * (i / segs)
        else:
            ang = (math.pi + phi) + (2.0 * math.pi - 2.0 * phi) * (i / segs)
        pts.append((cx + r * math.cos(ang), cy + r * math.sin(ang)))
    return pts


def make_trilobular_xy_pts(cx, cy, r_flute, r_tip, segs=36):
    """Smooth 3-lobe crush-rib bore profile: `r(theta) = r_mid - r_amp * cos(3 * theta)` (zero brass inserts needed!)."""
    r_mid = 0.5 * (r_flute + r_tip)
    r_amp = 0.5 * (r_flute - r_tip)
    pts = []
    for i in range(segs):
        ang = 2.0 * math.pi * i / segs
        rr = r_mid - r_amp * math.cos(3.0 * ang)
        pts.append((cx + rr * math.cos(ang), cy + rr * math.sin(ang)))
    return pts


def add_crush_rib_boss(target, label, cx, cy, z_root, z_tip, r_outer, r_flute, r_tip, bore_depth, root_embed=0.45 * MM, flare=0.0, flare_h=1.50 * MM, exact=False):
    """
    Universal Zero-Insert Direct-Thread Plastic Boss with 3 axial crush-ribs + 38-deg self-centering lead-in funnel!
      - Console-style (`Ø2.0–2.2mm`) + `M2 / M2.5`: `r_flute = 1.15 mm`, `r_tip = 0.86 mm` (`Ø1.72 mm` inscribed)
      - PC Computer (`M3 x 5–6mm` SSD/Standoff OR `#6-32 x 6mm` Case): `r_flute = 1.64 mm`, `r_tip = 1.28 mm` (`Ø2.56 mm` inscribed)
      - Supportless at BOTH `0 deg` (`z_tip > z_root`) and `180 deg` (`z_tip < z_root`)!
      - optional conical ROOT FLARE (`flare` extra radius over `flare_h`, ~45 deg) so the boss can't snap at its root.
        The flare always widens toward the root face, which is the print-bed side for every shell -> 0 overhang.
    """
    z_lo = min(z_root, z_tip)
    z_hi = max(z_root, z_tip)
    BOSS_WALL_LOG.append({"label": label, "r_outer_mm": round(r_outer * 1000.0, 2), "r_bore_mm": round(r_flute * 1000.0, 2),
                          "wall_mm": round((r_outer - r_flute) * 1000.0, 2), "height_mm": round((z_hi - z_lo) * 1000.0, 2),
                          "flare_mm": round(flare * 1000.0, 2)})
    xy_tri = make_trilobular_xy_pts(cx, cy, r_flute, r_tip, segs=36)
    funnel_r = min(r_outer - 0.32 * MM, r_flute + 0.30 * MM)
    funnel_h = 0.45 * MM
    b_fn = apply_exact_boolean if exact else apply_boolean
    if flare > 0.0:
        fh = min(flare_h, 0.75 * (z_hi - z_lo))
        if z_tip > z_root:
            fl = add_cone_z(f"Flare_{label}", cx, cy, z_root - root_embed, z_root + fh, r_outer + flare, r_outer, vertices=40)
        else:
            fl = add_cone_z(f"Flare_{label}", cx, cy, z_root - fh, z_root + root_embed, r_outer, r_outer + flare, vertices=40)
        b_fn(target, fl, 'UNION')
    if z_tip > z_root:
        boss = add_cyl(f"Boss_{label}", cx, cy, z_lo - root_embed, z_hi, r_outer, vertices=36)
        b_fn(target, boss, 'UNION')
        bore = add_prism_z(f"BoreTri_{label}", z_hi - bore_depth, z_hi + 0.6 * MM, xy_tri)
        b_fn(target, bore, 'DIFFERENCE')
        lead = add_revolved_profile_z(
            f"Lead_{label}", cx, cy,
            [(z_hi - funnel_h, r_tip), (z_hi + 0.05 * MM, funnel_r), (z_hi + 0.6 * MM, funnel_r)], segs=32
        )
        b_fn(target, lead, 'DIFFERENCE')
    else:
        boss = add_cyl(f"Boss_{label}", cx, cy, z_lo, z_hi + root_embed, r_outer, vertices=36)
        b_fn(target, boss, 'UNION')
        bore = add_prism_z(f"BoreTri_{label}", z_lo - 0.6 * MM, z_lo + bore_depth, xy_tri)
        b_fn(target, bore, 'DIFFERENCE')
        lead = add_revolved_profile_z(
            f"Lead_{label}", cx, cy,
            [(z_lo - 0.6 * MM, funnel_r), (z_lo - 0.05 * MM, funnel_r), (z_lo + funnel_h, r_tip)], segs=32
        )
        b_fn(target, lead, 'DIFFERENCE')


def add_standoff_boss(target, label, cx, cy, z_root, z_tip, r_outer, r_bore, bore_depth, root_embed=0.45 * MM):
    z_lo = min(z_root, z_tip)
    z_hi = max(z_root, z_tip)
    if z_tip > z_root:
        boss = add_cyl(f"Boss_{label}", cx, cy, z_lo - root_embed, z_hi, r_outer, vertices=32)
        apply_boolean(target, boss, 'UNION')
        if r_bore > 0:
            bore = add_cyl(f"Bore_{label}", cx, cy, z_hi - bore_depth, z_hi + 0.6 * MM, r_bore, vertices=28)
            apply_boolean(target, bore, 'DIFFERENCE')
    else:
        boss = add_cyl(f"Boss_{label}", cx, cy, z_lo, z_hi + root_embed, r_outer, vertices=32)
        apply_boolean(target, boss, 'UNION')
        if r_bore > 0:
            bore = add_cyl(f"Bore_{label}", cx, cy, z_lo - 0.6 * MM, z_lo + bore_depth, r_bore, vertices=28)
            apply_boolean(target, bore, 'DIFFERENCE')


def add_supportless_bottom_cbore_pillar(target, label, cx, cy, z_floor_top, z_top, r_pillar, r_shaft, r_cbore, z_cbore_seat):
    """
    Deepened 31-deg supportless conical counterbore pillar (`0.0 mm^2` overhang >55 deg!) so standard SHORT
    `5–6 mm` PC `M3` SSD / `#6-32` Case screws reach right through `1_Bottom_Tub_Shell` into `2_Deck` (ZERO 16mm screws!).
    """
    pil = add_cyl(f"Pillar_{label}", cx, cy, z_floor_top - 0.5 * MM, z_top, r_pillar, vertices=36)
    apply_boolean(target, pil, 'UNION')
    taper_h = (r_cbore - r_shaft) * 1.65  # 31.2 deg from vertical!
    z_cyl_top = z_cbore_seat - taper_h
    cutter = add_revolved_profile_z(
        f"Cut_CBoreMono_{label}", cx, cy,
        [(-0.8 * MM, r_cbore), (z_cyl_top, r_cbore), (z_cbore_seat, r_shaft), (z_top + 0.8 * MM, r_shaft)],
        segs=36
    )
    apply_boolean(target, cutter, 'DIFFERENCE')


def densify_polyline(pts, step=1.2 * MM):
    """Inserts points every `step` so an order-3 NURBS hugs the routed polyline (corners round by ~1 step)."""
    out = [tuple(pts[0])]
    for a, b in zip(pts[:-1], pts[1:]):
        L = math.dist(a, b)
        n = max(1, int(L / step))
        for i in range(1, n + 1):
            f = i / float(n)
            out.append((a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f, a[2] + (b[2] - a[2]) * f))
    return out


def add_wire_tube(name, pts, radius, mat, col, densify=False):
    """Builds a clean closed-cap 3D routed wire tube along `pts` (`[(x, y, z), ...]`)."""
    if densify:
        pts = densify_polyline(pts)
    curve_data = bpy.data.curves.new(name=name, type='CURVE')
    curve_data.dimensions = '3D'
    curve_data.resolution_u = 12
    curve_data.bevel_depth = radius
    curve_data.bevel_resolution = 3
    curve_data.use_fill_caps = True
    spline = curve_data.splines.new('NURBS')
    spline.points.add(len(pts) - 1)
    for idx, (x, y, z) in enumerate(pts):
        spline.points[idx].co = (x, y, z, 1.0)
    spline.use_endpoint_u = True
    spline.order_u = min(3, len(pts))
    obj = bpy.data.objects.new(name, curve_data)
    bpy.context.scene.collection.objects.link(obj)
    bpy.ops.object.select_all(action='DESELECT')
    obj.select_set(True)
    bpy.context.view_layer.objects.active = obj
    bpy.ops.object.convert(target='MESH')
    obj = bpy.context.active_object
    clean_manifold_mesh(obj)
    if mat:
        obj.data.materials.clear()
        obj.data.materials.append(mat)
    if col:
        move_to_collection(obj, col)
    return obj


def add_ribbon_mesh(name, runs, crease_k, thick_mm, mat, col, layer_dz_mm=0.16, frame_fn=None):
    """Builds a true flat-ribbon solid from `CR.RibbonPath` runs (mm). Each run is a swept
    rectangle (width x thickness) that follows smooth bends; consecutive runs meet on the exact 45-deg
    crease line (shared crease edge, folded layer stacked by `layer_dz_mm` along its face normal), so the
    outer corner of every turn is the real chamfered origami fold. `frame_fn(p)` maps points (mm) if set."""
    verts, faces = [], []
    for ri, run in enumerate(runs):
        if len(run) < 2:
            continue
        lay = (ri % 2) * layer_dz_mm
        base_i = len(verts)
        npt = len(run)
        for pi, (p, t, n, w) in enumerate(run):
            s = CR.v_norm(CR.v_cross(t, n))
            if pi == 0 and ri > 0:
                k = crease_k[ri - 1]
                ks = CR.v_dot(k, s)
                e_off = CR.v_mul(k, (0.5 * w) / ks) if abs(ks) > 1e-6 else CR.v_mul(s, 0.5 * w)
            elif pi == npt - 1 and ri < len(runs) - 1:
                k = crease_k[ri]
                ks = CR.v_dot(k, s)
                e_off = CR.v_mul(k, (0.5 * w) / ks) if abs(ks) > 1e-6 else CR.v_mul(s, 0.5 * w)
            else:
                e_off = CR.v_mul(s, 0.5 * w)
            c = CR.v_add(p, CR.v_mul(n, lay))
            hn = CR.v_mul(n, 0.5 * thick_mm)
            for sgn_e, sgn_n in ((1, 1), (-1, 1), (-1, -1), (1, -1)):
                q = CR.v_add(CR.v_add(c, CR.v_mul(e_off, sgn_e)), CR.v_mul(hn, sgn_n))
                if frame_fn is not None:
                    q = frame_fn(q)
                verts.append((q[0] * MM, q[1] * MM, q[2] * MM))
        for pi in range(npt - 1):
            a = base_i + pi * 4
            b = a + 4
            for j in range(4):
                j2 = (j + 1) % 4
                faces.append((a + j, a + j2, b + j2, b + j))
        faces.append((base_i + 3, base_i + 2, base_i + 1, base_i + 0))
        e = base_i + (npt - 1) * 4
        faces.append((e + 0, e + 1, e + 2, e + 3))
    me = bpy.data.meshes.new(name)
    me.from_pydata(verts, [], faces)
    me.validate()
    me.update()
    obj = bpy.data.objects.new(name, me)
    bpy.context.scene.collection.objects.link(obj)
    bm = bmesh.new()
    bm.from_mesh(me)
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    bm.to_mesh(me)
    bm.free()
    if mat:
        obj.data.materials.append(mat)
    if col:
        move_to_collection(obj, col)
    return obj


def add_polyline_ribbon_mesh(name, pts_mm, tans, side_vec, w_mm, thick_mm, mat, col):
    """Flat ribbon strip along a sampled curve whose width axis is the constant `side_vec` (hinge loops)."""
    run = []
    for p, t in zip(pts_mm, tans):
        n = CR.v_norm(CR.v_cross(side_vec, t))
        run.append((p, t, n, w_mm))
    return add_ribbon_mesh(name, [run], [], thick_mm, mat, col)


def find_cad_file(filename):
    """First existing copy of a third-party mesh in OPTIONS["cad_dirs"] (--vendor-dir, hardware/cad/vendor,
    third_party/adafruit_cad_parts), or None."""
    for d in OPTIONS["cad_dirs"]:
        p = os.path.join(d, filename)
        if os.path.isfile(p):
            return p
    return None


def add_cad_placeholder(filename, name, bbox_mm, mat=None, col=None, reason="not found"):
    """Dimensioned stand-in box (world-space bbox in mm) for a third-party mesh that is not available.
    Placeholders only stand in for electronics; no printed part is derived from them."""
    x0, x1, y0, y1, z0, z1 = (v * MM for v in bbox_mm)
    obj = add_box(name, x0, x1, y0, y1, z0, z1, mat=mat, col=col)
    obj["cad_placeholder"] = filename
    OPTIONS["placeholders"].append({"file": filename, "object": name, "reason": reason,
                                    "bbox_mm": [round(v, 3) for v in bbox_mm]})
    print(f"[cad] {filename}: {reason} -> placeholder box {bbox_mm[1] - bbox_mm[0]:.2f} x "
          f"{bbox_mm[3] - bbox_mm[2]:.2f} x {bbox_mm[5] - bbox_mm[4]:.2f} mm for {name}")
    return obj


def import_and_place_cad(
    filename, name, target_min_xyz=None, target_center_xy_zmin=None,
    rot_euler=(0, 0, 0), axis_map=None, mat_override=None, col=None,
    exact_bbox=None, preserve_gltf_transform=False, custom_shift=None,
    placeholder_bbox_mm=None, vendor=False
):
    """Imports a third-party GLB/STL and places it. `vendor=True` marks meshes that are not shipped with the
    repository (skipped with --no-vendor-cad). If the file is missing (or skipped), a box with
    `placeholder_bbox_mm` (world-space x0, x1, y0, y1, z0, z1 in mm, measured from the real mesh) is used."""
    filepath = find_cad_file(filename) if (OPTIONS["vendor_cad"] or not vendor) else None
    if filepath is None:
        if placeholder_bbox_mm is None:
            raise FileNotFoundError(f"{filename} not found in {OPTIONS['cad_dirs']}")
        reason = "skipped (--no-vendor-cad)" if (vendor and not OPTIONS["vendor_cad"]) else "not found"
        return add_cad_placeholder(filename, name, placeholder_bbox_mm, mat=mat_override, col=col, reason=reason)
    before = set(bpy.data.objects)
    if filepath.endswith('.glb') or filepath.endswith('.gltf'):
        bpy.ops.import_scene.gltf(filepath=filepath)
    else:
        bpy.ops.wm.stl_import(filepath=filepath, global_scale=0.001)
    after = set(bpy.data.objects) - before
    bpy.context.view_layer.update()
    meshes = [o for o in after if o.type == 'MESH' and o.name != 'Cube']
    junk = [o for o in after if o not in meshes]

    for m in meshes:
        if preserve_gltf_transform:
            mw = m.matrix_world.copy()
            m.parent = None
            m.matrix_world = mathutils.Matrix.Identity(4)
            m.data.transform(mw)
            m.data.update()
        else:
            m.parent = None

    for j in junk:
        if j.name in bpy.data.objects:
            bpy.data.objects.remove(j, do_unlink=True)

    bpy.ops.object.select_all(action='DESELECT')
    for m in meshes:
        m.select_set(True)
    bpy.context.view_layer.objects.active = meshes[0]
    if len(meshes) > 1:
        bpy.ops.object.join()
    obj = bpy.context.active_object
    obj.name = name
    obj.data.name = name
    bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)

    if axis_map is not None:
        # Guard: an axis map is a signed permutation; det -1 would silently MIRROR the part
        _perm = {'x': 0, 'y': 1, 'z': 2}
        _m = [[0.0] * 3 for _ in range(3)]
        for _row, _ax in enumerate(axis_map):
            _m[_row][_perm[_ax.lstrip('-')]] = -1.0 if _ax.startswith('-') else 1.0
        _det = (_m[0][0] * (_m[1][1] * _m[2][2] - _m[1][2] * _m[2][1]) - _m[0][1] * (_m[1][0] * _m[2][2] - _m[1][2] * _m[2][0])
                + _m[0][2] * (_m[1][0] * _m[2][1] - _m[1][1] * _m[2][0]))
        assert _det > 0, f"axis_map {axis_map} mirrors {name} (det {_det}); use a proper rotation"
        for v in obj.data.vertices:
            ox, oy, oz = v.co.x, v.co.y, v.co.z
            vals = {'x': ox, '-x': -ox, 'y': oy, '-y': -oy, 'z': oz, '-z': -oz}
            v.co.x, v.co.y, v.co.z = vals[axis_map[0]], vals[axis_map[1]], vals[axis_map[2]]
        obj.data.update()
        bm = bmesh.new()
        bm.from_mesh(obj.data)
        bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
        bm.to_mesh(obj.data)
        bm.free()
    elif rot_euler != (0, 0, 0):
        obj.rotation_mode = 'XYZ'
        obj.rotation_euler = rot_euler
        bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)

    xs = [v.co.x for v in obj.data.vertices]
    ys = [v.co.y for v in obj.data.vertices]
    zs = [v.co.z for v in obj.data.vertices]
    x0, x1, y0, y1, z0, z1 = min(xs), max(xs), min(ys), max(ys), min(zs), max(zs)

    if custom_shift is not None:
        obj.location = custom_shift
    elif exact_bbox is not None:
        tx0, tx1, ty0, ty1, tz0, tz1 = exact_bbox
        obj.scale = ((tx1 - tx0) / max(1e-6, x1 - x0), (ty1 - ty0) / max(1e-6, y1 - y0), (tz1 - tz0) / max(1e-6, z1 - z0))
        bpy.ops.object.transform_apply(scale=True)
        xs = [v.co.x for v in obj.data.vertices]
        ys = [v.co.y for v in obj.data.vertices]
        zs = [v.co.z for v in obj.data.vertices]
        x0, x1, y0, y1, z0, z1 = min(xs), max(xs), min(ys), max(ys), min(zs), max(zs)
        obj.location = (((tx0 + tx1) - (x0 + x1)) * 0.5, ((ty0 + ty1) - (y0 + y1)) * 0.5, tz0 - z0)
    elif target_min_xyz is not None:
        mx, my, mz = target_min_xyz
        obj.location = (mx - x0, my - y0, mz - z0)
    elif target_center_xy_zmin is not None:
        cx, cy, mz = target_center_xy_zmin
        obj.location = (cx - (x0 + x1) * 0.5, cy - (y0 + y1) * 0.5, mz - z0)

    bpy.ops.object.transform_apply(location=True)
    if mat_override:
        obj.data.materials.clear()
        obj.data.materials.append(mat_override)
    if col:
        move_to_collection(obj, col)
    return obj


# =============================================================================
# 4. BUILD GEMMADEX 2.0 ENCLOSURE + REAL HARDWARE + SCREWS + WIRING
# =============================================================================
def add_text_solid(name, body, cx, cy, z0, h, size, rot_deg=0.0):
    """Raised/debossable text solid (Blender default font), centred on (cx, cy), spanning z0..z0+h (metres)."""
    cu = bpy.data.curves.new(name, 'FONT')
    cu.body = body
    cu.size = size
    cu.align_x = 'CENTER'
    cu.align_y = 'CENTER'
    cu.extrude = h * 0.5
    cu.resolution_u = 4
    obj = bpy.data.objects.new(name, cu)
    bpy.context.scene.collection.objects.link(obj)
    obj.location = (cx, cy, z0 + h * 0.5)
    obj.rotation_euler = (0.0, 0.0, math.radians(rot_deg))
    bpy.ops.object.select_all(action='DESELECT')
    obj.select_set(True)
    bpy.context.view_layer.objects.active = obj
    bpy.ops.object.convert(target='MESH')
    obj = bpy.context.active_object
    bpy.ops.object.transform_apply(location=True, rotation=True, scale=False)
    clean_manifold_mesh(obj)
    return obj


def mm_pts(pts_mm, cx=0.0, cy=0.0):
    """(u, v) mm profile -> metre XY points translated to (cx, cy) metres."""
    return [(cx + u * MM, cy + v * MM) for (u, v) in pts_mm]


def camera_ring_dims(cam_pcb_top_z):
    """Camera ring / lid aperture numbers (metres) shared by the ring, the lid and the camera fit coupon."""
    ap_r, lip_r = 8.55 * MM, 8.05 * MM                    # lid aperture bore + outer lip
    z_c0, z_c1 = LID_Z1 - 1.15 * MM, LID_Z1 + 0.05 * MM   # aperture cone 8.55 -> 8.05
    inv_k = (z_c1 - z_c0) / (ap_r - lip_r)                # dz per dr along the cone (2.4)
    r_o, r_t = ap_r - CAM_RING_BORE_CLR, lip_r - CAM_RING_BORE_CLR
    seat_dz = 0.03 * MM                                   # ring cone sits 0.03 mm under the aperture cone (it seats there)
    return {
        "ap_r": ap_r, "lip_r": lip_r, "r_o": r_o, "r_t": r_t,
        "z_b": cam_pcb_top_z + CAM_RING_PCB_GAP,
        "z_cone0": z_c0 + (ap_r - r_o) * inv_k - seat_dz, "z_cone1": z_c0 + (ap_r - r_t) * inv_k - seat_dz,
        "z_rim": LID_Z1 + 4.55 * MM,
        "sq_half": CAM_VCM_HALF + CAM_RING_VCM_CLR, "z_sq_top": cam_pcb_top_z + CAM_VCM_H + 0.20 * MM,
        "r_lens_bore": 5.30 * MM, "r_rim_in": 7.00 * MM,
    }


def build_camera_ring(cam_pcb_top_z, mat=None, col=None, name="6_Rear_Camera_Bezel_Ring"):
    d = camera_ring_dims(cam_pcb_top_z)
    ring = add_revolved_profile_z(name, CAM_X, CAM_Y, [
        (d["z_b"], d["r_o"]), (d["z_cone0"], d["r_o"]), (d["z_cone1"], d["r_t"]),
        (d["z_rim"] - 0.13 * MM, d["r_t"]), (d["z_rim"], d["r_t"] - 0.34 * MM)], segs=72, mat=mat)
    # 3 light crush ribs on the OD (r 8.52 vs bore 8.55: they only bite if the printed bore comes out undersize)
    for k in range(3):
        a = math.radians(90.0 + 120.0 * k)
        ca, sa = math.cos(a), math.sin(a)
        pts = []
        for (rr, tt) in ((d["r_o"] - 0.10 * MM, -0.40 * MM), (d["r_o"] + 0.15 * MM, -0.40 * MM), (d["r_o"] + 0.15 * MM, 0.40 * MM), (d["r_o"] - 0.10 * MM, 0.40 * MM)):
            pts.append((CAM_X + rr * ca - tt * sa, CAM_Y + rr * sa + tt * ca))
        apply_boolean(ring, add_prism_z(f"Union_CamRing_Rib{k}", d["z_b"] + 0.20 * MM, d["z_cone0"] - 0.30 * MM, pts), 'UNION')
    # square lens-housing bore (rounded r0.5) + 4 corner relief slots, up to 0.20 mm above the housing top
    hq, rc = d["sq_half"], 0.50 * MM
    sq = []
    for (ccx, ccy, a0) in ((hq - rc, hq - rc, 0.0), (-hq + rc, hq - rc, 90.0), (-hq + rc, -hq + rc, 180.0), (hq - rc, -hq + rc, 270.0)):
        for i in range(7):
            a = math.radians(a0 + 90.0 * i / 6)
            sq.append((CAM_X + ccx + rc * math.cos(a), CAM_Y + ccy + rc * math.sin(a)))
    apply_boolean(ring, add_prism_z("Cut_CamRing_SquareBore", d["z_b"] - 1.0 * MM, d["z_sq_top"], sq), 'DIFFERENCE')
    for k in range(4):
        a = math.radians(45.0 + 90.0 * k)
        ca, sa = math.cos(a), math.sin(a)
        pts = [(CAM_X + rr * ca - tt * sa, CAM_Y + rr * sa + tt * ca) for (rr, tt) in ((6.0 * MM, -0.70 * MM), (9.6 * MM, -0.70 * MM), (9.6 * MM, 0.70 * MM), (6.0 * MM, 0.70 * MM))]
        apply_boolean(ring, add_prism_z(f"Cut_CamRing_CornerSlot{k}", d["z_b"] - 1.0 * MM, d["z_sq_top"], pts), 'DIFFERENCE')
    # lens bore r5.30, then a 34°-from-vertical cone out to r7.00 at the rim (optional Ø14 cover glass rests on it)
    z_g0 = d["z_rim"] - (d["r_rim_in"] - d["r_lens_bore"]) / math.tan(math.radians(34.0))
    apply_boolean(ring, add_revolved_profile_z("Cut_CamRing_LensBore", CAM_X, CAM_Y, [
        (d["z_sq_top"] - 0.05 * MM, d["r_lens_bore"]), (z_g0, d["r_lens_bore"]), (d["z_rim"] + 0.01 * MM, d["r_rim_in"] + 0.007 * MM), (d["z_rim"] + 0.50 * MM, d["r_rim_in"] + 0.007 * MM)], segs=72), 'DIFFERENCE')
    clean_manifold_mesh(ring)
    if col:
        move_to_collection(ring, col)
    return ring


def build_camera_fit_coupon(top_lid, cam_pcb_top_z, mat=None, col=None, place_xy=(0.0, 0.0), name="0_Camera_Fit_Coupon"):
    """`0_Camera_Fit_Coupon` (print orientation): a 28 x 25 mm patch of the real 3_Top_Lid_Back_Shell around the camera
    (outer skin on the bed: aperture + lip cone + collar + 4 blind bosses) + a copy of the ring (rim on the bed)."""
    patch = duplicate_standalone(top_lid, suffix="_cpnpatch")
    keep = add_box("Tmp_CamCpnKeep", CAM_X - 14.0 * MM, CAM_X + 14.0 * MM, CAM_Y - 9.8 * MM, CAM_Y + 15.6 * MM, cam_pcb_top_z - 0.50 * MM, LID_Z1 + 1.0 * MM)
    apply_exact_boolean(patch, keep, 'INTERSECT')
    clean_manifold_mesh(patch)
    ring = build_camera_ring(cam_pcb_top_z, name="Tmp_CamCpnRing")
    for ob in (patch, ring):   # flip both (rx = 180) so the outer skin / ring rim sit on the bed
        ob.rotation_euler = (math.pi, 0.0, 0.0)
        bpy.ops.object.select_all(action='DESELECT')
        ob.select_set(True)
        bpy.context.view_layer.objects.active = ob
        bpy.ops.object.transform_apply(location=False, rotation=True, scale=False)
    orient_on_bed(patch, target_xy=(place_xy[0] - 9.0 * MM, place_xy[1]))
    orient_on_bed(ring, target_xy=(place_xy[0] + 15.0 * MM, place_xy[1]))
    bpy.ops.object.select_all(action='DESELECT')
    patch.select_set(True)
    ring.select_set(True)
    bpy.context.view_layer.objects.active = patch
    bpy.ops.object.join()
    cpn = bpy.context.active_object
    cpn.name = name
    cpn.data.materials.clear()
    if mat:
        cpn.data.materials.append(mat)
    clean_manifold_mesh(cpn)
    if col:
        move_to_collection(cpn, col)
    return cpn


def _convex_hull_2d(pts):
    pts = sorted(set(pts))
    if len(pts) <= 2:
        return pts

    def cross(o, a, b):
        return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])
    lower, upper = [], []
    for p in pts:
        while len(lower) >= 2 and cross(lower[-2], lower[-1], p) <= 0:
            lower.pop()
        lower.append(p)
    for p in reversed(pts):
        while len(upper) >= 2 and cross(upper[-2], upper[-1], p) <= 0:
            upper.pop()
        upper.append(p)
    return lower[:-1] + upper[:-1]


def build_hinge_cartridge_hw(mat_steel, mat_key, mat_screw, col_hw):
    """Reference meshes of the real off-the-shelf hinge parts (for clearance checks and renders). Returns the lid-parented ones."""
    # Cartridge body (turns with the lid): the pocket void shrunk 0.05 mm (the pocket already carries the print clearance)
    x_if = HINGE_KEY_FLOOR_X - HG.CART_KEY_T * MM - 0.02 * MM                  # body / key-block interface (+33.18)
    x_b0 = HINGE_KEY_FLOOR_X - HINGE_CART_LEN                                   # body inboard end (+23.70)
    body = add_prism_x("HW_HingeCartridge_Body", x_b0, x_if,
                       [(HINGE_Y + u * MM, HINGE_Z + v * MM) for (u, v) in HG.pocket_profile(-0.05, clock_deg=HINGE_POCKET_CLOCK_DEG)],
                       mat=mat_steel, col=col_hw)
    # Steel key block (held by the base) + washer + screw head
    kprof = HG.socket_profile(HG.KEY_FLATS_AF - 0.06, HG.KEY_ROUND_D - 0.06, 0.0, clock_deg=HINGE_KEY_SOCKET_DEG)
    key = add_prism_x("HW_HingeCartridge_KeyBlock", x_if + 0.02 * MM, HINGE_KEY_FLOOR_X - 0.30 * MM,
                      [(HINGE_Y + u * MM, HINGE_Z + v * MM) for (u, v) in kprof], mat=mat_key, col=col_hw)
    apply_boolean(key, add_x_cyl("Union_HingeKey_Washer", HINGE_KEY_FLOOR_X - 0.32 * MM, HINGE_KEY_FLOOR_X - 0.02 * MM, HINGE_Y, HINGE_Z, 2.40 * MM, vertices=40), 'UNION')
    apply_boolean(key, add_x_cyl("Union_HingeKey_Screw", HINGE_KEY_FLOOR_X - 0.05 * MM, HINGE_KEY_FLOOR_X + 0.50 * MM, HINGE_Y, HINGE_Z, 1.20 * MM, vertices=32), 'UNION')
    clean_manifold_mesh(key)
    # Split hinge sleeve (optional left bushing, pressed into 7a_Left)
    if HINGE_LEFT_SLEEVE:
        slv = add_x_cyl("HW_HingeSleeve_Split", HINGE_L_BORE_FLOOR_X + 0.05 * MM, HINGE_L_BORE_FLOOR_X + (0.05 + HG.SLEEVE_LEN) * MM, HINGE_Y, HINGE_Z, 3.23 * MM, mat=mat_steel, col=col_hw, vertices=56)
        apply_boolean(slv, add_x_cyl("Cut_HingeSleeve_ID", HINGE_L_BORE_FLOOR_X - 0.5 * MM, -32.0 * MM, HINGE_Y, HINGE_Z, HG.SLEEVE_ID * 0.5 * MM, vertices=56), 'DIFFERENCE')
        apply_boolean(slv, add_box("Cut_HingeSleeve_Slit", HINGE_L_BORE_FLOOR_X - 0.5 * MM, -32.0 * MM, HINGE_Y - HG.SLEEVE_SLIT * 0.5 * MM, HINGE_Y + HG.SLEEVE_SLIT * 0.5 * MM, HINGE_Z - 4.0 * MM, HINGE_Z - 2.0 * MM), 'DIFFERENCE')
        clean_manifold_mesh(slv)
    return [body]


def build_hinge_fit_coupon(name="0_Hinge_Fit_Coupon", mat=None, col=None, place_xy=(0.0, 0.0)):
    """
    `0_Hinge_Fit_Coupon` (print orientation, Z up, every bore vertical, all openings face +Z):
      Row 1: 3 cartridge-pocket tubes (offset 0 / +0.05 / +0.10), 0.8 mm end-stop floor (Ø4.0 push-out hole), labels "0" "+05" "+10".
      Row 2: 3 key-block socket blocks A/B/C (A/F 4.08/4.18/4.28, round Ø6.82/6.92/7.02), 1.70 deep + washer relief
             + Ø2.6 x 0.6 screw-head relief + Ø1.8 push-out hole.
      Clocking finder: pocket tube (+0.05) flaring at 34° (from vertical) into a Ø20.6 tick disc with a Ø10.4 x 3.0 dial bore; 15° ticks,
             "0" at the pocket flat normal, numbers increase CCW (seen from the key-block end, i.e. from above).
      Dial (separate island, prints flange-down): Ø12.4 flange + pointer on the key flat normal, Ø10.0 hub with a
             through double-D (variant B). Flip it onto the key block, rotate to the closed-lid detent, read the pointer:
             about 0 deg -> print 07a_hinge_knuckle_right_0deg.stl, about 90 deg -> 07a_hinge_knuckle_right_90deg.stl.
    The cartridge pocket is fitted to the commercially available clamshell replacement click-hinge cartridge and validated with printed fit coupons.
    """
    ox, oy = place_xy
    parts = []
    t_lab = 0.40 * MM

    # --- Row 1: cartridge pocket tubes ---
    floor_t, tube_r = 0.80 * MM, 5.10 * MM   # current: Ø10.2 tube (the +0.45 variant still has a 1.5 mm wall)
    h_tube = floor_t + HG.POCKET_LEN * MM
    for i, (off, lab) in enumerate(HG.POCKET_OFFSETS):
        cx, cy = ox + (-22.0 + 11.0 * i) * MM, oy + 11.0 * MM
        tube = add_cyl(f"{name}_Pocket{i}", cx, cy, 0.0, h_tube, tube_r, mat=mat, vertices=64)
        pad = add_box(f"Union_HCpn_Pad{i}", cx - 4.9 * MM, cx + 4.9 * MM, cy - 8.9 * MM, cy, 0.0, 1.00 * MM, mat=mat, bevel=0.8 * MM, bevel_xy_only=True)
        apply_boolean(tube, pad, 'UNION')
        apply_boolean(tube, add_prism_z(f"Cut_HCpn_Pocket{i}", floor_t, h_tube + 1.0 * MM, mm_pts(HG.pocket_profile(off), cx, cy)), 'DIFFERENCE')
        for gk, ga in enumerate((50.0, 80.0, 230.0, 260.0)):   # current: same epoxy keying grooves as 7b
            rg = (HG.POCKET_R_BASE + off) * MM
            apply_boolean(tube, add_cyl(f"Cut_HCpn_Groove{i}_{gk}", cx + rg * math.cos(math.radians(ga)), cy + rg * math.sin(math.radians(ga)),
                                        floor_t + 0.40 * MM, h_tube + 1.0 * MM, HINGE_GLUE_GROOVE_R, vertices=16), 'DIFFERENCE')
        apply_boolean(tube, add_cyl(f"Cut_HCpn_Stop{i}", cx, cy, -1.0 * MM, floor_t + 0.5 * MM, 2.00 * MM, vertices=40), 'DIFFERENCE')
        apply_boolean(tube, add_cone_z(f"Cut_HCpn_Lead{i}", cx, cy, h_tube - 0.30 * MM, h_tube + 0.01 * MM, 3.10 * MM + off * MM, 3.41 * MM + off * MM, vertices=64), 'DIFFERENCE')
        apply_boolean(tube, add_text_solid(f"Union_HCpn_Lab{i}", lab, cx, cy - 6.6 * MM, 0.90 * MM, t_lab + 0.10 * MM, 2.8 * MM), 'UNION')
        clean_manifold_mesh(tube)
        parts.append(tube)

    # --- Row 2: key-block socket blocks A / B / C ---
    key_depth_cpn = HG.KEY_DEPTH * MM + HINGE_KEY_EPOXY_FLOOR     # current: 2.00 mm, same as the 7a socket (incl. the glue floor)
    blk_h = key_depth_cpn + 1.20 * MM
    for i, (lab, af, rd) in enumerate(HG.SOCKET_VARIANTS):
        cx, cy = ox + (-22.0 + 11.0 * i) * MM, oy - 8.0 * MM
        scy = cy + 1.6 * MM
        blk = add_box(f"{name}_Socket{lab}", cx - 5.0 * MM, cx + 5.0 * MM, cy - 6.3 * MM, cy + 6.3 * MM, 0.0, blk_h, mat=mat, bevel=1.2 * MM, bevel_xy_only=True)
        washer_d = HG.KEY_WASHER_D + (rd - HG.KEY_ROUND_D)
        apply_boolean(blk, add_prism_z(f"Cut_HCpn_Sock{lab}", blk_h - key_depth_cpn, blk_h + 1.0 * MM, mm_pts(HG.socket_profile(af, rd, washer_d), cx, scy)), 'DIFFERENCE')
        apply_boolean(blk, add_cyl(f"Cut_HCpn_Screw{lab}", cx, scy, blk_h - key_depth_cpn - HG.KEY_SCREW_RELIEF_T * MM, blk_h - key_depth_cpn + 0.05 * MM, HG.KEY_SCREW_RELIEF_D * 0.5 * MM, vertices=32), 'DIFFERENCE')
        for gk, (ga, rr, rgr) in enumerate([(a_, rd * 0.5, HINGE_GLUE_GROOVE_R / MM) for a_ in (242.0, 298.0)] + [(a_, af * 0.5, 0.40) for a_ in (0.0, 180.0)]):
            apply_boolean(blk, add_cyl(f"Cut_HCpn_SockGroove{lab}_{gk}", cx + rr * MM * math.cos(math.radians(ga)), scy + rr * MM * math.sin(math.radians(ga)),
                                       blk_h - key_depth_cpn - 0.02 * MM, blk_h - 0.30 * MM, rgr * MM, vertices=16), 'DIFFERENCE')
        apply_boolean(blk, add_cyl(f"Cut_HCpn_Push{lab}", cx, scy, -1.0 * MM, blk_h, 0.90 * MM, vertices=24), 'DIFFERENCE')
        apply_boolean(blk, add_text_solid(f"Union_HCpn_LabS{lab}", lab, cx, cy - 4.3 * MM, blk_h - 0.10 * MM, t_lab + 0.10 * MM, 2.6 * MM), 'UNION')
        clean_manifold_mesh(blk)
        parts.append(blk)

    # --- Clocking finder: pocket tube -> 45° flare -> tick disc with dial bore ---
    fx, fy = ox + 17.0 * MM, oy + 6.0 * MM
    disc_r, cb_r, cb_d, disc_t = 10.30 * MM, 5.20 * MM, 3.00 * MM, 1.40 * MM
    z_top = h_tube + cb_d
    z_disc0 = z_top - disc_t
    z_cone0 = z_disc0 - (disc_r - tube_r) / math.tan(math.radians(34.0))   # 34° from vertical flare (35° overhang limit)
    fnd = add_revolved_profile_z(f"{name}_Finder", fx, fy, [(0.0, tube_r), (z_cone0, tube_r), (z_disc0, disc_r), (z_top, disc_r)], segs=72)
    if mat:
        fnd.data.materials.append(mat)
    off_f = 0.05
    apply_boolean(fnd, add_prism_z("Cut_HCpn_FndPocket", floor_t, h_tube + 0.5 * MM, mm_pts(HG.pocket_profile(off_f), fx, fy)), 'DIFFERENCE')
    apply_boolean(fnd, add_cyl("Cut_HCpn_FndStop", fx, fy, -1.0 * MM, floor_t + 0.5 * MM, 2.00 * MM, vertices=40), 'DIFFERENCE')
    apply_boolean(fnd, add_cyl("Cut_HCpn_FndBore", fx, fy, h_tube, z_top + 1.0 * MM, cb_r, vertices=72), 'DIFFERENCE')
    for k in range(24):                          # 15° ticks, long at every 45°
        a = math.radians(15.0 * k)
        r0, r1 = 6.40 * MM, (7.90 if k % 3 == 0 else 7.20) * MM
        hw = (0.30 if k % 3 == 0 else 0.22) * MM
        ca, sa = math.cos(a), math.sin(a)
        quad = [(fx + r0 * ca + hw * sa, fy + r0 * sa - hw * ca), (fx + r1 * ca + hw * sa, fy + r1 * sa - hw * ca),
                (fx + r1 * ca - hw * sa, fy + r1 * sa + hw * ca), (fx + r0 * ca - hw * sa, fy + r0 * sa + hw * ca)]
        apply_boolean(fnd, add_prism_z(f"Cut_HCpn_Tick{k}", z_top - 0.40 * MM, z_top + 0.5 * MM, quad), 'DIFFERENCE')
    for k, lab in enumerate(("0", "45", "90", "135", "0", "45", "90", "135")):
        a = math.radians(45.0 * k + 22.5 * 0.0)
        rr = 9.05 * MM
        apply_boolean(fnd, add_text_solid(f"Cut_HCpn_Num{k}", lab, fx + rr * math.cos(a + math.radians(9.0)), fy + rr * math.sin(a + math.radians(9.0)),
                                          z_top - 0.40 * MM, 0.9 * MM, 2.0 * MM), 'DIFFERENCE')
    clean_manifold_mesh(fnd)
    parts.append(fnd)

    # --- Dial (prints flange-down; flip onto the key block in use) ---
    dx, dy = ox + 17.0 * MM, oy - 14.5 * MM
    fl_r, fl_t, hub_r, hub_h = 6.20 * MM, 1.20 * MM, 5.00 * MM, 2.70 * MM
    dial = add_cyl(f"{name}_Dial", dx, dy, 0.0, fl_t, fl_r, mat=mat, vertices=64)
    ptr = add_prism_z("Union_HCpn_Pointer", 0.0, fl_t, [(dx + 5.0 * MM, dy - 1.10 * MM), (dx + 9.20 * MM, dy - 0.25 * MM), (dx + 9.20 * MM, dy + 0.25 * MM), (dx + 5.0 * MM, dy + 1.10 * MM)])
    apply_boolean(dial, ptr, 'UNION')
    apply_boolean(dial, add_cyl("Union_HCpn_Hub", dx, dy, fl_t - 0.05 * MM, fl_t + hub_h, hub_r, vertices=64), 'UNION')
    _lab, af_b, rd_b = HG.DIAL_KEY_FIT
    apply_boolean(dial, add_prism_z("Cut_HCpn_DialKey", -1.0 * MM, fl_t + hub_h + 1.0 * MM, mm_pts(HG.socket_profile(af_b, rd_b, HG.KEY_WASHER_D + 0.10), dx, dy)), 'DIFFERENCE')
    clean_manifold_mesh(dial)
    parts.append(dial)

    bpy.ops.object.select_all(action='DESELECT')
    for p in parts:
        p.select_set(True)
    bpy.context.view_layer.objects.active = parts[0]
    bpy.ops.object.join()
    cpn = bpy.context.active_object
    cpn.name = name
    bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)
    clean_manifold_mesh(cpn)
    if col:
        move_to_collection(cpn, col)
    return cpn


def _hinge_knuckle_outline_yz():
    """(Y, Z) outline shared by both base knuckles: R7.00 arc, 4.5 mm saddle tenon, and 172 deg hard open stop heel."""
    rh = HINGE_HOLDER_R
    ts, tc = math.sin(math.radians(HINGE_STOP_DEG)), math.cos(math.radians(HINGE_STOP_DEG))

    def stop_pt(d):
        dyl = -(HINGE_Y - LID_BODY_Y_MAX) / MM
        return (HINGE_Y + (dyl * tc + d * ts) * MM, HINGE_Z + (-dyl * ts + d * tc) * MM)

    b_pt, c_pt = stop_pt(HINGE_STOP_BAND[0]), stop_pt(HINGE_STOP_BAND[1])
    zb = TUB_H + 0.04 * MM
    ty0_, ty1_ = HINGE_TENON_Y
    zt = TUB_H - HINGE_TENON_H
    pts = [(+62.8 * MM, zb + 0.35 * MM), (+62.8 * MM, HINGE_Z)]
    a_end = math.radians(-12.0)
    for i in range(49):
        ang = math.pi + (a_end - math.pi) * (i / 48.0)
        pts.append((HINGE_Y + rh * math.cos(ang), HINGE_Z + rh * math.sin(ang)))
    pts += [
        b_pt, c_pt, (HINGE_Y + 4.00 * MM, zb + 0.35 * MM),
        (ty1_, zb), (ty1_, zt + 0.40 * MM), (ty1_ - 0.40 * MM, zt),
        (ty0_ + 0.40 * MM, zt), (ty0_, zt + 0.40 * MM), (ty0_, zb),
    ]
    return pts


def _add_holder_screw(knk, tag, sx, r_cb, apex_dir):
    td_sh = add_prism_z(
        f"Cut_7a{tag}_M25Sh",
        TUB_H - HINGE_TENON_H - 0.50 * MM,
        HINGE_Z + HINGE_HOLDER_R + 1.0 * MM,
        make_teardrop_xy_pts(sx, +66.2 * MM, 1.25 * MM, apex_dir_x=apex_dir, phi_deg=42.0),
    )
    apply_exact_boolean(knk, td_sh, 'DIFFERENCE')
    td_cb = add_prism_z(
        f"Cut_7a{tag}_M25CB",
        TUB_H + HINGE_TOP_SCREW_SEAT_DZ,
        HINGE_Z + HINGE_HOLDER_R + 1.0 * MM,
        make_teardrop_xy_pts(sx, +66.2 * MM, r_cb, apex_dir_x=apex_dir, phi_deg=42.0),
    )
    apply_exact_boolean(knk, td_cb, 'DIFFERENCE')


def _glue_groove_cutters(name, x0, x1, ring_r, angles_deg, r_g=None):
    r_g = HINGE_GLUE_GROOVE_R if r_g is None else r_g
    out = []
    for k, a in enumerate(angles_deg):
        cy_g = HINGE_Y + ring_r * math.cos(math.radians(a))
        cz_g = HINGE_Z + ring_r * math.sin(math.radians(a))
        out.append(add_x_cyl(f"{name}_{k}", x0, x1, cy_g, cz_g, r_g, vertices=16))
    return out


def build_hinge_lid_barrel(mat=None, col=None):
    """`7b` lid hinge barrel (assembled frame, lid closed). Prints standing on its +X joint face (ry = +90).

    - Deep centre spine (extruded along X, vertical in print) with 2x M2 pilots for the `7c` ribbon skirt.
    - R7.00 end blocks (front flat at Y = 65.35 mm, zero cam rub through 0..172 deg) with >= 3.15 mm wall around
      the epoxy-potted click-hinge cartridge pocket (+0.35 mm offset + 4 axial keying grooves) and integral stop.
    - A Ø3.40 push-out / free-pin bore with a 33.5-degree cone lets the cartridge pin spin freely.
    - Left end block with <= 34.75-degree slope cuts + Ø5.72 pivot journal for the split hinge sleeve.
    """
    lz_split = LID_Z0 + LID_BEZEL_T
    sp_y1 = +67.36 * MM
    sp_z0 = HINGE_Z - 1.65 * MM
    _sp = CR.SPINE_POLY
    yz_spine = [
        (_sp[0][0] * MM, _sp[0][1] * MM + 0.40 * MM), (_sp[0][0] * MM + 0.40 * MM, _sp[0][1] * MM),
        (_sp[1][0] * MM - 0.40 * MM, _sp[1][1] * MM), (_sp[1][0] * MM, _sp[1][1] * MM + 0.40 * MM),
        (_sp[2][0] * MM, _sp[2][1] * MM), (_sp[3][0] * MM, _sp[3][1] * MM),
        (_sp[4][0] * MM + 0.40 * MM, _sp[4][1] * MM), (_sp[4][0] * MM, _sp[4][1] * MM - 0.40 * MM),
    ]
    hinge_lid_obj = add_prism_x("7b_Hinge_Accent_LidBarrel", -32.60 * MM, +32.60 * MM, yz_spine, mat=mat, col=col)

    yz_lid_bar = [
        (+60.15 * MM, lz_split + 0.20 * MM),
        (+60.15 * MM, lz_split + 4.50 * MM),
        (+64.90 * MM, lz_split + 4.50 * MM),
        (+66.80 * MM, HINGE_Z + HINGE_END_R * 0.94),
    ]
    a_hi = math.asin(0.94)
    a_lo = -(math.pi - math.acos((HINGE_Y - HINGE_END_FRONT_Y) / HINGE_END_R))
    for i in range(53):
        ang = a_hi + (a_lo - a_hi) * (i / 52.0)
        yz_lid_bar.append((HINGE_Y + HINGE_END_R * math.cos(ang), HINGE_Z + HINGE_END_R * math.sin(ang)))
    yz_lid_bar.append((HINGE_END_FRONT_Y, lz_split + 0.20 * MM))

    hb_right = add_prism_x("Union_7b_RightEnd", +17.52 * MM, +32.60 * MM, yz_lid_bar, mat=mat)
    apply_exact_boolean(hinge_lid_obj, hb_right, 'UNION')

    hb_left = add_prism_x("Union_7b_LeftEnd", -32.60 * MM, -17.52 * MM, yz_lid_bar, mat=mat)
    apply_exact_boolean(
        hb_left,
        add_prism_z(
            "Cut_7b_LeftWingYSlope", HINGE_Z - 7.5 * MM, lz_split + 5.5 * MM,
            [(-17.40 * MM, +66.00 * MM), (-17.40 * MM, +59.50 * MM), (-26.95 * MM, +59.50 * MM)]
        ),
        'DIFFERENCE'
    )
    apply_exact_boolean(
        hb_left,
        add_prism_y(
            "Cut_7b_LeftWingZSlope", +59.50 * MM, +69.50 * MM,
            [(-17.40 * MM, HINGE_Z + 3.90 * MM), (-26.85 * MM, lz_split + 5.30 * MM), (-17.40 * MM, lz_split + 5.30 * MM)]
        ),
        'DIFFERENCE'
    )
    apply_exact_boolean(
        hb_left,
        add_prism_z(
            "Cut_7b_LeftRearYSlope", HINGE_Z - 7.5 * MM, HINGE_Z + 7.5 * MM,
            [(-17.50 * MM, sp_y1 - 0.04 * MM), (-35.20 * MM, +79.60 * MM), (-17.50 * MM, +79.60 * MM)]
        ),
        'DIFFERENCE'
    )
    apply_exact_boolean(
        hb_left,
        add_prism_y(
            "Cut_7b_LeftBotZSlope", +65.00 * MM, +79.50 * MM,
            [(-17.40 * MM, sp_z0 + 0.35 * MM), (-17.40 * MM, HINGE_Z - 7.50 * MM), (-26.55 * MM, HINGE_Z - 7.50 * MM)]
        ),
        'DIFFERENCE'
    )
    apply_exact_boolean(hinge_lid_obj, hb_left, 'UNION')

    jr = HINGE_JOURNAL_D * 0.5 * MM
    apply_exact_boolean(hinge_lid_obj, add_x_revolved(
        "Union_7b_LeftJournal", HINGE_Y, HINGE_Z,
        [(HINGE_JOURNAL_TIP_X, jr - 0.30 * MM), (HINGE_JOURNAL_TIP_X + 0.30 * MM, jr), (-32.40 * MM, jr)],
        segs=56, mat=mat), 'UNION')

    pprof = HG.pocket_profile(HINGE_POCKET_OFFSET, clock_deg=HINGE_POCKET_CLOCK_DEG)
    apply_exact_boolean(hinge_lid_obj, add_prism_x(
        "Cut_7b_CartridgePocket", HINGE_STOP_X, +33.40 * MM,
        [(HINGE_Y + u * MM, HINGE_Z + v * MM) for (u, v) in pprof]), 'DIFFERENCE')
    for gk, ga in enumerate((50.0, 80.0, 230.0, 260.0)):
        a_g = math.radians(HINGE_POCKET_CLOCK_DEG + ga)
        r_g0 = (HG.POCKET_R_BASE + HINGE_POCKET_OFFSET) * MM
        apply_exact_boolean(hinge_lid_obj, add_x_cyl(
            f"Cut_7b_GlueGroove_{gk}", HINGE_STOP_X + 0.40 * MM, +32.70 * MM,
            HINGE_Y + r_g0 * math.cos(a_g), HINGE_Z + r_g0 * math.sin(a_g), HINGE_GLUE_GROOVE_R, vertices=16),
            'DIFFERENCE')
    apply_exact_boolean(
        hinge_lid_obj,
        add_x_revolved(
            "Cut_7b_IntegralStopConeAndPushHole", HINGE_Y, HINGE_Z,
            [
                (+17.20 * MM,                  1.70 * MM),
                (HINGE_STOP_X - 1.89 * MM, 1.70 * MM),
                (HINGE_STOP_X + 0.02 * MM, 2.95 * MM),
                (HINGE_STOP_X + 0.60 * MM, 2.95 * MM),
            ],
            segs=56,
        ),
        'DIFFERENCE',
    )

    for ctag, cx_m in (("L", CR.SCREW7C_X[0] * MM), ("R", CR.SCREW7C_X[1] * MM)):
        cap_pil = add_prism_z(
            f"Cut_7b_SpineM2Pilot_{ctag}", CR.SPINE_BOX[2] * MM - 0.10 * MM, 35.30 * MM + DZ_TUB,
            make_teardrop_xy_pts(cx_m, CR.SCREW7C_Y * MM, 0.80 * MM, apex_dir_x=-1.0, phi_deg=56.0))
        apply_exact_boolean(hinge_lid_obj, cap_pil, 'DIFFERENCE')

    # 2x supportless teardrop M2.5 mounting holes in `7b`'s left & right tenon wings
    for htag, hx_m in (("L", -28.80 * MM), ("R", +26.20 * MM)):
        td_sh = add_prism_z(
            f"Cut_7b_M25Sh_{htag}", lz_split - 0.5 * MM, lz_split + 5.20 * MM,
            make_teardrop_xy_pts(hx_m, +62.10 * MM, 1.25 * MM, apex_dir_x=-1.0, phi_deg=56.0))
        apply_exact_boolean(hinge_lid_obj, td_sh, 'DIFFERENCE')
        td_cb = add_prism_z(
            f"Cut_7b_M25CB_{htag}", lz_split - 0.5 * MM, lz_split + 1.85 * MM,
            make_teardrop_xy_pts(hx_m, +62.10 * MM, 1.75 * MM, apex_dir_x=-1.0, phi_deg=56.0))
        apply_exact_boolean(hinge_lid_obj, td_cb, 'DIFFERENCE')

    clean_manifold_mesh(hinge_lid_obj, collapse_deg_tris=False)
    return hinge_lid_obj


def build_hinge_knuckle_right(clock_deg, mat=None, add_zero_notch=False):
    """Right-hand `7a` knuckle with epoxy-potting key-block socket, 4 shear grooves, axial vent, 4.5 mm tenon, and 172 deg stop."""
    sdeg = HINGE_POCKET_CLOCK_DEG + clock_deg
    name = "7a_Right_Knuckle" if not add_zero_notch else "7a_Right_Knuckle_0deg"
    knk = add_prism_x(name, +33.0 * MM, +42.2 * MM, _hinge_knuckle_outline_yz(), mat=mat)
    toe_r = add_prism_z(
        f"Union_{name}_AntiPryToe", TUB_H + 0.50 * MM, BASE_H - DECK_ROOF_T - 0.15 * MM,
        [(+42.20 * MM, +62.80 * MM), (+42.20 * MM, +63.60 * MM), (+33.00 * MM, +63.60 * MM),
         (+33.00 * MM, +60.00 * MM), (+39.40 * MM, +60.00 * MM)],
        mat=mat
    )
    apply_exact_boolean(knk, toe_r, 'UNION')
    kprof = HG.socket_profile(
        HINGE_KEY_AF, HINGE_KEY_ROUND_D,
        HG.KEY_WASHER_D + (HINGE_KEY_ROUND_D - HG.KEY_ROUND_D), clock_deg=sdeg
    )
    x_floor = HINGE_KEY_FLOOR_X + HINGE_KEY_EPOXY_FLOOR
    apply_exact_boolean(knk, add_prism_x(
        f"Cut_{name}_KeySocket", +32.50 * MM, x_floor,
        [(HINGE_Y + u * MM, HINGE_Z + v * MM) for (u, v) in kprof]), 'DIFFERENCE')
    apply_exact_boolean(knk, add_x_cyl(
        f"Cut_{name}_KeyScrewRelief", x_floor - 0.05 * MM, x_floor + HG.KEY_SCREW_RELIEF_T * MM,
        HINGE_Y, HINGE_Z, HG.KEY_SCREW_RELIEF_D * 0.5 * MM, vertices=32), 'DIFFERENCE')
    apply_exact_boolean(knk, add_x_cyl(
        f"Cut_{name}_KeyMouthRelief", +32.50 * MM, +33.00 * MM + HINGE_KEY_MOUTH_RELIEF,
        HINGE_Y, HINGE_Z, HINGE_KEY_MOUTH_R, vertices=56), 'DIFFERENCE')
    apply_exact_boolean(knk, add_x_cyl(
        f"Cut_{name}_EpoxyVent", x_floor - 0.10 * MM, +42.70 * MM,
        HINGE_Y, HINGE_Z, 0.80 * MM, vertices=20), 'DIFFERENCE')
    r_rnd, h_af = HINGE_KEY_ROUND_D * 0.5, HINGE_KEY_AF * 0.5
    for gc in _glue_groove_cutters(
        f"Cut_{name}_GlueGrooveRound", +33.30 * MM, x_floor - 0.25 * MM,
        r_rnd * MM, [sdeg + 90.0 - 28.0, sdeg + 90.0 + 28.0]
    ):
        apply_exact_boolean(knk, gc, 'DIFFERENCE')
    for gc in _glue_groove_cutters(
        f"Cut_{name}_GlueGrooveFlat", +33.30 * MM, x_floor - 0.25 * MM,
        h_af * MM, [sdeg + 0.0, sdeg + 180.0], r_g=0.40 * MM
    ):
        apply_exact_boolean(knk, gc, 'DIFFERENCE')
    _add_holder_screw(knk, "R0" if add_zero_notch else "R", +38.10 * MM, 1.72 * MM, -1.0)
    if add_zero_notch:
        apply_exact_boolean(knk, add_prism_x(
            f"Cut_{name}_ZeroIDNotch", +34.5 * MM, +40.5 * MM,
            [(+62.40 * MM, HINGE_Z - 2.10 * MM), (+63.45 * MM, HINGE_Z - 1.30 * MM), (+62.40 * MM, HINGE_Z - 0.50 * MM)]),
            'DIFFERENCE')
    clean_manifold_mesh(knk, collapse_deg_tris=False)
    return knk


def build_hinge_knuckle_left(mat=None):
    """Left-hand `7a` knuckle with split-sleeve pivot bore, 4.5 mm tenon, and 172 deg open stop."""
    knk = add_prism_x("7a_Left_Knuckle", -42.2 * MM, -33.0 * MM, _hinge_knuckle_outline_yz(), mat=mat)
    toe_l = add_prism_z(
        "Union_7aL_AntiPryToe", TUB_H + 0.50 * MM, BASE_H - DECK_ROOF_T - 0.15 * MM,
        [(-42.20 * MM, +62.80 * MM), (-39.40 * MM, +60.00 * MM), (-34.60 * MM, +60.00 * MM),
         (-34.60 * MM, +63.60 * MM), (-42.20 * MM, +63.60 * MM)],
        mat=mat
    )
    apply_exact_boolean(knk, toe_l, 'UNION')
    bore_r = (HINGE_SLEEVE_BORE_D if HINGE_LEFT_SLEEVE else HINGE_JOURNAL_D + 2.0 * HINGE_JOURNAL_CLR) * 0.5 * MM
    apply_exact_boolean(knk, add_x_revolved(
        "Cut_7aL_PivotBore", HINGE_Y, HINGE_Z,
        [(HINGE_L_BORE_FLOOR_X, bore_r), (-33.30 * MM, bore_r), (-33.00 * MM, bore_r + 0.30 * MM), (-32.50 * MM, bore_r + 0.30 * MM)],
        segs=56), 'DIFFERENCE')
    _add_holder_screw(knk, "L", -39.50 * MM, 1.85 * MM, +1.0)
    clean_manifold_mesh(knk, collapse_deg_tris=False)
    return knk


def run_hinge_coupon_only(out_dir):
    """`--coupon-only`: build and export just optional/00_hinge_fit_coupon.stl (print orientation)."""
    bpy.ops.wm.read_factory_settings(use_empty=True)
    mat = bpy.data.materials.new("HingeCouponPLA")
    mat.diffuse_color = (0.80, 0.35, 0.22, 1.0)
    cpn = build_hinge_fit_coupon(mat=mat, place_xy=HINGE_COUPON_XY)   # same spot as in the full scene -> identical mesh
    orient_on_bed(cpn)
    path = os.path.join(out_dir, "stl", "optional", "00_hinge_fit_coupon.stl")
    export_single_stl(cpn, path)
    print("[coupon]", path, json.dumps(mesh_print_stats(cpn)))


def create_gemmadex_scene():
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene

    scene.render.engine = 'CYCLES'
    scene.cycles.samples = 48
    scene.cycles.adaptive_threshold = 0.022
    scene.cycles.max_bounces = 6
    scene.cycles.diffuse_bounces = 3
    scene.cycles.glossy_bounces = 3
    scene.cycles.transmission_bounces = 4
    scene.cycles.use_denoising = True
    try:
        cprefs = bpy.context.preferences.addons['cycles'].preferences
        for compute_type in ('METAL', 'CUDA', 'OPTIX'):
            try:
                cprefs.compute_device_type = compute_type
                devs = cprefs.get_devices_for_type(compute_type)
                if devs:
                    for d in devs:
                        d.use = True
                    scene.cycles.device = 'GPU'
                    break
            except Exception:
                continue
    except Exception:
        pass

    scene.render.resolution_x = 1600
    scene.render.resolution_y = 1200
    scene.render.film_transparent = False

    if scene.world is None:
        scene.world = bpy.data.worlds.new("StudioWorld")
    bg = scene.world.node_tree.nodes.get("Background")
    if bg:
        bg.inputs[0].default_value = (0.015, 0.015, 0.018, 1.0)
        bg.inputs[1].default_value = 0.28

    scene.view_settings.view_transform = 'AgX'
    scene.view_settings.exposure = -0.08
    try:
        scene.view_settings.look = 'AgX - Medium High Contrast'
    except Exception:
        pass

    col_shell = get_or_create_collection("1_Printable_Enclosure")
    col_hw = get_or_create_collection("2_Internal_Real_Hardware")
    col_ui = get_or_create_collection("3_Active_Displays_HUD")
    col_studio = get_or_create_collection("4_Studio_Lights_Cameras")

    def make_pbr(name, rgb, roughness=0.44, metallic=0.0, alpha=1.0, emission=None, em_strength=0.0, sss=0.0, spec_ior=None):
        mat = bpy.data.materials.new(name=name)
        bsdf = mat.node_tree.nodes.get("Principled BSDF")
        bsdf.inputs["Base Color"].default_value = (*rgb[:3], 1.0)
        bsdf.inputs["Roughness"].default_value = roughness
        bsdf.inputs["Metallic"].default_value = metallic
        if spec_ior is not None and "Specular IOR Level" in bsdf.inputs:
            bsdf.inputs["Specular IOR Level"].default_value = spec_ior
        if sss > 0 and "Subsurface Weight" in bsdf.inputs:
            bsdf.inputs["Subsurface Weight"].default_value = sss
        if alpha < 1.0:
            bsdf.inputs["Alpha"].default_value = alpha
        if emission and em_strength > 0:
            bsdf.inputs["Emission Color"].default_value = (*emission, 1.0)
            bsdf.inputs["Emission Strength"].default_value = em_strength
        return mat

    cw0 = COLORWAYS["field_putty"]
    mats = {
        "tub":       make_pbr("Mat_Tub", *cw0["tub"]),
        "deck":      make_pbr("Mat_Deck", *cw0["deck"]),
        "lid_back":  make_pbr("Mat_LidBack", *cw0["lid_back"]),
        "bezel":     make_pbr("Mat_Bezel", *cw0["bezel"]),
        "hinge":     make_pbr("Mat_HingeAccent", *cw0["hinge"]),
        "dpad":      make_pbr("Mat_DPad", *cw0["dpad"]),
        "pill":      make_pbr("Mat_Pill", *cw0["pill"]),
        "btn_south":     make_pbr("Mat_BtnSouth", *cw0["btn_south"]),
        "btn_east":     make_pbr("Mat_BtnEast", *cw0["btn_east"]),
        "btn_north":     make_pbr("Mat_BtnNorth", *cw0["btn_north"]),
        "btn_west":     make_pbr("Mat_BtnWest", *cw0["btn_west"]),
        "cam_ring":  make_pbr("Mat_CamRing", *cw0["cam_ring"]),
        "indicator": make_pbr("Mat_Indicator", cw0["indicator"][0], roughness=0.28, emission=cw0["indicator"][1], em_strength=2.6, sss=0.5),
        "diffuser":  make_pbr("Mat_JewelDiffuser", (0.94, 0.93, 0.90), roughness=0.26, alpha=0.55, sss=0.45),
        "bumper":    make_pbr("Mat_SiliconeBumper", (0.11, 0.12, 0.13), roughness=0.68),
        "ghost":     make_pbr("Mat_XRayGhost", (0.82, 0.80, 0.76), roughness=0.18, alpha=0.15),
    }

    mat_pi_pcb = make_pbr("Pi5_Green_PCB", (0.04, 0.24, 0.10), roughness=0.38)
    mat_proto_pcb = make_pbr("Proto_WhiteGold_PCB", (0.88, 0.86, 0.80), roughness=0.36)
    mat_adafruit_blk = make_pbr("Adafruit_MatteBlack_PCB", (0.04, 0.04, 0.045), roughness=0.42)
    mat_amp_blue = make_pbr("Adafruit_MAX98357A_BluePCB", (0.04, 0.16, 0.48), roughness=0.38)
    mat_acoustic_mesh = make_pbr("Mat_AcousticMesh", (0.008, 0.008, 0.010), roughness=0.82, spec_ior=0.05)
    mat_pololu_teal = make_pbr("Pololu_Teal_PCB", (0.03, 0.34, 0.30), roughness=0.38)
    mat_cooler_alu = make_pbr("ActiveCooler_Alu", (0.78, 0.80, 0.83), roughness=0.25, metallic=0.90)
    mat_steel = make_pbr("Stainless_Fastener", (0.76, 0.78, 0.81), roughness=0.20, metallic=0.92)
    mat_dark_screw = make_pbr("BlackOxide_Screw", (0.10, 0.11, 0.12), roughness=0.28, metallic=0.86)
    mat_brass = make_pbr("Brass_HeatSet_Insert", (0.85, 0.64, 0.20), roughness=0.24, metallic=0.94)
    mat_batt_blue = make_pbr("Adafruit5035_Blue", (0.07, 0.34, 0.76), roughness=0.32)
    mat_wago_clear = make_pbr("WAGO221_Clear", (0.86, 0.88, 0.90), roughness=0.18, alpha=0.55)
    mat_wago_orange = make_pbr("WAGO221_Orange", (0.92, 0.27, 0.03), roughness=0.34)
    mat_fpc = make_pbr("Kapton_FPC", (0.80, 0.46, 0.06), roughness=0.30)
    mat_fpc_dark = make_pbr("Black_Shielded_FPC", (0.10, 0.105, 0.12), roughness=0.34)
    mat_spi_harness = make_pbr("Silicone_SPI_Harness", (0.14, 0.46, 0.82), roughness=0.40)
    mat_wire_red = make_pbr("Wire_18AWG_Red_Pos", (0.82, 0.07, 0.05), roughness=0.38)
    mat_wire_blk = make_pbr("Wire_18AWG_Black_GND", (0.06, 0.06, 0.07), roughness=0.42)
    mat_wire_yel = make_pbr("Wire_5V_Regulated_Gold", (0.92, 0.68, 0.06), roughness=0.38)
    mat_wire_org = make_pbr("Wire_EN_Switch_Orange", (0.95, 0.36, 0.04), roughness=0.38)
    mat_wire_grn = make_pbr("Wire_GPIO_Green", (0.12, 0.68, 0.30), roughness=0.40)
    mat_wire_pur = make_pbr("Wire_I2S_Purple", (0.52, 0.22, 0.82), roughness=0.40)
    mat_usb_blue = make_pbr("USB3_Blue", (0.04, 0.32, 0.78), roughness=0.32)
    mat_usb_blk = make_pbr("Black_USBDrive", (0.07, 0.07, 0.08), roughness=0.35)
    mat_lcd_glass = make_pbr("IPS_DarkGlass", (0.005, 0.007, 0.009), roughness=0.08, spec_ior=0.14)
    mat_lens_glass = make_pbr("Sapphire_Camera_Glass", (0.008, 0.016, 0.035), roughness=0.04, metallic=0.15)
    mat_hud_emerald = make_pbr("HUD_Emerald", (0.18, 0.92, 0.62), roughness=0.2, emission=(0.18, 0.92, 0.62), em_strength=2.6)
    mat_hud_amber = make_pbr("HUD_Amber", (1.0, 0.68, 0.20), roughness=0.2, emission=(1.0, 0.68, 0.20), em_strength=2.4)
    mat_hud_cyan = make_pbr("HUD_Cyan", (0.22, 0.78, 1.0), roughness=0.2, emission=(0.22, 0.78, 1.0), em_strength=2.2)
    mat_sharp_paper = make_pbr("Sharp_Memory_Silver", (0.68, 0.71, 0.66), roughness=0.24, metallic=0.18)
    mat_sharp_ink = make_pbr("Sharp_Memory_Ink", (0.04, 0.05, 0.045), roughness=0.34)

    screw_schedule = []

    def add_fastener_visual(
        tag, cx, cy, z_head_lo, z_head_hi, r_head, mat_sc, col,
        driver_dir_z, stage, spec_label, insert_z=None, r_insert=None, parent_lid=False
    ):
        """Models a physical screw head (and optional brass insert ring) + logs it in the screw schedule of the build report."""
        sc = add_cyl(f"HW_Screw_{tag}", cx, cy, z_head_lo, z_head_hi, r_head, mat=mat_sc, col=col, vertices=24)
        ins = None
        if insert_z is not None and r_insert is not None:
            ins = add_cyl(f"HW_Insert_{tag}", cx, cy, insert_z[0], insert_z[1], r_insert, mat=mat_brass, col=col, vertices=24)
        screw_schedule.append({
            "id": tag,
            "spec": spec_label,
            "stage": stage,
            "xy_mm": [round(cx * 1000.0, 2), round(cy * 1000.0, 2)],
            "head_z_mm": [round(min(z_head_lo, z_head_hi) * 1000.0, 2), round(max(z_head_lo, z_head_hi) * 1000.0, 2)],
            "driver_dir_z": driver_dir_z,  # +1 means tool approaches from +Z; -1 means tool approaches from -Z
            "parent_lid": parent_lid,
        })
        return sc, ins

    # STL 0b: 12x12x7.30 mm switch + snap-on cap click-feel and height fit coupon (`0_Button_73mm_Fit_Coupon`).
    # Two halves joined by a snip-off sprue (1 island, no overhang). They copy the `5i` cradle pocket and the deck well:
    # pocket floor, switch stop, 4 corner bosses and the open solder / wire relief troughs under the gull-wing leads.
    cpb_lx, cpb_rx, cpb_y = +121.5 * MM, +151.5 * MM, +48.0 * MM
    coupon_73 = add_box("0_Button_73mm_Fit_Coupon", cpb_lx - 13.5 * MM, cpb_lx + 13.5 * MM, cpb_y - 13.8 * MM, cpb_y + 13.8 * MM, 0.0, 2.55 * MM, mat=mats["deck"], col=col_shell, bevel=1.6 * MM, bevel_xy_only=True)
    for sx_cpb in (-1, 1):
        for sy_cpb in (-1, 1):
            add_crush_rib_boss(coupon_73, f"Cpb73_M25_{sx_cpb}_{sy_cpb}", cpb_lx + sx_cpb * 9.60 * MM, cpb_y + sy_cpb * 9.80 * MM, 2.55 * MM, 7.52 * MM, 2.95 * MM, 1.18 * MM, 0.88 * MM, 5.20 * MM, flare=0.80 * MM, flare_h=0.90 * MM)
    apply_boolean(coupon_73, add_box("Union_Cpb73_SwStop", cpb_lx - 6.10 * MM, cpb_lx + 6.10 * MM, cpb_y - 6.10 * MM, cpb_y + 6.10 * MM, 2.15 * MM, 5.65 * MM, mat=mats["deck"]), 'UNION')
    cpb_well = add_revolved_profile_z(
        "Cut_Cpb73_Well", cpb_lx, cpb_y,
        [
            (-0.80 * MM, BTN_WELL_R),
            ( 0.30 * MM, BTN_WELL_R),
            ( 1.30 * MM, 7.28 * MM),
            ( 8.00 * MM, 7.28 * MM),
        ],
        segs=48
    )
    apply_boolean(coupon_73, cpb_well, 'DIFFERENCE')
    cpb_base = add_box("Union_Cpb73_Base", cpb_rx - 13.5 * MM, cpb_rx + 13.5 * MM, cpb_y - 13.8 * MM, cpb_y + 13.8 * MM, 0.0, 4.45 * MM, mat=mats["hinge"], bevel=1.6 * MM, bevel_xy_only=True)
    apply_boolean(cpb_base, add_box("Cut_Cpb73_SwPocket", cpb_rx - SW12_POCKET_HALF, cpb_rx + SW12_POCKET_HALF, cpb_y - SW12_POCKET_HALF, cpb_y + SW12_POCKET_HALF, 0.96 * MM, 5.20 * MM), 'DIFFERENCE')
    # 4-sided `6.70 mm`-wide x `±8.28 mm` SMD gull-wing channels + through-open solder/28AWG-wire relief troughs outside the 4 corner 2.7x2.7mm pads & 5.2x5.2mm center pad!
    apply_boolean(cpb_base, add_box("Cut_Cpb73_SMD_X", cpb_rx - 8.28 * MM, cpb_rx + 8.28 * MM, cpb_y - 3.35 * MM, cpb_y + 3.35 * MM, 0.96 * MM, 5.20 * MM), 'DIFFERENCE')
    apply_boolean(cpb_base, add_box("Cut_Cpb73_SMD_Y", cpb_rx - 3.35 * MM, cpb_rx + 3.35 * MM, cpb_y - 8.28 * MM, cpb_y + 8.28 * MM, 0.96 * MM, 5.20 * MM), 'DIFFERENCE')
    for sx_t in (-1, 1):
        x0_t = cpb_rx - 8.28 * MM if sx_t < 0 else cpb_rx + 4.65 * MM
        x1_t = cpb_rx - 4.65 * MM if sx_t < 0 else cpb_rx + 8.28 * MM
        apply_boolean(cpb_base, add_box(f"Cut_Cpb73_SMDTroughX_{sx_t}", x0_t, x1_t, cpb_y - 3.35 * MM, cpb_y + 3.35 * MM, -0.50 * MM, 5.20 * MM), 'DIFFERENCE')
        y0_t = cpb_y - 8.28 * MM if sx_t < 0 else cpb_y + 4.65 * MM
        y1_t = cpb_y - 4.65 * MM if sx_t < 0 else cpb_y + 8.28 * MM
        apply_boolean(cpb_base, add_box(f"Cut_Cpb73_SMDTroughY_{sx_t}", cpb_rx - 3.35 * MM, cpb_rx + 3.35 * MM, y0_t, y1_t, -0.50 * MM, 5.20 * MM), 'DIFFERENCE')
    for lx_c, ly_c in (
        (-6.25 * MM, -2.50 * MM), (-6.25 * MM, +2.50 * MM), (+6.25 * MM, -2.50 * MM), (+6.25 * MM, +2.50 * MM),
        (-2.50 * MM, -6.25 * MM), (-2.50 * MM, +6.25 * MM), (+2.50 * MM, -6.25 * MM), (+2.50 * MM, +6.25 * MM),
    ):
        apply_boolean(cpb_base, add_cyl(f"Cut_Cpb73_Leg_{lx_c*1000:.1f}_{ly_c*1000:.1f}", cpb_rx + lx_c, cpb_y + ly_c, -0.80 * MM, 5.20 * MM, 0.88 * MM, vertices=16), 'DIFFERENCE')
    for sx_cpb in (-1, 1):
        for sy_cpb in (-1, 1):
            apply_boolean(cpb_base, add_cyl(f"Union_Cpb73_BossCollar_{sx_cpb}_{sy_cpb}", cpb_rx + sx_cpb * 9.60 * MM, cpb_y + sy_cpb * 9.80 * MM, 0.0, 0.96 * MM, 3.20 * MM, mat=mats["hinge"], vertices=28), 'UNION')
            apply_boolean(cpb_base, add_cyl(f"Cut_Cpb73_BossSeat_{sx_cpb}_{sy_cpb}", cpb_rx + sx_cpb * 9.60 * MM, cpb_y + sy_cpb * 9.80 * MM, 2.60 * MM, 5.20 * MM, 3.08 * MM, vertices=28), 'DIFFERENCE')
            apply_boolean(cpb_base, add_cyl(f"Cut_Cpb73_M25_{sx_cpb}_{sy_cpb}", cpb_rx + sx_cpb * 9.60 * MM, cpb_y + sy_cpb * 9.80 * MM, -0.80 * MM, 5.20 * MM, 1.32 * MM, vertices=24), 'DIFFERENCE')
    cpb_sprue = add_box("Union_Cpb73_Sprue", cpb_lx + 12.8 * MM, cpb_rx - 12.8 * MM, cpb_y - 1.40 * MM, cpb_y + 1.40 * MM, 0.0, 0.64 * MM, mat=mats["deck"])
    apply_boolean(coupon_73, cpb_sprue, 'UNION')
    apply_boolean(coupon_73, cpb_base, 'UNION')
    clean_manifold_mesh(coupon_73)
    coupon_73.hide_render = True

    # STL 0c: 14-Minute 2-Piece Snap-Fit & Perimeter Registration Tongue Test Coupon (`0_Snap_Fit_Coupon`, 38.0 x 24.0 x 12.85 mm, 2 islands)
    #   - Island 1 (South, upright Tub rim slice): 2.20 mm wall + 0.22 mm flush-seam chamfer + 8.0 mm blind catch pocket (1.52 mm back wall, 32.9-deg ledge) + pry notch.
    #   - Island 2 (North, upside-down Deck rim slice): flush wall + 1.35 mm perimeter registration tongue (0.18 mm clearance, 45-deg lead-in) + 7.0 mm PLA cantilever latch (L=9.00 mm, t=1.28 mm, u=0.55 mm undercut, 1.30% strain).
    cps_x, cps_y = +136.0 * MM, -48.0 * MM
    cps_w = 38.0 * MM
    # Island 1: Tub receiver half (Y = cps_y - 12.0 .. cps_y - 0.5 mm, Z = 0.0 .. 9.60 mm; outer wall at y0 = cps_y - 12.0 mm)
    y_tub0 = cps_y - 12.0 * MM
    cps_tub = add_prism_x(
        "0_Snap_Fit_Coupon", cps_x - cps_w * 0.5, cps_x + cps_w * 0.5,
        [
            (y_tub0,                      0.0),
            (cps_y - 0.50 * MM,           0.0),
            (cps_y - 0.50 * MM,           2.00 * MM),
            (y_tub0 + WALL,               2.00 * MM),
            (y_tub0 + WALL,               9.60 * MM),
            (y_tub0 + SEAM_CHAMFER,       9.60 * MM),
            (y_tub0,                      9.60 * MM - SEAM_CHAMFER),
        ],
        mat=mats["tub"], col=col_shell
    )
    # Blind internal catch pocket on Island 1 (center X = cps_x +- 4.00 mm, Z = 0.65 .. 3.60 mm = tub Z 14.65 .. 17.60 mm)
    apply_boolean(
        cps_tub,
        add_prism_x(
            "Cut_CpsTub_Pocket", cps_x - 4.00 * MM, cps_x + 4.00 * MM,
            [
                (y_tub0 + WALL + 0.30 * MM,          0.65 * MM),
                (y_tub0 + SNAP_POCKET_BACK_INSET,    1.65 * MM),
                (y_tub0 + SNAP_POCKET_BACK_INSET,    2.55 * MM),
                (y_tub0 + WALL + 0.30 * MM,          3.75 * MM),
            ]
        ),
        'DIFFERENCE'
    )
    # Pry notch on Island 1 (X = cps_x + 9.0 .. +15.0 mm, Z = 8.20 .. 9.60 mm, <=31-deg slope)
    apply_boolean(
        cps_tub,
        add_prism_x(
            "Cut_CpsTub_Pry", cps_x + 9.00 * MM, cps_x + 15.00 * MM,
            [
                (y_tub0 - 0.30 * MM,        8.20 * MM),
                (y_tub0 + 0.80 * MM,        9.60 * MM),
                (y_tub0 + 0.80 * MM,        9.90 * MM),
                (y_tub0 - 0.30 * MM,        9.90 * MM),
            ]
        ),
        'DIFFERENCE'
    )
    # Island 2: Upside-down Deck latch + tongue half (Y = cps_y + 0.50 .. cps_y + 12.00 mm; outer wall at y1 = cps_y + 12.00 mm, seam at Z_print = 4.20 mm)
    y_dck1 = cps_y + 12.0 * MM
    z_seam_p = 4.20 * MM
    cps_deck = add_prism_x(
        "Union_CpsDeck_Body", cps_x - cps_w * 0.5, cps_x + cps_w * 0.5,
        [
            (cps_y + 0.50 * MM,                            0.0),
            (y_dck1,                                       0.0),
            (y_dck1,                                       z_seam_p - SEAM_CHAMFER),
            (y_dck1 - SEAM_CHAMFER,                        z_seam_p),
            (y_dck1 - SNAP_TONGUE_OUT_INSET,               z_seam_p),
            (y_dck1 - SNAP_TONGUE_OUT_INSET,               z_seam_p + SNAP_TONGUE_DROP - SNAP_TONGUE_LEAD),
            (y_dck1 - SNAP_TONGUE_OUT_INSET - SNAP_TONGUE_LEAD, z_seam_p + SNAP_TONGUE_DROP),
            (y_dck1 - SNAP_TONGUE_IN_INSET,                z_seam_p + SNAP_TONGUE_DROP),
            (y_dck1 - SNAP_TONGUE_IN_INSET,                z_seam_p),
            (y_dck1 - (WALL + STEP_INSET),                 z_seam_p - 0.70 * MM),
            (y_dck1 - (WALL + STEP_INSET),                 1.85 * MM),
            (cps_y + 0.50 * MM,                            1.85 * MM),
        ],
        mat=mats["deck"]
    )
    # Cut 8.20 mm tongue isolation window + root V-relief groove at center of Island 2
    apply_boolean(
        cps_deck,
        add_box("Cut_CpsDeck_TongueGap", cps_x - 4.10 * MM, cps_x + 4.10 * MM,
                y_dck1 - SNAP_TONGUE_IN_INSET - 0.40 * MM, y_dck1 - SNAP_TONGUE_OUT_INSET + 0.05 * MM,
                z_seam_p, z_seam_p + SNAP_TONGUE_DROP + 0.50 * MM),
        'DIFFERENCE'
    )
    apply_boolean(
        cps_deck,
        add_prism_x(
            "Cut_CpsDeck_RootGroove", cps_x - 4.10 * MM, cps_x + 4.10 * MM,
            [
                (y_dck1 - 1.965 * MM, z_seam_p - 1.60 * MM),
                (y_dck1 - 1.55 * MM,  z_seam_p - 0.45 * MM),
                (y_dck1 - 1.55 * MM,  z_seam_p + 0.20 * MM),
                (y_dck1 - 2.38 * MM,  z_seam_p + 0.20 * MM),
                (y_dck1 - 2.38 * MM,  z_seam_p - 0.45 * MM),
            ]
        ),
        'DIFFERENCE'
    )
    # Matching pry notch on Island 2 (X = cps_x + 9.0 .. +15.0 mm, Z = z_seam_p - 1.40 .. z_seam_p)
    apply_boolean(
        cps_deck,
        add_prism_x(
            "Cut_CpsDeck_Pry", cps_x + 9.00 * MM, cps_x + 15.00 * MM,
            [
                (y_dck1 + 0.30 * MM,  z_seam_p - 1.40 * MM),
                (y_dck1 - 0.80 * MM,  z_seam_p),
                (y_dck1 - 0.80 * MM,  z_seam_p + 0.40 * MM),
                (y_dck1 + 0.30 * MM,  z_seam_p + 0.40 * MM),
            ]
        ),
        'DIFFERENCE'
    )
    # Union 7.00 mm PLA cantilever snap latch on Island 2 (Z_root = z_seam_p - 1.60 = 2.60 mm -> Z_apex = 11.60 mm, Z_tip = 12.85 mm; L = 9.00 mm!)
    cps_latch = add_prism_x(
        "Union_CpsDeck_Latch", cps_x - SNAP_LATCH_W * 0.5, cps_x + SNAP_LATCH_W * 0.5,
        [
            (y_dck1 - 2.38 * MM,  z_seam_p - 2.80 * MM),
            (y_dck1 - 2.80 * MM,  z_seam_p - 2.80 * MM),
            (y_dck1 - 3.66 * MM,  z_seam_p - 1.40 * MM),
            (y_dck1 - 3.66 * MM,  z_seam_p + 8.25 * MM),
            (y_dck1 - 3.26 * MM,  z_seam_p + 8.65 * MM),
            (y_dck1 - 2.55 * MM,  z_seam_p + 8.65 * MM),
            (y_dck1 - 1.65 * MM,  z_seam_p + 7.75 * MM),
            (y_dck1 - 1.65 * MM,  z_seam_p + 7.40 * MM),
            (y_dck1 - 2.38 * MM,  z_seam_p + 6.30 * MM),
            (y_dck1 - 2.38 * MM,  z_seam_p - 1.60 * MM),
        ],
        mat=mats["deck"]
    )
    apply_boolean(cps_deck, cps_latch, 'UNION')
    apply_boolean(cps_tub, cps_deck, 'UNION')
    clean_manifold_mesh(cps_tub)
    coupon_snap = cps_tub
    coupon_snap.hide_render = True

    # --- HELPER: BUILD SNAP-FIT LATCHES & CATCH POCKETS ALONG W / E / S WALLS ---
    def add_wall_prism_inset(name, side, c_along, span_along, inset_z_pts, mat=None):
        """Extrudes a 2D `(inset_from_outer_skin, z)` polygon along wall `side` ('W', 'E', 'S') centered at `c_along`."""
        s0, s1 = c_along - span_along * 0.5, c_along + span_along * 0.5
        if side == "W":
            pts = [(-W * 0.5 + ins, z) for (ins, z) in inset_z_pts]
            return add_prism_y(name, s0, s1, pts, mat=mat)
        elif side == "E":
            pts = [(+W * 0.5 - ins, z) for (ins, z) in inset_z_pts]
            return add_prism_y(name, s0, s1, pts, mat=mat)
        elif side == "S":
            pts = [(-D * 0.5 + ins, z) for (ins, z) in inset_z_pts]
            return add_prism_x(name, s0, s1, pts, mat=mat)
        raise ValueError(f"Unknown wall side: {side}")

    # =========================================================================
    # STL 1: SMOOTH SUPPORTLESS PEBBLE LOWER TUB SHELL (`1_Bottom_Tub_Shell`)
    # =========================================================================
    tub_z_profile = supportless_pebble_fillet_z_insets(0.0, TUB_H - SEAM_CHAMFER, h_bot=H_PEBBLE_BOT, h_top=0.0, base_inset=0.0, max_deg=34.0, segs=12) + [
        (TUB_H, SEAM_CHAMFER),
    ]
    tub = add_rounded_rect_loft_z(
        "1_Bottom_Tub_Shell",
        -W * 0.5, W * 0.5, -D * 0.5, D * 0.5,
        r_corner=R_CORNER, z_insets=tub_z_profile, segs_corner=16,
        mat=mats["tub"], col=col_shell
    )
    cav_profile = supportless_pebble_fillet_z_insets(FLOOR_T, TUB_H + 1.2 * MM, h_bot=2.2 * MM, h_top=0.0, base_inset=0.0, max_deg=34.0, segs=6)
    cav_tub = add_rounded_rect_loft_z(
        "Cut_Tub_Interior",
        -W * 0.5 + WALL, W * 0.5 - WALL, -D * 0.5 + WALL, D * 0.5 - WALL,
        r_corner=R_CORNER - WALL, z_insets=cav_profile, segs_corner=12
    )
    apply_boolean(tub, cav_tub, 'DIFFERENCE')

    # Open-top SEALED internal bay on the right wall (+X) for the Pi 5 USB-A / RJ45 faces + a Samsung FIT Plus that
    # lives 100% INSIDE (`Y = +4.0 .. +44.20` -> +1.80 mm north of FIT Plus Y<=42.40 so the East-North snap latch at Y=+49.50 sits
    # in a full 2.20 mm wall; `X = +32.0 .. +51.75` -> >=1.22 mm unbroken outer wall to +53.00).
    usb_nose_pocket = add_prism_y(
        "Cut_Tub_InternalUSBPocket", +4.0 * MM, +44.20 * MM,
        [
            (+32.0 * MM,       3.10 * MM),
            (+50.30 * MM,      3.10 * MM),
            (+51.12 * MM,      3.15 * MM),
            (+51.46 * MM,      4.05 * MM),
            (TUB_USB_BAY_X1,   5.40 * MM),
            (TUB_USB_BAY_X1,   TUB_H + 1.0 * MM),
            (+32.0 * MM,       TUB_H + 1.0 * MM),
        ]
    )
    apply_boolean(tub, usb_nose_pocket, 'DIFFERENCE')

    # Profile-hugging supportless left-wall inner microSD clearance pocket (`Y = +23.0 .. +41.5 mm`):
    #   Follows `x_inner(z) = -x_outer(z) + 1.28 mm` up the R5.4 bottom pebble curve (capped at `-51.50 mm`) + 32.5-deg supportless
    #   ceiling ramp (`0.00 mm^2` >55-deg overhang) -> keeps >= 1.23 mm unbroken solid West wall (`0` pinholes) while giving an
    #   inserted `15 x 11 x 1 mm` microSD card (`Z = 2.89..3.89 mm`) `+0.57 mm` nominal / `+0.42 mm` max-tolerance air gap!
    microsd_west_pts = [(-44.00 * MM, 1.80 * MM), (-49.80 * MM, 1.80 * MM)]
    for z_p, ins_p in tub_z_profile:
        if 2.20 * MM <= z_p <= 5.45 * MM:
            x_in_w = max(-51.50 * MM, (-W * 0.5 + ins_p) + 1.28 * MM)
            microsd_west_pts.append((x_in_w, z_p))
    microsd_west_pts.extend([
        (-51.50 * MM, 9.30 * MM),
        (-49.40 * MM, 12.60 * MM),
        (-44.00 * MM, 12.60 * MM),
    ])
    microsd_pocket = add_prism_y("Cut_Tub_MicroSDClearance", +23.0 * MM, +38.50 * MM, microsd_west_pts)
    apply_boolean(tub, microsd_pocket, 'DIFFERENCE')

    # The right (+X) flank is a 100% sealed, unbroken pebble wall: the Samsung FIT Plus lives entirely inside
    # `Cut_Tub_InternalUSBPocket` (no side port, no port cover).

    # Top-edge semi-stadium relief + lower overmold relief in `1_Bottom_Tub_Shell` front wall (-Y) aligned to `USBC_Z`
    usbc_tub_relief = add_y_stadium_frustum_cutter(
        "Cut_Tub_USBCRelief", USBC_X, USBC_Z - 0.45 * MM,
        9.80 * MM, 3.80 * MM, 9.80 * MM, 3.80 * MM,
        -D * 0.5 - 1.5 * MM, -D * 0.5 + WALL + 3.2 * MM, segs=24
    )
    apply_boolean(tub, usbc_tub_relief, 'DIFFERENCE')
    usbc_tub_overmold = add_y_stadium_frustum_cutter(
        "Cut_Tub_USBCOvermold", USBC_X, USBC_Z,
        13.20 * MM, 7.20 * MM, 12.80 * MM, 6.80 * MM,
        -D * 0.5 - 1.0 * MM, -66.15 * MM, segs=24
    )
    apply_boolean(tub, usbc_tub_overmold, 'DIFFERENCE')

    # Blind internal relief on front wall (-Y) for #4755's unused DC barrel jack nose (`X = +6.2..+16.8 mm`, open at top!)
    barrel_relief_tub = add_prism_x(
        "Cut_Tub_ChgBarrelRelief", +6.2 * MM, +16.8 * MM,
        [
            (-D * 0.5 + WALL + 0.6 * MM, 14.5 * MM),
            (-D * 0.5 + 1.40 * MM,       16.0 * MM),
            (-D * 0.5 + 1.40 * MM,       TUB_H + 1.0 * MM),
            (-D * 0.5 + WALL + 0.6 * MM, TUB_H + 1.0 * MM),
        ]
    )
    apply_boolean(tub, barrel_relief_tub, 'DIFFERENCE')

    # current Rear Hinge Saddles: wider (X 31.6..44.5), longer (front face Y 60.30) and much deeper (bottom slope 49 deg from
    # horizontal down to TUB_H - 19 at the back wall), each with a 6.15 mm deep MORTISE for the 7a holder tenon and a 4.85 mm
    # deep crush-rib bore below the mortise floor for the M2.5 x 12 holder screw. Replaces the current key ribs and the unused
    # legacy left wire slot.
    saddle_yz = [   # underside 55 deg from horizontal (<= 35 deg overhang, tub prints floor-down)
        (D * 0.5 - WALL + 0.4 * MM, TUB_H - 21.80 * MM),
        (HINGE_SADDLE_Y0,           TUB_H - 7.60 * MM),
        (HINGE_SADDLE_Y0,           TUB_H),
        (D * 0.5 - 0.8 * MM,        TUB_H),
        (D * 0.5 - 0.8 * MM,        TUB_H - 21.80 * MM),
    ]
    ty0, ty1 = HINGE_TENON_Y
    for stag, scx in (("L", -39.50 * MM), ("R", +37.50 * MM)):
        sx0, sx1 = HINGE_SADDLE_X[stag]
        sad = add_prism_x(f"Tub_HingeSaddle_{stag}", sx0, sx1, saddle_yz, mat=mats["tub"])
        apply_boolean(tub, sad, 'UNION')
        if stag == "R":
            # notch the inner-front corner so the 12-pin FFC J-hook into the base converter ZIF (X <= 32.45, Y 59.1..63.0) clears it
            apply_boolean(tub, add_box("Cut_Tub_HingeSaddleFFCNotch_R", sx0 - 0.5 * MM, +32.85 * MM, HINGE_SADDLE_Y0 - 0.5 * MM, +65.00 * MM, TUB_H - 9.0 * MM, TUB_H + 0.5 * MM), 'DIFFERENCE')

    # Center Lay-In 3-Ribbon Umbilical Channel at rear spine (`X = -22.0 .. +20.0 mm`, 42.0 mm wide open top!)
    cut_tub_umb = add_prism_x(
        "Cut_Tub_HingeUmbilical", -22.0 * MM, +20.0 * MM,
        [
            (+63.0 * MM, 18.5 * MM + DZ_TUB),
            (+71.0 * MM, 22.8 * MM + DZ_TUB),
            (+71.0 * MM, TUB_H + 2.0 * MM),
            (+63.0 * MM, TUB_H + 2.0 * MM),
        ]
    )
    apply_boolean(tub, cut_tub_umb, 'DIFFERENCE')

    # 1) 4x Reinforced Pi 5 Universal Zero-Insert Bosses (`r_outer = 3.25 mm`, `1.20 mm` flare + X/Y floor gusset fins clear of FloorVents & PCB!)
    pi_x0, pi_y0 = PI_X0, PI_Y0
    pi_boss_top_z = PI_PCB_Z0 - 0.04 * MM
    for ix, dx in enumerate((3.50 * MM, 61.50 * MM)):
        for iy, dy in enumerate((3.50 * MM, 52.50 * MM)):
            bx_pi, by_pi = pi_x0 + dx, pi_y0 + dy
            # Short X/Y floor gusset fins (Z = FLOOR_T - 0.35 .. pi_boss_top_z - 0.16 mm -> +0.20 mm below Pi 5 PCB underside!)
            gx0_pi = (-W * 0.5 + WALL - 0.35 * MM) if ix == 0 else (bx_pi - 5.80 * MM)
            gx1_pi = (bx_pi + 5.80 * MM)
            gy0_pi = (by_pi - 4.40 * MM) if iy == 0 else (by_pi - 5.40 * MM)
            gy1_pi = (by_pi + 5.40 * MM) if iy == 0 else (by_pi + 4.80 * MM)
            apply_boolean(tub, add_box(f"GussetX_Pi5_{ix}_{iy}", gx0_pi, gx1_pi, by_pi - 1.10 * MM, by_pi + 1.10 * MM, FLOOR_T - 0.35 * MM, pi_boss_top_z - 0.16 * MM, mat=mats["tub"]), 'UNION')
            apply_boolean(tub, add_box(f"GussetY_Pi5_{ix}_{iy}", bx_pi - 1.10 * MM, bx_pi + 1.10 * MM, gy0_pi, gy1_pi, FLOOR_T - 0.35 * MM, pi_boss_top_z - 0.16 * MM, mat=mats["tub"]), 'UNION')
            add_crush_rib_boss(tub, f"Pi5_GB_{ix}_{iy}", bx_pi, by_pi, FLOOR_T, pi_boss_top_z, 3.25 * MM, 1.15 * MM, 0.86 * MM, 3.10 * MM, flare=1.20 * MM, flare_h=1.20 * MM)

    # 2) current RAISED BATTERY FLOOR: the #5035 pack sits on 9 floor pads (7.0 x 6.0 mm, top = BATT_Z0) so a 4.6 mm clear wire
    #    channel runs under the whole pack in both directions (21 mm wide East-West lanes, 15.4 mm wide North-South lanes).
    #    Side stops are short posts (not continuous ribs) so every lane stays open at the pack edges.
    for ix_p, px_p in enumerate(BATT_PAD_XS):
        for iy_p, py_p in enumerate(BATT_PAD_YS):
            apply_boolean(tub, add_box(f"BattPad_{ix_p}_{iy_p}", px_p - 3.50 * MM, px_p + 3.50 * MM, py_p - 3.00 * MM, py_p + 3.00 * MM,
                                       FLOOR_T - 0.40 * MM, BATT_Z0 - 0.02 * MM, mat=mats["tub"], bevel=0.8 * MM, bevel_xy_only=True), 'UNION')
    z_stop = BATT_Z0 + 4.00 * MM
    batt_stops = [
        ("BattStop_W0", BATT_X0 - BATT_BAY_CLR - 1.40 * MM, BATT_X0 - BATT_BAY_CLR, -47.50 * MM - 3.0 * MM, -47.50 * MM + 3.0 * MM),
        ("BattStop_W1", BATT_X0 - BATT_BAY_CLR - 1.40 * MM, BATT_X0 - BATT_BAY_CLR, -4.70 * MM - 3.0 * MM, -4.70 * MM + 3.0 * MM),
        ("BattStop_E0", BATT_X1 + BATT_BAY_CLR, BATT_X1 + BATT_BAY_CLR + 1.40 * MM, -47.50 * MM - 3.0 * MM, -47.50 * MM + 3.0 * MM),
        ("BattStop_E1", BATT_X1 + BATT_BAY_CLR, BATT_X1 + BATT_BAY_CLR + 1.40 * MM, -4.70 * MM - 3.0 * MM, -4.70 * MM + 3.0 * MM),
        ("BattStop_N0", -31.40 * MM, -27.90 * MM, BATT_Y1 + BATT_BAY_CLR, BATT_Y1 + BATT_BAY_CLR + 1.20 * MM),   # between the Pi USB-C and HDMI0 overhangs
        ("BattStop_N1", +25.50 * MM - 3.5 * MM, +25.50 * MM + 3.5 * MM, BATT_Y1 + BATT_BAY_CLR, BATT_Y1 + BATT_BAY_CLR + 1.20 * MM),
        ("BattStop_S0", -30.50 * MM - 3.5 * MM, -30.50 * MM + 3.5 * MM, BATT_S_RIB_Y[0] - 0.60 * MM, BATT_S_RIB_Y[1]),
        ("BattStop_S1", +25.50 * MM - 3.5 * MM, +25.50 * MM + 3.5 * MM, BATT_S_RIB_Y[0] - 0.60 * MM, BATT_S_RIB_Y[1]),
    ]
    for rname, rx0, rx1, ry0, ry1 in batt_stops:
        apply_boolean(tub, add_box(rname, rx0, rx1, ry0, ry1, FLOOR_T - 0.40 * MM, z_stop, mat=mats["tub"]), 'UNION')

    # 3) current WAGO bay: open-sliding N/S floor guide rails (3.5 mm tall, 0.40 mm play, NO X-divider walls!) so the 3 entries-up
    #    WAGO blocks can slide or be reordered anywhere along X to match your pre-cut wire lengths; open gaps let wires drop
    #    straight into the 7.0 mm floor channel under the battery. Retention: a dab of hot glue or double-sided tape.
    for wi, (wx0, wx1) in enumerate(WAGO_XS):
        for rtag, ry0, ry1 in (("S", WAGO_Y0 - 0.40 * MM - 1.20 * MM, WAGO_Y0 - 0.40 * MM), ("N", WAGO_Y1 + 0.40 * MM, WAGO_Y1 + 0.40 * MM + 1.20 * MM)):
            apply_boolean(tub, add_box(f"WAGOTray_{rtag}_{wi}", wx0 + 1.5 * MM, wx1 - 1.5 * MM, ry0, ry1, FLOOR_T - 0.40 * MM, FLOOR_T + 3.50 * MM, mat=mats["tub"]), 'UNION')

    # 3b) current GPS card slot on the inside of the West wall: two vertical U-rails hold the 16 x 22 mm breakout on its long edge
    #     (board plane YZ, X -49.45..-47.85, Y +0.60..+22.60, Z 18.20..34.20) with a floor ledge at Z 18.00. Open to the East and
    #     on top, so the 5 header wires and the u.FL coax leave freely. Hot glue holds the board.
    gsx0, gsx1 = GPS_SLOT_X
    gsy0, gsy1 = GPS_SLOT_Y
    gsz0, gsz1 = GPS_SLOT_Z
    x_wall_in = -W * 0.5 + WALL - 0.40 * MM
    zb = gsz0 - 1.00 * MM
    # undersides 34 deg from vertical (tub prints floor-down): wall gusset below, sloped inboard lip
    rail_xz = [(x_wall_in, zb - 3.90 * MM), (-48.60 * MM, zb), (gsx1 + 2.20 * MM, zb + 4.70 * MM), (gsx1 + 2.20 * MM, gsz1 - 1.50 * MM), (x_wall_in, gsz1 - 1.50 * MM)]
    for gtag, gy_in in (("S", gsy0), ("N", gsy1)):
        sgn = -1.0 if gtag == "S" else +1.0
        ya, yb = gy_in - sgn * 1.00 * MM, gy_in + sgn * 2.80 * MM          # lips overlap the board face by only 1.0 mm
        rail = add_prism_y(f"Union_Tub_GPSRail_{gtag}", min(ya, yb), max(ya, yb), rail_xz, mat=mats["tub"])
        apply_boolean(tub, rail, 'UNION')
        sa, sb = gy_in - sgn * 1.40 * MM, gy_in + sgn * 1.20 * MM           # 1.2 mm deep edge slot, 2.0 mm wide (1.6 board + 0.4)
        apply_boolean(tub, add_box(f"Cut_Tub_GPSSlot_{gtag}", gsx0 - 0.20 * MM, gsx1 + 0.20 * MM, min(sa, sb), max(sa, sb), gsz0 - 0.20 * MM, gsz1 + 1.0 * MM), 'DIFFERENCE')

    # 4) Pololu U3V70F5 5V Boost (`X[+34.4..+49.64], Y[-44.5..-3.86]`, reinforced `r_outer = 2.80 mm` + `1.10 mm` flare!)
    pol_x0, pol_y0, pol_z0 = +34.40 * MM, -44.50 * MM, 3.40 * MM
    for hi, (pdx, pdy) in enumerate(((2.20 * MM, 2.20 * MM), (13.10 * MM, 38.50 * MM))):   # official top view (BL/TR diagonal)
        fl_pol = 1.10 * MM if hi == 0 else 0.90 * MM
        emb_pol = 0.35 * MM if hi == 0 else 0.20 * MM
        add_crush_rib_boss(tub, f"Pololu_GB_{hi}", pol_x0 + pdx, pol_y0 + pdy, FLOOR_T, pol_z0, 2.80 * MM, 1.08 * MM, 0.84 * MM, 2.75 * MM, root_embed=emb_pol, flare=fl_pol, flare_h=1.05 * MM)

    # 5) Left-Flank Recessed Power Slide Switch (`EGSCST SS12D00-G4 / G5` `8.70 x 3.70 x 3.70 mm` at `Y = -4.0 mm, Z = 10.5 mm`,
    #    100% inside `X <= -38.0, Y in [-14..+6], Z <= 22.6` band + `1x M2.5` floor boss for `5m_Slide_Switch_Clamp`!)
    sw_cy, sw_cz = -4.00 * MM, 10.50 * MM
    sw_cradle = add_box("SwSS12_Cradle", -W * 0.5 + 1.15 * MM, -46.80 * MM, sw_cy - 6.00 * MM, sw_cy + 6.00 * MM, FLOOR_T - 0.40 * MM, 12.30 * MM, mat=mats["tub"])
    apply_boolean(tub, sw_cradle, 'UNION')
    sw_inner_pocket = add_box("Cut_SwSS12_Pocket", -51.40 * MM, -46.20 * MM, sw_cy - 4.60 * MM, sw_cy + 4.60 * MM,   # 9.0 mm (SS12D00 body 8.5-8.7)
                              sw_cz - 2.00 * MM, 13.50 * MM)
    apply_boolean(tub, sw_inner_pocket, 'DIFFERENCE')
    sw_scoop = add_prism_x(
        "Cut_SwSS12_OuterScoop", -W * 0.5 - 1.50 * MM, -52.20 * MM,
        [
            (sw_cy - 4.20 * MM, sw_cz - 1.80 * MM),
            (sw_cy + 4.20 * MM, sw_cz - 1.80 * MM),
            (sw_cy + 4.20 * MM, sw_cz + 1.50 * MM),
            (sw_cy,             sw_cz + 4.20 * MM),
            (sw_cy - 4.20 * MM, sw_cz + 1.50 * MM),
        ]
    )
    apply_boolean(tub, sw_scoop, 'DIFFERENCE')
    sw_slot = add_prism_x(
        "Cut_SwSS12_ThumbSlot", -W * 0.5 - 1.50 * MM, -51.32 * MM,
        [
            (sw_cy - 2.40 * MM, sw_cz - 1.05 * MM),
            (sw_cy + 2.40 * MM, sw_cz - 1.05 * MM),
            (sw_cy + 2.40 * MM, sw_cz + 1.05 * MM),
            (sw_cy,             sw_cz + 1.65 * MM),
            (sw_cy - 2.40 * MM, sw_cz + 1.05 * MM),
        ]
    )
    apply_boolean(tub, sw_slot, 'DIFFERENCE')
    add_crush_rib_boss(tub, "SwClamp_M25", -43.50 * MM, -10.80 * MM, FLOOR_T, 8.60 * MM, 2.85 * MM, 1.15 * MM, 0.86 * MM, 2.65 * MM, flare=1.20 * MM, flare_h=1.50 * MM)
    # tie the 6.8 mm-tall clamp boss into the switch cradle with a 2.4 mm rib (no freestanding stalk)
    apply_boolean(tub, add_box("Union_SwClamp_Rib", -47.50 * MM, -45.00 * MM, -12.00 * MM, -9.60 * MM, FLOOR_T - 0.40 * MM, 7.40 * MM, mat=mats["tub"]), 'UNION')

    # 6) Supercharged Pi 5 Active Cooler Cross-Flow Thermal Ventilation (`0.0 mm^2` overhang across all 40 openings!):
    #    (a) Bottom-Floor Cool-Air Intake Matrix (`5 rows x 4 cols = 20` rounded `9.6 x 2.2 mm` stadium slots directly beneath Pi 5 PCB `Y = +16..+48, X = -32.5..+18.5 mm`)
    for vr_i, vy_f in enumerate((+16.0 * MM, +24.0 * MM, +32.0 * MM, +40.0 * MM, +48.0 * MM)):
        for vc_i, vx_f in enumerate((-32.5 * MM, -16.0 * MM, +0.5 * MM, +18.5 * MM)):
            fvent = add_stadium_loft_z(
                f"Cut_Tub_PiFloorVent_{vr_i}_{vc_i}", vx_f, vy_f,
                [
                    (-0.50 * MM,          9.60 * MM, 2.20 * MM),
                    (FLOOR_T + 0.50 * MM, 9.60 * MM, 2.20 * MM),
                ],
                segs=16
            )
            apply_boolean(tub, fvent, 'DIFFERENCE')
    #    (b) 13x Taller Peaked 34-deg Rear-Spine (`+Y`) Hot-Air Exhaust Louvers (`X = -30.0 .. +30.0 mm`, `Z = 7.60 .. 17.10 mm` -> +35% exhaust area, keeping `2.90 mm` solid bridge below `Cut_Tub_HingeUmbilical` `Z = 20.00 mm`!)
    for vi, vx_mm in enumerate(REAR_VENT_XS_MM):
        vx = vx_mm * MM
        vent = add_prism_y(
            f"Cut_RearVent_{vi}", D * 0.5 - WALL - 1.5 * MM, D * 0.5 + 1.5 * MM,
            [
                (vx - 1.30 * MM, 7.60 * MM),
                (vx + 1.30 * MM, 7.60 * MM),
                (vx + 1.30 * MM, 15.18 * MM),
                (vx,             17.10 * MM),
                (vx - 1.30 * MM, 15.18 * MM),
            ]
        )
        apply_boolean(tub, vent, 'DIFFERENCE')
    #    (c) 7x Peaked 34-deg West-Flank (`-X`) Active-Cooler Fin Exhaust Louvers:
    #        3 South of sealed microSD bay (`Y = +11.2, +15.2, +19.2 mm`) + 4 North of sealed microSD bay (`Y = +41.0, +45.0, +49.0, +53.0 mm`, strictly North of `Y <= 38.5 mm` microSD bay & below `WN` snap pocket `Z >= 16.15 mm`!)
    for wvi, wvy_mm in enumerate(WEST_VENT_YS_MM):
        wvy = wvy_mm * MM
        wv_peak = 15.05 * MM if (43.0 <= wvy_mm <= 50.5) else 16.80 * MM
        wv_sh = wv_peak - 1.70 * MM
        wvent = add_prism_x(
            f"Cut_WestPiVent_{wvi}", -W * 0.5 - 1.5 * MM, -W * 0.5 + WALL + 1.5 * MM,
            [
                (wvy - 1.15 * MM, 7.40 * MM),
                (wvy + 1.15 * MM, 7.40 * MM),
                (wvy + 1.15 * MM, wv_sh),
                (wvy,             wv_peak),
                (wvy - 1.15 * MM, wv_sh),
            ]
        )
        apply_boolean(tub, wvent, 'DIFFERENCE')

    # 7) 4x REINFORCED Supportless 31-deg Counterbored M2.5 Closure Pillars (`z_cbore_seat = 21.40 mm` -> `2.20 mm` clamp web).
    #    A plain r 3.00 pillar around the r 2.60 counterbore would be a 0.40 mm single-extrusion tube standing 19.6 mm free
    #    (it snaps in a test print). Here: r 4.50 (1.90 mm wall) + full-height 3.4 mm X/Y buttress webs fused into the
    #    outer tub walls (webs are clipped to the wall mid-plane so they can never break the outer pebble skin).
    #    Coordinates, TUB_H and the rabbet match the deck.
    web_clip_grow = 0.70 * MM
    web_clip = add_rounded_rect_loft_z(
        "Clip_BasePillarWebs",
        -W * 0.5 + WALL - web_clip_grow, W * 0.5 - WALL + web_clip_grow,
        -D * 0.5 + WALL - web_clip_grow, D * 0.5 - WALL + web_clip_grow,
        r_corner=R_CORNER - WALL + web_clip_grow,
        z_insets=[(FLOOR_T - 0.30 * MM, 0.0), (TUB_H, 0.0)], segs_corner=16
    )
    hw_ = BASE_WEB_T * 0.5
    zw0 = FLOOR_T - 0.30 * MM
    pi_keepout_y1 = PI_Y0 + PI_PCB_D + 0.25 * MM
    base_pillar_specs = {
        # name: (webs [(x0, x1, y0, y1, z0, z1)], keepouts [(x0, x1, y0, y1, z0, z1)])
        "FL": ([(-W * 0.5, -43.50 * MM, -49.50 * MM - hw_, -49.50 * MM + hw_, zw0, TUB_H),
                (-43.50 * MM - hw_, -43.50 * MM + hw_, -D * 0.5, -49.50 * MM, zw0, TUB_H)], []),
        # FR Y-web offset East (X 44.5..47.9) so it clears WAGO-R (X <= 42.9) and its deck snugger (X <= 44.2)
        "FR": ([(+43.50 * MM, +W * 0.5, -49.50 * MM - hw_, -49.50 * MM + hw_, zw0, TUB_H),
                (+44.50 * MM, +44.50 * MM + BASE_WEB_T, -D * 0.5, -49.50 * MM, zw0, TUB_H)], []),
        # RL sits in the rear-left corner: r 4.5 already fuses into the R9.8 inner corner; X/Y webs add two more roots.
        # The Pi 5 PCB north edge (Y 60.50) is 3.30 mm south of the screw axis -> vertical Pi keep-out (+0.35) trims that side.
        "RL": ([(-W * 0.5, -46.50 * MM, +63.80 * MM - hw_, +63.80 * MM + hw_, zw0, TUB_H),
                (-46.50 * MM - hw_, -46.50 * MM + hw_, +63.80 * MM, +D * 0.5, zw0, TUB_H)],
               [(PI_X0 - 1.0 * MM, PI_X0 + 13.0 * MM, PI_Y0, pi_keepout_y1, PI_PCB_Z0 - 0.45 * MM, TUB_H + 1.0 * MM)]),
        # RR (mid East flank, between battery / Pololu / Pi RJ45): West web to the battery rib line, low East web to the wall
        # (Pololu 5V/GND leads cross over it in a 5.2 mm open-top notch) + full-height East root; North D-flat at Y 4.55
        # (1.15 mm local skin, the rest 1.9 mm) keeps a 1.8 mm lead channel open between the pillar and the RJ45 (Y >= 6.37).
        # RR webs sit at Y -0.50..+2.90 (shifted +0.40) so the deck-hung 5i cradle (Y <= -0.80, underside Z 23.00) clears them.
        "RR": ([(BATT_X1 + BATT_BAY_CLR, +37.50 * MM, -0.50 * MM, +2.90 * MM, zw0, TUB_H),
                (+37.50 * MM, +W * 0.5, -0.50 * MM, +2.90 * MM, zw0, 7.60 * MM),
                (+47.20 * MM, +W * 0.5, -0.50 * MM, +2.90 * MM, zw0, TUB_H)],
               [(+30.0 * MM, +46.0 * MM, +4.55 * MM, +12.0 * MM, zw0 - 0.5 * MM, TUB_H + 1.0 * MM)]),
    }
    for pname, px, py in BASE_M3_COORDS:
        webs, keepouts = base_pillar_specs[pname]
        pil = add_cyl(f"Pillar_BaseM3_{pname}", px, py, FLOOR_T - 0.5 * MM, TUB_H, BASE_PILLAR_R, mat=mats["tub"], vertices=48)
        if pname == "RR":
            # 31-deg upward taper to r 2.95 over the top 3.25 mm (1.53 mm wall at the top) -> the 5i cradle's r 4.45 boss hole clears it
            ring = add_cyl(f"Cut_RRTopRing_{pname}", px, py, 20.30 * MM + DZ_TUB, TUB_H + 0.5 * MM, 7.0 * MM, vertices=48)
            apply_boolean(ring, add_revolved_profile_z(f"Keep_RRTopCore_{pname}", px, py,
                          [(20.20 * MM + DZ_TUB, BASE_PILLAR_R + 0.10 * MM), (22.90 * MM + DZ_TUB, 2.95 * MM), (TUB_H + 0.6 * MM, 2.95 * MM)], segs=48), 'DIFFERENCE')
            apply_boolean(pil, ring, 'DIFFERENCE')
        for wi_, (wx0_, wx1_, wy0_, wy1_, wz0_, wz1_) in enumerate(webs):
            web = add_box(f"Web_BaseM3_{pname}_{wi_}", wx0_, wx1_, wy0_, wy1_, wz0_, wz1_, mat=mats["tub"])
            clip_dup = web_clip.copy()
            clip_dup.data = web_clip.data.copy()
            bpy.context.scene.collection.objects.link(clip_dup)
            apply_exact_boolean(web, clip_dup, 'INTERSECT')
            apply_boolean(pil, web, 'UNION')
        for ki_, (kx0_, kx1_, ky0_, ky1_, kz0_, kz1_) in enumerate(keepouts):
            apply_boolean(pil, add_box(f"Keep_BaseM3_{pname}_{ki_}", kx0_, kx1_, ky0_, ky1_, kz0_, kz1_), 'DIFFERENCE')
        if pname == "RR":
            # concentric +0.30 mm clearance around the R3.0 rounded SE corner of Pi 5 PCB (leaves 1.45 mm solid RR wall!)
            apply_boolean(pil, add_box("Keep_BaseM3_RR_Pi5Corner", PI_X0 - 0.30 * MM, PI_X0 + PI_PCB_W + 0.30 * MM,
                                       PI_Y0 - 0.30 * MM, PI_Y0 + PI_PCB_D + 0.30 * MM, zw0 - 0.5 * MM, TUB_H + 1.0 * MM,
                                       bevel=3.30 * MM, bevel_xy_only=True), 'DIFFERENCE')
        apply_boolean(tub, pil, 'UNION')
        r_shaft_, r_cbore_, z_seat_ = 1.42 * MM, 2.60 * MM, TUB_H - 2.20 * MM   # Ø5.20 counterbore (1.90 mm pillar wall) clears Ø3.5-4.5 mm PH0/PH1 round shafts!
        z_cyl_top_ = z_seat_ - (r_cbore_ - r_shaft_) * 1.65   # 31.2 deg from vertical, supportless
        apply_boolean(tub, add_revolved_profile_z(
            f"Cut_CBoreMono_BaseM3_{pname}", px, py,
            [(-0.8 * MM, r_cbore_), (z_cyl_top_, r_cbore_), (z_seat_, r_shaft_), (TUB_H + 0.8 * MM, r_shaft_)], segs=48
        ), 'DIFFERENCE')
    bpy.data.objects.remove(web_clip, do_unlink=True)

    # current: hinge-holder mortises + screw bores, cut AFTER the closure pillars (the RL pillar sits next to the left mortise)
    for stag, scx in (("L", -39.50 * MM), ("R", +38.10 * MM)):
        ty0, ty1 = HINGE_TENON_Y
        hx0, hx1 = (-42.20 * MM, -33.00 * MM) if stag == "L" else (+33.00 * MM, +42.20 * MM)
        c_ = HINGE_TENON_CLR
        mort = add_box(f"Cut_Tub_HingeMortise_{stag}", hx0 - c_, hx1 + c_, ty0 - c_, ty1 + c_, TUB_H - HINGE_TENON_H - c_, TUB_H + 1.0 * MM)
        apply_boolean(tub, mort, 'DIFFERENCE')
        # 0.4 mm x 45 deg lead-in around the mortise mouth
        apply_boolean(tub, add_frustum_z(f"Cut_Tub_HingeMortiseLead_{stag}", 0.5 * (hx0 + hx1), 0.5 * (ty0 + ty1),
                                         (hx1 - hx0) + 2.0 * c_, (ty1 - ty0) + 2.0 * c_, (hx1 - hx0) + 2.0 * c_ + 0.80 * MM, (ty1 - ty0) + 2.0 * c_ + 0.80 * MM,
                                         TUB_H - 0.40 * MM, TUB_H + 0.01 * MM, r_xy=0.3 * MM), 'DIFFERENCE')
        hbore = add_prism_z(f"Bore_TubHingeGB_{stag}", TUB_H - HINGE_TENON_H - c_ - 5.85 * MM, TUB_H - HINGE_TENON_H - c_ + 0.10 * MM,
                            make_trilobular_xy_pts(scx, +66.2 * MM, 1.15 * MM, 0.86 * MM, segs=36))
        apply_boolean(tub, hbore, 'DIFFERENCE')

    # 8) current: 6x Blind Supportless Internal Snap-Latch Catch Pockets (`WS`, `WN`, `ES`, `EN`, `SW`, `SE`, 8.00 mm wide,
    #    1.52 mm unbroken outer wall >= 1.22 mm, 32.9-deg supportless locking ledge -> 0.00 mm^2 overhang in rx=0!)
    #    + Front (-Y) Fingernail/Spudger Pry Notch at X = -15.50 mm!
    for ltag, lside, lpos in BASE_SNAP_SPECS:
        pkt = add_wall_prism_inset(
            f"Cut_Tub_SnapPocket_{ltag}", lside, lpos, SNAP_LATCH_W + 1.00 * MM,
            [
                (WALL + 0.35 * MM,          14.65 * MM + DZ_TUB),
                (SNAP_POCKET_BACK_INSET,    15.65 * MM + DZ_TUB),
                (SNAP_POCKET_BACK_INSET,    16.55 * MM + DZ_TUB),
                (WALL + 0.35 * MM,          17.75 * MM + DZ_TUB),
            ]
        )
        apply_boolean(tub, pkt, 'DIFFERENCE')
    apply_boolean(
        tub,
        add_wall_prism_inset(
            "Cut_Tub_PryNotch", "S", -15.50 * MM, 6.00 * MM,
            [
                (-0.30 * MM, TUB_H - 1.40 * MM),
                (+0.80 * MM, TUB_H),
                (+0.80 * MM, TUB_H + 0.30 * MM),
                (-0.30 * MM, TUB_H + 0.30 * MM),
            ]
        ),
        'DIFFERENCE'
    )

    clean_manifold_mesh(tub)

    # (No right-side USB port cover: the right tub wall is sealed; the FIT Plus lives inside.)

    # =========================================================================
    # STL 2: FLUSH SNAP-FIT CONTROL DECK (`2_Upper_Control_Deck` — Prints 180 deg!)
    # =========================================================================
    # Flush outer perimeter (`base_inset = 0.0` matching `1_Bottom_Tub_Shell` 106.0 x 144.0 mm silhouette, with 0.22 mm
    #       45-deg micro seam bevel so there is zero uneven shadow step!). Prints upside-down (`BASE_H` flat on PEI bed).
    deck_z_profile = [
        (TUB_H, SEAM_CHAMFER),
        (TUB_H + SEAM_CHAMFER, 0.0),
    ] + supportless_pebble_fillet_z_insets(TUB_H + 0.26 * MM, BASE_H, h_bot=0.0, h_top=1.90 * MM, base_inset=0.0, max_deg=36.0, segs=8)
    deck = add_rounded_rect_loft_z(
        "2_Upper_Control_Deck",
        -W * 0.5, W * 0.5, -D * 0.5, D * 0.5,
        r_corner=R_CORNER, z_insets=deck_z_profile, segs_corner=16,
        mat=mats["deck"], col=col_shell
    )
    cav_deck = add_rounded_rect_loft_z(
        "Cut_Deck_Underside",
        -W * 0.5 + WALL + STEP_INSET, W * 0.5 - WALL - STEP_INSET,
        -D * 0.5 + WALL + STEP_INSET, LID_BODY_Y_MAX - WALL,
        r_corner=R_CORNER - WALL - STEP_INSET,
        z_insets=[(TUB_H - 1.0 * MM, 0.0), (BASE_H - DECK_ROOF_T, 0.0)], segs_corner=12
    )
    apply_boolean(deck, cav_deck, 'DIFFERENCE')

    # Precision rear center barrel cut (`X = -32.75..+32.75`) + knuckle pockets (`L: -42.45..-32.75`, `R: +32.75..+42.45`),
    # keeping both outer R12 rear corners (`|X| > 42.45 mm`) 100% closed and concentric with `1_Bottom_Tub_Shell`!
    cnotch_mid = add_box("Cut_Deck_CenterBarrelClear", -32.75 * MM, +32.75 * MM, LID_BODY_Y_MAX, D * 0.5 + 2.0 * MM, TUB_H - 1.0 * MM, BASE_H + 1.0 * MM)
    apply_boolean(deck, cnotch_mid, 'DIFFERENCE')
    # deeper centre swing notch (`X = -17.65..+17.65`, `Y >= 63.20`) so the covered `7c` skirt foot + its 2x M2 heads
    # (swing radius <= 8.55 mm) clear the deck rear lip through the whole 0..180 deg opening arc.
    apply_boolean(deck, add_box("Cut_Deck_7cSwingNotch", -17.65 * MM, +17.65 * MM, 63.20 * MM, D * 0.5 + 2.0 * MM, TUB_H - 1.0 * MM, BASE_H + 1.0 * MM), 'DIFFERENCE')
    for stag, nx0, nx1 in (("L", -42.45 * MM, -32.75 * MM), ("R", +32.75 * MM, +42.45 * MM)):
        cnotch = add_box(f"Cut_Deck_HingeTabClear_{stag}", nx0, nx1, +62.55 * MM, D * 0.5 + 2.0 * MM, TUB_H - 1.0 * MM, BASE_H + 1.0 * MM)
        apply_boolean(deck, cnotch, 'DIFFERENCE')

    # Rear umbilical slot (`-22.5 .. +32.75 mm` for 2x MIPI ribbons + North-East 12-Pin FFC Converter entry, R0.80mm tangent bullnose!)
    cut_deck_umb = add_box("Cut_Deck_Umbilical", -22.5 * MM, +19.5 * MM, LID_BODY_Y_MAX - WALL - 1.5 * MM, D * 0.5 + 2.0 * MM, TUB_H - 1.0 * MM, BASE_H - DECK_ROOF_T + 0.01 * MM)
    apply_boolean(deck, cut_deck_umb, 'DIFFERENCE')
    cut_deck_umb_ffc = add_box("Cut_Deck_UmbilicalFFC", +19.4 * MM, +32.75 * MM, LID_BODY_Y_MAX - WALL - 1.5 * MM, D * 0.5 + 2.0 * MM, TUB_H - 1.0 * MM, BASE_H - DECK_ROOF_T + 0.01 * MM)
    apply_boolean(deck, cut_deck_umb_ffc, 'DIFFERENCE')
    deck_umb_round_yz = [(LID_BODY_Y_MAX + 0.50 * MM, BASE_H - DECK_ROOF_T - 0.30 * MM), (LID_BODY_Y_MAX + 0.50 * MM, BASE_H - DECK_ROOF_T + 0.85 * MM)]
    for ri_u in range(5):
        ang_u = math.pi * 0.5 * (ri_u / 4.0)
        deck_umb_round_yz.append((
            LID_BODY_Y_MAX - 0.80 * MM + 0.80 * MM * math.cos(ang_u),
            BASE_H - DECK_ROOF_T + 0.81 * MM - 0.80 * MM * math.sin(ang_u),
        ))
    apply_boolean(deck, add_prism_x("Cut_Deck_UmbilicalRound", -22.5 * MM, +32.75 * MM, deck_umb_round_yz), 'DIFFERENCE')
    cut_deck_loop_w = add_box("Cut_Deck_LeftLoopWire", -36.5 * MM, -32.0 * MM, +59.5 * MM, D * 0.5 + 2.0 * MM, TUB_H - 1.0 * MM, BASE_H - DECK_ROOF_T - 0.1 * MM)
    apply_boolean(deck, cut_deck_loop_w, 'DIFFERENCE')
    # Boss-free North 40-pin GPIO wire-loop plenum ceiling relief (`X = -40.50..+13.50, Y = +47.60..+59.60 mm`, 35-deg supportless ramp
    #       raising ceiling from `28.85 mm` to `29.55 mm` for Dupont housings + deck-closure slack loops while keeping `1.85 mm` solid roof & all 35 blind bosses >= 2.02 mm!):
    gpio_plenum = add_rounded_rect_loft_z(
        "Cut_Deck_GPIOPlenum",
        -40.50 * MM, +13.50 * MM, +47.60 * MM, +59.60 * MM,
        r_corner=2.80 * MM,
        z_insets=[
            (BASE_H - DECK_ROOF_T - 0.25 * MM, 0.0),
            (BASE_H - DECK_ROOF_T,             0.0),
            (BASE_H - 1.85 * MM,               1.05 * MM),
        ],
        segs_corner=12
    )
    apply_boolean(deck, gpio_plenum, 'DIFFERENCE')

    # the two `Union_Deck_USBCovJaw*` keeper jaws are gone with `1c` (they would hit a FIT Plus in the UPPER USB 3.0 port).

    # Centered Bottom-Edge (-Y) USB-C Port Cutout + Full-Depth 12.80 x 6.80 mm Overmold Pocket (`recess = 0.00 mm` to Overmold Pocket, `>= 6.2 mm` full USB-C plug click!)
    usbc_thru = add_y_stadium_frustum_cutter(
        "Cut_Deck_USBCThru", USBC_X, USBC_Z,
        9.60 * MM, 3.65 * MM, 9.60 * MM, 3.65 * MM,
        -D * 0.5 - 1.5 * MM, -D * 0.5 + WALL + 5.2 * MM, segs=24
    )
    apply_boolean(deck, usbc_thru, 'DIFFERENCE')
    usbc_overmold = add_y_stadium_frustum_cutter(
        "Cut_Deck_USBCOvermold", USBC_X, USBC_Z,
        13.20 * MM, 7.20 * MM, 12.80 * MM, 6.80 * MM,
        -D * 0.5 - 1.0 * MM, -66.15 * MM, segs=24
    )
    apply_boolean(deck, usbc_overmold, 'DIFFERENCE')
    # Blind internal south PCB seat for `#4755` (`Y = -69.65 mm`, leaves `1.40 mm` solid front wall & `0.00 mm^2` overhang in `rx=180`!)
    apply_exact_boolean(
        deck,
        add_box("Cut_Deck_Chg4755SouthSeat", CHG_SHIFT_X - 0.30 * MM, CHG_SHIFT_X + 33.30 * MM, -69.85 * MM, -68.50 * MM, TUB_H - 0.50 * MM, CHG_TOP_Z + 0.08 * MM),
        'DIFFERENCE'
    )

    # 4x Zero-Insert Trilobular `M2.5` Closure Bosses on Underside of Control Deck (`r_flute = 1.18, r_tip = 0.88 mm` -> 100% M2.5/M2 assortment; `RR` `r_outer = 2.48` clears MIPI bay `X<=36, Y>=2`!)
    for pname, px, py in BASE_M3_COORDS:
        r_dm3 = 2.60 * MM if pname == "RR" else 2.95 * MM   # RR 2.48 -> 2.60 (1.42 mm wall; the MIPI bay moved West with the real Pi 5 layout)
        fl_dm3 = 0.0 if pname == "RL" else 1.20 * MM          # RL sits 0.41 mm from the 7a-Left anti-pry toe -> no flare there
        add_crush_rib_boss(deck, f"DeckM3_{pname}", px, py, BASE_H - DECK_ROOF_T, TUB_H + 0.05 * MM, r_dm3, 1.18 * MM, 0.88 * MM, 5.40 * MM, flare=fl_dm3, flare_h=1.50 * MM)

    # 4x Zero-Insert Trilobular `M2.5` Bosses for Inverted bq24074 USB-C Charger (`#4755`; 2.55 mm deep bore for M2.5x4 screws + 2.06 mm unbroken Creme skin!)
    for ix, x_loc in enumerate((2.54 * MM, 35.56 * MM)):
        for iy, y_loc in enumerate((2.54 * MM, 30.48 * MM)):
            add_crush_rib_boss(
                deck, f"Chg4755_GB_{ix}_{iy}",
                CHG_SHIFT_X + y_loc, CHG_SHIFT_Y + x_loc,
                BASE_H - DECK_ROOF_T, CHG_TOP_Z + 0.04 * MM, 2.85 * MM, 1.15 * MM, 0.86 * MM, 2.55 * MM, flare=0.65 * MM, flare_h=1.65 * MM if False else 0.65 * MM, exact=True
            )

    # 1) Upper-Center Un-Outlined Perforated Dot-Matrix Speaker Grille (51 clean Ø1.56 mm holes at Swiss-Grid `Y = +30.50 mm`)
    #    + 4x Reinforced Exact M2 Crush-Rib Bosses for Adafruit #3885 STEMMA Speaker (`r_outer = 2.60 mm` + `1.15 mm` flare, `2.14 mm` solid Deck skin!)
    for s_idx, (s3x, s3y) in enumerate(SPK3885_M2_COORDS):
        r_spk_b = 2.60 * MM   # reinforced 2.40 -> 2.60 mm (1.58 mm wall) + 1.15 mm root flare
        add_crush_rib_boss(deck, f"Spk3885_M2_{s_idx}", s3x, s3y, BASE_H - DECK_ROOF_T, 25.21 * MM + DZ_TUB, r_spk_b, 1.02 * MM, 0.78 * MM, 4.05 * MM, flare=1.15 * MM, flare_h=1.25 * MM)
    # Clean `-X` D-trim on `Spk3885_M2_0` at `X = -26.05 mm` + shallow West-wall pocket so the `26x26x4.2 mm` GPS sky window (`GPS_X = -38.00`) is 100% flat & boss-free!
    # current: patch pocket widened to 25.5 mm (X -51.35..-25.85) for the real 25 x 25 x 4 mm patch: D-trim at X -25.85 (1.84 mm from
    #       the boss axis, covers the root flare) and the West wall pocket 0.70 mm deeper (1.65 mm deck wall left)
    apply_boolean(deck, add_box("Cut_SpkBoss0_GPSClr", -28.00 * MM, GPS_PATCH_POCKET_X[1], +14.00 * MM, +21.60 * MM, 24.80 * MM + DZ_TUB, BASE_H - DECK_ROOF_T - 0.02 * MM), 'DIFFERENCE')
    apply_boolean(deck, add_box("Cut_Deck_GPSWestPocket", GPS_PATCH_POCKET_X[0], -49.50 * MM, -1.20 * MM, +24.95 * MM, BASE_H - DECK_ROOF_T - 4.60 * MM, BASE_H - DECK_ROOF_T), 'DIFFERENCE')
    # 0.50 mm recess into the roof over the patch (2.05 mm plain PLA left over it) so the patch clears the speaker's West edge
    apply_boolean(deck, add_box("Cut_Deck_GPSPatchRecess", GPS_PATCH_POCKET_X[0], GPS_PATCH_POCKET_X[1], -0.60 * MM, +24.85 * MM,
                                BASE_H - DECK_ROOF_T - 0.20 * MM, BASE_H - DECK_ROOF_T + GPS_PATCH_RECESS), 'DIFFERENCE')
    # current/current: grille holes are drilled AFTER the bosses, from Z = 26.80 + DZ_TUB (above #3885 PCB top, below every flare), so all 51 holes stay full circles!
    for r_i in range(-3, 4):
        for c_i in range(-4, 5):
            if abs(r_i) == 3 and abs(c_i) >= 3:
                continue
            if abs(r_i) == 2 and abs(c_i) == 4:
                continue
            gx = SPK_X + c_i * 3.40 * MM
            gy = SPK_Y + r_i * 3.10 * MM
            gh = add_cyl(f"Cut_SpkDot_{r_i}_{c_i}", gx, gy, 26.80 * MM + DZ_TUB, BASE_H + 0.8 * MM, 0.78 * MM, vertices=20)
            apply_boolean(deck, gh, 'DIFFERENCE')

    # 1b) Snap-In North-East Base `12-Pin 0.5mm-to-DIP 2.54mm FFC Converter` Cradle (`MTCELL`, `26.0 x 24.0..25.4 mm` 1"x1"-compatible pocket!):
    apply_boolean(deck, add_box("Union_BaseConv_SW_W", +14.70 * MM, +16.050 * MM, +35.05 * MM, +44.50 * MM, 24.00 * MM + DZ_TUB, BASE_H - DECK_ROOF_T + 0.40 * MM, mat=mats["deck"]), 'UNION')
    apply_boolean(deck, add_box("Union_BaseConv_SW_WFin", +15.95 * MM, +16.140 * MM, +35.74 * MM, +41.50 * MM, 25.35 * MM + DZ_TUB, BASE_H - DECK_ROOF_T + 0.40 * MM, mat=mats["deck"]), 'UNION')
    apply_boolean(deck, add_box("Union_BaseConv_SW_S", +14.70 * MM, +22.40 * MM, +35.05 * MM, +35.740 * MM, 25.00 * MM + DZ_TUB, BASE_H - DECK_ROOF_T + 0.40 * MM, mat=mats["deck"]), 'UNION')
    apply_boolean(deck, add_box("Union_BaseConv_SW_PadZ", +16.00 * MM, +18.40 * MM, +35.74 * MM, +42.00 * MM, 26.820 * MM + DZ_TUB, BASE_H - DECK_ROOF_T + 0.40 * MM, mat=mats["deck"]), 'UNION')
    apply_boolean(
        deck,
        add_prism_y(
            "Union_BaseConv_SW_Snap", +36.40 * MM, +41.50 * MM,
            [
                (+15.95 * MM,  25.405 * MM + DZ_TUB),
                (+16.050 * MM, 25.405 * MM + DZ_TUB),
                (+16.520 * MM, 24.700 * MM + DZ_TUB),
                (+16.050 * MM, 24.000 * MM + DZ_TUB),
                (+15.95 * MM,  24.000 * MM + DZ_TUB),
            ],
            mat=mats["deck"]
        ),
        'UNION'
    )
    # NW L-Post (`Y = +58.08..+61.10` > +58.0 north of GPIO plenum!)
    apply_boolean(deck, add_box("Union_BaseConv_NW_W", +15.00 * MM, +16.050 * MM, +58.08 * MM, +61.10 * MM, 25.00 * MM + DZ_TUB, BASE_H - DECK_ROOF_T + 0.40 * MM, mat=mats["deck"]), 'UNION')
    apply_boolean(deck, add_box("Union_BaseConv_NW_WFin", +15.95 * MM, +16.140 * MM, +58.08 * MM, +59.86 * MM, 25.35 * MM + DZ_TUB, BASE_H - DECK_ROOF_T + 0.40 * MM, mat=mats["deck"]), 'UNION')
    apply_boolean(deck, add_box("Union_BaseConv_NW_N", +15.00 * MM, +22.00 * MM, +59.860 * MM, +61.10 * MM, 25.00 * MM + DZ_TUB, BASE_H - DECK_ROOF_T + 0.40 * MM, mat=mats["deck"]), 'UNION')
    apply_boolean(deck, add_box("Union_BaseConv_NW_PadZ", +16.00 * MM, +21.50 * MM, +58.08 * MM, +59.95 * MM, 26.820 * MM + DZ_TUB, BASE_H - DECK_ROOF_T + 0.40 * MM, mat=mats["deck"]), 'UNION')
    # East Rail + NE `+Y` Stop
    apply_boolean(deck, add_box("Union_BaseConv_E_Wall", +42.350 * MM, +44.00 * MM, +41.40 * MM, +60.75 * MM, 24.00 * MM + DZ_TUB, BASE_H - DECK_ROOF_T + 0.40 * MM, mat=mats["deck"]), 'UNION')
    apply_boolean(deck, add_box("Union_BaseConv_E_Fin", +42.260 * MM, +42.45 * MM, +54.00 * MM, +59.86 * MM, 25.35 * MM + DZ_TUB, BASE_H - DECK_ROOF_T + 0.40 * MM, mat=mats["deck"]), 'UNION')
    apply_boolean(deck, add_box("Union_BaseConv_NE_N", +42.250 * MM, +44.00 * MM, +59.860 * MM, +60.75 * MM, 25.00 * MM + DZ_TUB, BASE_H - DECK_ROOF_T + 0.40 * MM, mat=mats["deck"]), 'UNION')
    apply_boolean(deck, add_box("Union_BaseConv_E_PadZ", +40.40 * MM, +42.45 * MM, +44.50 * MM, +59.85 * MM, 26.820 * MM + DZ_TUB, BASE_H - DECK_ROOF_T + 0.40 * MM, mat=mats["deck"]), 'UNION')
    apply_boolean(
        deck,
        add_prism_y(
            "Union_BaseConv_E_Snap", +53.50 * MM, +58.80 * MM,
            [
                (+42.45 * MM,  25.580 * MM + DZ_TUB),
                (+42.350 * MM, 25.580 * MM + DZ_TUB),
                (+42.100 * MM, 25.180 * MM + DZ_TUB),
                (+42.350 * MM, 24.800 * MM + DZ_TUB),
                (+42.45 * MM,  24.800 * MM + DZ_TUB),
            ],
            mat=mats["deck"]
        ),
        'UNION'
    )

    # 1c) Optional Modular NeoPixel Jewel 7 (`#2226`) + 1.0-Inch (`Ø25.40 mm`) Watch-Glass / `5k` / `5l` Bezel (`JEWEL_X = +35.00, JEWEL_Y = +30.50 mm`):
    jewel_collar = add_cyl("Union_Deck_JewelCollar", JEWEL_X, JEWEL_Y, 27.04 * MM + DZ_TUB, BASE_H - DECK_ROOF_T + 0.40 * MM, 14.65 * MM, mat=mats["deck"], vertices=64)
    apply_boolean(deck, jewel_collar, 'UNION')
    cut_jewel_ap = add_revolved_profile_z(
        "Cut_Deck_JewelWatchGlassSeat", JEWEL_X, JEWEL_Y,
        [
            (26.30 * MM + DZ_TUB, 11.820 * MM),
            (28.28 * MM + DZ_TUB, 11.820 * MM),
            (29.88 * MM + DZ_TUB, 12.865 * MM),
            (BASE_H + 0.80 * MM,  12.865 * MM),
        ],
        segs=64
    )
    apply_boolean(deck, cut_jewel_ap, 'DIFFERENCE')
    for sy_j in (+1, -1):
        y_in_j = JEWEL_Y + sy_j * 9.35 * MM
        y_out_j = JEWEL_Y + sy_j * 13.00 * MM
        jb_arm = add_prism_y(
            f"Union_JewelBossArm_{sy_j}", min(y_in_j, y_out_j), max(y_in_j, y_out_j),
            [
                (JEWEL_X - 0.14 * MM, 27.02 * MM + DZ_TUB),
                (JEWEL_X + 0.14 * MM, 27.02 * MM + DZ_TUB),
                (JEWEL_X + 0.00 * MM, 27.06 * MM + DZ_TUB),
            ],
            mat=mats["deck"]
        )
        jb_root = add_box(
            f"Union_JewelBossRoot_{sy_j}",
            JEWEL_X - 0.75 * MM, JEWEL_X + 0.75 * MM,
            min(JEWEL_Y + sy_j * 12.92 * MM, JEWEL_Y + sy_j * 14.10 * MM),
            max(JEWEL_Y + sy_j * 12.92 * MM, JEWEL_Y + sy_j * 14.10 * MM),
            27.02 * MM + DZ_TUB, 29.75 * MM + DZ_TUB, mat=mats["deck"]
        )
        apply_boolean(jb_arm, jb_root, 'UNION')
        apply_boolean(deck, jb_arm, 'UNION')
    apply_boolean(deck, add_revolved_profile_z("Cut_Deck_JewelUpperSeatClr", JEWEL_X, JEWEL_Y, [(28.28 * MM + DZ_TUB, 11.820 * MM), (29.88 * MM + DZ_TUB, 12.865 * MM), (BASE_H + 0.80 * MM, 12.865 * MM)], segs=64), 'DIFFERENCE')
    for sx_j in (-1, 1):
        j_notch = add_prism_y(
            f"Cut_JewelSnapNotch_{sx_j}", JEWEL_Y - 2.35 * MM, JEWEL_Y - 1.05 * MM,
            [
                (JEWEL_X + sx_j * 11.45 * MM, 27.15 * MM + DZ_TUB),
                (JEWEL_X + sx_j * 12.06 * MM, 28.05 * MM + DZ_TUB),
                (JEWEL_X + sx_j * 11.45 * MM, 28.98 * MM + DZ_TUB),
            ],
        )
        apply_boolean(deck, j_notch, 'DIFFERENCE')

    # 2) Upper-Left Captive Power/Charge Status Pill Lens Seat (`PILL_X = -35.00, PILL_Y = +30.50`; reinforced `r_outer = 2.85 mm` + `0.90 mm` flare & `3.55 mm` deep bore!)
    cut_pill = add_stadium_loft_z(
        "Cut_Deck_PillBtn", PILL_BTN_X, PILL_BTN_Y,
        [
            (BASE_H - DECK_ROOF_T - 1.2 * MM, PILL_BTN_W + 2.00 * MM, PILL_BTN_D + 2.00 * MM),
            (BASE_H - 1.95 * MM,              PILL_BTN_W + 2.00 * MM, PILL_BTN_D + 2.00 * MM),
            (BASE_H - 0.65 * MM,              PILL_BTN_W + 0.24 * MM, PILL_BTN_D + 0.24 * MM),
            (BASE_H + 1.00 * MM,              PILL_BTN_W + 0.24 * MM, PILL_BTN_D + 0.24 * MM),
        ],
        segs=24
    )
    apply_boolean(deck, cut_pill, 'DIFFERENCE')
    for ptag_b, pbx_b, pby_b in (("W", -45.50 * MM, +30.50 * MM), ("N", -35.00 * MM, +38.30 * MM)):
        add_crush_rib_boss(deck, f"PillSub_GB_{ptag_b}", pbx_b, pby_b, BASE_H - DECK_ROOF_T, 25.70 * MM + DZ_TUB, 2.85 * MM, 1.15 * MM, 0.86 * MM, 3.55 * MM, flare=0.90 * MM, flare_h=0.90 * MM)

    # 3) Lower-Left Sculpted 35-deg Circular Thumb Ring + 4-Screw Symmetric Cross D-Pad Cutout (`1.15 mm` guide walls + `4x DPadSub_M3` reinforced `r_outer = 2.95 mm` bosses!)
    dpad_ring = add_v_groove_circle_z("Cut_Deck_DPadThumbRing", DPAD_X, DPAD_Y, radius=DPAD_DISH_R, depth=0.44 * MM, half_width=0.42 * MM, z_surf=BASE_H, segs=64)
    apply_boolean(deck, dpad_ring, 'DIFFERENCE')
    for dtag_z, sx_dz, sy_dz, wx_dz, wy_dz in (
        ("UP",    DPAD_X,                     DPAD_Y + 18.58 * MM, 11.60 * MM, 0.56 * MM),
        ("DOWN",  DPAD_X,                     DPAD_Y - 18.58 * MM, 11.60 * MM, 0.56 * MM),
        ("LEFT",  DPAD_X - 18.58 * MM,        DPAD_Y,              0.56 * MM, 11.60 * MM),
        ("RIGHT", DPAD_X + 18.58 * MM,        DPAD_Y,              0.56 * MM, 11.60 * MM),
    ):
        apply_boolean(deck, add_box(f"Union_Deck_DPadSwStop_{dtag_z}", sx_dz - wx_dz * 0.5, sx_dz + wx_dz * 0.5, sy_dz - wy_dz * 0.5, sy_dz + wy_dz * 0.5, 28.835 * MM + DZ_TUB, BASE_H - DECK_ROOF_T + 0.40 * MM, mat=mats["deck"]), 'UNION')
    cut_dpad = add_cross_loft_z(
        "Cut_Deck_DPadCross", DPAD_X, DPAD_Y,
        [
            (28.00 * MM + DZ_TUB, DPAD_SPAN + 2.00 * MM, DPAD_ARM_W + 2.00 * MM),
            (29.35 * MM + DZ_TUB, DPAD_SPAN + 2.00 * MM, DPAD_ARM_W + 2.00 * MM),
            (30.25 * MM + DZ_TUB, DPAD_SPAN + 0.22 * MM, DPAD_ARM_W + 0.22 * MM),
            (BASE_H + 1.00 * MM,  DPAD_SPAN + 0.22 * MM, DPAD_ARM_W + 0.22 * MM),
        ]
    )
    apply_boolean(deck, cut_dpad, 'DIFFERENCE')
    dpad_boss_coords = DPAD_BOSS_COORDS
    for bi, (bpx, bpy_c) in enumerate(dpad_boss_coords):
        add_crush_rib_boss(deck, f"DPadSub_M3_{bi}", bpx, bpy_c, BASE_H - DECK_ROOF_T, 26.43 * MM + DZ_TUB, 2.95 * MM, 1.18 * MM, 0.88 * MM, 2.92 * MM, flare=1.00 * MM, flare_h=1.05 * MM)

    # 4) Lower-Right Colorful 4-Button Diamond Wells (`4x ActSub_M3` reinforced `r_outer = 2.95 mm` + `1.00 mm` flare bosses added BEFORE wells so `r = 7.28 mm` wells stay 100% cylindrical!)
    for bi, (apx, apy) in enumerate(ACT_BOSS_COORDS):
        add_crush_rib_boss(deck, f"ActSub_M3_{bi}", apx, apy, BASE_H - DECK_ROOF_T, 23.88 * MM + DZ_TUB, 2.95 * MM, 1.18 * MM, 0.88 * MM, 5.40 * MM, flare=1.00 * MM, flare_h=1.05 * MM)
    for bname, bx, by in (
        ("S", BTN_SOUTH_X, BTN_SOUTH_Y),
        ("E", BTN_EAST_X, BTN_EAST_Y),
        ("N", BTN_NORTH_X, BTN_NORTH_Y),
        ("W", BTN_WEST_X, BTN_WEST_Y),
    ):
        apply_boolean(deck, add_box(f"Union_Deck_BtnSwStop_{bname}", bx - 6.10 * MM, bx + 6.10 * MM, by - 6.10 * MM, by + 6.10 * MM, 25.750 * MM + DZ_TUB, BASE_H - DECK_ROOF_T + 0.40 * MM, mat=mats["deck"]), 'UNION')
        bwell = add_revolved_profile_z(
            f"Cut_Deck_BtnWell_{bname}", bx, by,
            [
                (23.70 * MM + DZ_TUB, 7.28 * MM),
                (30.10 * MM + DZ_TUB, 7.28 * MM),
                (31.10 * MM + DZ_TUB, BTN_WELL_R),
                (BASE_H + 1.00 * MM,  BTN_WELL_R),
            ],
            segs=48
        )
        apply_boolean(deck, bwell, 'DIFFERENCE')

    # 5) Boss-Free `26.0 x 26.0 x 4.2 mm` Sky-Facing `u.FL` GPS Ceramic Patch Ceiling Window (`GPS_X = -38.00, GPS_Y = +11.70 mm`, trimmed at `X <= -29.20 mm` for wide-open `#3885` speaker drop-in!):
    for gy_tag, gy_in, gy_out in (("N", +24.95 * MM, +26.00 * MM), ("S", -1.45 * MM, -2.50 * MM)):   # current: fixed (patch pocket Y -0.60..+24.85)
        g_bar = add_prism_x(
            f"Union_Deck_GPSPatchGuide_{gy_tag}", -48.50 * MM, (-29.20 if gy_tag == "N" else -36.60) * MM,   # S bar ends West of the D-pad UP switch
            [
                (min(gy_in, gy_out), BASE_H - DECK_ROOF_T + 0.35 * MM),
                (max(gy_in, gy_out), BASE_H - DECK_ROOF_T + 0.35 * MM),
                (0.5 * (gy_in + gy_out), 27.80 * MM + DZ_TUB),
            ],
            mat=mats["deck"]
        )
        apply_boolean(deck, g_bar, 'UNION')

    # 6) Minimal, Open Anti-Rattle Battery & WAGO Hold-Down Struts (`0.0 mm^2` overhang when printed 180 deg, trimmed shorter so wires drape freely!):
    for bpad_i, (bpx0, bpx1, bpy0, bpy1) in enumerate((
        (-35.5 * MM, -23.5 * MM, -50.2 * MM, -42.5 * MM),
        (+23.5 * MM, +31.0 * MM, -50.2 * MM, -42.5 * MM),
    )):
        bpad = add_box(f"BattHoldDownPad_{bpad_i}", bpx0, bpx1, bpy0, bpy1, BATT_Z1 + 1.50 * MM, BASE_H - DECK_ROOF_T + 0.40 * MM, mat=mats["deck"], bevel=0.8 * MM, bevel_xy_only=True)
        apply_exact_boolean(deck, bpad, 'UNION')
    for bsn_i, (bsx0, bsx1, bsy0, bsy1) in enumerate((
        (BATT_X0 - BATT_BAY_CLR - 1.15 * MM, BATT_X0 - BATT_BAY_CLR, -50.0 * MM, -42.5 * MM),
        (BATT_X1 + BATT_BAY_CLR, BATT_X1 + BATT_BAY_CLR + 1.15 * MM, -50.0 * MM, -42.5 * MM),
        (-23.50 * MM, -19.50 * MM, BATT_Y0 - BATT_BAY_CLR - 1.15 * MM, BATT_Y0 - BATT_BAY_CLR),
        (-22.00 * MM, -17.50 * MM, BATT_Y1 + 0.55 * MM, BATT_Y1 + 1.55 * MM),
    )):
        bsn = add_box(f"BattXYSnugger_{bsn_i}", bsx0, bsx1, bsy0, bsy1, BATT_Z1 - 3.00 * MM, BASE_H - DECK_ROOF_T + 0.40 * MM, mat=mats["deck"])   # current: follows the raised battery
        apply_exact_boolean(deck, bsn, 'UNION')

    #    - current: the deck-hung WAGO hold-down caps / snuggers are gone: the blocks now stand entries-up in floor trays and the
    #      10 mm above their entries is a reserved wire-bend zone (PDVT `v024_wiring_room` audit).

    #    - No fan keep-out ring over the speaker: the Pi 5 Active Cooler (Z <= 17.0) sits fully underneath the solid #3885
    #      PCB, so the underside over the speaker is a flat, unobstructed Z = 29.55 ceiling with 51 full-circle grille holes
    #      + 4 round Spk3885_M2 bosses.

    # 7) Continuous Self-Aligning Perimeter Registration Tongue (`Z = 22.25 .. 23.60 mm`, `1.35 mm` drop, `0.18 mm`
    #    per-side clearance inside `WALL = 2.20 mm` tub wall, `1.00 mm` thick, `0.40 mm x 45-deg` lead-in chamfer + `32.7-deg`
    #    supportless inner transition to `Cut_Deck_Underside`) + 6x PLA Cantilever Snap Latches (`L = 9.00 mm`, `t = 1.28 mm`,
    #    `u = 0.55 mm` undercut, `strain = 1.30% <= 2.0%`) + Front (-Y) Pry Notch!
    z_tng_bot = TUB_H - SNAP_TONGUE_DROP
    deck_tongue = add_rounded_rect_loft_z(
        "Union_Deck_SnapTongue",
        -W * 0.5, W * 0.5, -D * 0.5, LID_BODY_Y_MAX,
        r_corner=R_CORNER,
        z_insets=[
            (z_tng_bot,                       SNAP_TONGUE_OUT_INSET + SNAP_TONGUE_LEAD),
            (z_tng_bot + SNAP_TONGUE_LEAD,    SNAP_TONGUE_OUT_INSET),
            (TUB_H + 0.75 * MM,               SNAP_TONGUE_OUT_INSET),
        ],
        segs_corner=16, mat=mats["deck"]
    )
    deck_tongue_in = add_rounded_rect_loft_z(
        "Cut_Deck_SnapTongue_Inner",
        -W * 0.5, W * 0.5, -D * 0.5, LID_BODY_Y_MAX,
        r_corner=R_CORNER,
        z_insets=[
            (z_tng_bot - 0.30 * MM,           SNAP_TONGUE_IN_INSET),
            (TUB_H,                           SNAP_TONGUE_IN_INSET),
            (TUB_H + 0.70 * MM,               WALL + STEP_INSET - 0.02 * MM),
            (TUB_H + 1.10 * MM,               WALL + STEP_INSET - 0.02 * MM),
        ],
        segs_corner=16
    )
    apply_boolean(deck_tongue, deck_tongue_in, 'DIFFERENCE')
    # Trim keep-out zones on `Union_Deck_SnapTongue` (rear hinge, FL/FR/RR closure pillars + webs, USB-C + #4755, WAGOSnugYS, and 6 latch windows)
    tongue_keepouts_base = [
        ("RearHinge", -W * 0.5 - 1.0 * MM, +W * 0.5 + 1.0 * MM, +58.50 * MM, +D * 0.5 + 2.0 * MM),
        ("FL_Corner", -W * 0.5 - 1.0 * MM, -38.00 * MM,         -D * 0.5 - 1.0 * MM, -43.50 * MM),
        ("FR_Corner", +38.00 * MM,         +W * 0.5 + 1.0 * MM, -D * 0.5 - 1.0 * MM, -43.50 * MM),
        ("RR_Pillar", +32.00 * MM,         +W * 0.5 + 1.0 * MM, -1.60 * MM,          +4.60 * MM),
        ("USBC_Chg",  -11.50 * MM,         +24.00 * MM,         -D * 0.5 - 1.0 * MM, -65.00 * MM),
        ("WagoSnugL", -38.00 * MM,         -32.80 * MM,         -D * 0.5 - 1.0 * MM, -65.00 * MM),
        ("WagoSnugR", +38.60 * MM,         +44.00 * MM,         -D * 0.5 - 1.0 * MM, -65.00 * MM),
    ]
    for ktag, kx0, kx1, ky0, ky1 in tongue_keepouts_base:
        apply_boolean(deck_tongue, add_box(f"Cut_DeckTongue_{ktag}", kx0, kx1, ky0, ky1, z_tng_bot - 0.50 * MM, TUB_H + 1.20 * MM), 'DIFFERENCE')
    for ltag, lside, lpos in BASE_SNAP_SPECS:
        apply_boolean(
            deck_tongue,
            add_wall_prism_inset(
                f"Cut_DeckTongue_LatchWin_{ltag}", lside, lpos, SNAP_LATCH_W + 1.20 * MM,
                [
                    (1.20 * MM, z_tng_bot - 0.50 * MM),
                    (4.20 * MM, z_tng_bot - 0.50 * MM),
                    (4.20 * MM, TUB_H + 1.20 * MM),
                    (1.20 * MM, TUB_H + 1.20 * MM),
                ]
            ),
            'DIFFERENCE'
        )
    apply_boolean(deck, deck_tongue, 'UNION')

    # Carve 6x Root Stress-Relief V-Grooves + Union 6x PLA Cantilever Snap Latches onto `2_Upper_Control_Deck`
    for ltag, lside, lpos in BASE_SNAP_SPECS:
        rgroove = add_wall_prism_inset(
            f"Cut_Deck_LatchRootGroove_{ltag}", lside, lpos, SNAP_LATCH_W + 1.20 * MM,
            [
                (1.55 * MM,  TUB_H - 0.20 * MM),
                (2.38 * MM,  TUB_H - 0.20 * MM),
                (2.38 * MM,  TUB_H + 0.45 * MM),
                (1.965 * MM, TUB_H + 1.60 * MM),
                (1.55 * MM,  TUB_H + 0.45 * MM),
            ]
        )
        apply_boolean(deck, rgroove, 'DIFFERENCE')
        dlatch = add_wall_prism_inset(
            f"Union_Deck_SnapLatch_{ltag}", lside, lpos, SNAP_LATCH_W,
            [
                (2.38 * MM, 26.40 * MM + DZ_TUB),
                (2.80 * MM, 26.40 * MM + DZ_TUB),
                (3.66 * MM, 25.00 * MM + DZ_TUB),
                (3.66 * MM, 15.35 * MM + DZ_TUB),
                (3.26 * MM, 14.95 * MM + DZ_TUB),
                (2.55 * MM, 14.95 * MM + DZ_TUB),
                (1.65 * MM, 15.85 * MM + DZ_TUB),
                (1.65 * MM, 16.20 * MM + DZ_TUB),
                (2.38 * MM, 17.30 * MM + DZ_TUB),
                (2.38 * MM, 25.20 * MM + DZ_TUB),
            ],
            mat=mats["deck"]
        )
        apply_boolean(deck, dlatch, 'UNION')
    # Front (-Y) Fingernail/Spudger Pry Notch upper half at X = -15.50 mm
    apply_boolean(
        deck,
        add_wall_prism_inset(
            "Cut_Deck_PryNotch", "S", -15.50 * MM, 6.00 * MM,
            [
                (-0.30 * MM, TUB_H - 0.30 * MM),
                (+0.80 * MM, TUB_H - 0.30 * MM),
                (+0.80 * MM, TUB_H),
                (-0.30 * MM, TUB_H + 1.40 * MM),
            ]
        ),
        'DIFFERENCE'
    )

    clean_manifold_mesh(deck)

    # =========================================================================
    # STL 7a, 7b & 7c: CLAMSHELL CLICK-HINGE CARTRIDGE (RIGHT) + PRINTED PIVOT / SPLIT HINGE SLEEVE (LEFT)
    #                  + 2-PIECE SPLIT OPEN-TOP LAY-IN RIBBON BARREL
    # (Engineered for vertical end-face printing -> 0 supports + zero connector threading.)
    # The assembly uses the right knuckle at HINGE_KEY_CLOCK_DEG; both clock variants are exported.
    # =========================================================================
    hk_left = build_hinge_knuckle_left(mats["hinge"])
    hk_right = build_hinge_knuckle_right(HINGE_KEY_CLOCK_DEG, mats["hinge"], add_zero_notch=(HINGE_KEY_CLOCK_DEG == 0.0))
    bpy.ops.object.select_all(action='DESELECT')
    hk_left.select_set(True)
    hk_right.select_set(True)
    bpy.context.view_layer.objects.active = hk_left
    bpy.ops.object.join()
    hinge_base_obj = bpy.context.active_object
    hinge_base_obj.name = "7a_Hinge_BaseKnuckles"
    move_to_collection(hinge_base_obj, col_shell)

    # =========================================================================
    # UPPER FLIP LID ASSEMBLY (Constructed at 0 deg Closed around `Lid_Pivot_Empty`)
    # =========================================================================
    bpy.ops.object.empty_add(type='PLAIN_AXES', location=(0.0, HINGE_Y, HINGE_Z))
    lid_pivot = bpy.context.active_object
    lid_pivot.name = "Lid_Pivot_Empty"
    move_to_collection(lid_pivot, col_shell)

    lz_split = LID_Z0 + LID_BEZEL_T  # 37.40 mm

    # 7b_Hinge_LidBarrel: see build_hinge_lid_barrel() (integral cartridge stop, no end cap or screw).
    hinge_lid_obj = build_hinge_lid_barrel(mats["hinge"], col=col_shell)

    # 7c_Hinge_RibbonCap = COVERED FRONT RIBBON SKIRT (`X = -17.40 .. +17.40 mm`, lid-frame 200..222 deg):
    #   - R6.60 outer barrel arc continuous with 7b, flat R4.50 inner chord (<= 31.5 deg print overhang), flat end face,
    #   - 3.5 mm screw foot seated under the deep 7b spine (`Y = 64.60..68.10`, land `Z = 31.43`),
    #   - 2x M2x5 pan screws driven UP (lid flat-open at 180 deg) into the spine pilots (`X = -10/+10, Y = 66.30`),
    #   - prints land-down (`rx = 180 deg`) -> 122 mm^2 bed contact, zero supports.
    # The trough TOP stays 100% open so all 3 ribbons lay straight in (zero threading) with 7c on OR off; with 7c on, the
    # -115 deg front view shows only accent-coloured barrel (the service loops sit behind the skirt / spine).
    pieces_7c = CR.seven_c_profile_pieces(arc_segs=18)
    hinge_cap_obj = add_prism_x("7c_Hinge_RibbonCap", -17.40 * MM, +17.40 * MM, [(y * MM, z * MM) for (y, z) in pieces_7c[0]], mat=mats["hinge"], col=col_shell)
    foot_7c = add_prism_x("Union_7c_ScrewFoot", -17.40 * MM, +17.40 * MM, [(y * MM, z * MM) for (y, z) in pieces_7c[1]], mat=mats["hinge"])
    apply_exact_boolean(hinge_cap_obj, foot_7c, 'UNION')
    for ctag, cx_m in (("L", CR.SCREW7C_X[0] * MM), ("R", CR.SCREW7C_X[1] * MM)):
        # Ø2.10 mm clearance shank + Ø4.10 mm head counterbore from below (web 1.15 mm under the spine land)
        apply_exact_boolean(hinge_cap_obj, add_cyl(f"Cut_7c_M2Sh_{ctag}", cx_m, CR.SCREW7C_Y * MM, 27.0 * MM + DZ_TUB, CR.Z7C_LAND * MM + 0.40 * MM, 1.05 * MM, vertices=28), 'DIFFERENCE')
        apply_exact_boolean(hinge_cap_obj, add_cyl(f"Cut_7c_M2CB_{ctag}", cx_m, CR.SCREW7C_Y * MM, 27.0 * MM + DZ_TUB, CR.Z7C_LAND * MM - 1.15 * MM, 2.05 * MM, vertices=32), 'DIFFERENCE')
    clean_manifold_mesh(hinge_cap_obj, collapse_deg_tris=False)

    coupon_hinge = build_hinge_fit_coupon(mat=mats["hinge"], col=col_shell, place_xy=HINGE_COUPON_XY)
    coupon_hinge.hide_render = True

    # =========================================================================
    # STL 3: SLIM ROUNDED UPPER LID BACK SHELL (`3_Top_Lid_Back_Shell` — Prints 180 deg!)
    # =========================================================================
    lid_z_profile = [
        (lz_split, SEAM_CHAMFER),
        (lz_split + SEAM_CHAMFER, 0.0),
    ] + supportless_pebble_fillet_z_insets(lz_split + 0.26 * MM, LID_Z1, h_bot=0.0, h_top=H_PEBBLE_TOP, base_inset=0.0, max_deg=35.0, segs=12)
    top_lid = add_rounded_rect_loft_z(
        "3_Top_Lid_Back_Shell",
        -W * 0.5, W * 0.5, -D * 0.5, LID_BODY_Y_MAX,
        r_corner=R_CORNER, z_insets=lid_z_profile, segs_corner=16,
        mat=mats["lid_back"], col=col_shell
    )
    cav_lid_profile = supportless_pebble_fillet_z_insets(lz_split - 1.0 * MM, LID_Z1 - LID_ROOF_T, h_bot=0.0, h_top=1.8 * MM, base_inset=0.0, max_deg=35.0, segs=6)
    cav_lid = add_rounded_rect_loft_z(
        "Cut_Lid_Interior",
        -W * 0.5 + WALL, W * 0.5 - WALL, -D * 0.5 + WALL, LID_BODY_Y_MAX - WALL,
        r_corner=R_CORNER - WALL, z_insets=cav_lid_profile, segs_corner=12
    )
    apply_boolean(top_lid, cav_lid, 'DIFFERENCE')

    # 1) Mortise pocket in `3_Top_Lid_Back_Shell` rear wall (`Y = +59.95..+66.5, X = -33.05..+32.95, Z <= 41.94 mm`) accepting `7b`'s solid `4.30 mm` Tenon Wings (`0.0 mm^2` overhang when flipped 180 deg!)
    cut_lid_bridge_slot = add_prism_x(
        "Cut_Lid_BridgeSlot", -33.05 * MM, +32.95 * MM,
        [
            (+59.95 * MM, lz_split - 0.50 * MM),
            (+66.50 * MM, lz_split - 0.50 * MM),
            (+66.50 * MM, lz_split + 4.54 * MM),
            (+59.95 * MM, lz_split + 4.54 * MM),
        ]
    )
    apply_boolean(top_lid, cut_lid_bridge_slot, 'DIFFERENCE')

    # 1b) Raised Center `37.20 mm` (`X = -18.60..+18.60 mm`) 3-Ribbon Highway (`+5.41 mm` clear above Sharp 2.7" PCB, `0.0 mm^2` overhang when flipped 180 deg!)
    cut_lid_rib_hwy = add_prism_x(
        "Cut_Lid_RibbonHighway", -18.60 * MM, +18.60 * MM,
        [
            (+59.95 * MM, lz_split - 0.50 * MM),
            (+66.50 * MM, lz_split - 0.50 * MM),
            (+66.50 * MM, 45.20 * MM + DZ_TUB),
            (+59.95 * MM, 45.20 * MM + DZ_TUB),
        ]
    )
    apply_boolean(top_lid, cut_lid_rib_hwy, 'DIFFERENCE')

    # 1c) 2x Reinforced Zero-Insert Trilobular `M2.5` Bosses inside `3_Top_Lid_Back_Shell` (`X = -28.80, +26.20; Y = +62.10 mm`, `r_outer = 2.90 mm` rooted into `Union_LidHingeGusset`!)
    for htag, hx_m in (("L", -28.80 * MM), ("R", +26.20 * MM)):
        boss_z_tip = lz_split + 4.54 * MM
        gusset_lh = add_prism_x(
            f"Union_LidHingeGusset_{htag}", hx_m - 2.90 * MM, hx_m + 2.90 * MM,
            [
                (+59.35 * MM, boss_z_tip),
                (+63.20 * MM, boss_z_tip),
                (+63.20 * MM, 48.00 * MM + DZ_TUB),
                (+60.80 * MM, LID_Z1 - LID_ROOF_T + 0.35 * MM),
                (+59.35 * MM, LID_Z1 - LID_ROOF_T + 0.35 * MM),
            ],
            mat=mats["lid_back"]
        )
        apply_boolean(top_lid, gusset_lh, 'UNION')
        add_crush_rib_boss(top_lid, f"LidHingeGB_{htag}", hx_m, +62.10 * MM, 49.40 * MM + DZ_TUB, boss_z_tip, 2.90 * MM, 1.15 * MM, 0.86 * MM, 5.80 * MM, root_embed=0.20 * MM)

    # 2) 4x Reinforced Zero-Insert Trilobular `M2.5` Corner Bosses inside Lid Back Shell (`r_outer = 3.15 mm` + `1.20 mm` flare + full-height X/Y corner buttress webs!)
    for lname, lx, ly in LID_M3_COORDS:
        add_crush_rib_boss(top_lid, f"LidM3_{lname}", lx, ly, LID_Z1 - LID_ROOF_T, lz_split + 0.05 * MM, 3.15 * MM, 1.18 * MM, 0.88 * MM, 5.20 * MM, flare=1.20 * MM, flare_h=1.50 * MM)
    # 15.5 mm-tall corner bosses get full-height 3.4 mm X + Y buttress webs into the lid outer walls (clipped to the wall
    # mid-plane; all webs live in the corner pockets outside the Waveshare / Sharp / ribbon / mic-harness envelopes).
    lid_clip = add_rounded_rect_loft_z(
        "Clip_LidM3Webs",
        -W * 0.5 + WALL - 0.70 * MM, W * 0.5 - WALL + 0.70 * MM,
        -D * 0.5 + WALL - 0.70 * MM, LID_BODY_Y_MAX - WALL + 0.70 * MM,
        r_corner=R_CORNER - WALL + 0.70 * MM,
        z_insets=[(lz_split + 0.05 * MM, 0.0), (LID_Z1 - LID_ROOF_T + 0.30 * MM, 0.0)], segs_corner=16
    )
    lw = BASE_WEB_T * 0.5
    for lname, lx, ly in LID_M3_COORDS:
        sx_l = -1.0 if lx < 0 else 1.0
        sy_l = -1.0 if ly < 0 else 1.0
        for wi_l, (wx0_l, wx1_l, wy0_l, wy1_l) in enumerate((
            (min(lx, sx_l * W * 0.5), max(lx, sx_l * W * 0.5), ly - lw, ly + lw),
            (lx - lw, lx + lw, min(ly, -D * 0.5 if sy_l < 0 else LID_BODY_Y_MAX), max(ly, -D * 0.5 if sy_l < 0 else LID_BODY_Y_MAX)),
        )):
            web_l = add_box(f"Web_LidM3_{lname}_{wi_l}", wx0_l, wx1_l, wy0_l, wy1_l, lz_split + 0.05 * MM, LID_Z1 - LID_ROOF_T + 0.30 * MM, mat=mats["lid_back"])
            clip_l = lid_clip.copy()
            clip_l.data = lid_clip.data.copy()
            bpy.context.scene.collection.objects.link(clip_l)
            apply_exact_boolean(web_l, clip_l, 'INTERSECT')
            # keep the screw bore + lead-in clear
            apply_boolean(web_l, add_cyl(f"Cut_LidWebBore_{lname}_{wi_l}", lx, ly, lz_split - 1.0 * MM, LID_Z1, 1.55 * MM, vertices=24), 'DIFFERENCE')
            apply_boolean(top_lid, web_l, 'UNION')
    bpy.data.objects.remove(lid_clip, do_unlink=True)

    # 3) Main display, Waveshare 3.5" DSI (upright orientation: ALL 4 Supportless 30.7-deg Rear Counterbored Bosses active -> zero tape!)
    #    PLUS Right-Side Supportless 35-deg Guide Rail (`Guide_MainDisplay_Side_R` on East `+X`, leaving West `-X` 100% open for the real 15-pin DSI ZIF + R1.0 hairpin!)
    ws_standoff_top_z = WS_FRONT_Z + 12.90 * MM  # 49.65 mm
    for ix, wx in enumerate(WS_M25_X):
        for iy, wy in enumerate(WS_M25_Y):
            if (ix, iy) == WS_SKIP_HOLE:
                continue
            wboss = add_cyl(f"Boss_WSRear_{ix}_{iy}", wx, wy, ws_standoff_top_z + 0.04 * MM, LID_Z1 - LID_ROOF_T + 0.45 * MM, 3.05 * MM, vertices=32)
            apply_boolean(top_lid, wboss, 'UNION')
            wcb = add_revolved_profile_z(
                f"Cut_WSRearCBore_{ix}_{iy}", wx, wy,
                [
                    (ws_standoff_top_z - 0.8 * MM, 1.40 * MM),
                    (ws_standoff_top_z + 1.90 * MM, 1.40 * MM),
                    (LID_Z1 - 1.50 * MM,            2.50 * MM),   # 30.7-deg supportless cone (<35 deg!) + 1.90 mm clamp web
                    (LID_Z1 + 0.80 * MM,            2.50 * MM),
                ],
                segs=32
            )
            apply_boolean(top_lid, wcb, 'DIFFERENCE')
    x_in_r = +(WS_MOD_W * 0.5 + 0.65 * MM)   # rail moved to the +X (East) edge; -X is the real upright DSI ZIF side
    x_out_r = +(WS_MOD_W * 0.5 + 2.40 * MM)
    guide_rail_r = add_prism_y(
        "Guide_MainDisplay_Side_R", WS_Y - 6.0 * MM, WS_Y + 10.0 * MM,
        [
            (x_in_r,             WS_FRONT_Z + 11.15 * MM),
            (x_in_r,             LID_Z1 - LID_ROOF_T + 0.40 * MM),
            (x_out_r,            LID_Z1 - LID_ROOF_T + 0.40 * MM),
            (x_out_r,            WS_FRONT_Z + 9.15 * MM),
            (x_in_r + 1.15 * MM, WS_FRONT_Z + 9.15 * MM),
        ],
        mat=mats["lid_back"]
    )
    apply_boolean(top_lid, guide_rail_r, 'UNION')

    # 4) Slimmed Rear Upper Camera Module 3 Aperture & Mounting Feet (`r_outer = 1.85 mm` = Ø3.70 mm slim bosses + recessed `r = 9.55 mm` collar -> generous SMD clearance around Cam 3 holes!)
    cam_pcb_top_z = LID_Z1 - 4.05 * MM
    cam_seat_ring = add_cyl("Ring_CamInnerWall", CAM_X, CAM_Y, cam_pcb_top_z + 1.45 * MM, LID_Z1 - LID_ROOF_T + 0.4 * MM, 9.55 * MM, vertices=48)
    apply_boolean(top_lid, cam_seat_ring, 'UNION')
    for ix, cmx in enumerate(CAM_M2_X):
        for iy, cmy in enumerate(CAM_M2_Y):
            # Slimmed Ø3.70 mm (`r_outer = 1.85 mm`) blind M2 crush-rib bosses (was Ø4.70 mm + Ø6.30 mm flare crowding Cam 3 SMD components!)
            add_crush_rib_boss(top_lid, f"Cam3_GB_{ix}_{iy}", cmx, cmy, LID_Z1 - LID_ROOF_T, cam_pcb_top_z + 0.03 * MM, 1.85 * MM, 0.98 * MM, 0.76 * MM,
                               (LID_Z1 - CAM_BOSS_SKIN) - (cam_pcb_top_z + 0.03 * MM), flare=0.30 * MM, flare_h=0.55 * MM)
    cam_ap_cone = add_revolved_profile_z(
        "Cut_Lid_CamApertureCone", CAM_X, CAM_Y,
        [
            (cam_pcb_top_z - 0.15 * MM, 8.55 * MM),
            (LID_Z1 - 1.15 * MM,        8.55 * MM),
            (LID_Z1 + 0.05 * MM,        8.05 * MM),
            (LID_Z1 + 1.50 * MM,        8.05 * MM),
        ],
        segs=56
    )
    apply_boolean(top_lid, cam_ap_cone, 'DIFFERENCE')

    # 5) Rear Captive Pill Status Indicator Conical Zero-Rattle Seat (`REAR_PILL_X, REAR_PILL_Y` -> `0.12 mm` XY play & `0` overhang!)
    cut_rear_pill = add_stadium_loft_z(
        "Cut_Lid_RearPill", REAR_PILL_X, REAR_PILL_Y,
        [
            (LID_Z1 - LID_ROOF_T - 1.2 * MM, REAR_PILL_W + 1.52 * MM, REAR_PILL_D + 1.52 * MM),
            (LID_Z1 - 1.21 * MM,             REAR_PILL_W + 1.52 * MM, REAR_PILL_D + 1.52 * MM),
            (LID_Z1 - 0.06 * MM,             REAR_PILL_W - 0.23 * MM, REAR_PILL_D - 0.23 * MM),
            (LID_Z1 + 1.00 * MM,             REAR_PILL_W - 0.23 * MM, REAR_PILL_D - 0.23 * MM),
        ],
        segs=20
    )
    apply_boolean(top_lid, cut_rear_pill, 'DIFFERENCE')

    # 6) Header-Ready Top-Crest `Ø14.0 mm` `INMP441` I2S MEMS Microphone Cup (`LID_MIC_X = +34.80, LID_MIC_Y = -53.60 mm`, reinforced `r_outer = 2.75 mm` + `0.85 mm` flare bosses!):
    lid_mic_boss_tip_z = 50.26 * MM + DZ_TUB
    mic_offsets = [(0.0, 0.0)] + [(2.2 * MM * math.cos(k * math.pi / 3.0), 2.2 * MM * math.sin(k * math.pi / 3.0)) for k in range(6)]
    for mi, (mdx, mdy) in enumerate(mic_offsets):
        mdot = add_cyl(f"Cut_Lid_MicDot_{mi}", LID_MIC_X + mdx, LID_MIC_Y + mdy, LID_Z1 - LID_ROOF_T - 2.0 * MM, LID_Z1 + 0.8 * MM, 0.58 * MM, vertices=18)
        apply_boolean(top_lid, mdot, 'DIFFERENCE')
    inmp_ring_outer = add_cyl("Union_Lid_INMP441_Ring", LID_MIC_X, LID_MIC_Y, 50.00 * MM + DZ_TUB, LID_Z1 - LID_ROOF_T + 0.35 * MM, 8.50 * MM, mat=mats["lid_back"], vertices=48)
    apply_boolean(top_lid, inmp_ring_outer, 'UNION')
    inmp_ring_bore = add_revolved_profile_z(
        "Cut_Lid_INMP441_Seat", LID_MIC_X, LID_MIC_Y,
        [
            (49.60 * MM + DZ_TUB, INMP441_CUP_R + 0.23 * MM),
            (50.30 * MM + DZ_TUB, INMP441_CUP_R),
            (53.10 * MM + DZ_TUB, INMP441_CUP_R),
        ],
        segs=48
    )
    apply_boolean(top_lid, inmp_ring_bore, 'DIFFERENCE')
    # Restore raised central Ø8.10 mm (`r = 4.05 mm`) acoustic seal island, leaving `r = 4.05..7.22 mm` as a `1.20 mm` deep 360-deg solder-pin relief moat!
    inmp_seal_island = add_cyl("Union_Lid_MicSealIsland", LID_MIC_X, LID_MIC_Y, 51.90 * MM + DZ_TUB, LID_Z1 - LID_ROOF_T + 0.35 * MM, 4.05 * MM, mat=mats["lid_back"], vertices=36)
    for mi, (mdx, mdy) in enumerate(mic_offsets):
        apply_boolean(inmp_seal_island, add_cyl(f"Cut_MicIslandDot_{mi}", LID_MIC_X + mdx, LID_MIC_Y + mdy, 51.40 * MM + DZ_TUB, LID_Z1 + 0.5 * MM, 0.58 * MM, vertices=18), 'DIFFERENCE')
    apply_boolean(top_lid, inmp_seal_island, 'UNION')
    # Shallow 0.15 mm breathable acoustic gasket pocket inside the 7-dot rosette
    apply_boolean(top_lid, add_cyl("Cut_Lid_MicMeshSeat", LID_MIC_X, LID_MIC_Y, 51.80 * MM + DZ_TUB, 52.05 * MM + DZ_TUB, 3.00 * MM, vertices=28), 'DIFFERENCE')
    # Open `11.6 mm` wide East slot through `Union_Lid_INMP441_Ring` (`X = LID_MIC_X + 2.0 .. +9.2 mm`) so straight or 90-deg 6-pin headers exit East cleanly!
    apply_boolean(
        top_lid,
        add_box("Cut_Lid_MicEastHeaderSlot", LID_MIC_X + 2.00 * MM, LID_MIC_X + 9.20 * MM, LID_MIC_Y - 5.80 * MM, LID_MIC_Y + 5.80 * MM, 49.50 * MM + DZ_TUB, 52.85 * MM + DZ_TUB),
        'DIFFERENCE'
    )
    for sy in (-1, 1):
        add_crush_rib_boss(top_lid, f"INMP441_Lid_M25_{sy}", LID_MIC_X, LID_MIC_Y + sy * INMP441_BOSS_DY, LID_Z1 - LID_ROOF_T, lid_mic_boss_tip_z, 2.75 * MM, 1.15 * MM, 0.86 * MM, 2.55 * MM, flare=0.85 * MM, flare_h=0.85 * MM)
    # the r 2.75 bosses at +-9.60 mm (and their root flares) reach r 6.85 < the Ø14.0 mic board (r 7.00). Trim just the two
    #       boss intrusions back to the cup wall (local cutters 0.02 mm past r 7.40 / the moat ceiling so no faces are coplanar);
    #       the board then drops in with 0.40 mm radial room and the boss wall on the cup side stays 1.03 mm.
    for sy in (-1, 1):
        mic_trim = add_cyl(f"Cut_Lid_INMP441_BossTrim_{sy}", LID_MIC_X, LID_MIC_Y, 49.40 * MM + DZ_TUB, 53.12 * MM + DZ_TUB, INMP441_CUP_R + 0.02 * MM, vertices=96)
        y_a, y_b = LID_MIC_Y + sy * 5.00 * MM, LID_MIC_Y + sy * 8.20 * MM
        apply_exact_boolean(mic_trim, add_box(f"Keep_Lid_INMP441_BossTrim_{sy}", LID_MIC_X - 4.20 * MM, LID_MIC_X + 4.20 * MM, min(y_a, y_b), max(y_a, y_b),
                                              49.00 * MM + DZ_TUB, 53.60 * MM + DZ_TUB), 'INTERSECT')
        apply_boolean(top_lid, mic_trim, 'DIFFERENCE')
    # Keep inner Ø14.44 mm INMP441 PCB cup 100% cylindrical after reinforced boss union!
    apply_boolean(top_lid, add_cyl("Cut_Lid_INMP441_BoreKeep", LID_MIC_X, LID_MIC_Y, 49.50 * MM + DZ_TUB, 51.88 * MM + DZ_TUB, 7.22 * MM, vertices=48), 'DIFFERENCE')
    # Re-open the 7 microphone sound ports last. The ring union above refills the first port cuts and the cup bore stops
    # 0.15 mm below the ring top, so without this pass every port stays closed by a 0.15 mm skin of plastic.
    for mi, (mdx, mdy) in enumerate(mic_offsets):
        apply_boolean(top_lid, add_cyl(f"Cut_Lid_MicPortReopen_{mi}", LID_MIC_X + mdx, LID_MIC_Y + mdy, 51.40 * MM + DZ_TUB, LID_Z1 + 0.8 * MM, 0.58 * MM, vertices=18), 'DIFFERENCE')

    # 7) Snap-In Upper Flip-Lid `12-Pin 0.5mm-to-DIP 2.54mm / 1"x1" FFC Converter` Cradle:
    lid_conv_cx, lid_conv_cy = CR.LID_CONV_CX * MM, CR.LID_CONV_CY * MM
    lid_conv_ped = add_box(
        "Union_LidConv_CradleBody",
        lid_conv_cx - 14.95 * MM, lid_conv_cx + 14.90 * MM,
        lid_conv_cy - 14.35 * MM, lid_conv_cy + 14.35 * MM,
        44.10 * MM + DZ_TUB, LID_Z1 - LID_ROOF_T + 0.40 * MM,
        mat=mats["lid_back"], bevel=1.6 * MM, bevel_xy_only=True
    )
    apply_boolean(lid_conv_ped, add_box("Cut_LidConv_MainPocket", lid_conv_cx - 13.30 * MM, lid_conv_cx + 13.30 * MM, lid_conv_cy - 12.90 * MM, lid_conv_cy + 12.90 * MM, 43.15 * MM + DZ_TUB, 46.470 * MM + DZ_TUB), 'DIFFERENCE')
    apply_boolean(lid_conv_ped, add_box("Cut_LidConv_SolderTrough", lid_conv_cx - 11.40 * MM, lid_conv_cx + 11.40 * MM, lid_conv_cy - 11.40 * MM, lid_conv_cy + 5.50 * MM, 46.45 * MM + DZ_TUB, 49.27 * MM + DZ_TUB), 'DIFFERENCE')
    apply_boolean(lid_conv_ped, add_box("Cut_LidConv_SouthZIFMouth", lid_conv_cx - 7.00 * MM, lid_conv_cx + 7.00 * MM, lid_conv_cy + 8.00 * MM, lid_conv_cy + 15.00 * MM, 42.65 * MM + DZ_TUB, 46.470 * MM + DZ_TUB), 'DIFFERENCE')
    apply_boolean(lid_conv_ped, add_box("Cut_LidConv_NorthWireSlot", lid_conv_cx - 7.00 * MM, lid_conv_cx + 7.00 * MM, lid_conv_cy - 15.00 * MM, lid_conv_cy - 8.00 * MM, 42.65 * MM + DZ_TUB, 48.45 * MM + DZ_TUB), 'DIFFERENCE')
    for sx_lc in (-1, 1):
        apply_boolean(lid_conv_ped, add_box(f"Union_LidConv_SnugX_{sx_lc}", lid_conv_cx + sx_lc * 13.20 * MM - 0.14 * MM, lid_conv_cx + sx_lc * 13.20 * MM + 0.14 * MM, lid_conv_cy - 8.50 * MM, lid_conv_cy + 8.50 * MM, 45.000 * MM + DZ_TUB, 46.55 * MM + DZ_TUB, mat=mats["lid_back"]), 'UNION')
        for sy_sn in (-1, 1):
            apply_boolean(
                lid_conv_ped,
                add_prism_y(
                    f"Union_LidConv_SnapX_{sx_lc}_{sy_sn}", lid_conv_cy + sy_sn * 8.20 * MM - 1.00 * MM, lid_conv_cy + sy_sn * 8.20 * MM + 1.00 * MM,
                    [
                        (lid_conv_cx + sx_lc * 13.35 * MM, 45.360 * MM + DZ_TUB),
                        (lid_conv_cx + sx_lc * 13.30 * MM, 45.360 * MM + DZ_TUB),
                        (lid_conv_cx + sx_lc * 12.97 * MM, 44.835 * MM + DZ_TUB),
                        (lid_conv_cx + sx_lc * 13.30 * MM, 44.450 * MM + DZ_TUB),
                        (lid_conv_cx + sx_lc * 13.35 * MM, 44.450 * MM + DZ_TUB),
                    ],
                    mat=mats["lid_back"]
                ),
                'UNION'
            )
    for sy_lc in (-1, 1):
        for sx_c2 in (-1, 1):
            apply_boolean(lid_conv_ped, add_box(f"Union_LidConv_SnugY_{sy_lc}_{sx_c2}", lid_conv_cx + sx_c2 * 9.80 * MM - 1.50 * MM, lid_conv_cx + sx_c2 * 9.80 * MM + 1.50 * MM, lid_conv_cy + sy_lc * 12.50 * MM - 0.44 * MM, lid_conv_cy + sy_lc * 12.50 * MM + 0.44 * MM, 45.000 * MM + DZ_TUB, 46.55 * MM + DZ_TUB, mat=mats["lid_back"]), 'UNION')
    apply_boolean(top_lid, lid_conv_ped, 'UNION')

    # 8) WIDE-OPEN, FENCE-FREE LID INTERIOR ("let ribbons lie where they land"):
    #    All former `Union_LidRoute_*` origami crease-formers, bay fences, and East mic C-clips are intentionally REMOVED
    #    so MIPI DSI/CSI ribbons and the 6-wire INMP441 harness drape naturally in open air with zero sharp plastic edges!

    # 9) 4x Blind Supportless Internal Lid Snap-Latch Catch Pockets (`WS`, `WN`, `ES`, `EN`, 8.00 mm wide at Y = +-29.50 mm,
    #    1.52 mm unbroken outer lid wall, 32.9-deg supportless locking ledge -> 0.00 mm^2 overhang in rx=180!)
    #    + Top-Crest (-Y) Fingernail/Spudger Pry Notch at X = 0.00 mm!
    for ltag, lside, lpos in LID_SNAP_SPECS:
        lpkt = add_wall_prism_inset(
            f"Cut_Lid_SnapPocket_{ltag}", lside, lpos, SNAP_LATCH_W + 1.00 * MM,
            [
                (WALL + 0.35 * MM,          42.75 * MM + DZ_TUB),
                (SNAP_POCKET_BACK_INSET,    43.95 * MM + DZ_TUB),
                (SNAP_POCKET_BACK_INSET,    44.85 * MM + DZ_TUB),
                (WALL + 0.35 * MM,          45.85 * MM + DZ_TUB),
            ]
        )
        apply_boolean(top_lid, lpkt, 'DIFFERENCE')
    apply_boolean(
        top_lid,
        add_wall_prism_inset(
            "Cut_Lid_PryNotch", "S", 0.00 * MM, 6.00 * MM,
            [
                (-0.30 * MM, lz_split - 0.30 * MM),
                (+0.80 * MM, lz_split - 0.30 * MM),
                (+0.80 * MM, lz_split),
                (-0.30 * MM, lz_split + 1.40 * MM),
            ]
        ),
        'DIFFERENCE'
    )

    clean_manifold_mesh(top_lid)

    # STL 6: Rear Camera Bezel Ring, installed from INSIDE the lid BEFORE the camera.
    #   - Seats outward on the lid aperture cone (8.55 -> 8.05); OD 0.18 mm clear of the bore and of the lip.
    #   - Square bore 0.25 mm clear of the 10.8 mm lens housing; its 4 corners sit in 1.4 mm relief slots (>= 0.70 mm).
    #   - Bottom 0.60 mm above the camera PCB (Z float; the camera is held only by its 4 screws), 3 light crush ribs on the OD.
    #   - Prints upside down (rim on the bed): every bore widens upward in print -> supportless.
    cam_ring = build_camera_ring(cam_pcb_top_z, mats["cam_ring"], col_shell)

    # STL 5d: Captive Internally-Flanged Rear Pill Diffuser (`rot = 0 deg` upright print -> `<=0.038 mm` Z clamp!)
    rear_indicator = add_stadium_loft_z(
        "5d_Rear_Pill_Diffuser", REAR_PILL_X, REAR_PILL_Y,
        [
            (49.400 * MM + DZ_TUB,    REAR_PILL_W + 1.44 * MM, REAR_PILL_D + 1.44 * MM),
            (LID_Z1 - 1.178 * MM,     REAR_PILL_W + 1.44 * MM, REAR_PILL_D + 1.44 * MM),
            (LID_Z1 - 0.028 * MM,     REAR_PILL_W - 0.31 * MM, REAR_PILL_D - 0.31 * MM),
            (LID_Z1 + 0.12 * MM,      REAR_PILL_W - 0.31 * MM, REAR_PILL_D - 0.31 * MM),
        ],
        segs=20, mat=mats["indicator"], col=col_shell
    )
    clean_manifold_mesh(rear_indicator)

    # =========================================================================
    # STL 4: FLUSH SNAP-FIT INNER LID DUAL-SCREEN BEZEL (`4_Top_Lid_Front_Bezel` — Prints 0 deg on LID_Z0!)
    # =========================================================================
    bezel_z_profile = supportless_pebble_fillet_z_insets(LID_Z0, lz_split - 0.26 * MM, h_bot=1.35 * MM, h_top=0.0, base_inset=0.0, max_deg=42.0, segs=6) + [
        (lz_split - SEAM_CHAMFER, 0.0),
        (lz_split, SEAM_CHAMFER),
    ]
    bezel = add_rounded_rect_loft_z(
        "4_Top_Lid_Front_Bezel",
        -W * 0.5, W * 0.5, -D * 0.5, LID_BODY_Y_MAX,
        r_corner=R_CORNER, z_insets=bezel_z_profile, segs_corner=16,
        mat=mats["bezel"], col=col_shell
    )

    # 1) Main display upper window (`WS_FRONT_Z = LID_Z0 + 1.85 mm` lip + 26-deg supportless front bevel!)
    cut_main_display = add_frustum_z(
        "Cut_Bezel_MainDisplay_VA", WS_X, WS_VA_CY,
        WS_VA_W + 1.60 * MM, WS_VA_D + 1.60 * MM,
        WS_VA_W,             WS_VA_D,
        LID_Z0 - 0.20 * MM,  LID_Z0 + 1.65 * MM, r_xy=2.0 * MM, segs_corner=10
    )
    apply_boolean(bezel, cut_main_display, 'DIFFERENCE')
    cut_main_display_thru = add_frustum_z(
        "Cut_Bezel_MainDisplay_Thru", WS_X, WS_VA_CY,
        WS_VA_W, WS_VA_D, WS_VA_W, WS_VA_D,
        LID_Z0 + 1.30 * MM, lz_split + 1.0 * MM, r_xy=2.0 * MM, segs_corner=10
    )
    apply_boolean(bezel, cut_main_display_thru, 'DIFFERENCE')
    cut_main_display_seat = add_box(
        "Cut_Bezel_MainDisplay_Seat",
        WS_X - (WS_MOD_W + 1.2 * MM) * 0.5, WS_X + (WS_MOD_W + 1.2 * MM) * 0.5,
        WS_Y - (WS_MOD_D + 1.2 * MM) * 0.5, WS_Y + (WS_MOD_D + 1.2 * MM) * 0.5,
        WS_FRONT_Z - 0.05 * MM, lz_split + 1.0 * MM, bevel=1.5 * MM, bevel_xy_only=True
    )
    apply_boolean(bezel, cut_main_display_seat, 'DIFFERENCE')

    # 2) Memory display lower window (shallow crisp `2.05 mm` screen seat + reinforced `r_outer = 3.20 mm` `Sharp_GB` bosses at `LID_Z0 + 4.15 mm`
    #    with `2.55 mm` deep blind bores -> `+0.15 mm` tip buffer on M2.5x4 screws & `1.60 mm` / 8-layer unbroken Creme skin!)
    cut_memory_display = add_frustum_z(
        "Cut_Bezel_MemoryDisplay_VA", SHARP_X, SHARP_VA_CY,
        SHARP_VIEW_W + 1.60 * MM, SHARP_VIEW_D + 1.60 * MM,
        SHARP_VIEW_W,             SHARP_VIEW_D,
        LID_Z0 - 0.20 * MM,       LID_Z0 + 1.65 * MM, r_xy=1.8 * MM, segs_corner=10
    )
    apply_boolean(bezel, cut_memory_display, 'DIFFERENCE')
    cut_memory_display_thru = add_frustum_z(
        "Cut_Bezel_MemoryDisplay_Thru", SHARP_X, SHARP_VA_CY,
        SHARP_VIEW_W, SHARP_VIEW_D, SHARP_VIEW_W, SHARP_VIEW_D,
        LID_Z0 + 1.25 * MM, lz_split + 1.0 * MM, r_xy=1.8 * MM, segs_corner=10
    )
    apply_boolean(bezel, cut_memory_display_thru, 'DIFFERENCE')
    cut_memory_display_seat = add_box(
        "Cut_Bezel_MemoryDisplay_Seat",
        SHARP_X - (SHARP_PCB_W + 1.0 * MM) * 0.5, SHARP_X + (SHARP_PCB_W + 1.0 * MM) * 0.5,
        SHARP_Y - (SHARP_PCB_D + 1.0 * MM) * 0.5, SHARP_Y + (SHARP_PCB_D + 1.0 * MM) * 0.5,
        LID_Z0 + SHARP_SEAT_DZ, lz_split + 1.0 * MM, bevel=1.2 * MM, bevel_xy_only=True
    )
    apply_boolean(bezel, cut_memory_display_seat, 'DIFFERENCE')

    # 4x Reinforced Zero-Insert Trilobular `Ø2.1 / M2.5` Bosses on Inner Bezel (`r_outer = 3.20 mm` + `1.10 mm` flare, `2.55 mm` deep bore, `1.60 mm` Creme skin!)
    sharp_boss_top_z = LID_Z0 + SHARP_BOSS_TOP_DZ  # 40.65 mm
    for sx in (-1, 1):
        for sy in (-1, 1):
            add_crush_rib_boss(
                bezel, f"Sharp_GB_{sx}_{sy}",
                SHARP_X + sx * (SHARP_HOLE_W * 0.5), SHARP_Y + sy * (SHARP_HOLE_D * 0.5),
                LID_Z0 + SHARP_SEAT_DZ, sharp_boss_top_z, 3.20 * MM, 1.15 * MM, 0.86 * MM, SHARP_BORE_DEPTH, root_embed=0.45 * MM, flare=1.10 * MM, flare_h=1.05 * MM
            )
    # Trim South boss rear chord (`Y >= +60.05 mm, Z >= lz_split + 0.10 mm`) so `r_outer = 3.20 mm` clears `7b` tenon wings (`Y >= +60.15 mm, Z >= lz_split + 0.20 mm`)!
    apply_boolean(bezel, add_box("Cut_Bezel_Sharp7bClr", -34.0 * MM, +34.0 * MM, +60.05 * MM, +64.5 * MM, lz_split + 0.10 * MM, sharp_boss_top_z + 0.50 * MM), 'DIFFERENCE')

    # 4x Supportless 32-deg Corner Counterbored `M2.5 x 5–6mm` Fastener Holes (`r_shaft = 1.42 mm` -> 100% M2.5/M2 assortment!)
    for lname, lx, ly in LID_M3_COORDS:
        cbz = add_revolved_profile_z(
            f"Cut_Bezel_M3_{lname}", lx, ly,
            [
                (LID_Z0 - 0.60 * MM, 2.55 * MM),
                (LID_Z0 + 0.85 * MM, 2.55 * MM),
                (lz_split - 0.35 * MM, 1.42 * MM),
                (lz_split + 1.0 * MM, 1.42 * MM),
            ],
            segs=32
        )
        apply_boolean(bezel, cbz, 'DIFFERENCE')

    # the 3 decorative "voice" dots on the inner bezel are REMOVED -> there is exactly ONE microphone in GemmaDex 2.0:
    # the round Ø14 mm INMP441 in the top-right of `3_Top_Lid_Back_Shell` (+33.5, -53.5) behind its 7-dot rear rosette.

    # 4x Supportless 32.7-deg Morse-Taper Seats for `8b_PLA_Bumper_Pedestals_x4` (`r = 3.938 mm` at `Z = 35.00` so `r = 4.10 mm` bezel ring lands 12/12 on flat `Z = 35.00`, `0.00 mm^2` overhang!)
    for btag, bx_b, by_b in BUMPER_COORDS:
        bseat = add_revolved_profile_z(
            f"Cut_Bezel_DSBumper_{btag}", bx_b, by_b,
            [
                (LID_Z0 - 0.050 * MM, 3.970 * MM),
                (LID_Z0 + 2.450 * MM, 2.363 * MM),
                (lz_split + 0.60 * MM, 2.363 * MM),
            ],
            segs=40
        )
        apply_boolean(bezel, bseat, 'DIFFERENCE')

    # 5) Continuous Self-Aligning Lid Perimeter Registration Tongue (`Z = 37.40 .. 38.75 mm`, `1.35 mm` rise into
    #    `3_Top_Lid_Back_Shell`, `0.18 mm` per-side clearance inside `WALL = 2.20 mm` lid wall, `1.00 mm` thick, `0.40 mm x 45-deg`
    #    tip lead-in chamfer) + 4x PLA Cantilever Snap Latches (`L = 8.40 mm`, `t = 1.28 mm`, `u = 0.55 mm` undercut,
    #    `strain = 1.50% <= 2.0%`) + Top-Crest (-Y) Pry Notch!
    z_ltng_top = lz_split + SNAP_TONGUE_DROP
    bez_tongue = add_rounded_rect_loft_z(
        "Union_Bezel_SnapTongue",
        -W * 0.5, W * 0.5, -D * 0.5, LID_BODY_Y_MAX,
        r_corner=R_CORNER,
        z_insets=[
            (lz_split - 0.35 * MM,            SNAP_TONGUE_OUT_INSET),
            (z_ltng_top - SNAP_TONGUE_LEAD,   SNAP_TONGUE_OUT_INSET),
            (z_ltng_top,                      SNAP_TONGUE_OUT_INSET + SNAP_TONGUE_LEAD),
        ],
        segs_corner=16, mat=mats["bezel"]
    )
    bez_tongue_in = add_rounded_rect_loft_z(
        "Cut_Bezel_SnapTongue_Inner",
        -W * 0.5, W * 0.5, -D * 0.5, LID_BODY_Y_MAX,
        r_corner=R_CORNER,
        z_insets=[
            (lz_split - 0.50 * MM,            SNAP_TONGUE_IN_INSET),
            (z_ltng_top + 0.30 * MM,          SNAP_TONGUE_IN_INSET),
        ],
        segs_corner=16
    )
    apply_boolean(bez_tongue, bez_tongue_in, 'DIFFERENCE')
    # Trim keep-outs on `Union_Bezel_SnapTongue` (rear hinge + RL/RR corner bosses/webs, FL/FR corner bosses/webs, and 4 latch windows)
    tongue_keepouts_lid = [
        ("RearHinge", -W * 0.5 - 1.0 * MM, +W * 0.5 + 1.0 * MM, +53.20 * MM, +D * 0.5 + 2.0 * MM),
        ("FL_Corner", -W * 0.5 - 1.0 * MM, -38.00 * MM,         -D * 0.5 - 1.0 * MM, -56.50 * MM),
        ("FR_Corner", +38.00 * MM,         +W * 0.5 + 1.0 * MM, -D * 0.5 - 1.0 * MM, -56.50 * MM),
    ]
    for ktag, kx0, kx1, ky0, ky1 in tongue_keepouts_lid:
        apply_boolean(bez_tongue, add_box(f"Cut_BezelTongue_{ktag}", kx0, kx1, ky0, ky1, lz_split - 0.60 * MM, z_ltng_top + 0.50 * MM), 'DIFFERENCE')
    for ltag, lside, lpos in LID_SNAP_SPECS:
        apply_boolean(
            bez_tongue,
            add_wall_prism_inset(
                f"Cut_BezelTongue_LatchWin_{ltag}", lside, lpos, SNAP_LATCH_W + 1.20 * MM,
                [
                    (1.20 * MM, lz_split - 0.60 * MM),
                    (4.20 * MM, lz_split - 0.60 * MM),
                    (4.20 * MM, z_ltng_top + 0.50 * MM),
                    (1.20 * MM, z_ltng_top + 0.50 * MM),
                ]
            ),
            'DIFFERENCE'
        )
    apply_boolean(bezel, bez_tongue, 'UNION')

    # Carve 4x Root Stress-Relief Pockets (`Z = 36.10 .. 37.45 mm`, flat floor facing +Z_print in rx=0 -> 0 overhang!)
    # + Union 4x PLA Cantilever Snap Latches (`Z_root = 36.10 -> Z_apex = 44.50 mm`, L = 8.40 mm!) onto `4_Top_Lid_Front_Bezel`
    for ltag, lside, lpos in LID_SNAP_SPECS:
        bgroove_out = add_wall_prism_inset(
            f"Cut_Bezel_LatchRootOut_{ltag}", lside, lpos, SNAP_LATCH_W + 1.20 * MM,
            [
                (1.55 * MM, 36.10 * MM + DZ_TUB),
                (2.38 * MM, 36.10 * MM + DZ_TUB),
                (2.38 * MM, lz_split + 0.25 * MM),
                (1.55 * MM, lz_split + 0.25 * MM),
            ]
        )
        apply_boolean(bezel, bgroove_out, 'DIFFERENCE')
        bgroove_in = add_wall_prism_inset(
            f"Cut_Bezel_LatchRootIn_{ltag}", lside, lpos, SNAP_LATCH_W + 1.20 * MM,
            [
                (3.66 * MM, 36.10 * MM + DZ_TUB),
                (4.45 * MM, 36.10 * MM + DZ_TUB),
                (4.85 * MM, lz_split + 0.25 * MM),
                (3.66 * MM, lz_split + 0.25 * MM),
            ]
        )
        apply_boolean(bezel, bgroove_in, 'DIFFERENCE')
        blatch = add_wall_prism_inset(
            f"Union_Bezel_SnapLatch_{ltag}", lside, lpos, SNAP_LATCH_W,
            [
                (2.38 * MM, 35.80 * MM + DZ_TUB),
                (3.66 * MM, 35.80 * MM + DZ_TUB),
                (3.66 * MM, 45.15 * MM + DZ_TUB),
                (3.26 * MM, 45.55 * MM + DZ_TUB),
                (2.55 * MM, 45.55 * MM + DZ_TUB),
                (1.65 * MM, 44.65 * MM + DZ_TUB),
                (1.65 * MM, 44.30 * MM + DZ_TUB),
                (2.38 * MM, 43.20 * MM + DZ_TUB),
            ],
            mat=mats["bezel"]
        )
        apply_boolean(bezel, blatch, 'UNION')
    # Clear center 7b hinge spine (`X = -32.85..+32.85, Y >= +64.25 mm`) while keeping West, North, East & both rear corners 100% flush with `3_Top_Lid_Back_Shell`!
    apply_boolean(
        bezel,
        add_box("Cut_Bezel_7bSpineClear", -32.85 * MM, +32.85 * MM, +64.25 * MM, LID_BODY_Y_MAX + 1.0 * MM, LID_Z0 - 0.50 * MM, lz_split + 2.00 * MM),
        'DIFFERENCE'
    )
    # Top-Crest (-Y) Fingernail/Spudger Pry Notch lower half at X = 0.00 mm
    apply_boolean(
        bezel,
        add_wall_prism_inset(
            "Cut_Bezel_PryNotch", "S", 0.00 * MM, 6.00 * MM,
            [
                (-0.30 * MM, lz_split - 1.40 * MM),
                (+0.80 * MM, lz_split),
                (+0.80 * MM, lz_split + 0.30 * MM),
                (-0.30 * MM, lz_split + 0.30 * MM),
            ]
        ),
        'DIFFERENCE'
    )

    clean_manifold_mesh(bezel)

    # =========================================================================
    # STL 8 & 8b: ONBOARD `Ø8.80 mm` PLA BUMPER PEDESTALS (`8b`) + `8 x 2 mm` SILICONE HEMISPHERES (`8`)!
    # (`#40`: Zero TPU required — `8b` seats onboard in `Bezel` with `Ø8.25 x 0.40 mm` recessed divots `divot_floor_z = 33.400 mm`,
    #  and standard `8 x 2 mm` clear self-adhesive silicone hemispheres sit flush on `Deck` `Z = 31.400 mm`!)
    # =========================================================================
    ped_parts = []
    for btag, bx_b, by_b in BUMPER_COORDS:
        ped = add_revolved_profile_z(
            f"Ped8b_{btag}", bx_b, by_b,
            [
                (33.000 * MM + DZ_TUB, 4.400 * MM),
                (34.250 * MM + DZ_TUB, 4.400 * MM),
                (37.750 * MM + DZ_TUB, 2.150 * MM),
                (38.550 * MM + DZ_TUB, 2.150 * MM),
            ],
            segs=44, mat=mats["bezel"]
        )
        apply_boolean(ped, add_cyl(f"Cut_Ped8b_Divot_{btag}", bx_b, by_b, 32.800 * MM + DZ_TUB, 33.400 * MM + DZ_TUB, 4.125 * MM, vertices=44), 'DIFFERENCE')
        clean_manifold_mesh(ped)
        bm_poke = bmesh.new()
        bm_poke.from_mesh(ped.data)
        top_faces_8b = [f for f in bm_poke.faces if f.normal.z > 0.99 and abs(f.calc_center_median().z - (38.550 * MM + DZ_TUB)) < 0.02 * MM]
        if top_faces_8b:
            bmesh.ops.poke(bm_poke, faces=top_faces_8b)
            bm_poke.normal_update()
            bm_poke.to_mesh(ped.data)
        bm_poke.free()
        ped_parts.append(ped)
    bpy.ops.object.select_all(action='DESELECT')
    for pp in ped_parts:
        pp.select_set(True)
    bpy.context.view_layer.objects.active = ped_parts[0]
    bpy.ops.object.join()
    pla_pedestals_obj = bpy.context.active_object
    pla_pedestals_obj.name = "8b_PLA_Bumper_Pedestals_x4"
    # Sort vertices by radial distance to nearest pedestal center so greedy XY clustering (`<6mm`) seeds on the 4 exact `(bx_b, by_b)` centers!
    bm_ped_sort = bmesh.new()
    bm_ped_sort.from_mesh(pla_pedestals_obj.data)
    bm_ped_sort.verts.sort(key=lambda v: min(math.hypot(v.co.x - bx_s, v.co.y - by_s) for _, bx_s, by_s in BUMPER_COORDS))
    bm_ped_sort.to_mesh(pla_pedestals_obj.data)
    bm_ped_sort.free()
    move_to_collection(pla_pedestals_obj, col_shell)

    bumper_parts = []
    for btag, bx_b, by_b in BUMPER_COORDS:
        hemi_prof = []
        r_hm, h_hm = 4.000 * MM, 1.960 * MM
        z_hm_top = 33.380 * MM + DZ_TUB
        for k_h in range(9):
            th_h = (math.pi * 0.5) * (k_h / 8.0)
            z_p = (z_hm_top - h_hm) + h_hm * (1.0 - math.cos(th_h))
            r_p = max(0.35 * MM, r_hm * math.sin(th_h))
            hemi_prof.append((z_p, r_p))
        hemi_prof.append((z_hm_top, r_hm))
        bp = add_revolved_profile_z(f"DSBumper_{btag}", bx_b, by_b, hemi_prof, segs=40, mat=mats["bumper"])
        clean_manifold_mesh(bp)
        bumper_parts.append(bp)
    bpy.ops.object.select_all(action='DESELECT')
    for bp in bumper_parts:
        bp.select_set(True)
    bpy.context.view_layer.objects.active = bumper_parts[0]
    bpy.ops.object.join()
    bumpers_obj = bpy.context.active_object
    bumpers_obj.name = "8_Silicone_Bumpers_x4"
    move_to_collection(bumpers_obj, col_shell)

    # =========================================================================
    # STL 5a..5s: BALANCED CAPTIVE CONTROLS (+2.65 mm D-PAD & +1.61 mm COLOR CAPS) + ZERO-PROTOBOARD `12x12x7.30mm` CRADLES!
    # =========================================================================
    # Physical Bench Calibration:
    #   - `5j_DPad_12mmSwitch_Cradle`: `z_floor = 25.295 mm` (+0.40 mm raised, with `24.245 mm` `1.05 mm`-deep SMD solder-wire relief troughs!)
    #     + `30.82 mm` spherical rocker dome -> `5a_Captive_Cross_DPad` sits at `DPAD_CROWN_Z = 34.05 mm` (`+2.65 mm` proud, `+0.95 mm` rest / `+0.35 mm` squeezed below `35.00 mm` bezel!).
    #   - `5i_Real_4Button_Cradle`: `z_floor = 22.210 mm` (-1.75 mm lowered, `Z = 21.25..25.70 mm`, with through-open SMD solder-wire relief troughs!)
    #     -> real `10.80 mm` seated `A14` caps & printed backup caps `5b/5c/5f/5g` sit at `Z = 33.01 mm` (`+1.61 mm` proud, `+1.99 mm` clear below `35.00 mm` bezel!).
    def subtract_plunger_cup_supportless(target_obj, tag, cx_p, cy_p, z_bot_cut=28.75 * MM + DZ_TUB, z_cone_start=30.85 * MM + DZ_TUB, z_cup_top=32.585 * MM + DZ_TUB):
        cup_prof = add_revolved_profile_z(
            f"Cut_Cup_{tag}", cx_p, cy_p,
            [
                (z_bot_cut,    4.38 * MM),  # Clears Ø6.8mm collar, 3.8x3.8mm square stem (`r_diag = 2.69mm`) & bare 6x6mm corners!
                (z_cone_start, 4.38 * MM),
                (z_cup_top,    3.30 * MM),  # <=45-deg supportless cone (`0.00 mm^2` ov55!) + crisp plunger kiss!
            ],
            segs=36
        )
        apply_boolean(target_obj, cup_prof, 'DIFFERENCE')

    dpad_cap = add_cross_loft_z(
        "5a_Captive_Cross_DPad", DPAD_X, DPAD_Y,
        [
            (29.15 * MM + DZ_TUB,      DPAD_SPAN + 1.60 * MM, DPAD_ARM_W + 1.60 * MM),
            (29.26 * MM + DZ_TUB,      DPAD_SPAN + 1.60 * MM, DPAD_ARM_W + 1.60 * MM),
            (30.02 * MM + DZ_TUB,      DPAD_SPAN + 0.04 * MM, DPAD_ARM_W + 0.04 * MM),
            (DPAD_CROWN_Z - 0.40 * MM, DPAD_SPAN,             DPAD_ARM_W),
            (DPAD_CROWN_Z,             DPAD_SPAN - 0.70 * MM, DPAD_ARM_W - 0.70 * MM),
        ],
        mat=mats["dpad"], col=col_shell
    )
    for dtag, dx, dy in (("UP", 0, DPAD_PITCH), ("DOWN", 0, -DPAD_PITCH), ("LEFT", -DPAD_PITCH, 0), ("RIGHT", DPAD_PITCH, 0)):
        subtract_plunger_cup_supportless(dpad_cap, f"DPad_{dtag}", DPAD_X + dx, DPAD_Y + dy, z_bot_cut=28.95 * MM + DZ_TUB, z_cone_start=31.35 * MM + DZ_TUB, z_cup_top=32.585 * MM + DZ_TUB)
    # Central conical/spherical pivot socket mating over the spherical rocker dome on `5j` / `5h`
    dpad_pivot_socket = add_revolved_profile_z(
        "Cut_DPad_CenterPivotSocket", DPAD_X, DPAD_Y,
        [
            (28.95 * MM + DZ_TUB, 2.55 * MM),
            (29.25 * MM + DZ_TUB, 2.55 * MM),
            (30.86 * MM + DZ_TUB, 1.05 * MM),
        ],
        segs=40
    )
    apply_boolean(dpad_cap, dpad_pivot_socket, 'DIFFERENCE')
    # engraved direction arrows (tip 14.6 mm / base 11.2 mm from centre, 4.6 mm wide, 0.40 mm deep, pointing outward)
    for atag, ax, ay in (("UP", 0.0, 1.0), ("DOWN", 0.0, -1.0), ("LEFT", -1.0, 0.0), ("RIGHT", 1.0, 0.0)):
        px_a, py_a = -ay, ax   # unit vector across the arm
        tri = [
            (DPAD_X + ax * 14.60 * MM, DPAD_Y + ay * 14.60 * MM),
            (DPAD_X + ax * 11.20 * MM + px_a * 2.30 * MM, DPAD_Y + ay * 11.20 * MM + py_a * 2.30 * MM),
            (DPAD_X + ax * 11.20 * MM - px_a * 2.30 * MM, DPAD_Y + ay * 11.20 * MM - py_a * 2.30 * MM),
        ]
        apply_boolean(dpad_cap, add_prism_z(f"Cut_DPad_Arrow_{atag}", DPAD_CROWN_Z - 0.40 * MM, DPAD_CROWN_Z + 0.50 * MM, tri), 'DIFFERENCE')
    clean_manifold_mesh(dpad_cap)

    def build_round_action_cap(name, cx, cy, mat):
        cap = add_revolved_profile_z(
            name, cx, cy,
            [
                (28.30 * MM + DZ_TUB,         7.16 * MM),
                (30.08 * MM + DZ_TUB,         7.16 * MM),
                (31.08 * MM + DZ_TUB,         6.26 * MM),
                (ACT_BTN_CROWN_Z - 0.42 * MM, 5.95 * MM),
                (ACT_BTN_CROWN_Z,             5.50 * MM),
            ],
            segs=48, mat=mat, col=col_shell
        )
        subtract_plunger_cup_supportless(cap, name, cx, cy, z_bot_cut=28.00 * MM + DZ_TUB, z_cone_start=28.42 * MM + DZ_TUB, z_cup_top=29.510 * MM + DZ_TUB)
        clean_manifold_mesh(cap)
        return cap

    cap_south = build_round_action_cap("5b_Action_South_Cap", BTN_SOUTH_X, BTN_SOUTH_Y, mats["btn_south"])
    cap_east = build_round_action_cap("5c_Action_East_Cap", BTN_EAST_X, BTN_EAST_Y, mats["btn_east"])
    cap_north = build_round_action_cap("5f_Action_North_Cap", BTN_NORTH_X, BTN_NORTH_Y, mats["btn_north"])
    cap_west = build_round_action_cap("5g_Action_West_Cap", BTN_WEST_X, BTN_WEST_Y, mats["btn_west"])

    # STL 5e: Captive Upper-Left Power/Charge Status Pill Lens
    pill_cap = add_stadium_loft_z(
        "5e_UpperLeft_Pill_Cap", PILL_BTN_X, PILL_BTN_Y,
        [
            (28.86 * MM + DZ_TUB,     PILL_BTN_W + 1.76 * MM, PILL_BTN_D + 1.76 * MM),
            (29.31 * MM + DZ_TUB,     PILL_BTN_W + 1.76 * MM, PILL_BTN_D + 1.76 * MM),
            (30.55 * MM + DZ_TUB,     PILL_BTN_W + 0.08 * MM, PILL_BTN_D + 0.08 * MM),
            (BTN_CROWN_Z - 0.35 * MM, PILL_BTN_W,             PILL_BTN_D),
            (BTN_CROWN_Z,             PILL_BTN_W - 0.65 * MM, PILL_BTN_D - 0.65 * MM),
        ],
        segs=24, mat=mats["pill"], col=col_shell
    )
    pill_cup = add_revolved_profile_z(
        "Cut_Pill_LEDLightPipe", PILL_BTN_X, PILL_BTN_Y,
        [
            (28.50 * MM + DZ_TUB, 2.80 * MM),
            (31.20 * MM + DZ_TUB, 2.80 * MM),
            (32.50 * MM + DZ_TUB, 1.50 * MM),
        ],
        segs=32
    )
    apply_boolean(pill_cap, pill_cup, 'DIFFERENCE')
    for ptag_c, pcx, pcy in (("West", -45.50 * MM, +30.50 * MM), ("North", -35.00 * MM, +38.30 * MM)):   # N boss flare grew too
        apply_boolean(
            pill_cap,
            add_revolved_profile_z(
                f"Cut_Pill_{ptag_c}BossClr", pcx, pcy,
                [(28.50 * MM + DZ_TUB, 3.88 * MM), (29.55 * MM + DZ_TUB, 3.88 * MM), (30.35 * MM + DZ_TUB, 2.88 * MM)],
                segs=28
            ),
            'DIFFERENCE'
        )
    clean_manifold_mesh(pill_cap)

    def add_12mm_switch_pocket_with_crush_ribs(target, tag_prefix, cx_s, cy_s, z_floor, z_top, smd_trough_depth=1.05 * MM):
        """Carves a 12.40 x 12.40 mm switch pocket (0.20 mm per-side play on a 12.00 mm housing) that supports the four
        2.70 x 2.70 mm housing corners and the centre web at `z_floor`, plus 4-sided 6.70 mm wide open side channels for
        SMD gull-wing leads, relief troughs 1.05 mm below `z_floor` under those leads (so solder blobs and wires never
        lift a switch off its seat) and 8 full-depth pass-through holes for through-hole switches."""
        apply_boolean(target, add_box(f"Cut_{tag_prefix}_Sw", cx_s - SW12_POCKET_HALF, cx_s + SW12_POCKET_HALF, cy_s - SW12_POCKET_HALF, cy_s + SW12_POCKET_HALF, z_floor, z_top + 1.00 * MM), 'DIFFERENCE')
        apply_boolean(target, add_box(f"Cut_{tag_prefix}_SMD_X", cx_s - 8.28 * MM, cx_s + 8.28 * MM, cy_s - 3.35 * MM, cy_s + 3.35 * MM, z_floor, z_top + 1.00 * MM), 'DIFFERENCE')
        apply_boolean(target, add_box(f"Cut_{tag_prefix}_SMD_Y", cx_s - 3.35 * MM, cx_s + 3.35 * MM, cy_s - 8.28 * MM, cy_s + 8.28 * MM, z_floor, z_top + 1.00 * MM), 'DIFFERENCE')
        z_trough = z_floor - smd_trough_depth
        for sgn_t in (-1, 1):
            tx0 = (cx_s - 8.28 * MM) if sgn_t < 0 else (cx_s + 4.65 * MM)
            tx1 = (cx_s - 4.65 * MM) if sgn_t < 0 else (cx_s + 8.28 * MM)
            apply_boolean(target, add_box(f"Cut_{tag_prefix}_SMDTroughX_{sgn_t}", tx0, tx1, cy_s - 3.35 * MM, cy_s + 3.35 * MM, z_trough, z_top + 1.00 * MM), 'DIFFERENCE')
            ty0 = (cy_s - 8.28 * MM) if sgn_t < 0 else (cy_s + 4.65 * MM)
            ty1 = (cy_s - 4.65 * MM) if sgn_t < 0 else (cy_s + 8.28 * MM)
            apply_boolean(target, add_box(f"Cut_{tag_prefix}_SMDTroughY_{sgn_t}", cx_s - 3.35 * MM, cx_s + 3.35 * MM, ty0, ty1, z_trough, z_top + 1.00 * MM), 'DIFFERENCE')
        for lx_p, ly_p in (
            (-6.25 * MM, -2.50 * MM), (-6.25 * MM, +2.50 * MM), (+6.25 * MM, -2.50 * MM), (+6.25 * MM, +2.50 * MM),
            (-2.50 * MM, -6.25 * MM), (-2.50 * MM, +6.25 * MM), (+2.50 * MM, -6.25 * MM), (+2.50 * MM, +6.25 * MM),
        ):
            apply_boolean(target, add_cyl(f"Cut_{tag_prefix}_Leg_{lx_p*1000:.1f}_{ly_p*1000:.1f}", cx_s + lx_p, cy_s + ly_p, z_floor - 2.00 * MM, z_top + 1.00 * MM, 0.88 * MM, vertices=16), 'DIFFERENCE')

    def add_6mm_miniswitch_pocket(target, tag_prefix, cx_s, cy_s, z_floor=1.30 * MM, z_collar=4.22 * MM, round_collar=False):
        """Adds a zero-rattle `6.14 x 6.14 mm` bare 6x6x5mm switch pocket (`z_floor = +1.30 mm` -> assembled `27.18 mm`, plunger top `32.18 mm`) + universal 8-leg `Ø1.56 mm` pin pass-throughs!"""
        if round_collar:
            col_up = add_cyl(f"Union_{tag_prefix}_Collar", cx_s, cy_s, 0.0, z_collar, 4.90 * MM, mat=target.data.materials[0], vertices=32)
        else:
            col_up = add_box(f"Union_{tag_prefix}_Collar", cx_s - 4.60 * MM, cx_s + 4.60 * MM, cy_s - 4.60 * MM, cy_s + 4.60 * MM, 0.0, z_collar, mat=target.data.materials[0], bevel=0.8 * MM, bevel_xy_only=True)
        apply_boolean(target, col_up, 'UNION')
        apply_boolean(target, add_box(f"Cut_{tag_prefix}_Sw6", cx_s - 3.07 * MM, cx_s + 3.07 * MM, cy_s - 3.07 * MM, cy_s + 3.07 * MM, z_floor, z_collar + 0.80 * MM), 'DIFFERENCE')
        for lx_6, ly_6 in (
            (-2.25 * MM, -3.25 * MM), (-2.25 * MM, +3.25 * MM), (+2.25 * MM, -3.25 * MM), (+2.25 * MM, +3.25 * MM),
            (-3.25 * MM, -2.25 * MM), (-3.25 * MM, +2.25 * MM), (+3.25 * MM, -2.25 * MM), (+3.25 * MM, +2.25 * MM),
        ):
            apply_boolean(target, add_cyl(f"Cut_{tag_prefix}_Leg6_{lx_6*1000:.2f}_{ly_6*1000:.2f}", cx_s + lx_6, cy_s + ly_6, -0.80 * MM, z_collar + 0.80 * MM, 0.78 * MM, vertices=16), 'DIFFERENCE')

    def make_rocker_dome_profile(z_base, z_apex, r_base=3.60 * MM, r_dome=2.30 * MM):
        z_sc = z_apex - r_dome
        prof = [(z_base, r_base)]
        for k_d in range(8):
            phi_d = math.radians(28.0 + (81.0 - 28.0) * (k_d / 7.0))
            prof.append((z_sc + r_dome * math.sin(phi_d), r_dome * math.cos(phi_d)))
        prof.append((z_apex, 0.35 * MM))
        return prof

    # STL 5h: Drop-In Bare `6x6mm` Mini-Switch D-Pad Cradle (`5h_DPad_MiniSwitch_Cradle` — symmetric 4-corner bolted square plate + spherical rocker pivot dome!)
    off5h_x, off5h_y = +165.0 * MM, -52.0 * MM - DPAD_Y
    cradle_5h = add_box("5h_DPad_MiniSwitch_Cradle", -49.20 * MM + off5h_x, -12.40 * MM + off5h_x, (DPAD_Y - 20.20 * MM) + off5h_y, (DPAD_Y + 20.20 * MM) + off5h_y, 0.0, 3.63 * MM, mat=mats["dpad"], col=col_shell, bevel=1.8 * MM, bevel_xy_only=True)
    for bi, (bpx, bpy_c) in enumerate(dpad_boss_coords):
        apply_boolean(cradle_5h, add_cyl(f"Cut_5h_BossSeat_{bi}", bpx + off5h_x, bpy_c + off5h_y, 2.02 * MM, 5.00 * MM, 3.08 * MM, vertices=28), 'DIFFERENCE')
        apply_boolean(cradle_5h, add_cyl(f"Cut_5h_M25_{bi}", bpx + off5h_x, bpy_c + off5h_y, -0.50 * MM, 5.00 * MM, 1.32 * MM, vertices=24), 'DIFFERENCE')
    for dtag, dx, dy in (("UP", 0.0, DPAD_PITCH), ("DOWN", 0.0, -DPAD_PITCH), ("LEFT", -DPAD_PITCH, 0.0), ("RIGHT", DPAD_PITCH, 0.0)):
        add_6mm_miniswitch_pocket(cradle_5h, f"5h_{dtag}", DPAD_X + dx + off5h_x, DPAD_Y + dy + off5h_y, z_floor=1.70 * MM, z_collar=4.62 * MM, round_collar=False)
    anvil_5h = add_revolved_profile_z("Union_5h_AntiMashAnvil", DPAD_X + off5h_x, DPAD_Y + off5h_y, make_rocker_dome_profile(0.30 * MM, 4.94 * MM), segs=40, mat=mats["dpad"])
    apply_boolean(cradle_5h, anvil_5h, 'UNION')
    clean_manifold_mesh(cradle_5h)
    cradle_5h.hide_render = True

    # STL 5q: Drop-In Bare `6x6mm` Mini-Switch 4-Button Cradle (`5q_4Button_MiniSwitch_Cradle` — 4-screw bolted cradle aligned to `ACT_BOSS_COORDS`!)
    off5q_x, off5q_y = +110.0 * MM, +8.0 * MM - BTN_CLUSTER_CY
    cradle_5q = add_box("5q_4Button_MiniSwitch_Cradle", +23.25 * MM + off5q_x, +48.20 * MM + off5q_x, (BTN_CLUSTER_CY - 20.20 * MM) + off5q_y, (BTN_CLUSTER_CY + 20.20 * MM) + off5q_y, 0.0, 3.63 * MM, mat=mats["hinge"], col=col_shell, bevel=2.0 * MM, bevel_xy_only=True)
    apply_boolean(cradle_5q, add_box("Union_5q_NWBlock", +13.70 * MM + off5q_x, +25.00 * MM + off5q_x, -30.80 * MM + off5q_y, (BTN_CLUSTER_CY + 20.20 * MM) + off5q_y, 0.0, 3.63 * MM, mat=mats["hinge"], bevel=1.8 * MM, bevel_xy_only=True), 'UNION')
    apply_boolean(cradle_5q, add_box("Union_5q_SWLobe", +5.90 * MM + off5q_x, +18.20 * MM + off5q_x, -31.25 * MM + off5q_y, -15.00 * MM + off5q_y, 0.0, 3.63 * MM, mat=mats["hinge"], bevel=1.8 * MM, bevel_xy_only=True), 'UNION')
    apply_boolean(cradle_5q, add_cyl("Cut_5q_Chg11Clr", (CHG_SHIFT_X + 30.48 * MM) + off5q_x, (CHG_SHIFT_Y + 35.56 * MM) + off5q_y, -0.50 * MM, 5.00 * MM, 3.15 * MM, vertices=28), 'DIFFERENCE')
    apply_boolean(cradle_5q, add_cyl("Cut_5q_DeckRRClr", +37.50 * MM + off5q_x, +0.80 * MM + off5q_y, -0.50 * MM, 5.00 * MM, 4.45 * MM, vertices=28), 'DIFFERENCE')
    for bi, (apx, apy) in enumerate(ACT_BOSS_COORDS):
        apply_boolean(cradle_5q, add_cyl(f"Cut_5q_BossSeat_{bi}", apx + off5q_x, apy + off5q_y, 2.02 * MM, 5.00 * MM, 3.08 * MM, vertices=28), 'DIFFERENCE')
        apply_boolean(cradle_5q, add_cyl(f"Cut_5q_M25_{bi}", apx + off5q_x, apy + off5q_y, -0.50 * MM, 5.00 * MM, 1.32 * MM, vertices=24), 'DIFFERENCE')
    for btag, bx_s, by_s in (("N", BTN_NORTH_X, BTN_NORTH_Y), ("S", BTN_SOUTH_X, BTN_SOUTH_Y), ("W", BTN_WEST_X, BTN_WEST_Y), ("E", BTN_EAST_X, BTN_EAST_Y)):
        add_6mm_miniswitch_pocket(cradle_5q, f"5q_{btag}", bx_s + off5q_x, by_s + off5q_y, round_collar=True)
    clean_manifold_mesh(cradle_5q)
    cradle_5q.hide_render = True

    # STL 5i: Committed In-Assembly Right 4-Button (`12x12x7.30mm` SMD/THT Switches) 4-Screw Anti-Rattle Cradle (`5i_Real_4Button_Cradle`!)
    # Upgraded from 2 East-only screws to 4 corner screws (`ACT_BOSS_COORDS`: NE, SE, NW, SW -> zero West-button cantilever flex!)
    #       at `Z = 22.75 .. 27.20 mm` (`+2.20 mm` clear above `BATT_Z1 = 20.55 mm`!), `z_floor = 23.710 mm` + through-open SMD solder-wire relief troughs!
    z5i_lo, z5i_hi, z5i_fl = 21.25 * MM + DZ_TUB, 25.70 * MM + DZ_TUB, 22.210 * MM + DZ_TUB
    cradle_5i = add_box("5i_Real_4Button_Cradle", +23.25 * MM, +48.20 * MM, BTN_CLUSTER_CY - 20.20 * MM, BTN_CLUSTER_CY + 20.20 * MM, z5i_lo, z5i_hi, mat=mats["hinge"], col=col_shell, bevel=2.0 * MM, bevel_xy_only=True)
    apply_boolean(cradle_5i, add_box("Union_5i_NWBlock", +13.70 * MM, +25.00 * MM, -30.80 * MM, BTN_CLUSTER_CY + 20.20 * MM, z5i_lo, z5i_hi, mat=mats["hinge"], bevel=1.8 * MM, bevel_xy_only=True), 'UNION')
    apply_boolean(cradle_5i, add_box("Union_5i_SWLobe", +5.90 * MM, +18.20 * MM, -31.25 * MM, -15.00 * MM, z5i_lo, z5i_hi, mat=mats["hinge"], bevel=1.8 * MM, bevel_xy_only=True), 'UNION')
    # Clear `Chg4755_M25_1_1` screw & driver shaft at `(+20.33, -34.09 mm)` + `DeckM3_RR` at `(+37.50, +0.80 mm)`
    apply_boolean(cradle_5i, add_cyl("Cut_5i_Chg11Clr", CHG_SHIFT_X + 30.48 * MM, CHG_SHIFT_Y + 35.56 * MM, z5i_lo - 0.80 * MM, z5i_hi + 0.80 * MM, 3.15 * MM, vertices=28), 'DIFFERENCE')
    apply_boolean(cradle_5i, add_cyl("Cut_5i_DeckRRClr", +37.50 * MM, +0.80 * MM, z5i_lo - 0.80 * MM, z5i_hi + 0.80 * MM, 4.45 * MM, vertices=32), 'DIFFERENCE')
    for btag, bx_s, by_s in (("N", BTN_NORTH_X, BTN_NORTH_Y), ("S", BTN_SOUTH_X, BTN_SOUTH_Y), ("W", BTN_WEST_X, BTN_WEST_Y), ("E", BTN_EAST_X, BTN_EAST_Y)):
        add_12mm_switch_pocket_with_crush_ribs(cradle_5i, f"5i_{btag}", bx_s, by_s, z5i_fl, z5i_hi + 0.20 * MM)
    for bi, (apx, apy) in enumerate(ACT_BOSS_COORDS):
        apply_boolean(cradle_5i, add_cyl(f"Union_5i_BossCollar_{bi}", apx, apy, z5i_lo, z5i_fl, 3.35 * MM, mat=mats["hinge"], vertices=28), 'UNION')
        apply_boolean(cradle_5i, add_cyl(f"Cut_5i_BossSeat_{bi}", apx, apy, 23.85 * MM + DZ_TUB, z5i_hi + 0.80 * MM, 3.08 * MM, vertices=28), 'DIFFERENCE')
        apply_boolean(cradle_5i, add_cyl(f"Cut_5i_M25_{bi}", apx, apy, z5i_lo - 0.80 * MM, z5i_hi + 0.80 * MM, 1.32 * MM, vertices=24), 'DIFFERENCE')
    clean_manifold_mesh(cradle_5i)

    # STL 5j: Committed In-Assembly D-Pad 4x Bare `12x12x7.30mm` SMD/THT Switch 4-Screw Anti-Rattle Cradle (`5j_DPad_12mmSwitch_Cradle`!)
    # Upgraded from 3 screws to 4 symmetric corner screws (`DPAD_BOSS_COORDS`: NW, SW, NE, SE) + full square East plate (`X = -49.20..-12.40 mm`, clears #4755 by +2.25 mm)!
    z5j_lo, z5j_hi, z5j_fl = 23.85 * MM + DZ_TUB, 28.35 * MM + DZ_TUB, 25.295 * MM + DZ_TUB
    cradle_5j = add_box("5j_DPad_12mmSwitch_Cradle", -49.20 * MM, -22.10 * MM, DPAD_Y - 20.20 * MM, DPAD_Y + 20.20 * MM, z5j_lo, z5j_hi, mat=mats["dpad"], col=col_shell, bevel=1.8 * MM, bevel_xy_only=True)
    tab_5j_e = add_box("Union_5j_EastRightTab", -23.50 * MM, -12.40 * MM, DPAD_Y - 18.20 * MM, DPAD_Y + 18.20 * MM, z5j_lo, z5j_hi, mat=mats["dpad"], bevel=1.6 * MM, bevel_xy_only=True)
    apply_boolean(cradle_5j, tab_5j_e, 'UNION')
    # Central spherical-dome anti-mash rocker pivot (unioned BEFORE switch pockets & boss seats!)
    anvil_5j = add_revolved_profile_z("Union_5j_AntiMashAnvil", DPAD_X, DPAD_Y, make_rocker_dome_profile(25.25 * MM + DZ_TUB, 30.82 * MM + DZ_TUB), segs=40, mat=mats["dpad"])
    apply_boolean(cradle_5j, anvil_5j, 'UNION')
    for dtag, dx, dy in (("UP", 0.0, DPAD_PITCH), ("DOWN", 0.0, -DPAD_PITCH), ("LEFT", -DPAD_PITCH, 0.0), ("RIGHT", DPAD_PITCH, 0.0)):
        add_12mm_switch_pocket_with_crush_ribs(cradle_5j, f"5j_{dtag}", DPAD_X + dx, DPAD_Y + dy, z5j_fl, z5j_hi + 0.45 * MM)
    for bi, (bpx, bpy_c) in enumerate(dpad_boss_coords):
        apply_boolean(
            cradle_5j,
            add_revolved_profile_z(
                f"Cut_5j_BossSeat_{bi}", bpx, bpy_c,
                [(26.39 * MM + DZ_TUB, 3.08 * MM), (27.90 * MM + DZ_TUB, 3.08 * MM), (28.70 * MM + DZ_TUB, 3.60 * MM)],
                segs=32
            ),
            'DIFFERENCE'
        )
        apply_boolean(cradle_5j, add_cyl(f"Cut_5j_M25_{bi}", bpx, bpy_c, z5j_lo - 0.65 * MM, z5j_hi + 1.15 * MM, 1.32 * MM, vertices=24), 'DIFFERENCE')
    # Shallow top-edge relief clearing `Union_Deck_GPSPatchGuide_S`
    apply_boolean(cradle_5j, add_box("Cut_5j_GPSGuideRelief", -50.00 * MM, -27.50 * MM, -2.75 * MM, -0.50 * MM, 27.60 * MM + DZ_TUB, 29.00 * MM + DZ_TUB), 'DIFFERENCE')
    clean_manifold_mesh(cradle_5j)

    # STL 5s: Zero-Reprint `A14` Button-Height Tuning Shims (`5s_Button_Height_Shims` — 4-minute card: `2x -0.60mm` & `2x -1.20mm` boss washers + `4x +0.60mm` pocket frames!)
    s5_cx, s5_cy = +196.0 * MM, +12.0 * MM
    shims_5s = add_box("5s_Button_Height_Shims", s5_cx - 1.0 * MM, s5_cx + 1.0 * MM, s5_cy - 22.0 * MM, s5_cy + 22.0 * MM, 0.0, 0.48 * MM, mat=mats["hinge"], col=col_shell)
    for row_i, sy_sh in enumerate((-19.5 * MM, -6.5 * MM, +6.5 * MM, +19.5 * MM)):
        # Left of spine: 4x `11.80 x 11.80 x 0.60 mm` open-center `+0.60 mm` pocket-raising frames (for short `<8.5mm` caps)
        pf_cx = s5_cx - 8.2 * MM
        pframe = add_box(f"Union_5s_PktShim_{row_i}", pf_cx - 5.90 * MM, pf_cx + 5.90 * MM, s5_cy + sy_sh - 5.90 * MM, s5_cy + sy_sh + 5.90 * MM, 0.0, 0.60 * MM, mat=mats["hinge"])
        apply_boolean(pframe, add_box(f"Cut_5s_PktOpen_{row_i}", pf_cx - 3.80 * MM, pf_cx + 3.80 * MM, s5_cy + sy_sh - 3.80 * MM, s5_cy + sy_sh + 3.80 * MM, -0.5 * MM, 1.2 * MM), 'DIFFERENCE')
        apply_boolean(shims_5s, add_box(f"Union_5s_TabL_{row_i}", pf_cx + 5.2 * MM, s5_cx, s5_cy + sy_sh - 0.8 * MM, s5_cy + sy_sh + 0.8 * MM, 0.0, 0.48 * MM, mat=mats["hinge"]), 'UNION')
        apply_boolean(shims_5s, pframe, 'UNION')
        # Right of spine: `2x 0.60 mm` + `2x 1.20 mm` `OD Ø5.20 / ID Ø2.70 mm` boss-seat lowering washers (for tall `>9.4mm` caps)
        bw_cx = s5_cx + 5.2 * MM
        bw_h = 0.60 * MM if row_i < 2 else 1.20 * MM
        bwash = add_cyl(f"Union_5s_BossShim_{row_i}", bw_cx, s5_cy + sy_sh, 0.0, bw_h, 2.60 * MM, mat=mats["hinge"], vertices=28)
        apply_boolean(bwash, add_cyl(f"Cut_5s_BossID_{row_i}", bw_cx, s5_cy + sy_sh, -0.5 * MM, 2.0 * MM, 1.35 * MM, vertices=24), 'DIFFERENCE')
        apply_boolean(shims_5s, add_box(f"Union_5s_TabR_{row_i}", s5_cx, bw_cx - 1.8 * MM, s5_cy + sy_sh - 0.8 * MM, s5_cy + sy_sh + 0.8 * MM, 0.0, 0.48 * MM, mat=mats["hinge"]), 'UNION')
        apply_boolean(shims_5s, bwash, 'UNION')
    clean_manifold_mesh(shims_5s)
    shims_5s.hide_render = True

    # STL 5k: Drop-In Printed Translucent NeoPixel Jewel 7 (`#2226`) Diffuser Disc (`Ø25.52 x 3.28 mm` — fits exact same `Ø25.73 mm` Deck watch-glass bezel!)
    # Prints FLIPPED (`rx = 180 deg`) on flat `Z = 31.38 mm` top face (`0.00 mm^2` >35-deg overhang, `Z play = 0.043 mm`, `XY play = 0.120 mm`!):
    #   - `#2226` bare PCB outer rim (`r = 10.95..11.502 mm` with LEDs UP `+Z`) sits at `Z = 27.08..28.08 mm`, while 7 LEDs (`r <= 10.80 mm`) reach `Z = 29.58 mm`.
    jewel_bezel = add_revolved_profile_z(
        "5k_NeoPixel_Jewel_Diffuser", JEWEL_X, JEWEL_Y,
        [
            (28.100 * MM + DZ_TUB, 11.760 * MM),
            (28.270 * MM + DZ_TUB, 11.760 * MM),
            (29.900 * MM + DZ_TUB, 12.760 * MM),
            (BASE_H - 0.020 * MM,  12.760 * MM),
        ],
        segs=64, mat=mats["diffuser"], col=col_shell
    )
    apply_boolean(jewel_bezel, add_cyl("Cut_5k_LEDDome", JEWEL_X, JEWEL_Y, 27.80 * MM + DZ_TUB, 29.92 * MM + DZ_TUB, 10.95 * MM, vertices=56), 'DIFFERENCE')
    for sx_j in (-1, 1):
        j_hook = add_prism_y(
            f"Union_5k_LockHook_{sx_j}", JEWEL_Y - 2.30 * MM, JEWEL_Y - 1.10 * MM,
            [
                (JEWEL_X + sx_j * 10.95 * MM, 28.100 * MM + DZ_TUB),
                (JEWEL_X + sx_j * 12.02 * MM, 28.088 * MM + DZ_TUB),
                (JEWEL_X + sx_j * 10.95 * MM, 29.720 * MM + DZ_TUB),
            ],
            mat=mats["diffuser"]
        )
        apply_boolean(jewel_bezel, j_hook, 'UNION')
    clean_manifold_mesh(jewel_bezel)

    # STL 5l: Optional Flush Solid Blank Coin (`5l_NeoPixel_Blank_Coin` — `Ø25.40 x 1.55 mm` solid Warm Putty/Creme disc if the builder skips `#2226`!)
    cr5l_x, cr5l_y = +185.0 * MM, +52.0 * MM
    blank_5l = add_cyl("5l_NeoPixel_Blank_Coin", cr5l_x, cr5l_y, 0.0, 1.55 * MM, 12.70 * MM, mat=mats["deck"], col=col_shell, vertices=64)
    clean_manifold_mesh(blank_5l)
    blank_5l.hide_render = True

    # STL 5m: Bolt-Down `EGSCST SS12D00` Slide-Switch Clamp (`5m_Slide_Switch_Clamp` — `#36`: bolts to `SwClamp_M25`, prints `ry = +90 deg` on `X = -40.60 mm` with `0.00 mm^2` overhang!)
    clamp_5m = add_box("5m_Slide_Switch_Clamp", -46.30 * MM, -40.60 * MM, -13.50 * MM, +1.20 * MM, 8.64 * MM, 13.55 * MM, mat=mats["tub"], col=col_shell)
    apply_boolean(clamp_5m, add_box("Union_5m_PocketJaw", -47.650 * MM, -40.60 * MM, -8.35 * MM, +0.35 * MM, 8.64 * MM, 13.55 * MM, mat=mats["tub"]), 'UNION')
    apply_boolean(clamp_5m, add_box("Union_5m_TopCap", -50.50 * MM, -40.60 * MM, -8.35 * MM, +0.35 * MM, 12.365 * MM, 13.55 * MM, mat=mats["tub"]), 'UNION')
    apply_boolean(clamp_5m, add_box("Cut_5m_PinWindow", -48.20 * MM, -40.00 * MM, -7.30 * MM, -0.70 * MM, 9.20 * MM, 11.80 * MM), 'DIFFERENCE')
    apply_boolean(clamp_5m, add_prism_z("Cut_5m_M25Sh", 8.00 * MM, 14.20 * MM, make_teardrop_xy_pts(-43.50 * MM, -10.80 * MM, 1.30 * MM, apex_dir_x=-1.0, phi_deg=56.0)), 'DIFFERENCE')
    apply_boolean(clamp_5m, add_prism_z("Cut_5m_M25CB", 11.20 * MM, 14.20 * MM, make_teardrop_xy_pts(-43.50 * MM, -10.80 * MM, 2.05 * MM, apex_dir_x=-1.0, phi_deg=56.0)), 'DIFFERENCE')
    clean_manifold_mesh(clamp_5m)

    # STL 5n: Committed In-Assembly Upper-Left Pill Status LED Shroud (`5n_Pill_LED_Shroud` — East bound trimmed to `-29.20 mm` for wide-open `#3885` speaker drop-in + reinforced `r = 2.98 mm` boss seats!)
    ret_5n = add_box("5n_Pill_LED_Shroud", -49.35 * MM, -29.20 * MM, +26.15 * MM, +41.95 * MM, 24.10 * MM + DZ_TUB, 28.82 * MM + DZ_TUB, mat=mats["pill"], col=col_shell, bevel=1.6 * MM, bevel_xy_only=True)
    for ptag_n, pnx, pny in (("W", -45.50 * MM, +30.50 * MM), ("N", -35.00 * MM, +38.30 * MM)):
        apply_boolean(
            ret_5n,
            add_revolved_profile_z(
                f"Cut_5n_BossSeat_{ptag_n}", pnx, pny,
                [(25.66 * MM + DZ_TUB, 2.98 * MM), (28.05 * MM + DZ_TUB, 2.98 * MM), (28.95 * MM + DZ_TUB, 3.65 * MM)],
                segs=32
            ),
            'DIFFERENCE'
        )
        apply_boolean(ret_5n, add_cyl(f"Cut_5n_M25_{ptag_n}", pnx, pny, 23.50 * MM + DZ_TUB, 29.50 * MM + DZ_TUB, 1.32 * MM, vertices=24), 'DIFFERENCE')
    apply_boolean(ret_5n, add_cyl("Cut_5n_LEDBore", PILL_BTN_X, PILL_BTN_Y, 23.50 * MM + DZ_TUB, 29.50 * MM + DZ_TUB, 2.65 * MM, vertices=24), 'DIFFERENCE')
    clean_manifold_mesh(ret_5n)

    # STL 5p: Header-Ready Open-East C-Clamp for Circular `Ø14.0 mm` `INMP441` I2S Microphone (`5p_INMP441_Mic_Retainer`)
    ret_5p = add_box(
        "5p_INMP441_Mic_Retainer",
        LID_MIC_X - 7.60 * MM, LID_MIC_X + 3.20 * MM,
        LID_MIC_Y - 12.40 * MM, LID_MIC_Y + 12.40 * MM,
        48.200 * MM + DZ_TUB, 49.950 * MM + DZ_TUB,
        mat=mats["hinge"], col=col_shell, bevel=2.0 * MM, bevel_xy_only=True
    )
    pad_5p_pcb = add_cyl("Union_5p_PCBClampPad", LID_MIC_X, LID_MIC_Y, 49.800 * MM + DZ_TUB, 50.240 * MM + DZ_TUB, 6.85 * MM, mat=mats["hinge"], vertices=48)
    apply_boolean(ret_5p, pad_5p_pcb, 'UNION')
    for sy_m in (-1, 1):
        bpad_5p = add_cyl(f"Union_5p_BossSeatPad_{sy_m}", LID_MIC_X, LID_MIC_Y + sy_m * INMP441_BOSS_DY, 49.800 * MM + DZ_TUB, 50.220 * MM + DZ_TUB, 2.65 * MM, mat=mats["hinge"], vertices=32)
        apply_boolean(bpad_5p, add_cyl(f"Cut_5p_RingClr_{sy_m}", LID_MIC_X, LID_MIC_Y, 49.950 * MM + DZ_TUB, 51.00 * MM + DZ_TUB, 8.58 * MM, vertices=48), 'DIFFERENCE')
        apply_boolean(ret_5p, bpad_5p, 'UNION')
        apply_boolean(ret_5p, add_cyl(f"Cut_5p_M25_{sy_m}", LID_MIC_X, LID_MIC_Y + sy_m * INMP441_BOSS_DY, 47.60 * MM + DZ_TUB, 51.00 * MM + DZ_TUB, 1.32 * MM, vertices=24), 'DIFFERENCE')
    apply_boolean(
        ret_5p,
        add_box("Cut_5p_EastHeaderOpen", LID_MIC_X + 1.80 * MM, LID_MIC_X + 10.00 * MM, LID_MIC_Y - 5.80 * MM, LID_MIC_Y + 5.80 * MM, 47.60 * MM + DZ_TUB, 51.50 * MM + DZ_TUB),
        'DIFFERENCE'
    )
    apply_boolean(ret_5p, add_cyl("Cut_5p_PCBAndRingClr", LID_MIC_X, LID_MIC_Y, 50.240 * MM + DZ_TUB, 53.20 * MM + DZ_TUB, 8.58 * MM, vertices=48), 'DIFFERENCE')
    apply_boolean(ret_5p, add_box("Cut_5p_MEMSCanWindow", LID_MIC_X - 2.60 * MM, LID_MIC_X + 2.60 * MM, LID_MIC_Y - 2.30 * MM, LID_MIC_Y + 2.30 * MM, 47.60 * MM + DZ_TUB, 51.50 * MM + DZ_TUB, bevel=0.6 * MM, bevel_xy_only=True), 'DIFFERENCE')
    clean_manifold_mesh(ret_5p)

    # =========================================================================
    # REAL 1:1 INTERNAL HARDWARE + MODELED SCREWS + 3D WIRING
    # =========================================================================
    # 1. Raspberry Pi 5 — layout from OFFICIAL mechanical drawing + STEP (rpi-5b_no_graphics.step):
    #    PCB X -48.60..+36.40, Y +3.90..+59.90, Z +4.14..+5.74; RJ45 South-East, USB 3.0 (blue) middle stack, USB 2.0 North stack;
    #    USB-A faces X +39.40; inserted microSD card (HW_1m_Pi5_InsertedMicroSD) overhangs PI_X0 by 1.90 mm nominal / 2.05 mm max.
    def pib(name, x0, x1, y0, y1, z0, z1, mat, bevel=0.0):
        return add_box(name, PI_X0 + x0, PI_X0 + x1, PI_Y0 + y0, PI_Y0 + y1, z0, z1, mat=mat, col=col_hw, bevel=bevel, bevel_xy_only=bevel > 0)
    pi_pcb = pib("HW_1_Pi5_PCB", 0.0, PI_PCB_W, 0.0, PI_PCB_D, PI_PCB_Z0, PI_PCB_Z1, mat_pi_pcb, bevel=3.0 * MM)
    for ix, dx in enumerate((3.50 * MM, 61.50 * MM)):
        for iy, dy in enumerate((3.50 * MM, 52.50 * MM)):
            ph = add_cyl(f"Cut_Pi5Hole_{ix}_{iy}", pi_x0 + dx, pi_y0 + dy, PI_PCB_Z0 - 0.50 * MM, PI_PCB_Z1 + 0.50 * MM, 1.40 * MM, vertices=20)
            apply_boolean(pi_pcb, ph, 'DIFFERENCE')
    clean_manifold_mesh(pi_pcb)
    # Official Active Cooler (63.5 x 42.5, top = PI_PCB_Z1 + 11.96 = 17.70 mm -> 0.90 mm intake gap under #3885 speaker 18.60 mm)
    cooler = add_prism_z(
        "HW_1b_Pi5_ActiveCooler", PI_PCB_Z1 + 4.06 * MM, PI_PCB_Z1 + 11.96 * MM,
        [(PI_X0 + 0.5 * MM, PI_Y0 + 6.5 * MM), (PI_X0 + 36.2 * MM, PI_Y0 + 6.5 * MM), (PI_X0 + 36.9 * MM, PI_Y0 + 8.9 * MM),
         (PI_X0 + 45.0 * MM, PI_Y0 + 17.8 * MM), (PI_X0 + 64.0 * MM, PI_Y0 + 17.8 * MM), (PI_X0 + 64.0 * MM, PI_Y0 + 49.0 * MM),
         (PI_X0 + 0.5 * MM, PI_Y0 + 49.0 * MM)],
        mat=mat_cooler_alu, col=col_hw
    )
    add_cyl("HW_1c_Pi5_CoolerFan", PI_X0 + 41.7 * MM, PI_Y0 + 33.7 * MM, PI_PCB_Z1 + 11.36 * MM, PI_PCB_Z1 + 11.98 * MM, 14.0 * MM, mat=mat_adafruit_blk, col=col_hw, vertices=40)
    pib("HW_1d_Pi5_USB3_Blue", 70.46 * MM, 88.00 * MM, 21.75 * MM, 36.25 * MM, PI_PCB_Z1 + 0.02 * MM, PI_PCB_Z1 + 15.53 * MM, mat_usb_blue)
    pib("HW_1e_Pi5_USB2_Stack", 70.33 * MM, 87.78 * MM, 39.75 * MM, 54.25 * MM, PI_PCB_Z1 + 0.02 * MM, PI_PCB_Z1 + 15.53 * MM, mat_steel)
    pib("HW_1f_Pi5_Ethernet", 66.45 * MM, 88.05 * MM, 2.47 * MM, 18.04 * MM, PI_PCB_Z1 + 0.02 * MM, PI_PCB_Z1 + 13.32 * MM, mat_steel)
    # South-edge connectors (unused here — 5 V comes in on GPIO pins 2/6) overhang the PCB edge by 1.63 mm toward the battery
    pib("HW_1g_Pi5_USBC", 6.70 * MM, 15.70 * MM, -1.63 * MM, 5.80 * MM, PI_PCB_Z1 + 0.02 * MM, PI_PCB_Z1 + 3.36 * MM, mat_steel)
    pib("HW_1g_Pi5_HDMI0", 22.20 * MM, 29.40 * MM, -1.63 * MM, 6.20 * MM, PI_PCB_Z1 + 0.02 * MM, PI_PCB_Z1 + 3.36 * MM, mat_steel)
    pib("HW_1g_Pi5_HDMI1", 35.60 * MM, 42.80 * MM, -1.63 * MM, 6.20 * MM, PI_PCB_Z1 + 0.02 * MM, PI_PCB_Z1 + 3.36 * MM, mat_steel)
    pib("HW_1g_Pi5_PCIe_FFC", 1.10 * MM, 4.65 * MM, 23.10 * MM, 36.80 * MM, PI_PCB_Z1 + 0.02 * MM, PI_PCB_Z1 + 3.96 * MM, mat_proto_pcb)
    pib("HW_1g_Pi5_PoE_Header", 58.96 * MM, 64.04 * MM, 6.96 * MM, 12.04 * MM, PI_PCB_Z1 + 0.02 * MM, PI_PCB_Z1 + 8.56 * MM, mat_brass)
    pib("HW_1g_Pi5_MicroSD_Socket", 2.25 * MM, 13.65 * MM, 22.10 * MM, 34.10 * MM, PI_PCB_Z0 - 1.45 * MM, PI_PCB_Z0 - 0.02 * MM, mat_steel)
    # Explicit inserted microSD card (15.0 x 11.0 x 1.0 mm; modelled at max-tolerance 2.05 mm overhang past PI_X0 against
    # the official STEP X = +13.100 mm card stop, with 0.70 mm body + 1.00 mm West fingernail pull-lip -> guarded by Suite 2!).
    mat_microsd_card = make_pbr("MicroSD_Card_GoldRed", (0.78, 0.16, 0.12), roughness=0.34, metallic=0.04)
    sd_yc = PI_Y0 + PI_MICROSD_YC
    sd_x0 = PI_X0 - MICROSD_OVERHANG_WORST
    sd_card = add_box("HW_1m_Pi5_InsertedMicroSD", sd_x0 + 1.80 * MM, PI_X0 + 13.05 * MM,
                      sd_yc - MICROSD_W * 0.5, sd_yc + MICROSD_W * 0.5,
                      PI_PCB_Z0 - 0.95 * MM, PI_PCB_Z0 - 0.25 * MM, mat=mat_microsd_card, col=col_hw)
    apply_boolean(sd_card, add_box("Union_MicroSD_FingernailLip", sd_x0, sd_x0 + 1.85 * MM,
                                   sd_yc - MICROSD_W * 0.5, sd_yc + MICROSD_W * 0.5,
                                   PI_PCB_Z0 - 1.25 * MM, PI_PCB_Z0 - 0.25 * MM, mat=mat_microsd_card), 'UNION')
    clean_manifold_mesh(sd_card)
    # Samsung FIT Plus 64 GB (MUF-64AB/APC, 23.6 x 18.8 x 7.3 mm) in the LOWER & UPPER USB 3.0 ports, conservative 11.80 mm
    # protrusion (11.60 mm nominal): tip at X +51.20 vs +51.77 bay wall -> +0.57 mm conservative / +0.77 mm nominal air.
    fp_tip = PI_USB_FACE_X + FITPLUS_PROTRUDE_WORST
    fp_yc = PI_Y0 + PI_USB3_YC
    for fp_name, fp_zc, fp_hide in (("Ref_Samsung_FitPlus", PI_USB_LO_ZC, False), ("Ref_Samsung_FitPlus_UpperPortAlt", PI_USB_HI_ZC, True)):
        fit_plus = add_box(fp_name, fp_tip - FITPLUS_L + 12.0 * MM, fp_tip, fp_yc - FITPLUS_W * 0.5, fp_yc + FITPLUS_W * 0.5,
                           fp_zc - FITPLUS_T * 0.5, fp_zc + FITPLUS_T * 0.5, mat=mat_usb_blk, col=col_hw, bevel=1.0 * MM)
        apply_boolean(fit_plus, add_box(f"Union_{fp_name}_USBAPlug", fp_tip - FITPLUS_L, fp_tip - FITPLUS_L + 12.2 * MM,
                                        fp_yc - 6.0 * MM, fp_yc + 6.0 * MM, fp_zc - 2.25 * MM, fp_zc + 2.25 * MM, mat=mat_steel), 'UNION')
        clean_manifold_mesh(fit_plus)
        fit_plus.hide_render = fp_hide
    # 40-pin GPIO header + plugged 2x20 socket / Dupont housings (top = PI_PCB_Z1 + 14.56 = 20.30 mm)
    pib("HW_1h_Pi5_40Pin_GPIO_Pins", 7.10 * MM, 57.90 * MM, 49.96 * MM, 55.04 * MM, PI_PCB_Z1 + 0.02 * MM, PI_PCB_Z1 + 8.56 * MM, mat_brass)
    pib("HW_1i_Pi5_40Pin_PluggedConnector", 6.70 * MM, 58.30 * MM, 49.90 * MM, 55.10 * MM, PI_PCB_Z1 + 8.58 * MM, PI_PCB_Z1 + 14.56 * MM, mat_adafruit_blk, bevel=0.3 * MM)
    # Dual vertical 22-pin 0.5 mm CAM/DISP FPC connectors (uncrossed lanes: Waveshare DSI -> West slot = CAM/DISP 1, Camera 3 CSI -> East slot = CAM/DISP 0, the one nearer Ethernet), top 3.97 above the PCB
    pib("HW_1j_Pi5_CAMDISP1_DSI_Conn", 47.10 * MM, 50.65 * MM, 0.14 * MM, 16.84 * MM, PI_PCB_Z1 + 0.02 * MM, PI_PCB_Z1 + 3.97 * MM, mat_proto_pcb)
    pib("HW_1k_Pi5_CAMDISP0_CSI_Conn", 53.30 * MM, 56.85 * MM, 0.14 * MM, 16.84 * MM, PI_PCB_Z1 + 0.02 * MM, PI_PCB_Z1 + 3.97 * MM, mat_proto_pcb)

    # 2. Adafruit #5035 3-Cell 10,050mAh Battery — REAL envelope `66.6 x 55.3 x 18.7 mm` (3x 18650 GLB scaled to the #5035 spec)
    import_and_place_cad(
        "adafruit_353_3cell_18650.glb",
        "HW_2_Battery_Adafruit5035",
        exact_bbox=(BATT_X0, BATT_X1, BATT_Y0, BATT_Y1, BATT_Z0, BATT_Z1),
        rot_euler=(math.pi * 0.5, 0, 0), mat_override=mat_batt_blue, col=col_hw,
        placeholder_bbox_mm=(-35.800, 30.800, -53.750, 1.550, 1.850, 20.550)
    )

    # 3. Pololu U3V70F5 5V Boost (`15.24 x 40.64 x 5.48 mm` 1:1 vendor mesh in the right side bay; not shipped,
    #    see fetch_vendor_cad.py -> placeholder box with the same envelope when it is missing)
    import_and_place_cad(
        "pololu_u3v70x.glb",
        "HW_3_Boost_Pololu_U3V70F5",
        target_min_xyz=(pol_x0, pol_y0, pol_z0 + 0.04 * MM),
        axis_map=('-z', 'x', '-y'), mat_override=mat_pololu_teal, col=col_hw,   # proper rotation (det +1)
        placeholder_bbox_mm=(34.400, 49.640, -44.500, -3.860, 3.440, 8.925), vendor=True
    )

    # 4. Adafruit #4755 bq24074 USB-C Charger (1:1 STL inverted under Centered Bottom-Edge -Y Port; unused DC barrel jack & north JST shrouds desoldered since BAT/GND wire directly to WAGOs!)
    chg_cad = import_and_place_cad(
        "adafruit_4755_bq24074.stl",
        "HW_4_Charger_Adafruit4755",
        axis_map=('y', 'x', '-z'),
        custom_shift=(CHG_SHIFT_X, CHG_SHIFT_Y, CHG_TOP_Z),
        mat_override=mat_adafruit_blk, col=col_hw,
        placeholder_bbox_mm=(-10.150, 22.870, -70.632, -31.550, 23.470, 28.250)
    )
    chg_is_mesh = "cad_placeholder" not in chg_cad
    bm_chg = bmesh.new()
    bm_chg.from_mesh(chg_cad.data)
    bm_chg.verts.ensure_lookup_table()
    mw_chg = chg_cad.matrix_world
    vis_c = set()
    del_chg = []
    for vc in bm_chg.verts:
        if vc.index in vis_c:
            continue
        comp_c = []
        stk_c = [vc]
        vis_c.add(vc.index)
        while stk_c:
            cur_c = stk_c.pop()
            comp_c.append(cur_c)
            for ec in cur_c.link_edges:
                nbc = ec.other_vert(cur_c)
                if nbc.index not in vis_c:
                    vis_c.add(nbc.index)
                    stk_c.append(nbc)
        min_wz = min((mw_chg @ pv.co).z for pv in comp_c)
        max_wy = max((mw_chg @ pv.co).y for pv in comp_c)
        if min_wz < 20.55 * MM + DZ_CHG or (min_wz < 24.85 * MM + DZ_CHG and max_wy > -50.5 * MM):
            del_chg.extend(comp_c)
    if del_chg and chg_is_mesh:
        bmesh.ops.delete(bm_chg, geom=del_chg, context='VERTS')
        bm_chg.normal_update()
        bm_chg.to_mesh(chg_cad.data)
    bm_chg.free()
    # Also boolean-trim the manifold-merged DC barrel jack housing (`X = +5.2..+19.5, Y = -72.5..-52.2`) (desoldered)
    if chg_is_mesh:
        apply_exact_boolean(chg_cad, add_box("Cut_Chg_DesolderedBarrel", +5.2 * MM, +19.5 * MM, -72.5 * MM, -52.2 * MM, 18.95 * MM + DZ_CHG, 25.81 * MM + DZ_CHG), 'DIFFERENCE')

    # 4.5) EGSCST SS12D00-G4 / G5 Mini Vertical Slide Switch (`8.70 x 3.70 x 3.70 mm` body on Left Flank + `-X` thumb actuator + `3x` rear pins!)
    sw_ss12 = add_box(
        "HW_5_SlideSwitch_805",
        -51.375 * MM, -47.675 * MM,
        -8.350 * MM, +0.350 * MM,
        8.640 * MM, 12.340 * MM,
        mat=mat_steel, col=col_hw
    )
    apply_boolean(
        sw_ss12,
        add_box("Union_SS12_Knob", -52.20 * MM, -51.35 * MM, -4.75 * MM, -3.25 * MM, 9.75 * MM, 11.25 * MM, mat=mat_adafruit_blk),
        'UNION'
    )
    for pi_s, py_s in enumerate((-6.54 * MM, -4.00 * MM, -1.46 * MM)):
        apply_boolean(
            sw_ss12,
            add_box(f"Union_SS12_Pin_{pi_s}", -47.70 * MM, -44.20 * MM, py_s - 0.30 * MM, py_s + 0.30 * MM, 10.20 * MM, 10.80 * MM, mat=mat_brass),
            'UNION'
        )
    clean_manifold_mesh(sw_ss12)

    # 6. Adafruit #3885 STEMMA Speaker (`36.83 x 30.48 x 6.57 mm`, cone-up at `Z = 18.60..25.17 mm` on 4x M2 bosses, 100% west of `X=+10.5` MIPI bay!)
    import_and_place_cad(
        "adafruit_3885_stemma_speaker.stl",
        "HW_6_Speaker_Adafruit3885",
        axis_map=('y', 'x', '-z'),
        target_min_xyz=(SPK3885_SHIFT_X, SPK3885_SHIFT_Y, 18.60 * MM + DZ_TUB),
        mat_override=mat_adafruit_blk, col=col_hw,
        placeholder_bbox_mm=(-26.550, 10.280, 15.260, 45.740, 20.100, 26.670)
    )
    spk_mesh = add_box(
        "HW_6b_Speaker_AcousticMesh",
        SPK_X - 15.2 * MM, SPK_X + 14.55 * MM, SPK_Y - 10.8 * MM, SPK_Y + 10.8 * MM,
        BASE_H - DECK_ROOF_T - 0.14 * MM, BASE_H - DECK_ROOF_T - 0.03 * MM,
        mat=mat_acoustic_mesh, col=col_hw, bevel=3.0 * MM, bevel_xy_only=True
    )
    for s_idx, (s3x, s3y) in enumerate(SPK3885_M2_COORDS):
        apply_boolean(spk_mesh, add_cyl(f"Cut_SpkMesh_Boss_{s_idx}", s3x, s3y, 28.00 * MM + DZ_TUB, 30.00 * MM + DZ_TUB, 3.75 * MM, vertices=24), 'DIFFERENCE')
    clean_manifold_mesh(spk_mesh)
    # 6a. Lower-Base North-East `MTCELL 12-Pin 0.5mm-to-DIP 2.54mm Converter Board` (`26.00 x 24.00 x 3.50 mm` at `X = +16.20..+42.20, Y = +35.80..+59.80, Z = 23.30..26.80 mm`, ZIF mouth North `+Y`!)
    conv_base = add_box(
        "Ref_FFC_Conv_Base",
        +16.20 * MM, +42.20 * MM, +35.80 * MM, +59.80 * MM,
        25.20 * MM + DZ_TUB, 26.80 * MM + DZ_TUB, mat=mat_amp_blue, col=col_hw, bevel=0.4 * MM, bevel_xy_only=True
    )
    apply_boolean(
        conv_base,
        add_box("Union_BaseConv_ZIF12", +22.70 * MM, +35.70 * MM, +54.30 * MM, +59.80 * MM, 23.30 * MM + DZ_TUB, 25.22 * MM + DZ_TUB, mat=mat_proto_pcb),
        'UNION'
    )
    clean_manifold_mesh(conv_base)

    # 6b. Optional Modular Adafruit #2226 NeoPixel Jewel 7 (`Ø22.95 x 2.50 mm` at `JEWEL_X = +35.00, JEWEL_Y = +30.50 mm`, `Z = 27.08..29.58 mm`, LEDs facing UP `+Z` into watch-glass bezel!)
    import_and_place_cad(
        "adafruit_2226_neopixel_jewel.glb",
        "HW_16_NeoPixel_Jewel_2226",
        target_center_xy_zmin=(JEWEL_X, JEWEL_Y, 27.08 * MM + DZ_TUB),
        rot_euler=(-math.pi * 0.5, 0.0, 0.0), col=col_hw,
        placeholder_bbox_mm=(23.502, 46.498, 19.001, 41.999, 28.580, 31.080)
    )

    # 7. Zero-Protoboard Bare `12x12x7.30 mm` Tactile Switches (`8x` QTEATAK SMD / THT seated in `5j_DPad_12mmSwitch_Cradle` & `5i_Real_4Button_Cradle`!)
    sw_coords = [
        ("DPAD_UP",    DPAD_X,              DPAD_Y + DPAD_PITCH, 25.315 * MM + DZ_TUB, 32.575 * MM + DZ_TUB),
        ("DPAD_DOWN",  DPAD_X,              DPAD_Y - DPAD_PITCH, 25.315 * MM + DZ_TUB, 32.575 * MM + DZ_TUB),
        ("DPAD_LEFT",  DPAD_X - DPAD_PITCH, DPAD_Y,              25.315 * MM + DZ_TUB, 32.575 * MM + DZ_TUB),
        ("DPAD_RIGHT", DPAD_X + DPAD_PITCH, DPAD_Y,              25.315 * MM + DZ_TUB, 32.575 * MM + DZ_TUB),
        ("BTN_SOUTH",      BTN_SOUTH_X,             BTN_SOUTH_Y,             22.230 * MM + DZ_TUB, 29.490 * MM + DZ_TUB),
        ("BTN_EAST",      BTN_EAST_X,             BTN_EAST_Y,             22.230 * MM + DZ_TUB, 29.490 * MM + DZ_TUB),
        ("BTN_NORTH",      BTN_NORTH_X,             BTN_NORTH_Y,             22.230 * MM + DZ_TUB, 29.490 * MM + DZ_TUB),
        ("BTN_WEST",      BTN_WEST_X,             BTN_WEST_Y,             22.230 * MM + DZ_TUB, 29.490 * MM + DZ_TUB),
    ]
    for sname, sx_c, sy_c, sw_z0, stem_ztop in sw_coords:
        sw_obj = add_box(
            f"HW_7_Switch_{sname}",
            sx_c - 6.00 * MM, sx_c + 6.00 * MM,
            sy_c - 6.00 * MM, sy_c + 6.00 * MM,
            sw_z0, sw_z0 + 3.500 * MM,
            mat=mat_adafruit_blk, col=col_hw, bevel=0.35 * MM, bevel_xy_only=True
        )
        apply_boolean(sw_obj, add_cyl(f"Union_SwCollar_{sname}", sx_c, sy_c, sw_z0 + 3.45 * MM, sw_z0 + 4.35 * MM, 3.35 * MM, mat=mat_steel, vertices=28), 'UNION')
        apply_boolean(sw_obj, add_box(f"Union_SwStem73_{sname}", sx_c - 1.90 * MM, sx_c + 1.90 * MM, sy_c - 1.90 * MM, sy_c + 1.90 * MM, sw_z0 + 4.30 * MM, stem_ztop, mat=mat_adafruit_blk), 'UNION')
        for smd_sx in (-1, 1):
            for smd_sy in (-1, 1):
                # real QTEATAK gull-wing tip span = 16.0 mm. DPAD_LEFT sits 8.0 mm from the deck wall, so that one switch is
                # dropped into its (square, 4-sided) pocket rotated 90 deg -> leads run along Y.
                lx0_, lx1_ = sx_c + smd_sx * 5.95 * MM - (2.05 * MM if smd_sx < 0 else 0.0), sx_c + smd_sx * 5.95 * MM + (2.05 * MM if smd_sx > 0 else 0.0)
                ly0_, ly1_ = sy_c + smd_sy * 2.50 * MM - 0.45 * MM, sy_c + smd_sy * 2.50 * MM + 0.45 * MM
                if sname == "DPAD_LEFT":
                    lx0_, lx1_, ly0_, ly1_ = sx_c + (ly0_ - sy_c), sx_c + (ly1_ - sy_c), sy_c + (lx0_ - sx_c), sy_c + (lx1_ - sx_c)
                apply_boolean(
                    sw_obj,
                    add_box(f"Union_SwSMD_{sname}_{smd_sx}_{smd_sy}", lx0_, lx1_, ly0_, ly1_, sw_z0 + 0.05 * MM, sw_z0 + 0.55 * MM, mat=mat_steel),
                    'UNION'
                )
        clean_manifold_mesh(sw_obj)

    # 8. BOTH Genuine Snap-Detent Metal Hinge Parts + Unobstructed 3-Ribbon Coils + Isolated Left Loop Wire Pigtail!
    hinge_hw_lid = build_hinge_cartridge_hw(mat_steel, mat_brass, mat_dark_screw, col_hw)
    # the 3 hinge service loops (`HW_8c/8d/8k_RibbonCoil_*_Loop`) are generated per lid angle by `pose_hinge_ribbons()`.

    # 9. current: 3 WAGO lever blocks standing ENTRIES-UP in the South bay (221-413 +5V, 221-415 button GND, 221-413 power GND)
    for wi, (wx0, wx1) in enumerate(WAGO_XS):
        add_box(f"HW_9_WAGO221_{wi}", wx0, wx1, WAGO_Y0, WAGO_Y1, WAGO_Z0, WAGO_Z1, mat=mat_wago_clear, col=col_hw, bevel=0.4 * MM)
        n_p = WAGO_POLES[wi]
        pitch = (wx1 - wx0) / n_p
        for li in range(n_p):
            lx0 = wx0 + li * pitch + 0.60 * MM
            add_box(f"HW_9_WAGOLever_{wi}_{li}", lx0, lx0 + pitch - 1.20 * MM, WAGO_Y1 + 0.02 * MM, WAGO_Y1 + 0.60 * MM,
                    WAGO_Z0 + 5.00 * MM, WAGO_Z1 - 1.00 * MM, mat=mat_wago_orange, col=col_hw)

    # 10. 3D Routed Base Power, Control, SPI & Audio Wire Harnesses (`0.000 mm^3` Shell & Component Interference!)
    # every discrete base wire polyline now lives in `CR.base_misc_wires()` (single source for the model and the cable-length report).
    wire_mat_lut = {"red": mat_wire_red, "black": mat_wire_blk, "orange": mat_wire_org, "yellow": mat_wire_yel,
                    "green": mat_wire_grn, "purple": mat_wire_pur, "spi_blue": mat_spi_harness, "coax_black": mat_usb_blk}
    for wdef in CR.base_misc_wires():
        add_wire_tube(wdef["name"], [(x * MM, y * MM, z * MM) for (x, y, z) in wdef["pts"]], wdef["r"] * MM,
                      wire_mat_lut[wdef["mat"]], col_hw, densify=wdef["densify"])
    # (a) Battery #5035 -> Left WAGO (+VBAT Red) & Right WAGO (GND Black) via clear open south gaps
    # (b) Left WAGO (+VBAT) -> #4755 Charger `BAT` & Pololu `VIN` (100% clear of WAGOSnug, BattSnug & Chg4755!)
    # (c) Right WAGO (GND) -> Pololu `GND` & #4755 `GND`
    # (d) `SS12D00` Slide Switch (Left Wall) -> Pololu `EN` True-Disconnect Control Lead (`Z = 6.5 mm` safely below all `Z >= 8.8 mm` Deck struts & clear of `SwClamp_M25`!)
    # (e) Pololu Regulated 5.0V Output -> Pi 5 40-Pin Header Pins 2,4 (5V) & Pins 6,9 (GND) (`Z <= 21.8 mm` cleanly below `Ref_FFC_Conv_Base` `23.30 mm`!)
    # Pololu 5V -> Pi pin 2 & GND -> pin 6 (WEST end of the 40-pin header), routed at Z <= 20.32 UNDER the ribbon layer
    # 5V / GND now run along the Pi's south edge (Y = 5.0, Z 11-13, above the PCB edge / below the deck struts) and up the WEST side to pins 2 / 6,
    # so they never cross the converter->GPIO harness or the ribbon layer.
    # (f) GPIO Switch Cradles, Base 12-Pin Converter, #3885 STEMMA Speaker & Optional #2226 NeoPixel Jewel -> Pi 5 40-Pin Connector
    # (g) Base MIPI FPC Ribbon Leads from the two Pi 5 CAM/DISP connectors (`X <= +14.8 mm` west of `Ref_FFC_Conv_Base` & `Z = 24.5 mm` above GPIO wires!)

    # 10c. current GPS home: 16 x 22 x 1.6 mm 5-pin breakout standing in the West-wall card slot (components inboard, +X) and the
    #      25 x 25 x 4 mm ceramic patch glued face-up to the deck roof in its 25.5 mm pocket; u.FL coax loop between them.
    mat_gps_ceramic = make_pbr("GPS_Ceramic_Patch", (0.76, 0.58, 0.34), roughness=0.26, metallic=0.08)
    gps_pcb = add_box("HW_15_GPS_PCB", GPS_SLOT_X[0], GPS_SLOT_X[1], GPS_SLOT_Y[0], GPS_SLOT_Y[1], GPS_SLOT_Z[0], GPS_SLOT_Z[1],
                      mat=mat_adafruit_blk, col=col_hw, bevel=0.4 * MM)
    apply_boolean(gps_pcb, add_box("Union_GPS_Components", GPS_SLOT_X[1] - 0.05 * MM, GPS_SLOT_X[1] + 2.20 * MM, GPS_SLOT_Y[0] + 2.0 * MM, GPS_SLOT_Y[1] - 2.0 * MM,
                                   GPS_SLOT_Z[0] + 1.5 * MM, GPS_SLOT_Z[1] - 1.5 * MM, mat=mat_steel), 'UNION')
    clean_manifold_mesh(gps_pcb)
    z_ceil = BASE_H - DECK_ROOF_T
    add_box("HW_15b_GPS_CeramicPatchAntenna", GPS_X - GPS_PATCH_W * 0.5, GPS_X + GPS_PATCH_W * 0.5, GPS_Y - GPS_PATCH_W * 0.5, GPS_Y + GPS_PATCH_W * 0.5,
            z_ceil + GPS_PATCH_RECESS - GPS_PATCH_T, z_ceil + GPS_PATCH_RECESS - 0.04 * MM, mat=mat_gps_ceramic, col=col_hw, bevel=0.6 * MM, bevel_xy_only=True)

    # --- UPPER FLIP LID INTERNAL HARDWARE, SCREWS & RIBBONS ---
    # Main display: Waveshare 3.5inch DSI LCD (E) vendor mesh (not shipped, see fetch_vendor_cad.py). The axis map
    # has det +1 (the real 15-pin DSI ZIF and the 3.4 mm-inset holes are on +X). Placeholder: same 77.27 x 65.83 x 12.90 envelope.
    ws_cad = import_and_place_cad(
        "waveshare_3.5_dsi_lcd_e.glb",
        "HW_10_MainDisplay_Waveshare35",
        target_center_xy_zmin=(WS_X, WS_Y, WS_FRONT_Z),
        axis_map=('z', 'x', 'y'), preserve_gltf_transform=True, col=col_hw,   # upright module (det +1): 15-pin DSI ZIF on -X
        placeholder_bbox_mm=(-38.635, 38.635, -63.413, 2.413, 38.250, 51.150), vendor=True
    )

    sharp_pcb = add_box(
        "HW_11_MemoryDisplay_Sharp4694_PCB",
        SHARP_X - SHARP_PCB_W * 0.5, SHARP_X + SHARP_PCB_W * 0.5,
        SHARP_Y - SHARP_PCB_D * 0.5, SHARP_Y + SHARP_PCB_D * 0.5,
        sharp_boss_top_z + 0.04 * MM, sharp_boss_top_z + 1.64 * MM,
        mat=mat_adafruit_blk, col=col_hw, bevel=0.4 * MM, bevel_xy_only=True
    )
    for sx in (-1, 1):
        for sy in (-1, 1):
            apply_boolean(sharp_pcb, add_cyl(f"Cut_SharpHole_{sx}_{sy}", SHARP_X + sx * (SHARP_HOLE_W * 0.5), SHARP_Y + sy * (SHARP_HOLE_D * 0.5), sharp_boss_top_z - 0.5 * MM, sharp_boss_top_z + 2.2 * MM, 1.40 * MM, vertices=20), 'DIFFERENCE')
    clean_manifold_mesh(sharp_pcb)

    # Top-Crest Flip-Lid Circular `Ø14.0 mm` `INMP441` I2S MEMS Microphone + Breathable Acoustic Mesh (`LID_MIC_X = +34.80, LID_MIC_Y = -53.60 mm`!)
    # Round `Ø14.0 x 1.60 mm` PCB (`Z = 50.28..51.88 mm` inside `Ø14.44 mm` alignment cup below `51.90 mm` seal island) + rear `3.76 x 2.95 x 1.00 mm` MEMS shield can (`Z = 49.30..50.32 mm` inside `5p` window)!
    mems_pcb = add_cyl(
        "HW_13_Mic_INMP441",
        LID_MIC_X, LID_MIC_Y,
        50.28 * MM + DZ_TUB, 51.88 * MM + DZ_TUB,
        7.00 * MM,
        mat=mat_adafruit_blk, col=col_hw, vertices=48
    )
    mems_can = add_box(
        "Union_INMP441_ShieldCan",
        LID_MIC_X - 1.88 * MM, LID_MIC_X + 1.88 * MM,
        LID_MIC_Y - 1.48 * MM, LID_MIC_Y + 1.48 * MM,
        49.30 * MM + DZ_TUB, 50.32 * MM + DZ_TUB,
        mat=mat_steel, bevel=0.25 * MM, bevel_xy_only=True
    )
    apply_boolean(mems_pcb, mems_can, 'UNION')
    apply_boolean(mems_pcb, add_cyl("Cut_INMP441_AcousticPort", LID_MIC_X, LID_MIC_Y, 49.00 * MM + DZ_TUB, 52.10 * MM + DZ_TUB, 0.50 * MM, vertices=20), 'DIFFERENCE')
    for pad_deg in (-28.0, 0.0, +28.0, 152.0, 180.0, 208.0):
        pad_rad = math.radians(pad_deg)
        apply_boolean(
            mems_pcb,
            add_cyl(
                f"Cut_INMP441_Pin_{int(pad_deg)}",
                LID_MIC_X + 5.65 * MM * math.cos(pad_rad),
                LID_MIC_Y + 5.65 * MM * math.sin(pad_rad),
                50.00 * MM + DZ_TUB, 52.10 * MM + DZ_TUB, 0.46 * MM, vertices=16
            ),
            'DIFFERENCE'
        )
    clean_manifold_mesh(mems_pcb)
    mems_mesh = add_cyl("HW_13b_Mic_AcousticMesh", LID_MIC_X, LID_MIC_Y, 51.92 * MM + DZ_TUB, 52.02 * MM + DZ_TUB, 2.75 * MM, mat=mat_acoustic_mesh, col=col_hw, vertices=28)

    # Pi Camera Module 3 (`pi_cam3_mech.pdf` 180-deg South-Ribbon rotation: `CAM_TOP_NOZIF_Y = -64.262 mm` .. `CAM_RIBBON_SOUTH_Y = -40.400 mm`, Z = 49.73..50.85, ZIF 46.98..49.71 -> clears Waveshare 46.25!)
    cam_pcb = add_box("HW_12_Cam3_PCB", CAM_X - CAM_W * 0.5, CAM_X + CAM_W * 0.5, CAM_TOP_NOZIF_Y, CAM_RIBBON_SOUTH_Y, cam_pcb_top_z - 1.12 * MM, cam_pcb_top_z, mat=mat_pi_pcb, col=col_hw, bevel=0.3 * MM, bevel_xy_only=True)
    for ix, cmx in enumerate(CAM_M2_X):
        for iy, cmy in enumerate(CAM_M2_Y):
            apply_boolean(cam_pcb, add_cyl(f"Cut_CamHole_{ix}_{iy}", cmx, cmy, cam_pcb_top_z - 1.5 * MM, cam_pcb_top_z + 0.5 * MM, 1.15 * MM, vertices=18), 'DIFFERENCE')
    clean_manifold_mesh(cam_pcb)
    cam_zif = add_box("HW_12b_Cam3_ZIF", CAM_X - 9.8 * MM, CAM_X + 9.8 * MM, CAM_RIBBON_SOUTH_Y - 5.71 * MM, CAM_RIBBON_SOUTH_Y - 0.1 * MM, cam_pcb_top_z - 1.12 * MM - 2.75 * MM, cam_pcb_top_z - 1.14 * MM, mat=mat_proto_pcb, col=col_hw)
    cam_vcm = add_box("HW_12c_Cam3_VCM", CAM_X - 5.4 * MM, CAM_X + 5.4 * MM, CAM_Y - 5.4 * MM, CAM_Y + 5.4 * MM, cam_pcb_top_z + 0.02 * MM, cam_pcb_top_z + 3.88 * MM, mat=mat_adafruit_blk, col=col_hw)
    cam_flex = add_box("HW_12f_Cam3_SensorFlexTail", CAM_X - 4.45 * MM, CAM_X + 4.45 * MM, CAM_Y - CAM_VCM_HALF - 3.30 * MM, CAM_Y - CAM_VCM_HALF - 0.02 * MM, cam_pcb_top_z + 0.01 * MM, cam_pcb_top_z + CAM_FLEX_T, mat=mat_adafruit_blk, col=col_hw)
    cam_lens = add_cyl("HW_12d_Cam3_LensGlass", CAM_X, CAM_Y, cam_pcb_top_z + 3.90 * MM, cam_pcb_top_z + 6.98 * MM, 2.88 * MM, mat=mat_lens_glass, col=col_hw, vertices=44)
    cam_pupil = add_cyl("HW_12e_Cam3_Pupil", CAM_X, CAM_Y, cam_pcb_top_z + 6.99 * MM, cam_pcb_top_z + 7.10 * MM, 1.65 * MM, mat=mat_lcd_glass, col=col_hw, vertices=32)

    # Upper Flip-Lid `MTCELL 12-Pin 0.5mm-to-DIP 2.54mm Converter Board` (shifted +0.65 mm in Z to Z = 44.85..46.45 mm so 12-pin FFC clears thickened Bezel + Sharp PCB!)
    lcx, lcy = CR.LID_CONV_CX * MM, CR.LID_CONV_CY * MM
    conv_lid = add_box(
        "Ref_FFC_Conv_Lid",
        lcx - 13.00 * MM, lcx + 13.00 * MM, lcy - 12.00 * MM, lcy + 12.00 * MM,
        44.85 * MM + DZ_TUB, 46.45 * MM + DZ_TUB, mat=mat_amp_blue, col=col_hw, bevel=0.4 * MM, bevel_xy_only=True
    )
    apply_boolean(
        conv_lid,
        add_box("Union_LidConv_ZIF12", lcx - 6.50 * MM, lcx + 6.50 * MM, lcy + 6.50 * MM, lcy + 12.00 * MM, 42.95 * MM + DZ_TUB, 44.87 * MM + DZ_TUB, mat=mat_proto_pcb),
        'UNION'
    )
    clean_manifold_mesh(conv_lid)

    # Adafruit #4694 Sharp 9-pin header solder joints on the back of memory display (south edge, Y = 57.2): wires solder flush (Z <= 40.94)
    sharp_hdr = add_box("HW_11b_Sharp_9pin_SolderRow", -11.43 * MM, +11.43 * MM, CR.SHARP_HEADER_Y * MM - 1.27 * MM, CR.SHARP_HEADER_Y * MM + 1.27 * MM,
                        sharp_boss_top_z + 1.64 * MM, sharp_boss_top_z + 2.50 * MM, mat=mat_proto_pcb, col=col_hw)

    # TRUE 3D RIBBONS (exact centerline lengths, real 45-deg origami creases, S-pleat slack bays, pose-dependent hinge loop)
    mat_ffc_white = make_pbr("FFC_12Pin_WhitePET", (0.86, 0.86, 0.82), roughness=0.36)
    cable_solutions = {k: CR.solve_ribbon(k) for k in ("DSI", "CSI", "FFC")}
    ribbon_mats = {"DSI": mat_fpc, "CSI": mat_fpc_dark, "FFC": mat_ffc_white}
    ribbon_names = {
        "DSI": ("HW_14a_LidRibbon_WS_DSI_300mm", "HW_8f_BaseDrop_WS_DSI_300mm", "HW_8c_RibbonCoil_WS_DSI_Loop"),
        "CSI": ("HW_14b_LidRibbon_Cam_CSI_300mm", "HW_8g_BaseDrop_Cam_CSI_300mm", "HW_8d_RibbonCoil_Cam_CSI_Loop"),
        "FFC": ("HW_14f_LidRibbon_FFC12_250mm", "HW_8m_BaseDrop_FFC12_250mm", "HW_8k_RibbonCoil_FFC12_Loop"),
    }
    lid_ribbon_objs = []
    for rk, sol in cable_solutions.items():
        th = sol["spec"]["thick"]
        lo = add_ribbon_mesh(ribbon_names[rk][0], sol["lid"].runs, sol["lid"].crease_k, th, ribbon_mats[rk], col_hw)
        add_ribbon_mesh(ribbon_names[rk][1], sol["base"].runs, sol["base"].crease_k, th, ribbon_mats[rk], col_hw)
        lid_ribbon_objs.append(lo)

    # DISCRETE WIRE HARNESSES (exact 3D paths -> cut lengths in cable_lengths.json)
    wires_def = CR.wire_paths()
    mat_mic_harness = make_pbr("Silicone_Mic_I2S_6wire", (0.52, 0.22, 0.82), roughness=0.40)
    lid_wire_objs = []
    for nm, pts in wires_def["MIC"]["paths"].items():
        lid_wire_objs.append(add_wire_tube("HW_14m_LidWire_INMP441_6wire", [(x * MM, y * MM, z * MM) for (x, y, z) in pts], 1.25 * MM, mat_mic_harness, col_hw, densify=True))
    sharp_cols = [mat_wire_red, mat_wire_blk, mat_wire_yel, mat_wire_grn, mat_spi_harness]
    for nm, pts in wires_def["SHARP"]["paths"].items():
        for wi in range(5):
            d = (wi - 2) * 0.95
            xp = -5.08 + 2.54 * wi
            wpts = [
                (xp, pts[0][1], pts[0][2]), (xp + 1.6, pts[0][1] + d, pts[0][2]),
                (pts[1][0] + d, pts[1][1] + d, pts[1][2]), (pts[2][0] + d, pts[2][1], pts[2][2]),
                (pts[3][0] + d, pts[3][1], pts[3][2]),
            ]
            lid_wire_objs.append(add_wire_tube(f"HW_14n_LidWire_Sharp_{wi}", [(x * MM, y * MM, z * MM) for (x, y, z) in wpts], 0.42 * MM, sharp_cols[wi], col_hw, densify=True))
    gpio_cols = [mat_wire_red, mat_wire_blk, mat_wire_yel, mat_wire_grn, mat_spi_harness, mat_wire_pur, mat_wire_org, mat_usb_blk]
    for wi, (nm, pts) in enumerate(wires_def["BASE_GPIO"]["paths"].items()):
        d = (wi - 3.5) * 0.95
        wpts = [(pts[0][0], pts[0][1] + d, pts[0][2]), (pts[1][0], pts[1][1] + d, pts[1][2]), (pts[2][0] + d * 0.3, pts[2][1] + d, pts[2][2]), pts[3], pts[4]]
        add_wire_tube(f"HW_Wire_BaseConv_To_GPIO_{wi}", [(x * MM, y * MM, z * MM) for (x, y, z) in wpts], 0.45 * MM, gpio_cols[wi], col_hw, densify=True)

    # --- PLACE ALL MODELED FASTENERS (100% M2.5 + M2 ZERO-INSERT CRUSH-RIB BOSSES!) ---
    fastener_lid_objs = []
    # Group D3: 4x Base Closure M2.5x6mm Screws (Deepened Counterbores!)
    for pname, px, py in BASE_M3_COORDS:
        add_fastener_visual(f"BaseCorner_M25_{pname}", px, py, 16.50 * MM + DZ_TUB, 18.85 * MM + DZ_TUB, 2.15 * MM, mat_dark_screw, col_hw, driver_dir_z=+1, stage="D3_Base_Closure", spec_label="M2.5x6mm Screw -> Crush-Rib Boss")
    # Group C2: 4x Pi 5 M2.5x5mm Screws + 2x Pololu M2x5mm Screws + 1x Slide-Switch Clamp M2.5x5mm Screw (Open Tub -Z)
    for ix, dx in enumerate((3.50 * MM, 61.50 * MM)):
        for iy, dy in enumerate((3.50 * MM, 52.50 * MM)):
            add_fastener_visual(f"Pi5_M25_{ix}_{iy}", pi_x0 + dx, pi_y0 + dy, PI_PCB_Z1 + 0.02 * MM, PI_PCB_Z1 + 1.41 * MM, 2.15 * MM, mat_steel, col_hw, driver_dir_z=-1, stage="C2_Tub_Bench", spec_label="M2.5x5mm -> Crush-Rib Boss")
    for hi, (pdx, pdy) in enumerate(((2.20 * MM, 2.20 * MM), (13.10 * MM, 38.50 * MM))):   # official top view (BL/TR diagonal)
        add_fastener_visual(f"Pololu_M2_{hi}", pol_x0 + pdx, pol_y0 + pdy, pol_z0 + 1.85 * MM, pol_z0 + 3.05 * MM, 1.70 * MM, mat_steel, col_hw, driver_dir_z=-1, stage="C2_Tub_Bench", spec_label="M2x5mm -> Crush-Rib Boss")
    add_fastener_visual("SwClamp_M25", -43.50 * MM, -10.80 * MM, 11.23 * MM, 12.50 * MM, 1.90 * MM, mat_steel, col_hw, driver_dir_z=-1, stage="C2_Tub_Bench", spec_label="M2.5x5mm -> Slide-Switch Clamp Boss")
    # Group C1: 2x Base Hinge Knuckles M2.5x5mm Screws (`L = -39.50 mm`, `R = +37.50 mm` -> matches 42-deg teardrop counterbore, 2.55mm clamp web & 1.22mm rear Tub saddle wall!)
    for htag, hx_b in (("L", -39.50 * MM), ("R", +38.10 * MM)):
        r_bh = 1.85 * MM if htag == "L" else 1.55 * MM
        add_fastener_visual(f"BaseHinge_M25_{htag}", hx_b, +66.2 * MM, TUB_H + HINGE_TOP_SCREW_SEAT_DZ + 0.03 * MM, TUB_H + HINGE_TOP_SCREW_SEAT_DZ + 1.36 * MM, r_bh, mat_dark_screw, col_hw,
                            driver_dir_z=-1, stage="C1_Tub_Hinge", spec_label="M2.5x6mm (or M2.5x8mm) -> through the 4.5 mm holder tenon into the saddle crush-rib boss (current)")

    # Group B1: Control Deck Underside Fasteners (Installed upside-down on bench; `driver_dir_z = +1` in world = straight down on bench!)
    for ix, x_loc in enumerate((2.54 * MM, 35.56 * MM)):
        for iy, y_loc in enumerate((2.54 * MM, 30.48 * MM)):
            add_fastener_visual(f"Chg4755_M25_{ix}_{iy}", CHG_SHIFT_X + y_loc, CHG_SHIFT_Y + x_loc, 24.90 * MM + DZ_CHG, 25.80 * MM + DZ_CHG, 1.85 * MM, mat_steel, col_hw, driver_dir_z=+1, stage="B1_Deck_Bench", spec_label="M2.5x4mm -> Crush-Rib Boss")
    for bi, (bpx, bpy_c) in enumerate(dpad_boss_coords):
        add_fastener_visual(f"DPadSub_M25_{bi}", bpx, bpy_c, 22.50 * MM + DZ_TUB, 23.82 * MM + DZ_TUB, 2.05 * MM, mat_steel, col_hw, driver_dir_z=+1, stage="B1_Deck_Bench", spec_label="M2.5x5mm -> Crush-Rib Boss")
    for bi, (apx, apy) in enumerate(ACT_BOSS_COORDS):   # 4 corner screws
        add_fastener_visual(f"ActSub_M25_{bi}", apx, apy, 19.85 * MM + DZ_TUB, 21.22 * MM + DZ_TUB, 2.05 * MM, mat_steel, col_hw, driver_dir_z=+1, stage="B1_Deck_Bench", spec_label="M2.5x5mm -> Crush-Rib Boss")
    for ptag_f, pfx, pfy in (("W", -45.50 * MM, +30.50 * MM), ("N", -35.00 * MM, +38.30 * MM)):
        add_fastener_visual(f"PillSub_M25_{ptag_f}", pfx, pfy, 22.67 * MM + DZ_TUB, 24.06 * MM + DZ_TUB, 1.95 * MM, mat_steel, col_hw, driver_dir_z=+1, stage="B1_Deck_Bench", spec_label="M2.5x5mm -> Crush-Rib Boss")
    for s_idx, (s3x, s3y) in enumerate(SPK3885_M2_COORDS):
        add_fastener_visual(f"Spk3885_M2_{s_idx}", s3x, s3y, 22.30 * MM + DZ_TUB, 23.56 * MM + DZ_TUB, 1.70 * MM, mat_steel, col_hw, driver_dir_z=+1, stage="B1_Deck_Bench", spec_label="M2x5mm -> #3885 Speaker Boss")

    # Group A1/A2 & D1/D1b/D2: Upper Flip-Screen Bench Assembly Fasteners (Parented to `lid_pivot`!)
    for sx in (-1, 1):
        for sy in (-1, 1):
            sc, _ = add_fastener_visual(f"Sharp_M25_{sx}_{sy}", SHARP_X + sx * (SHARP_HOLE_W * 0.5), SHARP_Y + sy * (SHARP_HOLE_D * 0.5), sharp_boss_top_z + 1.68 * MM, sharp_boss_top_z + 3.05 * MM, 2.15 * MM, mat_steel, col_hw, driver_dir_z=-1, stage="A1_Bezel_Bench", spec_label="M2.5x4mm -> Crush-Rib Boss (2.55 mm blind bore: a 5 mm screw bottoms out)", parent_lid=True)
            fastener_lid_objs.append(sc)
    for ix, cmx in enumerate(CAM_M2_X):
        for iy, cmy in enumerate(CAM_M2_Y):
            sc, _ = add_fastener_visual(f"Cam3_M2_{ix}_{iy}", cmx, cmy, cam_pcb_top_z - 2.42 * MM, cam_pcb_top_z - 1.15 * MM, 1.70 * MM, mat_steel, col_hw, driver_dir_z=+1, stage="A2_Lid_Bench", spec_label="M2x3mm -> blind Crush-Rib Boss", parent_lid=True)
            fastener_lid_objs.append(sc)
    for sy in (-1, 1):
        sc, _ = add_fastener_visual(f"Mic_M25_{sy}", LID_MIC_X, LID_MIC_Y + sy * INMP441_BOSS_DY, 47.15 * MM + DZ_TUB, 48.16 * MM + DZ_TUB, 1.85 * MM, mat_steel, col_hw, driver_dir_z=+1, stage="A2_Lid_Bench", spec_label="M2.5x4mm -> Top-Crest INMP441 Mic Boss (open-East 5p)", parent_lid=True)
        fastener_lid_objs.append(sc)
    for htag, hx_m in (("L", -28.80 * MM), ("R", +26.20 * MM)):
        sc, _ = add_fastener_visual(f"LidHinge_M25_{htag}", hx_m, +62.10 * MM, lz_split + 0.55 * MM, lz_split + 1.78 * MM, 1.58 * MM, mat_dark_screw, col_hw, driver_dir_z=+1, stage="A2_Lid_Bench", spec_label="M2.5x6mm -> Crush-Rib Boss", parent_lid=True)
        fastener_lid_objs.append(sc)
    for lname, lx, ly in LID_M3_COORDS:
        sc, _ = add_fastener_visual(f"LidCorner_M25_{lname}", lx, ly, LID_Z0 + 0.08 * MM, LID_Z0 + 0.82 * MM, 2.10 * MM, mat_dark_screw, col_hw, driver_dir_z=+1, stage="D1_Lid_Bezel_Closure", spec_label="M2.5x6mm Screw -> Crush-Rib Boss", parent_lid=True)
        fastener_lid_objs.append(sc)
    # Group D1b: 2x M2x5mm pan screws driven UP through the `7c` covered skirt foot into the deep 7b spine
    # (`driver_dir_z = +1` -> tool approaches from lid -Z, i.e. straight down from above when the lid lies flat-open at 180 deg).
    for ctag, cx_m in (("L", CR.SCREW7C_X[0] * MM), ("R", CR.SCREW7C_X[1] * MM)):
        sc, _ = add_fastener_visual(f"HingeCap_M2_{ctag}", cx_m, CR.SCREW7C_Y * MM, CR.Z7C_LAND * MM - 2.45 * MM, CR.Z7C_LAND * MM - 1.17 * MM, 1.85 * MM, mat_dark_screw, col_hw, driver_dir_z=+1, stage="D1b_Hinge_Ribbon_Cap", spec_label="M2x5mm pan -> 7b spine pilot (driven up, lid flat-open)", parent_lid=True)
        fastener_lid_objs.append(sc)
    for ix, wx in enumerate(WS_M25_X):
        for iy, wy in enumerate(WS_M25_Y):
            if (ix, iy) == WS_SKIP_HOLE:
                continue
            sc, _ = add_fastener_visual(f"WSRear_M25_{ix}_{iy}", wx, wy, LID_Z1 - 1.45 * MM, LID_Z1 - 0.25 * MM, 1.85 * MM, mat_dark_screw, col_hw, driver_dir_z=-1, stage="A2b_Waveshare_Rear_Lock", spec_label="Waveshare Box M2.5x5mm -> SMTSO-M2.5", parent_lid=True)
            fastener_lid_objs.append(sc)

    # --- Active Display UI Graphics on main display & memory display (Recessed Safely Behind Bezel!) ---
    ui_lid_objs = []
    main_display_glass = add_box("UI_MainDisplay_Glass", WS_X - WS_VA_W * 0.5 + 0.4 * MM, WS_X + WS_VA_W * 0.5 - 0.4 * MM, WS_VA_CY - WS_VA_D * 0.5 + 0.4 * MM, WS_VA_CY + WS_VA_D * 0.5 - 0.4 * MM, WS_FRONT_Z - 0.22 * MM, WS_FRONT_Z - 0.04 * MM, mat=mat_lcd_glass, col=col_ui, bevel=1.8 * MM, bevel_xy_only=True)
    ui_lid_objs.append(main_display_glass)
    for sx in (-1, 1):
        for sy in (-1, 1):
            bx, by = WS_X + sx * 16.0 * MM, WS_VA_CY + sy * 11.5 * MM
            ui_lid_objs.append(add_box(f"UI_RetH_{sx}_{sy}", bx - sx * 2.5 * MM - 2.6 * MM, bx - sx * 2.5 * MM + 2.6 * MM, by - 0.42 * MM, by + 0.42 * MM, WS_FRONT_Z - 0.34 * MM, WS_FRONT_Z - 0.24 * MM, mat=mat_hud_emerald, col=col_ui))
            ui_lid_objs.append(add_box(f"UI_RetV_{sx}_{sy}", bx - 0.42 * MM, bx + 0.42 * MM, by - sy * 2.5 * MM - 2.6 * MM, by - sy * 2.5 * MM + 2.6 * MM, WS_FRONT_Z - 0.34 * MM, WS_FRONT_Z - 0.24 * MM, mat=mat_hud_emerald, col=col_ui))
    ui_lid_objs.append(add_box("UI_MainDisplay_TopPill", WS_X - 31.0 * MM, WS_X - 10.0 * MM, WS_VA_CY - 22.8 * MM, WS_VA_CY - 20.6 * MM, WS_FRONT_Z - 0.34 * MM, WS_FRONT_Z - 0.24 * MM, mat=mat_hud_cyan, col=col_ui))
    for i in range(18):
        bx = WS_X - 25.5 * MM + i * 3.0 * MM
        bh = (1.5 + 2.8 * abs(math.sin(i * 0.52))) * MM
        ui_lid_objs.append(add_box(f"UI_MainDisplay_Spec_{i}", bx - 0.72 * MM, bx + 0.72 * MM, WS_VA_CY + 19.5 * MM - bh * 0.5, WS_VA_CY + 19.5 * MM + bh * 0.5, WS_FRONT_Z - 0.34 * MM, WS_FRONT_Z - 0.24 * MM, mat=mat_hud_emerald if i < 13 else mat_hud_amber, col=col_ui))

    memory_display_glass = add_box("UI_MemoryDisplay_SilverLCD", SHARP_X - SHARP_VIEW_W * 0.5 + 0.1 * MM, SHARP_X + SHARP_VIEW_W * 0.5 - 0.1 * MM, SHARP_VA_CY - SHARP_VIEW_D * 0.5 + 0.1 * MM, SHARP_VA_CY + SHARP_VIEW_D * 0.5 - 0.1 * MM, LID_Z0 + 2.52 * MM, sharp_boss_top_z - 0.02 * MM, mat=mat_sharp_paper, col=col_ui)
    ui_lid_objs.append(memory_display_glass)
    ui_lid_objs.append(add_box("UI_MemoryDisplay_Header", SHARP_X - 26.5 * MM, SHARP_X + 26.5 * MM, SHARP_VA_CY - 14.8 * MM, SHARP_VA_CY - 11.8 * MM, LID_Z0 + 2.40 * MM, LID_Z0 + 2.50 * MM, mat=mat_sharp_ink, col=col_ui))
    for li in range(5):
        ly = SHARP_VA_CY - 6.8 * MM + li * 4.6 * MM
        span_r = (24.0 if li % 2 == 0 else 15.5) * MM
        ui_lid_objs.append(add_box(f"UI_MemoryDisplay_Line_{li}", SHARP_X - 26.5 * MM, SHARP_X + span_r, ly - 0.72 * MM, ly + 0.72 * MM, LID_Z0 + 2.40 * MM, LID_Z0 + 2.50 * MM, mat=mat_sharp_ink, col=col_ui))

    # Parent all Upper Lid components (including `8b_PLA_Bumper_Pedestals_x4`, `8_Silicone_Bumpers_x4`, Top-Crest INMP441 Mic + `5p`, `Ref_FFC_Conv_Lid`, Split Hinge Cap `7c` & lid screws!) to `lid_pivot`
    # 0_Camera_Fit_Coupon (patch of the real lid around the camera + the ring), parked far from the device
    coupon_cam = build_camera_fit_coupon(top_lid, LID_Z1 - 4.05 * MM, mat=mats["lid_back"], col=col_shell, place_xy=CAM_COUPON_XY)
    coupon_cam.hide_render = True
    lid_children = [
        top_lid, bezel, hinge_lid_obj, hinge_cap_obj, cam_ring, rear_indicator, pla_pedestals_obj, bumpers_obj, ret_5p,
        ws_cad, sharp_pcb, mems_pcb, mems_mesh, cam_pcb, cam_zif, cam_vcm, cam_flex, cam_lens, cam_pupil, conv_lid,
        sharp_hdr, *lid_ribbon_objs, *lid_wire_objs, *hinge_hw_lid,
        *fastener_lid_objs, *ui_lid_objs,
    ]
    for ch in lid_children:
        ch.parent = lid_pivot
        ch.matrix_parent_inverse = lid_pivot.matrix_world.inverted()

    # =========================================================================
    # STUDIO BACKDROP, THREE-POINT SOFTBOX RIG & TRACKED CAMERA
    # =========================================================================
    bpy.ops.mesh.primitive_plane_add(size=24.0, location=(0.0, 0.0, -0.0002))
    floor = bpy.context.active_object
    floor.name = "Studio_Backdrop_Floor"
    mat_floor = make_pbr("Mat_StudioFloor", (0.024, 0.023, 0.022), roughness=0.62, spec_ior=0.18)
    floor.data.materials.append(mat_floor)
    move_to_collection(floor, col_studio)

    lights_spec = [
        ("Key_Softbox",     (0.48, -0.54, 0.52), (52, 12, 34),   8.2, 0.58, (1.0, 0.97, 0.94)),
        ("Fill_Softbox",    (-0.52, -0.38, 0.44), (42, -20, -48), 3.4, 0.78, (0.92, 0.96, 1.0)),
        ("Rim_Backlight",   (0.05, 0.60, 0.50),  (-46, 0, 180),  6.0, 0.50, (1.0, 0.96, 0.90)),
        ("Overhead_Fill",   (0.0, 0.10, 0.70),   (-10, 0, 0),    3.6, 0.74, (1.0, 0.99, 0.98)),
    ]
    for lname, loc, rot_deg, energy, sz, col_rgb in lights_spec:
        ldata = bpy.data.lights.new(name=lname, type='AREA')
        ldata.energy = energy
        ldata.size = sz
        ldata.color = col_rgb
        lobj = bpy.data.objects.new(lname, ldata)
        lobj.location = loc
        lobj.rotation_euler = tuple(math.radians(a) for a in rot_deg)
        col_studio.objects.link(lobj)

    under_ldata = bpy.data.lights.new(name="Under_Softbox", type='AREA')
    under_ldata.energy = 7.2
    under_ldata.size = 0.64
    under_ldata.color = (1.0, 0.98, 0.95)
    under_lobj = bpy.data.objects.new("Under_Softbox", under_ldata)
    under_lobj.location = (0.28, -0.34, -0.44)
    under_lobj.rotation_euler = tuple(math.radians(a) for a in (128, 10, 36))
    under_lobj.hide_render = True
    col_studio.objects.link(under_lobj)

    bpy.ops.object.empty_add(type='PLAIN_AXES', location=(0.0, 0.015, 0.055))
    cam_target = bpy.context.active_object
    cam_target.name = "Camera_Aim_Target"
    move_to_collection(cam_target, col_studio)

    cam_data = bpy.data.cameras.new(name="Studio_Camera")
    cam_data.lens = 58.0
    cam_obj = bpy.data.objects.new("Studio_Camera", cam_data)
    cam_obj.location = (0.34, -0.46, 0.36)
    col_studio.objects.link(cam_obj)
    scene.camera = cam_obj

    track = cam_obj.constraints.new(type='TRACK_TO')
    track.target = cam_target
    track.track_axis = 'TRACK_NEGATIVE_Z'
    track.up_axis = 'UP_Y'

    ctx_out = {
        "scene": scene,
        "lid_pivot": lid_pivot,
        "cam_obj": cam_obj,
        "cam_target": cam_target,
        "floor": floor,
        "under_light": under_lobj,
        "mats": mats,
        "screw_schedule": screw_schedule,
        "shell_parts": {
            "0_Button_73mm_Fit_Coupon": coupon_73,
            "0_Snap_Fit_Coupon": coupon_snap,
            "1_Bottom_Tub_Shell": tub,
            "2_Upper_Control_Deck": deck,
            "3_Top_Lid_Back_Shell": top_lid,
            "4_Top_Lid_Front_Bezel": bezel,
            "5a_Captive_Cross_DPad": dpad_cap,
            "5b_Action_South_Cap": cap_south,
            "5c_Action_East_Cap": cap_east,
            "5d_Rear_Pill_Diffuser": rear_indicator,
            "5e_UpperLeft_Pill_Cap": pill_cap,
            "5f_Action_North_Cap": cap_north,
            "5g_Action_West_Cap": cap_west,
            "5h_DPad_MiniSwitch_Cradle": cradle_5h,
            "5i_Real_4Button_Cradle": cradle_5i,
            "5j_DPad_12mmSwitch_Cradle": cradle_5j,
            "5k_NeoPixel_Jewel_Diffuser": jewel_bezel,
            "5l_NeoPixel_Blank_Coin": blank_5l,
            "5m_Slide_Switch_Clamp": clamp_5m,
            "5n_Pill_LED_Shroud": ret_5n,
            "5p_INMP441_Mic_Retainer": ret_5p,
            "5q_4Button_MiniSwitch_Cradle": cradle_5q,
            "5s_Button_Height_Shims": shims_5s,
            "6_Rear_Camera_Bezel_Ring": cam_ring,
            "7a_Hinge_BaseKnuckles": hinge_base_obj,
            "7b_Hinge_LidBarrel": hinge_lid_obj,
            "7c_Hinge_RibbonCap": hinge_cap_obj,
            "0_Hinge_Fit_Coupon": coupon_hinge,
            "0_Camera_Fit_Coupon": coupon_cam,
            "8_Silicone_Bumpers_x4": bumpers_obj,
            "8b_PLA_Bumper_Pedestals_x4": pla_pedestals_obj,
        },
        "col_shell": col_shell,
        "col_hw": col_hw,
        "col_ui": col_ui,
        "cable_solutions": cable_solutions,
        "ribbon_mats": ribbon_mats,
        "ribbon_names": ribbon_names,
        # current: the 0-deg clock right holder variant is built by the same function as the assembled one
        "build_7a_right_0deg": lambda: build_base_knuckle_right("7a_Right_Knuckle_0deg_Notched", socket_deg=HINGE_POCKET_CLOCK_DEG + 0.0, zero_notch=True),
    }
    pose_hinge_ribbons(ctx_out, 0.0)
    return ctx_out


def pose_hinge_ribbons(ctx, open_deg):
    """Regenerates the 3 pose-dependent hinge service loops (world frame) for lid open angle `open_deg`
    (0 = closed, 115 = hero, 180 = flat). Call after setting `lid_pivot.rotation_euler.x = radians(-open_deg)`."""
    col_hw = ctx["col_hw"]
    for rk, sol in ctx["cable_solutions"].items():
        nm = ctx["ribbon_names"][rk][2]
        old = bpy.data.objects.get(nm)
        if old is not None:
            me = old.data
            bpy.data.objects.remove(old, do_unlink=True)
            if me is not None and me.users == 0:
                bpy.data.meshes.remove(me)
        pts, tans = CR.transition(rk, sol["lid"], sol["base"], float(open_deg), n=40)
        add_polyline_ribbon_mesh(nm, pts, tans, (1.0, 0.0, 0.0), sol["spec"]["width"], sol["spec"]["thick"], ctx["ribbon_mats"][rk], col_hw)
        if rk == "CSI":
            loop_csi = (pts, tans)
    # hinge-loop cloth sleeve (2 wraps of 19 mm black/espresso cloth harness tape around the 3 stacked ribbons, middle 84 %
    # of the service loop down to the base anchor): abrasion protection + it is what you see through the open front window of the barrel at 115 deg.
    for side_nm in ("HW_8n_RibbonCoil_ClothSleeve_Outer", "HW_8p_RibbonCoil_ClothSleeve_Inner"):
        old = bpy.data.objects.get(side_nm)
        if old is not None:
            me = old.data
            bpy.data.objects.remove(old, do_unlink=True)
            if me is not None and me.users == 0:
                bpy.data.meshes.remove(me)
    pts, tans = loop_csi
    i0, i1 = int(len(pts) * 0.05), len(pts) - 1
    for side_nm, d_off in (("HW_8n_RibbonCoil_ClothSleeve_Outer", +0.27), ("HW_8p_RibbonCoil_ClothSleeve_Inner", -0.80)):
        run = []
        for p, t in zip(pts[i0:i1 + 1], tans[i0:i1 + 1]):
            n = CR.v_norm(CR.v_cross((1.0, 0.0, 0.0), t))
            q = CR.v_add(p, CR.v_mul(n, d_off))
            q = (-1.00, q[1], q[2])                        # sleeve centred on the 2 lanes (X -17.3 .. +15.3)
            run.append((q, t, n, 32.60))
        add_ribbon_mesh(side_nm, [run], [], 0.12, ctx["mats"]["hinge"], col_hw)
    ctx["hinge_pose_deg"] = float(open_deg)
    bpy.context.view_layer.update()


# =============================================================================
# 5. COLORWAY MATERIAL SWITCHING & STANDALONE MESH DUPLICATION
# =============================================================================
def apply_colorway(ctx, cw_key):
    """Updates all enclosure materials in-place to one of the 4 studio colorways."""
    cw = COLORWAYS[cw_key]
    mats = ctx["mats"]
    for slot_key in ("tub", "deck", "lid_back", "bezel", "hinge", "dpad", "pill", "btn_south", "btn_east", "btn_north", "btn_west", "cam_ring"):
        rgb, rough, metal = cw[slot_key]
        bsdf = mats[slot_key].node_tree.nodes.get("Principled BSDF")
        bsdf.inputs["Base Color"].default_value = (*rgb, 1.0)
        bsdf.inputs["Roughness"].default_value = rough
        bsdf.inputs["Metallic"].default_value = metal
    ind_rgb, ind_em = cw["indicator"]
    ind_bsdf = mats["indicator"].node_tree.nodes.get("Principled BSDF")
    ind_bsdf.inputs["Base Color"].default_value = (*ind_rgb, 1.0)
    ind_bsdf.inputs["Emission Color"].default_value = (*ind_em, 1.0)


def duplicate_standalone(obj, suffix="_dup"):
    """Creates a standalone world-baked duplicate mesh (unparented, visible for STL export)."""
    deps = bpy.context.evaluated_depsgraph_get()
    eval_obj = obj.evaluated_get(deps)
    mesh = bpy.data.meshes.new_from_object(eval_obj)
    dup = bpy.data.objects.new(f"{obj.name}{suffix}", mesh)
    dup.matrix_world = obj.matrix_world.copy()
    bpy.context.scene.collection.objects.link(dup)
    dup.hide_viewport = False
    dup.hide_render = False
    bpy.ops.object.select_all(action='DESELECT')
    dup.select_set(True)
    bpy.context.view_layer.objects.active = dup
    bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)
    return dup


def split_mesh_x_half(src_obj, keep_positive_x, name):
    """Extracts either the X < 0 (Left) or X > 0 (Right) island cleanly via connected components."""
    dup = duplicate_standalone(src_obj, suffix=f"_{name}")
    bm = bmesh.new()
    bm.from_mesh(dup.data)
    bm.verts.ensure_lookup_table()
    visited = set()
    to_del = []
    for v in bm.verts:
        if v.index in visited:
            continue
        comp = []
        stack = [v]
        visited.add(v.index)
        while stack:
            cur = stack.pop()
            comp.append(cur)
            for e in cur.link_edges:
                nb = e.other_vert(cur)
                if nb.index not in visited:
                    visited.add(nb.index)
                    stack.append(nb)
        mean_x = sum(cv.co.x for cv in comp) / len(comp)
        if (mean_x < 0.0) if keep_positive_x else (mean_x > 0.0):
            to_del.extend(comp)
    if to_del:
        bmesh.ops.delete(bm, geom=to_del, context='VERTS')
    bm.normal_update()
    bm.to_mesh(dup.data)
    bm.free()
    clean_manifold_mesh(dup, collapse_deg_tris=True)
    dup.name = name
    return dup


def orient_on_bed(obj, rx_deg=0.0, ry_deg=0.0, rz_deg=0.0, target_xy=(0.0, 0.0)):
    """Rotates an object to its supportless print orientation and seats `min_z = 0.0` cleanly."""
    if rx_deg or ry_deg or rz_deg:
        obj.rotation_euler = (math.radians(rx_deg), math.radians(ry_deg), math.radians(rz_deg))
        bpy.ops.object.select_all(action='DESELECT')
        obj.select_set(True)
        bpy.context.view_layer.objects.active = obj
        bpy.ops.object.transform_apply(location=False, rotation=True, scale=False)
    xs = [v.co.x for v in obj.data.vertices]
    ys = [v.co.y for v in obj.data.vertices]
    zs = [v.co.z for v in obj.data.vertices]
    cx = 0.5 * (min(xs) + max(xs))
    cy = 0.5 * (min(ys) + max(ys))
    min_z = min(zs)
    obj.location = (target_xy[0] - cx, target_xy[1] - cy, -min_z)
    bpy.ops.object.select_all(action='DESELECT')
    obj.select_set(True)
    bpy.context.view_layer.objects.active = obj
    bpy.ops.object.transform_apply(location=True, rotation=False, scale=False)
    return obj


# =============================================================================
# 6. EXPORT: PRINT-ORIENTED STLs (+ optional assembled STLs, glTF, .blend), BUILD REPORT
# =============================================================================
# (scene object, output path relative to <out>/stl, print orientation (rx, ry, rz) in degrees)
# "PRINTFLAT" = the camera ring standing on its flat bottom face (the face that rests on the camera PCB side).
PRINT_EXPORTS = (
    ("1_Bottom_Tub_Shell",           "01_bottom_tub_shell.stl",                   (0.0, 0.0, 0.0)),
    ("2_Upper_Control_Deck",         "02_upper_control_deck.stl",                 (180.0, 0.0, 0.0)),
    ("3_Top_Lid_Back_Shell",         "03_lid_back_shell.stl",                     (180.0, 0.0, 0.0)),
    ("4_Top_Lid_Front_Bezel",        "04_lid_front_bezel.stl",                    (0.0, 0.0, 0.0)),
    ("5a_Captive_Cross_DPad",        "05a_dpad.stl",                              (0.0, 0.0, 0.0)),
    ("5d_Rear_Pill_Diffuser",        "05d_rear_led_diffuser.stl",                 (0.0, 0.0, 0.0)),
    ("5e_UpperLeft_Pill_Cap",        "05e_pill_button_cap.stl",                   (0.0, 0.0, 0.0)),
    ("5i_Real_4Button_Cradle",       "05i_action_switch_cradle.stl",                (0.0, 0.0, 0.0)),
    ("5j_DPad_12mmSwitch_Cradle",    "05j_dpad_switch_cradle.stl",                (0.0, 0.0, 0.0)),
    ("5k_NeoPixel_Jewel_Diffuser",   "05k_light_diffuser.stl",                    (180.0, 0.0, 0.0)),
    ("5m_Slide_Switch_Clamp",        "05m_slide_switch_clamp.stl",                (0.0, +90.0, 0.0)),
    ("5n_Pill_LED_Shroud",           "05n_pill_led_shroud.stl",                   (0.0, 0.0, 0.0)),
    ("5p_INMP441_Mic_Retainer",      "05p_mic_retainer.stl",                      (0.0, 0.0, 0.0)),
    ("5s_Button_Height_Shims",       "05s_button_shims.stl",                      (0.0, 0.0, 0.0)),
    ("6_Rear_Camera_Bezel_Ring",     "06_camera_ring.stl",                        "PRINTFLAT"),
    ("7c_Hinge_RibbonCap",    "07c_hinge_ribbon_cap.stl",                  (180.0, 0.0, 0.0)),   # skirt land-down
    ("8b_PLA_Bumper_Pedestals_x4",   "08b_bumper_pedestals_x4.stl",               (180.0, 0.0, 0.0)),
    ("0_Camera_Fit_Coupon",          "optional/00_camera_fit_coupon.stl",         (0.0, 0.0, 0.0)),
    ("0_Hinge_Fit_Coupon",           "optional/00_hinge_fit_coupon.stl",          (0.0, 0.0, 0.0)),
    ("0_Snap_Fit_Coupon",            "optional/00_snap_fit_coupon.stl",           (0.0, 0.0, 0.0)),
    ("0_Button_73mm_Fit_Coupon",     "optional/00_switch_fit_coupon.stl",         (0.0, 0.0, 0.0)),
    ("5b_Action_South_Cap",              "optional/05b_button_south_cap.stl",             (0.0, 0.0, 0.0)),
    ("5c_Action_East_Cap",              "optional/05c_button_east_cap.stl",             (0.0, 0.0, 0.0)),
    ("5f_Action_North_Cap",              "optional/05f_button_north_cap.stl",             (0.0, 0.0, 0.0)),
    ("5g_Action_West_Cap",              "optional/05g_button_west_cap.stl",             (0.0, 0.0, 0.0)),
    ("5h_DPad_MiniSwitch_Cradle",    "optional/05h_dpad_6mm_switch_cradle.stl",   (0.0, 0.0, 0.0)),
    ("5l_NeoPixel_Blank_Coin",       "optional/05l_light_blank.stl",              (0.0, 0.0, 0.0)),
    ("5q_4Button_MiniSwitch_Cradle", "optional/05q_action_6mm_switch_cradle.stl",   (0.0, 0.0, 0.0)),
    ("8_Silicone_Bumpers_x4",        "optional/08_tpu_bumpers_x4.stl",            (180.0, 0.0, 0.0)),
)

# Hinge parts are built standalone (fresh geometry, one file per clock variant) and printed on their end faces.
HINGE_EXPORTS = (
    ("07a_hinge_knuckle_left.stl",        lambda m: build_hinge_knuckle_left(m),                            (0.0, -90.0, 0.0)),
    ("07a_hinge_knuckle_right_0deg.stl",  lambda m: build_hinge_knuckle_right(0.0, m, add_zero_notch=True),  (0.0, +90.0, 0.0)),
    ("07a_hinge_knuckle_right_90deg.stl", lambda m: build_hinge_knuckle_right(90.0, m),                      (0.0, +90.0, 0.0)),
    ("07b_hinge_lid_barrel.stl",          lambda m: build_hinge_lid_barrel(m),                               (0.0, +90.0, 0.0)),
)

# Spare / test parts left out of the glTF and the renders
OFFBOARD_PARTS = (
    "0_Button_73mm_Fit_Coupon", "0_Snap_Fit_Coupon", "0_Hinge_Fit_Coupon", "0_Camera_Fit_Coupon",
    "5h_DPad_MiniSwitch_Cradle", "5l_NeoPixel_Blank_Coin", "5q_4Button_MiniSwitch_Cradle", "5s_Button_Height_Shims",
)


def export_single_stl(obj, path):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    bpy.ops.object.select_all(action='DESELECT')
    obj.select_set(True)
    bpy.context.view_layer.objects.active = obj
    bpy.ops.wm.stl_export(filepath=path, export_selected_objects=True, global_scale=1000.0)


def mesh_print_stats(obj):
    """Manifold / bbox / volume / bed-contact summary of a print-oriented object (mm units)."""
    bm = bmesh.new()
    bm.from_mesh(obj.data)
    non_man = sum(1 for e in bm.edges if not e.is_manifold)
    vol_mm3 = abs(bm.calc_volume()) * 1e9
    tris = sum(len(f.verts) - 2 for f in bm.faces)
    xs = [v.co.x * 1000.0 for v in bm.verts]
    ys = [v.co.y * 1000.0 for v in bm.verts]
    zs = [v.co.z * 1000.0 for v in bm.verts]
    bed_area_mm2 = sum(
        f.calc_area() * 1e6 for f in bm.faces
        if f.normal.z < -0.95 and all(abs(v.co.z) < 0.05 * MM for v in f.verts)
    )
    bm.free()
    return {
        "triangles": tris,
        "bbox_mm": [round(max(xs) - min(xs), 2), round(max(ys) - min(ys), 2), round(max(zs) - min(zs), 2)],
        "volume_mm3": round(vol_mm3, 1),
        "bed_area_mm2": round(bed_area_mm2, 1),
        "non_manifold_edges": non_man,
        "watertight": (non_man == 0),
    }


def export_print_stls(ctx, out_dir, assembled=False):
    """Writes every printed part, print-oriented and seated at Z = 0, to <out_dir>/stl (+ optional/)."""
    stl_dir = os.path.join(out_dir, "stl")
    lid_pivot = ctx["lid_pivot"]
    lid_pivot.rotation_euler = (0.0, 0.0, 0.0)
    bpy.context.view_layer.update()
    parts = {}

    for pname, rel, orient in PRINT_EXPORTS:
        obj = ctx["shell_parts"][pname]
        if assembled:
            dup_assy = duplicate_standalone(obj, suffix="_assy")
            export_single_stl(dup_assy, os.path.join(out_dir, "assembled", os.path.basename(rel)))
            bpy.data.objects.remove(dup_assy, do_unlink=True)
        dup = duplicate_standalone(obj, suffix="_print")
        if orient == "PRINTFLAT":
            # Same two steps as the reference export: rim-down (rx 180), then flipped once more onto the flat face.
            orient_on_bed(dup, rx_deg=180.0)
            orient_on_bed(dup, rx_deg=180.0)
            orient_desc = "flat bottom face on the bed"
        else:
            rx, ry, rz = orient
            orient_on_bed(dup, rx_deg=rx, ry_deg=ry, rz_deg=rz, target_xy=(0.0, 0.0))
            orient_desc = f"rx={rx:.0f}, ry={ry:.0f}, rz={rz:.0f} deg"
        export_single_stl(dup, os.path.join(stl_dir, rel))
        parts[rel] = dict(mesh_print_stats(dup), orientation=orient_desc, source_object=pname)
        bpy.data.objects.remove(dup, do_unlink=True)

    mat = ctx["mats"]["hinge"]
    for rel, builder, (rx, ry, rz) in HINGE_EXPORTS:
        obj = builder(mat)
        if assembled:
            export_single_stl(obj, os.path.join(out_dir, "assembled", os.path.basename(rel)))
        orient_on_bed(obj, rx_deg=rx, ry_deg=ry, rz_deg=rz)
        export_single_stl(obj, os.path.join(stl_dir, rel))
        parts[rel] = dict(mesh_print_stats(obj), orientation=f"rx={rx:.0f}, ry={ry:.0f}, rz={rz:.0f} deg", source_object=obj.name)
        bpy.data.objects.remove(obj, do_unlink=True)

    bad = [k for k, v in parts.items() if not v["watertight"]]
    print(f"[export] {len(parts)} STLs -> {stl_dir}" + (f"  NON-MANIFOLD: {bad}" if bad else "  (all watertight)"))
    return parts


def write_build_report(ctx, out_dir, parts):
    cable_rep = CR.full_report()
    with open(os.path.join(out_dir, "cable_lengths.json"), "w") as f:
        json.dump(cable_rep, f, indent=2)
    report = {
        "generator": "hardware/cad/build_gemmadex.py",
        "blender_version": bpy.app.version_string,
        "vendor_cad": "placeholders" if OPTIONS["placeholders"] else "meshes",
        "vendor_placeholders": OPTIONS["placeholders"],
        "envelope_closed_mm": [round(W * 1000.0, 2), round(D * 1000.0, 2), round(LID_Z1 * 1000.0, 2)],
        "closed_gap_mm": round(CLOSED_GAP * 1000.0, 2),
        "main_display_front_z_mm": round(WS_FRONT_Z * 1000.0, 2),
        "memory_display_front_z_mm": round((LID_Z0 + SHARP_SEAT_DZ) * 1000.0, 2),
        "dpad_crown_z_mm": round(DPAD_CROWN_Z * 1000.0, 2),
        "action_btn_crown_z_mm": round(ACT_BTN_CROWN_Z * 1000.0, 2),
        "btn_crown_z_mm": round(BTN_CROWN_Z * 1000.0, 2),
        "folded_dpad_to_bezel_gap_mm": round((LID_Z0 - DPAD_CROWN_Z) * 1000.0, 2),
        "folded_action_btn_to_bezel_gap_mm": round((LID_Z0 - ACT_BTN_CROWN_Z) * 1000.0, 2),
        "folded_button_to_main_display_gap_mm": round((WS_FRONT_Z - DPAD_CROWN_Z) * 1000.0, 2),
        "folded_button_to_memory_display_gap_mm": round(((LID_Z0 + SHARP_SEAT_DZ) - BTN_CROWN_Z) * 1000.0, 2),
        "hinge_key_clock_deg_in_assembly": HINGE_KEY_CLOCK_DEG,
        "fastener_count": len(ctx["screw_schedule"]),
        "stl_parts": parts,
        "screw_schedule": ctx["screw_schedule"],
        "boss_walls": BOSS_WALL_LOG,
    }
    with open(os.path.join(out_dir, "build_report.json"), "w") as f:
        json.dump(report, f, indent=2)
    return report


def pose_assembly(ctx, open_deg, colorway):
    apply_colorway(ctx, colorway)
    ctx["lid_pivot"].rotation_euler = (math.radians(-open_deg), 0.0, 0.0)
    bpy.context.view_layer.update()
    pose_hinge_ribbons(ctx, open_deg)


def export_glb(ctx, path, colorway):
    """Assembly (lid open 115 deg) incl. electronics, wires and screws. If real vendor meshes were used, the
    file embeds them: keep it for your own use and do not redistribute it."""
    pose_assembly(ctx, 115.0, colorway)
    bpy.ops.object.select_all(action='DESELECT')
    for col in (ctx["col_shell"], ctx["col_hw"], ctx["col_ui"]):
        for o in col.objects:
            if o.name not in OFFBOARD_PARTS:
                o.select_set(True)
    bpy.ops.export_scene.gltf(filepath=path, export_format='GLB', use_selection=True, export_apply=False,
                              export_yup=True, export_materials='EXPORT')
    pose_assembly(ctx, 0.0, colorway)
    print(f"[export] glTF -> {path}" + ("" if OPTIONS["placeholders"] else "  (embeds vendor meshes: do not redistribute)"))


def run_hero_renders(ctx, out_dir, colorway, samples=64):
    """Two Cycles studio stills of the open assembly (front three-quarter + rear three-quarter)."""
    scene, cam, target = ctx["scene"], ctx["cam_obj"], ctx["cam_target"]
    render_dir = os.path.join(out_dir, "renders")
    os.makedirs(render_dir, exist_ok=True)
    for pname in OFFBOARD_PARTS:
        ctx["shell_parts"][pname].hide_render = True
    pose_assembly(ctx, 115.0, colorway)
    ctx["floor"].hide_render = False
    ctx["under_light"].hide_render = True
    scene.cycles.samples = samples
    scene.render.resolution_x, scene.render.resolution_y = 1600, 1200
    cam.data.lens = 58.0
    for view, cam_loc, tgt_loc in (("front", (0.31, -0.42, 0.33), (0.0, 0.020, 0.068)),
                                   ("rear", (-0.28, 0.44, 0.30), (0.0, 0.055, 0.072))):
        cam.location = cam_loc
        target.location = tgt_loc
        scene.render.filepath = os.path.join(render_dir, f"gemmadex_{colorway}_{view}.png")
        bpy.context.view_layer.update()
        bpy.ops.render.render(write_still=True)
        print(f"[render] {scene.render.filepath}")
    pose_assembly(ctx, 0.0, colorway)


# =============================================================================
# 7. COMMAND LINE
# =============================================================================
def parse_args(argv):
    import argparse
    ap = argparse.ArgumentParser(
        prog="blender --background --python hardware/cad/build_gemmadex.py --",
        description="Build the GemmaDex 2 printed parts (STL) and, optionally, the assembly (glTF / .blend / renders).")
    ap.add_argument("--out", default="build", help="output folder (default: ./build, relative to the current directory)")
    ap.add_argument("--no-vendor-cad", action="store_true",
                    help="do not load the Pololu / Waveshare meshes; use dimensioned placeholder boxes")
    ap.add_argument("--vendor-dir", action="append", default=[],
                    help="extra folder to search for vendor meshes (repeatable; default: hardware/cad/vendor)")
    ap.add_argument("--coupon-only", action="store_true", help="build only optional/00_hinge_fit_coupon.stl")
    ap.add_argument("--no-export", action="store_true", help="build the scene but do not write STLs")
    ap.add_argument("--assembled", action="store_true", help="also write every part in assembled coordinates to <out>/assembled")
    ap.add_argument("--glb", action="store_true", help="also export the assembly to <out>/gemmadex_assembly.glb")
    ap.add_argument("--blend", action="store_true", help="also save the scene to <out>/gemmadex_assembly.blend")
    ap.add_argument("--render", action="store_true", help="render two studio stills to <out>/renders")
    ap.add_argument("--samples", type=int, default=64, help="Cycles samples for --render (default 64)")
    ap.add_argument("--colorway", default=HERO_COLORWAY, choices=sorted(COLORWAYS), help="colorway for --glb / --render")
    return ap.parse_args(argv)


def main(argv):
    args = parse_args(argv)
    out_dir = os.path.abspath(args.out)
    os.makedirs(out_dir, exist_ok=True)
    OPTIONS["vendor_cad"] = not args.no_vendor_cad
    OPTIONS["cad_dirs"] = [os.path.abspath(d) for d in args.vendor_dir] + [VENDOR_CAD_DIR, ADAFRUIT_CAD_DIR]
    OPTIONS["placeholders"] = []
    if args.coupon_only:
        run_hinge_coupon_only(out_dir)
        return 0
    ctx = create_gemmadex_scene()
    if not args.no_export:
        parts = export_print_stls(ctx, out_dir, assembled=args.assembled)
        write_build_report(ctx, out_dir, parts)
    if args.glb:
        export_glb(ctx, os.path.join(out_dir, "gemmadex_assembly.glb"), args.colorway)
    if args.render:
        run_hero_renders(ctx, out_dir, args.colorway, samples=args.samples)
    if args.blend:
        pose_assembly(ctx, 0.0, args.colorway)
        bpy.ops.wm.save_as_mainfile(filepath=os.path.join(out_dir, "gemmadex_assembly.blend"))
    if OPTIONS["placeholders"]:
        print("[cad] placeholder boxes used for: " + ", ".join(p["file"] for p in OPTIONS["placeholders"]))
    print(f"[done] outputs in {out_dir}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []))
