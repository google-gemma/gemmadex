# Fasteners

Every screw is a small pan-head machine or self-tapping screw. 49 of the 53 cut their own
thread into crush-rib bosses printed into the PLA parts. The other 4 hold the main display:
they pass through the lid back and thread into the display board's own metal standoffs. You
don't need heat-set inserts or nuts.

**Total: 53 screws.** Use a PH0/PH1 screwdriver (including a round-shaft driver at least
40 mm long for the four deep bottom-tub corner counterbores). Drive each screw until it seats,
then stop: printed PLA is soft, and a boss strips if you overtighten it.

| Size | Head | Qty | Assembly step | Where it goes |
|---|---|---:|---|---|
| M2 × 3 mm | Pan / flat | 4 | Step 09: upper lid | Camera Module 3 → the 4 **blind** bosses in `03_lid_back_shell`. Drop `06_camera_ring` into the rear aperture from inside first. **Never use a longer screw here:** the bores are 2.0 mm deep, so an M2 × 4 bottoms out before it clamps the board. This length comes from the CAD and has not been checked on a printed lid yet. |
| M2 × 5 mm | Pan | 8 | Steps 08 and 10 | 2× Pololu U3V70A or U3V70F5 (tub bosses) · 4× #3885 speaker (under the deck grille) · 2× hinge ribbon cap `07c` into the `07b` spine at the 172° open stop (Step 10) |
| M2.5 × 4 mm | Pan | 10 | Steps 08 and 09 | 4× #4755 USB-C charger (under `02_upper_control_deck`) · 4× memory display on `04_lid_front_bezel` · 2× mic retainer `05p` over the INMP441 in `03_lid_back_shell` |
| M2.5 × 5 mm | Pan | 19 | Steps 08 and 09 | 4× Raspberry Pi 5 + 1× slide-switch clamp `05m` (tub) · 4× D-pad cradle `05j` + 4× action-button cradle `05i` + 2× pill LED shroud `05n` (under the deck) · 4× main display, driven from outside to inside through the `03_lid_back_shell` rear counterbores into the display's own metal standoffs |
| M2.5 × 6 mm | Pan | 12 | Step 10: hinge and closure | 2× lid hinge barrel `07b` → `03_lid_back_shell` · 2× hinge knuckles `07a` → tub mortise saddles (`M2.5 × 8` also fits) · 4× lid bezel corners (`03` ↔ `04`) · 4× bottom tub counterbores (`01` ↔ `02`) |

Per-step counts:

- Step 08: 6× M2 × 5, 4× M2.5 × 4 and 15× M2.5 × 5.
- Step 09: 4× M2 × 3, 6× M2.5 × 4 and 4× M2.5 × 5.
- Step 10: 2× M2 × 5 and 12× M2.5 × 6 (optional `M2.5 × 8` for the two `07a` knuckles).

Notes:

- **Memory display: M2.5 × 4 only.** Its four bosses are 2.55 mm blind bores with 1.6 mm of
  bezel face in front of them. An M2.5 × 5 bottoms out and can mark the visible face.
- **The eight corner screws close the case.** In the tub, three sit near the corners and one
  halfway along the right side, recessed inside 37.9 mm deep Ø5.5 mm counterbores (use a
  round-shaft PH0/PH1 driver ≥40 mm long; a hex-bit holder will not fit). The snap latches
  hold the shells together for test fits. The four lid screws and the four tub screws make
  the closure permanent.
- **The NeoPixel Jewel takes no screws.** It presses into its collar behind the `05k`
  diffuser, LEDs toward the diffuser. A dab of hot glue holds it.
- **The microphone can be glued instead.** The INMP441 board drops into its cup from the open
  side. A dab of hot glue holds it, and then the `05p` retainer and its two screws are optional.

The hinge cartridge needs no screw of its own. Both the lid barrel `07b` (with its built-in
8.98 mm stop) and the right `07a` knuckle socket have 0.35 mm clearance, 4 axial shear-key
grooves and an outer bleed vent for potting with metal-filled two-part epoxy or 5-minute
epoxy (wipe petroleum jelly on the spinning seam so epoxy cannot bridge it). Each knuckle
has a 4.5 mm square tenon underneath that drops straight into a deep rectangular mortise in
its tub saddle so it cannot swivel around its screw: dry-fit, pot, slide both knuckles onto
the barrel, lower the tenons into the mortises, then drive the two `M2.5 × 6` (or `× 8`)
screws. The lid stops cleanly at 172° open.
