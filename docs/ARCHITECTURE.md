# Architecture

GemmaDex is a single Python application (in [`software/`](../software/)) plus a
local llama.cpp server. Everything runs on the Raspberry Pi 5 CPU; no cloud
service is involved after setup. This page describes the pipelines, the
processes, and where data lives. Model details and licenses are in
[`MODELS.md`](MODELS.md); safety design is in [`SAFETY.md`](SAFETY.md).

## Processes

```mermaid
flowchart LR
    subgraph user["systemd --user"]
        LLAMA["gemmadex-llama.service\nllama-server + Gemma 4 E2B\n127.0.0.1:8080"]
        GUI["gemmadex.service\ngemmadex_gui.py --dsi"]
        WEB["gemmadex-dashboard.service (optional)\nserver.py, 127.0.0.1:8000"]
    end
    GUI -- "OpenAI-compatible\n/v1/chat/completions" --> LLAMA
    WEB -- "/v1/chat/completions" --> LLAMA
    GUI --- HW["Camera, GPIO deck, Sharp SPI,\nI2S mic, PWM speaker, GPS UART"]
```

- **`gemmadex-llama`** runs `scripts/start_llama_server.sh`, optionally after
  `scripts/preload_models_to_ram.sh` copies hot model files into `/dev/shm`.
- **`gemmadex`** runs the handheld UI (`gemmadex_gui.py`). It owns a
  `GemmadexController` (`gemmadex.py`), which owns every engine. The camera
  viewfinder starts immediately; the AI engines warm up on a background thread.
- **`gemmadex-dashboard`** (optional) runs the FastAPI server and browser HUD
  with its own controller. It binds to loopback by default and has no
  authentication. Do not run it next to the UI if both need the camera.

## Engines

| Module | Responsibility | Model / backend |
|---|---|---|
| `camera.py` | Live preview, autofocus stills, digital zoom; synthetic frames off-device | Picamera2 / `rpicam-still` |
| `species_classifier.py` | Stage 1 router: BioCLIP 2, AIY fallback, portrait guard, hierarchical coherence, selective zoom, focus coaching | YuNet (OpenCV) |
| `bioclip_backend.py` | Image embedding + cosine search over 867k species with taxonomic observability prior & host-leakage guard | BioCLIP 2 ONNX |
| `geo_prior_engine.py` | Stage 1.5 realm/subregion re-ranking from GPS + distribution text | rules over Wikipedia text |
| `perch_engine.py` | 5 s / 32 kHz windows, logits, bird filtering | Perch 2.0 ONNX |
| `audio_engine.py` | Mic capture + DC/gain conditioning, STT, TTS with clause streaming | faster-whisper, Piper voice + espeak-ng |
| `segmentation_engine.py` | Deterministic 480×480 rounded specimen cards, sonogram badges | Pillow |
| `rag_engine.py` | Field cards + Project NOMAD retrieval | JSON |
| `wiki_engine.py` | Summary cache -> Kiwix ZIM -> (opt-in) live REST API | SQLite, `zimdump` |
| `database.py` | Field journal | SQLite |
| `gps_tracker.py` | NMEA parsing (GGA/RMC), bioregion lookup, env override | pyserial |
| `input_controller.py` | 250 Hz debouncer, tap/hold state machine, D-pad repeat, status light | gpiozero, `/dev/gemmadex_leds` |
| `sharp_display.py`, `eink_display.py` | Memory display driver and 1-bit cards/badges | Blinka / spidev / PNG |
| `gemmadex_gui.py` | Main display UI: viewfinder, specimen, journal, guide, ask, system | pygame-ce |
| `system_telemetry.py` | Cached storage, thermal, power, readiness telemetry | `/proc`, `/sys` |

## Scan pipeline (east button)

```mermaid
sequenceDiagram
    participant U as User
    participant C as Controller
    participant B as BioCLIP 2
    participant G as Geo prior
    participant K as Knowledge
    participant L as Gemma 4 E2B
    U->>C: tap the east button (scan)
    C->>C: autofocus + capture still, read GPS
    opt include_audio enabled (off by default on tap; use west button for birdsong)
        C->>C: record ~4 s: Whisper (question) + Perch (bird calls)
    end
    C->>B: classify(photo) top-k
    B-->>C: candidates + margin
    C->>G: rerank(candidates, lat, lon)
    G-->>C: best + certainty (certain / possible / abstain)
    alt abstain (needs_focus / not_recognized / no_subject)
        C-->>U: focus guidance or "Not Identified" (nothing logged)
    else identified
        C->>C: rounded specimen card (Pillow)
        C->>K: field card + Wikipedia extract (+ NOMAD on demand)
        C->>L: grounded narration prompt (text only)
        L-->>C: 1-2 spoken sentences
        C-->>U: main display, memory display card, voice; journal entry
    end
```

Key design points (verifiable in `gemmadex.py`, `species_classifier.py`,
`geo_prior_engine.py`):

- **Gemma never names the species from pixels.** Stage 1 is BioCLIP 2; Gemma
  receives the chosen species and grounding text. This is faster (seconds
  instead of ~40 s for the vision tower on a Pi 5) and avoids confident
  look-alike errors.
- **Global, species-agnostic decision layer.** A rank-level field-observability
  prior filters microscopic or host-dwelling parasites, a host-epithet guard
  stops host-named associates from stealing competing hosts, and hierarchical
  class/kingdom coherence (`>= 0.60 / 0.80` for certain, `>= 0.90 / 0.90` for
  possible) pairs with the `top1 / (top1 + top2)` margin (`certain >= 0.75`,
  `possible >= 0.50`). When view 1 is uncertain, a selective 0.60 reticle-zoom
  second view runs; blank frames skip encoding entirely. Cluttered scenes coach
  the user to focus on one subject (`needs_focus`) instead of guessing. The test
  suite and `tools/eval_classifiers.py` audit for hard-coded species rules.
- **Geo modes** (`GEMMADEX_GEO_MODE`): `off`, `ranking` (default: numeric
  re-ranking), `llm` (Gemma picks among the top 3 using distribution text) or
  `both` (ranking first; Gemma only when still ambiguous). The geo prior never
  resurrects a visual abstention and never boosts a candidate from a different
  class or kingdom above the visual leader.
- **Acoustic override.** A strong Perch bird detection can replace a weak
  visual candidate, never a confident one.
- **Graceful degradation.** Without llama-server the controller builds the
  entry from local cards; without BioCLIP files it can use the AIY fallback;
  without a microphone, audio steps are skipped.

## Listen (west button, or hold south) and Ask (north button)

- **Listen:** record 5 s at 32 kHz, Perch 2.0 classification, sonogram badge,
  field-card lookup, short Gemma narration, journal entry and voice.
- **Ask:** speech (Whisper) or the on-screen keyboard. Retrieval combines field
  cards (including two-species comparisons), Project NOMAD entries for
  remedy/first-aid intent, and cached Wikipedia articles. Gemma answers in 1 to
  3 sentences; without Gemma, a deterministic answer is assembled from the
  retrieved text. Answers about eating, poisons, handling or remedies always
  end with the safety note (see [`SAFETY.md`](SAFETY.md)).

## Displays and controls

- **Main display** (640x480 / 800x480 DSI touchscreen): viewfinder, specimen
  dossier (photo or rounded specimen card), 3×2 journal grid with repeat-sighting
  counts, field guide (cards + NOMAD), ask console, and a system view with
  storage, thermal, readiness, brightness and journal reset. The guide and
  system views show a short safety notice.
- **Memory display** (Sharp 400x240, 1-bit, SPI0): always-on card with the
  current species, hazard header, scrollable notes and button legend. The
  driver refreshes VCOM about once a second as Sharp panels require.
- **Controls:** 8 switches sampled at 250 Hz with an integrating debouncer;
  tap (<0.45 s) and hold (>=0.45 s) map to different actions; opposite D-pad
  directions pressed together are ignored. Touch works everywhere.

## Data and storage

| Data | Location (default) | Notes |
|---|---|---|
| Models | `~/.local/share/gemmadex/models/` | Downloaded/exported at setup |
| RAM copy of models (optional) | `/dev/shm/gemmadex_models/` | Checked before the models dir |
| Wikipedia ZIM + summary cache | `~/.local/share/gemmadex/knowledge_base/` | CC BY-SA text, never committed |
| Field journal | `~/.local/share/gemmadex/journal.db` | Species, confidence, time, GPS, file paths |
| Captures and specimen cards | `~/.local/share/gemmadex/{captures,specimens}/` | Photos and cropped cards taken by the device |
| Web HUD runtime files | `~/.local/share/gemmadex/static/` | Uploads, badges, synthesized audio |
| Field cards, NOMAD collections | in the repository | Read-only at runtime |
| Settings | `~/.config/gemmadex/gemmadex.env` | Written by `setup_pi.sh` |

All paths are resolved by [`software/config.py`](../software/config.py) and can
be moved with environment variables (for example `GEMMADEX_DATA_DIR` on a USB
SSD).

## Network

The device works fully offline. The only optional outbound connection at
runtime is the Wikipedia REST summary API, enabled with
`GEMMADEX_ALLOW_NETWORK=1`. llama-server and the web HUD listen on 127.0.0.1
unless configured otherwise. Setup (`setup_pi.sh`, `download_models.py`)
downloads packages and models from apt, PyPI, GitHub, Hugging Face and Kiwix.
