#!/usr/bin/env python3
"""Dummy voicebot WebSocket for call-flow testing without paid bot usage.

Run this server and use its ws:// URL as the vendor/bot websocket_url. It accepts
the same JSON media events used by the G.711 bridge and sends dummy audio frames
back to the call.

Examples:
  python3 /home/sruthi/dummy_voicebot_ws.py serve --host 0.0.0.0 --port 8787 --mode silence
  python3 /home/sruthi/dummy_voicebot_ws.py serve --host 0.0.0.0 --port 8787 --mode tone
  python3 /home/sruthi/dummy_voicebot_ws.py test --url ws://127.0.0.1:8787/ws
"""

from __future__ import annotations

import argparse
import asyncio
import audioop
import base64
import json
import logging
import math
import time
import uuid
from dataclasses import dataclass
from typing import Any, Dict, Optional

from aiohttp import WSMsgType, web


LOG = logging.getLogger("dummy_voicebot_ws")
FRAME_MS = 20


def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


def _json_loads(raw: str) -> Dict[str, Any]:
    data = json.loads(raw)
    return data if isinstance(data, dict) else {}


def _get_nested(data: Dict[str, Any], *keys: str) -> Any:
    cur: Any = data
    for key in keys:
        if not isinstance(cur, dict):
            return None
        cur = cur.get(key)
    return cur


def _first_present(data: Dict[str, Any], *paths: tuple[str, ...]) -> Any:
    for path in paths:
        value = _get_nested(data, *path)
        if value is not None:
            return value
    return None


def _normalize_encoding(value: Any) -> str:
    enc = str(value or "mulaw").strip().lower()
    if enc in {"audio/x-l16", "linear16", "l16", "pcm", "pcm16"}:
        return "linear16"
    if enc in {"pcmu", "ulaw", "mulaw", "mu-law", "audio/pcmu"}:
        return "mulaw"
    if enc in {"pcma", "alaw", "a-law", "audio/pcma"}:
        return "alaw"
    return "mulaw"


def _pcm_silence(sample_rate: int) -> bytes:
    samples = max(1, int(sample_rate * FRAME_MS / 1000))
    return b"\x00\x00" * samples


def _pcm_tone(sample_rate: int, *, frequency: float, amplitude: int, phase: float) -> tuple[bytes, float]:
    samples = max(1, int(sample_rate * FRAME_MS / 1000))
    frames = bytearray()
    for index in range(samples):
        angle = phase + (2.0 * math.pi * frequency * index / sample_rate)
        value = int(max(-32767, min(32767, math.sin(angle) * amplitude)))
        frames.extend(value.to_bytes(2, "little", signed=True))
    phase = (phase + (2.0 * math.pi * frequency * samples / sample_rate)) % (2.0 * math.pi)
    return bytes(frames), phase


def _encode_audio(pcm: bytes, encoding: str) -> bytes:
    if encoding == "linear16":
        return pcm
    if encoding == "alaw":
        return audioop.lin2alaw(pcm, 2)
    return audioop.lin2ulaw(pcm, 2)


def _frame_bytes(
    *,
    mode: str,
    encoding: str,
    sample_rate: int,
    tone_frequency: float,
    tone_amplitude: int,
    phase: float,
) -> tuple[bytes, float]:
    if mode == "tone":
        pcm, phase = _pcm_tone(
            sample_rate,
            frequency=tone_frequency,
            amplitude=tone_amplitude,
            phase=phase,
        )
    else:
        pcm = _pcm_silence(sample_rate)
    return _encode_audio(pcm, encoding), phase


@dataclass
class SessionState:
    stream_sid: str
    call_sid: str
    encoding: str
    sample_rate: int
    inbound_frames: int = 0
    outbound_frames: int = 0
    phase: float = 0.0


def _update_from_start(state: SessionState, data: Dict[str, Any]) -> None:
    stream_sid = (
        data.get("stream_sid")
        or data.get("streamSid")
        or _first_present(data, ("start", "stream_sid"), ("start", "streamSid"))
    )
    call_sid = _first_present(data, ("start", "call_sid"), ("start", "callSid"))
    encoding = _first_present(
        data,
        ("start", "media_format", "encoding"),
        ("start", "mediaFormat", "encoding"),
        ("start", "media_format", "name"),
        ("start", "mediaFormat", "name"),
    )
    sample_rate = _first_present(
        data,
        ("start", "media_format", "sample_rate"),
        ("start", "mediaFormat", "sampleRate"),
        ("start", "custom_parameters", "sample_rate"),
        ("start", "customParameters", "sample_rate"),
    )

    if stream_sid:
        state.stream_sid = str(stream_sid)
    if call_sid:
        state.call_sid = str(call_sid)
    if encoding:
        state.encoding = _normalize_encoding(encoding)
    if sample_rate:
        try:
            state.sample_rate = int(sample_rate)
        except (TypeError, ValueError):
            pass


def _media_event(state: SessionState, payload: bytes) -> Dict[str, Any]:
    state.outbound_frames += 1
    return {
        "event": "media",
        "sequence_number": state.outbound_frames,
        "stream_sid": state.stream_sid,
        "media": {
            "chunk": state.outbound_frames,
            "timestamp": int(time.time() * 1000),
            "payload": _b64(payload),
        },
        "sample_rate": state.sample_rate,
        "encoding": state.encoding,
    }


def _stop_event(state: SessionState, reason: str) -> Dict[str, Any]:
    return {
        "event": "stop",
        "stream_sid": state.stream_sid,
        "stop": {"call_sid": state.call_sid, "reason": reason},
    }


async def handle_ws(request: web.Request) -> web.WebSocketResponse:
    ws = web.WebSocketResponse(heartbeat=30)
    await ws.prepare(request)

    app = request.app
    state = SessionState(
        stream_sid=f"dummy-{uuid.uuid4().hex[:8]}",
        call_sid=f"dummy-call-{uuid.uuid4().hex[:8]}",
        encoding=_normalize_encoding(request.query.get("encoding") or app["encoding"]),
        sample_rate=int(request.query.get("sample_rate") or app["sample_rate"]),
    )

    peer = request.remote or "unknown"
    LOG.info("connected peer=%s encoding=%s sample_rate=%s", peer, state.encoding, state.sample_rate)

    async def send_dummy_audio() -> None:
        delay = FRAME_MS / 1000.0
        started_at = time.monotonic()
        duration = float(app["duration"])
        while not ws.closed:
            if duration > 0 and time.monotonic() - started_at >= duration:
                await ws.send_json(_stop_event(state, "dummy_duration_finished"))
                await ws.close()
                return
            payload, state.phase = _frame_bytes(
                mode=app["mode"],
                encoding=state.encoding,
                sample_rate=state.sample_rate,
                tone_frequency=float(app["tone_frequency"]),
                tone_amplitude=int(app["tone_amplitude"]),
                phase=state.phase,
            )
            await ws.send_json(_media_event(state, payload))
            await asyncio.sleep(delay)

    sender: Optional[asyncio.Task[None]] = None
    if app["send_immediately"]:
        sender = asyncio.create_task(send_dummy_audio())

    try:
        async for msg in ws:
            if msg.type != WSMsgType.TEXT:
                continue
            try:
                data = _json_loads(msg.data)
            except json.JSONDecodeError:
                LOG.debug("ignored non-json message from peer=%s", peer)
                continue

            event = str(data.get("event") or "").lower()
            if event == "start":
                _update_from_start(state, data)
                LOG.info(
                    "start peer=%s call_sid=%s stream_sid=%s encoding=%s sample_rate=%s",
                    peer,
                    state.call_sid,
                    state.stream_sid,
                    state.encoding,
                    state.sample_rate,
                )
                if sender is None:
                    sender = asyncio.create_task(send_dummy_audio())
            elif event == "media":
                state.inbound_frames += 1
                if state.inbound_frames % 50 == 0:
                    LOG.info(
                        "media peer=%s call_sid=%s inbound_frames=%s outbound_frames=%s",
                        peer,
                        state.call_sid,
                        state.inbound_frames,
                        state.outbound_frames,
                    )
            elif event == "stop":
                LOG.info("stop peer=%s call_sid=%s", peer, state.call_sid)
                break
    finally:
        if sender:
            sender.cancel()
        LOG.info(
            "closed peer=%s call_sid=%s inbound_frames=%s outbound_frames=%s",
            peer,
            state.call_sid,
            state.inbound_frames,
            state.outbound_frames,
        )

    return ws


async def handle_health(request: web.Request) -> web.Response:
    return web.json_response(
        {
            "ok": True,
            "service": "dummy_voicebot_ws",
            "websocket_path": "/ws",
            "mode": request.app["mode"],
            "encoding": request.app["encoding"],
            "sample_rate": request.app["sample_rate"],
        }
    )


async def serve(args: argparse.Namespace) -> None:
    app = web.Application()
    app["mode"] = args.mode
    app["encoding"] = args.encoding
    app["sample_rate"] = args.sample_rate
    app["duration"] = args.duration
    app["send_immediately"] = args.send_immediately
    app["tone_frequency"] = args.tone_frequency
    app["tone_amplitude"] = args.tone_amplitude
    app.router.add_get("/health", handle_health)
    app.router.add_get("/ws", handle_ws)

    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, args.host, args.port)
    await site.start()
    LOG.info("dummy websocket listening on ws://%s:%s/ws", args.host, args.port)
    LOG.info("health check available on http://%s:%s/health", args.host, args.port)

    try:
        await asyncio.Event().wait()
    finally:
        await runner.cleanup()


async def test_client(args: argparse.Namespace) -> None:
    import aiohttp

    stream_sid = f"test-stream-{uuid.uuid4().hex[:8]}"
    call_sid = f"test-call-{uuid.uuid4().hex[:8]}"
    pcm = _pcm_silence(args.sample_rate)
    payload = _encode_audio(pcm, _normalize_encoding(args.encoding))

    async with aiohttp.ClientSession() as session:
        async with session.ws_connect(args.url, heartbeat=20) as ws:
            await ws.send_json({"event": "connected"})
            await ws.send_json(
                {
                    "event": "start",
                    "stream_sid": stream_sid,
                    "start": {
                        "stream_sid": stream_sid,
                        "call_sid": call_sid,
                        "media_format": {
                            "encoding": _normalize_encoding(args.encoding),
                            "sample_rate": args.sample_rate,
                        },
                    },
                }
            )

            async def send_media() -> None:
                for chunk in range(args.frames):
                    await ws.send_json(
                        {
                            "event": "media",
                            "stream_sid": stream_sid,
                            "media": {
                                "chunk": chunk + 1,
                                "timestamp": chunk * FRAME_MS,
                                "payload": _b64(payload),
                            },
                        }
                    )
                    await asyncio.sleep(FRAME_MS / 1000.0)

            sender = asyncio.create_task(send_media())
            received = 0
            async for msg in ws:
                if msg.type != WSMsgType.TEXT:
                    continue
                data = _json_loads(msg.data)
                event = data.get("event")
                print(json.dumps(data, indent=2)[:1000])
                if event == "media":
                    received += 1
                if received >= args.expect_frames:
                    break
            sender.cancel()
            await ws.close()


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Dummy voicebot websocket server/test client")
    parser.add_argument("--log-level", default="INFO", help="DEBUG, INFO, WARNING, ERROR")
    sub = parser.add_subparsers(dest="command", required=True)

    serve_parser = sub.add_parser("serve", help="Run dummy websocket server")
    serve_parser.add_argument("--host", default="0.0.0.0")
    serve_parser.add_argument("--port", type=int, default=8787)
    serve_parser.add_argument("--mode", choices=["silence", "tone"], default="silence")
    serve_parser.add_argument("--encoding", choices=["mulaw", "alaw", "linear16"], default="mulaw")
    serve_parser.add_argument("--sample-rate", type=int, default=8000)
    serve_parser.add_argument("--duration", type=float, default=0.0, help="Seconds to stream; 0 means until client disconnects")
    serve_parser.add_argument("--send-immediately", action="store_true", help="Send audio before receiving start")
    serve_parser.add_argument("--tone-frequency", type=float, default=440.0)
    serve_parser.add_argument("--tone-amplitude", type=int, default=4000)
    serve_parser.set_defaults(func=serve)

    test_parser = sub.add_parser("test", help="Connect to a websocket and verify dummy media is returned")
    test_parser.add_argument("--url", required=True)
    test_parser.add_argument("--encoding", choices=["mulaw", "alaw", "linear16"], default="mulaw")
    test_parser.add_argument("--sample-rate", type=int, default=8000)
    test_parser.add_argument("--frames", type=int, default=50)
    test_parser.add_argument("--expect-frames", type=int, default=5)
    test_parser.set_defaults(func=test_client)
    return parser


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()
    logging.basicConfig(
        level=getattr(logging, str(args.log_level).upper(), logging.INFO),
        format="%(asctime)s %(levelname)s %(name)s - %(message)s",
    )
    asyncio.run(args.func(args))


if __name__ == "__main__":
    main()

