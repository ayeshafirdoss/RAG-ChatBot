"""
DID Management: sequential DID retry for campaigns with did_management_enabled.
"""

import asyncio
import logging
from datetime import timedelta
from typing import Any, Dict, Optional

from repositories.campaign_did_repository import CampaignDidRepository
from repositories.db_helper import get_live_call
from repositories.mobile_repository import MobileRepository
from utils.datetime_utc import utc_now

logger = logging.getLogger(__name__)

NO_ANSWER_STATUSES = frozenset({"no-answer", "timeout"})
NO_ANSWER_HANGUP_CAUSES = frozenset(
    {
        "NO_USER_RESPONSE",
        "NO_ANSWER",
        "REQUEST_TIMEOUT",
        "408",
        "480",
        "487",
        "504",
    }
)
NON_RETRY_STATUSES = frozenset({"busy"})
NON_RETRY_HANGUP_CAUSES = frozenset(
    {
        "USER_BUSY",
        "486",
        "600",
        "603",
    }
)


class DidManagementService:
    def __init__(self) -> None:
        self.campaign_did_repo = CampaignDidRepository()
        self.mobile_repo = MobileRepository()

    def resolve_from_number(
        self,
        campaign_cfg: Dict[str, Any],
        did_attempt_count: int = 0,
    ) -> Optional[str]:
        if not campaign_cfg.get("did_management_enabled"):
            return campaign_cfg.get("from_number")

        dids = campaign_cfg.get("did_numbers") or []
        if not dids:
            return campaign_cfg.get("from_number")
        idx = max(0, int(did_attempt_count or 0))
        if idx >= len(dids):
            return None
        return str(dids[idx]).strip() or None

    async def schedule_retry_if_eligible(
        self,
        call_sid: str,
        terminal_status: str,
        hangup_cause: Optional[str] = None,
        *,
        call_answered: Optional[bool] = None,
    ) -> bool:
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(
            None,
            self._schedule_retry_if_eligible_sync,
            call_sid,
            terminal_status,
            hangup_cause,
            call_answered,
        )

    @staticmethod
    def _call_was_answered(live_call: Optional[Dict[str, Any]]) -> bool:
        if not live_call:
            return False
        return bool(live_call.get("call_answer"))

    def _is_retry_eligible(
        self,
        terminal_status: str,
        hangup_cause: Optional[str],
        live_call: Optional[Dict[str, Any]],
        call_answered: Optional[bool] = None,
    ) -> bool:
        if call_answered is True or self._call_was_answered(live_call):
            return False

        status = str(terminal_status or "").strip().lower()
        cause = str(hangup_cause or "").strip().upper()
        if status in NON_RETRY_STATUSES or cause in NON_RETRY_HANGUP_CAUSES:
            return False
        if status in NO_ANSWER_STATUSES or cause in NO_ANSWER_HANGUP_CAUSES:
            return True
        # Unanswered disconnect/timeout/failed should retry with the next DID.
        if status in {"failed", "disconnected", "completed"}:
            return True
        return False

    @staticmethod
    def _resolve_did_index(dids: list, from_number: Optional[str]) -> Optional[int]:
        if not from_number:
            return None
        normalized = str(from_number).strip()
        for idx, did in enumerate(dids):
            if str(did).strip() == normalized:
                return idx
        return None

    def _schedule_retry_if_eligible_sync(
        self,
        call_sid: str,
        terminal_status: str,
        hangup_cause: Optional[str] = None,
        call_answered: Optional[bool] = None,
    ) -> bool:
        if not call_sid:
            return False

        mobile = self.mobile_repo._get_mobile_number_by_call_sid_sync(call_sid)
        if not mobile:
            logger.debug("DID retry skipped: mobile row not found for call_sid=%s", call_sid)
            return False

        # Already waiting for a retry — do not increment attempt counter again.
        if (
            str(mobile.get("status") or "").lower() == "pending"
            and mobile.get("next_retry_at") is not None
        ):
            logger.info(
                "DID retry already scheduled mobile_number_id=%s next_retry_at=%s",
                mobile.get("id"),
                mobile.get("next_retry_at"),
            )
            return True

        campaign_id = mobile.get("campaign_id")
        live_call = get_live_call(call_sid)
        if not campaign_id and live_call:
            campaign_id = live_call.get("campaign_id")
        if not campaign_id:
            logger.debug("DID retry skipped: campaign_id missing for call_sid=%s", call_sid)
            return False

        if not self._is_retry_eligible(terminal_status, hangup_cause, live_call, call_answered):
            logger.debug(
                "DID retry skipped: not eligible call_sid=%s status=%s cause=%s answered=%s",
                call_sid,
                terminal_status,
                hangup_cause,
                call_answered if call_answered is not None else self._call_was_answered(live_call),
            )
            return False

        cfg = self.campaign_did_repo._get_did_management_config_sync(int(campaign_id))
        if not cfg.get("did_management_enabled"):
            return False

        dids = cfg.get("did_numbers") or []
        if not dids:
            return False

        last_did_used = None
        if live_call:
            last_did_used = live_call.get("from_number")
        if not last_did_used:
            last_did_used = self._get_from_number_from_call_details(call_sid)
        if not last_did_used:
            last_did_used = mobile.get("last_did_used")

        current_attempt = int(mobile.get("did_attempt_count") or 0)
        used_index = self._resolve_did_index(dids, last_did_used)
        if used_index is None:
            used_index = max(0, min(current_attempt, len(dids) - 1))

        next_index = used_index + 1
        final_did_used = str(last_did_used or dids[used_index])
        if next_index >= len(dids):
            self.mobile_repo._mark_did_exhausted_sync(int(mobile["id"]), final_did_used)
            logger.info(
                "DID retries exhausted call_sid=%s campaign_id=%s used_index=%s last_did=%s dids=%s",
                call_sid,
                campaign_id,
                used_index,
                final_did_used,
                len(dids),
            )
            return False

        interval_min = max(1, int(cfg.get("did_retry_interval_minutes") or 20))
        next_retry_at = utc_now() + timedelta(minutes=interval_min)
        updated = self.mobile_repo._schedule_did_retry_sync(
            number_id=int(mobile["id"]),
            did_attempt_count=next_index,
            next_retry_at=next_retry_at,
            last_did_used=str(last_did_used or dids[used_index]),
            expected_did_attempt_count=current_attempt,
        )
        if updated:
            logger.info(
                "Scheduled DID retry mobile_number_id=%s campaign_id=%s used_did=%s next_index=%s next_did=%s next_retry_at=%s",
                mobile["id"],
                campaign_id,
                final_did_used,
                next_index,
                dids[next_index],
                next_retry_at.isoformat(),
            )
        return updated

    def _get_from_number_from_call_details(self, call_sid: str) -> Optional[str]:
        try:
            from repositories.query_builder import get_query_builder

            qb = get_query_builder()
            rows = qb.execute_query(
                "select",
                "convoxccs_call_details",
                columns=["from_number", "call_answer"],
                where={"call_sid": call_sid},
                limit=1,
            )
            if rows:
                return rows[0].get("from_number")
        except Exception as exc:
            logger.debug("call_details lookup failed for call_sid=%s: %s", call_sid, exc)
        return None

    def _was_call_answered_in_details(self, call_sid: str) -> bool:
        try:
            from repositories.query_builder import get_query_builder

            qb = get_query_builder()
            rows = qb.execute_query(
                "select",
                "convoxccs_call_details",
                columns=["call_answer"],
                where={"call_sid": call_sid},
                limit=1,
            )
            if rows:
                return bool(rows[0].get("call_answer"))
        except Exception:
            pass
        return False

    async def enrich_campaign_config(self, campaign_cfg: Dict[str, Any]) -> Dict[str, Any]:
        campaign_id = campaign_cfg.get("campaign_id")
        if not campaign_id:
            return campaign_cfg
        did_cfg = await self.campaign_did_repo.get_did_management_config(int(campaign_id))
        merged = dict(campaign_cfg)
        merged.update(did_cfg)
        return merged

    async def reset_exhausted_leads_for_new_day(self, campaign_id: int, limit: int = 500) -> int:
        """Re-queue leads that used all DIDs yesterday when today's list window is open."""
        return await self.mobile_repo.reset_did_exhausted_for_new_day(int(campaign_id), limit=limit)


_did_management_service: Optional[DidManagementService] = None


def get_did_management_service() -> DidManagementService:
    global _did_management_service
    if _did_management_service is None:
        _did_management_service = DidManagementService()
    return _did_management_service
