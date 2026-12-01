import asyncio
import logging
import os
from datetime import datetime
from typing import Any, Dict, List, Optional

from sqlalchemy import text

from clients.livekit_client import LiveKitClient
from repositories.db_helper import move_live_call_to_call_details, update_live_call
from repositories.query_builder import get_sqlalchemy_engine

logger = logging.getLogger(__name__)


class LiveCallReconciler:
    """
    Low-overhead background reconciler to keep live_calls aligned with SIP/LiveKit state.

    Strategy:
    - Only scan stale in-progress rows (initiated/ringing/answered) with age thresholds.
    - Hard cap rows per cycle to protect DB and LiveKit API.
    - Verify SIP participant presence before finalizing a live call.
    """

    def __init__(self) -> None:
        self._enabled = self._get_bool_env("LIVE_CALL_RECONCILER_ENABLED", True)
        self._interval_sec = self._get_int_env("LIVE_CALL_RECONCILER_INTERVAL_SEC", 20, minimum=10)
        self._max_rows = self._get_int_env("LIVE_CALL_RECONCILER_MAX_ROWS", 200, minimum=1)
        self._answered_ttl = self._get_int_env("LIVE_CALL_RECONCILER_ANSWERED_TTL_SEC", 180, minimum=60)
        self._ringing_ttl = self._get_int_env("LIVE_CALL_RECONCILER_RINGING_TTL_SEC", 120, minimum=30)
        self._initiated_ttl = self._get_int_env("LIVE_CALL_RECONCILER_INITIATED_TTL_SEC", 120, minimum=30)
        self._task: Optional[asyncio.Task] = None
        self._engine = get_sqlalchemy_engine()

    def start(self) -> None:
        if not self._enabled:
            logger.info("live-call reconciler disabled")
            return
        if self._task and not self._task.done():
            return
        self._task = asyncio.create_task(self._run())
        logger.info(
            "live-call reconciler started interval=%ss max_rows=%s ttl(answered=%s,ringing=%s,initiated=%s)",
            self._interval_sec,
            self._max_rows,
            self._answered_ttl,
            self._ringing_ttl,
            self._initiated_ttl,
        )

    async def stop(self) -> None:
        if not self._task:
            return
        self._task.cancel()
        try:
            await self._task
        except asyncio.CancelledError:
            pass
        self._task = None

    async def _run(self) -> None:
        while True:
            try:
                await self._reconcile_once()
            except asyncio.CancelledError:
                raise
            except Exception as e:
                logger.warning(f"live-call reconciler cycle failed: {e}")
            await asyncio.sleep(self._interval_sec)

    async def _reconcile_once(self) -> None:
        candidates = await asyncio.to_thread(self._fetch_candidates)
        if not candidates:
            return

        live_rooms = await asyncio.to_thread(self._redis_room_names)
        room_participants: Dict[str, Optional[List[Dict[str, Any]]]] = {}
        lk = LiveKitClient()
        try:
            for row in candidates:
                room_name = str(row.get("room_name") or "").strip()
                if live_rooms is None or not room_name or room_name not in live_rooms:
                    if live_rooms is not None:
                        continue
                if room_name in room_participants:
                    continue
                try:
                    room_participants[room_name] = await lk.list_participants(room_name)
                except Exception as e:
                    logger.debug(f"reconciler: list_participants failed room={room_name}: {e}")
                    room_participants[room_name] = None
        finally:
            await lk.close()

        finalized = 0
        for row in candidates:
            call_sid = str(row.get("call_sid") or "").strip()
            if not call_sid:
                continue

            room_name = str(row.get("room_name") or "").strip()
            room_still_live = live_rooms is None or (bool(room_name) and room_name in live_rooms)
            if room_still_live:
                participants = room_participants.get(room_name) if room_name else []
                if participants is None:
                    # Room may still be up and LiveKit did not answer. Leave it.
                    continue
                if self._has_sip_participant(participants):
                    continue

            call_status = str(row.get("call_status") or "").lower()
            age_seconds = int(row.get("age_seconds") or 0)
            if call_status == "answered":
                terminal_status = "completed"
                hangup_cause = "NORMAL_CLEARING"
            elif call_status == "ringing":
                terminal_status = "no-answer"
                hangup_cause = "NO_USER_RESPONSE"
            else:
                terminal_status = "failed"
                hangup_cause = "NO_USER_RESPONSE"

            try:
                await asyncio.to_thread(
                    update_live_call,
                    call_sid,
                    terminal_status,
                    hangup_cause,
                )
                scheduled = False
                if terminal_status != "completed":
                    try:
                        from services.did_management_service import get_did_management_service

                        scheduled = await get_did_management_service().schedule_retry_if_eligible(
                            call_sid,
                            terminal_status,
                            hangup_cause=hangup_cause,
                            call_answered=False,
                        )
                        if scheduled:
                            logger.info("reconciler scheduled DID retry call_sid=%s", call_sid)
                    except Exception as retry_err:
                        logger.debug("reconciler DID retry scheduling failed call_sid=%s: %s", call_sid, retry_err)

                moved = await asyncio.to_thread(
                    move_live_call_to_call_details,
                    call_sid,
                    datetime.now(),
                    max(age_seconds, 0),
                    None,
                )
                if moved:
                    finalized += 1
                    if terminal_status != "completed" and not scheduled:
                        try:
                            from repositories.mobile_repository import MobileRepository

                            await MobileRepository().update_number_status_by_call_sid(call_sid, "failed")
                        except Exception as retry_err:
                            logger.debug("reconciler mobile finalize failed call_sid=%s: %s", call_sid, retry_err)
            except Exception as e:
                logger.debug(f"reconciler: finalize failed call_sid={call_sid}: {e}")

        if finalized:
            logger.info("live-call reconciler finalized calls=%s", finalized)

    def _fetch_candidates(self) -> List[Dict[str, Any]]:
        sql = text(
            """
            SELECT
                call_sid,
                room_name,
                call_status,
                TIMESTAMPDIFF(
                    SECOND,
                    COALESCE(modified_datetime, call_answer, call_start, created_datetime),
                    NOW()
                ) AS age_seconds
            FROM convoxccs_live_calls WHERE
                (call_status = 'answered' AND TIMESTAMPDIFF(SECOND, COALESCE(modified_datetime, call_answer, call_start, created_datetime), NOW()) >= :answered_ttl)
                OR
                (call_status = 'ringing' AND TIMESTAMPDIFF(SECOND, COALESCE(modified_datetime, call_start, created_datetime), NOW()) >= :ringing_ttl)
                OR
                (call_status = 'initiated' AND TIMESTAMPDIFF(SECOND, COALESCE(modified_datetime, created_datetime), NOW()) >= :initiated_ttl)
            ORDER BY created_datetime ASC
            LIMIT :max_rows
            """
        )
        with self._engine.connect() as conn:
            rows = conn.execute(
                sql,
                {
                    "answered_ttl": self._answered_ttl,
                    "ringing_ttl": self._ringing_ttl,
                    "initiated_ttl": self._initiated_ttl,
                    "max_rows": self._max_rows,
                },
            ).fetchall()
        return [dict(r._mapping) for r in rows]

    @staticmethod
    def _redis_room_names() -> Optional[set]:
        """Room names that still have a live LiveKit room or agent job.

        None means Redis could not be read. An empty set means nothing is live.
        """
        try:
            from services.redis_service import get_redis_service

            client = get_redis_service().client
            names = set()
            for raw in client.hkeys("rooms") or []:
                name = raw.decode() if isinstance(raw, bytes) else str(raw)
                if name:
                    names.add(name)
            for raw in client.scan_iter(match="agent_job:*", count=500):
                key = raw.decode() if isinstance(raw, bytes) else str(raw)
                room = key.split(":", 1)[1] if ":" in key else ""
                if room:
                    names.add(room)
            return names
        except Exception as exc:
            logger.warning("reconciler redis room list failed: %s", exc)
            return None

    @staticmethod
    def _has_sip_participant(participants: List[Dict[str, Any]]) -> bool:
        for p in participants:
            identity = str(p.get("identity") or "").lower()
            if identity.startswith("sip-") or "sip" in identity:
                return True
        return False

    @staticmethod
    def _get_int_env(name: str, default: int, minimum: int = 0) -> int:
        raw = os.getenv(name, str(default))
        try:
            val = int(raw)
        except Exception:
            val = default
        return max(minimum, val)

    @staticmethod
    def _get_bool_env(name: str, default: bool) -> bool:
        raw = os.getenv(name)
        if raw is None:
            return default
        return str(raw).strip().lower() in {"1", "true", "yes", "y", "on"}

