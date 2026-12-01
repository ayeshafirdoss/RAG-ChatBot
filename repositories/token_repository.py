import logging
import json
from typing import Optional

import pymysql

from repositories.db_helper import get_db_connection, return_db_connection

logger = logging.getLogger(__name__)


class TokenRepository:
    def upsert_tokens(
        self,
        module_id: str,
        access_token: Optional[str],
        refresh_token: Optional[str],
        status: str = "unknown",
        tenant_id: Optional[str] = None,
        user_id: Optional[int] = None,
        user_email: Optional[str] = None,
        active: Optional[bool] = None,
        user_details_json: Optional[dict] = None,
    ) -> None:
        if not module_id:
            return

        conn = get_db_connection()
        if not conn:
            return

        try:
            cursor = conn.cursor(pymysql.cursors.DictCursor)
            user_details_value = None
            if user_details_json is not None:
                try:
                    user_details_value = json.dumps(user_details_json)
                except Exception:
                    user_details_value = None
            sql = """
                INSERT INTO convoxccs_user_token_store (
                    module_id, access_token, refresh_token, status,
                    tenant_id, user_id, user_email, active, user_details_json
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                ON DUPLICATE KEY UPDATE
                    access_token = VALUES(access_token),
                    refresh_token = VALUES(refresh_token),
                    status = VALUES(status),
                    tenant_id = VALUES(tenant_id),
                    user_id = VALUES(user_id),
                    user_email = VALUES(user_email),
                    active = VALUES(active),
                    user_details_json = VALUES(user_details_json),
                    updated_at = CURRENT_TIMESTAMP()
            """
            cursor.execute(
                sql,
                (
                    module_id,
                    access_token,
                    refresh_token,
                    status,
                    tenant_id,
                    user_id,
                    user_email,
                    1 if active else 0 if active is not None else None,
                    user_details_value,
                ),
            )
            conn.commit()
        except Exception as e:
            logger.error("Failed to upsert tokens: %s", e, exc_info=True)
            try:
                conn.rollback()
            except Exception:
                pass
        finally:
            return_db_connection(conn)
    def delete_by_module_id(self, module_id: str) -> None:
        if not module_id:
            return
        conn = get_db_connection()
        if not conn:
            return
        try:
            cursor = conn.cursor(pymysql.cursors.DictCursor)
            cursor.execute("DELETE FROM convoxccs_user_token_store WHERE module_id = %s", (module_id,))
            conn.commit()
        except Exception as e:
            logger.error("Failed to delete tokens: %s", e, exc_info=True)
            try:
                conn.rollback()
            except Exception:
                pass
        finally:
            return_db_connection(conn)
    def get_by_module_id(self, module_id: str):
        if not module_id:
            return None
        conn = get_db_connection()
        if not conn:
            return None
        try:
            cursor = conn.cursor(pymysql.cursors.DictCursor)
            cursor.execute("SELECT * FROM convoxccs_user_token_store WHERE module_id = %s LIMIT 1", (module_id,))
            return cursor.fetchone()
        except Exception as e:
            logger.error("Failed to get token store: %s", e, exc_info=True)
            return None
        finally:
            return_db_connection(conn)
