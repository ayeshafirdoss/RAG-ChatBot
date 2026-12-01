"""Request models for the knowledge-base chatbot feature."""
from typing import Literal, Optional

from pydantic import BaseModel, Field


class ChatbotMessageRequest(BaseModel):
    message: str = Field(..., min_length=1, description="User text message")
    session_id: Optional[str] = Field(None, description="Optional chat session id")
    include_audio: bool = Field(True, description="Include TTS audio in response")
    interaction_mode: Optional[Literal["chat", "talk"]] = Field(
        None,
        description="Widget interaction mode for session history",
    )


class ChatbotSynthesizeRequest(BaseModel):
    text: str = Field(..., min_length=1, description="Text to convert to speech")


class ChatbotCloseSessionRequest(BaseModel):
    session_id: str = Field(..., min_length=1, description="Chat session id to close")
    interaction_mode: Optional[Literal["chat", "talk"]] = Field(
        None,
        description="Widget interaction mode for session history",
    )
