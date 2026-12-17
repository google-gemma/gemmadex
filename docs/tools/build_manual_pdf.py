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
"""Generate the printable illustrated GemmaDex assembly manual PDF.

Builds a studio-grade US Letter printable booklet directly from the single-source
documentation data in this repository:
  - docs/tools/guide_steps.py      (14 assembly & reference steps)
  - docs/tools/project_data.json   (GPIO colors, print plates, cable specs)
  - docs/tools/build_wiring_md.py  (40-pin header & 12-pin FFC trace maps)
  - docs/assembly/step_01..14.png  (illustrated step plates)
  - docs/assembly/diagrams/*.png   (switch cradle, lid, hinge, and Pi ribbon diagrams)
  - docs/schematics/*.png          (power harness and rail distribution diagrams)
  - docs/images/*                  (device renders)
  - hardware/BOM.csv               (bill of materials)
  - AUTHORS                        (creator credits)

Usage (from the repository root):
  python3 docs/tools/build_manual_pdf.py
  python3 docs/tools/build_manual_pdf.py --out docs/assembly/gemmadex_assembly_manual.pdf
  python3 docs/tools/build_manual_pdf.py --html-only /tmp/manual.html

Requirements:
  - Python 3.10+ (stdlib only; Pillow is optional for JPEG hero compression)
  - Headless Chrome / Chromium (`google-chrome`, `chromium`, macOS Chrome.app,
    or `CHROME_BIN` environment variable)
"""
from __future__ import annotations

import argparse
import csv
import html
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

TOOLS_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, TOOLS_DIR)

import build_wiring_md as W  # noqa: E402
import guide_steps as G  # noqa: E402
import site_config as S  # noqa: E402

DEFAULT_OUT = os.path.join(S.ASSEMBLY_DIR, "gemmadex_assembly_manual.pdf")
IMAGES_DIR = os.path.join(S.DOCS_DIR, "images")
BOM_PATH = os.path.join(S.HARDWARE_DIR, "BOM.csv")
AUTHORS_PATH = os.path.join(S.ROOT, "AUTHORS")

# Dark pill backgrounds in guide_steps that benefit from crisp white text in print.
DARK_PILL_HEX = {"#9F1239", "#3B82F6", "#EA580C", "#06B6D4"}


# ---------------------------------------------------------------------------
# Data helpers
# ---------------------------------------------------------------------------
def read_creators() -> list[str]:
    """Read creator credits from AUTHORS so personal names stay in one place."""
    creators: list[str] = []
    if not os.path.exists(AUTHORS_PATH):
        return creators
    in_creators = False
    with open(AUTHORS_PATH, encoding="utf-8") as fh:
        for raw in fh:
            line = raw.strip()
            if line.lower().startswith("# creators"):
                in_creators = True
                continue
            if not line or line.startswith("#"):
                continue
            if in_creators:
                creators.append(line)
    return creators


def read_bom() -> list[dict[str, str]]:
    """Load hardware/BOM.csv rows."""
    rows: list[dict[str, str]] = []
    with open(BOM_PATH, encoding="utf-8", newline="") as fh:
        for row in csv.DictReader(fh):
            rows.append(row)
    return rows


def fix_inline_html(snippet: str) -> str:
    """Normalize inline step markup for crisp print contrast."""
    if not snippet:
        return ""

    def _fix_pill(match: re.Match[str]) -> str:
        bg = match.group(1).upper()
        fg = "#FFFFFF" if bg in DARK_PILL_HEX else match.group(2)
        return f"<span class='w-pill' style='background:{bg};color:{fg};'>"

    out = re.sub(
        r"<span class='w-pill' style='background:(#[0-9A-Fa-f]{6});color:(#[0-9A-Fa-f]{6});'>",
        _fix_pill,
        snippet,
    )
    return out


def optimize_photo(src_path: str, work_dir: str, max_width: int, quality: int = 88) -> str:
    """Convert large photographic PNG renders to compact JPEG in work_dir for reasonable PDF size."""
    stem = Path(src_path).stem
    dst_path = os.path.join(work_dir, f"{stem}_{max_width}w.jpg")
    if os.path.exists(dst_path):
        return dst_path

    # Prefer Pillow when installed.
    try:
        from PIL import Image  # type: ignore

        with Image.open(src_path) as im:
            im = im.convert("RGB")
            if im.width > max_width:
                ratio = max_width / float(im.width)
                im = im.resize((max_width, int(round(im.height * ratio))), Image.Resampling.LANCZOS)
            im.save(dst_path, "JPEG", quality=quality, optimize=True)
        return dst_path
    except Exception:
        pass

    # Fallback to macOS `sips` if available.
    sips = shutil.which("sips")
    if sips:
        try:
            subprocess.run(
                [
                    sips,
                    "-s",
                    "format",
                    "jpeg",
                    "-s",
                    "formatOptions",
                    str(quality),
                    "--resampleWidth",
                    str(max_width),
                    src_path,
                    "--out",
                    dst_path,
                ],
                check=True,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            if os.path.exists(dst_path):
                return dst_path
        except Exception:
            pass

    return src_path


def img_uri(path: str) -> str:
    return Path(path).resolve().as_uri()


def find_chrome() -> str | None:
    """Locate a Chrome or Chromium binary for headless PDF rendering."""
    env = os.environ.get("CHROME_BIN")
    if env and os.path.isfile(env):
        return env
    candidates = [
        "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
        "/Applications/Chromium.app/Contents/MacOS/Chromium",
        shutil.which("google-chrome"),
        shutil.which("google-chrome-stable"),
        shutil.which("chromium"),
        shutil.which("chromium-browser"),
    ]
    for c in candidates:
        if c and os.path.isfile(c):
            return c
    return None


# ---------------------------------------------------------------------------
# Compact step reference snippets (kept concise so every step fits 1 page)
# ---------------------------------------------------------------------------
STEP_DIAGRAM_CROSSREF: dict[str, tuple[str, int]] = {
    "03": ("Switch Cradles & Pinouts Diagram", 21),
    "06": ("Power Harness & Rail Distribution Diagrams", 20),
    "09": ("Lid Ribbon Layout Diagram", 21),
    "10": ("Hinge Ribbon Routing Diagram", 22),
    "14": ("Pi 5 Ports & Ribbons Diagram", 22),
}


def step_quick_note(st: dict) -> str:
    """Return a compact, high-value reference strip tailored for steps that benefit from one."""
    num = st["num"]
    if num == "01":
        return (
            "<div class='qref'>"
            "<div class='qref-title'>12-Pin FFC Trace Map (Top &amp; Bottom match from ● = #1)</div>"
            "<div class='qref-grid qref-4'>"
            "<span><b>T1 ●</b> 3.3V → Pin 1</span>"
            "<span><b>T2</b> GND → Pin 34</span>"
            "<span><b>T3</b> CLK → Pin 23</span>"
            "<span><b>T4</b> DI → Pin 19</span>"
            "<span><b>T5</b> CS → Pin 15</span>"
            "<span><b>T6</b> Mic SCK → Pin 12</span>"
            "<span><b>T7</b> Mic WS → Pin 35</span>"
            "<span><b>T8</b> Mic SD → Pin 38</span>"
            "</div>"
            "</div>"
        )
    if num == "02":
        return (
            "<div class='qref'>"
            "<div class='qref-title'>#3885 Speaker Pad Map (100 mm leads)</div>"
            "<div class='qref-grid qref-3'>"
            "<span><b>1 · SIG</b> → Pin 33 (GPIO 13)</span>"
            "<span><b>2 · 3–5V (Red)</b> → +5V WAGO L3 (bare)</span>"
            "<span><b>3 · GND</b> → Pin 39 (GND)</span>"
            "</div>"
            "</div>"
        )
    if num == "03":
        return (
            "<div class='qref'>"
            "<div class='qref-title'>Switch Pin Quick Map (All 8 GNDs → 5-Lever WAGO → Pin 14)</div>"
            "<div class='qref-grid qref-4'>"
            "<span><b>5i East</b> (Scan) → Pin 11</span>"
            "<span><b>5i South</b> (Back) → Pin 13</span>"
            "<span><b>5i North</b> (Ask) → Pin 22</span>"
            "<span><b>5i West</b> (Listen) → Pin 18</span>"
            "<span><b>5j UP</b> → Pin 16</span>"
            "<span><b>5j DOWN</b> → Pin 37</span>"
            "<span><b>5j LEFT (90°)</b> → Pin 29</span>"
            "<span><b>5j RIGHT</b> → Pin 31</span>"
            "</div>"
            "</div>"
        )
    if num == "04":
        return (
            "<div class='qref'>"
            "<div class='qref-title'>#2226 Back Pad Map (125 mm leads · leave DATA OUT empty)</div>"
            "<div class='qref-grid qref-3'>"
            "<span><b>PWR (Red 5V)</b> → +5V WAGO L3 (bare)</span>"
            "<span><b>GND (Blk)</b> → Pin 20 (direct socket)</span>"
            "<span><b>DATA IN (Grn)</b> → Pin 36 (GPIO 16)</span>"
            "</div>"
            "</div>"
        )
    if num == "05":
        return (
            "<div class='qref'>"
            "<div class='qref-title'>GPS UART0 Crossover (110 mm leads · leave PPS open)</div>"
            "<div class='qref-grid qref-4'>"
            "<span><b>VCC (3.3V)</b> → Pin 17</span>"
            "<span><b>GND</b> → Pin 25</span>"
            "<span><b>TXD</b> → Pin 10 (RXD0)</span>"
            "<span><b>RXD</b> → Pin 8 (TXD0)</span>"
            "</div>"
            "</div>"
        )
    if num == "06":
        return (
            "<div class='qref'>"
            "<div class='qref-title'>WAGO Lever Summary (CAD-Synced Cut Lengths · Entries-Up South Bay Rails)</div>"
            "<div class='qref-grid qref-2'>"
            "<span><b>+5V WAGO:</b> L1 Pololu VOUT (90 mm) · L2 2× Red (205 mm) → Pins 2 &amp; 4 · L3 Speaker + Gem Red</span>"
            "<span><b>GND WAGO:</b> L1 #4755 GND (105 mm) · L2 Pololu GND + Sw Ctr · L3 2× Blk (175 mm) → Pins 6 &amp; 9</span>"
            "</div>"
            "</div>"
        )
    if num == "08":
        return (
            "<div class='qref'>"
            "<div class='qref-title'>Step 08 Screw Count (25 total · stop as soon as seated in PLA)</div>"
            "<div class='qref-grid qref-3'>"
            "<span><b>6× M2×5:</b> 2 Pololu + 4 Speaker</span>"
            "<span><b>4× M2.5×4:</b> 4 #4755 USB-C Charger</span>"
            "<span><b>15× M2.5×5:</b> 4 Pi + 1 5m + 2 5n + 4 5j + 4 5i</span>"
            "</div>"
            "</div>"
        )
    if num == "09":
        return (
            "<div class='qref'>"
            "<div class='qref-title'>Step 09 Screw Count (14 total · watch blind-bore depths!)</div>"
            "<div class='qref-grid qref-3'>"
            "<span><b>4× M2×3:</b> Camera 3 (2.0 mm blind)</span>"
            "<span><b>6× M2.5×4:</b> 4 Sharp + 2 opt. 5p mic</span>"
            "<span><b>4× M2.5×5:</b> Main display (outside → in)</span>"
            "</div>"
            "</div>"
        )
    if num == "11":
        p1, p2 = S.plates()[:2]
        p1_codes = ", ".join(f"<code>{c}</code>" for c, _, _ in p1["parts"])
        p2_codes = ", ".join(f"<code>{c}</code>" for c, _, _ in p2["parts"])
        return (
            "<div class='qref'>"
            "<div class='qref-title'>Parts Included on Plates 1 &amp; 2</div>"
            f"<div class='qref-line'><b>Plate 1 (Terracotta · {html.escape(p1['est'])}):</b> {p1_codes}</div>"
            f"<div class='qref-line'><b>Plate 2 (Creme Plain PLA · {html.escape(p2['est'])}):</b> {p2_codes}</div>"
            "</div>"
        )
    if num == "12":
        p3, p4 = S.plates()[2:4]
        p3_codes = ", ".join(f"<code>{c}</code>" for c, _, _ in p3["parts"])
        p4_codes = ", ".join(f"<code>{c}</code>" for c, _, _ in p4["parts"])
        return (
            "<div class='qref'>"
            "<div class='qref-title'>Parts Included on Plates 3 &amp; 4</div>"
            f"<div class='qref-line'><b>Plate 3 (Espresso 100% Solid · {html.escape(p3['est'])}):</b> {p3_codes}</div>"
            f"<div class='qref-line'><b>Plate 4 (Charcoal · {html.escape(p4['est'])}):</b> {p4_codes}</div>"
            "</div>"
        )
    return ""


# ---------------------------------------------------------------------------
# HTML page builders
# ---------------------------------------------------------------------------
TOTAL_PAGES = 24


def page_chrome(page_num: int, section_badge: str, running_title: str, body_html: str, extra_cls: str = "") -> str:
    return (
        f"<section class='page {extra_cls}' id='page-{page_num:02d}'>"
        "<header class='run-head'>"
        "<div class='run-left'>"
        "<span class='brand-dot'></span>"
        "<span class='brand-name'>GEMMADEX</span>"
        "<span class='run-sep'>·</span>"
        f"<span class='run-title'>{html.escape(running_title)}</span>"
        "</div>"
        f"<div class='run-badge'>{html.escape(section_badge)}</div>"
        "</header>"
        f"<div class='page-body'>{body_html}</div>"
        "<footer class='run-foot'>"
        "<span>GemmaDex Illustrated Assembly Manual · CC BY 4.0</span>"
        f"<span class='page-num'>{page_num:02d} / {TOTAL_PAGES:02d}</span>"
        "</footer>"
        "</section>"
    )


def build_cover(work_dir: str, creators: list[str]) -> str:
    hero_open = img_uri(optimize_photo(os.path.join(IMAGES_DIR, "gemmadex_open.png"), work_dir, 1400, 88))
    thumb_front = img_uri(optimize_photo(os.path.join(IMAGES_DIR, "gemmadex_front.png"), work_dir, 720, 86))
    thumb_closed = img_uri(optimize_photo(os.path.join(IMAGES_DIR, "gemmadex_closed.png"), work_dir, 720, 86))
    thumb_back = img_uri(optimize_photo(os.path.join(IMAGES_DIR, "gemmadex_back.png"), work_dir, 720, 86))

    creators_line = " · ".join(html.escape(c) for c in creators) if creators else "Open-Source Community Contributors"

    return f"""
<section class="page cover-page" id="page-01">
  <div class="cover-spine"></div>
  <div class="cover-inner">
    <div class="cover-top">
      <div class="cover-kicker">OPEN-SOURCE HARDWARE BUILD BOOKLET · GOOGLE CREATIVE LAB</div>
      <h1 class="cover-title">GemmaDex</h1>
      <div class="cover-subtitle">Illustrated Assembly Manual</div>
      <p class="cover-lead">
        Step-by-step illustrated build guide for an offline, one-handed, flip-open AI field guide
        powered by Raspberry Pi 5, Gemma 4 (from the Gemma family of open models from Google),
        BioCLIP 2, and Perch 2.0 — wired point-to-point with no custom PCB and housed in a 4-plate
        3D-printed enclosure.
      </p>
    </div>

    <div class="cover-hero-wrap">
      <img class="cover-hero" src="{hero_open}" alt="GemmaDex open view in Terracotta and Creme" />
    </div>

    <div class="cover-strip">
      <figure><img src="{thumb_front}" alt="Front open view" /><figcaption>Dual-Screen Deck</figcaption></figure>
      <figure><img src="{thumb_closed}" alt="Closed clamshell" /><figcaption>Closed Clamshell</figcaption></figure>
      <figure><img src="{thumb_back}" alt="Rear camera and vents" /><figcaption>Rear Camera &amp; Vents</figcaption></figure>
    </div>

    <div class="cover-specs">
      <div class="spec-box">
        <div class="spec-k">Compute &amp; AI</div>
        <div class="spec-v">Raspberry Pi 5 (16 GB)</div>
        <div class="spec-s">Active Cooler · 128 GB A2 microSD</div>
      </div>
      <div class="spec-box">
        <div class="spec-k">Dual Displays &amp; Optics</div>
        <div class="spec-v">3.5&quot; DSI + 2.7&quot; Sharp LCD</div>
        <div class="spec-s">Camera Module 3 · INMP441 Mic · GPS</div>
      </div>
      <div class="spec-box">
        <div class="spec-k">Battery &amp; Power</div>
        <div class="spec-v">3.7 V · 10,050 mAh Pack</div>
        <div class="spec-s">U3V70A @ 5.15 V · bq24074 USB-C</div>
      </div>
      <div class="spec-box">
        <div class="spec-k">Enclosure &amp; Build</div>
        <div class="spec-v">4 PLA Plates · 53 Screws</div>
        <div class="spec-s">~14h 21m · 259 g · ~2h Assembly</div>
      </div>
    </div>

    <div class="cover-footer">
      <div class="cover-credits">
        <strong>Credits:</strong> Created at Google Creative Lab · {creators_line}
      </div>
      <div class="cover-license">
        <span><strong>Manual &amp; Diagrams:</strong> CC BY 4.0</span>
        <span><strong>Code &amp; CAD:</strong> Apache License 2.0</span>
        <span><strong>Edition:</strong> Printable Illustrated Booklet (US Letter)</span>
      </div>
    </div>
  </div>
</section>
"""


def build_toc_and_before(steps: list[dict]) -> str:
    # Build TOC rows grouped by section
    p1_items = "".join(
        f"<a class='toc-row' href='#page-{5 + int(st['num']):02d}'>"
        f"<span class='toc-step'>{st['num']}</span>"
        f"<span class='toc-name'>{html.escape(re.sub(r'<[^>]+>', '', st['title']))}</span>"
        f"<span class='toc-meta'>{html.escape(st['time'])}</span>"
        f"<span class='toc-pg'>{5 + int(st['num']):02d}</span></a>"
        for st in steps
        if st["phase"] == "p1"
    )
    p2_items = "".join(
        f"<a class='toc-row' href='#page-{5 + int(st['num']):02d}'>"
        f"<span class='toc-step'>{st['num']}</span>"
        f"<span class='toc-name'>{html.escape(re.sub(r'<[^>]+>', '', st['title']))}</span>"
        f"<span class='toc-meta'>{html.escape(st['time'])}</span>"
        f"<span class='toc-pg'>{5 + int(st['num']):02d}</span></a>"
        for st in steps
        if st["phase"] == "p2"
    )
    p3_items = "".join(
        f"<a class='toc-row' href='#page-{5 + int(st['num']):02d}'>"
        f"<span class='toc-step'>{st['num']}</span>"
        f"<span class='toc-name'>{html.escape(re.sub(r'<[^>]+>', '', st['title']))}</span>"
        f"<span class='toc-meta'>{html.escape(st['time'])}</span>"
        f"<span class='toc-pg'>{5 + int(st['num']):02d}</span></a>"
        for st in steps
        if st["phase"] == "p3"
    )

    body = f"""
  <div class="sec-head">
    <h1>Contents &amp; Before You Start</h1>
    <p class="sec-sub">Soldering-first workflow: print the 4 enclosure plates while you wire and bench-test every module on the Pi 5, then pack and close the case.</p>
  </div>

  <div class="phase-banner">
    <div class="phase-card">
      <div class="phase-pill">PHASE 1 · STEPS 01–07 · ~70 MIN</div>
      <div class="phase-h">Soldering &amp; Bench Wiring</div>
      <p>Wire the memory display, 12-pin FFC adapters, audio, 8 switch cradles, optional Light Gem &amp; GPS, and 5.15 V power harness, then bench-test on the Pi 5.</p>
    </div>
    <div class="phase-card">
      <div class="phase-pill">PHASE 2 · STEPS 08–10 · ~42 MIN</div>
      <div class="phase-h">Shell, Lid &amp; Click Hinge</div>
      <p>Pack the 40.1 mm palm tub &amp; control deck, populate the upper lid (camera ring first, 4× M2×3 screws), pot the epoxy-keyed 172° click hinge, and close with 8 corner screws.</p>
    </div>
    <div class="phase-card">
      <div class="phase-pill">PHASE 3 · STEPS 11–14 · REF</div>
      <div class="phase-h">Print Plates &amp; Reference</div>
      <p>PrusaSlicer 3MF print plates 1–4, fit coupons, Pi 5 Active Cooler / microSD / nano-USB placement, and 22-pin / 15-pin ZIF ribbon orientation key.</p>
    </div>
  </div>

  <div class="two-col toc-layout">
    <div class="col">
      <div class="card">
        <div class="card-h">Booklet Contents</div>
        <div class="toc-group-h">Preparation &amp; Safety</div>
        <a class="toc-row" href="#page-01"><span class="toc-dot"></span><span class="toc-name">Cover &amp; Hardware Specifications</span><span class="toc-pg">01</span></a>
        <a class="toc-row" href="#page-03"><span class="toc-dot"></span><span class="toc-name">Safety &amp; Critical Power Rules (Read First!)</span><span class="toc-pg">03</span></a>
        <a class="toc-row" href="#page-04"><span class="toc-dot"></span><span class="toc-name">Tools, 53-Screw Fastener Schedule &amp; Print Plates</span><span class="toc-pg">04</span></a>
        <a class="toc-row" href="#page-05"><span class="toc-dot"></span><span class="toc-name">Compact Bill of Materials (BOM)</span><span class="toc-pg">05</span></a>

        <div class="toc-group-h">Phase 1 · Soldering &amp; Bench Wiring</div>
        {p1_items}

        <div class="toc-group-h">Phase 2 · Shell, Lid &amp; Click Hinge</div>
        {p2_items}

        <div class="toc-group-h">Phase 3 · Plates &amp; Reference Sheets</div>
        {p3_items}

        <div class="toc-group-h">Companion Diagrams &amp; Appendices</div>
        <a class="toc-row" href="#page-20"><span class="toc-dot"></span><span class="toc-name">Power Harness &amp; Rail Distribution Diagrams</span><span class="toc-pg">20</span></a>
        <a class="toc-row" href="#page-21"><span class="toc-dot"></span><span class="toc-name">Switch Cradles &amp; Lid Ribbon Layout Diagrams</span><span class="toc-pg">21</span></a>
        <a class="toc-row" href="#page-22"><span class="toc-dot"></span><span class="toc-name">Hinge Ribbon Routing &amp; Pi 5 Ports Diagrams</span><span class="toc-pg">22</span></a>
        <a class="toc-row" href="#page-23"><span class="toc-dot"></span><span class="toc-name">Appendix A · 40-Pin GPIO Map &amp; FFC Traces</span><span class="toc-pg">23</span></a>
        <a class="toc-row" href="#page-24"><span class="toc-dot"></span><span class="toc-name">Appendix B · Bench-Test &amp; Closure Checklist</span><span class="toc-pg">24</span></a>
      </div>
    </div>

    <div class="col">
      <div class="card">
        <div class="card-h">5 Things to Do Before You Start</div>
        <ol class="clean-ol">
          <li><strong>Print fit coupons and shells first.</strong> Print the hinge fit coupon (27 min) and camera fit coupon (9 min) before starting the 4 main plates (~14h 21m total). Start Plates 1 &amp; 2 before heating your soldering iron.</li>
          <li><strong>Pick your right hinge knuckle (0° vs 90°).</strong> Plate 3 (PLA, 100% solid) includes both right knuckles: <code>07a_hinge_knuckle_right_0deg</code> (V-notch underneath) and <code>07a_hinge_knuckle_right_90deg</code> (smooth). Read the hinge fit coupon clocking dial at the closed detent: ≈0°/180° → 0° knuckle; ≈90°/270° → 90° knuckle. Confirm with a dry fit in Step 10 before potting in two-part epoxy so the lid closes flat.</li>
          <li><strong>Sort your 53 screws (no heat-set inserts).</strong> All 53 screws are M2 or M2.5 pan-head. 49 thread directly into crush-rib printed bosses; 4× M2.5×5 thread into the main display's own metal standoffs. The Light Gem (Step 04) and GPS (Step 05) are optional.</li>
          <li><strong>Prepare the Raspberry Pi 5 on USB-C first.</strong> Clip the Active Cooler, flash a 128 GB A2 microSD card (holds OS + all AI models + optional Wikipedia without needing a USB drive), and run <code>configure_pi_boot.sh</code> &amp; <code>setup_pi.sh</code> while on USB-C desk power — <em>before</em> connecting the battery harness in Step 07.</li>
          <li><strong>Keep Appendix A open at your bench.</strong> Page 23 shows the complete physical 40-pin header map and 12-pin FFC trace table for fast verification before every power-on.</li>
        </ol>
      </div>

      <div class="callout callout-info">
        <div class="callout-t">Note · CAD-Checked Revision Details</div>
        <p>Earlier test-fitted prototypes used a previous case revision. The current deeper 40.1 mm tub, 7.05 mm under-battery wire vault, entries-up South WAGO rail, West-wall GPS card slot &amp; deck roof pocket, vent slots, 4-screw switch cradles, 4.5 mm hinge tenon mortises, epoxy-potted 172° hinge, M2×3 blind camera screws, and non-crossing ribbon layout (display left, camera right) are verified in CAD only. Dry-fit carefully; if PLA binds, trim lightly rather than forcing it.</p>
      </div>

      <div class="callout callout-warm">
        <div class="callout-t">Note · Wire &amp; Button Colours Are Examples</div>
        <p>The step plates show suggested wire colours and action-button caps in red (east), blue (south), yellow (north), and black (west). Use any colours you prefer: buttons are always named by compass position (north, east, south, west) and every wire by its exact Pi pin number.</p>
      </div>
    </div>
  </div>
"""
    return page_chrome(2, "BEFORE YOU START", "Contents & Build Roadmap", body)


def build_safety_and_power() -> str:
    body = """
  <div class="sec-head">
    <h1>Safety &amp; Critical Power Rules</h1>
    <p class="sec-sub">Read this entire page before wiring Step 06. Raspberry Pi 5 has thin 5 V headroom on a single 3.7 V lithium-ion pack — following these rules prevents brownouts and damaged boards.</p>
  </div>

  <div class="danger-banner">
    <div class="danger-title">CRITICAL POWER RULES — DO NOT SKIP (see docs/POWER.md)</div>
    <div class="danger-grid">
      <div class="danger-item">
        <div class="di-head">1 · Never Dual-Power the Pi 5</div>
        <p><strong>Never plug a wall supply into the Pi 5's own USB-C port while the boost converter feeds GPIO pins 2 &amp; 4.</strong> Two 5 V supplies will fight over one rail. Unplug pins 2 &amp; 4 for USB-C desk work; once assembled, charge <em>only</em> via the #4755 bottom-edge USB-C port.</p>
      </div>
      <div class="danger-item">
        <div class="di-head">2 · Use Pololu U3V70A Set to 5.15 V</div>
        <p>The Pi 5 flags under-voltage below <strong>4.63 V ± 5 %</strong>. Set an adjustable <strong>Pololu U3V70A</strong> to <strong>5.15 V</strong> unloaded (accept 5.10–5.20 V; never &gt; 5.25 V) and tack the trimmer with nail polish/hot glue. Drawings show fixed U3V70F5 (same board/pinout, ±4 % tolerance can dip to 4.80 V — only use F5 if it measures ≥ 5.05 V unloaded).</p>
      </div>
      <div class="danger-item">
        <div class="di-head">3 · Charger Rate &amp; Flat-Pack No-Boot</div>
        <p>GemmaDex <strong>will not boot from USB-C alone</strong> with a flat or missing battery: switch OFF and charge ≥ 30 min first. The #4755 charger defaults to <strong>1.0 A</strong>; cut its 1.0 A jumper and bridge the <strong>1.5 A</strong> jumper for faster charging (~7 h full). Never connect Pololu VIN to #4755 <code>LOAD</code> (1.5 A / 4.4 V limit); always wire direct from <code>BATT (+)</code>.</p>
      </div>
      <div class="danger-item">
        <div class="di-head">4 · 3.3 V vs 5 V &amp; Header Alignment</div>
        <p>The memory display, INMP441 microphone, and GPS are <strong>3.3 V only</strong> — connect only to Pi pins <strong>1 and 17</strong> (never a WAGO, never 5 V; 5 V instantly destroys the mic). Always switch OFF before plugging anything, and <strong>sight down both 40-pin rows</strong> before switching on so a shifted socket cannot short Pin 2 (5 V) to Pin 1 (3.3 V).</p>
      </div>
    </div>
  </div>

  <div class="two-col" style="margin-top:9px;">
    <div class="col">
      <div class="card">
        <div class="card-h">Battery-Side Current, Header Wiring &amp; Bulk Capacitors</div>
        <ul class="tight-ul">
          <li><strong>JST-PH 2 A rating:</strong> The #5035 pack's factory JST-PH plug and leads are rated 2 A, while a camera + AI scan burst draws ~3.5 A briefly on the battery side. Keep the factory JST plug for safety, keep the <code>BATT (+) → VIN</code> 18–20 AWG wire short, and add the optional bulk capacitors below. (Experienced builders may bypass the JST plug per <code>docs/POWER.md</code> section 3 — cut one lead at a time!)</li>
          <li><strong>Dual 5 V &amp; dual GND header feeds:</strong> Wire <em>both</em> 5 V pins (2 &amp; 4) and <em>both</em> power grounds (6 &amp; 9) using 18–20 AWG wire with crimped sockets (never thin jumper wires). Run <code>software/scripts/configure_pi_boot.sh</code> to set <code>PSU_MAX_CURRENT=5000</code> in EEPROM and <code>usb_max_current_enable=1</code>.</li>
          <li><strong>Recommended bulk capacitors:</strong> Tack-solder a <strong>1000–2200 µF (≥10 V)</strong> low-ESR radial cap across boost <code>VIN</code>/<code>GND</code> wires and a <strong>470–1000 µF (≥6.3 V)</strong> cap across <code>VOUT</code>/<code>GND</code> wires ~10 mm from the board. <strong>Polarised: striped lead goes to GND.</strong></li>
          <li><strong>Storage tip:</strong> A single 128 GB A2 microSD card avoids USB 3 enumeration inrush on the 5 V rail.</li>
        </ul>
      </div>

      <div class="card" style="margin-top:8px;">
        <div class="card-h">Estimated Power Budget &amp; Health Checks</div>
        <table class="mini-tbl">
          <thead><tr><th>Operating State</th><th>5 V Rail</th><th>Battery (3.6 V, 88%)</th></tr></thead>
          <tbody>
            <tr><td>Idle, dual screens on</td><td>~0.8 A (4 W)</td><td>~1.3 A (~8–9 h runtime)</td></tr>
            <tr><td>Scan burst (camera + AI + voice)</td><td>~2.2 A (11 W)</td><td>~3.5 A</td></tr>
            <tr><td>Peak (all cores + USB enum)</td><td>~3.0 A</td><td>~4.7 A</td></tr>
          </tbody>
        </table>
        <div class="mini-check-bar">
          Verify after boot: <code>vcgencmd get_throttled</code> → <strong><code>0x0</code></strong> &nbsp;|&nbsp; <code>EXT5V_V</code> → <strong>≥ 5.0 V</strong> while scanning
        </div>
      </div>
    </div>

    <div class="col">
      <div class="card">
        <div class="card-h">Workshop &amp; Lithium-Ion Handling Safety</div>
        <ul class="tight-ul">
          <li><strong>Lithium-ion battery (#5035):</strong> Stores 37 Wh of energy. Never puncture, crush, bend, or short-circuit the pack. Keep it unplugged while soldering; plug it in only for meter checks and bench tests. Never charge unattended, near flammables, or if swollen/hot/damaged. Recycle damaged cells safely.</li>
          <li><strong>Soldering:</strong> Work in a ventilated space, wear eye protection, use an iron stand, and wash hands afterwards. Always solder switches and boards on your silicone mat — never inside printed PLA parts.</li>
          <li><strong>Static (ESD):</strong> Touch a grounded metal surface before handling the Pi 5, displays, or camera, and hold PCBs by their edges.</li>
          <li><strong>ZIF ribbon latches:</strong> Lift gently (~1.5 mm), insert flat without force, press latch down. Never pull a ribbon out while latched.</li>
          <li><strong>Two-part epoxy:</strong> Work in a ventilated space, wipe a thin film of petroleum jelly onto the moving hinge seam so epoxy cannot bridge it, and let the epoxy cure fully before cycling the hinge.</li>
        </ul>
      </div>

      <div class="callout callout-danger" style="margin-top:8px;">
        <div class="callout-t">Field Use Disclaimer (Educational Project Only)</div>
        <p><strong>GemmaDex is NOT a safety device, foraging guide, or medical tool.</strong> On-device AI identifications from a photo or birdsong clip can be wrong — even when confident. <strong>Never eat, touch, handle, or use as a remedy any wild plant, fungus, or animal based on GemmaDex.</strong> Always confirm with a qualified local expert. For poisoning, bites, stings, or emergencies, contact local emergency services or poison control (US: 1-800-222-1222) immediately. Respect wildlife and local park laws.</p>
      </div>
    </div>
  </div>
"""
    return page_chrome(3, "SAFETY & POWER", "Safety & Critical Power Guide", body)


def build_tools_fasteners_printing() -> str:
    plates = S.plates()
    plate_rows = []
    for p in plates:
        parts_count = len(p["parts"])
        prof = "6 walls · 100% solid" if p["n"] == 3 else "4 walls · 20% gyroid"
        plate_rows.append(
            f"<tr><td><strong>Plate {p['n']}</strong></td>"
            f"<td>{html.escape(p['spool'])}</td>"
            f"<td><code>{html.escape(os.path.basename(p['file']))}</code></td>"
            f"<td>{parts_count} parts</td>"
            f"<td>{prof}</td>"
            f"<td>{html.escape(p['est'])}</td></tr>"
        )
    plate_rows_html = "\n".join(plate_rows)

    body = f"""
  <div class="sec-head">
    <h1>Tools, Fastener Schedule &amp; Print Plates</h1>
    <p class="sec-sub">Everything needed on the workbench before starting Step 01. All 53 fasteners are standard M2 / M2.5 pan-head screws — no heat-set inserts or nuts required.</p>
  </div>

  <div class="card">
    <div class="card-h">Workbench Tools &amp; Consumables Checklist</div>
    <div class="tool-grid">
      <div>☐ Temperature-controlled soldering iron (330 °C) &amp; rosin-core solder</div>
      <div>☐ Multimeter (continuity beep + DC volts)</div>
      <div>☐ Flush cutters &amp; wire strippers (18–30 AWG)</div>
      <div>☐ 2.54 mm crimp tool for single-pin female header sockets</div>
      <div>☐ PH0 &amp; PH1 drivers (round shaft ≥40 mm for tub) + tweezers</div>
      <div>☐ Fine-tip permanent marker (for <code>● = #1</code> FFC dots)</div>
      <div>☐ 12 mm cloth harness tape + double-sided foam tape</div>
      <div>☐ Hot glue gun + two-part epoxy (metal-filled or 5-min) + petroleum jelly</div>
      <div>☐ Ø2 mm heat-shrink tubing + deburring tool/knife</div>
      <div>☐ Computer with PrusaSlicer (or 0.4 mm FDM slicer)</div>
    </div>
  </div>

  <div class="card" style="margin-top:9px;">
    <div class="card-h">Fastener Schedule — 53 Total Screws (49 Self-Tapping in PLA + 4 Metal Standoffs)</div>
    <table class="data-tbl">
      <thead>
        <tr>
          <th style="width:14%;">Screw Size</th>
          <th style="width:7%;text-align:center;">Qty</th>
          <th style="width:17%;">Used In</th>
          <th>Exact Mounting Locations &amp; Critical Limits</th>
        </tr>
      </thead>
      <tbody>
        <tr>
          <td><strong>M2 × 3 mm</strong><br><span class="muted">Pan / flat</span></td>
          <td class="num"><strong>4</strong></td>
          <td>Step 09 (Lid)</td>
          <td><strong>Pi Camera Module 3</strong> → 4 blind bosses in <code>03_lid_back_shell</code> (insert <code>06_camera_ring</code> from inside first). <span class="warn-txt">Never use longer:</span> bores are 2.0 mm deep (CAD-derived; dry-check on printed lid).</td>
        </tr>
        <tr>
          <td><strong>M2 × 5 mm</strong><br><span class="muted">Pan head</span></td>
          <td class="num"><strong>8</strong></td>
          <td>Steps 08 &amp; 10</td>
          <td>2× Pololu boost converter (diagonal tub bosses) · 4× #3885 speaker (under deck grille) · 2× <code>07c_hinge_ribbon_cap</code> into <code>07b</code> spine at 172° open stop (Step 10).</td>
        </tr>
        <tr>
          <td><strong>M2.5 × 4 mm</strong><br><span class="muted">Pan head</span></td>
          <td class="num"><strong>10</strong></td>
          <td>Steps 08 &amp; 09</td>
          <td>4× #4755 USB-C charger (under control deck) · 4× Sharp 2.7&quot; memory display on <code>04_lid_front_bezel</code> (<span class="warn-txt">never 5 mm</span> — bottoms out &amp; marks front face) · 2× optional <code>05p_mic_retainer</code> (hot glue also works).</td>
        </tr>
        <tr>
          <td><strong>M2.5 × 5 mm</strong><br><span class="muted">Pan head</span></td>
          <td class="num"><strong>19</strong></td>
          <td>Steps 08 &amp; 09</td>
          <td>4× Pi 5 + 1× <code>05m</code> slide-switch clamp (tub) · 4× <code>05j</code> D-pad cradle + 4× <code>05i</code> action cradle + 2× <code>05n</code> pill keeper (deck) · 4× Waveshare 3.5&quot; main display (outside → in through lid back into metal standoffs).</td>
        </tr>
        <tr>
          <td><strong>M2.5 × 6 mm</strong><br><span class="muted">Pan head</span></td>
          <td class="num"><strong>12</strong></td>
          <td>Step 10 (Close)</td>
          <td>2× <code>07b_hinge_lid_barrel</code> → lid back shell · 2× <code>07a</code> hinge knuckles → tub mortises (<code>M2.5×8</code> also fits) · 4× lid bezel corners (<code>03 ↔ 04</code>) · 4× bottom tub counterbores (<code>01 ↔ 02</code>, 37.9 mm deep Ø5.5 mm: use round-shaft PH0/PH1 ≥40 mm).</td>
        </tr>
      </tbody>
    </table>
    <div class="strip-row">
      <span><strong>Per-Step Totals:</strong></span>
      <span><strong>Step 08:</strong> 6× M2×5 · 4× M2.5×4 · 15× M2.5×5 (25)</span>
      <span><strong>Step 09:</strong> 4× M2×3 · 6× M2.5×4 · 4× M2.5×5 (14)</span>
      <span><strong>Step 10:</strong> 2× M2×5 · 12× M2.5×6 (14; M2.5×8 fits 07a)</span>
    </div>
    <div class="micro-note">
      <strong>PLA Boss Rule:</strong> Do not pre-tap or drill screw bosses — crush ribs let screws cut clean threads. Stop turning the instant a screw seats so you do not strip the PLA. The NeoPixel Jewel takes no screws (press-fit + dab of hot glue).
    </div>
  </div>

  <div class="card" style="margin-top:9px;">
    <div class="card-h">3D Printing Summary — 4 Plates + Fit Coupons (~14 h 21 min · 259 g PLA, No Supports)</div>
    <table class="data-tbl">
      <thead>
        <tr>
          <th style="width:10%;">Plate</th>
          <th style="width:24%;">Filament / Colour</th>
          <th style="width:27%;">PrusaSlicer Project</th>
          <th style="width:10%;">Count</th>
          <th style="width:16%;">Settings (0.20 mm)</th>
          <th style="width:13%;">Est. (MK4)</th>
        </tr>
      </thead>
      <tbody>
        {plate_rows_html}
        <tr class="sub-row">
          <td><strong>Coupons</strong></td>
          <td>Espresso + Terracotta</td>
          <td><code>coupon_hinge.3mf</code>, <code>coupon_camera.3mf</code></td>
          <td>2 tests</td>
          <td>3 walls · 15% gyroid</td>
          <td>~36 min · 7.6 g</td>
        </tr>
      </tbody>
    </table>
    <div class="micro-note">
      <strong>Print before soldering:</strong> Print both fit coupons first to confirm hinge epoxy-potting clearance, clocking dial (0° vs 90° right knuckle), and camera ring fit. Print Plate 3 in <strong>PLA (not PETG)</strong>, 6 walls, 100% solid (keep 5 mm brim on upright <code>07b</code>). Print <code>02_upper_control_deck</code> in <strong>plain non-metallic PLA</strong> so GPS receives satellite signals cleanly.
    </div>
  </div>
"""
    return page_chrome(4, "PREP & HARDWARE", "Tools, Fasteners & Print Plates", body)


def build_bom_page() -> str:
    bom = read_bom()
    rows_html = []
    filaments: list[tuple[str, str, str, str]] = []
    swatch_map = {"F1": "#BA5B3C", "F2": "#F2ECE0", "F3": "#533528", "F4": "#3A3D42"}

    for row in bom:
        ref = row["ref"].strip()
        cat = row["category"].strip()
        part = row["part"].strip()
        qty = row["qty"].strip()
        req = "Req" if row["required"].strip().upper() == "Y" else "Opt"
        req_cls = "badge-req" if req == "Req" else "badge-opt"
        notes = row["notes"].strip()

        if cat == "Tool":
            continue
        if cat == "Filament":
            filaments.append((ref, swatch_map.get(ref, "#888888"), part, notes))
            continue

        short_note = notes.split(". ")[0].strip().rstrip(".")
        if len(short_note) > 84:
            short_note = short_note[:81].rstrip(" ,;:") + "…"
        short_part = part
        if len(short_part) > 74:
            short_part = short_part[:71].rstrip(" ,;:") + "…"
        rows_html.append(
            f"<tr>"
            f"<td class='bom-ref'>{html.escape(ref)}</td>"
            f"<td class='bom-cat'>{html.escape(cat)}</td>"
            f"<td class='bom-part'>{html.escape(short_part)}</td>"
            f"<td class='num'>{html.escape(qty)}</td>"
            f"<td class='num'><span class='{req_cls}'>{req}</span></td>"
            f"<td class='bom-note'>{html.escape(short_note)}</td>"
            f"</tr>"
        )

    fil_cards = "".join(
        f"<div class='fil-card'>"
        f"<span class='fil-sw' style='background:{col};'></span>"
        f"<div class='fil-txt'><strong>{html.escape(ref)}</strong> · {html.escape(p.replace('PLA 1.75 mm — ', ''))}"
        f"<div class='fil-note'>{html.escape(n.split('. ')[0])}</div></div>"
        f"</div>"
        for ref, col, p, n in filaments
    )

    body = f"""
  <div class="sec-head compact-head">
    <h1>Bill of Materials (Parts Overview)</h1>
    <p class="sec-sub">Complete parts list from <code>hardware/BOM.csv</code> (tools listed on Page 04). Every electronic component is off-the-shelf — no custom PCB required. Items marked <span class="badge-opt">Opt</span> can be omitted cleanly.</p>
  </div>

  <table class="bom-tbl">
    <thead>
      <tr>
        <th style="width:5%;">Ref</th>
        <th style="width:11%;">Group</th>
        <th style="width:39%;">Part &amp; Specification</th>
        <th style="width:4.5%;text-align:center;">Qty</th>
        <th style="width:5.5%;text-align:center;">Req</th>
        <th style="width:35%;">Key Build Note</th>
      </tr>
    </thead>
    <tbody>
      {"".join(rows_html)}
    </tbody>
  </table>

  <div class="fil-strip-wrap">
    <div class="fil-strip-h">PLA 1.75 mm Filaments (~267 g total · plain PLA on deck · PLA, not PETG, on Plate 3)</div>
    <div class="fil-grid">{fil_cards}</div>
  </div>
"""
    return page_chrome(5, "PARTS LIST", "Bill of Materials (BOM)", body)


def build_step_page(st: dict, page_num: int) -> str:
    num = st["num"]
    phase_map = {
        "p1": "PHASE 1 · SOLDERING & BENCH WIRING",
        "p2": "PHASE 2 · SHELL, LID & HINGE",
        "p3": "PHASE 3 · PLATES & REFERENCE",
    }
    phase_badge = phase_map.get(st["phase"], "ASSEMBLY")
    step_img = img_uri(os.path.join(S.ASSEMBLY_DIR, st["img"]))
    title_html = fix_inline_html(st["title"])
    summary_html = fix_inline_html(st["summary"])

    grab_items = "".join(f"<li><span class='chk'>☐</span><span>{fix_inline_html(g)}</span></li>" for g in st.get("grab", []))
    action_items = "".join(
        f"<li><span class='act-n'>{i}</span><span class='act-t'>{fix_inline_html(a)}</span></li>"
        for i, a in enumerate(st.get("actions", []), 1)
    )

    cmd_html = ""
    if st.get("cmd"):
        cmd_html = f"<pre class='cmd-box'><code>{html.escape(st['cmd'])}</code></pre>"

    watch_html = ""
    if st.get("watchout"):
        watch_html = (
            "<div class='step-warn'>"
            "<div class='sw-label'>WATCHOUT</div>"
            f"<div class='sw-text'>{fix_inline_html(st['watchout'])}</div>"
            "</div>"
        )

    check_html = ""
    if st.get("pass_check"):
        check_html = (
            "<div class='step-check'>"
            "<div class='sc-label'>✓ CHECK BEFORE CONTINUING</div>"
            f"<div class='sc-text'>{fix_inline_html(st['pass_check'])}</div>"
            "</div>"
        )

    qref_html = step_quick_note(st)

    crossref_html = ""
    if num in STEP_DIAGRAM_CROSSREF:
        dlabel, dpage = STEP_DIAGRAM_CROSSREF[num]
        crossref_html = (
            f"<a class='diag-xref' href='#page-{dpage:02d}'>"
            f"↗ Full-width companion diagram: <strong>{html.escape(dlabel)}</strong> (Page {dpage:02d})"
            "</a>"
        )

    # Tighten slightly for dense steps (03, 06, 07, 09, 10) so zero lines ever clip
    dense_cls = "dense-step" if num in {"03", "06", "07", "08", "09", "10"} else ""

    body = f"""
  <div class="step-header">
    <div class="step-num-badge">{html.escape(num)}</div>
    <div class="step-head-text">
      <h1 class="step-title">{title_html}</h1>
      <div class="step-meta">
        <span class="meta-pill">⏱ {html.escape(st['time'])}</span>
        <span class="meta-pill">🔧 {html.escape(st['tools'])}</span>
      </div>
    </div>
  </div>

  <div class="plate-frame">
    <img class="step-plate" src="{step_img}" alt="Step {html.escape(num)} illustration" />
  </div>

  <div class="step-summary">{summary_html}</div>

  <div class="step-cols {dense_cls}">
    <div class="step-left">
      <div class="need-box">
        <div class="box-h">What You Need</div>
        <ul class="need-ul">{grab_items}</ul>
      </div>
      {watch_html}
      {check_html}
    </div>
    <div class="step-right">
      <div class="do-box">
        <div class="box-h">Do This</div>
        <ol class="act-ol">{action_items}</ol>
        {cmd_html}
      </div>
      {qref_html}
      {crossref_html}
    </div>
  </div>
"""
    clean_title = re.sub(r"<[^>]+>", "", st["title"])
    return page_chrome(page_num, phase_badge, f"Step {num} · {clean_title}", body, extra_cls=dense_cls)


def build_diagram_page(
    page_num: int,
    title: str,
    subtitle: str,
    top_img: str,
    top_caption: str,
    bot_img: str,
    bot_caption: str,
) -> str:
    body = f"""
  <div class="sec-head compact-head">
    <h1>{html.escape(title)}</h1>
    <p class="sec-sub">{html.escape(subtitle)}</p>
  </div>

  <div class="diag-stack">
    <figure class="diag-card">
      <div class="diag-cap">{html.escape(top_caption)}</div>
      <div class="diag-img-wrap"><img src="{img_uri(top_img)}" alt="{html.escape(top_caption)}" /></div>
    </figure>
    <figure class="diag-card">
      <div class="diag-cap">{html.escape(bot_caption)}</div>
      <div class="diag-img-wrap"><img src="{img_uri(bot_img)}" alt="{html.escape(bot_caption)}" /></div>
    </figure>
  </div>
"""
    return page_chrome(page_num, "COMPANION DIAGRAMS", title, body)


def build_gpio_appendix() -> str:
    # Map pin -> wire hex color from project_data.json
    pin_colors = {int(p["pin"]): p.get("color", "") for p in S.DATA["gpio_pins"]}

    rows_html = []
    for odd in range(1, 40, 2):
        even = odd + 1
        oname, ofn, ouse, _oconn, olen, _oawg = W.PINS[odd]
        ename, efn, euse, _econn, elen, _eawg = W.PINS[even]
        oc = pin_colors.get(odd, "")
        ec = pin_colors.get(even, "")

        def _pin_cell(pnum: int, pname: str, pfn: str, puse: str, plen: str, pcol: str, align_right: bool) -> str:
            used = bool(pcol) or (not puse.startswith(("Free", "Reserved")))
            dot_col = pcol if pcol else "#D6CFC3"
            cls = "pin-used" if used else "pin-free"
            short_use = puse
            if len(short_use) > 40:
                short_use = short_use[:38].rstrip() + "…"
            len_txt = f"{plen} mm" if plen else ""
            badge = f"<span class='pin-num {'p-used' if used else 'p-free'}' style='border-color:{dot_col};'>{pnum}</span>"
            dot = f"<span class='wire-dot' style='background:{dot_col};'></span>"
            if align_right:
                return (
                    f"<td class='g-len {cls}'>{html.escape(len_txt)}</td>"
                    f"<td class='g-use r {cls}'><strong>{html.escape(short_use)}</strong>"
                    f"<span class='g-fn'> {html.escape(pname)}{(' · ' + html.escape(pfn)) if pfn else ''}</span></td>"
                    f"<td class='g-pin r'>{dot}{badge}</td>"
                )
            return (
                f"<td class='g-pin l'>{badge}{dot}</td>"
                f"<td class='g-use l {cls}'><strong>{html.escape(short_use)}</strong>"
                f"<span class='g-fn'> {html.escape(pname)}{(' · ' + html.escape(pfn)) if pfn else ''}</span></td>"
                f"<td class='g-len {cls}'>{html.escape(len_txt)}</td>"
            )

        rows_html.append(
            "<tr>"
            + _pin_cell(odd, oname, ofn, ouse, olen, oc, align_right=True)
            + "<td class='g-mid'></td>"
            + _pin_cell(even, ename, efn, euse, elen, ec, align_right=False)
            + "</tr>"
        )

    ffc_rows = "".join(
        f"<tr><td class='num'><strong>{html.escape(t)}</strong></td>"
        f"<td><code>{html.escape(sig)}</code></td>"
        f"<td>{html.escape(lid)}</td>"
        f"<td><strong>{('—' if pi == '—' else 'Pin ' + html.escape(pi))}</strong></td></tr>"
        for t, sig, lid, pi in W.FFC_TRACES
    )

    body = f"""
  <div class="sec-head compact-head">
    <h1>Appendix A · 40-Pin GPIO Header &amp; Ribbon Quick Reference</h1>
    <p class="sec-sub">Physical Raspberry Pi 5 header layout (29 pins used, 11 free). Hold Pi 5 with USB &amp; Ethernet on the right: Pin 1 (square pad, 3.3 V) is inner-left; Pin 2 (5 V) is outer-left.</p>
  </div>

  <div class="card">
    <div class="card-h">Raspberry Pi 5 Physical 40-Pin Header (Odd Inner Row Left · Even Outer Row Right)</div>
    <table class="gpio-tbl">
      <thead>
        <tr>
          <th style="width:7%;">Cut</th>
          <th style="width:35%;text-align:right;">Odd Pin Function &amp; Signal</th>
          <th style="width:7%;text-align:right;">Odd</th>
          <th style="width:2%;"></th>
          <th style="width:7%;text-align:left;">Even</th>
          <th style="width:35%;text-align:left;">Even Pin Function &amp; Signal</th>
          <th style="width:7%;">Cut</th>
        </tr>
      </thead>
      <tbody>
        {"".join(rows_html)}
      </tbody>
    </table>
    <div class="micro-note">
      <strong>3.3 V pins:</strong> Pin 1 (memory display + mic via FFC Trace 1) &amp; Pin 17 (GPS). &nbsp;|&nbsp;
      <strong>5 V input:</strong> Pins 2 &amp; 4 (+5V WAGO L2, 18–20 AWG). &nbsp;|&nbsp;
      <strong>Power GND:</strong> Pins 6 &amp; 9 (GND WAGO L3, 18–20 AWG). &nbsp;|&nbsp;
      <strong>Button GND:</strong> Pin 14 (5-lever WAGO; Pin 30 free for optional second 3-lever WAGO or third power ground).
    </div>
  </div>

  <div class="two-col" style="margin-top:8px;">
    <div class="col">
      <div class="card">
        <div class="card-h">12-Pin B-Type FFC Trace Map (Lid ↔ Base)</div>
        <table class="mini-tbl">
          <thead><tr><th style="width:12%;text-align:center;">Trace</th><th style="width:22%;">Signal</th><th style="width:42%;">Lid Side</th><th style="width:24%;">Pi 5 Pin</th></tr></thead>
          <tbody>{ffc_rows}</tbody>
        </table>
      </div>
    </div>
    <div class="col">
      <div class="card">
        <div class="card-h">Hinge Ribbon Cables (Zero Folding)</div>
        <table class="mini-tbl">
          <thead><tr><th>Cable</th><th>Pi 5 Port</th><th>Stock / Routed</th></tr></thead>
          <tbody>
            <tr><td><strong>Main Display (DSI)</strong><br>22→15-pin DISPLAY</td><td><code>CAM/DISP 1</code><br>(near micro-HDMI)</td><td>300 mm / ~288 mm<br>Left hinge lane</td></tr>
            <tr><td><strong>Camera 3 (CSI)</strong><br>22→15-pin CAMERA</td><td><code>CAM/DISP 0</code><br>(near Ethernet)</td><td>300 mm / ~263 mm<br>Right hinge lane</td></tr>
            <tr><td><strong>Lid I/O (12-pin)</strong><br>0.5 mm B-type FFC</td><td>Base FFC Adapter<br>(NE deck bay)</td><td>250 mm / ~111 mm<br>Under CSI lane</td></tr>
          </tbody>
        </table>
        <div class="micro-note" style="margin-top:5px;">
          <strong>ZIF Contacts:</strong> At Pi 5, gold contacts face Ethernet on both slots. At Waveshare 3.5&quot;, contacts face <em>up</em> (away from PCB). At Camera 3, contacts face <em>down</em> (toward green PCB).
        </div>
      </div>
    </div>
  </div>
"""
    return page_chrome(23, "APPENDIX A · WIRING", "40-Pin GPIO & Ribbon Reference", body)


def build_checklist_appendix(creators: list[str]) -> str:
    creators_line = " · ".join(html.escape(c) for c in creators) if creators else "Open-Source Community Contributors"
    body = f"""
  <div class="sec-head compact-head">
    <h1>Appendix B · First-Boot, Bench-Test &amp; Closure Checklist</h1>
    <p class="sec-sub">Sign off each stage before sealing the enclosure. Catching a swapped wire or low boost voltage on the bench takes two minutes; chasing it inside a closed clamshell takes twenty.</p>
  </div>

  <div class="two-col">
    <div class="col">
      <div class="card">
        <div class="card-h">1 · Pre-Power Inspection (Before Connecting Pi 5)</div>
        <ul class="chk-ul">
          <li>☐ Pi 5 own USB-C cable is <strong>unplugged</strong>; slide switch is <strong>OFF</strong>.</li>
          <li>☐ #4755 <code>BATT (+)</code> wires direct to Pololu <code>VIN</code> (<code>LOAD</code> pad is empty).</li>
          <li>☐ Every Pololu through-hole holds strictly <strong>one wire</strong>.</li>
          <li>☐ Unloaded meter check across Pololu <code>VOUT</code> &amp; <code>GND</code> reads <strong>5.15 V</strong> (5.10–5.20 V) ON and <strong>0.00 V</strong> OFF.</li>
          <li>☐ U3V70A trimmer secured with a dab of nail polish or hot glue.</li>
          <li>☐ Optional bulk capacitors checked for polarity (striped lead → <code>GND</code>).</li>
          <li>☐ All WAGO levers snapped flat and every lead tug-tested.</li>
          <li>☐ 3.3 V devices (memory display, INMP441 mic, GPS) wired <em>only</em> to Pins 1 &amp; 17.</li>
          <li>☐ Sighted down both 40-pin rows — zero shifted sockets (Pin 2 clear of Pin 1).</li>
        </ul>
      </div>

      <div class="card" style="margin-top:8px;">
        <div class="card-h">2 · Bench Hardware Test (Step 07 &amp; Step 14)</div>
        <ul class="chk-ul">
          <li>☐ Pi 5 boots cleanly from the battery pack (charged ≥ 30 min if flat).</li>
          <li>☐ <code>test_sharp.py</code> draws crisp graphics on the 2.7&quot; memory display.</li>
          <li>☐ <code>test_buttons.py</code> registers all 8 switches (4 D-pad + 4 action) &amp; lights NeoPixel Jewel.</li>
          <li>☐ INMP441 mic records speech via <code>arecord</code> and plays back clearly through #3885 speaker.</li>
          <li>☐ GPS streams NMEA sentences on <code>/dev/ttyAMA0</code> near a window (if fitted).</li>
          <li>☐ <code>rpicam-hello --list-cameras</code> lists <code>imx708</code> on <code>CAM/DISP 0</code>.</li>
          <li>☐ Waveshare 3.5&quot; touchscreen shows desktop &amp; responds to touch on <code>CAM/DISP 1</code>.</li>
        </ul>
      </div>
    </div>

    <div class="col">
      <div class="card">
        <div class="card-h">3 · Power &amp; Brownout Verification (docs/POWER.md)</div>
        <ul class="chk-ul">
          <li>☐ <code>rpi-eeprom-config | grep PSU_MAX_CURRENT</code> shows <code>5000</code>.</li>
          <li>☐ <code>/boot/firmware/config.txt</code> contains <code>usb_max_current_enable=1</code>, <code>dtoverlay=waveshare_35DSI,35E</code>, and <code>camera_auto_detect=1</code>.</li>
          <li>☐ <code>vcgencmd get_throttled</code> returns <strong><code>throttled=0x0</code></strong> during a full camera + AI scan.</li>
          <li>☐ <code>vcgencmd pmic_read_adc EXT5V_V</code> stays <strong>≥ 5.0 V</strong> under scan load.</li>
          <li>☐ Bottom-edge #4755 USB-C port accepts a USB-C plug cleanly and lights the charge LED.</li>
        </ul>
      </div>

      <div class="card" style="margin-top:8px;">
        <div class="card-h">4 · Enclosure Packing &amp; Closure Sign-Off (Steps 08–10)</div>
        <ul class="chk-ul">
          <li>☐ Battery sits on 9 floor pads over the 7.05 mm wire vault; all 3 WAGOs stand entries-up in the South bay rails (none on top of battery).</li>
          <li>☐ Pi 5 floor, rear, and left vent slots are unobstructed and wires clear the fan.</li>
          <li>☐ <code>05d</code> rear window &amp; <code>06_camera_ring</code> seated inside lid before mounting Camera 3 (4× M2×3).</li>
          <li>☐ Sharp 2.7&quot; uses 4× M2.5×4 only; main display uses 4× M2.5×5 outside → in.</li>
          <li>☐ Right hinge knuckle (0° or 90°) dry-fitted flat, seam protected with petroleum jelly, both grooved sockets potted in two-part epoxy &amp; cured; 4.5 mm tenons seated in tub mortises (2× M2.5×6).</li>
          <li>☐ Ribbons taped with 2× cloth-tape strips; lid swings 0°–172° 5× with zero tug; <code>07c</code> cap installed at 172° stop (2× M2×5).</li>
          <li>☐ Four power sockets (Pins 2, 4, 6, 9) seated fully (optional dab of hot glue); 8× M2.5×6 corner closure screws seated gently (round-shaft driver ≥40 mm for the 37.9 mm tub floor bores).</li>
        </ul>
      </div>
    </div>
  </div>

  <div class="card" style="margin-top:8px;">
    <div class="card-h">Software Quick-Start Commands (Run on Raspberry Pi OS via USB-C Before Connecting Battery Harness)</div>
    <pre class="cmd-box" style="margin:4px 0 2px 0;"><code>git clone https://github.com/google-gemma/gemmadex.git ~/gemmadex &amp;&amp; cd ~/gemmadex
bash software/scripts/configure_pi_boot.sh &amp;&amp; sudo reboot
bash software/scripts/setup_pi.sh
~/.venvs/gemmadex/bin/python3 software/scripts/download_models.py
~/.venvs/gemmadex/bin/pip install -r software/requirements-export.txt
~/.venvs/gemmadex/bin/python3 software/scripts/export_bioclip_onnx.py --int8
~/.venvs/gemmadex/bin/python3 software/gemmadex_doctor.py</code></pre>
  </div>

  <div class="colophon">
    <div class="colo-left">
      <strong>GemmaDex · Illustrated Assembly Manual</strong><br/>
      Created at Google Creative Lab · {creators_line}<br/>
      <span>Manual text, illustrations, and diagrams are licensed under <strong>CC BY 4.0</strong> (<code>docs/LICENSE</code>). Software and hardware CAD/STL files are licensed under <strong>Apache License 2.0</strong> (<code>LICENSE</code>).</span>
    </div>
    <div class="colo-right">
      <div><strong>Reproducible Build</strong></div>
      <div>Generated by <code>docs/tools/build_manual_pdf.py</code></div>
      <div>Educational project — never forage or treat medically based on AI output.</div>
    </div>
  </div>
"""
    return page_chrome(24, "APPENDIX B · CHECKLIST", "First-Boot & Bench-Test Checklist", body)


# ---------------------------------------------------------------------------
# Stylesheet
# ---------------------------------------------------------------------------
CSS = """
@page {
  size: letter portrait;
  margin: 0;
}
* {
  box-sizing: border-box;
  -webkit-print-color-adjust: exact !important;
  print-color-adjust: exact !important;
}
html, body {
  margin: 0;
  padding: 0;
  background: #FFFFFF;
  color: #232120;
  font-family: -apple-system, BlinkMacSystemFont, "Helvetica Neue", "Roboto", "Liberation Sans", sans-serif;
  font-size: 9pt;
  line-height: 1.35;
}
code {
  font-family: "SF Mono", "Menlo", "Consolas", "Liberation Mono", monospace;
  font-size: 0.9em;
  background: #EFE9DF;
  color: #3E2B22;
  padding: 0.5px 3.5px;
  border-radius: 3px;
}
a { color: inherit; text-decoration: none; }

/* ---- Page container ---- */
.page {
  width: 8.5in;
  height: 11in;
  padding: 0.38in 0.44in 0.38in 0.44in;
  background: #FDFBF7;
  position: relative;
  overflow: hidden;
  page-break-after: always;
  display: flex;
  flex-direction: column;
}
.page:last-child { page-break-after: auto; }

/* ---- Running header & footer ---- */
.run-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 10px;
  border-bottom: 1.5px solid #DDD3C3;
  padding-bottom: 5px;
  margin-bottom: 10px;
  flex-shrink: 0;
}
.run-left { display: flex; align-items: center; gap: 6px; font-size: 7.8pt; color: #5C554E; min-width: 0; flex: 1; }
.brand-dot { width: 8px; height: 8px; border-radius: 50%; background: #BA5B3C; display: inline-block; flex-shrink: 0; }
.brand-name { font-weight: 800; letter-spacing: 0.08em; color: #232120; white-space: nowrap; flex-shrink: 0; }
.run-sep { color: #B9AE9D; flex-shrink: 0; }
.run-title { font-weight: 500; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.run-badge {
  background: #EFE8DC;
  color: #533528;
  border: 1px solid #DDD3C3;
  border-radius: 99px;
  padding: 2px 8px;
  font-size: 6.8pt;
  font-weight: 700;
  letter-spacing: 0.07em;
  white-space: nowrap;
  flex-shrink: 0;
}
.page-body { flex: 1; display: flex; flex-direction: column; min-height: 0; }
.run-foot {
  display: flex;
  justify-content: space-between;
  align-items: center;
  border-top: 1px solid #E5DDD0;
  padding-top: 5px;
  margin-top: 8px;
  font-size: 7.2pt;
  color: #7A7167;
  flex-shrink: 0;
}
.page-num { font-weight: 700; color: #533528; letter-spacing: 0.05em; }

/* ---- Cover page ---- */
.cover-page {
  padding: 0;
  background: #F6F1E8;
  flex-direction: row;
}
.cover-spine {
  width: 0.34in;
  background: linear-gradient(180deg, #BA5B3C 0%, #BA5B3C 74%, #533528 74%, #533528 100%);
  flex-shrink: 0;
}
.cover-inner {
  flex: 1;
  padding: 0.48in 0.52in 0.42in 0.48in;
  display: flex;
  flex-direction: column;
  justify-content: space-between;
}
.cover-kicker {
  font-size: 7.8pt;
  font-weight: 800;
  letter-spacing: 0.14em;
  color: #BA5B3C;
  margin-bottom: 6px;
}
.cover-title {
  margin: 0;
  font-size: 36pt;
  font-weight: 800;
  letter-spacing: -0.025em;
  color: #232120;
  line-height: 1.02;
}
.cover-subtitle {
  font-size: 16.5pt;
  font-weight: 500;
  color: #533528;
  margin-top: 4px;
}
.cover-lead {
  margin: 10px 0 0 0;
  font-size: 9.4pt;
  color: #4A433C;
  max-width: 6.8in;
  line-height: 1.42;
}
.cover-hero-wrap {
  margin: 14px 0 10px 0;
  background: #2C2926;
  border-radius: 12px;
  overflow: hidden;
  border: 1.5px solid #D9CFC0;
  height: 4.05in;
  display: flex;
  align-items: center;
  justify-content: center;
}
.cover-hero {
  width: 100%;
  height: 100%;
  object-fit: cover;
  object-position: center 46%;
}
.cover-strip {
  display: grid;
  grid-template-columns: repeat(3, 1fr);
  gap: 10px;
  margin-bottom: 12px;
}
.cover-strip figure {
  margin: 0;
  background: #FFFFFF;
  border: 1px solid #DDD3C3;
  border-radius: 8px;
  overflow: hidden;
}
.cover-strip img {
  width: 100%;
  height: 1.12in;
  object-fit: cover;
  display: block;
}
.cover-strip figcaption {
  font-size: 7pt;
  font-weight: 700;
  color: #533528;
  text-align: center;
  padding: 4px 4px;
  background: #FAF7F2;
  border-top: 1px solid #ECE5D8;
}
.cover-specs {
  display: grid;
  grid-template-columns: repeat(4, 1fr);
  gap: 8px;
  margin-bottom: 12px;
}
.spec-box {
  background: #FFFFFF;
  border: 1px solid #DDD3C3;
  border-top: 3px solid #BA5B3C;
  border-radius: 7px;
  padding: 7px 9px;
}
.spec-k { font-size: 6.6pt; font-weight: 800; text-transform: uppercase; letter-spacing: 0.08em; color: #8A7E71; }
.spec-v { font-size: 8.8pt; font-weight: 700; color: #232120; margin-top: 2px; }
.spec-s { font-size: 7pt; color: #5C554E; margin-top: 2px; }
.cover-footer {
  border-top: 1.5px solid #D8CEBF;
  padding-top: 8px;
  font-size: 7.8pt;
  color: #4D463F;
}
.cover-credits { margin-bottom: 4px; }
.cover-license {
  display: flex;
  justify-content: space-between;
  font-size: 7.4pt;
  color: #6B6258;
}

/* ---- Section headings & shared cards ---- */
.sec-head { margin-bottom: 9px; }
.sec-head.compact-head { margin-bottom: 6px; }
.sec-head h1 {
  margin: 0;
  font-size: 16pt;
  font-weight: 800;
  letter-spacing: -0.015em;
  color: #232120;
}
.sec-sub {
  margin: 3px 0 0 0;
  font-size: 8.4pt;
  color: #5C554E;
  line-height: 1.35;
}
.card {
  background: #FFFFFF;
  border: 1px solid #DDD3C3;
  border-radius: 8px;
  padding: 8px 10px;
}
.card-h {
  font-size: 8.6pt;
  font-weight: 800;
  text-transform: uppercase;
  letter-spacing: 0.05em;
  color: #533528;
  border-bottom: 1px solid #ECE5D8;
  padding-bottom: 4px;
  margin-bottom: 6px;
}
.two-col { display: grid; grid-template-columns: 1fr 1fr; gap: 10px; }
.toc-layout { grid-template-columns: 1.08fr 0.92fr; flex: 1; }
.col { display: flex; flex-direction: column; min-width: 0; }

/* ---- Phase banner & TOC ---- */
.phase-banner {
  display: grid;
  grid-template-columns: repeat(3, 1fr);
  gap: 8px;
  margin-bottom: 9px;
}
.phase-card {
  background: #F6F1E8;
  border: 1px solid #DDD3C3;
  border-left: 3.5px solid #BA5B3C;
  border-radius: 7px;
  padding: 6px 8px;
}
.phase-pill { font-size: 6.4pt; font-weight: 800; letter-spacing: 0.06em; color: #BA5B3C; }
.phase-h { font-size: 9pt; font-weight: 800; color: #232120; margin: 1px 0 3px 0; }
.phase-card p { margin: 0; font-size: 7.4pt; color: #4F4840; line-height: 1.32; }

.toc-group-h {
  font-size: 6.9pt;
  font-weight: 800;
  text-transform: uppercase;
  letter-spacing: 0.06em;
  color: #BA5B3C;
  margin: 6px 0 2px 0;
}
.toc-group-h:first-of-type { margin-top: 2px; }
.toc-row {
  display: flex;
  align-items: center;
  gap: 5px;
  padding: 2.2px 0;
  border-bottom: 1px dotted #E6DFD3;
  font-size: 7.6pt;
}
.toc-step {
  background: #BA5B3C;
  color: #FFFFFF;
  font-weight: 800;
  font-size: 6.5pt;
  width: 17px;
  height: 14px;
  border-radius: 3px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;
}
.toc-dot {
  width: 6px; height: 6px; border-radius: 50%; background: #533528; margin: 0 5.5px; flex-shrink: 0;
}
.toc-name { flex: 1; color: #232120; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.toc-meta { font-size: 6.7pt; color: #8A7E71; flex-shrink: 0; }
.toc-pg { font-weight: 800; color: #533528; width: 18px; text-align: right; flex-shrink: 0; }

.clean-ol { margin: 0; padding-left: 16px; font-size: 7.9pt; line-height: 1.38; }
.clean-ol li { margin-bottom: 5.5px; }
.callout {
  border-radius: 7px;
  padding: 7px 9px;
  margin-top: 8px;
  font-size: 7.6pt;
  line-height: 1.36;
}
.callout p { margin: 2px 0 0 0; }
.callout-t { font-weight: 800; font-size: 7.8pt; letter-spacing: 0.02em; }
.callout-info { background: #F4F1EC; border: 1px solid #D5CCC0; border-left: 3.5px solid #533528; }
.callout-warm { background: #FDF6EE; border: 1px solid #EBD3B8; border-left: 3.5px solid #BA5B3C; }
.callout-danger { background: #FEF2F2; border: 1px solid #FECACA; border-left: 3.5px solid #B91C1C; color: #450A0A; }
.callout-danger .callout-t { color: #991B1B; }

/* ---- Safety & Power page ---- */
.danger-banner {
  background: #FFF7F5;
  border: 1.5px solid #D97757;
  border-radius: 9px;
  padding: 9px 11px;
}
.danger-title {
  font-size: 8.6pt;
  font-weight: 800;
  letter-spacing: 0.06em;
  color: #991B1B;
  margin-bottom: 6px;
}
.danger-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 8px; }
.danger-item {
  background: #FFFFFF;
  border: 1px solid #F1D3C8;
  border-left: 3px solid #B91C1C;
  border-radius: 6px;
  padding: 6px 8px;
  font-size: 7.6pt;
  line-height: 1.34;
}
.danger-item p { margin: 2px 0 0 0; }
.di-head { font-weight: 800; color: #991B1B; font-size: 8pt; }

.tight-ul { margin: 0; padding-left: 14px; font-size: 7.6pt; line-height: 1.36; }
.tight-ul li { margin-bottom: 4.5px; }
.mini-tbl { width: 100%; border-collapse: collapse; font-size: 7.4pt; }
.mini-tbl th {
  background: #F4EFE6;
  color: #533528;
  text-align: left;
  padding: 3.5px 5px;
  border-bottom: 1px solid #DDD3C3;
  font-weight: 700;
}
.mini-tbl td { padding: 3.2px 5px; border-bottom: 1px solid #EFE9DF; vertical-align: top; }
.mini-check-bar {
  margin-top: 6px;
  background: #F0FDF4;
  border: 1px solid #BBF7D0;
  color: #166534;
  border-radius: 5px;
  padding: 4px 7px;
  font-size: 7.4pt;
  text-align: center;
}

/* ---- Tools, Fasteners & Printing ---- */
.tool-grid {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 4px 14px;
  font-size: 7.8pt;
}
.data-tbl { width: 100%; border-collapse: collapse; font-size: 7.5pt; line-height: 1.32; }
.data-tbl th {
  background: #F3EDE2;
  color: #533528;
  text-align: left;
  padding: 4.5px 6px;
  border-bottom: 1.5px solid #D5C9B6;
  font-weight: 800;
}
.data-tbl td { padding: 4.5px 6px; border-bottom: 1px solid #EDE6DA; vertical-align: top; }
.data-tbl tr.sub-row td { background: #FAF7F1; }
.num { text-align: center; }
.muted { color: #7A7167; font-size: 6.9pt; }
.warn-txt { color: #B91C1C; font-weight: 700; }
.strip-row {
  display: flex;
  justify-content: space-between;
  background: #F6F1E8;
  border-radius: 5px;
  padding: 4.5px 8px;
  margin-top: 6px;
  font-size: 7.3pt;
  color: #3E2B22;
}
.micro-note { font-size: 7.2pt; color: #5C554E; margin-top: 5px; line-height: 1.34; }

/* ---- BOM table ---- */
.bom-tbl { width: 100%; border-collapse: collapse; font-size: 6.55pt; line-height: 1.15; }
.bom-tbl th {
  background: #533528;
  color: #FDFBF7;
  text-align: left;
  padding: 3px 4px;
  font-weight: 700;
  font-size: 6.5pt;
}
.bom-tbl td { padding: 1.75px 4px; border-bottom: 1px solid #EAE3D7; vertical-align: top; }
.bom-tbl tr:nth-child(even) td { background: #FAF7F2; }
.bom-ref { font-weight: 800; color: #BA5B3C; font-family: "SF Mono", "Menlo", monospace; }
.bom-cat { font-weight: 700; color: #533528; }
.bom-part { color: #232120; font-weight: 500; }
.bom-note { color: #5C554E; }
.badge-req {
  display: inline-block; background: #EFE8DC; color: #533528;
  border-radius: 3px; padding: 0.5px 4px; font-weight: 700; font-size: 6.0pt;
}
.badge-opt {
  display: inline-block; background: #E0F2FE; color: #0369A1;
  border-radius: 3px; padding: 0.5px 4px; font-weight: 700; font-size: 6.0pt;
}
.fil-strip-wrap {
  margin-top: 5px;
  background: #FFFFFF;
  border: 1px solid #DDD3C3;
  border-radius: 7px;
  padding: 5px 7px;
}
.fil-strip-h {
  font-size: 6.8pt;
  font-weight: 800;
  text-transform: uppercase;
  letter-spacing: 0.04em;
  color: #533528;
  margin-bottom: 4px;
}
.fil-grid { display: grid; grid-template-columns: repeat(4, 1fr); gap: 6px; }
.fil-card {
  display: flex;
  align-items: flex-start;
  gap: 5px;
  background: #FAF7F2;
  border: 1px solid #E5DDD0;
  border-radius: 5px;
  padding: 3.5px 5.5px;
  font-size: 6.45pt;
  line-height: 1.22;
}
.fil-sw {
  width: 12px;
  height: 12px;
  border-radius: 3px;
  border: 1px solid rgba(0, 0, 0, 0.2);
  flex-shrink: 0;
  margin-top: 1px;
}
.fil-note { color: #6B6258; margin-top: 1px; }

/* ---- Step pages (01..14) ---- */
.step-header {
  display: flex;
  align-items: center;
  gap: 10px;
  margin-bottom: 7px;
}
.step-num-badge {
  width: 38px;
  height: 36px;
  border-radius: 8px;
  background: #BA5B3C;
  color: #FFFFFF;
  font-size: 16pt;
  font-weight: 800;
  display: flex;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;
  letter-spacing: -0.02em;
}
.step-head-text { flex: 1; min-width: 0; }
.step-title {
  margin: 0;
  font-size: 12.6pt;
  font-weight: 800;
  color: #232120;
  line-height: 1.15;
}
.step-meta { display: flex; gap: 8px; margin-top: 3px; flex-wrap: wrap; }
.meta-pill {
  font-size: 7.2pt;
  font-weight: 600;
  color: #5C554E;
  background: #F2ECE1;
  border: 1px solid #E0D6C6;
  border-radius: 99px;
  padding: 1px 7px;
}
.plate-frame {
  width: 100%;
  background: #F6F2EA;
  border: 1px solid #D8CEBF;
  border-radius: 8px;
  overflow: hidden;
  flex-shrink: 0;
}
.step-plate {
  width: 100%;
  height: auto;
  display: block;
}
.dense-step .plate-frame {
  max-height: 4.35in;
  display: flex;
  align-items: center;
  justify-content: center;
}
.dense-step .step-plate {
  width: auto;
  max-width: 100%;
  max-height: 4.33in;
  object-fit: contain;
}
.step-summary {
  margin: 6px 0 7px 0;
  font-size: 8.1pt;
  font-weight: 600;
  color: #3E2B22;
  background: #F5EFE4;
  border-left: 3px solid #BA5B3C;
  padding: 4px 8px;
  border-radius: 0 5px 5px 0;
  line-height: 1.3;
}
.step-cols {
  display: grid;
  grid-template-columns: 0.39fr 0.61fr;
  gap: 9px;
  flex: 1;
  min-height: 0;
}
.step-left, .step-right {
  display: flex;
  flex-direction: column;
  gap: 6px;
  min-width: 0;
}
.need-box, .do-box {
  background: #FFFFFF;
  border: 1px solid #DDD3C3;
  border-radius: 7px;
  padding: 6.5px 8.5px;
}
.box-h {
  font-size: 7.2pt;
  font-weight: 800;
  text-transform: uppercase;
  letter-spacing: 0.06em;
  color: #533528;
  border-bottom: 1px solid #ECE5D8;
  padding-bottom: 3px;
  margin-bottom: 5px;
}
.need-ul { list-style: none; margin: 0; padding: 0; font-size: 7.4pt; line-height: 1.3; }
.need-ul li { display: flex; gap: 4.5px; margin-bottom: 3.5px; }
.need-ul li span:last-child { min-width: 0; overflow-wrap: anywhere; }
.need-ul li:last-child { margin-bottom: 0; }
.chk { color: #BA5B3C; font-weight: 700; flex-shrink: 0; }

.act-ol { list-style: none; margin: 0; padding: 0; font-size: 7.65pt; line-height: 1.34; }
.act-ol li { display: flex; gap: 6px; margin-bottom: 4.5px; align-items: flex-start; }
.act-ol li:last-child { margin-bottom: 0; }
.act-n {
  width: 15px;
  height: 15px;
  border-radius: 50%;
  background: #BA5B3C;
  color: #FFFFFF;
  font-size: 6.8pt;
  font-weight: 800;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;
  margin-top: 1px;
}
.act-t { flex: 1; }

.step-warn {
  background: #FFFBEB;
  border: 1px solid #F6D58E;
  border-left: 3.5px solid #C2410C;
  border-radius: 6px;
  padding: 5.5px 7.5px;
  font-size: 7.2pt;
  line-height: 1.3;
  color: #451A03;
}
.sw-label { font-size: 6.5pt; font-weight: 800; letter-spacing: 0.07em; color: #B45309; margin-bottom: 1.5px; }

.step-check {
  background: #F0FDF4;
  border: 1px solid #BBF7D0;
  border-left: 3.5px solid #15803D;
  border-radius: 6px;
  padding: 5.5px 7.5px;
  font-size: 7.2pt;
  line-height: 1.3;
  color: #14532D;
}
.sc-label { font-size: 6.5pt; font-weight: 800; letter-spacing: 0.06em; color: #166534; margin-bottom: 1.5px; }

.diag-xref {
  display: block;
  background: #F4EFE6;
  border: 1px solid #D8CEBF;
  border-radius: 5px;
  padding: 4px 7px;
  font-size: 7pt;
  color: #533528;
}

.cmd-box {
  margin: 5px 0 0 0;
  background: #232120;
  color: #F6F1E8;
  border-radius: 5px;
  padding: 5px 7px;
  font-size: 6.4pt;
  line-height: 1.32;
  white-space: pre-wrap;
  word-break: normal;
  overflow-wrap: break-word;
}
.cmd-box code { background: transparent; color: #F6F1E8; padding: 0; font-size: 6.4pt; }

.qref {
  background: #FAF6EE;
  border: 1px solid #DDD3C3;
  border-radius: 6px;
  padding: 5px 7.5px;
  font-size: 7pt;
  line-height: 1.28;
}
.qref-title {
  font-size: 6.6pt;
  font-weight: 800;
  text-transform: uppercase;
  letter-spacing: 0.05em;
  color: #533528;
  margin-bottom: 3px;
}
.qref-grid { display: grid; gap: 2.5px 6px; }
.qref-4 { grid-template-columns: repeat(4, 1fr); }
.qref-3 { grid-template-columns: repeat(3, 1fr); }
.qref-2 { grid-template-columns: 1fr; }
.qref-line { margin-bottom: 2px; }
.qref-line:last-child { margin-bottom: 0; }

/* Tighter typography on dense steps (03, 06, 07, 08, 09, 10) */
.dense-step .step-summary { font-size: 7.5pt; margin: 4.5px 0 5px 0; padding: 3.5px 7px; }
.dense-step .need-ul { font-size: 6.95pt; line-height: 1.25; }
.dense-step .need-ul li { margin-bottom: 2.5px; }
.dense-step .act-ol { font-size: 7.1pt; line-height: 1.27; }
.dense-step .act-ol li { margin-bottom: 3px; }
.dense-step .step-warn, .dense-step .step-check { font-size: 6.8pt; line-height: 1.24; padding: 4.5px 6.5px; }
.dense-step .need-box, .dense-step .do-box { padding: 5.5px 7.5px; }
.dense-step .qref { font-size: 6.7pt; padding: 4px 6.5px; }

/* Inline pills from guide_steps.py */
.w-pill {
  display: inline-block;
  padding: 0.5px 4.5px;
  border-radius: 3px;
  font-weight: 700;
  font-size: 0.88em;
  line-height: 1.25;
}
.p-pill {
  display: inline-block;
  background: #232120;
  color: #FDFBF7;
  padding: 0.5px 4.5px;
  border-radius: 3px;
  font-family: "SF Mono", "Menlo", monospace;
  font-weight: 700;
  font-size: 0.86em;
  line-height: 1.25;
}
.s-pill {
  display: inline-block;
  background: #EFE8DC;
  color: #3E2B22;
  border: 1px solid #D5C8B5;
  padding: 0.5px 4.5px;
  border-radius: 3px;
  font-weight: 700;
  font-size: 0.88em;
}
.s-pill.warn {
  background: #FEF2F2;
  color: #991B1B;
  border-color: #FCA5A5;
}

/* ---- Companion diagram pages ---- */
.diag-stack {
  display: flex;
  flex-direction: column;
  gap: 10px;
  flex: 1;
  min-height: 0;
}
.diag-card {
  margin: 0;
  flex: 1;
  min-height: 0;
  background: #FFFFFF;
  border: 1px solid #DDD3C3;
  border-radius: 8px;
  padding: 6px;
  display: flex;
  flex-direction: column;
}
.diag-cap {
  font-size: 7.6pt;
  font-weight: 800;
  color: #533528;
  margin-bottom: 4px;
  flex-shrink: 0;
}
.diag-img-wrap {
  flex: 1;
  min-height: 0;
  display: flex;
  align-items: center;
  justify-content: center;
  overflow: hidden;
}
.diag-img-wrap img {
  max-width: 100%;
  max-height: 100%;
  object-fit: contain;
  display: block;
}

/* ---- Appendix A: Physical 40-pin GPIO table ---- */
.gpio-tbl { width: 100%; border-collapse: collapse; font-size: 6.95pt; line-height: 1.2; }
.gpio-tbl th {
  background: #F2ECE1;
  color: #533528;
  padding: 3.5px 4px;
  border-bottom: 1.5px solid #D5C9B6;
  font-weight: 800;
  font-size: 6.8pt;
}
.gpio-tbl td { padding: 2.4px 3.5px; border-bottom: 1px solid #EFE9DF; vertical-align: middle; }
.gpio-tbl tr:nth-child(even) td { background: #FAF7F2; }
.g-mid { background: #E9E2D6 !important; width: 4px; padding: 0 !important; }
.g-len { font-family: "SF Mono", "Menlo", monospace; font-size: 6.4pt; color: #6B6258; text-align: center; white-space: nowrap; }
.g-use.r { text-align: right; }
.g-use.l { text-align: left; }
.g-fn { color: #7A7167; font-size: 6.4pt; }
.pin-free { color: #9A9186; }
.pin-free strong { font-weight: 500; }
.g-pin { white-space: nowrap; }
.g-pin.r { text-align: right; }
.g-pin.l { text-align: left; }
.pin-num {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 18px;
  height: 14px;
  border-radius: 3px;
  font-family: "SF Mono", "Menlo", monospace;
  font-size: 6.6pt;
  font-weight: 800;
  border: 1.5px solid #D6CFC3;
  vertical-align: middle;
}
.pin-num.p-used { background: #232120; color: #FFFFFF; }
.pin-num.p-free { background: #F4EFE6; color: #8A7E71; }
.wire-dot {
  display: inline-block;
  width: 7px;
  height: 7px;
  border-radius: 50%;
  margin: 0 4px;
  vertical-align: middle;
  border: 0.5px solid rgba(0, 0, 0, 0.25);
}

/* ---- Appendix B: Checklist & Colophon ---- */
.chk-ul { list-style: none; margin: 0; padding: 0; font-size: 7.5pt; line-height: 1.36; }
.chk-ul li { margin-bottom: 3.8px; }
.chk-ul li:last-child { margin-bottom: 0; }
.colophon {
  margin-top: auto;
  padding-top: 8px;
  border-top: 1.5px solid #D8CEBF;
  display: flex;
  justify-content: space-between;
  gap: 14px;
  font-size: 7.2pt;
  color: #5C554E;
  line-height: 1.35;
}
.colo-left { flex: 1.3; }
.colo-right { flex: 0.9; text-align: right; }
"""


def build_html(work_dir: str) -> str:
    steps = G.build_steps()
    creators = read_creators()

    pages: list[str] = [
        build_cover(work_dir, creators),
        build_toc_and_before(steps),
        build_safety_and_power(),
        build_tools_fasteners_printing(),
        build_bom_page(),
    ]

    for idx, st in enumerate(steps):
        pages.append(build_step_page(st, 6 + idx))

    pages.append(
        build_diagram_page(
            20,
            "Power Harness & Rail Distribution Diagrams",
            "Companion diagrams for Step 06 & Step 07. Wire #4755 BATT+ direct to Pololu VIN; keep 3.3 V off WAGOs.",
            os.path.join(S.SCHEMATICS_DIR, "power_harness.png"),
            "A · Power Harness — Battery, #4755 Charger, Pololu U3V70A (5.15 V), WAGOs & Tub Layout",
            os.path.join(S.SCHEMATICS_DIR, "power_ground_distribution.png"),
            "B · Power & Ground Distribution — Every 5 V, 3.3 V, and Ground Return on the Pi 5 Header",
        )
    )
    pages.append(
        build_diagram_page(
            21,
            "Switch Cradles & Lid Ribbon Layout Diagrams",
            "Companion diagrams for Step 03 & Step 09. Solder switches on the mat first; let lid ribbons lie loose without folds.",
            os.path.join(S.DIAGRAM_DIR, "switch_cradles.png"),
            "A · Switch Cradles — 05j D-Pad (LEFT turned 90°) & 05i Action Buttons (Pocket Side Up)",
            os.path.join(S.DIAGRAM_DIR, "lid_ribbon_layout.png"),
            "B · Upper Lid Ribbon Layout — Camera Ring First, Loose Ribbons, Zero Folding",
        )
    )
    pages.append(
        build_diagram_page(
            22,
            "Hinge Ribbon Routing & Pi 5 Ports Diagrams",
            "Companion diagrams for Step 10 & Step 14. Display → CAM/DISP 1 (left lane); Camera → CAM/DISP 0 (right lane).",
            os.path.join(S.DIAGRAM_DIR, "hinge_ribbon_routing.png"),
            "A · Click Hinge & Ribbon Lay-In — DSI Left Lane, CSI Right Lane, 12-Pin FFC Under CSI, 07c Cap",
            os.path.join(S.DIAGRAM_DIR, "pi5_ribbons.png"),
            "B · Raspberry Pi 5 Ports & Ribbons — CAM/DISP Slot Assignment, ZIF Contacts & Nano-USB Bay",
        )
    )
    pages.append(build_gpio_appendix())
    pages.append(build_checklist_appendix(creators))

    return (
        "<!doctype html>\n"
        "<html lang='en'>\n"
        "<head>\n"
        "<meta charset='utf-8'>\n"
        "<title>GemmaDex — Illustrated Assembly Manual</title>\n"
        f"<style>{CSS}</style>\n"
        "</head>\n"
        "<body>\n"
        + "\n".join(pages)
        + "\n</body>\n</html>\n"
    )


def render_pdf(html_path: str, pdf_path: str, work_dir: str) -> None:
    chrome = find_chrome()
    if not chrome:
        raise RuntimeError(
            "Headless Chrome/Chromium not found. Install Chrome or Chromium, "
            "or set CHROME_BIN=/path/to/chrome."
        )
    os.makedirs(os.path.dirname(os.path.abspath(pdf_path)), exist_ok=True)
    profile_dir = os.path.join(work_dir, "chrome_profile")
    log_path = os.path.join(work_dir, "chrome.log")
    cmd = [
        chrome,
        "--headless=new",
        "--disable-gpu",
        "--no-first-run",
        "--disable-crash-reporter",
        "--disable-breakpad",
        "--no-pdf-header-footer",
        "--allow-file-access-from-files",
        f"--user-data-dir={profile_dir}",
        f"--print-to-pdf={os.path.abspath(pdf_path)}",
        Path(html_path).resolve().as_uri(),
    ]
    # Redirect to a file rather than a pipe so Chrome helper subprocesses cannot hold the pipe open.
    with open(log_path, "w", encoding="utf-8") as log_fh:
        res = subprocess.run(cmd, stdout=log_fh, stderr=subprocess.STDOUT, timeout=120)
    if res.returncode != 0 or not os.path.exists(pdf_path):
        log_txt = open(log_path, encoding="utf-8", errors="replace").read() if os.path.exists(log_path) else ""
        raise RuntimeError(f"Chrome PDF export failed (rc={res.returncode}):\n{log_txt}")


def main() -> int:
    ap = argparse.ArgumentParser(description="Build the printable GemmaDex assembly manual PDF.")
    ap.add_argument("--out", default=DEFAULT_OUT, help="Output PDF path")
    ap.add_argument("--html-only", default="", help="Write HTML to this path and skip PDF rendering")
    args = ap.parse_args()

    with tempfile.TemporaryDirectory(prefix="gemmadex_manual_") as tmpdir:
        html_doc = build_html(tmpdir)
        if args.html_only:
            with open(args.html_only, "w", encoding="utf-8") as fh:
                fh.write(html_doc)
            print(f"wrote HTML: {args.html_only}")
            return 0

        html_path = os.path.join(tmpdir, "manual.html")
        with open(html_path, "w", encoding="utf-8") as fh:
            fh.write(html_doc)
        render_pdf(html_path, args.out, tmpdir)

    size_mb = os.path.getsize(args.out) / (1024 * 1024)
    print(f"wrote {S.rel(args.out)} ({size_mb:.2f} MB, {TOTAL_PAGES} pages)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
