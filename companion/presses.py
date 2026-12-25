"""Turns the keypads' button events into short and long presses."""

from __future__ import annotations

from typing import Any, Callable, Dict, List, Set, Tuple

LONG_PRESS_FIRMWARE = (0, 1, 0)  # the first firmware that says "released" and "long"

Version = Tuple[int, ...]


def has_long_action(button: Any) -> bool:
    return bool(button.long_press_gcode or button.long_press_websocket_message)


class PressRouter:
    """A button acts as soon as it is pressed. Only one with a long-press action waits: for "long", or for
    its release. Older firmware sends neither, so there every press is a short one."""

    def __init__(
            self,
            button_index: Dict[str, Dict[int, List[Any]]],
            firmware_version: Callable[[str], Version],
            run: Callable[[str, int, bool], None],  # (mcu, button, long)
    ) -> None:
        self._buttons = button_index
        self._firmware_version = firmware_version
        self._run = run
        self._held: Set[Tuple[str, int]] = set()

    def handle(self, mcu: str, button_id: int, event: str) -> None:
        key = (mcu, button_id)
        if event == "pressed":
            waits = any(has_long_action(button) for button in self._buttons.get(mcu, {}).get(button_id, []))
            if waits and self._firmware_version(mcu) >= LONG_PRESS_FIRMWARE:
                self._held.add(key)
            else:
                self._run(mcu, button_id, False)
        elif key in self._held:  # "long" or "released", whichever comes first
            self._held.discard(key)
            self._run(mcu, button_id, event == "long")
