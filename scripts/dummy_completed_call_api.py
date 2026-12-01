#!/usr/bin/env python3
"""Dummy completed-call callback API.

Receives the same webhook payload sent by WebhookService when a call completes,
stores the full payload, and saves a copy of the recording when the recording
path/URL is reachable from this server.
"""

from __future__ import annotations

import argparse
import json
import shutil
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional
from urllib.parse import urlparse
from urllib.request import Request, urlopen

import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

PROJECT_ROOT = Path("/var/www/html/livekit")
DEFAULT_LOG_DIR = PROJECT_ROOT / "logs" / "dummy_completed_call_api"
DEFAULT_RECORDINGS_DIR = DEFAULT_LOG_DIR / "recordings"

app = FastAPI(title="Dummy Completed Call API")


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _safe_call_id(payload: dict[str, Any]) -> str:
    value = (
        payload.get("call_uuid")
        or payload.get("call_sid")
        or payload.get("callsid")
        or payload.get("convox_call_id")
        or f"unknown-{int(time.time() * 1000)}"
    )
    return "".join(ch if ch.isalnum() or ch in {"-", "_"} else "_" for ch in str(value))


def _json_default(value: Any) -> str:
    return str(value)


def _write_payload(payload: dict[str, Any], *, log_dir: Path) -> Path:
    log_dir.mkdir(parents=True, exist_ok=True)
    call_id = _safe_call_id(payload)
    day = datetime.now().strftime("%Y-%m-%d")

    payload_path = log_dir / f"{call_id}.json"
    payload_path.write_text(json.dumps(payload, indent=2, default=_json_default), encoding="utf-8")

    jsonl_path = log_dir / f"{day}.jsonl"
    with jsonl_path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(payload, default=_json_default) + "\n")

    return payload_path


def _recording_candidate(payload: dict[str, Any]) -> Optional[str]:
    for key in ("recording_url", "record_file", "call_recording", "recording_path"):
        value = str(payload.get(key) or "").strip()
        if value and value.lower() not in {"none", "null", "not_available"}:
            return value
    custom = payload.get("custom_field")
    if isinstance(custom, dict):
        for key in ("recording_url", "record_file", "call_recording", "recording_path"):
            value = str(custom.get(key) or "").strip()
            if value and value.lower() not in {"none", "null", "not_available"}:
                return value
    return None


def _local_recording_path(value: str) -> Path:
    candidate = Path(value)
    if candidate.is_absolute():
        return candidate
    return PROJECT_ROOT / value.lstrip("/")


def _download_recording(url: str, destination: Path) -> None:
    request = Request(url, headers={"User-Agent": "dummy-completed-call-api/1.0"})
    with urlopen(request, timeout=20) as response:  # noqa: S310 - operator supplied callback URL.
        with destination.open("wb") as handle:
            shutil.copyfileobj(response, handle)


def _save_recording(payload: dict[str, Any], *, recordings_dir: Path) -> dict[str, Any]:
    source = _recording_candidate(payload)
    if not source:
        return {"status": "not_provided", "source": None, "saved_path": None}

    recordings_dir.mkdir(parents=True, exist_ok=True)
    call_id = _safe_call_id(payload)
    parsed = urlparse(source)
    suffix = Path(parsed.path if parsed.scheme else source).suffix or ".wav"
    destination = recordings_dir / f"{call_id}{suffix}"

    try:
        if parsed.scheme in {"http", "https"}:
            _download_recording(source, destination)
        else:
            local_path = _local_recording_path(source)
            if not local_path.is_file():
                return {
                    "status": "missing",
                    "source": source,
                    "resolved_path": str(local_path),
                    "saved_path": None,
                }
            shutil.copy2(local_path, destination)
    except Exception as exc:
        return {
            "status": "error",
            "source": source,
            "saved_path": None,
            "error": str(exc),
        }

    return {
        "status": "saved",
        "source": source,
        "saved_path": str(destination),
        "bytes": destination.stat().st_size if destination.exists() else 0,
    }


def _print_received_payload(payload: dict[str, Any], recording: dict[str, Any]) -> None:
    summary = {
        "event": payload.get("event"),
        "call_uuid": payload.get("call_uuid") or payload.get("call_sid"),
        "from_number": payload.get("from_number"),
        "to_number": payload.get("to_number"),
        "call_status": payload.get("call_status"),
        "hangup_cause": payload.get("hangup_cause"),
        "duration": payload.get("duration"),
        "calling_type": payload.get("calling_type"),
        "recording_status": payload.get("recording_status"),
        "recording_url": payload.get("recording_url"),
        "record_file": payload.get("record_file"),
        "custom_field": payload.get("custom_field"),
        "recording_save": recording,
    }
    print("\n========== Dummy Completed Call API Received ==========", flush=True)
    print(json.dumps(summary, indent=2, default=_json_default), flush=True)
    print("---------- Full Payload ----------", flush=True)
    print(json.dumps(payload, indent=2, default=_json_default), flush=True)
    print("======================================================\n", flush=True)


@app.get("/health")
async def health() -> dict[str, Any]:
    return {"ok": True, "service": "dummy_completed_call_api"}


@app.post("/completed-call")
@app.post("/webhook")
@app.post("/callback")
async def completed_call(request: Request) -> JSONResponse:
    try:
        payload = await request.json()
    except Exception:
        payload = {"raw_body": (await request.body()).decode("utf-8", "replace")}

    if not isinstance(payload, dict):
        payload = {"payload": payload}

    enriched = {
        "received_at": _utc_now(),
        "remote_addr": request.client.host if request.client else None,
        "headers": {
            key: value
            for key, value in request.headers.items()
            if key.lower() in {"content-type", "user-agent", "x-request-id"}
        },
        "payload": payload,
    }

    log_dir = Path(getattr(app.state, "log_dir", DEFAULT_LOG_DIR))
    recordings_dir = Path(getattr(app.state, "recordings_dir", DEFAULT_RECORDINGS_DIR))
    payload_path = _write_payload(enriched, log_dir=log_dir)
    recording = _save_recording(payload, recordings_dir=recordings_dir)
    _print_received_payload(payload, recording)

    return JSONResponse(
        {
            "ok": True,
            "call_uuid": _safe_call_id(payload),
            "payload_path": str(payload_path),
            "recording": recording,
        }
    )


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run dummy completed-call callback API")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=9810)
    parser.add_argument("--log-dir", default=str(DEFAULT_LOG_DIR))
    parser.add_argument("--recordings-dir", default=str(DEFAULT_RECORDINGS_DIR))
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    app.state.log_dir = Path(args.log_dir)
    app.state.recordings_dir = Path(args.recordings_dir)
    uvicorn.run(app, host=args.host, port=args.port)


if __name__ == "__main__":
    main()
