# Print profiles

PrusaSlicer 2.9.x projects and configs for the GemmaDex enclosure. The
[printing guide](../../docs/printing/README.md) covers plate contents, fit coupons and settings.

| File | What it is |
|---|---|
| `plate1_terracotta_shells.3mf` | Plate 1: tub shell, lid back shell, camera ring, pill cap, pill LED shroud, switch clamp |
| `plate2_creme_faceplates.3mf` | Plate 2: control deck, lid bezel, light diffuser, rear LED diffuser, 4 bumper pedestals |
| `plate3_hinge_solid.3mf` | Plate 3: hinge knuckles (left, right 0°, right 90°), lid hinge barrel, ribbon cap. Prints 100 % solid. |
| `plate4_dpad_and_cradles.3mf` | Plate 4: D-pad, the two switch cradles, button shims, mic retainer |
| `coupon_hinge.3mf` | Hinge fit coupon |
| `coupon_camera.3mf` | Camera fit coupon |
| `gemmadex_pla_0.20mm_4perim_20gyroid.ini` | Profile for plates 1, 2 and 4 |
| `gemmadex_pla_0.20mm_6perim_100solid.ini` | Profile for plate 3 |
| `gemmadex_pla_0.20mm_3perim_15gyroid.ini` | Profile for the coupons |

Each `.3mf` embeds its full print, filament and printer configuration, including the per-object
brims. Opening a project in PrusaSlicer, or slicing it with `prusa-slicer --export-gcode <file>.3mf`,
reproduces the published estimates exactly. The profiles target the Original Prusa MK4 Input
Shaper with a 0.4 mm nozzle. For other printers, keep the layer, perimeter, infill and brim
values and change only the printer.
