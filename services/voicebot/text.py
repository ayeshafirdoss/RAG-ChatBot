"""Text normalization, transcript dedupe, and STT helpers."""
import re
import time
import unicodedata
from typing import Optional

from services.voicebot.constants import LOG_TEXT_PREVIEW, MAX_MESSAGE_LOG_LENGTH
from services.voicebot.prompts import get_voicebot_system_prompt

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


def remove_special_characters(text: str) -> str:
    """Remove control characters without stripping multilingual text."""
    if text is None:
        return ""
    cleaned = unicodedata.normalize("NFKC", str(text))
    cleaned = re.sub(r"[\x00-\x08\x0B\x0C\x0E-\x1F\x7F]", " ", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned)
    return cleaned.strip()


def _tokenize(text: str) -> list:
    key = _normalize_transcript_key(text)
    return key.split() if key else []


def _normalize_transcript_key(text: str) -> str:
    """Build a dedupe key that preserves non-Latin scripts (Hindi, Telugu, etc.)."""
    cleaned = remove_special_characters(text).casefold()
    return re.sub(r"\s+", " ", cleaned).strip()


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


def _should_ignore_stt_echo(connection, transcript: str) -> bool:
    """Drop STT results that are likely bot audio echoed back on the caller leg."""
    if not transcript:
        return False
    if _has_interrupt_keywords(transcript):
        return False
    mute_until = getattr(connection, "stt_mute_until", 0.0)
    if time.monotonic() < mute_until:
        return True
    if connection.tts_playing and _is_likely_echo(transcript, connection.last_bot_text):
        return True
    if _is_likely_echo(transcript, connection.last_bot_text):
        if time.monotonic() - getattr(connection, "last_bot_tts_ts", 0.0) < 2.0:
            return True
    return False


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


def _is_spurious_transcript(text: str) -> bool:
    cleaned = _normalize_transcript_key(text)
    return cleaned in {"continue"}


def _extract_caller_mobile(payload: dict) -> Optional[str]:
    """Extract a normalized phone number from bridge start/custom_parameters."""
    if not isinstance(payload, dict):
        return None
    for key in (
        "from",
        "caller",
        "caller_id",
        "caller_mobile",
        "callerMobile",
        "mobile",
        "phone",
        "phone_number",
        "phoneNumber",
        "from_number",
        "fromNumber",
    ):
        value = payload.get(key)
        if not value:
            continue
        digits = re.sub(r"\D+", "", str(value))
        if len(digits) >= 7:
            return digits
    return None


def _extract_did_number(payload: dict, *, direction: Optional[str] = None) -> Optional[str]:
    """Extract DID (our number) from start/custom payload."""
    if not isinstance(payload, dict):
        return None
    preferred = (
        "to",
        "to_number",
        "toNumber",
        "called",
        "called_number",
        "did",
        "did_number",
        "trunk_did",
    )
    # Outbound: DID is usually the from/CLI we dialed with.
    if str(direction or "").lower().startswith("out"):
        preferred = (
            "from",
            "from_number",
            "fromNumber",
            "caller_id",
            "did",
            "did_number",
            "to",
            "to_number",
        )
    for key in preferred:
        value = payload.get(key)
        if not value:
            continue
        digits = re.sub(r"\D+", "", str(value))
        if len(digits) >= 3:
            return digits
    return None


def _extract_call_direction(message: dict, start_data: Optional[dict] = None) -> str:
    """Resolve incoming|outgoing from WS start envelope / start body."""
    start_data = start_data if isinstance(start_data, dict) else {}
    message = message if isinstance(message, dict) else {}
    custom = (
        start_data.get("custom_parameters")
        or start_data.get("customParameters")
        or {}
    )
    if not isinstance(custom, dict):
        custom = {}
    candidates = (
        message.get("call_type"),
        message.get("callType"),
        message.get("direction"),
        start_data.get("call_type"),
        start_data.get("callType"),
        start_data.get("direction"),
        custom.get("call_type"),
        custom.get("direction"),
    )
    for raw in candidates:
        if raw is None or str(raw).strip() == "":
            continue
        try:
            from utils.config import normalize_call_direction

            return normalize_call_direction(raw)
        except Exception:
            text = str(raw).strip().lower()
            if "out" in text:
                return "outgoing"
            if "in" in text:
                return "incoming"
    return "incoming"
