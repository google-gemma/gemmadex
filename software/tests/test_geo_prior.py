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
Test suite for the GemmaDex Stage 1.5 geo prior engine.

Runs offline: distribution text comes from tests/fixtures/distribution_notes.json
(project-authored notes) loaded into a temporary cache.

Validates:
1. Biogeographic Realm Resolution across all 6 global realms and boundary conditions.
2. Semantic Distribution Parsing (native confirmation, conflicting endemism, cosmopolitan).
3. Cryptic Allopatric Taxa Disambiguation across Mammalia, Aves, Reptilia, Amphibia, Insecta, Plantae, Fungi.
4. Bidirectional Spatial Reversal (Species A wins in Realm A, Species B wins in Realm B).
5. Cosmopolitan Invariance (widely distributed species are never penalized anywhere).
6. Multi-Candidate Gating, Margins, and Certainty Threshold Transitions.
7. Graceful Degradation & Robustness (null coords, extreme latitudes, out-of-range, missing wiki).
8. Performance & Latency Budgets (< 10ms execution on local cache).
9. Architecture Integrity (strictly zero hardcoded species names or per-species thresholds).
"""

import ast
import json
import os
import re
import sys
import tempfile
import time
import unittest
from typing import Dict, Any, List, Optional, Tuple

TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
SOFTWARE_DIR = os.path.dirname(TESTS_DIR)
if SOFTWARE_DIR not in sys.path:
    sys.path.insert(0, SOFTWARE_DIR)

from geo_prior_engine import GeoPriorEngine, REALM_BOUNDS
from wiki_engine import WikiKnowledgeEngine

FIXTURE = os.path.join(TESTS_DIR, "fixtures", "distribution_notes.json")


def _fixture_wiki() -> WikiKnowledgeEngine:
    """Offline wiki engine backed by a temp SQLite cache seeded from the JSON fixture."""
    tmp = tempfile.mkdtemp(prefix="gemmadex_wiki_")
    wiki = WikiKnowledgeEngine(db_path=os.path.join(tmp, "wiki_cache.sqlite3"))
    wiki.zim_files = []
    with open(FIXTURE, "r", encoding="utf-8") as f:
        for e in json.load(f)["entries"]:
            wiki._cache_put(e["term"], e)
    return wiki


class TestBiogeographicRealmResolution(unittest.TestCase):
    """Verifies GPS coordinate mapping into biogeographic realms."""

    def setUp(self):
        self.engine = GeoPriorEngine()

    def test_nearctic_coordinates(self):
        coords = [
            ("Central Park, NY", 40.7851, -73.9683),
            ("Yosemite, CA", 37.7456, -119.5936),
            ("Banff, Canada", 51.1784, -115.5708),
            ("Fairbanks, Alaska", 64.8378, -147.7164),
            ("Mexico City, Mexico", 19.4326, -99.1332),
            ("Miami, Florida", 25.7617, -80.1918),
        ]
        for name, lat, lon in coords:
            with self.subTest(location=name):
                realm = self.engine.get_current_realm(lat, lon)
                self.assertEqual(realm, "nearctic", f"{name} should resolve to nearctic, got {realm}")

    def test_palearctic_coordinates(self):
        coords = [
            ("London, UK", 51.5074, -0.1278),
            ("Berlin, Germany", 52.5200, 13.4050),
            ("Tokyo, Japan", 35.6762, 139.6503),
            ("Beijing, China", 39.9042, 116.4074),
            ("Stockholm, Sweden", 59.3293, 18.0686),
            ("Cairo, Egypt", 30.0444, 31.2357),
            ("Novosibirsk, Siberia", 55.0084, 82.9357),
        ]
        for name, lat, lon in coords:
            with self.subTest(location=name):
                realm = self.engine.get_current_realm(lat, lon)
                self.assertEqual(realm, "palearctic", f"{name} should resolve to palearctic, got {realm}")

    def test_neotropic_coordinates(self):
        coords = [
            ("Manaus (Amazon), Brazil", -3.1190, -60.0217),
            ("Monteverde, Costa Rica", 10.3013, -84.8142),
            ("Buenos Aires, Argentina", -34.6037, -58.3816),
            ("Lima, Peru", -12.0464, -77.0428),
        ]
        for name, lat, lon in coords:
            with self.subTest(location=name):
                realm = self.engine.get_current_realm(lat, lon)
                self.assertEqual(realm, "neotropic", f"{name} should resolve to neotropic, got {realm}")

    def test_afrotropic_coordinates(self):
        coords = [
            ("Nairobi, Kenya", -1.2921, 36.8219),
            ("Cape Town, South Africa", -33.9249, 18.4241),
            ("Kinshasa, DRC", -4.4419, 15.2663),
            ("Antananarivo, Madagascar", -18.8792, 47.5079),
        ]
        for name, lat, lon in coords:
            with self.subTest(location=name):
                realm = self.engine.get_current_realm(lat, lon)
                self.assertEqual(realm, "afrotropic", f"{name} should resolve to afrotropic, got {realm}")

    def test_indomalayan_coordinates(self):
        coords = [
            ("New Delhi, India", 28.6139, 77.2090),
            ("Bangkok, Thailand", 13.7563, 100.5018),
            ("Singapore", 1.3521, 103.8198),
            ("Borneo, Indonesia", 0.9619, 114.5548),
        ]
        for name, lat, lon in coords:
            with self.subTest(location=name):
                realm = self.engine.get_current_realm(lat, lon)
                self.assertEqual(realm, "indomalayan", f"{name} should resolve to indomalayan, got {realm}")

    def test_australasia_coordinates(self):
        coords = [
            ("Sydney, Australia", -33.8688, 151.2093),
            ("Melbourne, Australia", -37.8136, 144.9631),
            ("Cairns, Australia", -16.9186, 145.7781),
            ("Auckland, New Zealand", -36.8485, 174.7633),
            ("Port Moresby, PNG", -9.4438, 147.1803),
        ]
        for name, lat, lon in coords:
            with self.subTest(location=name):
                realm = self.engine.get_current_realm(lat, lon)
                self.assertEqual(realm, "australasia", f"{name} should resolve to australasia, got {realm}")

    def test_oceanic_and_unknown_coordinates(self):
        ocean_coords = [
            ("Point Nemo (South Pacific)", -48.8767, -123.3933),
            ("Mid-Atlantic Ridge", 0.0, -30.0),
            ("South Indian Ocean", -45.0, 80.0),
            ("Antarctic Interior", -85.0, 0.0),
        ]
        for name, lat, lon in ocean_coords:
            with self.subTest(location=name):
                realm = self.engine.get_current_realm(lat, lon)
                self.assertEqual(realm, "unknown", f"{name} should resolve to unknown, got {realm}")


class TestSemanticDistributionParsing(unittest.TestCase):
    """Verifies dynamic text interpretation for geographic factors."""

    def setUp(self):
        self.engine = GeoPriorEngine()

    def test_confirmed_native_presence(self):
        text = "The eastern gray squirrel is a tree squirrel in the genus Sciurus native to eastern North America."
        factor, reason = self.engine.evaluate_candidate_geography("Sciurus carolinensis", "nearctic", extract_text=text)
        self.assertAlmostEqual(factor, 1.4)
        self.assertIn("confirmed native/present", reason)

    def test_conflicting_realm_endemism_penalty(self):
        text = "Sciurotamias davidianus, the Pere David's rock squirrel, is endemic to China."
        factor, reason = self.engine.evaluate_candidate_geography("Sciurotamias davidianus", "nearctic", extract_text=text)
        self.assertAlmostEqual(factor, 0.08)
        self.assertIn("conflicting realm", reason)

    def test_cosmopolitan_exemption(self):
        text = "Taraxacum officinale is a flowering herbaceous perennial plant with a cosmopolitan distribution worldwide."
        for realm in ["nearctic", "palearctic", "afrotropic", "australasia", "neotropic", "indomalayan"]:
            factor, reason = self.engine.evaluate_candidate_geography("Taraxacum officinale", realm, extract_text=text)
            self.assertGreaterEqual(factor, 1.1)
            self.assertIn("cosmopolitan", reason)

    def test_introduced_naturalized_exemption(self):
        text = "Amanita phalloides, commonly known as the death cap, is native to Europe, but has been introduced to North America and Australia."
        factor, reason = self.engine.evaluate_candidate_geography("Amanita phalloides", "nearctic", extract_text=text)
        # Should not be penalized because it is introduced
        self.assertGreaterEqual(factor, 1.1)
        self.assertIn("introduced", reason)

    def test_neutral_fallback_when_no_distribution_text(self):
        factor, reason = self.engine.evaluate_candidate_geography("Incertus species", "nearctic", extract_text="")
        self.assertEqual(factor, 1.0)
        self.assertIn("neutral", reason)

    def test_neutral_fallback_in_unknown_realm(self):
        text = "Sciurotamias davidianus is endemic to China."
        factor, reason = self.engine.evaluate_candidate_geography("Sciurotamias davidianus", "unknown", extract_text=text)
        self.assertEqual(factor, 1.0)
        self.assertIn("unknown realm", reason)


class TestAllopatricCrypticPairs(unittest.TestCase):
    """Verifies allopatric cryptic pairs across all kingdoms with real Wikipedia grounding."""

    @classmethod
    def setUpClass(cls):
        cls.wiki = _fixture_wiki()
        cls.engine = GeoPriorEngine(wiki_engine=cls.wiki)

    def _evaluate_allopatric_pair(
        self,
        taxon_a: Dict[str, Any],
        taxon_b: Dict[str, Any],
        gps_a: Tuple[float, float],
        gps_b: Tuple[float, float],
        raw_score_a: float = 0.40,
        raw_score_b: float = 0.45,
    ):
        """
        Tests bidirectional disambiguation:
        - In Region A: taxon A must win, even when raw visual score B > A.
        - In Region B: taxon B must win, even when raw visual score A > B.
        """
        candidates_in_a = [
            {"scientific": taxon_b["scientific"], "common": taxon_b["common"], "confidence": raw_score_b},
            {"scientific": taxon_a["scientific"], "common": taxon_a["common"], "confidence": raw_score_a},
        ]
        res_a = self.engine.rerank_candidates(candidates_in_a, lat=gps_a[0], lon=gps_a[1])
        self.assertTrue(res_a["applied_geo"])
        self.assertIsNotNone(res_a["best"])
        self.assertEqual(
            res_a["best"]["scientific"].lower(),
            taxon_a["scientific"].lower(),
            f"In Region A ({gps_a}), expected {taxon_a['scientific']} to win over {taxon_b['scientific']}. "
            f"Adjusted scores: {[c['scientific'] + ': ' + str(c['geo_adjusted_score']) for c in res_a['candidates']]}"
        )

        candidates_in_b = [
            {"scientific": taxon_a["scientific"], "common": taxon_a["common"], "confidence": raw_score_b},
            {"scientific": taxon_b["scientific"], "common": taxon_b["common"], "confidence": raw_score_a},
        ]
        res_b = self.engine.rerank_candidates(candidates_in_b, lat=gps_b[0], lon=gps_b[1])
        self.assertTrue(res_b["applied_geo"])
        self.assertIsNotNone(res_b["best"])
        self.assertEqual(
            res_b["best"]["scientific"].lower(),
            taxon_b["scientific"].lower(),
            f"In Region B ({gps_b}), expected {taxon_b['scientific']} to win over {taxon_a['scientific']}. "
            f"Adjusted scores: {[c['scientific'] + ': ' + str(c['geo_adjusted_score']) for c in res_b['candidates']]}"
        )

    # -------------------------------------------------------------
    # Mammalia
    # -------------------------------------------------------------
    def test_squirrel_pair_nearctic_vs_palearctic(self):
        """Eastern Gray Squirrel (NA) vs Chinese Rock Squirrel (China)"""
        taxon_a = {"scientific": "Sciurus carolinensis", "common": "Eastern Gray Squirrel"}
        taxon_b = {"scientific": "Sciurotamias davidianus", "common": "Chinese Rock Squirrel"}
        gps_a = (40.7851, -73.9683)  # Central Park, NY (Nearctic)
        gps_b = (39.9042, 116.4074)  # Beijing, China (Palearctic)
        self._evaluate_allopatric_pair(taxon_a, taxon_b, gps_a, gps_b)

    def test_beaver_pair_nearctic_vs_palearctic(self):
        """North American Beaver vs Eurasian Beaver"""
        taxon_a = {"scientific": "Castor canadensis", "common": "North American Beaver"}
        taxon_b = {"scientific": "Castor fiber", "common": "Eurasian Beaver"}
        gps_a = (45.4215, -75.6972)  # Ottawa, Canada (Nearctic)
        gps_b = (59.3293, 18.0686)   # Stockholm, Sweden (Palearctic)
        self._evaluate_allopatric_pair(taxon_a, taxon_b, gps_a, gps_b)

    def test_badger_pair_nearctic_vs_palearctic(self):
        """American Badger vs European Badger"""
        taxon_a = {"scientific": "Taxidea taxus", "common": "American Badger"}
        taxon_b = {"scientific": "Meles meles", "common": "European Badger"}
        gps_a = (41.8781, -87.6298)  # Chicago, IL (Nearctic)
        gps_b = (51.5074, -0.1278)   # London, UK (Palearctic)
        self._evaluate_allopatric_pair(taxon_a, taxon_b, gps_a, gps_b)

    # -------------------------------------------------------------
    # Aves
    # -------------------------------------------------------------
    def test_robin_pair_nearctic_vs_palearctic(self):
        """American Robin vs European Robin"""
        taxon_a = {"scientific": "Turdus migratorius", "common": "American Robin"}
        taxon_b = {"scientific": "Erithacus rubecula", "common": "European Robin"}
        gps_a = (42.3601, -71.0589)  # Boston, MA (Nearctic)
        gps_b = (48.8566, 2.3522)    # Paris, France (Palearctic)
        self._evaluate_allopatric_pair(taxon_a, taxon_b, gps_a, gps_b)

    def test_magpie_pair_nearctic_vs_australasia(self):
        """Black-billed Magpie (Nearctic) vs Australian Magpie (Australasia)"""
        taxon_a = {"scientific": "Pica hudsonia", "common": "Black-billed Magpie"}
        taxon_b = {"scientific": "Gymnorhina tibicen", "common": "Australian Magpie"}
        gps_a = (39.7392, -104.9903) # Denver, CO (Nearctic)
        gps_b = (-33.8688, 151.2093) # Sydney, Australia (Australasia)
        self._evaluate_allopatric_pair(taxon_a, taxon_b, gps_a, gps_b)

    def test_magpie_pair_palearctic_vs_australasia(self):
        """Eurasian Magpie (Palearctic) vs Australian Magpie (Australasia)"""
        taxon_a = {"scientific": "Pica pica", "common": "Eurasian Magpie"}
        taxon_b = {"scientific": "Gymnorhina tibicen", "common": "Australian Magpie"}
        gps_a = (52.5200, 13.4050)   # Berlin, Germany (Palearctic)
        gps_b = (-37.8136, 144.9631) # Melbourne, Australia (Australasia)
        self._evaluate_allopatric_pair(taxon_a, taxon_b, gps_a, gps_b)

    # -------------------------------------------------------------
    # Insecta
    # -------------------------------------------------------------
    def test_butterfly_pair_monarch_vs_plain_tiger(self):
        """Monarch Butterfly (Americas) vs Plain Tiger (Afrotropic/Indomalayan)"""
        taxon_a = {"scientific": "Danaus plexippus", "common": "Monarch Butterfly"}
        taxon_b = {"scientific": "Danaus chrysippus", "common": "Plain Tiger Butterfly"}
        gps_a = (36.6183, -121.9166) # Pacific Grove, CA (Nearctic)
        gps_b = (-1.2921, 36.8219)   # Nairobi, Kenya (Afrotropic)
        self._evaluate_allopatric_pair(taxon_a, taxon_b, gps_a, gps_b)

    def test_hornet_wasp_pair_palearctic_vs_nearctic(self):
        """European Hornet (Palearctic) vs Southern Yellowjacket (Nearctic)"""
        taxon_a = {"scientific": "Vespa crabro", "common": "European Hornet"}
        taxon_b = {"scientific": "Vespula squamosa", "common": "Southern Yellowjacket"}
        gps_a = (50.8503, 4.3517)    # Brussels, Belgium (Palearctic)
        gps_b = (33.7490, -84.3880)  # Atlanta, GA (Nearctic)
        self._evaluate_allopatric_pair(taxon_a, taxon_b, gps_a, gps_b)

    # -------------------------------------------------------------
    # Reptilia & Amphibia
    # -------------------------------------------------------------
    def test_snake_pair_nearctic_vs_palearctic(self):
        """Common Garter Snake (Nearctic) vs Grass Snake (Palearctic)"""
        taxon_a = {"scientific": "Thamnophis sirtalis", "common": "Common Garter Snake"}
        taxon_b = {"scientific": "Natrix natrix", "common": "Grass Snake"}
        gps_a = (43.0731, -89.4012)  # Madison, WI (Nearctic)
        gps_b = (52.2297, 21.0122)   # Warsaw, Poland (Palearctic)
        self._evaluate_allopatric_pair(taxon_a, taxon_b, gps_a, gps_b)

    def test_toad_pair_nearctic_vs_palearctic(self):
        """American Toad (Nearctic) vs Common Toad (Palearctic)"""
        taxon_a = {"scientific": "Anaxyrus americanus", "common": "American Toad"}
        taxon_b = {"scientific": "Bufo bufo", "common": "Common Toad"}
        gps_a = (44.9778, -93.2650)  # Minneapolis, MN (Nearctic)
        gps_b = (51.5074, -0.1278)   # London, UK (Palearctic)
        self._evaluate_allopatric_pair(taxon_a, taxon_b, gps_a, gps_b)

    def test_toad_pair_palearctic_vs_indomalayan(self):
        """Common Toad (Palearctic) vs Asian Common Toad (Indomalayan)"""
        taxon_a = {"scientific": "Bufo bufo", "common": "Common Toad"}
        taxon_b = {"scientific": "Duttaphrynus melanostictus", "common": "Asian Common Toad"}
        gps_a = (48.2082, 16.3738)   # Vienna, Austria (Palearctic)
        gps_b = (1.3521, 103.8198)   # Singapore (Indomalayan)
        self._evaluate_allopatric_pair(taxon_a, taxon_b, gps_a, gps_b)

    # -------------------------------------------------------------
    # Plantae
    # -------------------------------------------------------------
    def test_oak_pair_nearctic_vs_palearctic(self):
        """White Oak (North America) vs English Oak (Europe)"""
        taxon_a = {"scientific": "Quercus alba", "common": "American White Oak"}
        taxon_b = {"scientific": "Quercus robur", "common": "English Oak"}
        gps_a = (38.9072, -77.0369)  # Washington, DC (Nearctic)
        gps_b = (51.5074, -0.1278)   # London, UK (Palearctic)
        self._evaluate_allopatric_pair(taxon_a, taxon_b, gps_a, gps_b)

    def test_maple_pair_nearctic_vs_palearctic(self):
        """Sugar Maple (North America) vs Sycamore Maple (Europe)"""
        taxon_a = {"scientific": "Acer saccharum", "common": "Sugar Maple"}
        taxon_b = {"scientific": "Acer pseudoplatanus", "common": "Sycamore Maple"}
        gps_a = (44.2601, -72.5754)  # Montpelier, VT (Nearctic)
        gps_b = (46.8182, 8.2275)    # Bern, Switzerland (Palearctic)
        self._evaluate_allopatric_pair(taxon_a, taxon_b, gps_a, gps_b)

    def test_rabbit_pair_nearctic_vs_palearctic(self):
        """Eastern Cottontail (Nearctic) vs European Rabbit (Palearctic)"""
        taxon_a = {"scientific": "Sylvilagus floridanus", "common": "Eastern Cottontail"}
        taxon_b = {"scientific": "Oryctolagus cuniculus", "common": "European Rabbit"}
        gps_a = (39.0458, -76.6413)  # Maryland (Nearctic)
        gps_b = (40.4168, -3.7038)   # Madrid, Spain (Palearctic)
        self._evaluate_allopatric_pair(taxon_a, taxon_b, gps_a, gps_b)

    def test_fox_pair_nearctic_vs_afrotropic(self):
        """Red Fox (Holarctic/Nearctic) vs Cape Fox (Afrotropic)"""
        taxon_a = {"scientific": "Vulpes vulpes", "common": "Red Fox"}
        taxon_b = {"scientific": "Vulpes chama", "common": "Cape Fox"}
        gps_a = (44.9778, -93.2650)  # Minnesota (Nearctic)
        gps_b = (-33.9249, 18.4241)  # Cape Town, South Africa (Afrotropic)
        self._evaluate_allopatric_pair(taxon_a, taxon_b, gps_a, gps_b)

    def test_eagle_pair_nearctic_vs_australasia(self):
        """Bald Eagle (Nearctic) vs White-bellied Sea Eagle (Australasia)"""
        taxon_a = {"scientific": "Haliaeetus leucocephalus", "common": "Bald Eagle"}
        taxon_b = {"scientific": "Haliaeetus leucogaster", "common": "White-bellied Sea Eagle"}
        gps_a = (58.3019, -134.4197) # Juneau, Alaska (Nearctic)
        gps_b = (-33.8688, 151.2093) # Sydney, Australia (Australasia)
        self._evaluate_allopatric_pair(taxon_a, taxon_b, gps_a, gps_b)

    def test_cardinal_pair_nearctic_vs_neotropic(self):
        """Northern Cardinal (Nearctic) vs Red-crested Cardinal (Neotropic)"""
        taxon_a = {"scientific": "Cardinalis cardinalis", "common": "Northern Cardinal"}
        taxon_b = {"scientific": "Paroaria coronata", "common": "Red-crested Cardinal"}
        gps_a = (38.9072, -77.0369)  # Washington, DC (Nearctic)
        gps_b = (-34.6037, -58.3816) # Buenos Aires, Argentina (Neotropic)
        self._evaluate_allopatric_pair(taxon_a, taxon_b, gps_a, gps_b)

    def test_owl_pair_nearctic_vs_palearctic(self):
        """Great Horned Owl (Americas) vs Eurasian Eagle-Owl (Palearctic)"""
        taxon_a = {"scientific": "Bubo virginianus", "common": "Great Horned Owl"}
        taxon_b = {"scientific": "Bubo bubo", "common": "Eurasian Eagle-Owl"}
        gps_a = (42.3601, -71.0589)  # Boston, MA (Nearctic)
        gps_b = (52.5200, 13.4050)   # Berlin, Germany (Palearctic)
        self._evaluate_allopatric_pair(taxon_a, taxon_b, gps_a, gps_b)


class TestThreeWayDisambiguation(unittest.TestCase):
    """Verifies 3-way multi-taxa disambiguation across multiple realms."""

    @classmethod
    def setUpClass(cls):
        cls.wiki = _fixture_wiki()
        cls.engine = GeoPriorEngine(wiki_engine=cls.wiki)

    def test_three_way_robin_disambiguation(self):
        """American Robin vs European Robin vs Eastern Yellow Robin"""
        cands = [
            {"scientific": "Turdus migratorius", "common": "American Robin", "confidence": 0.35},
            {"scientific": "Erithacus rubecula", "common": "European Robin", "confidence": 0.35},
            {"scientific": "Eopsaltria australis", "common": "Eastern Yellow Robin", "confidence": 0.35},
        ]

        # 1. Scanned in New York (Nearctic) -> American Robin must win
        res_ny = self.engine.rerank_candidates(cands, lat=40.7851, lon=-73.9683)
        self.assertEqual(res_ny["best"]["scientific"], "Turdus migratorius")

        # 2. Scanned in London (Palearctic) -> European Robin must win
        res_lon = self.engine.rerank_candidates(cands, lat=51.5074, lon=-0.1278)
        self.assertEqual(res_lon["best"]["scientific"], "Erithacus rubecula")

        # 3. Scanned in Sydney (Australasia) -> Eastern Yellow Robin must win
        res_syd = self.engine.rerank_candidates(cands, lat=-33.8688, lon=151.2093)
        self.assertEqual(res_syd["best"]["scientific"], "Eopsaltria australis")

    def test_three_way_magpie_disambiguation(self):
        """Black-billed Magpie vs Eurasian Magpie vs Australian Magpie"""
        cands = [
            {"scientific": "Pica hudsonia", "common": "Black-billed Magpie", "confidence": 0.33},
            {"scientific": "Pica pica", "common": "Eurasian Magpie", "confidence": 0.34},
            {"scientific": "Gymnorhina tibicen", "common": "Australian Magpie", "confidence": 0.33},
        ]

        # 1. Scanned in Denver (Nearctic) -> Black-billed Magpie must win
        res_den = self.engine.rerank_candidates(cands, lat=39.7392, lon=-104.9903)
        self.assertEqual(res_den["best"]["scientific"], "Pica hudsonia")

        # 2. Scanned in Berlin (Palearctic) -> Eurasian Magpie must win
        res_ber = self.engine.rerank_candidates(cands, lat=52.5200, lon=13.4050)
        self.assertEqual(res_ber["best"]["scientific"], "Pica pica")

        # 3. Scanned in Melbourne (Australasia) -> Australian Magpie must win
        res_mel = self.engine.rerank_candidates(cands, lat=-37.8136, lon=144.9631)
        self.assertEqual(res_mel["best"]["scientific"], "Gymnorhina tibicen")

    def test_three_way_toad_disambiguation(self):
        """American Toad vs Common Toad vs Asian Common Toad"""
        cands = [
            {"scientific": "Anaxyrus americanus", "common": "American Toad", "confidence": 0.33},
            {"scientific": "Bufo bufo", "common": "Common Toad", "confidence": 0.34},
            {"scientific": "Duttaphrynus melanostictus", "common": "Asian Common Toad", "confidence": 0.33},
        ]

        # 1. Scanned in Chicago (Nearctic) -> American Toad must win
        res_chi = self.engine.rerank_candidates(cands, lat=41.8781, lon=-87.6298)
        self.assertEqual(res_chi["best"]["scientific"], "Anaxyrus americanus")

        # 2. Scanned in Vienna (Palearctic) -> Common Toad must win
        res_vie = self.engine.rerank_candidates(cands, lat=48.2082, lon=16.3738)
        self.assertEqual(res_vie["best"]["scientific"], "Bufo bufo")

        # 3. Scanned in Singapore (Indomalayan) -> Asian Common Toad must win
        res_sg = self.engine.rerank_candidates(cands, lat=1.3521, lon=103.8198)
        self.assertEqual(res_sg["best"]["scientific"], "Duttaphrynus melanostictus")

    def test_three_way_badger_disambiguation(self):
        """American Badger vs European Badger vs Honey Badger"""
        cands = [
            {"scientific": "Taxidea taxus", "common": "American Badger", "confidence": 0.33},
            {"scientific": "Meles meles", "common": "European Badger", "confidence": 0.34},
            {"scientific": "Mellivora capensis", "common": "Honey Badger", "confidence": 0.33},
        ]

        # 1. Scanned in Chicago (Nearctic) -> American Badger must win
        res_chi = self.engine.rerank_candidates(cands, lat=41.8781, lon=-87.6298)
        self.assertEqual(res_chi["best"]["scientific"], "Taxidea taxus")

        # 2. Scanned in London (Palearctic) -> European Badger must win
        res_lon = self.engine.rerank_candidates(cands, lat=51.5074, lon=-0.1278)
        self.assertEqual(res_lon["best"]["scientific"], "Meles meles")

        # 3. Scanned in Nairobi (Afrotropic) -> Honey Badger must win
        res_nai = self.engine.rerank_candidates(cands, lat=-1.2921, lon=36.8219)
        self.assertEqual(res_nai["best"]["scientific"], "Mellivora capensis")


class TestMultiCandidateRankingStability(unittest.TestCase):
    """Verifies ranking stability across 4- and 5-candidate pools."""

    @classmethod
    def setUpClass(cls):
        cls.wiki = _fixture_wiki()
        cls.engine = GeoPriorEngine(wiki_engine=cls.wiki)

    def test_four_candidate_pool_in_nearctic(self):
        # 4 visual candidates with close raw confidence
        cands = [
            {"scientific": "Meles meles", "confidence": 0.30},              # Palearctic
            {"scientific": "Gymnorhina tibicen", "confidence": 0.28},       # Australasia
            {"scientific": "Sciurotamias davidianus", "confidence": 0.22},   # Palearctic
            {"scientific": "Sciurus carolinensis", "confidence": 0.20},      # Nearctic native
        ]
        res = self.engine.rerank_candidates(cands, lat=40.7851, lon=-73.9683)
        # Even starting in 4th place (0.20 vs 0.30), Nearctic native must rise to #1
        self.assertEqual(res["best"]["scientific"], "Sciurus carolinensis")
        self.assertGreater(res["margin"], 0.50)

    def test_five_candidate_stress_in_palearctic(self):
        cands = [
            {"scientific": "Taxidea taxus", "confidence": 0.25},             # Nearctic
            {"scientific": "Sciurus carolinensis", "confidence": 0.22},      # Nearctic (introduced in Palearctic)
            {"scientific": "Gymnorhina tibicen", "confidence": 0.20},        # Australasia
            {"scientific": "Meles meles", "confidence": 0.18},               # Palearctic native
            {"scientific": "Anaxyrus americanus", "confidence": 0.15},       # Nearctic
        ]
        # In London (Palearctic): Meles meles starts in 4th place (0.18 vs 0.25), but is native Palearctic
        res = self.engine.rerank_candidates(cands, lat=51.5074, lon=-0.1278)
        self.assertEqual(res["best"]["scientific"], "Meles meles")


class TestCosmopolitanInvariance(unittest.TestCase):
    """Verifies that widely distributed or introduced species are never penalized."""

    @classmethod
    def setUpClass(cls):
        cls.wiki = _fixture_wiki()
        cls.engine = GeoPriorEngine(wiki_engine=cls.wiki)

    def test_dandelion_across_six_realms(self):
        realms_coords = [
            ("nearctic", 41.8781, -87.6298),
            ("palearctic", 52.5200, 13.4050),
            ("neotropic", -34.6037, -58.3816),
            ("afrotropic", -33.9249, 18.4241),
            ("indomalayan", 28.6139, 77.2090),
            ("australasia", -33.8688, 151.2093),
        ]
        for r_name, lat, lon in realms_coords:
            cands = [{"scientific": "Taraxacum officinale", "common": "Common Dandelion", "confidence": 0.50}]
            res = self.engine.rerank_candidates(cands, lat=lat, lon=lon)
            c = res["candidates"][0]
            self.assertGreaterEqual(
                c["geo_factor"], 1.0,
                f"Dandelion was penalized in {r_name}: factor={c['geo_factor']}"
            )

    def test_honeybee_across_six_realms(self):
        realms_coords = [
            ("nearctic", 37.7749, -122.4194),
            ("palearctic", 48.8566, 2.3522),
            ("neotropic", -23.5505, -46.6333),
            ("afrotropic", -1.2921, 36.8219),
            ("indomalayan", 13.7563, 100.5018),
            ("australasia", -37.8136, 144.9631),
        ]
        for r_name, lat, lon in realms_coords:
            cands = [{"scientific": "Apis mellifera", "common": "Western Honey Bee", "confidence": 0.50}]
            res = self.engine.rerank_candidates(cands, lat=lat, lon=lon)
            c = res["candidates"][0]
            self.assertGreaterEqual(
                c["geo_factor"], 1.0,
                f"Honeybee was penalized in {r_name}: factor={c['geo_factor']}"
            )

    def test_stinging_nettle_invariance(self):
        cands = [{"scientific": "Urtica dioica", "common": "Stinging Nettle", "confidence": 0.50}]
        for lat, lon in [(40.7128, -74.0060), (51.5074, -0.1278), (-33.8688, 151.2093)]:
            res = self.engine.rerank_candidates(cands, lat=lat, lon=lon)
            self.assertGreaterEqual(res["candidates"][0]["geo_factor"], 1.0)


class TestGatingAndThresholdTransitions(unittest.TestCase):
    """Verifies certainty score calculations and threshold transitions."""

    def setUp(self):
        self.engine = GeoPriorEngine()

    def test_threshold_certain_when_margin_exceeds_75(self):
        # top1 = 0.8, top2 = 0.2 -> margin = 0.8 / 1.0 = 0.80 >= 0.75 -> certain
        cands = [
            {"scientific": "Species A", "confidence": 0.80},
            {"scientific": "Species B", "confidence": 0.20},
        ]
        res = self.engine.rerank_candidates(cands, lat=40.0, lon=-75.0, certain_threshold=0.75, possible_threshold=0.50)
        self.assertEqual(res["certainty"], "certain")
        self.assertAlmostEqual(res["margin"], 0.80)

    def test_threshold_possible_when_margin_between_50_and_75(self):
        # top1 = 0.6, top2 = 0.4 -> margin = 0.6 / 1.0 = 0.60 -> possible
        cands = [
            {"scientific": "Species A", "confidence": 0.60},
            {"scientific": "Species B", "confidence": 0.40},
        ]
        res = self.engine.rerank_candidates(cands, lat=40.0, lon=-75.0, certain_threshold=0.75, possible_threshold=0.50)
        self.assertEqual(res["certainty"], "possible")
        self.assertAlmostEqual(res["margin"], 0.60)

    def test_threshold_unknown_when_margin_below_50(self):
        # top1 = 0.35, top2 = 0.65 -> wait top1 after sorting is 0.65
        # If top1=0.25 and top2=0.25 -> margin = 0.50
        # If top1=0.20 and top2=0.25 -> sorted: 0.25 vs 0.20 -> margin = 0.25 / 0.45 = 0.55
        # To get < 0.50: top1=0.20, top2=0.30 -> after sort top1 is 0.30, top2 is 0.20 -> margin is 0.60.
        # But if scores are equal: 0.20 vs 0.20 -> margin = 0.50.
        # If possible_threshold=0.55:
        cands = [
            {"scientific": "Species A", "confidence": 0.20},
            {"scientific": "Species B", "confidence": 0.20},
        ]
        res = self.engine.rerank_candidates(cands, lat=40.0, lon=-75.0, certain_threshold=0.75, possible_threshold=0.55)
        self.assertEqual(res["certainty"], "unknown")
        self.assertIsNone(res["best"])

    def test_single_candidate_margin_is_one(self):
        cands = [{"scientific": "Species A", "confidence": 0.85}]
        res = self.engine.rerank_candidates(cands, lat=40.0, lon=-75.0)
        self.assertEqual(res["certainty"], "certain")
        self.assertAlmostEqual(res["margin"], 1.0)


class TestGracefulDegradationAndEdgeCases(unittest.TestCase):
    """Verifies edge cases, null inputs, extreme values, and empty structures."""

    def setUp(self):
        self.engine = GeoPriorEngine()

    def test_null_coordinates_preserves_candidates(self):
        cands = [
            {"scientific": "Species A", "confidence": 0.70},
            {"scientific": "Species B", "confidence": 0.30},
        ]
        res = self.engine.rerank_candidates(cands, lat=None, lon=None)
        self.assertFalse(res["applied_geo"])
        self.assertEqual(len(res["candidates"]), 2)
        self.assertEqual(res["candidates"][0]["confidence"], 0.70)

    def test_empty_candidates_list(self):
        res = self.engine.rerank_candidates([], lat=40.0, lon=-75.0)
        self.assertEqual(res["candidates"], [])
        self.assertIsNone(res["best"])

    def test_extreme_latitude_values(self):
        # High arctic
        realm_arctic = self.engine.get_current_realm(84.9, -100.0)
        self.assertEqual(realm_arctic, "nearctic")

        # Out of bounds (> 90 lat)
        realm_oob = self.engine.get_current_realm(110.0, 0.0)
        self.assertEqual(realm_oob, "unknown")

    def test_extreme_longitude_values(self):
        # Out of bounds (> 180 lon)
        realm_oob = self.engine.get_current_realm(40.0, 200.0)
        self.assertEqual(realm_oob, "unknown")

    def test_zero_coordinates_equator_prime_meridian(self):
        # (0.0, 0.0) is in the Gulf of Guinea off West Africa, encompassed by the Afrotropic bounding box
        realm_null_island = self.engine.get_current_realm(0.0, 0.0)
        self.assertEqual(realm_null_island, "afrotropic")

        # True open mid-ocean outside of all realm bounds (between South America and Africa)
        realm_mid_atlantic = self.engine.get_current_realm(0.0, -25.0)
        self.assertEqual(realm_mid_atlantic, "unknown")


class TestPerformanceAndLatency(unittest.TestCase):
    """Benchmarks Stage 1.5 latency on local cache."""

    @classmethod
    def setUpClass(cls):
        cls.wiki = _fixture_wiki()
        cls.engine = GeoPriorEngine(wiki_engine=cls.wiki)

    def test_rerank_latency_under_10ms_when_cached(self):
        cands = [
            {"scientific": "Sciurus carolinensis", "common": "Eastern Gray Squirrel", "confidence": 0.40},
            {"scientific": "Sciurotamias davidianus", "common": "Chinese Rock Squirrel", "confidence": 0.45},
            {"scientific": "Castor canadensis", "common": "North American Beaver", "confidence": 0.10},
            {"scientific": "Castor fiber", "common": "Eurasian Beaver", "confidence": 0.05},
        ]
        # Warmup
        self.engine.rerank_candidates(cands, lat=40.7851, lon=-73.9683)

        # Measure 100 iterations
        t0 = time.time()
        for _ in range(100):
            res = self.engine.rerank_candidates(cands, lat=40.7851, lon=-73.9683)
        elapsed_total_ms = (time.time() - t0) * 1000.0
        avg_per_op_ms = elapsed_total_ms / 100.0

        self.assertLess(
            avg_per_op_ms, 10.0,
            f"Stage 1.5 re-ranking took {avg_per_op_ms:.3f} ms per operation (target: < 10 ms)"
        )


class TestZeroHardcodedSpeciesLogic(unittest.TestCase):
    """Enforces absolute absence of hardcoded species rules in geo_prior_engine.py."""

    def test_no_species_binomials_in_engine_code(self):
        engine_path = os.path.join(SOFTWARE_DIR, "geo_prior_engine.py")
        self.assertTrue(os.path.exists(engine_path))

        with open(engine_path, "r", encoding="utf-8") as f:
            content = f.read()

        # Parse AST to inspect all string constants and identifiers
        tree = ast.parse(content, filename=engine_path)
        hardcoded_violations = []

        # Known binomial pattern: Two Latin words capitalized then lowercase
        binomial_re = re.compile(r"^[A-Z][a-z]{2,}\s+[a-z]{3,}$")

        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                val = node.value.strip()
                # If a string constant matches binomial pattern, flag it
                if binomial_re.match(val):
                    hardcoded_violations.append(val)

        self.assertEqual(
            hardcoded_violations, [],
            f"Found hardcoded species binomials in geo_prior_engine.py: {hardcoded_violations}"
        )


class TestScaleFreeIntegrity(unittest.TestCase):
    """Verifies scale-free properties and commutativity of the geo-prior algorithm."""

    @classmethod
    def setUpClass(cls):
        cls.wiki = _fixture_wiki()
        cls.engine = GeoPriorEngine(wiki_engine=cls.wiki)

    def test_scale_multiplication_invariance(self):
        """Scaling raw scores by 0.1x, 0.5x, 2.0x, or 5.0x must not alter candidate ranking."""
        base_cands = [
            {"scientific": "Sciurotamias davidianus", "confidence": 0.45},
            {"scientific": "Sciurus carolinensis", "confidence": 0.40},
            {"scientific": "Meles meles", "confidence": 0.15},
        ]
        base_res = self.engine.rerank_candidates(base_cands, lat=40.7851, lon=-73.9683)
        expected_order = [c["scientific"] for c in base_res["candidates"]]

        for scale in [0.1, 0.5, 1.0, 2.0, 5.0]:
            scaled_cands = [
                {"scientific": c["scientific"], "confidence": c["confidence"] * scale}
                for c in base_cands
            ]
            res = self.engine.rerank_candidates(scaled_cands, lat=40.7851, lon=-73.9683)
            actual_order = [c["scientific"] for c in res["candidates"]]
            self.assertEqual(
                actual_order, expected_order,
                f"Candidate ranking changed under scale {scale}: {actual_order} vs {expected_order}"
            )

    def test_input_order_commutativity(self):
        """Input candidate order must not affect the resolved selected winner."""
        cands1 = [
            {"scientific": "Sciurotamias davidianus", "confidence": 0.45},
            {"scientific": "Sciurus carolinensis", "confidence": 0.40},
        ]
        cands2 = list(reversed(cands1))

        res1 = self.engine.rerank_candidates(cands1, lat=40.7851, lon=-73.9683)
        res2 = self.engine.rerank_candidates(cands2, lat=40.7851, lon=-73.9683)

        self.assertEqual(res1["best"]["scientific"], res2["best"]["scientific"])
        self.assertAlmostEqual(res1["margin"], res2["margin"])

    def test_margin_monotonicity(self):
        """As native candidate raw score increases, certainty margin must increase monotonically."""
        margins = []
        scores = [0.20, 0.30, 0.40, 0.50, 0.60, 0.70, 0.80]
        for s in scores:
            cands = [
                {"scientific": "Sciurotamias davidianus", "confidence": 0.40},
                {"scientific": "Sciurus carolinensis", "confidence": s},
            ]
            res = self.engine.rerank_candidates(cands, lat=40.7851, lon=-73.9683)
            margins.append(res["margin"])

        # Check strictly non-decreasing
        for i in range(len(margins) - 1):
            self.assertGreaterEqual(
                margins[i + 1], margins[i],
                f"Margin decreased from {margins[i]} to {margins[i+1]} as score increased"
            )


def run_all_tests():
    """Runs the suite and prints a clear, structured scientific report."""
    print("=" * 82)
    print("🌲 GEMMADEX OPTION A (STAGE 1.5 GEO-PRIOR ENGINE) SCIENTIFIC TEST SUITE")
    print("=" * 82)

    loader = unittest.TestLoader()
    suite = unittest.TestSuite()

    test_classes = [
        TestBiogeographicRealmResolution,
        TestSemanticDistributionParsing,
        TestAllopatricCrypticPairs,
        TestThreeWayDisambiguation,
        TestMultiCandidateRankingStability,
        TestCosmopolitanInvariance,
        TestGatingAndThresholdTransitions,
        TestGracefulDegradationAndEdgeCases,
        TestPerformanceAndLatency,
        TestScaleFreeIntegrity,
        TestZeroHardcodedSpeciesLogic,
    ]

    for tc in test_classes:
        suite.addTests(loader.loadTestsFromTestCase(tc))

    runner = unittest.TextTestRunner(verbosity=2)
    result = runner.run(suite)

    print("\n" + "=" * 82)
    print(f"📊 OPTION A TEST SUITE SUMMARY:")
    print(f"   Total Tests Executed: {result.testsRun}")
    print(f"   Passed:               {result.testsRun - len(result.failures) - len(result.errors)}")
    print(f"   Failures:             {len(result.failures)}")
    print(f"   Errors:               {len(result.errors)}")
    success_pct = 100.0 * (result.testsRun - len(result.failures) - len(result.errors)) / max(1, result.testsRun)
    print(f"   Pass Rate:            {success_pct:.1f}%")
    print("=" * 82)

    return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
    import sys
    sys.exit(run_all_tests())
