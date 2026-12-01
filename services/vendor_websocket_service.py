# """Resolve vendor WebSocket URLs (direct or dynamic API) with query/header parameters."""

# from __future__ import annotations

# import json
# import logging
# import re
# from dataclasses import dataclass
# from typing import Any, Dict, List, Optional, Tuple
# from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

# import aiohttp

# logger = logging.getLogger(__name__)

# _TEMPLATE_PATTERN = re.compile(r"\{\{\s*([a-zA-Z0-9_]+)\s*\}\}")

# _CONTEXT_ALIASES = {
#     "convox_call_id": ("convox_call_id", "call_sid", "call_uuid", "callsid"),
#     "call_sid": ("call_sid", "convox_call_id", "call_uuid", "callsid"),
#     "call_uuid": ("call_uuid", "call_sid", "convox_call_id"),
#     "callsid": ("callsid", "call_sid", "convox_call_id"),
#     "convox_caller_id": ("convox_caller_id", "from_number", "from"),
#     "from_number": ("from_number", "from", "convox_caller_id"),
#     "from": ("from", "from_number", "convox_caller_id"),
#     "convox_called_id": ("convox_called_id", "to_number", "to"),
#     "to_number": ("to_number", "to", "convox_called_id"),
#     "to": ("to", "to_number", "convox_called_id"),
#     "access_token": ("access_token", "token", "authorization"),
#     "token": ("token", "access_token", "authorization"),
#     "authorization": ("authorization", "access_token", "token"),
# }


# @dataclass
# class ResolvedVendorConnection:
#     websocket_url: str
#     websocket_query: Dict[str, str]
#     websocket_headers: Dict[str, str]
#     websocket_body: Dict[str, str]
#     custom_field: Dict[str, str]
#     # Optional media hints from dynamic resolve API / URL query
#     media_encoding: Optional[str] = None
#     media_sample_rate: Optional[int] = None
#     bot_media_encoding: Optional[str] = None
#     bot_media_sample_rate: Optional[int] = None
#     protocol_mode: Optional[str] = None
#     resolve_raw: Optional[Dict[str, Any]] = None


# def _normalize_param_location(location: Any) -> str:
#     normalized = str(location or "query").strip().lower()
#     if normalized == "header":
#         return "header"
#     if normalized == "body":
#         return "body"
#     return "query"


# def _normalize_value_type(value_type: Any) -> str:
#     normalized = str(value_type or "static").strip().lower()
#     return "dynamic" if normalized == "dynamic" else "static"


# _AUTH_HEADER_ALIASES = frozenset(
#     {"access-token", "access_token", "accesstoken", "token", "bearer", "api-key", "api_key"}
# )


# def _normalize_header_key(key: str) -> str:
#     normalized = (key or "").strip()
#     if normalized.lower() in _AUTH_HEADER_ALIASES:
#         return "Authorization"
#     return normalized


# def _normalize_header_value(key: str, value: str) -> str:
#     trimmed = (value or "").strip()
#     if not trimmed:
#         return trimmed
#     header_key = _normalize_header_key(key)
#     if header_key.lower() == "authorization" and not trimmed.lower().startswith("bearer "):
#         return f"Bearer {trimmed}"
#     return trimmed


# def _digits_only(value: Any) -> str:
#     return "".join(ch for ch in str(value or "") if ch.isdigit())


# def _guess_country_code(called: str) -> str:
#     digits = _digits_only(called)
#     if digits.startswith("91") and len(digits) >= 12:
#         return "91"
#     return "91"


# def _is_http_url(value: str) -> bool:
#     return str(value or "").strip().lower().startswith(("http://", "https://"))


# def _context_lookup(call_context: Dict[str, Any], key: str) -> Optional[str]:
#     key = (key or "").strip().lower()
#     if not key:
#         return None
#     for candidate in _CONTEXT_ALIASES.get(key, (key,)):
#         resolved = call_context.get(candidate)
#         if resolved is None or str(resolved).strip() == "":
#             continue
#         text = str(resolved).strip()
#         if key in {"access_token", "token"} and text.lower().startswith("bearer "):
#             return text[7:].strip()
#         return text
#     return None


# def apply_call_context_templates(value: str, call_context: Optional[Dict[str, Any]]) -> str:
#     if not value or not call_context:
#         return value

#     def _replace(match: re.Match[str]) -> str:
#         resolved = _context_lookup(call_context, match.group(1))
#         if resolved is None:
#             return match.group(0)
#         return resolved

#     return _TEMPLATE_PATTERN.sub(_replace, value)


# def build_vendor_call_context(
#     *,
#     from_number: str = "",
#     to_number: str = "",
#     tenant_id: str = "",
#     account_id: str = "",
#     vendor_id: str = "",
#     vendor_name: str = "",
#     direction: str = "outbound",
#     call_sid: str = "",
#     authorization: str = "",
#     extra: Optional[Dict[str, Any]] = None,
# ) -> Dict[str, str]:
#     """Template values for vendor resolve APIs ({{convox_call_id}}, {{from}}, etc.)."""
#     auth = str(authorization or "").strip()
#     token = auth[7:].strip() if auth.lower().startswith("bearer ") else auth
#     sid = str(call_sid or "").strip()
#     caller = _digits_only(from_number) or str(from_number or "").strip()
#     called = _digits_only(to_number) or str(to_number or "").strip()
#     ctx: Dict[str, str] = {
#         "from": str(from_number or "").strip(),
#         "to": str(to_number or "").strip(),
#         "from_number": str(from_number or "").strip(),
#         "to_number": str(to_number or "").strip(),
#         "tenant_id": str(tenant_id or "").strip(),
#         "account_id": str(account_id or "").strip(),
#         "client_id": str(account_id or "").strip(),
#         "vendor_id": str(vendor_id or "").strip(),
#         "vendor_name": str(vendor_name or "").strip(),
#         "direction": str(direction or "").strip(),
#         "call_sid": sid,
#         "call_uuid": sid,
#         "callsid": sid,
#         "convox_call_id": sid,
#         "convox_caller_id": caller,
#         "convox_called_id": called,
#         "customer_number": called,
#         "convox_country_code": _guess_country_code(called),
#         "access_token": token,
#         "token": token,
#         "authorization": auth,
#     }
#     if extra:
#         for raw_key, raw_val in extra.items():
#             if raw_val is None:
#                 continue
#             key = str(raw_key).strip().lower()
#             if key and key not in ctx:
#                 ctx[key] = str(raw_val)
#     return ctx


# def parse_mandatory_params(raw: Any) -> List[Dict[str, str]]:
#     """Parse stored mandatory params into normalized dict rows."""
#     if not raw:
#         return []

#     if isinstance(raw, str):
#         try:
#             raw = json.loads(raw)
#         except json.JSONDecodeError:
#             return []

#     if isinstance(raw, dict):
#         return [
#             {
#                 "key": str(key),
#                 "value": str(value),
#                 "location": "query",
#                 "value_type": "static",
#                 "resolve_api_url": "",
#                 "resolve_api_method": "GET",
#                 "resolve_value_key": "",
#             }
#             for key, value in raw.items()
#             if key and value is not None and str(value) != ""
#         ]

#     if not isinstance(raw, list):
#         return []

#     parsed: List[Dict[str, str]] = []
#     for item in raw:
#         if not isinstance(item, dict):
#             continue
#         key = str(item.get("key") or "").strip()
#         if not key:
#             continue
#         parsed.append(
#             {
#                 "key": key,
#                 "value": str(item.get("value") or "").strip(),
#                 "location": _normalize_param_location(item.get("location")),
#                 "value_type": _normalize_value_type(item.get("value_type")),
#                 "resolve_api_url": str(item.get("resolve_api_url") or "").strip(),
#                 "resolve_api_method": str(item.get("resolve_api_method") or "GET").strip().upper(),
#                 "resolve_value_key": str(item.get("resolve_value_key") or "").strip(),
#             }
#         )
#     return parsed


# def _extract_json_path(data: Any, path: str) -> Optional[str]:
#     if path == "":
#         return None
#     current = data
#     for part in path.split("."):
#         if isinstance(current, dict) and part in current:
#             current = current[part]
#         else:
#             return None
#     if current is None:
#         return None
#     return str(current)


# def _pick_ws_url_string(value: Any) -> Optional[str]:
#     if not isinstance(value, str):
#         return None
#     cleaned = value.strip()
#     if cleaned.lower().startswith(("ws://", "wss://")):
#         return cleaned
#     return None


# def _extract_websocket_url_from_payload(data: Any) -> Optional[str]:
#     """
#     Resolve bot WebSocket URL from dynamic vendor JSON.

#     Supports existing top-level keys plus Graze nested shape:
#       {"data": {"GrazeAnswerWebhook": {"websocket_url": "wss://..."}}}
#     """
#     if isinstance(data, str):
#         return _pick_ws_url_string(data)
#     if not isinstance(data, dict):
#         return None

#     # Existing top-level keys (unchanged priority).
#     for key in ("url", "websocket_url", "WebSocketURL", "ws_url", "wss_url"):
#         picked = _pick_ws_url_string(data.get(key))
#         if picked:
#             return picked

#     # Graze / nested paths.
#     for path in (
#         "data.GrazeAnswerWebhook.websocket_url",
#         "data.graze_answer_webhook.websocket_url",
#         "GrazeAnswerWebhook.websocket_url",
#         "data.websocket_url",
#         "result.websocket_url",
#         "payload.websocket_url",
#     ):
#         picked = _pick_ws_url_string(_extract_json_path(data, path))
#         if picked:
#             return picked

#     return None


# def _extract_dynamic_value(data: Any, param: Dict[str, str]) -> str:
#     candidates = [
#         param.get("resolve_value_key") or "",
#         param.get("key") or "",
#         "value",
#         "token",
#         "access_token",
#     ]
#     for candidate in candidates:
#         if not candidate:
#             continue
#         extracted = _extract_json_path(data, candidate)
#         if extracted:
#             return extracted
#     if isinstance(data, str) and data.strip():
#         return data.strip()
#     raise ValueError(
#         f"Dynamic parameter '{param.get('key')}' API response missing value field"
#     )


# class VendorWebSocketService:
#     async def resolve_vendor_connection(
#         self,
#         vendor: Dict[str, Any],
#         call_context: Optional[Dict[str, Any]] = None,
#     ) -> ResolvedVendorConnection:
#         params = parse_mandatory_params(vendor.get("mandatory_params"))
#         resolved_params = await self._resolve_param_values(params, call_context)
#         query_params, header_params, body_params, custom_field = split_mandatory_params(resolved_params)

#         url_type = str(vendor.get("url_type") or "direct").strip().lower()
#         resolve_meta: Dict[str, Any] = {}
#         if url_type == "dynamic":
#             api_url = str(vendor.get("resolve_api_url") or "").strip()
#             if not api_url:
#                 raise ValueError("Dynamic vendor is missing resolve_api_url")
#             method = str(vendor.get("resolve_api_method") or "GET").strip().upper()
#             ws_url, resolve_meta = await self._fetch_dynamic_websocket_url(
#                 api_url,
#                 method,
#                 query_params,
#                 header_params,
#                 body_params,
#                 call_context,
#             )
#             logger.info(
#                 "Dynamic vendor resolve API OK vendor_id=%s method=%s api=%s ws_url=%s "
#                 "encoding=%s sample_rate=%s bot_encoding=%s bot_sample_rate=%s protocol=%s",
#                 vendor.get("vendor_id") or vendor.get("id"),
#                 method,
#                 api_url,
#                 ws_url,
#                 resolve_meta.get("media_encoding") or "none",
#                 resolve_meta.get("media_sample_rate") or "none",
#                 resolve_meta.get("bot_media_encoding") or "none",
#                 resolve_meta.get("bot_media_sample_rate") or "none",
#                 resolve_meta.get("protocol_mode") or "none",
#             )
#         else:
#             ws_url = str(vendor.get("websocket_url") or "").strip()
#             if not ws_url:
#                 raise ValueError("Direct vendor is missing websocket_url")

#         ws_url = _normalize_ws_url(ws_url)
#         parsed_url = urlparse(ws_url)

#         if parsed_url.port != 9180:
#             ws_url = _append_query_params(ws_url, {
#                 "encoding": "linear16",
#                 "sample_rate": "8000",
#             })
#         if not ws_url.startswith(("ws://", "wss://")):
#             raise ValueError(f"Resolved URL is not a WebSocket URL: {ws_url}")

#         ws_url = _append_query_params(ws_url, query_params)
#         # ws_url = _append_query_params(ws_url, {
#         #     "encoding": "linear16",
#         #     "sample_rate": "8000",
#         # })
#         url_media = _media_hints_from_ws_url(ws_url)
#         media_encoding = resolve_meta.get("media_encoding") or url_media.get("media_encoding")
#         media_sample_rate = resolve_meta.get("media_sample_rate") or url_media.get("media_sample_rate")
#         bot_media_encoding = (
#             resolve_meta.get("bot_media_encoding")
#             or url_media.get("bot_media_encoding")
#             or media_encoding
#         )
#         bot_media_sample_rate = (
#             resolve_meta.get("bot_media_sample_rate")
#             or url_media.get("bot_media_sample_rate")
#             or media_sample_rate
#         )
#         protocol_mode = resolve_meta.get("protocol_mode") or url_media.get("protocol_mode")

#         connection = ResolvedVendorConnection(
#             websocket_url=ws_url,
#             websocket_query=query_params,
#             websocket_headers=header_params,
#             websocket_body=body_params,
#             custom_field=custom_field,
#             media_encoding=media_encoding,
#             media_sample_rate=media_sample_rate,
#             bot_media_encoding=bot_media_encoding,
#             bot_media_sample_rate=bot_media_sample_rate,
#             protocol_mode=protocol_mode,
#             resolve_raw=resolve_meta.get("raw") if isinstance(resolve_meta.get("raw"), dict) else None,
#         )
#         logger.info(
#             "Vendor connection resolved url_type=%s ws_url=%s encoding=%s@%s bot=%s@%s protocol=%s",
#             url_type,
#             ws_url,
#             connection.media_encoding or "default",
#             connection.media_sample_rate or "default",
#             connection.bot_media_encoding or "default",
#             connection.bot_media_sample_rate or "default",
#             connection.protocol_mode or "auto",
#         )
#         return connection

#     async def _resolve_param_values(
#         self,
#         params: List[Dict[str, str]],
#         call_context: Optional[Dict[str, Any]],
#     ) -> List[Dict[str, str]]:
#         resolved: List[Dict[str, str]] = []
#         resolved_headers: Dict[str, str] = {}

#         for param in params:
#             key = str(param.get("key") or "").strip()
#             if not key:
#                 continue

#             if _normalize_value_type(param.get("value_type")) == "dynamic":
#                 fallback = apply_call_context_templates(
#                     str(param.get("value") or "").strip(),
#                     call_context,
#                 )
#                 resolve_url = apply_call_context_templates(
#                     str(param.get("resolve_api_url") or "").strip(),
#                     call_context,
#                 )
#                 # Vendor UI often stores {{convox_call_id}} as resolve_api_url.
#                 # That is a call-context placeholder, not an HTTP endpoint.
#                 if resolve_url and not _is_http_url(resolve_url) and "{{" not in resolve_url:
#                     value = resolve_url
#                     logger.info(
#                         "Vendor param '%s' used call-context value instead of HTTP resolve URL",
#                         key,
#                     )
#                 elif not _is_http_url(resolve_url):
#                     value = fallback or _context_lookup(call_context or {}, key) or ""
#                     if not value:
#                         raise ValueError(
#                             f"Dynamic parameter '{key}' is missing a real resolve_api_url "
#                             f"(got '{param.get('resolve_api_url') or ''}')"
#                         )
#                 else:
#                     try:
#                         value = await self._fetch_dynamic_param_value(
#                             param,
#                             call_context,
#                             resolved_headers,
#                         )
#                     except Exception as exc:
#                         if fallback:
#                             logger.warning(
#                                 "Dynamic param '%s' API failed (%s); using fallback/sample value",
#                                 key,
#                                 exc,
#                             )
#                             value = fallback
#                         else:
#                             raise
#                     if not value and fallback:
#                         logger.warning(
#                             "Dynamic param '%s' API returned empty value; using fallback/sample",
#                             key,
#                         )
#                         value = fallback
#             else:
#                 value = apply_call_context_templates(
#                     str(param.get("value") or "").strip(),
#                     call_context,
#                 )

#             if _normalize_header_key(key).lower() == "authorization":
#                 live_auth = str((call_context or {}).get("authorization") or "").strip()
#                 raw_value = value.strip()
#                 if live_auth and (
#                     "{{" in value
#                     or raw_value.lower() in {"bearer", "bearer "}
#                 ):
#                     value = _normalize_header_value(key, live_auth)

#             if not value:
#                 raise ValueError(f"Mandatory parameter '{key}' resolved to an empty value")
#             if "{{" in value:
#                 logger.warning(
#                     "Vendor param '%s' still contains an unresolved template: %s",
#                     key,
#                     value[:200],
#                 )

#             row = dict(param)
#             row["value"] = value
#             resolved.append(row)

#             if _normalize_param_location(row.get("location")) == "header":
#                 resolved_headers[_normalize_header_key(key)] = _normalize_header_value(key, value)

#         return resolved

#     async def _fetch_dynamic_param_value(
#         self,
#         param: Dict[str, str],
#         call_context: Optional[Dict[str, Any]],
#         header_params: Dict[str, str],
#     ) -> str:
#         api_url = apply_call_context_templates(
#             str(param.get("resolve_api_url") or "").strip(),
#             call_context,
#         )
#         if not api_url:
#             raise ValueError(f"Dynamic parameter '{param.get('key')}' is missing resolve_api_url")

#         method = str(param.get("resolve_api_method") or "GET").strip().upper()
#         request_context = {
#             key: str(value)
#             for key, value in (call_context or {}).items()
#             if value is not None and str(value) != ""
#         }
#         timeout = aiohttp.ClientTimeout(total=30)
#         headers = header_params or None

#         async with aiohttp.ClientSession(timeout=timeout) as session:
#             if method == "POST":
#                 async with session.post(
#                     api_url,
#                     json=request_context or None,
#                     headers=headers,
#                 ) as resp:
#                     body = await resp.text()
#             else:
#                 request_url = _append_query_params(api_url, request_context)
#                 async with session.get(request_url, headers=headers) as resp:
#                     body = await resp.text()

#             if resp.status >= 400:
#                 raise ValueError(
#                     f"Dynamic parameter '{param.get('key')}' API failed HTTP {resp.status}: {body[:500]}"
#                 )

#             try:
#                 data = json.loads(body)
#             except json.JSONDecodeError as exc:
#                 raise ValueError(
#                     f"Dynamic parameter '{param.get('key')}' API returned non-JSON: {body[:500]}"
#                 ) from exc

#         return _extract_dynamic_value(data, param)

#     async def resolve_websocket_url(
#         self,
#         vendor: Dict[str, Any],
#         call_context: Optional[Dict[str, Any]] = None,
#     ) -> str:
#         resolved = await self.resolve_vendor_connection(vendor, call_context=call_context)
#         return resolved.websocket_url

#     async def _fetch_dynamic_websocket_url(
#         self,
#         api_url: str,
#         method: str,
#         query_params: Dict[str, str],
#         header_params: Dict[str, str],
#         body_params: Dict[str, str],
#         call_context: Optional[Dict[str, Any]] = None,
#     ) -> Tuple[str, Dict[str, Any]]:
#         request_url = apply_call_context_templates(api_url, call_context)
#         if method == "GET":
#             request_url = _append_query_params(request_url, query_params)
#         timeout = aiohttp.ClientTimeout(total=30)
#         headers = header_params or None

#         logger.info(
#             "Calling dynamic vendor resolve API method=%s url=%s headers_keys=%s",
#             method,
#             request_url,
#             sorted((headers or {}).keys()),
#         )

#         async with aiohttp.ClientSession(timeout=timeout) as session:
#             if method == "POST":
#                 payload = dict(body_params)
#                 payload.update(query_params)
#                 async with session.post(
#                     request_url,
#                     json=payload or None,
#                     headers=headers,
#                 ) as resp:
#                     body = await resp.text()
#                     status = resp.status
#             else:
#                 async with session.get(request_url, headers=headers) as resp:
#                     body = await resp.text()
#                     status = resp.status

#             if status >= 400:
#                 raise ValueError(f"Vendor API failed HTTP {status}: {body[:500]}")

#             try:
#                 data = json.loads(body)
#                 print(data, "data from dynamic vendor resolve API")
#             except json.JSONDecodeError as exc:
#                 raise ValueError(f"Vendor API returned non-JSON: {body[:500]}") from exc

#         ws_url = _extract_websocket_url_from_payload(data)
#         if not ws_url:
#             raise ValueError(f"Vendor API response missing WebSocket url field: {data}")

#         meta = _media_hints_from_resolve_payload(data if isinstance(data, dict) else {})
#         meta["raw"] = data if isinstance(data, dict) else {"value": data}
#         logger.info(
#             "Dynamic vendor API returned ws_url=%s media=%s",
#             ws_url,
#             {k: meta.get(k) for k in (
#                 "media_encoding",
#                 "media_sample_rate",
#                 "bot_media_encoding",
#                 "bot_media_sample_rate",
#                 "protocol_mode",
#             )},
#         )
#         return ws_url, meta

#     def build_custom_field(self, vendor: Dict[str, Any]) -> Optional[Dict[str, str]]:
#         _, _, _, custom_field = split_mandatory_params(parse_mandatory_params(vendor.get("mandatory_params")))
#         return custom_field or None


# def _normalize_encoding_name(value: Any) -> Optional[str]:
#     if value is None:
#         return None
#     v = str(value).strip().lower()
#     if not v:
#         return None
#     if v in {"mulaw", "pcmu", "g711u", "g711-ulaw", "audio/pcmu", "audio/mulaw"}:
#         return "mulaw"
#     if v in {"alaw", "pcma", "g711a", "g711-alaw", "audio/pcma", "audio/alaw"}:
#         return "alaw"
#     if v in {
#         "linear16",
#         "pcm",
#         "pcm_s16le",
#         "s16le",
#         "slin16",
#         "pcm16",
#         "audio/x-l16",
#         "audio/l16",
#         "audio/pcm",
#     }:
#         return "linear16"
#     return v


# def _safe_int(value: Any) -> Optional[int]:
#     try:
#         if value is None or str(value).strip() == "":
#             return None
#         return int(value)
#     except (TypeError, ValueError):
#         return None


# def _media_hints_from_resolve_payload(data: Dict[str, Any]) -> Dict[str, Any]:
#     """Extract encoding/sample-rate/protocol hints from vendor resolve API JSON."""
#     if not isinstance(data, dict):
#         return {}

#     media = data.get("mediaFormat") or data.get("media_format") or data.get("media") or {}
#     if not isinstance(media, dict):
#         media = {}

#     encoding = _normalize_encoding_name(
#         data.get("encoding")
#         or data.get("audio_encoding")
#         or data.get("caller_to_bot_encoding")
#         or media.get("encoding")
#     )
#     sample_rate = _safe_int(
#         data.get("sampleRate")
#         or data.get("sample_rate")
#         or data.get("caller_to_bot_sample_rate")
#         or media.get("sampleRate")
#         or media.get("sample_rate")
#     )
#     bot_encoding = _normalize_encoding_name(
#         data.get("bot_encoding")
#         or data.get("bot_audio_encoding")
#         or data.get("bot_to_caller_encoding")
#         or data.get("response_encoding")
#     ) or encoding
#     bot_sample_rate = _safe_int(
#         data.get("bot_sample_rate")
#         or data.get("bot_audio_sample_rate")
#         or data.get("bot_to_caller_sample_rate")
#         or data.get("response_sample_rate")
#     ) or sample_rate
#     protocol = str(
#         data.get("protocol")
#         or data.get("protocol_mode")
#         or data.get("protocolMode")
#         or ""
#     ).strip().lower() or None

#     return {
#         "media_encoding": encoding,
#         "media_sample_rate": sample_rate,
#         "bot_media_encoding": bot_encoding,
#         "bot_media_sample_rate": bot_sample_rate,
#         "protocol_mode": protocol,
#     }


# def _media_hints_from_ws_url(websocket_url: str) -> Dict[str, Any]:
#     """Allow encoding/sample-rate overrides via WS URL query params."""
#     try:
#         query = dict(parse_qsl(urlparse(websocket_url or "").query, keep_blank_values=True))
#     except Exception:
#         return {}
#     encoding = _normalize_encoding_name(
#         query.get("caller_to_bot_encoding") or query.get("encoding") or query.get("audio_encoding")
#     )
#     sample_rate = _safe_int(
#         query.get("caller_to_bot_sample_rate") or query.get("sample_rate") or query.get("sampleRate")
#     )
#     bot_encoding = _normalize_encoding_name(
#         query.get("bot_to_caller_encoding")
#         or query.get("bot_audio_encoding")
#         or query.get("bot_encoding")
#     ) or encoding
#     bot_sample_rate = _safe_int(
#         query.get("bot_to_caller_sample_rate")
#         or query.get("bot_sample_rate")
#         or query.get("botSampleRate")
#     ) or sample_rate
#     protocol = str(query.get("protocol") or query.get("protocol_mode") or "").strip().lower() or None
#     return {
#         "media_encoding": encoding,
#         "media_sample_rate": sample_rate,
#         "bot_media_encoding": bot_encoding,
#         "bot_media_sample_rate": bot_sample_rate,
#         "protocol_mode": protocol,
#     }


# def split_mandatory_params(
#     params: List[Dict[str, str]],
# ) -> Tuple[Dict[str, str], Dict[str, str], Dict[str, str], Dict[str, str]]:
#     query_params: Dict[str, str] = {}
#     header_params: Dict[str, str] = {}
#     body_params: Dict[str, str] = {}
#     custom_field: Dict[str, str] = {}

#     for item in params:
#         key = str(item.get("key") or "").strip()
#         value = str(item.get("value") or "").strip()
#         if not key or not value:
#             continue
#         custom_field[key] = value
#         location = _normalize_param_location(item.get("location"))
#         if location == "header":
#             header_key = _normalize_header_key(key)
#             header_params[header_key] = _normalize_header_value(header_key, value)
#         elif location == "body":
#             body_params[key] = value
#         else:
#             query_params[key] = value

#     return query_params, header_params, body_params, custom_field


# def _append_query_params(url: str, params: Dict[str, str]) -> str:
#     if not url or not params:
#         return url
#     parsed = urlparse(url)
#     existing = dict(parse_qsl(parsed.query, keep_blank_values=True))
#     existing.update(params)
#     return urlunparse(parsed._replace(query=urlencode(existing)))


# def _normalize_ws_url(url: str) -> str:
#     trimmed = (url or "").strip()
#     if trimmed.startswith("http://"):
#         return f"ws://{trimmed[len('http://'):]}"
#     if trimmed.startswith("https://"):
#         return f"wss://{trimmed[len('https://'):]}"
#     return trimmed


# def build_connection_preview(
#     vendor: Dict[str, Any],
#     query_params: Dict[str, str],
#     header_params: Dict[str, str],
#     body_params: Dict[str, str],
#     websocket_url: str,
# ) -> str:
#     lines: List[str] = []
#     url_type = str(vendor.get("url_type") or "direct").strip().lower()
#     base_url = (
#         str(vendor.get("websocket_url") or "").strip()
#         if url_type == "direct"
#         else str(vendor.get("resolve_api_url") or "").strip()
#     )

#     if url_type == "dynamic":
#         lines.append(f"Resolve Method: {str(vendor.get('resolve_api_method') or 'GET').upper()}")
#         lines.append(f"Resolve API URL: {base_url}")
#         lines.append("")
#         lines.append(f"Resolved WebSocket URL: {websocket_url}")
#     else:
#         lines.append(f"WebSocket URL: {websocket_url}")

#     if query_params:
#         lines.append("")
#         lines.append("Query Params:")
#         for key, value in query_params.items():
#             lines.append(f"  {key}={value}")

#     if header_params:
#         lines.append("")
#         lines.append("Headers:")
#         for key, value in header_params.items():
#             display = "***" if key.lower() == "authorization" else value
#             lines.append(f"  {key}: {display}")

#     if body_params:
#         lines.append("")
#         lines.append("Body:")
#         lines.append(json.dumps(body_params, indent=2))

#     return "\n".join(lines)



"""Resolve vendor WebSocket URLs (direct or dynamic API) with query/header parameters."""

from __future__ import annotations

import json
import logging
import re
import secrets
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import parse_qsl, quote, urlencode, urlparse, urlunparse

import aiohttp

from services.phone_identity import (
    detect_country_code,
    split_caller_identity,
    strip_country_code_from_number,
)

logger = logging.getLogger(__name__)

_TEMPLATE_PATTERN = re.compile(r"\{\{\s*([a-zA-Z0-9_]+)\s*\}\}")

_CUSTOMER_NUMBER_KEYS = frozenset(
    {"convox_caller_id", "from", "customer_number", "caller_id"}
)
_COUNTRY_CODE_KEYS = frozenset({"convox_country_code", "country_code"})


def _vendor_flag_enabled(vendor: Optional[Dict[str, Any]], key: str) -> bool:
    if not vendor:
        return False
    value = vendor.get(key)
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    return str(value or "").strip().lower() in {"1", "true", "yes", "y", "on"}


def _digits_only(value: Optional[str]) -> str:
    return "".join(ch for ch in str(value or "") if ch.isdigit())


def apply_identity_payload_flags(
    vendor: Optional[Dict[str, Any]],
    query_params: Dict[str, str],
    body_params: Dict[str, str],
    call_context: Optional[Dict[str, Any]],
) -> None:
    """
    Send customer number / country code on the vendor HTTP payload only when
    the vendor UI flags are enabled.

    Customer number is always sent without the country-code prefix
    (e.g. 917013334716 → 7013334716 with country 91).
    """
    customer_on = _vendor_flag_enabled(vendor, "customer_number_enabled")
    country_on = _vendor_flag_enabled(vendor, "country_code_enabled")
    from_number = (call_context or {}).get("from")
    parsed_cc, parsed_caller = split_caller_identity(from_number)
    configured_cc = (
        _digits_only(query_params.get("convox_country_code"))
        or _digits_only(body_params.get("convox_country_code"))
        or parsed_cc
        or detect_country_code(from_number)
    )
    caller = parsed_caller or strip_country_code_from_number(
        from_number,
        configured_cc,
    )

    for store in (query_params, body_params):
        if not customer_on:
            for key in list(store.keys()):
                if str(key).strip().lower() in _CUSTOMER_NUMBER_KEYS:
                    store.pop(key, None)
        else:
            for key in list(store.keys()):
                if str(key).strip().lower() in _CUSTOMER_NUMBER_KEYS:
                    store[key] = strip_country_code_from_number(store[key], configured_cc)
        if not country_on:
            for key in list(store.keys()):
                if str(key).strip().lower() in _COUNTRY_CODE_KEYS:
                    store.pop(key, None)

    # Query-location fields belong on the HTTP URL, not duplicated into JSON body.
    if customer_on and caller:
        query_params["convox_caller_id"] = caller
    if country_on and configured_cc:
        query_params.setdefault("convox_country_code", configured_cc)

    logger.info(
        "Vendor identity payload from=%r country=%s caller=%s "
        "customer_number_enabled=%s country_code_enabled=%s",
        from_number,
        configured_cc or "<omitted>",
        caller or "<omitted>",
        customer_on,
        country_on,
    )


def _context_for_http_payload(
    vendor: Optional[Dict[str, Any]],
    call_context: Optional[Dict[str, Any]],
) -> Dict[str, str]:
    """call_context keys allowed on HTTP resolve, gated by identity flags."""
    customer_on = _vendor_flag_enabled(vendor, "customer_number_enabled")
    country_on = _vendor_flag_enabled(vendor, "country_code_enabled")
    from_number = (call_context or {}).get("from")
    parsed_cc, _ = split_caller_identity(from_number)
    country = parsed_cc or detect_country_code(from_number)
    out: Dict[str, str] = {}
    for key, value in (call_context or {}).items():
        if value is None or str(value) == "":
            continue
        lowered = str(key).strip().lower()
        if lowered in _CUSTOMER_NUMBER_KEYS and not customer_on:
            continue
        if lowered in _COUNTRY_CODE_KEYS and not country_on:
            continue
        if lowered in _CUSTOMER_NUMBER_KEYS:
            out[str(key)] = strip_country_code_from_number(value, country)
        elif lowered in _COUNTRY_CODE_KEYS:
            out[str(key)] = _digits_only(value) or country
        else:
            out[str(key)] = str(value)
    return out



@dataclass
class ResolvedVendorConnection:
    websocket_url: str
    websocket_query: Dict[str, str]
    websocket_headers: Dict[str, str]
    websocket_body: Dict[str, str]
    custom_field: Dict[str, str]
    # Optional media hints from dynamic resolve API / URL query
    media_encoding: Optional[str] = None
    media_sample_rate: Optional[int] = None
    bot_media_encoding: Optional[str] = None
    bot_media_sample_rate: Optional[int] = None
    protocol_mode: Optional[str] = None
    resolve_raw: Optional[Dict[str, Any]] = None


def _normalize_param_location(location: Any) -> str:
    normalized = str(location or "query").strip().lower()
    if normalized == "header":
        return "header"
    if normalized == "body":
        return "body"
    return "query"


def _normalize_value_type(value_type: Any) -> str:
    normalized = str(value_type or "static").strip().lower()
    if normalized in {"dynamic", "auto"}:
        return normalized
    return "static"


def generate_call_unique_id() -> str:
    """New URL-safe id for every call, same shape as 5tJLAi7U-nEKuOJoPIqnhA."""
    return secrets.token_urlsafe(16)


_AUTH_HEADER_ALIASES = frozenset(
    {"access-token", "access_token", "accesstoken", "token", "bearer", "api-key", "api_key"}
)


def _normalize_header_key(key: str) -> str:
    normalized = (key or "").strip()
    if normalized.lower() in _AUTH_HEADER_ALIASES:
        return "Authorization"
    return normalized


def _normalize_header_value(key: str, value: str) -> str:
    trimmed = (value or "").strip()
    if not trimmed:
        return trimmed
    header_key = _normalize_header_key(key)
    if header_key.lower() == "authorization" and not trimmed.lower().startswith("bearer "):
        return f"Bearer {trimmed}"
    return trimmed


def _normalize_param_key(key: Any) -> str:
    """Accept client_id or {{client_id}} and store the bare name."""
    cleaned = str(key or "").strip()
    match = re.fullmatch(r"\{\{\s*([A-Za-z0-9_]+)\s*\}\}", cleaned)
    if match:
        return match.group(1)
    return cleaned



_CONTEXT_ALIASES = {
    "convox_call_id": ("convox_call_id", "call_sid", "call_uuid", "callsid"),
    "call_sid": ("call_sid", "convox_call_id", "call_uuid", "callsid"),
    "call_uuid": ("call_uuid", "call_sid", "convox_call_id"),
    "callsid": ("callsid", "call_sid", "convox_call_id"),
    "convox_caller_id": ("convox_caller_id", "from_number", "from"),
    "from_number": ("from_number", "from", "convox_caller_id"),
    "from": ("from", "from_number", "convox_caller_id"),
    "convox_called_id": ("convox_called_id", "to_number", "to"),
    "to_number": ("to_number", "to", "convox_called_id"),
    "to": ("to", "to_number", "convox_called_id"),
    "access_token": ("access_token", "token", "authorization"),
    "token": ("token", "access_token", "authorization"),
    "authorization": ("authorization", "access_token", "token"),
}


def _is_http_url(value: str) -> bool:
    return str(value or "").strip().lower().startswith(("http://", "https://"))


def _context_lookup(call_context: Dict[str, Any], key: str) -> Optional[str]:
    key = (key or "").strip().lower()
    if not key:
        return None
    for candidate in _CONTEXT_ALIASES.get(key, (key,)):
        resolved = call_context.get(candidate)
        if resolved is None or str(resolved).strip() == "":
            continue
        text_v = str(resolved).strip()
        if key in {"access_token", "token"} and text_v.lower().startswith("bearer "):
            return text_v[7:].strip()
        return text_v
    return None



def apply_call_context_templates(value: str, call_context: Optional[Dict[str, Any]]) -> str:
    if not value or not call_context:
        return value

    def _replace(match: re.Match[str]) -> str:
        key = match.group(1).lower()
        resolved = call_context.get(key)
        if resolved is None:
            return match.group(0)
        return str(resolved)

    return _TEMPLATE_PATTERN.sub(_replace, value)


def apply_resolved_param_templates(value: str, params: List[Dict[str, str]]) -> str:
    """Replace {{key}} in a WebSocket URL with the value resolved for that parameter."""
    if not value or not params:
        return value
    values: Dict[str, str] = {}
    for item in params:
        key = str(item.get("key") or "").strip().lower()
        resolved = str(item.get("value") or "").strip()
        if key and resolved:
            values[key] = resolved
    if not values:
        return value

    def _replace(match: re.Match[str]) -> str:
        resolved = values.get(match.group(1).lower())
        if resolved is None:
            return match.group(0)
        return quote(resolved, safe="")

    return _TEMPLATE_PATTERN.sub(_replace, value)


def template_keys_in(value: str) -> set:
    return {match.group(1).lower() for match in _TEMPLATE_PATTERN.finditer(value or "")}


def build_vendor_call_context(
    *,
    from_number: str = "",
    to_number: str = "",
    tenant_id: str = "",
    account_id: str = "",
    vendor_id: str = "",
    vendor_name: str = "",
    direction: str = "outbound",
    call_sid: str = "",
    authorization: str = "",
    extra: Optional[Dict[str, Any]] = None,
) -> Dict[str, str]:
    """Template values for vendor resolve APIs ({{convox_call_id}}, {{from}}, etc.)."""
    auth = str(authorization or "").strip()
    token = auth[7:].strip() if auth.lower().startswith("bearer ") else auth
    sid = str(call_sid or "").strip()
    caller = _digits_only(from_number) or str(from_number or "").strip()
    called = _digits_only(to_number) or str(to_number or "").strip()
    country = detect_country_code(called) or detect_country_code(from_number) or "91"
    ctx: Dict[str, str] = {
        "from": str(from_number or "").strip(),
        "to": str(to_number or "").strip(),
        "from_number": str(from_number or "").strip(),
        "to_number": str(to_number or "").strip(),
        "tenant_id": str(tenant_id or "").strip(),
        "account_id": str(account_id or "").strip(),
        "client_id": str(account_id or "").strip(),
        "vendor_id": str(vendor_id or "").strip(),
        "vendor_name": str(vendor_name or "").strip(),
        "direction": str(direction or "").strip(),
        "call_sid": sid,
        "call_uuid": sid,
        "callsid": sid,
        "convox_call_id": sid,
        "convox_caller_id": caller,
        "convox_called_id": called,
        "customer_number": called,
        "convox_country_code": country,
        "access_token": token,
        "token": token,
        "authorization": auth,
    }
    if extra:
        for raw_key, raw_val in extra.items():
            if raw_val is None:
                continue
            key = str(raw_key).strip().lower()
            if key and key not in ctx:
                ctx[key] = str(raw_val)
    return ctx


def parse_mandatory_params(raw: Any) -> List[Dict[str, str]]:
    """Parse stored mandatory params into normalized dict rows."""
    if not raw:
        return []

    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except json.JSONDecodeError:
            return []

    if isinstance(raw, dict):
        return [
            {
                "key": _normalize_param_key(key),
                "value": str(value),
                "location": "query",
                "value_type": "static",
                "resolve_api_url": "",
                "resolve_api_method": "GET",
                "resolve_value_key": "",
            }
            for key, value in raw.items()
            if key and value is not None and str(value) != ""
        ]

    if not isinstance(raw, list):
        return []

    parsed: List[Dict[str, str]] = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        key = _normalize_param_key(item.get("key"))
        if not key:
            continue
        parsed.append(
            {
                "key": key,
                "value": str(item.get("value") or "").strip(),
                "location": _normalize_param_location(item.get("location")),
                "value_type": _normalize_value_type(item.get("value_type")),
                "resolve_api_url": str(item.get("resolve_api_url") or "").strip(),
                "resolve_api_method": str(item.get("resolve_api_method") or "GET").strip().upper(),
                "resolve_value_key": str(item.get("resolve_value_key") or "").strip(),
            }
        )
    return parsed


def _extract_json_path(data: Any, path: str) -> Optional[str]:
    if path == "":
        return None
    current = data
    for part in path.split("."):
        if isinstance(current, dict) and part in current:
            current = current[part]
        else:
            return None
    if current is None:
        return None
    return str(current)


def _pick_ws_url_string(value: Any) -> Optional[str]:
    if not isinstance(value, str):
        return None
    cleaned = value.strip()
    if cleaned.lower().startswith(("ws://", "wss://")):
        return cleaned
    return None


def _extract_websocket_url_from_payload(data: Any) -> Optional[str]:
    """
    Resolve bot WebSocket URL from dynamic vendor JSON.

    Supports existing top-level keys plus Graze nested shape:
      {"data": {"GrazeAnswerWebhook": {"websocket_url": "wss://..."}}}
    """
    if isinstance(data, str):
        return _pick_ws_url_string(data)
    if not isinstance(data, dict):
        return None

    # Existing top-level keys (unchanged priority).
    for key in ("url", "websocket_url", "WebSocketURL", "ws_url", "wss_url"):
        picked = _pick_ws_url_string(data.get(key))
        if picked:
            return picked

    # Graze / nested paths.
    for path in (
        "data.GrazeAnswerWebhook.websocket_url",
        "data.graze_answer_webhook.websocket_url",
        "GrazeAnswerWebhook.websocket_url",
        "data.websocket_url",
        "result.websocket_url",
        "payload.websocket_url",
    ):
        picked = _pick_ws_url_string(_extract_json_path(data, path))
        if picked:
            return picked

    return None


def _extract_dynamic_value(data: Any, param: Dict[str, str]) -> str:
    candidates = [
        param.get("resolve_value_key") or "",
        param.get("key") or "",
        "value",
        "token",
        "access_token",
    ]
    for candidate in candidates:
        if not candidate:
            continue
        extracted = _extract_json_path(data, candidate)
        if extracted:
            return extracted
    if isinstance(data, str) and data.strip():
        return data.strip()
    raise ValueError(
        f"Dynamic parameter '{param.get('key')}' API response missing value field"
    )


class VendorWebSocketService:
    async def resolve_vendor_connection(
        self,
        vendor: Dict[str, Any],
        call_context: Optional[Dict[str, Any]] = None,
    ) -> ResolvedVendorConnection:
        params = parse_mandatory_params(vendor.get("mandatory_params"))
        resolved_params = await self._resolve_param_values(params, call_context)
        query_params, header_params, body_params, custom_field = split_mandatory_params(resolved_params)
        apply_identity_payload_flags(vendor, query_params, body_params, call_context)

        url_type = str(vendor.get("url_type") or "direct").strip().lower()
        resolve_meta: Dict[str, Any] = {}
        if url_type == "dynamic":
            api_url = str(vendor.get("resolve_api_url") or "").strip()
            if not api_url:
                raise ValueError("Dynamic vendor is missing resolve_api_url")
            method = str(vendor.get("resolve_api_method") or "GET").strip().upper()
            ws_url, resolve_meta = await self._fetch_dynamic_websocket_url(
                api_url,
                method,
                query_params,
                header_params,
                body_params,
                call_context,
                vendor=vendor,
            )
            logger.info(
                "Dynamic vendor resolve API OK vendor_id=%s method=%s api=%s ws_url=%s "
                "encoding=%s sample_rate=%s bot_encoding=%s bot_sample_rate=%s protocol=%s",
                vendor.get("vendor_id") or vendor.get("id"),
                method,
                api_url,
                ws_url,
                resolve_meta.get("media_encoding") or "none",
                resolve_meta.get("media_sample_rate") or "none",
                resolve_meta.get("bot_media_encoding") or "none",
                resolve_meta.get("bot_media_sample_rate") or "none",
                resolve_meta.get("protocol_mode") or "none",
            )
        else:
            ws_url = str(vendor.get("websocket_url") or "").strip()
            if not ws_url:
                raise ValueError("Direct vendor is missing websocket_url")
            # Direct vendors sometimes store an HTTPS telephony inbound API
            # (e.g. Kapture) that returns {"url":"wss://..."}. Fetch that first;
            # do not naively rewrite https:// → wss:// on the API path.
            if _is_http_url(ws_url):
                ws_url, resolve_meta = await self._fetch_dynamic_websocket_url(
                    ws_url,
                    "GET",
                    query_params,
                    header_params,
                    body_params,
                    call_context,
                    vendor=vendor,
                )
                logger.info(
                    "Direct vendor HTTP inbound resolved to ws_url=%s vendor_id=%s",
                    ws_url,
                    vendor.get("vendor_id") or vendor.get("id"),
                )

        ws_url = _normalize_ws_url(ws_url)
        path_template_keys = template_keys_in(ws_url)
        ws_url = apply_resolved_param_templates(ws_url, resolved_params)
        ws_url = apply_call_context_templates(ws_url, call_context)
        if "unique_id" in template_keys_in(ws_url):
            generated_unique_id = generate_call_unique_id()
            ws_url = apply_resolved_param_templates(
                ws_url,
                [{"key": "unique_id", "value": generated_unique_id}],
            )
            custom_field["unique_id"] = generated_unique_id
        if path_template_keys:
            query_params = {
                key: value
                for key, value in query_params.items()
                if key.lower() not in path_template_keys
            }
        parsed_url = urlparse(ws_url)

        if parsed_url.port != 9180:
            host = (parsed_url.hostname or "").lower()
            path = (parsed_url.path or "").lower()
            # orchestrator_inbound bots stream 8 kHz PCM; other Kapture hosts often 16 kHz.
            if "orchestrator_inbound" in path:
                sample_rate = "8000"
            elif "kapturecrm.com" in host:
                sample_rate = "16000"
            else:
                sample_rate = "8000"
            ws_url = _append_query_params(ws_url, {
                "encoding": "linear16",
                "sample_rate": sample_rate,
            })
        if not ws_url.startswith(("ws://", "wss://")):
            raise ValueError(f"Resolved URL is not a WebSocket URL: {ws_url}")

        ws_url = _append_query_params(ws_url, query_params)
        # ws_url = _append_query_params(ws_url, {
        #     "encoding": "linear16",
        #     "sample_rate": "8000",
        # })
        url_media = _media_hints_from_ws_url(ws_url)
        media_encoding = resolve_meta.get("media_encoding") or url_media.get("media_encoding")
        media_sample_rate = resolve_meta.get("media_sample_rate") or url_media.get("media_sample_rate")
        bot_media_encoding = (
            resolve_meta.get("bot_media_encoding")
            or url_media.get("bot_media_encoding")
            or media_encoding
        )
        bot_media_sample_rate = (
            resolve_meta.get("bot_media_sample_rate")
            or url_media.get("bot_media_sample_rate")
            or media_sample_rate
        )
        protocol_mode = resolve_meta.get("protocol_mode") or url_media.get("protocol_mode")

        connection = ResolvedVendorConnection(
            websocket_url=ws_url,
            websocket_query=query_params,
            websocket_headers=header_params,
            websocket_body=body_params,
            custom_field=custom_field,
            media_encoding=media_encoding,
            media_sample_rate=media_sample_rate,
            bot_media_encoding=bot_media_encoding,
            bot_media_sample_rate=bot_media_sample_rate,
            protocol_mode=protocol_mode,
            resolve_raw=resolve_meta.get("raw") if isinstance(resolve_meta.get("raw"), dict) else None,
        )
        logger.info(
            "Vendor connection resolved url_type=%s ws_url=%s encoding=%s@%s bot=%s@%s protocol=%s",
            url_type,
            ws_url,
            connection.media_encoding or "default",
            connection.media_sample_rate or "default",
            connection.bot_media_encoding or "default",
            connection.bot_media_sample_rate or "default",
            connection.protocol_mode or "auto",
        )
        return connection

    async def _resolve_param_values(
        self,
        params: List[Dict[str, str]],
        call_context: Optional[Dict[str, Any]],
    ) -> List[Dict[str, str]]:
        resolved: List[Dict[str, str]] = []
        resolved_headers: Dict[str, str] = {}

        for param in params:
            key = str(param.get("key") or "").strip()
            if not key:
                continue

            value_type = _normalize_value_type(param.get("value_type"))
            if value_type == "auto":
                value = generate_call_unique_id()
            elif value_type == "dynamic":
                # Vendor UI often stores {{convox_call_id}} as resolve_api_url.
                # That is a call-context placeholder, not an HTTP endpoint.
                fallback = apply_call_context_templates(
                    str(param.get("value") or "").strip(),
                    call_context,
                )
                resolve_url = apply_call_context_templates(
                    str(param.get("resolve_api_url") or "").strip(),
                    call_context,
                )
                if resolve_url and not _is_http_url(resolve_url) and "{{" not in resolve_url:
                    value = resolve_url
                    logger.info(
                        "Vendor param '%s' used call-context value instead of HTTP resolve URL",
                        key,
                    )
                elif not _is_http_url(resolve_url):
                    value = fallback or _context_lookup(call_context or {}, key) or ""
                    if not value:
                        raise ValueError(
                            f"Dynamic parameter '{key}' is missing a real resolve_api_url "
                            f"(got '{param.get('resolve_api_url') or ''}')"
                        )
                else:
                    try:
                        value = await self._fetch_dynamic_param_value(
                            param,
                            call_context,
                            resolved_headers,
                        )
                    except Exception as exc:
                        if fallback:
                            logger.warning(
                                "Dynamic param '%s' API failed (%s); using fallback/sample value",
                                key,
                                exc,
                            )
                            value = fallback
                        else:
                            raise
                    if not value and fallback:
                        logger.warning(
                            "Dynamic param '%s' API returned empty value; using fallback/sample",
                            key,
                        )
                        value = fallback
            else:
                value = apply_call_context_templates(
                    str(param.get("value") or "").strip(),
                    call_context,
                )

            if not value:
                raise ValueError(f"Mandatory parameter '{key}' resolved to an empty value")

            row = dict(param)
            row["value"] = value
            resolved.append(row)

            if _normalize_param_location(row.get("location")) == "header":
                resolved_headers[_normalize_header_key(key)] = _normalize_header_value(key, value)

        return resolved

    async def _fetch_dynamic_param_value(
        self,
        param: Dict[str, str],
        call_context: Optional[Dict[str, Any]],
        header_params: Dict[str, str],
    ) -> str:
        api_url = apply_call_context_templates(
            str(param.get("resolve_api_url") or "").strip(),
            call_context,
        )
        if not api_url:
            raise ValueError(f"Dynamic parameter '{param.get('key')}' is missing resolve_api_url")

        method = str(param.get("resolve_api_method") or "GET").strip().upper()
        request_context = {
            key: str(value)
            for key, value in (call_context or {}).items()
            if value is not None and str(value) != ""
        }
        timeout = aiohttp.ClientTimeout(total=30)
        headers = header_params or None

        async with aiohttp.ClientSession(timeout=timeout) as session:
            if method == "POST":
                async with session.post(
                    api_url,
                    json=request_context or None,
                    headers=headers,
                ) as resp:
                    body = await resp.text()
            else:
                request_url = _append_query_params(api_url, request_context)
                async with session.get(request_url, headers=headers) as resp:
                    body = await resp.text()

            if resp.status >= 400:
                raise ValueError(
                    f"Dynamic parameter '{param.get('key')}' API failed HTTP {resp.status}: {body[:500]}"
                )

            try:
                data = json.loads(body)
            except json.JSONDecodeError as exc:
                raise ValueError(
                    f"Dynamic parameter '{param.get('key')}' API returned non-JSON: {body[:500]}"
                ) from exc

        return _extract_dynamic_value(data, param)

    async def resolve_websocket_url(
        self,
        vendor: Dict[str, Any],
        call_context: Optional[Dict[str, Any]] = None,
    ) -> str:
        resolved = await self.resolve_vendor_connection(vendor, call_context=call_context)
        return resolved.websocket_url

    async def _fetch_dynamic_websocket_url(
        self,
        api_url: str,
        method: str,
        query_params: Dict[str, str],
        header_params: Dict[str, str],
        body_params: Dict[str, str],
        call_context: Optional[Dict[str, Any]] = None,
        vendor: Optional[Dict[str, Any]] = None,
    ) -> Tuple[str, Dict[str, Any]]:
        request_url = apply_call_context_templates(api_url, call_context)
        context_payload = _context_for_http_payload(vendor, call_context)
        json_body: Dict[str, str] = {}
        merged_query = dict(query_params)
        if method == "GET":
            for key, value in context_payload.items():
                merged_query.setdefault(str(key), str(value))
        else:
            json_body = dict(body_params)
        # location=query must be on the HTTP URL for GET and POST.
        request_url = _append_query_params(request_url, merged_query)
        timeout = aiohttp.ClientTimeout(total=30)
        headers = header_params or None

        logger.info(
            "Calling dynamic vendor resolve API method=%s url=%s headers_keys=%s "
            "customer_number_enabled=%s country_code_enabled=%s",
            method,
            request_url,
            sorted((headers or {}).keys()),
            _vendor_flag_enabled(vendor, "customer_number_enabled"),
            _vendor_flag_enabled(vendor, "country_code_enabled"),
        )
        logger.info(
            "Vendor resolve request payload method=%s url=%s json_body=%s query_on_url=%s",
            method,
            request_url,
            json.dumps(json_body, default=str) if json_body else "{}",
            dict(parse_qsl(urlparse(request_url).query, keep_blank_values=True)),
        )

        async with aiohttp.ClientSession(timeout=timeout) as session:
            if method == "POST":
                payload = json_body
                async with session.post(
                    request_url,
                    json=payload or None,
                    headers=headers,
                ) as resp:
                    body = await resp.text()
                    status = resp.status
            else:
                async with session.get(request_url, headers=headers) as resp:
                    body = await resp.text()
                    status = resp.status

            if status >= 400:
                raise ValueError(f"Vendor API failed HTTP {status}: {body[:500]}")

            try:
                data = json.loads(body)
                print(data, "data from dynamic vendor resolve API")
            except json.JSONDecodeError as exc:
                raise ValueError(f"Vendor API returned non-JSON: {body[:500]}") from exc

        ws_url = _extract_websocket_url_from_payload(data)
        if not ws_url:
            raise ValueError(f"Vendor API response missing WebSocket url field: {data}")

        meta = _media_hints_from_resolve_payload(data if isinstance(data, dict) else {})
        meta["raw"] = data if isinstance(data, dict) else {"value": data}
        logger.info(
            "Dynamic vendor API returned ws_url=%s media=%s",
            ws_url,
            {k: meta.get(k) for k in (
                "media_encoding",
                "media_sample_rate",
                "bot_media_encoding",
                "bot_media_sample_rate",
                "protocol_mode",
            )},
        )
        return ws_url, meta

    def build_custom_field(self, vendor: Dict[str, Any]) -> Optional[Dict[str, str]]:
        _, _, _, custom_field = split_mandatory_params(parse_mandatory_params(vendor.get("mandatory_params")))
        return custom_field or None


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
        "linear16",
        "pcm",
        "pcm_s16le",
        "s16le",
        "slin16",
        "pcm16",
        "audio/x-l16",
        "audio/l16",
        "audio/pcm",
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


def _media_hints_from_resolve_payload(data: Dict[str, Any]) -> Dict[str, Any]:
    """Extract encoding/sample-rate/protocol hints from vendor resolve API JSON."""
    if not isinstance(data, dict):
        return {}

    media = data.get("mediaFormat") or data.get("media_format") or data.get("media") or {}
    if not isinstance(media, dict):
        media = {}

    encoding = _normalize_encoding_name(
        data.get("encoding")
        or data.get("audio_encoding")
        or data.get("caller_to_bot_encoding")
        or media.get("encoding")
    )
    sample_rate = _safe_int(
        data.get("sampleRate")
        or data.get("sample_rate")
        or data.get("caller_to_bot_sample_rate")
        or media.get("sampleRate")
        or media.get("sample_rate")
    )
    bot_encoding = _normalize_encoding_name(
        data.get("bot_encoding")
        or data.get("bot_audio_encoding")
        or data.get("bot_to_caller_encoding")
        or data.get("response_encoding")
    ) or encoding
    bot_sample_rate = _safe_int(
        data.get("bot_sample_rate")
        or data.get("bot_audio_sample_rate")
        or data.get("bot_to_caller_sample_rate")
        or data.get("response_sample_rate")
    ) or sample_rate
    protocol = str(
        data.get("protocol")
        or data.get("protocol_mode")
        or data.get("protocolMode")
        or ""
    ).strip().lower() or None

    return {
        "media_encoding": encoding,
        "media_sample_rate": sample_rate,
        "bot_media_encoding": bot_encoding,
        "bot_media_sample_rate": bot_sample_rate,
        "protocol_mode": protocol,
    }


def _media_hints_from_ws_url(websocket_url: str) -> Dict[str, Any]:
    """Allow encoding/sample-rate overrides via WS URL query params."""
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


def split_mandatory_params(
    params: List[Dict[str, str]],
) -> Tuple[Dict[str, str], Dict[str, str], Dict[str, str], Dict[str, str]]:
    query_params: Dict[str, str] = {}
    header_params: Dict[str, str] = {}
    body_params: Dict[str, str] = {}
    custom_field: Dict[str, str] = {}

    for item in params:
        key = str(item.get("key") or "").strip()
        value = str(item.get("value") or "").strip()
        if not key or not value:
            continue
        custom_field[key] = value
        location = _normalize_param_location(item.get("location"))
        if location == "header":
            header_key = _normalize_header_key(key)
            header_params[header_key] = _normalize_header_value(header_key, value)
        elif location == "body":
            body_params[key] = value
        else:
            query_params[key] = value

    return query_params, header_params, body_params, custom_field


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


def build_connection_preview(
    vendor: Dict[str, Any],
    query_params: Dict[str, str],
    header_params: Dict[str, str],
    body_params: Dict[str, str],
    websocket_url: str,
) -> str:
    lines: List[str] = []
    url_type = str(vendor.get("url_type") or "direct").strip().lower()
    base_url = (
        str(vendor.get("websocket_url") or "").strip()
        if url_type == "direct"
        else str(vendor.get("resolve_api_url") or "").strip()
    )

    if url_type == "dynamic":
        lines.append(f"Resolve Method: {str(vendor.get('resolve_api_method') or 'GET').upper()}")
        lines.append(f"Resolve API URL: {base_url}")
        lines.append("")
        lines.append(f"Resolved WebSocket URL: {websocket_url}")
    else:
        lines.append(f"WebSocket URL: {websocket_url}")

    if query_params:
        lines.append("")
        lines.append("Query Params:")
        for key, value in query_params.items():
            lines.append(f"  {key}={value}")

    if header_params:
        lines.append("")
        lines.append("Headers:")
        for key, value in header_params.items():
            display = "***" if key.lower() == "authorization" else value
            lines.append(f"  {key}: {display}")

    if body_params:
        lines.append("")
        lines.append("Body:")
        lines.append(json.dumps(body_params, indent=2))

    return "\n".join(lines)

