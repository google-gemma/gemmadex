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
Blender 5.2.x headless renderer for the GemmaDex assembly step sheets (docs/assembly/step_NN.png).
Invoked by `docs/tools/build_step_sheets.py`:

    blender --background --python docs/tools/render_step_3d.py -- <assembly.glb> <stl_dir> <out_dir>

Produces orthographic isometric renders on a transparent film (composited onto the cream step pages by Pillow)
with Freestyle ink outlines, clay materials for parts that are already installed, colored materials for the
parts added in each step, and the 2D projected anchor coordinates (`*_anchors.json`) used for numbered
callouts and arrows.

Inputs
  <assembly.glb>  assembled model exported by the CAD builder (hardware/cad/build_gemmadex.py), lid closed,
                  lid parts parented to `Lid_Pivot_Empty`. Object names used here: 1_Bottom_Tub_Shell ...
                  8b_PLA_Bumper_Pedestals_x4 (printed parts), HW_* (purchased hardware, e.g.
                  HW_10_MainDisplay_Waveshare35, HW_11_MemoryDisplay_Sharp4694_PCB, HW_13_Mic_INMP441,
                  HW_15_GPS_PCB, HW_7_Switch_*), UI_* (screen glass) and Ref_* (reference volumes).
  <stl_dir>       hardware/stl (print-oriented shipped STLs). The hinge parts (07a/07b) are always taken from
                  these STLs and placed into the assembly, so the renders show the shipped hinge.
"""
import json
import math
import os
import sys

import bpy
import mathutils
from bpy_extras.object_utils import world_to_camera_view


def parse_cli():
    argv = sys.argv
    if "--" not in argv:
        raise SystemExit("Usage: blender --background --python render_step_3d.py -- <glb_path> <stl_dir> <out_dir>")
    args = argv[argv.index("--") + 1:]
    return args[0], args[1], args[2]


def srgb_to_linear(c):
    return pow(c / 255.0, 2.2)


def hex_rgba(hx, alpha=1.0):
    hx = hx.lstrip("#")
    r, g, b = int(hx[0:2], 16), int(hx[2:4], 16), int(hx[4:6], 16)
    return (srgb_to_linear(r), srgb_to_linear(g), srgb_to_linear(b), alpha)


def make_mat(name, hx, roughness=0.46, metallic=0.0, alpha=1.0):
    m = bpy.data.materials.get(name) or bpy.data.materials.new(name)
    m.use_nodes = True
    nt = m.node_tree
    bsdf = next((n for n in nt.nodes if n.type == "BSDF_PRINCIPLED"), None)
    if not bsdf:
        nt.nodes.clear()
        out = nt.nodes.new("ShaderNodeOutputMaterial")
        bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
        nt.links.new(bsdf.outputs[0], out.inputs[0])
    bsdf.inputs["Base Color"].default_value = hex_rgba(hx, 1.0)
    bsdf.inputs["Roughness"].default_value = roughness
    bsdf.inputs["Metallic"].default_value = metallic
    if alpha < 0.999:
        if "Alpha" in bsdf.inputs:
            bsdf.inputs["Alpha"].default_value = alpha
        if hasattr(m, "blend_method"):
            m.blend_method = "BLEND"
    return m


def setup_studio(sc, no_fs_col):
    sc.render.engine = "BLENDER_EEVEE"
    sc.render.film_transparent = True
    sc.render.image_settings.file_format = "PNG"
    sc.render.image_settings.color_mode = "RGBA"
    if hasattr(sc.view_settings, "view_transform"):
        try:
            sc.view_settings.view_transform = "Standard"
        except Exception:
            pass

    sc.render.use_freestyle = True
    sc.render.line_thickness = 1.15
    for vl in sc.view_layers:
        vl.use_freestyle = True
        while vl.freestyle_settings.linesets:
            vl.freestyle_settings.linesets.remove(vl.freestyle_settings.linesets[0])
        ls = vl.freestyle_settings.linesets.new("STEP_Ink")
        lst = bpy.data.linestyles.new("STEP_Style")
        lst.color = (0.13, 0.12, 0.10)
        lst.thickness = 1.30
        ls.linestyle = lst
        ls.select_silhouette = True
        ls.select_border = True
        ls.select_crease = True
        vl.freestyle_settings.crease_angle = math.radians(62.0)
        if no_fs_col is not None:
            ls.select_by_collection = True
            ls.collection = no_fs_col
            ls.collection_negation = "EXCLUSIVE"

    for nm, energy, rot in [
        ("STEP_Key", 2.85, (0.68, 0.18, 0.58)),
        ("STEP_Fill", 1.35, (0.95, -0.45, -0.75)),
        ("STEP_Rim", 1.05, (-0.55, 0.45, 2.45)),
        ("STEP_Top", 0.75, (0.05, 0.05, 0.0)),
    ]:
        ld = bpy.data.lights.new(nm, type="SUN")
        ld.energy = energy
        lo = bpy.data.objects.new(nm, ld)
        sc.collection.objects.link(lo)
        lo.rotation_euler = rot

    w = bpy.data.worlds.new("STEP_World")
    w.use_nodes = True
    bg = w.node_tree.nodes.get("Background")
    if bg:
        bg.inputs[0].default_value = (0.95, 0.94, 0.91, 1.0)
        bg.inputs[1].default_value = 0.72
    sc.world = w

    cam_d = bpy.data.cameras.new("STEP_Cam")
    cam_d.type = "ORTHO"
    cam_d.clip_start = 0.005
    cam_d.clip_end = 10.0
    cam = bpy.data.objects.new("STEP_Cam", cam_d)
    sc.collection.objects.link(cam)
    sc.camera = cam
    return cam


def world_bbox_points(objs):
    pts = []
    for o in objs:
        if o and o.type == "MESH" and not o.hide_render:
            for c in o.bound_box:
                pts.append(o.matrix_world @ mathutils.Vector(c))
    return pts


def object_center_world(o):
    pts = [o.matrix_world @ mathutils.Vector(c) for c in o.bound_box]
    return sum(pts, mathutils.Vector((0.0, 0.0, 0.0))) / len(pts)


def frame_ortho_camera(sc, cam, view_dir, visible_objs, pad=1.22, up_hint=(0.0, 0.0, 1.0), res=(1300, 980)):
    sc.render.resolution_x, sc.render.resolution_y = res
    bpy.context.view_layer.update()
    pts = world_bbox_points(visible_objs)
    if not pts:
        return
    center = sum(pts, mathutils.Vector((0.0, 0.0, 0.0))) / len(pts)
    vdir = mathutils.Vector(view_dir).normalized()
    # Place camera along +vdir looking toward center (-vdir)
    look = (-vdir).to_track_quat("-Z", "Y")
    # Stabilize roll if needed
    cam.location = center + vdir * 1.20
    cam.rotation_euler = look.to_euler()
    bpy.context.view_layer.update()

    inv = cam.matrix_world.inverted()
    cpts = [inv @ p for p in pts]
    min_x, max_x = min(p.x for p in cpts), max(p.x for p in cpts)
    min_y, max_y = min(p.y for p in cpts), max(p.y for p in cpts)
    cx = 0.5 * (min_x + max_x)
    cy = 0.5 * (min_y + max_y)
    # Shift camera in its local XY plane so bbox is dead-center
    shift_world = cam.matrix_world.to_3x3() @ mathutils.Vector((cx, cy, 0.0))
    cam.location = cam.location + shift_world
    bpy.context.view_layer.update()

    span_x = max(max_x - min_x, 0.01)
    span_y = max(max_y - min_y, 0.01)
    aspect = res[0] / float(res[1])
    # In Blender ORTHO camera: when res_x >= res_y, ortho_scale is horizontal width
    if aspect >= 1.0:
        ortho = max(span_x, span_y * aspect) * pad
    else:
        ortho = max(span_y, span_x / aspect) * pad
    cam.data.ortho_scale = ortho
    bpy.context.view_layer.update()


def project_anchors(sc, cam, anchor_map):
    out = {}
    rx, ry = sc.render.resolution_x, sc.render.resolution_y
    for key, val in anchor_map.items():
        if isinstance(val, str):
            o = bpy.data.objects.get(val)
            if not o:
                continue
            wpt = object_center_world(o)
        elif isinstance(val, bpy.types.Object):
            wpt = object_center_world(val)
        else:
            wpt = mathutils.Vector(val)
        uv = world_to_camera_view(sc, cam, wpt)
        out[key] = [round(float(uv.x * rx), 1), round(float((1.0 - uv.y) * ry), 1)]
    return out


def find_stl(stl_dir, code):
    """Shipped STL by part code (stl_dir, then stl_dir/optional)."""
    for d in (stl_dir, os.path.join(stl_dir, "optional")):
        p = os.path.join(d, f"{code}.stl")
        if os.path.exists(p):
            return p
    return None


def _mesh_bbox(o, xmin=None, xmax=None):
    vs = [v.co for v in o.data.vertices]
    if xmin is not None:
        vs = [v for v in vs if v.x >= xmin]
    if xmax is not None:
        vs = [v for v in vs if v.x <= xmax]
    return (mathutils.Vector([min(v[i] for v in vs) for i in range(3)]),
            mathutils.Vector([max(v[i] for v in vs) for i in range(3)]))


def _fit_error(o, ref):
    """Mean distance (m) from sampled vertices of `o` to the surface of `ref` (both in the same local frame)."""
    from mathutils.bvhtree import BVHTree
    bvh = BVHTree.FromPolygons([v.co.copy() for v in ref.data.vertices], [tuple(p.vertices) for p in ref.data.polygons])
    vs = o.data.vertices
    step = max(1, len(vs) // 400)
    ds = []
    for i in range(0, len(vs), step):
        hit = bvh.find_nearest(vs[i].co)
        if hit[0] is not None:
            ds.append(hit[3])
    return sum(ds) / max(1, len(ds))


def swap_in_shipped_hinge(stl_dir):
    """Replace the assembly's hinge barrel and knuckles with the shipped print-oriented STLs.

    The STLs were rotated +-90 deg about Y for printing; each one is rotated back (the sign that best matches the
    assembly mesh is chosen automatically), aligned to the assembly part's bounding box and given the same parent.
    The 0 deg right knuckle is added as `Alt_7a_Hinge_Knuckle_Right_0deg` (hidden unless a shot asks for it).
    """
    def pick(*names):
        """First assembly object whose name is (or starts with) one of `names`, preferring exact matches."""
        for n in names:
            if n in refs:
                return refs[n], n
            o = bpy.data.objects.get(n) or next((x for x in bpy.data.objects if x.type == "MESH" and x.name.startswith(n)), None)
            if o is not None:
                return o, n
        return None, None

    # (STL code, new object name, [(assembly object name, which part of it)] in order of preference)
    jobs = [
        ("07b_hinge_lid_barrel", "7b_Hinge_LidBarrel", [("7b_Hinge_LidBarrel", "all"), ("7b_Hinge_Accent_LidBarrel", "all")]),
        ("07a_hinge_knuckle_left", "7a_Hinge_Knuckle_Left",
         [("7a_Left_Knuckle", "all"), ("7a_Hinge_BaseKnuckles", "left"), ("7a_Hinge_Accent_BaseKnuckles", "left")]),
        ("07a_hinge_knuckle_right_90deg", "7a_Hinge_Knuckle_Right",
         [("7a_Right_Knuckle_", "all"), ("7a_Hinge_BaseKnuckles", "right"), ("7a_Hinge_Accent_BaseKnuckles", "right")]),
        ("07a_hinge_knuckle_right_0deg", "Alt_7a_Hinge_Knuckle_Right_0deg",
         [("7a_Right_Knuckle_", "all"), ("7a_Hinge_BaseKnuckles", "right"), ("7a_Hinge_Accent_BaseKnuckles", "right")]),
    ]
    refs = {}
    for code, new_name, cands in jobs:
        ref, ref_name, side = None, None, "all"
        for cand, cand_side in cands:
            ref, ref_name = pick(cand)
            if ref is not None:
                side = cand_side
                break
        path = find_stl(stl_dir, code)
        if ref is None or path is None:
            print(f"[step-3d] WARNING: cannot swap {code} (ref={ref_name!r}, stl={path!r})")
            continue
        refs[ref_name] = ref
        rmin, rmax = _mesh_bbox(ref)
        if side == "left":
            rmin, rmax = _mesh_bbox(ref, xmax=0.5 * (rmin.x + rmax.x))
        elif side == "right":
            rmin, rmax = _mesh_bbox(ref, xmin=0.5 * (rmin.x + rmax.x))
        best = None
        for sign in (-1.0, 1.0):
            before = set(bpy.data.objects)
            bpy.ops.wm.stl_import(filepath=path)
            o = next(x for x in bpy.data.objects if x not in before)
            m = mathutils.Matrix.Rotation(math.radians(90.0 * sign), 4, "Y") @ mathutils.Matrix.Scale(0.001, 4)
            o.data.transform(m)
            omin, omax = _mesh_bbox(o)
            shift = mathutils.Vector((
                (rmin.x - omin.x) if side == "left" else (rmax.x - omax.x) if side == "right" else 0.5 * ((rmin.x + rmax.x) - (omin.x + omax.x)),
                0.5 * ((rmin.y + rmax.y) - (omin.y + omax.y)),
                0.5 * ((rmin.z + rmax.z) - (omin.z + omax.z)),
            ))
            o.data.transform(mathutils.Matrix.Translation(shift))
            err = _fit_error(o, ref)
            if best is None or err < best[0]:
                if best:
                    bpy.data.objects.remove(best[1], do_unlink=True)
                best = (err, o)
            else:
                bpy.data.objects.remove(o, do_unlink=True)
        err, o = best
        if not ref.name.endswith("__assembly_ref"):
            ref.name = ref.name + "__assembly_ref"
        o.name = new_name
        o.data.name = new_name
        o.parent = ref.parent
        o.matrix_parent_inverse = ref.matrix_parent_inverse.copy()
        o.location = ref.location.copy()
        o.rotation_mode = ref.rotation_mode
        o.rotation_quaternion = ref.rotation_quaternion.copy()
        o.rotation_euler = ref.rotation_euler.copy()
        for c in list(o.users_collection):
            c.objects.unlink(o)
        for c in ref.users_collection:
            c.objects.link(o)
        print(f"[step-3d] hinge: {code} -> {new_name} (mean fit error {err * 1000:.2f} mm)")
    for ref in refs.values():
        bpy.data.objects.remove(ref, do_unlink=True)
    bpy.context.view_layer.update()


def render_assembly_shots(glb_path, stl_dir, out_dir):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    sc = bpy.context.scene
    bpy.ops.import_scene.gltf(filepath=glb_path)
    swap_in_shipped_hinge(stl_dir)

    no_fs = bpy.data.collections.new("NoFreestyle")
    sc.collection.children.link(no_fs)
    for o in bpy.data.objects:
        # Exclude ultra-dense vendor Waveshare STEP mesh & fine wire tubes from Freestyle edge graph
        if o.name.startswith(("HW_10_MainDisplay", "UI_", "HW_Wire_", "HW_14m_", "HW_14n_")):
            no_fs.objects.link(o)

    cam = setup_studio(sc, no_fs)

    # Hero colorway & clay palette
    M_CLAY = make_mat("STEP_Clay", "#CBC6BC", roughness=0.72)
    M_CLAY_TERRA = make_mat("STEP_ClayTerra", "#D18D76", roughness=0.64)
    M_TERRA = make_mat("STEP_Terra", "#C25E3E", roughness=0.45)
    M_CREME = make_mat("STEP_Creme", "#F3EDE1", roughness=0.46)
    M_ESP = make_mat("STEP_Espresso", "#5B3A2B", roughness=0.44)
    M_CHAR = make_mat("STEP_Charcoal", "#36393F", roughness=0.45)
    M_RED = make_mat("STEP_BtnRed", "#DC2626", roughness=0.35)
    M_BLU = make_mat("STEP_BtnBlue", "#2563EB", roughness=0.35)
    M_YEL = make_mat("STEP_BtnYel", "#EAB308", roughness=0.35)
    M_BLK = make_mat("STEP_BtnBlk", "#1E2229", roughness=0.38)
    M_GOLD_SCREW = make_mat("STEP_ScrewSpot", "#F59E0B", roughness=0.28, metallic=0.65)
    M_RED_SCREW = make_mat("STEP_ScrewBlind", "#EF4444", roughness=0.28, metallic=0.45)
    M_RIB_DSI = make_mat("STEP_RibDSI", "#EA8A2A", roughness=0.42)
    M_RIB_CSI = make_mat("STEP_RibCSI", "#C2410C", roughness=0.42)
    M_RIB_FFC = make_mat("STEP_RibFFC", "#2563EB", roughness=0.38)

    # Save pristine transforms & materials so each shot starts clean
    all_meshes = [o for o in bpy.data.objects if o.type == "MESH"]
    orig_mats = {o.name: list(o.data.materials) for o in all_meshes}
    orig_loc = {o.name: o.location.copy() for o in bpy.data.objects}
    orig_rot_mode = {o.name: o.rotation_mode for o in bpy.data.objects}
    orig_quat = {o.name: o.rotation_quaternion.copy() for o in bpy.data.objects}
    orig_eul = {o.name: o.rotation_euler.copy() for o in bpy.data.objects}
    orig_parent = {o.name: o.parent for o in bpy.data.objects}
    orig_mw = {o.name: o.matrix_world.copy() for o in bpy.data.objects}

    piv = bpy.data.objects.get("Lid_Pivot_Empty")

    def apply_hero_colors():
        hero_map = {
            "1_Bottom_Tub_Shell": M_TERRA,
            "3_Top_Lid_Back_Shell": M_TERRA,
            "5e_UpperLeft_Pill_Cap": M_TERRA,
            "5m_Slide_Switch_Clamp": M_TERRA,
            "5n_Pill_LED_Shroud": M_TERRA,
            "6_Rear_Camera_Bezel_Ring": M_TERRA,
            "2_Upper_Control_Deck": M_CREME,
            "4_Top_Lid_Front_Bezel": M_CREME,
            "8b_PLA_Bumper_Pedestals_x4": M_CREME,
            "7a_Hinge_Knuckle_Left": M_ESP,
            "7a_Hinge_Knuckle_Right": M_ESP,
            "Alt_7a_Hinge_Knuckle_Right_0deg": M_ESP,
            "7b_Hinge_LidBarrel": M_ESP,
            "7c_Hinge_RibbonCap": M_ESP,
            "5i_Real_4Button_Cradle": M_CHAR,
            "5j_DPad_12mmSwitch_Cradle": M_CHAR,
            "5p_INMP441_Mic_Retainer": M_CHAR,
            "5a_Captive_Cross_DPad": M_CHAR,
            "5c_Action_East_Cap": M_RED,
            "5b_Action_South_Cap": M_BLU,
            "5f_Action_North_Cap": M_YEL,
            "5g_Action_West_Cap": M_BLK,
            "HW_14a_LidRibbon_WS_DSI_300mm": M_RIB_DSI,
            "HW_8c_RibbonCoil_WS_DSI_Loop": M_RIB_DSI,
            "HW_8f_BaseDrop_WS_DSI_300mm": M_RIB_DSI,
            "HW_14b_LidRibbon_Cam_CSI_300mm": M_RIB_CSI,
            "HW_8d_RibbonCoil_Cam_CSI_Loop": M_RIB_CSI,
            "HW_8g_BaseDrop_Cam_CSI_300mm": M_RIB_CSI,
            "HW_14f_LidRibbon_FFC12_250mm": M_RIB_FFC,
            "HW_8k_RibbonCoil_FFC12_Loop": M_RIB_FFC,
            "HW_8m_BaseDrop_FFC12_250mm": M_RIB_FFC,
        }
        for nm, mat in hero_map.items():
            o = bpy.data.objects.get(nm)
            if o and o.type == "MESH":
                o.data.materials.clear()
                o.data.materials.append(mat)

    def reset_scene(lid_deg=-115.0):
        for o in bpy.data.objects:
            if o.name.startswith("TMP_"):
                continue
            if o.name in orig_parent and o.parent != orig_parent[o.name]:
                o.parent = orig_parent[o.name]
            if o.name in orig_rot_mode:
                o.rotation_mode = orig_rot_mode[o.name]
                o.location = orig_loc[o.name].copy()
                o.rotation_quaternion = orig_quat[o.name].copy()
                o.rotation_euler = orig_eul[o.name].copy()
        for o in all_meshes:
            o.hide_render = True
            o.data.materials.clear()
            for m in orig_mats[o.name]:
                o.data.materials.append(m)
        apply_hero_colors()
        if piv:
            piv.rotation_mode = "QUATERNION"
            piv.rotation_quaternion = mathutils.Quaternion((1.0, 0.0, 0.0), math.radians(lid_deg))
        bpy.context.view_layer.update()

    def set_objs(names_or_prefixes, clay=False, mat_override=None):
        matched = []
        for o in all_meshes:
            hit = any(o.name == p or o.name.startswith(p) for p in names_or_prefixes)
            if hit:
                o.hide_render = False
                if mat_override is not None:
                    o.data.materials.clear()
                    o.data.materials.append(mat_override)
                elif clay:
                    o.data.materials.clear()
                    o.data.materials.append(M_CLAY)
                matched.append(o)
        return matched

    def offset_world(names_or_prefixes, dx=0.0, dy=0.0, dz=0.0):
        delta = mathutils.Vector((dx, dy, dz))
        for o in all_meshes:
            if any(o.name == p or o.name.startswith(p) for p in names_or_prefixes):
                if o.parent:
                    inv_rot = o.parent.matrix_world.to_3x3().inverted()
                    o.location = o.location + (inv_rot @ delta)
                else:
                    o.location = o.location + delta

    def save_shot(stem, view_dir, anchors, pad=1.22, res=(1320, 980)):
        vis = [o for o in all_meshes if not o.hide_render]
        frame_ortho_camera(sc, cam, view_dir, vis, pad=pad, res=res)
        png_p = os.path.join(out_dir, f"{stem}.png")
        sc.render.filepath = png_p
        bpy.ops.render.render(write_still=True)
        anc = project_anchors(sc, cam, anchors)
        with open(os.path.join(out_dir, f"{stem}_anchors.json"), "w", encoding="utf-8") as f:
            json.dump(anc, f, indent=1)
        print(f"[step-3d] rendered {stem}.png ({len(vis)} meshes)")

    PI5_ALL = [
        "HW_1_Pi5_PCB", "HW_1d_Pi5_USB3_Blue", "HW_1e_Pi5_USB2_Stack", "HW_1f_Pi5_Ethernet",
        "HW_1g_Pi5_", "HW_1h_Pi5_40Pin_GPIO_Pins", "HW_1j_Pi5_CAMDISP", "HW_1k_Pi5_CAMDISP",
    ]

    # ------------------------------------------------------------------
    # SHOT 01: Step 13 — Pi 5 + Active Cooler + microSD + FIT Plus
    # ------------------------------------------------------------------
    reset_scene(-115.0)
    set_objs(["1_Bottom_Tub_Shell"], clay=True)
    offset_world(["1_Bottom_Tub_Shell"], dz=-0.012)
    set_objs(PI5_ALL + ["HW_1b_Pi5_ActiveCooler", "HW_1c_Pi5_CoolerFan", "HW_1m_Pi5_InsertedMicroSD", "Ref_Samsung_FitPlus"])
    offset_world(["HW_1b_Pi5_ActiveCooler", "HW_1c_Pi5_CoolerFan"], dz=0.022)
    offset_world(["HW_1m_Pi5_InsertedMicroSD"], dx=-0.016)
    offset_world(["Ref_Samsung_FitPlus"], dx=0.018)
    save_shot(
        "raw_01_pi5_prep",
        view_dir=(0.42, -0.68, 0.72),
        anchors={
            "cooler": "HW_1b_Pi5_ActiveCooler",
            "pi_pcb": "HW_1_Pi5_PCB",
            "gpio": "HW_1h_Pi5_40Pin_GPIO_Pins",
            "microsd": "HW_1m_Pi5_InsertedMicroSD",
            "fitplus": "Ref_Samsung_FitPlus",
            "usb3": "HW_1d_Pi5_USB3_Blue",
            "tub": "1_Bottom_Tub_Shell",
        },
        pad=1.24,
        res=(1360, 960),
    )

    # ------------------------------------------------------------------
    # SHOT 02: Step 14 — Bench Bring-Up (Pi 5 + Waveshare 3.5" + Cam 3)
    # ------------------------------------------------------------------
    reset_scene(-115.0)
    set_objs(PI5_ALL + ["HW_1b_Pi5_ActiveCooler", "HW_1c_Pi5_CoolerFan", "HW_1m_Pi5_InsertedMicroSD", "Ref_Samsung_FitPlus"])
    set_objs(["HW_10_MainDisplay_Waveshare35", "UI_MainDisplay_", "HW_12_Cam3_"])
    # Bring screen & camera down beside the Pi 5 like a clean desk bench setup
    offset_world(["HW_10_MainDisplay_Waveshare35", "UI_MainDisplay_"], dx=-0.052, dy=-0.135, dz=-0.072)
    offset_world(["HW_12_Cam3_"], dx=0.042, dy=-0.165, dz=-0.105)
    save_shot(
        "raw_02_bench_ribbons",
        view_dir=(0.35, -0.72, 0.68),
        anchors={
            "pi": "HW_1_Pi5_PCB",
            "mipi0": "HW_1k_Pi5_CAMDISP0_CSI_Conn",   # east slot, nearer Ethernet: camera
            "mipi1": "HW_1j_Pi5_CAMDISP1_DSI_Conn",   # west slot, nearer micro-HDMI: main display
            "screen": "HW_10_MainDisplay_Waveshare35",
            "cam3": "HW_12_Cam3_PCB",
        },
        pad=1.24,
        res=(1360, 960),
    )

    # ------------------------------------------------------------------
    # SHOT 06: Step 07 — 180° Open Clamshell 3D Ribbon & Harness X-Ray
    # ------------------------------------------------------------------
    reset_scene(-180.0)
    set_objs(["1_Bottom_Tub_Shell", "3_Top_Lid_Back_Shell", "7a_Hinge_", "7b_Hinge_"], clay=True)
    set_objs(PI5_ALL + ["HW_2_Battery_Adafruit5035", "HW_3_Boost_Pololu_U3V70F5", "HW_12_Cam3_", "HW_13_Mic_INMP441"], clay=True)
    set_objs([
        "Ref_FFC_Conv_Base", "Ref_FFC_Conv_Lid",
        "HW_14a_LidRibbon_WS_DSI_300mm", "HW_8c_RibbonCoil_WS_DSI_Loop", "HW_8f_BaseDrop_WS_DSI_300mm",
        "HW_14b_LidRibbon_Cam_CSI_300mm", "HW_8d_RibbonCoil_Cam_CSI_Loop", "HW_8g_BaseDrop_Cam_CSI_300mm",
        "HW_14f_LidRibbon_FFC12_250mm", "HW_8k_RibbonCoil_FFC12_Loop", "HW_8m_BaseDrop_FFC12_250mm",
        "HW_14m_LidWire_INMP441_6wire", "HW_14n_LidWire_Sharp_",
        "HW_Wire_BaseConv_To_GPIO_", "HW_Wire_Pololu", "HW_Wire_Buttons_To_GPIO",
    ])
    save_shot(
        "raw_06_open_routing_3d",
        view_dir=(0.24, -0.32, 0.92),
        anchors={
            "dsi_lid": "HW_14a_LidRibbon_WS_DSI_300mm",
            "csi_lid": "HW_14b_LidRibbon_Cam_CSI_300mm",
            "ffc_lid": "HW_14f_LidRibbon_FFC12_250mm",
            "conv_lid": "Ref_FFC_Conv_Lid",
            "conv_base": "Ref_FFC_Conv_Base",
            "mic_wire": "HW_14m_LidWire_INMP441_6wire",
            "pi": "HW_1_Pi5_PCB",
        },
        pad=1.18,
        res=(960, 1180),
    )

    # ------------------------------------------------------------------
    # SHOT 07: (spare) Switch Cradles 5i & 5j + QTEATAK Switches & Caps
    # ------------------------------------------------------------------
    reset_scene(-115.0)
    # Flip deck + buttons 180 deg around Y so we see the underside L-post cradles cleanly!
    deck_grp = [
        "2_Upper_Control_Deck", "5a_Captive_Cross_DPad",
        "5b_Action_South_Cap", "5c_Action_East_Cap", "5f_Action_North_Cap", "5g_Action_West_Cap",
        "5i_Real_4Button_Cradle", "5j_DPad_12mmSwitch_Cradle",
        "HW_7_Switch_BTN_EAST", "HW_7_Switch_BTN_SOUTH", "HW_7_Switch_BTN_NORTH", "HW_7_Switch_BTN_WEST",
        "HW_7_Switch_DPAD_UP", "HW_7_Switch_DPAD_DOWN", "HW_7_Switch_DPAD_LEFT", "HW_7_Switch_DPAD_RIGHT",
        "HW_Screw_DPadSub_M25_0", "HW_Screw_DPadSub_M25_1", "HW_Screw_DPadSub_M25_2", "HW_Screw_DPadSub_M25_3",
        "HW_Screw_ActSub_M25_0", "HW_Screw_ActSub_M25_1", "HW_Screw_ActSub_M25_2", "HW_Screw_ActSub_M25_3",
    ]
    tmp_deck = bpy.data.objects.new("TMP_DeckFlip", None)
    sc.collection.objects.link(tmp_deck)
    tmp_deck.location = (0.0, -0.02, 0.025)
    bpy.context.view_layer.update()
    set_objs(["2_Upper_Control_Deck"], clay=True)
    set_objs([x for x in deck_grp if x != "2_Upper_Control_Deck"])
    set_objs(["HW_Screw_DPadSub_", "HW_Screw_ActSub_"], mat_override=M_GOLD_SCREW)
    for o in [bpy.data.objects.get(n) for n in deck_grp if bpy.data.objects.get(n)]:
        mw = o.matrix_world.copy()
        o.parent = tmp_deck
        o.matrix_parent_inverse = tmp_deck.matrix_world.inverted()
        o.matrix_world = mw
    tmp_deck.rotation_euler = (0.0, math.pi, 0.0)
    bpy.context.view_layer.update()
    # Explode cradles & switches slightly UP (+Z in world = away from upside-down deck)
    offset_world(["5i_Real_4Button_Cradle", "5j_DPad_12mmSwitch_Cradle"], dz=0.016)
    offset_world(["HW_7_Switch_"], dz=0.032)
    offset_world(["HW_Screw_DPadSub_", "HW_Screw_ActSub_"], dz=0.044)
    save_shot(
        "raw_07_cradles_3d",
        view_dir=(0.30, -0.62, 0.74),
        anchors={
            "cradle_5j": "5j_DPad_12mmSwitch_Cradle",
            "cradle_5i": "5i_Real_4Button_Cradle",
            "sw_left": "HW_7_Switch_DPAD_LEFT",
            "sw_east": "HW_7_Switch_BTN_EAST",
            "dpad": "5a_Captive_Cross_DPad",
            "deck": "2_Upper_Control_Deck",
        },
        pad=1.22,
        res=(1020, 960),
    )
    for o in list(tmp_deck.children):
        o.parent = None
    bpy.data.objects.remove(tmp_deck, do_unlink=True)

    # ------------------------------------------------------------------
    # SHOT 10A: Step 08 Panel A — Pack Lower Tub (Clay Tub + Vivid Parts)
    # ------------------------------------------------------------------
    reset_scene(-115.0)
    set_objs(["1_Bottom_Tub_Shell"], clay=True)
    set_objs(
        PI5_ALL + [
            "HW_1b_Pi5_ActiveCooler", "HW_1c_Pi5_CoolerFan",
            "HW_1m_Pi5_InsertedMicroSD", "Ref_Samsung_FitPlus",
            "HW_2_Battery_Adafruit5035", "HW_3_Boost_Pololu_U3V70F5",
            "HW_5_SlideSwitch_805", "5m_Slide_Switch_Clamp",
            "HW_9_WAGO221_", "HW_9_WAGOLever_",
        ]
    )
    set_objs(["HW_Screw_Pi5_M25_", "HW_Screw_Pololu_M2_", "HW_Screw_SwClamp_M25"], mat_override=M_GOLD_SCREW)
    offset_world(["5m_Slide_Switch_Clamp"], dz=0.012)
    offset_world(["HW_Screw_SwClamp_M25", "HW_Screw_Pololu_M2_", "HW_Screw_Pi5_M25_"], dz=0.022)
    save_shot(
        "raw_10a_pack_tub",
        view_dir=(0.34, -0.56, 0.80),
        anchors={
            "pi": "HW_1_Pi5_PCB",
            "fitplus": "Ref_Samsung_FitPlus",
            "microsd": "HW_1m_Pi5_InsertedMicroSD",
            "batt": "HW_2_Battery_Adafruit5035",
            "wago_l": "HW_9_WAGO221_0",
            "wago_r": "HW_9_WAGO221_1",
            "pololu": "HW_3_Boost_Pololu_U3V70F5",
            "sw_clamp": "5m_Slide_Switch_Clamp",
        },
        pad=1.22,
        res=(1140, 1020),
    )

    # ------------------------------------------------------------------
    # SHOT 10B: Step 08 Panel B — Populate Control Deck Underside
    # ------------------------------------------------------------------
    reset_scene(-115.0)
    deck_all = [
        "2_Upper_Control_Deck", "5a_Captive_Cross_DPad",
        "5b_Action_South_Cap", "5c_Action_East_Cap", "5f_Action_North_Cap", "5g_Action_West_Cap",
        "5e_UpperLeft_Pill_Cap", "5n_Pill_LED_Shroud",
        "5i_Real_4Button_Cradle", "5j_DPad_12mmSwitch_Cradle", "5k_NeoPixel_Jewel_Diffuser",
        "HW_4_Charger_Adafruit4755", "HW_6_Speaker_Adafruit3885", "HW_6b_Speaker_AcousticMesh",
        "HW_7_Switch_BTN_EAST", "HW_7_Switch_BTN_SOUTH", "HW_7_Switch_BTN_NORTH", "HW_7_Switch_BTN_WEST",
        "HW_7_Switch_DPAD_UP", "HW_7_Switch_DPAD_DOWN", "HW_7_Switch_DPAD_LEFT", "HW_7_Switch_DPAD_RIGHT",
        "HW_15_GPS_PCB", "HW_15b_GPS_CeramicPatchAntenna", "HW_16_NeoPixel_Jewel_2226",
        "HW_Screw_PillSub_M25_N", "HW_Screw_PillSub_M25_W",
        "HW_Screw_DPadSub_M25_0", "HW_Screw_DPadSub_M25_1", "HW_Screw_DPadSub_M25_2", "HW_Screw_DPadSub_M25_3",
        "HW_Screw_ActSub_M25_0", "HW_Screw_ActSub_M25_1", "HW_Screw_ActSub_M25_2", "HW_Screw_ActSub_M25_3",
        "HW_Screw_Spk3885_M2_0", "HW_Screw_Spk3885_M2_1", "HW_Screw_Spk3885_M2_2", "HW_Screw_Spk3885_M2_3",
        "HW_Screw_Chg4755_M25_0_0", "HW_Screw_Chg4755_M25_0_1", "HW_Screw_Chg4755_M25_1_0", "HW_Screw_Chg4755_M25_1_1",
    ]
    tmp_d2 = bpy.data.objects.new("TMP_DeckFlip2", None)
    sc.collection.objects.link(tmp_d2)
    tmp_d2.location = (0.0, 0.0, 0.022)
    bpy.context.view_layer.update()
    set_objs(["2_Upper_Control_Deck"], clay=True)
    set_objs([x for x in deck_all if x != "2_Upper_Control_Deck"])
    set_objs(["HW_Screw_PillSub_", "HW_Screw_DPadSub_", "HW_Screw_ActSub_", "HW_Screw_Spk3885_", "HW_Screw_Chg4755_"], mat_override=M_GOLD_SCREW)
    for o in [bpy.data.objects.get(n) for n in deck_all if bpy.data.objects.get(n)]:
        mw = o.matrix_world.copy()
        o.parent = tmp_d2
        o.matrix_parent_inverse = tmp_d2.matrix_world.inverted()
        o.matrix_world = mw
    tmp_d2.rotation_euler = (0.0, math.pi, 0.0)
    bpy.context.view_layer.update()
    offset_world(["HW_Screw_PillSub_", "HW_Screw_DPadSub_", "HW_Screw_ActSub_", "HW_Screw_Spk3885_", "HW_Screw_Chg4755_"], dz=0.018)
    save_shot(
        "raw_10b_pack_deck",
        view_dir=(0.30, -0.54, 0.82),
        anchors={
            "pill_5n": "5n_Pill_LED_Shroud",
            "dpad_5j": "5j_DPad_12mmSwitch_Cradle",
            "action_5i": "5i_Real_4Button_Cradle",
            "spk": "HW_6_Speaker_Adafruit3885",
            "chg": "HW_4_Charger_Adafruit4755",
            "gps_patch": "HW_15b_GPS_CeramicPatchAntenna",
        },
        pad=1.22,
        res=(1140, 1020),
    )
    for o in list(tmp_d2.children):
        o.parent = None
    bpy.data.objects.remove(tmp_d2, do_unlink=True)

    # ------------------------------------------------------------------
    # SHOT 12A: Step 09 Panel A — Camera Ring FIRST + Blind M2x4 + Mic 5p
    # ------------------------------------------------------------------
    reset_scene(-180.0)
    set_objs(["3_Top_Lid_Back_Shell"], clay=True)
    set_objs([
        "6_Rear_Camera_Bezel_Ring",
        "HW_12_Cam3_PCB", "HW_12b_Cam3_ZIF", "HW_12c_Cam3_VCM", "HW_12d_Cam3_LensGlass", "HW_12e_Cam3_Pupil", "HW_12f_Cam3_SensorFlexTail",
        "HW_13_Mic_INMP441", "HW_13b_Mic_AcousticMesh", "5p_INMP441_Mic_Retainer", "5d_Rear_Pill_Diffuser",
        "Ref_FFC_Conv_Lid", "HW_14m_LidWire_INMP441_6wire",
    ])
    set_objs(["HW_Screw_Cam3_M2_"], mat_override=M_RED_SCREW)
    set_objs(["HW_Screw_Mic_M25_"], mat_override=M_GOLD_SCREW)
    # Explode strictly in assembly order along +Z (into the open lid shell): Ring 6 FIRST, then Cam 3, then 4x M2x4!
    offset_world(["6_Rear_Camera_Bezel_Ring"], dz=0.018)
    offset_world(["HW_12_Cam3_", "HW_12b_", "HW_12c_", "HW_12d_", "HW_12e_", "HW_12f_"], dz=0.042)
    offset_world(["HW_Screw_Cam3_M2_"], dz=0.062)
    offset_world(["HW_13_Mic_INMP441", "HW_13b_Mic_AcousticMesh"], dz=0.014)
    offset_world(["5p_INMP441_Mic_Retainer"], dz=0.030)
    offset_world(["HW_Screw_Mic_M25_"], dz=0.046)
    save_shot(
        "raw_12a_lid_cam_mic",
        view_dir=(0.40, -0.58, 0.72),
        anchors={
            "lid_shell": "3_Top_Lid_Back_Shell",
            "cam_ring": "6_Rear_Camera_Bezel_Ring",
            "cam_pcb": "HW_12_Cam3_PCB",
            "cam_screw": "HW_Screw_Cam3_M2_1_0",
            "mic": "HW_13_Mic_INMP441",
            "mic_ret": "5p_INMP441_Mic_Retainer",
            "lid_conv": "Ref_FFC_Conv_Lid",
            "diffuser_5d": "5d_Rear_Pill_Diffuser",
        },
        pad=1.22,
        res=(1140, 1020),
    )

    # ------------------------------------------------------------------
    # SHOT 12B: Step 09 Panel B — Outside->In Waveshare Screws + Sharp Bezel + Ribbons
    # ------------------------------------------------------------------
    reset_scene(-180.0)
    set_objs(["3_Top_Lid_Back_Shell"], clay=True)
    set_objs([
        "HW_10_MainDisplay_Waveshare35", "UI_MainDisplay_Glass",
        "Ref_FFC_Conv_Lid",
        "HW_14a_LidRibbon_WS_DSI_300mm", "HW_14b_LidRibbon_Cam_CSI_300mm", "HW_14f_LidRibbon_FFC12_250mm",
        "4_Top_Lid_Front_Bezel", "HW_11_MemoryDisplay_Sharp4694_PCB", "UI_MemoryDisplay_SilverLCD", "8b_PLA_Bumper_Pedestals_x4",
    ])
    set_objs(["HW_Screw_WSRear_M25_", "HW_Screw_Sharp_M25_"], mat_override=M_GOLD_SCREW)
    # At -180 deg, outer lid roof faces DOWN (-Z), inner screens face UP (+Z):
    # Explode 3x Waveshare screws BELOW the lid (-Z) pointing UP (OUTSIDE -> IN!), and lift bezel + Sharp above (+Z)
    offset_world(["HW_Screw_WSRear_M25_"], dz=-0.022)
    offset_world(["HW_10_MainDisplay_Waveshare35", "UI_MainDisplay_Glass"], dz=0.016)
    offset_world(["4_Top_Lid_Front_Bezel", "HW_11_MemoryDisplay_Sharp4694_PCB", "UI_MemoryDisplay_SilverLCD", "8b_PLA_Bumper_Pedestals_x4", "HW_Screw_Sharp_M25_"], dz=0.048)
    save_shot(
        "raw_12b_lid_screens_ribbons",
        view_dir=(0.44, -0.62, 0.56),
        anchors={
            "ws_screen": "HW_10_MainDisplay_Waveshare35",
            "ws_screw_rear": "HW_Screw_WSRear_M25_1_1",
            "dsi_rib": "HW_14a_LidRibbon_WS_DSI_300mm",
            "csi_rib": "HW_14b_LidRibbon_Cam_CSI_300mm",
            "ffc_rib": "HW_14f_LidRibbon_FFC12_250mm",
            "bezel_4": "4_Top_Lid_Front_Bezel",
            "sharp": "HW_11_MemoryDisplay_Sharp4694_PCB",
        },
        pad=1.22,
        res=(1140, 1020),
    )

    # ------------------------------------------------------------------
    # SHOT 12C: Step 09 Inset — Rear Lid Outside->In 4x M2.5x5 Screws + Unbroken Cam Skin
    # ------------------------------------------------------------------
    reset_scene(0.0)
    set_objs(["3_Top_Lid_Back_Shell"], mat_override=M_CLAY_TERRA)
    set_objs(["6_Rear_Camera_Bezel_Ring", "HW_12d_Cam3_LensGlass", "HW_12e_Cam3_Pupil", "5d_Rear_Pill_Diffuser"])
    set_objs(["HW_Screw_WSRear_M25_"], mat_override=M_GOLD_SCREW)
    offset_world(["HW_Screw_WSRear_M25_"], dz=0.024)
    save_shot(
        "raw_12c_ws_rear_screws",
        view_dir=(0.35, -0.55, 0.76),
        anchors={
            "ws_s0": "HW_Screw_WSRear_M25_0_0",
            "ws_s1": "HW_Screw_WSRear_M25_0_1",
            "ws_s2": "HW_Screw_WSRear_M25_1_1",
            "ws_s3": "HW_Screw_WSRear_M25_1_0",
            "cam_lens": "HW_12d_Cam3_LensGlass",
            "lid_back": "3_Top_Lid_Back_Shell",
        },
        pad=1.18,
        res=(720, 620),
    )

    # ------------------------------------------------------------------
    # SHOT 13A: Step 10 Panel A — Exploded click hinge (7b barrel with built-in stop, 7a knuckles, cartridge, sleeve)
    # ------------------------------------------------------------------
    reset_scene(-115.0)
    set_objs([
        "7a_Hinge_Knuckle_Left", "7a_Hinge_Knuckle_Right", "Alt_7a_Hinge_Knuckle_Right_0deg", "7b_Hinge_LidBarrel",
        "HW_HingeCartridge_Body", "HW_HingeCartridge_KeyBlock", "HW_HingeSleeve_Split",
    ])
    set_objs(["HW_Screw_BaseHinge_M25_", "HW_Screw_LidHinge_M25_"], mat_override=M_GOLD_SCREW)
    # Explode axially along X so the cartridge, key block and split sleeve are legible.
    offset_world(["HW_HingeCartridge_Body"], dx=0.022)
    offset_world(["HW_HingeCartridge_KeyBlock"], dx=0.036)
    offset_world(["HW_HingeSleeve_Split"], dx=-0.022)
    offset_world(["7a_Hinge_Knuckle_Left", "7a_Hinge_Knuckle_Right"], dz=-0.016)
    # The 0 deg alternative sits below its 90 deg twin so both clock variants are visible.
    offset_world(["Alt_7a_Hinge_Knuckle_Right_0deg"], dx=0.004, dy=-0.010, dz=-0.044)
    offset_world(["HW_Screw_BaseHinge_M25_"], dz=0.018)
    offset_world(["HW_Screw_LidHinge_M25_"], dy=0.016, dz=0.016)
    save_shot(
        "raw_13a_click_hinge_exploded",
        view_dir=(0.28, -0.78, 0.56),
        anchors={
            "barrel_7b": "7b_Hinge_LidBarrel",
            "cart_body": "HW_HingeCartridge_Body",
            "key_block": "HW_HingeCartridge_KeyBlock",
            "sleeve_split": "HW_HingeSleeve_Split",
            "knuckle_l": "7a_Hinge_Knuckle_Left",
            "knuckle_r": "7a_Hinge_Knuckle_Right",
            "knuckle_r0": "Alt_7a_Hinge_Knuckle_Right_0deg",
            "screw_7a": "HW_Screw_BaseHinge_M25_R",
            "screw_7b": "HW_Screw_LidHinge_M25_R",
        },
        pad=1.25,
        res=(1140, 1020),
    )

    # ------------------------------------------------------------------
    # SHOT 13B: Step 10 Panel B — 7c ribbon cap + flush snap-fit closure
    # ------------------------------------------------------------------
    reset_scene(-115.0)
    set_objs(["1_Bottom_Tub_Shell", "3_Top_Lid_Back_Shell"], mat_override=M_CLAY_TERRA)
    set_objs([
        "2_Upper_Control_Deck", "4_Top_Lid_Front_Bezel",
        "5a_Captive_Cross_DPad", "5b_Action_South_Cap", "5c_Action_East_Cap", "5f_Action_North_Cap", "5g_Action_West_Cap",
        "5e_UpperLeft_Pill_Cap",
        "7a_Hinge_Knuckle_Left", "7a_Hinge_Knuckle_Right", "7b_Hinge_LidBarrel", "7c_Hinge_RibbonCap",
        "HW_8c_RibbonCoil_WS_DSI_Loop", "HW_8d_RibbonCoil_Cam_CSI_Loop", "HW_8k_RibbonCoil_FFC12_Loop",
        "UI_MainDisplay_Glass", "UI_MemoryDisplay_SilverLCD",
    ])
    set_objs(["HW_Screw_HingeCap_M2_"], mat_override=M_GOLD_SCREW)
    # Slightly lift 2_Deck, 4_Bezel, and pull 7c forward (-Y) so snap-fit closure & 7c attachment read instantly
    offset_world(["7c_Hinge_RibbonCap"], dy=-0.022)
    offset_world(["HW_Screw_HingeCap_M2_"], dy=-0.036)
    offset_world(["2_Upper_Control_Deck", "5a_Captive_Cross_DPad", "5b_Action_South_Cap", "5c_Action_East_Cap", "5f_Action_North_Cap", "5g_Action_West_Cap", "5e_UpperLeft_Pill_Cap"], dz=0.014)
    offset_world(["4_Top_Lid_Front_Bezel"], dy=-0.014, dz=0.008)
    save_shot(
        "raw_13b_ribbon_cap_and_snap_close",
        view_dir=(0.46, -0.68, 0.56),
        anchors={
            "cap_7c": "7c_Hinge_RibbonCap",
            "screw_7c": "HW_Screw_HingeCap_M2_R",
            "deck_2": "2_Upper_Control_Deck",
            "tub_1": "1_Bottom_Tub_Shell",
            "bezel_4": "4_Top_Lid_Front_Bezel",
            "lid_3": "3_Top_Lid_Back_Shell",
        },
        pad=1.20,
        res=(1140, 1020),
    )


def import_stl_mesh(filepath, name):
    before = set(bpy.data.objects)
    if hasattr(bpy.ops.wm, "stl_import"):
        bpy.ops.wm.stl_import(filepath=filepath)
    else:
        bpy.ops.import_mesh.stl(filepath=filepath)
    added = [o for o in bpy.data.objects if o not in before and o.type == "MESH"]
    if not added:
        return None
    obj = added[0]
    obj.name = name
    # Scale STL mm -> meters if bbox > 2.0
    pts = [mathutils.Vector(c) for c in obj.bound_box]
    span = max(max(p[i] for p in pts) - min(p[i] for p in pts) for i in range(3))
    if span > 1.5:
        obj.scale = (0.001, 0.001, 0.001)
    bpy.context.view_layer.update()
    # Center XY at 0 and sit Zmin on 0
    wpts = [obj.matrix_world @ mathutils.Vector(c) for c in obj.bound_box]
    cx = 0.5 * (min(p.x for p in wpts) + max(p.x for p in wpts))
    cy = 0.5 * (min(p.y for p in wpts) + max(p.y for p in wpts))
    z0 = min(p.z for p in wpts)
    obj.location = (obj.location.x - cx, obj.location.y - cy, obj.location.z - z0)
    bpy.context.view_layer.update()
    return obj


def render_stl_plates(stl_dir, out_dir):
    """Isometric build-plate views (Original Prusa MK4 bed) from the shipped print-oriented STLs."""
    # (stem, filament hex, bed size m, [(part code, x, y)], {part code: brim halo radius m}, bed hex)
    plates_cfg = [
        (
            "raw_03_plate1", "#C25E3E", (0.250, 0.210),
            [
                ("01_bottom_tub_shell", -0.060, 0.020),
                ("03_lid_back_shell", 0.058, 0.022),
                ("06_camera_ring", -0.060, -0.078),
                ("05n_pill_led_shroud", -0.010, -0.078),
                ("05e_pill_button_cap", 0.035, -0.078),
                ("05m_slide_switch_clamp", 0.075, -0.078),
            ],
            {},
        ),
        (
            "raw_04_plate2", "#F3EDE1", (0.250, 0.210),
            [
                ("02_upper_control_deck", -0.060, 0.018),
                ("04_lid_front_bezel", 0.058, 0.020),
                ("08b_bumper_pedestals_x4", -0.045, -0.080),
                ("05k_light_diffuser", 0.038, -0.080),
                ("05d_rear_led_diffuser", 0.078, -0.080),
            ],
            {},
        ),
        (
            "raw_05a_plate3", "#5B3A2B", (0.180, 0.140),
            [
                ("07b_hinge_lid_barrel", -0.055, 0.020),
                ("07a_hinge_knuckle_left", -0.005, 0.030),
                ("07a_hinge_knuckle_right_0deg", 0.030, 0.030),
                ("07a_hinge_knuckle_right_90deg", 0.065, 0.030),
                ("07c_hinge_ribbon_cap", 0.025, -0.035),
            ],
            {"07b_hinge_lid_barrel": 0.0165},
        ),
        (
            "raw_05b_plate4", "#3A3D42", (0.180, 0.140),
            [
                ("05a_dpad", -0.055, 0.030),
                ("05j_dpad_switch_cradle", 0.000, 0.030),
                ("05i_action_switch_cradle", 0.055, 0.030),
                ("05s_button_shims", -0.030, -0.035),
                ("05p_mic_retainer", 0.035, -0.035),
            ],
            {},
            "#A9AEB5",  # light bed so the Charcoal parts read
        ),
    ]

    for stem, hx, (bw, bd), items, brims, *bed_hex in plates_cfg:
        bpy.ops.wm.read_factory_settings(use_empty=True)
        sc = bpy.context.scene
        cam = setup_studio(sc, None)
        M_BED = make_mat("PEI_Bed", bed_hex[0] if bed_hex else "#262A32", roughness=0.68, metallic=0.15)
        M_GRID = make_mat("PEI_Border", "#475569", roughness=0.55)
        M_PART = make_mat("Spool_Mat", hx, roughness=0.43)
        M_BRIM = make_mat("Brim_Halo", "#F59E0B", roughness=0.35)

        bpy.ops.mesh.primitive_cube_add(size=1.0, location=(0.0, 0.0, -0.0018))
        bed = bpy.context.active_object
        bed.name = "Prusa_Bed"
        bed.scale = (bw, bd, 0.0032)
        bed.data.materials.append(M_BED)

        bpy.ops.mesh.primitive_cube_add(size=1.0, location=(0.0, -bd * 0.5 - 0.005, -0.0018))
        tab = bpy.context.active_object
        tab.name = "Prusa_FrontTab"
        tab.scale = (0.065, 0.010, 0.0032)
        tab.data.materials.append(M_GRID)

        anchors = {}
        for code, px, py in items:
            sp = find_stl(stl_dir, code)
            if not sp:
                print(f"[step-3d] WARNING: missing STL {code}")
                continue
            o = import_stl_mesh(sp, f"Part_{code}")
            if not o:
                continue
            o.data.materials.clear()
            o.data.materials.append(M_PART)
            if code == "08b_bumper_pedestals_x4":
                bpy.ops.object.select_all(action="DESELECT")
                o.select_set(True)
                bpy.context.view_layer.objects.active = o
                bpy.ops.mesh.separate(type="LOOSE")
                loose = sorted(bpy.context.selected_objects, key=lambda x: x.name)
                for li, lo_obj in enumerate(loose):
                    wpts = [lo_obj.matrix_world @ mathutils.Vector(c) for c in lo_obj.bound_box]
                    lcx = 0.5 * (min(p.x for p in wpts) + max(p.x for p in wpts))
                    lcy = 0.5 * (min(p.y for p in wpts) + max(p.y for p in wpts))
                    lz0 = min(p.z for p in wpts)
                    lo_obj.location = (lo_obj.location.x - lcx + (-0.090 + li * 0.022), lo_obj.location.y - lcy + py, lo_obj.location.z - lz0)
                bpy.context.view_layer.update()
                anchors[code] = loose[1] if len(loose) > 1 else loose[0]
                continue
            o.location = (o.location.x + px, o.location.y + py, o.location.z)
            bpy.context.view_layer.update()
            anchors[code] = o
            if code in brims:
                bpy.ops.mesh.primitive_cylinder_add(radius=brims[code], depth=0.0008, location=(px, py, 0.0004))
                br = bpy.context.active_object
                br.name = f"Brim_{code}"
                br.data.materials.append(M_BRIM)
                anchors[f"brim_{code}"] = br

        res = (1280, 940) if stem in ("raw_03_plate1", "raw_04_plate2") else (1160, 940)
        vis = [o for o in bpy.data.objects if o.type == "MESH" and not o.hide_render]
        frame_ortho_camera(sc, cam, (0.28, -0.68, 0.74), vis, pad=1.18, res=res)
        sc.render.filepath = os.path.join(out_dir, f"{stem}.png")
        bpy.ops.render.render(write_still=True)
        anc = project_anchors(sc, cam, anchors)
        with open(os.path.join(out_dir, f"{stem}_anchors.json"), "w", encoding="utf-8") as f:
            json.dump(anc, f, indent=1)
        print(f"[step-3d] rendered plate {stem}.png")


if __name__ == "__main__":
    glb_p, stl_d, out_d = parse_cli()
    os.makedirs(out_d, exist_ok=True)
    render_assembly_shots(glb_p, stl_d, out_d)
    render_stl_plates(stl_d, out_d)
