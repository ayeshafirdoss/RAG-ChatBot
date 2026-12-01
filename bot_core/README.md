# bot_core — Dynamic Bot Runtime

Loads per-bot **prompts**, **tools**, and **validation rules** from the database at call start and orchestrates them around each LLM turn.

## When it runs

```
Bridge start event (bot_id in custom_parameters)
        │
        ▼
services/voicebot/bot_setup.load_and_apply_bot_config()
        │
        ▼
bot_core/loader.BotConfigLoader.load()
        │
        ▼
connection.bot_config  (used for every transcript in the call)
```

## Module reference

| Module | Use case |
|--------|----------|
| `models.py` | Data classes: `BotConfig`, `ToolDef`, `ValidationRule`, `ValidationOutcome`, `ToolResult`. `ToolDef.to_groq_tool()` builds OpenAI/Groq function-calling schema. |
| `loader.py` | Loads `BotConfig` from `bot_details`, `prompt_templates`, `bot_tools`, `bot_validations`. Falls back to inline JSON on `bot_details` or client-specific defaults. |
| `prompt_builder.py` | Assembles LLM system messages: strict policy + runtime prompt + bot prompt + ticket context + RAG chunks. |
| `validation_engine.py` | Runs DB rules on `user_input` (pre-LLM) and `llm_output` (post-LLM). Falls back to legacy intent helpers when no rules exist. |
| `tool_registry.py` | Executes tools: `transfer_call`, `end_call`, `create_ticket`, `speak`. Called from validation outcomes or LLM tool calls. |
| `conversation_engine.py` | Glue: pre/post validation → `apply_outcome()` → tool execution → TTS / hangup / transfer. |

## Database tables

Run migration:

```bash
mysql -u dtel -p call_management < database/migrations/001_bot_core.sql
```

| Table | Purpose |
|-------|---------|
| `prompt_templates` | Reusable system/runtime/strict prompts linked by `bot_details.prompt_id` |
| `bot_tools` | Per-bot Groq function tools (`transfer_call`, `end_call`, etc.) |
| `bot_validations` | Pre/post LLM rules (regex, contains, out_of_scope, affirmative, …) |
| `bot_details.tools` / `validations` | JSON fallback when normalized rows are not used |

See `database/migrations/002_bot_core_seed_example.sql` for sample inserts.

## Tool flow (LLM function calling)

1. `BotConfig.groq_tools()` exposes enabled tools to Groq.
2. `services/voicebot/llm.groq_ai_response()` streams with `tools` + `tool_choice=auto`.
3. Accumulated tool calls → `conversation_engine.execute_llm_tool_calls()`.
4. `tool_registry` runs the handler and returns speak / transfer / end_call action.

## Validation flow

1. **Pre-LLM** (`pipeline.process_transcript`): e.g. user says "yes" after transfer offer → run `transfer_call` without calling Groq.
2. **Post-LLM**: e.g. model replies out-of-scope → replace with configured `out_of_scope_response` or trigger transfer offer.

## Configure a bot

1. Set `bot_details.prompt_id` → row in `prompt_templates`.
2. Insert rows in `bot_tools` (or `bot_details.tools` JSON).
3. Insert rows in `bot_validations` (or `bot_details.validations` JSON).
4. Pass `bot_id` in bridge `start.custom_parameters` when placing a call.
