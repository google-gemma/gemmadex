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

"""Bench test for the cross D-pad, action buttons and status light.

Verifies:
  - All 8 switches (BTN_EAST, BTN_SOUTH, BTN_NORTH, BTN_PILL/BTN_WEST, DPAD_UP, DPAD_DOWN, DPAD_LEFT, DPAD_RIGHT)
  - Tap (<0.45s) vs hold (>=0.45s) action decode on BTN_EAST (SCAN/ASK) & BTN_SOUTH (BACK/LISTEN)
  - Mechanical rocker check: warns if DPAD_UP+DPAD_DOWN or DPAD_LEFT+DPAD_RIGHT close together
  - Status light illumination while any button is held

Run on the Pi (stop the UI first so the GPIO pins are free):
    systemctl --user stop gemmadex
    ~/.venvs/gemmadex/bin/python3 software/hardware_tests/test_buttons.py

Run a non-interactive pin-map check on any machine:
    python3 software/hardware_tests/test_buttons.py --self-test
"""

import argparse
import os
import sys
import time
from signal import pause

HERE = os.path.dirname(os.path.abspath(__file__))
SOFTWARE_DIR = os.path.dirname(HERE)  # pins.py lives in software/
if SOFTWARE_DIR not in sys.path:
    sys.path.insert(0, SOFTWARE_DIR)

from pins import (
    BUTTONS,
    BUTTON_ALIASES,
    DEBOUNCE_S,
    HOLD_THRESHOLD_S,
    STATUS_LED,
    resolve_button_pin,
)

ACTION_LABELS = {
    ("BTN_EAST", "tap"):     "SCAN (Capture + Identify)",
    ("BTN_EAST", "hold"):    "ASK (Voice Question PTT)",
    ("BTN_SOUTH", "tap"):     "BACK (Cancel / Viewfinder)",
    ("BTN_SOUTH", "hold"):    "LISTEN (Perch 5s Birdsong)",
    ("BTN_NORTH", "tap"):     "ASK (General or Specimen Voice Q&A)",
    ("BTN_NORTH", "hold"):    "ASK (General or Specimen Voice PTT)",
    ("BTN_PILL", "tap"):  "LISTEN (Perch 5s Birdsong — BTN_WEST / BTN_PILL)",
    ("BTN_PILL", "hold"): "ASK (Voice Question PTT)",
}

seen = set()
active_Now = set()
press_times = {}


class _NoLed:
    def on(self):
        pass

    def off(self):
        pass

    @property
    def value(self):
        return 0.0

    @value.setter
    def value(self, _v):
        pass


def open_status_led():
    try:
        from gpiozero import PWMLED
        return PWMLED(STATUS_LED, frequency=1000)
    except Exception:
        try:
            from gpiozero import LED
            return LED(STATUS_LED)
        except Exception as e:
            print(f"(status LED unavailable on GPIO {STATUS_LED}: {e})")
            return _NoLed()


def make_handlers(name, led):
    def pressed():
        now = time.monotonic()
        press_times[name] = now
        active_Now.add(name)
        led.on()
        seen.add(name)

        if "DPAD_UP" in active_Now and "DPAD_DOWN" in active_Now:
            print("  ⚠️ OPPOSITE AXIS DETECTED: DPAD_UP + DPAD_DOWN simultaneously closed!", flush=True)
        if "DPAD_LEFT" in active_Now and "DPAD_RIGHT" in active_Now:
            print("  ⚠️ OPPOSITE AXIS DETECTED: DPAD_LEFT + DPAD_RIGHT simultaneously closed!", flush=True)

        left = [n for n in BUTTONS if n not in seen]
        status = f"ALL {len(BUTTONS)} SWITCHES OK" if not left else "remaining: " + ", ".join(left)
        print(f"  {name:<10} DOWN      ({status})", flush=True)

    def released():
        t0 = press_times.pop(name, time.monotonic())
        held_s = max(0.0, time.monotonic() - t0)
        active_Now.discard(name)
        if not active_Now:
            led.off()

        if name in ("BTN_EAST", "BTN_SOUTH", "BTN_NORTH", "BTN_PILL"):
            kind = "hold" if held_s >= HOLD_THRESHOLD_S else "tap"
            decoded = ACTION_LABELS[(name, kind)]
            print(f"  {name:<10} UP {held_s:5.2f}s -> {kind.upper():<4} = {decoded}", flush=True)
        else:
            print(f"  {name:<10} UP {held_s:5.2f}s", flush=True)

    return pressed, released


def run_self_test() -> int:
    assert len(BUTTONS) == 8, f"Expected 8 GPIO switches, got {len(BUTTONS)}"
    assert len(set(BUTTONS.values())) == 8, "Duplicate GPIO numbers in BUTTONS"
    assert resolve_button_pin("BTN_EAST") == 17 and resolve_button_pin("SCAN") == 17
    assert resolve_button_pin("BTN_SOUTH") == 27 and resolve_button_pin("BACK") == 27
    assert resolve_button_pin("BTN_NORTH") == 25 and resolve_button_pin("ASK") == 25
    assert resolve_button_pin("BTN_PILL") == 24 and resolve_button_pin("BTN_WEST") == 24 and resolve_button_pin("LISTEN") == 24
    assert resolve_button_pin("DPAD_LEFT") == 5 and resolve_button_pin("PREV") == 5
    assert resolve_button_pin("DPAD_RIGHT") == 6 and resolve_button_pin("NEXT") == 6
    assert resolve_button_pin("DPAD_UP") == 23 and resolve_button_pin("DPAD_DOWN") == 26
    assert BUTTON_ALIASES["BACK"] == 27 and BUTTON_ALIASES["ASK"] == 25 and BUTTON_ALIASES["MODE"] == 24
    print("PASS: 8-GPIO deck (D-pad + BTN_EAST/BTN_SOUTH/BTN_NORTH/BTN_WEST + BTN_PILL) pin map verified.")
    for k, v in BUTTONS.items():
        print(f"  {k:<10} -> BCM GPIO {v:>2d}")
    print(f"  STATUS_LED -> BCM GPIO {STATUS_LED:>2d} (PWM)")
    return 0


def main():
    ap = argparse.ArgumentParser(description="GemmaDex button & D-pad bench test")
    ap.add_argument("--self-test", action="store_true", help="Verify pin table without opening GPIO")
    args = ap.parse_args()

    if args.self_test:
        sys.exit(run_self_test())

    try:
        from gpiozero import Button
    except Exception as e:
        sys.exit(f"gpiozero not installed or unavailable ({e}). Use --self-test on desktop.")

    led = open_status_led()
    buttons = []
    for name, gpio in BUTTONS.items():
        try:
            b = Button(gpio, pull_up=True, bounce_time=DEBOUNCE_S, hold_time=HOLD_THRESHOLD_S)
        except Exception as e:
            sys.exit(
                f"Could not open GPIO {gpio} for {name}: {e}\n"
                "Is the GemmaDex UI still running? Run: systemctl --user stop gemmadex"
            )
        b.when_pressed, b.when_released = make_handlers(name, led)
        buttons.append(b)
        print(f"  ready: {name:<10} on GPIO {gpio:>2d}")

    print(
        f"\nPress each switch (tap <{HOLD_THRESHOLD_S:.2f}s vs hold >={HOLD_THRESHOLD_S:.2f}s on BTN_EAST/BTN_SOUTH)."
        "\nCtrl+C to quit.\n"
    )
    pause()


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print(f"\nTested {len(seen)}/6 switches: {', '.join(sorted(seen)) or 'none'}")
