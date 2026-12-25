# hotkey-companion

Buttons with LEDs for Klipper printers: a keypad on USB runs G-code or Moonraker requests, and its LEDs show
the printer's state.

## Install

On the printer:

```sh
./scripts/companion-install.sh
```

The config is `~/printer_data/config/hotkey-companion.cfg`; [example.cfg](example.cfg) shows what it can hold.

## Settings page

`http://<printer>/server/hotkey_companion`, also in Mainsail's sidebar. It adds and changes keypads, buttons and
the Moonraker address in `hotkey-companion.cfg`; comments and other options in the file stay. The companion reads
its config when it starts, so press **Restart** on the page after saving.

The install script links the page into Moonraker, adds this to `moonraker.conf`, and restarts Moonraker. For an
existing installation, run the script again. Set `MOONRAKER_DIR` if Moonraker is not in `~/moonraker`.

```ini
[hotkey_companion_web]
# config_path: ~/printer_data/config/hotkey-companion.cfg
# service: HotkeyCompanion
```

## Firmware

The settings page flashes `firmware/hotkey-companion.uf2` onto RP2040 keypads: **Update firmware** for one that is
set up, **Flash a new board** for a board in its bootloader (hold BOOTSEL while plugging it in). The companion is
stopped meanwhile. The install script adds the udev rule this needs. Without the page, with the companion stopped:

```sh
~/.HotkeyCompanion-env/bin/python companion/firmware.py flash --serial /dev/serial/by-id/usb-…
```

The wiring is not part of the firmware: the companion sends it to the keypad when it starts. What is left out keeps
the default of the `board`.

```ini
[mcu primary]
serial: /dev/serial/by-id/usb-…
button_pins: 2, 3, 4, 5   # GPIO of button 0, 1, 2, 3
led_pin: 29
leds_per_button: 2
brightness: 64            # 0 to 255
long_press_ms: 600        # 200 to 10000
```

### BIGTREETECH HBB

The HBB and HBB Fe use the same firmware, with `board: btt_hbb` in `[mcu …]` (or **Board** on the settings page):

1. If it was set up in Klipper, take its `[mcu HBB]`, `[gcode_button …]`, `[neopixel HBB_LED]` and
   `[temperature_sensor HBB]` out of `printer.cfg`: a keypad belongs to Klipper or to the companion, not to both.
2. Hold its BOOT button while plugging it in, and use **Flash a new board**. This replaces its Klipper firmware.
3. Pick the board **BIGTREETECH HBB** in the form that opens. Its KEY1 to KEY7 are button 0 to 6.

A button with `long_press_gcode` or `long_press_websocket_message` runs that while it is held, and its normal action
only when it is released earlier. Wiring and long presses need firmware 0.1.0; older firmware ignores them.

## Development

The page is on http://127.0.0.1:8098/server/hotkey_companion.

```sh
python3 -m unittest discover tests   # the settings page's config editing
scripts/launch-dev.sh                # the companion and its page, both with .hotkey-companion.cfg
python3 scripts/web-dev.py           # only the page, with a sandbox config: no printer or keypad needed
cd web && npm ci && npm run build    # after changes in web/src
scripts/build-firmware.sh            # after changes in src (needs PlatformIO); raise firmware_version in platformio.ini
```

`web/dist/index.html` and `firmware/hotkey-companion.uf2` are committed, because printers cannot build them.
