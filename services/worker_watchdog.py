"""
Worker Watchdog

Goal: reduce server load by only running heavy background loops when needed.

Policy (no functional change in dialing semantics):
- Dialer tick stays always-on (managed separately via systemd enable).
- Queue refiller runs only when there is at least one running campaign (campaigns.is_running=1).

This module is intended to be executed by a systemd oneshot service on a timer.
"""

import logging
import os
import subprocess
from utils.datetime_utc import utc_now

from sqlalchemy import bindparam, text

from repositories.db_helper import move_live_call_to_call_details, update_live_call
from repositories.query_builder import get_sqlalchemy_engine

logger = logging.getLogger(__name__)


REFILLER_UNIT = "livekit-queue-refiller.service"


def _systemctl_is_active(unit: str) -> bool:
    try:
        r = subprocess.run(
            ["systemctl", "is-active", unit],
            capture_output=True,
            text=True,
            timeout=5,
        )
        return r.returncode == 0 and (r.stdout or "").strip() == "active"
    except Exception:
        return False


def _systemctl_start(unit: str):
    subprocess.run(["systemctl", "start", unit], check=False, timeout=10)


def _systemctl_stop(unit: str):
    subprocess.run(["systemctl", "stop", unit], check=False, timeout=10)


def _has_running_campaigns(conn) -> bool:
    row = conn.execute(
        text("SELECT 1 FROM convoxccs_campaigns WHERE is_running = 1 LIMIT 1")
    ).fetchone()
    return bool(row)


def _get_int_env(name: str, default: int) -> int:
    raw = os.environ.get(name, str(default))
    try:
        return int(raw)
    except Exception:
        return default


def _fetch_stale_live_calls(
    conn,
    queued_ttl: int,
    initiated_ttl: int,
    ringing_ttl: int,
    failed_ttl: int,
    disconnected_ttl: int,
    completed_ttl: int,
    max_rows: int,
):
    sql = text(
        """
        SELECT
            call_sid,
            call_status,
            TIMESTAMPDIFF(
                SECOND,
                COALESCE(modified_datetime, call_start, created_datetime),
                UTC_TIMESTAMP()
            ) AS age_seconds
        FROM convoxccs_live_calls WHERE
            (call_status = 'queued' AND TIMESTAMPDIFF(SECOND, COALESCE(modified_datetime, call_start, created_datetime), UTC_TIMESTAMP()) >= :queued_ttl)
            OR
            (call_status = 'initiated' AND TIMESTAMPDIFF(SECOND, COALESCE(modified_datetime, call_start, created_datetime), UTC_TIMESTAMP()) >= :initiated_ttl)
            OR
            (call_status = 'ringing' AND TIMESTAMPDIFF(SECOND, COALESCE(modified_datetime, call_start, created_datetime), UTC_TIMESTAMP()) >= :ringing_ttl)
            OR
            (call_status = 'failed' AND TIMESTAMPDIFF(SECOND, COALESCE(modified_datetime, call_start, created_datetime), UTC_TIMESTAMP()) >= :failed_ttl)
            OR
            (call_status = 'disconnected' AND TIMESTAMPDIFF(SECOND, COALESCE(modified_datetime, call_start, created_datetime), UTC_TIMESTAMP()) >= :disconnected_ttl)
            OR
            (call_status = 'completed' AND TIMESTAMPDIFF(SECOND, COALESCE(modified_datetime, call_start, created_datetime), UTC_TIMESTAMP()) >= :completed_ttl)
        ORDER BY created_datetime ASC
        LIMIT :max_rows
        """
    )
    rows = conn.execute(
        sql,
        {
            "queued_ttl": int(queued_ttl),
            "initiated_ttl": int(initiated_ttl),
            "ringing_ttl": int(ringing_ttl),
            "failed_ttl": int(failed_ttl),
            "disconnected_ttl": int(disconnected_ttl),
            "completed_ttl": int(completed_ttl),
            "max_rows": int(max_rows),
        },
    ).fetchall()
    return [dict(r._mapping) for r in rows]


def _reconcile_stale_live_calls(conn) -> int:
    """
    Move stale live_calls rows to call_details so dashboard/campaign views do not
    keep hanging "dialing/ringing/failed" entries forever.
    """
    # Queued can wait behind CPS/admission; keep TTL generous vs initiated.
    queued_ttl = _get_int_env("WATCHDOG_QUEUED_TTL_SEC", 900)
    initiated_ttl = _get_int_env("WATCHDOG_INITIATED_TTL_SEC", 180)
    ringing_ttl = _get_int_env("WATCHDOG_RINGING_TTL_SEC", 300)
    failed_ttl = _get_int_env("WATCHDOG_FAILED_TTL_SEC", 30)
    disconnected_ttl = _get_int_env("WATCHDOG_DISCONNECTED_TTL_SEC", 30)
    completed_ttl = _get_int_env("WATCHDOG_COMPLETED_TTL_SEC", 30)
    max_rows = _get_int_env("WATCHDOG_STALE_MAX_ROWS", 200)

    stale = _fetch_stale_live_calls(
        conn,
        queued_ttl,
        initiated_ttl,
        ringing_ttl,
        failed_ttl,
        disconnected_ttl,
        completed_ttl,
        max_rows,
    )
    if not stale:
        return 0

    moved = 0
    for row in stale:
        call_sid = row.get("call_sid")
        status = str(row.get("call_status") or "").lower()
        age_seconds = int(row.get("age_seconds") or 0)
        if not call_sid:
            continue
        try:
            # Normalize stale in-progress statuses to failed before archival.
            if status in ("queued", "initiated", "ringing"):
                update_live_call(
                    call_sid,
                    call_status="failed",
                    hangup_cause=f"watchdog_timeout_{status}",
                )

            ok = move_live_call_to_call_details(
                call_sid=call_sid,
                call_end=utc_now(),
                total_duration=max(0, age_seconds),
            )
            if ok:
                moved += 1
        except Exception as e:
            logger.warning(f"watchdog: failed to reconcile stale call {call_sid}: {e}")

    if moved:
        logger.info(
            "watchdog: reconciled stale calls moved=%s initiated_ttl=%ss ringing_ttl=%ss failed_ttl=%ss disconnected_ttl=%ss completed_ttl=%ss",
            moved,
            initiated_ttl,
            ringing_ttl,
            failed_ttl,
            disconnected_ttl,
            completed_ttl,
        )
    return moved


def _fetch_stale_mobile_numbers(
    conn,
    processing_ttl: int,
    queued_ttl: int,
    max_rows: int,
):
    """
    Fetch stale mobile_numbers rows that are safe to recycle back to pending.

    Safety rule:
    - Never recycle rows linked to an active live_calls record
      (initiated/ringing/answered).
    """
    sql = text(
        """
        SELECT
            mn.id,
            mn.campaign_id,
            mn.status,
            mn.call_sid,
            TIMESTAMPDIFF(
                SECOND,
                COALESCE(mn.modified_datetime, mn.created_datetime),
                UTC_TIMESTAMP()
            ) AS age_seconds
        FROM convoxccs_mobile_numbers mn
        LEFT JOIN convoxccs_live_calls lc ON lc.call_sid = mn.call_sid
           AND lc.call_status IN ('initiated', 'ringing', 'answered')
        WHERE
            (
                (
                    mn.status = 'processing'
                    AND TIMESTAMPDIFF(SECOND, COALESCE(mn.modified_datetime, mn.created_datetime), UTC_TIMESTAMP()) >= :processing_ttl
                )
                OR
                (
                    mn.status = 'queued'
                    AND TIMESTAMPDIFF(SECOND, COALESCE(mn.modified_datetime, mn.created_datetime), UTC_TIMESTAMP()) >= :queued_ttl
                )
            )
            AND lc.call_sid IS NULL
        ORDER BY mn.modified_datetime ASC
        LIMIT :max_rows
        """
    )
    rows = conn.execute(
        sql,
        {
            "processing_ttl": int(processing_ttl),
            "queued_ttl": int(queued_ttl),
            "max_rows": int(max_rows),
        },
    ).fetchall()
    return [dict(r._mapping) for r in rows]


def _reconcile_stale_mobile_numbers(conn) -> int:
    """
    Recycle stale queued/processing mobile numbers back to pending so refiller can
    pick them again. This prevents permanent queue stalls.
    """
    processing_ttl = _get_int_env("WATCHDOG_PROCESSING_TTL_SEC", 180)
    queued_ttl = _get_int_env("WATCHDOG_QUEUED_TTL_SEC", 900)
    max_rows = _get_int_env("WATCHDOG_STALE_MOBILE_MAX_ROWS", 1000)

    stale_rows = _fetch_stale_mobile_numbers(
        conn=conn,
        processing_ttl=processing_ttl,
        queued_ttl=queued_ttl,
        max_rows=max_rows,
    )
    if not stale_rows:
        return 0

    ids = [int(r["id"]) for r in stale_rows if r.get("id") is not None]
    if not ids:
        return 0

    conn.execute(
        text(
            """
            UPDATE convoxccs_mobile_numbers
            SET status = 'pending',
                to_be_dialed = 1,
                call_sid = NULL,
                modified_datetime = UTC_TIMESTAMP()
            WHERE id IN :ids
            """
        ).bindparams(bindparam("ids", expanding=True)),
        {"ids": ids},
    )
    conn.commit()

    # Helpful operational visibility by status split.
    stale_processing = sum(1 for r in stale_rows if str(r.get("status")) == "processing")
    stale_queued = sum(1 for r in stale_rows if str(r.get("status")) == "queued")
    logger.info(
        "watchdog: recycled stale mobile_numbers total=%s processing=%s queued=%s processing_ttl=%ss queued_ttl=%ss",
        len(ids),
        stale_processing,
        stale_queued,
        processing_ttl,
        queued_ttl,
    )
    return len(ids)


def main():
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    )

    engine = get_sqlalchemy_engine()
    with engine.connect() as conn:
        try:
            campaigns_running = _has_running_campaigns(conn)
        except Exception as e:
            logger.error(f"DB check failed for campaigns.is_running: {e}", exc_info=True)
            campaigns_running = False

        try:
            _reconcile_stale_live_calls(conn)
        except Exception as e:
            logger.error(f"watchdog: stale-call reconcile failed: {e}", exc_info=True)

        try:
            _reconcile_stale_mobile_numbers(conn)
        except Exception as e:
            logger.error(f"watchdog: stale-mobile reconcile failed: {e}", exc_info=True)

        # Note: retry scheduling is handled by DialerTickService (DIALER_RETRY_MODE=mix),
        # so watchdog does not manage a separate retry scheduler service anymore.

    # Queue refiller control
    refiller_active = _systemctl_is_active(REFILLER_UNIT)
    if campaigns_running and not refiller_active:
        logger.info("watchdog: campaigns running -> starting queue refiller")
        _systemctl_start(REFILLER_UNIT)
    elif (not campaigns_running) and refiller_active:
        logger.info("watchdog: no running campaigns -> stopping queue refiller")
        _systemctl_stop(REFILLER_UNIT)


if __name__ == "__main__":
    main()
