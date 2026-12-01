"""
WebSocket talk gateway — browser ↔ vendor bot with recording + call details.

Uses the same session/protocol layer as vendor_ws_talk_service, then:
  - mixes caller + bot PCM into a mono WAV
  - writes scoped paths under recordings/{tenant}/ws-talk/...
  - persists start/end into live_calls + call_details (same helpers as agent.py)

Browser owns getUserMedia. This service never captures the mic.
Audio is resampled to the bot wire sample rate before STT (see pcm16_to_wire /
route browser_to_bot).
"""

from __future__ import annotations

import array
import audioop
import logging
import os
import time
import wave
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, Optional

from services.vendor_ws_talk_service import (
    WsTalkSession,
    resample_pcm16,
)

logger = logging.getLogger(__name__)

_ROOT = Path("/var/www/html/livekit")
CLIENT_ID = os.getenv("INCOMING_CLIENT_ID", "convox")


def _rel(path: Path) -> str:
    try:
        return str(path.resolve().relative_to(_ROOT.resolve()))
    except Exception:
        return str(path)


@dataclass
class TalkAudioMixer:
    """Mono timeline mixer (caller + bot) at a fixed PCM16 sample rate."""

    sample_rate: int = 8000
    _start: float = field(default_factory=time.monotonic)
    _buf: array.array = field(default_factory=lambda: array.array("h"))
    _bot_pos: int = 0
    _caller_pos: int = 0
    _bot_started: bool = False
    _caller_started: bool = False

    def _ensure(self, end_sample: int) -> None:
        need = max(0, int(end_sample))
        if len(self._buf) < need:
            self._buf.extend([0] * (need - len(self._buf)))

    @staticmethod
    def _soft_sum(existing: int, incoming: int) -> int:
        v = existing + incoming
        if -32768 <= v <= 32767:
            return v
        x = v / 32768.0
        y = x / (1.0 + abs(x))
        return int(max(-32768, min(32767, y * 32768.0)))

    def _place(self, n: int, *, direction: str, wall_start: int) -> tuple[int, int]:
        if direction == "bot":
            if not self._bot_started:
                start = max(0, wall_start)
                self._bot_started = True
            else:
                start = max(self._bot_pos, wall_start)
            end = start + n
            self._bot_pos = end
            return start, end
        if not self._caller_started:
            start = max(0, wall_start)
            self._caller_started = True
        else:
            start = max(self._caller_pos, wall_start)
        end = start + n
        self._caller_pos = end
        return start, end

    def mix(self, pcm: bytes, *, direction: str) -> None:
        if not pcm:
            return
        n = len(pcm) // 2
        if n <= 0:
            return
        samples = array.array("h")
        samples.frombytes(pcm[: n * 2])
        stream_gain = 0.50 if direction == "bot" else 1.0
        now = time.monotonic()
        wall_end = max(n, int((now - self._start) * self.sample_rate))
        wall_start = wall_end - n
        start, end = self._place(n, direction=direction, wall_start=wall_start)
        self._ensure(end)
        for i, s in enumerate(samples):
            idx = start + i
            incoming = int(int(s) * stream_gain)
            self._buf[idx] = self._soft_sum(int(self._buf[idx]), incoming)

    def add_caller(self, pcm: bytes) -> None:
        self.mix(pcm, direction="caller")

    def add_bot(self, pcm: bytes) -> None:
        self.mix(pcm, direction="bot")

    def mark_clear(self) -> None:
        now = time.monotonic()
        self._bot_pos = max(
            self._bot_pos,
            int((now - self._start) * self.sample_rate),
        )

    def write_wav(self, path: Path) -> int:
        data = self._buf.tobytes()
        if len(data) < 2:
            logger.warning("ws-talk recording empty path=%s", path)
            return 0
        path.parent.mkdir(parents=True, exist_ok=True)
        with wave.open(str(path), "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(self.sample_rate)
            wf.writeframes(data)
        try:
            os.chmod(path, 0o666)
        except OSError:
            pass
        logger.info("ws-talk WAV saved %s bytes=%s rate=%s", path, len(data), self.sample_rate)
        return len(data)


@dataclass
class WsTalkRuntime:
    """Per-connection recording + timing state for one talk session."""

    session: WsTalkSession
    mixer: TalkAudioMixer
    call_start_epoch: float = field(default_factory=time.time)
    call_answer_epoch: float = field(default_factory=time.time)
    transcript_lines: list = field(default_factory=list)
    recording_path: Optional[str] = None
    transcript_path: Optional[str] = None
    db_started: bool = False


def _scoped_ws_talk_dir(root: Path, session: WsTalkSession) -> Path:
    """Keep a distinct ws-talk folder (do not fold into incoming/outgoing)."""
    from datetime import datetime
    from zoneinfo import ZoneInfo

    tenant = str(session.tenant_id or "").strip() or "pending"
    if tenant.lower() in {"unknown", "none", "null"}:
        tenant = "pending"
    now = datetime.now(ZoneInfo("Asia/Kolkata"))
    did = "".join(ch for ch in str(session.to_number or "") if ch.isalnum()) or "unknown"
    phone = "".join(ch for ch in str(session.from_number or "") if ch.isalnum()) or "unknown"
    return (
        root
        / tenant
        / "ws-talk"
        / did
        / f"{now.year:04d}"
        / f"{now.month:02d}"
        / f"{now.day:02d}"
        / phone
    )


def build_ws_talk_recording_path(session: WsTalkSession) -> Path:
    return _scoped_ws_talk_dir(_ROOT / "recordings", session) / f"{session.call_sid}.wav"


def build_ws_talk_transcript_path(session: WsTalkSession) -> Path:
    return (
        _scoped_ws_talk_dir(_ROOT / "Incoming" / "transcripts", session)
        / f"{session.call_sid}.txt"
    )


def create_runtime(session: WsTalkSession) -> WsTalkRuntime:
    rate = int(session.wire_sample_rate or 8000)
    if rate not in {8000, 16000, 24000, 48000}:
        rate = 8000
    return WsTalkRuntime(
        session=session,
        mixer=TalkAudioMixer(sample_rate=rate),
    )


def record_caller_pcm(runtime: WsTalkRuntime, pcm_at_wire_rate: bytes) -> None:
    """Caller PCM must already be at session.wire_sample_rate."""
    if pcm_at_wire_rate:
        runtime.mixer.add_caller(pcm_at_wire_rate)


def record_bot_pcm(
    runtime: WsTalkRuntime,
    pcm: bytes,
    *,
    from_rate: int,
) -> None:
    """Bot PCM may be at playback rate; resample into mixer rate."""
    if not pcm:
        return
    target = runtime.mixer.sample_rate
    converted = resample_pcm16(pcm, from_rate, target)
    runtime.mixer.add_bot(converted)


def append_transcript(runtime: WsTalkRuntime, who: str, text: str) -> None:
    line = (text or "").strip()
    if not line:
        return
    runtime.transcript_lines.append(f"[{who}] {line}")


def db_log_started(runtime: WsTalkRuntime) -> None:
    session = runtime.session
    try:
        from Incoming.utils.call_db_logger import log_incoming_call_started

        log_incoming_call_started(
            call_sid=session.call_sid,
            client_id=CLIENT_ID,
            from_number=session.from_number or "unknown",
            to_number=session.to_number or "unknown",
            websocket_url=session.websocket_url,
            status_callback_url=None,
            custom_fields={
                **(session.custom_parameters or {}),
                "source": str(
                    (session.custom_parameters or {}).get("source") or "ws_talk_gateway"
                ),
                # Reports use media_mode to separate WebRTC vs phone (g711/livekit).
                "media_mode": "webrtc",
                "channel": "webrtc",
                "protocol": session.protocol,
                "wire_encoding": session.wire_encoding,
                "wire_sample_rate": session.wire_sample_rate,
                "vendor_id": session.vendor_id,
                "session_id": session.session_id,
                "tenant_id": session.tenant_id or None,
                "website_call": True,
                "test_call": bool((session.custom_parameters or {}).get("test_call")),
            },
            sip_call_id=None,
            room_name=f"ws-talk-{session.call_sid}",
            call_start_epoch=runtime.call_start_epoch,
            call_answer_epoch=runtime.call_answer_epoch,
            tenant_id=session.tenant_id or None,
            user_id=None,
            call_type="OUTBOUND",
        )
        runtime.db_started = True
    except Exception as exc:
        logger.warning("ws-talk db start failed call_sid=%s %s", session.call_sid, exc)


def finalize_runtime(runtime: WsTalkRuntime, *, reason: str = "completed") -> Dict[str, Any]:
    """Write WAV + transcript and close DB row. Safe to call once."""
    session = runtime.session
    wav_path = build_ws_talk_recording_path(session)
    bytes_written = 0
    try:
        bytes_written = runtime.mixer.write_wav(wav_path)
        if bytes_written > 0:
            runtime.recording_path = _rel(wav_path)
    except Exception as exc:
        logger.warning("ws-talk wav finalize failed call_sid=%s %s", session.call_sid, exc)

    if runtime.transcript_lines:
        try:
            txt_path = build_ws_talk_transcript_path(session)
            txt_path.parent.mkdir(parents=True, exist_ok=True)
            txt_path.write_text("\n".join(runtime.transcript_lines) + "\n", encoding="utf-8")
            runtime.transcript_path = _rel(txt_path)
        except Exception as exc:
            logger.warning("ws-talk transcript finalize failed call_sid=%s %s", session.call_sid, exc)

    end_epoch = time.time()
    hangup = str(reason or "completed").strip() or "completed"
    status = "completed"
    if hangup in {"bot_ws_failed", "invalid_session", "error"}:
        status = "failed"

    if runtime.db_started:
        try:
            from Incoming.utils.call_db_logger import log_incoming_call_ended

            log_incoming_call_ended(
                call_sid=session.call_sid,
                hangup_cause=hangup,
                call_status=status,
                call_start_epoch=runtime.call_start_epoch,
                call_answer_epoch=runtime.call_answer_epoch,
                call_end_epoch=end_epoch,
                tenant_id=session.tenant_id or None,
                auth_header=None,
                call_recording=runtime.recording_path,
                transcript_path=runtime.transcript_path,
                call_type="OUTBOUND",
            )
        except Exception as exc:
            logger.warning("ws-talk db end failed call_sid=%s %s", session.call_sid, exc)

    result = {
        "call_sid": session.call_sid,
        "status": status,
        "reason": hangup,
        "recording_path": runtime.recording_path,
        "transcript_path": runtime.transcript_path,
        "recording_bytes": bytes_written,
        "duration_sec": max(0, int(end_epoch - runtime.call_answer_epoch)),
        "wire_sample_rate": session.wire_sample_rate,
        "wire_encoding": session.wire_encoding,
    }
    logger.info(
        "ws-talk finalized call_sid=%s status=%s recording=%s duration=%ss",
        session.call_sid,
        status,
        runtime.recording_path or "none",
        result["duration_sec"],
    )
    return result


def upsample_or_match(pcm: bytes, from_rate: int, to_rate: int) -> bytes:
    """Public helper — same as resample_pcm16 (kept for route clarity)."""
    return resample_pcm16(pcm, from_rate, to_rate)


def ensure_pcm_at_rate(pcm: bytes, src_rate: int, dst_rate: int, *, encoding_hint: str = "linear16") -> bytes:
    """
    Convert browser PCM16 to bot wire rate.

    Browser always sends linear16 PCM. Encoding (mulaw/linear16) is applied
    later when building the vendor media frame — rate conversion happens first.
    """
    if not pcm:
        return pcm
    if src_rate == dst_rate:
        return pcm
    try:
        converted, _ = audioop.ratecv(pcm, 2, 1, src_rate, dst_rate, None)
        return converted
    except Exception:
        logger.debug(
            "ws-talk ratecv failed %s→%s encoding=%s",
            src_rate,
            dst_rate,
            encoding_hint,
        )
        return pcm
