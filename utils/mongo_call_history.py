"""
Optional MongoDB mirror for historical call_details.

Controlled by config `mongo_db_insertion` (true/yes → write, false/no → skip).
SQL remains the primary path; Mongo failures never raise to callers.
"""

from __future__ import annotations

import logging
import os
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Dict, Optional

logger = logging.getLogger(__name__)

_mongo_client = None


def _truthy(raw: Any, default: bool = False) -> bool:
    if raw is None:
        return default
    if isinstance(raw, bool):
        return raw
    return str(raw).strip().lower() in {"1", "true", "yes", "y", "on"}


def is_mongo_db_insertion_enabled() -> bool:
    try:
        from utils.config import is_mongo_db_insertion_enabled as _cfg_enabled

        return bool(_cfg_enabled())
    except Exception:
        for key in ("MONGO_DB_INSERTION", "mongo_db_insertion"):
            raw = os.environ.get(key)
            if raw is not None and str(raw).strip() != "":
                return _truthy(raw, False)
        return False


def _mongo_settings() -> Dict[str, str]:
    try:
        from utils.config import get_mongo_config

        cfg = get_mongo_config() or {}
        return {
            "uri": str(cfg.get("uri") or "").strip(),
            "database": str(cfg.get("database") or "call_management_historical").strip(),
            "collection_prefix": str(
                cfg.get("collection_prefix") or "convoxccs_call_details"
            ).strip(),
        }
    except Exception:
        return {
            "uri": (os.environ.get("MONGO_URI") or "").strip(),
            "database": (os.environ.get("MONGO_DB_NAME") or "call_management_historical").strip(),
            "collection_prefix": (
                os.environ.get("MONGO_COLLECTION_PREFIX") or "convoxccs_call_details"
            ).strip(),
        }


def _get_client():
    global _mongo_client
    if _mongo_client is not None:
        return _mongo_client
    from pymongo import MongoClient

    settings = _mongo_settings()
    _mongo_client = MongoClient(
        settings["uri"],
        serverSelectionTimeoutMS=int(os.environ.get("MONGO_SERVER_SELECTION_MS", "3000")),
        connectTimeoutMS=int(os.environ.get("MONGO_CONNECT_MS", "3000")),
    )
    return _mongo_client


def _yearmonth_from_row(row: Dict[str, Any]) -> str:
    for key in ("created_datetime", "call_start", "call_end", "modified_datetime"):
        val = row.get(key)
        if isinstance(val, datetime):
            return val.strftime("%Y%m")
        if isinstance(val, date):
            return val.strftime("%Y%m")
        if isinstance(val, str) and val.strip():
            try:
                return datetime.fromisoformat(val.replace("Z", "+00:00")).strftime("%Y%m")
            except Exception:
                pass
    return datetime.utcnow().strftime("%Y%m")


def _sanitize_doc(row: Dict[str, Any]) -> Dict[str, Any]:
    doc: Dict[str, Any] = {}
    for key, value in (row or {}).items():
        if isinstance(value, Decimal):
            doc[key] = float(value)
        elif isinstance(value, bytes):
            try:
                doc[key] = value.decode("utf-8", errors="replace")
            except Exception:
                doc[key] = str(value)
        else:
            doc[key] = value
    return doc


def upsert_call_details_doc(row: Dict[str, Any]) -> bool:
    """
    Upsert one historical call_details document into MongoDB.
    Collection: {collection_prefix}_{YYYYMM}  (e.g. convoxccs_call_details_202608)
    Document _id: call_sid
    """
    if not is_mongo_db_insertion_enabled():
        return False
    if not row or not isinstance(row, dict):
        return False

    call_sid = row.get("call_sid")
    if not call_sid:
        logger.warning("Mongo call_details skip: missing call_sid")
        return False

    try:
        from pymongo import MongoClient  # noqa: F401 — import check
    except ImportError:
        logger.error(
            "mongo_db_insertion is enabled but pymongo is not installed; "
            "run: pip install pymongo"
        )
        return False

    try:
        settings = _mongo_settings()
        ym = _yearmonth_from_row(row)
        collection_name = f"{settings['collection_prefix']}_{ym}"
        doc = _sanitize_doc(row)
        doc["_id"] = str(call_sid)
        doc["_synced_at"] = datetime.utcnow()
        doc["_source_table"] = "convoxccs_call_details"

        client = _get_client()
        coll = client[settings["database"]][collection_name]
        coll.replace_one({"_id": doc["_id"]}, doc, upsert=True)
        logger.info(
            "Mongo call_details upsert ok call_sid=%s db=%s collection=%s",
            call_sid,
            settings["database"],
            collection_name,
        )
        return True
    except Exception as e:
        logger.error(
            "Mongo call_details upsert failed call_sid=%s: %s",
            call_sid,
            e,
            exc_info=True,
        )
        return False


def upsert_call_details_from_mysql_row(
    *,
    call_sid: str,
    fetch_row_callable,
) -> bool:
    """
    fetch_row_callable(call_sid) -> dict|None  (caller provides SQL load).
    """
    if not is_mongo_db_insertion_enabled():
        return False
    try:
        row = fetch_row_callable(call_sid)
        if not row:
            logger.debug("Mongo call_details skip: no SQL row for call_sid=%s", call_sid)
            return False
        return upsert_call_details_doc(row)
    except Exception as e:
        logger.error(
            "Mongo call_details sync failed call_sid=%s: %s",
            call_sid,
            e,
            exc_info=True,
        )
        return False
