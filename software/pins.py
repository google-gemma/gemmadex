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

"""GemmaDex pin map: single source of truth for bench tests and runtime I/O.

BCM GPIO numbers (used by gpiozero / Blinka / spidev). Physical 40-pin header
numbers are noted in comments.

Control deck (8 switches: cross D-pad + 4 action buttons; upper-left pill 05e+05n is a passive accent badge):
  GPIO 17 (Pin 11) -> BTN_EAST      East  (SCAN):   Tap = snap photo & identify | Hold (>=0.45s) = ASK (voice push-to-talk)
  GPIO 27 (Pin 13) -> BTN_SOUTH      South (BACK):   Tap = back / viewfinder     | Hold (>=0.45s) = LISTEN (Perch, 5 s)
  GPIO 25 (Pin 22) -> BTN_NORTH      North (ASK):    Tap or hold = ask a general or specimen question (voice Q&A)
  GPIO 24 (Pin 18) -> BTN_WEST      West  (LISTEN): Tap = listen to birdsong (Perch, 5 s) | Hold (>=0.45s) = ASK
                     (BTN_PILL is kept as a legacy alias for BTN_WEST on GPIO 24)
  GPIO 23 (Pin 16) -> DPAD_UP    Scroll memory-display notes up / zoom in / mode up
  GPIO 26 (Pin 37) -> DPAD_DOWN  Scroll memory-display notes down / zoom out / mode down
  GPIO 5  (Pin 29) -> DPAD_LEFT  Previous sighting or candidate (PREV)
  GPIO 6  (Pin 31) -> DPAD_RIGHT Next sighting or candidate (NEXT)

Status light:
  GPIO 16 (Pin 36) -> NeoPixel Jewel 7 (Adafruit #2226) via the RP1 PIO ws2812 driver
                      (character device /dev/gemmadex_leds; see software/README.md)

Audio (default build, matches scripts/configure_pi_boot.sh):
  GPIO 12, 13 (Pins 32, 33)          PWM audio via `dtoverlay=audremap-pi5,pins_12_13` -> mono speaker (Adafruit #3885)
  GPIO 18, 19, 20 (Pins 12, 35, 38)  I2S MEMS microphone (INMP441-class) via `dtoverlay=googlevoicehat-soundcard`
  The I2S_AMP_* constants below describe an alternative MAX98357A I2S amplifier build
  (GPIO 21 / Pin 40); the default boot configuration does not use it.

Display bus:
  GPIO 10, 11, 22 (Pins 19, 23, 15)  SPI0 for the Sharp 2.7" memory display (Adafruit #4694)

UART0:
  GPIO 14, 15 (Pins 8, 10)           NMEA GPS module (auto-baud: 9600, 38400 or 115200)

Kept free on purpose:
  GPIO 2, 3   (Pins 3, 5)            I2C1, reserved for expansion (fuel gauge, sensors)
"""

from typing import Dict

# Canonical BCM GPIO constants for the cross D-pad + 4-button action cluster (north / east / south / west)
BTN_EAST = 17       # Physical Pin 11 — East  (SCAN / Snap Image)
BTN_SOUTH = 27      # Physical Pin 13 — South (BACK / Journal)
BTN_NORTH = 25      # Physical Pin 22 — North (ASK / General Voice Question)
BTN_PILL = 24       # Physical Pin 18 — West  (BTN_WEST; BTN_PILL kept as legacy alias)
BTN_WEST = BTN_PILL # Physical Pin 18 — West  (Dedicated Birdsong Listen button)
DPAD_UP = 23     # Physical Pin 16
DPAD_DOWN = 26   # Physical Pin 37
DPAD_LEFT = 5    # Physical Pin 29
DPAD_RIGHT = 6   # Physical Pin 31

# Backwards-compatible action pin aliases (matching gemmadex.py & earlier scripts)
SCAN = BTN_EAST
ASK = BTN_NORTH
LISTEN = BTN_WEST
BACK = BTN_SOUTH
PILL = BTN_PILL
MODE = BTN_PILL
PREV = DPAD_LEFT
NEXT = DPAD_RIGHT

# Eight unique BCM GPIO switch inputs on the 4-button + D-pad deck
# (each: GPIO <-> 12 mm tactile switch in a printed cradle <-> shared GND on Pin 14).
# gpiozero enables internal pull-ups automatically; no external resistors required.
BUTTONS: Dict[str, int] = {
    "BTN_EAST":      BTN_EAST,       # Pin 11  East:  Tap = SCAN | Hold (>=0.45s) = ASK
    "BTN_SOUTH":      BTN_SOUTH,       # Pin 13  South: Tap = BACK | Hold (>=0.45s) = LISTEN
    "BTN_NORTH":      BTN_NORTH,       # Pin 22  North: Tap / Hold = ASK (General or Specimen Voice Q&A!)
    "BTN_PILL":   BTN_PILL,    # Pin 18  West (BTN_WEST; legacy BTN_PILL key): Tap = LISTEN | Hold = ASK
    "DPAD_UP":    DPAD_UP,     # Pin 16  Scroll up / Digital zoom in
    "DPAD_DOWN":  DPAD_DOWN,   # Pin 37  Scroll down / Digital zoom out
    "DPAD_LEFT":  DPAD_LEFT,   # Pin 29  Previous entry / candidate (PREV)
    "DPAD_RIGHT": DPAD_RIGHT,  # Pin 31  Next entry / candidate (NEXT)
}

# Backwards-compatible lookup table combining canonical names and aliases.
BUTTON_ALIASES: Dict[str, int] = {
    **BUTTONS,
    "BTN_WEST":  BTN_WEST,
    "SCAN":   SCAN,
    "LISTEN": LISTEN,
    "PREV":   PREV,
    "NEXT":   NEXT,
    "ASK":    ASK,
    "BACK":   BACK,
    "PILL":   PILL,
    "MODE":   MODE,
}

# Timing constants for tap-vs-hold disambiguation and Kuhn integrator switch debounce
HOLD_THRESHOLD_S = 0.45
DEBOUNCE_S = 0.030               # Minimum press-to-press refractory window (30 ms)
DEBOUNCE_PRESS_MS = 16.0         # Continuous LOW settle time to assert PRESSED (4 samples @ 250 Hz)
DEBOUNCE_RELEASE_MS = 20.0       # Continuous HIGH settle time to assert RELEASED (5 samples @ 250 Hz)
GPIO_SCAN_HZ = 250.0             # Hardware GPIO level-sampling rate (4 ms period)
DPAD_REPEAT_DELAY_S = 0.40
DPAD_REPEAT_INTERVAL_S = 0.12

# Physical 40-pin header numbers for each switch (for live bench diagnostics)
BUTTON_HEADER_PINS: Dict[str, int] = {
    "BTN_EAST": 11,       # Red cap (East)
    "BTN_SOUTH": 13,       # Blue cap (South)
    "BTN_NORTH": 22,       # Yellow cap (North)
    "BTN_PILL": 18,    # BTN_WEST Black cap (West)
    "BTN_WEST": 18,       # Black cap (West)
    "DPAD_UP": 16,
    "DPAD_DOWN": 37,
    "DPAD_LEFT": 29,
    "DPAD_RIGHT": 31,
}

BUTTON_GND_PIN = 14  # Physical header pin used for shared switch ground

# Light Gem (#2226 NeoPixel Jewel 7 on RP1 PIO GPIO 16, Pin 36) + legacy STATUS_LED alias
NEOPIXEL_PIN = 16    # Physical Pin 36 (RP1 PIO ws2812-pio DATA IN -> #2226 NeoPixel Jewel 7)
NEOPIXEL_COUNT = 7   # Center LED + 6 outer ring LEDs on #2226 Jewel
NEOPIXEL_DEV = "/dev/gemmadex_leds"
SPEAKER_PWM_PIN = 13 # Physical Pin 33 (audremap-pi5 AAUD_RIGHT -> #3885 STEMMA Speaker SIG)
STATUS_LED = 12      # Legacy alias only: GPIO 12 / Pin 32 is used by audremap-pi5 PWM audio in the default build
LED_GND_PIN = 20     # Physical Pin 20 (#2226 Jewel GND)

# I2S audio bus. Default build: I2S MEMS mic only (BCLK/LRCLK/DOUT). The AMP constants describe the
# alternative MAX98357A amplifier build (Adafruit #3006) and are unused by the default boot config.
I2S_BCLK = 18        # Physical Pin 12 (PCM_CLK shared bit clock)
I2S_LRCLK = 19       # Physical Pin 35 (PCM_FS shared word select)
I2S_MIC_DOUT = 20    # Physical Pin 38 (PCM_DIN from I2S MEMS mic)
I2S_AMP_DIN = 21     # Physical Pin 40 (PCM_DOUT to #3006 MAX98357A speaker amp)
I2S_AMP_VIN_PIN = 4  # Physical Pin 4  (5V supply to MAX98357A; shared w/ Pin 2 Pololu 5V rail)
I2S_AMP_GND_PIN = 39 # Physical Pin 39 (GND for MAX98357A)
I2S_MIC_VIN_PIN = 1  # Physical Pin 1  (3.3V; the INMP441 shares lid FFC trace 1 with the memory display)
I2S_MIC_GND_PIN = 34 # Physical Pin 34 (lid ground on FFC trace 2, shared with the memory display)

# Power Header Pins (Pololu U3V70A boost set to 5.15 V, ~2.2 A burst -> Pi 5; see docs/POWER.md)
POWER_5V_PINS = (2, 4)
POWER_GND_PINS = (6, 9)

# Adafruit #4694 Sharp 2.7" Memory Display (400x240 1-bit reflective LCD on SPI0)
SHARP_CS = 22        # Physical Pin 15 (Active-HIGH chip select)
SHARP_MOSI = 10      # Physical Pin 19 (SPI0 MOSI / DI)
SHARP_CLK = 11       # Physical Pin 23 (SPI0 SCLK)
SHARP_VIN_PIN = 1    # Physical Pin 1  (3.3V logic & panel supply)
SHARP_GND_PIN = 34   # Physical Pin 34 (lid ground on FFC trace 2; Pin 20 is the NeoPixel Jewel ground)
SHARP_SPI_BUS = 0
SHARP_SPI_DEV = 0
SHARP_BAUDRATE = 2_000_000
SHARP_WIDTH, SHARP_HEIGHT = 400, 240

# Internal Sky-Facing NMEA GPS Module (Adafruit #4415 Mini GPS PA1010D or #4279/#746 Ultimate GPS v3)
GPS_UART_TX = 14     # Physical Pin 8  (Pi 5 UART0 TXD -> GPS RX)
GPS_UART_RX = 15     # Physical Pin 10 (Pi 5 UART0 RXD <- GPS TX)
GPS_VIN_PIN = 17     # Physical Pin 17 (3.3V supply, ~22 mA; Pin 1 feeds the lid: memory display + microphone)
GPS_GND_PIN = 25     # Physical Pin 25 (Dedicated Ground on 40-pin header)
GPS_BAUDRATE = 9600


def resolve_button_pin(name: str) -> int:
    """Resolve either a canonical switch name (e.g. 'BTN_EAST') or legacy alias ('SCAN')."""
    key = name.strip().upper()
    if key not in BUTTON_ALIASES:
        raise KeyError(f"Unknown button '{name}'. Valid names: {sorted(BUTTON_ALIASES)}")
    return BUTTON_ALIASES[key]
