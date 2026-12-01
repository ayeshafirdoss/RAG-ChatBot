#!/usr/bin/env python3
"""Debug a voice bot WebSocket without placing a phone call.

This script is useful when you need to confirm:
- what encoding/sample rate you are sending in the initial start event
- what encoding/sample rate the bot responds with
- whether the bot is sending any media or transcript events at all

Examples:
  python3 scripts/ws_debug_client.py --url "https://vb-platform.infra.kapturecrm.com/telephony/inbound/KEY2000097/13098f36a8a7df28"
  python3 scripts/ws_debug_client.py --url "wss://example.com/ws" --protocol convox --our-sample-rate 8000
"""

from __future__ import annotations

import argparse
import asyncio
import audioop
import base64
import json
import math
import os
import sys
import uuid
import wave
from typing import Any, Dict, Optional
from urllib.parse import urlparse

import aiohttp
import numpy as np

try:
    import sounddevice as sd
except Exception as exc:  # pragma: no cover - environment dependent
    sd = None
    SOUNDDEVICE_IMPORT_ERROR = exc
else:
    SOUNDDEVICE_IMPORT_ERROR = None


def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


async def resolve_ws_url(url: str, *, access_token: Optional[str] = None) -> str:
    parsed = urlparse(url)
    scheme = (parsed.scheme or "").lower()

    if scheme in {"ws", "wss"}:
        return url
    if scheme not in {"http", "https"}:
        raise ValueError(f"Unsupported URL scheme '{scheme}'")

    headers = {}
    if access_token:
        token = access_token.strip()
        if not token.lower().startswith("bearer "):
            token = f"Bearer {token}"
        headers["Authorization"] = token

    print(f"Fetching WebSocket URL from {url}")
    timeout = aiohttp.ClientTimeout(total=30)
    async with aiohttp.ClientSession(timeout=timeout) as session:
        async with session.get(url, headers=headers or None) as resp:
            body = await resp.text()
            if resp.status >= 400:
                raise RuntimeError(f"Inbound API failed HTTP {resp.status}: {body[:500]}")
            try:
                data = json.loads(body)
            except json.JSONDecodeError as exc:
                raise RuntimeError(f"Inbound API returned non-JSON: {body[:500]}") from exc

    ws_url = data.get("url")
    if not ws_url or not isinstance(ws_url, str):
        raise RuntimeError(f"Inbound API response missing 'url': {data}")
    if not ws_url.startswith(("ws://", "wss://")):
        raise RuntimeError(f"Inbound API returned non-ws URL: {ws_url}")

    print(f"Resolved WebSocket URL: {ws_url}")
    return ws_url


class WebSocketDebugClient:
    def __init__(
        self,
        ws_url: str,
        *,
        protocol: str,
        stream_sid: str,
        call_sid: str,
        account_sid: str,
        from_number: str,
        to_number: str,
        outbound_encoding: str,
        outbound_sample_rate: int,
        playback_sample_rate: int,
        send_tone: bool,
        tone_frequency: float,
        save_wav_path: Optional[str] = None,
        access_token: Optional[str] = None,
    ) -> None:
        self.ws_url = ws_url
        self.protocol = protocol
        self.stream_sid = stream_sid
        self.call_sid = call_sid
        self.account_sid = account_sid
        self.from_number = from_number
        self.to_number = to_number
        self.outbound_encoding = outbound_encoding
        self.outbound_sample_rate = outbound_sample_rate
        self.playback_sample_rate = playback_sample_rate
        self.send_tone = send_tone
        self.tone_frequency = tone_frequency
        self.save_wav_path = save_wav_path
        self.access_token = access_token.strip() if access_token else None
        if self.access_token and not self.access_token.lower().startswith("bearer "):
            self.access_token = f"Bearer {self.access_token}"
        self._seq = 0
        self._running = True
        self._output_stream = None
        self._wav_writer = None

    def _next_seq(self) -> int:
        self._seq += 1
        return self._seq

    def _connected_message(self) -> Dict[str, Any]:
        if self.protocol == "convox":
            return {"event": "connected", "protocol": "Call", "version": "1.0"}
        return {"event": "connected"}

    def _start_message(self) -> Dict[str, Any]:
        custom_params = {
            "sample_rate": self.outbound_sample_rate,
            "call_sid": self.call_sid,
        }
        if self.protocol == "convox":
            return {
                "event": "start",
                "sequenceNumber": str(self._next_seq()),
                "streamSid": self.stream_sid,
                "start": {
                    "streamSid": self.stream_sid,
                    "callSid": self.call_sid,
                    "accountSid": self.account_sid,
                    "from": self.from_number,
                    "to": self.to_number,
                    "customParameters": custom_params,
                    "mediaFormat": {
                        "encoding": self.outbound_encoding,
                        "sampleRate": self.outbound_sample_rate,
                        "channels": 1,
                    },
                },
            }
        return {
            "event": "start",
            "sequence_number": self._next_seq(),
            "stream_sid": self.stream_sid,
            "start": {
                "stream_sid": self.stream_sid,
                "call_sid": self.call_sid,
                "account_sid": self.account_sid,
                "from": self.from_number,
                "to": self.to_number,
                "custom_parameters": custom_params,
                "media_format": {
                    "encoding": self.outbound_encoding,
                    "sample_rate": self.outbound_sample_rate,
                },
            },
        }

    def _print_payload(self, label: str, payload: Dict[str, Any]) -> None:
        print(f"{label}:")
        print(json.dumps(payload, indent=2))

    def _media_message(self, pcm: bytes) -> Dict[str, Any]:
        payload_bytes = pcm
        if self.protocol == "convox" and self.outbound_encoding == "mulaw":
            payload_bytes = audioop.lin2ulaw(pcm, 2)
        elif self.protocol == "convox" and self.outbound_encoding == "alaw":
            payload_bytes = audioop.lin2alaw(pcm, 2)

        if self.protocol == "convox":
            return {
                "event": "media",
                "sequenceNumber": str(self._next_seq()),
                "streamSid": self.stream_sid,
                "media": {
                    "chunk": self._seq,
                    "timestamp": str(self._seq * 20),
                    "payload": _b64(payload_bytes),
                },
            }

        return {
            "event": "media",
            "sequence_number": self._next_seq(),
            "stream_sid": self.stream_sid,
            "media": {
                "chunk": self._seq,
                "timestamp": str(self._seq * 20),
                "payload": _b64(payload_bytes),
            },
        }

    def _make_tone_frame(self) -> bytes:
        frame_ms = 20
        frame_samples = int(self.outbound_sample_rate * frame_ms / 1000)
        t = np.arange(frame_samples, dtype=np.float32) / self.outbound_sample_rate
        tone = np.sin(2 * math.pi * self.tone_frequency * t)
        pcm = (tone * 12000).astype(np.int16)
        return pcm.tobytes()

    def _ensure_output_stream(self) -> None:
        if self._output_stream is not None:
            return
        if sd is None:
            print("Audio playback unavailable: sounddevice is not installed or could not be imported.", file=sys.stderr)
            if SOUNDDEVICE_IMPORT_ERROR:
                print(f"Details: {SOUNDDEVICE_IMPORT_ERROR}", file=sys.stderr)
            return
        try:
            self._output_stream = sd.RawOutputStream(
                samplerate=self.playback_sample_rate,
                channels=1,
                dtype="int16",
                blocksize=160,
            )
            self._output_stream.start()
            print(f"Audio playback enabled at {self.playback_sample_rate} Hz")
        except Exception as exc:
            print(f"Audio playback unavailable: could not open output stream. Details: {exc}", file=sys.stderr)
            self._output_stream = None

    def _ensure_wav_writer(self) -> None:
        if self._wav_writer is not None or not self.save_wav_path:
            return
        dir_path = os.path.dirname(self.save_wav_path)
        if dir_path:
            os.makedirs(dir_path, exist_ok=True)
        self._wav_writer = wave.open(self.save_wav_path, "wb")
        self._wav_writer.setnchannels(1)
        self._wav_writer.setsampwidth(2)
        self._wav_writer.setframerate(self.playback_sample_rate)
        print(f"Saving incoming audio to {self.save_wav_path}")

    def _close_wav_writer(self) -> None:
        if self._wav_writer is not None:
            self._wav_writer.close()
            self._wav_writer = None

    def _play_media_payload(self, payload: str, sample_rate: Optional[int]) -> None:
        if not payload:
            return
        self._ensure_output_stream()
        try:
            pcm = base64.b64decode(payload)
        except Exception as exc:
            print(f"Unable to decode media payload: {exc}", file=sys.stderr)
            return
        if not pcm:
            return
        if sample_rate and sample_rate != self.playback_sample_rate:
            print(f"Incoming media sample rate {sample_rate} Hz does not match playback sample rate {self.playback_sample_rate} Hz")
        if self._output_stream is not None:
            try:
                self._output_stream.write(pcm)
            except Exception as exc:
                print(f"Audio playback failed: {exc}", file=sys.stderr)
                self._output_stream = None
        if self._output_stream is None and self.save_wav_path:
            self._ensure_wav_writer()
            if self._wav_writer is not None:
                self._wav_writer.writeframes(pcm)

    def _summarize_inbound_event(self, data: Dict[str, Any]) -> None:
        event = data.get("event", "(none)")
        print(f"\n← event: {event}")

        if event == "media":
            media = data.get("media") or {}
            payload = media.get("payload") or ""
            if payload:
                try:
                    decoded = base64.b64decode(payload)
                    print(f"  media payload bytes: {len(decoded)}")
                    print(f"  media payload preview: {decoded[:40]!r}")
                except Exception as exc:
                    print(f"  media payload decode failed: {exc}")
            print(f"  media keys: {sorted(media.keys())}")
            sample_rate = None
            for key in ["sample_rate", "sampleRate"]:
                if key in data:
                    try:
                        sample_rate = int(data[key])
                    except Exception:
                        sample_rate = None
                    break
            if payload:
                self._play_media_payload(payload, sample_rate)
            for key in ["encoding", "sampleRate", "sample_rate", "contentType", "content_type"]:
                if key in media:
                    print(f"  media[{key}] = {media[key]}")
        for key in ["sample_rate", "sampleRate", "encoding", "bot_audio_encoding", "bot_sample_rate", "media_format", "mediaFormat"]:
            if key in data:
                print(f"  {key} = {data[key]}")
        if "media_format" in data:
            print(f"  media_format = {data['media_format']}")
        if "mediaFormat" in data:
            print(f"  mediaFormat = {data['mediaFormat']}")

        print(json.dumps(data, indent=2))

    async def run(self) -> None:
        headers = {"Authorization": self.access_token} if self.access_token else None
        print(f"Connecting to {self.ws_url}")
        async with aiohttp.ClientSession() as session:
            async with session.ws_connect(self.ws_url, headers=headers, heartbeat=20) as ws:
                print("Connected. Sending start event...\n")
                await ws.send_json(self._connected_message())
                print("→ connected")
                start_payload = self._start_message()
                self._print_payload("→ start", start_payload)
                await ws.send_json(start_payload)

                print("\nWaiting for bot responses. Press Ctrl+C to stop.\n")
                if self.send_tone:
                    print(f"Sending a {self.tone_frequency} Hz tone to the bot every 20ms")
                try:
                    async for msg in ws:
                        if msg.type == aiohttp.WSMsgType.TEXT:
                            try:
                                data = json.loads(msg.data)
                            except json.JSONDecodeError:
                                print(f"← non-json text: {msg.data[:400]}")
                                continue
                            self._summarize_inbound_event(data)
                        elif msg.type == aiohttp.WSMsgType.BINARY:
                            print(f"← binary message bytes={len(msg.data)}")
                            print(f"  preview={msg.data[:40]!r}")
                        elif msg.type == aiohttp.WSMsgType.CLOSE:
                            print(f"✗ server closed websocket (code={msg.data})")
                            break
                        
                        if self.send_tone:
                            await ws.send_json(self._media_message(self._make_tone_frame()))
                            await asyncio.sleep(0.02)
                        elif msg.type == aiohttp.WSMsgType.ERROR:
                            print(f"✗ websocket error: {ws.exception()}")
                            break
                        elif msg.type == aiohttp.WSMsgType.CLOSED:
                            print("✗ websocket closed")
                            break
                except KeyboardInterrupt:
                    print("\nStopping...")
                finally:
                    self._close_wav_writer()


async def _async_main(args: argparse.Namespace) -> None:
    ws_url = await resolve_ws_url(args.url.strip(), access_token=args.access_token)
    client = WebSocketDebugClient(
        ws_url,
        protocol=args.protocol,
        stream_sid=args.stream_sid or f"ST_{uuid.uuid4().hex[:12]}",
        call_sid=args.call_sid or f"local-{uuid.uuid4().hex[:8]}",
        account_sid=args.account_sid or f"local-{uuid.uuid4().hex[:8]}",
        from_number=args.from_number,
        to_number=args.to_number,
        outbound_encoding=args.our_encoding,
        outbound_sample_rate=args.our_sample_rate,
        playback_sample_rate=args.playback_sample_rate,
        send_tone=args.send_tone,
        tone_frequency=args.tone_frequency,
        save_wav_path=args.save_wav,
        access_token=args.access_token,
    )
    await client.run()


def main() -> None:
    parser = argparse.ArgumentParser(description="Inspect a voice bot WebSocket contract")
    parser.add_argument("--url", required=True, help="HTTP(S) inbound API URL or ready WSS URL")
    parser.add_argument("--protocol", default="exotel", choices=["exotel", "convox"])
    parser.add_argument("--stream-sid", default=None)
    parser.add_argument("--call-sid", default=None)
    parser.add_argument("--account-sid", default=None)
    parser.add_argument("--from-number", default="+914035616858")
    parser.add_argument("--to-number", default="7013334716")
    parser.add_argument("--our-encoding", default="linear16", help="Encoding we send in the start payload")
    parser.add_argument("--our-sample-rate", type=int, default=8000, help="Sample rate we send in the start payload")
    parser.add_argument("--playback-sample-rate", type=int, default=8000, help="Sample rate to use when playing incoming media payloads")
    parser.add_argument("--send-tone", action="store_true", help="Send a generated sine-wave audio frame to the bot after the start event")
    parser.add_argument("--tone-frequency", type=float, default=440.0, help="Frequency of the generated sine-wave tone in Hz")
    parser.add_argument("--save-wav", default=None, help="Optional path to save incoming media payloads as a WAV file")
    parser.add_argument("--access-token", default=None, help="Optional Bearer token for Authorization header")
    args = parser.parse_args()

    try:
        asyncio.run(_async_main(args))
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
