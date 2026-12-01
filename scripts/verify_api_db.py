#!/usr/bin/env python3
"""
Verify API endpoints return data consistent with direct DB reads.
Usage:
  ACCESS_TOKEN=... MODULE_ID=8 python3 scripts/verify_api_db.py
  # or with --internal-only to skip HTTP auth tests
"""
from __future__ import annotations

import asyncio
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
_VENV_USER = ROOT / "venv-user" / f"lib/python{sys.version_info.major}.{sys.version_info.minor}" / "site-packages"
if _VENV_USER.is_dir():
    sys.path.insert(0, str(_VENV_USER))

import httpx

BASE = os.getenv("API_BASE", "http://127.0.0.1:8002")
TOKEN = os.getenv("ACCESS_TOKEN", "").strip()
MODULE_ID = os.getenv("MODULE_ID", "8")


def _headers() -> dict:
    if not TOKEN:
        return {}
    return {"Authorization": f"Bearer {TOKEN}", "module_id": MODULE_ID}


async def check_http(method: str, path: str) -> tuple[int, object]:
    async with httpx.AsyncClient(base_url=BASE, timeout=30.0) as client:
        r = await client.request(method, path, headers=_headers())
        try:
            body = r.json()
        except Exception:
            body = r.text[:500]
        return r.status_code, body


async def check_repos() -> dict:
    from repositories.trunk_repository import TrunkRepository
    from repositories.vendor_repository import VendorRepository
    from repositories.campaign_did_repository import CampaignDidRepository
    from Incoming.service.incoming_call_service import fetch_incoming_live_calls
    from repositories.db_helper import get_connection_pool

    pool = get_connection_pool()
    conn = pool.get_connection(timeout=5)
    cur = conn.cursor()
    counts = {}
    for table in (
        "convoxccs_trunks",
        "convoxccs_campaigns",
        "convoxccs_vendor_configuration",
        "convoxccs_live_calls",
        "convoxccs_bot_details",
    ):
        try:
            cur.execute(f"SELECT COUNT(*) AS c FROM {table}")
            row = cur.fetchone()
            counts[table] = row["c"] if isinstance(row, dict) else row[0]
        except Exception as exc:
            counts[table] = f"ERR: {exc}"
    pool.return_connection(conn)

    trunk_repo = TrunkRepository()
    trunks = await trunk_repo.list_trunks(client_id=None, limit=100)
    vendor_repo = VendorRepository()
    vendors = await vendor_repo.list_vendors(limit=100)
    incoming = fetch_incoming_live_calls(tenant_id=None)

    return {
        "db_counts": counts,
        "repo_trunks": len(trunks),
        "repo_vendors": len(vendors) if vendors else 0,
        "incoming_live_calls": len(incoming.get("calls", [])) if isinstance(incoming, dict) else len(incoming or []),
    }


def _count_items(body: object, keys=("data", "trunks", "vendors", "campaigns", "calls", "items")) -> str:
    if isinstance(body, list):
        return str(len(body))
    if isinstance(body, dict):
        for k in keys:
            if k in body and isinstance(body[k], list):
                return f"{len(body[k])} ({k})"
        if "status_code" in body:
            return "ok" if body.get("status_code") in (200, None) else str(body.get("status_code"))
    return type(body).__name__


async def main() -> int:
    print("=== Repository / DB layer ===")
    repo = await check_repos()
    print(json.dumps(repo, indent=2))

    endpoints = [
        ("GET", "/health/detailed"),
        ("GET", "/health"),
        ("GET", "/api/v1/auth/verify"),
        ("GET", "/api/v1/trunks"),
        ("GET", "/api/v1/trunks/resolve-did?did=1001"),
        ("GET", "/api/v1/getcampaigns"),
        ("GET", "/api/v1/campaigns/active"),
        ("GET", "/api/v1/incoming/live-calls"),
        ("GET", "/api/v1/live-calls"),
        ("GET", "/api/v1/vendors"),
        ("GET", "/api/v1/crm-details"),
        ("GET", "/api/bots"),
        ("GET", "/api/v1/incoming/flags"),
    ]

    print("\n=== HTTP API endpoints ===")
    if not TOKEN:
        print("(No ACCESS_TOKEN — auth endpoints will show 401; set ACCESS_TOKEN to test fully)\n")

    failures = 0
    for method, path in endpoints:
        code, body = await check_http(method, path)
        summary = _count_items(body)
        status = "OK" if code in (200, 201) else "FAIL"
        if status == "FAIL":
            failures += 1
        print(f"{status:4} {code} {method} {path} -> {summary}")
        if code not in (200, 201) and isinstance(body, dict) and "detail" in body:
            print(f"       detail: {body['detail'][:120]}")

    # Cross-check trunks count when auth works
    if TOKEN:
        code, body = await check_http("GET", "/api/v1/trunks")
        if code == 200:
            api_n = len(body) if isinstance(body, list) else len(body.get("trunks", body.get("data", [])))
            repo_n = repo["repo_trunks"]
            match = api_n == repo_n
            print(f"\nTrunks cross-check: API={api_n} repo={repo_n} {'MATCH' if match else 'MISMATCH'}")
            if not match:
                failures += 1

    print(f"\nDone. {failures} failing endpoint(s).")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
