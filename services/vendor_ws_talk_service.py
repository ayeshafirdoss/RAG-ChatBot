"""
Browser mic ↔ vendor bot WebSocket talk (no telephony, no LiveKit, no call_service).

Creates short-lived sessions that a FastAPI WebSocket proxies between:
  browser (PCM16 @ browser_rate)  ↔  vendor Exotel/Convox media events
"""

from __future__ import annotations

import audioop
import base64
import json
import logging
import secrets
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Dict, Optional, Tuple
from urllib.parse import parse_qs, parse_qsl, urlparse

logger = logging.getLogger(__name__)

BROWSER_SAMPLE_RATE = 16000
FRAME_MS = 20
SESSION_TTL_SEC = 600


def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


def _from_b64(payload: str) -> bytes:
    return base64.b64decode(payload)


def _normalize_encoding(value: Any) -> str:
    raw = str(value or "").strip().lower()
    if raw in {"mulaw", "mu-law", "ulaw", "u-law", "pcmu", "g711_ulaw", "audio/pcmu", "audio/x-mulaw"}:
        return "mulaw"
    return "linear16"


def _safe_rate(value: Any, default: int = 16000) -> int:
    try:
        rate = int(value)
    except Exception:
        return default
    if rate in {8000, 16000, 24000, 48000}:
        return rate
    return default


def _rewrite_ws_media_query(ws_url: str, encoding: str, sample_rate: int) -> str:
    """Force encoding/sample_rate query to match the wire format we actually send."""
    from urllib.parse import urlencode, urlunparse

    parsed = urlparse(ws_url)
    qs = dict(parse_qsl(parsed.query, keep_blank_values=True))
    qs["encoding"] = encoding
    qs["sample_rate"] = str(int(sample_rate))
    return urlunparse(parsed._replace(query=urlencode(qs)))


def resample_pcm16(pcm: bytes, from_rate: int, to_rate: int) -> bytes:
    if not pcm or from_rate == to_rate:
        return pcm
    try:
        converted, _ = audioop.ratecv(pcm, 2, 1, from_rate, to_rate, None)
        return converted
    except Exception:
        return pcm


def pcm16_to_wire(pcm: bytes, encoding: str, from_rate: int, to_rate: int) -> bytes:
    pcm = resample_pcm16(pcm, from_rate, to_rate)
    if encoding == "mulaw":
        return audioop.lin2ulaw(pcm, 2)
    return pcm


def wire_to_pcm16(payload: bytes, encoding: str, from_rate: int, to_rate: int) -> bytes:
    if encoding == "mulaw":
        pcm = audioop.ulaw2lin(payload, 2)
        src_rate = from_rate or 8000
    else:
        pcm = payload
        src_rate = from_rate or to_rate
    return resample_pcm16(pcm, src_rate, to_rate)


@dataclass
class WsTalkSession:
    session_id: str
    websocket_url: str
    websocket_headers: Dict[str, str] = field(default_factory=dict)
    protocol: str = "exotel"  # exotel | convox
    wire_encoding: str = "linear16"
    wire_sample_rate: int = 16000  # caller → bot (STT)
    playback_sample_rate: int = 16000  # bot → browser (may sniff independently)
    browser_sample_rate: int = BROWSER_SAMPLE_RATE
    from_number: str = "1000"
    to_number: str = "2000"
    account_sid: str = "convox"
    call_sid: str = ""
    stream_sid: str = ""
    custom_parameters: Dict[str, Any] = field(default_factory=dict)
    vendor_id: Optional[int] = None
    tenant_id: str = ""
    created_at: float = field(default_factory=time.time)
    consumed: bool = False
    _playback_rate_locked: bool = False

    def expired(self) -> bool:
        return (time.time() - self.created_at) > SESSION_TTL_SEC


class VendorWsTalkService:
    def __init__(self) -> None:
        self._sessions: Dict[str, WsTalkSession] = {}

    def _purge(self) -> None:
        dead = [k for k, s in self._sessions.items() if s.expired() or s.consumed]
        for k in dead:
            self._sessions.pop(k, None)

    def create_session(
        self,
        *,
        websocket_url: str,
        websocket_headers: Optional[Dict[str, str]] = None,
        protocol: Optional[str] = None,
        wire_encoding: Optional[str] = None,
        wire_sample_rate: Optional[int] = None,
        from_number: str = "1000",
        to_number: str = "2000",
        account_sid: str = "convox",
        custom_parameters: Optional[Dict[str, Any]] = None,
        vendor_id: Optional[int] = None,
        tenant_id: str = "",
    ) -> WsTalkSession:
        self._purge()
        if not websocket_url or not str(websocket_url).startswith(("ws://", "wss://")):
            raise ValueError("websocket_url must be ws:// or wss://")

        call_sid = str(uuid.uuid4())
        # Prefer hints from URL query if not explicitly provided
        qs = parse_qs(urlparse(websocket_url).query)
        enc_q = (qs.get("encoding") or qs.get("media_encoding") or [None])[0]
        rate_q = (qs.get("sample_rate") or qs.get("sampleRate") or [None])[0]
        proto_q = (qs.get("protocol") or qs.get("protocol_mode") or [None])[0]

        ws_url = str(websocket_url).strip()
        proto = infer_protocol_from_hints(protocol or proto_q, ws_url)
        encoding = _normalize_encoding(wire_encoding or enc_q or "linear16")
        host = (urlparse(ws_url).hostname or "").lower()
        path = (urlparse(ws_url).path or "").lower()
        # Kapture has two products:
        # - LiveKit adapter / ml-xpert style: often linear16@16k
        # - orchestrator_inbound (bajaj_kapture): bot media is 320 B / 20 ms = linear16@8k
        #   Sending 16k into an 8k STT makes speech sound 2x fast → "not understanding".
        if "orchestrator_inbound" in path or (
            "kapturecrm.com" in host and "orchestrator" in path
        ):
            encoding = "linear16"
            rate = 8000
            proto = "exotel"
            ws_url = _rewrite_ws_media_query(ws_url, encoding, rate)
            logger.info(
                "ws-talk orchestrator profile locked exotel linear16@8000 (was override proto=%s rate=%s)",
                protocol,
                wire_sample_rate,
            )
        elif "kapturecrm.com" in host:
            encoding = "linear16"
            rate = 16000
            proto = "exotel"
            ws_url = _rewrite_ws_media_query(ws_url, encoding, rate)
        else:
            default_rate = 8000 if encoding == "mulaw" else 16000
            rate = _safe_rate(
                wire_sample_rate if wire_sample_rate is not None else rate_q,
                default_rate,
            )
            ws_url = _rewrite_ws_media_query(ws_url, encoding, rate)

        session = WsTalkSession(
            session_id=secrets.token_urlsafe(24),
            websocket_url=ws_url,
            websocket_headers={k: str(v) for k, v in (websocket_headers or {}).items() if k and v is not None},
            protocol=proto,
            wire_encoding=encoding,
            wire_sample_rate=rate,
            playback_sample_rate=rate,
            from_number=str(from_number or "1000"),
            to_number=str(to_number or "2000"),
            account_sid=str(account_sid or "convox"),
            call_sid=call_sid,
            stream_sid=call_sid,
            custom_parameters=dict(custom_parameters or {}),
            vendor_id=vendor_id,
            tenant_id=tenant_id or "",
        )
        self._sessions[session.session_id] = session
        logger.info(
            "ws-talk session created id=%s vendor_id=%s proto=%s wire=%s@%s",
            session.session_id[:8],
            vendor_id,
            session.protocol,
            session.wire_encoding,
            session.wire_sample_rate,
        )
        return session

    def take_session(self, session_id: str) -> WsTalkSession:
        self._purge()
        session = self._sessions.get(session_id)
        if not session:
            raise KeyError("session not found or expired")
        if session.expired():
            self._sessions.pop(session_id, None)
            raise KeyError("session expired")
        # Allow single browser attachment
        session.consumed = True
        self._sessions.pop(session_id, None)
        return session


_talk_service: Optional[VendorWsTalkService] = None


def get_vendor_ws_talk_service() -> VendorWsTalkService:
    global _talk_service
    if _talk_service is None:
        _talk_service = VendorWsTalkService()
    return _talk_service


class VendorProtocolBridge:
    """Builds vendor start/media/stop frames for a talk session."""

    def __init__(self, session: WsTalkSession) -> None:
        self.session = session
        self._seq = 0
        self._chunk = 0
        self._media_ts = 0

    def _next_seq(self) -> int:
        self._seq += 1
        return self._seq

    def connected_message(self) -> Dict[str, Any]:
        if self.session.protocol == "convox":
            return {"event": "connected", "protocol": "Call", "version": "1.0"}
        return {"event": "connected"}

    def start_message(self) -> Dict[str, Any]:
        s = self.session
        custom = {
            "sample_rate": s.wire_sample_rate,
            "call_sid": s.call_sid,
            "source": "vendor_ws_talk",
            **(s.custom_parameters or {}),
        }
        media_format = (
            {"encoding": "mulaw", "sample_rate": s.wire_sample_rate}
            if s.wire_encoding == "mulaw"
            else {"encoding": "audio/x-l16", "sample_rate": s.wire_sample_rate}
        )
        media_format_camel = {
            "encoding": s.wire_encoding if s.wire_encoding != "mulaw" else "audio/x-mulaw",
            "sampleRate": s.wire_sample_rate,
            "channels": 1,
        }
        seq = self._next_seq()
        # Exotel/snake_case is what Kapture STT uses in production (livekit_adapter).
        if s.protocol == "convox":
            return {
                "event": "start",
                "sequenceNumber": str(seq),
                "streamSid": s.stream_sid,
                "start": {
                    "streamSid": s.stream_sid,
                    "callSid": s.call_sid,
                    "accountSid": s.account_sid,
                    "from": s.from_number,
                    "to": s.to_number,
                    "customParameters": custom,
                    "mediaFormat": media_format_camel,
                },
                "call_type": "OUTGOING",
            }
        return {
            "event": "start",
            "sequence_number": seq,
            "stream_sid": s.stream_sid,
            "start": {
                "stream_sid": s.stream_sid,
                "call_sid": s.call_sid,
                "account_sid": s.account_sid,
                "from": s.from_number,
                "to": s.to_number,
                "custom_parameters": custom,
                "media_format": media_format,
            },
            "call_type": "OUTGOING",
        }

    def media_message(self, pcm16_at_wire_rate: bytes) -> Dict[str, Any]:
        """Build a media event. Input must be PCM16 mono already at wire_sample_rate."""
        s = self.session
        pcm = pcm16_at_wire_rate or b""
        # Boost quiet mic (livekit_adapter does the same for SIP→STT).
        try:
            rms = audioop.rms(pcm, 2)
            if 50 <= rms < 6500:
                gain = min(12.0, 6500 / max(rms, 1))
                pcm = audioop.mul(pcm, 2, gain)
                rms = audioop.rms(pcm, 2)
            if self._chunk % 50 == 0:
                logger.info(
                    "ws-talk uplink chunk=%s bytes=%s rms=%s wire=%s@%s",
                    self._chunk + 1,
                    len(pcm),
                    rms,
                    s.wire_encoding,
                    s.wire_sample_rate,
                )
        except Exception:
            pass
        if s.wire_encoding == "mulaw":
            wire = audioop.lin2ulaw(pcm, 2)
        else:
            wire = pcm
        self._chunk += 1
        self._media_ts += FRAME_MS
        media = {
            "chunk": self._chunk,
            "timestamp": str(self._media_ts),
            "payload": _b64(wire),
        }
        seq = self._next_seq()
        msg = {
            "event": "media",
            "sequence_number": seq,
            "stream_sid": s.stream_sid,
            "media": media,
        }
        if s.protocol == "convox":
            msg["sequenceNumber"] = str(seq)
            msg["streamSid"] = s.stream_sid
        return msg

    def stop_message(self, reason: str = "user_hangup") -> Dict[str, Any]:
        s = self.session
        if s.protocol == "convox":
            return {
                "event": "stop",
                "streamSid": s.stream_sid,
                "stop": {"callSid": s.call_sid, "reason": reason},
            }
        return {
            "event": "stop",
            "sequence_number": self._next_seq(),
            "stream_sid": s.stream_sid,
            "stop": {"call_sid": s.call_sid, "reason": reason},
        }

    def maybe_lock_playback_rate(self, raw: bytes) -> None:
        """Sniff bot→browser rate only; do NOT change caller→bot (STT) rate."""
        if self.session._playback_rate_locked:
            return
        if self.session.wire_encoding != "linear16" or not raw:
            self.session._playback_rate_locked = True
            return
        # 20ms @ 8k PCM16 = 320; 20ms @ 16k = 640
        if len(raw) == 320:
            self.session.playback_sample_rate = 8000
        elif len(raw) == 640:
            self.session.playback_sample_rate = 16000
        logger.info(
            "ws-talk playback sniff frame=%s → playback=%s (uplink stays %s)",
            len(raw),
            self.session.playback_sample_rate,
            self.session.wire_sample_rate,
        )
        self.session._playback_rate_locked = True

    def decode_bot_media(self, msg: Dict[str, Any]) -> Optional[bytes]:
        media = msg.get("media") if isinstance(msg.get("media"), dict) else {}
        payload = media.get("payload") or msg.get("payload")
        if not payload or not isinstance(payload, str):
            return None
        try:
            raw = _from_b64(payload)
        except Exception:
            return None
        self.maybe_lock_playback_rate(raw)
        return wire_to_pcm16(
            raw,
            self.session.wire_encoding,
            self.session.playback_sample_rate,
            self.session.browser_sample_rate,
        )


def infer_protocol_from_hints(
    protocol_mode: Optional[str],
    websocket_url: str,
) -> str:
    pm = str(protocol_mode or "").strip().lower()
    if pm in {"convox", "call"}:
        return "convox"
    if pm in {"exotel", "sigma"}:
        return "exotel"
    host = (urlparse(websocket_url).hostname or "").lower()
    # Production LiveKit adapter: kapturecrm.com → Exotel (even when path has /convox/).
    if "kapture" in host or "exotel" in host:
        return "exotel"
    path = (urlparse(websocket_url).path or "").lower()
    if "/convox/" in path or path.rstrip("/").endswith("/convox"):
        return "convox"
    return "exotel"


def session_public_dict(session: WsTalkSession) -> Dict[str, Any]:
    return {
        "session_id": session.session_id,
        "call_sid": session.call_sid,
        "ws_path": f"/api/v1/ws-talk/{session.session_id}",
        "browser_sample_rate": session.browser_sample_rate,
        "wire_encoding": session.wire_encoding,
        "wire_sample_rate": session.wire_sample_rate,
        "protocol": session.protocol,
        "vendor_id": session.vendor_id,
        "expires_in_sec": SESSION_TTL_SEC,
    }
