"""
LiveKit to Exotel-Style WebSocket Adapter

Bridges LiveKit SIP calls to Exotel-style WebSocket API for AI voice bot services.
Implements the exact Exotel event format as specified in REQUIREMENTS.md
"""

import asyncio
import array
import audioop
import base64
import json
import logging
import shutil
import time
import uuid
import os
import wave
import subprocess
import threading
from datetime import datetime
from pathlib import Path
from typing import Optional, Callable, Dict, Any, Tuple, List
from utils.datetime_utc import elapsed_seconds, utc_now
from urllib.parse import urlparse, parse_qs
import aiohttp
import jwt
import numpy as np
import pytz
from livekit import rtc,api
from livekit.rtc import AudioFrame, AudioStream, AudioFrameEvent, LocalAudioTrack, AudioSource, RemoteAudioTrack
from livekit.api import room_service
from livekit.protocol import egress as egress_proto
from utils.config import get_webhook_logger_host, get_webhook_logger_port
from utils.config import (
    get_egress_recording_output_dir,
    get_livekit_http_url,
    get_livekit_api_key,
    get_livekit_api_secret,
)
from utils.config import get_env_data_value
from services.redis_service import get_redis_service
from services.vendor_call_file_log import (
    start_vendor_call_log,
    stop_vendor_call_log,
)

logger = logging.getLogger(__name__)

# Process-wide cache for IVR audio preprocessed into 48kHz PCM16 mono with headroom.
# This avoids per-call ffmpeg work and prevents clipping artifacts during playback.
_IVR_CACHE_LOCK = threading.Lock()
_IVR_PCM48_CACHE: Dict[str, bytes] = {}
_ACTIVE_CALL_EGRESS_LOCK = threading.Lock()
_ACTIVE_CALL_EGRESS: Dict[str, str] = {}

# LLM pricing: USD per 1M tokens (input/output).
# Source: https://groq.com/pricing
MODEL_TOKEN_PRICING_PER_MILLION = {
    "llama-3.1-8b-instant": {"input": 0.05, "output": 0.08},
}


def _configured_recording_backend() -> str:
    """egress | python — honor servers.yaml recording.backend (default python)."""
    try:
        from utils.config import apply_servers_to_environ

        apply_servers_to_environ()
    except Exception:
        pass
    raw = (os.getenv("RECORDING_BACKEND") or "python").strip().lower()
    if raw in {"egress", "livekit"}:
        return "egress"
    return "python"


class _CallRecordingMixer:
    """
    Mix caller + bot PCM onto one shared mono timeline (8 kHz).
    Same approach as Incoming/agent.py — wall-clock placement avoids burst stacking.
    """

    def __init__(self, sample_rate: int = 8000):
        self.sample_rate = int(sample_rate)
        self._lock = asyncio.Lock()
        self._start = time.monotonic()
        self._buf = array.array("h")
        self._bot_pos = 0
        self._bot_started = False
        self._caller_pos = 0
        self._caller_started = False

    def _ensure(self, end_sample: int) -> None:
        need = max(0, int(end_sample))
        if len(self._buf) < need:
            self._buf.extend([0] * (need - len(self._buf)))

    @staticmethod
    def _soft_sum(existing: int, incoming: int) -> int:
        v = existing + incoming
        if -32768 <= v <= 32767:
            return v
        x = v / 32768.0
        y = x / (1.0 + abs(x))
        return int(max(-32768, min(32767, y * 32768.0)))

    def _place(self, n: int, *, direction: str, wall_start: int) -> tuple[int, int]:
        if direction == "bot":
            if not self._bot_started:
                start = max(0, wall_start)
                self._bot_started = True
            else:
                start = max(self._bot_pos, wall_start)
            end = start + n
            self._bot_pos = end
            return start, end
        if not self._caller_started:
            start = max(0, wall_start)
            self._caller_started = True
        else:
            start = max(self._caller_pos, wall_start)
        end = start + n
        self._caller_pos = end
        return start, end

    async def mix(self, pcm: bytes, *, direction: str) -> None:
        if not pcm:
            return
        n = len(pcm) // 2
        if n <= 0:
            return
        samples = array.array("h")
        samples.frombytes(pcm[: n * 2])
        stream_gain = 0.50 if direction == "bot" else 1.0
        now = time.monotonic()
        wall_end = max(n, int((now - self._start) * self.sample_rate))
        wall_start = wall_end - n
        async with self._lock:
            start, end = self._place(n, direction=direction, wall_start=wall_start)
            self._ensure(end)
            for i, s in enumerate(samples):
                idx = start + i
                incoming = int(int(s) * stream_gain)
                self._buf[idx] = self._soft_sum(int(self._buf[idx]), incoming)

    async def write_wav(self, path: Path) -> int:
        async with self._lock:
            data = self._buf.tobytes()
        path.parent.mkdir(parents=True, exist_ok=True)
        with wave.open(str(path), "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(self.sample_rate)
            wf.writeframes(data)
        return len(data)


def _normalize_sip_identity_value(value: str) -> str:
    """Normalize participant-provided SIP identity text before parsing."""
    return str(value).strip().strip('"').strip("'")


def _parse_agent_name_fields(
    value: Optional[str],
) -> Tuple[Optional[str], Optional[str], Optional[str]]:
    """
    Parse agent_name/display name into (from_number, call_sid, custom_fields).
    Expected format: "<from_number>~<call_sid>~<custom_fields>".
    """
    if not value:
        return None, None, None

    value = _normalize_sip_identity_value(str(value))
    # Index 2 is optional; if more than 3 segments exist, treat the remainder as part of custom_fields.
    parts = [p.strip() for p in str(value).split("~")]
    from_number = parts[0] if len(parts) > 0 and parts[0] else None
    call_sid = parts[1] if len(parts) > 1 and parts[1] else None
    custom_fields = "~".join(parts[2:]) if len(parts) > 2 and any(parts[2:]) else None
    return from_number, call_sid, custom_fields


class WavRecorder:
    def __init__(self, filepath: str, sample_rate: int = 16000, channels: int = 2):
        self.filepath = filepath
        self.sample_rate = sample_rate
        self.channels = channels
        self._lock = threading.Lock()
        self.wav = wave.open(filepath, "wb")
        self.wav.setnchannels(channels)
        self.wav.setsampwidth(2)  
        self.wav.setframerate(sample_rate)

    def write(self, pcm_bytes: bytes) -> None:
        with self._lock:
            self.wav.writeframes(pcm_bytes)

    def write_customer(self, pcm_bytes: bytes) -> None:
        if not pcm_bytes:
            return
        with self._lock:
            if self.channels == 2:
                stereo = audioop.tostereo(pcm_bytes, 2, 1.0, 0.0)  # left
                self.wav.writeframes(stereo)
            else:
                self.wav.writeframes(pcm_bytes)

    def write_bot(self, pcm_bytes: bytes) -> None:
        if not pcm_bytes:
            return
        with self._lock:
            if self.channels == 2:
                stereo = audioop.tostereo(pcm_bytes, 2, 0.0, 1.0)  # right
                self.wav.writeframes(stereo)
            else:
                self.wav.writeframes(pcm_bytes)

    def close(self) -> None:
        with self._lock:
            self.wav.close()


class LiveKitExotelAdapter:
    """
    Adapter that bridges LiveKit SIP calls to Exotel-style WebSocket API.
    
    Implements Exotel event format:
    - connected: {"event": "connected"}
    - start: {"event": "start", "sequence_number": 1, "stream_sid": "...", "start": {...}}
    - stop: {"event": "stop", "sequence_number": N, "stream_sid": "...", "stop": {...}}
    - media: {"event": "media", "sequence_number": N, "stream_sid": "...", "media": {...}}
    """
    
    def __init__(
        self,
        room_name: str,
        ai_websocket_url: str,
        livekit_url: str,
        livekit_api_key: str,
        livekit_api_secret: str,
        event_callback: Optional[Callable[[str, Dict[str, Any]], None]] = None,
        sample_rate: int = 16000,
        num_channels: int = 1,
        log_dir: str = "logs/calls",
        log_format: str = "json",  # "json" or "text"
        log_file_uuid: Optional[str] = None,  # UUID for log file name
        account_sid: Optional[str] = None,  # Account SID for start event
        custom_field: Optional[Dict[str, Any]] = None,  # Custom fields from API request
        status_callback: Optional[str] = None,  # Webhook URL for status updates
        call_sid: Optional[str] = None,  # Call SID for webhook payload
        from_number: Optional[str] = None,  # From number for webhook payload
        to_number: Optional[str] = None,  # To number for webhook payload
        recording_enabled: Optional[bool] = None,
        ai_websocket_headers: Optional[Dict[str, str]] = None,
    ):
        """
        Initialize the adapter.
        
        Args:
            room_name: LiveKit room name to connect to
            ai_websocket_url: WebSocket URL of AI service (may include query params)
            livekit_url: LiveKit WebSocket URL
            livekit_api_key: LiveKit API key
            livekit_api_secret: LiveKit API secret
            event_callback: Optional callback for events
            sample_rate: Audio sample rate (default 16kHz)
            num_channels: Number of audio channels (default 1)
            log_dir: Directory to store log files (default: "logs")
            log_format: Log format - "json" or "text" (default: "json")
            log_file_uuid: Optional UUID for log file name (default: auto-generate UUID)
            account_sid: Account SID for start event (default: empty string)
            custom_field: Custom fields from API request (default: empty dict)
        """
        self.room_name = room_name
        self.ai_websocket_url = ai_websocket_url
        self.ai_websocket_headers = {
            str(key): str(value)
            for key, value in (ai_websocket_headers or {}).items()
            if key and value is not None and str(value) != ""
        }
        self.livekit_url = livekit_url
        self.livekit_api_key = livekit_api_key
        self.livekit_api_secret = livekit_api_secret
        self.event_callback = event_callback
        self.sample_rate = sample_rate
        self.num_channels = num_channels
        # µ-law/A-law stays at 8 kHz. linear16 bots (Vocallabs 48 kHz, Kapture 16 kHz)
        # publish at the bot native rate so LiveKit/SIP resample once.
        # Explicit BOT_PLAYBACK_RATE still wins when set in the environment.
        raw_playback = os.environ.get("BOT_PLAYBACK_RATE")
        self._playback_rate_locked = bool(raw_playback and str(raw_playback).strip())
        try:
            self._output_sample_rate = int(
                (raw_playback if self._playback_rate_locked else None) or 8000
            )
        except (TypeError, ValueError):
            self._output_sample_rate = 8000
            self._playback_rate_locked = False
        if self._output_sample_rate not in (8000, 16000, 24000, 44100, 48000):
            logger.warning(
                "Invalid BOT_PLAYBACK_RATE=%s; falling back to 8000",
                self._output_sample_rate,
            )
            self._output_sample_rate = 8000
            self._playback_rate_locked = False
        self._audio_source_rate: Optional[int] = None
        self.log_format = log_format.lower()
        self.account_sid = account_sid or ""
        self.custom_field = custom_field or {}
        self.status_callback = status_callback
        self.call_sid = call_sid
        self.from_number = from_number
        self.to_number = to_number
        self._egress_started = False
        self._egress_enabled = False
        self._media_timestamp = 0

        # Bot protocol + encoding defaults.
        # Keep naming aligned with Incoming/convox_ws_bridge.py.
        # - "exotel"/"sigma": snake_case fields, PCM16 (audio/x-l16) at self.sample_rate
        # - "convox": camelCase fields (streamSid/mediaFormat), typically mulaw at 8k
        self.protocol_mode = "convox"
        self.caller_to_bot_encoding = "mulaw"
        self.bot_to_caller_encoding = "mulaw"
        self.sample_rate = 8000
        # Aliases (preferred) to match ConvoxBridge names.
        self.audio_encoding = self.caller_to_bot_encoding          # caller -> bot
        self.bot_audio_encoding = self.bot_to_caller_encoding      # bot -> caller
        self.bot_audio_sample_rate = 8000
        # If true, send both schemas (camelCase + snake_case) for start/media to maximize compatibility.
        self._also_send_exotel_keys = False
        # Apply URL/host media profile before any AudioSource / AudioStream is created.
        self._custom_parameters = self._parse_custom_parameters(self.ai_websocket_url)
        self._apply_bot_profile_from_params()

        


        # Model metadata for transcript summaries.
        # NOTE: The adapter itself does not run STT/LLM/TTS; it bridges audio to an external bot.
        # These values reflect the configured/expected pipeline on this server.
        self.llm_provider = os.environ.get("LLM_PROVIDER", "groq")
        self.llm_model = os.environ.get("LLM_MODEL", "llama-3.1-8b-instant")
        self.stt_provider = os.environ.get("STT_PROVIDER", "azure").lower()
        self.stt_model = os.environ.get("STT_MODEL", "azure-speech-to-text")
        self.stt_language = os.environ.get("AZURE_SPEECH_LANGUAGE", "en-US")
        self.tts_provider = os.environ.get("TTS_PROVIDER", "azure").lower()
        self.tts_voice = os.environ.get("AZURE_TTS_VOICE") or os.environ.get("TTS_VOICE") or "unknown"
        
        # Webhook status tracking (prevent duplicate webhooks)
        self._sent_statuses = set()
        self._call_finalized = False
        self._call_start_time: Optional[datetime] = None
        self._previous_sip_status: Optional[str] = None  # Track previous SIP status for logging
        self._last_sip_call_id: Optional[str] = None  # Store SIP call ID when extracted
        
        # Setup logging under tenant/direction/did/...
        tenant_for_logs = ""
        if isinstance(self.custom_field, dict):
            tenant_for_logs = str(
                self.custom_field.get("tenant_id")
                or self.custom_field.get("tenantId")
                or ""
            ).strip()
        did_for_logs = "".join(ch for ch in str(self.from_number or "") if ch.isdigit()) or "unknown"
        phone_for_logs = "".join(ch for ch in str(self.to_number or "") if ch.isdigit()) or "unknown"
        try:
            from utils.config import build_calls_log_dir, build_transcription_json_log_dir

            scoped_calls = build_calls_log_dir(
                tenant_id=tenant_for_logs or "unknown",
                direction="outgoing",
                did=did_for_logs,
                phone=phone_for_logs,
            )
            self.log_dir = Path(scoped_calls)
        except Exception:
            self.log_dir = Path(log_dir)
            date_str = datetime.utcnow().strftime("%Y-%m-%d")
            self.log_dir = self.log_dir / date_str
        self.log_dir.mkdir(parents=True, exist_ok=True)
        date_dir = self.log_dir
        
        timestamp_str = datetime.utcnow().strftime("%Y%m%d%H%M%S")
        
        if log_file_uuid:
            log_file_name = f"{log_file_uuid}_{timestamp_str}.{self.log_format}"
        else:
            log_file_name = f"{uuid.uuid4()}_{timestamp_str}.{self.log_format}"
        
        self.log_file = date_dir / log_file_name
        self._log_tenant_id = tenant_for_logs or "unknown"
        self._log_did = did_for_logs
        self._log_phone = phone_for_logs
        
        # Setup transcript file (matching voicebot_transcriptions JSON format)
        if log_file_uuid:
            call_sid_for_transcript = log_file_uuid
        else:
            call_sid_for_transcript = str(uuid.uuid4())
        
        try:
            from utils.config import build_transcription_json_log_dir

            transcript_date_dir = Path(
                build_transcription_json_log_dir(
                    tenant_id=self._log_tenant_id,
                    direction="outgoing",
                    did=self._log_did,
                    phone=self._log_phone,
                )
            )
        except Exception:
            now_ist = datetime.now(pytz.timezone("Asia/Kolkata"))
            transcript_date = now_ist.strftime("%Y-%m-%d")
            transcript_date_dir = Path("/var/www/html/livekit/logs/transcript") / transcript_date
        transcript_date_dir.mkdir(parents=True, exist_ok=True)
        
        self.transcript_file = transcript_date_dir / f"transcription_{call_sid_for_transcript}.json"
        self.transcript_start_time = self._get_indian_time()
        self.transcript_entries = []  # Store transcript entries in memory
        
        # Initialize transcript file
        self._init_transcript_file()
        
        self._setup_call_logger()
        self._vendor_call_log = start_vendor_call_log(
            direction="outgoing",
            call_sid=str(self.call_sid or log_file_uuid or self.room_name or ""),
            caller_number=self.to_number or self.from_number or "unknown",
            tenant_id=self._log_tenant_id,
            did_number=self._log_did,
        )
        
        # LiveKit components
        self.room: Optional[rtc.Room] = None
        self.sip_participant: Optional[rtc.RemoteParticipant] = None
        self.audio_stream: Optional[AudioStream] = None
        self.pending_audio_track: Optional[rtc.Track] = None  # Track waiting for call to be answered
        
        # AI WebSocket components
        self.ai_ws: Optional[aiohttp.ClientWebSocketResponse] = None
        self.ai_ws_session: Optional[aiohttp.ClientSession] = None
        self._ai_connect_task: Optional[asyncio.Task] = None
        
        # Audio output (TTS from AI → LiveKit)
        self.audio_source: Optional[AudioSource] = None
        self.audio_track: Optional[LocalAudioTrack] = None
        self.audio_publication: Optional[rtc.LocalTrackPublication] = None
        self._audio_output_lock = asyncio.Lock()
        
        # State management
        self.is_connected = False
        self.is_streaming = False
        self._sequence_number = 0
        self._chunk_number = 0  # Track chunk number for media events
        self._media_log_counter = 0  # Throttle journal media logs
        self._stream_sid: Optional[str] = None
        self._start_event_sent = False
        self._start_event_lock = asyncio.Lock()
        self._call_info: Dict[str, str] = {}
        self._custom_parameters: Dict[str, str] = {}
        self._is_transfer = False
        self._transfer_to: Optional[str] = None
        self.sip_participant_identity: Optional[str] = None  # Store identity for comparison
        self.greeting_received = False  # Track if bot has sent first greeting (TTS)
        self._call_ending = False  # Flag to prevent duplicate end_call calls
        self._report_hangup_cause: Optional[str] = None
        
        # End call phrase detection
        self.end_call_phrases = [
            "no thank you", "no thanks", "not interested", "bye", "goodbye", 
            "i'm not interested", "i don't want", "no i don't", "hang up",
            "end call", "disconnect", "stop calling"
        ]
        
        # Tasks
        self._audio_task: Optional[asyncio.Task] = None
        self._tts_task: Optional[asyncio.Task] = None
        self._no_answer_timer: Optional[asyncio.Task] = None
        self._cleanup_done = False
        self.recorder: Optional[WavRecorder] = None

        recording_call_key = self.call_sid or self.room_name or str(uuid.uuid4())
        recording_call_key = "".join(
            ch if ch.isalnum() or ch in ("-", "_") else "_"
            for ch in recording_call_key
        ) or str(uuid.uuid4())
        call_recording_enabled = True if recording_enabled is None else bool(recording_enabled)
        try:
            from utils.config import apply_servers_to_environ, get_call_recording_enabled

            apply_servers_to_environ()
            if recording_enabled is None:
                call_recording_enabled = bool(get_call_recording_enabled(True))
        except Exception:
            pass

        try:
            from utils.config import build_recordings_log_dir

            self._recordings_dir = Path(
                build_recordings_log_dir(
                    tenant_id=getattr(self, "_log_tenant_id", None) or "unknown",
                    direction="outgoing",
                    did=getattr(self, "_log_did", None) or "unknown",
                    phone=getattr(self, "_log_phone", None) or "unknown",
                )
            ).resolve()
        except Exception:
            _rec_base = Path(get_egress_recording_output_dir()).resolve()
            _rec_day = datetime.now().strftime("%Y-%m-%d")
            self._recordings_dir = _rec_base / _rec_day
        try:
            self._recordings_dir.mkdir(parents=True, exist_ok=True)
            try:
                self._recordings_dir.chmod(0o777)
            except Exception:
                logger.debug("Could not chmod recordings directory %s", self._recordings_dir, exc_info=True)
        except Exception:
            logger.warning("Could not prepare recordings directory %s", self._recordings_dir, exc_info=True)
        self._recording_enabled = call_recording_enabled
        self._use_python_recording = (
            call_recording_enabled and _configured_recording_backend() == "python"
        )
        self._recording_egress_mode = (
            "python_local_mixer"
            if self._use_python_recording
            else ("room_composite_sdk_audio_only" if call_recording_enabled else "disabled")
        )
        self._recording_start_lock = asyncio.Lock()
        self._recording_stop_lock = asyncio.Lock()
        self._recording_start_task: Optional[asyncio.Task] = None
        self._recording_started = False
        self._egress_id: Optional[str] = None
        self._hls_monitor_enabled = False
        self._hls_monitor_started = False
        self._hls_monitor_egress_id: Optional[str] = None
        self._hls_monitor_dir: Optional[Path] = None
        self._recording_filepath_base: Optional[str] = str(self._recordings_dir / recording_call_key)
        self._recording_relpath: Optional[str] = str(self._recordings_dir / f"{recording_call_key}.wav")
        self._recording_output_format = "wav" if call_recording_enabled else "disabled"
        self._recording_keep_source = False
        # Write egress OGG into flat staging (docker mount); finalize converts into tenant .wav for UI.
        staging_dir = Path(get_egress_recording_output_dir() or "/var/www/html/livekit/recordings") / "_egress" / recording_call_key
        try:
            staging_dir.mkdir(parents=True, exist_ok=True)
            staging_dir.chmod(0o777)
        except Exception:
            logger.debug("Could not prepare staging dir %s", staging_dir, exc_info=True)
        self._recording_source_relpath: Optional[str] = str(staging_dir / f"{recording_call_key}.ogg")
        self._recording_source_path: Optional[Path] = staging_dir / f"{recording_call_key}.ogg"
        self._recording_target_path: Optional[Path] = self._recordings_dir / f"{recording_call_key}.wav"
        self._recording_sdk_source_requested = call_recording_enabled and not self._use_python_recording
        self._recording_sdk_source_enabled = False
        self._recording_backend = "python" if self._use_python_recording else "room_composite"
        self._recording_db_path: Optional[str] = None  # path persisted to call_details.call_recording
        self._python_mixer: Optional[_CallRecordingMixer] = None
        self._track_recording_egress_ids: Dict[str, str] = {}
        self._track_recording_source_paths: Dict[str, Path] = {}
        self._init_track_recording_paths()

        # Track SIDs we observe/publish
        self._sip_audio_track_sid: Optional[str] = None
        self._tts_audio_track_sid: Optional[str] = None

        self._mixed_audio_source: Optional[AudioSource] = None
        self._mixed_audio_track: Optional[LocalAudioTrack] = None
        self._mixed_audio_publication: Optional[rtc.LocalTrackPublication] = None
        self._mixed_audio_track_sid: Optional[str] = None
        self._mixed_track_lock = asyncio.Lock()
        self._rec_customer_stream: Optional[AudioStream] = None
        self._rec_customer_task: Optional[asyncio.Task] = None
        self._rec_frame_ms = 20
        self._rec_customer_q: "asyncio.Queue[bytes]" = asyncio.Queue(maxsize=1)
        self._rec_bot_q: "asyncio.Queue[bytes]" = asyncio.Queue(maxsize=1)
        self._rec_mixer_task: Optional[asyncio.Task] = None
        self._audio_track_lock = asyncio.Lock()
        self._handled_audio_track_sid: Optional[str] = None

        ivr_flag = (get_env_data_value("IVR_MODE", "0") or "0").strip()
        self._ivr_mode_enabled = ivr_flag in ("1", "true", "True", "yes", "Y")
        self._ivr_played = False
        self._ivr_wav_path = str(Path(__file__).parent.parent / "docs" / "welcome.wav")
    
    def _ensure_wav_recorder(self) -> None:
        """Start local python mixer when RECORDING_BACKEND=python (servers.yaml)."""
        if not self._recording_enabled or not getattr(self, "_use_python_recording", False):
            return
        if self._python_mixer is not None:
            return
        self._python_mixer = _CallRecordingMixer(sample_rate=8000)
        logger.info(
            "Python call recording mixer started call_sid=%s target=%s",
            self.call_sid,
            self._recording_target_path,
        )

    async def _record_pcm(self, pcm: bytes, *, direction: str, sample_rate: Optional[int] = None) -> None:
        if not self._python_mixer or not pcm:
            return
        try:
            src_rate = int(sample_rate or self._python_mixer.sample_rate)
            data = pcm
            if src_rate != self._python_mixer.sample_rate and data:
                state_attr = "_python_mix_rate_state_bot" if direction == "bot" else "_python_mix_rate_state_caller"
                state = getattr(self, state_attr, None)
                data, state = audioop.ratecv(
                    data,
                    2,
                    1,
                    src_rate,
                    self._python_mixer.sample_rate,
                    state,
                )
                setattr(self, state_attr, state)
            await self._python_mixer.mix(data, direction=direction)
        except Exception as exc:
            logger.debug(
                "Python recording mix failed call_sid=%s direction=%s: %s",
                self.call_sid,
                direction,
                exc,
            )

    async def _finalize_python_recording(self) -> None:
        """Flush local mixer to tenant .wav and persist call_details.call_recording."""
        mix = self._python_mixer
        self._python_mixer = None
        target = self._recording_target_path
        if mix is None or not target:
            return
        try:
            nbytes = await mix.write_wav(Path(target))
            if Path(target).is_file() and Path(target).stat().st_size > 44:
                self._recording_db_path = str(Path(target).resolve())
                logger.info(
                    "Python call recording ready call_sid=%s path=%s bytes=%s",
                    self.call_sid,
                    self._recording_db_path,
                    nbytes,
                )
                self._log_event(
                    "recording_ready",
                    {
                        "call_sid": self.call_sid,
                        "path": self._recording_db_path,
                        "backend": "python",
                    },
                    source="adapter",
                    direction="internal",
                )
                await self._persist_call_recording_path()
            else:
                logger.warning(
                    "Python recording empty/missing call_sid=%s path=%s",
                    self.call_sid,
                    target,
                )
                self._log_event(
                    "recording_output_missing",
                    {
                        "call_sid": self.call_sid,
                        "target_path": str(target),
                        "backend": "python",
                    },
                    source="adapter",
                    direction="internal",
                )
        except Exception as exc:
            logger.warning(
                "Python recording finalize failed call_sid=%s: %s",
                self.call_sid,
                exc,
                exc_info=True,
            )


    def _setup_call_logger(self):
        """Setup per-call logger"""
        self.call_logger = logging.getLogger(f"adapter_{self.room_name}")
        self.call_logger.setLevel(logging.INFO)
        # Close existing handlers before replacing them to avoid FD leaks under bulk load.
        for old_handler in list(self.call_logger.handlers):
            try:
                old_handler.close()
            except Exception:
                pass
            try:
                self.call_logger.removeHandler(old_handler)
            except Exception:
                pass
        
        # File handler
        if self.log_format == "json":
            handler = logging.FileHandler(self.log_file, mode='a', encoding='utf-8')
            handler.setFormatter(logging.Formatter('%(message)s'))  # Raw JSON
        else:
            handler = logging.FileHandler(self.log_file, mode='a', encoding='utf-8')
            handler.setFormatter(logging.Formatter(
                '%(asctime)s [%(levelname)s] %(message)s',
                datefmt='%Y-%m-%d %H:%M:%S'
            ))
        
        self.call_logger.addHandler(handler)
        
        # Log initialization
        masked_headers = {
            key: "***" if key.lower() == "authorization" else value
            for key, value in (self.ai_websocket_headers or {}).items()
        }
        self._log_event("adapter_init", {
            "room_name": self.room_name,
            "ai_websocket_url": self.ai_websocket_url,
            "ai_websocket_headers": masked_headers,
            "sample_rate": self.sample_rate,
            "num_channels": self.num_channels,
            "recording_enabled": getattr(self, "_recording_enabled", None),
            "recordings_dir": str(getattr(self, "_recordings_dir", "")) if getattr(self, "_recordings_dir", None) else None,
            "log_file": str(self.log_file),
        }, source="adapter", direction="internal")
        
        logger.info(f"Call log file: {self.log_file}")
        print(f"Call log file: {self.log_file}")

    def _close_call_logger(self) -> None:
        """Close and detach per-call logger handlers to prevent descriptor leaks."""
        if hasattr(self, "call_logger") and self.call_logger:
            for handler in list(self.call_logger.handlers):
                try:
                    handler.flush()
                except Exception:
                    pass
                try:
                    handler.close()
                except Exception:
                    pass
                try:
                    self.call_logger.removeHandler(handler)
                except Exception:
                    pass
        try:
            stop_vendor_call_log(getattr(self, "_vendor_call_log", None))
        except Exception:
            pass
        self._vendor_call_log = None
    
    def _cleanup_egress_cache(self) -> None:
        """Remove the egress lock once a recording file has been written."""
        if not self.room_name:
            return
        try:
            get_redis_service().cleanup_egress(self.room_name)
        except Exception as exc:
            logger.debug("Failed to cleanup egress cache for %s: %s", self.room_name, exc)

    def _remember_active_egress(self, egress_id: str) -> None:
        call_key = (self.call_sid or self.room_name or "").strip()
        if not call_key or not egress_id:
            return
        with _ACTIVE_CALL_EGRESS_LOCK:
            _ACTIVE_CALL_EGRESS[call_key] = egress_id

    def _pop_active_egress(self) -> Optional[str]:
        call_key = (self.call_sid or self.room_name or "").strip()
        if not call_key:
            return self._egress_id
        with _ACTIVE_CALL_EGRESS_LOCK:
            egress_id = _ACTIVE_CALL_EGRESS.pop(call_key, None)
        return egress_id or self._egress_id

    def _detect_sdk_room_composite_flag(self, req: egress_proto.RoomCompositeEgressRequest) -> bool:
        try:
            fields = getattr(req.DESCRIPTOR, "fields_by_name", {})
            if "enable_room_composite_sdk_source" in fields:
                setattr(req, "enable_room_composite_sdk_source", True)
                return True
        except Exception:
            logger.debug("Unable to apply SDK room composite flag dynamically", exc_info=True)
        return False

    def _egress_staging_dir(self) -> Path:
        """
        Flat directory under the docker-mounted recordings root.

        Track DirectFileOutput sometimes completes with code=0 but never writes
        into deep tenant paths. Staging under recordings/_egress/{call_sid}/ is
        short, always on the mounted volume, and easy to recover via ListEgress.
        """
        root = Path(get_egress_recording_output_dir() or "/var/www/html/livekit/recordings")
        call_key = (self.call_sid or self.room_name or "unknown").strip() or "unknown"
        return root / "_egress" / call_key

    def _init_track_recording_paths(self) -> None:
        staging = self._egress_staging_dir()
        try:
            staging.mkdir(parents=True, exist_ok=True)
            staging.chmod(0o777)
        except Exception:
            logger.debug("Could not prepare egress staging dir %s", staging, exc_info=True)
        call_key = (self.call_sid or self.room_name or "call").strip() or "call"
        self._track_recording_source_paths = {
            "sip": staging / f"{call_key}_sip.ogg",
            "bot": staging / f"{call_key}_bot.ogg",
        }

    async def _recover_egress_file_locations(self, egress_ids: List[str]) -> Dict[str, str]:
        """Ask LiveKit where egress actually wrote files (may differ from requested path)."""
        found: Dict[str, str] = {}
        if not egress_ids:
            return found
        api_url = (get_livekit_http_url() or self._get_livekit_http_url()).rstrip("/")
        try:
            async with api.LiveKitAPI(
                url=api_url,
                api_key=self.livekit_api_key,
                api_secret=self.livekit_api_secret,
            ) as lkapi:
                for egress_id in egress_ids:
                    try:
                        resp = await lkapi.egress.list_egress(
                            egress_proto.ListEgressRequest(egress_id=egress_id)
                        )
                    except Exception as exc:
                        logger.debug("list_egress failed egress_id=%s: %s", egress_id, exc)
                        continue
                    items = list(getattr(resp, "items", None) or [])
                    for info in items:
                        for fr in list(getattr(info, "file_results", None) or []):
                            loc = (
                                str(getattr(fr, "location", "") or "").strip()
                                or str(getattr(fr, "filename", "") or "").strip()
                            )
                            if loc:
                                found[egress_id] = loc
                        single = getattr(info, "file", None)
                        if single is not None:
                            loc = (
                                str(getattr(single, "location", "") or "").strip()
                                or str(getattr(single, "filename", "") or "").strip()
                            )
                            if loc:
                                found[egress_id] = loc
        except Exception as exc:
            logger.warning("recover_egress_file_locations failed: %s", exc)
        return found

    def _copy_recovered_egress_files(self, locations: Dict[str, str]) -> None:
        """Copy egress output into expected staging/tenant paths when needed."""
        if not locations:
            return
        expected = list(self._track_recording_source_paths.values())
        if self._recording_source_path:
            expected.append(self._recording_source_path)

        for egress_id, loc in locations.items():
            src = Path(loc)
            # location may be file:// URI
            if str(loc).startswith("file://"):
                src = Path(str(loc)[7:])
            if not src.exists() or not src.is_file() or src.stat().st_size <= 0:
                logger.warning(
                    "egress reported file missing egress_id=%s location=%s",
                    egress_id,
                    loc,
                )
                continue

            # Prefer matching role suffix; else fill first empty expected path.
            targets: List[Path] = []
            name = src.name.lower()
            for role, path in self._track_recording_source_paths.items():
                if f"_{role}." in name or name.endswith(f"_{role}.ogg"):
                    targets.append(path)
            if not targets:
                for path in expected:
                    if path and (not path.exists() or path.stat().st_size <= 0):
                        targets.append(path)
                        break
            if not targets and self._recording_source_path:
                targets = [self._recording_source_path]

            for dest in targets:
                try:
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    if src.resolve() != dest.resolve():
                        shutil.copy2(src, dest)
                    try:
                        dest.chmod(0o666)
                    except Exception:
                        pass
                    logger.info(
                        "Recovered egress file egress_id=%s src=%s dest=%s size=%s",
                        egress_id,
                        src,
                        dest,
                        dest.stat().st_size,
                    )
                    self._log_event(
                        "recording_file_recovered",
                        {
                            "call_sid": self.call_sid,
                            "egress_id": egress_id,
                            "src": str(src),
                            "dest": str(dest),
                            "size": dest.stat().st_size,
                        },
                        source="adapter",
                        direction="internal",
                    )
                except Exception as exc:
                    logger.warning(
                        "Failed copying egress file egress_id=%s src=%s dest=%s error=%s",
                        egress_id,
                        src,
                        dest,
                        exc,
                    )

    def _ensure_recording_path_permissions(self) -> None:
        paths_to_prepare: List[Path] = []

        if getattr(self, "_recordings_dir", None):
            paths_to_prepare.append(self._recordings_dir)
        if getattr(self, "_recording_source_path", None):
            paths_to_prepare.append(self._recording_source_path.parent)
        if getattr(self, "_recording_target_path", None):
            paths_to_prepare.append(self._recording_target_path.parent)
        for source_path in getattr(self, "_track_recording_source_paths", {}).values():
            if source_path:
                paths_to_prepare.append(source_path.parent)

        prepared: set[Path] = set()
        for base_path in paths_to_prepare:
            try:
                for candidate in reversed(base_path.parents):
                    if candidate in prepared:
                        continue
                    if candidate in (Path("/"), Path(".")):
                        continue
                    try:
                        candidate.chmod(0o777)
                        prepared.add(candidate)
                    except Exception:
                        logger.debug("Could not chmod parent path %s", candidate, exc_info=True)

                base_path.mkdir(parents=True, exist_ok=True)
                if base_path not in prepared:
                    try:
                        base_path.chmod(0o777)
                    except Exception:
                        logger.debug("Could not chmod recording path %s", base_path, exc_info=True)
                    prepared.add(base_path)
            except Exception:
                logger.warning("Could not prepare recording path permissions for %s", base_path, exc_info=True)

    async def _start_track_direct_egress(
        self,
        lkapi: api.LiveKitAPI,
        *,
        role: str,
        track_sid: Optional[str],
    ) -> bool:
        if not track_sid or not self.room_name:
            return False
        if role in self._track_recording_egress_ids:
            return False

        self._ensure_recording_path_permissions()
        self._init_track_recording_paths()
        source_path = self._track_recording_source_paths.get(role)
        if not source_path:
            return False
        source_path.parent.mkdir(parents=True, exist_ok=True)

        req = egress_proto.TrackEgressRequest(
            room_name=self.room_name,
            track_id=track_sid,
            file=egress_proto.DirectFileOutput(
                filepath=str(source_path),
                disable_manifest=True,
            ),
        )
        resp = await lkapi.egress.start_track_egress(req)
        self._track_recording_egress_ids[role] = resp.egress_id
        self._log_event(
            "recording_track_started",
            {
                "call_sid": self.call_sid,
                "room_name": self.room_name,
                "role": role,
                "track_sid": track_sid,
                "egress_id": resp.egress_id,
                "source_path": str(source_path),
            },
            source="adapter",
            direction="internal",
        )
        return True

    async def _start_track_recording_fallback(self, lkapi: api.LiveKitAPI) -> int:
        started = 0
        if await self._start_track_direct_egress(lkapi, role="sip", track_sid=self._sip_audio_track_sid):
            started += 1
        if await self._start_track_direct_egress(lkapi, role="bot", track_sid=self._tts_audio_track_sid):
            started += 1
        return started

    async def _sync_track_recording_fallback(self) -> None:
        if not self._recording_enabled or self._recording_backend != "track_direct_fallback":
            return
        if not self.room_name or not self.room or not self.room.isconnected():
            return

        async with self._recording_start_lock:
            api_url = (get_livekit_http_url() or self._get_livekit_http_url()).rstrip("/")
            async with api.LiveKitAPI(
                url=api_url,
                api_key=self.livekit_api_key,
                api_secret=self.livekit_api_secret,
            ) as lkapi:
                await self._start_track_recording_fallback(lkapi)

    def _resolve_recording_path_for_db(self) -> Optional[str]:
        """Pick the best on-disk recording file path for call_details.call_recording."""
        candidates: list[Path] = []
        if self._recording_db_path:
            candidates.append(Path(self._recording_db_path))
        if self._recording_target_path:
            candidates.append(Path(self._recording_target_path))
        if self._recording_source_path:
            candidates.append(Path(self._recording_source_path))
        for path in (self._track_recording_source_paths or {}).values():
            if path:
                candidates.append(Path(path))

        for path in candidates:
            try:
                if path.exists() and path.is_file() and path.stat().st_size > 0:
                    return str(path.resolve())
            except Exception:
                continue
        return None

    async def _wait_for_recording_sources(self, timeout_sec: float = 8.0) -> None:
        """Wait briefly for egress to flush .ogg files before finalize."""
        if not self._recording_enabled:
            return
        deadline = time.monotonic() + max(0.0, float(timeout_sec))
        while time.monotonic() < deadline:
            if self._recording_backend == "track_direct_fallback":
                sources = [
                    p
                    for p in (self._track_recording_source_paths or {}).values()
                    if p and p.exists() and p.stat().st_size > 0
                ]
                if sources:
                    return
            else:
                src = self._recording_source_path
                if src and src.exists() and src.stat().st_size > 0:
                    return
                tgt = self._recording_target_path
                if tgt and tgt.exists() and tgt.stat().st_size > 0:
                    return
            await asyncio.sleep(0.4)

    async def _persist_call_recording_path(self) -> None:
        """
        Write recording path to DB after the file exists.
        Covers both early archive (move with path) and late finalize
        (update when call_details already exists).
        """
        path = self._resolve_recording_path_for_db()
        if not path or not self.call_sid:
            return
        self._recording_db_path = path
        try:
            from repositories.db_helper import update_call_details_recording_async

            updated = await update_call_details_recording_async(str(self.call_sid), path)
            if updated:
                logger.info(
                    "Persisted call_recording call_sid=%s path=%s",
                    self.call_sid,
                    path,
                )
                self._log_event(
                    "recording_path_persisted",
                    {"call_sid": self.call_sid, "path": path},
                    source="adapter",
                    direction="internal",
                )
            else:
                logger.debug(
                    "call_recording not yet on call_details (may still be live) call_sid=%s path=%s",
                    self.call_sid,
                    path,
                )
        except Exception as exc:
            logger.warning(
                "Failed to persist call_recording call_sid=%s path=%s error=%s",
                self.call_sid,
                path,
                exc,
            )

    async def _finalize_recording_output(self) -> None:
        if not self._recording_enabled:
            return
        await asyncio.to_thread(self._finalize_recording_output_sync)
        await self._persist_call_recording_path()

    def _finalize_recording_output_sync(self) -> None:
        if self._recording_backend == "python":
            # Python mixer is flushed asynchronously in _finalize_python_recording.
            return
        if self._recording_backend == "track_direct_fallback":
            self._finalize_track_recording_output_sync()
            return

        source_path = self._recording_source_path
        target_path = self._recording_target_path
        if not target_path:
            return
        # Already converted (or only WAV present): keep file; DB path persisted after this method.
        if target_path.exists() and (not source_path or not source_path.exists()):
            try:
                if target_path.stat().st_size > 0:
                    self._recording_db_path = str(target_path.resolve())
            except Exception:
                pass
            return
        if not source_path or not source_path.exists():
            logger.warning(
                "Egress recording output missing for call_sid=%s source=%s",
                self.call_sid,
                source_path,
            )
            self._log_event(
                "recording_output_missing",
                {
                    "call_sid": self.call_sid,
                    "source_path": str(source_path) if source_path else None,
                    "target_path": str(target_path),
                },
                source="adapter",
                direction="internal",
            )
            return

        ffmpeg_bin = shutil.which("ffmpeg")
        if not ffmpeg_bin:
            logger.error(
                "ffmpeg is required to convert %s to %s for call_sid=%s",
                source_path,
                target_path,
                self.call_sid,
            )
            self._log_event(
                "recording_ffmpeg_missing",
                {
                    "call_sid": self.call_sid,
                    "source_path": str(source_path),
                    "target_path": str(target_path),
                },
                source="adapter",
                direction="internal",
            )
            return

        target_path.parent.mkdir(parents=True, exist_ok=True)
        if target_path.exists():
            try:
                target_path.unlink()
            except Exception:
                logger.debug("Could not remove previous recording target %s", target_path, exc_info=True)

        cmd = [
            ffmpeg_bin,
            "-y",
            "-i",
            str(source_path),
            "-vn",
            "-acodec",
            "pcm_s16le",
            str(target_path),
        ]
        proc = subprocess.run(cmd, check=False, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        if proc.returncode != 0:
            logger.error(
                "Failed to convert egress recording to WAV call_sid=%s source=%s target=%s error=%s",
                self.call_sid,
                source_path,
                target_path,
                proc.stderr.decode(errors="ignore").strip(),
            )
            self._log_event(
                "recording_wav_conversion_failed",
                {
                    "call_sid": self.call_sid,
                    "source_path": str(source_path),
                    "target_path": str(target_path),
                    "error": proc.stderr.decode(errors="ignore").strip(),
                },
                source="adapter",
                direction="internal",
            )
            return

        try:
            source_path.unlink()
        except Exception:
            logger.debug("Could not remove intermediate egress file %s", source_path, exc_info=True)

        try:
            self._recording_db_path = str(target_path.resolve())
        except Exception:
            self._recording_db_path = str(target_path)

        logger.info(
            "Call recording ready call_sid=%s path=%s",
            self.call_sid,
            target_path,
        )
        self._log_event(
            "recording_ready",
            {
                "call_sid": self.call_sid,
                "path": str(target_path),
            },
            source="adapter",
            direction="internal",
        )

    def _finalize_track_recording_output_sync(self) -> None:
        target_path = self._recording_target_path
        if not target_path:
            return

        existing_sources = [
            path
            for role, path in (
                ("sip", self._track_recording_source_paths.get("sip")),
                ("bot", self._track_recording_source_paths.get("bot")),
            )
            if path and path.exists()
        ]
        if not existing_sources:
            self._log_event(
                "recording_output_missing",
                {
                    "call_sid": self.call_sid,
                    "source_paths": [str(p) for p in self._track_recording_source_paths.values()],
                    "target_path": str(target_path),
                },
                source="adapter",
                direction="internal",
            )
            return

        ffmpeg_bin = shutil.which("ffmpeg")
        if not ffmpeg_bin:
            self._log_event(
                "recording_ffmpeg_missing",
                {
                    "call_sid": self.call_sid,
                    "source_paths": [str(p) for p in existing_sources],
                    "target_path": str(target_path),
                },
                source="adapter",
                direction="internal",
            )
            return

        target_path.parent.mkdir(parents=True, exist_ok=True)
        if target_path.exists():
            try:
                target_path.unlink()
            except Exception:
                logger.debug("Could not remove previous recording target %s", target_path, exc_info=True)

        if len(existing_sources) == 1:
            cmd = [
                ffmpeg_bin,
                "-y",
                "-i",
                str(existing_sources[0]),
                "-vn",
                "-acodec",
                "pcm_s16le",
                str(target_path),
            ]
        else:
            cmd = [
                ffmpeg_bin,
                "-y",
                "-i",
                str(existing_sources[0]),
                "-i",
                str(existing_sources[1]),
                "-filter_complex",
                "[0:a][1:a]amix=inputs=2:duration=longest:dropout_transition=0,volume=2[a]",
                "-map",
                "[a]",
                "-acodec",
                "pcm_s16le",
                str(target_path),
            ]

        proc = subprocess.run(cmd, check=False, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        if proc.returncode != 0:
            self._log_event(
                "recording_wav_conversion_failed",
                {
                    "call_sid": self.call_sid,
                    "source_paths": [str(p) for p in existing_sources],
                    "target_path": str(target_path),
                    "error": proc.stderr.decode(errors="ignore").strip(),
                },
                source="adapter",
                direction="internal",
            )
            return

        for source_path in existing_sources:
            try:
                source_path.unlink()
            except Exception:
                logger.debug("Could not remove intermediate egress file %s", source_path, exc_info=True)

        try:
            self._recording_db_path = str(target_path.resolve())
        except Exception:
            self._recording_db_path = str(target_path)

        self._log_event(
            "recording_ready",
            {
                "call_sid": self.call_sid,
                "path": str(target_path),
                "backend": self._recording_backend,
            },
            source="adapter",
            direction="internal",
        )

    def _log_event(
        self, 
        event_type: str, 
        data: Dict[str, Any], 
        source: str = "adapter",
        direction: str = "internal",
        from_service: Optional[str] = None,
        to_service: Optional[str] = None
    ):
        """
        Log event to call log file.
        
        Args:
            event_type: Type of event (e.g., "livekit_participant_connected", "ai_connected_sent")
            data: Event data
            source: Source of event - "livekit", "ai", or "adapter"
            direction: "received", "sent", or "internal"
            from_service: Service sending the event (e.g., "livekit", "ai", "adapter")
            to_service: Service receiving the event (e.g., "livekit", "ai", "adapter")
        """
        log_entry = {
            "timestamp": datetime.utcnow().isoformat() + "Z",
            "source": source,
            "direction": direction,
            "from": from_service or source,
            "to": to_service or source,
            "event_type": event_type,
            "data": data,
        }
        
        if self.log_format == "json":
            # Write as JSON line
            self.call_logger.info(json.dumps(log_entry))
        else:
            # Write as formatted text
            direction_str = f"[{direction.upper()}]" if direction != "internal" else ""
            from_to_str = f"{from_service} → {to_service}" if from_service and to_service else ""
            self.call_logger.info(
                f"[{source.upper()}] {direction_str} {from_to_str} {event_type}: {json.dumps(data, indent=2)}"
            )
    
    def _get_indian_time(self) -> str:
        """Return the current time in Asia/Kolkata timezone as a formatted string."""
        tz = pytz.timezone("Asia/Kolkata")
        now = datetime.now(tz)
        return now.strftime("%Y-%m-%d %H:%M:%S %Z")
    
    def _calculate_metrics(self, content: str) -> Dict[str, Any]:
        """Calculate metrics for transcription entry (matching voicebot format)."""
        char_count = len(content)
        token_count = len(content.split())
        cost_by_character = 0.0001 * char_count
        cost_by_token = 0.001 * token_count
        # In transcript files, "model" should reflect the LLM model used for this conversation.
        # (Even though the adapter bridges to an external bot, we store the configured/expected LLM model.)
        model = self.llm_model
        
        return {
            "charCount": char_count,
            "tokenCount": token_count,
            "costByCharacter": cost_by_character,
            "costByToken": cost_by_token,
            "model": model,
        }
    
    def _init_transcript_file(self):
        """Initialize transcript JSON file (production-optimized: async, non-blocking)."""
        try:
            call_sid = self.call_sid or "unknown"
            transcript_data = {
                "conversation_id": call_sid,
                "start_time": self.transcript_start_time,
                "transcriptions": [],
                "end_time": None,
                "models": self._build_transcript_models_metadata(),
                "summary": None,
            }
            
            # Write initial file asynchronously (non-blocking)
            asyncio.create_task(self._write_transcript_file_async(transcript_data))
        except Exception as e:
            logger.error(f"Error initializing transcript file: {e}", exc_info=True)

    def _build_transcript_models_metadata(self) -> Dict[str, Any]:
        """Return model metadata to be persisted in the transcript JSON."""
        return {
            "llm": {
                "provider": self.llm_provider,
                "model": self.llm_model,
            },
            "stt": {
                "provider": self.stt_provider,
                "model": self.stt_model,
                "language": self.stt_language,
                "audio_input_sample_rate_hz": self.sample_rate,
                "audio_input_channels": self.num_channels,
            },
            "tts": {
                "provider": self.tts_provider,
                "voice": self.tts_voice,
            },
        }

    def _calculate_transcript_summary(self, transcript_data: Dict[str, Any]) -> Dict[str, Any]:
        """
        Calculate totals and estimated cost for a transcript.

        Important:
        - tokenCount in transcript entries is approximate (word-based).
        - input_tokens: sum of user tokenCount
        - output_tokens: sum of assistant tokenCount
        """
        input_tokens = 0
        output_tokens = 0

        for item in transcript_data.get("transcriptions", []) or []:
            role = (item.get("role") or "").lower().strip()
            details = item.get("details") or {}
            token_count = details.get("tokenCount") or 0
            try:
                token_count = int(token_count)
            except Exception:
                token_count = 0

            if role == "user":
                input_tokens += token_count
            elif role == "assistant":
                output_tokens += token_count

        pricing = MODEL_TOKEN_PRICING_PER_MILLION.get(self.llm_model)
        input_cost_usd = 0.0
        output_cost_usd = 0.0
        total_cost_usd = 0.0
        if pricing:
            input_cost_usd = (input_tokens / 1_000_000) * pricing["input"]
            output_cost_usd = (output_tokens / 1_000_000) * pricing["output"]
            total_cost_usd = input_cost_usd + output_cost_usd

        return {
            "input_tokens": input_tokens,
            "output_tokens": output_tokens,
            "total_tokens": input_tokens + output_tokens,
            "llm_model": self.llm_model,
            "pricing_usd_per_million_tokens": pricing,
            "input_cost_usd": round(input_cost_usd, 10),
            "output_cost_usd": round(output_cost_usd, 10),
            "total_cost_usd": round(total_cost_usd, 10),
            "token_count_note": "tokenCount is approximate (word-based) in current transcript logging.",
        }
    
    async def _write_transcript_file_async(self, data: Dict[str, Any]):
        """Write transcript file asynchronously to avoid blocking."""
        try:
            # Use asyncio.to_thread for file I/O to avoid blocking
            await asyncio.to_thread(self._write_transcript_file_sync, data)
        except Exception as e:
            logger.error(f"Error writing transcript file async: {e}", exc_info=True)
    
    def _write_transcript_file_sync(self, data: Dict[str, Any]):
        """Synchronous file write (called from async context via to_thread)."""
        try:
            with open(self.transcript_file, 'w', encoding='utf-8') as f:
                json.dump(data, f, indent=2)
        except Exception as e:
            logger.error(f"Error writing transcript file sync: {e}", exc_info=True)
    
    async def _append_transcript(self, role: str, text: str):
        """
        Append transcript entry to file (production-optimized: async append pattern).
        
        Args:
            role: "user" or "bot" (will be mapped to "user" or "assistant")
            text: Transcript text
        """
        if not text or not text.strip():
            logger.warning(f"Empty transcript text received for role: {role}")
            return
        
        # Map role: "bot" -> "assistant" to match voicebot format
        mapped_role = "assistant" if role == "bot" else role
        
        timestamp = self._get_indian_time()
        metrics = self._calculate_metrics(text.strip())
        
        entry = {
            "role": mapped_role,
            "transcription": text.strip(),
            "timestamp": timestamp,
            "details": metrics
        }
        
        self.transcript_entries.append(entry)
        
        # Append to file asynchronously (non-blocking, production-optimized)
        try:
            logger.info(f"Appending transcript [{mapped_role}] to {self.transcript_file}: {text.strip()[:50]}...")
            await self._append_transcript_async(entry)
            logger.debug(f"Successfully appended transcript [{mapped_role}]: {text.strip()}")
        except Exception as e:
            logger.error(f"Error appending transcript: {e}", exc_info=True)
        
        # Also log to call log for debugging
        logger.debug(f"Transcript [{mapped_role}]: {text.strip()}")
    
    async def _append_transcript_async(self, entry: Dict[str, Any]):
        """Append transcript entry asynchronously (production-optimized)."""
        try:
            await asyncio.to_thread(self._append_transcript_sync, entry)
        except Exception as e:
            logger.error(f"Error appending transcript async: {e}", exc_info=True)
    
    def _append_transcript_sync(self, entry: Dict[str, Any]):
        """Synchronous append operation (called from async context)."""
        try:
            logger.info(f"Appending transcript entry to file: {self.transcript_file}")
            logger.info(f"Transcript file exists: {self.transcript_file.exists()}")
            logger.info(f"Transcript entry: {entry}")
            
            # Read existing data
            if self.transcript_file.exists():
                try:
                    with open(self.transcript_file, 'r', encoding='utf-8') as f:
                        transcript_data = json.load(f)
                    logger.debug(f"Read existing transcript file with {len(transcript_data.get('transcriptions', []))} entries")
                except (json.JSONDecodeError, FileNotFoundError) as e:
                    logger.warning(f"Error reading transcript file, creating new structure: {e}")
                    # If file is corrupted or doesn't exist, create new structure
                    call_sid = self.call_sid or "unknown"
                    transcript_data = {
                        "conversation_id": call_sid,
                        "start_time": self.transcript_start_time,
                        "transcriptions": [],
                        "end_time": None,
                        "models": self._build_transcript_models_metadata(),
                        "summary": None,
                    }
            else:
                logger.warning(f"Transcript file does not exist, creating new structure: {self.transcript_file}")
                # File doesn't exist, create new structure
                call_sid = self.call_sid or "unknown"
                transcript_data = {
                    "conversation_id": call_sid,
                    "start_time": self.transcript_start_time,
                    "transcriptions": [],
                    "end_time": None,
                    "models": self._build_transcript_models_metadata(),
                    "summary": None,
                }
            
            # Append new entry
            transcript_data["transcriptions"].append(entry)
            transcript_data["end_time"] = self._get_indian_time()
            # Keep these fields present even before final cleanup,
            # so the transcript always contains model/cost info.
            transcript_data.setdefault("models", self._build_transcript_models_metadata())
            transcript_data["models"] = self._build_transcript_models_metadata()
            transcript_data["summary"] = self._calculate_transcript_summary(transcript_data)
            
            # Write back to file
            with open(self.transcript_file, 'w', encoding='utf-8') as f:
                json.dump(transcript_data, f, indent=2)
            
            logger.info(f"Successfully wrote transcript file with {len(transcript_data['transcriptions'])} entries to {self.transcript_file}")
                
        except Exception as e:
            logger.error(f"Error appending transcript sync: {e}", exc_info=True)
    
    async def _log_transcript(self, role: str, text: str):
        """
        Log transcript entry (user or bot) - wrapper for production-optimized append.
        
        Args:
            role: "user" or "bot"
            text: Transcript text
        """
        await self._append_transcript(role, text)
    
    async def _finalize_transcript(self):
        """Finalize transcript file with end_time (production-optimized: async)."""
        try:
            if not self.transcript_file.exists():
                return
            
            # Update end_time asynchronously
            await self._update_transcript_end_time_async()
        except Exception as e:
            logger.error(f"Error finalizing transcript: {e}", exc_info=True)
    
    async def _update_transcript_end_time_async(self):
        """Update end_time in transcript file asynchronously."""
        try:
            await asyncio.to_thread(self._update_transcript_end_time_sync)
        except Exception as e:
            logger.error(f"Error updating transcript end_time async: {e}", exc_info=True)
    
    def _update_transcript_end_time_sync(self):
        """Synchronous update of end_time."""
        try:
            if not self.transcript_file.exists():
                return
            
            with open(self.transcript_file, 'r', encoding='utf-8') as f:
                transcript_data = json.load(f)
            
            transcript_data["end_time"] = self._get_indian_time()
            transcript_data["models"] = self._build_transcript_models_metadata()
            transcript_data["summary"] = self._calculate_transcript_summary(transcript_data)
            
            with open(self.transcript_file, 'w', encoding='utf-8') as f:
                json.dump(transcript_data, f, indent=2)
                
            logger.debug(f"Transcript finalized: {self.transcript_file}")
        except Exception as e:
            logger.error(f"Error updating transcript end_time sync: {e}", exc_info=True)
    
    def _next_sequence_number(self) -> int:
        """Get next sequence number"""
        self._sequence_number += 1
        return self._sequence_number
    
    def _generate_stream_sid(self) -> str:
        """Generate unique stream SID"""
        return f"ST_{uuid.uuid4().hex[:12]}"
    
    def _parse_custom_parameters(self, url: str) -> Dict[str, str]:
        """Parse custom parameters from WebSocket URL query string"""
        try:
            parsed = urlparse(url)
            params = parse_qs(parsed.query)
            
            # Convert from {'key': ['value']} to {'key': 'value'}
            custom_params = {}
            for key, value_list in params.items():
                custom_params[key] = value_list[0] if value_list else ""
            
            return custom_params
        except Exception as e:
            logger.warning(f"Failed to parse custom parameters: {e}")
            return {}

    def _normalize_audio_encoding(self, value: str) -> str:
        v = (value or "").strip().lower()
        if v in {"mulaw", "pcmu", "g711u", "g711-ulaw"}:
            return "mulaw"
        if v in {"alaw", "pcma", "g711a", "g711-alaw"}:
            return "alaw"
        if v in {"linear16", "pcm", "pcm_s16le", "s16le", "slin16", "pcm16", "audio/x-l16"}:
            return "linear16"
        return "mulaw"

    def _apply_host_default_bot_profile(self) -> None:
        """
        Vendor host heuristics when the resolve API only returns a bare wss URL
        (no encoding/protocol fields). URL query params still override later.
        """
        try:
            host = (urlparse(self.ai_websocket_url or "").hostname or "").lower()
        except Exception:
            host = ""
        if not host:
            return

        # Kapture orchestrator expects Exotel-style snake_case + PCM16.
        if "kapturecrm.com" in host or host.endswith(".kapturecrm.com"):
            self.protocol_mode = "exotel"
            self.caller_to_bot_encoding = "linear16"
            self.bot_to_caller_encoding = "linear16"
            self.audio_encoding = "linear16"
            self.bot_audio_encoding = "linear16"
            self.sample_rate = 16000
            self.bot_audio_sample_rate = 16000
            logger.info(
                "Applied Kapture host bot profile for %s: protocol=exotel encoding=linear16@16000",
                host,
            )
            return

        # Vocallabs Graze streams linear16 at 48 kHz (20 ms = 1920 bytes). Playing
        # that as 8 kHz stretches audio ~6x and sounds garbled/distorted.
        if "vocallabs.ai" in host:
            self.protocol_mode = "convox"
            self.caller_to_bot_encoding = "linear16"
            self.bot_to_caller_encoding = "linear16"
            self.audio_encoding = "linear16"
            self.bot_audio_encoding = "linear16"
            self.sample_rate = 48000
            self.bot_audio_sample_rate = 48000
            logger.info(
                "Applied Vocallabs host bot profile for %s: protocol=convox encoding=linear16@48000",
                host,
            )

    def _sync_playback_rate_from_bot_profile(self) -> None:
        """Keep LiveKit TTS track at the bot PCM rate (avoid 48k→8k→48k→G.711)."""
        if getattr(self, "_playback_rate_locked", False):
            return
        if self.bot_audio_encoding in {"mulaw", "alaw"}:
            desired = 8000
        else:
            desired = int(self.bot_audio_sample_rate or self.sample_rate or 8000)
        if desired not in (8000, 16000, 24000, 44100, 48000):
            desired = 8000
        self._output_sample_rate = desired

    def _apply_bot_profile_from_params(self) -> None:
        """
        Allow per-bot protocol/encoding negotiation via WebSocket URL query params.
        Keeps sigma/exotel as the default behavior.

        Supported params (any):
        - protocol_mode: exotel|convox|call
        - encoding / caller_to_bot_encoding: mulaw|alaw|linear16
        - bot_audio_encoding / bot_to_caller_encoding: mulaw|alaw|linear16
        - sample_rate / sampleRate / caller_to_bot_sample_rate: 8000|16000|24000|48000
        - bot_sample_rate / bot_to_caller_sample_rate: 8000|16000|24000|48000
        """
        # Host defaults first (e.g. kapturecrm.com / vocallabs); explicit URL params win below.
        self._apply_host_default_bot_profile()

        params = self._custom_parameters or {}
        compat = (params.get("exotel_compat") or params.get("also_send_exotel_keys") or "").strip().lower()
        if compat in {"1", "true", "yes", "y"}:
            self._also_send_exotel_keys = True

        pm = (params.get("protocol_mode") or params.get("protocol") or "").strip().lower()
        if pm in {"convox", "call", "twilio"}:
            self.protocol_mode = "convox"
        elif pm in {"exotel", "sigma"}:
            self.protocol_mode = "exotel"

        self.caller_to_bot_encoding = self._normalize_audio_encoding(
            params.get("caller_to_bot_encoding") or params.get("encoding") or self.caller_to_bot_encoding
        )
        # If only `encoding=` is provided, use it for both directions.
        # Explicit bot_* overrides still win when set.
        self.bot_to_caller_encoding = self._normalize_audio_encoding(
            params.get("bot_to_caller_encoding")
            or params.get("bot_audio_encoding")
            or params.get("encoding")
            or self.bot_to_caller_encoding
        )
        # Keep aliases in sync (ConvoxBridge naming).
        self.audio_encoding = self.caller_to_bot_encoding
        self.bot_audio_encoding = self.bot_to_caller_encoding

        def _parse_rate(s: str) -> Optional[int]:
            try:
                v = int(str(s).strip())
                if v in (8000, 16000, 24000, 44100, 48000):
                    return v
            except Exception:
                return None
            return None

        sr = _parse_rate(
            params.get("caller_to_bot_sample_rate")
            or params.get("sample_rate")
            or params.get("sampleRate")
            or ""
        )
        if sr:
            self.sample_rate = sr
        bsr = _parse_rate(
            params.get("bot_to_caller_sample_rate")
            or params.get("bot_sample_rate")
            or params.get("botSampleRate")
            or params.get("sample_rate")
            or params.get("sampleRate")
            or ""
        )
        if bsr:
            self.bot_audio_sample_rate = bsr
        else:
            if self.protocol_mode == "convox" and self.bot_audio_encoding in {"mulaw", "alaw"}:
                self.bot_audio_sample_rate = 8000
            else:
                self.bot_audio_sample_rate = int(self.sample_rate or self.bot_audio_sample_rate or 8000)
        self._sync_playback_rate_from_bot_profile()
    
    async def _extract_sip_call_info(self, participant: rtc.RemoteParticipant) -> Dict[str, str]:
        """Extract SIP call information from LiveKit participant"""
        call_info = {
            "call_sid": "",
            "from": "",
            "to": "",
            "account_sid": "",
        }
        
        # Try participant attributes first
        if participant.attributes:
            call_info["call_sid"] = participant.attributes.get("sip.callId", "")
            call_info["from"] = participant.attributes.get("sip.fromNumber", "")
            call_info["to"] = participant.attributes.get("sip.toNumber", "")
            call_info["account_sid"] = participant.attributes.get("sip.trunkId", "")
        
        # Try parsing from participant identity (fallback)
        if not call_info["to"] and participant.identity:
            # Example: "sip-outbound-1234567890" or "sip-1234567890"
            if "sip" in participant.identity.lower():
                parts = participant.identity.split("-")
                if len(parts) >= 2:
                    # Last part might be the destination number
                    potential_number = parts[-1]
                    if potential_number.isdigit():
                        call_info["to"] = potential_number
        
        # Outbound dials often omit sip.fromNumber on the participant; use the
        # From/To/call_sid the API used when creating this adapter.
        if not call_info["from"] and self.from_number:
            call_info["from"] = str(self.from_number)
        if not call_info["to"] and self.to_number:
            call_info["to"] = str(self.to_number)
        if not call_info["call_sid"] and self.call_sid:
            call_info["call_sid"] = str(self.call_sid)

        # Use room name as fallback for call_sid if needed
        if not call_info["call_sid"]:
            call_info["call_sid"] = self.room_name
        
        # Update adapter's from/to numbers if not already set
        if not self.from_number and call_info["from"]:
            self.from_number = call_info["from"]
        if not self.to_number and call_info["to"]:
            self.to_number = call_info["to"]
        
        logger.info(f"Extracted SIP call info: {call_info}")
        return call_info
    
    def _map_sip_response_to_hangup_disposition(self, sip_response_code: Optional[str], sip_response_message: Optional[str] = None) -> Dict[str, Any]:
        """Map SIP response code to hangup disposition with Q.850 cause codes"""
        if not sip_response_code:
            return {}
        
        code = str(sip_response_code)
        message = sip_response_message or ""
        
        mapping = {
            "200": ("16", "Normal clearing", "NORMAL_CLEARING", "Normal call termination"),
            "400": ("95", "Invalid message, unspecified", "INVALID_REQUEST", "SIP request malformed"),
            "401": ("21", "Call rejected", "AUTHENTICATION_FAILED", "Authentication required or failed"),
            "403": ("21", "Call rejected", "CALL_REJECTED", "Call forbidden by SIP server"),
            "404": ("1", "Unallocated (unassigned) number", "NUMBER_NOT_FOUND", "Destination number does not exist"),
            "408": ("18", "No user responding", "NO_USER_RESPONSE", "No answer from user (timeout)"),
            "486": ("17", "User busy", "USER_BUSY", "User is busy"),
            "487": ("21", "Call rejected", "CALL_REJECTED", "Request was terminated"),
            "500": ("41", "Temporary failure", "SERVER_ERROR", "SIP server internal error"),
            "503": ("42", "Switching equipment congestion", "SERVICE_UNAVAILABLE", "SIP service unavailable"),
            "600": ("17", "User busy", "USER_BUSY", "User busy everywhere"),
            "603": ("21", "Call rejected", "CALL_REJECTED", "Call declined by user"),
            "604": ("1", "Unallocated (unassigned) number", "NUMBER_NOT_FOUND", "Number does not exist anywhere"),
        }
        
        if code in mapping:
            q850_code, q850_desc, hangup_cause, hangup_reason = mapping[code]
            return {
                "sip_response_code": code,
                "sip_response_message": message or (code + " " + ("OK" if code == "200" else "Error")),
                "q850_cause_code": q850_code,
                "q850_cause_description": q850_desc,
                "hangup_cause": hangup_cause,
                "hangup_reason": hangup_reason
            }
        
        if code.startswith("1"):
            return {
                "sip_response_code": code,
                "sip_response_message": message or "Provisional",
                "q850_cause_code": None,
                "q850_cause_description": None,
                "hangup_cause": None,
                "hangup_reason": None
            }
        elif code.startswith("2"):
            return {
                "sip_response_code": code,
                "sip_response_message": message or "Success",
                "q850_cause_code": "16",
                "q850_cause_description": "Normal clearing",
                "hangup_cause": "NORMAL_CLEARING",
                "hangup_reason": "Normal call termination"
            }
        elif code.startswith("4"):
            return {
                "sip_response_code": code,
                "sip_response_message": message or "Client Error",
                "q850_cause_code": "21",
                "q850_cause_description": "Call rejected",
                "hangup_cause": "CALL_REJECTED",
                "hangup_reason": "Client error"
            }
        elif code.startswith("5"):
            return {
                "sip_response_code": code,
                "sip_response_message": message or "Server Error",
                "q850_cause_code": "41",
                "q850_cause_description": "Temporary failure",
                "hangup_cause": "SERVER_ERROR",
                "hangup_reason": "Server error"
            }
        elif code.startswith("6"):
            return {
                "sip_response_code": code,
                "sip_response_message": message or "Global Failure",
                "q850_cause_code": "21",
                "q850_cause_description": "Call rejected",
                "hangup_cause": "CALL_REJECTED",
                "hangup_reason": "Global failure"
            }
        
        return {
            "sip_response_code": code,
            "sip_response_message": message or "Unknown",
            "q850_cause_code": None,
            "q850_cause_description": None,
            "hangup_cause": None,
            "hangup_reason": None
        }
    
    def _extract_all_sip_attributes(self, participant: rtc.RemoteParticipant) -> Dict[str, Any]:
        """Extract all SIP-related attributes from participant"""
        sip_attrs = {}
        all_attrs = {}
        
        if participant.attributes:
            for key, value in participant.attributes.items():
                all_attrs[key] = value
                if key.startswith("sip."):
                    sip_attrs[key] = value
        
        return {
            "all_sip_attributes": sip_attrs,
            "all_participant_attributes": all_attrs
        }
    
    def _extract_sip_disposition_from_attributes(
        self,
        all_sip_attrs: Dict[str, Any],
        sip_response_code: Optional[str],
        sip_response_message: Optional[str],
        previous_status: Optional[str],
        sip_status: Optional[str]
    ) -> Dict[str, Any]:
        """Extract SIP disposition from participant attributes, fallback to static mapping
        
        Priority:
        1. Read from sip.hangupCause, sip.responseCode, sip.disposition, sip.errorCode if available
        2. Consider previous_status for hangup events (ringing -> NO_USER_RESPONSE, active -> NORMAL_CLEARING)
        3. Fallback to static mapping based on sip_response_code
        """
        disposition = {}
        
        # Try to read actual SIP dispositions from attributes first
        sip_hangup_cause = all_sip_attrs.get("sip.hangupCause")
        sip_response_code_attr = all_sip_attrs.get("sip.responseCode")
        sip_response_message_attr = all_sip_attrs.get("sip.responseMessage")
        sip_disposition = all_sip_attrs.get("sip.disposition")
        sip_error_code = all_sip_attrs.get("sip.errorCode")
        sip_error_message = all_sip_attrs.get("sip.errorMessage")
        
        # Use SIP response code from attributes if available, otherwise use parameter
        actual_response_code = sip_response_code_attr or sip_response_code
        actual_response_message = sip_response_message_attr or sip_response_message
        
        # If we have actual SIP dispositions from LiveKit, use them
        if sip_hangup_cause or sip_disposition or sip_error_code:
            # Build disposition from actual SIP attributes
            disposition["sip_response_code"] = actual_response_code or ""
            disposition["sip_response_message"] = actual_response_message or ""
            
            # Use hangup cause from attributes if available
            if sip_hangup_cause:
                disposition["hangup_cause"] = str(sip_hangup_cause)
            elif sip_disposition:
                disposition["hangup_cause"] = str(sip_disposition)
            elif sip_error_code:
                disposition["hangup_cause"] = str(sip_error_code)
            
            # Try to map hangup cause to Q.850 code if it's a numeric code
            if sip_hangup_cause and str(sip_hangup_cause).isdigit():
                q850_code = str(sip_hangup_cause)
                # Map common Q.850 codes to descriptions
                q850_descriptions = {
                    "1": "Unallocated (unassigned) number",
                    "16": "Normal clearing",
                    "17": "User busy",
                    "18": "No user responding",
                    "19": "No answer from user",
                    "20": "Subscriber absent",
                    "21": "Call rejected",
                    "27": "Destination out of order",
                    "28": "Invalid number format",
                    "31": "Normal unspecified",
                    "34": "No circuit available",
                    "38": "Network out of order",
                    "41": "Temporary failure",
                    "42": "Switching equipment congestion",
                    "95": "Invalid message, unspecified"
                }
                disposition["q850_cause_code"] = q850_code
                disposition["q850_cause_description"] = q850_descriptions.get(q850_code, "Unknown")
            else:
                disposition["q850_cause_code"] = None
                disposition["q850_cause_description"] = None
            
            if sip_error_message:
                disposition["hangup_reason"] = str(sip_error_message)
            else:
                disposition["hangup_reason"] = disposition.get("hangup_cause", "Unknown")
            
            return disposition
        
        # If no SIP dispositions in attributes, use intelligent mapping based on context
        # For hangup events, consider previous_status
        if sip_status == "hangup" and previous_status:
            if previous_status in ["ringing", "dialing"]:
                # Call hung up while ringing/dialing = no answer
                return {
                    "sip_response_code": actual_response_code or "200",
                    "sip_response_message": actual_response_message or "OK",
                    "q850_cause_code": "18",
                    "q850_cause_description": "No user responding",
                    "hangup_cause": "NO_USER_RESPONSE",
                    "hangup_reason": "No answer from user (call hung up while ringing)"
                }
            elif previous_status == "busy":
                return {
                    "sip_response_code": actual_response_code or "486",
                    "sip_response_message": actual_response_message or "Busy Here",
                    "q850_cause_code": "17",
                    "q850_cause_description": "User busy",
                    "hangup_cause": "USER_BUSY",
                    "hangup_reason": "User is busy"
                }
            elif previous_status == "active":
                # Call was answered and then hung up = normal clearing
                return {
                    "sip_response_code": actual_response_code or "200",
                    "sip_response_message": actual_response_message or "OK",
                    "q850_cause_code": "16",
                    "q850_cause_description": "Normal clearing",
                    "hangup_cause": "NORMAL_CLEARING",
                    "hangup_reason": "Normal call termination"
                }
        
        # Fallback to static mapping based on SIP response code
        if actual_response_code:
            return self._map_sip_response_to_hangup_disposition(actual_response_code, actual_response_message)
        
        # No information available
        return {
            "sip_response_code": actual_response_code or "",
            "sip_response_message": actual_response_message or "",
            "q850_cause_code": None,
            "q850_cause_description": None,
            "hangup_cause": None,
            "hangup_reason": None
        }

    def _classify_failed_call_status(
        self,
        participant: rtc.RemoteParticipant,
        previous_status: Optional[str] = None,
    ) -> str:
        """
        Classify LiveKit 'failed' into terminal business states:
        - busy: customer rejected/busy
        - no-answer: customer did not pick up / timeout
        - failed: setup/network/sip/livekit failures
        """
        attrs = participant.attributes or {}
        response_code = str(attrs.get("sip.responseCode") or "").strip()
        disposition = str(
            attrs.get("sip.disposition")
            or attrs.get("sip.hangupCause")
            or attrs.get("sip.errorCode")
            or ""
        ).lower()
        message = str(attrs.get("sip.responseMessage") or attrs.get("sip.errorMessage") or "").lower()
        combined = f"{disposition} {message}".strip()

        # Customer reject/busy cases.
        if response_code in {"486", "600", "603"}:
            return "busy"
        if any(token in combined for token in ("busy", "decline", "declined", "reject", "rejected")):
            return "busy"

        # No-answer cases (ring timeout / unavailable/no response).
        if response_code in {"408", "480", "487", "504"}:
            return "no-answer"
        if any(token in combined for token in ("no answer", "no_user_response", "timeout", "no response")):
            return "no-answer"
        if previous_status in ("ringing", "dialing") and "unavailable" in combined:
            return "no-answer"

        return "failed"

    def _call_reached_ringing(self) -> bool:
        """True when the callee leg reached SIP ringing (phone actually rang)."""
        if "ringing" in self._sent_statuses:
            return True
        if self._previous_sip_status == "ringing":
            return True
        if self.call_sid:
            try:
                from repositories.db_helper import get_live_call

                live_call = get_live_call(self.call_sid)
                if not live_call:
                    return False
                if live_call.get("ringing_duration") is not None:
                    return True
                stored = str(live_call.get("call_status") or "").lower().replace("_", "-")
                if stored == "ringing":
                    return True
            except Exception:
                pass
        return False

    def _classify_unanswered_terminal_status(self) -> str:
        """Unanswered calls: no-answer if phone rang, not-connected if it never did."""
        return "no-answer" if self._call_reached_ringing() else "not-connected"

    def _determine_terminal_status_for_hangup(
        self,
        participant: rtc.RemoteParticipant,
        previous_status: Optional[str] = None,
    ) -> str:
        """
        Determine the final terminal status to report when LiveKit reports 'hangup'.
        This inspects the sip.* attributes and prior state to distinguish busy/no-answer/
        failed from normal completed hangups.
        """
        if not participant:
            return "completed"

        terminal_status = self._classify_failed_call_status(participant, previous_status)

        # If we already classified a clear busy or no-answer, keep that.
        if terminal_status == "busy":
            return terminal_status
        if terminal_status == "no-answer":
            return self._classify_unanswered_terminal_status()

        attrs = participant.attributes or {}
        hangup_cause = str(attrs.get("sip.hangupCause") or attrs.get("sip.disposition") or "").lower()
        response_code = str(attrs.get("sip.responseCode") or attrs.get("sip.errorCode") or "").strip()

        if previous_status in {"active", "automation"}:
            return "completed"
        if previous_status == "ringing" or self._call_reached_ringing():
            return "no-answer"
        if previous_status == "dialing":
            return "not-connected"
        if response_code.startswith("2"):
            return "completed"
        if "normal" in hangup_cause:
            return "completed"

        if terminal_status == "failed":
            return "not-connected"
        return self._classify_unanswered_terminal_status()

    def _party_hangup_cause(self, reason: Optional[str], source: str = "") -> Optional[str]:
        """Who ended an answered call, using the same labels as incoming calls."""
        key = str(reason or "").strip().lower().replace("-", "_").replace(" ", "_")
        source_key = str(source or "").strip().lower()
        if key in {
            "no_answer", "noanswer", "timeout", "busy", "user_busy", "failed",
            "not_connected", "notconnected", "call_rejected",
        }:
            return None
        if source_key == "bot" or key in {
            "bot_requested_stop", "bot_ended", "bot_disconnected", "bot_stop",
            "conversation_ended", "agent_stopped", "end_call",
        } or key.startswith("bot_"):
            return "bot_requested_stop"
        if source_key == "customer" or key in {
            "customer_requested", "caller_disconnected", "customer_disconnected",
            "participant_disconnected", "callended", "user_hangup", "caller_hungup",
        }:
            return "caller_disconnected"
        return None

    async def _persist_party_hangup(self, cause: str) -> None:
        if not self.call_sid or not cause:
            return
        try:
            from repositories.db_helper import update_call_details_hangup_cause, update_live_call_async

            await update_live_call_async(self.call_sid, hangup_cause=cause)
            await asyncio.to_thread(update_call_details_hangup_cause, self.call_sid, cause)
        except Exception as exc:
            logger.warning("Could not store hangup party for %s: %s", self.call_sid, exc)

    def _resolve_disconnect_terminal_status(
        self,
        participant: Optional[rtc.RemoteParticipant] = None,
    ) -> str:
        """Map participant disconnect to connected / no-answer / not-connected."""
        sip = participant or self.sip_participant
        if sip:
            return self._determine_terminal_status_for_hangup(sip, self._previous_sip_status)

        if self._previous_sip_status in {"active", "automation"}:
            return "completed"
        if "answered" in self._sent_statuses:
            return "completed"

        if self.call_sid:
            try:
                from repositories.db_helper import get_live_call

                live_call = get_live_call(self.call_sid)
                if live_call and live_call.get("call_answer"):
                    return "completed"
            except Exception:
                pass

        return self._classify_unanswered_terminal_status()
    
    def _log_sip_interaction(
        self,
        event_type: str,
        direction: str,
        sip_method: Optional[str] = None,
        sip_response_code: Optional[str] = None,
        sip_response_message: Optional[str] = None,
        sip_status: Optional[str] = None,
        previous_status: Optional[str] = None,
        participant: Optional[rtc.RemoteParticipant] = None,
        hangup_disposition: Optional[Dict[str, Any]] = None,
        call_duration: Optional[int] = None,
        reason: Optional[str] = None,
        hangup_initiated_by: Optional[str] = None,
        request_details: Optional[Dict[str, Any]] = None
    ):
        """Log SIP interaction to scoped logs/sip/{tenant}/outgoing/{did}/.../{call_sid}.json"""
        try:
            from pathlib import Path
            try:
                from utils.config import build_sip_log_dir

                date_dir = Path(
                    build_sip_log_dir(
                        tenant_id=getattr(self, "_log_tenant_id", None) or "unknown",
                        direction="outgoing",
                        did=getattr(self, "_log_did", None) or "unknown",
                        phone=getattr(self, "_log_phone", None) or "unknown",
                    )
                )
            except Exception:
                if self.log_dir.name == "logs" or str(self.log_dir).endswith("logs"):
                    sip_logs_dir = self.log_dir / "sip"
                else:
                    sip_logs_dir = self.log_dir.parent / "sip"
                date_str = datetime.now().strftime("%Y-%m-%d")
                date_dir = sip_logs_dir / date_str
            date_dir.mkdir(parents=True, exist_ok=True)
            
            if not self.call_sid:
                return
            
            log_file = date_dir / f"{self.call_sid}.json"
            
            # Extract SIP attributes if participant provided
            all_sip_attrs = {}
            all_participant_attrs = {}
            sip_call_id = None
            participant_identity = None
            
            if participant:
                attrs = self._extract_all_sip_attributes(participant)
                all_sip_attrs = attrs.get("all_sip_attributes", {})
                all_participant_attrs = attrs.get("all_participant_attributes", {})
                sip_call_id = all_sip_attrs.get("sip.callId")
                participant_identity = participant.identity
                
                # Store sip_call_id for later use in database updates
                if sip_call_id:
                    self._last_sip_call_id = sip_call_id
            
            # Build log entry
            log_entry = {
                "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                "event_type": event_type,
                "direction": direction,
            }
            
            if sip_method:
                log_entry["sip_method"] = sip_method
            if sip_response_code:
                log_entry["sip_response_code"] = sip_response_code
            if sip_response_message:
                log_entry["sip_response_message"] = sip_response_message
            if sip_status:
                log_entry["sip_status"] = sip_status
            if previous_status:
                log_entry["previous_status"] = previous_status
            if self.call_sid:
                log_entry["call_sid"] = self.call_sid
            if sip_call_id:
                log_entry["sip_call_id"] = sip_call_id
            if self.room_name:
                log_entry["room_name"] = self.room_name
            if participant_identity:
                log_entry["participant_identity"] = participant_identity
            
            if all_sip_attrs:
                log_entry["all_sip_attributes"] = all_sip_attrs
            if all_participant_attrs:
                log_entry["all_participant_attributes"] = all_participant_attrs
            
            if hangup_disposition:
                log_entry["hangup_disposition"] = hangup_disposition
            elif event_type in ["sip_response_received", "sip_status_changed"]:
                # Try to read actual SIP dispositions from participant attributes first
                disposition = self._extract_sip_disposition_from_attributes(
                    all_sip_attrs, 
                    sip_response_code, 
                    sip_response_message,
                    previous_status,
                    sip_status
                )
                log_entry["hangup_disposition"] = disposition
            
            if call_duration is not None:
                log_entry["call_duration"] = call_duration
            if reason:
                log_entry["reason"] = reason
            if hangup_initiated_by:
                log_entry["hangup_initiated_by"] = hangup_initiated_by
            if request_details:
                log_entry["request_details"] = request_details
            
            with open(log_file, "a", encoding="utf-8") as f:
                f.write(json.dumps(log_entry, ensure_ascii=False) + "\n")
        
        except Exception as e:
            logger.error(f"Error logging SIP interaction: {e}", exc_info=True)
    
    def _emit_event(self, event_type: str, data: Dict[str, Any]):
        """Emit event to callback if provided"""
        if self.event_callback:
            try:
                self.event_callback(event_type, data)
            except Exception as e:
                logger.error(f"Error in event callback: {e}")
        logger.info(f"Event: {event_type} - {data}")
    
    async def _send_webhook(self, status: str, error_code: Optional[str] = None, error_message: Optional[str] = None, reason: Optional[str] = None):
        """Send webhook notification for call status change
        
        Args:
            status: Call status (initiated, ringing, answered, completed, failed, etc.)
            error_code: Optional error code for failed/error statuses
            error_message: Optional error message for failed/error statuses
            reason: Optional reason for status change
        """
        if status == "disconnected":
            status = self._resolve_disconnect_terminal_status()

        # Prevent duplicate webhooks for the same status
        if status in self._sent_statuses:
            logger.debug(f"Webhook for status '{status}' already sent, skipping")
            return
        
        # Mark status as sent BEFORE sending (prevents race conditions)
        self._sent_statuses.add(status)
        
        # Calculate duration for completed calls
        duration = None
        if status == "completed" and self._call_start_time:
            duration = int((datetime.now() - self._call_start_time).total_seconds())
        
        # Map status to event and call_status
        event_map = {
            "initiated": ("call_initiated", "INITIATED"),
            "ringing": ("call_ringing", "RINGING"),
            "answered": ("call_answered", "ANSWERED"),
            "completed": ("call_ended", "COMPLETED"),
            "failed": ("call_ended", "FAILED"),
            "no-answer": ("call_ended", "NO_ANSWER"),
            "not-connected": ("call_ended", "NOT_CONNECTED"),
            "busy": ("call_ended", "BUSY"),
            "disconnected": ("call_ended", "DISCONNECTED"),
            "websocket-failed": ("call_ended", "FAILED")
        }
        
        event, call_status = event_map.get(status, ("call_ended", "UNKNOWN"))
        
        # Map hangup cause
        hangup_cause_map = {
            "no-answer": "NO_USER_RESPONSE",
            "not-connected": "NO_ROUTE_DESTINATION",
            "completed": "NORMAL_CLEARING",
            "busy": "USER_BUSY",
            "failed": "CALL_REJECTED",
            "disconnected": "NORMAL_CLEARING",
            "websocket-failed": "CALL_REJECTED",
            "timeout": "NO_USER_RESPONSE",
            "participant_disconnected": "NORMAL_CLEARING",
            "callended": "NORMAL_CLEARING",
            "customer_requested": "NORMAL_CLEARING"
        }
        hangup_cause = hangup_cause_map.get(reason or status, None)
        party_cause = self._report_hangup_cause or self._party_hangup_cause(reason)
        answered = (
            "answered" in self._sent_statuses
            or self._previous_sip_status in {"active", "automation"}
        )
        if status == "completed" and answered:
            hangup_cause = party_cause or "caller_disconnected"
        
        # Get custom fields
        platform_agent_id = self.custom_field.get("platform_agent_id", "") if self.custom_field else ""
        public_key = self.custom_field.get("public_key", "") if self.custom_field else ""

        recording_url = None
        record_file = None
        recording_status = "not_available"
        if status in ("completed", "failed", "no-answer", "not-connected", "busy", "disconnected", "websocket-failed"):
            try:
                from services.webhook_service import build_recording_callback_fields

                path = self._recording_db_path or self._resolve_recording_path_for_db()
                rec = build_recording_callback_fields(path)
                recording_url = rec.get("recording_url") or None
                record_file = rec.get("record_file")
                recording_status = rec.get("recording_status") or "not_available"
            except Exception:
                pass
        
        # Build webhook payload in new format
        payload = {
            "event": event,
            "call_uuid": self.call_sid or self.room_name,
            "caller_id": self.from_number or "",
            "platform_agent_id": platform_agent_id,
            "public_key": public_key,
            "client_id": self.account_sid or "",
            "call_status": call_status,
            "hangup_cause": hangup_cause,
            "sample_rate": str(self.sample_rate),
            "duration": duration,
            "recording_url": recording_url,
            "record_file": record_file,
            "recording_status": recording_status,
        }
        
        # Send to local webhook logger ONCE (non-blocking, no retries)
        # This happens regardless of status_callback to ensure all webhooks are logged
        asyncio.create_task(self._send_to_webhook_logger(payload))
        
        # Log webhook to database FIRST (before any async operations that might move the call)
        # This ensures the foreign key constraint is satisfied (call_sid must exist in live_calls)
        # We log immediately with response_code/body as None, then update later if we get a response
        webhook_logged = False
        if self.call_sid:
            try:
                from repositories.db_helper import insert_webhook_log
                # Use empty string if no callback URL since webhook_url is NOT NULL in database
                webhook_url_for_log = self.status_callback or ""
                # Log synchronously (await) to avoid races with moving/deleting the live_calls row.
                # insert_webhook_log returns False when the call_sid isn't present in live_calls yet.
                # We retry briefly to handle ordering differences between "create live call" and first webhook.
                retry_delays = (0.05, 0.1, 0.2, 0.4, 0.8)
                for delay in (0.0, *retry_delays):
                    if delay:
                        await asyncio.sleep(delay)
                    inserted = await insert_webhook_log(
                        call_sid=self.call_sid,
                        webhook_url=webhook_url_for_log,
                        event_type=event,
                        call_status=call_status,
                        payload=payload,
                        response_code=None,  # Will be updated by _send_webhook_request if status_callback exists
                        response_body=None,  # Will be updated by _send_webhook_request if status_callback exists
                        retry_count=0,
                    )
                    if inserted:
                        webhook_logged = True
                        break

                if not webhook_logged:
                    logger.warning(
                        f"Webhook log insert skipped (call not in live_calls yet or already moved): "
                        f"call_sid={self.call_sid} event={event} status={call_status}"
                    )
            except Exception as e:
                logger.warning(f"Could not log webhook to database: {e}")
        
        # Send webhook to original URL if provided (with retries)
        # This will update the response_code and response_body in the database log
        if self.status_callback:
            asyncio.create_task(self._send_webhook_request(payload, event, call_status, webhook_logged))

        # Per-vendor call-end API (configured in Vendor Configuration) on terminal statuses.
        if status in ("completed", "failed", "no-answer", "not-connected", "busy", "disconnected", "websocket-failed"):
            try:
                from services.call_end_api_service import get_call_end_api_service

                asyncio.create_task(
                    get_call_end_api_service().invoke_if_configured(
                        status=status,
                        call_sid=self.call_sid or self.room_name or "",
                        from_number=self.from_number or "",
                        to_number=self.to_number or "",
                        account_sid=self.account_sid or "",
                        custom_field=self.custom_field if isinstance(self.custom_field, dict) else None,
                        duration=duration,
                        recording_url=recording_url,
                    )
                )
            except Exception as call_end_exc:
                logger.debug("Call-end API schedule failed: %s", call_end_exc)
        
        # Update database: live_calls status and move to call_details if completed
        if self.call_sid:
            try:
                from repositories.db_helper import update_live_call_async, move_live_call_to_call_details
                
                call_sid_var = self.call_sid
                db_terminal_status = status
                update_data = {"call_status": db_terminal_status}
                
                # Set timestamps based on status
                if status == "ringing":
                    update_data["call_start"] = utc_now()
                elif status == "answered":
                    update_data["call_answer"] = utc_now()
                    # Calculate ringing duration if call_start exists
                    try:
                        from repositories.db_helper import get_live_call
                        live_call = get_live_call(call_sid_var)
                        if live_call and live_call.get("call_start"):
                            call_start = live_call["call_start"]
                            if isinstance(call_start, str):
                                from dateutil import parser
                                call_start = parser.parse(call_start)
                            ringing_duration = int((utc_now() - call_start).total_seconds())
                            update_data["ringing_duration"] = ringing_duration
                    except Exception as e:
                        logger.warning(f"Could not calculate ringing duration: {e}")
                elif status in ["completed", "failed", "no-answer", "not-connected", "busy", "disconnected"]:
                    # For completed calls, ensure ringing_duration is preserved if it exists
                    try:
                        from repositories.db_helper import get_live_call
                        live_call = get_live_call(call_sid_var)
                        if live_call and live_call.get("ringing_duration") is not None:
                            update_data["ringing_duration"] = live_call.get("ringing_duration")
                        # If call was answered and later marked failed, treat it as completed.
                        if status == "failed" and live_call and live_call.get("call_answer"):
                            db_terminal_status = "completed"
                            update_data["call_status"] = "completed"
                    except Exception as e:
                        logger.warning(f"Could not preserve ringing duration: {e}")
                
                if status in ["completed", "failed", "no-answer", "not-connected", "busy", "disconnected"]:
                    # Extract actual SIP hangup cause from participant if available
                    actual_hangup_cause = None
                    
                    if self.sip_participant and self.sip_participant.attributes:
                        attrs = self.sip_participant.attributes
                        # Priority: sip.hangupCause > sip.disposition > sip.errorCode
                        actual_hangup_cause = attrs.get("sip.hangupCause") or attrs.get("sip.disposition") or attrs.get("sip.errorCode")
                        
                        # Store sip_call_id if available
                        if hasattr(self, '_last_sip_call_id') and self._last_sip_call_id:
                            update_data["sip_call_id"] = self._last_sip_call_id
                        else:
                            sip_call_id = attrs.get("sip.callId")
                            if sip_call_id:
                                update_data["sip_call_id"] = sip_call_id
                                self._last_sip_call_id = sip_call_id
                    
                    # Answered calls keep who hung up. SIP "normal clearing" hides that.
                    if status == "completed" and hangup_cause in {"caller_disconnected", "bot_requested_stop"}:
                        update_data["hangup_cause"] = hangup_cause
                    elif actual_hangup_cause:
                        update_data["hangup_cause"] = str(actual_hangup_cause)
                    else:
                        hangup_cause_map = {
                            "no-answer": "NO_USER_RESPONSE",
                            "not-connected": "NO_ROUTE_DESTINATION",
                            "completed": "NORMAL_CLEARING",
                            "busy": "USER_BUSY",
                            "failed": "CALL_REJECTED",
                            "disconnected": "NORMAL_CLEARING",
                            "websocket-failed": "CALL_REJECTED",
                            "timeout": "NO_USER_RESPONSE",
                            "participant_disconnected": "NORMAL_CLEARING",
                        }
                        update_data["hangup_cause"] = hangup_cause_map.get(reason or status, "NORMAL_CLEARING")
                else:
                    # Store sip_call_id if available (for non-terminal statuses)
                    if hasattr(self, '_last_sip_call_id') and self._last_sip_call_id:
                        update_data["sip_call_id"] = self._last_sip_call_id
                    elif self.sip_participant and self.sip_participant.attributes:
                        sip_call_id = self.sip_participant.attributes.get("sip.callId")
                        if sip_call_id:
                            update_data["sip_call_id"] = sip_call_id
                            self._last_sip_call_id = sip_call_id
                
                # Update live_calls table
                asyncio.create_task(update_live_call_async(call_sid_var, **update_data))
                
                # If call is completed or failed, move to call_details
                if status in ["completed", "failed", "no-answer", "not-connected", "busy", "disconnected"]:
                    async def move_call():
                        try:
                            from repositories.db_helper import get_live_call, move_live_call_to_call_details
                            from dateutil import parser
                            from repositories.mobile_repository import MobileRepository
                            from services.did_management_service import get_did_management_service

                            if self._call_finalized:
                                return

                            call_sid_var_local = call_sid_var
                            terminal_status = status
                            terminal_hangup_cause = str(update_data.get("hangup_cause") or "")

                            live_call = get_live_call(call_sid_var_local)
                            call_was_answered = bool(live_call.get("call_answer")) if live_call else False
                            if not live_call:
                                call_was_answered = get_did_management_service()._was_call_answered_in_details(
                                    call_sid_var_local
                                )

                            scheduled_retry = False
                            if not call_was_answered:
                                try:
                                    scheduled_retry = await get_did_management_service().schedule_retry_if_eligible(
                                        call_sid_var_local,
                                        terminal_status,
                                        hangup_cause=terminal_hangup_cause,
                                        call_answered=False,
                                    )
                                    if scheduled_retry:
                                        logger.info(
                                            "DID retry scheduled for call_sid=%s; will skip mobile finalization",
                                            call_sid_var_local,
                                        )
                                except Exception as e:
                                    logger.warning(
                                        "Failed to schedule DID retry for call_sid %s: %s",
                                        call_sid_var_local,
                                        e,
                                    )

                            if not live_call:
                                if scheduled_retry:
                                    self._call_finalized = True
                                else:
                                    logger.warning(
                                        "Live call not found for moving to call_details: %s",
                                        call_sid_var_local,
                                    )
                                return
                            
                            call_end = utc_now()
                            total_duration = None
                            created = live_call.get("created_datetime")
                            if isinstance(created, str):
                                created = parser.parse(created)

                            # Calculate total duration if call_start exists
                            if live_call.get("call_start"):
                                call_start = live_call["call_start"]
                                if isinstance(call_start, str):
                                    call_start = parser.parse(call_start)
                                total_duration = elapsed_seconds(call_start, call_end, created)

                            duration_update = {}
                            if total_duration is not None and not live_call.get("call_answer"):
                                duration_update["ringing_duration"] = total_duration

                            # Calculate answer duration if call_answer exists
                            if live_call.get("call_answer"):
                                call_answer = live_call["call_answer"]
                                if isinstance(call_answer, str):
                                    call_answer = parser.parse(call_answer)
                                answer_duration = elapsed_seconds(call_answer, call_end, created)
                                duration_update["answer_duration"] = answer_duration
                                if live_call.get("call_start"):
                                    duration_update["ringing_duration"] = elapsed_seconds(
                                        call_start, call_answer, created
                                    )
                            if duration_update:
                                await update_live_call_async(call_sid_var_local, **duration_update)
                                live_call = get_live_call(call_sid_var_local) or live_call
                            
                            recording_path = (
                                getattr(self, "_recording_db_path", None)
                                or self._resolve_recording_path_for_db()
                            )
                            result = await asyncio.to_thread(
                                move_live_call_to_call_details,
                                call_sid_var_local,
                                call_end,
                                total_duration,
                                recording_path,
                            )
                            if result:
                                logger.info(
                                    "Successfully moved call %s to call_details "
                                    "(call_recording=%s)",
                                    call_sid_var_local,
                                    recording_path or "NULL",
                                )
                                # Recording finalize may finish after archive; re-persist if we have a path.
                                if recording_path:
                                    try:
                                        from repositories.db_helper import (
                                            update_call_details_recording_async,
                                        )

                                        await update_call_details_recording_async(
                                            call_sid_var_local, recording_path
                                        )
                                    except Exception as rec_exc:
                                        logger.debug(
                                            "Post-move recording path update skipped "
                                            "call_sid=%s: %s",
                                            call_sid_var_local,
                                            rec_exc,
                                        )
                                if self._is_transfer and self._transfer_to:
                                    try:
                                        from repositories.db_helper import update_call_transfer_fields_async
                                        updated = await update_call_transfer_fields_async(
                                            call_sid_var_local,
                                            self._transfer_to,
                                            True,
                                        )
                                        if updated:
                                            logger.info(
                                                f"Updated transfer fields for call_sid={call_sid_var_local} transfer_to={self._transfer_to}"
                                            )
                                        else:
                                            logger.warning(
                                                f"transfer field update did not modify any row for call_sid={call_sid_var_local}"
                                            )
                                    except Exception as e:
                                        logger.warning(
                                            f"Failed to update transfer fields for call_sid {call_sid_var_local}: {e}"
                                        )
                                if not scheduled_retry:
                                    try:
                                        mobile_repo = MobileRepository()
                                        final_mobile_status = (
                                            "completed" if db_terminal_status == "completed" else "failed"
                                        )
                                        await mobile_repo.update_number_status_by_call_sid(
                                            call_sid_var_local,
                                            final_mobile_status,
                                            last_did_used=live_call.get("from_number"),
                                        )
                                    except Exception as e:
                                        logger.warning(
                                            f"Failed to finalize mobile_numbers for call_sid {call_sid_var_local}: {e}"
                                        )
                                self._call_finalized = True
                            else:
                                logger.error(
                                    f"Failed to move call {call_sid_var_local} to call_details - function returned False"
                                )
                        except Exception as e:
                            logger.error(f"Error moving call to call_details: {e}", exc_info=True)
                    
                    asyncio.create_task(move_call())
                    
            except ImportError as e:
                logger.warning(f"Could not import database functions: {e}")
            except Exception as e:
                logger.error(f"Error updating database: {e}", exc_info=True)
    
    async def _send_webhook_request(
        self,
        payload: Dict[str, Any],
        event: str,
        call_status: str,
        webhook_logged: bool = False,
        retry_count: int = 0,
    ):
        if not self.status_callback:
            return

        # If DB log insert was skipped earlier (race with live_calls insert), try once more before sending.
        if (not webhook_logged) and self.call_sid and retry_count == 0:
            try:
                from repositories.db_helper import insert_webhook_log

                webhook_url_for_log = self.status_callback or ""
                inserted = await insert_webhook_log(
                    call_sid=self.call_sid,
                    webhook_url=webhook_url_for_log,
                    event_type=event,
                    call_status=call_status,
                    payload=payload,
                    response_code=None,
                    response_body=None,
                    retry_count=0,
                )
                webhook_logged = bool(inserted)
            except Exception:
                pass

        max_retries = 3
        timeout = aiohttp.ClientTimeout(total=5)
        response_code = None
        response_body = None

        try:
            async with aiohttp.ClientSession(timeout=timeout) as session:
                async with session.post(
                    self.status_callback,
                    json=payload,
                    headers={"Content-Type": "application/json"},
                ) as response:
                    response_code = response.status
                    try:
                        response_body = await response.text()
                    except Exception:
                        response_body = None

                    if response.status == 200:
                        logger.info(f"Webhook sent successfully: {call_status} for call {self.call_sid}")
                    else:
                        logger.warning(f"Webhook returned status {response.status}: {call_status} for call {self.call_sid}")
                        if retry_count < max_retries:
                            await asyncio.sleep(2 ** retry_count)  # Exponential backoff
                            await self._send_webhook_request(payload, event, call_status, webhook_logged, retry_count + 1)
                            return
        except asyncio.TimeoutError:
            logger.warning(f"Webhook timeout: {call_status} for call {self.call_sid}")
            response_code = 408
            if retry_count < max_retries:
                await asyncio.sleep(2 ** retry_count)
                await self._send_webhook_request(payload, event, call_status, webhook_logged, retry_count + 1)
                return
        except aiohttp.ClientConnectorError as e:
            response_code = 503
            callback_host = (urlparse(self.status_callback).hostname or "").lower() if self.status_callback else ""
            is_local_callback = callback_host in ("localhost", "127.0.0.1", "::1")
            logger.warning(f"Webhook connection failed: {e} - {call_status} for call {self.call_sid}")
            if (not is_local_callback) and retry_count < max_retries:
                await asyncio.sleep(2 ** retry_count)
                await self._send_webhook_request(payload, event, call_status, webhook_logged, retry_count + 1)
                return
        except Exception as e:
            logger.error(f"Error sending webhook: {e} - {call_status} for call {self.call_sid}")
            response_code = 500
            if retry_count < max_retries:
                await asyncio.sleep(2 ** retry_count)
                await self._send_webhook_request(payload, event, call_status, webhook_logged, retry_count + 1)
                return

        # Update webhook log with latest response_code/response_body (including after retries).
        if webhook_logged and self.call_sid and response_code is not None:
            try:
                from repositories.query_builder import get_query_builder

                qb = get_query_builder()
                results = qb.execute_query(
                    'select',
                    'convoxccs_webhook_logs',
                    columns=['id'],
                    where={
                        'call_sid': self.call_sid,
                        'event_type': event,
                    },
                    order_by=['created_datetime'],
                    order_desc=True,
                    limit=1,
                )

                if results:
                    log_id = results[0]['id']
                    qb.execute_query(
                        'update',
                        'convoxccs_webhook_logs',
                        values={
                            'response_code': response_code,
                            'response_body': response_body,
                            'retry_count': retry_count,
                        },
                        where={'id': log_id},
                    )
            except Exception as e:
                logger.warning(f"Could not update webhook log response: {e}")
    
    async def _send_to_webhook_logger(self, payload: Dict[str, Any]):
        """Send webhook payload to local webhook logger service
        
        Args:
            payload: Webhook payload dictionary
        """
        host = get_webhook_logger_host() or "127.0.0.1"
        if host == "0.0.0.0":
            host = "127.0.0.1"
        port = get_webhook_logger_port() or 9802
        webhook_logger_url = f"http://{host}:{port}/webhook/log"
        timeout = aiohttp.ClientTimeout(total=2)
        
        try:
            async with aiohttp.ClientSession(timeout=timeout) as session:
                async with session.post(
                    webhook_logger_url,
                    json=payload,
                    headers={"Content-Type": "application/json"}
                ) as response:
                    if response.status == 200:
                        logger.debug(f"Webhook logged successfully: {payload.get('call_status', 'unknown')} for call {payload.get('call_uuid', 'unknown')}")
                    else:
                        logger.debug(f"Webhook logger returned status {response.status}")
        except Exception as e:
            logger.debug(f"Webhook logger not available or error: {e}")
    
    def _start_no_answer_timer(self):
        """Start timer to detect no-answer scenario (30 seconds)"""
        # Cancel existing timer if any
        self._cancel_no_answer_timer()
        
        async def no_answer_timeout():
            await asyncio.sleep(30)  # 30 seconds timeout
            # Check if call is still ringing (not answered)
            if self.sip_participant and not self._call_ending:
                call_status = self.sip_participant.attributes.get("sip.callStatus", "") if self.sip_participant.attributes else ""
                if call_status == "ringing":
                    logger.info("No answer detected after 30 seconds")
                    await self._send_webhook("no-answer", reason="timeout")
                    # End the call (_end_call sets _call_ending)
                    if not self._call_ending:
                        asyncio.create_task(self._end_call("no_answer"))
        
        self._no_answer_timer = asyncio.create_task(no_answer_timeout())
    
    def _cancel_no_answer_timer(self):
        """Cancel no-answer timer if running"""
        if self._no_answer_timer and not self._no_answer_timer.done():
            self._no_answer_timer.cancel()
            self._no_answer_timer = None
    
    def generate_room_token(self, identity: str) -> str:
        """Generate JWT token for LiveKit room access"""
        now = int(time.time())
        return jwt.encode(
            {
                "iss": self.livekit_api_key,
                "sub": identity,
                "exp": now + 3600,
                "video": {
                    "room": self.room_name,
                    "roomJoin": True,
                    "canPublish": True,
                    "canSubscribe": True,
                },
            },
            self.livekit_api_secret,
            algorithm="HS256",
        )
    
    async def connect_to_livekit(self):
        """Connect to LiveKit room as a participant"""
        logger.info(f"Connecting to LiveKit room: {self.room_name}")
        
        # Log connection attempt
        self._log_event("adapter_livekit_connection_attempt", {
            "room_name": self.room_name,
            "livekit_url": self.livekit_url,
        }, source="adapter", direction="internal")
        
        try:
            token = self.generate_room_token("exotel-adapter")
            self.room = rtc.Room()
            
            # Setup event handlers BEFORE connecting
            self._setup_livekit_handlers()
            
            # Connect to room with error handling
            try:
                await self.room.connect(self.livekit_url, token)
                logger.info(f"Connected to LiveKit room: {self.room_name}")
                
                # Log successful connection
                self._log_event("adapter_livekit_connected", {
                    "room_name": self.room_name,
                    "room_connected": self.room.isconnected() if self.room else False,
                }, source="adapter", direction="internal")
                
            except Exception as connect_error:
                error_msg = f"Failed to connect to LiveKit room: {connect_error}"
                logger.error(error_msg, exc_info=True)
                
                # Log connection failure
                self._log_event("adapter_livekit_connection_failed", {
                    "room_name": self.room_name,
                    "error": str(connect_error),
                    "error_type": type(connect_error).__name__,
                }, source="adapter", direction="internal")
                
                # Send failed webhook
                await self._send_webhook(
                    "failed",
                    error_code="LIVEKIT_ROOM_CONNECTION_FAILED",
                    error_message=str(connect_error),
                    reason="livekit_room_connection_failed"
                )
                
                raise
            
            # Verify connection
            if not self.room or not self.room.isconnected():
                error_msg = "Room connection verification failed - room is not connected"
                logger.error(error_msg)
                
                self._log_event("adapter_livekit_connection_verification_failed", {
                    "room_name": self.room_name,
                    "room_exists": self.room is not None,
                    "room_connected": self.room.isconnected() if self.room else False,
                }, source="adapter", direction="internal")
                
                await self._send_webhook(
                    "failed",
                    error_code="LIVEKIT_ROOM_VERIFICATION_FAILED",
                    error_message=error_msg,
                    reason="livekit_room_verification_failed"
                )
                
                raise Exception(error_msg)
            
            # Check for existing SIP participant IMMEDIATELY (before events fire)
            try:
                await self._check_existing_participants()
                
                # Log participant check result
                if self.sip_participant_identity:
                    self._log_event("adapter_found_existing_participant", {
                        "participant_identity": self.sip_participant_identity,
                        "room_name": self.room_name,
                    }, source="adapter", direction="internal")
                else:
                    self._log_event("adapter_no_existing_participant", {
                        "room_name": self.room_name,
                        "remote_participants_count": len(self.room.remote_participants) if self.room else 0,
                    }, source="adapter", direction="internal")
                    
            except Exception as check_error:
                logger.error(f"Error checking existing participants: {check_error}", exc_info=True)
                self._log_event("adapter_participant_check_failed", {
                    "room_name": self.room_name,
                    "error": str(check_error),
                }, source="adapter", direction="internal")
            
            # Wait a moment for initial state
            await asyncio.sleep(0.5)
            
        except Exception as e:
            logger.error(f"Critical error in connect_to_livekit: {e}", exc_info=True)
            self._log_event("adapter_livekit_critical_error", {
                "room_name": self.room_name,
                "error": str(e),
                "error_type": type(e).__name__,
            }, source="adapter", direction="internal")
            raise
            
    def _setup_livekit_handlers(self):
        """Setup LiveKit room event handlers"""
        def _sip_priority(identity: str) -> int:
            """Lower number means higher priority for primary SIP leg selection."""
            ident = (identity or "").lower()
            if ident.startswith("sip-outbound-"):
                return 0
            if ident.startswith("sip-bridge-"):
                return 2
            if "sip" in ident:
                return 1
            return 99

        def _is_sip_participant(identity: str) -> bool:
            ident = (identity or "").lower()
            return ident.startswith("sip-") or "sip" in ident

        def _maybe_select_primary_sip_participant(participant: rtc.RemoteParticipant) -> bool:
            """
            Selects/updates the primary SIP participant.
            Prefers sip-outbound-* over sip-bridge-* to avoid premature call end
            when bridge leg disconnects.
            """
            if not _is_sip_participant(participant.identity):
                return False

            if not self.sip_participant_identity:
                self.sip_participant = participant
                self.sip_participant_identity = participant.identity
                return True

            current_pri = _sip_priority(self.sip_participant_identity)
            new_pri = _sip_priority(participant.identity)
            if new_pri < current_pri:
                logger.info(
                    f"Replacing primary SIP participant: {self.sip_participant_identity} -> {participant.identity}"
                )
                self.sip_participant = participant
                self.sip_participant_identity = participant.identity
                return True

            return participant.identity == self.sip_participant_identity
        
        @self.room.on("participant_connected")
        def on_participant_connected(participant: rtc.RemoteParticipant):
            logger.info(f"Participant connected: {participant.identity}")
            
            # Log LiveKit event
            self._log_event("livekit_participant_connected", {
                "participant_identity": participant.identity,
                "participant_name": participant.name or "",
                "participant_sid": participant.sid,
                "attributes": dict(participant.attributes) if participant.attributes else {},
            }, source="livekit", direction="received", from_service="livekit", to_service="adapter")
            
            # Select primary SIP participant (prefer sip-outbound-* over sip-bridge-*)
            if _maybe_select_primary_sip_participant(participant):
                logger.info(f"SIP participant detected: {participant.identity}")
                
                # Log SIP participant detection
                self._log_event("adapter_sip_participant_detected", {
                    "participant_identity": participant.identity,
                    "room_name": self.room_name,
                }, source="adapter", direction="internal")
                
                # Run async operations in a task
                try:
                    asyncio.create_task(self._handle_participant_connected(participant))
                except Exception as e:
                    logger.error(f"Error creating task for participant connected: {e}", exc_info=True)
                    self._log_event("adapter_participant_connected_task_error", {
                        "participant_identity": participant.identity,
                        "error": str(e),
                    }, source="adapter", direction="internal")
            elif _is_sip_participant(participant.identity):
                logger.info(
                    f"Ignoring non-primary SIP participant connect event: {participant.identity} "
                    f"(primary={self.sip_participant_identity})"
                )
            else:
                logger.debug(f"Non-SIP participant connected: {participant.identity}")
        @self.room.on("sip_dtmf_received")
        def on_dtmf_received(dtmf: rtc.SipDTMF):
            try:
                digit = str(dtmf.digit)

                logger.info(
                    f"DTMF received from "
                    f"{getattr(dtmf.participant, 'identity', 'unknown')}: "
                    f"code={dtmf.code} digit={digit}"
                )

                message = {
                    "event": "dtmf",
                    "streamSid": self._stream_sid,
                    "dtmf": {
                        "digit": digit
                    }
                }

                logger.info(f"Sending DTMF to AI WebSocket: {message}")

                asyncio.create_task(self._send_ai_message(message))

            except Exception as exc:
                logger.error(
                    f"Failed to forward DTMF: {exc}",
                    exc_info=True
                )
        @self.room.on("participant_disconnected")
        def on_participant_disconnected(participant: rtc.RemoteParticipant):
            logger.info(f"Participant disconnected: {participant.identity}")
            
            # Log LiveKit event
            self._log_event("livekit_participant_disconnected", {
                "participant_identity": participant.identity,
                "participant_sid": participant.sid,
            }, source="livekit", direction="received", from_service="livekit", to_service="adapter")

            is_primary_sip = bool(
                self.sip_participant_identity
                and participant.identity == self.sip_participant_identity
            )
            # Fallback: if the disconnecting party is SIP and no other SIP remotes remain,
            # treat this as call hangup even when identity didn't match the cached primary.
            other_sip_remaining = False
            try:
                for remote in list(self.room.remote_participants.values()):
                    if remote.sid == participant.sid:
                        continue
                    if _is_sip_participant(remote.identity):
                        other_sip_remaining = True
                        break
            except Exception:
                other_sip_remaining = False
            should_end_call = is_primary_sip or (
                _is_sip_participant(participant.identity) and not other_sip_remaining
            )

            if should_end_call and not self._call_ending:
                # Stop media bridge immediately so journal doesn't keep streaming silence.
                # Do not set _call_ending here — _handle_participant_disconnected/_cleanup does.
                self.is_streaming = False
                if self._audio_task and not self._audio_task.done():
                    self._audio_task.cancel()

                # Calculate call duration
                call_duration = None
                if self._call_start_time:
                    duration_delta = datetime.now() - self._call_start_time
                    call_duration = int(duration_delta.total_seconds())
                
                # Log final disconnect with all SIP attributes
                self._log_sip_interaction(
                    event_type="sip_response_received",
                    direction="inbound",
                    sip_method="BYE",
                    sip_response_code="200",
                    sip_response_message="OK",
                    sip_status="hangup",
                    previous_status=self._previous_sip_status,
                    participant=participant,
                    call_duration=call_duration
                )
                
                asyncio.create_task(self._handle_participant_disconnected(participant))
            elif _is_sip_participant(participant.identity):
                # Hangup attr may have already started _end_call; still ensure cleanup/WS close.
                if self._call_ending and not self._cleanup_done:
                    logger.info(
                        "SIP disconnect during call-ending for %s — ensuring cleanup/WS close",
                        participant.identity,
                    )
                    asyncio.create_task(self._cleanup())
                else:
                    logger.info(
                        "Ignoring SIP disconnect for %s (primary=%s, other_sip_remaining=%s, call_ending=%s)",
                        participant.identity,
                        self.sip_participant_identity,
                        other_sip_remaining,
                        self._call_ending,
                    )
        
        @self.room.on("track_published")
        def on_track_published(
            publication: rtc.RemoteTrackPublication,
            participant: rtc.RemoteParticipant
        ):
            logger.info(f"Track published: {publication.kind} from {participant.identity}")
            
            # Log LiveKit event
            self._log_event("livekit_track_published", {
                "participant_identity": participant.identity,
                "track_sid": publication.sid,
                "track_kind": str(publication.kind),
                "muted": publication.muted,
            }, source="livekit", direction="received", from_service="livekit", to_service="adapter")
            
            # Only process track events for the primary SIP participant.
            if not self.sip_participant_identity and _is_sip_participant(participant.identity):
                _maybe_select_primary_sip_participant(participant)
            
            is_primary_sip = (
                self.sip_participant_identity and participant.identity == self.sip_participant_identity
            )
            
            if is_primary_sip and publication.kind == rtc.TrackKind.KIND_AUDIO:
                asyncio.create_task(self._subscribe_to_audio(publication, participant))
        
        @self.room.on("track_subscribed")
        def on_track_subscribed(
            track: rtc.Track,
            publication: rtc.RemoteTrackPublication,
            participant: rtc.RemoteParticipant
        ):
            logger.info(f"Track subscribed: {track.kind} from {participant.identity}")
            
            # Log LiveKit event
            self._log_event("livekit_track_subscribed", {
                "participant_identity": participant.identity,
                "track_sid": track.sid,
                "track_kind": str(track.kind),
            }, source="livekit", direction="received", from_service="livekit", to_service="adapter")
            
            # Only process track events for the primary SIP participant.
            if not self.sip_participant_identity and _is_sip_participant(participant.identity):
                _maybe_select_primary_sip_participant(participant)
            is_sip = (
                self.sip_participant_identity and participant.identity == self.sip_participant_identity
            )
            
            # Check if it's an audio track (can be RemoteAudioTrack or AudioTrack)
            is_audio = (track.kind == rtc.TrackKind.KIND_AUDIO) or isinstance(track, (rtc.AudioTrack, RemoteAudioTrack))
            
            logger.info(f"🔍 Track subscribed check: is_sip={is_sip}, track_type={type(track).__name__}, track_kind={track.kind}, is_audio={is_audio}")
            
            if is_sip and is_audio:
                # Store track for later use
                self.pending_audio_track = track
                
                logger.info(f"Track subscribed for SIP participant: {participant.identity}")
                # Try to handle audio track (will check if call is answered)
                asyncio.create_task(self._handle_audio_track(track))
            else:
                logger.warning(f"Skipping track - is_sip={is_sip}, is_audio={is_audio}, track_kind={track.kind}")

        @self.room.on("participant_attributes_changed")
        def on_participant_attributes_changed(changed_attributes, participant: rtc.Participant):
            """Handle participant attributes changes (e.g., call status)"""
            if not isinstance(participant, rtc.RemoteParticipant):
                return
            
            # Check if it's our SIP participant
            if (self.sip_participant_identity and 
                participant.identity == self.sip_participant_identity):
                
                if isinstance(changed_attributes, dict):
                    call_status = changed_attributes.get('sip.callStatus')
                    if call_status:
                        previous_status_before = self._previous_sip_status
                        logger.info(f"Call status changed: {call_status}")
                        
                        # Map SIP status to SIP response code
                        # Handle ALL possible SIP statuses: ringing, active, hangup, busy, failed, dialing, automation
                        sip_response_code = None
                        sip_response_message = None
                        if call_status == "dialing":
                            sip_response_code = "100"
                            sip_response_message = "Trying"
                        elif call_status == "ringing":
                            sip_response_code = "180"
                            sip_response_message = "Ringing"
                        elif call_status == "active":
                            sip_response_code = "200"
                            sip_response_message = "OK"
                        elif call_status == "automation":
                            sip_response_code = "200"
                            sip_response_message = "OK"
                        elif call_status == "busy":
                            sip_response_code = "486"
                            sip_response_message = "Busy Here"
                        elif call_status == "failed":
                            sip_response_code = str(participant.attributes.get("sip.responseCode") or "500")
                            sip_response_message = str(
                                participant.attributes.get("sip.responseMessage")
                                or participant.attributes.get("sip.errorMessage")
                                or "Server Internal Error"
                            )
                        elif call_status == "hangup":
                            sip_response_code = "200"
                            sip_response_message = "OK"
                        else:
                            # Handle any unknown status - still log it
                            sip_response_code = None
                            sip_response_message = None
                        
                        # Log SIP status change - ALWAYS log regardless of response code mapping
                        self._log_sip_interaction(
                            event_type="sip_status_changed",
                            direction="inbound",
                            sip_method="INVITE" if call_status != "hangup" else "BYE",
                            sip_response_code=sip_response_code,
                            sip_response_message=sip_response_message,
                            sip_status=call_status,
                            previous_status=self._previous_sip_status,
                            participant=participant
                        )
                        
                        # Also log as SIP response received if we have a response code
                        # This represents the SIP protocol response that caused the status change
                        if sip_response_code:
                            self._log_sip_interaction(
                                event_type="sip_response_received",
                                direction="inbound",
                                sip_method="INVITE" if call_status != "hangup" else "BYE",
                                sip_response_code=sip_response_code,
                                sip_response_message=sip_response_message,
                                sip_status=call_status,
                                previous_status=self._previous_sip_status,
                                participant=participant
                            )
                        else:
                            # Even if we can't map to a SIP response code, log the status change
                            # This ensures ALL status changes are captured
                            self._log_sip_interaction(
                                event_type="sip_response_received",
                                direction="inbound",
                                sip_method="INVITE" if call_status != "hangup" else "BYE",
                                sip_response_code=None,
                                sip_response_message=None,
                                sip_status=call_status,
                                previous_status=self._previous_sip_status,
                                participant=participant
                            )
                        
                        # Update previous status
                        self._previous_sip_status = call_status
                        
                        # Log the status change
                        self._log_event("livekit_call_status_changed", {
                            "participant_identity": participant.identity,
                            "call_status": call_status,
                        }, source="livekit", direction="received", from_service="livekit", to_service="adapter")
                        
                        # Map SIP statuses to webhook statuses and send webhook
                        webhook_status = None
                        if call_status == "ringing":
                            webhook_status = "ringing"
                            # Start no-answer timer (30 seconds)
                            self._start_no_answer_timer()
                        elif call_status == "active":
                            webhook_status = "answered"
                            if self._recording_enabled and not self._recording_started:
                                self._schedule_recording_start()
                            # Start HLS monitor egress only after call is answered (active conversation).
                            if self._hls_monitor_enabled and not self._hls_monitor_started and not self._hls_monitor_egress_id:
                                self._hls_monitor_started = True
                                asyncio.create_task(self._start_hls_monitor_egress())
                            # Cancel no-answer timer if call is answered
                            self._cancel_no_answer_timer()
                            if not self._call_start_time:
                                self._call_start_time = datetime.now()
                        elif call_status == "hangup":
                            webhook_status = self._determine_terminal_status_for_hangup(
                                participant,
                                previous_status_before,
                            )
                            if self._recording_enabled:
                                asyncio.create_task(self._stop_recording(webhook_status))
                            # Cancel no-answer timer
                            self._cancel_no_answer_timer()
                        elif call_status == "busy":
                            webhook_status = "busy"
                            # Cancel no-answer timer
                            self._cancel_no_answer_timer()
                        elif call_status == "failed":
                            webhook_status = self._classify_failed_call_status(participant, previous_status_before)
                            # Cancel no-answer timer
                            self._cancel_no_answer_timer()
                        
                        # Send webhook if status mapped
                        if webhook_status:
                            asyncio.create_task(self._send_webhook(webhook_status))
                        
                        # If call becomes active and we haven't started yet, start now
                        if (call_status == "active" and 
                            not self.is_streaming):
                            if not self.is_connected and not self._ai_connect_task:
                                self._ai_connect_task = asyncio.create_task(self.connect_to_ai_service())
                            # Use pending track if available, otherwise check publications
                            track_to_handle = None
                            if self.pending_audio_track:
                                track_to_handle = self.pending_audio_track
                            else:
                                # Check if there's an audio track ready
                                for publication in participant.track_publications.values():
                                    if (publication.kind == rtc.TrackKind.KIND_AUDIO and 
                                        publication.track):
                                        track_to_handle = publication.track
                                        break
                            
                            if track_to_handle:
                                logger.info("Call answered! Starting audio handling...")
                                asyncio.create_task(self._handle_audio_track(track_to_handle))
                                # if self._egress_enabled and not self._egress_started:
                                #     self._egress_started = True
                                #     logger.info("Starting RoomComposite Egress immediately after room connect")
                                #     self._schedule_recording_start()
                            else:
                                logger.warning("Call answered but no audio track available")
                        
                        # If call status is "hangup", end the call
                        elif call_status == "hangup" and not self._call_ending:
                            logger.info("Call hangup detected from LiveKit, ending call...")
                            # Stop audio streaming immediately; do NOT set _call_ending here —
                            # _end_call() owns that flag. Setting it first made _end_call()
                            # return immediately and skipped WebSocket cleanup.
                            self.is_streaming = False
                            if self._audio_task:
                                self._audio_task.cancel()
                            # Customer leg ended. Record that before cleanup can relabel it.
                            if webhook_status == "completed" and not self._report_hangup_cause:
                                self._report_hangup_cause = "caller_disconnected"
                                asyncio.create_task(self._persist_party_hangup("caller_disconnected"))
                            asyncio.create_task(self._end_call("callended"))
    
    async def _handle_participant_connected(self, participant: rtc.RemoteParticipant):
        """Handle participant connected (async operations)"""
        # Extract SIP call info
        self._call_info = await self._extract_sip_call_info(participant)
        
        # Log extracted call info
        self._log_event("adapter_sip_info_extracted", {
            "call_info": self._call_info,
        }, source="adapter", direction="internal")
        
        # Auto-subscribe to audio tracks when they're published
        for publication in participant.track_publications.values():
            if publication.kind == rtc.TrackKind.KIND_AUDIO:
                asyncio.create_task(self._subscribe_to_audio(publication, participant))
    
    def _get_livekit_http_url(self) -> str:
        """Derive HTTP API URL from WebSocket URL"""
        # Convert ws:// or wss:// to http:// or https://
        # Remove /rtc path if present
        http_url = self.livekit_url.replace("ws://", "http://").replace("wss://", "https://")
        # Remove /rtc suffix if present
        if http_url.endswith("/rtc"):
            http_url = http_url[:-4]
        return http_url.rstrip("/")
    
    async def _check_for_end_phrases(self, transcript: str):
        """Check transcript for end call phrases and end call if detected
        
        Flow when customer says "no thank you":
        1. Adapter detects end phrase in transcript
        2. Adapter sends stop event to AI (to inform AI)
        3. Adapter sends BYE to SIP (hangs up call)
        """
        if self._call_ending:
            return
        
        transcript_lower = transcript.lower().strip()
        
        # Check if any end phrase is in the transcript
        for phrase in self.end_call_phrases:
            if phrase in transcript_lower:
                logger.info(f"End phrase detected: '{phrase}' in transcript: '{transcript}'")
                logger.info("Sending stop event to AI, then hanging up SIP call")
                # send_stop_to_ai=True (default) - we send stop to AI, then hang up SIP
                self._report_hangup_cause = "caller_disconnected"
                asyncio.create_task(self._persist_party_hangup("caller_disconnected"))
                await self._end_call("customer_requested", send_stop_to_ai=True)
                return
    
    async def _end_call(self, reason: str = "customer_requested", send_stop_to_ai: bool = True):
        """End the call when AI service detects customer wants to disconnect
        
        Args:
            reason: Reason for ending the call
            send_stop_to_ai: Whether to send stop event back to AI (default: True)
                            Set to False if AI already sent stop event
        """
        # Prevent duplicate calls
        if self._call_ending:
            logger.debug("Call end already in progress, ignoring duplicate request")
            return
        
        self._call_ending = True
        party_cause = self._report_hangup_cause or self._party_hangup_cause(reason)
        if party_cause:
            self._report_hangup_cause = party_cause
            await self._persist_party_hangup(party_cause)
        logger.info(f"Ending call: {reason}")
        logger.debug(f"   Room: {self.room_name}, SIP Participant Identity: {self.sip_participant_identity}")
        
        # Log the call end event
        self._log_event("adapter_call_ended", {
            "reason": reason,
            "room_name": self.room_name,
            "stream_sid": self._stream_sid,
            "sip_participant_identity": self.sip_participant_identity,
        }, source="adapter", direction="internal")

        await self._stop_recording("transfer" if self._is_transfer else reason)
        
        # Step 1: Send STOP event to AI service (only if requested)
        # When customer says "no thank you": 
        #   - Adapter sends stop to AI (AI receives it, does NOT send anything back)
        #   - Then adapter hangs up SIP call
        if send_stop_to_ai:
            if self.ai_ws and not self.ai_ws.closed:
                try:
                    await self._send_stop_event(reason)
                    # Small delay to ensure message is sent before proceeding
                    await asyncio.sleep(0.2)
                    logger.info("Stop event sent to AI service")
                except Exception as e:
                    logger.warning(f"Error sending stop event: {e}")
            else:
                logger.info("WebSocket already closed, skipping stop event")
        else:
            logger.debug("Skipping stop event to AI (AI already sent stop)")
        
        # Step 2: Hangup SIP call by removing ONLY the SIP participant (customer) from room
        # IMPORTANT: We only remove the SIP participant, NOT the adapter (bot)
        # This sends BYE to SIP and ends the customer's call
        if self.sip_participant_identity:
            logger.info(f"Hanging up SIP call by removing SIP participant: {self.sip_participant_identity} (room: {self.room_name})")
            logger.debug(f"   Note: Only removing SIP participant (customer), adapter stays in room")
            
            # Get participant for logging
            participant_for_logging = None
            if self.sip_participant:
                participant_for_logging = self.sip_participant
            elif self.room:
                for p in self.room.remote_participants.values():
                    if p.identity == self.sip_participant_identity:
                        participant_for_logging = p
                        break
            
            # Calculate call duration
            call_duration = None
            if self._call_start_time:
                duration_delta = datetime.now() - self._call_start_time
                call_duration = int(duration_delta.total_seconds())
            
            # Determine hangup initiated by
            hangup_initiated_by = "customer" if reason == "customer_requested" else "bot" if reason == "bot_ended" else "system"
            
            # Log BYE request sent
            self._log_sip_interaction(
                event_type="sip_request_sent",
                direction="outbound",
                sip_method="BYE",
                participant=participant_for_logging,
                reason=reason,
                hangup_initiated_by=hangup_initiated_by,
                call_duration=call_duration,
                request_details={
                    "room": self.room_name,
                    "identity": self.sip_participant_identity
                }
            )
            
            try:
                http_url = self._get_livekit_http_url()
                logger.debug(f"Using LiveKit HTTP URL: {http_url}")
                
                async with aiohttp.ClientSession() as session:
                    room_svc = room_service.RoomService(
                        session=session,
                        url=http_url,
                        api_key=self.livekit_api_key,
                        api_secret=self.livekit_api_secret
                    )
                    
                    from livekit.protocol.room import RoomParticipantIdentity
                    participant_identity = RoomParticipantIdentity(
                        room=self.room_name,
                        identity=self.sip_participant_identity  # Only SIP participant, NOT adapter
                    )
                    logger.debug(f"Calling remove_participant with: room={self.room_name}, identity={self.sip_participant_identity}")
                    
                    try:
                        await room_svc.remove_participant(participant_identity)
                        logger.info("SIP participant removed - SIP call hung up (BYE sent to SIP)")
                        logger.debug("   Adapter remains in room for cleanup")
                    except Exception as remove_error:
                        # Participant might already be removed, but log the error for debugging
                        logger.warning(f"Could not remove SIP participant (may already be disconnected): {remove_error}")
                        logger.debug(f"Remove participant error details: {type(remove_error).__name__}: {remove_error}")
            except Exception as e:
                logger.error(f"Error removing SIP participant: {e}", exc_info=True)
        else:
            # No SIP participant info available
            logger.warning(f"No SIP participant identity available (sip_participant_identity is None), cannot hang up SIP call")
        
        # Cleanup resources (this will close WebSocket)
        await self._cleanup()
    
    async def _handle_participant_disconnected(
        self,
        participant: Optional[rtc.RemoteParticipant] = None,
    ):
        """Handle participant disconnected (async operations)"""
        self._call_ending = True
        self.is_streaming = False
        if self._audio_task and not self._audio_task.done():
            self._audio_task.cancel()
        await self._stop_recording("participant_disconnected")
        terminal_statuses = {
            "completed", "failed", "no-answer", "not-connected", "busy", "disconnected", "websocket-failed",
        }
        if not self._sent_statuses.intersection(terminal_statuses):
            terminal = self._resolve_disconnect_terminal_status(participant)
            reason = "participant_disconnected" if terminal == "completed" else None
            if terminal == "completed" and not self._report_hangup_cause:
                self._report_hangup_cause = "caller_disconnected"
                await self._persist_party_hangup("caller_disconnected")
            await self._send_webhook(terminal, reason=reason)
        await self._send_stop_event("callended")
        await self._cleanup()
    
    async def _check_existing_participants(self):
        """Check for existing SIP participants in the room"""
        if not self.room:
            logger.warning("Cannot check existing participants - room is None")
            return
        
        if not self.room.isconnected():
            logger.warning("Cannot check existing participants - room is not connected")
            return
        
        # Log participant check
        remote_participants = list(self.room.remote_participants.values())
        logger.info(f"Checking for existing participants in room {self.room_name}: {len(remote_participants)} participants found")
        
        self._log_event("adapter_checking_existing_participants", {
            "room_name": self.room_name,
            "participant_count": len(remote_participants),
            "participant_identities": [p.identity for p in remote_participants],
        }, source="adapter", direction="internal")
        
        def _sip_priority(identity: str) -> int:
            ident = (identity or "").lower()
            if ident.startswith("sip-outbound-"):
                return 0
            if ident.startswith("sip-bridge-"):
                return 2
            if "sip" in ident:
                return 1
            return 99

        sip_participants = [
            p for p in remote_participants
            if p.identity and (p.identity.startswith("sip-") or "sip" in p.identity.lower())
        ]

        if not sip_participants:
            return

        participant = sorted(sip_participants, key=lambda p: _sip_priority(p.identity))[0]
        logger.info(f"Found existing SIP participant: {participant.identity}")
        self.sip_participant = participant
        self.sip_participant_identity = participant.identity
        
        try:
            self._call_info = await self._extract_sip_call_info(participant)
            
            # Subscribe to existing audio tracks
            for publication in participant.track_publications.values():
                if publication.kind == rtc.TrackKind.KIND_AUDIO:
                    logger.info(f"Subscribing to existing audio track: {publication.sid}")
                    asyncio.create_task(self._subscribe_to_audio(publication, participant))
            
            # Check if tracks are already subscribed
            for publication in participant.track_publications.values():
                if publication.kind == rtc.TrackKind.KIND_AUDIO and publication.track:
                    logger.info("Found already subscribed track, calling _handle_audio_track")
                    asyncio.create_task(self._handle_audio_track(publication.track))
            
            # Also trigger participant connected handler
            asyncio.create_task(self._handle_participant_connected(participant))
            
        except Exception as e:
            logger.error(f"Error processing existing participant {participant.identity}: {e}", exc_info=True)
            self._log_event("adapter_existing_participant_error", {
                "participant_identity": participant.identity,
                "error": str(e),
            }, source="adapter", direction="internal")
    
    async def _subscribe_to_audio(
        self,
        publication: rtc.RemoteTrackPublication,
        participant: rtc.RemoteParticipant
    ):
        """Subscribe to an audio track"""
        try:
            # set_subscribed is synchronous, not async
            publication.set_subscribed(True)
            logger.info(f"Subscribed to audio track: {publication.sid}")
        except Exception as e:
            logger.error(f"Failed to subscribe to audio track: {e}")
    
    def _is_call_answered(self, participant: rtc.RemoteParticipant) -> bool:
        """Check if SIP call is answered (active)"""
        if not participant or not participant.attributes:
            return False
        
        call_status = participant.attributes.get("sip.callStatus", "")
        logger.info(f"Call status: {call_status}")
        # Call is answered when status is "active"
        return call_status == "active"
    
    async def _read_audio_frames(self):
        try:
            async for event in self.audio_stream:
                # AudioStream yields AudioFrameEvent objects, not AudioFrame directly
                if event is None:
                    break
                if isinstance(event, AudioFrameEvent):
                    frame = event.frame
                else:
                    frame = event

                pcm_data = frame.data.tobytes()
                if self.recorder:
                    try:
                        self.recorder.write_customer(pcm_data)
                    except Exception:
                        pass

        except Exception as e:
            logger.error(f"Audio frame read error: {e}", exc_info=True)

    async def _handle_audio_track(self, track):
        """Handle subscribed audio track - start streaming to AI service"""
        track_sid = getattr(track, "sid", None)
        logger.info(f"Handling audio track: {track_sid}")

        # Check if call is answered before proceeding
        if not self._is_call_answered(self.sip_participant):
            logger.info("Call not answered yet (still ringing), waiting for call to be answered...")
            # Don't send start event or stream audio to AI until call is answered
            return

        async with self._audio_track_lock:
            # Avoid duplicate handler runs for the same track.
            if self._handled_audio_track_sid == track_sid and self.audio_stream is not None:
                logger.info("Audio track already handled, skipping duplicate start: %s", track_sid)
                already_streaming = True
            else:
                already_streaming = False
                self._handled_audio_track_sid = track_sid
                self._sip_audio_track_sid = track_sid or self._sip_audio_track_sid

        if already_streaming:
            await self._ensure_ai_connected()
            await self._send_start_event_once(track_sid or "")
            return

        try:
            if self._ivr_mode_enabled:
                if not self.audio_source:
                    await self._setup_audio_output()
                # await self._play_ivr_prompt()
                return

            # Tell the bot the call has started before opening the caller
            # audio stream. The stream setup must not block the greeting.
            await self._ensure_ai_connected()
            await self._send_start_event_once(track_sid or "")

            if not self.audio_source:
                await self._setup_audio_output()

            logger.info("Waiting for audio packets...")

            self.audio_stream = AudioStream(
                track,
                sample_rate=int(self.sample_rate),
                num_channels=1,
            )

            logger.info("Audio stream started")

            if self._recording_enabled and not self._recording_started:
                self._schedule_recording_start()

            # Start caller audio streaming immediately after the start event so
            # user speech does not wait behind the bot greeting.
            await self._start_stt_streaming()

        except Exception as e:
            logger.error(f"Error in _handle_audio_track: {e}", exc_info=True)
            async with self._audio_track_lock:
                if self._handled_audio_track_sid == track_sid and self.audio_stream is None:
                    self._handled_audio_track_sid = None
            raise

    def _schedule_recording_start(self) -> None:
        if not self._recording_enabled or self._call_ending or self._recording_started:
            return
        if self._recording_start_task and not self._recording_start_task.done():
            return
        self._recording_start_task = asyncio.create_task(self._start_recording_with_retry())

    async def _start_recording_with_retry(self, max_attempts: int = 8, retry_delay_s: float = 1.0) -> None:
        if not self._recording_enabled:
            return

        last_exc: Optional[Exception] = None
        for attempt in range(1, max_attempts + 1):
            if self._call_ending or self._recording_started:
                return
            try:
                await self._start_recording()
                return
            except Exception as exc:
                last_exc = exc
                logger.warning(
                    "Failed to start LiveKit egress recording attempt=%s/%s call_sid=%s room=%s error=%s",
                    attempt,
                    max_attempts,
                    self.call_sid,
                    self.room_name,
                    exc,
                )
                self._log_event(
                    "recording_start_attempt_failed",
                    {
                        "call_sid": self.call_sid,
                        "room_name": self.room_name,
                        "attempt": attempt,
                        "max_attempts": max_attempts,
                        "error": str(exc),
                    },
                    source="adapter",
                    direction="internal",
                )
                if attempt < max_attempts:
                    await asyncio.sleep(retry_delay_s)

        if last_exc is not None:
            logger.error(
                "Unable to start LiveKit egress recording call_sid=%s room=%s after %s attempts: %s",
                self.call_sid,
                self.room_name,
                max_attempts,
                last_exc,
            )
            self._log_event(
                "recording_start_failed",
                {
                    "call_sid": self.call_sid,
                    "room_name": self.room_name,
                    "max_attempts": max_attempts,
                    "error": str(last_exc),
                },
                source="adapter",
                direction="internal",
            )

    def _apply_local_track_subscription_permissions(self, *, egress_identity: Optional[str] = None) -> None:
        return

    async def _ensure_mixed_track_published(self) -> None:
        return

    async def _start_customer_recording_capture(self, track: rtc.Track) -> None:
        return

    def _queue_bytes(self, q: "asyncio.Queue[bytes]", chunk: bytes) -> None:
        return

    async def _mixed_mixer_loop(self) -> None:
        return

    async def _start_recording(self) -> None:
        if not self._recording_enabled or self._recording_started or not self.room_name:
            return

        async with self._recording_start_lock:
            if not self._recording_enabled or self._recording_started or self._call_ending:
                return

            # servers.yaml recording.backend=python → local mixer (no LiveKit egress).
            if self._use_python_recording:
                if not self._recording_target_path:
                    raise RuntimeError("recording target path is not initialized")
                self._ensure_recording_path_permissions()
                Path(self._recording_target_path).parent.mkdir(parents=True, exist_ok=True)
                self._ensure_wav_recorder()
                self._recording_backend = "python"
                self._recording_started = True
                self._log_event(
                    "recording_start_requested",
                    {
                        "call_sid": self.call_sid,
                        "room_name": self.room_name,
                        "target_path": str(self._recording_target_path),
                        "backend": "python",
                    },
                    source="adapter",
                    direction="internal",
                )
                self._log_event(
                    "recording_started",
                    {
                        "call_sid": self.call_sid,
                        "room_name": self.room_name,
                        "backend": "python",
                        "target_path": str(self._recording_target_path),
                    },
                    source="adapter",
                    direction="internal",
                )
                logger.info(
                    "Started python local recording call_sid=%s path=%s",
                    self.call_sid,
                    self._recording_target_path,
                )
                return

            if not self.room or not self.room.isconnected():
                raise RuntimeError("room is not connected")
            if not self._recording_source_path or not self._recording_target_path:
                raise RuntimeError("recording paths are not initialized")

            self._log_event(
                "recording_start_requested",
                {
                    "call_sid": self.call_sid,
                    "room_name": self.room_name,
                    "source_path": str(self._recording_source_path),
                    "target_path": str(self._recording_target_path),
                },
                source="adapter",
                direction="internal",
            )

            self._ensure_recording_path_permissions()
            self._recording_source_path.parent.mkdir(parents=True, exist_ok=True)
            output = egress_proto.EncodedFileOutput(
                filepath=str(self._recording_source_path),
                file_type=egress_proto.EncodedFileType.OGG,
                disable_manifest=True,
            )
            req = egress_proto.RoomCompositeEgressRequest(
                room_name=self.room_name,
                audio_only=True,
                audio_mixing=egress_proto.AudioMixing.DEFAULT_MIXING,
                file=output,
            )
            self._recording_sdk_source_enabled = self._detect_sdk_room_composite_flag(req)
            api_url = (get_livekit_http_url() or self._get_livekit_http_url()).rstrip("/")
            async with api.LiveKitAPI(
                url=api_url,
                api_key=self.livekit_api_key,
                api_secret=self.livekit_api_secret,
            ) as lkapi:
                if not self._recording_sdk_source_enabled:
                    logger.warning(
                        "SDK room composite flag unavailable; trying Chrome room-composite then track fallback for call_sid=%s",
                        self.call_sid,
                    )
                    self._log_event(
                        "recording_sdk_source_not_exposed",
                        {
                            "call_sid": self.call_sid,
                            "room_name": self.room_name,
                        },
                        source="adapter",
                        direction="internal",
                    )
                    # Prefer Chrome room-composite EncodedFileOutput — track
                    # DirectFileOutput has been completing with empty dirs on this host.
                    try:
                        resp = await lkapi.egress.start_room_composite_egress(req)
                        self._recording_backend = "room_composite_chrome"
                        self._egress_id = resp.egress_id
                        self._egress_started = True
                        self._recording_started = True
                        self._remember_active_egress(resp.egress_id)
                        logger.info(
                            "Started Chrome room-composite recording call_sid=%s egress_id=%s path=%s",
                            self.call_sid,
                            resp.egress_id,
                            self._recording_source_path,
                        )
                        self._log_event(
                            "recording_started",
                            {
                                "call_sid": self.call_sid,
                                "room_name": self.room_name,
                                "backend": self._recording_backend,
                                "egress_id": resp.egress_id,
                                "source_path": str(self._recording_source_path),
                            },
                            source="adapter",
                            direction="internal",
                        )
                        return
                    except Exception as chrome_exc:
                        logger.warning(
                            "Chrome room-composite recording failed; falling back to track egress call_sid=%s error=%s",
                            self.call_sid,
                            chrome_exc,
                        )
                        self._log_event(
                            "recording_chrome_fallback_failed",
                            {
                                "call_sid": self.call_sid,
                                "room_name": self.room_name,
                                "error": str(chrome_exc),
                            },
                            source="adapter",
                            direction="internal",
                        )

                    started = await self._start_track_recording_fallback(lkapi)
                    if started <= 0:
                        raise RuntimeError("no audio tracks available for track egress fallback")
                    self._recording_backend = "track_direct_fallback"
                    self._recording_started = True
                    self._egress_started = True
                    self._log_event(
                        "recording_started",
                        {
                            "call_sid": self.call_sid,
                            "room_name": self.room_name,
                            "backend": self._recording_backend,
                            "track_egress_ids": dict(self._track_recording_egress_ids),
                        },
                        source="adapter",
                        direction="internal",
                    )
                    return

                resp = await lkapi.egress.start_room_composite_egress(req)

            self._recording_backend = "room_composite"
            self._egress_id = resp.egress_id
            self._egress_started = True
            self._recording_started = True
            self._remember_active_egress(resp.egress_id)
            logger.info(
                "Started LiveKit room composite recording call_sid=%s room=%s egress_id=%s source=%s target=%s sdk_source=%s",
                self.call_sid,
                self.room_name,
                resp.egress_id,
                self._recording_source_path,
                self._recording_target_path,
                self._recording_sdk_source_enabled,
            )
            self._log_event(
                "recording_started",
                {
                    "call_sid": self.call_sid,
                    "room_name": self.room_name,
                    "egress_id": resp.egress_id,
                    "source_path": str(self._recording_source_path),
                    "target_path": str(self._recording_target_path),
                    "sdk_source_enabled": self._recording_sdk_source_enabled,
                    "backend": self._recording_backend,
                },
                source="adapter",
                direction="internal",
            )

    async def _stop_recording(self, reason: str = "call_end") -> None:
        if not self._recording_enabled:
            return

        async with self._recording_stop_lock:
            if self._recording_start_task and not self._recording_start_task.done():
                self._recording_start_task.cancel()
            egress_ids: List[str] = []
            room_egress_id = self._pop_active_egress()
            if room_egress_id:
                egress_ids.append(room_egress_id)
            egress_ids.extend(
                egress_id
                for egress_id in self._track_recording_egress_ids.values()
                if egress_id
            )
            # preserve order, remove duplicates
            egress_ids = list(dict.fromkeys(egress_ids))
            self._track_recording_egress_ids.clear()
            self._egress_id = None
            self._recording_started = False
            self._egress_started = False

        if not egress_ids:
            # Python local mixer path — no LiveKit egress to stop.
            if self._use_python_recording or self._recording_backend == "python":
                self._log_event(
                    "recording_stop_requested",
                    {
                        "call_sid": self.call_sid,
                        "egress_ids": [],
                        "reason": reason,
                        "backend": "python",
                    },
                    source="adapter",
                    direction="internal",
                )
                await self._finalize_python_recording()
                self._log_event(
                    "recording_stopped",
                    {
                        "call_sid": self.call_sid,
                        "egress_ids": [],
                        "reason": reason,
                        "backend": "python",
                    },
                    source="adapter",
                    direction="internal",
                )
            return

        self._log_event(
            "recording_stop_requested",
            {
                "call_sid": self.call_sid,
                "egress_ids": egress_ids,
                "reason": reason,
                "backend": self._recording_backend,
            },
            source="adapter",
            direction="internal",
        )

        api_url = (get_livekit_http_url() or self._get_livekit_http_url()).rstrip("/")
        try:
            async with api.LiveKitAPI(
                url=api_url,
                api_key=self.livekit_api_key,
                api_secret=self.livekit_api_secret,
            ) as lkapi:
                for egress_id in egress_ids:
                    await lkapi.egress.stop_egress(egress_proto.StopEgressRequest(egress_id=egress_id))
            logger.info(
                "Stopped LiveKit recording call_sid=%s egress_ids=%s reason=%s backend=%s",
                self.call_sid,
                egress_ids,
                reason,
                self._recording_backend,
            )
            self._log_event(
                "recording_stopped",
                {
                    "call_sid": self.call_sid,
                    "egress_ids": egress_ids,
                    "reason": reason,
                    "backend": self._recording_backend,
                },
                source="adapter",
                direction="internal",
            )
        except Exception as exc:
            logger.warning(
                "Failed to stop LiveKit recording call_sid=%s egress_ids=%s reason=%s backend=%s error=%s",
                self.call_sid,
                egress_ids,
                reason,
                self._recording_backend,
                exc,
            )
            self._log_event(
                "recording_stop_failed",
                {
                    "call_sid": self.call_sid,
                    "egress_ids": egress_ids,
                    "reason": reason,
                    "backend": self._recording_backend,
                    "error": str(exc),
                },
                source="adapter",
                direction="internal",
            )
        finally:
            # Egress often finishes writing a moment after stop_egress returns.
            await self._wait_for_recording_sources(timeout_sec=12.0)
            # If files still missing, ask LiveKit where it wrote them and copy in.
            still_missing = not any(
                p and p.exists() and p.stat().st_size > 0
                for p in (self._track_recording_source_paths or {}).values()
            ) and not (
                self._recording_source_path
                and self._recording_source_path.exists()
                and self._recording_source_path.stat().st_size > 0
            )
            if still_missing and egress_ids:
                locations = await self._recover_egress_file_locations(egress_ids)
                if locations:
                    await asyncio.to_thread(self._copy_recovered_egress_files, locations)
                    await self._wait_for_recording_sources(timeout_sec=3.0)
            await self._finalize_recording_output()
            self._cleanup_egress_cache()

    async def _start_hls_monitor_egress(self) -> None:
        return

    async def _stop_hls_monitor_egress(self) -> None:
        self._hls_monitor_egress_id = None
        self._hls_monitor_dir = None
        self._hls_monitor_started = False

    def _read_wav_pcm16(self, wav_path: str) -> Tuple[Optional[bytes], Optional[int], Optional[int]]:
        try:
            if not wav_path or not Path(wav_path).exists():
                logger.warning(f"IVR wav not found: {wav_path}")
                return None, None, None
            if Path(wav_path).stat().st_size == 0:
                logger.warning(f"IVR wav is empty: {wav_path}")
                return None, None, None
            with wave.open(wav_path, "rb") as wf:
                sample_rate = wf.getframerate()
                channels = wf.getnchannels()
                sample_width = wf.getsampwidth()
                if sample_width != 2:
                    logger.warning(f"Unsupported wav sample width: {sample_width} bytes")
                    return None, None, None
                frames = wf.readframes(wf.getnframes())
                return frames, sample_rate, channels
        except Exception as e:
            logger.error(f"Failed to read IVR wav: {e}")
            return None, None, None

    def _get_cached_ivr_pcm48k(self, wav_path: str) -> Optional[bytes]:
        """
        Return IVR audio as 48kHz PCM16 mono, cached process-wide.
        Uses ffmpeg once per file path to resample with good quality, then applies headroom and fades.
        """
        if not wav_path:
            return None

        with _IVR_CACHE_LOCK:
            cached = _IVR_PCM48_CACHE.get(wav_path)
        if cached is not None:
            return cached

        try:
            if not Path(wav_path).exists() or Path(wav_path).stat().st_size == 0:
                return None

            # Decode/resample once using ffmpeg (better quality than the lightweight linear resampler).
            cmd = [
                "ffmpeg",
                "-hide_banner",
                "-loglevel",
                "error",
                "-i",
                wav_path,
                "-f",
                "s16le",
                "-acodec",
                "pcm_s16le",
                "-ac",
                "1",
                "-ar",
                "16000",
                "pipe:1",
            ]
            proc = subprocess.run(cmd, check=False, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            if proc.returncode != 0 or not proc.stdout:
                logger.warning(f"IVR preprocess failed: {proc.stderr.decode(errors='ignore').strip()}")
                return None

            pcm = proc.stdout
            # Apply headroom and short fades to reduce clipping/clicks.
            try:
                arr = np.frombuffer(pcm, dtype=np.int16).astype(np.float32)
                if arr.size:
                    peak = float(np.max(np.abs(arr))) if arr.size else 0.0
                    # 0.85 headroom; also clamp very hot prompts.
                    if peak > 0.0:
                        scale = min(1.0, (0.85 * 32767.0) / peak)
                        arr *= scale
                    fade_samples = int(0.01 * 16000)  # 10ms
                    if arr.size > 2 * fade_samples and fade_samples > 0:
                        fade_in = np.linspace(0.0, 1.0, fade_samples, endpoint=False, dtype=np.float32)
                        fade_out = np.linspace(1.0, 0.0, fade_samples, endpoint=False, dtype=np.float32)
                        arr[:fade_samples] *= fade_in
                        arr[-fade_samples:] *= fade_out
                    arr = np.clip(arr, -32768.0, 32767.0).astype(np.int16)
                    pcm = arr.tobytes()
            except Exception:
                pass

            with _IVR_CACHE_LOCK:
                _IVR_PCM48_CACHE[wav_path] = pcm
            return pcm
        except Exception as e:
            logger.warning(f"IVR preprocess error: {e}")
            return None

    def _convert_channels(self, audio_bytes: bytes, in_channels: int) -> bytes:
        if not audio_bytes or in_channels == self.num_channels:
            return audio_bytes
        try:
            pcm = np.frombuffer(audio_bytes, dtype=np.int16)
            pcm = pcm.reshape(-1, in_channels)
            if self.num_channels == 1 and in_channels > 1:
                mono = pcm.mean(axis=1).astype(np.int16)
                return mono.tobytes()
            if self.num_channels == 2 and in_channels == 1:
                stereo = np.repeat(pcm, 2, axis=1).astype(np.int16)
                return stereo.tobytes()
        except Exception:
            return audio_bytes
        return audio_bytes

    async def _play_ivr_prompt(self):
        if self._ivr_played:
            return
        self._ivr_played = True
        logger.info(f"IVR mode enabled. Playing IVR prompt: {self._ivr_wav_path}")

        if not self.audio_source:
            await self._setup_audio_output()

        # Preprocess IVR prompt once into 48kHz PCM to avoid clipping artifacts and per-call resampling overhead.
        cached_pcm48 = self._get_cached_ivr_pcm48k(self._ivr_wav_path)
        if cached_pcm48:
            await self._play_audio_to_livekit(cached_pcm48, {"sample_rate": 16000, "source": "ivr"})
            return

        # Fallback to python wav reader/resampler if ffmpeg isn't available.
        audio_bytes, sample_rate, channels = self._read_wav_pcm16(self._ivr_wav_path)
        if not audio_bytes or not sample_rate or not channels:
            return
        audio_bytes = self._convert_channels(audio_bytes, channels)
        await self._play_audio_to_livekit(audio_bytes, {"sample_rate": sample_rate, "source": "ivr"})
    
    async def validate_websocket_connection(self) -> Tuple[bool, Optional[str]]:
        """Validate WebSocket connection before starting call
        
        Returns:
            tuple: (success: bool, error_message: Optional[str])
        """
        logger.info(f"Validating WebSocket connection: {self.ai_websocket_url}")
        
        # Log validation attempt
        self._log_event("adapter_websocket_validation_attempt", {
            "ai_websocket_url": self.ai_websocket_url,
        }, source="adapter", direction="internal")
        
        try:
            # Parse custom parameters from URL
            self._custom_parameters = self._parse_custom_parameters(self.ai_websocket_url)
            
            # Try to connect with short timeout (reduced from 10s to 3s for faster API response)
            test_session = aiohttp.ClientSession()
            try:
                test_ws = await test_session.ws_connect(
                    self.ai_websocket_url,
                    headers=self.ai_websocket_headers or None,
                    timeout=aiohttp.ClientTimeout(total=3),  # Reduced timeout for faster validation
                )
                # Close test connection immediately
                await test_ws.close()
                await test_session.close()
                
                logger.info("WebSocket validation successful")
                self._log_event("adapter_websocket_validation_success", {
                    "ai_websocket_url": self.ai_websocket_url,
                }, source="adapter", direction="internal")
                
                return True, None
                
            except Exception as connect_error:
                await test_session.close()
                error_msg = f"WebSocket connection failed: {str(connect_error)}"
                logger.error(error_msg)
                
                # Log validation failure in call log file
                self._log_event("adapter_websocket_validation_failed", {
                    "ai_websocket_url": self.ai_websocket_url,
                    "error": str(connect_error),
                    "error_type": type(connect_error).__name__,
                    "message": "WebSocket URL is not reachable. Call will not be initiated.",
                }, source="adapter", direction="internal")
                
                return False, error_msg
                
        except Exception as e:
            error_msg = f"WebSocket validation error: {str(e)}"
            logger.error(error_msg)
            
            # Log validation error in call log file
            self._log_event("adapter_websocket_validation_error", {
                "ai_websocket_url": self.ai_websocket_url,
                "error": str(e),
                "error_type": type(e).__name__,
                "message": "WebSocket URL validation failed. Call will not be initiated.",
            }, source="adapter", direction="internal")
            
            return False, error_msg
    
    async def connect_to_ai_service(self):
        """Establish WebSocket connection to AI service"""
        logger.info(f"Connecting to AI WebSocket: {self.ai_websocket_url}")
        
        # Log connection attempt
        self._log_event("adapter_ai_connection_attempt", {
            "ai_websocket_url": self.ai_websocket_url,
        }, source="adapter", direction="internal")
        
        try:
            # Parse custom parameters from URL
            self._custom_parameters = self._parse_custom_parameters(self.ai_websocket_url)
            logger.info(f"Custom parameters: {self._custom_parameters}")

            # Apply bot-specific protocol + encoding overrides.
            self._apply_bot_profile_from_params()
            self._log_event(
                "adapter_bot_profile_applied",
                {
                    "protocol_mode": self.protocol_mode,
                    "caller_to_bot_encoding": self.audio_encoding,
                    "bot_to_caller_encoding": self.bot_audio_encoding,
                    "caller_to_bot_sample_rate": self.sample_rate,
                    "bot_to_caller_sample_rate": self.bot_audio_sample_rate,
                },
                source="adapter",
                direction="internal",
            )
            
            # Log parsed parameters
            self._log_event("adapter_custom_parameters_parsed", {
                "custom_parameters": self._custom_parameters,
                "original_url": self.ai_websocket_url,
            }, source="adapter", direction="internal")
            
            self.ai_ws_session = aiohttp.ClientSession()
            self.ai_ws = await self.ai_ws_session.ws_connect(
                self.ai_websocket_url,
                headers=self.ai_websocket_headers or None,
                timeout=aiohttp.ClientTimeout(total=30),
            )
            
            self.is_connected = True
            logger.info("Connected to AI WebSocket")
            
            # Log successful connection
            self._log_event("adapter_ai_connected", {
                "status": "success",
            }, source="adapter", direction="internal")
            
            # Send connected event immediately
            await self._send_connected_event()
            # Start is what makes the bot speak. Send it as soon as the socket
            # is up on an answered call, without waiting for the caller audio stream.
            if self._is_call_answered(self.sip_participant):
                await self._send_start_event_once(self._sip_audio_track_sid or "")

            # Start receiving TTS audio from AI service
            self._tts_task = asyncio.create_task(self._receive_tts_from_ai())
            
        except Exception as e:
            logger.error(f"Failed to connect to AI WebSocket: {e}")
            self.is_connected = False
            
            # Log connection failure
            self._log_event("adapter_ai_connection_failed", {
                "error": str(e),
                "error_type": type(e).__name__,
            }, source="adapter", direction="internal")
            
            # Send websocket-failed webhook
            await self._send_webhook(
                "websocket-failed",
                error_code="WEBSOCKET_CONNECTION_FAILED",
                error_message=str(e),
                reason="ai_websocket_connection_failed"
            )
            
            raise
        finally:
            if self._ai_connect_task is asyncio.current_task():
                self._ai_connect_task = None

    async def _ensure_ai_connected(self):
        """Reuse or await the in-flight AI websocket connect task."""
        if self.is_connected and self.ai_ws and not self.ai_ws.closed:
            logger.info("AI WebSocket already connected")
            return
        if self._ai_connect_task:
            logger.info("Awaiting existing AI WebSocket connection task...")
            await self._ai_connect_task
            return
        logger.info("Connecting to AI WebSocket...")
        self._ai_connect_task = asyncio.create_task(self.connect_to_ai_service())
        await self._ai_connect_task
    
    async def _send_connected_event(self):
        """Send connected event"""
        if self.protocol_mode == "convox":
            message = {
                "event": "connected",
                "protocol": "Call",
                "version": "1.0",
                "timestamp": datetime.utcnow().isoformat(),
            }
        else:
            message = {"event": "connected"}
        
        # Log in the new format matching the provided log structure
        log_entry = {
            "direction": "sent",
            "destination": "AI bot",
            "payload": message,
            "timestamp": datetime.utcnow().isoformat()
        }
        
        if self.log_format == "json":
            self.call_logger.info(json.dumps(log_entry))
        else:
            self.call_logger.info(f"Connected event sent: {json.dumps(log_entry, indent=2)}")
        
        await self._send_ai_message(message)
        logger.info("Sent connected event")
    
    async def _send_start_event_once(self, track_sid: str = "") -> None:
        """Send the bot start event once per call.

        The greeting is queued only after start. Caller-audio setup must not
        gate this, or an answered call stays silent.
        """
        if self._start_event_sent or self._call_ending:
            return
        async with self._start_event_lock:
            if self._start_event_sent or self._call_ending:
                return
            if not self.is_connected or not self.ai_ws or getattr(self.ai_ws, "closed", True):
                return
            if not self._is_call_answered(self.sip_participant):
                return
            logger.info("Sending start event to AI...")
            await self._send_start_event(track_sid or self._sip_audio_track_sid or "")
            self._start_event_sent = True

    async def _send_start_event(self, track_sid: str):
        """Send start event (Exotel format)"""
        if not self._stream_sid:
            self._stream_sid = self._generate_stream_sid()
        
        # Build custom_parameters: merge URL params, API custom_field, and add call_sid and sample_rate
        custom_params = dict(self._custom_parameters)
        # Add all custom_field from API request
        if self.custom_field:
            for key, value in self.custom_field.items():
                custom_params[key] = value
        # Ensure these fields exist
        if "platform_agent_id" not in custom_params:
            custom_params["platform_agent_id"] = ""
        if "public_key" not in custom_params:
            custom_params["public_key"] = ""
        custom_params["call_sid"] = self.call_sid
        custom_params["sample_rate"] = self.sample_rate
        
        if self.protocol_mode == "convox":
            # Convox/Twilio-style keys for voicebot.py compatibility (matches Incoming/convox_ws_bridge.py).
            media_fmt = {
                "encoding": self.audio_encoding,
                "sampleRate": int(self.sample_rate),
                "channels": int(self.num_channels),
            }
            message = {
                "event": "start",
                "sequenceNumber": str(self._next_sequence_number()),
                "streamSid": self._stream_sid,
                "start": {
                    "streamSid": self._stream_sid,
                    "callSid": self._call_info.get("call_sid", ""),
                    "accountSid": self.account_sid,
                    "roomName": self.room_name,
                    "from": self._call_info.get("from", ""),
                    "to": self._call_info.get("to", ""),
                    "mediaFormat": media_fmt,
                    "customParameters": custom_params,
                    "timestamp": datetime.utcnow().isoformat(),
                },
                "call_type":"OUTGOING"
            }
            # Optionally include Exotel/snake_case keys too (requested schema).
            if self._also_send_exotel_keys:
                message["sequence_number"] = int(self._sequence_number)
                message["stream_sid"] = self._stream_sid
                message["client_id"] = self.account_sid
                start_obj = message.get("start", {})
                start_obj["stream_sid"] = self._stream_sid
                start_obj["call_sid"] = self._call_info.get("call_sid", "")
                start_obj["account_sid"] = self.account_sid
                start_obj["custom_parameters"] = custom_params
                start_obj["media_format"] = {
                    "encoding": "audio/x-l16",
                    "sample_rate": int(self.sample_rate),
                }
                message["start"] = start_obj
        else:
            media_format = {
                "encoding": "audio/x-l16",
                "sample_rate": self.sample_rate,  # Number, not string
            }
            message = {
                "event": "start",
                "sequence_number": self._next_sequence_number(),
                "stream_sid": self._stream_sid,
                "start": {
                    "stream_sid": self._stream_sid,
                    "call_sid": self._call_info.get("call_sid", ""),
                    "account_sid": self.account_sid,
                    "from": self._call_info.get("from", ""),
                    "to": self._call_info.get("to", ""),
                    "custom_parameters": custom_params,
                    "media_format": media_format,
                },
                "call_type":"OUTGOING"
            }
        
        # Log in the new format matching the provided log structure
        log_entry = {
            "direction": "sent",
            "destination": "AI bot",
            "payload": message,
            "timestamp": datetime.utcnow().isoformat()
        }
        
        if self.log_format == "json":
            self.call_logger.info(json.dumps(log_entry))
        else:
            self.call_logger.info(f"Start event sent: {json.dumps(log_entry, indent=2)}")
        
        await self._send_ai_message(message)
        logger.info(f"Sent start event: stream_sid={self._stream_sid}, room={self.room_name}, call_sid={self._call_info.get('call_sid', '')}")
    
    async def _send_stop_event(self, reason: str = "callended"):
        """Send stop event"""
        if not self._stream_sid:
            return  # Never started

        if self.protocol_mode == "convox":
            message = {
                "event": "stop",
                "streamSid": self._stream_sid,
                "stop": {
                    "callSid": self._call_info.get("call_sid", ""),
                    "reason": reason,
                    "timestamp": datetime.utcnow().isoformat(),
                },
            }
        else:
            message = {
                "event": "stop",
                "sequence_number": self._next_sequence_number(),
                "stream_sid": self._stream_sid,
                "stop": {
                    "call_sid": self._call_info.get("call_sid", ""),
                    "reason": reason,
                },
                "client_id": self.account_sid,
            }
        
        # Log before sending
        self._log_event("ai_stop_sent", {
            "message": message,
            "reason": reason,
        }, source="ai", direction="sent", from_service="adapter", to_service="ai")
        
        # Send directly — bypass _send_ai_message which skips when _call_ending is set.
        if not self.ai_ws or self.ai_ws.closed:
            logger.info("WebSocket already closed, skipping stop event")
            return
        try:
            await self.ai_ws.send_str(json.dumps(message))
            logger.info(f"Sent stop event: reason={reason}")
        except Exception as e:
            logger.warning(f"Error sending stop event: {e}")
    
    async def _stream_audio_to_ai(self):
        """Stream audio from LiveKit to AI WebSocket (STT)"""
        logger.info("Starting audio stream to AI service (STT)")
        # Preserve resampler state across frames to avoid artifacts at boundaries.
        rate_state = None
        rec_rate_state = None
        # Buffer caller PCM and emit steady 20ms frames, matching the working incoming bridge.
        pcm_frame_bytes = int(self.sample_rate * 0.02) * 2
        audio_buffer = b""
        
        try:
            async for event in self.audio_stream:
                # Stop streaming if call is ending, WebSocket closed, or not connected
                if self._call_ending or not self.is_connected or not self.ai_ws or (self.ai_ws and self.ai_ws.closed):
                    logger.debug("Stopping audio stream: call ending or WebSocket closed")
                    break
                
                # AudioStream yields AudioFrameEvent objects, not AudioFrame directly
                if event is None:  # EOS (End of Stream)
                    break
                
                # Extract AudioFrame from AudioFrameEvent
                if isinstance(event, AudioFrameEvent):
                    frame = event.frame
                else:
                    # Fallback: assume it's already an AudioFrame
                    frame = event
                
                original_rate = int(getattr(frame, "sample_rate", self.sample_rate) or self.sample_rate)
                original_channels = int(getattr(frame, "num_channels", self.num_channels) or self.num_channels)

                original_bytes = frame.data.tobytes()

                # Normalize for bot: mono PCM16 at self.sample_rate (must match start.media_format.sample_rate).
                src_rate = original_rate
                src_channels = original_channels
                audio_bytes = original_bytes
                if original_channels > 1:
                    try:
                        audio_bytes = audioop.tomono(audio_bytes, 2, 0.5, 0.5)
                        src_channels = 1
                    except Exception:
                        pass

                if src_rate != self.sample_rate and audio_bytes:
                    try:
                        audio_bytes, rate_state = audioop.ratecv(
                            audio_bytes,
                            2,
                            src_channels,
                            int(src_rate),
                            int(self.sample_rate),
                            rate_state,
                        )
                        src_rate = int(self.sample_rate)
                    except Exception as exc:
                        logger.debug("Audio resample for bot failed: %s", exc)
                audio_size_bytes = len(audio_bytes)

                if self._python_mixer:
                    await self._record_pcm(
                        audio_bytes, direction="caller", sample_rate=int(self.sample_rate)
                    )
                elif self.recorder:
                    try:
                        # Recorder is 48kHz PCM16; resample from the original track rate if needed.
                        customer_bytes = original_bytes
                        if original_channels > 1:
                            try:
                                customer_bytes = audioop.tomono(customer_bytes, 2, 0.5, 0.5)
                            except Exception:
                                pass
                        if original_rate != self.recorder.sample_rate and customer_bytes:
                            try:
                                customer_bytes, rec_rate_state = audioop.ratecv(
                                    customer_bytes,
                                    2,
                                    1,
                                    int(original_rate),
                                    int(self.recorder.sample_rate),
                                    rec_rate_state,
                                )
                            except Exception:
                                customer_bytes = original_bytes
                        self.recorder.write_customer(customer_bytes)
                    except Exception as exc:
                        logger.warning("WAV recorder write failed: %s", exc)

                # Throttle per-chunk audio logs (every ~1s) — full dumps flood journalctl.
                self._media_log_counter += 1
                log_this_chunk = (self._media_log_counter % 50 == 0)
                if log_this_chunk:
                    received_log_entry = {
                        "direction": "received",
                        "source": "adapter",
                        "payload": f"<binary audio chunk: {audio_size_bytes} bytes>",
                        "timestamp": datetime.utcnow().isoformat(),
                        "chunk": self._media_log_counter,
                    }
                    if self.log_format == "json":
                        self.call_logger.info(json.dumps(received_log_entry))
                    else:
                        self.call_logger.info(f"Audio received: {json.dumps(received_log_entry, indent=2)}")

                if not audio_bytes:
                    continue

                # Boost quiet SIP audio before sending to STT.
                try:
                    pcm_rms = audioop.rms(audio_bytes, 2)
                    if pcm_rms >= 50:
                        target_rms = 6500
                        if pcm_rms < target_rms:
                            gain = min(20.0, target_rms / max(pcm_rms, 1))
                            audio_bytes = audioop.mul(audio_bytes, 2, gain)
                except Exception:
                    pass

                audio_buffer += audio_bytes

                while len(audio_buffer) >= pcm_frame_bytes:
                    frame_bytes = audio_buffer[:pcm_frame_bytes]
                    audio_buffer = audio_buffer[pcm_frame_bytes:]

                    # Encode for the bot (mulaw/alaw/linear16), then base64.
                    payload_bytes = frame_bytes
                    if self.protocol_mode == "convox":
                        # Convox/Twilio-style bots often expect G711 (mulaw/alaw) at 8kHz.
                        if self.audio_encoding == "mulaw":
                            payload_bytes = audioop.lin2ulaw(frame_bytes, 2)
                        elif self.audio_encoding == "alaw":
                            payload_bytes = audioop.lin2alaw(frame_bytes, 2)
                    audio_b64 = base64.b64encode(payload_bytes).decode("utf-8")

                    # Double-check WebSocket is still open before sending
                    if self._call_ending or not self.ai_ws or self.ai_ws.closed:
                        logger.debug("Stopping audio stream: call ending or WebSocket closed")
                        break

                    # Increment chunk number
                    self._chunk_number += 1

                    # Generate timestamp in milliseconds
                    self._media_timestamp += 20
                    timestamp_ms = str(self._media_timestamp)

                    if self.protocol_mode == "convox":
                        media_message = {
                            "event": "media",
                            "sequenceNumber": str(self._next_sequence_number()),
                            "streamSid": self._stream_sid,
                            "media": {
                                "chunk": self._chunk_number,
                                "timestamp": timestamp_ms,
                                "payload": audio_b64,
                            },
                        }
                        if self._also_send_exotel_keys:
                            media_message["sequence_number"] = int(self._sequence_number)
                            media_message["stream_sid"] = self._stream_sid
                            media_message["client_id"] = self.account_sid
                    else:
                        # Exotel/sigma format
                        media_message = {
                            "event": "media",
                            "sequence_number": self._next_sequence_number(),
                            "stream_sid": self._stream_sid,
                            "media": {
                                "chunk": self._chunk_number,
                                "timestamp": timestamp_ms,
                                "payload": audio_b64,
                            }
                        }

                    # Throttle AI-bound media logs; include payload summary only.
                    if self._chunk_number % 50 == 0:
                        log_entry = {
                            "direction": "sent",
                            "destination": "AI bot",
                            "payload": {
                                "event": "media",
                                "sequenceNumber": media_message.get("sequenceNumber")
                                or media_message.get("sequence_number"),
                                "streamSid": media_message.get("streamSid")
                                or media_message.get("stream_sid"),
                                "media": {
                                    "chunk": self._chunk_number,
                                    "timestamp": timestamp_ms,
                                    "payload_bytes": len(payload_bytes),
                                },
                            },
                            "timestamp": datetime.utcnow().isoformat(),
                        }
                        if self.log_format == "json":
                            self.call_logger.info(json.dumps(log_entry))
                        else:
                            self.call_logger.info(f"Media event sent: {json.dumps(log_entry, indent=2)}")

                    await self._send_ai_message(media_message)
        except asyncio.CancelledError:
            logger.info("Audio streaming task cancelled")
        except Exception as e:
            logger.error(f"Error streaming audio to AI: {e}")
        finally:
            self.is_streaming = False
    
    async def _start_stt_streaming(self):
        """Start STT streaming after bot greeting is received"""
        if self.is_streaming:
            logger.info("STT streaming already started")
            return
        
        if not self.audio_stream:
            logger.warning("No audio stream available to start STT")
            return
        
        try:
            self.is_streaming = True
            self._chunk_number = 0  # Reset chunk counter for new stream
            logger.info("Starting STT audio streaming to AI service...")
            self._audio_task = asyncio.create_task(self._stream_audio_to_ai())
        except Exception as e:
            logger.error(f"Error starting STT streaming: {e}", exc_info=True)
            self.is_streaming = False
    
    async def _receive_tts_from_ai(self):
        """Receive TTS audio from AI WebSocket and play in LiveKit"""
        logger.info(f"Starting TTS receiver from AI service (stream_sid: {self._stream_sid}, room: {self.room_name})")
        
        try:
            # Setup audio output track for TTS
            await self._setup_audio_output()
            
            async for msg in self.ai_ws:
                if msg.type == aiohttp.WSMsgType.TEXT:
                    try:
                        data = json.loads(msg.data)
                        # Validate stream_sid before processing (early check)
                        incoming_stream_sid = data.get("stream_sid") or data.get("streamSid")
                        if self._stream_sid:
                            if incoming_stream_sid:
                                if incoming_stream_sid != self._stream_sid:
                                    logger.debug(
                                        f"Received message for different stream_sid: {incoming_stream_sid} "
                                        f"(this session: {self._stream_sid}, room: {self.room_name}), ignoring"
                                    )
                                    continue
                            else:
                                logger.warning(
                                    f"AI service sent message without stream_sid (this session: {self._stream_sid}, room: {self.room_name}). "
                                    f"Processing anyway but this may cause issues with multiple concurrent calls."
                                )
                        logger.debug(f"Received AI message: {data}")
                        await self._handle_ai_message(data)
                    except json.JSONDecodeError as e:
                        logger.error(f"Failed to parse AI message: {e}")
                        continue
                elif msg.type == aiohttp.WSMsgType.BINARY:
                    await self._handle_ai_audio_binary(msg.data)
                elif msg.type in (aiohttp.WSMsgType.CLOSE, aiohttp.WSMsgType.CLOSED):
                    logger.info("AI WebSocket closed")
                    break
                elif msg.type == aiohttp.WSMsgType.ERROR:
                    logger.error(f"AI WebSocket error: {msg.data}")
                    break
                    
        except asyncio.CancelledError:
            logger.info("TTS receiver task cancelled")
        except Exception as e:
            logger.error(f"Error receiving TTS from AI: {e}")
        finally:
            await self._cleanup_audio_output()
    
    async def _handle_ai_message(self, data: Dict[str, Any]):
        """Handle message from AI WebSocket"""
        event_type = data.get("event", "")
        logger.info(f"Handling AI message - event_type: '{event_type}', data keys: {list(data.keys())}")
        
        # Validate stream_sid matches this session (for session isolation)
        incoming_stream_sid = data.get("stream_sid") or data.get("streamSid")
        if self._stream_sid:
            if incoming_stream_sid:
                if incoming_stream_sid != self._stream_sid:
                    logger.warning(
                        f"Ignoring message for different stream_sid: {incoming_stream_sid} "
                        f"(expected: {self._stream_sid}, room: {self.room_name})"
                    )
                    self._log_event("ai_message_rejected_wrong_stream", {
                        "event_type": event_type,
                        "incoming_stream_sid": incoming_stream_sid,
                        "expected_stream_sid": self._stream_sid,
                        "room_name": self.room_name,
                    }, source="adapter", direction="internal")
                    return
            else:
                logger.warning(
                    f"AI service sent message without stream_sid (expected: {self._stream_sid}, room: {self.room_name}). "
                    f"Processing anyway but this may cause issues with multiple concurrent calls."
                )
        
        # Log received message from AI
        log_data = {k: v for k, v in data.items() if k != "media"}  # Exclude media payload
        if "media" in data:
            media_data = data.get("media", {})
            log_data["media_info"] = {
                "has_payload": bool(media_data.get("payload")),
                "payload_size": len(media_data.get("payload", "")),
            }
        
        self._log_event(f"ai_message_received", {
            "event_type": event_type,
            "message": log_data,
            "stream_sid": incoming_stream_sid,
        }, source="ai", direction="received", from_service="ai", to_service="adapter")
        
        if event_type == "media":
            # TTS audio data (base64 encoded)
            media_data = data.get("media", {})
            audio_b64 = media_data.get("payload", "")
            if audio_b64:
                raw_bytes = base64.b64decode(audio_b64)
                audio_bytes = raw_bytes
                in_sr = None

                # Convox/Twilio-style bots often send mulaw/alaw at 8kHz.
                if self.protocol_mode == "convox":
                    if self.bot_audio_encoding == "mulaw":
                        audio_bytes = audioop.ulaw2lin(raw_bytes, 2)
                    elif self.bot_audio_encoding == "alaw":
                        audio_bytes = audioop.alaw2lin(raw_bytes, 2)
                    in_sr = int(self.bot_audio_sample_rate or 8000)
                else:
                    # Exotel/sigma: assume PCM16 at adapter sample_rate unless a sample_rate is provided.
                    in_sr = int(data.get("sample_rate") or self.sample_rate or 16000)

                # Drop odd trailing byte so PCM16 framing never desyncs (scratch audio).
                if audio_bytes and (len(audio_bytes) % 2):
                    audio_bytes = audio_bytes[:-1]

                await self._play_audio_to_livekit(
                    audio_bytes, {"sample_rate": in_sr, "source": "bot_tts"}
                )
                
                # Mark the first bot greeting, but do not delay caller STT on it.
                if not self.greeting_received:
                    self.greeting_received = True
                    logger.info(
                        "Bot greeting received encoding=%s in_sr=%s out_sr=%s bytes=%s",
                        self.bot_audio_encoding,
                        in_sr,
                        self._output_sample_rate,
                        len(raw_bytes),
                    )
                    
                    # Log bot greeting (if we have TTS text, we could extract it, but for now just note it)
                    # Note: TTS text is not available in media events, only audio
        elif event_type == "transcript" or event_type == "text" or event_type == "stt_result":
            # AI service sends transcript/text from customer speech
            # Adapter detects end phrases and ends call if detected
            logger.info(f"Received transcript event: {data}")
            transcript = data.get("text", data.get("transcript", data.get("result", "")))
            logger.info(f"Extracted transcript text: '{transcript}'")
            if transcript:
                logger.info(f"Logging user transcript: '{transcript}'")
                # Log user transcript
                await self._log_transcript("user", transcript)
                await self._check_for_end_phrases(transcript)
            else:
                logger.warning(f"Transcript event received but no transcript text found in data: {data}")
        elif event_type == "message" or event_type == "response":
            # AI service sends bot response text (if available)
            logger.info(f"Received message/response event: {data}")
            bot_text = data.get("text", data.get("message", data.get("response", "")))
            logger.info(f"Extracted bot text: '{bot_text}'")
            if bot_text:
                logger.info(f"Logging bot transcript: '{bot_text}'")
                await self._log_transcript("bot", bot_text)
            else:
                logger.warning(f"Message/response event received but no bot text found in data: {data}")
        elif event_type == "stop":
            # AI service sends stop event - adapter hangs up SIP call
            # Do NOT send stop back to AI (they already sent it)
            if self._call_ending:
                logger.debug("Call end already in progress, ignoring AI stop request")
                return
            stop_data = data.get("stop", {})
            reason = stop_data.get("reason", "conversation_ended")
            logger.info(f"AI service sent stop event with reason: {reason}")
            self._report_hangup_cause = self._party_hangup_cause(reason, source="bot") or "bot_requested_stop"
            await self._persist_party_hangup(self._report_hangup_cause)
            # Hang up the SIP call (don't send stop back to AI)
            await self._end_call(reason, send_stop_to_ai=False)
        elif event_type == "clear":
            # ConvoxBridge-compatible: bot wants to clear/interrupt queued audio.
            # Best-effort: drop buffered PCM48 and let playback resume on next media.
            if hasattr(self, "_tts_pcm48_buffer"):
                self._tts_pcm48_buffer = b""
            self._log_event(
                "ai_clear_received",
                {"stream_sid": incoming_stream_sid},
                source="ai",
                direction="received",
                from_service="ai",
                to_service="adapter",
            )
        elif event_type == "mark":
            # Optional event; bots may echo marks. No action needed besides logging.
            mark_name = (data.get("mark") or {}).get("name", "")
            self._log_event(
                "ai_mark_received",
                {"name": mark_name, "stream_sid": incoming_stream_sid},
                source="ai",
                direction="received",
                from_service="ai",
                to_service="adapter",
            )
        elif event_type == "transfer":
            # ConvoxBridge-compatible: bot wants to transfer the call.
            transfer_data = data.get("transfer") or {}
            target = (
                transfer_data.get("to")
                or transfer_data.get("target")
                or data.get("target_number")
                or data.get("target")
                or data.get("to")
                or ""
            )
            reason = (
                transfer_data.get("reason")
                or data.get("reason")
                or data.get("message")
                or "bot_transfer"
            )
            self._log_event(
                "ai_transfer_received",
                {"target": target, "reason": reason, "stream_sid": incoming_stream_sid},
                source="ai",
                direction="received",
                from_service="ai",
                to_service="adapter",
            )
            self._is_transfer = bool(target)
            self._transfer_to = target or None
            asyncio.create_task(self._stop_recording("transfer"))
            if self.call_sid and self._is_transfer and self._transfer_to:
                try:
                    from repositories.db_helper import update_call_transfer_fields_async
                    asyncio.create_task(
                        update_call_transfer_fields_async(
                            self.call_sid,
                            self._transfer_to,
                            True,
                        )
                    )
                except Exception:
                    logger.warning(
                        f"Failed to enqueue transfer field update for call_sid={self.call_sid}",
                        exc_info=True,
                    )
            if self.event_callback:
                try:
                    self.event_callback("transfer", {"to": target, "reason": reason, "call_sid": self.call_sid})
                except Exception:
                    pass
        elif event_type == "error":
            logger.error(f"AI service error: {data.get('message', 'Unknown error')}")
        else:
            logger.info(f"Received unhandled AI message event_type: '{event_type}', full data: {data}")
    
    async def _handle_ai_audio_binary(self, audio_bytes: bytes):
        """Handle binary audio data from AI WebSocket"""
        await self._play_audio_to_livekit(audio_bytes)
    
    async def _setup_audio_output(self):
        """Setup audio output track for TTS playback in LiveKit"""
        logger.info("Setting up audio output track for TTS")

        async with self._audio_output_lock:
            if (
                self.audio_source
                and self.audio_publication
                and getattr(self.audio_publication, "sid", None)
                and self._audio_source_rate == self._output_sample_rate
            ):
                return
            if not self.room or not self.room.isconnected() or self._cleanup_done or self._call_ending:
                logger.debug("Skipping audio output setup: room disconnected or cleanup in progress")
                return

            if self.audio_source and self._audio_source_rate != self._output_sample_rate:
                logger.info(
                    "Recreating TTS track sample_rate %s -> %s",
                    self._audio_source_rate,
                    self._output_sample_rate,
                )
                try:
                    if self.audio_publication and self.room.isconnected():
                        await self.room.local_participant.unpublish_track(
                            self.audio_publication.sid
                        )
                except Exception:
                    pass
                try:
                    await self.audio_source.aclose()
                except Exception:
                    pass
                self.audio_source = None
                self.audio_track = None
                self.audio_publication = None
                self._resample_state = None
                self._tts_buffer = b""

            try:
                self.audio_source = AudioSource(self._output_sample_rate, self.num_channels)
                self._audio_source_rate = self._output_sample_rate
                self.audio_track = LocalAudioTrack.create_audio_track(
                    "exotel-tts-output",
                    self.audio_source
                )
                self.audio_publication = await self.room.local_participant.publish_track(
                    self.audio_track
                )
                logger.info("Audio output track published")
                self._tts_audio_track_sid = getattr(self.audio_publication, "sid", None) or self._tts_audio_track_sid
                self._log_event(
                    "tts_track_published",
                    {
                        "track_name": "exotel-tts-output",
                        "output_sample_rate": self._output_sample_rate,
                        "num_channels": self.num_channels,
                        "publication_sid": getattr(self.audio_publication, "sid", None),
                    },
                    source="adapter",
                    direction="internal",
                )
                if self._recording_enabled and self._recording_backend == "track_direct_fallback":
                    asyncio.create_task(self._sync_track_recording_fallback())
            except Exception as e:
                logger.error(f"Failed to setup audio output: {e}")
                raise


    def _upsample_pcm16(self, audio_bytes: bytes, in_rate: int, out_rate: int) -> bytes:
        """
        Upsample PCM16 mono/stereo audio to out_rate.
        This is a lightweight resampler (linear interpolation). Good enough for voice prompts.
        """
        if not audio_bytes or in_rate <= 0 or out_rate <= 0 or in_rate == out_rate:
            return audio_bytes
        if self.num_channels not in (1, 2):
            # Only support 1-2ch; otherwise return as-is.
            return audio_bytes

        # Interpret bytes as int16 samples
        pcm = np.frombuffer(audio_bytes, dtype=np.int16)
        if pcm.size == 0:
            return audio_bytes

        # Reshape for channels
        try:
            pcm = pcm.reshape(-1, self.num_channels)
        except Exception:
            return audio_bytes

        in_len = pcm.shape[0]
        out_len = int(in_len * (out_rate / in_rate))
        if out_len <= 1:
            return audio_bytes

        x_old = np.linspace(0.0, 1.0, num=in_len, endpoint=False, dtype=np.float32)
        x_new = np.linspace(0.0, 1.0, num=out_len, endpoint=False, dtype=np.float32)

        # Interpolate each channel
        out = np.empty((out_len, self.num_channels), dtype=np.int16)
        for ch in range(self.num_channels):
            y = pcm[:, ch].astype(np.float32)
            y_new = np.interp(x_new, x_old, y).astype(np.int16)
            out[:, ch] = y_new

        return out.tobytes()

    async def _cleanup_audio_output(self):
        """Cleanup audio output resources"""
        try:
            # Drop any buffered bot audio to avoid leaking memory across calls.
            if hasattr(self, "_tts_pcm48_buffer"):
                self._tts_pcm48_buffer = b""

            # Unpublish track if it exists and room is connected
            if self.audio_publication and self.room and self.room.isconnected():
                # Check if publication still exists in local participant
                if self.audio_publication.sid in self.room.local_participant.track_publications:
                    try:
                        await self.room.local_participant.unpublish_track(self.audio_publication.sid)
                        logger.debug("Unpublished audio track")
                    except Exception as e:
                        # Track might already be unpublished, ignore
                        logger.debug(f"Track already unpublished or error: {e}")
                else:
                    logger.debug("Track publication not found, already unpublished")
            
            # Close audio source (this stops the track automatically)
            if self.audio_source:
                try:
                    await self.audio_source.aclose()
                    logger.debug("Closed audio source")
                except Exception as e:
                    logger.warning(f"Could not close audio source: {e}")
            
            # Track doesn't need explicit stop - it's stopped when unpublished or source is closed
            # LocalAudioTrack doesn't have a stop() method
            
        except Exception as e:
            logger.error(f"Error cleaning up audio output: {e}")
            
    async def _play_audio_to_livekit(self, pcm_data: bytes, metadata=None):

        if not pcm_data:
            return

        if not self.audio_source:
            await self._setup_audio_output()
        if not self.audio_source:
            logger.warning("Cannot play bot audio: audio_source missing")
            return

        in_sr = metadata.get("sample_rate") if metadata else self.sample_rate
        in_sr = int(in_sr or self.sample_rate)

        # Init buffers
        if not hasattr(self, "_tts_buffer"):
            self._tts_buffer = b""

        if not hasattr(self, "_resample_state"):
            self._resample_state = None

        if len(pcm_data) % 2:
            pcm_data = pcm_data[:-1]
            if not pcm_data:
                return

        # Only resample when input rate differs. For normal convox TTS (8k → 8k)
        # this is a no-op so µ-law greetings are not re-stretched.
        if in_sr != self._output_sample_rate:
            try:
                pcm_data, self._resample_state = audioop.ratecv(
                    pcm_data,
                    2,
                    1,
                    in_sr,
                    self._output_sample_rate,
                    self._resample_state,
                )
            except Exception as exc:
                logger.warning(
                    "Bot audio resample failed %sHz -> %sHz: %s",
                    in_sr,
                    self._output_sample_rate,
                    exc,
                )
                return
        else:
            self._resample_state = None

        # Add to buffer
        self._tts_buffer += pcm_data

        frame_samples = int(self._output_sample_rate * 0.02)  # 20ms
        frame_bytes = frame_samples * self.num_channels * 2   # PCM16

        while len(self._tts_buffer) >= frame_bytes:

            frame = self._tts_buffer[:frame_bytes]
            self._tts_buffer = self._tts_buffer[frame_bytes:]

            if self._python_mixer:
                await self._record_pcm(
                    frame, direction="bot", sample_rate=self._output_sample_rate
                )

            audio_frame = AudioFrame(
                data=frame,
                sample_rate=self._output_sample_rate,
                num_channels=self.num_channels,
                samples_per_channel=frame_samples
            )

            await self.audio_source.capture_frame(audio_frame)
            
    async def _send_ai_message(self, message: Dict[str, Any]):
        """Send message to AI WebSocket"""
        if not self.ai_ws:
            logger.debug("AI WebSocket not connected, skipping message")
            return
        
        if self.ai_ws.closed:
            logger.debug("AI WebSocket is closed, skipping message")
            return
        
        if self._call_ending:
            logger.debug("Call ending, skipping message")
            return
        
        try:
            await self.ai_ws.send_str(json.dumps(message))
            await asyncio.sleep(0.02)
        except Exception as e:
            logger.debug(f"Error sending message to AI (WebSocket may be closed): {e}")
    
    async def _cleanup(self):
        """Cleanup all resources"""
        if self._cleanup_done:
            return
        
        self._cleanup_done = True
        logger.info("Cleaning up adapter resources...")
        
        # Finalize transcript (update end_time) before cleanup
        await self._finalize_transcript()
        await self._stop_recording("cleanup")

        if self.recorder:
            try:
                self.recorder.close()
                logger.info("WAV recording saved: %s", self.recorder.filepath)
            except Exception as exc:
                logger.warning("WAV recorder close failed: %s", exc)
            finally:
                self.recorder = None

        # Stop HLS monitor (if started)
        await self._stop_hls_monitor_egress()

        # Log cleanup
        self._log_event("adapter_cleanup", {
            "room_name": self.room_name,
            "stream_sid": self._stream_sid,
            "total_sequence_numbers": self._sequence_number,
        }, source="adapter", direction="internal")
        
        # Cancel no-answer timer
        self._cancel_no_answer_timer()
        
        # Stop audio streaming
        self.is_streaming = False
        self.greeting_received = False  # Reset for next call
        if self._audio_task:
            self._audio_task.cancel()
            try:
                await self._audio_task
            except asyncio.CancelledError:
                pass
        
        # Close AI WebSocket
        self.is_connected = False
        if self._tts_task:
            self._tts_task.cancel()
            try:
                await self._tts_task
            except asyncio.CancelledError:
                pass
        
        if self.ai_ws:
            try:
                was_closed = self.ai_ws.closed
                if not was_closed:
                    await self.ai_ws.close()
                self._log_event(
                    "adapter_ai_ws_closed",
                    {
                        "room_name": self.room_name,
                        "stream_sid": self._stream_sid,
                        "already_closed": was_closed,
                    },
                    source="adapter",
                    direction="internal",
                )
            except Exception as e:
                self._log_event(
                    "adapter_ai_ws_close_error",
                    {"error": str(e), "room_name": self.room_name},
                    source="adapter",
                    direction="internal",
                )
            finally:
                self.ai_ws = None
        
        if self.ai_ws_session:
            try:
                await self.ai_ws_session.close()
            except Exception:
                pass
            finally:
                self.ai_ws_session = None
        
        # Cleanup audio output
        await self._cleanup_audio_output()
        
        # Disconnect from LiveKit
        if self.room:
            try:
                await asyncio.sleep(2)
                await self.room.disconnect()
            except:
                pass
        
        logger.info("Cleanup complete")
        self._close_call_logger()
    
    async def start(self):
        """Start the adapter - connect to LiveKit and AI service"""
        try:
            # Log adapter start
            self._log_event("adapter_start", {
                "room_name": self.room_name,
                "call_sid": self.call_sid,
            }, source="adapter", direction="internal")
            
            await self.connect_to_livekit()
            
            # Verify room is still connected after connection
            if not self.room or not self.room.isconnected():
                error_msg = "Room disconnected immediately after connection"
                logger.error(error_msg)
                self._log_event("adapter_room_disconnected_immediately", {
                    "room_name": self.room_name,
                }, source="adapter", direction="internal")
                await self._send_webhook(
                    "failed",
                    error_code="LIVEKIT_ROOM_DISCONNECTED",
                    error_message=error_msg,
                    reason="livekit_room_disconnected"
                )
                return
            
            # Log that adapter is running and waiting
            self._log_event("adapter_running", {
                "room_name": self.room_name,
                "waiting_for_participants": True,
            }, source="adapter", direction="internal")
            
            # Keep running until disconnected
            while self.room and self.room.isconnected():
                await asyncio.sleep(1)
            
            # Log room disconnection
            self._log_event("adapter_room_disconnected", {
                "room_name": self.room_name,
            }, source="adapter", direction="internal")
                
        except KeyboardInterrupt:
            logger.info("Interrupted by user")
            self._log_event("adapter_interrupted", {
                "room_name": self.room_name,
            }, source="adapter", direction="internal")
        except Exception as e:
            error_msg = f"Error in adapter: {e}"
            logger.error(error_msg, exc_info=True)
            self._log_event("adapter_error", {
                "room_name": self.room_name,
                "error": str(e),
                "error_type": type(e).__name__,
            }, source="adapter", direction="internal")
            
            # Send failed webhook if not already sent
            if "failed" not in self._sent_statuses:
                await self._send_webhook(
                    "failed",
                    error_code="ADAPTER_ERROR",
                    error_message=str(e),
                    reason="adapter_error"
                )
        finally:
            await self._cleanup()
    
    async def stop(self):
        """Stop the adapter"""
        await self._cleanup()
