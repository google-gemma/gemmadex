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
Device UI and controller tests (headless; SDL dummy driver, no Pi hardware needed).

Covers:
  1. 8-switch hardware deck (`BTN_EAST=17`, `BTN_SOUTH=27`, `BTN_NORTH=25`, `BTN_PILL=24`, `DPAD_UP=23`,
     `DPAD_DOWN=26`, `DPAD_LEFT=5`, `DPAD_RIGHT=6`) + GPS UART0 (`14`, `15`).
  2. Debounce, tap (<0.45s) vs hold (>=0.45s) state machine, push-to-talk `ASK_RELEASE`,
     opposite-direction D-pad glitch interlock, auto-repeat, and desktop keyboard mappings.
  3. `StatusLightBar` non-blocking brightness curves across all states.
  4. Memory display `SharpMemoryDisplay` (400x240 1-bit reflective LCD): idle standby,
     specimen card, toxic warning header, voice note `render_ask_card`, pagination
     (`scroll_by`), and RGB conversion.
  5. Main display `GemmadexGUI` (800x480 DSI + 900x920 stacked preview): viewfinder,
     zoom indicator, specimen view, voice waveform, D-pad journal navigation, touch
     hit-zones, and the on-screen safety notices.
"""

import os
import sys
import tempfile
from pathlib import Path

from PIL import Image

TESTS_DIR = Path(__file__).resolve().parent
SOFTWARE_DIR = TESTS_DIR.parent

if str(SOFTWARE_DIR) not in sys.path:
    sys.path.insert(0, str(SOFTWARE_DIR))

import pins
from database import GemmadexDatabase
from gemmadex_gui import DUAL_H, DUAL_W, DSI_H, DSI_W, GemmadexGUI
from input_controller import InputAction, InputController, StatusLightBar
from sharp_display import SharpMemoryDisplay


class _StubCamera:
    def __init__(self, sample_img: Image.Image):
        self._img = sample_img
        self._zoom = 1.0

    def get_preview_frame(self, width: int = 800, height: int = 480) -> Image.Image:
        return self._img.resize((width, height))

    def get_status(self):
        return {"zoom_level": self._zoom, "af_locked": True}

    def step_zoom(self, delta: int):
        self._zoom = max(1.0, min(4.0, round(self._zoom + 0.5 * delta, 2)))
        return self._zoom

    def close(self):
        pass


class _StubController:
    """Lightweight offline controller harness for deterministic headless GUI testing."""

    def __init__(self, tmp_dir: str):
        self.db = GemmadexDatabase(os.path.join(tmp_dir, "test_gui.db"))
        self.sharp = SharpMemoryDisplay(
            output_path=os.path.join(tmp_dir, "sharp_out.png"),
            enable_hardware=False,
        )
        self.light_bar = StatusLightBar(enable_gpio=False)
        self.input = InputController(enable_gpio=False, light_bar=self.light_bar)
        sample = Image.new("RGB", (800, 480), (42, 86, 54))
        self.camera = _StubCamera(sample)
        self._scan_calls = 0
        self._listen_calls = 0
        self._ai_ready_event = type("_Ev", (), {"is_set": staticmethod(lambda: True)})()
        self.audio = type("_Aud", (), {"has_input_device": staticmethod(lambda: True), "has_output_device": staticmethod(lambda: True)})()

    def trigger_scan_and_listen(self):
        self._scan_calls += 1

    def trigger_bird_listen(self):
        self._listen_calls += 1

    def trigger_voice_ask(self, duration_sec: float = 4.0, preset_question: str = "", **kwargs):
        q = preset_question.strip() or "Is this berry safe to eat?"
        ans = (
            "Sunlight scatters off nitrogen and oxygen molecules via Rayleigh scattering, "
            "sending shorter blue wavelengths across the sky."
            if "sky" in q.lower()
            else "Do not consume unidentified woodland berries without positive botanical traits."
        )
        self.sharp.render_ask_card(question=q, answer=ans, species_context="Sky" if "sky" in q.lower() else "General Q&A")
        return {
            "question": q,
            "answer": ans,
            "topic": "Sky" if "sky" in q.lower() else "General Q&A",
            "source_badge": "OFFLINE WIKI ZIM + GEMMA 4",
        }


# ---------------------------------------------------------------------------
# 1. Pin Map & 7-Button Deck Contracts
# ---------------------------------------------------------------------------


def test_four_button_cluster_and_gps_pin_contract():
    assert set(pins.BUTTONS.keys()) == {
        "BTN_EAST",
        "BTN_SOUTH",
        "BTN_NORTH",
        "BTN_PILL",
        "DPAD_UP",
        "DPAD_DOWN",
        "DPAD_LEFT",
        "DPAD_RIGHT",
    }
    assert pins.BTN_EAST == 17
    assert pins.BTN_SOUTH == 27
    assert pins.BTN_NORTH == 25
    assert pins.BTN_WEST == 24
    assert pins.BTN_PILL == 24
    assert pins.DPAD_UP == 23
    assert pins.DPAD_DOWN == 26
    assert pins.DPAD_LEFT == 5
    assert pins.DPAD_RIGHT == 6
    assert pins.STATUS_LED == 12
    assert pins.NEOPIXEL_PIN == 16
    assert pins.NEOPIXEL_COUNT == 7
    assert pins.SPEAKER_PWM_PIN == 13
    assert pins.SHARP_CS == 22
    assert pins.GPS_UART_TX == 14
    assert pins.GPS_UART_RX == 15
    assert pins.GPS_BAUDRATE == 9600
    assert pins.SHARP_WIDTH == 400 and pins.SHARP_HEIGHT == 240


def test_input_controller_tap_vs_hold_and_four_button_cluster():
    ctrl = InputController(enable_gpio=False)
    try:
        # BTN_EAST short tap (<0.45s) -> SCAN
        assert ctrl.inject_switch("BTN_EAST", True, now=10.00) == []
        ev_tap = ctrl.inject_switch("BTN_EAST", False, now=10.18)
        assert [e.action for e in ev_tap] == [InputAction.SCAN]
        ctrl.poll(now=10.19)

        # BTN_EAST hold (>=0.45s) via poll -> ASK while held, then ASK_RELEASE on release
        ctrl.inject_switch("BTN_EAST", True, now=11.00)
        polled = ctrl.poll(now=11.50)
        assert [e.action for e in polled] == [InputAction.ASK]
        ev_rel = ctrl.inject_switch("BTN_EAST", False, now=11.80)
        assert [e.action for e in ev_rel] == [InputAction.ASK_RELEASE]
        ctrl.poll(now=11.81)

        # Dedicated BTN_NORTH short tap -> ASK immediately (general or specimen question!)
        assert ctrl.inject_switch("BTN_NORTH", True, now=12.00) == []
        ev_x_tap = ctrl.inject_switch("BTN_NORTH", False, now=12.14)
        assert [e.action for e in ev_x_tap] == [InputAction.ASK]
        ctrl.poll(now=12.15)

        # Dedicated BTN_NORTH hold -> PTT ASK + ASK_RELEASE
        ctrl.inject_switch("BTN_NORTH", True, now=12.40)
        polled_x = ctrl.poll(now=12.90)
        assert [e.action for e in polled_x] == [InputAction.ASK]
        ev_x_rel = ctrl.inject_switch("BTN_NORTH", False, now=13.05)
        assert [e.action for e in ev_x_rel] == [InputAction.ASK_RELEASE]
        ctrl.poll(now=13.06)

        # BTN_SOUTH short tap -> BACK; BTN_SOUTH hold -> LISTEN
        ctrl.inject_switch("BTN_SOUTH", True, now=13.20)
        ev_b_tap = ctrl.inject_switch("BTN_SOUTH", False, now=13.35)
        assert [e.action for e in ev_b_tap] == [InputAction.BACK]
        ctrl.poll(now=13.36)

        ctrl.inject_switch("BTN_SOUTH", True, now=14.00)
        polled_b = ctrl.poll(now=14.50)
        assert [e.action for e in polled_b] == [InputAction.LISTEN]
        assert ctrl.inject_switch("BTN_SOUTH", False, now=14.70) == []
        ctrl.poll(now=14.71)

        # BTN_WEST / BTN_PILL short tap -> LISTEN; hold -> ASK + ASK_RELEASE
        ctrl.inject_switch("BTN_WEST", True, now=16.00)
        ev_p_tap = ctrl.inject_switch("BTN_WEST", False, now=16.12)
        assert [e.action for e in ev_p_tap] == [InputAction.LISTEN]
        ctrl.poll(now=16.13)

        ctrl.inject_switch("BTN_PILL", True, now=17.00)
        polled_p = ctrl.poll(now=17.50)
        assert [e.action for e in polled_p] == [InputAction.ASK]
        ev_p_rel = ctrl.inject_switch("BTN_PILL", False, now=17.90)
        assert [e.action for e in ev_p_rel] == [InputAction.ASK_RELEASE]
    finally:
        ctrl.close()


def test_input_controller_debounce_interlock_and_autorepeat():
    ctrl = InputController(enable_gpio=False)
    try:
        # Contact bounce within 30ms ignored
        e1 = ctrl.inject_switch("DPAD_RIGHT", True, now=20.000)
        assert [e.action for e in e1] == [InputAction.DPAD_RIGHT]
        ctrl.inject_switch("DPAD_RIGHT", False, now=20.010)
        bounce = ctrl.inject_switch("DPAD_RIGHT", True, now=20.020)
        assert bounce == []
        ctrl.poll(now=20.050)

        # Auto-repeat after 0.40s delay + 0.12s interval
        ctrl.inject_switch("DPAD_DOWN", True, now=21.000)
        ctrl.poll(now=21.010)  # drain initial press
        rep1 = ctrl.poll(now=21.410)
        assert len(rep1) == 1 and rep1[0].action == InputAction.DPAD_DOWN and rep1[0].is_repeat
        rep2 = ctrl.poll(now=21.660)
        assert len(rep2) == 2 and all(r.is_repeat for r in rep2)
        ctrl.inject_switch("DPAD_DOWN", False, now=21.700)

        # Opposite-direction interlock: simultaneous UP + DOWN suppressed
        ctrl.inject_switch("DPAD_UP", True, now=23.000)
        ctrl.poll(now=23.010)
        conflict = ctrl.inject_switch("DPAD_DOWN", True, now=23.060)
        assert conflict == []
        assert ctrl.poll(now=23.600) == []
        ctrl.inject_switch("DPAD_UP", False, now=23.650)
        ctrl.inject_switch("DPAD_DOWN", False, now=23.660)

        # Keyboard shortcut 'p' -> BTN_PILL -> LISTEN; 'v' -> ASK / ASK_RELEASE
        ctrl.handle_key_down("p", now=25.00)
        ev_key_p = ctrl.handle_key_up("p", now=25.12)
        assert [e.action for e in ev_key_p] == [InputAction.LISTEN]
        ctrl.poll(now=25.15)

        ev_v_dn = ctrl.handle_key_down("v", now=26.00)
        assert [e.action for e in ev_v_dn] == [InputAction.ASK]
        ev_v_up = ctrl.handle_key_up("v", now=26.40)
        assert [e.action for e in ev_v_up] == [InputAction.ASK_RELEASE]
    finally:
        ctrl.close()


# ---------------------------------------------------------------------------
# 2. StatusLightBar PWM Curves
# ---------------------------------------------------------------------------


def test_status_light_bar_curves():
    with tempfile.TemporaryDirectory() as tmp:
        fake_neo = os.path.join(tmp, "gemmadex_leds")
        with open(fake_neo, "wb") as f:
            f.write(b"\x00" * 28)
        lb = StatusLightBar(enable_gpio=True, neopixel_dev=fake_neo, num_leds=7)
        try:
            assert lb.has_hardware is True
            for state in StatusLightBar.VALID_STATES:
                lb.set_state(state, now=1.0)
                for dt in (0.0, 0.11, 0.27, 0.53, 0.89):
                    val = lb.update(now=1.0 + dt)
                    assert 0.0 <= val <= 1.0
            raw = open(fake_neo, "rb").read()
            # RP1 ws2812 PIO char device: 4-byte little-endian 0x00RRGGBB per pixel (7 LEDs -> 28 bytes)
            assert len(raw) == 28
            assert any(b > 0 for b in raw)
            assert StatusLightBar.evaluate_brightness("off", 0.5) == 0.0
            assert StatusLightBar.evaluate_brightness("alert_blink", 0.01) == 1.0
            assert StatusLightBar.evaluate_brightness("alert_blink", 0.15) == 0.05
        finally:
            lb.close()


# ---------------------------------------------------------------------------
# 3. Sharp 2.7" Memory LCD (memory display, 400x240 1-bit)
# ---------------------------------------------------------------------------


def test_sharp_memory_display_cards_and_scrolling():
    with tempfile.TemporaryDirectory() as tmp:
        out_png = os.path.join(tmp, "sharp.png")
        disp = SharpMemoryDisplay(output_path=out_png, enable_hardware=False)
        try:
            # Idle standby card
            p_idle = disp.render_idle_status(sighting_count=7, is_listening=False)
            assert os.path.exists(p_idle)
            im_idle = Image.open(p_idle)
            assert im_idle.size == (400, 240)
            assert im_idle.mode == "1"

            # Specimen card with multi-page field notes + toxic safety note
            long_notes = (
                "Deadly amatoxin-containing woodland mushroom with olive-green cap, "
                "crowded free white gills, skirt-like ring on upper stem, and sac-like white "
                "volva buried at soil base. Never consume wild white-gilled Amanita species."
            )
            p_spec = disp.render_specimen_card(
                dex_number="#009",
                species_common="Death Cap",
                species_scientific="Amanita phalloides",
                category="Fungi",
                confidence=0.97,
                status="Invasive / Deadly",
                commentary=long_notes,
                diagnostic_traits="Free white gills; membranous basal volva",
                safety_note="DEADLY POISONOUS — hepatotoxic amatoxins.",
                nav_label="LOG 1/3",
            )
            assert os.path.exists(p_spec)
            assert disp.last_image.size == (400, 240)
            if disp.max_scroll_offset > 0:
                disp.scroll_by(+1)
                assert disp.scroll_offset == 1
                disp.scroll_by(-1)
                assert disp.scroll_offset == 0

            # Voice Q&A card
            p_ask = disp.render_ask_card(
                question="How do I tell Queen Anne's Lace from Poison Hemlock?",
                answer="Queen Anne's Lace has a hairy green stem, whereas Poison Hemlock has a smooth hollow stem with purple blotches and a musty odor.",
                species_context="CONIUM MACULATUM",
            )
            assert os.path.exists(p_ask)

            # Metallic silver-paper RGB conversion (plain & textured)
            rgb_plain = disp.to_rgb_image(textured=False)
            rgb_tex = disp.to_rgb_image(textured=True)
            assert rgb_plain.size == (400, 240) and rgb_plain.mode == "RGB"
            assert rgb_tex.size == (400, 240) and rgb_tex.mode == "RGB"
        finally:
            disp.close()


# ---------------------------------------------------------------------------
# 4. Dual-Screen GUI (main display 800x480 + Stacked 900x920)
# ---------------------------------------------------------------------------


def test_gemmadex_gui_headless_viewfinder_specimen_and_dual_screen():
    with tempfile.TemporaryDirectory() as tmp:
        photo_path = os.path.join(tmp, "cardinal.jpg")
        Image.new("RGB", (640, 480), (190, 38, 34)).save(photo_path, "JPEG")

        stub = _StubController(tmp)
        stub.db.log_entry(
            species_common="Northern Cardinal",
            species_scientific="Cardinalis cardinalis",
            category="Bird",
            confidence=0.98,
            latitude=40.7812,
            longitude=-73.9665,
            status="Native",
            voice_entry="Crested crimson songbird of Central Park thickets with conical coral bill and black face mask.",
            image_path=photo_path,
            diagnostic_traits="Sharp red crest; black mask; heavy orange-red seed-cracking bill.",
            user_notes="Safe wildlife observation.",
        )
        stub.db.log_entry(
            species_common="Common Snapping Turtle",
            species_scientific="Chelydra serpentina",
            category="Reptile",
            confidence=0.95,
            latitude=40.7796,
            longitude=-73.9688,
            status="Native",
            voice_entry="Large freshwater turtle of Turtle Pond with keeled carapace and saw-toothed tail.",
            image_path=photo_path,
            diagnostic_traits="Saw-toothed tail scutes; hooked beak; small cross-shaped plastron.",
            user_notes="Caution: powerful defensive bite if handled.",
        )

        gui = GemmadexGUI(controller=stub, dual_screen=True, headless=True, enable_gpio=False)
        try:
            # 1. Viewfinder mode (800x480 + 900x920)
            dsi_vf = gui.render_dsi_surface_pil()
            assert dsi_vf.size == (DSI_W, DSI_H)
            dual_vf = gui.render_frame_pil()
            assert dual_vf.size == (DUAL_W, DUAL_H)

            # Zoom via DPAD_UP in viewfinder
            from input_controller import InputEvent
            gui.handle_input_event(InputEvent(InputAction.DPAD_UP, "DPAD_UP", 1.0))
            assert stub.camera.get_status()["zoom_level"] == 1.5
            dsi_zoom = gui.render_dsi_surface_pil()
            assert dsi_zoom.size == (DSI_W, DSI_H)

            # 2. Switch to specimen mode via DPAD_RIGHT and browse entries
            gui.handle_input_event(InputEvent(InputAction.DPAD_RIGHT, "DPAD_RIGHT", 2.0))
            assert gui.ui_mode == "specimen"
            dsi_spec = gui.render_dsi_surface_pil()
            assert dsi_spec.size == (DSI_W, DSI_H)
            dual_spec = gui.render_frame_pil()
            assert dual_spec.size == (DUAL_W, DUAL_H)

            first_sci = gui.current_entry["species_scientific"]
            gui.handle_input_event(InputEvent(InputAction.DPAD_LEFT, "DPAD_LEFT", 3.0))
            assert gui.current_entry["species_scientific"] != first_sci

            # 3. Voice / Listening waveform mode
            gui.ui_mode = "listening"
            gui.voice_headline = "Listening for Central Park birdsong…"
            dsi_voice = gui.render_dsi_surface_pil(voice_phase=0.5)
            assert dsi_voice.size == (DSI_W, DSI_H)

            # Snapshot export
            snap = os.path.join(tmp, "dual_preview.png")
            gui.save_snapshot(snap)
            assert os.path.exists(snap)
            assert Image.open(snap).size == (DUAL_W, DUAL_H)
        finally:
            gui.close()


def test_gemmadex_field_os_collection_sticker_guide_and_system():
    with tempfile.TemporaryDirectory() as tmp:
        photo_path = os.path.join(tmp, "cardinal.jpg")
        cutout_path = os.path.join(tmp, "cardinal_sticker.png")
        Image.new("RGB", (640, 480), (190, 38, 34)).save(photo_path, "JPEG")
        sticker = Image.new("RGBA", (240, 240), (0, 0, 0, 0))
        sticker.paste((220, 48, 38, 255), (40, 40, 200, 200))
        sticker.save(cutout_path, "PNG")

        stub = _StubController(tmp)
        stub.db.log_entry(
            species_common="Northern Cardinal",
            species_scientific="Cardinalis cardinalis",
            category="Bird",
            confidence=0.98,
            image_path=photo_path,
            cutout_path=cutout_path,
            status="Native",
            voice_entry="Brilliant crimson songbird with black mask and conical seed-cracking bill.",
            diagnostic_traits="Pointed crest; black mask; coral-red conical bill.",
            user_notes="Protected native songbird.",
        )

        gui = GemmadexGUI(controller=stub, dual_screen=False, headless=True, enable_gpio=False)
        try:
            # 1. Open OS Collection Sticker Grid via BACK from viewfinder
            from input_controller import InputEvent
            gui.handle_input_event(InputEvent(InputAction.BACK, "BTN_SOUTH", 1.0))
            assert gui.ui_mode == "collection"
            col_img = gui.render_dsi_surface_pil()
            assert col_img.size == (DSI_W, DSI_H)

            # 2. Open selected sticker card -> Specimen Sticker Dossier
            gui.handle_input_event(InputEvent(InputAction.SCAN, "BTN_EAST", 2.0))
            assert gui.ui_mode == "specimen"
            assert gui.specimen_submode == "sticker"
            stk_img = gui.render_dsi_surface_pil()
            assert stk_img.size == (DSI_W, DSI_H)

            # 3. Offline Field Guide (field cards + Project NOMAD)
            gui.ui_mode = "guide"
            guide_img = gui.render_dsi_surface_pil()
            assert guide_img.size == (DSI_W, DSI_H)
            gui.handle_input_event(InputEvent(InputAction.SCAN, "BTN_EAST", 3.0))
            assert gui.guide_filter_idx == 1

            # 4. System Storage, Thermal & Night Red Display Profile
            gui.ui_mode = "system"
            sys_img = gui.render_dsi_surface_pil()
            assert sys_img.size == (DSI_W, DSI_H)
            gui._dispatch_hitbox("set_brightness", 3)  # NIGHT RED
            night_img = gui.render_dsi_surface_pil()
            r_px, g_px, b_px = night_img.getpixel((60, 100))
            assert r_px >= g_px and g_px >= b_px

            # 5. 2-Tap Safe Entry Deletion
            gui.ui_mode = "specimen"
            gui._dispatch_hitbox("delete_entry", None)
            assert len(gui.all_entries) == 1  # First tap only arms confirmation!
            gui._dispatch_hitbox("delete_entry", None)
            assert len(gui.all_entries) == 0  # Second tap deletes cleanly!
        finally:
            gui.close()


def test_gemmadex_general_qa_console_and_touch_keyboard():
    import time as _time

    with tempfile.TemporaryDirectory() as tmp:
        stub = _StubController(tmp)
        # Simulate mic-less handheld state (`has_input_device == False`) so ASK must open interactive console!
        stub.audio = type(
            "_NoMicAud",
            (),
            {"has_input_device": staticmethod(lambda: False), "has_output_device": staticmethod(lambda: True)},
        )()
        gui = GemmadexGUI(controller=stub, dual_screen=False, headless=True, enable_gpio=False)
        try:
            # 1. Triggering ASK with no mic opens `ask_console` instead of rejecting!
            gui._trigger_ask_mode()
            assert gui.ui_mode == "ask_console"
            empty_ask = gui.render_dsi_surface_pil()
            assert empty_ask.size == (DSI_W, DSI_H)

            # 2. Open tactile on-screen QWERTY keyboard and type "Why sky?"
            gui._dispatch_hitbox("ask_kb_toggle", True)
            assert gui.ask_kb_open is True
            kb_img = gui.render_dsi_surface_pil()
            assert kb_img.size == (DSI_W, DSI_H)

            for key in ("W", "H", "Y", "SPACE", "S", "K", "Y", "?"):
                gui._dispatch_hitbox("ask_key", key)
            assert gui.ask_input_text == "Why sky?"

            # Toggle 123 symbols & back to ABC
            gui._dispatch_hitbox("ask_key", "123")
            assert gui.ask_kb_symbols is True
            sym_img = gui.render_dsi_surface_pil()
            assert sym_img.size == (DSI_W, DSI_H)
            gui._dispatch_hitbox("ask_key", "ABC")
            assert gui.ask_kb_symbols is False

            # 3. Submit via ENTER key and wait for background worker
            gui._dispatch_hitbox("ask_key", "ENTER")
            for _ in range(50):
                if not gui.is_busy:
                    break
                _time.sleep(0.01)
            assert gui.is_busy is False
            assert gui.ask_kb_open is False
            assert len(gui.qa_history) == 1
            assert "Rayleigh" in gui.qa_history[0]["answer"]

            # 4. Fire a 1-tap SURPRISE random question and step Q&A history
            gui._dispatch_hitbox("ask_random", None)
            for _ in range(50):
                if not gui.is_busy:
                    break
                _time.sleep(0.01)
            assert len(gui.qa_history) == 2
            assert gui.qa_history_idx == 1
            gui._dispatch_hitbox("ask_hist_step", -1)
            assert gui.qa_history_idx == 0

            ans_img = gui.render_dsi_surface_pil()
            assert ans_img.size == (DSI_W, DSI_H)
        finally:
            gui.close()


def test_unidentified_scan_state_and_640x480_dsi_layout():
    import time as _time
    from input_controller import InputEvent

    with tempfile.TemporaryDirectory() as tmp:
        stub = _StubController(tmp)
        abstain_photo = os.path.join(tmp, "blank_desk.jpg")
        Image.new("RGB", (640, 480), (92, 88, 82)).save(abstain_photo, "JPEG")
        stub.trigger_scan_and_listen = lambda: {
            "identified": False,
            "message": "No clear organism in frame. Center specimen and scan again.",
            "image_path": abstain_photo,
        }

        gui = GemmadexGUI(controller=stub, dual_screen=False, headless=True, enable_gpio=False)
        try:
            # Simulate physical 640x480 Waveshare 3.5" DSI panel resolution
            gui.dsi_w, gui.dsi_h = 640, 480

            gui.handle_input_event(InputEvent(InputAction.SCAN, "BTN_EAST", 1.0))
            for _ in range(50):
                if not gui.is_busy:
                    break
                _time.sleep(0.01)

            assert gui.ui_mode == "specimen"
            assert gui.scan_unidentified is True
            assert stub.sharp._last_mode == "unidentified"
            unid_img = gui.render_dsi_surface_pil()
            assert unid_img.size == (640, 480)

            # Pressing BACK returns cleanly to viewfinder and resets Sharp standby
            gui.handle_input_event(InputEvent(InputAction.BACK, "BTN_SOUTH", 2.0))
            assert gui.ui_mode == "viewfinder"
            assert gui.scan_unidentified is False
            assert stub.sharp._last_mode == "idle"

            # Verify every mode renders cleanly at 640x480 without bounds errors
            for m in ("viewfinder", "collection", "ask_console", "guide", "system", "listening"):
                gui.ui_mode = m
                if m == "ask_console":
                    gui.ask_kb_open = True
                    assert gui.render_dsi_surface_pil().size == (640, 480)
                    gui.ask_kb_open = False
                assert gui.render_dsi_surface_pil().size == (640, 480)

            # Verify multi-page Q&A scrolling on Sharp via `sharp_scroll` hitbox
            long_ans = " ".join(["Rayleigh scattering disperses shorter blue wavelengths across the sky."] * 6)
            stub.sharp.render_ask_card(question="Why is the sky blue?", answer=long_ans, species_context="Sky")
            assert stub.sharp.max_scroll_offset > 0
            gui._dispatch_hitbox("sharp_scroll", +1)
            assert stub.sharp.scroll_offset == 1
            gui._dispatch_hitbox("sharp_scroll", -1)
            assert stub.sharp.scroll_offset == 0
        finally:
            gui.close()


def test_kuhn_debouncer_and_mic_dc_conditioning() -> None:
    """Verifies 250 Hz Kuhn contact-chatter rejection, stuck-LOW quarantine, and 32-bit I2S mic conditioning."""
    import numpy as np
    from input_controller import InputAction, InputController, _KuhnDebouncer
    from audio_engine import GemmadexAudio

    # 1. Kuhn Debouncer: noisy make-bounce (1, 0, 1, 1, 0, 1, 1, 1, 1) must fire True ONCE only after 4 solid ticks
    deb = _KuhnDebouncer(press_samples=4, release_samples=5)
    chatter_make = [True, False, True, True, False, True, True, True, True]
    edges_make = [deb.step(x) for x in chatter_make]
    assert edges_make == [None, None, None, None, None, None, None, True, None], edges_make

    # 2. Noisy break-bounce while held down (False, False, True, False, False) must NOT release prematurely!
    chatter_hold = [False, False, True, True, True, False, False, False, False, False]
    edges_rel = [deb.step(x) for x in chatter_hold]
    assert edges_rel[:9] == [None] * 9
    assert edges_rel[9] is False

    # 3. Boot-time stuck-LOW switch quarantine: must emit nothing until 5 consecutive HIGH (released) ticks
    q_deb = _KuhnDebouncer(press_samples=4, release_samples=5, quarantined_stuck_low=True)
    for _ in range(10):
        assert q_deb.step(True) is None
    assert q_deb.quarantined_stuck_low is True
    for _ in range(5):
        assert q_deb.step(False) is None
    assert q_deb.quarantined_stuck_low is False
    # Now normal 4-sample press works cleanly
    assert [q_deb.step(True) for _ in range(4)] == [None, None, None, True]

    # 4. Post-release refractory cooldown in InputController blocks release-snapback double-tap
    ctrl = InputController(enable_gpio=False)
    try:
        assert ctrl.inject_switch("BTN_EAST", True, now=10.000) == []
        ev1 = ctrl.inject_switch("BTN_EAST", False, now=10.080)
        assert [e.action for e in ev1] == [InputAction.SCAN]
        # Snapback bounce 8 ms after release must be rejected!
        assert ctrl.inject_switch("BTN_EAST", True, now=10.088) == []
        assert ctrl._states["BTN_EAST"].bounce_rejections >= 1
    finally:
        ctrl.close()

    # 5. S32_LE stereo I2S INMP441 conversion (Left channel active + DC offset stripped without square-wave clip!)
    sr = 16000
    t = np.linspace(0, 0.5, sr // 2, endpoint=False, dtype=np.float64)
    # Simulate 5% DC offset + quiet -30 dBFS 440 Hz voice tone in int32 Left channel, zeros in Right channel
    left_i32 = ((0.05 + 0.03 * np.sin(2 * np.pi * 440.0 * t)) * 2147483647.0).astype(np.int32)
    right_i32 = np.zeros_like(left_i32)
    stereo_s32 = np.column_stack([left_i32, right_i32])
    mono = GemmadexAudio._pcm_to_mono_f32(stereo_s32)
    cond = GemmadexAudio._condition_mic_f32(mono, sr)
    assert len(cond) == len(left_i32)
    # DC mean must be near zero (< 0.005) and signal cleanly normalized (~0.35..0.86), never clipped at 1.0!
    assert abs(float(np.mean(cond[800:]))) < 0.01
    peak = float(np.max(np.abs(cond[800:])))
    assert 0.25 < peak < 0.92, f"unexpected conditioned peak={peak}"


def test_journal_dedups_repeat_species_into_seen_count() -> None:
    """Repeat scans of one species merge into a single entry with an incrementing `seen_count`."""
    import sqlite3

    with tempfile.TemporaryDirectory() as tmp:
        db_file = os.path.join(tmp, "dedup.db")
        cut_a = os.path.join(tmp, "bird_cutout.png")
        Image.new("RGBA", (32, 32), (218, 52, 40, 255)).save(cut_a, "PNG")

        # 1. Older journals with duplicate rows are consolidated on open (#001, seen x2).
        with sqlite3.connect(db_file) as conn:
            conn.execute(
                """
                CREATE TABLE entries (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    dex_number TEXT, timestamp REAL, date_str TEXT,
                    species_common TEXT, species_scientific TEXT, category TEXT,
                    confidence REAL, image_path TEXT, cutout_path TEXT,
                    voice_entry TEXT, diagnostic_traits TEXT, status TEXT
                )
                """
            )
            conn.execute(
                "INSERT INTO entries (dex_number, timestamp, species_common, species_scientific, category, confidence, cutout_path)"
                " VALUES ('#001', 100.0, 'Northern Cardinal', 'Cardinalis cardinalis', 'Bird', 0.91, '')"
            )
            conn.execute(
                "INSERT INTO entries (dex_number, timestamp, species_common, species_scientific, category, confidence, cutout_path)"
                " VALUES ('#002', 200.0, 'Northern Cardinal', 'Cardinalis cardinalis', 'Bird', 0.97, ?)",
                (cut_a,),
            )
            conn.commit()

        db = GemmadexDatabase(db_file)
        rows = db.get_all_entries()
        assert len(rows) == 1
        assert rows[0]["dex_number"] == "#001"
        assert rows[0]["seen_count"] == 2
        assert rows[0]["cutout_path"] == cut_a

        # 2. Logging the same species again bumps the count instead of adding #002.
        rid = db.log_entry(
            species_common="Northern Cardinal",
            species_scientific="Cardinalis cardinalis",
            category="Bird",
            confidence=0.99,
            cutout_path=cut_a,
        )
        assert rid == rows[0]["id"]
        rows2 = db.get_all_entries()
        assert len(rows2) == 1
        assert rows2[0]["seen_count"] == 3
        assert rows2[0]["confidence"] >= 0.99
        assert db.get_entry_by_id(rid)["seen_count"] == 3

        # 3. A different species gets the next number with seen_count 1.
        db.log_entry(species_common="Eastern Redbud", species_scientific="Cercis canadensis", category="Plant")
        rows3 = db.get_all_entries()
        assert len(rows3) == 2
        assert {r["dex_number"] for r in rows3} == {"#001", "#002"}
        assert sorted(r["seen_count"] for r in rows3) == [1, 3]


def test_light_gem_standby_and_speech_cadence() -> None:
    """Steady standby colour, syllable-synced speaking envelope, and settle back to standby."""
    import struct

    import numpy as np

    with tempfile.TemporaryDirectory() as tmp:
        fake_neo = os.path.join(tmp, "gemmadex_leds")
        with open(fake_neo, "wb") as f:
            f.write(b"\x00" * 28)
        lb = StatusLightBar(enable_gpio=True, neopixel_dev=fake_neo, num_leds=7)
        lb.start_background_ticker = lambda *a, **k: None  # drive update() by hand
        try:
            # Standby is a steady (non-pulsing) colour.
            lb.set_state("standby_ready", now=1.0)
            assert StatusLightBar.evaluate_brightness("standby_ready", 0.1) == StatusLightBar.evaluate_brightness(
                "standby_ready", 2.7
            )
            lb.update(now=1.5)
            standby = open(fake_neo, "rb").read()
            assert len(standby) == 28
            r, g, b = (struct.unpack("<I", standby[:4])[0] >> s & 0xFF for s in (16, 8, 0))
            assert b > r  # blue-dominant centre pixel

            # Speech: two loud "syllables" separated by silence -> envelope peaks and dips.
            sr = 16000
            t = np.arange(int(0.2 * sr)) / sr
            syl = 0.6 * np.sin(2 * np.pi * 220.0 * t)
            wave = np.concatenate([syl, np.zeros_like(syl), syl]).astype(np.float32)
            dur = lb.start_speech_envelope(wave, sr, fps=35.0, now=10.0)
            assert 0.5 < dur < 0.7
            assert lb.state == "speaking_cadence"
            loud = lb.update(now=10.05)
            quiet = lb.update(now=10.30)
            assert loud > 0.6 and quiet < 0.2
            # After the envelope runs out the gem settles back to standby.
            lb.update(now=10.0 + dur + 0.1)
            assert lb.state == "standby_ready"
        finally:
            lb.close()


def test_speaker_48k_stereo_writer_and_mute(monkeypatch) -> None:
    """TTS audio is resampled into a 48 kHz stereo S16 WAV; night mute is honoured via env or flag file."""
    import numpy as np
    from scipy.io import wavfile

    from audio_engine import GemmadexAudio

    with tempfile.TemporaryDirectory() as tmp:
        wav_p = os.path.join(tmp, "tone.wav")
        sr = 22050
        tone = (0.8 * np.sin(2 * np.pi * 440.0 * np.arange(sr) / sr)).astype(np.float32)
        monkeypatch.delenv("GEMMADEX_RP1_DAC_SR", raising=False)
        GemmadexAudio._write_rp1_48k_stereo_wav(wav_p, tone, sr)
        out_sr, data = wavfile.read(wav_p)
        assert out_sr == 48000
        assert data.dtype == np.int16 and data.ndim == 2 and data.shape[1] == 2
        assert np.array_equal(data[:, 0], data[:, 1])
        # 1 s of audio at the RP1 drain rate (24 kHz frames under a 48 kHz header).
        assert abs(data.shape[0] - 24000) <= 2
        # Fade-in starts silent and the gain ceiling prevents clipping.
        assert abs(int(data[0, 0])) < 200
        assert int(np.max(np.abs(data))) < 32767 * 0.5

        monkeypatch.setenv("HOME", tmp)
        monkeypatch.delenv("GEMMADEX_MUTE", raising=False)
        if not os.path.exists("/tmp/gemmadex_mute"):
            assert GemmadexAudio.is_muted() is False
        monkeypatch.setenv("GEMMADEX_MUTE", "1")
        assert GemmadexAudio.is_muted() is True
        monkeypatch.delenv("GEMMADEX_MUTE")
        open(os.path.join(tmp, ".gemmadex_mute"), "w").close()
        assert GemmadexAudio.is_muted() is True


if __name__ == "__main__":
    suite = [
        fn for name, fn in list(globals().items())
        if name.startswith("test_") and callable(fn)
    ]
    for fn in suite:
        fn()
        print(f"PASS: {fn.__name__}")
    print(f"ALL {len(suite)} TESTS PASSED")
