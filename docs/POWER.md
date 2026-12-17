# Power notes

GemmaDex runs a Raspberry Pi 5, two displays, a camera and a speaker from one 3.7 V lithium-ion pack. That
works, but the margins are thin. This page explains the power path, what can go wrong, and how to build it so
the Pi doesn't brown out. Read it before you solder Step 06 of the [assembly manual](assembly/README.md#step-06).

Several of these points come from field testing an earlier build that browned out on battery. Each one is a
trap that's easy to fall into.

## Quick checklist

- [ ] Boost converter: **Pololu U3V70A (adjustable) set to 5.15 V** with no load. A U3V70F5 (fixed 5 V)
      fits the same holes, but read [section 2](#2-boost-voltage-set-it-to-515-v) first.
- [ ] Both 5 V pins (2 and 4) and both power grounds (6 and 9) wired with 18–20 AWG and crimped sockets. No
      thin jumper wires.
- [ ] `PSU_MAX_CURRENT=5000` in the Pi bootloader EEPROM and `usb_max_current_enable=1` in `config.txt`.
      `software/scripts/configure_pi_boot.sh` sets both.
- [ ] Never plug a supply into the Pi's own USB-C port while the boost converter is on pins 2 and 4.
- [ ] Charge the pack before the first boot. GemmaDex won't start from USB-C alone with a flat or missing battery.
- [ ] Optional but recommended: bulk capacitors at the boost input and on the 5 V rail
      ([section 6](#6-bulk-capacitors-optional-recommended)).
- [ ] After the first boot, `vcgencmd get_throttled` reports `throttled=0x0` while you scan.

## 1. Power path

```mermaid
flowchart LR
    USB["USB-C 5 V in<br/>(bottom edge)"] --> CHG["Adafruit #4755<br/>bq24074 charger"]
    BAT["Adafruit #5035<br/>3.7 V 10 Ah pack"] <-->|"JST-PH (2 A rated)"| CHG
    CHG -->|"BATT+ pad, 18–20 AWG"| BOOST["Pololu U3V70A<br/>set to 5.15 V"]
    SW["Slide switch"] -->|EN| BOOST
    BOOST -->|"+5V WAGO"| PI["Raspberry Pi 5<br/>pins 2 + 4"]
    BOOST -->|"+5V WAGO"| AUX["Speaker + Light Gem"]
```

The boost converter hangs directly off the battery. The charger pushes its charge current into that same node,
so there is no separate load-sharing switch. This keeps the 5 V rail up when you plug or unplug USB-C, and it's
built from off-the-shelf boards. It has three consequences:

1. **Every amp the Pi draws comes out of the battery side**, at roughly 1.6× the 5 V current (more on that in
   [section 3](#3-battery-side-current-and-the-jst-ph-plug)).
2. **Wall power doesn't run the device by itself.** The charger adds only its charge current to the battery
   node: 1.0 A by default, 1.5 A at most. See [section 4](#4-charger-behaviour).
3. **The slide switch drives the boost converter's `EN` pin.** It isn't in series with the battery, so the pack
   charges whether the switch is on or off. With `EN` pulled low the converter disconnects its output, so a
   switched-off GemmaDex draws almost nothing.

| | Pi-side (5 V) | Battery-side at 3.6 V, 88 % efficient |
|---|---|---|
| Idle, screens on | ~0.8 A (4 W) | ~1.3 A |
| Scan burst (camera + classifier + voice) | ~2.2 A (11 W) | ~3.5 A |
| Worst case (all cores busy, USB drive enumerating) | ~3 A | ~4.7 A |

These are estimates from published Pi 5 measurements plus the displays and peripherals, not bench measurements
of this exact build. The 37 Wh pack gives roughly 8–9 hours at a 4 W average.

## 2. Boost voltage: set it to 5.15 V

The Pi 5 flags under-voltage when its supply drops below **4.63 V ± 5 %**, so the warning can trip anywhere
from about 4.40 V up to 4.86 V. Raspberry Pi specifies a **5.1 V** supply for this reason.

The Pololu **U3V70F5** is a fixed 5 V regulator with **± 4 %** accuracy, so a unit anywhere from 4.80 V to
5.20 V is in spec. A unit that comes out at 4.85 V leaves no headroom: the voltage drop in the header wires and
the boot inrush push it under the threshold. That's the most likely cause of the brownouts we saw in field
testing, where the rail sat at 4.82–4.90 V at idle.

**Use the Pololu U3V70A instead** ([pololu.com/product/2890](https://www.pololu.com/product/2890)). It's the
adjustable member of the same family: the same 15.2 × 40.6 mm board, the same four-pad pinout (VIN, GND, VOUT,
EN), the same 2.9 V minimum input and the same true-shutdown `EN` pin. It drops into the same tub bosses and
harness. The drawings show a U3V70F5; nothing else changes.

1. Before you wire it to anything else, connect the U3V70A to the battery (VIN and GND) and leave the output
   open.
2. Turn the multi-turn trimmer until a meter on VOUT and GND reads **5.15 V**. Stay between 5.10 V and 5.20 V,
   and never go above 5.25 V.
3. Put a dab of nail polish or hot glue on the trimmer so it can't drift.

If you already have a U3V70F5, measure it with no load. **5.05 V or more** is usable. Below that, replace it with
a U3V70A (or ask Pololu for a custom fixed 5.1–5.2 V version).

## 3. Battery-side current and the JST-PH plug

The #5035 pack has a protection circuit and a **JST-PH** plug. Its maker rates the pack's leads at **2 A** and
its continuous discharge at **3 A**. The JST-PH connector is also rated about 2 A. From the table in section 1,
typical use stays under 2 A on the battery side, but a scan burst briefly goes over it.

Above 2 A the thin leads and the two connector contacts drop several hundred millivolts before the boost
converter. The converter then draws even more current to make up for it, and the Pi can brown out.

The default build keeps the factory JST plug, because cutting the leads of a lithium pack is the riskiest step
for a new builder. That's the layout in the step sheets and drawings. To make it reliable:

- Set the boost to 5.15 V (section 2).
- Keep the 18–20 AWG wire from the #4755 `BATT (+)` pad to the boost `VIN` short (160 mm as routed in CAD).
- Add the bulk capacitors (section 6).
- Keep peak loads down: run without the USB drive if you can (section 7), and keep the main display's backlight
  moderate.

> [!WARNING]
> **Advanced option: bypass the JST plug.** Only do this if you're comfortable working on lithium cells. Unplug
> the pack, then cut **one** lead at a time a few centimetres from the plug, and tape the cut end immediately.
> Never let the cutters touch both leads. Solder the pack's red lead to the #4755 `BATT (+)` pad and the black
> lead to its `GND (−)` pad, the same pads the 160 mm `VIN` wire and the 105 mm ground wire already leave from.
> The current then flows pad-to-wire instead of through the plug. You can also fit an XT30 connector in place of
> the JST-PH. The pack's own protection circuit stays in the path either way. Keep the pack leads as short as
> the layout allows.

Never move the boost input to the charger's `LOAD` output. It is limited to about 1.5 A of load sharing and to
4.4 V, which is far too little for the Pi 5.

## 4. Charger behaviour

The Adafruit #4755 (TI bq24074) charges at **1.0 A by default**. Solder jumpers on the back select 0.5 A or
1.5 A: to get **1.5 A**, cut the trace on the 1.0 A jumper and bridge the 1.5 A jumper. The pack is happy at
1.5 A, and it charges faster while you use the device. A full charge from empty still takes roughly 7 hours at
1.5 A.

What to expect:

- **It won't boot on USB-C alone with a flat or missing battery.** The battery node *is* the power bus. With no
  pack, or a pack whose protection circuit has switched it off after a deep discharge, the charger can supply
  at most its 1.5 A charge current, and the Pi's boot needs more. Switch GemmaDex **off**, plug in USB-C and let
  it charge for at least 30 minutes before you switch it on.
- **Wall power slows the drain but doesn't stop it** during heavy use. Above the charge current, the rest still
  comes from the pack.
- **The charge LED can look dim** while the device runs. That's normal: the charger is supplying its full current
  and the load is taking part of it.
- Charge only through the #4755's USB-C port in the bottom edge of the case.

## 5. Raspberry Pi settings and header wiring

**Never power the Pi from its own USB-C port and from pins 2 and 4 at the same time.** Two supplies would fight
over one rail. For desk work on a USB-C supply, unplug the sockets on pins 2 and 4 first (or install the
software before the power harness goes on, as Step 07 says).

Without USB Power Delivery negotiation, the Pi 5 assumes a 3 A supply and limits its USB ports to 600 mA.
`software/scripts/configure_pi_boot.sh` tells it otherwise:

- `PSU_MAX_CURRENT=5000` in the bootloader EEPROM. Check with `rpi-eeprom-config | grep PSU_MAX_CURRENT`.
- `usb_max_current_enable=1` in `/boot/firmware/config.txt`. This only lifts the USB current limit; it doesn't
  add voltage.

Header wiring:

- Feed **both** 5 V pins (2 and 4) and **both** power grounds (6 and 9), 18–20 AWG each, with crimped single-pin
  sockets. Thin jumper wires add drop and can be levered loose when the deck closes. Pre-bend the four power
  leads toward the south wall and tack the sockets to the header with a dab of hot glue.
- If you still see under-voltage warnings, add a third 18–20 AWG ground from the power GND WAGO to **pin 30**. It's
  free in this pin map, so you then can't use it for a second button ground.

## 6. Bulk capacitors (optional, recommended)

Two electrolytic capacitors smooth the boot and USB inrush spikes:

| Where | Value | Rating |
|---|---|---|
| Across the boost `VIN` and `GND` wires, about 10 mm from the board | 1000–2200 µF, low-ESR | 10 V or more |
| Across the boost `VOUT` and `GND` wires, about 10 mm from the board | 470–1000 µF, low-ESR | 6.3 V or more |

They aren't in the CAD model, though the deeper 40.1 mm tub (with its 7.05 mm under-battery wire vault and
entries-up South WAGO bay) leaves generous room beside the boost converter. Pick short radial parts (about 10 mm
diameter × 12–16 mm tall). Strip a few millimetres of insulation from the middle of each wire, tack-solder the
capacitor legs on, and cover the joints with heat-shrink, so each Pololu hole still holds one wire. Tuck the
capacitors beside the boost converter and check the deck still closes. **Electrolytic capacitors are polarised:**
the striped lead goes to ground. Fitted backwards they can vent.

## 7. Storage: microSD card or USB drive

A USB 3 drive's enumeration inrush comes straight off the 5 V rail, so it is a common trigger for a marginal
supply (`usb ... error -71` in `dmesg`). You don't need one:

- **microSD only (simplest).** A 128 GB A2 card holds Raspberry Pi OS, the software, all models (about 7 GB) and
  the optional 12.5 GB Wikipedia download. The software keeps its data on the card by default.
- **microSD + USB drive.** A short USB 3 drive such as the Samsung FIT Plus fits inside the case in the lower blue
  USB 3.0 port. Point `GEMMADEX_DATA_DIR` at it, as described in
  [software/README.md](../software/README.md#storage).

## 8. Diagnosing brownouts

| Check | Good | If not |
|---|---|---|
| `vcgencmd get_throttled` | `throttled=0x0` | Bit 0 (`0x1`) means under-voltage now; bit 16 (`0x10000`) means it has happened since boot |
| `vcgencmd pmic_read_adc EXT5V_V` | 5.0 V or more while scanning | Raise the boost set point; check the 5 V leads and sockets |
| Meter on boost `VIN` during boot (min/max mode) | stays above about 3.3 V | The battery side is the bottleneck: JST plug, leads, flat pack |
| Meter on boost `VOUT` during boot | 5.0 V or more | Set point too low, or drop in the header wiring |

Two more ways to cut the peak load while you diagnose: unplug the USB drive, and lower the main display's
backlight from the SYS screen.

---

Documentation and images in `docs/` are licensed CC BY 4.0. See [`docs/LICENSE`](LICENSE).
