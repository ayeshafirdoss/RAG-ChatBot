"""API routes for knowledge-base chatbot widget."""
import base64
import logging
import time
from typing import Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import JSONResponse

from api.dependencies.tenant_dependencies import require_tenant_id
from api.models.chatbot_models import (
    ChatbotCloseSessionRequest,
    ChatbotMessageRequest,
    ChatbotSynthesizeRequest,
)
from repositories.chatbot_history_repository import ChatbotHistoryRepository
from repositories.tenant_repository import TenantRepository
from services.chatbot_service import get_chatbot_service

logger = logging.getLogger(__name__)
router = APIRouter(dependencies=[Depends(require_tenant_id)])
chatbot_service = get_chatbot_service()
tenant_repo = TenantRepository()
history_repo = ChatbotHistoryRepository()


def _parse_bot_id(bot_id: str) -> int:
    value = str(bot_id).strip()
    if value.isdigit():
        return int(value)
    if "_" in value:
        suffix = value.split("_")[-1]
        if suffix.isdigit():
            return int(suffix)
    raise HTTPException(status_code=400, detail="Invalid bot_id format")


def _ensure_bot_access(bot_id: int, tenant_id: str) -> None:
    if not tenant_repo.bot_belongs_to_tenant(bot_id, tenant_id):
        raise HTTPException(status_code=404, detail="Bot not found")


@router.post("/api/chatbot/{bot_id}/chat", tags=["Chatbot"])
async def chatbot_message(
    bot_id: str,
    payload: ChatbotMessageRequest,
    tenant_id: str = Depends(require_tenant_id),
):
    """Send a text message and receive text + optional voice response."""
    parsed_bot_id = _parse_bot_id(bot_id)
    _ensure_bot_access(parsed_bot_id, tenant_id)

    try:
        result = await chatbot_service.chat(
            bot_id=parsed_bot_id,
            tenant_id=tenant_id,
            message=payload.message,
            session_id=payload.session_id,
            include_audio=payload.include_audio,
            interaction_mode=payload.interaction_mode,
        )
        return JSONResponse(status_code=200, content={"status": "ok", "result": result})
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception as exc:
        logger.error("Chatbot text chat failed bot_id=%s: %s", parsed_bot_id, exc, exc_info=True)
        raise HTTPException(status_code=500, detail="Chatbot request failed")


@router.post("/api/chatbot/{bot_id}/voice", tags=["Chatbot"])
async def chatbot_voice(
    bot_id: str,
    tenant_id: str = Depends(require_tenant_id),
    audio: UploadFile = File(..., description="Recorded audio (webm, wav, mp3, etc.)"),
    session_id: Optional[str] = Form(None),
    include_audio: bool = Form(True),
    interaction_mode: Optional[str] = Form(None),
):
    """Transcribe voice input and respond with text + optional voice."""
    parsed_bot_id = _parse_bot_id(bot_id)
    _ensure_bot_access(parsed_bot_id, tenant_id)

    audio_bytes = await audio.read()
    if not audio_bytes:
        raise HTTPException(status_code=400, detail="Audio file is empty")

    try:
        result = await chatbot_service.chat(
            bot_id=parsed_bot_id,
            tenant_id=tenant_id,
            audio_bytes=audio_bytes,
            audio_filename=audio.filename or "audio.webm",
            session_id=session_id,
            include_audio=include_audio,
            interaction_mode=interaction_mode if interaction_mode in {"chat", "talk"} else None,
        )
        return JSONResponse(status_code=200, content={"status": "ok", "result": result})
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception as exc:
        logger.error("Chatbot voice chat failed bot_id=%s: %s", parsed_bot_id, exc, exc_info=True)
        raise HTTPException(status_code=500, detail="Chatbot voice request failed")


@router.post("/api/chatbot/{bot_id}/synthesize", tags=["Chatbot"])
async def chatbot_synthesize(
    bot_id: str,
    payload: ChatbotSynthesizeRequest,
    tenant_id: str = Depends(require_tenant_id),
):
    """Convert assistant text to speech without running the full chat pipeline."""
    parsed_bot_id = _parse_bot_id(bot_id)
    _ensure_bot_access(parsed_bot_id, tenant_id)

    try:
        start = time.perf_counter()
        audio_data, audio_format = await chatbot_service.synthesize_audio(
            tenant_id=tenant_id,
            bot_id=parsed_bot_id,
            text=payload.text,
        )
        tts_ms = int((time.perf_counter() - start) * 1000)
        if not audio_data:
            raise ValueError("TTS synthesis produced no audio")

        return JSONResponse(
            status_code=200,
            content={
                "status": "ok",
                "result": {
                    "audio_base64": base64.b64encode(audio_data).decode("ascii"),
                    "audio_format": audio_format,
                    "metrics": {"tts_ms": tts_ms},
                },
            },
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception as exc:
        logger.error("Chatbot synthesize failed bot_id=%s: %s", parsed_bot_id, exc, exc_info=True)
        raise HTTPException(status_code=500, detail=f"Speech synthesis failed: {exc}")


@router.post("/api/chatbot/{bot_id}/session/close", tags=["Chatbot"])
async def chatbot_close_session(
    bot_id: str,
    payload: ChatbotCloseSessionRequest,
    tenant_id: str = Depends(require_tenant_id),
):
    """Close an active chat session, persist history to DB, and remove Redis state."""
    parsed_bot_id = _parse_bot_id(bot_id)
    _ensure_bot_access(parsed_bot_id, tenant_id)

    try:
        closed = chatbot_service.close_session(
            session_id=payload.session_id,
            tenant_id=tenant_id,
            bot_id=parsed_bot_id,
            interaction_mode=payload.interaction_mode,
        )
        if not closed:
            raise HTTPException(status_code=404, detail="Active session not found")
        price = closed if isinstance(closed, dict) else {}
        return JSONResponse(
            status_code=200,
            content={
                "status": "ok",
                "session_id": payload.session_id,
                "query_count": price.get("query_count") or 0,
                "rate": price.get("rate"),
                "amount": price.get("amount"),
            },
        )
    except HTTPException:
        raise
    except Exception as exc:
        logger.error("Chatbot close session failed bot_id=%s: %s", parsed_bot_id, exc, exc_info=True)
        raise HTTPException(status_code=500, detail="Failed to close chat session")


@router.get("/api/chatbot/history", tags=["Chatbot"])
async def chatbot_history(
    tenant_id: str = Depends(require_tenant_id),
    bot_id: Optional[str] = None,
    limit: int = 50,
    page: Optional[int] = Query(None, ge=1),
    size: int = Query(20, ge=1, le=100),
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
):
    """List persisted closed chatbot sessions for the tenant."""
    parsed_bot_id = _parse_bot_id(bot_id) if bot_id else None
    if parsed_bot_id is not None:
        _ensure_bot_access(parsed_bot_id, tenant_id)
    if page is not None:
        report = history_repo.list_report(
            tenant_id,
            bot_id=parsed_bot_id,
            start_date=start_date,
            end_date=end_date,
            page=page,
            size=size,
        )
        return JSONResponse(
            status_code=200,
            content={"status": "ok", "result": report["records"], **report},
        )
    rows = history_repo.list_sessions(tenant_id, bot_id=parsed_bot_id, limit=limit)
    return JSONResponse(status_code=200, content={"status": "ok", "result": rows})


@router.get("/api/chatbot/history/{session_id}", tags=["Chatbot"])
async def chatbot_history_detail(
    session_id: str,
    tenant_id: str = Depends(require_tenant_id),
):
    """Get one persisted chatbot session including transcript JSON."""
    row = history_repo.get_session(session_id, tenant_id)
    if not row:
        raise HTTPException(status_code=404, detail="Chat history not found")
    return JSONResponse(status_code=200, content={"status": "ok", "result": row})


@router.post("/api/chatbot/{bot_id}/transcribe", tags=["Chatbot"])
async def chatbot_transcribe(
    bot_id: str,
    tenant_id: str = Depends(require_tenant_id),
    audio: UploadFile = File(...),
):
    """Transcribe audio to text without generating a chat response."""
    parsed_bot_id = _parse_bot_id(bot_id)
    _ensure_bot_access(parsed_bot_id, tenant_id)

    audio_bytes = await audio.read()
    if not audio_bytes:
        raise HTTPException(status_code=400, detail="Audio file is empty")

    try:
        transcript = await chatbot_service.transcribe_audio(
            tenant_id=tenant_id,
            bot_id=parsed_bot_id,
            audio_bytes=audio_bytes,
            filename=audio.filename or "audio.webm",
        )
        return JSONResponse(
            status_code=200,
            content={"status": "ok", "transcript": transcript},
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception as exc:
        logger.error("Chatbot transcribe failed bot_id=%s: %s", parsed_bot_id, exc, exc_info=True)
        raise HTTPException(status_code=500, detail="Transcription failed")
