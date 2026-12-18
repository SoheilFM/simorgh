# Voice Control — push-to-talk

Simorgh can be driven by voice. You hold a hotkey, speak a task in Persian or
English, and stop — the utterance is transcribed with **your own API key** and
fed into the exact same agent loop the text CLI uses, so every safety layer
(failsafe corner, Esc×2 kill switch, action gate, verification read-back)
applies unchanged.

## Quick start

```bash
simorgh voice          # or: python -m simorgh voice
```

1. Press **Ctrl+Shift+Space** and simply start talking.
2. Pause. After **1.2 s of silence** the recording is sent automatically —
   no second key press needed (press the hotkey again to send early).
3. The agent runs your task and reports the result, then waits for your
   next utterance.
4. Say **exit** (or خروج) to end the session.

`python -m simorgh doctor` now checks the whole voice stack for you
(pynput, sounddevice, numpy, and a microphone listing).

## How it works

```
hotkey press ──▶ mic capture (16 kHz mono, VAD-gated, 0.6 s pre-roll)
             ──▶ auto-stop on 1.2 s trailing silence (or hotkey / 30 s cap)
             ──▶ STT through YOUR OpenAI-compatible endpoint + key
             ──▶ transcript ──▶ the normal Agent loop (unchanged)
```

- Speech detection is a live RMS gate with a pre-roll buffer, so the first
  word is never clipped.
- Utterances shorter than 0.3 s of actual speech are discarded (no accidental
  sends from coughs or background noise).

## Configuration (optional, in .env)

| Variable | Default | Meaning |
|---|---|---|
| `SIMORGH_VOICE_HOTKEY` | `<ctrl>+<shift>+<space>` | pynput hotkey that toggles recording |
| `SIMORGH_VOICE_MODEL` | your `SIMORGH_MODEL` | STT model — must accept audio input |
| `SIMORGH_VOICE_RMS` | `500` | speech threshold (RMS); lower = more sensitive mic |
| `SIMORGH_VOICE_SILENCE_MS` | `1200` | trailing silence before auto-send |

## Troubleshooting

- **"API quota exhausted (429)"** — free-tier limits reset daily. The text
  CLI keeps working meanwhile.
- **"transcription failed after 3 tries"** — the STT model must accept audio
  input; on Google keys any `gemini-*-flash*` model does. Set
  `SIMORGH_VOICE_MODEL` to an audio-capable model on your provider.
- **It never detects my voice** — raise mic gain in Windows settings, or
  lower `SIMORGH_VOICE_RMS` (try `300`).
- **It cuts me off mid-sentence** — raise `SIMORGH_VOICE_SILENCE_MS`
  (try `1800`).
- **It sends background noise** — raise `SIMORGH_VOICE_RMS` (try `800`).

## Privacy

Audio goes only from your microphone to the transcription endpoint you
configured in `.env` — nothing is stored, recorded to disk, or sent anywhere
else. Transcripts are printed to your console and used as the task text.
