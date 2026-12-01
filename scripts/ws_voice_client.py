#!/usr/bin/env python3
"""
Speak with a voice bot over its WebSocket URL (no phone call required).

Requirements (run on a machine with microphone + speakers):
  pip install aiohttp sounddevice numpy scipy

Example (preferred — script fetches a fresh WSS URL first):
  python scripts/ws_voice_client.py \\
    --url "https://vb-platform.infra.kapturecrm.com/telephony/inbound/KEY2000097/13098f36a8a7df28"

Or pass an already-issued WSS URL:
  python scripts/ws_voice_client.py \\
    --url "wss://vb-platform.infra.kapturecrm.com/orchestrator_inbound/ws/SESSION/TOKEN"

Press Ctrl+C to hang up.
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import json
import queue
import sys
import threading
import time
import uuid
from typing import Any, Dict, Optional
from urllib.parse import urlparse

import aiohttp
import numpy as np
from scipy.signal import resample_poly

try:
    import sounddevice as sd
except OSError as exc:
    print(
        "sounddevice/PortAudio is not available on this machine.\n"
        "Install PortAudio, then: pip install sounddevice\n"
        f"Details: {exc}",
        file=sys.stderr,
    )
    sys.exit(1)


SAMPLE_RATE = 16000
CHANNELS = 1
FRAME_MS = 20
FRAME_SAMPLES = int(SAMPLE_RATE * FRAME_MS / 1000)  # 320
FRAME_BYTES = FRAME_SAMPLES * 2  # PCM16 mono


def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


def _parse_json(text: str) -> Dict[str, Any]:
    return json.loads(text)


async def resolve_ws_url(
    url: str,
    *,
    access_token: Optional[str] = None,
) -> str:
    """
    If url is https/http telephony inbound API, GET it and return response["url"].
    If url is already ws/wss, return it unchanged.
    """
    parsed = urlparse(url)
    scheme = (parsed.scheme or "").lower()

    if scheme in {"ws", "wss"}:
        return url

    if scheme not in {"http", "https"}:
        raise ValueError(
            f"Unsupported URL scheme '{scheme}'. Use https:// telephony inbound "
            "or wss:// orchestrator URL."
        )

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
                raise RuntimeError(
                    f"Inbound API failed HTTP {resp.status}: {body[:500]}"
                )
            try:
                data = json.loads(body)
            except json.JSONDecodeError as exc:
                raise RuntimeError(
                    f"Inbound API returned non-JSON: {body[:500]}"
                ) from exc

    ws_url = data.get("url")
    if not ws_url or not isinstance(ws_url, str):
        raise RuntimeError(f"Inbound API response missing 'url': {data}")

    if not ws_url.startswith(("ws://", "wss://")):
        raise RuntimeError(f"Inbound API 'url' is not a WebSocket URL: {ws_url}")

    print(f"Resolved WebSocket URL: {ws_url}")
    return ws_url


class VoiceBotClient:
    def __init__(
        self,
        ws_url: str,
        *,
        stream_sid: str,
        call_sid: str,
        account_sid: str,
        from_number: str,
        to_number: str,
        call_type: str,
        platform_agent_id: Optional[str] = None,
        public_api_key: Optional[str] = None,
        client_id: Optional[str] = None,
        protocol: str = "exotel",
        access_token: Optional[str] = None,
    ) -> None:
        self.ws_url = ws_url
        self.stream_sid = stream_sid
        self.call_sid = call_sid
        self.account_sid = account_sid
        self.from_number = from_number
        self.to_number = to_number
        self.platform_agent_id = platform_agent_id or None
        self.public_api_key = public_api_key or None
        self.client_id = client_id or None
        self.call_type = call_type
        self.protocol = protocol
        self.access_token = access_token.strip() if access_token else None
        if self.access_token and not self.access_token.lower().startswith("bearer "):
            self.access_token = f"Bearer {self.access_token}"

        self._seq = 0
        self._chunk = 0
        self._media_ts = 0
        self._running = True
        self._greeting_received = False
        self._send_mic = False
        self._audio_output_available = True

        self._play_q: queue.Queue[bytes] = queue.Queue(maxsize=400)
        self._mic_q: queue.Queue[bytes] = queue.Queue(maxsize=200)

    def _next_seq(self) -> int:
        self._seq += 1
        return self._seq

    def _connected_message(self) -> Dict[str, Any]:
        if self.protocol == "convox":
            return {
                "event": "connected",
                "protocol": "Call",
                "version": "1.0",
            }
        return {"event": "connected"}

    def _custom_params(self) -> Dict[str, Any]:
        params: Dict[str, Any] = {
            "sample_rate": SAMPLE_RATE,
            "call_sid": self.call_sid,
        }
        if self.platform_agent_id:
            params["platform_agent_id"] = self.platform_agent_id
        if self.public_api_key:
            params["public_api_key"] = self.public_api_key
        if self.client_id:
            params["client_id"] = self.client_id
        return params

    def _start_message(self) -> Dict[str, Any]:
        custom_params = self._custom_params()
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
                        "encoding": "linear16",
                        "sampleRate": SAMPLE_RATE,
                        "channels": CHANNELS,
                    },
                },
                "call_type": self.call_type,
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
                    "encoding": "audio/x-l16",
                    "sample_rate": SAMPLE_RATE,
                },
            },
            "call_type": self.call_type,
        }

    def _media_message(self, pcm: bytes) -> Dict[str, Any]:
        self._chunk += 1
        self._media_ts += FRAME_MS
        return {
            "event": "media",
            "sequence_number": self._next_seq(),
            "stream_sid": self.stream_sid,
            "media": {
                "chunk": self._chunk,
                "timestamp": str(self._media_ts),
                "payload": _b64(pcm),
            },
        }

    def _stop_message(self, reason: str = "user_hangup") -> Dict[str, Any]:
        return {
            "event": "stop",
            "sequence_number": self._next_seq(),
            "stream_sid": self.stream_sid,
            "stop": {
                "call_sid": self.call_sid,
                "reason": reason,
            },
            "client_id": self.account_sid,
        }

    @staticmethod
    def resample_pcm16(pcm16: bytes, src_rate: int, dst_rate: int) -> bytes:
        if src_rate == dst_rate:
            return pcm16

        audio = np.frombuffer(pcm16, dtype=np.int16)
        audio = resample_poly(audio, dst_rate, src_rate)
        audio = np.clip(audio, -32768, 32767).astype(np.int16)
        return audio.tobytes()

    def _enqueue_playback(self, pcm16: bytes, sample_rate: int) -> None:
        if sample_rate != SAMPLE_RATE and pcm16:
            pcm16 = self.resample_pcm16(pcm16, sample_rate, SAMPLE_RATE)
        if not pcm16:
            return
        try:
            self._play_q.put_nowait(pcm16)
        except queue.Full:
            pass

    def _playback_worker(self) -> None:
        try:
            stream = sd.RawOutputStream(
                samplerate=SAMPLE_RATE,
                channels=CHANNELS,
                dtype="int16",
                blocksize=FRAME_SAMPLES,
            )
            stream.start()
        except Exception as exc:
            self._audio_output_available = False
            print(
                "Audio output unavailable: cannot open playback stream.",
                file=sys.stderr,
            )
            print(f"Details: {exc}", file=sys.stderr)
            stream = None

        while self._running or not self._play_q.empty():
            try:
                pcm = self._play_q.get(timeout=0.2)
            except queue.Empty:
                continue

            if stream is None:
                continue

            try:
                stream.write(pcm)
            except Exception as exc:
                print(
                    "Audio playback failed, disabling output stream.",
                    file=sys.stderr,
                )
                print(f"Details: {exc}", file=sys.stderr)
                self._audio_output_available = False
                stream = None

        if stream is not None:
            try:
                stream.stop()
                stream.close()
            except Exception:
                pass

    def _mic_callback(self, indata, frames, time_info, status) -> None:
        if status:
            print(f"[mic] {status}", file=sys.stderr)
        if not self._send_mic:
            return
        pcm = bytes(indata)
        try:
            self._mic_q.put_nowait(pcm)
        except queue.Full:
            pass

    async def _send_loop(self, ws: aiohttp.ClientWebSocketResponse) -> None:
        start_payload = self._start_message()
        await ws.send_json(self._connected_message())
        print(f"→ connected (protocol={self.protocol})")

        await ws.send_json(start_payload)
        print(f"→ start call_type={self.call_type} stream_sid={self.stream_sid}")
        print("  waiting for bot greeting...")

        while self._running:
            try:
                pcm = await asyncio.get_running_loop().run_in_executor(
                    None, lambda: self._mic_q.get(timeout=0.2)
                )
            except queue.Empty:
                continue
            except Exception:
                continue

            if ws.closed:
                break
            await ws.send_json(self._media_message(pcm))

    async def _recv_loop(self, ws: aiohttp.ClientWebSocketResponse) -> None:
        async for msg in ws:
            if msg.type == aiohttp.WSMsgType.TEXT:
                await self._handle_text(msg.data)
            elif msg.type == aiohttp.WSMsgType.BINARY:
                self._enqueue_playback(msg.data, SAMPLE_RATE)
            elif msg.type == aiohttp.WSMsgType.CLOSE:
                code = msg.data or ws.close_code
                print(f"✗ WebSocket closed by server (code={code})")
                self._running = False
                break
            elif msg.type == aiohttp.WSMsgType.ERROR:
                print(f"✗ WebSocket error: {ws.exception()}")
                self._running = False
                break
            elif msg.type == aiohttp.WSMsgType.CLOSED:
                print(f"✗ WebSocket closed (code={ws.close_code})")
                self._running = False
                break

    async def _handle_text(self, raw: str) -> None:
        try:
            data = _parse_json(raw)
        except json.JSONDecodeError:
            print(f"← non-json: {raw[:200]}")
            return

        event = data.get("event", "(none)")
        print(f"← event: {event}")

        if event == "media":
            media = data.get("media") or {}
            payload = media.get("payload") or ""
            if payload:
                pcm = base64.b64decode(payload)
                sr = int(data.get("sample_rate") or SAMPLE_RATE)
                self._enqueue_playback(pcm, sr)
                if not self._greeting_received:
                    self._greeting_received = True
                    self._send_mic = True
                    print("← bot greeting received — speak into your microphone")
            return

        if event in {"message", "response", "transcript", "text", "stt_result"}:
            text = (
                data.get("text")
                or data.get("message")
                or data.get("transcript")
                or data.get("result")
                or ""
            )
            if text:
                print(f"← bot text: {text}")
            return

        if event == "stop":
            reason = (data.get("stop") or {}).get("reason", "stop")
            print(f"← bot stop: {reason}")
            self._running = False
            return

        preview = {k: v for k, v in data.items() if k != "media"}
        print(f"← {event or 'event'}: {preview}")

    def _print_close_help(self) -> None:
        print(
            "\nThe bot closed the session right after start. Common causes:\n"
            "  1. WebSocket URL already used (pass the HTTPS inbound URL so a fresh WSS is fetched)\n"
            "  2. Do not open the WSS URL in Postman/browser before this script\n"
            "  3. orchestrator_inbound expects call_type=INCOMING (default for inbound URLs)\n"
            "  4. Try: --protocol convox\n"
        )

    async def run(self) -> None:
        playback_thread = threading.Thread(target=self._playback_worker, daemon=True)
        playback_thread.start()

        mic_stream = None
        try:
            mic_stream = sd.RawInputStream(
                samplerate=SAMPLE_RATE,
                channels=CHANNELS,
                dtype="int16",
                blocksize=FRAME_SAMPLES,
                callback=self._mic_callback,
            )
        except Exception as exc:
            print(
                "Audio input unavailable: cannot open microphone stream.",
                file=sys.stderr,
            )
            print(f"Details: {exc}", file=sys.stderr)

        print(f"Connecting to {self.ws_url}")
        closed_immediately = False
        headers = {"Authorization": self.access_token} if self.access_token else None
        async with aiohttp.ClientSession() as session:
            async with session.ws_connect(
                self.ws_url,
                headers=headers,
                heartbeat=20,
                timeout=aiohttp.ClientTimeout(total=30),
            ) as ws:
                print("Connected. Ctrl+C to hang up.\n")
                if mic_stream is not None:
                    mic_stream.start()

                recv_task = asyncio.create_task(self._recv_loop(ws))
                send_task = asyncio.create_task(self._send_loop(ws))

                async def _enable_mic_after_timeout() -> None:
                    await asyncio.sleep(8)
                    if not self._greeting_received and self._running:
                        self._send_mic = True
                        print("No bot greeting in 8s — sending mic audio anyway")

                timeout_task = asyncio.create_task(_enable_mic_after_timeout())
                started_at = time.time()

                try:
                    while self._running and not ws.closed:
                        await asyncio.sleep(0.2)
                except KeyboardInterrupt:
                    print("\nHanging up...")
                    self._running = False
                    try:
                        await ws.send_json(self._stop_message())
                    except Exception:
                        pass

                if time.time() - started_at < 3 and not self._greeting_received:
                    closed_immediately = True

                self._running = False
                timeout_task.cancel()
                send_task.cancel()
                recv_task.cancel()
                await asyncio.gather(send_task, recv_task, return_exceptions=True)

        if mic_stream is not None:
            try:
                mic_stream.stop()
                mic_stream.close()
            except Exception:
                pass
        playback_thread.join(timeout=2)
        if closed_immediately:
            self._print_close_help()
        print("Done.")


async def _async_main(args: argparse.Namespace) -> None:
    if args.list_devices:
        print(sd.query_devices())
        return

    ws_url = await resolve_ws_url(args.url.strip(), access_token=args.access_token)

    call_type = args.call_type
    if call_type is None:
        hint = f"{args.url} {ws_url}"
        call_type = (
            "INCOMING"
            if "orchestrator_inbound" in hint or "telephony/inbound" in hint
            else "OUTGOING"
        )

    stream_sid = f"ST_{uuid.uuid4().hex[:12]}"
    call_sid = f"local-{uuid.uuid4().hex[:8]}"
    account_sid = args.account_sid or f"local-{uuid.uuid4().hex[:8]}"

    client = VoiceBotClient(
        ws_url,
        stream_sid=stream_sid,
        call_sid=call_sid,
        account_sid=account_sid,
        from_number=args.from_number,
        to_number=args.to_number,
        platform_agent_id=args.agent_id,
        public_api_key=args.api_key,
        client_id=args.client_id,
        call_type=call_type,
        protocol=args.protocol,
        access_token=args.access_token,
    )
    await client.run()


def main() -> None:
    parser = argparse.ArgumentParser(description="Talk to a voice bot over WebSocket")
    parser.add_argument(
        "--url",
        required=True,
        help=(
            "HTTPS telephony inbound API (returns {\"url\": \"wss://...\"}) "
            "or a ready WSS orchestrator URL"
        ),
    )
    parser.add_argument("--from-number", default="+914035616858")
    parser.add_argument("--to-number", default="7013334716")
    parser.add_argument(
        "--account-sid",
        default=None,
        help="Optional; random local id if omitted",
    )
    parser.add_argument(
        "--client-id",
        default=None,
        help="Optional; omitted from start payload if not set",
    )
    parser.add_argument(
        "--agent-id",
        default=None,
        help="Optional; omitted from start payload if not set",
    )
    parser.add_argument(
        "--api-key",
        default=None,
        help="Optional; omitted from start payload if not set",
    )
    parser.add_argument(
        "--access-token",
        default=None,
        help="Optional Bearer token for Authorization header",
    )
    parser.add_argument(
        "--call-type",
        default=None,
        choices=["OUTGOING", "INCOMING"],
        help="Defaults to INCOMING for orchestrator_inbound / telephony/inbound URLs",
    )
    parser.add_argument(
        "--protocol",
        default="exotel",
        choices=["exotel", "convox"],
        help="Message schema sent to bot (try convox for Kapture)",
    )
    parser.add_argument(
        "--list-devices",
        action="store_true",
        help="List audio devices and exit",
    )
    args = parser.parse_args()

    try:
        asyncio.run(_async_main(args))
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
