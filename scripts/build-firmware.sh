#!/bin/bash
# Builds the firmware with PlatformIO into firmware/hotkey-companion.uf2, the file the settings page flashes.
# Raise firmware_version in platformio.ini for a new version. PIO_ENV picks another environment.
set -euo pipefail
cd "$(dirname -- "$(readlink -f -- "$0")")/.."

PIO_ENV="${PIO_ENV:-fystec_hotkey}"
pio run -e "$PIO_ENV"
mkdir -p firmware
cp ".pio/build/$PIO_ENV/firmware.uf2" firmware/hotkey-companion.uf2
python3 companion/firmware.py version
