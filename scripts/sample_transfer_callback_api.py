#!/usr/bin/env python3
"""
Sample Call-Center Transfer Callback API (for local testing).

Mimics:
  POST https://<Server_IP>/ConVoxCCS/rest/Customer_Case_Tracking_API

Run:
  python3 scripts/sample_transfer_callback_api.py
  # listens on 0.0.0.0:9810

Test:
  curl --location 'http://127.0.0.1:9810/ConVoxCCS/rest/Customer_Case_Tracking_API' \\
    --header 'Content-Type: application/json' \\
    --header 'Access-Token: PROD_MIAGCSqGSIb3DQEHAqCAMIACAQExC' \\
    --data '{
      "action": "customer_case_tracking",
      "crm_case_tracking_number": "CRM123456",
      "phone_number": "9876543210",
      "customer_name": "John Doe",
      "customer_cif_number": "CIF98765",
      "customer_intent": "Balance Enquiry",
      "authentication_status": "passed",
      "uniq_id": "UNQ123456900"
    }'

Also accepts LiveKit transfer-notify default payload:
  {
    "event": "transfer",
    "call_sid": "...",
    "from_number": "...",
    "to_number": "...",
    "transfer_to": "...",
    "mode": "cold",
    "reason": "...",
    "mediantip": "...",
    "tenant_id": "...",
    "vendor_id": "..."
  }
"""

from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import FastAPI, Header, Request
from fastapi.responses import JSONResponse
import uvicorn

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s:%(name)s:%(message)s",
)
logger = logging.getLogger("sample_transfer_callback")

APP_HOST = "0.0.0.0"
APP_PORT = 9810
LOG_DIR = Path("/var/www/html/livekit/logs/transfer_callback_samples")
LOG_DIR.mkdir(parents=True, exist_ok=True)

app = FastAPI(title="Sample Transfer Callback API", version="1.0.0")
_RECEIVED: List[Dict[str, Any]] = []


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _persist(entry: Dict[str, Any]) -> Path:
    day = datetime.now().strftime("%Y-%m-%d")
    path = LOG_DIR / f"{day}.jsonl"
    with path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
    return path


@app.get("/health")
async def health() -> Dict[str, Any]:
    return {"ok": True, "service": "sample_transfer_callback", "received": len(_RECEIVED)}


@app.get("/ConVoxCCS/rest/Customer_Case_Tracking_API/recent")
async def recent(limit: int = 20) -> Dict[str, Any]:
    return {"count": len(_RECEIVED), "items": list(reversed(_RECEIVED[-max(1, min(limit, 100)) :]))}


@app.post("/ConVoxCCS/rest/Customer_Case_Tracking_API")
async def customer_case_tracking(
    request: Request,
    access_token: Optional[str] = Header(default=None, alias="Access-Token"),
    content_type: Optional[str] = Header(default=None, alias="Content-Type"),
) -> JSONResponse:
    """
    Sample call-center endpoint.

    Accepts either:
    - ConVoxCCS Customer_Case_Tracking style body
    - LiveKit transfer_notify default body
    """
    try:
        body = await request.json()
    except Exception:
        body = {}
    if not isinstance(body, dict):
        body = {"_raw": body}

    entry = {
        "received_at": _now_iso(),
        "path": str(request.url.path),
        "client": request.client.host if request.client else None,
        "access_token_present": bool(access_token),
        "access_token_prefix": (access_token or "")[:16],
        "content_type": content_type,
        "headers": {
            k: v
            for k, v in request.headers.items()
            if k.lower() in {"access-token", "content-type", "authorization", "cookie"}
        },
        "body": body,
    }
    _RECEIVED.append(entry)
    log_path = _persist(entry)

    # Detect payload shape for logs / response hints.
    is_transfer = str(body.get("event") or "").lower() == "transfer" or "transfer_to" in body
    action = str(body.get("action") or ("transfer" if is_transfer else "unknown"))

    logger.info(
        "callback received action=%s call_sid=%s phone=%s transfer_to=%s mode=%s log=%s",
        action,
        body.get("call_sid") or body.get("uniq_id") or "",
        body.get("phone_number") or body.get("from_number") or "",
        body.get("transfer_to") or "",
        body.get("mode") or "",
        log_path,
    )

    return JSONResponse(
        status_code=200,
        content={
            "status": "success",
            "message": "received",
            "action": action,
            "received_at": entry["received_at"],
            "echo": {
                "uniq_id": body.get("uniq_id") or body.get("call_sid"),
                "phone_number": body.get("phone_number") or body.get("from_number"),
                "transfer_to": body.get("transfer_to"),
                "mode": body.get("mode"),
            },
        },
    )


# Alias without ConVoxCCS prefix (handy for vendor URL config).
@app.post("/api/v1/test/transfer-callback")
async def transfer_callback_alias(
    request: Request,
    access_token: Optional[str] = Header(default=None, alias="Access-Token"),
) -> JSONResponse:
    return await customer_case_tracking(
        request=request,
        access_token=access_token,
        content_type=request.headers.get("content-type"),
    )


if __name__ == "__main__":
    logger.info("Sample transfer callback listening on http://%s:%s", APP_HOST, APP_PORT)
    logger.info(
        "Endpoint: POST http://127.0.0.1:%s/ConVoxCCS/rest/Customer_Case_Tracking_API",
        APP_PORT,
    )
    uvicorn.run(app, host=APP_HOST, port=APP_PORT, log_level="info")
