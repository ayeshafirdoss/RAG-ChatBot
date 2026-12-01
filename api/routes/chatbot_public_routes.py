"""Website chatbot endpoints. Separate from the logged-in /api/chatbot routes."""
import logging
import time
from typing import Optional

from fastapi import APIRouter, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import JSONResponse

from api.models.chatbot_embed_models import (
    PublicChatbotCloseRequest,
    PublicChatbotMessageRequest,
)
from services.chatbot_embed_service import (
    ChatbotEmbedService,
    client_ip,
    public_audio_limit,
    request_origin,
)
from services.chatbot_log_service import write_chatbot_log
from services.chatbot_service import get_chatbot_service

logger = logging.getLogger(__name__)
router = APIRouter()
embed_service = ChatbotEmbedService()
chatbot_service = get_chatbot_service()
_UNAVAILABLE = "Chat is not available"


def _public_chat_body(result: dict) -> dict:
    body = {
        "session_id": result.get("session_id"),
        "user_message": result.get("user_message"),
        "response": result.get("response"),
    }
    if result.get("audio_base64"):
        body["audio_base64"] = result["audio_base64"]
        body["audio_format"] = result.get("audio_format")
    return body


def _map_chat_error(exc: ValueError) -> HTTPException:
    text = str(exc).lower()
    if "message" in text or "audio" in text or "process" in text:
        return HTTPException(status_code=400, detail=str(exc))
    return HTTPException(status_code=403, detail=_UNAVAILABLE)


def _key_prefix(public_key: str) -> str:
    token = str(public_key or "").strip()
    return token[:12] if token else "unknown"


def _log_public(
    *,
    success: bool,
    api: str,
    http_status: int,
    request: Request,
    public_key: str,
    tenant_id: Optional[str] = None,
    bot_id: Optional[int] = None,
    session_id: Optional[str] = None,
    request_payload: Optional[dict] = None,
    response_payload: Optional[dict] = None,
    error_message: Optional[object] = None,
    metrics: Optional[dict] = None,
    duration_ms: Optional[int] = None,
) -> None:
    write_chatbot_log(
        success=success,
        api=api,
        channel="public",
        http_status=http_status,
        tenant_id=tenant_id,
        bot_id=bot_id,
        session_id=session_id,
        key_prefix=_key_prefix(public_key),
        origin=request_origin(request),
        client_ip=client_ip(request),
        request_payload=request_payload,
        response_payload=response_payload,
        error_message=error_message,
        metrics=metrics,
        duration_ms=duration_ms,
    )


@router.get("/api/public/chatbot/{public_key}/config", tags=["Public Chatbot"])
async def public_chatbot_config(public_key: str, request: Request):
    """Widget display settings. Does not return the prompt, knowledge, or model."""
    started = time.perf_counter()
    try:
        record = embed_service.authorize_public(public_key, request)
    except HTTPException as exc:
        _log_public(
            success=False,
            api="config",
            http_status=exc.status_code,
            request=request,
            public_key=public_key,
            error_message=exc.detail,
            duration_ms=int((time.perf_counter() - started) * 1000),
        )
        raise
    result = embed_service.public_config(record)
    _log_public(
        success=True,
        api="config",
        http_status=200,
        request=request,
        public_key=public_key,
        tenant_id=str(record.get("tenant_id") or ""),
        bot_id=int(record["bot_id"]),
        response_payload=result,
        duration_ms=int((time.perf_counter() - started) * 1000),
    )
    return JSONResponse(
        status_code=200,
        content={"status": "ok", "result": result},
        headers={"Cache-Control": "no-store"},
    )


@router.post("/api/public/chatbot/{public_key}/chat", tags=["Public Chatbot"])
async def public_chatbot_message(
    public_key: str,
    payload: PublicChatbotMessageRequest,
    request: Request,
):
    started = time.perf_counter()
    req_body = {
        "message": payload.message,
        "session_id": payload.session_id,
        "include_audio": payload.include_audio,
        "interaction_mode": payload.interaction_mode,
    }
    try:
        record = embed_service.authorize_public(public_key, request)
    except HTTPException as exc:
        _log_public(
            success=False,
            api="chat",
            http_status=exc.status_code,
            request=request,
            public_key=public_key,
            session_id=payload.session_id,
            request_payload=req_body,
            error_message=exc.detail,
            duration_ms=int((time.perf_counter() - started) * 1000),
        )
        raise

    tenant_id = str(record["tenant_id"])
    bot_id = int(record["bot_id"])
    try:
        result = await chatbot_service.chat(
            bot_id=bot_id,
            tenant_id=tenant_id,
            message=payload.message,
            session_id=payload.session_id,
            include_audio=payload.include_audio,
            interaction_mode=payload.interaction_mode,
            embed_key=record["public_key"],
        )
    except ValueError as exc:
        mapped = _map_chat_error(exc)
        _log_public(
            success=False,
            api="chat",
            http_status=mapped.status_code,
            request=request,
            public_key=public_key,
            tenant_id=tenant_id,
            bot_id=bot_id,
            session_id=payload.session_id,
            request_payload=req_body,
            error_message=str(exc),
            duration_ms=int((time.perf_counter() - started) * 1000),
        )
        raise mapped from exc
    except Exception as exc:
        logger.error("Public chatbot text failed prefix=%s: %s", record.get("key_prefix"), exc, exc_info=True)
        _log_public(
            success=False,
            api="chat",
            http_status=500,
            request=request,
            public_key=public_key,
            tenant_id=tenant_id,
            bot_id=bot_id,
            session_id=payload.session_id,
            request_payload=req_body,
            error_message=str(exc),
            duration_ms=int((time.perf_counter() - started) * 1000),
        )
        raise HTTPException(status_code=500, detail="Chatbot request failed") from exc

    body = _public_chat_body(result)
    _log_public(
        success=True,
        api="chat",
        http_status=200,
        request=request,
        public_key=public_key,
        tenant_id=tenant_id,
        bot_id=bot_id,
        session_id=result.get("session_id") or payload.session_id,
        request_payload=req_body,
        response_payload=body,
        metrics=result.get("metrics") if isinstance(result.get("metrics"), dict) else None,
        duration_ms=int((time.perf_counter() - started) * 1000),
    )
    return JSONResponse(
        status_code=200,
        content={"status": "ok", "result": body},
        headers={"Cache-Control": "no-store"},
    )


@router.post("/api/public/chatbot/{public_key}/voice", tags=["Public Chatbot"])
async def public_chatbot_voice(
    public_key: str,
    request: Request,
    audio: UploadFile = File(...),
    session_id: Optional[str] = Form(None),
    include_audio: bool = Form(False),
    interaction_mode: Optional[str] = Form(None),
):
    started = time.perf_counter()
    req_body = {
        "session_id": session_id,
        "include_audio": include_audio,
        "interaction_mode": interaction_mode,
        "audio_filename": audio.filename or "audio.webm",
    }
    try:
        record = embed_service.authorize_public(public_key, request)
    except HTTPException as exc:
        _log_public(
            success=False,
            api="voice",
            http_status=exc.status_code,
            request=request,
            public_key=public_key,
            session_id=session_id,
            request_payload=req_body,
            error_message=exc.detail,
            duration_ms=int((time.perf_counter() - started) * 1000),
        )
        raise

    tenant_id = str(record["tenant_id"])
    bot_id = int(record["bot_id"])
    audio_bytes = await audio.read()
    if not audio_bytes:
        _log_public(
            success=False,
            api="voice",
            http_status=400,
            request=request,
            public_key=public_key,
            tenant_id=tenant_id,
            bot_id=bot_id,
            session_id=session_id,
            request_payload=req_body,
            error_message="Audio file is empty",
            duration_ms=int((time.perf_counter() - started) * 1000),
        )
        raise HTTPException(status_code=400, detail="Audio file is empty")
    if len(audio_bytes) > public_audio_limit():
        _log_public(
            success=False,
            api="voice",
            http_status=400,
            request=request,
            public_key=public_key,
            tenant_id=tenant_id,
            bot_id=bot_id,
            session_id=session_id,
            request_payload={**req_body, "audio_bytes": len(audio_bytes)},
            error_message="Audio file is too large",
            duration_ms=int((time.perf_counter() - started) * 1000),
        )
        raise HTTPException(status_code=400, detail="Audio file is too large")

    if session_id and len(session_id) > 80:
        _log_public(
            success=False,
            api="voice",
            http_status=400,
            request=request,
            public_key=public_key,
            tenant_id=tenant_id,
            bot_id=bot_id,
            session_id=session_id,
            request_payload=req_body,
            error_message="Invalid session_id",
            duration_ms=int((time.perf_counter() - started) * 1000),
        )
        raise HTTPException(status_code=400, detail="Invalid session_id")
    mode = interaction_mode if interaction_mode in {"chat", "talk"} else None
    req_body["audio_bytes"] = len(audio_bytes)
    try:
        result = await chatbot_service.chat(
            bot_id=bot_id,
            tenant_id=tenant_id,
            audio_bytes=audio_bytes,
            audio_filename=audio.filename or "audio.webm",
            session_id=(session_id or "").strip() or None,
            include_audio=include_audio,
            interaction_mode=mode,
            embed_key=record["public_key"],
        )
    except ValueError as exc:
        mapped = _map_chat_error(exc)
        _log_public(
            success=False,
            api="voice",
            http_status=mapped.status_code,
            request=request,
            public_key=public_key,
            tenant_id=tenant_id,
            bot_id=bot_id,
            session_id=session_id,
            request_payload=req_body,
            error_message=str(exc),
            duration_ms=int((time.perf_counter() - started) * 1000),
        )
        raise mapped from exc
    except Exception as exc:
        logger.error("Public chatbot voice failed prefix=%s: %s", record.get("key_prefix"), exc, exc_info=True)
        _log_public(
            success=False,
            api="voice",
            http_status=500,
            request=request,
            public_key=public_key,
            tenant_id=tenant_id,
            bot_id=bot_id,
            session_id=session_id,
            request_payload=req_body,
            error_message=str(exc),
            duration_ms=int((time.perf_counter() - started) * 1000),
        )
        raise HTTPException(status_code=500, detail="Chatbot voice request failed") from exc

    body = _public_chat_body(result)
    _log_public(
        success=True,
        api="voice",
        http_status=200,
        request=request,
        public_key=public_key,
        tenant_id=tenant_id,
        bot_id=bot_id,
        session_id=result.get("session_id") or session_id,
        request_payload=req_body,
        response_payload=body,
        metrics=result.get("metrics") if isinstance(result.get("metrics"), dict) else None,
        duration_ms=int((time.perf_counter() - started) * 1000),
    )
    return JSONResponse(
        status_code=200,
        content={"status": "ok", "result": body},
        headers={"Cache-Control": "no-store"},
    )


@router.post("/api/public/chatbot/{public_key}/session/close", tags=["Public Chatbot"])
async def public_chatbot_close(
    public_key: str,
    payload: PublicChatbotCloseRequest,
    request: Request,
):
    started = time.perf_counter()
    req_body = {
        "session_id": payload.session_id,
        "interaction_mode": payload.interaction_mode,
    }
    try:
        record = embed_service.authorize_public(public_key, request)
    except HTTPException as exc:
        _log_public(
            success=False,
            api="session/close",
            http_status=exc.status_code,
            request=request,
            public_key=public_key,
            session_id=payload.session_id,
            request_payload=req_body,
            error_message=exc.detail,
            duration_ms=int((time.perf_counter() - started) * 1000),
        )
        raise

    tenant_id = str(record["tenant_id"])
    bot_id = int(record["bot_id"])
    closed = chatbot_service.close_session(
        session_id=payload.session_id,
        tenant_id=tenant_id,
        bot_id=bot_id,
        interaction_mode=payload.interaction_mode,
        embed_key=record["public_key"],
    )
    if not closed:
        _log_public(
            success=False,
            api="session/close",
            http_status=404,
            request=request,
            public_key=public_key,
            tenant_id=tenant_id,
            bot_id=bot_id,
            session_id=payload.session_id,
            request_payload=req_body,
            error_message="Active session not found",
            duration_ms=int((time.perf_counter() - started) * 1000),
        )
        raise HTTPException(status_code=404, detail="Active session not found")
    price = closed if isinstance(closed, dict) else {}
    body = {
        "status": "ok",
        "session_id": payload.session_id,
        "query_count": price.get("query_count") or 0,
        "rate": price.get("rate"),
        "amount": price.get("amount"),
    }
    _log_public(
        success=True,
        api="session/close",
        http_status=200,
        request=request,
        public_key=public_key,
        tenant_id=tenant_id,
        bot_id=bot_id,
        session_id=payload.session_id,
        request_payload=req_body,
        response_payload=body,
        duration_ms=int((time.perf_counter() - started) * 1000),
    )
    return JSONResponse(
        status_code=200,
        content=body,
        headers={"Cache-Control": "no-store"},
    )
