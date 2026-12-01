"""
Dialer Tick Service (Redis runtime queue)

Responsibilities:
- Every 1 second, decide how many calls to originate based on:
  - per-campaign channel availability (campaigns.channels - active live_calls)
  - strict global CPS limit (default 4) enforced via Redis token bucket
- Pop that many numbers from Redis queue (RPOPLPUSH -> processing)
- Initiate calls via CallService (SIP + voicebot adapter)
- Update mobile_numbers.status to 'processing' and set call_sid

This is a long-running process meant to be managed by systemd.
"""

import asyncio
import json
import logging
import os
import signal
import time
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import bindparam, text

from repositories.mobile_repository import MobileRepository
from repositories.query_builder import get_sqlalchemy_engine
from repositories.vendor_repository import VendorRepository
from services.call_service import CallService, normalize_websocket_url_for_api_server
from services.redis_service import get_redis_service
from services.did_management_service import get_did_management_service
from services.list_schedule_service import get_list_schedule_service
from services.vendor_websocket_service import (
    VendorWebSocketService,
    build_vendor_call_context,
)
from utils.config import get_base_logs_dir

logger = logging.getLogger(__name__)


IN_PROGRESS_CALL_STATUSES = ("initiated", "ringing", "answered", "connected")


def _raise_nofile_limit() -> None:
    """Best-effort increase of RLIMIT_NOFILE for high-concurrency dialing."""
    try:
        import resource

        target = int(os.environ.get("NOFILE_SOFT_LIMIT", "65535") or "65535")
        soft, hard = resource.getrlimit(resource.RLIMIT_NOFILE)
        new_soft = min(max(soft, target), hard)
        if new_soft != soft:
            resource.setrlimit(resource.RLIMIT_NOFILE, (new_soft, hard))
        logger.info("RLIMIT_NOFILE soft=%s hard=%s (target=%s)", new_soft, hard, target)
    except Exception as e:
        logger.warning("Unable to adjust RLIMIT_NOFILE: %s", e)


class DialerTickService:
    def __init__(self):
        self.redis = get_redis_service()
        self.engine = get_sqlalchemy_engine()
        self.mobile_repo = MobileRepository()
        self.call_service = CallService(Path(get_base_logs_dir()))
        self.did_management = get_did_management_service()
        self.list_schedule = get_list_schedule_service()
        self.vendor_repo = VendorRepository()
        self.vendor_ws = VendorWebSocketService()

        self.cps = int(os.environ.get("DIALER_CPS", "4") or "4")
        self.tick_sec = float(os.environ.get("DIALER_TICK_SEC", "1.0") or "1.0")
        self.bucket_key = os.environ.get("DIALER_CPS_BUCKET_KEY", "dialer:cps:global") or "dialer:cps:global"
        self.global_max_concurrent = int(os.environ.get("DIALER_GLOBAL_MAX_CONCURRENT", "40") or "40")

        self._running = False
        self._campaign_cache: Dict[int, Dict[str, Any]] = {}
        self._campaign_cache_ttl_sec = float(os.environ.get("DIALER_CAMPAIGN_CACHE_TTL", "10") or "10")
        self._campaign_cache_at: float = 0.0

    def _get_active_campaign_ids(self) -> List[int]:
        return self.redis.get_active_campaigns()

    def _load_campaign_configs(self, campaign_ids: List[int]) -> Dict[int, Dict[str, Any]]:
        """
        Fetch campaign configs in one query.
        Required fields for calling:
        - client_id, channels, websocket_url, status_callback_url, from_number
        """
        if not campaign_ids:
            return {}
        with self.engine.connect() as conn:
            try:
                rows = conn.execute(
                    text(
                        """
                        SELECT campaign_id, campaign_name, client_id, channels, websocket_url, status_callback_url, from_number,
                               did_management_enabled, did_retry_interval_minutes, vendor_id
                        FROM convoxccs_campaigns WHERE campaign_id IN :ids AND is_running = 1
                        """
                    ).bindparams(bindparam("ids", expanding=True)),
                    {"ids": campaign_ids},
                ).fetchall()
            except Exception:
                rows = conn.execute(
                    text(
                        """
                        SELECT campaign_id, campaign_name, client_id, channels, websocket_url, status_callback_url, from_number
                        FROM convoxccs_campaigns WHERE campaign_id IN :ids AND is_running = 1
                        """
                    ).bindparams(bindparam("ids", expanding=True)),
                    {"ids": campaign_ids},
                ).fetchall()
            return {int(r._mapping["campaign_id"]): dict(r._mapping) for r in rows}

    def _load_in_progress_counts(self, campaign_ids: List[int]) -> Dict[int, int]:
        if not campaign_ids:
            return {}
        with self.engine.connect() as conn:
            rows = conn.execute(
                text(
                    """
                    SELECT campaign_id, COUNT(*) AS cnt
                    FROM convoxccs_live_calls WHERE campaign_id IN :ids
                      AND call_status IN :statuses
                    GROUP BY campaign_id
                    """
                ).bindparams(
                    bindparam("ids", expanding=True),
                    bindparam("statuses", expanding=True),
                ),
                {"ids": campaign_ids, "statuses": list(IN_PROGRESS_CALL_STATUSES)},
            ).fetchall()
            return {int(r._mapping["campaign_id"]): int(r._mapping["cnt"] or 0) for r in rows}

    def _get_in_progress_count_for_campaign(self, campaign_id: int) -> int:
        with self.engine.connect() as conn:
            row = conn.execute(
                text(
                    """
                    SELECT COUNT(*) AS cnt
                    FROM convoxccs_live_calls WHERE campaign_id = :campaign_id
                      AND call_status IN :statuses
                    """
                ).bindparams(bindparam("statuses", expanding=True)),
                {"campaign_id": campaign_id, "statuses": list(IN_PROGRESS_CALL_STATUSES)},
            ).fetchone()
            if not row:
                return 0
            return int(row._mapping.get("cnt") or 0)

    async def _ensure_campaign_cache(self, campaign_ids: List[int]) -> Dict[int, Dict[str, Any]]:
        now = time.time()
        if (now - self._campaign_cache_at) < self._campaign_cache_ttl_sec:
            # Cache is fresh enough; but ensure we have all requested IDs
            if all(cid in self._campaign_cache for cid in campaign_ids):
                return {cid: self._campaign_cache[cid] for cid in campaign_ids if cid in self._campaign_cache}

        configs = await asyncio.to_thread(self._load_campaign_configs, campaign_ids)
        enriched: Dict[int, Dict[str, Any]] = {}
        for cid, cfg in configs.items():
            try:
                merged = await self.did_management.enrich_campaign_config(cfg)
            except Exception:
                merged = dict(cfg)
            vendor_id = merged.get("vendor_id")
            if vendor_id:
                try:
                    vendor = await self.vendor_repo.get_vendor(int(vendor_id))
                    if vendor:
                        merged["vendor"] = vendor
                except Exception as e:
                    logger.warning("Failed to load vendor_id=%s for campaign=%s: %s", vendor_id, cid, e)
            enriched[cid] = merged
        self._campaign_cache = enriched
        self._campaign_cache_at = now
        return enriched

    async def _resolve_outbound_websocket(
        self,
        campaign: Dict[str, Any],
        from_number: str,
        to_number: str,
        call_sid: str,
        custom_fields: Optional[Dict[str, Any]],
    ) -> Tuple[str, Optional[Dict[str, str]], Optional[Dict[str, Any]]]:
        """Resolve websocket URL for campaign dial (direct URL or dynamic vendor API)."""
        websocket_url = str(campaign.get("websocket_url") or "").strip()
        websocket_headers: Optional[Dict[str, str]] = None
        merged_custom = dict(custom_fields or {})

        if websocket_url:
            return normalize_websocket_url_for_api_server(websocket_url), websocket_headers, merged_custom or None

        vendor = campaign.get("vendor")
        if not vendor:
            return "", websocket_headers, merged_custom or None

        resolved = await self.vendor_ws.resolve_vendor_connection(
            vendor,
            call_context=build_vendor_call_context(
                from_number=from_number,
                to_number=to_number,
                account_id=str(campaign.get("client_id") or ""),
                vendor_id=str(vendor.get("vendor_id") or ""),
                vendor_name=str(vendor.get("vendor_name") or ""),
                direction="outbound",
                call_sid=call_sid,
            ),
        )
        websocket_url = normalize_websocket_url_for_api_server(
            str(resolved.websocket_url or "").strip()
        )
        websocket_headers = resolved.websocket_headers or None
        if resolved.custom_field:
            merged_custom.update(resolved.custom_field)
        return websocket_url, websocket_headers, merged_custom or None

    async def _acquire_tokens(self, max_tokens: int) -> int:
        """Acquire up to max_tokens CPS tokens (distributed via Redis)."""
        acquired = 0
        for _ in range(max_tokens):
            ok = await asyncio.to_thread(self.redis.acquire_cps_token, self.cps, self.bucket_key)
            if not ok:
                break
            acquired += 1
        return acquired

    async def _reset_daily_did_exhausted(self, campaign_cfg: Dict[int, Dict[str, Any]]) -> None:
        """Start a new DID cycle next day for leads that exhausted all DIDs."""
        for cid, cfg in campaign_cfg.items():
            if not cfg.get("did_management_enabled"):
                continue
            try:
                reset_count = await self.did_management.reset_exhausted_leads_for_new_day(cid)
                if reset_count:
                    logger.info(
                        "did_daily_reset campaign_id=%s reset_count=%s",
                        cid,
                        reset_count,
                    )
            except Exception as e:
                logger.warning(
                    "did_daily_reset failed campaign_id=%s: %s",
                    cid,
                    e,
                    exc_info=True,
                )

    async def _promote_due_retries(self, campaign_cfg: Dict[int, Dict[str, Any]]) -> None:
        """Move DB-scheduled DID retries into the high-priority Redis retry queue."""
        for cid, cfg in campaign_cfg.items():
            if not cfg.get("did_management_enabled"):
                continue
            try:
                due = await self.mobile_repo.fetch_due_did_retries(cid, limit=50)
                if not due:
                    continue
                retry_key = self.redis.get_retry_queue_key(cid)
                queued_ids: List[int] = []
                for row in due:
                    item = {
                        "campaign_id": row.get("campaign_id"),
                        "mobile_number_id": row["id"],
                        "mobile_number": row["mobile_number"],
                        "custom_fields": row.get("custom_fields"),
                        "did_attempt_count": int(row.get("did_attempt_count") or 0),
                        "list_id": row.get("list_id"),
                        "is_retry": True,
                        "queued_at": time.time(),
                    }
                    payload = json.dumps(item)
                    if self.redis.lpush_raw(retry_key, payload):
                        queued_ids.append(int(row["id"]))
                if queued_ids:
                    await self.mobile_repo.mark_did_retry_queued(queued_ids)
                    logger.info(
                        "promoted_did_retries campaign_id=%s count=%s",
                        cid,
                        len(queued_ids),
                    )
            except Exception as e:
                logger.warning("promote_due_retries failed campaign_id=%s: %s", cid, e, exc_info=True)

    def _pop_queue_items(
        self,
        queue_key: str,
        processing_key: str,
        take: int,
        *,
        is_retry: bool = False,
    ) -> List[Dict[str, Any]]:
        popped: List[Dict[str, Any]] = []
        for _ in range(take):
            raw = self.redis.rpoplpush_raw(queue_key, processing_key)
            if not raw:
                break
            try:
                item = json.loads(raw)
                item["processing_started_at"] = time.time()
                if is_retry:
                    item["is_retry"] = True
                try:
                    self.redis.lrem(processing_key, raw, count=1)
                    serialized = json.dumps(item)
                    self.redis.rpush_raw(processing_key, serialized)
                    # Keep the exact redis payload so we can ACK even if item mutates.
                    item["_redis_payload"] = serialized
                except Exception:
                    pass
                popped.append(item)
            except Exception:
                self.redis.lrem(processing_key, raw, count=1)
                continue
        return popped

    async def run(self):
        self._running = True
        last_heartbeat = 0.0
        logger.info(f"DialerTickService started (tick={self.tick_sec}s, cps={self.cps}, bucket={self.bucket_key})")

        while self._running:
            started = time.time()
            try:
                campaign_ids = self._get_active_campaign_ids()
                if not campaign_ids:
                    await asyncio.sleep(self.tick_sec)
                    continue

                now_mono = asyncio.get_event_loop().time()
                if now_mono - last_heartbeat >= 5.0:
                    logger.info(f"heartbeat active_campaigns={campaign_ids}")
                    last_heartbeat = now_mono

                campaign_cfg = await self._ensure_campaign_cache(campaign_ids)
                await self._reset_daily_did_exhausted(campaign_cfg)
                await self._promote_due_retries(campaign_cfg)
                in_progress = await asyncio.to_thread(self._load_in_progress_counts, list(campaign_cfg.keys()))
                total_in_progress = sum(int(v or 0) for v in in_progress.values())
                if total_in_progress >= self.global_max_concurrent:
                    await asyncio.sleep(max(0.0, self.tick_sec - (time.time() - started)))
                    continue

                # Figure out how many calls we can originate this tick (global CPS gate)
                tokens = await self._acquire_tokens(self.cps)
                if tokens <= 0:
                    logger.info("no_cps_tokens")
                    await asyncio.sleep(max(0.0, self.tick_sec - (time.time() - started)))
                    continue

                remaining = min(tokens, max(0, self.global_max_concurrent - total_in_progress))
                # Simple scheduling: iterate campaigns with most free channels first
                sched = []
                for cid, cfg in campaign_cfg.items():
                    channels = int(cfg.get("channels") or 0)
                    busy = int(in_progress.get(cid, 0) or 0)
                    free = max(0, channels - busy)
                    if free > 0:
                        sched.append((free, cid))
                sched.sort(reverse=True)
                logger.info(f"sched tokens={tokens} in_progress={in_progress} sched={sched}")

                dial_tasks = []
                for free, cid in sched:
                    if remaining <= 0:
                        break
                    take = min(int(free), remaining)
                    cfg = campaign_cfg[cid]
                    queue_key = self.redis.get_queue_key(cid)
                    processing_key = self.redis.get_processing_queue_key(cid)
                    retry_queue_key = self.redis.get_retry_queue_key(cid)
                    retry_processing_key = self.redis.get_retry_processing_queue_key(cid)

                    popped: List[Dict[str, Any]] = []
                    if cfg.get("did_management_enabled"):
                        popped = self._pop_queue_items(
                            retry_queue_key,
                            retry_processing_key,
                            take,
                            is_retry=True,
                        )
                    if len(popped) < take:
                        popped.extend(
                            self._pop_queue_items(
                                queue_key,
                                processing_key,
                                take - len(popped),
                                is_retry=False,
                            )
                        )

                    logger.info(f"campaign={cid} free={free} take={take} popped={len(popped)}")
                    if not popped:
                        continue
                    remaining -= len(popped)

                    for item in popped:
                        item_processing_key = (
                            retry_processing_key if item.get("is_retry") else processing_key
                        )
                        dial_tasks.append(self._dial_one(cfg, item, item_processing_key))

                if dial_tasks:
                    await asyncio.gather(*dial_tasks, return_exceptions=True)

            except Exception as e:
                logger.error(f"Dialer tick error: {e}", exc_info=True)

            # Sleep remaining time in tick (min polling)
            elapsed = time.time() - started
            await asyncio.sleep(max(0.0, self.tick_sec - elapsed))

        logger.info("DialerTickService stopped")

    async def _dial_one(self, campaign: Dict[str, Any], item: Dict[str, Any], processing_key: str):
        campaign_id = int(campaign.get("campaign_id") or 0)
        number_id = int(item["mobile_number_id"])
        to_number = item["mobile_number"]
        custom_fields = item.get("custom_fields")
        is_retry = bool(item.get("is_retry"))
        did_management_enabled = bool(campaign.get("did_management_enabled"))
        did_attempt_count = int(item.get("did_attempt_count") or 0) if did_management_enabled else 0
        if did_management_enabled:
            db_attempt_count = await self.mobile_repo.get_did_attempt_count(number_id)
            if db_attempt_count is not None:
                did_attempt_count = db_attempt_count
                if did_attempt_count <= 0:
                    is_retry = False
        try:
            payload = item.get("_redis_payload") or json.dumps(item)
            list_id = item.get("list_id")
            if list_id is None:
                list_id = await self.mobile_repo.get_list_id_for_number(number_id)
            if list_id is not None and not await self.list_schedule.is_list_dialable(int(list_id)):
                try:
                    self.redis.lrem(processing_key, payload, count=1)
                except Exception:
                    pass
                if is_retry and did_management_enabled:
                    await self.mobile_repo.restore_did_retry_pending_for_schedule(number_id)
                else:
                    await self.mobile_repo.restore_queued_number_for_schedule(number_id)
                logger.info(
                    "skip_dial_outside_list_schedule campaign_id=%s list_id=%s number_id=%s retry=%s",
                    campaign_id,
                    list_id,
                    number_id,
                    is_retry,
                )
                return

            # Final pre-dial guard: enforce campaign channel cap at call time.
            channels = int(campaign.get("channels") or 0)
            if campaign_id > 0 and channels > 0:
                current_busy = await asyncio.to_thread(self._get_in_progress_count_for_campaign, campaign_id)
                if current_busy >= channels:
                    # Channel is full now (race-safe fallback). Return item to queue head.
                    try:
                        self.redis.lrem(processing_key, payload, count=1)
                        target_queue = (
                            self.redis.get_retry_queue_key(campaign_id)
                            if is_retry and did_management_enabled
                            else self.redis.get_queue_key(campaign_id)
                        )
                        self.redis.lpush_raw(target_queue, payload)
                    except Exception:
                        pass
                    logger.info(
                        "skip_dial_channel_full campaign_id=%s busy=%s channels=%s number_id=%s retry=%s",
                        campaign_id,
                        current_busy,
                        channels,
                        number_id,
                        is_retry,
                    )
                    return

            from_number = self.did_management.resolve_from_number(campaign, did_attempt_count)
            if campaign.get("did_management_enabled") and not from_number:
                logger.error(
                    "skip_dial_no_did campaign_id=%s number_id=%s attempt=%s",
                    campaign_id,
                    number_id,
                    did_attempt_count,
                )
                await self.mobile_repo.update_number_status(number_id, "failed")
                try:
                    self.redis.lrem(processing_key, payload, count=1)
                except Exception:
                    pass
                return

            # Prevent queue_recovery_service from re-queuing this item while call setup is in progress.
            # call_sid is updated after initiate_call succeeds.
            ok = await self.mobile_repo.update_number_status(number_id, "processing")
            if not ok:
                # Row was deleted (e.g. list deleted) -> do not originate new calls.
                try:
                    self.redis.lrem(processing_key, payload, count=1)
                except Exception:
                    pass
                return

            call_sid = str(uuid.uuid4())
            dial_from = str(from_number or campaign.get("from_number") or "")
            websocket_url, websocket_headers, dial_custom_fields = await self._resolve_outbound_websocket(
                campaign,
                dial_from,
                str(to_number),
                call_sid,
                custom_fields if isinstance(custom_fields, dict) else None,
            )
            if not websocket_url:
                logger.error(
                    "skip_dial_no_websocket campaign_id=%s number_id=%s vendor_id=%s",
                    campaign_id,
                    number_id,
                    campaign.get("vendor_id"),
                )
                await self.mobile_repo.update_number_status(number_id, "failed")
                try:
                    self.redis.lrem(processing_key, payload, count=1)
                except Exception:
                    pass
                return

            call = await self.call_service.initiate_call(
                client_id=str(campaign["client_id"]),
                from_number=dial_from,
                to_number=str(to_number),
                websocket_url=websocket_url,
                campaign_id=campaign_id or None,
                status_callback=campaign.get("status_callback_url"),
                custom_field=dial_custom_fields,
                websocket_headers=websocket_headers,
                call_sid=call_sid,
                mode="g711",
            )
            call_sid = None
            if isinstance(call, dict):
                call_sid = call.get("Sid")
            await self.mobile_repo.update_number_status(number_id, "processing", call_sid=call_sid)
            # Ack: remove from processing queue after successful initiation
            try:
                self.redis.lrem(processing_key, payload, count=1)
            except Exception:
                pass
        except Exception as e:
            logger.error(f"Dial failed for {to_number} (mobile_number_id={number_id}): {e}", exc_info=True)
            try:
                await self.mobile_repo.update_number_status(number_id, "failed")
            except Exception:
                pass
            # Remove from processing queue on failure (no retry)
            try:
                payload = item.get("_redis_payload") or json.dumps(item)
                self.redis.lrem(processing_key, payload, count=1)
            except Exception:
                pass

    def stop(self):
        self._running = False


def _setup_logging():
    level = os.environ.get("LOG_LEVEL", "INFO").upper()
    log_file = os.environ.get("LOG_FILE")
    handlers = []
    if log_file:
        try:
            from pathlib import Path
            Path(log_file).parent.mkdir(parents=True, exist_ok=True)
            handlers.append(logging.FileHandler(log_file))
        except Exception:
            # Fallback to stdout only
            handlers = []
    handlers.append(logging.StreamHandler())
    logging.basicConfig(
        level=getattr(logging, level, logging.INFO),
        format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
        handlers=handlers,
    )


async def _main():
    _setup_logging()
    _raise_nofile_limit()
    svc = DialerTickService()
    loop = asyncio.get_running_loop()

    def _handle_signal(sig):
        logger.info(f"Received signal {sig}, stopping...")
        svc.stop()

    for s in (signal.SIGTERM, signal.SIGINT):
        try:
            loop.add_signal_handler(s, lambda s=s: _handle_signal(s))
        except NotImplementedError:
            pass

    await svc.run()


if __name__ == "__main__":
    asyncio.run(_main())
