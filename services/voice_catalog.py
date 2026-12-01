"""Voice catalog FROM convoxccs_tts_voices DB table; STT from config/voice_catalog.json."""
from __future__ import annotations

import json
import logging
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
VOICE_CATALOG_FILE = _PROJECT_ROOT / "config" / "voice_catalog.json"


def _is_truthy(value) -> bool:
    if value is None:
        return False
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in {"1", "true", "yes", "y", "on"}


def _normalize_provider(provider: Optional[str]) -> str:
    raw = str(provider or "azure").strip().lower()
    if raw in {"sarvam", "sarvam ai", "sarvam-ai"}:
        return "sarvam"
    return "azure"


def _db_row_to_entry(row: Dict[str, Any]) -> Dict[str, Any]:
    provider = _normalize_provider(row.get("provider_name"))
    return {
        "id": row.get("voice_id"),
        "voice_id": row.get("voice_id"),
        "label": row.get("renamed_voice") or row.get("voice_id"),
        "renamed_voice": row.get("renamed_voice"),
        "tts_voice": row.get("voice_name"),
        "voice_name": row.get("voice_name"),
        "tts_provider": provider,
        "provider_name": row.get("provider_name"),
        "language": row.get("language") or "en-IN",
        "description": row.get("description") or "",
        "tts_model": row.get("tts_model"),
        "sarvam_enabled": provider == "sarvam",
        "status": row.get("status") or "active",
    }


@lru_cache(maxsize=1)
def _load_voice_catalog_file() -> Dict[str, Any]:
    try:
        if VOICE_CATALOG_FILE.exists():
            with open(VOICE_CATALOG_FILE, "r", encoding="utf-8") as handle:
                data = json.load(handle) or {}
                if isinstance(data, dict):
                    return data
    except Exception as exc:
        logger.warning("Failed to load voice catalog from %s: %s", VOICE_CATALOG_FILE, exc)
    return {"stt": {"provider": "azure", "enabled": True, "language": "en-IN"}, "voices": []}


def clear_voice_catalog_cache() -> None:
    _load_voice_catalog_file.cache_clear()


def get_global_stt_config() -> Dict[str, Any]:
    """STT provider/settings from voice_catalog.json (server-wide, not per bot)."""
    catalog = _load_voice_catalog_file()
    stt = dict(catalog.get("stt") or {})
    provider = _normalize_provider(stt.get("provider"))
    enabled = stt.get("enabled")
    if enabled is None:
        enabled = True
    return {
        "provider": provider if _is_truthy(enabled) else "azure",
        "language": stt.get("language") or "en-IN",
        "model": stt.get("model") or "saarika:v2.5",
        "label": stt.get("label") or ("Sarvam STT" if provider == "sarvam" else "Azure STT"),
        "enabled": _is_truthy(enabled),
    }


def list_voice_options() -> List[Dict[str, Any]]:
    """Active voices from DB; falls back to voice_catalog.json if table missing/empty."""
    try:
        from repositories.voice_repository import VoiceRepository

        rows = VoiceRepository().list_voices(active_only=True)
        if rows:
            return [_db_row_to_entry(row) for row in rows]
    except Exception as exc:
        logger.warning("Voice DB lookup failed, using file catalog: %s", exc)

    catalog = _load_voice_catalog_file()
    voices = catalog.get("voices") or []
    entries = []
    for voice in voices:
        if not isinstance(voice, dict) or not voice.get("id"):
            continue
        entries.append(
            {
                "id": voice.get("id"),
                "voice_id": voice.get("id"),
                "label": voice.get("label") or voice.get("id"),
                "renamed_voice": voice.get("label") or voice.get("id"),
                "tts_voice": voice.get("tts_voice") or voice.get("voice_name"),
                "voice_name": voice.get("tts_voice") or voice.get("voice_name"),
                "tts_provider": _normalize_provider(voice.get("tts_provider")),
                "provider_name": voice.get("tts_provider"),
                "language": voice.get("language") or "en-IN",
                "description": voice.get("description") or "",
                "tts_model": voice.get("tts_model"),
                "sarvam_enabled": _normalize_provider(voice.get("tts_provider")) == "sarvam",
            }
        )
    return entries


def get_voice_by_id(voice_id: Optional[str]) -> Optional[Dict[str, Any]]:
    if not voice_id:
        return None
    key = str(voice_id).strip().lower()
    try:
        from repositories.voice_repository import VoiceRepository

        row = VoiceRepository().get_by_voice_id(key)
        if row and (row.get("status") or "active") == "active":
            return _db_row_to_entry(row)
    except Exception:
        pass
    for voice in list_voice_options():
        if str(voice.get("id") or voice.get("voice_id") or "").strip().lower() == key:
            return voice
    return None


def get_voice_by_tts_voice(tts_voice: Optional[str]) -> Optional[Dict[str, Any]]:
    if not tts_voice:
        return None
    key = str(tts_voice).strip().lower()
    try:
        from repositories.voice_repository import VoiceRepository

        row = VoiceRepository().get_by_voice_name(key)
        if row:
            return _db_row_to_entry(row)
    except Exception:
        pass
    for voice in list_voice_options():
        if str(voice.get("tts_voice") or voice.get("voice_name") or "").strip().lower() == key:
            return voice
        if str(voice.get("label") or voice.get("renamed_voice") or "").strip().lower() == key:
            return voice
    return None


def resolve_bot_voice_entry(voice_settings: Optional[dict] = None, models: Optional[dict] = None) -> Optional[Dict[str, Any]]:
    voice_settings = voice_settings or {}
    models = models or {}
    voice_id = (
        models.get("voice_id")
        or models.get("voiceId")
        or voice_settings.get("voice_id")
        or voice_settings.get("voiceId")
    )
    entry = get_voice_by_id(voice_id)
    if entry:
        return entry
    return get_voice_by_tts_voice(
        models.get("voice")
        or models.get("tts")
        or voice_settings.get("voice")
    )


def get_tenant_stt_config(tenant_id: Optional[str] = None) -> Dict[str, Any]:
    """STT settings from tenant provider config, falling back to global catalog."""
    if tenant_id:
        try:
            from services.tenant_provider_service import get_tenant_provider_service

            runtime = get_tenant_provider_service().get_runtime_config(tenant_id)
            if runtime:
                provider = _normalize_provider(runtime.get("stt_provider"))
                return {
                    "provider": provider,
                    "language": runtime.get("stt_language") or "en-IN",
                    "model": runtime.get("stt_model") or "saarika:v2.5",
                    "label": f"{provider.title()} STT",
                    "enabled": True,
                    "tenant_id": tenant_id,
                }
        except Exception as exc:
            logger.warning("Tenant STT config lookup failed for %s: %s", tenant_id, exc)
    return get_global_stt_config()


def list_voice_options_for_tenant(tenant_id: Optional[str] = None) -> List[Dict[str, Any]]:
    voices = list_voice_options()
    if not tenant_id:
        return voices
    try:
        from services.tenant_provider_service import get_tenant_provider_service

        runtime = get_tenant_provider_service().get_runtime_config(tenant_id)
        if not runtime:
            return voices
        tts_provider = _normalize_provider(runtime.get("tts_provider"))
        enabled_ids = {
            str(v).strip().lower()
            for v in (runtime.get("enabled_voice_ids") or [])
            if v
        }
        filtered = []
        for voice in voices:
            voice_provider = _normalize_provider(voice.get("tts_provider") or voice.get("provider_name"))
            if voice_provider != tts_provider:
                continue
            voice_key = str(voice.get("id") or voice.get("voice_id") or "").strip().lower()
            if enabled_ids and voice_key not in enabled_ids:
                continue
            filtered.append(voice)
        return filtered or voices
    except Exception as exc:
        logger.warning("Tenant voice filter failed for %s: %s", tenant_id, exc)
        return voices


def get_voice_catalog_payload(tenant_id: Optional[str] = None) -> Dict[str, Any]:
    """API payload for bot management UI."""
    stt = get_tenant_stt_config(tenant_id)
    voices = []
    for voice in list_voice_options_for_tenant(tenant_id):
        voices.append(
            {
                "id": voice.get("id") or voice.get("voice_id"),
                "voice_id": voice.get("voice_id") or voice.get("id"),
                "label": voice.get("label") or voice.get("renamed_voice"),
                "renamed_voice": voice.get("renamed_voice") or voice.get("label"),
                "provider_name": voice.get("provider_name") or voice.get("tts_provider"),
                "voice_name": voice.get("voice_name") or voice.get("tts_voice"),
                "description": voice.get("description") or "",
                "language": voice.get("language") or "en-IN",
                "tts_provider": voice.get("tts_provider") or _normalize_provider(voice.get("provider_name")),
                "tts_voice": voice.get("tts_voice") or voice.get("voice_name"),
            }
        )
    return {"stt": stt, "voices": voices, "tenant_id": tenant_id}


def apply_tenant_provider_keys(connection, tenant_id: Optional[str] = None) -> None:
    """Overlay per-tenant API keys onto a live voicebot connection."""
    if not tenant_id:
        return
    try:
        from services.tenant_provider_service import get_tenant_provider_service

        runtime = get_tenant_provider_service().get_runtime_config(tenant_id)
    except Exception as exc:
        logger.warning("Could not load tenant provider runtime for %s: %s", tenant_id, exc)
        return
    if not runtime:
        return

    connection.tenant_id = tenant_id
    connection.tenant_provider_config = runtime
    secrets = runtime.get("secrets") or {}

    llm_provider = str(runtime.get("llm_provider") or "groq").strip().lower()
    llm_secrets = secrets.get(llm_provider) or secrets.get("groq") or {}
    if llm_secrets.get("api_key"):
        connection.groq_api_key = llm_secrets["api_key"]
        connection._groq_client = None
        connection._groq_client_api_key = None

    azure_secrets = secrets.get("azure") or {}
    if azure_secrets.get("speech_key"):
        connection.azure_speech_settings = {
            **(connection.azure_speech_settings or {}),
            "speech_key": azure_secrets.get("speech_key"),
            "speech_region": azure_secrets.get("speech_region")
            or (connection.azure_speech_settings or {}).get("speech_region"),
            "speech_language": runtime.get("stt_language")
            or (connection.azure_speech_settings or {}).get("speech_language"),
        }

    sarvam_secrets = secrets.get("sarvam") or {}
    if sarvam_secrets.get("api_key"):
        connection.sarvam_settings = {
            **(connection.sarvam_settings or {}),
            "api_key": sarvam_secrets.get("api_key"),
            "stt_model": runtime.get("stt_model") or (connection.sarvam_settings or {}).get("stt_model"),
        }

    if runtime.get("llm_model_default"):
        from services.voicebot.config import resolve_groq_model

        connection.llm_model = resolve_groq_model(runtime.get("llm_model_default"))
