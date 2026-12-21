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
Perch bioacoustics engine for GemmaDex.

Runs Google's Perch 2.0 bird-vocalization classifier (ONNX conversion) with
ONNX Runtime for offline species identification from audio recordings.
"""

import os
import csv
import logging
from pathlib import Path
from typing import List, Dict, Any, Optional, Tuple

import numpy as np
import scipy.signal

import config

logger = logging.getLogger("gemmadex.perch")

# Defaults are resolved lazily via config (PERCH_DIR env var, RAM copy, models dir).
DEFAULT_MODEL_PATH = "perch_v2.onnx"
DEFAULT_LABELS_PATH = "labels.csv"
DEFAULT_EBIRD_PATH = "perch_v2_ebird_classes.csv"


def _resolve_perch_asset(explicit_path: str, default_name: str, filename: str) -> Path:
    """Returns an explicit path if given, otherwise searches the configured model dirs."""
    if explicit_path and explicit_path != default_name:
        return Path(explicit_path)
    candidates = [d / filename for d in config.model_search_dirs("perch", "PERCH_DIR")]
    for cand in candidates:
        if cand.exists():
            return cand
    return config.model_dir("perch") / filename

# Common North American & Global bird scientific-to-common name lookup
COMMON_NAMES = {
    "Cardinalis cardinalis": "Northern Cardinal",
    "Spinus tristis": "American Goldfinch",
    "Turdus migratorius": "American Robin",
    "Poecile atricapillus": "Black-capped Chickadee",
    "Cyanocitta cristata": "Blue Jay",
    "Zenaida macroura": "Mourning Dove",
    "Sitta carolinensis": "White-breasted Nuthatch",
    "Melospiza melodia": "Song Sparrow",
    "Haemorhous mexicanus": "House Finch",
    "Passer domesticus": "House Sparrow",
    "Sturnus vulgaris": "European Starling",
    "Agelaius phoeniceus": "Red-winged Blackbird",
    "Corvus brachyrhynchos": "American Crow",
    "Dryocopus pileatus": "Pileated Woodpecker",
    "Picoides pubescens": "Downy Woodpecker",
    "Melanerpes carolinus": "Red-bellied Woodpecker",
    "Buteo jamaicensis": "Red-tailed Hawk",
    "Haliaeetus leucocephalus": "Bald Eagle",
    "Anas platyrhynchos": "Mallard",
    "Branta canadensis": "Canada Goose",
    "Cathartes aura": "Turkey Vulture",
    "Ardea herodias": "Great Blue Heron",
    "Colaptes auratus": "Northern Flicker",
    "Hirundo rustica": "Barn Swallow",
    "Bombycilla cedrorum": "Cedar Waxwing",
    "Pipilo erythrophthalmus": "Eastern Towhee",
    "Sialia sialis": "Eastern Bluebird",
    "Spizella passerina": "Chipping Sparrow",
    "Mimus polyglottos": "Northern Mockingbird",
    "Troglodytes aedon": "House Wren",
    "Setophaga coronata": "Yellow-rumped Warbler",
    "Setophaga petechia": "Yellow Warbler",
    "Geothlypis trichas": "Common Yellowthroat",
    "Strix varia": "Barred Owl",
    "Bubo virginianus": "Great Horned Owl",
    "Megascops asio": "Eastern Screech-Owl",
    "Pandion haliaetus": "Osprey",
    "Falco sparverius": "American Kestrel",
    "Calidris bairdii": "Baird's Sandpiper",
    "Patagioenas fasciata": "Band-tailed Pigeon",
}

class PerchEngine:
    SAMPLE_RATE = 32000
    WINDOW_SAMPLES = 160000  # 5.0 seconds @ 32 kHz

    def __init__(
        self,
        model_path: str = DEFAULT_MODEL_PATH,
        labels_path: str = DEFAULT_LABELS_PATH,
        ebird_path: str = DEFAULT_EBIRD_PATH,
        threshold: float = 0.10
    ):
        self.model_path = _resolve_perch_asset(model_path, DEFAULT_MODEL_PATH, "perch_v2.onnx")
        self.labels_path = _resolve_perch_asset(labels_path, DEFAULT_LABELS_PATH, "labels.csv")
        self.ebird_path = _resolve_perch_asset(ebird_path, DEFAULT_EBIRD_PATH, "perch_v2_ebird_classes.csv")
        self.threshold = threshold
        self.session = None
        self.labels: List[str] = []
        self.ebird_codes: List[str] = []

        self._load_labels()
        self._init_model()

    def _load_labels(self):
        """Loads species labels and eBird codes."""
        if self.labels_path.exists():
            with open(self.labels_path, "r", encoding="utf-8") as f:
                reader = csv.reader(f)
                header = next(reader, None)  # e.g., 'inat2024_fsd50k'
                self.labels = [row[0].strip() for row in reader if row]
            print(f"🦜 Loaded {len(self.labels)} species labels for Perch.")
        else:
            print(f"⚠️ Perch labels file not found at {self.labels_path}.")

        if self.ebird_path.exists():
            with open(self.ebird_path, "r", encoding="utf-8") as f:
                reader = csv.reader(f)
                _ = next(reader, None)
                self.ebird_codes = [row[0].strip() for row in reader if row]

    def _init_model(self):
        """Initializes ONNX Runtime inference session."""
        if not self.model_path.exists():
            print(f"⚠️ Perch ONNX model not found at {self.model_path}.")
            return

        try:
            import onnxruntime as ort
            opts = ort.SessionOptions()
            opts.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
            opts.intra_op_num_threads = 4
            self.session = ort.InferenceSession(
                str(self.model_path),
                sess_options=opts,
                providers=["CPUExecutionProvider"]
            )
            print(f"✅ Google Perch v2 bioacoustics model loaded ({self.model_path.name}).")
        except Exception as e:
            print(f"❌ Failed to initialize Perch ONNX model: {e}")

    @property
    def is_ready(self) -> bool:
        return self.session is not None and len(self.labels) > 0

    def preprocess_audio(self, audio: np.ndarray, orig_sr: int) -> np.ndarray:
        """
        Resamples audio to 32 kHz, ensures mono, applies peak normalization,
        and pads/crops to 160,000 samples (5.0 seconds).
        """
        if audio.ndim > 1:
            audio = np.mean(audio, axis=1)

        # Convert to float32 normalized [-1.0, 1.0]
        if np.issubdtype(audio.dtype, np.integer):
            audio = audio.astype(np.float32) / 32768.0
        else:
            audio = audio.astype(np.float32)

        # Resample if original sample rate is not 32 kHz
        if orig_sr != self.SAMPLE_RATE:
            num_samples = int(len(audio) * float(self.SAMPLE_RATE) / orig_sr)
            audio = scipy.signal.resample(audio, num_samples).astype(np.float32)

        # Peak normalization (target peak 0.25 as recommended by Google Perch,
        # capped at 12x gain so quiet ambient ADC floor is never boosted into white noise)
        max_val = float(np.max(np.abs(audio))) if len(audio) > 0 else 0.0
        if max_val > 1e-4:
            gain = min(12.0, 0.25 / max_val)
            audio = audio * gain

        # Pad or crop to WINDOW_SAMPLES
        if len(audio) < self.WINDOW_SAMPLES:
            padded = np.zeros(self.WINDOW_SAMPLES, dtype=np.float32)
            padded[:len(audio)] = audio
            audio = padded
        elif len(audio) > self.WINDOW_SAMPLES:
            # Use the first 5 seconds or the highest energy 5-second slice
            audio = audio[:self.WINDOW_SAMPLES]

        return audio.reshape(1, self.WINDOW_SAMPLES)

    def classify_audio(
        self,
        audio: np.ndarray,
        sample_rate: int = 16000,
        top_k: int = 3,
        birds_only: bool = True
    ) -> List[Dict[str, Any]]:
        """
        Runs Perch classification on the provided audio array.
        Returns a list of dicts with detected species and confidence scores.
        """
        if not self.is_ready or audio is None or len(audio) < 1600:
            return []

        raw = np.asarray(audio)
        if raw.ndim > 1:
            raw = np.mean(raw, axis=1)
        raw_f32 = (raw.astype(np.float32) / 32768.0) if np.issubdtype(raw.dtype, np.integer) else raw.astype(np.float32)

        # Reject silent / unconnected-mic / near-silent ambient buffers before Perch inference
        # (pure zeros produce nocturnal owl bias logits > 2.0 in perch_v2.onnx!).
        peak = float(np.max(np.abs(raw_f32)))
        rms = float(np.sqrt(np.mean(raw_f32 * raw_f32)))
        if peak < 5e-3 or rms < 5e-4:
            return []

        processed_input = self.preprocess_audio(raw_f32, sample_rate)

        # Perch inference
        try:
            outputs = self.session.run(["label"], {"inputs": processed_input})
            logits = outputs[0][0]  # shape: (14795,)
        except Exception as e:
            print(f"❌ Perch inference failed: {e}")
            return []

        # Sort indices by raw logit descending
        sorted_indices = np.argsort(logits)[::-1]

        # Non-bird acoustic background gate (FSD50K non-binomial labels contain '_' or 1 word,
        # e.g. 'Human_voice', 'Music', 'Alarm', whereas Latin species binomials contain a space!):
        # If an FSD50K background sound dominates the raw Perch logits, abstain cleanly!
        best_fsd_noise_logit = -1e9
        best_bird_logit = -1e9
        for idx in sorted_indices[:32]:
            sci_lbl = self.labels[idx] if idx < len(self.labels) else ""
            ebird = self.ebird_codes[idx] if idx < len(self.ebird_codes) else ""
            is_bird = (ebird != "no_ebird_code" and bool(ebird))
            is_fsd_noise = (not is_bird) and (" " not in sci_lbl or "_" in sci_lbl)
            val = float(logits[idx])
            if is_bird:
                if val > best_bird_logit:
                    best_bird_logit = val
            elif is_fsd_noise:
                if val > best_fsd_noise_logit:
                    best_fsd_noise_logit = val

        if birds_only:
            # Genuine field bird recordings produce logits 8.4 - 14.5 in perch_v2.onnx,
            # whereas broadband white noise / room hum produces owl bias logits ~6.0 - 7.9.
            if best_bird_logit < 8.0:
                return []
            if best_fsd_noise_logit > best_bird_logit - 0.25 and best_bird_logit < 9.5:
                return []

        # Filter candidate bird classes above positive logit threshold
        min_cand_logit = 6.0 if birds_only else 3.5
        candidate_indices = []
        for idx in sorted_indices:
            if logits[idx] < min_cand_logit:
                break
            scientific = self.labels[idx] if idx < len(self.labels) else ""
            ebird = self.ebird_codes[idx] if idx < len(self.ebird_codes) else ""
            is_bird = (ebird != "no_ebird_code" and bool(ebird))
            if birds_only and not is_bird:
                continue
            candidate_indices.append(idx)
            if len(candidate_indices) >= top_k:
                break

        if not candidate_indices:
            return []

        # Relative softmax normalization across candidate detections
        # Prevents sigmoid saturation (e.g. 100% Cardinal AND 100% Crow)
        cand_logits = np.array([logits[i] for i in candidate_indices], dtype=np.float32)
        exp_logits = np.exp(cand_logits - np.max(cand_logits))
        relative_probs = exp_logits / np.sum(exp_logits)

        results = []
        for rank, idx in enumerate(candidate_indices):
            rel_score = float(relative_probs[rank])
            scientific = self.labels[idx] if idx < len(self.labels) else f"Species #{idx}"
            ebird = self.ebird_codes[idx] if idx < len(self.ebird_codes) else "no_ebird_code"
            is_bird = (ebird != "no_ebird_code" and bool(ebird))
            common = COMMON_NAMES.get(scientific, scientific.replace("_", " "))
            category = "Bird" if is_bird else "Fauna/Acoustic"

            results.append({
                "species_common": common,
                "species_scientific": scientific,
                "category": category,
                "confidence": rel_score,
                "confidence_pct": round(rel_score * 100.0, 1),
                "raw_logit": round(float(logits[idx]), 2),
                "ebird_code": ebird,
                "class_index": int(idx)
            })

        return results

    def format_detection_summary(self, detections: List[Dict[str, Any]]) -> str:
        """Formats detections into a natural string for Gemmadex display and LLM prompts."""
        if not detections:
            return "No distinct bird vocalizations identified."

        top = detections[0]
        summary = f"Identified {top['species_common']} ({top['species_scientific']}) with {top['confidence_pct']}% acoustic confidence."
        if len(detections) > 1:
            alternatives = [f"{d['species_common']} ({d['confidence_pct']}%)" for d in detections[1:]]
            summary += f" Secondary candidates: {', '.join(alternatives)}."
        return summary
