"""Fire vendor-configured HTTP call after a successful call transfer."""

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


def _transfer_notify_headers(params: list) -> Dict[str, str]:
    """Send header keys exactly as configured (for example Access-Token)."""
    headers: Dict[str, str] = {}
    for item in params:
        if str(item.get("location") or "").strip().lower() != "header":
            continue
        key = str(item.get("key") or "").strip()
        value = str(item.get("value") or "").strip()
        if key and value:
            headers[key] = value
    return headers


def _append_query(url: str, params: Dict[str, str]) -> str:
    if not url or not params:
        return url
    parsed = urlparse(url)
    existing = dict(parse_qsl(parsed.query, keep_blank_values=True))
    existing.update(params)
    return urlunparse(parsed._replace(query=urlencode(existing)))


class TransferNotifyApiService:
    """Invoke per-vendor transfer-notify HTTP APIs once per successful transfer."""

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
        call_sid: str,
        from_number: str = "",
        to_number: str = "",
        transfer_to: str = "",
        mode: str = "",
        reason: str = "",
        mediantip: str = "",
        custom_field: Optional[Dict[str, Any]] = None,
        vendor_id: Optional[Any] = None,
        tenant_id: Optional[str] = None,
        vendor_payload: Optional[Dict[str, Any]] = None,
    ) -> None:
        """Schedule the HTTP notify when enabled for the vendor."""
        sid = str(call_sid or "").strip()
        if not sid:
            return
        fire_key = f"{sid}:{str(transfer_to or '').strip()}:{str(mode or '').strip()}"

        lock = self._get_lock()
        async with lock:
            if fire_key in self._fired:
                return
            self._fired.add(fire_key)

        asyncio.create_task(
            self._run_safe(
                call_sid=sid,
                from_number=from_number or "",
                to_number=to_number or "",
                transfer_to=transfer_to or "",
                mode=mode or "",
                reason=reason or "",
                mediantip=mediantip or "",
                custom_field=custom_field if isinstance(custom_field, dict) else {},
                vendor_id=vendor_id,
                tenant_id=tenant_id,
                vendor_payload=vendor_payload if isinstance(vendor_payload, dict) else None,
            )
        )

    async def _run_safe(self, **kwargs: Any) -> None:
        try:
            await self._execute(**kwargs)
        except Exception as exc:
            logger.error(
                "Transfer-notify API failed call_sid=%s error=%s",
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
            logger.debug("Transfer-notify API skipped (no vendor_id) call_sid=%s", call_sid)
            return None

        vendor = await self.vendor_repo.get_vendor(int(vid), tenant_id=tenant_id)
        if not vendor and tenant_id:
            vendor = await self.vendor_repo.get_vendor(int(vid), tenant_id=None)
        return vendor

    async def _execute(
        self,
        *,
        call_sid: str,
        from_number: str,
        to_number: str,
        transfer_to: str,
        mode: str,
        reason: str,
        mediantip: str,
        custom_field: Dict[str, Any],
        vendor_id: Optional[Any],
        tenant_id: Optional[str],
        vendor_payload: Optional[Dict[str, Any]] = None,
    ) -> None:
        vendor = await self._load_vendor(vendor_id, custom_field, tenant_id, call_sid)
        if not vendor:
            return

        if not _as_bool(vendor.get("transfer_notify_api_enabled"), default=False):
            return

        raw_url = str(vendor.get("transfer_notify_api_url") or "").strip()
        if not raw_url:
            logger.warning(
                "Transfer-notify API enabled but URL empty vendor_id=%s call_sid=%s",
                vendor.get("vendor_id"),
                call_sid,
            )
            return

        method = _normalize_method(vendor.get("transfer_notify_api_method"))
        try:
            timeout_ms = int(vendor.get("transfer_notify_api_timeout_ms") or 10000)
        except (TypeError, ValueError):
            timeout_ms = 10000
        timeout_ms = max(1000, min(timeout_ms, 60000))

        call_context = {
            "event": "transfer",
            "call_sid": call_sid,
            "call_uuid": call_sid,
            "from": from_number,
            "to": to_number,
            "from_number": from_number,
            "to_number": to_number,
            "transfer_to": transfer_to,
            "target": transfer_to,
            "mode": mode,
            "transfer_mode": mode,
            "reason": reason,
            "mediantip": mediantip,
            "mediant_ip": mediantip,
            "vendor_id": str(vendor.get("vendor_id") or ""),
            "vendor_name": str(vendor.get("vendor_name") or ""),
            "tenant_id": tenant_id or "",
        }
        for key, value in (custom_field or {}).items():
            if value is None:
                continue
            k = str(key).strip().lower()
            if k and k not in call_context:
                call_context[k] = str(value)

        url = apply_call_context_templates(raw_url, call_context)
        if not url.lower().startswith(("http://", "https://")):
            logger.warning(
                "Transfer-notify API invalid URL vendor_id=%s call_sid=%s url=%s",
                vendor.get("vendor_id"),
                call_sid,
                url,
            )
            return

        params = parse_mandatory_params(vendor.get("transfer_notify_api_params"))
        rendered: list[Dict[str, str]] = []
        for item in params:
            rendered.append(
                {
                    **item,
                    "value": apply_call_context_templates(
                        str(item.get("value") or ""), call_context
                    ),
                    "value_type": "static",
                }
            )
        query_params, _, body_params, _ = split_mandatory_params(rendered)
        # Keep the configured header name. split_mandatory_params rewrites
        # Access-Token / token to Authorization + "Bearer ", which ConVox rejects.
        headers = _transfer_notify_headers(rendered)
        final_url = _append_query(url, query_params)

        request_body: Dict[str, Any] = dict(body_params)
        raw_vendor_payload = vendor_payload if isinstance(vendor_payload, dict) else None
        if raw_vendor_payload:
            try:
                raw_vendor_payload = json.loads(
                    json.dumps(raw_vendor_payload, default=str, ensure_ascii=False)
                )
            except Exception:
                raw_vendor_payload = {"_raw": str(vendor_payload)}
            # Whole vendor transfer message goes in data (including _other_keys).
            request_body.pop("data", None)
            request_body["data"] = raw_vendor_payload
        elif method in {"POST", "PUT"}:
            default_body = {
                "event": "transfer",
                "call_sid": call_sid,
                "from_number": from_number,
                "to_number": to_number,
                "transfer_to": transfer_to,
                "mode": mode,
                "reason": reason,
                "mediantip": mediantip,
                "tenant_id": tenant_id or "",
                "vendor_id": str(vendor.get("vendor_id") or ""),
            }
            for key, value in default_body.items():
                request_body.setdefault(key, value)

        if request_body and method in {"POST", "PUT"} and "content-type" not in {
            k.lower() for k in headers
        }:
            headers["Content-Type"] = "application/json"

        try:
            payload_json = json.dumps(request_body, default=str, ensure_ascii=False)
        except Exception:
            payload_json = repr(request_body)
        logger.info(
            "Transfer-notify API invoke vendor_id=%s call_sid=%s method=%s url=%s "
            "mode=%s transfer_to=%s headers=%s payload=%s",
            vendor.get("vendor_id"),
            call_sid,
            method,
            final_url,
            mode,
            transfer_to,
            list(headers.keys()),
            payload_json,
        )

        timeout = aiohttp.ClientTimeout(total=timeout_ms / 1000.0)
        max_retries = 2
        last_error: Optional[str] = None

        for attempt in range(max_retries + 1):
            try:
                async with aiohttp.ClientSession(timeout=timeout) as session:
                    # Self-signed cert on the transfer-notify host; do not verify.
                    request_kwargs: Dict[str, Any] = {"headers": headers, "ssl": False}
                    if method in {"POST", "PUT"} and request_body:
                        request_kwargs["json"] = request_body
                    async with session.request(method, final_url, **request_kwargs) as response:
                        body_text = ""
                        try:
                            body_text = await response.text()
                        except Exception:
                            body_text = ""
                        if 200 <= response.status < 300:
                            logger.info(
                                "Transfer-notify API OK vendor_id=%s call_sid=%s "
                                "status=%s body=%s",
                                vendor.get("vendor_id"),
                                call_sid,
                                response.status,
                                (body_text or "")[:500],
                            )
                            return
                        last_error = f"HTTP {response.status}: {(body_text or '')[:500]}"
                        logger.warning(
                            "Transfer-notify API non-2xx vendor_id=%s call_sid=%s "
                            "attempt=%s %s",
                            vendor.get("vendor_id"),
                            call_sid,
                            attempt,
                            last_error,
                        )
            except Exception as exc:
                last_error = str(exc)
                logger.warning(
                    "Transfer-notify API request error vendor_id=%s call_sid=%s "
                    "attempt=%s error=%s",
                    vendor.get("vendor_id"),
                    call_sid,
                    attempt,
                    exc,
                )
            if attempt < max_retries:
                await asyncio.sleep(0.4 * (attempt + 1))

        logger.error(
            "Transfer-notify API failed after retries vendor_id=%s call_sid=%s error=%s",
            vendor.get("vendor_id"),
            call_sid,
            last_error,
        )


_transfer_notify_api_service: Optional[TransferNotifyApiService] = None


def get_transfer_notify_api_service() -> TransferNotifyApiService:
    global _transfer_notify_api_service
    if _transfer_notify_api_service is None:
        _transfer_notify_api_service = TransferNotifyApiService()
    return _transfer_notify_api_service