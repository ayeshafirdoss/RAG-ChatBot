#!/usr/bin/env python3
"""Export FastAPI OpenAPI as a Postman Collection v2.1 with sample bodies."""

from __future__ import annotations

import json
import re
import sys
import uuid
from copy import deepcopy
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

SAMPLE_OVERRIDES: dict[str, dict[str, Any]] = {
    "LoginRequest": {
        "client_id": "demo_client",
        "password": "ChangeMe@123",
    },
    "CallConnectRequest": {
        "ClientId": "convox",
        "From": "918000000001",
        "To": "919876543210",
        "StatusCallback": "https://example.com/webhooks/call-status",
        "WebsocketUrl": "wss://voicebot.example.com/stream",
        "custom_field": {
            "bot_id": "12",
            "customer_name": "Rahul",
            "order_id": "ORD-1001",
        },
    },
    "BulkCallConnectRequest": {
        "ClientId": "convox",
        "From": "918000000001",
        "To": ["919876543210", "919876543211"],
        "StatusCallback": "https://example.com/webhooks/call-status",
        "WebsocketUrl": "wss://voicebot.example.com/stream",
        "custom_field": {"bot_id": "12"},
    },
    "VendorCallConnectRequest": {
        "vendor_id": 1,
        "From": "918000000001",
        "To": "919876543210",
        "StatusCallback": "https://example.com/webhooks/call-status",
    },
    "VendorNameCallConnectRequest": {
        "vendor_name": "Acme Voicebot",
        "websocket_url": "wss://voicebot.example.com/stream",
        "customer_number": "919876543210",
        "user_key": "website-user-key-001",
        "from_number": "918000000001",
        "otp_code": "123456",
        "StatusCallback": "https://example.com/webhooks/call-status",
    },
    "VendorCallSendOtpRequest": {
        "customer_number": "919876543210",
        "user_key": "website-user-key-001",
        "vendor_name": "Acme Voicebot",
        "from_number": "918000000001",
        "websocket_url": "wss://voicebot.example.com/stream",
    },
    "VendorCreateRequest": {
        "vendor_name": "Acme Voicebot",
        "callback_url": "https://example.com/webhooks/vendor-status",
        "callback_enabled": True,
        "call_end_api_enabled": False,
        "call_end_api_url": "https://example.com/webhooks/call-end",
        "call_end_api_method": "POST",
        "call_end_api_timeout_ms": 10000,
        "status": "active",
        "url_type": "direct",
        "websocket_url": "wss://voicebot.example.com/stream",
        "mandatory_params": [
            {
                "key": "call_sid",
                "location": "query",
                "value_type": "static",
                "value": "{{call_sid}}",
            }
        ],
    },
    "VendorUpdateRequest": {
        "vendor_name": "Acme Voicebot Updated",
        "status": "active",
        "callback_enabled": True,
        "callback_url": "https://example.com/webhooks/vendor-status",
        "websocket_url": "wss://voicebot.example.com/stream",
    },
    "MallVendorOnboardRequest": {
        "vendor_name": "Mall Vendor",
        "contact_email": "vendor@example.com",
        "contact_phone": "919876543210",
        "websocket_url": "wss://voicebot.example.com/stream",
        "callback_url": "https://example.com/webhooks/mall-status",
        "bot_name": "Mall Assistant",
        "bot_provider": "groq",
        "system_prompt": "You are a helpful mall assistant.",
        "max_channels": 20,
        "max_dids": 5,
        "client_id": "convox",
    },
    "CampaignCreateRequest": {
        "campaign_name": "Outbound Demo Campaign",
        "vendor_id": 1,
        "websocket_url": "wss://voicebot.example.com/stream",
        "status_callback_url": "https://example.com/webhooks/campaign-status",
        "from_number": "918000000001",
        "channels": 2,
        "custom_fields": {"source": "postman"},
        "recording_enabled": True,
        "did_management_enabled": False,
        "did_retry_interval_minutes": 20,
        "selected_dids": ["918000000001"],
    },
    "CampaignUpdateRequest": {
        "campaign_name": "Outbound Demo Campaign Updated",
        "channels": 3,
        "recording_enabled": True,
    },
    "CRMDetailCreateRequest": {
        "crm_name": "Sales CRM",
        "campaign_id": 1,
        "no_of_fields": 2,
        "general_json_fields": {"city": "Bengaluru"},
        "crm_json_fields": {"lead_score": "hot"},
    },
    "CRMDetailUpdateRequest": {
        "crm_name": "Sales CRM Updated",
        "no_of_fields": 3,
        "crm_json_fields": {"lead_score": "warm"},
    },
    "SequentialVendorCallRequest": {
        "customer_number": "919876543210",
        "account_id": "convox",
        "delay_seconds": 60,
        "vendor_ids": [1, 2],
        "StatusCallback": "https://example.com/webhooks/call-status",
        "run_in_background": True,
    },
    "BotCreateRequest": {
        "bot_name": "Support Bot",
        "campaign_id": 1,
        "provider": "groq",
        "models": {"llm": "llama-3.1-8b-instant", "stt": "saarika:v2.5", "tts": "bulbul:v2"},
        "voice_settings": {"voice_id": "anushka", "language": "en-IN"},
        "system_prompt": "You are a helpful voice assistant.",
        "runtime_prompt": "Keep answers short.",
        "temperature": 0.7,
        "max_tokens": 1000,
        "status": "draft",
        "tools": [],
        "validations": [],
        "rag_documents": [],
        "credits": {
            "llm_credit_limit": 100,
            "llm_credit_used": 0,
            "stt_credit_limit": 100,
            "stt_credit_used": 0,
            "tts_credit_limit": 100,
            "tts_credit_used": 0,
        },
    },
    "BotUpdateRequest": {
        "bot_name": "Support Bot Updated",
        "status": "active",
        "temperature": 0.5,
    },
    "BotTestRequest": {"message": "Hello, what can you help me with?", "session_id": "test-session-1"},
    "ChatbotMessageRequest": {
        "message": "What are your business hours?",
        "session_id": "chat-session-1",
        "include_audio": False,
    },
    "ChatbotSynthesizeRequest": {"text": "Thank you for calling. How can I help you today?"},
    "ChatbotCloseSessionRequest": {"session_id": "chat-session-1", "interaction_mode": "chat"},
    "BotDocumentsRemoveRequest": {"documents": ["faq.pdf"]},
    "TtsVoiceCreateRequest": {
        "voice_id": "anushka",
        "provider_name": "sarvam",
        "voice_name": "anushka",
        "renamed_voice": "Anushka English",
        "language": "en-IN",
        "tts_model": "bulbul:v2",
        "description": "Default female voice",
        "status": "active",
        "sort_order": 1,
    },
    "TtsVoiceUpdateRequest": {
        "renamed_voice": "Anushka EN",
        "status": "active",
        "sort_order": 1,
    },
    "TenantProviderConfigRequest": {
        "client_id": "convox",
        "calling_feature": "voicebot",
        "stt_provider": "sarvam",
        "tts_provider": "sarvam",
        "llm_provider": "groq",
        "stt_language": "en-IN",
        "stt_model": "saarika:v2.5",
        "llm_model_default": "llama-3.1-8b-instant",
        "status": "active",
        "enabled_voice_ids": ["anushka"],
        "secrets": {
            "groq": {"api_key": "gsk_sample_replace_me"},
            "sarvam": {"api_key": "sk_sarvam_sample_replace_me"},
        },
    },
    "SipContextSaveRequest": {
        "customer_name": "Acme SIP",
        "server_type": "asterisk",
        "server_ip": "10.10.10.10",
        "status": "active",
        "context": {
            "contextName": "acme-in",
            "peerName": "AI",
            "type": "peer",
            "username": "acmeuser",
            "password": "SipPass@123",
            "hostIp": "10.10.10.10",
            "hostPort": "5060",
            "fromUser": "918000000001",
            "fromDomain": "sip.example.com",
            "authType": "userpass",
            "transport": "udp",
            "nat": True,
            "allowCodecs": "ulaw",
        },
    },
    "SipDialplanSaveRequest": {
        "customer_name": "Acme SIP",
        "server_type": "asterisk",
        "server_ip": "10.10.10.10",
        "status": "active",
        "dialplan": {
            "inboundDid": "918000000001",
            "inboundDestinationType": "SIP",
            "inboundDestinationIp": "10.10.10.20",
            "inboundDialOptions": "tTo",
            "inboundTimeoutSeconds": 30,
            "outboundDialPattern": "_X.",
            "outboundCallerIdNumber": "918000000001",
            "outboundDestinationType": "SIP",
            "outboundPublicIp": "203.0.113.10",
            "outboundDialOptions": "tTo",
            "outboundTimeoutSeconds": 30,
        },
    },
    "SipCustomerUpdateRequest": {
        "customer_name": "Acme SIP",
        "status": "active",
        "server_ip": "10.10.10.11",
    },
    "SipOperationRequest": {
        "operation": "reload",
        "customer_name": "Acme SIP",
        "payload": {"reason": "postman-test"},
    },
}


def example_from_schema(schema: dict[str, Any], components: dict[str, Any], name: str | None = None) -> Any:
    if not schema:
        return {}
    schema = resolve_ref(schema, components)
    if name and name in SAMPLE_OVERRIDES:
        return deepcopy(SAMPLE_OVERRIDES[name])
    if "example" in schema:
        return schema["example"]
    if "examples" in schema and isinstance(schema["examples"], list) and schema["examples"]:
        return schema["examples"][0]
    if "default" in schema:
        return schema["default"]
    if "enum" in schema and schema["enum"]:
        return schema["enum"][0]
    schema_type = schema.get("type")
    if "allOf" in schema:
        merged: dict[str, Any] = {}
        for part in schema["allOf"]:
            val = example_from_schema(part, components)
            if isinstance(val, dict):
                merged.update(val)
        return merged or {}
    if "anyOf" in schema or "oneOf" in schema:
        options = schema.get("anyOf") or schema.get("oneOf") or []
        for opt in options:
            resolved = resolve_ref(opt, components)
            if resolved.get("type") != "null":
                return example_from_schema(resolved, components)
        return None
    if schema_type == "object" or "properties" in schema:
        props = schema.get("properties") or {}
        obj = {}
        for key, prop in props.items():
            ref_name = None
            if "$ref" in (prop or {}):
                ref_name = (prop["$ref"] or "").split("/")[-1]
            obj[key] = example_from_schema(prop, components, ref_name)
        return obj
    if schema_type == "array":
        item = example_from_schema(schema.get("items") or {}, components)
        return [item]
    if schema_type == "integer":
        return schema.get("minimum", 1)
    if schema_type == "number":
        return 1.0
    if schema_type == "boolean":
        return True
    if schema_type == "string":
        fmt = schema.get("format")
        if fmt == "binary":
            return None
        if fmt == "date":
            return "2026-04-08"
        if fmt == "date-time":
            return "2026-04-08T10:00:00Z"
        if fmt == "email":
            return "user@example.com"
        if fmt == "uri":
            return "https://example.com"
        return "sample"
    return None


def resolve_ref(schema: dict[str, Any], components: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(schema, dict):
        return {}
    ref = schema.get("$ref")
    if not ref:
        return schema
    key = ref.split("/")[-1]
    schemas = (components or {}).get("schemas") or {}
    resolved = deepcopy(schemas.get(key) or {})
    resolved["_ref_name"] = key
    return resolved


def path_to_postman_url(path: str) -> dict[str, Any]:
    raw = "{{baseUrl}}" + path
    segments = []
    for part in path.strip("/").split("/"):
        if not part:
            continue
        if part.startswith("{") and part.endswith("}"):
            name = part[1:-1]
            segments.append("{{" + name + "}}")
            raw = raw.replace("{" + name + "}", "{{" + name + "}}")
        else:
            segments.append(part)
    return {
        "raw": raw,
        "host": ["{{baseUrl}}"],
        "path": segments,
    }


def query_params(operation: dict[str, Any], components: dict[str, Any]) -> list[dict[str, Any]]:
    params = []
    for p in operation.get("parameters") or []:
        p = resolve_ref(p, components) if "$ref" in p else p
        if p.get("in") != "query":
            continue
        schema = p.get("schema") or {}
        ref_name = schema.get("$ref", "").split("/")[-1] if "$ref" in schema else None
        example = p.get("example")
        if example is None:
            example = example_from_schema(schema, components, ref_name)
        if example is None:
            example = ""
        params.append(
            {
                "key": p.get("name"),
                "value": str(example),
                "description": p.get("description") or "",
                "disabled": not p.get("required", False),
            }
        )
    return params


def request_body(operation: dict[str, Any], components: dict[str, Any]) -> tuple[dict[str, Any] | None, str]:
    body = operation.get("requestBody") or {}
    content = body.get("content") or {}
    if "application/json" in content:
        schema = content["application/json"].get("schema") or {}
        ref_name = None
        if "$ref" in schema:
            ref_name = schema["$ref"].split("/")[-1]
        sample = example_from_schema(schema, components, ref_name)
        if ref_name and ref_name in SAMPLE_OVERRIDES:
            sample = deepcopy(SAMPLE_OVERRIDES[ref_name])
        return {
            "mode": "raw",
            "raw": json.dumps(sample, indent=2),
            "options": {"raw": {"language": "json"}},
        }, "application/json"
    if "multipart/form-data" in content:
        schema = resolve_ref(content["multipart/form-data"].get("schema") or {}, components)
        formdata = []
        for key, prop in (schema.get("properties") or {}).items():
            prop = resolve_ref(prop, components)
            if prop.get("type") == "string" and prop.get("format") == "binary":
                formdata.append({"key": key, "type": "file", "src": "", "description": prop.get("description") or "Select a file"})
            else:
                val = example_from_schema(prop, components)
                formdata.append({"key": key, "value": "" if val is None else str(val), "type": "text", "description": prop.get("description") or ""})
        return {"mode": "formdata", "formdata": formdata}, "multipart/form-data"
    if "application/x-www-form-urlencoded" in content:
        schema = resolve_ref(content["application/x-www-form-urlencoded"].get("schema") or {}, components)
        urlencoded = []
        for key, prop in (schema.get("properties") or {}).items():
            val = example_from_schema(prop, components)
            urlencoded.append({"key": key, "value": "" if val is None else str(val), "type": "text"})
        return {"mode": "urlencoded", "urlencoded": urlencoded}, "application/x-www-form-urlencoded"
    return None, ""


def needs_auth(operation: dict[str, Any], path: str) -> bool:
    public_exact = {"/", "/metrics", "/api/v1/auth/login"}
    public_prefixes = (
        "/health",
        "/docs",
        "/redoc",
        "/openapi.json",
        "/api/v1/mall/",
    )
    public_contains = (
        "/VendorCalls/connect-by-name",
        "/VendorCalls/send-otp",
    )
    if path in public_exact or path.startswith(public_prefixes):
        return False
    if any(part in path for part in public_contains):
        return False
    security = operation.get("security")
    if security == []:
        return False
    return True


def build_item(method: str, path: str, operation: dict[str, Any], components: dict[str, Any]) -> dict[str, Any]:
    name = operation.get("summary") or operation.get("operationId") or f"{method.upper()} {path}"
    url = path_to_postman_url(path)
    q = query_params(operation, components)
    if q:
        url["query"] = q
        url["raw"] = url["raw"] + "?" + "&".join(
            f"{p['key']}={p['value']}" for p in q if not p.get("disabled")
        )
    headers = []
    body, content_type = request_body(operation, components)
    if content_type == "application/json":
        headers.append({"key": "Content-Type", "value": "application/json"})
    auth = None
    if needs_auth(operation, path):
        auth = {"type": "bearer", "bearer": [{"key": "token", "value": "{{accessToken}}", "type": "string"}]}
        headers.append({"key": "module_id", "value": "{{moduleId}}"})
        headers.append({"key": "user_refresh_token", "value": "{{refreshToken}}", "disabled": True})
    if path.startswith("/api/v1/mall/"):
        headers.append({"key": "X-API-Key", "value": "{{mallApiKey}}"})
    if path.startswith("/api/v2/voicebot/") or path.startswith("/voicebot/"):
        headers.append({"key": "Authorization", "value": "Bearer {{accessToken}}"})
    item: dict[str, Any] = {
        "name": name,
        "request": {
            "method": method.upper(),
            "header": headers,
            "url": url,
            "description": (operation.get("description") or "").strip(),
        },
        "response": [],
    }
    if auth:
        item["request"]["auth"] = auth
    if body:
        item["request"]["body"] = body
    return item


def main() -> None:
    from api.app import app  # noqa: WPS433 — generate OpenAPI from the running FastAPI app

    spec = app.openapi()
    components = spec.get("components") or {}
    folders: dict[str, list[dict[str, Any]]] = {}
    for path, methods in (spec.get("paths") or {}).items():
        for method, operation in methods.items():
            if method.lower() not in {"get", "post", "put", "patch", "delete", "head", "options"}:
                continue
            if not isinstance(operation, dict):
                continue
            tags = operation.get("tags") or ["Other"]
            folder = tags[0]
            folders.setdefault(folder, []).append(build_item(method, path, operation, components))

    collection = {
        "info": {
            "_postman_id": str(uuid.uuid4()),
            "name": "LiveKit Call API (Swagger)",
            "description": (
                "Postman collection generated from the LiveKit FastAPI/Swagger spec.\n\n"
                "**How to use**\n"
                "1. Import this JSON in Postman (Import → File).\n"
                "2. Also import `LiveKit_Call_API.postman_environment.json` and select that environment.\n"
                "3. Set `accessToken` (Bearer) from your org login / `/api/v1/auth/prime-token`.\n"
                "4. Public HTTPS (`https://aibot.deepijatel.in`) only proxies `/api/`. "
                "Health, `/docs`, `/metrics` work on the API process (`http://127.0.0.1:8002`).\n\n"
                "**Auth headers used by most UI APIs**\n"
                "- `Authorization: Bearer {{accessToken}}`\n"
                "- `module_id: {{moduleId}}`\n"
                "- optional `user_refresh_token`\n"
            ),
            "schema": "https://schema.getpostman.com/json/collection/v2.1.0/collection.json",
        },
        "variable": [
            {"key": "baseUrl", "value": "https://aibot.deepijatel.in"},
            {"key": "accessToken", "value": ""},
            {"key": "refreshToken", "value": ""},
            {"key": "moduleId", "value": "1"},
            {"key": "accountId", "value": "convox"},
            {"key": "account_id", "value": "convox"},
            {"key": "mallApiKey", "value": ""},
            {"key": "vendor_id", "value": "1"},
            {"key": "campaign_id", "value": "1"},
            {"key": "bot_id", "value": "1"},
            {"key": "call_sid", "value": "CAXXXXXXXX"},
            {"key": "job_id", "value": "job-id"},
            {"key": "list_id", "value": "1"},
            {"key": "trunk_id", "value": "1"},
            {"key": "crm_id", "value": "1"},
            {"key": "context_id", "value": "1"},
            {"key": "log_id", "value": "1"},
            {"key": "voice_id", "value": "anushka"},
            {"key": "provider_name", "value": "groq"},
        ],
        "item": [
            {"name": tag, "item": items}
            for tag, items in sorted(folders.items(), key=lambda x: x[0].lower())
        ],
    }

    out_dir = ROOT / "postman"
    out_dir.mkdir(parents=True, exist_ok=True)
    collection_path = out_dir / "LiveKit_Call_API.postman_collection.json"
    collection_path.write_text(json.dumps(collection, indent=2), encoding="utf-8")

    environment = {
        "id": str(uuid.uuid4()),
        "name": "LiveKit Call API - aibot.deepijatel.in",
        "values": [
            {"key": "baseUrl", "value": "https://aibot.deepijatel.in", "enabled": True},
            {"key": "apiHost", "value": "http://127.0.0.1:8002", "enabled": True, "type": "default"},
            {"key": "accessToken", "value": "", "enabled": True},
            {"key": "refreshToken", "value": "", "enabled": True},
            {"key": "moduleId", "value": "1", "enabled": True},
            {"key": "accountId", "value": "convox", "enabled": True},
            {"key": "account_id", "value": "convox", "enabled": True},
            {"key": "mallApiKey", "value": "", "enabled": True},
        ],
        "_postman_variable_scope": "environment",
    }
    env_path = out_dir / "LiveKit_Call_API.postman_environment.json"
    env_path.write_text(json.dumps(environment, indent=2), encoding="utf-8")

    total = sum(len(v) for v in folders.values())
    print(f"Wrote {collection_path} ({total} requests, {len(folders)} folders)")
    print(f"Wrote {env_path}")


if __name__ == "__main__":
    main()
