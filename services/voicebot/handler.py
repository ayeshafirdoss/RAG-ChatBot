"""WebSocket event loop for telephony bridge connections."""
import asyncio
import audioop
import base64
import json
import logging
import os
import time
from typing import Optional

import websockets

from services.voicebot.audio import (
    _boost_pcm_for_stt,
    _extract_media_sample_rate,
    _normalize_audio_encoding,
    _pcm_has_speech,
    ulaw_to_pcm16,
)
from services.voicebot.bot_setup import load_and_apply_bot_config
from services.voicebot.call_control import (
    _schedule_silence_resume,
    cancel_max_call_duration,
    schedule_max_call_duration,
)
from services.voicebot.config import _runtime_config_errors
from services.voicebot.connection import WebSocketConnection
from services.voicebot.providers import validate_connection_speech_config
from services.voicebot.call_trace_log import (
    finalize_call_trace_log,
    init_call_trace_log,
    log_call_trace_llm,
    log_call_trace_stt,
    log_call_trace_tts,
    mark_call_trace_error,
)
from services.voicebot.logging import create_json_log, create_log, finalize_transcription_log
from services.voicebot.prompts import get_welcome_message
from services.voicebot.stt import speech_recognition_worker
from services.voicebot.stt_sarvam import sarvam_stt_worker
from services.voicebot.text import _extract_caller_mobile, _extract_call_direction, _extract_did_number
from services.voicebot.tts import tts_worker


def _extract_bot_id_from_start(start_data: dict) -> Optional[str]:
    """Read bot_id from bridge start payload (convox spreads extra_meta on start; exotel uses custom_parameters)."""
    custom_params = start_data.get("custom_parameters") or start_data.get("customParameters") or {}
    for source in (custom_params, start_data):
        if not isinstance(source, dict):
            continue
        bot_id = source.get("bot_id") or source.get("botId")
        if bot_id is not None and str(bot_id).strip():
            return str(bot_id).strip()
    return None


def _extract_bot_id_from_ws(websocket) -> Optional[str]:
    """Fallback: read bot_id from the WebSocket request query (?bot_id=6)."""
    path = ""
    try:
        request = getattr(websocket, "request", None)
        path = getattr(request, "path", None) or getattr(websocket, "path", "") or ""
    except Exception:
        path = getattr(websocket, "path", "") or ""
    if not path or "?" not in str(path):
        return None
    try:
        from urllib.parse import parse_qs

        query = parse_qs(str(path).split("?", 1)[1])
        for key in ("bot_id", "botId"):
            values = query.get(key) or []
            if values and str(values[0]).strip():
                return str(values[0]).strip()
    except Exception:
        return None
    return None


def _extract_start_meta(start_data: dict, key: str):
    custom_params = start_data.get("custom_parameters") or start_data.get("customParameters") or {}
    for source in (custom_params, start_data):
        if not isinstance(source, dict):
            continue
        if key not in source:
            continue
        return source.get(key)
    return None


async def _init_call_logging(connection) -> None:
    """Create per-call logs once: call-trace + transcription JSON (no groq/debug dupes)."""
    try:
        # Keep console logger; avoid a second file that duplicates call_trace content.
        if not getattr(connection, "logger", None):
            create_log(connection)
        create_json_log(connection)
        # Skip create_debug_log — overlaps call_trace / journalctl.
        trace_path = init_call_trace_log(connection, getattr(connection, "caller_mobile", None))
        if trace_path:
            connection.logger.info(
                f"[{connection.uuid}] Call trace log: {trace_path}"
            )
        connection.logger.info(
            f"[{connection.uuid}] Call logging initialized (async)"
        )
    except Exception as exc:
        connection.logger.warning(
            f"[{connection.uuid}] Deferred call logging failed: {exc}"
        )


async def _start_stt_worker(connection, loop) -> None:
    """Start STT worker for the bot's configured provider."""
    if connection.stt_started:
        return
    provider = getattr(connection, "stt_provider", "azure") or "azure"
    if provider == "sarvam":
        connection.logger.info(f"[STT] [{connection.uuid}] Starting Sarvam STT worker...")
        asyncio.create_task(sarvam_stt_worker(connection))
    else:
        connection.logger.info(f"[STT] [{connection.uuid}] Starting Azure speech recognition worker...")
        loop.run_in_executor(None, speech_recognition_worker, connection.speech_audio_queue, connection, loop)
    connection.stt_started = True


async def handle_websocket_connection(websocket):
    """Handle WebSocket connection from telephony bridge."""
    connection = None
    tts_task = None
    
    try:
        connection = WebSocketConnection(websocket)
        connection.logger.info("Telephony bridge connected")
        
        # Initialize conversation as active immediately
        connection.conversation_active = True
        connection.logger.info(f"[{connection.uuid}] Conversation initialized as active")
        
        # runtime_errors = _runtime_config_errors()
        azure_cfg = connection.azure_speech_settings
        connection.logger.info(
            f"[{connection.uuid}] Runtime config validated "
            f"azure_key={'set' if azure_cfg.get('speech_key') else 'missing'} "
            f"azure_region={azure_cfg.get('speech_region') or 'missing'} "
            f"sarvam_key={'set' if connection.sarvam_settings.get('api_key') else 'missing'} "
            f"groq_key={'set' if connection.groq_api_key else 'missing'}"
        )
        # if runtime_errors:
        #     connection.logger.error(
        #         f"[{connection.uuid}] Missing runtime configuration: {', '.join(runtime_errors)}"
        #     )
        #     await websocket.close()
        #     return
        
        # Start the TTS worker.
        tts_task = asyncio.create_task(tts_worker(connection))
        loop = asyncio.get_event_loop()
        
        # Defer welcome until we receive the "start" event from adapter.
        
        async for message in websocket:
            try:
                data = json.loads(message)
                event_type = data.get('event')
                
                if event_type == 'connected':
                    connection.logger.info("Received connected event from bridge")
                    if connection.debug_logger:
                        connection.debug_logger.info(f"BRIDGE_EVENT: connected")
                    
                elif event_type == 'start':
                    start_data = data.get('start', {})
                    connection.logger.info(
                        f"Call started with start_keys={sorted(start_data.keys())}"
                    )
                    if connection.debug_logger:
                        connection.debug_logger.info(
                            f"BRIDGE_EVENT: start - keys={sorted(start_data.keys())}"
                        )
                    
                    # Extract call details
                    connection.call_uuid = start_data.get('call_sid') or start_data.get('callSid')
                    connection.client_id = start_data.get('account_sid') or start_data.get('accountSid') or 'default'
                    route_client_id = _extract_start_meta(start_data, "route_client_id")
                    if route_client_id:
                        connection.route_client_id = str(route_client_id).strip()
                        connection.client_id = connection.route_client_id
                    try:
                        from repositories.tenant_repository import TenantRepository

                        tenant_repo = TenantRepository()
                        tenant_from_meta = _extract_start_meta(start_data, "tenant_id")
                        if tenant_from_meta:
                            connection.tenant_id = str(tenant_from_meta).strip()
                        elif connection.call_uuid:
                            with __import__("repositories.query_builder", fromlist=["get_sqlalchemy_engine"]).get_sqlalchemy_engine().connect() as conn:
                                from sqlalchemy import text as _sql_text
                                row = conn.execute(
                                    _sql_text(
                                        "SELECT tenant_id FROM convoxccs_live_calls WHERE call_sid = :sid LIMIT 1"
                                    ),
                                    {"sid": connection.call_uuid},
                                ).fetchone()
                                if row and row._mapping.get("tenant_id"):
                                    connection.tenant_id = str(row._mapping["tenant_id"])
                        if not connection.tenant_id and connection.client_id:
                            connection.tenant_id = tenant_repo.get_tenant_id_for_client(connection.client_id)
                    except Exception as tenant_exc:
                        connection.logger.debug(
                            f"[{connection.uuid}] Tenant resolution skipped: {tenant_exc}"
                        )
                    custom_params = start_data.get("custom_parameters") or start_data.get("customParameters") or {}
                    if isinstance(custom_params, dict):
                        connection.start_custom_parameters = custom_params
                    connection.stream_sid = data.get('stream_sid') or data.get('streamSid')
                    media_fmt = start_data.get('mediaFormat') or start_data.get('media_format') or {}
                    connection.input_encoding = _normalize_audio_encoding(str(media_fmt.get('encoding', 'mulaw')))
                    connection.input_sample_rate = _extract_media_sample_rate(media_fmt)
                    connection.caller_mobile = (
                        _extract_caller_mobile(start_data)
                        or _extract_caller_mobile(start_data.get('custom_parameters') or start_data.get('customParameters') or {})
                    )
                    connection.call_direction = _extract_call_direction(data, start_data)
                    connection.call_type = data.get("call_type") or start_data.get("call_type") or connection.call_direction
                    custom_for_did = start_data.get("custom_parameters") or start_data.get("customParameters") or {}
                    if not isinstance(custom_for_did, dict):
                        custom_for_did = {}
                    connection.from_number = (
                        _extract_caller_mobile(start_data)
                        or _extract_caller_mobile(custom_for_did)
                    )
                    connection.to_number = (
                        _extract_did_number(start_data, direction="incoming")
                        or _extract_did_number(custom_for_did, direction="incoming")
                    )
                    connection.did_number = (
                        _extract_did_number(start_data, direction=connection.call_direction)
                        or _extract_did_number(custom_for_did, direction=connection.call_direction)
                        or connection.to_number
                        or connection.from_number
                    )
                    if connection.caller_mobile:
                        connection.logger.info(f"[{connection.uuid}] Caller mobile detected: {connection.caller_mobile}")
                    else:
                        connection.logger.info(f"[{connection.uuid}] Caller mobile not found in start data")
                    connection.logger.info(
                        f"[{connection.uuid}] Log scope tenant={connection.tenant_id or 'unknown'} "
                        f"direction={connection.call_direction} did={connection.did_number or 'unknown'}"
                    )

                    bot_id = _extract_bot_id_from_start(start_data) or _extract_bot_id_from_ws(websocket)
                    connection.logger.info(
                        f"[{connection.uuid}] start event keys={sorted(start_data.keys())} bot_id={bot_id or 'none'}"
                    )
                    if not bot_id:
                        connection.logger.error(
                            f"[{connection.uuid}] bot_id missing — cannot load DB provider credentials"
                        )
                        await websocket.close(code=1011, reason="bot_id required")
                        break

                    config = load_and_apply_bot_config(connection, bot_id)
                    # Init logs after bot/tenant resolution so paths include tenant_id.
                    await _init_call_logging(connection)
                    if config and config.resolved_system_prompt:
                        connection.logger.info(
                            f"[{connection.uuid}] Loaded dynamic BotConfig for bot_id={bot_id} "
                            f"source={config.source} prompt_len={len(config.resolved_system_prompt)}"
                        )
                    else:
                        connection.logger.info(
                            f"[{connection.uuid}] BotConfig not fully loaded for bot_id={bot_id}"
                        )

                    speech_errors = validate_connection_speech_config(connection)
                    if speech_errors:
                        connection.logger.error(
                            f"[{connection.uuid}] Refusing call — incomplete DB provider config: "
                            f"{'; '.join(speech_errors)}"
                        )
                        await websocket.close(code=1011, reason="provider config incomplete")
                        break

                    connection.logger.info(
                        f"[{connection.uuid}] Outbound TTS ready: provider={connection.tts_provider} "
                        f"voice={connection.tts_voice or '-'} model={(connection.sarvam_settings or {}).get('tts_model', '-')} "
                        f"voice_id={(connection.voice_settings or {}).get('voice_id', '-')} "
                        f"stt={connection.stt_provider}"
                    )

                    if not connection.welcome_sent:
                        welcome_message = (
                            connection.voice_settings.get("resolved_greeting")
                            or get_welcome_message(connection.client_id)
                        )
                        connection.is_streaming = True
                        connection.welcome_sent = True
                        connection.suppress_stt_during_welcome = True
                        await connection.tts_queue.put(welcome_message)
                        connection.logger.info(
                            f"[TTS] [{connection.uuid}] Welcome queued: {welcome_message}"
                        )

                    schedule_max_call_duration(connection)

                    asyncio.create_task(_start_stt_worker(connection, loop))
                    # asyncio.create_task(_init_call_logging(connection))

                    connection.logger.info(
                        f"[{connection.uuid}] Bridge media format encoding={connection.input_encoding} "
                        f"sample_rate={connection.input_sample_rate}Hz"
                    )

                    print(f"[{connection.uuid}] Call details extracted: {connection.call_uuid}, {connection.client_id}")
                    connection.logger.info(f"[{connection.uuid}] Call details extracted: {connection.call_uuid}, {connection.client_id}")
                    
                elif event_type == 'media':
                    # Handle incoming audio from bridge
                    media_data = data.get('media', {})
                    audio_b64 = media_data.get('payload')
                    
                    if audio_b64:
                        try:
                            # Decode base64 audio data
                            audio_data = base64.b64decode(audio_b64)
                            if connection.input_encoding == "mulaw":
                                audio_data = ulaw_to_pcm16(audio_data)
                            elif connection.input_encoding not in ("linear16", "pcm"):
                                connection.logger.warning(
                                    f"[{connection.uuid}] Unexpected input encoding "
                                    f"{connection.input_encoding}; treating payload as PCM16"
                                )
                            if not getattr(connection, "_first_caller_media_logged", False):
                                connection._first_caller_media_logged = True
                                try:
                                    rms = audioop.rms(audio_data, 2) if audio_data else 0
                                except Exception:
                                    rms = 0
                                connection.logger.info(
                                    f"[{connection.uuid}] First caller media bytes={len(audio_data)} "
                                    f"encoding={connection.input_encoding} "
                                    f"sample_rate={connection.input_sample_rate}Hz rms={rms}"
                                )
                            # Skip STT only while welcome TTS is actively playing (avoid echo).
                            if getattr(connection, "suppress_stt_during_welcome", False) and connection.tts_playing:
                                continue
                            if getattr(connection, "suppress_stt_during_welcome", False) and not connection.tts_playing:
                                connection.suppress_stt_during_welcome = False
                            # Drop low-energy bot-echo frames while TTS is playing (acoustic bleed).
                            if connection.tts_playing and not connection.enable_partial_llm:
                                if not _pcm_has_speech(audio_data, threshold=600):
                                    continue
                            audio_data = _boost_pcm_for_stt(audio_data)
                            chunk_rms = audioop.rms(audio_data, 2) if audio_data else 0
                            if _pcm_has_speech(audio_data, threshold=400):
                                connection.last_user_audio_ts = time.monotonic()
                                if connection.user_currently_speaking or connection.awaiting_stt_result:
                                    _schedule_silence_resume(connection)
                            elif chunk_rms >= 200:
                                diag_count = getattr(connection, "_stt_rms_diag_count", 0) + 1
                                connection._stt_rms_diag_count = diag_count
                                if diag_count <= 3 or diag_count % 100 == 0:
                                    connection.logger.info(
                                        f"[{connection.uuid}] Caller audio rms={chunk_rms} "
                                        f"(boosted, below speech threshold)"
                                    )
                            # Add to speech recognition queue (PCM16)
                            connection.speech_audio_queue.put(audio_data)
                        except Exception as e:
                            connection.logger.error(f"Error processing audio chunk: {e}")
                            print(f"[{connection.uuid}] Error processing audio chunk: {e}")
                            if connection.debug_logger:
                                connection.debug_logger.info(f"BRIDGE_EVENT: media - ERROR processing audio chunk: {e}")
                    
                elif event_type == 'dtmf':
                    # Handle DTMF events
                    dtmf_data = data.get('dtmf', {})
                    digit = dtmf_data.get('digit')
                    connection.logger.info(f"DTMF received: {digit}")
                    if connection.debug_logger:
                        connection.debug_logger.info(f"BRIDGE_EVENT: dtmf - digit={digit}")
                    
                elif event_type == 'clear':
                    if time.monotonic() < connection.ignore_bridge_clear_until_ts:
                        connection.logger.info(f"[{connection.uuid}] Ignoring echoed clear event from bridge")
                        if connection.debug_logger:
                            connection.debug_logger.info(f"BRIDGE_EVENT: clear ignored - echoed clear")
                        continue
                    if getattr(connection, "pending_hangup", False):
                        connection.logger.info(
                            f"[{connection.uuid}] Ignoring clear event (hangup pending)"
                        )
                        continue
                    # Handle clear event - stop current TTS streaming
                    connection.logger.info(f"[{connection.uuid}] Clear event received - stopping TTS streaming")
                    print(f"[{connection.uuid}] Clear event received - stopping TTS streaming")
                    if connection.debug_logger:
                        connection.debug_logger.info(f"BRIDGE_EVENT: clear - stopping TTS streaming")
                    connection.is_streaming = False
                    connection.tts_playing = False
                    # Clear any pending TTS messages
                    while not connection.tts_queue.empty():
                        try:
                            connection.tts_queue.get_nowait()
                        except asyncio.QueueEmpty:
                            break
                    
                elif event_type == 'stop':
                    # Handle call end
                    stop_data = data.get('stop', {})
                    reason = stop_data.get('reason', 'unknown')
                    connection.logger.info(f"Call ended: {reason}")
                    if connection.debug_logger:
                        connection.debug_logger.info(f"BRIDGE_EVENT: stop - reason={reason}")
                        connection.debug_logger.info(f"=== CALL DEBUG LOG ENDED ===")
                    break
                    
            except json.JSONDecodeError:
                connection.logger.warning(f"Invalid JSON received: {message}")
            except Exception as e:
                connection.logger.error(f"Error processing message: {e}")
                
    except websockets.exceptions.ConnectionClosed:
        if connection:
            connection.logger.info("WebSocket connection closed")
    except Exception as e:
        if connection:
            connection.logger.error(f"Error in WebSocket connection: {e}")
        print(f"Connection error: {e}")
    finally:
        # Signal termination to background workers.
        if connection:
            cancel_max_call_duration(connection)
        if connection and tts_task:
            await connection.tts_queue.put(None)
            connection.speech_audio_queue.put(None)
            await tts_task
        if connection:   # Write cost/token summary into the transcription JSON (if any)
            finalize_transcription_log(getattr(connection, "log_file", None))
            finalize_call_trace_log(connection)
            connection.logger.info(
                f"Telephony bridge disconnected. Estimated cost=${connection.estimated_cost:.2f} "
                f"metrics={connection.metrics}"
            )
