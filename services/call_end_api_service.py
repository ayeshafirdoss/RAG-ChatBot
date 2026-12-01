"""Fire vendor-configured HTTP call when a call reaches a terminal status."""

from __future__ import annotations

import asyncio
import json
import logging
from typing import Any, Dict, Optional, Set
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

import aiohttp

from repositories.vendor_repository import VendorRepository
from services.vendor_websocket_service import (
    apply_call_context_templates,
    parse_mandatory_params,
    split_mandatory_params,
)

logger = logging.getLogger(__name__)

_TERMINAL_STATUSES = frozenset(
    {
        "completed",
        "failed",
        "no-answer",
        "busy",
        "disconnected",
        "websocket-failed",
        "websocket_connection_closed",
    }
)

_ALLOWED_METHODS = frozenset({"GET", "POST", "PUT"})


def _as_bool(value: Any, default: bool = False) -> bool:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    return str(value).strip().lower() in {"1", "true", "yes", "y", "on"}


def _normalize_method(value: Any) -> str:
    method = str(value or "POST").strip().upper()
    return method if method in _ALLOWED_METHODS else "POST"


def _extract_vendor_id(custom_field: Optional[Dict[str, Any]], vendor_id: Optional[Any]) -> Optional[int]:
    if vendor_id is not None and str(vendor_id).strip():
        try:
            return int(vendor_id)
        except (TypeError, ValueError):
            pass
    if not isinstance(custom_field, dict):
        return None
    for key in ("vendor_id", "vendorId", "VendorId"):
        raw = custom_field.get(key)
        if raw is None or str(raw).strip() == "":
            continue
        try:
            return int(raw)
        except (TypeError, ValueError):
            continue
    return None


def _append_query(url: str, params: Dict[str, str]) -> str:
    if not url or not params:
        return url
    parsed = urlparse(url)
    existing = dict(parse_qsl(parsed.query, keep_blank_values=True))
    existing.update(params)
    return urlunparse(parsed._replace(query=urlencode(existing)))


class CallEndApiService:
    """Invoke per-vendor call-end HTTP APIs exactly once per call_sid."""

    def __init__(self) -> None:
        self.vendor_repo = VendorRepository()
        self._fired: Set[str] = set()
        self._lock: Optional[asyncio.Lock] = None

    def _get_lock(self) -> asyncio.Lock:
        if self._lock is None:
            self._lock = asyncio.Lock()
        return self._lock

    async def invoke_if_configured(
        self,
        *,
        status: str,
        call_sid: str,
        from_number: str = "",
        to_number: str = "",
        account_sid: str = "",
        custom_field: Optional[Dict[str, Any]] = None,
        vendor_id: Optional[Any] = None,
        duration: Optional[Any] = None,
        tenant_id: Optional[str] = None,
        recording_url: Optional[str] = None,
        transcript_path: Optional[str] = None,
    ) -> None:
        """Non-blocking entry: schedules the HTTP call when enabled for the vendor."""
        normalized_status = str(status or "").strip().lower()
        if normalized_status not in _TERMINAL_STATUSES:
            return
        sid = str(call_sid or "").strip()
        if not sid:
            return

        lock = self._get_lock()
        async with lock:
            if sid in self._fired:
                return
            self._fired.add(sid)

        asyncio.create_task(
            self._run_safe(
                status=normalized_status,
                call_sid=sid,
                from_number=from_number or "",
                to_number=to_number or "",
                account_sid=account_sid or "",
                custom_field=custom_field if isinstance(custom_field, dict) else {},
                vendor_id=vendor_id,
                duration=duration,
                tenant_id=tenant_id,
                recording_url=recording_url,
                transcript_path=transcript_path,
            )
        )

    async def _run_safe(self, **kwargs: Any) -> None:
        try:
            await self._execute(**kwargs)
        except Exception as exc:
            logger.error(
                "Call-end API failed call_sid=%s error=%s",
                kwargs.get("call_sid"),
                exc,
                exc_info=True,
            )

    async def _load_vendor(
        self,
        vendor_id: Optional[Any],
        custom_field: Dict[str, Any],
        tenant_id: Optional[str],
        call_sid: str,
    ) -> Optional[Dict[str, Any]]:
        vid = _extract_vendor_id(custom_field, vendor_id)
        if not vid and not custom_field:
            # Fall back to live_calls.custom_fields when adapter did not pass them.
            try:
                from repositories.db_helper import get_live_call

                live = await asyncio.to_thread(get_live_call, call_sid)
            except Exception:
                live = None
            if live:
                cf = live.get("custom_fields")
                if isinstance(cf, str):
                    try:
                        cf = json.loads(cf)
                    except Exception:
                        cf = {}
                if isinstance(cf, dict):
                    custom_field.update({str(k): v for k, v in cf.items()})
                    vid = _extract_vendor_id(custom_field, None)
                if not tenant_id:
                    tenant_id = live.get("tenant_id")

        if not vid:
            logger.debug("Call-end API skipped (no vendor_id) call_sid=%s", call_sid)
            return None

        vendor = await self.vendor_repo.get_vendor(int(vid), tenant_id=tenant_id)
        if not vendor and tenant_id:
            # Tenant filter may miss older rows; try without tenant.
            vendor = await self.vendor_repo.get_vendor(int(vid), tenant_id=None)
        return vendor

    async def _execute(
        self,
        *,
        status: str,
        call_sid: str,
        from_number: str,
        to_number: str,
        account_sid: str,
        custom_field: Dict[str, Any],
        vendor_id: Optional[Any],
        duration: Optional[Any],
        tenant_id: Optional[str],
        recording_url: Optional[str],
        transcript_path: Optional[str],
    ) -> None:
        vendor = await self._load_vendor(vendor_id, custom_field, tenant_id, call_sid)
        if not vendor:
            return

        if not _as_bool(vendor.get("call_end_api_enabled"), default=False):
            return

        raw_url = str(vendor.get("call_end_api_url") or "").strip()
        if not raw_url:
            logger.warning(
                "Call-end API enabled but URL empty vendor_id=%s call_sid=%s",
                vendor.get("vendor_id"),
                call_sid,
            )
            return

        method = _normalize_method(vendor.get("call_end_api_method"))
        try:
            timeout_ms = int(vendor.get("call_end_api_timeout_ms") or 10000)
        except (TypeError, ValueError):
            timeout_ms = 10000
        timeout_ms = max(1000, min(timeout_ms, 60000))

        call_context = {
            "call_sid": call_sid,
            "call_uuid": call_sid,
            "from": from_number,
            "to": to_number,
            "from_number": from_number,
            "to_number": to_number,
            "status": status,
            "call_status": status,
            "account_sid": account_sid,
            "client_id": account_sid,
            "vendor_id": str(vendor.get("vendor_id") or ""),
            "vendor_name": str(vendor.get("vendor_name") or ""),
            "duration": "" if duration is None else str(duration),
            "recording_url": recording_url or "",
            "transcript_path": transcript_path or "",
            "tenant_id": tenant_id or "",
        }
        # Expose custom start-event fields as templateable values.
        for key, value in (custom_field or {}).items():
            if value is None:
                continue
            k = str(key).strip().lower()
            if k and k not in call_context:
                call_context[k] = str(value)

        url = apply_call_context_templates(raw_url, call_context)
        if not url.lower().startswith(("http://", "https://")):
            logger.warning(
                "Call-end API invalid URL vendor_id=%s call_sid=%s url=%s",
                vendor.get("vendor_id"),
                call_sid,
                url,
            )
            return

        params = parse_mandatory_params(vendor.get("call_end_api_params"))
        rendered: list[Dict[str, str]] = []
        for item in params:
            rendered.append(
                {
                    **item,
                    "value": apply_call_context_templates(str(item.get("value") or ""), call_context),
                    # Dynamic param fetch is resolved at connect time; for call-end use static/template value.
                    "value_type": "static",
                }
            )
        query_params, header_params, body_params, _ = split_mandatory_params(rendered)
        final_url = _append_query(url, query_params)

        headers = dict(header_params)
        if body_params and method in {"POST", "PUT"} and "content-type" not in {
            k.lower() for k in headers
        }:
            headers["Content-Type"] = "application/json"

        logger.info(
            "Call-end API invoke vendor_id=%s call_sid=%s method=%s url=%s headers=%s body_keys=%s",
            vendor.get("vendor_id"),
            call_sid,
            method,
            final_url,
            sorted(headers.keys()),
            sorted(body_params.keys()),
        )

        timeout = aiohttp.ClientTimeout(total=timeout_ms / 1000.0)
        max_retries = 2
        last_error: Optional[str] = None

        for attempt in range(max_retries + 1):
            try:
                async with aiohttp.ClientSession(timeout=timeout) as session:
                    request_kwargs: Dict[str, Any] = {"headers": headers}
                    if method in {"POST", "PUT"} and body_params:
                        request_kwargs["json"] = body_params
                    async with session.request(method, final_url, **request_kwargs) as response:
                        body_text = ""
                        try:
                            body_text = await response.text()
                        except Exception:
                            body_text = ""
                        if 200 <= response.status < 300:
                            logger.info(
                                "Call-end API OK vendor_id=%s call_sid=%s status=%s body=%s",
                                vendor.get("vendor_id"),
                                call_sid,
                                response.status,
                                (body_text or "")[:500],
                            )
                            return
                        last_error = f"HTTP {response.status}: {(body_text or '')[:500]}"
                        logger.warning(
                            "Call-end API non-2xx vendor_id=%s call_sid=%s attempt=%s %s",
                            vendor.get("vendor_id"),
                            call_sid,
                            attempt,
                            last_error,
                        )
            except asyncio.TimeoutError:
                last_error = "timeout"
                logger.warning(
                    "Call-end API timeout vendor_id=%s call_sid=%s attempt=%s",
                    vendor.get("vendor_id"),
                    call_sid,
                    attempt,
                )
            except Exception as exc:
                last_error = str(exc)
                logger.warning(
                    "Call-end API error vendor_id=%s call_sid=%s attempt=%s error=%s",
                    vendor.get("vendor_id"),
                    call_sid,
                    attempt,
                    exc,
                )

            if attempt < max_retries:
                await asyncio.sleep(1.5 * (attempt + 1))

        logger.error(
            "Call-end API exhausted retries vendor_id=%s call_sid=%s last_error=%s",
            vendor.get("vendor_id"),
            call_sid,
            last_error,
        )


_call_end_api_service: Optional[CallEndApiService] = None


def get_call_end_api_service() -> CallEndApiService:
    global _call_end_api_service
    if _call_end_api_service is None:
        _call_end_api_service = CallEndApiService()
    return _call_end_api_service
