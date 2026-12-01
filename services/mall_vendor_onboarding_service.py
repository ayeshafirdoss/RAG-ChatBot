"""Provision mall vendors with DIDs, channels, trunk, and bot."""

import logging
import os
import re
from typing import Any, Dict, List, Optional

from fastapi import HTTPException

from api.constants.status_codes import LK002, LK102, LK201, LK300
from repositories.mall_did_pool_repository import MallDidPoolRepository
from repositories.trunk_repository import TrunkRepository
from repositories.vendor_repository import VendorRepository
from services.bot_service import BotService
from utils.config import get_sip_trunk_address

logger = logging.getLogger(__name__)

DEFAULT_MAX_CHANNELS = 20
DEFAULT_MAX_DIDS = 5


class MallVendorOnboardingService:
    def __init__(self):
        self.vendor_repo = VendorRepository()
        self.trunk_repo = TrunkRepository()
        self.did_pool_repo = MallDidPoolRepository()
        self.bot_service = BotService()

    @staticmethod
    def _normalize_phone(value: str) -> str:
        return re.sub(r"[^\d+]", "", str(value or "").strip())

    @staticmethod
    def _normalize_did_list(values: Optional[List[str]], max_dids: int) -> List[str]:
        cleaned: List[str] = []
        seen = set()
        for raw in values or []:
            did = re.sub(r"[^\d+]", "", str(raw or "").strip())
            if not did or did in seen:
                continue
            seen.add(did)
            cleaned.append(did)
        if len(cleaned) > max_dids:
            raise HTTPException(
                status_code=400,
                detail={
                    "status_code": LK102,
                    "message": f"At most {max_dids} DID numbers are allowed",
                },
            )
        return cleaned

    def _default_mediant_ip(self) -> str:
        return (
            (os.getenv("MALL_DEFAULT_MEDIANT_IP") or "").strip()
            or get_sip_trunk_address()
            or "127.0.0.1"
        )

    async def _rollback_vendor(self, vendor_id: Optional[int]) -> None:
        if not vendor_id:
            return
        try:
            await self.did_pool_repo.release_vendor_dids(vendor_id)
            await self.vendor_repo.delete_vendor(vendor_id)
        except Exception as exc:
            logger.warning("Rollback failed for vendor %s: %s", vendor_id, exc)

    async def onboard_vendor(
        self,
        payload: Dict[str, Any],
        *,
        tenant_id: Optional[str],
        client_id: Optional[str],
    ) -> Dict[str, Any]:
        vendor_name = str(payload.get("vendor_name") or "").strip()
        websocket_url = str(payload.get("websocket_url") or "").strip()
        callback_url = str(payload.get("callback_url") or "").strip()
        bot_name = str(payload.get("bot_name") or vendor_name).strip()
        max_channels = int(payload.get("max_channels") or DEFAULT_MAX_CHANNELS)
        max_dids = int(payload.get("max_dids") or DEFAULT_MAX_DIDS)

        if not vendor_name:
            raise HTTPException(status_code=400, detail={"status_code": LK102, "message": "vendor_name is required"})
        if not websocket_url:
            raise HTTPException(status_code=400, detail={"status_code": LK102, "message": "websocket_url is required"})
        if not callback_url:
            raise HTTPException(status_code=400, detail={"status_code": LK102, "message": "callback_url is required"})
        if max_channels < 1:
            raise HTTPException(status_code=400, detail={"status_code": LK102, "message": "max_channels must be >= 1"})
        if max_dids < 1:
            raise HTTPException(status_code=400, detail={"status_code": LK102, "message": "max_dids must be >= 1"})

        existing = await self.vendor_repo.get_vendor_by_name(vendor_name, tenant_id=tenant_id)
        if existing:
            raise HTTPException(
                status_code=409,
                detail={
                    "status_code": LK102,
                    "message": f"Vendor '{vendor_name}' is already registered",
                },
            )

        provided_dids = self._normalize_did_list(payload.get("did_numbers"), max_dids)
        vendor_id: Optional[int] = None
        trunk_id: Optional[int] = None
        bot_id: Optional[int] = None

        try:
            vendor_id = await self.vendor_repo.create_vendor(
                vendor_name=vendor_name,
                websocket_url=websocket_url,
                callback_url=callback_url,
                status="active",
                tenant_id=tenant_id,
                extra_fields={
                    "contact_email": (payload.get("contact_email") or "").strip() or None,
                    "contact_phone": self._normalize_phone(payload.get("contact_phone") or "") or None,
                    "platform_agent_id": (payload.get("platform_agent_id") or "").strip() or None,
                    "mall_enabled": 1,
                    "max_channels": max_channels,
                    "max_dids": max_dids,
                },
            )
            if not vendor_id:
                raise HTTPException(
                    status_code=500,
                    detail={"status_code": LK300, "message": "Failed to create vendor"},
                )

            assigned_dids = list(provided_dids)
            if len(assigned_dids) < max_dids:
                needed = max_dids - len(assigned_dids)
                pooled = await self.did_pool_repo.allocate_dids(
                    needed,
                    vendor_id=int(vendor_id),
                    tenant_id=tenant_id,
                )
                assigned_dids.extend(pooled)

            if len(assigned_dids) < max_dids:
                await self._rollback_vendor(vendor_id)
                raise HTTPException(
                    status_code=400,
                    detail={
                        "status_code": LK102,
                        "message": (
                            f"Could not assign {max_dids} DIDs. "
                            "Provide did_numbers in the request or seed convoxccs_mall_did_pool."
                        ),
                    },
                )

            mediant_server_ip = (
                (payload.get("mediant_server_ip") or "").strip()
                or self._default_mediant_ip()
            )
            trunk_name = f"mall-{vendor_name}-outbound"
            trunk_id = await self.trunk_repo.create_trunk(
                client_id=client_id,
                trunk_name=trunk_name,
                mediant_server_ip=mediant_server_ip,
                channels=max_channels,
                did_numbers=assigned_dids,
                service_provider="voicebot-mall",
                status="active",
                transport="udp",
                route_type="outbound",
                vendor_id=int(vendor_id),
                websocket_url=websocket_url,
                callback_url=callback_url,
                tenant_id=tenant_id,
            )
            if not trunk_id:
                await self._rollback_vendor(vendor_id)
                raise HTTPException(
                    status_code=500,
                    detail={"status_code": LK300, "message": "Failed to create outbound trunk"},
                )

            bot_provider = (payload.get("bot_provider") or "groq").strip().lower()
            bot_payload = {
                "bot_name": bot_name,
                "provider": bot_provider,
                "models": payload.get("bot_models") or {
                    "llm_provider": bot_provider,
                    "llm": "llama-3.1-8b-instant",
                    "stt_provider": bot_provider,
                    "stt": "whisper-large-v3",
                    "tts_provider": "azure",
                    "tts": "en-IN-RehaanNeural",
                    "language": "en-IN",
                },
                "system_prompt": payload.get("system_prompt") or "You are a helpful voice assistant.",
                "status": "active",
            }
            bot = self.bot_service.create_bot(bot_payload)
            bot_id = int(bot.get("bot_id"))

            if self.trunk_repo._supports_bot_assignment():
                await self.trunk_repo.update_trunk(
                    int(trunk_id),
                    {"bot_id": bot_id},
                    client_id=client_id,
                    tenant_id=tenant_id,
                )

            vendor = await self.vendor_repo.get_vendor(int(vendor_id), tenant_id=tenant_id)
            return {
                "status_code": LK002,
                "message": "Vendor onboarded successfully for Voicebot Mall",
                "vendor_id": int(vendor_id),
                "vendor_name": vendor_name,
                "trunk_id": int(trunk_id),
                "bot_id": bot_id,
                "assigned_dids": assigned_dids,
                "max_channels": max_channels,
                "client_id": client_id,
                "mall_enabled": True,
                "vendor": vendor,
                "bot": {
                    "bot_id": bot_id,
                    "bot_name": bot.get("bot_name"),
                    "status": bot.get("status"),
                },
            }
        except HTTPException:
            if vendor_id and not trunk_id:
                await self._rollback_vendor(vendor_id)
            raise
        except Exception as exc:
            logger.error("Vendor onboarding failed for %s: %s", vendor_name, exc, exc_info=True)
            if vendor_id:
                await self._rollback_vendor(vendor_id)
            raise HTTPException(
                status_code=500,
                detail={"status_code": LK300, "message": "Vendor onboarding failed", "error": str(exc)},
            ) from exc


_mall_vendor_onboarding_service: Optional[MallVendorOnboardingService] = None


def get_mall_vendor_onboarding_service() -> MallVendorOnboardingService:
    global _mall_vendor_onboarding_service
    if _mall_vendor_onboarding_service is None:
        _mall_vendor_onboarding_service = MallVendorOnboardingService()
    return _mall_vendor_onboarding_service
