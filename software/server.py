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
GemmaDex web/API server and browser HUD (FastAPI).

Wraps the same GemmadexController used by the handheld UI:
- BioCLIP 2 visual ID + geo prior, Perch 2.0 bird-song ID
- Gemma 4 E2B narration via a local llama.cpp server
- Deterministic rounded-square specimen cards, field cards, Project NOMAD reference collections
- SQLite field journal and Piper voice output

SECURITY: the API has no authentication (POST /api/reset wipes the journal and
uploads are accepted). It binds to 127.0.0.1 by default; only use --host 0.0.0.0
(or GEMMADEX_BIND_HOST) on a network you trust.

Usage:
  python3 server.py [--host 127.0.0.1] [--port 8000]
"""

import argparse
import os
import sys
import time
import shutil
import re
from pathlib import Path
from typing import Optional, Dict, Any, List

from fastapi import FastAPI, File, UploadFile, Form, HTTPException
from fastapi.staticfiles import StaticFiles
from fastapi.responses import HTMLResponse, JSONResponse, FileResponse
from pydantic import BaseModel

from camera import GemmadexCamera
from audio_engine import GemmadexAudio
from database import GemmadexDatabase
from perch_engine import PerchEngine
from rag_engine import FieldCardRagEngine
from segmentation_engine import SpecimenCaptureEngine
from eink_display import EinkSpecimenDisplay
from gps_tracker import GemmadexGPS
from gemmadex import GemmadexController, SAFETY_NOTE
import config

app = FastAPI(title="GemmaDex API", version="0.1")

# Runtime storage lives in GEMMADEX_DATA_DIR, never inside the source tree.
BASE_DIR = Path(__file__).parent
STATIC_DIR = config.STATIC_DIR
STATIC_DIR.mkdir(parents=True, exist_ok=True)
SPECIMENS_DIR = STATIC_DIR / "specimens"
SPECIMENS_DIR.mkdir(parents=True, exist_ok=True)
BADGES_DIR = STATIC_DIR / "badges"
BADGES_DIR.mkdir(parents=True, exist_ok=True)
AUDIO_OUT_DIR = STATIC_DIR / "audio"
AUDIO_OUT_DIR.mkdir(parents=True, exist_ok=True)
UPLOADS_DIR = STATIC_DIR / "uploads"
UPLOADS_DIR.mkdir(parents=True, exist_ok=True)
WEB_DIR = BASE_DIR / "web"

# Mount static file endpoints
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

# Optional local demo media (images/audio/video) for the HUD's encounter presets.
# Not shipped with the repository; point GEMMADEX_DEMO_ASSETS_DIR at your own
# files (see software/README.md). Presets still provide GPS locations without it.
DEMO_ASSETS_DIR = config.DEMO_ASSETS_DIR
HAS_DEMO_ASSETS = DEMO_ASSETS_DIR.is_dir()
if HAS_DEMO_ASSETS:
    app.mount("/test_assets", StaticFiles(directory=str(DEMO_ASSETS_DIR)), name="test_assets")

ALLOWED_IMAGE_EXT = {".jpg", ".jpeg", ".png", ".webp", ".bmp"}
ALLOWED_AUDIO_EXT = {".wav"}
MAX_UPLOAD_BYTES = 25 * 1024 * 1024


def _demo_path(url: Optional[str]) -> Optional[Path]:
    """Map a '/test_assets/...' preset URL to a local file, or None if unavailable."""
    if not url or not HAS_DEMO_ASSETS:
        return None
    rel = url.split("/test_assets/", 1)[-1]
    p = (DEMO_ASSETS_DIR / rel).resolve()
    try:
        p.relative_to(DEMO_ASSETS_DIR.resolve())
    except ValueError:
        return None
    return p if p.is_file() else None


def _safe_upload_name(prefix: str, filename: str, allowed: set) -> Path:
    """Build a collision-free upload path from an untrusted filename."""
    name = Path(filename or "").name
    ext = Path(name).suffix.lower()
    if ext not in allowed:
        raise HTTPException(status_code=400, detail=f"Unsupported file type: {ext or 'none'}")
    stem = re.sub(r"[^A-Za-z0-9_-]", "_", Path(name).stem)[:40] or "upload"
    return UPLOADS_DIR / f"{prefix}_{time.time_ns() // 1_000}_{stem}{ext}"


def _save_upload(upload: UploadFile, dest: Path) -> None:
    written = 0
    with open(dest, "wb") as f:
        while True:
            chunk = upload.file.read(1 << 20)
            if not chunk:
                break
            written += len(chunk)
            if written > MAX_UPLOAD_BYTES:
                f.close()
                dest.unlink(missing_ok=True)
                raise HTTPException(status_code=413, detail="Upload too large")
            f.write(chunk)

WILD_ENCOUNTERS = [
    {
        "id": "cardinal",
        "category": "Bird",
        "name": "Northern Cardinal",
        "video": "/test_assets/cardinal_feed.mp4",
        "image": "/test_assets/cardinal.jpg",
        "audio": "/test_assets/cardinal_song.wav",
        "gps": {"lat": 40.7851, "lon": -73.9683, "name": "Central Park, NY"}
    },
    {
        "id": "goldfinch",
        "category": "Bird",
        "name": "American Goldfinch",
        "video": "/test_assets/goldfinch_feed.mp4",
        "image": "/test_assets/goldfinch.jpg",
        "audio": "/test_assets/goldfinch_song.wav",
        "gps": {"lat": 37.7456, "lon": -119.5936, "name": "Yosemite Valley, CA"}
    },
    {
        "id": "swallow",
        "category": "Bird",
        "name": "Barn Swallow",
        "video": "/test_assets/barn_swallow_feed.mp4",
        "image": "/test_assets/barn_swallow.jpg",
        "audio": "/test_assets/barn_swallow_song.wav",
        "gps": {"lat": 40.7851, "lon": -73.9683, "name": "Central Park, NY"}
    },
    {
        "id": "bluejay",
        "category": "Bird",
        "name": "Blue Jay",
        "video": "/test_assets/blue_jay_feed.mp4",
        "image": "/test_assets/blue_jay.jpg",
        "audio": "/test_assets/blue_jay_song.wav",
        "gps": {"lat": 42.3601, "lon": -71.0589, "name": "Boston Woods, MA"}
    },
    {
        "id": "poison_ivy",
        "category": "Plant",
        "name": "Poison Ivy",
        "video": "/test_assets/poison_ivy_feed.mp4",
        "image": "/test_assets/non_birds/poison_ivy.jpg",
        "audio": None,
        "gps": {"lat": 39.0458, "lon": -76.6413, "name": "Severn Run Forest, MD"}
    },
    {
        "id": "death_cap",
        "category": "Fungus",
        "name": "Death Cap",
        "video": "/test_assets/death_cap_feed.mp4",
        "image": "/test_assets/non_birds/death_cap.jpg",
        "audio": None,
        "gps": {"lat": 37.8715, "lon": -122.2730, "name": "Berkeley Oak Grove, CA"}
    },
    {
        "id": "dandelion",
        "category": "Plant",
        "name": "Common Dandelion",
        "video": "/test_assets/dandelion_feed.mp4",
        "image": "/test_assets/non_birds/dandelion.jpg",
        "audio": None,
        "gps": {"lat": 41.8781, "lon": -87.6298, "name": "Chicago Meadow, IL"}
    },
    {
        "id": "monarch",
        "category": "Insect",
        "name": "Monarch Butterfly",
        "video": "/test_assets/monarch_feed.mp4",
        "image": "/test_assets/non_birds/monarch.jpg",
        "audio": None,
        "gps": {"lat": 36.6183, "lon": -121.9166, "name": "Pacific Grove Sanctuary, CA"}
    },
    {
        "id": "hawk",
        "category": "Bird",
        "name": "Red-tailed Hawk",
        "video": "/test_assets/hawk_feed.mp4",
        "image": "/test_assets/hawk.jpg",
        "audio": "/test_assets/hawk_song.wav",
        "gps": {"lat": 36.0544, "lon": -112.1401, "name": "Grand Canyon, AZ"}
    },
    {
        "id": "song_sparrow",
        "category": "Bird",
        "name": "Song Sparrow",
        "video": "/test_assets/song_sparrow_feed.mp4",
        "image": "/test_assets/song_sparrow.jpg",
        "audio": "/test_assets/song_sparrow_song.wav",
        "gps": {"lat": 38.9784, "lon": -76.4922, "name": "Chesapeake Bay, MD"}
    },
    {
        "id": "stinging_nettle",
        "category": "Plant",
        "name": "Stinging Nettle",
        "video": "/test_assets/stinging_nettle_feed.mp4",
        "image": "/test_assets/non_birds/stinging_nettle.jpg",
        "audio": None,
        "gps": {"lat": 44.0582, "lon": -121.3153, "name": "Cascade Foothills, OR"}
    },
    {
        "id": "chanterelle",
        "category": "Fungus",
        "name": "Golden Chanterelle",
        "video": "/test_assets/chanterelle_feed.mp4",
        "image": "/test_assets/non_birds/chanterelle.jpg",
        "audio": None,
        "gps": {"lat": 35.6532, "lon": -83.5070, "name": "Great Smoky Mtns, NC"}
    },
    {
        "id": "sandpiper",
        "category": "Bird",
        "name": "Baird's Sandpiper",
        "video": "/test_assets/sandpiper_feed.mp4",
        "image": "/test_assets/sandpiper.jpg",
        "audio": "/test_assets/sandpiper_song.wav",
        "gps": {"lat": 58.7552, "lon": -94.1121, "name": "Churchill Coast, MB"}
    },
    {
        "id": "gray_squirrel",
        "category": "Mammal",
        "name": "Eastern Gray Squirrel",
        "video": None,
        "image": "/test_assets/non_birds/gray_squirrel.jpg",
        "audio": None,
        "gps": {"lat": 40.7851, "lon": -73.9683, "name": "Central Park, NY"}
    },
    {
        "id": "garter_snake",
        "category": "Reptile",
        "name": "Common Garter Snake",
        "video": None,
        "image": "/test_assets/non_birds/garter_snake.jpg",
        "audio": None,
        "gps": {"lat": 42.4439, "lon": -76.5019, "name": "Ithaca Gorge, NY"}
    },
    {
        "id": "bullfrog",
        "category": "Amphibian",
        "name": "American Bullfrog",
        "video": None,
        "image": "/test_assets/non_birds/bullfrog.jpg",
        "audio": None,
        "gps": {"lat": 38.9072, "lon": -77.0369, "name": "Potomac Wetlands, DC"}
    }
]

# Shared controller instance (disable physical GPIO claim inside HTTP API worker by default)
controller = GemmadexController(
    enable_gpio=(os.getenv("GEMMADEX_SERVER_GPIO", "0") == "1"),
    bind_button_callbacks=False,
)

@app.get("/", response_class=HTMLResponse)
async def serve_index():
    index_file = WEB_DIR / "index.html"
    if index_file.exists():
        return HTMLResponse(content=index_file.read_text(encoding="utf-8"))
    return HTMLResponse(content="<h1>GemmaDex web UI not found (software/web/index.html)</h1>")

def _encounter_view(enc: Dict[str, Any]) -> Dict[str, Any]:
    """Encounter preset with media URLs blanked when the local demo file is absent."""
    out = dict(enc)
    for key in ("video", "image", "audio"):
        if out.get(key) and _demo_path(out[key]) is None:
            out[key] = None
    return out


@app.get("/api/simulation/encounters")
async def list_encounters():
    """Lists the encounter presets (GPS location + optional local demo media)."""
    return [_encounter_view(e) for e in WILD_ENCOUNTERS]

@app.get("/api/simulation/random")
async def get_random_encounter():
    """Returns a random encounter preset."""
    import random
    return _encounter_view(random.choice(WILD_ENCOUNTERS))

def _device_model() -> str:
    try:
        return Path("/proc/device-tree/model").read_text(errors="ignore").strip("\x00\n ") or "unknown"
    except Exception:
        return sys.platform


@app.get("/api/hardware")
async def get_hardware_status():
    """Returns CPU thermal, storage, memory and model-readiness telemetry."""
    # Thermal check
    temp = "N/A"
    temp_file = Path("/sys/class/thermal/thermal_zone0/temp")
    if temp_file.exists():
        temp = f"{int(temp_file.read_text()) / 1000.0:.1f}°C"

    # Disk & RAM
    total, used, free = shutil.disk_usage("/")
    ram_avail = "N/A"
    try:
        with open("/proc/meminfo") as f:
            for line in f:
                if "MemAvailable" in line:
                    ram_avail = f"{int(line.split()[1]) // 1024} MB"
                    break
    except Exception:
        pass

    gps_data = controller.gps.read_coordinates()

    return {
        "device": _device_model(),
        "models": {
            "llm": "Gemma 4 E2B-it (GGUF Q4_0) via llama.cpp",
            "vision": f"BioCLIP 2 ({getattr(controller.species_classifier, 'backend_name', 'unknown')})",
            "bioacoustics": "Perch 2.0 (ONNX)",
            "rag": f"Project NOMAD ({len(controller.rag.nomad_remedies)} entries) + {len(controller.rag.kb)} field cards",
            "segmentation": "Pillow specimen card (480x480 rounded crop)",
            "stt": "faster-whisper tiny.en (INT8)",
            "tts": "Piper VITS voice via ONNX Runtime",
        },
        "telemetry": {
            "cpu_temp": temp,
            "free_disk_gb": free // (1024**3),
            "avail_ram": ram_avail,
            "gps": gps_data
        },
        "capabilities": {
            "species_backend": getattr(controller.species_classifier, "backend_name", "unknown"),
            "perch_ready": bool(getattr(controller.perch, "is_ready", False)),
            "whisper_ready": bool(getattr(controller.audio, "has_whisper", False)),
            "piper_ready": bool(
                getattr(controller.audio, "_ort_session", None) is not None
                or (
                    shutil.which(getattr(controller.audio, "piper_bin", "piper") or "piper")
                    and getattr(controller.audio, "piper_model", None)
                    and os.path.exists(getattr(controller.audio, "piper_model", ""))
                )
            ),
            "wiki_cached_articles": controller.wiki.stats().get("cached_articles", 0),
        },
        "safety_note": SAFETY_NOTE,
        "presets": {
            "species": [p for p in [
                {"id": "cardinal", "name": "Northern Cardinal", "image": "/test_assets/cardinal.jpg", "audio": "/test_assets/cardinal_song.wav"},
                {"id": "goldfinch", "name": "American Goldfinch", "image": "/test_assets/goldfinch.jpg", "audio": "/test_assets/goldfinch_song.wav"},
                {"id": "swallow", "name": "Barn Swallow", "image": "/test_assets/barn_swallow.jpg", "audio": "/test_assets/barn_swallow_song.wav"},
                {"id": "bluejay", "name": "Blue Jay", "image": "/test_assets/blue_jay.jpg", "audio": "/test_assets/blue_jay_song.wav"}
            ] if _demo_path(p["image"]) is not None]
        }
    }

@app.post("/api/reset")
async def reset_gemmadex():
    """Wipes all saved observations, specimen cards, and journal records for a clean slate."""
    controller.db.reset_db()
    for sdir in [SPECIMENS_DIR, config.DATA_DIR / "specimens"]:
        if sdir.exists():
            for pattern in ("specimen_card_*.png", "acoustic_specimen_*.png", "caught_specimen_*.png"):
                for f in sdir.glob(pattern):
                    try:
                        f.unlink()
                    except Exception:
                        pass
    return {"status": "ok", "message": "Journal reset to 0 entries"}

@app.post("/api/scan")
async def scan_and_analyze(
    image: Optional[UploadFile] = File(None),
    audio: Optional[UploadFile] = File(None),
    question: Optional[str] = Form("What am I looking at?"),
    preset_id: Optional[str] = Form(None),
    encounter_id: Optional[str] = Form(None),
    mode: Optional[str] = Form("both"),
    geo_mode: Optional[str] = Form(None),
    latitude: Optional[float] = Form(None),
    longitude: Optional[float] = Form(None)
):
    """
    Core pipeline:
    1. Sensor analysis: Perch bioacoustics + GPS bioregion + BioCLIP 2 visual ID (+ geo prior).
    2. Specimen card: deterministic 480x480 rounded crop matching the classifier reticle.
    3. Grounded Gemma 4 narration, journal entry and Piper voice output.
    """
    t_start = time.time()
    steps = []
    
    enc_id = encounter_id or preset_id
    selected_enc = None
    if enc_id:
        for enc in WILD_ENCOUNTERS:
            if enc["id"] == enc_id:
                selected_enc = enc
                break

    # 1. Resolve Image Path
    img_path = None
    if mode != "sound_only":
        if image and image.filename:
            dest = _safe_upload_name("img", image.filename, ALLOWED_IMAGE_EXT)
            _save_upload(image, dest)
            img_path = str(dest)
        elif selected_enc and selected_enc.get("image"):
            demo = _demo_path(selected_enc["image"])
            img_path = str(demo) if demo else None
        
        if not img_path or not os.path.exists(img_path):
            img_path = controller.camera.capture_frame()
        steps.append({"step": "Visual Capture", "duration_ms": int((time.time() - t_start) * 1000)})

    # 2. Resolve Audio Path & Bioacoustic Analysis
    t0 = time.time()
    perch_summary = ""
    perch_detections = []
    spectrum_32 = [0.0] * 32
    top_species = None
    audio_path = None

    if mode != "image_only":
        if audio and audio.filename:
            dest_a = _safe_upload_name("aud", audio.filename, ALLOWED_AUDIO_EXT)
            _save_upload(audio, dest_a)
            audio_path = str(dest_a)
        elif selected_enc and selected_enc.get("audio"):
            demo_a = _demo_path(selected_enc["audio"])
            audio_path = str(demo_a) if demo_a else None

        if audio_path and os.path.exists(audio_path):
            from scipy.io import wavfile
            import numpy as np
            try:
                sr, a_data = wavfile.read(audio_path)
                mono_data = a_data if a_data.ndim == 1 else a_data[:, 0]
                norm_audio = mono_data.astype(np.float32) / 32768.0
                sample_window = norm_audio[:min(len(norm_audio), int(sr * 5))]
                if len(sample_window) > 0:
                    raw_fft = np.abs(np.fft.rfft(sample_window))
                    bands = np.array_split(raw_fft, 32)
                    mean_bands = [float(np.mean(b)) for b in bands]
                    peak = max(mean_bands) if max(mean_bands) > 0 else 1.0
                    spectrum_32 = [round(b / peak, 3) for b in mean_bands]

                detections = controller.perch.classify_audio(a_data, sample_rate=sr, top_k=3, birds_only=True)
                perch_detections = detections
                perch_summary = controller.perch.format_detection_summary(detections)
                if detections:
                    top_species = detections[0]
                steps.append({"step": "Google Perch Bioacoustics", "duration_ms": int((time.time() - t0) * 1000)})
            except Exception as e:
                print(f"⚠️ Audio read error: {e}")
        else:
            perch_summary = "No acoustic vocalizations detected in audio feed (Silent / Non-avian specimen)."

    # 3. GPS & Biome
    lat = latitude if latitude is not None else (selected_enc["gps"]["lat"] if selected_enc and selected_enc.get("gps") else controller.gps.latitude)
    lon = longitude if longitude is not None else (selected_enc["gps"]["lon"] if selected_enc and selected_enc.get("gps") else controller.gps.longitude)
    biome = controller.gps.identify_biome(lat, lon)
    gps_info = {"latitude": lat, "longitude": lon, "biome": biome}

    # 4. Acoustic evidence only. Knowledge lookup is deliberately DEFERRED until
    #    after visual identification - injecting the regional species list up
    #    front caused the model to pick from the list instead of reading the
    #    image (Poison Ivy was being reported as Goldenrod).
    nomad_cards = []
    if top_species:
        nomad_cards = controller.rag.search_nomad(top_species["species_scientific"], limit=2)

    # 5. STAGE 1: species identification, in parallel with segmentation.
    #    This used to be a Gemma vision call costing 37-59s that also named
    #    species unreliably (it called a textbook Death Cap a "Chanterelle").
    #    It is now a dedicated fine-grained classifier: ~130ms, and it abstains
    #    instead of guessing when it does not know.
    t0 = time.time()
    is_acoustic = (img_path is None or mode == "sound_only")

    import concurrent.futures

    def run_identify():
        if is_acoustic or not img_path:
            return None
        return controller.species_classifier.classify(img_path)

    def run_segmentation(crop_frac: float = 1.0):
        if not is_acoustic and img_path:
            return controller.capture_engine.capture_visual_specimen(img_path, crop_frac=crop_frac)
        else:
            return controller.capture_engine.capture_acoustic_specimen(
                top_species["species_common"] if top_species else "Ambient Specimen",
                top_species["species_scientific"] if top_species else "Avis incertus",
                confidence_pct=top_species["confidence_pct"] if top_species else 95.0
            )

    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as seg_executor:
        ident = run_identify()
        backend_label = ident.get("backend", "species classifier") if ident else "species classifier"
        steps.append({"step": f"Stage 1: Species classification ({backend_label})",
                      "duration_ms": int((time.time() - t0) * 1000)})

        crop_frac = float((ident or {}).get("subject_crop_frac", 1.0) or 1.0)
        active_geo_mode = (geo_mode or getattr(controller, "geo_mode", "ranking")).lower()
        geo_reason = ""

        # STAGE 1.5: geographic re-ranking (geo_mode "ranking" or "both")
        if active_geo_mode in ("ranking", "both") and ident and ident.get("certainty") != "unknown" and lat is not None and lon is not None:
            t_geo = time.time()
            geo_result = controller.geo_prior.rerank_candidates(
                ident.get("candidates", []),
                lat=lat, lon=lon,
                certain_threshold=controller.species_classifier.certain,
                possible_threshold=controller.species_classifier.possible
            )
            if geo_result.get("applied_geo"):
                ident["candidates"] = geo_result["candidates"]
                ident["best"] = geo_result["best"]
                ident["certainty"] = geo_result["certainty"]
                ident["margin"] = geo_result["margin"]
                best_cand = geo_result.get("best")
                if best_cand:
                    geo_reason = best_cand.get("geo_reason", "")
                steps.append({
                    "step": f"Stage 1.5: Geo-prior re-ranking ({geo_result.get('current_realm', '')})",
                    "duration_ms": int((time.time() - t_geo) * 1000)
                })

        species_common = ""
        species_scientific = ""
        species_category = ""
        certainty = "unknown"
        visual_candidates = []

        if ident:
            certainty = ident.get("certainty", "unknown")
            visual_candidates = ident.get("candidates", [])
            best = ident.get("best")
            if best:
                species_scientific = best.get("scientific", "")
                # The classifier speaks in binomials; the screen needs a real name.
                candidate_common = best.get("common", "")
                species_common = controller.resolve_common_name(
                    species_scientific, candidate_common=candidate_common)
                species_category = best.get("category", "") or {"birds": "Bird", "insects": "Insect",
                                    "plants": "Plant"}.get(best.get("domain", ""), "")
                conf = best.get("confidence", 0.0)
                margin = best.get("margin", conf)
                print(f"🔬 Classifier ({backend_label} [geo={active_geo_mode}]): {species_scientific} "
                      f"(margin={margin:.3f}, {certainty})")
            else:
                print(f"🔬 Classifier abstained ({certainty}) - "
                      f"no species will be asserted")

        # Acoustic detections are independent sensor evidence. A bird heard clearly
        # outranks a visual the classifier was not confident about.
        if top_species and certainty != "certain":
            species_common = top_species["species_common"]
            species_scientific = top_species["species_scientific"]
            species_category = "Bird"
            certainty = "certain"
            print(f"🔊 Acoustic ID overrides weak visual: {species_common}")

        # Abstention gate: never invent a specimen card or log an unidentified
        # scan into journal.db (see docs/SAFETY.md).
        if not species_scientific and not species_common:
            from species_classifier import ABSTAIN_NOT_RECOGNIZED, abstain_guidance

            abstain_reason = (ident or {}).get("abstain_reason") or ABSTAIN_NOT_RECOGNIZED
            guidance = (ident or {}).get("guidance") or abstain_guidance(abstain_reason)
            sharp = getattr(controller, "sharp", None)
            if sharp is not None and hasattr(sharp, "render_unidentified_card"):
                try:
                    sharp.render_unidentified_card(
                        reason=guidance.get("message", "No organism identified."),
                        hint=guidance.get("hint", "Move closer & center subject."),
                        title=guidance.get("title", "Not Identified"),
                        status_label=guidance.get("status", "NO MATCH"),
                    )
                except Exception as e:
                    print(f"⚠️ Sharp unidentified card render error: {e}")

            total_latency_ms = int((time.time() - t_start) * 1000)
            return {
                "status": "abstained",
                "identified": False,
                "dex_number": None,
                "species_common": guidance.get("title", "Not Identified"),
                "species_scientific": "",
                "gemma_raw": "",
                "voice_entry": guidance.get("message", "No organism identified."),
                "bioacoustics": perch_summary if top_species else "Visual Spectrum [Silent]",
                "perch_detections": perch_detections,
                "spectrum_32": spectrum_32,
                "cutout_url": None,
                "badge_url": None,
                "audio_url": None,
                "gps": gps_info,
                "nomad_survival_cards": [],
                "safety_note": SAFETY_NOTE,
                "certainty": "unknown",
                "abstain_reason": abstain_reason,
                "guidance": guidance,
                "visual_candidates": visual_candidates,
                "geo_mode": active_geo_mode,
                "geo_reason": geo_reason,
                "latency_ms": total_latency_ms,
                "pipeline_steps": steps,
            }

        # Render the rounded specimen card concurrently with Stage 2 narration.
        f_seg = seg_executor.submit(run_segmentation, crop_frac)

        # 6. Knowledge grounding for the species we ACTUALLY identified.
        t0 = time.time()
        knowledge_context = controller.build_knowledge_context(
            species_common, species_scientific)
        steps.append({"step": "Knowledge grounding (field-card RAG + Wikipedia)",
                      "duration_ms": int((time.time() - t0) * 1000)})

        if not nomad_cards and (species_scientific or species_common):
            nomad_cards = controller.rag.search_nomad(
                species_scientific or species_common, limit=2)

        # 7. STAGE 2: grounded narration.
        #    In 'both' mode, if Stage 1.5 already resolved the candidate with high
        #    margin (certainty == 'certain'), we go straight to fast single-species
        #    narration; we only invoke multi-candidate LLM disambiguation when
        #    candidates remain ambiguous (certainty != 'certain') or in pure 'llm' mode.
        t0 = time.time()
        needs_llm_geo = (
            active_geo_mode == "llm" or (active_geo_mode == "both" and ident.get("margin", 0.0) < 0.54)
        )
        if needs_llm_geo and ident and visual_candidates and len(visual_candidates) > 1 and not top_species and lat is not None:
            geo_decision = controller.describe_species_with_geo_disambiguation(
                candidates=visual_candidates,
                gps_info=gps_info,
                category=species_category,
                knowledge_context=knowledge_context
            )
            if geo_decision.get("scientific"):
                species_scientific = geo_decision["scientific"]
                if geo_decision.get("species"):
                    species_common = geo_decision["species"]
                if geo_decision.get("category"):
                    species_category = geo_decision["category"]
                if certainty == "unknown":
                    certainty = "possible"
                if geo_decision.get("geo_reason"):
                    geo_reason = geo_decision["geo_reason"]
            voice_entry = geo_decision.get("voice_entry", "")
            steps.append({"step": "Stage 2: Grounded narration & Geo-disambiguation (Gemma 4)",
                          "duration_ms": int((time.time() - t0) * 1000)})
        else:
            voice_entry = controller.describe_species(
                common=species_common,
                scientific=species_scientific,
                category=species_category,
                knowledge_context=knowledge_context,
                gps_info=gps_info,
                certainty=certainty,
            )
            steps.append({"step": "Stage 2: Grounded narration (text-only)",
                          "duration_ms": int((time.time() - t0) * 1000)})

        # Collect background cutout segmentation result (already finished during Stage 2!)
        cutout_path = f_seg.result()
        static_cutout = SPECIMENS_DIR / Path(cutout_path).name
        if not static_cutout.exists():
            shutil.copy(cutout_path, static_cutout)
        cutout_url = f"/static/specimens/{static_cutout.name}"

    # When nothing was identified we must not leave the name blank, or the UI
    # will render an empty specimen card as though it were a real result.
    display_common = species_common or "Unidentified specimen"

    gemma_response = (
        f"[SPECIES]: {display_common}\n"
        f"[SCIENTIFIC]: {species_scientific or 'Unknown'}\n"
        f"[CATEGORY]: {species_category or 'Unknown'}\n"
        f"[VOICE_ENTRY]: {voice_entry}"
    )

    # 8. Persist to the field journal. The legacy parser is kept for DB logging
    #    and dex numbering only - the Stage 1/2 outputs are authoritative, so we
    #    do not let it overwrite them.
    logged_entry, dex_num, parsed_common, parsed_sci = controller.parse_and_log_response(
        response_text=gemma_response, image_path=img_path, audio_evidence=perch_summary if top_species else "Visual Spectrum [Silent]", cutout_path=cutout_path, latitude=lat, longitude=lon, is_acoustic=is_acoustic, visual_target=selected_enc
    )
    if not voice_entry:
        voice_entry = logged_entry

    # 8. Synthesize Audio
    t0 = time.time()
    tts_wav_name = f"tts_{dex_num.replace('#', '')}_{time.time_ns() // 1_000}.wav"
    tts_wav_path = AUDIO_OUT_DIR / tts_wav_name
    controller.audio.speak(voice_entry, output_wav=str(tts_wav_path))
    audio_url = f"/static/audio/{tts_wav_name}" if tts_wav_path.exists() and tts_wav_path.stat().st_size > 0 else None
    steps.append({"step": "Piper Neural TTS", "duration_ms": int((time.time() - t0) * 1000)})

    # 9. Persistent E-Ink Badge
    eink_badge_path = BADGES_DIR / f"badge_{dex_num.replace('#', '')}.png"
    shutil.copy("/tmp/gemmadex/eink_badge.png", eink_badge_path)
    badge_url = f"/static/badges/{eink_badge_path.name}"

    if not species_common or "Unknown" in species_common or "No visual" in species_common:
        if top_species:
            species_common = top_species["species_common"]
            species_scientific = top_species["species_scientific"]
        elif parsed_common and parsed_common != "Unknown":
            species_common = parsed_common
            species_scientific = "" if parsed_sci == "Unknown" else parsed_sci
        else:
            species_common = "Unidentified Organism"
            species_scientific = ""

    if not species_scientific and parsed_sci and parsed_sci != "Unknown":
        species_scientific = parsed_sci

    total_latency_ms = int((time.time() - t_start) * 1000)

    return {
        "status": "success",
        "identified": True,
        "abstain_reason": None,
        "guidance": None,
        "dex_number": dex_num,
        "species_common": species_common,
        "species_scientific": species_scientific,
        "gemma_raw": gemma_response,
        "voice_entry": voice_entry,
        "bioacoustics": perch_summary if top_species else "Visual Spectrum [Silent]",
        "perch_detections": perch_detections,
        "spectrum_32": spectrum_32,
        "cutout_url": cutout_url,
        "badge_url": badge_url,
        "audio_url": audio_url,
        "gps": gps_info,
        "nomad_survival_cards": nomad_cards,
        "safety_note": SAFETY_NOTE,
        # Lets the UI mark a hedged guess as such instead of presenting every
        # result with the same authority.
        "certainty": certainty,
        "visual_candidates": visual_candidates,
        "geo_mode": active_geo_mode,
        "geo_reason": geo_reason,
        "latency_ms": total_latency_ms,
        "pipeline_steps": steps
    }

@app.get("/api/geo_mode")
async def get_geo_mode():
    """Returns active geo-prior configuration mode (off, ranking, llm, both)."""
    return {"geo_mode": getattr(controller, "geo_mode", "ranking")}

@app.post("/api/geo_mode")
async def set_geo_mode(mode: str = Form(...)):
    """Sets the active geo-prior configuration mode."""
    mode = mode.lower().strip()
    if mode in ("off", "ranking", "llm", "both"):
        controller.geo_mode = mode
        return {"status": "success", "geo_mode": mode}
    return {"status": "error", "message": f"Invalid mode: {mode}. Must be one of: off, ranking, llm, both"}

@app.get("/api/journal")
async def get_journal():
    """Returns all captured specimens in SQLite journal."""
    entries = controller.db.get_all_entries()
    for e in entries:
        cut = str(e.get("cutout_path") or "").strip()
        if cut:
            p = Path(cut)
            if p.exists():
                static_dest = SPECIMENS_DIR / p.name
                if not static_dest.exists():
                    try:
                        shutil.copy(p, static_dest)
                    except Exception:
                        pass
                if static_dest.exists():
                    e["cutout_url"] = f"/static/specimens/{static_dest.name}"
    return entries

@app.get("/api/nomad/search")
async def search_nomad(q: str):
    """Searches Project NOMAD natural remedies and survival collections."""
    return controller.rag.search_nomad(q, limit=10)

@app.post("/api/ask")
async def ask_gemmadex(
    question: Optional[str] = Form(None),
    audio: Optional[UploadFile] = File(None),
    species: Optional[str] = Form(None),
    latitude: Optional[float] = Form(None),
    longitude: Optional[float] = Form(None)
):
    """
    Voice / Text Natural History & Survival Inquiry Endpoint:
    Queries Project NOMAD RAG + Gemma 4 and speaks response via Piper TTS.
    """
    user_q = question or ""
    # If audio is uploaded, transcribe with Whisper
    if audio:
        audio_bytes = await audio.read(MAX_UPLOAD_BYTES + 1)
        if len(audio_bytes) > MAX_UPLOAD_BYTES:
            raise HTTPException(status_code=413, detail="Upload too large")
        tmp_audio = UPLOADS_DIR / f"inquiry_{time.time_ns() // 1_000}.wav"
        with open(tmp_audio, "wb") as f:
            f.write(audio_bytes)
        try:
            from scipy.io import wavfile
            import numpy as np
            sr, a_data = wavfile.read(str(tmp_audio))
            mono_data = a_data if a_data.ndim == 1 else a_data[:, 0]
            norm_audio = mono_data.astype(np.float32) / 32768.0
            transcribed = controller.audio.transcribe(norm_audio, sample_rate=sr)
            if transcribed:
                user_q = transcribed
        except Exception as e:
            print(f"⚠️ STT transcription error: {e}")

    if not user_q:
        user_q = "What are the survival traits, foraging safety, and diagnostic markers of this organism?"

    lat = latitude if latitude is not None else controller.gps.latitude
    lon = longitude if longitude is not None else controller.gps.longitude
    biome = controller.gps.identify_biome(lat, lon)
    gps_info = {"latitude": lat, "longitude": lon, "biome": biome}

    res = controller.ask_field_question(user_q, species_context=species, gps_info=gps_info)

    # Synthesize speech via Piper Neural TTS
    audio_filename = f"ask_resp_{time.time_ns() // 1_000}.wav"
    audio_path = AUDIO_OUT_DIR / audio_filename
    controller.audio.speak(res["answer"], output_wav=str(audio_path))
    audio_url = f"/static/audio/{audio_filename}" if audio_path.exists() and audio_path.stat().st_size > 0 else None

    return {
        "question": user_q,
        "answer": res["answer"],
        "audio_url": audio_url,
        "nomad_matches": res.get("nomad_matches", []),
        "safety_note": res.get("safety_note", ""),
    }

if __name__ == "__main__":
    import uvicorn

    parser = argparse.ArgumentParser(description="GemmaDex web/API server")
    parser.add_argument("--host", default=config.BIND_HOST,
                        help="bind address (default 127.0.0.1; use 0.0.0.0 only on a trusted LAN: no auth)")
    parser.add_argument("--port", type=int, default=config.BIND_PORT)
    args = parser.parse_args()
    if args.host not in ("127.0.0.1", "localhost", "::1"):
        print(f"⚠️ Serving on {args.host}:{args.port} without authentication. Anyone on this network can "
              "read the journal, upload files and reset it.")
    uvicorn.run(app, host=args.host, port=args.port)
