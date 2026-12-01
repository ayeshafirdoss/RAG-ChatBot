import json
import logging
from typing import Any, Dict, List, Optional

import pymysql

from repositories.db_helper import get_db_connection, return_db_connection

logger = logging.getLogger(__name__)


class BotRepository:
    _website_column_ready = False

    def ensure_website_sources_column(self) -> None:
        if BotRepository._website_column_ready:
            return
        conn = get_db_connection()
        if not conn:
            return
        try:
            cursor = conn.cursor()
            cursor.execute(
                """
                SELECT COUNT(*) AS n
                FROM information_schema.COLUMNS
                WHERE TABLE_SCHEMA = DATABASE()
                  AND TABLE_NAME = 'convoxccs_bot_details'
                  AND COLUMN_NAME = 'website_sources'
                """
            )
            row = cursor.fetchone()
            if isinstance(row, dict):
                count = int(row.get("n") or 0)
            else:
                count = int(row[0] if row else 0)
            if not count:
                cursor.execute(
                    "ALTER TABLE convoxccs_bot_details ADD COLUMN website_sources JSON NULL"
                )
                conn.commit()
            BotRepository._website_column_ready = True
        except Exception as exc:
            logger.warning("website_sources column ensure failed: %s", exc)
            try:
                conn.rollback()
            except Exception:
                pass
        finally:
            return_db_connection(conn)

    def _normalize_campaign_id(self, campaign_id: Any) -> Optional[int]:
        if campaign_id is None:
            return None
        if isinstance(campaign_id, int):
            return campaign_id
        if isinstance(campaign_id, str):
            value = campaign_id.strip()
            if not value:
                return None
            if value.isdigit():
                return int(value)
        return None

    def _parse_json(self, raw_value: Any, default: Any):
        if raw_value is None:
            return default
        if isinstance(raw_value, (dict, list)):
            return raw_value
        try:
            return json.loads(raw_value)
        except Exception:
            return default

    def _row_to_bot(self, row: Dict[str, Any]) -> Dict[str, Any]:
        bot = {
            "bot_id": row["bot_id"],
            "prompt_id": row.get("prompt_id"),
            "bot_name": row.get("bot_name"),
            "campaign_id": row.get("campaign_id"),
            "provider": row.get("provider"),
            # Required for voicebot provider secrets (Groq/Azure/Sarvam) per tenant.
            "tenant_id": row.get("tenant_id"),
            "client_id": row.get("client_id"),
            "models": self._parse_json(row.get("models"), {}),
            "voice_settings": self._parse_json(row.get("voice_settings"), {}),
            "system_prompt": row.get("system_prompt"),
            "rag_documents": self._parse_json(row.get("rag_documents"), []),
            "website_sources": self._parse_json(row.get("website_sources"), []),
            "temperature": float(row.get("temperature") or 0.7),
            "max_tokens": int(row.get("max_tokens") or 1000),
            "status": row.get("status") or "draft",
            "credits": {
                "llm_credit_limit": float(row.get("llm_credit_limit") or 0),
                "llm_credit_used": float(row.get("llm_credit_used") or 0),
                "stt_credit_limit": float(row.get("stt_credit_limit") or 0),
                "stt_credit_used": float(row.get("stt_credit_used") or 0),
                "tts_credit_limit": float(row.get("tts_credit_limit") or 0),
                "tts_credit_used": float(row.get("tts_credit_used") or 0),
            },
            "prompt_file": row.get("prompt_file"),
            "created_at": (row.get("created_at").isoformat() + "Z") if row.get("created_at") else None,
            "updated_at": (row.get("updated_at").isoformat() + "Z") if row.get("updated_at") else None,
        }
        if "runtime_prompt" in row:
            bot["runtime_prompt"] = row.get("runtime_prompt")
        if "strict_policy" in row:
            bot["strict_policy"] = row.get("strict_policy")
        if "tools" in row:
            bot["tools"] = self._parse_json(row.get("tools"), [])
        if "validations" in row:
            bot["validations"] = self._parse_json(row.get("validations"), [])
        voice_settings = bot.get("voice_settings") or {}
        prompt_vars = voice_settings.get("prompt_variables") or voice_settings.get("promptVariables")
        if isinstance(prompt_vars, dict) and prompt_vars:
            bot["prompt_variables"] = prompt_vars
        dyn = voice_settings.get("dynamic_variables") or voice_settings.get("dynamicVariables")
        if dyn:
            try:
                from bot_core.dynamic_variables import definitions_for_api, normalize_variable_definitions
                bot["dynamic_variables"] = definitions_for_api(normalize_variable_definitions(dyn))
            except Exception:
                bot["dynamic_variables"] = dyn if isinstance(dyn, list) else []
        return bot

    def create_bot(self, payload: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        conn = get_db_connection()
        if not conn:
            return None

        try:
            cursor = conn.cursor(pymysql.cursors.DictCursor)
            sql = """
                INSERT INTO convoxccs_bot_details (
                    prompt_id, bot_name, campaign_id, provider, models,
                    voice_settings, system_prompt, runtime_prompt, strict_policy,
                    tools, validations, rag_documents, temperature, max_tokens,
                    status, llm_credit_limit, llm_credit_used, stt_credit_limit,
                    stt_credit_used, tts_credit_limit, tts_credit_used, prompt_file,
                    tenant_id
                ) VALUES (
                    %s, %s, %s, %s, %s,
                    %s, %s, %s, %s,
                    %s, %s, %s, %s, %s,
                    %s, %s, %s, %s,
                    %s, %s, %s, %s,
                    %s
                )
            """

            credits = payload.get("credits") or {}
            cursor.execute(
                sql,
                (
                    payload.get("prompt_id"),
                    payload.get("bot_name"),
                    self._normalize_campaign_id(payload.get("campaign_id")),
                    payload.get("provider"),
                    json.dumps(payload.get("models") or {}),
                    json.dumps(payload.get("voice_settings") or {}),
                    payload.get("system_prompt"),
                    payload.get("runtime_prompt"),
                    payload.get("strict_policy"),
                    json.dumps(payload.get("tools") or []),
                    json.dumps(payload.get("validations") or []),
                    json.dumps(payload.get("rag_documents") or []),
                    float(payload.get("temperature") or 0.7),
                    int(payload.get("max_tokens") or 1000),
                    payload.get("status") or "draft",
                    float(credits.get("llm_credit_limit") or 0),
                    float(credits.get("llm_credit_used") or 0),
                    float(credits.get("stt_credit_limit") or 0),
                    float(credits.get("stt_credit_used") or 0),
                    float(credits.get("tts_credit_limit") or 0),
                    float(credits.get("tts_credit_used") or 0),
                    payload.get("prompt_file"),
                    payload.get("tenant_id"),
                ),
            )
            bot_id = cursor.lastrowid
            conn.commit()
            return self.get_bot(bot_id)
        except Exception as e:
            logger.error(f"Error creating bot: {e}", exc_info=True)
            try:
                conn.rollback()
            except Exception:
                pass
            return None
        finally:
            return_db_connection(conn)

    def list_bots(
        self,
        campaign_id: Optional[str] = None,
        provider: Optional[str] = None,
        tenant_id: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        self.ensure_website_sources_column()
        conn = get_db_connection()
        if not conn:
            return []

        try:
            cursor = conn.cursor(pymysql.cursors.DictCursor)
            clauses = []
            params: List[Any] = []

            campaign_id_int = self._normalize_campaign_id(campaign_id)
            if campaign_id_int is not None:
                clauses.append("b.campaign_id = %s")
                params.append(campaign_id_int)

            if provider:
                clauses.append("b.provider = %s")
                params.append(provider)

            if tenant_id:
                # Match bots owned by tenant (b.tenant_id) OR linked via campaign.
                # Bots created without a campaign only have b.tenant_id set.
                clauses.append("(b.tenant_id = %s OR c.tenant_id = %s)")
                params.append(tenant_id)
                params.append(tenant_id)

            where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
            sql = f"""
                SELECT b.bot_id, b.prompt_id, b.bot_name, b.campaign_id, b.provider, b.models,
                       b.voice_settings, b.system_prompt, b.rag_documents, b.website_sources, b.temperature, b.max_tokens,
                       b.status, b.llm_credit_limit, b.llm_credit_used, b.stt_credit_limit,
                       b.stt_credit_used, b.tts_credit_limit, b.tts_credit_used,
                       b.prompt_file, b.created_at, b.updated_at,
                       COALESCE(NULLIF(TRIM(b.tenant_id), ''), c.tenant_id) AS tenant_id
                FROM convoxccs_bot_details b
                LEFT JOIN convoxccs_campaigns c ON c.campaign_id = b.campaign_id
                {where_sql}
                ORDER BY b.bot_id DESC
            """
            cursor.execute(sql, tuple(params))
            rows = cursor.fetchall()
            return [self._row_to_bot(row) for row in rows]
        except Exception as e:
            logger.error(f"Error listing bots: {e}", exc_info=True)
            return []
        finally:
            return_db_connection(conn)

    def get_bot(self, bot_id: int, tenant_id: Optional[str] = None) -> Optional[Dict[str, Any]]:
        self.ensure_website_sources_column()
        conn = get_db_connection()
        if not conn:
            return None

        try:
            cursor = conn.cursor(pymysql.cursors.DictCursor)
            if tenant_id:
                sql = """
                    SELECT
                        b.bot_id, b.prompt_id, b.bot_name, b.campaign_id, b.provider,
                        b.models, b.voice_settings, b.system_prompt, b.runtime_prompt,
                        b.strict_policy, b.tools, b.validations, b.rag_documents, b.website_sources,
                        b.temperature, b.max_tokens, b.status,
                        b.llm_credit_limit, b.llm_credit_used,
                        b.stt_credit_limit, b.stt_credit_used,
                        b.tts_credit_limit, b.tts_credit_used,
                        b.prompt_file, b.created_at, b.updated_at,
                        COALESCE(NULLIF(TRIM(b.tenant_id), ''), c.tenant_id) AS tenant_id
                    FROM convoxccs_bot_details b
                    LEFT JOIN convoxccs_campaigns c ON c.campaign_id = b.campaign_id
                    WHERE b.bot_id = %s
                      AND (b.tenant_id = %s OR c.tenant_id = %s)
                    LIMIT 1
                """
                cursor.execute(sql, (bot_id, tenant_id, tenant_id))
            else:
                sql = """
                    SELECT
                        b.bot_id, b.prompt_id, b.bot_name, b.campaign_id, b.provider,
                        b.models, b.voice_settings, b.system_prompt, b.runtime_prompt,
                        b.strict_policy, b.tools, b.validations, b.rag_documents, b.website_sources,
                        b.temperature, b.max_tokens, b.status,
                        b.llm_credit_limit, b.llm_credit_used,
                        b.stt_credit_limit, b.stt_credit_used,
                        b.tts_credit_limit, b.tts_credit_used,
                        b.prompt_file, b.created_at, b.updated_at,
                        COALESCE(NULLIF(TRIM(b.tenant_id), ''), c.tenant_id) AS tenant_id
                    FROM convoxccs_bot_details b
                    LEFT JOIN convoxccs_campaigns c ON c.campaign_id = b.campaign_id
                    WHERE b.bot_id = %s
                    LIMIT 1
                """
                cursor.execute(sql, (bot_id,))
            row = cursor.fetchone()
            if not row:
                return None
            return self._row_to_bot(row)
        except Exception as e:
            logger.error(f"Error getting bot {bot_id}: {e}", exc_info=True)
            return None
        finally:
            return_db_connection(conn)

    def update_bot(self, bot_id: int, payload: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        conn = get_db_connection()
        if not conn:
            return None

        try:
            updates = []
            params: List[Any] = []

            if "prompt_id" in payload:
                updates.append("prompt_id = %s")
                params.append(payload.get("prompt_id"))
            if "bot_name" in payload:
                updates.append("bot_name = %s")
                params.append(payload.get("bot_name"))
            if "campaign_id" in payload:
                updates.append("campaign_id = %s")
                params.append(self._normalize_campaign_id(payload.get("campaign_id")))
            if "provider" in payload:
                updates.append("provider = %s")
                params.append(payload.get("provider"))
            if "models" in payload:
                updates.append("models = %s")
                params.append(json.dumps(payload.get("models") or {}))
            if "voice_settings" in payload:
                updates.append("voice_settings = %s")
                params.append(json.dumps(payload.get("voice_settings") or {}))
            if "system_prompt" in payload:
                updates.append("system_prompt = %s")
                params.append(payload.get("system_prompt"))
            if "runtime_prompt" in payload:
                updates.append("runtime_prompt = %s")
                params.append(payload.get("runtime_prompt"))
            if "strict_policy" in payload:
                updates.append("strict_policy = %s")
                params.append(payload.get("strict_policy"))
            if "tools" in payload:
                updates.append("tools = %s")
                params.append(json.dumps(payload.get("tools") or []))
            if "validations" in payload:
                updates.append("validations = %s")
                params.append(json.dumps(payload.get("validations") or []))
            if "rag_documents" in payload:
                updates.append("rag_documents = %s")
                params.append(json.dumps(payload.get("rag_documents") or []))
            if "website_sources" in payload:
                updates.append("website_sources = %s")
                params.append(json.dumps(payload.get("website_sources") or []))
            if "temperature" in payload:
                updates.append("temperature = %s")
                params.append(float(payload.get("temperature") or 0.7))
            if "max_tokens" in payload:
                updates.append("max_tokens = %s")
                params.append(int(payload.get("max_tokens") or 1000))
            if "status" in payload:
                updates.append("status = %s")
                params.append(payload.get("status") or "draft")
            if "credits" in payload:
                credits = payload.get("credits") or {}
                if "llm_credit_limit" in credits:
                    updates.append("llm_credit_limit = %s")
                    params.append(float(credits.get("llm_credit_limit") or 0))
                if "llm_credit_used" in credits:
                    updates.append("llm_credit_used = %s")
                    params.append(float(credits.get("llm_credit_used") or 0))
                if "stt_credit_limit" in credits:
                    updates.append("stt_credit_limit = %s")
                    params.append(float(credits.get("stt_credit_limit") or 0))
                if "stt_credit_used" in credits:
                    updates.append("stt_credit_used = %s")
                    params.append(float(credits.get("stt_credit_used") or 0))
                if "tts_credit_limit" in credits:
                    updates.append("tts_credit_limit = %s")
                    params.append(float(credits.get("tts_credit_limit") or 0))
                if "tts_credit_used" in credits:
                    updates.append("tts_credit_used = %s")
                    params.append(float(credits.get("tts_credit_used") or 0))
            if "prompt_file" in payload:
                updates.append("prompt_file = %s")
                params.append(payload.get("prompt_file"))

            if not updates:
                return self.get_bot(bot_id)

            updates.append("updated_at = CURRENT_TIMESTAMP")
            params.append(bot_id)

            sql = f"UPDATE convoxccs_bot_details SET {', '.join(updates)} WHERE bot_id = %s"
            cursor = conn.cursor(pymysql.cursors.DictCursor)
            cursor.execute(sql, tuple(params))
            if cursor.rowcount == 0:
                conn.rollback()
                return None

            conn.commit()
            return self.get_bot(bot_id)
        except Exception as e:
            logger.error(f"Error updating bot {bot_id}: {e}", exc_info=True)
            try:
                conn.rollback()
            except Exception:
                pass
            return None
        finally:
            return_db_connection(conn)

    def delete_bot(self, bot_id: int) -> bool:
        conn = get_db_connection()
        if not conn:
            return False

        try:
            cursor = conn.cursor(pymysql.cursors.DictCursor)
            cursor.execute("DELETE FROM convoxccs_bot_details WHERE bot_id = %s", (bot_id,))
            deleted = cursor.rowcount > 0
            conn.commit()
            return deleted
        except Exception as e:
            logger.error(f"Error deleting bot {bot_id}: {e}", exc_info=True)
            try:
                conn.rollback()
            except Exception:
                pass
            return False
        finally:
            return_db_connection(conn)

    def upload_documents(self, bot_id: int, documents: List[str]) -> Optional[Dict[str, Any]]:
        bot = self.get_bot(bot_id)
        if not bot:
            return None

        existing_docs = bot.get("rag_documents") or []
        merged: List[Any] = []
        seen: set[str] = set()

        def doc_key(item: Any) -> str:
            if isinstance(item, dict):
                return str(item.get("stored") or item.get("name") or item.get("original") or "")
            return str(item or "")

        for item in existing_docs + documents:
            key = doc_key(item)
            if not key or key in seen:
                continue
            seen.add(key)
            merged.append(item)
        return self.update_bot(bot_id, {"rag_documents": merged})
