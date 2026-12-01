"""Request models for website chatbot embed keys and public chat."""
from typing import List, Literal, Optional

from pydantic import BaseModel, Field

from services.chatbot_embed_service import public_message_limit


class ChatbotEmbedKeyCreateRequest(BaseModel):
    bot_id: int = Field(..., ge=1)
    label: str = Field("", max_length=128)
    allowed_origins: List[str] = Field(..., min_length=1, max_length=10)
    rate_limit_per_minute: int = Field(30, ge=1, le=120)


class ChatbotEmbedKeyUpdateRequest(BaseModel):
    label: Optional[str] = Field(None, max_length=128)
    allowed_origins: Optional[List[str]] = Field(None, min_length=1, max_length=10)
    enabled: Optional[bool] = None
    rate_limit_per_minute: Optional[int] = Field(None, ge=1, le=120)


class PublicChatbotMessageRequest(BaseModel):
    message: str = Field(..., min_length=1, max_length=public_message_limit())
    session_id: Optional[str] = Field(None, max_length=80)
    include_audio: bool = Field(False, description="Speak the reply when true")
    interaction_mode: Optional[Literal["chat", "talk"]] = None


class PublicChatbotCloseRequest(BaseModel):
    session_id: str = Field(..., min_length=1, max_length=80)
    interaction_mode: Optional[Literal["chat", "talk"]] = None
