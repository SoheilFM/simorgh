"""Action execution layer: turns model decisions into real input events.

Coordinates arrive in the downscaled screenshot space and are converted
back to real screen coordinates before dispatch.

Design rules pulled from the prior-art survey (docs/RESEARCH-similar-projects.md):
- `open` launches apps via the OS and waits for real keyboard focus — typing
  into an unfocused window silently loses the text.
- Clicks run a stale-target check: the exact region the model acted on is
  re-captured moments before dispatch and diffed against the frame the model
  actually saw. A changed region aborts the action instead of clicking blind.
- Non-Latin text (Persian, CJK) goes through the clipboard — pyautogui
  cannot produce those letters at all.
"""

import json
import os
import platform
import re as _re2
import subprocess
import threading
import time
from pathlib import Path

import pyautogui

from . import wininput as _focus

pyautogui.FAILSAFE = True  # slam mouse to the top-left corner to abort

Actions = dict

# Actions that are destructive enough to deserve extra care in future gating
DESTRUCTIVE = {"key"}  # hotkeys can trigger deletions, sends, shutdowns

# Safety gate (idea from the prior-art study): a type/press deny list.
# Refused actions return receipts and never reach the OS.
import re as _re

_DENY_TYPE_RE = _re.compile(
    r"(\brm\s+-[rf]|\bdel\s+/[sq]|\brd\s+/s|\bformat\s+[a-z]:|\bshutdown\b|\bdiskpart\b"
    r"|\breg\s+delete|\bmkfs\b|\bcipher\s+/w|\bRemove-Item\b.*-Recurse|\btaskkill\s+/f"
    r"|\bdd\s+if=|\bchmod\s+-R\s+777\s+/|>\s*/dev/sd[a-z])",
    _re.I,
)
_DENY_KEY = {"shift+delete", "alt+f4+shift"}


def _gate(action: Actions) -> str | None:
    """Return a refusal receipt, or None to allow. Fail-closed on matches."""
    if action.get("type") == "type":
        m = _DENY_TYPE_RE.search(str(action.get("text", "")))
        if m:
            return f"refused: destructive command pattern {m.group()!r} in text"
    if action.get("type") == "key" and str(action.get("key", "")).lower() in _DENY_KEY:
        return f"refused: destructive key combo {action.get('key')!r}"
    return None


def execute(action: Actions, scale: float, delay: float, frame=None, expected: str | None = None,
            guide: bool = False) -> str:
    """Run one action, return a short human-readable receipt.

    `frame` is the PIL image the model based its decision on; when provided,
    click actions are guarded against a changed screen.
    `expected` is the app name recorded from the last `open` action; typing
    is refused when that app is not the foreground window.
    In guide mode nothing reaches the OS: the action is only drawn as an
    on-screen overlay so a human can follow the plan themselves.
    """
    refusal = _gate(action)
    if refusal:
        return refusal
    kind = action.get("type")
    if guide and kind in ("click", "type", "clipboard_type", "key", "scroll",
                          "drag", "open"):
        from . import overlay

        note = str(action.get("text") or action.get("app") or action.get("key") or "")
        if kind == "click":
            x, y = _to_real(action, scale)
        elif kind == "drag":
            x, y = _to_real(action.get("from", action), scale)
        elif kind == "scroll":
            x, y = pyautogui.position()
        else:
            x, y = pyautogui.position()
        overlay.show(x, y, ("↑ " + note) if note else "●")
        return f"guide: would {kind} here — follow the overlay"
    time.sleep(delay)
    if kind == "click" and frame is not None:
        verdict = stale_target_check(action, scale, frame)
        if verdict != "ok":
            return verdict  # "stale: ..." — treat as failed receipt, re-observe
    if kind in ("type", "clipboard_type"):
        return _DISPATCH[kind](action, scale, expected)
    return _DISPATCH[kind](action, scale)


def execute_batch(batch: list[Actions], scale: float, delay: float, frame=None,
                  expected: str | None = None, guide: bool = False) -> list[str]:
    """Run a batch of actions in order; stop after 'done' or on refusal/stale.

    `expected` is the app recorded from the last `open` action (persists
    across batches — the keyboard gate refuses to type anywhere else);
    an `open` inside this batch updates it before the typing runs.
    """
    receipts: list[str] = []
    for action in batch:
        if action.get("type") == "open":
            expected = str(action.get("app", "")).split(".")[0]
        receipt = execute(action, scale, delay, frame, expected, guide=guide)
        receipts.append(receipt)
        if action.get("type") == "done" or receipt.startswith(("stale", "refused")):
            break
    return receipts


_stale_streak = 0  # consecutive stale blocks across the run (module-level on purpose)


def stale_target_check(action: Actions, scale: float, frame) -> str:
    """Re-capture the region around the click target and diff it against the
    frame the model saw. Returns 'ok' or a reason string starting with 'stale:'.

    Live failure this guards against: on animated pages (carousels, video
    previews) EVERY region flickers, so the plain diff blocks every click
    forever and the agent spins until max steps. Fix, idea adapted from
    the prior-art thumbnail change-gate: distinguish a real UI change from
    ambient animation by taking TWO fresh frames 150 ms apart —
    if those differ from each other, the region is animated, not new.
    A backstop allows the click anyway after repeated blocks.
    """
    global _stale_streak
    from . import screen

    try:
        x, y = _to_real(action, scale)
        radius = 24  # real-screen pixels around the target
        fresh1 = screen.capture_frame()
        box_model = (
            max(0, round(action["x"]) - round(radius / scale)),
            max(0, round(action["y"]) - round(radius / scale)),
            round(action["x"]) + round(radius / scale),
            round(action["y"]) + round(radius / scale),
        )
        mean = screen.crop_diff(frame, fresh1, box_model)
        if mean <= 12.0:
            _stale_streak = 0
            return "ok"
        # changed vs the decision frame — but is it a REAL change?
        time.sleep(0.15)
        fresh2 = screen.capture_frame()
        ambient = screen.crop_diff(fresh1, fresh2, box_model)
        if ambient >= 6.0:
            _stale_streak = 0
            return "ok"  # continuously animating region — safe to click
        _stale_streak += 1
        if _stale_streak >= 3:
            _stale_streak = 0
            return (f"ok: clicked despite change diff {mean:.1f} "
                    f"(stale guard suppressed after repeated blocks)")
        return f"stale: target region changed (diff {mean:.1f}), re-observing"
    except Exception:
        return "ok"  # guard must never break the loop; perception is best-effort


def _to_real(point: dict, scale: float) -> tuple[int, int]:
    return round(point["x"] * scale), round(point["y"] * scale)


def _click(a: Actions, scale: float) -> str:
    x, y = _to_real(a, scale)
    pyautogui.click(x, y, clicks=2 if a.get("button") == "double" else 1)
    return f"clicked ({x}, {y})"


def _type(a: Actions, scale: float, expected: str | None = None) -> str:
    """Unicode typing through the keyboard stack — works for Persian/CJK too.

    Two known failure modes, both verified live:
    1. Chromium apps ignore synthetic KEYEVENTF_UNICODE events until a real
       mouse click inside the window creates a user activation — accepted
       events then land nowhere.
    2. Full-screen diffs are polluted by other windows.

    So: diff ONLY the foreground window's rect after typing; if nothing
    landed, re-click at the current mouse position (the model's last click =
    the caret spot) to create the activation, then select-all + paste.
    """
    if expected:
        ok, desc = _focus.ensure_focus(expected, timeout_s=2.0)
        if not ok:
            return f"refused: {desc}; nothing typed"
    from . import screen

    pre = screen.capture_frame()
    msg = _focus.send_unicode_text(a["text"])
    time.sleep(0.35)
    try:
        rect = _focus.foreground_rect()
        post = screen.capture_frame()
        changed = True
        if rect:
            l, t, r, b = rect
            box = (max(0, l), max(0, t), max(l + 1, r), max(t + 1, b))
            changed = screen.crop_diff(pre, post, box) >= 0.5
        if not changed:
            # nothing landed — create user activation, then paste
            import pyperclip

            pyautogui.click()  # current mouse pos = the field the model just clicked
            time.sleep(0.25)
            pyperclip.copy(str(a["text"]))
            pyautogui.hotkey("ctrl", "a")
            time.sleep(0.15)
            pyautogui.hotkey("ctrl", "v")
            return (f"{msg}; app ignored the events (no user activation) → "
                    f"re-clicked the field and pasted via clipboard instead")
    except Exception:
        pass  # perception is best-effort; keep the plain receipt
    return msg


def _clipboard_type(a: Actions, scale: float, expected: str | None = None) -> str:
    """Paste alternative for apps that reject synthetic unicode events."""
    import pyperclip

    if expected:
        ok, desc = _focus.ensure_focus(expected, timeout_s=2.0)
        if not ok:
            return f"refused: {desc}; nothing pasted"
    text = a["text"]
    old = pyperclip.paste()
    pyperclip.copy(text)
    pyautogui.hotkey("ctrl", "v")
    time.sleep(0.2)
    if old:  # restore the user's clipboard afterwards
        pyperclip.copy(old)
    return f"pasted {text!r} ({len(text)} chars via clipboard)"


def _key(a: Actions, scale: float) -> str:
    keys = [k.strip() for k in str(a["key"]).lower().split("+")]
    pyautogui.hotkey(*keys)
    return f"pressed {a['key']}"


def _scroll(a: Actions, scale: float) -> str:
    pyautogui.scroll(round(a.get("dy", 0) * 100))
    return f"scrolled by {a.get('dy', 0)}"


def _drag(a: Actions, scale: float) -> str:
    x1, y1 = _to_real({"x": a["from"]["x"], "y": a["from"]["y"]}, scale)
    x2, y2 = _to_real({"x": a["to"]["x"], "y": a["to"]["y"]}, scale)
    pyautogui.moveTo(x1, y1, duration=0.2)
    pyautogui.dragTo(x2, y2, duration=0.4, button="left")
    return f"dragged ({x1},{y1}) -> ({x2},{y2})"


def _wait(a: Actions, scale: float) -> str:
    seconds = min(float(a.get("seconds", 1.0)), 10.0)
    time.sleep(seconds)
    return f"waited {seconds}s"


def _done(a: Actions, scale: float) -> str:
    return f"task done: {a.get('summary', '')}"


def _browser_profile_args(app: str) -> list[str]:
    """For Chromium browsers with multiple profiles, pin the profile explicitly.
    Without this, Chrome shows the profile picker or opens the last-used
    profile — not necessarily the user's main one. Reads Chrome's own
    'Local State' (profile.last_used), override with SIMORGH_CHROME_PROFILE.
    """
    key = app.lower().replace(" ", "")
    data_dirs = {
        "chrome": "Google\\Chrome",
        "googlechrome": "Google\\Chrome",
        "chromium": "Chromium",
        "msedge": "Microsoft\\Edge",
        "edge": "Microsoft\\Edge",
    }
    if key not in data_dirs:
        return []
    profile = os.environ.get("SIMORGH_CHROME_PROFILE", "").strip()
    if not profile:
        try:
            local_state = (
                Path(os.environ["LOCALAPPDATA"]) / data_dirs[key] / "User Data" / "Local State"
            )
            cfg = json.loads(local_state.read_text(encoding="utf-8"))
            profile = str(cfg.get("profile", {}).get("last_used") or "Default")
        except Exception:
            profile = "Default"
    # suppress pickers/welcome popups too — the agent needs a clean window
    return [f"--profile-directory={profile}", "--no-first-run", "--no-default-browser-check"]


# Win11 process-name aliases: the honest-launch probe must not lie when the
# store app's exe name differs from the launch alias.
_PROCESS_ALIASES = {
    "calc": "calculatorapp",
    "calculator": "calculatorapp",
    "mspaint": "mspaint",  # unchanged, listed as documentation
}


def _safe_url(url: str) -> str | None:
    """Validate a URL before handing it to the OS shell (idea from
    the safe-launcher pattern from the prior-art study: reject anything that is not a plain URL —
    shell metacharacters and exotic schemes never reach cmd)."""
    url = str(url).strip()
    if _re2.fullmatch(r"https?://[\w.-]+(:\d+)?(/[\w./?%&=~#:+-]*)?", url):
        return url
    if _re2.fullmatch(r"[\w-]+(\.[\w-]+)+(/[\w./?%&=~#:+-]*)?", url):  # bare domain
        return "https://" + url
    return None


def _open(a: Actions, scale: float) -> str:
    """Launch an app through the OS — far more reliable than GUI navigation.

    Waits until the new window actually has keyboard focus before returning;
    typing into an unfocused window silently loses the text.
    """
    app = str(a["app"])
    if platform.system() == "Windows":
        extra = _browser_profile_args(app)
        # Navigating by argument beats clicking the address bar: the omnibox
        # needs mouse user-activation and precise grounding that small models
        # often miss. the safe-launcher pattern from the prior-art study does the same.
        if a.get("url"):
            url = _safe_url(a["url"])
            if url is None:
                return f"refused: unsafe url pattern {str(a.get('url'))[:60]!r}"
            extra.append(url)
        subprocess.Popen(["cmd", "/c", "start", "", app, *extra], shell=False)
    elif platform.system() == "Darwin":
        subprocess.Popen(["open", "-a", app])
    else:
        subprocess.Popen([app])

    needle = app.split(".")[0].lower()
    # Win11 ships several apps under different process names (calc ->
    # CalculatorApp.exe) — probe both, otherwise the honest receipt lies.
    probe_names = [needle, _PROCESS_ALIASES.get(needle, needle)]

    # Force-focus the new window: apps launched via `start` do NOT reliably
    # take the foreground (pygetwindow is dead in some environments, so the
    # old watcher silently did nothing). ensure_focus finds the window via
    # EnumWindows and calls SetForegroundWindow until it verifies.
    ok, desc = _focus.ensure_focus(needle, timeout_s=8.0)
    time.sleep(1.0)  # give the UI a moment to settle

    # honest receipt: confirm the process actually exists (Windows check,
    # best-effort elsewhere)
    try:
        if platform.system() == "Windows":
            found = False
            for pname in probe_names:
                probe = subprocess.run(
                    ["tasklist", "/FI", f"IMAGENAME eq {pname}.exe"],
                    capture_output=True, text=True, timeout=10,
                ).stdout
                if pname.lower() in probe.lower():
                    found = True
                    break
            if not found:
                return (f"launch FAILED: no {probe_names[0]}.exe process found "
                        f"— re-observe and try another way")
    except Exception:
        pass
    focus_note = f", focused: {desc}" if ok else f", WARNING: could not verify focus ({desc})"
    return f"launched {app}{focus_note}"


def _overlay(a: Actions, scale: float) -> str:
    """Draw a short-lived explanatory mark on screen (real-time computer-use receipts
    for humans watching the run). Purely visual, never touches the OS input."""
    from . import overlay

    x, y = _to_real(a, scale)
    overlay.show(x, y, str(a.get("text", "")))
    return f"overlay at ({x}, {y})"


_DISPATCH = {
    "click": _click,
    "type": _type,
    "clipboard_type": _clipboard_type,
    "key": _key,
    "scroll": _scroll,
    "drag": _drag,
    "wait": _wait,
    "open": _open,
    "overlay_point": _overlay,
    "overlay_text": _overlay,
    "done": _done,
}


def platform_name() -> str:
    return platform.system()
