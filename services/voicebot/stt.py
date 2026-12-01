"""Azure Speech-to-Text worker (background thread)."""
import asyncio
import audioop
import json
import queue
import threading
import time

import azure.cognitiveservices.speech as speechsdk

from services.voicebot.audio import _normalize_sample_rate, _pcm_rms
from services.voicebot.call_control import (
    _interrupt_current_tts,
    _schedule_silence_resume,
)
from services.voicebot.call_trace_log import mark_call_trace_error
from services.voicebot.constants import CHUNK_MS, SAMPLE_RATE
from services.voicebot.pipeline import process_transcript
from services.voicebot.text import (
    _claim_transcript_processing,
    _has_interrupt_keywords,
    _is_likely_echo,
    _is_spurious_transcript,
    _normalize_stt_transcript_text,
    _normalize_transcript_key,
    _should_ignore_stt_echo,
    _summarize_text_for_log,
)

def speech_recognition_worker(speech_audio_queue: queue.Queue, connection, loop):
    """
    Run in a separate thread.
    Consume audio chunks from the (thread-safe) queue and stream them to Azure Speech-to-Text.
    When new speech is detected, the recognized callback interrupts TTS playback.
    """
    # Credentials only from connection (DB / bot provider runtime) — no env/config fallback.
    azure_cfg = getattr(connection, "azure_speech_settings", None) or {}
    if not isinstance(azure_cfg, dict):
        azure_cfg = {}
    speech_key = azure_cfg.get("speech_key")
    speech_region = azure_cfg.get("speech_region")
    if not speech_key or not speech_region:
        connection.logger.error(
            f"[{connection.uuid}] Azure Speech credentials missing in DB "
            f"(speech_key={'set' if speech_key else 'missing'} "
            f"speech_region={speech_region or 'missing'})"
        )
        mark_call_trace_error(connection, "stt", "Azure Speech credentials are not set in DB")
        return
    
    connection.logger.info(f"[{connection.uuid}] Speech recognition worker starting...")

    speech_config = speechsdk.SpeechConfig(subscription=speech_key, region=speech_region)
    stt_lang = connection.stt_language or azure_cfg.get("speech_language") or "en-IN"
    speech_config.speech_recognition_language = stt_lang

    # Keep segmentation responsive, but avoid chopping real caller speech into empty fragments.
    effective_silence_timeout_s = connection.silence_timeout_s
    if not effective_silence_timeout_s or effective_silence_timeout_s <= 0:
        effective_silence_timeout_s = 0.45
    else:
        effective_silence_timeout_s = min(float(effective_silence_timeout_s), 0.55)
    try:
        ms = int(effective_silence_timeout_s * 1000)
        speech_config.set_property(speechsdk.PropertyId.Speech_SegmentationSilenceTimeoutMs, str(ms))
    except Exception:
        pass
    
    # Match Azure STT to the bridge-reported media format whenever possible.
    input_sample_rate = _normalize_sample_rate(
        getattr(connection, "input_sample_rate", SAMPLE_RATE),
        default=SAMPLE_RATE,
    )
    stt_stream_sample_rate = input_sample_rate
    try:
        audio_format = speechsdk.audio.AudioStreamFormat(
            samples_per_second=stt_stream_sample_rate,
            bits_per_sample=16,
            channels=1,
        )
    except Exception:
        stt_stream_sample_rate = SAMPLE_RATE
        audio_format = speechsdk.audio.AudioStreamFormat(
            samples_per_second=stt_stream_sample_rate,
            bits_per_sample=16,
            channels=1,
        )
        connection.logger.warning(
            f"[{connection.uuid}] Falling back STT stream sample rate to {stt_stream_sample_rate} Hz"
        )
    stream = speechsdk.audio.PushAudioInputStream(stream_format=audio_format)
    audio_config = speechsdk.audio.AudioConfig(stream=stream)
    recognizer = speechsdk.SpeechRecognizer(speech_config=speech_config, audio_config=audio_config)
    stt_ratecv_state = None
    stt_chunk_timeout_s = max(0.08, CHUNK_MS / 1000 * 2)
    stt_chunks_written = 0
    stt_peak_rms = 0
    stt_empty_recognized_count = 0
    connection.logger.info(
        f"[STT] [{connection.uuid}] Started "
        f"input_sample_rate={input_sample_rate}Hz "
        f"stream_sample_rate={stt_stream_sample_rate}Hz "
        f"segmentation_timeout={effective_silence_timeout_s:.2f}s"
    )
    try:
        phrase_list = speechsdk.PhraseListGrammar.from_recognizer(recognizer)
        for phrase in getattr(connection, "stt_phrase_hints", [])[:50]:
            phrase_list.addPhrase(phrase)
    except Exception:
        pass

    last_partial_text = ""

    def recognizing_handler(evt):
        nonlocal last_partial_text
        if not evt.result:
            return
        transcript = evt.result.text.strip() if evt.result.text else ""
        transcript = _normalize_stt_transcript_text(
            transcript,
            getattr(connection, "stt_phrase_hints", []),
        )
        if not transcript:
            return
        
        connection.user_currently_speaking = True
        if connection.debug_logger:
            connection.debug_logger.info(
                f"STT_EVENT: recognizing - transcript={_summarize_text_for_log(transcript)}"
            )
        
        async def handle_partial_barge_in():
            interrupted = await _interrupt_current_tts(
                connection,
                reason="partial_stt_barge_in",
                remember_message=True,
            )
            if interrupted:
                connection.awaiting_stt_result = True
            _schedule_silence_resume(connection)

        try:
            asyncio.run_coroutine_threadsafe(handle_partial_barge_in(), loop)
        except Exception as e:
            connection.logger.error(f"[{connection.uuid}] ERROR scheduling partial interruption: {e}")

        last_partial_text = transcript
        if connection.pending_recognizing_timer:
            connection.pending_recognizing_timer.cancel()
        transcript_key = _normalize_transcript_key(transcript)
        is_live_barge_in = connection.tts_playing or connection.awaiting_stt_result
        should_dispatch_partial = (
            connection.enable_partial_llm
            and is_live_barge_in
            and len(transcript_key.split()) >= connection.partial_min_words
            and transcript_key != connection.last_partial_dispatch_key
        )
        if should_dispatch_partial:
            def dispatch_stable_partial():
                async def process_early_response():
                    try:
                        if last_partial_text.strip() != transcript.strip():
                            return
                        connection.processing_early_response = True
                        connection.last_partial_dispatch_key = transcript_key
                        await _interrupt_current_tts(connection, reason="stable_partial_response", remember_message=False)
                        await process_transcript(transcript, connection, is_partial=True)
                    except Exception as e:
                        connection.logger.error(f"[{connection.uuid}] ERROR in stable partial response: {e}")
                    finally:
                        connection.processing_early_response = False

                try:
                    asyncio.run_coroutine_threadsafe(process_early_response(), loop)
                except Exception as e:
                    connection.logger.error(f"[{connection.uuid}] ERROR scheduling stable partial response: {e}")

            connection.pending_recognizing_timer = threading.Timer(connection.partial_dispatch_delay_s, dispatch_stable_partial)
            connection.pending_recognizing_timer.daemon = True
            connection.pending_recognizing_timer.start()
        else:
            connection.pending_recognizing_timer = None

    def recognized_handler(evt):
        nonlocal last_partial_text
        # Cancel any pending timeout timer
        if connection.pending_recognizing_timer:
            connection.pending_recognizing_timer.cancel()
            connection.pending_recognizing_timer = None
        last_partial_text = ""
        
        connection.logger.debug(f"[{connection.uuid}] Recognized event received")
        if evt.result:
            connection.logger.info(
                f"[{connection.uuid}] Result reason={evt.result.reason} "
                f"text={_summarize_text_for_log(evt.result.text)}"
            )
            transcript = evt.result.text.strip() if evt.result.text else ""
            transcript = _normalize_stt_transcript_text(
                transcript,
                getattr(connection, "stt_phrase_hints", []),
            )
            if transcript:
                if _should_ignore_stt_echo(connection, transcript):
                    connection.logger.info(
                        f"[{connection.uuid}] Ignoring likely bot-echo transcript: "
                        f"{_summarize_text_for_log(transcript)}"
                    )
                    return
                if getattr(connection, "suppress_stt_during_welcome", False) and connection.tts_playing:
                    connection.logger.debug(
                        f"[{connection.uuid}] Ignoring STT during welcome playback: {transcript}"
                    )
                    return
                if getattr(connection, "suppress_stt_during_welcome", False) and not connection.tts_playing:
                    connection.suppress_stt_during_welcome = False
                if _is_spurious_transcript(transcript):
                    connection.logger.info(f"[{connection.uuid}] Ignoring spurious transcript: {transcript}")
                    return
                # FIX 4: REDUCED MINIMUM CHARACTERS from 3 to 1
                min_chars = 1
                
                if connection.interrupt_sensitivity == "low":
                    min_chars = 4
                elif connection.interrupt_sensitivity == "high":
                    min_chars = 1
                
                # Reduce false barge-in from echoed bot audio during playback
                if connection.tts_playing and connection.interrupt_sensitivity != "high":
                    min_chars = max(min_chars, 5)
                    # Debounce rapid interruptions while bot is speaking
                    now_ts = time.monotonic()
                    interrupt_debounce_s = 0.5
                    if connection.interrupt_sensitivity == "low":
                        interrupt_debounce_s = 0.7
                    elif connection.interrupt_sensitivity == "high":
                        interrupt_debounce_s = 0.25
                    if now_ts - connection.last_interrupt_ts < interrupt_debounce_s and not _has_interrupt_keywords(transcript):
                        return
                    # Ignore likely echo of the last bot utterance
                    last_bot_text = connection.last_bot_text
                    if _is_likely_echo(transcript, last_bot_text) and not _has_interrupt_keywords(transcript):
                        return
                
                if len(transcript) < min_chars:
                    return
                
                # If bot just started TTS, require explicit interrupt keyword or longer transcript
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
                    f"[STT] [{connection.uuid}] User spoke: {_summarize_text_for_log(transcript)}"
                )
                
                if connection.debug_logger:
                    connection.debug_logger.info(
                        f"STT_EVENT: recognized - transcript={_summarize_text_for_log(transcript)}"
                    )
                
                # Send transcript event to adapter (for transcript logging)
                async def send_transcript_event():
                    try:
                        transcript_event = {
                            "event": "transcript",
                            "text": transcript,
                            "stream_sid": getattr(connection, 'stream_sid', None)
                        }
                        await connection.websocket.send(json.dumps(transcript_event))
                        if connection.debug_logger:
                            connection.debug_logger.info(f"STT_EVENT: transcript event sent to adapter")
                    except Exception as e:
                        connection.logger.error(f"[{connection.uuid}] ERROR sending transcript event: {e}")
                
                async def handle_interruption():
                    await _interrupt_current_tts(
                        connection,
                        reason="user_interruption",
                        remember_message=False,
                    )
                    await send_transcript_event()
                    await process_transcript(transcript, connection)
                
                try:
                    future = asyncio.run_coroutine_threadsafe(handle_interruption(), loop)
                except Exception as e:
                    connection.logger.error(f"[{connection.uuid}] ERROR scheduling interruption handling: {e}")
            else:
                stt_empty_recognized_count += 1
                if stt_empty_recognized_count <= 3 or stt_empty_recognized_count % 50 == 0:
                    connection.logger.debug(
                        f"[STT] [{connection.uuid}] Empty transcript received "
                        f"(count={stt_empty_recognized_count})"
                    )
        else:
            connection.logger.warning(f"[{connection.uuid}] No result in recognized event")

    recognizer.recognizing.connect(recognizing_handler)
    recognizer.recognized.connect(recognized_handler)

    def canceled_handler(evt):
        details = getattr(evt, "cancellation_details", None)
        reason = getattr(details, "reason", None) if details else None
        error_code = getattr(details, "error_code", None) if details else None
        error_details = getattr(details, "error_details", None) if details else None
        connection.logger.error(
            f"[{connection.uuid}][speech_recognition_worker] Canceled: "
            f"reason={reason} error_code={error_code} error_details={error_details} evt={evt}"
        )
        mark_call_trace_error(
            connection,
            "stt",
            f"Speech recognition canceled: reason={reason} code={error_code} details={error_details}",
        )
        # Signal the feed loop to attempt a restart (unless stream ended).
        try:
            end_of_stream = (
                reason == speechsdk.CancellationReason.EndOfStream
                if reason is not None
                else False
            )
        except Exception:
            end_of_stream = False
        if not end_of_stream and getattr(connection, "conversation_active", True):
            connection._azure_stt_restart_requested = True

    recognizer.canceled.connect(canceled_handler)

    # Optionally log session events:
    def session_started_handler(evt):
        connection.logger.debug(f"Session started: {evt}")
    def session_stopped_handler(evt):
        connection.logger.debug(f"Session stopped: {evt}")

    recognizer.session_started.connect(session_started_handler)
    recognizer.session_stopped.connect(session_stopped_handler)

    def _start_recognition():
        recognizer.start_continuous_recognition()
        connection.logger.info(f"[{connection.uuid}] Speech recognition started")

    try:
        _start_recognition()
    except Exception as exc:
        connection.logger.error(
            f"[{connection.uuid}] Azure start_continuous_recognition failed: {exc}"
        )
        mark_call_trace_error(connection, "stt", str(exc))
        stream.close()
        return

    connection._azure_stt_restart_requested = False
    restart_attempts = 0
    max_restarts = 3
    try:
        while True:
            if getattr(connection, "_azure_stt_restart_requested", False):
                connection._azure_stt_restart_requested = False
                if restart_attempts >= max_restarts:
                    connection.logger.error(
                        f"[{connection.uuid}] Azure STT canceled too many times "
                        f"({restart_attempts}); stopping recognizer. "
                        "Check Azure Speech key/region or switch STT provider to Sarvam."
                    )
                    break
                restart_attempts += 1
                connection.logger.warning(
                    f"[{connection.uuid}] Restarting Azure STT "
                    f"(attempt {restart_attempts}/{max_restarts})..."
                )
                try:
                    try:
                        recognizer.stop_continuous_recognition()
                    except Exception:
                        pass
                    time.sleep(0.4 * restart_attempts)
                    _start_recognition()
                except Exception as restart_exc:
                    connection.logger.error(
                        f"[{connection.uuid}] Azure STT restart failed: {restart_exc}"
                    )
                    mark_call_trace_error(connection, "stt", f"STT restart failed: {restart_exc}")
                    break

            try:
                chunk = speech_audio_queue.get(timeout=stt_chunk_timeout_s)
                if chunk is None:
                    break
                if input_sample_rate != stt_stream_sample_rate:
                    chunk, stt_ratecv_state = audioop.ratecv(
                        chunk, 2, 1, input_sample_rate, stt_stream_sample_rate, stt_ratecv_state
                    )

                chunk_rms = _pcm_rms(chunk)
                if chunk_rms > stt_peak_rms:
                    stt_peak_rms = chunk_rms
                stream.write(chunk)
                stt_chunks_written += 1
                if stt_chunks_written in (1, 50, 250, 500) or stt_chunks_written % 1000 == 0:
                    connection.logger.info(
                        f"[STT] [{connection.uuid}] audio_feed "
                        f"chunks={stt_chunks_written} last_rms={chunk_rms} peak_rms={stt_peak_rms}"
                    )
            except queue.Empty:
                if not getattr(connection, "conversation_active", True):
                    break
                continue
    except Exception as e:
        connection.logger.error(f"[{connection.uuid}][speech_recognition_worker] Error: {e}")
        mark_call_trace_error(connection, "stt", str(e))
    finally:
        stream.close()
        try:
            recognizer.stop_continuous_recognition()
        except Exception:
            pass
        connection.logger.info(f"[{connection.uuid}] Speech recognition stopped")
