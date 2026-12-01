import json
import logging
from typing import Any, Optional

from livekit.plugins import azure, openai, sarvam

logger = logging.getLogger(__name__)

def _resolve_env_ref(cfg: dict[str, Any], key: str) -> Optional[str]:
    """
    Resolve secrets via env var indirection to avoid putting raw keys into LiveKit tokens/metadata.
    Supported patterns:
    - <key>_env: "ENV_VAR_NAME"
    - <key>Env: "ENV_VAR_NAME"
    """
    import os
    env_name = cfg.get(f"{key}_env") or cfg.get(f"{key}Env")
    if not env_name:
        return None
    env_name = str(env_name).strip()
    if not env_name:
        return None
    return os.getenv(env_name, None)


def _loads_maybe_json(value: Any) -> dict[str, Any]:
    """
    Room attributes may contain JSON strings. Normalize to dict.
    """
    if not value:
        return {}
    if isinstance(value, dict):
        return value
    if isinstance(value, str):
        try:
            data = json.loads(value)
            return data if isinstance(data, dict) else {}
        except Exception:
            return {}
    return {}


def get_configs_from_room(ctx) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    """
    Read configs from room participant attributes.

    Expected keys (either dict or JSON string):
    - stt_config
    - llm_config
    - tts_config
    """
    attrs: dict[str, Any] = {}
    try:
        if ctx.room.local_participant and ctx.room.local_participant.attributes:
            attrs = ctx.room.local_participant.attributes
    except Exception:
        attrs = {}

    stt_cfg = _loads_maybe_json(attrs.get("stt_config"))
    llm_cfg = _loads_maybe_json(attrs.get("llm_config"))
    tts_cfg = _loads_maybe_json(attrs.get("tts_config"))

    # Voice test sessions may pass configs via room metadata (safer than relying on participant attributes).
    # This also works for SIP rooms if metadata is set by dispatch rules.
    if not stt_cfg and not llm_cfg and not tts_cfg:
        try:
            room_meta = _loads_maybe_json(getattr(ctx.room, "metadata", None))
            stt_cfg = _loads_maybe_json(room_meta.get("stt_config"))
            llm_cfg = _loads_maybe_json(room_meta.get("llm_config"))
            tts_cfg = _loads_maybe_json(room_meta.get("tts_config"))
        except Exception:
            pass
    return stt_cfg, llm_cfg, tts_cfg


def _pick_provider(cfg: dict[str, Any]) -> str:
    provider = (cfg.get("provider") or "").strip().lower()
    return provider or "openai"


def create_stt_from_config(cfg: Optional[dict[str, Any]]):
    if not cfg:
        return None
    provider = _pick_provider(cfg)
    model = cfg.get("model")
    api_key = cfg.get("api_key") or _resolve_env_ref(cfg, "api_key")
    base_url = cfg.get("base_url")
    language = cfg.get("language")

    if provider in {"openai", "groq"}:
        kwargs = {}
        if model:
            kwargs["model"] = model
        if api_key:
            kwargs["api_key"] = api_key
        if base_url:
            kwargs["base_url"] = base_url
        if not kwargs.get("api_key"):
            # Default env var fallback (resolved server-side).
            import os
            default_env = "GROQ_API_KEY" if provider == "groq" else "OPENAI_API_KEY"
            if os.getenv(default_env):
                kwargs["api_key"] = os.getenv(default_env)
        # If only provider was given, don't create a half-configured client.
        if not kwargs.get("model") and not kwargs.get("api_key") and not kwargs.get("base_url"):
            return None
        return openai.STT(**kwargs)

    if provider == "azure":
        kwargs = {}
        speech_key = cfg.get("speech_key") or _resolve_env_ref(cfg, "speech_key") or api_key
        speech_region = cfg.get("speech_region") or _resolve_env_ref(cfg, "speech_region")
        if speech_key:
            kwargs["speech_key"] = speech_key
        if speech_region:
            kwargs["speech_region"] = speech_region
        if language:
            kwargs["language"] = language
        # If nothing useful provided, let agent fall back to defaults/env.
        if not kwargs:
            return azure.STT()
        return azure.STT(**kwargs)

    logger.warning(f"Unknown STT provider in config: {provider}")
    return None


def create_llm_from_config(cfg: Optional[dict[str, Any]]):
    if not cfg:
        return None
    provider = _pick_provider(cfg)
    model = cfg.get("model")
    api_key = cfg.get("api_key") or _resolve_env_ref(cfg, "api_key")
    base_url = cfg.get("base_url")

    if provider in {"openai", "groq"}:
        kwargs = {}
        if model:
            kwargs["model"] = model
        if api_key:
            kwargs["api_key"] = api_key
        if base_url:
            kwargs["base_url"] = base_url
        if not kwargs.get("api_key"):
            import os
            default_env = "GROQ_API_KEY" if provider == "groq" else "OPENAI_API_KEY"
            if os.getenv(default_env):
                kwargs["api_key"] = os.getenv(default_env)
        if not kwargs.get("model") and not kwargs.get("api_key") and not kwargs.get("base_url"):
            return None
        return openai.LLM(**kwargs)

    logger.warning(f"Unknown LLM provider in config: {provider}")
    return None


def create_tts_from_config(cfg: Optional[dict[str, Any]]):
    if not cfg:
        return None
    provider = _pick_provider(cfg)

    if provider == "azure":
        voice = cfg.get("voice")
        if not voice:
            return None
        kwargs = {"voice": voice}
        speech_key = cfg.get("speech_key") or _resolve_env_ref(cfg, "speech_key")
        speech_region = cfg.get("speech_region") or _resolve_env_ref(cfg, "speech_region")
        if speech_key:
            kwargs["speech_key"] = speech_key
        if speech_region:
            kwargs["speech_region"] = speech_region
        if cfg.get("api_key") and not cfg.get("speech_key"):
            # Allow api_key alias for Azure speech key.
            kwargs["speech_key"] = cfg.get("api_key")
        return azure.TTS(**kwargs)

    if provider == "sarvam":
        voice = cfg.get("voice") or cfg.get("speaker")
        if not voice:
            return None
        kwargs = {
            "speaker": voice,
            "target_language_code": cfg.get("language") or "en-IN",
            "model": cfg.get("model") or "bulbul:v3",
        }
        api_key = cfg.get("api_key") or _resolve_env_ref(cfg, "api_key")
        if api_key:
            kwargs["api_key"] = api_key
        else:
            import os
            if os.getenv("SARVAM_API_KEY"):
                kwargs["api_key"] = os.getenv("SARVAM_API_KEY")
        return sarvam.TTS(**kwargs)

    logger.warning(f"Unknown TTS provider in config: {provider}")
    return None
