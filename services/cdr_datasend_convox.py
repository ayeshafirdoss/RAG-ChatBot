#!/usr/bin/env python3
"""
CDR Sync API - Python Client

Sends CDR data to ConVox CDR Sync API.

Examples:
  python3 cdr_sync_client.py
  python3 cdr_sync_client.py --payload-file /path/to/cdr.json
  python3 cdr_sync_client.py --api-url https://host/ConVoxCCS/rest/CUSTOM/cdr_sync_api --token TOKEN
"""

from __future__ import annotations

import argparse
import json
import os
import time
from pathlib import Path
from datetime import datetime, timezone
from typing import Any, Dict

import requests
from dotenv import load_dotenv
import pymysql

from utils.call_db_logger import log_cdr_api_payload


DEFAULT_API_URL = "https://r24.deepijatel.in/ConVoxCCS/rest/cdr_sync_api"
DEFAULT_ACCESS_TOKEN = "DEKEPIRJA_AII_20S26_SHECURNE_TOKAEN"


def _db_cfg() -> dict[str, Any]:
    try:
        from utils.config import apply_servers_to_environ, get_database_config, get_mysql_host

        apply_servers_to_environ()
        cfg = get_database_config() or {}
        host = str(cfg.get("host") or get_mysql_host() or "").strip()
        if host:
            return {
                "host": host,
                "port": int(cfg.get("port") or 3306),
                "user": str(cfg.get("user") or "convox"),
                "password": str(cfg.get("password") or "convox"),
                "database": str(cfg.get("database") or "convoxcces_atp"),
                "charset": str(cfg.get("charset") or "utf8mb4"),
            }
    except Exception:
        pass
    return {
        "host": os.environ.get("CALL_DB_HOST") or os.environ.get("MYSQL_HOST") or "127.0.0.1",
        "port": int(os.environ.get("CALL_DB_PORT", "3306")),
        "user": os.environ.get("CALL_DB_USER", "convox"),
        "password": os.environ.get("CALL_DB_PASSWORD", "convox"),
        "database": os.environ.get("CALL_DB_NAME", "convoxcces_atp"),
        "charset": os.environ.get("CALL_DB_CHARSET", "utf8mb4"),
    }


def _connect():
    cfg = _db_cfg()
    return pymysql.connect(
        host=cfg["host"],
        port=cfg["port"],
        user=cfg["user"],
        password=cfg["password"],
        database=cfg["database"],
        charset=cfg["charset"],
        autocommit=True,
        cursorclass=pymysql.cursors.DictCursor,
    )


def _format_dt(value: Any) -> str:
    if isinstance(value, datetime):
        return value.strftime("%Y-%m-%d %H:%M:%S")
    if isinstance(value, str):
        return value
    return "DATE TIME"


def _action_from_status(status: str) -> str:
    normalized = (status or "").strip().lower()
    # Treat transfer-like statuses as TRANSFER. Some deployments normalize transfer statuses to "completed",
    # so we also override action based on explicit transfer flags in _build_payload_from_row().
    if "transfer" in normalized:
        return "V_BOT_TRANSFER"
    if normalized in {"failed", "no-answer", "busy", "disconnected"}:
        return "V_BOT_TRANSFER"
    return "V_BOT_HANGUP"


def _build_payload_from_row(row: Dict[str, Any]) -> Dict[str, Any]:
    status = row.get("call_status") or "completed"
    # Prefer explicit transfer flags/fields if available.
    # Different schemas may use different column names; we check common variants.
    is_transfer = row.get("is_transfer")
    is_transfered_call = row.get("is_transfered_call")
    transfer_to = row.get("transfer_to")

    transferred = False
    try:
        transferred = bool(int(is_transfer)) if is_transfer is not None else False
    except Exception:
        transferred = str(is_transfer or "").strip().lower() in {"1", "true", "yes", "y", "on"}
    if not transferred:
        try:
            transferred = bool(int(is_transfered_call)) if is_transfered_call is not None else False
        except Exception:
            transferred = str(is_transfered_call or "").strip().lower() in {"1", "true", "yes", "y", "on"}
    if not transferred and transfer_to:
        transferred = True

    action = "V_BOT_TRANSFER" if transferred else _action_from_status(str(status))
    bot_duration = row.get("total_duration") or row.get("answer_duration") or 0
    ringing_duration = row.get("ringing_duration") or 0
    answer_duration = row.get("answer_duration") or 0
    total_duration = row.get("total_duration") or 0

    try:
        from utils.config import (
            get_public_domain,
            get_public_server_ip,
            get_recording_public_base_url,
            get_transcript_public_base_url,
        )

        transcript_url = get_transcript_public_base_url()
        recording_url = get_recording_public_base_url()
        server_ip = get_public_server_ip()
        domain = get_public_domain()
    except Exception:
        transcript_url = os.environ.get("TRANSCRIPT_URL", "")
        recording_url = os.environ.get("RECORDING_URL", "")
        server_ip = os.environ.get("SERVER_IP", "")
        domain = os.environ.get("DOMAIN", "")

    return {
        "action": action,
        "phone_number": str(row.get("from_number") or ""),
        "call_hit_referenceno": str(row.get("call_sid") or ""),
        "did_number": str(row.get("to_number") or ""),
        "bot_duration": int(bot_duration or 0),
        "bot_detail_json": [
            {
                "ringing_duration": int(ringing_duration or 0),
                "answer_duration": int(answer_duration or 0),
                "total_duration": int(total_duration or 0),
                "transcript_URL": transcript_url + f"/{datetime.now(timezone.utc).strftime('%Y-%m-%d')}/" + str(row.get("call_sid") or "") + ".txt",
                "recording_URL": recording_url+f"/{datetime.now(timezone.utc).strftime('%Y-%m-%d')}/"+str(row.get("call_sid") or "")+".mp3",
                "call_start_time": _format_dt(row.get("call_start")),
                "call_answer_time": _format_dt(row.get("call_answer")),
                "call_end_time": _format_dt(row.get("call_end")),
                "call_status": str(status),
                "server_ip": server_ip,
                "domain": domain,
            }
        ],
    }


def _fetch_call_row(call_sid: str) -> Dict[str, Any] | None:
    if not call_sid:
        return None
    try:
        conn = _connect()
    except Exception:
        return None

    try:
        with conn:
            with conn.cursor() as cur:
                cur.execute("SELECT * FROM convoxccs_call_details WHERE call_sid=%s", (call_sid,))
                details = cur.fetchone()
                cur.execute("SELECT * FROM convoxccs_live_calls WHERE call_sid=%s", (call_sid,))
                live = cur.fetchone()

                if details and live:
                    merged = dict(details)
                    # Prefer transfer-related fields FROM convoxccs_live_calls if call_details doesn't have them yet.
                    for k in ("is_transfer", "is_transfered_call", "transfer_to"):
                        if (merged.get(k) is None or merged.get(k) in ("", 0, "0", False)) and live.get(k) not in (
                            None,
                            "",
                            0,
                            "0",
                            False,
                        ):
                            merged[k] = live.get(k)
                    # If call_details status is "completed" but live_calls has a transfer-like status, prefer it.
                    try:
                        d_status = str(merged.get("call_status") or "").strip().lower()
                        l_status = str(live.get("call_status") or "").strip().lower()
                        if d_status in {"", "completed"} and ("transfer" in l_status):
                            merged["call_status"] = live.get("call_status")
                    except Exception:
                        pass
                    return merged

                if details:
                    return details
                if live:
                    return live
                return None
    except Exception:
        return None


def _latest_cdr_action(call_sid: str) -> tuple[str | None, int | None, Dict[str, Any] | None]:
    """
    Returns (action, http_status, request_payload_dict) from latest cdr_api_logs.request_payload
    for this call_sid. Best-effort; returns (None, None, None) if not available.
    """
    if not call_sid:
        return None, None, None
    try:
        conn = _connect()
    except Exception:
        return None, None, None
    try:
        with conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT request_payload, http_status FROM cdr_api_logs WHERE call_sid=%s ORDER BY created_datetime DESC LIMIT 1",
                    (call_sid,),
                )
                row = cur.fetchone() or {}
    except Exception:
        return None, None, None
    try:
        payload = json.loads(row.get("request_payload") or "{}")
        action = payload.get("action")
    except Exception:
        payload = None
        action = None
    try:
        status = row.get("http_status")
        status = int(status) if status is not None else None
    except Exception:
        status = None
    return (str(action) if action else None), status, payload if isinstance(payload, dict) else None


def _payload_answer_duration(payload: Dict[str, Any] | None) -> int:
    if not isinstance(payload, dict):
        return 0
    try:
        details = payload.get("bot_detail_json") or []
        if details and isinstance(details[0], dict):
            return int(details[0].get("answer_duration") or 0)
    except Exception:
        pass
    return 0


def send_cdr_for_call(call_sid: str) -> tuple[int, str] | None:
    row = _fetch_call_row(call_sid)
    if not row:
        return None

    payload = _build_payload_from_row(row)

    # For transfer calls, allow one follow-up send when the first transfer payload was sent too early
    # with answer_duration=0 and we later have a real answer duration in DB.
    last_action, last_status, last_payload = _latest_cdr_action(call_sid)
    if last_action == "V_BOT_TRANSFER" and last_status and 200 <= int(last_status) < 400:
        current_action = str(payload.get("action") or "")
        if current_action == "V_BOT_TRANSFER":
            previous_answer_duration = _payload_answer_duration(last_payload)
            current_answer_duration = _payload_answer_duration(payload)
            if previous_answer_duration > 0 or current_answer_duration <= 0:
                return None
        else:
            # This prevents a later hangup update from overwriting transfer semantics.
            return None

    api_url = os.getenv("CDR_SYNC_API_URL", DEFAULT_API_URL)
    token = os.getenv("CDR_SYNC_ACCESS_TOKEN", DEFAULT_ACCESS_TOKEN)
    verify_ssl = bool(os.getenv("CDR_SYNC_VERIFY_SSL", "").strip().lower() in {"1", "true", "yes", "y", "on"})
    timeout = int(os.getenv("CDR_SYNC_TIMEOUT", "30"))
    status, body = _send_json(
        api_url=api_url,
        token=token,
        payload=payload,
        verify_ssl=verify_ssl,
        timeout=timeout,
    )
    try:
        response_data = json.loads(body or "{}")
    except Exception:
        response_data = None

    log_cdr_api_payload(
        call_sid=call_sid,
        call_reference=str(row.get("call_sid") or ""),
        api_url=api_url,
        request_payload=payload,
        response_payload=response_data if isinstance(response_data, dict) else None,
        http_status=status,
    )
    return status, body


def load_payload(payload_file: str | None) -> Dict[str, Any]:
    if not payload_file:
        raise ValueError("payload_file is required when not using DB-backed send_cdr_for_call()")
    with open(payload_file, "r", encoding="utf-8") as handle:
        return json.load(handle)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Send CDR data to ConVox CDR Sync API.")
    parser.add_argument("--api-url", default=os.getenv("CDR_SYNC_API_URL", DEFAULT_API_URL))
    parser.add_argument("--token", default=os.getenv("CDR_SYNC_ACCESS_TOKEN", DEFAULT_ACCESS_TOKEN))
    parser.add_argument("--payload-file", help="Path to JSON file containing CDR data.")
    parser.add_argument("--transcript-file", help="Path to transcript JSON file.")
    parser.add_argument("--recording-file", help="Path to recording file (mp3/mp4).")
    parser.add_argument("--queue-dir", help="Process queued CDR jobs from this directory.")
    parser.add_argument("--poll-interval-secs", type=int, default=5)
    parser.add_argument(
        "--wait-for-files-secs",
        type=int,
        default=180,
        help="Max seconds to wait for transcript/recording to appear.",
    )
    parser.add_argument(
        "--verify-ssl",
        action="store_true",
        help="Verify SSL certificate (disabled by default for self-signed certs).",
    )
    parser.add_argument("--timeout", type=int, default=30)
    return parser.parse_args()


def _wait_for_paths(paths: list[str], max_wait_secs: int) -> None:
    if not paths:
        return
    deadline = time.time() + max_wait_secs
    while time.time() < deadline:
        if all(os.path.exists(p) for p in paths):
            return
        time.sleep(2)


def _send_json(
    *,
    api_url: str,
    token: str,
    payload: Dict[str, Any],
    verify_ssl: bool,
    timeout: int,
) -> tuple[int, str]:
    headers = {"Content-Type": "application/json", "Access-Token": token}
    response = requests.post(
        api_url,
        json=payload,
        headers=headers,
        timeout=timeout,
        verify=verify_ssl,
    )
    return response.status_code, response.text


def _send_multipart(
    *,
    api_url: str,
    token: str,
    payload: Dict[str, Any],
    transcript_file: str | None,
    recording_file: str | None,
    verify_ssl: bool,
    timeout: int,
) -> tuple[int, str]:
    headers = {"Access-Token": token}
    data = {"payload": json.dumps(payload, ensure_ascii=False)}
    files = {}
    handles = []
    try:
        if transcript_file and os.path.exists(transcript_file):
            handle = open(transcript_file, "rb")
            handles.append(handle)
            files["transcript_file"] = (
                os.path.basename(transcript_file),
                handle,
                "application/json",
            )
        if recording_file and os.path.exists(recording_file):
            handle = open(recording_file, "rb")
            handles.append(handle)
            files["recording_file"] = (
                os.path.basename(recording_file),
                handle,
                "application/octet-stream",
            )
        response = requests.post(
            api_url,
            data=data,
            files=files,
            headers=headers,
            timeout=timeout,
            verify=verify_ssl,
        )
        return response.status_code, response.text
    finally:
        for handle in handles:
            try:
                handle.close()
            except Exception:
                pass


def send_cdr(
    api_url: str,
    token: str,
    payload: Dict[str, Any],
    verify_ssl: bool,
    timeout: int,
    transcript_file: str | None,
    recording_file: str | None,
    wait_for_files_secs: int,
) -> None:
    start = time.time()
    paths_to_wait = [p for p in [transcript_file, recording_file] if p]
    _wait_for_paths(paths_to_wait, wait_for_files_secs)

    # Send with files if transcript is available (recording optional)
    if transcript_file and os.path.exists(transcript_file):
        status, body = _send_multipart(
            api_url=api_url,
            token=token,
            payload=payload,
            transcript_file=transcript_file,
            recording_file=recording_file if recording_file and os.path.exists(recording_file) else None,
            verify_ssl=verify_ssl,
            timeout=timeout,
        )
    else:
        status, body = _send_json(
            api_url=api_url,
            token=token,
            payload=payload,
            verify_ssl=verify_ssl,
            timeout=timeout,
        )

    elapsed_ms = round((time.time() - start) * 1000, 2)

    print("========================================")
    print("CDR Sync API - Client Test")
    print("========================================")
    print(f"Target API: {api_url}")
    print(f"HTTP Status Code: {status}")
    print(f"Execution Time: {elapsed_ms}ms")
    print("----------------------------------------")

    try:
        response_data = json.loads(body or "{}")
        print("API Response:")
        print(json.dumps(response_data, indent=2))
    except json.JSONDecodeError:
        print("Invalid JSON Response:")
        print(body)
    return status, body


def _process_queue_job(
    job_path: Path,
    *,
    api_url: str,
    token: str,
    verify_ssl: bool,
    timeout: int,
    wait_for_files_secs: int,
    done_dir: Path,
    failed_dir: Path,
) -> None:
    with job_path.open("r", encoding="utf-8") as handle:
        job = json.load(handle) or {}
    payload = job.get("payload") or {}
    transcript_file = job.get("transcript_file")
    recording_file = job.get("recording_file")
    status, _ = send_cdr(
        api_url,
        token,
        payload,
        verify_ssl,
        timeout,
        transcript_file,
        recording_file,
        wait_for_files_secs,
    )
    target_dir = done_dir if 200 <= int(status) < 400 else failed_dir
    target_dir.mkdir(parents=True, exist_ok=True)
    job_path.replace(target_dir / job_path.name)


def run_queue_worker(args: argparse.Namespace) -> None:
    queue_dir = Path(args.queue_dir)
    done_dir = queue_dir / "done"
    failed_dir = queue_dir / "failed"
    queue_dir.mkdir(parents=True, exist_ok=True)
    while True:
        jobs = sorted(queue_dir.glob("*.json"))
        if not jobs:
            time.sleep(args.poll_interval_secs)
            continue
        for job_path in jobs:
            try:
                _process_queue_job(
                    job_path,
                    api_url=args.api_url,
                    token=args.token,
                    verify_ssl=args.verify_ssl,
                    timeout=args.timeout,
                    wait_for_files_secs=args.wait_for_files_secs,
                    done_dir=done_dir,
                    failed_dir=failed_dir,
                )
            except Exception as exc:
                failed_dir.mkdir(parents=True, exist_ok=True)
                fallback = failed_dir / job_path.name
                try:
                    job_path.replace(fallback)
                except Exception:
                    pass
                print(f"Queue job failed: {job_path} error={exc}")


def main() -> None:
    load_dotenv(".env.local")
    args = parse_args()
    payload = load_payload(args.payload_file)
    if args.queue_dir:
        run_queue_worker(args)
        return
    send_cdr(
        args.api_url,
        args.token,
        payload,
        args.verify_ssl,
        args.timeout,
        args.transcript_file,
        args.recording_file,
        args.wait_for_files_secs,
    )


if __name__ == "__main__":
    main()
