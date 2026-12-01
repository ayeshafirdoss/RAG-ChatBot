# @LiveKit/ study this and dont make any changes and dont
_Exported on 12/22/2025 at 21:02:22 GMT+5:30 from Cursor (1.7.44)_

---

**User**

@LiveKit/ study this and dont make any changes and dont create md files

---

**Cursor**


Reviewing the LiveKit folder to understand the project structure and functionality. Reading key files.



Exploring additional files to understand the project structure:



Reviewing utility files to understand helper functions:



## Project Overview

LiveKit-based call system supporting inbound and outbound calls with AI agents.

### Core Components

1. **API Service** (`token_api.py`):
   - FastAPI service (port 8080)
   - Token generation for LiveKit room access
   - Template management (CRUD)
   - Outbound call initiation via SIP Gateway
   - Call status management

2. **Agent Services**:
   - **Voice Agent** (`agent.py`): Handles voice calls with STT/LLM/TTS
   - **Video Agent** (`agent_video.py`): Video assistant with vision capabilities

3. **Utilities** (`utils/`):
   - `prompt_loader.py`: Loads templates from JSON (UUID or filename-based)
   - `config_loader.py`: Creates STT/LLM/TTS instances from room attributes
   - `template_service.py`: Template CRUD operations

### Call Flows

**Outbound Calls:**
- API endpoint → Creates LiveKit room → SIP Gateway → Asterisk → Destination phone
- Agent auto-joins via dispatch configuration

**Inbound Calls:**
- Caller → Asterisk → SIP Gateway → LiveKit room (auto-created) → Agent auto-joins
- Uses dispatch rules for routing

### Features

- Template system: UUID-based templates stored in `prompt_templates/voice/` and `prompt_templates/video/`
- Multi-provider support: Groq, OpenAI, Azure, Google Gemini for STT/LLM/TTS
- SIP integration: LiveKit SIP Gateway bridges SIP calls to WebRTC rooms
- Agent dispatch: Automatic agent joining based on room configuration or dispatch rules
- Configuration: Environment-based config with `.env.local` template

### Project Structure

- Root level: Main service files and scripts
- `utils/`: Helper modules
- `prompt_templates/`: Template JSON files
- `docs/`: Documentation (architecture, API, call flows)
- Migration in progress: New structure in `src/`, `scripts/`, `config/`, `data/` (files copied, not moved)

The system is production-ready with both inbound and outbound calling working.

---

**User**

is there any bot file ?

---

**Cursor**


Searching for bot-related files:



Checking other directories for bot-related files:



No dedicated "bot" file found. The bot/agent logic is in these files:

1. **`agent.py`** — Voice agent/bot
   - Handles voice calls
   - Uses STT/LLM/TTS
   - Agent name: `"voice-agent"`

2. **`agent_video.py`** — Video agent/bot
   - Handles video calls with vision
   - Agent name: `"video-agent"`

These files contain the bot implementations:
- `agent.py` → Voice bot for phone calls
- `agent_video.py` → Video bot with vision capabilities

There’s also a reference to `test_voicebot.html` in the nginx config, but that appears to be a test file.

If you’re looking for a specific bot file or functionality, tell me what you need and I can help locate or create it.

---

**User**

@agent.py  is this file works with events liek start,media,stop as we have in exotel?

---

**Cursor**


Checking for event handlers in `agent.py` and comparing with Exotel-style events:



No, `agent.py` does not implement explicit event handlers like Exotel's start, media, and stop events.

Current state:
- Basic participant waiting logic (lines 298-338)
- Session start and speak functionality
- No explicit event handlers for call lifecycle events

What's missing (compared to Exotel):
- Call start event handler
- Media/track event handlers
- Call end/stop event handler

Example: `agent_video.py` shows how to add event handlers (lines 311-324). Adding Exotel-style event handling to `agent.py`:



## Summary: Event handling in `agent.py`

**Current state:** No explicit event handlers like Exotel.

**What Exotel provides:**
- `call.started` — Call initiated
- `call.answered` — Call answered
- `call.ended` — Call ended
- Media events — Audio track events

**What `agent.py` currently has:**
- Basic participant waiting (polling loop)
- Session start
- No explicit event handlers for call lifecycle

**What LiveKit supports (but not implemented here):**
- `room.on("participant_connected")` — Call start
- `room.on("track_subscribed")` — Media events
- `room.on("participant_disconnected")` — Call end
- `room.on("disconnected")` — Room closed

**To add Exotel-like event handling**, you would need to add event handlers similar to what's shown in `agent_video.py` (lines 311-324). For example:

```python
# Call Start Event (like Exotel's call.started)
def on_participant_connected(participant):
    logger.info(f"📞 CALL STARTED: Participant {participant.identity} joined")
    # Your logic here

# Media Event (like Exotel's media events)
def on_track_subscribed(track, publication, participant):
    if track.kind == rtc.TrackKind.KIND_AUDIO:
        logger.info(f"🎵 MEDIA: Audio track subscribed from {participant.identity}")
    # Your logic here

# Call End Event (like Exotel's call.ended)
def on_participant_disconnected(participant):
    logger.info(f"📴 CALL ENDED: Participant {participant.identity} disconnected")
    # Your logic here

# Register event handlers
ctx.room.on("participant_connected", on_participant_connected)
ctx.room.on("track_subscribed", on_track_subscribed)
ctx.room.on("participant_disconnected", on_participant_disconnected)
```

Should I add these event handlers to `agent.py` to match Exotel-style event handling?

```python
# Call Start Event (like Exotel's call.started)
def on_participant_connected(participant):
    logger.info(f"📞 CALL STARTED: Participant {participant.identity} joined")
    # Your logic here

# Media Event (like Exotel's media events)
def on_track_subscribed(track, publication, participant):
    if track.kind == rtc.TrackKind.KIND_AUDIO:
        logger.info(f"🎵 MEDIA: Audio track subscribed from {participant.identity}")
    # Your logic here

# Call End Event (like Exotel's call.ended)
def on_participant_disconnected(participant):
    logger.info(f"📴 CALL ENDED: Participant {participant.identity} disconnected")
    # Your logic here

# Register event handlers
ctx.room.on("participant_connected", on_participant_connected)
ctx.room.on("track_subscribed", on_track_subscribed)
ctx.room.on("participant_disconnected", on_participant_disconnected)
```

---

**User**

so can you tell me can i use this file as bot ?

---

**Cursor**


Yes, `agent.py` is a bot file. It's a voice AI bot/agent for handling phone calls. Here's how it works:



## Yes, `agent.py` is a bot file

It's a voice AI bot/agent for handling phone calls. Here's how it works:

### What it does (bot functionality)

1. Voice AI bot
   - Listens to callers (STT)
   - Processes speech with an LLM
   - Responds with voice (TTS)
   - Handles customer support conversations

2. Auto-joins calls
   - Automatically joins LiveKit rooms when dispatched
   - Works for both inbound and outbound calls
   - Registered as `"voice-agent"` (line 385)

3. Conversation handling
   - Uses prompt templates for behavior
   - Supports custom templates via UUID
   - Configurable STT/LLM/TTS providers

### How to use it as a bot

1. Run it as a service (already configured):
   ```bash
   sudo systemctl start livekit-agent
   sudo systemctl status livekit-agent
   ```

2. It automatically handles calls when:
   - Outbound: API creates a room with agent dispatch → Bot joins automatically
   - Inbound: SIP Gateway creates a room → Bot joins automatically

3. Bot behavior:
   - Joins the call automatically
   - Says: "Welcome to Deepija Telecom support, what do you want to know about us?"
   - Listens and responds to customer questions
   - Uses AI to answer based on the template/prompt

### Bot architecture

```
Call Arrives → LiveKit Room Created → Bot Auto-Joins → Conversation Starts
     ↓                ↓                      ↓                    ↓
  SIP/API      Room with agent      agent.py starts      STT → LLM → TTS
              dispatch config       listening/responding
```

### Comparison to other bots

| Feature | `agent.py` | Traditional Chatbot |
|---------|------------|-------------------|
| **Interface** | Voice (Phone) | Text (Chat) |
| **Input** | Speech → STT | Text |
| **Processing** | LLM (Groq/OpenAI) | LLM/NLP |
| **Output** | TTS → Speech | Text |
| **Use Case** | Phone calls | Web chat |

### Summary

- `agent.py` = Voice AI bot for phone calls
- Runs as a service (`livekit-agent.service`)
- Auto-joins calls when dispatched
- Handles conversations using STT → LLM → TTS
- Works with inbound and outbound calls

It's already configured and ready to use as a bot. When a call comes in or is made, it automatically joins and handles the conversation.

```shellscript
   sudo systemctl start livekit-agent
   sudo systemctl status livekit-agent
```

```plaintext
Call Arrives → LiveKit Room Created → Bot Auto-Joins → Conversation Starts
     ↓                ↓                      ↓                    ↓
  SIP/API      Room with agent      agent.py starts      STT → LLM → TTS
              dispatch config       listening/responding
```

