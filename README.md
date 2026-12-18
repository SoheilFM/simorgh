<p align="center">
  <img src="logo/simorgh-mark.svg" width="160" alt="Simorgh logo">
</p>

# Simorgh 🦅

**An open-source desktop agent — see your screen, say one word, watch it happen.**

Simorgh is a real-time computer-use agent: give it a task in plain language
(English or فارسی) and it looks at your screen, decides what to do, and performs
it for real — clicking, typing, scrolling through any desktop app — while you
watch every step and can interrupt at any moment.

> Named after the Simorgh: the wise bird of Persian mythology that sees
> everything from above and guides the caravan.

## Features

- 🎙️ **Voice control** — push-to-talk in Persian or English; silence auto-sends
  ([guide](docs/VOICE.md))
- 👁️ **Real screen perception** — downscaled screenshots + Windows UIA control tree
- ⚡ **Fast loop** — up to 3 safe actions per model call, unicode typing, stale-target protection
- 🛡️ **Safety-first** — failsafe corner, Esc×2 kill switch, destructive-command gate,
  independent done-verification
- 🔐 **Local secrets** — API key DPAPI-encrypted; `.env` stays out of git
- 🩺 **`doctor`** — plain-language setup checks, and a zero-key scripted demo

## How it works

See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for the full flow. In short:

- **Fast loop:** one model call per *batch* of up to 3 obviously-safe actions;
  small JPEG screenshots (~50 KB); older screenshots pruned from history so
  token cost stays constant.
- **Deterministic receipts:** every action produces a real receipt ("typed…",
  "clicked…", "refused…") fed back to the model — plus a **neutral final
  read-back** of the screen, so "done" has to match reality.
- **Safety gate:** destructive shell/key patterns are refused before they
  reach the OS; **Esc×2** (within 1 s) kills the run; mouse-to-top-left is the
  failsafe; a watch-dog stops after 3 consecutive refusals.
- **Actions:** `open` (launch via OS + wait for real keyboard focus), `click`,
  `type` (ASCII), `clipboard_type` (Persian/CJK/emoji via clipboard), `key`,
  `scroll`, `drag`, `wait`, `done`.

## Try it before trusting it

```bash
python -m simorgh demo      # scripted walkthrough — no key, no network, no input
python -m simorgh doctor    # plain-language checks of your setup (incl. one live ping)
```

## Voice control (push-to-talk)

```bash
python -m simorgh voice
```

Press **Ctrl+Shift+Space** to start recording, press again to send. The
utterance is transcribed by your own provider key and fed straight into the
normal agent loop — the same safety layer applies (failsafe corner, kill
switch, action gate). Say **exit** (or خروج) to quit.

- Works in Persian and English (speech-to-text handles both; typing is
  unicode-safe).
- Hotkey is configurable: `SIMORGH_VOICE_HOTKEY="<ctrl>+<alt>+v"` in `.env`.
- STT model defaults to `gemini-flash-lite-latest`; override with
  `SIMORGH_VOICE_MODEL` (any model on your key that accepts audio).

## How it works

```
┌──────────────────────────────────────────────┐
│  Agent loop:  observe → think → act → verify │
├──────────────────────────────────────────────┤
│  Perception   mss screenshot (downscaled)    │
│  Model        any OpenAI-compatible VLM      │
│               (works with free tiers)        │
│  Execution    pyautogui: click/type/key/scroll│
└──────────────────────────────────────────────┘
```

The loop sends a fresh screenshot each step, parses one JSON action from the
model, executes it, then re-observes to verify the result — up to a
configurable step limit.

## Quick start

Requirements: **Python 3.10+** and **Windows 10/11** (the input stack — SendInput unicode typing, UIA perception, DPAPI key store — is Windows-native; macOS/Linux are not supported yet).

```bash
git clone https://github.com/soheilfm/simorgh.git
cd simorgh
python -m venv .venv
.venv\Scripts\activate        # Windows   (mac/linux: source .venv/bin/activate)
pip install -r requirements.txt
copy .env.example .env        # then edit .env — add YOUR api key
python -m simorgh "open notepad and type hello from Simorgh"
```

### Get an API key

Simorgh talks to any **OpenAI-compatible** endpoint. Grab a free key from one
of these, put it in `.env`, and you're set:

| Provider | Key | `SIMORGH_BASE_URL` | Notes |
|---|---|---|---|
| [Google AI Studio](https://aistudio.google.com/apikey) | free | `https://generativelanguage.googleapis.com/v1beta/openai/` | generous daily free tier, vision models — recommended |
| [GitHub Models](https://github.com/marketplace/models) | free w/ GitHub account | `https://models.github.ai/inference` | contributors already have a GitHub account |
| [OpenRouter](https://openrouter.ai/keys) | free tier | `https://openrouter.ai/api/v1` | many `:free` models |
| [Groq](https://console.groq.com/keys) | free tier | `https://api.groq.com/openai/v1` | very fast inference |

Then set `SIMORGH_MODEL` to a **vision-capable** model from that provider, e.g.
`gemini-2.0-flash` (Google), `openai/gpt-4.1-mini` (GitHub Models), or
any vision model your provider lists.

You can also point `SIMORGH_BASE_URL` at a local server (LM Studio / Ollama
with OpenAI-compatible mode) for fully offline runs.

## Safety

- Simorgh controls your **real** mouse and keyboard. Watch it while it runs.
- **Failsafe:** slam your mouse into the top-left corner of the screen to abort.
- `SIMORGH_MAX_STEPS` caps every run.
- Your API key lives in `.env`, which is git-ignored. **Never commit it** —
  every contributor uses their own key.

## فارسی — شروع سریع

سیمرغ یک ایجنت متن‌باز است که صفحه‌ی دسکتاپ شما را می‌بیند، دستور شما را
(فارسی یا انگلیسی) می‌فهمد و خودش کلیک و تایپ می‌کند:

```bash
python -m simorgh "نوت‌پد را باز کن و بنویس سلام از سیمرغ"
```

۱. کلید رایگان از [Google AI Studio](https://aistudio.google.com/apikey) بگیرید (سایر سرویس‌ها: جدول بالا)
۲. فایل `.env.example` را به `.env` کپی کنید؛ کلید و آدرس سرویس را داخلش بگذارید
۳. هر لحظه برای توقف، ماوس را به گوشه‌ی بالا-چپ صفحه ببرید

## Roadmap

- [ ] Accessibility-tree perception (fast, zero-model locating)
- [ ] Streaming line-grammar execution (act while the model is still writing)
- [ ] Overlay HUD showing the agent's plan on-screen
- [x] Voice input (push-to-talk: `python -m simorgh voice`)
- [ ] Interrupt & re-direct mid-task
- [ ] Approval mode for sensitive actions (sandbox)
- [ ] Local-model support (Ollama) and a small local "decider" for fast judgments

## Contributing

PRs are welcome! Keep it simple:

1. Fork, create a branch (`feat/my-feature`)
2. Never commit `.env` or any key
3. Open a PR describing what you tested on which OS

## License

[MIT](LICENSE)
