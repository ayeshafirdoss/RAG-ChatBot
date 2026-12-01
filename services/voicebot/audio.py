"""Audio encoding conversion and media format helpers."""
import io
import audioop
import logging
import wave
from typing import Optional

from services.voicebot.constants import SAMPLE_RATE

logger = logging.getLogger(__name__)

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


def wav_bytes_to_pcm16(wav_data: bytes, target_rate: int = SAMPLE_RATE) -> bytes:
    """Decode WAV bytes to mono PCM16, resampling to target_rate when needed."""
    buffer = io.BytesIO(wav_data)
    with wave.open(buffer, "rb") as wav_file:
        channels = wav_file.getnchannels()
        sampwidth = wav_file.getsampwidth()
        framerate = wav_file.getframerate()
        pcm = wav_file.readframes(wav_file.getnframes())

    if sampwidth != 2:
        raise ValueError(f"Unsupported WAV sample width: {sampwidth}")

    if channels > 1:
        pcm = audioop.tomono(pcm, sampwidth, 0.5, 0.5)

    if framerate != target_rate:
        logger.info("Resampling TTS audio %s Hz -> %s Hz", framerate, target_rate)
        pcm, _ = audioop.ratecv(pcm, sampwidth, 1, framerate, target_rate, None)

    return pcm


def _pcm_has_speech(pcm_data: bytes, threshold: int = 1200) -> bool:
    """Return True when the PCM chunk looks like real speech, not line noise/silence."""
    if not pcm_data:
        return False
    try:
        return audioop.rms(pcm_data, 2) >= threshold
    except Exception:
        return False


def _boost_pcm_for_stt(pcm_data: bytes, target_rms: int = 8000, max_gain: float = 30.0) -> bytes:
    """Normalize quiet telephony audio so Azure STT can detect speech sooner."""
    if not pcm_data:
        return pcm_data
    try:
        rms = audioop.rms(pcm_data, 2)
        if rms <= 0:
            return pcm_data
        if rms >= target_rms:
            return pcm_data
        gain = min(max_gain, target_rms / rms)
        return audioop.mul(pcm_data, 2, gain)
    except Exception:
        return pcm_data


def _pcm_rms(pcm_data: bytes) -> int:
    if not pcm_data:
        return 0
    try:
        return audioop.rms(pcm_data, 2)
    except Exception:
        return 0
