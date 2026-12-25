"""The settings page's changes to hotkey-companion.cfg. Run: python3 -m unittest discover tests"""

import stat
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from companion import settings  # noqa: E402
from companion.confighelper import load_config  # noqa: E402

CONFIG = """# my keypad
[mcu primary]
serial: /dev/ttyACM0  # front
color_all: ff8800

[moonraker]   # local
port: 7125
debug: True

[button light]
mcu: primary
button_id: 4
led_state: output
led_output: CHAMBERLIGHT
led_threshould: 0.5
# toggles it
gcode: 'LIGHT'

# the red one
[button estop]
mcu: primary
button_id: 1
led_state: static
led_color: FF0000
websocket_message: '{"method": "printer.emergency_stop"}'
"""


class SettingsTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.file = Path(folder.name) / "hotkey-companion.cfg"
        self.file.write_text(CONFIG)

    def item(self, kind, name):
        return next(item for item in settings.state(self.file)[kind] if item["name"] == name)

    def save(self, kind, item, original=None):
        return settings.request(self.file, {"kind": kind, "item": item, "original": original})

    def assert_refused(self, answer, field):
        self.assertEqual(answer.get("field"), field, answer)
        self.assertEqual(self.file.read_text(), CONFIG)
        self.assertEqual([path.name for path in self.file.parent.iterdir()], [self.file.name])

    def test_saving_without_a_change_leaves_the_file_alone(self):
        for kind, name in (("mcu", "primary"), ("button", "light"), ("button", "estop")):
            self.assertNotIn("error", self.save(kind, self.item(f"{kind}s", name), name))
        self.assertNotIn("error", self.save("moonraker", settings.state(self.file)["moonraker"]))
        self.assertEqual(self.file.read_text(), CONFIG)

    def test_one_change_keeps_everything_else(self):
        self.save("button", {**self.item("buttons", "light"), "gcode": "LIGHT_ON"}, "light")
        self.assertEqual(self.file.read_text(), CONFIG.replace("'LIGHT'", "'LIGHT_ON'"))

    def test_the_old_spelling_is_replaced(self):
        self.save("button", {**self.item("buttons", "light"), "led_threshold": "0.2"}, "light")
        self.assertEqual(self.file.read_text(), CONFIG.replace("led_threshould: 0.5", "led_threshold: 0.2"))

    def test_another_led_mode_drops_the_options_of_the_old_one(self):
        self.save("button", {**self.item("buttons", "light"), "led_state": "static", "led_color": "#00ff00"}, "light")
        button = load_config(self.file).buttons["light"]
        self.assertEqual((button.led_state, button.led_color), ("static", "00FF00"))
        self.assertIsNone(button.led_output)
        self.assertNotIn("led_threshould", self.file.read_text())

    def test_new_button_with_several_lines_of_gcode(self):
        item = {"name": "park", "mcu": "primary", "button_id": 0, "led_state": "static", "gcode": "G28 X\n\n  M84\n"}
        self.assertNotIn("error", self.save("button", item))
        self.assertEqual(load_config(self.file).buttons["park"].gcode, "G28 X\nM84")
        self.save("button", {**self.item("buttons", "park"), "gcode": "G28"}, "park")
        self.assertEqual(self.file.read_text(), CONFIG + "\n[button park]\nmcu: primary\nbutton_id: 0\n"
                                                         "led_state: static\ngcode: 'G28'\n")

    def test_renaming_a_keypad_moves_its_buttons(self):
        self.save("mcu", {**self.item("mcus", "primary"), "name": "left"}, "primary")
        self.assertEqual({button.mcu for button in load_config(self.file).buttons.values()}, {"left"})
        self.assertIn("serial: /dev/ttyACM0  # front", self.file.read_text())

    def test_deleting_keeps_the_next_sections_comment(self):
        self.assertNotIn("error", settings.request(self.file, {"kind": "button", "delete": "light"}))
        start, end = CONFIG.index("[button light]"), CONFIG.index("# the red one")
        self.assertEqual(self.file.read_text(), CONFIG[:start] + CONFIG[end:])

    def test_a_keypad_in_use_cannot_be_deleted(self):
        self.assert_refused(settings.request(self.file, {"kind": "mcu", "delete": "primary"}), "name")

    def test_sections_given_twice_are_read_and_changed_as_one(self):
        self.file.write_text(CONFIG + "\n[button estop]\nled_color: 0000FF\n")
        self.assertEqual(self.item("buttons", "estop")["led_color"], "0000FF")
        self.assertNotIn("error", self.save("button", {**self.item("buttons", "estop"), "led_color": "00FF00"}, "estop"))
        self.assertEqual(load_config(self.file).buttons["estop"].led_color, "00FF00")
        settings.request(self.file, {"kind": "button", "delete": "estop"})
        self.assertNotIn("estop", load_config(self.file).buttons)

    def test_bad_values_are_refused(self):
        light = self.item("buttons", "light")
        for change, field in (
            ({"gcode": "M117 a ;b"}, "gcode"), ({"gcode": "G28\n; note"}, "gcode"), ({"gcode": "'quoted'"}, "gcode"),
            ({"button_id": "256"}, "button_id"), ({"button_id": ""}, "button_id"), ({"mcu": "nope"}, "mcu"),
            ({"led_state": "disco"}, "led_state"), ({"led_output": ""}, "led_output"),
            ({"led_output": "a\n[button x]"}, "led_output"), ({"led_threshold": "nan"}, "led_threshold"),
            ({"led_active_color": "red"}, "led_active_color"), ({"websocket_message": "{"}, "websocket_message"),
            ({"websocket_message": '{"params": {}}'}, "websocket_message"),
            ({"name": "a]b"}, "name"), ({"name": "estop"}, "name"), ({"name": ""}, "name"),
        ):
            with self.subTest(change):
                self.assert_refused(self.save("button", {**light, **change}, "light"), field)
        self.assert_refused(self.save("moonraker", {"host": "http://x/", "port": 7125}), "host")
        self.assert_refused(self.save("moonraker", {"host": "x", "port": 0}), "port")
        self.assert_refused(self.save("button", light), "name")
        self.assert_refused(self.save("button", light, "gone"), "name")
        self.assert_refused(settings.request(self.file, {"kind": "other", "item": {}}), "config")
        self.assert_refused(settings.request(self.file, {}), "config")

    def test_wiring_and_long_press_are_saved(self):
        mcu = {**self.item("mcus", "primary"), "button_pins": "4,5, 6", "led_pin": "7", "long_press_ms": 900}
        self.assertNotIn("error", self.save("mcu", mcu, "primary"))
        light = {**self.item("buttons", "light"), "long_press_gcode": "A\nB",
                 "long_press_websocket_message": '{"method": "x"}'}
        self.assertNotIn("error", self.save("button", light, "light"))
        config = load_config(self.file)
        self.assertEqual((config.mcus["primary"].button_pins, config.mcus["primary"].led_pin), ((4, 5, 6), 7))
        self.assertIsNone(config.mcus["primary"].brightness)
        self.assertEqual(config.buttons["light"].long_press_gcode, "A\nB")
        self.assertEqual(config.buttons["light"].long_press_websocket_message, {"method": "x"})
        self.save("mcu", {**self.item("mcus", "primary"), "button_pins": "", "led_pin": "", "long_press_ms": ""}, "primary")
        self.assertNotIn("_pin", self.file.read_text())

    def test_the_board_is_only_written_when_it_changes(self):
        mcu = self.item("mcus", "primary")
        self.assertEqual(mcu["board"], "fystec_hotkey")
        self.assertNotIn("error", self.save("mcu", {**mcu, "board": "btt_hbb"}, "primary"))
        self.assertEqual(self.file.read_text(), CONFIG.replace("color_all: ff8800\n", "color_all: ff8800\nboard: btt_hbb\n"))

    def test_wrong_wiring_is_refused(self):
        for change, field in (({"button_pins": "2,2"}, "button_pins"), ({"button_pins": "2,x"}, "button_pins"),
                              ({"button_pins": "31"}, "button_pins"), ({"led_pin": "2"}, "led_pin"),
                              ({"button_pins": "29"}, "led_pin"), ({"brightness": "-1"}, "brightness"),
                              ({"board": "nope"}, "board"), ({"board": "btt_hbb", "led_pin": "25"}, "led_pin")):
            with self.subTest(change):
                self.assert_refused(self.save("mcu", {**self.item("mcus", "primary"), **change}, "primary"), field)

    def test_a_broken_config_is_reported_and_not_overwritten(self):
        for broken in ("[button x]\nmcu: nope\nbutton_id: 1\nled_state: static\n", "no section\n"):
            self.file.write_text(broken)
            self.assertEqual(settings.request(self.file)["field"], "config")
            self.assertIn("error", self.save("mcu", {"name": "a", "serial": "/dev/x", "color_all": "000000",
                                                     "color_busy": "000000"}))
            self.assertEqual(self.file.read_text(), broken)

    def test_a_missing_config_is_created(self):
        self.file.unlink()
        self.assertEqual(settings.request(self.file)["mcus"], [])
        self.assertNotIn("error", self.save("mcu", {"name": "a", "serial": "/dev/x", "color_all": "000000",
                                                    "color_busy": "111111"}))
        self.assertEqual(load_config(self.file).mcus["a"].serial, "/dev/x")

    def test_mode_and_symlink_stay(self):
        self.file.chmod(0o640)
        link = self.file.with_name("link.cfg")
        link.symlink_to(self.file)
        self.assertNotIn("error", settings.request(link, {"kind": "button", "delete": "light"}))
        self.assertTrue(link.is_symlink())
        self.assertEqual(stat.S_IMODE(self.file.stat().st_mode), 0o640)
        self.assertNotIn("light", load_config(self.file).buttons)

    def test_every_button_of_the_example_survives_an_edit(self):
        self.file.write_text((ROOT / "example.cfg").read_text())
        for button in settings.state(self.file)["buttons"]:
            answer = self.save("button", {**button, "gcode": "M400\nM117 hi"}, button["name"])
            self.assertNotIn("error", answer)
        self.assertEqual({button.gcode for button in load_config(self.file).buttons.values()}, {"M400\nM117 hi"})


if __name__ == "__main__":
    unittest.main()
