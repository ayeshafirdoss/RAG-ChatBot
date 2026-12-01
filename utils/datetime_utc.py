"""UTC datetime helpers for DB storage and API serialization."""

from datetime import datetime, timedelta, timezone
from typing import Any, Optional, Tuple
from zoneinfo import ZoneInfo


def utc_now() -> datetime:
    """Naive UTC now for DATETIME columns (MySQL strips tzinfo)."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _as_naive(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value
    return value.astimezone(timezone.utc).replace(tzinfo=None)


def elapsed_seconds(start: datetime, end: datetime, created: Optional[datetime] = None) -> int:
    """Seconds between two stored datetimes.

    call_start is often naive UTC. call_end and created_datetime are often
    MySQL NOW(), which on this server is IST. Subtracting them raw adds
    5 hours 30 minutes to a short ring.
    """
    start = _as_naive(start)
    end = _as_naive(end)
    delta = int((end - start).total_seconds())
    if created is not None and delta > 3 * 3600:
        created_dt = _as_naive(created)
        created_delta = int((end - created_dt).total_seconds())
        adjusted = delta - 19800
        if (
            0 <= adjusted <= 3 * 3600
            and 0 <= created_delta <= 3 * 3600
            and abs(adjusted - created_delta) <= 180
        ):
            return max(0, adjusted)
    return max(0, delta)


def local_day_bounds_utc(
    start_date: Optional[str],
    end_date: Optional[str],
    time_zone: Optional[str] = None,
) -> Tuple[Optional[datetime], Optional[datetime]]:
    """Inclusive local calendar days as naive UTC bounds for DATETIME columns.

    The report shows call_start in the selected country timezone. A same-day
    filter must use that timezone, not the UTC calendar date stored in MySQL.
    """
    try:
        tz = ZoneInfo((time_zone or "").strip() or "Asia/Kolkata")
    except Exception:
        tz = ZoneInfo("Asia/Kolkata")

    start_dt = None
    end_dt = None
    if start_date:
        local_start = datetime.strptime(start_date, "%Y-%m-%d").replace(tzinfo=tz)
        start_dt = local_start.astimezone(timezone.utc).replace(tzinfo=None)
    if end_date:
        local_end = (datetime.strptime(end_date, "%Y-%m-%d") + timedelta(days=1)).replace(tzinfo=tz)
        end_dt = local_end.astimezone(timezone.utc).replace(tzinfo=None)
    return start_dt, end_dt


def to_utc_iso(value: Any) -> Optional[str]:
    """Serialize a datetime as UTC ISO-8601 with Z. Naive values are treated as UTC."""
    if value is None:
        return None
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        if text.endswith("Z") or _has_offset(text):
            return _ensure_z(text)
        try:
            parsed = datetime.fromisoformat(text.replace(" ", "T"))
        except ValueError:
            return text
        return to_utc_iso(parsed)
    if isinstance(value, datetime):
        if value.tzinfo is None:
            return value.isoformat() + "Z"
        return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
    if hasattr(value, "isoformat"):
        return to_utc_iso(value.isoformat())
    return str(value)


def _has_offset(text: str) -> bool:
    if len(text) < 6:
        return False
    tail = text[-6:]
    return tail[0] in "+-" and tail[3] == ":"


def _ensure_z(text: str) -> str:
    if text.endswith("Z"):
        return text
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00") if text.endswith("Z") else text)
        if parsed.tzinfo is None:
            return parsed.isoformat() + "Z"
        return parsed.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
    except ValueError:
        return text
