"""Hangup, transfer, and TTS barge-in control."""
import asyncio
import json
import os
import time
from datetime import datetime
from typing import Optional

from services.voicebot.generation import _invalidate_active_response

async def graceful_hangup(connection):
    """Perform graceful hangup after TTS completion."""
    print(f"[{connection.uuid}] Performing graceful hangup")
    connection.logger.info(f"[{connection.uuid}] Performing graceful hangup")
    
    # Send stop event to bridge
    stop_event = {
        "event": "stop",
        "stop": {
            "call_sid": connection.call_uuid,
            "account_sid": connection.client_id,
            "reason": "conversation_ended"
        }
    }
    
    try:
        print(f"[{connection.uuid}] Sending stop event to bridge")
        connection.logger.info(f"[{connection.uuid}] Sending stop event to bridge")
        await connection.websocket.send(json.dumps(stop_event))
        
        print(f"[{connection.uuid}] Closing WebSocket connection")
        connection.logger.info(f"[{connection.uuid}] Closing WebSocket connection")
        await connection.websocket.close()
        
        print(f"[{connection.uuid}] Hangup completed successfully")
        connection.logger.info(f"[{connection.uuid}] Hangup completed successfully")
        
    except Exception as e:
        print(f"[{connection.uuid}] Error during hangup: {e}")
        connection.logger.error(f"[{connection.uuid}] Error during hangup: {e}")
    finally:
        hangup_event = getattr(connection, "hangup_complete_event", None)
        if hangup_event:
            hangup_event.set()


def _transfer_target_from_bot_config(connection) -> str:
    """Read transfer DID/URI from this bot's transfer_call tool handler_config."""
    bot_config = getattr(connection, "bot_config", None)
    if not bot_config:
        return ""
    for tool in getattr(bot_config, "tools", None) or []:
        if getattr(tool, "tool_name", None) != "transfer_call":
            continue
        if not getattr(tool, "enabled", True):
            continue
        hc = getattr(tool, "handler_config", None) or {}
        for key in ("target", "transfer_to", "target_number", "to"):
            val = str(hc.get(key) or "").strip()
            if val:
                return val
    return ""


def _transfer_mode_from_bot_config(connection) -> str:
    """Read transfer mode from bot transfer_call tool handler_config (warm | refer | soft | auto)."""
    bot_config = getattr(connection, "bot_config", None)
    if not bot_config:
        return ""
    for tool in getattr(bot_config, "tools", None) or []:
        if getattr(tool, "tool_name", None) != "transfer_call":
            continue
        if not getattr(tool, "enabled", True):
            continue
        hc = getattr(tool, "handler_config", None) or {}
        for key in ("mode", "transfer_mode"):
            val = str(hc.get(key) or "").strip().lower()
            if val:
                return val
    return ""


def resolve_transfer_target(connection, target: Optional[str] = None) -> str:
    """
    Resolve transfer destination for this call.

    Priority:
      1) explicit target argument
      2) bot transfer_call.handler_config.target (per-bot)
      3) VOICEBOT_TRANSFER_TARGET env (global fallback)
    """
    explicit = (target or "").strip()
    if explicit:
        return explicit
    from_bot = _transfer_target_from_bot_config(connection)
    if from_bot:
        return from_bot
    return os.getenv("VOICEBOT_TRANSFER_TARGET", "").strip()


async def _send_transfer_event(
    connection,
    reason: str = "caller_requested_transfer",
    target: Optional[str] = None,
):
    resolved = resolve_transfer_target(connection, target=target)
    if not resolved:
        connection.logger.warning(
            f"[{connection.uuid}] Transfer requested but no target configured "
            f"(bot transfer_call.handler_config.target or VOICEBOT_TRANSFER_TARGET); "
            f"transfer not sent"
        )
        return
    transfer_mode = _transfer_mode_from_bot_config(connection)
    if not transfer_mode:
        transfer_mode = (os.getenv("VOICEBOT_TRANSFER_MODE") or "").strip().lower()

    payload = {
        "event": "transfer",
        "streamSid": getattr(connection, "stream_sid", None),
        "transfer": {
            "to": "9948272799",
            "reason": reason,
            "mode": transfer_mode,
            "timestamp": datetime.utcnow().isoformat() + "Z",
        },
    }    
    try:
        await connection.websocket.send(json.dumps(payload))
        connection.logger.info(
            f"[{connection.uuid}] Transfer event sent to adapter target={resolved} "
            f"reason={reason} mode={transfer_mode or 'auto'}"
        )
    except Exception as e:
        connection.logger.error(f"[{connection.uuid}] ERROR sending transfer event: {e}")


async def _interrupt_current_tts(connection, reason: str = "user_interruption", remember_message: bool = True):
    # Never barge into a forced disconnect (max duration / confirmed hangup).
    if getattr(connection, "pending_hangup", False):
        connection.logger.info(
            f"[{connection.uuid}] Ignoring TTS interrupt reason={reason} (hangup pending)"
        )
        return False

    should_interrupt_tts = connection.tts_playing or not connection.tts_queue.empty()
    if not should_interrupt_tts:
        return False

    _invalidate_active_response(connection, reason=reason)
    if remember_message and connection.current_tts_message:
        connection.interrupted_tts_message = connection.current_tts_message

    connection.is_streaming = False
    connection.tts_playing = False
    # FIX: Reduced from 1.5 to 0.8 seconds
    connection.ignore_bridge_clear_until_ts = time.monotonic() + 0.8

    while not connection.tts_queue.empty():
        try:
            connection.tts_queue.get_nowait()
        except asyncio.QueueEmpty:
            break

    try:
        clear_event = {
            "event": "clear",
            "clear": {
                "call_sid": connection.call_uuid,
                "account_sid": connection.client_id,
                "reason": reason
            }
        }
        await connection.websocket.send(json.dumps(clear_event))
        connection.logger.info(f"[{connection.uuid}] Clear event sent to bridge ({reason})")
        if connection.debug_logger:
            connection.debug_logger.info(f"TTS_EVENT: clear event sent - reason={reason}")
    except Exception as e:
        connection.logger.error(f"[{connection.uuid}] ERROR sending clear event: {e}")

    connection.logger.info(f"[{connection.uuid}] TTS interrupted - streaming stopped, queue cleared")
    connection.metrics["interruptions"] += 1
    if connection.debug_logger:
        connection.debug_logger.info(f"TTS_EVENT: interrupted - reason={reason}")
    return True


async def _resume_interrupted_tts_after_silence(connection):
    try:
        resume_delay_s = max(0.35, min(float(connection.resume_after_silence_s or 0.9), 1.2))
        await asyncio.sleep(resume_delay_s)
        if not connection.conversation_active or connection.pending_hangup:
            return
        silence_for = time.monotonic() - connection.last_user_audio_ts
        if silence_for < resume_delay_s:
            return
        if connection.tts_playing or not connection.interrupted_tts_message:
            return

        resume_message = connection.interrupted_tts_message
        connection.interrupted_tts_message = ""
        connection.user_currently_speaking = False
        connection.is_streaming = True
        await connection.tts_queue.put(resume_message)
        connection.logger.info(
            f"[{connection.uuid}] Resuming interrupted TTS after {silence_for:.2f}s silence"
        )
        if connection.debug_logger:
            connection.debug_logger.info(
                f"TTS_EVENT: resumed after silence - {silence_for:.2f}s"
            )
    except asyncio.CancelledError:
        raise
    except Exception as e:
        connection.logger.error(f"[{connection.uuid}] ERROR resuming interrupted TTS: {e}")


def _schedule_silence_resume(connection):
    existing_task = connection.silence_resume_task
    if existing_task and not existing_task.done():
        existing_task.cancel()
    connection.silence_resume_task = asyncio.create_task(
        _resume_interrupted_tts_after_silence(connection)
    )


async def _handle_live_user_audio(connection):
    connection.last_user_audio_ts = time.monotonic()
    connection.user_currently_speaking = True
    interrupted = await _interrupt_current_tts(
        connection,
        reason="live_user_audio",
        remember_message=True,
    )
    if interrupted:
        connection.awaiting_stt_result = True
    _schedule_silence_resume(connection)


def cancel_max_call_duration(connection) -> None:
    task = getattr(connection, "max_call_duration_task", None)
    if task and not task.done():
        task.cancel()
    connection.max_call_duration_task = None


def schedule_max_call_duration(connection) -> None:
    """Start a one-shot timer that ends the call after max_call_duration_seconds (if set)."""
    from services.voicebot.intent import (
        get_max_call_duration_message,
        get_max_call_duration_seconds,
    )
    from services.voicebot.text import remove_special_characters

    cancel_max_call_duration(connection)
    vs = getattr(connection, "voice_settings", None) or {}
    if getattr(connection, "bot_config", None) and connection.bot_config.voice_settings:
        vs = {**vs, **(connection.bot_config.voice_settings or {})}
    limit_s = get_max_call_duration_seconds(vs)
    if limit_s <= 0:
        return

    async def _expire():
        try:
            await asyncio.sleep(limit_s)
            if not getattr(connection, "conversation_active", False):
                return
            if getattr(connection, "pending_hangup", False):
                return
            if getattr(connection, "transfer_initiated", False):
                return
            message = get_max_call_duration_message(vs)
            connection.conversation_active = False
            connection.pending_hangup = True
            connection.is_streaming = True
            await connection.tts_queue.put(remove_special_characters(message))
            connection.logger.info(
                "[%s] Max call duration reached (%ss); hangup pending after TTS",
                connection.uuid,
                limit_s,
            )
        except asyncio.CancelledError:
            return
        except Exception as exc:
            connection.logger.warning(
                "[%s] Max call duration timer failed: %s", connection.uuid, exc
            )

    connection.call_started_monotonic = time.monotonic()
    connection.max_call_duration_task = asyncio.create_task(_expire())
    connection.logger.info(
        "[%s] Max call duration scheduled for %ss", connection.uuid, limit_s
    )
