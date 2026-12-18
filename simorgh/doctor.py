"""One command that says, in plain words, whether Simorgh can run right now."""

import shutil
import sys
from importlib import import_module

from rich.console import Console

console = Console()

OK, BAD = "[green]PASS[/]", "[red]FAIL[/]"


def _check(label: str, fn, fix: str) -> bool:
    try:
        ok, detail = fn()
    except Exception as e:
        ok, detail = False, str(e)[:90]
    if ok:
        console.print(f"  {OK}  {label} [dim]{detail}[/]")
    else:
        console.print(f"  {BAD}  {label} — {detail}\n         [dim]fix: {fix}[/]")
    return ok


def run() -> None:
    console.print("[bold cyan]Simorgh doctor[/] — checking your setup\n")
    results: list[bool] = []

    results.append(_check(
        "Python 3.10+", lambda: (sys.version_info >= (3, 10), sys.version.split()[0]),
        "install Python 3.10 or newer",
    ))
    for mod in ("mss", "pyautogui", "pyperclip", "PIL", "openai", "dotenv"):
        results.append(_check(
            f"package {mod}", lambda m=mod: (import_module(m) is not None, "importable"),
            "run: pip install -r requirements.txt",
        ))

    def _key():
        import os
        from dotenv import load_dotenv
        load_dotenv()
        key = os.environ.get("SIMORGH_API_KEY", "")
        ok = bool(key) and "your-key" not in key and not key.startswith("sk-your")
        return ok, f"present ({len(key)} chars)" if ok else "empty or placeholder"
    results.append(_check(
        "API key in .env", _key,
        "copy .env.example to .env and put your key in SIMORGH_API_KEY",
    ))

    def _endpoint():
        import os
        from dotenv import load_dotenv
        from openai import OpenAI
        import time
        load_dotenv()
        client = OpenAI(
            api_key=os.environ.get("SIMORGH_API_KEY", "x"),
            base_url=os.environ.get("SIMORGH_BASE_URL", "https://generativelanguage.googleapis.com/v1beta/openai/"),
            timeout=30, max_retries=1,
        )
        t = time.time()
        r = client.chat.completions.create(
            model=os.environ.get("SIMORGH_MODEL", "gemini-flash-latest"),
            messages=[{"role": "user", "content": "reply with the single word ok"}],
            max_tokens=100,
            extra_body={"reasoning_effort": "low"},
        )
        text = (r.choices[0].message.content or "").strip()
        return bool(text), f"'{text}' in {time.time()-t:.1f}s"
    results.append(_check(
        "model endpoint responds", _endpoint,
        "check SIMORGH_BASE_URL / SIMORGH_MODEL in .env, network, or provider status",
    ))

    def _screen():
        from . import screen
        png, _, _size, _img = screen.capture(1024)
        return len(png) > 1000, f"{len(png)//1024} KB JPEG"
    results.append(_check(
        "screen capture", _screen,
        "on macOS grant Screen Recording to your terminal/app; on Linux use X11",
    ))

    for mod in ("pynput", "sounddevice", "numpy"):
        results.append(_check(
            f"voice package {mod}", lambda m=mod: (import_module(m) is not None, "importable"),
            "run: pip install -r requirements.txt",
        ))

    def _mic():
        import sounddevice as sd
        devices = [d for d in sd.query_devices() if d.get("max_input_channels", 0) > 0]
        return bool(devices), f"{len(devices)} input device(s)" if devices else "none found"
    results.append(_check(
        "microphone", _mic,
        "connect a microphone (or ignore this if you only use the text CLI)",
    ))

    failing = results.count(False)
    console.print(f"\n[bold]{len(results) - failing}/{len(results)} checks passed."
                  + ("  Fix the FAILs above (or run the demo: python -m simorgh demo).[/]"
                     if failing else "  You're ready to fly. ✓"))
