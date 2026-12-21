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

"""Bench test: draw a test card on the Sharp 2.7" Memory LCD (Adafruit #4694).

One-time setup on the Pi (scripts/setup_pi.sh does this):
    sudo raspi-config nonint do_spi 0      # enable SPI, then reboot
    ~/.venvs/gemmadex/bin/pip install adafruit-blinka adafruit-circuitpython-sharpmemorydisplay
Run:
    ~/.venvs/gemmadex/bin/python3 software/hardware_tests/test_sharp.py
Passes when you see a border, "GEMMADEX" and a seconds counter ticking up.

Note: Sharp panels must be refreshed about once a second even when nothing
changes (it flips an internal polarity bit). This loop does that.
"""
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # software/ (pins.py)

import board
import busio
import digitalio
from PIL import Image, ImageDraw, ImageFont

import adafruit_sharpmemorydisplay

from pins import SHARP_CS, SHARP_WIDTH, SHARP_HEIGHT


def font(size):
    for path in ("/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf",
                 "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"):
        try:
            return ImageFont.truetype(path, size)
        except OSError:
            continue
    return ImageFont.load_default()


def main():
    spi = busio.SPI(board.SCK, MOSI=board.MOSI)
    cs = digitalio.DigitalInOut(getattr(board, f"D{SHARP_CS}"))
    display = adafruit_sharpmemorydisplay.SharpMemoryDisplay(spi, cs, SHARP_WIDTH, SHARP_HEIGHT)

    big, small = font(40), font(18)
    start = time.time()
    print("Drawing test card. Ctrl+C to quit.")
    while True:
        img = Image.new("1", (SHARP_WIDTH, SHARP_HEIGHT), 1)   # 1 = light background
        d = ImageDraw.Draw(img)
        d.rectangle((4, 4, SHARP_WIDTH - 5, SHARP_HEIGHT - 5), outline=0, width=3)
        d.text((24, 40), "GEMMADEX", font=big, fill=0)
        d.text((24, 110), "Sharp 2.7in bench test", font=small, fill=0)
        d.text((24, 150), f"uptime {int(time.time() - start):>5d} s", font=small, fill=0)
        display.image(img)
        display.show()
        time.sleep(1.0)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
