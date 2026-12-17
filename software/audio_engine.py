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
Audio engine for GemmaDex:
- Microphone recording via sounddevice
- Offline speech-to-text via faster-whisper (tiny.en, INT8 on CPU)
- Offline neural text-to-speech: a Piper VITS voice (default `en_US-bryce-medium`)
  run in-process with ONNX Runtime, phonemized by the `espeak-ng --ipa` CLI, with
  clause-level streaming so the first words play quickly.
"""

import io
import json
import math
import os
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
import unicodedata
from pathlib import Path
from typing import Any, Optional

import numpy as np
from scipy.io import wavfile

import config

try:
    import sounddevice as sd
except Exception:
    sd = None

DEFAULT_VOICE_NAMES = (
    "en_US-bryce-medium.onnx",
    "en_US-kristin-medium.onnx",
    "en_US-norman-medium.onnx",
    "en_US-ljspeech-medium.onnx",
)


class GemmadexAudio:
    def __init__(
        self,
        piper_bin: str = "piper",
        piper_model: Optional[str] = None,
        whisper_model_size: str = "tiny.en",
        sample_rate: int = 16000,
        light_bar: Optional[Any] = None,
    ):
        self.sample_rate = sample_rate
        self.light_bar = light_bar

        # Optional legacy Piper CLI path (only used if in-process ONNX Runtime + espeak-ng is unavailable)
        resolved_piper = os.getenv("PIPER_BIN") or piper_bin
        if resolved_piper == "piper" and not shutil.which("piper"):
            cand_bin = Path(sys.executable).resolve().parent / "piper"
            if cand_bin.exists():
                resolved_piper = str(cand_bin)
        self.piper_bin = resolved_piper
        self.espeak_bin = shutil.which("espeak-ng") or (
            "/usr/bin/espeak-ng" if os.path.exists("/usr/bin/espeak-ng") else None
        )

        # Resolve the Piper VITS voice (.onnx + .onnx.json); see docs/MODELS.md
        search_dirs = [str(d) for d in config.model_search_dirs("piper", "PIPER_DIR")]
        candidate_models = [piper_model, os.getenv("PIPER_MODEL")]
        for d in search_dirs:
            if not d:
                continue
            for vname in DEFAULT_VOICE_NAMES:
                candidate_models.append(os.path.join(d, vname))
        self.piper_model = next((m for m in candidate_models if m and os.path.exists(m)), None)

        # Initialize Whisper offline STT model (cached under GEMMADEX_MODELS_DIR/whisper)
        print(f"🎙️ Loading offline Whisper model ({whisper_model_size})...")
        try:
            from faster_whisper import WhisperModel

            whisper_root = os.getenv("WHISPER_DOWNLOAD_ROOT") or str(config.model_dir("whisper"))
            # Prefer the pinned copy from scripts/download_models.py (works fully offline).
            local_dir = Path(whisper_root) / f"faster-whisper-{whisper_model_size}"
            model_ref = str(local_dir) if (local_dir / "model.bin").is_file() else whisper_model_size
            try:
                os.makedirs(whisper_root, exist_ok=True)
            except OSError:
                whisper_root = None
            self.whisper = WhisperModel(
                model_ref, device="cpu", compute_type="int8", download_root=whisper_root
            )
            self.has_whisper = True
            print("✅ Whisper STT ready.")
        except Exception as e:
            print(f"⚠️ Faster-Whisper initialization failed ({e}). Voice query parsing will be limited.")
            self.has_whisper = False

        self.tts_engine = os.getenv("TTS_ENGINE", "onnx_vits")
        self._tts_lock = threading.Lock()
        self._play_lock = threading.Lock()
        self._playback_gen = 0
        self._pinctrl_bin = shutil.which("pinctrl") or (
            "/usr/bin/pinctrl" if os.path.exists("/usr/bin/pinctrl") else None
        )
        # Immediately park Pi 5 RP1 PWM pins (GPIO 12/13) at solid 0V while idle so #3885 Class-D amp is dead silent
        self._set_rp1_speaker_pwm(False)

        self._ort_session = None
        self._vits_cfg: Optional[dict] = None
        self._piper_proc: Optional[subprocess.Popen] = None
        self._init_onnx_vits()

    def _init_onnx_vits(self):
        """Loads VITS .onnx voice directly into ONNX Runtime (MIT) with 1-token warmup."""
        if not self.piper_model or not os.path.exists(self.piper_model):
            return
        cfg_path = f"{self.piper_model}.json"
        if not os.path.exists(cfg_path) or not self.espeak_bin:
            self._init_persistent_piper()
            return
        try:
            import onnxruntime as ort

            with open(cfg_path, "r", encoding="utf-8") as f:
                self._vits_cfg = json.load(f)
            opts = ort.SessionOptions()
            opts.intra_op_num_threads = int(os.getenv("GEMMADEX_TTS_THREADS", "3"))
            opts.inter_op_num_threads = 1
            self._ort_session = ort.InferenceSession(
                self.piper_model,
                sess_options=opts,
                providers=["CPUExecutionProvider"],
            )
            # Warmup 1 short token so weights and memory arenas are hot in RAM
            _ = self._synth_clause_f32("Ready.")
            print(f"✅ Native ONNX VITS Field Narrator warm ({Path(self.piper_model).name}).")
        except Exception as e:
            print(f"ℹ️ Native ONNX VITS init fallback ({e})")
            self._ort_session = None
            self._vits_cfg = None
            self._init_persistent_piper()

    def _init_persistent_piper(self):
        """Optional fallback if an external `piper` CLI binary is installed."""
        if not self.piper_model or not os.path.exists(self.piper_model):
            return
        if not shutil.which(self.piper_bin) and not os.path.exists(self.piper_bin):
            return
        try:
            self._piper_proc = subprocess.Popen(
                [self.piper_bin, "--model", self.piper_model, "--json-input", "--quiet"],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                text=True,
                bufsize=1,
            )
            warmup_wav = "/tmp/gemmadex_piper_warmup.wav"
            req = json.dumps({"text": "Ready.", "output_file": warmup_wav})
            self._piper_proc.stdin.write(req + "\n")
            self._piper_proc.stdin.flush()
            self._piper_proc.stdout.readline()
            print("✅ Persistent Piper CLI TTS daemon warm.")
        except Exception:
            self._piper_proc = None

    def has_input_device(self) -> bool:
        """Returns True only when a real audio input device (microphone) is connected."""
        if sd is not None:
            try:
                default_in = sd.default.device[0] if isinstance(sd.default.device, (list, tuple)) else sd.default.device
                if default_in is not None and int(default_in) >= 0:
                    info = sd.query_devices(int(default_in), "input")
                    if int(info.get("max_input_channels", 0)) > 0:
                        return True
                devices = sd.query_devices()
                if isinstance(devices, dict):
                    if int(devices.get("max_input_channels", 0)) > 0:
                        return True
                elif any(int(d.get("max_input_channels", 0)) > 0 for d in devices):
                    return True
            except Exception:
                pass
        cards_path = Path("/proc/asound/cards")
        if cards_path.exists():
            try:
                txt = cards_path.read_text(encoding="utf-8", errors="ignore").lower()
                return any(k in txt for k in ("adau7002", "voicehat", "i2s", "usb-audio", "mic"))
            except Exception:
                return False
        return False

    def has_output_device(self) -> bool:
        """Returns True only when a real usable audio output device (speaker/amp) is connected."""
        if sd is not None:
            try:
                default_out = sd.default.device[1] if isinstance(sd.default.device, (list, tuple)) else sd.default.device
                if default_out is not None and int(default_out) >= 0:
                    info = sd.query_devices(int(default_out), "output")
                    if int(info.get("max_output_channels", 0)) > 0:
                        return True
                devices = sd.query_devices()
                if isinstance(devices, dict):
                    if int(devices.get("max_output_channels", 0)) > 0:
                        return True
                elif any(int(d.get("max_output_channels", 0)) > 0 for d in devices):
                    return True
            except Exception:
                pass
        # Check non-HDMI ALSA cards (e.g. Pi 5 `RP1AudioOut` on GPIO 13 when PipeWire holds hw:2,0 open!)
        cards_path = Path("/proc/asound/cards")
        if cards_path.exists():
            try:
                lines = [ln.strip() for ln in cards_path.read_text(encoding="utf-8", errors="ignore").splitlines() if ln.strip()]
                return any("vc4-hdmi" not in ln.lower() for ln in lines if ln[0].isdigit())
            except Exception:
                return False
        return False

    @staticmethod
    def _pcm_to_mono_f32(pcm: np.ndarray) -> np.ndarray:
        """Converts arbitrary WAV PCM array (S32_LE / S16_LE / float32, mono or stereo) to Left-mono float32."""
        if pcm is None or len(pcm) == 0:
            return np.zeros(0, dtype=np.float32)
        if pcm.ndim > 1:
            # INMP441 has L/R bridged to GND -> active MEMS data is strictly on Channel 0 (Left)!
            left = pcm[:, 0]
            # Fallback if Channel 0 is all zeros and Channel 1 has signal
            if np.max(np.abs(left)) == 0 and pcm.shape[1] > 1:
                left = pcm[:, 1]
            pcm = left
        if pcm.dtype == np.float32 or pcm.dtype == np.float64:
            return pcm.astype(np.float32).flatten()
        if pcm.dtype == np.int32:
            return (pcm.astype(np.float32) / 2147483648.0).flatten()
        if pcm.dtype == np.int16:
            return (pcm.astype(np.float32) / 32768.0).flatten()
        if pcm.dtype == np.uint8:
            return ((pcm.astype(np.float32) - 128.0) / 128.0).flatten()
        return pcm.astype(np.float32).flatten()

    @staticmethod
    def _condition_mic_f32(arr: np.ndarray, sr: int) -> np.ndarray:
        """Strips INMP441 I2S DC offset (70 Hz HPF) and applies clean soft-knee gain normalization."""
        if arr is None or len(arr) < 32:
            return np.zeros(0, dtype=np.float32) if arr is None else arr.astype(np.float32)
        y = arr.astype(np.float32) - float(np.mean(arr))
        try:
            from scipy.signal import butter, sosfilt
            nyq = 0.5 * max(8000, int(sr))
            if 70.0 < nyq * 0.9:
                sos_hp = butter(2, 70.0 / nyq, btype="highpass", output="sos")
                y = sosfilt(sos_hp, y).astype(np.float32)
        except Exception:
            pass
        peak = float(np.max(np.abs(y)))
        # Boost quiet arm's-length MEMS mic speech/birdsong cleanly (up to +20 dB / 10x) without amplifying pure silence
        if 0.002 < peak < 0.35:
            gain = min(10.0, 0.55 / peak)
            y = np.tanh(y * gain * 1.15) / np.tanh(1.15) * 0.85
        return y.astype(np.float32)

    def record_audio(self, duration_sec: float = 4.0, sample_rate: Optional[int] = None) -> np.ndarray:
        """Records a fixed duration clip from the I2S INMP441 / system microphone with a clean WAV header and DC conditioning."""
        sr = sample_rate or self.sample_rate
        if not self.has_input_device():
            print("ℹ️ No microphone connected yet; skipping audio capture.")
            return np.zeros(0, dtype=np.float32)
        print(f"🎤 Listening ({duration_sec}s @ {sr}Hz)...")
        dur = max(0.25, float(duration_sec))

        # 1. PipeWire-safe capture (`pw-record` terminated via SIGINT so WAV RIFF header flushes cleanly!)
        pw_rec = shutil.which("pw-record")
        if pw_rec and os.path.exists(f"/run/user/{os.getuid()}/pipewire-0"):
            tmp_wav = f"/tmp/gemmadex_mic_{os.getpid()}_{int(time.time()*1000)}.wav"
            proc = None
            try:
                env = dict(os.environ)
                env.setdefault("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")
                proc = subprocess.Popen(
                    [pw_rec, "--rate", str(sr), "--channels", "2", "--format", "s32", tmp_wav],
                    env=env,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
                time.sleep(dur + 0.08)
                if proc.poll() is None:
                    proc.send_signal(signal.SIGINT)
                    try:
                        proc.wait(timeout=1.2)
                    except subprocess.TimeoutExpired:
                        proc.kill()
            except Exception:
                if proc is not None and proc.poll() is None:
                    proc.kill()
            if os.path.exists(tmp_wav):
                try:
                    rec_sr, pcm = wavfile.read(tmp_wav)
                    os.remove(tmp_wav)
                    arr = self._pcm_to_mono_f32(pcm)
                    if len(arr) > int(0.1 * sr):
                        return self._condition_mic_f32(arr, rec_sr or sr)
                except Exception:
                    try:
                        os.remove(tmp_wav)
                    except OSError:
                        pass

        # 2. Direct ALSA I2S capture fallback (`adau7002` / `googlevoicehat` S32_LE stereo -> Left channel)
        arec = shutil.which("arecord")
        if arec:
            for alsa_dev in ("plughw:CARD=adau7002,DEV=0", "plughw:CARD=sndrpisimplecar,DEV=0"):
                tmp_wav = f"/tmp/gemmadex_alsa_{os.getpid()}.wav"
                try:
                    subprocess.run(
                        [arec, "-q", "-D", alsa_dev, "-c", "2", "-r", str(sr), "-f", "S32_LE", "-d", str(max(1, int(math.ceil(dur)))), tmp_wav],
                        timeout=dur + 2.0,
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                        check=False,
                    )
                    if os.path.exists(tmp_wav):
                        rec_sr, pcm = wavfile.read(tmp_wav)
                        os.remove(tmp_wav)
                        arr = self._pcm_to_mono_f32(pcm)[: int(dur * (rec_sr or sr))]
                        if len(arr) > 0:
                            return self._condition_mic_f32(arr, rec_sr or sr)
                except Exception:
                    try:
                        if os.path.exists(tmp_wav):
                            os.remove(tmp_wav)
                    except OSError:
                        pass

        # 3. Direct PortAudio / sounddevice fallback
        if sd is not None:
            try:
                audio_data = sd.rec(
                    int(dur * sr),
                    samplerate=sr,
                    channels=1,
                    dtype="float32",
                )
                sd.wait()
                return self._condition_mic_f32(audio_data.flatten(), sr)
            except Exception as e:
                print(f"⚠️ Audio recording unavailable ({e}); skipping audio capture.")
        return np.zeros(0, dtype=np.float32)

    def transcribe(self, audio_data: np.ndarray, sample_rate: Optional[int] = None) -> str:
        """Transcribes audio numpy array to text using offline Whisper."""
        if not self.has_whisper or audio_data is None or len(audio_data) == 0:
            return ""

        sr = sample_rate or self.sample_rate
        if np.max(np.abs(audio_data)) < 1e-4:
            return ""

        audio_int16 = (np.clip(audio_data, -1.0, 1.0) * 32767).astype(np.int16)
        byte_io = io.BytesIO()
        wavfile.write(byte_io, sr, audio_int16)
        byte_io.seek(0)

        try:
            segments, _ = self.whisper.transcribe(byte_io, beam_size=1)
            text = " ".join([segment.text for segment in segments]).strip()
            if text:
                print(f'📝 Heard: "{text}"')
            return text
        except Exception as e:
            print(f"⚠️ Whisper transcription error: {e}")
            return ""

    def _clause_to_phoneme_ids(self, clause: str) -> list[int]:
        """Converts text clause to VITS phoneme IDs via OS `espeak-ng --ipa`, preserving punctuation prosody."""
        assert self._vits_cfg is not None and self.espeak_bin is not None
        voice = self._vits_cfg.get("espeak", {}).get("voice", "en-us")
        id_map = self._vits_cfg["phoneme_id_map"]

        parts = re.split(r"([,;:.!?]+)", clause)
        ipa_pieces: list[str] = []
        for part in parts:
            if not part:
                continue
            if re.fullmatch(r"[,;:.!?]+", part):
                if ipa_pieces:
                    ipa_pieces[-1] = ipa_pieces[-1] + part[0]
            else:
                clean = part.strip()
                if not clean:
                    continue
                res = subprocess.run(
                    [self.espeak_bin, "-q", "--ipa", "-v", voice, clean],
                    capture_output=True,
                    text=True,
                    check=True,
                )
                ph = unicodedata.normalize("NFD", res.stdout.strip().replace("\n", " "))
                if ph:
                    ipa_pieces.append(ph)

        full_ipa = " ".join(ipa_pieces)
        ids: list[int] = list(id_map["^"]) + list(id_map["_"])
        for ch in full_ipa:
            if ch in id_map:
                ids.extend(id_map[ch])
                ids.extend(id_map["_"])
        ids.extend(id_map["$"])
        return ids

    def _synth_clause_f32(self, clause: str) -> np.ndarray:
        """Synthesizes a single clause to float32 waveform via ONNX Runtime."""
        assert self._ort_session is not None and self._vits_cfg is not None
        ids = self._clause_to_phoneme_ids(clause)
        inputs = {
            "input": np.array([ids], dtype=np.int64),
            "input_lengths": np.array([len(ids)], dtype=np.int64),
            "scales": np.array([0.58, 0.95, 0.45], dtype=np.float32),
        }
        if self._vits_cfg.get("num_speakers", 1) > 1:
            sid = int(os.getenv("GEMMADEX_TTS_SPEAKER_ID", "0"))
            inputs["sid"] = np.array([sid], dtype=np.int64)
        out = self._ort_session.run(None, inputs)[0].squeeze().astype(np.float32)
        return out

    def _shape_field_narrator_f32(
        self,
        raw: np.ndarray,
        sr: int,
        include_chime: bool = False,
        pitch_mult: float = 1.055,
    ) -> np.ndarray:
        """Applies crisp handheld field-encyclopedia DSP (formant lift, presence EQ, Haas micro-shimmer)."""
        if len(raw) < 8:
            return raw
        from scipy.signal import butter, sosfilt

        if abs(pitch_mult - 1.0) > 1e-3 and len(raw) > 4:
            idx_f = np.arange(0, len(raw) - 1, pitch_mult, dtype=np.float32)
            idx_i = idx_f.astype(np.int32)
            frac = idx_f - idx_i
            y = raw[idx_i] * (1.0 - frac) + raw[idx_i + 1] * frac
        else:
            y = raw.astype(np.float32)

        nyq = 0.5 * sr
        sos_bp = butter(2, [230.0 / nyq, min(6200.0 / nyq, 0.96)], btype="bandpass", output="sos")
        y = sosfilt(sos_bp, y)

        sos_pres = butter(2, [2500.0 / nyq, min(4800.0 / nyq, 0.95)], btype="bandpass", output="sos")
        y = y + 0.36 * sosfilt(sos_pres, y)

        # Formant-safe 12.5ms Haas micro-shimmer for subtle cybernetic encyclopedia character
        d1 = int(0.0125 * sr)
        if len(y) > d1:
            delayed = np.zeros_like(y)
            delayed[d1:] = 0.17 * y[:-d1]
            y = y + delayed

        peak = max(float(np.max(np.abs(y))), 1e-5)
        y = np.tanh((y / peak) * 1.25) / np.tanh(1.25) * 0.90

        if include_chime:
            t1 = np.linspace(0, 0.032, int(0.032 * sr), endpoint=False, dtype=np.float32)
            env1 = np.hanning(len(t1)).astype(np.float32)
            b1 = 0.12 * env1 * (0.75 * np.sin(2 * np.pi * 1046.5 * t1) + 0.25 * np.sin(2 * np.pi * 2093.0 * t1))
            b2 = 0.14 * env1 * (0.75 * np.sin(2 * np.pi * 1318.5 * t1) + 0.25 * np.sin(2 * np.pi * 2637.0 * t1))
            gap = np.zeros(int(0.055 * sr), dtype=np.float32)
            y = np.concatenate([b1, b2, gap, y])

        return y.astype(np.float32)

    @staticmethod
    def is_muted() -> bool:
        """Returns True when silent/night mode is active (persistent ~/.gemmadex_mute, /tmp/gemmadex_mute, or GEMMADEX_MUTE=1)."""
        return (
            os.getenv("GEMMADEX_MUTE", "0") == "1"
            or os.path.exists(os.path.expanduser("~/.gemmadex_mute"))
            or os.path.exists("/tmp/gemmadex_mute")
        )

    def _set_rp1_speaker_pwm(self, enabled: bool) -> None:
        """Gates Pi 5 RP1 AAUD PWM on Pin 33 (GPIO 13): 'a4' only during active speech, solid 0V ('op dl') whenever idle."""
        if not self._pinctrl_bin:
            return
        try:
            # Always keep unused AAUD_LEFT (GPIO 12) grounded
            subprocess.run(
                [self._pinctrl_bin, "set", "12", "op", "dl"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=0.5,
                check=False,
            )
            if enabled and not self.is_muted():
                subprocess.run(
                    [self._pinctrl_bin, "set", "13", "a4"],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=0.5,
                    check=False,
                )
            else:
                subprocess.run(
                    [self._pinctrl_bin, "set", "13", "op", "dl"],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=0.5,
                    check=False,
                )
        except Exception:
            pass

    @staticmethod
    def _write_rp1_48k_stereo_wav(wav_path: str, mono_f32: np.ndarray, src_sr: int) -> None:
        """Resamples mono float32 audio to Pi 5 RP1AudioOut actual 24,000 frames/s drain rate under a 48,000 Hz 2-ch S16_LE header."""
        header_sr = 48000
        # Verified live by wall-clock timing on Pi 5 (Kernel 6.12 + audremap-pi5 + adau7002):
        # hw:CARD=RP1AudioOut,DEV=0 requires a 48,000 Hz stereo S16_LE header while its FIFO drains at 24,000 frames/s (2.65s -> 2.66s).
        dac_sr = int(os.getenv("GEMMADEX_RP1_DAC_SR", "24000"))
        y = np.asarray(mono_f32, dtype=np.float32).reshape(-1)
        if len(y) == 0:
            wavfile.write(wav_path, header_sr, np.zeros((0, 2), dtype=np.int16))
            return
        if int(src_sr) != dac_sr and len(y) > 4:
            from scipy.signal import resample_poly

            g = math.gcd(dac_sr, int(src_sr))
            y = resample_poly(y, dac_sr // g, int(src_sr) // g).astype(np.float32)

        # Gentle 8 ms cosine fade-in/out + 0.45 ceiling so #3885 1W Class-D amp never pops or clips
        fade_n = min(int(0.008 * dac_sr), len(y) // 4)
        if fade_n > 2:
            ramp = (0.5 * (1.0 - np.cos(np.linspace(0.0, math.pi, fade_n, dtype=np.float32)))).astype(np.float32)
            y[:fade_n] *= ramp
            y[-fade_n:] *= ramp[::-1]

        gain = float(os.getenv("GEMMADEX_SPEAKER_GAIN", "0.45"))
        s16 = (np.clip(y * gain, -1.0, 1.0) * 32767.0).astype(np.int16)
        stereo = np.column_stack([s16, s16])
        wavfile.write(wav_path, header_sr, stereo)

    def _apply_retro_filter(self, wav_path: str):
        """Applies handheld field-narrator DSP and writes native 48 kHz stereo S16_LE WAV for RP1AudioOut."""
        if not os.path.exists(wav_path):
            return
        try:
            sr, data = wavfile.read(wav_path)
            if len(data) == 0:
                return
            mono = self._pcm_to_mono_f32(data)
            y = self._shape_field_narrator_f32(mono, sr, include_chime=True, pitch_mult=1.055)
            self._write_rp1_48k_stereo_wav(wav_path, y, sr)
        except Exception as e:
            print(f"ℹ️ Retro filter skipped: {e}")

    def _play_wav_raw_already_gated(self, wav_path: str) -> None:
        """Plays an already-48kHz-stereo WAV file while caller holds _play_lock and PWM pin gate."""
        if self.is_muted() or not self.has_output_device():
            return
        env = dict(os.environ)
        env.setdefault("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")
        play_cmd = (
            f"aplay -q -D hw:CARD=RP1AudioOut,DEV=0 {wav_path} 2>/dev/null || "
            f"pw-play --rate 48000 --channels 2 {wav_path} 2>/dev/null || "
            f"aplay -q -D plughw:CARD=RP1AudioOut,DEV=0 {wav_path} 2>/dev/null || "
            f"aplay -q {wav_path} 2>/dev/null || true"
        )
        subprocess.run(play_cmd, shell=True, env=env, check=False)

    def _play_wav_blocking(self, wav_path: str):
        """Plays a single 48kHz stereo WAV synchronously with automatic GPIO 13 PWM pin-gating (0V idle)."""
        if self.is_muted() or not self.has_output_device():
            self._set_rp1_speaker_pwm(False)
            return
        try:
            self._set_rp1_speaker_pwm(True)
            self._play_wav_raw_already_gated(wav_path)
            time.sleep(0.015)
        except Exception:
            pass
        finally:
            self._set_rp1_speaker_pwm(False)

    def _play_async(self, wav_path: str, mono_f32: Optional[np.ndarray] = None, src_sr: int = 22050):
        """Plays WAV file asynchronously on a serialized worker thread with automatic idle pin-gating + syllabic gem sync."""
        my_gen = self._playback_gen

        def _worker():
            with self._play_lock:
                if self._playback_gen != my_gen:
                    return
                if self.light_bar is not None and mono_f32 is not None:
                    self.light_bar.start_speech_envelope(mono_f32, src_sr)
                if self.is_muted() or not self.has_output_device():
                    self._set_rp1_speaker_pwm(False)
                    if mono_f32 is not None and src_sr > 0:
                        time.sleep(min(12.0, len(mono_f32) / float(src_sr)))
                    return
                self._play_wav_blocking(wav_path)

        threading.Thread(target=_worker, daemon=True).start()

    def speak(self, text: str, output_wav: str = "/tmp/gemmadex_voice.wav"):
        """Synthesizes and speaks text using in-process ONNX VITS, or the Piper CLI fallback."""
        if not text:
            return

        clean_text = text.replace("*", "").replace("#", "").replace("[", "").replace("]", "")
        clean_text = re.sub(r"(?<=\w)-(?=\w)", " ", clean_text).strip()
        if not clean_text:
            return
        muted_tag = " [MUTED / NIGHT MODE]" if self.is_muted() else ""
        print(f'🔊 Speaking{muted_tag}: "{clean_text}"')

        self._playback_gen += 1
        my_gen = self._playback_gen

        # 1. Native ONNX Runtime VITS + clause-level streaming (~350 ms to first spoken word)
        if self._ort_session is not None and self._vits_cfg is not None:
            try:
                sr = int(self._vits_cfg["audio"]["sample_rate"])
                clauses = [c.strip() for c in re.split(r"(?<=[.!?])\s+", clean_text) if c.strip()]
                if not clauses:
                    clauses = [clean_text]

                # When writing to the default handheld temp path, stream clause 1 immediately (~350ms)
                # and finish remaining clauses in a background thread so UI/button loop never stalls!
                is_handheld_live = output_wav == "/tmp/gemmadex_voice.wav"

                with self._tts_lock:
                    first_raw = self._synth_clause_f32(clauses[0])
                first_shaped = self._shape_field_narrator_f32(first_raw, sr, include_chime=True)

                if is_handheld_live and len(clauses) > 1:
                    c0_path = f"/tmp/gemmadex_clause_{my_gen}_0.wav"
                    self._write_rp1_48k_stereo_wav(c0_path, first_shaped, sr)
                    self._write_rp1_48k_stereo_wav(output_wav, first_shaped, sr)

                    def _stream_rest():
                        all_shaped = [first_shaped]
                        try:
                            with self._play_lock:
                                if self._playback_gen == my_gen:
                                    if self.light_bar is not None:
                                        self.light_bar.start_speech_envelope(first_shaped, sr)
                                    if not self.is_muted() and self.has_output_device():
                                        self._set_rp1_speaker_pwm(True)
                                        self._play_wav_raw_already_gated(c0_path)
                                    else:
                                        time.sleep(len(first_shaped) / float(sr))
                            try:
                                os.remove(c0_path)
                            except OSError:
                                pass
                            pause = np.zeros(int(0.11 * sr), dtype=np.float32)
                            for idx, cl in enumerate(clauses[1:], start=1):
                                if self._playback_gen != my_gen:
                                    return
                                with self._tts_lock:
                                    raw_c = self._synth_clause_f32(cl)
                                shaped_c = np.concatenate([pause, self._shape_field_narrator_f32(raw_c, sr, include_chime=False)])
                                all_shaped.append(shaped_c)
                                ci_path = f"/tmp/gemmadex_clause_{my_gen}_{idx}.wav"
                                self._write_rp1_48k_stereo_wav(ci_path, shaped_c, sr)
                                with self._play_lock:
                                    if self._playback_gen == my_gen:
                                        if self.light_bar is not None:
                                            self.light_bar.start_speech_envelope(shaped_c, sr)
                                        if not self.is_muted() and self.has_output_device():
                                            self._set_rp1_speaker_pwm(True)
                                            self._play_wav_raw_already_gated(ci_path)
                                        else:
                                            time.sleep(len(shaped_c) / float(sr))
                                try:
                                    os.remove(ci_path)
                                except OSError:
                                    pass
                            full = np.concatenate(all_shaped)
                            self._write_rp1_48k_stereo_wav(output_wav, full, sr)
                            time.sleep(0.015)
                        finally:
                            self._set_rp1_speaker_pwm(False)
                            if self.light_bar is not None and self._playback_gen == my_gen:
                                self.light_bar.set_state("standby_ready")

                    threading.Thread(target=_stream_rest, daemon=True).start()
                    return
                else:
                    # Single clause OR HTTP server requesting complete WAV file on disk before return
                    shaped_parts = [first_shaped]
                    pause = np.zeros(int(0.11 * sr), dtype=np.float32)
                    for cl in clauses[1:]:
                        with self._tts_lock:
                            raw_c = self._synth_clause_f32(cl)
                        shaped_parts.append(pause)
                        shaped_parts.append(self._shape_field_narrator_f32(raw_c, sr, include_chime=False))
                    full = np.concatenate(shaped_parts)
                    self._write_rp1_48k_stereo_wav(output_wav, full, sr)
                    self._play_async(output_wav, mono_f32=full, src_sr=sr)
                    return
            except Exception as e:
                print(f"⚠️ Native ONNX VITS synthesis error ({e}), trying fallback.")

        # 3. Optional external Piper CLI fallback
        if self.piper_model and os.path.exists(self.piper_model) and self._piper_proc is not None:
            with self._tts_lock:
                try:
                    req = json.dumps({"text": clean_text, "output_file": str(output_wav)})
                    self._piper_proc.stdin.write(req + "\n")
                    self._piper_proc.stdin.flush()
                    self._piper_proc.stdout.readline()
                    if os.path.exists(output_wav):
                        self._apply_retro_filter(output_wav)
                        self._play_async(output_wav)
                        return
                except Exception:
                    self._piper_proc = None

        # 4. Last-resort OS espeak-ng fallback (synthesize to WAV -> 48kHz stereo + pin-gated playback)
        if self.espeak_bin and not self.is_muted():
            try:
                subprocess.run([self.espeak_bin, "-w", output_wav, clean_text], check=False, timeout=5.0)
                if os.path.exists(output_wav):
                    self._apply_retro_filter(output_wav)
                    self._play_async(output_wav)
            except Exception:
                pass
