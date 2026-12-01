# import logging
# from typing import Optional
# from fastapi import APIRouter, HTTPException, UploadFile, File
# from fastapi.responses import JSONResponse
# from api.models.request_models import BotCreateRequest, BotTestRequest, BotUpdateRequest, BotDocumentsRemoveRequest
# from services.bot_service import get_bot_service

# logger = logging.getLogger(__name__)
# router = APIRouter()
# bot_service = get_bot_service()


# def _parse_bot_id(bot_id: str) -> int:
#     value = str(bot_id).strip()
#     if value.isdigit():
#         return int(value)
#     if "_" in value:
#         suffix = value.split("_")[-1]
#         if suffix.isdigit():
#             return int(suffix)
#     raise HTTPException(status_code=400, detail="Invalid bot_id format")


# @router.post("/api/bots", tags=["Bots"])
# async def create_bot(payload: BotCreateRequest):
#     try:
#         bot = bot_service.create_bot(payload.model_dump())
#         return JSONResponse(status_code=201, content={"status": "ok", "bot": bot})
#     except Exception as e:
#         logger.error(f"Error creating bot: {e}", exc_info=True)
#         raise HTTPException(status_code=500, detail="Failed to create bot")


# @router.get("/api/bots", tags=["Bots"])
# async def list_bots(campaign_id: Optional[str] = None, provider: Optional[str] = None):
#     bots = bot_service.list_bots(campaign_id=campaign_id, provider=provider)
#     return JSONResponse(status_code=200, content={"status": "ok", "bots": bots})


# @router.get("/api/bots/{bot_id}", tags=["Bots"])
# async def get_bot(bot_id: str):
#     parsed_bot_id = _parse_bot_id(bot_id)
#     bot = bot_service.get_bot(parsed_bot_id)
#     if not bot:
#         raise HTTPException(status_code=404, detail="Bot not found")
#     return JSONResponse(status_code=200, content={"status": "ok", "bot": bot})


# @router.get("/api/bots/{bot_id}/usage", tags=["Bots"])
# async def get_bot_usage(bot_id: str):
#     parsed_bot_id = _parse_bot_id(bot_id)
#     usage = bot_service.get_bot_usage(parsed_bot_id)
#     if not usage:
#         raise HTTPException(status_code=404, detail="Bot not found")
#     return JSONResponse(status_code=200, content={"status": "ok", "usage": usage})


# @router.post("/api/bots/{bot_id}/test", tags=["Bots"])
# async def test_bot(bot_id: str, payload: BotTestRequest):
#     parsed_bot_id = _parse_bot_id(bot_id)
#     result = bot_service.test_bot(
#         parsed_bot_id,
#         payload.message,
#         payload.session_id,
#     )
#     if not result:
#         raise HTTPException(status_code=404, detail="Bot not found")
#     return JSONResponse(status_code=200, content={"status": "ok", "result": result})

# @router.post("/api/bots/{bot_id}/voice-test/session", tags=["Bots"])
# async def create_voice_test_session(bot_id: str):
#     parsed_bot_id = _parse_bot_id(bot_id)
#     session = bot_service.create_voice_test_session(parsed_bot_id)
#     if not session:
#         raise HTTPException(status_code=404, detail="Bot not found")
#     return JSONResponse(status_code=200, content={"status": "ok", "session": session})


# @router.put("/api/bots/{bot_id}", tags=["Bots"])
# async def update_bot(bot_id: str, payload: BotUpdateRequest):
#     parsed_bot_id = _parse_bot_id(bot_id)
#     bot = bot_service.update_bot(parsed_bot_id, payload.model_dump(exclude_unset=True))
#     if not bot:
#         raise HTTPException(status_code=404, detail="Bot not found")
#     return JSONResponse(status_code=200, content={"status": "ok", "bot": bot})


# @router.delete("/api/bots/{bot_id}", tags=["Bots"])
# async def delete_bot(bot_id: str):
#     parsed_bot_id = _parse_bot_id(bot_id)
#     success = bot_service.delete_bot(parsed_bot_id)
#     if not success:
#         raise HTTPException(status_code=404, detail="Bot not found")
#     return JSONResponse(status_code=200, content={"status": "ok", "message": "Deleted"})


# @router.post("/api/bots/{bot_id}/documents", tags=["Bots"])
# async def upload_documents(bot_id: str, files: list[UploadFile] = File(...)):
#     parsed_bot_id = _parse_bot_id(bot_id)
#     result = bot_service.upload_documents(parsed_bot_id, files)
#     if not result:
#         raise HTTPException(status_code=404, detail="Bot not found")
#     return JSONResponse(status_code=200, content={"status": "ok", "bot": result})


# @router.post("/api/bots/{bot_id}/documents/remove", tags=["Bots"])
# async def remove_documents(bot_id: str, payload: BotDocumentsRemoveRequest):
#     parsed_bot_id = _parse_bot_id(bot_id)
#     result = bot_service.remove_documents(parsed_bot_id, payload.documents)
#     if not result:
#         raise HTTPException(status_code=404, detail="Bot not found")
#     return JSONResponse(status_code=200, content={"status": "ok", "bot": result})


# @router.post("/api/bots/{bot_id}/documents/reindex", tags=["Bots"])
# async def reindex_documents(bot_id: str):
#     parsed_bot_id = _parse_bot_id(bot_id)
#     result = bot_service.reindex_documents(parsed_bot_id)
#     if not result:
#         raise HTTPException(status_code=404, detail="Bot not found")
#     return JSONResponse(status_code=200, content={"status": "ok", "bot": result})


# @router.get("/api/providers/{provider_name}/models", tags=["Bots"])
# async def get_provider_models(provider_name: str):
#     models = bot_service.get_provider_models(provider_name)
#     return JSONResponse(status_code=200, content={"status": "ok", "models": models})
import logging
from typing import Optional
from fastapi import APIRouter, Depends, HTTPException, UploadFile, File, Request
from fastapi.responses import JSONResponse
from api.models.request_models import (
    BotCreateRequest,
    BotTestRequest,
    BotUpdateRequest,
    BotDocumentsRemoveRequest,
    BotWebsiteCreateRequest,
    BotWebsiteUpdateRequest,
    TtsVoiceCreateRequest,
    TtsVoiceUpdateRequest,
)
from api.dependencies.tenant_dependencies import get_tenant_context, require_tenant_id
from repositories.tenant_repository import TenantRepository
from services.bot_service import get_bot_service

logger = logging.getLogger(__name__)
router = APIRouter(dependencies=[Depends(get_tenant_context)])
bot_service = get_bot_service()
tenant_repo = TenantRepository()


def _ensure_bot_access(bot_id: int, tenant_id: str) -> None:
    if not tenant_repo.bot_belongs_to_tenant(bot_id, tenant_id):
        raise HTTPException(status_code=404, detail="Bot not found")


def _parse_bot_id(bot_id: str) -> int:
    value = str(bot_id).strip()
    if value.isdigit():
        return int(value)
    if "_" in value:
        suffix = value.split("_")[-1]
        if suffix.isdigit():
            return int(suffix)
    raise HTTPException(status_code=400, detail="Invalid bot_id format")


def _normalize_optional_campaign_id(campaign_id) -> Optional[int]:
    """Frontend may send campaign_id as '', null, or a number/string."""
    if campaign_id is None:
        return None
    if isinstance(campaign_id, int):
        return campaign_id
    value = str(campaign_id).strip()
    if not value:
        return None
    if value.isdigit():
        return int(value)
    raise HTTPException(status_code=400, detail="Invalid campaign_id")


@router.post("/api/bots", tags=["Bots"])
async def create_bot(payload: BotCreateRequest, tenant_id: str = Depends(require_tenant_id)):
    try:
        data = payload.model_dump()
        campaign_id = _normalize_optional_campaign_id(data.get("campaign_id"))
        data["campaign_id"] = campaign_id
        data["tenant_id"] = tenant_id
        if campaign_id is not None and not tenant_repo.campaign_belongs_to_tenant(campaign_id, tenant_id):
            raise HTTPException(status_code=403, detail="Campaign not accessible for this tenant")
        bot = bot_service.create_bot(data)
        return JSONResponse(status_code=201, content={"status": "ok", "bot": bot})
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error creating bot: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Failed to create bot: {e}")


@router.get("/api/bots", tags=["Bots"])
async def list_bots(
    campaign_id: Optional[str] = None,
    provider: Optional[str] = None,
    tenant_id: str = Depends(require_tenant_id),
):
    bots = bot_service.list_bots(campaign_id=campaign_id, provider=provider, tenant_id=tenant_id)
    return JSONResponse(status_code=200, content={"status": "ok", "bots": bots})


@router.get("/api/bots/{bot_id}", tags=["Bots"])
async def get_bot(bot_id: str, tenant_id: str = Depends(require_tenant_id)):
    parsed_bot_id = _parse_bot_id(bot_id)
    bot = bot_service.get_bot(parsed_bot_id, tenant_id=tenant_id)
    if not bot:
        raise HTTPException(status_code=404, detail="Bot not found")
    return JSONResponse(status_code=200, content={"status": "ok", "bot": bot})


@router.get("/api/bots/{bot_id}/usage", tags=["Bots"])
async def get_bot_usage(bot_id: str, tenant_id: str = Depends(require_tenant_id)):
    parsed_bot_id = _parse_bot_id(bot_id)
    _ensure_bot_access(parsed_bot_id, tenant_id)
    usage = bot_service.get_bot_usage(parsed_bot_id)
    if not usage:
        raise HTTPException(status_code=404, detail="Bot not found")
    return JSONResponse(status_code=200, content={"status": "ok", "usage": usage})


@router.post("/api/bots/{bot_id}/test", tags=["Bots"])
async def test_bot(bot_id: str, payload: BotTestRequest, tenant_id: str = Depends(require_tenant_id)):
    parsed_bot_id = _parse_bot_id(bot_id)
    _ensure_bot_access(parsed_bot_id, tenant_id)
    result = bot_service.test_bot(
        parsed_bot_id,
        payload.message,
        payload.session_id,
    )
    if not result:
        raise HTTPException(status_code=404, detail="Bot not found")
    return JSONResponse(status_code=200, content={"status": "ok", "result": result})

@router.post("/api/bots/{bot_id}/voice-test/session", tags=["Bots"])
async def create_voice_test_session(bot_id: str, tenant_id: str = Depends(require_tenant_id)):
    parsed_bot_id = _parse_bot_id(bot_id)
    _ensure_bot_access(parsed_bot_id, tenant_id)
    session = bot_service.create_voice_test_session(parsed_bot_id)
    if not session:
        raise HTTPException(status_code=404, detail="Bot not found")
    return JSONResponse(status_code=200, content={"status": "ok", "session": session})


@router.put("/api/bots/{bot_id}", tags=["Bots"])
async def update_bot(bot_id: str, payload: BotUpdateRequest, tenant_id: str = Depends(require_tenant_id)):
    parsed_bot_id = _parse_bot_id(bot_id)
    _ensure_bot_access(parsed_bot_id, tenant_id)
    data = payload.model_dump(exclude_unset=True)
    if "campaign_id" in data:
        campaign_id = _normalize_optional_campaign_id(data.get("campaign_id"))
        data["campaign_id"] = campaign_id
        if campaign_id is not None and not tenant_repo.campaign_belongs_to_tenant(campaign_id, tenant_id):
            raise HTTPException(status_code=403, detail="Campaign not accessible for this tenant")
    bot = bot_service.update_bot(parsed_bot_id, data)
    if not bot:
        raise HTTPException(status_code=404, detail="Bot not found")
    return JSONResponse(status_code=200, content={"status": "ok", "bot": bot})


@router.delete("/api/bots/{bot_id}", tags=["Bots"])
async def delete_bot(bot_id: str, tenant_id: str = Depends(require_tenant_id)):
    parsed_bot_id = _parse_bot_id(bot_id)
    _ensure_bot_access(parsed_bot_id, tenant_id)
    success = bot_service.delete_bot(parsed_bot_id)
    if not success:
        raise HTTPException(status_code=404, detail="Bot not found")
    return JSONResponse(status_code=200, content={"status": "ok", "message": "Deleted"})


@router.post("/api/bots/{bot_id}/documents", tags=["Bots"])
async def upload_documents(bot_id: str, files: list[UploadFile] = File(...), tenant_id: str = Depends(require_tenant_id)):
    print(f"bot_id: {bot_id}")
    parsed_bot_id = _parse_bot_id(bot_id)
    _ensure_bot_access(parsed_bot_id, tenant_id)
    result = bot_service.upload_documents(parsed_bot_id, files)
    if not result:
        raise HTTPException(status_code=404, detail="Bot not found")
    return JSONResponse(status_code=200, content={"status": "ok", "bot": result})


@router.post("/api/bots/{bot_id}/documents/remove", tags=["Bots"])
async def remove_documents(bot_id: str, payload: BotDocumentsRemoveRequest, tenant_id: str = Depends(require_tenant_id)):
    parsed_bot_id = _parse_bot_id(bot_id)
    _ensure_bot_access(parsed_bot_id, tenant_id)
    result = bot_service.remove_documents(parsed_bot_id, payload.documents)
    if not result:
        raise HTTPException(status_code=404, detail="Bot not found")
    return JSONResponse(status_code=200, content={"status": "ok", "bot": result})


@router.post("/api/bots/{bot_id}/documents/reindex", tags=["Bots"])
async def reindex_documents(bot_id: str, tenant_id: str = Depends(require_tenant_id)):
    parsed_bot_id = _parse_bot_id(bot_id)
    _ensure_bot_access(parsed_bot_id, tenant_id)
    result = bot_service.reindex_documents(parsed_bot_id)
    if not result:
        raise HTTPException(status_code=404, detail="Bot not found")
    return JSONResponse(status_code=200, content={"status": "ok", "bot": result})


def _website_bot_response(bot):
    if not bot:
        raise HTTPException(status_code=404, detail="Bot not found")
    return JSONResponse(status_code=200, content={"status": "ok", "bot": bot})


@router.post("/api/bots/{bot_id}/websites", tags=["Bots"])
async def add_bot_website(bot_id: str, payload: BotWebsiteCreateRequest, tenant_id: str = Depends(require_tenant_id)):
    parsed_bot_id = _parse_bot_id(bot_id)
    _ensure_bot_access(parsed_bot_id, tenant_id)
    try:
        result = bot_service.add_website(parsed_bot_id, payload.url, payload.refresh_hours)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return _website_bot_response(result)


@router.put("/api/bots/{bot_id}/websites/{source_id}", tags=["Bots"])
async def update_bot_website(
    bot_id: str,
    source_id: str,
    payload: BotWebsiteUpdateRequest,
    tenant_id: str = Depends(require_tenant_id),
):
    parsed_bot_id = _parse_bot_id(bot_id)
    _ensure_bot_access(parsed_bot_id, tenant_id)
    try:
        result = bot_service.update_website(
            parsed_bot_id,
            source_id,
            refresh_hours=payload.refresh_hours,
            enabled=payload.enabled,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return _website_bot_response(result)


@router.post("/api/bots/{bot_id}/websites/{source_id}/sync", tags=["Bots"])
async def sync_bot_website(bot_id: str, source_id: str, tenant_id: str = Depends(require_tenant_id)):
    parsed_bot_id = _parse_bot_id(bot_id)
    _ensure_bot_access(parsed_bot_id, tenant_id)
    try:
        result = bot_service.sync_website(parsed_bot_id, source_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return _website_bot_response(result)


@router.delete("/api/bots/{bot_id}/websites/{source_id}", tags=["Bots"])
async def remove_bot_website(bot_id: str, source_id: str, tenant_id: str = Depends(require_tenant_id)):
    parsed_bot_id = _parse_bot_id(bot_id)
    _ensure_bot_access(parsed_bot_id, tenant_id)
    try:
        result = bot_service.remove_website(parsed_bot_id, source_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return _website_bot_response(result)


@router.get("/api/providers/{provider_name}/models", tags=["Bots"])
async def get_provider_models(provider_name: str):
    models = bot_service.get_provider_models(provider_name)
    return JSONResponse(status_code=200, content={"status": "ok", "models": models})


@router.get("/api/voice-catalog", tags=["Bots"])
async def get_voice_catalog(tenant_id: str = Depends(require_tenant_id)):
    from services.voice_catalog import get_voice_catalog_payload

    return JSONResponse(
        status_code=200,
        content={"status": "ok", **get_voice_catalog_payload(tenant_id=tenant_id)},
    )


@router.get("/api/tts-voices", tags=["Bots"])
async def list_tts_voices(include_disabled: bool = False, provider: Optional[str] = None):
    from repositories.voice_repository import VoiceRepository

    voices = VoiceRepository().list_voices(active_only=not include_disabled)
    if provider:
        provider_key = str(provider).strip().lower()
        voices = [v for v in voices if str(v.get("provider_name") or "").lower() == provider_key]
    return JSONResponse(status_code=200, content={"status": "ok", "voices": voices})


@router.post("/api/tts-voices", tags=["Bots"])
async def create_tts_voice(payload: TtsVoiceCreateRequest):
    from repositories.voice_repository import VoiceRepository
    from services.voice_catalog import clear_voice_catalog_cache

    voice = VoiceRepository().create_voice(payload.model_dump())
    if not voice:
        raise HTTPException(status_code=400, detail="Failed to create voice (duplicate voice_id?)")
    clear_voice_catalog_cache()
    return JSONResponse(status_code=201, content={"status": "ok", "voice": voice})


@router.put("/api/tts-voices/{voice_id}", tags=["Bots"])
async def update_tts_voice(voice_id: str, payload: TtsVoiceUpdateRequest):
    from repositories.voice_repository import VoiceRepository
    from services.voice_catalog import clear_voice_catalog_cache

    voice = VoiceRepository().update_voice(
        voice_id.strip(),
        payload.model_dump(exclude_unset=True),
    )
    if not voice:
        raise HTTPException(status_code=404, detail="Voice not found")
    clear_voice_catalog_cache()
    return JSONResponse(status_code=200, content={"status": "ok", "voice": voice})


@router.delete("/api/tts-voices/{voice_id}", tags=["Bots"])
async def delete_tts_voice(voice_id: str):
    from repositories.voice_repository import VoiceRepository
    from services.voice_catalog import clear_voice_catalog_cache

    deleted = VoiceRepository().delete_voice(voice_id.strip())
    if not deleted:
        raise HTTPException(status_code=404, detail="Voice not found")
    clear_voice_catalog_cache()
    return JSONResponse(status_code=200, content={"status": "ok", "message": "Deleted"})


@router.get("/api/tool-catalog", tags=["Bots"])
async def get_tool_catalog():
    catalog = bot_service.get_tool_catalog()
    return JSONResponse(status_code=200, content={"status": "ok", **catalog})


@router.get("/api/prompt-templates", tags=["Bots"])
async def list_prompt_templates(channel: Optional[str] = "voice"):
    templates = bot_service.list_prompt_templates(channel=channel or "voice")
    return JSONResponse(status_code=200, content={"status": "ok", "templates": templates})
