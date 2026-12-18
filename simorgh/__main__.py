"""CLI: `python -m simorgh "<task>"` | `python -m simorgh demo` | `python -m simorgh doctor`"""

import sys

from rich.console import Console

from . import __version__
from .config import Config

console = Console()
_LOCK_FILE = None

BANNER = (
    f"[bold cyan]Simorgh[/] v{__version__} — desktop agent\n\n"
    "[bold]Usage:[/]\n"
    '  python -m simorgh "<task>"      run a task on your real desktop\n'
    '  python -m simorgh guide "<task>"  show the plan as on-screen overlays — no input is sent\n'
    "  python -m simorgh demo          scripted demo — no key, no network, no input\n"
    "  python -m simorgh voice         push-to-talk voice control (hotkey: ctrl+shift+space)\n"
    "  python -m simorgh doctor        check your setup in plain words\n"
    "  python -m simorgh setkey        store your API key DPAPI-encrypted (no plaintext .env)\n\n"
    "[bold]Safety:[/] move your mouse to the top-left corner to abort instantly."
)


def main() -> None:
    args = sys.argv[1:]

    # Simorgh owns the real mouse, keyboard and clipboard — two concurrent
    # agents would fight over them (this bit us: two tasks given at once, the
    # second one typed into the wrong window). One instance at a time.
    import msvcrt
    from pathlib import Path

    global _LOCK_FILE
    _LOCK_FILE = open(Path(__file__).with_name(".simorgh.lock"), "a+")
    try:
        msvcrt.locking(_LOCK_FILE.fileno(), msvcrt.LK_NBLCK, 1)
    except OSError:
        console.print(
            "[red]Another Simorgh instance is already running — it owns the "
            "mouse and keyboard. Wait for it to finish, then try again.[/]")
        sys.exit(2)

    if not args or args[0] in {"-h", "--help"}:
        console.print(BANNER)
        sys.exit(0)

    if args[0] == "demo":
        from .demo import run as demo_run
        demo_run()
        return

    if args[0] == "doctor":
        from .doctor import run as doctor_run
        doctor_run()
        return

    if args[0] == "voice":
        from .voice import run as voice_run
        voice_run()
        return

    if args[0] == "setkey":
        import getpass

        from . import secrets

        key = getpass.getpass("API key (input hidden): ").strip()
        if not key:
            console.print("[red]no key entered[/]")
            sys.exit(2)
        if not secrets.is_windows():
            console.print("[red]DPAPI store is Windows-only; keep using .env[/]")
            sys.exit(2)
        p = secrets.store_key("SIMORGH_API_KEY", key)
        console.print(f"[green]Key stored DPAPI-encrypted at {p}[/] — only this Windows user can decrypt it.")
        return

    guide = args[0] == "guide"
    if guide:
        args = args[1:]
        if not args:
            console.print(BANNER)
            sys.exit(0)

    task = " ".join(args)
    from .agent import Agent

    config = Config.load()
    if guide:
        from dataclasses import replace

        config = replace(config, guide=True)
        console.print("[cyan]guide mode:[/] nothing will be executed — the plan is only drawn on screen.")
    agent = Agent(config)
    result = agent.run(task)
    console.print(f"[bold green]Result:[/] {result}")


if __name__ == "__main__":
    main()
