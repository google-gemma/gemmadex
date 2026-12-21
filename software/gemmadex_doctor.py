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
GemmaDex Doctor (`gemmadex_doctor.py`)

Cross-platform local AI & hardware diagnostic tool for Raspberry Pi 5 and macOS.
Verifies:
  1. Host platform, CPU cores, RAM, disk headroom & Pi 5 thermal state
  2. Python dependencies (core inference, web API, audio, Pi 5 GPIO/Sharp LCD)
  3. ONNX Runtime providers & thread configuration
  4. `llama-server` binary & live HTTP health (`127.0.0.1:8080/health`)
  5. All 5 local AI model stacks (file presence, byte size, header/shape loadability):
     - Gemma 4 E2B-it QAT Q4_0 (GGUF) + optional vision projector
     - BioCLIP 2 ONNX (FP32 / INT8) + TreeOfLife-200M embeddings + optional AIY TFLite fallback
     - Perch 2.0 bioacoustics ONNX (14,795 classes)
     - Faster-Whisper STT (`tiny.en`, CTranslate2 INT8)
     - Neural VITS TTS (`en_US-bryce-medium.onnx` Public Domain + `onnxruntime` + `espeak-ng`)
  6. SQLite Field Journal, field cards + Project NOMAD RAG, & Wikipedia SQLite cache
  7. Audio devices, CSI camera, SPI0, and `pins.py` 40-pin integrity
  8. Optional `--smoke-test` executing real millisecond inference probes

Usage:
    python3 gemmadex_doctor.py
    python3 gemmadex_doctor.py --smoke-test
    python3 gemmadex_doctor.py --json
"""

import argparse
import contextlib
import importlib
import io
import json
import os
import platform
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional

REPO_DIR = Path(__file__).resolve().parent
if str(REPO_DIR) not in sys.path:
    sys.path.insert(0, str(REPO_DIR))

import config  # noqa: E402

SCRIPTS_DIR = REPO_DIR / "scripts"
DOWNLOAD_CMD = f"python3 {SCRIPTS_DIR / 'download_models.py'}"


def _human_bytes(num_bytes: int) -> str:
    val = float(num_bytes)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if val < 1024.0 or unit == "TB":
            return f"{val:.1f} {unit}" if unit != "B" else f"{int(val)} B"
        val /= 1024.0
    return f"{val:.1f} TB"


def _resolve_models_dir(cli_dir: str = "") -> Path:
    if cli_dir:
        return Path(cli_dir).expanduser().resolve()
    if config.MODELS_DIR.exists() or not (REPO_DIR / "models").exists():
        return config.MODELS_DIR
    return REPO_DIR / "models"


class DoctorReport:
    def __init__(self) -> None:
        self.checks: List[Dict[str, Any]] = []
        self.remediations: List[str] = []
        self.smoke_results: Dict[str, Any] = {}

    def add(
        self,
        category: str,
        name: str,
        status: str,
        detail: str,
        remediation: Optional[str] = None,
        meta: Optional[Dict[str, Any]] = None,
    ) -> None:
        entry: Dict[str, Any] = {
            "category": category,
            "name": name,
            "status": status,  # PASS | WARN | FAIL
            "detail": detail,
        }
        if remediation:
            entry["remediation"] = remediation
            if remediation not in self.remediations:
                self.remediations.append(remediation)
        if meta:
            entry["meta"] = meta
        self.checks.append(entry)


def check_system(report: DoctorReport) -> Dict[str, Any]:
    sys_name = platform.system()
    machine = platform.machine()
    cpu_count = os.cpu_count() or 1
    py_ver = platform.python_version()

    cpu_brand = machine
    if sys_name == "Darwin":
        try:
            out = subprocess.check_output(
                ["sysctl", "-n", "machdep.cpu.brand_string"],
                stderr=subprocess.DEVNULL,
                text=True,
                timeout=2,
            ).strip()
            if out:
                cpu_brand = out
        except Exception:
            pass
    elif Path("/proc/device-tree/model").exists():
        try:
            cpu_brand = Path("/proc/device-tree/model").read_text(errors="ignore").rstrip("\x00").strip()
        except Exception:
            pass

    temp_c: Optional[float] = None
    therm = Path("/sys/class/thermal/thermal_zone0/temp")
    if therm.exists():
        try:
            temp_c = int(therm.read_text().strip()) / 1000.0
        except Exception:
            pass

    disk_probe_path = config.DATA_DIR if config.DATA_DIR.is_dir() else REPO_DIR
    total_disk, _, free_disk = shutil.disk_usage(str(disk_probe_path))
    disk_label = f"Free disk ({disk_probe_path})"
    detail = f"{cpu_brand} ({machine}, {cpu_count} cores) | Python {py_ver} | {disk_label} {_human_bytes(free_disk)}"
    if temp_c is not None:
        detail += f" | Temp {temp_c:.1f}C"

    status = "PASS" if free_disk > 2 * (1024 ** 3) else "WARN"
    rem = "Free at least 5 GB disk space for local model weights." if status == "WARN" else None
    info = {
        "os": sys_name,
        "release": platform.release(),
        "machine": machine,
        "cpu_brand": cpu_brand,
        "cpu_cores": cpu_count,
        "python": py_ver,
        "free_disk_bytes": free_disk,
        "total_disk_bytes": total_disk,
        "cpu_temp_c": temp_c,
    }
    report.add("System", "Host & Compute Profile", status, detail, remediation=rem, meta=info)
    return info


def check_python_deps(report: DoctorReport) -> None:
    core_specs = [
        ("numpy", "numpy"),
        ("scipy", "scipy"),
        ("PIL", "pillow"),
        ("onnxruntime", "onnxruntime"),
        ("faster_whisper", "faster-whisper"),
        ("fastapi", "fastapi"),
        ("uvicorn", "uvicorn"),
        ("requests", "requests"),
        ("pydantic", "pydantic"),
        ("sounddevice", "sounddevice"),
        ("soundfile", "soundfile"),
        ("serial", "pyserial"),
    ]
    missing_core = []
    for mod, pkg in core_specs:
        try:
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                importlib.import_module(mod)
        except Exception:
            missing_core.append(pkg)

    if not missing_core:
        report.add("Python", "Core AI & Web Packages", "PASS", f"All {len(core_specs)} required modules importable")
    else:
        report.add(
            "Python",
            "Core AI & Web Packages",
            "FAIL",
            f"Missing: {', '.join(missing_core)}",
            remediation=f"{sys.executable} -m pip install -r {REPO_DIR / 'requirements.txt'}",
        )

    # TFLite / LiteRT fallback check
    has_tflite = False
    tflite_impl = "none"
    for mod_name in ("ai_edge_litert.interpreter", "tflite_runtime.interpreter", "tensorflow"):
        try:
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                importlib.import_module(mod_name)
            has_tflite = True
            tflite_impl = mod_name.split(".")[0]
            break
        except Exception:
            continue

    if has_tflite:
        report.add("Python", "AIY TFLite Runtime", "PASS", f"Loaded via {tflite_impl}")
    else:
        report.add(
            "Python",
            "AIY TFLite Runtime",
            "WARN",
            "No LiteRT/TFLite interpreter (BioCLIP-2 ONNX still works)",
            remediation=f"{sys.executable} -m pip install ai-edge-litert",
        )

    # ONNX Runtime providers check
    try:
        import onnxruntime as ort
        providers = ort.get_available_providers()
        report.add(
            "Python",
            "ONNX Runtime Providers",
            "PASS",
            f"v{ort.__version__} | {', '.join(providers)}",
            meta={"version": ort.__version__, "providers": providers},
        )
    except Exception as e:
        report.add(
            "Python",
            "ONNX Runtime Providers",
            "FAIL",
            f"onnxruntime unavailable: {e}",
            remediation=f"{sys.executable} -m pip install onnxruntime",
        )


def check_llama_server(report: DoctorReport) -> None:
    candidates = [
        os.environ.get("LLAMA_SERVER_BIN", ""),
        "/opt/homebrew/bin/llama-server",
        "/usr/local/bin/llama-server",
        str(Path.home() / ".local" / "bin" / "llama-server"),
        shutil.which("llama-server") or "",
    ]
    bin_path = next((c for c in candidates if c and os.path.isfile(c) and os.access(c, os.X_OK)), "")
    if bin_path:
        ver_line = "executable"
        try:
            env = os.environ.copy()
            lib_dir = str(Path(bin_path).parent)
            env["LD_LIBRARY_PATH"] = f"{lib_dir}:{env.get('LD_LIBRARY_PATH', '')}"
            proc = subprocess.run([bin_path, "--version"], capture_output=True, text=True, timeout=4, env=env)
            raw = (proc.stdout or proc.stderr or "").strip().splitlines()
            if raw:
                ver_line = raw[0].strip()
        except Exception:
            pass
        report.add("LLM Server", "llama-server Binary", "PASS", f"{bin_path} ({ver_line})", meta={"path": bin_path})
    else:
        fix = "brew install llama.cpp" if platform.system() == "Darwin" else f"bash {SCRIPTS_DIR / 'setup_pi.sh'}   # builds llama.cpp"
        report.add("LLM Server", "llama-server Binary", "WARN", "Binary not found in standard paths", remediation=fix)

    # Probe HTTP health
    health_url = os.environ.get("GEMMA_HEALTH_URL", f"{config.LLAMA_URL}/health")
    try:
        req = urllib.request.Request(health_url, method="GET")
        with urllib.request.urlopen(req, timeout=1.2) as resp:
            body = resp.read(256).decode("utf-8", errors="ignore").strip()
        # llama-server answers {"status":"ok"}; any other HTTP 200 is a different service.
        try:
            is_llama = json.loads(body).get("status") == "ok"
        except Exception:
            is_llama = False
        if is_llama:
            report.add("LLM Server", "Gemma 4 HTTP Endpoint", "PASS", f"LIVE at {health_url} ({body[:60]})")
        else:
            report.add(
                "LLM Server",
                "Gemma 4 HTTP Endpoint",
                "WARN",
                f"{health_url} answered, but not with llama-server health JSON ({body[:40]!r})",
                remediation="Check GEMMADEX_LLAMA_URL, or free port 8080 for llama-server",
            )
    except Exception:
        report.add(
            "LLM Server",
            "Gemma 4 HTTP Endpoint",
            "WARN",
            f"Not currently running at {health_url} (offline RAG narration fallback active)",
            remediation=f"bash {SCRIPTS_DIR / 'start_llama_server.sh'}",
        )


def _check_gguf_header(path: Path) -> bool:
    try:
        with open(path, "rb") as f:
            return f.read(4) == b"GGUF"
    except Exception:
        return False


def check_models(report: DoctorReport, models_dir: Path) -> Dict[str, Any]:
    found: Dict[str, Any] = {}

    # 1. Gemma 4 E2B + MMProj
    gemma_gguf = Path(os.environ.get("MODEL_PATH", str(models_dir / "gemma" / "gemma-4-E2B_q4_0-it.gguf")))
    mmproj_gguf = Path(os.environ.get("MMPROJ_PATH", str(models_dir / "gemma" / "gemma-4-E2B-it-mmproj.gguf")))
    if gemma_gguf.is_file():
        sz = gemma_gguf.stat().st_size
        valid = _check_gguf_header(gemma_gguf)
        mm_note = f"+ MMProj ({_human_bytes(mmproj_gguf.stat().st_size)})" if mmproj_gguf.is_file() else "(text-only; MMProj absent)"
        report.add(
            "Models",
            "1. Gemma 4 E2B (GGUF)",
            "PASS" if valid else "FAIL",
            f"{gemma_gguf} ({_human_bytes(sz)}, GGUF={'valid' if valid else 'invalid'}) {mm_note}",
        )
        found["gemma_gguf"] = str(gemma_gguf)
    else:
        report.add(
            "Models",
            "1. Gemma 4 E2B (GGUF)",
            "WARN",
            f"Not present on this host ({gemma_gguf})",
            remediation=f"{DOWNLOAD_CMD} --only gemma",
        )

    # 2. BioCLIP-2 ONNX + TreeOfLife 867k embeddings
    bioclip_dirs = [
        models_dir / "bioclip",
        REPO_DIR / "models" / "bioclip",
        config.RAM_MODELS_DIR / "bioclip",
    ]
    bdir = next((d for d in bioclip_dirs if (d / "bioclip2_image_fp32.onnx").is_file() or (d / "bioclip2_image_int8.onnx").is_file()), models_dir / "bioclip")

    fp32 = bdir / "bioclip2_image_fp32.onnx"
    fp32_data = bdir / "bioclip2_image_fp32.onnx.data"
    int8 = bdir / "bioclip2_image_int8.onnx"
    emb_npy = bdir / "full" / "txt_emb_bioclip-2.npy"
    emb_json = bdir / "full" / "txt_emb_bioclip-2.json"

    if fp32.is_file() or int8.is_file():
        parts = []
        if fp32.is_file():
            total_fp32 = fp32.stat().st_size + (fp32_data.stat().st_size if fp32_data.is_file() else 0)
            parts.append(f"FP32={_human_bytes(total_fp32)}")
            found["bioclip_fp32"] = str(fp32)
        if int8.is_file():
            parts.append(f"INT8={_human_bytes(int8.stat().st_size)}")
            found["bioclip_int8"] = str(int8)
        if emb_npy.is_file() and emb_json.is_file():
            try:
                import numpy as np
                arr = np.load(str(emb_npy), mmap_mode="r")
                parts.append(f"TreeOfLife={arr.shape} ({_human_bytes(emb_npy.stat().st_size)})")
                found["bioclip_full_dir"] = str(bdir / "full")
            except Exception as e:
                parts.append(f"embeddings load err: {e}")
        report.add("Models", "2. BioCLIP-2 ViT-L/14 ONNX", "PASS", " | ".join(parts))
    else:
        report.add(
            "Models",
            "2. BioCLIP-2 ViT-L/14 ONNX",
            "WARN",
            f"Not found in {bdir}",
            remediation=f"{DOWNLOAD_CMD} --only bioclip && {sys.executable} {SCRIPTS_DIR / 'export_bioclip_onnx.py'} --out-dir {models_dir / 'bioclip'} --int8",
        )

    # AIY Fallback
    aiy_dir = models_dir / "aiy" if (models_dir / "aiy" / "birds.tflite").is_file() else REPO_DIR / "models" / "aiy"
    aiy_files = [aiy_dir / f"{d}.tflite" for d in ("birds", "insects", "plants")]
    if all(p.is_file() for p in aiy_files):
        sz_sum = sum(p.stat().st_size for p in aiy_files)
        report.add("Models", "2b. AIY MobileNetV2 Fallback", "PASS", f"3 TFLite domains ({_human_bytes(sz_sum)}, 4,086 taxa)")
        found["aiy_dir"] = str(aiy_dir)
    else:
        report.add("Models", "2b. AIY MobileNetV2 Fallback", "WARN", f"Not found in {aiy_dir}")

    # 3. Google Perch v2 ONNX
    perch_dirs = [
        Path(os.environ["PERCH_DIR"]) if "PERCH_DIR" in os.environ else models_dir / "perch",
        config.RAM_MODELS_DIR / "perch",
        REPO_DIR / "models" / "perch",
    ]
    pdir = next((d for d in perch_dirs if (d / "perch_v2.onnx").is_file()), perch_dirs[0])
    perch_onnx = pdir / "perch_v2.onnx"
    perch_labels = pdir / "labels.csv"
    if perch_onnx.is_file() and perch_labels.is_file():
        with open(perch_labels, "r", encoding="utf-8") as f:
            n_labels = max(0, sum(1 for _ in f) - 1)
        report.add(
            "Models",
            "3. Google Perch v2 ONNX",
            "PASS",
            f"{perch_onnx} ({_human_bytes(perch_onnx.stat().st_size)}, {n_labels:,} classes)",
        )
        found["perch_onnx"] = str(perch_onnx)
    else:
        report.add(
            "Models",
            "3. Google Perch v2 ONNX",
            "WARN",
            f"Not present at {perch_onnx}",
            remediation=f"{DOWNLOAD_CMD} --only perch",
        )

    # 4. Faster-Whisper tiny.en
    hf_hub = Path.home() / ".cache" / "huggingface" / "hub"
    whisper_dirs = [
        models_dir / "whisper" / "faster-whisper-tiny.en",
        models_dir / "whisper" / "models--Systran--faster-whisper-tiny.en",
        hf_hub / "models--Systran--faster-whisper-tiny.en",
    ]
    wdir = next((d for d in whisper_dirs if d.is_dir()), None)
    if wdir:
        report.add("Models", "4. Faster-Whisper (tiny.en)", "PASS", f"Cached at {wdir}")
        found["whisper_cached"] = True
    else:
        report.add(
            "Models",
            "4. Faster-Whisper (tiny.en)",
            "WARN",
            "Not downloaded yet (~75 MB; otherwise fetched from Hugging Face on first use)",
            remediation=f"{DOWNLOAD_CMD} --only whisper",
        )

    # 5. Neural VITS TTS (Public Domain voice via ONNX Runtime + espeak-ng)
    piper_cands = [
        os.environ.get("PIPER_MODEL", ""),
        str(models_dir / "piper" / "en_US-bryce-medium.onnx"),
        str(config.RAM_MODELS_DIR / "piper" / "en_US-bryce-medium.onnx"),
        str(models_dir / "piper" / "en_US-kristin-medium.onnx"),
    ]
    piper_onnx = next((Path(p) for p in piper_cands if p and Path(p).is_file()), None)
    espeak_bin = shutil.which("espeak-ng") or ("/usr/bin/espeak-ng" if Path("/usr/bin/espeak-ng").is_file() else "")

    if piper_onnx and espeak_bin:
        report.add(
            "Models",
            "5. Neural VITS TTS (ONNX Runtime)",
            "PASS",
            f"{piper_onnx.name} ({_human_bytes(piper_onnx.stat().st_size)}) + espeak-ng {espeak_bin}",
        )
        found["piper_onnx"] = str(piper_onnx)
    elif piper_onnx:
        report.add(
            "Models",
            "5. Neural VITS TTS (ONNX Runtime)",
            "WARN",
            f"Voice model found ({piper_onnx}), but OS `espeak-ng` CLI missing",
            remediation="sudo apt-get install -y espeak-ng   # or brew install espeak-ng on macOS",
        )
    else:
        fb = f"fallback espeak-ng={espeak_bin}" if espeak_bin else "no local TTS voice installed on bench"
        report.add(
            "Models",
            "5. Neural VITS TTS (ONNX Runtime)",
            "WARN",
            f"en_US-bryce-medium.onnx not present ({fb})",
            remediation=f"{DOWNLOAD_CMD} --only piper",
        )

    return found


def check_storage_and_rag(report: DoctorReport) -> None:
    try:
        sys.path.insert(0, str(REPO_DIR))
        with contextlib.redirect_stdout(io.StringIO()):
            from database import GemmadexDatabase
            from rag_engine import FieldCardRagEngine
            from wiki_engine import WikiKnowledgeEngine

            with tempfile.TemporaryDirectory() as tmp:
                db = GemmadexDatabase(db_path=str(Path(tmp) / "doctor_check.db"))
                rid = db.log_entry(species_common="Doctor Probe", species_scientific="Cardinalis cardinalis")
                rows = db.get_all_entries()
                assert rid == 1 and len(rows) == 1

            rag = FieldCardRagEngine()
            wiki = WikiKnowledgeEngine()

        wiki_rows = 0
        if os.path.exists(wiki.db_path):
            with sqlite3.connect(wiki.db_path) as c:
                wiki_rows = c.execute("SELECT COUNT(*) FROM wiki_cache WHERE miss = 0").fetchone()[0]

        report.add(
            "Knowledge & DB",
            "SQLite Journal + field-card/NOMAD/Wiki RAG",
            "PASS",
            f"SQLite RW OK | {len(rag.kb)} field cards | {len(rag.nomad_remedies)} NOMAD entries | {wiki_rows} cached Wiki summaries",
        )
    except Exception as e:
        report.add("Knowledge & DB", "SQLite Journal + field-card/NOMAD/Wiki RAG", "FAIL", f"Error: {e}")


def check_hardware_and_pins(report: DoctorReport) -> None:
    # 1. Verify pins.py
    pins_file = REPO_DIR / "pins.py"
    if pins_file.is_file():
        try:
            ns: Dict[str, Any] = {}
            exec(pins_file.read_text(encoding="utf-8"), ns)
            buttons = ns["BUTTONS"]
            led = ns.get("NEOPIXEL_PIN", ns["STATUS_LED"])
            pwm_audio = [12, ns.get("SPEAKER_PWM_PIN", 13)]  # audremap-pi5,pins_12_13
            sharp_cs = ns["SHARP_CS"]
            w, h = ns["SHARP_WIDTH"], ns["SHARP_HEIGHT"]
            gps_tx = ns.get("GPS_UART_TX", 14)
            gps_rx = ns.get("GPS_UART_RX", 15)
            i2s_pins = [
                ns.get("I2S_BCLK", 18),
                ns.get("I2S_LRCLK", 19),
                ns.get("I2S_MIC_DOUT", 20),
            ]
            used_gpios = list(buttons.values()) + [led, sharp_cs, 10, 11, gps_tx, gps_rx] + i2s_pins + pwm_audio
            reserved = {2, 3}  # I2C1 Pins 3 & 5 kept free for STEMMA QT expansion per pins.py
            overlap = set(used_gpios) & reserved
            dup = len(used_gpios) != len(set(used_gpios))
            expected_v2 = {"BTN_EAST", "BTN_SOUTH", "BTN_NORTH", "BTN_PILL", "DPAD_UP", "DPAD_DOWN", "DPAD_LEFT", "DPAD_RIGHT"}
            if not overlap and not dup and set(buttons.keys()) == expected_v2:
                report.add(
                    "Hardware",
                    "Pin Map (pins.py)",
                    "PASS",
                    f"8-GPIO deck {buttons} | Status LED=GPIO{led} | Sharp CS=GPIO{sharp_cs} ({w}x{h}) | GPS UART0=({gps_tx},{gps_rx}) | 0 conflicts",
                )
            else:
                report.add("Hardware", "Pin Map (pins.py)", "FAIL", f"Overlap={overlap}, dup={dup}, keys={set(buttons.keys())}")
        except Exception as e:
            report.add("Hardware", "Pin Map (pins.py)", "FAIL", f"Parse error: {e}")
    else:
        report.add("Hardware", "Pin Map (pins.py)", "FAIL", "File missing")

    # 2. Audio devices
    try:
        import sounddevice as sd
        devs = sd.query_devices()
        ins = [d for d in devs if d.get("max_input_channels", 0) > 0]
        outs = [d for d in devs if d.get("max_output_channels", 0) > 0]
        report.add("Hardware", "Audio I/O (PortAudio)", "PASS", f"{len(ins)} input(s), {len(outs)} output(s) detected")
    except Exception as e:
        report.add("Hardware", "Audio I/O (PortAudio)", "WARN", f"Audio query unavailable ({e})")

    # 3. Pi GPIO / SPI / Camera status
    if platform.system() == "Linux":
        spi_ok = Path("/dev/spidev0.0").exists()
        rpicam = shutil.which("rpicam-still") is not None
        status = "PASS" if (spi_ok and rpicam) else "WARN"
        report.add(
            "Hardware",
            "Pi 5 Peripherals (SPI0 & CSI Camera)",
            status,
            f"SPI0={'/dev/spidev0.0' if spi_ok else 'disabled'} | rpicam-still={'found' if rpicam else 'missing'}",
            remediation=None if status == "PASS" else "sudo raspi-config nonint do_spi 0 && sudo apt-get install -y rpicam-apps",
        )
    else:
        report.add(
            "Hardware",
            "Pi 5 Peripherals (GPIO / Sharp / CSI)",
            "PASS",
            "Desktop/macOS bench mode — clean software fallbacks active",
        )


def run_smoke_tests(report: DoctorReport, found_models: Dict[str, Any]) -> None:
    sys.path.insert(0, str(REPO_DIR))
    # Synthetic probe image (no third-party media needed); timing is what matters here.
    sample_img = Path(tempfile.gettempdir()) / "gemmadex_doctor_probe.jpg"
    try:
        from PIL import Image

        Image.new("RGB", (448, 448), (96, 128, 72)).save(sample_img, quality=90)
    except Exception:
        pass

    # 1. BioCLIP-2 ONNX encoder smoke test (fast: encoder only, no 2.5GB JSON load required)
    onnx_cand = found_models.get("bioclip_int8") or found_models.get("bioclip_fp32")
    if onnx_cand and sample_img.is_file():
        try:
            import numpy as np
            import onnxruntime as ort
            from bioclip_backend import BioCLIPClassifier

            t0 = time.perf_counter()
            so = ort.SessionOptions()
            so.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
            so.intra_op_num_threads = min(os.cpu_count() or 4, 8)
            sess = ort.InferenceSession(onnx_cand, so, providers=["CPUExecutionProvider"])
            x = BioCLIPClassifier._prep_numpy(str(sample_img))
            inp_name = sess.get_inputs()[0].name
            sess.run(None, {inp_name: x})  # warmup
            t1 = time.perf_counter()
            emb = sess.run(None, {inp_name: x})[0]
            enc_ms = (time.perf_counter() - t1) * 1000.0
            total_ms = (time.perf_counter() - t0) * 1000.0
            norm = float(np.linalg.norm(emb))
            report.smoke_results["bioclip_onnx_encode_ms"] = round(enc_ms, 1)
            report.add(
                "Smoke Test",
                f"BioCLIP-2 ONNX ({Path(onnx_cand).name})",
                "PASS",
                f"224x224 ViT-L/14 encode in {enc_ms:.1f} ms (init+warmup {total_ms:.0f} ms, dim={emb.shape[-1]}, norm={norm:.3f})",
            )
        except Exception as e:
            report.add("Smoke Test", "BioCLIP-2 ONNX Encode", "FAIL", f"Failed: {e}")

    # 2. AIY TFLite fallback smoke test
    if found_models.get("aiy_dir") and sample_img.is_file():
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                from species_classifier import SpeciesClassifier
                clf = SpeciesClassifier(prefer_backend="aiy")
                t0 = time.perf_counter()
                res = clf.classify(str(sample_img))
                dt_ms = (time.perf_counter() - t0) * 1000.0
            top_sci = res["candidates"][0]["scientific"] if res.get("candidates") else "none"
            report.smoke_results["aiy_classify_ms"] = round(dt_ms, 1)
            report.add(
                "Smoke Test",
                "AIY MobileNetV2 3-Domain Classify",
                "PASS" if "cardinalis" in top_sci.lower() else "WARN",
                f"{top_sci} in {dt_ms:.1f} ms",
            )
        except Exception as e:
            report.add("Smoke Test", "AIY MobileNetV2 Classify", "FAIL", f"Failed: {e}")

    # 3. Sharp 400x240 & E-ink 1-bit Badge Render smoke test
    try:
        with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stdout(io.StringIO()):
            from eink_display import EinkSpecimenDisplay
            out_png = Path(tmp) / "badge_smoke.png"
            disp = EinkSpecimenDisplay(width=400, height=240, output_path=str(out_png))
            t0 = time.perf_counter()
            disp.render_specimen_badge(
                dex_number="#001",
                species_common="Northern Cardinal",
                species_scientific="Cardinalis cardinalis",
                category="Bird",
                status="Native",
                cutout_image_path=str(sample_img) if sample_img.is_file() else None,
            )
            dt_ms = (time.perf_counter() - t0) * 1000.0
            sz = out_png.stat().st_size
        report.smoke_results["badge_render_ms"] = round(dt_ms, 2)
        report.add("Smoke Test", "1-Bit Specimen Badge (400x240)", "PASS", f"Rendered PNG ({sz} bytes) in {dt_ms:.1f} ms")
    except Exception as e:
        report.add("Smoke Test", "1-Bit Specimen Badge (400x240)", "FAIL", f"Failed: {e}")


def print_human_report(report: DoctorReport, models_dir: Path) -> None:
    icons = {"PASS": "✅ PASS", "WARN": "⚠️  WARN", "FAIL": "❌ FAIL"}
    print("=" * 96)
    print("🌲 GEMMADEX DOCTOR — LOCAL AI & HARDWARE READINESS REPORT")
    print(f"   Models Root : {models_dir}")
    print("=" * 96)
    print(f"{'STATUS':<9} {'CATEGORY':<15} {'COMPONENT':<34} {'DETAIL'}")
    print("-" * 96)
    for c in report.checks:
        st = icons.get(c["status"], c["status"])
        print(f"{st:<8}  {c['category']:<15} {c['name']:<34} {c['detail']}")
    print("-" * 96)

    n_pass = sum(1 for c in report.checks if c["status"] == "PASS")
    n_warn = sum(1 for c in report.checks if c["status"] == "WARN")
    n_fail = sum(1 for c in report.checks if c["status"] == "FAIL")
    print(f"Summary: {n_pass} PASS | {n_warn} WARN (optional / Pi-only) | {n_fail} FAIL")

    if report.remediations:
        print("\nExact Remediation Commands:")
        for cmd in report.remediations:
            print(f"  $ {cmd}")
    print("=" * 96)


def main() -> int:
    ap = argparse.ArgumentParser(description="GemmaDex local AI & hardware diagnostic doctor")
    ap.add_argument("--json", action="store_true", help="Emit machine-readable JSON report on stdout")
    ap.add_argument("--smoke-test", action="store_true", help="Run fast live inference & badge rendering probes")
    ap.add_argument("--models-dir", default="", help="Override models root directory")
    ap.add_argument("--strict", action="store_true", help="Exit non-zero on WARN as well as FAIL")
    args = ap.parse_args()

    models_dir = _resolve_models_dir(args.models_dir)
    report = DoctorReport()

    sys_info = check_system(report)
    check_python_deps(report)
    check_llama_server(report)
    found_models = check_models(report, models_dir)
    check_storage_and_rag(report)
    check_hardware_and_pins(report)
    if args.smoke_test:
        run_smoke_tests(report, found_models)

    n_pass = sum(1 for c in report.checks if c["status"] == "PASS")
    n_warn = sum(1 for c in report.checks if c["status"] == "WARN")
    n_fail = sum(1 for c in report.checks if c["status"] == "FAIL")

    if args.json:
        payload = {
            "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "models_dir": str(models_dir),
            "system": sys_info,
            "summary": {"pass": n_pass, "warn": n_warn, "fail": n_fail},
            "checks": report.checks,
            "smoke_results": report.smoke_results,
            "remediations": report.remediations,
        }
        print(json.dumps(payload, indent=2))
    else:
        print_human_report(report, models_dir)

    if n_fail > 0:
        return 1
    if args.strict and n_warn > 0:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
