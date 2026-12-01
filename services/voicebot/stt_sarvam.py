"""Sarvam batch STT worker (VAD buffer + REST transcribe)."""
from __future__ import annotations

import asyncio
import audioop
import json
import queue
import time

from services.voicebot.audio import _normalize_sample_rate, _pcm_has_speech
from services.voicebot.call_control import _interrupt_current_tts, _schedule_silence_resume
from services.voicebot.call_trace_log import log_call_trace_stt, mark_call_trace_error
from services.voicebot.constants import SAMPLE_RATE
from services.voicebot.pipeline import process_transcript
from services.voicebot.sarvam import SarvamSTT
from services.voicebot.text import (
    _has_interrupt_keywords,
    _is_likely_echo,
    _is_spurious_transcript,
    _normalize_stt_transcript_text,
    _should_ignore_stt_echo,
    _summarize_text_for_log,
)


async def sarvam_stt_worker(connection):
    """Consume PCM chunks, transcribe utterances via Sarvam REST API."""
    sarvam_cfg = getattr(connection, "sarvam_settings", None) or {}
    api_key = sarvam_cfg.get("api_key")
    if not api_key:
        connection.logger.error(f"[{connection.uuid}] Sarvam API key not configured for STT")
        mark_call_trace_error(connection, "stt", "Sarvam API key not configured")
        return

    input_sample_rate = _normalize_sample_rate(
        getattr(connection, "input_sample_rate", SAMPLE_RATE),
        default=SAMPLE_RATE,
    )
    stt_sample_rate = 8000
    ratecv_state = None

    silence_timeout_s = connection.silence_timeout_s or 0.5
    silence_timeout_s = min(max(0.4, float(silence_timeout_s)), 0.8)
    min_utterance_bytes = int(stt_sample_rate * 2 * 0.25)

    stt = SarvamSTT(
        api_key=api_key,
        api_url=sarvam_cfg.get("api_url") or "https://api.sarvam.ai",
        stt_model=sarvam_cfg.get("stt_model") or "saarika:v2.5",
        sample_rate=stt_sample_rate,
    )
    language_code = (
        connection.stt_language
        or sarvam_cfg.get("language")
        or "en-IN"
    )

    buffer = b""
    speech_active = False
    last_speech_ts = 0.0

    connection.logger.info(
        f"[STT] [{connection.uuid}] Sarvam STT worker started "
        f"language={language_code} silence_timeout={silence_timeout_s:.2f}s"
    )

    async def _handle_transcript(transcript: str) -> None:
        if _should_ignore_stt_echo(connection, transcript):
            connection.logger.info(
                f"[{connection.uuid}] Ignoring likely bot-echo Sarvam transcript: "
                f"{_summarize_text_for_log(transcript)}"
            )
            return
        if getattr(connection, "suppress_stt_during_welcome", False) and connection.tts_playing:
            connection.logger.debug(
                f"[{connection.uuid}] Ignoring Sarvam STT during welcome: {transcript}"
            )
            return
        if getattr(connection, "suppress_stt_during_welcome", False) and not connection.tts_playing:
            connection.suppress_stt_during_welcome = False

        if _is_spurious_transcript(transcript):
            connection.logger.info(f"[{connection.uuid}] Ignoring spurious Sarvam transcript: {transcript}")
            return

        min_chars = 1
        if connection.interrupt_sensitivity == "low":
            min_chars = 4
        elif connection.interrupt_sensitivity == "high":
            min_chars = 1

        if connection.tts_playing and connection.interrupt_sensitivity != "high":
            min_chars = max(min_chars, 5)
            now_ts = time.monotonic()
            interrupt_debounce_s = 0.5
            if connection.interrupt_sensitivity == "low":
                interrupt_debounce_s = 0.7
            elif connection.interrupt_sensitivity == "high":
                interrupt_debounce_s = 0.25
            if now_ts - connection.last_interrupt_ts < interrupt_debounce_s and not _has_interrupt_keywords(transcript):
                return
            if _is_likely_echo(transcript, connection.last_bot_text) and not _has_interrupt_keywords(transcript):
                return

        if len(transcript) < min_chars:
            return

        if connection.tts_playing:
            since_tts = time.monotonic() - connection.last_bot_tts_ts
            if since_tts < 0.3 and len(transcript.split()) < 2 and not _has_interrupt_keywords(transcript):
                return

        connection.last_interrupt_ts = time.monotonic()
        connection.awaiting_stt_result = False
        connection.interrupted_tts_message = ""
        connection.user_currently_speaking = False
        connection.last_partial_dispatch_key = ""
        connection.logger.info(
            f"[STT] [{connection.uuid}] User spoke (Sarvam): {_summarize_text_for_log(transcript)}"
        )

        await _interrupt_current_tts(
            connection,
            reason="user_interruption",
            remember_message=False,
        )
        try:
            transcript_event = {
                "event": "transcript",
                "text": transcript,
                "stream_sid": getattr(connection, "stream_sid", None),
            }
            await connection.websocket.send(json.dumps(transcript_event))
        except Exception as exc:
            connection.logger.error(f"[{connection.uuid}] ERROR sending Sarvam transcript event: {exc}")

        log_call_trace_stt(connection, transcript)
        await process_transcript(transcript, connection)

    async def _flush_buffer() -> None:
        nonlocal buffer, speech_active
        if len(buffer) < min_utterance_bytes:
            buffer = b""
            speech_active = False
            return

        pcm = buffer
        buffer = b""
        speech_active = False

        transcript = await stt.transcribe(pcm, language_code)
        if not transcript:
            connection.logger.debug(
                f"[{connection.uuid}] Sarvam STT returned empty for {len(pcm)} bytes"
            )
            return

        transcript = _normalize_stt_transcript_text(
            transcript,
            getattr(connection, "stt_phrase_hints", []),
        )
        if transcript:
            await _handle_transcript(transcript)

    while True:
        try:
            chunk = connection.speech_audio_queue.get_nowait()
        except queue.Empty:
            if speech_active and (time.monotonic() - last_speech_ts) >= silence_timeout_s:
                await _flush_buffer()
            await asyncio.sleep(0.02)
            if not getattr(connection, "conversation_active", True):
                if speech_active:
                    await _flush_buffer()
                break
            continue

        if chunk is None:
            if speech_active:
                await _flush_buffer()
            break

        if input_sample_rate != stt_sample_rate:
            chunk, ratecv_state = audioop.ratecv(
                chunk, 2, 1, input_sample_rate, stt_sample_rate, ratecv_state
            )

        if _pcm_has_speech(chunk):
            now = time.monotonic()
            mute_until = float(getattr(connection, "stt_mute_until", 0.0) or 0.0)
            welcome_suppress = bool(
                getattr(connection, "suppress_stt_during_welcome", False)
                and connection.tts_playing
            )

            # Drop likely acoustic echo while bot is talking or in post-TTS mute window.
            # Energy-only barge-in was cancelling Sarvam TTS immediately after queue
            # (reason=sarvam_partial_barge_in) so callers only heard the welcome.
            if welcome_suppress or now < mute_until:
                continue
            if connection.tts_playing:
                # Require louder energy to even accumulate while bot speaks.
                if not _pcm_has_speech(chunk, threshold=2800):
                    continue
                # Never interrupt on raw RMS alone — wait for a real transcript in
                # _handle_transcript (which already applies echo / debounce filters).
                # Optional long barge-in only when explicitly enabled on the bot.
                if (
                    connection.enable_partial_llm
                    and not speech_active
                ):
                    connection._sarvam_energy_barge_started = now
                elif (
                    connection.enable_partial_llm
                    and speech_active
                    and (now - float(getattr(connection, "_sarvam_energy_barge_started", now) or now))
                    >= 0.55
                ):
                    await _interrupt_current_tts(
                        connection,
                        reason="sarvam_sustained_barge_in",
                        remember_message=True,
                    )
                    connection.awaiting_stt_result = True
                    connection._sarvam_energy_barge_started = now

            speech_active = True
            last_speech_ts = now
            connection.user_currently_speaking = True
            _schedule_silence_resume(connection)
            buffer += chunk
        elif speech_active:
            buffer += chunk
            if (time.monotonic() - last_speech_ts) >= silence_timeout_s:
                await _flush_buffer()

    connection.logger.info(f"[{connection.uuid}] Sarvam STT worker stopped")
