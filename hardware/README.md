# GemmaDex hardware

GemmaDex is a one-handed, flip-open field guide built around a Raspberry Pi 5. The upper
lid holds two stacked displays: a 3.5-inch DSI touchscreen (the *main display*) and a 2.7-inch
Sharp Memory LCD (the *memory display*). A Camera Module 3 sits on the back of the lid. The
lower body holds the Pi, a 10 Ah battery, a speaker, GPS, a D-pad and four action buttons.
The microphone sits in the top edge of the lid. A click hinge with an accent color joins the two halves.

This folder holds everything you need to print and build the enclosure. The software lives
in [`../software/`](../software/).

| ![GemmaDex, open](../docs/images/gemmadex_open.png) | ![GemmaDex, closed](../docs/images/gemmadex_closed.png) |
|---|---|
| ![GemmaDex, back with camera](../docs/images/gemmadex_back.png) | ![GemmaDex, front](../docs/images/gemmadex_front.png) |

*Renders of the Terracotta & Creme colorway.*

## What's in this folder

| Path | Contents |
|---|---|
| [`stl/`](stl/) | The 21 printable parts, already in print orientation. This is the main deliverable. |
| [`stl/optional/`](stl/optional/) | Fit coupons and alternate parts (printed button caps, 6 mm switch cradles, TPU bumpers, a light blank) |
| [`print_profiles/`](print_profiles/) | Four PrusaSlicer plate projects (`.3mf`, settings embedded), two fit-coupon projects, and three `.ini` print profiles |
| [`cad/`](cad/) | Parametric CAD source: the Blender Python builder that generates every STL |
| [`BOM.csv`](BOM.csv) | Bill of materials with part numbers, vendors, quantities and approximate prices |
| [`FASTENERS.md`](FASTENERS.md) | Every screw: size, count, and where it goes |
| [`CHANGELOG.md`](CHANGELOG.md) | Hardware design history |

The documentation for the build lives in [`../docs/`](../docs/):

- [Printing guide](../docs/printing/README.md): plates, filament, fit coupons, slicer settings
- [Assembly manual](../docs/assembly/README.md): 14 illustrated step sheets ([printable PDF booklet](../docs/assembly/gemmadex_assembly_manual.pdf))
- [Wiring and schematics](../docs/schematics/README.md): power diagram, 40-pin header map, harness tables
- [Power notes](../docs/POWER.md): boost voltage, battery current, charging and brownout checks. Read it before
  you wire the power harness.

## Print quick start

1. **Print the fit coupons first:** `coupon_hinge.3mf` (27 min) and `coupon_camera.3mf`
   (9 min). The hinge coupon tests epoxy-potting clearances and its dial tells you which of
   the two right-hand hinge knuckles to use. See
   [Printing → Hinge fit coupon](../docs/printing/README.md#hinge-fit-coupon).
2. **Print the four plates.** Each plate uses one filament color.

   | Plate | Filament | Time | PLA |
   |---|---|---|---|
   | `plate1_terracotta_shells.3mf` | Terracotta | 8 h 31 min | 160 g |
   | `plate2_creme_faceplates.3mf` | Creme, **plain** PLA (the GPS listens through the deck) | 3 h 51 min | 74 g |
   | `plate3_hinge_solid.3mf` | Espresso **PLA** (not PETG), 100 % solid | 1 h 8 min | 14 g |
   | `plate4_dpad_and_cradles.3mf` | Charcoal | 51 min | 10 g |
   | **Total** | | **≈ 14 h 21 min** | **≈ 259 g** |

   Times are for an Original Prusa MK4 Input Shaper (0.4 mm nozzle, 0.20 mm layers). The
   parts work on any well-tuned FDM printer with a bed of at least 250 × 210 mm. Pre-sliced
   `.bgcode` files are attached to each GitHub Release.

## Build quick start

1. Order the parts in [`BOM.csv`](BOM.csv). Budget roughly USD 430 with a 16 GB Pi 5, plus
   filament. Rows with `TBD` part numbers are generic parts (GPS breakout, INMP441 breakout,
   switch kit, FFC adapters, hinge kit). Buy any part that matches the dimensions in the
   `notes` column.
   Use the adjustable Pololu U3V70A boost set to 5.15 V, not the fixed 5 V U3V70F5 shown in the drawings
   (same board and pinout); [the power notes](../docs/POWER.md) explain why.
2. Do the bench wiring and soldering first. This is Phase 1 of the
   [assembly manual](../docs/assembly/README.md), Steps 01–07. Bench-test everything on the
   battery before anything goes into the shell.
3. Assemble the tub, the deck, the lid and the hinge: Steps 08–10.
4. Flash the software. See [`../software/`](../software/).

Tools: soldering iron, flush cutters, wire strippers, crimp tool for the 2.54 mm header
sockets, multimeter, PH0/PH1 screwdrivers (including a round-shaft driver ≥40 mm long for the
deep bottom-tub screws), two-part epoxy (metal-filled or 5-minute) and petroleum jelly for the
hinge seam.

> [!CAUTION]
> The battery is a 10 Ah lithium-ion pack. Don't short its leads, puncture it or crush it.
> Disconnect it before you solder anything in the power path. Charge GemmaDex only through
> the USB-C port on the charger board, never through the Raspberry Pi's own USB-C port.
> GemmaDex won't boot from USB-C with a flat or missing battery: charge it with the switch off first.

## CAD source

The enclosure is **parametric Blender Python** (`bpy`). [`cad/build_gemmadex.py`](cad/build_gemmadex.py)
builds every part from named dimensions (wall thicknesses, boss positions, hinge geometry,
switch pockets and so on), checks clearances against the electronics, and exports the STLs:

```sh
blender --background --python hardware/cad/build_gemmadex.py -- --out build/
```

It needs Blender 5.2.x LTS and has no other dependencies. Read
[`cad/README.md`](cad/README.md) for flags and details.

**The STLs in [`stl/`](stl/) are the primary deliverable and the files to print.** The builder
is shipped so you can change dimensions (for example, the hinge fit values, or a different
display) and regenerate the parts. Small differences from the shipped STLs are possible
across Blender versions.

### Vendor CAD that isn't included

The builder places 3D models of the electronics to check fit. The Adafruit models are
MIT-licensed and live in [`../third_party/adafruit_cad_parts/`](../third_party/adafruit_cad_parts/).
The models below have no redistribution license, so they aren't in this repository. Download
them from the vendor if you want them in your CAD scene. Without them, the builder uses
dimensioned placeholder boxes, and the printed parts come out the same.

| Part | Where to get the model |
|---|---|
| Pololu U3V70F5 5 V step-up regulator (the U3V70A shares its board) | <https://www.pololu.com/product/2891> (Resources: 3D model and dimension diagram) |
| Waveshare 3.5inch DSI LCD (E) | <https://www.waveshare.com/wiki/3.5inch_DSI_LCD_(E)> (Resources: 3D drawing and 2D dimensions) |
| Raspberry Pi 5 | <https://datasheets.raspberrypi.com/rpi5/RaspberryPi5-step.zip> and <https://datasheets.raspberrypi.com/rpi5/raspberry-pi-5-mechanical-drawing.pdf> |
| Raspberry Pi Camera Module 3 | Mechanical drawing and product brief at <https://datasheets.raspberrypi.com/> (Camera section) |

## Hinge

The hinge uses a commercially available **clamshell replacement click-hinge kit**: an
11 × 6 mm click/detent cartridge with a double-D key block, plus a Ø6.5 × 4.4 mm split steel
sleeve. These kits are sold cheaply as spare hinges for clamshell handhelds. The cartridge
pocket is fitted to the commercially available clamshell replacement click-hinge cartridge
and validated with printed fit coupons. Kits from different sellers can vary, so print the
hinge fit coupon before Plate 3.

## Licenses

- **Hardware design files** (STL, 3MF, print profiles and the CAD source in `hardware/`) and
  all code are licensed under the [Apache License 2.0](../LICENSE).
- **Documentation and images in `docs/`** (assembly manual, step sheets, schematics, renders)
  are licensed [CC BY 4.0](../docs/LICENSE).
- **Adafruit CAD models** in [`third_party/adafruit_cad_parts/`](../third_party/adafruit_cad_parts/)
  are © Adafruit Industries, MIT License.

Raspberry Pi is a trademark of Raspberry Pi Ltd. All other product names are trademarks of
their respective owners. They're used here only to identify parts, and their use implies no
endorsement.
