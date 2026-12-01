# streamer.py

import asyncio
import base64
import time
import audioop
from config import FRAME_DURATION_MS
from audio_utils import split_frames

async def stream_audio(ws, session, audio_bytes):
    session.is_speaking = True
    session.stop_audio = False

    chunk_id = 1
    print(f"[voicebot] stream_start: call_id={session.call_id} bytes={len(audio_bytes)}")

    frames = list(split_frames(audio_bytes, session.sample_rate))
    # Small jitter buffer: delay start by a few frames (do not drop audio)
    jitter_frames = 4  # ~80ms at 20ms/frame

    # Precise pacing to reduce drift/jitter
    frame_duration = FRAME_DURATION_MS / 1000.0
    next_send = time.monotonic()
    last_send = None
    total_gap = 0.0
    gap_samples = 0

    # Preload delay to simulate jitter buffer
    if frames and jitter_frames > 0:
        await asyncio.sleep(jitter_frames * frame_duration)

    for frame in frames:

        if session.stop_audio:
            print(f"[voicebot] stream_stop: call_id={session.call_id} reason=stop_audio chunk_id={chunk_id}")
            break

        # Adapter expects mulaw by default; convert PCM16 -> mulaw for cleaner playback
        try:
            frame = audioop.lin2ulaw(frame, 2)
        except Exception:
            pass
        payload = base64.b64encode(frame).decode()

        msg = {
            "event": "media",
            "sequence_number": session.sequence_number,
            "stream_sid": session.stream_sid,
            "media": {
                "chunk": chunk_id,
                "timestamp": str(int(time.time() * 1000)),
                "payload": payload
            }
        }

        send_start = time.monotonic()
        try:
            await ws.send_json(msg)
        except Exception as e:
            # WebSocket disconnected; stop streaming gracefully
            session.stop_audio = True
            print(f"[voicebot] stream_error: call_id={session.call_id} error={e}")
            break
        if last_send is not None:
            gap = send_start - last_send
            total_gap += gap
            gap_samples += 1
        last_send = send_start

        session.sequence_number += 1
        chunk_id += 1

        # Precise pacing
        next_send += frame_duration
        sleep_for = max(0.0, next_send - time.monotonic())
        if sleep_for:
            await asyncio.sleep(sleep_for)

    session.is_speaking = False
    avg_gap = (total_gap / gap_samples) if gap_samples else 0.0
    print(f"[voicebot] stream_end: call_id={session.call_id} chunks={chunk_id-1} avg_gap={avg_gap:.4f}s")

   
    try:
        await ws.send_json({
            "event": "mark",
            "sequence_number": session.sequence_number,
            "stream_sid": session.stream_sid,
            "mark": {
                "name": f"audio_played_{chunk_id}"
            }
        })
    except Exception as e:
        print(f"[voicebot] mark_error: call_id={session.call_id} error={e}")

    session.sequence_number += 1
