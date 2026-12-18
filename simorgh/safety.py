"""Safety helpers: kill switch and secret redaction.

KillSwitch: Esc pressed twice within 1 s stops the agent (plus the mouse
corner failsafe). Pure logic here; the listener is optional.

Redaction: provider errors sometimes echo API keys back. Everything we print
goes through redact() first.
"""

import os
import re
import sys
import threading
import time

MARK = "[redacted]"

_SECRET_SHAPES = re.compile(
    r"(sk-[A-Za-z0-9_-]{8,}|AQ\.[A-Za-z0-9_-]{20,}|ghp_[A-Za-z0-9]{20,}"
    r"|Bearer\s+\S+|(?:api[_-]?key|token|password)\s*[=:]\s*\S+)",
    re.I,
)


def redact(text: str) -> str:
    """Replace key-shaped substrings with [redacted]. Never raises."""
    try:
        out = _SECRET_SHAPES.sub(MARK, str(text))
        for v in os.environ.values():
            if len(v) >= 12 and v in out:
                out = out.replace(v, MARK)
        return out
    except Exception:
        return MARK


class KillSwitch:
    """Esc pressed twice within `window_s` seconds stops everything."""

    def __init__(self, window_s: float = 1.0):
        self.window_s = window_s
        self._last_esc: float | None = None
        self._lock = threading.Lock()
        self._stopped = threading.Event()
        self.reason: str | None = None

    def on_escape(self, t: float | None = None) -> bool:
        t = time.time() if t is None else t
        with self._lock:
            if self._last_esc is not None and 0 <= t - self._last_esc <= self.window_s:
                self.trigger("Esc pressed twice")
                self._last_esc = None
                return True
            self._last_esc = t
            return False

    def trigger(self, reason: str) -> None:
        if not self._stopped.is_set():
            self.reason = reason
            self._stopped.set()
            release_held_keys()

    @property
    def stopped(self) -> bool:
        return self._stopped.is_set()


def release_held_keys() -> None:
    """Send keyup for every modifier — a killed agent must never leave a
    modifier stuck down (idea seen in the prior-art emergency-stop design)."""
    try:
        import pyautogui

        for key in ("shift", "ctrl", "alt", "win"):
            try:
                pyautogui.keyUp(key)
            except Exception:
                pass
    except Exception:
        pass


def start_keyboard_killswitch(kill: KillSwitch):
    """Install a global Esc listener (best-effort; never raises).
    NOTE: the listener must be .start()ed — an unstopped pynput Listener
    never fires (this was the silent kill-switch failure).
    ALSO: newer pynput calls the callback as on_press(key, injected) — a
    second positional param. A default-arg closure like (key, _kill=kill)
    would bind _kill to the injected bool and crash on the first real
    keypress, killing the listener again. Use a real closure instead."""
    try:
        from pynput import keyboard

        def on_press(key, *args):
            try:
                if key == keyboard.Key.esc and kill.on_escape():
                    return False  # stop the listener
            except Exception:
                pass  # a callback error must never kill the listener

        listener = keyboard.Listener(on_press=on_press, daemon=True)
        listener.start()
        return listener
    except Exception:
        return None


def start_stdin_killswitch(kill: KillSwitch):
    """Backup stop channel: typing 'stop' + Enter in the agent's terminal
    also triggers the kill switch (works even when global keyboard hooks
    are unavailable)."""
    def _watch():
        try:
            for line in sys.stdin:
                if line.strip().lower() in ("stop", "tavakof", "توقف"):
                    kill.trigger("'stop' typed in terminal")
                    break
        except Exception:
            pass

    t = threading.Thread(target=_watch, daemon=True)
    t.start()
    return t
