# GemmaDex software

GemmaDex is a handheld, offline nature field guide built on a Raspberry Pi 5.
Point the camera at a plant, fungus, insect or animal, or let it listen to a
bird. It identifies the species on the device, explains what it is with
**Gemma 4 E2B**, one of the Gemma open models from Google, and keeps a field
journal. No cloud service is needed once the models are installed.

This folder contains the device software: the handheld UI for the two
displays and the button deck, the recognition pipeline, an optional browser
HUD, setup scripts and tests. Hardware (enclosure, wiring, bill of materials)
lives in [`../hardware/`](../hardware/) and [`../docs/`](../docs/).

> [!WARNING]
> GemmaDex can misidentify species, and its reference notes have not been
> expert-reviewed. **Never eat, touch or use a wild plant, fungus or animal as
> a remedy based on this device.** It is not medical advice. Read
> [`docs/SAFETY.md`](../docs/SAFETY.md).

## Contents

- [How it works](#how-it-works)
- [Hardware](#hardware)
- [Install on a Raspberry Pi 5](#install-on-a-raspberry-pi-5)
- [Storage](#storage)
- [Models and offline knowledge](#models-and-offline-knowledge)
- [Run](#run)
- [Configuration](#configuration)
- [Privacy and network use](#privacy-and-network-use)
- [Development without a Pi](#development-without-a-pi)
- [Tests](#tests)
- [Troubleshooting](#troubleshooting)
- [Repository layout](#repository-layout)

## How it works

```mermaid
flowchart LR
    CAM["Camera Module 3"] --> S1["Stage 1: BioCLIP 2 zero-shot ID\n(ONNX, ~867k TreeOfLife taxa)"]
    GPS["GPS (UART)"] --> S15["Stage 1.5: geo prior\n(realm + distribution text)"]
    S1 --> S15
    MIC["I2S microphone"] --> PERCH["Perch 2.0\nbird-song ID"]
    MIC --> STT["faster-whisper\nspeech-to-text"]
    S15 --> KB["Grounding: field cards,\nProject NOMAD, Wikipedia (cache + ZIM)"]
    PERCH --> KB
    STT --> LLM
    KB --> LLM["Stage 2: Gemma 4 E2B\n(llama.cpp, text only)"]
    S15 --> CUT["Rounded specimen card\n(Pillow)"]
    LLM --> UI["Main display (DSI)\n+ memory display (Sharp)"]
    LLM --> TTS["Piper voice\n(ONNX Runtime + espeak-ng)"]
    CUT --> UI
    LLM --> DB[("SQLite field journal")]
```

1. **Stage 1, visual ID.** [BioCLIP 2](https://imageomics.github.io/bioclip-2/)
   embeds the photo and compares it with precomputed text embeddings for every
   species in TreeOfLife-200M. An empty-frame check skips blank frames, a
   rank-level field-observability prior and host-epithet leakage guard filter
   out microscopic or host-dwelling parasites, and a scale-free margin plus
   hierarchical class/kingdom coherence (with a selective zoomed reticle view
   when view 1 is uncertain) decides whether the result is *certain*,
   *possible*, or an actionable abstention (`needs_focus`, `not_recognized`,
   or `no_subject`).
2. **Stage 1.5, geo prior.** The GPS position is mapped to a biogeographic realm
   and re-ranks look-alike candidates using distribution text from the offline
   Wikipedia cache/ZIM (for example a Eurasian magpie is down-weighted in
   Colorado). It never resurrects a visual abstention and never boosts a
   different class/kingdom above the visual leader. There are no per-species
   rules.
3. **Bird song.** Perch 2.0 classifies 5-second, 32 kHz windows of microphone
   audio.
4. **Stage 2, narration.** Gemma 4 E2B runs locally in llama.cpp and writes a
   short spoken entry grounded in the project field cards, the Project NOMAD
   reference collections and Wikipedia. It is text-only; it never names the
   species from pixels.
5. **Output.** Deterministic 480×480 rounded-square specimen card (Pillow),
   main display + memory display, Piper voice, and a journal entry.

More detail: [`docs/ARCHITECTURE.md`](../docs/ARCHITECTURE.md). Every model,
file, license and checksum: [`docs/MODELS.md`](../docs/MODELS.md).

## Hardware

| Part | Role |
|---|---|
| Raspberry Pi 5, **16 GB** (8 GB is untested) | Runs everything on the CPU |
| 64-bit Raspberry Pi OS (Bookworm or Trixie, desktop) | Wayland session for the UI |
| Camera Module 3 (IMX708) | Autofocus stills and live viewfinder |
| Waveshare 3.5" DSI touchscreen (640x480) | Main display |
| Sharp 2.7" memory display (400x240, Adafruit #4694) on SPI0 | Memory display |
| 8 tactile switches (cross D-pad + 4 action buttons; upper-left pill is a passive accent badge) | Controls (`pins.py`) |
| I2S MEMS microphone + PWM speaker | Voice questions, bird song, narration |
| UART GPS module | Location for the geo prior |
| NeoPixel Jewel 7 (optional) | Status light |
| 64 GB or larger A2 microSD card (128 GB recommended); USB 3 drive optional | OS, models and offline Wikipedia (see [Storage](#storage)) |

The full pin map is in [`pins.py`](pins.py).

## Install on a Raspberry Pi 5

```bash
git clone <this repository> ~/gemmadex
cd ~/gemmadex

# 1. Boot configuration (display, camera, SPI, UART, audio, status light). Reboot afterwards.
bash software/scripts/configure_pi_boot.sh
sudo reboot

# 2. Packages, Python venv (~/.venvs/gemmadex), llama.cpp, config file and systemd user units.
bash software/scripts/setup_pi.sh

# 3. Models and offline Wikipedia (~7 GB, resumable, SHA-256 verified).
~/.venvs/gemmadex/bin/python3 software/scripts/download_models.py

# 4. Export the BioCLIP 2 image encoder to ONNX (one time; see below).

# 5. Check everything.
~/.venvs/gemmadex/bin/python3 software/gemmadex_doctor.py
```

`setup_pi.sh` is idempotent; re-run it after pulling updates. Use
`--skip-apt --skip-llama` to refresh only the Python packages and units.

`configure_pi_boot.sh` options:

- It rotates the main display and its touch panel 180° to match the enclosure (`DSI_ROTATE=180`, the default). If
  the picture comes out upside down on your build, re-run it with `DSI_ROTATE=0`.
- It sets `PSU_MAX_CURRENT=5000` in the bootloader EEPROM and `usb_max_current_enable=1` in `config.txt`, because
  the battery boost feeds the 40-pin header without USB Power Delivery. `SKIP_EEPROM=1` skips the EEPROM step. See
  [docs/POWER.md](../docs/POWER.md).
- `--sdcard <mounted boot partition>` applies the offline subset (display rotation and USB current) to a card
  mounted on another computer.

## Storage

Everything lives under `GEMMADEX_DATA_DIR`, which defaults to `~/.local/share/gemmadex` on the boot card. Plan on
about 7 GB for the default models and the small Wikipedia snapshot, plus a few GB for llama.cpp and the Python
environment, plus 12.5 GB more if you add the optional full Wikipedia download.

- **microSD only (simplest).** Use a 128 GB A2 card (64 GB works without the large Wikipedia file). Nothing else to
  set up.
- **USB drive.** The case also takes a short USB 3 drive (Samsung FIT Plus) in the lower blue port. Format it
  ext4, mount it at boot with a `/etc/fstab` line that uses its UUID and the `nofail` option (for example
  `UUID=<uuid> /mnt/gemmadex ext4 defaults,nofail 0 2`) and `chown` the mount point to your user. Then add
  `export GEMMADEX_DATA_DIR=/mnt/gemmadex` to `~/.bashrc` and open a new shell before you run `setup_pi.sh` and
  `download_models.py`; `setup_pi.sh` also saves the value in `~/.config/gemmadex/gemmadex.env` for the services.
  A USB drive's inrush current adds load to the 5 V rail at boot; if the Pi
  reports under-voltage, see [docs/POWER.md](../docs/POWER.md#7-storage-microsd-card-or-usb-drive).

## Models and offline knowledge

`download_models.py` fetches every file from its original publisher at a pinned
revision and verifies a SHA-256 checksum. Run `--list` to see groups and sizes.

| Group | What | Size |
|---|---|---|
| `gemma` | Gemma 4 E2B-it QAT Q4_0 GGUF | 3.3 GB |
| `bioclip` | TreeOfLife-200M BioCLIP 2 text embeddings | 2.8 GB |
| `perch` | Perch 2.0 ONNX + label CSVs | 0.4 GB |
| `whisper` | faster-whisper tiny.en | 75 MB |
| `piper` | Piper voice `en_US-bryce-medium` | 64 MB |
| `yunet` | YuNet face detector (portrait guard) | 0.2 MB |
| `wikipedia` | Kiwix `wikipedia_en_top_mini_2026-06.zim` | 331 MB |
| `gemma_mmproj` (optional) | Gemma 4 vision projector, unused by default | 1.0 GB |
| `wikipedia_all_mini` (optional) | All English Wikipedia articles, condensed | 12.5 GB |

**BioCLIP 2 image encoder.** The ONNX encoder is exported from the
[`imageomics/bioclip-2`](https://huggingface.co/imageomics/bioclip-2) PyTorch
weights once. This needs PyTorch and several GB of RAM, so a desktop is
faster than the Pi; copy the resulting files to `GEMMADEX_MODELS_DIR/bioclip/`.

```bash
python3 -m pip install -r software/requirements-export.txt
python3 software/scripts/export_bioclip_onnx.py --int8
# writes bioclip2_image_fp32.onnx(.data), bioclip2_image_int8.onnx, logit_scale.txt
```

The Pi uses the INT8 encoder by default (`BIOCLIP_PRECISION=fp32` to override).

**Offline knowledge sources**

| Source | Location | License |
|---|---|---|
| Field cards (54 project-authored taxon notes, not expert-reviewed) | [`knowledge_base/field_cards.json`](knowledge_base/README.md) | Apache-2.0 |
| Project NOMAD home and natural remedy collections (US-government public-domain text) | [`../third_party/project_nomad/`](../third_party/project_nomad/README.md) | Apache-2.0 |
| Wikipedia ZIM (Kiwix), read with `zimdump` | `GEMMADEX_KB_DIR/*.zim` (downloaded) | CC BY-SA 4.0 |
| Wikipedia summary cache, filled from the ZIM (and from the live API only if enabled) | `GEMMADEX_KB_DIR/wiki_cache.sqlite3` (created at runtime) | CC BY-SA 4.0 |

Wikipedia text is never committed to this repository.

**Optional AIY fallback.** If no BioCLIP 2 files are present the classifier can
fall back to the Google AIY Vision birds/insects/plants TFLite models (place
`{birds,insects,plants}.tflite` and `*_labels.csv` in `GEMMADEX_MODELS_DIR/aiy/`
and `pip install ai-edge-litert`). They are not downloaded by default.

## Run

On the device, use the systemd **user** units installed by `setup_pi.sh`:

```bash
systemctl --user enable --now gemmadex-llama     # llama-server on 127.0.0.1:8080
systemctl --user enable --now gemmadex           # handheld UI on the DSI display
systemctl --user enable --now gemmadex-dashboard # optional web HUD on 127.0.0.1:8000
journalctl --user -u gemmadex -f
```

Or start the pieces by hand:

```bash
bash software/scripts/start_llama_server.sh
bash software/scripts/start_gui.sh          # --dsi full screen; omit for a desktop window
bash software/scripts/start_web_server.sh   # browser HUD + JSON API
```

Controls, by action-button position: **east** scans (hold: ask by voice), **south** goes back
(hold: listen for birds), **north** asks, **west** listens, and the **D-pad** scrolls,
zooms and browses the journal.
On a desktop: arrows, `space`/`a` = east, `esc`/`b` = south, `q` = north, `tab`/`y` = west.

> [!CAUTION]
> The web API has **no authentication**: anyone who can reach it can read the
> journal (including GPS coordinates), upload files and reset the journal with
> `POST /api/reset`. It listens on 127.0.0.1 by default. Only set
> `GEMMADEX_BIND_HOST=0.0.0.0` (or `--host 0.0.0.0`) on a network you trust.

## Configuration

All settings are environment variables, read by [`config.py`](config.py).
`setup_pi.sh` writes them to `~/.config/gemmadex/gemmadex.env`, which the start
scripts and units load.

| Variable | Default | Meaning |
|---|---|---|
| `GEMMADEX_DATA_DIR` | `~/.local/share/gemmadex` | Root for all data (see [Storage](#storage)) |
| `GEMMADEX_MODELS_DIR` | `$GEMMADEX_DATA_DIR/models` | Model files |
| `GEMMADEX_KB_DIR` | `$GEMMADEX_DATA_DIR/knowledge_base` | Wikipedia ZIMs + summary cache |
| `GEMMADEX_MODEL_ROOT` | `/dev/shm/gemmadex_models` | Optional RAM copy (`scripts/preload_models_to_ram.sh`) |
| `GEMMADEX_JOURNAL_DB` | `$GEMMADEX_DATA_DIR/journal.db` | Field journal |
| `GEMMADEX_CAPTURES_DIR` | `$GEMMADEX_DATA_DIR/captures` | Camera stills |
| `GEMMADEX_STATIC_DIR` | `$GEMMADEX_DATA_DIR/static` | Web HUD runtime files (uploads, cutouts, audio) |
| `GEMMADEX_LLAMA_URL` | `http://127.0.0.1:8080` | llama-server endpoint |
| `GEMMADEX_BIND_HOST` / `GEMMADEX_PORT` | `127.0.0.1` / `8000` | Web HUD address |
| `GEMMADEX_ALLOW_NETWORK` | `0` | `1` allows live Wikipedia lookups when online |
| `GEMMADEX_GEO_MODE` | `ranking` | `off`, `ranking`, `llm` or `both` |
| `GEMMADEX_FIELD_CARDS`, `GEMMADEX_NOMAD_DIR` | in-repo files | Alternative knowledge files |
| `GEMMADEX_DEMO_ASSETS_DIR` | `software/test_assets` | Optional local demo media for HUD presets (not shipped) |
| `GEMMADEX_VENV` | `~/.venvs/gemmadex` | Python venv used by the start scripts |
| `BIOCLIP_DIR`, `PERCH_DIR`, `PIPER_DIR`, `PIPER_MODEL` | from models dir | Per-model overrides |
| `BIOCLIP_PRECISION` | `int8` on ARM, else `fp32` | BioCLIP 2 encoder variant |
| `ENABLE_MMPROJ`, `LLAMA_THREADS`, `LOCK_IN_RAM` | `0`, `4`, `1` | llama-server options (`start_llama_server.sh`) |
| `GEMMADEX_LAT`, `GEMMADEX_LON` | unset | Fixed location when no GPS fix is available |

Print the effective values with `python3 software/config.py`.

## Privacy and network use

- Everything runs on the device. After setup, no network connection is needed.
- The journal stores each observation with its time and, when available, GPS
  coordinates. It stays on the device; delete `journal.db` (or use *Clear field
  journal* in the SYS view) to remove it. Coordinates are not written to logs.
- Live Wikipedia lookups are off unless `GEMMADEX_ALLOW_NETWORK=1`; then species
  names are sent to `en.wikipedia.org` when a term is not in the local cache or
  ZIM.

## Development without a Pi

The code runs on Linux and macOS with software fallbacks for the camera
(synthetic frames), GPIO (keyboard), the memory display (PNG output) and GPS.

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -r software/requirements.txt
python3 software/gemmadex_gui.py                 # desktop window
python3 software/gemmadex_gui.py --render-out /tmp/frame.png
python3 software/server.py                       # http://127.0.0.1:8000
```

Without the models, identification abstains and narration falls back to the
local cards; the doctor (`gemmadex_doctor.py`) lists what is missing.

## Tests

The suite runs headless on a fresh clone: no Pi, camera, models, network or
Wikipedia cache. It uses a throwaway data directory (see
[`tests/conftest.py`](tests/conftest.py)).

```bash
pip install numpy scipy pillow pygame-ce fastapi uvicorn python-multipart pydantic requests pyserial pytest httpx
python -m pytest software/tests -q
```

Bench scripts for a wired Pi are in [`hardware_tests/`](hardware_tests/) (run
them directly; pytest skips them). Classifier evaluation on iNaturalist photos:
[`tools/build_eval_set.py`](tools/build_eval_set.py) and
[`tools/eval_classifiers.py`](tools/eval_classifiers.py).

## Troubleshooting

| Symptom | Check |
|---|---|
| Narration is generic or says the model is offline | `curl http://127.0.0.1:8080/health` should return `{"status":"ok"}`; `journalctl --user -u gemmadex-llama` |
| Every scan abstains | BioCLIP 2 ONNX + `full/txt_emb_bioclip-2.{npy,json}` present? Run the doctor |
| DSI display stays dark | `configure_pi_boot.sh` ran and the Waveshare overlay is in `/boot/firmware/overlays/`; reboot |
| Memory display blank | SPI enabled (`ls /dev/spidev0.0`); `python3 software/hardware_tests/test_sharp.py` |
| Buttons do nothing | Stop the UI, then `python3 software/hardware_tests/test_buttons.py` |
| No voice output | `espeak-ng` installed and the Piper voice downloaded; `pw-play` / `aplay -l` show the speaker |
| No microphone | `arecord -l` lists the I2S card after reboot |
| Reboots or freezes on battery, `usb ... error -71` in `dmesg` | Under-voltage: `vcgencmd get_throttled` should print `throttled=0x0`. See [docs/POWER.md](../docs/POWER.md#8-diagnosing-brownouts) |
| Main display upside down | Re-run `configure_pi_boot.sh` with `DSI_ROTATE=0` (or `180`) and reboot |
| Port 8080 is busy | Set `GEMMADEX_LLAMA_URL` and `LLAMA_PORT` to another port |

## Repository layout

```
software/
├── gemmadex_gui.py         handheld UI (pygame-ce), systemd entry point
├── gemmadex.py             controller: scan / listen / ask pipelines
├── server.py, web/         browser HUD + JSON API (FastAPI)
├── config.py               paths and settings (environment variables)
├── species_classifier.py   BioCLIP 2 router (+ AIY fallback, YuNet portrait guard)
├── bioclip_backend.py      ONNX image encoder + TreeOfLife cosine search
├── geo_prior_engine.py     Stage 1.5 geo prior
├── perch_engine.py         Perch 2.0 bird-song ID
├── audio_engine.py         microphone, faster-whisper, Piper voice
├── segmentation_engine.py  rounded specimen cards, sonogram badges
├── rag_engine.py           field cards + Project NOMAD retrieval
├── wiki_engine.py          Wikipedia cache + Kiwix ZIM reader
├── database.py             SQLite field journal
├── camera.py, gps_tracker.py, input_controller.py, sharp_display.py,
│   eink_display.py, system_telemetry.py, pins.py
├── gemmadex_doctor.py      readiness checks
├── knowledge_base/         field cards (see README)
├── scripts/                setup, model download, BioCLIP export, start scripts
├── systemd/                user units (llama-server, UI, web HUD)
├── tests/                  headless pytest suite
├── hardware_tests/         interactive bench scripts for a wired Pi
└── tools/                  classifier evaluation
```
