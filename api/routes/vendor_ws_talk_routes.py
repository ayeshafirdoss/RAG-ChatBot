"""
Vendor WebSocket talk — browser audio without telephony / LiveKit / call_service.

POST  /api/v1/vendors/{vendor_id}/ws-talk/session  → create session from vendor config
POST  /api/v1/ws-talk/session                     → create session from raw WebsocketUrl
WS    /api/v1/ws-talk/{session_id}                → mic/speaker bridge + recording/details

Recording + call_details are handled by services.ws_talk_gateway_service.
Mic capture stays in the browser; this route resamples PCM to the bot wire rate.
"""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import time
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException, WebSocket, WebSocketDisconnect
from pydantic import BaseModel, Field

from api.dependencies.tenant_dependencies import get_tenant_context, tenant_id_from_context
from api.models.user_context import UserContext
from repositories.vendor_repository import VendorRepository
from services.vendor_websocket_service import VendorWebSocketService
from services.vendor_ws_talk_service import (
    VendorProtocolBridge,
    get_vendor_ws_talk_service,
    infer_protocol_from_hints,
    session_public_dict,
    wire_to_pcm16,
    _from_b64,
)
from services.ws_talk_gateway_service import (
    append_transcript,
    create_runtime,
    db_log_started,
    ensure_pcm_at_rate,
    finalize_runtime,
    record_bot_pcm,
    record_caller_pcm,
)

logger = logging.getLogger(__name__)

router = APIRouter(tags=["Vendor WS Talk"])
vendor_repo = VendorRepository()
vendor_ws_service = VendorWebSocketService()
talk_service = get_vendor_ws_talk_service()

# Auto hangup if neither mic nor bot audio for this long (unused / tab idle).
DEFAULT_IDLE_TIMEOUT_SEC = 45
# Hard cap even if audio keeps flowing.
DEFAULT_MAX_DURATION_SEC = 300


class VendorWsTalkSessionRequest(BaseModel):
    From: Optional[str] = Field("1000", description="Synthetic caller id for start event")
    To: Optional[str] = Field("2000", description="Synthetic called id for start event")
    protocol: Optional[str] = Field(None, description="exotel | convox (optional override)")
    encoding: Optional[str] = Field(None, description="linear16 | mulaw")
    sample_rate: Optional[int] = Field(None, description="8000 | 16000")


class RawWsTalkSessionRequest(BaseModel):
    websocket_url: str = Field(..., min_length=8, description="ws:// or wss:// bot URL")
    From: Optional[str] = "1000"
    To: Optional[str] = "2000"
    protocol: Optional[str] = Field(None, description="exotel | convox")
    encoding: Optional[str] = Field(None, description="linear16 | mulaw")
    sample_rate: Optional[int] = Field(None, description="8000 | 16000 | ...")
    authorization: Optional[str] = Field(None, description="Optional Authorization header for bot WS")


@router.post("/api/v1/vendors/{vendor_id}/ws-talk/session")
async def create_vendor_ws_talk_session(
    vendor_id: int,
    body: VendorWsTalkSessionRequest,
    user_context: UserContext = Depends(get_tenant_context),
):
    """Resolve vendor WebsocketUrl (direct/dynamic) and open a browser talk session."""
    tenant_id = tenant_id_from_context(user_context)
    vendor = await vendor_repo.get_vendor(vendor_id, tenant_id=tenant_id)
    if not vendor:
        raise HTTPException(status_code=404, detail="Vendor configuration not found")

    from_number = (body.From or "1000").strip() or "1000"
    to_number = (body.To or "2000").strip() or "2000"
    try:
        resolved = await vendor_ws_service.resolve_vendor_connection(
            vendor,
            call_context={
                "from": from_number,
                "to": to_number,
                "tenant_id": tenant_id or "",
                "vendor_id": str(vendor_id),
                "call_sid": "ws-talk-preview",
            },
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    protocol = infer_protocol_from_hints(
        body.protocol or resolved.protocol_mode,
        resolved.websocket_url,
    )
    encoding = body.encoding or resolved.media_encoding or resolved.bot_media_encoding
    sample_rate = body.sample_rate

    try:
        session = talk_service.create_session(
            websocket_url=resolved.websocket_url,
            websocket_headers=resolved.websocket_headers or {},
            protocol=protocol,
            wire_encoding=encoding,
            wire_sample_rate=sample_rate,
            from_number=from_number,
            to_number=to_number,
            custom_parameters=resolved.custom_field or {},
            vendor_id=vendor_id,
            tenant_id=tenant_id or "",
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    return {
        "status": "ok",
        "message": (
            "Talk session ready. Browser uses ws_path (our proxy); "
            "server connects to resolved_websocket_url (your bot). "
            "Audio is resampled to wire_sample_rate; recording + call details are saved on hangup."
        ),
        **session_public_dict(session),
        "resolved_websocket_url": session.websocket_url,
        "vendor_resolve_preview": resolved.websocket_url,
        "recording_enabled": True,
    }


@router.post("/api/v1/ws-talk/session")
async def create_raw_ws_talk_session(
    body: RawWsTalkSessionRequest,
    user_context: UserContext = Depends(get_tenant_context),
):
    """Create a talk session from a pasted WebsocketUrl (no vendor row required)."""
    tenant_id = tenant_id_from_context(user_context)
    headers: Dict[str, str] = {}
    if body.authorization:
        token = body.authorization.strip()
        if token and not token.lower().startswith("bearer "):
            token = f"Bearer {token}"
        headers["Authorization"] = token

    raw_url = body.websocket_url.strip()
    if raw_url.lower().startswith(("http://", "https://")):
        try:
            from services.ws_health_service import _resolve_http_to_ws

            raw_url, _detail = await _resolve_http_to_ws(raw_url, headers.get("Authorization"))
        except Exception as exc:
            raise HTTPException(
                status_code=400,
                detail=f"Failed to resolve HTTP inbound URL to WebSocket: {exc}",
            ) from exc

    protocol = infer_protocol_from_hints(body.protocol, raw_url)
    try:
        session = talk_service.create_session(
            websocket_url=raw_url,
            websocket_headers=headers,
            protocol=protocol,
            wire_encoding=body.encoding,
            wire_sample_rate=body.sample_rate,
            from_number=(body.From or "1000").strip() or "1000",
            to_number=(body.To or "2000").strip() or "2000",
            tenant_id=tenant_id or "",
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    return {
        "status": "ok",
        "message": (
            "Talk session ready. Browser uses ws_path (our proxy); "
            "server connects to resolved_websocket_url (your bot). "
            "Audio is resampled to wire_sample_rate; recording + call details are saved on hangup."
        ),
        **session_public_dict(session),
        "resolved_websocket_url": session.websocket_url,
        "recording_enabled": True,
    }


async def _send_browser(ws: WebSocket, payload: Dict[str, Any]) -> None:
    await ws.send_text(json.dumps(payload))


@router.websocket("/api/v1/ws-talk/{session_id}")
async def vendor_ws_talk_socket(websocket: WebSocket, session_id: str):
    """
    Browser protocol (JSON text frames):
      ← {type:ready, call_sid, sample_rate, wire_sample_rate, ...}
      → {type:audio, sample_rate, payload:<base64 pcm16 mono>}
      ← {type:audio, payload:<base64 pcm16 mono @ browser_sample_rate>}
      → {type:hangup}
      ← {type:status|error|closed|transcript, ...}
      ← {type:closed, recording_path, transcript_path, duration_sec, ...}
    """
    await websocket.accept()
    try:
        session = talk_service.take_session(session_id)
    except KeyError:
        await _send_browser(websocket, {"type": "error", "message": "Invalid or expired session"})
        await websocket.close(code=4401)
        return

    bridge = VendorProtocolBridge(session)
    runtime = create_runtime(session)
    embed_key_id = None
    embed_lease_id = None
    max_duration_sec = DEFAULT_MAX_DURATION_SEC
    idle_timeout_sec = DEFAULT_IDLE_TIMEOUT_SEC
    try:
        custom = session.custom_parameters or {}
        if custom.get("embed_key_id") is not None:
            embed_key_id = int(custom["embed_key_id"])
        embed_lease_id = custom.get("embed_lease_id")
        if custom.get("max_duration_sec") is not None:
            max_duration_sec = max(30, int(custom["max_duration_sec"]))
        if custom.get("idle_timeout_sec") is not None:
            idle_timeout_sec = max(10, int(custom["idle_timeout_sec"]))
    except Exception:
        pass

    last_activity = time.monotonic()

    def _touch() -> None:
        nonlocal last_activity
        last_activity = time.monotonic()

    await _send_browser(
        websocket,
        {
            "type": "ready",
            "call_sid": session.call_sid,
            "sample_rate": session.browser_sample_rate,
            "wire_encoding": session.wire_encoding,
            "wire_sample_rate": session.wire_sample_rate,
            "protocol": session.protocol,
            "vendor_id": session.vendor_id,
            "recording_enabled": True,
            "max_duration_sec": max_duration_sec,
            "idle_timeout_sec": idle_timeout_sec,
            "hangup_note": (
                "Optional: send {type:hangup}. Auto ends on browser close, "
                f"idle {idle_timeout_sec}s (no audio), or max {max_duration_sec}s."
            ),
            "audio_note": (
                f"Send PCM16 @{session.browser_sample_rate}Hz; "
                f"server resamples to {session.wire_encoding}@{session.wire_sample_rate} for the bot"
            ),
        },
    )

    try:
        import websockets
    except ImportError:
        await _send_browser(websocket, {"type": "error", "message": "websockets package missing on server"})
        await websocket.close(code=1011)
        return

    bot_send_q: asyncio.Queue = asyncio.Queue(maxsize=200)
    stop_event = asyncio.Event()
    mic_enabled = asyncio.Event()
    end_reason = "completed"
    finalized: Dict[str, Any] = {}

    async def _request_stop(reason: str, status_message: Optional[str] = None) -> None:
        nonlocal end_reason
        if stop_event.is_set():
            return
        end_reason = reason
        if status_message:
            try:
                await _send_browser(
                    websocket, {"type": "status", "message": status_message}
                )
            except Exception:
                pass
        try:
            bot_send_q.put_nowait({"__stop__": True})
        except Exception:
            pass
        stop_event.set()

    async def _duration_watchdog() -> None:
        """Hard cap on total call length."""
        try:
            try:
                await asyncio.wait_for(
                    stop_event.wait(), timeout=float(max_duration_sec)
                )
                return
            except asyncio.TimeoutError:
                pass
            await _request_stop(
                "max_duration", f"max_duration_{max_duration_sec}s"
            )
        except asyncio.CancelledError:
            return

    async def _idle_watchdog() -> None:
        """Auto hangup when no mic/bot audio for idle_timeout_sec."""
        try:
            while not stop_event.is_set():
                await asyncio.sleep(1.0)
                idle_for = time.monotonic() - last_activity
                if idle_for >= float(idle_timeout_sec):
                    await _request_stop(
                        "idle_timeout",
                        f"idle_timeout_{idle_timeout_sec}s",
                    )
                    return
        except asyncio.CancelledError:
            return

    async def browser_to_bot() -> None:
        nonlocal end_reason
        try:
            while not stop_event.is_set():
                raw = await websocket.receive_text()
                try:
                    msg = json.loads(raw)
                except Exception:
                    continue
                mtype = str(msg.get("type") or "").lower()
                if mtype in {"hangup", "stop", "close"}:
                    await _request_stop("user_hangup", "user_hangup")
                    break
                if mtype == "ping":
                    _touch()
                    try:
                        await _send_browser(websocket, {"type": "pong"})
                    except Exception:
                        pass
                    continue
                if mtype != "audio":
                    continue
                if not mic_enabled.is_set():
                    continue
                payload = msg.get("payload")
                if not payload or not isinstance(payload, str):
                    continue
                try:
                    pcm = base64.b64decode(payload)
                except Exception:
                    continue
                try:
                    src_rate = int(msg.get("sample_rate") or session.browser_sample_rate)
                except Exception:
                    src_rate = session.browser_sample_rate
                # Always convert mic PCM16 → bot wire sample rate (8k or 16k).
                # Encoding (mulaw) is applied inside media_message after this.
                pcm_wire = ensure_pcm_at_rate(
                    pcm,
                    src_rate,
                    session.wire_sample_rate,
                    encoding_hint=session.wire_encoding,
                )
                _touch()
                record_caller_pcm(runtime, pcm_wire)
                try:
                    bot_send_q.put_nowait(bridge.media_message(pcm_wire))
                except asyncio.QueueFull:
                    continue
        except WebSocketDisconnect:
            end_reason = "browser_disconnect"
            stop_event.set()
        except Exception as exc:
            logger.info("ws-talk browser loop end: %s", exc)
            end_reason = "browser_error"
            stop_event.set()

    async def bot_to_browser() -> None:
        nonlocal end_reason
        headers = session.websocket_headers or None
        try:
            async with websockets.connect(
                session.websocket_url,
                additional_headers=headers,
                max_size=None,
                compression=None,
                open_timeout=20,
            ) as bot:
                await _send_browser(websocket, {"type": "status", "message": "connected_to_bot"})
                await bot.send(json.dumps(bridge.connected_message()))
                start_msg = bridge.start_message()
                await bot.send(json.dumps(start_msg))
                db_log_started(runtime)
                await _send_browser(
                    websocket,
                    {
                        "type": "status",
                        "message": (
                            f"start_sent proto={session.protocol} "
                            f"wire={session.wire_encoding}@{session.wire_sample_rate}"
                        ),
                    },
                )
                await _send_browser(
                    websocket,
                    {"type": "status", "message": "waiting_for_bot_greeting"},
                )

                async def _enable_mic_fallback() -> None:
                    await asyncio.sleep(2.5)
                    if not mic_enabled.is_set() and not stop_event.is_set():
                        mic_enabled.set()
                        try:
                            await _send_browser(
                                websocket,
                                {"type": "status", "message": "mic_enabled_fallback"},
                            )
                        except Exception:
                            pass

                mic_fallback_task = asyncio.create_task(_enable_mic_fallback())

                async def pump_out() -> None:
                    while not stop_event.is_set():
                        try:
                            item = await asyncio.wait_for(bot_send_q.get(), timeout=0.5)
                        except asyncio.TimeoutError:
                            continue
                        if isinstance(item, dict) and item.get("__stop__"):
                            try:
                                await bot.send(json.dumps(bridge.stop_message("user_hangup")))
                            except Exception:
                                pass
                            stop_event.set()
                            break
                        try:
                            await bot.send(json.dumps(item))
                        except Exception:
                            stop_event.set()
                            break

                out_task = asyncio.create_task(pump_out())
                try:
                    async for raw in bot:
                        if stop_event.is_set():
                            break
                        if isinstance(raw, bytes):
                            continue
                        try:
                            msg = json.loads(raw)
                        except Exception:
                            continue
                        event = str(msg.get("event") or msg.get("type") or "").lower()
                        if event in {"media", "playaudio"}:
                            media = msg.get("media") if isinstance(msg.get("media"), dict) else {}
                            payload = media.get("payload") or msg.get("payload")
                            if not payload or not isinstance(payload, str):
                                continue
                            try:
                                raw_bytes = _from_b64(payload)
                            except Exception:
                                continue
                            bridge.maybe_lock_playback_rate(raw_bytes)
                            # Record at bot playback rate → mixer wire rate
                            pcm_play = wire_to_pcm16(
                                raw_bytes,
                                session.wire_encoding,
                                session.playback_sample_rate,
                                session.playback_sample_rate,
                            )
                            record_bot_pcm(
                                runtime,
                                pcm_play,
                                from_rate=session.playback_sample_rate,
                            )
                            # Browser always gets PCM16 @ browser_sample_rate
                            pcm_browser = wire_to_pcm16(
                                raw_bytes,
                                session.wire_encoding,
                                session.playback_sample_rate,
                                session.browser_sample_rate,
                            )
                            if pcm_browser:
                                _touch()
                                if not mic_enabled.is_set():
                                    mic_enabled.set()
                                    await _send_browser(
                                        websocket,
                                        {
                                            "type": "status",
                                            "message": (
                                                f"mic_enabled wire={session.wire_encoding}"
                                                f"@{session.wire_sample_rate}"
                                            ),
                                        },
                                    )
                                await _send_browser(
                                    websocket,
                                    {
                                        "type": "audio",
                                        "payload": base64.b64encode(pcm_browser).decode("ascii"),
                                        "sample_rate": session.browser_sample_rate,
                                    },
                                )
                        elif event == "clear":
                            runtime.mixer.mark_clear()
                            await _send_browser(websocket, {"type": "clear"})
                        elif event in {"transcript", "transcription"}:
                            text = msg.get("transcript") or msg.get("text")
                            if not text and isinstance(msg.get("transcription"), dict):
                                text = msg["transcription"].get("text")
                            if text:
                                append_transcript(runtime, "bot", str(text))
                                await _send_browser(
                                    websocket,
                                    {"type": "transcript", "text": str(text)},
                                )
                        elif event in {"stop", "close", "hangup"}:
                            end_reason = f"bot_{event}"
                            await _send_browser(
                                websocket,
                                {"type": "status", "message": f"bot_{event}"},
                            )
                            stop_event.set()
                            break
                finally:
                    stop_event.set()
                    out_task.cancel()
                    mic_fallback_task.cancel()
                    try:
                        await bot.send(json.dumps(bridge.stop_message("session_end")))
                    except Exception:
                        pass
        except Exception as exc:
            logger.warning("ws-talk bot connect/loop failed: %s", exc)
            end_reason = "bot_ws_failed"
            try:
                await _send_browser(websocket, {"type": "error", "message": f"bot_ws_failed: {exc}"})
            except Exception:
                pass
            stop_event.set()

    browser_task = asyncio.create_task(browser_to_bot())
    bot_task = asyncio.create_task(bot_to_browser())
    watchdog_task = asyncio.create_task(_duration_watchdog())
    idle_task = asyncio.create_task(_idle_watchdog())

    try:
        await asyncio.wait(
            {browser_task, bot_task, watchdog_task, idle_task},
            return_when=asyncio.FIRST_COMPLETED,
        )
        stop_event.set()
        try:
            finalized = await asyncio.to_thread(finalize_runtime, runtime, reason=end_reason)
        except Exception as exc:
            logger.warning("ws-talk finalize failed: %s", exc)
            finalized = {"error": str(exc)}
        try:
            await _send_browser(
                websocket,
                {
                    "type": "closed",
                    "message": "session_ended",
                    **{k: v for k, v in finalized.items() if k != "error"},
                },
            )
        except Exception:
            pass
    finally:
        for t in (browser_task, bot_task, watchdog_task, idle_task):
            if not t.done():
                t.cancel()
        if embed_key_id is not None:
            try:
                from services.ws_talk_embed_service import get_ws_talk_embed_service

                get_ws_talk_embed_service().release_concurrent(embed_key_id, embed_lease_id)
            except Exception:
                pass
        if not finalized:
            try:
                await asyncio.to_thread(finalize_runtime, runtime, reason=end_reason)
            except Exception:
                pass
        try:
            await websocket.close()
        except Exception:
            pass
