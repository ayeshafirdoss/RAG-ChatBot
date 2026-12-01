"""
SIP Integration SQLAlchemy Engine / QueryBuilder

This module is intentionally isolated from the primary DB engine so that SIP Integration
can use a separate MySQL database when configured.
"""

import logging
from typing import Optional
from urllib.parse import quote_plus

from sqlalchemy import create_engine
from sqlalchemy.engine import Engine
from sqlalchemy.pool import QueuePool

from utils.config import get_database_config, get_sip_database_config

logger = logging.getLogger(__name__)

_sip_sqlalchemy_engine: Optional[Engine] = None
_sip_engine_lock = None


def _get_lock():
    global _sip_engine_lock
    if _sip_engine_lock is None:
        import threading
        _sip_engine_lock = threading.Lock()
    return _sip_engine_lock


def get_sip_sqlalchemy_engine() -> Engine:
    """
    Get or create a SQLAlchemy engine for the SIP Integration database.

    If sip_database is not configured, fall back to the primary database config.
    """
    global _sip_sqlalchemy_engine

    with _get_lock():
        if _sip_sqlalchemy_engine is not None:
            return _sip_sqlalchemy_engine

        sip_db = get_sip_database_config() or {}
        base_db = get_database_config() or {}
        db_config = sip_db if sip_db.get("database") else base_db

        user = db_config.get("user", "root")
        password = quote_plus(str(db_config.get("password", "")))
        host = db_config.get("host", "localhost")
        port = db_config.get("port", 3306)
        database = db_config.get("database", "convoxcces_atp")
        charset = db_config.get("charset", "utf8mb4")

        connection_string = (
            f"mysql+pymysql://{user}:{password}@{host}:{port}/{database}?charset={charset}"
        )

        _sip_sqlalchemy_engine = create_engine(
            connection_string,
            poolclass=QueuePool,
            pool_size=db_config.get("pool_min_size", 5),
            max_overflow=db_config.get("pool_max_size", 30) - db_config.get("pool_min_size", 5),
            pool_pre_ping=True,
            echo=False,
        )
        logger.info("SIP SQLAlchemy engine created (db=%s)", database)
        return _sip_sqlalchemy_engine


# Optional helper mirroring repositories.query_builder.get_query_builder().
_sip_query_builder = None


def get_sip_query_builder():
    """
    Return a QueryBuilder instance bound to the SIP DB engine.
    Uses the existing QueryBuilder class from repositories.query_builder.
    """
    global _sip_query_builder
    if _sip_query_builder is not None:
        return _sip_query_builder
    from repositories.query_builder import QueryBuilder  # local import to avoid cycles

    qb = QueryBuilder()
    qb.engine = get_sip_sqlalchemy_engine()
    _sip_query_builder = qb
    return _sip_query_builder

