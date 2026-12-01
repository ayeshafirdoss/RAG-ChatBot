"""Support check for a bot WebSocket or the HTTPS URL that issues one.

The browser cannot open a raw socket, so the API runs the same stages the
bridge depends on: DNS, TCP, TLS, the WebSocket upgrade, auth headers,
ping/pong, then one silent media frame.
"""

from __future__ import annotations

import asyncio
import json
import socket
import ssl
import time
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from urllib.parse import urlparse

logger_name = "ws_health"

CONNECT_TIMEOUT = 8
READ_TIMEOUT = 5
PING_TIMEOUT = 5


def _check(check_id: str, group: str, label: str, status: str, detail: str, elapsed_ms: Optional[int] = None) -> Dict[str, Any]:
    item: Dict[str, Any] = {
        "id": check_id,
        "group": group,
        "label": label,
        "status": status,
        "detail": detail,
    }
    if elapsed_ms is not None:
        item["elapsed_ms"] = elapsed_ms
    return item


def _blocked_host(host: str) -> Optional[str]:
    name = (host or "").strip().lower().rstrip(".")
    if name in {"169.254.169.254", "metadata.google.internal"}:
        return "That host is blocked"
    return None


def _parse_target(raw: str) -> Dict[str, Any]:
    url = (raw or "").strip()
    if len(url) > 2000:
        raise ValueError("URL is too long")
    parsed = urlparse(url)
    scheme = (parsed.scheme or "").lower()
    if scheme not in {"ws", "wss", "http", "https"}:
        raise ValueError("URL must start with ws://, wss://, http://, or https://")
    if not parsed.hostname:
        raise ValueError("URL has no host")
    blocked = _blocked_host(parsed.hostname)
    if blocked:
        raise ValueError(blocked)
    port = parsed.port
    if port is None:
        port = 443 if scheme in {"wss", "https"} else 80
    return {
        "url": url,
        "scheme": scheme,
        "host": parsed.hostname,
        "port": int(port),
        "secure": scheme in {"wss", "https"},
    }


async def _resolve_http_to_ws(url: str, authorization: Optional[str]) -> tuple[str, str]:
    import aiohttp

    headers = {}
    if authorization:
        headers["Authorization"] = authorization
    timeout = aiohttp.ClientTimeout(total=CONNECT_TIMEOUT)
    async with aiohttp.ClientSession(timeout=timeout) as session:
        async with session.get(url, headers=headers or None, allow_redirects=True) as resp:
            body = await resp.text()
            status = resp.status
            if status >= 400:
                raise RuntimeError(f"HTTP {status}: {body[:240]}")
            try:
                data = json.loads(body)
            except json.JSONDecodeError as exc:
                raise RuntimeError(f"HTTP {status} did not return JSON") from exc
    ws_url = data.get("url") if isinstance(data, dict) else None
    if not isinstance(ws_url, str) or not ws_url.startswith(("ws://", "wss://")):
        raise RuntimeError("HTTP response has no WebSocket url field")
    return ws_url, f"HTTP {status} returned a WebSocket URL"


def _dns_and_tcp(host: str, port: int) -> tuple[List[Dict[str, Any]], List[str]]:
    checks: List[Dict[str, Any]] = []
    started = time.monotonic()
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
        addresses = []
        for info in infos:
            addr = info[4][0]
            if addr not in addresses:
                addresses.append(addr)
        if not addresses:
            raise OSError("no addresses")
        checks.append(
            _check(
                "dns",
                "control",
                "DNS",
                "pass",
                ", ".join(addresses[:4]),
                int((time.monotonic() - started) * 1000),
            )
        )
    except Exception as exc:
        checks.append(
            _check("dns", "control", "DNS", "fail", str(exc)[:240], int((time.monotonic() - started) * 1000))
        )
        checks.append(_check("tcp", "control", "TCP", "skip", "Skipped because DNS failed"))
        return checks, []

    started = time.monotonic()
    sock = None
    try:
        sock = socket.create_connection((host, port), timeout=CONNECT_TIMEOUT)
        checks.append(
            _check(
                "tcp",
                "control",
                "TCP",
                "pass",
                f"Connected to {host}:{port}",
                int((time.monotonic() - started) * 1000),
            )
        )
    except Exception as exc:
        checks.append(
            _check("tcp", "control", "TCP", "fail", str(exc)[:240], int((time.monotonic() - started) * 1000))
        )
    finally:
        if sock is not None:
            try:
                sock.close()
            except Exception:
                pass
    return checks, addresses


def _tls_check(host: str, port: int) -> Dict[str, Any]:
    started = time.monotonic()
    try:
        context = ssl.create_default_context()
        with socket.create_connection((host, port), timeout=CONNECT_TIMEOUT) as sock:
            with context.wrap_socket(sock, server_hostname=host) as tls:
                cert = tls.getpeercert() or {}
                subject = ""
                for item in cert.get("subject", ()):
                    for key, value in item:
                        if key == "commonName":
                            subject = value
                expires = cert.get("notAfter") or "unknown expiry"
                detail = f"Certificate verified. CN={subject or host}. Expires {expires}."
                return _check(
                    "tls",
                    "control",
                    "TLS",
                    "pass",
                    detail,
                    int((time.monotonic() - started) * 1000),
                )
    except Exception as exc:
        return _check(
            "tls",
            "control",
            "TLS",
            "fail",
            str(exc)[:300],
            int((time.monotonic() - started) * 1000),
        )


async def _websocket_probe(
    ws_url: str,
    authorization: Optional[str],
    include_media: bool,
) -> List[Dict[str, Any]]:
    import websockets

    checks: List[Dict[str, Any]] = []
    headers = {}
    if authorization:
        headers["Authorization"] = authorization

    started = time.monotonic()
    try:
        ws = await asyncio.wait_for(
            websockets.connect(
                ws_url,
                additional_headers=headers or None,
                open_timeout=CONNECT_TIMEOUT,
                ping_interval=None,
                close_timeout=2,
                max_size=2_000_000,
            ),
            timeout=CONNECT_TIMEOUT + 1,
        )
    except Exception as exc:
        elapsed = int((time.monotonic() - started) * 1000)
        message = str(exc)[:300]
        auth_status = "fail" if authorization else "skip"
        auth_detail = message if authorization else "No Authorization header was sent"
        checks.append(_check("wss", "control", "WebSocket", "fail", message, elapsed))
        checks.append(_check("auth", "control", "Authentication", auth_status, auth_detail, elapsed))
        checks.append(_check("ping", "control", "Ping/Pong", "skip", "Skipped because the socket did not open"))
        checks.append(_check("established", "media", "WebSocket established", "fail", message, elapsed))
        checks.append(_check("audio_sent", "media", "Audio sent", "skip", "Skipped because the socket did not open"))
        checks.append(_check("vendor_received", "media", "Vendor received", "skip", "Not confirmed"))
        checks.append(_check("vendor_responded", "media", "Vendor responded", "skip", "No reply"))
        checks.append(_check("audio_received", "media", "Audio received", "skip", "No audio frame"))
        return checks

    elapsed = int((time.monotonic() - started) * 1000)
    checks.append(_check("wss", "control", "WebSocket", "pass", "Upgrade succeeded", elapsed))
    if authorization:
        checks.append(_check("auth", "control", "Authentication", "pass", "Socket accepted the Authorization header", elapsed))
    else:
        checks.append(_check("auth", "control", "Authentication", "skip", "No Authorization header was sent"))

    async with ws:
        ping_started = time.monotonic()
        try:
            pong = ws.ping()
            await asyncio.wait_for(pong, timeout=PING_TIMEOUT)
            checks.append(
                _check(
                    "ping",
                    "control",
                    "Ping/Pong",
                    "pass",
                    "Pong received",
                    int((time.monotonic() - ping_started) * 1000),
                )
            )
        except Exception as exc:
            checks.append(
                _check(
                    "ping",
                    "control",
                    "Ping/Pong",
                    "fail",
                    str(exc)[:240],
                    int((time.monotonic() - ping_started) * 1000),
                )
            )

        call_sid = f"health-{uuid.uuid4().hex[:12]}"
        now = datetime.now(timezone.utc).isoformat()
        connected = json.dumps({
            "event": "connected",
            "protocol": "Call",
            "version": "1.0",
            "timestamp": now,
        })
        start = json.dumps({
            "event": "start",
            "sequenceNumber": "1",
            "streamSid": call_sid,
            "start": {
                "streamSid": call_sid,
                "callSid": call_sid,
                "from": "health-check",
                "to": "health-check",
                "mediaFormat": {"encoding": "audio/x-mulaw", "sampleRate": 8000, "channels": 1},
                "customParameters": {"call_sid": call_sid, "sample_rate": 8000},
            },
            "call_type": "INCOMING",
        })
        media_started = time.monotonic()
        try:
            await ws.send(connected)
            await ws.send(start)
            checks.append(_check("established", "media", "WebSocket established", "pass", "connected and start sent"))
        except Exception as exc:
            checks.append(_check("established", "media", "WebSocket established", "fail", str(exc)[:240]))
            checks.append(_check("audio_sent", "media", "Audio sent", "skip", "Skipped because start was not sent"))
            checks.append(_check("vendor_received", "media", "Vendor received", "skip", "Not confirmed"))
            checks.append(_check("vendor_responded", "media", "Vendor responded", "skip", "No reply"))
            checks.append(_check("audio_received", "media", "Audio received", "skip", "No audio frame"))
            return checks

        if include_media:
            # 20 ms of μ-law silence.
            import base64
            payload = base64.b64encode(b"\xff" * 160).decode("ascii")
            frame = json.dumps({
                "event": "media",
                "streamSid": call_sid,
                "media": {"payload": payload, "timestamp": "0"},
            })
            try:
                await ws.send(frame)
                checks.append(
                    _check(
                        "audio_sent",
                        "media",
                        "Audio sent",
                        "pass",
                        "One 20 ms silence frame sent",
                        int((time.monotonic() - media_started) * 1000),
                    )
                )
            except Exception as exc:
                checks.append(_check("audio_sent", "media", "Audio sent", "fail", str(exc)[:240]))
        else:
            checks.append(_check("audio_sent", "media", "Audio sent", "skip", "Media probe turned off"))

        replied = False
        audio = False
        kinds: List[str] = []
        wait_started = time.monotonic()
        while time.monotonic() - wait_started < READ_TIMEOUT:
            try:
                raw = await asyncio.wait_for(ws.recv(), timeout=READ_TIMEOUT)
            except asyncio.TimeoutError:
                break
            except Exception as exc:
                kinds.append(str(exc)[:80])
                break
            replied = True
            text = raw if isinstance(raw, str) else ""
            event = ""
            if text:
                try:
                    event = str((json.loads(text) or {}).get("event") or "").lower()
                except Exception:
                    event = "non-json"
            else:
                event = "binary"
            if event and event not in kinds:
                kinds.append(event)
            if event in {"media", "playaudio", "play_audio", "audio"} or isinstance(raw, (bytes, bytearray)):
                audio = True
                break
            if len(kinds) >= 4:
                break

        if include_media and replied:
            checks.append(
                _check(
                    "vendor_received",
                    "media",
                    "Vendor received",
                    "pass",
                    "Inferred from a vendor event after the frame was sent",
                )
            )
        elif include_media:
            checks.append(
                _check(
                    "vendor_received",
                    "media",
                    "Vendor received",
                    "fail",
                    "No event came back, so receipt is not confirmed",
                )
            )
        else:
            checks.append(_check("vendor_received", "media", "Vendor received", "skip", "Media probe turned off"))

        if replied:
            checks.append(
                _check("vendor_responded", "media", "Vendor responded", "pass", "Events: " + ", ".join(kinds[:4]))
            )
        else:
            checks.append(
                _check("vendor_responded", "media", "Vendor responded", "fail", f"No event within {READ_TIMEOUT}s")
            )
        if audio:
            checks.append(_check("audio_received", "media", "Audio received", "pass", "Vendor sent an audio frame"))
        elif replied:
            checks.append(
                _check("audio_received", "media", "Audio received", "fail", "Vendor replied, but not with audio")
            )
        else:
            checks.append(_check("audio_received", "media", "Audio received", "fail", "No audio frame"))
    return checks


async def run_ws_health(url: str, authorization: Optional[str] = None, include_media: bool = True) -> Dict[str, Any]:
    token = (authorization or "").strip() or None
    if token and not token.lower().startswith("bearer "):
        token = f"Bearer {token}"

    target = _parse_target(url)
    checks: List[Dict[str, Any]] = []
    resolved_from = None
    ws_url = target["url"]

    if target["scheme"] in {"http", "https"}:
        started = time.monotonic()
        try:
            ws_url, detail = await _resolve_http_to_ws(target["url"], token)
            resolved_from = target["url"]
            checks.append(
                _check(
                    "http",
                    "control",
                    "HTTPS endpoint",
                    "pass",
                    detail,
                    int((time.monotonic() - started) * 1000),
                )
            )
            target = _parse_target(ws_url)
        except Exception as exc:
            checks.append(
                _check(
                    "http",
                    "control",
                    "HTTPS endpoint",
                    "fail",
                    str(exc)[:300],
                    int((time.monotonic() - started) * 1000),
                )
            )
            loop = asyncio.get_running_loop()
            net_checks, _addresses = await loop.run_in_executor(
                None, _dns_and_tcp, target["host"], target["port"]
            )
            checks.extend(net_checks)
            if target["secure"] and not any(item["status"] == "fail" for item in net_checks):
                checks.append(await loop.run_in_executor(None, _tls_check, target["host"], target["port"]))
            return {
                "ok": False,
                "url": url,
                "websocket_url": None,
                "checked_at": datetime.now(timezone.utc).isoformat(),
                "checks": checks,
            }

    loop = asyncio.get_running_loop()
    net_checks, _addresses = await loop.run_in_executor(None, _dns_and_tcp, target["host"], target["port"])
    checks.extend(net_checks)
    tcp_failed = any(item["id"] == "tcp" and item["status"] == "fail" for item in net_checks)
    dns_failed = any(item["id"] == "dns" and item["status"] == "fail" for item in net_checks)

    if target["secure"]:
        if dns_failed or tcp_failed:
            checks.append(_check("tls", "control", "TLS", "skip", "Skipped because TCP did not connect"))
        else:
            checks.append(await loop.run_in_executor(None, _tls_check, target["host"], target["port"]))
    else:
        checks.append(_check("tls", "control", "TLS", "skip", "Plain ws:// or http:// has no TLS"))

    tls_failed = any(item["id"] == "tls" and item["status"] == "fail" for item in checks)
    if dns_failed or tcp_failed or tls_failed:
        reason = "Skipped because an earlier control-plane check failed"
        checks.extend([
            _check("wss", "control", "WebSocket", "skip", reason),
            _check("auth", "control", "Authentication", "skip", reason),
            _check("ping", "control", "Ping/Pong", "skip", reason),
            _check("established", "media", "WebSocket established", "skip", reason),
            _check("audio_sent", "media", "Audio sent", "skip", reason),
            _check("vendor_received", "media", "Vendor received", "skip", reason),
            _check("vendor_responded", "media", "Vendor responded", "skip", reason),
            _check("audio_received", "media", "Audio received", "skip", reason),
        ])
    else:
        checks.extend(await _websocket_probe(ws_url, token, include_media))

    ok = not any(item["status"] == "fail" for item in checks)
    return {
        "ok": ok,
        "url": url,
        "websocket_url": ws_url,
        "resolved_from": resolved_from,
        "checked_at": datetime.now(timezone.utc).isoformat(),
        "checks": checks,
    }
