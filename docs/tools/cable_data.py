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
Single source of truth for the cable numbers used by the assembly step sheets and diagrams.

Starts from the hand-written cable template in `docs/tools/project_data.json` -> `cables`
(names, colors, lanes, 2D routing geometry) and overrides every NUMBER with the CAD routing engine's
export `docs/tools/cable_lengths.json` (written by hardware/cad/cable_routing.py), so the docs always
match the CAD 1:1. Last, `wire_overrides_mm` from project_data.json is applied (hand override of any
wire cut length, by wire id). Set GD_CAD_JSON to read a different export.

The 2D ribbon polylines, fold badges, slack bays, hinge lanes and converter boxes used by the cable
map / lid ribbon folding diagrams are derived from the CAD `events` (3D way-points) whenever the export
has them (`_geometry_from_events`), so a re-routed ribbon redraws itself.

load() returns a dict with keys: ribbons, wires, geometry, routing, base_gnd_pin, cad_synced (+ status, source).
"""
import copy
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import site_config as S  # noqa: E402


def _cad_json_path():
    return os.environ.get("GD_CAD_JSON") or S.CABLE_LENGTHS_PATH


CAD_JSON = _cad_json_path()
OPEN_DECK_MM = 60.0   # deck <-> tub runs: closed routed length + 60 mm so the deck can hinge open beside the tub


def _apply_overrides(cab):
    ov = S.DATA.get("wire_overrides_mm") or {}
    for w in cab["wires"]:
        if w["id"] in ov:
            w["mm"] = int(ov[w["id"]])
            w["overridden"] = True
    return cab


def load():
    cab = _load()
    return _apply_overrides(cab)


def _load():
    cab = copy.deepcopy(S.DATA["cables"])
    cab["cad_synced"] = False
    if not os.path.exists(CAD_JSON):
        _routing_words(cab)
        return cab
    with open(CAD_JSON, encoding="utf-8") as f:
        cad = json.load(f)
    rib = {r["id"]: r for r in cab["ribbons"]}
    for cid, rid in (("DSI", "dsi"), ("CSI", "csi"), ("FFC", "ffc")):
        c = cad.get("ribbons", {}).get(cid)
        if not c:
            continue
        r = rib[rid]
        r["stock_mm"] = int(round(c["stock_mm"]))
        r["routed_mm"] = int(round(c["routed_worst_case_mm"]))
        lid, base = c["lid_fixed_mm"], c["base_fixed_mm"]
        loop = c["routed_worst_case_mm"] - lid - base
        labels = [p[0] for p in r["path"]]
        r["path"] = [[labels[0], int(round(lid))], [labels[1], int(round(loop))], [labels[2], int(round(base))]]
        n, leg = c.get("pleat_legs"), c.get("pleat_leg_mm")
        # The lid has no ribbon guides. The CAD still models a nominal path, but the builder folds nothing.
        if n:
            r["slack_where"] = "spare length lies loose " + ("next to the lid adapter" if rid == "ffc" else "in the lid")
        r["min_static_bend_r_mm"] = c.get("min_static_bend_r_mm")
        r["min_hinge_loop_bend_r_mm"] = c.get("min_hinge_loop_bend_r_mm")
        r["folds_45deg"] = c.get("folds_45deg")
        r["loop_breathing_mm"] = c.get("loop_breathing_mm")
    wir = {w["id"]: w for w in cab["wires"]}
    for cid, wid in (("MIC", "mic"), ("SHARP", "sharp"), ("BASE_GPIO", "baseconv")):
        c = cad.get("wires", {}).get(cid)
        if c:
            wir[wid]["mm"] = int(round(c["cut_length_mm"]))
            wir[wid]["count"] = int(c["conductors"])
            wir[wid]["routed_max_mm"] = round(c["routed_max_mm"])
    _wires_from_cad(cab, cad)
    _geometry_from_events(cab, cad)
    cab["cad_synced"] = True
    _routing_words(cab, cad)
    return cab


def _routing_words(cab, cad=None):
    """Plain-language routing facts (lane side, Pi port, screen connector side) derived from the CAD data,
    so guide + diagram text follows a lane/port swap without hand edits."""
    g = cab["geometry"]
    lanes = g["hinge_lanes"]
    side = {rid: ("left" if (lanes[rid][0] + lanes[rid][1]) / 2 < 0 else "right") for rid in ("dsi", "csi")}
    fc = (lanes["ffc"][0] + lanes["ffc"][1]) / 2
    under = next((rid for rid in ("dsi", "csi") if lanes[rid][0] <= fc <= lanes[rid][1]), "csi")
    port = {"dsi": "CAM/DISP 0", "csi": "CAM/DISP 1"}
    conn = "left"
    if cad:
        for cid, rid in (("DSI", "dsi"), ("CSI", "csi")):
            lab = (cad.get("ribbons", {}).get(cid) or {}).get("label", "")
            if "CAM/DISP 1" in lab:
                port[rid] = "CAM/DISP 1"
            elif "CAM/DISP 0" in lab:
                port[rid] = "CAM/DISP 0"
        lab = (cad.get("ribbons", {}).get("DSI") or {}).get("label", "")
        if "+X" in lab:
            conn = "right"
    rib = {r["id"]: r for r in cab["ribbons"]}
    for rid in ("dsi", "csi"):
        rib[rid]["to"] = f"Pi 5 {port[rid]} (22-pin)"
        start = "display connector" if rid == "dsi" else "camera connector"
        if len(rib[rid].get("path", [])) == 3:
            rib[rid]["path"][0][0] = f"Lid: {start} → {side[rid]} hinge lane (loose, no folding)"
            rib[rid]["path"][2][0] = f"Base: hinge → over the GPIO / USB tops → Pi {port[rid]}"
    for rid in ("dsi", "csi", "ffc"):
        lo, hi = lanes[rid]
        nm = {"dsi": side["dsi"], "csi": side["csi"], "ffc": f"inner, under the {under.upper()}"}[rid]
        rib[rid]["lane"] = f"Hinge {nm} lane (X {lo:+.1f}..{hi:+.1f})"
    rib["dsi"]["from"] = "Waveshare 3.5\" 15-pin (" + ("RIGHT edge seen from the back · lid East" if conn == "right" else "LEFT / -X side") + ")"
    cab["routing"] = {
        "dsi_lane": side["dsi"], "csi_lane": side["csi"], "ffc_under": under.upper(),
        "dsi_port": port["dsi"], "csi_port": port["csi"],
        "dsi_overlay": "dsi1" if port["dsi"] == "CAM/DISP 1" else "dsi0",
        "screen_conn_side": conn,  # as you look at the screen face (open device): +X = right
        "swapped_vs_bench": False,  # one set of slots and one config from bench to closed case
    }


def _up5(mm):
    return int(-(-mm // 5) * 5)


def _wires_from_cad(cab, cad):
    """Tub-only power runs use the CAD cut length; deck<->tub runs use max(CAD cut, routed + 60 mm open-deck
    loop[, the hand length when the CAD bundle is not the exact same run]). Lid-only runs use the CAD cut."""
    cw = cad.get("wires", {})
    if "BASE_WAGO5V_To_Pi5_Pin2" not in cw:
        return
    hand = {w["id"]: w for w in cab["wires"]}

    def cut(k):
        return int(round(cw[k]["cut_length_mm"]))

    def deck(k, hand_mm=0):
        return max(cut(k), _up5(cw[k]["routed_max_mm"] + OPEN_DECK_MM), hand_mm)
    gnd_pin = 20
    for lab in (cw.get("BASE_GPIO", {}).get("routed_mm_each") or {}):
        if lab.startswith("GND (pin"):
            gnd_pin = int(lab.split("pin")[1].strip(" )"))
    cab["base_gnd_pin"] = gnd_pin
    W = []

    def add(wid, group, name, count, mm, awg, detail, where):
        W.append({"id": wid, "group": group, "name": name, "count": count, "mm": int(mm), "awg": awg, "detail": detail, "where": where})
    add("sharp", "Lid", hand["sharp"]["name"], 5, hand["sharp"]["mm"], hand["sharp"]["awg"],
        f"Sharp pads 1, 3, 4, 5, 6 → Top adapter Traces 1–5 · routed {cw['SHARP']['routed_max_mm']:g} mm", "lid")
    # The CAD bundle models 6 conductors; L/R is bridged to GND on the mic board, so 5 wires are cut.
    add("mic", "Lid", hand["mic"]["name"], 5, hand["mic"]["mm"], hand["mic"]["awg"],
        f"VDD → Trace 1, GND → Trace 2 (L/R bridged to GND on the mic), SCK / WS / SD → Traces 6 / 7 / 8 · routed {cw['MIC']['routed_max_mm']:g} mm", "lid")
    bg = cw["BASE_GPIO"]
    add("baseconv", "Deck ↔ Pi", "Bottom adapter -> Pi 5 GPIO", int(bg["conductors"]), deck("BASE_GPIO", 0), "28–30",
        f"Traces 1–8 → Pi pins 1, {gnd_pin}, 23, 19, 15, 12, 35, 38 (9–12 open) · closed {bg['routed_max_mm']:g} mm + open-deck loop", "deck")
    b = "BASE_Buttons_To_GPIO"
    # Cut list rows: 4 D-pad signals + the WAGO lever-5 lead to pin 14 share one length; the 8 switch ground leads
    # are a separate 120 mm row (hand length: switch leg -> button WAGO in the South gap).
    add("dpad", "Deck ↔ Pi", hand["dpad"]["name"], 5, deck(b, hand["dpad"]["mm"]), "28–30",
        "UP 16, DOWN 37, LEFT 29, RIGHT 31 (4 signal wires) + 1 wire from button WAGO lever 5 → Pin 14", "deck")
    add("action", "Deck ↔ Pi", hand["action"]["name"], 4, deck(b, hand["action"]["mm"]), "28–30",
        "east 11, south 13, north 22, west 18 (4 signal wires)", "deck")
    add("btngnd", "Deck", "Switch ground legs -> button WAGO", 8, 120, "28–30",
        "1 black wire from each switch's ground leg → 5-lever button WAGO levers 1–4 (2 + 2 + 2 + 2)", "deck")
    add("gps", "Deck ↔ Pi", hand["gps"]["name"], 4, deck("BASE_GPS_To_GPIO_UART0", hand["gps"]["mm"]), "28–30", hand["gps"]["detail"], "deck")
    add("jewel", "Deck ↔ Pi", "#2226 NeoPixel Jewel 7 (Light Gem)", 3, deck("BASE_Jewel_To_GPIO", 120) if "BASE_Jewel_To_GPIO" in cw else 120, "26–28",
        "DATA IN → Pin 36 (GPIO 16), GND → Pin 20, PWR (5V) → +5V WAGO Lever 3 · leave DATA OUT empty", "deck")
    add("spk", "Deck ↔ Pi", hand["spk"]["name"], 3, deck("BASE_Spk3885_To_GPIO_PWM", hand["spk"]["mm"]), "26–28",
        "SIG → Pin 33, GND → Pin 39, 3-5V → +5V WAGO Lever 3 (with the Light Gem 5V lead)", "deck")
    add("chg", "Deck ↔ tub power", "#4755 GND -> Power GND WAGO Lever 1", 1,
        deck("BASE_ChgGND_To_WAGOGnd"), "18–20",
        "GND (−) pad → Power GND WAGO Lever 1 (BATT+ runs separately, next row)", "deck")
    add("vin", "Deck ↔ tub power", "#4755 BATT+ -> Pololu VIN (direct)", 1,
        deck("BASE_ChgBAT_To_PololuVIN", hand["vin"]["mm"] if "vin" in hand else 140), "18–20",
        "BATT (+) pad → Pololu VIN direct (skip LOAD, no +VBAT WAGO) · over the battery, down its East side", "deck")
    add("boostin_pos", "Tub power", "Pololu VOUT -> +5V WAGO Lever 1", 1, cut("BASE_PololuVOUT_To_WAGO5V"), "18–20",
        "1 wire in Pololu VOUT hole → +5V WAGO Lever 1 (feeds Pi Pins 2 & 4 + Speaker 5V + Light Gem 5V)", "tub")
    add("boostin_neg", "Tub power", "Pololu GND -> Power GND WAGO Lever 2", 1, cut("BASE_PololuGND_To_WAGOGnd"), "18–20",
        "1 wire in Pololu GND hole → Power GND WAGO Lever 2", "tub")
    add("boostout_5v", "Tub power", "+5V WAGO Lever 2 -> Pi Pin 2 & Pin 4", 2, cut("BASE_WAGO5V_To_Pi5_Pin2"), "18–20",
        "Twist the 2 red bare ends into +5V WAGO Lever 2 → 1 socket on Pin 2 + 1 socket on Pin 4 (halves voltage drop)", "tub")
    add("boostout_gnd", "Tub power", "Power GND WAGO Lever 3 -> Pi Pin 6 & Pin 9", 2, cut("BASE_WAGOGnd_To_Pi5_Pin6"), "18–20",
        "Twist the 2 black bare ends into GND WAGO Lever 3 → 1 socket on Pin 6 + 1 socket on Pin 9", "tub")
    add("switch", "Tub power", "SS12D00 slide switch -> Pololu EN & GND WAGO", 2, cut("BASE_Switch805_To_PololuEN"), "26–28",
        "One outer pin → Pololu EN (1 wire), centre pin twists with Pololu GND into Power GND WAGO Lever 2", "tub")
    cab["wires"] = W


def _xy(p):
    return [round(p[0], 2), round(p[1], 2)]


def _geometry_from_events(cab, cad):
    g = cab["geometry"]
    rib = {r["id"]: r for r in cab["ribbons"]}
    for cid, rid in (("DSI", "dsi"), ("CSI", "csi"), ("FFC", "ffc")):
        c = cad.get("ribbons", {}).get(cid) or {}
        ev = c.get("events") or []
        if not ev:
            continue
        i_la = next((i for i, (lab, _p) in enumerate(ev) if "lid anchor" in lab), None)
        i_ba = next((i for i, (lab, _p) in enumerate(ev) if "base anchor" in lab), None)
        if i_la is None or i_ba is None:
            continue
        lid_ev = [(lab, p) for lab, p in ev[:i_la + 1] if not lab.lower().startswith(f"{cid.lower()} start")]
        base_ev = ev[i_ba:]
        gr = g.setdefault(rid, {})
        gr["lid"] = [_xy(p) for _lab, p in lid_ev if "slack bay" not in lab_lower(_lab)]
        gr["base"] = [_xy(p) for _lab, p in base_ev]
        folds, n = [], 0
        for lab, p in lid_ev:
            if "hairpin" in lab.lower() or "u-turn" in lab.lower():
                folds.append(_xy(p) + ["U"])
            elif "fold" in lab.lower() and "slack" not in lab.lower():
                n += 1
                folds.append(_xy(p) + [str(n) if rid == "dsi" else "abcdefgh"[n - 1]])
        if rid != "ffc":
            gr["folds"] = folds
        gr["events"] = ev
        w = rib[rid]["width_mm"]
        leg = c.get("pleat_leg_mm") or 16.0
        sb = next((p for lab, p in lid_ev if "slack bay" in lab.lower()), None)
        if sb:
            g.setdefault("slack", {})[rid] = [round(sb[0] - w / 2, 2), round(sb[0] + w / 2, 2),
                                             round(sb[1] - leg / 2, 2), round(sb[1] + leg / 2, 2)]
        la = ev[i_la][1]
        g.setdefault("hinge_lanes", {})[rid] = [round(la[0] - w / 2, 2), round(la[0] + w / 2, 2)]
        if rid == "dsi":
            g["dsi_band_x"] = g["slack"]["dsi"][:2] if sb else g.get("dsi_band_x")
        if rid == "ffc":
            # converter boxes follow the FFC end points (hand-measured box offsets kept)
            ex = next((p for lab, p in ev if "exits lid" in lab.lower()), None)
            if ex:
                lc = g["lid_conv"]
                dx, dy = ex[0] - (lc[0] + lc[1]) / 2, ex[1] - lc[3]
                g["lid_conv"] = [round(lc[0] + dx, 2), round(lc[1] + dx, 2), round(lc[2] + dy, 2), round(lc[3] + dy, 2)]
            en = next((p for lab, p in ev if "enters base" in lab.lower()), None)
            if en:
                bc = g["base_conv"]
                dx, dy = en[0] - (bc[0] + bc[1]) / 2, en[1] - bc[3]
                g["base_conv"] = [round(bc[0] + dx, 2), round(bc[1] + dx, 2), round(bc[2] + dy, 2), round(bc[3] + dy, 2)]
        # MIPI ZIF entry points (diagram connector boxes)
        if rid in ("dsi", "csi"):
            en = next((p for lab, p in ev if "enters pi 5" in lab.lower()), None)
            if en:
                g.setdefault("mipi_entry", {})[rid] = _xy(en)
        r = rib[rid]
        lab0 = ev[1][0] if len(ev) > 1 else ""
        if rid == "dsi" and ("-X" in lab0 or "+X" in lab0):
            r["from"] = "Waveshare 3.5\" 15-pin (" + ("LEFT / -X" if "-X" in lab0 else "RIGHT / +X") + " side)"


def lab_lower(s):
    return s.lower()


if __name__ == "__main__":
    c = load()
    print("CAD synced:", c["cad_synced"])
    for r in c["ribbons"]:
        print(r["id"], r["stock_mm"], r["routed_mm"], r["stock_mm"] - r["routed_mm"], r.get("slack_where"), r["path"])
    for w in c["wires"]:
        print(w["id"], w["count"], w["mm"])
