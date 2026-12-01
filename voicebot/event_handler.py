# event_handler.py

import base64
import time
import asyncio
import json
import audioop

from session_manager import create_session, clear_session, sessions
from audio_processor import AudioProcessor
from stt import speech_to_text
from tts import synthesize
from intent_engine import detect_intent, RESPONSES
from llm_engine import generate
from streamer import stream_audio

processors = {}

def _log_received_event(msg):
    event = msg.get("event")
    stream_sid = msg.get("stream_sid") or msg.get("streamSid")
    media = msg.get("media", {})
    payload = media.get("payload")

    summary = {
        "event": event,
        "stream_sid": stream_sid,
        "has_media": bool(media),
        "payload_size": len(payload) if isinstance(payload, str) else 0,
        "keys": sorted(list(msg.keys())),
    }

    print(f"[voicebot] received_event: {json.dumps(summary)}")

def _get_greeting_text():
    return "Hello! Thank you for calling. How can I help you today?"

def _min_stt_bytes(sample_rate, min_seconds=1.0):
    return int(sample_rate * 2 * min_seconds)

async def _play_text(session, ws, text, send_stop_after=False, stop_reason="conversation_ended"):
    try:
        for part in text.split("."):
            if not part.strip():
                continue
            if session.stop_audio:
                break
            print(f"[voicebot] tts_part: call_id={session.call_id} text={part.strip()!r}")
            audio_bytes = await asyncio.to_thread(
                synthesize, part.strip(), session.sample_rate
            )
            print(f"[voicebot] tts_audio: call_id={session.call_id} bytes={len(audio_bytes)}")
            if session.stop_audio:
                break
            await stream_audio(ws, session, audio_bytes)
            if session.stop_audio:
                break
        if send_stop_after and not session.stop_audio:
            try:
                await ws.send_json({
                    "event": "stop",
                    "sequence_number": session.sequence_number,
                    "stream_sid": session.stream_sid,
                    "stop": {
                        "call_sid": session.call_id,
                        "reason": stop_reason
                    }
                })
                session.sequence_number += 1
                print(f"[voicebot] stop_sent: call_id={session.call_id} reason={stop_reason}")
            except Exception as e:
                print(f"[voicebot] stop_send_error: call_id={session.call_id} error={e}")
    except Exception as e:
        print(f"[voicebot] playback_error: call_id={session.call_id} error={e}")

async def handle_event(ws, msg):

    _log_received_event(msg)

    event = msg.get("event")

    # ---------------- CONNECTED ----------------
    if event == "connected":
        return

    # ---------------- START ----------------
    elif event == "start":

        start_data = msg.get("start", {})

        call_id = start_data.get("call_sid") or start_data.get("callSid")
        stream_sid = (
            start_data.get("stream_sid")
            or start_data.get("streamSid")
            or msg.get("stream_sid")
            or msg.get("streamSid")
        )

        if not call_id or not stream_sid:
            return

        session = create_session(call_id, stream_sid)

        processors[call_id] = AudioProcessor()

        custom_params = start_data.get("custom_parameters") or start_data.get("customParameters") or {}
        session.sample_rate = custom_params.get("sample_rate", 8000)
        print(f"[voicebot] start_session: call_id={call_id} stream_sid={stream_sid} sample_rate={session.sample_rate}")

        # Send greeting as media audio on start
        try:
            greeting_text = _get_greeting_text()
            print(f"[voicebot] greeting_text: call_id={call_id} text={greeting_text!r}")
            # Run TTS playback in background so we keep receiving media
            if session.playback_task and not session.playback_task.done():
                session.stop_audio = True
            session.stop_audio = False
            session.playback_task = asyncio.create_task(_play_text(session, ws, greeting_text))
        except Exception as e:
            print(f"[voicebot] greeting_error: call_id={call_id} error={e}")

    # ---------------- MEDIA ----------------
    elif event == "media":

        stream_sid = msg.get("stream_sid") or msg.get("streamSid")
        media = msg.get("media", {})
        payload = media.get("payload")

        if not stream_sid or not payload:
            return

        session = next(
            (s for s in sessions.values() if s.stream_sid == stream_sid),
            None
        )

        if not session:
            return

        processor = processors.get(session.call_id)
        if not processor:
            return

        audio = base64.b64decode(payload)
        # Adapter sends mulaw; decode to 16-bit PCM for STT
        try:
            audio = audioop.ulaw2lin(audio, 2)
        except Exception:
            pass
        processor.add_audio(audio)
        print(f"[voicebot] media_buffer: call_id={session.call_id} bytes={len(processor.buffer)}")

        # Trigger STT on short pause, or after max chunk/time even if no silence
        min_bytes = _min_stt_bytes(session.sample_rate, min_seconds=1.0)
        max_bytes = _min_stt_bytes(session.sample_rate, min_seconds=3.0)
        now_ts = time.time()
        elapsed = now_ts - (session.last_stt_time or 0.0)

        should_stt = False
        if len(processor.buffer) >= max_bytes:
            should_stt = True
        elif processor.is_silence() and len(processor.buffer) >= min_bytes:
            should_stt = True
        elif elapsed >= 2.0 and len(processor.buffer) >= min_bytes:
            should_stt = True

        if not should_stt:
            return

        chunk = processor.get_chunk()
        session.last_stt_time = now_ts

        print(f"[voicebot] stt_chunk: call_id={session.call_id} bytes={len(chunk)} sample_rate={session.sample_rate}")
        text = await asyncio.to_thread(speech_to_text, chunk, session.sample_rate)
        text = text.lower().strip()
        print(f"[voicebot] stt_text: call_id={session.call_id} text={text!r}")

        if not text:
            return
        
        # Barge-in only when we have valid STT text
        if session.is_speaking:
            session.stop_audio = True
            if session.playback_task and not session.playback_task.done():
                session.playback_task.cancel()

        intent = detect_intent(text)
        print(f"[voicebot] intent: call_id={session.call_id} intent={intent!r}")

        send_stop_after = False
        if intent:
            response = RESPONSES[intent]
            if intent == "goodbye":
                send_stop_after = True
        else:
            response = await asyncio.to_thread(generate, session, text)
        print(f"[voicebot] response: call_id={session.call_id} len={len(response)}")

        # Run TTS playback in background so we keep receiving media
        if session.playback_task and not session.playback_task.done():
            session.stop_audio = True
        session.stop_audio = False
        print(f"[voicebot] playback_start: call_id={session.call_id} parts={len(response.split('.'))}")
        session.playback_task = asyncio.create_task(
            _play_text(session, ws, response, send_stop_after=send_stop_after)
        )

    # ---------------- CLEAR ----------------
    elif event == "clear":

        stream_sid = msg.get("stream_sid") or msg.get("streamSid")

        session = next(
            (s for s in sessions.values() if s.stream_sid == stream_sid),
            None
        )

        if session:
            session.stop_audio = True

    # ---------------- DTMF ----------------
    elif event == "dtmf":

        digit = msg.get("dtmf", {}).get("digit")
        stream_sid = msg.get("stream_sid") or msg.get("streamSid")

        if not digit or not stream_sid:
            return

        session = next(
            (s for s in sessions.values() if s.stream_sid == stream_sid),
            None
        )

        if not session:
            return

        if digit == "1":
            await ws.send_json({
                "event": "transfer",
                "streamId": session.stream_sid,
                "target_number": "+919XXXXXXXXX",
                "timestamp": time.strftime("%Y-%m-%dT%H:%M:%S"),
                "message": "User pressed 1"
            })

    # ---------------- STOP ----------------
    elif event == "stop":

        stop_data = msg.get("stop", {})
        call_id = (
            stop_data.get("call_sid")
            or stop_data.get("callSid")
            or msg.get("call_sid")
            or msg.get("callSid")
        )

        if not call_id:
            return

        print(f"[voicebot] stop_event: call_id={call_id}")
        clear_session(call_id)
        processors.pop(call_id, None)
