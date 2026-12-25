"""The settings page's side of hotkey-companion.cfg: what the page shows, and saving its changes.

Moonraker's component (moonraker/hotkey_companion_web.py) and the test server (scripts/web-dev.py) use
this, so it needs nothing but the standard library and confighelper. The file is edited in place: comments,
order and unknown options stay. Every change is read back with load_config before it replaces the file, so
the page cannot save a config the companion would not start with.
"""

from __future__ import annotations

import configparser
import json
import os
import re
import shutil
import tempfile
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

from .confighelper import (
    BOARDS, DEFAULT_BOARD, FIRMWARE_DEFAULTS, LAST_PIN, MCU_LIMITS, ButtonConfig, ConfigError, HotkeyConfig, McuConfig,
    MoonrakerConfig, load_config,
)

Values = Dict[str, str]
SectionId = Tuple[str, str]  # ("button", "estop"); the name is empty for [moonraker]

# What the LED of a button can show, and the options that belong to it.
_ON_OFF = ("led_active_color", "led_inactive_color")
LED_STATES: Tuple[Dict[str, Any], ...] = (
    {"value": "static", "label": "Always the same", "fields": ("led_color",)},
    {"value": "homed", "label": "Axis homed", "fields": ("led_axis", *_ON_OFF)},
    {"value": "output", "label": "Output pin", "fields": ("led_output", "led_threshold", *_ON_OFF)},
    {"value": "fan", "label": "Fan", "fields": ("led_fan", "led_threshold", *_ON_OFF)},
    {"value": "heater", "label": "Heater", "fields": ("led_heater", "led_threshold", *_ON_OFF)},
    {"value": "z_tilt", "label": "Z tilt applied", "fields": _ON_OFF},
    {"value": "quad_gantry_level", "label": "Quad gantry level applied", "fields": _ON_OFF},
    {"value": "bed_mesh", "label": "Bed mesh loaded", "fields": _ON_OFF},
)
LED_STATE_ALIASES = {"qgl": "quad_gantry_level"}
AXES = ("x", "y", "z", "all")

MOONRAKER_KEYS = ("host", "port")
MCU_KEYS = ("serial", "color_all", "color_busy", "board", "button_pins", *MCU_LIMITS)
MCU_LABELS = {
    "led_pin": "The LED pin", "leds_per_button": "The number of LEDs", "brightness": "The brightness",
    "long_press_ms": "The long press time",
}
QUOTED_KEYS = ("gcode", "websocket_message", "long_press_gcode", "long_press_websocket_message")
BUTTON_KEYS = (
    "mcu", "button_id", "led_state", "led_color", "led_active_color", "led_inactive_color", "led_busy_color",
    "led_axis", "led_output", "led_fan", "led_heater", "led_threshold", *QUOTED_KEYS,
)
# Older spellings load_config still reads; they go when the page writes the option.
KEY_ALIASES = {"led_heater": ("led_header",), "led_threshold": ("led_threshould",)}

_NAME_RE = re.compile(r"\w[\w .+-]{0,39}")
_HOST_RE = re.compile(r"[A-Za-z0-9._-]{1,253}|\[[0-9A-Fa-f:]+\]")
_COLOR_RE = re.compile(r"[0-9A-F]{6}")
_COMMENT_RE = re.compile(r"(?:^|(?<=\s))[#;]")
_HEADER_RE = re.compile(r"\[(.+)\]")

_write_lock = threading.Lock()


class SettingsError(ValueError):
    """A value the companion could not use; `field` says which one."""

    def __init__(self, field: str, message: str) -> None:
        super().__init__(message)
        self.field = field


# -- what the page shows -----------------------------------------------------------------------------------

def _load(config_file: Path) -> HotkeyConfig:
    if not config_file.exists():
        return HotkeyConfig(moonraker=MoonrakerConfig(), mcus={}, buttons={})
    try:
        return load_config(config_file)
    except (ConfigError, configparser.Error, UnicodeDecodeError) as error:
        raise SettingsError("config", f"{config_file.name} cannot be read: {error}") from error


def _button_values(button: ButtonConfig) -> Values:
    values = {}
    for key in BUTTON_KEYS:
        value = getattr(button, key)
        if value is None:
            values[key] = ""
        elif key.endswith("websocket_message"):
            values[key] = json.dumps(value, ensure_ascii=False)
        elif isinstance(value, float):
            values[key] = f"{value:g}"
        else:
            values[key] = str(value)
    values["led_state"] = LED_STATE_ALIASES.get(values["led_state"], values["led_state"])
    return values


def _mcu_values(mcu: McuConfig) -> Values:
    values = {key: "" if getattr(mcu, key) is None else str(getattr(mcu, key)) for key in MCU_KEYS}
    values["button_pins"] = _pin_list(mcu.button_pins or ())
    return values


def _pin_list(pins: Iterable[int]) -> str:
    return ", ".join(map(str, pins))


def _all_values(config: HotkeyConfig) -> Dict[SectionId, Values]:
    return {
        ("moonraker", ""): {key: str(getattr(config.moonraker, key)) for key in MOONRAKER_KEYS},
        **{("mcu", name): _mcu_values(mcu) for name, mcu in config.mcus.items()},
        **{("button", name): _button_values(button) for name, button in config.buttons.items()},
    }


def state(config_file: Path) -> Dict[str, Any]:
    values = _all_values(_load(config_file))
    return {
        "moonraker": values[("moonraker", "")],
        "mcus": [{"name": name, **item} for (kind, name), item in values.items() if kind == "mcu"],
        "buttons": [{"name": name, **item} for (kind, name), item in values.items() if kind == "button"],
        "led_states": LED_STATES,
        "mcu_defaults": {key: str(value) for key, value in FIRMWARE_DEFAULTS.items()},
        "boards": [{
            "value": name, "label": board["label"], "layout": board["layout"],
            "button_pins": _pin_list(board["button_pins"]),
            "led_pin": str(board["led_pin"]), "leds_per_button": str(board["leds_per_button"]),
        } for name, board in BOARDS.items()],
        "last_pin": LAST_PIN,
        "config_file": str(config_file),
    }


# -- checking what the page sent -----------------------------------------------------------------------------

def _text(item: Dict[str, Any], key: str) -> str:
    value = item.get(key)
    return "" if value is None else str(value).strip()


def _single_line(item: Dict[str, Any], key: str, label: str) -> str:
    text = _text(item, key)
    if "\n" in text or "\r" in text:
        raise SettingsError(key, f"{label} must be a single line")
    return text


def _required(item: Dict[str, Any], key: str, label: str) -> str:
    text = _single_line(item, key, label)
    if not text:
        raise SettingsError(key, f"{label} is missing")
    return text


def _name(item: Dict[str, Any]) -> str:
    name = _required(item, "name", "The name")
    if not _NAME_RE.fullmatch(name):
        raise SettingsError("name", "The name takes letters, numbers, spaces and . + - _ (at most 40)")
    return name


def _whole_number(item: Dict[str, Any], key: str, label: str, low: int, high: int) -> str:
    text = _required(item, key, label)
    if not re.fullmatch(r"[0-9]{1,6}", text) or not low <= int(text) <= high:
        raise SettingsError(key, f"{label} must be a whole number from {low} to {high}")
    return str(int(text))


def _color(item: Dict[str, Any], key: str, required: bool = False) -> str:
    color = _text(item, key).lstrip("#").upper()
    if not color and not required:
        return ""
    if not _COLOR_RE.fullmatch(color):
        raise SettingsError(key, "A color has six hex digits, like FF8800")
    return color


def _clean_moonraker(item: Dict[str, Any]) -> Values:
    host = _required(item, "host", "The host")
    if not _HOST_RE.fullmatch(host):
        raise SettingsError("host", "Only a host name or an IP address, like 127.0.0.1")
    return {"host": host, "port": _whole_number(item, "port", "The port", 1, 65535)}


def _pins(item: Dict[str, Any]) -> Tuple[int, ...]:
    text = _single_line(item, "button_pins", "The button pins")
    parts = [part.strip() for part in text.split(",")] if text else []
    if not all(re.fullmatch(r"[0-9]{1,2}", part) and int(part) <= LAST_PIN for part in parts):
        raise SettingsError("button_pins", f"The pins are GPIO numbers from 0 to {LAST_PIN}, like 2, 3, 4")
    pins = tuple(int(part) for part in parts)
    if len(set(pins)) != len(pins):
        raise SettingsError("button_pins", "Two buttons have the same GPIO")
    return pins


def _clean_mcu(item: Dict[str, Any]) -> Values:
    board = _text(item, "board") or DEFAULT_BOARD
    if board not in BOARDS:
        raise SettingsError("board", f"Unknown board {board}")
    pins = _pins(item)
    numbers = {key: _whole_number(item, key, MCU_LABELS[key], low, high) if _text(item, key) else ""
               for key, (low, high) in MCU_LIMITS.items()}
    led_pin = int(numbers["led_pin"] or BOARDS[board]["led_pin"])
    if led_pin in (pins or BOARDS[board]["button_pins"]):
        raise SettingsError("led_pin", f"GPIO {led_pin} is already used for a button")
    return {
        "board": board,
        "button_pins": _pin_list(pins),
        **numbers,
        "serial": _required(item, "serial", "The serial port"),
        "color_all": _color(item, "color_all", required=True),
        "color_busy": _color(item, "color_busy", required=True),
    }


def _threshold(item: Dict[str, Any]) -> str:
    text = _single_line(item, "led_threshold", "The threshold")
    if not text:
        return ""
    if not re.fullmatch(r"-?[0-9]{1,6}(\.[0-9]{1,4})?", text):
        raise SettingsError("led_threshold", "The threshold must be a number, like 0.5")
    return f"{float(text):g}"


def _gcode(item: Dict[str, Any], key: str) -> str:
    lines = (line.strip() for line in _text(item, key).splitlines())
    return "\n".join(line for line in lines if line)


def _websocket_message(item: Dict[str, Any], key: str) -> str:
    text = _text(item, key)
    if not text:
        return ""
    try:
        message = json.loads(text)
    except ValueError as error:
        raise SettingsError(key, f"This is not valid JSON: {error}") from None
    if not isinstance(message, dict) or not isinstance(message.get("method"), str) or not message["method"]:
        raise SettingsError(key, 'The message needs a method, like {"method": "printer.emergency_stop"}')
    return json.dumps(message, ensure_ascii=False)


def _clean_button(item: Dict[str, Any], mcus: Dict[str, Any]) -> Values:
    values = dict.fromkeys(BUTTON_KEYS, "")
    values["mcu"] = _required(item, "mcu", "The keypad")
    if values["mcu"] not in mcus:
        raise SettingsError("mcu", f"There is no keypad called {values['mcu']}")
    values["button_id"] = _whole_number(item, "button_id", "The button number", 0, 255)

    led_state = _required(item, "led_state", "The LED mode")
    fields = next((known["fields"] for known in LED_STATES if known["value"] == led_state), None)
    if fields is None:
        raise SettingsError("led_state", f"Unknown LED mode {led_state}")
    values["led_state"] = led_state
    values["led_busy_color"] = _color(item, "led_busy_color")
    # Only the options of this mode: the others would do nothing in the file.
    for key in fields:
        if key.endswith("_color"):
            values[key] = _color(item, key)
        elif key == "led_threshold":
            values[key] = _threshold(item)
        elif key == "led_axis":
            values[key] = _required(item, key, "The axis").lower()
            if values[key] not in AXES:
                raise SettingsError(key, f"The axis must be one of {', '.join(AXES)}")
        else:
            values[key] = _required(item, key, "The name in Klipper")

    for key in QUOTED_KEYS:
        values[key] = _gcode(item, key) if key.endswith("gcode") else _websocket_message(item, key)
    return values


# -- editing the file in place -------------------------------------------------------------------------------

@dataclass
class _Entry:
    key: str
    start: int
    end: int  # after its last continuation line


@dataclass
class _Block:
    section: SectionId
    start: int
    end: int
    entries: List[_Entry]

    @property
    def content_end(self) -> int:
        return self.entries[-1].end if self.entries else self.start + 1


def _section_id(header: str) -> SectionId:
    """The section as load_config sees it: `[mcu primary]` is ("mcu", "primary")."""
    kind, separator, name = header.partition(" ")
    if separator and kind.lower() in ("mcu", "button"):
        return kind.lower(), name.strip()
    return header, ""


def _blocks(lines: List[str]) -> List[_Block]:
    """The sections and options of the file, split up the way configparser does it."""
    blocks: List[_Block] = []
    entry: Optional[_Entry] = None
    indent = 0
    for index, line in enumerate(lines):
        code = _COMMENT_RE.split(line, maxsplit=1)[0].rstrip()
        if not code.strip():
            continue
        line_indent = len(code) - len(code.lstrip())
        if entry is not None and line_indent > indent:
            entry.end = index + 1
            continue
        indent = line_indent
        header = _HEADER_RE.match(code.strip())
        if header:
            if blocks:
                blocks[-1].end = index
            blocks.append(_Block(_section_id(header.group(1)), index, len(lines), []))
            entry = None
        elif blocks:
            entry = _Entry(re.split(r"[=:]", code, maxsplit=1)[0].strip().lower(), index, index + 1)
            blocks[-1].entries.append(entry)
    return blocks


def _entry_lines(key: str, value: str) -> List[str]:
    if "\n" in value:
        return [f"{key}:", *(f"  {line}" for line in value.split("\n"))]
    if key in QUOTED_KEYS:
        return [f"{key}: '{value}'"]
    return [f"{key}: {value}"]


def _header(section: SectionId) -> str:
    return f"[{' '.join(part for part in section if part)}]"


def _set_values(lines: List[str], section: SectionId, changes: Values) -> None:
    """Set these options; an empty value takes the option out."""
    if not any(block.section == section for block in _blocks(lines)):
        while lines and not lines[-1].strip():
            lines.pop()
        lines += [*([""] if lines else []), _header(section)]
    for key, value in changes.items():
        names = (key, *KEY_ALIASES.get(key, ()))
        blocks = [block for block in _blocks(lines) if block.section == section]
        found = [entry for block in blocks for entry in block.entries if entry.key in names]
        position = found[0].start if found else blocks[-1].content_end
        for entry in reversed(found):
            del lines[entry.start:entry.end]
        if value:
            lines[position:position] = _entry_lines(key, value)


def _remove_section(lines: List[str], section: SectionId) -> None:
    for block in reversed([block for block in _blocks(lines) if block.section == section]):
        end = block.content_end
        while end < block.end and lines[end].strip():
            end += 1  # its own comments; those after a blank line belong to the next section
        while end < block.end and not lines[end].strip():
            end += 1
        del lines[block.start:end]


def _rename_section(lines: List[str], old: SectionId, new: SectionId) -> None:
    for block in _blocks(lines):
        if block.section == old:
            line = lines[block.start]
            comment = line[len(_COMMENT_RE.split(line, maxsplit=1)[0].rstrip()):]
            lines[block.start] = _header(new) + comment


def _write(config_file: Path, lines: List[str], expected: Dict[SectionId, Values], changed: SectionId) -> None:
    """Replace the file, but only when the companion reads exactly `expected` from the new one."""
    target = config_file.resolve()  # keep a symlinked config a symlink
    file = tempfile.NamedTemporaryFile(
        mode="w", encoding="utf-8", dir=target.parent, prefix=f".{target.name}.", delete=False)
    temporary = Path(file.name)
    try:
        with file:
            file.write("\n".join(lines) + "\n")
            file.flush()
            os.fsync(file.fileno())
        try:
            written = _all_values(load_config(temporary))
        except (ConfigError, configparser.Error) as error:
            raise SettingsError("config", f"The companion could not read this: {error}") from error
        if written != expected:
            before, after = expected.get(changed, {}), written.get(changed, {})
            field = next((key for key in before if before[key] != after.get(key)), "config")
            raise SettingsError(field, "This cannot be stored in the config: “#” or “;” after a space starts a "
                                       "comment, and quotes around the whole text are dropped")
        if target.exists():
            shutil.copymode(target, temporary)
        else:
            temporary.chmod(0o644)
        temporary.replace(target)
    finally:
        temporary.unlink(missing_ok=True)


# -- the page's requests -------------------------------------------------------------------------------------

def _save(config_file: Path, kind: str, item: Dict[str, Any], original: str) -> None:
    config = _load(config_file)
    values = _all_values(config)
    if kind == "moonraker":
        section, old, cleaned = (kind, ""), (kind, ""), _clean_moonraker(item)
    else:
        section = (kind, _name(item))
        old = (kind, original) if original else section
        if original and old not in values:
            raise SettingsError("name", f"{original} is no longer in the config: reload the page")
        if section in values and (not original or section != old):
            raise SettingsError("name", f"There is already one called {section[1]}")
        cleaned = _clean_mcu(item) if kind == "mcu" else _clean_button(item, config.mcus)

    text = config_file.read_text(encoding="utf-8") if config_file.exists() else ""
    lines = text.splitlines()
    before = values.get(old, {})
    if section != old:
        _rename_section(lines, old, section)
    _set_values(lines, section, {key: value for key, value in cleaned.items() if before.get(key, "") != value})

    expected = {(section if key == old else key): value for key, value in values.items()}
    expected[section] = cleaned
    if kind == "mcu" and section != old:  # its buttons move along
        for other, button in expected.items():
            if other[0] == "button" and button["mcu"] == old[1]:
                expected[other] = {**button, "mcu": section[1]}
                _set_values(lines, other, {"mcu": section[1]})
    if lines != text.splitlines():
        _write(config_file, lines, expected, section)


def _delete(config_file: Path, kind: str, name: str) -> None:
    values = _all_values(_load(config_file))
    section = (kind, name)
    if kind not in ("mcu", "button") or section not in values:
        raise SettingsError("name", f"{name} is no longer in the config: reload the page")
    if kind == "mcu":
        users = [other[1] for other, item in values.items() if other[0] == "button" and item["mcu"] == name]
        if users:
            raise SettingsError("name", f"Buttons still use {name}: {', '.join(users)}")
    lines = config_file.read_text(encoding="utf-8").splitlines()
    _remove_section(lines, section)
    del values[section]
    _write(config_file, lines, values, section)


def request(config_file: Path, body: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Answer the page: the state, after the change in `body` if there is one. Changes are
    {"kind": "moonraker" | "mcu" | "button", "item": {...}, "original": name of the one to change} or
    {"kind": ..., "delete": name}. A refused one answers {"error", "field"} and leaves the file alone."""
    try:
        if body is not None:
            kind, item = body.get("kind"), body.get("item")
            with _write_lock:
                if body.get("delete"):
                    _delete(config_file, str(kind), str(body["delete"]))
                elif kind in ("moonraker", "mcu", "button") and isinstance(item, dict):
                    _save(config_file, kind, item, str(body.get("original") or ""))
                else:
                    raise SettingsError("config", "Unknown request")
        return state(config_file)
    except SettingsError as error:
        return {"error": str(error), "field": error.field}
    except OSError as error:
        return {"error": f"{config_file} cannot be used: {error.strerror or error}", "field": "config"}
