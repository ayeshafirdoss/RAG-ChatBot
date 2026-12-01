#!/usr/bin/env python3
"""
Hit /Calls/bulk-connect at a fixed rate (default 5 req/s) for a list of numbers.

Fetches access_token from /api/v1/auth/external/login unless BULK_TOKEN is set.

Usage:
  python3 scripts/bulk_connect_rate_dial.py
  python3 scripts/bulk_connect_rate_dial.py 7013334716 9876543210

  BULK_CPS=5 FROM_DID=6747197693 python3 scripts/bulk_connect_rate_dial.py

  # Override login (optional):
  BULK_USER=kapture BULK_PASS='Kapture@123' python3 scripts/bulk_connect_rate_dial.py
"""

from __future__ import annotations

import base64
import json
import os
import sys
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any, Dict, List, Optional
from urllib.parse import urlparse, urlunparse

# --- edit this list, or pass numbers as CLI args ---
PHONE_NUMBERS = [
    # "7013334716", #shruthi
    # "8519836589", #Akaansha
    "9948272799", #Ayesha
    # "7287857673", #Shiva
    # "8310665087", #Madhavi
    # "8341538327", #Narendra
    # "9390358203", #Tarun
    # "7989479553", #Sri ram
    # "6300141376",	
    # "9502586032",	
    # "9948174148",	
    # "7675002727",	
    # "7093193866",	
    # "9182208732",	
    # "7981423521",	
    # "9936202577",

]

API_URL = os.environ.get(
    "BULK_URL",
    "http://convoxbots.deepijatel.in/api/v1/Accounts/convox/Calls/bulk-connect",
)
LOGIN_URL = os.environ.get(
    "BULK_LOGIN_URL",
    "http://convoxbots.deepijatel.in/api/v1/auth/external/login",
)
FROM_DID = os.environ.get("FROM_DID", "6744252820")
CLIENT_ID = os.environ.get("CLIENT_ID", "convox")
MODE = os.environ.get("CALL_MODE", "g711")
WS_URL = os.environ.get(
    "WEBSOCKET_URL",
    "wss://convoxbots.deepijatel.in/dummy-ws/ws",
)
BOT_ID = os.environ.get("BOT_ID", "28")
CPS = float(os.environ.get("BULK_CPS", "5") or 5)
TIMEOUT_SEC = float(os.environ.get("BULK_HTTP_TIMEOUT", "30") or 30)
# Parallel in-flight HTTP (pace is still CPS; this only overlaps slow responses)
MAX_INFLIGHT = int(os.environ.get("BULK_INFLIGHT", "10") or 10)

BULK_USER = os.environ.get("BULK_USER", "kapture")
BULK_PASS = os.environ.get("BULK_PASS", "Kapture@123")


def _login_url_for_api() -> str:
    """If BULK_LOGIN_URL unset, derive host from BULK_URL."""
    explicit = (os.environ.get("BULK_LOGIN_URL") or "").strip()
    if explicit:
        return explicit
    try:
        p = urlparse(API_URL)
        return urlunparse((p.scheme, p.netloc, "/api/v1/auth/external/login", "", "", ""))
    except Exception:
        return LOGIN_URL


def _fetch_access_token() -> str:
    """POST /api/v1/auth/external/login → access_token."""
    login_url = _login_url_for_api()
    basic = base64.b64encode(f"{BULK_USER}:{BULK_PASS}".encode("utf-8")).decode("ascii")
    body = json.dumps({"username": BULK_USER, "password": BULK_PASS}).encode("utf-8")
    req = urllib.request.Request(
        login_url,
        data=body,
        method="POST",
        headers={
            "Authorization": f"Basic {basic}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        },
    )
    print(f"login {login_url} user={BULK_USER} ...")
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT_SEC) as resp:
            payload = json.loads(resp.read().decode("utf-8", errors="replace"))
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", errors="replace")
        print(f"ERROR: login HTTP {e.code}: {raw}", file=sys.stderr)
        sys.exit(1)
    except Exception as e:
        print(f"ERROR: login failed: {e}", file=sys.stderr)
        sys.exit(1)

    token = (
        (payload.get("access_token") if isinstance(payload, dict) else None)
        or (payload.get("token") if isinstance(payload, dict) else None)
        or ""
    )
    token = str(token).strip()
    if not token:
        print(f"ERROR: no access_token in login response: {payload}", file=sys.stderr)
        sys.exit(1)
    expires = payload.get("token_expires_at") if isinstance(payload, dict) else None
    print(f"login ok token_len={len(token)} expires={expires}")
    return token


def _token() -> str:
    raw = (os.environ.get("BULK_TOKEN") or "").strip()
    if raw.lower().startswith("bearer "):
        raw = raw[7:].strip()
    if raw:
        return raw
    return _fetch_access_token()


def dial_one(to_number: str, token: str, index: int, total: int) -> Dict[str, Any]:
    body = {
        "ClientId": CLIENT_ID,
        "From": FROM_DID,
        "To": str(to_number).strip(),
        "Mode": MODE,
        "WebsocketUrl": WS_URL,
        "custom_field": {"bot_id": BOT_ID},
    }
    data = json.dumps(body).encode("utf-8")
    req = urllib.request.Request(
        API_URL,
        data=data,
        method="POST",
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        },
    )
    t0 = time.perf_counter()
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT_SEC) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            elapsed_ms = (time.perf_counter() - t0) * 1000
            try:
                payload = json.loads(raw)
            except json.JSONDecodeError:
                payload = {"raw": raw}
            call_sid = None
            if isinstance(payload.get("Calls"), dict):
                call_sid = payload["Calls"].get("Sid")
            return {
                "ok": 200 <= resp.status < 300,
                "index": index,
                "to": to_number,
                "http": resp.status,
                "status": payload.get("status") or payload.get("Status"),
                "call_sid": call_sid,
                "ms": round(elapsed_ms, 1),
                "body": payload,
            }
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", errors="replace")
        elapsed_ms = (time.perf_counter() - t0) * 1000
        try:
            payload = json.loads(raw)
        except json.JSONDecodeError:
            payload = {"raw": raw}
        return {
            "ok": False,
            "index": index,
            "to": to_number,
            "http": e.code,
            "status": payload.get("status") or payload.get("reason") or "http_error",
            "call_sid": None,
            "ms": round(elapsed_ms, 1),
            "body": payload,
        }
    except Exception as e:
        elapsed_ms = (time.perf_counter() - t0) * 1000
        return {
            "ok": False,
            "index": index,
            "to": to_number,
            "http": 0,
            "status": "error",
            "call_sid": None,
            "ms": round(elapsed_ms, 1),
            "body": {"error": str(e)},
        }


def main(argv: List[str]) -> int:
    numbers = [a.strip() for a in argv[1:] if a.strip()] or list(PHONE_NUMBERS)
    numbers = [n for n in numbers if n]
    if not numbers:
        print("ERROR: no phone numbers. Edit PHONE_NUMBERS or pass CLI args.", file=sys.stderr)
        return 1

    token = _token()
    interval = 1.0 / CPS if CPS > 0 else 0.0
    print(
        f"url={API_URL}\n"
        f"from={FROM_DID} mode={MODE} cps={CPS} count={len(numbers)} "
        f"inflight={MAX_INFLIGHT}\n"
        f"ws={WS_URL}"
    )

    results: List[Dict[str, Any]] = []
    next_slot = time.perf_counter()
    t_start = time.perf_counter()

    with ThreadPoolExecutor(max_workers=max(1, MAX_INFLIGHT)) as pool:
        futures = []
        for i, to in enumerate(numbers, start=1):
            now = time.perf_counter()
            if next_slot > now:
                time.sleep(next_slot - now)
            next_slot = max(next_slot + interval, time.perf_counter())
            futures.append(pool.submit(dial_one, to, token, i, len(numbers)))

        for fut in as_completed(futures):
            r = fut.result()
            results.append(r)
            flag = "OK" if r["ok"] else "FAIL"
            print(
                f"[{r['index']}/{len(numbers)}] {flag} http={r['http']} "
                f"status={r['status']} to={r['to']} sid={r['call_sid']} "
                f"{r['ms']}ms"
            )

    results.sort(key=lambda x: x["index"])
    ok = sum(1 for r in results if r["ok"])
    fail = len(results) - ok
    elapsed = time.perf_counter() - t_start
    print(
        f"\ndone total={len(results)} ok={ok} fail={fail} "
        f"elapsed={elapsed:.1f}s effective_cps={len(results) / elapsed:.2f}"
    )
    return 0 if fail == 0 else 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
