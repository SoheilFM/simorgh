"""The Simorgh fast loop: observe -> decide (batch) -> execute -> verify.

Latency rules (see docs/ARCHITECTURE.md):
- one model call per BATCH of up to 3 obviously-safe actions;
- only the newest screenshot stays in history;
- every executed action produces a deterministic receipt, never trust the
  model's own 'done' — finish with an independent read-back verification.
"""

import json
import re
import time

from openai import APIConnectionError, OpenAI
from rich.console import Console

from . import actions, screen, uia
from .config import Config
from .safety import KillSwitch, redact, start_keyboard_killswitch, start_stdin_killswitch

console = Console()

SYSTEM_PROMPT = """You are Simorgh, a desktop agent that controls a real computer.

You receive a screenshot of the user's screen and must complete their task
by emitting actions as JSON (no other text). You may return:

- ONE action object, or
- a BATCH of up to 3 obviously-safe sequential actions:
  {"actions": [ {...}, {...}, {...} ]}

Action types:
  {"type": "open", "app": "<app name, e.g. 'notepad', 'calc'>"}  # launches via the OS
  {"type": "open", "app": "chrome", "url": "github.com"}  # open a website directly —
      # ALWAYS prefer this over clicking the address bar; bare domains work too
  {"type": "click", "x": <int>, "y": <int>}          # x/y are pixels in the screenshot
  {"type": "type", "text": "<any text — Persian, CJK, emoji, ASCII all work>"}
  {"type": "clipboard_type", "text": "..."}  # fallback paste, only if type failed
  {"type": "key", "key": "<key or combo, e.g. 'enter', 'ctrl+s'>"}
  {"type": "scroll", "dy": <-10..10>}                 # negative scrolls down
  {"type": "drag", "from": {"x": <int>, "y": <int>}, "to": {"x": <int>, "y": <int>}}
  {"type": "wait", "seconds": <1-10>}                 # use when an app is still loading
  {"type": "overlay_point", "x": <int>, "y": <int>}     # show a short-lived red dot where you are acting
  {"type": "overlay_text", "x": <int>, "y": <int>, "text": "<short Persian note, e.g. 'در حال تایپ…'>"}
  {"type": "done", "summary": "<what was accomplished>"}

Batching rules — batch only sequences that are safe together, e.g.:
  open+type (launching and typing into the new app), click+type, type+key.
NEVER batch clicks whose target you are unsure about, and never batch two
different clicks on different regions.

Rules:
- Look carefully at the screenshot before acting. Prefer clicking visible UI elements.
- Coordinates must be inside the screenshot: 0 <= x < width, 0 <= y < height.
- ALWAYS use "open" to launch apps — never navigate menus to find them.
- In browsers, MOUSE-CLICK the address bar or the field first, then type.
  Do not rely on ctrl+l alone: some apps drop keyboard events until they
  receive a real click (the type action self-heals this, but clicking
  first is faster and cleaner).
- To visit a website, NEVER click the address bar — always use
  {"type": "open", "app": "chrome", "url": "..."}; it is one action and
  cannot miss. If the browser is already open, open the url again.
- Use "overlay_point"/"overlay_text" next to an important click or type when it
  helps the human watching understand what you are doing (one per step at most).
- Use plain "type" for text in ANY language — it is sent as unicode keyboard
  events. Use "clipboard_type" only if a plain type visibly failed.
- After each batch you receive a fresh screenshot. Verify your actions worked.
  If the screen does not show the expected result, do NOT repeat the same
  action — describe what you actually see and try a different approach.
- Use "done" only when the task is fully completed AND you can literally see
  the final result on the CURRENT screenshot (e.g. the typed text must be
  visible in the app). If the text you typed is not visible yet, the task is
  NOT done — continue instead of claiming success.
- If text you typed before looks wrong, garbled or duplicated, do NOT type
  over it blindly: first press ctrl+a to select everything, then type again
  to REPLACE it.
- Never perform destructive actions (deleting files, sending emails, purchases)
  unless the task explicitly asks for them.
"""

ACTION_RE = re.compile(r"\{.*\}", re.DOTALL)
ARRAY_RE = re.compile(r"\[.*\]", re.DOTALL)
MAX_BATCH = 3


class Agent:
    def __init__(self, config: Config):
        self.config = config
        self.client = OpenAI(
            api_key=config.api_key,
            base_url=config.base_url,
            timeout=90,
            max_retries=2,
        )
        self.timings: list[tuple[int, str, float]] = []  # (iteration, label, seconds)
        self._refused_streak = 0
        self._expected_app: str | None = None
        self.last_verification: str | None = None
        self.kill = KillSwitch()
        self._listener = start_keyboard_killswitch(self.kill)
        self._stdin_watcher = start_stdin_killswitch(self.kill)

    def close(self) -> None:
        if self._listener is not None:
            try:
                self._listener.stop()
            except Exception:
                pass
            self._listener = None

    def run(self, task: str) -> str:
        console.print(f"[bold cyan]Simorgh[/] starting: [italic]{task}[/]")
        messages: list[dict] = [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": f"Task: {task}"},
        ]
        try:
            return self._run_loop(task, messages)
        finally:
            self.close()

    def _run_loop(self, task: str, messages: list[dict]) -> str:
        result_summary = None
        corrective_rounds = 0

        for step in range(1, self.config.max_steps + 1):
            if self.kill.stopped:
                console.print(f"[red]{self.kill.reason} — stopping[/]")
                return f"stopped by user: {self.kill.reason}"
            png, scale, (w, h), frame = screen.capture(self.config.screenshot_width)
            self._prune_old_screenshots(messages)
            uia_text = uia.focused_controls_text(scale, max_items=40)
            obs_text = f"Current screen ({w}x{h} px). Decide the next action or batch (JSON only)."
            if uia_text:
                obs_text = f"{obs_text}\n{uia_text}"
            messages.append(
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "image_url",
                            "image_url": {"url": screen.to_data_url(png)},
                        },
                        {
                            "type": "text",
                            "text": obs_text,
                        },
                    ],
                }
            )

            t0 = time.perf_counter()
            try:
                response = self._chat_with_retry(messages)
            except Exception as e:
                return f"model call failed: {redact(str(e))[:200]}"
            model_ms = (time.perf_counter() - t0) * 1000
            raw = response.choices[0].message.content or ""

            batch = self._parse(raw)
            if batch is None:
                console.print(f"[red]step {step}: could not parse model output[/]\n{raw[:300]}")
                messages.append({"role": "user", "content": "Invalid JSON. Respond with one action object or {\"actions\":[...]} only."})
                continue

            for action in batch:
                self._clamp(action, w, h)
            console.print(f"[green]step {step}[/] ({model_ms:.0f} ms model) → {batch}")

            kinds = [a.get("type", "?") for a in batch]
            if kinds == ["done"]:
                result_summary = str(batch[0].get("summary", "done"))
                self.timings.append((step, "done", model_ms / 1000))

                # Independent read-back with a verdict. On a clear FAIL the
                # claim is rejected and the loop continues to fix the screen
                # (bounded corrective rounds) — the agent never gets the last
                # word on its own success.
                if self.config.verify and corrective_rounds < 2:
                    verdict, text = self._readback()
                    if verdict == "fail":
                        corrective_rounds += 1
                        result_summary = None
                        console.print(f"[yellow]verification disagreed: {text[:160]}[/]")
                        messages.append({"role": "assistant", "content": json.dumps(batch[0])})
                        messages.append({"role": "user", "content": f"Your done-claim was rejected by an independent read-back: {text}\nMake the screen actually match the task, then claim done again."})
                        continue
                break

            if self.config.dry_run:
                console.print("  [yellow][dry-run] actions NOT executed[/]")
                messages.append({"role": "assistant", "content": json.dumps(batch[-1] if len(batch) == 1 else {"actions": batch})})
                would = [", ".join(
                    (f"would {a.get('app', '')} via open" if a["type"] == "open" else f"would {a['type']}")
                    for a in batch
                )]
                would.append("nothing was really executed (dry-run)")
                messages.append({"role": "user", "content": f"Action results: {'; '.join(would)}"})
                continue

            t0 = time.perf_counter()
            for a in batch:
                if a.get("type") == "open":
                    self._expected_app = str(a.get("app", "")).split(".")[0]
            receipts = actions.execute_batch(batch, scale, self.config.action_delay, frame,
                                             self._expected_app, guide=self.config.guide)
            exec_s = time.perf_counter() - t0
            self.timings.append((step, " + ".join(kinds), model_ms / 1000 + exec_s))
            for r in receipts:
                console.print(f"  [dim]{redact(r)}[/]")

            if receipts and all(r.startswith("refused") for r in receipts):
                self._refused_streak += 1
                if self._refused_streak >= 3:
                    return "stopping: every action was refused by the safety gate"
            else:
                self._refused_streak = 0

            if self.kill.stopped:
                console.print(f"[red]{self.kill.reason} — stopping[/]")
                return f"stopped by user: {self.kill.reason}"

            stale = [r for r in receipts if r.startswith("stale")]
            _, changed = screen.wait_for_change(frame, timeout_s=2.5)
            screen_note = "screen changed after actions" if changed else "screen did NOT change after actions"
            feedback = "; ".join(redact(r) for r in receipts) + f"; {screen_note}"
            messages.append({"role": "assistant", "content": json.dumps(batch[-1] if len(batch) == 1 else {"actions": batch})})
            if stale:
                messages.append({"role": "user", "content": f"Action results: {feedback}. A click was cancelled because the screen changed — take a fresh look before acting again."})
            else:
                messages.append({"role": "user", "content": f"Action results: {feedback}"})

        if result_summary is None:
            return "Reached maximum steps before completing the task."

        self._print_timing()
        return f"{result_summary}\n[verification] {self.last_verification or 'skipped'}"

    def _readback(self) -> tuple[str, str]:
        """Neutral screenshot read-back with a strict verdict.
        Returns ('ok'|'fail'|'uncertain', description)."""
        if not self.config.verify:
            return "uncertain", "disabled"
        try:
            png, _, _, _ = screen.capture(self.config.screenshot_width)
            r = self.client.chat.completions.create(
                model=self.config.verify_model or self.config.model,
                temperature=0.1,
                max_tokens=250,
                extra_body={"reasoning_effort": "low"},
                messages=[{
                    "role": "user",
                    "content": [
                        {"type": "image_url", "image_url": {"url": screen.to_data_url(png)}},
                        {"type": "text", "text": "Describe what the focused window shows and quote ALL visible text exactly. Do not speculate beyond what is visible. End with exactly one line:\nVERDICT: ok — if the visible content is clean, correct and not duplicated/garbled\nVERDICT: fail — if content is garbled, duplicated, wrong, or missing"},
                    ],
                }],
            )
            text = (r.choices[0].message.content or "").strip()
            self.last_verification = text
            verdict = "fail" if "VERDICT: fail" in text.upper() else ("ok" if "VERDICT: ok" in text.upper() else "uncertain")
            return verdict, text
        except Exception as e:
            return "uncertain", f"verification failed: {redact(str(e))[:120]}"

    def _print_timing(self) -> None:
        console.print("[bold]timing:[/]")
        for step, label, seconds in self.timings:
            console.print(f"  step {step:>2}  {label:<30} {seconds:5.1f}s")

    def _chat_with_retry(self, messages: list[dict]):
        """Chat call with backoff for transient provider errors (503/429/timeouts/SSL)."""
        for attempt in range(4):
            try:
                return self.client.chat.completions.create(
                    model=self.config.model,
                    messages=messages,  # type: ignore[arg-type]
                    temperature=0.1,
                    # thinking models spend hidden reasoning tokens first — keep headroom
                    max_tokens=2048,
                    # low reasoning effort: agent clicks are simple, latency matters most
                    extra_body={"reasoning_effort": "low"},
                )
            except APIConnectionError as e:
                err = e
                transient = True
            except Exception as e:
                err = e
                transient = any(t in str(e) for t in ("503", "429", "timed out", "timeout", "529"))
            if attempt == 3 or not transient:
                raise err
            wait = 10 * (attempt + 1)
            console.print(f"[yellow]provider busy or unreachable, retrying in {wait}s... ({redact(str(err))[:80]})[/]")
            time.sleep(wait)

    @staticmethod
    def _parse(raw: str) -> list[dict] | None:
        """Return a normalized list of 1..MAX_BATCH actions, or None."""
        data = None
        for pattern in (ACTION_RE, re.compile(r"\[.*\]", re.DOTALL)):
            match = pattern.search(raw)
            if not match:
                continue
            try:
                data = json.loads(match.group())
                break
            except json.JSONDecodeError:
                continue
        if isinstance(data, dict):
            batch = data.get("actions") if isinstance(data.get("actions"), list) else [data]
        elif isinstance(data, list):
            batch = data
        else:
            return None
        batch = batch[:MAX_BATCH]
        if not batch or any(not isinstance(a, dict) or "type" not in a for a in batch):
            return None
        return batch

    @staticmethod
    def _prune_old_screenshots(messages: list[dict]) -> None:
        """Replace all earlier screenshots with placeholders; only the latest stays."""
        for m in messages:
            content = m.get("content")
            if isinstance(content, list):
                for part in content:
                    if isinstance(part, dict) and part.get("type") == "image_url":
                        part.clear()
                        part["type"] = "text"
                        part["text"] = "(earlier screenshot removed)"

    @staticmethod
    def _clamp(action: dict, w: int, h: int) -> None:
        """Keep click coordinates inside the screenshot the model saw."""
        if "x" in action:
            action["x"] = max(0, min(round(action["x"]), w - 1))
        if "y" in action:
            action["y"] = max(0, min(round(action["y"]), h - 1))
        if action.get("type") == "drag":
            for pt in ("from", "to"):
                if pt in action:
                    action[pt]["x"] = max(0, min(round(action[pt]["x"]), w - 1))
                    action[pt]["y"] = max(0, min(round(action[pt]["y"]), h - 1))
