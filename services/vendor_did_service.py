"""Resolve caller DIDs associated with a vendor."""

import logging
from typing import List, Optional

from repositories.mall_did_pool_repository import MallDidPoolRepository
from repositories.trunk_repository import TrunkRepository

logger = logging.getLogger(__name__)


class VendorDidService:
    def __init__(self):
        self.mall_did_repo = MallDidPoolRepository()
        self.trunk_repo = TrunkRepository()

    async def list_vendor_dids(
        self,
        vendor_id: int,
        tenant_id: Optional[str] = None,
    ) -> List[str]:
        """Return unique DIDs assigned to the vendor from mall pool and active trunks."""
        seen: set[str] = set()
        ordered: List[str] = []

        for did in await self.mall_did_repo.list_assigned_dids_for_vendor(
            vendor_id,
            tenant_id=tenant_id,
        ):
            if did not in seen:
                seen.add(did)
                ordered.append(did)

        trunks = await self.trunk_repo.list_trunks(
            client_id=None,
            limit=500,
            status="active",
            route_type=None,
            tenant_id=tenant_id,
        )
        for trunk in trunks:
            if int(trunk.get("vendor_id") or 0) != int(vendor_id):
                continue
            for did in trunk.get("did_numbers") or []:
                normalized = str(did or "").strip()
                if normalized and normalized not in seen:
                    seen.add(normalized)
                    ordered.append(normalized)

        return ordered

    async def pick_caller_did(
        self,
        vendor_id: int,
        tenant_id: Optional[str] = None,
    ) -> Optional[str]:
        """Pick the first available DID associated with the vendor."""
        dids = await self.list_vendor_dids(vendor_id, tenant_id=tenant_id)
        if not dids:
            return None
        return dids[0]


_vendor_did_service: Optional[VendorDidService] = None


def get_vendor_did_service() -> VendorDidService:
    global _vendor_did_service
    if _vendor_did_service is None:
        _vendor_did_service = VendorDidService()
    return _vendor_did_service
