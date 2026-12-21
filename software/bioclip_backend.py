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

"""BioCLIP / BioCLIP-2 zero-shot species classifier.

WHY
---
The AIY MobileNet baseline is fast and accurate but covers only 4,086 species
and zero fungi. BioCLIP is trained on the Tree of Life corpus and covers
hundreds of thousands of taxa INCLUDING fungi, under an MIT license.

HOW IT WORKS
------------
BioCLIP is a CLIP-style model, so it does not have a fixed output layer of
species. Instead it embeds images and text into a shared space, and we classify
by asking "which of these taxon names is closest to this image?".

That has a property we care about a lot: the label set is OURS, decided at
runtime. We can hand it 4,000 species or 400,000, add regional species, or add
the fungi the AIY models never covered - without retraining anything.

The text side is computed ONCE, offline, and cached to disk. At inference we
run only the image encoder plus a matrix multiply, so the label-set size costs
almost nothing.

TAXONOMIC PROMPTING
-------------------
BioCLIP was trained on full lineage strings, not bare binomials, and the paper
reports this matters. We build prompts from whatever lineage we have, falling
back to the binomial alone.

NO PER-SPECIES TUNING
---------------------
There are no species-specific rules anywhere in this file. Confidence gating is
a single global threshold applied identically to every taxon, and the harness
in eval_classifiers.py audits that this stays true.

FIELD-OBSERVABILITY PRIOR (rank-level, never per species)
---------------------------------------------------------
The TreeOfLife table names every catalogued organism, including bacteria,
diatoms, follicle mites and intestinal worms. None of those can be the subject
of a handheld photo, yet some score highly on ordinary photos because their
training images show the HOST (a dog with mange for Demodex canis, a dog's
coat for Ctenocephalides canis) and their binomials share host words
("canis", "felis"). A field camera should never answer "follicle mite" when it
is pointed at a dog. `field_prior_for_lineage()` assigns each taxon a prior
from its kingdom / phylum / class / order / family alone:

  0.0  microscopic or internal: bacteria, archaea, viruses, single-celled
       protists, diatoms, rotifers, tardigrades, nematodes, flukes, tapeworms,
       spiny-headed worms, microsporidia, chytrids, yeasts, dermatophytes;
       and host-dwelling ectoparasites whose reference photos show the HOST:
       fur / feather / follicle / soil mites, chiggers, fleas, parasitic lice,
       twisted-wing parasites, copepods and seed shrimp.
  0.05 plant gall / spider mites, which people record through visible galls
       and webbing; they must beat the host plant by a wide visual margin.
  1.0  everything else (all plants, fungi fruiting bodies, lichens, slime
       molds, vertebrates, insects, spiders, ticks, velvet mites, crustaceans,
       molluscs ...).

HOST-EPITHET LEAKAGE
--------------------
Associates are often named after their host with a Latin genitive (Demodex
*canis*, Phyllosticta *parthenocissi*, Venturia *liriodendri*). When the top
candidate's epithet names the genus of ANOTHER candidate from a different class
in the same top-k, the photo shows the host, and the associate's lead comes
from the shared word. `rank_feature()` then steps aside to the host
(`host_leakage` in the result). Coincidental epithets (Bombus *impatiens*)
are untouched unless the matching genus is actually competing in that image.

It is applied as a Bayesian prior in log space before the softmax, so it costs
one vector add per scan.
"""

import hashlib
import json
import marshal
import os
import platform
import subprocess
import sys
import tempfile
import time
from typing import Any, Dict, List, Optional

import numpy as np
from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import config  # noqa: E402

CACHE_DIR = str(config.model_dir("bioclip"))

# CLIP logits are cosine similarities scaled by a learned temperature. BioCLIP
# ships ~100 (logit_scale = ln(100)); we read the real value from the model and
# only fall back to this.
DEFAULT_LOGIT_SCALE = 100.0


def _default_onnx_threads() -> int:
    """Choose intra-op thread count matched to homogeneous performance cores.

    - Raspberry Pi 5 has 4 homogeneous Cortex-A76 cores -> 4 threads.
    - Apple Silicon mixes P-cores and E-cores; spilling ONNX OpenMP barriers
      onto E-cores causes barrier straggling, whereas pinning to P-cores
      (`hw.perflevel0.physicalcpu`, up to 8) cuts latency by ~37%.
    """
    env_val = os.environ.get("BIOCLIP_THREADS")
    if env_val:
        return max(1, int(env_val))
    if platform.system() == "Darwin":
        try:
            out = subprocess.check_output(
                ["sysctl", "-n", "hw.perflevel0.physicalcpu"],
                stderr=subprocess.DEVNULL,
                text=True,
                timeout=1.0,
            ).strip()
            pcores = int(out)
            if pcores > 0:
                return min(pcores, 8)
        except Exception:
            pass
    return 4


def _runtime_cache_dir() -> str:
    return os.environ.get(
        "GEMMADEX_CACHE_DIR",
        os.path.join(tempfile.gettempdir(), "gemmadex_cache"),
    )


def _prefer_ram_transpose() -> bool:
    """Choose contiguous RAM transpose (>18 GB RAM) vs zero-copy mmap (<=18 GB Pi 5).

    Can be overridden via BIOCLIP_EMBED_MODE=ram|mmap|auto.
    - `mmap`: 0 MB heap copy of the 2.66 GB TreeOfLife matrix (keeps 16 GB Pi 5
      completely swap-free alongside Gemma 4 + Perch v2 + Whisper + TTS).
    - `ram` : single contiguous (N, 768) float32 transpose on 24+ GB desktops.
    """
    mode = os.environ.get("BIOCLIP_EMBED_MODE", "auto").strip().lower()
    if mode == "mmap":
        return False
    if mode == "ram":
        return True
    try:
        total_bytes = os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES")
        return total_bytes >= 20 * (1024 ** 3)
    except Exception:
        return False


def _clip_prompt_templates(name: str) -> List[str]:
    """Prompt ensemble. Averaging several phrasings is standard CLIP practice
    and measurably steadier than a single string."""
    return [
        f"a photo of {name}.",
        f"a photo of a {name}.",
        f"a close-up photo of a {name}.",
        f"a photo of {name} in the wild.",
    ]


# ---------------------------------------------------------------------------
# Field-observability prior (see module docstring). Every rule names a RANK
# (kingdom / phylum / class / order / family), never a species.
# ---------------------------------------------------------------------------
PRIOR_EXCLUDED = 0.0
PRIOR_TINY_ECTOPARASITE = 0.05   # plant gall / spider mites (field sign only)

# Kingdoms with no organism a handheld camera can frame.
_MICRO_KINGDOMS = frozenset({"Bacteria", "Archaea", "Viruses"})
# Protists: only the macroscopic lineages survive (slime-mold fruiting bodies,
# brown algae / kelp). Everything else is single-celled.
_PROTIST_KINGDOMS = frozenset({"Protozoa", "Chromista"})
_MACRO_PROTIST_CLASSES = frozenset({"Myxomycetes", "Phaeophyceae"})
_MACRO_PROTIST_PHYLA = frozenset({"Mycetozoa"})
# Animal phyla that are microscopic or live inside a host.
_MICRO_ANIMAL_PHYLA = frozenset({
    "Rotifera", "Tardigrada", "Gastrotricha", "Kinorhyncha", "Loricifera",
    "Micrognathozoa", "Cycliophora", "Orthonectida", "Dicyemida",
    "Acanthocephala", "Nematoda", "Xenacoelomorpha",
})
# Internal parasites within otherwise-visible phyla.
_ENDOPARASITE_CLASSES = frozenset({"Trematoda", "Cestoda", "Monogenea", "Myxozoa"})
# Microscopic fungal lineages (macro fungi, lichens and visible molds are kept).
_MICRO_FUNGAL_PHYLA = frozenset({
    "Chytridiomycota", "Blastocladiomycota", "Neocallimastigomycota",
    "Microsporidia", "Zoopagomycota", "Glomeromycota",
})
_MICRO_FUNGAL_CLASSES = frozenset({
    "Saccharomycetes", "Schizosaccharomycetes", "Pneumocystomycetes",
})
_MICRO_FUNGAL_ORDERS = frozenset({"Onygenales"})  # dermatophytes (skin/hair fungi)
# Mites (Acari). Their reference photos are micrographs or the HOST animal /
# plant, which is exactly how a dog photo became "Demodex canis". Only the
# mites a person actually frames in the field survive:
#   * free-living velvet mites (bright red, several mm) -> 1.0
#   * plant gall / spider mites, recorded through their visible galls and
#     webbing on leaves -> heavily down-weighted (they must beat the host plant
#     by a wide visual margin)
#   * every other mite (vertebrate parasites, fur / feather / follicle mites,
#     chiggers, soil and dust mites) -> excluded
# Ticks (order Ixodida) are not in these orders and stay at 1.0.
_ACARI_ORDERS = frozenset({
    "Trombidiformes", "Sarcoptiformes", "Mesostigmata", "Holothyrida",
    "Opilioacarida",
})
_FREE_LIVING_MACRO_MITE_FAMILIES = frozenset({"Trombidiidae", "Erythraeidae"})
_PLANT_SIGN_MITE_FAMILIES = frozenset({
    "Eriophyidae", "Phytoptidae", "Diptilomiopidae", "Tetranychidae", "Tenuipalpidae",
})
# Vertebrate ectoparasitic insects living in fur / feathers (their photos show
# the host) and insect endoparasites.
_HOST_DWELLING_INSECT_ORDERS = frozenset({"Siphonaptera", "Strepsiptera"})
# Parasitic lice (Phthiraptera) families inside Psocodea; free-living barklice
# (Psocidae, Caeciliusidae, ...) are visible on bark and stay at 1.0.
_PARASITIC_LOUSE_FAMILIES = frozenset({
    "Philopteridae", "Menoponidae", "Trichodectidae", "Colpocephalidae",
    "Ancistronidae", "Polyplacidae", "Hoplopleuridae", "Ricinidae",
    "Linognathidae", "Boopiidae", "Somaphantidae", "Gyropidae",
    "Gliricolidae", "Enderleinellidae", "Pseudomenoponidae", "Haematopinidae",
    "Trimenoponidae", "Laemobothriidae", "Trinotonidae", "Pedicinidae",
    "Echinophthiriidae", "Pediculidae", "Pthiridae", "Haematomyzidae",
})
# Millimetre-scale planktonic / parasitic crustaceans.
_TINY_CRUSTACEAN_CLASSES = frozenset({"Copepoda", "Ostracoda", "Tantulocarida"})


def field_prior_for_lineage(lineage) -> float:
    """Prior that a taxon can be the framed subject of a handheld field photo.

    `lineage` is the TreeOfLife 7-rank list
    [kingdom, phylum, class, order, family, genus, species]. Only the first
    five ranks are consulted, so the rule set is species-agnostic by design.
    """
    k = lineage[0] if len(lineage) > 0 else ""
    p = lineage[1] if len(lineage) > 1 else ""
    c = lineage[2] if len(lineage) > 2 else ""
    o = lineage[3] if len(lineage) > 3 else ""
    f = lineage[4] if len(lineage) > 4 else ""

    if k in _MICRO_KINGDOMS:
        return PRIOR_EXCLUDED
    if k in _PROTIST_KINGDOMS:
        if c in _MACRO_PROTIST_CLASSES or p in _MACRO_PROTIST_PHYLA:
            return 1.0
        return PRIOR_EXCLUDED
    if k == "Fungi":
        if p in _MICRO_FUNGAL_PHYLA or c in _MICRO_FUNGAL_CLASSES or o in _MICRO_FUNGAL_ORDERS:
            return PRIOR_EXCLUDED
        return 1.0
    if k in ("Animalia", "Metazoa"):
        if p in _MICRO_ANIMAL_PHYLA or c in _ENDOPARASITE_CLASSES:
            return PRIOR_EXCLUDED
        if c == "Arachnida" and o in _ACARI_ORDERS:
            if f in _FREE_LIVING_MACRO_MITE_FAMILIES:
                return 1.0
            if f in _PLANT_SIGN_MITE_FAMILIES:
                return PRIOR_TINY_ECTOPARASITE
            return PRIOR_EXCLUDED
        if c == "Insecta" and (o in _HOST_DWELLING_INSECT_ORDERS
                               or (o == "Psocodea" and f in _PARASITIC_LOUSE_FAMILIES)):
            return PRIOR_EXCLUDED
        if c in _TINY_CRUSTACEAN_CLASSES:
            return PRIOR_EXCLUDED
    return 1.0


def host_epithet_forms(genus: str) -> List[str]:
    """Latin genitive (\"of the host\") forms of a genus name.

    Associates are routinely named after their host genus: Demodex *canis*
    (Canis), Phyllosticta *parthenocissi* (Parthenocissus), Venturia
    *liriodendri* (Liriodendron), Erysiphe *trifoliorum* (Trifolium),
    Cremastobombycia *solidaginis* (Solidago). Returns lowercase epithet forms
    a species named after `genus` would carry (singular + plural genitives).
    """
    g = (genus or "").strip().lower()
    if len(g) < 4 or not g.isalpha():
        return []
    forms = {g}  # epithet identical to the host genus (canis, felis, equi...)
    if g.endswith(("us", "um")):
        forms.update({g[:-2] + "i", g[:-2] + "orum"})
    elif g.endswith("on"):
        forms.update({g[:-2] + "i", g[:-2] + "onis", g[:-2] + "orum"})
    elif g.endswith("a"):
        forms.update({g + "e", g[:-1] + "arum"})
    elif g.endswith(("is", "es")):
        forms.update({g[:-2] + "is", g[:-2] + "ium"})
    elif g.endswith("o"):
        forms.update({g[:-1] + "inis", g + "nis", g[:-1] + "onis"})
    elif g.endswith("ex"):
        forms.update({g[:-2] + "icis"})
    elif g.endswith("x"):
        forms.update({g[:-1] + "cis", g[:-1] + "gis"})
    else:
        forms.update({g + "i", g + "ae"})
    return sorted(forms)


def category_for_lineage(lineage) -> str:
    """Map a TreeOfLife lineage to the GemmaDex display category."""
    k = lineage[0] if len(lineage) > 0 else ""
    c = lineage[2] if len(lineage) > 2 else ""
    if k == "Fungi":
        return "Fungus"
    if k in ("Plantae", "Archaeplastida"):
        return "Plant"
    if k in ("Animalia", "Metazoa"):
        return {
            "Aves": "Bird", "Insecta": "Insect", "Mammalia": "Mammal",
            "Reptilia": "Reptile", "Amphibia": "Amphibian", "Arachnida": "Arachnid",
        }.get(c, "Animal")
    return k or "Organism"


# Coarse ranks kept per taxon for hierarchical consistency checks.
LINEAGE_RANKS = ("kingdom", "phylum", "class", "order", "family")
# Any edit to the prior rules invalidates the warm-start metadata cache.
_PRIOR_SIGNATURE = hashlib.sha1(repr([
    sorted(s) for s in (
        _MICRO_KINGDOMS, _PROTIST_KINGDOMS, _MACRO_PROTIST_CLASSES, _MACRO_PROTIST_PHYLA,
        _MICRO_ANIMAL_PHYLA, _ENDOPARASITE_CLASSES, _MICRO_FUNGAL_PHYLA,
        _MICRO_FUNGAL_CLASSES, _MICRO_FUNGAL_ORDERS, _ACARI_ORDERS,
        _FREE_LIVING_MACRO_MITE_FAMILIES, _PLANT_SIGN_MITE_FAMILIES,
        _HOST_DWELLING_INSECT_ORDERS, _PARASITIC_LOUSE_FAMILIES, _TINY_CRUSTACEAN_CLASSES,
    )
] + [PRIOR_EXCLUDED, PRIOR_TINY_ECTOPARASITE]).encode("utf-8")).hexdigest()[:10]


HOST_SCAN_K = 12  # candidates scanned for host-epithet leakage
# A competing host must carry real probability mass (both >= 1% absolute and
# >= 5% of the leader's score) before stepping aside, so high-confidence macro
# insects named after host plants are never overturned by tiny background scores.
HOST_MIN_SCORE = 0.01
HOST_MIN_SCORE_RATIO = 0.05


def resolve_host_leakage(candidates: List[Dict[str, Any]], max_steps: int = 2) -> List[Dict[str, str]]:
    """Step aside from associates named after a competing host (in place).

    If the leading candidate's epithet is a genitive of the genus of another
    candidate in the list from a different class (or kingdom) with meaningful
    support, the image shows that host and the associate's lead is name
    leakage: the associate is removed and the host's lineage leads. Returns
    what was removed.
    """
    removed: List[Dict[str, str]] = []
    for _ in range(max_steps):
        if len(candidates) < 2:
            break
        lead = candidates[0]
        parts = str(lead.get("scientific", "")).split()
        if len(parts) < 2 or not parts[1][:1].islower():
            break
        epithet = parts[1]
        lead_score = float(lead.get("score", 0.0))
        min_host_score = max(HOST_MIN_SCORE, HOST_MIN_SCORE_RATIO * lead_score)
        lead_lin = lead.get("lineage") or {}
        lead_rank = (lead_lin.get("kingdom", ""), lead_lin.get("class", ""))
        host = None
        for other in candidates[1:]:
            if float(other.get("score", 0.0)) < min_host_score:
                continue
            genus = str(other.get("scientific", "")).split()[:1]
            if not genus:
                continue
            o_lin = other.get("lineage") or {}
            if (o_lin.get("kingdom", ""), o_lin.get("class", "")) == lead_rank:
                continue
            if epithet in host_epithet_forms(genus[0]):
                host = other
                break
        if host is None:
            break
        # The associate's evidence is evidence of the host it is named after.
        moved = float(lead.get("score", 0.0))
        removed.append({"associate": lead.get("scientific", ""), "host": host.get("scientific", ""),
                        "moved_mass": moved, "associate_lineage": dict(lead_lin)})
        candidates.pop(0)
        host["score"] = float(host.get("score", 0.0)) + moved
        candidates.sort(key=lambda c: -c["score"])
    return removed


class BioCLIPClassifier:
    """Zero-shot classifier over a caller-supplied taxon list.

    Runs the image encoder through ONNX Runtime when an exported model is
    available (much faster on ARM), otherwise falls back to PyTorch.
    """

    def __init__(self,
                 model_id: str = "hf-hub:imageomics/bioclip-2",
                 onnx_path: str = "",
                 labels_path: str = "",
                 text_embed_path: str = ""):
        self.model_id = model_id
        self.name = f"bioclip:{model_id.split('/')[-1]}"
        self.onnx_path = onnx_path
        self._session = None
        self._torch_model = None
        self._preprocess = None
        self.logit_scale = DEFAULT_LOGIT_SCALE

        self.labels: List[str] = []
        self.text_embeds: Optional[np.ndarray] = None
        # Per-row coarse lineage codes + field-observability prior (filled by
        # load_official_embeddings; absent for hand-built label spaces).
        self._rank_vocab: Optional[List[str]] = None
        self._row_rank_codes: Optional[List[np.ndarray]] = None
        self._row_field_prior: Optional[np.ndarray] = None

        lp = labels_path or os.path.join(CACHE_DIR, "labels.json")
        tp = text_embed_path or os.path.join(CACHE_DIR, "text_embeds.npy")
        if os.path.exists(lp) and os.path.exists(tp):
            with open(lp, encoding="utf-8") as f:
                self.labels = json.load(f)
            self.text_embeds = np.load(tp, mmap_mode="r")
            print(f"🌳 BioCLIP label space: {len(self.labels)} taxa")

        if onnx_path and os.path.exists(onnx_path):
            self._init_onnx(onnx_path)
            self.name += "-onnx"
        else:
            self._init_torch()

    # ---------------- backends ----------------

    def _init_onnx(self, path: str) -> None:
        import onnxruntime as ort
        so = ort.SessionOptions()
        so.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
        so.intra_op_num_threads = _default_onnx_threads()
        so.inter_op_num_threads = 1
        so.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
        self._session = ort.InferenceSession(path, so,
                                             providers=["CPUExecutionProvider"])
        self._input_name = self._session.get_inputs()[0].name
        scale_file = os.path.join(os.path.dirname(path), "logit_scale.txt")
        if os.path.exists(scale_file):
            with open(scale_file, encoding="utf-8") as sf:
                self.logit_scale = float(sf.read().strip())
        print(f"🌳 BioCLIP ONNX encoder ready ({os.path.basename(path)})")

    def _init_torch(self) -> None:
        import torch
        import open_clip
        model, _, preprocess = open_clip.create_model_and_transforms(
            self.model_id)
        model.eval()
        self._torch_model = model
        self._preprocess = preprocess
        self._tokenizer = open_clip.get_tokenizer(self.model_id)
        with torch.no_grad():
            self.logit_scale = float(model.logit_scale.exp())
        print(f"🌳 BioCLIP torch model ready ({self.model_id})")

    # ---------------- label space ----------------

    @staticmethod
    def _is_unit_norm_mmap(mat: np.ndarray, transposed: bool) -> bool:
        """Verify in <0.1 ms whether an embedding table already has unit-norm vectors."""
        if mat.dtype != np.float32:
            return False
        n_vecs = mat.shape[-1] if transposed else mat.shape[0]
        if n_vecs == 0:
            return False
        k = min(64, n_vecs)
        sample = np.asarray(mat[:, :k] if transposed else mat[:k], dtype=np.float32)
        norms = np.linalg.norm(sample, axis=0 if transposed else -1)
        return bool(np.allclose(norms, 1.0, atol=1e-3))

    @staticmethod
    def _meta_cache_paths(json_path: str, npy_path: str) -> Optional[tuple]:
        if os.environ.get("GEMMADEX_DISABLE_CACHE") == "1":
            return None
        try:
            jst = os.stat(json_path)
            nst = os.stat(npy_path)
            sig = (
                f"v3|{_PRIOR_SIGNATURE}|py{sys.version_info.major}.{sys.version_info.minor}|"
                f"{os.path.realpath(json_path)}|{jst.st_size}|{int(jst.st_mtime)}|"
                f"{os.path.realpath(npy_path)}|{nst.st_size}|{int(nst.st_mtime)}"
            )
            digest = hashlib.sha1(sig.encode("utf-8")).hexdigest()[:16]
            cdir = _runtime_cache_dir()
            return (
                os.path.join(cdir, f"tol_{digest}_meta.marshal"),
                os.path.join(cdir, f"tol_{digest}_groups.npz"),
            )
        except Exception:
            return None

    def load_official_embeddings(self, json_path: str, npy_path: str,
                                 kingdom: str = "", max_taxa: int = 0) -> None:
        """Load the precomputed TreeOfLife-200M text embedding table.

        Format is a list of [[7-rank lineage], common_name] paired row-wise
        with an (N, 768) float matrix (stored on disk as (768, N) float32).

        When every row in the published table is retained and already unit-norm
        float32, we keep a zero-copy `mmap` view (`mat.T`) rather than copying
        2.66 GB via fancy indexing, cutting peak RSS by ~7 GB on Pi 5 and Mac.
        """
        mat = np.load(npy_path, mmap_mode="r")
        cache_paths = self._meta_cache_paths(json_path, npy_path) if (not kingdom and not max_taxa) else None

        # Fast warm-start path using cached parsed taxonomy & CSR species groups
        if cache_paths is not None:
            meta_file, npz_file = cache_paths
            if os.path.exists(meta_file) and os.path.exists(npz_file):
                try:
                    with open(meta_file, "rb") as mf:
                        (names, commons, categories,
                         g_names, g_commons, g_cats, rank_vocab) = marshal.load(mf)
                    with np.load(npz_file) as zf:
                        all_kept = bool(int(zf["all_kept"]))
                        keep_arr = zf["keep"]
                        group_of = zf["group_of"]
                        group_order = zf["group_order"]
                        group_offsets = zf["group_offsets"]
                        row_lineage = zf["row_lineage"]
                        row_prior = zf["row_prior"]
                        n_expected = int(zf["n_raw"]) if "n_raw" in zf else len(names)
                    transposed = (mat.shape[0] != n_expected)
                    if all_kept and self._is_unit_norm_mmap(mat, transposed):
                        if transposed and _prefer_ram_transpose():
                            self.text_embeds = np.ascontiguousarray(mat.T)
                        else:
                            self.text_embeds = mat.T if transposed else mat
                    else:
                        sel = np.asarray(mat[:, keep_arr]).T if transposed else np.asarray(mat[keep_arr])
                        arr = np.array(sel, dtype=np.float32, copy=True)
                        norms = np.linalg.norm(arr, axis=-1, keepdims=True)
                        arr /= np.maximum(norms, 1e-8)
                        self.text_embeds = arr

                    self.labels = names
                    self.common_names = commons
                    self.categories = categories
                    self._group_names = g_names
                    self._group_commons = g_commons
                    self._group_categories = g_cats
                    self._group_of = group_of
                    self._group_order = group_order
                    self._group_offsets = group_offsets
                    self._n_groups = len(g_names)
                    self._set_lineage(rank_vocab, row_lineage, row_prior)
                    print(f"🌳 loaded {len(names)} taxa from official TreeOfLife embeddings (mmap+cache)")
                    return
                except Exception:
                    pass

        with open(json_path, encoding="utf-8") as jf:
            raw = json.load(jf)
        n_raw = len(raw)
        transposed = (mat.shape[0] != n_raw)
        if transposed and mat.shape[-1] != n_raw:
            raise ValueError(
                f"embedding/label mismatch: {mat.shape} vs {n_raw}")

        keep, names, commons, categories = [], [], [], []
        vocab_index: Dict[str, int] = {"": 0}
        rank_vocab: List[str] = [""]
        lineage_rows: List[tuple] = []
        prior_rows: List[float] = []
        prior_memo: Dict[tuple, float] = {}
        for i, entry in enumerate(raw):
            lineage, common = entry[0], (entry[1] if len(entry) > 1 else "")
            if kingdom and lineage[0] != kingdom:
                continue
            genus_sp = " ".join(x for x in lineage[-2:] if x).strip()
            if not genus_sp:
                continue
            keep.append(i)
            names.append(genus_sp)
            commons.append(common)
            categories.append(category_for_lineage(lineage))

            coarse = tuple(lineage[:5]) + ("",) * max(0, 5 - len(lineage))
            codes = []
            for name in coarse:
                code = vocab_index.get(name)
                if code is None:
                    code = len(rank_vocab)
                    vocab_index[name] = code
                    rank_vocab.append(name)
                codes.append(code)
            lineage_rows.append(tuple(codes))
            pr = prior_memo.get(coarse)
            if pr is None:
                pr = field_prior_for_lineage(coarse)
                prior_memo[coarse] = pr
            prior_rows.append(pr)

            if max_taxa and len(keep) >= max_taxa:
                break

        all_kept = (not kingdom and not max_taxa and len(keep) == n_raw)
        del raw  # Release parsed JSON AST before building arrays

        if all_kept and self._is_unit_norm_mmap(mat, transposed):
            if transposed and _prefer_ram_transpose():
                self.text_embeds = np.ascontiguousarray(mat.T)
            else:
                # Zero-copy view over the memory-mapped (768, N) float32 file
                self.text_embeds = mat.T if transposed else mat
        else:
            keep_idx = np.asarray(keep, dtype=np.int32)
            sel = np.asarray(mat[:, keep_idx]).T if transposed \
                else np.asarray(mat[keep_idx])
            arr = np.array(sel, dtype=np.float32, copy=True)
            norms = np.linalg.norm(arr, axis=-1, keepdims=True)
            arr /= np.maximum(norms, 1e-8)
            self.text_embeds = arr

        self.labels = names
        self.common_names = commons
        self.categories = categories
        self._build_groups()
        self._set_lineage(
            rank_vocab,
            np.asarray(lineage_rows, dtype=np.int32).reshape(-1, len(LINEAGE_RANKS)),
            np.asarray(prior_rows, dtype=np.float32),
        )
        del lineage_rows, prior_rows

        # Persist parsed metadata + CSR group index to /tmp/gemmadex_cache for fast warm starts
        if cache_paths is not None:
            meta_file, npz_file = cache_paths
            try:
                os.makedirs(os.path.dirname(meta_file), exist_ok=True)
                tmp_meta = f"{meta_file}.{os.getpid()}.tmp"
                tmp_npz = f"{npz_file}.{os.getpid()}.tmp.npz"
                with open(tmp_meta, "wb") as mf:
                    marshal.dump(
                        (
                            self.labels,
                            self.common_names,
                            self.categories,
                            self._group_names,
                            self._group_commons,
                            self._group_categories,
                            self._rank_vocab,
                        ),
                        mf,
                    )
                np.savez(
                    tmp_npz,
                    n_raw=np.int32(n_raw),
                    all_kept=np.uint8(1 if all_kept else 0),
                    keep=np.empty(0, dtype=np.int32) if all_kept else np.asarray(keep, dtype=np.int32),
                    group_of=self._group_of,
                    group_order=self._group_order,
                    group_offsets=self._group_offsets,
                    row_lineage=self._row_lineage,
                    row_prior=self._row_field_prior,
                )
                os.replace(tmp_meta, meta_file)
                os.replace(tmp_npz, npz_file)
            except Exception:
                pass

        print(f"🌳 loaded {len(names)} taxa"
              + (f" (kingdom={kingdom})" if kingdom else "")
              + f" from official TreeOfLife embeddings")

    def build_text_embeddings(self, taxa: List[Dict[str, str]],
                              out_dir: str = CACHE_DIR,
                              batch_size: int = 256) -> None:
        """Precompute and cache text embeddings for a taxon list.

        Run once, offline, on any machine. `taxa` entries need a 'scientific'
        key and may carry lineage fields (kingdom/phylum/class/order/family)
        which materially improve BioCLIP accuracy.
        """
        import torch
        if self._torch_model is None:
            self._init_torch()
        os.makedirs(out_dir, exist_ok=True)

        names, prompts_per_name = [], []
        for t in taxa:
            sci = t.get("scientific", "").strip()
            if not sci:
                continue
            lineage = " ".join(
                t.get(k, "") for k in
                ("kingdom", "phylum", "class", "order", "family")).split()
            full = " ".join(lineage + [sci]) if lineage else sci
            names.append(sci)
            prompts_per_name.append(_clip_prompt_templates(full))

        print(f"🌳 embedding {len(names)} taxa "
              f"x{len(prompts_per_name[0])} prompts ...")
        embeds = []
        with torch.no_grad():
            for i in range(0, len(names), batch_size):
                chunk = prompts_per_name[i:i + batch_size]
                flat = [p for group in chunk for p in group]
                toks = self._tokenizer(flat)
                feats = self._torch_model.encode_text(toks)
                feats = feats / feats.norm(dim=-1, keepdim=True)
                # Average the template ensemble, then renormalise.
                feats = feats.reshape(len(chunk), len(chunk[0]), -1).mean(1)
                feats = feats / feats.norm(dim=-1, keepdim=True)
                embeds.append(feats.cpu().numpy().astype(np.float32))
                print(f"   {min(i+batch_size, len(names))}/{len(names)}",
                      end="\r")

        mat = np.concatenate(embeds, 0)
        np.save(os.path.join(out_dir, "text_embeds.npy"), mat)
        with open(os.path.join(out_dir, "labels.json"), "w", encoding="utf-8") as lf:
            json.dump(names, lf)
        self.labels, self.text_embeds = names, mat
        print(f"\n🌳 cached {mat.shape[0]} text embeddings -> {out_dir}")

    # ---------------- inference ----------------

    @staticmethod
    def crop_box(width: int, height: int, crop_frac: float = 1.0) -> tuple:
        """Centred square crop box `(x0, y0, x1, y1)` covering `crop_frac` of
        the short side. `crop_frac=1.0` is the standard CLIP centre square."""
        s = max(1, int(round(min(width, height) * max(0.05, min(1.0, crop_frac)))))
        x0 = (width - s) // 2
        y0 = (height - s) // 2
        return (x0, y0, x0 + s, y0 + s)

    @staticmethod
    def _prep_numpy(image: Any, size: int = 224, crop_frac: float = 1.0) -> np.ndarray:
        """CLIP preprocessing without torchvision, for the ONNX path.

        `image` is a path or a PIL image; `crop_frac` < 1 zooms into the centre
        (the viewfinder reticle) before resizing.
        """
        img = image if isinstance(image, Image.Image) else Image.open(image)
        img = img.convert("RGB")
        w, h = img.size
        img = img.crop(BioCLIPClassifier.crop_box(w, h, crop_frac))
        img = img.resize((size, size), Image.Resampling.BICUBIC)
        x = np.asarray(img, dtype=np.float32) / 255.0
        mean = np.array([0.48145466, 0.4578275, 0.40821073], np.float32)
        std = np.array([0.26862954, 0.26130258, 0.27577711], np.float32)
        x = (x - mean) / std
        return np.expand_dims(x.transpose(2, 0, 1), 0)

    def encode_image(self, image: Any, crop_frac: float = 1.0) -> np.ndarray:
        """Unit-norm (1, D) image embedding of a path or PIL image."""
        if self._session is not None:
            x = self._prep_numpy(image, crop_frac=crop_frac)
            feat = self._session.run(None, {self._input_name: x})[0]
        else:
            import torch
            img = image if isinstance(image, Image.Image) else Image.open(image)
            img = img.convert("RGB")
            if crop_frac < 1.0:
                img = img.crop(self.crop_box(img.width, img.height, crop_frac))
            with torch.no_grad():
                feat = self._torch_model.encode_image(
                    self._preprocess(img).unsqueeze(0)).cpu().numpy()
        feat = feat.astype(np.float32)
        return feat / np.linalg.norm(feat, axis=-1, keepdims=True)

    def _set_lineage(self, rank_vocab: List[str], row_lineage: np.ndarray,
                     row_prior: np.ndarray) -> None:
        """Install per-row coarse lineage codes and the field prior."""
        n = len(self.labels)
        if row_lineage.shape[0] != n or row_prior.shape[0] != n:
            raise ValueError("lineage/prior rows do not match label rows")
        self._rank_vocab = list(rank_vocab)
        self._row_lineage = row_lineage
        self._row_rank_codes = [np.ascontiguousarray(row_lineage[:, r])
                                for r in range(row_lineage.shape[1])]
        self._row_field_prior = np.ascontiguousarray(row_prior, dtype=np.float32)
        self._prior_is_trivial = bool(np.all(self._row_field_prior >= 1.0))

    def row_lineage(self, row: int) -> Dict[str, str]:
        if self._row_rank_codes is None or self._rank_vocab is None:
            return {}
        return {rank: self._rank_vocab[int(self._row_rank_codes[r][row])]
                for r, rank in enumerate(LINEAGE_RANKS)}

    def _build_groups(self) -> None:
        """Group label rows that denote the same organism at binomial rank.

        Precomputes a compact CSR index (`_group_order`, `_group_offsets`) so
        per-query max-cosine lookup for top-k groups is O(1) instead of scanning
        867k rows per candidate.
        """
        n_labels = len(self.labels)
        self._group_of = np.empty(n_labels, dtype=np.int32)
        self._group_names: List[str] = []
        self._group_commons: List[str] = []
        self._group_categories: List[str] = []
        commons_src = getattr(self, "common_names", None)
        cats_src = getattr(self, "categories", None)
        has_commons = bool(commons_src)
        has_cats = bool(cats_src)

        index: Dict[str, int] = {}
        for i, name in enumerate(self.labels):
            parts = name.split()
            key = " ".join(parts[:2]).lower() if len(parts) >= 2 else name.lower()
            com = commons_src[i] if (has_commons and i < len(commons_src)) else ""
            cat = cats_src[i] if (has_cats and i < len(cats_src)) else ""
            gid = index.get(key)
            if gid is None:
                gid = len(self._group_names)
                index[key] = gid
                self._group_names.append(" ".join(parts[:2]) if len(parts) >= 2
                                         else name)
                self._group_commons.append(com)
                self._group_categories.append(cat)
            else:
                if com and not self._group_commons[gid]:
                    self._group_commons[gid] = com
                if cat and not self._group_categories[gid]:
                    self._group_categories[gid] = cat
            self._group_of[i] = gid

        self._n_groups = len(self._group_names)
        self._group_order = np.argsort(self._group_of, kind="stable").astype(np.int32)
        counts = np.bincount(self._group_of, minlength=self._n_groups)
        self._group_offsets = np.empty(self._n_groups + 1, dtype=np.int32)
        self._group_offsets[0] = 0
        np.cumsum(counts, out=self._group_offsets[1:])

        if self._n_groups != n_labels:
            print(f"🌳 collapsed {n_labels} rows -> "
                   f"{self._n_groups} species groups")

    def predict(self, image: Any, top_k: int = 5, aggregate: bool = True,
                crop_frac: float = 1.0, use_prior: bool = True) -> Dict[str, Any]:
        """Return ranked taxa with softmax probabilities.

        With `aggregate`, probability mass is summed across synonyms and
        subspecies of the same binomial (see _build_groups). `crop_frac` < 1
        classifies a tighter centre crop (the reticle); `use_prior` applies the
        field-observability prior (see field_prior_for_lineage).
        """
        t0 = time.time()
        if self.text_embeds is None or not self.labels:
            raise RuntimeError(
                "No label space. Call build_text_embeddings() or "
                "load_official_embeddings() first.")
        feat = self.encode_image(image, crop_frac=crop_frac)
        t_enc = time.time()
        r = self.rank_feature(feat, top_k=top_k, aggregate=aggregate, use_prior=use_prior)
        r["crop_frac"] = float(crop_frac)
        r["encode_ms"] = int((t_enc - t0) * 1000)
        r["elapsed_ms"] = int((time.time() - t0) * 1000)
        return r

    def rank_feature(self, feat: np.ndarray, top_k: int = 5, aggregate: bool = True,
                     use_prior: bool = True) -> Dict[str, Any]:
        """Rank the label space for one unit-norm image embedding.

        Besides the top-k candidates this reports the hierarchical marginals
        the decision layer uses to tell a clear single subject from a
        cluttered or ambiguous frame:

          lineage_mass  probability mass of the top-1 candidate's kingdom /
                        phylum / class / order / family, summed over EVERY
                        taxon in the table (e.g. how much of the image's
                        belief is "some plant" vs "some arachnid").
          prior_suppressed_mass
                        fraction of raw softmax mass the field prior removed
                        (host-leakage onto microscopic / parasitic taxa).
          raw_top       best taxon before the prior, for diagnostics.
        """
        t0 = time.time()
        cos = (np.asarray(feat, dtype=np.float32).reshape(1, -1) @ self.text_embeds.T)[0]
        probs = cos * np.float32(self.logit_scale)
        probs -= probs.max()
        np.exp(probs, out=probs)

        prior = self._row_field_prior if use_prior else None
        raw_top_row = int(np.argmax(probs))
        suppressed = 0.0
        if (prior is not None) and not getattr(self, "_prior_is_trivial", False):
            raw_total = float(probs.sum())
            probs *= prior
            kept_total = float(probs.sum())
            suppressed = 1.0 - kept_total / raw_total if raw_total > 0 else 0.0
            probs /= max(kept_total, 1e-30)
        else:
            probs /= probs.sum()

        # Hierarchical marginals over the whole table (5 bincounts, ~ms).
        rank_mass = None
        if (self._row_rank_codes is not None) and (self._rank_vocab is not None):
            nv = len(self._rank_vocab)
            rank_mass = [np.bincount(codes, weights=probs, minlength=nv)
                         for codes in self._row_rank_codes]

        row_probs = probs
        top_k_out = top_k
        top_k = max(top_k, HOST_SCAN_K)  # scan deeper for host-epithet leakage
        if aggregate:
            if (getattr(self, "_group_of", None) is None
                    or len(self._group_of) != len(self.labels)
                    or getattr(self, "_group_offsets", None) is None):
                self._build_groups()
            probs = np.bincount(self._group_of, weights=row_probs,
                                minlength=self._n_groups).astype(np.float32)
            names = self._group_names
            commons = self._group_commons
            cats = self._group_categories
            k = min(max(top_k, 2), len(probs))
            part = np.argpartition(probs, -k)[-k:]
            idx = part[np.argsort(probs[part])[::-1]]
            # O(1) CSR slice lookup for each winning group's max cosine
            top_cos, top_row = {}, {}
            for g in idx[:top_k]:
                gi = int(g)
                s = int(self._group_offsets[gi])
                e = int(self._group_offsets[gi + 1])
                rows = self._group_order[s:e]
                j = int(np.argmax(cos[rows]))
                top_cos[gi] = float(cos[rows[j]])
                top_row[gi] = int(rows[j])
        else:
            names = self.labels
            commons = getattr(self, "common_names", None) or [""] * len(names)
            cats = getattr(self, "categories", None) or [""] * len(names)
            k = min(max(top_k, 2), len(probs))
            part = np.argpartition(probs, -k)[-k:]
            idx = part[np.argsort(probs[part])[::-1]]
            top_cos = {int(i): float(cos[int(i)]) for i in idx[:top_k]}
            top_row = {int(i): int(i) for i in idx[:top_k]}

        candidates = []
        for i in idx[:top_k]:
            ii = int(i)
            cand = {"scientific": names[ii],
                    "common": commons[ii] if commons else "",
                    "category": cats[ii] if cats else "",
                    "score": float(probs[ii]),
                    "cosine": top_cos[ii]}
            lin = self.row_lineage(top_row[ii])
            if lin:
                cand["lineage"] = lin
                cand["field_prior"] = float(self._row_field_prior[top_row[ii]])
            cand["_row"] = top_row[ii]
            candidates.append(cand)

        host_leakage = resolve_host_leakage(candidates) if use_prior else []

        top = candidates[0]["score"] if candidates else 0.0
        second = candidates[1]["score"] if len(candidates) > 1 else 0.0
        # Ratio of best to runner-up. Unlike softmax probability this does not
        # shrink as the label space grows, so it is comparable across models.
        margin = float(top / (top + second)) if (top + second) > 0 else 0.0

        lineage_mass: Dict[str, float] = {}
        if (rank_mass is not None) and candidates:
            row0 = candidates[0]["_row"]
            lead_lin = candidates[0].get("lineage") or {}
            for r, rank in enumerate(LINEAGE_RANKS):
                code = int(self._row_rank_codes[r][row0])
                # Rank left blank in the table: no evidence either way.
                m = float(rank_mass[r][code]) if code != 0 else 1.0
                for hl in host_leakage:
                    if (hl.get("associate_lineage") or {}).get(rank, "") != lead_lin.get(rank, ""):
                        m += float(hl.get("moved_mass", 0.0))
                lineage_mass[rank] = min(1.0, m)

        raw_top = {"scientific": self.labels[raw_top_row], "cosine": float(cos[raw_top_row])}
        if self._row_field_prior is not None:
            raw_top["field_prior"] = float(self._row_field_prior[raw_top_row])
        for cand in candidates:
            cand.pop("_row", None)
        return {
            "candidates": candidates[:top_k_out],
            "margin": margin,
            "host_leakage": host_leakage,
            "top_cosine": float(cos.max()),
            "lineage_mass": lineage_mass,
            "prior_suppressed_mass": float(suppressed),
            "raw_top": raw_top,
            "n_classes": len(names),
            "rank_ms": int((time.time() - t0) * 1000),
        }

if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("images", nargs="*")
    ap.add_argument("--model", default="hf-hub:imageomics/bioclip-2")
    ap.add_argument("--onnx", default="")
    args = ap.parse_args()

    c = BioCLIPClassifier(model_id=args.model, onnx_path=args.onnx)
    for p in args.images:
        r = c.predict(p)
        print(f"\n{os.path.basename(p)}  ({r['elapsed_ms']} ms)")
        for cand in r["candidates"]:
            print(f"   {cand['score']*100:6.2f}%  {cand['scientific']}")
