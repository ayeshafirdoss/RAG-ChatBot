"""Runtime configuration resolution (Groq, Azure)."""
import os
from typing import Optional

from utils.config import get_provider_config


def resolve_api_key_for_provider(
    provider: str,
    secret_type: str = "api_key",
    tenant_runtime: Optional[dict] = None,
    env_names: Optional[list] = None,
) -> Optional[str]:
    provider_key = str(provider or "").strip().lower()
    if tenant_runtime:
        secrets = tenant_runtime.get("secrets") or {}
        value = (secrets.get(provider_key) or {}).get(secret_type)
        if value:
            return value
    env_names = env_names or []
    for name in env_names:
        val = os.getenv(name)
        if val:
            return val
    provider_cfg = get_provider_config(provider_key)
    return provider_cfg.get(secret_type) or provider_cfg.get("api_key") or provider_cfg.get("key")

# Panel/legacy labels -> current Groq model IDs.
# Panel/legacy labels -> current Groq model IDs.
GROQ_MODEL_ALIASES = {
    "llama3-8b": "openai/gpt-oss-20b",
    "llama3-70b": "openai/gpt-oss-20b",
    "llama-3.1-8b-instant": "openai/gpt-oss-20b",
    "llama-3.1-70b-versatile": "openai/gpt-oss-20b",
    "llama-3.3-70b-versatile": "openai/gpt-oss-20b",
    "llama3-70b-8192": "openai/gpt-oss-20b",
    "mixtral-8x7b": "openai/gpt-oss-20b",
    "mixtral-8x7b-32768": "openai/gpt-oss-20b",
    "gemma-7b": "openai/gpt-oss-20b",
    "gemma2-9b-it": "openai/gpt-oss-20b",
}

DEFAULT_GROQ_MODEL = "openai/gpt-oss-20b"


def resolve_groq_model(model: Optional[str]) -> str:
    """Map UI/legacy model names to a Groq-supported model id."""
    raw = str(model or "").strip()
    if not raw:
        return DEFAULT_GROQ_MODEL
    return GROQ_MODEL_ALIASES.get(raw, raw)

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


def _resolve_sarvam_settings(voice_settings: Optional[dict] = None, models: Optional[dict] = None) -> dict:
    provider_cfg = get_provider_config("sarvam")
    voice_settings = voice_settings or {}
    models = models or {}
    return {
        "api_key": (
            os.getenv("SARVAM_API_KEY")
            or provider_cfg.get("api_key")
            or provider_cfg.get("key")
            or None
        ),
        "api_url": (
            os.getenv("SARVAM_API_URL")
            or provider_cfg.get("api_url")
            or provider_cfg.get("base_url")
            or "https://api.sarvam.ai"
        ),
        "stt_model": (
            voice_settings.get("sarvam_stt_model")
            or voice_settings.get("sarvamSttModel")
            or os.getenv("SARVAM_STT_MODEL")
            or provider_cfg.get("stt_model")
            or "saarika:v2"
        ),
        "tts_model": (
            voice_settings.get("sarvam_tts_model")
            or voice_settings.get("sarvamTtsModel")
            or os.getenv("SARVAM_TTS_MODEL")
            or provider_cfg.get("tts_model")
            or "bulbul:v3"
        ),
        "tts_voice": (
            voice_settings.get("sarvam_voice")
            or voice_settings.get("sarvamVoice")
            or voice_settings.get("voice")
            or models.get("tts")
            or os.getenv("SARVAM_TTS_VOICE")
            or provider_cfg.get("tts_voice")
            or provider_cfg.get("voice")
            or "meera"
        ),
        "language": (
            voice_settings.get("language")
            or models.get("language")
            or os.getenv("SARVAM_LANGUAGE")
            or provider_cfg.get("language")
            or "en-IN"
        ),
    }


def _runtime_config_errors() -> list:
    azure_cfg = _resolve_azure_speech_settings()
    sarvam_cfg = _resolve_sarvam_settings()
    errors = []
    if not _resolve_groq_api_key():
        errors.append("GROQ_API_KEY is not configured")

    azure_ready = bool(azure_cfg["speech_key"] and azure_cfg["speech_region"])
    sarvam_ready = bool(sarvam_cfg["api_key"])
    if not azure_ready and not sarvam_ready:
        errors.append(
            "Configure Azure Speech (AZURE_SPEECH_KEY + AZURE_SPEECH_REGION) "
            "and/or Sarvam (SARVAM_API_KEY)"
        )
    return errors


def _get_model_setting(payload: Optional[dict], *keys, default=None):
    if not isinstance(payload, dict):
        return default
    for key in keys:
        if key in payload and payload.get(key) is not None:
            return payload.get(key)
    return default
