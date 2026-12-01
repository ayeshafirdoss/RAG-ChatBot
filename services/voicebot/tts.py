"""Azure Text-to-Speech worker."""
from __future__ import annotations

import asyncio
import base64
import json
import time
from xml.sax.saxutils import escape as xml_escape

import azure.cognitiveservices.speech as speechsdk

from services.voicebot.audio import pcm16_to_ulaw
from services.voicebot.call_control import graceful_hangup
from services.voicebot.call_trace_log import log_call_trace_tts, mark_call_trace_error
from services.voicebot.constants import CHUNK_MS, CHUNK_ULAW_BYTES, STT_POST_TTS_ECHO_GUARD_S
from services.voicebot.logging import log_interaction
from services.voicebot.sarvam import SarvamTTS
from services.voicebot.text import _summarize_text_for_log

def contains_hindi(text: str) -> bool:
    """
    Check if the text contains any Hindi characters (Unicode range 0900–097F).
    """
    return any('\u0900' <= char <= '\u097F' for char in text)


async def _send_pcm_audio_to_bridge(connection, audio_data: bytes, sample_rate: int = 8000) -> None:
    """Stream PCM16 audio to the telephony bridge as mulaw media chunks."""
    connection.tts_playing = True
    connection.last_bot_tts_ts = time.monotonic()
    next_chunk_deadline = connection.last_bot_tts_ts
    offset = 0
    total = len(audio_data)
    chunk_size = int(sample_rate * 2 * CHUNK_MS / 1000)
    while offset < total:
        if not connection.is_streaming:
            connection.logger.info(f"[{connection.uuid}][tts_worker] Streaming stopped mid-audio")
            break
        if not connection.tts_playing:
            connection.logger.info(f"[{connection.uuid}][tts_worker] TTS interrupted, stopping iteration")
            break
        chunk = audio_data[offset: offset + chunk_size]
        if not chunk:
            break
        payload = pcm16_to_ulaw(chunk)
        if len(payload) < CHUNK_ULAW_BYTES:
            payload += b"\xff" * (CHUNK_ULAW_BYTES - len(payload))
        audio_b64 = base64.b64encode(payload).decode("utf-8")
        media_event = {
            "event": "media",
            "streamSid": getattr(connection, "stream_sid", None),
            "media": {
                "payload": audio_b64,
                "chunk": connection.audio_chunk_counter,
            },
        }
        connection.audio_chunk_counter += 1
        await connection.websocket.send(json.dumps(media_event))
        offset += chunk_size
        next_chunk_deadline += CHUNK_MS / 1000
        sleep_for = next_chunk_deadline - time.monotonic()
        if sleep_for > 0:
            await asyncio.sleep(sleep_for)

    connection.stt_mute_until = time.monotonic() + STT_POST_TTS_ECHO_GUARD_S


def _resolve_tts_ssml_language(message: str, connection) -> str | None:
    """Pick SSML xml:lang from connection language first so TTS matches the bot locale."""
    # Prefer explicit bot/runtime language so numbers & names are pronounced correctly.
    preferred = (
        getattr(connection, "tts_language", None)
        or getattr(connection, "stt_language", None)
        or ""
    )
    preferred = str(preferred).strip()
    if preferred:
        return preferred

    if contains_hindi(message):
        return "hi-IN"
    voice = (connection.tts_voice or "").lower()
    if voice.startswith("en-"):
        return "en-IN"
    if voice.startswith("hi-"):
        return "hi-IN"
    if voice.startswith("te-"):
        return "te-IN"
    if voice.startswith("ta-"):
        return "ta-IN"
    if voice.startswith("kn-"):
        return "kn-IN"
    if voice.startswith("mr-"):
        return "mr-IN"
    if voice.startswith("ar-"):
        return "ar-SA"
    return "en-IN"


async def _sarvam_tts_message(connection, message: str) -> bool:
    """Synthesize and play one message with Sarvam TTS. Returns True on success."""
    sarvam_cfg = getattr(connection, "sarvam_settings", None) or {}
    api_key = sarvam_cfg.get("api_key")
    if not api_key:
        connection.logger.error(f"[{connection.uuid}] Sarvam API key not configured for TTS")
        mark_call_trace_error(connection, "tts", "Sarvam API key not configured")
        return False

    voice = (
        connection.tts_voice
        or sarvam_cfg.get("tts_voice")
        or "meera"
    )
    language_code = (
        connection.tts_language
        or sarvam_cfg.get("language")
        or ("hi-IN" if contains_hindi(message) else "en-IN")
    )
    client = SarvamTTS(
        api_key=api_key,
        api_url=sarvam_cfg.get("api_url") or "https://api.sarvam.ai",
        tts_model=sarvam_cfg.get("tts_model") or "bulbul:v3",
        sample_rate=8000,
    )
    connection.logger.info(
        f"[TTS] [{connection.uuid}] Sarvam synth voice={voice} model={client.tts_model} lang={language_code}"
    )
    audio_data = await client.synthesize(message, voice=voice, language_code=language_code)
    if not audio_data:
        mark_call_trace_error(connection, "tts", "Sarvam TTS synthesis failed")
        return False

    log_call_trace_tts(connection, message)
    connection.logger.info(
        f"[TTS] [{connection.uuid}] Sarvam audio synthesized: {len(audio_data)} bytes"
    )
    if connection.is_streaming:
        await _send_pcm_audio_to_bridge(connection, audio_data)
    return True


async def tts_worker(connection):
    """
    Process messages from the TTS queue and send synthesized audio over the WebSocket.
    Uses Sarvam or Azure per message based on connection.tts_provider (set when bot loads).
    Azure credentials come only from connection.azure_speech_settings (DB), never env/config.
    """
    synthesizer = None
    voice_name = None
    applied_speech_key = None
    applied_speech_region = None
    tts_output_is_mulaw = False
    tts_output_sample_rate = 8000
    tts_ratecv_state = None
    logged_sarvam = False

    def _uses_sarvam() -> bool:
        return (getattr(connection, "tts_provider", "azure") or "azure") == "sarvam"

    def _db_azure_cfg() -> dict:
        cfg = getattr(connection, "azure_speech_settings", None) or {}
        return cfg if isinstance(cfg, dict) else {}

    def _build_synthesizer(speech_key: str, speech_region: str, azure_cfg: dict):
        nonlocal synthesizer, voice_name, applied_speech_key, applied_speech_region
        nonlocal tts_output_is_mulaw, tts_output_sample_rate, tts_ratecv_state
        speech_config = speechsdk.SpeechConfig(subscription=speech_key, region=speech_region)

        default_voice = azure_cfg.get("tts_voice") or "en-IN-PrabhatNeural"
        voice_name = connection.tts_voice or default_voice
        speech_config.speech_synthesis_voice_name = voice_name
        applied_speech_key = speech_key
        applied_speech_region = speech_region
        connection.logger.info(
            f"[{connection.uuid}] Azure TTS voice={voice_name} lang={connection.tts_language or 'auto'} "
            f"region={speech_region} key_source=db"
        )

        # Prefer higher-quality PCM output, then convert to bridge-friendly mulaw.
        try:
            output_format = speechsdk.SpeechSynthesisOutputFormat.Raw8Khz16BitMonoPcm
            tts_output_is_mulaw = False
            tts_output_sample_rate = 8000
            tts_ratecv_state = None
        except AttributeError:
            try:
                output_format = speechsdk.SpeechSynthesisOutputFormat.Raw8Khz16BitMonoPcm
                tts_output_is_mulaw = False
                tts_output_sample_rate = 8000
                tts_ratecv_state = None
            except AttributeError:
                output_format = speechsdk.SpeechSynthesisOutputFormat.Raw8Khz8BitMonoMulaw
                tts_output_is_mulaw = True
                tts_output_sample_rate = 8000
                tts_ratecv_state = None
        speech_config.set_speech_synthesis_output_format(output_format)
        connection.logger.info(
            f"[{connection.uuid}] TTS synthesizer output format configured "
            f"mulaw={tts_output_is_mulaw} sample_rate={tts_output_sample_rate}Hz"
        )

        # Create the synthesizer with no audio_config so it returns audio data.
        synthesizer = speechsdk.SpeechSynthesizer(speech_config=speech_config, audio_config=None)

    while True:
        message = await connection.tts_queue.get()
        if message is None:
            break  # Signal to exit the worker.

        use_sarvam = _uses_sarvam()
        if use_sarvam and not logged_sarvam:
            connection.logger.info(
                f"[{connection.uuid}] TTS using Sarvam voice={connection.tts_voice or 'default'}"
            )
            logged_sarvam = True

        # Build Azure synthesizer lazily (after bot DB settings are applied on connection)
        if not use_sarvam:
            azure_cfg = _db_azure_cfg()
            speech_key = azure_cfg.get("speech_key")
            speech_region = azure_cfg.get("speech_region")
            needs_rebuild = (
                synthesizer is None
                or (connection.tts_voice and connection.tts_voice != voice_name)
                or speech_key != applied_speech_key
                or speech_region != applied_speech_region
            )
            if needs_rebuild:
                if not speech_key or not speech_region:
                    connection.logger.error(
                        f"[{connection.uuid}] Azure Speech credentials missing in DB "
                        f"(speech_key={'set' if speech_key else 'missing'} "
                        f"speech_region={speech_region or 'missing'})"
                    )
                    mark_call_trace_error(
                        connection, "tts", "Azure Speech credentials are not set in DB"
                    )
                    continue
                _build_synthesizer(speech_key, speech_region, azure_cfg)

        # Recover from stale is_streaming=False after barge-in/clear when a new reply was queued.
        if not connection.is_streaming:
            if connection.conversation_active and not connection.pending_hangup:
                connection.logger.info(
                    f"[{connection.uuid}] TTS worker: re-enabling streaming for queued message"
                )
                connection.is_streaming = True
            else:
                connection.logger.info(
                    f"[{connection.uuid}] TTS worker: streaming stopped, discarding "
                    f"message={_summarize_text_for_log(message)}"
                )
                if connection.debug_logger:
                    connection.debug_logger.info(f"TTS_EVENT: message discarded - streaming stopped")
                continue

        connection.logger.info(
            f"[TTS] [{connection.uuid}] Playing ({connection.tts_provider}/{connection.tts_voice or 'default'}): "
            f"{_summarize_text_for_log(message)}"
        )
        if connection.debug_logger:
            connection.debug_logger.info(
                f"TTS_EVENT: message received - {_summarize_text_for_log(message)}"
            )
        connection.current_tts_message = message
        connection.tts_playing = True
        connection.last_bot_tts_ts = time.monotonic()

        # Log the outgoing message.
        log_interaction(connection, "assistant", message)
        connection.last_bot_text = message
        try:
            # Send bot text to bridge for transcript logging (adapter listens for event="message")
            # This ensures the adapter transcript file is populated even for the initial welcome
            # (which otherwise is audio-only media events).
            try:
                response_event = {
                    "event": "message",
                    "text": message,
                    "stream_sid": getattr(connection, "stream_sid", None),
                }
                await connection.websocket.send(json.dumps(response_event))
                if connection.debug_logger:
                    connection.debug_logger.info(
                        f"TTS_EVENT: bot text event sent to bridge - {_summarize_text_for_log(message)}"
                    )
            except Exception as e:
                # Don't fail TTS on transcript-event errors
                connection.logger.error(
                    f"[{connection.uuid}][tts_worker] ERROR sending bot text event: {e}"
                )

            if use_sarvam:
                if not connection.is_streaming:
                    connection.logger.info(
                        f"[{connection.uuid}] TTS worker: streaming stopped before Sarvam synthesis"
                    )
                    continue
                ok = await _sarvam_tts_message(connection, message)
                if ok and connection.pending_hangup:
                    connection.logger.info(
                        f"[{connection.uuid}][tts_worker] Sarvam TTS completed, performing graceful hangup"
                    )
                    await asyncio.sleep(0.25)
                    await graceful_hangup(connection)
                    return
                connection.tts_playing = False
                connection.current_tts_message = ""
                if getattr(connection, "suppress_stt_during_welcome", False):
                    connection.suppress_stt_during_welcome = False
                    connection.logger.info(
                        f"[{connection.uuid}] Welcome TTS finished; STT now active for caller"
                    )
                continue

            # Check if streaming is still active before synthesis
            if not connection.is_streaming:
                connection.logger.info(f"[{connection.uuid}] TTS worker: streaming stopped before synthesis, skipping message")
                if connection.debug_logger:
                    connection.debug_logger.info(f"TTS_EVENT: synthesis skipped - streaming stopped")
                continue
            
            # Use SSML when we have an explicit language or Hindi content.
            tts_lang = _resolve_tts_ssml_language(message, connection)
            
            loop = asyncio.get_event_loop()
            if tts_lang:
                safe_message = xml_escape(message)
                ssml = (
                    f'<speak version="1.0" xml:lang="{tts_lang}">'
                    f'<voice xml:lang="{tts_lang}" name="{voice_name}">{safe_message}</voice>'
                    f'</speak>'
                )
                connection.logger.debug("Using SSML for TTS lang=%s: %s", tts_lang, ssml)
                result = await loop.run_in_executor(None, lambda: synthesizer.speak_ssml_async(ssml).get())
            else:
                result = await loop.run_in_executor(None, lambda: synthesizer.speak_text_async(message).get())

            connection.logger.debug(f"TTS result reason: {result.reason}")
            connection.logger.debug(f"TTS error details: {result.error_details if hasattr(result, 'error_details') else 'None'}")
            
            if result.reason == speechsdk.ResultReason.SynthesizingAudioCompleted:
                audio_data = result.audio_data
                log_call_trace_tts(connection, message)
                connection.logger.info(
                    f"[TTS] [{connection.uuid}] Audio synthesized: {len(audio_data)} bytes"
                )
                if connection.debug_logger:
                    connection.debug_logger.info(f"TTS_EVENT: audio synthesized - {len(audio_data)} bytes")
                
                # Check if streaming is still active before sending audio
                if connection.is_streaming:
                    connection.tts_playing = True
                    connection.last_bot_tts_ts = time.monotonic()
                    next_chunk_deadline = connection.last_bot_tts_ts
                    offset = 0
                    total = len(audio_data)
                    if tts_output_is_mulaw:
                        chunk_size = int(tts_output_sample_rate * CHUNK_MS / 1000)
                    else:
                        chunk_size = int(tts_output_sample_rate * 2 * CHUNK_MS / 1000)
                    while offset < total:
                        if not connection.is_streaming:
                            connection.logger.info(f"[{connection.uuid}][tts_worker] Streaming stopped mid-audio")
                            break
                        if not connection.tts_playing:
                            connection.logger.info(f"[{connection.uuid}][tts_worker] TTS interrupted natively, stopping iteration")
                            break
                        chunk = audio_data[offset: offset + chunk_size]
                        if not chunk:
                            break
                        if tts_output_is_mulaw:
                            payload = chunk
                        else:
                            payload = pcm16_to_ulaw(chunk)
                        # Pad short final frames so the telephony bridge gets stable 20ms packets.
                        if len(payload) < CHUNK_ULAW_BYTES:
                            payload += b"\xff" * (CHUNK_ULAW_BYTES - len(payload))
                        audio_b64 = base64.b64encode(payload).decode('utf-8')
                        media_event = {
                            "event": "media",
                            "streamSid": getattr(connection, "stream_sid", None),
                            "media": {
                                "payload": audio_b64,
                                "chunk": connection.audio_chunk_counter
                            }
                        }
                        connection.audio_chunk_counter += 1
                        await connection.websocket.send(json.dumps(media_event))
                        offset += chunk_size
                        next_chunk_deadline += CHUNK_MS / 1000
                        sleep_for = next_chunk_deadline - time.monotonic()
                        if sleep_for > 0:
                            await asyncio.sleep(sleep_for)

                    connection.stt_mute_until = time.monotonic() + STT_POST_TTS_ECHO_GUARD_S

                    # Check if hangup is pending after TTS completion
                    if connection.pending_hangup:
                        connection.logger.info(f"[{connection.uuid}][tts_worker] TTS completed, performing graceful hangup")
                        if connection.debug_logger:
                            connection.debug_logger.info(f"TTS_EVENT: TTS completed - performing hangup")
                        
                        # Brief drain so last µ-law frames reach the bridge before hangup.
                        await asyncio.sleep(0.25)
                        await graceful_hangup(connection)
                        return  # Exit TTS worker after hangup
                    connection.tts_playing = False
                    connection.current_tts_message = ""
                    if getattr(connection, "suppress_stt_during_welcome", False):
                        connection.suppress_stt_during_welcome = False
                        connection.logger.info(
                            f"[{connection.uuid}] Welcome TTS finished; STT now active for caller"
                        )
                        
                else:
                    connection.logger.info(f"[{connection.uuid}][tts_worker] Streaming stopped, discarding audio chunk")
                    if connection.debug_logger:
                        connection.debug_logger.info(f"TTS_EVENT: audio discarded - streaming stopped")
                    connection.tts_playing = False
                    connection.current_tts_message = ""
                
            else:
                error_msg = getattr(result, 'error_details', 'Unknown error') if hasattr(result, 'error_details') else f"Reason: {result.reason}"
                connection.logger.error(f"[{connection.uuid}][tts_worker] Error synthesizing speech: {error_msg}")
                mark_call_trace_error(connection, "tts", error_msg)
        except Exception as e:
            connection.logger.error(f"[{connection.uuid}][tts_worker] Exception: {e}")
            connection.tts_playing = False
            connection.current_tts_message = ""
