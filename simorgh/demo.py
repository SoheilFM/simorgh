"""Scripted demo: what Simorgh does, with NO key, NO network, NO real input.

The trust engine from the survey: a new contributor sees the loop work on a
simulated screen before granting any permission. Every stage is drawn, not done.
"""

from PIL import Image, ImageDraw

from rich.console import Console

console = Console()


def _fake_screen() -> Image.Image:
    img = Image.new("RGB", (1024, 576), (30, 33, 40))
    d = ImageDraw.Draw(img)
    d.rectangle([150, 80, 874, 500], fill=(43, 47, 56), outline=(90, 96, 108), width=2)  # window
    d.rectangle([150, 80, 874, 110], fill=(58, 63, 74))  # title bar
    d.text((160, 88), "Simorgh Demo Window", fill=(230, 237, 243))
    d.rectangle([170, 130, 854, 190], fill=(28, 31, 38), outline=(70, 76, 88))  # search box
    d.text((182, 152), "Type a task…", fill=(139, 148, 158))
    d.rectangle([640, 210, 854, 262], fill=(13, 128, 84))  # the target button
    d.text((700, 228), "Launch app", fill=(255, 255, 255))
    return img


def run() -> None:
    console.print("[bold cyan]Simorgh demo[/] — simulated screen, scripted brain, "
                  "no key, no network, nothing on your real desktop is touched.\n")

    frame = _fake_screen()
    steps = [
        ("capture", "observed simulated screen (1024×576 JPEG ~9 KB)"),
        ("decide", 'brain → {"actions": [{"type":"click","x":747,"y":236},{"type":"type","text":"hello"}]}, '
                   "1 call, ~350 ms — batches launch+type before any screenshot is sent"),
        ("guard", "stale-target check on the button region: diff 0.0 → pass"),
        ("execute", "would click (747, 236) · would type 'hello' → receipts recorded"),
        ("verify", "final read-back of the simulated screen: 'hello' present → done ✓"),
    ]
    for label, msg in steps:
        console.print(f"  [green]▸ {label:>8}[/] [dim]{msg}[/]")

    img = frame.copy()
    d = ImageDraw.Draw(img)
    d.ellipse([747 - 22, 236 - 22, 747 + 22, 236 + 22], outline=(248, 81, 73), width=3)
    out = "simorgh_demo_preview.png"
    img.save(out)
    console.print(f"\n[bold]Result:[/] demo task completed on the simulated screen "
                  f"(preview saved to [cyan]{out}[/])")
    console.print("Next: put a real key in .env and run a real task on your own desktop.")
