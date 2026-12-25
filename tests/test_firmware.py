"""Flashing, long presses and the keypad's settings. Run: python3 -m unittest discover tests"""

import os
import pty
import select
import struct
import sys
import tempfile
import time
import tty
import types
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from companion import firmware, mcu_serial  # noqa: E402
from companion.confighelper import BOARDS, ConfigError, load_config  # noqa: E402
from companion.mcu_serial import McuConnection, McuSpec, setup_command  # noqa: E402
from companion.presses import PressRouter  # noqa: E402

START = firmware.FLASH_START


def uf2_block(address, payload, family=firmware.UF2_RP2040, flags=firmware.UF2_FAMILY_PRESENT, size=256):
    head = struct.pack("<8I", firmware.UF2_MAGIC[0], firmware.UF2_MAGIC[1], flags, address, size, 0, 1, family)
    return head + payload.ljust(476, b"\0") + struct.pack("<I", firmware.UF2_MAGIC[2])


class USBError(OSError):
    pass


class FakeBoard:
    """An RP2040 in its bootloader, as pyusb shows it: it checks each command like the real one."""

    SIZES = {0x01: 1, 0x02: 12, 0x03: 8, 0x84: 8, 0x05: 8, 0x06: 0}

    def __init__(self, broken=False):
        self.bus, self.port_numbers = 1, (2, 3)
        self.memory = {}
        self.broken = broken
        self.rebooted = False
        self.log = []
        self.pending = None  # (command, address, size) waiting for its data
        self.answers = []

    def ctrl_transfer(self, _type, request, _value, _index, size=0):
        return bytes(16) if request == 0x42 else size

    def write(self, data, timeout):
        data = bytes(data)
        if self.pending:
            address, size = self.pending
            assert len(data) == size
            assert all(self.memory.get(address + offset) == 0xFF for offset in range(0, size, 256)), "not erased"
            for offset, value in enumerate(data):
                self.memory[address + offset] = value if not self.broken else 0
            self.pending = None
            self.answers.append(b"")
            return
        if not data:
            return  # the host has read everything
        magic, _token, command, size, unused, length = struct.unpack_from("<IIBBHI", data)
        assert (len(data), magic, unused, size) == (32, 0x431FD10B, 0, self.SIZES[command])
        first, second = struct.unpack_from("<II", data, 16)
        self.log.append((command, first))
        if command == 0x03:
            assert first % 4096 == second % 4096 == 0
            self.memory.update((first + offset, 0xFF) for offset in range(second))
        if command == 0x02:
            self.rebooted = True
        if command == 0x05:
            assert length == second and first % 256 == 0
            self.pending = (first, second)
        elif command == 0x84:
            assert length == second
            self.answers.append(bytes(self.memory[first + offset] for offset in range(second)))
        else:
            self.answers.append(b"")

    def read(self, _size, timeout):
        return self.answers.pop(0)


def fake_usb(board):
    """The parts of pyusb the flasher uses."""
    class Interface(list):
        bInterfaceNumber = 1

    interface = Interface([SimpleNamespace(bEndpointAddress=0x03, write=board.write),
                           SimpleNamespace(bEndpointAddress=0x84, read=board.read)])
    board.get_active_configuration = lambda: "configuration"
    core = types.ModuleType("usb.core")
    core.USBError, core.NoBackendError = USBError, type("NoBackendError", (ValueError,), {})
    core.find = lambda **_: iter([board])
    util = types.ModuleType("usb.util")
    util.ENDPOINT_IN, util.ENDPOINT_OUT = 0x80, 0x00
    util.endpoint_direction = lambda address: address & 0x80
    util.find_descriptor = lambda _configuration, bInterfaceClass: interface
    util.claim_interface = util.dispose_resources = lambda *_: None
    usb = types.ModuleType("usb")
    usb.core, usb.util = core, util
    return mock.patch.dict(sys.modules, {"usb": usb, "usb.core": core, "usb.util": util})


class FlashTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.uf2 = self.folder / "firmware.uf2"
        self.uf2.write_bytes(uf2_block(START, b"boot") + uf2_block(START + 4096 + 256, b"Hotkey Companion Firmware V1.2.3\0"))

    def test_reads_whole_sectors(self):
        sectors = firmware.read_uf2(self.uf2)
        self.assertEqual(list(sectors), [START, START + 4096])
        self.assertEqual(sectors[START + 4096][:256], b"\xff" * 256)
        self.assertEqual(firmware.bundled_version(self.uf2), "1.2.3")

    def test_refuses_other_files(self):
        good = uf2_block(START, b"boot")
        for data in (b"", b"x" * 512, good[:-1], uf2_block(START, b"", family=1), uf2_block(START, b"", flags=0),
                     uf2_block(0x20000000, b""), uf2_block(START + 1, b""), uf2_block(START, b"", size=476),
                     uf2_block(START + 4096, b"no boot code")):
            self.uf2.write_bytes(data)
            with self.subTest(data[:40]), self.assertRaises(firmware.FirmwareError):
                firmware.read_uf2(self.uf2)
        self.assertEqual(firmware.bundled_version(self.folder / "missing.uf2"), "")

    def test_flashes_a_new_board_boot_code_last(self):
        board, steps = FakeBoard(), []
        with fake_usb(board), mock.patch.object(firmware, "serial_on_port", lambda port: f"/dev/{port}"):
            path = firmware.flash(None, lambda step, percent: steps.append(percent), self.uf2)
        self.assertEqual(path, "/dev/1-2.3")
        self.assertTrue(board.rebooted)
        for address, sector in firmware.read_uf2(self.uf2).items():
            self.assertEqual(bytes(board.memory[address + offset] for offset in range(4096)), sector)
        self.assertEqual([address for command, address in board.log if command == 0x03], [START, START + 4096])
        self.assertEqual([address for command, address in board.log if command == 0x05], [START + 4096, START])
        self.assertEqual(steps, sorted(steps))

    def test_a_board_that_does_not_keep_the_data_is_not_restarted(self):
        board = FakeBoard(broken=True)
        with fake_usb(board), self.assertRaisesRegex(firmware.FirmwareError, "verify"):
            firmware.flash(None, lambda *_: None, self.uf2)
        self.assertFalse(board.rebooted)

    def test_only_touches_raspberry_pi_boards(self):
        port = self.folder / "ttyACM0"
        port.touch()
        device = self.folder / "devices" / "1-2.3"
        (device / "1-2.3:1.0").mkdir(parents=True)
        (self.folder / "tty" / "ttyACM0").mkdir(parents=True)
        (self.folder / "tty" / "ttyACM0" / "device").symlink_to(device / "1-2.3:1.0")
        (device / "idVendor").write_text("2e8a\n")
        self.assertEqual(firmware.usb_port_of(str(port), self.folder / "tty"), "1-2.3")
        (device / "idVendor").write_text("07fd\n")
        with self.assertRaisesRegex(firmware.FirmwareError, "not an RP2040"):
            firmware.usb_port_of(str(port), self.folder / "tty")
        with self.assertRaisesRegex(firmware.FirmwareError, "plugged in"):
            firmware.usb_port_of(str(self.folder / "gone"), self.folder / "tty")


class PressTest(unittest.TestCase):
    def run_events(self, version, long_gcode, *events):
        button = SimpleNamespace(long_press_gcode=long_gcode, long_press_websocket_message=None)
        done = []
        router = PressRouter({"a": {1: [button]}}, lambda _mcu: version, lambda _mcu, _id, long: done.append(long))
        for event in events:
            router.handle("a", 1, event)
        return done

    def test_short_and_long(self):
        new = (0, 1, 0)
        self.assertEqual(self.run_events(new, "X", "pressed"), [])
        self.assertEqual(self.run_events(new, "X", "pressed", "released"), [False])
        self.assertEqual(self.run_events(new, "X", "pressed", "long", "released"), [True])
        self.assertEqual(self.run_events(new, "X", "released"), [])

    def test_without_a_long_action_it_acts_at_once(self):
        self.assertEqual(self.run_events((0, 1, 0), None, "pressed"), [False])
        self.assertEqual(self.run_events((0, 1, 0), None, "pressed", "long", "released"), [False])

    def test_old_firmware_only_has_short_presses(self):
        self.assertEqual(self.run_events((0, 0, 1), "X", "pressed", "pressed"), [False, False])
        self.assertEqual(self.run_events((0,), "X", "pressed"), [False])

    def test_lines_from_the_keypad(self):
        events = []
        connection = McuConnection(McuSpec("a", "/dev/x"), lambda *event: events.append(event))
        connection._rxbuf.extend(b"Hotkey Companion Firmware V0.1.0\r\nOK\r\npressed 3\r\nlong 3\nreleased 3\nLED_PIN 3\nlong x\n")
        connection._process_rx_lines()
        self.assertEqual(events, [("a", 3, "pressed"), ("a", 3, "long"), ("a", 3, "released")])
        self.assertEqual(connection.firmware_version, "0.1.0")


class ReconnectTest(unittest.TestCase):
    """A pseudo terminal behind a link stands in for the keypad and its /dev/serial/by-id name."""

    def plug_in(self, link):
        master, slave = pty.openpty()
        tty.setraw(slave)
        link.symlink_to(os.ttyname(slave))
        os.close(slave)
        return master

    def read_until(self, master, wanted):
        got, end = b"", time.monotonic() + 5
        while wanted not in got and time.monotonic() < end:
            if select.select([master], [], [], 0.1)[0]:
                try:
                    got += os.read(master, 999)
                except OSError:  # nobody has opened it yet
                    time.sleep(0.02)
        self.assertIn(wanted, got)

    def test_waits_for_the_keypad_and_finds_it_again(self):
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(mcu_serial, "RETRY_SECONDS", 0.05), \
                mock.patch("builtins.print") as printed:
            config, link = Path(folder) / "x.cfg", Path(folder) / "keypad"
            config.write_text(f"[mcu a]\nserial: {link}\ncolor_all: 112233\n")
            ready = []
            bus = mcu_serial.MultiMcuSerial(startup_delay=0)
            bus.set_ready_callback(ready.append)
            bus.configure_static_from_config(load_config(config))
            bus.connect({"a": McuSpec("a", str(link))})
            self.addCleanup(bus.disconnect)
            time.sleep(0.3)
            self.assertFalse(bus.isConnected("a"))
            self.assertEqual(printed.call_count, 1)  # said once, not on every try
            bus.colorAll("FFFFFF")  # dropped: it would be out of date later

            master = self.plug_in(link)
            self.read_until(master, b"VERSION\nSET_CONFIG\nSET_ALL C=112233\n")
            link.unlink()
            os.close(master)
            end = time.monotonic() + 5
            while bus.isConnected("a") and time.monotonic() < end:
                time.sleep(0.02)
            self.assertFalse(bus.isConnected("a"))

            master = self.plug_in(link)
            self.addCleanup(os.close, master)
            self.read_until(master, b"SET_ALL C=112233\n")
            time.sleep(0.1)
            self.assertEqual(ready, ["a", "a"])


class KeypadConfigTest(unittest.TestCase):
    def load(self, options):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "x.cfg"
            path.write_text(f"[mcu a]\nserial: /dev/x\n{options}\n")
            return load_config(path).mcus["a"]

    def test_the_command_for_the_firmware(self):
        self.assertEqual(setup_command(self.load("")), "SET_CONFIG")
        self.assertEqual(
            setup_command(self.load("button_pins: 4, 5\nled_pin: 0\nleds_per_button: 1\nbrightness: 0\nlong_press_ms: 900")),
            "SET_CONFIG PINS=4,5 LED_PIN=0 LEDS_PER_BUTTON=1 BRIGHTNESS=0 LONG_PRESS_MS=900")

    def test_the_hbb(self):
        hbb = "SET_CONFIG PINS=25,26,27,19,18,13,12 LED_PIN=20 LEDS_PER_BUTTON=1"
        self.assertEqual(setup_command(self.load("board: btt_hbb")), hbb)
        self.assertEqual(setup_command(self.load("board: BTT_HBB\nled_pin: 0")), hbb.replace("LED_PIN=20", "LED_PIN=0"))
        for options in ("board: nope", "board: btt_hbb\nled_pin: 25", "board: btt_hbb\nbutton_pins: 20"):
            with self.subTest(options), self.assertRaises(ConfigError):
                self.load(options)

    def test_every_layout_has_each_button_once(self):
        for name, board in BOARDS.items():
            if board["layout"]:
                with self.subTest(name):
                    placed = sorted(number for row in board["layout"] for number in row)
                    self.assertEqual(placed, list(range(len(board["button_pins"]))))

    def test_wrong_wiring_is_refused(self):
        for options in ("button_pins: 2, 2", "button_pins: 2, 30", "button_pins: 2,", "button_pins: 28, 29",
                        "led_pin: 2", "led_pin: 30", "brightness: 256", "leds_per_button: 0", "long_press_ms: 5"):
            with self.subTest(options), self.assertRaises(ConfigError):
                self.load(options)


if __name__ == "__main__":
    unittest.main()
