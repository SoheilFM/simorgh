"""Push-to-talk voice lane: hotkey -> record mic -> STT -> agent loop.

The light version of the streaming-voice pattern from the prior-art study:
no streaming, no second brain — one hotkey toggles recording, the utterance
is transcribed through the user's own OpenAI-compatible endpoint (the same
base URL, key and quota pool the agent loop already uses), and the transcript
is fed to the existing `Agent.run` loop unchanged. Nothing here touches the
OS input; the safety layer (failsafe corner, kill switch, action gate) stays
exactly as strict.

Config (all optional, via .env):
  SIMORGH_VOICE_HOTKEY  pynput GlobalHotKeys combo, default "<ctrl>+<shift>+<space>"
  SIMORGH_VOICE_MODEL   STT model, defaults to SIMORGH_MODEL — must accept
                        audio input (Google's OpenAI-compat layer does).
"""

import base64
import io
import os
import time
import wave
from collections import deque

from rich.console import Console

console = Console()

SAMPLE_RATE = 16000        # mono 16-bit — all STT models are happy with this
MAX_SECONDS = 30
MIN_ENERGY = 120.0         # mean abs sample below this = silence, skip STT
SPEECH_RMS = float(os.environ.get("SIMORGH_VOICE_RMS", "500"))
                           # live RMS above this counts as speech; mic-gain dependent
SILENCE_MS = float(os.environ.get("SIMORGH_VOICE_SILENCE_MS", "1200"))
                           # this much trailing silence ends the utterance (auto-send)
MIN_SPEECH_MS = 300        # shorter than this = not a real utterance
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


def record(max_seconds: float = MAX_SECONDS, silence_ms: float = SILENCE_MS) -> "object | None":
    """Record from the default microphone with a live voice-activity gate:
    capture starts when speech is heard and auto-stops after `silence_ms` of
    trailing silence (or the hotkey / max_seconds ends it early). Returns a
    1-D int16 numpy array, or None when no real utterance was captured."""
    import numpy as np
    import sounddevice as sd

    stop = {"stop": False}
    speech_started = False
    state = {"silent_ms": 0.0, "spoken_ms": 0.0}
    chunks: list = []
    preroll = deque(maxlen=10)  # ~0.6 s kept so the first word is never clipped

    def callback(indata, frames, t, status):
        nonlocal speech_started
        block_ms = frames / SAMPLE_RATE * 1000
        rms = float(np.sqrt(np.mean(indata.astype(np.float32) ** 2)))
        if not speech_started:
            preroll.append(indata.copy())
            if rms >= SPEECH_RMS:            # speech begins
                speech_started = True
                chunks.extend(preroll)
                preroll.clear()
                state["spoken_ms"] += block_ms
        else:
            chunks.append(indata.copy())
            if rms >= SPEECH_RMS:
                state["spoken_ms"] += block_ms
                state["silent_ms"] = 0.0
            else:
                state["silent_ms"] += block_ms
                if state["silent_ms"] >= silence_ms:   # they stopped talking
                    stop["stop"] = True

    with sd.InputStream(samplerate=SAMPLE_RATE, channels=1, dtype="int16",
                        blocksize=1024, callback=callback):
        t0 = time.time()
        while not stop["stop"] and time.time() - t0 < max_seconds:
            time.sleep(0.05)
    if not chunks or state["spoken_ms"] < MIN_SPEECH_MS:
        return None
    audio = np.concatenate(chunks)[:, 0]
    if float(np.mean(np.abs(audio.astype(np.int32)))) < MIN_ENERGY:
        return None
    return audio


def transcribe(config, wav: bytes) -> str:
    """Transcribe WAV audio through the user's own OpenAI-compatible endpoint
    (audio content parts). Verified working on Google's compatibility layer;
    uses the same endpoint/key/quota pool as the agent loop itself.
    Retries flaky links; returns '' on hard failure (caller shows a
    plain-language message)."""
    from openai import OpenAI

    model = os.environ.get("SIMORGH_VOICE_MODEL", "") or config.model
    client = OpenAI(api_key=config.api_key, base_url=config.base_url,
                    timeout=60, max_retries=2)
    b64 = base64.b64encode(wav).decode()
    last_err = ""
    for attempt in range(3):
        try:
            r = client.chat.completions.create(
                model=model,
                messages=[{
                    "role": "user",
                    "content": [
                        {"type": "text", "text": TRANSCRIBE_PROMPT},
                        {"type": "input_audio",
                         "input_audio": {"data": b64, "format": "wav"}},
                    ],
                }],
                temperature=0.0,
                max_tokens=512,
            )
            return (r.choices[0].message.content or "").strip()
        except Exception as e:
            err = str(e)
            if "429" in err:
                console.print("[yellow]API quota exhausted (429) — free-tier limits reset daily; "
                              "or use the text CLI meanwhile.[/]")
                return ""
            last_err = f"{type(e).__name__}: {e}"[:140]
        time.sleep(1.5 * (attempt + 1))
    console.print(f"[yellow]transcription failed after 3 tries: {last_err}[/]")
    console.print("[dim]note: the STT model must accept audio input — set "
                  "SIMORGH_VOICE_MODEL to an audio-capable model on your provider.[/]")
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
        f"  press [bold]{hotkey}[/] and just talk — [bold]1.2 s of silence sends automatically[/]\n"
        f"  (press the hotkey again to send early · say [bold]exit[/] or خروج to quit)\n"
        f"  mouse to the top-left corner always aborts\n")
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
