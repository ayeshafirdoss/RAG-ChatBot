
import sys
from pathlib import Path
import json
import logging
from datetime import datetime
from pathlib import Path
from typing import Dict, Any, Optional
import time

from fastapi import FastAPI, Request, HTTPException
from fastapi.responses import JSONResponse
from fastapi.exceptions import RequestValidationError
from pydantic import BaseModel, ValidationError
from pydantic import ConfigDict
# Allow running this file directly (e.g. `python services/webhook_logger.py`)
# by ensuring the project root is on sys.path.
_PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from utils.config import get_webhook_logger_logs_dir

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

WEBHOOK_LOGS_DIR = Path(get_webhook_logger_logs_dir())
WEBHOOK_LOGS_DIR.mkdir(parents=True, exist_ok=True)

# Incoming agent wants webhook logs under Incoming/logs/webhook
INCOMING_WEBHOOK_LOGS_DIR = Path("/var/www/html/livekit/Incoming/logs/webhook")
INCOMING_WEBHOOK_LOGS_DIR.mkdir(parents=True, exist_ok=True)

app = FastAPI(title="Webhook Logger Service")


class WebhookPayload(BaseModel):
    # Allow and preserve extra fields (e.g. to_number / did_number) instead of dropping them.
    model_config = ConfigDict(extra="allow")

    event: str
    call_uuid: str
    caller_id: Optional[str] = None
    platform_agent_id: str
    public_key: str
    client_id: str
    call_status: str
    hangup_cause: Optional[str] = None
    record_file: Optional[str] = None
    sample_rate: str
    # Make optional; some senders don't include it.
    recording_status: Optional[str] = None
    duration: Optional[int] = None


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(request: Request, exc: RequestValidationError):
    body = await request.body()
    logger.error(f"Validation error for webhook payload:")
    logger.error(f"  URL: {request.url}")
    logger.error(f"  Body: {body.decode('utf-8') if body else 'Empty'}")
    logger.error(f"  Errors: {exc.errors()}")
    return JSONResponse(
        status_code=422,
        content={
            "status": "error",
            "message": "Invalid webhook payload",
            "errors": exc.errors(),
            "received_body": body.decode('utf-8') if body else None
        }
    )


@app.post("/webhook")
async def webhook(payload: WebhookPayload, request: Request = None):
    return await log_webhook(payload, request)

@app.post("/webhook/log")
async def log_webhook(payload: WebhookPayload, request: Request = None):
    try:
        call_uuid = payload.call_uuid
        
        date_str = datetime.now().strftime("%Y-%m-%d")
        payload_dict = payload.model_dump(exclude_none=True)

        # Route incoming call logs to Incoming/logs/webhook while preserving existing location for others.
        event_name = str(payload_dict.get("event") or "")
        call_type = str(payload_dict.get("call_type") or "").upper()
        is_incoming = call_type == "INCOMING" or event_name.startswith("incoming_")

        base_dir = INCOMING_WEBHOOK_LOGS_DIR if is_incoming else WEBHOOK_LOGS_DIR
        date_dir = base_dir / date_str
        date_dir.mkdir(parents=True, exist_ok=True)
        log_file = date_dir / f"{call_uuid}.json"
        
        with open(log_file, "a") as f:
            f.write(json.dumps(payload_dict) + "\n")
        
        logger.info(f"Webhook logged: {payload.call_status} for call {call_uuid} -> {log_file}")
        
        return JSONResponse(
            status_code=200,
            content={
                "status": "success",
                "message": f"Webhook logged for call {call_uuid}",
                "call_uuid": call_uuid,
                "call_status": payload.call_status,
                "log_file": str(log_file)
            }
        )
        
    except Exception as e:
        logger.error(f"Error logging webhook: {e}", exc_info=True)
        raise HTTPException(
            status_code=500,
            detail=f"Failed to log webhook: {str(e)}"
        )


@app.get("/webhook/logs/{call_uuid}")
async def get_webhook_logs(call_uuid: str):
    try:
        log_file = None
        for date_dir in sorted(WEBHOOK_LOGS_DIR.iterdir(), reverse=True):
            if date_dir.is_dir():
                potential_file = date_dir / f"{call_uuid}.json"
                if potential_file.exists():
                    log_file = potential_file
                    break
        
        if not log_file or not log_file.exists():
            return JSONResponse(
                status_code=404,
                content={
                    "status": "not_found",
                    "message": f"No webhook logs found for call {call_uuid}"
                }
            )
        
        log_entries = []
        with open(log_file, "r") as f:
            for line in f:
                if line.strip():
                    try:
                        log_entries.append(json.loads(line))
                    except json.JSONDecodeError:
                        continue
        
        return JSONResponse(
            status_code=200,
            content={
                "status": "success",
                "call_uuid": call_uuid,
                "total_entries": len(log_entries),
                "logs": log_entries,
                "log_file": str(log_file)
            }
        )
        
    except Exception as e:
        logger.error(f"Error retrieving webhook logs: {e}", exc_info=True)
        raise HTTPException(
            status_code=500,
            detail=f"Failed to retrieve webhook logs: {str(e)}"
        )


@app.get("/health")
async def health_check():
    return {
        "status": "healthy",
        "service": "webhook_logger",
        "logs_directory": str(WEBHOOK_LOGS_DIR),
        "incoming_logs_directory": str(INCOMING_WEBHOOK_LOGS_DIR),
    }


if __name__ == "__main__":
    import uvicorn
    logger.info(f"Webhook Logger Service starting...")
    logger.info(f"Webhook logs directory: {WEBHOOK_LOGS_DIR}")
    uvicorn.run(app, host="0.0.0.0", port=9802)
