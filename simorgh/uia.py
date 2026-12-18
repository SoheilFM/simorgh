"""UIA semantic perception for Simorgh (idea from prior-art hybrid-perception studies).

The Windows UI Automation tree gives the agent exact control types, names and
rectangles as TEXT — cheap, unicode-safe, and immune to the "small Persian
glyphs in a JPEG" problem. Rectangles are reported in the SAME coordinate
space the model already uses for clicks (scaled screenshot space), so no
mixing of coordinate systems ever happens.
"""

from __future__ import annotations

import os


def focused_controls_text(
    scale: float,
    max_items: int = 40,
    foreground_hwnd: int | None = None,
) -> str:
    """Compact UIA control list for the foreground window, in model coords.

    Returns '' when UIA is disabled (SIMORGH_UIA=0) or anything fails —
    observation must never crash the loop.
    """
    if os.environ.get("SIMORGH_UIA", "1") != "1":
        return ""
    try:
        from pywinauto import Desktop

        desktop = Desktop(backend="uia")
        if foreground_hwnd is None:
            from . import wininput

            fg = wininput.get_foreground_title()
            wins = [
                w
                for w in desktop.windows()
                if (w.window_text() or "").strip() == (fg or "").strip()
            ]
            if not wins:
                return ""
            window = wins[0]
        else:
            import pywinauto.handle as _h  # noqa: F401  (availability check)

            window = desktop.window(handle=foreground_hwnd)

        lines: list[str] = []
        for ctrl in window.descendants():
            if len(lines) >= max_items:
                break
            try:
                info = ctrl.element_info
                r = ctrl.rectangle()
                if r.width() <= 0 or r.height() <= 0:
                    continue
                name = (info.name or "").strip()
                lines.append(
                    f"{info.control_type} '{name[:50]}' "
                    f"rect=({int(r.left * scale)},{int(r.top * scale)},"
                    f"{int(r.right * scale)},{int(r.bottom * scale)})"
                )
            except Exception:
                continue
        if not lines:
            return ""
        return "UIA controls of the focused window (screen coordinates in click space):\n" + "\n".join(lines)
    except Exception:
        return ""
