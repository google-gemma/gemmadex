# Third-party notices

GemmaDex is licensed under the [Apache License 2.0](LICENSE), and the
documentation in `docs/` under [CC BY 4.0](docs/LICENSE). It also uses the
third-party works listed below, each under its own license. The full text of
each redistributed license is in the matching `third_party/` folder.

## Redistributed in this repository

### Project NOMAD collections

- **Files:** `third_party/project_nomad/collections/*.json` (unmodified)
- **Source:** <https://github.com/Crosstalk-Solutions/project-nomad>, commit
  `c903da48c97bc02f5cdfeff2ebcde00a82dfec8e`
- **License:** Apache License 2.0. Copyright 2024-2026 Crosstalk Solutions LLC.
  The full text is in [third_party/project_nomad/LICENSE](third_party/project_nomad/LICENSE).
- **Note:** The underlying text is U.S. government public-domain material from
  CDC, NIH/NHLBI, MedlinePlus/NLM, FDA, and NCCIH.

### Adafruit CAD Parts

- **Files:** `third_party/adafruit_cad_parts/`: `adafruit_2226_neopixel_jewel.glb`,
  `adafruit_353_3cell_18650.glb`, `adafruit_3885_stemma_speaker.stl`, and
  `adafruit_4755_bq24074.stl`
- **Source:** <https://github.com/adafruit/Adafruit_CAD_Parts>, commit `9f2a89f`
- **License:** MIT License. Copyright (c) 2016 Adafruit Industries. The full
  text is in [third_party/adafruit_cad_parts/LICENSE](third_party/adafruit_cad_parts/LICENSE).
- **Modifications:** The two GLB files were converted from the upstream STEP
  files and renamed, with the geometry unchanged. The STL files are unmodified.

## Downloaded at setup time (not redistributed)

`software/scripts/download_models.py` fetches these files from their
publishers. Each file is governed by its publisher's license. For revisions and
checksums, see [docs/MODELS.md](docs/MODELS.md).

| Work | License | Source |
|---|---|---|
| Gemma 4 E2B-it, QAT Q4_0 GGUF (Google LLC) | Apache 2.0, see [Gemma 4 license](https://ai.google.dev/gemma/apache_2) | <https://huggingface.co/google/gemma-4-E2B-it-qat-q4_0-gguf> |
| BioCLIP 2 (Imageomics Institute) | MIT | <https://imageomics.github.io/bioclip-2/>, <https://huggingface.co/imageomics/bioclip-2> |
| TreeOfLife-200M BioCLIP 2 text embeddings (Imageomics Institute) | CC0 1.0 | <https://huggingface.co/datasets/imageomics/TreeOfLife-200M> |
| Perch 2.0 bird vocalization classifier (Google LLC) | Apache 2.0 | <https://www.kaggle.com/models/google/bird-vocalization-classifier> |
| Perch 2.0 ONNX conversion (Justin Chu; mirrored by Calotriton) | Apache 2.0 | <https://huggingface.co/justinchuby/Perch-onnx>, <https://huggingface.co/Calotriton/perch-v2-onnx> |
| faster-whisper tiny.en (Copyright (c) 2023 SYSTRAN), derived from OpenAI Whisper (Copyright (c) 2022 OpenAI) | MIT | <https://huggingface.co/Systran/faster-whisper-tiny.en> |
| Piper voice `en_US-bryce-medium` (Copyright (c) 2022 Michael Hansen) | MIT; public-domain voice dataset | <https://huggingface.co/rhasspy/piper-voices> |
| YuNet face detector (Copyright (c) 2020 Shiqi Yu) | MIT | <https://huggingface.co/opencv/face_detection_yunet> |
| Wikipedia, via Kiwix ZIM (Wikipedia contributors) | CC BY-SA 4.0 / GFDL | <https://download.kiwix.org/zim/wikipedia/> |
| llama.cpp, built from tag `b10672` (Copyright (c) the ggml authors) | MIT | <https://github.com/ggml-org/llama.cpp> |
| Waveshare 3.5-inch DSI display overlay (`Waveshare_35DSI.dtbo`) | Waveshare terms | <https://www.waveshare.com/wiki/3.5inch_DSI_LCD_(E)> |

## Python dependencies (installed with pip, not vendored)

Listed in [software/requirements.txt](software/requirements.txt).

| License | Packages |
|---|---|
| BSD-3-Clause | numpy, scipy, PyAV, soundfile, uvicorn, pyserial, gpiozero, torch (export only) |
| MIT | onnxruntime, faster-whisper, ctranslate2, sounddevice, fastapi, pydantic, rpi-lgpio, spidev, adafruit-blinka, adafruit-circuitpython-sharpmemorydisplay, open_clip_torch (export only) |
| MIT-CMU | pillow |
| Apache 2.0 | opencv-python-headless, python-multipart, requests, onnx (export only), ai-edge-litert (optional) |
| LGPL-2.1 | pygame-ce, used unmodified through dynamic linking. PyAV bundles FFmpeg (LGPL) and soundfile uses libsndfile (LGPL-2.1). |

## System tools (separate processes, not linked or distributed)

- espeak-ng (GPL-3.0)
- zim-tools / `zimdump` (GPL-3.0)
- libcamera and picamera2 (LGPL-2.1 / BSD-2-Clause)

## Vendor CAD not included

These files can't be redistributed, so download them from the manufacturer.
The CAD builder uses dimensioned placeholder boxes when they are absent, and
the printed parts come out identical either way.

- Pololu U3V70F5 step-up regulator (same board as the U3V70A): <https://www.pololu.com/product/2891>
- Waveshare 3.5-inch DSI LCD (E): <https://www.waveshare.com/wiki/3.5inch_DSI_LCD_(E)>
- Raspberry Pi 5 STEP model and mechanical drawing:
  <https://datasheets.raspberrypi.com/rpi5/RaspberryPi5-step.zip>,
  <https://datasheets.raspberrypi.com/rpi5/raspberry-pi-5-mechanical-drawing.pdf>
- Raspberry Pi Camera Module 3 drawings: <https://datasheets.raspberrypi.com/>
