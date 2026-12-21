<p align="center">
  <img src="docs/images/gemmadex_open.png" alt="GemmaDex, open, in the Terracotta and Creme colorway" width="640">
</p>

# GemmaDex

**An offline, pocket-sized field guide you build yourself.** Point GemmaDex at a
plant, mushroom, insect, or bird, or let it listen to birdsong, and it identifies
the species on-device and tells you about it, using
[Gemma 4](https://gemma.ai/models/gemma-4/), [BioCLIP 2](https://imageomics.github.io/bioclip-2/), and Perch. Everything runs
on a Raspberry Pi 5 inside a 3D-printed, one-handed, flip-open enclosure. It
needs no cloud and no connection.

[![Watch the GemmaDex build and field demo on Google for Developers](https://img.youtube.com/vi/fpQcDQJQLhg/maxresdefault.jpg)](https://www.youtube.com/watch?v=fpQcDQJQLhg)

This repository contains everything you need to make one:

- **Software** for the Raspberry Pi 5 (Python): the camera viewfinder,
  identification pipeline, local language model, field journal, offline
  encyclopedia, and dual-display UI.
- **Hardware**: 33 print-ready STL files, PrusaSlicer projects, the parametric
  CAD source, a bill of materials, and fastener list.
- **Docs**: a 14-step illustrated assembly manual (Markdown and
  [printable PDF](docs/assembly/gemmadex_assembly_manual.pdf)), printing guide,
  and wiring schematics.

| Open | Closed | Back |
|:---:|:---:|:---:|
| <img src="docs/images/gemmadex_front.png" width="260" alt="Front view, open"> | <img src="docs/images/gemmadex_closed.png" width="260" alt="Closed"> | <img src="docs/images/gemmadex_back.png" width="260" alt="Back view with camera"> |

> [!IMPORTANT]
> GemmaDex is an educational demonstration. **Identifications can be wrong.
> Never eat, touch, or treat anything based on what this device says.** See
> [docs/SAFETY.md](docs/SAFETY.md).

## What it does

- **Scan.** Take a photo with the rear camera. BioCLIP 2 compares it against
  867,455 species from the Tree of Life with a taxonomic observability prior
  and hierarchical coherence check, coaching you to reframe when a scene is
  cluttered instead of guessing. A location-aware prior then re-ranks look-alike
  candidates using the onboard GPS, and Gemma 4 E2B writes a short field note
  grounded in the offline knowledge base.
- **Listen.** Record birdsong. Perch 2.0 identifies it from 14,795 classes.
- **Ask.** Ask anything, by typing on the touchscreen or by voice. Gemma 4
  answers from an offline Wikipedia snapshot and the built-in field cards, with
  the source shown on every answer.
- **Collect.** Every sighting is saved to an on-device journal with photo,
  location, time, repeat-sighting counter, and a rounded-square specimen card
  cropped to the identified subject.
- **Two displays.** A 3.5-inch color touchscreen handles the camera, journal,
  and Q&A. A 2.7-inch always-on memory display beneath it shows the current
  field note.
- **System view.** The SYS screen shows storage use, CPU temperature, fan
  speed, memory, power draw, and model readiness. It also has display
  brightness, a night mode, a mute toggle, and journal reset.
- **Private by default.** Inference, storage, and search all happen on the
  device. The local dashboard and model server listen only on `127.0.0.1`
  unless you opt in. A face detector recognizes close-up photos of people so
  they are not mistaken for wildlife.

## Architecture

Taxonomic naming stays in dedicated vision and bioacoustics classifiers; Gemma 4 E2B narrates grounded field notes and answers follow-up questions from the offline knowledge base (full details in [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)).

```mermaid
flowchart LR
  CAM["Camera Module 3"] --> S1["BioCLIP 2 (ONNX INT8)\n867k TreeOfLife taxa\n+ coherence & focus guard"]
  MIC["INMP441 I2S Mic"] --> PERCH["Perch 2.0 (ONNX)\n14,795 bird classes"]
  MIC --> STT["faster-whisper\ntiny.en"]
  GPS["GPS (UART0)"] --> GEO["Biogeographic\nGeo Prior"]
  S1 --> GEO
  GEO --> KB["Offline RAG\nKiwix Wikipedia ZIM\n+ field cards"]
  PERCH --> KB
  STT --> KB
  KB --> LLM["Gemma 4 E2B (Q4_0)\nllama.cpp on 127.0.0.1"]
  LLM --> TTS["Piper VITS Voice\n+ Speaker"]
  LLM --> UI["Dual Displays\n3.5-inch DSI + 2.7-inch Sharp"]
  LLM --> DB[("SQLite Field Journal")]
```

## Models

All models run locally on the Raspberry Pi 5 CPU. **No weights are stored in
this repository.** `software/scripts/download_models.py` fetches each file from
its publisher at a pinned revision and verifies its SHA-256 checksum. For exact
files, revisions, checksums, and citations, see [docs/MODELS.md](docs/MODELS.md).

| Role | Model | Runtime | License |
|---|---|---|---|
| Field notes, Q&A, disambiguation | **Gemma 4 E2B** (instruction-tuned, QAT Q4_0 GGUF), one of the Gemma open models from Google: [`google/gemma-4-E2B-it-qat-q4_0-gguf`](https://huggingface.co/google/gemma-4-E2B-it-qat-q4_0-gguf) | llama.cpp | [Apache 2.0](https://ai.google.dev/gemma/apache_2) |
| Visual species ID | **[BioCLIP 2](https://imageomics.github.io/bioclip-2/)** image encoder, ViT-L/14 ([`imageomics/bioclip-2`](https://huggingface.co/imageomics/bioclip-2)), exported to ONNX INT8 | ONNX Runtime | MIT |
| Species label space | **TreeOfLife-200M** BioCLIP 2 text embeddings, 867,455 taxa ([dataset](https://huggingface.co/datasets/imageomics/TreeOfLife-200M)) | NumPy | CC0 1.0 |
| Birdsong ID | **Perch 2.0** bird vocalization classifier from Google ([Kaggle](https://www.kaggle.com/models/google/bird-vocalization-classifier)), ONNX conversion | ONNX Runtime | Apache 2.0 |
| Speech to text | **faster-whisper `tiny.en`** ([`Systran/faster-whisper-tiny.en`](https://huggingface.co/Systran/faster-whisper-tiny.en)) | CTranslate2 | MIT |
| Voice | **Piper** `en_US-bryce-medium` ([`rhasspy/piper-voices`](https://huggingface.co/rhasspy/piper-voices)) | ONNX Runtime | MIT, public-domain voice data |
| Portrait guard | **YuNet** face detector ([`opencv/face_detection_yunet`](https://huggingface.co/opencv/face_detection_yunet)) | OpenCV | MIT |

**Offline knowledge.** These sources are downloaded at setup, except the NOMAD
collections, which are included:

- An English Wikipedia snapshot from [Kiwix](https://download.kiwix.org/zim/wikipedia/)
  (ZIM, CC BY-SA 4.0).
- General health reference collections from
  [Project NOMAD](https://github.com/Crosstalk-Solutions/project-nomad)
  (Apache 2.0, in [`third_party/`](third_party/project_nomad)).
- A small set of project-authored field cards.

## Hardware at a glance

| | |
|---|---|
| Compute | Raspberry Pi 5 (16 GB recommended), Active Cooler, 128 GB A2 microSD card (an internal Samsung FIT Plus USB drive is optional) |
| Displays | Waveshare 3.5-inch DSI touchscreen + Sharp 2.7-inch Memory LCD |
| Sensors | Raspberry Pi Camera Module 3, INMP441 I2S microphone, GPS module with ceramic patch antenna |
| Output | Adafruit STEMMA speaker (PWM audio), NeoPixel Jewel status light |
| Input | Cross D-pad, four action buttons (plus a passive upper-left pill accent badge), touchscreen |
| Power | 3×18650 battery pack, bq24074 USB-C charger, Pololu U3V70A boost regulator set to 5.15 V ([power notes](docs/POWER.md)) |
| Enclosure | Four PLA print plates, about 14 h 21 min and 259 g on a Prusa MK4; epoxy-potted clamshell click hinge |

The full list with part numbers and approximate prices is in
[hardware/BOM.csv](hardware/BOM.csv).

## Get started

1. **Buy the parts** in [hardware/BOM.csv](hardware/BOM.csv) and the screws in
   [hardware/FASTENERS.md](hardware/FASTENERS.md).
2. **Print the enclosure.** Start with the fit coupons, then the four plates.
   See [docs/printing/README.md](docs/printing/README.md). Ready-to-print
   PrusaSlicer projects are in [hardware/print_profiles/](hardware/print_profiles).
3. **Wire and assemble** by following the 14-step manual in
   [docs/assembly/README.md](docs/assembly/README.md) (or the
   [printable PDF booklet](docs/assembly/gemmadex_assembly_manual.pdf)) and the pinouts in
   [docs/schematics/](docs/schematics). Read the
   [power notes](docs/POWER.md) before you wire the power harness: the Pi 5
   browns out if its 5 V rail sags.
4. **Install the software** on Raspberry Pi OS:

   ```bash
   git clone https://github.com/google-gemma/gemmadex.git ~/gemmadex && cd ~/gemmadex
   bash software/scripts/configure_pi_boot.sh && sudo reboot
   bash software/scripts/setup_pi.sh
   ~/.venvs/gemmadex/bin/python3 software/scripts/download_models.py
   # One-time BioCLIP 2 ONNX export (faster in a desktop venv, then copy models/bioclip/ to the Pi;
   # if running directly on Raspberry Pi OS, use ~/.venvs/gemmadex/bin/pip and ~/.venvs/gemmadex/bin/python3):
   ~/.venvs/gemmadex/bin/pip install -r software/requirements-export.txt
   ~/.venvs/gemmadex/bin/python3 software/scripts/export_bioclip_onnx.py --int8
   ~/.venvs/gemmadex/bin/python3 software/gemmadex_doctor.py
   ```

   See [software/README.md](software/README.md) for the full setup, including
   the one-time BioCLIP 2 ONNX export, configuration, and running the app.

### Try the dual-screen simulator on your laptop (no Pi needed)

You can preview the dual-display handheld UI and run the full off-Pi test suite on macOS or Linux without any Pi hardware:

```bash
git clone https://github.com/google-gemma/gemmadex.git && cd gemmadex
python3 -m venv .venv && source .venv/bin/activate
pip install pillow numpy pygame-ce fastapi uvicorn pytest httpx
python3 software/gemmadex_gui.py --dual-screen   # interactive dual-screen desktop preview
SDL_VIDEODRIVER=dummy SDL_AUDIODRIVER=dummy pytest software/tests -q
```

See [software/README.md#development-without-a-pi](software/README.md#development-without-a-pi) for keyboard controls and connecting a local `llama-server` hosting Gemma 4 E2B.

## Repository layout

```
software/            Raspberry Pi 5 application, setup scripts, systemd units, tests
hardware/stl/        Print-ready STL files (optional/ holds fit coupons and alternates)
hardware/print_profiles/  PrusaSlicer 3MF projects and .ini profiles
hardware/cad/        Parametric Blender (bpy) CAD source that generates every STL
hardware/BOM.csv     Bill of materials
docs/assembly/       14-step illustrated assembly manual + printable PDF booklet
docs/printing/       Printing guide
docs/schematics/     Wiring tables, pinouts, and power diagrams
docs/POWER.md        Power path, battery and charging notes, brownout checks
docs/MODELS.md       Model and data inventory with licenses and checksums
docs/ARCHITECTURE.md How the recognition pipeline fits together
docs/SAFETY.md       Safety and limitations
third_party/         Third-party files distributed under their own licenses
```

## Credits

GemmaDex was created at Google Creative Lab.

- **Arden Schager**: software, CAD, and project lead
- **Hudson Hale**: industrial design

GemmaDex builds on the work of the Gemma team at Google DeepMind, the
[Imageomics Institute](https://imageomics.osu.edu/)
([BioCLIP 2](https://imageomics.github.io/bioclip-2/) and TreeOfLife-200M),
Google Research's Perch team, the llama.cpp, Piper,
faster-whisper, OpenCV, and Kiwix projects, Project NOMAD, and
Adafruit's open CAD library.

## License

- **Code and hardware design files** (software, CAD source, STL and 3MF files):
  [Apache License 2.0](LICENSE).
- **Documentation and images** in `docs/`:
  [Creative Commons Attribution 4.0](docs/LICENSE).
- **Third-party files** in `third_party/` keep their own licenses. Models and
  data downloaded at setup are covered by their publishers' licenses. See
  [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

Raspberry Pi is a trademark of Raspberry Pi Ltd. All other product names are
trademarks of their respective owners. They are used only to identify
compatible parts, and their use does not imply endorsement.

## Contributing

We welcome contributions. Please read [CONTRIBUTING.md](CONTRIBUTING.md). To
report a security issue, see [SECURITY.md](SECURITY.md).

## Disclaimer

This project is intended for demonstration purposes only. It is not intended
for use in a production environment.

This is not an officially supported Google product. This project is not
eligible for the [Google Open Source Software Vulnerability Rewards
Program](https://bughunters.google.com/open-source-security).
