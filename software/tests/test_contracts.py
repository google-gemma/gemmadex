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
Cross-module contract tests for GemmaDex (run headless; no Pi, camera, models or network).

Covers:
1. Pin map consistency (`pins.py` 8-switch deck incl. `BTN_PILL=24`, GPS UART0 `14/15`,
   SPI0 memory display `10/11/22`, PWM audio `12/13`, I2S mic `18/19/20`, status light `16`)
   and the doctor's pin check.
2. Offline SQLite field journal CRUD, numbering (`#001..#NNN`), reset, and schema migration.
3. Field cards + Project NOMAD schema, empty-query guard, and natural-language queries.
4. Offline SQLite Wikipedia cache hit, negative-miss caching, and strict `allow_network=False`.
5. Geo prior: realms, subregions, appositive stripping, introduced species, the
   exotic/captive specimen guardrail, and post-geo margin sync.
6. NMEA `$GPGGA`/`$GNGGA` + `$GPRMC`/`$GNRMC` checksum validation, hemisphere parsing,
   env overrides, and biome mapping.
7. Rapid back-to-back RGBA cutouts (no filename collisions) + 1-bit badge generation
   on the memory display (`400x240`).
8. FastAPI `server.py` endpoints without a live `llama-server`, including the safety
   note on remedy / edibility answers and upload validation.
"""

import io
import json
import os
import re
import sqlite3
import subprocess
import sys
import time
import wave
from pathlib import Path

import numpy as np
import pytest
from PIL import Image


SOFTWARE_DIR = Path(__file__).resolve().parents[1]
PROJECT_ROOT = SOFTWARE_DIR.parent
if str(SOFTWARE_DIR) not in sys.path:
    sys.path.insert(0, str(SOFTWARE_DIR))


def _synthetic_photo(path: Path, seed: int = 0) -> str:
    """Write a small synthetic 'specimen' photo (no third-party media needed)."""
    rng = np.random.default_rng(seed)
    arr = np.full((240, 320, 3), (70, 110, 60), dtype=np.uint8)
    yy, xx = np.mgrid[0:240, 0:320]
    blob = ((yy - 120) ** 2 / 60.0 ** 2 + (xx - 160) ** 2 / 80.0 ** 2) < 1.0
    arr[blob] = (200, 40 + 30 * seed, 30)
    arr = np.clip(arr.astype(int) + rng.integers(-12, 12, arr.shape), 0, 255).astype(np.uint8)
    Image.fromarray(arr).save(path, format="JPEG", quality=90)
    return str(path)


# ---------------------------------------------------------------------------
# 1. Pin map consistency (8-switch deck + GPS + displays + audio)
# ---------------------------------------------------------------------------
class TestPinoutAndHardwareConsistency:
    def test_pins_py_canonical_values_and_zero_collisions(self):
        import pins

        assert pins.BUTTONS == {
            "BTN_EAST": 17,
            "BTN_SOUTH": 27,
            "BTN_NORTH": 25,
            "BTN_PILL": 24,
            "DPAD_UP": 23,
            "DPAD_DOWN": 26,
            "DPAD_LEFT": 5,
            "DPAD_RIGHT": 6,
        }
        assert pins.BTN_WEST == 24
        assert pins.NEOPIXEL_PIN == 16
        assert pins.SPEAKER_PWM_PIN == 13
        assert pins.SHARP_CS == 22
        assert (pins.SHARP_MOSI, pins.SHARP_CLK) == (10, 11)
        assert (pins.SHARP_WIDTH, pins.SHARP_HEIGHT) == (400, 240)
        assert (pins.GPS_UART_TX, pins.GPS_UART_RX, pins.GPS_BAUDRATE) == (14, 15, 9600)
        assert (pins.I2S_BCLK, pins.I2S_LRCLK, pins.I2S_MIC_DOUT) == (18, 19, 20)

        # Default build: PWM audio on GPIO 12/13 (audremap-pi5) + I2S mic + NeoPixel status light.
        assigned_gpios = (
            list(pins.BUTTONS.values())
            + [
                pins.NEOPIXEL_PIN,
                12,
                pins.SPEAKER_PWM_PIN,
                pins.SHARP_CS,
                pins.SHARP_MOSI,
                pins.SHARP_CLK,
                pins.GPS_UART_TX,
                pins.GPS_UART_RX,
                pins.I2S_BCLK,
                pins.I2S_LRCLK,
                pins.I2S_MIC_DOUT,
            ]
        )
        assert len(assigned_gpios) == len(set(assigned_gpios)), "Duplicate BCM GPIO assignment in pins.py"

        # Reserved free expansion pins per pins.py: I2C1 = {2, 3}
        reserved_gpios = {2, 3}
        overlap = set(assigned_gpios) & reserved_gpios
        assert overlap == set(), f"Assigned GPIOs collide with reserved expansion pins: {overlap}"

    def test_deck_clearances_and_doctor_hardware_checks_pass(self):
        clearance_script = PROJECT_ROOT / "hardware" / "check_deck_clearances.py"
        if clearance_script.is_file():
            r_clear = subprocess.run(
                [sys.executable, str(clearance_script)],
                capture_output=True,
                text=True,
                timeout=15,
            )
            assert r_clear.returncode == 0, r_clear.stdout + r_clear.stderr

        r_doc = subprocess.run(
            [sys.executable, str(SOFTWARE_DIR / "gemmadex_doctor.py"), "--json"],
            capture_output=True,
            text=True,
            timeout=60,
        )
        doc_json = json.loads(r_doc.stdout)
        pin_check = next(c for c in doc_json["checks"] if c["name"] == "Pin Map (pins.py)")
        assert pin_check["status"] == "PASS", pin_check


# ---------------------------------------------------------------------------
# 2. Offline SQLite Field Journal CRUD & Schema Migration
# ---------------------------------------------------------------------------
class TestOfflineFieldJournalSQLite:
    def test_crud_numbering_and_reset(self, tmp_path):
        from database import GemmadexDatabase

        db_file = tmp_path / "field_journal.db"
        db = GemmadexDatabase(db_path=str(db_file))
        assert db.get_all_entries() == []

        id1 = db.log_entry(
            species_common="Northern Cardinal",
            species_scientific="Cardinalis cardinalis",
            category="Bird",
            confidence=0.96,
            voice_entry="Bright crimson songbird in woodland edge.",
            latitude=40.7851,
            longitude=-73.9683,
        )
        id2 = db.log_entry(
            species_common="Death Cap",
            species_scientific="Amanita phalloides",
            category="Fungus",
            confidence=0.91,
            voice_entry="Lethal amatoxin mushroom with basal volva.",
            status="Deadly Toxic",
            latitude=37.8715,
            longitude=-122.2730,
        )
        assert (id1, id2) == (1, 2)

        rows = db.get_all_entries()
        assert len(rows) == 2
        assert [r["dex_number"] for r in rows] == ["#001", "#002"]
        assert rows[0]["species_scientific"] == "Cardinalis cardinalis"
        assert rows[0]["latitude"] == pytest.approx(40.7851)
        assert rows[1]["species_scientific"] == "Amanita phalloides"
        assert rows[1]["status"] == "Deadly Toxic"

        db.reset_db()
        assert db.get_all_entries() == []
        id_after_reset = db.log_entry(
            species_common="Monarch Butterfly",
            species_scientific="Danaus plexippus",
            category="Insect",
            confidence=0.98,
        )
        assert id_after_reset == 1
        assert db.get_all_entries()[0]["dex_number"] == "#001"

    def test_legacy_schema_auto_migration(self, tmp_path):
        from database import GemmadexDatabase

        db_file = tmp_path / "legacy_journal.db"
        with sqlite3.connect(db_file) as conn:
            conn.execute(
                """
                CREATE TABLE entries (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    dex_number TEXT,
                    timestamp REAL,
                    date_str TEXT,
                    species_common TEXT,
                    species_scientific TEXT,
                    category TEXT,
                    confidence REAL,
                    image_path TEXT,
                    voice_entry TEXT,
                    diagnostic_traits TEXT,
                    status TEXT,
                    latitude REAL,
                    longitude REAL,
                    user_notes TEXT
                )
                """
            )
            conn.execute(
                "INSERT INTO entries (dex_number, timestamp, date_str, species_common, species_scientific, category, confidence) "
                "VALUES ('#001', 1700000000.0, '2026-08-20 09:00:00', 'Blue Jay', 'Cyanocitta cristata', 'Bird', 0.95)"
            )
            conn.commit()

        db = GemmadexDatabase(db_path=str(db_file))
        rows = db.get_all_entries()
        assert len(rows) == 1
        assert rows[0]["species_common"] == "Blue Jay"
        assert "audio_path" in rows[0] and rows[0]["audio_path"] == ""
        assert "audio_evidence" in rows[0] and rows[0]["audio_evidence"] == ""

        new_id = db.log_entry(
            species_common="American Robin",
            species_scientific="Turdus migratorius",
            category="Bird",
            audio_path="/tmp/robin.wav",
            audio_evidence="Turdus migratorius (97.2%)",
        )
        assert new_id == 2
        assert db.get_all_entries()[1]["audio_evidence"] == "Turdus migratorius (97.2%)"


# ---------------------------------------------------------------------------
# 3. Safety-Critical RAG & Project NOMAD Schema Integrity
# ---------------------------------------------------------------------------
@pytest.fixture(scope="module")
def rag():
    from rag_engine import FieldCardRagEngine

    return FieldCardRagEngine()


class TestSafetyCriticalRAGAndNomad:
    def test_empty_queries_never_false_match(self, rag):
        assert rag.query_species("") is None
        assert rag.query_species("   ") is None
        assert rag.search_nomad("") == []
        assert rag.search_nomad("   ") == []

    def test_lethal_and_toxic_species_warnings(self, rag):
        death_cap = rag.query_species("Amanita phalloides")
        assert death_cap is not None
        assert death_cap["toxicity"] == "DEADLY TOXIC"
        assert "amatoxin" in death_cap["safety"].lower()

        hemlock = rag.query_species("Conium maculatum")
        assert hemlock is not None
        assert hemlock["toxicity"] == "DEADLY TOXIC"

        poison_ivy = rag.query_species("Toxicodendron radicans")
        assert poison_ivy is not None
        assert "urushiol" in (poison_ivy["safety"] + " " + poison_ivy["foragingNote"]).lower()

        # Natural-language question lookup
        nl_death_cap = rag.query_species("Is Amanita phalloides safe to eat?")
        assert nl_death_cap is not None
        assert nl_death_cap["scientificName"] == "Amanita phalloides"

    def test_nomad_remedies_schema_and_natural_language_search(self, rag):
        assert len(rag.nomad_remedies) == 38
        for remedy in rag.nomad_remedies:
            for req_key in ("slug", "name", "uses", "conditions", "cautions", "evidence", "sourceUrl"):
                assert remedy.get(req_key), f"Missing {req_key} in {remedy.get('name')}"
        assert sum(1 for r in rag.nomad_remedies if r.get("how")) >= 30

        hits = rag.search_nomad("How do I use aloe for burns?", limit=3)
        assert len(hits) >= 1
        assert "aloe" in hits[0]["name"].lower()


# ---------------------------------------------------------------------------
# 4. Offline Wikipedia SQLite Cache Engine
# ---------------------------------------------------------------------------
class TestWikiOfflineCacheEngine:
    def test_offline_hit_and_negative_miss_without_network(self, tmp_path):
        from wiki_engine import WikiKnowledgeEngine

        wiki = WikiKnowledgeEngine(db_path=str(tmp_path / "wiki.sqlite3"))
        wiki._cache_put(
            "Amanita phalloides",
            {
                "title": "Amanita phalloides",
                "extract": "Amanita phalloides, commonly known as the death cap, is a deadly poisonous basidiomycete fungus.",
                "description": "Species of deadly poisonous fungus",
                "url": "https://en.wikipedia.org/wiki/Amanita_phalloides",
            },
        )
        wiki._cache_put("Nonexistent taxon xyz", None)

        t0 = time.perf_counter()
        hit = wiki.lookup("amanita phalloides", allow_network=False)
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        assert hit is not None
        assert hit["cached"] is True
        assert "deadly poisonous" in hit["extract"]
        assert elapsed_ms < 15.0

        miss = wiki.lookup("Nonexistent taxon xyz", allow_network=False)
        assert miss is None
        uncached_offline = wiki.lookup("Uncached species offline", allow_network=False)
        assert uncached_offline is None
        stats = wiki.stats()
        assert (stats["cached_articles"], stats["cached_misses"]) == (1, 1)


# ---------------------------------------------------------------------------
# 5. Stage 1.5 Geo-Prior Spatial Disambiguation & Exotic Guardrail
# ---------------------------------------------------------------------------
class TestGeoPriorSpatialDisambiguation:
    def test_exotic_captive_specimen_guardrail_preserves_visual_winner(self, tmp_path):
        from geo_prior_engine import GeoPriorEngine
        from wiki_engine import WikiKnowledgeEngine

        wiki = WikiKnowledgeEngine(db_path=str(tmp_path / "wiki.sqlite3"))
        wiki._cache_put(
            "Ailurus fulgens",
            {
                "title": "Red panda",
                "extract": "The red panda (Ailurus fulgens) is a small mammal native to the eastern Himalayas and southwestern China.",
                "description": "Mammal native to the Himalayas",
                "url": "",
            },
        )
        wiki._cache_put(
            "Ailurus styani",
            {
                "title": "Chinese red panda",
                "extract": "The Chinese red panda is native to Sichuan and Yunnan in southwestern China.",
                "description": "Mammal native to China",
                "url": "",
            },
        )
        wiki._online = False
        wiki._online_checked_at = time.time() + 3600

        engine = GeoPriorEngine(wiki_engine=wiki)
        cands = [
            {"scientific": "Ailurus fulgens", "common": "Red Panda", "confidence": 0.62, "margin": 0.78},
            {"scientific": "Ailurus styani", "common": "Chinese Red Panda", "confidence": 0.18, "margin": 0.22},
        ]
        # Scanned at Central Park Zoo, NYC (Nearctic)
        res = engine.rerank_candidates(cands, lat=40.7851, lon=-73.9683)
        assert res["applied_geo"] is True
        assert res["best"]["scientific"] == "Ailurus fulgens"
        assert res["best"]["geo_factor"] == 1.0
        assert "captive/exotic" in res["best"]["geo_reason"]
        assert res["best"]["margin"] == pytest.approx(res["margin"])

    def test_subregion_migratory_and_appositive_disambiguation(self):
        from geo_prior_engine import GeoPriorEngine

        engine = GeoPriorEngine()
        f_maple, r_maple = engine.evaluate_candidate_geography(
            "Acer pseudoplatanus",
            current_realm="nearctic",
            current_subregion="northeast_na",
            extract_text=(
                "Acer pseudoplatanus, known as the sycamore in the British Isles and as the sycamore maple "
                "in the United States, is a species of maple native to Central Europe and Western Asia."
            ),
        )
        assert f_maple == pytest.approx(0.08)
        assert "conflicting realm" in r_maple

        migratory_extract = (
            "Setophaga ruticilla, the American redstart, is a New World warbler that breeds across "
            "eastern North America and Canada and winters in Central America, Mexico, and northern South America."
        )
        f_summer, _ = engine.evaluate_candidate_geography(
            "Setophaga ruticilla",
            current_realm="nearctic",
            current_subregion="northeast_na",
            extract_text=migratory_extract,
        )
        f_winter, _ = engine.evaluate_candidate_geography(
            "Setophaga ruticilla",
            current_realm="neotropic",
            current_subregion=None,
            extract_text=migratory_extract,
        )
        f_europe, _ = engine.evaluate_candidate_geography(
            "Setophaga ruticilla",
            current_realm="palearctic",
            current_subregion="western_europe",
            extract_text=migratory_extract,
        )
        assert f_summer >= 1.4
        assert f_winter >= 1.4
        assert f_europe <= 0.14


# ---------------------------------------------------------------------------
# 6. GPS NMEA Parsing (GGA + RMC + Checksum + Env Overrides) & Biome Resolution
# ---------------------------------------------------------------------------
class TestGPSTrackerNMEAAndBiomes:
    def test_nmea_hemisphere_conversion_checksum_and_biomes(self, monkeypatch):
        from gps_tracker import GemmadexGPS, compute_nmea_checksum

        monkeypatch.delenv("GEMMADEX_LAT", raising=False)
        monkeypatch.delenv("GEMMADEX_LON", raising=False)
        gps = GemmadexGPS()
        # Verify indoor fallback defaults cleanly to Central Park, NYC
        assert gps.latitude == pytest.approx(40.7812, abs=1e-4)
        assert gps.longitude == pytest.approx(-73.9665, abs=1e-4)
        assert "Temperate Broadleaf & Mixed Forest (Nearctic)" in gps.read_coordinates()["biome"]

        gps.has_hardware = True

        # 1. Northern + Western ($GPGGA: 40°47.106'N, 73°58.098'W -> NYC Central Park)
        gga_body = "GPGGA,123519,4047.106,N,07358.098,W,1,09,0.9,35.0,M,46.9,M,,"
        gga_line = f"${gga_body}*{compute_nmea_checksum(gga_body)}\r\n"
        gps.serial_conn = io.BytesIO(gga_line.encode("ascii"))
        c_nw = gps.read_coordinates()
        assert c_nw["has_fix"] is True
        assert c_nw["satellites"] == 9
        assert c_nw["altitude_m"] == pytest.approx(35.0)
        assert c_nw["latitude"] == pytest.approx(40.7851, abs=1e-4)
        assert c_nw["longitude"] == pytest.approx(-73.9683, abs=1e-4)
        assert "Eastern Deciduous" in c_nw["biome"]

        # 2. Corrupted checksum must be rejected cleanly without clobbering coordinates
        bad_line = b"$GPGGA,123519,1000.000,S,01000.000,E,1,08,1.0,10.0,M,0.0,M,,*FF\r\n"
        gps.serial_conn = io.BytesIO(bad_line)
        c_after_bad = gps.read_coordinates()
        assert c_after_bad["latitude"] == pytest.approx(40.7851, abs=1e-4)

        # 3. Southern + Eastern ($GNRMC active fix: 33°52.128'S, 151°12.558'E -> Sydney)
        rmc_body = "GNRMC,011500.00,A,3352.128,S,15112.558,E,1.4,182.5,081126,,,A"
        rmc_line = f"${rmc_body}*{compute_nmea_checksum(rmc_body)}\r\n"
        gps.serial_conn = io.BytesIO(rmc_line.encode("ascii"))
        c_se = gps.read_coordinates()
        assert c_se["has_fix"] is True
        assert c_se["latitude"] == pytest.approx(-33.8688, abs=1e-4)
        assert c_se["longitude"] == pytest.approx(151.2093, abs=1e-4)
        assert "Australasian" in c_se["biome"]

        # 4. Environment override support
        monkeypatch.setenv("GEMMADEX_LAT", "35.0170")
        monkeypatch.setenv("GEMMADEX_LON", "135.6713")
        c_env = gps.read_coordinates()
        assert c_env["latitude"] == pytest.approx(35.0170)
        assert c_env["longitude"] == pytest.approx(135.6713)
        assert "Japanese" in c_env["biome"]


# ---------------------------------------------------------------------------
# 7. Specimen Cutout Uniqueness & 1-Bit Display Badge Generation
# ---------------------------------------------------------------------------
class TestSpecimenCutoutsAnd1BitBadges:
    def test_rapid_back_to_back_cutouts_do_not_collide(self, tmp_path):
        from segmentation_engine import SpecimenCaptureEngine

        engine = SpecimenCaptureEngine(output_dir=str(tmp_path))
        p1 = engine.capture_visual_specimen(_synthetic_photo(tmp_path / "a.jpg", 0))
        p2 = engine.capture_visual_specimen(_synthetic_photo(tmp_path / "b.jpg", 1))
        assert p1 != p2, "Back-to-back captures overwrote the same PNG filename!"
        assert os.path.exists(p1) and os.path.exists(p2)

        im1 = Image.open(p1)
        assert im1.mode in ("RGBA", "RGB")
        assert im1.size == (480, 480)

        p_ac = engine.capture_acoustic_specimen("Northern Cardinal", "Cardinalis cardinalis", confidence_pct=97.5)
        assert os.path.exists(p_ac)
        assert Image.open(p_ac).size == (640, 480)

    def test_one_bit_dithered_badge_generation_at_sharp_400x240(self, tmp_path):
        from eink_display import EinkSpecimenDisplay
        from pins import SHARP_HEIGHT, SHARP_WIDTH

        class MockSharpPanel:
            def __init__(self):
                self.frames = []
                self.show_calls = 0

            def fill(self, val):
                pass

            def image(self, img):
                self.frames.append(img.copy())

            def show(self):
                self.show_calls += 1

        mock_sharp = MockSharpPanel()
        badge_path = tmp_path / "sharp_badge.png"
        disp = EinkSpecimenDisplay(
            width=SHARP_WIDTH,
            height=SHARP_HEIGHT,
            output_path=str(badge_path),
            sharp_display=mock_sharp,
            enable_vcom_refresh=True,
            vcom_interval_s=0.2,
        )
        try:
            out = disp.render_specimen_badge(
                dex_number="#007",
                species_common="Death Cap",
                species_scientific="Amanita phalloides",
                category="Fungus",
                status="Deadly Toxic",
                cutout_image_path=_synthetic_photo(tmp_path / "specimen.jpg", 2),
            )
            assert out == str(badge_path)
            assert os.path.exists(out)
            img = Image.open(out)
            assert img.size == (400, 240)
            assert img.mode == "1"
            unique_vals = set(np.asarray(img).flatten().tolist())
            assert unique_vals.issubset({False, True}) and len(unique_vals) == 2

            assert len(mock_sharp.frames) == 1
            assert mock_sharp.frames[0].size == (400, 240)
            assert mock_sharp.frames[0].mode == "1"
            time.sleep(0.32)
            assert disp.refresh_count >= 1
            assert mock_sharp.show_calls >= 2
        finally:
            disp.close()


# ---------------------------------------------------------------------------
# 8. FastAPI `server.py` endpoints (no live llama-server)
# ---------------------------------------------------------------------------
class TestServer:
    def test_server_endpoints_isolated_without_live_llm(self, tmp_path, monkeypatch):
        from fastapi.testclient import TestClient
        import server
        from database import GemmadexDatabase

        temp_db = GemmadexDatabase(db_path=str(tmp_path / "isolated_server.db"))
        monkeypatch.setattr(server.controller, "db", temp_db)

        client = TestClient(server.app)

        r_root = client.get("/")
        assert r_root.status_code == 200
        assert "GEMMADEX" in r_root.text.upper()

        r_hw = client.get("/api/hardware")
        assert r_hw.status_code == 200
        hw = r_hw.json()
        assert "capabilities" in hw
        assert set(hw["capabilities"].keys()) >= {"species_backend", "perch_ready", "whisper_ready", "piper_ready"}

        assert client.post("/api/geo_mode", data={"mode": "invalid_xyz"}).json()["status"] == "error"
        assert client.post("/api/geo_mode", data={"mode": "ranking"}).json() == {
            "status": "success",
            "geo_mode": "ranking",
        }
        assert client.get("/api/geo_mode").json()["geo_mode"] == "ranking"

        # Upload a blank white image -> must abstain and never log an unidentified row in SQLite!
        blank_buf = io.BytesIO()
        Image.new("RGB", (224, 224), (255, 255, 255)).save(blank_buf, format="JPEG")
        blank_buf.seek(0)
        r_blank = client.post(
            "/api/scan",
            data={"mode": "image_only", "latitude": 40.7851, "longitude": -73.9683},
            files={"image": ("blank.jpg", blank_buf, "image/jpeg")},
        )
        assert r_blank.status_code == 200
        d_blank = r_blank.json()
        assert d_blank["identified"] is False
        assert d_blank["status"] == "abstained"
        if not hw["capabilities"]["piper_ready"]:
            assert d_blank["audio_url"] is None

        journal = client.get("/api/journal").json()
        assert len(journal) == 0

        # /api/ask with natural-language safety question + WAV upload
        wav_buf = io.BytesIO()
        with wave.open(wav_buf, "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(16000)
            wf.writeframes(np.zeros(8000, dtype=np.int16).tobytes())
        wav_buf.seek(0)
        r_ask = client.post(
            "/api/ask",
            data={"question": "Is Amanita phalloides safe to eat?"},
            files={"audio": ("q.wav", wav_buf, "audio/wav")},
        )
        assert r_ask.status_code == 200
        ask_json = r_ask.json()
        assert "deadly toxic" in ask_json["answer"].lower() or "amatoxin" in ask_json["answer"].lower()
        assert "never eat" in ask_json["answer"].lower()

        # /api/ask with Project NOMAD natural-language burn remedy question
        r_aloe = client.post("/api/ask", data={"question": "How do I use aloe for burns?"})
        assert r_aloe.status_code == 200
        aloe_json = r_aloe.json()
        assert len(aloe_json["nomad_matches"]) >= 1
        assert "aloe" in aloe_json["answer"].lower()
        # Remedy answers always carry the safety note (docs/SAFETY.md).
        assert aloe_json["safety_note"]
        assert "poison control" in aloe_json["answer"].lower()

        # Uploads with unexpected extensions are rejected.
        r_bad = client.post(
            "/api/scan",
            data={"mode": "image_only"},
            files={"image": ("../../evil.sh", io.BytesIO(b"#!/bin/sh"), "text/plain")},
        )
        assert r_bad.status_code == 400

        r_reset = client.post("/api/reset")
        assert r_reset.status_code == 200
        assert client.get("/api/journal").json() == []

    def test_server_scan_abstention_does_not_log_or_create_card(self, tmp_path, monkeypatch):
        from fastapi.testclient import TestClient
        import server
        import species_classifier as sc
        from database import GemmadexDatabase

        temp_db = GemmadexDatabase(db_path=str(tmp_path / "abstain_server.db"))
        monkeypatch.setattr(server.controller, "db", temp_db)

        g = sc.abstain_guidance(sc.ABSTAIN_NEEDS_FOCUS)
        monkeypatch.setattr(
            server.controller.species_classifier,
            "classify",
            lambda _path: {
                "best": None,
                "candidates": [],
                "certainty": "unknown",
                "abstain_reason": sc.ABSTAIN_NEEDS_FOCUS,
                "guidance": g,
                "backend": "bioclip-2",
            },
        )
        card_calls = []
        monkeypatch.setattr(
            server.controller.capture_engine,
            "capture_visual_specimen",
            lambda *a, **k: card_calls.append((a, k)) or "",
        )
        sharp_calls = []
        monkeypatch.setattr(
            server.controller.sharp,
            "render_unidentified_card",
            lambda **k: sharp_calls.append(k) or "",
        )

        buf = io.BytesIO()
        Image.new("RGB", (320, 240), (90, 110, 80)).save(buf, format="JPEG")
        buf.seek(0)

        client = TestClient(server.app)
        resp = client.post(
            "/api/scan",
            files={"image": ("clutter.jpg", buf, "image/jpeg")},
            data={"latitude": "40.78", "longitude": "-73.97"},
        )
        assert resp.status_code == 200
        payload = resp.json()
        assert payload["status"] == "abstained"
        assert payload["identified"] is False
        assert payload["certainty"] == "unknown"
        assert payload["abstain_reason"] == sc.ABSTAIN_NEEDS_FOCUS
        assert payload["guidance"]["title"] == g["title"]
        assert payload["cutout_url"] is None
        assert len(temp_db.get_all_entries()) == 0, "Abstention must never be logged to journal.db"
        assert len(card_calls) == 0, "Abstention must skip capture_visual_specimen"
        assert len(sharp_calls) == 1
        assert sharp_calls[0]["title"] == g["title"]
        assert sharp_calls[0]["status_label"] == g["status"]

    def test_server_reset_cleans_specimen_and_acoustic_cards(self, tmp_path, monkeypatch):
        from fastapi.testclient import TestClient
        import server
        from database import GemmadexDatabase

        temp_db = GemmadexDatabase(db_path=str(tmp_path / "reset_server.db"))
        temp_db.log_entry("Northern Cardinal", "Cardinalis cardinalis", "Bird", 0.95)
        monkeypatch.setattr(server.controller, "db", temp_db)

        spec_dir = tmp_path / "specimens"
        spec_dir.mkdir()
        monkeypatch.setattr(server, "SPECIMENS_DIR", spec_dir)
        files = [
            spec_dir / "specimen_card_1.png",
            spec_dir / "acoustic_specimen_2.png",
            spec_dir / "caught_specimen_3.png",
        ]
        for f in files:
            f.write_bytes(b"png")

        client = TestClient(server.app)
        resp = client.post("/api/reset")
        assert resp.status_code == 200
        assert len(temp_db.get_all_entries()) == 0
        for f in files:
            assert not f.exists(), f"reset failed to delete {f.name}"
