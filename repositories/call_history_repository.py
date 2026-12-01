import asyncio
import logging
from typing import Any, Dict, Iterator, List, Optional, Tuple

from sqlalchemy import text

from repositories.query_builder import get_sqlalchemy_engine
from utils.datetime_utc import local_day_bounds_utc, to_utc_iso

logger = logging.getLogger(__name__)

# DB stores inbound as INCOMING; accept common aliases from API/UI.
_CALL_TYPE_ALIASES = {
    "INCOMING": ("INCOMING", "INBOUND"),
    "INBOUND": ("INCOMING", "INBOUND"),
    "OUTBOUND": ("OUTBOUND",),
}


def _normalize_call_type_filter(call_type: Optional[str]) -> Optional[Tuple[str, ...]]:
    if call_type is None or not str(call_type).strip():
        return None
    key = str(call_type).strip().upper()
    return _CALL_TYPE_ALIASES.get(key, (key,))


def _normalize_media_mode_filter(media_mode: Optional[str]) -> Optional[str]:
    """Return 'webrtc' | 'phone' | None."""
    raw = str(media_mode or "").strip().lower()
    if not raw:
        return None
    if raw in {"webrtc", "web_rtc", "browser", "browser_ws", "ws-talk", "ws_talk"}:
        return "webrtc"
    if raw in {"phone", "telephony", "g711", "g.711", "livekit", "sip"}:
        return "phone"
    return None


_MEDIA_MODE_SELECT = """
                    COALESCE(
                        JSON_UNQUOTE(JSON_EXTRACT(cd.custom_fields, '$.media_mode')),
                        JSON_UNQUOTE(JSON_EXTRACT(cd.custom_fields, '$.channel')),
                        CASE
                            WHEN cd.room_name LIKE 'ws-talk-%%' THEN 'webrtc'
                            WHEN cd.room_name LIKE 'g711-%%' THEN 'g711'
                            ELSE NULL
                        END
                    ) AS media_mode
"""


def _append_media_mode_filter(
    where_parts: List[str], params: Dict[str, Any], media_mode: Optional[str]
) -> None:
    kind = _normalize_media_mode_filter(media_mode)
    if not kind:
        return
    mode_expr = (
        "COALESCE("
        "JSON_UNQUOTE(JSON_EXTRACT(cd.custom_fields, '$.media_mode')), "
        "JSON_UNQUOTE(JSON_EXTRACT(cd.custom_fields, '$.channel')), "
        "CASE "
        "WHEN cd.room_name LIKE 'ws-talk-%%' THEN 'webrtc' "
        "WHEN cd.room_name LIKE 'g711-%%' THEN 'g711' "
        "ELSE '' END)"
    )
    if kind == "webrtc":
        where_parts.append(
            f"(LOWER({mode_expr}) IN ('webrtc', 'browser_ws', 'ws-talk', 'ws_talk') "
            "OR cd.room_name LIKE 'ws-talk-%%')"
        )
    else:
        # Phone = everything that is not a WebRTC/browser talk session.
        where_parts.append(
            "NOT ("
            f"LOWER({mode_expr}) IN ('webrtc', 'browser_ws', 'ws-talk', 'ws_talk') "
            "OR cd.room_name LIKE 'ws-talk-%%')"
        )


class CallHistoryRepository:
    def __init__(self):
        self.engine = get_sqlalchemy_engine()
        self._recording_column = None
        self._has_tenant_id = None
        self._has_user_id = None

    async def get_call_history(
        self,
        page: int = 1,
        size: int = 10,
        start_date: Optional[str] = None,
        end_date: Optional[str] = None,
        campaign_id: Optional[int] = None,
        list_id: Optional[int] = None,
        mobile_number: Optional[str] = None,
        call_sid: Optional[str] = None,
        tenant_id: Optional[str] = None,
        call_type: Optional[str] = None,
        website_call: Optional[bool] = None,
        did_number: Optional[str] = None,
        time_zone: Optional[str] = None,
        media_mode: Optional[str] = None,
    ) -> Tuple[List[Dict[str, Any]], int]:
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(
            None,
            self._get_call_history_sync,
            page,
            size,
            start_date,
            end_date,
            campaign_id,
            list_id,
            mobile_number,
            call_sid,
            tenant_id,
            call_type,
            website_call,
            did_number,
            time_zone,
            media_mode,
        )

    def _get_call_history_sync(
        self,
        page: int,
        size: int,
        start_date: Optional[str],
        end_date: Optional[str],
        campaign_id: Optional[int],
        list_id: Optional[int],
        mobile_number: Optional[str],
        call_sid: Optional[str],
        tenant_id: Optional[str],
        call_type: Optional[str] = None,
        website_call: Optional[bool] = None,
        did_number: Optional[str] = None,
        time_zone: Optional[str] = None,
        media_mode: Optional[str] = None,
    ) -> Tuple[List[Dict[str, Any]], int]:
        try:
            if tenant_id is None or not tenant_id:
                return [], 0, 0, 0, 0, 0, 0, None

            page = max(1, int(page or 1))
            size = max(1, min(100, int(size or 10)))
            offset = (page - 1) * size

            where_parts = []
            params: Dict[str, Any] = {}

            start_dt, end_dt = local_day_bounds_utc(start_date, end_date, time_zone)
            if start_dt is not None:
                where_parts.append("COALESCE(cd.call_start, cd.created_datetime) >= :start_dt")
                params["start_dt"] = start_dt
            if end_dt is not None:
                where_parts.append("COALESCE(cd.call_start, cd.created_datetime) < :end_dt")
                params["end_dt"] = end_dt

            if campaign_id is not None:
                where_parts.append("COALESCE(cd.campaign_id, mm.campaign_id) = :campaign_id")
                params["campaign_id"] = int(campaign_id)

            if list_id is not None:
                where_parts.append("mm.list_id = :list_id")
                params["list_id"] = int(list_id)

            if mobile_number:
                where_parts.append("(cd.to_number LIKE :mobile_like OR cd.from_number LIKE :mobile_like)")
                params["mobile_like"] = f"%{mobile_number.strip()}%"

            if call_sid:
                where_parts.append("cd.call_sid LIKE :call_sid_like")
                params["call_sid_like"] = f"%{call_sid.strip()}%"

            call_types = _normalize_call_type_filter(call_type)
            if call_types:
                placeholders = ", ".join(f":call_type_{i}" for i in range(len(call_types)))
                where_parts.append(f"UPPER(cd.call_type) IN ({placeholders})")
                for i, value in enumerate(call_types):
                    params[f"call_type_{i}"] = value

            if website_call is True:
                where_parts.append("cd.website_call = 1")

            _append_media_mode_filter(where_parts, params, media_mode)

            did_value = str(did_number or "").strip()
            if did_value:
                where_parts.append(
                    """(
                        (UPPER(COALESCE(cd.call_type, '')) = 'OUTBOUND' AND (cd.from_number = :did_number OR cd.from_number LIKE :did_like))
                        OR (
                            UPPER(COALESCE(cd.call_type, '')) IN ('INCOMING', 'INBOUND')
                            AND (cd.to_number = :did_number OR cd.to_number LIKE :did_like)
                        )
                    )"""
                )
                params["did_number"] = did_value
                params["did_like"] = f"%{did_value}%"

            if tenant_id:
                # Strict tenant isolation:
                # - row tenant_id match
                # - NULL row + campaign tenant
                # - custom_fields.tenant_id
                # - orphan NULL/unknown/'' rows only if from/to DID belongs to this tenant's trunk
                # (never expose all unknown INCOMING to every tenant)
                where_parts.append(
                    """(
                        cd.tenant_id = :tenant_id
                        OR (cd.tenant_id IS NULL AND c.tenant_id = :tenant_id)
                        OR (
                            cd.custom_fields IS NOT NULL
                            AND JSON_UNQUOTE(JSON_EXTRACT(cd.custom_fields, '$.tenant_id')) = :tenant_id
                        )
                        OR (
                            (
                                cd.tenant_id IS NULL
                                OR TRIM(cd.tenant_id) = ''
                                OR LOWER(TRIM(cd.tenant_id)) = 'unknown'
                            )
                            AND EXISTS (
                                SELECT 1
                                FROM convoxccs_trunks t
                                WHERE t.tenant_id = :tenant_id
                                  AND t.did_numbers IS NOT NULL
                                  AND t.did_numbers != ''
                                  AND (
                                    JSON_CONTAINS(
                                        CAST(t.did_numbers AS JSON),
                                        JSON_QUOTE(CAST(cd.from_number AS CHAR))
                                    )
                                    OR JSON_CONTAINS(
                                        CAST(t.did_numbers AS JSON),
                                        JSON_QUOTE(CAST(cd.to_number AS CHAR))
                                    )
                                  )
                            )
                        )
                    )"""
                )
                params["tenant_id"] = tenant_id

            where_clause = f"WHERE {' AND '.join(where_parts)}" if where_parts else ""

            base_from = f"""
                FROM convoxccs_call_details cd
                LEFT JOIN (
                    SELECT call_sid, MAX(list_id) AS list_id, MAX(campaign_id) AS campaign_id
                    FROM convoxccs_mobile_numbers GROUP BY call_sid
                ) mm ON mm.call_sid = cd.call_sid
                LEFT JOIN convoxccs_campaigns c ON c.campaign_id = COALESCE(cd.campaign_id, mm.campaign_id)
                LEFT JOIN convoxccs_mobile_lists ml ON ml.list_id = mm.list_id
                {where_clause}
            """

            recording_select = self._get_recording_select_sql()

            data_sql = text(
                f"""
                SELECT
                    cd.call_sid,
                    COALESCE(cd.campaign_id, mm.campaign_id) AS campaign_id,
                    c.campaign_name,
                    mm.list_id,
                    ml.list_name,
                    cd.call_type,
                    cd.from_number,
                    cd.to_number,
                    cd.status_callback_url,
                    cd.websocket_url,
                    cd.call_status,
                    cd.hangup_cause,
                    cd.call_start,
                    cd.call_answer,
                    cd.call_end,
                    cd.ringing_duration,
                    cd.answer_duration,
                    cd.total_duration,
                    CASE
                        WHEN cd.call_answer IS NOT NULL OR COALESCE(cd.answer_duration, 0) > 0
                        THEN CEILING(GREATEST(COALESCE(cd.answer_duration, 0), 1) / 60)
                        ELSE 0
                    END AS billed_minutes,
                    cd.created_datetime,
                    cd.custom_fields,
                    JSON_UNQUOTE(JSON_EXTRACT(cd.custom_fields, '$.audio_quality')) AS audio_quality,
                    JSON_UNQUOTE(JSON_EXTRACT(cd.custom_fields, '$.audio_quality_reason')) AS audio_quality_reason,
                    JSON_UNQUOTE(JSON_EXTRACT(cd.custom_fields, '$.audio_quality_label')) AS audio_quality_label,
                    {_MEDIA_MODE_SELECT.strip()},
                    {recording_select}
                {base_from}
                ORDER BY cd.created_datetime DESC
                LIMIT :limit OFFSET :offset
                """
            )

            count_sql = text(
                f"""
                SELECT
                    COUNT(*) AS total,
                    COALESCE(SUM(
                        CASE
                            WHEN cd.call_answer IS NOT NULL OR COALESCE(cd.answer_duration, 0) > 0
                            THEN CEILING(GREATEST(COALESCE(cd.answer_duration, 0), 1) / 60)
                            ELSE 0
                        END
                    ), 0) AS billed_minutes,
                    COALESCE(SUM(
                        CASE
                            WHEN UPPER(COALESCE(cd.call_type, '')) = 'OUTBOUND' THEN 1
                            ELSE 0
                        END
                    ), 0) AS outbound_count,
                    COALESCE(SUM(
                        CASE
                            WHEN UPPER(COALESCE(cd.call_type, '')) IN ('INCOMING', 'INBOUND') THEN 1
                            ELSE 0
                        END
                    ), 0) AS inbound_count,
                    COALESCE(SUM(
                        CASE
                            WHEN LOWER(REPLACE(REPLACE(COALESCE(cd.hangup_cause, ''), '-', '_'), ' ', '_')) IN (
                                'caller_disconnected', 'customer_disconnected', 'caller', 'caller_hungup', 'user_hangup',
                                'bot_requested_stop', 'bot_disconnected', 'bot', 'agent_stopped', 'bot_stop',
                                'agent_disconnected', 'agent', 'agent_hungup',
                                'switched_off', 'subscriber_absent', 'user_not_registered',
                                'user_busy', 'busy', 'no_user_response'
                            ) THEN 0
                            WHEN LOWER(REPLACE(REPLACE(COALESCE(cd.call_status, ''), '-', '_'), ' ', '_')) IN ('connected', 'answered', 'success')
                                OR (
                                    LOWER(REPLACE(REPLACE(COALESCE(cd.call_status, ''), '-', '_'), ' ', '_')) = 'completed'
                                    AND (cd.call_answer IS NOT NULL OR COALESCE(cd.answer_duration, 0) > 0)
                                )
                            THEN 1 ELSE 0
                        END
                    ), 0) AS completed_count,
                    COALESCE(SUM(
                        CASE
                            WHEN LOWER(REPLACE(REPLACE(COALESCE(cd.call_status, ''), '-', '_'), ' ', '_')) IN (
                                'failed', 'error', 'busy', 'no_answer', 'noanswer', 'not_connected', 'notconnected', 'cancelled', 'canceled'
                            ) THEN 1
                            WHEN LOWER(REPLACE(REPLACE(COALESCE(cd.hangup_cause, ''), '-', '_'), ' ', '_')) IN (
                                'user_busy', 'busy', 'no_user_response', 'switched_off', 'subscriber_absent', 'user_not_registered'
                            ) THEN 1
                            WHEN LOWER(REPLACE(REPLACE(COALESCE(cd.call_status, ''), '-', '_'), ' ', '_')) = 'completed'
                                AND cd.call_answer IS NULL
                                AND COALESCE(cd.answer_duration, 0) = 0
                            THEN 1
                            ELSE 0
                        END
                    ), 0) AS unsuccessful_count,
                    AVG(cd.total_duration) AS avg_duration_seconds
                {base_from}
                """
            )

            query_params = dict(params)
            query_params["limit"] = size
            query_params["offset"] = offset

            with self.engine.connect() as conn:
                rows = conn.execute(data_sql, query_params).fetchall()
                total_row = conn.execute(count_sql, params).fetchone()

            total = int((total_row._mapping["total"] if total_row else 0) or 0)
            billed_minutes = int((total_row._mapping["billed_minutes"] if total_row else 0) or 0)
            outbound_count = int((total_row._mapping["outbound_count"] if total_row else 0) or 0)
            inbound_count = int((total_row._mapping["inbound_count"] if total_row else 0) or 0)
            completed_count = int((total_row._mapping["completed_count"] if total_row else 0) or 0)
            unsuccessful_count = int((total_row._mapping["unsuccessful_count"] if total_row else 0) or 0)
            avg_raw = total_row._mapping["avg_duration_seconds"] if total_row else None
            avg_duration_seconds = None if avg_raw is None else float(avg_raw)
            results: List[Dict[str, Any]] = []
            for row in rows:
                item = dict(row._mapping)
                for key in ("call_start", "call_answer", "call_end", "created_datetime"):
                    value = item.get(key)
                    if value is not None:
                        item[key] = to_utc_iso(value)
                if item.get("billed_minutes") is not None:
                    item["billed_minutes"] = int(item["billed_minutes"])
                results.append(item)

            return (
                results,
                total,
                billed_minutes,
                outbound_count,
                inbound_count,
                completed_count,
                unsuccessful_count,
                avg_duration_seconds,
            )
        except Exception as e:
            logger.error(f"Error fetching call history: {e}", exc_info=True)
            return [], 0, 0, 0, 0, 0, 0, None

    def _has_column(self, column_name: str) -> bool:
        cache_attr = None
        if column_name == "tenant_id":
            cache_attr = "_has_tenant_id"
        elif column_name == "user_id":
            cache_attr = "_has_user_id"

        if cache_attr and getattr(self, cache_attr) is not None:
            return bool(getattr(self, cache_attr))

        probe_sql = text(
            """
            SELECT COUNT(*) AS cnt
            FROM information_schema.columns
            WHERE table_schema = DATABASE()
              AND table_name = 'convoxccs_call_details'
              AND column_name = :column_name
            """
        )
        try:
            with self.engine.connect() as conn:
                row = conn.execute(probe_sql, {"column_name": column_name}).fetchone()
            exists = bool((row._mapping.get("cnt") if row else 0) or 0)
        except Exception as e:
            logger.warning(f"Could not inspect call_details column {column_name}: {e}")
            exists = False

        if cache_attr:
            setattr(self, cache_attr, exists)
        return exists

    def _get_recording_select_sql(self) -> str:
        if self._recording_column:
            return f"cd.{self._recording_column} AS recording_url"

        candidates = ["recording_url", "recording_file_url", "recording_path", "recording_file", "call_recording"]
        probe_sql = text(
            """
            SELECT column_name
            FROM information_schema.columns
            WHERE table_schema = DATABASE()
              AND table_name = 'convoxccs_call_details'
              AND column_name IN ('recording_url', 'recording_file_url', 'recording_path', 'recording_file', 'call_recording')
            """
        )
        try:
            with self.engine.connect() as conn:
                rows = conn.execute(probe_sql).fetchall()
            found = {row._mapping["column_name"] for row in rows}
            for name in candidates:
                if name in found:
                    self._recording_column = name
                    return f"cd.{name} AS recording_url"
        except Exception as e:
            logger.warning(f"Could not inspect call_details recording column: {e}")

        return "NULL AS recording_url"

    def stream_call_history_rows(
        self,
        start_date: Optional[str] = None,
        end_date: Optional[str] = None,
        campaign_id: Optional[int] = None,
        list_id: Optional[int] = None,
        mobile_number: Optional[str] = None,
        call_sid: Optional[str] = None,
        tenant_id: Optional[str] = None,
        call_type: Optional[str] = None,
        website_call: Optional[bool] = None,
        did_number: Optional[str] = None,
        time_zone: Optional[str] = None,
        media_mode: Optional[str] = None,
        batch_size: int = 1000,
    ) -> Iterator[Dict[str, Any]]:
        """
        Stream call history rows from DB in batches.
        Intended for large report exports where loading all rows in memory is unsafe.
        """
        try:
            if tenant_id is None or not tenant_id:
                return

            batch_size = max(100, min(5000, int(batch_size or 1000)))

            where_parts = []
            params: Dict[str, Any] = {}

            start_dt, end_dt = local_day_bounds_utc(start_date, end_date, time_zone)
            if start_dt is not None:
                where_parts.append("COALESCE(cd.call_start, cd.created_datetime) >= :start_dt")
                params["start_dt"] = start_dt
            if end_dt is not None:
                where_parts.append("COALESCE(cd.call_start, cd.created_datetime) < :end_dt")
                params["end_dt"] = end_dt

            if campaign_id is not None:
                where_parts.append("COALESCE(cd.campaign_id, mm.campaign_id) = :campaign_id")
                params["campaign_id"] = int(campaign_id)

            if list_id is not None:
                where_parts.append("mm.list_id = :list_id")
                params["list_id"] = int(list_id)

            if mobile_number:
                where_parts.append("(cd.to_number LIKE :mobile_like OR cd.from_number LIKE :mobile_like)")
                params["mobile_like"] = f"%{mobile_number.strip()}%"

            if call_sid:
                where_parts.append("cd.call_sid LIKE :call_sid_like")
                params["call_sid_like"] = f"%{call_sid.strip()}%"

            call_types = _normalize_call_type_filter(call_type)
            if call_types:
                placeholders = ", ".join(f":call_type_{i}" for i in range(len(call_types)))
                where_parts.append(f"UPPER(cd.call_type) IN ({placeholders})")
                for i, value in enumerate(call_types):
                    params[f"call_type_{i}"] = value

            if website_call is True:
                where_parts.append("cd.website_call = 1")

            _append_media_mode_filter(where_parts, params, media_mode)

            did_value_stream = str(did_number or "").strip()
            if did_value_stream:
                where_parts.append(
                    """(
                        (UPPER(COALESCE(cd.call_type, '')) = 'OUTBOUND' AND (cd.from_number = :did_number OR cd.from_number LIKE :did_like))
                        OR (
                            UPPER(COALESCE(cd.call_type, '')) IN ('INCOMING', 'INBOUND')
                            AND (cd.to_number = :did_number OR cd.to_number LIKE :did_like)
                        )
                    )"""
                )
                params["did_number"] = did_value_stream
                params["did_like"] = f"%{did_value_stream}%"

            if tenant_id:
                # Strict tenant isolation:
                # - row tenant_id match
                # - NULL row + campaign tenant
                # - custom_fields.tenant_id
                # - orphan NULL/unknown/'' rows only if from/to DID belongs to this tenant's trunk
                # (never expose all unknown INCOMING to every tenant)
                where_parts.append(
                    """(
                        cd.tenant_id = :tenant_id
                        OR (cd.tenant_id IS NULL AND c.tenant_id = :tenant_id)
                        OR (
                            cd.custom_fields IS NOT NULL
                            AND JSON_UNQUOTE(JSON_EXTRACT(cd.custom_fields, '$.tenant_id')) = :tenant_id
                        )
                        OR (
                            (
                                cd.tenant_id IS NULL
                                OR TRIM(cd.tenant_id) = ''
                                OR LOWER(TRIM(cd.tenant_id)) = 'unknown'
                            )
                            AND EXISTS (
                                SELECT 1
                                FROM convoxccs_trunks t
                                WHERE t.tenant_id = :tenant_id
                                  AND t.did_numbers IS NOT NULL
                                  AND t.did_numbers != ''
                                  AND (
                                    JSON_CONTAINS(
                                        CAST(t.did_numbers AS JSON),
                                        JSON_QUOTE(CAST(cd.from_number AS CHAR))
                                    )
                                    OR JSON_CONTAINS(
                                        CAST(t.did_numbers AS JSON),
                                        JSON_QUOTE(CAST(cd.to_number AS CHAR))
                                    )
                                  )
                            )
                        )
                    )"""
                )
                params["tenant_id"] = tenant_id

            where_clause = f"WHERE {' AND '.join(where_parts)}" if where_parts else ""
            recording_select = self._get_recording_select_sql()

            sql = text(
                f"""
                SELECT
                    cd.call_sid,
                    COALESCE(cd.campaign_id, mm.campaign_id) AS campaign_id,
                    c.campaign_name,
                    mm.list_id,
                    ml.list_name,
                    cd.call_type,
                    cd.from_number,
                    cd.to_number,
                    cd.status_callback_url,
                    cd.websocket_url,
                    cd.call_status,
                    cd.hangup_cause,
                    cd.call_start,
                    cd.call_answer,
                    cd.call_end,
                    cd.ringing_duration,
                    cd.answer_duration,
                    cd.total_duration,
                    cd.created_datetime,
                    cd.custom_fields,
                    JSON_UNQUOTE(JSON_EXTRACT(cd.custom_fields, '$.audio_quality')) AS audio_quality,
                    JSON_UNQUOTE(JSON_EXTRACT(cd.custom_fields, '$.audio_quality_reason')) AS audio_quality_reason,
                    JSON_UNQUOTE(JSON_EXTRACT(cd.custom_fields, '$.audio_quality_label')) AS audio_quality_label,
                    {_MEDIA_MODE_SELECT.strip()},
                    {recording_select}
                FROM convoxccs_call_details cd
                LEFT JOIN (
                    SELECT call_sid, MAX(list_id) AS list_id, MAX(campaign_id) AS campaign_id
                    FROM convoxccs_mobile_numbers GROUP BY call_sid
                ) mm ON mm.call_sid = cd.call_sid
                LEFT JOIN convoxccs_campaigns c ON c.campaign_id = COALESCE(cd.campaign_id, mm.campaign_id)
                LEFT JOIN convoxccs_mobile_lists ml ON ml.list_id = mm.list_id
                {where_clause}
                ORDER BY cd.created_datetime DESC
                """
            )

            with self.engine.connect() as conn:
                result = conn.execution_options(stream_results=True).execute(sql, params)
                while True:
                    chunk = result.fetchmany(batch_size)
                    if not chunk:
                        break
                    for row in chunk:
                        item = dict(row._mapping)
                        for key in ("call_start", "call_answer", "call_end", "created_datetime"):
                            value = item.get(key)
                            if value is not None:
                                item[key] = to_utc_iso(value)
                        yield item
        except Exception as e:
            logger.error(f"Error streaming call history: {e}", exc_info=True)
            return
