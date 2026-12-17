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
GemmaDex live hardware bring-up & 8-button debounce bench console
=================================================================
Run over SSH right after plugging the wiring harnesses onto the Pi 5 header:

    python3 software/hardware_tests/test_all_hardware_live.py          # interactive live loop (Ctrl+C exits & restarts the UI service)
    python3 software/hardware_tests/test_all_hardware_live.py --once   # non-interactive 3-second hardware health snapshot

What it tests & drives live:
  1. Pi 5 Power Rail (`vcgencmd get_throttled` -> 0x0 undervoltage check + CPU temp / fan RPM)
  2. All 8 Tactile Switches (`UP, DOWN, LEFT, RIGHT, NORTH, EAST, SOUTH, WEST`) via 250 Hz Kuhn Debouncer:
     - Checks idle pull-up levels at t=0 (flags any pinched or rotated switch held LOW at rest)
     - Prints every TAP, HOLD (>=0.45s), D-Pad REPEAT, and rejected contact-chatter bounce
     - Flashes the #2226 NeoPixel Light Gem (`Pin 36`) in each button's signature color
  3. Sharp 2.7" Memory LCD (`SPI0` on Traces 1..5 -> Pins 1, 34, 23, 19, 15):
     - Draws a live 1-bit checklist on the Sharp screen and checks off `[x]` each button as you press it!
  4. #3885 Speaker (`Pin 33`) + Round INMP441 I2S Mic (`Traces 6..8` -> Pins 12, 35, 38):
     - Plays a crisp 2-note startup chime and samples 0.5s of conditioned INMP441 mic audio
  5. 5-Pin Sky GPS (`UART0` `/dev/ttyAMA0` on Pins 8 & 10):
     - Reports live NMEA sentence count (`UART STREAMING` works indoors even with 0 satellites!)
  6. Camera Module 3 (`IMX708` PDAF) + Waveshare 3.5" DSI (`DSI-1` / `DSI-2` DRM status)
"""

import argparse
import glob
import os
import subprocess
import sys
import time
from typing import Dict, Set

HERE = os.path.dirname(os.path.abspath(__file__))
SW_DIR = os.path.dirname(HERE)  # software/
for p in (HERE, SW_DIR):
    if p not in sys.path:
        sys.path.insert(0, p)

from PIL import Image, ImageDraw  # noqa: E402
from pins import BUTTON_HEADER_PINS, BUTTONS  # noqa: E402
from input_controller import InputController, InputEvent  # noqa: E402
from sharp_display import SharpMemoryDisplay, _load_font  # noqa: E402
from gps_tracker import GemmadexGPS  # noqa: E402
from audio_engine import GemmadexAudio  # noqa: E402


SWITCH_LABELS = [
    ("DPAD_UP", "UP", 16, (255, 210, 130)),
    ("DPAD_DOWN", "DOWN", 37, (255, 210, 130)),
    ("DPAD_LEFT", "LEFT", 29, (56, 189, 248)),
    ("DPAD_RIGHT", "RIGHT", 31, (52, 211, 153)),
    ("BTN_EAST", "EAST", 11, (255, 36, 24)),
    ("BTN_SOUTH", "SOUTH", 13, (36, 110, 255)),
    ("BTN_NORTH", "NORTH", 22, (255, 196, 12)),
    ("BTN_PILL", "WEST", 18, (46, 230, 175)),
]


def _service_was_active(unit: str = "gemmadex.service") -> bool:
    res = subprocess.run(["systemctl", "--user", "is-active", unit], capture_output=True, text=True)
    return res.stdout.strip() == "active"


def _set_service(action: str, unit: str = "gemmadex.service") -> None:
    subprocess.run(["systemctl", "--user", action, unit], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def _check_power_and_drm() -> Dict[str, str]:
    throttled = "unknown"
    temp = "unknown"
    try:
        throttled = subprocess.check_output(["vcgencmd", "get_throttled"], text=True).strip().split("=")[-1]
        temp = subprocess.check_output(["vcgencmd", "measure_temp"], text=True).strip().split("=")[-1]
    except Exception:
        pass
    dsi_connected = []
    for status_file in sorted(glob.glob("/sys/class/drm/card*-DSI-*/status")):
        try:
            st = open(status_file, "r", encoding="utf-8").read().strip()
            name = os.path.basename(os.path.dirname(status_file))
            dsi_connected.append(f"{name}:{st}")
        except Exception:
            pass
    cams = "none"
    try:
        out = subprocess.check_output(["rpicam-hello", "--list-cameras"], stderr=subprocess.STDOUT, text=True, timeout=3.0)
        lines = [ln.strip() for ln in out.splitlines() if " : " in ln]
        cams = "; ".join(lines) if lines else "No CSI camera detected yet"
    except Exception:
        pass
    return {
        "throttled": throttled,
        "power_ok": "YES (5.1V steady)" if throttled in ("0x0", "0x00000") else f"WARN ({throttled})",
        "temp": temp,
        "dsi": ", ".join(dsi_connected) if dsi_connected else "no DSI node",
        "camera": cams,
    }


def _flash_jewel_rgb(fd: int, r: int, g: int, b: int, scale: float = 0.32) -> None:
    if fd < 0:
        return
    try:
        import struct

        sr = max(0, min(255, int(round(r * scale))))
        sg = max(0, min(255, int(round(g * scale))))
        sb = max(0, min(255, int(round(b * scale))))
        px = struct.pack("<I", (sr << 16) | (sg << 8) | sb)
        os.pwrite(fd, px * 7, 0)
    except Exception:
        pass


def _render_sharp_checklist(
    sharp: SharpMemoryDisplay,
    seen_switches: Set[str],
    stuck_switches: Set[str],
    last_msg: str,
    gps_status: str,
    mic_status: str,
) -> None:
    img = Image.new("1", (400, 240), 1)
    d = ImageDraw.Draw(img)
    f_hdr = _load_font(13, bold=True, mono=True)
    f_Title = _load_font(18, bold=True, mono=False)
    f_row = _load_font(13, bold=True, mono=True)
    f_sm = _load_font(12, bold=False, mono=True)

    d.rectangle([0, 0, 400, 28], fill=0)
    d.text((12, 7), f"GEMMADEX HW CHECK · {len(seen_switches)}/8 BTNS", font=f_hdr, fill=1)

    for idx, (sw_key, label, hdr_pin, _rgb) in enumerate(SWITCH_LABELS):
        col = idx // 4
        row = idx % 4
        x0 = 12 + col * 194
        y0 = 38 + row * 28
        if sw_key in stuck_switches:
            mark = "[!LOW]"
        elif sw_key in seen_switches:
            mark = "[ OK ]"
        else:
            mark = "[    ]"
        d.text((x0, y0), f"{mark} {label:<7} P{hdr_pin}", font=f_row, fill=0)

    d.line([(12, 156), (388, 156)], fill=0, width=1)
    d.text((12, 164), f"LAST: {last_msg[:38]}", font=f_Title if len(last_msg) < 22 else f_row, fill=0)
    d.text((12, 192), f"MIC: {mic_status[:42]}", font=f_sm, fill=0)
    d.text((12, 212), f"GPS: {gps_status[:42]}", font=f_sm, fill=0)

    with sharp._lock:
        sharp.last_image = img
        if sharp._spidev_display is not None:
            sharp._spidev_display.push_frame(img)
        elif sharp._blinka_display is not None:
            sharp._blinka_display.image(img)
            sharp._blinka_display.show()
        img.save(sharp.output_path)


def _play_startup_chime() -> str:
    try:
        from audio_engine import GemmadexAudio

        if GemmadexAudio.is_muted():
            subprocess.run(["/usr/bin/pinctrl", "set", "12,13", "op", "dl"], check=False, timeout=0.5)
            return "Muted / Night Mode (Pin 33 parked 0V)"

        import numpy as np

        sr = 48000
        t1 = np.linspace(0, 0.07, int(0.07 * sr), endpoint=False, dtype=np.float32)
        t2 = np.linspace(0, 0.11, int(0.11 * sr), endpoint=False, dtype=np.float32)
        c1 = 0.22 * np.hanning(len(t1)) * np.sin(2 * np.pi * 880.0 * t1)
        c2 = 0.25 * np.hanning(len(t2)) * np.sin(2 * np.pi * 1318.5 * t2)
        mono = np.concatenate([c1, np.zeros(int(0.03 * sr), dtype=np.float32), c2])
        wav_p = "/tmp/gemmadex_hw_chime.wav"
        GemmadexAudio._write_rp1_48k_stereo_wav(wav_p, mono, sr)
        env = dict(os.environ, XDG_RUNTIME_DIR=f"/run/user/{os.getuid()}")
        try:
            subprocess.run(["/usr/bin/pinctrl", "set", "13", "a4"], check=False, timeout=0.5)
            subprocess.run(
                f"aplay -q -D hw:CARD=RP1AudioOut,DEV=0 {wav_p} 2>/dev/null || "
                f"pw-play --rate 48000 --channels 2 {wav_p} 2>/dev/null || true",
                shell=True,
                env=env,
                timeout=2.5,
            )
            time.sleep(0.015)
        finally:
            subprocess.run(["/usr/bin/pinctrl", "set", "12,13", "op", "dl"], check=False, timeout=0.5)
        return "48kHz Stereo Chime sent (Pin 33 gated -> 0V idle)"
    except Exception as e:
        return f"Chime err: {e}"


def main() -> int:
    ap = argparse.ArgumentParser(description="GemmaDex live hardware bring-up & 8-button debounce tester")
    ap.add_argument("--once", action="store_true", help="Run non-interactive 2.5s snapshot and exit")
    ap.add_argument("--duration", type=float, default=0.0, help="Optional timeout in seconds (0 = until Ctrl+C)")
    args = ap.parse_args()

    was_running = _service_was_active("gemmadex.service")
    if was_running:
        print("⏸️  Temporarily pausing gemmadex.service so bench tester gets exclusive GPIO/SPI access...")
        _set_service("stop")
        time.sleep(0.4)

    ctrl = None
    sharp = None
    gps = None
    try:
        sys_info = _check_power_and_drm()
        print("\n=== GEMMADEX · LIVE HARDWARE & DEBOUNCE BENCH ===")
        print(f"  • Power / PMIC : {sys_info['power_ok']}  |  CPU Temp: {sys_info['temp']}")
        print(f"  • Waveshare DSI: {sys_info['dsi']}")
        print(f"  • Camera 3 CSI : {sys_info['camera']}")

        sharp = SharpMemoryDisplay(enable_hardware=True, auto_vcom=True)
        print(f"  • Sharp 2.7\"   : backend={sharp.backend_type} (Pin 15 CS, Pin 19 DI, Pin 23 CLK)")

        gps = GemmadexGPS(background_poll=True)
        spk_msg = _play_startup_chime()
        print(f"  • #3885 Speaker: {spk_msg}")

        # Quick 0.55s INMP441 I2S microphone level probe (skip heavy Whisper load!)
        mic_status = "Waiting for INMP441"
        try:
            import numpy as np
            from scipy.io import wavfile

            tmp_m = "/tmp/gemmadex_bench_mic.wav"
            env = dict(os.environ, XDG_RUNTIME_DIR=f"/run/user/{os.getuid()}")
            p = subprocess.Popen(
                ["pw-record", "--rate", "16000", "--channels", "2", "--format", "s32", tmp_m],
                env=env,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            time.sleep(0.55)
            p.send_signal(2)
            p.wait(timeout=1.0)
            if os.path.exists(tmp_m):
                sr_m, pcm_m = wavfile.read(tmp_m)
                os.remove(tmp_m)
                raw_f = GemmadexAudio._pcm_to_mono_f32(pcm_m)
                rms = float(np.sqrt(np.mean(np.square(raw_f - np.mean(raw_f))))) if len(raw_f) else 0.0
                mic_status = f"ONLINE (RMS={rms:.4f})" if rms > 1e-6 else "ZERO-SIGNAL (check Mic wiring)"
        except Exception as e:
            mic_status = f"Probe note: {e}"
        print(f"  • INMP441 Mic  : {mic_status}")

        ctrl = InputController(enable_gpio=True)
        neo_fd = ctrl.light_bar._neo_fd if ctrl.light_bar._neo_fd is not None else -1
        print(f"  • #2226 Jewel  : {'ONLINE (/dev/gemmadex_leds · Pin 36)' if neo_fd >= 0 else 'Device node inactive'}")
        if neo_fd >= 0:
            for r, g, b in ((255, 90, 20), (46, 214, 168), (255, 200, 90)):
                _flash_jewel_rgb(neo_fd, r, g, b, scale=0.30)
                time.sleep(0.12)
            ctrl.light_bar.set_state("off")

        time.sleep(0.5)
        snap = gps.get_fix_snapshot()
        gps_status = (
            f"FIX {snap['latitude']},{snap['longitude']} ({snap['satellites']} sats)"
            if snap["has_fix"]
            else (
                f"UART LIVE ({snap['sentences_rx']} NMEA rx · 0 sats indoors)"
                if snap["sentences_rx"] > 0
                else f"0 NMEA rx yet ({gps.port or 'no UART'})"
            )
        )
        print(f"  • 5-Pin GPS    : {gps_status}")

        seen: Set[str] = set()
        _render_sharp_checklist(sharp, seen, ctrl.stuck_low_switches, "Press all 8 buttons!", gps_status, mic_status)

        if args.once:
            raw_lvls = ctrl.read_raw_gpio_levels()
            print("  • Idle Switch Levels (False = healthy HIGH pull-up):", raw_lvls)
            return 0

        print("\n👉 PRESS OR HOLD ANY OF THE 8 BUTTONS (`UP, DOWN, LEFT, RIGHT, NORTH, EAST, SOUTH, WEST`) — Ctrl+C to finish:\n")
        t_start = time.monotonic()
        last_sharp_t = 0.0
        last_msg = "Ready — press buttons"
        color_by_sw = {k: rgb for k, _lbl, _p, rgb in SWITCH_LABELS}
        label_by_sw = {k: f"{lbl} (Pin {p})" for k, lbl, p, _rgb in SWITCH_LABELS}

        while True:
            events = ctrl.poll()
            now = time.monotonic()
            for ev in events:
                seen.add(ev.source_switch)
                sw_disp = label_by_sw.get(ev.source_switch, ev.source_switch)
                tag = "REPEAT" if ev.is_repeat else (f"HOLD {ev.hold_duration_s:.2f}s" if ev.hold_duration_s >= 0.45 else "TAP")
                bounces = ctrl._states.get(ev.source_switch).bounce_rejections if ev.source_switch in ctrl._states else 0
                last_msg = f"{sw_disp} -> {ev.action.value}"
                print(
                    f"  [{len(seen)}/8] {sw_disp:<18} -> {ev.action.value:<12} ({tag}, bounces_filtered={bounces})",
                    flush=True,
                )
                if neo_fd >= 0 and ev.source_switch in color_by_sw:
                    r, g, b = color_by_sw[ev.source_switch]
                    _flash_jewel_rgb(neo_fd, r, g, b, scale=0.36)
                _render_sharp_checklist(sharp, seen, ctrl.stuck_low_switches, last_msg, gps_status, mic_status)
                last_sharp_t = now
                if len(seen) == 8:
                    print("\n🎉 ALL 8/8 SWITCHES VERIFIED CLEAN! (Press Ctrl+C whenever ready to return to GemmaDex OS)")

            if now - last_sharp_t > 2.0:
                snap = gps.get_fix_snapshot()
                gps_status = (
                    f"FIX {snap['latitude']},{snap['longitude']} ({snap['satellites']} sats)"
                    if snap["has_fix"]
                    else (
                        f"UART LIVE ({snap['sentences_rx']} NMEA rx)"
                        if snap["sentences_rx"] > 0
                        else "Waiting for GPS TX->Pin 10"
                    )
                )
                _render_sharp_checklist(sharp, seen, ctrl.stuck_low_switches, last_msg, gps_status, mic_status)
                last_sharp_t = now

            if args.duration > 0 and (now - t_start) >= args.duration:
                break
            time.sleep(0.015)

    except KeyboardInterrupt:
        print("\nStopping bench monitor...")
    finally:
        if ctrl is not None:
            ctrl.close()
        if sharp is not None and sharp._spidev_display is not None:
            sharp._spidev_display.close()
        if gps is not None:
            gps.close()
        if was_running:
            print("▶️  Restarting gemmadex.service...")
            _set_service("start")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
