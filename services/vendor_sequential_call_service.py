"""Sequential outbound test: each active vendor voicebot dials one customer number.

Reuses existing DID lookup, WebSocket resolve, and call initiation — no vendor table
changes. Job state is held in process memory (poll via job_id).
"""

from __future__ import annotations

import asyncio
import logging
import threading
import uuid
from copy import deepcopy
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from urllib.parse import parse_qs, urlparse

from api.dependencies.service_dependencies import get_call_service
from repositories.trunk_repository import TrunkRepository
from repositories.vendor_repository import VendorRepository
from services.vendor_did_service import get_vendor_did_service
from services.vendor_websocket_service import VendorWebSocketService, build_vendor_call_context

logger = logging.getLogger(__name__)

_JOB_STORE: Dict[str, Dict[str, Any]] = {}
_JOB_LOCK = threading.Lock()
_JOB_TTL_SECONDS = 24 * 60 * 60


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _bot_id_from_websocket_url(websocket_url: Optional[str]) -> Optional[str]:
    url = (websocket_url or "").strip()
    if not url:
        return None
    try:
        query = parse_qs(urlparse(url).query)
        for key in ("bot_id", "botId"):
            values = query.get(key) or []
            if values and str(values[0]).strip():
                return str(values[0]).strip()
    except Exception:
        return None
    return None


def _vendor_callback_enabled(vendor: Optional[Dict[str, Any]]) -> bool:
    if not vendor:
        return False
    value = vendor.get("callback_enabled")
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    return str(value or "").strip().lower() in {"1", "true", "yes", "y", "on"}


def _resolve_status_callback(
    vendor: Optional[Dict[str, Any]],
    override: Optional[str] = None,
) -> Optional[str]:
    if not _vendor_callback_enabled(vendor):
        return None
    url = (override or (vendor or {}).get("callback_url") or "").strip()
    return url or None


class VendorSequentialCallService:
    def __init__(self) -> None:
        self.vendor_repo = VendorRepository()
        self.trunk_repo = TrunkRepository()
        self.vendor_ws_service = VendorWebSocketService()
        self.did_service = get_vendor_did_service()

    def get_job(self, job_id: str) -> Optional[Dict[str, Any]]:
        with _JOB_LOCK:
            job = _JOB_STORE.get(job_id)
            if not job:
                return None
            return deepcopy(job)

    def _create_job(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        job_id = str(uuid.uuid4())
        job = {
            "job_id": job_id,
            "status": "queued",
            "customer_number": payload["customer_number"],
            "account_id": payload["account_id"],
            "tenant_id": payload.get("tenant_id"),
            "delay_seconds": payload["delay_seconds"],
            "created_at": _utc_now_iso(),
            "started_at": None,
            "finished_at": None,
            "error": None,
            "summary": {
                "total_vendors": 0,
                "initiated": 0,
                "skipped": 0,
                "failed": 0,
            },
            "results": [],
            "called_bots": [],
        }
        with _JOB_LOCK:
            self._purge_expired_jobs_unlocked()
            _JOB_STORE[job_id] = job
        return deepcopy(job)

    def _purge_expired_jobs_unlocked(self) -> None:
        now = datetime.now(timezone.utc)
        expired: List[str] = []
        for job_id, job in _JOB_STORE.items():
            created = job.get("created_at") or ""
            try:
                created_dt = datetime.fromisoformat(created.replace("Z", "+00:00"))
            except Exception:
                continue
            if (now - created_dt).total_seconds() > _JOB_TTL_SECONDS:
                expired.append(job_id)
        for job_id in expired:
            _JOB_STORE.pop(job_id, None)

    def _update_job(self, job_id: str, **fields: Any) -> None:
        with _JOB_LOCK:
            job = _JOB_STORE.get(job_id)
            if not job:
                return
            job.update(fields)

    def _append_result(self, job_id: str, result: Dict[str, Any]) -> None:
        with _JOB_LOCK:
            job = _JOB_STORE.get(job_id)
            if not job:
                return
            job["results"].append(result)
            summary = job["summary"]
            status = result.get("status")
            if status == "initiated":
                summary["initiated"] = int(summary.get("initiated") or 0) + 1
                called = {
                    "vendor_id": result.get("vendor_id"),
                    "vendor_name": result.get("vendor_name"),
                    "bot_id": result.get("bot_id"),
                    "bot_name": result.get("bot_name"),
                    "call_sid": result.get("call_sid"),
                    "from_did": result.get("from_did"),
                    "websocket_url": result.get("websocket_url"),
                    "initiated_at": result.get("initiated_at"),
                }
                job["called_bots"].append(called)
            elif status == "skipped":
                summary["skipped"] = int(summary.get("skipped") or 0) + 1
            else:
                summary["failed"] = int(summary.get("failed") or 0) + 1

    async def _resolve_bot_for_vendor(
        self,
        vendor_id: int,
        websocket_url: Optional[str],
        tenant_id: Optional[str],
    ) -> Dict[str, Optional[str]]:
        bot_id: Optional[str] = None
        bot_name: Optional[str] = None
        try:
            trunks = await self.trunk_repo.list_trunks(
                client_id=None,
                limit=500,
                status="active",
                route_type=None,
                tenant_id=tenant_id,
            )
            for trunk in trunks or []:
                if int(trunk.get("vendor_id") or 0) != int(vendor_id):
                    continue
                tid = trunk.get("bot_id")
                if tid is not None and str(tid).strip():
                    bot_id = str(tid).strip()
                    bot_name = (trunk.get("assigned_bot_name") or trunk.get("bot_name") or "").strip() or None
                    break
        except Exception as exc:
            logger.warning("Trunk bot lookup failed vendor_id=%s: %s", vendor_id, exc)

        if not bot_id:
            bot_id = _bot_id_from_websocket_url(websocket_url)
        return {"bot_id": bot_id, "bot_name": bot_name}

    async def _dial_vendor(
        self,
        *,
        vendor: Dict[str, Any],
        customer_number: str,
        account_id: str,
        tenant_id: Optional[str],
        user_id: Optional[int],
        status_callback_override: Optional[str],
        sequence: int,
    ) -> Dict[str, Any]:
        vendor_id = int(vendor["vendor_id"])
        vendor_name = str(vendor.get("vendor_name") or f"vendor-{vendor_id}")
        base: Dict[str, Any] = {
            "sequence": sequence,
            "vendor_id": vendor_id,
            "vendor_name": vendor_name,
            "bot_id": None,
            "bot_name": None,
            "from_did": None,
            "websocket_url": None,
            "call_sid": None,
            "status": "failed",
            "error": None,
            "initiated_at": None,
        }

        if str(vendor.get("status") or "").lower() != "active":
            base["status"] = "skipped"
            base["error"] = "Vendor is not active"
            return base

        from_did = await self.did_service.pick_caller_did(vendor_id, tenant_id=tenant_id)
        if not from_did:
            base["status"] = "skipped"
            base["error"] = "No DID associated with vendor"
            return base
        base["from_did"] = from_did

        try:
            call_sid = str(uuid.uuid4())
            resolved = await self.vendor_ws_service.resolve_vendor_connection(
                vendor,
                call_context=build_vendor_call_context(
                    from_number=from_did,
                    to_number=customer_number,
                    tenant_id=tenant_id or "",
                    account_id=account_id,
                    vendor_id=str(vendor_id),
                    vendor_name=vendor_name,
                    direction="outbound",
                    call_sid=call_sid,
                ),
            )
        except ValueError as exc:
            base["status"] = "skipped"
            base["error"] = str(exc)
            return base
        except Exception as exc:
            base["error"] = f"WebSocket resolve failed: {exc}"
            return base

        websocket_url = (resolved.websocket_url or "").strip()
        if not websocket_url:
            base["status"] = "skipped"
            base["error"] = "Resolved websocket_url is empty"
            return base
        base["websocket_url"] = websocket_url

        bot_info = await self._resolve_bot_for_vendor(vendor_id, websocket_url, tenant_id)
        base["bot_id"] = bot_info.get("bot_id")
        base["bot_name"] = bot_info.get("bot_name")

        status_callback = _resolve_status_callback(vendor, override=status_callback_override)
        custom_field = dict(resolved.custom_field or {})
        custom_field["sequential_test_call"] = True
        custom_field["vendor_id"] = str(vendor_id)
        custom_field["vendor_name"] = vendor_name
        if base["bot_id"]:
            custom_field["bot_id"] = str(base["bot_id"])

        try:
            call_service = get_call_service()
            call_info = await call_service.initiate_call(
                client_id=account_id,
                from_number=from_did,
                to_number=customer_number,
                websocket_url=websocket_url,
                websocket_headers=resolved.websocket_headers or None,
                status_callback=status_callback,
                custom_field=custom_field or None,
                tenant_id=tenant_id,
                user_id=user_id,
                call_sid=call_sid,
            )
        except Exception as exc:
            logger.error(
                "Sequential dial failed vendor_id=%s vendor_name=%s: %s",
                vendor_id,
                vendor_name,
                exc,
                exc_info=True,
            )
            base["error"] = str(exc)
            return base

        base["status"] = "initiated"
        base["call_sid"] = call_info.get("Sid") if isinstance(call_info, dict) else None
        base["initiated_at"] = _utc_now_iso()
        base["error"] = None
        return base

    async def run_job(
        self,
        job_id: str,
        *,
        vendor_ids: Optional[List[int]] = None,
        status_callback: Optional[str] = None,
        user_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        job = self.get_job(job_id)
        if not job:
            raise ValueError(f"Job '{job_id}' not found")

        customer_number = job["customer_number"]
        account_id = job["account_id"]
        tenant_id = job.get("tenant_id")
        delay_seconds = int(job.get("delay_seconds") or 0)

        self._update_job(job_id, status="running", started_at=_utc_now_iso(), error=None)

        try:
            vendors = await self.vendor_repo.list_vendors(
                limit=1000,
                status="active",
                tenant_id=tenant_id,
            )
            if vendor_ids:
                allowed = {int(v) for v in vendor_ids}
                vendors = [v for v in vendors if int(v.get("vendor_id") or 0) in allowed]

            vendors = sorted(
                vendors,
                key=lambda v: (str(v.get("vendor_name") or "").lower(), int(v.get("vendor_id") or 0)),
            )
            self._update_job(
                job_id,
                summary={
                    "total_vendors": len(vendors),
                    "initiated": 0,
                    "skipped": 0,
                    "failed": 0,
                },
            )

            if not vendors:
                self._update_job(
                    job_id,
                    status="completed",
                    finished_at=_utc_now_iso(),
                    error="No active vendors found for this tenant",
                )
                return self.get_job(job_id) or job

            for index, vendor in enumerate(vendors):
                result = await self._dial_vendor(
                    vendor=vendor,
                    customer_number=customer_number,
                    account_id=account_id,
                    tenant_id=tenant_id,
                    user_id=user_id,
                    status_callback_override=status_callback,
                    sequence=index + 1,
                )
                self._append_result(job_id, result)
                logger.info(
                    "Sequential job=%s vendor=%s status=%s call_sid=%s",
                    job_id,
                    result.get("vendor_name"),
                    result.get("status"),
                    result.get("call_sid"),
                )

                if index < len(vendors) - 1 and delay_seconds > 0:
                    await asyncio.sleep(delay_seconds)

            self._update_job(job_id, status="completed", finished_at=_utc_now_iso())
        except Exception as exc:
            logger.error("Sequential job %s failed: %s", job_id, exc, exc_info=True)
            self._update_job(
                job_id,
                status="failed",
                finished_at=_utc_now_iso(),
                error=str(exc),
            )

        return self.get_job(job_id) or job

    def start_job(
        self,
        *,
        customer_number: str,
        account_id: str,
        tenant_id: Optional[str],
        delay_seconds: int = 60,
        vendor_ids: Optional[List[int]] = None,
        status_callback: Optional[str] = None,
        user_id: Optional[int] = None,
        run_in_background: bool = True,
    ) -> Dict[str, Any]:
        payload = {
            "customer_number": customer_number.strip(),
            "account_id": (account_id or "convox").strip() or "convox",
            "tenant_id": tenant_id,
            "delay_seconds": max(0, int(delay_seconds)),
        }
        job = self._create_job(payload)
        job_id = job["job_id"]

        if run_in_background:
            asyncio.create_task(
                self.run_job(
                    job_id,
                    vendor_ids=vendor_ids,
                    status_callback=status_callback,
                    user_id=user_id,
                )
            )
            return self.get_job(job_id) or job

        return job


_service: Optional[VendorSequentialCallService] = None


def get_vendor_sequential_call_service() -> VendorSequentialCallService:
    global _service
    if _service is None:
        _service = VendorSequentialCallService()
    return _service
