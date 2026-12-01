import json
import logging
from typing import Any, Dict, List, Optional

from sqlalchemy import text

from repositories.query_builder import get_query_builder, get_sqlalchemy_engine
from repositories.tenant_scope import table_has_column

logger = logging.getLogger(__name__)

_MASK = "********"


class TenantProviderRepository:
    def __init__(self):
        self._engine = get_sqlalchemy_engine()
        self._qb = get_query_builder()

    def get_config_row(self, tenant_id: str) -> Optional[Dict[str, Any]]:
        if not tenant_id:
            return None
        calling_feature_col = (
            ", calling_feature" if table_has_column("convoxccs_tenant_provider_config", "calling_feature") else ""
        )
        sql = text(
            f"""
            SELECT tenant_id, client_id{calling_feature_col},
                   stt_provider, tts_provider, llm_provider,
                   stt_language, stt_model, llm_model_default, status, enabled_voice_ids
            FROM convoxccs_tenant_provider_config
            WHERE tenant_id = :tenant_id
            LIMIT 1
            """
        )
        try:
            with self._engine.connect() as conn:
                row = conn.execute(sql, {"tenant_id": tenant_id}).fetchone()
            if not row:
                return None
            data = dict(row._mapping)
            raw = data.get("enabled_voice_ids")
            if isinstance(raw, str):
                try:
                    data["enabled_voice_ids"] = json.loads(raw)
                except Exception:
                    data["enabled_voice_ids"] = []
            elif raw is None:
                data["enabled_voice_ids"] = []
            return data
        except Exception as exc:
            logger.error("Error loading tenant provider config %s: %s", tenant_id, exc)
            return None

    def get_secrets_map(self, tenant_id: str) -> Dict[str, Dict[str, str]]:
        if not tenant_id:
            return {}
        sql = text(
            """
            SELECT provider, secret_type, secret_value_enc
            FROM convoxccs_tenant_provider_secrets
            WHERE tenant_id = :tenant_id AND status = 'active'
            """
        )
        secrets: Dict[str, Dict[str, str]] = {}
        try:
            with self._engine.connect() as conn:
                rows = conn.execute(sql, {"tenant_id": tenant_id}).fetchall()
            for row in rows:
                mapping = row._mapping
                provider = str(mapping.get("provider") or "").strip().lower()
                secret_type = str(mapping.get("secret_type") or "").strip()
                value = mapping.get("secret_value_enc")
                if not provider or not secret_type or not value:
                    continue
                secrets.setdefault(provider, {})[secret_type] = str(value)
        except Exception as exc:
            logger.error("Error loading tenant secrets %s: %s", tenant_id, exc)
        return secrets

    def get_admin_bundle(self, tenant_id: str, mask_secrets: bool = True) -> Dict[str, Any]:
        config = self.get_config_row(tenant_id) or {}
        secrets = self.get_secrets_map(tenant_id)
        if mask_secrets:
            secrets = self._mask_secrets(secrets)
        return {**config, "secrets": secrets}

    def get_runtime_bundle(self, tenant_id: str) -> Optional[Dict[str, Any]]:
        config = self.get_config_row(tenant_id)
        if not config or str(config.get("status") or "active") != "active":
            return None
        secrets = self.get_secrets_map(tenant_id)
        return {**config, "secrets": secrets}

    def upsert_config(self, tenant_id: str, payload: Dict[str, Any]) -> bool:
        if not tenant_id:
            return False
        enabled = payload.get("enabled_voice_ids")
        enabled_json = json.dumps(enabled) if enabled is not None else None
        values = {
            "tenant_id": tenant_id,
            "client_id": payload.get("client_id"),
            "calling_feature": payload.get("calling_feature"),
            "stt_provider": (payload.get("stt_provider") or "azure").strip().lower(),
            "tts_provider": (payload.get("tts_provider") or "azure").strip().lower(),
            "llm_provider": (payload.get("llm_provider") or "groq").strip().lower(),
            "stt_language": payload.get("stt_language") or "en-IN",
            "stt_model": payload.get("stt_model"),
            "llm_model_default": payload.get("llm_model_default") or "llama-3.1-8b-instant",
            "status": payload.get("status") or "active",
            "enabled_voice_ids": enabled_json,
        }
        if not table_has_column("convoxccs_tenant_provider_config", "calling_feature"):
            values.pop("calling_feature", None)
        try:
            existing = self.get_config_row(tenant_id)
            if existing:
                update_values = {k: v for k, v in values.items() if k != "tenant_id"}
                rowcount = self._qb.execute_query(
                    "update",
                    "convoxccs_tenant_provider_config",
                    values=update_values,
                    where={"tenant_id": tenant_id},
                )
                return rowcount > 0
            self._qb.execute_query("insert", "convoxccs_tenant_provider_config", values=values)
            return True
        except Exception as exc:
            logger.error("Error upserting tenant provider config %s: %s", tenant_id, exc)
            return False

    def upsert_secrets(self, tenant_id: str, secrets: Dict[str, Dict[str, str]]) -> None:
        if not tenant_id or not secrets:
            return
        for provider, fields in secrets.items():
            if not isinstance(fields, dict):
                continue
            provider_key = str(provider).strip().lower()
            for secret_type, secret_value in fields.items():
                if secret_value is None:
                    continue
                value = str(secret_value).strip()
                if not value or value == _MASK:
                    continue
                self._upsert_secret_row(tenant_id, provider_key, secret_type, value)

    def _upsert_secret_row(
        self,
        tenant_id: str,
        provider: str,
        secret_type: str,
        secret_value: str,
    ) -> None:
        sql_select = text(
            """
            SELECT id FROM convoxccs_tenant_provider_secrets
            WHERE tenant_id = :tenant_id AND provider = :provider AND secret_type = :secret_type
            LIMIT 1
            """
        )
        try:
            with self._engine.begin() as conn:
                row = conn.execute(
                    sql_select,
                    {"tenant_id": tenant_id, "provider": provider, "secret_type": secret_type},
                ).fetchone()
                if row:
                    conn.execute(
                        text(
                            """
                            UPDATE convoxccs_tenant_provider_secrets
                            SET secret_value_enc = :value, status = 'active', updated_at = NOW()
                            WHERE id = :id
                            """
                        ),
                        {"value": secret_value, "id": row._mapping["id"]},
                    )
                else:
                    conn.execute(
                        text(
                            """
                            INSERT INTO convoxccs_tenant_provider_secrets
                                (tenant_id, provider, secret_type, secret_value_enc, status)
                            VALUES (:tenant_id, :provider, :secret_type, :value, 'active')
                            """
                        ),
                        {
                            "tenant_id": tenant_id,
                            "provider": provider,
                            "secret_type": secret_type,
                            "value": secret_value,
                        },
                    )
        except Exception as exc:
            logger.error(
                "Error upserting secret %s/%s for tenant %s: %s",
                provider,
                secret_type,
                tenant_id,
                exc,
            )

    @staticmethod
    def _mask_secrets(secrets: Dict[str, Dict[str, str]]) -> Dict[str, Dict[str, str]]:
        masked: Dict[str, Dict[str, str]] = {}
        for provider, fields in secrets.items():
            masked[provider] = {
                key: (_MASK if value else "")
                for key, value in (fields or {}).items()
            }
        return masked

    @staticmethod
    def flatten_secrets_request(secrets_payload: Optional[Dict[str, Any]]) -> Dict[str, Dict[str, str]]:
        if not secrets_payload:
            return {}
        flat: Dict[str, Dict[str, str]] = {}
        for provider, fields in secrets_payload.items():
            if isinstance(fields, dict):
                flat[str(provider).strip().lower()] = {
                    str(k): str(v) for k, v in fields.items() if v is not None
                }
        return flat
