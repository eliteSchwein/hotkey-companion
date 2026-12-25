# Hotkey Companion's settings page in Moonraker: serves web/dist/index.html at /server/hotkey_companion.
#   GET  /server/hotkey_companion/settings   the keypads, buttons and Moonraker address
#   POST /server/hotkey_companion/settings   one change (see companion/settings.py: request)
#   GET  /server/hotkey_companion/firmware   the state of the last flash: {"state", "step", "percent", ...}
#   POST /server/hotkey_companion/firmware   flash a keypad ({"mcu": name}) or, without mcu, the one board in
#                                            its bootloader; the companion is stopped meanwhile
# The running companion says which firmware its keypads have: server.hotkey_companion.devices (websocket).
#
# Install: scripts/companion-install.sh links this file into ~/moonraker/moonraker/components/ and adds
# [hotkey_companion_web] to moonraker.conf. The file must stay in the Hotkey Companion folder: it reads
# ../web/dist/index.html and ../companion from there.
#
# [hotkey_companion_web]
# config_path: ~/printer_data/config/hotkey-companion.cfg   (default: that name in Moonraker's config folder)
# service: HotkeyCompanion                                  (the systemd service the page restarts)
# env: ~/.HotkeyCompanion-env                               (the companion's Python environment, for flashing)

from __future__ import annotations

import asyncio
import json
import logging
import os
import sys
from pathlib import Path

REPO = Path(os.path.realpath(__file__)).parent.parent
PAGE = REPO / "web" / "dist" / "index.html"

if str(REPO) not in sys.path:
    sys.path.append(str(REPO))
from companion import firmware, settings  # noqa: E402  (needs the path above; only uses the standard library)

ENDPOINT = "/server/hotkey_companion"
FLASH_TIMEOUT = 180  # seconds; it normally takes about ten


class HotkeyCompanionWeb:
    def __init__(self, config):
        self.server = config.get_server()
        self.config_path = config.get("config_path", None)
        self.service = config.get("service", "HotkeyCompanion")
        self.python = Path(config.get("env", "~/.HotkeyCompanion-env")).expanduser() / "bin" / "python"
        self.devices = {}  # firmware version by keypad
        self.flash = {"state": "idle"}
        # The page itself is public like Mainsail's; its API uses Moonraker's normal auth.
        self.server.register_endpoint(
            ENDPOINT, ["GET"], self._handle_page, transports=["http"],
            wrap_result=False, content_type="text/html; charset=UTF-8", auth_required=False)
        self.server.register_endpoint(
            f"{ENDPOINT}/settings", ["GET", "POST"], self._handle_settings, transports=["http"])
        self.server.register_endpoint(
            f"{ENDPOINT}/firmware", ["GET", "POST"], self._handle_firmware, transports=["http"])
        self.server.register_endpoint(
            f"{ENDPOINT}/devices", ["POST"], self._handle_devices, transports=["websocket"])

    def _config_file(self) -> Path:
        if self.config_path:
            return Path(self.config_path).expanduser()
        folder = self.server.lookup_component("file_manager").get_directory("config")
        return Path(folder) / "hotkey-companion.cfg"

    async def _handle_page(self, web_request):
        return await self.server.get_event_loop().run_in_thread(PAGE.read_bytes)

    async def _handle_settings(self, web_request):
        body = web_request.get_args() if web_request.get_action().upper() == "POST" else None
        answer = await self.server.get_event_loop().run_in_thread(settings.request, self._config_file(), body)
        bundled = await self.server.get_event_loop().run_in_thread(firmware.bundled_version)
        return {**answer, "service": self.service, "firmware": {"bundled": bundled, "devices": self.devices}}

    async def _handle_devices(self, web_request):
        devices = web_request.get("devices")
        if not isinstance(devices, dict):
            raise self.server.error("devices must be an object")
        self.devices = {str(name): str(version) for name, version in devices.items()}
        return "ok"

    async def _handle_firmware(self, web_request):
        if web_request.get_action().upper() == "POST":
            if self.flash["state"] == "running":
                raise self.server.error("A keypad is already being flashed", 409)
            name = web_request.get("mcu", None)
            serial = None
            # Taken before the first await, so a second request cannot start another one.
            self.flash = {"state": "running", "step": "Stopping the companion", "percent": 0}
            try:
                if name is not None:
                    serial = await self._serial_of(str(name))
            except Exception as error:
                self.flash = {"state": "error", "error": str(error)}
                raise
            self.server.get_event_loop().create_task(self._run_flash(name, serial))
        return self.flash

    async def _serial_of(self, name: str) -> str:
        state = await self.server.get_event_loop().run_in_thread(settings.request, self._config_file())
        mcu = next((mcu for mcu in state.get("mcus", []) if mcu["name"] == name), None)
        if mcu is None:
            raise self.server.error(state.get("error") or f"There is no keypad called {name}", 404)
        return mcu["serial"]

    async def _run_flash(self, name, serial) -> None:
        machine = self.server.lookup_component("machine")
        result = {"error": "The flash tool stopped without an answer"}
        try:
            if serial:  # the companion has the port open
                await machine.do_service_action("stop", self.service)
            result = await self._flash_tool(serial)
        except Exception as error:
            logging.exception("Hotkey Companion: flashing failed")
            result = {"error": str(error) or type(error).__name__}
        finally:
            if serial:
                self.devices.pop(name, None)  # the companion reports the new version when it is back
                try:
                    await machine.do_service_action("start", self.service)
                except Exception as error:
                    result["error"] = f"{result.get('error') or 'Flashed'}. Could not start {self.service}: {error}"
            self.flash = {"state": "error" if "error" in result else "done", **result}

    async def _flash_tool(self, serial) -> dict:
        if not self.python.exists():
            raise RuntimeError(f"{self.python} is missing: set env in [hotkey_companion_web]")
        process = await asyncio.create_subprocess_exec(
            str(self.python), str(REPO / "companion" / "firmware.py"), "flash", *(["--serial", serial] if serial else []),
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
        try:
            return await asyncio.wait_for(self._read_progress(process), FLASH_TIMEOUT)
        except asyncio.TimeoutError:
            raise RuntimeError("Flashing took too long and was stopped") from None
        finally:
            if process.returncode is None:
                try:
                    process.kill()
                except ProcessLookupError:
                    pass
            await process.wait()

    async def _read_progress(self, process) -> dict:
        last_line = ""
        async for line in process.stdout:
            last_line = line.decode(errors="replace").strip()
            try:
                message = json.loads(last_line)
            except ValueError:
                logging.info(f"Hotkey Companion flash: {last_line}")
                continue
            if "error" in message or "done" in message:
                return message
            self.flash = {"state": "running", **message}
        return {"error": f"The flash tool failed: {last_line or 'no output'}"}


def load_component(config):
    return HotkeyCompanionWeb(config)
