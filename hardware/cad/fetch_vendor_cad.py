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
"""Where to get the vendor 3D models that are NOT shipped with this repository, and how to install them.

The Pololu and Waveshare models are published by their vendors for customers' design use, without a licence
that allows redistribution, so each builder downloads them directly from the vendor. They are optional: they
only make the electronics in the assembly / glTF look real. Without them build_gemmadex.py drops in dimensioned
placeholder boxes, and every printed part (STL) comes out exactly the same.

Usage (plain Python 3, from the repository root):
    python3 hardware/cad/fetch_vendor_cad.py            # list the models, the vendor pages and what is installed
    python3 hardware/cad/fetch_vendor_cad.py --convert DOWNLOADED.step hardware/cad/vendor/pololu_u3v70x.glb

Vendor sites may require a browser (or an account / cookie banner) to download, so this script does not try
to download anything itself. Download the STEP file by hand from the page listed below, then convert it:

    --convert needs Open CASCADE's Python bindings:  pip install cadquery-ocp

Put the resulting .glb files in hardware/cad/vendor/ (git-ignored), or point the builder at another folder with
`--vendor-dir DIR`. The builder orients each model with a fixed axis map and places it by its bounding box, so
the GLB must carry the STEP's own axes: --convert writes the STEP coordinates unchanged (scaled from mm to m).
Other converters that re-orient the model to glTF's Y-up convention will show the part rotated.
"""
import argparse
import os
import sys

CAD_DIR = os.path.dirname(os.path.abspath(__file__))
VENDOR_DIR = os.path.join(CAD_DIR, "vendor")

VENDOR_MODELS = (
    {
        "file": "pololu_u3v70x.glb",
        "part": "Pololu 5V step-up voltage regulator U3V70F5 (item #2891)",
        "page": "https://www.pololu.com/product/2891",
        "how": "Product page > 'Resources' > 3D model (STEP). Convert the .step to GLB.",
        "placeholder_mm": (15.24, 40.64, 5.49),
    },
    {
        "file": "waveshare_3.5_dsi_lcd_e.glb",
        "part": "Waveshare 3.5inch DSI LCD (E) (main display)",
        "page": "https://www.waveshare.com/wiki/3.5inch_DSI_LCD_(E)",
        "how": "Wiki page > 'Resources' > 3D drawing (STEP, zipped). Unzip and convert the .stp to GLB.",
        "placeholder_mm": (77.27, 65.83, 12.90),
    },
)

# Reference documents used while modelling (not needed to build; links only, nothing to install)
REFERENCES = (
    ("Raspberry Pi 5 STEP model", "https://datasheets.raspberrypi.com/rpi5/RaspberryPi5-step.zip"),
    ("Raspberry Pi 5 mechanical drawing", "https://datasheets.raspberrypi.com/rpi5/raspberry-pi-5-mechanical-drawing.pdf"),
    ("Raspberry Pi Camera Module 3 product brief", "https://datasheets.raspberrypi.com/camera/camera-module-3-product-brief.pdf"),
    ("Adafruit CAD parts (MIT; the copies used are in third_party/adafruit_cad_parts)", "https://github.com/adafruit/Adafruit_CAD_Parts"),
)


def status(extra_dirs=()):
    dirs = list(extra_dirs) + [VENDOR_DIR]
    print("Vendor 3D models (optional; placeholders are used when missing):\n")
    for m in VENDOR_MODELS:
        found = next((os.path.join(d, m["file"]) for d in dirs if os.path.isfile(os.path.join(d, m["file"]))), None)
        dims = " x ".join(f"{v:.2f}" for v in m["placeholder_mm"])
        print(f"  {m['file']}")
        print(f"    part:        {m['part']}")
        print(f"    get it from: {m['page']}")
        print(f"    how:         {m['how']}")
        print(f"    installed:   {found or 'no  -> placeholder box ' + dims + ' mm'}\n")
    print("Reference documents (links only):")
    for name, url in REFERENCES:
        print(f"  - {name}: {url}")
    print(f"\nInstall folder: {VENDOR_DIR}  (git-ignored)")


def convert_step_to_glb(step_path, glb_path, linear_deflection_mm=0.05, angular_deflection_rad=0.5):
    """STEP -> binary glTF with Open CASCADE (pip install cadquery-ocp). Keeps the STEP axes as-is, writes metres."""
    try:
        from OCP.BRepMesh import BRepMesh_IncrementalMesh
        from OCP.IFSelect import IFSelect_RetDone
        from OCP.Message import Message_ProgressRange
        from OCP.RWGltf import RWGltf_CafWriter
        from OCP.STEPCAFControl import STEPCAFControl_Reader
        from OCP.TCollection import TCollection_AsciiString, TCollection_ExtendedString
        from OCP.TDocStd import TDocStd_Document
        from OCP.XCAFDoc import XCAFDoc_DocumentTool
    except ImportError:
        sys.exit("--convert needs Open CASCADE's Python bindings: pip install cadquery-ocp")
    try:   # OCP >= 7.8 exposes NCollection templates in OCP.collections
        from OCP.collections import IndexedDataMap_TCollection_AsciiString_TCollection_AsciiString as FileInfoMap
        from OCP.collections import Sequence_TDF_Label as LabelSequence
    except ImportError:
        from OCP.TColStd import TColStd_IndexedDataMapOfStringString as FileInfoMap
        from OCP.TDF import TDF_LabelSequence as LabelSequence

    doc = TDocStd_Document(TCollection_ExtendedString("vendor-cad"))
    reader = STEPCAFControl_Reader()
    reader.SetColorMode(True)
    reader.SetNameMode(True)
    if reader.ReadFile(step_path) != IFSelect_RetDone:
        sys.exit(f"could not read STEP file: {step_path}")
    reader.Transfer(doc)

    shape_tool = XCAFDoc_DocumentTool.ShapeTool_s(doc.Main())
    labels = LabelSequence()
    shape_tool.GetFreeShapes(labels)
    for i in range(1, labels.Length() + 1):
        BRepMesh_IncrementalMesh(shape_tool.GetShape_s(labels.Value(i)), linear_deflection_mm, False,
                                 angular_deflection_rad, True)

    os.makedirs(os.path.dirname(os.path.abspath(glb_path)), exist_ok=True)
    writer = RWGltf_CafWriter(TCollection_AsciiString(os.path.abspath(glb_path)), True)
    conv = writer.ChangeCoordinateSystemConverter()
    conv.SetInputLengthUnit(0.001)   # OCCT works in mm; glTF is metres. Axes are left as in the STEP (builder axis maps expect that).
    if not writer.Perform(doc, FileInfoMap(), Message_ProgressRange()):
        sys.exit(f"glTF export failed: {glb_path}")
    print(f"wrote {glb_path}")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--convert", nargs=2, metavar=("STEP", "GLB"), help="convert a downloaded STEP file to GLB")
    ap.add_argument("--vendor-dir", action="append", default=[], help="extra folder to check for installed models")
    args = ap.parse_args(argv)
    if args.convert:
        convert_step_to_glb(*args.convert)
        return 0
    status(args.vendor_dir)
    return 0


if __name__ == "__main__":
    sys.exit(main())
