"""On-screen overlay for Simorgh (behavioral idea from public real-time agent demos).

Short-lived translucent marks drawn over the desktop so a human watching the
run sees exactly where the agent is pointing or what it just typed. Drawn on a
dedicated thread per mark (tkinter must only be touched by its own thread) and
auto-removed after a moment — the overlay explains, it never blocks.
"""

from __future__ import annotations

import threading
import time

_SHOW_S = 1.6
_lock = threading.Lock()


def _run_mark(x: int, y: int, text: str) -> None:
    try:
        import tkinter as tk

        root = tk.Tk()
        root.overrideredirect(True)
        root.attributes("-topmost", True)
        root.attributes("-alpha", 0.85)
        root.attributes("-transparentcolor", "magenta")
        label_text = text or "●"
        try:
            root.geometry(f"+{max(0, x - 12)}+{max(0, y - 12)}")
        except Exception:
            pass
        kind = "dot" if (not text) or text == "●" else "note"
        if kind == "dot":
            canvas = tk.Canvas(root, width=28, height=28, bg="magenta", highlightthickness=0)
            canvas.create_oval(4, 4, 24, 24, fill="#ff3355", outline="white", width=2)
            canvas.pack()
        else:
            canvas = tk.Canvas(root, bg="magenta", highlightthickness=0)
            canvas.create_text(8, 8, text=label_text, anchor="nw",
                               fill="#ffe066", font=("Segoe UI", 13, "bold"),
                               width=600)
            canvas.update_idletasks()
            canvas.configure(width=canvas.winfo_reqwidth() + 8,
                             height=canvas.winfo_reqheight() + 8)
            canvas.pack()
            root.geometry(f"+{max(0, x)}+{max(0, y + 8)}")
        root.deiconify()
        root.update()
        time.sleep(_SHOW_S)
        try:
            root.destroy()
        except Exception:
            pass
    except Exception:
        pass  # overlay is cosmetic — never fail an action for it


def show(x: int, y: int, text: str = "") -> None:
    with _lock:
        t = threading.Thread(target=_run_mark, args=(x, y, text), daemon=True)
        t.start()
