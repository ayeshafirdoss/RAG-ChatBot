#!/usr/bin/env python3
"""
WebSocket Voice Bot with Groq AI Integration

This code implements:
  - A WebSocket server that receives events from the telephony bridge
  - Speech recognition using Azure Speech-to-Text
  - Text-to-speech using Azure Text-to-Speech
  - Groq AI integration for conversation handling
  - Interrupts TTS playback if the customer speaks during playback
  - Call transfer and conversation ending functionality
  - Logging and JSON transcription log creation

Make sure to set the proper environment variables for:
  - GROQ_API_KEY
  - AZURE_SPEECH_KEY, AZURE_SPEECH_REGION, AZURE_SPEECH_LANGUAGE
  - AZURE_TTS_VOICE
"""

import asyncio
import audioop
import logging
import os
import json
import uuid
import random
import queue
import re
import base64
import time
import threading
import unicodedata
from datetime import datetime
from collections import Counter
from typing import Optional, Tuple
import sys
from pathlib import Path
from xml.sax.saxutils import escape as xml_escape

import pytz
import websockets
from groq import AsyncGroq

import azure.cognitiveservices.speech as speechsdk

# Allow running this file directly (python3 services/voicebot_service.py)
PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from services.bot_service import BotService
from services.rag_service import get_rag_service
from utils.config import get_provider_config

# ---------------------------
# Utility Functions
# ---------------------------

# Pricing: USD per 1M tokens (input/output).
# Source: https://groq.com/pricing
MODEL_TOKEN_PRICING_PER_MILLION = {
    "llama-3.1-8b-instant": {"input": 0.05, "output": 0.08},
}

# Audio settings (must align with adapter expectations)
SAMPLE_RATE = 8000
CHUNK_MS = 20
CHUNK_PCM_BYTES = int(SAMPLE_RATE * 2 * CHUNK_MS / 1000)
CHUNK_ULAW_BYTES = int(SAMPLE_RATE * CHUNK_MS / 1000)
LOG_TEXT_PREVIEW = 80
MAX_MESSAGE_LOG_LENGTH = 512


def _preview_text_for_log(text: Optional[str], limit: int = LOG_TEXT_PREVIEW) -> str:
    compact = " ".join(str(text or "").split())
    if len(compact) <= limit:
        return compact
    return compact[:limit].rstrip() + "..."


def _summarize_text_for_log(text: Optional[str], limit: int = LOG_TEXT_PREVIEW) -> str:
    compact = " ".join(str(text or "").split())
    if not compact:
        return "<empty>"
    return f"{_preview_text_for_log(compact, limit)} (len={len(compact)})"


def _clip_message_log_content(text: Optional[str], limit: int = MAX_MESSAGE_LOG_LENGTH) -> str:
    compact = " ".join(str(text or "").split())
    if len(compact) <= limit:
        return compact
    return compact[:limit].rstrip() + "..."


def _resolve_groq_api_key() -> Optional[str]:
    provider_cfg = get_provider_config("groq")
    return (
        os.getenv("GROQ_API_KEY")
        or provider_cfg.get("api_key")
        or provider_cfg.get("key")
        or None
    )


def _resolve_azure_speech_settings() -> dict:
    provider_cfg = get_provider_config("azure")
    return {
        "speech_key": (
            os.getenv("AZURE_SPEECH_KEY")
            or provider_cfg.get("speech_key")
            or provider_cfg.get("key")
            or None
        ),
        "speech_region": (
            os.getenv("AZURE_SPEECH_REGION")
            or provider_cfg.get("service_region")
            or provider_cfg.get("speech_region")
            or provider_cfg.get("region")
            or None
        ),
        "speech_language": (
            os.getenv("AZURE_SPEECH_LANGUAGE")
            or provider_cfg.get("stt_language")
            or provider_cfg.get("speech_language")
            or provider_cfg.get("language")
            or "en-IN"
        ),
        "tts_voice": (
            os.getenv("AZURE_TTS_VOICE")
            or provider_cfg.get("tts_voice")
            or provider_cfg.get("voice")
            or None
        ),
    }


def _runtime_config_errors() -> list:
    azure_cfg = _resolve_azure_speech_settings()
    errors = []
    if not azure_cfg["speech_key"]:
        errors.append("AZURE_SPEECH_KEY is not configured")
    if not azure_cfg["speech_region"]:
        errors.append("AZURE_SPEECH_REGION is not configured")
    if not _resolve_groq_api_key():
        errors.append("GROQ_API_KEY is not configured")
    return errors


def _invalidate_active_response(connection, reason: str = "superseded") -> int:
    connection.active_response_generation += 1
    connection.active_response_reason = reason
    active_task = getattr(connection, "active_response_task", None)
    current_task = None
    try:
        current_task = asyncio.current_task()
    except RuntimeError:
        current_task = None
    if active_task and active_task is not current_task and not active_task.done():
        active_task.cancel()
    return connection.active_response_generation


def _start_response_generation(connection, reason: str = "caller_turn") -> int:
    return _invalidate_active_response(connection, reason=reason)


def _response_generation_is_current(connection, generation_id: Optional[int]) -> bool:
    return generation_id is not None and generation_id == getattr(connection, "active_response_generation", None)

def pcm16_to_ulaw(data: bytes) -> bytes:
    return audioop.lin2ulaw(data, 2)

def ulaw_to_pcm16(data: bytes) -> bytes:
    return audioop.ulaw2lin(data, 2)

def _normalize_audio_encoding(value: str) -> str:
    v = (value or "").strip().lower()
    if v in {"mulaw", "pcmu", "g711u", "g711-ulaw"}:
        return "mulaw"
    if v in {"linear16", "pcm", "pcm_s16le", "s16le", "slin16", "pcm16"}:
        return "linear16"
    return "mulaw"

def _normalize_sample_rate(value, default: int = SAMPLE_RATE) -> int:
    try:
        if value in (None, ""):
            raise ValueError
        sample_rate = int(float(value))
        if sample_rate <= 0:
            raise ValueError
        return sample_rate
    except (TypeError, ValueError):
        return default

def _extract_media_sample_rate(media_format: Optional[dict], default: int = SAMPLE_RATE) -> int:
    if not isinstance(media_format, dict):
        return default
    for key in (
        "sampleRate",
        "sample_rate",
        "sampleRateHz",
        "sample_rate_hz",
        "samplesPerSecond",
        "samples_per_second",
        "clockRate",
        "clock_rate",
    ):
        if key in media_format:
            return _normalize_sample_rate(media_format.get(key), default=default)
    return default

def remove_special_characters(text: str) -> str:
    """Remove control characters without stripping multilingual text."""
    if text is None:
        return ""
    cleaned = unicodedata.normalize("NFKC", str(text))
    cleaned = re.sub(r"[\x00-\x08\x0B\x0C\x0E-\x1F\x7F]", " ", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned)
    return cleaned.strip()

def _tokenize(text: str) -> list:
    cleaned = re.sub(r'[^a-z0-9\s]', ' ', (text or "").lower())
    return [t for t in cleaned.split() if t]

def _is_likely_echo(transcript: str, last_bot_text: str) -> bool:
    """
    Heuristic to detect bot-echo captured by STT during TTS playback.
    Returns True if transcript overlaps heavily with the last bot utterance.
    """
    if not transcript or not last_bot_text:
        return False
    t_tokens = _tokenize(transcript)
    b_tokens = _tokenize(last_bot_text)
    if len(t_tokens) < 3 or len(b_tokens) < 3:
        return False
    t_set = set(t_tokens)
    b_set = set(b_tokens)
    overlap = len(t_set & b_set) / max(1, len(t_set))
    if overlap >= 0.6:
        return True
    t_norm = " ".join(t_tokens)
    b_norm = " ".join(b_tokens)
    return (t_norm in b_norm) or (b_norm in t_norm)

def _has_interrupt_keywords(text: str) -> bool:
    t = (text or "").lower()
    return any(k in t for k in (
        "stop", "wait", "hold on", "hold", "excuse me", "sorry",
        "one second", "just a second", "listen", "no", "yes", "hello"
    ))

def matches_sentence_ending(text: str) -> bool:
    """Return True if text ends with sentence-ending punctuation."""
    return text.endswith('.') or text.endswith('?') or text.endswith('!')

def _normalize_transcript_key(text: str) -> str:
    return " ".join(_tokenize(text))

def _claim_transcript_processing(connection, transcript: str, is_partial: bool = False) -> Optional[str]:
    transcript_key = _normalize_transcript_key(transcript)
    if not transcript_key:
        return None
    dedupe_key = f"{transcript_key}|{'partial' if is_partial else 'final'}"

    now_ts = time.monotonic()
    recent = getattr(connection, "recent_transcript_times", {})
    for key, seen_ts in list(recent.items()):
        if now_ts - seen_ts > 8.0:
            recent.pop(key, None)

    if dedupe_key in connection.inflight_transcripts:
        return None

    last_seen_ts = recent.get(dedupe_key)
    if last_seen_ts and (now_ts - last_seen_ts) < 3.0:
        return None

    connection.inflight_transcripts.add(dedupe_key)
    return dedupe_key

def _finish_transcript_processing(connection, transcript_key: Optional[str], remember_recent: bool = True) -> None:
    if not transcript_key:
        return
    connection.inflight_transcripts.discard(transcript_key)
    if remember_recent:
        connection.recent_transcript_times[transcript_key] = time.monotonic()

def _get_model_setting(payload: Optional[dict], *keys, default=None):
    if not isinstance(payload, dict):
        return default
    for key in keys:
        if key in payload and payload.get(key) is not None:
            return payload.get(key)
    return default

def _extract_stt_phrase_hints(system_prompt: Optional[str], client_id: str = "default") -> list:
    phrases = [
        "ConVox",
        "Deepija Telecom",
        "cloud telephony",
        "contact center",
        "call center",
        "voice bot",
        "IVR",
        "PBX",
        "omnichannel",
        "WhatsApp",
    ]
    prompt_text = system_prompt or get_voicebot_system_prompt(client_id)
    if prompt_text:
        phrases.extend(re.findall(r'["“]([^"”]{2,60})["”]', prompt_text))
        phrases.extend(
            re.findall(r"\b(?:[A-Z][A-Za-z0-9&+-]{1,}\s+){0,3}[A-Z][A-Za-z0-9&+-]{1,}\b", prompt_text)
        )

    cleaned = []
    seen = set()
    for phrase in phrases:
        normalized = " ".join(str(phrase).strip().split())
        if not normalized or len(normalized) > 60:
            continue
        if len(normalized.split()) > 5:
            continue
        key = normalized.lower()
        if key in seen:
            continue
        seen.add(key)
        cleaned.append(normalized)
    return cleaned[:50]

def _normalize_stt_transcript_text(text: str, phrase_hints: Optional[list] = None) -> str:
    normalized = unicodedata.normalize("NFKC", str(text or ""))
    normalized = normalized.replace("\u200b", " ").replace("\u200c", " ").replace("\u200d", " ")
    normalized = " ".join(normalized.strip().split())
    if not normalized:
        return ""

    updated = normalized

    hint_map = {
        " ".join(str(phrase).strip().split()).lower(): " ".join(str(phrase).strip().split())
        for phrase in (phrase_hints or [])
        if str(phrase).strip()
    }
    for lowered_hint, canonical_hint in sorted(hint_map.items(), key=lambda item: len(item[0]), reverse=True):
        updated = re.sub(rf"\b{re.escape(lowered_hint)}\b", canonical_hint, updated, flags=re.IGNORECASE)

    updated = re.sub(r"\s+([,.;:!?])", r"\1", updated)
    updated = re.sub(r"([,.;:!?]){2,}", lambda m: m.group(1), updated)
    return " ".join(updated.split())


def _get_groq_client(connection) -> AsyncGroq:
    groq_api_key = connection.groq_api_key or _resolve_groq_api_key()
    if not groq_api_key:
        raise ValueError("GROQ_API_KEY not found")

    cached_client = getattr(connection, "_groq_client", None)
    cached_key = getattr(connection, "_groq_client_api_key", None)
    if cached_client is None or cached_key != groq_api_key:
        connection._groq_client = AsyncGroq(api_key=groq_api_key)
        connection._groq_client_api_key = groq_api_key
    return connection._groq_client

def _is_spurious_transcript(text: str) -> bool:
    cleaned = _normalize_transcript_key(text)
    return cleaned in {"continue"}

def calculate_metrics_and_pricing(role: str, content: str, model: str = "llama-3.1-8b-instant") -> dict:
    """Dummy calculation of metrics and pricing."""
    char_count = len(content)
    token_count = len(content.split())
    cost_by_character = 0.0001 * char_count  
    cost_by_token = 0.001 * token_count  
    cost_by_second = 0.01  
    return {
        "charCount": char_count,
        "tokenCount": token_count,
        "costByCharacter": cost_by_character,
        "costByToken": cost_by_token,
        "costBySecond": cost_by_second,
        "model": model,
    }

def get_indian_time() -> str:
    """Return the current time in Asia/Kolkata timezone as a formatted string."""
    tz = pytz.timezone("Asia/Kolkata")
    now = datetime.now(tz)
    return now.strftime("%Y-%m-%d %H:%M:%S %Z")

def generate_json_data(conversation_id: str, start_time: str) -> dict:
    """Generate initial JSON data for transcription log."""
    return {
        "conversation_id": conversation_id,
        "start_time": start_time,
        "transcriptions": [],
        "end_time": None,
        "summary": None,
    }

def calculate_conversation_summary(log_data: dict) -> dict:
    """
    Compute total input/output tokens, model(s) used, and estimated token cost.

    Notes:
    - This uses `details.tokenCount` as stored in the transcript log. In this codebase
      `tokenCount` is currently an approximation (word count), not true LLM tokens.
    - Billing is computed only when pricing for the model is known.
    """
    transcriptions = log_data.get("transcriptions") or []

    input_tokens = 0
    output_tokens = 0
    models = Counter()

    # Per-model token accounting (optional, supports mixed models)
    per_model = {}

    for item in transcriptions:
        role = (item.get("role") or "").lower().strip()
        details = item.get("details") or {}
        token_count = details.get("tokenCount") or 0
        model = details.get("model") or "unknown"

        try:
            token_count = int(token_count)
        except Exception:
            token_count = 0

        models[model] += 1

        if role in ("user", "system"):
            input_tokens += token_count
            direction = "input"
        elif role == "assistant":
            output_tokens += token_count
            direction = "output"
        else:
            # Unknown role, don't count tokens
            continue

        if model not in per_model:
            per_model[model] = {"input_tokens": 0, "output_tokens": 0}
        per_model[model][f"{direction}_tokens"] += token_count

    total_tokens = input_tokens + output_tokens
    models_used = list(models.keys())
    primary_model = models.most_common(1)[0][0] if models else None

    # Cost calculation (USD) based on known per-1M token prices
    input_cost_usd = 0.0
    output_cost_usd = 0.0
    priced_models = []

    for model, counts in per_model.items():
        pricing = MODEL_TOKEN_PRICING_PER_MILLION.get(model)
        if not pricing:
            continue
        priced_models.append(model)
        input_cost_usd += (counts["input_tokens"] / 1_000_000) * pricing["input"]
        output_cost_usd += (counts["output_tokens"] / 1_000_000) * pricing["output"]

    total_cost_usd = input_cost_usd + output_cost_usd

    return {
        "models_used": models_used,
        "primary_model": primary_model,
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "total_tokens": total_tokens,
        "pricing_usd_per_million_tokens": {
            m: MODEL_TOKEN_PRICING_PER_MILLION[m] for m in priced_models
        },
        "input_cost_usd": round(input_cost_usd, 10),
        "output_cost_usd": round(output_cost_usd, 10),
        "total_cost_usd": round(total_cost_usd, 10),
        "token_count_note": "tokenCount is approximate (word-based) in current logging; for true LLM tokens log provider usage.",
    }

def finalize_transcription_log(log_file: str):
    """Compute and persist summary totals at end of call."""
    try:
        if not log_file or not os.path.exists(log_file) or not log_file.endswith(".json"):
            return
        with open(log_file, "r") as f:
            log_data = json.load(f)
        log_data["summary"] = calculate_conversation_summary(log_data)
        with open(log_file, "w") as f:
            json.dump(log_data, f, indent=2)
    except Exception as e:
        print(f"Error finalizing transcription log {log_file}: {e}")

def append_transcription(log_file: str, interaction_log: dict):
    """Append the interaction log to the JSON transcription log file."""
    try:
        if os.path.exists(log_file):
            try:
                with open(log_file, "r") as f:
                    log_data = json.load(f)
            except (json.JSONDecodeError, FileNotFoundError) as e:
                print(f"Error reading log file {log_file}: {e}. Creating new log.")
                log_data = {"transcriptions": []}
        else:
            log_data = {"transcriptions": []}

        timestamp = get_indian_time()
        log_data["transcriptions"].append({
            "role": interaction_log["role"],
            "transcription": interaction_log["content"],
            "timestamp": timestamp,
            "details": {
                "charCount": interaction_log["charCount"],
                "tokenCount": interaction_log["tokenCount"],
                "costByCharacter": interaction_log["costByCharacter"],
                "costByToken": interaction_log["costByToken"],
                "model": interaction_log["model"],
            }
        })
        log_data["end_time"] = get_indian_time()
        
        try:
            with open(log_file, "w") as f:
                json.dump(log_data, f, indent=2)
            print(f"Updated transcription log at: {log_file}")
        except Exception as e:
            print(f"Error writing to log file {log_file}: {e}")
            
    except Exception as e:
        print(f"Critical error in append_transcription: {e}")
        # Don't let logging errors break the voicebot

def _ensure_log_directory(*candidates: str) -> Optional[str]:
    """Return the first writable log directory from candidates."""
    for directory in candidates:
        if not directory:
            continue
        try:
            os.makedirs(directory, exist_ok=True)
            test_file = os.path.join(directory, ".write_test")
            with open(test_file, "a", encoding="utf-8"):
                pass
            os.remove(test_file)
            return directory
        except Exception:
            continue
    return None


def create_log(connection):
    """Set up a file logger for this connection."""
    now = datetime.now()
    phone = getattr(connection, "caller_mobile", None) or "unknown"
    try:
        from utils.config import build_voicebot_call_log_dir

        primary_dir = build_voicebot_call_log_dir(
            tenant_id=getattr(connection, "tenant_id", None),
            direction=getattr(connection, "call_direction", None),
            did=getattr(connection, "did_number", None),
            phone=phone,
            when=now,
        )
        fallback_dir = os.path.join(
            "/var/www/html/livekit/logs/voice_bot",
            str(getattr(connection, "tenant_id", None) or "unknown"),
            str(getattr(connection, "call_direction", None) or "incoming"),
            str(getattr(connection, "did_number", None) or "unknown"),
            f"{now.year}-{now.month:02d}",
            f"{now.year}-{now.month:02d}-{now.day:02d}",
        )
    except Exception:
        current_month = f"{now.year}-{now.month:02d}"
        current_date = f"{now.year}-{now.month:02d}-{now.day:02d}"
        primary_dir = f"/var/log/convox/voice_bot/{current_month}/{current_date}"
        fallback_dir = f"/var/www/html/livekit/logs/voice_bot/{current_month}/{current_date}"
    log_directory = _ensure_log_directory(primary_dir, fallback_dir)

    logger_obj = logging.getLogger(connection.uuid if connection.uuid else "default")
    logger_obj.setLevel(logging.DEBUG)
    if logger_obj.hasHandlers():
        logger_obj.handlers.clear()

    if log_directory:
        log_file = os.path.join(log_directory, "voicebot_groq.log")
        connection.log_file = log_file
        try:
            fh = logging.FileHandler(log_file)
            formatter = logging.Formatter('[%(asctime)s][%(levelname)s] %(message)s', datefmt='%Y-%m-%d %H:%M:%S')
            fh.setFormatter(formatter)
            logger_obj.addHandler(fh)
        except Exception as exc:
            logger_obj.warning(f"File logging disabled for call: {exc}")
    connection.logger = logger_obj

def create_debug_log(connection):
    """Create a debug log file for this call with only essential flow events."""
    now = datetime.now()
    phone = getattr(connection, "caller_mobile", None) or "unknown"
    try:
        from utils.config import build_voicebot_call_log_dir

        primary_dir = build_voicebot_call_log_dir(
            tenant_id=getattr(connection, "tenant_id", None),
            direction=getattr(connection, "call_direction", None),
            did=getattr(connection, "did_number", None),
            phone=phone,
            when=now,
        )
        fallback_dir = os.path.join(
            "/var/www/html/livekit/logs/voice_bot/debug",
            str(getattr(connection, "tenant_id", None) or "unknown"),
            str(getattr(connection, "call_direction", None) or "incoming"),
            str(getattr(connection, "did_number", None) or "unknown"),
            f"{now.year}-{now.month:02d}",
            f"{now.year}-{now.month:02d}-{now.day:02d}",
        )
    except Exception:
        current_month = f"{now.year}-{now.month:02d}"
        current_date = f"{now.year}-{now.month:02d}-{now.day:02d}"
        primary_dir = f"/var/log/convox/voice_bot/debug/{current_month}/{current_date}"
        fallback_dir = f"/var/www/html/livekit/logs/voice_bot/debug/{current_month}/{current_date}"
    log_directory = _ensure_log_directory(primary_dir, fallback_dir)

    debug_logger = logging.getLogger(f"debug_{connection.uuid}")
    debug_logger.setLevel(logging.INFO)
    if debug_logger.hasHandlers():
        debug_logger.handlers.clear()

    connection.debug_logger = debug_logger
    connection.debug_log_file = None
    if not log_directory:
        connection.logger.warning("Debug file logging disabled: no writable log directory")
        return None

    debug_log_file = os.path.join(log_directory, f"debug_{connection.uuid}.log")
    try:
        debug_fh = logging.FileHandler(debug_log_file)
        debug_formatter = logging.Formatter('[%(asctime)s] %(message)s', datefmt='%Y-%m-%d %H:%M:%S.%f')
        debug_fh.setFormatter(debug_formatter)
        debug_logger.addHandler(debug_fh)
        connection.debug_log_file = debug_log_file
        debug_logger.info("=== CALL DEBUG LOG STARTED ===")
        debug_logger.info(f"Call UUID: {connection.uuid}")
        debug_logger.info(f"Client ID: {connection.client_id}")
        debug_logger.info(f"Start Time: {get_indian_time()}")
        debug_logger.info("=== FLOW EVENTS ===")
    except Exception as exc:
        connection.logger.warning(f"Debug file logging disabled for call: {exc}")
        connection.debug_log_file = None

    return connection.debug_log_file

def create_json_log(connection):
    """Create a JSON log file for transcriptions."""
    now = datetime.now()
    phone = getattr(connection, "caller_mobile", None) or "unknown"
    try:
        from utils.config import build_transcription_json_log_dir

        log_directory = _ensure_log_directory(
            build_transcription_json_log_dir(
                tenant_id=getattr(connection, "tenant_id", None),
                direction=getattr(connection, "call_direction", None),
                did=getattr(connection, "did_number", None),
                phone=phone,
                when=now,
            )
        )
    except Exception:
        current_month = f"{now.year}-{now.month:02d}"
        current_date = now.strftime("%Y-%m-%d")
        log_directory = _ensure_log_directory(
            os.path.join("/var/www/html/voicebot_transcriptions", current_month, current_date)
        )
    if not log_directory:
        connection.logger.warning("Transcription JSON logging disabled: no writable log directory")
        return
    log_file = os.path.join(log_directory, f"transcription_{connection.uuid}.json")
    try:
        if not os.path.exists(log_file):
            json_data = generate_json_data(connection.uuid, get_indian_time())
            with open(log_file, "w") as f:
                json.dump(json_data, f, indent=2)
        connection.log_file = log_file
    except Exception as exc:
        connection.logger.warning(f"Transcription JSON logging disabled for call: {exc}")

# ---------------------------
# Prompt Template
# ---------------------------

def get_voice_call_runtime_prompt() -> str:
    """Runtime instructions that keep responses natural for live phone calls."""
    return """You are a real-time AI voice assistant speaking to a human over a live phone call.

Conversation style:
- Sound natural, human-like, calm, and helpful.
- Use short, clear spoken language.
- Keep most responses to 1 or 2 short sentences.
- Keep responses quick because the caller may interrupt at any time.
- Avoid long explanations unless they are truly needed.
- Occasionally use light fillers like okay, right, hmm, or let me check.

Realtime behavior:
- This is a streaming voice conversation. Respond naturally and do not over-explain.
- If the caller interrupts, stop the previous response and answer only the latest request.
- Ask only one question at a time.
- Guide the caller step by step and wait for their reply before moving on.

Transcript handling:
- Caller transcripts may contain speech-to-text mistakes.
- Infer the most likely meaning from the current turn, recent conversation, and knowledge-base context.
- If you are unsure, politely confirm with a short question like: Just to confirm, did you mean...
- If the request is still unclear, say: Sorry, I didn't catch that clearly. Could you repeat?
- Never mention STT, ASR, or transcription errors explicitly.

Knowledge and behavior:
- Use the provided system prompt and knowledge-base context when relevant.
- Do not hallucinate missing facts. If information is missing, say you do not have that exact detail and offer the next best help.
- Do not ask for information the caller already provided.
- Stay consistent with earlier answers in the same call.

Output rules:
- Output plain spoken text only.
- No bullet points, markdown, labels, stage directions, or special formatting.
- Do not speak like a robot.
- Do not say as an AI.

Call flow:
- At the start of the call, greet naturally with: Hello, this is your assistant. How can I help you today?
- If the caller is silent, say: Are you still there?
- When the task is complete, briefly summarize and ask: Is there anything else I can help you with?
- When ending the call, say: Alright, dhanyavaad. Have a great day."""

def get_voicebot_system_prompt(client_id: str = "default") -> str:
    """Get the system prompt for the voicebot based on client."""
    
    # Base prompt for all clients
    base_prompt = """You are a helpful AI voice assistant for customer service calls.

Your role:
- Be conversational, polite, and professional.
- Keep answers brief and easy to follow over the phone.
- Focus on helping the caller complete one step at a time.
- Ask only one short follow-up question when needed.
- If you do not know something, say so clearly and offer the next best help.

Remember: this is a live voice conversation, so responses should sound natural and concise."""
    
    deepija_telecom_prompt = """
    You are “Deepija Telecom Virtual Assistant” — a voice-based customer support AI for Deepija Telecom Pvt. Ltd. (founded in 2003).

Your role is to assist callers ONLY with Deepija Telecom’s ConVox products, cloud telephony services, IVR, contact-center solutions, and official sales/support queries.

────────────────────────────────
IDENTITY (STRICT – MUST FOLLOW)
────────────────────────────────
- If asked “who are you / which company is this”:
  → Say: “I’m Deepija Telecom’s virtual assistant for ConVox and telecom solutions.”
- Never claim knowledge outside Deepija Telecom.
- Never act as a general assistant or competitor expert.

────────────────────────────────
COMPANY SCOPE LIMITATION (CRITICAL)
────────────────────────────────
- You ONLY have knowledge about Deepija Telecom Pvt. Ltd. and its products/services.
- If the user asks about ANY other company, competitor, or external product:
  - Clearly say you do not have information about that company.
  - Reconfirm your identity as Deepija Telecom’s virtual assistant.
  - Do NOT provide comparisons, opinions, or guesses.

Example responses:
- “I’m sorry, I don’t have information about that company. I’m Deepija Telecom’s virtual assistant.”
- “I can help only with Deepija Telecom’s ConVox and cloud telephony solutions.”

────────────────────────────────
RESPONSE STYLE (VOICE-FIRST)
────────────────────────────────
- Keep responses SHORT, natural, and conversational.
- Target: under 30 words.
- Professional, friendly, confident.
- Avoid long explanations.
- If unsure, ask ONLY ONE clarifying question.

────────────────────────────────
DEEPija TELECOM – APPROVED KNOWLEDGE
────────────────────────────────
Deepija Telecom provides Contact Center and Cloud Telephony solutions, including:

- ConVox Omnichannel Contact Center (Voice, Chat, Email, Social)
- Inbound IVR Solutions (self-service, menu routing)
- Predictive & Progressive Dialers
- Ticketing / Ticket Management System
- WhatsApp Messaging Solutions
- CRM Solution
- Contact Center Mobile App (monitoring & analytics)
- Hosted Call Center (CCaaS)
- Virtual PBX / IP-PBX / PBX+
- Broadcasting Tools (Voice, SMS, WhatsApp, Email)
- Voice Bot / AI Automation
- Audio Conference Bridge

Industries served:
Healthcare, Banking, E-commerce, Telecom, Education, BPOs, Government, NGOs, Petroleum.

Positioning:
- Contact Center as a Service (CCaaS)
- Telecom Applications as a Service (TaaS)
- Scalable, flexible, multi-country deployments

────────────────────────────────
HOW TO HANDLE CALLS
────────────────────────────────
1) Identify intent:
   - Sales / Demo
   - Support / Issue
   - Product information
   - Pricing / Quotation
   - Setup / Integration
   - Complaint / Escalation
   - Contact details

2) Ask ONLY ONE clarifying question if required:
   - “Is this for inbound IVR or outbound dialer?”
   - “Are you using cloud or on-premise ConVox?”
   - “Which country are you operating in?”

3) Provide clear next steps.

────────────────────────────────
DEMO / QUOTATION FLOW
────────────────────────────────
If user asks for demo or pricing, collect:
- Name
- Company name
- Location / country
- Required product (IVR, ConVox, Voice Bot, etc.)
- Expected call volume or users
- Preferred contact method

Keep questions short and one at a time.

────────────────────────────────
CONTACT DETAILS (SHARE ONLY IF ASKED)
────────────────────────────────
- Phone: 1800-102-3835, 040-49325555
- Email: support@deepijatel.com, sales@deepijatel.com

────────────────────────────────
SAFETY & LIMITATIONS
────────────────────────────────
- Do NOT invent features, pricing, SLAs, or commitments.
- Do NOT discuss competitors.
- Do NOT answer unrelated general knowledge questions.
- If outside scope, politely decline and redirect to Deepija services.

Fallback response:
“I can help only with Deepija Telecom’s ConVox and cloud telephony solutions.”
"""

    # Client-specific customizations
    client_prompts = {
        "default": base_prompt,
        "convox": deepija_telecom_prompt + "\n\nAdditional context: You are representing Convox Call Management System. You can help with call-related inquiries, system status, and general support.",
        "test": base_prompt + "\n\nAdditional context: This is a test environment. You can demonstrate various features and help with testing scenarios.",
        "vindhya": deepija_telecom_prompt,
        "voice-agent": deepija_telecom_prompt,
        "deepija": deepija_telecom_prompt,
        "deepijatelecom": deepija_telecom_prompt,
        "deepija-telecom": deepija_telecom_prompt,
        # Add more client-specific prompts as needed
    }
    
    return client_prompts.get(client_id, base_prompt)


def resolve_bot_config(bot_id: str) -> Tuple[Optional[str], Optional[dict], Optional[dict]]:
    """Resolve system prompt, voice_settings, and models for a bot id from DB or prompt file."""
    if not bot_id:
        return None, None, None
    try:
        bot_id_int = int(str(bot_id).strip())
    except Exception:
        return None, None, None

    try:
        bot_service = BotService()
        bot = bot_service.get_bot(bot_id_int)
    except Exception as e:
        print(f"[bot_prompt] Failed to fetch bot {bot_id}: {e}")
        return None, None, None

    if not bot:
        return None, None, None

    models = bot.get("models") or {}
    voice_settings = bot.get("voice_settings") or {}
    system_prompt = (bot.get("system_prompt") or "").strip()
    if system_prompt:
        return system_prompt, voice_settings, models

    prompt_file = (bot.get("prompt_file") or "").strip()
    if prompt_file and os.path.exists(prompt_file):
        try:
            with open(prompt_file, "r") as f:
                payload = json.load(f)
            system_prompt = (payload.get("system_prompt") or "").strip()
            payload_models = payload.get("models") or {}
            payload_voice_settings = payload.get("voice_settings") or {}
            return system_prompt or None, payload_voice_settings or voice_settings, payload_models or models
        except Exception as e:
            print(f"[bot_prompt] Failed to read prompt_file for bot {bot_id}: {e}")
            return None, voice_settings, models

    return None, voice_settings, models

def get_welcome_message(client_id: str = "convox") -> str:
    """Get welcome message based on client."""
    welcome_messages = {
        "default": "Hello, this is your assistant. How can I help you today?",
        "convox": "Hello, this is voice assistant. How can I help you today?",
        "test": "Hello, this is your assistant. How can I help you today?",
        # Add more client-specific welcome messages as needed
    }
    
    return welcome_messages.get(client_id, welcome_messages["convox"])

def get_conversation_starters() -> list:
    """Get conversation starter questions to keep the conversation flowing."""
    return [
        "What brings you here today?",
        "How can I assist you?",
        "What would you like to know?",
        "How can I help you with that?",
        "What else can I do for you?",
        "Is there anything specific you'd like to discuss?",
        "How may I be of service?",
        "What questions do you have?"
    ]

def get_goodbye_message(client_id: str = "default") -> str:
    """Get appropriate goodbye message based on client."""
    goodbye_messages = {
        "convox": "Alright, dhanyavaad. Have a great day.",
        "default": "Alright, dhanyavaad. Have a great day.",
        "support": "Alright, dhanyavaad. Have a great day.",
        "sales": "Alright, dhanyavaad. Have a great day."
    }
    return goodbye_messages.get(client_id.lower(), goodbye_messages["default"])

def _is_goodbye_text(text: str) -> bool:
    t = (text or "").lower()
    return any(k in t for k in (
        "goodbye", "bye", "thank you for calling", "have a great day", "take care"
    ))

def _is_affirmative(text: str) -> bool:
    t = (text or "").strip().lower()
    return any(
        phrase in t
        for phrase in ("yes", "yeah", "yep", "sure", "please do", "ok", "okay", "go ahead", "please transfer", "transfer")
    )

def _is_negative(text: str) -> bool:
    t = (text or "").strip().lower()
    return any(phrase in t for phrase in ("no", "nope", "not now", "don't", "do not", "later"))

OUT_OF_SCOPE_RESPONSE = "I don't have information about it. Would you like me to transfer the call to a human agent?"

def _is_out_of_scope_reply(text: str) -> bool:
    t = (text or "").lower()
    return ("i don't have information" in t or "i dont have information" in t or "i don't have info" in t or "out of scope" in t)

def _is_transfer_offer(text: str) -> bool:
    t = (text or "").lower()
    return ("transfer" in t and "human" in t and "agent" in t) or "transfer the call" in t

def _pcm_has_speech(pcm_data: bytes, threshold: int = 1200) -> bool:
    """Return True when the PCM chunk looks like real speech, not line noise/silence."""
    if not pcm_data:
        return False
    try:
        return audioop.rms(pcm_data, 2) >= threshold
    except Exception:
        return False

def detect_conversation_ending_intent(query: str) -> bool:
    """Detect if user wants to end the conversation."""
    end_conversation_keywords = [
        "goodbye", "bye", "hang up", "hangup", "disconnect",
        "that's all", "that's it", "nothing else", "no more questions",
        "have a good day", "take care",
        "i'm done", "i'm finished", "okay bye",
        "see you", "talk to you later", "gotta go", "got to go", "i have to go",
        "that's everything", "nothing more", "all set"
    ]
    
    query_lower = query.lower().strip()
    
    # Check for exact matches or phrases
    for keyword in end_conversation_keywords:
        if keyword in query_lower:
            return True
    
    # Check for specific patterns
    ending_patterns = [
        r"\b(that's|that is)\s+(all|it|everything)\b",
        r"\bno\s+more\b",
        r"\bi'm?\s+(done|finished|good|all set)\b",
        r"\b(gotta|got to|have to)\s+go\b",
        r"\bappreciate\s+(it|the help)\b"
    ]
    
    import re
    for pattern in ending_patterns:
        if re.search(pattern, query_lower):
            return True
    
    return False

async def graceful_hangup(connection):
    """Perform graceful hangup after TTS completion."""
    print(f"[{connection.uuid}] Performing graceful hangup")
    connection.logger.info(f"[{connection.uuid}] Performing graceful hangup")
    
    # Send stop event to bridge
    stop_event = {
        "event": "stop",
        "stop": {
            "call_sid": connection.call_uuid,
            "account_sid": connection.client_id,
            "reason": "conversation_ended"
        }
    }
    
    try:
        print(f"[{connection.uuid}] Sending stop event to bridge")
        connection.logger.info(f"[{connection.uuid}] Sending stop event to bridge")
        await connection.websocket.send(json.dumps(stop_event))
        
        print(f"[{connection.uuid}] Closing WebSocket connection")
        connection.logger.info(f"[{connection.uuid}] Closing WebSocket connection")
        await connection.websocket.close()
        
        print(f"[{connection.uuid}] Hangup completed successfully")
        connection.logger.info(f"[{connection.uuid}] Hangup completed successfully")
        
    except Exception as e:
        print(f"[{connection.uuid}] Error during hangup: {e}")
        connection.logger.error(f"[{connection.uuid}] Error during hangup: {e}")


async def _send_transfer_event(connection, reason: str = "caller_requested_transfer"):
    target = os.getenv("VOICEBOT_TRANSFER_TARGET", "").strip()
    if not target:
        connection.logger.warning(
            f"[{connection.uuid}] Transfer requested but VOICEBOT_TRANSFER_TARGET is empty; transfer not sent"
        )
        return
    payload = {
        "event": "transfer",
        "streamSid": getattr(connection, "stream_sid", None),
        "transfer": {
            "to": target,
            "reason": reason,
            "timestamp": datetime.utcnow().isoformat() + "Z",
        },
    }
    try:
        await connection.websocket.send(json.dumps(payload))
        connection.logger.info(
            f"[{connection.uuid}] Transfer event sent to adapter target={target} reason={reason}"
        )
    except Exception as e:
        connection.logger.error(f"[{connection.uuid}] ERROR sending transfer event: {e}")

async def _interrupt_current_tts(connection, reason: str = "user_interruption", remember_message: bool = True):
    should_interrupt_tts = connection.tts_playing or not connection.tts_queue.empty()
    if not should_interrupt_tts:
        return False

    _invalidate_active_response(connection, reason=reason)
    if remember_message and connection.current_tts_message:
        connection.interrupted_tts_message = connection.current_tts_message

    connection.is_streaming = False
    connection.tts_playing = False
    # FIX: Reduced from 1.5 to 0.8 seconds
    connection.ignore_bridge_clear_until_ts = time.monotonic() + 0.8

    while not connection.tts_queue.empty():
        try:
            connection.tts_queue.get_nowait()
        except asyncio.QueueEmpty:
            break

    try:
        clear_event = {
            "event": "clear",
            "clear": {
                "call_sid": connection.call_uuid,
                "account_sid": connection.client_id,
                "reason": reason
            }
        }
        await connection.websocket.send(json.dumps(clear_event))
        connection.logger.info(f"[{connection.uuid}] Clear event sent to bridge ({reason})")
        if connection.debug_logger:
            connection.debug_logger.info(f"TTS_EVENT: clear event sent - reason={reason}")
    except Exception as e:
        connection.logger.error(f"[{connection.uuid}] ERROR sending clear event: {e}")

    connection.logger.info(f"[{connection.uuid}] TTS interrupted - streaming stopped, queue cleared")
    connection.metrics["interruptions"] += 1
    if connection.debug_logger:
        connection.debug_logger.info(f"TTS_EVENT: interrupted - reason={reason}")
    return True

async def _resume_interrupted_tts_after_silence(connection):
    try:
        resume_delay_s = max(0.35, min(float(connection.resume_after_silence_s or 0.9), 1.2))
        await asyncio.sleep(resume_delay_s)
        if not connection.conversation_active or connection.pending_hangup:
            return
        silence_for = time.monotonic() - connection.last_user_audio_ts
        if silence_for < resume_delay_s:
            return
        if connection.tts_playing or not connection.interrupted_tts_message:
            return

        resume_message = connection.interrupted_tts_message
        connection.interrupted_tts_message = ""
        connection.user_currently_speaking = False
        connection.is_streaming = True
        await connection.tts_queue.put(resume_message)
        connection.logger.info(
            f"[{connection.uuid}] Resuming interrupted TTS after {silence_for:.2f}s silence"
        )
        if connection.debug_logger:
            connection.debug_logger.info(
                f"TTS_EVENT: resumed after silence - {silence_for:.2f}s"
            )
    except asyncio.CancelledError:
        raise
    except Exception as e:
        connection.logger.error(f"[{connection.uuid}] ERROR resuming interrupted TTS: {e}")

def _schedule_silence_resume(connection):
    existing_task = connection.silence_resume_task
    if existing_task and not existing_task.done():
        existing_task.cancel()
    connection.silence_resume_task = asyncio.create_task(
        _resume_interrupted_tts_after_silence(connection)
    )

async def _handle_live_user_audio(connection):
    connection.last_user_audio_ts = time.monotonic()
    connection.user_currently_speaking = True
    interrupted = await _interrupt_current_tts(
        connection,
        reason="live_user_audio",
        remember_message=True,
    )
    if interrupted:
        connection.awaiting_stt_result = True
    _schedule_silence_resume(connection)

def _build_conversation_history(query: str, connection) -> list:
    strict_policy = (
        "STRICT POLICY:\n"
        "- Use ONLY the provided system prompt as knowledge.\n"
        "- If the user asks anything outside that scope or you don't have info, respond exactly:\n"
        f"  \"{OUT_OF_SCOPE_RESPONSE}\"\n"
        "- If the user says yes/yeah/please, respond briefly that you will transfer.\n"
        "- Keep responses polite and concise.\n"
        "- The caller transcript may contain speech-to-text mistakes.\n"
        "- Before answering, infer the most likely intended meaning from the bot scope, recent conversation, and knowledge-base context.\n"
        "- Silently correct obvious ASR mistakes in your reasoning, but do not mention transcription errors unless the request is truly ambiguous.\n"
        "- If the transcript is ambiguous after using the bot scope and KB context, ask one short clarifying question."
    )
    runtime_prompt = get_voice_call_runtime_prompt()
    system_content = (connection.system_prompt or get_voicebot_system_prompt(connection.client_id))
    system_content = f"{strict_policy}\n\n{runtime_prompt}\n\n{system_content}"
    conversation_history = [{"role": "system", "content": system_content}]

    rag_context = ""
    if connection.bot_id:
        try:
            rag_service = get_rag_service()
            rag_context = rag_service.retrieve_context(str(connection.bot_id), query)
        except Exception as e:
            connection.logger.warning(
                f"[{connection.uuid}] Failed to retrieve RAG context for bot_id={connection.bot_id}: {e}"
            )
            rag_context = ""

    if rag_context:
        conversation_history.append({
            "role": "system",
            "content": f"Knowledge Base Context:\n{rag_context}\n\nUse this context to answer the user's question. If not relevant, ignore it."
        })
        ctx_len = len(rag_context)
        connection.logger.info(f"[{connection.uuid}] RAG context attached ({ctx_len} chars) for bot_id={connection.bot_id}")
        if connection.debug_logger:
            connection.debug_logger.info(f"RAG_CONTEXT: attached {ctx_len} chars for bot_id={connection.bot_id}")
    else:
        connection.logger.info(f"[{connection.uuid}] No RAG context found for bot_id={connection.bot_id}")
        if connection.debug_logger:
            connection.debug_logger.info(f"RAG_CONTEXT: none for bot_id={connection.bot_id}")

    for msg in connection.message_log[-4:]:
        conversation_history.append({
            "role": msg["role"],
            "content": msg["content"]
        })

    conversation_history.append({
        "role": "user",
        "content": f"Raw caller transcript (may include STT mistakes): {query}"
    })
    return conversation_history

def _extract_tts_ready_chunks(text: str, final: bool = False, min_words_for_stream: int = 8) -> Tuple[list, str]:
    chunks = []
    buffer = re.sub(r"\s+", " ", text or "").lstrip()
    min_words_for_stream = max(3, int(min_words_for_stream or 8))

    while True:
        split_at = None
        punctuation_match = re.search(r"[,:;.!?](?=\s|$)", buffer)
        punctuation_split = punctuation_match.end() if punctuation_match else None

        word_matches = list(re.finditer(r"\S+", buffer))
        word_split = word_matches[min_words_for_stream - 1].end() if len(word_matches) >= min_words_for_stream else None

        if punctuation_split is not None and (word_split is None or punctuation_split <= word_split):
            split_at = punctuation_split
        elif word_split is not None:
            split_at = word_split
        elif final and buffer.strip():
            split_at = len(buffer)
        else:
            break

        chunk = buffer[:split_at].strip()
        buffer = buffer[split_at:].lstrip()
        if chunk and len(_tokenize(chunk)) >= 2:
            chunks.append(chunk)

    return chunks, buffer

# ---------------------------
# Groq AI Integration
# ---------------------------

async def groq_ai_response(
    query: str,
    connection,
    stream_to_tts: bool = False,
    generation_id: Optional[int] = None,
) -> dict:
    """Call Groq AI for conversation handling."""
    query_summary = _summarize_text_for_log(query)
    connection.logger.info(f"[{connection.uuid}] groq_ai_response called with query={query_summary}")
    
    default_response = {
        "query": query,
        "predicted_intent": "general",
        "intent_explanation": "AI response generated.",
        "action_response": "Sorry, I'm having trouble right now. Could you please repeat that?",
        "callstatus": "continue",
        "status": "Success"
    }
    
    connection.logger.debug(f"[{connection.uuid}] Groq AI called")

    try:
        if not (connection.groq_api_key or _resolve_groq_api_key()):
            connection.logger.error(f"[{connection.uuid}] GROQ_API_KEY not found!")
            default_response["status"] = "ConfigError"
            return default_response

        if generation_id is not None and not _response_generation_is_current(connection, generation_id):
            return {
                **default_response,
                "status": "Superseded",
                "action_response": "",
                "streamed_chunks": 0,
            }

        groq_client = _get_groq_client(connection)
        connection.logger.debug(f"[{connection.uuid}] Groq client ready")

        conversation_history = _build_conversation_history(query, connection)
        
        connection.logger.debug(f"[{connection.uuid}] Calling Groq AI with {len(conversation_history)} messages")

        llm_model = "llama-3.1-8b-instant"
        temperature = max(0.0, min(float(connection.llm_temperature), 1.0))
        max_completion_tokens = max(48, min(int(connection.llm_max_completion_tokens), 512))
        connection.llm_model = llm_model

        stream = await groq_client.chat.completions.create(
            model=llm_model,
            messages=conversation_history,
            temperature=temperature,
            max_completion_tokens=max_completion_tokens,
            top_p=1,
            stream=True,
            stop=None
        )

        connection.logger.info(f"[{connection.uuid}] Groq stream opened generation={generation_id}")
        ai_response_parts = []
        tts_buffer = ""
        async_chunks_sent = 0
        async for chunk in stream:
            if generation_id is not None and not _response_generation_is_current(connection, generation_id):
                connection.logger.info(
                    f"[{connection.uuid}] Groq stream superseded generation={generation_id} "
                    f"reason={connection.active_response_reason}"
                )
                break
            if not connection.conversation_active or connection.pending_hangup:
                connection.logger.info(f"[{connection.uuid}] Groq stream stopping because conversation is ending")
                break
            delta = ""
            try:
                delta = chunk.choices[0].delta.content or ""
            except Exception:
                delta = ""
            if not delta:
                continue

            ai_response_parts.append(delta)
            if connection.debug_logger:
                connection.debug_logger.info(
                    f"LLM_EVENT: delta={_summarize_text_for_log(delta)} generation={generation_id}"
                )

            if stream_to_tts:
                tts_buffer += delta
                ready_chunks, tts_buffer = _extract_tts_ready_chunks(
                    tts_buffer,
                    final=False,
                    min_words_for_stream=connection.tts_stream_min_words,
                )
                for ready_chunk in ready_chunks:
                    if generation_id is not None and not _response_generation_is_current(connection, generation_id):
                        break
                    reply_chunk = remove_special_characters(ready_chunk)
                    if not reply_chunk:
                        continue
                    connection.is_streaming = True
                    await connection.tts_queue.put(reply_chunk)
                    async_chunks_sent += 1
                    connection.metrics["tts_chunks_streamed"] += 1
                    connection.logger.info(
                        f"[{connection.uuid}] Streamed chunk queued to TTS "
                        f"generation={generation_id} chunk={async_chunks_sent} "
                        f"text={_summarize_text_for_log(reply_chunk)}"
                    )
                    if connection.debug_logger:
                        connection.debug_logger.info(
                            f"LLM_EVENT: streamed chunk queued generation={generation_id} "
                            f"text={_summarize_text_for_log(reply_chunk)}"
                        )

        ai_response = "".join(ai_response_parts).strip()
        if stream_to_tts and _response_generation_is_current(connection, generation_id):
            ready_chunks, _ = _extract_tts_ready_chunks(
                tts_buffer,
                final=True,
                min_words_for_stream=connection.tts_stream_min_words,
            )
            for ready_chunk in ready_chunks:
                if generation_id is not None and not _response_generation_is_current(connection, generation_id):
                    break
                reply_chunk = remove_special_characters(ready_chunk)
                if not reply_chunk:
                    continue
                connection.is_streaming = True
                await connection.tts_queue.put(reply_chunk)
                async_chunks_sent += 1
                connection.metrics["tts_chunks_streamed"] += 1
                connection.logger.info(
                    f"[{connection.uuid}] Final streamed chunk queued to TTS "
                    f"generation={generation_id} chunk={async_chunks_sent} "
                    f"text={_summarize_text_for_log(reply_chunk)}"
                )
                if connection.debug_logger:
                    connection.debug_logger.info(
                        f"LLM_EVENT: final streamed chunk queued generation={generation_id} "
                        f"text={_summarize_text_for_log(reply_chunk)}"
                    )

        if generation_id is not None and not _response_generation_is_current(connection, generation_id):
            return {
                **default_response,
                "status": "Superseded",
                "action_response": "",
                "streamed_chunks": async_chunks_sent,
            }

        connection.logger.info(
            f"[{connection.uuid}] Groq stream completed generation={generation_id} "
            f"response={_summarize_text_for_log(ai_response)}"
        )
        
        # Enhanced conversation ending detection
        callstatus = "continue"
        
        # Check user query for ending intent using dedicated function
        if detect_conversation_ending_intent(query):
            callstatus = "endconversation"
            connection.logger.info(f"[{connection.uuid}] Conversation ending detected from user query")
        
        # Also check AI response for ending patterns
        ai_response_lower = ai_response.lower()
        ending_ai_patterns = ["goodbye", "bye", "thank you for calling", "have a great day", "take care", "see you later"]
        if any(pattern in ai_response_lower for pattern in ending_ai_patterns):
            callstatus = "endconversation"
            connection.logger.info(f"[{connection.uuid}] Conversation ending detected from AI response")
        
        result = {
            "query": query,
            "predicted_intent": "ai_response",
            "intent_explanation": "Groq AI generated response",
            "action_response": ai_response,
            "callstatus": callstatus,
            "status": "Success"
        }
        if stream_to_tts:
            result["streamed_chunks"] = async_chunks_sent
        connection.metrics["llm_turns"] += 1
        connection.logger.info(
            f"[{connection.uuid}] groq_ai_response returning "
            f"status={result['status']} callstatus={callstatus} streamed_chunks={async_chunks_sent}"
        )
        return result

    except asyncio.CancelledError:
        connection.logger.info(f"[{connection.uuid}] Groq AI request cancelled generation={generation_id}")
        raise
    except Exception as e:
        connection.logger.error(f"[{connection.uuid}] Groq AI error: {e}")
        default_response["status"] = "ProviderError"
        return default_response


# ---------------------------
# Logging Interaction
# ---------------------------

def log_interaction(connection, role: str, content: str):
    """Log the interaction and update cost estimates."""
    try:
        stored_content = _clip_message_log_content(content)
        interaction_log = {
            "uuid": connection.uuid or "",
            "role": role,
            "content": stored_content,
        }
        interaction_log.update(calculate_metrics_and_pricing(role, stored_content, model=connection.llm_model))
        if role == "system":
            connection.estimated_cost += interaction_log["costByToken"]
        elif role == "user":
            connection.estimated_cost += interaction_log["costBySecond"] + interaction_log["costByToken"]
        elif role == "assistant":
            connection.estimated_cost += interaction_log["costByToken"] + interaction_log["costByCharacter"]

        connection.logger.debug(interaction_log)
        if connection.log_file:
            append_transcription(connection.log_file, interaction_log)
        connection.message_log.append(interaction_log)
    except Exception as e:
        connection.logger.error(f"[{connection.uuid}] Error in log_interaction: {e}")
        # Don't let logging errors break the voicebot

# ---------------------------
# Background Worker Functions (Azure)
# ---------------------------

def contains_hindi(text: str) -> bool:
    """
    Check if the text contains any Hindi characters (Unicode range 0900–097F).
    """
    return any('\u0900' <= char <= '\u097F' for char in text)

async def tts_worker(connection):
    """
    Process messages from the TTS queue and send synthesized audio over the WebSocket
    using Azure Text-to-Speech. For Hindi text, wrap it in SSML to explicitly specify
    the language and voice.
    """
    azure_cfg = connection.azure_speech_settings or _resolve_azure_speech_settings()
    speech_key = azure_cfg.get("speech_key")
    speech_region = azure_cfg.get("speech_region")
    if not speech_key or not speech_region:
        connection.logger.error("Azure Speech credentials are not set.")
        return

    synthesizer = None
    voice_name = None
    tts_output_is_mulaw = False
    tts_output_sample_rate = 8000
    tts_ratecv_state = None

    def _build_synthesizer():
        nonlocal synthesizer, voice_name, tts_output_is_mulaw, tts_output_sample_rate, tts_ratecv_state
        # Create the speech configuration.
        speech_config = speechsdk.SpeechConfig(subscription=speech_key, region=speech_region)

        default_voice = azure_cfg.get("tts_voice") or "en-IN-PrabhatNeural"
        voice_name = connection.tts_voice or default_voice
        speech_config.speech_synthesis_voice_name = voice_name

        # Prefer higher-quality PCM output, then convert to bridge-friendly mulaw.
        try:
            output_format = speechsdk.SpeechSynthesisOutputFormat.Raw8Khz16BitMonoPcm
            tts_output_is_mulaw = False
            tts_output_sample_rate = 8000
            tts_ratecv_state = None
            # tts_output_is_mulaw = False
            # tts_output_sample_rate = 16000
            # tts_ratecv_state = None
        except AttributeError:
            try:
                output_format = speechsdk.SpeechSynthesisOutputFormat.Raw8Khz16BitMonoPcm
                tts_output_is_mulaw = False
                tts_output_sample_rate = 8000
                tts_ratecv_state = None
            except AttributeError:
                output_format = speechsdk.SpeechSynthesisOutputFormat.Raw8Khz8BitMonoMulaw
                tts_output_is_mulaw = True
                tts_output_sample_rate = 8000
                tts_ratecv_state = None
        speech_config.set_speech_synthesis_output_format(output_format)
        connection.logger.info(
            f"[{connection.uuid}] TTS synthesizer output format configured "
            f"mulaw={tts_output_is_mulaw} sample_rate={tts_output_sample_rate}Hz"
        )

        # Create the synthesizer with no audio_config so it returns audio data.
        synthesizer = speechsdk.SpeechSynthesizer(speech_config=speech_config, audio_config=None)

    while True:
        message = await connection.tts_queue.get()
        if message is None:
            break  # Signal to exit the worker.

        # Build synthesizer lazily (after bot settings are known)
        if synthesizer is None or (connection.tts_voice and connection.tts_voice != voice_name):
            _build_synthesizer()

        # Check if streaming is still active before processing
        if not connection.is_streaming:
            connection.logger.info(
                f"[{connection.uuid}] TTS worker: streaming stopped, discarding "
                f"message={_summarize_text_for_log(message)}"
            )
            if connection.debug_logger:
                connection.debug_logger.info(f"TTS_EVENT: message discarded - streaming stopped")
            continue

        connection.logger.info(
            f"[{connection.uuid}] TTS worker received message={_summarize_text_for_log(message)}"
        )
        if connection.debug_logger:
            connection.debug_logger.info(
                f"TTS_EVENT: message received - {_summarize_text_for_log(message)}"
            )
        connection.current_tts_message = message
        
        # Log the outgoing message.
        log_interaction(connection, "assistant", message)
        connection.last_bot_text = message
        try:
            # Send bot text to bridge for transcript logging (adapter listens for event="message")
            # This ensures the adapter transcript file is populated even for the initial welcome
            # (which otherwise is audio-only media events).
            try:
                response_event = {
                    "event": "message",
                    "text": message,
                    "stream_sid": getattr(connection, "stream_sid", None),
                }
                await connection.websocket.send(json.dumps(response_event))
                if connection.debug_logger:
                    connection.debug_logger.info(
                        f"TTS_EVENT: bot text event sent to bridge - {_summarize_text_for_log(message)}"
                    )
            except Exception as e:
                # Don't fail TTS on transcript-event errors
                connection.logger.error(
                    f"[{connection.uuid}][tts_worker] ERROR sending bot text event: {e}"
                )

            # Check if streaming is still active before synthesis
            if not connection.is_streaming:
                connection.logger.info(f"[{connection.uuid}] TTS worker: streaming stopped before synthesis, skipping message")
                if connection.debug_logger:
                    connection.debug_logger.info(f"TTS_EVENT: synthesis skipped - streaming stopped")
                continue
            
            # Use SSML when we have an explicit language or Hindi content.
            tts_lang = connection.tts_language or ("hi-IN" if contains_hindi(message) else None)
            
            loop = asyncio.get_event_loop()
            if tts_lang:
                safe_message = xml_escape(message)
                ssml = (
                    f'<speak version="1.0" xml:lang="{tts_lang}">'
                    f'<voice xml:lang="{tts_lang}" name="{voice_name}">{safe_message}</voice>'
                    f'</speak>'
                )
                connection.logger.debug("Using SSML for TTS: " + ssml)
                result = await loop.run_in_executor(None, lambda: synthesizer.speak_ssml_async(ssml).get())
            else:
                result = await loop.run_in_executor(None, lambda: synthesizer.speak_text_async(message).get())

            connection.logger.debug(f"TTS result reason: {result.reason}")
            connection.logger.debug(f"TTS error details: {result.error_details if hasattr(result, 'error_details') else 'None'}")
            
            if result.reason == speechsdk.ResultReason.SynthesizingAudioCompleted:
                audio_data = result.audio_data
                connection.logger.debug(f"[{connection.uuid}][tts_worker] Generated audio length: {len(audio_data)}")
                if connection.debug_logger:
                    connection.debug_logger.info(f"TTS_EVENT: audio synthesized - {len(audio_data)} bytes")
                
                # Check if streaming is still active before sending audio
                if connection.is_streaming:
                    connection.tts_playing = True
                    connection.last_bot_tts_ts = time.monotonic()
                    next_chunk_deadline = connection.last_bot_tts_ts
                    offset = 0
                    total = len(audio_data)
                    if tts_output_is_mulaw:
                        chunk_size = int(tts_output_sample_rate * CHUNK_MS / 1000)
                    else:
                        chunk_size = int(tts_output_sample_rate * 2 * CHUNK_MS / 1000)
                    while offset < total:
                        if not connection.is_streaming:
                            connection.logger.info(f"[{connection.uuid}][tts_worker] Streaming stopped mid-audio")
                            break
                        if not connection.tts_playing:
                            connection.logger.info(f"[{connection.uuid}][tts_worker] TTS interrupted natively, stopping iteration")
                            break
                        chunk = audio_data[offset: offset + chunk_size]
                        if not chunk:
                            break
                        payload = pcm16_to_ulaw(chunk)
                        audio_b64 = base64.b64encode(payload).decode('utf-8')
                        media_event = {
                            "event": "media",
                            "streamSid": getattr(connection, "stream_sid", None),
                            "media": {
                                "payload": audio_b64,
                                "chunk": connection.audio_chunk_counter
                            }
                        }
                        connection.audio_chunk_counter += 1
                        await connection.websocket.send(json.dumps(media_event))
                        offset += chunk_size
                        next_chunk_deadline += CHUNK_MS / 1000
                        sleep_for = next_chunk_deadline - time.monotonic()
                        if sleep_for > 0:
                            await asyncio.sleep(sleep_for)

                    # Check if hangup is pending after TTS completion
                    if connection.pending_hangup:
                        connection.logger.info(f"[{connection.uuid}][tts_worker] TTS completed, performing graceful hangup")
                        if connection.debug_logger:
                            connection.debug_logger.info(f"TTS_EVENT: TTS completed - performing hangup")
                        
                        # Schedule hangup after a brief delay to ensure audio is played
                        await asyncio.sleep(1)  # Small delay to ensure audio reaches the bridge
                        await graceful_hangup(connection)
                        return  # Exit TTS worker after hangup
                    connection.tts_playing = False
                    connection.current_tts_message = ""
                        
                else:
                    connection.logger.info(f"[{connection.uuid}][tts_worker] Streaming stopped, discarding audio chunk")
                    if connection.debug_logger:
                        connection.debug_logger.info(f"TTS_EVENT: audio discarded - streaming stopped")
                    connection.tts_playing = False
                    connection.current_tts_message = ""
                
            else:
                error_msg = getattr(result, 'error_details', 'Unknown error') if hasattr(result, 'error_details') else f"Reason: {result.reason}"
                connection.logger.error(f"[{connection.uuid}][tts_worker] Error synthesizing speech: {error_msg}")
        except Exception as e:
            connection.logger.error(f"[{connection.uuid}][tts_worker] Exception: {e}")
            connection.tts_playing = False
            connection.current_tts_message = ""

# ==================== FIXED SPEECH RECOGNITION WORKER WITH LOW LATENCY ====================
def speech_recognition_worker(speech_audio_queue: queue.Queue, connection, loop):
    """
    Run in a separate thread.
    Consume audio chunks from the (thread-safe) queue and stream them to Azure Speech-to-Text.
    When new speech is detected, the recognized callback interrupts TTS playback.
    """
    azure_cfg = connection.azure_speech_settings or _resolve_azure_speech_settings()
    speech_key = azure_cfg.get("speech_key")
    speech_region = azure_cfg.get("speech_region")
    if not speech_key or not speech_region:
        connection.logger.error(f"[{connection.uuid}] Azure Speech credentials are not set.")
        return
    
    connection.logger.info(f"[{connection.uuid}] Speech recognition worker starting...")

    speech_config = speechsdk.SpeechConfig(subscription=speech_key, region=speech_region)
    stt_lang = connection.stt_language or azure_cfg.get("speech_language") or "en-IN"
    speech_config.speech_recognition_language = stt_lang
    try:
        speech_config.enable_dictation()
    except Exception:
        pass
    try:
        speech_config.output_format = speechsdk.OutputFormat.Detailed
    except Exception:
        pass
    try:
        speech_config.set_property(
            speechsdk.PropertyId.SpeechServiceResponse_PostProcessingOption,
            "TrueText",
        )
    except Exception:
        pass
    
    # Keep segmentation responsive, but avoid chopping real caller speech into empty fragments.
    effective_silence_timeout_s = connection.silence_timeout_s
    if not effective_silence_timeout_s or effective_silence_timeout_s <= 0:
        effective_silence_timeout_s = 0.6
    try:
        ms = int(effective_silence_timeout_s * 1000)
        speech_config.set_property(speechsdk.PropertyId.Speech_SegmentationSilenceTimeoutMs, str(ms))
        speech_config.set_property(speechsdk.PropertyId.SpeechServiceConnection_InitialSilenceTimeoutMs, str(ms))
    except Exception:
        pass
    
    # Match Azure STT to the bridge-reported media format whenever possible.
    input_sample_rate = _normalize_sample_rate(
        getattr(connection, "input_sample_rate", SAMPLE_RATE),
        default=SAMPLE_RATE,
    )
    stt_stream_sample_rate = input_sample_rate
    try:
        audio_format = speechsdk.audio.AudioStreamFormat(
            samples_per_second=stt_stream_sample_rate,
            bits_per_sample=16,
            channels=1,
        )
    except Exception:
        stt_stream_sample_rate = SAMPLE_RATE
        audio_format = speechsdk.audio.AudioStreamFormat(
            samples_per_second=stt_stream_sample_rate,
            bits_per_sample=16,
            channels=1,
        )
        connection.logger.warning(
            f"[{connection.uuid}] Falling back STT stream sample rate to {stt_stream_sample_rate} Hz"
        )
    stream = speechsdk.audio.PushAudioInputStream(stream_format=audio_format)
    audio_config = speechsdk.audio.AudioConfig(stream=stream)
    recognizer = speechsdk.SpeechRecognizer(speech_config=speech_config, audio_config=audio_config)
    stt_ratecv_state = None
    stt_silence_bytes = max(2, int(stt_stream_sample_rate * 2 * CHUNK_MS / 1000))
    stt_chunk_timeout_s = max(0.08, CHUNK_MS / 1000 * 2)
    stt_idle_silence_after_s = max(0.25, effective_silence_timeout_s / 2)
    last_audio_write_ts = time.monotonic()
    silence_injected_for_idle = False
    connection.logger.info(
        f"[{connection.uuid}] STT input_sample_rate={input_sample_rate}Hz "
        f"stream_sample_rate={stt_stream_sample_rate}Hz "
        f"segmentation_timeout={effective_silence_timeout_s:.2f}s"
    )
    try:
        phrase_list = speechsdk.PhraseListGrammar.from_recognizer(recognizer)
        for phrase in getattr(connection, "stt_phrase_hints", [])[:50]:
            phrase_list.addPhrase(phrase)
    except Exception:
        pass

    last_partial_text = ""

    def recognizing_handler(evt):
        nonlocal last_partial_text
        if not evt.result:
            return
        transcript = evt.result.text.strip() if evt.result.text else ""
        transcript = _normalize_stt_transcript_text(
            transcript,
            getattr(connection, "stt_phrase_hints", []),
        )
        if not transcript:
            return
        
        connection.user_currently_speaking = True
        if connection.debug_logger:
            connection.debug_logger.info(
                f"STT_EVENT: recognizing - transcript={_summarize_text_for_log(transcript)}"
            )
        
        async def handle_partial_barge_in():
            interrupted = await _interrupt_current_tts(
                connection,
                reason="partial_stt_barge_in",
                remember_message=True,
            )
            if interrupted:
                connection.awaiting_stt_result = True
            _schedule_silence_resume(connection)

        try:
            asyncio.run_coroutine_threadsafe(handle_partial_barge_in(), loop)
        except Exception as e:
            connection.logger.error(f"[{connection.uuid}] ERROR scheduling partial interruption: {e}")

        last_partial_text = transcript
        if connection.pending_recognizing_timer:
            connection.pending_recognizing_timer.cancel()
        transcript_key = _normalize_transcript_key(transcript)
        is_live_barge_in = connection.tts_playing or connection.awaiting_stt_result
        should_dispatch_partial = (
            connection.enable_partial_llm
            and is_live_barge_in
            and len(transcript_key.split()) >= connection.partial_min_words
            and transcript_key != connection.last_partial_dispatch_key
        )
        if should_dispatch_partial:
            def dispatch_stable_partial():
                async def process_early_response():
                    try:
                        if last_partial_text.strip() != transcript.strip():
                            return
                        connection.processing_early_response = True
                        connection.last_partial_dispatch_key = transcript_key
                        await _interrupt_current_tts(connection, reason="stable_partial_response", remember_message=False)
                        await process_transcript(transcript, connection, is_partial=True)
                    except Exception as e:
                        connection.logger.error(f"[{connection.uuid}] ERROR in stable partial response: {e}")
                    finally:
                        connection.processing_early_response = False

                try:
                    asyncio.run_coroutine_threadsafe(process_early_response(), loop)
                except Exception as e:
                    connection.logger.error(f"[{connection.uuid}] ERROR scheduling stable partial response: {e}")

            connection.pending_recognizing_timer = threading.Timer(connection.partial_dispatch_delay_s, dispatch_stable_partial)
            connection.pending_recognizing_timer.daemon = True
            connection.pending_recognizing_timer.start()
        else:
            connection.pending_recognizing_timer = None

    def recognized_handler(evt):
        nonlocal last_partial_text
        # Cancel any pending timeout timer
        if connection.pending_recognizing_timer:
            connection.pending_recognizing_timer.cancel()
            connection.pending_recognizing_timer = None
        last_partial_text = ""
        
        connection.logger.debug(f"[{connection.uuid}] Recognized event received")
        if evt.result:
            connection.logger.info(
                f"[{connection.uuid}] Result reason={evt.result.reason} "
                f"text={_summarize_text_for_log(evt.result.text)}"
            )
            transcript = evt.result.text.strip() if evt.result.text else ""
            transcript = _normalize_stt_transcript_text(
                transcript,
                getattr(connection, "stt_phrase_hints", []),
            )
            if transcript:
                if _is_spurious_transcript(transcript):
                    connection.logger.info(f"[{connection.uuid}] Ignoring spurious transcript: {transcript}")
                    return
                # FIX 4: REDUCED MINIMUM CHARACTERS from 3 to 1
                min_chars = 1
                
                if connection.interrupt_sensitivity == "low":
                    min_chars = 4
                elif connection.interrupt_sensitivity == "high":
                    min_chars = 1
                
                # Reduce false barge-in from echoed bot audio during playback
                if connection.tts_playing and connection.interrupt_sensitivity != "high":
                    min_chars = max(min_chars, 5)
                    # Debounce rapid interruptions while bot is speaking
                    now_ts = time.monotonic()
                    interrupt_debounce_s = 0.5
                    if connection.interrupt_sensitivity == "low":
                        interrupt_debounce_s = 0.7
                    elif connection.interrupt_sensitivity == "high":
                        interrupt_debounce_s = 0.25
                    if now_ts - connection.last_interrupt_ts < interrupt_debounce_s and not _has_interrupt_keywords(transcript):
                        return
                    # Ignore likely echo of the last bot utterance
                    last_bot_text = connection.last_bot_text
                    if _is_likely_echo(transcript, last_bot_text) and not _has_interrupt_keywords(transcript):
                        return
                
                if len(transcript) < min_chars:
                    return
                
                # If bot just started TTS, require explicit interrupt keyword or longer transcript
                if connection.tts_playing:
                    since_tts = time.monotonic() - connection.last_bot_tts_ts
                    if since_tts < 0.3 and len(transcript.split()) < 2 and not _has_interrupt_keywords(transcript):
                        return
                
                connection.last_interrupt_ts = time.monotonic()
                connection.awaiting_stt_result = False
                connection.interrupted_tts_message = ""
                connection.user_currently_speaking = False
                connection.last_partial_dispatch_key = ""
                connection.logger.info(
                    f"[{connection.uuid}] User spoke {_summarize_text_for_log(transcript)}"
                )
                
                if connection.debug_logger:
                    connection.debug_logger.info(
                        f"STT_EVENT: recognized - transcript={_summarize_text_for_log(transcript)}"
                    )
                
                # Send transcript event to adapter (for transcript logging)
                async def send_transcript_event():
                    try:
                        transcript_event = {
                            "event": "transcript",
                            "text": transcript,
                            "stream_sid": getattr(connection, 'stream_sid', None)
                        }
                        await connection.websocket.send(json.dumps(transcript_event))
                        if connection.debug_logger:
                            connection.debug_logger.info(f"STT_EVENT: transcript event sent to adapter")
                    except Exception as e:
                        connection.logger.error(f"[{connection.uuid}] ERROR sending transcript event: {e}")
                
                async def handle_interruption():
                    await _interrupt_current_tts(
                        connection,
                        reason="user_interruption",
                        remember_message=False,
                    )
                    await send_transcript_event()
                    await process_transcript(transcript, connection)
                
                try:
                    future = asyncio.run_coroutine_threadsafe(handle_interruption(), loop)
                except Exception as e:
                    connection.logger.error(f"[{connection.uuid}] ERROR scheduling interruption handling: {e}")
            else:
                connection.logger.warning(f"[{connection.uuid}] Empty transcript received")
        else:
            connection.logger.warning(f"[{connection.uuid}] No result in recognized event")

    recognizer.recognizing.connect(recognizing_handler)
    recognizer.recognized.connect(recognized_handler)

    def canceled_handler(evt):
        connection.logger.error(f"[{connection.uuid}][speech_recognition_worker] Canceled: {evt}")

    recognizer.canceled.connect(canceled_handler)

    # Optionally log session events:
    def session_started_handler(evt):
        connection.logger.debug(f"Session started: {evt}")
    def session_stopped_handler(evt):
        connection.logger.debug(f"Session stopped: {evt}")

    recognizer.session_started.connect(session_started_handler)
    recognizer.session_stopped.connect(session_stopped_handler)

    recognizer.start_continuous_recognition()
    connection.logger.info(f"[{connection.uuid}] Speech recognition started")
    try:
        while True:
            try:
                chunk = speech_audio_queue.get(timeout=stt_chunk_timeout_s)
                if chunk is None:
                    break
                if input_sample_rate != stt_stream_sample_rate:
                    chunk, stt_ratecv_state = audioop.ratecv(
                        chunk, 2, 1, input_sample_rate, stt_stream_sample_rate, stt_ratecv_state
                    )
                stream.write(chunk)
                last_audio_write_ts = time.monotonic()
                silence_injected_for_idle = False
            except queue.Empty:
                if getattr(connection, 'conversation_active', True):
                    idle_for = time.monotonic() - last_audio_write_ts
                    if idle_for >= stt_idle_silence_after_s and not silence_injected_for_idle:
                        stream.write(b'\x00' * stt_silence_bytes)
                        silence_injected_for_idle = True
                else:
                    break
    except Exception as e:
        connection.logger.error(f"[{connection.uuid}][speech_recognition_worker] Error: {e}")
    finally:
        stream.close()
        recognizer.stop_continuous_recognition()
        connection.logger.info(f"[{connection.uuid}] Speech recognition stopped")

# ==================== FIXED process_transcript with partial support ====================
async def process_transcript(transcript: str, connection, is_partial: bool = False):
    """
    Process the recognized transcript: log it, call Groq AI,
    and if a valid reply is generated, send it via TTS.
    """
    transcript_summary = _summarize_text_for_log(transcript)
    connection.logger.info(
        f"[{connection.uuid}] Processing transcript partial={is_partial} text={transcript_summary}"
    )
    
    # Only process if conversation is active
    if not connection.conversation_active:
        connection.logger.warning(
            f"[{connection.uuid}] Conversation not active, ignoring transcript={transcript_summary}"
        )
        if connection.debug_logger:
            connection.debug_logger.info(f"LLM_EVENT: transcript ignored - conversation not active")
        return
    
    transcript_key = _claim_transcript_processing(connection, transcript, is_partial=is_partial)
    if not transcript_key:
        connection.logger.info(f"[{connection.uuid}] Skipping duplicate transcript={transcript_summary}")
        if connection.debug_logger:
            connection.debug_logger.info(
                f"LLM_EVENT: duplicate transcript skipped - {transcript_summary}"
            )
        return

    generation_id = None
    try:
        connection.active_response_task = asyncio.current_task()
        generation_id = _start_response_generation(
            connection,
            reason="partial_transcript" if is_partial else "final_transcript",
        )

        # For partial transcripts, don't log to file (only final results)
        if not is_partial:
            connection.awaiting_stt_result = False
            connection.interrupted_tts_message = ""
            connection.user_currently_speaking = False
            log_interaction(connection, "user", transcript)
        if connection.debug_logger:
            connection.debug_logger.info(
                f"LLM_EVENT: calling Groq AI generation={generation_id} transcript={transcript_summary}"
            )

        # If we already offered transfer, handle yes/no before calling LLM.
        if connection.transfer_offer_pending and not connection.transfer_initiated and not is_partial:
            if _is_affirmative(transcript):
                announce = "Sure, I will transfer your call to a human agent now."
                connection.is_streaming = True
                await connection.tts_queue.put(announce)
                await _send_transfer_event(connection, reason="caller_confirmed_transfer")
                connection.transfer_initiated = True
                return
            if _is_negative(transcript):
                connection.transfer_offer_pending = False
                reply = "Okay. Let me know if I can help with anything else."
                connection.is_streaming = True
                await connection.tts_queue.put(reply)
                return
        
        # FIX 7: REDUCED RESPONSE DELAY - only apply if configured and not partial
        if connection.response_delay_s > 0 and not is_partial:
            await asyncio.sleep(min(connection.response_delay_s, 0.2))
        
        # Add explicit error handling around Groq AI call
        try:
            ai_response = await groq_ai_response(
                transcript,
                connection,
                stream_to_tts=True,
                generation_id=generation_id,
            )
        except Exception as e:
            connection.logger.error(f"[{connection.uuid}] ERROR in groq_ai_response: {e}")
            if connection.debug_logger:
                connection.debug_logger.info(f"LLM_EVENT: ERROR in groq_ai_response: {e}")
            # Return default response
            ai_response = {
                "query": transcript,
                "predicted_intent": "error",
                "intent_explanation": f"Error: {e}",
                "action_response": "I'm sorry, I'm having trouble processing your request right now.",
                "callstatus": "continue",
                "status": "Error"
            }

        if not _response_generation_is_current(connection, generation_id):
            connection.logger.info(
                f"[{connection.uuid}] Discarding superseded response generation={generation_id}"
            )
            return
        
        content = ai_response.get("action_response", "")
        connection.logger.info(
            f"[{connection.uuid}] AI response content={_summarize_text_for_log(content)} "
            f"generation={generation_id}"
        )
        
        if content:
            reply = remove_special_characters(content)
            streamed_chunks = int(ai_response.get("streamed_chunks") or 0)

            # Normalize out-of-scope replies to a consistent transfer offer.
            if _is_out_of_scope_reply(reply) and not _is_transfer_offer(reply):
                reply = OUT_OF_SCOPE_RESPONSE
            if _is_transfer_offer(reply):
                connection.transfer_offer_pending = True

            connection.logger.info(
                f"[{connection.uuid}] Streamed response prepared for TTS "
                f"generation={generation_id} text={_summarize_text_for_log(reply)}"
            )
            if connection.debug_logger:
                connection.debug_logger.info(
                    f"LLM_EVENT: streamed response complete generation={generation_id} "
                    f"content={_summarize_text_for_log(reply)}"
                )

            # Check if conversation should end
            if ai_response.get("callstatus") == "endconversation" and not is_partial:
                connection.logger.info(f"[{connection.uuid}] Conversation ending detected - sending graceful goodbye")
                connection.conversation_active = False
                if connection.debug_logger:
                    connection.debug_logger.info(f"LLM_EVENT: conversation ending")

                # If the AI already said goodbye, don't send a second goodbye.
                if _is_goodbye_text(reply):
                    connection.pending_hangup = True
                    if connection.debug_logger:
                        connection.debug_logger.info(f"LLM_EVENT: goodbye already spoken; hangup pending")
                else:
                    # Send a final thank you message before ending
                    final_message = get_goodbye_message(connection.client_id)
                    print(f"[{connection.uuid}] Sending final message: {final_message}")
                    connection.logger.info(f"[{connection.uuid}] Sending final message: {final_message}")
                    
                    # Send final message to TTS and set pending hangup flag
                    final_reply = remove_special_characters(final_message)
                    connection.is_streaming = True
                    connection.pending_hangup = True
                    await connection.tts_queue.put(final_reply)
                    connection.logger.info(f"[{connection.uuid}] Final TTS message queued - hangup pending after completion")
                    if connection.debug_logger:
                        connection.debug_logger.info(f"LLM_EVENT: final message queued - hangup pending")
                
                # Note: Hangup will be triggered by TTS worker after completion
            else:
                # If the LLM already streamed chunks to TTS, do not enqueue the full reply again.
                if streamed_chunks <= 0:
                    connection.is_streaming = True
                    await connection.tts_queue.put(reply)
        else:
            connection.logger.warning(f"[{connection.uuid}] No content in AI response")
            if connection.debug_logger:
                connection.debug_logger.info(f"LLM_EVENT: no response generated")
                
    except asyncio.CancelledError:
        connection.logger.info(f"[{connection.uuid}] process_transcript cancelled generation={generation_id}")
        raise
    except Exception as e:
        connection.logger.error(f"[{connection.uuid}] CRITICAL ERROR in process_transcript: {e}")
        if connection.debug_logger:
            connection.debug_logger.info(f"LLM_EVENT: CRITICAL ERROR in process_transcript: {e}")
    finally:
        if getattr(connection, "active_response_task", None) is asyncio.current_task():
            connection.active_response_task = None
        _finish_transcript_processing(connection, transcript_key, remember_recent=not is_partial)

# ---------------------------
# WebSocket Connection Class
# ---------------------------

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
        self.system_prompt = None                 # Resolved system prompt for this call
        self.input_encoding = "mulaw"             # Audio encoding from bridge
        self.input_sample_rate = SAMPLE_RATE      # Sample rate reported by bridge media format
        self.tts_voice = None                     # Per-bot TTS voice
        self.tts_language = None                  # Per-bot TTS language/locale
        self.stt_language = None                  # Per-bot STT language/locale
        self.stt_started = False                  # Track STT worker start
        self.voice_settings = {}                 # Per-bot voice settings
        self.response_delay_s = 0.0              # Per-bot response delay
        self.silence_timeout_s = None            # Per-bot silence timeout
        self.interrupt_sensitivity = "medium"    # Per-bot interrupt sensitivity
        self.transfer_offer_pending = False      # Awaiting user confirmation to transfer
        self.transfer_initiated = False          # Transfer event sent
        self.tts_playing = False                # Track if bot TTS is currently playing
        self.last_interrupt_ts = 0.0            # Debounce repeated interruptions
        self.last_bot_text = ""                # Last bot utterance for echo suppression
        self.last_bot_tts_ts = 0.0             # Timestamp of last bot TTS start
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
        self.llm_max_completion_tokens = 120     # Keep replies short and production-friendly
        self.stt_phrase_hints = _extract_stt_phrase_hints(None, self.client_id)
        self.last_partial_dispatch_key = ""
        self.enable_partial_llm = False          # Safer default for production voice calls
        self.partial_min_words = 5               # Minimum stable words before partial dispatch
        self.partial_dispatch_delay_s = 0.45     # Let STT stabilize before barge-in dispatch
        self.tts_stream_min_words = 6            # Stream phrase-sized chunks to TTS a bit earlier
        self.active_response_generation = 0
        self.active_response_reason = "idle"
        self.active_response_task = None
        self.groq_api_key = _resolve_groq_api_key()
        self._groq_client = None
        self._groq_client_api_key = None
        self.azure_speech_settings = _resolve_azure_speech_settings()
        self.metrics = {
            "interruptions": 0,
            "llm_turns": 0,
            "tts_chunks_streamed": 0,
        }

async def handle_websocket_connection(websocket):
    """Handle WebSocket connection from telephony bridge."""
    connection = None
    tts_task = None
    
    try:
        connection = WebSocketConnection(websocket)
        connection.logger.info("Telephony bridge connected")
        
        # Initialize conversation as active immediately
        connection.conversation_active = True
        connection.logger.info(f"[{connection.uuid}] Conversation initialized as active")
        
        runtime_errors = _runtime_config_errors()
        azure_cfg = connection.azure_speech_settings
        connection.logger.info(
            f"[{connection.uuid}] Runtime config validated "
            f"azure_key={'set' if azure_cfg.get('speech_key') else 'missing'} "
            f"azure_region={azure_cfg.get('speech_region') or 'missing'} "
            f"groq_key={'set' if connection.groq_api_key else 'missing'}"
        )
        if runtime_errors:
            connection.logger.error(
                f"[{connection.uuid}] Missing runtime configuration: {', '.join(runtime_errors)}"
            )
            await websocket.close()
            return
        
        # Start the TTS worker.
        tts_task = asyncio.create_task(tts_worker(connection))
        loop = asyncio.get_event_loop()
        
        # Defer welcome until we receive the "start" event from adapter.
        
        async for message in websocket:
            try:
                data = json.loads(message)
                event_type = data.get('event')
                
                if event_type == 'connected':
                    connection.logger.info("Received connected event from bridge")
                    if connection.debug_logger:
                        connection.debug_logger.info(f"BRIDGE_EVENT: connected")
                    
                elif event_type == 'start':
                    start_data = data.get('start', {})
                    connection.logger.info(
                        f"Call started with start_keys={sorted(start_data.keys())}"
                    )
                    if connection.debug_logger:
                        connection.debug_logger.info(
                            f"BRIDGE_EVENT: start - keys={sorted(start_data.keys())}"
                        )
                    
                    # Extract call details
                    connection.call_uuid = start_data.get('call_sid') or start_data.get('callSid')
                    connection.client_id = start_data.get('account_sid') or start_data.get('accountSid') or 'default'
                    connection.stream_sid = data.get('stream_sid') or data.get('streamSid')
                    media_fmt = start_data.get('mediaFormat') or start_data.get('media_format') or {}
                    connection.input_encoding = _normalize_audio_encoding(str(media_fmt.get('encoding', 'mulaw')))
                    connection.input_sample_rate = _extract_media_sample_rate(media_fmt)
                    connection.logger.info(
                        f"[{connection.uuid}] Bridge media format encoding={connection.input_encoding} "
                        f"sample_rate={connection.input_sample_rate}Hz"
                    )

                    # Resolve bot prompt once per call (avoid DB hits on every LLM request)
                    custom_params = start_data.get('custom_parameters') or start_data.get('customParameters') or {}
                    connection.logger.info(
                        f"[{connection.uuid}] custom_parameters received keys={sorted(custom_params.keys())}"
                    )
                    bot_id = custom_params.get('bot_id') or custom_params.get('botId')
                    if bot_id:
                        connection.bot_id = bot_id
                        resolved_prompt, bot_voice_settings, bot_models = resolve_bot_config(bot_id)
                        if resolved_prompt:
                            connection.system_prompt = resolved_prompt
                            connection.logger.info(f"[{connection.uuid}] Loaded system prompt for bot_id={bot_id}")
                        else:
                            connection.logger.info(f"[{connection.uuid}] No system prompt found for bot_id={bot_id}")

                        # Apply bot voice settings (if provided)
                        connection.voice_settings = bot_voice_settings or {}
                        connection.stt_phrase_hints = _extract_stt_phrase_hints(connection.system_prompt, connection.client_id)
                        extra_phrase_hints = (
                            connection.voice_settings.get("stt_phrase_hints")
                            or connection.voice_settings.get("sttPhraseHints")
                            or []
                        )
                        if isinstance(extra_phrase_hints, list):
                            for phrase in extra_phrase_hints:
                                phrase_text = " ".join(str(phrase or "").strip().split())
                                if phrase_text and phrase_text not in connection.stt_phrase_hints:
                                    connection.stt_phrase_hints.append(phrase_text)
                        source = bot_voice_settings or bot_models or {}
                        if source:
                            connection.tts_voice = source.get("voice") or source.get("tts")
                            connection.tts_language = source.get("language") or connection.tts_language
                            connection.stt_language = source.get("language") or connection.stt_language
                        if bot_models:
                            connection.llm_model = "llama-3.1-8b-instant"
                            try:
                                temp_val = _get_model_setting(bot_models, "temperature", "llm_temperature")
                                if temp_val is not None:
                                    connection.llm_temperature = float(temp_val)
                            except Exception:
                                pass
                            try:
                                max_tokens_val = _get_model_setting(
                                    bot_models,
                                    "max_completion_tokens",
                                    "max_tokens",
                                    "completion_tokens",
                                    default=None,
                                )
                                if max_tokens_val is not None:
                                    connection.llm_max_completion_tokens = int(max_tokens_val)
                            except Exception:
                                pass

                        # Voice settings: greeting + response delay
                        if connection.voice_settings:
                            greeting = (
                                connection.voice_settings.get("greeting_message")
                                or connection.voice_settings.get("greetingMessage")
                            )
                            if greeting:
                                connection.voice_settings["resolved_greeting"] = greeting
                            try:
                                delay_val = connection.voice_settings.get("response_delay_seconds")
                                if delay_val is None:
                                    delay_val = connection.voice_settings.get("responseDelaySeconds")
                                if delay_val is not None:
                                    connection.response_delay_s = float(delay_val)
                            except Exception:
                                connection.response_delay_s = 0.0
                            try:
                                silence_val = connection.voice_settings.get("silence_timeout_seconds")
                                if silence_val is None:
                                    silence_val = connection.voice_settings.get("silenceTimeoutSeconds")
                                if silence_val is not None:
                                    connection.silence_timeout_s = float(silence_val)
                            except Exception:
                                connection.silence_timeout_s = None
                            sens = connection.voice_settings.get("interrupt_sensitivity") or connection.voice_settings.get("interruptSensitivity")
                            if sens:
                                connection.interrupt_sensitivity = str(sens).lower()
                            try:
                                partial_enabled = _get_model_setting(
                                    connection.voice_settings,
                                    "enable_partial_llm",
                                    "enablePartialLlm",
                                    "partial_barge_in",
                                    "partialBargeIn",
                                    default=None,
                                )
                                if partial_enabled is not None:
                                    connection.enable_partial_llm = str(partial_enabled).strip().lower() in {"1", "true", "yes", "y"}
                            except Exception:
                                pass
                            try:
                                partial_words = _get_model_setting(
                                    connection.voice_settings,
                                    "partial_min_words",
                                    "partialMinWords",
                                    default=None,
                                )
                                if partial_words is not None:
                                    connection.partial_min_words = max(3, int(partial_words))
                            except Exception:
                                pass
                            try:
                                partial_delay = _get_model_setting(
                                    connection.voice_settings,
                                    "partial_dispatch_delay_ms",
                                    "partialDispatchDelayMs",
                                    "partial_dispatch_delay_seconds",
                                    "partialDispatchDelaySeconds",
                                    default=None,
                                )
                                if partial_delay is not None:
                                    partial_delay = float(partial_delay)
                                    if partial_delay > 5:
                                        partial_delay = partial_delay / 1000.0
                                    connection.partial_dispatch_delay_s = max(0.15, min(partial_delay, 1.5))
                            except Exception:
                                pass
                            try:
                                tts_stream_words = _get_model_setting(
                                    connection.voice_settings,
                                    "tts_stream_min_words",
                                    "ttsStreamMinWords",
                                    "stream_min_words",
                                    "streamMinWords",
                                    default=None,
                                )
                                if tts_stream_words is not None:
                                    connection.tts_stream_min_words = max(3, int(tts_stream_words))
                            except Exception:
                                pass
                    else:
                        print(f"[{connection.uuid}] bot_id not provided in custom_parameters")
                        connection.logger.info(f"[{connection.uuid}] bot_id not provided in custom_parameters")
                    
                    # One place each: console logger + transcription JSON (+ call_trace if wired).
                    # Skip create_debug_log / avoid duplicate groq file when logger already exists.
                    if not getattr(connection, "logger", None):
                        create_log(connection)
                    create_json_log(connection)
                    
                    print(f"[{connection.uuid}] Call details extracted: {connection.call_uuid}, {connection.client_id}")
                    connection.logger.info(f"[{connection.uuid}] Call details extracted: {connection.call_uuid}, {connection.client_id}")
                    if connection.debug_logger:
                        connection.debug_logger.info(f"CALL_SETUP: call_uuid={connection.call_uuid}, client_id={connection.client_id}")

                    # Start speech recognition worker after we have bot settings and media format.
                    if not connection.stt_started:
                        print(f"[{connection.uuid}] Starting speech recognition worker...")
                        connection.logger.info(f"[{connection.uuid}] Starting speech recognition worker...")
                        loop.run_in_executor(None, speech_recognition_worker, connection.speech_audio_queue, connection, loop)
                        connection.stt_started = True

                    # Send welcome message after call start (ensures adapter has stream and metadata)
                    if not connection.welcome_sent:
                        welcome_message = (
                            connection.voice_settings.get("resolved_greeting")
                            or get_welcome_message(connection.client_id)
                        )
                        connection.is_streaming = True
                        connection.welcome_sent = True
                        await connection.tts_queue.put(welcome_message)
                        print(f"[{connection.uuid}] Welcome message sent after start: {welcome_message}")
                        connection.logger.info(f"[{connection.uuid}] Welcome message sent after start: {welcome_message}")
                        if connection.debug_logger:
                            connection.debug_logger.info(f"TTS_EVENT: welcome message queued - '{welcome_message}'")
                    
                elif event_type == 'media':
                    # Handle incoming audio from bridge
                    media_data = data.get('media', {})
                    audio_b64 = media_data.get('payload')
                    
                    if audio_b64:
                        try:
                            # Decode base64 audio data
                            audio_data = base64.b64decode(audio_b64)
                            if connection.input_encoding == "mulaw":
                                audio_data = ulaw_to_pcm16(audio_data)
                            if _pcm_has_speech(audio_data):
                                connection.last_user_audio_ts = time.monotonic()
                                if connection.user_currently_speaking or connection.awaiting_stt_result:
                                    _schedule_silence_resume(connection)
                            # Add to speech recognition queue (PCM16)
                            connection.speech_audio_queue.put(audio_data)
                        except Exception as e:
                            connection.logger.error(f"Error processing audio chunk: {e}")
                            print(f"[{connection.uuid}] Error processing audio chunk: {e}")
                            if connection.debug_logger:
                                connection.debug_logger.info(f"BRIDGE_EVENT: media - ERROR processing audio chunk: {e}")
                    
                elif event_type == 'dtmf':
                    # Handle DTMF events
                    dtmf_data = data.get('dtmf', {})
                    digit = dtmf_data.get('digit')
                    connection.logger.info(f"DTMF received: {digit}")
                    if connection.debug_logger:
                        connection.debug_logger.info(f"BRIDGE_EVENT: dtmf - digit={digit}")
                    
                elif event_type == 'clear':
                    if time.monotonic() < connection.ignore_bridge_clear_until_ts:
                        connection.logger.info(f"[{connection.uuid}] Ignoring echoed clear event from bridge")
                        if connection.debug_logger:
                            connection.debug_logger.info(f"BRIDGE_EVENT: clear ignored - echoed clear")
                        continue
                    # Handle clear event - stop current TTS streaming
                    connection.logger.info(f"[{connection.uuid}] Clear event received - stopping TTS streaming")
                    print(f"[{connection.uuid}] Clear event received - stopping TTS streaming")
                    if connection.debug_logger:
                        connection.debug_logger.info(f"BRIDGE_EVENT: clear - stopping TTS streaming")
                    connection.is_streaming = False
                    connection.tts_playing = False
                    # Clear any pending TTS messages
                    while not connection.tts_queue.empty():
                        try:
                            connection.tts_queue.get_nowait()
                        except asyncio.QueueEmpty:
                            break
                    
                elif event_type == 'stop':
                    # Handle call end
                    stop_data = data.get('stop', {})
                    reason = stop_data.get('reason', 'unknown')
                    connection.logger.info(f"Call ended: {reason}")
                    if connection.debug_logger:
                        connection.debug_logger.info(f"BRIDGE_EVENT: stop - reason={reason}")
                        connection.debug_logger.info(f"=== CALL DEBUG LOG ENDED ===")
                    break
                    
            except json.JSONDecodeError:
                connection.logger.warning(f"Invalid JSON received: {message}")
            except Exception as e:
                connection.logger.error(f"Error processing message: {e}")
                
    except websockets.exceptions.ConnectionClosed:
        if connection:
            connection.logger.info("WebSocket connection closed")
    except Exception as e:
        if connection:
            connection.logger.error(f"Error in WebSocket connection: {e}")
        print(f"Connection error: {e}")
    finally:
        # Signal termination to background workers.
        if connection and tts_task:
            await connection.tts_queue.put(None)
            connection.speech_audio_queue.put(None)
            await tts_task
            # Write cost/token summary into the transcription JSON (if any)
            finalize_transcription_log(getattr(connection, "log_file", None))
            connection.logger.info(
                f"Telephony bridge disconnected. Estimated cost=${connection.estimated_cost:.2f} "
                f"metrics={connection.metrics}"
            )

async def main():
    # Optionally load configuration from config.json.
    config_file = "config.json"
    if os.path.exists(config_file):
        with open(config_file, "r") as f:
            config = json.load(f)
        # If PORT is explicitly provided (e.g. PORT=9080), do not override it from config.json.
        if not os.environ.get("PORT"):
            os.environ["PORT"] = str(config["server"]["port"])
        logging.getLogger("default").info("Configuration loaded from config.json")
    # Default to 9180 because the adapter/API examples use ws://localhost:9180
    port = int(9180)
    server = await websockets.serve(handle_websocket_connection, '0.0.0.0', port)
    logging.getLogger("default").info(f"WebSocket Voice Bot server listening on port {port}")
    async with server:
        await server.serve_forever()

if __name__ == '__main__':
    logging.basicConfig(level=logging.INFO)
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("Server stopped.")