"""Screen perception: fast capture + downscale for the model."""

import base64
import io
import time

import mss
from PIL import Image, ImageChops


def crop_diff(a: Image.Image, b: Image.Image, box: tuple[int, int, int, int]) -> float:
    """Mean per-pixel difference (0-255) of one region across two frames."""
    pa = a.crop(box).convert("L")
    pb = b.crop(box).convert("L")
    hist = ImageChops.difference(pa, pb).histogram()
    total = sum(hist)
    if not total:
        return 0.0
    weighted = sum(i * n for i, n in enumerate(hist))
    return weighted / total


def capture(width: int, quality: int = 60) -> tuple[bytes, float, tuple[int, int], Image.Image]:
    """Capture the primary screen, downscale to `width`.

    Returns (jpeg_bytes, scale, (width, height), the downscaled PIL image).
    The PIL image stays in memory (used by the stale-target check in
    actions.py); only the JPEG bytes ever leave the machine.
    `scale` converts model coordinates back to real screen coordinates:
    real_x = model_x * scale
    """
    with mss.mss() as sct:
        monitor = sct.monitors[1]  # primary monitor
        raw = sct.grab(monitor)
        image = Image.frombytes("RGB", raw.size, raw.bgra, "raw", "BGRX")

    scale = monitor["width"] / width
    if width < image.width:
        image = image.resize((width, round(image.height * width / image.width)), Image.LANCZOS)

    buf = io.BytesIO()
    image.save(buf, format="JPEG", quality=quality)
    return buf.getvalue(), scale, (image.width, image.height), image


def capture_frame() -> Image.Image:
    """Fast raw frame of the primary monitor at full resolution (no encode).
    Used by the stale-target check — ~1 capture, zero JPEG cost."""
    with mss.mss() as sct:
        raw = sct.grab(sct.monitors[1])
    return Image.frombytes("RGB", raw.size, raw.bgra, "raw", "BGRX")


def wait_for_change(prev: Image.Image, timeout_s: float = 2.5,
                    poll_s: float = 0.3, width: int = 512) -> tuple[Image.Image, bool]:
    """Poll the screen until it visibly differs from `prev` (or timeout).

    Compare 512px-wide thumbnails of the full frame — robust to cursor blink
    but sensitive to real UI changes. Returns (new_frame, changed?).
    """
    deadline = time.time() + timeout_s
    frame = capture_frame()
    while time.time() < deadline:
        time.sleep(poll_s)
        frame = capture_frame()
        a = prev.resize((width, round(prev.height * width / prev.width)))
        b = frame.resize((width, round(frame.height * width / frame.width)))
        if crop_diff(a, b, (0, 0, width, a.height)) > 2.0:
            return frame, True
    return frame, False


def to_data_url(image_bytes: bytes, mime: str = "image/jpeg") -> str:
    return f"data:{mime};base64," + base64.b64encode(image_bytes).decode()
