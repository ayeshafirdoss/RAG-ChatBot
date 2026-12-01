# /var/www/html/livekit/services/voicebot_pricing.py
"""Voicebot rate lookup + call auth storage for CPASS billing."""
from __future__ import annotations

import json
import logging
import math
from typing import Any, Dict, Optional

import requests

from utils.config import load_config

logger = logging.getLogger(__name__)

DEFAULT_RATE = 2.0
RATE_TTL_SECONDS = 24 * 60 * 60
AUTH_TTL_SECONDS = 24 * 60 * 60


def _rate_key(tenant_id: str) -> str:
    return f"voicebot_pricing:{tenant_id}:rate"


def _pricing_cache_key(tenant_id: str) -> str:
    return f"voicebot_pricing:{tenant_id}"


def _auth_key(call_sid: str) -> str:
    return f"voicebot_call_auth:{call_sid}"


def store_call_auth(call_sid: str, auth_header: str) -> None:
    """Persist Authorization header for hangup-time wallet debit."""
    if not call_sid or not auth_header:
        return
    try:
        from services.redis_service import get_redis_service

        get_redis_service().client.setex(_auth_key(call_sid), AUTH_TTL_SECONDS, auth_header)
        logger.info(f"✅ Stored billing auth for call {call_sid}")
    except Exception as e:
        logger.warning(f"Failed to store billing auth for {call_sid}: {e}")


def get_call_auth(call_sid: str) -> Optional[str]:
    if not call_sid:
        return None
    try:
        from services.redis_service import get_redis_service

        value = get_redis_service().client.get(_auth_key(call_sid))
        if value is None:
            return None
        return value.decode() if isinstance(value, bytes) else str(value)
    except Exception as e:
        logger.warning(f"Failed to read billing auth for {call_sid}: {e}")
        return None


def clear_call_auth(call_sid: str) -> None:
    if not call_sid:
        return
    try:
        from services.redis_service import get_redis_service

        get_redis_service().client.delete(_auth_key(call_sid))
    except Exception:
        pass


def get_billing_auth_for_tenant(tenant_id: Optional[str]) -> Optional[str]:
    """
    Resolve Authorization header for hangup debit from user_token_store.
    Used by incoming calls (no request Authorization header available).
    """
    tid = str(tenant_id or "").strip()
    if not tid or tid.lower() == "unknown":
        return None

    def _fetch_with_conn(conn) -> Optional[str]:
        import pymysql

        cursor = conn.cursor(pymysql.cursors.DictCursor)
        try:
            cursor.execute(
                """
                SELECT access_token
                FROM convoxccs_user_token_store
                WHERE tenant_id = %s
                  AND access_token IS NOT NULL
                  AND access_token <> ''
                ORDER BY updated_at DESC, id DESC
                LIMIT 1
                """,
                (tid,),
            )
            row = cursor.fetchone()
        finally:
            try:
                cursor.close()
            except Exception:
                pass
        token = str((row or {}).get("access_token") or "").strip()
        if not token:
            return None
        return token if token.lower().startswith("bearer ") else f"Bearer {token}"

    # Prefer app connection pool (API / outbound path)
    try:
        from repositories.db_helper import get_db_connection, return_db_connection

        conn = get_db_connection()
        if conn:
            try:
                auth_header = _fetch_with_conn(conn)
            finally:
                return_db_connection(conn)
            if auth_header:
                logger.info(f"✅ Loaded billing auth from user_token_store for tenant={tid}")
                return auth_header
    except Exception as e:
        logger.debug(f"Pool auth lookup failed for tenant={tid}: {e}")

    # Fallback for Incoming agent workers (own pymysql connect)
    try:
        import os
        import pymysql

        try:
            from utils.config import apply_servers_to_environ, get_database_config, get_mysql_host

            apply_servers_to_environ()
            db = get_database_config() or {}
            mysql_host = get_mysql_host()
        except Exception:
            db = {}
            mysql_host = os.environ.get("CALL_DB_HOST") or os.environ.get("MYSQL_HOST") or "127.0.0.1"

        conn = pymysql.connect(
            host=db.get("host") or os.environ.get("CALL_DB_HOST") or mysql_host,
            port=int(db.get("port") or os.environ.get("CALL_DB_PORT", "3306")),
            user=db.get("user") or os.environ.get("CALL_DB_USER", "convox"),
            password=db.get("password") or os.environ.get("CALL_DB_PASSWORD", "convox"),
            database=db.get("database") or os.environ.get("CALL_DB_NAME", "convoxcces_atp"),
            charset=db.get("charset") or os.environ.get("CALL_DB_CHARSET", "utf8mb4"),
        )
        try:
            auth_header = _fetch_with_conn(conn)
        finally:
            conn.close()
        if auth_header:
            logger.info(f"✅ Loaded billing auth from user_token_store for tenant={tid}")
            return auth_header
        logger.warning(f"No billing access_token in user_token_store for tenant={tid}")
        return None
    except Exception as e:
        logger.warning(f"Failed to load billing auth for tenant={tid}: {e}")
        return None


def seconds_to_billable_minutes(duration_seconds: int) -> int:
    """Legacy helper: round-up minutes (kept for reporting/compat)."""
    try:
        seconds = int(duration_seconds or 0)
    except (TypeError, ValueError):
        return 0
    if seconds <= 0:
        return 0
    return max(1, math.ceil(seconds / 60.0))


def calculate_usage_bill(duration_seconds: int, rate_per_minute: float) -> float:
    """
    Bill from CPASS per-minute rate using actual call seconds.

      bill = (rate_per_minute / 60) * duration_seconds

    Example: rate=5.2, duration=30s → (5.2/60)*30 = 2.60
    """
    try:
        seconds = int(duration_seconds or 0)
    except (TypeError, ValueError):
        return 0.0
    if seconds <= 0:
        return 0.0
    try:
        rate = float(rate_per_minute)
    except (TypeError, ValueError):
        return 0.0
    if rate <= 0:
        return 0.0
    return round((rate / 60.0) * seconds, 2)


def extract_rate_from_pricing(
    payload: Any,
    service_type_id: Optional[int] = None,
    country_code: str = "IN",
) -> Optional[float]:
    """
    Extract per-minute rate from CPASS pricing-response JSON.

    Expected shape:
      {
        "status": true,
        "data": {
          "pricing": [
            {
              "country_code": "IN",
              "services": [
                {"service_type_id": 1, "service_type": "utility", "final_price": 5.2},
                ...
              ]
            }
          ]
        }
      }
    """
    if payload is None:
        return None

    if isinstance(payload, (int, float)):
        return float(payload)

    if isinstance(payload, str):
        try:
            return float(payload)
        except ValueError:
            return None

    if not isinstance(payload, dict):
        return None

    if service_type_id is None:
        try:
            service_type_id = int(
                load_config().get("cpass", {}).get("voicebot", {}).get("service_type_id", 1)
            )
        except Exception:
            service_type_id = 1

    # CPASS nested pricing list
    data = payload.get("data") if isinstance(payload.get("data"), dict) else payload
    pricing_list = data.get("pricing") if isinstance(data, dict) else None
    if isinstance(pricing_list, list) and pricing_list:
        preferred_country = (country_code or "IN").upper()

        def _pick_from_country(country_block: Dict[str, Any]) -> Optional[float]:
            services = country_block.get("services") or []
            if not isinstance(services, list):
                return None
            # Exact service_type_id match
            for svc in services:
                if not isinstance(svc, dict):
                    continue
                try:
                    if int(svc.get("service_type_id")) == int(service_type_id):
                        price = svc.get("final_price", svc.get("price", svc.get("rate")))
                        if price is not None:
                            return float(price)
                except (TypeError, ValueError):
                    continue
            # Fallback: first service with a price
            for svc in services:
                if not isinstance(svc, dict):
                    continue
                price = svc.get("final_price", svc.get("price", svc.get("rate")))
                if price is not None:
                    try:
                        return float(price)
                    except (TypeError, ValueError):
                        continue
            return None

        # Prefer configured/default country (IN)
        for block in pricing_list:
            if isinstance(block, dict) and str(block.get("country_code", "")).upper() == preferred_country:
                rate = _pick_from_country(block)
                if rate is not None:
                    return rate

        # Any country
        for block in pricing_list:
            if isinstance(block, dict):
                rate = _pick_from_country(block)
                if rate is not None:
                    return rate

    # Legacy / flat shapes
    candidate_keys = (
        "final_price",
        "rate_per_minute",
        "rate",
        "price_per_minute",
        "price",
        "amount",
        "unit_price",
        "per_minute",
    )
    for key in candidate_keys:
        if key in payload and payload[key] is not None:
            rate = extract_rate_from_pricing(payload[key], service_type_id, country_code)
            if rate is not None:
                return rate

    for nested_key in ("data", "pricing", "pricing_response", "result", "response", "services"):
        nested = payload.get(nested_key)
        if nested is None:
            continue
        if isinstance(nested, list) and nested:
            rate = extract_rate_from_pricing(nested[0], service_type_id, country_code)
            if rate is not None:
                return rate
        else:
            rate = extract_rate_from_pricing(nested, service_type_id, country_code)
            if rate is not None:
                return rate

    return None


def cache_voicebot_rate(tenant_id: str, rate: float, pricing_payload: Optional[Dict] = None) -> None:
    if not tenant_id:
        return
    try:
        from services.redis_service import get_redis_service

        client = get_redis_service().client
        client.setex(_rate_key(tenant_id), RATE_TTL_SECONDS, str(rate))
        if pricing_payload is not None:
            client.setex(
                _pricing_cache_key(tenant_id),
                RATE_TTL_SECONDS,
                json.dumps(pricing_payload),
            )
    except Exception as e:
        logger.warning(f"Failed to cache voicebot rate for {tenant_id}: {e}")


def get_cached_voicebot_rate(tenant_id: Optional[str]) -> Optional[float]:
    if not tenant_id:
        return None
    try:
        from services.redis_service import get_redis_service

        cached = get_redis_service().client.get(_rate_key(tenant_id))
        if cached is None:
            return None
        value = cached.decode() if isinstance(cached, bytes) else cached
        return float(value)
    except Exception as e:
        logger.warning(f"Redis rate lookup failed: {e}")
        return None


def fetch_pricing_from_cpass(tenant_id: str) -> Optional[Dict[str, Any]]:
    """Call CPASS pricing-response API (source of truth for rate)."""
    if not tenant_id:
        return None

    config = load_config()
    cpass_config = config.get("cpass", {})
    base_url = cpass_config.get("base_url", "https://cpaas.deepijatel.in/api/v2").rstrip("/")
    module_id = cpass_config.get("voicebot", {}).get("module_id", 29)
    url = f"{base_url}/billing/pricing-response"
    logger.info(f"Fetching CPASS pricing-response tenant={tenant_id} module_id={module_id}")

    response = requests.post(
        url,
        headers={"Content-Type": "application/json"},
        json={"tenant_id": tenant_id, "module_id": str(module_id)},
        timeout=20,
    )
    if response.status_code != 200:
        logger.warning(
            f"CPASS pricing-response failed for tenant={tenant_id} module_id={module_id}: "
            f"HTTP {response.status_code} {response.text[:300]}"
        )
        return None
    return response.json()


def fetch_and_cache_voicebot_rate(tenant_id: Optional[str]) -> Optional[float]:
    """Fetch rate from CPASS and cache in Redis."""
    if not tenant_id:
        return None
    try:
        pricing = fetch_pricing_from_cpass(tenant_id)
        if not pricing:
            return None
        rate = extract_rate_from_pricing(pricing)
        if rate is None:
            logger.warning(f"Could not extract rate from CPASS pricing for tenant={tenant_id}: {pricing}")
            return None
        cache_voicebot_rate(tenant_id, rate, pricing)
        logger.info(f"✅ Cached voicebot rate {rate} for tenant {tenant_id}")
        return float(rate)
    except Exception as e:
        logger.warning(f"Failed to fetch CPASS pricing for tenant={tenant_id}: {e}")
        return None


def resolve_voicebot_rate(tenant_id: Optional[str]) -> float:
    """
    Resolve per-minute rate:
    1) Redis cache
    2) CPASS pricing-response API
    3) RabbitMQ one-shot (legacy fallback)
    4) Default rate
    """
    rate = get_cached_voicebot_rate(tenant_id)
    if rate is not None:
        logger.info(f"✅ Rate from Redis: {rate}")
        return rate

    rate = fetch_and_cache_voicebot_rate(tenant_id)
    if rate is not None:
        logger.info(f"✅ Rate from CPASS pricing-response: {rate}")
        return rate

    if tenant_id:
        try:
            from services.voicebot_price_listener import get_rate_from_rabbitmq

            rate = get_rate_from_rabbitmq(tenant_id)
            if rate:
                cache_voicebot_rate(tenant_id, float(rate))
                logger.info(f"✅ Rate from RabbitMQ: {rate}")
                return float(rate)
        except Exception as e:
            logger.warning(f"RabbitMQ rate lookup failed: {e}")

    logger.info(f"ℹ️ Using default rate: {DEFAULT_RATE}")
    return DEFAULT_RATE
