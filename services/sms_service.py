"""Thin SMS sender for connect-by-name OTP (Telsp pushapi)."""

from __future__ import annotations

import logging
from typing import Any, Dict, Optional

import requests

from utils.config import get_env_data_value

logger = logging.getLogger(__name__)

# Exact approved DLT body — real newlines (never put \n in systemd EnvironmentFile).
APPROVED_OTP_TEMPLATE = (
    "Your OTP is {otp}. It is valid for 10 minutes. "
    "Please do not share this OTP with anyone. \n"
    "\n"
    "Deepija Telecom\n"
)

# Common Telsp-style response codes → human-readable issue (best-effort).
_PROVIDER_CODE_HINTS = {
    "6001": "Accepted by provider",
    "6002": "Invalid credentials or API key",
    "6003": "Insufficient balance / credits",
    "6004": "Invalid destination number",
    "6005": "Invalid template or DLT mismatch",
    "6006": "Message rejected / blacklisted",
    "6007": "Invalid sender ID / signature",
    "6008": "Rate limited by provider",
}


def _normalize_dest(phone_number: str) -> str:
    digits = "".join(ch for ch in str(phone_number or "") if ch.isdigit())
    return digits[-10:] if len(digits) >= 10 else digits


def _hint_for_code(code: str) -> Optional[str]:
    if not code:
        return None
    return _PROVIDER_CODE_HINTS.get(str(code).strip())


def _persist_sms_log(entry: Dict[str, Any]) -> None:
    """Best-effort DB write; never raise to SMS call path."""
    try:
        from repositories.sms_log_repository import get_sms_log_repository

        get_sms_log_repository().insert_log_sync(entry)
    except Exception as exc:
        logger.error("SMS audit log write failed: %s", exc, exc_info=True)


class SmsService:
    def send_otp_sms(
        self,
        phone_number: str,
        otp_code: str,
        *,
        account_id: Optional[str] = None,
        user_key: Optional[str] = None,
        tenant_id: Optional[str] = None,
        message_type: str = "OTP",
    ) -> bool:
        """
        Send OTP via Telsp GET /pushapi/sendbulkmsg.
        Success when response JSON code is 6001.
        Always records an attempt in convoxccs_sms_notification_logs.
        """
        dest = _normalize_dest(phone_number)
        provider = "telsp"
        base_log: Dict[str, Any] = {
            "phone_number": dest or str(phone_number or ""),
            "message_type": message_type or "OTP",
            "provider": provider,
            "account_id": account_id,
            "user_key": user_key,
            "tenant_id": tenant_id,
        }

        api_url = (get_env_data_value("SMS_API_URL") or "").strip()
        username = (get_env_data_value("SMS_USERNAME") or "").strip()
        api_key = (get_env_data_value("SMS_API_KEY") or "").strip()
        signature = (get_env_data_value("SMS_SIGNATURE") or "").strip()
        msgtype = (get_env_data_value("SMS_MSGTYPE") or "PM").strip()
        entity_id = (get_env_data_value("SMS_ENTITY_ID") or "").strip()
        template_id = (get_env_data_value("SMS_TEMPLATE_ID") or "").strip()

        if not dest or not api_url or not api_key or not username:
            error_message = "SMS not configured or empty phone; cannot send OTP"
            logger.error(error_message)
            _persist_sms_log(
                {
                    **base_log,
                    "success": False,
                    "outcome": "error",
                    "error_message": error_message,
                    "error_category": "config" if api_url and api_key and username else ("empty_phone" if not dest else "config"),
                }
            )
            return False

        otp = str(otp_code or "").strip()
        if not otp:
            error_message = "Empty OTP code; cannot send SMS"
            logger.error(error_message)
            _persist_sms_log(
                {
                    **base_log,
                    "success": False,
                    "outcome": "error",
                    "error_message": error_message,
                    "error_category": "empty_otp",
                }
            )
            return False

        msgtxt = APPROVED_OTP_TEMPLATE.replace("{otp}", otp)

        try:
            resp = requests.get(
                api_url,
                params={
                    "username": username,
                    "dest": dest,
                    "apikey": api_key,
                    "signature": signature,
                    "msgtype": msgtype,
                    "msgtxt": msgtxt,
                    "entityid": entity_id,
                    "templateid": template_id,
                },
                timeout=15,
            )
            body_snippet = (resp.text or "")[:300]
            try:
                data = resp.json()
            except Exception:
                error_message = f"Provider returned non-JSON response (HTTP {resp.status_code})"
                logger.error(
                    "Telsp SMS non-JSON status=%s body=%s",
                    resp.status_code,
                    body_snippet,
                )
                _persist_sms_log(
                    {
                        **base_log,
                        "success": False,
                        "outcome": "error",
                        "error_message": error_message,
                        "error_category": "invalid_response",
                        "http_status": resp.status_code,
                        "provider_response": body_snippet,
                    }
                )
                return False

            row = data[0] if isinstance(data, list) and data else data
            code = str((row or {}).get("code") or "")
            req_id = (row or {}).get("reqId") or (row or {}).get("reqid")
            hint = _hint_for_code(code)

            if resp.status_code >= 400 or code != "6001":
                error_message = hint or f"Telsp SMS rejected (code={code or 'n/a'}, HTTP {resp.status_code})"
                logger.error(
                    "Telsp SMS failed status=%s code=%s body=%s",
                    resp.status_code,
                    code,
                    body_snippet,
                )
                _persist_sms_log(
                    {
                        **base_log,
                        "success": False,
                        "outcome": "error",
                        "error_message": error_message,
                        "error_category": "provider_rejected",
                        "http_status": resp.status_code,
                        "provider_code": code or None,
                        "provider_req_id": str(req_id) if req_id else None,
                        "provider_response": body_snippet,
                    }
                )
                return False

            logger.info("OTP SMS accepted for %s reqId=%s", dest, req_id)
            _persist_sms_log(
                {
                    **base_log,
                    "success": True,
                    "outcome": "success",
                    "error_message": None,
                    "error_category": None,
                    "http_status": resp.status_code,
                    "provider_code": code or "6001",
                    "provider_req_id": str(req_id) if req_id else None,
                    "provider_response": body_snippet,
                }
            )
            return True
        except requests.Timeout:
            error_message = "SMS provider request timed out"
            logger.error("OTP SMS timeout for %s", dest)
            _persist_sms_log(
                {
                    **base_log,
                    "success": False,
                    "outcome": "error",
                    "error_message": error_message,
                    "error_category": "timeout",
                }
            )
            return False
        except Exception as e:
            error_message = f"OTP SMS send failed: {e}"
            logger.error("OTP SMS send failed for %s: %s", dest, e)
            _persist_sms_log(
                {
                    **base_log,
                    "success": False,
                    "outcome": "error",
                    "error_message": error_message,
                    "error_category": "exception",
                }
            )
            return False


_sms_service: Optional[SmsService] = None


def get_sms_service() -> SmsService:
    global _sms_service
    if _sms_service is None:
        _sms_service = SmsService()
    return _sms_service
