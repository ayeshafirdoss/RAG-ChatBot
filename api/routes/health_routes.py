"""
Health Check API Routes
Production-ready health monitoring endpoints
"""

import logging
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from services.redis_service import get_redis_service
from repositories.db_helper import get_connection_pool

logger = logging.getLogger(__name__)

router = APIRouter()
redis_service = get_redis_service()


@router.get("/health", tags=["Health"])
async def health_check():
    """
    Basic health check endpoint
    Returns 200 if service is running
    """
    return JSONResponse(
        status_code=200,
        content={
            "status": "ok",
            "service": "livekit-api"
        }
    )


@router.get("/health/detailed", tags=["Health"])
async def detailed_health_check():
    """
    Detailed health check including Redis and Database
    Production-ready monitoring endpoint
    """
    try:
        ok_redis = False
        ok_db = False
        try:
            ok_redis = bool(redis_service.ping())
        except Exception:
            ok_redis = False

        try:
            pool = get_connection_pool()
            if pool:
                conn = pool.get_connection(timeout=2.0)
                if conn:
                    try:
                        cur = conn.cursor()
                        cur.execute("SELECT 1")
                        cur.fetchone()
                        ok_db = True
                    finally:
                        pool.return_connection(conn)
        except Exception:
            ok_db = False

        status = "healthy" if (ok_redis and ok_db) else "degraded"
        status_code = 200 if status == "healthy" else 503
        
        return JSONResponse(
            status_code=status_code,
            content={
                "status": status,
                "redis": {"healthy": ok_redis},
                "database": {"healthy": ok_db},
            }
        )
    except Exception as e:
        logger.error(f"Error in health check: {e}", exc_info=True)
        return JSONResponse(
            status_code=503,
            content={
                "status": "error",
                "error": str(e)
            }
        )


@router.get("/health/dialer", tags=["Health"])
async def dialer_health_check(request: Request):
    """
    Dialer now runs via systemd as external services, so API can't report worker metrics.
    This endpoint reports basic dependencies only.
    """
    return await detailed_health_check()
