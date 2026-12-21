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
"""Generate docs/schematics/WIRING.md (40-pin header map, harness tables, block diagrams).

The pin assignments below are the wiring used by the assembly manual. Wire colors
are read from docs/tools/project_data.json (`gpio_pins[].color`) when present, and
the script checks that every pin it documents as used is also marked as used
there, so the two sources cannot drift apart silently.

Usage (from the repository root):
  python3 docs/tools/build_wiring_md.py            # writes docs/schematics/WIRING.md
  python3 docs/tools/build_wiring_md.py --check    # exit 1 if WIRING.md is stale
"""
from __future__ import annotations

import argparse
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DATA = os.path.join(ROOT, "docs", "tools", "project_data.json")
OUT = os.path.join(ROOT, "docs", "schematics", "WIRING.md")

# pin: (header name, BCM function, used for, connects to, wire length mm, AWG)
PINS: dict[int, tuple[str, str, str, str, str, str]] = {
    1: ("3V3", "3.3 V", "Memory display + microphone supply", "Base FFC adapter trace 1 → lid trace 1 → display VIN + mic VDD", "170", "28–30"),
    2: ("5V", "5 V in", "Power in #1", "+5V WAGO lever 2 (twisted pair with pin 4)", "205", "18–20"),
    3: ("GPIO 2", "I2C1 SDA", "Free (expansion)", "—", "", ""),
    4: ("5V", "5 V in", "Power in #2", "+5V WAGO lever 2 (twisted pair with pin 2)", "205", "18–20"),
    5: ("GPIO 3", "I2C1 SCL", "Free (expansion)", "—", "", ""),
    6: ("GND", "Ground", "Power ground #1", "Power GND WAGO lever 3 (twisted pair with pin 9)", "175", "18–20"),
    7: ("GPIO 4", "", "Free", "—", "", ""),
    8: ("GPIO 14", "UART0 TXD", "GPS", "GPS RXD (crossover)", "110", "28–30"),
    9: ("GND", "Ground", "Power ground #2", "Power GND WAGO lever 3 (twisted pair with pin 6)", "175", "18–20"),
    10: ("GPIO 15", "UART0 RXD", "GPS", "GPS TXD (crossover)", "110", "28–30"),
    11: ("GPIO 17", "", "East button: scan", "action-button cradle 05i east switch", "145", "28–30"),
    12: ("GPIO 18", "PCM_CLK", "Microphone bit clock", "Base FFC trace 6 → lid trace 6 → mic SCK", "170", "28–30"),
    13: ("GPIO 27", "", "South button: back", "05i south switch", "145", "28–30"),
    14: ("GND", "Ground", "All 8 button grounds", "5-lever button GND WAGO (lever 5)", "145", "28–30"),
    15: ("GPIO 22", "", "Memory display chip select (active high)", "Base FFC trace 5 → lid trace 5 → display CS", "170", "28–30"),
    16: ("GPIO 23", "", "D-pad up", "D-pad cradle 05j switch UP", "145", "28–30"),
    17: ("3V3", "3.3 V", "GPS supply", "GPS VCC", "110", "28–30"),
    18: ("GPIO 24", "", "West button: listen", "05i west switch", "145", "28–30"),
    19: ("GPIO 10", "SPI0 MOSI", "Memory display data", "Base FFC trace 4 → lid trace 4 → display DI", "170", "28–30"),
    20: ("GND", "Ground", "NeoPixel Jewel ground", "Jewel GND", "125", "26–28"),
    21: ("GPIO 9", "SPI0 MISO", "Free", "—", "", ""),
    22: ("GPIO 25", "", "North button: ask", "05i north switch", "145", "28–30"),
    23: ("GPIO 11", "SPI0 SCLK", "Memory display clock", "Base FFC trace 3 → lid trace 3 → display CLK", "170", "28–30"),
    24: ("GPIO 8", "SPI0 CE0", "Free (kernel CE0; the display uses GPIO 22 as CS)", "—", "", ""),
    25: ("GND", "Ground", "GPS ground", "GPS GND", "110", "28–30"),
    26: ("GPIO 7", "SPI0 CE1", "Free", "—", "", ""),
    27: ("ID_SD", "HAT EEPROM", "Reserved", "—", "", ""),
    28: ("ID_SC", "HAT EEPROM", "Reserved", "—", "", ""),
    29: ("GPIO 5", "", "D-pad left", "05j switch LEFT", "145", "28–30"),
    30: ("GND", "Ground", "Free (second button ground if you use 2 × WAGO 221-413)", "—", "", ""),
    31: ("GPIO 6", "", "D-pad right", "05j switch RIGHT", "145", "28–30"),
    32: ("GPIO 12", "PWM0", "Reserved by the PWM audio overlay", "—", "", ""),
    33: ("GPIO 13", "PWM1", "Speaker audio", "#3885 speaker SIG", "100", "26–28"),
    34: ("GND", "Ground", "Memory display + mic ground", "Base FFC trace 2 → lid trace 2 → display GND, mic GND + L/R", "170", "28–30"),
    35: ("GPIO 19", "PCM_FS", "Microphone word select", "Base FFC trace 7 → lid trace 7 → mic WS", "170", "28–30"),
    36: ("GPIO 16", "RP1 PIO", "NeoPixel data", "Jewel DATA IN", "125", "26–28"),
    37: ("GPIO 26", "", "D-pad down", "05j switch DOWN", "145", "28–30"),
    38: ("GPIO 20", "PCM_DIN", "Microphone data", "Base FFC trace 8 → lid trace 8 → mic SD", "170", "28–30"),
    39: ("GND", "Ground", "Speaker ground", "#3885 speaker GND", "100", "26–28"),
    40: ("GPIO 21", "", "Free", "—", "", ""),
}

COLOR_NAMES = {
    "#F97316": "orange", "#DC2626": "red", "#374151": "black", "#111827": "black", "#1E293B": "black",
    "#0EA5E9": "blue", "#10B981": "green", "#2563EB": "blue", "#3B82F6": "blue", "#7C3AED": "violet",
    "#CA8A04": "yellow", "#D97706": "yellow", "#F59E0B": "white/orange", "#06B6D4": "cyan",
}

FFC_TRACES = [
    ("1", "3.3 V", "Display VIN + mic VDD", "1 (3V3)"),
    ("2", "GND", "Display GND + mic GND (mic L/R bridged to GND)", "34 (GND)"),
    ("3", "SPI0 SCLK", "Display CLK", "23 (GPIO 11)"),
    ("4", "SPI0 MOSI", "Display DI", "19 (GPIO 10)"),
    ("5", "Chip select", "Display CS (active high)", "15 (GPIO 22)"),
    ("6", "PCM_CLK", "Mic SCK", "12 (GPIO 18)"),
    ("7", "PCM_FS", "Mic WS", "35 (GPIO 19)"),
    ("8", "PCM_DIN", "Mic SD", "38 (GPIO 20)"),
    ("9–12", "—", "Not connected", "—"),
]

POWER_ROWS = [
    ("#5035 battery JST", "#4755 charger BATT JST", "factory lead", "—"),
    ("#4755 BATT +", "Pololu U3V70A (or U3V70F5) VIN (direct; do **not** use LOAD)", "160", "18–20"),
    ("#4755 GND", "Power GND WAGO lever 1", "105", "18–20"),
    ("Pololu GND + slide-switch center pin", "Power GND WAGO lever 2 (twisted)", "110 + 135", "18–20 / 26–28"),
    ("Power GND WAGO lever 3", "Pi pins 6 and 9 (2 wires, twisted)", "2 × 175", "18–20"),
    ("Slide-switch outer pin", "Pololu EN (switch closed = EN to GND = off)", "135", "26–28"),
    ("Pololu VOUT", "+5V WAGO lever 1", "90", "18–20"),
    ("+5V WAGO lever 2", "Pi pins 2 and 4 (2 wires, twisted)", "2 × 205", "18–20"),
    ("+5V WAGO lever 3", "#3885 speaker 3–5V + NeoPixel Jewel PWR (bare ends twisted)", "100 + 125", "26–28"),
]

CUT_LIST = [
    ("Lid", "Memory display → lid FFC adapter traces 1–5", 5, 80, "28–30"),
    ("Lid", "INMP441 mic → lid FFC adapter traces 1, 2, 6, 7, 8", 5, 105, "28–30"),
    ("Base", "Base FFC adapter traces 1–8 → Pi 5 header", 8, 170, "28–30"),
    ("Deck", "D-pad switches (5j) → GPIO", 4, 145, "28–30"),
    ("Deck", "Action-button switches (5i) → GPIO", 4, 145, "28–30"),
    ("Deck", "Switch grounds → 5-lever button WAGO", 8, 120, "28–30"),
    ("Deck", "Button WAGO → Pi pin 14", 1, 145, "28–30"),
    ("Deck", "GPS → GPIO", 4, 110, "28–30"),
    ("Deck", "#3885 speaker → GPIO / +5V WAGO", 3, 100, "26–28"),
    ("Deck", "NeoPixel Jewel → GPIO / +5V WAGO", 3, 125, "26–28"),
    ("Tub power", "#4755 BATT + → Pololu VIN", 1, 160, "18–20"),
    ("Tub power", "#4755 GND → GND WAGO", 1, 105, "18–20"),
    ("Tub power", "Pololu GND → GND WAGO", 1, 110, "18–20"),
    ("Tub power", "Pololu VOUT → +5V WAGO", 1, 90, "18–20"),
    ("Tub power", "+5V WAGO → Pi pins 2 + 4", 2, 205, "18–20"),
    ("Tub power", "GND WAGO → Pi pins 6 + 9", 2, 175, "18–20"),
    ("Tub power", "Slide switch → Pololu EN + GND WAGO", 2, 135, "26–28"),
]

POWER_MERMAID = """```mermaid
flowchart LR
    USB["USB-C 5 V in"] --> CHG["Adafruit #4755<br/>bq24074 charger"]
    BAT["Adafruit #5035<br/>3.7 V 10 Ah Li-ion"] <-->|JST| CHG
    CHG -->|"BATT+ (direct, 18–20 AWG)"| BOOST["Pololu U3V70A<br/>5 V boost, set to 5.15 V"]
    SW["Slide switch<br/>(SS12D00)"] -->|EN| BOOST
    BOOST -->|VOUT| P5["+5V WAGO 221-413"]
    P5 -->|"pins 2 + 4"| PI["Raspberry Pi 5"]
    P5 --> SPK["#3885 speaker 5 V"]
    P5 --> JEWEL["NeoPixel Jewel 5 V"]
    PI -->|"3.3 V pin 1"| LID3V["Memory display + mic"]
    PI -->|"3.3 V pin 17"| GPS3V["GPS"]
    CHG --- GND["Power GND WAGO 221-413"]
    BOOST --- GND
    SW --- GND
    GND -->|"pins 6 + 9"| PI
```"""

SIGNAL_MERMAID = """```mermaid
flowchart TB
    subgraph LID["Upper lid"]
        MAIN["Main display<br/>3.5-inch DSI touchscreen"]
        MEM["Memory display<br/>2.7-inch Sharp LCD (SPI)"]
        CAM["Camera Module 3"]
        MIC["INMP441 mic (I2S)"]
        LADP["Lid 12-pin FFC adapter"]
        MEM --> LADP
        MIC --> LADP
    end
    subgraph BASE["Base (tub + control deck)"]
        PI["Raspberry Pi 5"]
        BADP["Base 12-pin FFC adapter"]
        BTN["8 switches: action buttons + D-pad"]
        GPS["GPS (UART0) + patch antenna"]
        SPK["#3885 speaker (PWM)"]
        LED["NeoPixel Jewel (RP1 PIO)"]
    end
    MAIN -->|"300 mm FPC → CAM/DISP 1"| PI
    CAM -->|"300 mm FPC → CAM/DISP 0"| PI
    LADP -->|"250 mm 12-pin FFC through hinge"| BADP
    BADP -->|"8 wires: pins 1, 34, 23, 19, 15, 12, 35, 38"| PI
    BTN -->|"pins 11, 13, 22, 18, 16, 37, 29, 31; GND 14"| PI
    GPS -->|"pins 8, 10; 3.3 V 17; GND 25"| PI
    SPK -->|"pin 33; GND 39"| PI
    LED -->|"pin 36; GND 20"| PI
```"""


def load_colors() -> dict[int, str]:
    try:
        data = json.load(open(DATA, encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    out = {}
    for p in data.get("gpio_pins", []):
        try:
            out[int(p["pin"])] = (p.get("color") or "").upper()
        except (KeyError, ValueError, TypeError):
            continue
    return out


def check_against_data(colors: dict[int, str]) -> list[str]:
    problems = []
    if not colors:
        return problems
    for pin, row in PINS.items():
        used = row[3] != "—"
        marked = bool(colors.get(pin))
        if used != marked:
            problems.append(f"pin {pin}: WIRING says {'used' if used else 'free'}, project_data says {'used' if marked else 'free'}")
    return problems


def render() -> str:
    colors = load_colors()
    lines = [
        "<!-- Generated by docs/tools/build_wiring_md.py. Edit the script, not this file. -->",
        "# Wiring reference",
        "",
        "This page lists every electrical connection in GemmaDex. It is the reference for",
        "assembly steps 01–07. The diagrams in [README.md](README.md) show the same connections drawn out.",
        "",
        "Conventions:",
        "",
        "- **Pin numbers are physical header pins** (1–40). The GPIO numbers are BCM.",
        "- Every Pi-side wire ends in a single female crimp socket. Don't solder to the Pi header.",
        "- Wire lengths are cut lengths, including a service loop. Wire colors are suggestions.",
        "",
        "> [!WARNING]",
        "> Pins 1 and 17 are **3.3 V**. The microphone, the memory display and the GPS are 3.3 V parts,",
        "> and 5 V will destroy the microphone. Pins 2 and 4 are fed **from** the 5 V boost converter,",
        "> so never plug a USB-C supply into the Pi 5 itself. Charge only through the #4755 port.",
        "",
        "## Power",
        "",
        POWER_MERMAID,
        "",
        "The slide switch doesn't sit in series with the battery. It pulls the boost converter's `EN`",
        "pin to ground: switch closed = converter off. The charger stays connected to the",
        "battery so the pack charges whether the switch is on or off.",
        "",
        "| From | To | Cut length (mm) | AWG |",
        "|---|---|---:|---|",
    ]
    lines += [f"| {a} | {b} | {c} | {d} |" for a, b, c, d in POWER_ROWS]
    lines += [
        "",
        "Before you connect the Pi, plug in the battery and measure the +5V WAGO with a meter. With the switch on,",
        "turn the U3V70A trimmer to **5.15 V** (accept **5.10–5.20 V**); with the switch off it should read **0.00 V**.",
        "The drawings show the fixed 5 V U3V70F5, which has the same board and pinout; use one only if it reads at",
        "least 5.05 V.",
        "",
        "[docs/POWER.md](../POWER.md) explains the power path and its traps: the 2 A JST-PH battery plug, the charger's",
        "1.0 A default charge current, why GemmaDex won't boot from USB-C with a flat battery, the Pi's",
        "`PSU_MAX_CURRENT` setting, optional bulk capacitors and an optional third ground on pin 30.",
        "",
        "All power and signal cut lengths above are measured along the CAD harness paths (including a 25 mm service",
        "loop), with the three WAGO blocks standing entries-up in the open-sliding South bay rails.",
        "",
        "## Signals",
        "",
        SIGNAL_MERMAID,
        "",
        "## Raspberry Pi 5 40-pin header",
        "",
        "Odd pins are on the inner row and even pins on the outer row. Pin 1 has the square pad.",
        f"{sum(1 for v in PINS.values() if v[3] != '—')} pins are used and {sum(1 for v in PINS.values() if v[3] == '—')} are free.",
        "",
        "| Pin | Name | Function | Used for | Connects to | Wire | Cut (mm) | AWG |",
        "|---:|---|---|---|---|---|---:|---|",
    ]
    for pin in range(1, 41):
        name, fn, use, to, mm, awg = PINS[pin]
        col = COLOR_NAMES.get(colors.get(pin, ""), "") if to != "—" else ""
        lines.append(f"| {pin} | {name} | {fn} | {use} | {to} | {col} | {mm} | {awg} |")
    lines += [
        "",
        "## Lid ↔ base 12-pin FFC",
        "",
        "The memory display and microphone signals cross the hinge on one 250 mm, 12-pin, 0.5 mm",
        "pitch flat flex cable. It's a B-type cable, with contacts on opposite sides at the two ends.",
        "The cable runs between two FFC-to-DIP adapter boards. Because of the B-type cable, **trace",
        "numbers are the same at both ends**. Before you solder, mark the hole on each board that",
        "connects to trace 1, and check continuity end to end with a meter.",
        "",
        "| Trace | Signal | Lid side | Pi 5 pin (base side) |",
        "|---|---|---|---|",
    ]
    lines += [f"| {a} | {b} | {c} | {d} |" for a, b, c, d in FFC_TRACES]
    lines += [
        "",
        "Memory display (Adafruit #4694): wire header pads 1 `VIN`, 3 `GND`, 4 `CLK`, 5 `DI` and 6 `CS`.",
        "Leave every other pad unconnected. Microphone (INMP441): `VDD`, `GND`, `L/R` (to GND, left",
        "channel), `SCK`, `WS`, `SD`.",
        "",
        "## Peripherals on the base",
        "",
        "| Part | Pad | Destination |",
        "|---|---|---|",
        "| GPS breakout | VCC / GND / TXD / RXD / PPS | Pin 17 / pin 25 / pin 10 (RXD0) / pin 8 (TXD0) / not connected |",
        "| #3885 speaker | SIG / 3–5V / GND | Pin 33 (GPIO 13 PWM) / +5V WAGO lever 3 / pin 39 |",
        "| NeoPixel Jewel #2226 | PWR / GND / DATA IN / DATA OUT | +5V WAGO lever 3 / pin 20 / pin 36 (GPIO 16) / not connected |",
        "| Action-button switches (05i) | one leg each / other leg | east pin 11, south pin 13, north pin 22, west pin 18 / button WAGO |",
        "| D-pad switches (05j) | one leg each / other leg | UP pin 16, DOWN pin 37, LEFT pin 29, RIGHT pin 31 / button WAGO |",
        "| Button WAGO 221-415 | 4 levers of switch grounds + 1 lever out | Pin 14 |",
        "",
        "The switches are active-low. The software enables the Pi's internal pull-ups, so no resistors",
        "are needed. On each 4-leg SMD switch, solder two diagonally opposite legs.",
        "",
        "## Ribbon cables",
        "",
        "| Cable | From | To | Stock length | Routed length |",
        "|---|---|---|---|---|",
        "| Display FPC (22-pin ↔ 15-pin) | Main display | Pi 5 CAM/DISP 1 (the slot nearer the micro-HDMI ports) | 300 mm | ~288 mm |",
        "| Camera FPC (22-pin ↔ 15-pin) | Camera Module 3 | Pi 5 CAM/DISP 0 (the slot nearer the Ethernet jack) | 300 mm | ~263 mm |",
        "| 12-pin FFC, B-type | Lid FFC adapter | Base FFC adapter | 250 mm | ~111 mm |",
        "",
        "A 200 mm display cable is too short. Nothing is folded: the spare length of each ribbon lies",
        "loose in the lid (Steps 09–10). Go by the slot names printed on the Pi board. The display line in",
        "`/boot/firmware/config.txt` is `dtoverlay=waveshare_35DSI,35E`, with no `,dsi0` ending.",
        "`software/scripts/configure_pi_boot.sh` writes this line on a fresh install and keeps an existing one; run it",
        "with `DSI_PORT=1` to rewrite the line (`DSI_PORT=0` writes the `,dsi0` line for CAM/DISP 0). The slot names come from Raspberry Pi's documentation",
        "and have not been read off a real board for this guide: go by the label printed next to each slot.",
        "",
        "## Wire cut list",
        "",
        "| Group | Run | Qty | Cut (mm) | AWG |",
        "|---|---|---:|---:|---|",
    ]
    lines += [f"| {g} | {r} | {q} | {mm} | {awg} |" for g, r, q, mm, awg in CUT_LIST]
    lines += [""]
    return "\n".join(lines)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args()
    problems = check_against_data(load_colors())
    for p in problems:
        print("WARNING:", p, file=sys.stderr)
    text = render()
    if a.check:
        cur = open(OUT, encoding="utf-8").read() if os.path.exists(OUT) else ""
        if cur != text:
            print("WIRING.md is stale; run docs/tools/build_wiring_md.py", file=sys.stderr)
            return 1
        return 0
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as fp:
        fp.write(text)
    print("wrote", os.path.relpath(OUT, ROOT))
    return 0


if __name__ == "__main__":
    sys.exit(main())
