**User**

only for audio and dont need keys and requiremtn file ijust want bot related code so that i will use it in another server

---

**Cursor**

To run only the audio (voice) bot on another server, you need these three core files and the prompt templates folder. 

### **1. The Main Agent Logic (`agent.py`)**
This is the core of the bot. It handles the connection to LiveKit, manages the session, and sets up the AI pipeline (STT -> LLM -> TTS).

```python:agent.py
import os
import logging
import asyncio
from livekit import agents
from livekit.agents import Agent, AgentSession, RoomInputOptions
from livekit.agents.worker import AgentServer
from livekit.plugins import openai, azure, silero
from utils.prompt_loader import load_prompt_template
from utils.config_loader import (
    get_configs_from_room,
    create_stt_from_config,
    create_llm_from_config,
    create_tts_from_config
)

logger = logging.getLogger(__name__)

class Assistant(Agent):
    def __init__(self, template_id=None):
        # Loads the bot's "personality" from a JSON file
        instructions = load_prompt_template(template_id, "voice")
        super().__init__(instructions=instructions)

async def entrypoint(ctx: agents.JobContext):
    logger.info(f"Starting voice agent for room: {ctx.room.name}")
    
    # 1. Load custom configurations if passed via room attributes
    stt_cfg, llm_cfg, tts_cfg = get_configs_from_room(ctx)
    
    # 2. Setup the AI Pipeline (STT, LLM, TTS)
    # Uses provided configs or falls back to defaults
    stt = create_stt_from_config(stt_cfg) or openai.STT(model="whisper-large-v3")
    llm = create_llm_from_config(llm_cfg) or openai.LLM(model="llama-3.1-8b-instant")
    tts = create_tts_from_config(tts_cfg) or azure.TTS(voice="en-IN-RehaanNeural")

    session = AgentSession(
        stt=stt,
        llm=llm,
        tts=tts,
        vad=silero.VAD.load(),
    )

    await session.start(
        room=ctx.room,
        agent=Assistant(template_id=None), # Pass template ID if needed
        room_input_options=RoomInputOptions(close_on_disconnect=False)
    )
    
    await session.say("Hello! How can I help you today?", allow_interruptions=True)

if __name__ == "__main__":
    server = AgentServer.from_server_options(
        agents.WorkerOptions(
            entrypoint_fnc=entrypoint,
            agent_name="voice-agent",
        )
    )
    asyncio.run(server.run())
```

---

### **2. Prompt Loader Utility (`utils/prompt_loader.py`)**
This utility handles reading the JSON files that define the bot's behavior.

```python:utils/prompt_loader.py
import json
import logging
from pathlib import Path

TEMPLATES_DIR = Path(__file__).parent.parent / "prompt_templates"

def load_prompt_template(template_id, agent_type="voice"):
    try:
        # Defaults if no specific template is requested
        if not template_id:
            template_id = "sales-agent" 
            
        path = TEMPLATES_DIR / agent_type / f"{template_id}.json"
        with open(path, 'r') as f:
            data = json.load(f)
            return data.get('content', "You are a helpful assistant.")
    except Exception:
        return "You are a helpful assistant."
```

---

### **3. Configuration Loader (`utils/config_loader.py`)**
This file allows you to change the bot's Voice or LLM model dynamically based on the room settings.

```python:utils/config_loader.py
import json
from livekit.plugins import openai, azure

def get_configs_from_room(ctx):
    # This reads attributes like 'stt_config' from the LiveKit room metadata
    attr = ctx.room.local_participant.attributes or {}
    return (
        json.loads(attr.get('stt_config', '{}')),
        json.loads(attr.get('llm_config', '{}')),
        json.loads(attr.get('tts_config', '{}'))
    )

def create_stt_from_config(cfg):
    if not cfg: return None
    return openai.STT(model=cfg.get('model'), api_key=cfg.get('api_key'))

def create_llm_from_config(cfg):
    if not cfg: return None
    return openai.LLM(model=cfg.get('model'), api_key=cfg.get('api_key'))

def create_tts_from_config(cfg):
    if not cfg: return None
    return azure.TTS(voice=cfg.get('voice'))
```

---

### **4. Example Prompt Template (`prompt_templates/voice/sales-agent.json`)**
Create a folder named `prompt_templates/voice/` and put a JSON file like this inside:

```json
{
  "id": "sales-agent",
  "name": "Sales Agent",
  "content": "You are a professional sales agent for Deepija Telecom. Answer questions about ConVox and IVR services briefly and politely."
}
```

### **Summary of what to copy:**
1.  `agent.py` (Main file)
2.  `utils/` folder (with `prompt_loader.py` and `config_loader.py`)
3.  `prompt_templates/voice/` folder (with your `.json` instruction files)

```python
import os
import logging
import asyncio
from livekit import agents
from livekit.agents import Agent, AgentSession, RoomInputOptions
from livekit.agents.worker import AgentServer
from livekit.plugins import openai, azure, silero
from utils.prompt_loader import load_prompt_template
from utils.config_loader import (
    get_configs_from_room,
    create_stt_from_config,
    create_llm_from_config,
    create_tts_from_config
)

logger = logging.getLogger(__name__)

class Assistant(Agent):
    def __init__(self, template_id=None):
        # Loads the bot's "personality" from a JSON file
        instructions = load_prompt_template(template_id, "voice")
        super().__init__(instructions=instructions)

async def entrypoint(ctx: agents.JobContext):
    logger.info(f"Starting voice agent for room: {ctx.room.name}")
    
    # 1. Load custom configurations if passed via room attributes
    stt_cfg, llm_cfg, tts_cfg = get_configs_from_room(ctx)
    
    # 2. Setup the AI Pipeline (STT, LLM, TTS)
    # Uses provided configs or falls back to defaults
    stt = create_stt_from_config(stt_cfg) or openai.STT(model="whisper-large-v3")
    llm = create_llm_from_config(llm_cfg) or openai.LLM(model="llama-3.1-8b-instant")
    tts = create_tts_from_config(tts_cfg) or azure.TTS(voice="en-IN-RehaanNeural")

    session = AgentSession(
        stt=stt,
        llm=llm,
        tts=tts,
        vad=silero.VAD.load(),
    )

    await session.start(
        room=ctx.room,
        agent=Assistant(template_id=None), # Pass template ID if needed
        room_input_options=RoomInputOptions(close_on_disconnect=False)
    )
    
    await session.say("Hello! How can I help you today?", allow_interruptions=True)

if __name__ == "__main__":
    server = AgentServer.from_server_options(
        agents.WorkerOptions(
            entrypoint_fnc=entrypoint,
            agent_name="voice-agent",
        )
    )
    asyncio.run(server.run())
```

```python
import json
import logging
from pathlib import Path

TEMPLATES_DIR = Path(__file__).parent.parent / "prompt_templates"

def load_prompt_template(template_id, agent_type="voice"):
    try:
        # Defaults if no specific template is requested
        if not template_id:
            template_id = "sales-agent" 
            
        path = TEMPLATES_DIR / agent_type / f"{template_id}.json"
        with open(path, 'r') as f:
            data = json.load(f)
            return data.get('content', "You are a helpful assistant.")
    except Exception:
        return "You are a helpful assistant."
```

```python
import json
from livekit.plugins import openai, azure

def get_configs_from_room(ctx):
    # This reads attributes like 'stt_config' from the LiveKit room metadata
    attr = ctx.room.local_participant.attributes or {}
    return (
        json.loads(attr.get('stt_config', '{}')),
        json.loads(attr.get('llm_config', '{}')),
        json.loads(attr.get('tts_config', '{}'))
    )

def create_stt_from_config(cfg):
    if not cfg: return None
    return openai.STT(model=cfg.get('model'), api_key=cfg.get('api_key'))

def create_llm_from_config(cfg):
    if not cfg: return None
    return openai.LLM(model=cfg.get('model'), api_key=cfg.get('api_key'))

def create_tts_from_config(cfg):
    if not cfg: return None
    return azure.TTS(voice=cfg.get('voice'))
```

```json
{
  "id": "sales-agent",
  "name": "Sales Agent",
  "content": "You are a professional sales agent for Deepija Telecom. Answer questions about ConVox and IVR services briefly and politely."
}
```

