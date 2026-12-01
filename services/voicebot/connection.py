"""Per-call WebSocket connection state."""
import asyncio
import logging
import queue
import uuid
from services.voicebot.constants import SAMPLE_RATE
from services.voicebot.text import _extract_stt_phrase_hints

class WebSocketConnection:
    def __init__(self, websocket, call_uuid=None, client_id=None):
        self.websocket = websocket
        self.uuid = call_uuid or str(uuid.uuid4())
        self.client_id = client_id or "default"
        self.logger = logging.getLogger("default")
        self.debug_logger = None                 # Debug logger for flow events
        self.debug_log_file = None               # Debug log file path
        self.tts_queue = asyncio.Queue()         # For TTS messages (async)
        self.speech_audio_queue = queue.Queue()    # For audio chunks (thread-safe)
        self.message_log = []
        self.estimated_cost = 0.0
        self.log_file = None
        self.is_streaming = False                # Controls TTS streaming
        self.audio_chunk_counter = 1
        self.call_uuid = call_uuid
        self.conversation_active = False          # Track if conversation is active
        self.welcome_sent = False                 # Track if welcome message was sent
        self.pending_hangup = False               # Track if hangup is pending after TTS completion
        self.stream_sid = None                    # Store stream_sid from adapter for transcript events
        self.bot_id = None                        # Bot id from custom parameters
        self.bot_config = None                    # Dynamic BotConfig from DB (prompt/tools/validations)
        self.system_prompt = None                 # Resolved system prompt for this call
        self.input_encoding = "mulaw"             # Audio encoding from bridge
        self.input_sample_rate = SAMPLE_RATE      # Sample rate reported by bridge media format
        self.tts_voice = None                     # Per-bot TTS voice
        self.tts_language = None                  # Per-bot TTS language/locale
        self.stt_language = None                  # Per-bot STT language/locale
        self.stt_provider = "azure"               # stt provider: azure | sarvam
        self.tts_provider = "azure"               # tts provider: azure | sarvam
        self.stt_started = False                  # Track STT worker start
        self.voice_settings = {}                 # Per-bot voice settings
        self.response_delay_s = 0.0              # Per-bot response delay
        self.silence_timeout_s = None            # Per-bot silence timeout
        self.interrupt_sensitivity = "medium"    # Per-bot interrupt sensitivity
        self.transfer_offer_pending = False      # Awaiting user confirmation to transfer
        self.transfer_initiated = False          # Transfer event sent
        self.hangup_offer_pending = False        # Soft hangup confirm pending
        self.sales_offer_pending = False         # Sales callback consent pending
        self.max_call_duration_task = None       # Max call duration hangup task
        self.call_started_monotonic = None
        self.tts_playing = False                # Track if bot TTS is currently playing
        self.last_interrupt_ts = 0.0            # Debounce repeated interruptions
        self.last_bot_text = ""                # Last bot utterance for echo suppression
        self.last_bot_tts_ts = 0.0             # Timestamp of last bot TTS start
        self.stt_mute_until = 0.0              # Ignore STT until this time (post-TTS echo guard)
        self.ignore_bridge_clear_until_ts = 0.0  # Ignore echoed clear events after local barge-in
        self.current_tts_message = ""            # Message currently being spoken by TTS
        self.interrupted_tts_message = ""        # Last bot message paused due to caller speech
        self.user_currently_speaking = False     # Track active caller speech turn
        self.awaiting_stt_result = False         # Wait for STT before auto-resuming bot speech
        self.last_user_audio_ts = 0.0            # Last detected speech-energy timestamp
        # FIX: Reduced from 2.5 to 1.5 seconds
        self.resume_after_silence_s = 0.9        # Resume bot speech after short caller silence
        self.silence_resume_task = None          # Pending resume task after caller silence
        self.last_processed_transcript = ""      # Track last processed to prevent duplicates from early response
        self.pending_recognizing_timer = None    # Timer to force response if Azure takes too long
        self.processing_early_response = False   # Track early response state
        self.inflight_transcripts = set()        # Transcripts currently being processed by the LLM
        self.recent_transcript_times = {}        # Recently completed transcript keys for dedupe
        self.llm_model = "llama-3.1-8b-instant"  # Fast low-cost default for voice calls
        self.llm_temperature = 0.3               # Lower randomness for stable voice replies
        self.llm_max_completion_tokens = 100     # Keep replies short and production-friendly
        self.stt_phrase_hints = _extract_stt_phrase_hints(None, self.client_id)
        self.last_partial_dispatch_key = ""
        self.enable_partial_llm = False          # Safer default for production voice calls
        self.partial_min_words = 5               # Minimum stable words before partial dispatch
        self.partial_dispatch_delay_s = 0.45     # Let STT stabilize before barge-in dispatch
        self.tts_stream_min_words = 3            # Stream first TTS phrase sooner
        self.active_response_generation = 0
        self.active_response_reason = "idle"
        self.active_response_task = None
        self.groq_api_key = None                  # filled from DB only
        self._groq_client = None
        self._groq_client_api_key = None
        self.azure_speech_settings = {}           # filled from DB only
        self.sarvam_settings = {}                 # filled from DB only
        self.provider_runtime = None              # last bot provider runtime dict
        self.caller_mobile = None
        self.from_number = None
        self.to_number = None
        self.did_number = None
        self.call_direction = "incoming"
        self.call_type = None
        self.customer_identified = False
        self.customer_name = None
        self.org_customer_id = None
        self.ticket_count = None
        self.ticket_flow_stage = None
        self.ticket_created = False
        self.ticket_closing_message_spoken = False
        self.ticketing_exit_message = None
        self.ticketing_api_enabled = False
        self.route_client_id = None
        self.tenant_id = None
        self.tenant_provider_config = None
        self.start_custom_parameters = {}
        self.dynamic_variable_values = {}
        self.hangup_complete_event = asyncio.Event()
        self.suppress_stt_during_welcome = False
        self.call_trace_log_path = None
        self.call_trace_log_base = None
        self.call_trace_log_dir = None
        self.call_trace_has_error = False
        self._call_trace_lock = None
        self.metrics = {
            "interruptions": 0,
            "llm_turns": 0,
            "tts_chunks_streamed": 0,
        }
        # --- assignment logging (goes to connection.logger → voicebot_groq.log after create_log) ---
    _LOG_ASSIGN_ATTRS = frozenset({
        "bot_id", "tenant_id", "client_id",
        "stt_provider", "tts_provider", "tts_voice",
        "stt_language", "tts_language", "llm_model",
        "groq_api_key", "azure_speech_settings", "sarvam_settings",
        "provider_runtime", "tenant_provider_config", "voice_settings",
    })
    _SECRET_KEYS = frozenset({
        "api_key", "speech_key", "key", "token", "secret", "password",
    })

    def _mask_for_log(self, name, value):
        if name == "groq_api_key":
            return f"set:{len(str(value))}" if value else "missing"
        if isinstance(value, dict):
            out = {}
            for k, v in value.items():
                lk = str(k).lower()
                if lk in self._SECRET_KEYS or "key" in lk or "secret" in lk or "token" in lk:
                    out[k] = f"set:{len(str(v))}" if v else "missing"
                elif isinstance(v, dict):
                    out[k] = self._mask_for_log(name, v)
                else:
                    out[k] = v
            return out
        return value

    def __setattr__(self, name, value):
        object.__setattr__(self, name, value)
        if name in ("logger", "debug_logger", "_call_trace_lock", "metrics"):
            return
        if name not in getattr(type(self), "_LOG_ASSIGN_ATTRS", ()):
            return
        log = object.__getattribute__(self, "__dict__").get("logger")
        if log is None or not hasattr(log, "info"):
            return
        # Skip until real file logger is attached (handlers clear → FileHandler)
        if not getattr(log, "handlers", None):
            return
        try:
            uid = object.__getattribute__(self, "uuid")
        except Exception:
            uid = "?"
        try:
            display = self._mask_for_log(name, value)
            log.info("[%s] connection.%s = %r", uid, name, display)
            # Also write into debug log file if present
            dlog = object.__getattribute__(self, "__dict__").get("debug_logger")
            if dlog is not None:
                dlog.info("ASSIGN connection.%s = %r", name, display)
        except Exception:
            pass
    
