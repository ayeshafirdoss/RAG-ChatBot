import os
import logging
import socket
import asyncio
import signal
from pathlib import Path
from typing import Optional
from urllib.parse import urlparse
from dotenv import load_dotenv
from livekit import agents
from livekit.agents import Agent, AgentSession, RoomInputOptions
from livekit.agents.worker import AgentServer
from livekit.plugins import (
    openai,
    azure,
    silero,
)
from utils.prompt_loader import load_prompt_template
from utils.config_loader import (
    get_configs_from_room,
    create_stt_from_config,
    create_llm_from_config,
    create_tts_from_config
)

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

# Load the environment variables
_HERE = Path(__file__).resolve().parent
_ROOT = _HERE.parent
load_dotenv(_ROOT / ".env.local")
# Many deployments keep env vars for LiveKit under Incoming/.env.local.
load_dotenv(_ROOT / "Incoming" / ".env.local")
load_dotenv()

# Validate required environment variables
def validate_env_vars() -> tuple[str, str, str, str]:
    """
    Validate that all required environment variables are set.
    
    Returns:
        Tuple of (LIVEKIT_URL, LIVEKIT_API_KEY, LIVEKIT_API_SECRET, GROQ_API_KEY)
        
    Raises:
        ValueError: If any required environment variable is missing
    """
    required_vars = {
        "LIVEKIT_URL": os.environ.get("LIVEKIT_URL"),
        "LIVEKIT_API_KEY": os.environ.get("LIVEKIT_API_KEY"),
        "LIVEKIT_API_SECRET": os.environ.get("LIVEKIT_API_SECRET"),
        "GROQ_API_KEY": os.environ.get("GROQ_API_KEY"),
    }
    
    missing_vars = [var for var, value in required_vars.items() if not value]
    if missing_vars:
        raise ValueError(
            f"Missing required environment variables: {', '.join(missing_vars)}. "
            f"Please check your .env.local file."
        )
    
    logger.info("All required environment variables are set")
    return (
        required_vars["LIVEKIT_URL"],
        required_vars["LIVEKIT_API_KEY"],
        required_vars["LIVEKIT_API_SECRET"],
        required_vars["GROQ_API_KEY"],
    )

LIVEKIT_URL, LIVEKIT_API_KEY, LIVEKIT_API_SECRET, GROQ_API_KEY = validate_env_vars()

# Default template for SIP inbound calls (when template_id not provided)
# This is used as a fallback when SIP dispatch rules don't set template_id
DEFAULT_SIP_TEMPLATE_ID = os.environ.get(
    "DEFAULT_SIP_TEMPLATE_ID",
    "b8f761e2-e1f0-4cd4-9ba6-210811bbbfd3"  # Sales Agent as fallback
)


def test_livekit_connection(url: str, timeout: int = 3) -> bool:
    """
    Test if the LiveKit server is reachable.
    
    Args:
        url: LiveKit WebSocket URL (e.g., ws://host:port or wss://host:port)
        timeout: Connection timeout in seconds
        
    Returns:
        True if connection is successful, False otherwise
    """
    try:
        parsed = urlparse(url)
        host = parsed.hostname
        port = parsed.port or (7880 if parsed.scheme == "ws" else 443)
        
        if not host:
            logger.warning(f"Could not parse hostname from URL: {url}")
            return False
        
        logger.info(f"Testing connection to LiveKit server at {host}:{port}...")
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.settimeout(timeout)
        result = sock.connect_ex((host, port))
        sock.close()
        
        if result == 0:
            logger.info(f"✓ Successfully connected to {host}:{port}")
            return True
        else:
            logger.warning(f"✗ Cannot connect to {host}:{port} (error code: {result})")
            return False
    except socket.gaierror as e:
        logger.warning(f"✗ DNS resolution failed for {url}: {e}")
        return False
    except Exception as e:
        logger.warning(f"✗ Connection test failed: {e}")
        return False


def is_sip_room(room_name: str) -> bool:
    """
    Detect if room was created from SIP call.
    
    SIP rooms can follow multiple patterns:
    - Inbound: room_<DID>_<uuid>
    - Outbound: call-<timestamp> or similar patterns
    
    Args:
        room_name: Room name to check
        
    Returns:
        True if room appears to be from SIP call
    """
    if not room_name:
        return False
    
    # SIP inbound rooms: room_<DID>_<uuid>
    # Pattern: starts with "room_" and has at least one underscore after
    if room_name.startswith("room_"):
        parts = room_name.split("_")
        if len(parts) >= 3:
            # Check if second part looks like a DID (numeric)
            try:
                int(parts[1])  # DID should be numeric
                return True
            except ValueError:
                pass
    
    # SIP outbound rooms: call-<timestamp> or similar
    if room_name.startswith("call-"):
        return True
    
    return False


def is_voice_test_room(ctx) -> bool:
    """Browser mic test rooms created by POST /api/bots/{id}/voice-test/session."""
    room_name = getattr(ctx.room, "name", None) or ""
    if room_name.startswith("bot-test-"):
        return True
    try:
        import json as _json
        raw_meta = getattr(ctx.room, "metadata", None)
        if not raw_meta:
            return False
        meta = _json.loads(raw_meta) if isinstance(raw_meta, str) else raw_meta
        return isinstance(meta, dict) and meta.get("mode") == "voice-test"
    except Exception:
        return False


async def _wait_for_caller(ctx: agents.JobContext, voice_test: bool) -> None:
    """Wait until a human participant is in the room before greeting."""
    if voice_test:
        logger.info("Voice-test room: waiting for browser participant...")
        try:
            participant = await asyncio.wait_for(ctx.wait_for_participant(), timeout=30.0)
            logger.info(f"Browser participant joined: {participant.identity}")
        except asyncio.TimeoutError:
            logger.warning("No browser participant joined within timeout")
        await asyncio.sleep(1)
        return

    logger.info("Waiting for SIP participant to join...")
    max_wait_time = 60.0
    start_time = asyncio.get_event_loop().time()

    while True:
        sip_participant = None
        for participant in ctx.room.remote_participants.values():
            if participant.identity.startswith("temp-"):
                continue
            if participant.identity.startswith("sip-") or "sip" in participant.identity.lower():
                sip_participant = participant
                break

        if sip_participant:
            logger.info(f"SIP participant joined: {sip_participant.identity}")
            break

        elapsed = asyncio.get_event_loop().time() - start_time
        if elapsed >= max_wait_time:
            logger.warning("SIP participant did not join within timeout, checking for any participant...")
            try:
                participant = await asyncio.wait_for(
                    ctx.wait_for_participant(),
                    timeout=5.0,
                )
                if not participant.identity.startswith("temp-"):
                    logger.info(f"Participant joined: {participant.identity}")
                    break
            except asyncio.TimeoutError:
                logger.warning("No suitable participant found")
                break

        await asyncio.sleep(0.5)

    await asyncio.sleep(2)


class Assistant(Agent):
    """
    Customer support AI agent for Deepija Telecom.
    
    This agent handles customer inquiries about Deepija Telecom's services
    and products, providing information and assistance through voice interactions.
    """
    
    def __init__(self, template_id: Optional[str] = None) -> None:
        """
        Initialize the Assistant agent with company-specific instructions.
        
        Args:
            template_id: Optional UUID of the template to load. If not provided,
                        will try default templates or fallback.
        """
        instructions = None
        
        # Try to load template by UUID if provided
        if template_id:
            try:
                instructions = load_prompt_template(template_id, "voice")
                logger.info(f"Loaded template by UUID: {template_id}")
            except Exception as e:
                logger.warning(f"Failed to load template {template_id}: {e}, trying fallback")
        
        # Fallback to default templates if UUID not provided or failed
        if not instructions:
            try:
                instructions = load_prompt_template("customer-support", "voice")
            except:
                try:
                    instructions = load_prompt_template("voice-agent", "voice")
                except:
                    logger.error("All template loading attempts failed, using hardcoded fallback")
                    instructions = "You are a helpful customer support assistant."
        
        super().__init__(instructions=instructions)


async def entrypoint(ctx: agents.JobContext) -> None:
    """
    Entry point for the LiveKit agent job.
    
    Configures and starts the agent session with STT, LLM, TTS, and VAD services.
    Uses Groq API for STT/LLM and Azure Cognitive Services for TTS.
    
    Args:
        ctx: The job context provided by LiveKit
        
    Raises:
        Exception: If session initialization or startup fails
    """
    try:
        logger.info(f"Starting agent session for room: {ctx.room.name}")
        
        # Get template_id and configs from room attributes (set by token generation)
        template_id = None
        try:
            # Check local participant attributes first
            if ctx.room.local_participant and ctx.room.local_participant.attributes:
                template_id = ctx.room.local_participant.attributes.get('template_id')
            
            # If not found, check remote participants (user who joined)
            if not template_id:
                for participant in ctx.room.remote_participants.values():
                    if participant.attributes and 'template_id' in participant.attributes:
                        template_id = participant.attributes.get('template_id')
                        break
            
            if template_id:
                logger.info(f"Found template_id in room attributes: {template_id}")
        except Exception as e:
            logger.warning(f"Could not read template_id from room attributes: {e}")

        # Fallback: voice-test sessions may place template_id in room metadata.
        if not template_id:
            try:
                raw_meta = getattr(ctx.room, "metadata", None)
                if raw_meta:
                    import json as _json
                    meta = _json.loads(raw_meta) if isinstance(raw_meta, str) else raw_meta
                    if isinstance(meta, dict) and meta.get("template_id"):
                        template_id = meta.get("template_id")
                        logger.info(f"Found template_id in room metadata: {template_id}")
            except Exception:
                pass
        
        # If template_id not found and this is a SIP call, use default
        if not template_id and is_sip_room(ctx.room.name):
            template_id = DEFAULT_SIP_TEMPLATE_ID
            logger.info(
                f"SIP call detected (room: {ctx.room.name}), "
                f"using default template: {template_id}"
            )
        
        # Get STT/LLM/TTS configs from room attributes
        stt_config, llm_config, tts_config = get_configs_from_room(ctx)
        
        # Create STT instance from config or use defaults
        stt_instance = create_stt_from_config(stt_config)
        if not stt_instance:
            logger.info("Using default STT configuration (Groq)")
            groq_base_url = "https://api.groq.com/openai/v1"
            stt_instance = openai.STT(
                model="whisper-large-v3",
                api_key=GROQ_API_KEY,
                base_url=groq_base_url,
            )
        else:
            logger.info(f"Using STT config: provider={stt_config.get('provider')}, model={stt_config.get('model')}")
        
        # Create LLM instance from config or use defaults
        llm_instance = create_llm_from_config(llm_config)
        if not llm_instance:
            logger.info("Using default LLM configuration (Groq)")
            groq_base_url = "https://api.groq.com/openai/v1"
            llm_instance = openai.LLM(
                model="llama-3.1-8b-instant",
                api_key=GROQ_API_KEY,
                base_url=groq_base_url,
            )
        else:
            logger.info(f"Using LLM config: provider={llm_config.get('provider')}, model={llm_config.get('model')}")
        
        # Create TTS instance from config or use defaults
        tts_instance = create_tts_from_config(tts_config)
        if not tts_instance:
            logger.info("Using default TTS configuration (Azure)")
            tts_instance = azure.TTS(
                voice="en-IN-RehaanNeural",
            )
        else:
            logger.info(f"Using TTS config: provider={tts_config.get('provider')}, voice={tts_config.get('voice')}")

        voice_test = is_voice_test_room(ctx)
        if voice_test:
            logger.info("Voice-test session detected")

        session = AgentSession(
            stt=stt_instance,
            llm=llm_instance,
            tts=tts_instance,
            vad=silero.VAD.load(),
        )

        await session.start(
            room=ctx.room,
            agent=Assistant(template_id=template_id),
            room_input_options=RoomInputOptions(
                close_on_disconnect=False,
            ),
        )

        logger.info("Agent session started successfully")
        await _wait_for_caller(ctx, voice_test)
        logger.info("Agent is ready to speak")
        await session.say(
            "Welcome to Deepija Telecom support, what do you want to know about us?",
            allow_interruptions=True,
        )

    except Exception as e:
        logger.error(f"Failed to start agent session: {e}", exc_info=True)
        raise



if __name__ == "__main__":
    """
    Main entry point for running the agent.
    
    Starts the LiveKit agent worker with configuration from environment variables.
    """
    try:
        logger.info("Starting LiveKit agent worker...")
        logger.info(f"Connecting to LiveKit server: {LIVEKIT_URL}")
        
        # Test connection before starting (non-blocking, just a warning)
        if not test_livekit_connection(LIVEKIT_URL):
            logger.warning(
                "⚠️  WARNING: Cannot connect to LiveKit server. "
                "The agent will keep retrying, but make sure:\n"
                "  1. The LiveKit server is running\n"
                "  2. The server address is correct in .env.local\n"
                "  3. Network connectivity is available\n"
                "  4. Firewall allows connections to the server port"
            )
        
        # Create AgentServer from WorkerOptions
        # Set agent name for explicit dispatch
        voice_test_agent_name = os.environ.get("VOICE_TEST_AGENT_NAME", "voice-test-agent").strip() or "voice-test-agent"
        agent_port = int(os.environ.get("VOICE_TEST_AGENT_PORT", "8084"))
        server = AgentServer.from_server_options(
            agents.WorkerOptions(
                entrypoint_fnc=entrypoint,
                ws_url=LIVEKIT_URL,
                api_key=LIVEKIT_API_KEY,
                api_secret=LIVEKIT_API_SECRET,
                port=agent_port,
                agent_name=voice_test_agent_name,
            )
        )
        
        # Run the server
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        loop.slow_callback_duration = 0.1  # 100ms
        
        # Set up signal handlers for graceful shutdown
        shutdown_state = {"triggered": False}
        
        def _handle_exit(sig, frame):
            if not shutdown_state["triggered"]:
                shutdown_state["triggered"] = True
                logger.info("Received shutdown signal, shutting down gracefully...")
                if loop.is_running():
                    asyncio.create_task(server.aclose())
                else:
                    loop.run_until_complete(server.aclose())
        
        signal.signal(signal.SIGTERM, _handle_exit)
        signal.signal(signal.SIGINT, _handle_exit)
        
        async def _run_server():
            try:
                await server.run(devmode=False, unregistered=False)
            except Exception as e:
                logger.error(f"Server run failed: {e}", exc_info=True)
                raise
        
        try:
            loop.run_until_complete(_run_server())
        except KeyboardInterrupt:
            logger.info("Agent worker stopped by user")
        except Exception as e:
            logger.error(f"Failed to start agent worker: {e}", exc_info=True)
            raise
        finally:
            loop.close()
            
    except ValueError as e:
        logger.error(f"Configuration error: {e}")
        raise
    except Exception as e:
        logger.error(f"Failed to start agent worker: {e}", exc_info=True)
        raise
