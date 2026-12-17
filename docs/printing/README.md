# Printing the GemmaDex enclosure

The enclosure prints as **four plates, one filament color per plate**. Each plate is a
ready-made PrusaSlicer project in [`hardware/print_profiles/`](../../hardware/print_profiles/),
and each project has its print settings embedded. Open it, check the filament, and slice.
Every STL in [`hardware/stl/`](../../hardware/stl/) is already in print orientation, so you
don't need to rotate anything or add supports.

| | Plate 1 | Plate 2 | Plate 3 | Plate 4 |
|---|---|---|---|---|
| Color | Terracotta | Creme (plain PLA) | Espresso (**PLA**, not PETG) | Charcoal |
| Project | `plate1_terracotta_shells.3mf` | `plate2_creme_faceplates.3mf` | `plate3_hinge_solid.3mf` | `plate4_dpad_and_cradles.3mf` |
| Profile | 4 perimeters · 20 % gyroid | 4 perimeters · 20 % gyroid | **6 perimeters · 100 % solid** | 4 perimeters · 20 % gyroid |
| Time\* | 8 h 31 min | 3 h 51 min | 1 h 8 min | 51 min |
| Filament\* | 160.0 g | 74.3 g | 14.2 g | 10.4 g |

\*PrusaSlicer 2.9.3 estimates for an Original Prusa MK4 Input Shaper with a 0.4 mm nozzle and
Prusament PLA, normal mode.

**Full build: about 14 h 21 min of printing and 259 g of PLA**, plus about 36 minutes and 7.6 g
for the two fit coupons.

![Plate 1: Terracotta shells](plate1_terracotta_shells.png)
![Plate 2: Creme faceplates](plate2_creme_faceplates.png)
![Plate 3: Espresso hinge parts](plate3_hinge_solid.png)
![Plate 4: Charcoal D-pad and cradles](plate4_dpad_and_cradles.png)

## 1. Print the fit coupons first

Printers and purchased parts vary. Two short coupons let you check the fits that are hardest
to fix afterwards.

| Coupon | Project / STL | Time | What it checks |
|---|---|---|---|
| Hinge fit coupon | `coupon_hinge.3mf` / `stl/optional/00_hinge_fit_coupon.stl` | 27 min | Your hinge cartridge epoxy-potting clearance in the barrel pocket, the key-block socket, and the **closed-detent clock angle** (picks the right knuckle, see below) |
| Camera fit coupon | `coupon_camera.3mf` / `stl/optional/00_camera_fit_coupon.stl` | 9 min | A patch of the lid around the camera aperture, plus the camera ring. Checks the ring and the Camera Module 3 screw bosses. |
| Snap-fit coupon | `stl/optional/00_snap_fit_coupon.stl` | 12 min | Two short slices of the tub/deck seam: the catch pocket, plus the registration tongue and snap latch. Checks that your printer's tolerances let the shells snap shut and still pry apart. |
| Switch fit coupon | `stl/optional/00_switch_fit_coupon.stl` | 20 min | A slice of the deck button well plus a switch-cradle pocket. Checks the click feel and cap height of your 12 × 12 × 7.3 mm switches and caps (tune with the `05s` shims). |

For the two coupons without a project file, slice the STL with
`gemmadex_pla_0.20mm_3perim_15gyroid.ini`.

| Hinge fit coupon | Camera fit coupon |
|---|---|
| ![Hinge fit coupon](coupon_hinge.png) | ![Camera fit coupon](coupon_camera.png) |

### Hinge fit coupon

The coupon prints as 8 small pieces. Keep them together on the plate. Both `07b` and the right
`07a` knuckle are designed with a thin epoxy potting gap (`0.35 mm` radial), 4 axial shear-key
grooves and an outer bleed vent so two-part epoxy locks the metal cartridge and key block cleanly
without splitting the PLA.

1. **Pocket tubes "+25", "+35", "+45".** These are the cartridge pocket grown by 0.25, 0.35 and
   0.45 mm for two-part epoxy potting. Drop the cartridge in body first, with the metal key block
   up. The right tube lets the body slide smoothly all the way to the stop with an even thin glue
   film (~0.35 mm) around the walls. The shipped lid barrel `07b` uses **+35**.
2. **Key sockets "D", "E", "F".** These are 4.68 / 4.88 / 5.08 mm across flats (Ø7.42 / 7.62 /
   7.82 mm outer), sized for two-part epoxy potting of the double-D key block. Slip the key block
   into each socket: it should seat cleanly to the floor with a thin uniform epoxy gap. The
   shipped knuckles use **E** (4.88 mm AF / Ø7.62 mm).
3. **Clocking finder and dial.** Drop the cartridge into the tall finder, body first. Put the
   snug clocking dial (4.18 mm AF, no glue), pointer side up, onto the key block. Turn the dial
   until the cartridge clicks into its **closed-lid detent**, then read the pointer against the
   tick ring. Ticks are every 15°. "0" is aligned with the pocket flats. The scale repeats every
   180°.

> [!IMPORTANT]
> **Choose the right hinge knuckle from the dial reading.** Plate 3 prints both right-hand
> knuckles. Assemble with the one that matches your cartridge and keep the other as a spare.
>
> | Dial reads at the closed detent | Use |
> |---|---|
> | about 0° (or 180°) | `07a_hinge_knuckle_right_0deg.stl`, marked with a small V-notch on its hidden underside |
> | about 90° (or 270°) | `07a_hinge_knuckle_right_90deg.stl` (no notch) |
> | anywhere else, or a different pocket/socket fits best | Rebuild the hinge parts with your values. In [`hardware/cad/`](../../hardware/cad/), set `HINGE_KEY_CLOCK_DEG`, `HINGE_POCKET_OFFSET` and `HINGE_KEY_AF`, then reprint Plate 3. |

The cartridge pocket is fitted to the commercially available clamshell replacement
click-hinge cartridge and validated with printed fit coupons.

### Camera fit coupon

Hold the patch skin side down and drop the ring into the aperture from the inside. It should
go in and out by hand. Lay the camera face down on the four bosses and drive 4 × M2 × 3 mm
screws (the bores are 2.0 mm deep, as in the lid: a longer screw bottoms out). The camera should sit flat, and no screw tip should show on the outside. In the
coupon the ring prints rim down. On Plate 1 it prints the other way up, standing on the four
legs of its inner (camera-side) face. The geometry is the same.

## 2. Plate contents and per-part notes

### Plate 1: Terracotta (`plate1_terracotta_shells.3mf`)

| Part | STL | Notes |
|---|---|---|
| Bottom tub shell | `01_bottom_tub_shell.stl` | Flat bottom on the bed. Largest part (106 × 144 × 40.1 mm). Includes 9 raised battery floor pads (7.05 mm wire vault underneath), open South WAGO rails, West-wall GPS card slot, floor/rear/side vent slots and two deep hinge mortises — all print without supports. |
| Lid back shell | `03_lid_back_shell.stl` | Outer roof on the bed |
| Pill LED shroud | `05n_pill_led_shroud.stl` | |
| Camera ring | `06_camera_ring.stl` | Stands on the four legs of its inner (camera-side) face, outer rim up. 3 mm brim. |
| Pill button cap | `05e_pill_button_cap.stl` | 3 mm brim |
| Slide-switch clamp | `05m_slide_switch_clamp.stl` | 3 mm brim |

### Plate 2: Creme (`plate2_creme_faceplates.3mf`)

> [!WARNING]
> Print the control deck in **plain PLA**: no carbon-fibre, metallic, glitter or
> "silk" filament. The GPS antenna sits under the deck and listens through it.

| Part | STL | Notes |
|---|---|---|
| Upper control deck | `02_upper_control_deck.stl` | Outer face on the bed |
| Lid front bezel | `04_lid_front_bezel.stl` | Inner face on the bed |
| Light diffuser | `05k_light_diffuser.stl` | White or natural PLA glows best. No NeoPixel Jewel? Print `optional/05l_light_blank.stl` instead. |
| Rear LED diffuser | `05d_rear_led_diffuser.stl` | 3 mm brim |
| Bumper pedestals × 4 | `08b_bumper_pedestals_x4.stl` | Already split into 4 objects in the project, each with a 3 mm brim. If you slice the STL yourself, use **Split → To objects**. |

### Plate 3: Espresso hinge parts, solid PLA (`plate3_hinge_solid.3mf`)

The hinge carries the whole lid, so print these parts in **PLA (not PETG), 100 % solid with 6
perimeters** (`gemmadex_pla_0.20mm_6perim_100solid.ini`). PLA is stiffer under click torque and
bonds reliably to two-part epoxy.

| Part | STL | Notes |
|---|---|---|
| Right knuckle, 90° | `07a_hinge_knuckle_right_90deg.stl` | Assemble only one of the two right knuckles (see the dial table above). 4 shear-key grooves + outer vent for epoxy potting; 4.5 mm square tenon underneath. |
| Right knuckle, 0° | `07a_hinge_knuckle_right_0deg.stl` | V-notch on the hidden underside; same 4 shear-key grooves + vent + 4.5 mm tenon. |
| Left knuckle | `07a_hinge_knuckle_left.stl` | Dry-press split steel sleeve (no glue); 4.5 mm square tenon underneath drops into the left tub mortise. |
| Lid hinge barrel | `07b_hinge_lid_barrel.stl` | Stands 69.5 mm tall. **5 mm brim is required.** Built-in 8.98 mm cartridge stop, 4 axial shear-key grooves + bleed vent for epoxy potting, and a 172° hard open stop. |
| Hinge ribbon cap | `07c_hinge_ribbon_cap.stl` | 3 mm brim |

### Plate 4: Charcoal (`plate4_dpad_and_cradles.3mf`)

| Part | STL | Notes |
|---|---|---|
| D-pad | `05a_dpad.stl` | Skirt flat on the bed, engraved arrows up. The only visible part on this plate. |
| D-pad switch cradle | `05j_dpad_switch_cradle.stl` | Hidden inside, so any dark color works |
| Action-button switch cradle | `05i_action_switch_cradle.stl` | Hidden |
| Button height shims | `05s_button_shims.stl` | 0.60 mm and 1.20 mm shims to tune button feel |
| Mic retainer | `05p_mic_retainer.stl` | Hidden |

### Optional and alternate parts (`hardware/stl/optional/`)

| STL | Use it when |
|---|---|
| `05b_button_south_cap.stl`, `05c_button_east_cap.stl`, `05f_button_north_cap.stl`, `05g_button_west_cap.stl` | You want printed action-button caps instead of the caps from the switch kit |
| `05h_dpad_6mm_switch_cradle.stl`, `05q_action_6mm_switch_cradle.stl` | You use 6 × 6 mm tactile switches instead of 12 × 12 × 7.3 mm |
| `05l_light_blank.stl` | You leave out the NeoPixel Jewel |
| `08_tpu_bumpers_x4.stl` | You'd rather print TPU 95A bumpers than use the PLA pedestals with silicone pads |

## 3. Slicer settings

The `.3mf` projects carry everything below. The same settings are also available as
standalone PrusaSlicer config files for slicing the STLs directly:

| File | Used for |
|---|---|
| `gemmadex_pla_0.20mm_4perim_20gyroid.ini` | Plates 1, 2 and 4 |
| `gemmadex_pla_0.20mm_6perim_100solid.ini` | Plate 3 (hinge) |
| `gemmadex_pla_0.20mm_3perim_15gyroid.ini` | Fit coupons |

All three start from the PrusaSlicer system presets **Original Prusa MK4 Input Shaper 0.4
nozzle**, **0.20mm STRUCTURAL @MK4IS 0.4** and **Prusament PLA @PGIS**, with these overrides:

| Setting | Plates 1, 2, 4 | Plate 3 | Coupons |
|---|---|---|---|
| Layer height | 0.20 mm | 0.20 mm | 0.20 mm |
| Perimeters | 4 | 6 | 3 |
| Infill | 20 % gyroid | 100 % rectilinear | 15 % gyroid |
| Top / bottom solid layers | 5 / 4 | 5 / 4 | 5 / 4 |
| Supports | none | none | none |
| Brim | per object (see tables): 3 mm on small parts, 5 mm on `07b` | | none |

To import a config in the PrusaSlicer GUI, use **File → Import → Import Config…**. To slice from
the command line:

```sh
prusa-slicer --export-gcode plate3_hinge_solid.3mf            # uses the config embedded in the project
prusa-slicer --load gemmadex_pla_0.20mm_4perim_20gyroid.ini --export-gcode ../stl/01_bottom_tub_shell.stl
```

**Other printers or slicers.** Nothing in the design is MK4-specific. Use a 0.4 mm nozzle,
0.20 mm layers, the perimeter and infill counts above, and no supports. Keep the brims on the tall
or small parts. The bed must be at least 250 × 210 mm to print plates 1 and 2 as laid out.
On a smaller printer, split those plates.

Pre-sliced `.bgcode` files for the Original Prusa MK4 Input Shaper (0.4 mm nozzle) are attached to
the GitHub Release. They aren't stored in the repository.

## 4. After printing

- Peel the brims and clean the first-layer edge ("elephant's foot") on the shell seams with a
  deburring tool. The snap seams need a crisp edge.
- **Don't pre-tap or drill the screw bosses.** They have crush ribs and the screws cut their own
  thread. See [`FASTENERS.md`](../../hardware/FASTENERS.md).
- **Printed PLA is soft.** Stop turning a screw as soon as it seats. Don't force a part that
  binds: trim the plastic instead. Tape and hot glue are fine for holding boards and wires in
  place.
- Test-close the tub and deck, and the lid back and bezel, **before** you install any
  electronics. If a latch is too stiff, shave its ramp lightly with a knife.
- The camera ring and the rear LED diffuser go in from the inside before the parts behind them.
  The [assembly manual](../assembly/README.md) gives the order (Step 09).

---

Documentation and images in `docs/` are licensed CC BY 4.0 (see [`docs/LICENSE`](../LICENSE)). The printable
files in `hardware/` are licensed Apache-2.0.
