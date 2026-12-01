"""Apply BotConfig to a live WebSocket connection."""
from __future__ import annotations

import logging
from typing import Optional

from services.voicebot.config import _get_model_setting, resolve_groq_model
from services.voicebot.prompts import resolve_bot_config
from services.voicebot.providers import apply_speech_providers
from services.voice_catalog import apply_tenant_provider_keys
from services.voicebot.text import _extract_stt_phrase_hints
from services.bot_provider_runtime import apply_bot_provider_runtime, get_bot_provider_runtime

logger = logging.getLogger(__name__)


def _apply_tenant_runtime(connection, bot_id: Optional[str] = None) -> None:
    """Resolve tenant_id only. Secrets come from bot provider runtime (DB)."""
    tenant_id = getattr(connection, "tenant_id", None)
    # Prefer bot.tenant_id from DB so outbound/inbound works even when start meta omits tenant.
    if not tenant_id and bot_id:
        try:
            from repositories.bot_repository import BotRepository

            bot = BotRepository().get_bot(int(str(bot_id).strip()))
            if bot and bot.get("tenant_id"):
                tenant_id = str(bot["tenant_id"]).strip()
                connection.tenant_id = tenant_id
        except Exception as exc:
            logger.debug("Tenant resolve from bot_id=%s failed: %s", bot_id, exc)
    if not tenant_id and getattr(connection, "client_id", None):
        try:
            from repositories.tenant_repository import TenantRepository

            tenant_id = TenantRepository().get_tenant_id_for_client(str(connection.client_id))
            if tenant_id:
                connection.tenant_id = tenant_id
        except Exception as exc:
            logger.debug("Tenant resolve failed for client %s: %s", connection.client_id, exc)


def _apply_runtime_dynamic_variables(connection, config) -> None:
    """Resolve {{placeholders}} using call-time custom_parameters (never persist)."""
    try:
        from bot_core.dynamic_variables import (
            apply_values_to_config,
            extract_runtime_values,
            resolve_template,
        )
    except Exception as exc:
        logger.warning("Dynamic variables module unavailable: %s", exc)
        return

    custom = getattr(connection, "start_custom_parameters", None) or {}
    if not isinstance(custom, dict):
        custom = {}
    definitions = getattr(config, "dynamic_variable_definitions", None) or []
    runtime = extract_runtime_values(custom, definitions)
    values = apply_values_to_config(config, runtime_values=runtime)
    connection.system_prompt = config.resolved_system_prompt
    connection.dynamic_variable_values = values

    voice_settings = connection.voice_settings if isinstance(connection.voice_settings, dict) else {}
    greeting = voice_settings.get("greeting_message") or voice_settings.get("greetingMessage") or ""
    if greeting:
        connection.voice_settings["resolved_greeting"] = resolve_template(str(greeting), values)
    if values:
        connection.logger.info(
            "[%s] Dynamic variables resolved: %s",
            connection.uuid,
            ", ".join(f"{k}={'set' if v else 'empty'}" for k, v in values.items() if k not in ("bot_id", "bot_name", "prompt_id")),
        )


def _apply_legacy_bot_fields(
    connection,
    bot_id_int: int,
    system_prompt: Optional[str],
    voice_settings: Optional[dict],
    bot_models: Optional[dict],
) -> None:
    connection.bot_id = str(bot_id_int)
    connection.bot_config = None
    if system_prompt:
        connection.system_prompt = system_prompt

    connection.voice_settings = voice_settings or {}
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

    source = connection.voice_settings or bot_models or {}
    if source:
        connection.tts_voice = source.get("voice") or source.get("tts") or getattr(connection, "tts_voice", None)
        connection.tts_language = source.get("language") or getattr(connection, "tts_language", None)
        connection.stt_language = (
            source.get("stt_language")
            or source.get("sttLanguage")
            or getattr(connection, "stt_language", None)
        )

    if bot_models:
        requested_llm = bot_models.get("llm") or getattr(connection, "llm_model", "openai/gpt-oss-20b")
        connection.llm_model = resolve_groq_model(requested_llm)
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

    greeting = connection.voice_settings.get("greeting_message") or connection.voice_settings.get("greetingMessage")
    if greeting:
        connection.voice_settings["resolved_greeting"] = greeting

    try:
        silence_val = (
            connection.voice_settings.get("silence_timeout_seconds")
            or connection.voice_settings.get("silenceTimeoutSeconds")
        )
        connection.silence_timeout_s = (
            min(max(0.25, float(silence_val)), 0.45) if silence_val is not None else 0.35
        )
    except Exception:
        connection.silence_timeout_s = 0.35

    connection.response_delay_s = 0.0
    _apply_tenant_runtime(connection, str(bot_id_int))
    runtime = get_bot_provider_runtime(
        str(bot_id_int),
        tenant_id=getattr(connection, "tenant_id", None),
        voice_settings=voice_settings,
        models=bot_models,
    )
    if runtime:
        apply_bot_provider_runtime(connection, runtime)
    else:
        connection.logger.error(
            "[%s] No DB provider runtime for bot_id=%s", connection.uuid, bot_id_int
        )


def _apply_bot_core_config(connection, bot_id_int: int):
    from bot_core.loader import get_bot_config_loader
    from bot_core.session_state import is_appointment_booking_bot

    config = get_bot_config_loader().load(bot_id_int, channel="voice", client_id=connection.client_id)
    if not config:
        return None

    connection.bot_id = str(bot_id_int)
    connection.bot_config = config
    connection.system_prompt = config.resolved_system_prompt

    voice_settings = config.voice_settings or {}
    connection.voice_settings = voice_settings
    connection.stt_phrase_hints = _extract_stt_phrase_hints(connection.system_prompt, connection.client_id)

    extra_phrase_hints = voice_settings.get("stt_phrase_hints") or voice_settings.get("sttPhraseHints") or []
    if isinstance(extra_phrase_hints, list):
        for phrase in extra_phrase_hints:
            phrase_text = " ".join(str(phrase or "").strip().split())
            if phrase_text and phrase_text not in connection.stt_phrase_hints:
                connection.stt_phrase_hints.append(phrase_text)

    models = config.models or {}
    source = voice_settings or models
    if source:
        connection.tts_voice = source.get("voice") or source.get("tts") or connection.tts_voice
        connection.tts_language = source.get("language") or connection.tts_language
        connection.stt_language = (
            source.get("stt_language")
            or source.get("sttLanguage")
            or connection.stt_language
        )

    requested_llm = models.get("llm") or connection.llm_model or "openai/gpt-oss-20b"
    connection.llm_model = resolve_groq_model(requested_llm)
    # Prefer the smaller GPT-OSS model on voice calls. The 120B model is much slower.
    # Opt out: voice_settings.prefer_fast_llm = false / preferFastLlm = false
    prefer_fast = voice_settings.get("prefer_fast_llm")
    if prefer_fast is None:
        prefer_fast = voice_settings.get("preferFastLlm")
    if prefer_fast is None:
        prefer_fast = True
    prefer_fast_on = str(prefer_fast).strip().lower() not in {"0", "false", "no", "n", "off"}
    heavy = connection.llm_model in {
        "openai/gpt-oss-120b",
        "llama-3.3-70b-versatile",
        "llama-3.1-70b-versatile",
        "llama3-70b-8192",
    }
    if prefer_fast_on and heavy:
        connection.logger.info(
            f"[{connection.uuid}] Voice latency: using openai/gpt-oss-20b instead of {connection.llm_model} "
            f"(set voice_settings.prefer_fast_llm=false to keep the larger model)"
        )
        connection.llm_model = "openai/gpt-oss-20b"

    # Production voice defaults: lower temperature for accurate wording of numbers/names.
    try:
        temp = float(config.temperature)
    except (TypeError, ValueError):
        temp = 0.25
    connection.llm_temperature = max(0.0, min(temp, 0.35))
    try:
        max_tok = int(config.max_tokens)
    except (TypeError, ValueError):
        max_tok = 120
    # Cap for voice — enough for clear accurate sentences, not essays.
    connection.llm_max_completion_tokens = max(48, min(max_tok, 160))
    connection.tts_stream_min_words = 6

    greeting = voice_settings.get("greeting_message") or voice_settings.get("greetingMessage")
    if greeting:
        connection.voice_settings["resolved_greeting"] = greeting

    try:
        delay_val = voice_settings.get("response_delay_seconds") or voice_settings.get("responseDelaySeconds")
        # UI often stores 0.3s; keep near-zero artificial delay for live voice.
        connection.response_delay_s = max(0.0, min(float(delay_val), 0.05)) if delay_val is not None else 0.0
    except Exception:
        connection.response_delay_s = 0.0

    try:
        silence_val = voice_settings.get("silence_timeout_seconds") or voice_settings.get("silenceTimeoutSeconds")
        # Endpoint STT quickly after caller stops — do not honor multi-second panel values here.
        connection.silence_timeout_s = (
            min(max(0.25, float(silence_val)), 0.50) if silence_val is not None else 0.35
        )
    except Exception:
        connection.silence_timeout_s = 0.35

    sens = voice_settings.get("interrupt_sensitivity") or voice_settings.get("interruptSensitivity")
    if sens:
        connection.interrupt_sensitivity = str(sens).lower()

    partial_enabled = _get_model_setting(
        voice_settings,
        "enable_partial_llm",
        "enablePartialLlm",
        "partial_barge_in",
        "partialBargeIn",
        default=None,
    )
    if partial_enabled is not None:
        connection.enable_partial_llm = str(partial_enabled).strip().lower() in {"1", "true", "yes", "y"}

    if is_appointment_booking_bot(config):
        for phrase in (
            "Fernandez Hospital",
            "Bogulkunta",
            "Miyapur",
            "Necklace Road",
            "gynecologist",
            "obstetrics",
            "new patient",
            "existing patient",
            "MR number",
        ):
            if phrase not in connection.stt_phrase_hints:
                connection.stt_phrase_hints.append(phrase)

    _apply_tenant_runtime(connection, str(bot_id_int))
    runtime = get_bot_provider_runtime(
        str(bot_id_int),
        tenant_id=getattr(connection, "tenant_id", None),
        voice_settings=voice_settings,
        models=models,
    )
    if runtime:
        apply_bot_provider_runtime(connection, runtime)
    else:
        connection.logger.error(
            "[%s] No DB provider runtime for bot_id=%s", connection.uuid, bot_id_int
        )
    _apply_runtime_dynamic_variables(connection, config)
    # Refresh phrase hints after templates are personalized for this call.
    connection.stt_phrase_hints = _extract_stt_phrase_hints(connection.system_prompt, connection.client_id)
    extra_phrase_hints = voice_settings.get("stt_phrase_hints") or voice_settings.get("sttPhraseHints") or []
    if isinstance(extra_phrase_hints, list):
        for phrase in extra_phrase_hints:
            phrase_text = " ".join(str(phrase or "").strip().split())
            if phrase_text and phrase_text not in connection.stt_phrase_hints:
                connection.stt_phrase_hints.append(phrase_text)

    connection.logger.info(
        f"[{connection.uuid}] BotConfig loaded bot_id={bot_id_int} source={config.source} "
        f"tools={len(config.tools)} validations={len(config.validations)}"
    )
    return config


def _maybe_prefer_fast_llm(connection, voice_settings=None) -> None:
    """Keep voice calls on a fast model unless the bot opts out."""
    voice_settings = voice_settings if isinstance(voice_settings, dict) else (getattr(connection, "voice_settings", None) or {})
    prefer_fast = voice_settings.get("prefer_fast_llm")
    if prefer_fast is None:
        prefer_fast = voice_settings.get("preferFastLlm")
    if prefer_fast is None:
        prefer_fast = True
    prefer_fast_on = str(prefer_fast).strip().lower() not in {"0", "false", "no", "n", "off"}
    heavy = str(getattr(connection, "llm_model", "") or "") in {
        "openai/gpt-oss-120b",
        "llama-3.3-70b-versatile",
        "llama-3.1-70b-versatile",
        "llama3-70b-8192",
    }
    if prefer_fast_on and heavy:
        prev = connection.llm_model
        connection.llm_model = "openai/gpt-oss-20b"
        log = getattr(connection, "logger", logger)
        log.info(
            "[%s] Voice latency: using openai/gpt-oss-20b instead of %s "
            "(set voice_settings.prefer_fast_llm=false to keep the larger model)",
            getattr(connection, "uuid", "?"),
            prev,
        )


def load_and_apply_bot_config(connection, bot_id: str):
    try:
        bot_id_int = int(str(bot_id).strip())
    except Exception:
        logger.info("[%s] Invalid bot_id=%s", connection.uuid, bot_id)
        return None

    try:
        config = _apply_bot_core_config(connection, bot_id_int)
        if config:
            # Merge DB models/voice_settings so voice_id FROM convoxccs_bot_details is always applied.
            _, db_voice_settings, db_models = resolve_bot_config(str(bot_id_int))
            merged_vs = {**(config.voice_settings or {}), **(db_voice_settings or {})}
            merged_models = {**(config.models or {}), **(db_models or {})}
            _apply_tenant_runtime(connection, str(bot_id_int))
            runtime = get_bot_provider_runtime(
                str(bot_id_int),
                tenant_id=getattr(connection, "tenant_id", None),
                voice_settings=merged_vs,
                models=merged_models,
            )
            if runtime:
                apply_bot_provider_runtime(connection, runtime)
            # Final pass — provider runtime may re-apply a 70B model name after bot_core defaults.
            _maybe_prefer_fast_llm(connection, merged_vs)
            return config
            
    except ImportError:
        logger.info("[%s] bot_core unavailable; using BotService fallback for bot_id=%s", connection.uuid, bot_id_int)
    except Exception as exc:
        logger.warning("[%s] bot_core load failed for bot_id=%s: %s", connection.uuid, bot_id_int, exc)

    system_prompt, voice_settings, bot_models = resolve_bot_config(str(bot_id_int))
    if not system_prompt and not voice_settings and not bot_models:
        return None

    _apply_legacy_bot_fields(connection, bot_id_int, system_prompt, voice_settings, bot_models)
    _maybe_prefer_fast_llm(connection, voice_settings)
    connection.logger.info(
        f"[{connection.uuid}] Loaded bot_id={bot_id_int} via BotService fallback "
        f"prompt_len={len(system_prompt or '')}"
    )
    return None
