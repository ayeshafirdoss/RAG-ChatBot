import json
import logging
from typing import Any, Dict, Optional

from repositories.tenant_provider_repository import TenantProviderRepository
from services.redis_service import get_redis_service

logger = logging.getLogger(__name__)

_CACHE_TTL_SECONDS = 300
_RUNTIME_KEY = "tenant:{tenant_id}:provider_runtime"


class TenantProviderService:
    def __init__(self):
        self._repo = TenantProviderRepository()
        self._redis = get_redis_service()

    def _cache_key(self, tenant_id: str) -> str:
        return _RUNTIME_KEY.format(tenant_id=tenant_id)

    def get_runtime_config(self, tenant_id: Optional[str]) -> Optional[Dict[str, Any]]:
        if not tenant_id:
            return None
        cached = self._read_cache(tenant_id)
        if cached is not None:
            return cached

        runtime = self._repo.get_runtime_bundle(tenant_id)
        if runtime:
            self._write_cache(tenant_id, runtime)
        return runtime

    def get_admin_config(self, tenant_id: str) -> Dict[str, Any]:
        return self._repo.get_admin_bundle(tenant_id, mask_secrets=True)

    def save_config(self, tenant_id: str, payload: Dict[str, Any]) -> Dict[str, Any]:
        secrets = TenantProviderRepository.flatten_secrets_request(payload.get("secrets"))
        body = {k: v for k, v in payload.items() if k != "secrets"}
        if not self._repo.upsert_config(tenant_id, body):
            raise ValueError("Failed to save tenant provider configuration")
        if secrets:
            self._repo.upsert_secrets(tenant_id, secrets)
        self.invalidate_cache(tenant_id)
        try:
            from services.bot_provider_runtime import invalidate_provider_cache_for_tenant
            invalidate_provider_cache_for_tenant(tenant_id)
        except Exception as exc:
            logger.warning("Bot provider cache invalidate failed for %s: %s", tenant_id, exc)
        from services.voice_catalog import clear_voice_catalog_cache

        clear_voice_catalog_cache()
        return self.get_admin_config(tenant_id)

    def invalidate_cache(self, tenant_id: str) -> None:
        try:
            self._redis.client.delete(self._cache_key(tenant_id))
        except Exception as exc:
            logger.warning("Failed to invalidate tenant provider cache %s: %s", tenant_id, exc)

    def _read_cache(self, tenant_id: str) -> Optional[Dict[str, Any]]:
        try:
            raw = self._redis.client.get(self._cache_key(tenant_id))
            if not raw:
                return None
            return json.loads(raw)
        except Exception as exc:
            logger.debug("Tenant provider cache miss/error for %s: %s", tenant_id, exc)
            return None

    def _write_cache(self, tenant_id: str, payload: Dict[str, Any]) -> None:
        try:
            self._redis.client.setex(
                self._cache_key(tenant_id),
                _CACHE_TTL_SECONDS,
                json.dumps(payload, default=str),
            )
        except Exception as exc:
            logger.warning("Failed to cache tenant provider config %s: %s", tenant_id, exc)


def get_tenant_provider_service() -> TenantProviderService:
    return TenantProviderService()
