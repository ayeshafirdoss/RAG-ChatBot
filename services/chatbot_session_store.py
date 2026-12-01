"""Redis-backed active chatbot sessions with DB persistence on close."""
from __future__ import annotations

import json
import logging
import os
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional

from repositories.chatbot_history_repository import ChatbotHistoryRepository
from services.chatbot_billing import apply_ai_query_price
from services.redis_service import get_redis_service

logger = logging.getLogger(__name__)

_SESSION_PREFIX = "chatbot:session:"
# Active chats live in Redis for 12 hours; each message refreshes the TTL.
_SESSION_TTL_SECONDS = int(os.getenv("CHATBOT_SESSION_TTL_SECONDS", str(12 * 3600)))
_SESSION_SWEEP_SECONDS = int(os.getenv("CHATBOT_SESSION_SWEEP_SECONDS", "900"))


class ChatbotSessionStore:
    def __init__(self) -> None:
        self._redis = get_redis_service()
        self._history_repo = ChatbotHistoryRepository()

    @property
    def session_ttl_seconds(self) -> int:
        return _SESSION_TTL_SECONDS

    @property
    def sweep_interval_seconds(self) -> int:
        return _SESSION_SWEEP_SECONDS

    def _key(self, session_id: str) -> str:
        return f"{_SESSION_PREFIX}{session_id}"

    @staticmethod
    def _parse_iso(value: Any) -> Optional[datetime]:
        if value is None:
            return None
        if isinstance(value, datetime):
            return value
        text = str(value).strip()
        if not text:
            return None
        if text.endswith("Z"):
            text = text[:-1]
        try:
            return datetime.fromisoformat(text)
        except ValueError:
            return None

    def get_session(self, session_id: str) -> Optional[Dict[str, Any]]:
        if not session_id:
            return None
        try:
            raw = self._redis.client.get(self._key(session_id))
            if not raw:
                return None
            return json.loads(raw)
        except Exception as exc:
            logger.warning("Redis get chatbot session failed session_id=%s: %s", session_id, exc)
            return None

    def save_session(self, session: Dict[str, Any]) -> bool:
        session_id = session.get("session_id")
        if not session_id:
            return False
        session["updated_at"] = datetime.utcnow().isoformat() + "Z"
        try:
            self._redis.client.setex(
                self._key(session_id),
                _SESSION_TTL_SECONDS,
                json.dumps(session),
            )
            return True
        except Exception as exc:
            logger.warning("Redis save chatbot session failed session_id=%s: %s", session_id, exc)
            return False

    def delete_session(self, session_id: str) -> None:
        if not session_id:
            return
        try:
            self._redis.client.delete(self._key(session_id))
        except Exception as exc:
            logger.warning("Redis delete chatbot session failed session_id=%s: %s", session_id, exc)

    def _persist_session(self, session: Dict[str, Any], *, status: str) -> bool:
        session["status"] = status
        if not session.get("ended_at"):
            session["ended_at"] = datetime.utcnow().isoformat() + "Z"

        if not session.get("turns"):
            return True

        cached = None
        try:
            cached = self._redis.client.get(f"pricing:{session.get('tenant_id')}")
        except Exception as exc:
            logger.warning("AI query price cache read failed: %s", exc)
        apply_ai_query_price(session, cached)
        persisted = self._history_repo.insert_closed_session(session)
        if not persisted:
            logger.error(
                "Failed to persist chatbot session_id=%s to database (status=%s)",
                session.get("session_id"),
                status,
            )
        return persisted

    def _archive_session(self, session: Dict[str, Any], *, status: str) -> bool:
        session_id = str(session.get("session_id") or "")
        if not session_id:
            return False
        ok = self._persist_session(session, status=status)
        self.delete_session(session_id)
        return ok

    def create_session(
        self,
        *,
        session_id: str,
        tenant_id: str,
        bot_id: int,
        bot_name: Optional[str] = None,
        interaction_mode: Optional[str] = None,
        embed_key: Optional[str] = None,
    ) -> Dict[str, Any]:
        now = datetime.utcnow().isoformat() + "Z"
        session = {
            "session_id": session_id,
            "tenant_id": tenant_id,
            "bot_id": bot_id,
            "bot_name": bot_name,
            "interaction_mode": interaction_mode,
            "embed_key": str(embed_key or ""),
            "status": "active",
            "started_at": now,
            "updated_at": now,
            "turns": [],
            "message_log": [],
            "query_count": 0,
            "total_tokens": 0,
            "aggregate_metrics": {
                "stt_ms": 0,
                "prompt_ms": 0,
                "llm_ms": 0,
                "tts_ms": 0,
            },
        }
        self.save_session(session)
        return session

    def append_turn(
        self,
        session: Dict[str, Any],
        *,
        user_message: str,
        user_input_type: str,
        bot_response: str,
        bot_response_time_ms: int,
        metrics: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        now = datetime.utcnow().isoformat() + "Z"
        turn_no = len(session.get("turns") or []) + 1
        turn = {
            "turn": turn_no,
            "user_response": user_message,
            "user_response_time": now,
            "user_input_type": user_input_type,
            "bot_response": bot_response,
            "bot_response_time": now,
            "bot_response_time_ms": bot_response_time_ms,
            "metrics": metrics or {},
        }
        session.setdefault("turns", []).append(turn)
        session.setdefault("message_log", []).append({"role": "user", "content": user_message})
        session.setdefault("message_log", []).append({"role": "assistant", "content": bot_response})
        if len(session["message_log"]) > 40:
            session["message_log"] = session["message_log"][-40:]

        tokens = int((metrics or {}).get("tokens") or 0)
        session["total_tokens"] = int(session.get("total_tokens") or 0) + tokens

        agg = session.setdefault("aggregate_metrics", {})
        for key in ("stt_ms", "prompt_ms", "llm_ms", "tts_ms", "prompt_tokens", "completion_tokens"):
            agg[key] = int(agg.get(key) or 0) + int((metrics or {}).get(key) or 0)
        model = str((metrics or {}).get("model") or "").strip()
        if model:
            session["llm_model"] = model
        session["query_count"] = int(session.get("query_count") or 0) + 1

        self.save_session(session)
        return session

    def close_session(
        self,
        session_id: str,
        *,
        tenant_id: str,
        bot_id: int,
        interaction_mode: Optional[str] = None,
        status: str = "closed",
    ) -> bool:
        session = self.get_session(session_id)
        if not session:
            return False
        if session.get("tenant_id") != tenant_id or int(session.get("bot_id") or 0) != int(bot_id):
            return False

        if interaction_mode:
            session["interaction_mode"] = interaction_mode

        archived = self._archive_session(session, status=status)
        if not archived and session.get("turns"):
            return False
        return {
            "query_count": int(session.get("query_count") or 0),
            "rate": session.get("query_rate"),
            "amount": session.get("query_amount"),
        }

    def flush_expired_sessions(self) -> int:
        """
        Move idle/expired Redis sessions to MySQL.

        A session is flushed when either:
        - it has been inactive for the full TTL window (12 hours by default), or
        - its Redis TTL is about to expire (safety net before Redis deletes the key).
        """
        flushed = 0
        now = datetime.utcnow()
        idle_cutoff = now - timedelta(seconds=_SESSION_TTL_SECONDS)
        ttl_safety_seconds = max(120, min(600, _SESSION_SWEEP_SECONDS))

        try:
            for key in self._redis.client.scan_iter(match=f"{_SESSION_PREFIX}*", count=100):
                try:
                    raw = self._redis.client.get(key)
                    if not raw:
                        continue

                    session = json.loads(raw)
                    session_id = str(session.get("session_id") or "")
                    if not session_id:
                        continue

                    updated_at = self._parse_iso(session.get("updated_at"))
                    ttl = int(self._redis.client.ttl(key))

                    inactive_too_long = updated_at is not None and updated_at <= idle_cutoff
                    ttl_expiring = ttl >= 0 and ttl <= ttl_safety_seconds

                    if not inactive_too_long and not ttl_expiring:
                        continue

                    status = "expired" if inactive_too_long or ttl_expiring else "closed"
                    if self._archive_session(session, status=status):
                        flushed += 1
                        logger.info(
                            "Archived chatbot session_id=%s to MySQL (status=%s, ttl=%s)",
                            session_id,
                            status,
                            ttl,
                        )
                except Exception as exc:
                    logger.warning("Failed to flush chatbot session key=%s: %s", key, exc)
        except Exception as exc:
            logger.error("Chatbot session sweep failed: %s", exc, exc_info=True)

        if flushed:
            logger.info("Chatbot session sweep archived %s session(s) to MySQL", flushed)
        return flushed

    def flush_all_sessions(self, *, status: str = "expired") -> int:
        """Archive every remaining Redis session (used on API shutdown)."""
        flushed = 0
        try:
            for key in self._redis.client.scan_iter(match=f"{_SESSION_PREFIX}*", count=100):
                try:
                    raw = self._redis.client.get(key)
                    if not raw:
                        continue
                    session = json.loads(raw)
                    session_id = str(session.get("session_id") or "")
                    if not session_id:
                        continue
                    if session.get("turns"):
                        if self._archive_session(session, status=status):
                            flushed += 1
                    else:
                        self.delete_session(session_id)
                except Exception as exc:
                    logger.warning("Failed to archive chatbot session key=%s: %s", key, exc)
        except Exception as exc:
            logger.error("Chatbot flush-all failed: %s", exc, exc_info=True)
        return flushed

    def list_message_log(self, session: Dict[str, Any]) -> List[Dict[str, str]]:
        return list(session.get("message_log") or [])


_store: Optional[ChatbotSessionStore] = None


def get_chatbot_session_store() -> ChatbotSessionStore:
    global _store
    if _store is None:
        _store = ChatbotSessionStore()
    return _store
