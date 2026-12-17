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
Persistent field journal (SQLite) for GemmaDex observations.

Entries include species, confidence, timestamps and, when a GPS fix is
available, the coordinates of the observation. The database lives on the
device only (default: GEMMADEX_DATA_DIR/journal.db).

Repeated scans of the same species are merged into a single entry whose
`seen_count` increments (x2, x3, ...), keeping the best confidence and the
newest available photo and cutout.
"""

import os
import sqlite3
import time
from pathlib import Path
from typing import Optional, Dict, Any, List

import config


def _default_db_path() -> str:
    env_db = os.environ.get("GEMMADEX_DB_PATH")
    if env_db:
        return env_db
    return str(config.JOURNAL_DB)


def _species_match_key(species_common: str, species_scientific: str) -> str:
    sci = " ".join(str(species_scientific or "").strip().lower().split())
    if sci and sci not in ("unknown", "field specimen", "unidentified", "organism", "acoustic detection"):
        return f"sci:{sci}"
    com = " ".join(str(species_common or "").strip().lower().split())
    return f"com:{com}"


class GemmadexDatabase:
    def __init__(self, db_path: Optional[str] = None):
        self.db_path = Path(db_path or _default_db_path())
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.init_db()

    def init_db(self):
        with sqlite3.connect(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            cursor = conn.cursor()
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS entries (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    dex_number TEXT,
                    timestamp REAL,
                    date_str TEXT,
                    species_common TEXT,
                    species_scientific TEXT,
                    category TEXT,
                    confidence REAL,
                    image_path TEXT,
                    cutout_path TEXT,
                    audio_path TEXT,
                    audio_evidence TEXT,
                    voice_entry TEXT,
                    diagnostic_traits TEXT,
                    status TEXT,
                    latitude REAL,
                    longitude REAL,
                    user_notes TEXT,
                    seen_count INTEGER DEFAULT 1
                )
            """)
            cursor.execute("PRAGMA table_info(entries)")
            cols = [row[1] for row in cursor.fetchall()]
            if "cutout_path" not in cols:
                cursor.execute("ALTER TABLE entries ADD COLUMN cutout_path TEXT DEFAULT ''")
            if "audio_path" not in cols:
                cursor.execute("ALTER TABLE entries ADD COLUMN audio_path TEXT DEFAULT ''")
            if "audio_evidence" not in cols:
                cursor.execute("ALTER TABLE entries ADD COLUMN audio_evidence TEXT DEFAULT ''")
            if "latitude" not in cols:
                cursor.execute("ALTER TABLE entries ADD COLUMN latitude REAL")
            if "longitude" not in cols:
                cursor.execute("ALTER TABLE entries ADD COLUMN longitude REAL")
            if "user_notes" not in cols:
                cursor.execute("ALTER TABLE entries ADD COLUMN user_notes TEXT DEFAULT ''")
            if "seen_count" not in cols:
                cursor.execute("ALTER TABLE entries ADD COLUMN seen_count INTEGER DEFAULT 1")
            self._consolidate_duplicates(cursor)
            conn.commit()

    def _consolidate_duplicates(self, cursor: sqlite3.Cursor) -> None:
        """Merges any duplicate species rows into one canonical Dex entry with summed `seen_count`."""
        cursor.execute("SELECT * FROM entries ORDER BY id ASC")
        rows = [dict(r) for r in cursor.fetchall()]
        if len(rows) <= 1:
            return

        by_key: Dict[str, Dict[str, Any]] = {}
        duplicate_ids: List[int] = []
        for r in rows:
            key = _species_match_key(r.get("species_common", ""), r.get("species_scientific", ""))
            if key not in by_key:
                r["seen_count"] = max(1, int(r.get("seen_count") or 1))
                by_key[key] = r
            else:
                canon = by_key[key]
                canon["seen_count"] = int(canon.get("seen_count") or 1) + max(1, int(r.get("seen_count") or 1))
                canon["timestamp"] = max(float(canon.get("timestamp") or 0.0), float(r.get("timestamp") or 0.0))
                if r.get("date_str"):
                    canon["date_str"] = r["date_str"]
                canon["confidence"] = max(float(canon.get("confidence") or 0.0), float(r.get("confidence") or 0.0))
                # Prefer newer valid cutout & photo on persistent storage
                new_cut = str(r.get("cutout_path") or "").strip()
                if new_cut and (os.path.exists(new_cut) or not canon.get("cutout_path")):
                    canon["cutout_path"] = new_cut
                new_img = str(r.get("image_path") or "").strip()
                if new_img and (os.path.exists(new_img) or not os.path.exists(str(canon.get("image_path") or ""))):
                    canon["image_path"] = new_img
                if r.get("voice_entry"):
                    canon["voice_entry"] = r["voice_entry"]
                if r.get("diagnostic_traits"):
                    canon["diagnostic_traits"] = r["diagnostic_traits"]
                duplicate_ids.append(int(r["id"]))

        if not duplicate_ids:
            return

        for did in duplicate_ids:
            cursor.execute("DELETE FROM entries WHERE id = ?", (did,))

        for idx, canon in enumerate(by_key.values(), start=1):
            dex_no = f"#{idx:03d}"
            cursor.execute(
                """
                UPDATE entries
                SET dex_number = ?, timestamp = ?, date_str = ?, confidence = ?,
                    image_path = ?, cutout_path = ?, voice_entry = ?, diagnostic_traits = ?, seen_count = ?
                WHERE id = ?
                """,
                (
                    dex_no,
                    canon["timestamp"],
                    canon["date_str"],
                    canon["confidence"],
                    canon.get("image_path", ""),
                    canon.get("cutout_path", ""),
                    canon.get("voice_entry", ""),
                    canon.get("diagnostic_traits", ""),
                    canon["seen_count"],
                    int(canon["id"]),
                ),
            )

    def log_entry(
        self,
        species_common: str,
        species_scientific: str = "Unknown",
        category: str = "Flora/Fauna",
        confidence: float = 0.95,
        image_path: str = "",
        cutout_path: str = "",
        audio_path: str = "",
        audio_evidence: str = "",
        voice_entry: str = "",
        diagnostic_traits: str = "",
        status: str = "Native",
        latitude: Optional[float] = None,
        longitude: Optional[float] = None,
        user_notes: str = "",
    ) -> int:
        """Logs a specimen discovery: increments `seen_count` if species already logged, else assigns next `#NNN`."""
        now = time.time()
        date_str = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(now))
        target_key = _species_match_key(species_common, species_scientific)

        with sqlite3.connect(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            cursor = conn.cursor()
            cursor.execute("SELECT * FROM entries ORDER BY id ASC")
            existing_rows = [dict(r) for r in cursor.fetchall()]

            for existing in existing_rows:
                ekey = _species_match_key(existing.get("species_common", ""), existing.get("species_scientific", ""))
                if ekey == target_key:
                    new_count = max(1, int(existing.get("seen_count") or 1)) + 1
                    best_conf = max(float(existing.get("confidence") or 0.0), float(confidence or 0.0))
                    upd_img = image_path if image_path else str(existing.get("image_path") or "")
                    upd_cut = cutout_path if cutout_path else str(existing.get("cutout_path") or "")
                    upd_aud = audio_path if audio_path else str(existing.get("audio_path") or "")
                    upd_ev = audio_evidence if audio_evidence else str(existing.get("audio_evidence") or "")
                    upd_voice = voice_entry if voice_entry else str(existing.get("voice_entry") or "")
                    upd_traits = diagnostic_traits if diagnostic_traits else str(existing.get("diagnostic_traits") or "")
                    upd_notes = user_notes if user_notes else str(existing.get("user_notes") or "")

                    cursor.execute(
                        """
                        UPDATE entries
                        SET timestamp = ?, date_str = ?, confidence = ?, image_path = ?, cutout_path = ?,
                            audio_path = ?, audio_evidence = ?, voice_entry = ?, diagnostic_traits = ?,
                            latitude = COALESCE(?, latitude), longitude = COALESCE(?, longitude),
                            user_notes = ?, seen_count = ?
                        WHERE id = ?
                        """,
                        (
                            now,
                            date_str,
                            best_conf,
                            upd_img,
                            upd_cut,
                            upd_aud,
                            upd_ev,
                            upd_voice,
                            upd_traits,
                            latitude,
                            longitude,
                            upd_notes,
                            new_count,
                            int(existing["id"]),
                        ),
                    )
                    conn.commit()
                    dex_no = existing.get("dex_number") or f"#{int(existing['id']):03d}"
                    print(f"📖 Updated Dex {dex_no} - {species_common} ({species_scientific}) [seen ×{new_count}]")
                    return int(existing["id"])

            next_num = len(existing_rows) + 1
            dex_number = f"#{next_num:03d}"
            cursor.execute(
                """
                INSERT INTO entries (
                    dex_number, timestamp, date_str, species_common, species_scientific,
                    category, confidence, image_path, cutout_path, audio_path, audio_evidence,
                    voice_entry, diagnostic_traits, status, latitude, longitude, user_notes, seen_count
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1)
                """,
                (
                    dex_number,
                    now,
                    date_str,
                    species_common,
                    species_scientific,
                    category,
                    confidence,
                    image_path,
                    cutout_path,
                    audio_path,
                    audio_evidence,
                    voice_entry,
                    diagnostic_traits,
                    status,
                    latitude,
                    longitude,
                    user_notes,
                ),
            )
            conn.commit()
            print(f"📖 Logged to Dex: {dex_number} - {species_common} ({species_scientific}) [seen ×1]")
            return int(cursor.lastrowid)

    def get_entry_by_id(self, entry_id: int) -> Optional[Dict[str, Any]]:
        with sqlite3.connect(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            row = conn.execute("SELECT * FROM entries WHERE id = ?", (int(entry_id),)).fetchone()
            return dict(row) if row else None

    def delete_entry(self, entry_id: int) -> None:
        """Deletes a single entry from the Dex journal by primary key id."""
        with sqlite3.connect(self.db_path) as conn:
            conn.execute("DELETE FROM entries WHERE id = ?", (int(entry_id),))
            conn.commit()

    def get_all_entries(self) -> List[Dict[str, Any]]:
        """Retrieves all registered unique species entries from the journal."""
        with sqlite3.connect(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            cursor = conn.cursor()
            cursor.execute("SELECT * FROM entries ORDER BY id ASC")
            return [dict(row) for row in cursor.fetchall()]

    def reset_db(self):
        """Clears all entries from the Dex database."""
        with sqlite3.connect(self.db_path) as conn:
            cursor = conn.cursor()
            cursor.execute("DELETE FROM entries")
            cursor.execute("DELETE FROM sqlite_sequence WHERE name='entries'")
            conn.commit()
            print("🧹 Cleared all entries from Gemmadex database.")
