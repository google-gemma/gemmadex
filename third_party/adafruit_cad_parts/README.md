# Adafruit CAD parts (third-party, MIT)

These meshes are reference models of Adafruit boards. The GemmaDex CAD builder
(`hardware/cad/build_gemmadex.py`) imports them to place the boards inside the
enclosure and to check clearances. None of them is a printed part.

- Upstream: <https://github.com/adafruit/Adafruit_CAD_Parts> (checked at commit `9f2a89f`, November 2026)
- License: MIT, Copyright (c) 2016 Adafruit Industries. See [`LICENSE`](LICENSE).
- Modifications: format conversion only. STEP files were converted to GLB, and files were renamed. The geometry is unchanged.

| File in this folder | Upstream folder | Adafruit product |
|---|---|---|
| `adafruit_2226_neopixel_jewel.glb` | `2226 NeoPixel Jewel/2226 NeoPixel Jewel.step` | #2226 NeoPixel Jewel (7 × 5050 RGB LED) |
| `adafruit_353_3cell_18650.glb` | `353 6600mAh Battery/353 6600mAh Battery.step` | #353 3 × 18650 pack. It stands in for the #5035 pack, which uses the same 3 × 18650 form. |
| `adafruit_3885_stemma_speaker.stl` | `3885 STEMMA Speaker/3885 STEMMA Speaker rev A.stl` | #3885 STEMMA Speaker |
| `adafruit_4755_bq24074.stl` | `4755 USB Solar Charger/4755 USB Solar Charger.stl` | #4755 bq24074 USB / DC / solar Li-ion charger |

Adafruit is a trademark of Adafruit Industries. The names are used here only to
identify the parts. This project is not affiliated with or endorsed by Adafruit.
