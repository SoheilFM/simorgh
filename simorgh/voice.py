"""Push-to-talk voice lane: hotkey -> record mic -> Gemini STT -> agent loop.

The light version of the streaming-voice pattern from the prior-art study:
no streaming, no second brain — one hotkey toggles recording, the utterance
is transcribed by the same API key the agent already uses (inline audio on
the generativelanguage REST API), and the transcript is fed to the existing
`Agent.run` loop unchanged. Nothing here touches the OS input; the safety
layer (failsafe corner, kill switch, action gate) stays exactly as strict.

Config (all optional, via .env):
  SIMORGH_VOICE_HOTKEY  pynput GlobalHotKeys combo, default "<ctrl>+<shift>+<space>"
  SIMORGH_VOICE_MODEL   STT model, default "gemini-flash-latest"
"""

import base64
import io
import json
import os
import time
import urllib.request
import wave

from rich.console import Console

console = Console()

SAMPLE_RATE = 16000        # mono 16-bit — all STT models are happy with this
MAX_SECONDS = 30
MIN_ENERGY = 120.0         # mean abs sample below this = silence, skip STT
TRANSCRIBE_PROMPT = (
    "Transcribe the speech in this audio recording exactly as spoken. "
    "Output ONLY the transcript text — no labels, no comments, no quotes. "
    "The speech may be in Persian (Farsi) or English or a mix."
)


def _wav_bytes(frames) -> bytes:
    """int16 mono frames -> WAV file bytes in memory."""
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SAMPLE_RATE)
        w.writeframes(frames.tobytes())
    return buf.getvalue()


def record(max_seconds: float = MAX_SECONDS) -> "object | None":
    """Record from the default microphone until stop_event is set (or timeout).
    Returns a 1-D int16 numpy array, or None when nothing usable was captured."""
    import numpy as np
    import sounddevice as sd

    stop = {"stop": False}
    chunks: list = []

    def callback(indata, frames, t, status):
        chunks.append(indata.copy())

    with sd.InputStream(samplerate=SAMPLE_RATE, channels=1, dtype="int16",
                        blocksize=1024, callback=callback):
        t0 = time.time()
        while not stop["stop"] and time.time() - t0 < max_seconds:
            time.sleep(0.05)
    if not chunks:
        return None
    audio = np.concatenate(chunks)[:, 0]
    if float(np.mean(np.abs(audio.astype(np.int32)))) < MIN_ENERGY:
        return None
    return audio


def transcribe(config, wav: bytes) -> str:
    """Send WAV audio inline to Gemini and return the transcript text.
    Retries flaky connections; returns '' on hard failure (caller shows a
    plain-language message)."""
    import urllib.error

    model = os.environ.get("SIMORGH_VOICE_MODEL", "gemini-flash-lite-latest")
    url = (f"https://generativelanguage.googleapis.com/v1beta/models/{model}"
           f":generateContent?key={config.api_key}")
    body = {
        "contents": [{
            "parts": [
                {"text": TRANSCRIBE_PROMPT},
                {"inline_data": {"mime_type": "audio/wav", "data": base64.b64encode(wav).decode()}},
            ],
        }],
        "generationConfig": {"temperature": 0.0, "maxOutputTokens": 512},
    }
    last_err = ""
    for attempt in range(3):
        req = urllib.request.Request(
            url, data=json.dumps(body).encode("utf-8"),
            headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            parts = data["candidates"][0]["content"]["parts"]
            return "".join(p.get("text", "") for p in parts).strip()
        except urllib.error.HTTPError as e:
            detail = ""
            try:
                detail = json.loads(e.read().decode("utf-8")).get("error", {}).get("message", "")
            except Exception:
                pass
            if e.code == 429:
                console.print("[yellow]API quota exhausted (429) — free-tier limits reset daily; "
                              "or use the text CLI meanwhile.[/]")
                return ""
            last_err = f"HTTP {e.code}: {detail[:120]}"
        except Exception as e:
            last_err = f"{type(e).__name__}: {e}"[:120]
        time.sleep(1.5 * (attempt + 1))
    console.print(f"[yellow]transcription failed after 3 tries: {last_err}[/]")
    return ""


def run() -> None:
    """The interactive push-to-talk loop."""
    from pynput import keyboard

    from .agent import Agent
    from .config import Config

    hotkey = os.environ.get("SIMORGH_VOICE_HOTKEY", "<ctrl>+<shift>+<space>")
    state = {"recording": False, "finish": False}

    def on_hotkey():
        if state["recording"]:
            state["finish"] = True   # second press: stop & send
        else:
            state["recording"] = True  # first press: start recording

    listener = keyboard.GlobalHotKeys({hotkey: on_hotkey})
    listener.start()

    config = Config.load()
    agent: Agent | None = None
    console.print(
        f"[bold cyan]Simorgh voice[/] — push-to-talk\n"
        f"  press [bold]{hotkey}[/] to start recording, press again to send\n"
        f"  say [bold]exit[/] (or خروج) to quit · mouse to the top-left corner always aborts\n")
    try:
        while True:
            while not state["recording"]:
                time.sleep(0.05)
            console.print("[cyan]● recording…[/] (press the hotkey again to send)")
            state["finish"] = False
            audio = record()
            state["recording"] = False
            if audio is None:
                console.print("[yellow]nothing audible — try again[/]")
                continue
            console.print("[dim]transcribing…[/]")
            text = transcribe(config, _wav_bytes(audio))
            if not text:
                console.print("[yellow]transcription came back empty — try again[/]")
                continue
            console.print(f"[bold cyan]you:[/] {text}")
            if text.strip().lower() in {"exit", "quit", "خروج", "تمام", "بیخیال", "بی خیال"}:
                console.print("[cyan]voice session ended.[/]")
                return
            if agent is None:
                agent = Agent(config)
            result = agent.run(text)
            console.print(f"[bold green]result:[/] {result}\n")
            agent = None  # a fresh Agent per task: clean message history
    except KeyboardInterrupt:
        console.print("\n[cyan]voice session ended.[/]")
    finally:
        listener.stop()
        if agent is not None:
            agent.close()
