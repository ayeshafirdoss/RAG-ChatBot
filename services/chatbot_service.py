"""Knowledge-base chatbot service for text and voice interactions."""
from __future__ import annotations

import asyncio
import base64
import io
import logging
import os
import subprocess
import tempfile
import time
import uuid
import wave
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional

from groq import AsyncGroq

from bot_core.loader import get_bot_config_loader
from bot_core.prompt_builder import get_prompt_builder
from repositories.bot_repository import BotRepository
from repositories.tenant_repository import TenantRepository
from services.tenant_provider_service import get_tenant_provider_service
from services.voicebot.config import (
    _resolve_azure_speech_settings,
    _resolve_groq_api_key,
    _resolve_sarvam_settings,
    resolve_api_key_for_provider,
    resolve_groq_model,
)
from services.voicebot.audio import wav_bytes_to_pcm16
from services.voicebot.sarvam import SarvamSTT, SarvamTTS
from services.voice_catalog import resolve_bot_voice_entry
from services.chatbot_session_store import get_chatbot_session_store

logger = logging.getLogger(__name__)

CHAT_RUNTIME_PROMPT = (
    "CHAT MODE — THIS OVERRIDES ANY CALL / VOICE WORDING IN THE PROMPTS BELOW:\n"
    "- You are a text chatbot in a website or WhatsApp chat. You are NOT on a phone call.\n"
    "- Never say: thanks for calling, thank you for calling, call, caller, transfer this call, "
    "end the call, hang up, live agent on the line, or similar call language.\n"
    "- Prefer chat wording: thanks for messaging, happy to help, I can connect you with our bookings team.\n"
    "- Keep every reply short and conversational: usually 1–2 short sentences, at most 3.\n"
    "- Do not write long paragraphs, essays, or multi-section answers. Customer should not feel they are reading a brochure.\n"
    "- One clear question at the end when you need more detail. Do not ask several questions at once.\n"
    "- Give the key fact first (price, hours, address, phone). Skip filler and repeated disclaimers.\n"
    "- Plain text only. No markdown, bullets, numbered lists, or special symbols.\n"
    "- Use ONLY the business facts and knowledge-base context. Do not invent rates or branches.\n"
    "- Copy product, car, and place names exactly as written in the knowledge. "
    "Never join a make from one item with a model from another. "
    "If the knowledge says Nissan Sunny and Toyota Corolla, those stay two names. "
    "Do not answer Nissan Corolla."
)

# gpt-oss models spend many completion tokens on hidden reasoning; keep headroom
# so the visible answer is not truncated to an empty string.
_CHATBOT_MAX_TOKENS = int(os.getenv("CHATBOT_MAX_TOKENS", "512"))
_SESSION_TTL_MINUTES = 60
_MAX_SESSIONS = 500


@dataclass
class ChatConnection:
    """Minimal connection object for prompt builder / message history."""

    uuid: str
    bot_id: int
    bot_config: Any
    message_log: List[Dict[str, str]] = field(default_factory=list)
    logger: logging.Logger = logger
    customer_identified: bool = False
    ticket_count: Optional[int] = None
    customer_name: Optional[str] = None


@dataclass
class ChatSession:
    session_id: str
    bot_id: int
    tenant_id: str
    connection: ChatConnection
    embed_key: str = ""
    created_at: datetime = field(default_factory=datetime.utcnow)
    updated_at: datetime = field(default_factory=datetime.utcnow)


class ChatbotService:
    def __init__(self) -> None:
        self._bot_repo = BotRepository()
        self._tenant_repo = TenantRepository()
        self._session_store = get_chatbot_session_store()
        self._sessions: Dict[str, ChatSession] = {}

    def _cleanup_sessions(self) -> None:
        try:
            self._session_store.flush_expired_sessions()
        except Exception as exc:
            logger.warning("Chatbot expired session flush failed: %s", exc)

        if len(self._sessions) <= _MAX_SESSIONS:
            return
        cutoff = datetime.utcnow() - timedelta(minutes=_SESSION_TTL_MINUTES)
        stale = [sid for sid, s in self._sessions.items() if s.updated_at < cutoff]
        for sid in stale:
            session = self._sessions.pop(sid, None)
            if session:
                self._session_store.close_session(
                    sid,
                    tenant_id=session.tenant_id,
                    bot_id=session.bot_id,
                    status="expired",
                )

    def _hydrate_session(self, session_data: Dict[str, Any], bot_config: Any = None) -> Optional[ChatSession]:
        bot_id = int(session_data.get("bot_id") or 0)
        if bot_config is None:
            bot_config = get_bot_config_loader().load(bot_id, channel="voice")
        if not bot_config:
            return None

        connection = ChatConnection(
            uuid=str(session_data.get("session_id")),
            bot_id=bot_id,
            bot_config=bot_config,
            message_log=self._session_store.list_message_log(session_data),
        )
        return ChatSession(
            session_id=str(session_data.get("session_id")),
            bot_id=bot_id,
            tenant_id=str(session_data.get("tenant_id")),
            embed_key=str(session_data.get("embed_key") or ""),
            connection=connection,
        )

    def _session_owned(
        self,
        session_data: Dict[str, Any],
        *,
        bot_id: int,
        tenant_id: str,
        embed_key: Optional[str],
    ) -> bool:
        if str(session_data.get("tenant_id") or "") != str(tenant_id):
            return False
        if int(session_data.get("bot_id") or 0) != int(bot_id):
            return False
        return str(session_data.get("embed_key") or "") == str(embed_key or "")

    def _get_or_create_session(
        self,
        bot_id: int,
        tenant_id: str,
        session_id: Optional[str] = None,
        interaction_mode: Optional[str] = None,
        embed_key: Optional[str] = None,
    ) -> Optional[ChatSession]:
        self._cleanup_sessions()
        store = self._session_store
        caller_embed = str(embed_key or "")

        if session_id:
            session_data = store.get_session(session_id)
            if session_data and self._session_owned(
                session_data, bot_id=bot_id, tenant_id=tenant_id, embed_key=caller_embed
            ):
                if interaction_mode and not session_data.get("interaction_mode"):
                    session_data["interaction_mode"] = interaction_mode
                    store.save_session(session_data)
                session = self._hydrate_session(session_data)
                if session:
                    session.updated_at = datetime.utcnow()
                    self._sessions[session_id] = session
                    return session
            elif session_data:
                # Do not overwrite a session that belongs to another key or tenant.
                session_id = None

            cached = self._sessions.get(session_id) if session_id else None
            if (
                cached
                and cached.bot_id == bot_id
                and cached.tenant_id == tenant_id
                and str(cached.embed_key or "") == caller_embed
            ):
                cached.updated_at = datetime.utcnow()
                return cached

        bot = self._bot_repo.get_bot(bot_id, tenant_id=tenant_id)
        bot_name = (bot or {}).get("bot_name")
        bot_config = get_bot_config_loader().load(bot_id, channel="voice")
        if not bot_config:
            return None

        new_id = session_id or str(uuid.uuid4())
        session_data = store.create_session(
            session_id=new_id,
            tenant_id=tenant_id,
            bot_id=bot_id,
            bot_name=bot_name,
            interaction_mode=interaction_mode,
            embed_key=caller_embed,
        )
        session = self._hydrate_session(session_data, bot_config)
        if not session:
            return None
        self._sessions[new_id] = session
        return session

    def close_session(
        self,
        *,
        session_id: str,
        tenant_id: str,
        bot_id: int,
        interaction_mode: Optional[str] = None,
        embed_key: Optional[str] = None,
    ):
        if embed_key is not None:
            existing = self._session_store.get_session(session_id)
            if not existing or not self._session_owned(
                existing, bot_id=bot_id, tenant_id=tenant_id, embed_key=embed_key
            ):
                return False
        self._sessions.pop(session_id, None)
        return self._session_store.close_session(
            session_id,
            tenant_id=tenant_id,
            bot_id=bot_id,
            interaction_mode=interaction_mode,
            status="closed",
        )

    def _tenant_runtime(self, tenant_id: str) -> Optional[Dict[str, Any]]:
        try:
            return get_tenant_provider_service().get_runtime_config(tenant_id)
        except Exception as exc:
            logger.warning("Tenant runtime load failed for %s: %s", tenant_id, exc)
            return None

    def _resolve_llm_client(self, tenant_id: str, bot_config: Any) -> tuple[AsyncGroq, str]:
        runtime = self._tenant_runtime(tenant_id)
        models = bot_config.models or {}
        provider = str(models.get("llm_provider") or "groq").strip().lower()
        api_key = resolve_api_key_for_provider(
            provider,
            tenant_runtime=runtime,
            env_names=["GROQ_API_KEY", "OPENAI_API_KEY"],
        ) or _resolve_groq_api_key()
        if not api_key:
            raise ValueError("LLM API key is not configured")

        bot_model = models.get("llm") or models.get("llm_model")
        tenant_model = (runtime or {}).get("llm_model_default")
        # The model saved on the bot wins. Tenant default is only a fallback.
        model = resolve_groq_model(bot_model or tenant_model)
        logger.info(
            "Chatbot LLM model=%s source=%s bot_id=%s",
            model,
            "bot" if bot_model else "tenant" if tenant_model else "default",
            getattr(bot_config, "bot_id", None),
        )

        return AsyncGroq(api_key=api_key), model

    def _build_messages(self, connection: ChatConnection, user_text: str) -> List[Dict[str, str]]:
        bot_config = connection.bot_config
        messages = get_prompt_builder().build_system_messages(bot_config, connection, user_text)

        # Prepend and append chat mode so it wins over voice/call prompt wording.
        if messages and messages[0]["role"] == "system":
            messages[0]["content"] = f"{CHAT_RUNTIME_PROMPT}\n\n{messages[0]['content']}"
        messages.append({"role": "system", "content": CHAT_RUNTIME_PROMPT})

        for msg in connection.message_log:
            messages.append({"role": msg["role"], "content": msg["content"]})

        messages.append({"role": "user", "content": user_text})
        return messages

    async def _call_llm(
        self,
        tenant_id: str,
        connection: ChatConnection,
        user_text: str,
    ) -> tuple[str, int, int, int, dict]:
        bot_config = connection.bot_config
        client, model = self._resolve_llm_client(tenant_id, bot_config)

        prompt_start = time.perf_counter()
        messages = await asyncio.to_thread(self._build_messages, connection, user_text)
        prompt_ms = int((time.perf_counter() - prompt_start) * 1000)

        temperature = float(bot_config.temperature or 0.3)
        max_tokens = min(int(bot_config.max_tokens or 512), _CHATBOT_MAX_TOKENS)
        # Reasoning models (openai/gpt-oss-*) often consume most of max_tokens as
        # reasoning_tokens. Give them enough room for a visible answer.
        if "gpt-oss" in str(model or "").lower():
            max_tokens = max(max_tokens, min(768, _CHATBOT_MAX_TOKENS))

        start = time.perf_counter()
        completion = await client.chat.completions.create(
            model=model,
            messages=messages,
            temperature=temperature,
            max_tokens=max_tokens,
        )
        latency_ms = int((time.perf_counter() - start) * 1000)
        reply = (completion.choices[0].message.content or "").strip()
        usage = completion.usage
        prompt_tokens = int(getattr(usage, "prompt_tokens", 0) or 0) if usage else 0
        completion_tokens = int(getattr(usage, "completion_tokens", 0) or 0) if usage else 0
        tokens = int(getattr(usage, "total_tokens", 0) or 0) if usage else 0
        if tokens <= 0:
            tokens = prompt_tokens + completion_tokens

        # Retry once with a larger budget if reasoning ate the whole completion.
        if not reply and "gpt-oss" in str(model or "").lower():
            retry_tokens = min(max(max_tokens * 2, 768), 1024)
            logger.warning(
                "Chatbot empty content model=%s completion_tokens=%s; retrying max_tokens=%s",
                model,
                completion_tokens,
                retry_tokens,
            )
            retry_start = time.perf_counter()
            completion = await client.chat.completions.create(
                model=model,
                messages=messages,
                temperature=temperature,
                max_tokens=retry_tokens,
            )
            latency_ms += int((time.perf_counter() - retry_start) * 1000)
            reply = (completion.choices[0].message.content or "").strip()
            usage = completion.usage
            prompt_tokens = int(getattr(usage, "prompt_tokens", 0) or 0) if usage else prompt_tokens
            completion_tokens = int(getattr(usage, "completion_tokens", 0) or 0) if usage else completion_tokens
            tokens = int(getattr(usage, "total_tokens", 0) or 0) if usage else tokens
            if tokens <= 0:
                tokens = prompt_tokens + completion_tokens

        return reply, latency_ms, tokens, prompt_ms, {
            "prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens,
            "model": model,
        }

    async def transcribe_audio(
        self,
        tenant_id: str,
        bot_id: int,
        audio_bytes: bytes,
        filename: str = "audio.webm",
    ) -> str:
        if not audio_bytes:
            raise ValueError("Audio data is empty")

        bot = self._bot_repo.get_bot(bot_id, tenant_id=tenant_id)
        if not bot:
            raise ValueError("Bot not found")

        models = bot.get("models") or {}
        voice_settings = bot.get("voice_settings") or {}
        runtime = self._tenant_runtime(tenant_id)
        stt_provider = str(models.get("stt_provider") or "groq").strip().lower()
        language = models.get("language") or voice_settings.get("language") or "en-IN"

        if stt_provider in {"sarvam", "sarvam ai"}:
            sarvam_cfg = _resolve_sarvam_settings(voice_settings, models)
            if runtime:
                secrets = (runtime.get("secrets") or {}).get("sarvam") or {}
                if secrets.get("api_key"):
                    sarvam_cfg = {**sarvam_cfg, "api_key": secrets["api_key"]}
            api_key = sarvam_cfg.get("api_key")
            if not api_key:
                raise ValueError("Sarvam API key is not configured for STT")
            stt = SarvamSTT(
                api_key=api_key,
                api_url=sarvam_cfg.get("api_url") or "https://api.sarvam.ai",
                stt_model=sarvam_cfg.get("stt_model") or "saarika:v2.5",
            )
            pcm_bytes = await asyncio.to_thread(
                _browser_audio_to_pcm,
                audio_bytes,
                filename,
            )
            transcript = await stt.transcribe(pcm_bytes, language_code=language)
            if not transcript:
                raise ValueError("Could not transcribe audio")
            return transcript.strip()

        api_key = resolve_api_key_for_provider(
            "groq",
            tenant_runtime=runtime,
            env_names=["GROQ_API_KEY"],
        ) or _resolve_groq_api_key()
        if not api_key:
            raise ValueError("Groq API key is not configured for STT")

        stt_model = models.get("stt") or "whisper-large-v3"
        client = AsyncGroq(api_key=api_key)

        suffix = "." + (filename.rsplit(".", 1)[-1] if "." in filename else "webm")
        with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as tmp:
            tmp.write(audio_bytes)
            tmp_path = tmp.name
        try:
            with open(tmp_path, "rb") as audio_file:
                result = await client.audio.transcriptions.create(
                    file=audio_file,
                    model=stt_model,
                    language=language.split("-")[0] if language else None,
                )
            transcript = (result.text or "").strip()
        finally:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass

        if not transcript:
            raise ValueError("Could not transcribe audio")
        return transcript

    def _resolve_tts_provider(
        self,
        models: Dict[str, Any],
        voice_settings: Dict[str, Any],
        runtime: Optional[Dict[str, Any]],
    ) -> str:
        voice_entry = resolve_bot_voice_entry(voice_settings, models)
        if voice_entry and voice_entry.get("tts_provider"):
            return str(voice_entry.get("tts_provider")).strip().lower()
        sarvam_flag = (
            voice_settings.get("sarvam_enabled")
            or voice_settings.get("sarvamEnabled")
            or models.get("sarvam_enabled")
            or models.get("sarvamEnabled")
        )
        if str(sarvam_flag or "").strip().lower() in {"1", "true", "yes", "y", "on"}:
            return "sarvam"
        if models.get("tts_provider"):
            return str(models.get("tts_provider")).strip().lower()
        if runtime and runtime.get("tts_provider"):
            return str(runtime.get("tts_provider")).strip().lower()
        return "azure"

    async def synthesize_audio(
        self,
        tenant_id: str,
        bot_id: int,
        text: str,
    ) -> tuple[bytes, str]:
        if not text.strip():
            return b"", "wav"

        bot = self._bot_repo.get_bot(bot_id, tenant_id=tenant_id)
        if not bot:
            raise ValueError("Bot not found")

        models = bot.get("models") or {}
        voice_settings = bot.get("voice_settings") or {}
        runtime = self._tenant_runtime(tenant_id)
        voice_entry = resolve_bot_voice_entry(voice_settings, models)
        tts_provider = self._resolve_tts_provider(models, voice_settings, runtime)
        language = (
            (voice_entry or {}).get("language")
            or models.get("language")
            or voice_settings.get("language")
            or "en-IN"
        )

        if tts_provider in {"sarvam", "sarvam ai"}:
            sarvam_cfg = _resolve_sarvam_settings(voice_settings, models)
            if runtime:
                secrets = (runtime.get("secrets") or {}).get("sarvam") or {}
                if secrets.get("api_key"):
                    sarvam_cfg = {**sarvam_cfg, "api_key": secrets["api_key"]}
            api_key = (
                sarvam_cfg.get("api_key")
                or resolve_api_key_for_provider(
                    "sarvam",
                    tenant_runtime=runtime,
                    env_names=["SARVAM_API_KEY"],
                )
            )
            if not api_key:
                raise ValueError("Sarvam API key is not configured for TTS")
            voice = (
                (voice_entry or {}).get("tts_voice")
                or sarvam_cfg.get("tts_voice")
                or models.get("tts")
                or models.get("voice")
                or "meera"
            )
            tts_model = (
                (voice_entry or {}).get("tts_model")
                or sarvam_cfg.get("tts_model")
                or "bulbul:v3"
            )
            tts = SarvamTTS(
                api_key=api_key,
                api_url=sarvam_cfg.get("api_url") or "https://api.sarvam.ai",
                tts_model=tts_model,
            )
            pcm = await tts.synthesize(text, voice=voice, language_code=language)
            if not pcm:
                raise ValueError("Sarvam TTS synthesis failed")
            wav_bytes = _pcm_to_wav(pcm, sample_rate=8000)
            return wav_bytes, "wav"

        azure_cfg = _resolve_azure_speech_settings()
        if runtime:
            secrets = (runtime.get("secrets") or {}).get("azure") or {}
            if secrets.get("speech_key"):
                azure_cfg = {
                    **azure_cfg,
                    "speech_key": secrets.get("speech_key"),
                    "speech_region": secrets.get("speech_region") or azure_cfg.get("speech_region"),
                }
        speech_key = azure_cfg.get("speech_key") or resolve_api_key_for_provider(
            "azure",
            secret_type="speech_key",
            tenant_runtime=runtime,
            env_names=["AZURE_SPEECH_KEY"],
        )
        speech_region = azure_cfg.get("speech_region")
        if not speech_key or not speech_region:
            raise ValueError("Azure Speech credentials are not configured for TTS")

        voice_name = (
            (voice_entry or {}).get("tts_voice")
            or models.get("tts")
            or models.get("voice")
            or azure_cfg.get("tts_voice")
            or "en-IN-RehaanNeural"
        )
        audio_data = await asyncio.to_thread(
            _azure_tts_sync, text, voice_name, speech_key, speech_region
        )
        if not audio_data:
            raise ValueError("Azure TTS synthesis failed")
        return audio_data, "mp3"

    async def chat(
        self,
        bot_id: int,
        tenant_id: str,
        message: Optional[str] = None,
        audio_bytes: Optional[bytes] = None,
        audio_filename: str = "audio.webm",
        session_id: Optional[str] = None,
        include_audio: bool = True,
        interaction_mode: Optional[str] = None,
        embed_key: Optional[str] = None,
    ) -> Dict[str, Any]:
        if not self._tenant_repo.bot_belongs_to_tenant(bot_id, tenant_id):
            raise ValueError("Bot not found")

        session = self._get_or_create_session(
            bot_id,
            tenant_id,
            session_id,
            interaction_mode=interaction_mode,
            embed_key=embed_key,
        )
        if not session:
            raise ValueError("Bot not found or could not load configuration")

        connection = session.connection
        user_text = (message or "").strip()
        metrics: Dict[str, Any] = {}
        turn_started = time.perf_counter()

        if audio_bytes and not user_text:
            stt_start = time.perf_counter()
            user_text = await self.transcribe_audio(
                tenant_id, bot_id, audio_bytes, filename=audio_filename
            )
            metrics["stt_ms"] = int((time.perf_counter() - stt_start) * 1000)

        if not user_text:
            raise ValueError("Message or audio input is required")

        reply, llm_ms, tokens, prompt_ms, usage = await self._call_llm(tenant_id, connection, user_text)

        metrics.update({
            "prompt_ms": prompt_ms,
            "llm_ms": llm_ms,
            "tokens": tokens,
            "prompt_tokens": usage.get("prompt_tokens") or 0,
            "completion_tokens": usage.get("completion_tokens") or 0,
            "model": usage.get("model") or "",
        })

        audio_data = b""
        audio_format = "wav"
        if include_audio and reply:
            tts_start = time.perf_counter()
            try:
                audio_data, audio_format = await self.synthesize_audio(tenant_id, bot_id, reply)
                metrics["tts_ms"] = int((time.perf_counter() - tts_start) * 1000)
            except Exception as exc:
                logger.warning("Chatbot TTS failed bot_id=%s: %s", bot_id, exc)

        bot_response_time_ms = int((time.perf_counter() - turn_started) * 1000)
        session_data = self._session_store.get_session(session.session_id)
        if not session_data:
            session_data = {
                "session_id": session.session_id,
                "tenant_id": tenant_id,
                "bot_id": bot_id,
                "turns": [],
                "message_log": list(connection.message_log),
                "total_tokens": 0,
                "aggregate_metrics": {},
            }
        session_data = self._session_store.append_turn(
            session_data,
            user_message=user_text,
            user_input_type="voice" if audio_bytes else "text",
            bot_response=reply,
            bot_response_time_ms=bot_response_time_ms,
            metrics=metrics,
        )
        connection.message_log = self._session_store.list_message_log(session_data)
        session.updated_at = datetime.utcnow()

        result: Dict[str, Any] = {
            "session_id": session.session_id,
            "bot_id": bot_id,
            "user_message": user_text,
            "response": reply,
            "metrics": metrics,
        }

        if audio_data:
            result["audio_base64"] = base64.b64encode(audio_data).decode("ascii")
            result["audio_format"] = audio_format

        return result


def _convert_browser_audio_to_wav(audio_bytes: bytes, filename: str, sample_rate: int = 8000) -> bytes:
    """Convert browser MediaRecorder output (webm/ogg) to mono WAV for STT."""
    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else "webm"
    if ext == "wav":
        return audio_bytes

    with tempfile.NamedTemporaryFile(suffix=f".{ext}", delete=False) as inp:
        inp.write(audio_bytes)
        inp_path = inp.name
    out_path = f"{inp_path}.wav"
    try:
        subprocess.run(
            [
                "ffmpeg",
                "-y",
                "-i",
                inp_path,
                "-ar",
                str(sample_rate),
                "-ac",
                "1",
                "-f",
                "wav",
                out_path,
            ],
            check=True,
            capture_output=True,
            timeout=30,
        )
        with open(out_path, "rb") as wav_file:
            return wav_file.read()
    except (subprocess.CalledProcessError, FileNotFoundError, subprocess.TimeoutExpired) as exc:
        logger.error("Failed to convert browser audio (%s): %s", filename, exc)
        raise ValueError("Could not process recorded audio") from exc
    finally:
        for path in (inp_path, out_path):
            try:
                os.unlink(path)
            except OSError:
                pass


def _browser_audio_to_pcm(audio_bytes: bytes, filename: str, sample_rate: int = 8000) -> bytes:
    wav_bytes = _convert_browser_audio_to_wav(audio_bytes, filename, sample_rate=sample_rate)
    return wav_bytes_to_pcm16(wav_bytes, target_rate=sample_rate)


def _pcm_to_wav(pcm_data: bytes, sample_rate: int = 8000) -> bytes:
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as wav_file:
        wav_file.setnchannels(1)
        wav_file.setsampwidth(2)
        wav_file.setframerate(sample_rate)
        wav_file.writeframes(pcm_data)
    return buffer.getvalue()


def _azure_tts_sync(text: str, voice: str, speech_key: str, speech_region: str) -> Optional[bytes]:
    try:
        import azure.cognitiveservices.speech as speechsdk
    except ImportError:
        logger.error("azure-cognitiveservices-speech is not installed")
        return None

    speech_config = speechsdk.SpeechConfig(subscription=speech_key, region=speech_region)
    speech_config.set_speech_synthesis_output_format(
        speechsdk.SpeechSynthesisOutputFormat.Audio16Khz32KBitRateMonoMp3
    )
    if voice:
        speech_config.speech_synthesis_voice_name = voice

    synthesizer = speechsdk.SpeechSynthesizer(speech_config=speech_config, audio_config=None)
    result = synthesizer.speak_text_async(text).get()
    if result.reason == speechsdk.ResultReason.SynthesizingAudioCompleted:
        return result.audio_data
    logger.error("Azure TTS failed: %s", result.reason)
    return None


_chatbot_service: Optional[ChatbotService] = None


def get_chatbot_service() -> ChatbotService:
    global _chatbot_service
    if _chatbot_service is None:
        _chatbot_service = ChatbotService()
    return _chatbot_service
