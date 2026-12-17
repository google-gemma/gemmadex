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
Raspberry Pi Camera Module 3 (Sony IMX708, Motorized PDAF Autofocus) &
Camera Module 2 (Sony IMX219, Fixed-Focus) controller for Gemmadex on Pi 5.

Features:
- Continuous PDAF autofocus (AfModeEnum.Continuous, AfRangeEnum.Full) during live
  640x480 viewfinder streaming on Camera Module 3 (imx708 / imx708_wide).
- Triggered autofocus cycle (autofocus_cycle() / --autofocus-on-capture 1) prior
  to still capture so 5-12 cm macro leaf, fungus, and insect shots lock sharp.
- Hardware ISP ScalerCrop / software digital zoom (1.0x - 3.0x) controlled by D-Pad.
- Graceful fallback to rpicam-still CLI and simulated specimen frames on Mac/desktop.
"""

import os
import subprocess
import time
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

import config

CAMERA_ROTATE_180 = os.environ.get("CAMERA_ROTATE_180", "1").strip().lower() in ("1", "true", "yes")


class GemmadexCamera:
    ZOOM_MIN = 1.0
    ZOOM_MAX = 3.0
    ZOOM_STEP = 0.5

    @staticmethod
    def _fit_cover_rgb(img: Any, target_w: int, target_h: int) -> Any:
        """Center-crops an RGB PIL image to target_w x target_h so aspect ratio is never distorted."""
        from PIL import Image

        src = img.convert("RGB")
        sw, sh = src.size
        if (sw, sh) == (target_w, target_h):
            return src
        if sw <= 0 or sh <= 0:
            return Image.new("RGB", (target_w, target_h), (24, 38, 28))
        scale = max(target_w / float(sw), target_h / float(sh))
        nw = max(target_w, int(round(sw * scale)))
        nh = max(target_h, int(round(sh * scale)))
        resized = src.resize((nw, nh), Image.Resampling.BILINEAR)
        x0 = (nw - target_w) // 2
        y0 = (nh - target_h) // 2
        return resized.crop((x0, y0, x0 + target_w, y0 + target_h))

    def __init__(
        self,
        output_dir: Optional[str] = None,
        still_size: Tuple[int, int] = (2304, 1296),
        preview_size: Optional[Tuple[int, int]] = None,
        enable_continuous_af: bool = True,
        mock_specimen_path: Optional[str] = None,
    ):
        if output_dir is None:
            output_dir = str(config.CAPTURES_DIR)
        self.output_dir = Path(output_dir)
        self.output_dir.mkdir(parents=True, exist_ok=True)
        self.still_size = still_size
        if preview_size is None:
            # Match main/sensor aspect ratio (e.g. 16:9 -> 960x540 on IMX708) with even dimensions
            # so PiSP lores downscaling applies zero anamorphic squeeze before display center-crop.
            aspect = float(still_size[0]) / float(max(1, still_size[1]))
            lores_h = 540
            lores_w = max(640, (int(round(lores_h * aspect)) // 2) * 2)
            self.preview_size = (lores_w, lores_h)
        else:
            self.preview_size = preview_size
        self.has_picam2 = False
        self.picam2: Optional[Any] = None

        self.sensor_model = "simulated"
        self.af_supported = False
        self.af_mode = "none"
        self.last_af_success: Optional[bool] = None
        self.last_lens_position: Optional[float] = None
        self.zoom_level: float = 1.0
        self._full_sensor_crop: Optional[Tuple[int, int, int, int]] = None
        self._af_enums: Optional[Any] = None

        # Optional reference image for realistic desktop/Mac live viewfinder preview
        if mock_specimen_path and os.path.exists(mock_specimen_path):
            self.mock_specimen_path = mock_specimen_path
        else:
            default_asset = Path(__file__).parent / "test_assets" / "cardinal.jpg"
            self.mock_specimen_path = str(default_asset) if default_asset.exists() else None

        self._init_picamera2(enable_continuous_af=enable_continuous_af)

    def _init_picamera2(self, enable_continuous_af: bool = True) -> None:
        try:
            from picamera2 import Picamera2
            try:
                from libcamera import controls as lc_controls
                self._af_enums = lc_controls
            except Exception:
                self._af_enums = None

            # Auto-discover whichever MIPI CSI port (CAM/DISP 0 or CAM/DISP 1) has Camera Module 3 attached!
            cam_idx = 0
            try:
                infos = Picamera2.global_camera_info() or []
                for idx_c, info_c in enumerate(infos):
                    if "imx708" in str(info_c.get("Model", "")).lower():
                        cam_idx = int(info_c.get("Num", idx_c))
                        break
                else:
                    if infos:
                        cam_idx = int(infos[0].get("Num", 0))
            except Exception:
                cam_idx = 0

            self.picam2 = Picamera2(cam_idx)
            props = getattr(self.picam2, "camera_properties", {}) or {}
            self.sensor_model = str(props.get("Model", "picamera2_sensor"))
            pixel_array = props.get("PixelArraySize")
            if pixel_array and len(pixel_array) == 2:
                self._full_sensor_crop = (0, 0, int(pixel_array[0]), int(pixel_array[1]))

            cam_ctrls = getattr(self.picam2, "camera_controls", {}) or {}
            self.af_supported = ("AfMode" in cam_ctrls) or ("imx708" in self.sensor_model.lower())

            cfg_kwargs = {}
            if CAMERA_ROTATE_180:
                # Camera Module 3 sits upside-down in the lid back: rotate 180 deg in the ISP
                # so the viewfinder, stills and saved specimens are all upright.
                from libcamera import Transform

                cfg_kwargs["transform"] = Transform(hflip=1, vflip=1)
            config = self.picam2.create_still_configuration(
                main={"size": self.still_size, "format": "RGB888"},
                lores={"size": self.preview_size, "format": "RGB888"},
                buffer_count=2,
                **cfg_kwargs,
            )
            self.picam2.configure(config)
            self.picam2.start()
            time.sleep(0.04)

            self.has_picam2 = True
            if self.af_supported and enable_continuous_af:
                self.enable_continuous_autofocus()

            af_tag = f"PDAF autofocus ({self.af_mode})" if self.af_supported else "fixed-focus"
            print(f"📷 Camera ({self.sensor_model}) initialized via Picamera2 [{af_tag}].")
        except Exception as e:
            self.picam2 = None
            self.has_picam2 = False
            print(f"⚠️ Picamera2 direct binding unavailable ({e}). Using rpicam-still / desktop fallback.")

    def build_af_controls(self, continuous: bool = True, macro_full_range: bool = True) -> Dict[str, Any]:
        """Constructs libcamera autofocus control dictionary for IMX708 Camera Module 3."""
        ctrls: Dict[str, Any] = {}
        if self._af_enums is not None:
            try:
                ctrls["AfMode"] = (
                    self._af_enums.AfModeEnum.Continuous
                    if continuous
                    else self._af_enums.AfModeEnum.Auto
                )
                if hasattr(self._af_enums, "AfRangeEnum"):
                    ctrls["AfRange"] = (
                        self._af_enums.AfRangeEnum.Full
                        if macro_full_range
                        else self._af_enums.AfRangeEnum.Normal
                    )
                if hasattr(self._af_enums, "AfSpeedEnum"):
                    ctrls["AfSpeed"] = self._af_enums.AfSpeedEnum.Fast
                return ctrls
            except Exception:
                pass
        # Numeric libcamera fallback constants (AfMode: 2=Continuous, 1=Auto; AfRange: 2=Full; AfSpeed: 1=Fast)
        ctrls["AfMode"] = 2 if continuous else 1
        ctrls["AfRange"] = 2 if macro_full_range else 0
        ctrls["AfSpeed"] = 1
        return ctrls

    def enable_continuous_autofocus(self) -> bool:
        """Enables continuous phase-detect autofocus across full macro-to-infinity range."""
        if not self.has_picam2 or not self.picam2 or not self.af_supported:
            return False
        try:
            ctrls = self.build_af_controls(continuous=True, macro_full_range=True)
            self.picam2.set_controls(ctrls)
            self.af_mode = "continuous_full"
            return True
        except Exception as e:
            print(f"⚠️ Could not enable continuous AF: {e}")
            return False

    def trigger_autofocus(self) -> Dict[str, Any]:
        """Runs an explicit PDAF focus lock cycle before capturing a still specimen photo."""
        t0 = time.monotonic()
        if self.has_picam2 and self.picam2 and self.af_supported:
            try:
                locked = bool(self.picam2.autofocus_cycle())
                meta = {}
                try:
                    meta = self.picam2.capture_metadata() or {}
                except Exception:
                    meta = {}
                lens_pos = meta.get("LensPosition")
                self.last_af_success = locked
                self.last_lens_position = float(lens_pos) if lens_pos is not None else None
                # Restore continuous tracking for subsequent live preview frames
                self.enable_continuous_autofocus()
                return {
                    "supported": True,
                    "locked": locked,
                    "lens_position": self.last_lens_position,
                    "approx_distance_cm": (
                        round(100.0 / self.last_lens_position, 1)
                        if self.last_lens_position and self.last_lens_position > 0.05
                        else None
                    ),
                    "elapsed_ms": int((time.monotonic() - t0) * 1000),
                }
            except Exception as e:
                print(f"⚠️ Camera Module 3 autofocus_cycle failed: {e}")
                self.last_af_success = False
                return {
                    "supported": True,
                    "locked": False,
                    "lens_position": None,
                    "approx_distance_cm": None,
                    "elapsed_ms": int((time.monotonic() - t0) * 1000),
                }

        # Desktop / fixed-focus fallback
        self.last_af_success = True
        self.last_lens_position = 4.5  # ~22 cm simulated botanical distance
        return {
            "supported": False,
            "locked": True,
            "lens_position": self.last_lens_position,
            "approx_distance_cm": 22.2,
            "elapsed_ms": int((time.monotonic() - t0) * 1000),
        }

    def set_zoom(self, zoom: float) -> float:
        """Sets digital viewfinder/capture zoom between 1.0x and 3.0x."""
        self.zoom_level = round(min(max(float(zoom), self.ZOOM_MIN), self.ZOOM_MAX), 2)
        if self.has_picam2 and self.picam2 and self._full_sensor_crop:
            _, _, full_w, full_h = self._full_sensor_crop
            crop_w = int(full_w / self.zoom_level)
            crop_h = int(full_h / self.zoom_level)
            x0 = (full_w - crop_w) // 2
            y0 = (full_h - crop_h) // 2
            try:
                self.picam2.set_controls({"ScalerCrop": (x0, y0, crop_w, crop_h)})
            except Exception as e:
                print(f"⚠️ ScalerCrop zoom update skipped: {e}")
        return self.zoom_level

    def step_zoom(self, direction: int) -> float:
        """Increments (+1) or decrements (-1) digital zoom by ZOOM_STEP."""
        return self.set_zoom(self.zoom_level + (direction * self.ZOOM_STEP))

    def _apply_software_zoom(self, img: Any) -> Any:
        if self.zoom_level <= 1.01:
            return img
        from PIL import Image
        w, h = img.size
        cw = max(16, int(w / self.zoom_level))
        ch = max(16, int(h / self.zoom_level))
        x0 = (w - cw) // 2
        y0 = (h - ch) // 2
        return img.crop((x0, y0, x0 + cw, y0 + ch)).resize((w, h), Image.Resampling.BILINEAR)

    def get_preview_frame(self, width: int = 640, height: int = 480) -> Any:
        """Returns a 1:1 aspect-correct (center-cropped) PIL.Image RGB frame for the DSI viewfinder."""
        from PIL import Image, ImageDraw

        if self.has_picam2 and self.picam2:
            try:
                try:
                    img = self.picam2.capture_image("lores").convert("RGB")
                except Exception:
                    arr = self.picam2.capture_array("lores")
                    # Picamera2 DRM 'RGB888' stores [B, G, R] in memory
                    img = Image.fromarray(arr[..., ::-1]).convert("RGB")
                return self._fit_cover_rgb(img, width, height)
            except Exception as e:
                print(f"⚠️ Live preview capture error: {e}")

        # Simulated viewfinder frame on desktop/Mac
        if self.mock_specimen_path and os.path.exists(self.mock_specimen_path):
            try:
                base = Image.open(self.mock_specimen_path).convert("RGB")
                base = self._fit_cover_rgb(base, width, height)
                return self._apply_software_zoom(base)
            except Exception:
                pass

        img = Image.new("RGB", (width, height), color=(24, 38, 28))
        draw = ImageDraw.Draw(img)
        draw.rectangle([24, 24, width - 24, height - 24], outline=(82, 168, 104), width=2)
        draw.text((40, 38), "GEMMADEX LIVE VIEWFINDER (SIMULATED IMX708)", fill=(165, 240, 175))
        return self._apply_software_zoom(img)

    @staticmethod
    def build_rpicam_cmd(
        filepath: Path,
        width: int,
        height: int,
        autofocus: bool = True,
    ) -> list:
        """Builds rpicam-still CLI arguments with Camera Module 3 autofocus support."""
        if autofocus:
            return [
                "rpicam-still",
                "-o", str(filepath),
                "--width", str(width),
                "--height", str(height),
                "-t", "650",
                "--autofocus-mode", "auto",
                "--autofocus-range", "full",
                "--autofocus-on-capture", "1",
                "-n",
                *(["--rotation", "180"] if CAMERA_ROTATE_180 else []),
            ]
        return [
            "rpicam-still",
            "-o", str(filepath),
            "--width", str(width),
            "--height", str(height),
            "-t", "300",
            "--immediate",
            "-n",
            *(["--rotation", "180"] if CAMERA_ROTATE_180 else []),
        ]

    def capture_frame(
        self,
        filename: Optional[str] = None,
        width: int = 1280,
        height: int = 960,
        autofocus: bool = True,
    ) -> str:
        """
        Captures a crisp still image from Camera Module 3 (with PDAF focus lock)
        or Camera Module 2, falling back cleanly to simulated specimen generation
        when no physical camera is attached.
        """
        if not filename:
            filename = f"scan_{int(time.time() * 1000)}.jpg"

        filepath = self.output_dir / filename

        if self.has_picam2 and self.picam2:
            try:
                if autofocus and self.af_supported:
                    self.trigger_autofocus()
                self.picam2.capture_file(str(filepath))
                return str(filepath)
            except Exception as e:
                print(f"⚠️ Picamera2 capture failed: {e}")

        # Try rpicam-still with Camera Module 3 autofocus first, then fixed-focus fallback
        cli_attempts = [True, False] if autofocus else [False]
        for use_af in cli_attempts:
            cmd = self.build_rpicam_cmd(filepath, width, height, autofocus=use_af)
            try:
                subprocess.run(cmd, check=True, capture_output=True, timeout=6)
                if filepath.exists() and filepath.stat().st_size > 0:
                    return str(filepath)
            except FileNotFoundError:
                break
            except Exception as e:
                if not use_af:
                    print(f"ℹ️ Hardware camera not detected ({e}). Using simulated nature specimen.")

        self._generate_fallback_image(filepath, width, height)
        return str(filepath)

    def _generate_fallback_image(self, filepath: Path, width: int = 1280, height: int = 960) -> None:
        """Creates a placeholder specimen photo when no physical camera is connected."""
        try:
            from PIL import Image, ImageDraw
            if self.mock_specimen_path and os.path.exists(self.mock_specimen_path):
                img = Image.open(self.mock_specimen_path).convert("RGB")
                img = img.resize((width, height), Image.Resampling.LANCZOS)
                img = self._apply_software_zoom(img)
                img.save(filepath, "JPEG", quality=90)
                return

            img = Image.new("RGB", (width, height), color=(34, 49, 34))
            draw = ImageDraw.Draw(img)
            draw.rectangle([80, 80, width - 80, height - 80], outline=(100, 200, 100), width=4)
            draw.line([width // 2 - 40, height // 2, width // 2 + 40, height // 2], fill=(255, 60, 60), width=3)
            draw.line([width // 2, height // 2 - 40, width // 2, height // 2 + 40], fill=(255, 60, 60), width=3)
            draw.text((110, 110), "GEMMADEX FIELD VIEWFINDER (IMX708 AF SIMULATOR)", fill=(150, 255, 150))
            draw.text((110, 145), f"ZOOM: {self.zoom_level:.1f}x | AF RANGE: MACRO-FULL", fill=(255, 210, 110))
            img.save(filepath, "JPEG", quality=88)
        except Exception:
            with open(filepath, "wb") as f:
                f.write(
                    b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x01\x00H\x00H\x00\x00"
                    b"\xff\xdb\x00C\x00\x08\x06\x06\x07\x06\x05\x08\x07\x07\x07\t\t"
                    b"\x08\n\x0c\x14\r\x0c\x0b\x0b\x0c\x19\x12\x13\x0f\x14\x1d\x1a"
                    b"\x1f\x1e\x1d\x1a\x1c\x1c $.' \",#\x1c\x1c(7),01444\x1f'9=82<.342"
                    b"\xff\xc0\x00\x0b\x08\x00\x01\x00\x01\x01\x01\x11\x00\xff\xc4"
                    b"\x00\x1f\x00\x00\x01\x05\x01\x01\x01\x01\x01\x01\x00\x00\x00"
                    b"\x00\x00\x00\x00\x00\x01\x02\x03\x04\x05\x06\x07\x08\t\n\x0b"
                    b"\xff\xda\x00\x08\x01\x01\x00\x00?\x00\xbf\x00\xff\xd9"
                )

    def get_status(self) -> Dict[str, Any]:
        return {
            "has_picam2": self.has_picam2,
            "sensor_model": self.sensor_model,
            "af_supported": self.af_supported,
            "af_mode": self.af_mode,
            "last_af_success": self.last_af_success,
            "last_lens_position": self.last_lens_position,
            "zoom_level": self.zoom_level,
        }

    def close(self) -> None:
        if self.has_picam2 and self.picam2:
            try:
                self.picam2.stop()
                self.picam2.close()
            except Exception:
                pass
            self.has_picam2 = False
            self.picam2 = None
