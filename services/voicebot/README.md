# Voice Bot — Modular Production Package

Production layout split from `services/voicebot_service.py` (monolith **kept unchanged**).

**Dynamic bot behavior** (prompt, tools, validations) loads from DB via `bot_core/` at call start.

## Run

```bash
cd /var/www/html/livekit
source venv/bin/activate

# Recommended
python run_voicebot.py

# Equivalent
python -m services.voicebot
python3 services/voicebot_service.py   # original monolith (unchanged)
```

Listens on `ws://0.0.0.0:9180` by default (`PORT` env overrides).

---

## Architecture

```
Phone ←→ LiveKit SIP ←→ livekit_adapter
                              ↕ WebSocket JSON (connected/start/media/clear/stop)
                         services/voicebot/
                              │
         ┌────────────────────┼────────────────────┐
         ▼                    ▼                    ▼
    Azure STT            Groq LLM              Azure TTS
         │                    │                    │
         │              bot_core/ (DB prompts,      │
         │              tools, validations)        │
         └────────────────────┴────────────────────┘
```

### Per-call flow

1. **`handler.py`** — receives bridge events; on `start`, loads bot config and starts workers.
2. **`stt.py`** — thread reads PCM audio → Azure STT → `process_transcript()`.
3. **`pipeline.py`** — pre-validation → Groq → post-validation → TTS queue.
4. **`tts.py`** — Azure TTS → mulaw chunks → bridge `media` events.

---

## Package modules (use case per file)

| Module | Use case |
|--------|----------|
| **`server.py`** | WebSocket server bootstrap: reads `config.json` / `PORT`, calls `websockets.serve()`. |
| **`handler.py`** | Main event loop: `connected`, `start`, `media`, `clear`, `stop`. Wires call setup, STT start, welcome TTS. |
| **`connection.py`** | Per-call state object (`WebSocketConnection`): queues, flags, bot config, metrics, barge-in state. |
| **`bot_setup.py`** | On `start`: loads `BotConfig` from DB via `bot_core.loader` and applies voice/LLM settings to the connection. |
| **`stt.py`** | Azure Speech-to-Text in a background thread; partial/final transcripts; barge-in interrupt. |
| **`tts.py`** | Async TTS worker: synthesize speech, stream 20 ms mulaw chunks, trigger hangup after goodbye. |
| **`pipeline.py`** | `process_transcript()` — dedupe, pre-LLM validation, Groq call, post-LLM validation, end-call / ticket logic. |
| **`llm.py`** | Groq streaming, RAG + dynamic system prompt, tool-call accumulation, phrase-sized TTS streaming. |
| **`prompts.py`** | Static fallbacks: client prompts, welcome/goodbye, legacy `resolve_bot_config()` for bots without `bot_core`. |
| **`intent.py`** | Yes/no, goodbye, out-of-scope, ending-intent detection (used when no DB validation rules). |
| **`call_control.py`** | Hangup, transfer events, TTS interrupt/resume after caller speech. |
| **`ticketing.py`** | Customer ID lookup, ticket count on start, create ticket on call end (Deepija clients). |
| **`text.py`** | Transcript normalization, echo detection, dedupe, caller mobile extraction, STT phrase hints. |
| **`audio.py`** | mulaw ↔ PCM16, sample rate helpers, speech-energy detection. |
| **`logging.py`** | Text logs, JSON transcription files, debug logs, token/cost metrics. |
| **`config.py`** | Groq/Azure API key resolution from env and `config.yaml`. |
| **`constants.py`** | Sample rate (8 kHz), chunk sizes, Groq pricing table. |
| **`generation.py`** | Response generation IDs — cancel stale LLM streams when caller interrupts. |

---

## bot_core (dynamic prompts & tools)

See [`bot_core/README.md`](../../bot_core/README.md).

| Piece | Role |
|-------|------|
| `loader.py` | Build `BotConfig` from `prompt_templates`, `bot_tools`, `bot_validations` |
| `prompt_builder.py` | System messages + RAG for Groq |
| `validation_engine.py` | Pre/post LLM rules from DB |
| `tool_registry.py` | `transfer_call`, `end_call`, `create_ticket`, `speak` |
| `conversation_engine.py` | Orchestrates validation outcomes and LLM tool calls |

### Database migration

```bash
mysql -u dtel -p call_management < database/migrations/001_bot_core.sql
# optional examples:
# mysql -u dtel -p call_management < database/migrations/002_bot_core_seed_example.sql
```

Configure per bot:
- `prompt_templates` linked by `bot_details.prompt_id`
- `bot_tools` rows or `bot_details.tools` JSON
- `bot_validations` rows or `bot_details.validations` JSON
- Pass `bot_id` in `start.custom_parameters` from the adapter

---

## Environment

- `GROQ_API_KEY`
- `AZURE_SPEECH_KEY`, `AZURE_SPEECH_REGION`, `AZURE_SPEECH_LANGUAGE`
- `AZURE_TTS_VOICE`
- `VOICEBOT_TRANSFER_TARGET`
- `PORT` (optional, default `9180`)

---

## Monolith vs modular

| | `voicebot_service.py` | `services/voicebot/` |
|--|----------------------|----------------------|
| Status | **Unchanged** (legacy single file) | Distributed production package |
| Dynamic tools | Basic `resolve_bot_config()` | Full `bot_core` (prompts, tools, validations) |
| Run | `python3 services/voicebot_service.py` | `python run_voicebot.py` |

## Regenerate module bodies from monolith

When `voicebot_service.py` changes, re-sync shared helpers (hand-maintained: `bot_setup.py`, `handler.py` bot_core wiring, `llm.py` tools, `pipeline.py` validations):

```bash
python3 scripts/regenerate_voicebot_package.py
python3 scripts/verify_voicebot_package.py
```
