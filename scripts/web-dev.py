"""A small test server for the settings page: no Moonraker, Klipper or keypad needed.

    python3 scripts/web-dev.py [--port 8098] [--config FILE]

Open http://127.0.0.1:8098/server/hotkey_companion. Without --config it edits a copy of example.cfg,
web/.dev/hotkey-companion.cfg. The page is read again on every request, so after `npm run build` (or with
`npm run watch`) a reload is enough. Moonraker's own answers are made up, and "Restart" restarts nothing,
and flashing is only acted out. A real keypad: companion/firmware.py flash --serial PATH.
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parent.parent
SANDBOX = ROOT / "web" / ".dev" / "hotkey-companion.cfg"
sys.path.insert(0, str(ROOT))

from companion import firmware, settings  # noqa: E402

ENDPOINT = "/server/hotkey_companion"
MOONRAKER = {
    "/printer/objects/list": {"objects": [
        "toolhead", "extruder", "heater_bed", "heater_generic chamber", "fan", "fan_generic nevermore",
        "heater_fan hotend_fan", "controller_fan electronics", "output_pin CHAMBERLIGHT", "output_pin beeper",
        "gcode_macro PRINT_START", "gcode_macro PAUSE", "gcode_macro RESUME", "gcode_macro _HIDDEN"]},
    "/machine/peripherals/serial": {"serial_devices": [
        {"device_path": "/dev/ttyACM0", "path_by_id": "/dev/serial/by-id/usb-Raspberry_Pi_Pico_E66118F5D7209436-if00"},
        {"device_path": "/dev/ttyACM1", "path_by_id": None}]},
    "/machine/system_info": {"system_info": {"service_state": {"HotkeyCompanion": {"active_state": "active"}}}},
}


FLASH_SECONDS = 4


class Handler(BaseHTTPRequestHandler):
    config_file = SANDBOX
    flash_started: float | None = None
    devices = {"primary": "0.0.1"}  # an old one, so the page offers the update

    def _firmware(self) -> None:
        if Handler.flash_started is None:
            return self._json({"state": "idle"})
        percent = int((time.monotonic() - Handler.flash_started) * 100 / FLASH_SECONDS)
        if percent < 100:
            return self._json({"state": "running", "step": "Writing the firmware", "percent": percent})
        Handler.devices = {"primary": firmware.bundled_version()}
        self._json({"state": "done", "done": True, "serial": "/dev/ttyACM1"})

    def _send(self, body: bytes, content_type: str, status: int = 200) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _json(self, result: object, status: int = 200) -> None:
        self._send(json.dumps({"result": result}).encode(), "application/json", status)

    def _settings(self, body: dict | None = None) -> None:
        self._json({**settings.request(self.config_file, body), "service": "HotkeyCompanion",
                    "firmware": {"bundled": firmware.bundled_version(), "devices": self.devices}})

    def do_GET(self) -> None:
        path = urlsplit(self.path).path
        if path == ENDPOINT:
            self._send((ROOT / "web" / "dist" / "index.html").read_bytes(), "text/html; charset=UTF-8")
        elif path == f"{ENDPOINT}/settings":
            self._settings()
        elif path == f"{ENDPOINT}/firmware":
            self._firmware()
        elif path in MOONRAKER:
            self._json(MOONRAKER[path])
        else:
            self._json("not found", 404)

    def do_POST(self) -> None:
        path = urlsplit(self.path).path
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        if path == f"{ENDPOINT}/settings":
            self._settings(json.loads(body))
        elif path == f"{ENDPOINT}/firmware":
            Handler.flash_started = time.monotonic()
            self._firmware()
        elif path == "/machine/services/restart":
            self._json("ok")
        else:
            self._json("not found", 404)


def main() -> None:
    parser = argparse.ArgumentParser(description="Test server for the settings page")
    parser.add_argument("--port", type=int, default=8098)
    parser.add_argument("--config", type=Path, default=SANDBOX)
    options = parser.parse_args()
    if options.config == SANDBOX and not SANDBOX.exists():
        SANDBOX.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / "example.cfg", SANDBOX)
    Handler.config_file = options.config
    print(f"http://127.0.0.1:{options.port}{ENDPOINT} (edits {options.config})", flush=True)
    ThreadingHTTPServer(("127.0.0.1", options.port), Handler).serve_forever()


if __name__ == "__main__":
    main()
