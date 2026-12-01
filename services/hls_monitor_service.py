import asyncio
import logging
import secrets
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Optional

from livekit import api
from livekit.protocol import egress as egress_proto
from utils.config import (
    get_egress_recording_output_dir,
    get_env_data_value,
    get_livekit_api_key,
    get_livekit_api_secret,
    get_livekit_http_url,
)

logger = logging.getLogger(__name__)


def _safe_call_sid(call_sid: str) -> str:
    call_sid = (call_sid or "").strip()
    if not call_sid:
        raise ValueError("call_sid is required")
    allowed = set("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-")
    if any(ch not in allowed for ch in call_sid):
        raise ValueError("invalid call_sid")
    return call_sid


def _hls_root_dir() -> Path:
    return Path(get_egress_recording_output_dir()).resolve() / "hls_monitor"


@dataclass(frozen=True)
class HlsMonitorInfo:
    call_sid: str
    room_name: str
    egress_id: str
    output_dir: str
    playlist_name: str = "index.m3u8"


def is_hls_monitor_enabled() -> bool:
    force_disable = (get_env_data_value("HLS_MONITOR_FORCE_DISABLE", "1") or "1").strip().lower()
    if force_disable in ("1", "true", "yes", "y", "on"):
        return False

    hls_flag = (get_env_data_value("ENABLE_HLS_MONITOR", "0") or "0").strip().lower()
    return hls_flag in ("1", "true", "yes", "y", "on")


class HlsMonitorService:
    def __init__(self):
        self._lock = asyncio.Lock()
        self._active: Dict[str, HlsMonitorInfo] = {}
        self._tokens: Dict[str, Dict[str, float]] = {}

    async def ensure_monitor(self, call_sid: str, room_name: str) -> HlsMonitorInfo:
        call_sid = _safe_call_sid(call_sid)
        if not room_name:
            raise ValueError("room_name is required")
        if not is_hls_monitor_enabled():
            raise RuntimeError("HLS monitoring disabled")

        async with self._lock:
            existing = self._active.get(call_sid)
        if existing:
            return existing

        root = _hls_root_dir()
        root.mkdir(parents=True, exist_ok=True)
        output_dir = (root / call_sid).resolve()
        output_dir.mkdir(parents=True, exist_ok=True)

        filename_prefix = str(output_dir / "segment")
        segments = egress_proto.SegmentedFileOutput(
            protocol=egress_proto.HLS_PROTOCOL,
            filename_prefix=filename_prefix,
            playlist_name="index.m3u8",
            live_playlist_name="live.m3u8",
            segment_duration=2,
        )

        async with api.LiveKitAPI(
            url=get_livekit_http_url(),
            api_key=get_livekit_api_key(),
            api_secret=get_livekit_api_secret(),
        ) as lk:
            req = egress_proto.RoomCompositeEgressRequest(
                room_name=room_name,
                audio_only=True,
                audio_mixing=True,
                segments=segments,
            )
            resp = await lk.egress.start_room_composite_egress(req)

        info = HlsMonitorInfo(
            call_sid=call_sid,
            room_name=room_name,
            egress_id=resp.egress_id,
            output_dir=str(output_dir),
        )

        async with self._lock:
            self._active[call_sid] = info

        logger.info("HLS monitor started for %s -> %s", call_sid, info.output_dir)
        return info

    async def stop_monitor(self, call_sid: str) -> Dict[str, str]:
        call_sid = _safe_call_sid(call_sid)
        async with self._lock:
            info = self._active.pop(call_sid, None)
        if not info:
            return {"status": "not-found", "call_sid": call_sid}

        async with api.LiveKitAPI(
            url=get_livekit_http_url(),
            api_key=get_livekit_api_key(),
            api_secret=get_livekit_api_secret(),
        ) as lk:
            await lk.egress.stop_egress(egress_proto.StopEgressRequest(egress_id=info.egress_id))

        logger.info("HLS monitor stopped for %s egress=%s", call_sid, info.egress_id)
        return {"status": "stopped", "call_sid": call_sid, "egress_id": info.egress_id}

    async def create_token(self, call_sid: str, ttl_seconds: int = 15 * 60) -> Dict[str, float]:
        call_sid = _safe_call_sid(call_sid)
        token = secrets.token_urlsafe(24)
        expires = time.time() + ttl_seconds
        async with self._lock:
            self._tokens[token] = {"call_sid": call_sid, "expires": expires}
        return {"token": token, "expires_at": expires}

    async def validate_token(self, call_sid: str, token: str) -> bool:
        call_sid = _safe_call_sid(call_sid)
        if not token:
            return False
        async with self._lock:
            entry = self._tokens.get(token)
        if not entry or entry["call_sid"] != call_sid or entry["expires"] <= time.time():
            return False
        return True

    def get_output_path(self, call_sid: str, file_path: str) -> Path:
        call_sid = _safe_call_sid(call_sid)
        rel = (file_path or "").lstrip("/")
        if not rel:
            raise ValueError("file_path is required")
        root = (_hls_root_dir() / call_sid).resolve()
        target = (root / rel).resolve()
        target.relative_to(root)
        return target


_HLS_MONITOR_SERVICE: Optional[HlsMonitorService] = None


def get_hls_monitor_service() -> HlsMonitorService:
    global _HLS_MONITOR_SERVICE
    if _HLS_MONITOR_SERVICE is None:
        _HLS_MONITOR_SERVICE = HlsMonitorService()
    return _HLS_MONITOR_SERVICE
