"""Repository for tts_voices table."""
from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional

import pymysql

from repositories.db_helper import get_db_connection, return_db_connection
from utils.datetime_utc import to_utc_iso

logger = logging.getLogger(__name__)


class VoiceRepository:
    def _row_to_dict(self, row: Dict[str, Any]) -> Dict[str, Any]:
        return {
            "id": row.get("id"),
            "voice_id": row.get("voice_id"),
            "provider_name": row.get("provider_name"),
            "voice_name": row.get("voice_name"),
            "renamed_voice": row.get("renamed_voice"),
            "language": row.get("language") or "en-IN",
            "tts_model": row.get("tts_model"),
            "description": row.get("description"),
            "status": row.get("status") or "active",
            "sort_order": int(row.get("sort_order") or 0),
            "created_at": to_utc_iso(row.get("created_at")),
            "updated_at": to_utc_iso(row.get("updated_at")),
        }

    def list_voices(self, active_only: bool = True) -> List[Dict[str, Any]]:
        conn = get_db_connection()
        if not conn:
            return []
        try:
            cursor = conn.cursor(pymysql.cursors.DictCursor)
            where = "WHERE status = 'active'" if active_only else ""
            cursor.execute(
                f"""
                SELECT id, voice_id, provider_name, voice_name, renamed_voice,
                       language, tts_model, description, status, sort_order,
                       created_at, updated_at
                FROM convoxccs_tts_voices
                {where}
                ORDER BY sort_order ASC, renamed_voice ASC
                """
            )
            return [self._row_to_dict(row) for row in cursor.fetchall()]
        except Exception as exc:
            logger.error("Error listing tts_voices: %s", exc, exc_info=True)
            return []
        finally:
            return_db_connection(conn)

    def get_by_voice_id(self, voice_id: str) -> Optional[Dict[str, Any]]:
        conn = get_db_connection()
        if not conn:
            return None
        try:
            cursor = conn.cursor(pymysql.cursors.DictCursor)
            cursor.execute(
                """
                SELECT id, voice_id, provider_name, voice_name, renamed_voice,
                       language, tts_model, description, status, sort_order,
                       created_at, updated_at
                FROM convoxccs_tts_voices WHERE LOWER(voice_id) = LOWER(%s)
                LIMIT 1
                """,
                (str(voice_id).strip(),),
            )
            row = cursor.fetchone()
            return self._row_to_dict(row) if row else None
        except Exception as exc:
            logger.error("Error getting voice %s: %s", voice_id, exc, exc_info=True)
            return None
        finally:
            return_db_connection(conn)

    def get_by_voice_name(self, voice_name: str) -> Optional[Dict[str, Any]]:
        conn = get_db_connection()
        if not conn:
            return None
        try:
            cursor = conn.cursor(pymysql.cursors.DictCursor)
            cursor.execute(
                """
                SELECT id, voice_id, provider_name, voice_name, renamed_voice,
                       language, tts_model, description, status, sort_order,
                       created_at, updated_at
                FROM convoxccs_tts_voices WHERE voice_name = %s AND status = 'active'
                LIMIT 1
                """,
                (str(voice_name).strip(),),
            )
            row = cursor.fetchone()
            return self._row_to_dict(row) if row else None
        except Exception as exc:
            logger.error("Error getting voice by name %s: %s", voice_name, exc, exc_info=True)
            return None
        finally:
            return_db_connection(conn)

    def create_voice(self, payload: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        conn = get_db_connection()
        if not conn:
            return None
        try:
            cursor = conn.cursor(pymysql.cursors.DictCursor)
            cursor.execute(
                """
                INSERT INTO convoxccs_tts_voices (
                    voice_id, provider_name, voice_name, renamed_voice,
                    language, tts_model, description, status, sort_order
                ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    payload.get("voice_id"),
                    payload.get("provider_name"),
                    payload.get("voice_name"),
                    payload.get("renamed_voice"),
                    payload.get("language") or "en-IN",
                    payload.get("tts_model"),
                    payload.get("description"),
                    payload.get("status") or "active",
                    int(payload.get("sort_order") or 0),
                ),
            )
            conn.commit()
            return self.get_by_voice_id(str(payload.get("voice_id")))
        except Exception as exc:
            logger.error("Error creating voice: %s", exc, exc_info=True)
            try:
                conn.rollback()
            except Exception:
                pass
            return None
        finally:
            return_db_connection(conn)

    def update_voice(self, voice_id: str, payload: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        conn = get_db_connection()
        if not conn:
            return None
        field_map = {
            "provider_name": "provider_name",
            "voice_name": "voice_name",
            "renamed_voice": "renamed_voice",
            "language": "language",
            "tts_model": "tts_model",
            "description": "description",
            "status": "status",
            "sort_order": "sort_order",
        }
        updates = []
        params: List[Any] = []
        for key, column in field_map.items():
            if key in payload:
                updates.append(f"{column} = %s")
                params.append(payload[key])
        if not updates:
            return self.get_by_voice_id(voice_id)
        params.append(voice_id)
        try:
            cursor = conn.cursor(pymysql.cursors.DictCursor)
            cursor.execute(
                f"UPDATE convoxccs_tts_voices SET {', '.join(updates)} WHERE voice_id = %s",
                tuple(params),
            )
            if cursor.rowcount == 0:
                conn.rollback()
                return None
            conn.commit()
            return self.get_by_voice_id(voice_id)
        except Exception as exc:
            logger.error("Error updating voice %s: %s", voice_id, exc, exc_info=True)
            try:
                conn.rollback()
            except Exception:
                pass
            return None
        finally:
            return_db_connection(conn)

    def delete_voice(self, voice_id: str) -> bool:
        conn = get_db_connection()
        if not conn:
            return False
        try:
            cursor = conn.cursor(pymysql.cursors.DictCursor)
            cursor.execute("DELETE FROM convoxccs_tts_voices WHERE voice_id = %s", (voice_id,))
            deleted = cursor.rowcount > 0
            conn.commit()
            return deleted
        except Exception as exc:
            logger.error("Error deleting voice %s: %s", voice_id, exc, exc_info=True)
            try:
                conn.rollback()
            except Exception:
                pass
            return False
        finally:
            return_db_connection(conn)
