from typing import Any, Dict, Tuple

from pynput.keyboard import Controller as KeyboardController, Key
from pynput.mouse import Button, Controller as MouseController


SPECIAL_KEY_MAP = {
    "enter": Key.enter,
    "return": Key.enter,
    "tab": Key.tab,
    "backspace": Key.backspace,
    "escape": Key.esc,
    "esc": Key.esc,
    "space": Key.space,
    "delete": Key.delete,
    "insert": Key.insert,
    "home": Key.home,
    "end": Key.end,
    "page_up": Key.page_up,
    "page_down": Key.page_down,
    "up": Key.up,
    "down": Key.down,
    "left": Key.left,
    "right": Key.right,
    "shift": Key.shift,
    "ctrl": Key.ctrl,
    "control": Key.ctrl,
    "alt": Key.alt,
    "meta": Key.cmd,
    "cmd": Key.cmd,
    "caps_lock": Key.caps_lock,
    "f1": Key.f1,
    "f2": Key.f2,
    "f3": Key.f3,
    "f4": Key.f4,
    "f5": Key.f5,
    "f6": Key.f6,
    "f7": Key.f7,
    "f8": Key.f8,
    "f9": Key.f9,
    "f10": Key.f10,
    "f11": Key.f11,
    "f12": Key.f12,
}

BUTTON_MAP = {
    "left": Button.left,
    "right": Button.right,
    "middle": Button.middle,
}


class InputInjector:
    """Injeta eventos de mouse e teclado no sistema operacional do host."""

    def __init__(self, bounds: Tuple[int, int, int, int]) -> None:
        self._mouse = MouseController()
        self._keyboard = KeyboardController()
        self._bounds = bounds

    def update_bounds(self, bounds: Tuple[int, int, int, int]) -> None:
        self._bounds = bounds

    def handle_mouse(self, event: Dict[str, Any]) -> None:
        action = event.get("action")
        nx = max(0.0, min(1.0, float(event.get("x", 0.0))))
        ny = max(0.0, min(1.0, float(event.get("y", 0.0))))
        left, top, width, height = self._bounds
        px = int(left + nx * width)
        py = int(top + ny * height)

        if action == "move":
            self._mouse.position = (px, py)
        elif action == "press":
            self._mouse.position = (px, py)
            btn = BUTTON_MAP.get(event.get("button", "left"), Button.left)
            self._mouse.press(btn)
        elif action == "release":
            self._mouse.position = (px, py)
            btn = BUTTON_MAP.get(event.get("button", "left"), Button.left)
            self._mouse.release(btn)
        elif action == "scroll":
            self._mouse.position = (px, py)
            dx = int(event.get("dx", 0))
            dy = int(event.get("dy", 0))
            self._mouse.scroll(dx, dy)

    def handle_key(self, event: Dict[str, Any]) -> None:
        action = event.get("action")
        key_name = str(event.get("key", ""))
        if not key_name:
            return

        target: Any = SPECIAL_KEY_MAP.get(key_name.lower())
        if target is None:
            target = key_name[0] if len(key_name) == 1 else None
        if target is None:
            return

        try:
            if action == "press":
                self._keyboard.press(target)
            elif action == "release":
                self._keyboard.release(target)
        except Exception:
            pass
