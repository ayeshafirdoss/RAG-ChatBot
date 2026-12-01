import logging
from functools import lru_cache
from typing import Dict, Optional, Tuple

from sqlalchemy import text

from repositories.query_builder import get_sqlalchemy_engine

logger = logging.getLogger(__name__)

TENANT_COLUMN = "tenant_id"

TENANT_TABLES = (
    "convoxccs_campaigns",
    "convoxccs_vendor_configuration",
    "convoxccs_trunks",
    "convoxccs_mobile_lists",
    "convoxccs_crm_details",
    "convoxccs_client_details",
    "convoxccs_call_details",
    "convoxccs_live_calls",
)

_DDL_STATEMENTS = (
    "ALTER TABLE convoxccs_campaigns ADD COLUMN tenant_id VARCHAR(128) NULL",
    "ALTER TABLE convoxccs_campaigns ADD INDEX idx_campaigns_tenant_id (tenant_id)",
    "ALTER TABLE convoxccs_vendor_configuration ADD COLUMN tenant_id VARCHAR(128) NULL",
    "ALTER TABLE convoxccs_vendor_configuration ADD INDEX idx_vendor_tenant_id (tenant_id)",
    "ALTER TABLE convoxccs_trunks ADD COLUMN tenant_id VARCHAR(128) NULL",
    "ALTER TABLE convoxccs_trunks ADD INDEX idx_trunks_tenant_id (tenant_id)",
    "ALTER TABLE convoxccs_mobile_lists ADD COLUMN tenant_id VARCHAR(128) NULL",
    "ALTER TABLE convoxccs_mobile_lists ADD INDEX idx_mobile_lists_tenant_id (tenant_id)",
    "ALTER TABLE convoxccs_crm_details ADD COLUMN tenant_id VARCHAR(128) NULL",
    "ALTER TABLE convoxccs_crm_details ADD INDEX idx_crm_details_tenant_id (tenant_id)",
    "ALTER TABLE convoxccs_client_details ADD COLUMN tenant_id VARCHAR(128) NULL",
    "ALTER TABLE convoxccs_client_details ADD INDEX idx_client_details_tenant_id (tenant_id)",
)


@lru_cache(maxsize=64)
def table_has_column(table_name: str, column_name: str = TENANT_COLUMN) -> bool:
    engine = get_sqlalchemy_engine()
    sql = text(
        """
        SELECT 1
        FROM information_schema.columns
        WHERE table_schema = DATABASE()
          AND table_name = :table_name
          AND column_name = :column_name
        LIMIT 1
        """
    )
    try:
        with engine.connect() as conn:
            row = conn.execute(
                sql,
                {"table_name": table_name, "column_name": column_name},
            ).fetchone()
        return row is not None
    except Exception as exc:
        logger.warning("Could not inspect column %s.%s: %s", table_name, column_name, exc)
        return False


def tenant_filter_clause(
    table_alias: str,
    table_name: str,
    param_name: str = "tenant_id",
) -> Tuple[str, bool]:
    """Return SQL fragment 'alias.tenant_id = :tenant_id' if column exists."""
    if table_has_column(table_name, TENANT_COLUMN):
        return f"{table_alias}.{TENANT_COLUMN} = :{param_name}", True
    return "", False


def ensure_tenant_schema() -> None:
    """Best-effort DDL for tenant_id columns (idempotent on MySQL/MariaDB)."""
    engine = get_sqlalchemy_engine()
    for statement in _DDL_STATEMENTS:
        try:
            with engine.begin() as conn:
                conn.execute(text(statement))
        except Exception as exc:
            message = str(exc).lower()
            if "duplicate column" in message or "duplicate key name" in message:
                continue
            logger.debug("Tenant schema statement skipped: %s (%s)", statement, exc)
    table_has_column.cache_clear()


def merge_tenant_values(values: Dict, tenant_id: Optional[str], table_name: str) -> Dict:
    merged = dict(values)
    if tenant_id and table_has_column(table_name, TENANT_COLUMN):
        merged[TENANT_COLUMN] = tenant_id
    return merged
