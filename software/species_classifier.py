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
Fine-grained species classifier for Gemmadex.

ARCHITECTURE
------------
BioCLIP-2 (ViT-L/14, 867k taxa, TreeOfLife-200M) is the primary taxonomic engine:
- Full global coverage spanning Plants, Insects, Animals, and 51,406 Fungi taxa
- Measured inference on Pi 5 CPU: ~1.97s image encode + ~0.35s 867k dot product = ~2.3s
- Scale-free separation metric: margin = top1 / (top1 + top2)
- Global operating thresholds (calibrated on 636 iNaturalist field photos):
    certain >= 0.75  (73% coverage, 94.6% precision, zero bird/amphibian misses)
    possible >= 0.50 (hedged candidate display; MARGIN_POSSIBLE)
    < 0.50           (abstain / unknown - safe deterministic behavior)

FIELD DECISION LAYER
--------------------
Three failure modes were seen in the field: a spider named for a plant, a
follicle mite named for a dog, and confident guesses on cluttered frames with
no single subject. The decision layer adds three species-agnostic checks:

1. Field-observability prior (bioclip_backend.field_prior_for_lineage):
   microscopic / internal taxa are removed and tiny host-dwelling
   ectoparasites are down-weighted before the softmax, so a dog can no longer
   be "stolen" by parasites whose training photos show dogs.
2. Hierarchical coherence: the top species must belong to a class (and
   kingdom) that holds most of the probability mass across ALL 867k taxa.
   When "some plant" and "some arachnid" split the belief, the species-level
   winner is an artifact of clutter, so we abstain with `needs_focus`.
3. Reticle zoom check, run ONLY when the full frame is not already certain:
   a second encode of the centre 60% crop. If the zoomed subject is clear and
   agrees, it is accepted (the subject was just small); if the two views
   disagree on what kind of organism is there, we abstain with `needs_focus`.
   A clear scan therefore still costs one encode (~2.3 s on Pi 5); only
   ambiguous scans pay for the second (~+2.0 s).

Abstentions carry a machine-readable `abstain_reason` and friendly guidance:
  needs_focus     "Focus on one subject"  (cluttered / ambiguous framing)
  not_recognized  "Not identified"        (clear frame, no confident match)
  no_subject      "No organism found"     (blank wall, sky, darkness)

When BioCLIP-2 models/embeddings are not installed, falls back cleanly to Google's
AIY Natural World classifiers (MobileNetV2, ~12MB, 4,086 taxa).
"""

import csv
import os
import time
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
from PIL import Image

import config

# OpenCV Zoo YuNet face detector (MIT license, ~228 KB ONNX) used to recognize
# portrait self-scans (TreeOfLife-200M has few close-up human portraits).
YUNET_FILENAME = "face_detection_yunet_2023mar.onnx"
# Minimum face bounding-box area fraction for portrait detection:
# standard when BioCLIP simply did not match, stricter on cluttered scenes so a
# small bystander in the background does not override `needs_focus`.
HUMAN_PORTRAIT_MIN_AREA = 0.035
HUMAN_PORTRAIT_NEEDS_FOCUS_MIN_AREA = 0.10
YUNET_SEARCH_PATHS = [str(d / YUNET_FILENAME) for d in config.model_search_dirs("vision", "GEMMADEX_YUNET_DIR")]
HUMAN_TAXON_BINOMIAL = " ".join(("Homo", "sapiens"))


def _get_bioclip_search_dirs() -> List[str]:
    """Candidate BioCLIP 2 asset directories (BIOCLIP_DIR env var first)."""
    return [str(d) for d in config.model_search_dirs("bioclip", "BIOCLIP_DIR")]

AIY_MODEL_DIR = str(config.model_dir("aiy"))
AIY_DOMAINS = ("birds", "insects", "plants")

# Global scale-free margin thresholds for BioCLIP-2
MARGIN_CERTAIN = 0.75
MARGIN_POSSIBLE = 0.50
# Minimum aggregated species softmax mass over the 863k-species TreeOfLife space.
# Real wild organisms concentrate 0.135-0.992 probability mass on top-1; completely
# out-of-distribution non-wildlife frames (e.g. indoor rooms or human selfies)
# smear <=0.011 probability evenly across hundreds of thousands of invertebrates.
BIOCLIP_MIN_SPECIES_PROB = 0.05

# Legacy thresholds for AIY MobileNet fallback
AIY_CONFIDENCE_CERTAIN = 0.60
AIY_CONFIDENCE_POSSIBLE = 0.35
BACKGROUND_REJECT = 0.50

DEFAULT_MIN_CONFIDENCE = MARGIN_CERTAIN

# ---------------------------------------------------------------------------
# Field decision layer (see module docstring). All values are global and
# species-agnostic; calibrated on an iNaturalist set plus field photos,
# companion-animal photos, and cluttered/empty scenes.
# ---------------------------------------------------------------------------
# Top-1 must own at least this share of ALL probability mass at class rank
# (summed over every taxon in that class) and kingdom rank.
# Calibrated across 845 benchmark and field photos: cuts
# wrong-class answers 31 -> 9 and answers on no-single-subject frames 44 -> 16
# while raising certain coverage on the calibration set 70% -> 75%.
CLASS_COHERENCE_MIN = 0.60
KINGDOM_COHERENCE_MIN = 0.80
# Stricter coherence for hedged ("possible") answers.
CLASS_COHERENCE_POSSIBLE = 0.90
KINGDOM_COHERENCE_POSSIBLE = 0.90
# Empty-frame detector (see frame_detail_stats). BioCLIP cosines cannot do
# this: a flat grey frame scores ~0.69, as high as a real bird. Calibrated so
# none of the 845 real/organism photos trip it (darkest organism: mean 17.5;
# flattest: a vulture in clear sky, std 5.7 / detail 0.26).
EMPTY_FRAME_MAX_MEAN = 10.0
EMPTY_FRAME_MIN_STD = 3.0
EMPTY_FRAME_MIN_DETAIL = 0.20
# Reticle zoom: centre square covering 60% of the frame's short side.
ZOOM_CROP_FRAC = 0.60

ABSTAIN_NEEDS_FOCUS = "needs_focus"
ABSTAIN_NOT_RECOGNIZED = "not_recognized"
ABSTAIN_NO_SUBJECT = "no_subject"

# Short, friendly, actionable guidance per abstention reason. `title` and
# `status` drive the screens, `message` is shown + spoken.
ABSTAIN_GUIDANCE: Dict[str, Dict[str, str]] = {
    ABSTAIN_NEEDS_FOCUS: {
        "title": "Focus on One Subject",
        "status": "REFRAME",
        "message": "Several things are in view. Move closer and center one plant, animal, or fungus.",
        "hint": "Move closer & center one subject",
    },
    ABSTAIN_NOT_RECOGNIZED: {
        "title": "Not Identified",
        "status": "NO MATCH",
        "message": "No confident match. Try a closer, sharper shot from another angle.",
        "hint": "Try a closer, sharper angle",
    },
    ABSTAIN_NO_SUBJECT: {
        "title": "No Organism Found",
        "status": "NO SUBJECT",
        "message": "No plant, animal, or fungus in view. Point at one and scan again.",
        "hint": "Point at a plant, animal, or fungus",
    },
}


def abstain_guidance(reason: str) -> Dict[str, str]:
    """Guidance dict for an abstain reason (unknown reasons -> not_recognized)."""
    return dict(ABSTAIN_GUIDANCE.get(reason or "", ABSTAIN_GUIDANCE[ABSTAIN_NOT_RECOGNIZED]))


def _coarse_rank(cand: Dict[str, Any], rank: str) -> str:
    return str((cand.get("lineage") or {}).get(rank, "") or "")


def frame_detail_stats(image: Any, size: int = 128) -> Dict[str, float]:
    """Cheap (~3 ms) luminance statistics of the centre square.

    BioCLIP cosines are NOT calibrated for "nothing there" (a grey wall scores
    ~0.69, like a real bird), so empty frames are detected from the pixels:
    mean brightness, contrast (std) and fine detail (mean |gradient|).
    """
    img = image if isinstance(image, Image.Image) else Image.open(image)
    g = img.convert("L")
    w, h = g.size
    s = min(w, h)
    g = g.crop(((w - s) // 2, (h - s) // 2, (w - s) // 2 + s, (h - s) // 2 + s))
    a = np.asarray(g.resize((size, size), Image.Resampling.BILINEAR), dtype=np.float32)
    detail = float((np.abs(np.diff(a, axis=0)).mean() + np.abs(np.diff(a, axis=1)).mean()) * 0.5)
    return {"mean": float(a.mean()), "std": float(a.std()), "detail": detail}


def is_empty_frame(stats: Dict[str, float]) -> bool:
    """Dark or featureless frames (lens cap, pocket, clear sky, blank wall).

    Deliberately conservative: a vulture soaring in an empty sky measured
    std 5.7 / detail 0.26 on the calibration set and must still be scanned.
    """
    if stats["mean"] < EMPTY_FRAME_MAX_MEAN:
        return True
    return stats["std"] < EMPTY_FRAME_MIN_STD and stats["detail"] < EMPTY_FRAME_MIN_DETAIL


def assess_view(r: Dict[str, Any],
                certain: float = MARGIN_CERTAIN,
                possible: float = MARGIN_POSSIBLE,
                min_prob: float = BIOCLIP_MIN_SPECIES_PROB) -> Dict[str, Any]:
    """Judge ONE BioCLIP view (output of BioCLIPClassifier.rank_feature).

    Returns certainty ("certain" | "possible" | "unknown"), an abstain
    `reason` when unknown, and the coherence measurements used.
    """
    cands = r.get("candidates") or []
    lm = r.get("lineage_mass") or {}
    top_cos = float(r.get("top_cosine", cands[0].get("cosine", 0.0) if cands else 0.0))
    out = {
        "certainty": "unknown", "reason": "", "margin": float(r.get("margin", 0.0)),
        "top_cosine": top_cos, "class_mass": 1.0, "kingdom_mass": 1.0, "coherent": True,
        "top_class": "", "top_kingdom": "", "top_scientific": "",
    }
    if not cands:
        out["reason"] = ABSTAIN_NO_SUBJECT
        out["coherent"] = False
        return out
    top = cands[0]
    out["top_scientific"] = top.get("scientific", "")
    out["top_class"] = _coarse_rank(top, "class") or _coarse_rank(top, "phylum")
    out["top_kingdom"] = _coarse_rank(top, "kingdom")
    if lm:
        # A blank class rank in the table carries no evidence; fall back to phylum.
        cm = lm.get("class", 1.0) if _coarse_rank(top, "class") else lm.get("phylum", 1.0)
        out["class_mass"] = float(cm)
        out["kingdom_mass"] = float(lm.get("kingdom", 1.0))
        out["coherent"] = (out["class_mass"] >= CLASS_COHERENCE_MIN
                           and out["kingdom_mass"] >= KINGDOM_COHERENCE_MIN)
    if not out["coherent"]:
        out["reason"] = ABSTAIN_NEEDS_FOCUS
        return out
    if float(top.get("score", 0.0)) >= min_prob:
        if out["margin"] >= certain:
            out["certainty"] = "certain"
        elif out["margin"] >= possible:
            # A hedged species guess is only worth showing when we are at
            # least sure what KIND of organism it is.
            if (out["class_mass"] >= CLASS_COHERENCE_POSSIBLE
                    and out["kingdom_mass"] >= KINGDOM_COHERENCE_POSSIBLE):
                out["certainty"] = "possible"
            else:
                out["reason"] = ABSTAIN_NEEDS_FOCUS
                return out
    if out["certainty"] == "unknown":
        out["reason"] = ABSTAIN_NOT_RECOGNIZED
    return out


_CERTAINTY_RANK = {"unknown": 0, "possible": 1, "certain": 2}


def needs_second_view(a_full: Dict[str, Any]) -> bool:
    """Only ambiguous full-frame results pay for the reticle zoom encode."""
    return a_full["certainty"] != "certain" and a_full["reason"] != ABSTAIN_NO_SUBJECT


def combine_views(a_full: Dict[str, Any], a_zoom: Optional[Dict[str, Any]]) -> Tuple[str, str, str]:
    """Merge full-frame and reticle-zoom judgements.

    Returns (certainty, abstain_reason, chosen_view) where chosen_view is
    "full" or "zoom".
    """
    if a_zoom is None or not needs_second_view(a_full):
        return a_full["certainty"], a_full["reason"], "full"

    same_class = bool(a_full["top_class"]) and a_full["top_class"] == a_zoom["top_class"]
    same_species = bool(a_full["top_scientific"]) and a_full["top_scientific"] == a_zoom["top_scientific"]
    full_rank = _CERTAINTY_RANK[a_full["certainty"]]
    zoom_rank = _CERTAINTY_RANK[a_zoom["certainty"]]

    if zoom_rank > 0 and a_zoom["coherent"]:
        # The whole frame is cluttered / split between kinds of organisms even
        # though the centre looks clear: coach the user to move closer rather
        # than guess from a crop they did not frame.
        if not a_full["coherent"]:
            return "unknown", ABSTAIN_NEEDS_FOCUS, "zoom"
        # Two coherent views that disagree on what KIND of organism is in the
        # reticle: that is exactly the plant-vs-spider confusion -> reframe.
        if not same_class:
            return "unknown", ABSTAIN_NEEDS_FOCUS, "zoom"
        # The full frame was too split for even a hedged answer; only a
        # clear (certain) reticle view may overrule that.
        if a_full["reason"] == ABSTAIN_NEEDS_FOCUS and zoom_rank < 2:
            return "unknown", ABSTAIN_NEEDS_FOCUS, "zoom"
        if same_species:
            best = max(full_rank, zoom_rank)
            return ("certain" if best == 2 else "possible"), "", ("zoom" if zoom_rank >= full_rank else "full")
        if zoom_rank >= full_rank:
            return a_zoom["certainty"], "", "zoom"
        return a_full["certainty"], "", "full"

    if full_rank > 0:
        # Full frame was a hedge; a zoom that turns incoherent or names another
        # class means the subject is not isolated.
        if not a_zoom["coherent"] or (a_zoom["top_class"] and not same_class):
            return "unknown", ABSTAIN_NEEDS_FOCUS, "full"
        return a_full["certainty"], "", "full"

    # Neither view is usable.
    if a_full["reason"] == ABSTAIN_NEEDS_FOCUS or a_zoom["reason"] == ABSTAIN_NEEDS_FOCUS \
            or (a_full["top_class"] and a_zoom["top_class"] and not same_class):
        return "unknown", ABSTAIN_NEEDS_FOCUS, "full"
    if a_full["reason"] == ABSTAIN_NO_SUBJECT and a_zoom["reason"] == ABSTAIN_NO_SUBJECT:
        return "unknown", ABSTAIN_NO_SUBJECT, "full"
    return "unknown", ABSTAIN_NOT_RECOGNIZED, "full"


def _load_tflite_interpreter(path: str):
    try:
        from ai_edge_litert.interpreter import Interpreter
    except ImportError:
        try:
            from tflite_runtime.interpreter import Interpreter
        except ImportError:
            import tensorflow as tf
            Interpreter = tf.lite.Interpreter
    interp = Interpreter(model_path=path)
    interp.allocate_tensors()
    return interp


class SpeciesClassifier:
    """Unified fine-grained species classifier for Gemmadex.

    Defaults to BioCLIP-2 (867k taxa) with margin gating.
    Fallback to AIY Natural World MobileNetV2 when BioCLIP assets are absent.
    """

    def __init__(self,
                 certain: float = MARGIN_CERTAIN,
                 possible: float = MARGIN_POSSIBLE,
                 prefer_backend: str = "auto",
                 precision: Optional[str] = None,
                 field_checks: Optional[bool] = None):
        self.certain = certain
        self.possible = possible
        # Field decision layer (prior + coherence + reticle zoom). On by
        # default; GEMMADEX_FIELD_CHECKS=0 restores the plain margin gate.
        if field_checks is None:
            field_checks = os.environ.get("GEMMADEX_FIELD_CHECKS", "1").strip() != "0"
        self.field_checks = bool(field_checks)
        default_prec = "int8" if os.uname().machine in ("aarch64", "armv7l") else "fp32"
        self.precision = (precision or os.environ.get("BIOCLIP_PRECISION", default_prec)).strip().lower()
        self.backend_name = "none"
        self.bioclip = None
        self.aiy_models: Dict[str, Any] = {}
        self.aiy_labels: Dict[str, Dict[int, str]] = {}
        self._face_detector = None
        self._face_detector_checked = False
        self._sci_to_common_map: Optional[Dict[str, str]] = None

        if prefer_backend in ("auto", "bioclip", "bioclip2"):
            self._try_load_bioclip()

        if self.backend_name == "none" and prefer_backend in ("auto", "aiy"):
            self._load_aiy()

    def _try_load_bioclip(self) -> bool:
        """Search standard asset directories for BioCLIP-2 ONNX and embeddings."""
        onnx_order = (
            ("bioclip2_image_int8.onnx", "bioclip2_image_fp32.onnx")
            if self.precision == "int8"
            else ("bioclip2_image_fp32.onnx", "bioclip2_image_int8.onnx")
        )
        for bdir in _get_bioclip_search_dirs():
            if not os.path.isdir(bdir):
                continue
            full_dir = os.path.join(bdir, "full")
            json_path = os.path.join(full_dir, "txt_emb_bioclip-2.json")
            npy_path = os.path.join(full_dir, "txt_emb_bioclip-2.npy")
            if not (os.path.exists(json_path) and os.path.exists(npy_path)):
                continue

            for fname in onnx_order:
                onnx_path = os.path.join(bdir, fname)
                if not os.path.exists(onnx_path):
                    continue
                try:
                    from bioclip_backend import BioCLIPClassifier
                    clf = BioCLIPClassifier(onnx_path=onnx_path)
                    clf.load_official_embeddings(json_path, npy_path)
                    self.bioclip = clf
                    self.backend_name = "bioclip-2"
                    prec_tag = "int8" if "int8" in fname else "fp32"
                    print(f"🌲 BioCLIP-2 classifier ready: {len(clf.labels)} taxa ({prec_tag} ONNX @ {bdir})")
                    return True
                except Exception as e:
                    print(f"⚠️ BioCLIP-2 initialization failed ({onnx_path}): {e}")
        return False

    def _load_aiy(self) -> None:
        """Fallback: load Google AIY Natural World TFLite classifiers."""
        for d in AIY_DOMAINS:
            mp = os.path.join(AIY_MODEL_DIR, f"{d}.tflite")
            lp = os.path.join(AIY_MODEL_DIR, f"{d}_labels.csv")
            if not (os.path.exists(mp) and os.path.exists(lp)):
                continue
            try:
                self.aiy_models[d] = _load_tflite_interpreter(mp)
                self.aiy_labels[d] = self._read_aiy_labels(lp)
            except Exception as e:
                print(f"⚠️ Failed to load AIY {d}: {e}")

        if self.aiy_models:
            self.backend_name = "aiy"
            total = sum(len(v) for v in self.aiy_labels.values())
            print(f"🔬 AIY species classifiers ready (fallback): "
                  f"{', '.join(sorted(self.aiy_models))} ({total} taxa)")

    @staticmethod
    def _read_aiy_labels(path: str) -> Dict[int, str]:
        out: Dict[int, str] = {}
        with open(path, newline="", encoding="utf-8") as f:
            for row in csv.DictReader(f):
                try:
                    out[int(row["id"])] = row["name"].strip()
                except (KeyError, ValueError):
                    continue
        return out

    @property
    def available(self) -> bool:
        return self.backend_name != "none"

    def classify(self, image_path: str, top_k: int = 5) -> Dict[str, Any]:
        """Classify an image across all available domains. Never raises."""
        if self.backend_name == "bioclip-2" and self.bioclip is not None:
            return self._classify_bioclip(image_path, top_k)
        elif self.backend_name == "aiy":
            return self._classify_aiy(image_path, top_k)
        else:
            return {
                "best": None, "candidates": [], "elapsed_ms": 0,
                "certainty": "unknown", "confident": False,
                "backend": "none", "backgrounds": {}, "margin": 0.0,
            }

    def _classify_bioclip(self, image_path: str, top_k: int) -> Dict[str, Any]:
        try:
            t0 = time.time()
            gated = self.certain > 0.0 or self.possible > 0.0
            min_prob = BIOCLIP_MIN_SPECIES_PROB if gated else 0.0
            use_checks = gated and self.field_checks
            k = max(top_k, 5)

            if use_checks:
                try:
                    stats = frame_detail_stats(image_path)
                except Exception:
                    stats = None
                if (stats is not None) and is_empty_frame(stats):
                    # Nothing to identify: skip the ~2 s encode entirely.
                    return {
                        "best": None, "candidates": [], "elapsed_ms": int((time.time() - t0) * 1000),
                        "certainty": "unknown", "confident": False, "backend": "bioclip-2",
                        "margin": 0.0, "backgrounds": {}, "abstain_reason": ABSTAIN_NO_SUBJECT,
                        "guidance": abstain_guidance(ABSTAIN_NO_SUBJECT), "subject_crop_frac": 1.0,
                        "views": 0, "diagnostics": {"frame": stats},
                    }

            r_full = self.bioclip.predict(image_path, top_k=k, use_prior=self.field_checks)
            views = [r_full]
            if use_checks:
                a_full = assess_view(r_full, self.certain, self.possible, min_prob)
                a_zoom = None
                r_zoom = None
                if needs_second_view(a_full):
                    r_zoom = self.bioclip.predict(image_path, top_k=k, crop_frac=ZOOM_CROP_FRAC,
                                                  use_prior=True)
                    views.append(r_zoom)
                    a_zoom = assess_view(r_zoom, self.certain, self.possible, min_prob)
                certainty, reason, chosen = combine_views(a_full, a_zoom)
                r = r_zoom if (chosen == "zoom" and r_zoom is not None) else r_full
                diag = {"full": a_full, "zoom": a_zoom, "chosen_view": chosen}
            else:
                r = r_full
                certainty = "unknown"
                top_score = float(r["candidates"][0]["score"]) if r.get("candidates") else 0.0
                if top_score >= min_prob:
                    if r["margin"] >= self.certain:
                        certainty = "certain"
                    elif r["margin"] >= self.possible:
                        certainty = "possible"
                reason = "" if certainty != "unknown" else ABSTAIN_NOT_RECOGNIZED
                chosen = "full"
                diag = {"chosen_view": "full"}

            margin = float(r["margin"])
            subject_crop_frac = float(r.get("crop_frac", 1.0))
            candidates = []
            for c in r.get("candidates", []):
                lin = c.get("lineage") or {}
                candidates.append({
                    "scientific": c["scientific"],
                    "common": c.get("common", ""),
                    "category": c.get("category", ""),
                    "confidence": c["score"],
                    "margin": margin,
                    "cosine": c.get("cosine", 0.0),
                    "domain": c.get("category", "").lower(),
                    "kingdom": lin.get("kingdom", ""),
                    "phylum": lin.get("phylum", ""),
                    "class": lin.get("class", ""),
                    "order": lin.get("order", ""),
                    "family": lin.get("family", ""),
                    # Lets downstream re-rankers (geo prior) respect the visual verdict.
                    "visual_certainty": certainty,
                })

            best = None
            if certainty != "unknown" and candidates:
                best = candidates[0]
            elif certainty == "unknown" and gated:
                face_min_area = (
                    HUMAN_PORTRAIT_NEEDS_FOCUS_MIN_AREA
                    if reason == ABSTAIN_NEEDS_FOCUS
                    else HUMAN_PORTRAIT_MIN_AREA
                )
                human_cand = self._detect_human_portrait(image_path, min_area=face_min_area)
                if human_cand is not None:
                    certainty = "certain"
                    reason = ""
                    margin = float(human_cand["margin"])
                    best = human_cand
                    candidates = [human_cand] + candidates

            guidance = abstain_guidance(reason) if certainty == "unknown" else {}
            return {
                "best": best,
                "candidates": candidates[:top_k],
                "elapsed_ms": int((time.time() - t0) * 1000),
                "certainty": certainty,
                "confident": certainty == "certain",
                "backend": "bioclip-2",
                "margin": margin,
                "backgrounds": {},
                "abstain_reason": reason if certainty == "unknown" else "",
                "guidance": guidance,
                "subject_crop_frac": subject_crop_frac,
                "views": len(views),
                "diagnostics": {
                    **diag,
                    "prior_suppressed_mass": float(r_full.get("prior_suppressed_mass", 0.0)),
                    "raw_top": r_full.get("raw_top", {}),
                    "lineage_mass": r.get("lineage_mass", {}),
                    "encode_ms": [int(v.get("encode_ms", 0)) for v in views],
                },
            }
        except Exception as e:
            print(f"⚠️ BioCLIP classification failed: {e}")
            if self.aiy_models:
                return self._classify_aiy(image_path, top_k)
            return {
                "best": None, "candidates": [], "elapsed_ms": 0,
                "certainty": "unknown", "confident": False,
                "backend": "bioclip-2-error", "backgrounds": {}, "margin": 0.0,
                "abstain_reason": ABSTAIN_NOT_RECOGNIZED,
                "guidance": abstain_guidance(ABSTAIN_NOT_RECOGNIZED),
            }

    def lookup_common_name(self, scientific: str) -> str:
        """O(1) vernacular lookup across the loaded 867k TreeOfLife taxonomy."""
        if not scientific or self.bioclip is None:
            return ""
        if self._sci_to_common_map is None:
            mapping: Dict[str, str] = {}
            g_names = getattr(self.bioclip, "_group_names", None) or getattr(self.bioclip, "labels", [])
            g_commons = getattr(self.bioclip, "_group_commons", None) or getattr(self.bioclip, "common_names", [])
            for nm, cm in zip(g_names, g_commons):
                if nm and cm:
                    key = nm.strip().lower()
                    if key not in mapping:
                        mapping[key] = cm.strip()
            self._sci_to_common_map = mapping
        return self._sci_to_common_map.get(scientific.strip().lower(), "")

    def _detect_human_portrait(
        self, image_path: str, min_area: float = HUMAN_PORTRAIT_MIN_AREA
    ) -> Optional[Dict[str, Any]]:
        """Fast (~75ms) orientation-invariant human portrait detector when BioCLIP abstains."""
        if not self._face_detector_checked:
            self._face_detector_checked = True
            model_path = next((p for p in YUNET_SEARCH_PATHS if os.path.exists(p)), "")
            if model_path:
                try:
                    import cv2
                    self._face_detector = cv2.FaceDetectorYN.create(
                        model_path, "", (320, 240), 0.78, 0.3, 5000
                    )
                except Exception:
                    self._face_detector = None
        if self._face_detector is None or not image_path or not os.path.exists(image_path):
            return None

        try:
            import cv2
            img = cv2.imread(image_path)
            if img is None:
                return None
            best_score = 0.0
            best_area = 0.0
            for rot_code in (-1, cv2.ROTATE_180, cv2.ROTATE_90_CLOCKWISE, cv2.ROTATE_90_COUNTERCLOCKWISE):
                im = img
                if rot_code >= 0:
                    im = cv2.rotate(img, rot_code)
                h, w = im.shape[:2]
                scale = 320.0 / float(max(w, h, 1))
                nw = max(32, int(round(w * scale)))
                nh = max(32, int(round(h * scale)))
                small = cv2.resize(im, (nw, nh))
                self._face_detector.setInputSize((nw, nh))
                _, faces = self._face_detector.detect(small)
                if faces is None:
                    continue
                for f in faces:
                    sc = float(f[-1])
                    area = float(f[2] * f[3]) / float(nw * nh)
                    if sc > best_score:
                        best_score = sc
                        best_area = area
            if best_score >= 0.80 and best_area >= float(min_area):
                return {
                    "scientific": HUMAN_TAXON_BINOMIAL,
                    "common": "Human",
                    "category": "Mammal",
                    "kingdom": "Animalia",
                    "phylum": "Chordata",
                    "class": "Mammalia",
                    "order": "Primates",
                    "family": "Hominidae",
                    "visual_certainty": "certain",
                    "area_frac": round(best_area, 4),
                    "confidence": round(best_score, 4),
                    "margin": round(best_score, 4),
                    "cosine": round(best_score, 4),
                    "domain": "mammal",
                }
        except Exception:
            return None
        return None

    @staticmethod
    def _prep_aiy(image_path: str, size: int = 224) -> Optional[np.ndarray]:
        try:
            img = Image.open(image_path).convert("RGB")
        except Exception as e:
            print(f"⚠️ classifier image load failed: {e}")
            return None
        w, h = img.size
        s = min(w, h)
        img = img.crop(((w - s) // 2, (h - s) // 2,
                        (w - s) // 2 + s, (h - s) // 2 + s))
        img = img.resize((size, size), Image.Resampling.BILINEAR)
        return np.expand_dims(np.asarray(img, dtype=np.uint8), 0)

    def _run_aiy_domain(self, domain: str, arr: np.ndarray):
        interp = self.aiy_models[domain]
        inp = interp.get_input_details()[0]
        out = interp.get_output_details()[0]

        x = arr
        if inp["dtype"] == np.float32:
            x = arr.astype(np.float32) / 255.0

        interp.set_tensor(inp["index"], x)
        interp.invoke()
        scores = interp.get_tensor(out["index"])[0]

        if scores.dtype == np.uint8:
            scale, zero = out.get("quantization", (1 / 255.0, 0))
            scale = scale or (1 / 255.0)
            scores = (scores.astype(np.float32) - zero) * scale

        labels = self.aiy_labels[domain]
        bg_idx = -1
        if labels:
            bg_idx = max(labels)
        bg_score = 0.0
        if bg_idx >= 0:
            bg_score = float(scores[bg_idx])

        idx = np.argsort(scores)[::-1][:5]
        res = []
        for i in idx:
            i = int(i)
            if bg_idx >= 0 and i == bg_idx:
                continue
            name = labels.get(i)
            if not name or name == "background":
                continue
            cat = {"birds": "Bird", "insects": "Insect", "plants": "Plant"}.get(domain, "")
            res.append({"scientific": name,
                        "common": "",
                        "category": cat,
                        "confidence": float(scores[i]),
                        "domain": domain,
                        "domain_background": bg_score})
        return res, bg_score

    def _classify_aiy(self, image_path: str, top_k: int) -> Dict[str, Any]:
        t0 = time.time()
        arr = self._prep_aiy(image_path)
        if arr is None:
            return {"best": None, "candidates": [], "elapsed_ms": 0,
                    "certainty": "unknown", "confident": False,
                    "backend": "aiy", "backgrounds": {}, "margin": 0.0}

        allres: List[Dict[str, Any]] = []
        backgrounds: Dict[str, float] = {}
        for d in self.aiy_models:
            try:
                res, bg = self._run_aiy_domain(d, arr)
                backgrounds[d] = bg
                if bg < BACKGROUND_REJECT:
                    allres.extend(res)
            except Exception as e:
                print(f"⚠️ AIY {d} failed: {e}")

        allres.sort(key=lambda r: -r["confidence"])
        elapsed = int((time.time() - t0) * 1000)

        certainty = "unknown"
        best = None
        if allres:
            best = allres[0]
        if best:
            if best["confidence"] >= (self.certain if self.certain < 1.0 else AIY_CONFIDENCE_CERTAIN):
                certainty = "certain"
            elif best["confidence"] >= (self.possible if self.possible < 1.0 else AIY_CONFIDENCE_POSSIBLE):
                certainty = "possible"

        return {
            "best": best if certainty != "unknown" else None,
            "candidates": allres[:top_k],
            "elapsed_ms": elapsed,
            "certainty": certainty,
            "confident": certainty == "certain",
            "backend": "aiy",
            "backgrounds": backgrounds,
            "margin": best["confidence"] if best else 0.0,
        }


if __name__ == "__main__":
    import sys
    c = SpeciesClassifier()
    print(f"Active backend: {c.backend_name}")
    for p in sys.argv[1:]:
        r = c.classify(p)
        verdict = {"certain": "IDENTIFIED", "possible": "POSSIBLE",
                   "unknown": "UNKNOWN"}.get(r["certainty"], r["certainty"])
        print(f"\n{os.path.basename(p)} ({r['elapsed_ms']} ms, backend={r['backend']}) -> {verdict}")
        for cand in r["candidates"]:
            print(f"   {cand['confidence']*100:6.2f}% {cand['scientific']} "
                  f"[{cand.get('common','')}] ({cand.get('category','')})")
