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
"""
GemmaDex assembly steps (soldering-first order), the structured source of the assembly manual:
  Phase 1  Soldering & bench wiring       Steps 01-07
  Phase 2  Shell, lid & hinge             Steps 08-10
  Phase 3  Print plates & bench reference Steps 11-14

`build_steps()` returns one dict per step (num, phase, title, time, tools, summary, step_parts, grab, img,
actions, cmd, watchout, pass_check, card ...). Inline HTML (<code>, <strong>, color pills) is kept so the same
data can drive an HTML guide; `build_assembly_md.py` converts it to Markdown for docs/assembly/README.md.
Parts, pins, plates and cable lengths come from `site_config.py`, `project_data.json` and `cable_data.py`.
"""
import os
import sys

TOOLS_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, TOOLS_DIR)
import cable_data  # noqa: E402
import site_config as S  # noqa: E402

CAB = cable_data.load()
RIB = {r["id"]: r for r in CAB["ribbons"]}
WIR = {w["id"]: w for w in CAB["wires"]}
RT = CAB["routing"]
CONN_WORDS = (
    "on the screen's <strong>right</strong> edge seen from the back (thin border at the top), the lid's East / mic side"
    if RT["screen_conn_side"] == "right"
    else "on the screen's <strong>left</strong> side"
)
# The display sits on DSI1, which is the overlay's default, so the line has no port suffix.
DSI_LINE = "dtoverlay=waveshare_35DSI,35E" if RT["dsi_overlay"] == "dsi1" else f"dtoverlay=waveshare_35DSI,35E,{RT['dsi_overlay']}"
CASE_CFG = DSI_LINE + "\ncamera_auto_detect=1"
# Position hint for the two Pi 5 ribbon slots. The name printed on the board is what counts.
PORT_HINT = {"CAM/DISP 0": "the one nearer the Ethernet jack", "CAM/DISP 1": "the one nearer the micro-HDMI ports"}


def port_words(port):
    return f"the slot labelled <strong><code>{port}</code></strong> ({PORT_HINT.get(port, 'read the label on the board')})"


def config_card():
    return (
        "<div class='why-box'><strong>Ribbon slots and the display line.</strong> "
        f"The main display ribbon goes to {port_words(RT['dsi_port'])}. The camera ribbon goes to {port_words(RT['csi_port'])}. "
        "Go by the names printed on the Pi board. Use the same two slots on the bench and in the closed case, so the config never changes. "
        f"In <code>/boot/firmware/config.txt</code> the display line is <code>{DSI_LINE}</code> and <code>camera_auto_detect=1</code> stays on.</div>"
        "<div class='why-box'><strong>The setup script writes this line.</strong> <code>software/scripts/configure_pi_boot.sh</code> adds "
        f"<code>{DSI_LINE}</code> to a fresh <code>config.txt</code>. If the file already has a display line, the script keeps it; "
        "run <code>DSI_PORT=1 bash software/scripts/configure_pi_boot.sh</code> to rewrite it for <code>CAM/DISP 1</code>, then reboot.</div>"
        "<div class='why-box'><strong>Screen stays black?</strong> Switch off and re-seat the ribbon at both ends. Still black? The display line must "
        "match the slot: <code>CAM/DISP 1</code> = no ending, <code>CAM/DISP 0</code> = <code>,dsi0</code> ending. Move the display ribbon, or "
        "re-run the setup script with <code>DSI_PORT=0</code> or <code>DSI_PORT=1</code> to match, then reboot.</div>"
        "<div class='why-box'><strong>Where this comes from:</strong> the slot names and the contact direction are taken from Raspberry Pi's "
        "documentation; they have not been read off a real board for this manual. Go by the label printed next to each slot. "
        "This ribbon layout is checked in CAD. It has not been test-fitted in a printed case yet.</div>"
    )


def loose_ribbons_card():
    return (
        "<div class='why-box'><strong>No ribbon folding.</strong> The lid has no ribbon guides. Plug each ribbon in and let it lie "
        "where it lands. The spare length stays loose in the lid. A strip of tape or a dab of hot glue is fine. "
        "Keep the ribbons off the Pi fan and out of the hinge pinch line.</div>"
    )


def soft_plastic_card():
    return (
        "<div class='why-box'><strong>Printed PLA is soft.</strong> Every screw that goes into a printed boss cuts its own thread in plastic. "
        "Stop turning as soon as the screw seats. Never force a part that binds: trim the plastic instead.</div>"
    )


def stl(code):
    """Repo-relative path of a shipped STL (e.g. hardware/stl/07b_hinge_lid_barrel.stl)."""
    p = S.stl_path(code)
    return S.rel(p) if p else f"hardware/stl/{code}.stl"


def diagram(name):
    """Path of a wiring diagram relative to docs/assembly/ (diagrams/<name>.png)."""
    return f"diagrams/{name}.png"


def inch(mm):
    return f"{mm / 25.4:.1f}"


def mm_in(mm):
    return f"{mm} mm ({inch(mm)}\")"


def wp(label, col="#3B82F6"):
    dark = col in (
        "#111827", "#1E293B", "#374151", "#2563EB", "#7C3AED", "#8B5CF6",
        "#DC2626", "#EF4444", "#0E7A4B", "#10B981", "#0EA5E9", "#EC4899",
        "#475569", "#3D2B24", "#C65D3B",
    )
    fg = "#ffffff" if dark else "#1E2022"
    return f"<span class='w-pill' style='background:{col};color:{fg};'>{label}</span>"


def pp(label):
    return f"<span class='p-pill'>{label}</span>"


def sp(label, warn=False):
    cls = "s-pill warn" if warn else "s-pill"
    return f"<span class='{cls}'>{label}</span>"


# ---------------------------------------------------------------------------
# PHASES (Calm, Zero-Emoji Hardware Sequence)
# ---------------------------------------------------------------------------
PHASES = [
    {
        "id": "p1",
        "n": 1,
        "label": "Soldering & Bench Wiring",
        "when": "01–07 · ~70 min",
        "status": "now",
        "icon": "",
        "color": "#C65D3B",
        "bg": "#FAF7F2",
        "blurb": "Solder the Sharp display + 12-pin adapters, audio, switch cradles, Light Gem, GPS and power harness, then bench-test on the Pi 5.",
    },
    {
        "id": "p2",
        "n": 2,
        "label": "Shell, Lid & Hinge",
        "when": "08–10 · ~42 min",
        "status": "next",
        "icon": "",
        "color": "#3D2B24",
        "bg": "#FAF7F2",
        "blurb": "Pack lower tub + deck, mount upper lid (camera ring first, four M2×3 camera screws), fit the keyed hinge, and close with 8 corner screws.",
    },
    {
        "id": "p3",
        "n": 3,
        "label": "Plates & Bench Reference",
        "when": "11–14 · Reference",
        "status": "done",
        "icon": "",
        "color": "#6E6A63",
        "bg": "#FAF7F2",
        "blurb": "Print plates 1–4 (PrusaSlicer 3MF projects), Pi 5 Active Cooler / microSD / USB drive, and ZIF orientation.",
    },
]

# ---------------------------------------------------------------------------
# PRINT PLATES
# ---------------------------------------------------------------------------
PLATES = S.plates()
COUPONS = S.coupons()
SKIP_STLS = [(x["code"], x["why"]) for x in S.DATA["print"]["skip"]]
PRUSA = [tuple(x) for x in S.DATA["print"]["prusa_recipe"]]


def recipe_html(p):
    rows = "".join(f"<tr><td>{k}</td><td><code>{v}</code></td></tr>" for k, v in p.get("settings", PRUSA))
    for code, mm in p.get("brim", {}).items():
        rows += f"<tr class='brim-row'><td>Brim</td><td><code>{code}: {mm} mm outer (right-click → Add settings → Skirt and brim)</code></td></tr>"
    return f"<table class='recipe'>{rows}</table>"


def plate_card(p, extra_note=""):
    files = ""
    for code, label, note in p["parts"]:
        mm = p.get("brim", {}).get(code)
        brim = f" <span class='brim-tag'>BRIM {mm} mm</span>" if mm else ""
        files += (
            f"<li><span class='sw' style='background:{p['hex']}'></span>"
            f"<a href='{stl(code)}' download><code>{code}</code></a> · {label}{brim}"
            f"{(' <em>— ' + note + '</em>') if note else ''}</li>"
        )
    return f"""<div class='plate-card' style='--pc:{p['hex']};'>
  <div class='plate-head'>
    <span class='plate-swatch' style='background:{p['hex']}'></span>
    <div><div class='plate-kicker'>Plate {p['n']} · {p['spool']} · {p['est']}</div>
    <div class='plate-title'>{p['name']}</div></div>
    <a class='plate-dl' href='{p['file']}' download>Plate {p['n']} 3MF</a>
  </div>
  <div class='plate-body'>
    <div><div class='mini-h'>Parts ({len(p['parts'])})</div><ul class='plate-files'>{files}</ul>{extra_note}</div>
    <div><div class='mini-h'>PrusaSlicer Settings</div>{recipe_html(p)}</div>
  </div>
</div>"""


def skip_card():
    items = "".join(f"<li><code>{c}</code> — {why}</li>" for c, why in SKIP_STLS)
    return f"<div class='skip-card'><div class='mini-h'>Optional / alternate STLs (hardware/stl/optional, not on any plate)</div><ul>{items}</ul></div>"


def coupon_card():
    items = "".join(f"<li><code>{c['code']}</code> ({c['est']}, {c['file']}) — {c['note']}</li>" for c in COUPONS)
    return f"<div class='skip-card'><div class='mini-h'>Fit coupons (print these first)</div><ul>{items}</ul></div>"


# ---------------------------------------------------------------------------
# REFERENCE TABLES (progressive-disclosure drawers)
# ---------------------------------------------------------------------------
def cable_table_html():
    rb = ""
    for r in CAB["ribbons"]:
        slack = r["stock_mm"] - r["routed_mm"]
        rb += (
            f"<tr><td><span class='sw' style='background:{r['color']}'></span><strong>{r['name']}</strong><br>"
            f"<small>{r['from']} → {r['to']}</small></td>"
            f"<td class='big'>{r['stock_mm']} mm<br><small>{inch(r['stock_mm'])}\"</small></td>"
            f"<td>{r['routed_mm']} mm</td><td>{slack} mm</td><td>{r['lane']}</td>"
            f"<td><small>{r['stock_label']}</small></td></tr>"
        )
    wb = ""
    for w in CAB["wires"]:
        wb += (
            f"<tr><td>{w['group']}</td><td><strong>{w['name']}</strong><br><small>{w['detail']}</small></td>"
            f"<td class='big'>{w['count']} × {w['mm']} mm</td><td>{inch(w['mm'])}\"</td><td>{w['awg']}</td></tr>"
        )
    dsi = RIB["dsi"]
    why = (
        f"<div class='why-box'><strong>Why the display ribbon is 300 mm:</strong> its connector sits {CONN_WORDS}, "
        f"and the ribbon runs down the lid, through the {RT['dsi_lane']} hinge lane and on to {RT['dsi_port']} "
        f"(about {dsi['routed_mm']} mm; 300 mm leaves {dsi['stock_mm'] - dsi['routed_mm']} mm spare, which lies loose in the lid). "
        f"A 200 mm cable is too short.</div>"
    )
    seg = "".join(f"<li>{lab}: <strong>{mm} mm</strong></li>" for lab, mm in dsi["path"])
    return f"""{why}
<details class='seg-details'><summary>DSI segment lengths</summary><ol>{seg}</ol></details>
<div class='mini-h' style='margin-top:12px'>Hinge Ribbons (ZIF latches, zero foil soldering)</div>
<table class='audit-table cable-table'><thead><tr><th>Ribbon</th><th>Stock</th><th>Routed</th><th>Slack</th><th>Hinge lane</th><th>Spec</th></tr></thead><tbody>{rb}</tbody></table>
<div class='mini-h' style='margin-top:14px'>Wire Cut List (Steps 01–05)</div>
<table class='audit-table cable-table'><thead><tr><th>Group</th><th>Run</th><th>Cut</th><th>in</th><th>AWG</th></tr></thead><tbody>{wb}</tbody></table>"""


def btype_table():
    mic = WIR["mic"]["mm"]
    sh = WIR["sharp"]["mm"]
    bc = WIR["baseconv"]["mm"]
    GP = CAB.get("base_gnd_pin", 34)
    rows = [
        ("1 ●", "1 ●", "<strong>3.3V</strong> · Sharp <code>VIN</code> + Mic <code>VDD</code>", "Pi 1 · 3.3V", f"{sh}/{mic} → {bc}"),
        ("2", "2", "<strong>GND</strong> · Sharp <code>GND</code> + Mic <code>GND</code> (+ <code>L/R</code> bridged on Mic)", f"Pi {GP} · GND", f"{sh}/{mic} → {bc}"),
        ("3", "3", "Sharp 4 · <code>CLK</code>", "Pi 23 · GPIO 11 SCLK", f"{sh} → {bc}"),
        ("4", "4", "Sharp 5 · <code>DI</code>", "Pi 19 · GPIO 10 MOSI", f"{sh} → {bc}"),
        ("5", "5", "Sharp 6 · <code>CS</code>", "Pi 15 · GPIO 22", f"{sh} → {bc}"),
        ("6", "6", "Mic · <code>SCK</code>", "Pi 12 · GPIO 18 PCM_CLK", f"{mic} → {bc}"),
        ("7", "7", "Mic · <code>WS</code>", "Pi 35 · GPIO 19 PCM_FS", f"{mic} → {bc}"),
        ("8", "8", "Mic · <code>SD</code>", "Pi 38 · GPIO 20 PCM_DIN", f"{mic} → {bc}"),
        ("9–12", "9–12", "<em>open</em>", "<em>open</em>", "—"),
    ]
    tr = "".join(
        f"<tr><td><strong>Trace {a}</strong></td><td><strong>Trace {b}</strong></td><td>{c}</td><td>{dd}</td><td>{e if e == '—' else str(e) + ' mm'}</td></tr>"
        for a, b, c, dd, e in rows
    )
    return (
        "<div class='mini-h'>Same Trace Numbers Top &amp; Bottom (1 → 8 · marker dot ● = #1 on connected twin holes)</div>"
        f"<table class='audit-table'><thead><tr><th>Top (Lid)</th><th>Bottom (Base)</th><th>Signal</th><th>Pi 5 pin</th><th>Cut</th></tr></thead><tbody>{tr}</tbody></table>"
    )


def mic_answer_card():
    return f"""<div class='answer-card'>
  <div class='answer-q'>Microphone placement</div>
  <div class='answer-a'>A single round Ø14 mm <code>INMP441</code> sits in the top-right corner of <code>03_lid_back_shell</code> over the 7-dot rear grille, with its flat sound-port facing out. A dab of hot glue holds it; the <code>05p_mic_retainer</code> with 2 screws is optional. Its {mm_in(WIR['mic']['mm'])} leads run along the east wall to the Lid adapter (the lid has no wire clips; a dab of hot glue or tape holds them).</div>
</div>"""


def gps_table():
    g = WIR["gps"]["mm"]
    return f"""<table class='audit-table'><thead><tr><th>GPS pin</th><th>Pi 5 pin</th><th>Note</th><th>Cut</th></tr></thead><tbody>
<tr><td><code>VCC</code></td><td>Pin 17 · 3.3V</td><td>dedicated 3.3 V pin</td><td>{g} mm</td></tr>
<tr><td><code>GND</code></td><td>Pin 25 · GND</td><td>dedicated GND pin</td><td>{g} mm</td></tr>
<tr><td><code>TXD</code></td><td>Pin 10 · RXD0</td><td>crossover: GPS TX → Pi RX</td><td>{g} mm</td></tr>
<tr><td><code>RXD</code></td><td>Pin 8 · TXD0</td><td>crossover: GPS RX ← Pi TX</td><td>{g} mm</td></tr>
<tr style='opacity:.6'><td><code>PPS</code></td><td>—</td><td>leave open</td><td>—</td></tr></tbody></table>"""


def _w(wid, default):
    return WIR[wid]["mm"] if wid in WIR else default


def speaker_table():
    spk = _w("spk", 95)
    return f"""<table class='audit-table'><thead><tr><th>#3885 pad</th><th>Destination</th><th>Cut</th></tr></thead><tbody>
<tr><td>1 · <code>SIG</code> (white/orange)</td><td>Pi Pin 33 · GPIO 13 PWM <em>(female socket)</em></td><td>{spk} mm</td></tr>
<tr><td>2 · <code>3-5V</code> (<strong>Red · 5V</strong>)</td><td><strong>+5V WAGO Lever 3</strong> <em>(bare stripped end — twists with Light Gem Red in Step 06; NOT a Pi pin)</em></td><td>{spk} mm</td></tr>
<tr><td>3 · <code>GND</code> (black)</td><td>Pi Pin 39 · GND <em>(female socket)</em></td><td>{spk} mm</td></tr></tbody></table>"""


def jewel_table():
    jw = _w("jewel", 120)
    return f"""<table class='audit-table'><thead><tr><th>#2226 back pad</th><th>WAGO or Pi Pin?</th><th>Cut</th></tr></thead><tbody>
<tr><td><code>PWR</code> (<strong>Red · 5V</strong>)</td><td><strong>YES — +5V WAGO Lever 3</strong> <em>(bare stripped end — twists with Speaker Red in Step 06; NO Pi socket)</em></td><td>{jw} mm</td></tr>
<tr><td><code>GND</code> (Black)</td><td><strong>NO WAGO</strong> — direct female socket → Pi Pin 20 (GND)</td><td>{jw} mm</td></tr>
<tr><td><code>DATA IN</code> (Green)</td><td><strong>NO WAGO</strong> — direct female socket → Pi Pin 36 (GPIO 16 RP1 PIO)</td><td>{jw} mm</td></tr>
<tr style='opacity:.6'><td><code>DATA OUT</code> (<code>OUT</code>)</td><td>— leave empty</td><td>—</td></tr></tbody></table>"""


def buttons_table():
    ab, dp = _w("action", 145), _w("dpad", 140)
    return f"""<table class='audit-table'><thead><tr><th>Switch</th><th>Pi 5 pin</th><th>Cut</th></tr></thead><tbody>
<tr><td>5i <strong>east</strong> (SCAN)</td><td>Pin 11 · GPIO 17</td><td>{ab} mm</td></tr>
<tr><td>5i <strong>south</strong> (BACK)</td><td>Pin 13 · GPIO 27</td><td>{ab} mm</td></tr>
<tr><td>5i <strong>north</strong> (ASK)</td><td>Pin 22 · GPIO 25</td><td>{ab} mm</td></tr>
<tr><td>5i <strong>west</strong> (LISTEN)</td><td>Pin 18 · GPIO 24</td><td>{ab} mm</td></tr>
<tr><td>5j D-pad UP / DOWN / LEFT / RIGHT <em>(LEFT rotated 90°)</em></td><td>Pins 16 / 37 / 29 / 31</td><td>{dp} mm</td></tr>
<tr><td>All 8 button GNDs (Top-Left legs)</td><td><strong>1× 5-lever WAGO 221-415</strong> → Pin 14</td><td>8× 120 mm (2+2+2+2) → {dp} mm</td></tr>
<tr><td>Upper-left pill 5e + 5n</td><td colspan='2'>Passive accent badge — no switch, no wires</td></tr></tbody></table>"""


def power_table():
    vin = _w("vin", 160)
    chg = _w("chg", 105)
    vout = _w("boostin_pos", 90)
    gin = _w("boostin_neg", 110)
    v5, g5 = _w("boostout_5v", 205), _w("boostout_gnd", 175)
    sw = _w("switch", 135)
    spk = _w("spk", 100)
    jw = _w("jewel", 125)
    return f"""<table class='audit-table'><thead><tr><th>From</th><th>To</th><th>Wire</th></tr></thead><tbody>
<tr><td>#5035 battery JST <em>(leads routed into under-battery vault)</em></td><td>#4755 <code>BATT</code> socket</td><td>factory plug (keep it; see docs/POWER.md)</td></tr>
<tr><td>#4755 <code>BATT (+)</code> pad (skip <code>LOAD</code>)</td><td>Pololu <code>VIN</code> <em>(direct — no +VBAT WAGO needed!)</em></td><td>18–20 AWG · {vin} mm</td></tr>
<tr><td>#4755 <code>GND (-)</code> pad</td><td><strong>GND WAGO Lever 1</strong></td><td>18–20 AWG · {chg} mm</td></tr>
<tr><td><strong>GND WAGO Lever 2</strong></td><td>Pololu <code>GND</code> <em>(1 wire)</em> + <code>SS12D00</code> Switch center pin <em>(twisted together into Lever 2)</em></td><td>{gin} mm + {sw} mm</td></tr>
<tr><td><strong>GND WAGO Lever 3</strong></td><td><strong>2× Black wires</strong> twisted into Lever 3 → 1 socket to Pi <code>Pin 6</code> + 1 socket to Pi <code>Pin 9</code></td><td>2× {g5} mm</td></tr>
<tr><td><code>SS12D00</code> Switch outer pin</td><td>Pololu <code>EN</code> <em>(1 wire)</em></td><td>26–28 AWG · {sw} mm</td></tr>
<tr><td>Pololu <code>VOUT</code> <em>(1 wire)</em></td><td><strong>+5V WAGO Lever 1</strong></td><td>18–20 AWG · {vout} mm</td></tr>
<tr><td><strong>+5V WAGO Lever 2</strong></td><td><strong>2× Red wires</strong> twisted into Lever 2 → 1 socket to Pi <code>Pin 2</code> + 1 socket to Pi <code>Pin 4</code> <em>(splits 2.2 A load across both 5V pins)</em></td><td>2× {v5} mm</td></tr>
<tr><td><strong>+5V WAGO Lever 3</strong></td><td>#3885 Speaker <code>3-5V</code> + #2226 Light Gem <code>PWR 5V</code> <em>(bare Red ends twisted into Lever 3)</em></td><td>{spk} mm + {jw} mm</td></tr></tbody></table>"""


def fasteners_table():
    rows = S.DATA.get("bom", {}).get("fasteners", [])
    if not rows:
        return ""
    tr = "".join(
        f"<tr><td><strong><code>{r['size']}</code></strong><br><small>{r.get('head', '')}</small></td>"
        f"<td class='big'>{r['qty']}×</td><td><small>{r.get('step', '')}</small></td><td>{r['where']}</td></tr>"
        for r in rows
    )
    tot = sum(int(r["qty"]) for r in rows)
    return (
        f"<div class='mini-h' style='margin-top:12px'>Fastener Schedule ({tot} total · all thread into PLA crush-rib bosses except the 4 main-display screws, which go into the display's standoffs)</div>"
        f"<table class='audit-table'><thead><tr><th>Screw</th><th>Qty</th><th>Step</th><th>Location</th></tr></thead><tbody>{tr}</tbody></table>"
    )


def hinge_callout_html():
    return """<div class='hinge-box'>
  <div class='hinge-title'>Click Hinge Notes</div>
  <ul>
    <li><strong>Print Plate 3 in PLA, 6 perimeters, 100% solid (not PETG):</strong> PLA is stiffer under click torque and bonds reliably to two-part epoxy.</li>
    <li><strong>Epoxy-potted sockets with 4 shear-key grooves + outer vent:</strong> both the <code>07b</code> cartridge pocket (with its built-in <code>8.98 mm</code> stop) and the right <code>07a</code> key socket have <code>0.35 mm</code> clearance, 4 axial shear-key grooves and a bleed vent for potting with metal-filled two-part epoxy or 5-minute epoxy.</li>
    <li><strong>Right knuckle: <code>0°</code> or <code>90°</code>:</strong> both print on Plate 3 (<code>0°</code> has a V-notch underneath, <code>90°</code> is smooth). Read the hinge fit coupon's clocking dial: at the closed detent the dial reads about 0° (or 180°) → <code>07a_hinge_knuckle_right_0deg</code> (V-notch), about 90° (or 270°) → <code>07a_hinge_knuckle_right_90deg</code>. Always dry-fit before mixing epoxy so the lid closes flat (see docs/printing).</li>
    <li><strong>Protect the moving seam with petroleum jelly:</strong> wipe a thin film of petroleum jelly around the spinning cartridge seam between the barrel and key block so stray epoxy cannot bridge it, pot both sockets, and let cure (15–24 h for metal-filled two-part epoxy, or at least 1 h / overnight for 5-minute epoxy).</li>
    <li><strong>4.5 mm tenons into deep tub mortises + <code>172°</code> hard stop:</strong> each <code>07a</code> knuckle has a <code>4.5 mm</code> square tenon underneath that drops straight into a rectangular mortise in its tub saddle, locked with <code>2× M2.5×6</code> (up to <code>M2.5×8</code> fits). The barrel stops cleanly at <code>172°</code> open with zero cam interference.</li>
  </ul>
</div>"""


# ---------------------------------------------------------------------------
# 14 ASSEMBLY STEPS (CONCISE, LOW-TEXT, SOLDERING-FIRST)
# ---------------------------------------------------------------------------
def build_steps():
    GP = CAB.get("base_gnd_pin", 34)
    sh = WIR["sharp"]["mm"]
    mic = WIR["mic"]["mm"]
    bc = WIR["baseconv"]["mm"]
    dp = WIR["dpad"]["mm"]
    ab = WIR["action"]["mm"]
    gps = WIR["gps"]["mm"]
    spk = WIR["spk"]["mm"]
    jw = _w("jewel", 125)
    dir_vin = _w("vin", 160)
    chg = WIR["chg"]["mm"]
    vout = WIR["boostin_pos"]["mm"]
    gin = WIR["boostin_neg"]["mm"]
    v5 = WIR["boostout_5v"]["mm"]
    g5 = WIR["boostout_gnd"]["mm"]
    sw = WIR["switch"]["mm"]
    ffc_mm = RIB["ffc"]["stock_mm"]
    P1, P2, P3, P4 = PLATES

    def dl_bar(*ps):
        chips = "".join(
            f"<a class='plate-dl-chip' style='--pc:{p['hex']}' href='{p['file']}' download>Plate {p['n']} 3MF ({p['name']})</a>" for p in ps
        )
        return f"<div class='quick-dl-bar'>{chips}</div>"

    p12_dl = dl_bar(P1, P2)
    p34_dl = dl_bar(P3, P4)

    return [
        # =====================================================================
        # PHASE 1: SOLDERING & BENCH WIRING
        # =====================================================================
        {
            "num": "01",
            "phase": "p1",
            "title": "Sharp 2.7\" Display & Dual 12-Pin Adapters",
            "time": "12 min",
            "tools": "Iron (330 °C), cutters, meter",
            "summary": "Mark matching ● = #1 end holes on both adapters, wire Sharp pads 1, 3, 4, 5, 6 to Top Traces 1–5, and pre-wire Bottom Traces 1–8.",
            "step_parts": [
                {"kind": "part", "qty": "1×", "name": "Sharp 2.7\" (#4694)", "sub": "Skip 0.1\" pin header", "color": "#1B3F73"},
                {"kind": "part", "qty": "2×", "name": "12-Pin FFC Adapters", "sub": "Top (Lid) + Bottom (Base)", "color": "#1F5E3B"},
                {"kind": "ribbon", "qty": "1×", "name": f"{ffc_mm} mm B-Type FFC", "sub": "12-pin 0.5 mm pitch", "color": "#2563EB"},
                {"kind": "wire", "qty": "5×", "name": f"{sh} mm Sharp Wires", "sub": "28–30 AWG silicone", "color": "#3B82F6"},
                {"kind": "wire", "qty": "8×", "name": f"{bc} mm Base Wires", "sub": "Female socket on Pi end", "color": "#7C3AED"},
            ],
            "grab": [
                "Sharp 2.7\" Memory LCD (#4694 — omit the loose 9-pin header)",
                f"2× MTCELL 12-pin 0.5 mm-to-DIP adapters + 1× {ffc_mm}×6.5 mm B-Type 12-pin FFC",
                f"5× {sh} mm 28–30 AWG wires (Sharp → Top) + 8× {bc} mm socketed wires (Bottom → Pi 5)",
            ],
            "img": "step_01.png",
            "img_alt": "Step 01: Sharp 2.7\" pads 1,3,4,5,6 -> Top Adapter Traces 1..5 -> 250 mm FFC -> Bottom Adapter Traces 1..8 -> Pi 5",
            "pin_group": "sharp",
            "card": btype_table(),
            "actions": [
                f"Latch {wp(f'{ffc_mm} mm FFC', '#2563EB')} in both adapters (contacts to PCB), beep an end hole, and mark <strong><code>● = #1</code></strong> on both twins.",
                f"Skip the <code>0.1\"</code> header; solder Sharp <code>1, 3, 4, 5, 6</code> ({wp('Org 3.3V', '#EA580C')} {wp('Blk', '#374151')} {wp('Blu', '#3B82F6')} {wp('Yel', '#CA8A04')} {wp('Grn', '#10B981')} <code>{sh} mm</code>) → <strong>Top Traces 1–5</strong>.",
                f"Solder <code>8× {bc} mm</code> wires to <strong>Bottom Traces 1–8</strong> → {pp('Pin 1 [3.3V]')} {pp(f'Pin {GP}')} {pp('23')} {pp('19')} {pp('15')} {pp('12')} {pp('35')} {pp('38')} (leave <code>9–12</code> open).",
            ],
            "cmd": "",
            "watchout": "Omit the tall 0.1\" header on Sharp so it clears the battery. Count Traces 1..8 from your ● = #1 dot on both adapters.",
            "pass_check": "Top Traces 1..5 hold Sharp leads; Bottom Traces 1..8 hold 8 socketed wires (9..12 open).",
        },
        {
            "num": "02",
            "phase": "p1",
            "title": "Audio: INMP441 Microphone & #3885 Speaker",
            "time": "10 min",
            "tools": "Iron, 28–30 AWG wire",
            "summary": "Share Trace 1 (3.3V) & Trace 2 (GND) on Top Adapter + wire Mic signals to Traces 6–8; wire the #3885 speaker to Pins 33 + 39 and leave its 3–5V lead for +5V WAGO Lever 3.",
            "step_parts": [
                {"kind": "part", "qty": "1×", "name": "Ø14 mm INMP441 Mic", "sub": "3.3V only · flat port out", "color": "#4C1D95"},
                {"kind": "part", "qty": "1×", "name": "Adafruit #3885 Speaker", "sub": "1W oval + Class-D amp", "color": "#1E2229"},
                {"kind": "wire", "qty": "5×", "name": f"{mic} mm Mic Wires", "sub": "Traces 1, 2 + 6, 7, 8", "color": "#8B5CF6"},
                {"kind": "wire", "qty": "3×", "name": f"{spk} mm Speaker Leads", "sub": "JST plug or direct pads", "color": "#F59E0B"},
            ],
            "grab": [
                f"Round Ø14 mm INMP441 MEMS microphone + 5× {mic} mm 28–30 AWG wires",
                f"Adafruit #3885 STEMMA speaker + 3-pin JST cable (or 3× {spk} mm wires)",
                "Top (Lid) 12-Pin Adapter from Step 01",
            ],
            "img": "step_02.png",
            "img_alt": "Step 02: INMP441 Mic -> Top Adapter Traces 1, 2, 6, 7, 8 + #3885 Speaker -> Pi Pins 33 + 39, 3-5V -> +5V WAGO Lever 3",
            "pin_group": "audio",
            "card": mic_answer_card() + speaker_table(),
            "actions": [
                f"Bridge <code>L/R → GND</code> on the mic PCB; solder <code>5× {mic} mm</code> wires from component side so the gold port stays flush.",
                f"<strong>3.3V ONLY (no WAGO):</strong> share <strong>Trace 1 ●</strong> ({wp('Org · 3.3V', '#EA580C')} → {pp('Pin 1')}) &amp; <strong>Trace 2</strong> ({wp('GND', '#374151')}); solder {wp('SCK', '#7C3AED')} {wp('WS', '#06B6D4')} {wp('SD', '#EC4899')} → <strong>Traces 6–8</strong>.",
                f"<strong>5V Speaker:</strong> {wp('SIG', '#F59E0B')} → {pp('Pin 33')}, {wp('GND', '#374151')} → {pp('Pin 39')}, and leave {wp('Red 3–5V', '#DC2626')} bare for <strong>+5V WAGO Lever 3</strong> (Step 06 — no Pi socket).",
            ],
            "cmd": "",
            "watchout": "INMP441 VDD is 3.3 V only (Trace 1) — never 5 V. Keep solder off the flat acoustic port face.",
            "pass_check": "Top & Bottom Adapters match on Traces 1..8 (9..12 open); speaker leads ready for Pin 33, +5V WAGO, and Pin 39.",
        },
        {
            "num": "03",
            "phase": "p1",
            "title": "Switches: Where to Solder & Pocket-Up 5j / 5i Cradles",
            "time": "15 min",
            "tools": "Iron, tweezers, meter",
            "summary": "Solder 1 Black GND wire + 1 Signal wire per switch on your mat first, merge all 8 Black wires in 1× 5-lever WAGO (→ Pin 14), and seat stems-up.",
            "step_parts": [
                {"kind": "part", "qty": "2×", "name": "5j + 5i Cradles", "sub": "Place pocket-side UP on mat", "color": "#3D2B24"},
                {"kind": "part", "qty": "8×", "name": "QTEATAK 12×12×7.3 mm", "sub": "+ 4 caps (any colour)", "color": "#374151"},
                {"kind": "part", "qty": "1×", "name": "WAGO 221-415 (5-Port)", "sub": "Merges all 8 button GNDs", "color": "#EA580C"},
                {"kind": "wire", "qty": "17×", "name": f"8×120 + 9×{dp}/{ab} mm", "sub": "1 wire per switch leg", "color": "#7C3AED"},
            ],
            "grab": [
                "Printed cradles 05j_dpad_switch_cradle + 05i_action_switch_cradle (set pocket-side UP on mat)",
                "8× QTEATAK 12×12×7.3 mm SMD switches + 4 caps for the action buttons (any colours; the sheets show red east, blue south, yellow north, black west as an example; 5j stays capless)",
                f"1× 5-lever WAGO 221-415 (or 2× 3-lever 221-413) + 8× 120 mm Black wires + 5× {dp} mm (5j + GND) + 4× {ab} mm (5i)",
            ],
            "img": "step_03.png",
            "img_alt": "Step 03: Exact switch solder legs (1 Black GND wire -> 5-lever WAGO -> Pin 14, 1 Signal wire) + Pocket-Up 5j and 5i Cradles",
            "pin_group": "buttons",
            "card": buttons_table(),
            "actions": [
                "<strong>Solder on your mat first</strong> (keep hot iron off PLA): hold switch stem-up (<code>2</code> legs left, <code>2</code> right) → solder <strong>1 wire</strong> to <strong>Top-Left leg</strong> (<code>GND</code>) + <strong>1 wire</strong> to <strong>Bottom-Right leg</strong> (<code>Signal</code>); leave other <code>2</code> legs empty.",
                f"<strong>1× 5-Lever WAGO (<code>221-415</code>) for all 8 Button GNDs:</strong> twist <code>2+2</code> <code>5j</code> {wp('Black · 120mm', '#111827')} into Levers 1–2, <code>2+2</code> <code>5i</code> into Levers 3–4, and Lever 5 → {pp('Pin 14')} (<code>{dp} mm</code>, fold stripped tip in half).",
                f"<strong><code>5j</code> D-Pad (pocket side up, no caps; the end that is 2 mm narrower goes on your right, the slot in the middle of the left edge on your left):</strong> <code>UP</code> → {pp('Pin 16')}, <code>LEFT</code> (<strong>turn 90°: legs top/bot</strong>) → {pp('Pin 29')}, <code>DOWN</code> → {pp('Pin 37')}, <code>RIGHT</code> → {pp('Pin 31')} (<code>{dp} mm</code> each). The 4 screw holes sit one in each corner between the switches and are symmetric, so check that the narrow end is on the right before you screw it down.",
                f"<strong><code>5i</code> Action (pocket side up: the lobe that sticks out on the left carries the west switch; the notch in the top edge is on the right):</strong> north (top) → {pp('Pin 22')}, west (left lobe) → {pp('Pin 18')}, south (bottom) → {pp('Pin 13')}, east (right) → {pp('Pin 11')} (<code>{ab} mm</code>). The 4 screw holes: top-left, top-right, bottom-right, and one under the west switch on the left lobe. Press a cap onto each stem.",
            ],
            "cmd": "",
            "watchout": "Only have 3-lever 221-413 WAGOs? Use 2 of them (5j → Pin 14, 5i → Pin 30). Always twist pairs (or fold single 28–30 AWG tips in half) and tug-test; tuck the WAGO in the South tub gap (never on top of the battery).",
            "pass_check": "Continuity meter from the WAGO Pi-GND lead to each Signal socket reads open at rest and beeps cleanly when pressed on all 8 switches.",
        },
        {
            "num": "04",
            "phase": "p1",
            "title": "Light Gem: #2226 NeoPixel Jewel 7 (optional)",
            "time": "5 min",
            "tools": f"Iron, 3× {jw} mm wires",
            "summary": "Optional status light. Solder 3 leads onto the flat back of the #2226 NeoPixel Jewel (PWR 5V, GND, DATA IN) and leave DATA OUT open. Skipping it? Print optional/05l_light_blank instead of 05k and go to Step 05.",
            "step_parts": [
                {"kind": "part", "qty": "1×", "name": "#2226 NeoPixel Jewel", "sub": "7 RGB LEDs · solder on back", "color": "#1E2229"},
                {"kind": "part", "qty": "1×", "name": "5k Diffuser Gem", "sub": "Seats in Step 08 (no screws)", "color": "#F2ECE0"},
                {"kind": "wire", "qty": "3×", "name": f"{jw} mm Gem Leads", "sub": "Red 5V · Blk GND · Grn DIN", "color": "#10B981"},
            ],
            "grab": [
                "Adafruit #2226 NeoPixel Jewel 7 + printed 05k_light_diffuser",
                f"3× {jw} mm 26–28 AWG wires (Red bare stripped end for +5V WAGO; Black & Green w/ Pi sockets)",
            ],
            "img": "step_04.png",
            "img_alt": "Step 04: Adafruit #2226 NeoPixel Jewel 7 back-side soldering -> +5V WAGO, Pin 20 (GND), Pin 36 (DATA IN)",
            "pin_group": "buttons",
            "card": jewel_table(),
            "actions": [
                "Flip <code>#2226</code> to its <strong>flat back side</strong> so the front 7-LED face stays flush against the <code>5k</code> diffuser gem.",
                f"<strong>YES to WAGO on 5V:</strong> solder {wp(f'Red · {jw}mm (bare)', '#DC2626')} to <code>PWR</code> — leave the far end bare to clamp into <strong>+5V WAGO Lever 3</strong> (with Speaker Red in Step 06; no Pi socket).",
                f"<strong>NO WAGO on GND &amp; Data:</strong> solder socketed {wp(f'Black · {jw}mm', '#111827')} to <code>GND</code> → {pp('Pin 20')} and {wp(f'Green · {jw}mm', '#10B981')} to <code>DATA IN</code> → {pp('Pin 36')} (leave <code>DATA OUT</code> open).",
            ],
            "cmd": "",
            "watchout": "Always solder to DATA IN (never DATA OUT), and keep solder off the front 7-LED side so the board sits flat against 5k.",
            "pass_check": "3 wires exit cleanly off the back of #2226 with DATA OUT untouched and no bridges between adjacent pads.",
        },
        {
            "num": "05",
            "phase": "p1",
            "title": "5-Pin GPS Module & u.FL Ceramic Patch (optional)",
            "time": "6 min",
            "tools": "Iron, thumb press for u.FL",
            "summary": "Optional location sensor. Solder 4 leads to the GPS breakout with TXD/RXD UART crossover and click on the tan ceramic u.FL antenna. Skipping it? Leave pins 8, 10, 17 and 25 empty and go to Step 06.",
            "step_parts": [
                {"kind": "part", "qty": "1×", "name": "5-Pin GPS Breakout", "sub": "Leave PPS pad open", "color": "#1B3F73"},
                {"kind": "part", "qty": "1×", "name": "25×25 mm Tan Patch", "sub": "u.FL coax · silver dot up", "color": "#D8BA8C"},
                {"kind": "wire", "qty": "4×", "name": f"{gps} mm GPS Wires", "sub": "28–30 AWG w/ Pi sockets", "color": "#10B981"},
            ],
            "grab": [
                "5-pin GPS breakout PCB + 25×25×4 mm tan ceramic u.FL patch antenna",
                f"4× {gps} mm 28–30 AWG wires with single female header sockets",
            ],
            "img": "step_05.png",
            "img_alt": "Step 05: 5-Pin GPS Breakout -> Pi Pins 17, 25, 10, 8 (UART crossover) + Tan u.FL Patch",
            "pin_group": "gps",
            "card": gps_table(),
            "actions": [
                f"Solder power (<code>{gps} mm</code>): {wp('Orange VCC', '#F97316')} → {pp('Pin 17 (3.3V)')} and {wp('Black GND', '#374151')} → {pp('Pin 25 (GND)')}.",
                f"Solder UART crossover (<code>{gps} mm</code>): {wp('Green TXD', '#10B981')} → {pp('Pin 10 (RXD0)')}, {wp('Blue RXD', '#0EA5E9')} → {pp('Pin 8 (TXD0)')}; leave <code>PPS</code> open.",
                "Align the gold <code>u.FL</code> collar coaxially over the GPS jack and press straight down until it clicks (<code>R ≥ 5 mm</code>).",
            ],
            "cmd": "",
            "watchout": "Cross TXD to RXD0 (Pin 10) and RXD to TXD0 (Pin 8). Do not kink or pry the u.FL coax sideways.",
            "pass_check": "4 wires soldered cleanly (PPS open) and u.FL collar rotates smoothly on the jack.",
        },
        {
            "num": "06",
            "phase": "p1",
            "title": "Power Harness: Direct #4755 → Pololu VIN, +5V WAGO & GND WAGO",
            "time": "12 min",
            "tools": "Cutters, 18–20 AWG wire, meter (DC V)",
            "summary": "Wire #4755 BATT+ straight to Pololu VIN (no +VBAT WAGO needed), use 2 WAGOs for +5V and GND, set the boost to 5.15 V and verify it.",
            "step_parts": [
                {"kind": "part", "qty": "1×", "name": "#5035 10,050 mAh Pack", "sub": "Keep factory JST plug", "color": "#2563EB"},
                {"kind": "part", "qty": "1×", "name": "#4755 USB-C Charger", "sub": "BATT+ direct to VIN", "color": "#1E2229"},
                {"kind": "part", "qty": "2×", "name": "+5V & GND WAGOs", "sub": "221-413 · no +VBAT WAGO", "color": "#EA580C"},
                {"kind": "part", "qty": "1×", "name": "Pololu U3V70A + Sw", "sub": "Set 5.15 V · 1 wire per hole", "color": "#13685E"},
            ],
            "grab": [
                "Adafruit #5035 3-cell 10,050 mAh battery + Adafruit #4755 USB-C charger + Pololu U3V70A 5V boost (the drawings show the U3V70F5, which has the same board and pinout: see docs/POWER.md before you use one)",
                "2× WAGO 221-413 3-lever blocks (+5V Out WAGO + Power GND WAGO) + 1× SS12D00 3-pin slide switch",
                f"18–20 AWG: {dir_vin} mm (#4755 BATT+ → VIN), {chg} mm + {gin} mm + {g5} mm (GND), {vout} mm + {v5} mm (+5V), plus 2× {sw} mm (switch)",
                "Optional, recommended: a 1000–2200 µF (10 V or more) and a 470–1000 µF (6.3 V or more) low-ESR electrolytic capacitor (docs/POWER.md, section 6)",
            ],
            "img": "step_06.png",
            "img_alt": "Step 06: Direct #4755 BATT+ -> Pololu VIN + +5V WAGO & GND WAGO (1 wire per Pololu hole) + 5.15 V Check",
            "pin_group": "power",
            "card": power_table(),
            "actions": [
                f"Snip the 3 DC-jack legs flush on <code>#4755</code>; solder {wp(f'Red · {dir_vin}mm', '#9F1239')} <strong>direct from <code>BATT (+)</code> → Pololu <code>VIN</code></strong> (no +VBAT WAGO; leave <code>LOAD</code> open).",
                f"<strong>GND WAGO:</strong> Lever 1 = <code>#4755 GND</code> ({wp(f'Blk · {chg}mm', '#111827')}), Lever 2 = Pololu <code>GND</code> + Switch center ({wp(f'{gin}+{sw}mm', '#374151')} twisted), Lever 3 = <strong>2×</strong> {wp(f'Blk · {g5}mm', '#1E293B')} twisted → {pp('Pin 6')} &amp; {pp('Pin 9')}; switch outer → <code>EN</code>.",
                f"<strong>+5V WAGO:</strong> Lever 1 = Pololu <code>VOUT</code> ({wp(f'Red · {vout}mm', '#DC2626')}), Lever 2 = <strong>2×</strong> {wp(f'Red · {v5}mm', '#DC2626')} twisted → {pp('Pin 2')} &amp; {pp('Pin 4')} (both 5V pins share the load), Lever 3 = Speaker Red + Light Gem Red.",
                "Plug <code>#5035</code> JST into <code>#4755</code>. With the Pi unplugged and the switch ON, turn the U3V70A trimmer until <code>VOUT</code> reads <strong><code>5.15 V</code></strong> (a U3V70F5 has no trimmer and must read at least 5.05 V). Then meter-verify <strong><code>5.10–5.20 V</code> ON</strong> and <strong><code>0.00 V</code> OFF</strong>.",
                "Optional, recommended: tack-solder the 1000–2200 µF capacitor across the Pololu <code>VIN</code> and <code>GND</code> wires and the 470–1000 µF one across the <code>VOUT</code> and <code>GND</code> wires, about 10 mm from the board (striped lead to <code>GND</code>), and cover the joints with heat-shrink. Each Pololu hole still holds one wire.",
            ],
            "cmd": "",
            "watchout": "Never wire Pololu VIN to #4755 LOAD (about 1.5 A limit). Never plug wall power into Pi 5 USB-C once Pololu feeds Pins 2 & 4; charge only via #4755. Read docs/POWER.md before you switch on: the factory JST plug and the pack leads are rated 2 A, the charger gives 1.0 A unless you bridge its 1.5 A jumper, and GemmaDex will not boot from USB-C with a flat or missing pack. All power-wire cut lengths are measured along the CAD harness paths including a 25 mm service loop.",
            "pass_check": "Every Pololu hole has strictly 1 wire; meter reads 5.10–5.20 V ON (5.15 V target) and 0.00 V OFF; switch OFF before Step 07.",
        },
        {
            "num": "07",
            "phase": "p1",
            "title": "Pi 5 40-Pin Header Map & Bench Test",
            "time": "10 min",
            "tools": "Tweezers, SSH terminal",
            "summary": "With power switched OFF, seat all 29 female sockets onto the Pi 5 header (11 pins stay empty; skip the 2 Light Gem or 4 GPS sockets if you left those parts out) and run a battery bench check.",
            "step_parts": [
                {"kind": "part", "qty": "29×", "name": "Single Female Sockets", "sub": "1 socket per Pi pin (11 free)", "color": "#1F5E3B"},
                {"kind": "ribbon", "qty": "1×", "name": "300 mm DISPLAY FPC", "sub": f"{RT['dsi_lane'].capitalize()} lane -> {RT['dsi_port']}", "color": "#F59E0B"},
                {"kind": "ribbon", "qty": "1×", "name": "300 mm CAMERA FPC", "sub": f"{RT['csi_lane'].capitalize()} lane -> {RT['csi_port']}", "color": "#EA580C"},
                {"kind": "ribbon", "qty": "1×", "name": "250 mm 12-Pin Ribbon", "sub": "Traces 1..8 Top <-> Bottom", "color": "#2563EB"},
            ],
            "grab": [
                "Raspberry Pi 5 prepared as in Step 13 (Active Cooler, microSD with Raspberry Pi OS, and the optional Samsung FIT Plus in the middle blue USB 3.0 stack)",
                "The software installed (software/README.md: configure_pi_boot.sh, reboot, setup_pi.sh). Do this on USB power before the battery harness is on the header",
                "Completed harnesses from Steps 01–06 (3 WAGOs total: +5V, Power GND, All-Buttons GND)",
                "300 mm DISPLAY FPC + 300 mm CAMERA FPC ready for Phase 2",
            ],
            "img": "step_07.png",
            "img_alt": "Step 07: 29-Pin Pi 5 Landmark Plug-In Map, Wire Length Ruler & Bench Smoke Test",
            "pin_group": "all",
            "card": cable_table_html(),
            "actions": [
                f"Unplug any USB-C supply from the Pi and switch <strong>OFF</strong>; hold Pi 5 with <strong>USB + Ethernet on right</strong> ({pp('Pin 1 [3.3V]')} = top-left inner square, {pp('Pin 2 [5V]')} = outer).",
                f"Plug Base Adapter → {pp(f'1, 12, 15, 19, 23, {GP}, 35, 38')}; Speaker → {pp('33, 39')}; Light Gem → {pp('20, 36')}; GPS → {pp('17, 25, 10, 8')}.",
                f"Plug Button GND WAGO → {pp('Pin 14')}; <code>5j</code> signals → {pp('16, 29, 31, 37')}; <code>5i</code> signals → {pp('11, 13, 18, 22')}; Power (switch OFF) → {pp('2, 4, 6, 9')}.",
                "Switch <strong>ON</strong> and run the commands below over SSH. <code>test_sharp.py</code> draws on the memory display; <code>test_buttons.py</code> reports each of the 8 switches and lights the Light Gem while a button is held; then record and play back the mic, play a tone, and read the GPS.",
                f"Switch <strong>OFF</strong>. Plug the 300 mm DISPLAY ribbon into the main display and <code>{RT['dsi_port']}</code>, and the 300 mm CAMERA ribbon into the camera and <code>{RT['csi_port']}</code> (contact directions in Step 14). Check the display line in <code>config.txt</code> (see Step 14), switch ON, run the two Step 14 commands, then switch OFF and unplug both ribbons from the Pi before Phase 2.",
            ],
            "cmd": "systemctl --user stop gemmadex 2>/dev/null\n~/.venvs/gemmadex/bin/python3 software/hardware_tests/test_sharp.py\n~/.venvs/gemmadex/bin/python3 software/hardware_tests/test_buttons.py\narecord -l    # note the card number of the googlevoicehat microphone, use it below instead of 2\narecord -D plughw:2,0 -c1 -r48000 -f S32_LE -d 4 /tmp/mic.wav && aplay /tmp/mic.wav\nspeaker-test -t sine -f 660 -c 1 -l 1\ntimeout 4 cat /dev/ttyAMA0 | head -n 8",
            "watchout": "Sight down both pin rows before switching ON — shifting one socket by 1 pin can short 5 V (Pin 2) to 3.3 V (Pin 1).",
            "pass_check": "Pi 5 boots from battery; the memory display updates, the mic plays through the speaker, all 8 buttons register, the Light Gem lights, GPS streams NMEA (near a window), the camera lists as imx708 and the main display shows the desktop and responds to touch.",
        },
        # =====================================================================
        # PHASE 2: SHELL, LID & HINGE ASSEMBLY
        # =====================================================================
        {
            "num": "08",
            "phase": "p2",
            "title": "Lower Tub & Control Deck Assembly",
            "time": "14 min",
            "tools": "PH0 + PH1 drivers, foam tape",
            "summary": "Switch power OFF, unplug the 250 mm FFC at Base Adapter, pack the lower tub, and populate the face-down control deck. Each switch cradle takes 4 screws. Keep the Pi vents clear.",
            "step_parts": [
                {"kind": "part", "qty": "2×", "name": "01_tub + 02_deck", "sub": "Terracotta + Creme", "color": "#C65D3B"},
                {"kind": "screw", "qty": "6×", "name": "M2 × 5 mm", "sub": "2 Pololu + 4 Speaker", "color": "#475569", "mm": 5, "m_dia": 2.0, "head": "pan"},
                {"kind": "screw", "qty": "4×", "name": "M2.5 × 4 mm", "sub": "#4755 USB-C Charger", "color": "#2563EB", "mm": 4, "m_dia": 2.5, "head": "pan"},
                {"kind": "screw", "qty": "15×", "name": "M2.5 × 5 mm", "sub": "1 5m + 4 Pi5 + 2 5n + 4 5j + 4 5i", "color": "#2E6F54", "mm": 5, "m_dia": 2.5, "head": "pan"},
            ],
            "grab": [
                "01_bottom_tub_shell + 05m_slide_switch_clamp + 02_upper_control_deck + 05k_light_diffuser + 5e/5n pill + 5a D-Pad + 5s shims",
                "Screws: 6× M2×5 (2 Pololu + 4 speaker), 4× M2.5×4 (#4755 charger), 15× M2.5×5 (1 5m, 4 Pi 5, 2 5n, 4 5j, 4 5i)",
                "Hot glue for the Light Gem (it takes no screws)",
            ],
            "img": "step_08.png",
            "img_alt": "Step 08: Pack Lower Tub 01_bottom_tub_shell + Populate Control Deck 02_upper_control_deck",
            "pin_group": "",
            "card": soft_plastic_card() + fasteners_table(),
            "actions": [
                f"<strong>Tub (leave <code>7a</code> for Step 10):</strong> clamp <code>SS12D00</code> w/ <code>5m</code> ({sp('1× M2.5×5')}), foam-tape <code>#5035</code> onto the 9 raised floor pads (tucking its factory JST lead + power wires into the <code>7.05 mm</code> under-battery vault), slide the 3 WAGOs <strong>entries-up</strong> into the open South bay rails (Button GND West, Power GND Center, +5V East), slide the GPS breakout on edge into the <strong>West-wall card slot</strong>, and bolt Pololu ({sp('2× M2×5')}) &amp; Pi 5 ({sp('4× M2.5×5')}).",
                f"<strong>Deck face-down:</strong> seat the <code>5k</code> diffuser and press the <code>#2226</code> Light Gem into its collar, LEDs toward <code>5k</code> (no screws; a dab of hot glue holds it). Drop the <code>#3885</code> speaker straight into its flat bay ({sp('4× M2×5')}), snap Base Adapter in NE bay, bolt <code>5e/5n</code> ({sp('2× M2.5×5')}), and press the 25×25 mm GPS patch <strong>ceramic-side up</strong> into the dedicated <code>25.5 mm</code> roof pocket (<code>0.5 mm</code> recess).",
                f"Drop <code>5a</code> D-Pad in well, arrows toward the outside of the deck. Bolt the <code>5j</code> cradle ({sp('4× M2.5×5')}) and the <code>5i</code> cradle ({sp('4× M2.5×5')}) into their deeper switch caverns, with <code>5s</code> shims if the buttons need them, and mount <code>#4755</code> at South USB-C ({sp('4× M2.5×4')}).",
                "<strong>Keep the Pi's air path open:</strong> the tub has vent slots in the floor under the Pi, in the rear wall and in the left wall. Do not cover them with tape or wire bundles, and keep wires off the fan.",
            ],
            "cmd": "",
            "watchout": "Leave 7a hinge knuckles off until Step 10, and keep all three WAGOs entries-up in the South bay rails (never on top of the battery). Stop turning each screw as soon as it seats: printed PLA strips easily.",
            "pass_check": "Battery sits flat on the 9 floor pads over the wire vault, WAGOs sit entries-up in the South rail, GPS card sits in its West-wall slot and patch in the deck roof pocket, vents are clear, all buttons click cleanly, and USB-C seats flush in #4755.",
        },
        {
            "num": "09",
            "phase": "p2",
            "title": "Upper Lid: Camera Ring, Displays, Mic & Loose Ribbons",
            "time": "14 min",
            "tools": "PH0 + PH1 drivers, tweezers",
            "summary": "Insert the rear window and the camera ring from inside, plug the camera ribbon in and mount Camera 3 with 4× M2×3 screws, drop in the mic, plug the display ribbon in and mount the main display with 4 screws from outside, and let the ribbons lie loose. Nothing is folded.",
            "step_parts": [
                {"kind": "part", "qty": "1×", "name": "06_camera_ring first", "sub": "Insert from inside first", "color": "#C65D3B", "warn": True},
                {"kind": "screw", "qty": "4×", "name": "M2 × 3 mm", "sub": "Camera 3 · never longer", "color": "#EF4444", "mm": 3, "m_dia": 2.0, "head": "pan", "warn": True},
                {"kind": "screw", "qty": "6×", "name": "M2.5 × 4 mm", "sub": "4 memory display + 2 mic (optional)", "color": "#2563EB", "mm": 4, "m_dia": 2.5, "head": "pan", "warn": True},
                {"kind": "screw", "qty": "4×", "name": "M2.5 × 5 mm", "sub": "Main display, outside -> in", "color": "#2E6F54", "mm": 5, "m_dia": 2.5, "head": "pan"},
            ],
            "grab": [
                "03_lid_back_shell + 06_camera_ring + 05d_rear_led_diffuser + 05p_mic_retainer (optional)",
                "04_lid_front_bezel + 08b_bumper_pedestals_x4 (split to 4) + 4× Ø8×2 mm silicone bumpers",
                "Camera Module 3 + 300 mm CAMERA FPC, Waveshare 3.5\" + 300 mm DISPLAY FPC, Sharp 2.7\" + Lid Adapter + 250 mm FFC",
                "Screws: 4× M2×3 (camera, blind bosses), 6× M2.5×4 (4 memory display + 2 for the optional 5p mic retainer), 4× M2.5×5 (main display, outside → in, into the display's own standoffs)",
                "Hot glue or tape for the mic, the rear window and the loose ribbons",
            ],
            "img": "step_09.png",
            "img2": diagram("lid_ribbon_layout"),
            "img_alt": "Step 09: Drop 06_camera_ring first -> Camera 3 with 4× M2×3 -> mic -> main display 4× M2.5×5 outside->in -> loose ribbons",
            "pin_group": "",
            "card": loose_ribbons_card() + soft_plastic_card(),
            "actions": [
                f"Press <code>05d</code> into the small pill-shaped window in the lid back from inside (flange inside, a dab of glue). Drop <code>06_camera_ring</code> in <strong>from inside</strong> (flange down). Plug the <strong>300 mm CAMERA</strong> ribbon into Camera 3 first (contacts toward the green board, see Step 14), seat the camera and drive {sp('4× M2×3', True)}. The bosses are blind and 2.0 mm deep: a longer screw bottoms out before it clamps the board.",
                f"Drop the <code>INMP441</code> mic into its cup in the top edge, flat port out, from the open side. Hold it with a dab of hot glue, or with the optional <code>5p</code> retainer ({sp('2× M2.5×4')}). Snap the wired Lid Adapter (with <code>250 mm</code> FFC) into the centre-east bay.",
                f"Plug the <strong>300 mm DISPLAY</strong> ribbon into the Waveshare <code>3.5\"</code> first (contacts away from its board, see Step 14). Mount the display upright, its 15-pin connector on the lid's left side, with {sp('4× M2.5×5')} driven <strong>outside → in</strong> into the display's own standoffs. Lead the <strong>display ribbon to the {RT['dsi_lane']} hinge lane</strong> and the <strong>camera ribbon to the {RT['csi_lane']} lane</strong>, with the <strong>12-pin FFC under the camera ribbon</strong>. Do not fold anything.",
                f"Screw Sharp <code>2.7\"</code> onto <code>04_lid_front_bezel</code> ({sp('4× M2.5×4', True)}; a 5 mm screw bottoms out and can mark the front face). Press the four <code>08b</code> pedestals into their tapered seats in the bezel corners (a drop of glue if loose) and stick a silicone bumper on each. Leave the bezel un-clicked until Step 10.",
            ],
            "cmd": "",
            "watchout": "Insert 05d and 06_camera_ring before the camera and the main display cover them. Plug each ribbon into its display or camera before you screw that part down. Use M2×3 in the 4 camera bosses and M2.5×4 on the memory display: longer screws bottom out. The camera screw length comes from the CAD and has not been checked on a printed lid yet.",
            "pass_check": "Rear camera ring sits concentric and the 05d window is flush; the 4 display screws sit flush in the lid back; all 3 ribbons reach the hinge trough without a twist.",
        },
        {
            "num": "10",
            "phase": "p2",
            "title": "Click Hinge, Ribbon Lay-In & Snap Closure",
            "time": "14 min",
            "tools": "PH0 + PH1 drivers (round shaft ≥40 mm for bottom screws), two-part epoxy (metal-filled or 5-min), petroleum jelly, cloth tape",
            "summary": "Dry-fit the click cartridge in 07b and the right 07a knuckle (0° or 90° from the coupon dial), pot both grooved sockets in two-part epoxy with petroleum jelly protecting the spinning seam, seat both 4.5 mm tenons into the tub mortises with 2× M2.5×6, latch the ribbons at the Pi, cap them with 07c at 172°, check config.txt, snap shut and drive the 8 corner screws.",
            "step_parts": [
                {"kind": "part", "qty": "1 set", "name": "07b + 07a + 07c", "sub": "PLA solid · epoxy-potted sockets", "color": "#3D2B24", "warn": True},
                {"kind": "part", "qty": "1×", "name": "Click Cartridge + Sleeve", "sub": "+ two-part epoxy + seam jelly", "color": "#94A3B8"},
                {"kind": "screw", "qty": "12×", "name": "M2.5 × 6 mm", "sub": "2 07b + 2 07a + 4 lid + 4 tub", "color": "#2563EB", "mm": 6, "m_dia": 2.5, "head": "pan"},
                {"kind": "screw", "qty": "2×", "name": "M2 × 5 mm", "sub": "07c Ribbon Cap (at 172°)", "color": "#475569", "mm": 5, "m_dia": 2.0, "head": "pan"},
            ],
            "grab": [
                "Plate 3 prints (PLA, 100% solid): 07b_hinge_lid_barrel, 07a_hinge_knuckle_left, the right knuckle the hinge coupon dial picked (dial ≈0°/180° → 07a_hinge_knuckle_right_0deg, ≈90°/270° → _90deg), 07c_hinge_ribbon_cap",
                "Hinge kit (click cartridge with double-D key block + Ø6.5 × 4.4 mm split steel sleeve), metal-filled two-part epoxy or 5-minute epoxy, petroleum jelly, 2× 40 × 12 mm cloth tape strips",
                "Screws: 12× M2.5×6 (2 for 07b -> lid, 2 for 07a -> tub [up to M2.5×8 fits], 4 lid bezel corners, 4 tub floor corners), 2× M2×5 (07c cap)",
            ],
            "img": "step_10.png",
            "img2": diagram("hinge_ribbon_routing"),
            "img_alt": "Step 10: epoxy-potted click hinge in 07b + 07a tenons into tub mortises, ribbon lay-in, 07c cap at 172 deg and snap closure",
            "pin_group": "",
            "card": hinge_callout_html() + config_card(),
            "actions": [
                f"<strong>Dry-fit first:</strong> pick the right <code>07a</code> knuckle from the hinge coupon dial (<code>0°/180°</code> → <code>_0deg</code> V-notch, <code>90°/270°</code> → <code>_90deg</code> smooth), slide the cartridge into <code>07b</code> against its built-in <code>8.98 mm</code> stop, fit the right <code>07a</code>, and confirm the lid closes flat.",
                f"<strong>Pot in two-part epoxy:</strong> wipe a thin film of petroleum jelly around the moving seam between the barrel and key block, fill the 4 shear-key grooves in both <code>07b</code> and the right <code>07a</code> with metal-filled two-part epoxy (or 5-minute epoxy), press home until excess bleeds out the outer vent, wipe clean and cure (15–24 h metal-filled; ≥1 h / overnight 5-min). Bolt <code>07b</code> to the lid ({sp('2× M2.5×6')}), dry-press the split sleeve + left <code>07a</code>, drop both <code>4.5 mm</code> square tenons straight into the tub mortises, and bolt both knuckles to the tub ({sp('2× M2.5×6')}; <code>M2.5×8</code> also fits).",
                f"Lay the display ribbon ({RT['dsi_lane']} lane) and the camera ribbon with the 12-pin FFC under it ({RT['csi_lane']} lane) into the open trough. Latch the <strong>display ribbon → <code>{RT['dsi_port']}</code></strong> and the <strong>camera ribbon → <code>{RT['csi_port']}</code></strong> on the Pi, and the 12-pin FFC into the Base Adapter. Bridge the loop with 2 cloth tape strips, swing <code>0°–172°</code> 5× (nothing may tug at either end), and screw <code>07c</code> on at <code>172°</code> ({sp('2× M2×5')}).",
                f"Press the four power sockets (pins 2, 4, 6, 9) fully home; a dab of hot glue on their housings keeps them seated. Check the <code>config.txt</code> lines below, then snap <code>04_lid_front_bezel</code> &amp; <code>02_upper_control_deck</code> flush and drive the corner screws ({sp('4× M2.5×6')} in the lid, {sp('4× M2.5×6')} up through the 37.9 mm tub floor counterbores with a round-shaft PH0/PH1 driver ≥40 mm long).",
            ],
            "cmd": CASE_CFG,
            "watchout": "Protect the spinning cartridge seam with petroleum jelly before potting in epoxy, and let the epoxy fully cure before cycling the hinge. Open the lid to its 172° stop to drive the two M2×5 screws of 07c. The deeper 40.1 mm tub, under-battery vault, entries-up WAGO rail, GPS card slot, 4.5 mm tenon mortises and epoxy-potted 172° hinge are checked in CAD and have not been test-fitted yet.",
            "pass_check": "The hinge clicks cleanly through 0°–172° and closes flat; the knuckles sit rigid in their mortises; seams sit flush; the slide switch boots the GemmaDex on battery.",
        },
        # =====================================================================
        # PHASE 3: REFERENCE — 3D PRINT PLATES & BENCH SETUP
        # =====================================================================
        {
            "num": "11",
            "phase": "p3",
            "title": "Print Plates 1 (Terracotta) & 2 (Creme)",
            "time": "Reference",
            "tools": "PrusaSlicer · 0.20mm STRUCTURAL · 4 walls · 20% gyroid · no supports",
            "summary": "PrusaSlicer projects and settings for Plate 1 (Terracotta outer shells) and Plate 2 (Creme inner faceplates). Print the camera fit coupon first.",
            "step_parts": [
                {"kind": "part", "qty": f"{len(P1['parts'])}×", "name": "Plate 1: Terracotta", "sub": "01_tub, 03_lid, 06_camera_ring, 05e/05n/05m", "color": P1["hex"]},
                {"kind": "part", "qty": f"{len(P2['parts'])}×", "name": "Plate 2: Creme", "sub": "02_deck (plain PLA), 04_bezel, 08b, 05k, 05d", "color": P2["hex"]},
            ],
            "grab": [
                f"Plate 1: {P1['file']} · {P1['spool']} ({P1['est']})",
                f"Plate 2: {P2['file']} · {P2['spool']} ({P2['est']})",
                "0.20mm STRUCTURAL · 4 perimeters · 20% gyroid · supports: none · 3 mm brims on the small parts (already set in the 3MF)",
            ],
            "img": "step_11.png",
            "img_alt": "Step 11 reference: print Plate 1 (Terracotta) and Plate 2 (Creme)",
            "pin_group": "",
            "quick_html": p12_dl,
            "card": coupon_card() + plate_card(P1) + plate_card(
                P2,
                extra_note=(
                    "<div class='mini-note'><strong><code>08b</code> is already split into 4 objects in the project.</strong> Slicing the STL yourself? Right-click "
                    "<code>08b_bumper_pedestals_x4</code> → <code>Split → To objects</code>, then arrange. "
                    "Use plain non-metallic PLA on <code>02_upper_control_deck</code> for full GPS signal.</div>"
                ),
            ),
            "actions": [
                "<strong>Plate 1 (Terracotta):</strong> prints <code>01_bottom_tub_shell</code>, <code>03_lid_back_shell</code>, <code>06_camera_ring</code> (legs down, 3 mm brim), the <code>05e</code>/<code>05n</code> pill and the <code>05m</code> clamp with no supports.",
                "<strong>Plate 2 (Creme):</strong> prints <code>02_upper_control_deck</code> (plain PLA for GPS), <code>04_lid_front_bezel</code>, <code>08b</code> pedestals (already 4 objects in the project), the <code>05k</code> Light Gem diffuser and the <code>05d</code> rear LED window.",
            ],
            "cmd": "",
            "watchout": "Avoid carbon-fiber or metallic-flake PLA on 02_upper_control_deck so satellite signals reach the internal GPS patch.",
            "pass_check": "Outer shells and inner bezels print cleanly with crisp 1.35 mm snap-fit tongues.",
        },
        {
            "num": "12",
            "phase": "p3",
            "title": "Print Plates 3 (Hinge Set) & 4 (D-Pad + Cradles)",
            "time": "Reference",
            "tools": "PrusaSlicer · Plate 3: 6 walls, 100% solid, 5 mm brim on 07b",
            "summary": "PrusaSlicer projects and settings for Plate 3 (the 100% solid hinge set, including both right-knuckle clock angles) and Plate 4 (Charcoal D-pad and the hidden switch cradles). Print the hinge fit coupon first to pick the right knuckle.",
            "step_parts": [
                {"kind": "part", "qty": f"{len(P3['parts'])}×", "name": "Plate 3: Hinge Set", "sub": "100% solid · 5 mm brim on 07b", "color": P3["hex"], "warn": True},
                {"kind": "part", "qty": f"{len(P4['parts'])}×", "name": "Plate 4: Charcoal", "sub": "05a D-pad + 05i/05j/05s/05p", "color": P4["hex"]},
            ],
            "grab": [
                f"Plate 3: {P3['file']} · {P3['spool']} ({P3['est']}) · PLA (not PETG), 6 perimeters, 100% rectilinear infill",
                f"Plate 4: {P4['file']} · {P4['spool']} ({P4['est']})",
                "Hinge fit coupon (coupon_hinge.3mf, ~27 min): tests epoxy-potting clearance (+25/+35/+45 pockets, D/E/F sockets) and reads the closed detent on its clocking dial (≈0°/180° → 0° knuckle; ≈90°/270° → 90° knuckle)",
            ],
            "img": "step_12.png",
            "img_alt": "Step 12 reference: print Plate 3 (hinge set) and Plate 4 (Charcoal D-pad and cradles)",
            "pin_group": "",
            "quick_html": p34_dl,
            "card": hinge_callout_html() + plate_card(P3) + plate_card(P4) + skip_card(),
            "actions": [
                "<strong>Plate 3 (hinge set, Espresso PLA — not PETG):</strong> <code>07b_hinge_lid_barrel</code> stands upright with a <code>5 mm</code> outer brim; <code>07a</code> left knuckle, both right knuckles (<code>0°</code> V-notch and <code>90°</code> smooth) and <code>07c</code> (3 mm brim) print 100% solid with 6 perimeters. Both <code>07b</code> and right <code>07a</code> carry 4 axial shear-key grooves + outer vent for epoxy potting, and each knuckle has a <code>4.5 mm</code> square tenon underneath for its tub mortise.",
                "<strong>Plate 4 (Charcoal):</strong> prints <code>05a_dpad</code> flat on its anti-lift skirt, engraved arrows up, plus the hidden <code>05i</code>/<code>05j</code> switch cradles, <code>05s</code> shims and <code>05p</code> mic retainer.",
            ],
            "cmd": "",
            "watchout": "Print Plate 3 in PLA (not PETG) and keep the 5 mm outer brim on 07b_hinge_lid_barrel so the 69.5 mm upright barrel stays steady.",
            "pass_check": "The 07b bore and 4 shear-key grooves are clean once the brim peels off; both right knuckles and their 4.5 mm tenons are crisp; the 05a D-pad skirt sits flat.",
        },
        {
            "num": "13",
            "phase": "p3",
            "title": "Pi 5, Active Cooler, microSD & Samsung FIT Plus",
            "time": "Reference",
            "tools": "Hand-press cooler clips",
            "summary": "Reference for clipping the Active Cooler flat, seating the microSD card, and placing Samsung FIT Plus in the middle blue USB 3.0 stack.",
            "step_parts": [
                {"kind": "part", "qty": "1×", "name": "Raspberry Pi 5", "sub": "8 GB / 16 GB board", "color": "#1F5E3B"},
                {"kind": "part", "qty": "1×", "name": "Active Cooler", "sub": "Spring pins + 4-pin fan", "color": "#CBD5E1"},
                {"kind": "part", "qty": "1×", "name": "microSD + FIT Plus", "sub": "OS card + middle USB 3.0", "color": "#2563EB"},
            ],
            "grab": [
                "Raspberry Pi 5 + Official Active Cooler + flashed microSD card (128 GB A2 recommended) + optional Samsung FIT Plus nano-USB drive (a 128 GB microSD card can hold everything on its own; see docs/POWER.md, section 7)",
            ],
            "img": "step_13.png",
            "img_alt": "Step 13 Reference: Raspberry Pi 5 + Active Cooler + microSD + Samsung FIT Plus Orientation",
            "pin_group": "",
            "card": "",
            "actions": [
                "Peel thermal pads, press both Active Cooler push-pins through the Pi 5 holes until they click, and connect the <code>FAN</code> header.",
                "Slide the OS microSD under the left edge (contacts up). If you use the optional USB drive, seat <code>Samsung FIT Plus</code> in the lower <strong>middle blue USB 3.0</strong> port.",
            ],
            "cmd": "uname -a && vcgencmd measure_temp && lsblk",
            "watchout": "Place Samsung FIT Plus in the middle blue USB 3.0 stack so it clears the curved North-East shell wall.",
            "pass_check": "Cooler clips sit flat; Pi 5 boots over Wi-Fi and, if you fitted one, lists the USB drive in lsblk.",
        },
        {
            "num": "14",
            "phase": "p3",
            "title": "Waveshare 3.5\" & Camera Module 3 ZIF Key",
            "time": "Reference",
            "tools": "Fingernails on ZIF latches (power off)",
            "summary": "Reference for which way each ribbon end faces (Pi 5 narrow 22-pin ends, display and camera wide 15-pin ends) and which Pi slot each ribbon uses, on the bench and in the case.",
            "step_parts": [
                {"kind": "part", "qty": "1×", "name": "Waveshare 3.5\" DSI", "sub": "300 mm DISPLAY FPC", "color": "#1E2229"},
                {"kind": "part", "qty": "1×", "name": "Camera Module 3", "sub": "300 mm CAMERA FPC", "color": "#1F5E3B"},
            ],
            "grab": [
                "Waveshare 3.5\" DSI touchscreen + Pi Camera Module 3 + 22-pin-to-15-pin MIPI FPC cables",
            ],
            "img": "step_14.png",
            "img2": diagram("pi5_ribbons"),
            "img_alt": "Step 14 Reference: ZIF Latch Contact Orientation at Pi 5 (22-Pin) vs Camera/Screen (15-Pin)",
            "pin_group": "",
            "card": config_card(),
            "actions": [
                f"<strong>Pi 5 (22-pin narrow ends, power off):</strong> lift the latch bar 1.5 mm. Plug the <strong>300 mm DISPLAY</strong> ribbon into {port_words(RT['dsi_port'])} and the <strong>300 mm CAMERA</strong> ribbon into {port_words(RT['csi_port'])}. On both, the <strong>gold contacts face the Ethernet jack</strong>. Press the bar down.",
                "<strong>Waveshare 3.5\" (wide 15-pin end):</strong> flip the dark latch up 90°, slide the ribbon in with its <strong>contacts facing up, away from the display's circuit board</strong>, and press the latch flat.",
                "<strong>Camera Module 3 (wide 15-pin end, the opposite way round):</strong> pull the black bar out 1.5 mm, slide the ribbon in with its <strong>contacts facing down toward the green board</strong>, and push the bar in.",
            ],
            "cmd": "rpicam-hello --list-cameras\nwlr-randr    # Wayland desktop; on an X11 desktop use: DISPLAY=:0 xrandr --query",
            "watchout": "Check the printed label DISPLAY vs CAMERA on each ribbon: their pinouts differ. The display and the camera take their ribbons opposite ways round.",
            "pass_check": "rpicam-hello lists imx708 and the 3.5\" touchscreen responds.",
        },
    ]
