# GemmaDex hardware changelog

## Initial public release (2026-11)

The first open-source release of the GemmaDex 2 enclosure: a one-handed, vertical flip-open clamshell for a
Raspberry Pi 5 field guide.

**Enclosure**
- 106 × 144 mm palm tub (40.1 mm deep for real hook-up wiring) with rounded R12 vertical corners and a low-angle
  pebble belly, 71.4 mm thick when closed. Every outer surface prints without supports.
- Interior wiring room: the 3-cell battery sits on 9 raised floor pads above a 7.05 mm under-battery wire and JST
  vault; three WAGO splice blocks stand entries-up in open-sliding South floor rails with ~25 mm of overhead bend
  room; deeper switch caverns under the deck (`10.2 mm` / `12.8 mm`); and a dedicated GPS home (25.5 mm roof pocket
  under the control deck for the ceramic patch + a West-wall card slot in the tub for the breakout PCB).
- Cooling vents for the Raspberry Pi 5 Active Cooler: slots in the tub floor under the Pi, in the rear wall and
  in the left wall.
- An inset control deck with a perforated speaker grille, a passive upper-left pill accent badge, a recessed cross D-pad with
  engraved direction arrows, four action buttons and a flush bottom-edge USB-C charging port.
- An upper lid with the 3.5-inch DSI main display above the 2.7-inch Sharp memory display, a rear Camera
  Module 3 window with a printed camera ring, a rear status LED and a top-crest INMP441 microphone. The main
  display mounts upright and is held by four screws driven through the back of the lid.
- Shell halves that align with a perimeter registration tongue and close with PLA cantilever snap-fits, plus
  four M2.5 closure screws at the corners of the lid and four recessed in 37.9 mm deep counterbores on the tub
  floor. Internal bosses with crush ribs take M2/M2.5 screws, so no heat-set inserts are needed.
- Parts sized for soft printed PLA: thick-walled screw bosses, corner pillars with buttress webs, switch cradles
  held by four screws each, and loose fits around the purchased parts (12.4 mm pockets for 12 mm switches, a
  Ø14.8 mm cup for the Ø14 mm microphone board).
- No printed ribbon guides in the lid. The three flat ribbons lie where they land and need no folding jig.
- A sealed right flank. A Samsung FIT Plus drive and an inserted microSD card both fit inside the shell, with
  about 0.5 mm of modelled clearance at each end. If you use a different drive, check that it sticks out of the
  USB port by no more than 11.8 mm.

**Hinge**
- A coaxial printed hinge with a ribbon trough that is open at the top, so all three flat ribbons lay in
  without threading. A screwed-on ribbon cap (`07c`) covers them at the 172° open stop.
- The hinge uses a commercially available clamshell replacement click-hinge kit: an 11 × 6 mm click/detent
  cartridge with a double-D key block, plus a Ø6.5 × 4.4 mm split steel sleeve. The cartridge pocket is fitted
  to the commercially available clamshell replacement click-hinge cartridge and validated with printed fit
  coupons.
- Both the lid barrel (`07b`, with its built-in 8.98 mm stop) and the right knuckle (`07a`) have 0.35 mm epoxy
  clearance, 4 axial shear-key grooves and an outer bleed vent for potting with metal-filled two-part epoxy or
  5-minute epoxy (protected with a thin film of petroleum jelly on the moving seam).
- The right knuckle ships in two key-block clock angles (0° with a V-notch, and 90°). Choose one with the
  clocking dial on the hinge fit coupon and confirm with a dry fit before mixing epoxy.
- Each knuckle carries a 4.5 mm square tenon underneath that drops into a deep rectangular mortise in its tub
  saddle, locked with `2× M2.5 × 6` (or `M2.5 × 8`), preventing swivel under click torque. The barrel stops
  cleanly at 172° open with zero cam interference.
- Print the hinge parts in PLA (not PETG), 6 perimeters, 100 % solid.

**Electronics and power**
- The boost converter is the adjustable Pololu U3V70A, set to 5.15 V. It shares its board, pinout and mounting
  holes with the fixed 5 V U3V70F5 that the CAD and the drawings show. Field testing of an earlier build on
  battery found the U3V70F5's ±4 % tolerance can leave the Raspberry Pi 5 at its under-voltage threshold.
- New [power notes](../docs/POWER.md): the 2 A rating of the battery's JST-PH plug and leads, the charger's 1.0 A
  default charge current and 1.5 A jumper, why the device won't boot from USB-C with a flat or missing battery,
  the Pi's `PSU_MAX_CURRENT=5000` setting, optional bulk capacitors (BOM P7, P8) and brownout diagnostics.
- The USB flash drive is optional: a 128 GB A2 microSD card can hold the system, the models and the offline
  Wikipedia on its own.

**Files**
- 21 required STLs, plus optional fit coupons (camera, hinge, snap-fit, switch), alternate cradles, button caps
  and TPU bumpers.
- A Blender 5.2.x builder (`hardware/cad/build_gemmadex.py`) that regenerates every STL. Vendor meshes that
  can't be redistributed are optional, and placeholder boxes stand in for them.

**Design history (summary)**
The design went through a series of printed prototypes before release. Each one fixed something found in a
test fit. Examples: reinforced closure pillars with buttress webs, a sealed right wall instead of a side port,
blind camera bosses with no screw holes on the outside, a flat speaker-bay ceiling, re-measured part envelopes
for the battery pack, the WAGO splice blocks and the switches, the integral hinge stop that replaced the
separate end cap, a deeper tub with more room for wiring, cooling vents, shorter memory-display screws that
can't mark the bezel face, key ribs that stop the hinge knuckles from turning, and an upright main display
whose ribbon runs to the Pi without crossing the camera ribbon.

The current parts have been checked in CAD (watertight meshes, no part-to-part collisions through the 0°–172°
hinge travel, every screw reachable with a driver). The last printed-and-assembled prototype predates the deeper
40.1 mm tub, the under-battery wire vault, the entries-up WAGO rail, the West-wall GPS slot and deck roof pocket,
the vents, the four-screw cradles, the 4.5 mm tenon mortises and the epoxy-potted 172° hinge, so those features
have not been test-fitted yet.
