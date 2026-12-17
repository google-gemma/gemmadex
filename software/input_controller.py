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
Physical GPIO and desktop input controller for GemmaDex.

Hardware controls (8 GPIO switches with internal pull-ups to GND; full map in pins.py):
  - BTN_EAST (GPIO 17):  short tap (<0.45s) = SCAN | hold (>=0.45s) = ASK (voice push-to-talk)
  - BTN_SOUTH (GPIO 27):  short tap = BACK | hold = LISTEN (Perch, 5 s)
  - BTN_NORTH (GPIO 25):  ASK
  - BTN_WEST / BTN_PILL (GPIO 24): tap = LISTEN | hold = ASK
  - D-pad UP/DOWN/LEFT/RIGHT (GPIO 23/26/5/6): scroll, zoom, previous/next entry
  - Status light: NeoPixel Jewel on GPIO 16 via /dev/gemmadex_leds (RP1 PIO ws2812),
    with a PWM LED fallback when no NeoPixel device is present.

Behavior:
  - Integrating (Kuhn-style) debounce sampled at 250 Hz
  - Deterministic tap (<0.45s) vs hold (>=0.45s) state machine; the hold action fires
    as soon as 0.45s elapses and the tap is suppressed on release
  - Opposite-direction D-pad glitch interlock: simultaneous UP+DOWN or LEFT+RIGHT is ignored
  - D-pad auto-repeat (0.40s initial delay, 0.12s repeat interval)
  - Desktop keyboard mapping for development without hardware
"""

from dataclasses import dataclass
from enum import Enum
import math
import os
import sys
import threading
import time
from typing import Any, Callable, Dict, List, Optional, Set

ROOT_DIR = os.path.dirname(os.path.abspath(__file__))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)  # pins.py lives next to this module

from pins import (
    BUTTON_HEADER_PINS,
    BUTTONS,
    DEBOUNCE_PRESS_MS,
    DEBOUNCE_RELEASE_MS,
    DEBOUNCE_S,
    DPAD_REPEAT_DELAY_S,
    DPAD_REPEAT_INTERVAL_S,
    GPIO_SCAN_HZ,
    HOLD_THRESHOLD_S,
    STATUS_LED,
)


class InputAction(str, Enum):
    SCAN = "SCAN"                 # BTN_EAST short tap
    ASK = "ASK"                   # BTN_EAST hold (>= 0.45s)
    ASK_RELEASE = "ASK_RELEASE"   # BTN_EAST released after ASK hold (push-to-talk end)
    BACK = "BACK"                 # BTN_SOUTH short tap
    LISTEN = "LISTEN"             # BTN_SOUTH hold (>= 0.45s)
    DPAD_UP = "DPAD_UP"
    DPAD_DOWN = "DPAD_DOWN"
    DPAD_LEFT = "DPAD_LEFT"
    DPAD_RIGHT = "DPAD_RIGHT"


LEGACY_EVENT_ALIAS: Dict[InputAction, str] = {
    InputAction.SCAN: "SCAN",
    InputAction.ASK: "ASK",
    InputAction.ASK_RELEASE: "ASK_RELEASE",
    InputAction.BACK: "BACK",
    InputAction.LISTEN: "LISTEN",
    InputAction.DPAD_UP: "UP",
    InputAction.DPAD_DOWN: "DOWN",
    InputAction.DPAD_LEFT: "PREV",
    InputAction.DPAD_RIGHT: "NEXT",
}


@dataclass
class InputEvent:
    action: InputAction
    source_switch: str
    timestamp: float
    is_repeat: bool = False
    hold_duration_s: float = 0.0

    @property
    def legacy_alias(self) -> str:
        return LEGACY_EVENT_ALIAS[self.action]


class StatusLightBar:
    """Non-blocking RP1 PIO NeoPixel Jewel 7 controller (`GPIO 16` / `/dev/gemmadex_leds`, with clean fallback)."""

    VALID_STATES = (
        "off",
        "standby_ready",
        "focusing_pulse",
        "thinking_heartbeat",
        "listening_glow",
        "speaking_cadence",
        "alert_blink",
    )

    # Retro-futuristic optical field-instrument RGB palettes for the 7-pixel #2226 Light Gem
    STATE_COLORS = {
        "off": (0, 0, 0),
        "standby_ready": (26, 130, 235),       # Calm steady Cerulean Optical Lens ready state (steady DC, 0 ripple)
        "focusing_pulse": (255, 204, 112),     # Warm Ivory-Amber autofocus / shutter lock
        "thinking_heartbeat": (255, 84, 18),   # International Orange / Terracotta BioCLIP + Gemma lub-dub
        "listening_glow": (36, 224, 162),      # Forest Emerald-Teal Perch / Whisper acoustic capture
        "speaking_cadence": (64, 195, 255),    # Sky-Cerulean syllabic voice articulation (center flares Ice-White)
        "alert_blink": (255, 32, 18),          # Signal Crimson hazard / toxic specimen warning
    }

    def __init__(
        self,
        gpio_pin: int = STATUS_LED,
        enable_gpio: bool = True,
        neopixel_dev: Optional[str] = None,
        num_leds: int = 7,
    ):
        self.gpio_pin = gpio_pin
        self.num_leds = max(1, int(num_leds))
        self.state = "off"
        self._state_started_at = time.monotonic()
        self._pwm_led = None
        self._neo_fd: Optional[int] = None
        self.neopixel_dev = neopixel_dev or os.environ.get("GEMMADEX_NEOPIXEL_DEV", "/dev/gemmadex_leds")
        self.has_hardware = False
        self._bg_thread: Optional[threading.Thread] = None
        self._stop_event = threading.Event()
        self._lock = threading.Lock()
        self.last_duty: float = 0.0
        self._tactile_pip_until: float = 0.0
        self._last_neo_bytes: bytes = b""
        self._speech_env: List[float] = []
        self._speech_fps: float = 35.0
        self._speech_started_at: float = 0.0
        self._speech_post_state: str = "standby_ready"

        if enable_gpio:
            # 1. Primary status light: Pi 5 RP1 PIO WS2812 character device on GPIO 16 (Pin 36)
            for cand_dev in (self.neopixel_dev, "/dev/leds0"):
                if cand_dev and os.path.exists(cand_dev):
                    try:
                        self._neo_fd = os.open(cand_dev, os.O_WRONLY)
                        self.neopixel_dev = cand_dev
                        self.has_hardware = True
                        self._write_neopixels("off", 0.0, 0.0)
                        break
                    except Exception:
                        self._neo_fd = None

            # 2. Only fall back to legacy single-pin PWMLED if GPIO 12 isn't claimed by RP1-Audio-Out!
            if self._neo_fd is None and not self._is_rp1_audio_using_gpio12():
                try:
                    from gpiozero import PWMLED
                    self._pwm_led = PWMLED(self.gpio_pin, frequency=1000)
                    self.has_hardware = True
                except Exception:
                    self._pwm_led = None
                    self.has_hardware = False

    @staticmethod
    def _is_rp1_audio_using_gpio12() -> bool:
        try:
            cards = open("/proc/asound/cards", "r", encoding="utf-8", errors="ignore").read()
            return "RP1AudioOut" in cards or "RP1-Audio-Out" in cards
        except Exception:
            return False

    def _write_neopixels(self, state: str, duty: float, elapsed_s: float, tactile_pip: bool = False) -> None:
        if self._neo_fd is None:
            return
        try:
            import struct

            buf = bytearray()
            if tactile_pip:
                # Crisp 65 ms warm-amber center-pixel tactile confirmation pip + soft cerulean outer ring
                pixels = [(110, 68, 14)] + [(4, 18, 34)] * max(0, self.num_leds - 1)
                for r, g, b in pixels:
                    buf.extend(struct.pack("<I", (r << 16) | (g << 8) | b))
            elif state == "standby_ready":
                # Steady DC optical field-lens presence (center sapphire crystal + subtle deep-blue halo; 0 AC ripple!)
                pixels = [(14, 54, 108)] + [(2, 11, 24)] * max(0, self.num_leds - 1)
                for r, g, b in pixels:
                    buf.extend(struct.pack("<I", (r << 16) | (g << 8) | b))
            elif state == "speaking_cadence":
                # Syllabic voice articulation: center gem flares Ice-Cyan/White on stressed vowels while outer halo blooms
                e = max(0.0, min(1.0, duty))
                e_ring = e ** 1.35
                cr = int(round(14 + 98 * e))
                cg = int(round(52 + 128 * e))
                cb = int(round(104 + 110 * e))
                buf.extend(struct.pack("<I", (min(255, cr) << 16) | (min(255, cg) << 8) | min(255, cb)))
                rr = int(round(2 + 26 * e_ring))
                rg = int(round(11 + 88 * e_ring))
                rb = int(round(24 + 132 * e_ring))
                ring_px = struct.pack("<I", (min(255, rr) << 16) | (min(255, rg) << 8) | min(255, rb))
                for _ in range(max(0, self.num_leds - 1)):
                    buf.extend(ring_px)
            else:
                r_base, g_base, b_base = self.STATE_COLORS.get(state, (255, 120, 40))
                # Limit peak Jewel power (~35% overall scale -> <80 mA total on the +5V rail)
                scale_master = 0.36 * max(0.0, min(1.0, duty))
                for idx in range(self.num_leds):
                    ring_mod = 1.0
                    if idx > 0 and state in ("listening_glow", "thinking_heartbeat") and duty > 0.01:
                        angle = (2.0 * math.pi * (idx - 1) / max(1, self.num_leds - 1)) - (elapsed_s * 3.2)
                        ring_mod = 0.72 + 0.28 * (0.5 + 0.5 * math.sin(angle))
                    s = scale_master * ring_mod
                    r = max(0, min(255, int(round(r_base * s))))
                    g = max(0, min(255, int(round(g_base * s))))
                    b = max(0, min(255, int(round(b_base * s))))
                    # Pi 5 RP1 ws2812-pio char device: 4-byte little-endian uint32 0x00RRGGBB per pixel (28 bytes for 7 LEDs)
                    buf.extend(struct.pack("<I", (r << 16) | (g << 8) | b))
            payload = bytes(buf)
            if payload != self._last_neo_bytes:
                os.pwrite(self._neo_fd, payload, 0)
                self._last_neo_bytes = payload
        except Exception:
            pass

    def start_speech_envelope(
        self,
        waveform_f32: Any,
        sample_rate: int,
        fps: float = 35.0,
        post_state: str = "standby_ready",
        now: Optional[float] = None,
    ) -> float:
        """Extracts a real-time syllabic RMS envelope from synthesized speech so the Light Gem articulates every word."""
        ts = time.monotonic() if now is None else float(now)
        env: List[float] = []
        try:
            import numpy as np

            arr = np.asarray(waveform_f32, dtype=np.float32).reshape(-1)
            sr = max(1000, int(sample_rate))
            win = max(64, int(round(sr / max(10.0, float(fps)))))
            if len(arr) >= win:
                n_frames = len(arr) // win
                trimmed = arr[: n_frames * win].reshape(n_frames, win)
                rms = np.sqrt(np.mean(trimmed * trimmed, axis=1))
                p92 = float(np.percentile(rms, 92)) if len(rms) > 0 else 0.1
                denom = max(p92, 0.04)
                norm = np.clip((rms - 0.018) / denom, 0.0, 1.0)
                # Sharpen syllable peaks vs inter-word dips so articulation reads crisply on the gem
                env = [round(float(v ** 0.85), 4) for v in norm]
        except Exception:
            env = []

        with self._lock:
            self._speech_env = env
            self._speech_fps = max(10.0, float(fps))
            self._speech_started_at = ts
            self._speech_post_state = post_state if post_state in self.VALID_STATES else "standby_ready"
            self.state = "speaking_cadence"
            self._state_started_at = ts
        self.update(now=ts)
        if self.has_hardware and (self._bg_thread is None or not self._bg_thread.is_alive()):
            self.start_background_ticker(hz=35.0)
        return (len(env) / max(10.0, float(fps))) if env else 0.0

    def trigger_tactile_pip(self, duration_s: float = 0.065, now: Optional[float] = None) -> None:
        """Flashes a brief warm tactile confirmation on the #2226 Light Gem center pixel when idle."""
        ts = time.monotonic() if now is None else float(now)
        with self._lock:
            self._tactile_pip_until = max(self._tactile_pip_until, ts + max(0.02, float(duration_s)))
        self.update(now=ts)
        if self.has_hardware and (self._bg_thread is None or not self._bg_thread.is_alive()):
            self.start_background_ticker(hz=30.0)

    def set_state(self, state: str, now: Optional[float] = None) -> None:
        if state not in self.VALID_STATES:
            raise ValueError(f"Invalid StatusLightBar state '{state}'. Expected one of {self.VALID_STATES}")
        ts = time.monotonic() if now is None else float(now)
        with self._lock:
            if state != "speaking_cadence":
                self._speech_env = []
            if self.state != state:
                self.state = state
                self._state_started_at = ts
        self.update(now=ts)
        if state not in ("off", "standby_ready") and self.has_hardware and (self._bg_thread is None or not self._bg_thread.is_alive()):
            self.start_background_ticker(hz=30.0)

    @staticmethod
    def evaluate_brightness(state: str, elapsed_s: float) -> float:
        """Pure non-blocking brightness curve in [0.0, 1.0] for hardware PWM & GUI preview."""
        t = max(0.0, float(elapsed_s))
        if state == "off":
            return 0.0
        if state == "standby_ready":
            return 0.38
        if state == "focusing_pulse":
            # Smooth 2.5 Hz sine oscillation between 0.15 and 0.95 while Camera 3 locks focus
            wave = 0.5 * (1.0 + math.sin(2.0 * math.pi * 2.5 * t - math.pi / 2.0))
            return round(0.15 + 0.80 * wave, 4)
        if state == "thinking_heartbeat":
            # Characteristic double-pulse lub-dub every 0.95s during Gemma/BioCLIP inference
            phase = (t % 0.95) / 0.95
            if 0.0 <= phase < 0.16:
                val = math.sin(math.pi * (phase / 0.16))
                return round(0.12 + 0.88 * val, 4)
            if 0.22 <= phase < 0.38:
                val = math.sin(math.pi * ((phase - 0.22) / 0.16))
                return round(0.12 + 0.65 * val, 4)
            return 0.12
        if state == "listening_glow":
            # Calm 0.65 Hz warm glow (0.45..1.00) while recording Perch birdsong or Whisper voice
            wave = 0.5 * (1.0 + math.sin(2.0 * math.pi * 0.65 * t))
            return round(0.45 + 0.55 * wave, 4)
        if state == "speaking_cadence":
            # Synthetic syllabic cadence fallback when no live audio envelope array is loaded
            s1 = 0.5 * (1.0 + math.sin(2.0 * math.pi * 4.4 * t))
            s2 = 0.5 * (1.0 + math.sin(2.0 * math.pi * 1.7 * t + 0.8))
            return round(0.08 + 0.92 * (s1 * (0.35 + 0.65 * s2)), 4)
        if state == "alert_blink":
            # Crisp 4 Hz high-visibility blink for toxic specimen alerts or sensor warnings
            return 1.0 if ((int(t * 8.0) % 2) == 0) else 0.05
        return 0.0

    def update(self, now: Optional[float] = None) -> float:
        ts = time.monotonic() if now is None else float(now)
        duty_override: Optional[float] = None
        with self._lock:
            st = self.state
            elapsed = ts - self._state_started_at
            pip_active = ts < self._tactile_pip_until
            if st == "speaking_cadence" and self._speech_env:
                sp_elapsed = max(0.0, ts - self._speech_started_at)
                frame_idx = int(sp_elapsed * self._speech_fps)
                if frame_idx < len(self._speech_env):
                    duty_override = self._speech_env[frame_idx]
                else:
                    # Speech finished -> settle smoothly back into steady standby_ready
                    self._speech_env = []
                    self.state = self._speech_post_state
                    self._state_started_at = ts
                    st = self.state
                    elapsed = 0.0
        duty = duty_override if duty_override is not None else self.evaluate_brightness(st, elapsed)
        self.last_duty = duty
        if self._neo_fd is not None:
            self._write_neopixels(st, duty, elapsed, tactile_pip=pip_active)
        if self._pwm_led is not None:
            try:
                self._pwm_led.value = max(duty, 0.35 if pip_active else 0.0)
            except Exception:
                pass
        return duty

    def start_background_ticker(self, hz: float = 30.0) -> None:
        """Optional background PWM updater for headless CLI sessions without a GUI frame loop."""
        if self._bg_thread is not None and self._bg_thread.is_alive():
            return
        self._stop_event.clear()
        interval = 1.0 / max(5.0, float(hz))

        def _worker():
            while not self._stop_event.wait(interval):
                self.update()

        self._bg_thread = threading.Thread(target=_worker, name="gemmadex-led-pwm", daemon=True)
        self._bg_thread.start()

    def close(self) -> None:
        self._stop_event.set()
        if self._bg_thread is not None and self._bg_thread.is_alive():
            self._bg_thread.join(timeout=0.3)
        self._bg_thread = None
        if self._neo_fd is not None:
            try:
                self._write_neopixels("off", 0.0, 0.0)
                os.close(self._neo_fd)
            except Exception:
                pass
            self._neo_fd = None
        if self._pwm_led is not None:
            try:
                self._pwm_led.value = 0.0
                self._pwm_led.close()
            except Exception:
                pass
            self._pwm_led = None
        self.state = "off"
        self.last_duty = 0.0


@dataclass
class _SwitchState:
    pressed: bool = False
    pressed_at: float = 0.0
    released_at: float = -10.0
    last_transition_at: float = -10.0
    hold_fired: bool = False
    next_repeat_at: float = 0.0
    press_count: int = 0
    bounce_rejections: int = 0


@dataclass
class _KuhnDebouncer:
    """
    Symmetric saturating-counter digital switch debouncer (250 Hz level sampler).
    - Asserts debounced `state=True` only after `press_samples` consecutive active-LOW reads (~16 ms).
    - Asserts debounced `state=False` only after `release_samples` consecutive HIGH reads (~20 ms).
    - Quarantines any switch held LOW continuously at boot (`quarantined_stuck_low=True`) until
      it first reads cleanly HIGH for `release_samples`, preventing a mis-wired or pinched switch
      from spamming events or blocking the other 7 controls.
    """
    press_samples: int = 4
    release_samples: int = 5
    integrator: int = 0
    state: bool = False
    quarantined_stuck_low: bool = False

    def step(self, raw_pressed: bool) -> Optional[bool]:
        max_val = self.press_samples if not self.state else self.release_samples
        if self.quarantined_stuck_low:
            if not raw_pressed:
                self.integrator += 1
                if self.integrator >= self.release_samples:
                    self.quarantined_stuck_low = False
                    self.integrator = 0
                    self.state = False
            else:
                self.integrator = 0
            return None

        if not self.state:
            # Waiting for stable PRESS (must accumulate `press_samples` solid LOW reads)
            if raw_pressed:
                self.integrator = min(self.press_samples, self.integrator + 1)
                if self.integrator >= self.press_samples:
                    self.state = True
                    self.integrator = self.release_samples
                    return True
            else:
                self.integrator = max(0, self.integrator - 1)
        else:
            # Currently PRESSED: waiting for stable RELEASE (`release_samples` solid HIGH reads)
            if not raw_pressed:
                self.integrator = max(0, self.integrator - 1)
                if self.integrator <= 0:
                    self.state = False
                    self.integrator = 0
                    return False
            else:
                self.integrator = min(max_val, self.integrator + 1)
        return None


class InputController:
    """
    Unified debounced Cross D-pad + action-button tap/hold input engine for Raspberry Pi 5
    GPIO switches and Mac/desktop keyboards.
    """

    DPAD_SWITCHES = ("DPAD_UP", "DPAD_DOWN", "DPAD_LEFT", "DPAD_RIGHT")
    ACTION_SWITCHES = ("BTN_EAST", "BTN_SOUTH", "BTN_NORTH", "BTN_PILL")

    # Normalized keyboard key name mappings (compatible with Pygame key names & strings)
    KEY_TO_SWITCH: Dict[str, str] = {
        "up": "DPAD_UP",
        "down": "DPAD_DOWN",
        "left": "DPAD_LEFT",
        "right": "DPAD_RIGHT",
        "space": "BTN_EAST",
        "return": "BTN_EAST",
        "enter": "BTN_EAST",
        "a": "BTN_EAST",
        "z": "BTN_EAST",
        "escape": "BTN_SOUTH",
        "backspace": "BTN_SOUTH",
        "b": "BTN_SOUTH",
        "x": "BTN_SOUTH",
        "q": "BTN_NORTH",
        "slash": "BTN_NORTH",
        "?": "BTN_NORTH",
        "y": "BTN_PILL",
        "tab": "BTN_PILL",
        "p": "BTN_PILL",
        "l": "BTN_PILL",
    }

    def __init__(
        self,
        enable_gpio: bool = True,
        hold_threshold_s: float = HOLD_THRESHOLD_S,
        debounce_s: float = DEBOUNCE_S,
        repeat_delay_s: float = DPAD_REPEAT_DELAY_S,
        repeat_interval_s: float = DPAD_REPEAT_INTERVAL_S,
        on_event: Optional[Callable[[InputEvent], None]] = None,
        light_bar: Optional[StatusLightBar] = None,
    ):
        self.hold_threshold_s = float(hold_threshold_s)
        self.debounce_s = float(debounce_s)
        self.repeat_delay_s = float(repeat_delay_s)
        self.repeat_interval_s = float(repeat_interval_s)
        self.on_event = on_event
        self.light_bar = light_bar or StatusLightBar(enable_gpio=enable_gpio)

        self._lock = threading.Lock()
        self._queue: List[InputEvent] = []
        self._states: Dict[str, _SwitchState] = {name: _SwitchState() for name in BUTTONS}
        self._shortcut_v_held = False
        self._shortcut_b_held = False
        self._gpio_buttons: Dict[str, object] = {}
        self._debouncers: Dict[str, _KuhnDebouncer] = {}
        self._scan_stop = threading.Event()
        self._scan_thread: Optional[threading.Thread] = None
        self.stuck_low_switches: Set[str] = set()
        self.has_gpio = False

        if enable_gpio:
            self._init_gpio()

    def _init_gpio(self) -> None:
        try:
            from gpiozero import Button

            press_n = max(2, int(round((DEBOUNCE_PRESS_MS / 1000.0) * GPIO_SCAN_HZ)))
            release_n = max(2, int(round((DEBOUNCE_RELEASE_MS / 1000.0) * GPIO_SCAN_HZ)))
            opened: Dict[str, object] = {}
            for name, pin in BUTTONS.items():
                # Raw RP1 internal pull-up input (bounce_time=None avoids lgpio C callback edge drops;
                # all make/break contact chatter is filtered deterministically by our 250 Hz Kuhn integrator!)
                btn = Button(pin, pull_up=True, bounce_time=None)
                opened[name] = btn

            # Startup self-test (sample 12 ticks over 48 ms to detect any switch shorted LOW at boot)
            low_counts = {name: 0 for name in opened}
            for _ in range(12):
                for name, btn in opened.items():
                    if bool(getattr(btn, "is_pressed", False)):
                        low_counts[name] += 1
                time.sleep(0.004)

            for name, btn in opened.items():
                is_stuck = low_counts[name] >= 10
                self._debouncers[name] = _KuhnDebouncer(
                    press_samples=press_n,
                    release_samples=release_n,
                    quarantined_stuck_low=is_stuck,
                )
                if is_stuck:
                    self.stuck_low_switches.add(name)
                    hdr = BUTTON_HEADER_PINS.get(name, "?")
                    disp = "BTN_WEST" if name == "BTN_PILL" else name
                    print(
                        f"⚠️ Switch {disp} (BCM GPIO {BUTTONS[name]} / Pin {hdr}) reads LOW at boot! "
                        f"Check switch leg orientation or cradle pinch — quarantined until released."
                    )

            self._gpio_buttons = opened
            self.has_gpio = True
            self._scan_stop.clear()
            self._scan_thread = threading.Thread(
                target=self._gpio_scan_loop,
                name="gemmadex-btn-scan-250hz",
                daemon=True,
            )
            self._scan_thread.start()
            healthy = len(opened) - len(self.stuck_low_switches)
            print(
                f"🎮 GemmaDex 8-Switch GPIO Controller online @ {int(GPIO_SCAN_HZ)} Hz "
                f"({healthy}/{len(opened)} switches idle-HIGH; {int(DEBOUNCE_PRESS_MS)}ms/{int(DEBOUNCE_RELEASE_MS)}ms Kuhn debounce)."
            )
        except Exception as e:
            for btn in getattr(self, "_gpio_buttons", {}).values():
                try:
                    btn.close()
                except Exception:
                    pass
            self._gpio_buttons = {}
            self._debouncers = {}
            self.has_gpio = False
            print(f"ℹ️ InputController running in keyboard/mock mode ({e}).")

    def _sample_gpio_once(self, now: Optional[float] = None) -> None:
        if not self._gpio_buttons:
            return
        ts = time.monotonic() if now is None else float(now)
        transitions: List[tuple[str, bool]] = []
        for name, btn in list(self._gpio_buttons.items()):
            deb = self._debouncers.get(name)
            if deb is None:
                continue
            try:
                raw_pressed = bool(getattr(btn, "is_pressed", False))
            except Exception:
                continue
            was_quarantined = deb.quarantined_stuck_low
            edge = deb.step(raw_pressed)
            if was_quarantined and not deb.quarantined_stuck_low:
                self.stuck_low_switches.discard(name)
                disp = "BTN_WEST" if name == "BTN_PILL" else name
                print(f"✅ Switch {disp} recovered to idle-HIGH and is now active.")
            if edge is not None:
                transitions.append((name, edge))
        for name, is_down in transitions:
            self.inject_switch(name, is_down, now=ts, from_gpio_scanner=True)

    def _gpio_scan_loop(self) -> None:
        period = 1.0 / max(50.0, float(GPIO_SCAN_HZ))
        while not self._scan_stop.wait(period):
            self._sample_gpio_once()

    def read_raw_gpio_levels(self) -> Dict[str, bool]:
        """Returns instantaneous active-LOW pressed state per switch for live bench diagnostics."""
        out: Dict[str, bool] = {}
        for name in BUTTONS:
            btn = self._gpio_buttons.get(name)
            disp = "BTN_WEST" if name == "BTN_PILL" else name
            if btn is not None:
                try:
                    out[disp] = bool(getattr(btn, "is_pressed", False))
                except Exception:
                    out[disp] = False
            else:
                out[disp] = self._states[name].pressed
        return out

    def _emit(self, event: InputEvent) -> None:
        self._queue.append(event)

    def _is_axis_conflicted(self, switch_name: str) -> bool:
        if switch_name in ("DPAD_UP", "DPAD_DOWN"):
            return self._states["DPAD_UP"].pressed and self._states["DPAD_DOWN"].pressed
        if switch_name in ("DPAD_LEFT", "DPAD_RIGHT"):
            return self._states["DPAD_LEFT"].pressed and self._states["DPAD_RIGHT"].pressed
        return False

    def inject_switch(
        self,
        switch_name: str,
        pressed: bool,
        now: Optional[float] = None,
        from_gpio_scanner: bool = False,
    ) -> List[InputEvent]:
        """Feeds a physical or simulated switch transition and returns newly emitted events."""
        name = switch_name.strip().upper()
        if name == "BTN_WEST":
            name = "BTN_PILL"
        if name not in self._states:
            raise KeyError(f"Unknown switch '{switch_name}'")
        ts = time.monotonic() if now is None else float(now)

        emitted_now: List[InputEvent] = []
        fire_pip = False
        with self._lock:
            st = self._states[name]
            # Ignore identical state transitions
            if st.pressed == pressed:
                return []
            # Symmetric contact-chatter guard:
            # 1) Reject rapid re-press bounce within `debounce_s` of last transition OR release
            if pressed and ((ts - st.last_transition_at) < self.debounce_s or (ts - st.released_at) < self.debounce_s):
                st.bounce_rejections += 1
                return []
            # 2) Reject sub-8ms micro-glitch release spikes on live calls (unless synthetic test passed `now=`)
            if (not pressed) and (not from_gpio_scanner) and (now is None) and (ts - st.pressed_at) < 0.008:
                st.bounce_rejections += 1
                return []

            st.last_transition_at = ts
            st.pressed = pressed

            if pressed:
                st.pressed_at = ts
                st.hold_fired = False
                st.press_count += 1
                fire_pip = True
                if name in self.DPAD_SWITCHES:
                    if self._is_axis_conflicted(name):
                        # Cancel auto-repeat on both switches of the conflicted axis
                        if name in ("DPAD_UP", "DPAD_DOWN"):
                            self._states["DPAD_UP"].next_repeat_at = float("inf")
                            self._states["DPAD_DOWN"].next_repeat_at = float("inf")
                        else:
                            self._states["DPAD_LEFT"].next_repeat_at = float("inf")
                            self._states["DPAD_RIGHT"].next_repeat_at = float("inf")
                    else:
                        st.next_repeat_at = ts + self.repeat_delay_s
                        ev = InputEvent(action=InputAction(name), source_switch=name, timestamp=ts)
                        self._emit(ev)
                        emitted_now.append(ev)
            else:
                st.released_at = ts
                held_s = max(0.0, ts - st.pressed_at)
                if name == "BTN_EAST":
                    if st.hold_fired:
                        ev = InputEvent(
                            action=InputAction.ASK_RELEASE,
                            source_switch=name,
                            timestamp=ts,
                            hold_duration_s=held_s,
                        )
                        self._emit(ev)
                        emitted_now.append(ev)
                    elif held_s >= self.hold_threshold_s:
                        st.hold_fired = True
                        ev1 = InputEvent(
                            action=InputAction.ASK,
                            source_switch=name,
                            timestamp=ts,
                            hold_duration_s=held_s,
                        )
                        ev2 = InputEvent(
                            action=InputAction.ASK_RELEASE,
                            source_switch=name,
                            timestamp=ts,
                            hold_duration_s=held_s,
                        )
                        self._emit(ev1)
                        self._emit(ev2)
                        emitted_now.extend([ev1, ev2])
                    else:
                        ev = InputEvent(
                            action=InputAction.SCAN,
                            source_switch=name,
                            timestamp=ts,
                            hold_duration_s=held_s,
                        )
                        self._emit(ev)
                        emitted_now.append(ev)
                elif name == "BTN_SOUTH":
                    if not st.hold_fired:
                        if held_s >= self.hold_threshold_s:
                            st.hold_fired = True
                            ev = InputEvent(
                                action=InputAction.LISTEN,
                                source_switch=name,
                                timestamp=ts,
                                hold_duration_s=held_s,
                            )
                        else:
                            ev = InputEvent(
                                action=InputAction.BACK,
                                source_switch=name,
                                timestamp=ts,
                                hold_duration_s=held_s,
                            )
                        self._emit(ev)
                        emitted_now.append(ev)
                elif name == "BTN_PILL":
                    if st.hold_fired:
                        ev = InputEvent(
                            action=InputAction.ASK_RELEASE,
                            source_switch=name,
                            timestamp=ts,
                            hold_duration_s=held_s,
                        )
                        self._emit(ev)
                        emitted_now.append(ev)
                    elif held_s >= self.hold_threshold_s:
                        st.hold_fired = True
                        ev1 = InputEvent(
                            action=InputAction.ASK,
                            source_switch=name,
                            timestamp=ts,
                            hold_duration_s=held_s,
                        )
                        ev2 = InputEvent(
                            action=InputAction.ASK_RELEASE,
                            source_switch=name,
                            timestamp=ts,
                            hold_duration_s=held_s,
                        )
                        self._emit(ev1)
                        self._emit(ev2)
                        emitted_now.extend([ev1, ev2])
                    else:
                        ev = InputEvent(
                            action=InputAction.LISTEN,
                            source_switch=name,
                            timestamp=ts,
                            hold_duration_s=held_s,
                        )
                        self._emit(ev)
                        emitted_now.append(ev)
                elif name == "BTN_NORTH":
                    # Dedicated 4-button ASK switch (North button): BOTH tap AND hold trigger ASK!
                    if st.hold_fired:
                        ev = InputEvent(
                            action=InputAction.ASK_RELEASE,
                            source_switch=name,
                            timestamp=ts,
                            hold_duration_s=held_s,
                        )
                        self._emit(ev)
                        emitted_now.append(ev)
                    elif held_s >= self.hold_threshold_s:
                        st.hold_fired = True
                        ev1 = InputEvent(
                            action=InputAction.ASK,
                            source_switch=name,
                            timestamp=ts,
                            hold_duration_s=held_s,
                        )
                        ev2 = InputEvent(
                            action=InputAction.ASK_RELEASE,
                            source_switch=name,
                            timestamp=ts,
                            hold_duration_s=held_s,
                        )
                        self._emit(ev1)
                        self._emit(ev2)
                        emitted_now.extend([ev1, ev2])
                    else:
                        ev = InputEvent(
                            action=InputAction.ASK,
                            source_switch=name,
                            timestamp=ts,
                            hold_duration_s=held_s,
                        )
                        self._emit(ev)
                        emitted_now.append(ev)

        if fire_pip and self.light_bar is not None:
            self.light_bar.trigger_tactile_pip(now=ts)

        if self.on_event:
            for ev in emitted_now:
                self.on_event(ev)
        return emitted_now

    def handle_key_down(self, key_name: str, now: Optional[float] = None) -> List[InputEvent]:
        """Desktop/Mac keyboard press handler."""
        ts = time.monotonic() if now is None else float(now)
        k = key_name.strip().lower()
        # Dedicated desktop voice push-to-talk shortcut: 'v' -> ASK (hold-style PTT)
        if k == "v":
            with self._lock:
                if self._shortcut_v_held:
                    return []
                self._shortcut_v_held = True
                self._shortcut_v_at = ts
                ev = InputEvent(
                    action=InputAction.ASK,
                    source_switch="KEY_V",
                    timestamp=ts,
                    hold_duration_s=self.hold_threshold_s,
                )
                self._emit(ev)
            if self.on_event:
                self.on_event(ev)
            return [ev]

        sw = self.KEY_TO_SWITCH.get(k)
        if sw:
            return self.inject_switch(sw, True, now=ts)
        return []

    def handle_key_up(self, key_name: str, now: Optional[float] = None) -> List[InputEvent]:
        """Desktop/Mac keyboard release handler."""
        ts = time.monotonic() if now is None else float(now)
        k = key_name.strip().lower()
        if k == "v":
            with self._lock:
                if not self._shortcut_v_held:
                    return []
                self._shortcut_v_held = False
                held_s = max(self.hold_threshold_s, ts - getattr(self, "_shortcut_v_at", ts))
                ev = InputEvent(
                    action=InputAction.ASK_RELEASE,
                    source_switch="KEY_V",
                    timestamp=ts,
                    hold_duration_s=held_s,
                )
                self._emit(ev)
            if self.on_event:
                self.on_event(ev)
            return [ev]

        sw = self.KEY_TO_SWITCH.get(k)
        if sw:
            return self.inject_switch(sw, False, now=ts)
        return []

    def poll(self, now: Optional[float] = None) -> List[InputEvent]:
        """
        Advances hold timers and D-pad key-repeat, updates StatusLightBar PWM,
        and drains all pending InputEvents in chronological order.
        """
        ts = time.monotonic() if now is None else float(now)
        newly_timed: List[InputEvent] = []

        with self._lock:
            # 1. Check BTN_EAST / BTN_SOUTH / BTN_NORTH / BTN_PILL hold thresholds while still held down
            for sw_name, hold_action in (
                ("BTN_EAST", InputAction.ASK),
                ("BTN_SOUTH", InputAction.LISTEN),
                ("BTN_NORTH", InputAction.ASK),
                ("BTN_PILL", InputAction.ASK),
            ):
                st = self._states[sw_name]
                if st.pressed and not st.hold_fired:
                    held_s = ts - st.pressed_at
                    if held_s >= self.hold_threshold_s:
                        st.hold_fired = True
                        ev = InputEvent(
                            action=hold_action,
                            source_switch=sw_name,
                            timestamp=ts,
                            hold_duration_s=held_s,
                        )
                        self._emit(ev)
                        newly_timed.append(ev)

            # 2. Check D-Pad auto-repeat (suppressing opposite-direction conflicts)
            for sw_name in self.DPAD_SWITCHES:
                st = self._states[sw_name]
                if not st.pressed:
                    continue
                if self._is_axis_conflicted(sw_name):
                    continue
                while ts >= st.next_repeat_at:
                    ev = InputEvent(
                        action=InputAction(sw_name),
                        source_switch=sw_name,
                        timestamp=st.next_repeat_at,
                        is_repeat=True,
                    )
                    self._emit(ev)
                    newly_timed.append(ev)
                    st.next_repeat_at += self.repeat_interval_s

            drained = list(self._queue)
            self._queue.clear()

        self.light_bar.update(now=ts)

        if self.on_event:
            for ev in newly_timed:
                self.on_event(ev)

        return drained

    def active_switches(self) -> Set[str]:
        with self._lock:
            return {k for k, st in self._states.items() if st.pressed}

    def close(self) -> None:
        self._scan_stop.set()
        if self._scan_thread is not None and self._scan_thread.is_alive():
            self._scan_thread.join(timeout=0.3)
        self._scan_thread = None
        for btn in self._gpio_buttons.values():
            try:
                btn.close()
            except Exception:
                pass
        self._gpio_buttons = {}
        self._debouncers = {}
        self.has_gpio = False
        self.light_bar.close()
