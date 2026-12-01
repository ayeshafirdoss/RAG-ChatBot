"""Pure list schedule helpers (no I/O)."""

from __future__ import annotations

from datetime import datetime, time as dt_time, timedelta
from typing import Any, Dict, Optional

try:
    import pytz
except ImportError:  # pragma: no cover
    pytz = None  # type: ignore

# List schedules are entered as IST wall-clock times in the UI.
_LIST_SCHEDULE_TIME_SQL = "TIME(CONVERT_TZ(UTC_TIMESTAMP(), '+00:00', '+05:30'))"


def _india_now_time() -> dt_time:
    if pytz is not None:
        return datetime.now(pytz.timezone("Asia/Kolkata")).time().replace(microsecond=0)
    return datetime.now().time().replace(microsecond=0)


def list_dialable_sql(mn_alias: str = "mn", ml_alias: str = "ml") -> str:
    """SQL fragment: number is dialable based on linked list schedule (IST wall clock)."""
    now_sql = _LIST_SCHEDULE_TIME_SQL
    return f"""
(
  {mn_alias}.list_id IS NULL
  OR (
    {ml_alias}.is_active = 1
    AND (
      ({ml_alias}.start_time IS NULL AND {ml_alias}.end_time IS NULL)
      OR (
        {ml_alias}.start_time IS NOT NULL AND {ml_alias}.end_time IS NOT NULL
        AND {ml_alias}.start_time <= {ml_alias}.end_time
        AND {now_sql} BETWEEN {ml_alias}.start_time AND {ml_alias}.end_time
      )
      OR (
        {ml_alias}.start_time IS NOT NULL AND {ml_alias}.end_time IS NOT NULL
        AND {ml_alias}.start_time > {ml_alias}.end_time
        AND ({now_sql} >= {ml_alias}.start_time OR {now_sql} <= {ml_alias}.end_time)
      )
      OR (
        {ml_alias}.start_time IS NOT NULL AND {ml_alias}.end_time IS NULL
        AND {now_sql} >= {ml_alias}.start_time
      )
      OR (
        {ml_alias}.start_time IS NULL AND {ml_alias}.end_time IS NOT NULL
        AND {now_sql} <= {ml_alias}.end_time
      )
    )
  )
)
"""


def _coerce_time(value: Any) -> Optional[dt_time]:
    if value is None:
        return None
    if isinstance(value, dt_time):
        return value.replace(tzinfo=None)
    if isinstance(value, timedelta):
        total = int(value.total_seconds()) % 86400
        hours, rem = divmod(total, 3600)
        minutes, seconds = divmod(rem, 60)
        return dt_time(hours, minutes, seconds)
    if isinstance(value, str):
        raw = value.strip()
        if not raw:
            return None
        for fmt in ("%H:%M:%S", "%H:%M"):
            try:
                return datetime.strptime(raw, fmt).time()
            except ValueError:
                continue
    return None


def is_within_schedule(
    start_time: Any,
    end_time: Any,
    *,
    now: Optional[dt_time] = None,
) -> bool:
    """Return True when `now` falls inside the list window (handles midnight crossover)."""
    start = _coerce_time(start_time)
    end = _coerce_time(end_time)
    current = now or _india_now_time()

    if start is None and end is None:
        return True
    if start is None:
        return current <= end  # type: ignore[operator]
    if end is None:
        return current >= start
    if start <= end:
        return start <= current <= end
    return current >= start or current <= end


def is_list_row_dialable(list_row: Optional[Dict[str, Any]], *, now: Optional[dt_time] = None) -> bool:
    if not list_row:
        return True
    if not int(list_row.get("is_active") or 0):
        return False
    return is_within_schedule(list_row.get("start_time"), list_row.get("end_time"), now=now)
