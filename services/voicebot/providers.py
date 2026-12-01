"""Resolve per-bot STT/TTS provider settings."""
from __future__ import annotations

from typing import Optional

from services.voice_catalog import get_global_stt_config, get_tenant_stt_config, resolve_bot_voice_entry
from services.voicebot.config import _resolve_sarvam_settings


def _is_truthy(value) -> bool:
    if value is None:
        return False
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in {"1", "true", "yes", "y", "on"}


def _normalize_provider(value: Optional[str], default: str = "azure") -> str:
    raw = str(value or default).strip().lower()
    if raw in {"sarvam", "sarvam ai", "sarvam-ai"}:
        return "sarvam"
    if raw in {"azure", "azure speech", "microsoft", "azure tts"}:
        return "azure"
    return raw or default


def apply_speech_providers(connection, voice_settings=None, models=None) -> None:
    """Apply tenant STT (when configured) and per-bot TTS from selected voice."""
    voice_settings = voice_settings if voice_settings is not None else (connection.voice_settings or {})
    models = models or {}

    tenant_id = getattr(connection, "tenant_id", None)
    if tenant_id:
        global_stt = get_tenant_stt_config(tenant_id)
    else:
        global_stt = get_global_stt_config()
    connection.stt_provider = _normalize_provider(global_stt.get("provider"), default="azure")
    if global_stt.get("language") and not connection.stt_language:
        connection.stt_language = global_stt.get("language")

    # Per-bot STT override from models / voice_settings (beats tenant default).
    bot_stt = (
        models.get("stt_provider")
        or models.get("sttProvider")
        or voice_settings.get("stt_provider")
        or voice_settings.get("sttProvider")
    )
    if bot_stt:
        connection.stt_provider = _normalize_provider(bot_stt, default=connection.stt_provider)

    voice_entry = resolve_bot_voice_entry(voice_settings, models)
    if voice_entry:
        connection.tts_provider = _normalize_provider(voice_entry.get("tts_provider"), default="azure")
        if voice_entry.get("tts_voice"):
            connection.tts_voice = voice_entry.get("tts_voice")
        if voice_entry.get("language"):
            connection.tts_language = voice_entry.get("language")
        if voice_entry.get("id"):
            connection.voice_settings = {**voice_settings, "voice_id": voice_entry.get("id")}
        sarvam_flag = voice_entry.get("sarvam_enabled")
    else:
        sarvam_flag = (
            voice_settings.get("sarvam_enabled")
            or voice_settings.get("sarvamEnabled")
            or models.get("sarvam_enabled")
            or models.get("sarvamEnabled")
        )
        if _is_truthy(sarvam_flag):
            connection.tts_provider = "sarvam"
        else:
            connection.tts_provider = _normalize_provider(
                models.get("tts_provider") or voice_settings.get("tts_provider"),
                default="azure",
            )

    # Arabic / non-Indic TTS languages must not sit on Sarvam STT (tenant default).
    # Sarvam is excellent for Indian locales; Azure handles ar-* (and similar) better.
    speak_lang = str(
        connection.stt_language
        or connection.tts_language
        or models.get("language")
        or voice_settings.get("language")
        or ""
    ).strip().lower()
    if speak_lang.startswith("ar") and connection.stt_provider == "sarvam" and not bot_stt:
        connection.stt_provider = "azure"
        connection.logger.info(
            f"[{connection.uuid}] STT forced to azure for language={speak_lang} (not Sarvam-friendly)"
        )

    bot_wants_sarvam = _is_truthy(sarvam_flag) or getattr(connection, "tts_provider", "") == "sarvam"
    azure_cfg = getattr(connection, "azure_speech_settings", None) or {}
    azure_ready = bool(azure_cfg.get("speech_key") and azure_cfg.get("speech_region"))
    if (
        bot_wants_sarvam
        and connection.stt_provider == "azure"
        and not models.get("stt_provider")
        and not voice_settings.get("stt_provider")
        and (not tenant_id or not azure_ready)
    ):
        connection.stt_provider = "sarvam"

    connection.sarvam_settings = _resolve_sarvam_settings(voice_settings, models)
    if voice_entry:
        if voice_entry.get("tts_model"):
            connection.sarvam_settings["tts_model"] = voice_entry.get("tts_model")
        if voice_entry.get("tts_voice"):
            connection.sarvam_settings["tts_voice"] = voice_entry.get("tts_voice")
        if voice_entry.get("language"):
            connection.sarvam_settings["language"] = voice_entry.get("language")
        if global_stt.get("model") and connection.stt_provider == "sarvam":
            connection.sarvam_settings["stt_model"] = global_stt.get("model")

    connection.logger.info(
        f"[{connection.uuid}] Speech providers stt={connection.stt_provider} "
        f"tts={connection.tts_provider} voice={connection.tts_voice or '-'} "
        f"voice_id={(voice_entry or {}).get('id', '-')} tenant={tenant_id or '-'}"
    )


def validate_connection_speech_config(connection) -> list:
    errors = []
    stt_provider = getattr(connection, "stt_provider", "azure") or "azure"
    tts_provider = getattr(connection, "tts_provider", "azure") or "azure"
    azure_cfg = connection.azure_speech_settings or {}
    sarvam_cfg = getattr(connection, "sarvam_settings", None) or {}

    if not getattr(connection, "provider_runtime", None) and not getattr(connection, "bot_id", None):
        errors.append("bot_id missing — provider credentials not loaded from DB")

    if stt_provider == "azure" or tts_provider == "azure":
        if not azure_cfg.get("speech_key"):
            errors.append("DB missing Azure speech_key for this bot/tenant")
        if not azure_cfg.get("speech_region"):
            errors.append("DB missing Azure speech_region for this bot/tenant")

    if stt_provider == "sarvam" or tts_provider == "sarvam":
        if not sarvam_cfg.get("api_key"):
            errors.append("DB missing Sarvam api_key for this bot/tenant")

    if not connection.groq_api_key:
        errors.append("DB missing LLM api_key (e.g. Groq) for this bot/tenant")

    return errors
