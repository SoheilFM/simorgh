"""Diagnosis helper: crop only the Notepad window from the screen (no focus) and
send JUST that crop to the model. Ground-truth check that bypasses whole-screen
contamination from other windows."""

import ctypes
import ctypes.wintypes as wt
import sys
import time

from PIL import Image

import mss


def notepad_rect():
    user32 = ctypes.windll.user32
    EnumWindows = user32.EnumWindows
    IsWindowVisible = user32.IsWindowVisible
    GetWindowTextW = user32.GetWindowTextW
    GetWindowRect = user32.GetWindowRect
    buffer = ctypes.create_unicode_buffer(256)
    found = []

    @ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
    def cb(hwnd, _):
        if IsWindowVisible(hwnd):
            GetWindowTextW(hwnd, buffer, 256)
            title = buffer.value
            if "notepad" in title.lower():
                rect = wt.RECT()
                GetWindowRect(hwnd, ctypes.byref(rect))
                found.append((title, rect.left, rect.top, rect.right, rect.bottom))
        return True

    EnumWindows(cb, 0)
    return found


def crop_save(rect):
    left, top, right, bottom = rect
    with mss.mss() as sct:
        raw = sct.grab({"left": left, "top": top, "width": right - left, "height": bottom - top})
    img = Image.frombytes("RGB", raw.size, raw.bgra, "raw", "BGRX")
    img.save("notepad_crop.png")
    return img


if __name__ == "__main__":
    wins = notepad_rect()
    if not wins:
        print("NO NOTEPAD WINDOW FOUND")
        sys.exit(1)
    for title, l, t, r, b in wins:
        print(f"window: {title!r} rect=({l},{t},{r},{b})")
    img = crop_save(wins[0][1:])
    print("crop saved: notepad_crop.png", img.size)

    from openai import OpenAI
    import base64
    import io
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=70)
    client = OpenAI(
        api_key=open(".env").read().split("SIMORGH_API_KEY=")[1].splitlines()[0],
        base_url="https://generativelanguage.googleapis.com/v1beta/openai/",
        timeout=60, max_retries=1,
    )
    url = "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode()
    r = client.chat.completions.create(
        model="gemini-flash-lite-latest",
        messages=[{"role": "user", "content": [
            {"type": "image_url", "image_url": {"url": url}},
            {"type": "text", "text": "This is ONLY a text-editor window. Quote the exact text in its body. If empty, say EMPTY."},
        ]}],
        max_tokens=100, extra_body={"reasoning_effort": "low"},
    )
    print("CROP READ:", (r.choices[0].message.content or "").strip())
