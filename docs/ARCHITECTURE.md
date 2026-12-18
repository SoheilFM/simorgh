# Simorgh Architecture

> The design below was drawn after surveying prior art (see
> `RESEARCH-similar-projects.md` — internal only). The two structural lessons
> baked into this flow: **batch actions per model call** (fewer round-trips =
> the biggest latency lever) and **never trust the model's self-report**
> (deterministic receipts + focus-waits + a stale-target guard).

## The fast loop

```mermaid
flowchart TD
    A["CLI: python -m simorgh &lt;task&gt;"] --> B{"mode?"}
    B -->|--demo| D0["Scripted demo\n(no key, no network,\nsimulated screen)\n— the trust engine"]
    B -->|doctor| DOC["Local checks:\nvenv · key set · endpoint ping\n· screen capture OK"]
    B -->|normal task| LOOP

    subgraph LOOP["Fast loop — one model call per BATCH of actions"]
        C1["1. Perception (local, ~50 ms)\nmss capture → downscale 1024px\n→ JPEG q60 (~50 KB)"] --> C2["2. Context pruning\nkeep only the LATEST screenshot;\nolder ones become placeholders\n(token cost no longer grows)"]
        C2 --> C3["3. ONE model call\nreasoning_effort=low · max_tokens=2048\nModel may return ONE action\nor a BATCH of ≤3 obviously-safe actions"]
        C3 --> C4{"4. Parse & validate"}
        C4 -->|invalid JSON| C4r["ask model to retry\n(no new screenshot)"] --> C3
        C4 -->|actions| EXEC

        subgraph EXEC["5. Execute batch, sequentially, each with a receipt"]
            E1["open: launch via OS\n+ focus-wait thread (10 s cap)\n— typing never lands\nin the wrong window"]
            E2["click: stale-target guard\nre-capture 1 tiny crop, diff vs\nthe frame the model saw;\nreject & re-observe if UI changed"]
            E3["type / clipboard_type:\nASCII straight; Persian & CJK\nvia clipboard paste (Ctrl+V)"]
            E4["key · scroll · drag · wait\n(2 s settle after launch类的 actions)"]
        end

        EXEC --> C5{"task done?"}
        C5 -->|yes| V["6. Independent verification\nONE final screenshot + model read-back\n“quote the exact text on screen”\n— never trust the agent's own done"]
        C5 -->|no, steps remain| C1
        V --> R["Result + timing table\n(step · action · ms)"]
    end

    SAFETY["Safety invariants:\nmouse to top-left = instant abort\nSIMORGH_MAX_STEPS cap\nSIMORGH_DRY_RUN=1 logs, never executes\nkey stays in .env, never committed"]
```

## Why each stage looks like this

| Stage | Lesson learned the hard way | Design rule |
|---|---|---|
| JPEG perception | 265 KB PNG vs 53 KB JPEG — upload was the bottleneck on slow routes | Screenshots leave the machine only as small JPEGs |
| Context pruning | token cost grew every step | Only the newest screenshot survives in history |
| Batched actions | every action cost a full model round-trip | ≤3 obviously-safe actions per call; one screenshot per batch |
| `open` via OS | menus are where agents get lost | Never navigate to launch an app — launch it |
| Focus-wait | text typed before focus lands is lost silently | Launch returns only when the window owns the keyboard |
| Stale-target guard | screen can change between "see" and "act" | Re-check the exact target region just before dispatch |
| Independent verify | the model said *done* while the text was elsewhere | A final read-back answers "did it actually happen?" |

## Latency budget (rough, free-tier cloud model)

| Iteration | Before | After |
|---|---|---|
| model call | 1 per action | 1 per ≤3 actions |
| screenshot upload | ~265 KB PNG | ~50 KB JPEG |
| history tokens | linear growth | constant |
| launch+type task | 8–17 iterations observed **(~6 min)** | ~2–4 iterations expected **(<60 s)** |
