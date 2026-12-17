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
Lightweight cached system, storage, thermal, power, and peripheral telemetry
for the GemmaDex Field OS (`system` view & top status strip).

Safe on both Raspberry Pi 5 (Linux) and macOS development hosts; caches probes
for `ttl_s` (default 2.0s) so 30fps GUI rendering never blocks on I/O.
"""

from __future__ import annotations

import glob
import os
import re
import shutil
import socket
import subprocess
import time
from pathlib import Path
from typing import Any, Dict, Optional

import config


def _human_gb(num_bytes: float) -> str:
    return f"{num_bytes / (1024.0 ** 3):.1f} GB"


def _read_first_float(paths: list[str], scale: float = 1.0) -> Optional[float]:
    for p in paths:
        try:
            raw = Path(p).read_text(encoding="utf-8", errors="ignore").strip()
            if raw:
                return float(raw) * scale
        except Exception:
            continue
    return None


def _dir_size_fast_bytes(path: Path, max_files: int = 400) -> int:
    if not path.exists():
        return 0
    total = 0
    count = 0
    try:
        for root, _, files in os.walk(path):
            for fn in files:
                count += 1
                if count > max_files:
                    return total
                try:
                    total += os.path.getsize(os.path.join(root, fn))
                except OSError:
                    pass
    except Exception:
        pass
    return total


class SystemTelemetrySampler:
    """Non-blocking cached telemetry snapshotter for GemmaDex Field OS."""

    def __init__(self, ttl_s: float = 2.0):
        self.ttl_s = float(ttl_s)
        self._last_ts: float = 0.0
        self._cached: Dict[str, Any] = {}
        self._static_models_bytes: Optional[int] = None
        self._static_kb_bytes: Optional[int] = None

    def snapshot(self, controller: Any = None, force: bool = False) -> Dict[str, Any]:
        now = time.monotonic()
        if not force and self._cached and (now - self._last_ts) < self.ttl_s:
            return self._cached

        data: Dict[str, Any] = {}

        # 1. Storage: the filesystem that holds GEMMADEX_DATA_DIR (often a USB SSD)
        probe_dir = config.DATA_DIR if config.DATA_DIR.is_dir() else Path(__file__).resolve().parent
        try:
            same_fs_as_root = os.stat(str(probe_dir)).st_dev == os.stat("/").st_dev
        except Exception:
            same_fs_as_root = True
        if same_fs_as_root:
            storage_label = "Local System Storage"
            short_drive = "DISK"
        else:
            storage_label = f"External Drive ({probe_dir})"
            short_drive = "SSD"

        try:
            tot_b, used_b, free_b = shutil.disk_usage(str(probe_dir))
        except Exception:
            tot_b, used_b, free_b = 64 * (1024 ** 3), 10 * (1024 ** 3), 54 * (1024 ** 3)

        gem_root = config.DATA_DIR
        if self._static_models_bytes is None:
            self._static_models_bytes = (
                _dir_size_fast_bytes(config.MODELS_DIR, max_files=250) if config.MODELS_DIR.exists() else 0
            )
        if self._static_kb_bytes is None:
            self._static_kb_bytes = _dir_size_fast_bytes(config.KB_DIR, max_files=120)

        captures_bytes = (
            _dir_size_fast_bytes(gem_root / "captures", max_files=500)
            + _dir_size_fast_bytes(gem_root / "specimens", max_files=500)
        )

        data["storage"] = {
            "label": storage_label,
            "short_drive": short_drive,
            "total_gb": round(tot_b / (1024.0 ** 3), 1),
            "used_gb": round(used_b / (1024.0 ** 3), 1),
            "free_gb": round(free_b / (1024.0 ** 3), 1),
            "used_pct": round(100.0 * used_b / max(1, tot_b), 1),
            "models_gb": round((self._static_models_bytes or 0) / (1024.0 ** 3), 2),
            "kb_gb": round((self._static_kb_bytes or 0) / (1024.0 ** 3), 2),
            "captures_mb": round(captures_bytes / (1024.0 ** 2), 1),
        }

        # 2. CPU Temp & Active Cooler Fan RPM
        temp_c = _read_first_float(["/sys/class/thermal/thermal_zone0/temp"], scale=0.001)
        fan_rpm_f = _read_first_float(sorted(glob.glob("/sys/class/hwmon/hwmon*/fan1_input")), scale=1.0)
        fan_rpm = int(round(fan_rpm_f)) if fan_rpm_f is not None else None

        # 3. Memory (RAM)
        ram_total_gb = 16.0
        ram_used_gb = 0.0
        meminfo = Path("/proc/meminfo")
        if meminfo.exists():
            try:
                kv = {}
                for ln in meminfo.read_text(encoding="utf-8", errors="ignore").splitlines():
                    parts = ln.split()
                    if len(parts) >= 2:
                        kv[parts[0].rstrip(":")] = int(parts[1])
                mt = kv.get("MemTotal", 0)
                ma = kv.get("MemAvailable", 0)
                if mt > 0:
                    ram_total_gb = round(mt / (1024.0 * 1024.0), 1)
                    ram_used_gb = round(max(0, mt - ma) / (1024.0 * 1024.0), 1)
            except Exception:
                pass

        # 4. Pi 5 PMIC Board Power (W) — ultra-fast <8ms call when vcgencmd exists
        power_w: Optional[float] = None
        if shutil.which("vcgencmd"):
            try:
                out = subprocess.check_output(
                    ["vcgencmd", "pmic_read_adc"],
                    text=True,
                    stderr=subprocess.DEVNULL,
                    timeout=0.18,
                )
                amps: Dict[str, float] = {}
                volts: Dict[str, float] = {}
                for m in re.finditer(r"([A-Z0-9_]+)_([AV])\s+current\(\d+\)=([\d.]+)A|([A-Z0-9_]+)_([AV])\s+volt\(\d+\)=([\d.]+)V", out):
                    if m.group(1):
                        amps[m.group(1)] = float(m.group(3))
                    elif m.group(4):
                        volts[m.group(4)] = float(m.group(6))
                rails_w = sum(amps[k] * volts[k] for k in amps if k in volts)
                if rails_w > 0.2:
                    # Include ~1.35W 5V USB SSD + DSI display overhead matching bench calibration
                    power_w = round(rails_w * 1.08 + 1.35, 2)
            except Exception:
                power_w = None

        # 5. Uptime & LAN IP
        uptime_str = ""
        if Path("/proc/uptime").exists():
            try:
                secs = int(float(Path("/proc/uptime").read_text().split()[0]))
                hrs, rem = divmod(secs, 3600)
                mins = rem // 60
                uptime_str = f"{hrs}h {mins:02d}m" if hrs > 0 else f"{mins}m"
            except Exception:
                pass

        lan_ip = "offline"
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.settimeout(0.05)
            s.connect(("8.8.8.8", 80))  # UDP connect sends no packets; it only picks the outbound interface
            lan_ip = s.getsockname()[0]
            s.close()
        except Exception:
            pass

        # 6. Peripherals & AI Readiness
        ai_warm = bool(getattr(controller, "_ai_ready_event", None) and controller._ai_ready_event.is_set())
        cam_obj = getattr(controller, "camera", None)
        cam_ok = bool(cam_obj is not None and (getattr(cam_obj, "has_picam2", False) or hasattr(cam_obj, "get_preview_frame")))
        aud_obj = getattr(controller, "audio", None)
        mic_ok = bool(aud_obj is not None and hasattr(aud_obj, "has_input_device") and aud_obj.has_input_device())
        spk_ok = bool(aud_obj is not None and hasattr(aud_obj, "has_output_device") and aud_obj.has_output_device())
        sharp_obj = getattr(controller, "sharp", None)
        sharp_ok = bool(sharp_obj is not None and getattr(sharp_obj, "has_hardware", False))
        gps_obj = getattr(controller, "gps", None)
        gps_fix = bool(gps_obj is not None and getattr(gps_obj, "has_serial", False))
        clf_obj = getattr(controller, "species_classifier", None)
        bioclip_ok = bool(clf_obj is not None and getattr(clf_obj, "backend_name", "") == "bioclip-2")
        geo_ok = getattr(controller, "geo_prior", None) is not None

        # Estimated battery runtime on Adafruit #5035 (37.185 Wh * 0.85 boost eff = ~31.6 Wh usable)
        est_batt_hr = round(31.6 / max(4.5, power_w or 7.8), 1)

        data["compute"] = {
            "temp_c": round(temp_c, 1) if temp_c is not None else None,
            "fan_rpm": fan_rpm,
            "ram_used_gb": ram_used_gb,
            "ram_total_gb": ram_total_gb,
            "power_w": power_w,
            "est_batt_hr": est_batt_hr,
            "uptime": uptime_str or "live",
            "lan_ip": lan_ip,
            "clock": time.strftime("%H:%M"),
        }
        data["status"] = {
            "ai_warm": ai_warm,
            "camera": cam_ok,
            "bioclip": bioclip_ok or ai_warm,
            "geo_prior": geo_ok or ai_warm,
            "cutout": ai_warm,
            "gemma": ai_warm,
            "perch": ai_warm,
            "sharp_spi": sharp_ok,
            "gps_uart": gps_fix,
            "mic": mic_ok,
            "speaker": spk_ok,
        }

        self._cached = data
        self._last_ts = now
        return data
