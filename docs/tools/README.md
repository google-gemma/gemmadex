# Documentation tools

These scripts generate the hardware documentation in `docs/` from the data in this folder and the CAD
builder in `hardware/cad/`. Run everything from the repository root.

| Script | Writes | Needs |
|---|---|---|
| `build_step_sheets.py` | `docs/assembly/step_01.png` … `step_14.png` | Python 3 + Pillow; Blender 5.2.x for the 3D panels |
| `render_step_3d.py` | 3D panel renders in `build/docs/step_renders/` (called by `build_step_sheets.py`) | Blender 5.2.x |
| `build_assembly_md.py` | `docs/assembly/README.md` | Python 3 |
| `build_manual_pdf.py` | `docs/assembly/gemmadex_assembly_manual.pdf` | Python 3 + headless Chrome/Chromium |
| `build_diagrams.py` | wiring and assembly diagrams in `docs/schematics/` and `docs/assembly/diagrams/` | Python 3 + Pillow |
| `build_wiring_md.py` | `docs/schematics/WIRING.md` | Python 3 |
| `check_docs_text.py` | nothing (wording and relative-link check) | Python 3 |

Shared modules and data:

- `site_config.py`: repo-relative paths, plus loaders for `project_data.json`.
- `project_data.json`: bill of materials, fastener schedule, GPIO pin map, cable template, print plates and STL catalog.
- `cable_lengths.json` + `cable_data.py`: cable and ribbon lengths exported by `hardware/cad/cable_routing.py`.
- `guide_steps.py`: the 14 assembly steps (text, parts, tables) used by the step sheets and the README.

## Rebuild the assembly manual

```bash
# 1. Export the assembled model (lid, electronics, wires, screws) from the CAD builder.
#    --no-vendor-cad uses dimensioned placeholder boxes for vendor meshes that are not shipped.
blender --background --python hardware/cad/build_gemmadex.py -- --glb --no-vendor-cad --out build/
#    -> build/gemmadex_assembly.glb

# 2. Render the 3D panels and compose the 14 step sheets.
python3 -m pip install pillow
python3 docs/tools/build_step_sheets.py --regen
#    -> docs/assembly/step_01.png … step_14.png

# 3. Regenerate the Markdown manual, then check the wording and links.
python3 docs/tools/build_assembly_md.py
python3 docs/tools/check_docs_text.py docs
```

Optional environment variables:

- `BLENDER_BIN`: the Blender executable, if `blender` is not on your `PATH`.
- `GEMMADEX_ASSEMBLY_GLB`: a different assembly GLB. The default is `build/gemmadex_assembly.glb`.
- `GEMMADEX_BUILD`: a different scratch folder for the cached renders. The default is `build/docs`.

Without `--regen`, the 3D panels are only re-rendered when `render_step_3d.py`, the GLB or an STL in
`hardware/stl/` changes. If Blender or the GLB is missing, the cached renders are reused.

The renderer always takes the hinge parts (`07a`, `07b`) from the shipped STLs in `hardware/stl/` and places
them in the assembly, so the step sheets show the parts you print. It looks up the assembly objects by name.
Those names are the ones `hardware/cad/build_gemmadex.py` gives them: `1_Bottom_Tub_Shell` … `8b_PLA_Bumper_Pedestals_x4`
for printed parts, `HW_*` for purchased hardware and screws, `UI_*` for screen glass and `Ref_*` for reference
volumes, with the lid parts parented to `Lid_Pivot_Empty`.

> [!NOTE]
> With real vendor meshes (no `--no-vendor-cad`), the GLB embeds third-party CAD. Keep it for your own
> renders and do not redistribute it. `build/` is git-ignored.

## Other generators

```bash
python3 docs/tools/build_diagrams.py          # 11 wiring / assembly diagrams
python3 docs/tools/build_wiring_md.py         # docs/schematics/WIRING.md
python3 docs/tools/build_wiring_md.py --check # exit 1 if WIRING.md is stale
python3 docs/tools/build_assembly_md.py --check
```
