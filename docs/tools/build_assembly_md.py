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
"""Generate docs/assembly/README.md (the step-by-step assembly manual) from guide_steps.build_steps().

    python3 docs/tools/build_assembly_md.py            # writes docs/assembly/README.md
    python3 docs/tools/build_assembly_md.py --check    # exit 1 if the committed README.md is out of date

The step data keeps a little inline HTML (<code>, <strong>, color pills, tables) so it can also drive an HTML
guide; this script converts it to GitHub-flavored Markdown. Stdlib only.
"""
import html
import os
import re
import sys
from html.parser import HTMLParser

TOOLS_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, TOOLS_DIR)
import guide_steps as G  # noqa: E402
import site_config as S  # noqa: E402

OUT_PATH = os.path.join(S.ASSEMBLY_DIR, "README.md")


# ---------------------------------------------------------------------------
# Inline HTML -> Markdown
# ---------------------------------------------------------------------------
def md_inline(s):
    """Convert the inline HTML used in guide_steps strings to Markdown (pills and chips become plain text)."""
    s = s or ""
    s = re.sub(r"<span class='p-pill'>(.*?)</span>", r"<code>\1</code>", s, flags=re.S)       # Pi pin pills
    s = re.sub(r"<span class='s-pill(?: warn)?'>(.*?)</span>", r"<strong>\1</strong>", s, flags=re.S)  # screw pills
    s = re.sub(r"<br\s*/?>", " ", s)
    s = re.sub(r"<code>(.*?)</code>", lambda m: "`" + html.unescape(re.sub(r"<[^>]+>", "", m.group(1))) + "`", s, flags=re.S)
    s = re.sub(r"<(strong|b)>(.*?)</\1>", r"**\2**", s, flags=re.S)
    s = re.sub(r"<(em|i)>(.*?)</\1>", r"*\2*", s, flags=re.S)
    s = re.sub(r"<[^>]+>", "", s)  # color pills, pin pills, screw pills, small, a ...
    s = html.unescape(s)
    s = s.replace("**`", "**`").replace("`**", "`**")
    return re.sub(r"[ \t]+", " ", s).strip()


BR = "\u2063BR\u2063"  # survives md_inline(); becomes <br> inside table cells


class _CardParser(HTMLParser):
    """Turns a step's reference card (tables, notes, bullet lists) into Markdown blocks."""

    def __init__(self):
        super().__init__(convert_charrefs=False)
        self.blocks = []
        self.table = None
        self.row = None
        self.cell = None
        self.list = None
        self.item = None
        self.text = []
        self.skip = 0

    def _buf(self):
        if self.cell is not None:
            return self.cell
        if self.item is not None:
            return self.item
        return self.text

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "summary":
            self.skip += 1
        elif tag == "table":
            self._flush_text()
            self.table = []
        elif tag == "tr" and self.table is not None:
            self.row = []
        elif tag in ("td", "th") and self.row is not None:
            self.cell = []
        elif tag in ("ul", "ol"):
            self._flush_text()
            self.list = []
        elif tag == "li" and self.list is not None:
            self.item = []
        elif tag in ("code", "strong", "b", "em", "i"):
            self._buf().append(f"<{tag}>")
        elif tag == "br":
            self._buf().append(BR if self.cell is not None else " ")
        elif tag == "div" and self.cell is None and self.item is None:
            cls = a.get("class", "")
            self._flush_text()
            if "mini-h" in cls or "hinge-title" in cls or "answer-q" in cls:
                self.text.append("<strong>")
                self._close_heading = True

    def handle_endtag(self, tag):
        if tag == "summary":
            self.skip -= 1
        elif tag in ("td", "th") and self.cell is not None:
            self.row.append(md_inline("".join(self.cell)).replace("|", "\\|").replace(BR, "<br>"))
            self.cell = None
        elif tag == "tr" and self.row is not None:
            if self.row:
                self.table.append(self.row)
            self.row = None
        elif tag == "table" and self.table is not None:
            if self.table:
                w = max(len(r) for r in self.table)
                rows = [r + [""] * (w - len(r)) for r in self.table]
                out = ["| " + " | ".join(rows[0]) + " |", "|" + "---|" * w]
                out += ["| " + " | ".join(r) + " |" for r in rows[1:]]
                self.blocks.append("\n".join(out))
            self.table = None
        elif tag == "li" and self.item is not None:
            self.list.append("- " + md_inline("".join(self.item)))
            self.item = None
        elif tag in ("ul", "ol") and self.list is not None:
            if self.list:
                self.blocks.append("\n".join(self.list))
            self.list = None
        elif tag in ("code", "strong", "b", "em", "i"):
            self._buf().append(f"</{tag}>")
        elif tag == "div" and self.cell is None and self.item is None:
            if getattr(self, "_close_heading", False):
                self.text.append("</strong>")
                self._close_heading = False
            self._flush_text()

    def handle_data(self, data):
        if not self.skip:
            self._buf().append(data.replace("<", "&lt;"))

    def handle_entityref(self, name):
        self._buf().append(f"&{name};")

    def handle_charref(self, name):
        self._buf().append(f"&#{name};")

    def _flush_text(self):
        t = md_inline("".join(self.text))
        if t:
            self.blocks.append(t)
        self.text = []

    def result(self):
        self._flush_text()
        return self.blocks


def md_card(card_html):
    if not card_html:
        return []
    p = _CardParser()
    p.feed(card_html)
    p.close()
    return p.result()


# ---------------------------------------------------------------------------
# Page
# ---------------------------------------------------------------------------
INTRO = """<!-- Generated by docs/tools/build_assembly_md.py from docs/tools/guide_steps.py. Edit those, not this file. -->

# GemmaDex assembly manual

This step-by-step visual manual takes you from a bag of parts to a working GemmaDex: a one-handed, flip-open
field guide built around a Raspberry Pi 5, a 3.5-inch DSI touchscreen (the **main display**), a 2.7-inch Sharp
Memory LCD (the **memory display**), a Camera Module 3, a microphone, a speaker, GPS and a 3-cell battery pack.

The order is **soldering first**: you wire and bench-test every electronic part on the Raspberry Pi 5 while the
shells print, then pack everything into the printed case. Steps 11–14 are reference sheets you can use at any time.

Every step has one picture sheet (`step_NN.png`, 2400 × 1500 px; click it to zoom) plus the same instructions as text.
A 24-page printable booklet edition is also included: **[gemmadex_assembly_manual.pdf](gemmadex_assembly_manual.pdf)**.

## Before you start

1. **Print first.** Follow [the printing guide](../printing/README.md): four PrusaSlicer plates (about 14.5 hours
   total) plus two quick fit coupons. Start the shells (Plates 1 and 2, about 12.5 hours) before you pick up the
   soldering iron.
2. **Pick your hinge knuckle.** The hinge set on Plate 3 (PLA, 100% solid) includes two right knuckles,
   `07a_hinge_knuckle_right_0deg` (V-notch underneath) and `07a_hinge_knuckle_right_90deg` (smooth). Print the hinge
   fit coupon and read its clocking dial at the closed detent: about 0° (or 180°) means the 0° knuckle, about 90° (or
   270°) means the 90° knuckle (see [the printing guide](../printing/README.md#hinge-fit-coupon)). In Step 10 you
   confirm the choice with a dry fit before potting the sockets in two-part epoxy: the lid must close flat.
3. **Get the parts.** The purchasing list is [hardware/BOM.csv](../../hardware/BOM.csv) and the screw schedule is
   [hardware/FASTENERS.md](../../hardware/FASTENERS.md). All 53 screws are M2 or M2.5. 49 of them thread straight
   into printed bosses (no heat-set inserts); the 4 main-display screws go into the display's own metal standoffs.
   The Light Gem (Step 04) and the GPS (Step 05) are optional.
4. **Prepare the Pi before the bench test.** Step 13 shows the Active Cooler, the microSD card and the optional USB
   drive (a 128 GB A2 microSD card can hold everything on its own).
   Install the software as described in [software/README.md](../../software/README.md) before Step 07.
5. **Keep the wiring references open.** [The schematics overview](../schematics/README.md) and the 40-pin table in
   [WIRING.md](../schematics/WIRING.md) list every connection shown on the step sheets.

> [!NOTE]
> **What has and has not been test-fitted.** The printed parts built so far are an earlier revision of this case.
> The current deeper 40.1 mm tub, its 7.05 mm under-battery wire vault, the entries-up South WAGO rail, the West-wall
> GPS card slot and deck roof pocket, the vent slots, the 4-screw switch cradles, the 4.5 mm hinge tenon mortises,
> the epoxy-potted 172° hinge, the M2 × 3 camera screws and the ribbon layout (display left, camera right, nothing
> crossed) are checked in CAD only. The steps say so where it matters. If something binds, trim the plastic and tell us.

> [!NOTE]
> **Colours in the pictures are examples.** The step sheets show the action-button caps as red (east), blue (south),
> yellow (north) and black (west), and wires in suggested colours. Use any colours you like: the buttons are named
> by position (north, east, south, west) and every wire by the pin it goes to.

### Tools

Temperature-controlled soldering iron and rosin-core solder, flush cutters, wire strippers (18–30 AWG), a crimp
tool for the 2.54 mm header sockets, multimeter with continuity beep and DC volts, tweezers, PH0 and PH1
screwdrivers (including a round-shaft driver at least 40 mm long for the deep bottom-tub corner screws), a fine-tip
marker, cloth tape, double-sided foam tape, a hot glue gun, two-part epoxy (metal-filled two-part epoxy or 5-minute
epoxy) plus petroleum jelly for the hinge seam, and a computer with PrusaSlicer.

## Safety

> [!WARNING]
> **Lithium-ion battery.** The 3-cell 18650 pack stores a lot of energy. Do not puncture, crush, bend or
> short-circuit it. Keep its factory JST lead unless you follow the advanced battery-lead option in
> [docs/POWER.md](../POWER.md#3-battery-side-current-and-the-jst-ph-plug). Keep it unplugged while you solder, plug
> it in only for the meter checks and bench tests the steps ask for, and charge it only through the #4755 USB-C
> charger board. Do not charge it unattended, near flammable material, or if it is swollen, hot or damaged.
> Recycle damaged cells; do not put them in the trash.

> [!IMPORTANT]
> **Read [docs/POWER.md](../POWER.md) before Step 06.** The Pi 5 browns out if its 5 V rail sags, and the margins are
> thin. Use a Pololu U3V70A boost set to 5.15 V (the drawings show the fixed 5 V U3V70F5, which has the same board
> and pinout but can come out as low as 4.80 V), wire both 5 V pins and both power grounds, and run
> `configure_pi_boot.sh` so the Pi allows its full USB current. GemmaDex won't boot from USB-C with a flat or missing
> battery: charge it first.

> [!CAUTION]
> **Short circuits and wrong voltages destroy parts.** Switch the power off before you plug or unplug anything on
> the 40-pin header or a ribbon connector. The 3.3 V parts (memory display, microphone, GPS) go only to Pi pins 1
> and 17, never to the 5 V rail. Sight down both header rows before you switch on: one socket shifted by one pin can
> connect 5 V to 3.3 V. Never plug a wall supply into the Pi 5's own USB-C port once the boost converter feeds pins
> 2 and 4; charge only through the #4755 board.

- **Soldering.** Work in a ventilated area, use a stand for the iron, wear eye protection, and wash your hands after
  handling solder. Solder wires to the switches and boards on your mat, not inside the printed parts, so the hot iron
  never touches the PLA.
- **Static.** Touch something grounded before you handle the Pi 5, the displays or the camera, and hold boards by
  their edges.
- **Ribbon cables.** ZIF latches are fragile: lift the latch bar, slide the ribbon in without force, and press the
  bar down. Never pull a ribbon out with the latch closed.
- **Two-part epoxy.** Work in a ventilated area, wipe petroleum jelly onto the moving hinge seam so epoxy cannot bridge it, and let the epoxy cure fully before cycling the hinge.

For how to use the finished device safely, see [docs/SAFETY.md](../SAFETY.md).

"""


def phase_table():
    rows = ["| Phase | Steps | What you do |", "|---|---|---|"]
    for p in G.PHASES:
        rows.append(f"| {p['n']} · {p['label']} | {p['when']} | {md_inline(p['blurb'])} |")
    return "\n".join(rows)


def step_anchor(st):
    return f"step-{st['num']}"


def render_step(st):
    out = [f'<a id="{step_anchor(st)}"></a>', f"## Step {st['num']} · {md_inline(st['title'])}", ""]
    out.append(f"**Time:** {md_inline(st['time'])} · **Tools:** {md_inline(st['tools'])}")
    out += ["", md_inline(st["summary"]), ""]
    out += [f"![Step {st['num']}: {md_inline(st.get('img_alt', st['title'])).split(': ', 1)[-1]}]({st['img']})", ""]
    if st.get("grab"):
        out.append("**What you need**")
        out.append("")
        out += [f"- {md_inline(g)}" for g in st["grab"]]
        out.append("")
    if st.get("actions"):
        out.append("**Do this**")
        out.append("")
        out += [f"{i}. {md_inline(a)}" for i, a in enumerate(st["actions"], 1)]
        out.append("")
    if st.get("cmd"):
        out += ["```bash", st["cmd"], "```", ""]
    if st.get("watchout"):
        out += ["> [!WARNING]", f"> {md_inline(st['watchout'])}", ""]
    if st.get("pass_check"):
        out += [f"**Check:** {md_inline(st['pass_check'])}", ""]
    if st["num"] in ("11", "12"):
        out += plate_lists(st["num"])
    else:
        card = md_card(st.get("card", ""))
        if card:
            out += ["<details>", "<summary>Reference tables for this step</summary>", ""]
            for b in card:
                out += [b, ""]
            out += ["</details>", ""]
    extra = [st[k] for k in ("img2", "img3") if st.get(k)]
    if extra:
        links = " · ".join(f"[{os.path.splitext(os.path.basename(x))[0].replace('_', ' ')}]({x})" for x in extra)
        out += [f"See also: {links}", ""]
    out += ["[Back to the step list](#steps)", ""]
    return "\n".join(out)


def plate_lists(num):
    plates = S.plates()[:2] if num == "11" else S.plates()[2:]
    out = []
    for p in plates:
        out.append(f"**Plate {p['n']} · {p['name']}** ([{os.path.basename(p['file'])}](../../{p['file']}), {p['spool']}, {p['est']})")
        out.append("")
        for code, label, note in p["parts"]:
            brim = p.get("brim", {}).get(code)
            extra = "; ".join(x for x in (note, f"{brim} mm brim" if brim and "brim" not in note else "") if x)
            out.append(f"- `{code}`: {label}" + (f" ({extra})" if extra else ""))
        out.append("")
    if num == "12":
        out.append("Optional and alternate STLs in `hardware/stl/optional/` are not on any plate: "
                   + ", ".join(f"`{c}`" for c, _w in G.SKIP_STLS) + ".")
        out.append("")
    return out


def build():
    steps = G.build_steps()
    parts = [INTRO, '<a id="steps"></a>', "## Steps", "", phase_table(), ""]
    for p in G.PHASES:
        parts.append(f"**Phase {p['n']} · {p['label']}**")
        parts.append("")
        for st in steps:
            if st["phase"] == p["id"]:
                parts.append(f"- [Step {st['num']} · {md_inline(st['title'])}](#{step_anchor(st)}) ({md_inline(st['time'])})")
        parts.append("")
    for st in steps:
        parts.append(render_step(st))
    text = "\n".join(parts).rstrip() + "\n"
    return re.sub(r"\n{3,}", "\n\n", text)


def main():
    text = build()
    if "--check" in sys.argv:
        cur = open(OUT_PATH, encoding="utf-8").read() if os.path.exists(OUT_PATH) else ""
        if cur != text:
            print(f"{S.rel(OUT_PATH)} is out of date: run python3 docs/tools/build_assembly_md.py")
            return 1
        print(f"{S.rel(OUT_PATH)} is up to date")
        return 0
    os.makedirs(os.path.dirname(OUT_PATH), exist_ok=True)
    with open(OUT_PATH, "w", encoding="utf-8") as f:
        f.write(text)
    print(f"wrote {S.rel(OUT_PATH)} ({len(text.splitlines())} lines)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
