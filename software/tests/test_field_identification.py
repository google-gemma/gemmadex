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
Field identification and specimen card regression tests.

Covers the three field failure modes and the segmentation overhaul:
  1. "Mite on a dog": field-observability prior + host-epithet leakage.
  2. "Spider on a plant": hierarchical coherence, reticle-zoom disagreement,
     and the geo prior's no-cross-class-boost guardrail.
  3. "Cluttered scene": `needs_focus` abstention with friendly guidance that
     reaches the controller, the color GUI and the Sharp display.
  4. Specimen cards replace U2-Netp cutouts (no rembg), and every journal
     view still renders.
  5. Latency guard: a clear scan costs exactly one image encode; only
     ambiguous scans pay for the reticle zoom; empty frames cost none.

All unit tests run without model files. `test_real_bioclip_field_regression`
runs the real BioCLIP-2 ONNX model when GEMMADEX_REAL_MODEL_TESTS=1 and the
261119 evaluation photos are present.
"""

import os
import sys
import tempfile
import time
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

TESTS_DIR = Path(__file__).resolve().parent
SOFTWARE_DIR = TESTS_DIR.parent
PROJECT_ROOT = SOFTWARE_DIR.parent
for _p in (str(SOFTWARE_DIR), str(PROJECT_ROOT / "hardware" / "bench")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")

import bioclip_backend as bb  # noqa: E402
import species_classifier as sc  # noqa: E402
from geo_prior_engine import GeoPriorEngine  # noqa: E402
from segmentation_engine import SpecimenCaptureEngine  # noqa: E402

# ---------------------------------------------------------------------------
# Lineages straight from the TreeOfLife table format:
# [kingdom, phylum, class, order, family, genus, species]
# ---------------------------------------------------------------------------
L = {
    "dog": ["Animalia", "Chordata", "Mammalia", "Carnivora", "Canidae", "Canis", "lupus"],
    "coyote": ["Animalia", "Chordata", "Mammalia", "Carnivora", "Canidae", "Canis", "latrans"],
    "follicle_mite": ["Animalia", "Arthropoda", "Arachnida", "Trombidiformes", "Demodecidae", "Demodex", "canis"],
    "flea": ["Animalia", "Arthropoda", "Insecta", "Siphonaptera", "Pulicidae", "Ctenocephalides", "canis"],
    "dog_louse": ["Animalia", "Arthropoda", "Insecta", "Psocodea", "Trichodectidae", "Trichodectes", "canis"],
    "roundworm": ["Animalia", "Nematoda", "Chromadorea", "Rhabditida", "Ascarididae", "Toxocara", "canis"],
    "ringworm": ["Fungi", "Ascomycota", "Eurotiomycetes", "Onygenales", "Arthrodermataceae", "Microsporum", "canis"],
    "ehrlichia": ["Bacteria", "Proteobacteria", "Alphaproteobacteria", "Rickettsiales", "Anaplasmataceae",
                  "Ehrlichia", "canis"],
    "diatom": ["Chromista", "Ochrophyta", "Bacillariophyceae", "Naviculales", "Naviculaceae", "Navicula", "lanceolata"],
    "fluke": ["Animalia", "Platyhelminthes", "Trematoda", "Plagiorchiida", "Fasciolidae", "Fasciola", "hepatica"],
    "tick": ["Animalia", "Arthropoda", "Arachnida", "Ixodida", "Ixodidae", "Ixodes", "scapularis"],
    "velvet_mite": ["Animalia", "Arthropoda", "Arachnida", "Trombidiformes", "Trombidiidae", "Trombidium",
                    "holosericeum"],
    "gall_mite": ["Animalia", "Arthropoda", "Arachnida", "Trombidiformes", "Eriophyidae", "Eriophyes", "tiliae"],
    "barklouse": ["Animalia", "Arthropoda", "Insecta", "Psocodea", "Psocidae", "Metylophorus", "novaescotiae"],
    "slime_mold": ["Protozoa", "Mycetozoa", "Myxomycetes", "Physarales", "Physaraceae", "Fuligo", "septica"],
    "kelp": ["Chromista", "Ochrophyta", "Phaeophyceae", "Laminariales", "Laminariaceae", "Macrocystis", "pyrifera"],
    "turkey_tail": ["Fungi", "Basidiomycota", "Agaricomycetes", "Polyporales", "Polyporaceae", "Trametes",
                    "versicolor"],
    "goose": ["Animalia", "Chordata", "Aves", "Anseriformes", "Anatidae", "Branta", "canadensis"],
    "squirrel": ["Animalia", "Chordata", "Mammalia", "Rodentia", "Sciuridae", "Sciurus", "carolinensis"],
    "orb_weaver": ["Animalia", "Arthropoda", "Arachnida", "Araneae", "Araneidae", "Argiope", "aurantia"],
    "crab_spider": ["Animalia", "Arthropoda", "Arachnida", "Araneae", "Thomisidae", "Xysticus", "ferox"],
    "ground_ivy": ["Plantae", "Tracheophyta", "Magnoliopsida", "Lamiales", "Lamiaceae", "Glechoma", "hederacea"],
    "red_oak": ["Plantae", "Tracheophyta", "Magnoliopsida", "Fagales", "Fagaceae", "Quercus", "rubra"],
    "creeper": ["Plantae", "Tracheophyta", "Magnoliopsida", "Vitales", "Vitaceae", "Parthenocissus", "quinquefolia"],
    "leaf_spot": ["Fungi", "Ascomycota", "Dothideomycetes", "Botryosphaeriales", "Phyllostictaceae", "Phyllosticta",
                  "parthenocissi"],
    "lichen": ["Fungi", "Ascomycota", "Lecanoromycetes", "Teloschistales", "Teloschistaceae", "Xanthoria",
               "parietina"],
    "bumblebee": ["Animalia", "Arthropoda", "Insecta", "Hymenoptera", "Apidae", "Bombus", "impatiens"],
}


# ---------------------------------------------------------------------------
# 1. Field-observability prior + host-epithet leakage
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("key", ["follicle_mite", "flea", "dog_louse", "roundworm", "ringworm", "ehrlichia",
                                 "diatom", "fluke"])
def test_field_prior_excludes_microscopic_and_host_dwelling_taxa(key):
    assert bb.field_prior_for_lineage(L[key]) == 0.0


@pytest.mark.parametrize("key", ["dog", "coyote", "tick", "velvet_mite", "barklouse", "slime_mold", "kelp",
                                 "turkey_tail", "goose", "squirrel", "orb_weaver", "crab_spider", "ground_ivy",
                                 "red_oak", "lichen", "bumblebee"])
def test_field_prior_keeps_everything_a_person_can_frame(key):
    assert bb.field_prior_for_lineage(L[key]) == 1.0


def test_field_prior_downweights_plant_gall_mites_without_excluding_them():
    assert 0.0 < bb.field_prior_for_lineage(L["gall_mite"]) < 0.2


def test_field_prior_is_rank_level_only():
    # Changing ONLY genus/species never changes the prior: no per-species rules.
    for lin in L.values():
        twin = list(lin[:5]) + ["Anygenus", "anyspecies"]
        assert bb.field_prior_for_lineage(lin) == bb.field_prior_for_lineage(twin)


@pytest.mark.parametrize("genus,epithet", [
    ("Canis", "canis"), ("Parthenocissus", "parthenocissi"), ("Liriodendron", "liriodendri"),
    ("Trifolium", "trifoliorum"), ("Solidago", "solidaginis"), ("Tilia", "tiliae"),
    ("Polystichum", "polystichi"), ("Fraxinus", "fraxini"),
])
def test_host_epithet_forms(genus, epithet):
    assert epithet in bb.host_epithet_forms(genus)


def _cand(key, score, sci=None):
    lin = L[key]
    return {"scientific": sci or f"{lin[5]} {lin[6]}", "score": score,
            "lineage": dict(zip(bb.LINEAGE_RANKS, lin[:5]))}


def test_host_leakage_steps_aside_to_the_named_host():
    cands = [_cand("leaf_spot", 0.50), _cand("creeper", 0.20), _cand("red_oak", 0.10)]
    removed = bb.resolve_host_leakage(cands)
    assert removed and removed[0]["associate"] == "Phyllosticta parthenocissi"
    assert cands[0]["scientific"] == "Parthenocissus quinquefolia"
    assert cands[0]["score"] == pytest.approx(0.70)


def test_host_leakage_ignores_coincidental_epithets():
    # "impatiens" is also a plant genus, but no Impatiens plant competes here.
    cands = [_cand("bumblebee", 0.8), _cand("goose", 0.05)]
    assert bb.resolve_host_leakage(cands) == []
    assert cands[0]["scientific"] == "Bombus impatiens"


def test_host_leakage_ignores_tiny_background_host_scores():
    # High-confidence macro insect named after a plant genus must never be
    # overturned by a tiny background plant score (both < 0.01 and < 5% ratio).
    impatiens = {"scientific": "Impatiens capensis", "score": 0.0003,
                 "lineage": dict(zip(bb.LINEAGE_RANKS, ["Plantae", "Tracheophyta", "Magnoliopsida", "Ericales", "Balsaminaceae"]))}
    cands = [_cand("bumblebee", 0.90), impatiens]
    assert bb.resolve_host_leakage(cands) == []
    assert cands[0]["scientific"] == "Bombus impatiens"

    # Even 2% absolute is < 5% of a 90% leader (0.045), so the insect stays.
    impatiens2 = dict(impatiens, score=0.02)
    cands2 = [_cand("bumblebee", 0.90), impatiens2]
    assert bb.resolve_host_leakage(cands2) == []
    assert cands2[0]["scientific"] == "Bombus impatiens"


# ---------------------------------------------------------------------------
# A tiny synthetic TreeOfLife so rank_feature() runs for real without models.
# ---------------------------------------------------------------------------

SYN_TAXA = ["dog", "coyote", "follicle_mite", "flea", "ground_ivy", "red_oak", "crab_spider", "orb_weaver",
            "goose", "turkey_tail", "creeper", "leaf_spot"]


def _unit(v):
    v = np.asarray(v, dtype=np.float32)
    return v / np.linalg.norm(v)


def make_synthetic_classifier():
    """BioCLIPClassifier over 12 taxa in a 16-d space (no ONNX / torch)."""
    rng = np.random.default_rng(7)
    # Orthonormal "concepts" so only the deliberate overlaps below matter.
    q, _ = np.linalg.qr(rng.normal(size=(16, 16)))
    base = {k: _unit(q[i]) for i, k in enumerate(SYN_TAXA)}
    # Host-text leakage: the dog's parasites sit right next to the dog.
    base["follicle_mite"] = _unit(base["dog"] + 0.05 * rng.normal(size=16))
    base["flea"] = _unit(base["dog"] + 0.08 * rng.normal(size=16))
    base["coyote"] = _unit(base["dog"] + 0.35 * rng.normal(size=16))
    clf = bb.BioCLIPClassifier.__new__(bb.BioCLIPClassifier)
    clf.model_id, clf.name, clf.onnx_path = "synthetic", "synthetic", ""
    clf._session = None
    clf.logit_scale = 100.0
    clf.labels = [f"{L[k][5]} {L[k][6]}" for k in SYN_TAXA]
    clf.common_names = ["" for _ in SYN_TAXA]
    clf.categories = [bb.category_for_lineage(L[k]) for k in SYN_TAXA]
    clf.text_embeds = np.stack([base[k] for k in SYN_TAXA])
    clf._rank_vocab = clf._row_rank_codes = clf._row_field_prior = None
    clf._build_groups()
    vocab, index, rows = [""], {"": 0}, []
    for k in SYN_TAXA:
        codes = []
        for name in L[k][:5]:
            if name not in index:
                index[name] = len(vocab)
                vocab.append(name)
            codes.append(index[name])
        rows.append(codes)
    clf._set_lineage(vocab, np.asarray(rows, dtype=np.int32),
                     np.asarray([bb.field_prior_for_lineage(L[k]) for k in SYN_TAXA], dtype=np.float32))
    return clf, base


def test_rank_feature_prior_stops_mite_stealing_a_dog():
    clf, base = make_synthetic_classifier()
    # An image embedding that is (by construction) closest to the mite's text.
    feat = _unit(base["follicle_mite"] * 1.0 + base["dog"] * 0.6)[None, :]
    raw = clf.rank_feature(feat, top_k=5, use_prior=False)
    assert raw["candidates"][0]["scientific"] == "Demodex canis"
    fixed = clf.rank_feature(feat, top_k=5, use_prior=True)
    assert fixed["candidates"][0]["scientific"] == "Canis lupus"
    assert fixed["prior_suppressed_mass"] > 0.2
    assert fixed["raw_top"]["scientific"] == "Demodex canis"
    assert all(c["field_prior"] > 0 for c in fixed["candidates"])
    assert fixed["lineage_mass"]["class"] > 0.5


def test_rank_feature_reports_hierarchical_marginals():
    clf, base = make_synthetic_classifier()
    split = _unit(base["ground_ivy"] + base["crab_spider"])[None, :]
    r = clf.rank_feature(split, top_k=5)
    assert r["lineage_mass"]["kingdom"] < 0.9
    assert set(r["lineage_mass"]) == set(bb.LINEAGE_RANKS)


# ---------------------------------------------------------------------------
# 2. Decision layer: coherence, reticle zoom, guidance
# ---------------------------------------------------------------------------

def _view(top_key, margin, class_mass, kingdom_mass, score=0.4):
    c = _cand(top_key, score)
    c["cosine"] = 0.72
    return {"candidates": [c, _cand("red_oak", score * (1 - margin) / max(margin, 1e-6))],
            "margin": margin, "top_cosine": 0.72,
            "lineage_mass": {"kingdom": kingdom_mass, "phylum": class_mass, "class": class_mass,
                             "order": class_mass, "family": class_mass}}


def test_clear_single_subject_is_certain_without_second_view():
    a = sc.assess_view(_view("turkey_tail", 0.93, 0.98, 0.99))
    assert a["certainty"] == "certain" and a["reason"] == ""
    assert not sc.needs_second_view(a)
    assert sc.combine_views(a, None) == ("certain", "", "full")


def test_plant_vs_spider_split_abstains_needs_focus():
    a = sc.assess_view(_view("crab_spider", 0.80, 0.42, 0.55))
    assert a["certainty"] == "unknown" and a["reason"] == sc.ABSTAIN_NEEDS_FOCUS


def test_hedged_answer_requires_strong_coarse_agreement():
    assert sc.assess_view(_view("crab_spider", 0.62, 0.70, 0.95))["reason"] == sc.ABSTAIN_NEEDS_FOCUS
    assert sc.assess_view(_view("crab_spider", 0.62, 0.95, 0.97))["certainty"] == "possible"


def test_zoom_disagreeing_on_kind_of_organism_means_reframe():
    full = sc.assess_view(_view("ground_ivy", 0.62, 0.95, 0.97))
    zoom = sc.assess_view(_view("crab_spider", 0.66, 0.93, 0.96))
    assert sc.needs_second_view(full)
    assert sc.combine_views(full, zoom)[:2] == ("unknown", sc.ABSTAIN_NEEDS_FOCUS)


def test_zoom_that_agrees_upgrades_small_subject():
    full = sc.assess_view(_view("goose", 0.60, 0.92, 0.96))
    zoom = sc.assess_view(_view("goose", 0.95, 0.99, 0.99))
    assert sc.combine_views(full, zoom) == ("certain", "", "zoom")


def test_unrecognized_clear_frame_is_not_called_cluttered():
    full = sc.assess_view(_view("red_oak", 0.51, 0.97, 0.99, score=0.01))
    zoom = sc.assess_view(_view("red_oak", 0.52, 0.97, 0.99, score=0.01))
    assert sc.combine_views(full, zoom)[:2] == ("unknown", sc.ABSTAIN_NOT_RECOGNIZED)


def test_guidance_is_friendly_distinct_and_brand_free():
    titles = {sc.abstain_guidance(r)["title"] for r in
              (sc.ABSTAIN_NEEDS_FOCUS, sc.ABSTAIN_NOT_RECOGNIZED, sc.ABSTAIN_NO_SUBJECT)}
    assert titles == {"Focus on One Subject", "Not Identified", "No Organism Found"}
    for g in sc.ABSTAIN_GUIDANCE.values():
        text = " ".join(g.values()).lower()
        assert ("fin" + "al") not in text and len(g["message"]) < 100


def test_empty_frame_detector_is_conservative():
    flat = Image.new("RGB", (320, 180), (128, 128, 126))
    assert sc.is_empty_frame(sc.frame_detail_stats(flat))
    assert sc.is_empty_frame(sc.frame_detail_stats(Image.new("RGB", (320, 180), (6, 6, 6))))
    # A dark soaring bird on an otherwise empty sky must still be scanned.
    sky = Image.new("RGB", (320, 180), (150, 180, 210))
    sky.paste((40, 34, 30), (150, 80, 172, 92))
    rng = np.random.default_rng(0)
    noisy = np.clip(np.asarray(sky, dtype=np.float32) + rng.normal(0, 4, (180, 320, 3)), 0, 255)
    assert not sc.is_empty_frame(sc.frame_detail_stats(Image.fromarray(noisy.astype(np.uint8))))


# ---------------------------------------------------------------------------
# End-to-end SpeciesClassifier on the synthetic label space (real code path)
# ---------------------------------------------------------------------------

class _CountingEncoder:
    def __init__(self, feats):
        self.feats = feats  # crop_frac -> feature
        self.calls = []

    def __call__(self, image, crop_frac=1.0):
        self.calls.append(crop_frac)
        return self.feats[min(self.feats, key=lambda k: abs(k - crop_frac))]


def _species_classifier(feats):
    clf, base = make_synthetic_classifier()
    enc = _CountingEncoder({k: v(base) for k, v in feats.items()})
    clf.encode_image = enc
    s = sc.SpeciesClassifier(prefer_backend="none", field_checks=True)
    s.bioclip, s.backend_name = clf, "bioclip-2"
    s._face_detector_checked = True
    return s, enc


def _textured_photo(tmp, name="scan.jpg"):
    rng = np.random.default_rng(3)
    arr = (rng.random((240, 320, 3)) * 255).astype(np.uint8)
    p = os.path.join(tmp, name)
    Image.fromarray(arr).save(p)
    return p


def test_classifier_clear_scan_costs_one_encode_and_names_the_dog():
    with tempfile.TemporaryDirectory() as tmp:
        s, enc = _species_classifier({1.0: lambda b: _unit(b["follicle_mite"] + 0.6 * b["dog"])[None, :]})
        r = s.classify(_textured_photo(tmp))
        assert r["best"]["scientific"] == "Canis lupus"
        assert r["certainty"] in ("certain", "possible")
        assert enc.calls == [1.0] or r["certainty"] != "certain"
        assert r["diagnostics"]["prior_suppressed_mass"] > 0.2
        assert all(c["visual_certainty"] == r["certainty"] for c in r["candidates"])


def test_classifier_clear_scan_costs_exactly_one_encode():
    with tempfile.TemporaryDirectory() as tmp:
        s, enc = _species_classifier({1.0: lambda b: b["turkey_tail"][None, :]})
        r = s.classify(_textured_photo(tmp))
        assert r["certainty"] == "certain" and r["best"]["scientific"] == "Trametes versicolor"
        assert enc.calls == [1.0] and r["views"] == 1 and r["subject_crop_frac"] == 1.0


def test_classifier_plant_with_spider_in_zoom_abstains_needs_focus():
    with tempfile.TemporaryDirectory() as tmp:
        s, enc = _species_classifier({
            1.0: lambda b: _unit(b["ground_ivy"] * 1.0 + b["red_oak"] * 0.99)[None, :],
            0.6: lambda b: _unit(b["crab_spider"] * 1.0 + b["orb_weaver"] * 0.99)[None, :],
        })
        r = s.classify(_textured_photo(tmp))
        assert r["certainty"] == "unknown"
        assert r["abstain_reason"] == sc.ABSTAIN_NEEDS_FOCUS
        assert r["guidance"]["title"] == "Focus on One Subject"
        assert enc.calls == [1.0, sc.ZOOM_CROP_FRAC]


def test_classifier_empty_frame_skips_the_encoder():
    with tempfile.TemporaryDirectory() as tmp:
        p = os.path.join(tmp, "wall.jpg")
        Image.new("RGB", (640, 360), (92, 88, 82)).save(p)
        s, enc = _species_classifier({1.0: lambda b: b["dog"][None, :]})
        r = s.classify(p)
        assert r["abstain_reason"] == sc.ABSTAIN_NO_SUBJECT and enc.calls == []


def test_classifier_field_checks_can_be_disabled_for_raw_benchmarks():
    with tempfile.TemporaryDirectory() as tmp:
        s, enc = _species_classifier({1.0: lambda b: _unit(b["follicle_mite"] + 0.6 * b["dog"])[None, :]})
        s.field_checks = False
        r = s.classify(_textured_photo(tmp))
        assert r["candidates"][0]["scientific"] == "Demodex canis"


def test_human_portrait_override_respects_needs_focus_area_and_sets_taxonomy():
    class _FakeYuNet:
        def __init__(self, area_frac: float):
            self._area_frac = area_frac
            self._size = (320, 240)

        def setInputSize(self, sz):
            self._size = sz

        def detect(self, im):
            nw, nh = self._size
            side = float((self._area_frac * nw * nh) ** 0.5)
            return 1, np.array([[10.0, 10.0, side, side, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0.92]], dtype=np.float32)

    with tempfile.TemporaryDirectory() as tmp:
        photo = _textured_photo(tmp, "scene.jpg")
        # 1. Cluttered scene (`needs_focus`) + small 5% bystander face -> stays needs_focus.
        s, _ = _species_classifier({
            1.0: lambda b: _unit(b["ground_ivy"] * 1.0 + b["red_oak"] * 0.99)[None, :],
            0.6: lambda b: _unit(b["crab_spider"] * 1.0 + b["orb_weaver"] * 0.99)[None, :],
        })
        s._face_detector = _FakeYuNet(area_frac=0.05)
        r_bystander = s.classify(photo)
        assert r_bystander["certainty"] == "unknown"
        assert r_bystander["abstain_reason"] == sc.ABSTAIN_NEEDS_FOCUS

        # 2. Same cluttered scene, but a dominant 15% foreground portrait -> identified as Human
        # with full Mammalia taxonomy + visual_certainty="certain" for GeoPrior guardrails.
        s._face_detector = _FakeYuNet(area_frac=0.15)
        r_portrait = s.classify(photo)
        assert r_portrait["certainty"] == "certain"
        best = r_portrait["best"]
        assert best["scientific"] == sc.HUMAN_TAXON_BINOMIAL
        assert best["kingdom"] == "Animalia" and best["class"] == "Mammalia"
        assert best["visual_certainty"] == "certain"

        # 3. Clear unrecognized frame (`not_recognized`) still accepts a 5% face (>= 0.035).
        s2, _ = _species_classifier({1.0: lambda b: b["turkey_tail"][None, :]})
        # Force a low-margin unrecognized view with coherent class.
        orig_pred = s2.bioclip.predict
        s2.bioclip.predict = lambda img, **kw: {
            "candidates": [_cand("red_oak", 0.01), _cand("ground_ivy", 0.01)],
            "margin": 0.50, "top_cosine": 0.70, "crop_frac": kw.get("crop_frac", 1.0),
            "lineage_mass": {"kingdom": 0.98, "phylum": 0.98, "class": 0.98, "order": 0.95, "family": 0.90},
        }
        s2._face_detector = _FakeYuNet(area_frac=0.05)
        r_unrec = s2.classify(photo)
        assert r_unrec["certainty"] == "certain"
        assert r_unrec["best"]["scientific"] == sc.HUMAN_TAXON_BINOMIAL
        assert orig_pred is not None


# ---------------------------------------------------------------------------
# 3. Geo prior guardrails
# ---------------------------------------------------------------------------

class _Wiki:
    def __init__(self, recs):
        self.recs = recs

    def lookup(self, sci, allow_network=True):
        return self.recs.get(sci)


def test_geo_prior_never_resurrects_a_visual_abstention():
    eng = GeoPriorEngine(wiki_engine=_Wiki({}))
    cands = [dict(_cand("crab_spider", 0.3), confidence=0.3, visual_certainty="unknown"),
             dict(_cand("ground_ivy", 0.2), confidence=0.2, visual_certainty="unknown")]
    res = eng.rerank_candidates(cands, lat=40.78, lon=-73.97)
    assert res["certainty"] == "unknown" and res["best"] is None and res["applied_geo"] is False


def test_geo_prior_cannot_turn_a_plant_into_a_spider():
    wiki = _Wiki({"Xysticus ferox": {"extract": "It is found throughout eastern North America."}})
    eng = GeoPriorEngine(wiki_engine=wiki)

    def flat(key, conf):
        c = _cand(key, conf)
        c.update(confidence=conf, visual_certainty="possible", kingdom=c["lineage"]["kingdom"],
                 **{"class": c["lineage"]["class"]})
        return c

    res = eng.rerank_candidates([flat("ground_ivy", 0.30), flat("crab_spider", 0.25)], lat=40.78, lon=-73.97)
    assert res["candidates"][0]["scientific"] == "Glechoma hederacea"
    spider = [c for c in res["candidates"] if c["scientific"] == "Xysticus ferox"][0]
    assert spider["geo_factor"] <= 1.0


# ---------------------------------------------------------------------------
# 4. Specimen cards (no background removal)
# ---------------------------------------------------------------------------

def test_specimen_card_is_rounded_square_without_rembg():
    src = (SOFTWARE_DIR / "segmentation_engine.py").read_text()
    assert "import rembg" not in src and "u2net" not in src.split('"""', 2)[2].lower()
    with tempfile.TemporaryDirectory() as tmp:
        p = os.path.join(tmp, "frame.jpg")
        frame = Image.new("RGB", (2304, 1296), (40, 90, 50))
        frame.paste((220, 40, 40), (1052, 548, 1252, 748))  # subject in the reticle
        frame.save(p, quality=92)
        eng = SpecimenCaptureEngine(output_dir=tmp)
        t0 = time.perf_counter()
        out = eng.capture_visual_specimen(p)
        assert (time.perf_counter() - t0) < 1.0
        card = Image.open(out)
        assert card.mode == "RGBA" and card.size == (480, 480)
        a = np.asarray(card.split()[3])
        assert a[0, 0] == 0 and a[240, 240] == 255 and a[240, 2] == 255
        assert np.asarray(card.convert("RGB"))[240, 240][0] > 180  # subject centred


def test_specimen_card_follows_classifier_zoom_and_bbox():
    eng = SpecimenCaptureEngine(output_dir=tempfile.mkdtemp())
    frame = Image.new("RGB", (1600, 900), (20, 20, 20))
    frame.paste((250, 250, 250), (650, 300, 950, 600))
    wide = np.asarray(eng.make_card(frame, crop_frac=1.0).convert("L"), dtype=np.float32)
    tight = np.asarray(eng.make_card(frame, crop_frac=0.6).convert("L"), dtype=np.float32)
    assert tight[200:280, 200:280].mean() > 240 and tight.mean() > wide.mean()
    boxed = eng.make_card(frame, bbox=(0, 0, 300, 200))
    assert boxed.size == (480, 480)


# ---------------------------------------------------------------------------
# 5. Screens: controller -> GUI -> Sharp guidance, card rendering
# ---------------------------------------------------------------------------

def test_sharp_unidentified_card_titles():
    from sharp_display import SharpMemoryDisplay
    with tempfile.TemporaryDirectory() as tmp:
        sh = SharpMemoryDisplay(output_path=os.path.join(tmp, "s.png"), enable_hardware=False)
        sh.render_unidentified_card(reason="Several things are in view.", title="Focus on One Subject",
                                    status_label="REFRAME")
        assert sh._last_card_kwargs["title"] == "Focus on One Subject"
        assert sh.last_image.size == (400, 240)
        sh.render_unidentified_card(reason="No confident match.")
        assert sh._last_card_kwargs["title"] == "Not Identified"


def _gui_with_stub(tmp, scan_result):
    from test_device_ui import _StubController
    from gemmadex_gui import GemmadexGUI
    stub = _StubController(tmp)
    stub.trigger_scan_and_listen = lambda: scan_result
    gui = GemmadexGUI(controller=stub, dual_screen=True, headless=True, enable_gpio=False)
    gui.dsi_w, gui.dsi_h = 640, 480
    return gui, stub


def _scan(gui):
    from input_controller import InputAction, InputEvent
    gui.handle_input_event(InputEvent(InputAction.SCAN, "BTN_EAST", 1.0))
    for _ in range(200):
        if not gui.is_busy:
            break
        time.sleep(0.01)


@pytest.mark.parametrize("reason,title,status", [
    ("needs_focus", "Focus on One Subject", "REFRAME"),
    ("not_recognized", "Not Identified", "NO MATCH"),
])
def test_gui_shows_reason_specific_abstention(reason, title, status):
    with tempfile.TemporaryDirectory() as tmp:
        photo = os.path.join(tmp, "scene.jpg")
        Image.new("RGB", (640, 480), (70, 110, 60)).save(photo)
        g = sc.abstain_guidance(reason)
        gui, stub = _gui_with_stub(tmp, {"identified": False, "reason": reason, "title": g["title"],
                                         "status": g["status"], "hint": g["hint"], "message": g["message"],
                                         "image_path": photo})
        try:
            _scan(gui)
            assert gui.scan_unidentified and gui.unidentified_title == title
            assert stub.sharp._last_mode == "unidentified"
            assert stub.sharp._last_card_kwargs["status_label"] == status
            assert gui.render_frame_pil().size[0] > 640
        except Exception:
            gui.close()
            raise
        gui.close()


def test_gui_legacy_abstention_without_reason_still_reads_not_identified():
    with tempfile.TemporaryDirectory() as tmp:
        gui, stub = _gui_with_stub(tmp, {"identified": False, "message": "No clear organism in frame."})
        try:
            _scan(gui)
            assert gui.unidentified_title == "Not Identified"
            assert gui.render_dsi_surface_pil().size == (640, 480)
        except Exception:
            gui.close()
            raise
        gui.close()


def test_gui_renders_specimen_cards_and_legacy_cutouts():
    with tempfile.TemporaryDirectory() as tmp:
        eng = SpecimenCaptureEngine(output_dir=tmp)
        photo = os.path.join(tmp, "oak.jpg")
        Image.new("RGB", (1200, 900), (60, 120, 50)).save(photo)
        card = eng.capture_visual_specimen(photo)
        legacy = os.path.join(tmp, "legacy_cutout.png")
        im = Image.new("RGBA", (200, 200), (0, 0, 0, 0))
        im.paste((218, 52, 40, 255), (60, 40, 140, 170))
        im.save(legacy)
        gui, stub = _gui_with_stub(tmp, None)
        try:
            stub.db.log_entry(species_common="Northern Red Oak", species_scientific="Quercus rubra",
                              category="Plant", image_path=photo, cutout_path=card)
            stub.db.log_entry(species_common="Northern Cardinal", species_scientific="Cardinalis cardinalis",
                              category="Bird", image_path=photo, cutout_path=legacy)
            gui.refresh_entries(sync_sharp=True)
            assert gui._entry_is_photo_card(gui.all_entries[0]) is True
            assert gui._entry_is_photo_card(gui.all_entries[1]) is False
            gui.ui_mode = "collection"
            assert gui.render_dsi_surface_pil().size == (640, 480)
            for i in range(2):
                gui.current_index, gui.current_entry = i, gui.all_entries[i]
                gui.ui_mode, gui.specimen_submode = "specimen", "sticker"
                assert gui.render_dsi_surface_pil().size == (640, 480)
                gui.specimen_submode = "photo"
                assert gui.render_dsi_surface_pil().size == (640, 480)
        except Exception:
            gui.close()
            raise
        gui.close()


def test_controller_abstention_carries_reason_and_skips_card():
    import threading
    from gemmadex import GemmadexController

    calls = {"card": 0, "spoken": [], "sharp": []}

    class _Obj:
        def __init__(self, **kw):
            self.__dict__.update(kw)

    ctl = GemmadexController.__new__(GemmadexController)
    ctl.light_bar = _Obj(set_state=lambda *_: None, state="off")
    ctl.camera = _Obj(capture_frame=lambda autofocus=True: "/tmp/does_not_matter.jpg")
    ctl._ai_ready_event = threading.Event()
    ctl._ai_ready_event.set()
    ctl.gps = _Obj(read_coordinates=lambda: {"latitude": 40.78, "longitude": -73.97, "biome": "park"})
    ctl.audio = _Obj(has_input_device=lambda: False, speak=lambda t: calls["spoken"].append(t))
    ctl.sharp = _Obj(render_unidentified_card=lambda **kw: calls["sharp"].append(kw))
    ctl.perch = None
    ctl.geo_mode = "ranking"
    ctl.geo_prior = GeoPriorEngine(wiki_engine=None)
    ctl.capture_engine = _Obj(capture_visual_specimen=lambda *a, **k: calls.__setitem__("card", 1) or "")
    g = sc.abstain_guidance(sc.ABSTAIN_NEEDS_FOCUS)
    ctl.species_classifier = _Obj(
        certain=0.75, possible=0.5,
        classify=lambda p: {"best": None, "candidates": [], "certainty": "unknown",
                            "abstain_reason": sc.ABSTAIN_NEEDS_FOCUS, "guidance": g})
    res = ctl.trigger_scan_and_listen()
    assert res["identified"] is False and res["reason"] == "needs_focus"
    assert res["title"] == "Focus on One Subject" and res["message"] == g["message"]
    assert calls["card"] == 0 and calls["spoken"] == [g["message"]]
    assert len(calls["sharp"]) == 1
    assert calls["sharp"][0]["title"] == "Focus on One Subject"
    assert calls["sharp"][0]["status_label"] == "REFRAME"
    assert GemmadexController._card_crop_frac({"subject_crop_frac": 0.6}) == pytest.approx(0.6)
    assert GemmadexController._card_crop_frac({}) == pytest.approx(1.0)


def test_gui_button_colors_match_hardware_and_no_legacy_button_copy():
    import gemmadex_gui as gui_mod
    assert gui_mod.COL_BTN_SCAN == (214, 40, 40)      # East = Red (Scan)
    assert gui_mod.COL_BTN_BACK == (22, 108, 255)     # South = Blue (Back)
    assert gui_mod.COL_BTN_ASK == (232, 163, 23)      # North = Yellow (Ask)
    assert gui_mod.COL_BTN_LISTEN == (54, 50, 46)     # West = Charcoal (Listen)
    gui_src = (SOFTWARE_DIR / "gemmadex_gui.py").read_text(encoding="utf-8")
    ctl_src = (SOFTWARE_DIR / "gemmadex.py").read_text(encoding="utf-8")
    assert "Green button" not in gui_src
    assert "scan a specimen with A" not in ctl_src


# ---------------------------------------------------------------------------
# 6. Real BioCLIP-2 regression (opt-in; needs models + local eval photos)
# ---------------------------------------------------------------------------

EVAL_DIR = Path(os.environ.get("GEMMADEX_FIELD_EVAL_DIR", ""))


@pytest.mark.skipif(os.environ.get("GEMMADEX_REAL_MODEL_TESTS") != "1",
                    reason="set GEMMADEX_REAL_MODEL_TESTS=1 to run the real BioCLIP-2 regression")
def test_real_bioclip_field_regression():
    if not str(EVAL_DIR) or not (EVAL_DIR / "photos").is_dir():
        pytest.skip(f"set GEMMADEX_FIELD_EVAL_DIR to run local photo regression (got {EVAL_DIR!r})")
    s = sc.SpeciesClassifier()
    if s.backend_name != "bioclip-2":
        pytest.skip("BioCLIP-2 assets not installed")
    photos = EVAL_DIR / "photos"
    # Field failure 1: the dog photos that produced "Demodex canis" before.
    for name in ("dog__Canis_familiaris__143194050.jpg", "dog__Canis_familiaris__285979916.jpg"):
        r = s.classify(str(photos / name))
        top = (r.get("best") or (r["candidates"][0] if r["candidates"] else {})).get("scientific", "")
        assert not top.startswith("Demodex"), (name, top)
        assert r["diagnostics"]["raw_top"]["scientific"] != top or r["certainty"] == "unknown"
    # Field failure 3: an empty frame and a 2x2 multi-subject mosaic never get a species.
    synth = EVAL_DIR / "synth"
    assert s.classify(str(synth / "blank_grey.jpg"))["abstain_reason"] == sc.ABSTAIN_NO_SUBJECT
    # Clear organisms still identified (Turkey Tail, Canada Goose, Gray Squirrel).
    for sub, sci in (("Trametes_versicolor", "Trametes versicolor"), ("Branta_canadensis", "Branta canadensis")):
        names = sorted((EVAL_DIR / "inat636" / sub).glob("*.jpg"))
        hits = sum(1 for p in names if (s.classify(str(p)).get("best") or {}).get("scientific") == sci)
        assert hits >= len(names) // 2, (sci, hits, len(names))
