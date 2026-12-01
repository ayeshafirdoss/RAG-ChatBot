"""Bot-scoped provider runtime: DB only + Redis cache by bot_id."""
from __future__ import annotations

import json
import logging
from typing import Any, Dict, List, Optional

from services.redis_service import get_redis_service

logger = logging.getLogger(__name__)

_CACHE_TTL = 300
_BOT_KEY = "bot:{bot_id}:provider_runtime"
_TENANT_BOTS_KEY = "tenant:{tenant_id}:bot_ids"


def _bot_key(bot_id: str) -> str:
    return _BOT_KEY.format(bot_id=str(bot_id).strip())


def _tenant_bots_key(tenant_id: str) -> str:
    return _TENANT_BOTS_KEY.format(tenant_id=str(tenant_id).strip())


def _redis():
    return get_redis_service().client


def invalidate_bot_provider_cache(bot_id: str) -> None:
    bot_id = str(bot_id).strip()
    try:
        _redis().delete(_bot_key(bot_id))
        logger.info("Invalidated bot provider cache bot_id=%s", bot_id)
    except Exception as exc:
        logger.warning("Failed invalidate bot provider cache %s: %s", bot_id, exc)


def invalidate_provider_cache_for_tenant(tenant_id: str) -> None:
    """Delete tenant runtime + all bot runtimes for this tenant."""
    if not tenant_id:
        return
    tenant_id = str(tenant_id).strip()
    r = _redis()
    try:
        r.delete(f"tenant:{tenant_id}:provider_runtime")
    except Exception:
        pass

    bot_ids: List[str] = []
    try:
        members = r.smembers(_tenant_bots_key(tenant_id)) or set()
        bot_ids = [m.decode() if isinstance(m, bytes) else str(m) for m in members]
    except Exception:
        bot_ids = []

    if not bot_ids:
        try:
            from repositories.bot_repository import BotRepository

            rows = BotRepository().list_bots(tenant_id=tenant_id) or []
            bot_ids = [str(b.get("bot_id")) for b in rows if b.get("bot_id") is not None]
        except Exception as exc:
            logger.debug("list bots for tenant invalidate failed: %s", exc)

    for bid in bot_ids:
        try:
            r.delete(_bot_key(bid))
        except Exception:
            pass
    logger.info(
        "Invalidated provider cache tenant=%s bot_count=%s",
        tenant_id,
        len(bot_ids),
    )


def _track_bot_for_tenant(tenant_id: Optional[str], bot_id: str) -> None:
    if not tenant_id or not bot_id:
        return
    try:
        r = _redis()
        r.sadd(_tenant_bots_key(tenant_id), str(bot_id))
        r.expire(_tenant_bots_key(tenant_id), 86400 * 7)
    except Exception:
        pass


def get_bot_provider_runtime(
    bot_id: str,
    tenant_id: Optional[str] = None,
    voice_settings: Optional[dict] = None,
    models: Optional[dict] = None,
) -> Optional[Dict[str, Any]]:
    bot_id = str(bot_id).strip()
    r = _redis()

    # 1) Redis hit — only trust entries that still look usable.
    try:
        raw = r.get(_bot_key(bot_id))
        if raw:
            data = json.loads(raw)
            secrets = (data or {}).get("secrets") or {}
            has_any_secret = any(
                isinstance(payload, dict) and any(payload.values())
                for payload in secrets.values()
            )
            # If caller supplied a tenant that disagrees with a secret-less cache, rebuild.
            cached_tid = str((data or {}).get("tenant_id") or "").strip() or None
            want_tid = str(tenant_id).strip() if tenant_id else None
            stale_tenant = bool(want_tid and cached_tid and want_tid != cached_tid)
            if has_any_secret and not stale_tenant:
                logger.info("bot provider runtime CACHE HIT bot_id=%s", bot_id)
                return data
            try:
                r.delete(_bot_key(bot_id))
            except Exception:
                pass
            logger.info(
                "bot provider runtime cache bypass bot_id=%s has_secrets=%s stale_tenant=%s",
                bot_id,
                has_any_secret,
                stale_tenant,
            )
    except Exception as exc:
        logger.debug("bot provider cache read fail bot_id=%s: %s", bot_id, exc)

    # 2) DB build (no config.json / env secrets)
    runtime = _load_runtime_from_db(
        bot_id,
        tenant_id=tenant_id,
        voice_settings=voice_settings,
        models=models,
    )
    if not runtime:
        return None

    secrets = runtime.get("secrets") or {}
    has_any_secret = any(
        isinstance(payload, dict) and any(payload.values())
        for payload in secrets.values()
    )
    # Never cache a secret-less runtime — causes warm 5-minute outages after cold miss.
    if has_any_secret:
        try:
            r.setex(_bot_key(bot_id), _CACHE_TTL, json.dumps(runtime, default=str))
            _track_bot_for_tenant(runtime.get("tenant_id"), bot_id)
            logger.info("bot provider runtime CACHE WRITE bot_id=%s", bot_id)
        except Exception as exc:
            logger.warning("bot provider cache write fail bot_id=%s: %s", bot_id, exc)
    else:
        logger.warning(
            "bot provider runtime has no secrets bot_id=%s tenant=%s — not caching",
            bot_id,
            runtime.get("tenant_id") or "-",
        )

    return runtime


def _normalize_provider(value: Optional[str], default: str = "azure") -> str:
    raw = str(value or default).strip().lower()
    if raw in {"sarvam", "sarvam ai", "sarvam-ai"}:
        return "sarvam"
    if raw in {"azure", "azure speech", "microsoft", "azure tts"}:
        return "azure"
    return raw or default


def _load_runtime_from_db(
    bot_id: str,
    tenant_id: Optional[str] = None,
    voice_settings: Optional[dict] = None,
    models: Optional[dict] = None,
) -> Optional[Dict[str, Any]]:
    from repositories.bot_repository import BotRepository
    from services.tenant_provider_service import get_tenant_provider_service
    from services.voice_catalog import resolve_bot_voice_entry

    try:
        bot = BotRepository().get_bot(int(bot_id))
    except Exception:
        bot = None
    if not bot:
        logger.error("bot provider runtime: bot_id=%s not found in DB", bot_id)
        return None

    models = models if models is not None else (bot.get("models") or {})
    voice_settings = voice_settings if voice_settings is not None else (bot.get("voice_settings") or {})
    if not isinstance(models, dict):
        models = {}
    if not isinstance(voice_settings, dict):
        voice_settings = {}

    tid = tenant_id or bot.get("tenant_id")
    tid = str(tid).strip() if tid else None

    tenant_rt = get_tenant_provider_service().get_runtime_config(tid) if tid else None
    secrets = (tenant_rt or {}).get("secrets") or {}

    voice_entry = resolve_bot_voice_entry(voice_settings, models) or {}
    voice_tts_provider = _normalize_provider(voice_entry.get("tts_provider"), default="") if voice_entry else ""

    # STT: bot explicit → tenant global → azure
    stt_provider = _normalize_provider(
        models.get("stt_provider")
        or voice_settings.get("stt_provider")
        or (tenant_rt or {}).get("stt_provider")
        or "azure"
    )

    # TTS priority:
    # 1) bot models/voice_settings explicit tts_provider or sarvam_enabled
    # 2) tenant tts_provider (so switching tenant to Sarvam is not blocked by old azure_kavya voice_id)
    # 3) selected voice catalog row
    # 4) azure
    sarvam_flag = (
        voice_settings.get("sarvam_enabled")
        or voice_settings.get("sarvamEnabled")
        or models.get("sarvam_enabled")
        or models.get("sarvamEnabled")
        or voice_entry.get("sarvam_enabled")
    )
    wants_sarvam = str(sarvam_flag).strip().lower() in {"1", "true", "yes", "y", "on"}

    explicit_tts = models.get("tts_provider") or voice_settings.get("tts_provider")
    tenant_tts = (tenant_rt or {}).get("tts_provider")
    if wants_sarvam:
        tts_provider = "sarvam"
    elif explicit_tts:
        tts_provider = _normalize_provider(explicit_tts, default="azure")
    elif tenant_tts:
        tts_provider = _normalize_provider(tenant_tts, default="azure")
    elif voice_tts_provider:
        tts_provider = voice_tts_provider
    else:
        tts_provider = "azure"

    # Voice name must match chosen TTS engine (never feed Azure Neural name to Sarvam).
    raw_voice = (
        voice_entry.get("tts_voice")
        or models.get("voice")
        or models.get("tts")
        or voice_settings.get("voice")
    )
    tts_voice = raw_voice
    tts_model = voice_entry.get("tts_model") if voice_tts_provider == tts_provider else None
    voice_id = (
        voice_entry.get("id")
        or models.get("voice_id")
        or voice_settings.get("voice_id")
    )

    if tts_provider == "sarvam":
        looks_azure = bool(raw_voice) and (
            "neural" in str(raw_voice).lower()
            or str(raw_voice).count("-") >= 2
            or str(raw_voice).lower().startswith(("en-", "hi-", "te-", "ta-", "mr-"))
        )
        voice_matches_sarvam = voice_tts_provider == "sarvam" and bool(voice_entry.get("tts_voice"))
        if not voice_matches_sarvam or looks_azure:
            # Bot still has azure_kavya while tenant TTS is Sarvam — pick first enabled Sarvam voice.
            tts_voice, tts_model, voice_id = _pick_sarvam_voice(tenant_rt, fallback_voice="meera")
        else:
            tts_voice = voice_entry.get("tts_voice")
            tts_model = voice_entry.get("tts_model") or tts_model
    elif tts_provider == "azure" and voice_tts_provider == "sarvam":
        # Opposite mismatch: keep azure defaults from models if any
        pass

    language = (
        voice_entry.get("language")
        or models.get("language")
        or voice_settings.get("language")
        or (tenant_rt or {}).get("stt_language")
        or "en-IN"
    )

    return {
        "bot_id": bot_id,
        "tenant_id": tid,
        "stt_provider": stt_provider,
        "tts_provider": tts_provider,
        "tts_voice": tts_voice,
        "stt_language": language,
        "tts_language": language,
        "stt_model": (tenant_rt or {}).get("stt_model"),
        "tts_model": tts_model,
        "llm_provider": (tenant_rt or {}).get("llm_provider")
        or models.get("llm_provider")
        or bot.get("provider")
        or "groq",
        "llm_model": models.get("llm") or (tenant_rt or {}).get("llm_model_default"),
        "voice_id": voice_id,
        "secrets": secrets,
        "source": "db",
    }


def _pick_sarvam_voice(tenant_rt: Optional[Dict[str, Any]], fallback_voice: str = "meera"):
    """Resolve a usable Sarvam speaker when bot still points at Azure voice_id."""
    enabled = []
    if tenant_rt and isinstance(tenant_rt.get("enabled_voice_ids"), list):
        enabled = [str(v).strip() for v in tenant_rt["enabled_voice_ids"] if v]

    try:
        from services.voice_catalog import get_voice_by_id, list_voice_options

        for vid in enabled:
            entry = get_voice_by_id(vid)
            if not entry:
                continue
            if _normalize_provider(entry.get("tts_provider"), default="") != "sarvam":
                continue
            return (
                entry.get("tts_voice") or fallback_voice,
                entry.get("tts_model") or "bulbul:v3",
                entry.get("id") or vid,
            )

        for voice in list_voice_options() or []:
            if _normalize_provider(voice.get("tts_provider"), default="") != "sarvam":
                continue
            return (
                voice.get("tts_voice") or fallback_voice,
                voice.get("tts_model") or "bulbul:v3",
                voice.get("id"),
            )
    except Exception as exc:
        logger.debug("Sarvam voice pick failed: %s", exc)

    return fallback_voice, "bulbul:v3", None


def apply_bot_provider_runtime(connection, runtime: Dict[str, Any]) -> None:
    """Assign DB-only provider values onto WebSocketConnection (triggers assignment logs)."""
    secrets = runtime.get("secrets") or {}
    azure = secrets.get("azure") or {}
    llm_name = str(runtime.get("llm_provider") or "groq").lower()
    groq = secrets.get(llm_name) or secrets.get("groq") or {}
    sarvam = secrets.get("sarvam") or {}

    if runtime.get("tenant_id"):
        connection.tenant_id = runtime["tenant_id"]
    connection.provider_runtime = runtime
    connection.tenant_provider_config = runtime

    connection.stt_provider = _normalize_provider(runtime.get("stt_provider"), "azure")
    connection.tts_provider = _normalize_provider(runtime.get("tts_provider"), "azure")
    if runtime.get("tts_voice"):
        connection.tts_voice = runtime["tts_voice"]
    if runtime.get("stt_language"):
        connection.stt_language = runtime["stt_language"]
    if runtime.get("tts_language"):
        connection.tts_language = runtime["tts_language"]

    if runtime.get("llm_model"):
        from services.voicebot.config import resolve_groq_model

        connection.llm_model = resolve_groq_model(runtime["llm_model"])

    # Only set if DB has the value — do not fall back to config.json/env
    if groq.get("api_key"):
        connection.groq_api_key = groq["api_key"]
        connection._groq_client = None
        connection._groq_client_api_key = None
    else:
        connection.groq_api_key = None
        connection._groq_client = None
        connection._groq_client_api_key = None

    connection.azure_speech_settings = {
        "speech_key": azure.get("speech_key") or None,
        "speech_region": azure.get("speech_region") or azure.get("region") or None,
        "speech_language": runtime.get("stt_language") or "en-IN",
        "tts_voice": runtime.get("tts_voice"),
    }
    connection.sarvam_settings = {
        "api_key": sarvam.get("api_key") or None,
        "api_url": sarvam.get("api_url") or "https://api.sarvam.ai",
        "stt_model": runtime.get("stt_model") or sarvam.get("stt_model") or "saarika:v2",
        "tts_model": runtime.get("tts_model") or sarvam.get("tts_model") or "bulbul:v3",
        "tts_voice": runtime.get("tts_voice") or sarvam.get("tts_voice"),
        "language": runtime.get("tts_language") or "en-IN",
    }

    if runtime.get("voice_id"):
        vs = dict(getattr(connection, "voice_settings", None) or {})
        vs["voice_id"] = runtime["voice_id"]
        connection.voice_settings = vs

    # Summary line always into call log (if logger is FileHandler-backed)
    log = getattr(connection, "logger", logger)
    log.info(
        "[%s] Applied DB provider runtime bot_id=%s tenant=%s stt=%s tts=%s "
        "voice=%s azure_key=%s azure_region=%s sarvam_key=%s groq_key=%s source=%s",
        getattr(connection, "uuid", "?"),
        runtime.get("bot_id"),
        runtime.get("tenant_id") or "-",
        connection.stt_provider,
        connection.tts_provider,
        connection.tts_voice or "-",
        "set" if connection.azure_speech_settings.get("speech_key") else "missing",
        connection.azure_speech_settings.get("speech_region") or "missing",
        "set" if connection.sarvam_settings.get("api_key") else "missing",
        "set" if connection.groq_api_key else "missing",
        runtime.get("source"),
    )