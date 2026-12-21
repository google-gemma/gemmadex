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

"""Export the BioCLIP 2 image encoder to ONNX, optionally INT8-quantized.

Usage (needs the export-only dependencies in requirements-export.txt):
  pip install -r software/requirements-export.txt
  python3 software/scripts/export_bioclip_onnx.py --int8

Writes bioclip2_image_fp32.onnx (+ .onnx.data), bioclip2_image_int8.onnx and
logit_scale.txt into GEMMADEX_MODELS_DIR/bioclip (override with --out-dir).
The export loads the ~1.7 GB PyTorch checkpoint from imageomics/bioclip-2 (MIT)
and needs several GB of RAM; running it on a desktop and copying the ONNX files
to the device is often faster than exporting on the Pi.

WHY
---
PyTorch is not a sensible runtime on the Pi 5 - it is a large dependency and
its ARM CPU kernels are not competitive. ONNX Runtime is already installed on
the device and has good ARM support, so we export the image tower once here and
ship a single self-contained file.

Only the IMAGE encoder is exported. The text encoder runs offline exactly once
to build the label-space embeddings, so it never needs to exist on the device.

INT8 NOTE
---------
ViTs are known to be more sensitive to post-training quantization than CNNs, so
this script emits BOTH fp32 and int8 and the caller is expected to measure
accuracy on both rather than assume int8 is free. Dynamic quantization is used
because it needs no calibration set and, for transformer blocks (which are
dominated by MatMul), it captures most of the available speedup.
"""

import argparse
import os
import sys
import time

import numpy as np
import torch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import config  # noqa: E402


class ImageEncoder(torch.nn.Module):
    """Thin wrapper exposing only encode_image, with L2 normalisation folded in
    so the device does not have to remember to do it."""

    def __init__(self, clip_model):
        super().__init__()
        self.clip = clip_model

    def forward(self, pixel_values):
        f = self.clip.encode_image(pixel_values)
        return f / f.norm(dim=-1, keepdim=True)


def main():
    ap = argparse.ArgumentParser(description="Export the BioCLIP 2 image encoder to ONNX")
    ap.add_argument("--model", default="hf-hub:imageomics/bioclip-2")
    ap.add_argument("--out-dir", default=str(config.model_dir("bioclip")))
    ap.add_argument("--tag", default="bioclip2", help="file prefix expected by species_classifier.py")
    ap.add_argument("--size", type=int, default=224)
    ap.add_argument("--opset", type=int, default=17)
    ap.add_argument("--int8", action="store_true")
    args = ap.parse_args()

    import open_clip
    os.makedirs(args.out_dir, exist_ok=True)
    tag = args.tag or args.model.split("/")[-1]

    print(f"loading {args.model} ...")
    model, _, _ = open_clip.create_model_and_transforms(args.model)
    model.eval()

    scale = float(model.logit_scale.exp())
    with open(os.path.join(args.out_dir, "logit_scale.txt"), "w") as f:
        f.write(str(scale))
    print(f"logit_scale = {scale:.3f}")

    wrapper = ImageEncoder(model).eval()
    dummy = torch.randn(1, 3, args.size, args.size)

    with torch.no_grad():
        ref = wrapper(dummy).numpy()
    print(f"embedding dim = {ref.shape[-1]}")

    fp32 = os.path.join(args.out_dir, f"{tag}_image_fp32.onnx")
    print(f"exporting -> {fp32}")
    export_kwargs = dict(
        input_names=["pixel_values"],
        output_names=["image_embeds"],
        dynamic_axes={"pixel_values": {0: "batch"}, "image_embeds": {0: "batch"}},
        opset_version=args.opset,
        do_constant_folding=True,
    )
    try:
        torch.onnx.export(wrapper, dummy, fp32, dynamo=False, **export_kwargs)
    except TypeError:
        torch.onnx.export(wrapper, dummy, fp32, **export_kwargs)
    print(f"   {os.path.getsize(fp32)/1e6:.1f} MB")

    import onnxruntime as ort

    def check(path, label):
        so = ort.SessionOptions()
        so.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
        sess = ort.InferenceSession(path, so,
                                    providers=["CPUExecutionProvider"])
        name = sess.get_inputs()[0].name
        out = sess.run(None, {name: dummy.numpy()})[0]
        # Cosine similarity against the PyTorch reference is the meaningful
        # check here - these embeddings are only ever used via dot product.
        cos = float((ref * out).sum() /
                    (np.linalg.norm(ref) * np.linalg.norm(out)))
        ts = []
        for _ in range(6):
            t0 = time.time()
            sess.run(None, {name: dummy.numpy()})
            ts.append((time.time() - t0) * 1000)
        ts.sort()
        print(f"   {label}: cos_sim_vs_torch={cos:.5f}  "
              f"median={ts[len(ts)//2]:.0f} ms  "
              f"size={os.path.getsize(path)/1e6:.1f} MB")
        return cos

    print("verifying fp32 ...")
    check(fp32, "fp32")

    if args.int8:
        from onnxruntime.quantization import quantize_dynamic, QuantType
        int8 = os.path.join(args.out_dir, f"{tag}_image_int8.onnx")
        print(f"quantizing -> {int8}")
        quantize_dynamic(fp32, int8, weight_type=QuantType.QInt8)
        cos = check(int8, "int8")
        if cos < 0.99:
            print("   ⚠️ int8 embeddings drifted from fp32 "
                  "(cos < 0.99). Verify accuracy before shipping int8.")

    print("\ndone.")


if __name__ == "__main__":
    main()
