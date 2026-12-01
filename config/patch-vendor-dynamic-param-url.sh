#!/usr/bin/env bash
# Fix VendorCalls/connect 400 when mandatory_params store {{convox_call_id}} as resolve_api_url.
# That expands to a UUID; aiohttp/yarl raises InvalidURL (ValueError) → opaque 400 detail=UUID.
# Run: sudo bash /var/www/html/livekit/config/patch-vendor-dynamic-param-url.sh
set -euo pipefail

if [[ "${EUID:-$(id -u)}" -ne 0 ]]; then
  echo "Run with sudo: sudo bash $0"
  exit 1
fi

python3 - <<'PY'
from pathlib import Path

path = Path("/var/www/html/livekit/services/vendor_websocket_service.py")
text = path.read_text()

if "Vendor param '%s' used call-context value instead of HTTP resolve URL" in text:
    # Only count as patched if that string is in active (non-comment) code near _resolve_param_values
    active = "\n".join(
        line for line in text.splitlines()
        if "used call-context value instead of HTTP resolve URL" in line and not line.lstrip().startswith("#")
    )
    if active:
        print("Already patched")
        raise SystemExit(0)

helpers = '''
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


'''

# Insert helpers once before the live apply_call_context_templates (skip commented copies)
needle = "\ndef apply_call_context_templates(value: str, call_context: Optional[Dict[str, Any]]) -> str:"
idx = text.find(needle)
if idx < 0:
    raise SystemExit("live apply_call_context_templates not found")
# Avoid double-insert
before = text[max(0, idx - 400):idx]
if "def _is_http_url(" not in before:
    text = text[:idx] + "\n" + helpers + text[idx:]

old = '''            elif value_type == "dynamic":
                fallback = apply_call_context_templates(
                    str(param.get("value") or "").strip(),
                    call_context,
                )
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
'''

new = '''            elif value_type == "dynamic":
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
'''

if old not in text:
    raise SystemExit("Expected dynamic-param block not found — file may have changed")
path.write_text(text.replace(old, new, 1))
print("Patched:", path)
PY

echo
echo "Restart API:"
echo "  sudo systemctl restart livekit-api"
