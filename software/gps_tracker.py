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
GPS and ecological bioregion module for GemmaDex.
Reads NMEA sentences from internal sky-facing UART0 GPS (/dev/ttyAMA0 on Pins 8 & 10),
/dev/serial0, USB u-blox GPS (/dev/ttyACM0), or /dev/ttyUSB0, validates NMEA XOR
checksums, parses both $GPGGA/$GNGGA and $GPRMC/$GNRMC sentences, supports
GEMMADEX_LAT / GEMMADEX_LON environment overrides, and provides sub-continental
bioregion & ecological biome context with Central Park, NYC indoor fallback.
"""

import os
import threading
import time
from typing import Any, Dict, List, Optional, Tuple

# Default indoor fallback: Central Park, NYC (The Ramble / Turtle Pond)
CENTRAL_PARK_LAT = 40.7812
CENTRAL_PARK_LON = -73.9665
CENTRAL_PARK_ALT_M = 28.0
CENTRAL_PARK_FALLBACK_BIOME = "Temperate Broadleaf & Mixed Forest (Nearctic)"

# Sub-continental bioregions: (min_lat, max_lat, min_lon, max_lon, region_name, biome_name)
# Ordered from most specific regional pockets to broader continental zones.
BIOREGIONS: List[Tuple[float, float, float, float, str, str]] = [
    # North America - Sub-regions
    (25.0, 36.5, -106.5, -93.0, "South-Central North America (Texas & Ozark-Ouachita Plateau)", "Subtropical Savanna & Limestone Woodland"),
    (36.0, 49.0, -85.0, -65.0, "Northeastern North America & Atlantic Seaboard", "Eastern Deciduous Woodland & Temperate Broadleaf & Mixed Forest (Nearctic)"),
    (25.0, 36.0, -85.0, -75.0, "Southeastern North America & Coastal Plain", "Southeastern Mixed & Subtropical Forest"),
    (35.0, 49.0, -100.0, -85.0, "Midwestern North America & Great Lakes", "Midwestern Prairie & Oak Savanna"),
    (24.0, 36.0, -118.0, -105.0, "Southwestern North America", "Sonoran & Chihuahuan Desert"),
    (32.0, 60.0, -135.0, -115.0, "Western North America & Pacific Coast", "Pacific Northwest & Sierra Conifer Forest"),
    (30.0, 60.0, -115.0, -100.0, "Interior Western North America & Rocky Mountains", "Great Plains & Rocky Mountain Montane Forest"),
    (15.0, 85.0, -170.0, -50.0, "North America (Nearctic)", "North American Temperate & Boreal Forest"),
    # Europe & Palearctic - Sub-regions
    (49.5, 61.0, -11.0, 2.5, "British Isles & Northwestern Europe", "North Atlantic Temperate Broadleaf & Caledonian Forest"),
    (38.0, 46.0, 36.0, 51.0, "Caucasus Mountains & Black-Caspian Basin", "Caucasian Montane Mixed Forest & Alpine Meadow"),
    (42.0, 44.5, -2.0, 8.0, "Southern France & Mediterranean Provence", "Mediterranean Sclerophyllous Garrigue & Woodland"),
    (42.0, 55.0, -5.0, 19.0, "Western & Central Europe", "European Temperate Broadleaf & Mixed Forest"),
    (35.0, 44.0, -10.0, 36.0, "Mediterranean Basin & Southern Europe", "Mediterranean Sclerophyllous Woodland"),
    (55.0, 72.0, 4.0, 40.0, "Northern Europe & Fennoscandia", "Boreal Taiga & Northern Mixed Forest"),
    (24.0, 36.0, 76.0, 106.0, "Eastern Himalayas & Hengduan Mountains (Southwestern China / Nepal)", "Himalayan Subalpine & Temperate Bamboo Forest"),
    (30.0, 46.0, 128.0, 146.0, "Japanese Archipelago & Northeast Asia", "East Asian Temperate Mixed & Bamboo Forest"),
    (35.0, 80.0, -15.0, 180.0, "Eurasia (Palearctic)", "Palearctic Temperate & Boreal Forest"),
    # Neotropics - Sub-regions & Realm
    (7.0, 18.0, -92.0, -77.0, "Mesoamerica & Central American Isthmus", "Neotropical Montane Cloud & Moist Forest"),
    (-12.0, 5.0, -76.0, -48.0, "Amazon Basin (Neotropical)", "Neotropical Moist & Varzea Flooded Rainforest"),
    (-56.0, -38.0, -76.0, -62.0, "Patagonia & Southern Cone (Neotropical)", "Patagonian Steppe & Subpolar Nothofagus Forest"),
    (-60.0, 24.0, -110.0, -34.0, "Central & South America (Neotropical)", "Neotropical Moist & Montane Forest"),
    # Afrotropics - Sub-regions & Realm
    (-26.5, -11.5, 43.0, 51.0, "Madagascar Highlands & Forests (Afrotropical)", "Malagasy Montane & Humid Rainforest"),
    (-35.0, -31.5, 17.5, 26.0, "Cape Floristic Region, South Africa (Afrotropical)", "Afrotropical Cape Fynbos Shrubland"),
    (-35.0, 20.0, -20.0, 55.0, "Sub-Saharan Africa & Madagascar (Afrotropical)", "Afrotropical Savanna & Rainforest"),
    # Indomalayan - Sub-regions & Realm
    (-5.0, 8.0, 108.0, 120.0, "Borneo & Sundaland (Indomalayan)", "Indomalayan Dipterocarp & Montane Rainforest"),
    (8.0, 21.0, 72.5, 78.5, "Western Ghats & Malabar Coast, India (Indomalayan)", "Indomalayan Tropical Moist Evergreen Forest"),
    (-10.0, 35.0, 60.0, 130.0, "South & Southeast Asia (Indomalayan)", "Indomalayan Tropical Moist Forest"),
    # Australasia - Sub-regions & Realm
    (-48.0, -33.5, 165.0, 179.5, "Aotearoa / New Zealand (Australasian)", "Australasian Podocarp & Beech Temperate Rainforest"),
    (-44.0, -39.5, 143.5, 149.0, "Tasmania (Australasian)", "Australasian Cool Temperate Rainforest & Alpine Moorland"),
    (-50.0, 2.0, 110.0, 180.0, "Australia, New Zealand & New Guinea (Australasian)", "Australasian Eucalypt & Temperate Forest"),
    # Polar & Open Ocean zones
    (-90.0, -60.0, -180.0, 180.0, "Antarctic Polar Plateau", "Antarctic Ice Sheet & Polar Desert"),
    (75.0, 90.0, -180.0, 180.0, "High Arctic Basin", "Arctic Pack Ice & Polar Tundra"),
]


def compute_nmea_checksum(payload: str) -> str:
    """Computes two-hex-digit uppercase XOR checksum over NMEA body between '$' and '*'."""
    body = payload.strip()
    if body.startswith("$"):
        body = body[1:]
    if "*" in body:
        body = body.split("*", 1)[0]
    csum = 0
    for ch in body:
        csum ^= ord(ch)
    return f"{csum:02X}"


def validate_nmea_checksum(sentence: str) -> bool:
    """
    Validates NMEA 0183 `*XX` XOR checksum when `*` is present.
    Sentences without `*` are accepted so minimalist bench test strings still work;
    sentences with `*` and a mismatched or malformed hex suffix are rejected.
    """
    line = (sentence or "").strip()
    if not line.startswith("$"):
        return False
    if "*" not in line:
        return True
    body, star_hex = line[1:].rsplit("*", 1)
    star_hex = star_hex.strip()
    if len(star_hex) < 2:
        return False
    try:
        expected = int(star_hex[:2], 16)
    except ValueError:
        return False
    actual = 0
    for ch in body:
        actual ^= ord(ch)
    return actual == expected


def _parse_nmea_coord(raw_val: str, direction: str) -> Optional[float]:
    """Converts NMEA DDMM.MMMM / DDDMM.MMMM + N/S/E/W hemisphere to signed decimal degrees."""
    if not raw_val or not direction:
        return None
    d = direction.strip().upper()
    if d not in ("N", "S", "E", "W"):
        return None
    try:
        val = float(raw_val)
    except ValueError:
        return None
    if val < 0.0:
        return None
    deg = int(val // 100)
    minutes = val - (deg * 100)
    if minutes < 0.0 or minutes >= 60.0:
        return None
    dec = deg + (minutes / 60.0)
    if d in ("S", "W"):
        dec = -dec
    if d in ("N", "S") and not (-90.0 <= dec <= 90.0):
        return None
    if d in ("E", "W") and not (-180.0 <= dec <= 180.0):
        return None
    return dec


class GemmadexGPS:
    SERIAL_PROBE_ORDER: Tuple[str, ...] = (
        "/dev/ttyAMA0",   # Raspberry Pi 5 UART0 (Pins 8 & 10 internal sky-facing GPS)
        "/dev/serial0",   # Raspberry Pi primary UART symlink
        "/dev/ttyACM0",   # USB u-blox / PA1010D CDC-ACM GPS
        "/dev/ttyUSB0",   # USB UART bridge GPS
    )

    BAUD_PROBE_ORDER: Tuple[int, ...] = (9600, 38400, 115200)

    def __init__(self, port: Optional[str] = None, baudrate: int = 9600, background_poll: bool = True):
        self.port = port
        self.baudrate = baudrate
        self.has_hardware = False
        self.serial_conn = None
        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._reader_thread: Optional[threading.Thread] = None

        # Live UART link diagnostics (verifies TXD/RXD wiring indoors even when 0 sky satellites are visible!)
        self.sentences_rx: int = 0
        self.bytes_rx: int = 0
        self.last_sentence_at: float = 0.0
        self.last_raw_sentence: str = ""

        # Default indoor fallback: Central Park, NYC
        self.latitude: float = CENTRAL_PARK_LAT
        self.longitude: float = CENTRAL_PARK_LON
        self.altitude_m: float = CENTRAL_PARK_ALT_M
        self.satellites: int = 0
        self.hdop: Optional[float] = None
        self.speed_knots: float = 0.0
        self.course_deg: Optional[float] = None
        self.has_fix: bool = False
        self.fix_source: str = "fallback_central_park"

        self._apply_env_overrides()
        self._init_serial(background_poll=background_poll)

    def _apply_env_overrides(self) -> bool:
        """Applies GEMMADEX_LAT / GEMMADEX_LON environment overrides when valid."""
        lat_env = os.environ.get("GEMMADEX_LAT")
        lon_env = os.environ.get("GEMMADEX_LON")
        if lat_env is None or lon_env is None:
            return False
        try:
            lat = float(lat_env.strip())
            lon = float(lon_env.strip())
            if -90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0:
                self.latitude = lat
                self.longitude = lon
                if os.environ.get("GEMMADEX_ALT_M"):
                    self.altitude_m = float(os.environ["GEMMADEX_ALT_M"].strip())
                self.has_fix = True
                self.fix_source = "env_override"
                return True
        except ValueError:
            pass
        return False

    def _init_serial(self, background_poll: bool = True) -> None:
        """Auto-probes Pi 5 UART0 (/dev/ttyAMA0), /dev/serial0, /dev/ttyACM0, and /dev/ttyUSB0 across common NMEA bauds."""
        candidates: List[str] = []
        if self.port:
            candidates.append(self.port)
        env_port = os.environ.get("GEMMADEX_GPS_PORT")
        if env_port and env_port not in candidates:
            candidates.append(env_port)
        for p in self.SERIAL_PROBE_ORDER:
            if p not in candidates:
                candidates.append(p)

        bauds = [self.baudrate] + [b for b in self.BAUD_PROBE_ORDER if b != self.baudrate]
        for p in candidates:
            if p and os.path.exists(p):
                try:
                    import serial
                    # Open cleanly with short non-blocking timeout; auto-detect baud if traffic is actively arriving
                    ser = serial.Serial(p, bauds[0], timeout=0.25)
                    self.serial_conn = ser
                    self.has_hardware = True
                    self.port = p
                    # Quick 180 ms NMEA framing check; if garbage bytes arrive, step through alternate bauds
                    chunk = ser.read(96)
                    if chunk:
                        self.bytes_rx += len(chunk)
                        if b"$" not in chunk:
                            for alt_b in bauds[1:]:
                                ser.baudrate = alt_b
                                ser.reset_input_buffer()
                                time.sleep(0.15)
                                test_c = ser.read(128)
                                if b"$G" in test_c:
                                    self.baudrate = alt_b
                                    chunk = test_c
                                    break
                            else:
                                ser.baudrate = bauds[0]
                        for ln in chunk.decode("ascii", errors="ignore").splitlines():
                            if ln.strip().startswith("$") and self.parse_nmea_sentence(ln.strip()):
                                self.sentences_rx += 1
                                self.last_sentence_at = time.monotonic()
                                self.last_raw_sentence = ln.strip()
                    print(f"🛰️ GPS UART port ready on {p} ({self.baudrate} baud).")
                    if background_poll:
                        self._start_background_reader()
                    return
                except Exception as e:
                    print(f"⚠️ GPS connection failed on {p}: {e}")

        print("ℹ️ Physical GPS not detected on UART/USB. Using Central Park / env geo-prior.")

    def _start_background_reader(self) -> None:
        if self._reader_thread is not None and self._reader_thread.is_alive():
            return
        self._stop_event.clear()

        def _worker():
            while not self._stop_event.is_set() and self.serial_conn is not None:
                try:
                    raw = self.serial_conn.readline()
                except Exception:
                    time.sleep(0.2)
                    continue
                if not raw:
                    continue
                self.bytes_rx += len(raw)
                line = raw.decode("ascii", errors="ignore").strip() if isinstance(raw, bytes) else str(raw).strip()
                if line.startswith("$"):
                    with self._lock:
                        if self.parse_nmea_sentence(line):
                            self.sentences_rx += 1
                            self.last_sentence_at = time.monotonic()
                            self.last_raw_sentence = line

        self._reader_thread = threading.Thread(target=_worker, name="gemmadex-gps-nmea", daemon=True)
        self._reader_thread.start()

    def close(self) -> None:
        self._stop_event.set()
        if self._reader_thread is not None and self._reader_thread.is_alive():
            self._reader_thread.join(timeout=0.3)
        self._reader_thread = None
        if self.serial_conn is not None:
            try:
                self.serial_conn.close()
            except Exception:
                pass
            self.serial_conn = None

    def parse_nmea_sentence(self, raw_line: str) -> bool:
        """
        Parses a single NMEA sentence ($GPGGA/$GNGGA or $GPRMC/$GNRMC).
        Validates `*XX` XOR checksum when present and ignores malformed/empty lines cleanly.
        Returns True if a valid sentence was parsed.
        """
        if not raw_line:
            return False
        line = raw_line.strip()
        if not line.startswith("$"):
            return False
        if not validate_nmea_checksum(line):
            return False

        body = line.split("*", 1)[0]
        parts = body.split(",")
        talker_msg = parts[0].upper()

        # 1. Global Positioning System Fix Data ($GPGGA, $GNGGA, $GLGGA, $GAGGA)
        if talker_msg in ("$GPGGA", "$GNGGA", "$GLGGA", "$GAGGA"):
            if len(parts) < 10:
                return False
            fix_q_str = parts[6].strip()
            try:
                fix_quality = int(fix_q_str) if fix_q_str else 0
            except ValueError:
                return False

            if fix_quality <= 0:
                self.has_fix = False
                return True

            lat = _parse_nmea_coord(parts[2], parts[3])
            lon = _parse_nmea_coord(parts[4], parts[5])
            if lat is None or lon is None:
                return False

            self.latitude = lat
            self.longitude = lon
            if parts[7].strip().isdigit():
                self.satellites = int(parts[7].strip())
            if parts[8].strip():
                try:
                    self.hdop = float(parts[8].strip())
                except ValueError:
                    pass
            if parts[9].strip():
                try:
                    self.altitude_m = float(parts[9].strip())
                except ValueError:
                    pass
            self.has_fix = True
            self.fix_source = "nmea_gga"
            return True

        # 2. Recommended Minimum Navigation Information ($GPRMC, $GNRMC)
        if talker_msg in ("$GPRMC", "$GNRMC"):
            if len(parts) < 8:
                return False
            status = parts[2].strip().upper()
            if status == "V":
                self.has_fix = False
                return True
            if status != "A":
                return False

            lat = _parse_nmea_coord(parts[3], parts[4])
            lon = _parse_nmea_coord(parts[5], parts[6])
            if lat is None or lon is None:
                return False

            self.latitude = lat
            self.longitude = lon
            if len(parts) > 7 and parts[7].strip():
                try:
                    self.speed_knots = float(parts[7].strip())
                except ValueError:
                    pass
            if len(parts) > 8 and parts[8].strip():
                try:
                    self.course_deg = float(parts[8].strip())
                except ValueError:
                    pass
            self.has_fix = True
            self.fix_source = "nmea_rmc"
            return True

        return False

    def feed_nmea_stream(self, stream_text: str) -> Dict[str, Any]:
        """Feeds one or more lines of NMEA sentences and returns current coordinates."""
        for raw_line in (stream_text or "").splitlines():
            self.parse_nmea_sentence(raw_line)
        return self.get_fix_snapshot()

    def get_fix_snapshot(self) -> Dict[str, Any]:
        """Returns current coordinate, fix telemetry, UART link health, region, and biome dictionary."""
        region, biome = self.resolve_bioregion(self.latitude, self.longitude)
        uart_alive = self.sentences_rx > 0 and (time.monotonic() - self.last_sentence_at) < 10.0
        return {
            "latitude": round(self.latitude, 5),
            "longitude": round(self.longitude, 5),
            "altitude_m": round(float(self.altitude_m), 2),
            "satellites": self.satellites,
            "hdop": self.hdop,
            "speed_knots": round(float(self.speed_knots), 2),
            "course_deg": self.course_deg,
            "has_fix": self.has_fix,
            "fix_source": self.fix_source,
            "uart_streaming": uart_alive,
            "sentences_rx": self.sentences_rx,
            "bytes_rx": self.bytes_rx,
            "region": region,
            "biome": f"{region} — {biome}",
        }

    def read_coordinates(self, max_lines: int = 12) -> Dict[str, Any]:
        """Reads available NMEA sentences from serial/stream or returns env/Central Park fallback."""
        self._apply_env_overrides()
        if self.has_hardware and self.serial_conn:
            for _ in range(max(1, int(max_lines))):
                try:
                    raw = self.serial_conn.readline()
                except Exception:
                    break
                if not raw:
                    break
                if isinstance(raw, bytes):
                    line = raw.decode("ascii", errors="replace").strip()
                else:
                    line = str(raw).strip()
                if not line:
                    continue
                self.parse_nmea_sentence(line)

        return self.get_fix_snapshot()

    def resolve_bioregion(self, lat: float, lon: float) -> Tuple[str, str]:
        """Maps (lat, lon) to (sub-continental region, ecological biome)."""
        for min_lat, max_lat, min_lon, max_lon, region, biome in BIOREGIONS:
            if min_lat <= lat <= max_lat and min_lon <= lon <= max_lon:
                return region, biome
        hemisphere_ns = "Northern" if lat >= 0 else "Southern"
        hemisphere_ew = "Eastern" if lon >= 0 else "Western"
        return f"{hemisphere_ns} {hemisphere_ew} Hemisphere (Pelagic / Remote)", "Open Ocean & Pelagic Ecosystem"

    def identify_biome(self, lat: float, lon: float) -> str:
        """Determines regional ecological biome & sub-continental region based on GPS coordinates."""
        region, biome = self.resolve_bioregion(lat, lon)
        return f"{region} — {biome}"
