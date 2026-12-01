
import asyncio
import logging
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional, Dict, Any
import aiohttp
from repositories.call_repository import CallRepository
from repositories.webhook_repository import WebhookRepository
from utils.config import (
    get_config,
    get_recording_public_base_url,
    get_webhook_logger_host,
    get_webhook_logger_port,
)

logger = logging.getLogger(__name__)

_PROJECT_ROOT = Path(__file__).resolve().parents[1]


def build_recording_callback_fields(recording_path: Optional[str] = None) -> Dict[str, str]:
    """Map on-disk recording path → callback fields (recording_url / record_file).

    Base URL comes from config/servers.yaml → recording.public_base_url
    Example:
      disk: /var/www/html/livekit/Incoming/recordings/tenant/.../call.wav
      url:  https://convoxbots.deepijatel.in/livekit/Incoming/recordings/tenant/.../call.wav
    """
    path = str(recording_path or "").strip()
    if not path:
        return {
            "recording_url": "",
            "record_file": "not_available",
            "recording_status": "not_available",
        }

    if path.startswith("http://") or path.startswith("https://"):
        # Repair legacy shared URLs that dropped the Incoming/ segment.
        fixed = path.replace(
            "/livekit/recordings/",
            "/livekit/Incoming/recordings/",
            1,
        ) if (
            "/livekit/recordings/" in path
            and "/livekit/Incoming/recordings/" not in path
        ) else path
        return {
            "recording_url": fixed,
            "record_file": fixed,
            "recording_status": "available",
        }

    normalized = path.replace("\\", "/").lstrip("./")
    root = str(_PROJECT_ROOT.resolve()).replace("\\", "/").rstrip("/")
    if normalized.startswith(root + "/"):
        rel = normalized[len(root) + 1 :]
    elif normalized.startswith("Incoming/recordings/"):
        # Relative path from agent finalize — keep Incoming/ (do NOT match
        # the inner "/recordings/" substring or Incoming/ is stripped).
        rel = normalized
    elif normalized.startswith("/Incoming/recordings/"):
        rel = normalized.lstrip("/")
    else:
        rel = None
        # Prefer Incoming marker before bare /recordings/
        for marker in ("/Incoming/recordings/",):
            idx = normalized.find(marker)
            if idx >= 0:
                rel = normalized[idx + 1 :]
                break
        if rel is None:
            # Egress / top-level recordings only (not under Incoming/)
            idx = normalized.find("/recordings/")
            if idx >= 0 and "/Incoming/recordings/" not in normalized:
                rel = normalized[idx + 1 :]
        if not rel:
            rel = normalized.lstrip("/")

    # Guard: never emit recordings/... when path was Incoming/recordings/...
    if (
        rel.startswith("recordings/")
        and not rel.startswith("Incoming/recordings/")
        and ("Incoming/recordings/" in normalized or normalized.startswith("Incoming/"))
    ):
        rel = "Incoming/" + rel

    base = (get_recording_public_base_url() or "").strip().rstrip("/")
    # Avoid duplicating a leading project segment if base already ends with /livekit
    # and rel already starts with livekit/
    if base.endswith("/livekit") and rel.startswith("livekit/"):
        rel = rel[len("livekit/") :]
    recording_url = f"{base}/{rel}" if base else rel
    return {
        "recording_url": recording_url,
        "record_file": rel,
        "recording_status": "available",
    }


def _truthy(value: Any, default: bool = False) -> bool:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    return str(value).strip().lower() in {"1", "true", "yes", "y", "on"}


def get_cdr_mirror_webhook_config() -> Dict[str, Any]:
    """Optional secondary callback for completed CDR payloads."""
    cfg: Dict[str, Any] = {}
    try:
        raw_cfg = get_config() or {}
        raw_mirror = raw_cfg.get("cdr_mirror_webhook", {})
        if isinstance(raw_mirror, dict):
            cfg.update(raw_mirror)
    except Exception:
        pass

    env_url = (os.environ.get("CDR_MIRROR_WEBHOOK_URL") or "").strip()
    if env_url:
        cfg["url"] = env_url
    env_enabled = os.environ.get("CDR_MIRROR_WEBHOOK_ENABLED")
    if env_enabled is not None:
        cfg["enabled"] = _truthy(env_enabled)
    return cfg


class WebhookService:
    
    def __init__(self):
        self.webhook_repository = WebhookRepository()
        self.call_repository = CallRepository()
        self._sent_webhook_statuses: Dict[str, set] = {}
        self._webhook_lock: Optional[asyncio.Lock] = None
    
    def _get_webhook_lock(self):
        if self._webhook_lock is None:
            try:
                self._webhook_lock = asyncio.Lock()
            except RuntimeError:
                self._webhook_lock = asyncio.Lock()
        return self._webhook_lock
    
    def _format_timestamp(self, value: Any) -> Optional[str]:
        if value is None:
            return None

        if isinstance(value, datetime):
            if value.tzinfo is None:
                value = value.replace(tzinfo=timezone.utc)
            return value.astimezone(timezone.utc).isoformat()

        if isinstance(value, str):
            text = value.strip()
            if not text:
                return None
            if text.endswith("Z"):
                text = text[:-1] + "+00:00"
            try:
                parsed = datetime.fromisoformat(text)
                if parsed.tzinfo is None:
                    parsed = parsed.replace(tzinfo=timezone.utc)
                return parsed.astimezone(timezone.utc).isoformat()
            except ValueError:
                return text

        return str(value)

    async def _resolve_call_timestamps(
        self,
        call_sid: str,
        status: str,
        start_time: Optional[Any] = None,
        end_time: Optional[Any] = None,
    ) -> Dict[str, Optional[str]]:
        terminal_statuses = {"completed", "failed", "no-answer", "busy", "disconnected"}

        resolved_start_time = self._format_timestamp(start_time)
        resolved_end_time = self._format_timestamp(end_time)

        if not call_sid:
            return {
                "start_time": resolved_start_time or self._format_timestamp(datetime.now(timezone.utc)),
                "end_time": resolved_end_time if status in terminal_statuses else None,
            }

        try:
            live_call = await self.call_repository.get_live_call(call_sid)
        except Exception as exc:
            logger.debug(f"Could not load live call for timestamp resolution: {exc}")
            live_call = None

        if live_call and resolved_start_time is None:
            resolved_start_time = self._format_timestamp(
                live_call.get("call_start") or live_call.get("created_datetime")
            )

        if live_call and status in terminal_statuses and resolved_end_time is None:
            resolved_end_time = self._format_timestamp(live_call.get("call_end"))

        if resolved_start_time is None:
            resolved_start_time = self._format_timestamp(datetime.now(timezone.utc))

        if status in terminal_statuses and resolved_end_time is None:
            resolved_end_time = self._format_timestamp(datetime.now(timezone.utc))

        return {
            "start_time": resolved_start_time,
            "end_time": resolved_end_time if status in terminal_statuses else None,
        }

    async def send_to_webhook_logger(self, payload: Dict[str, Any]):
        # Best-effort local webhook logger (optional). Reads host/port from config.yaml.
        host = get_webhook_logger_host() or "127.0.0.1"
        if host == "0.0.0.0":
            host = "127.0.0.1"
        port = get_webhook_logger_port() or 9802
        webhook_logger_url = f"http://{host}:{port}/webhook/log"
        timeout = aiohttp.ClientTimeout(total=2)
        
        try:
            async with aiohttp.ClientSession(timeout=timeout) as session:
                async with session.post(
                    webhook_logger_url,
                    json=payload,
                    headers={"Content-Type": "application/json"}
                ) as response:
                    if response.status == 200:
                        logger.debug(f"Webhook logged successfully: {payload.get('call_status', 'unknown')} for call {payload.get('call_uuid', 'unknown')}")
                    else:
                        logger.debug(f"Webhook logger returned status {response.status}")
        except Exception as e:
            logger.debug(f"Webhook logger not available or error: {e}")

    async def send_to_cdr_mirror_webhook(self, payload: Dict[str, Any]) -> None:
        """Best-effort secondary CDR callback for completed calls."""
        event = str(payload.get("event") or "").strip().lower()
        status = str(payload.get("call_status") or "").strip().upper()
        if event != "call_ended" and status != "COMPLETED":
            return

        cfg = get_cdr_mirror_webhook_config()
        if not _truthy(cfg.get("enabled"), default=False):
            return
        url = str(cfg.get("url") or "").strip()
        if not url:
            return

        try:
            timeout_ms = int(cfg.get("timeout_ms") or 10000)
        except (TypeError, ValueError):
            timeout_ms = 10000

        timeout = aiohttp.ClientTimeout(total=max(timeout_ms, 1000) / 1000.0)
        try:
            async with aiohttp.ClientSession(timeout=timeout) as session:
                async with session.post(
                    url,
                    json=payload,
                    headers={"Content-Type": "application/json"},
                ) as response:
                    body = await response.text()
                    if 200 <= response.status < 300:
                        logger.info(
                            "CDR mirror webhook sent call_sid=%s url=%s status=%s",
                            payload.get("call_uuid"),
                            url,
                            response.status,
                        )
                    else:
                        logger.warning(
                            "CDR mirror webhook returned status=%s call_sid=%s body=%s",
                            response.status,
                            payload.get("call_uuid"),
                            body[:1000],
                        )
        except Exception as exc:
            logger.warning(
                "CDR mirror webhook failed call_sid=%s url=%s error=%s",
                payload.get("call_uuid"),
                url,
                exc,
            )
    
    async def send_webhook(
        self,
        webhook_url: str,
        call_sid: str,
        account_sid: str,
        from_number: str,
        to_number: str,
        status: str,
        error_code: Optional[str] = None,
        error_message: Optional[str] = None,
        reason: Optional[str] = None,
        retry_count: int = 0,
        custom_field: Optional[Dict[str, Any]] = None,
        start_time: Optional[Any] = None,
        end_time: Optional[Any] = None,
        call_type: Optional[str] = None,
        recording_url: Optional[str] = None,
        record_file: Optional[str] = None,
        recording_status: Optional[str] = None,
    ):
        if retry_count == 0:
            lock = self._get_webhook_lock()
            async with lock:
                if call_sid not in self._sent_webhook_statuses:
                    self._sent_webhook_statuses[call_sid] = set()

                if status in self._sent_webhook_statuses[call_sid]:
                    logger.debug(f"Webhook for status '{status}' already sent for call {call_sid}, skipping")
                    return

                self._sent_webhook_statuses[call_sid].add(status)

        max_retries = 3
        timeout = aiohttp.ClientTimeout(total=5)
        
        event_map = {
            "queued": ("call_queued", "QUEUED"),
            "initiated": ("call_initiated", "INITIATED"),
            "ringing": ("call_ringing", "RINGING"),
            "answered": ("call_answered", "ANSWERED"),
            "completed": ("call_ended", "COMPLETED"),
            "failed": ("call_ended", "FAILED"),
            "no-answer": ("call_ended", "NO_ANSWER"),
            "busy": ("call_ended", "BUSY"),
            "disconnected": ("call_ended", "DISCONNECTED"),
            "websocket-failed": ("call_ended", "FAILED"),
            "websocket_connection_closed": ("call_ended", "FAILED"),
        }
        
        event, call_status = event_map.get(status, ("call_ended", "UNKNOWN"))
        
        hangup_cause_map = {
            "no-answer": "NO_USER_RESPONSE",
            "completed": "NORMAL_CLEARING",
            "busy": "USER_BUSY",
            "failed": "CALL_REJECTED",
            "disconnected": "NORMAL_CLEARING",
            "websocket-failed": "CALL_REJECTED",
            "websocket_connection_closed": "CALL_REJECTED",
            "timeout": "NO_USER_RESPONSE",
            "participant_disconnected": "NORMAL_CLEARING",
            "callended": "NORMAL_CLEARING",
            "customer_requested": "NORMAL_CLEARING",
            "sip_call_creation_failed": "CALL_REJECTED"
        }
        hangup_cause = hangup_cause_map.get(reason or status, None)
        
        platform_agent_id = ""
        public_key = ""
        if custom_field:
            if isinstance(custom_field, dict):
                platform_agent_id = custom_field.get("platform_agent_id", "")
                public_key = custom_field.get("public_key", "")
            else:
                platform_agent_id = getattr(custom_field, "platform_agent_id", "") or ""
                public_key = getattr(custom_field, "public_key", "") or ""
        
        timestamps = await self._resolve_call_timestamps(call_sid, status, start_time=start_time, end_time=end_time)
        duration = None
        if timestamps.get("start_time") and timestamps.get("end_time"):
            try:
                start = datetime.fromisoformat(timestamps["start_time"])
                end = datetime.fromisoformat(timestamps["end_time"])

                diff = end - start
                total_seconds = int(diff.total_seconds())

                hours, remainder = divmod(total_seconds, 3600)
                minutes, seconds = divmod(remainder, 60)

                duration = f"{hours:02d}:{minutes:02d}:{seconds:02d}"
            except Exception:
                duration = None

        custom_field_payload: Optional[Dict[str, Any]] = None
        if custom_field:
            if isinstance(custom_field, dict):
                custom_field_payload = {
                    str(k): v for k, v in custom_field.items() if v is not None and str(v).strip()
                }
            elif hasattr(custom_field, "model_dump"):
                custom_field_payload = custom_field.model_dump()
            elif hasattr(custom_field, "dict"):
                custom_field_payload = custom_field.dict()

        rec_fields = build_recording_callback_fields(recording_url or record_file)
        if recording_status:
            rec_fields["recording_status"] = recording_status
        if record_file and str(record_file).strip() and str(record_file).strip() != "not_available":
            rec_fields["record_file"] = str(record_file).strip()
        if recording_url and str(recording_url).strip():
            # Prefer explicit recording_url (may already be HTTP); rebuild if it's a path.
            rebuilt = build_recording_callback_fields(recording_url)
            rec_fields["recording_url"] = rebuilt["recording_url"]
            if rebuilt["recording_status"] == "available":
                rec_fields["recording_status"] = "available"
                if rec_fields.get("record_file") in (None, "", "not_available"):
                    rec_fields["record_file"] = rebuilt["record_file"]

        payload = {
            "event": event,
            "client_id": account_sid,
            "call_uuid": call_sid,
            "from_number": from_number,
            "to_number": to_number,
            "start_time": timestamps["start_time"],
            "end_time": timestamps["end_time"],
            "call_status": call_status,
            "hangup_cause": hangup_cause,
            "record_file": rec_fields["record_file"],
            "recording_url": rec_fields["recording_url"] or None,
            "sample_rate": "8000",
            "recording_status": rec_fields["recording_status"],
            "duration": duration,
            "calling_type": call_type,
        }
        if platform_agent_id:
            payload["platform_agent_id"] = platform_agent_id
        if public_key:
            payload["public_key"] = public_key
        if custom_field_payload:
            payload["custom_field"] = custom_field_payload
        
        # Add error_code and error_message to payload if present
        if error_code:
            payload["error_code"] = error_code
        if error_message:
            payload["error_message"] = error_message
        
        if retry_count == 0:
            asyncio.create_task(self.send_to_webhook_logger(payload))

        # Create DB log BEFORE sending (attempt 0 only), then update with final response.
        retry_count=0
        if retry_count == 0:
            await self.webhook_repository.create_webhook_log(
                call_sid=call_sid,
                webhook_url=webhook_url or "",
                event_type=event,
                call_status=call_status,
                payload=payload,
                response_code=None,
                response_body=None,
                retry_count=0,
            )

        # No webhook URL provided: nothing to send, but we still keep the (attempt 0) DB log.
        if not webhook_url:
            await self.send_to_cdr_mirror_webhook(payload)
            await self._maybe_invoke_call_end_api(
                status=status,
                call_sid=call_sid,
                account_sid=account_sid,
                from_number=from_number,
                to_number=to_number,
                custom_field=custom_field,
            )
            return payload

        final_response_code: Optional[int] = None
        final_response_body: Optional[str] = None
        attempts_used = 0

        for attempt in range(0, max_retries + 1):
            attempts_used = attempt
            try:
                async with aiohttp.ClientSession(timeout=timeout) as session:
                    async with session.post(
                        webhook_url,
                        json=payload,
                        headers={"Content-Type": "application/json"},
                    ) as response:
                        final_response_code = response.status
                        try:
                            final_response_body = await response.text()
                        except Exception:
                            final_response_body = None

                        if response.status == 200:
                            logger.info(f"Webhook sent successfully: {status} for call {call_sid}")
                            break

                        response_text = final_response_body or ""
                        logger.warning(
                            "Webhook returned status %s for status=%s call_sid=%s response_body=%s",
                            response.status,
                            status,
                            call_sid,
                            response_text[:1000],
                        )
            except asyncio.TimeoutError:
                logger.warning(f"Webhook timeout: {status} for call {call_sid}")
                final_response_code = 408
                final_response_body = None
            except Exception as e:
                logger.error(f"Error sending webhook: {e} - {status} for call {call_sid}")
                final_response_code = 500
                final_response_body = str(e)

            if attempt < max_retries:
                await asyncio.sleep(2 ** attempt)

        # Update attempt-0 row with final response + retry count.
        if retry_count == 0 and final_response_code is not None:
            await self.webhook_repository.update_webhook_log(
                call_sid=call_sid,
                event_type=event,
                response_code=final_response_code,
                response_body=final_response_body,
                retry_count=attempts_used,
            )

        await self.send_to_cdr_mirror_webhook(payload)

        await self._maybe_invoke_call_end_api(
            status=status,
            call_sid=call_sid,
            account_sid=account_sid,
            from_number=from_number,
            to_number=to_number,
            custom_field=custom_field,
            duration=duration,
        )

        return payload

    async def _maybe_invoke_call_end_api(
        self,
        *,
        status: str,
        call_sid: str,
        account_sid: str,
        from_number: str,
        to_number: str,
        custom_field: Optional[Dict[str, Any]] = None,
        duration: Optional[Any] = None,
    ) -> None:
        try:
            from services.call_end_api_service import get_call_end_api_service

            await get_call_end_api_service().invoke_if_configured(
                status=status,
                call_sid=call_sid,
                from_number=from_number,
                to_number=to_number,
                account_sid=account_sid,
                custom_field=custom_field if isinstance(custom_field, dict) else None,
                duration=duration,
            )
        except Exception as exc:
            logger.debug("Call-end API invoke skipped/failed: %s", exc)
