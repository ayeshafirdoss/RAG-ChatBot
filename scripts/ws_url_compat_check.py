#!/usr/bin/env python3
"""
Check whether a WebSocket URL is compatible with LiveKit adapter + vendor APIs.

This script mirrors how your production code transforms URLs and picks audio format:

  1. /Calls/connect          → URL passed directly (+ host rewrite for API server)
  2. /VendorCalls/connect    → vendor_websocket_service.resolve_vendor_connection()
  3. connect-by-name         → resolve + caller query merge + media_hints re-append

Then it predicts the adapter profile (same rules as livekit_adapter._apply_bot_profile_from_params).

Examples:
  # Internal bot via connect-by-name (what your website curl uses)
  python3 scripts/ws_url_compat_check.py \\
    --url 'ws://localhost:9180?bot_id=20' \\
    --api-path connect-by-name

  # Same URL via panel-style /Calls/connect
  python3 scripts/ws_url_compat_check.py \\
    --url 'ws://localhost:9180?bot_id=6' \\
    --api-path calls-connect

  # External vendor URL (non-9180 gets linear16@8000 injected)
  python3 scripts/ws_url_compat_check.py \\
    --url 'wss://vb-platform.infra.kapturecrm.com/telephony/inbound/KEY/abc' \\
    --api-path vendor

  # Live handshake: connect, send start event, wait for bot reply
  python3 scripts/ws_url_compat_check.py \\
    --url 'ws://localhost:9180?bot_id=6' \\
    --api-path calls-connect \\
    --live --timeout 15
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import uuid
from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

# Allow imports from repo root when run as: python3 scripts/ws_url_compat_check.py
_REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)

_INTERNAL_BOT_WS_HOSTS = frozenset({"convoxbots.deepijatel.in", "h13141.deepijatel.in"})


def _append_query_params(url: str, params: Dict[str, str]) -> str:
    if not url or not params:
        return url
    parsed = urlparse(url)
    existing = dict(parse_qsl(parsed.query, keep_blank_values=True))
    existing.update(params)
    return urlunparse(parsed._replace(query=urlencode(existing)))


def _normalize_ws_url(url: str) -> str:
    trimmed = (url or "").strip()
    if trimmed.startswith("http://"):
        return f"ws://{trimmed[len('http://'):]}"
    if trimmed.startswith("https://"):
        return f"wss://{trimmed[len('https://'):]}"
    return trimmed


def _normalize_encoding_name(value: Any) -> Optional[str]:
    if value is None:
        return None
    v = str(value).strip().lower()
    if not v:
        return None
    if v in {"mulaw", "pcmu", "g711u", "g711-ulaw", "audio/pcmu", "audio/mulaw"}:
        return "mulaw"
    if v in {"alaw", "pcma", "g711a", "g711-alaw", "audio/pcma", "audio/alaw"}:
        return "alaw"
    if v in {
        "linear16", "pcm", "pcm_s16le", "s16le", "slin16", "pcm16",
        "audio/x-l16", "audio/l16", "audio/pcm",
    }:
        return "linear16"
    return v


def _safe_int(value: Any) -> Optional[int]:
    try:
        if value is None or str(value).strip() == "":
            return None
        return int(value)
    except (TypeError, ValueError):
        return None


def _media_hints_from_ws_url(websocket_url: str) -> Dict[str, Any]:
    try:
        query = dict(parse_qsl(urlparse(websocket_url or "").query, keep_blank_values=True))
    except Exception:
        return {}
    encoding = _normalize_encoding_name(
        query.get("caller_to_bot_encoding") or query.get("encoding") or query.get("audio_encoding")
    )
    sample_rate = _safe_int(
        query.get("caller_to_bot_sample_rate") or query.get("sample_rate") or query.get("sampleRate")
    )
    bot_encoding = _normalize_encoding_name(
        query.get("bot_to_caller_encoding")
        or query.get("bot_audio_encoding")
        or query.get("bot_encoding")
    ) or encoding
    bot_sample_rate = _safe_int(
        query.get("bot_to_caller_sample_rate")
        or query.get("bot_sample_rate")
        or query.get("botSampleRate")
    ) or sample_rate
    protocol = str(query.get("protocol") or query.get("protocol_mode") or "").strip().lower() or None
    return {
        "media_encoding": encoding,
        "media_sample_rate": sample_rate,
        "bot_media_encoding": bot_encoding,
        "bot_media_sample_rate": bot_sample_rate,
        "protocol_mode": protocol,
    }


def normalize_websocket_url_for_api_server(websocket_url: str) -> str:
    """Same rewrite as services/call_service.py (browser host → API-reachable host)."""
    if not websocket_url:
        return websocket_url
    from urllib.parse import urlunparse

    parsed = urlparse(websocket_url.strip())
    host = (parsed.hostname or "").lower()
    if host not in _INTERNAL_BOT_WS_HOSTS:
        return websocket_url

    internal_host = "localhost"
    try:
        from utils.config import get_env_data_value

        internal_host = (
            get_env_data_value("INTERNAL_BOT_WS_HOST", "localhost") or "localhost"
        ).strip()
    except Exception:
        pass

    port = parsed.port or 9180
    return urlunparse(parsed._replace(scheme="ws", netloc=f"{internal_host}:{port}"))


@dataclass
class BotProfile:
    protocol_mode: str = "convox"
    caller_to_bot_encoding: str = "mulaw"
    bot_to_caller_encoding: str = "mulaw"
    caller_to_bot_sample_rate: int = 8000
    bot_to_caller_sample_rate: int = 8000

    def label(self) -> str:
        return (
            f"{self.protocol_mode} | caller→bot {self.caller_to_bot_encoding}@{self.caller_to_bot_sample_rate} "
            f"| bot→caller {self.bot_to_caller_encoding}@{self.bot_to_caller_sample_rate}"
        )


@dataclass
class CompatReport:
    input_url: str
    api_path: str
    steps: List[str] = field(default_factory=list)
    final_url: str = ""
    query_params: Dict[str, str] = field(default_factory=dict)
    predicted_profile: Optional[BotProfile] = None
    bot_kind: str = "unknown"
    expected_profile: Optional[BotProfile] = None
    compatible: bool = True
    warnings: List[str] = field(default_factory=list)
    errors: List[str] = field(default_factory=list)
    live_test: Optional[Dict[str, Any]] = None


def _normalize_encoding(value: str) -> str:
    v = (value or "").strip().lower()
    if v in {"mulaw", "pcmu", "g711u", "g711-ulaw"}:
        return "mulaw"
    if v in {"alaw", "pcma", "g711a", "g711-alaw"}:
        return "alaw"
    if v in {"linear16", "pcm", "pcm_s16le", "s16le", "slin16", "pcm16", "audio/x-l16"}:
        return "linear16"
    return "mulaw"


def _parse_query(url: str) -> Dict[str, str]:
    return dict(parse_qsl(urlparse(url or "").query, keep_blank_values=True))


def _parse_rate(value: str) -> Optional[int]:
    try:
        v = int(str(value).strip())
        if v in (8000, 16000, 24000, 48000):
            return v
    except Exception:
        return None
    return None


def predict_adapter_profile(url: str) -> BotProfile:
    """Mirror livekit_adapter defaults + _apply_host_default_bot_profile + URL params."""
    profile = BotProfile()
    host = (urlparse(url).hostname or "").lower()

    if "kapturecrm.com" in host or host.endswith(".kapturecrm.com"):
        profile.protocol_mode = "exotel"
        profile.caller_to_bot_encoding = "linear16"
        profile.bot_to_caller_encoding = "linear16"
        profile.caller_to_bot_sample_rate = 16000
        profile.bot_to_caller_sample_rate = 16000

    params = _parse_query(url)
    pm = (params.get("protocol_mode") or params.get("protocol") or "").strip().lower()
    if pm in {"convox", "call", "twilio"}:
        profile.protocol_mode = "convox"
    elif pm in {"exotel", "sigma"}:
        profile.protocol_mode = "exotel"

    profile.caller_to_bot_encoding = _normalize_encoding(
        params.get("caller_to_bot_encoding") or params.get("encoding") or profile.caller_to_bot_encoding
    )
    profile.bot_to_caller_encoding = _normalize_encoding(
        params.get("bot_to_caller_encoding")
        or params.get("bot_audio_encoding")
        or params.get("encoding")
        or profile.bot_to_caller_encoding
    )

    sr = _parse_rate(params.get("caller_to_bot_sample_rate") or params.get("sample_rate") or "")
    if sr:
        profile.caller_to_bot_sample_rate = sr

    bsr = _parse_rate(
        params.get("bot_to_caller_sample_rate")
        or params.get("bot_sample_rate")
        or params.get("sample_rate")
        or ""
    )
    if bsr:
        profile.bot_to_caller_sample_rate = bsr
    elif profile.protocol_mode == "convox" and profile.bot_to_caller_encoding in {"mulaw", "alaw"}:
        profile.bot_to_caller_sample_rate = 8000
    else:
        profile.bot_to_caller_sample_rate = profile.caller_to_bot_sample_rate

    return profile


def classify_bot_url(url: str) -> Tuple[str, BotProfile]:
    """Guess bot type from host/port and return expected adapter profile."""
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    port = parsed.port

    internal_hosts = {
        "localhost",
        "127.0.0.1",
        "localhost",
        "h13141.deepijatel.in",
    }
    try:
        from utils.config import get_env_data_value

        env_host = (get_env_data_value("INTERNAL_BOT_WS_HOST", "localhost") or "").strip().lower()
        if env_host:
            internal_hosts.add(env_host)
    except Exception:
        pass

    if port == 9180 or host in internal_hosts:
        return (
            "internal_convox_voicebot",
            BotProfile(
                protocol_mode="convox",
                caller_to_bot_encoding="mulaw",
                bot_to_caller_encoding="mulaw",
                caller_to_bot_sample_rate=8000,
                bot_to_caller_sample_rate=8000,
            ),
        )

    if "kapturecrm.com" in host:
        return (
            "external_kapture_exotel",
            BotProfile(
                protocol_mode="exotel",
                caller_to_bot_encoding="linear16",
                bot_to_caller_encoding="linear16",
                caller_to_bot_sample_rate=16000,
                bot_to_caller_sample_rate=16000,
            ),
        )

    return (
        "external_vendor_default",
        BotProfile(
            protocol_mode="exotel",
            caller_to_bot_encoding="linear16",
            bot_to_caller_encoding="linear16",
            caller_to_bot_sample_rate=8000,
            bot_to_caller_sample_rate=8000,
        ),
    )


def simulate_vendor_resolve(
    websocket_url: str,
    *,
    vendor_query_params: Optional[Dict[str, str]] = None,
) -> Tuple[str, Dict[str, Any], List[str]]:
    """
    Sync simulation of vendor_websocket_service.resolve_vendor_connection() for direct vendors.
    Skips dynamic resolve API (pass already-resolved WSS URL instead).
    """
    steps: List[str] = []
    ws_url = _normalize_ws_url(websocket_url.strip())
    parsed = urlparse(ws_url)

    # Current production logic: inject linear16 only when port != 9180
    if parsed.port != 9180:
        ws_url = _append_query_params(ws_url, {"encoding": "linear16", "sample_rate": "8000"})
        steps.append(f"Inject vendor default media params (non-9180 port): {ws_url}")
    else:
        steps.append("Port 9180 — skip linear16 injection (internal voicebot path)")

    if vendor_query_params:
        ws_url = _append_query_params(ws_url, vendor_query_params)
        steps.append(f"After vendor mandatory query params: {ws_url}")

    media = _media_hints_from_ws_url(ws_url)
    steps.append(f"Resolved URL: {ws_url}")
    return ws_url, media, steps


def simulate_connect_by_name(
    caller_websocket_url: str,
    *,
    vendor_websocket_url: Optional[str] = None,
    vendor_query_params: Optional[Dict[str, str]] = None,
) -> Tuple[str, List[str]]:
    """Simulate connect-by-name URL assembly in vendor_routes.py."""
    steps: List[str] = []
    base = (caller_websocket_url or vendor_websocket_url or "").strip()
    using_caller_ws = bool((caller_websocket_url or "").strip())
    steps.append(f"Base WS: {base} (source={'request' if using_caller_ws else 'vendor_default'})")

    resolved_url, media, resolve_steps = simulate_vendor_resolve(base, vendor_query_params=vendor_query_params)
    steps.extend(resolve_steps)

    final_url = resolved_url
    if using_caller_ws:
        caller_query = _parse_query(caller_websocket_url)
        final_url = _append_query_params(resolved_url, caller_query)
        steps.append(f"After caller query merge: {final_url}")

    media_hints: Dict[str, str] = {}
    if media.get("protocol_mode"):
        media_hints["protocol_mode"] = str(media["protocol_mode"])
    if media.get("media_encoding"):
        media_hints["encoding"] = str(media["media_encoding"])
    if media.get("media_sample_rate"):
        media_hints["sample_rate"] = str(media["media_sample_rate"])
    if media.get("bot_media_encoding"):
        media_hints["bot_audio_encoding"] = str(media["bot_media_encoding"])
    if media.get("bot_media_sample_rate"):
        media_hints["bot_sample_rate"] = str(media["bot_media_sample_rate"])

    if media_hints:
        final_url = _append_query_params(final_url, media_hints)
        steps.append(f"After media_hints re-append: {final_url}")

    return final_url, steps


def build_report(
    url: str,
    *,
    api_path: str,
    vendor_query_params: Optional[Dict[str, str]] = None,
) -> CompatReport:
    report = CompatReport(input_url=url.strip(), api_path=api_path)
    raw = url.strip()
    steps: List[str] = []

    if api_path == "calls-connect":
        steps.append("Path: POST /Calls/connect — no vendor resolver")
        normalized = normalize_websocket_url_for_api_server(raw)
        if normalized != raw:
            steps.append(f"Host rewrite (API server reachability): {raw} -> {normalized}")
        final_url = normalized
    elif api_path == "vendor":
        steps.append("Path: POST /VendorCalls/connect — vendor resolve only")
        final_url, _, resolve_steps = simulate_vendor_resolve(raw, vendor_query_params=vendor_query_params)
        steps.extend(resolve_steps)
    elif api_path == "connect-by-name":
        steps.append("Path: POST /VendorCalls/connect-by-name — vendor resolve + caller merge + media_hints")
        final_url, cbn_steps = simulate_connect_by_name(
            raw,
            vendor_query_params=vendor_query_params,
        )
        steps.extend(cbn_steps)
    else:
        report.errors.append(f"Unknown api-path: {api_path}")
        report.compatible = False
        return report

    report.steps = steps
    report.final_url = final_url
    report.query_params = _parse_query(final_url)
    report.predicted_profile = predict_adapter_profile(final_url)
    report.bot_kind, report.expected_profile = classify_bot_url(final_url)

    params = report.query_params
    if report.bot_kind == "internal_convox_voicebot" and not params.get("bot_id"):
        report.warnings.append("Internal voicebot URL has no bot_id query param.")

    if report.expected_profile and report.predicted_profile:
        exp = report.expected_profile
        got = report.predicted_profile

        # URL query params override host heuristics in the adapter — refine expectation.
        url_sr = _parse_rate(report.query_params.get("sample_rate") or "")
        if url_sr and report.bot_kind == "external_kapture_exotel":
            exp = BotProfile(
                protocol_mode=exp.protocol_mode,
                caller_to_bot_encoding=exp.caller_to_bot_encoding,
                bot_to_caller_encoding=exp.bot_to_caller_encoding,
                caller_to_bot_sample_rate=url_sr,
                bot_to_caller_sample_rate=url_sr,
            )
            if url_sr == 8000:
                report.warnings.append(
                    "Kapture host defaults to 16 kHz in adapter, but URL has sample_rate=8000 "
                    "(vendor resolver injection) — URL wins."
                )

        mismatches: List[str] = []
        if got.protocol_mode != exp.protocol_mode:
            mismatches.append(f"protocol_mode expected {exp.protocol_mode}, got {got.protocol_mode}")
        if got.caller_to_bot_encoding != exp.caller_to_bot_encoding:
            mismatches.append(
                f"caller→bot encoding expected {exp.caller_to_bot_encoding}, got {got.caller_to_bot_encoding}"
            )
        if got.bot_to_caller_encoding != exp.bot_to_caller_encoding:
            mismatches.append(
                f"bot→caller encoding expected {exp.bot_to_caller_encoding}, got {got.bot_to_caller_encoding}"
            )
        if got.caller_to_bot_sample_rate != exp.caller_to_bot_sample_rate:
            mismatches.append(
                f"caller→bot sample rate expected {exp.caller_to_bot_sample_rate}, got {got.caller_to_bot_sample_rate}"
            )
        if mismatches:
            report.compatible = False
            report.errors.append(
                "Adapter profile does not match expected bot contract: " + "; ".join(mismatches)
            )
            if report.bot_kind == "internal_convox_voicebot" and got.caller_to_bot_encoding == "linear16":
                report.errors.append(
                    "Internal 9180 bot needs mulaw@8000 (convox). "
                    "linear16 usually means vendor resolver touched a non-9180 URL, "
                    "or connect-by-name media_hints overwrote your params."
                )

    if api_path == "connect-by-name" and report.bot_kind == "internal_convox_voicebot":
        if "encoding=linear16" in final_url or report.query_params.get("encoding") == "linear16":
            report.warnings.append(
                "connect-by-name on internal bot: check media_hints did not force linear16 "
                "(port 9180 should skip injection in current vendor_websocket_service)."
            )

    return report


def _start_payload(profile: BotProfile, *, stream_sid: str, call_sid: str) -> Dict[str, Any]:
    if profile.protocol_mode == "convox":
        return {
            "event": "start",
            "sequenceNumber": "1",
            "streamSid": stream_sid,
            "start": {
                "streamSid": stream_sid,
                "callSid": call_sid,
                "accountSid": "compat-test",
                "from": "04065199621",
                "to": "7013334716",
                "customParameters": {"call_sid": call_sid, "sample_rate": profile.caller_to_bot_sample_rate},
                "mediaFormat": {
                    "encoding": profile.caller_to_bot_encoding,
                    "sampleRate": profile.caller_to_bot_sample_rate,
                    "channels": 1,
                },
            },
        }
    return {
        "event": "start",
        "sequence_number": 1,
        "stream_sid": stream_sid,
        "start": {
            "stream_sid": stream_sid,
            "call_sid": call_sid,
            "account_sid": "compat-test",
            "from": "04065199621",
            "to": "7013334716",
            "custom_parameters": {"call_sid": call_sid},
            "media_format": {
                "encoding": profile.caller_to_bot_encoding,
                "sample_rate": profile.caller_to_bot_sample_rate,
            },
        },
    }


async def live_ws_probe(
    url: str,
    profile: BotProfile,
    *,
    timeout_sec: float,
    auth_header: Optional[str],
) -> Dict[str, Any]:
    try:
        import aiohttp
    except ImportError as exc:
        return {
            "connected": False,
            "errors": [
                "aiohttp is required for --live. Run with project venv: "
                "/var/www/html/livekit/venv/bin/python3 scripts/ws_url_compat_check.py ..."
            ],
            "import_error": str(exc),
        }

    headers = {}
    if auth_header:
        token = auth_header.strip()
        if not token.lower().startswith("bearer "):
            token = f"Bearer {token}"
        headers["Authorization"] = token

    stream_sid = f"ST_{uuid.uuid4().hex[:12]}"
    call_sid = f"compat-{uuid.uuid4().hex[:8]}"
    result: Dict[str, Any] = {
        "connected": False,
        "start_sent": False,
        "events_received": [],
        "errors": [],
    }

    try:
        async with aiohttp.ClientSession() as session:
            async with session.ws_connect(url, headers=headers or None, timeout=timeout_sec) as ws:
                result["connected"] = True
                connected_msg = (
                    {"event": "connected", "protocol": "Call", "version": "1.0"}
                    if profile.protocol_mode == "convox"
                    else {"event": "connected"}
                )
                await ws.send_json(connected_msg)
                await ws.send_json(_start_payload(profile, stream_sid=stream_sid, call_sid=call_sid))
                result["start_sent"] = True

                deadline = asyncio.get_event_loop().time() + timeout_sec
                while asyncio.get_event_loop().time() < deadline:
                    try:
                        msg = await asyncio.wait_for(ws.receive(), timeout=max(0.5, deadline - asyncio.get_event_loop().time()))
                    except asyncio.TimeoutError:
                        break
                    if msg.type == aiohttp.WSMsgType.TEXT:
                        try:
                            data = json.loads(msg.data)
                        except json.JSONDecodeError:
                            result["events_received"].append({"raw": msg.data[:300]})
                            continue
                        event = data.get("event", "(none)")
                        summary: Dict[str, Any] = {"event": event}
                        for key in ("encoding", "sampleRate", "sample_rate", "mediaFormat", "media_format"):
                            if key in data:
                                summary[key] = data[key]
                        if event == "media" and isinstance(data.get("media"), dict):
                            payload = data["media"].get("payload") or ""
                            summary["media_payload_len"] = len(payload)
                        result["events_received"].append(summary)
                        if event in {"playAudio", "media", "transcript", "text", "mark", "clear"}:
                            result["bot_responded"] = True
                    elif msg.type in {aiohttp.WSMsgType.CLOSE, aiohttp.WSMsgType.CLOSED}:
                        result["errors"].append("Server closed WebSocket")
                        break
                    elif msg.type == aiohttp.WSMsgType.ERROR:
                        result["errors"].append(f"WebSocket error: {ws.exception()}")
                        break
    except Exception as exc:
        result["errors"].append(str(exc))

    if result.get("connected") and not result.get("events_received"):
        result["errors"].append(f"No bot events within {timeout_sec}s after start (bot may be down or rejected start format).")
    return result


def print_report(report: CompatReport) -> None:
    print("=" * 72)
    print("WebSocket URL compatibility report")
    print("=" * 72)
    print(f"Input URL     : {report.input_url}")
    print(f"API path      : {report.api_path}")
    print(f"Bot kind      : {report.bot_kind}")
    print()
    print("URL transformation steps:")
    for i, step in enumerate(report.steps, 1):
        print(f"  {i}. {step}")
    print()
    print(f"Final URL     : {report.final_url}")
    print(f"Query params  : {json.dumps(report.query_params, indent=2)}")
    print()
    if report.expected_profile:
        print(f"Expected profile : {report.expected_profile.label()}")
    if report.predicted_profile:
        print(f"Predicted profile: {report.predicted_profile.label()}")
    print()
    if report.warnings:
        print("Warnings:")
        for w in report.warnings:
            print(f"  ⚠ {w}")
        print()
    if report.errors:
        print("Issues:")
        for e in report.errors:
            print(f"  ✗ {e}")
        print()
    status = "COMPATIBLE" if report.compatible else "INCOMPATIBLE"
    print(f"Verdict: {status}")
    if report.live_test is not None:
        print()
        print("Live WebSocket probe:")
        print(json.dumps(report.live_test, indent=2))
    print("=" * 72)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Check WebSocket URL compatibility with LiveKit adapter/vendor APIs",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )
    parser.add_argument("--url", required=True, help="WebSocket URL (or vendor base URL) to test")
    parser.add_argument(
        "--api-path",
        choices=["calls-connect", "vendor", "connect-by-name"],
        default="connect-by-name",
        help="Which API path simulates URL processing (default: connect-by-name)",
    )
    parser.add_argument(
        "--vendor-query",
        default="",
        help="Simulate vendor mandatory query params, e.g. 'workflow_id=1&tenant=abc'",
    )
    parser.add_argument("--live", action="store_true", help="Connect to WS and send start event")
    parser.add_argument("--timeout", type=float, default=12.0, help="Live probe timeout seconds")
    parser.add_argument("--auth", default=None, help="Optional Authorization header value for live probe")
    parser.add_argument("--json", action="store_true", help="Print full report as JSON")
    args = parser.parse_args()

    vendor_query: Dict[str, str] = {}
    if args.vendor_query.strip():
        vendor_query = dict(parse_qsl(args.vendor_query, keep_blank_values=True))

    report = build_report(args.url, api_path=args.api_path, vendor_query_params=vendor_query or None)

    if args.live:
        try:
            report.live_test = asyncio.run(
                live_ws_probe(
                    report.final_url,
                    report.predicted_profile or BotProfile(),
                    timeout_sec=args.timeout,
                    auth_header=args.auth,
                )
            )
            if report.live_test.get("errors") and report.compatible:
                report.warnings.extend([f"Live probe: {e}" for e in report.live_test["errors"]])
        except KeyboardInterrupt:
            print("Live probe interrupted.")

    if args.json:
        payload = asdict(report)
        if report.predicted_profile:
            payload["predicted_profile"] = asdict(report.predicted_profile)
        if report.expected_profile:
            payload["expected_profile"] = asdict(report.expected_profile)
        print(json.dumps(payload, indent=2))
    else:
        print_report(report)

    sys.exit(0 if report.compatible else 1)


if __name__ == "__main__":
    main()
