"""Apply schema changes from sql_dump_august.sql (idempotent)."""

import logging

from sqlalchemy import text

from repositories.query_builder import get_sqlalchemy_engine
from repositories.tenant_scope import table_has_column

logger = logging.getLogger(__name__)

_AUGUST_DDL = (
    "ALTER TABLE convoxccs_call_details "
    "ADD COLUMN website_call TINYINT(1) NOT NULL DEFAULT 0",
    "ALTER TABLE convoxccs_live_calls "
    "ADD COLUMN website_call TINYINT(1) NOT NULL DEFAULT 0",
    "ALTER TABLE convoxccs_mobile_numbers "
    "ADD COLUMN did_exhausted_at DATETIME DEFAULT NULL",
    "ALTER TABLE convoxccs_mobile_numbers "
    "ADD INDEX idx_mobile_numbers_did_exhausted (campaign_id, did_exhausted_at, status)",
    "ALTER TABLE convoxccs_trunks "
    "ADD COLUMN queue_timeout_seconds INT DEFAULT 180",
    "ALTER TABLE convoxccs_trunks "
    "ADD COLUMN waiting_ivr_path TEXT DEFAULT NULL",
    "ALTER TABLE convoxccs_trunks "
    "ADD COLUMN timeout_ivr_path TEXT DEFAULT NULL",
    "ALTER TABLE convoxccs_vendor_configuration "
    "ADD COLUMN callback_enabled TINYINT(1) NOT NULL DEFAULT 0",
)


def ensure_august_schema() -> None:
    """Best-effort DDL aligned with sql_dump_august.sql (idempotent)."""
    engine = get_sqlalchemy_engine()
    for statement in _AUGUST_DDL:
        try:
            with engine.begin() as conn:
                conn.execute(text(statement))
        except Exception as exc:
            message = str(exc).lower()
            if "duplicate column" in message or "duplicate key name" in message or "already exists" in message:
                continue
            logger.debug("August schema statement skipped: %s (%s)", statement, exc)
    table_has_column.cache_clear()
