"""Writes the firmware to a keypad (RP2040) over USB. Moonraker's component runs this in the companion's
Python environment, while the companion is stopped:

    python firmware.py flash --serial /dev/serial/by-id/usb-…   a keypad with this firmware
    python firmware.py flash                                    a board waiting in its bootloader (BOOTSEL held
                                                                while plugging it in)
    python firmware.py version                                  the version in firmware/hotkey-companion.uf2

`flash` prints its progress as one JSON object per line: {"step", "percent"}, and at the end {"done": true,
"serial": path} or {"error": message}. The bootloader's protocol (PICOBOOT) is in the RP2040 datasheet, 2.8.5.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import struct
import sys
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

FIRMWARE = Path(__file__).resolve().parent.parent / "firmware" / "hotkey-companion.uf2"

RASPBERRY_PI = 0x2E8A
RP2040_BOOTLOADER = 0x0003
FLASH_START = 0x10000000
FLASH_END = FLASH_START + 16 * 1024 * 1024
SECTOR = 4096
PAGE = 256

UF2_MAGIC = (0x0A324655, 0x9E5D5157, 0x0AB16F30)
UF2_NOT_MAIN_FLASH = 0x00000001
UF2_FAMILY_PRESENT = 0x00002000
UF2_RP2040 = 0xE48BFF56

Progress = Callable[[str, int], None]


class FirmwareError(RuntimeError):
    """Something the user can act on; the page shows it."""


# -- the firmware file ---------------------------------------------------------------------------------------

def read_uf2(path: Path) -> Dict[int, bytes]:
    """The flash sectors of a UF2 file: {address: 4096 bytes}."""
    try:
        data = path.read_bytes()
    except OSError as error:
        raise FirmwareError(f"The firmware file is missing: {error}") from error
    if not data or len(data) % 512:
        raise FirmwareError(f"{path.name} is not a complete UF2 file")
    sectors: Dict[int, bytearray] = {}
    for offset in range(0, len(data), 512):
        block = data[offset:offset + 512]
        magic1, magic2, flags, address, size, _number, _count, family = struct.unpack_from("<8I", block)
        if (magic1, magic2, struct.unpack_from("<I", block, 508)[0]) != UF2_MAGIC:
            raise FirmwareError(f"{path.name} is not a UF2 file")
        if flags & UF2_NOT_MAIN_FLASH:
            continue
        if not flags & UF2_FAMILY_PRESENT or family != UF2_RP2040:
            raise FirmwareError(f"{path.name} is not for an RP2040")
        if size != PAGE or address % PAGE or not FLASH_START <= address < FLASH_END:
            raise FirmwareError(f"{path.name} has a block outside the flash")
        start = address - address % SECTOR
        sector = sectors.setdefault(start, bytearray(b"\xff" * SECTOR))
        sector[address - start:address - start + PAGE] = block[32:32 + PAGE]
    if FLASH_START not in sectors:
        raise FirmwareError(f"{path.name} has no boot code")
    return {address: bytes(sectors[address]) for address in sorted(sectors)}


def bundled_version(path: Path = FIRMWARE) -> str:
    """The version the file itself has, so it cannot differ from what gets flashed; "" without a file."""
    try:
        match = re.search(rb"Hotkey Companion Firmware V([0-9][0-9.]*)", b"".join(read_uf2(path).values()))
    except FirmwareError:
        return ""
    return match.group(1).decode() if match else ""


# -- finding the board ----------------------------------------------------------------------------------------

def usb_port_of(serial_path: str, sys_class_tty: Path = Path("/sys/class/tty")) -> str:
    """The USB port (like 1-2.3) of a keypad's serial port: the bootloader appears on the same one."""
    name = os.path.basename(os.path.realpath(serial_path))
    interface = sys_class_tty / name / "device"
    if not os.path.exists(serial_path) or not interface.exists():
        raise FirmwareError(f"No keypad at {serial_path}. Is it plugged in?")
    device = interface.resolve().parent
    try:
        vendor = int((device / "idVendor").read_text(), 16)
    except (OSError, ValueError):
        vendor = 0
    if vendor != RASPBERRY_PI:
        raise FirmwareError(f"{serial_path} is not an RP2040 board, so it is left alone")
    return device.name


def serial_on_port(port: str) -> Optional[str]:
    """The serial port of the board on this USB port, by its lasting name if it has one."""
    ttys = sorted(Path("/sys/bus/usb/devices").glob(f"{port}:*/tty/*"))
    if not ttys:
        return None
    device = Path("/dev") / ttys[0].name
    by_id = Path("/dev/serial/by-id")
    links = sorted(by_id.iterdir()) if by_id.is_dir() else []
    return str(next((link for link in links if link.resolve() == device), device))


def bootloaders() -> Dict[str, Any]:
    """The RP2040 boards in their bootloader, by USB port."""
    import usb.core  # only the companion's environment has it, and only flashing needs it

    try:
        devices = usb.core.find(find_all=True, idVendor=RASPBERRY_PI, idProduct=RP2040_BOOTLOADER)
        return {f"{device.bus}-{'.'.join(map(str, device.port_numbers))}": device for device in devices}
    except usb.core.NoBackendError:
        raise FirmwareError("libusb is missing: run scripts/companion-install.sh again") from None


def wait_for(find: Callable[[], Any], seconds: float) -> Any:
    end = time.monotonic() + seconds
    while True:
        found = find()
        if found or time.monotonic() > end:
            return found
        time.sleep(0.2)


def port_is_free(serial_path: str) -> bool:
    """Whether no process of this user (the companion, while it stops) still has the port open."""
    device = os.path.realpath(serial_path)
    for link in Path("/proc").glob("[0-9]*/fd/*"):
        try:
            if os.readlink(link) == device:
                return False
        except OSError:
            continue
    return True


def start_bootloader(serial_path: str) -> Any:
    """Send a keypad into its bootloader, and find it there on the same USB port."""
    import serial

    port = usb_port_of(serial_path)
    if not wait_for(lambda: port_is_free(serial_path), 10):
        raise FirmwareError(f"{serial_path} is in use. Stop the companion first")
    try:
        with serial.Serial(serial_path, 250000, write_timeout=2) as connection:
            connection.write(b"BOOT_BOOTLOADER\n")
            # Closing the port drops unread commands, so stay connected until the keypad is gone.
            wait_for(lambda: not os.path.exists(serial_path), 4)
    except serial.SerialException as error:
        if os.path.exists(serial_path):
            raise FirmwareError(f"Cannot open {serial_path}: {error}") from error
    device = wait_for(lambda: bootloaders().get(port), 10)
    if device is None:
        raise FirmwareError("The keypad did not start its bootloader. Hold BOOTSEL while plugging it in, "
                            "then use “Flash a new board”")
    return device


def only_bootloader() -> Any:
    found = bootloaders()
    if not found:
        raise FirmwareError("No board in its bootloader. Hold BOOTSEL while plugging it in")
    if len(found) > 1:
        raise FirmwareError("More than one board is in its bootloader. Leave only the keypad plugged in")
    return next(iter(found.values()))


# -- the bootloader --------------------------------------------------------------------------------------------

class Picoboot:
    """The PICOBOOT interface of an RP2040 in its bootloader."""

    MAGIC = 0x431FD10B
    EXCLUSIVE_ACCESS, REBOOT, FLASH_ERASE, READ, WRITE, EXIT_XIP = 0x01, 0x02, 0x03, 0x84, 0x05, 0x06

    def __init__(self, device: Any) -> None:
        import usb.core
        import usb.util

        self._usb = usb
        self._device = device
        self._token = 0
        try:
            interface = usb.util.find_descriptor(device.get_active_configuration(), bInterfaceClass=0xFF)
            if interface is None:
                raise FirmwareError("The board's bootloader has no PICOBOOT interface")
            self._interface = interface.bInterfaceNumber
            usb.util.claim_interface(device, self._interface)
        except usb.core.USBError as error:
            if error.errno == 13:
                raise FirmwareError("No permission for the board: run scripts/companion-install.sh again, "
                                    "it adds a udev rule") from error
            raise
        by_direction = {usb.util.endpoint_direction(endpoint.bEndpointAddress): endpoint for endpoint in interface}
        self._in, self._out = by_direction[usb.util.ENDPOINT_IN], by_direction[usb.util.ENDPOINT_OUT]
        device.ctrl_transfer(0x41, 0x41, 0, self._interface)  # reset the interface

    def _command(self, command: int, arguments: bytes = b"", data: bytes = b"", read: int = 0) -> bytes:
        self._token += 1
        packet = struct.pack("<IIBBHI16s", self.MAGIC, self._token, command, len(arguments), 0,
                             read or len(data), arguments)
        try:
            self._out.write(packet, timeout=3000)
            if read:
                answer = b""
                while len(answer) < read:
                    answer += bytes(self._in.read(read - len(answer), timeout=10000))
                self._out.write(b"", timeout=3000)
                return answer
            if data:
                self._out.write(data, timeout=10000)
            self._in.read(1, timeout=10000)  # the empty packet that says it is done
            return b""
        except self._usb.core.USBError as error:
            raise FirmwareError(f"The bootloader stopped answering ({self._status(error)})") from error

    def _status(self, error: Exception) -> str:
        try:
            status = bytes(self._device.ctrl_transfer(0xC1, 0x42, 0, self._interface, 16))
            return f"command {status[8]:#x}, status {struct.unpack_from('<I', status, 4)[0]}"
        except (self._usb.core.USBError, IndexError, struct.error):
            return str(error)

    def flash(self, sectors: Dict[int, bytes], progress: Progress) -> None:
        self._command(self.EXCLUSIVE_ACCESS, b"\x01")  # no writes through the USB drive meanwhile
        self._command(self.EXIT_XIP)
        # The first sector holds the boot code. It is erased first and written last, so a board that lost its
        # connection halfway starts its bootloader again instead of half a firmware.
        order = [address for address in sectors if address != FLASH_START] + [FLASH_START]
        self._command(self.FLASH_ERASE, struct.pack("<II", FLASH_START, SECTOR))
        for index, address in enumerate(order):
            if address != FLASH_START:
                self._command(self.FLASH_ERASE, struct.pack("<II", address, SECTOR))
            area = struct.pack("<II", address, SECTOR)
            self._command(self.WRITE, area, data=sectors[address])
            if self._command(self.READ, area, read=SECTOR) != sectors[address]:
                raise FirmwareError("The board did not keep the firmware (verify failed)")
            progress("Writing the firmware", (index + 1) * 100 // len(order))

    def reboot(self) -> None:
        self._command(self.REBOOT, struct.pack("<III", 0, 0, 500))
        self._usb.util.dispose_resources(self._device)


def flash(serial_path: Optional[str], progress: Progress, firmware: Path = FIRMWARE) -> Optional[str]:
    """Flash one board; its serial port afterwards, or None when it did not show up again."""
    sectors = read_uf2(firmware)  # before anything happens to the board
    progress("Starting the bootloader", 0)
    device = start_bootloader(serial_path) if serial_path else only_bootloader()
    port = f"{device.bus}-{'.'.join(map(str, device.port_numbers))}"
    board = Picoboot(device)
    board.flash(sectors, progress)
    progress("Restarting the keypad", 100)
    board.reboot()
    return wait_for(lambda: serial_on_port(port), 15)


def main(arguments: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Hotkey Companion firmware")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("version")
    commands.add_parser("flash").add_argument("--serial")
    options = parser.parse_args(arguments)
    if options.command == "version":
        print(bundled_version() or "no firmware file")
        return 0

    def say(**message: Any) -> None:
        print(json.dumps(message), flush=True)

    try:
        path = flash(options.serial, lambda step, percent: say(step=step, percent=percent))
    except Exception as error:  # the page needs an answer for every failure
        say(error=str(error) or type(error).__name__)
        return 1
    if path is None:
        say(error="The firmware is written, but the keypad did not come back. Unplug it and plug it in again")
        return 1
    say(done=True, serial=path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
