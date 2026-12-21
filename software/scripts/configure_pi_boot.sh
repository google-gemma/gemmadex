#!/usr/bin/env bash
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

# Raspberry Pi 5 boot configuration for the GemmaDex hardware + quick hardware check.
# Idempotent: only appends missing lines to config.txt. Run on the Pi:
#   bash software/scripts/configure_pi_boot.sh
#
# Or, from another computer, against a mounted microSD boot partition (offline subset:
# cmdline.txt display rotation + usb_max_current_enable=1):
#   bash software/scripts/configure_pi_boot.sh --sdcard /path/to/mounted/bootfs
#
# The enclosure mounts the DSI display upside down, so the display and its touch panel
# are rotated 180 degrees (DSI_ROTATE=180, the default; DSI_ROTATE=0 skips it). The Pi 5
# bootloader EEPROM gets PSU_MAX_CURRENT=5000 so a battery-boost supply on the 40-pin
# header never stops boot at the "5A supply" USB-current prompt (SKIP_EEPROM=1 skips it).
#
# Enables: Waveshare 3.5" DSI display (in the slot labelled CAM/DISP 1), camera auto-detect, SPI0 (memory
# display), UART0 (GPS), PWM audio on GPIO 12/13 (audremap-pi5) and an I2S MEMS mic
# (googlevoicehat-soundcard overlay). The Waveshare overlay is downloaded from
# Waveshare's site (not redistributed here) and checked against a pinned SHA-256.

set -euo pipefail

DSI_ROTATE="${DSI_ROTATE:-180}"
case "$DSI_ROTATE" in
  0|180) ;;
  *) echo "DSI_ROTATE must be 0 or 180" >&2; exit 2 ;;
esac
DSI_VIDEO_ARG="video=DSI-1:640x480@60,rotate=180"

# Rewrites a cmdline.txt (single line) without any earlier video=DSI-n option, then adds ours.
set_cmdline_rotation() {
  local file="$1" sudo_cmd="${2:-}"
  local cur new
  cur="$(tr -d '\r\n' < "$file")"
  new="$(printf '%s' "$cur" | sed -E 's/ ?video=DSI-[0-9]:[^ ]+//g')"
  if [ "$DSI_ROTATE" = "180" ]; then
    new="$new $DSI_VIDEO_ARG"
  fi
  if [ "$new" != "$cur" ]; then
    printf '%s\n' "$new" | $sudo_cmd tee "$file" >/dev/null
    echo "  + Updated $file (DSI rotation: $DSI_ROTATE)"
    return 0
  fi
  echo "  ✓ Already set: $file (DSI rotation: $DSI_ROTATE)"
  return 1
}

if [ "${1:-}" = "--sdcard" ]; then
  BOOT_DIR="${2:-}"
  if [ -z "$BOOT_DIR" ] || [ ! -f "$BOOT_DIR/cmdline.txt" ]; then
    echo "Usage: $0 --sdcard <mounted boot partition containing cmdline.txt>" >&2
    exit 1
  fi
  set_cmdline_rotation "$BOOT_DIR/cmdline.txt" || true
  if ! grep -Fqx "usb_max_current_enable=1" "$BOOT_DIR/config.txt" 2>/dev/null; then
    printf '\nusb_max_current_enable=1\n' >> "$BOOT_DIR/config.txt"
    echo "  + Added usb_max_current_enable=1 to $BOOT_DIR/config.txt"
  fi
  echo "Done. Boot the Pi and run this script on it for the remaining settings."
  exit 0
fi

CFG="/boot/firmware/config.txt"
if [ ! -f "$CFG" ] && [ -f "/boot/config.txt" ]; then
  CFG="/boot/config.txt"
fi

echo "=== GemmaDex: Raspberry Pi 5 boot configuration ==="
echo "Using boot config: $CFG"

add_cfg_line() {
  local line="$1"
  if ! grep -Fqx "$line" "$CFG"; then
    echo "  + Adding: $line"
    echo "$line" | sudo tee -a "$CFG" >/dev/null
    NEED_REBOOT=1
  else
    echo "  ✓ Already set: $line"
  fi
}

NEED_REBOOT=0

# 1. Waveshare 3.5" DSI touchscreen + Camera Module 3
#    The assembly manual puts the display ribbon in the slot labelled CAM/DISP 1 (DSI1, the overlay's
#    default: no suffix) and the camera ribbon in CAM/DISP 0.
#    - An existing waveshare_35DSI line is left alone unless DSI_PORT is given.
#    - DSI_PORT=1 (the default on a fresh config) writes the bare line; DSI_PORT=0 writes the ",dsi0" line
#      for a display plugged into CAM/DISP 0.
add_cfg_line "dtoverlay=vc4-kms-v3d"
WS_LINE_DSI1="dtoverlay=waveshare_35DSI,35E"
WS_LINE_DSI0="dtoverlay=waveshare_35DSI,35E,dsi0"
if grep -q '^dtoverlay=waveshare_35DSI' "$CFG" && [ -z "${DSI_PORT:-}" ]; then
  echo "  ✓ Keeping existing display line: $(grep '^dtoverlay=waveshare_35DSI' "$CFG" | head -n 1)"
  echo "    (set DSI_PORT=1 for the display in CAM/DISP 1, or DSI_PORT=0 for CAM/DISP 0, to rewrite it)"
else
  case "${DSI_PORT:-1}" in
    0) WS_LINE="$WS_LINE_DSI0" ;;
    1) WS_LINE="$WS_LINE_DSI1" ;;
    *) echo "DSI_PORT must be 0 or 1" >&2; exit 2 ;;
  esac
  if grep -q '^dtoverlay=waveshare_35DSI' "$CFG" && ! grep -Fqx "$WS_LINE" "$CFG"; then
    echo "  ~ Replacing display line with: $WS_LINE"
    sudo sed -i.bak '/^dtoverlay=waveshare_35DSI/d' "$CFG"
  fi
  add_cfg_line "$WS_LINE"
fi
add_cfg_line "camera_auto_detect=1"

# 2. Sharp 2.7" Memory LCD (SPI0) + Sky-Facing GPS (UART0 on Pins 8 & 10)
add_cfg_line "dtparam=spi=on"
add_cfg_line "dtparam=uart0=on"

# 3. Full USB current when running from the 5V GPIO battery boost
add_cfg_line "usb_max_current_enable=1"

# 4. Audio: mono speaker on PWM (GPIO 12/13, pins 32/33) + I2S MEMS mic (GPIO 18/19/20, pins 12/35/38)
add_cfg_line "dtoverlay=audremap-pi5,pins_12_13"
add_cfg_line "dtparam=i2s=on"
add_cfg_line "dtoverlay=googlevoicehat-soundcard"

# 4b. Status light: NeoPixel Jewel 7 on GPIO 16 via the RP1 PIO ws2812 driver (/dev/leds0),
#     plus a udev rule that lets the desktop user write it and adds the /dev/gemmadex_leds alias.
add_cfg_line "dtoverlay=ws2812-pio,gpio=16,num_leds=7"
UDEV_RULE="/etc/udev/rules.d/99-gemmadex-leds.rules"
if [ ! -f "$UDEV_RULE" ]; then
  echo "  + Installing $UDEV_RULE"
  echo 'KERNEL=="leds[0-9]*", MODE="0660", GROUP="gpio", SYMLINK+="gemmadex_leds"' | sudo tee "$UDEV_RULE" >/dev/null
  NEED_REBOOT=1
fi

# 4c. Rotate the DSI display + touch 180 degrees (the enclosure mounts the panel upside down).
#     cmdline.txt covers the boot console/splash; kanshi + labwc cover the desktop session,
#     and the labwc <touch mapToOutput> entries make the touch panel follow the rotated output.
CMDLINE="$(dirname "$CFG")/cmdline.txt"
if [ -f "$CMDLINE" ]; then
  if set_cmdline_rotation "$CMDLINE" sudo; then NEED_REBOOT=1; fi
fi
DESK_USER="${SUDO_USER:-$(id -un)}"
DESK_HOME="$(getent passwd "$DESK_USER" 2>/dev/null | cut -d: -f6)"
DESK_HOME="${DESK_HOME:-$HOME}"
DESK_UID="$(id -u "$DESK_USER")"
if [ "$DSI_ROTATE" = "180" ]; then
  mkdir -p "$DESK_HOME/.config/kanshi" "$DESK_HOME/.config/labwc"
  cat > "$DESK_HOME/.config/kanshi/config" <<'KANSHI'
profile {
    output DSI-1 enable mode 640x480@60.052 position 0,0 transform 180
}
KANSHI
  AUTOSTART="$DESK_HOME/.config/labwc/autostart"
  if ! grep -Fq "wlr-randr --output DSI-1 --transform 180" "$AUTOSTART" 2>/dev/null; then
    echo "wlr-randr --output DSI-1 --transform 180 &" >> "$AUTOSTART"
  fi
  chmod +x "$AUTOSTART"
  RC_XML="$DESK_HOME/.config/labwc/rc.xml"
  if [ ! -f "$RC_XML" ]; then
    cat > "$RC_XML" <<'RCXML'
<?xml version="1.0"?>
<openbox_config xmlns="http://openbox.org/3.4/rc">
  <touch deviceName="10-005d Goodix Capacitive TouchScreen" mapToOutput="DSI-1" mouseEmulation="no"/>
  <touch deviceName="10-0014 Goodix Capacitive TouchScreen" mapToOutput="DSI-1" mouseEmulation="no"/>
  <touch mapToOutput="DSI-1" mouseEmulation="no"/>
</openbox_config>
RCXML
  elif ! grep -Fq 'mapToOutput="DSI-1"' "$RC_XML"; then
    echo "  ! $RC_XML exists without a DSI-1 touch mapping; add <touch mapToOutput=\"DSI-1\"/> by hand" >&2
  fi
  chown -R "$DESK_USER": "$DESK_HOME/.config/kanshi" "$DESK_HOME/.config/labwc" 2>/dev/null || true
  echo "  ✓ Desktop DSI-1 transform 180 + touch mapping written for $DESK_USER"
  # Apply to a running desktop session right away (no reboot needed to see the flip).
  if [ -S "/run/user/$DESK_UID/wayland-0" ] && command -v wlr-randr >/dev/null 2>&1; then
    sudo -u "$DESK_USER" XDG_RUNTIME_DIR="/run/user/$DESK_UID" WAYLAND_DISPLAY=wayland-0 \
      wlr-randr --output DSI-1 --transform 180 2>/dev/null && echo "  ✓ Applied live 180° flip on DSI-1" || true
    sudo -u "$DESK_USER" XDG_RUNTIME_DIR="/run/user/$DESK_UID" WAYLAND_DISPLAY=wayland-0 labwc -r 2>/dev/null || true
  fi
fi

# 4d. Pi 5 bootloader EEPROM: PSU_MAX_CURRENT=5000 so a 5 V supply on the 40-pin header (battery
#     boost) is treated as a 5 A source and boot never pauses at the USB current-limit prompt.
if [ "${SKIP_EEPROM:-0}" != "1" ] && command -v rpi-eeprom-config >/dev/null 2>&1; then
  TMP_EE="$(mktemp)"
  if sudo rpi-eeprom-config > "$TMP_EE" 2>/dev/null; then
    if grep -Fqx "PSU_MAX_CURRENT=5000" "$TMP_EE"; then
      echo "  ✓ Already set: PSU_MAX_CURRENT=5000 (bootloader EEPROM)"
    else
      sed -i '/^PSU_MAX_CURRENT=/d' "$TMP_EE"
      printf 'PSU_MAX_CURRENT=5000\n' >> "$TMP_EE"
      if sudo rpi-eeprom-config --apply "$TMP_EE"; then
        echo "  + Set PSU_MAX_CURRENT=5000 in the bootloader EEPROM"
        NEED_REBOOT=1
      fi
    fi
  fi
  rm -f "$TMP_EE"
fi

# 5. Ensure the Waveshare 3.5" DSI overlay exists (vendor file, pinned checksum)
WAVESHARE_DTBO_URL="https://files.waveshare.com/wiki/common/Waveshare_35DSI.dtbo"
WAVESHARE_DTBO_SHA256="ae09deaccceb80ced72519977fedc6d7becbd548a3043538c147ad40633b4611"
OVERLAY_DIR="$(dirname "$CFG")/overlays"
if ! ls "$OVERLAY_DIR" 2>/dev/null | grep -qi "35dsi"; then
  echo "  + Downloading Waveshare_35DSI.dtbo overlay..."
  TMP_DTBO="$(mktemp)"
  if wget -q -O "$TMP_DTBO" "$WAVESHARE_DTBO_URL"; then
    GOT="$(sha256sum "$TMP_DTBO" | cut -d' ' -f1)"
    if [ "$GOT" != "$WAVESHARE_DTBO_SHA256" ]; then
      echo "  ! Checksum mismatch for Waveshare_35DSI.dtbo (got $GOT)." >&2
      echo "    Waveshare may have updated the file; verify it and update WAVESHARE_DTBO_SHA256." >&2
      rm -f "$TMP_DTBO"
      exit 1
    fi
    sudo install -m 0644 "$TMP_DTBO" "$OVERLAY_DIR/waveshare_35DSI.dtbo"
    rm -f "$TMP_DTBO"
    NEED_REBOOT=1
  else
    echo "  ! Could not download the Waveshare overlay. The DSI display will stay dark until" >&2
    echo "    waveshare_35DSI.dtbo is installed in $OVERLAY_DIR." >&2
    rm -f "$TMP_DTBO"
  fi
fi

echo ""
echo "=== Live Hardware Quick Check ==="
if command -v rpicam-hello >/dev/null 2>&1; then
  echo "[Camera]"
  rpicam-hello --list-cameras 2>&1 | head -n 6 || true
fi

if command -v vcgencmd >/dev/null 2>&1; then
  echo "[Power & Temp]"
  echo "  $(vcgencmd get_throttled)   (0x0 = healthy voltage)"
  echo "  $(vcgencmd measure_temp)"
fi

echo "[SPI & UART Devices]"
ls -1 /dev/spidev* /dev/ttyAMA* 2>/dev/null || echo "  (Will appear after reboot)"

echo "[Audio Capture / Playback]"
arecord -l 2>/dev/null | grep "^card" || echo "  No mic card detected yet"
aplay -l 2>/dev/null | grep "^card" || echo "  No speaker card detected yet"

echo ""
if [ "$NEED_REBOOT" -eq 1 ]; then
  echo ">>> Config updated! Run:  sudo reboot  (then reconnect in ~25 seconds)."
else
  echo ">>> All boot settings already active — no reboot needed!"
fi
