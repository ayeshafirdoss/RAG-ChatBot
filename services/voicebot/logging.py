"""Call logging, transcription files, and cost metrics."""
import json
import logging
import os
import sys
from collections import Counter
from datetime import datetime

import pytz

from services.voicebot.constants import LOG_TEXT_PREVIEW, MODEL_TOKEN_PRICING_PER_MILLION
from services.voicebot.text import _clip_message_log_content

_STDIO_LOGGING_CONFIGURED = False


def setup_stdio_logging(level: int = logging.INFO) -> None:
    """Mirror voicebot logs to stdout so systemd captures them in journalctl."""
    global _STDIO_LOGGING_CONFIGURED
    root = logging.getLogger()
    root.setLevel(level)
    formatter = logging.Formatter("%(levelname)s:%(name)s:%(message)s")
    if not _STDIO_LOGGING_CONFIGURED:
        root.handlers = [h for h in root.handlers if not isinstance(h, logging.StreamHandler)]
        stream_handler = logging.StreamHandler(sys.stdout)
        stream_handler.setFormatter(formatter)
        root.addHandler(stream_handler)
        for noisy_logger in ("websockets", "websockets.server", "azure", "httpx", "httpcore"):
            logging.getLogger(noisy_logger).setLevel(logging.WARNING)
        _STDIO_LOGGING_CONFIGURED = True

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


def _scoped_voicebot_dir(connection, *, when=None, debug: bool = False) -> str:
    now = when or datetime.now()
    phone = getattr(connection, "caller_mobile", None) or "unknown"
    try:
        from utils.config import build_voicebot_call_log_dir

        return build_voicebot_call_log_dir(
            tenant_id=getattr(connection, "tenant_id", None),
            direction=getattr(connection, "call_direction", None),
            did=getattr(connection, "did_number", None),
            phone=phone,
            when=now,
        )
    except Exception:
        current_month = f"{now.year}-{now.month:02d}"
        current_date = f"{now.year}-{now.month:02d}-{now.day:02d}"
        base = "/var/www/html/livekit/logs/voice_bot"
        if debug:
            base = f"{base}/debug"
        return os.path.join(
            base,
            str(getattr(connection, "tenant_id", None) or "unknown"),
            str(getattr(connection, "call_direction", None) or "incoming"),
            str(getattr(connection, "did_number", None) or "unknown"),
            current_month,
            current_date,
        )


def create_log(connection):
    """Set up a file logger for this connection."""
    now = datetime.now()
    primary_dir = _scoped_voicebot_dir(connection, when=now)
    fallback_dir = os.path.join(
        "/var/www/html/livekit/logs/voice_bot",
        str(getattr(connection, "tenant_id", None) or "unknown"),
        str(getattr(connection, "call_direction", None) or "incoming"),
        str(getattr(connection, "did_number", None) or "unknown"),
        f"{now.year}-{now.month:02d}",
        f"{now.year}-{now.month:02d}-{now.day:02d}",
    )
    log_directory = primary_dir
    try:
        os.makedirs(log_directory, exist_ok=True)
    except Exception:
        log_directory = fallback_dir
        os.makedirs(log_directory, exist_ok=True)
    log_file = os.path.join(log_directory, "voicebot_groq.log")
    connection.log_file = log_file

    logger_obj = logging.getLogger(connection.uuid if connection.uuid else "default")
    logger_obj.setLevel(logging.DEBUG)
    # Clear existing handlers if any:
    if logger_obj.hasHandlers():
        logger_obj.handlers.clear()
    try:
        fh = logging.FileHandler(log_file)
    except Exception:
        os.makedirs(fallback_dir, exist_ok=True)
        log_file = os.path.join(fallback_dir, "voicebot_groq.log")
        connection.log_file = log_file
        fh = logging.FileHandler(log_file)
    formatter = logging.Formatter('[%(asctime)s][%(levelname)s] %(message)s', datefmt='%Y-%m-%d %H:%M:%S')
    fh.setFormatter(formatter)
    logger_obj.addHandler(fh)
    logger_obj.propagate = True
    connection.logger = logger_obj


def create_debug_log(connection):
    """Create a debug log file for this call with only essential flow events."""
    now = datetime.now()
    primary_dir = _scoped_voicebot_dir(connection, when=now, debug=True)
    fallback_dir = os.path.join(
        "/var/www/html/livekit/logs/voice_bot/debug",
        str(getattr(connection, "tenant_id", None) or "unknown"),
        str(getattr(connection, "call_direction", None) or "incoming"),
        str(getattr(connection, "did_number", None) or "unknown"),
        f"{now.year}-{now.month:02d}",
        f"{now.year}-{now.month:02d}-{now.day:02d}",
    )
    log_directory = primary_dir
    try:
        os.makedirs(log_directory, exist_ok=True)
    except Exception:
        log_directory = fallback_dir
        os.makedirs(log_directory, exist_ok=True)
    debug_log_file = os.path.join(log_directory, f"debug_{connection.uuid}.log")
    
    # Create a separate logger for debug events
    debug_logger = logging.getLogger(f"debug_{connection.uuid}")
    debug_logger.setLevel(logging.INFO)
    # Clear existing handlers if any:
    if debug_logger.hasHandlers():
        debug_logger.handlers.clear()

    try:
        debug_fh = logging.FileHandler(debug_log_file)
    except Exception:
        os.makedirs(fallback_dir, exist_ok=True)
        debug_log_file = os.path.join(fallback_dir, f"debug_{connection.uuid}.log")
        debug_fh = logging.FileHandler(debug_log_file)
    # Format string with milliseconds (no slicing needed - Formatter handles it)
    debug_formatter = logging.Formatter('[%(asctime)s] %(message)s', datefmt='%Y-%m-%d %H:%M:%S.%f')
    debug_fh.setFormatter(debug_formatter)
    debug_logger.addHandler(debug_fh)
    
    connection.debug_logger = debug_logger
    connection.debug_log_file = debug_log_file
    
    # Log initial call info
    debug_logger.info(f"=== CALL DEBUG LOG STARTED ===")
    debug_logger.info(f"Call UUID: {connection.uuid}")
    debug_logger.info(f"Client ID: {connection.client_id}")
    debug_logger.info(f"Start Time: {get_indian_time()}")
    debug_logger.info(f"=== FLOW EVENTS ===")
    
    return debug_log_file


def create_json_log(connection):
    """Create a JSON log file for transcriptions."""
    now = datetime.now()
    phone = getattr(connection, "caller_mobile", None) or "unknown"
    try:
        from utils.config import build_transcription_json_log_dir

        primary_dir = build_transcription_json_log_dir(
            tenant_id=getattr(connection, "tenant_id", None),
            direction=getattr(connection, "call_direction", None),
            did=getattr(connection, "did_number", None),
            phone=phone,
            when=now,
        )
    except Exception:
        current_month = f"{now.year}-{now.month:02d}"
        current_date = now.strftime("%Y-%m-%d")
        primary_dir = os.path.join("/var/www/html/voicebot_transcriptions", current_month, current_date)
    fallback_dir = os.path.join(
        os.path.dirname(os.path.dirname(os.path.dirname(__file__))),
        "logs",
        "voice_bot_transcriptions",
        str(getattr(connection, "tenant_id", None) or "unknown"),
        str(getattr(connection, "call_direction", None) or "incoming"),
        str(getattr(connection, "did_number", None) or "unknown"),
        f"{now.year}-{now.month:02d}",
        now.strftime("%Y-%m-%d"),
    )
    log_directory = primary_dir
    try:
        os.makedirs(log_directory, exist_ok=True)
    except PermissionError:
        log_directory = fallback_dir
        os.makedirs(log_directory, exist_ok=True)
        connection.logger.warning(
            f"[{connection.uuid}] Using fallback transcription log dir: {log_directory}"
        )
    log_file = os.path.join(log_directory, f"transcription_{connection.uuid}.json")
    if not os.path.exists(log_file):
        json_data = generate_json_data(connection.uuid, get_indian_time())
        with open(log_file, "w") as f:
            json.dump(json_data, f, indent=2)
    connection.log_file = log_file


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
