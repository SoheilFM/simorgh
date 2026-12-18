"""Windows input via SendInput (ctypes, no new dependencies).

Adopted from the prior-art study (internal):

- Unicode typing goes through SendInput with KEYEVENTF_UNICODE — one
  UTF-16 code unit per call, TYPE_GAP_S between calls. A single burst of
  unicode records drops characters in Windows 11 Notepad; measured gap
  from that project's 30/30 benchmark runs.
- \\n and \\t are sent as VK_RETURN / VK_TAB: most controls ignore
  KEYEVENTF_UNICODE for those.
- The dispatch result is checked: fewer events sent than requested means
  the target window may be elevated (UIPI) — the receipt must say so.
- Focus gate: raw ctypes reads the foreground window (pygetwindow hangs on
  some systems); the agent refuses to type when the expected app is not in
  front and cannot be brought back.
"""

import ctypes
import time

from ctypes import wintypes

user32 = ctypes.windll.user32
kernel32 = ctypes.windll.kernel32

INPUT_KEYBOARD = 1
KEYEVENTF_UNICODE = 0x0004
KEYEVENTF_KEYUP = 0x0002
VK_RETURN = 0x0D
VK_TAB = 0x09

TYPE_GAP_S = 0.015


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", wintypes.WORD),
        ("wScan", wintypes.WORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.POINTER(wintypes.ULONG)),
    ]


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", wintypes.LONG),
        ("dy", wintypes.LONG),
        ("mouseData", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.POINTER(wintypes.ULONG)),
    ]


class _INPUTUNION(ctypes.Union):
    # MOUSEINPUT must be present: Windows validates sizeof(INPUT) against the
    # full union (mouse variant is the largest member). Omitting it yields a
    # smaller struct and SendInput silently rejects every event with 0.
    _fields_ = [("ki", KEYBDINPUT), ("mi", MOUSEINPUT)]


class INPUT(ctypes.Structure):
    _anonymous_ = ("u",)
    _fields_ = [("type", wintypes.DWORD), ("u", _INPUTUNION)]


def _key_input(scan: int, flags: int) -> INPUT:
    inp = INPUT()
    inp.type = INPUT_KEYBOARD
    inp.ki = KEYBDINPUT(0, scan, flags, 0, None)
    return inp


def send_unicode_text(text: str) -> str:
    """Type any text (Persian, CJK, emoji, ASCII) through the keyboard stack.
    Returns a receipt; never touches the clipboard."""
    text = (text or "").replace("\r\n", "\n")
    sent_total, expected_total = 0, 0
    for n, ch in enumerate(text):
        if n:
            time.sleep(TYPE_GAP_S)
        inputs = []
        if ch in ("\n", "\r"):
            inputs += [_key_input(VK_RETURN, 0), _key_input(VK_RETURN, KEYEVENTF_KEYUP)]
        elif ch == "\t":
            inputs += [_key_input(VK_TAB, 0), _key_input(VK_TAB, KEYEVENTF_KEYUP)]
        else:
            units = ch.encode("utf-16-le")  # surrogate pairs stay in one call
            for i in range(0, len(units), 2):
                unit = units[i] | (units[i + 1] << 8)
                inputs.append(_key_input(unit, KEYEVENTF_UNICODE))
                inputs.append(_key_input(unit, KEYEVENTF_UNICODE | KEYEVENTF_KEYUP))
        expected_total += len(inputs)
        sent = user32.SendInput(len(inputs), (INPUT * len(inputs))(*inputs), ctypes.sizeof(INPUT))
        sent_total += sent
    if sent_total < expected_total:
        return (f"typed {len(text)} chars with SendInput but only {sent_total}/{expected_total} "
                f"events accepted — target window may be elevated (UIPI)")
    return f"typed {len(text)} chars via SendInput unicode"


def foreground_rect() -> tuple[int, int, int, int] | None:
    """Real-screen rect of the foreground window, or None."""
    try:
        import ctypes
        import ctypes.wintypes as wt

        u32 = ctypes.windll.user32
        hwnd = u32.GetForegroundWindow()
        if not hwnd:
            return None
        r = wt.RECT()
        if not u32.GetWindowRect(hwnd, ctypes.byref(r)):
            return None
        return r.left, r.top, r.right, r.bottom
    except Exception:
        return None


def get_foreground_title() -> str:
    """Title of the foreground window, '' when unreadable."""
    hwnd = user32.GetForegroundWindow()
    if not hwnd:
        return ""
    length = user32.GetWindowTextLengthW(hwnd)
    buf = ctypes.create_unicode_buffer(length + 1)
    user32.GetWindowTextW(hwnd, buf, length + 1)
    return buf.value


def _find_window(needle: str):
    """First visible top-level window whose title contains needle (case-insensitive)."""
    result = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def cb(hwnd, _):
        if user32.IsWindowVisible(hwnd):
            length = user32.GetWindowTextLengthW(hwnd)
            if length:
                buf = ctypes.create_unicode_buffer(length + 1)
                user32.GetWindowTextW(hwnd, buf, length + 1)
                if needle.lower() in buf.value.lower():
                    rect = wintypes.RECT()
                    if user32.GetWindowRect(hwnd, ctypes.byref(rect)) and rect.right > rect.left:
                        result.append((hwnd, buf.value))
                        return False
        return True

    user32.EnumWindows(cb, 0)
    return result[0] if result else None


def ensure_focus(needle: str, timeout_s: float = 2.0) -> tuple[bool, str]:
    """Make sure a window matching `needle` owns the keyboard.

    Returns (ok, description). Best-effort activation; fail-closed for typing.
    """
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        title = get_foreground_title()
        if needle.lower() in title.lower():
            return True, f"foreground: {title!r}"
        found = _find_window(needle)
        if found:
            hwnd, wtitle = found
            user32.SetForegroundWindow(hwnd)  # best-effort (may be declined)
            time.sleep(0.3)
            title = get_foreground_title()
            if needle.lower() in title.lower():
                return True, f"refocused: {title!r}"
        time.sleep(0.3)
    return False, f"expected app {needle!r} is not in front (foreground: {get_foreground_title()!r})"
